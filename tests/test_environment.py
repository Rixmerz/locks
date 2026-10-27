"""cauce doctor's environment rules: what makes tasks and checks fail for reasons that are no one's code."""
import json
import os
import shlex
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from cauce import cli, doctor, environment, link, pyenv
from cauce.adapters import livespec as livespec_adapter
from cauce.repo import key as repo_key
from cauce.store import Store
from tests.livespec_fixture import build

NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)


def executable(path: Path, text: str = "#!/bin/sh\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


def install(config: Path, version: str) -> Path:
    """An installed cauce in a Claude Code plugin cache: a manifest and a launcher."""
    root = config / "plugins" / "cache" / "rixmerz" / "cauce" / version
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "cauce", "version": version}))
    executable(root / "bin" / "cauce")
    return root


def registry(config: Path, *roots: Path) -> None:
    (config / "plugins").mkdir(parents=True, exist_ok=True)
    entries = [{"scope": "user", "installPath": str(r), "version": r.name} for r in roots]
    (config / "plugins" / "installed_plugins.json").write_text(json.dumps({"plugins": {"cauce@rixmerz": entries}}))


def python_project(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "1"\n[project.optional-dependencies]\n'
                                         'dev = ["pytest"]\n')
    return root


def task(store: Store, cwd: Path, verify: str | None = None, *, status: str = "done", repo: str = "r") -> dict:
    return store.create_task("x", status=status, source="cauce", repo=repo, cwd=str(cwd),
                             **({"options": json.dumps({"verify": verify})} if verify else {}))


def env_of(tmp_path: Path, *path: Path | str) -> dict[str, str]:
    return {"HOME": str(tmp_path / "home"), "CLAUDE_CONFIG_DIR": str(tmp_path / "claude-config"),
            "PATH": os.pathsep.join(map(str, path))}


# --- a check whose interpreter does not resolve ---------------------------------------------


def test_a_verify_naming_python_where_none_resolves_is_broken_and_fixed_by_making_the_environment(
        store: Store, tmp_path: Path, monkeypatch):
    work = python_project(tmp_path / "w")
    blocked = task(store, work, "python -m ruff check . && python -m pytest", status="blocked")
    task(store, work, "npm test")
    env = env_of(tmp_path, tmp_path / "empty")
    found = environment.check(store, env=env, now=NOW, days=0)
    rule = next(f for f in found if f.rule == "verify-cannot-resolve-interpreter")
    assert rule.severity == doctor.BROKEN and rule.task_id == blocked["id"] and rule.fixable
    assert "names `python`" in rule.what and "exits 127" in rule.what
    assert rule.fix.startswith(f"cd {work} && ") and "-m venv .venv" in rule.fix
    assert "pip install -e '.[dev]'" in rule.fix
    ran = []

    def run(step, cwd, **_):
        ran.append(step)
        executable(Path(cwd) / ".venv" / "bin" / "python")
        return subprocess.CompletedProcess(step, 0, "", "")

    real = pyenv.ensure
    monkeypatch.setattr(pyenv, "ensure", lambda command, workdir, env=None: real(command, workdir, env, run=run))
    done = doctor.apply(found)
    assert ran and done == [f"[verify-cannot-resolve-interpreter] made the Python environment for `python`: "
                            f"{' && '.join(shlex.join(s) for s in ran)}"]
    # Read again: the environment is there now, so it is no longer found.
    assert "verify-cannot-resolve-interpreter" not in {f.rule for f in environment.check(store, env=env, now=NOW)}


def test_a_verify_that_resolves_is_old_or_belongs_to_a_missing_folder_says_nothing(store: Store, tmp_path: Path):
    work = python_project(tmp_path / "w")
    executable(work / ".venv" / "bin" / "python")
    task(store, work, "python -m x")
    task(store, tmp_path / "gone", "python -m x")
    task(store, work)
    assert not [f for f in environment.check(store, env=env_of(tmp_path, tmp_path / "empty"), now=NOW)
                if f.rule == "verify-cannot-resolve-interpreter"]


def test_a_verify_in_a_folder_that_is_no_python_project_is_found_but_not_mended(store: Store, tmp_path: Path):
    plain = tmp_path / "plain"
    plain.mkdir()
    task(store, plain, "pytest", status="blocked")
    found = environment.check(store, env=env_of(tmp_path, tmp_path / "empty"), now=NOW)
    rule = next(f for f in found if f.rule == "verify-cannot-resolve-interpreter")
    assert not rule.fixable and "no Python project" in rule.fix


