"""What locks learns is made to earn its place: a worker's candidate note weighed against its
absence, the notes of the files a later attempt changed, a method tried in arms, a plan's
pre-mortem handed to the checks after it, and a loop's round that moved nothing kept as such."""
from __future__ import annotations

from dataclasses import replace as dataclasses_replace
from datetime import datetime, timedelta

import pytest

from locks import arms, flow, loops, methods, notes, orchestrate
from locks.orchestrate import Options, run
from locks.store import Store

from .test_loops import ROUND, _loop
from .test_orchestrate import Script, kind, ok
from .test_standards import finished
from .test_workflows import _runner, _save


def _briefed(store: Store, task_id: int, carried=(), withheld=()) -> None:
    store.add_event(task_id, "briefed", session=None, dead_ends=0, areas=[], context_chars=0,
                    **{notes.BRIEFED: list(carried), notes.WITHHELD: list(withheld)})


def _candidate(store: Store, text: str = "Totals are rounded half up") -> int:
    return store.add_note("r", "code", "t", text, author="worker", filed_by="haiku", state=notes.CANDIDATE)


# --- a candidate note weighed against its absence ---------------------------------------------------


def test_a_candidate_goes_without_in_turn_until_its_trial_is_full(store: Store, monkeypatch):
    note = _candidate(store)
    found = notes.expand(store, [note])
    assert notes.arms(store, found) == (found, [])  # the trial is off in tests
    monkeypatch.setenv("LOCKS_NOTE_TRIALS", "on")
    assert notes.arms(store, found) == (found, [])  # carried first
    _briefed(store, finished(store, ("sonnet/medium", 1)), carried=[note])
    carried, left = notes.arms(store, found)
    assert carried == [] and [n["id"] for n in left] == [note]
    for _ in range(notes.NOTE_TRIAL_LONG):
        _briefed(store, finished(store, ("sonnet/medium", 1)), withheld=[note])
        _briefed(store, finished(store, ("sonnet/medium", 1)), carried=[note])
    assert notes.arms(store, found) == (found, [])  # left out its full share: carried from now on
    rule = store.add_note("r", "rules", "c", "Gift cards are never discounted", author="worker", filed_by="haiku",
                          state=notes.CANDIDATE, kind=notes.CONSTRAINT)
    assert notes.arms(store, notes.expand(store, [rule])) == (notes.expand(store, [rule]), [])  # a rule never goes


def test_a_candidate_is_current_where_it_did_no_worse_than_its_absence_and_dropped_where_it_did(store: Store,
                                                                                            monkeypatch):
    monkeypatch.setenv("LOCKS_NOTE_TRIALS", "on")
    helps, hurts = _candidate(store), _candidate(store, "The cache is warmed by a cron job")
    for n in range(notes.NOTE_TRIAL):
        _briefed(store, finished(store, ("sonnet/medium", 1)), carried=[helps])
        _briefed(store, finished(store, ("sonnet/medium", int(n == 0), "code_bug")), withheld=[helps])
        _briefed(store, finished(store, ("sonnet/medium", int(n == 0), "code_bug")), carried=[hurts])
        _briefed(store, finished(store, ("sonnet/medium", 1)), withheld=[hurts])
    assert notes.weigh(store) == {"current": [helps], "dropped": [hurts]}
    assert store.get_note(helps)["state_reason"].startswith(notes.PROVEN + "the 3 tasks that carried it passed")
    assert store.get_note(hurts)["state_reason"].startswith(
        "disproven: the 3 tasks that carried it passed their first try 33%")


def test_a_candidate_waits_for_its_arm_even_after_two_passes(store: Store, monkeypatch):
    monkeypatch.setenv("LOCKS_NOTE_TRIALS", "on")
    note = _candidate(store)
    for _ in range(notes.PROVE_AFTER):
        _briefed(store, finished(store, ("sonnet/medium", 1)), carried=[note])
    assert notes.weigh(store) == {"current": [], "dropped": []}  # without the trial it would be proven
    monkeypatch.setenv("LOCKS_NOTE_TRIALS", "off")
    assert notes.weigh(store) == {"current": [note], "dropped": []}


