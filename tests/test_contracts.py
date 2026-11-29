"""What one place writes and another reads back: each pair round-trips, or the bug is that one
of them drifted (a pause reason written `task #N:` and released as `task #N `, a resume that
rewrote a task's options without its workflow part)."""
import dataclasses
import json
import re
import sys
from pathlib import Path

import pytest

from locks import flow
from locks.matrix import Cell
from locks.orchestrate import Options

SRC = Path(__file__).resolve().parents[1] / "src" / "locks"


def test_every_option_a_resume_stores_reads_back_the_same():
    full = Options(max_attempts=3, verify="make check", kind="feature", start=Cell("opus", "high"),
                   allow_approval=True, livespec=False, allow_tools=("Bash(x:*)",), isolate=False, max_turns=99,
                   base="abc123", role="architect", step_role="builder", surfaces=("api/**",),
                   ledger={"role": "fix", "round": 1, "ids": ["F1"]}, keep_learned=False, carry=True,
                   add_dirs=("/other",), services=("serve@8000",), run_verify="make test", parts=True,
                   integrate={"branches": [{"part": "api", "task": 2, "branch": "b"}], "contract": "c"},
                   touches=("ui",), reviewed_next=True, loop="leads", trunk_for=True,
                   trunk={"step": "plan", "task": 4, "session": "s", "model": "m", "cell": "opus/xhigh", "base": "b"})
    back = flow.queued_options({"options": json.dumps(full.stored())}, Options())
    lost = [f.name for f in dataclasses.fields(Options)
            if f.name != "use_model_classifier" and getattr(back, f.name) != getattr(full, f.name)
            and getattr(full, f.name) != getattr(Options(), f.name)]
    # Run-time fields no queued task carries are not stored; everything a task is queued with is.
    assert set(lost) <= RUN_TIME, lost


def test_the_notes_a_brief_carried_are_the_ones_weighing_reads_back(git_repo, store, monkeypatch):
    """`orchestrate` keeps on `briefed` the notes the worker was shown; `notes.weigh` proves or
    drops a candidate from that field alone."""
    from locks import notes, repo
    from locks.orchestrate import run

    from .test_orchestrate import Script, kind, ok

    monkeypatch.setenv("LOCKS_NOTES", "on")
    key = repo.key(git_repo)
    note = store.add_note(key, "business", "Prices in cents", "Prices are stored in cents in every table",
                          author="worker", filed_by="haiku", state=notes.CANDIDATE)
    script = Script(ok())
    report = run("change how prices are stored in cents", git_repo, store, registry={}, launcher=script,
                 classifier=kind("implement"), notes_ask=lambda *a, **kw: (None, 0.0, ""))
    assert f"#{note} [business] Prices in cents" in script.specs[0].prompt and "(unproven:" in script.specs[0].prompt
    assert store.last_event(report.task_id, "briefed")["data"][notes.BRIEFED] == [note]
    assert notes.carried(store) == {report.task_id: {note}}


#: Options a run is given by whoever starts it, never kept on the task.
RUN_TIME: set[str] = set()


def test_every_reason_a_lane_is_paused_with_is_one_its_task_releases(store):
    """Each `pause_lane` reason in the code starts with `task #N` followed by a space or a
    colon, and a release of N lifts both: a new format is checked here, not found in use."""
    reasons = re.findall(r'pause_lane\([^,]+,\s*f"(task #\{[^}]+\}[^"]{0,2})', "".join(
        p.read_text() for p in SRC.rglob("*.py")))
    assert len(reasons) >= 4
    for n, reason in enumerate(reasons, 1):
        written = re.sub(r"\{[^}]+\}", str(n), reason, count=1) + " the rest"
        assert re.match(rf"task #{n}[ :]", written), reason
        store.pause_lane(f"r{n}", written)
        assert store.release_lane(f"r{n}", n), reason


