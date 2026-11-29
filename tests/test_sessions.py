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
