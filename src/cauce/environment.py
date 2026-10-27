"""What the machine says is wrong with the environment work runs in, read, and mended where safe.

`cauce.doctor` reads the store for states cauce should never reach. This reads the host for
faults that make tasks and checks fail for reasons that are no one's code, each one seen for
real: a check that exits 127 because a worktree has no Python (#2032), tests that pass or fail
by what is on the machine's PATH, twenty old plugin installs and a `cauce` on PATH that runs
one of them, a livespec index weeks behind its repository.

A finding names what it means and the exact fix. Where the fix is safe and reversible it also
carries `apply`, which `cauce doctor --fix` runs and which says what it did; it never deletes
(an old install is moved aside, with the command that puts it back) and never touches what
the person owns (a linked or existing environment, a `cauce` they wrote). Nothing here runs
from a hook.

Standard library only.
"""
from __future__ import annotations

import ast
import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from cauce import link, plugins, pyenv
from cauce.doctor import BROKEN, SUSPECT, WINDOW_DAYS, Finding, _options, _ts
from cauce.store import Store, home

#: Where an old install is moved to by `--fix`, under the cauce home: a folder per run.
PRUNED = "pruned-installs"
#: How many tests a finding names; the rest are said by count.
TESTS_SHOWN = 8
_INSTALL = re.compile(r"/plugins/cache/[^/]+/cauce/([^/]+)/")


def check(store: Store, *, repo_dir: Path | None = None, repo_key: str | None = None,
          env: Mapping[str, str] | None = None, days: int = WINDOW_DAYS, now: datetime | None = None,
          probe_tests: bool = False, run=subprocess.run) -> list[Finding]:
    """Every environment finding: broken first. `repo_dir` is the checkout whose tests and
    livespec index are read (None: those two are skipped). `probe_tests` runs its suite to name
    the tests that depend on the machine's PATH (minutes)."""
    env = os.environ if env is None else env
    now = now or datetime.now(UTC)
    depending = None
    extra: list[Finding] = []
    if probe_tests and repo_dir is not None:
        depending = probe_host_tests(repo_dir, env, run=run)
        if depending is None:
            extra.append(Finding("tests-probe-failed", SUSPECT,
                                 f"the suite of {repo_dir} could not be run to look for tests that depend on the "
                                 "machine (no pytest for its Python, a collection error, or a timeout)",
                                 f"run `{repo_dir / '.venv' / 'bin' / 'python'} -m pytest` there and read why"))
    found = [*verify_cannot_resolve(store, env=env, repo_key=repo_key, days=days, now=now),
             *old_cauce_on_path(env), *old_installs(env, now=now), *stale_livespec_index(repo_dir, env),
             *tests_depend_on_host_path(repo_dir, env, depending=depending if probe_tests else None), *extra]
    return sorted(found, key=lambda f: (f.severity != BROKEN, f.rule, f.task_id or 0))


# --- a check whose interpreter does not resolve --------------------------------------------


def verify_cannot_resolve(store: Store, *, env: Mapping[str, str], repo_key: str | None, days: int,
                          now: datetime) -> Iterable[Finding]:
    """A recent task's `--verify` that names a Python program no `.venv/bin` and no PATH holds
    in the task's directory. Its worktree gets what the checkout has, so the check exits 127 and
    the task is blocked as `environment` (the runner now makes the environment itself before
    the check, `pyenv.ensure`; this is the checkout that lacks it)."""
    seen: set[tuple[str, str]] = set()
    for task in store.list_tasks(repo=repo_key, limit=500):
        verify, cwd = _options(task).get("verify"), task.get("cwd")
        at = _ts(task.get("updated_at"))
        if not (isinstance(verify, str) and cwd) or (days and at is not None and (now - at).days > days):
            continue
        key = (str(cwd), verify)
        directory = Path(str(cwd))
        if key in seen or not directory.is_dir():
            continue
        seen.add(key)
        gone = pyenv.missing(verify, directory, env)
        if gone is None:
            continue
        steps = pyenv.recipe(directory)
        fix = (f"cd {shlex.quote(str(directory))} && " + " && ".join(shlex.join(s) for s in steps)
               if steps else "make a Python environment there: this is no Python project cauce can build one for")
        yield Finding("verify-cannot-resolve-interpreter", BROKEN,
                      f"`{verify}` names `{gone}`, which resolves neither in {directory}/.venv/bin nor on the PATH: "
                      "a task's worktree has the same, and its check exits 127 (blocked as environment)", fix,
                      task["id"], task["repo"],
                      apply=(lambda v=verify, d=directory: _made(pyenv.ensure(v, d, env))) if steps else None)