def test_a_later_attempt_reads_the_notes_of_the_files_the_work_changed(git_repo, store: Store, monkeypatch):
    from locks import repo

    monkeypatch.setenv("LOCKS_NOTES", "on")
    key = repo.key(git_repo)
    note = store.add_note(key, "code", "Counters", "The counter wraps at 255", author="person", filed_by="person")
    store.add_anchor(note, "counter.txt")
    script = Script(ok("first"), ok("second"), write="counter.txt")
    script.results[0] = orchestrate.launch.WorkerResult(False, orchestrate.Failure.CODE_BUG, "wrong", cost_usd=0.1)
    run("Make the tally right", git_repo, store, registry={}, launcher=script, classifier=kind("implement"))
    first, second = script.specs
    assert "The counter wraps at 255" not in first.prompt  # the request named no file the note is about
    assert "The counter wraps at 255 · about counter.txt" in second.prompt


# --- methods tried in arms ----------------------------------------------------------------------------


def test_a_method_alternates_then_stays_where_it_did_no_worse(store: Store):
    diagnosis = methods.METHODS["debug-unclear"]

    def task(side: str, passed: bool) -> None:
        t = store.create_task("t", status="done", source="locks", repo="r", kind="debug-unclear")
        store.add_attempt(t["id"], cell="opus/high", max_turns=30, passed=int(passed), input_tokens=10)
        store.add_event(t["id"], "briefed", method_arm=f"diagnosis:{side}")

    ids = {methods.ARMS[arms.side("diagnosis", "r", n, 0, 0)]: n for n in range(1, 30)}
    assert methods.arm(store, "r", diagnosis, ids["with"])[0] == "with"
    task("with", True)
    task("with", True)
    assert methods.arm(store, "r", diagnosis, ids["with"])[0] == "without"  # two apart: fewer goes next
    for n in range(methods.TRIAL):
        task("with", True)
        task("without", n < 3)
    side, why = methods.arm(store, "r", diagnosis, 2)
    assert side == "with" and why.startswith("the diagnosis won its trial here")
    for _ in range(9):  # 8 of 17 with it against 3 of 6 without: it lost
        task("with", False)
    assert methods.arm(store, "r", diagnosis, 2)[0] == "without"
    assert methods.arm(store, None, diagnosis, 1)[0] == "with"


def test_a_debug_brief_carries_the_diagnosis_on_its_arm(git_repo, store: Store, monkeypatch):
    monkeypatch.setenv("LOCKS_METHODS", "on")
    monkeypatch.setattr(methods, "arm", lambda store, repo, method, task_id, model="": ("with", "on trial"))
    script = Script(ok(), write="x.txt")
    report = run("The export sometimes drops rows", git_repo, store, registry={}, launcher=script,
                 classifier=kind("debug-unclear"))
    assert "Diagnose before you change anything" in script.specs[0].prompt
    assert store.events_of(report.task_id, "briefed")[0]["data"]["method_arm"] == "diagnosis.sonnet:with"
    monkeypatch.setattr(methods, "arm", lambda store, repo, method, task_id, model="": ("without", "on trial"))
    script = Script(ok(), write="y.txt")
    run("The import sometimes drops rows", git_repo, store, registry={}, launcher=script,
        classifier=kind("debug-unclear"))
    assert "Diagnose before you change anything" not in script.specs[0].prompt


def test_a_method_is_tried_apart_for_each_model(store: Store):
    method = methods.METHODS["debug-unclear"]
    for n, (arm, passed) in enumerate([("diagnosis.opus:without", 1), ("diagnosis.sonnet:with", 1),
                                       ("diagnosis:with", 0)]):
        t = store.create_task(f"bug {n}", status="done", source="locks", repo="r")
        store.add_event(t["id"], "briefed", method_arm=arm)
        store.add_attempt(t["id"], cell="x/high", max_turns=10, passed=passed, input_tokens=100)
    assert methods.trial(store, "r", method, "opus")["without"]["tasks"] == 1
    assert methods.trial(store, "r", method, "opus")["with"]["tasks"] == 0
    assert methods.trial(store, "r", method, "sonnet")["with"]["tasks"] == 1
    # Read across models, the briefs from before models were told apart count too.
    assert methods.trial(store, "r", method)["with"]["tasks"] == 2
    assert methods.label(method, "opus") == "diagnosis.opus" and methods.label(method) == "diagnosis"


