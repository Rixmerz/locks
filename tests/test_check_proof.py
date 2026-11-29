"""What locks' check proved (`fixed`, `green`, `failing_at_base`), when it stands in for the independent check,
and the check locks finds when none is given."""
from __future__ import annotations

import json
import subprocess

import pytest

from locks import analysis, ci, cli, hooks, orchestrate
from locks.orchestrate import Options, run

from .test_checking import BUG, check, kind, late, passing, verifier_on  # noqa: F401  (fixtures)
from .test_orchestrate import Script, ok


@pytest.fixture
def proof(monkeypatch):
    monkeypatch.setenv("LOCKS_CHECK_PROOF", "on")


def _commit(repo, files):
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "more"], cwd=repo, check=True)


# --- task 6: what the verdict says the check proved ---------------------------------------------------


def test_a_check_verdict_says_it_fixed_what_failed_before(git_repo, store, proof):
    # app.py says nothing of "attempt" at the base; the work writes it.
    report = run("fix the greeting", git_repo, store, Options(verify="grep -q attempt app.py"), registry={},
                 launcher=Script(ok(), write="app.py"), classifier=kind("implement"))
    assert report.status == "done" and report.proof == orchestrate.PROOF_FIXED
    card = store.final_event(report.task_id)["data"]["verdict"]["check"]
    assert card["passed"] and card["proof"] == "fixed"
    line = "\n".join(hooks.verdict_lines(store.final_event(report.task_id)["data"]["verdict"]))
    assert "failed at the base and passes now (the change fixed it)" in line
    assert "failed at the base and passes now" in report.text()
    assert "which failed at the base and passes now" in report.checked_text()
    assert "verdict: " in _show(store, report.task_id) and "the change fixed it" in _show(store, report.task_id)


def test_a_check_verdict_says_green_before_and_after_proves_no_regression_only(git_repo, store, proof):
    report = run("fix the greeting", git_repo, store, Options(verify="test -f app.py"), registry={},
                 launcher=Script(ok(), write="app.py"), classifier=kind("implement"))
    assert report.status == "done" and report.proof == orchestrate.PROOF_GREEN
    card = store.final_event(report.task_id)["data"]["verdict"]
    assert card["check"]["proof"] == "green"
    said = "\n".join(hooks.verdict_lines(card))
    assert "passed before and after (no regression, no proof the change works)" in said
    assert "no regression, no proof the change works" in report.text()


def test_a_check_that_still_fails_as_at_the_base_is_never_worded_as_a_pass(git_repo, store, proof):
    command = "echo 'FAIL legacy/old.test.js'; exit 1"
    report = run("add the export button", git_repo, store, Options(verify=command), registry={},
                 launcher=Script(ok(), write="f.py"), classifier=kind("implement"))
    assert report.status == "done" and report.proof == orchestrate.PROOF_STILL
    card = store.final_event(report.task_id)["data"]["verdict"]
    assert card["check"]["proof"] == "failing_at_base" and card["check"]["passed"] is False
    assert card["check"]["stood"] is True and card["check"]["failures"] == 1
    said = "\n".join(hooks.verdict_lines(card))
    assert f"locks' check `{command}` FAILS as it did at the base (1 failure(s) predate the work)" in said
    assert "NOT a passing check" in said
    assert " passed" not in said.splitlines()[0].split("independent")[0]
    text = report.text()
    assert "the check still FAILS, so it is not a pass of the check" in text
    assert "checked by locks' own run of its check" not in text and "still FAILS, as it did at the base" in text
    assert "FAILS as it did at the base" in _show(store, report.task_id)


def test_a_base_that_cannot_tell_claims_no_proof(git_repo, store, tmp_path):
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=git_repo, capture_output=True, text=True).stdout.strip()
    baseline = orchestrate.Baseline(store, 1, git_repo, base, tmp_path / "home")
    assert orchestrate._prove(baseline, "true")["state"] == "green"
    assert orchestrate._prove(baseline, "exit 3")["state"] == "fixed"
    unsure = orchestrate._prove(baseline, "no-such-tool-anywhere")
    assert unsure["state"] == "" and "exit 127" in unsure["why"]
    gone = orchestrate.Baseline(store, 1, git_repo, "e" * 40, tmp_path / "home")
    assert orchestrate._prove(gone, "true")["state"] == ""
    assert orchestrate.proof_state(gone, None, True, "true") == ""


