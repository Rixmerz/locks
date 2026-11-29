"""Writes a worker made outside its worktree: detection, never prevention.

A worktree is a place to work, not a sandbox: a worker in auto mode can write wherever its user can (a
path it names in a Write or Edit call, a command it runs in the main checkout), and nothing stopped it or
said so. This reads, after an attempt, two cheap things and says what they show:

- the main checkout, against a snapshot taken before the launch (`isolate.stand`, `isolate.moved_in_place`:
  files whose content differs, commits made on its branch);
- the paths the worker's Write / Edit / MultiEdit / NotebookEdit calls named, read from its transcript, that
  are not under its worktree.

What it cannot see: a path a shell command wrote (`echo > ../x`, `cp`, `sed -i` outside), a write in a
folder that is no checkout, and who wrote a change in the checkout (the person, or another session, may have
worked there during the attempt). It is a warning for a person to read, never a failure, and it undoes
nothing. A real sandbox is a different thing and is not here.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from locks import compact, isolate, usage

#: Paths one warning and one event name; the rest are counted.
SHOWN = 8
KEPT = 40


def stand(workspace: isolate.Workspace | None) -> dict[str, Any] | None:
    """Where the main checkout stands before an attempt launches; None with no worktree (a run in the
    checkout itself has nothing outside to compare) or when git cannot say."""
    if workspace is None:
        return None
    try:
        places = isolate.stand(workspace.repo_dir, [workspace.repo_dir])
    except (OSError, isolate.IsolationError):
        return None
    return places[0] if places else None


def _under(path: str, root: Path) -> bool:
    """Whether `path` is inside `root`, by name first (a link the worktree holds to the checkout's
    dependency folder is a path of the worktree, and written through it is the shared copy: that is
    outside, so the resolved form is read second)."""
    named = os.path.abspath(path)
    inside = Path(named).is_relative_to(os.path.abspath(root))
    if not inside:
        return False
    try:
        return Path(named).resolve().is_relative_to(root.resolve())
    except OSError:
        return True


def named_by_tools(session_id: str, since: str | None, env: Mapping[str, str] | None = None) -> list[str]:
    """The absolute paths a session's Write / Edit / MultiEdit / NotebookEdit calls named from `since`
    (an ISO time) on, in order, each once. A transcript that is not there names none."""
    path = usage.transcript_of(session_id, env) if session_id else None
    if path is None:
        return []
    found: dict[str, None] = {}
    try:
        for _, entry in usage._records(path, 0):
            if not entry or entry.get("type") != "assistant":
                continue
            if since and str(entry.get("timestamp") or "")[:19] < since[:19]:
                continue
            content = (entry.get("message") or {}).get("content")
            for block in content if isinstance(content, list) else ():
                if not (isinstance(block, dict) and block.get("type") == "tool_use"
                        and block.get("name") in compact.WRITERS):
                    continue
                args = block.get("input") if isinstance(block.get("input"), dict) else {}
                target = args.get("file_path") or args.get("notebook_path")
                if isinstance(target, str) and target:
                    found[target] = None
    except (OSError, ValueError, json.JSONDecodeError):
        return list(found)
    return list(found)


def _own(path: str, env: Mapping[str, str] | None) -> bool:
    """A file of Claude Code's own configuration folder (plans, memory): its worker's, not the project's."""
    env = dict(os.environ) if env is None else env
    root = Path(env["CLAUDE_CONFIG_DIR"]) if env.get("CLAUDE_CONFIG_DIR") else Path(
        env.get("HOME") or Path.home()).expanduser() / ".claude"
    return Path(os.path.abspath(path)).is_relative_to(os.path.abspath(root))


def find(workspace: isolate.Workspace, before: Mapping[str, Any] | None, session_id: str, since: str | None,
         env: Mapping[str, str] | None = None) -> dict[str, list[str]]:
    """What an attempt wrote outside its worktree: `checkout` (paths of the main checkout that moved
    since `before`, from the checkout's root) and `tools` (absolute paths its file-writing calls named)."""
    moved: list[str] = []
    if before is not None:
        try:
            moved = list(isolate.moved_in_place(before) or ())
        except (OSError, isolate.IsolationError):
            moved = []
    tools = [p for p in named_by_tools(session_id, since, env)
             if not _under(p, workspace.path) and not _own(p, env)]
    return {"checkout": moved, "tools": tools}


def _list(paths: Sequence[str]) -> str:
    more = len(paths) - SHOWN
    return ", ".join(paths[:SHOWN]) + (f" and {more} more" if more > 0 else "")


def warning(seq: int, found: Mapping[str, Sequence[str]], checkout: Path) -> str:
    """The line a report and `locks show` carry for what `find` returned, said plainly as detection."""
    parts = []
    if found["checkout"]:
        parts.append(f"the main checkout ({checkout}) changed during it: {_list(found['checkout'])} "
                     "(or you or another session changed it meanwhile: locks cannot tell who)")
    if found["tools"]:
        parts.append(f"its Write/Edit calls named paths outside the worktree: {_list(found['tools'])}")
    return (f"attempt {seq} wrote outside its worktree: " + "; ".join(parts)
            + ". locks detects this after the attempt; it does not prevent it (a worktree is no sandbox) and "
              "does not see a path a shell command wrote")


def data(found: Mapping[str, Sequence[str]]) -> dict[str, Any]:
    return {"checkout": list(found["checkout"])[:KEPT], "tools": list(found["tools"])[:KEPT],
            "checkout_total": len(found["checkout"]), "tools_total": len(found["tools"])}
