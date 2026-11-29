"""Whose session a worker starts in, what a primer may say, and what a resume continues."""
from __future__ import annotations

import pytest

from locks.launch import WorkerResult
from locks.orchestrate import run
from locks.store import Store

from .test_orchestrate import Script, kind


def _passed(session: str) -> WorkerResult:
    return WorkerResult(True, None, "done", evidence="1 passed", cost_usd=0.1, session_id=session)


@pytest.mark.usefixtures("no_verifier")
def test_a_task_never_starts_in_another_tasks_session(git_repo, store: Store):
    first = Script(_passed("sess-a"), write="a.py")
    one = run("add a", git_repo, store, registry={}, launcher=first, classifier=kind("implement"))
    second = Script(_passed("sess-b"), write="b.py")
    two = run("add b", git_repo, store, registry={}, launcher=second, classifier=kind("implement"))
    assert one.status == two.status == "done"
    spec = second.specs[0]
    assert not spec.resume_session and not spec.fork_session
    started = store.last_event(two.task_id, "attempt_started")["data"]
    assert "forked_from" not in started and "forked_session" not in started
    assert not any(k.startswith("resident") for k in store.last_event(two.task_id, "briefed")["data"])


def test_a_primer_holds_only_what_is_true_on_the_base_it_starts_from(git_repo, store: Store):
    from locks import cells

    from .conftest import git

    a = store.create_task("a", status="done", source="queue", repo="r")
    git(git_repo, "checkout", "-q", "-b", f"locks/task-{a['id']}")
    (git_repo / "Makefile").write_text("all:\n")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "add a makefile")
    git(git_repo, "checkout", "-q", "main")
    store.add_event(a["id"], "oriented", lines=["Makefile is at the repo root"], role="implementer", areas=["code"])
    reader = store.create_task("r", status="done", source="queue", repo="r")
    store.add_event(reader["id"], "oriented", lines=["app.py prints a greeting"], role="implementer", areas=["code"])
    base = git(git_repo, "rev-parse", "HEAD").strip()
    got = cells.primer(store, "r", role="implementer", areas=("code",), repo_dir=git_repo, base=base)
    # task A's branch is not merged into the base: its fact is not briefed; a task that kept no work is
    assert got == ["app.py prints a greeting"]
    # recorded at its ending too: the tip the ending kept is what counts, even if the branch is deleted
    git(git_repo, "merge", "-q", "--no-ff", f"locks/task-{a['id']}", "-m", "merge a")
    merged = git(git_repo, "rev-parse", "HEAD").strip()
    both = cells.primer(store, "r", role="implementer", areas=("code",), repo_dir=git_repo, base=merged)
    assert set(both) == {"Makefile is at the repo root", "app.py prints a greeting"}
    # and the old base still does not have it
    assert cells.primer(store, "r", role="implementer", areas=("code",), repo_dir=git_repo, base=base) \
        == ["app.py prints a greeting"]


@pytest.mark.usefixtures("no_verifier")
def test_a_stop_on_the_attempts_ceiling_names_the_rungs_never_tried_and_the_command(git_repo, store: Store):
    from locks import stops
    from locks.escalate import Failure
    from locks.orchestrate import Options

    from .test_orchestrate import bad

    script = Script(bad(Failure.CODE_BUG), bad(Failure.CODE_BUG))
    report = run("add b", git_repo, store, Options(max_attempts=2), registry={}, launcher=script,
                 classifier=kind("implement"))
    assert report.stop.cause == "attempts"
    reason = report.stop.reason
    assert reason.startswith("2 attempts without a pass; its ladder (sonnet/medium -> sonnet/high")
    assert "never tried sonnet/xhigh, opus/high" in reason
    assert f"`locks resume {report.task_id} --start sonnet/xhigh`" in reason
    assert stops.next_step(report.task_id, report.stop) == f"locks resume {report.task_id} --start sonnet/xhigh"


def test_untried_rungs_start_above_the_highest_tried_and_none_is_said_when_all_ran():
    from locks import stops

    ladder = ["a/1", "a/2", "b/1"]
    assert stops.untried_rungs(ladder, ["a/1"]) == (["a/2", "b/1"], "a/2")
    assert stops.untried_rungs(ladder, ["a/2"]) == (["a/1", "b/1"], "b/1")
    assert stops.untried_rungs(ladder, ["b/1"]) == (["a/1", "a/2"], "a/1")
    assert stops.untried_rungs(ladder, ladder) == ([], None)
    why, kept = stops.attempts_reason(3, 9, ladder, ladder)
    assert "every rung of its ladder" in why and kept == {}