def _show(store, task_id):
    import contextlib
    import io

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert cli.main(["show", str(task_id)]) == 0
    return out.getvalue()


# --- task 5: the heuristic alone no longer pays for an independent check ------------------------------


HIGH_BY_WORDS = "fix the login token refresh"


def test_a_proven_fix_the_heuristic_alone_called_high_is_not_checked_again(git_repo, store, late, proof):  # noqa: F811
    _commit(git_repo, {"tests/test_app.py": "import app\n"})
    script = Script(passing(), write="app.py")
    report = run(HIGH_BY_WORDS, git_repo, store, Options(verify="grep -q attempt app.py"), registry={},
                 launcher=script, classifier=kind("implement"))
    assert report.status == "done" and report.proof == "fixed" and report.proven
    assert len(script.specs) == 1 and not store.events_of(report.task_id, "verifier_deferred")
    assert not store.events_of(report.task_id, "verified")
    independent = store.final_event(report.task_id)["data"]["verdict"]["independent"]
    assert independent["ran"] is False and independent["proven"] and "proof stands in for it" in independent["why"]


def test_no_check_command_still_gets_the_independent_check(git_repo, store, verifier_on, monkeypatch):  # noqa: F811
    monkeypatch.setenv("LOCKS_DETECT_CHECK", "off")
    _commit(git_repo, {"tests/test_app.py": "import app\n"})
    script = Script(passing(), check("pass"), write="app.py")
    report = run(HIGH_BY_WORDS, git_repo, store, registry={}, launcher=script, classifier=kind("implement"))
    assert report.status == "done" and len(script.specs) == 2 and not report.proven
    assert store.last_event(report.task_id, "verified")["data"]["passed"]


def test_changed_code_no_test_covers_still_gets_the_late_check_whatever_the_proof(git_repo, store, late, proof):  # noqa: F811
    script = Script(passing(), check("fail", [BUG]), write="app.py")
    report = run(HIGH_BY_WORDS, git_repo, store, Options(verify="grep -q attempt app.py"), registry={},
                 launcher=script, classifier=kind("implement"))
    assert report.proof == "fixed" and not report.proven and report.late_check
    assert len(script.specs) == 2 and store.last_event(report.task_id, "verified")["data"]["late"]
    assert "no test in the repository references" in " ".join(report.plan.risk.reasons)


def test_a_check_green_before_and_after_leaves_the_independent_check_to_the_risk(git_repo, store, late, proof):  # noqa: F811
    _commit(git_repo, {"tests/test_app.py": "import app\n"})
    script = Script(passing(), check("pass"), write="app.py")
    report = run(HIGH_BY_WORDS, git_repo, store, Options(verify="test -f app.py"), registry={},
                 launcher=script, classifier=kind("implement"))
    assert report.proof == "green" and not report.proven and report.late_check and len(script.specs) == 2


def test_needs_verifier_answers_only_the_heuristic_tiers_with_a_proof():
    from locks import risk

    words = risk.of_request(HIGH_BY_WORDS, "implement")
    assert risk.needs_verifier(words, cheap=False) and not risk.needs_verifier(words, cheap=False, proven=True)
    firm = risk.of_change(risk.of_request(HIGH_BY_WORDS, "implement"), ["a.py"])  # no root: no test among them
    assert firm.firm and risk.needs_verifier(firm, cheap=False, proven=True)
    assert risk.needs_verifier(risk.of_request("audit it", "review-critical"), cheap=False, proven=True)
    assert risk.needs_verifier(risk.of_change(risk.Risk("medium"), None), cheap=False, proven=True)
    # a cheap cell's medium change is read when it is code, unless the check proved the fix
    assert risk.needs_verifier(risk.Risk("medium", code=True), cheap=True)
    assert not risk.needs_verifier(risk.Risk("medium", code=True), cheap=True, proven=True)


# --- task 7: the check locks finds -------------------------------------------------------------------


