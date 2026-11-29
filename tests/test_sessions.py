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
