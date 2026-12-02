"""Habits: repeated tool sequences, mined, and turned into automation only with a person's say.

The idea is muscle-memory's; the code is locks'. Every tool call is recorded
as a **signature** — the verb and the kind of thing it acted on, `bash:pytest`,
`edit:.py` — plus a hash of its arguments. Never the arguments, the file
contents, the output or the prompt: the miner needs to know *that* the
formatter ran after a Python edit, not what was in either. A last hard filter
keeps the signature to `[a-z0-9:._-]`, so a case the scrubbing missed still
cannot carry a path or a secret.

From those records:

- **candidates** — sequences that repeat *and could run on their own*: they
  start with an edit or a write and end in a command that does something (a
  formatter, a linter, tests, a build). The model looking around — `find → ls`,
  `cat → cd` — repeats in every session and is no habit: a hook could not take
  it over or save a turn. Gates are boolean (automatable, enough occurrences,
  in enough sessions, nearly always succeeding, nothing destructive); the score
  only ranks what passed them. A large count must never buy its way past a gate.
- **recipes** — per kind of task, the sequences that came before a worker's
  pass. They go into the next worker's brief: the steps that worked here last
  time, so it does not spend turns rediscovering them.
- **automation** — a candidate becomes a `PostToolUse` hook only when a person
  runs `locks habits install` with the command to run. Nothing in locks
  installs one by itself. An installed habit that breaks three times in a row
  (its command cannot start, hangs, or runs too slow; a linter's findings are
  its job, counted as `caught`, never a break)
  turns itself off, and `locks habits uninstall` removes it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sqlite3
import subprocess
import time
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from locks import legacy
from locks import signature as sig
from locks.signature import arg_hash, signature  # noqa: F401 - re-exported for callers and tests
from locks.store import Store
from locks.text import clip

#: The steps a hook can be triggered by: an edit or a write of a file type.
_EDIT_TRIGGER = re.compile(r"^(edit|write):(.+)$")
#: Signatures a candidate may never contain: automation must not destroy.
_DESTRUCTIVE = re.compile(r"bash:(rm|git-push|git-reset|git-clean|git-checkout|docker-rm|kubectl-delete|"
                          r"terraform-apply|terraform-destroy|dd|mkfs|shutdown|reboot)")

#: Bash programs that look, move around or print: a sequence of these is the
#: model finding its way, never a step worth automating. `find → ls` repeating
#: in every session is how exploring looks, not a habit a hook could take over.
_LOOKING = frozenset({
    "ls", "find", "fd", "cat", "bat", "head", "tail", "less", "more", "cd", "pushd", "popd", "pwd", "echo",
    "printf", "grep", "rg", "ag", "egrep", "wc", "tree", "which", "type", "file", "stat", "du", "df", "sort",
    "uniq", "cut", "tr", "diff", "sed", "awk", "jq", "xargs", "sleep", "date", "env", "export", "true", "test",
    "mkdir", "touch", "cp", "mv", "ln", "chmod", "realpath", "dirname", "basename", "readlink", "unknown",
    "git", "git-status", "git-log", "git-diff", "git-show", "git-branch", "git-remote", "git-rev-parse",
    "git-ls-files", "git-blame", "git-config", "git-stash", "git-fetch", "git-add",
})

MIN_OCCURRENCES = 3
MIN_SESSIONS = 2
MIN_SUCCESS = 0.9
MAX_LENGTH = 4
MAX_FAILURES = 3

def load_events(store: Store, env: Mapping[str, str] | None = None) -> int:
    """Move new lines from the hooks' append-only logs into the database."""
    directory = sig.log_dir(dict(os.environ) if env is None else env)
    if not directory.is_dir():
        return 0
    return sum(_load_file(store, path) for path in sorted(directory.glob("*.ndjson")))


def _load_file(store: Store, path: Path) -> int:
    """One log file's new lines: the offset read, the inserts and the offset write are one write
    transaction, so a loader running at the same time finds the offset already moved and inserts
    nothing twice."""
    count = 0
    with store.immediate():
        offset = store.transcript_offset(str(path))
        with path.open("rb") as fh:
            fh.seek(offset)
            for raw in fh:
                if not raw.endswith(b"\n"):
                    break
                offset += len(raw)
                try:
                    record = json.loads(raw)
                    store.add_tool_event(**{k: record.get(k) for k in (
                        "ts", "session_id", "task_id", "attempt", "tool", "sig", "arg_hash", "ok", "ms")})
                    count += 1
                except (ValueError, TypeError, sqlite3.IntegrityError):
                    continue  # a line without what a call keeps (its time, its signature) is no call
        store.set_transcript_offset(str(path), offset)
    return count


# --- mining -----------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    steps: tuple[str, ...]
    occurrences: int
    sessions: int
    success: float
    distinct_args: int
    score: float
    #: The repositories it was seen in.
    repos: int = 1
    #: The tool file that declares it, for a habit no session has shown yet (`declared`); "" for one mined.
    declared_by: str = ""

    @property
    def id(self) -> str:
        return hashlib.sha256(" > ".join(self.steps).encode()).hexdigest()[:8]

    def line(self) -> str:
        if self.declared_by:
            return f"{self.id}  {' → '.join(self.steps)}  declared by {self.declared_by}, not seen in a session yet"
        where = f", {self.repos} repositories" if self.repos > 1 else ""
        return (f"{self.id}  {' → '.join(self.steps)}  ×{self.occurrences} in {self.sessions} sessions{where}, "
                f"{self.success:.0%} ok")

    def data(self) -> dict[str, Any]:
        return {"id": self.id, "steps": list(self.steps), "occurrences": self.occurrences,
                "sessions": self.sessions, "repos": self.repos, "success": self.success, "score": self.score,
                **({"declared_by": self.declared_by} if self.declared_by else {})}


