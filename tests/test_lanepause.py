"""A lane never waits for a person who is not watching (`cauce.lanepause`): only dependents wait,
a pause that stays is bounded and said loudly, and a worker that timed out is resumed once."""
from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest

from cauce import acp, cli, config, dispatch, doctor, escalate, flow, hooks, lanepause, orchestrate, stops, surfaces
from cauce.escalate import Attempt, Decision, Failure, Move
from cauce.matrix import Cell
from cauce.store import Store
from cauce.ui import api

from .test_orchestrate import bad, kind, ok

NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)


def _stopped(store: Store, repo: str = "r", *, cause: str = "environment", status: str = "blocked") -> dict:
    """A dispatched task that stopped with `cause`, as the run records it."""
    task = store.create_task("what was asked", status=status, source="cauce", repo=repo, cwd="/x", dispatched=1)
    stops.record(store, task["id"], stops.Stop(cause, "it stopped"))
    return task


def _paused(store: Store, task: dict, minutes: int, repo: str = "r") -> None:
    store.pause_lane(repo, f"task #{task['id']} ended {task['status']}: it stopped")
    stamp = (NOW - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    store._conn.execute("UPDATE lanes SET updated_at = ? WHERE repo = ?", (stamp, repo))


# --- 1. only dependents wait ---------------------------------------------------------------


def test_surfaces_touch_only_when_something_shows_it():
    assert surfaces.touch(["src/a.py"], ["src/**"])
    assert surfaces.touch(["src/x/**"], ["src/**"])
    assert not surfaces.touch(["src/a.py"], ["docs/**"])
    assert not surfaces.touch([], ["src/**"])
    assert not surfaces.touch(["src/a.py"], [])  # nothing named: no


def test_a_blocked_task_leaves_the_lane_open_for_queued_work_that_does_not_depend_on_it(store: Store):
    stopped = _stopped(store)
    store.enqueue("add a dry-run flag to docs/usage.md", repo="r", cwd="/x")
    store.enqueue("something that names no file", repo="r", cwd="/x")
    assert lanepause.hold(store, stopped, f"task #{stopped['id']} ended blocked: x", ["src/api/users.py"]) is False
    assert not any(lane["paused"] for lane in store.lanes())


def test_a_queued_task_that_names_a_file_the_stopped_one_changed_waits_and_only_it(store: Store):
    stopped = _stopped(store)
    dependent = store.enqueue("fix the validation in src/api/users.py", repo="r", cwd="/x")
    assert lanepause.hold(store, stopped, f"task #{stopped['id']} ended blocked: x", ["src/api/users.py"]) is True
    lane = store.lanes()[0]
    assert lane["paused"]
    assert f"task #{stopped['id']} " in lane["reason"]
    assert [t["id"] for t in lanepause.overlapping(store, stopped, ["src/api/users.py"])] == [dependent["id"]]


def test_work_queued_after_the_stopped_task_waits_by_its_hold_not_by_the_lane(store: Store):
    stopped = _stopped(store)
    store.enqueue("then edit src/api/users.py", repo="r", cwd="/x",
                  options={"after": {"task": stopped["id"]}})
    assert lanepause.hold(store, stopped, f"task #{stopped['id']} ended blocked: x", ["src/api/users.py"]) is False
    assert not any(lane["paused"] for lane in store.lanes())  # its hold keeps it back already


def test_a_dispatcher_goes_on_with_unrelated_work_after_a_task_stops(git_repo, store: Store):
    """The case this guards: one blocked task left thirteen unrelated ones idle for hours."""
    key = str(git_repo.resolve())
    for text in ("first", "second", "third"):
        store.enqueue(text, repo=key, cwd=str(git_repo))
    report = flow.work(store, runner=_runner([bad(Failure.SPEC_BUG, "cannot be done"), ok(), ok()]))
    assert [r.status for r in report.ran] == ["replan", "done", "done"]
    assert not any(lane["paused"] for lane in store.lanes())


class _Waited(Exception):
    """The dispatcher reached its wait: what the test came to see."""


def test_a_dispatcher_pauses_the_lane_when_the_next_task_names_what_the_stopped_one_changed(git_repo, store: Store):
    key = str(git_repo.resolve())
    store.enqueue("rewrite README.md", repo=key, cwd=str(git_repo))
    store.enqueue("then fix the badge in README.md", repo=key, cwd=str(git_repo))

    def wait() -> None:
        raise _Waited

    with pytest.raises(_Waited):  # the lane opens by itself later: the dispatcher waits for it, not leave
        flow.work(store, runner=_runner([bad(Failure.SPEC_BUG, "cannot be done")]), pause=wait)
    lane = store.lanes()[0]
    assert lane["paused"]
    assert lane["queued"] == 1


# --- 2. a pause is bounded and loud --------------------------------------------------------


def test_a_pause_past_its_limit_opens_by_itself_and_says_so_on_the_task(store: Store):
    stopped = _stopped(store)
    store.enqueue("waiting", repo="r", cwd="/x")
    _paused(store, stopped, minutes=5)
    assert lanepause.thaw(store, os.environ, now=NOW) == []
    assert store.lanes()[0]["paused"]
    _paused(store, stopped, minutes=16)
    assert lanepause.thaw(store, os.environ, now=NOW) == ["r"]
    assert not store.lanes()[0]["paused"]
    opened = store.events_of(stopped["id"], "lane_unpaused")[0]["data"]
    assert opened["repo"] == "r"
    assert opened["queued"] == 1
    assert opened["minutes"] == 16


def test_the_limit_is_a_setting(store: Store, monkeypatch):
    assert config.lane_unpause_minutes(os.environ) == 15 == config.DEFAULTS["lane_unpause_minutes"]
    monkeypatch.setenv("CAUCE_LANE_UNPAUSE_MINUTES", "3")
    stopped = _stopped(store)
    store.enqueue("waiting", repo="r", cwd="/x")
    _paused(store, stopped, minutes=4)
    assert lanepause.thaw(store, os.environ, now=NOW) == ["r"]
    monkeypatch.setenv("CAUCE_LANE_UNPAUSE_MINUTES", "soon")  # not a number: the default
    assert config.lane_unpause_minutes(os.environ) == 15
    assert config.minutes_word("0") is None


def test_the_limit_is_set_from_the_command_line_and_refuses_what_is_no_number(capsys, _isolated_home):
    assert cli.main(["config", "lane_unpause_minutes", "30"]) == 0
    assert "lane_unpause_minutes = 30" in capsys.readouterr().out
    assert config.lane_unpause_minutes({"CAUCE_HOME": str(_isolated_home)}) == 30
    assert cli.main(["config", "lane_unpause_minutes", "never"]) == 1
    assert "whole number of minutes" in capsys.readouterr().err


def test_a_pause_that_needs_the_persons_grant_never_opens_by_itself(store: Store):
    stopped = _stopped(store, cause="permission")
    store.enqueue("waiting", repo="r", cwd="/x")
    _paused(store, stopped, minutes=600)
    assert lanepause.thaw(store, os.environ, now=NOW) == []
    assert store.lanes()[0]["paused"]
    pause = lanepause.of(store, "r")
    assert pause.person == "permission"
    assert pause.opens_at is None
    assert "waits on you (permission" in pause.line(NOW)
    assert "PAUSED for 600 min" in pause.line(NOW)


def test_the_dispatcher_loop_waits_while_a_lane_it_paused_is_about_to_open(git_repo, store: Store):
    key = str(git_repo.resolve())
    store.enqueue("rewrite README.md", repo=key, cwd=str(git_repo))
    store.enqueue("then fix the badge in README.md", repo=key, cwd=str(git_repo))
    clock = [datetime.now(UTC)]
    waits = []

    def wait() -> None:
        waits.append(1)
        clock[0] += timedelta(minutes=8)

    report = flow.work(store, runner=_runner([bad(Failure.SPEC_BUG, "cannot be done"), ok()]),
                       clock=lambda: clock[0], pause=wait)
    assert [r.status for r in report.ran] == ["replan", "done"]
    assert len(waits) == 2
    assert not any(lane["paused"] for lane in store.lanes())


def test_the_hooks_revive_opens_a_lane_past_its_limit_before_looking_for_work(store: Store, tmp_path, monkeypatch):
    monkeypatch.setenv("CAUCE_AUTOWORK", "on")
    stopped = _stopped(store)
    store.enqueue("waiting", repo="r", cwd=str(tmp_path))
    store.pause_lane("r", f"task #{stopped['id']} ended blocked: x")
    store._conn.execute("UPDATE lanes SET updated_at = '2000-01-01T00:00:00+00:00'")
    started: list[object] = []
    assert dispatch.revive(store, tmp_path, os.environ, popen=lambda *a, **kw: started.append(a)) == ["r"]
    assert not store.lanes()[0]["paused"]
    assert started


def test_a_queued_row_says_its_lane_is_paused_and_when_it_opens(store: Store):
    stopped = _stopped(store)
    waiting = store.enqueue("waiting", repo="r", cwd="/x")
    store.pause_lane("r", f"task #{stopped['id']} ended blocked: x")
    assert "its lane is paused and opens by itself in" in dispatch.waiting(store, waiting)
    other = _stopped(store, "q", cause="approval")
    row = store.enqueue("waiting", repo="q", cwd="/x")
    store.pause_lane("q", f"task #{other['id']} ended needs_approval: x")
    assert "waits on you (approval" in dispatch.waiting(store, row)


def test_the_stop_notice_tells_the_session_loudly_that_the_lane_is_paused(store: Store):
    stopped = _stopped(store)
    store.enqueue("waiting", repo="r", cwd="/x")
    store.pause_lane("r", f"task #{stopped['id']} ended blocked: x")
    said = hooks._lane_pause(store, "r")
    assert "PAUSED" in said
    assert "cauce lanes --unpause r" in said
    assert hooks._lane_pause(store, "elsewhere") == ""


def test_cauce_tasks_and_lanes_lead_with_the_pause(store: Store, capsys, monkeypatch):
    stopped = _stopped(store, "/repo")
    store.enqueue("waiting", repo="/repo", cwd="/x")
    store.pause_lane("/repo", f"task #{stopped['id']} ended blocked: x")
    monkeypatch.setattr(cli, "_repo_key", lambda args: None)
    monkeypatch.setattr(Store, "open", classmethod(lambda cls: store))
    monkeypatch.setattr(store, "close", lambda: None)
    assert cli.main(["tasks"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("⚠ lane /repo is PAUSED")
    assert "opens by itself in" in out
    assert cli.main(["lanes"]) == 0
    assert "1 queued not starting, it opens by itself in" in capsys.readouterr().out


def test_the_board_carries_the_pause_for_its_alert(store: Store):
    stopped = _stopped(store)
    store.enqueue("waiting", repo="r", cwd="/x")
    store.pause_lane("r", f"task #{stopped['id']} ended blocked: x")
    lane = next(lane for lane in api.board(store)["queued"] if lane["repo"] == "r")
    assert lane["pause"]["queued"] == 1
    assert "PAUSED" in lane["pause"]["line"]
    assert lane["pause"]["person"] is None
    assert api.board(store)["queued"][0]["paused"] is True


def test_acp_ends_a_prompt_with_the_paused_lane_of_its_folder(store: Store, tmp_path, monkeypatch):
    from cauce import repo

    key = repo.key(tmp_path)
    stopped = _stopped(store, key)
    store.enqueue("waiting", repo=key, cwd=str(tmp_path))
    store.pause_lane(key, f"task #{stopped['id']} ended blocked: x")
    monkeypatch.setattr(Store, "open", classmethod(lambda cls: store))
    monkeypatch.setattr(store, "close", lambda: None)
    assert acp.lane_notice(str(tmp_path)).startswith("⚠ lane ")
    assert "PAUSED" in acp.lane_notice(str(tmp_path))
    store.unpause_lane(key)
    assert acp.lane_notice(str(tmp_path)) == ""


def test_doctor_names_a_lane_paused_past_its_limit_with_work_idle_behind_it(store: Store):
    stopped = _stopped(store, cause="permission")
    store.enqueue("waiting", repo="r", cwd="/x")
    _paused(store, stopped, minutes=5)
    assert [f for f in doctor.check(store, now=NOW) if f.rule == "lane-paused-with-queued-work"] == []
    _paused(store, stopped, minutes=40)
    found = [f for f in doctor.check(store, now=NOW) if f.rule == "lane-paused-with-queued-work"]
    assert len(found) == 1
    assert found[0].severity == doctor.BROKEN
    assert found[0].fix == "cauce lanes --unpause r"
    assert "1 queued task(s) sit idle" in found[0].what
    assert "waits on you (permission" in found[0].what
    store.unpause_lane("r")
    assert [f for f in doctor.check(store, now=NOW) if f.rule == "lane-paused-with-queued-work"] == []


# --- 3. a timeout is resumed once with more time --------------------------------------------


def test_a_worker_that_timed_out_with_nothing_changed_is_flagged_and_its_block_is_a_timeout():
    from cauce import launch

    cell = Cell("sonnet", "high")
    timed = Attempt(cell, 30, False, Failure.ENVIRONMENT, "the worker exceeded its 1800s timeout", transient=True,
                    timed_out=True)
    blocked = Decision(Move.BLOCKED, reason="the environment failed twice; fix it, then resume")
    assert orchestrate._cause(blocked, timed) == "timeout"
    assert orchestrate._cause(blocked, Attempt(cell, 30, False, Failure.ENVIRONMENT, "x")) == "environment"
    assert escalate.decide([cell], [timed, timed]).move is Move.BLOCKED
    assert launch.timeout_for(stops.RESUME_TURNS) > launch.DEFAULT_TIMEOUT_S  # more turns are more time


def test_the_launcher_marks_a_timeout_that_changed_nothing(tmp_path):
    import subprocess

    from .test_launch import spec

    def slow(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 1)

    from cauce import launch

    result = launch.run(spec(tmp_path, timeout_s=1), runner=slow)
    assert result.failure is Failure.ENVIRONMENT
    assert result.transient
    assert result.timed_out


def test_a_timeout_block_is_resumed_once_on_its_own_with_more_time(store: Store, tmp_path, monkeypatch):
    monkeypatch.setenv("CAUCE_AUTOWORK", "on")
    task = store.create_task("slow", status="blocked", source="cauce", cwd=str(tmp_path), session_id="s")
    stops.record(store, task["id"], stops.Stop("timeout", "the worker exceeded its 1800s timeout"))
    started: list[list[str]] = []
    assert dispatch.recover(store, tmp_path, os.environ, popen=lambda argv, **kw: started.append(argv)) == [task["id"]]
    assert started[0][-3:] == ["--unattended", "--max-turns", str(stops.RESUME_TURNS)]
    assert store.events_of(task["id"], "auto_resumed")[0]["data"]["cause"] == "timeout"
    # Once: it timed out again, and now it is the orchestrator's.
    assert dispatch.recover(store, tmp_path, os.environ, popen=lambda argv, **kw: started.append(argv)) == []
    assert len(started) == 1
    # A block that is the environment's own (a wall the worker named) is no timeout: a person looks.
    other = store.create_task("wall", status="blocked", source="cauce", cwd=str(tmp_path))
    stops.record(store, other["id"], stops.Stop("environment", "node is too old"))
    assert dispatch.recover(store, tmp_path, os.environ, popen=pytest_fail) == []


def pytest_fail(*a, **kw):
    raise AssertionError("an environment wall is no timeout: nothing resumes it")


# --- helpers -------------------------------------------------------------------------------


def _runner(results):
    from cauce.orchestrate import run

    results = list(results)

    def runner(text, where, store, options, **kw):
        return run(text, where, store, options, registry={}, launcher=lambda spec: results.pop(0),
                   classifier=kind("implement"), adapters=[], **kw)

    return runner