def _ran_out(session: str = "sess-t") -> WorkerResult:
    from locks.escalate import Failure

    return WorkerResult(False, Failure.TURNS_EXHAUSTED, "ran out of turns", cost_usd=0.1, session_id=session, turns=3)


def _history(store: Store, task_id: int):
    from locks.escalate import Attempt, Failure
    from locks.matrix import Cell

    return [Attempt(Cell.parse(a["cell"]), a["max_turns"], False, Failure.TURNS_EXHAUSTED, "ran out of turns")
            for a in store.attempts(task_id)]


def _stopped_on_turns(git_repo, store: Store, tmp_path, monkeypatch, *, transcript: bool = True,
                      write: str | None = "routes.js"):
    from locks.orchestrate import Options

    first = run("create the routes", git_repo, store, Options(max_turns=1, max_attempts=2), registry={},
                launcher=Script(_ran_out(), _ran_out(), write=write), classifier=kind("implement"))
    if transcript:
        config = tmp_path / "claude-config"
        (config / "projects" / "wt").mkdir(parents=True)
        (config / "projects" / "wt" / "sess-t.jsonl").write_text("{}\n")
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    return first


@pytest.mark.usefixtures("no_verifier")
@pytest.mark.parametrize("write", ["routes.js", None], ids=["work kept", "nothing changed, no branch kept"])
def test_a_resume_after_a_turns_stop_continues_the_session_and_the_numbering(git_repo, store, tmp_path, monkeypatch,
                                                                              write):
    from locks import launch
    from locks.matrix import Cell
    from locks.orchestrate import Options

    first = _stopped_on_turns(git_repo, store, tmp_path, monkeypatch, write=write)
    assert first.stop.cause == "turns" and [a["seq"] for a in store.attempts(first.task_id)] == [1, 2]
    lines: list[str] = []
    script = Script(WorkerResult(True, None, "finished", evidence="1 passed", cost_usd=0.1))
    report = run("create the routes", git_repo, store, Options(kind="implement", start=Cell("sonnet", "medium"),
                                                               max_turns=80), registry={}, launcher=script,
                 task_id=first.task_id, progress=lines.append, history=_history(store, first.task_id))
    spec = script.specs[0]
    assert report.status == "done" and spec.resume_session == "sess-t" and not spec.fork_session
    assert spec.resume_prompt == launch.CONTINUE_PROMPT
    started = store.last_event(first.task_id, "attempt_started")["data"]
    assert started["seq"] == 3 and started["resumed"] == "sess-t" and "fresh" not in started
    assert any("attempt 3 continues attempt 2's session (sess-t)" in line for line in lines)
    assert "attempt 3 sonnet/medium" in report.text() and "attempt 1 " not in report.text()


@pytest.mark.usefixtures("no_verifier")
def test_a_resume_after_a_turns_stop_says_why_when_no_session_can_go_on(git_repo, store, tmp_path, monkeypatch):
    from locks.matrix import Cell
    from locks.orchestrate import Options

    first = _stopped_on_turns(git_repo, store, tmp_path, monkeypatch, transcript=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "empty"))
    script = Script(WorkerResult(True, None, "finished", evidence="1 passed", cost_usd=0.1))
    run("create the routes", git_repo, store, Options(kind="implement", start=Cell("sonnet", "medium")),
        registry={}, launcher=script, task_id=first.task_id)
    assert script.specs[0].resume_session == ""
    started = store.last_event(first.task_id, "attempt_started")["data"]
    assert started["fresh"] == "attempt 2's session sess-t is no longer on this machine"


@pytest.mark.usefixtures("no_verifier")
def test_a_turns_stop_a_callers_cap_caused_says_so_and_names_a_proportionate_resume(git_repo, store, tmp_path,
                                                                                     monkeypatch):
    from locks import stops

    first = _stopped_on_turns(git_repo, store, tmp_path, monkeypatch)
    assert first.stop.extra["capped"] and "split" not in first.stop.reason and "cap" in first.stop.reason
    assert "does not fit" not in first.stop.reason
    assert stops.next_step(first.task_id, first.stop) == f"locks resume {first.task_id} --max-turns 80"
    assert "split" not in stops.what_to_do(first.stop)
