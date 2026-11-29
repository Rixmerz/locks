"""What workers may do: the permission mode they run in, and the rules a person
grants the workers of one repository, once.

**Modes.** A one-shot worker has nobody to approve a command, so under
`acceptEdits` every command its settings do not name is refused, and a
worker that reaches for `node` by another path meets a new refusal each
time. Workers run in Claude Code's `auto` mode instead, where a classifier
lets through what is safe and refuses what is not, with no rule per command.

**One regime for the whole ladder.** Every model runs in the same mode, so a
failure after a climb is the model's, never a change of permissions. Until
1.0.1 Haiku ran in `bypassPermissions` on the belief that auto mode does not
serve it; a probe with a tool call (Claude Code 2.1.332, `--model haiku
--permission-mode auto`) shows it does: the session starts in auto and its
Bash call runs. `bypassPermissions` is never a default: it stays a choice
the person makes (`locks config mode`, `LOCKS_MODE`), and a run says so when
it is in force (`announce`).
A run reads its mode once, from the model it starts on (`orchestrate.run`), and
every rung it climbs to uses that one; a per-model setting is where a run starts.

`--allow` grants a rule to one run, and a resume keeps it. A new task in the
same repository started with none of them, so every task met the same
refusals again and a person passed the same rules again. `locks allow` keeps
rules per repository, and every run and resume there gets them.

They live in the person's own locks home (`config.json`), keyed by the
repository, never in the repository: a repository must not be able to grant
its own workers anything by committing a file. A person grants them by
running `locks allow`. What a refusal would have needed is only suggested
(see `locks.allow`), never applied; the rules `project_rules` reads from the
project's own manifests are applied before launch, on every rung, and listed.

Presets name the usual sets so nobody types ten rules:

- `read`: commands that only read, for audits and reviews;
- `node`, `python`: a project's own tooling, run by name.
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

from locks import config

#: The mode a worker runs in, per model alias, and for every other model.
DEFAULT_MODES = {"default": "auto"}
#: Never a default for any model; only a person's explicit choice.
BYPASS = "bypassPermissions"
#: What a worker may be set to. `plan` is left out: it stops to wait for a person.
MODES = ("auto", "acceptEdits", "bypassPermissions", "dontAsk", "manual")
#: What a worker falls back to when the CLI does not take its mode.
FALLBACK_MODE = "acceptEdits"


def mode_for(alias: str, env: Mapping[str, str] | None = None) -> str:
    """The permission mode a worker of this model runs in."""
    env = os.environ if env is None else env
    chosen = dict(DEFAULT_MODES)
    chosen.update({k: v for k, v in (config.load(env).get("modes") or {}).items() if v in MODES})
    for key in (f"LOCKS_MODE_{alias.upper()}", "LOCKS_MODE"):
        if env.get(key) in MODES:
            return env[key]
    return chosen.get(alias) or chosen["default"]


def announce(mode: str) -> str:
    """The line a run says when a mode that checks nothing is in force; "" for any other."""
    if mode != BYPASS:
        return ""
    return (f"workers run in {BYPASS} mode, by your choice (`locks config mode` or LOCKS_MODE): "
            "Bash is unchecked on every rung; deny rules still hold")


def set_mode(alias: str, mode: str | None, env: Mapping[str, str] | None = None) -> None:
    """Set a model's mode (`default` for every other model); None puts back locks' own."""
    if mode is not None and mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; known: {', '.join(MODES)}")
    current = dict(config.load(env).get("modes") or {})
    if mode is None:
        current.pop(alias, None)
    else:
        current[alias] = mode
    config.save({"modes": current}, env)


PRESETS: dict[str, tuple[str, ...]] = {
    "read": ("Bash(ls:*)", "Bash(cat:*)", "Bash(head:*)", "Bash(tail:*)", "Bash(wc:*)", "Bash(grep:*)",
             "Bash(rg:*)", "Bash(tree:*)", "Bash(pwd)", "Bash(git status:*)", "Bash(git log:*)",
             "Bash(git diff:*)", "Bash(git show:*)", "Bash(git branch:*)"),
    "node": ("Bash(npm:*)", "Bash(npx:*)", "Bash(node:*)"),
    "python": ("Bash(python:*)", "Bash(python3:*)", "Bash(pytest:*)", "Bash(uv:*)", "Bash(pip:*)"),
}


def granted(repo: str | None, env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """The rules a person granted every worker in `repo`."""
    if not repo:
        return ()
    stored = (config.load(env).get("grants") or {}).get(repo) or []
    return tuple(str(rule) for rule in stored if isinstance(rule, str) and rule.strip())


def expand(rules: Iterable[str], presets: Iterable[str] = ()) -> tuple[str, ...]:
    out: list[str] = []
    for name in presets:
        if name not in PRESETS:
            raise ValueError(f"unknown preset {name!r}; known: {', '.join(PRESETS)}")
        out += PRESETS[name]
    out += [r.strip() for r in rules if r.strip()]
    return tuple(dict.fromkeys(out))


def grant(repo: str, rules: Iterable[str], env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Add rules for a repository; returns every rule it now has."""
    return _save(repo, (*granted(repo, env), *rules), env)


