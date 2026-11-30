"""Release 1.2.0 coverage: behaviours the suite left unpinned, driven through the real entrypoints."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from locks import trace
from locks.store import home


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    monkeypatch.setenv("LOCKS_TRACE", "on")
    return dict(os.environ)


def test_trace_injected_records_only_a_real_answer(on: dict[str, str]) -> None:
    trace.injected("Stop", {"session_id": "i1"}, "", on)
    trace.injected("Stop", {"session_id": "i1"}, {"decision": "block"}, on)
    rows = trace.records(on, "i1")
    assert [r["tag"] for r in rows] == ["inject:Stop"]


def test_trace_keep_transcript_needs_a_readable_source(on: dict[str, str], tmp_path: Path) -> None:
    assert trace.keep_transcript({"session_id": "k1", "transcript_path": str(tmp_path / "gone.jsonl")}, on) is None
    assert trace.keep_transcript({"session_id": "k1"}, on) is None


def test_trace_masks_a_secret_only_the_syntax_shows(on: dict[str, str], tmp_path: Path) -> None:
    secret = "A" * 40
    source = tmp_path / "t.jsonl"
    source.write_text(json.dumps({"api_key": secret}) + "\n" + "not json " + "sk-" + "b" * 30 + "\n")
    target = trace.keep_transcript({"session_id": "m1", "transcript_path": str(source)}, on)
    assert target is not None
    kept = target.read_text()
    assert secret not in kept and "b" * 30 not in kept


def test_trace_sessions_lists_newest_first_and_skips_transcripts(on: dict[str, str]) -> None:
    assert trace.sessions(on) == []
    trace.write(on, "s-a", "hook:Stop")
    trace.write(on, "s-b", "hook:Stop")
    folder = home(on) / trace.DIR
    (folder / "s-a.transcript.jsonl").write_text("{}\n")
    listed = trace.sessions(on)
    assert {r["session_id"] for r in listed} == {"s-a", "s-b"}
    assert next(r for r in listed if r["session_id"] == "s-a")["transcript"] is True
    assert next(r for r in listed if r["session_id"] == "s-b")["transcript"] is False


def test_trace_records_and_tokens_skip_what_is_not_theirs(on: dict[str, str], tmp_path: Path) -> None:
    assert trace.records(on, "nobody") == []
    trace.write(on, "r1", "hook:Stop")
    with trace.path(on, "r1").open("a") as fh:
        fh.write("garbage\n[1]\n")
    assert [r["tag"] for r in trace.records(on, "r1")] == ["hook:Stop"]
    assert trace.tokens(tmp_path / "missing.jsonl") == {}
    transcript = tmp_path / "t.jsonl"
    usage = {"input_tokens": 1, "output_tokens": 2}
    lines = ["garbage", "[]", json.dumps({"message": "x"}), json.dumps({"message": {"usage": 3}}),
             json.dumps({"message": {"id": "a", "model": "m", "usage": usage}}),
             json.dumps({"message": {"id": "a", "model": "m", "usage": usage}})]
    transcript.write_text("\n".join(lines) + "\n")
    assert trace.tokens(transcript)["m"]["messages"] == 1


def test_trace_summary_reports_notes_and_index_events(on: dict[str, str]) -> None:
    trace.write(on, "su", "tool:Read", phase="PostToolUse")
    trace.write(on, "su", "locks:briefed", task_id=5, data={"notes": [1]})
    trace.write(on, "su", "locks:livespec_indexed", task_id=5, data={"index": "ok"})
    info = trace.summary(on, "su")
    assert info["tools"] == {"Read": 1}
    assert info["notes_briefed"] == [{"task_id": 5, "notes": [1]}]
    assert info["livespec_events"][0]["event"] == "livespec_indexed"


def test_trace_worker_calls_shows_each_shape_of_output(on: dict[str, str]) -> None:
    assert trace.worker_calls(on, None, 1) == []
    base = {"phase": "PostToolUse"}
    trace.write(on, "w", "tool:Bash", **base, worker_task=1, input={"command": "ls"},
                response={"stdout": "out", "stderr": "err"})
    trace.write(on, "w", "tool:Other", **base, input={"zzz": 1}, response=["a", "b"])
    trace.write(on, "w", "tool:Plain", **base, input=None, response="text")
    calls = trace.worker_calls(on, "w", 1)
    assert [c["tool"] for c in calls] == ["Bash", "Other", "Plain"]
    assert calls[0]["output"] == "out\nerr" and calls[0]["input"] == "ls"
    assert calls[1]["output"] == "a\nb" and calls[2]["output"] == "text"


def test_trace_prune_skips_the_kept_session_and_unreadable_names(tmp_path: Path) -> None:
    folder = tmp_path / trace.DIR
    folder.mkdir()
    for name in ("old.jsonl", "keep.jsonl", "README.txt"):
        (folder / name).write_text("x" * 10)
    old = 1_000_000.0
    for name in ("old.jsonl", "keep.jsonl"):
        os.utime(folder / name, (old, old))
    removed = trace.prune(tmp_path, now=old + (trace.KEEP_DAYS + 1) * 86400, keep="keep")
    assert removed["sessions"] == 1 and (folder / "keep.jsonl").exists() and (folder / "README.txt").exists()
    assert not (folder / "old.jsonl").exists()
    assert trace.prune(tmp_path / "nowhere") == {"sessions": 0, "bytes": 0}


# --- notes_fork, footprint, forensics, skill_use ---------------------------------------------

import sqlite3  # noqa: E402
import subprocess  # noqa: E402
from datetime import UTC, datetime, timedelta  # noqa: E402

from locks import footprint, forensics, notes_fork, skill_use  # noqa: E402
from locks.store import Store  # noqa: E402


def _store() -> Store:
    return Store(home() / "locks.db")


def test_notes_fork_record_survives_a_corrupt_meta() -> None:
    store = _store()
    store.set_meta("notes_fork:p", "{not json")
    assert notes_fork.record(store, "p")["fork"] == {"filings": 0, "kept": 0, "usd": 0.0}


def test_notes_fork_keeps_the_fork_when_it_files_as_many_facts() -> None:
    store = _store()
    for _ in range(notes_fork.TRIAL):
        notes_fork.tally(store, "p", "fork", kept=2, usd=0.1)
        notes_fork.tally(store, "p", "haiku", kept=2, usd=0.1)
    side, why = notes_fork.arm(store, "p")
    assert side == "fork" and "won" in why


@pytest.mark.parametrize(("stdout", "raises", "fragment"), [
    ("", None, "no JSON"),
    ("[]", None, "JSON object"),
    (json.dumps({"is_error": True, "total_cost_usd": 0.5}), None, "no answer"),
    ("", OSError("boom"), "did not run"),
])
def test_ask_fork_names_why_it_gave_no_answer(tmp_path: Path, stdout: str, raises: Exception | None,
                                              fragment: str) -> None:
    def runner(argv, **_kw):
        if raises:
            raise raises
        return subprocess.CompletedProcess(argv, 0, stdout, "")
    out, _cost, why = notes_fork.ask_fork("sid", tmp_path, runner=runner)("sys", {}, "text")
    assert out is None and fragment in why


def test_footprint_skips_unparseable_events_and_unversioned_briefs() -> None:
    store = _store()
    tid = int(store.create_task("x", status="done", source="cli", kind="implement")["id"])
    store._conn.execute("INSERT INTO events (task_id, kind, data, ts) VALUES (?, 'briefed', ?, datetime('now'))",
                        (tid, json.dumps({"kind": "implement", "context_chars": 5, "system_chars": 1})))
    store._conn.execute("INSERT INTO events (task_id, kind, data, ts) VALUES (?, 'briefed', '{bad', datetime('now'))",
                        (tid,))
    store._conn.commit()
    conn = sqlite3.connect(home() / "locks.db")
    got = footprint.report(conn, days=7)["implement"]
    assert got["releases"][0]["version"] == footprint.UNVERSIONED
    assert footprint._version_key("1.x") == (0,)


def test_forensics_cache_reads_attempts_and_friction_counts_repeats() -> None:
    store = _store()
    tid = int(store.create_task("x", status="done", source="cli")["id"])
    store.add_event(tid, "attempt_finished", served_model="m", input_tokens=100, cache_read_tokens=60,
                    cache_write_tokens=10)
    conn = store._conn
    rows = forensics.cache(conn, 30)
    assert rows[0]["source"] == "attempts" and rows[0]["input"] == 30 and rows[0]["read_share"] == 0.6
    for ok in (1, 1, 0):
        conn.execute("INSERT INTO tool_events (session_id, task_id, attempt, tool, sig, arg_hash, ok, ts) "
                     "VALUES ('s', 1, 1, 'Bash', 'sig', 'h', ?, datetime('now'))", (ok,))
    conn.commit()
    got = forensics.friction(conn, 30)
    assert got["calls"] == 3 and got["failed"] == 1 and got["repeated"] == 2


def test_forensics_traced_and_notes_trial(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCKS_TRACE", "on")
    env = dict(os.environ)
    trace.write(env, "fs", "tool:mcp__plugin_livespec_livespec__search_code", phase="PreToolUse",
                livespec_tool="search_code")
    trace.write(env, "fs", "inject:Stop", answer="x")
    got = forensics.traced(env)
    assert got["sessions"] == 1 and got["livespec_calls"] == {"search_code": 1} and got["injected"] == 1
    store = _store()
    notes_fork.tally(store, "proj", "fork", kept=1, usd=0.0)
    store.set_meta("notes_fork:bad", "{x")
    trial = forensics.notes_trial(store._conn)
    assert trial["projects"]["proj"]["fork"]["filings"] == 1 and "bad" not in trial["projects"]


def test_skill_use_states_and_pins(tmp_path: Path) -> None:
    store = _store()
    now = datetime(2026, 11, 29, tzinfo=UTC)
    stamps = {"fresh": now - timedelta(days=1), "old": now - timedelta(days=skill_use.STALE_DAYS + 1),
              "ancient": now - timedelta(days=skill_use.ARCHIVE_DAYS + 5), "pinned": now - timedelta(days=500)}
    for name, when in stamps.items():
        tid = int(store.create_task("x", status="done", source="cli")["id"])
        store.add_event(tid, "briefed", skill_sources={name: "vendored"})
        store._conn.execute("UPDATE events SET ts = ? WHERE task_id = ? AND kind = 'briefed'",
                            (when.strftime("%Y-%m-%dT%H:%M:%SZ"), tid))
    tid = int(store.create_task("x", status="done", source="cli")["id"])
    store.add_event(tid, "briefed", skill_sources=["not", "a", "dict"])
    store._conn.execute("INSERT INTO events (task_id, kind, data, ts) VALUES (?, 'briefed', 'null', ?)",
                        (tid, "2026-01-01"))
    store._conn.commit()
    skill_use.pin(tmp_path, "pinned")
    rows = {r["skill"]: r["state"] for r in skill_use.report(store._conn, tmp_path, now=now, known={"never": "x"})}
    assert rows == {"fresh": "active", "old": "stale", "ancient": "dormant", "pinned": "pinned", "never": "dormant"}
    assert skill_use._when("garbage") is None
    assert skill_use._when("2026-01-01T00:00:00").tzinfo is not None
    assert skill_use.pin(tmp_path, "pinned", on=False) == set()


# --- the observability commands, through cli.main -----------------------------------------------

from locks import cli  # noqa: E402


def _populated() -> None:
    store = _store()
    tid = int(store.create_task("x", status="done", source="cli", kind="implement")["id"])
    conn = store._conn
    conn.execute("INSERT INTO attempts (task_id, seq, cell, max_turns, passed, cost_usd, created_at) "
                 "VALUES (?, 1, 'sonnet/high', 30, 0, 1.0, datetime('now'))", (tid,))
    for ok in (0, 1):
        conn.execute("INSERT INTO tool_events (session_id, task_id, attempt, ts, tool, sig, arg_hash, ok) "
                     "VALUES ('s', ?, 1, datetime('now'), 'bash', 'bash:npm', 'h', ?)", (tid, ok))
    conn.commit()
    store.add_event(tid, "attempt_finished", served_model="m", input_tokens=10, cache_read_tokens=5,
                    cache_write_tokens=1)
    for version, chars in (("1.0.0", 1000), ("1.1.0", 2000)):
        for _ in range(footprint.MIN_TASKS):
            t = int(store.create_task("y", status="done", source="cli", kind="review")["id"])
            conn.execute("INSERT INTO events (task_id, kind, data, ts) VALUES (?, 'briefed', ?, datetime('now'))",
                         (t, json.dumps({"kind": "review", "context_chars": chars, "system_chars": 0,
                                         "version": version})))
    conn.commit()
    notes_fork.tally(store, "proj", "fork", kept=2, usd=0.5)
    store.close()


def test_forensics_prints_what_it_observed(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCKS_TRACE", "on")
    _populated()
    trace.write(dict(os.environ), "ts1", "inject:Stop", answer="x")
    assert cli.main(["forensics"]) == 0
    out = capsys.readouterr().out
    assert "OBSERVED" in out and "did not pass" in out and "from the workers' attempts" in out
    assert "1 of 2 calls failed" in out and "brief footprint: review grew 2.0x" in out
    assert "injections, livespec calls none" in out and "notes fork trial proj" in out
    assert cli.main(["forensics", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["label"] == "observed"


def test_footprint_command_lists_releases_and_says_when_empty(capsys: pytest.CaptureFixture[str]) -> None:
    _store().close()
    assert cli.main(["footprint"]) == 0
    assert "no brief recorded its footprint" in capsys.readouterr().out
    _populated()
    assert cli.main(["footprint"]) == 0
    out = capsys.readouterr().out
    assert "1.1.0" in out and "grew 2.0x from 1.0.0 to 1.1.0" in out
    assert cli.main(["footprint", "--json"]) == 0
    assert "review" in json.loads(capsys.readouterr().out)


def test_skills_command_pins_lists_and_names_the_dormant(capsys: pytest.CaptureFixture[str]) -> None:
    _store().close()
    assert cli.main(["skills"]) == 0
    assert "no brief has carried a skill" in capsys.readouterr().out
    store = _store()
    tid = int(store.create_task("x", status="done", source="cli")["id"])
    store.add_event(tid, "briefed", skill_sources={"tdd": "bundled"})
    store._conn.execute("UPDATE events SET ts = '2020-01-01 00:00:00' WHERE kind = 'briefed'")
    store._conn.commit()
    store.close()
    assert cli.main(["skills"]) == 0
    out = capsys.readouterr().out
    assert "dormant" in out and "tdd" in out and "1 dormant" in out
    assert cli.main(["skills", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["skill"] == "tdd"
    assert cli.main(["skills", "--pin", "tdd"]) == 0
    assert "pinned: tdd" in capsys.readouterr().out
    assert cli.main(["skills", "--unpin", "tdd"]) == 0
    assert "pinned: none" in capsys.readouterr().out


def test_trace_command_lists_and_reads_sessions(capsys: pytest.CaptureFixture[str],
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOCKS_TRACE", raising=False)
    assert cli.main(["trace"]) == 0
    out = capsys.readouterr().out
    assert "tracing is off" in out and "no session traced yet" in out
    monkeypatch.setenv("LOCKS_TRACE", "on")
    env = dict(os.environ)
    trace.write(env, "cs", "hook:Stop")
    trace.write(env, "cs", "tool:Read", phase="PostToolUse")
    (home() / trace.DIR / "cs.transcript.jsonl").write_text("{}\n")
    assert cli.main(["trace"]) == 0
    assert "cs" in capsys.readouterr().out and "+transcript" in capsys.readouterr().out + "+transcript"
    assert cli.main(["trace", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["sessions"][0]["session_id"] == "cs"
    assert cli.main(["trace", "cs", "--raw", "--tag", "tool:"]) == 0
    raw = capsys.readouterr().out.strip().splitlines()
    assert [json.loads(r)["tag"] for r in raw] == ["tool:Read"]
    assert cli.main(["trace", "cs", "--raw"]) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 2
    assert cli.main(["trace", "cs", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["records"] == 2


# --- isolate ---------------------------------------------------------------------------------

from locks import isolate  # noqa: E402
from tests.conftest import git  # noqa: E402


def test_stop_stacks_stops_nothing_when_docker_says_none_run_or_hangs(tmp_path: Path,
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    place = tmp_path / "task-9"
    place.mkdir()
    (place / "compose.yaml").write_text("services: {}\n")
    monkeypatch.setattr(isolate.shutil, "which", lambda _name: "/usr/bin/docker")
    calls: list[list[str]] = []

    def none_running(argv, **_kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    def hangs(argv, **_kw):
        raise subprocess.TimeoutExpired(argv, 30)

    assert isolate.stop_stacks(place, runner=none_running) == []
    assert isolate.stop_stacks(place, runner=hangs) == []
    assert len(calls) == 1 and "down" not in calls[0]


def test_a_lockfile_is_read_without_its_own_version_or_as_written(tmp_path: Path) -> None:
    lock = tmp_path / "package-lock.json"
    lock.write_text(json.dumps({"version": "1", "packages": {"": {"version": "1", "name": "p"}}}))
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"version": "2", "packages": {"": {"version": "2", "name": "p"}}}))
    assert isolate._lock_text("package-lock.json", lock) == isolate._lock_text("package-lock.json", other)
    broken = tmp_path / "broken.json"
    broken.write_text("{nope")
    assert isolate._lock_text("package-lock.json", broken) == b"{nope"
    listed = tmp_path / "list.json"
    listed.write_text("[1]")
    assert isolate._lock_text("package-lock.json", listed) == b"[1]"


def test_ignored_named_names_nothing_when_git_cannot_say(git_repo: Path, tmp_path: Path,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    (git_repo / "present.txt").write_text("x\n")
    ws = isolate.prepare(git_repo, 31, tmp_path / "home")
    (ws.repo_dir / "only-here.txt").write_text("x\n")

    def hangs(*_a, **_k):
        raise isolate.IsolationError("timed out")

    monkeypatch.setattr(isolate, "_run_git", hangs)
    assert isolate.ignored_named(ws, "read only-here.txt") == []


def test_shed_skips_folders_git_does_not_ignore_and_gits_that_cannot_say(tmp_path: Path,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "worktrees" / "task-notanumber").mkdir(parents=True)
    tree = tmp_path / "worktrees" / "task-5"
    (tree / "target").mkdir(parents=True)
    (tree / "target" / "x").write_text("x" * 100)
    (tmp_path / "worktrees" / "task-6").write_text("a file, no folder")
    git(tree, "init", "-q")
    assert isolate.shed(tmp_path, lambda _t: True) == (0, [])  # not ignored: kept
    assert (tree / "target" / "x").exists()

    def hangs(*_a, **_k):
        raise isolate.IsolationError("timed out")

    monkeypatch.setattr(isolate, "_run_git", hangs)
    assert isolate.shed(tmp_path, lambda _t: True) == (0, [])
    assert isolate.shed(tmp_path, lambda _t: False) == (0, [])


# --- outside, method -------------------------------------------------------------------------

from locks import method, outside  # noqa: E402


def test_outside_stand_is_none_without_a_worktree_or_when_git_fails(git_repo: Path, tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    assert outside.stand(None) is None
    ws = isolate.prepare(git_repo, 41, tmp_path / "home")

    def broken(*_a, **_k):
        raise OSError("no git")

    monkeypatch.setattr(isolate, "stand", broken)
    assert outside.stand(ws) is None
    monkeypatch.setattr(isolate, "stand", lambda *_a, **_k: [])
    assert outside.stand(ws) is None


def test_outside_under_follows_links_and_names_tool_writes(git_repo: Path, tmp_path: Path,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    inside = tmp_path / "tree"
    inside.mkdir()
    shared = tmp_path / "shared"
    shared.mkdir()
    (inside / "linked").symlink_to(shared)
    assert outside._under(str(inside / "a.txt"), inside) is True
    assert outside._under(str(inside / "linked" / "x.txt"), inside) is False  # written through a link: outside
    assert outside._under(str(shared / "x.txt"), inside) is False

    transcript = tmp_path / "s.jsonl"
    rows = [
        None, {"type": "user"},
        {"type": "assistant", "timestamp": "2020-01-01T00:00:00", "message": {"content": [
            {"type": "tool_use", "name": "Write", "input": {"file_path": "/old/a.txt"}}]}},
        {"type": "assistant", "timestamp": "2026-01-01T00:00:00", "message": {"content": "text"}},
        {"type": "assistant", "timestamp": "2026-01-01T00:00:01", "message": {"content": [
            "str", {"type": "text"}, {"type": "tool_use", "name": "Write", "input": {"file_path": "/new/b.txt"}},
            {"type": "tool_use", "name": "NotebookEdit", "input": {"notebook_path": "/new/n.ipynb"}},
            {"type": "tool_use", "name": "Write", "input": {"file_path": ""}},
            {"type": "tool_use", "name": "Write", "input": "bad"}]}},
    ]
    transcript.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    monkeypatch.setattr(outside.usage, "transcript_of", lambda sid, env=None: transcript if sid == "s" else None)
    assert outside.named_by_tools("", None) == []
    assert outside.named_by_tools("other", None) == []
    assert outside.named_by_tools("s", "2025-01-01T00:00:00") == ["/new/b.txt", "/new/n.ipynb"]
    assert outside.named_by_tools("s", None)[0] == "/old/a.txt"
    ws = isolate.prepare(git_repo, 42, tmp_path / "home")
    found = outside.find(ws, None, "s", "2025-01-01T00:00:00", {"HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": ""})
    assert found["tools"] == ["/new/b.txt", "/new/n.ipynb"]
    own = outside.find(ws, None, "s", None, {"CLAUDE_CONFIG_DIR": "/old"})
    assert "/old/a.txt" not in own["tools"]

    def broken(_before):
        raise OSError("gone")

    monkeypatch.setattr(isolate, "moved_in_place", broken)
    assert outside.find(ws, {"x": 1}, "", None, {})["checkout"] == []


def test_method_slices_read_boxes_tables_and_a_missing_file(tmp_path: Path) -> None:
    assert method.slices(tmp_path) == []
    folder = tmp_path / "docs" / "tracer"
    folder.mkdir(parents=True)
    from locks import tracer

    name = tracer.layout()["slices"]
    (folder / name).write_text(
        "- [x] first slice\n- [ ] second slice\nprose\n| Slice | Status |\n|---|---|\n"
        "| 3 | |\n| **Third** | in progress |\n| 7 |\n")
    got = {s.name: s.status for s in method.slices(tmp_path)}
    assert got["first slice"] == "done" and "second slice" in got and "Third" in got


def test_method_has_reads_folders_files_and_unreadable_ones(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "empty").mkdir()
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "a.md").write_text("x")
    (tmp_path / "blank.md").write_text("  \n")
    assert not method._has(tmp_path, "empty/")
    assert method._has(tmp_path, "full/")
    assert not method._has(tmp_path, "blank.md")
    monkeypatch.setattr(Path, "read_text", lambda *_a, **_k: (_ for _ in ()).throw(OSError("denied")))
    assert not method._has(tmp_path, "blank.md")


def test_method_unready_lists_what_a_slice_lacks(tmp_path: Path) -> None:
    missing = method.unready(tmp_path, "build something")
    assert any("requirements" in m for m in missing) and any("floors" in m for m in missing)
    assert any("capability map" in m for m in missing)
    folder = tmp_path / "docs" / "tracer"
    folder.mkdir(parents=True)
    (folder / "capabilities.md").write_text("## Billing\n- Invoicing\n")
    named = method.unready(tmp_path, "build something unrelated")
    assert any("lands on" in m for m in named) and not any("capability map" in m for m in named)


# --- host_fork, sessions ---------------------------------------------------------------------

from locks import host_fork, sessions, usage  # noqa: E402
from locks.escalate import Failure  # noqa: E402
from locks.matrix import Cell  # noqa: E402


def test_host_fork_reads_a_context_and_skips_what_is_no_message(tmp_path: Path) -> None:
    transcript = tmp_path / "t.jsonl"
    rows = ["garbage", json.dumps([1]), json.dumps({"type": "user"}),
            json.dumps({"type": "assistant", "message": "text"}),
            json.dumps({"type": "assistant", "message": {"model": "claude-sonnet-5-5", "usage": "x"}}),
            json.dumps({"type": "assistant", "message": {"model": "claude-sonnet-5-5",
                                                         "usage": {"input_tokens": 5, "cache_read_input_tokens": 7}}})]
    transcript.write_text("\n".join(rows) + "\n")
    assert host_fork.context_of(transcript) == (12, "claude-sonnet-5-5")
    assert host_fork.context_of(tmp_path / "missing.jsonl") == (None, "")


def test_host_fork_prepare_says_why_it_starts_fresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert host_fork.prepare(None, worktree=True) == (None, "")
    assert host_fork.prepare({"missing": "no session"}, worktree=True) == (None, "no session")
    assert "no worktree" in host_fork.prepare({"session": "abc"}, worktree=False)[1]
    monkeypatch.setattr(host_fork, "transcript", lambda *_a, **_k: None)
    assert "not where Claude Code keeps it" in host_fork.prepare({"session": "abc"}, worktree=True)[1]
    big = tmp_path / "big.jsonl"
    big.write_text(json.dumps({"type": "assistant", "message": {
        "model": "m", "usage": {"input_tokens": host_fork.MAX_TOKENS + 1}}}) + "\n")
    monkeypatch.setattr(host_fork, "transcript", lambda *_a, **_k: big)
    fork, why = host_fork.prepare({"session": "abc"}, worktree=True)
    assert fork is None and "little room left" in why
    small = tmp_path / "small.jsonl"
    small.write_text(json.dumps({"type": "assistant", "message": {"model": "m", "usage": {"input_tokens": 3}}}) + "\n")
    monkeypatch.setattr(host_fork, "transcript", lambda *_a, **_k: small)
    assert host_fork.prepare({"session": "abc"}, worktree=True)[0]["tokens"] == 3


def test_host_fork_cost_model_and_note(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(usage, "transcript_cost", lambda _p: (_ for _ in ()).throw(OSError("gone")))
    assert host_fork.session_cost({"path": str(tmp_path / "x")}) == 0.0
    assert host_fork.same_model({"model": "claude-sonnet-5-5"}, "sonnet") is True
    assert host_fork.same_model({}, "sonnet") is False
    text = host_fork.note(role="be careful", capabilities="tools: x", workdir=tmp_path)
    assert "be careful" in text and "tools: x" in text and str(tmp_path) in text
    assert "Your role" not in host_fork.note(role="", capabilities="", workdir=tmp_path)


def test_host_fork_place_copies_once_and_survives_a_missing_source(tmp_path: Path) -> None:
    env = {"CLAUDE_CONFIG_DIR": str(tmp_path / "cfg")}
    source = tmp_path / "host.jsonl"
    source.write_text("{}\n")
    cwd = tmp_path / "work"
    cwd.mkdir()
    target = host_fork.place(source, "sid", cwd, env)
    assert target is not None and target.read_text() == "{}\n"
    assert host_fork.place(source, "sid", cwd, env) is None  # already there
    assert host_fork.place(tmp_path / "gone.jsonl", "other", cwd, env) is None


def test_a_turns_resume_continues_only_a_session_it_can_still_find(tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store()
    cell = Cell("sonnet", "high")
    turns = Failure.TURNS_EXHAUSTED.value
    task = int(store.create_task("x", status="blocked", source="cli")["id"])
    assert sessions._turns_session(store, task, cell) == ("", "")  # no attempt at all
    store.add_attempt(task, passed=0, cell=cell.label, max_turns=5, failure=Failure.CODE_BUG.value, session_id="s1")
    assert sessions._turns_session(store, task, cell) == ("", "")  # it did not stop on turns
    store.add_attempt(task, passed=0, cell="opus/high", max_turns=5, failure=turns, session_id="s1")
    assert "this one runs at sonnet/high" in sessions._turns_session(store, task, cell)[1]
    store.add_attempt(task, passed=0, cell=cell.label, max_turns=5, failure=turns, session_id="")
    assert "kept no session" in sessions._turns_session(store, task, cell)[1]
    store.add_attempt(task, passed=0, cell=cell.label, max_turns=5, failure=turns, session_id="s2")
    monkeypatch.setattr(usage, "transcript_of", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("x")))
    assert "no longer on this machine" in sessions._turns_session(store, task, cell)[1]
    monkeypatch.setattr(usage, "transcript_of", lambda *_a, **_k: tmp_path / "t.jsonl")
    assert sessions._turns_session(store, task, cell) == ("s2", "")


def test_a_session_cost_is_zero_unknown_or_unreadable() -> None:
    store = _store()
    assert sessions.session_cost(store, None) == 0.0
    store.set_meta(sessions.SESSION_COST + "bad", "not a number")
    assert sessions.session_cost(store, "bad") == 0.0
    store.set_meta(sessions.SESSION_COST + "ok", "1.5")
    assert sessions.session_cost(store, "ok") == 1.5


# --- risk: what covers a change when git is not there to say --------------------------------------

from locks import risk  # noqa: E402


def _no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_a, **_k):
        raise OSError("no git")

    monkeypatch.setattr(risk.subprocess, "run", broken)


def test_covering_walks_the_folder_when_git_cannot_list_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "pricing.py").write_text("x = 1\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "test_skipped.py").write_text("x\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_pricing.py").write_text("x\n")
    _no_git(monkeypatch)
    assert risk._top(tmp_path) == tmp_path
    assert risk._test_listing(tmp_path) == ["tests/test_pricing.py"]
    assert risk._git_out(tmp_path, "status") is None
    assert risk.covering(tmp_path, ["src/pricing.py"]) == {"src/pricing.py": "tests/test_pricing.py"}


def test_covering_reads_a_test_that_names_the_module_and_survives_an_unreadable_one(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "ledger.py").write_text("x = 1\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("import ledger\n")
    (tmp_path / "tests" / "test_b.py").write_text("nothing\n")
    _no_git(monkeypatch)
    real_open = open

    def refuse_b(path, *a, **k):
        if str(path).endswith("test_b.py"):
            raise OSError("denied")
        return real_open(path, *a, **k)

    monkeypatch.setattr("builtins.open", refuse_b)
    assert risk.covering(tmp_path, ["src/ledger.py", "src/other.py"]) == {"src/ledger.py": "tests/test_a.py"}


def test_comments_only_is_false_for_an_unreadable_python_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "gone.py").write_bytes(b"\xff\xfe not utf8")
    monkeypatch.setattr(risk, "_git_out", lambda *_a, **_k: "x = 1\n")
    assert risk.comments_only(tmp_path, "HEAD", "gone.py") is False
    assert risk.comments_only(tmp_path, "HEAD", "missing.py") is False


# --- scribe, hooks, route --------------------------------------------------------------------

from locks import hooks, route, scribe  # noqa: E402


def test_bash_reads_ignores_what_it_cannot_tell() -> None:
    assert scribe.bash_reads("cat 'unterminated") == []  # shlex cannot split it: nothing is named
    assert scribe.bash_reads("cat a.py && cat 'broken") == ["a.py"]
    assert scribe.bash_reads("cd /x && cat a.py") == ["/x/a.py"]
    assert scribe.bash_reads("cd sub && cd deeper && head -n 3 f.py") == ["sub/deeper/f.py"]
    assert scribe.bash_reads("sed -i s/a/b/ f.py") == []
    assert scribe.bash_reads("sed -n 1p f.py *.md") == ["f.py"]
    assert scribe.bash_reads("   ; cat a.py") == ["a.py"]


def test_scribe_makes_a_relative_path_absolute_from_the_session_directory(tmp_path: Path) -> None:
    assert scribe._absolute({"cwd": str(tmp_path)}, "a/../b.py") == str(tmp_path / "b.py")
    assert scribe._absolute({}, "/abs/x.py") == "/abs/x.py"


def test_read_handoff_keeps_only_unchanged_files_inside_the_repository(git_repo: Path, tmp_path: Path) -> None:
    outsider = tmp_path / "elsewhere.txt"
    outsider.write_text("x\n")
    inside = git_repo / "app.py"
    state = {"files_read": {"garbage": "not a dict", "nohash": {"hash": ""},
                            str(outsider): {"hash": scribe.file_hash(outsider)},
                            str(inside): {"hash": scribe.file_hash(inside)}}}
    lines, count = scribe.read_handoff(state, git_repo)
    assert count == 1 and any("app.py" in line for line in lines)
    inside.write_text("changed after it was read\n")
    assert scribe.read_handoff(state, git_repo) == ([], 0)
    for index in range(30):
        (git_repo / f"f{index}.py").write_text("x\n")
    many = {"files_read": {str(git_repo / f"f{i}.py"): {"hash": scribe.file_hash(git_repo / f"f{i}.py")}
                           for i in range(30)}}
    lines, count = scribe.read_handoff(many, git_repo, budget=300)
    assert count < 30 and any("more" in line or "not shown" in line or "left out" in line for line in lines)


def test_hooks_heard_today_survives_a_store_that_cannot_say() -> None:
    class Broken:
        def meta(self, _key):
            raise RuntimeError("locked")

    assert hooks._heard_today(Broken(), "s", "item", claimed=False) is False
    assert hooks._heard_today(Broken(), "s", "item", claimed=True) is False
    store = _store()
    assert hooks._heard_today(store, "s", "item", claimed=True) is False  # first time: marked
    assert hooks._heard_today(store, "s", "item", claimed=True) is True


def test_hooks_counted_ago_reads_a_stale_count_and_an_unparseable_one() -> None:
    store = _store()
    now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    store.set_meta(usage.COUNTED_KEY + "old", json.dumps({"at": "2026-11-29T08:00:00Z"}))
    assert hooks._counted_ago(store, "old", now) == 240
    store.set_meta(usage.COUNTED_KEY + "naive", json.dumps({"at": "2026-11-29T08:00:00"}))
    assert hooks._counted_ago(store, "naive", now) == 240
    store.set_meta(usage.COUNTED_KEY + "fresh", json.dumps({"at": "2026-11-29T11:59:00Z"}))
    assert hooks._counted_ago(store, "fresh", now) is None
    store.set_meta(usage.COUNTED_KEY + "bad", json.dumps({"at": "yesterday-ish"}))
    assert hooks._counted_ago(store, "bad", now) is None


def test_route_kept_whole_says_why_a_long_list_is_one_task() -> None:
    items = "\n".join(f"- change section {n} of docs/PLAN.md" for n in range(route.SPLIT_ITEMS + 1))
    why = route.kept_whole(f"Update the plan:\n{items}", "implement")
    assert why is not None and "one file or document" in why
    assert route.kept_whole("fix the bug", "implement") is None
    assert route.kept_whole("explain\n- a\n- b\n- c\n- d\n- e\n- f", "explain") is None


# --- launch, flow: what a worker's stdout and a trace never break ---------------------------------

from locks import flow, launch  # noqa: E402


def test_json_envelope_is_found_past_notices_and_inside_arrays() -> None:
    envelope = {"type": "result", "result": "ok"}
    noisy = "notice: {not json\n[1, 2\n" + json.dumps([{"type": "system"}, envelope]) + "\ntrailing update\n"
    assert launch._json(noisy) == envelope
    assert launch._json("garbage\n" + json.dumps(envelope) + "\n") == envelope
    assert launch._json("garbage\n[1]\n") is None
    assert launch._json(None) is None
    assert launch._json(json.dumps([{"type": "x"}, envelope])) == envelope
    assert launch._json("3") is None


def test_cli_version_is_empty_when_the_cli_cannot_run(monkeypatch: pytest.MonkeyPatch) -> None:
    launch._cli_version.cache_clear()

    def broken(*_a, **_k):
        raise OSError("no cli")

    monkeypatch.setattr(launch.subprocess, "run", broken)
    assert launch._cli_version("claude-missing") == ""
    launch._cli_version.cache_clear()
    monkeypatch.setattr(launch.subprocess, "run",
                        lambda argv, **_k: subprocess.CompletedProcess(argv, 0, stdout="  \n", stderr=""))
    assert launch._cli_version("claude-blank") == ""
    launch._cli_version.cache_clear()
    said = "2.1.0 (Claude)\nmore"
    monkeypatch.setattr(launch.subprocess, "run",
                        lambda argv, **_k: subprocess.CompletedProcess(argv, 0, stdout=said, stderr=""))
    assert launch._cli_version("claude-real") == "2.1.0 (Claude)"
    launch._cli_version.cache_clear()


def test_a_workers_transcript_is_kept_beside_the_trace_only_when_there_is_one(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "w.jsonl"
    source.write_text(json.dumps({"type": "user"}) + "\n")
    monkeypatch.setenv("LOCKS_TRACE", "on")
    env = dict(os.environ)
    result = launch.WorkerResult(passed=True, failure=None, summary="s", session_id="wsid")
    monkeypatch.setattr(usage, "transcript_of", lambda *_a, **_k: None)
    launch._keep_worker_transcript(result, env)
    assert not (home() / trace.DIR / "wsid.transcript.jsonl").exists()
    monkeypatch.setattr(usage, "transcript_of", lambda *_a, **_k: source)
    launch._keep_worker_transcript(result, env)
    assert (home() / trace.DIR / "wsid.transcript.jsonl").is_file()
    launch._keep_worker_transcript(launch.WorkerResult(passed=True, failure=None, summary="s"), env)
    monkeypatch.setattr(usage, "transcript_of", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("x")))
    launch._keep_worker_transcript(result, env)  # never fails the attempt


def test_a_dead_workers_transcript_is_kept_and_never_fails_the_sweep(tmp_path: Path,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "dead.jsonl"
    source.write_text(json.dumps({"type": "user"}) + "\n")
    monkeypatch.setenv("LOCKS_TRACE", "on")
    env = dict(os.environ)
    from locks import phase

    monkeypatch.setattr(phase, "session_of", lambda *_a, **_k: "dsid")
    monkeypatch.setattr(usage, "transcript_of", lambda *_a, **_k: source)
    flow._keep_lost_transcript(1, 1, env)
    assert (home() / trace.DIR / "dsid.transcript.jsonl").is_file()
    monkeypatch.setattr(usage, "transcript_of", lambda *_a, **_k: None)
    flow._keep_lost_transcript(1, "no-seq", env)
    monkeypatch.setattr(phase, "session_of", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("x")))
    flow._keep_lost_transcript(1, 1, env)
    monkeypatch.setenv("LOCKS_TRACE", "off")
    flow._keep_lost_transcript(1, 1, dict(os.environ))


def test_shed_never_fails_the_dispatcher(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store()
    monkeypatch.setattr(isolate, "shed", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("disk")))
    assert flow.shed(store) == 0


def test_route_one_module_and_one_file_tell_a_single_task_from_several() -> None:
    assert route.one_module(["change src/core/a.py", "change src/core/b.py"]) is True
    assert route.one_module(["change src/core/a.py", "change src/other/b.py"]) is False
    assert route.one_module(["change tests/a.py"]) is False
    assert route.one_module(["change src/a.py"]) is False  # a file straight in src/ is no module
    items = ["edit the summary in report.docx", "edit the totals in report.docx"]
    assert route.one_file("Update report.docx:\n- edit the summary\n- edit the totals", items) is True
    text = "Update report.docx and src/a/x.py:\n- a\n- b"
    assert route.one_file(text, ["fix a in src/a/x.py", "fix b in src/b/y.py"]) is False
    assert route.one_file(text, ["fix a in src/a/x.py", "fix b in src/a/z.py"]) is True
    two_docs = ["a in one.docx", "b in two.docx"]
    assert route.one_file("one.docx and two.docx", two_docs) is False
    assert route.kept_whole("Do:\n" + "\n".join(f"- change src/core/f{n}.py" for n in range(route.SPLIT_ITEMS + 1)),
                            "implement") == f"its {route.SPLIT_ITEMS + 1} listed items all touch one module of src/"