def test_a_brief_s_revision_arm_is_what_the_trial_reads_back(store):
    """`revisions.for_brief` writes the arm on the `briefed` event; `revisions.arms` counts it,
    reading a task's first brief (a resume's is not the one its first try ran under)."""
    from locks import revisions

    cand = store.add_role_revision(at="2026-10-01T00:00:00+00:00", repo="r", role="implementer",
                                   record="proposed", hash="h", lessons=["Run the suite before a pass."],
                                   version="0.32.0")
    task = store.create_task("t", status="done", source="locks", repo="r")
    _, data = revisions.for_brief(store, "r", "implementer", task["id"])
    store.add_event(task["id"], "briefed", role="implementer", **data)
    store.add_event(task["id"], "briefed", role="implementer", revision_trial=cand, revision_arm="nonsense")
    store.add_attempt(task["id"], cell="sonnet/medium", max_turns=80, passed=1)
    found = revisions.arms(store, "r", cand)
    assert found[data["revision_arm"]]["tasks"] == 1 and found[data["revision_arm"]]["briefed"] == 1
    assert sum(arm["briefed"] for arm in found.values()) == 1


def test_a_check_that_failed_only_as_at_the_base_reads_back_in_the_ending(git_repo, store):
    """`orchestrate` writes `check_preexisting` and the verdict card's `check.state`; the ending
    notice reads both back (`hooks.verdict_lines`, `hooks._found_before`) from those fields alone."""
    from locks import hooks
    from locks.orchestrate import FAILING_AT_BASE, run

    from .test_orchestrate import Script, kind, ok

    report = run("add the export", git_repo, store, Options(verify="echo 'FAIL old.test.js'; exit 1"), registry={},
                 launcher=Script(ok(), write="f.py"), classifier=kind("implement"))
    check = store.final_event(report.task_id)["data"]["verdict"]["check"]
    kept = store.last_event(report.task_id, "check_preexisting")["data"]
    assert check["state"] == FAILING_AT_BASE and check["base"] == kept["base"] and check["failures"] == kept["n"]
    assert any(FAILING_AT_BASE in line and kept["base"][:12] in line for line in hooks.verdict_lines(
        {"check": check}))
    offered = hooks._found_before(store, store.get_task(report.task_id))
    assert kept["failures"][0] in offered[1] and f"base {kept['base'][:12]}" in offered[1]


def test_the_reset_a_limit_stop_keeps_is_the_one_its_resume_waits_for(git_repo, store):
    """`orchestrate` keeps the usage limit's reset on the stop (`resets_at`); `dispatch.recover`
    waits for it from that field alone, and `flow.pick` from the store's meta."""
    from datetime import datetime

    from locks import dispatch, stops
    from locks.escalate import Failure
    from locks.launch import WorkerResult
    from locks.orchestrate import run

    from .test_orchestrate import Script, kind

    limited = WorkerResult(False, Failure.ENVIRONMENT, "the session errored: You've hit your limit · resets 5pm",
                           transient=True, limited="usage", retry_after_s=600.0)
    report = run("fix the total", git_repo, store, Options(), registry={}, launcher=Script(limited),
                 classifier=kind("implement"))
    stop = stops.of(store, store.get_task(report.task_id))
    resets = datetime.fromisoformat(stop.extra["resets_at"]).timestamp()
    assert dispatch._due(stop, 0.0) == resets + dispatch.LIMIT_GRACE_S
    assert flow.limited_until(store) == stop.extra["resets_at"]


@pytest.mark.usefixtures("no_verifier")
def test_the_base_a_finished_event_keeps_is_what_the_ending_reads_moved_files_from(git_repo, store):
    """`orchestrate` keeps the work's base on its `finished` event; `hooks._found_before` reads
    what the checkout's branch changed since from that field alone."""
    from locks import hooks
    from locks.orchestrate import run

    from .conftest import git
    from .test_orchestrate import Script, kind, ok

    found = {"where": "landing.md:1", "what": "says no binaries", "evidence_class": "deterministic",
             "cause": "pre-existing", "proof": "git ls-remote --tags"}
    report = run("write the radio tests", git_repo, store, Options(), registry={},
                 launcher=Script(dataclasses.replace(ok(), findings=(found,)), write="t.py"),
                 classifier=kind("test"))
    base = store.final_event(report.task_id)["data"]["base"]
    assert base == git(git_repo, "rev-parse", "HEAD")
    assert "landing.md:1" in "\n".join(hooks._found_before(store, store.get_task(report.task_id)))
    (git_repo / "landing.md").write_text("binaries are published\n")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-qm", "fix the landing")
    assert "landing.md:1" not in "\n".join(hooks._found_before(store, store.get_task(report.task_id)))


