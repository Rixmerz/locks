"""The `--allow` rules that would let a refused tool call through.

A refusal is recorded as the call itself: `Bash(cd app; tg -n "x|y" src; npx tsc
--noEmit 2>&1 | tail -15)`. Allowing that string allows that exact string, and
cut short for a report it allows nothing. What a person grants is a rule per
program, so each refusal is turned into those:

- a shell command is split into the commands it chains (`;`, `&&`, `||`, `|`),
  each becoming a prefix rule for its program, with the subcommand where the
  program is a runner (`Bash(npm run build:*)`, `Bash(npx tsc:*)`,
  `Bash(git status:*)`). Claude Code checks every part of a chain, so every
  part needs its rule. `bash -c '…'` is read for the script inside it;
- an absolute file path is written `//path`: a single leading slash is read as
  relative to the settings file, and the rule would match nothing;
- a URL becomes its domain.

Commands that change nothing a rule guards (`cd`, `echo`, `true`) are left out.
These are suggestions printed for a person to pass; nothing here grants them.
"""
from __future__ import annotations

import re
import shlex
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlparse

FILE_TOOLS = frozenset({"Read", "Write", "Edit", "MultiEdit", "NotebookEdit"})
#: Tools whose rule takes a pattern: the tool's bare name allows all of it (every command, every file,
#: every host), so it is never a suggestion. A tool with no pattern of its own (`Glob`, an MCP tool) is
#: named by its name alone.
PATTERNED = frozenset({"Bash", "WebFetch", *FILE_TOOLS})
_SEPARATORS = frozenset({";", "&&", "||", "|", "&", "\n"})
_HARMLESS = frozenset({"cd", "echo", "true", "false", "exit", "set", ":", "printf"})
#: Programs whose next word is what a rule should name: `npm run build`, not `npm`.
_RUNNERS = {"npm": 2, "pnpm": 2, "yarn": 2, "bun": 2, "npx": 1, "git": 1, "cargo": 1, "go": 1, "uv": 1,
            "source": 1, ".": 1, "docker": 1, "kubectl": 1, "make": 1, "poetry": 1, "pip": 1}
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_RULE = re.compile(r"^(?P<tool>[A-Za-z_][\w-]*)\((?P<target>.*)\)$", re.DOTALL)


def rules(tool_name: str, tool_input: dict[str, Any] | None) -> list[str]:
    """The rules for one refused call, as its tool and input arrived. A call no rule can name (a
    shell line of built-ins only, a file tool with no path) gives none: never the bare tool, which
    allows every call of it."""
    given = tool_input if isinstance(tool_input, dict) else {}
    if tool_name == "Bash" and given.get("command"):
        return [f"Bash({prefix}:*)" for prefix in commands(str(given["command"]))]
    if tool_name in FILE_TOOLS and (given.get("file_path") or given.get("notebook_path")):
        path = str(given.get("file_path") or given.get("notebook_path"))
        return [f"{tool_name}(/{path})" if path.startswith("/") and not path.startswith("//") else
                f"{tool_name}({path})"]
    if tool_name == "WebFetch" and given.get("url"):
        host = urlparse(str(given["url"])).hostname
        return [f"WebFetch(domain:{host})"] if host else []
    return [] if tool_name in PATTERNED else [tool_name]


def from_refusals(refused: Iterable[str]) -> tuple[str, ...]:
    """Rules read back from refusals already written as `Tool(target)`, for a
    task recorded before the rules were. A target cut at its end keeps every
    command before the cut, and the cut one too when its program was whole."""
    out: list[str] = []
    for text in refused:
        found = _RULE.match(text.strip())
        if found is None:
            if text.strip() not in PATTERNED:  # a bare `Bash` recorded once: it allows every command
                out.append(text.strip())
            continue
        tool, target = found["tool"], found["target"]
        if tool == "Bash" and target.endswith("..."):
            segments = _segments(target.removesuffix("..."))
            prefixes = [p for seg in segments[:-1] for p in _prefix(seg)]
            last = segments[-1] if segments else []
            whole = _prefix(last)
            # The prefix is whole only when words follow it: then the cut fell in its arguments.
            if whole and len(last) > len(whole[0].split()):
                prefixes += whole
            out += [f"Bash({prefix}:*)" for prefix in prefixes]
            continue
        key = {"Bash": "command", "WebFetch": "url"}.get(tool, "file_path")
        out += rules(tool, {key: target})
    return tuple(dict.fromkeys(r for r in out if r))


def commands(command: str) -> list[str]:
    """The program prefix of every command a shell line chains, harmless ones aside."""
    return list(dict.fromkeys(p for segment in _segments(command) for p in _prefix(segment)))


def _segments(command: str) -> list[list[str]]:
    """The words of each command a shell line chains. A line cut inside a quote
    is read with the quote closed: the commands before the cut still count."""
    if "<<" in command:
        command = command.split("\n", 1)[0]  # a heredoc's body is data, not commands
    tokens = None
    for closing in ("", '"', "'", "\"'", "'\""):
        try:
            lexer = shlex.shlex(command + closing, posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            tokens = list(lexer)
            break
        except ValueError:
            continue
    if tokens is None:
        tokens = command.split()
    out: list[list[str]] = []
    part: list[str] = []
    for token in [*tokens, ";"]:
        if token in _SEPARATORS:
            if part:
                out.append(part)
            part = []
        else:
            part.append(token)
    return out


def _prefix(words: list[str]) -> list[str]:
    while words and _ASSIGNMENT.match(words[0]):
        words = words[1:]
    if not words or words[0] in _HARMLESS or words[0].startswith(("(", "$", "`", "<", ">")):
        return []
    program = words[0]
    if program in ("bash", "sh", "zsh") and len(words) > 2 and words[1] == "-c":
        return commands(words[2])
    if program in ("python", "python3") and len(words) > 2 and words[1] == "-m":
        return [" ".join(words[:3])]
    following: list[str] = []
    for word in words[1:1 + _RUNNERS.get(program, 0)]:
        if word.startswith(("-", ">", "<", "2>", "\"", "'")):
            break  # an option may take a value: past it, a word is not the subcommand
        following.append(word)
    return [" ".join([program, *following])]
