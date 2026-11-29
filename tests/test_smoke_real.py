"""`scripts/smoke_real.py` without the network: its repository builder, its table, its budget stop and its
scenario harness, with the `locks` CLI faked."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "smoke_real.py"


@pytest.fixture(scope="module")
def smoke():
    spec = importlib.util.spec_from_file_location("smoke_real", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["smoke_real"] = module
    spec.loader.exec_module(module)
    return module


pytestmark = pytest.mark.skipif(subprocess.run([sys.executable, "-c", "import pytest"], check=False).returncode,
                                reason="the throwaway repositories' `make test` needs pytest")


def _make(repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["make", "test"], cwd=repo, capture_output=True, text=True, check=False)


def _clean(repo: Path) -> None:
    subprocess.run(["git", "-C", str(repo), "clean", "-fdxq"], check=True)


def test_the_green_repository_has_two_passing_tests_on_one_commit(smoke, tmp_path):
    repo = smoke.build_repo(tmp_path / "r")
    made = _make(repo)
    assert made.returncode == 0 and "2 passed" in made.stdout
    assert smoke.git(repo, "rev-list", "--count", "HEAD").strip() == "1"
    assert smoke.git(repo, "branch", "--show-current").strip() == "main"
    _clean(repo)
    assert smoke.git(repo, "status", "--porcelain").strip() == ""


def test_the_bug_variant_fails_its_check_at_the_base_and_the_legacy_one_always_does(smoke, tmp_path):
    bug = smoke.build_repo(tmp_path / "bug", "bug")
    made = _make(bug)
    assert made.returncode != 0 and "1 failed, 2 passed" in made.stdout and "test_double" in made.stdout
    legacy = smoke.build_repo(tmp_path / "legacy", "legacy_red")
    made = _make(legacy)
    assert made.returncode != 0 and "test_legacy_behaviour" in made.stdout and "2 passed" in made.stdout


def test_the_check_writes_variant_leaves_a_file_only_the_check_made(smoke, tmp_path):
    repo = smoke.build_repo(tmp_path / "w", "check_writes")
    assert not (repo / "test-report.txt").exists()
    assert _make(repo).returncode == 0 and (repo / "test-report.txt").is_file()
    assert "test-report.txt" in smoke.git(repo, "status", "--porcelain")  # untracked, ignored by nothing


def test_an_unknown_variant_is_refused_before_anything_is_made(smoke, tmp_path):
    with pytest.raises(ValueError, match="unknown variant"):
        smoke.build_repo(tmp_path / "x", "nope")
    assert not (tmp_path / "x").exists()


class FakeCli:
    """A `runner` standing in for `bin/locks`: each call is recorded; `answers` maps the first word of the
    call to what it returns, and `on_call` may write the store a real run would."""

    def __init__(self, answers=None, on_call=None):
        self.calls, self.answers, self.on_call = [], answers or {}, on_call

    def __call__(self, argv, **kwargs):
        self.calls.append((argv[1:], kwargs))
        if self.on_call:
            self.on_call(argv[1:], kwargs)
        code, out, err = self.answers.get(argv[1], (0, "", ""))
        return subprocess.CompletedProcess(argv, code, out, err)


def _store(home: Path) -> sqlite3.Connection:
    home.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(home / "locks.db")
    conn.executescript("CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, repo TEXT, status TEXT, "
                       "cost_usd REAL DEFAULT 0);"
                       "CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, task_id INT, ts TEXT, kind TEXT, "
                       "data TEXT);"
                       "CREATE TABLE IF NOT EXISTS attempts (id INTEGER PRIMARY KEY, task_id INT, seq INT, "
                       "session_id TEXT);")
    return conn


def test_locks_runs_in_the_repo_with_the_runs_own_home_and_the_overrides_on_top(smoke, tmp_path):
    cli = FakeCli({"show": (0, "shown", "")})
    env = smoke.Env(tmp_path, runner=cli, locks=Path("/x/bin/locks"))
    out = env.locks_run("show", "1", repo=tmp_path / "r", env={"LOCKS_VERIFIER": "on"})
    argv, kwargs = cli.calls[0]
    assert out == smoke.Out(0, "shown", "") and argv == ["show", "1"]
    assert kwargs["cwd"] == str(tmp_path / "r")
    assert kwargs["env"]["LOCKS_HOME"] == str(tmp_path / "home")
    assert kwargs["env"]["LOCKS_VERIFIER"] == "on" and kwargs["env"]["LOCKS_LATE_VERIFIER"] == "off"


def test_the_task_number_is_read_from_either_stream(smoke):
    assert smoke.task_number(smoke.Out(0, "task #7: done\n", "locks: task #7 started")) == 7
    assert smoke.task_number(smoke.Out(1, "", "locks: task #12 started: x")) == 12
    assert smoke.task_number(smoke.Out(2, "usage: locks", "")) is None


def test_spent_reads_every_tasks_cost_and_a_missing_store_is_zero(smoke, tmp_path):
    env = smoke.Env(tmp_path)
    assert env.spent() == 0.0
    conn = _store(env.home)
    conn.executemany("INSERT INTO tasks (repo, cost_usd) VALUES (?, ?)", [("/a/one", 0.25), ("/a/two", 0.5)])
    conn.commit()
    assert env.spent() == pytest.approx(0.75) and env.spent_by(Path("/z/one")) == pytest.approx(0.25)


def _spender(smoke, monkeypatch, env, costs, fail=()):
    """Scenarios that each add a task costing `costs[name]`; the names in `fail` assert something false."""
    conn = _store(env.home)
    monkeypatch.setattr(smoke, "SCENARIOS", {})
    for name, usd in costs.items():
        def fn(env_, check, name=name, usd=usd):
            conn.execute("INSERT INTO tasks (repo, cost_usd) VALUES (?, ?)", (f"/r/{name}", usd))
            conn.commit()
            check.expect(name not in fail, f"{name} did not hold")
        fn.__name__, fn.__doc__ = name, f"{name} doc."
        smoke.SCENARIOS[name] = fn


def test_the_budget_stops_the_scenarios_that_have_not_started(smoke, tmp_path, monkeypatch):
    env = smoke.Env(tmp_path)
    _spender(smoke, monkeypatch, env, {"a": 0.4, "b": 0.4, "c": 0.4, "d": 0.4})
    said: list[str] = []
    results = smoke.run_scenarios(env, list(smoke.SCENARIOS), budget=0.5, say=said.append)
    assert [r.status for r in results] == ["PASS", "PASS", "SKIP", "SKIP"]
    assert [round(r.cost, 2) for r in results] == [0.4, 0.4, 0.0, 0.0]
    assert "budget $0.50 spent" in results[2].skipped
    assert smoke.exit_code(results) == 3  # nothing failed, but not everything ran
    text = smoke.table(results, 0.5)
    assert "SKIP" in text and "budget $0.50 spent" in text and "total" in text and "$ 0.800" in text


def test_a_failed_expectation_fails_the_run_and_a_raising_scenario_does_not_stop_the_others(smoke, tmp_path,
                                                                                            monkeypatch):
    env = smoke.Env(tmp_path)
    _spender(smoke, monkeypatch, env, {"a": 0.1, "b": 0.1, "c": 0.1}, fail=("b",))

    def boom(env_, check):
        raise RuntimeError("the CLI blew up")
    boom.__name__, boom.__doc__ = "boom", "raises."
    smoke.SCENARIOS["boom"] = boom
    results = smoke.run_scenarios(env, list(smoke.SCENARIOS), budget=5, say=lambda _: None)
    by = {r.name: r for r in results}
    assert [by[n].status for n in ("a", "b", "c", "boom")] == ["PASS", "FAIL", "PASS", "FAIL"]
    assert by["b"].failures == ["b did not hold"] and "RuntimeError" in by["boom"].failures[0]
    assert smoke.exit_code(results) == 1  # a failure outranks a skip
    text = smoke.table(results, 5)
    assert "- b did not hold" in text and "2/4" in text


def test_a_timed_out_call_is_a_failure_of_its_scenario(smoke, tmp_path, monkeypatch):
    env = smoke.Env(tmp_path)
    _store(env.home)
    monkeypatch.setattr(smoke, "SCENARIOS", {})

    def slow(env_, check):
        raise subprocess.TimeoutExpired("locks", 1)
    slow.__name__, slow.__doc__ = "slow", "times out."
    smoke.SCENARIOS["slow"] = slow
    [result] = smoke.run_scenarios(env, ["slow"], budget=1, say=lambda _: None)
    assert result.status == "FAIL" and "timed out" in result.failures[0]


def test_the_whole_harness_passes_trivial_fix_against_a_faked_cli(smoke, tmp_path):
    """The scenario's assertions run on what the store holds and on the repository's branches, with the CLI
    faked by a function that writes both as a real run would."""
    env_holder = {}

    def on_call(argv, kwargs):
        if argv[0] != "run":
            return
        repo = Path(kwargs["cwd"])
        conn = _store(Path(kwargs["env"]["LOCKS_HOME"]))
        conn.execute("INSERT INTO tasks (id, repo, status, cost_usd) VALUES (1, ?, 'done', 0.01)", (str(repo),))
        finished = {"status": "done", "final_cell": "haiku/medium", "checked": "locks", "stop": None,
                    "verdict": {"check": {"passed": True, "proof": "fixed"}}}
        conn.execute("INSERT INTO events (task_id, ts, kind, data) VALUES (1, 'now', 'finished', ?)",
                     (json.dumps(finished),))
        conn.commit()
        smoke.git(repo, "branch", "locks/task-1")
        env_holder["repo"] = repo

    cli = FakeCli({"run": (0, "task #1: done\n", "locks: task #1 started")}, on_call)
    env = smoke.Env(tmp_path, runner=cli)
    [result] = smoke.run_scenarios(env, ["trivial_fix"], budget=1, say=lambda _: None)
    assert result.failures == [] and result.status == "PASS" and result.cost == pytest.approx(0.01)
    argv = cli.calls[0][0]
    assert argv[:2] == ["run", "double(x) in calc.py is wrong: double(3) must return 6. Fix it."]
    assert argv[argv.index("--start") + 1] == "haiku/medium" and argv[argv.index("--verify") + 1] == "make test"
    # The same scenario against a CLI that did less says what was missing, and does not raise.
    cli2 = FakeCli({"run": (1, "task #1: failed\n", "")})
    env2 = smoke.Env(tmp_path / "second", runner=cli2)
    [bad] = smoke.run_scenarios(env2, ["trivial_fix"], budget=1, say=lambda _: None)
    assert bad.status == "FAIL" and any("exit 1" in f for f in bad.failures)


def test_main_lists_refuses_an_unknown_name_and_needs_claude(smoke, capsys, monkeypatch):
    assert smoke.main(["--list"]) == 0 and "trivial_fix" in capsys.readouterr().out
    assert smoke.main(["--only", "nope"]) == 2 and "no scenario nope" in capsys.readouterr().err
    monkeypatch.setattr(smoke.shutil, "which", lambda name: None)
    assert smoke.main(["--only", "trivial_fix"]) == 2 and "no `claude` on PATH" in capsys.readouterr().err


def test_every_scenario_is_documented_and_the_release_docs_name_the_script(smoke):
    assert len(smoke.SCENARIOS) >= 10
    assert all((fn.__doc__ or "").strip() for fn in smoke.SCENARIOS.values())
    claude = (SCRIPT.parents[1] / "CLAUDE.md").read_text()
    assert "scripts/smoke_real.py" in claude and "real smoke" in claude
