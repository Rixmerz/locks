"""The Python a check needs in a worktree that has none: found missing, made, or left alone."""
import subprocess
from pathlib import Path

from cauce import orchestrate, pyenv

CHECK = "python -m ruff check . && python -m pytest"


def project(root: Path, *, uv: bool = False, dev: bool = True) -> Path:
    root.mkdir(exist_ok=True)
    extras = '[project.optional-dependencies]\ndev = ["pytest"]\n' if dev else ""
    (root / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "1"\n{extras}')
    if uv:
        (root / "uv.lock").write_text("version = 1\n")
    return root


def bare_path(tmp_path: Path) -> dict[str, str]:
    """A PATH with no python on it: the machine of task #2032."""
    empty = tmp_path / "empty-bin"
    empty.mkdir(exist_ok=True)
    return {"PATH": str(empty)}


def fake_python(workdir: Path) -> None:
    binary = workdir / ".venv" / "bin" / "python"
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)


def test_programs_are_the_first_word_of_each_simple_command():
    assert pyenv.programs(CHECK) == ["python", "python"]
    chained = "FOO=1 pytest -q | tee out; cd x && ./.venv/bin/ruff ."
    assert pyenv.programs(chained) == ["pytest", "tee", "cd", "./.venv/bin/ruff"]
    assert pyenv.programs("echo 'open") == []


def test_a_python_program_that_does_not_resolve_is_named(tmp_path: Path):
    work = project(tmp_path / "w")
    assert pyenv.missing(CHECK, work, bare_path(tmp_path)) == "python"
    assert pyenv.missing("npm test", work, bare_path(tmp_path)) is None
    fake_python(work)
    assert pyenv.missing(CHECK, work, bare_path(tmp_path)) is None  # its own .venv leads the PATH
    assert pyenv.missing(".venv/bin/python -m pytest", work, bare_path(tmp_path)) is None
    assert pyenv.missing("./venv/bin/pytest", work, bare_path(tmp_path)) == "./venv/bin/pytest"


def test_the_recipe_is_uv_sync_with_the_dev_extra_only_where_the_project_has_both(tmp_path: Path):
    which = lambda name, **_: f"/bin/{name}"  # noqa: E731
    assert pyenv.recipe(project(tmp_path / "a", uv=True), which) == [["uv", "sync", "--extra", "dev"]]
    assert pyenv.recipe(project(tmp_path / "b", uv=True, dev=False), which) == [["uv", "sync"]]
    pip = pyenv.recipe(project(tmp_path / "c"), which)  # no uv.lock: uv sync would write one
    assert pip[0][1:] == ["-m", "venv", ".venv"] and pip[1][-2:] == ["-e", ".[dev]"]
    assert pyenv.recipe(project(tmp_path / "d", uv=True), lambda *a, **k: None)[1][-2:] == ["-e", ".[dev]"]
    (tmp_path / "e").mkdir()
    assert pyenv.recipe(tmp_path / "e", which) == []


def test_ensure_runs_the_steps_and_reports_whether_the_program_now_resolves(tmp_path: Path):
    work = project(tmp_path / "w", uv=True)
    ran = []

    def run(step, cwd, **_):
        ran.append(step)
        fake_python(Path(cwd))
        return subprocess.CompletedProcess(step, 0, "", "")

    env = {**bare_path(tmp_path)}
    # `uv` has to be found for the uv recipe: put a stub on the PATH recipe() reads.
    outcome = pyenv.ensure(CHECK, work, env, run=run)
    assert outcome is not None and outcome.made and ran
    assert pyenv.ensure(CHECK, work, env, run=run) is None  # now it resolves: nothing to do
    assert "made the Python environment for `python`" in outcome.text()


def test_ensure_says_why_it_could_not(tmp_path: Path):
    work = project(tmp_path / "w")
    env = bare_path(tmp_path)
    failed = pyenv.ensure(CHECK, work, env,
                          run=lambda step, **_: subprocess.CompletedProcess(step, 3, "", "no network"))
    assert failed and not failed.made and "exited 3: no network" in failed.error

    def hang(step, **kw):
        raise subprocess.TimeoutExpired(step, kw["timeout"])

    assert "did not finish" in pyenv.ensure(CHECK, work, env, run=hang).error
    (tmp_path / "plain").mkdir()
    assert "no Python project" in pyenv.ensure(CHECK, tmp_path / "plain", env).error


def test_an_environment_linked_from_the_checkout_is_never_rebuilt(tmp_path: Path):
    work = project(tmp_path / "w")
    (work / ".venv").symlink_to(tmp_path / "gone-checkout-venv")
    called = []
    outcome = pyenv.ensure(CHECK, work, bare_path(tmp_path), run=lambda *a, **k: called.append(a))
    assert outcome is not None and not outcome.made and not called and "linked" in outcome.error


def test_a_check_with_no_environment_makes_one_instead_of_exiting_127(tmp_path: Path, monkeypatch, capsys):
    work = project(tmp_path / "w")
    monkeypatch.setenv("PATH", f"{bare_path(tmp_path)['PATH']}:/bin")  # /bin: sh and echo, no python

    def run(step, cwd, **_):
        fake_python(Path(cwd))
        (Path(cwd) / ".venv" / "bin" / "python").write_text("#!/bin/sh\necho ran-in-venv\n")
        return subprocess.CompletedProcess(step, 0, "", "")

    real = pyenv.ensure
    monkeypatch.setattr(pyenv, "ensure", lambda command, workdir, env=None: real(command, workdir, env, run=run))
    assert orchestrate._run_check("python -c ignored", work) == (0, "ran-in-venv")
    assert "made the Python environment for `python`" in capsys.readouterr().err