def test_the_lines_a_plan_kept_quiet_are_left_out_of_the_ending_s_warnings(git_repo, store):
    """`orchestrate` keeps the lines a repository already heard today on `planned.quiet`;
    `hooks._warned` leaves them out from that field alone."""
    from locks import hooks

    task = store.create_task("t", status="done", source="locks")
    store.add_event(task["id"], "planned", warnings=["CI also runs: e2e", "this task's check exits 0"],
                    quiet=["CI also runs: e2e"])
    assert hooks._warned(store, task["id"]) == ["this task's check exits 0"]


def test_the_pickup_causes_a_run_keeps_are_what_stats_reads(store):
    """`orchestrate.pickup_causes` writes `pickup_*_s` on the `finished` event; `analysis`
    reads them back as each run's `pickup_why` and adds them up by cause."""
    from locks import analysis, orchestrate

    task = store.create_task("t", status="done", source="queue", repo="r")
    store.add_event(task["id"], "planned", kind="implement", start="sonnet/medium", plan_s=0.1)
    causes = {"pickup_conflict_s": 30.0, "pickup_ceiling_s": 70.0}
    assert set(causes) <= set(orchestrate.PICKUP_CAUSES) == set(analysis.PICKUP_CAUSES)
    store.add_event(task["id"], "finished", status="done", wall_s=10, pickup_s=100.0, **causes)
    report = analysis.compute(store, days=0)
    assert report["pickup"]["seconds"]["pickup_conflict_s"] == 30.0
    assert report["pickup"]["share"]["pickup_ceiling_s"] == 0.7


def test_the_rows_a_fix_s_check_answers_are_in_the_words_its_re_check_reads():
    """The fix's independent check answers its rows in the re-check's words, and the engine decides the
    re-check from them only when every row reads `fixed` (`workflows._ledger`)."""
    from locks import ledger

    orchestrate_src = (SRC / "verifying.py").read_text()
    workflows_src = (SRC / "workflows.py").read_text()
    assert ledger.WORDS["recheck"][0] == "fixed" and 'ledger_mod.WORDS["recheck"]' in orchestrate_src
    assert '"verdicts": list(answered.values())' in orchestrate_src
    assert 'checked.get("verdicts")' in workflows_src and '== "fixed"' in workflows_src


def test_the_cell_a_check_or_a_sampled_pass_names_is_the_one_trust_reads_back(git_repo, store, monkeypatch):
    """`orchestrate` keeps on `verified` and `verifier_sampled` the worker's cell (`worker`); `trust`
    reads a cell's record, and with it its sampling, from that field."""
    from locks import trust
    from locks.orchestrate import run

    from .test_checking import check, passing
    from .test_orchestrate import Script, kind

    monkeypatch.setenv("LOCKS_VERIFIER", "on")
    haiku = Cell("haiku", "high")
    import subprocess

    (git_repo / "tests").mkdir()
    (git_repo / "tests" / "test_notes.py").write_text("import notes\n")  # code a test covers: medium, read
    subprocess.run(["git", "add", "-A"], cwd=git_repo, check=True)
    subprocess.run(["git", "commit", "-qm", "a test"], cwd=git_repo, check=True)
    report = run("rename the helper in notes", git_repo, store, Options(start=haiku), registry={},
                 launcher=Script(passing(), check("pass"), write="notes.py"), classifier=kind("implement"),
                 adapters=[])
    found, = trust.inspections(store, None)
    assert (found.task, found.cell, found.outcome) == (report.task_id, "haiku/high", "clean")
    store.add_event(report.task_id, "verifier_sampled", seq=1, worker="haiku/high", every=2)
    assert [i.outcome for i in trust.inspections(store, None)] == ["clean", "sampled"]


