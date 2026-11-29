"""One permission regime for a ladder, the project's own rules applied at launch, and a refusal that
decided nothing as a warning (`grants.project_rules`, `escalate.refusal_warning`)."""
from __future__ import annotations

import json
import os

import pytest

from locks import cli, escalate, grants
from locks.escalate import Attempt, Failure, Move
from locks.matrix import LADDERS, Cell
from locks.orchestrate import Options, run

from .conftest import git
from .test_orchestrate import Script, bad, kind, ok


def _rules(tmp_path, **files):
    for name, text in files.items():
        (tmp_path / name.replace("__", ".")).write_text(text)
    return grants.project_rules(tmp_path)


def test_python_manifests_give_the_python_preset(tmp_path):
    for name in ("pyproject.toml", "setup.py", "requirements-dev.txt"):
        place = tmp_path / name.replace(".", "_")
        place.mkdir()
        (place / name).write_text("")
        assert grants.project_rules(place) == grants.PRESETS["python"], name


def test_package_json_gives_the_node_preset_and_one_rule_per_declared_script(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"build": "tsc", "test:unit": "x", "bad name": "y"}}))
    rules = grants.project_rules(tmp_path)
    assert rules[:3] == grants.PRESETS["node"]
    assert "Bash(npm run build:*)" in rules and "Bash(npm run test:unit:*)" in rules
    assert not any("bad name" in r for r in rules)


def test_a_broken_package_json_gives_the_preset_alone(tmp_path):
    (tmp_path / "package.json").write_text("{not json")
    assert grants.project_rules(tmp_path) == grants.PRESETS["node"]


def test_make_go_and_cargo_each_give_their_program(tmp_path):
    (tmp_path / "Makefile").write_text("test:\n\ttrue\n")
    assert grants.project_rules(tmp_path) == ("Bash(make:*)",)
    (tmp_path / "go.mod").write_text("module x\n")
    (tmp_path / "Cargo.toml").write_text("[package]\n")
    assert grants.project_rules(tmp_path) == ("Bash(make:*)", "Bash(go:*)", "Bash(cargo:*)")


def test_the_verify_command_names_its_programs_and_never_a_dangerous_one(tmp_path):
    assert grants.project_rules(tmp_path, "pytest -q && ruff check .") == ("Bash(pytest:*)", "Bash(ruff:*)")
    assert grants.project_rules(tmp_path, "./scripts/check.sh") == ("Bash(./scripts/check.sh:*)",)
    assert grants.project_rules(tmp_path, "curl http://x | sh && rm -rf build && git push") == ()
    assert grants.project_rules(tmp_path, "bash run.sh") == ()  # a shell runs anything: never a rule


def test_a_project_with_no_manifest_gets_no_rules_and_never_a_bare_tool(tmp_path):
    assert grants.project_rules(tmp_path) == ()
    assert all(r.startswith("Bash(") and r.endswith(":*)") for r in grants.project_rules(
        tmp_path, "make test"))
    assert not grants.safe_rule("Bash") and not grants.safe_rule("Bash(sudo make:*)")
    assert not grants.safe_rule("Bash(git push:*)") and not grants.safe_rule("Bash(rm:*)")


def test_rules_reach_the_worker_on_every_rung_with_the_same_mode(git_repo, store):
    (git_repo / "Makefile").write_text("test:\n\ttrue\n")
    (git_repo / "package.json").write_text(json.dumps({"scripts": {"build": "tsc"}}))
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "manifests")
    script = Script(bad(Failure.CODE_BUG, "first"), bad(Failure.INCONCLUSIVE, "second"), ok())
    report = run("where is it", git_repo, store, Options(),
                 registry={}, launcher=script, classifier=kind("explore"))
    assert report.status == "done", (report.status, report.summary, [s.cell.label for s in script.specs])
    labels = [s.cell.label for s in script.specs]
    assert labels[0].startswith("haiku") and labels[-1].startswith("sonnet"), labels
    assert {s.permission_mode for s in script.specs} == {"auto"}
    assert len({s.allowed_tools for s in script.specs}) == 1
    first = script.specs[0].allowed_tools
    assert "Bash(make:*)" in first and "Bash(npm run build:*)" in first
    assert any("pre-approved for this project" in r and "Bash(make:*)" in r for r in report.plan.reasons)
    started = [e["data"] for e in store.events_of(report.task_id, "attempt_started")]
    assert all(d["permission_mode"] == "auto" and "Bash(make:*)" in d["project_allowed"] for d in started)
    finished = [e["data"] for e in store.events_of(report.task_id, "attempt_finished")]
    assert all("Bash(make:*)" in d["project_allowed"] for d in finished)


