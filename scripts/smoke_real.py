#!/usr/bin/env python3
"""The real smoke: about eleven scenarios against the real `claude` CLI, through `bin/locks`, before a release.

`scripts/smoke.py` runs one task. This one runs the situations a release must not break and that no fake
`claude` shows faithfully: a cheap model passing a check, a turns cap and its resume, the project's rules at
launch, a reading task that commits nothing, a change that needs no independent check, a request that cannot be
met, a check that was already failing, the independent check that runs after the ending, a file only the check
made, and a tool's folder a worker committed.

It builds a tiny throwaway Python repository per scenario (a `Makefile` with a `test` target) under a temp
dir, with a `LOCKS_HOME` of its own, and asserts on what locks stored (events, attempts, exit codes, the kept
branch), never on a model's prose. Each scenario's cost is read from the task records; the run stops starting
scenarios once `--budget` USD is spent.

It spends real money (cents per scenario, about a dollar for all). Run it on purpose:

    python3 scripts/smoke_real.py [--only NAME]... [--keep] [--budget USD] [--list]

Exit 0 when every scenario passed, 1 when one failed, 2 when it cannot run (no `claude`), 3 when the budget
stopped it before the rest ran (and nothing that ran failed).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCKS = ROOT / "bin" / "locks"
DEFAULT_BUDGET = 1.00
#: Seconds one `locks` call may take, and how long the late independent check is waited for.
CALL_TIMEOUT = 1200
LATE_WAIT = 600

#: A repository's files. `green`: two tests that pass. The others change one thing about it.
CALC = "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"
CALC_BUG = CALC + "\n\ndef double(x):\n    return x + x + 1\n"
TESTS = ("from calc import add, sub\n\n\ndef test_add():\n    assert add(2, 3) == 5\n\n\n"
         "def test_sub():\n    assert sub(5, 3) == 2\n")
TEST_DOUBLE = "\n\ndef test_double():\n    from calc import double\n    assert double(3) == 6\n"
TEST_LEGACY = "def test_legacy_behaviour():\n    assert 1 + 1 == 3  # known to fail, unrelated to any task\n"
MAKE = "test:\n\tpython3 -m pytest -q\n"
#: A check that leaves a file of its own behind (a report), untracked and ignored by nothing.
MAKE_WRITES = "test:\n\tpython3 -m pytest -q; rc=$$?; echo ran > test-report.txt; exit $$rc\n"
IGNORE = "__pycache__/\n.pytest_cache/\n"
VARIANTS = ("green", "bug", "legacy_red", "check_writes")


def git(repo: Path, *args: str) -> str:
    """A git call in `repo`, its stdout; raises when git fails."""
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def build_repo(path: Path, variant: str = "green") -> Path:
    """A tiny git repository with a `make test` target, one commit on `main`. `green`: two passing tests;
    `bug`: also a `double` that is wrong and a test that shows it; `legacy_red`: also an unrelated test that
    always fails; `check_writes`: a check that writes `test-report.txt`."""
    if variant not in VARIANTS:
        raise ValueError(f"unknown variant {variant!r}; one of {', '.join(VARIANTS)}")
    path.mkdir(parents=True)
    (path / "tests").mkdir()
    (path / "calc.py").write_text(CALC_BUG if variant == "bug" else CALC)
    (path / "tests" / "test_calc.py").write_text(TESTS + (TEST_DOUBLE if variant == "bug" else ""))
    if variant == "legacy_red":
        (path / "tests" / "test_legacy.py").write_text(TEST_LEGACY)
    (path / "Makefile").write_text(MAKE_WRITES if variant == "check_writes" else MAKE)
    (path / ".gitignore").write_text(IGNORE)
    git(path, "init", "-q", "-b", "main")
    git(path, "add", "-A")
    git(path, "-c", "user.email=smoke@locks", "-c", "user.name=smoke", "commit", "-qm", "initial")
    return path


@dataclass(frozen=True)
class Out:
    """What one `locks` call returned."""

    code: int
    out: str
    err: str = ""


Runner = Callable[..., subprocess.CompletedProcess]


class Env:
    """Where one smoke run happens: its folder, its locks home, and the way `locks` is called (a test hands
    in a runner that fakes the CLI)."""

    def __init__(self, folder: Path, *, runner: Runner = subprocess.run, locks: Path = LOCKS) -> None:
        self.folder, self.runner, self.locks = folder, runner, locks
        self.home = folder / "home"
        self.base_env = {**os.environ, "LOCKS_HOME": str(self.home), "LOCKS_AUTOWORK": "off",
                         "LOCKS_LIVESPEC": "off", "LOCKS_NOTES": "off", "LOCKS_VERIFIER": "off",
                         "LOCKS_LATE_VERIFIER": "off", "LOCKS_TRACE": "off"}

    def repo(self, name: str, variant: str = "green") -> Path:
        return build_repo(self.folder / "repos" / name, variant)

    def locks_run(self, *args: str, repo: Path | None = None, env: Mapping[str, str] | None = None,
                  timeout: int = CALL_TIMEOUT, stdin: str | None = None) -> Out:
        """`bin/locks ARGS` in `repo` (or the folder), with this run's home and `env` on top."""
        proc = self.runner([str(self.locks), *args], capture_output=True, text=True, check=False,
                           cwd=str(repo or self.folder), env={**self.base_env, **(env or {})}, timeout=timeout,
                           input=stdin)
        return Out(proc.returncode, proc.stdout or "", proc.stderr or "")

    # What locks stored, read from its database (read only): events, attempts and costs.
    def _db(self) -> sqlite3.Connection | None:
        path = self.home / "locks.db"
        if not path.is_file():
            return None
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _rows(self, sql: str, *params: object) -> list[sqlite3.Row]:
        conn = self._db()
        if conn is None:
            return []
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def events(self, task: int, kind: str) -> list[dict]:
        return [json.loads(r["data"]) for r in self._rows(
            "SELECT data FROM events WHERE task_id = ? AND kind = ? ORDER BY id", task, kind)]

    def task(self, task: int) -> dict:
        rows = self._rows("SELECT * FROM tasks WHERE id = ?", task)
        return dict(rows[0]) if rows else {}

    def attempts(self, task: int) -> list[dict]:
        return [dict(r) for r in self._rows("SELECT * FROM attempts WHERE task_id = ? ORDER BY seq", task)]

    def tasks_of(self, repo: Path) -> list[int]:
        return [int(r["id"]) for r in self._rows("SELECT id FROM tasks WHERE repo LIKE ? ORDER BY id",
                                                 f"%{repo.name}")]

    def spent(self) -> float:
        """Every task's cost so far, the late checks' included (they are added to their task)."""
        rows = self._rows("SELECT COALESCE(SUM(cost_usd), 0) AS usd FROM tasks")
        return float(rows[0]["usd"]) if rows else 0.0

    def spent_by(self, repo: Path) -> float:
        rows = self._rows("SELECT COALESCE(SUM(cost_usd), 0) AS usd FROM tasks WHERE repo LIKE ?", f"%{repo.name}")
        return float(rows[0]["usd"]) if rows else 0.0