def test_the_project_s_own_test_command_is_read_from_its_manifests(tmp_path):
    def where(name, files):
        d = tmp_path / name
        d.mkdir()
        for f, text in files.items():
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_text(text)
        return d

    npm = where("npm", {"package.json": json.dumps({"scripts": {"test": "jest"}})})
    assert ci.detect(npm) == ("npm test", "package.json's test script")
    assert ci.detect(where("pnpm", {"package.json": json.dumps({"scripts": {"test": "vitest"}}),
                                    "pnpm-lock.yaml": ""}))[0] == "pnpm test"
    placeholder = where("init", {"package.json": json.dumps(
        {"scripts": {"test": "echo \"Error: no test specified\" && exit 1"}})})
    assert ci.detect(placeholder) is None
    assert ci.detect(where("deno", {"deno.json": json.dumps({"tasks": {"test": "deno test"}})}))[0] == \
        "deno task test"
    assert ci.detect(where("py", {"pyproject.toml": "[tool.pytest.ini_options]\naddopts = '-q'\n"})) == (
        "python3 -m pytest -q", "pyproject.toml [tool.pytest]")
    assert ci.detect(where("py2", {"tests/test_a.py": "def test_a(): ..."}))[0] == "python3 -m pytest -q"
    assert ci.detect(where("go", {"go.mod": "module x\n"})) == ("go test ./...", "go.mod")
    assert ci.detect(where("rs", {"Cargo.toml": "[package]\n"})) == ("cargo test", "Cargo.toml")
    assert ci.detect(where("mk", {"Makefile": "build:\n\tcc x.c\n\ntest:\n\t./run\n"})) == (
        "make test", "the Makefile's test target")
    assert ci.detect(where("none", {"README.md": "hi"})) is None


@pytest.fixture
def detecting(monkeypatch):
    monkeypatch.setenv("LOCKS_DETECT_CHECK", "on")


def test_a_task_with_no_check_uses_the_one_it_found_and_says_so(git_repo, store, detecting):
    _commit(git_repo, {"Makefile": "test:\n\ttest -f app.py\n"})
    script = Script(ok(), write="app.py")
    report = run("fix the greeting", git_repo, store, registry={}, launcher=script, classifier=kind("implement"))
    assert report.status == "done" and report.check == "make test" and report.detected.startswith("make test")
    assert any("locks detected `make test` from the Makefile's test target" in r for r in report.plan.reasons)
    assert "detected: no --verify was given" in report.checked_text()
    card = store.final_event(report.task_id)["data"]["verdict"]
    assert card["check"]["command"] == "make test" and "make test" in card["check"]["detected"]
    assert "[detected, no --verify was given]" in "\n".join(hooks.verdict_lines(card))
    # The detected command is no person's word: a resume finds it again, so it is not stored.
    assert "verify" not in json.loads(store.get_task(report.task_id)["options"])


def test_a_task_with_no_check_and_none_found_ends_marked_unchecked(git_repo, store, detecting, no_verifier):
    report = run("fix the greeting", git_repo, store, registry={}, launcher=Script(ok(), write="app.py"),
                 classifier=kind("implement"))
    assert report.status == "done" and not report.check
    assert any(r.startswith("unchecked: no --verify was given and no test command was found") for r in
               report.plan.reasons)
    assert "unchecked: the worker's word only" in report.text()
    card = store.final_event(report.task_id)["data"]["verdict"]
    assert card["no_check"] == "unchecked: the worker's word only"
    assert hooks.verdict_lines(card)[0].startswith("  UNCHECKED: the worker's word only")
    assert "UNCHECKED: the worker's word only" in _show(store, report.task_id)
    stats = analysis.compute(store, days=1)
    assert stats["summary"]["unchecked"] == 1
    assert "unchecked: 1 of 1 pass(es) rest on the worker's word only" in analysis.text(stats)


def test_detection_can_be_turned_off_and_never_replaces_a_given_check(git_repo, store, monkeypatch, no_verifier):
    _commit(git_repo, {"Makefile": "test:\n\ttrue\n"})
    monkeypatch.setenv("LOCKS_DETECT_CHECK", "off")
    off = run("fix the greeting", git_repo, store, registry={}, launcher=Script(ok(), write="app.py"),
              classifier=kind("implement"))
    assert not off.check and not off.detected
    monkeypatch.setenv("LOCKS_DETECT_CHECK", "on")
    given = run("fix it", git_repo, store, Options(verify="test -f app.py"), registry={},
                launcher=Script(ok(), write="app.py"), classifier=kind("implement"))
    assert given.check == "test -f app.py" and not given.detected
    reading = run("explain the greeting", git_repo, store, registry={}, launcher=Script(ok()),
                  classifier=kind("explore"))
    assert not reading.check


