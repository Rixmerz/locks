"""The defects a real run of the escalation core found (the retrial): each test is the run's symptom."""
from __future__ import annotations

import pytest

from locks import cli, orchestrate, stops
from locks.escalate import Failure
from locks.launch import WorkerResult
from locks.matrix import turns_for
from locks.orchestrate import Options, run
from locks.store import Store

from .test_orchestrate import Script, bad, kind

OUT = WorkerResult(False, Failure.TURNS_EXHAUSTED, "ran out of turns without a verdict", cost_usd=0.1,
                   session_id="sess-1")


@pytest.mark.usefixtures("no_verifier")
def test_a_turns_ending_on_the_attempts_ceiling_is_a_turns_stop_with_no_climb(git_repo, store):
    script = Script(OUT)
    report = run("fix the export", git_repo, store, Options(max_turns=1, max_attempts=1), registry={},
                 launcher=script, classifier=kind("implement"))
    floor = turns_for("implement")
    stop = report.stop
    assert report.status == "replan" and stop.cause == "turns" and stop.extra["capped"] is True
    assert "1 attempt" in stop.reason and "cap below the" in stop.reason and "not the task" in stop.reason
    command = stops.next_step(report.task_id, stop)
    assert command == f"locks resume {report.task_id} --max-turns {stops.resume_turns(1, floor)}"
    assert "--start" not in command
    # the raise the ceiling prevented is no move that was taken
    assert store.last_event(report.task_id, "moved") is None
    assert store.attempts(report.task_id)[0]["move"] in (None, "")
    assert report.moves == [] and "→" not in report.text().split("attempt 1")[1].splitlines()[0]
    assert stop.extra["next_move"] == "more_turns"


@pytest.mark.usefixtures("no_verifier")
def test_two_attempts_on_a_one_turn_cap_end_as_a_turns_stop_too(git_repo, store):
    script = Script(OUT, OUT)
    report = run("fix the export", git_repo, store, Options(max_turns=1, max_attempts=2), registry={},
                 launcher=script, classifier=kind("implement"))
    assert report.stop.cause == "turns" and report.stop.extra["capped"] is True
    assert "--start" not in stops.next_step(report.task_id, report.stop)
    # the first raise ran (attempt 2 had 2 turns) and was recorded; the second attempt's decision is a stop
    assert [e["data"]["move"] for e in store.events_of(report.task_id, "moved")] == ["more_turns", "replan"]
    assert [a["max_turns"] for a in store.attempts(report.task_id)] == [1, 2]


@pytest.mark.usefixtures("no_verifier")
def test_a_turns_ceiling_with_turns_above_the_kind_s_default_says_the_limit_not_a_cap(git_repo, store):
    floor = turns_for("implement")
    report = run("fix the export", git_repo, store, Options(max_turns=floor, max_attempts=1), registry={},
                 launcher=Script(OUT), classifier=kind("implement"))
    assert report.stop.cause == "turns" and not report.stop.extra.get("capped")
    assert "limit of 1 attempt ended the run before its raise to" in report.stop.reason
    assert "--start" not in stops.next_step(report.task_id, report.stop)


def test_a_plain_resume_after_such_a_stop_does_not_reuse_the_starved_turns(git_repo, store, monkeypatch):
    report = run("fix the export", git_repo, store, Options(max_turns=1, max_attempts=1), registry={},
                 launcher=Script(OUT), classifier=kind("implement"))
    store.close()
    calls = []

    def fake_run(text, repo_dir, store, options, **kw):
        calls.append((options, kw))
        return orchestrate.Report(kw.get("task_id"), "done", None)  # type: ignore[arg-type]

    monkeypatch.setattr(orchestrate.Report, "text", lambda self: f"task #{self.task_id}: {self.status}")
    monkeypatch.setattr(orchestrate, "run", fake_run)
    assert cli.main(["resume", str(report.task_id), "--no-model"]) == 0
    options, kw = calls[-1]
    assert options.max_turns == stops.resume_turns(1, turns_for("implement")) > 1
    assert options.start.label == store_cell(report.task_id)
    assert kw["history"][0].number == 1


def store_cell(task_id):
    s = Store.open()
    try:
        return s.attempts(task_id)[-1]["cell"]
    finally:
        s.close()