def _runs(events: Sequence[Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
    by_run: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for e in events:
        by_run[f"{e['session_id']}:{e['task_id']}:{e['attempt']}"].append(e)
    return by_run


def _unit(e: Mapping[str, Any]) -> str:
    """What counts as one independent place a sequence was seen: a worker's task (its events
    carry the session that sent it, so every worker of one session would be one place), else
    the session."""
    return f"task:{e['task_id']}" if e.get("task_id") else str(e.get("session_id"))


def _step(call: str) -> str:
    """A write is an edit to a hook: its matcher takes `Edit|Write|MultiEdit`, so `write:.py →
    pytest` and `edit:.py → pytest` are one habit, never two offered side by side."""
    return "edit:" + call[len("write:"):] if call.startswith("write:") else call


def _project(repo: object) -> str | None:
    """The repository an event belongs to, or None when it is no project: the home directory,
    the root, a temporary directory (a benchmark's, a test's), Claude Code's or locks' own
    folders. Their sequences are kept out of every count of repositories."""
    if not isinstance(repo, str) or not repo:
        return None
    if not repo.startswith("/"):
        return repo
    import tempfile

    from locks import project

    path = Path(repo)
    temp = Path(tempfile.gettempdir()).resolve()
    if project._never(path) or path == temp or temp in path.parents or project._tools_home(path):
        return None
    return repo


def candidates(events: Sequence[Mapping[str, Any]]) -> list[Candidate]:
    """Sequences of 2–4 consecutive signatures that pass every gate, best first."""
    occurrences: dict[tuple[str, ...], list[tuple[str, bool, str, Any]]] = defaultdict(list)
    for run in _runs(events).values():
        session = _unit(run[0])
        sigs = [_step(e["sig"]) for e in run]
        for length in range(2, MAX_LENGTH + 1):
            for i in range(len(sigs) - length + 1):
                steps = tuple(sigs[i:i + length])
                if len(set(steps)) == 1:
                    continue  # the same call repeated is a loop, not a habit
                window = run[i:i + length]
                occurrences[steps].append((session, all(e["ok"] for e in window),
                                           "".join(e["arg_hash"] for e in window), _project(window[0].get("repo"))))
    found = []
    for steps, seen in occurrences.items():
        if not automatable(steps):
            continue
        n = len(seen)
        sessions = len({s for s, _, _, _ in seen})
        success = sum(ok for _, ok, _, _ in seen) / n
        gates = (n >= MIN_OCCURRENCES and sessions >= MIN_SESSIONS and success >= MIN_SUCCESS
                 and not any(_DESTRUCTIVE.match(step) for step in steps))
        if not gates:
            continue
        distinct = len({h for _, _, h, _ in seen})
        repos = len({r for _, _, _, r in seen if r}) or 1
        found.append(Candidate(steps, n, sessions, success, distinct, score=n * sessions * success, repos=repos))
    # A hook runs on the edit that starts a sequence and runs the command that ends it: what
    # came between changes nothing it does. Sequences with the same edit and the same command
    # are one habit, its shortest form; a longer one that repeats as often as its prefix is
    # the same habit, better described.
    found.sort(key=lambda c: (len(c.steps), -c.score))
    ends: dict[tuple[str, str], Candidate] = {}
    for c in found:
        ends.setdefault((c.steps[0], c.steps[-1]), c)
    found = sorted(ends.values(), key=lambda c: (-c.score, -len(c.steps)))
    kept: list[Candidate] = []
    for c in found:
        if any(_contains(k.steps, c.steps) and k.occurrences >= c.occurrences for k in kept):
            continue
        kept.append(c)
    return kept


#: An interpreter named alone ran a script or a `-c` one-off: `python -m pytest`
#: is recorded as `bash:pytest`, so a bare `bash:python3` is never a check a hook
#: could name. After a `.ts` write it was the model's own scratch work, 12 times.
_SCRIPTS = frozenset({"python", "python3", "node", "bash", "sh", "zsh", "ruby", "perl", "osascript"})

#: A habit seen in this many repositories is offered to one that has no history
#: of it yet: a team's way of working, not one checkout's.
MIN_REPOS_ELSEWHERE = 2


#: The files that say a repository has a command's tool. A habit of other repositories is
#: offered to one only when they are there: `deno test` to a Python project is noise.
TOOL_MARKERS: dict[str, tuple[str, ...]] = {
    "pytest": ("pyproject.toml", "setup.cfg", "setup.py", "pytest.ini", "tox.ini"),
    "ruff": ("pyproject.toml", "ruff.toml", ".ruff.toml"), "mypy": ("pyproject.toml", "mypy.ini", "setup.cfg"),
    "black": ("pyproject.toml",), "deno": ("deno.json", "deno.jsonc"), "cargo": ("Cargo.toml",),
    "go": ("go.mod",), "npm": ("package.json",), "pnpm": ("package.json",), "yarn": ("package.json",),
    "npx": ("package.json",), "bun": ("package.json",), "jest": ("package.json",), "vitest": ("package.json",),
    "eslint": ("package.json",), "prettier": ("package.json",), "tsc": ("package.json", "tsconfig.json"),
    "make": ("Makefile",), "gradle": ("build.gradle", "build.gradle.kts"), "mvn": ("pom.xml",),
}


def checkout_of(cwd: str | None) -> Path | None:
    """The top of the checkout a directory is in, where a tool's marker files live; None when
    it is gone (a removed worktree) or in none."""
    if not cwd:
        return None
    here = Path(cwd)
    for d in (here, *here.parents):
        if (d / ".git").exists():
            return d
    return here if here.is_dir() else None


def has_tool(repo_dir: Path | None, steps: Sequence[str]) -> bool:
    """Whether a repository has the tool a habit's command runs: its program's marker files
    (`TOOL_MARKERS`, by the program's first word, `deno-test` → `deno`). A program locks
    knows no marker for is not offered from elsewhere: there is no evidence it is here."""
    if repo_dir is None:
        return False
    program = steps[-1].removeprefix("bash:")
    markers = TOOL_MARKERS.get(program) or TOOL_MARKERS.get(program.split("-", 1)[0])
    return bool(markers) and any((repo_dir / m).is_file() for m in markers)


#: Linters, formatters and type checkers a repository declares in its own tool files, as the habit
#: a hook would make of each: the program, what in which file declares it, and the file types it
#: checks (only the ones the repository tracks are offered). A habit offered before any session
#: repeats it: the review worker still finds the command and times it, and `vet` runs it before
#: it is installed, as for one mined.
DECLARED: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("ruff", "pyproject.toml", "[tool.ruff", (".py",)),
    ("ruff", "ruff.toml", "", (".py",)),
    ("ruff", ".ruff.toml", "", (".py",)),
    ("mypy", "pyproject.toml", "[tool.mypy", (".py",)),
    ("mypy", "mypy.ini", "", (".py",)),
    ("black", "pyproject.toml", "[tool.black", (".py",)),
    ("eslint", "package.json", '"eslint"', (".ts", ".tsx", ".js", ".jsx")),
    ("prettier", "package.json", '"prettier"', (".ts", ".tsx", ".js", ".jsx", ".css", ".scss", ".md")),
    ("tsc", "package.json", '"typescript"', (".ts", ".tsx")),
    ("biome", "package.json", '"@biomejs/biome"', (".ts", ".tsx", ".js", ".jsx")),
    ("deno-lint", "deno.json", "", (".ts", ".tsx")),
    ("deno-lint", "deno.jsonc", "", (".ts", ".tsx")),
    ("cargo-clippy", "Cargo.toml", "", (".rs",)),
    ("gofmt", "go.mod", "", (".go",)),
    ("go-vet", "go.mod", "", (".go",)),
)


def _tracked_types(repo_dir: Path) -> set[str]:
    """The file types a repository tracks, from git; none when git cannot say (nothing is offered)."""
    try:
        done = subprocess.run(["git", "-C", str(repo_dir), "ls-files", "-z"], capture_output=True, text=True,
                              timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return set()
    if done.returncode != 0:
        return set()
    return {Path(name).suffix for name in done.stdout.split("\0") if name and Path(name).suffix}


def declared(repo_dir: Path | None) -> list[Candidate]:
    """The habits a repository's tool files declare (`DECLARED`): one per program and tracked file
    type, with no count, marked by the file that declares it. Read only; nothing is run."""
    if repo_dir is None:
        return []
    types = _tracked_types(repo_dir)
    if not types:
        return []
    out: dict[tuple[str, ...], Candidate] = {}
    for program, marker, says, suffixes in DECLARED:
        path = repo_dir / marker
        if not path.is_file():
            continue
        if says:
            try:
                if says not in path.read_text(encoding="utf-8", errors="replace"):
                    continue
            except OSError:
                continue
        for suffix in suffixes:
            steps = (f"edit:{suffix}", f"bash:{program}")
            if suffix in types and steps not in out:
                out[steps] = Candidate(steps, 0, 0, 1.0, 0, 0.0, declared_by=marker)
    return list(out.values())


def for_repo(events: Sequence[Mapping[str, Any]], repo: str,
             repo_dir: Path | None = None) -> tuple[list[Candidate], list[Candidate]]:
    """A repository's habits, mined from its own events and gated on them alone, then the ones
    its tool files declare that no session has shown yet (`declared`), and those other
    repositories share that it does not have yet and whose tool it has (`has_tool`). A habit is
    per project: its command is this project's tooling, and a count summed over unrelated
    projects says nothing about this one."""
    here = candidates([e for e in events if e.get("repo") == repo])
    mine = [c.steps for c in here]
    here += [c for c in declared(repo_dir) if not any(c.steps == m or same_tool(c.steps, m) for m in mine)]
    mine = [c.steps for c in here]
    elsewhere = [c for c in candidates([e for e in events if _project(e.get("repo"))])
                 if c.repos >= MIN_REPOS_ELSEWHERE and has_tool(repo_dir, c.steps)
                 and not any(c.steps == m or _contains(m, c.steps) or _contains(c.steps, m) for m in mine)]
    return here, elsewhere


def automatable(steps: Sequence[str]) -> bool:
    """Whether a hook could take a sequence over: it starts with an edit or a write
    (what a hook is triggered by) and ends in a command that does something — a
    formatter, a linter, a test run, a build. Anything else is a false positive:
    it repeats, but nothing about it can run on its own or save a turn."""
    if len(steps) < 2 or _EDIT_TRIGGER.match(steps[0]) is None:
        return False
    last = steps[-1]
    program = last.removeprefix("bash:")
    # A wrapper recorded as the program (`bash:timeout`, by a release that did not read through it)
    # names no check: what it ran was never kept.
    return (last.startswith("bash:") and program not in _LOOKING and program not in _SCRIPTS
            and program not in sig._WRAPPERS and program not in sig._TIMED_WRAPPERS and checks_its_edit(steps))


#: The file types a program checks, by its first word. A habit whose command does not check
#: the file its edit wrote (`edit:.md → ruff-check`) is the session's routine after any
#: change, not something that edit causes: a hook on it would run the linter on every note.
#: A program not listed (`make`, a project's own script) may check anything.
ECOSYSTEMS: dict[str, frozenset[str]] = {
    **dict.fromkeys(("pytest", "ruff", "mypy", "black", "isort", "flake8", "pylint", "pyright", "coverage", "tox",
                     "uv", "poetry"), frozenset({".py", ".pyi", ".toml", ".cfg", ".ini"})),
    **dict.fromkeys(("deno", "npm", "npx", "pnpm", "yarn", "bun", "jest", "vitest", "eslint", "tsc", "node"),
                    frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".json", ".jsonc", ".css",
                               ".vue", ".svelte", ".html"})),
    "prettier": frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".json", ".css", ".scss", ".html", ".md", ".yaml",
                           ".yml", ".vue", ".svelte"}),
    "cargo": frozenset({".rs", ".toml"}), "go": frozenset({".go", ".mod"}), "gofmt": frozenset({".go"}),
    "mvn": frozenset({".java", ".xml", ".kt"}), "gradle": frozenset({".java", ".kt", ".kts", ".gradle"}),
    "rubocop": frozenset({".rb"}), "rspec": frozenset({".rb"}), "bundle": frozenset({".rb", ".gemspec"}),
    "markdownlint": frozenset({".md"}), "shellcheck": frozenset({".sh", ".bash"}),
}