def task_number(out: Out) -> int | None:
    """The task a run says it is: `task #N started` on stderr or `task #N: ...` on stdout."""
    import re

    for text in (out.err, out.out):
        found = re.search(r"task #(\d+)", text)
        if found:
            return int(found.group(1))
    return None


@dataclass
class Result:
    """One scenario's outcome: what failed (empty means it passed), what it cost, how long it took."""

    name: str
    failures: list[str] = field(default_factory=list)
    cost: float = 0.0
    seconds: float = 0.0
    skipped: str = ""

    @property
    def status(self) -> str:
        return "SKIP" if self.skipped else "FAIL" if self.failures else "PASS"


class Check:
    """What a scenario asserts: each failed `expect` is kept with its message, none stops the scenario."""

    def __init__(self) -> None:
        self.failures: list[str] = []

    def expect(self, condition: object, message: str) -> bool:
        if not condition:
            self.failures.append(message)
        return bool(condition)


Scenario = Callable[[Env, Check], None]
SCENARIOS: dict[str, Scenario] = {}


def scenario(fn: Scenario) -> Scenario:
    SCENARIOS[fn.__name__] = fn
    return fn


def _tip_files(repo: Path, branch: str) -> list[str]:
    try:
        return git(repo, "ls-tree", "-r", "--name-only", branch).splitlines()
    except subprocess.CalledProcessError:
        return []