def test_a_found_command_that_cannot_start_here_is_left_out_and_said(git_repo, store, detecting, no_verifier,
                                                                    monkeypatch):
    from types import SimpleNamespace

    _commit(git_repo, {"Makefile": "test:\n\ttrue\n"})
    monkeypatch.setattr(orchestrate.preflight, "check",
                        lambda *a, **k: SimpleNamespace(ok=False, reason=lambda: "`make` is not on the PATH"))
    report = run("fix the greeting", git_repo, store, registry={}, launcher=Script(ok(), write="app.py"),
                 classifier=kind("implement"))
    assert report.status == "done" and not report.check
    assert any("`make test` (the Makefile's test target) was found but cannot start here (`make` is not on the PATH)"
               in r and "worker's word only" in r for r in report.plan.reasons)


# --- seams with the permissions and brief work --------------------------------------------------------


def test_a_detected_check_s_program_is_allowed_at_launch_as_a_given_one_is(git_repo, store, detecting, no_verifier):
    _commit(git_repo, {"tests/test_a.py": "def test_a(): ...\n"})
    found = Script(ok(), write="app.py")
    report = run("fix the greeting", git_repo, store, registry={}, launcher=found, classifier=kind("implement"))
    assert report.detected.startswith("python3 -m pytest -q")
    given = Script(ok(), write="app.py")
    run("fix the greeting", git_repo, store, Options(verify="python3 -m pytest -q"), registry={}, launcher=given,
        classifier=kind("implement"))
    assert "Bash(python3 -m pytest:*)" in found.specs[0].allowed_tools
    assert found.specs[0].allowed_tools == given.specs[0].allowed_tools
    started = store.events_of(report.task_id, "attempt_started")[0]["data"]
    assert "Bash(python3 -m pytest:*)" in started["project_allowed"]
    # And off, nothing is allowed on a check that was never found.
    off = Script(ok(), write="app.py")
    run("fix the greeting", git_repo, store, Options(no_project_allow=True), registry={}, launcher=off,
        classifier=kind("implement"))
    assert "Bash(python3 -m pytest:*)" not in off.specs[0].allowed_tools


def test_a_detected_check_is_briefed_and_run_once_when_a_criterion_names_its_result(git_repo, store, detecting,
                                                                                    no_verifier):
    _commit(git_repo, {"tests/test_a.py": "def test_a(): ...\n"})
    script = Script(ok(), write="app.py")
    request = "Fix the greeting:\n- say hello\n- the suite reports 12 passing tests"
    report = run(request, git_repo, store, registry={}, launcher=script, classifier=kind("implement"))
    prompt = script.specs[0].prompt
    assert "it is checked by running: python3 -m pytest -q" in prompt
    assert "run it once before you start, to see what is true now" in prompt
    assert report.check == "python3 -m pytest -q" and "detected" in report.checked_text()


def test_show_prints_the_refusal_warnings_and_the_verdict(store, capsys):
    task = store.create_task("fix it", status="done", source="locks", kind="implement")
    store.add_event(task["id"], "finished", status="done",
                    warnings=["the worker was refused Bash(curl:*), no rule can name it"],
                    verdict={"criteria": [], "check": None, "independent": {"ran": False, "why": "x"},
                             "no_check": orchestrate.UNCHECKED})
    assert cli.main(["show", str(task["id"])]) == 0
    out = capsys.readouterr().out
    assert "⚠ the worker was refused Bash(curl:*)" in out
    assert "verdict: UNCHECKED: the worker's word only" in out