# --- the plugin cache and the cauce on PATH -------------------------------------------------


def test_older_installs_are_moved_aside_never_the_newest_nor_one_a_project_still_names(
        store: Store, tmp_path: Path):
    config = tmp_path / "claude-config"
    roots = {v: install(config, v) for v in ("0.1.0", "0.2.0", "0.9.0", "0.10.0")}
    registry(config, roots["0.2.0"], roots["0.10.0"])
    env = env_of(tmp_path)
    rule = next(f for f in environment.check(store, env=env, now=NOW) if f.rule == "old-cauce-installs")
    assert rule.severity == doctor.SUSPECT and rule.fixable and "beside 0.10.0 (0.1.0, 0.9.0)" in rule.what
    assert "0.2.0" not in rule.what
    said = doctor.apply([rule])[0]
    aside = Path(os.environ["CAUCE_HOME"]) / "work" / environment.PRUNED / "20261027T120000"
    assert not roots["0.1.0"].exists() and not roots["0.9.0"].exists()
    assert roots["0.2.0"].is_dir() and roots["0.10.0"].is_dir()  # the newest and the named one stay
    assert (aside / "0.1.0" / "bin" / "cauce").is_file()  # moved, not deleted
    assert f"mv {aside / '0.1.0'} {roots['0.1.0']}" in said
    # Putting one back is the command it printed.
    shutil.move(str(aside / "0.1.0"), str(roots["0.1.0"]))
    assert environment.check(store, env=env, now=NOW)[0].rule == "old-cauce-installs"


def test_one_install_or_only_current_ones_have_nothing_to_prune(store: Store, tmp_path: Path):
    install(tmp_path / "claude-config", "0.5.0")
    assert environment.check(store, env=env_of(tmp_path), now=NOW) == []


def test_a_cauce_on_path_that_is_an_old_versioned_folder_is_broken_and_the_fix_writes_the_shim(
        store: Store, tmp_path: Path):
    config = tmp_path / "claude-config"
    old, new = install(config, "0.1.0"), install(config, "0.2.0")
    registry(config, new, old)
    shim_dir = tmp_path / "home" / ".local" / "bin"
    env = env_of(tmp_path, shim_dir, old / "bin")
    rule = next(f for f in environment.check(store, env=env, now=NOW) if f.rule == "cauce-on-path-is-old")
    assert rule.severity == doctor.BROKEN and rule.fixable and str(old / "bin" / "cauce") in rule.what
    said = doctor.apply([rule])[0]
    shim = shim_dir / "cauce"
    assert link.MARKER in shim.read_text() and "new shells run it first" in said and "cauce link --remove" in said
    # The shim is ours now: PATH still reaches the old folder first, so it stays, with nothing to write.
    again = next(f for f in environment.check(store, env=env_of(tmp_path, old / "bin", shim_dir), now=NOW)
                 if f.rule == "cauce-on-path-is-old")
    assert not again.fixable and f"put {shim_dir} before {old / 'bin'} in PATH" in again.fix


def test_a_shim_written_behind_the_old_folder_says_the_path_needs_changing(store: Store, tmp_path: Path):
    config = tmp_path / "claude-config"
    old, new = install(config, "0.1.0"), install(config, "0.2.0")
    registry(config, new, old)
    shim_dir = tmp_path / "home" / ".local" / "bin"
    rule = next(f for f in environment.check(store, env=env_of(tmp_path, old / "bin", shim_dir), now=NOW)
                if f.rule == "cauce-on-path-is-old")
    assert f"put {shim_dir} before {old / 'bin'} in PATH for it to win" in doctor.apply([rule])[0]


def test_a_cauce_of_the_person_s_in_the_shim_place_is_never_overwritten(store: Store, tmp_path: Path):
    config = tmp_path / "claude-config"
    old, new = install(config, "0.1.0"), install(config, "0.2.0")
    registry(config, new, old)
    shim = executable(tmp_path / "home" / ".local" / "bin" / "cauce", "#!/bin/sh\necho mine\n")
    rule = next(f for f in environment.check(store, env=env_of(tmp_path, old / "bin", shim.parent), now=NOW)
                if f.rule == "cauce-on-path-is-old")
    assert not rule.fixable and "is not a `cauce link` shim" in rule.fix
    assert doctor.apply([rule]) == [] and "mine" in shim.read_text()