def _made(outcome: pyenv.Outcome | None) -> str:
    return "it already resolves: nothing to make" if outcome is None else outcome.text()


# --- the plugin cache and the cauce on PATH --------------------------------------------------


def _own_install() -> Path | None:
    """The cache folder this code runs from, when it runs from one."""
    here = str(Path(__file__).resolve())
    found = re.match(r"(.*/plugins/cache/[^/]+/cauce/[^/]+)/", here)
    return Path(found.group(1)) if found else None


def _in_use(env: Mapping[str, str]) -> set[Path]:
    """Install folders Claude Code names as installed (`installed_plugins.json`, any scope)
    and the one running now: moving them would break a project's hooks."""
    keep: set[Path] = set()
    with contextlib.suppress(OSError, ValueError, AttributeError):
        registry = json.loads((plugins.claude_dir(env) / "plugins" / "installed_plugins.json").read_text())
        for entries in registry.get("plugins", {}).values():
            keep.update(Path(e["installPath"]).resolve() for e in entries if isinstance(e, dict)
                        and isinstance(e.get("installPath"), str) and "/cauce/" in e["installPath"])
    if (own := _own_install()) is not None:
        keep.add(own.resolve())
    return keep


def old_installs(env: Mapping[str, str], *, now: datetime) -> Iterable[Finding]:
    """Older cauce versions left in the plugin cache: after a compaction a hook can run from one,
    with that version's code. `--fix` moves them aside; the newest and any a project's install
    still names stay."""
    folders = [(link.parse_version(p.name), p) for p in plugins.versions(env, "cauce")]
    folders = [(v, p) for v, p in folders if v]
    if len(folders) < 2:
        return
    newest = max(v for v, _ in folders)
    keep = _in_use(env)
    old = sorted((v, p) for v, p in folders if v < newest and p.resolve() not in keep)
    if not old:
        return
    names = ", ".join(p.name for _, p in old)
    aside = home() / "work" / PRUNED / now.strftime("%Y%m%dT%H%M%S")
    yield Finding("old-cauce-installs", SUSPECT,
                  f"{len(old)} older cauce install(s) remain in Claude Code's plugin cache beside "
                  f"{'.'.join(map(str, newest))} ({names}): after a compaction a hook can run from one of them",
                  f"move them aside: `cauce doctor --fix` (into {aside}, each with the `mv` that puts it back)",
                  apply=lambda: _move_aside([p for _, p in old], aside))


def _move_aside(folders: list[Path], aside: Path) -> str:
    aside.mkdir(parents=True, exist_ok=True)
    back = []
    for folder in folders:
        shutil.move(str(folder), str(aside / folder.name))
        back.append(f"mv {shlex.quote(str(aside / folder.name))} {shlex.quote(str(folder))}")
    return (f"moved {len(folders)} older cauce install(s) to {aside} (nothing deleted); to put one back: "
            + "; ".join(back[:3]) + (f"; … and {len(back) - 3} more" if len(back) > 3 else ""))