@pytest.mark.usefixtures("no_verifier")
def test_a_resume_names_its_attempts_by_the_store_and_counts_the_task_s_not_the_run_s(git_repo, store):
    first = run("fix the export", git_repo, store, Options(max_attempts=1), registry={},
                launcher=Script(bad(Failure.CODE_BUG, "no")), classifier=kind("implement"))
    task = store.get_task(first.task_id)
    history = [orchestrate.Attempt(orchestrate.Cell.parse(a["cell"]), int(a["max_turns"]), False,
                                   Failure.CODE_BUG, a["summary"] or "", number=int(a["seq"]))
               for a in store.attempts(first.task_id)]
    second = run("fix the export", git_repo, store, Options(max_attempts=1), registry={},
                 launcher=Script(bad(Failure.CODE_BUG, "no again")), classifier=kind("implement"),
                 task_id=task["id"], history=history)
    text = second.text()
    assert "attempt 2 " in text and "attempt 1 " not in text
    assert [e["data"]["seq"] for e in store.events_of(first.task_id, "attempt_finished")] == [1, 2]
    assert second.stop.reason.startswith("2 attempts without a pass (this run's limit is 1)")
    assert stops.attempts_said(1) == "1 attempt without a pass"
    assert stops.recovered("failed", result="1 attempt without a pass; ...").cause == "attempts"


def _unmerged_branch(git_repo, store, text="pricing.py rates now applied once"):
    """A done task whose branch holds work the checkout does not have, and a note it filed about the code."""
    from locks import repo

    from .conftest import git

    a = store.create_task("fix pricing", status="done", source="queue", repo=repo.key(git_repo))
    git(git_repo, "checkout", "-q", "-b", f"locks/task-{a['id']}")
    (git_repo / "pricing.py").write_text("RATE = 1\n")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "apply the rate once")
    git(git_repo, "checkout", "-q", "main")
    key = repo.key(git_repo)
    note = store.add_note(key, "code", text, text + " in calc/pricing.py total and discount", author="worker",
                          filed_by="haiku", task_id=a["id"], state="candidate")
    fact = store.add_note(key, "environment", "run pricing tests from the root",
                          "run the pricing tests from the repository root", author="worker", filed_by="haiku",
                          task_id=a["id"], state="candidate")
    return a, note, fact


def test_a_note_of_the_code_written_on_unmerged_work_is_not_briefed_until_it_is_merged(git_repo, store):
    from locks import notes

    from .conftest import git

    a, note, fact = _unmerged_branch(git_repo, store)
    from locks import repo

    key = repo.key(git_repo)
    human = store.add_note(key, "code", "by a person", "a person wrote it", author="person", filed_by="person")
    rows = store.notes(key, ids=[human])
    key_rows = [dict(n) for n in sorted(store.notes(key, ids=[note, fact]), key=lambda n: n["id"])]
    base = git(git_repo, "rev-parse", "HEAD")
    kept, left = notes.holding(store, key_rows, git_repo, base)
    # the state of the code is left out; a permanent fact (environment) goes with any branch
    assert [n["id"] for n in left] == [note] and [n["id"] for n in kept] == [fact]
    assert notes.holding(store, [*rows], git_repo, base)[1] == []  # a person's note has no task: always kept
    git(git_repo, "merge", "-q", "--no-ff", f"locks/task-{a['id']}", "-m", "merge a")
    merged = git(git_repo, "rev-parse", "HEAD")
    assert [n["id"] for n in notes.holding(store, key_rows, git_repo, merged)[0]] == [note, fact]
    # the old base still does not have it, and a task that kept no work describes what it read
    assert [n["id"] for n in notes.holding(store, key_rows, git_repo, base)[1]] == [note]
    reading = [{**key_rows[0], "task_id": store.create_task("r2", status="done", source="queue", repo="x")["id"]}]
    assert notes.holding(store, reading, git_repo, base)[1] == []


def test_a_plan_leaves_such_a_note_out_and_says_so(git_repo, store, monkeypatch):
    from locks import planning, repo

    _a, note, _fact = _unmerged_branch(git_repo, store, "pricing rates applied once in total and discount")
    monkeypatch.setenv("LOCKS_NOTES", "on")
    got = planning.plan("fix pricing rates applied once in total and discount", git_repo, store,
                        Options(kind="implement", notes=True), {})
    ids = [int(n["id"]) for n in got.notes]
    assert note not in ids and repo.key(git_repo)
    assert any(f"#{note}" in r and "not merged" in r for r in got.reasons)


def test_what_worked_instead_is_said_only_when_its_task_is_part_of_the_base(git_repo, store):
    from locks import cells, repo

    from .conftest import git

    key = repo.key(git_repo)
    a = store.create_task("fix", status="done", source="queue", repo=key)
    git(git_repo, "checkout", "-q", "-b", f"locks/task-{a['id']}")
    (git_repo / "fix.py").write_text("x = 1\n")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "the fix")
    git(git_repo, "checkout", "-q", "main")
    problem = store.open_problem("flaky upload times out", repo=key, symptom="upload times out")
    store.add_fix(problem, "raise the client timeout", "failed", repo=key, why="still times out")
    store.add_fix(problem, "sync the server clock", "worked", repo=key, task_id=a["id"])
    base = git(git_repo, "rev-parse", "HEAD")
    before = cells.dead_ends(store, "flaky upload times out", repo=key, repo_dir=git_repo, base=base)
    assert before and before[0]["tried"] == "raise the client timeout" and before[0]["worked_instead"] == ""
    git(git_repo, "merge", "-q", "--no-ff", f"locks/task-{a['id']}", "-m", "merge")
    merged = git(git_repo, "rev-parse", "HEAD")
    after = cells.dead_ends(store, "flaky upload times out", repo=key, repo_dir=git_repo, base=merged)
    assert after[0]["worked_instead"] == "sync the server clock"


