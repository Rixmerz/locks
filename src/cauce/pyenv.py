"""The Python a check needs, in a worktree that has none.

A task's worktree gets the checkout's `.venv` linked in, except when the lockfile beside it
differs (`isolate.Workspace.stale`) or the checkout has none. A check such as `python -m ruff
check . && python -m pytest` then exits 127, and the task is blocked as `environment` for a
fault that is no one's work. This module reads which Python programs a check command names,
whether they resolve in a directory (its own `.venv/bin` first, then the PATH), and the steps
that make a virtualenv there (`uv sync` when the project has a `uv.lock`, else `venv` + `pip`).

A `.venv` that is a symlink is the person's, shared with their checkout: never rebuilt here.

Standard library only.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

#: Programs that come from a Python environment: a check naming one needs it.
_TOOL = re.compile(r"(?:python(?:3(?:\.\d+)?)?|pip3?|pytest|ruff|coverage|mypy)")
#: The virtualenv folders a project keeps beside its code, in the order they are tried.
ENV_DIRS = (".venv", "venv")
#: Files that say a folder is a Python project.
PROJECT_FILES = ("pyproject.toml", "requirements.txt", "setup.py")
#: How long making the environment may take: a first sync downloads every dependency.
SYNC_TIMEOUT_S = 600
#: How much of a failed step's output is kept.
ERROR_KEPT = 400
_SEPARATORS = frozenset({"&&", "||", ";", "|", "&", "(", ")", ";;", "|&"})
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


@dataclass(frozen=True)
class Outcome:
    """What `ensure` did about a program a check could not find."""
    program: str
    #: Whether the environment was made and the program now resolves.
    made: bool
    #: The steps run (or, when none ran, the ones that would have), as shell text.
    steps: tuple[str, ...] = ()
    #: Why nothing was made, or which step failed and how.
    error: str = ""

    def text(self) -> str:
        if self.made:
            return f"made the Python environment for `{self.program}`: {' && '.join(self.steps)}"
        return f"could not make the Python environment for `{self.program}`: {self.error}"


def programs(command: str) -> list[str]:
    """The program each simple command of a shell string runs, in order; none when the string
    cannot be read (an open quote). Environment assignments in front of a program are skipped."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return []
    found: list[str] = []
    starting = True
    for token in tokens:
        if token in _SEPARATORS:
            starting = True
        elif starting and not _ASSIGNMENT.match(token):
            found.append(token)
            starting = False
    return found


def env_dirs(workdir: Path) -> list[Path]:
    """The `bin` of each virtualenv `workdir` holds that has one."""
    return [workdir / name / "bin" for name in ENV_DIRS if (workdir / name / "bin").is_dir()]


def path_for(workdir: Path, path: str | None) -> str:
    """`path` with the virtualenvs of `workdir` first: `python` there is the project's."""
    return os.pathsep.join([*map(str, env_dirs(workdir)), *([path] if path else [])])


def missing(command: str, workdir: Path, env: Mapping[str, str] | None = None) -> str | None:
    """The first Python program of a check that does not resolve from `workdir`, or None.
    A program given as a path counts only when it sits in the project's own environment."""
    env = os.environ if env is None else env
    path = path_for(workdir, env.get("PATH"))
    for program in programs(command):
        if "/" in program:
            inside = re.fullmatch(r"(?:\./)?(?:\.?venv)/bin/[^/]+", program)
            if inside and not os.access(workdir / program, os.X_OK):
                return program
        elif _TOOL.fullmatch(program) and shutil.which(program, path=path) is None:
            return program
    return None


def _has_dev_extra(pyproject: Path) -> bool:
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    extras = (data.get("project") or {}).get("optional-dependencies")
    return isinstance(extras, dict) and "dev" in extras


def recipe(workdir: Path, which: Callable[..., str | None] = shutil.which) -> list[list[str]]:
    """The steps that make `workdir`'s virtualenv, or none when it is no Python project.
    `uv sync` with the project's `dev` extra when it has a `uv.lock` (it would write one
    otherwise, a tracked file); else `venv` and `pip install` of the project."""
    if not any((workdir / name).is_file() for name in PROJECT_FILES):
        return []
    pyproject = workdir / "pyproject.toml"
    extra = _has_dev_extra(pyproject)
    if (workdir / "uv.lock").is_file() and which("uv"):
        return [["uv", "sync", *(["--extra", "dev"] if extra else [])]]
    install = (["-r", "requirements.txt"] if (workdir / "requirements.txt").is_file() and not pyproject.is_file()
               else ["-e", ".[dev]" if extra else "."])
    folder = ENV_DIRS[0]
    return [[sys.executable, "-m", "venv", folder], [f"{folder}/bin/python", "-m", "pip", "install", *install]]


def ensure(command: str, workdir: Path, env: Mapping[str, str] | None = None, *,
           run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> Outcome | None:
    """Make the environment a check needs when a program of it does not resolve: None when
    everything resolves (nothing was needed), else what was done and whether it worked."""
    env = dict(os.environ if env is None else env)
    gone = missing(command, workdir, env)
    if gone is None:
        return None
    if any((workdir / name).is_symlink() for name in ENV_DIRS):
        return Outcome(gone, False, error="the environment here is linked from the person's checkout, which "
                                          "does not hold it either: it is theirs to rebuild")
    steps = recipe(workdir)
    if not steps:
        return Outcome(gone, False, error="this is no Python project (no pyproject.toml, requirements.txt or setup.py)")
    shown = tuple(shlex.join(step) for step in steps)
    for step, text in zip(steps, shown, strict=True):
        try:
            proc = run(step, cwd=str(workdir), capture_output=True, text=True, timeout=SYNC_TIMEOUT_S, check=False,
                       env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return Outcome(gone, False, shown, f"`{text}` did not finish ({type(exc).__name__}: {exc})"[:ERROR_KEPT])
        if proc.returncode:
            tail = (proc.stdout + proc.stderr).strip()[-ERROR_KEPT:]
            return Outcome(gone, False, shown, f"`{text}` exited {proc.returncode}: {tail}")
    again = missing(command, workdir, env)
    if again is not None:
        return Outcome(gone, False, shown, f"`{again}` still does not resolve after {' && '.join(shown)}")
    return Outcome(gone, True, shown)