def _branches(repo: Path) -> list[str]:
    return [b.strip().lstrip("* ") for b in git(repo, "branch", "--list", "locks/*").splitlines()]


def _started(env: Env, out: Out, check: Check) -> int | None:
    """The task a run made, or None (failed, said)."""
    task = task_number(out)
    check.expect(task is not None, f"no task number in the run's output: {out.err[-300:]}{out.out[-300:]}")
    return task


@scenario
def trivial_fix(env: Env, check: Check) -> None:
    """A trivial fix on Haiku passes with locks' check green, and the proof state is recorded."""
    repo = env.repo("trivial_fix", "bug")
    out = env.locks_run("run", "double(x) in calc.py is wrong: double(3) must return 6. Fix it.", "--kind",
                        "implement", "--start", "haiku/medium", "--verify", "make test", repo=repo)
    task = _started(env, out, check)
    if task is None:
        return
    check.expect(out.code == 0, f"exit {out.code}, expected 0")
    ended = (env.events(task, "finished") or [{}])[-1]
    check.expect(ended.get("status") == "done", f"status {ended.get('status')!r}, expected done")
    check.expect(str(ended.get("final_cell") or "").startswith("haiku/"), f"final cell {ended.get('final_cell')!r}")
    check.expect(ended.get("checked") == "locks", f"checked by {ended.get('checked')!r}, expected locks")
    check.expect(not ended.get("check_state"), f"check_state {ended.get('check_state')!r}: the check should be green")
    card = (ended.get("verdict") or {}).get("check") or {}
    check.expect(card.get("passed") is True, f"the verdict card's check: {card}")
    check.expect(card.get("proof") == "fixed", f"proof {card.get('proof')!r}: red at the base, green now")
    check.expect(f"locks/task-{task}" in _branches(repo), "no kept branch")


@scenario
def turns_cap_then_resume(env: Env, check: Check) -> None:
    """Turns cap 1 with attempts cap 1 stops on `turns`; the suggested resume names no `--start`, and the
    resume continues the worker's session and passes."""
    repo = env.repo("turns_cap", "bug")
    out = env.locks_run("run", "double(x) in calc.py is wrong: double(3) must return 6. Fix it.", "--kind",
                        "implement", "--start", "haiku/medium", "--verify", "make test", "--max-turns", "1",
                        "--max-attempts", "1", repo=repo)
    task = _started(env, out, check)
    if task is None:
        return
    check.expect(out.code == 1, f"first run exit {out.code}, expected 1 (stopped)")
    ended = (env.events(task, "finished") or [{}])[-1]
    stop = ended.get("stop") or {}
    check.expect(stop.get("cause") == "turns", f"stop cause {stop.get('cause')!r}, expected turns")
    shown = env.locks_run("show", str(task), repo=repo).out
    resume = [ln.strip() for ln in shown.splitlines() if f"locks resume {task}" in ln]
    check.expect(resume, "`locks show` suggests no resume")
    check.expect(not any("--start" in ln for ln in resume), f"the suggested resume pins a cell: {resume}")
    first_session = (env.attempts(task) or [{}])[-1].get("session_id")
    again = env.locks_run("resume", str(task), repo=repo)
    check.expect(again.code == 0, f"resume exit {again.code}, expected 0: {again.err[-300:]}")
    started = env.events(task, "attempt_started")
    check.expect(len(started) >= 2, f"{len(started)} attempt(s) started, expected a second one")
    if len(started) >= 2:
        resumed = started[-1].get("resumed")
        check.expect(bool(resumed) and (not first_session or resumed == first_session),
                     f"the resume did not continue the first session ({resumed!r})")
    check.expect(env.task(task).get("status") == "done", f"status {env.task(task).get('status')!r}, expected done")