def test_every_setting_the_plugin_offers_is_a_known_one_and_the_new_ones_are_switched(monkeypatch):
    from pathlib import Path

    from locks import config

    from .conftest import SWITCHES

    manifest = json.loads((Path(__file__).resolve().parents[1] / ".claude-plugin" / "plugin.json").read_text())
    offered = set(manifest["userConfig"])
    for key in ("project_allow", "detect_check", "check_proof"):
        assert key in config.DEFAULTS and key in offered, key
    assert set(config.DEFAULTS) <= offered
    # `project_allow` stays on in tests on purpose (the permission tests read the rules it applies); the
    # settings that find a check or run it at the base are off until a test asks.
    assert {"LOCKS_DETECT_CHECK", "LOCKS_CHECK_PROOF"} <= set(SWITCHES) and "LOCKS_PROJECT_ALLOW" not in SWITCHES
    assert "LOCKS_RESIDENT" not in SWITCHES and "resident" not in config.DEFAULTS


# --- a pass that is no pass of the check has its own word everywhere ----------------------------------


def test_done_with_the_check_still_failing_is_worded_apart_in_every_place_it_is_said(git_repo, store, proof):
    command = "echo 'FAIL legacy/old.test.js'; exit 1"
    report = run("add the export button", git_repo, store, Options(verify=command), registry={},
                 launcher=Script(ok(), write="f.py"), classifier=kind("implement"), session_id="s-1")
    words = "done, check still failing as at the base"
    assert report.status == "done" and report.check_state == "failing_at_base"
    # the run output: the headline and the cell line never say "passed" beside the failing check
    head = report.text().splitlines()
    assert head[0] == f"task #{report.task_id}: {words}"
    assert not any(line.startswith("passed at") for line in head) and any(line.startswith("done at") for line in head)
    # the machine-readable field, beside the unchanged stored status
    ended = store.final_event(report.task_id)["data"]
    assert ended["check_state"] == "failing_at_base" and ended["status"] == "done"
    assert store.get_task(report.task_id)["status"] == "done"
    # `locks show`, `locks stats`, the ending notice
    assert _show(store, report.task_id).splitlines()[0].startswith(f"#{report.task_id} [{words}]")
    stats = analysis.text(analysis.compute(store, days=1))
    assert "1 of them done with the check still failing as at the base" in stats
    notice, _ = hooks.endings(store, "s-1")
    assert notice and f"[{words}]" in notice and "done at" in notice and "passed at" not in notice
    # a run exits 0 as for any done task: the work stands and the failures predate it
    assert cli._exit(report) == 0


def test_a_pass_that_is_proved_keeps_the_word_passed_and_no_check_state(git_repo, store, proof):
    report = run("fix the greeting", git_repo, store, Options(verify="grep -q attempt app.py"), registry={},
                 launcher=Script(ok(), write="app.py"), classifier=kind("implement"), session_id="s-2")
    assert report.check_state == "" and report.text().splitlines()[0] == f"task #{report.task_id}: done"
    assert "check_state" not in store.final_event(report.task_id)["data"]
    assert "passed at" in report.text()


def test_the_failures_that_predate_the_work_are_counted_in_agreement():
    from locks.reporting import preexisting_line

    one = preexisting_line({"n": 1, "fixed": 1, "command": "t"})
    many = preexisting_line({"n": 3, "fixed": 1, "command": "t"})
    assert "its 1 failure here was there before this work" in one
    assert "its 3 failures here were all there before this work" in many


def test_the_task_list_words_a_done_task_whose_check_still_fails_as_the_other_surfaces_do(git_repo, store, proof,
                                                                                          capsys):
    command = "echo 'FAIL legacy/old.test.js'; exit 1"
    red = run("add the export button", git_repo, store, Options(verify=command), registry={},
              launcher=Script(ok(), write="f.py"), classifier=kind("implement"))
    green = run("add the import button", git_repo, store, Options(verify="true"), registry={},
                launcher=Script(ok(), write="g.py"), classifier=kind("implement"))
    assert red.check_state == "failing_at_base" and not green.check_state
    assert cli.main(["tasks", "--repo", str(git_repo)]) == 0
    rows = {int(ln.split()[0].lstrip("#")): ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("#")}
    assert "done, check still failing as at the base" in rows[red.task_id]
    assert "done, check still failing" not in rows[green.task_id] and " done " in rows[green.task_id]
    # the columns after the status line up whatever its width
    assert rows[red.task_id].index("implement") == rows[green.task_id].index("implement")