def test_the_snapshot_a_check_keeps_is_the_one_the_next_round_reads_from(git_repo, store, monkeypatch):
    """`_judged` keeps `read_at` and the worker's cell on `verified`; `_read_before` reads them back."""
    from locks import orchestrate
    from locks.orchestrate import run

    from .test_checking import BUG, check, passing
    from .test_orchestrate import Script, kind

    monkeypatch.setenv("LOCKS_VERIFIER", "on")
    report = run("fix the cart total", git_repo, store, registry={}, classifier=kind("implement"),
                 launcher=Script(passing(), check("fail", [BUG]), passing("fixed"), check("pass"), write="app.py"))
    first = store.events_of(report.task_id, "verified")[0]["data"]
    assert first["worker"] == "sonnet/medium" and first["read_at"]
    task = store.create_task("t", status="running", source="locks", repo="r", kind="implement")
    store.add_event(task["id"], "verified", **first)
    since = orchestrate._read_before(store, task["id"], Cell("sonnet", "high"), 1, git_repo)
    assert since is not None and since[0] == first["read_at"]


def test_the_evidence_arm_a_brief_keeps_is_the_one_its_trial_reads_back(git_repo, store, monkeypatch):
    """`orchestrate` keeps a task's arm on `briefed` (`evidence.KEY`); `evidence.trial` counts arms from it."""
    from locks import capabilities as caps
    from locks import evidence
    from locks.orchestrate import run

    from .test_checking import passing
    from .test_orchestrate import Script, kind

    monkeypatch.setenv("LOCKS_EVIDENCE", "on")
    monkeypatch.setattr(evidence, "arm", lambda store, repo, task_id: ("free", "free for the test"))
    registry = {"layout-inspector": caps.Capability(
        "layout-inspector", {"command": sys.executable}, hint="measure the page")}
    report = run("Rename the helper in notes", git_repo, store, registry=registry,
                 launcher=Script(passing(), write="notes.txt"), classifier=kind("implement"))
    task = store.get_task(report.task_id)
    found = evidence.trial(store, task["repo"])
    assert found["free"]["tasks"] == 1 and found["gate"]["tasks"] == 0


def test_the_critique_arm_a_brief_keeps_is_the_one_its_trial_reads_back_and_its_event_is_the_contract(
        git_repo, store, monkeypatch):
    """`orchestrate` keeps a plan's arm on `briefed` (`critique.KEY`); `critique.trial` counts arms from it,
    and `critique.read` writes the `critiqued` fields the contract names, once per reading."""
    from locks import critique
    from locks.launch import WorkerResult
    from locks.orchestrate import run

    from .conftest import git
    from .test_orchestrate import Script, kind

    monkeypatch.setenv("LOCKS_CRITIQUE", "on")
    monkeypatch.setenv("LOCKS_VERIFIER", "off")
    monkeypatch.setattr(critique, "arm", lambda store, repo, task_id: ("with", "with for the test"))
    parts = ({"id": "a", "prompt": "Build a.", "surfaces": ["src/a/**"]},
             {"id": "b", "prompt": "Build b.", "surfaces": ["src/b/**"]})
    left_open = {"where": "b", "what": "the file name is left to its worker", "evidence_class": "inferential",
                 "cause": "unknown", "proof": ""}
    plan = WorkerResult(True, None, "planned", "read it", cost_usd=0.1, input_tokens=10, parts=parts,
                        contract="a returns an int; b prints it")
    script = Script(dataclasses.replace(plan, session_id="s1"), WorkerResult(True, None, "read", findings=(left_open,),
                                                                           cost_usd=0.02, verdict="fail"),
                    dataclasses.replace(plan, session_id="s2"), WorkerResult(True, None, "read", cost_usd=0.01))
    head = git(git_repo, "rev-parse", "HEAD").strip()
    report = run("Plan the export", git_repo, store, Options(parts=True, base=head), registry={}, launcher=script,
                 classifier=kind("plan"))
    assert report.status == "done"
    task = store.get_task(report.task_id)
    briefed = store.events_of(report.task_id, "briefed")[0]["data"]
    assert briefed[critique.KEY] == "with" and briefed[critique.WHY_KEY] == "with for the test"
    found = critique.trial(store, task["repo"])
    assert found["with"]["tasks"] == 1 and found["without"]["tasks"] == 0
    first, second = [e["data"] for e in store.events_of(report.task_id, "critiqued")]
    fields = {"seq": int, "round": int, "cell": str, "findings": list, "cost_usd": float, "seconds": float,
              "verdict": str, "held": bool}
    for event in (first, second):
        assert set(event) == set(fields)
        assert all(isinstance(event[name], kind_) for name, kind_ in fields.items()), event
    assert (first["seq"], first["round"], first["held"], first["cell"]) == (1, 1, True, "sonnet/low")
    assert (second["seq"], second["round"], second["held"]) == (2, 2, False)
    assert first["findings"][0]["where"] == "b" and first["verdict"] == "fail" and first["cost_usd"] == 0.02
    assert set(first["findings"][0]) >= {"where", "what", "evidence_class", "cause", "proof"}
    attempt = store.events_of(report.task_id, "attempt_finished")[0]["data"]
    assert attempt["critique_cost_usd"] == first["cost_usd"] and attempt["worker_cost_usd"] == 0.1