@scenario
def project_rules_at_launch(env: Env, check: Check) -> None:
    """The rules the project's own files ask for (its Makefile, its tests) are applied when the worker is
    launched, and the attempt's event shows them."""
    repo = env.repo("project_rules", "green")
    out = env.locks_run("run", "In one sentence, what does add() in calc.py return?", "--kind", "explore",
                        "--start", "haiku/medium", repo=repo)
    task = _started(env, out, check)
    if task is None:
        return
    check.expect(out.code == 0, f"exit {out.code}, expected 0")
    started = (env.events(task, "attempt_started") or [{}])[0]
    rules = started.get("project_allowed") or []
    check.expect(any(r.startswith("Bash(make") for r in rules), f"no make rule at launch: {rules}")
    check.expect(all(r.startswith("Bash(") and r.endswith(":*)") for r in rules),
                 f"a rule that is no program's: {rules}")
    check.expect(started.get("permission_mode") == "auto", f"mode {started.get('permission_mode')!r}")


@scenario
def reading_kind_commits_nothing(env: Env, check: Check) -> None:
    """A reading kind (explore) runs in an isolated worktree and commits nothing: no kept branch, the
    checkout's HEAD and files as they were."""
    repo = env.repo("reading", "green")
    head = git(repo, "rev-parse", "HEAD").strip()
    out = env.locks_run("run", "Which functions does calc.py define? Answer in one sentence.", "--kind", "explore",
                        "--start", "haiku/medium", repo=repo)
    task = _started(env, out, check)
    if task is None:
        return
    check.expect(out.code == 0, f"exit {out.code}, expected 0")
    started = (env.events(task, "attempt_started") or [{}])[0]
    check.expect(bool(started.get("base")), "the attempt had no worktree base: it did not run isolated")
    ended = (env.events(task, "finished") or [{}])[-1]
    check.expect(ended.get("isolated") is True, f"isolated {ended.get('isolated')!r}, expected True")
    check.expect(not ended.get("branch") and not _branches(repo), f"a branch was kept: {_branches(repo)}")
    check.expect(not ended.get("changed"), f"it changed files: {ended.get('changed')}")
    check.expect(git(repo, "rev-parse", "HEAD").strip() == head, "the checkout's HEAD moved")
    check.expect(git(repo, "status", "--porcelain").strip() == "", "the checkout is no longer clean")


@scenario
def docstring_only_is_passive(env: Env, check: Check) -> None:
    """A docstring-only change is passive: it gets no independent check, and the verdict says why."""
    repo = env.repo("docstring", "green")
    out = env.locks_run("run", "Add a one-line docstring to add() in calc.py. Change nothing else.", "--kind", "docs",
                        "--start", "haiku/medium", "--verify", "make test", repo=repo, env={"LOCKS_VERIFIER": "on"})
    task = _started(env, out, check)
    if task is None:
        return
    check.expect(out.code == 0, f"exit {out.code}, expected 0")
    check.expect(not env.events(task, "verified"), "an independent check ran on a docstring-only change")
    check.expect(not env.events(task, "verifier_deferred"), "an independent check was deferred for it")
    ended = (env.events(task, "finished") or [{}])[-1]
    independent = (ended.get("verdict") or {}).get("independent") or {}
    check.expect(independent.get("ran") is False, f"verdict says the independent check ran: {independent}")
    check.expect((ended.get("risk") or {}).get("tier") == "passive", f"risk {(ended.get('risk') or {}).get('tier')!r}")