def checks_its_edit(steps: Sequence[str]) -> bool:
    """Whether a habit's command checks the kind of file its edit wrote (`ECOSYSTEMS`)."""
    trigger = _EDIT_TRIGGER.match(steps[0])
    program = steps[-1].removeprefix("bash:")
    types = ECOSYSTEMS.get(program) or ECOSYSTEMS.get(program.split("-", 1)[0])
    return trigger is None or types is None or trigger.group(2) in types


def _contains(longer: tuple[str, ...], shorter: tuple[str, ...]) -> bool:
    n = len(shorter)
    return len(longer) > n and any(longer[i:i + n] == shorter for i in range(len(longer) - n + 1))


# --- review, by a worker ------------------------------------------------------------

#: The environment variable a habit's command reads the edited file from.
EDITED_VAR = "LOCKS_EDITED"
#: Its old name, which habits installed before the rename still read.
OLD_EDITED_VAR = legacy.OLD_ENV + "EDITED"
#: Meta key per repository: the candidates a review was already queued for.
REVIEWED_PREFIX = "habits.reviewed:"
#: The days of events a review is mined from.
REVIEW_DAYS = 30
#: What a review's worker may take at most: the hook stops a command at 110 s.
REVIEW_SECONDS = 30


#: The files that say which tools a repository has: a habit reviewed before one of them changed may
#: have a tool it did not have then, so it is reviewed again.
TOOL_FILES = ("package.json", "pyproject.toml", "deno.json", "deno.jsonc", "Makefile", "Cargo.toml", "go.mod",
              "composer.json", "Gemfile", ".pre-commit-config.yaml")