#: Keys read with `.get` from data that comes from outside locks, never from its own events: a
#: neighbour's manifest (`format`, `hints`), a request's body to the UI (`note`) and a project's
#: `package-lock.json` (`packages`).
OUTSIDE_KEYS = {"format", "hints", "note", "packages"}


def test_every_field_read_from_an_event_is_one_some_place_writes():
    """A field read from an event's data (`data.get("x")`) that nothing writes is a contract one side
    dropped: the reader sees None forever and says nothing. Read statically from the source."""
    import ast

    written: set[str] = set()
    read: dict[str, set[str]] = {}
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call):
                func = node.func
                if (isinstance(func, ast.Attribute) and func.attr in ("add_event", "update", "replace")) or (
                        isinstance(func, ast.Name) and func.id == "dict"):
                    written.update(kw.arg for kw in node.keywords if kw.arg)
                    for kw in node.keywords:
                        if kw.arg is None and isinstance(kw.value, ast.Dict):
                            written.update(k.value for k in kw.value.keys if isinstance(k, ast.Constant))
                if (isinstance(func, ast.Attribute) and func.attr == "get" and node.args
                        and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
                        and "data" in ast.unparse(func.value)):
                    read.setdefault(node.args[0].value, set()).add(path.name)
            elif isinstance(node, ast.Dict):
                written.update(k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str))
            elif (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store)
                  and isinstance(node.slice, ast.Constant)):
                written.add(node.slice.value)
    dropped = {key: sorted(where) for key, where in read.items() if key not in written and key not in OUTSIDE_KEYS}
    assert dropped == {}, dropped


def test_the_arm_a_brief_drew_for_its_dossier_is_what_the_trial_reads_back(store):
    from locks import dossier

    # The keys the run writes on `briefed` (orchestrate) are the ones the trial reads.
    assert re.search(r"\*\*dossier_brief", (SRC / "orchestrate.py").read_text())
    assert (dossier.KEY, dossier.NATURE_KEY) == ("dossier_arm", "dossier_nature")
    task = store.create_task("t", status="done", source="locks", repo="r", kind="implement")
    store.add_event(task["id"], "briefed", **{dossier.KEY: "none", dossier.NATURE_KEY: "write"})
    store.add_attempt(task["id"], cell="sonnet/high", max_turns=10, passed=True, duration_s=4.0)
    store.add_event(task["id"], "attempt_finished", seq=1, passed=True, input_tokens=5, output_tokens=1)
    found = dossier.trial(store, "r", "write")
    assert found["none"]["tasks"] == 1 and found["none"]["passed"] == 1 and found["dossier"]["tasks"] == 0
    assert dossier.trial(store, "r", "read")["none"]["tasks"] == 0