def test_a_cauce_on_path_that_is_the_newest_is_fine(store: Store, tmp_path: Path):
    config = tmp_path / "claude-config"
    old, new = install(config, "0.1.0"), install(config, "0.2.0")
    registry(config, new, old)
    found = environment.check(store, env=env_of(tmp_path, new / "bin", old / "bin"), now=NOW)
    assert "cauce-on-path-is-old" not in {f.rule for f in found}


# --- the livespec index ---------------------------------------------------------------------


def test_a_livespec_index_older_than_the_last_commit_is_found_and_refreshed_by_livespec_itself(
        store: Store, tmp_path: Path, git_repo: Path, monkeypatch):
    bindir = tmp_path / "bin"
    executable(bindir / "uvx")
    build(git_repo, indexed_at="2000-01-01 00:00:00")
    ran = []
    adapter = livespec_adapter.Livespec(
        env={"PATH": str(bindir), "CLAUDE_CONFIG_DIR": str(tmp_path / "cc")},
        runner=lambda argv, **_: ran.append(argv) or subprocess.CompletedProcess(argv, 0, "", ""))
    monkeypatch.setattr("cauce.adapters.default_adapters", lambda env=None, **_: [adapter])
    found = environment.check(store, repo_dir=git_repo, env=env_of(tmp_path), now=NOW)
    rule = next(f for f in found if f.rule == "livespec-index-stale")
    assert rule.severity == doctor.SUSPECT and rule.fixable and "indexed 2000-01-01 00:00:00 UTC" in rule.what
    assert f"cauce doctor --fix --repo {git_repo}" in rule.fix
    assert doctor.apply([rule]) == ["[livespec-index-stale] livespec index refreshed"] and ran
    assert environment.check(store, env=env_of(tmp_path), now=NOW) == []  # no repository: nothing to read


def test_a_current_or_missing_index_is_not_stale(store: Store, tmp_path: Path, git_repo: Path, monkeypatch):
    bindir = tmp_path / "bin"
    executable(bindir / "uvx")
    adapter = livespec_adapter.Livespec(env={"PATH": str(bindir), "CLAUDE_CONFIG_DIR": str(tmp_path / "cc")})
    monkeypatch.setattr("cauce.adapters.default_adapters", lambda env=None, **_: [adapter])
    assert environment.check(store, repo_dir=git_repo, env=env_of(tmp_path), now=NOW) == []  # not indexed yet
    build(git_repo)
    assert environment.check(store, repo_dir=git_repo, env=env_of(tmp_path), now=NOW) == []  # indexed after the commit


# --- tests that read the machine ------------------------------------------------------------


def suite(root: Path, *, hiding: bool = False) -> Path:
    """A repository whose code looks for `rastro` on the PATH, and a test folder."""
    (root / "src").mkdir(parents=True)
    (root / "src" / "mod.py").write_text("import shutil\n\n\ndef has():\n    return shutil.which('rastro')\n")
    (root / "tests").mkdir()
    fixture = ("import pytest\n\n\n@pytest.fixture(autouse=True)\ndef _hide(monkeypatch):\n"
               "    import shutil\n    monkeypatch.setattr(shutil, 'which', lambda *a, **k: None)\n"
               if hiding else "import pytest\n\n\n@pytest.fixture\ndef plain():\n    return 1\n")
    (root / "tests" / "conftest.py").write_text(fixture)
    return root


def test_a_program_on_the_path_the_code_looks_for_and_nothing_hides_is_said_at_the_suite_level(
        store: Store, tmp_path: Path):
    repo = suite(tmp_path / "r")
    executable(tmp_path / "host" / "rastro")
    env = env_of(tmp_path, tmp_path / "host")
    rule = next(f for f in environment.check(store, repo_dir=repo, env=env, now=NOW)
                if f.rule == "tests-depend-on-host-path")
    assert rule.severity == doctor.SUSPECT and not rule.fixable
    assert "rastro is on this machine's PATH" in rule.what and "--probe-tests" in rule.fix
    # The machine has no such program, or the suite hides it: nothing to say.
    assert not environment.check(store, repo_dir=repo, env=env_of(tmp_path, tmp_path / "none"), now=NOW)
    hiding = suite(tmp_path / "h", hiding=True)
    assert not environment.check(store, repo_dir=hiding, env=env, now=NOW)


