"""The two-level check: a quick check scoped to the diff runs before the full one, and only the full one decides."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cauce import ci, hooks, orchestrate
from cauce.orchestrate import Options, QuickGate, run

from .test_orchestrate import Script, kind, ok

#: A failing line a check's output names, so cauce can read what failed.
RED = "echo 'FAIL a.test.js'; exit 1"


def ran(path: Path) -> int:
    """How many times a check appended a line to `path`."""
    return len(path.read_text().splitlines()) if path.exists() else 0


def counted(log: Path, then: str) -> str:
    """A check command that leaves a line in `log` each time it runs, then does `then`."""
    return f"echo . >> {log}; {then}"


def writes(name: str = "a.py"):
    """A worker that writes `name` and claims a pass, every attempt."""
    def launcher(spec):
        (spec.target_dir / name).write_text("x = 1\n")
        return ok()
    return launcher


def test_a_quick_pass_never_passes_a_task_the_full_check_fails(git_repo, store, tmp_path):
    fast, full = tmp_path / "fast.log", tmp_path / "full.log"
    report = run("change a.py", git_repo, store,
                 Options(kind="implement", max_attempts=1, verify=counted(full, "exit 1"),
                         verify_fast=counted(fast, "exit 0")),
                 registry={}, launcher=writes(), classifier=kind("implement"))
    assert report.status != "done"
    assert ran(fast) == 1
    assert ran(full) == 1
    [attempt] = store.attempts(report.task_id)
    assert attempt["failure"] == "code_bug"
    assert "exited 1" in attempt["summary"]
    assert report.quick["outcome"] == "passed"


def test_the_full_check_runs_once_and_passes_the_task_after_a_quick_pass(git_repo, store, tmp_path):
    fast, full = tmp_path / "fast.log", tmp_path / "full.log"
    report = run("change a.py", git_repo, store,
                 Options(kind="implement", verify=counted(full, "exit 0"), verify_fast=counted(fast, "exit 0")),
                 registry={}, launcher=writes(), classifier=kind("implement"))
    assert report.status == "done"
    assert report.checked == "cauce"
    assert ran(fast) == 1
    assert ran(full) == 1
    [event] = store.events_of(report.task_id, "check_fast")
    assert event["data"]["outcome"] == "passed"
    assert event["data"]["fast_s"] is not None
    assert event["data"]["full_s"] is not None


def test_a_red_quick_check_sends_the_work_back_before_the_full_check_runs(git_repo, store, tmp_path):
    fast, full = tmp_path / "fast.log", tmp_path / "full.log"
    calls = []

    def launcher(spec):
        calls.append(spec)
        target = spec.target_dir / "a.py"
        # the first claim leaves the file the quick check rejects; the second removes it
        if len(calls) == 1:
            target.write_text("x = 1\n")
        else:
            target.unlink()
            (spec.target_dir / "b.py").write_text("y = 2\n")
        return ok()

    quick = counted(fast, "if [ -f a.py ]; then echo 'FAIL a.test.js'; exit 1; fi")
    report = run("change a.py", git_repo, store,
                 Options(kind="implement", verify=counted(full, "exit 0"), verify_fast=quick),
                 registry={}, launcher=launcher, classifier=kind("implement"))
    assert report.status == "done"
    first, second = store.attempts(report.task_id)
    assert first["failure"] == "code_bug"
    assert "quick check" in first["summary"]
    assert "FAIL a.test.js" in first["evidence"]
    assert "the full check" in first["evidence"]
    assert second["passed"]
    # the full check ran for the claim that passed the quick one, and only for that one; the quick
    # command ran more than once per red claim (a rerun for flakes, a run at the base to compare)
    assert ran(fast) >= 2
    assert ran(full) == 1
    assert [e["data"]["outcome"] for e in store.events_of(report.task_id, "check_fast")] == ["failed", "passed"]
    # what the next attempt reads is the quick check's output
    assert "FAIL a.test.js" in calls[1].prompt


def test_the_same_quick_failure_twice_leaves_the_claim_to_the_full_check(git_repo, store, tmp_path):
    """A quick check that fails the same way after the worker went back disagrees with the full one:
    looping on it would never end, so the full check decides."""
    fast, full = tmp_path / "fast.log", tmp_path / "full.log"
    quick = counted(fast, "if [ -f a.py ]; then echo 'FAIL a.test.js'; exit 1; fi")
    report = run("change a.py", git_repo, store,
                 Options(kind="implement", verify=counted(full, "exit 0"), verify_fast=quick),
                 registry={}, launcher=writes(), classifier=kind("implement"))
    assert report.status == "done"
    assert ran(fast) >= 2
    assert ran(full) == 1
    assert [e["data"]["outcome"] for e in store.events_of(report.task_id, "check_fast")] == ["failed", "repeated"]
    assert report.quick["outcome"] == "repeated"


def test_a_quick_failure_that_is_there_at_the_base_too_is_not_the_works_and_the_full_check_decides(
        git_repo, store, tmp_path):
    fast, full = tmp_path / "fast.log", tmp_path / "full.log"
    report = run("change a.py", git_repo, store,
                 Options(kind="implement", verify=counted(full, "exit 0"), verify_fast=counted(fast, RED)),
                 registry={}, launcher=writes(), classifier=kind("implement"))
    assert report.status == "done"
    assert ran(full) == 1
    [event] = store.events_of(report.task_id, "check_fast")
    assert event["data"]["outcome"] == "unclear"
    assert "base" in event["data"]["why"]


def test_an_empty_diff_skips_the_quick_check_and_the_full_one_still_runs(git_repo, store, tmp_path):
    fast, full = tmp_path / "fast.log", tmp_path / "full.log"
    report = run("change a.py", git_repo, store,
                 Options(kind="implement", verify=counted(full, "exit 0"), verify_fast=counted(fast, "exit 1")),
                 registry={}, launcher=Script(ok()), classifier=kind("implement"))
    assert report.status == "done"
    assert ran(fast) == 0
    assert ran(full) == 1
    [event] = store.events_of(report.task_id, "check_fast")
    assert event["data"]["outcome"] == "skipped"
    assert event["data"]["fast_s"] is None


@pytest.mark.parametrize("then", ["exit 127", "echo 'no tests found'; exit 1"])
def test_a_quick_check_that_could_not_run_or_found_no_test_leaves_the_claim_to_the_full_check(
        git_repo, store, tmp_path, then):
    full = tmp_path / "full.log"
    report = run("change a.py", git_repo, store,
                 Options(kind="implement", verify=counted(full, "exit 0"), verify_fast=then),
                 registry={}, launcher=writes(), classifier=kind("implement"))
    assert report.status == "done"
    assert ran(full) == 1
    assert report.quick["outcome"] in ("unclear", "skipped")


def test_there_is_no_quick_check_without_a_full_check_to_decide(git_repo, store, tmp_path):
    fast = tmp_path / "fast.log"
    script = Script(ok(), write="a.py")
    report = run("change a.py", git_repo, store, Options(kind="implement", verify_fast=counted(fast, "exit 1")),
                 registry={}, launcher=script, classifier=kind("implement"))
    assert report.status == "done"
    assert ran(fast) == 0
    assert report.quick is None
    assert "quick check" not in script.specs[0].prompt


def test_a_quick_check_is_derived_from_the_repository_when_none_is_given(git_repo, store, tmp_path, monkeypatch):
    fast, full = tmp_path / "fast.log", tmp_path / "full.log"
    asked = []

    def derive(where):
        asked.append(where)
        step = ci.Step("fake", f"echo . >> {fast}; echo {{files}}", "<the lintable files you changed>",
                       lambda files: list(files))
        return ci.Quick("derived: fake", (step,))

    monkeypatch.setattr(ci, "derive", derive)
    script = Script(ok(), write="a.py")
    report = run("change a.py", git_repo, store, Options(kind="implement", verify=counted(full, "exit 0")),
                 registry={}, launcher=script, classifier=kind("implement"))
    assert report.status == "done"
    assert len(asked) == 1
    assert ran(fast) == 1
    assert report.quick["source"] == "derived: fake"
    assert "derived: fake" in script.specs[0].prompt
    assert "<the lintable files you changed>" in script.specs[0].prompt


def test_nothing_derived_means_no_quick_check_and_the_brief_says_nothing_of_one(git_repo, store, tmp_path,
                                                                                monkeypatch):
    full = tmp_path / "full.log"
    monkeypatch.setattr(ci, "derive", lambda where: None)
    script = Script(ok(), write="a.py")
    report = run("change a.py", git_repo, store, Options(kind="implement", verify=counted(full, "exit 0")),
                 registry={}, launcher=script, classifier=kind("implement"))
    assert report.status == "done"
    assert report.quick is None
    assert store.events_of(report.task_id, "check_fast") == []
    assert "quick check" not in script.specs[0].prompt


def test_the_brief_tells_a_worker_to_run_the_quick_check_between_edits_and_never_the_full_one():
    quick = ci.quick(Path("."), "npx eslint {files} && npx jest --findRelatedTests {files} --coverage=false")
    text = orchestrate.brief("change a.py", "implement", Path("/work"), [], [], "npm test && npm run build", True,
                             quick=quick, base="0123456789abcdef")
    assert "When you report a pass, it is checked by running: npm test && npm run build" in text
    assert "run the quick check on your change, never the full `npm test && npm run build`" in text
    assert "`npx eslint <the files you changed> && npx jest --findRelatedTests <the files you changed>" in text
    assert "git diff --name-only 0123456789ab" in text
    assert "is not the verdict" in text
    # a read-only task is told nothing of it; a repository with no quick check gets the old advice
    read = orchestrate.brief("explain", "explore", Path("/work"), [], [], "npm test", False, quick=quick,
                             base="0123456789abcdef")
    assert "quick check" not in read


def test_the_ending_says_which_quick_check_ran_and_how_long_it_took_beside_the_full_one(git_repo, store, tmp_path):
    report = run("change a.py", git_repo, store,
                 Options(kind="implement", verify="sleep 1", verify_fast="true"),
                 registry={}, launcher=writes(), classifier=kind("implement"))
    assert report.status == "done"
    assert "quick check (--verify-fast) passed in" in report.text()
    assert "the full check, run once, took" in report.text()
    card = json.loads(json.dumps(store.last_event(report.task_id, "finished")["data"]["verdict"]))
    assert card["quick"]["source"] == "--verify-fast"
    assert card["quick"]["full_s"] >= 1
    lines = hooks.verdict_lines(card)
    [said] = [line for line in lines if "quick check" in line]
    assert "only the full check decided the verdict" in said
    assert "quick check" in hooks.verdict_summary(card)


def test_a_gate_decides_nothing_by_itself_a_pass_of_it_is_the_claim_unchanged(tmp_path):
    from cauce.launch import WorkerResult

    gate = QuickGate(ci.quick(tmp_path, "true"))
    claim = WorkerResult(True, None, "done", evidence="1 passed")
    (tmp_path / "a.py").write_text("x = 1\n")
    result, record = gate.run(claim, full="false", workdir=tmp_path, files=["a.py"], base="abc", baseline=None)
    assert result is claim
    assert record["outcome"] == "passed"
    # deleted files are no files to check: the diff holds nothing for it
    result, record = gate.run(claim, full="false", workdir=tmp_path, files=["gone.py"], base="abc", baseline=None)
    assert result is claim
    assert record["outcome"] == "skipped"