def test_show_json_keeps_the_release_the_cost_and_how_each_attempt_went(store):
    from locks.ui import api

    task = store.create_task("t", status="done", source="locks", repo="r", kind="implement")
    store.add_event(task["id"], "planned", version="0.1.0")
    store.add_event(task["id"], "finished", status="done", version="0.2.0")
    store.add_attempt(task["id"], cell="sonnet/high", max_turns=10, passed=False, cost_usd=0.25)
    store.add_attempt(task["id"], cell="opus/high", max_turns=10, passed=True, cost_usd=0.5)
    store.update_task(task["id"], cost_usd=0.75)
    detail = json.loads(json.dumps(api.task_detail(store, task["id"]), default=str))
    assert detail["version"] == "0.2.0" and detail["cost_usd"] == 0.75
    assert detail["ran"] == [{"seq": 1, "cell": "sonnet/high", "cost_usd": 0.25, "passed": False},
                             {"seq": 2, "cell": "opus/high", "cost_usd": 0.5, "passed": True}]


def test_the_sessions_a_task_notifies_are_the_ones_that_hear_its_copy(store, monkeypatch):
    """`--notify` writes a `notify` event when the task is created; the copies reader reads it."""
    from locks.store import NOTIFY_ENV

    monkeypatch.setenv(NOTIFY_ENV, "supervisor")
    task = store.create_task("x", status="running", source="queue", session_id="owner")
    monkeypatch.delenv(NOTIFY_ENV)
    store.update_task(task["id"], status="done")
    store.add_event(task["id"], "finished", status="done")
    assert [t["id"] for t in store.unreported_copies("supervisor")] == [task["id"]]
    assert store.unreported_copies("owner") == []


def _review_task(store, calls):
    """A passed blind review whose attempt kept the profile of `calls`, as `orchestrate` keeps it."""
    from locks import behavior

    task = store.create_task("review the change", status="done", source="locks", repo="r", kind="review-routine")
    store.add_event(task["id"], "planned", kind="review-routine", start="sonnet/high")
    store.add_event(task["id"], "attempt_finished", seq=1, cell="sonnet/high", passed=True, tools_logged=True,
                    behavior=behavior.profile(calls), version="0.91.0")
    store.add_event(task["id"], "finished", status="done", findings=[], wall_s=1.0)
    return task["id"]


def test_the_read_calls_an_attempt_keeps_are_what_the_doctor_reads_back(store):
    """`behavior.profile` writes `read_calls` on `attempt_finished.behavior`; `doctor` holds against it a clean
    review that read nothing, and the `review_unread` event at the attempt's `seq` is what excuses it."""
    from locks import behavior, doctor

    def call(sig):
        return {"ts": "2026-11-07T10:00:00+00:00", "tool": sig.split(":")[0], "sig": sig, "arg_hash": sig, "ok": 1}

    def unread(found):
        return [f.task_id for f in found if f.rule == "clean-review-read-nothing" and f.severity == doctor.SUSPECT]

    nothing = _review_task(store, [call("edit:py"), call("bash:pytest")])
    _review_task(store, [call("bash:git-diff"), call("read:py")])
    assert behavior.profile([call("edit:py")])["read_calls"] == 0
    assert behavior.profile([call("bash:git-diff"), call("read:py")])["read_calls"] == 2
    assert unread(doctor.check(store, days=0)) == [nothing]
    # The hold the run writes for that attempt (`orchestrate`: `seq=nth`) is the key the rule looks for.
    store.add_event(nothing, "review_unread", seq=1, **behavior.unread_record("worker", again=False, calls=2))
    assert unread(doctor.check(store, days=0)) == []