def revoke(repo: str, rules: Iterable[str], env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Take rules back; with none named, take back all of them."""
    gone = set(rules)
    return _save(repo, [r for r in granted(repo, env) if gone and r not in gone], env)


def _save(repo: str, rules: Iterable[str], env: Mapping[str, str] | None) -> tuple[str, ...]:
    kept = tuple(dict.fromkeys(rules))
    every = dict(config.load(env).get("grants") or {})
    if kept:
        every[repo] = list(kept)
    else:
        every.pop(repo, None)
    config.save({"grants": every}, env)
    return kept


#: Programs a project rule is never written for: they reach the network, delete, or run any script.
#: A person grants these by name; detection never does.
_NEVER_PROGRAMS = frozenset({"rm", "sudo", "su", "curl", "wget", "ssh", "scp", "rsync", "nc", "ncat", "dd",
                             "chmod", "chown", "eval", "exec", "kill", "pkill", "mkfs", "bash", "sh", "zsh"})
_SCRIPT_NAME = re.compile(r"^[A-Za-z0-9][\w:.-]*$")
_PYTHON_MANIFESTS = ("pyproject.toml", "setup.py", "setup.cfg")
_TOOL_MANIFESTS = (("Makefile", "Bash(make:*)"), ("makefile", "Bash(make:*)"), ("GNUmakefile", "Bash(make:*)"),
                   ("go.mod", "Bash(go:*)"), ("Cargo.toml", "Bash(cargo:*)"))


def safe_rule(rule: str) -> bool:
    """Whether detection may apply `rule`: a `Bash(program ...:*)` whose program is not on the
    never list and which names no push; never a bare tool."""
    found = re.fullmatch(r"Bash\((?P<body>[^()]+?)(?::\*)?\)", rule)
    if found is None:
        return False
    words = found["body"].split()
    return bool(words) and words[0] not in _NEVER_PROGRAMS and "push" not in words


def project_rules(where: Path, verify: str | None = None) -> tuple[str, ...]:
    """The rules a project's own manifests ask of its workers, computed before launch: the python
    preset for `pyproject.toml` / `requirements*.txt` / `setup.py`, the node preset and one
    `npm run <script>` per script `package.json` declares, `make`, `go`, `cargo`, and the program
    the `--verify` command runs. Only ever `Bash(<program>:*)`, never network, `rm`, `sudo`, `curl`
    or `git push`. `where` is the worker's own directory (and its checkout's top, for a monorepo)."""
    from locks import allow, repo

    top = repo.toplevel(where)
    out: list[str] = []
    for place in dict.fromkeys([where, *([top] if top else [])]):
        if any((place / name).is_file() for name in _PYTHON_MANIFESTS) or any(place.glob("requirements*.txt")):
            out += PRESETS["python"]
        out += [rule for name, rule in _TOOL_MANIFESTS if (place / name).is_file()]
        package = place / "package.json"
        if package.is_file():
            out += PRESETS["node"]
            try:
                scripts = json.loads(package.read_text(encoding="utf-8")).get("scripts")
            except (OSError, ValueError, AttributeError):
                scripts = None
            if isinstance(scripts, dict):
                out += [f"Bash(npm run {name}:*)" for name in scripts
                        if isinstance(name, str) and _SCRIPT_NAME.match(name)]
    if verify and verify.strip():
        out += [f"Bash({prefix}:*)" for prefix in allow.commands(verify)]
    return tuple(dict.fromkeys(r for r in out if safe_rule(r)))
