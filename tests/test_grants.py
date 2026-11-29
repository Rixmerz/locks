from __future__ import annotations

import os

import pytest

from locks import grants


def test_every_model_of_every_ladder_runs_in_the_same_mode(_isolated_home):
    from locks import matrix

    env = dict(os.environ)
    aliases = {cell.model for ladder in matrix.LADDERS.values() for cell in ladder}
    assert {"haiku", "sonnet", "opus"} <= aliases
    assert {grants.mode_for(alias, env) for alias in aliases} == {"auto"}
    for kind, ladder in matrix.LADDERS.items():
        assert len({grants.mode_for(cell.model, env) for cell in ladder}) == 1, kind
    assert grants.announce("auto") == "" and "bypassPermissions" not in grants.DEFAULT_MODES.values()


def test_an_explicit_choice_overrides_the_mode_and_is_announced(_isolated_home):
    env = dict(os.environ)
    assert grants.mode_for("haiku", {**env, "LOCKS_MODE": "bypassPermissions"}) == "bypassPermissions"
    assert "by your choice" in grants.announce("bypassPermissions")
    grants.set_mode("default", "bypassPermissions", env)
    assert {grants.mode_for(a, env) for a in ("haiku", "sonnet", "opus")} == {"bypassPermissions"}
    grants.set_mode("default", None, env)


def test_workers_run_in_auto_mode_and_a_setting_changes_it(_isolated_home):
    env = dict(os.environ)
    assert grants.mode_for("sonnet", env) == "auto" and grants.mode_for("opus", env) == "auto"
    grants.set_mode("haiku", "acceptEdits", env)
    grants.set_mode("default", "dontAsk", env)
    assert grants.mode_for("haiku", env) == "acceptEdits" and grants.mode_for("opus", env) == "dontAsk"
    assert grants.mode_for("opus", {**env, "LOCKS_MODE_OPUS": "auto"}) == "auto"
    assert grants.mode_for("opus", {**env, "LOCKS_MODE": "bypassPermissions"}) == "bypassPermissions"
    assert grants.mode_for("opus", {**env, "LOCKS_MODE": "plan"}) == "dontAsk"  # never a mode that waits
    grants.set_mode("haiku", None, env)
    grants.set_mode("default", None, env)
    assert grants.mode_for("haiku", env) == "auto" and grants.mode_for("opus", env) == "auto"
    with pytest.raises(ValueError, match="unknown mode"):
        grants.set_mode("opus", "plan", env)


def test_rules_are_kept_per_repository_in_the_person_s_home(_isolated_home):
    env = dict(os.environ)
    assert grants.granted("github.com/o/r", env) == () and grants.granted(None, env) == ()
    rules = grants.expand(["Bash(make:*)", " "], ["node"])
    assert rules == ("Bash(npm:*)", "Bash(npx:*)", "Bash(node:*)", "Bash(make:*)")
    assert grants.grant("github.com/o/r", rules, env) == rules
    assert grants.grant("github.com/o/r", ["Bash(make:*)"], env) == rules  # no duplicates
    assert grants.granted("github.com/o/other", env) == ()
    assert grants.revoke("github.com/o/r", ["Bash(make:*)"], env) == rules[:3]
    assert grants.revoke("github.com/o/r", [], env) == ()
    assert "grants" in (_isolated_home / "config.json").read_text()
    with pytest.raises(ValueError, match="unknown preset"):
        grants.expand([], ["everything"])
