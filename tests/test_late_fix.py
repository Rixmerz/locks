"""A late independent check that fails puts a worker on its findings without anyone having to notice: a fix
task queued in the sending session's name, from the task's branch or, once that branch landed, from the
checkout's current one; one automatic fix per task, a second failure is the person's."""
from __future__ import annotations

import json

import pytest

from locks import dispatch, stops
from locks.orchestrate import Options, run

from .conftest import git
from .test_checking import BUG, check, passing
from .test_orchestrate import Script, kind

SESSION = "session-one"


@pytest.fixture
def fixing(monkeypatch):
    """The late check inline, `autowork` on, and the dispatcher's start recorded instead of run."""
    monkeypatch.setenv("LOCKS_VERIFIER", "on")
    monkeypatch.setenv("LOCKS_OVERLAP", "off")
    monkeypatch.setenv("LOCKS_LATE_VERIFIER", "on")
    monkeypatch.setenv("LOCKS_AUTOWORK", "on")
    started: list[tuple[str | None, str | None]] = []
    monkeypatch.setattr(dispatch, "kick", lambda cwd, key, env: started.append((cwd, key)) or "started")
    return started


class MergingScript(Script):
    """A launcher whose independent check finds the task's branch merged already (the late check ran after it)."""

    def __init__(self, *results, repo, **kw):
        super().__init__(*results, **kw)
        self.repo = repo

    def __call__(self, spec):
        if len(self.specs) == 1:  # the check: the person merged the kept branch meanwhile
            git(self.repo, "merge", "-q", "--no-edit", git(self.repo, "branch", "--list", "locks/task-*").strip(" *"))
        return super().__call__(spec)


def _failed(git_repo, store, script=None, **options):
    script = script or Script(passing(), check("fail", [BUG]), write="app.py")
    report = run("fix the cart total", git_repo, store, Options(verify="true", **options), registry={},
                 launcher=script, classifier=kind("implement"), session_id=SESSION)
    return report, store.get_task(report.task_id)


def _child(store, parent_id: int) -> dict:
    fix = store.last_event(parent_id, "late_fix")["data"]["child"]
    return store.get_task(fix)


def test_a_failed_late_check_queues_a_fix_on_the_branch_and_the_session_hears_both(git_repo, store, fixing):
    report, parent = _failed(git_repo, store)
    child = _child(store, report.task_id)
    options = json.loads(child["options"])
    assert child["status"] == "queued"
    assert child["session_id"] == SESSION
    assert options["late_fix_of"] == report.task_id
    assert options["base"] == f"locks/task-{report.task_id}"
    assert options["verify"] == "true"
    assert BUG["what"] in child["body"]
    assert f"#{report.task_id}" in child["body"]
    assert fixing == [(str(git_repo), parent["repo"])]  # the dispatcher is started for the fix
    stop = stops.of(store, parent)
    assert stop.cause == "review"
    assert stop.extra["fix"] == child["id"]
    assert stop.extra["late"]
    # Nothing to resume by hand: a resume would start a second worker beside the fix.
    assert stops.next_step(parent["id"], stop) is None
    assert f"#{child['id']}" in stops.what_to_do(stop)
    # The session hears of the failed late check, naming the fix, and of the fix's own ending later.
    heard = store.claim_unreported(SESSION, via="test")
    assert [t["id"] for t in heard] == [parent["id"]]
    assert heard[0]["finished_data"]["stop"]["fix"] == child["id"]


def test_a_late_check_failing_after_its_branch_was_merged_starts_the_fix_from_the_current_branch(
        git_repo, store, fixing):
    script = MergingScript(passing(), check("fail", [BUG]), write="app.py", repo=git_repo)
    report, parent = _failed(git_repo, store, script)
    child = _child(store, report.task_id)
    options = json.loads(child["options"])
    assert "base" not in options  # a worktree starts from the checkout's HEAD, which holds the merge
    assert "already in main" in child["body"]
    assert child["session_id"] == SESSION
    assert (git_repo / "app.py").read_text() == "attempt 1\n"
    # The sweep for landed work leaves the findings unheard alone, then takes the task off once they were heard.
    assert stops.landed(store, git_repo) == []
    assert store.get_task(parent["id"])["status"] == "blocked"
    assert [t["id"] for t in store.claim_unreported(SESSION, via="test")] == [parent["id"]]
    assert stops.landed(store, git_repo) == [parent["id"]]


def test_the_fix_runs_once_and_a_second_failure_stops_for_the_person(git_repo, store, fixing):
    report, _ = _failed(git_repo, store)
    first = _child(store, report.task_id)
    again = Script(passing(), check("fail", [BUG]), write="other.py")
    run("fix the cart total", git_repo, store, Options(verify="true"), registry={}, launcher=again,
        classifier=kind("implement"), task_id=report.task_id, session_id=SESSION)
    stop = stops.of(store, store.get_task(report.task_id))
    assert stop.cause == "review"
    assert stop.extra["late_again"]
    assert "fix" not in stop.extra
    assert stops.waits_on(store, store.get_task(report.task_id)) == "person"
    assert [e["data"]["child"] for e in store.events_of(report.task_id, "late_fix")] == [first["id"]]
    # The fix is itself one: its own late failure queues nothing more.
    assert dispatch.fixed_before(store, first)
    assert dispatch.late_fix(store, first, "again", {"LOCKS_AUTOWORK": "on"}) is None


def test_with_autowork_off_a_failed_late_check_only_says_so(git_repo, store, fixing, monkeypatch):
    monkeypatch.setenv("LOCKS_AUTOWORK", "off")
    report, parent = _failed(git_repo, store)
    stop = stops.of(store, parent)
    assert stop.cause == "review"
    assert "fix" not in stop.extra
    assert not store.events_of(report.task_id, "late_fix")
    assert stops.next_step(parent["id"], stop) == f"locks resume {parent['id']}"
    assert fixing == []
    assert [t["id"] for t in store.claim_unreported(SESSION, via="test")] == [parent["id"]]


def test_a_passing_late_check_queues_no_fix(git_repo, store, fixing):
    report, parent = _failed(git_repo, store, Script(passing(), check("pass"), write="app.py"))
    assert parent["status"] == "done"
    assert not store.events_of(report.task_id, "late_fix")
    assert fixing == []

