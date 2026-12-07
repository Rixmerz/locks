from __future__ import annotations

from locks import config


def test_defaults_file_env_and_flag(_isolated_home):
    env = {"LOCKS_HOME": str(_isolated_home)}
    assert config.load(env)["notes"] is True
    assert config.enabled("notes", env)
    config.save({"notes": False}, env)
    assert not config.enabled("notes", env)
    assert config.enabled("notes", {**env, "LOCKS_NOTES": "on"})
    assert not config.enabled("notes", {**env, "LOCKS_NOTES": "on"}, flag=False)
    assert not config.enabled("notes", {**env, "LOCKS_NOTES": "maybe"})  # unparseable env is ignored


def test_plugin_options_reach_the_file(_isolated_home):
    env = {"LOCKS_HOME": str(_isolated_home), "CLAUDE_PLUGIN_OPTION_NOTES": "false"}
    config.sync_plugin_options(env)
    assert config.load(env)["notes"] is False
    config.sync_plugin_options({"LOCKS_HOME": str(_isolated_home), "CLAUDE_PLUGIN_OPTION_NOTES": "true"})
    assert config.load(env)["notes"] is True
    config.sync_plugin_options({"LOCKS_HOME": str(_isolated_home)})  # no option: nothing changes
    assert config.load(env)["notes"] is True


def test_a_retired_setting_an_old_file_carries_is_ignored_and_said_once(_isolated_home):
    env = {"LOCKS_HOME": str(_isolated_home)}
    _isolated_home.mkdir(parents=True, exist_ok=True)
    (_isolated_home / "config.json").write_text(
        '{"livespec": true, "livespec_wait": 120, "notes": false, "teams": {"t": ["a"]}}')
    assert "livespec" not in config.load(env)
    assert "livespec_wait" not in config.load(env)
    assert config.load(env)["notes"] is False
    assert config.load(env)["teams"] == {"t": ["a"]}
    config.save({"route": False}, env)  # a save keeps them until they are said
    assert config.retire(env) == ["livespec", "livespec_wait"]
    assert config.retire(env) == []
    assert config.load(env)["route"] is False
    assert config.load(env)["teams"] == {"t": ["a"]}


def test_a_broken_file_is_the_defaults(_isolated_home):
    _isolated_home.mkdir(parents=True, exist_ok=True)
    (_isolated_home / "config.json").write_text("[not an object")
    assert config.load({"LOCKS_HOME": str(_isolated_home)}) == config.DEFAULTS
    (_isolated_home / "config.json").write_text("[1]")
    assert config.load({"LOCKS_HOME": str(_isolated_home)}) == config.DEFAULTS