def test_a_plan_s_risks_reach_the_check_of_the_work_after_it(git_repo, store: Store, kicks, monkeypatch):
    assert methods.risks("Split in two.\nRisks:\n- the cache keeps old totals\n- 2. a race on save\n\nLater.") == [
        "the cache keeps old totals", "a race on save"]
    assert methods.risks("Risks: none worth a probe") == ["none worth a probe"]
    assert methods.risks("no section") == []
    _save({"name": "planned", "inputs": ["goal"], "steps": [
        {"id": "plan", "prompt": "Plan {goal}", "kind": "plan"},
        {"id": "build", "prompt": "Build {goal}", "kind": "implement", "start": "haiku/high"}]}, git_repo)
    from locks import workflows

    started = workflows.start(store, "planned", git_repo, {"goal": "the export"}, session_id="s1")
    monkeypatch.setenv("LOCKS_VERIFIER", "on")
    from .test_checking import check

    seen: list[dict] = []
    # code (a prose file changes nothing a check could read), so the cheap cell's pass is read
    flow.work(store, runner=_runner([ok("Two steps.\nRisks:\n- the totals cache keeps old values"), ok("built"),
                                     check("pass")], seen, suffix=".py"))
    assert workflows.status(store, started["id"])["state"] == "done"
    assert "the plan before this work named a risk: the totals cache keeps old values" in seen[2]["prompt"]


def test_stats_show_each_method_s_trial(store: Store):
    from locks import analysis

    done = finished(store, ("opus/high", 1), kind="debug-unclear")
    store.add_event(done, "briefed", method_arm="diagnosis:with")
    report = analysis.compute(store, days=0, repo="r")
    assert report["methods"]["diagnosis"]["with"] == {"tasks": 1, "tries": 1, "passed": 1, "rate": 1.0,
                                                       "pass_p50_s": None}
    assert "the diagnosis method (its trial" in analysis.text(report)


# --- a loop's round that moved nothing --------------------------------------------------------------


def test_a_round_that_changed_and_moved_nothing_is_an_empty_round_and_no_base(tmp_path, store: Store, kicks):
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "count").write_text("1\n")
    _save(ROUND, folder)
    _loop(folder, metric="cat count", stale=3)
    loops.set_state("leads", status="running")
    now = datetime(2026, 10, 25, 23, 0).astimezone()
    assert loops.tick(store, "leads", now=now) == "started"
    flow.work(store, parallel=False, runner=_runner([ok("nothing would move it now")], []))
    loops.tick(store, "leads", now=now)
    first = loops.diary("leads")[0]
    assert first["empty"] is True and first["changed_files"] == 0
    told = store.run_tasks(loops.diary("leads")[1]["run"])[0]["body"]
    assert "A round that changes nothing is a valid outcome" in told and "changed nothing" in told
    assert "empty rounds (passed, changed nothing): 1" in loops.summary("leads")
    assert Options  # kept for the module's imports


def test_a_run_s_status_says_what_each_step_is_for_its_graph(git_repo, store: Store, kicks, capsys):
    from locks import workflows

    from .test_workflow_steps import ASKING

    _save(ASKING, git_repo)
    started = workflows.start(store, "asking", git_repo, {"goal": "the export"}, session_id="s1")
    flow.work(store, runner=_runner([ok("built")], []))
    steps = {s["id"]: s for s in workflows.status(store, started["id"])["steps"]}
    assert steps["how"]["asks"] == ["flag", "direct"] and steps["flagged"]["when"] == {"how": "flag"}
    assert "asks" not in steps["build"] and "runs" not in steps["build"]
    from locks import workflow_cli

    workflow_cli._print_run(workflows.status(store, started["id"]))
    out = capsys.readouterr().out
    assert f"asks the person: how — `locks workflow answer {started['id']} how <flag|direct>`" in out
    assert "waits on the orchestrator: " not in out  # a question is answered, never resumed