def old_cauce_on_path(env: Mapping[str, str]) -> Iterable[Finding]:
    """The `cauce` a shell finds first is a versioned folder older than the newest install: it
    breaks at the next prune and runs old code now. `cauce link` writes a shim that finds the
    newest each time (`--fix` writes it where none is)."""
    found = shutil.which("cauce", path=env.get("PATH"))
    installs = link.installed(env)
    if not found or not installs:
        return
    mine = _INSTALL.search(str(Path(found).resolve())) or _INSTALL.search(found)
    running = link.parse_version(mine.group(1)) if mine else None
    newest, launcher = installs[-1]
    if running is None or running >= newest:
        return
    where = Path(found).parent
    target = link.default_dir(env) / "cauce"
    ours = target.is_file() and not target.is_symlink() and link.MARKER in target.read_text(errors="replace")
    shown = ".".join(map(str, running))
    what = (f"`cauce` on the PATH resolves to {found}, version {shown}, and {'.'.join(map(str, newest))} is "
            "installed: hooks and commands that start from it run old code")
    if ours:
        yield Finding("cauce-on-path-is-old", BROKEN, what,
                      f"the shim {target} already runs the newest; put {target.parent} before {where} in PATH "
                      "(a session keeps the PATH it started with: open a new one)")
    elif target.exists() or target.is_symlink():
        yield Finding("cauce-on-path-is-old", BROKEN, what,
                      f"{target} is not a `cauce link` shim: remove it yourself, then run `cauce link`")
    else:
        yield Finding("cauce-on-path-is-old", BROKEN, what,
                      f"`cauce link` (writes {target}; `cauce link --remove` takes it away), then put "
                      f"{target.parent} before {where} in PATH",
                      apply=lambda: _link_shim(target.parent, launcher, where, env))


def _link_shim(target_dir: Path, launcher: Path, old_dir: Path, env: Mapping[str, str]) -> str:
    target = link.write(target_dir, launcher)
    entries = [str(Path(p).expanduser()) for p in env.get("PATH", "").split(os.pathsep) if p]
    ahead = str(target_dir) in entries and entries.index(str(target_dir)) < entries.index(str(old_dir))
    tail = ("new shells run it first" if ahead else
            f"put {target_dir} before {old_dir} in PATH for it to win; a running session keeps its PATH")
    return f"wrote {target}, which runs the newest cauce installed (`cauce link --remove` undoes it); {tail}"


# --- the livespec index ----------------------------------------------------------------------


def stale_livespec_index(repo_dir: Path | None, env: Mapping[str, str]) -> Iterable[Finding]:
    """An index that exists and is older than the repository's last commit: the code map a task
    is briefed with describes code that has moved. Building one is livespec's own CLI, derived
    data, safe to repeat, so `--fix` refreshes it."""
    from cauce.adapters import default_adapters

    if repo_dir is None:
        return
    for adapter in default_adapters(env):
        if not getattr(adapter, "indexes", True):
            continue
        status = adapter.inspect(repo_dir)
        if status.present and status.stale:
            yield Finding("livespec-index-stale", SUSPECT,
                          f"{status.line()}: older than the last commit of {repo_dir}, so a task's code map "
                          "describes code that has moved",
                          f"`cauce doctor --fix --repo {shlex.quote(str(repo_dir))}` runs {adapter.name}'s own index "
                          "(minutes, no tokens)",
                          apply=lambda a=adapter: a.refresh(repo_dir))


# --- tests that read the machine -------------------------------------------------------------

#: The fixture a suite uses to stop the machine's programs reaching its tests.
HIDE_HINT = ("an autouse fixture in tests/conftest.py that makes `shutil.which` not find {programs} (monkeypatch "
             "it, or PATH), then run the suite with and without them on the PATH")
#: How long the probe lets the suite run, and a reduced re-run of its failures.
PROBE_TIMEOUT_S = 3600
_FAILED = re.compile(r"^FAILED (\S+?)(?: - .*)?$", re.MULTILINE)


def _on_host(env: Mapping[str, str]) -> list[str]:
    """The programs cauce looks for on the PATH that this machine has."""
    return sorted({n.on_path[0] for n in plugins.KNOWN if n.on_path
                   and shutil.which(n.on_path[0], path=env.get("PATH"))})