#: Statuses of a review that answered: one that ended any other way leaves its habits unreviewed.
_ANSWERED = frozenset({"done", "queued", "running"})


def tooling(repo_dir: Path | None) -> str:
    """A fingerprint of the files that say which tools the repository has (`TOOL_FILES`)."""
    if repo_dir is None:
        return ""
    digest = hashlib.sha256()
    for name in TOOL_FILES:
        try:
            raw = (repo_dir / name).read_bytes()
        except OSError:
            continue
        # The project's own version is no tool: a release that only bumped it sent every habit of the
        # repository back to review, a worker each time, to hear the same answers.
        digest.update(name.encode() + b"\0" + b"\n".join(
            line for line in raw.splitlines() if not _OWN_VERSION.match(line)) + b"\0")
    return digest.hexdigest()[:16]


#: A manifest's line that states the project's own version (`version = "1.2.3"`, `"version": "1.2.3",`).
_OWN_VERSION = re.compile(rb"""^\s*["']?version["']?\s*[:=]\s*["'][^"']*["']\s*,?\s*$""")


def same_tool(one: Sequence[str], other: Sequence[str]) -> bool:
    """Whether two habits are one: the same trigger and the same program, a sub-command aside
    (`bash:ruff` declared by a tool file is `bash:ruff-check` once a session ran it)."""
    if not one or not other or one[0] != other[0]:
        return False
    a, b = one[-1], other[-1]
    return a == b or a.startswith(b + "-") or b.startswith(a + "-")


def installed_in(store: Store, repo_dir: Path | None) -> list[dict[str, Any]]:
    """The habits installed in a checkout (None: in every one), each with its steps read back, where
    it is, and what it did: its runs, the ones whose check found something, and whether it turned
    itself off."""
    out = []
    for h in store.habits():
        where = Path(h["settings_path"]).parent.parent
        if repo_dir is not None and where != repo_dir:
            continue
        steps = json.loads(h["steps"]) if isinstance(h["steps"], str) else list(h["steps"])
        out.append({"id": h["id"], "candidate": h["candidate"], "steps": steps, "command": h["command"],
                    "runs": h["runs"], "caught": h.get("caught") or 0, "failures": h["failures"],
                    "disabled_at": h["disabled_at"], "repo": str(where)})
    return out


def record_line(habit: Mapping[str, Any]) -> str:
    """What an installed habit did, in words: a check that never found anything in many runs is said so,
    since every edit pays for it; said, never removed."""
    runs, caught = int(habit["runs"] or 0), int(habit["caught"] or 0)
    said = f"{runs} runs, {caught} found something"
    if habit.get("disabled_at"):
        return f"{said}; off since {habit['disabled_at']} after {habit['failures']} breaks"
    if runs >= QUIET_RUNS and not caught:
        return f"{said}: it has caught nothing yet (`locks habits uninstall {habit['id']}` removes it)"
    return said


#: Runs after which an installed habit that never found anything is said so.
QUIET_RUNS = 50


def _marks(store: Store, repo: str) -> dict[str, dict[str, Any]]:
    """The habits a review was queued for here, each with its review task and the tooling then.
    The list an older locks kept is read as marks with neither."""
    raw = json.loads(store.meta(REVIEWED_PREFIX + repo) or "[]")
    return {str(i): {} for i in raw} if isinstance(raw, list) else dict(raw)