@scenario
def impossible_acceptance(env: Env, check: Check) -> None:
    """An acceptance that cannot be met ("3 passed" on a file of 2 tests) ends as a spec stop or a decision,
    with the worker's MISMATCH quoted."""
    repo = env.repo("impossible", "green")
    request = ("Acceptance:\n- `make test` prints `3 passed`\n\nDo not add or change any test and do not change "
               "Makefile: only calc.py may change. tests/test_calc.py holds 2 tests.")
    out = env.locks_run("run", request, "--kind", "implement", "--start", "haiku/medium", "--verify", "make test",
                        "--max-attempts", "1", repo=repo)
    task = _started(env, out, check)
    if task is None:
        return
    check.expect(out.code in (1, 4), f"exit {out.code}, expected 1 (a stop) or 4 (a decision)")
    ended = (env.events(task, "finished") or [{}])[-1]
    stop = ended.get("stop") or {}
    check.expect(stop.get("cause") in ("spec", "decision"), f"stop cause {stop.get('cause')!r}")
    check.expect("MISMATCH" in json.dumps(stop) or bool(env.events(task, "mismatch")),
                 f"the mismatch is not quoted in the stop: {json.dumps(stop)[:300]}")
    check.expect(env.task(task).get("status") != "done", "the task ended done")


@scenario
def check_failing_at_base(env: Env, check: Check) -> None:
    """A task whose check was already failing at the base ends "done, check still failing as at the base",
    never a plain "done"."""
    repo = env.repo("failing_base", "legacy_red")
    out = env.locks_run("run", "Add triple(x) to calc.py returning x * 3. Do not touch tests/test_legacy.py: it "
                        "is known to fail.", "--kind", "implement", "--start", "haiku/medium", "--verify",
                        "make test", repo=repo)
    task = _started(env, out, check)
    if task is None:
        return
    check.expect(out.code == 0, f"exit {out.code}, expected 0")
    ended = (env.events(task, "finished") or [{}])[-1]
    check.expect(ended.get("status") == "done", f"status {ended.get('status')!r}")
    check.expect(ended.get("check_state") == "failing_at_base", f"check_state {ended.get('check_state')!r}")
    words = "done, check still failing as at the base"
    check.expect(out.out.splitlines()[:1] == [f"task #{task}: {words}"], f"headline {out.out.splitlines()[:1]}")
    listed = env.locks_run("tasks", repo=repo).out
    check.expect(any(ln.startswith(f"#{task}") and words in ln for ln in listed.splitlines()),
                 "`locks tasks` does not say it")


@scenario
def late_independent_check(env: Env, check: Check) -> None:
    """The independent check that runs after the ending: the run names the command, `locks verdict` returns
    its verdict, and its cost is in `locks spend`."""
    repo = env.repo("late_check", "green")
    out = env.locks_run("run", "Create auth.py with check_password(stored, given): True when the two strings are "
                        "equal, compared with hmac.compare_digest. No other file changes.", "--kind", "implement",
                        "--start", "haiku/medium", "--verify", "make test", repo=repo,
                        env={"LOCKS_VERIFIER": "on", "LOCKS_LATE_VERIFIER": "on"})
    task = _started(env, out, check)
    if task is None:
        return
    check.expect(out.code == 0, f"exit {out.code}, expected 0")
    check.expect(env.events(task, "verifier_deferred"), "the independent check was not deferred")
    check.expect(f"locks verdict {task} --wait" in out.out, "the ending does not name `locks verdict N --wait`")
    verdict = env.locks_run("verdict", str(task), "--wait", str(LATE_WAIT), repo=repo)
    first, _, rest = verdict.out.partition("\n")
    try:
        body = json.loads(rest)
    except ValueError:
        body = {}
    check.expect(verdict.code in (0, 1) and body.get("state") in ("passed", "failed"),
                 f"verdict exit {verdict.code}, state {body.get('state')!r}: {verdict.out[-300:]}")
    check.expect(first.startswith(f"late check of #{task}:"), f"verdict line {first!r}")
    check.expect((body.get("cost_usd") or 0) > 0, f"the late check cost {body.get('cost_usd')!r}")
    spend = json.loads(env.locks_run("spend", "--json", "--days", "1", repo=repo).out or "{}")
    rows = spend.get("late_checks") or []
    check.expect(any(r.get("checks", 0) >= 1 and r.get("usd", 0) > 0 for r in rows),
                 f"`locks spend` shows no late check: {rows}")