def _hides_path(conftest: Path) -> bool:
    """Whether a conftest has an autouse fixture that touches `which` or `PATH`."""
    try:
        tree = ast.parse(conftest.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and "autouse" in ast.dump(ast.Module(node.decorator_list, [])):
            body = ast.dump(node)
            if "'PATH'" in body or "which" in body:
                return True
    return False


def _probes_path(src: Path) -> bool:
    for path in src.rglob("*.py"):
        with contextlib.suppress(OSError, ValueError):
            if "which(" in path.read_text(encoding="utf-8"):
                return True
    return False


def tests_depend_on_host_path(repo_dir: Path | None, env: Mapping[str, str], *,
                              depending: list[str] | None = None) -> Iterable[Finding]:
    """A program cauce probes for is on this machine's PATH and the suite does nothing to hide
    it: its tests pass on a machine without it and can fail here (three did, with `rastro`
    installed). Without a probe that is all it can say, at the level of the suite; `depending`
    (`probe_host_tests`) names the tests that fail with it and pass without. Editing the
    tests is a person's, so no correction is carried."""
    present = _on_host(env)
    if repo_dir is None or not present or not (repo_dir / "tests").is_dir() or not (repo_dir / "src").is_dir():
        return
    programs = ", ".join(present)
    hide = HIDE_HINT.format(programs=programs)
    if depending:
        yield Finding("tests-depend-on-host-path", SUSPECT,
                      f"{len(depending)} test(s) fail with {programs} on this machine's PATH and pass without it: "
                      + ", ".join(depending), f"add {hide}")
    elif depending is None and _probes_path(repo_dir / "src") and not _hides_path(repo_dir / "tests" / "conftest.py"):
        yield Finding("tests-depend-on-host-path", SUSPECT,
                      f"{programs} is on this machine's PATH, the code looks for it, and tests/conftest.py has no "
                      "autouse fixture hiding it: tests whose outcome depends on it fail here and pass elsewhere",
                      f"`cauce doctor --probe-tests` names them (it runs the suite); the fix is {hide}")


def _path_without(env: Mapping[str, str], programs: list[str], scratch: Path) -> str:
    """The PATH with the folders that hold `programs` replaced by a folder of links to everything
    else they hold: a program is hidden, the rest of the machine stays."""
    kept, links = [], scratch / "bin"
    links.mkdir(exist_ok=True)
    for entry in (env.get("PATH") or "").split(os.pathsep):
        folder = Path(entry)
        if not entry or not any((folder / name).exists() for name in programs):
            kept.append(entry)
            continue
        for other in folder.iterdir():
            if other.name not in programs and not (links / other.name).exists():
                with contextlib.suppress(OSError):
                    (links / other.name).symlink_to(other)
    return os.pathsep.join([*kept, str(links)])


def probe_host_tests(repo_dir: Path, env: Mapping[str, str], *, run=subprocess.run) -> list[str] | None:
    """The tests that fail on this machine and pass with the programs cauce probes for hidden
    from the PATH: the suite runs once as it is, and only its failures run again without them.
    None when the suite could not be run (no pytest for the repository's Python, a timeout)."""
    present = _on_host(env)
    python = repo_dir / ".venv" / "bin" / "python"
    argv = [str(python) if python.exists() else sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rf"]
    if not present:
        return []
    try:
        first = run(argv, cwd=str(repo_dir), env=dict(env), capture_output=True, text=True, timeout=PROBE_TIMEOUT_S,
                    check=False)
        failed = _FAILED.findall(first.stdout)
        if not failed:
            return [] if first.returncode == 0 else None
        with tempfile.TemporaryDirectory(prefix="cauce-doctor-") as scratch:
            hidden = {**env, "PATH": _path_without(env, present, Path(scratch))}
            second = run([*argv, *failed], cwd=str(repo_dir), env=hidden, capture_output=True, text=True,
                         timeout=PROBE_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return sorted(set(failed) - set(_FAILED.findall(second.stdout)))