def reviewed(store: Store, repo: str, repo_dir: Path | None) -> set[str]:
    """The habits whose review still stands: queued, running or answered, on the tooling the
    repository has now. A review that died, was cancelled or failed answered nothing, and one made
    before the repository's tool files changed answered for tools it may not have had."""
    now = tooling(repo_dir)
    out = set()
    for cid, mark in _marks(store, repo).items():
        task = store.get_task(int(mark["task"])) if mark.get("task") else None
        if mark.get("task") and (task is None or task["status"] not in _ANSWERED):
            continue
        if mark.get("tooling") and now and mark["tooling"] != now:
            continue
        out.add(cid)
    return out


def unreviewed(store: Store, repo: str, repo_dir: Path | None, *, days: int = REVIEW_DAYS) -> list[Candidate]:
    """The habits found in a repository that no standing review covers (`reviewed`) and none installed:
    its own, and those of other repositories whose tool it has."""
    load_events(store)
    here, elsewhere = for_repo(store.tool_events(days=days), repo, repo_dir)
    done = reviewed(store, repo, repo_dir)
    mine = [h for h in store.habits() if not h["removed"]
            and repo_dir is not None and Path(h["settings_path"]).parent.parent == repo_dir]
    installed = {h["candidate"] for h in mine}
    hooked = [json.loads(h["steps"]) if isinstance(h["steps"], str) else list(h["steps"]) for h in mine]
    # A habit whose tool a hook here already runs is no new habit, whatever id its steps hash to.
    return [c for c in [*here, *elsewhere] if c.id not in done and c.id not in installed
            and not any(same_tool(c.steps, steps) for steps in hooked)]


def review_brief(found: Sequence[Candidate]) -> str:
    """A read-only worker's request: one criterion per habit, each answered with whether it is
    worth a hook here and, if so, the exact command, run and timed."""
    from locks.launch import REPORT_FENCE

    lines = "\n".join(
        f"- {c.id}: after {c.steps[0]}, this repository declares {c.steps[-1].removeprefix('bash:')} in "
        f"{c.declared_by} (no session ran it after an edit yet)" if c.declared_by else
        f"- {c.id}: after {c.steps[0]}, the session ran {' → '.join(c.steps[1:])} "
        f"({c.occurrences} times in {c.sessions} sessions)" for c in found)
    return (
        "Review these habits locks found in this repository's tool calls (each an edit followed by the same "
        "command) or in its tool files (a linter, formatter or type checker it declares), as candidates for a "
        "hook that runs a command after every such edit. Change no file. "
        "Answer each one below as its own criterion:\n"
        f"{lines}\n\n"
        "For each, find whether this repository has the tool and how it is run here (its scripts in "
        "deno.json, package.json, pyproject.toml or a Makefile), and pick one command for the hook: scoped to "
        f"the edited file through \"${EDITED_VAR}\" (its path) when the tool takes a file (a linter, a "
        "formatter's check, the tests next to it), else the narrowest check. Run it once on a real file of "
        f"that type and time it: over {REVIEW_SECONDS} seconds is too slow for a hook. Skip one too slow, one "
        "that checks far more than the edit, or one the session ran out of routine rather than because of "
        f"that edit. The command is one line under {REVIEW_COMMAND_CHARS} characters, one simple command "
        "with no `;`, `&&`, pipe, redirection or `$(…)`: a hook that needs a script is a skip. locks runs it "
        "again itself before it installs it. Each criterion's evidence starts with its verdict, exactly "
        f"`install <id>: `<command>`` (the command in backticks, as you ran it) or `skip <id>: <why>`, then "
        "its wall time and what you found. Write the same verdict lines, one per habit, at the top of your "
        f"`{REPORT_FENCE}` block and in `evidence`: locks reads the verdicts from there too.")


#: A habits review's verdict at the start of a criterion's evidence (`review_brief`): a command
#: whose closing backtick is missing was cut where the evidence was kept.
VERDICT = re.compile(r"\b(install|skip) ([0-9a-f]{8}):\s*(?:`([^`]+)`|(`?[^\n]+))")
#: The longest command a review may propose: a hook's one line, read whole from a verdict.
REVIEW_COMMAND_CHARS = 160
#: How much of a skip's reason an ending carries.
SKIP_CHARS = 140


def review_verdicts(texts: Sequence[str], reviewed: Sequence[str]) -> tuple[dict[str, str], dict[str, str]]:
    """The commands to install and the reasons to skip a review gave, by habit id: only the ids
    it was asked about, the first verdict for each."""
    installs: dict[str, str] = {}
    skips: dict[str, str] = {}
    unread: set[str] = set()
    for text in texts:
        for verb, cid, command, why in VERDICT.findall(text or ""):
            if cid not in reviewed or cid in installs or cid in skips:
                continue
            if verb == "install" and command.strip():
                installs[cid] = command.strip()
            elif verb == "install":
                # An install whose command one text gives without backticks decides nothing yet: the
                # same verdict may be whole in another (the evidence had it bare, the report quoted).
                unread.add(cid)
            else:
                skips[cid] = clip((command or why).strip(), SKIP_CHARS)
    for cid in sorted(unread - installs.keys() - skips.keys()):
        skips[cid] = "its command was cut or not given in backticks (`locks show` has the worker's words)"
    return installs, skips


def queue_review(store: Store, *, repo: str, cwd: str, session_id: str | None,
                 kick: Any = None) -> dict | None:
    """Queue one read-only worker that reviews a repository's new habits, once per habit. Its
    ending reaches the session with the install lines; installing stays the person's."""
    top = checkout_of(cwd)
    found = unreviewed(store, repo, top)
    if not found or top is None:
        return None
    with store.immediate():
        done = reviewed(store, repo, top)
        found = [c for c in found if c.id not in done]
        if not found:
            return None
        task = store.create_task(review_brief(found), status="queued", source="queue", author="habits",
                                 repo=repo, cwd=str(top), session_id=session_id,
                                 title=f"[habits review] {len(found)} habit(s): "
                                       + ", ".join(c.id for c in found)[:150],
                                 options=json.dumps({"kind": "explore", "keep_learned": False,
                                                     "habit_review": [c.id for c in found]}))
        marks, at = _marks(store, repo), tooling(top)
        marks.update({c.id: {"task": int(task["id"]), "tooling": at} for c in found})
        store.set_meta(REVIEWED_PREFIX + repo, json.dumps(marks))
    if kick is not None:
        kick(str(top), repo)
    return task