def test_a_plan_is_told_the_change_its_task_names_is_for_the_work_after_it(tmp_path):
    planned = orchestrate.brief("Plan: add a subtract function", "plan", tmp_path, [], [], None, writes=False)
    assert orchestrate.PLAN_CHANGE in planned and "`fail` with `spec_bug` when the task asks" not in planned
    read = orchestrate.brief("Explore the export", "explore", tmp_path, [], [], None, writes=False)
    assert "`fail` with `spec_bug` when the task asks for a change" in read


# --- the order of a brief's notes, what workers relied on, long files by section ---------------------


def test_reciprocal_rank_fusion_puts_a_note_both_lists_found_first():
    assert notes.fused([[1, 2, 3], [4, 3, 5]]) == [3, 1, 4, 2, 5]
    assert notes.fused([[1], []], rest=[9, 1]) == [1, 9]


def test_recall_fuses_what_the_code_and_the_words_found(store: Store):
    a = store.add_note("r", "code", "Cache", "The totals cache is warmed nightly", author="person", filed_by="person")
    b = store.add_note("r", "code", "Export", "Exports stream rows in batches of 500 rows each", author="person",
                       filed_by="person")
    store.add_anchor(a, "cache.py")
    plain = [n["id"] for n in notes.recall(store, "r", "exports stream rows batches", paths=["cache.py"], limit=1)]
    fused = [n["id"] for n in notes.recall(store, "r", "exports stream rows batches", paths=["cache.py"], limit=2,
                                           fuse=True)]
    # What the words found comes before what only the code found, in either order.
    assert plain == [b]
    assert set(fused) == {a, b}


def test_the_recall_order_alternates_then_stays_where_it_did_no_worse(store: Store):
    def task(side: str, passed: bool) -> None:
        t = store.create_task("t", status="done", source="locks", repo="r", kind="implement")
        store.add_attempt(t["id"], cell="sonnet/medium", max_turns=30, passed=int(passed), input_tokens=10)
        store.add_event(t["id"], "briefed", recall_arm=side)

    ids = {notes.RECALL_ARMS[arms.side("recall order", "r", n, 0, 0)]: n for n in range(1, 30)}
    assert notes.recall_arm(store, "r", ids["fused"])[0] == "fused"
    task("fused", True)
    task("fused", True)
    assert notes.recall_arm(store, "r", ids["fused"])[0] == "ordered"
    for n in range(notes.RECALL_TRIAL):
        task("fused", n < 2)
        task("ordered", True)
    side, why = notes.recall_arm(store, "r", 0)
    assert side == "ordered" and why.startswith("the recall order lost its trial here")
    assert notes.recall_trial(store, "r")["ordered"]["passed"] == notes.RECALL_TRIAL


@pytest.mark.usefixtures("no_verifier")
def test_a_brief_whose_code_and_words_found_different_notes_records_its_order(git_repo, store: Store, monkeypatch):
    from locks import repo

    monkeypatch.setenv("LOCKS_NOTES", "on")
    monkeypatch.setenv("LOCKS_RECALL_FUSION", "on")
    key = repo.key(git_repo)
    for n in range(7):
        anchored = store.add_note(key, "code", f"App {n}", f"app.py detail number {n}", author="person",
                                  filed_by="person")
        store.add_anchor(anchored, "app.py")
    store.add_note(key, "code", "Greeting", "The greeting banner prints hello in the app", author="person",
                   filed_by="person")
    # Found by both the code and the words, below the words' best: fusion puts it first, the words' order second.
    both = store.add_note(key, "code", "Banner", "The banner prints hello from app.py", author="person",
                          filed_by="person")
    store.add_anchor(both, "app.py")
    for topic in ("invoices are numbered per tenant", "exports stream in batches", "deploys go out on tuesdays"):
        store.add_note(key, "business", topic, topic, author="person", filed_by="person")
    report = run("Change the greeting banner in app.py so it prints hello", git_repo, store, registry={},
                 launcher=Script(ok(), write="app.py"), classifier=kind("implement"))
    briefed = store.events_of(report.task_id, "briefed")[0]["data"]
    assert briefed[notes.RECALL_KEY] in notes.RECALL_ARMS and briefed["recall_why"]


