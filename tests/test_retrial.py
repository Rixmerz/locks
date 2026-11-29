"""The defects a real run of the escalation core found (the retrial): each test is the run's symptom."""
from __future__ import annotations

import pytest

from locks import cli, orchestrate, stops
from locks.escalate import Failure
from locks.launch import WorkerResult
from locks.matrix import turns_for
from locks.orchestrate import Options, run
from locks.store import Store

from .test_orchestrate import Script, bad, kind, ok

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