def test_the_review_a_run_held_back_as_unread_is_what_stats_reads_back(store):
    """`behavior.unread_record` is the data of a `review_unread` event; `analysis` counts them by `who` and `again`."""
    from locks import analysis, behavior

    task = _review_task(store, [])
    assert set(behavior.unread_record("worker", again=False, calls=3)) == {"who", "again", "calls"}
    store.add_event(task, "review_unread", seq=1, **behavior.unread_record("worker", again=False, calls=3))
    assert analysis.compute(store, days=0)["reviews_unread"] == {
        "worker": 1, "worker_again": 0, "verifier": 0, "verifier_again": 0}
    store.add_event(task, "review_unread", seq=2, **behavior.unread_record("worker", again=True, calls=0))
    store.add_event(task, "review_unread", seq=2, **behavior.unread_record("verifier", again=False, calls=1))
    report = analysis.compute(store, days=0)
    assert report["reviews_unread"] == {"worker": 1, "worker_again": 1, "verifier": 1, "verifier_again": 0}
    assert "workers held 1 (1 unread again), independent checks run again 1 (0 unread twice)" in analysis.text(report)


def test_a_self_check_s_option_is_what_stats_and_coverage_read_back(git_repo, store, no_verifier):
    """`self_check.run` writes `options.self_check` (a contract other code reads: work the session did
    itself); `analysis.self_checks` and the coverage feature count tasks by it alone."""
    from locks import analysis, coverage, self_check
    from locks.classify import Classification

    (git_repo / "app.py").write_text("print('changed')\n")
    out = self_check.run(store, git_repo, "change the greeting", verify="true",
                         classifier=lambda _t: Classification("implement"))
    options = json.loads(store.get_task(out.task_id)["options"])
    assert options["self_check"] is True
    assert analysis.self_checks(store)["n"] == 1
    feature = next(f for f in coverage.FEATURES if f.name == "self-check")
    assert feature.how == "option" and feature.source == ("self_check",)


def test_the_evidence_a_routed_event_says_it_showed_is_what_stats_reads_back(store):
    from locks import analysis

    task = store.create_task("turn", status="done", source="hook", repo="r", session_id="s")["id"]
    store.add_event(task, "routed", mode="worker", evidence_shown=True)
    store.add_event(task, "routed", mode="worker", evidence_shown=False)
    rows = store.routed_followed(repo="r")
    assert [r["evidence_shown"] for r in rows] == [True, False]
    assert analysis.routing(rows)["worker"]["evidence_shown"] == 1


def test_self_check_written_in_options_is_what_route_evidence_reads(store):
    t = store.create_task("x", status="done", source="locks", repo="r", kind="implement",
                          options=json.dumps({"self_check": True}))["id"]
    store.add_attempt(t, cell="sonnet/high", max_turns=1, passed=1, duration_s=12.0)
    assert store.route_evidence("implement", "r")["session"] == {"tasks": 1, "passed_first": 1, "check_p50_s": 12.0}


def test_a_real_self_check_is_what_route_evidence_reads(git_repo, store, no_verifier):
    """The two ends together: what `locks check` records is counted as the session's own work."""
    from locks import self_check
    from locks.classify import Classification

    (git_repo / "app.py").write_text("print('changed')\n")
    out = self_check.run(store, git_repo, "change the greeting", verify="true",
                         classifier=lambda _t: Classification("implement"))
    repo = store.get_task(out.task_id)["repo"]
    session = store.route_evidence("implement", repo)["session"]
    assert session["tasks"] == 1 and session["passed_first"] == 1
    assert session["check_p50_s"] is not None


def test_the_arm_a_brief_drew_for_the_host_fork_is_what_the_trial_reads_back(store):
    from locks import host_fork

    assert re.search(r"\*\*host_forked", (SRC / "orchestrate.py").read_text())
    assert host_fork.KEY == "host_fork_arm" and host_fork.WHY_KEY == "host_fork_why"
    task = store.create_task("t", status="done", source="locks", repo="r", cwd="/tmp")
    store.add_event(task["id"], "briefed", **{host_fork.KEY: "fresh", host_fork.WHY_KEY: "the host fork trial"})
    store.add_attempt(task["id"], cell="sonnet/high", max_turns=10, passed=1)
    assert host_fork.trial(store, "r")["fresh"]["passed"] == 1
