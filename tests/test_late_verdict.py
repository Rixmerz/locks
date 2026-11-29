"""The late independent check as the dispatcher that ran the task hears it: the ending names the command,
`locks verdict` returns the verdict with a distinct exit per state, and the lists never read a task whose
late check is out or failed as plain done."""
from __future__ import annotations

import json
import os

import pytest

from locks import cli
from locks import late as late_mod
from locks.orchestrate import Options, run

from .test_checking import BUG, check, out_of_turns, passing
from .test_orchestrate import Script, kind


@pytest.fixture
def late_on(monkeypatch):
    """The independent check after the ending, run inline (the process that would detach it is the test's own)."""
    monkeypatch.setenv("LOCKS_VERIFIER", "on")
    monkeypatch.setenv("LOCKS_OVERLAP", "off")
    monkeypatch.setenv("LOCKS_LATE_VERIFIER", "on")


@pytest.fixture
def early(monkeypatch):
    monkeypatch.setenv("LOCKS_VERIFIER", "on")
    monkeypatch.setenv("LOCKS_OVERLAP", "off")
    monkeypatch.setenv("LOCKS_LATE_VERIFIER", "off")


def _ran(git_repo, store, *verdicts):
    script = Script(passing(), *verdicts, write="app.py")
    return run("fix the cart total", git_repo, store, Options(verify="true"), registry={}, launcher=script,
               classifier=kind("implement"))


def _verdict(capsys, *args) -> tuple[int, str, dict]:
    code = cli.main(["verdict", *args])
    first, _, rest = capsys.readouterr().out.partition("\n")
    return code, first, json.loads(rest)


def test_the_ending_names_the_exact_command_that_returns_the_late_verdict(git_repo, store, late_on):
    report = _ran(git_repo, store, check("pass"))
    text = report.text()
    assert report.late_check and f"`locks verdict {report.task_id} --wait`" in text
    assert "still running" in text and "exit 0 passed, 1 failed, 6 still running" in text


def test_verdict_passed_exits_zero_with_one_line_and_json(git_repo, store, late_on, capsys):
    report = _ran(git_repo, store, check("pass"))
    code, line, body = _verdict(capsys, str(report.task_id))
    assert code == late_mod.EXIT_PASSED == 0
    assert line.startswith(f"late check of #{report.task_id}: passed") and "\n" not in line
    assert body["state"] == "passed" and body["blocking"] == 0 and body["cost_usd"] == pytest.approx(0.05)


def test_verdict_failed_exits_one_and_names_the_blockers(git_repo, store, late_on, capsys):
    report = _ran(git_repo, store, check("fail", [BUG]))
    code, line, body = _verdict(capsys, str(report.task_id))
    assert code == late_mod.EXIT_FAILED == 1
    assert "failed" in line and "1 blocker" in line
    assert body["state"] == "failed" and body["blocking"] == 1 and "drops the last item" in body["blockers"][0]


def test_verdict_while_the_check_is_out_exits_six_and_wait_gives_up_at_its_limit(git_repo, store, late_on, capsys):
    report = _ran(git_repo, store, check("pass"))
    tid = report.task_id
    # The check has not said yet: its verdict and the process note are as before it ran.
    store._conn.execute("DELETE FROM events WHERE task_id = ? AND kind IN ('verified', 'late_check_started')", (tid,))
    store._conn.commit()
    code, line, body = _verdict(capsys, str(tid))
    assert code == late_mod.EXIT_RUNNING == 6 and "still running" in line and f"locks verdict {tid} --wait" in line
    assert body["state"] == "running"
    code, _, body = _verdict(capsys, str(tid), "--wait", "0")
    assert code == 6 and body["state"] == "running"


def test_wait_returns_as_soon_as_the_verdict_lands(git_repo, store, late_on):
    report = _ran(git_repo, store, check("fail", [BUG]))
    tid = report.task_id
    verified = store.last_event(tid, "verified")
    store._conn.execute("DELETE FROM events WHERE id = ?", (verified["id"],))
    store._conn.commit()
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        from locks.store import Store
        s = Store.open()
        try:
            s.add_event(tid, "verified", **{**verified["data"]})
        finally:
            s.close()

    from locks.store import Store
    info = late_mod.wait(Store.open, tid, 60, sleep=sleep)
    assert info["state"] == "failed" and len(sleeps) == 1


def test_a_check_whose_process_is_gone_is_lost_never_running(git_repo, store, late_on, capsys):
    report = _ran(git_repo, store, check("pass"))
    tid = report.task_id
    store._conn.execute("DELETE FROM events WHERE task_id = ? AND kind = 'verified'", (tid,))
    store._conn.execute("DELETE FROM events WHERE task_id = ? AND kind = 'late_check_started'", (tid,))
    store._conn.commit()
    store.add_event(tid, "late_check_started", seq=1, pid=2 ** 22 + 12345)
    code, line, body = _verdict(capsys, str(tid))
    assert code == late_mod.EXIT_NONE == 7 and body["state"] == "lost" and "lost" in line
    store.add_event(tid, "late_check_started", seq=1, pid=os.getpid())
    assert _verdict(capsys, str(tid))[0] == 6


def test_a_task_with_no_late_check_has_none_to_return(git_repo, store, capsys, early):
    report = run("fix the cart total", git_repo, store, Options(verify="true"), registry={},
                 launcher=Script(passing(), check("pass"), write="app.py"), classifier=kind("implement"))
    code, line, body = _verdict(capsys, str(report.task_id))
    assert code == 7 and body["state"] == "none" and "none" in line
    assert cli.main(["verdict", "99999"]) == 2


def test_an_undecided_late_check_exits_seven_and_the_pass_stands(git_repo, store, late_on, capsys):
    report = _ran(git_repo, store, out_of_turns(), out_of_turns(0.1))
    code, line, body = _verdict(capsys, str(report.task_id))
    assert code == 7 and body["state"] == "undecided" and "locks' own check" in line
    assert store.get_task(report.task_id)["status"] == "done"


def test_show_and_the_list_mark_a_done_task_whose_late_check_is_out_or_failed(git_repo, store, late_on, capsys):
    report = _ran(git_repo, store, check("pass"))
    tid = report.task_id
    cli.main(["show", str(tid)])
    assert f"late check of #{tid}: passed" in capsys.readouterr().out
    cli.main(["tasks", "--repo", str(git_repo)])
    row = next(ln for ln in capsys.readouterr().out.splitlines() if ln.startswith(f"#{tid}"))
    assert " done " in row and "late check" not in row  # a passed late check leaves a plain done
    # Out: no verdict yet.
    verified = store.last_event(tid, "verified")
    store._conn.execute("DELETE FROM events WHERE id = ?", (verified["id"],))
    store._conn.commit()
    cli.main(["tasks", "--repo", str(git_repo)])
    row = next(ln for ln in capsys.readouterr().out.splitlines() if ln.startswith(f"#{tid}"))
    assert "done, late check running" in row
    # Failed while the task still stands as done (the reopen did not land): never plain done.
    store.add_event(tid, "verified", **{**verified["data"], "passed": False, "blocking": 1, "verdict": "fail",
                                         "blockers": [BUG]})
    assert store.get_task(tid)["status"] == "done"
    cli.main(["tasks", "--repo", str(git_repo)])
    row = next(ln for ln in capsys.readouterr().out.splitlines() if ln.startswith(f"#{tid}"))
    assert "done, late check failed" in row
    cli.main(["show", str(tid)])
    assert f"late check of #{tid}: failed" in capsys.readouterr().out