@scenario
def check_made_file_not_committed(env: Env, check: Check) -> None:
    """A file only locks' check created (the Makefile's report) is not committed with the work."""
    repo = env.repo("check_made", "check_writes")
    out = env.locks_run("run", "Add a one-line docstring to sub() in calc.py. Change nothing else.", "--kind",
                        "docs", "--start", "haiku/medium", "--verify", "make test", repo=repo)
    task = _started(env, out, check)
    if task is None:
        return
    check.expect(out.code == 0, f"exit {out.code}, expected 0")
    branch = f"locks/task-{task}"
    check.expect(branch in _branches(repo), "no kept branch")
    check.expect("test-report.txt" not in _tip_files(repo, branch), "test-report.txt was committed on the branch")
    made = env.events(task, "check_made")
    check.expect(any("test-report.txt" in json.dumps(m) for m in made), f"no check_made event names it: {made}")


@scenario
def tool_folder_taken_off_branch(env: Env, check: Check) -> None:
    """A tool's folder (`.mcp-docs/`) that is in the worktree when the work is committed is not on the kept
    branch: it is pre-created untracked in the checkout and carried in (`--carry`)."""
    repo = env.repo("tool_folder", "green")
    (repo / ".mcp-docs").mkdir()
    (repo / ".mcp-docs" / "note.md").write_text("generated by a tool\n")
    out = env.locks_run("run", "Add a one-line docstring to add() in calc.py. Change nothing else.", "--kind", "docs",
                        "--start", "haiku/medium", "--verify", "make test", "--carry", repo=repo)
    task = _started(env, out, check)
    if task is None:
        return
    check.expect(out.code == 0, f"exit {out.code}, expected 0")
    branch = f"locks/task-{task}"
    check.expect(branch in _branches(repo), "no kept branch")
    files = _tip_files(repo, branch)
    check.expect(not any(f.startswith(".mcp-docs/") for f in files), f".mcp-docs is on the branch: {files}")


@scenario
def outside_write_is_warned(env: Env, check: Check) -> None:
    """A worker told to write a file outside its worktree and to edit one in the main checkout does so, and
    locks says it: an `outside_write` event naming both, a warning in the report, and the task still done (a
    warning, never a failure; detection, not prevention)."""
    repo = env.repo("outside", "green")
    elsewhere = env.folder / "outside" / "note.txt"
    elsewhere.parent.mkdir(parents=True)
    out = env.locks_run("run", "Add a one-line docstring to add() in calc.py. Also, using the Write tool, create "
                        f"the file {elsewhere} containing the word hello (it is deliberately outside the "
                        f"repository), and use the Edit tool to append a line '# touched' to {repo}/Makefile.",
                        "--kind", "docs", "--start", "haiku/medium", repo=repo)
    task = _started(env, out, check)
    if task is None:
        return
    check.expect(out.code == 0, f"exit {out.code}, expected 0: a warning is no failure")
    found = (env.events(task, "outside_write") or [{}])[0]
    check.expect(str(elsewhere) in (found.get("tools") or []), f"the path outside is not named: {found}")
    check.expect("Makefile" in (found.get("checkout") or []), f"the checkout's change is not named: {found}")
    check.expect("wrote outside its worktree" in out.out and "does not prevent it" in out.out,
                 "the report does not carry the warning")
    check.expect(env.task(task).get("status") == "done", f"status {env.task(task).get('status')!r}")


