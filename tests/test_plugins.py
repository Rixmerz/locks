"""An extension may take its server from a Claude Code plugin the person installed (`source`):
locks reads that plugin's newest version where Claude Code keeps it, and hands no plugin of its own."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from locks import capabilities as caps
from locks import cli, config, extensions, plugins
from locks.orchestrate import run
from locks.store import home

from .test_orchestrate import Script, kind, ok


def claude() -> Path:
    return Path(os.environ["CLAUDE_CONFIG_DIR"])


def install(plugin: str, version: str, *, manifest: dict | None = None, files: dict[str, object] | None = None,
            skill: str | None = None) -> Path:
    root = claude() / "plugins" / "cache" / "market" / plugin / version
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": plugin, **(manifest or {})}))
    for rel, data in (files or {}).items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(json.dumps(data) if not isinstance(data, str) else data)
    if skill:
        (root / "skills" / skill).mkdir(parents=True)
        (root / "skills" / skill / "SKILL.md").write_text("---\nname: x\n---\nmeasure\n")
    return root


# The command is an absolute path that exists wherever the suite runs: `capabilities.runnable` leaves out a
# server whose bare command is not on the PATH.
SERVER = {"mcpServers": {"acme-tool": {"command": sys.executable, "args": [
    "run", "--project", "${CLAUDE_PLUGIN_ROOT}", "acme-mcp"], "env": {}}}}
EXTENSION = {"format": 1, "name": "acme-tool", "description": "a made-up measuring tool",
             "when": {"kinds": ["ui"]},
             "tools": {"measures": True, "after_failure": ["implement", "feature"], "hint": "measure the page"},
             "source": {"plugin": "acme-tool", "server": "acme-tool", "skill": "acme-skill", "extra_args": ["--quiet"]}}


def add(extension: dict) -> None:
    folder = extensions.home_dir(home())
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{extension['name']}.json").write_text(json.dumps(extension))


def test_an_extension_s_plugin_server_is_read_newest_first_with_its_root_filled_in():
    install("acme-tool", "0.3.0", manifest={"mcpServers": "./.claude-plugin/mcp.json"},
            files={".claude-plugin/mcp.json": SERVER})
    newest = install("acme-tool", "0.4.0", manifest={"mcpServers": "./.claude-plugin/mcp.json"},
                     files={".claude-plugin/mcp.json": SERVER}, skill="acme-skill")
    add(EXTENSION)
    cap = caps.load_all(home() / "capabilities.json")["acme-tool"]
    assert cap.server["args"] == ["run", "--project", str(newest), "acme-mcp", "--quiet"]
    assert cap.when == ("ui",) and cap.after_failure == ("implement", "feature") and cap.measures
    assert f"read {newest / 'skills' / 'acme-skill' / 'SKILL.md'}" in cap.hint
    assert cap.read_dir == str(newest / "skills" / "acme-skill")


def test_a_clone_plugin_install_left_half_done_is_never_read_as_the_plugin():
    install("acme-tool", "0.3.0", files={".mcp.json": SERVER})
    clone = claude() / "plugins" / "cache" / "temp_git_1" / "acme-tool"
    (clone / "9.9.9").mkdir(parents=True)
    (clone / "9.9.9" / ".mcp.json").write_text(json.dumps(SERVER))
    (clone / "README.md").write_text("x")
    found = plugins.find(plugins.Neighbour("acme-tool", "acme-tool"), os.environ)
    assert found is not None and found.source == "plugin 0.3.0"
    assert [p.name for p in plugins.versions(os.environ)] == ["0.3.0"]


def test_a_server_entry_inline_broken_or_outside_the_plugin_is_read_or_left_out():
    root = install("acme-tool", "1.0.0", manifest={"mcpServers": SERVER["mcpServers"]})
    assert plugins.find(plugins.Neighbour("acme-tool", "acme-tool"), os.environ).root == root
    install("other", "2.0.0", manifest={"mcpServers": "../../../../escape.json"})
    install("other", "1.0.0", files={".mcp.json": "not json"})
    install("other", "0.9.0", files={".mcp.json": {"other": {"args": []}}})
    assert plugins.find(plugins.Neighbour("other", "other"), os.environ) is None
    (claude() / "plugins" / "cache" / "market" / "other" / "0.8.0").mkdir()
    assert plugins._servers_of(claude() / "plugins" / "cache" / "market" / "other" / "0.8.0") == {}
    (root / ".claude-plugin" / "plugin.json").write_text("[]")
    assert plugins._servers_of(root) == {}
    assert plugins.claude_dir({"HOME": "/h"}) == Path("/h/.claude")


def test_no_plugin_is_handed_without_an_extension_and_the_registry_wins_over_one():
    install("acme-tool", "0.4.0", files={".mcp.json": SERVER})
    path = home() / "capabilities.json"
    assert caps.load_all(path) == {}, "an installed plugin alone is never handed"
    add(EXTENSION)
    assert set(caps.load_all(path)) == {"acme-tool"}
    path.write_text(json.dumps({"acme-tool": {"server": {"command": "mine"}}}))
    assert caps.load_all(path)["acme-tool"].server == {"command": "mine"}


def test_an_extension_whose_plugin_is_not_installed_hands_nothing():
    add(EXTENSION)
    assert caps.load_all(home() / "capabilities.json") == {}


def test_an_extension_handed_on_request_names_no_kind_and_is_not_always():
    install("acme-browser", "1.0.0", files={".mcp.json": {"mcpServers": {"acme-browser": {"command": sys.executable}}}})
    add({"format": 1, "name": "acme-browser", "tools": {"on_request": True, "hint": "browse"},
         "source": {"plugin": "acme-browser", "server": "acme-browser"}})
    cap = caps.load_all(home() / "capabilities.json")["acme-browser"]
    assert cap.when == () and cap.on_request
    assert not cap.applies("implement", failed_before=False), "handed to every task though only asked for"
    assert cap.applies("implement", failed_before=False, asked=True)


@pytest.mark.parametrize("key", ["guard", "on_path", "browser", "tools"])
def test_a_source_key_locks_no_longer_reads_refuses_the_extension_with_its_name(key):
    raw = {**EXTENSION, "source": {**EXTENSION["source"], key: "x"}}
    with pytest.raises(extensions.ExtensionError, match=f"unknown keys in `source`: {key}"):
        extensions.parse(raw)


def test_guarded_runs_the_server_behind_the_guard_by_this_python():
    kept = plugins.guarded({"command": "x", "env": {"PYTHONPATH": "/mine"}}, "outbound")
    assert kept["command"] == sys.executable and kept["args"] == ["-m", "locks.mcp_guard", "outbound", "--", "x"]
    assert kept["env"]["PYTHONPATH"].startswith(str(Path(plugins.__file__).resolve().parents[1]))
    assert kept["env"]["PYTHONPATH"].endswith(os.pathsep + "/mine")


def test_a_worker_gets_the_extension_s_plugin_server_and_reads_its_skill(git_repo, store, monkeypatch):
    root = install("acme-tool", "0.4.0", manifest={"mcpServers": "./.claude-plugin/mcp.json"},
                   files={".claude-plugin/mcp.json": SERVER}, skill="acme-skill")
    add(EXTENSION)
    # The extension's own trial (with it, without it) is not this test's: it is taken.
    monkeypatch.setattr(extensions, "choose", lambda store, repo, found, seed: (list(found), {}))
    script = Script(ok())
    run("the header overlaps the menu", git_repo, store, launcher=script, classifier=kind("ui"))
    spec = script.specs[0]
    assert "acme-tool" in spec.mcp_servers and "mcp__acme-tool" in spec.allowed_tools
    skill = (root / "skills" / "acme-skill").resolve()
    assert f"Read(/{skill}/**)" in spec.allowed_tools
    assert "acme-tool: measure the page" in spec.append_system_prompt


def test_capabilities_and_neighbours_say_where_each_comes_from(capsys):
    assert cli.main(["capabilities"]) == 0
    assert "no extension of yours hands a tool" in capsys.readouterr().out
    install("acme-tool", "0.4.0", manifest={"mcpServers": "./.claude-plugin/mcp.json"},
            files={".claude-plugin/mcp.json": SERVER}, skill="acme-skill")
    add(EXTENSION)
    add({**EXTENSION, "name": "absent", "source": {"plugin": "absent", "server": "absent"}})
    (home() / "capabilities.json").write_text(json.dumps({"index": {"server": {"command": "idx"}}}))
    assert cli.main(["capabilities"]) == 0
    out = capsys.readouterr().out
    assert "acme-tool            ui; after a failed implement, feature  (your extension)" in out
    assert "index                always  (your capabilities.json)" in out
    assert cli.main(["neighbours"]) == 0
    out = capsys.readouterr().out
    assert "acme-tool: plugin 0.4.0" in out and "skill " in out
    assert "absent: plugin absent is not installed" in out


def test_an_old_config_with_the_plugins_setting_still_loads_and_retires_it():
    path = home() / config.CONFIG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"plugins": False, "verifier": False}))
    assert "plugins" not in config.load() and config.load()["verifier"] is False
    assert config.retire() == ["plugins"]
    assert json.loads(path.read_text()) == {"verifier": False}


def test_the_example_extensions_in_docs_hand_what_they_say_once_their_plugin_is_installed():
    docs = Path(__file__).resolve().parents[1] / "docs" / "extensions"
    for name in ("layout-inspector", "rastro"):
        install(name, "1.0.0", files={".mcp.json": {"mcpServers": {name: {"command": sys.executable}}}}, skill=name)
        add(json.loads((docs / f"{name}.json").read_text(encoding="utf-8")))
    every = caps.load_all(home() / "capabilities.json")
    measure, browse = every["layout-inspector"], every["rastro"]
    assert measure.when == ("ui",) and measure.measures and measure.touches == caps.UI_FILES
    assert measure.after_failure == ("implement", "feature") and not measure.on_request
    assert browse.when == () and browse.on_request and not browse.measures
    assert browse.server["args"] == ["--routines=off"]
    from locks import evidence

    owed = evidence.handed(["layout-inspector", "rastro"])
    assert [(r.capability, r.ui_only) for r in owed] == [("layout-inspector", True)]