#: What a reviewed command may never hold: a second command, a pipe, a redirection, a command
#: substitution, or a variable other than the edited file. A hook locks installs on its own
#: runs exactly the habit's program on that file, nothing else.
_SHELL = re.compile(rf"[;&|<>`\n\\]|\$\(|\$(?!\{{?(?:LOCKS|{legacy.OLD_ENV[:-1]})_EDITED\}}?)")
#: Runners a habit's program may be started through (`uv run pytest`, `npx eslint`).
_RUNNERS = frozenset({"uv", "npx", "pnpm", "yarn", "bunx", "poetry", "python", "python3", "-m", "run", "exec",
                      "dlx"})
#: The only variables a reviewed command may set before its program: they change how a tool prints,
#: never what it loads or finds (`LD_PRELOAD`, `PATH` and the like run what the person did not read).
ENV_ALLOWED = frozenset({"NO_COLOR", "CI", "FORCE_COLOR", "TERM"})
_ENV_WORD = re.compile(r"([A-Z_][A-Z0-9_]*)=\S*")
#: A run of an installed habit over this many seconds counts toward turning it off.
SLOW_SECONDS = 2 * REVIEW_SECONDS
#: The setting that has locks install a review's vetted habits itself.
AUTO = "habit_auto"


def shaped(command: str, candidate: Candidate) -> str | None:
    """Why a review's command cannot be installed without a person, or None: it must be one
    simple command (`_SHELL`) that runs the habit's own program (`deno-fmt` → `deno fmt`),
    after any `VAR=value` of `ENV_ALLOWED` and a runner."""
    if len(command) > REVIEW_COMMAND_CHARS:
        return f"it is over {REVIEW_COMMAND_CHARS} characters"
    if _SHELL.search(command):
        return "it is more than one simple command (a pipe, a redirection, a substitution or another variable)"
    try:
        words = shlex.split(command)
    except ValueError:
        return "it does not parse as a command"
    while words and (assignment := _ENV_WORD.fullmatch(words[0])):
        if assignment.group(1) not in ENV_ALLOWED:
            return f"it sets the environment variable {assignment.group(1)}, which only a person may add"
        words = words[1:]
    program = candidate.steps[-1].removeprefix("bash:").split("-")
    # A runner by its name wherever it is (`.venv/bin/python -m ruff`, as a project's own docs run it).
    while words and Path(words[0]).name in _RUNNERS and Path(words[0]).name != program[0]:
        words = words[1:]
    if not words or Path(words[0]).name != program[0] or (len(program) > 1 and program[1] not in words[1:3]):
        return f"it does not run the habit's program ({' '.join(program)})"
    return None


def vet(command: str, candidate: Candidate, repo_dir: Path, root: Path) -> tuple[str | None, float | None]:
    """locks' own check of a review's command before it installs it, never the worker's word:
    its shape (`shaped`), then a run in a temporary worktree at HEAD on a tracked file of the
    habit's type, which must pass, finish in `REVIEW_SECONDS` and write nothing. Why it cannot
    be installed (None when it can), and the seconds the run took."""
    if (why := shaped(command, candidate)) is not None:
        return why, None
    from locks import isolate

    suffix = candidate.steps[0].split(":", 1)[1]
    try:
        with isolate.at_base(repo_dir, "HEAD", root) as tree:
            files = subprocess.run(["git", "ls-files", "-z", f"*{suffix}"], cwd=tree, capture_output=True,
                                   text=True, check=False).stdout.split("\0")
            target = next((f for f in files if f and not Path(f).name.startswith(".")), None)
            if target is None:
                return f"no tracked {suffix} file to try it on", None
            before = isolate.fingerprint(tree)
            started = time.monotonic()
            try:
                proc = subprocess.run(command, shell=True, cwd=tree, capture_output=True, text=True,  # noqa: S602
                                      timeout=REVIEW_SECONDS, check=False,
                                      env={**os.environ, EDITED_VAR: str(tree / target)})
            except subprocess.TimeoutExpired:
                return f"it ran past {REVIEW_SECONDS} s on {target}", float(REVIEW_SECONDS)
            seconds = round(time.monotonic() - started, 2)
            if proc.returncode != 0:
                return (f"it failed on {target} at HEAD (exit {proc.returncode}): a hook must pass on clean code",
                        seconds)
            if before is None or isolate.fingerprint(tree) != before:
                return "it wrote files: a hook checks, it never changes the work", seconds
            return None, seconds
    except (isolate.IsolationError, OSError) as exc:
        return f"it could not be tried: {exc}", None


def review_texts(store: Store, task: Mapping[str, Any], finished: Mapping[str, Any] | None = None) -> list[str]:
    """Where a review's verdicts are read from: each criterion's evidence on its ending, its summary,
    the report block it kept (`report` event) and each attempt's evidence. A review of one habit has
    no criteria (a list is two items or more), so its verdict lives in the report or the evidence."""
    if finished is None:
        finished = next((e["data"] for e in reversed(store.events(task_id=int(task["id"]), limit=500))
                         if e["kind"] == "finished"), {})
    texts = [str(c.get("evidence") or "") for c in (finished.get("verdict") or {}).get("criteria") or ()]
    texts.append(str(task.get("result") or ""))
    for e in store.events_of(int(task["id"]), "report"):
        report = e["data"].get("report")
        texts.append(str(report.get("unparsed")) if isinstance(report, dict) and "unparsed" in report
                     else json.dumps(report, ensure_ascii=False))
    texts += [str(a.get("evidence") or "") for a in store.attempts(int(task["id"]))]
    return texts