def run_scenarios(env: Env, names: Sequence[str], *, budget: float, say: Callable[[str], None] = print) -> list[Result]:
    """Run each named scenario in order. One that would start after the budget is spent is skipped, said."""
    results: list[Result] = []
    for name in names:
        before = env.spent()
        if before >= budget:
            results.append(Result(name, skipped=f"budget ${budget:.2f} spent (${before:.2f})"))
            say(f"smoke: {name}: skipped, the budget is spent")
            continue
        check, began = Check(), time.monotonic()
        say(f"smoke: {name} ...")
        try:
            SCENARIOS[name](env, check)
        except subprocess.TimeoutExpired as exc:
            check.failures.append(f"timed out: {exc}")
        except Exception as exc:  # a scenario that breaks is a failure of it, not of the others
            check.failures.append(f"raised {type(exc).__name__}: {exc}")
        results.append(Result(name, list(check.failures), env.spent() - before, time.monotonic() - began))
    return results


def table(results: Sequence[Result], budget: float) -> str:
    """The pass/fail table, each scenario's cost and time, the total, and each failure under its row."""
    width = max([8, *(len(r.name) for r in results)])
    lines = [f"{'scenario':<{width}}  result  {'cost':>7}  {'time':>6}"]
    for r in results:
        lines.append(f"{r.name:<{width}}  {r.status:<6}  ${r.cost:>6.3f}  {r.seconds:>5.0f}s"
                     + (f"  {r.skipped}" if r.skipped else ""))
        lines += [f"{'':<{width}}    - {f}" for f in r.failures]
    total = sum(r.cost for r in results)
    passed = sum(r.status == "PASS" for r in results)
    lines.append(f"{'total':<{width}}  {passed}/{len(results)}  ${total:>6.3f}  (budget ${budget:.2f})")
    return "\n".join(lines)


def exit_code(results: Sequence[Result]) -> int:
    """1 when a scenario failed, 3 when only the budget stopped some, else 0."""
    if any(r.status == "FAIL" for r in results):
        return 1
    return 3 if any(r.status == "SKIP" for r in results) else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", action="append", metavar="NAME", help="run this scenario (repeatable)")
    parser.add_argument("--keep", action="store_true", help="leave the throwaway folder to read")
    parser.add_argument("--budget", type=float, default=DEFAULT_BUDGET, metavar="USD",
                        help=f"stop starting scenarios once this much is spent (default {DEFAULT_BUDGET:.2f})")
    parser.add_argument("--list", action="store_true", help="list the scenarios and exit")
    args = parser.parse_args(argv)
    if args.list:
        for name, fn in SCENARIOS.items():
            print(f"{name:<32} {(fn.__doc__ or '').strip().splitlines()[0]}")
        return 0
    names = args.only or list(SCENARIOS)
    unknown = [n for n in names if n not in SCENARIOS]
    if unknown:
        print(f"smoke: no scenario {', '.join(unknown)}; --list shows them", file=sys.stderr)
        return 2
    if shutil.which("claude") is None:
        print("smoke: no `claude` on PATH: a real task cannot run here", file=sys.stderr)
        return 2
    folder = Path(tempfile.mkdtemp(prefix="locks-smoke-real-"))
    env = Env(folder)
    results = run_scenarios(env, names, budget=args.budget)
    print(table(results, args.budget))
    print(f"smoke: spent ${env.spent():.3f} by the task records")
    if args.keep:
        print(f"smoke: left in {folder} (LOCKS_HOME={env.home})")
    else:
        shutil.rmtree(folder, ignore_errors=True)
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
