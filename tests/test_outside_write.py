"""A worker that writes outside its worktree is told of after the attempt, as a warning and an event: the
main checkout against a snapshot taken before the launch, and the paths its Write/Edit calls named."""
from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime

import pytest

from locks import outside
from locks.launch import WorkerResult
from locks.orchestrate import Options, run

from .test_orchestrate import Script, kind, ok


class Stray(Script):
    """A launcher whose worker also writes where it should not: `outside` is called with the spec."""

    def __init__(self, *results, outside, write="app.py"):
        super().__init__(*results, write=write)
        self.outside = outside

    def __call__(self, spec):
        got = super().__call__(spec)
        self.outside(spec)
        return got


def _run(git_repo, store, launcher, **options):
    return run("fix the greeting", git_repo, store, Options(verify="true", **options), registry={},
               launcher=launcher, classifier=kind("implement"))


def test_a_file_written_in_the_main_checkout_is_named_in_a_warning_and_an_event(git_repo, store):
    launcher = Stray(ok(), outside=lambda spec: (git_repo / "stray.txt").write_text("not here\n"))
    report = _run(git_repo, store, launcher)
    assert report.status == "done"  # a warning, never a failure
    event = store.last_event(report.task_id, "outside_write")["data"]
    assert event["seq"] == 1 and event["checkout"] == ["stray.txt"] and event["tools"] == []
    line = next(w for w in report.warnings if "wrote outside its worktree" in w)
    assert "stray.txt" in line and "does not prevent it" in line and "no sandbox" in line
    assert f"⚠ {line}" in report.text()
    assert line in store.last_event(report.task_id, "finished")["data"]["warnings"]


def test_a_commit_on_the_main_checkouts_branch_is_named_by_its_files(git_repo, store):
    def commit(spec):
        (git_repo / "sneaky.txt").write_text("x\n")
        subprocess.run(["git", "add", "sneaky.txt"], cwd=git_repo, check=True)
        subprocess.run(["git", "commit", "-qm", "outside"], cwd=git_repo, check=True)

    report = _run(git_repo, store, Stray(ok(), outside=commit))
    assert store.last_event(report.task_id, "outside_write")["data"]["checkout"] == ["sneaky.txt"]


def test_what_was_already_dirty_in_the_checkout_and_the_workers_own_files_are_no_outside_write(git_repo, store):
    (git_repo / "mine.txt").write_text("the person's, there before the run\n")
    report = _run(git_repo, store, Script(ok(), write="app.py"))
    assert report.status == "done" and not store.events_of(report.task_id, "outside_write")
    assert not [w for w in report.warnings if "outside" in w]


def _transcript(tmp_path, monkeypatch, session, calls):
    config = tmp_path / "claude-config"
    folder = config / "projects" / "p"
    folder.mkdir(parents=True)
    now = datetime.now(UTC).isoformat()
    lines = [{"type": "assistant", "timestamp": now,
              "message": {"content": [{"type": "tool_use", "id": f"t{i}", "name": name, "input": args}]}}
             for i, (name, args) in enumerate(calls)]
    (folder / f"{session}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    return config


def test_paths_outside_the_worktree_named_in_write_and_edit_calls_are_reported(git_repo, store, tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere" / "notes.txt"
    main_file = git_repo / "README.md"

    def calls(spec):
        inside = spec.target_dir / "app.py"
        config = _transcript(tmp_path, monkeypatch, "sess-1", [
            ("Write", {"file_path": str(inside), "content": "x"}),
            ("Write", {"file_path": str(elsewhere), "content": "x"}),
            ("Edit", {"file_path": str(main_file), "old_string": "a", "new_string": "b"}),
            ("Read", {"file_path": "/etc/hostname"}),
            ("Write", {"file_path": str(tmp_path / "claude-config" / "plans" / "p.md"), "content": "x"}),
        ])
        assert config.is_dir()

    result = WorkerResult(True, None, "done", evidence="1 passed", cost_usd=0.1, session_id="sess-1")
    report = _run(git_repo, store, Stray(result, outside=calls))
    event = store.last_event(report.task_id, "outside_write")["data"]
    assert event["tools"] == [str(elsewhere), str(main_file)] and event["tools_total"] == 2
    assert event["checkout"] == []
    assert "Write/Edit calls named paths outside the worktree" in report.warnings[0]
    assert str(elsewhere) in report.warnings[0] and "inside" not in report.warnings[0]


def test_a_path_a_link_in_the_worktree_leads_to_the_checkout_is_outside(tmp_path):
    root, shared = tmp_path / "wt", tmp_path / "checkout" / "node_modules"
    root.mkdir()
    shared.mkdir(parents=True)
    (root / "node_modules").symlink_to(shared)
    assert outside._under(str(root / "src" / "a.py"), root)
    assert not outside._under(str(root / "node_modules" / "dep.js"), root)
    assert not outside._under(str(tmp_path / "other.txt"), root)
    assert not outside._under(str(root / ".." / "other.txt"), root)


def test_the_warning_says_what_it_cannot_see(tmp_path):
    line = outside.warning(2, {"checkout": [f"f{i}.txt" for i in range(12)], "tools": []}, tmp_path)
    assert "attempt 2" in line and "and 4 more" in line and "locks cannot tell who" in line
    assert "does not see a path a shell command wrote" in line


def test_a_run_with_no_worktree_has_no_outside_to_compare(git_repo, store):
    report = run("fix the greeting", git_repo, store, Options(verify="true", isolate=False), registry={},
                 launcher=Stray(ok(), outside=lambda spec: (git_repo / "x.txt").write_text("x")),
                 classifier=kind("implement"))
    assert not store.events_of(report.task_id, "outside_write")


@pytest.mark.parametrize("bad_git", [True])
def test_a_detection_that_fails_never_fails_the_run(git_repo, store, monkeypatch, bad_git):
    monkeypatch.setattr(outside, "find", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    report = _run(git_repo, store, Script(ok(), write="app.py"))
    assert report.status == "done"
    assert "boom" in store.last_event(report.task_id, "outside_write_error")["data"]["error"]