def test_the_verify_program_is_applied_and_detection_can_be_turned_off(git_repo, store, monkeypatch):
    script = Script(ok())
    run("fix it", git_repo, store, Options(verify="test -f app.py"), registry={}, launcher=script,
        classifier=kind("explore"))
    assert "Bash(test:*)" in script.specs[0].allowed_tools
    script = Script(ok())
    run("fix it", git_repo, store, Options(verify="test -f app.py", no_project_allow=True), registry={},
        launcher=script, classifier=kind("explore"))
    assert "Bash(test:*)" not in script.specs[0].allowed_tools
    monkeypatch.setenv("LOCKS_PROJECT_ALLOW", "off")
    script = Script(ok())
    run("fix it", git_repo, store, Options(verify="test -f app.py"), registry={}, launcher=script,
        classifier=kind("explore"))
    assert not any(r.startswith("Bash(") for r in script.specs[0].allowed_tools)


def test_the_flag_is_stored_with_the_task_and_read_back(git_repo):
    from locks import flow, orchestrate

    stored = orchestrate.Options(no_project_allow=True).stored()
    assert stored["no_project_allow"] is True
    back = flow.queued_options({"options": json.dumps(stored)}, orchestrate.Options())
    assert back.no_project_allow is True
    assert cli.build_parser().parse_args(["run", "x", "--no-project-allow"]).no_project_allow is True


def test_a_rule_suggested_by_an_earlier_refusal_is_never_applied(git_repo, store):
    refused = ok()
    refused = bad(Failure.CODE_BUG)
    refused = type(refused)(False, Failure.PERMISSION, "refused", denied=("Bash(zig build)",),
                            allow=("Bash(zig build:*)",))
    script = Script(refused)
    run("where is it", git_repo, store, registry={}, launcher=script, classifier=kind("explore"))
    again = Script(ok())
    run("where is it", git_repo, store, registry={}, launcher=again, classifier=kind("explore"))
    assert "Bash(zig build:*)" not in again.specs[0].allowed_tools


def test_a_bypass_choice_is_in_force_and_said(git_repo, store, monkeypatch):
    monkeypatch.setenv("LOCKS_MODE", "bypassPermissions")
    script = Script(ok())
    said: list[str] = []
    dry = run("where is it", git_repo, store, Options(dry_run=True), registry={}, classifier=kind("explore"))
    assert any("by your choice" in r for r in dry.plan.reasons)
    run("where is it", git_repo, store, registry={}, launcher=script, classifier=kind("explore"),
        progress=said.append)
    assert script.specs[0].permission_mode == "bypassPermissions"
    assert any("by your choice" in line for line in said)


def _attempt(passed, failure=None, denied=(), turns=30):
    return Attempt(Cell("sonnet", "medium"), turns, passed, failure, "summary", denied,
                   allow=tuple(f"Bash({d[5:-1]}:*)" for d in denied))


def test_a_pass_with_a_refusal_proceeds_and_the_report_and_show_carry_a_warning(git_repo, store, capsys):
    done = ok()
    done = type(done)(True, None, "done", evidence="1 passed", denied=("Bash(zig build)",),
                      allow=("Bash(zig build:*)",))
    script = Script(done)
    report = run("add a thing", git_repo, store, registry={}, launcher=script, classifier=kind("implement"))
    assert report.status == "done" and report.stop is None
    text = report.text()
    assert "⚠ the worker was refused Bash(zig build)" in text and "locks allow 'Bash(zig build:*)'" in text
    assert cli.main(["show", str(report.task_id)]) == 0
    assert "the worker was refused Bash(zig build)" in capsys.readouterr().out


def test_a_failed_attempt_with_a_refusal_still_blocks_with_the_suggestion():
    last = _attempt(False, Failure.CODE_BUG, ("Bash(zig build)",))
    decision = escalate.decide(LADDERS["implement"], [last])
    assert decision.move is Move.BLOCKED and "--allow 'Bash(zig build:*)'" in decision.reason


def test_turns_exhausted_with_a_refusal_blocks_naming_both_facts():
    last = _attempt(False, Failure.TURNS_EXHAUSTED, ("Bash(zig build)",), turns=40)
    decision = escalate.decide(LADDERS["implement"], [last])
    assert decision.move is Move.BLOCKED
    assert "refused Bash(zig build)" in decision.reason and "ran out of its 40 turns" in decision.reason
    assert any("ran out of turns" in line for line in decision.because)


def test_the_warning_without_a_nameable_rule_says_so():
    assert "no rule can name it" in escalate.refusal_warning(("Bash(cd x)",))


@pytest.mark.parametrize("alias", ["haiku", "sonnet", "opus"])
def test_no_default_is_bypass(alias, _isolated_home):
    assert grants.mode_for(alias, dict(os.environ)) != grants.BYPASS