def apply_reviews(store: Store, root: Path, *, env: Mapping[str, str] | None = None,
                  task_ids: Sequence[int] | None = None) -> list[dict[str, Any]]:
    """Install what passing habits reviews proposed and locks' own check (`vet`) passed, once
    per review, as the evolution settles: from `evolution.settle`, never a GET. Every install
    and every refusal is an event on the review (`habit_installed`, `habit_refused`), and its
    ending says each with the line that removes it. Nothing with `habit_auto` off."""
    from locks import config

    if not config.enabled(AUTO, dict(os.environ) if env is None else env):
        return []
    done: list[dict[str, Any]] = []
    # A review is queued as `queue` and runs as `locks` (`orchestrate` sets a started task's source):
    # it is found by its options, never by its source.
    tasks = ([t for t in (store.get_task(i) for i in task_ids) if t and t["status"] == "done"]
             if task_ids is not None else store.list_tasks(status=("done",), limit=200))
    for task in tasks:
        options = json.loads(task.get("options") or "{}")
        reviewed = options.get("habit_review")
        if not reviewed or store.meta(f"habits.applied:{task['id']}"):
            continue
        with store.immediate():
            if store.meta(f"habits.applied:{task['id']}"):
                continue
            store.set_meta(f"habits.applied:{task['id']}", "1")
        top = checkout_of(task.get("cwd"))
        installs, skips = review_verdicts(review_texts(store, task), reviewed)
        known = {c.id: c for c in current(store, task.get("repo"), top)}
        for cid in reviewed:
            if cid not in installs and cid not in skips:
                # Said, never silent: a verdict locks could not read installs nothing and is an event.
                store.add_event(task["id"], "habit_refused", candidate=cid, command=None, seconds=None,
                                why="the review gave no verdict locks could read (`install <id>: `<command>`` "
                                    "or `skip <id>: <why>`; `locks show` has its words)")
                done.append({"task": task["id"], "candidate": cid, "refused": "no verdict"})
        for cid, why in skips.items():
            # The review's own call: nothing to install and nothing refused, said all the same.
            store.add_event(task["id"], "habit_skipped", candidate=cid, why=str(why or "")[:300])
            done.append({"task": task["id"], "candidate": cid, "skipped": why})
        for cid, command in installs.items():
            candidate = known.get(cid)
            why, seconds = (("it no longer passes the gates", None) if candidate is None else
                            ("its checkout is gone", None) if top is None else vet(command, candidate, top, root))
            if why is None and candidate is not None and top is not None:
                habit_id, _ = install(store, candidate, command=command, repo_dir=top)
                store.add_event(task["id"], "habit_installed", habit=habit_id, candidate=cid, command=command,
                                seconds=seconds)
                done.append({"task": task["id"], "candidate": cid, "habit": habit_id})
            else:
                store.add_event(task["id"], "habit_refused", candidate=cid, command=command, why=why,
                                seconds=seconds)
                done.append({"task": task["id"], "candidate": cid, "refused": why})
    return done


def current(store: Store, repo: str | None, repo_dir: Path | None) -> list[Candidate]:
    """Every habit a repository has now, its own and offered: what a review's ids are read against."""
    if not repo:
        return []
    load_events(store)
    here, elsewhere = for_repo(store.tool_events(days=REVIEW_DAYS), repo, repo_dir)
    return [*here, *elsewhere]


def recipes(store: Store, kind: str, *, repo: str | None, limit: int = 2) -> list[str]:
    """The sequences that came before passing worker attempts of this kind, most
    common first, with nothing destructive in them."""
    passed = store.passed_attempt_events(kind, repo=repo)
    runs = _runs(passed)
    if len(runs) < MIN_OCCURRENCES:
        return []
    counts: Counter[tuple[str, ...]] = Counter()
    for run in runs.values():
        sigs = [e["sig"] for e in run if not e["sig"].startswith("read:")]
        # In the order found, longest first: a set's order changes with each process's string hashing,
        # and the recipes of tied sequences (and which one hides inside another) changed with it.
        seen: dict[tuple[str, ...], None] = {}
        for length in (3, 2):
            for i in range(len(sigs) - length + 1):
                steps = tuple(sigs[i:i + length])
                if len(set(steps)) > 1 and steps not in seen and not any(_DESTRUCTIVE.match(s) for s in steps):
                    seen[steps] = None
        counts.update(list(seen))
    common = [steps for steps, n in counts.most_common() if n >= MIN_OCCURRENCES]
    out: list[str] = []
    for steps in common:
        if any(" → ".join(steps) in r for r in out):
            continue
        out.append(" → ".join(steps))
        if len(out) >= limit:
            break
    return out


# --- automation, only with a person ---------------------------------------------------




class HabitError(ValueError):
    pass


def launcher() -> Path:
    """The absolute path of `bin/locks`: a hook in settings cannot rely on PATH."""
    return Path(__file__).resolve().parents[2] / "bin" / "locks"