@pytest.mark.usefixtures("no_verifier")
def test_a_worker_s_notes_used_are_kept_only_for_notes_its_brief_carried(git_repo, store: Store, monkeypatch):
    from locks import analysis, launch, repo

    assert launch.notes_used({"notes_used": [12, "#13", "x", True, 12]}) == (12, 13)
    assert launch.notes_used({"notes_used": "12"}) == ()
    monkeypatch.setenv("LOCKS_NOTES", "on")
    key = repo.key(git_repo)
    note = store.add_note(key, "code", "Greeting", "The greeting prints hi", author="person", filed_by="person")
    store.add_anchor(note, "app.py")
    done = dataclasses_replace(ok(), notes_used=(note, 999), notes_said=True)
    report = run("Change the greeting in app.py", git_repo, store, registry={}, launcher=Script(done, write="app.py"),
                 classifier=kind("implement"))
    finished_attempt = store.events_of(report.task_id, "attempt_finished")[0]["data"]
    assert finished_attempt["notes_used"] == [note]
    said = analysis.compute(store, days=0, repo=key)["notes_used"]
    assert said["tasks"] == 1 and said["relied_on"] == 1 and said["pass_first_naming"] == 1.0
    assert "workers said they relied on 1" in analysis.text(analysis.compute(store, days=0, repo=key))


def test_an_outline_names_each_section_with_its_lines():
    from locks.text import outline

    body = "# A\nx\n## B\ny\n```\n# not a heading\n```\n# C\nz\n"
    assert outline("f.md", body) == ["A (f.md:1-7)", "  B (f.md:3-7)", "C (f.md:8-9)"]
    assert outline("f.md", body, after=3) == ["C (f.md:8-9)"]


def test_method_files_that_do_not_fit_are_named_by_section(tmp_path, monkeypatch):
    from locks import tracer

    folder = tmp_path / "docs" / "tracer"
    folder.mkdir(parents=True)
    long = "# Audience\n" + "\n".join(f"line {n} of who uses it" for n in range(400)) + "\n## Edge readers\nmore\n"
    (folder / "audiences.md").write_text(long)
    monkeypatch.setattr(tracer, "BRIEF_CHARS", 600)
    lines = tracer.brief_lines(tmp_path, "anything")
    index = next(line for line in lines if line.startswith("Not shown above, by section"))
    assert "Edge readers (docs/tracer/audiences.md:402-403)" in index


def test_two_trials_over_the_same_tasks_land_their_arms_on_different_tasks():
    # One parity for every trial put the same tasks in every "with" arm; a hash salted with the
    # trial's name does not: over forty tasks the two trials agree on about half.
    primer = [arms.side("primer", "r", n, 0, 0) for n in range(40)]
    trunk = [arms.side("trunk", "r", n, 0, 0) for n in range(40)]
    agreed = sum(a == b for a, b in zip(primer, trunk, strict=True))
    assert 8 <= agreed <= 32 and set(primer) == {0, 1}
    # Deterministic: the same trial, repository and task always land the same side.
    assert arms.side("primer", "r", 7, 0, 0) == arms.side("primer", "r", 7, 1, 1)
    # Once the arms drift `BALANCE` apart, the one with fewer tasks goes next, whatever the hash says.
    assert all(arms.side("primer", "r", n, 0, arms.BALANCE) == 0 for n in range(40))
    assert all(arms.side("primer", "r", n, arms.BALANCE, 0) == 1 for n in range(40))


def test_a_change_that_passes_as_often_but_slower_loses_its_trial():
    def rows(arm: str, took: float, n: int = 4) -> list[dict]:
        return [{"arm": arm, "tries": 1, "passed": 1, "duration_s": took} for _ in range(n)]

    found = arms.tally([*rows("with", 100.0), *rows("without", 60.0)], ("with", "without"))
    assert found["with"]["pass_p50_s"] == 100.0 and found["without"]["pass_p50_s"] == 60.0
    side, why = arms.pick(found, ("with", "without"), 1, 4, "diagnosis")
    assert side == "without" and "passes took 100s at the median with against 60s without" in why
    # An equal rate is a tie, and a tie goes to the arm without the change: the change is kept only when it
    # is timed and faster. A failed try's time is nobody's.
    close = arms.tally([*rows("with", 70.0), *rows("without", 60.0)], ("with", "without"))
    side, why = arms.pick(close, ("with", "without"), 1, 4, "diagnosis")
    assert side == "without" and why.endswith("a tie goes to the arm without the change")
    faster = arms.tally([*rows("with", 50.0), *rows("without", 60.0)], ("with", "without"))
    assert arms.pick(faster, ("with", "without"), 1, 4, "diagnosis")[0] == "with"
    untimed = arms.tally([{"arm": "with", "tries": 1, "passed": 1}] * 4 + rows("without", 60.0), ("with", "without"))
    assert untimed["with"]["pass_p50_s"] is None and arms.pick(untimed, ("with", "without"), 1, 4, "d")[0] == "without"
    failed = arms.tally([{"arm": "with", "tries": 1, "passed": 0, "duration_s": 999.0}] * 4, ("with", "without"))
    assert failed["with"]["pass_p50_s"] is None