REQUEST = """Fix discount.
Observed:
- Run python3 -m pytest -q tests/test_discount.py
- Observe 81.0 instead of 90.0 for discount(100, 10)
Tasks:
- discount(price, pct) applies pct once
  Acceptance: `python3 -m pytest -q tests/test_discount.py` shows 3 passed
Out of scope: total()"""


def test_one_bullet_under_a_tasks_header_is_a_criterion_with_its_acceptance_line():
    from locks import criteria

    assert criteria.items(REQUEST) == [
        "discount(price, pct) applies pct once Acceptance: `python3 -m pytest -q tests/test_discount.py` "
        "shows 3 passed"]
    assert criteria.ids(REQUEST) == ("S1",)
    # the inline out-of-scope line is read as out of scope, and the observed lines stay context
    assert criteria.left_out(REQUEST) == ["total()"]
    assert len(criteria.context(REQUEST)) == 2
    said = criteria.brief(REQUEST)
    assert "S1: discount(price, pct) applies pct once" in said and "- total()" in said


@pytest.mark.parametrize("header", ["Tasks:", "Acceptance:", "Acceptance criteria:", "Tareas:",
                                    "Criterios de aceptación:"])
def test_every_header_that_names_what_is_asked_makes_a_single_bullet_a_criterion(header):
    from locks import criteria

    assert criteria.items(f"Do it.\n{header}\n- the one thing") == ["the one thing"]


def test_free_prose_with_one_incidental_bullet_stays_without_criteria():
    from locks import criteria

    assert criteria.items("Fix the export.\n- see the log for why\nIt fails on empty input.") == []
    # a header that is not about what is asked does not count either
    assert criteria.items("Notes:\n- only one") == []
    assert criteria.items("Observed:\n- only one observation") == []
    # two bullets stay criteria with or without a header
    assert criteria.items("- a\n- b") == ["a", "b"]


MISMATCH = ("MISMATCH: acceptance asks for 3 passed but tests/test_discount.py holds only 2 tests; discount now "
            "applies pct once")


@pytest.mark.usefixtures("no_verifier")
@pytest.mark.parametrize("verify", ["true", None])
def test_a_summary_that_starts_with_mismatch_ends_as_a_decision_even_when_the_verdict_word_was_pass(
        git_repo, store, verify):
    said = WorkerResult(True, None, MISMATCH, evidence="2 passed in 0.1s", cost_usd=0.1)
    report = run("fix discount", git_repo, store, Options(verify=verify), registry={},
                 launcher=Script(said, write="calc.py"), classifier=kind("implement"))
    # the same ending a `fail` with `spec_bug` and a passing check gives: work done and kept, one point to decide
    assert report.status == "blocked" and report.stop.cause == "decision"
    assert MISMATCH in report.stop.reason and report.branch and "calc.py" in report.changed
    first = store.attempts(report.task_id)[0]
    assert first["failure"] == "spec_bug" and not first["passed"]
    assert store.last_event(report.task_id, "mismatch")["data"]["verdict"] == "pass"
    assert cli._exit(report) == cli.EXIT_DECISION == 4
    assert "mismatch" not in report.text().splitlines()[0] and report.text().splitlines()[0].endswith("blocked")


@pytest.mark.usefixtures("no_verifier")
def test_a_mismatch_that_changed_nothing_is_a_spec_stop_quoting_it(git_repo, store):
    said = WorkerResult(True, None, MISMATCH, evidence="", cost_usd=0.1)
    report = run("fix discount", git_repo, store, registry={}, launcher=Script(said),
                 classifier=kind("implement"))
    assert report.status == "replan" and report.stop.cause == "spec"
    assert MISMATCH in report.stop.account and cli._exit(report) == 1


@pytest.mark.usefixtures("no_verifier")
def test_a_pass_that_merely_mentions_a_mismatch_later_stays_a_pass(git_repo, store):
    said = WorkerResult(True, None, "Fixed it; there was no MISMATCH: of any kind", evidence="3 passed",
                        cost_usd=0.1)
    report = run("fix discount", git_repo, store, registry={}, launcher=Script(said, write="calc.py"),
                 classifier=kind("implement"))
    assert report.status == "done"
