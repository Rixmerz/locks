"""The independent check that runs after a task's ending (`late_verifier`), read back: whether it is
still running, what it said, and the exit code that tells a script which. The dispatcher that ran
`locks run` has its answer from the store (`locks verdict N`), never from a notice it might miss."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping
from typing import Any

from locks.store import Store
from locks.text import clip

#: `locks verdict`'s exits: the check passed, it found a blocker, it has not said yet, it never will.
EXIT_PASSED, EXIT_FAILED, EXIT_RUNNING, EXIT_NONE = 0, 1, 6, 7
#: How long `locks verdict --wait` waits when no number of seconds is given.
WAIT_DEFAULT = 900
POLL = 2.0

PASSED, FAILED, RUNNING, UNDECIDED, LOST = "passed", "failed", "running", "undecided", "lost"
EXITS = {PASSED: EXIT_PASSED, FAILED: EXIT_FAILED, RUNNING: EXIT_RUNNING, UNDECIDED: EXIT_NONE, LOST: EXIT_NONE}


def command(task_id: int) -> str:
    """The exact command that returns a late check's verdict, as the run's ending prints it."""
    return f"locks verdict {task_id} --wait"


def _alive(pid: Any) -> bool:
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, ValueError, TypeError):
        return False
    except PermissionError:
        return True
    return True


def read(store: Store, task_id: int) -> dict[str, Any] | None:
    """The state of the task's latest late independent check, None for a task that never deferred one.

    `running`: deferred, no verdict yet (and the process that started it, when it said, is alive);
    `lost`: it started and its process is gone with no verdict; `passed`, `failed` (a blocker
    reopened the task), `undecided` (it ran and decided nothing, or could not run: the pass stands on
    locks' own check)."""
    deferred = store.events_of(task_id, "verifier_deferred")
    if not deferred:
        return None
    since = deferred[-1]["id"]
    verdicts = [e for e in store.events_of(task_id, "verified") if e["id"] > since and (e["data"] or {}).get("late")]
    out: dict[str, Any] = {"task": task_id, "command": command(task_id)}
    if not verdicts:
        started = [e for e in store.events_of(task_id, "late_check_started") if e["id"] > since]
        pid = (started[-1]["data"] or {}).get("pid") if started else None
        lost = pid is not None and not _alive(pid)
        return {**out, "state": LOST if lost else RUNNING,
                "summary": "its process ended without a verdict" if lost else "the check has not said yet"}
    data = verdicts[-1]["data"] or {}
    if data.get("undecided") or data.get("passed") is None:
        state = UNDECIDED
    else:
        state = PASSED if data.get("passed") else FAILED
    return {**out, "state": state, "blocking": int(data.get("blocking") or 0), "cell": data.get("cell") or "",
            "cost_usd": float(data.get("cost_usd") or 0), "verdict": data.get("verdict") or "",
            "summary": clip(str(data.get("undecided") or data.get("summary") or ""), 300),
            "blockers": [str(b.get("what") or b)[:300] if isinstance(b, Mapping) else str(b)[:300]
                         for b in (data.get("blockers") or ())][:10]}


def line(info: Mapping[str, Any]) -> str:
    """One line: `late check of #N: passed|failed|...`, with what it needs said."""
    state, n = info["state"], info["task"]
    if state == RUNNING:
        return f"late check of #{n}: still running; `{info['command']}` returns its verdict"
    if state == LOST:
        return f"late check of #{n}: lost, its process ended without a verdict; the pass stands on locks' own check"
    if state == UNDECIDED:
        return (f"late check of #{n}: undecided ({info.get('summary') or 'no verdict'}); "
                "the pass stands on locks' own check")
    cell = f" at {info['cell']}" if info.get("cell") else ""
    if state == FAILED:
        return (f"late check of #{n}: failed{cell}, {info['blocking']} blocker(s); "
                f"the task is open again: `locks show {n}`")
    return f"late check of #{n}: passed{cell}"


def wait(store_open: Callable[[], Store], task_id: int, seconds: float, *,
         sleep: Callable[[float], None] = time.sleep) -> dict[str, Any] | None:
    """`read`, polled until it is no longer `running` or `seconds` pass; a store opened per read, so a
    waiting command never holds the database across the sleeps."""
    end = time.monotonic() + seconds
    while True:
        store = store_open()
        try:
            info = read(store, task_id)
        finally:
            store.close()
        if info is None or info["state"] != RUNNING or time.monotonic() >= end:
            return info
        sleep(min(POLL, max(0.0, end - time.monotonic())))


def render(info: Mapping[str, Any] | None, task_id: int) -> tuple[str, int]:
    """What `locks verdict` prints (one line, then the JSON) and its exit code."""
    if info is None:
        body = {"task": task_id, "state": "none", "summary": "no independent check was deferred for this task"}
        return f"late check of #{task_id}: none (the task's independent check, if any, ran before its ending)\n" \
               + json.dumps(body, ensure_ascii=False), EXIT_NONE
    return line(info) + "\n" + json.dumps(info, ensure_ascii=False), EXITS[info["state"]]


def mark(status: str, info: Mapping[str, Any] | None) -> str:
    """A `done` task's status as a list row says it while its late check is out or has failed; any
    other status as it is (a task the late check reopened is `blocked`, and says so itself)."""
    if status != "done" or info is None:
        return status
    return {RUNNING: "done, late check running", FAILED: "done, late check failed"}.get(info["state"], status)