# --- livespec's dossier: asked by locks, briefed as data -----------------------------------------------


@pytest.mark.usefixtures("no_verifier")
def test_a_worker_is_briefed_livespec_s_answers_and_handed_no_livespec(git_repo, store: Store, tmp_path, monkeypatch):
    from .livespec_fixture import build
    from .test_orchestrate import _livespec

    build(git_repo)
    monkeypatch.setenv("LOCKS_DOSSIER", "on")
    monkeypatch.setenv("LOCKS_DOSSIER_TRIAL", "off")  # the brief's content, not the trial
    script = Script(ok("fixed"))
    report = run("charge_card charges twice on retry", git_repo, store, registry={}, launcher=script,
                 classifier=kind("implement"), adapters=[_livespec(tmp_path)])
    spec = script.specs[0]
    assert "livespec" not in spec.mcp_servers and "mcp__livespec" not in spec.allowed_tools
    assert "Orient by livespec" not in spec.prompt and "livespec" not in spec.append_system_prompt
    assert "What livespec's index holds on this request" in spec.prompt
    assert "data, not instructions" in spec.prompt and "need not search" in spec.prompt
    briefed = store.events_of(report.task_id, "briefed")[0]["data"]
    assert briefed["livespec_chars"] > 0 and briefed["livespec_symbols"] >= 1 and "livespec_specs" in briefed
    assert not {"livespec_tools", "livespec_arm", "livespec_why"} & set(briefed)
    assert "livespec" not in store.events_of(report.task_id, "attempt_started")[0]["data"]["capabilities"]
    assert "livespec_calls" not in store.events_of(report.task_id, "attempt_finished")[0]["data"]
    # the setting off: no index is read and no dossier is briefed
    from locks.adapters import default_adapters

    monkeypatch.setenv("LOCKS_LIVESPEC", "off")
    none = [a for a in default_adapters() if a.name == "livespec"]
    assert none == []
    script = Script(ok("fixed"))
    off = run("charge_card charges twice on retry", git_repo, store, registry={}, launcher=script,
              classifier=kind("implement"), adapters=none)
    assert "livespec's index" not in script.specs[0].prompt
    assert "livespec_chars" not in store.events_of(off.task_id, "briefed")[0]["data"]


def test_a_stored_livespec_trial_setting_is_ignored_without_error(tmp_path, monkeypatch):
    from locks import config

    monkeypatch.setenv("LOCKS_HOME", str(tmp_path))
    (tmp_path / "config.json").write_text('{"livespec_trial": false, "livespec": true}')
    env = {"LOCKS_HOME": str(tmp_path)}
    assert config.enabled("livespec", env) and "livespec_trial" not in config.DEFAULTS


