"""The person's Claude Code plugins, read where Claude Code keeps them, never run.

A worker runs with `--strict-mcp-config`: a plugin's MCP server does not reach it by itself.
locks hands none on its own. An extension the person installed may name one (`source`: the
plugin and its server, `locks.extensions`): its newest installed version's server entry
(`<claude config>/plugins/cache/<marketplace>/<plugin>/<version>/`) is read here and handed as
that extension's capability, with the plugin's skill to read first when it names one.

What is read is the person's: their installed plugins and their settings. Never a repository,
which must not be able to add an MCP server by committing a file.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Neighbour:
    """An installed plugin's MCP server an extension names (`source`)."""

    plugin: str
    server: str
    #: The plugin's skill that teaches its tools, under `skills/`.
    skill: str = ""
    #: Arguments added to the server's own.
    extra_args: tuple[str, ...] = ()


def _neighbour(ext: Any) -> Neighbour:
    """The plugin server an extension's `source` names."""
    src = ext.source
    return Neighbour(src["plugin"], src["server"], str(src.get("skill") or ""),
                     tuple(src.get("extra_args") or ()))


def claude_dir(env: Mapping[str, str]) -> Path:
    configured = env.get("CLAUDE_CONFIG_DIR")
    return Path(configured) if configured else Path(env.get("HOME", "~")).expanduser() / ".claude"


def enabled(env: Mapping[str, str]) -> list[str]:
    """The plugins the person turned on (`enabledPlugins` in their user settings, `name@marketplace`),
    sorted; none when the file cannot be read."""
    try:
        raw = json.loads((claude_dir(env) / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    on = raw.get("enabledPlugins") if isinstance(raw, dict) else None
    return sorted(k for k, v in on.items() if v is True and isinstance(k, str)) if isinstance(on, dict) else []


def off_for_workers(env: Mapping[str, str]) -> list[str]:
    """The plugins a worker runs without (`lean_plugins`, on by default): every one the person turned on but locks.
    A worker's tools come from `--mcp-config` and its skills from its brief, so another plugin there adds
    only what its hooks inject and what it lists to the model, read on every turn of every worker."""
    from locks import config, legacy

    if not config.enabled("lean_plugins", env):
        return []
    ours = (legacy.NEW, legacy.OLD)  # legacy-name: an install from before the rename is locks itself
    return [p for p in enabled(env) if p.split("@", 1)[0] not in ours]


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)[:3]) or (0,)


#: `/plugin` clones a marketplace under one of these names before it moves it in
#: place; one it never finished is a whole repository's files, no marketplace.
UNFINISHED = re.compile(r"^temp_")


def versions(env: Mapping[str, str], plugin: str = "*") -> list[Path]:
    """Every installed version folder (`plugins/cache/<marketplace>/<plugin>/<version>`)
    of a plugin, or of all of them, newest first. A file at any of those levels, and
    a half-done clone `/plugin` left in the cache, is no plugin."""
    found = []
    for path in claude_dir(env).glob(f"plugins/cache/*/{plugin}/*"):
        with contextlib.suppress(OSError):
            if (path.is_dir() and path.parent.is_dir() and path.parent.parent.is_dir()
                    and not UNFINISHED.match(path.parent.parent.name)):
                found.append(path)
    return sorted(found, key=lambda p: (_version(p.name), str(p)), reverse=True)


def _servers_of(root: Path) -> dict[str, Any]:
    """A plugin's `mcpServers`: inline in its manifest, a file the manifest names,
    or its `.mcp.json`."""
    declared: Any = None
    try:
        manifest = json.loads((root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        declared = manifest.get("mcpServers") if isinstance(manifest, dict) else None
    except (OSError, ValueError):
        pass
    if isinstance(declared, dict):
        return declared
    path = (root / declared).resolve() if isinstance(declared, str) else root / ".mcp.json"
    if isinstance(declared, str) and not path.is_relative_to(root.resolve()):
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    servers = data.get("mcpServers", data) if isinstance(data, dict) else {}
    return servers if isinstance(servers, dict) else {}


def _fill(value: Any, root: Path) -> Any:
    """`${CLAUDE_PLUGIN_ROOT}` is Claude Code's to expand for a plugin; handed to a
    worker in locks' own config, it is locks'."""
    if isinstance(value, str):
        return value.replace("${CLAUDE_PLUGIN_ROOT}", str(root))
    if isinstance(value, list):
        return [_fill(v, root) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, root) for k, v in value.items()}
    return value


@dataclass(frozen=True)
class Found:
    neighbour: Neighbour
    server: Mapping[str, Any]
    #: Where it came from: `plugin <version>`.
    source: str
    #: The plugin's folder: its skill is read from there.
    root: Path

    @property
    def skill_dir(self) -> Path | None:
        if not self.neighbour.skill:
            return None
        folder = self.root / "skills" / self.neighbour.skill
        return folder if (folder / "SKILL.md").is_file() else None


def guarded(server: Mapping[str, Any], policy: str) -> dict[str, Any]:
    """The server run behind `locks.mcp_guard`, by this same Python."""
    src = str(Path(__file__).resolve().parents[1])
    env = dict(server.get("env") or {})
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return {**server, "command": sys.executable,
            "args": ["-m", "locks.mcp_guard", policy, "--", server["command"], *server.get("args", [])], "env": env}


def find(neighbour: Neighbour, env: Mapping[str, str]) -> Found | None:
    """An installed plugin's own server entry, newest version first; None when it is not installed."""
    for root in versions(env, neighbour.plugin):
        server = _servers_of(root).get(neighbour.server)
        if isinstance(server, dict) and isinstance(server.get("command"), str):
            server = _fill(server, root)
            server = {**server, "args": [*server.get("args", []), *neighbour.extra_args]}
            return Found(neighbour, server, f"plugin {root.name}", root)
    return None