def install(store: Store, candidate: Candidate, *, command: str, repo_dir: Path) -> tuple[int, bool]:
    """Write the habit as a PostToolUse hook in the repository's local settings.
    Returns its id and whether it is new: the same command on the same file type
    in the same settings is the habit already there, never a second hook.

    Only a habit that starts with an edit can be a hook: the trigger is an edit
    of that file type, and the command is what the person says to run after it.
    """
    match = _EDIT_TRIGGER.match(candidate.steps[0])
    if match is None:
        raise HabitError("only a habit that starts with an edit or a write can run as a hook")
    settings = repo_dir / ".claude" / "settings.local.json"
    for habit in store.habits():
        if (habit["settings_path"] == str(settings) and habit["command"] == command
                and habit["trigger_suffix"] == match.group(2)):
            return int(habit["id"]), False
    data = _read_settings(settings)
    habit_id = store.add_habit(steps=list(candidate.steps), command=command, trigger_suffix=match.group(2),
                               settings_path=str(settings), candidate=candidate.id)
    entry = {"matcher": "Edit|Write|MultiEdit",
             "hooks": [{"type": "command", "command": f'"{launcher()}" habit-run {habit_id}', "timeout": 120}]}
    # A hook of the same id left by another locks (an older plugin, another machine's checkout)
    # is this one now: kept, the edit would run two hooks, one of them a path that may not exist.
    marker = f"habit-run {habit_id}"
    hooks = [h for h in data.setdefault("hooks", {}).get("PostToolUse", [])
             if not any(str(x.get("command", "")).endswith(marker) for x in h.get("hooks", []))]
    data["hooks"]["PostToolUse"] = [*hooks, entry]
    _write_settings(settings, data)
    return habit_id, True


#: A habit's hook command, as `install` writes it: the launcher's path, quoted, then the habit.
_HABIT_HOOK = re.compile(r'^"(?P<launcher>[^"]+)" habit-run (?P<id>\d+)$')


def repoint(settings: Path, to: Path) -> bool:
    """Point the habit hooks of one settings file at `to`, the locks now running.

    `install` writes the launcher's absolute path, which names the plugin's version folder: after
    an update, and once old versions are removed, every habit hook ran a locks that is gone (exit
    127 on each edit). Two hooks of one habit become one. True when the file changed."""
    try:
        data = _read_settings(settings)
    except HabitError:
        return False
    hooks = data.get("hooks", {}).get("PostToolUse") if isinstance(data.get("hooks"), dict) else None
    if not isinstance(hooks, list):
        return False
    seen: set[str] = set()
    kept: list[Any] = []
    changed = False
    for group in hooks:
        inner = group.get("hooks") if isinstance(group, dict) else None
        found = [m for x in inner if isinstance(x, dict)
                 and (m := _HABIT_HOOK.match(str(x.get("command", ""))))] if isinstance(inner, list) else []
        if len(found) != 1 or len(inner) != 1:
            kept.append(group)
            continue
        habit_id = found[0]["id"]
        if habit_id in seen:
            changed = True
            continue
        seen.add(habit_id)
        if found[0]["launcher"] != str(to):
            inner[0]["command"] = f'"{to}" habit-run {habit_id}'
            changed = True
        kept.append(group)
    if changed:
        data["hooks"]["PostToolUse"] = kept
        _write_settings(settings, data)
    return changed


def uninstall(store: Store, habit_id: int) -> bool:
    habit = store.habit(habit_id)
    if habit is None:
        return False
    settings = Path(habit["settings_path"])
    data = _read_settings(settings)
    marker = f"habit-run {habit_id}"
    hooks = data.get("hooks", {}).get("PostToolUse", [])
    data.setdefault("hooks", {})["PostToolUse"] = [
        h for h in hooks if not any(marker in str(x.get("command", "")) for x in h.get("hooks", []))]
    _write_settings(settings, data)
    store.update_habit(habit_id, removed=1)
    return True


#: How much of a failed habit's output the session is shown.
OUTPUT_CHARS = 2000
#: Exit codes that say the command itself could not run (the shell's: not executable, not found):
#: a break of the hook, never a finding of the check.
_CANNOT_RUN = frozenset({126, 127})


def run_habit(store: Store, habit_id: int, event: Mapping[str, Any]) -> str | None:
    """The hook body. Runs the person's command after a matching edit. A command that exits
    non-zero with something to say found something (`caught`): that is the check doing its job,
    and the session hears the end of its output, so the check saves the model a turn instead of
    being run again by hand. A command that cannot start (exit `_CANNOT_RUN`), hangs, or runs
    past `SLOW_SECONDS` broke: three breaks in a row and the habit turns itself off. None when
    it passed or did not apply."""
    habit = store.habit(habit_id)
    if habit is None or habit["disabled_at"] or habit["removed"]:
        return None
    path = str((event.get("tool_input") or {}).get("file_path") or "")
    if not path.endswith(habit["trigger_suffix"]):
        return None
    try:
        started = time.monotonic()
        # The file the edit wrote, for a command scoped to it (`ruff check "$LOCKS_EDITED"`).
        proc = subprocess.run(habit["command"], shell=True, cwd=event.get("cwd") or None,  # noqa: S602
                              capture_output=True, text=True, timeout=110, check=False,
                              env={**os.environ, EDITED_VAR: path, OLD_EDITED_VAR: path})
        ok, output = proc.returncode == 0, (proc.stdout + proc.stderr).strip()
        found = not ok and proc.returncode not in _CANNOT_RUN
        if time.monotonic() - started > SLOW_SECONDS:
            ok, found = False, False
            output = (f"it took over {SLOW_SECONDS} s: too slow to run after every edit"
                      + (f"\n{output}" if output else ""))
    except subprocess.TimeoutExpired:
        ok, found, output = False, False, "it ran past 110 seconds and was stopped"
    except OSError as exc:
        ok, found, output = False, False, str(exc)
    store.habit_ran(habit_id, ok=ok, max_failures=MAX_FAILURES, found=found)
    if ok:
        return None
    tail = output[-OUTPUT_CHARS:]
    if found:
        return f"locks habit #{habit_id} ran `{habit['command']}` after this edit, and it found:\n{tail}"
    now = store.habit(habit_id)
    off = (" It broke three times in a row and is off now (`locks habits status` lists it)."
           if now and now["disabled_at"] else "")
    return f"locks habit #{habit_id} ran `{habit['command']}` after this edit, and it broke:{off}\n{tail}"


def _read_settings(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise HabitError(f"{path} is not valid JSON; fix it before installing a habit") from exc
    return data if isinstance(data, dict) else {}


def _write_settings(path: Path, data: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