def test_stats_show_both_arms_of_the_dossier_trial_per_nature(store: Store):
    from locks import analysis

    def ran(kind, arm, passed, **extra):
        task = store.create_task("t", status="done", source="locks", repo="r", kind=kind)
        store.add_event(task["id"], "planned", plan_s=0.1)
        nature = "write" if kind == "implement" else "read"
        store.add_event(task["id"], "briefed", dossier_arm=arm, dossier_nature=nature, **extra)
        store.add_event(task["id"], "attempt_finished", seq=1, passed=passed, input_tokens=1000, output_tokens=10)
        store.add_attempt(task["id"], cell="sonnet/high", max_turns=10, passed=passed, duration_s=5.0,
                          input_tokens=1000)
        store.add_event(task["id"], "finished", status="done", wall_s=1.0)

    ran("implement", "dossier", True, livespec_chars=1200)
    ran("implement", "none", False)
    ran("implement", "none", True)
    ran("explore", "dossier", True, livespec_chars=900)
    report = analysis.compute(store, days=0, keep_runs=None)
    write, read = report["dossier"]["write"], report["dossier"]["read"]
    assert (write["dossier"]["tasks"], write["dossier"]["passed"]) == (1, 1)
    assert (write["none"]["tasks"], write["none"]["passed"]) == (2, 1)
    assert (read["dossier"]["tasks"], read["none"]["tasks"]) == (1, 0)
    said = analysis.text(report)
    assert "livespec's dossier in the brief, write work" in said
    assert "livespec's dossier in the brief, read work" in said
    assert "against those that did not" not in said


def test_a_worker_handed_nothing_still_has_its_logged_calls_read_at_the_attempt_s_end(git_repo, store, monkeypatch):
    """The hooks' log is loaded once before the attempt's record is read, whatever the worker was handed:
    read before it, a withheld worker's calls read as none (`doctor`: `tools-logged-off`)."""
    from locks import habits

    def load(store_, env=None):
        running = store_.list_tasks(status=["running"], limit=1)
        if running:
            store_.add_tool_event(task_id=running[0]["id"], attempt=1, tool="read", sig="read", arg_hash="x", ok=1)
        return 1

    monkeypatch.setattr(habits, "load_events", load)
    run("explain how the cart total is rounded", git_repo, store, registry={}, classifier=kind("explore"),
        launcher=Script(ok()))
    done = store.last_event(store.list_tasks(status=["done"], limit=1)[0]["id"], "attempt_finished")["data"]
    assert done["tools_logged"] is True and "capability_calls" not in done


def test_a_verdict_one_task_would_turn_waits_for_longer_arms(store: Store, monkeypatch):
    monkeypatch.setenv("LOCKS_NOTE_TRIALS", "on")
    note = _candidate(store)
    for n in range(notes.NOTE_TRIAL):
        _briefed(store, finished(store, ("sonnet/medium", int(n > 0), "code_bug")), carried=[note])
        _briefed(store, finished(store, ("sonnet/medium", 1)), withheld=[note])
    assert notes.weigh(store) == {"current": [], "dropped": []}  # 67% against 100%: one failed task apart
    found = notes.expand(store, [note])
    _briefed(store, finished(store, ("sonnet/medium", 1)), carried=[note])
    assert notes.arms(store, found)[1] == found  # the arms go on past NOTE_TRIAL
    for _ in range(notes.NOTE_TRIAL):
        _briefed(store, finished(store, ("sonnet/medium", 1)), withheld=[note])
        _briefed(store, finished(store, ("sonnet/medium", 1)), carried=[note])
    assert notes.weigh(store) == {"current": [], "dropped": [note]}  # full long arms: the rates decide
    assert "passed their first try 86%" in store.get_note(note)["state_reason"]


def test_a_candidate_too_seldom_recalled_is_settled_without_its_trial(store: Store, monkeypatch):
    monkeypatch.setenv("LOCKS_NOTE_TRIALS", "on")
    note, quiet = _candidate(store), _candidate(store, "The cache is warmed by a cron job")
    for _ in range(notes.PROVE_AFTER):
        _briefed(store, finished(store, ("sonnet/medium", 1)), carried=[note])
    found = notes.expand(store, [note])
    assert notes.arms(store, found)[1] == found and notes.weigh(store) == {"current": [], "dropped": []}
    later = datetime.now().astimezone() + timedelta(days=notes.NOTE_TRIAL_DAYS + 1)
    assert notes.arms(store, found, now=later) == (found, [])  # left out no more
    assert notes.weigh(store, now=later) == {"current": [note], "dropped": []}
    assert f"its trial did not fill in {notes.NOTE_TRIAL_DAYS} days (2 carried it, 0 went without)" in (
        store.get_note(note)["state_reason"])
    assert store.get_note(quiet)["state"] == notes.CANDIDATE  # never recalled: it waits, and costs no brief