def test_the_probe_names_the_tests_that_fail_with_the_program_and_pass_without_it(store: Store, tmp_path: Path):
    repo = suite(tmp_path / "r")
    host = tmp_path / "host"
    executable(host / "rastro")
    executable(host / "uv")
    env = env_of(tmp_path, host)
    calls = []

    def run(argv, cwd, env, **_):
        calls.append((argv, env["PATH"]))
        if len(calls) == 1:
            out = "FAILED tests/test_a.py::test_depends - assert 1\nFAILED tests/test_a.py::test_broken - boom\n"
        else:
            # Without the program only the test that is really broken still fails.
            assert shutil.which("rastro", path=env["PATH"]) is None and shutil.which("uv", path=env["PATH"])
            out = "FAILED tests/test_a.py::test_broken - boom\n"
        return subprocess.CompletedProcess(argv, 1, out, "")

    assert environment.probe_host_tests(repo, env, run=run) == ["tests/test_a.py::test_depends"]
    assert calls[1][0][-2:] == ["tests/test_a.py::test_depends", "tests/test_a.py::test_broken"]
    calls.clear()
    found = environment.check(store, repo_dir=repo, env=env, now=NOW, probe_tests=True, run=run)
    rule = next(f for f in found if f.rule == "tests-depend-on-host-path")
    assert "1 test(s) fail with rastro" in rule.what and "tests/test_a.py::test_depends" in rule.what
    assert "test_broken" not in rule.what


def test_a_probe_that_finds_every_test_green_or_cannot_run_the_suite_says_which(store: Store, tmp_path: Path):
    repo = suite(tmp_path / "r")
    executable(tmp_path / "host" / "rastro")
    env = env_of(tmp_path, tmp_path / "host")
    green = lambda argv, **_: subprocess.CompletedProcess(argv, 0, "all passed\n", "")  # noqa: E731
    assert environment.probe_host_tests(repo, env, run=green) == []
    assert not [f for f in environment.check(store, repo_dir=repo, env=env, now=NOW, probe_tests=True, run=green)
                if f.rule == "tests-depend-on-host-path"]  # probed, and none depends: no suite-level warning either
    error = lambda argv, **_: subprocess.CompletedProcess(argv, 2, "ERROR collecting\n", "")  # noqa: E731
    assert environment.probe_host_tests(repo, env, run=error) is None

    def hang(argv, **kw):
        raise subprocess.TimeoutExpired(argv, kw["timeout"])

    rule = next(f for f in environment.check(store, repo_dir=repo, env=env, now=NOW, probe_tests=True, run=hang)
                if f.rule == "tests-probe-failed")
    assert "could not be run" in rule.what


# --- the command ----------------------------------------------------------------------------


def test_cauce_doctor_prints_each_finding_with_its_fix_and_fix_applies_only_the_safe_ones(
        store: Store, tmp_path: Path, git_repo: Path, monkeypatch, capsys):
    config = tmp_path / "claude-config"
    roots = {v: install(config, v) for v in ("0.1.0", "0.2.0", "0.3.0")}
    registry(config, roots["0.3.0"])
    monkeypatch.setenv("PATH", f"{tmp_path / 'empty'}{os.pathsep}/usr/bin{os.pathsep}/bin")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert cli.main(["doctor", "--repo", str(git_repo)]) == 0
    out = capsys.readouterr().out
    assert "[old-cauce-installs] 2 older cauce install(s)" in out and "(`cauce doctor --fix` does this)" in out
    assert roots["0.1.0"].exists()  # a plain doctor writes nothing
    assert cli.main(["doctor", "--fix", "--json", "--repo", str(git_repo)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [f["rule"] for f in report["findings"]] == ["old-cauce-installs"] and report["findings"][0]["fixable"]
    assert len(report["fixed"]) == 1 and report["fixed"][0].startswith("[old-cauce-installs] moved 2 older")
    assert report["after"] == [] and not roots["0.1.0"].exists() and roots["0.3.0"].is_dir()
    assert cli.main(["doctor", "--fix", "--repo", str(git_repo)]) == 0
    assert "nothing to fix" in capsys.readouterr().out


def test_a_broken_environment_finding_that_the_fix_could_not_clear_still_exits_1(
        store: Store, tmp_path: Path, git_repo: Path, monkeypatch, capsys):
    plain = tmp_path / "plain"
    plain.mkdir()
    task(store, plain, "pytest", status="blocked", repo=repo_key(git_repo))
    monkeypatch.setenv("PATH", f"{tmp_path / 'empty'}{os.pathsep}/usr/bin{os.pathsep}/bin")
    assert cli.main(["doctor", "--fix", "--repo", str(git_repo)]) == 1
    assert "[verify-cannot-resolve-interpreter]" in capsys.readouterr().out
