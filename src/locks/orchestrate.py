"""The loop: classify, choose a starting cell, attempt, check, move, remember.

Everything here is deterministic code. The models are called for two things
only — to classify a request the rules did not recognise, and to do the work —
and nothing a model says about its own work decides the next move by itself:
the result block is checked for evidence, an optional verify command has the
last word on a claimed pass, and the failure kind is read against the ladder by
`escalate.decide`.

What a report says changed is git's account, printed beside the worker's own:
a person reading "I created the routes" can see on the next line whether any
file says so.
"""
from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import os
import re
import signal
import sqlite3
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from locks import (
    after,
    behavior,
    cells,
    config,
    dispatch,
    grants,
    habits,
    host_fork,
    isolate,
    launch,
    manifests,
    models,
    notes,
    preflight,
    project,
    repo,
    revisions,
    roles,
    runtime,
    stops,
    suspend,
    trunks,
    workflows,
)
from locks import capabilities as caps
from locks import criteria as criteria_mod
from locks import critique as critique_mod
from locks import dossier as dossier_mod
from locks import evidence as evidence_mod
from locks import extensions as extensions_mod
from locks import findings as findings_mod
from locks import ledger as ledger_mod
from locks import method as method_mod
from locks import methods as methods_mod
from locks import outside as outside_mod
from locks import planning as planning_mod
from locks import predict as predict_mod
from locks import read_handoff as read_handoff_mod
from locks import risk as risk_mod
from locks import services as services_mod
from locks import specs as specs_mod
from locks import surfaces as surfaces_mod
from locks.adapters import Adapter
from locks.briefing import (
    _SCOPE_SAID as _SCOPE_SAID,
)
from locks.briefing import (
    PLAN_CHANGE as PLAN_CHANGE,
)
from locks.briefing import (
    PLANNING_KINDS as PLANNING_KINDS,
)
from locks.briefing import (
    RESUME_INSTRUCTION as RESUME_INSTRUCTION,
)
from locks.briefing import (
    RESUME_NOTES as RESUME_NOTES,
)
from locks.briefing import (
    REVIEW_FINDINGS as REVIEW_FINDINGS,
)
from locks.briefing import (
    TASK_LABEL as TASK_LABEL,
)
from locks.briefing import (
    _equip as _equip,
)
from locks.briefing import (
    _read_handoff as _read_handoff,
)
from locks.briefing import (
    _reshape_prompt as _reshape_prompt,
)
from locks.briefing import (
    _session_context as _session_context,
)
from locks.briefing import (
    brief as brief,
)
from locks.briefing import (
    continuation_note as continuation_note,
)
from locks.briefing import (
    failed_output as failed_output,
)
from locks.briefing import (
    how_to_run as how_to_run,
)
from locks.briefing import (
    resume_context as resume_context,
)
from locks.briefing import (
    resume_instruction as resume_instruction,
)
from locks.briefing import (
    review_context as review_context,
)
from locks.checking import (
    _BASE_CLAIM as _BASE_CLAIM,
)
from locks.checking import (
    _CANNOT_RUN as _CANNOT_RUN,
)
from locks.checking import (
    _CLAIMS_BASE as _CLAIMS_BASE,
)
from locks.checking import (
    _FLAKE_FIX as _FLAKE_FIX,
)
from locks.checking import (
    _UNCHECKED as _UNCHECKED,
)
from locks.checking import (
    BASE_RUN_KEPT_S as BASE_RUN_KEPT_S,
)
from locks.checking import (
    BASE_RUN_META as BASE_RUN_META,
)
from locks.checking import (
    BASE_TIMEOUT_FACTOR as BASE_TIMEOUT_FACTOR,
)
from locks.checking import (
    BASE_TIMEOUT_MARGIN_S as BASE_TIMEOUT_MARGIN_S,
)
from locks.checking import (
    CHECK_OUTPUT_KEPT as CHECK_OUTPUT_KEPT,
)
from locks.checking import (
    FAILURES_SHOWN as FAILURES_SHOWN,
)
from locks.checking import (
    FLAKE_FIX_RUNS as FLAKE_FIX_RUNS,
)
from locks.checking import (
    FLAKY_BRIEFED as FLAKY_BRIEFED,
)
from locks.checking import (
    FLAKY_MAX as FLAKY_MAX,
)
from locks.checking import (
    FLAKY_META as FLAKY_META,
)
from locks.checking import (
    KNOWN_BASE_META as KNOWN_BASE_META,
)
from locks.checking import (
    VERIFY_TIMEOUT_S as VERIFY_TIMEOUT_S,
)
from locks.checking import (
    Baseline as Baseline,
)
from locks.checking import (
    _against_base as _against_base,
)
from locks.checking import (
    _claims_base as _claims_base,
)
from locks.checking import (
    _expired as _expired,
)
from locks.checking import (
    _named as _named,
)
from locks.checking import (
    _only_the_base as _only_the_base,
)
from locks.checking import (
    _preflight as _preflight,
)
from locks.checking import (
    _prove as _prove,
)
from locks.checking import (
    _ran_and_failed as _ran_and_failed,
)
from locks.checking import (
    _repeated_check as _repeated_check,
)
from locks.checking import (
    _run_check as _run_check,
)
from locks.checking import (
    _settled as _settled,
)
from locks.checking import (
    _settles as _settles,
)
from locks.checking import (
    _stands as _stands,
)
from locks.checking import (
    _steady_check as _steady_check,
)
from locks.checking import (
    _steady_runs as _steady_runs,
)
from locks.checking import (
    _tail_of as _tail_of,
)
from locks.checking import (
    _timed_check as _timed_check,
)
from locks.checking import (
    _unsure as _unsure,
)
from locks.checking import (
    _verified as _verified,
)
from locks.checking import (
    _weigh_base_claim as _weigh_base_claim,
)
from locks.checking import (
    base_timeout_s as base_timeout_s,
)
from locks.checking import (
    cannot_run as cannot_run,
)
from locks.checking import (
    flake_fix_runs as flake_fix_runs,
)
from locks.checking import (
    flaky_key as flaky_key,
)
from locks.checking import (
    known_flaky as known_flaky,
)
from locks.checking import (
    proof_state as proof_state,
)
from locks.classify import Classification
from locks.ending import (
    _after_ending as _after_ending,
)
from locks.ending import (
    _awaited as _awaited,
)
from locks.ending import (
    _detached as _detached,
)
from locks.ending import (
    _follow_ending as _follow_ending,
)
from locks.ending import (
    _note as _note,
)
from locks.ending import (
    _quiet as _quiet,
)
from locks.ending import (
    _remember as _remember,
)
from locks.ending import (
    _solve_matched as _solve_matched,
)
from locks.ending import (
    _spawn as _spawn,
)
from locks.ending import (
    _to_engram as _to_engram,
)
from locks.escalate import (
    MAX_TURNS_CEILING,
    REPLAN,
    Attempt,
    Decision,
    Failure,
    Move,
    decide,
    refusal_warning,
    review_reason,
    waited,
)
from locks.matrix import DEFAULT_TURNS, READ_ONLY_KINDS, turns_for
from locks.matrix import Cell as Cell
from locks.needs import (
    _ASIDE as _ASIDE,
)
from locks.needs import (
    _BROWSE as _BROWSE,
)
from locks.needs import (
    _BROWSER as _BROWSER,
)
from locks.needs import (
    _BROWSER_CAPS as _BROWSER_CAPS,
)
from locks.needs import (
    _BUILDS as _BUILDS,
)
from locks.needs import (
    _CHECK_GRANTS as _CHECK_GRANTS,
)
from locks.needs import (
    _CHECK_SERVES as _CHECK_SERVES,
)
from locks.needs import (
    _PORT as _PORT,
)
from locks.needs import (
    _QUOTED as _QUOTED,
)
from locks.needs import (
    _READ_ONLY as _READ_ONLY,
)
from locks.needs import (
    _SERVER as _SERVER,
)
from locks.needs import (
    _START_SERVERS as _START_SERVERS,
)
from locks.needs import (
    _all_listening as _all_listening,
)
from locks.needs import (
    _beside_ci as _beside_ci,
)
from locks.needs import (
    _listening as _listening,
)
from locks.needs import (
    _unmeasured as _unmeasured,
)
from locks.needs import (
    _unmet as _unmet,
)
from locks.needs import (
    asks_to_browse as asks_to_browse,
)
from locks.needs import (
    declares_read_only as declares_read_only,
)
from locks.planning import (
    _READING_KINDS as _READING_KINDS,
)
from locks.planning import (
    LARGE_POINTS as LARGE_POINTS,
)
from locks.planning import (
    LEFT_OUT_TESTS as LEFT_OUT_TESTS,
)
from locks.planning import (
    REFUSALS_WINDOW as REFUSALS_WINDOW,
)
from locks.planning import (
    REFUSED_IN_TASKS as REFUSED_IN_TASKS,
)
from locks.planning import (
    _bring_current as _bring_current,
)
from locks.planning import (
    _caller_kind as _caller_kind,
)
from locks.planning import (
    _project_allowed as _project_allowed,
)
from locks.planning import (
    _refused_here as _refused_here,
)
from locks.planning import (
    _team as _team,
)
from locks.planning import (
    _tests_left_out as _tests_left_out,
)
from locks.planning import (
    _with_role as _with_role,
)
from locks.planning import (
    adopted as adopted,
)
from locks.planning import (
    plan as plan,
)
from locks.planning import (
    readmes as readmes,
)
from locks.reporting import (
    CRITERION_EVIDENCE as CRITERION_EVIDENCE,
)
from locks.reporting import (
    FAILING_AT_BASE as FAILING_AT_BASE,
)
from locks.reporting import (
    PLAN_REASONS_SHOWN as PLAN_REASONS_SHOWN,
)
from locks.reporting import (
    PROOF_FIXED as PROOF_FIXED,
)
from locks.reporting import (
    PROOF_GREEN as PROOF_GREEN,
)
from locks.reporting import (
    PROOF_STILL as PROOF_STILL,
)
from locks.reporting import (
    REPORT_ANSWER_SHOWN as REPORT_ANSWER_SHOWN,
)
from locks.reporting import (
    UNCHECKED as UNCHECKED,
)
from locks.reporting import (
    WARNINGS as WARNINGS,
)
from locks.reporting import (
    Cancelled as Cancelled,
)
from locks.reporting import (
    Launcher as Launcher,
)
from locks.reporting import (
    Options as Options,
)
from locks.reporting import (
    Plan as Plan,
)
from locks.reporting import (
    Report as Report,
)
from locks.reporting import (
    WorkerSession as WorkerSession,
)
from locks.reporting import (
    _check_card as _check_card,
)
from locks.reporting import (
    _launch as _launch,
)
from locks.reporting import (
    _realized as _realized,
)
from locks.reporting import (
    in_place_files as in_place_files,
)
from locks.reporting import (
    preexisting_line as preexisting_line,
)
from locks.reporting import (
    proof_line as proof_line,
)
from locks.reporting import (
    verdict_card as verdict_card,
)
from locks.reporting import (
    warnings as warnings,
)
from locks.sessions import (
    MIN_TURN_SAMPLES as MIN_TURN_SAMPLES,
)
from locks.sessions import (
    PICKUP_CAUSES as PICKUP_CAUSES,
)
from locks.sessions import (
    SESSION_COST as SESSION_COST,
)
from locks.sessions import (
    TURN_HISTORY as TURN_HISTORY,
)
from locks.sessions import (
    _continuation as _continuation,
)
from locks.sessions import (
    _continues as _continues,
)
from locks.sessions import (
    _dead_session as _dead_session,
)
from locks.sessions import (
    _epoch as _epoch,
)
from locks.sessions import (
    _gaps as _gaps,
)
from locks.sessions import (
    _seconds_since as _seconds_since,
)
from locks.sessions import (
    _turns_session as _turns_session,
)
from locks.sessions import (
    keep_session_cost as keep_session_cost,
)
from locks.sessions import (
    pickup_causes as pickup_causes,
)
from locks.sessions import (
    session_cost as session_cost,
)
from locks.sessions import (
    turns_from_history as turns_from_history,
)
from locks.starting import (
    MIN_GLOBAL_SAMPLES as MIN_GLOBAL_SAMPLES,
)
from locks.starting import (
    MIN_REPO_SAMPLES as MIN_REPO_SAMPLES,
)
from locks.starting import (
    RACE_BELOW as RACE_BELOW,
)
from locks.starting import (
    RACE_SAMPLES as RACE_SAMPLES,
)
from locks.starting import (
    RACED_OUT as RACED_OUT,
)
from locks.starting import (
    UNRAISED_KINDS as UNRAISED_KINDS,
)
from locks.starting import (
    Raced as Raced,
)
from locks.starting import (
    _index_of as _index_of,
)
from locks.starting import (
    _outgrew as _outgrew,
)
from locks.starting import (
    _race as _race,
)
from locks.starting import (
    _raced_attempt as _raced_attempt,
)
from locks.starting import (
    _record_raced as _record_raced,
)
from locks.starting import (
    _skips as _skips,
)
from locks.starting import (
    choose_start as choose_start,
)
from locks.starting import (
    race_cell as race_cell,
)
from locks.store import Store, home
from locks.text import clip
from locks.verifying import (
    _REPRODUCES as _REPRODUCES,
)
from locks.verifying import (
    _UNCLEAN as _UNCLEAN,
)
from locks.verifying import (
    MAX_CORRECTIONS as MAX_CORRECTIONS,
)
from locks.verifying import (
    VERIFIER_RETRY_TURNS as VERIFIER_RETRY_TURNS,
)
from locks.verifying import (
    VERIFIER_SETTING_SOURCES as VERIFIER_SETTING_SOURCES,
)
from locks.verifying import (
    VERIFIER_TURNS as VERIFIER_TURNS,
)
from locks.verifying import (
    Ahead as Ahead,
)
from locks.verifying import (
    _ahead as _ahead,
)
from locks.verifying import (
    _carry as _carry,
)
from locks.verifying import (
    _cheap as _cheap,
)
from locks.verifying import (
    _check_spec as _check_spec,
)
from locks.verifying import (
    _clean_answer as _clean_answer,
)
from locks.verifying import (
    _correct_lines as _correct_lines,
)
from locks.verifying import (
    _fixing as _fixing,
)
from locks.verifying import (
    _found_check as _found_check,
)
from locks.verifying import (
    _impact as _impact,
)
from locks.verifying import (
    _independent_check as _independent_check,
)
from locks.verifying import (
    _index_servers as _index_servers,
)
from locks.verifying import (
    _judged as _judged,
)
from locks.verifying import (
    _late_check as _late_check,
)
from locks.verifying import (
    _links as _links,
)
from locks.verifying import (
    _merged as _merged,
)
from locks.verifying import (
    _read_before as _read_before,
)
from locks.verifying import (
    _read_by as _read_by,
)
from locks.verifying import (
    _read_nothing as _read_nothing,
)
from locks.verifying import (
    _read_only as _read_only,
)
from locks.verifying import (
    _reread as _reread,
)
from locks.verifying import (
    _risk_of_change as _risk_of_change,
)
from locks.verifying import (
    _roomier as _roomier,
)
from locks.verifying import (
    _sampling as _sampling,
)
from locks.verifying import (
    _stamp as _stamp,
)
from locks.verifying import (
    _tolerating as _tolerating,
)
from locks.verifying import (
    _undecided as _undecided,
)
from locks.verifying import (
    _unlinked as _unlinked,
)
from locks.verifying import (
    _verifier_env as _verifier_env,
)
from locks.verifying import (
    kept_evidence as kept_evidence,
)
from locks.verifying import (
    reask_lines as reask_lines,
)
from locks.verifying import (
    recheck_lines as recheck_lines,
)
from locks.verifying import (
    verifier_brief as verifier_brief,
)
from locks.verifying import (
    verify_cell as verify_cell,
)
from locks.worktrees import (
    _LEAD as _LEAD,
)
from locks.worktrees import (
    _STEP_TAG as _STEP_TAG,
)
from locks.worktrees import (
    _SURFACE_WORDS as _SURFACE_WORDS,
)
from locks.worktrees import (
    WIDEN_MAX as WIDEN_MAX,
)
from locks.worktrees import (
    _base_places as _base_places,
)
from locks.worktrees import (
    _changed_places as _changed_places,
)
from locks.worktrees import (
    _existing as _existing,
)
from locks.worktrees import (
    _fill_worktree as _fill_worktree,
)
from locks.worktrees import (
    _head as _head,
)
from locks.worktrees import (
    _integrate as _integrate,
)
from locks.worktrees import (
    _join_message as _join_message,
)
from locks.worktrees import (
    _spans as _spans,
)
from locks.worktrees import (
    _tip as _tip,
)
from locks.worktrees import (
    _tracked_by_name as _tracked_by_name,
)
from locks.worktrees import (
    _twins as _twins,
)
from locks.worktrees import (
    _widen as _widen,
)
from locks.worktrees import (
    commit_title as commit_title,
)
from locks.worktrees import (
    in_place_checkouts as in_place_checkouts,
)
from locks.worktrees import (
    touched_paths as touched_paths,
)

#: Failures that describe something tried against the problem, worth keeping
#: as a dead end. A timeout or a turn ceiling says nothing about the fix.
_MEMORABLE = frozenset({Failure.CODE_BUG, Failure.TEST_BUG, Failure.APPROACH, Failure.SPEC_BUG,
                        Failure.ARCHITECTURE_BUG})


_FINAL_STATUS = {
    Move.REPLAN: "replan",
    Move.NEEDS_APPROVAL: "needs_approval",
    Move.EXHAUSTED: "failed",
    Move.BLOCKED: "blocked",
    Move.CONVERGED: "failed",
    Move.REVIEW: "blocked",
    Move.DECIDE: "blocked",
}

#: Endings that wait on a person, not on the task being rewritten: the work done
#: so far is kept on the task's branch, unverified, for them to see and resume.
KEEPS_WORK = frozenset({"done", "blocked", "needs_approval"})

#: What a reading task is told of the one state it reads (`base`: the commit its tree is at).
READING_STATE = ("You read the project as it is at commit {base}. Branches named `locks/task-*` hold other tasks' "
                 "unmerged work, not the project's state: do not read them, and do not report what is on them as "
                 "what the code does.")

#: How many changed paths a task's `finished` event lists; `changed_n` counts them all.
CHANGED_KEPT = 500


def carries_work(attempt: Attempt) -> bool:
    """Whether a climb to a new model keeps the attempt's work in the worktree: it changed files and
    failed only locks' own check (a `code_bug` with the check's output, no blockers of the independent
    check). The check's failure is a fault in work that stands, which the next model finishes; it is
    not an approach to throw away (issue #124)."""
    return (attempt.failure is Failure.CODE_BUG and bool(attempt.changed) and bool(attempt.check_tail)
            and not attempt.blockers)


#: Plan lines that read the same task after task in a repository: said once a day there.
_REPEATED = ("CI also runs", "CI: ", "engram: ", "layout-inspector: ", "livespec: ", "specs: ", "tracer: ",
             "this task spans ", "base: ", manifests.PREFIX)
SAID_META = "said:"


def repeats(line: str) -> bool:
    """Whether a plan line is one a repository hears the same on every task: a neighbour's
    state, the CI jobs a check leaves out, a role's capability that is not there."""
    return line.startswith(_REPEATED) or " is not in your registry " in line


def said_today(store: Store, key: str | None, lines: Sequence[str], *, today: str | None = None) -> frozenset[str]:
    """The lines (`repeats`) this repository already heard today, and the rest marked as heard:
    each is said on the day's first task there and kept on every `planned` event."""
    day = today or datetime.now().astimezone().date().isoformat()
    heard = set()
    for line in dict.fromkeys(x for x in lines if repeats(x)):
        meta = SAID_META + hashlib.sha256(f"{key}\0{line}".encode()).hexdigest()[:32]
        try:
            if store.meta(meta) == day:
                heard.add(line)
            else:
                store.set_meta(meta, day)
        except sqlite3.Error:
            continue
    return frozenset(heard)


def foresee(text: str, repo_dir: Path, store: Store, options: Options) -> list[str]:
    """What a task's plan will warn of when it starts, said before it does: a dry
    plan, classified by rules alone and with no neighbour asked, since a neighbour's
    notes warn of nothing."""
    dry = dataclasses.replace(options, dry_run=True, use_model_classifier=False)
    registry = caps.load_all(home() / "capabilities.json")
    return warnings(plan(text, repo_dir.resolve(), store, dry, registry, adapters=()).reasons)


@dataclasses.dataclass(eq=False)
class _Run:
    """The state one `run` shares between its phases. What the first block holds is set when the run is
    prepared and never rebound; the rest is what the phases fill in. The defaults are what the close-out
    reads when a failure comes before the phase that sets them: a failure while the worktree or the brief
    is made still ends the task, with what exists by then."""

    text: str
    repo_dir: Path
    store: Store
    options: Options
    registry: Mapping[str, caps.Capability]
    launcher: Launcher
    the_plan: Plan
    task: Any
    key: str
    report: Report
    say: Callable[[str], None]
    clock: float
    gaps: dict[str, Any]
    plan_s: float
    queued_s: float | None
    extended: list[Any]
    history: Sequence[Attempt]
    known_findings: Sequence[Mapping[str, str]]
    notes_ask: notes.Ask | None
    task_id: int | None
    attempts: list[Attempt] = dataclasses.field(default_factory=list)
    changed: set[str] = dataclasses.field(default_factory=set)
    held: contextlib.ExitStack = dataclasses.field(default_factory=contextlib.ExitStack)
    timing: dict[str, float] = dataclasses.field(default_factory=lambda: {
        "hold_s": 0.0, "services_s": 0.0, "worker_s": 0.0, "check_s": 0.0, "verifier_s": 0.0, "wait_s": 0.0})
    # What the close-out reads.
    workspace: isolate.Workspace | None = None
    resumed: bool = False
    writes: bool = False
    subject: str = ""
    deferred: dict[str, Any] | None = None
    settled: ledger_mod.Outcome | None = None
    verifying: bool = False
    base_commit: str | None = None
    # The worktree and the brief.
    no_worktree: str | None = None
    filled: list[str] = dataclasses.field(default_factory=list)
    spec_first: Any = False
    declared_read_only: bool = False
    context: list[str] = dataclasses.field(default_factory=list)
    workdir: Path = Path()
    run_mode: str = ""
    project_allowed: Sequence[str] = ()
    launch_dir: Path = Path()
    reach: Any = ()
    dead: Any = ()
    role_name: str | None = None
    resumed_with: list[str] = dataclasses.field(default_factory=list)
    instruction: str = ""
    forking: dict[str, Any] | None = None
    host_forking: dict[str, Any] | None = None
    held_to: list[evidence_mod.Requirement] = dataclasses.field(default_factory=list)
    critic_arm: str = ""
    pinned_start: bool = False
    run_env: Mapping[str, str] = dataclasses.field(default_factory=dict)
    briefing: Any = None
    # The independent check, the base and the first attempt's start.
    late: bool = False
    ledger: dict[str, Mapping[str, str]] = dataclasses.field(default_factory=dict)
    corrections: int = 0
    deciding: Any = None
    baseline: Baseline | None = None
    cell: Any = None
    turns: int = 0
    started_at: list[dict[str, Any]] | None = None
    decision: Decision | None = None
    aside: list[str] = dataclasses.field(default_factory=list)
    session: WorkerSession | None = None
    resume: str = ""
    fresh: str = ""
    interrupted: bool = False
    in_place: bool = False
    joined: dict[str, Any] | None = None
    racing: bool = False
    ready: bool = False


@dataclasses.dataclass(eq=False)
class _Try:
    """What one attempt carries from its launch to its record: the spec it ran, the result as locks' check
    and the independent check amend it, and the times each part took."""

    selection: Any = None
    nth: int = 0
    fork: bool = False
    branch: dict[str, Any] | None = None
    host_branch: dict[str, Any] | None = None
    briefed_notes: set[int] = dataclasses.field(default_factory=set)
    spec: Any = None
    raced: Any = None
    raced_first: bool = False
    result: Any = None
    worker_s: float = 0.0
    outgrew: bool = False
    ahead: Any = None
    stands: str = ""
    widened: bool = False
    check_s: float = 0.0
    outside_tests: tuple[str, ...] = ()
    critic_cost: float | None = None
    review_stop: stops.Stop | None = None
    open_blockers: tuple[dict[str, str], ...] = ()
    worker_cost: float = 0.0
    verifier_s: float = 0.0
    seq: int = 0
    attempt: Attempt | None = None


def run(
    text: str,
    repo_dir: Path,
    store: Store,
    options: Options | None = None,
    *,
    registry: Mapping[str, caps.Capability] | None = None,
    launcher: Launcher | None = None,
    classifier: Callable[[str], Classification] | None = None,
    adapters: Sequence[Adapter] | None = None,
    task_id: int | None = None,
    session_id: str | None = None,
    history: Sequence[Attempt] = (),
    notes_ask: notes.Ask | None = None,
    progress: Callable[[str], None] | None = None,
    known_findings: Sequence[Mapping[str, str]] = (),
) -> Report:
    """Run a task. `history` is a resumed task's earlier attempts: shown to its
    workers, never counted by the escalation, which starts over. `known_findings`
    are what the independent check found before a resume: its first check says for
    each whether it is fixed.

    A sequence of phases over one `_Run`: `_prepare` (plan, task, report), `_announce`, `_make_worktree`,
    `_context`, `_ground`; then for each attempt `_attempt_spec`, `_start`, `_own_check`, `_owed`,
    `_independent`, `_record`, and `_conclude` or `_move` (which end the run) or `_next_try`; and, however
    it ended, `_close`."""
    s = _prepare(text, repo_dir, store, options, registry=registry, launcher=launcher,
                 classifier=classifier, adapters=adapters, task_id=task_id, session_id=session_id,
                 history=history, notes_ask=notes_ask, progress=progress, known_findings=known_findings)
    if isinstance(s, Report):
        return s  # a dry run: the plan and nothing else
    try:
        _announce(s)
        _make_worktree(s)
        _context(s)
        _ground(s)
        while s.ready:
            # A try after the network dropped, or the load timed its tests out, is no
            # attempt at the work: it does not count toward the ceiling, and its own
            # streak is bounded in `decide`. The ceiling is met after an attempt's decision
            # (below): a move it prevents is never recorded as taken.
            t = _attempt_spec(s)
            _start(s, t)
            _own_check(s, t)
            _owed(s, t)
            _independent(s, t)
            _record(s, t)
            if _conclude(s, t):
                break
            if _move(s, t):
                break
            _next_try(s, t)
    except Cancelled:
        s.report.stop = _cancelled(s.store, s.task["id"], len(s.attempts) or None)
        s.report.status, s.report.summary = "cancelled", s.report.stop.reason
    except KeyboardInterrupt:
        s.report.stop = stops.Stop("cancelled", "you cancelled it with Ctrl-C before it finished", by="you",
                                   attempt=len(s.attempts) or None, extra={"via": "keyboard"})
        s.report.status, s.report.summary = "cancelled", s.report.stop.reason
    finally:
        _close(s)
    return s.report


def _prepare(text: str, repo_dir: Path, store: Store, options: Options | None, *,
             registry: Mapping[str, caps.Capability] | None, launcher: Launcher | None,
             classifier: Callable[[str], Classification] | None, adapters: Sequence[Adapter] | None,
             task_id: int | None, session_id: str | None, history: Sequence[Attempt],
             notes_ask: notes.Ask | None, progress: Callable[[str], None] | None,
             known_findings: Sequence[Mapping[str, str]]) -> _Run | Report:
    """Plan the task and make its record: the plan with the checks its extensions add, then the task row and
    the report that will end it. A dry run is answered here, with the plan and no task."""
    options = options or Options()
    # Wall time of the run and of its phases, kept on its events: where a task's
    # time goes (waiting, setting up, working, checking) is evidence for the router.
    clock, began = time.monotonic(), time.time()
    registry = registry if registry is not None else caps.load_all(home() / "capabilities.json")
    launcher = launcher or launch.run
    repo_dir = repo_dir.resolve()
    widened = surfaces_mod.with_generated_client(options.surfaces, repo_dir)
    if widened != tuple(options.surfaces):
        options = dataclasses.replace(options, surfaces=widened)
        if progress:
            progress(f"locks: surfaces also hold {widened[-1]}, the client the Prisma schema generates")
    the_plan = plan(text, repo_dir, store, options, registry, classifier=classifier, adapters=adapters,
                    say=progress)
    # The checks the extensions this task took add to a writing task's (`locks.extensions`); the tools of one
    # its trial left out are not handed.
    extended = list(the_plan.extensions) if the_plan.kind not in READ_ONLY_KINDS else []
    left_out = {k.removeprefix("ext_").removesuffix("_arm") for k, v in the_plan.extension_arms.items()
                if k.endswith("_arm") and v == "without"}
    registry = {name: c for name, c in registry.items() if name not in left_out}
    if (checked := extensions_mod.verify(options.verify, extended)) != options.verify:
        the_plan.reasons.append(f"extensions: the check also runs {', '.join(e.name for e in extended if e.check)}'s")
        options = dataclasses.replace(options, verify=checked)
    options = _found_check(options, the_plan, text, repo_dir)
    planning_mod.refresh_allowed(the_plan, options, repo_dir)
    plan_s = time.monotonic() - clock
    if options.dry_run:
        if options.verify:
            # What would stop the check from starting is said before the run, not at it (issue #118).
            flight = preflight.check(options.verify, repo_dir, asked=text)
            the_plan.reasons.extend(f"check: {line}" for line in flight.plan_lines())
            if not flight.ok:
                the_plan.reasons.append(f"check: {flight.reason()}")
        return Report(None, "dry run", the_plan)
    with contextlib.suppress(OSError, project.NotAProject):
        project.enroll(repo_dir)  # work run here: the project is locks'

    key = repo.key(repo_dir)
    c = the_plan.classification
    fields = dict(
        repo=key, cwd=str(repo_dir), kind=the_plan.kind, complexity=c.complexity, class_source=c.source,
        class_reason=c.reason, start_cell=the_plan.start.label, pinned=int(options.start is not None),
        points=the_plan.points.points, points_why=", ".join(the_plan.points.reasons),
    )
    queued_s = None
    # The time before this run that no phase of its own measures: from the step it waited on
    # passing to its being queued, from queued to the dispatcher starting it, and from that to here.
    gaps = _gaps(store, task_id, began) if task_id is not None else {}
    if task_id is not None:
        # A queued or resumed task: it keeps its id, its messages, its cost so
        # far and its place in the lane's history.
        before = store.get_task(task_id)
        if before["status"] == "queued" and not store.last_event(task_id, "finished"):
            queued_s = _seconds_since(before["created_at"])
        # Running and whose process it is, in one write: between two, a sweep read a running task with
        # no pid as dead and stopped a resume that had just started (it then died unseen).
        store.update_task(task_id, status="running", source="locks", pid=os.getpid(),
                          cost_usd=float(before["cost_usd"] or 0) + c.cost_usd, **fields)
        task = store.get_task(task_id)
    else:
        # Run from a session's own Bash (`LOCKS_SESSION_ID` set), the text is the main
        # session's, not something a person typed.
        task = store.create_task(text, status="running", source="locks", cost_usd=c.cost_usd, pid=os.getpid(),
                                 author="orchestrator" if session_id else "person",
                                 session_id=session_id, options=json.dumps(options.stored()), **fields)
    report = Report(task["id"], "running", the_plan, cost_usd=c.cost_usd)
    say = progress or (lambda line: None)
    return _Run(text, repo_dir, store, options, registry, launcher, the_plan, task, key, report, say, clock,
                gaps, plan_s, queued_s, extended, history, known_findings, notes_ask, task_id)


def _announce(s: _Run) -> None:
    """Say the task started, add to the plan's reasons what only this run knows, and record `planned`."""
    repo_dir, store, the_plan, task, say, plan_s = s.repo_dir, s.store, s.the_plan, s.task, s.say, s.plan_s
    queued_s, task_id, options = s.queued_s, s.task_id, s.options
    say(f"locks: task #{task['id']} started: {the_plan.kind}, at {the_plan.start.label}")
    if task_id is not None and not store.last_event(task["id"], "planned") and (
            released := after.released_line(store, task["id"])):
        # Queued after other work that passed: where it starts, said once, as it starts.
        the_plan.reasons.append(released)
    if options.resume_why:
        the_plan.reasons.append(options.resume_why)
    if task_id is None:
        for twin in _twins(store, task, repo_dir):
            the_plan.reasons.append(f"task #{twin} asked the same and keeps its work on "
                                    f"{isolate.branch_for(twin)}: `locks resume {twin}` continues it "
                                    "instead of starting over")
    if options.max_turns and options.max_turns > MAX_TURNS_CEILING:
        the_plan.reasons.append(f"{options.max_turns} turns were asked for; an attempt gets at most "
                                f"{MAX_TURNS_CEILING}: work bigger than that is split")
    if not options.max_turns and the_plan.turns is None and turns_for(the_plan.kind) != DEFAULT_TURNS:
        the_plan.reasons.append(f"{the_plan.kind} work starts with {turns_for(the_plan.kind)} turns: "
                                f"at {DEFAULT_TURNS} its attempts ran out")
    if told := manifests.plan_line(manifests.read_all()):
        the_plan.reasons.append(told)
    the_plan.quiet = said_today(store, repo.key(repo_dir), [*the_plan.reasons,
                                                           *(st.line() for st in the_plan.neighbours)])
    warned = warnings(the_plan.reasons)
    for reason in warned:
        if reason not in the_plan.quiet:
            say(f"locks: #{task['id']} warning: {reason}")
    store.add_event(task["id"], "planned", kind=the_plan.kind, start=the_plan.start.label, warnings=warned,
                    role=the_plan.role.name if the_plan.role else None, team=the_plan.team,
                    risk=the_plan.risk.data(), points=the_plan.points.points,
                    points_why=list(the_plan.points.reasons), standard=the_plan.standard,
                    ladder=[x.label for x in the_plan.ladder], reasons=the_plan.reasons,
                    neighbours=[st.line() for st in the_plan.neighbours], plan_s=round(plan_s, 2),
                    quiet=sorted(the_plan.quiet),
                    **({"probation": the_plan.probation} if the_plan.probation else {}),
                    **({predict_mod.KEY: the_plan.predicted} if the_plan.predicted else {}),
                    queued_s=queued_s)


def _make_worktree(s: _Run) -> None:
    """The task's worktree, or why it has none, and the lines of context a fresh or resumed worktree owes the worker."""
    text, repo_dir, store, the_plan, task, key = s.text, s.repo_dir, s.store, s.the_plan, s.task, s.key
    say = s.say
    s.filled = []
    # Why the task's worktree could not be made, in one line. It stops the task before its first
    # attempt, resumable, instead of leaving it `running` under a process that is about to exit.
    s.no_worktree = None
    s.writes = the_plan.kind not in READ_ONLY_KINDS
    # A build in a repository the person made spec-first owes its spec (`locks.specs`).
    s.spec_first = (s.writes and the_plan.kind in specs_mod.FIRST_KINDS and config.enabled("specs", os.environ)
                    and (repo_dir / specs_mod.OPENSPEC).is_dir() and specs_mod.first(store, key))
    s.declared_read_only = declares_read_only(the_plan.kind, task.get("body") or task.get("title") or "")
    if not s.options.verify and s.options.run_verify and s.writes and not s.declared_read_only:
        # A workflow step with no kind of its own was classified into one that writes:
        # the run's check is its check.
        s.options = dataclasses.replace(s.options, verify=s.options.run_verify)
    s.context = list(the_plan.context)
    # A reading step of a workflow reads the work of the steps before it: it gets
    # their commit too, in a worktree its tools cannot write to.
    if s.options.isolate and repo.toplevel(repo_dir) is not None:
        try:
            # A task that never ran owns no branch yet: one of its name is another's.
            never_ran = (len(store.events_of(task["id"], "planned")) <= 1 and not store.attempts(task["id"])
                         and not store.events_of(task["id"], "finished"))
            s.resumed = not never_ran and isolate.kept(repo_dir, task["id"])
            s.workspace = isolate.prepare(repo_dir, task["id"], home(), base=s.options.base, fresh=never_ran)
            if s.workspace.set_aside:
                say(f"a branch {s.workspace.branch} was already in this checkout with none of this task's work "
                    f"(another locks store's): kept as {s.workspace.set_aside}, and this task starts on its base")
                store.add_event(task["id"], "branch_set_aside", branch=s.workspace.branch, to=s.workspace.set_aside)
            if s.workspace.stray:
                say(f"this task's folder {s.workspace.path} was left by a run whose removal stopped half way, and "
                    f"git no longer knew it: moved to {s.workspace.stray} (delete it once nothing in it is wanted)")
                store.add_event(task["id"], "stray_moved", path=str(s.workspace.path), to=str(s.workspace.stray))
            if isolate.has_compose(s.workspace.path):
                s.context.append("This worktree has no container stack up: the one the person runs belongs to their "
                                 "checkout. Do not start another (sail up, docker compose up) to run the check; if "
                                 "the check needs one, stop and report the environment. locks stops any stack "
                                 "named after this worktree when the task ends.")
            if s.resumed:
                s.context.append("This task was stopped before and is resumed: what its earlier attempts wrote is "
                                 "already here. Check it, and finish it rather than starting over.")
            if s.workspace.links:
                s.context.append("Linked from the person's checkout and shared with it: "
                                 + ", ".join(s.workspace.links) + ". Use them; do not delete or reinstall them.")
            if s.workspace.stale:
                # Linking them would hand the worker another commit's dependencies.
                s.context.append("Not linked from the person's checkout: " + ", ".join(s.workspace.stale)
                                 + ". The lockfile here differs from the one they were installed from there, so "
                                 "install the dependencies in this directory first (`npm ci`, `uv sync`, as the "
                                 "project does).")
                say(f"dependencies not linked, their lockfile differs from your checkout's: "
                    f"{', '.join(s.workspace.stale)}; the worker installs them (a refused install is allowed "
                    f"with --allow, e.g. 'Bash(npm ci)')")
            if not s.resumed:
                s.filled = _fill_worktree(store, task["id"], s.workspace, text, s.options.carry, say)
                s.context += s.filled
        except (isolate.IsolationError, OSError) as exc:  # git failed, or git or the disk is not there
            s.no_worktree = " ".join(str(exc).split())
    if s.workspace is not None and task.get("workflow_run"):
        # How far the base branch moved past the work this step starts from: said, never merged.
        drift = isolate.behind_text(workflows.drift(store, task, s.workspace.base, "start") or {})
        if drift:
            say(f"locks: #{task['id']} starts {drift}")


def _context(s: _Run) -> None:
    """What the worker is told besides its task: the lines of context, the trials that decide which arm of a brief
    it reads, the role it wears, and the `briefed` event that keeps all of it."""
    text, repo_dir, store, the_plan, task, key = s.text, s.repo_dir, s.store, s.the_plan, s.task, s.key
    say, options, workspace, resumed, writes = s.say, s.options, s.workspace, s.resumed, s.writes
    declared_read_only = s.declared_read_only
    s.workdir = workspace.path if workspace else repo_dir
    # One regime for the whole ladder: the mode of the start's model and the project's rules, read
    # once here and used by every rung, so a failure after a climb is never a change of permissions.
    s.run_mode = grants.mode_for(the_plan.start.model)
    s.project_allowed = _project_allowed(options, s.workdir)
    if s.project_allowed:
        say(f"locks: #{task['id']} {planning_mod.ALLOWED_SAID}{', '.join(s.project_allowed)}")
    if announced := grants.announce(s.run_mode):
        say(f"locks: #{task['id']} {announced}")
    s.context += how_to_run(s.workdir, (*options.allow_tools, *grants.granted(key), *s.project_allowed))
    # The thread of the session that sent it, as the scribe kept it: the worker
    # does not start from the task's text alone.
    from_session, got = _session_context(task, text)
    s.context += from_session
    # The files that session already read, unchanged since: handed or withheld by their trial
    # (`locks.read_handoff`), kept either way so the arms can be compared.
    handed_reads = _read_handoff(store, task, key, repo_dir, the_plan.kind)
    if handed_reads.pop("_lines", None) is not None and handed_reads.get(read_handoff_mod.KEY) == "with":
        s.context += handed_reads.pop("_text")
    handed_reads.pop("_text", None)
    s.launch_dir = options.launch_dir.resolve() if options.launch_dir else s.workdir
    if (not writes or declared_read_only) and repo.toplevel(repo_dir) is not None \
            and (seen_at := workspace.base if workspace else _head(repo_dir)):
        # A reading task answers for one state of the code: said, since the branches of other tasks sit in
        # the same repository and a worker that lists them reads their unmerged work as the project's.
        s.context.append(READING_STATE.format(base=seen_at[:12]))

    # Strict, as the prompt hook: a task's text shares a word or two with
    # nearly every task in its repository, and a loose match puts unrelated
    # failures in front of the worker as if they were this problem's. Matched by
    # the work's own text (a step's goal, never its template) and kept to its
    # cell: the failures of its area, of its role, and the shared ones.
    s.reach = cells.of_request(text, the_plan.kind, touched_paths(text, options))
    s.dead = cells.dead_ends(store, cells.memory_text(store, task), repo=key, areas=s.reach,
                             role=the_plan.role.name if the_plan.role is not None else None,
                             repo_dir=repo_dir, base=workspace.base if workspace else options.base or _head(repo_dir))
    if s.dead:
        # What the workers are shown, kept as shown: the memory grows after the run.
        store.add_event(task["id"], "dead_ends", shown=s.dead)
    # How the cell's earlier workers got oriented: given or withheld by the primer's
    # trial, and kept either way so the two arms can be compared.
    s.role_name = the_plan.role.name if the_plan.role is not None else None
    primed: dict[str, Any] = {}
    if config.enabled("primer", os.environ):
        lines = cells.primer(store, key, role=s.role_name, areas=s.reach, repo_dir=repo_dir,
                             base=workspace.base if workspace else options.base or _head(repo_dir))
        if lines:
            arm, why = cells.primer_arm(store, key, task["id"], cells.nature_of(the_plan.kind))
            primed = {"primer_arm": arm, "primer_lines": len(lines), "primer_why": why,
                      "primer_nature": cells.nature_of(the_plan.kind)}
            if arm == "primer":
                s.context.append(cells.primer_text(lines))
    # What livespec's index held on the request, read by locks: briefed by the dossier trial
    # (`locks.dossier`) per repository and nature of work, a resume keeping its first brief's arm.
    # Only the worker's text differs between the arms; what locks read for itself stays.
    dossier_brief: dict[str, Any] = {}
    briefed_dossier = False
    if the_plan.dossier_text and dossier_mod.briefed():
        briefed_dossier = True
        if dossier_mod.enabled():
            nature = dossier_mod.nature_of(the_plan.kind)
            arm, why = dossier_mod.arm_for(store, key, task["id"], nature)
            dossier_brief = {dossier_mod.KEY: arm, dossier_mod.WHY_KEY: why, dossier_mod.NATURE_KEY: nature}
            briefed_dossier = arm == "dossier"
        if briefed_dossier:
            s.context.append(the_plan.dossier_text)
    # Which role and which version of its text this worker wears, and the role's lessons here:
    # given or withheld by their trial, and kept either way so the arms can be compared.
    # The notes the brief carries are kept too, so a worker-learned one is proven or dropped by
    # the tasks that read it (`notes.weigh`), never by a guess.
    s.resumed_with = resume_context(store, task, key)
    s.context.extend(s.resumed_with)
    s.instruction = resume_instruction(store, task)
    worn: dict[str, Any] = {}
    held_files = roles.languages(repo_dir) if the_plan.role is not None else None
    if the_plan.role is not None:
        worn = {"role": s.role_name, "role_version": roles.version(the_plan.role),
                "skill_sources": roles.skill_sources(the_plan.role, held=held_files)}
        if revisions.enabled():
            lessons, given = revisions.for_brief(store, key, s.role_name, task["id"])
            worn.update(given)
            if lessons:
                s.context.append(lessons)
    # A workflow step whose first try forks the session of the reading step it names
    # (`locks.trunks`): forked or fresh by the trunk's trial, kept either way so the arms
    # can be compared; one with nothing to fork says why and is in no arm.
    s.forking = None
    trunked: dict[str, Any] = {}
    if options.trunk and trunks.enabled() and not store.attempts(task["id"]) and not resumed:
        trunk = options.trunk
        why = trunk.get("missing") or ("" if workspace is not None else
                                       "it runs in no worktree of its own, where a session is kept")
        held_tokens = trunks.context_tokens(trunk["session"]) if not why else None
        if held_tokens is not None and held_tokens > trunks.MAX_TOKENS:
            why = f"its trunk's context held {held_tokens} tokens, over {trunks.MAX_TOKENS}: little room left"
        if why:
            trunked = {"trunk_why": f"starts fresh, not as a fork of step {trunk.get('step')!r}: {why}"}
        else:
            arm, arm_why = trunks.arm(store, key, task["id"])
            trunked = {trunks.KEY: arm, "trunk_why": arm_why, "trunk_task": trunk.get("task"),
                       **({"trunk_tokens": held_tokens} if held_tokens is not None else {})}
            if arm == "fork":
                s.forking = dict(trunk)
        say(f"locks: #{task['id']} " + (f"forks step {trunk.get('step')!r}'s session (#{trunk.get('task')}) "
                                         f"on its first try: {trunked['trunk_why']}" if s.forking is not None
                                         else trunked["trunk_why"]))
    # A task sent with `--fork-session` (`locks.host_fork`): its first try forks the session that sent
    # it, or starts fresh by the trial or because there is nothing to fork; said and kept either way.
    s.host_forking = None
    host_forked: dict[str, Any] = {}
    if options.host_fork and host_fork.enabled() and s.forking is None and not store.attempts(task["id"]) \
            and not resumed:
        ready, why = host_fork.prepare(options.host_fork, worktree=workspace is not None)
        if ready is None:
            host_forked = {"host_fork_why": f"starts fresh, not as a fork of the session that sent it: {why}"}
        else:
            arm, arm_why = host_fork.arm(store, key, task["id"])
            host_forked = {host_fork.KEY: arm, host_fork.WHY_KEY: arm_why,
                           **({"host_fork_tokens": ready["tokens"]} if "tokens" in ready else {})}
            if arm == "fork":
                s.host_forking = ready
        say(f"locks: #{task['id']} " + (f"forks the session that sent it ({s.host_forking['session']}) on its "
                                         f"first try: {host_forked[host_fork.WHY_KEY]}" if s.host_forking
                                         else str(host_forked.get(host_fork.WHY_KEY)
                                                  or host_forked["host_fork_why"])))
    # A worker handed a neighbour whose measurement its work owes (`locks.evidence`): held to it or
    # free by the trial, kept either way so the arms can be compared.
    evidenced: dict[str, Any] = {}
    s.held_to = []
    if writes and evidence_mod.enabled() and (owing := evidence_mod.handed(the_plan.capabilities)):
        arm, arm_why = evidence_mod.arm(store, key, task["id"])
        evidenced = {evidence_mod.KEY: arm, "evidence_why": arm_why,
                     "evidence_of": [r.capability for r in owing]}
        if arm == "gate":
            s.held_to = owing
            s.context.append(evidence_mod.brief_line(owing))
        if any(r.ui_only for r in owing) and config.enabled("ui_check", os.environ):
            # What done means for UI, told in both arms: the trial compares the gate, not this line.
            s.context.append(evidence_mod.UI_DONE)
    # A method its kind's workers are briefed to follow (`locks.methods`): given or not by its trial,
    # kept either way so the arms can be compared.
    methodical: dict[str, Any] = {}
    if methods_mod.enabled() and (method := methods_mod.for_kind(the_plan.kind)) is not None:
        side, side_why = methods_mod.arm(store, key, method, task["id"], the_plan.start.model)
        methodical = {methods_mod.KEY: f"{methods_mod.label(method, the_plan.start.model)}:{side}",
                      "method_why": side_why}
        if side == "with":
            s.context.append(method.lines)
    the_plan.seen_risks = tuple(methods_mod.lines_for(methods_mod.run_risks(store, task)))
    # A plan's parts read blind before they are built (`locks.critique`): read or not by the trial,
    # kept either way so the arms can be compared; a resume keeps the arm its first brief drew.
    critiqued: dict[str, Any] = {}
    s.critic_arm = ""
    # A start the step's definition names is the definition's choice, never a person's pin: the bundled
    # feature-parallel plans at opus/high, and its plans were never read while it counted as one.
    s.pinned_start = options.start is not None and not task.get("workflow_step")
    if options.parts and critique_mod.enabled() and not s.pinned_start:
        s.critic_arm, critic_why = critique_mod.arm_for(store, key, task["id"])
        critiqued = {critique_mod.KEY: s.critic_arm, critique_mod.WHY_KEY: critic_why}
    # The brief's fixed weight, per kind and release (`locks.footprint`): what a worker reads
    # before its task, so a brief that grows release after release is seen, not guessed.
    worn_brief = roles.brief(the_plan.role, held=held_files) if the_plan.role is not None else None
    store.add_event(task["id"], "briefed", session=got, dead_ends=len(s.dead), areas=list(s.reach),
                    context_chars=sum(len(line) for line in s.context), kind=the_plan.kind,
                    **the_plan.extension_arms,
                    system_chars=len(worn_brief.system_prompt) if worn_brief is not None else 0,
                    skills=len(worn_brief.skills) if worn_brief is not None else 0,
                    # The dossier locks read from the index and briefed (`Livespec.dossier`): its size,
                    # and how many symbols and specs it carried. Absent: none was briefed.
                    **({"livespec_chars": the_plan.dossier["chars"],
                        "livespec_symbols": the_plan.dossier["symbols"],
                        "livespec_specs": the_plan.dossier["specs"],
                        # livespec's index describes the person's checkout; a worker in a worktree edits
                        # a copy of it, so what the index answers is the base, not its own work so far.
                        "livespec_index_of": "checkout" if s.workdir.resolve() != repo_dir.resolve() else "workdir"}
                       if the_plan.dossier and briefed_dossier else {}),
                    **dossier_brief,
                    # Each adopted neighbour's state when this brief was written: a brief with no
                    # dossier says why (absent, stale, unreadable), never left to guess.
                    **({"neighbours": {st.name: st.state + (f": {clip(st.detail, 160)}" if st.detail else "")
                                       for st in the_plan.neighbours}} if the_plan.neighbours else {}),
                    **primed, **handed_reads, **worn, **trunked, **host_forked, **evidenced,
                    **methodical, **critiqued, **(the_plan.recalled or {}),
                    **({notes.BRIEFED: [int(n["id"]) for n in the_plan.notes]} if the_plan.notes else {}),
                    **({notes.WITHHELD: list(the_plan.withheld)} if the_plan.withheld else {}))
    # The runtime the project declares goes first on the worker's PATH, and on its
    # check's: a worker given the wrong Node hunts for another and is refused each one.
    s.run_env = runtime.env_for(s.workdir)
    s.briefing = worn_brief


def _ground(s: _Run) -> None:
    """What the first attempt starts from: the independent check's settings, the base, the check's baseline, turns,
    the session to continue, the holds on the checkout, and whether anything stops the run before a worker."""
    repo_dir, store, the_plan, task, report, say = s.repo_dir, s.store, s.the_plan, s.task, s.report, s.say
    history, known_findings, held, timing, options = s.history, s.known_findings, s.held, s.timing, s.options
    workspace, resumed, writes, no_worktree, filled = s.workspace, s.resumed, s.writes, s.no_worktree, s.filled
    declared_read_only, context, workdir, forking = s.declared_read_only, s.context, s.workdir, s.forking
    run_env = s.run_env
    # The independent check: what it found first, and how many corrections it has had.
    s.verifying = writes and not declared_read_only and config.enabled("verifier", os.environ) \
        and not options.reviewed_next
    if writes and options.reviewed_next and config.enabled("verifier", os.environ):
        the_plan.reasons.append("no independent check of its own: the blind review step that follows reads "
                                "this change as the verifier would")
    # The independent check after the ending (`late_verifier`): the run ends on locks' own
    # check and the verifier reads the kept branch afterwards. Only with a check of locks' to end
    # on, and never for a workflow step, a fix that answers ledger rows, or work something waits
    # on: a step or held work it released could not be taken back.
    s.late = s.verifying and bool(options.verify) and config.enabled("late_verifier", os.environ) \
        and not task.get("workflow_run") \
        and not _fixing(options) and not options.ledger and not _awaited(store, task["id"])
    s.ledger = {findings_mod.key(f): f for f in known_findings}
    s.corrections = 0
    # A workflow step that decides ledger rows: a pass answers each, and its answers decide the run.
    s.deciding = options.ledger if options.ledger and options.ledger.get("role") in ledger_mod.WORDS else None
    s.base_commit = workspace.base if workspace else _head(repo_dir)
    # In a folder that is no checkout, the base is each repository inside it at its own commit.
    base_places = _base_places(repo_dir) if workspace is None and s.base_commit is None else ()
    # A red check is compared with the same check at the commit the work started from:
    # what failed there too was not this work's doing (`_against_base`).
    s.baseline = Baseline(store, task["id"], workspace.repo_dir if workspace else repo_dir,
                          s.base_commit or isolate.places_label(base_places), home(),
                          must_fix=the_plan.kind in _REPRODUCES,
                          runs=flake_fix_runs(the_plan.kind, task.get("body") or task.get("title") or ""),
                          places=base_places) \
        if (s.base_commit or base_places) and options.verify else None
    # Turns are the one room dial, and they have one ceiling: a number asked for from
    # outside (a resume, a model's tool call) never raises it.
    s.cell, s.turns = the_plan.start, min(options.max_turns or the_plan.turns or turns_for(the_plan.kind),
                                          MAX_TURNS_CEILING)
    s.started_at = None
    s.decision = None
    # What the brief says of work set aside when a new model started from the base.
    s.aside = []
    # The last attempt's session, and what ran it: more turns on the same cell continue
    # it, more effort on the same model continues a fork of it.
    s.session = None
    # The session the next attempt continues, or why one due starts fresh: decided with the move.
    s.resume, s.fresh = "", ""
    # A resume after its worker died goes on in that worker's session (`_dead_session`).
    s.interrupted = False
    if workspace is not None and resumed:
        s.resume, s.fresh = _dead_session(store, task["id"], s.cell)
        s.interrupted = bool(s.resume)
    if workspace is not None and not s.resume and not s.fresh and store.attempts(task["id"]):
        # Out of turns on its last attempt: more turns go on in that session, not a fresh read of it all. Its
        # worktree is the same folder even when nothing was kept (no change, no branch), so its session is there.
        s.resume, s.fresh = _turns_session(store, task["id"], s.cell)
    # The commit's subject: the last line a worker proposed for the change.
    # In the checkout itself, one run at a time: the work and its check share the
    # person's files. A run in a worktree has its own.
    s.in_place = no_worktree is None and workspace is None and (
        (writes and not declared_read_only) or bool(options.verify))
    # What an integrate step joined before its first attempt (`_integrate`).
    s.joined = None
    # Its first try races the next rung (`race_cell`): only a fresh run in its own worktree
    # that brought nothing in from the person's checkout, which the race's lane would lack.
    s.racing = the_plan.race is not None and workspace is not None and not history and not filled and not resumed \
        and forking is None
    mark = time.monotonic()
    if s.in_place:
        for place in isolate.held_by(repo_dir, repo.toplevel(repo_dir)):
            held.enter_context(isolate.in_place(
                home(), place, task["id"], waiting=lambda who: _waits(store, task["id"], who, say),
                check=lambda: _check_cancel(store, task["id"])))
    timing["hold_s"] = time.monotonic() - mark
    s.ready = no_worktree is None
    if not s.ready:
        report.stop = stops.Stop("environment", f"its worktree could not be made: {no_worktree}"[:500],
                                 extra={"starved": "disk"} if launch.NO_SPACE.search(no_worktree or "") else {})
        report.status, report.summary = "blocked", report.stop.reason
    elif options.ready and (unready := method_mod.unready(
            repo_dir, f"{task.get('title') or ''}\n{task.get('body') or ''}")):
        # The slice's Definition of Ready is not met in its files: no worker is spent to find that out.
        report.stop = stops.Stop("unready", "the slice is not ready: it lacks " + "; ".join(unready),
                                 extra={"missing": unready})
        store.add_event(task["id"], "unready", missing=unready)
        report.status, report.summary, s.ready = "blocked", report.stop.reason, False
    elif options.verify and not (flight := _preflight(
            options.verify, workdir, task, store, say,
            installing=bool(workspace is not None and workspace.stale))).ok:
        # The check could not start at all: no worker is spent to find that out.
        report.stop = stops.Stop("preflight", flight.reason(), extra={"fixes": [b.fix for b in flight.blockers]})
        report.status, report.summary, s.ready = "blocked", report.stop.reason, False
    elif options.services:
        mark = time.monotonic()
        try:
            up = held.enter_context(services_mod.running(
                [services_mod.parse(s) for s in options.services], workdir,
                home() / "work" / f"services-{task['id']}.log", run_env))
        except services_mod.ServiceError as exc:
            # The servers the task needs never came up: nothing a worker does helps.
            report.stop = stops.Stop("environment", str(exc))
            report.status, report.summary, s.ready = "blocked", str(exc), False
        else:
            timing["services_s"] = time.monotonic() - mark
            say(f"locks: #{task['id']} servers up: " + "; ".join(up))
            context.append("Servers up for this task, started and stopped by locks (do not start or stop them "
                           "yourself): " + "; ".join(up))
    if s.ready and options.integrate:
        # The parts' branches are joined before any worker: one is needed only for a conflict,
        # or for a check that fails on the joined work.
        s.joined, s.ready = _integrate(store, task["id"], workspace, options, report, context, say, s.baseline)


def _attempt_spec(s: _Run) -> _Try:
    """One attempt's launch spec: the capabilities handed, the brief, the session it continues or forks."""
    t = _Try()
    text, repo_dir, store, registry, the_plan = s.text, s.repo_dir, s.store, s.registry, s.the_plan
    task, key, report, say, history = s.task, s.key, s.report, s.say, s.history
    known_findings, attempts, changed, options = s.known_findings, s.attempts, s.changed, s.options
    workspace, writes, declared_read_only, context = s.workspace, s.writes, s.declared_read_only, s.context
    workdir, run_mode, project_allowed, launch_dir = s.workdir, s.run_mode, s.project_allowed, s.launch_dir
    dead, resumed_with, forking, host_forking = s.dead, s.resumed_with, s.forking, s.host_forking
    run_env, briefing, deciding, base_commit, cell = s.run_env, s.briefing, s.deciding, s.base_commit, s.cell
    turns, decision, aside, resume, interrupted = s.turns, s.decision, s.aside, s.resume, s.interrupted
    _check_cancel(store, task["id"])
    t.selection = _equip(_with_role(caps.select(
        registry, the_plan.kind, failed_before=bool(attempts), workdir=workdir,
        paths=touched_paths(text, options, [*changed, *(isolate.changed(workspace) if workspace else ())]),
        reading=not writes or declared_read_only,
        asked=asks_to_browse(text, options)), the_plan.role, registry, workdir), the_plan, repo_dir,
        workdir)
    # A tool that acts answers to the loop the task is a round of, or to none.
    t.selection = caps.for_loop(t.selection, options.loop, home())
    # Numbered as the store numbers it: a resumed task's attempts go on from its last, and
    # from one whose worker died too (`Store.next_attempt`), so its calls stay its own.
    t.nth = store.next_attempt(task["id"])
    if not report.cells:
        report.first_attempt = t.nth
    t.fork = bool(resume) and decision is not None and decision.move is Move.MORE_EFFORT
    # A later attempt also reads the notes anchored to the files the work changed so far, which
    # the first brief could not name (`notes.anchored_to`).
    later = _later_notes(store, key, the_plan, [*changed, *(isolate.changed(workspace) if workspace
                                                             else ())],
                         repo_dir, base_commit) if attempts else []
    # The notes this attempt's brief carried, the only ones its `notes_used` may name.
    t.briefed_notes = {int(n["id"]) for n in the_plan.notes} | {
        int(m) for line in later for m in re.findall(r"^- #(\d+) ", line)}
    # The blockers a `review` stop kept reach this run's first worker; a later one is told
    # what its own attempts met (`failed_output`, a correction's blockers).
    reviewed = review_context(known_findings) if not attempts else []
    prompt = brief(text, the_plan.kind, workdir, [*history, *attempts], dead, options.verify,
                   writes and not declared_read_only, [*context, *reviewed, *aside, *later],
                   options.surfaces)
    role_text = briefing.system_prompt if briefing else ""
    hints = t.selection.system_prompt()
    if options.trunk_for and (role_text or hints):
        # Later steps fork this session, and a fork keeps the system prompt its first
        # request recorded: its role and hints go in its brief, so a fork reads one role.
        prompt = "\n\n".join(p for p in (role_text and "Your role for this step:\n" + role_text, hints,
                                          prompt) if p)
    # Only the first try forks the trunk; a later one goes on from its own attempts.
    t.branch = forking if forking is not None and not attempts else None
    if t.branch is not None and not trunks.same_model(t.branch, cell.model):
        # A fix forks its author only on the author's model: another model never inherits an approach.
        say(f"locks: #{task['id']} starts fresh, not as a fork of step {t.branch.get('step')!r}: it starts on "
            f"{cell}, and that step wrote on {t.branch.get('cell')}")
        t.branch = None
    # Only the first try forks the session that sent it, and only on the model it ran on.
    t.host_branch = host_forking if host_forking is not None and not attempts and t.branch is None else None
    if t.host_branch is not None and not host_fork.same_model(t.host_branch, cell.model):
        say(f"locks: #{task['id']} starts fresh, not as a fork of the session that sent it: it starts on "
            f"{cell}, and that session ran on "
            f"{t.host_branch.get('model') or 'a model its transcript does not name'}")
        t.host_branch = None
    t.spec = launch.LaunchSpec(
        model_id=models.pinned(cell.model),
        permission_mode=run_mode,
        prompt=prompt,
        cell=cell,
        launch_dir=launch_dir,
        workdir=workdir if workdir != launch_dir else None,
        max_turns=turns,
        timeout_s=launch.timeout_for(turns),
        # A reading worker's answer is its deliverable: kept whole in a `locks-report` block
        # (an internal role, the surveyor, has a report shape of its own).
        report=the_plan.kind in READ_ONLY_KINDS
        and (the_plan.role is None or the_plan.role.name not in roles.INTERNAL),
        disallowed_tools=tuple(dict.fromkeys([*(() if writes else launch.WRITE_TOOLS),
                                              *(the_plan.role.disallowed_tools if the_plan.role else ())])),
        # The person's rules, for this run and for this repository, the
        # tools of every MCP server locks itself hands this worker (a
        # capability it was given and then refused is no capability), and
        # reading the skill folders of its role.
        allowed_tools=tuple(dict.fromkeys([*options.allow_tools, *grants.granted(key), *project_allowed,
                                           *(f"mcp__{name}" for name in t.selection.servers),
                                           *(roles.read_rules(briefing) if briefing else ()),
                                           *(f"Read(/{Path(d).resolve()}/**)" for d in t.selection.read_dirs)])),
        extra_dirs=(*(tuple(workspace.repo_dir / rel for rel in workspace.links
                            if (workspace.repo_dir / rel).is_dir()) if workspace else ()),
                    *(Path(d).expanduser().resolve() for d in options.add_dirs)),
        mcp_servers=t.selection.servers,
        append_system_prompt="" if options.trunk_for else "\n\n".join(p for p in (role_text, hints) if p),
        env={**run_env, "LOCKS_WORKER_TASK": str(task["id"]), "LOCKS_WORKER_ATTEMPT": str(t.nth)},
        criteria=criteria_mod.ids(text),
        judging=not writes or declared_read_only or deciding is not None,
        verdicts=tuple(deciding.get("ids") or ()) if deciding else (),
        verdict_words=ledger_mod.WORDS.get(deciding["role"], ()) if deciding else (),
        parts=options.parts,
        # Kept only in a worktree, where its directory is the task's: a session in the
        # person's checkout would be one of theirs.
        persist_session=workspace is not None,
        resume_session=t.branch["session"] if t.branch else t.host_branch["session"] if t.host_branch else resume,
        resume_cost_usd=session_cost(store, t.branch["session"] if t.branch else resume)
        if not t.host_branch else host_fork.session_cost(t.host_branch),
        fork_session=bool(t.branch) or bool(t.host_branch) or t.fork,
        session_copy=t.host_branch["path"] if t.host_branch else "",
        # A fork of the trunk is told it is a new worker, and its role: its system prompt is
        # the trunk's record. Its brief follows.
        resume_prompt=(trunks.note(t.branch, role=role_text, capabilities=hints, workdir=workdir,
                                   base=workspace.base if workspace else None) if t.branch
                       else host_fork.note(role=role_text, capabilities=hints, workdir=workdir)
                       if t.host_branch
                       else launch.DEEPER_PROMPT if t.fork
                       else _reshape_prompt([*history, *attempts], base_commit)
                       if decision is not None and decision.reshape
                       else launch.INTERRUPTED_PROMPT if interrupted and decision is None
                       else launch.CONTINUE_PROMPT),
        resume_note=prompt if t.branch or t.host_branch
        else "\n\n".join(resumed_with) if interrupted and decision is None
        else continuation_note([*history, *attempts][-1]) if resume and (history or attempts) else "",
    )
    return t


def _start(s: _Run, t: _Try) -> None:
    """Run the attempt: record that it started, race it if due, and launch the worker."""
    repo_dir, store, launcher, the_plan, task = s.repo_dir, s.store, s.launcher, s.the_plan, s.task
    report, say, clock, attempts, options = s.report, s.say, s.clock, s.attempts, s.options
    workspace, run_mode, project_allowed, briefing = s.workspace, s.run_mode, s.project_allowed, s.briefing
    baseline, turns, decision, resume, fresh = s.baseline, s.turns, s.decision, s.resume, s.fresh
    interrupted, in_place = s.interrupted, s.in_place
    store.update_task(task["id"], current_cell=s.cell.label)
    say(f"locks: #{task['id']} attempt {t.nth} at {s.cell.label}")
    # With no worktree, where each checkout the run may change stood when it started: what the
    # worker wrote is read in them (`isolate.moved_in_place`) as a worktree is read against its
    # base. Taken once, at the first attempt: a later one starts on its earlier attempts' work,
    # which is the task's own and no more the person's.
    if in_place and s.started_at is None:
        s.started_at = isolate.stand(repo_dir, in_place_checkouts(repo_dir))
    places = s.started_at or []
    store.add_event(task["id"], "attempt_started", seq=t.nth, cell=s.cell.label,
                    **({"suspended_s": asleep} if (asleep := suspend.suspended()) is not None else {}),
                    **({"base": workspace.base, "links": list(workspace.links)} if workspace else {}),
                    **({"places": places} if places else {}),
                    model=t.spec.model_id or s.cell.model, permission_mode=run_mode,
                    **({"project_allowed": list(project_allowed)} if project_allowed else {}),
                    max_turns=turns, capabilities=list(t.selection.names),
                    since_start_s=round(time.monotonic() - clock, 2), brief_chars=len(t.spec.prompt),
                    **({"role": the_plan.role.name, "team": the_plan.team,
                        "skills": list(briefing.skills)} if briefing else {}),
                    **({"resumed": resume} if resume else {}), **({"fresh": fresh} if fresh else {}),
                    **({"after_death": True} if resume and interrupted and decision is None else {}),
                    **({"forked_trunk": {k: t.branch.get(k) for k in ("task", "step", "session")}}
                       if t.branch else {}),
                    **({"forked_host": t.host_branch["session"]} if t.host_branch else {}))
    if resume and interrupted and decision is None:
        say(f"locks: #{task['id']} attempt {t.nth} goes on in the session of the attempt whose worker died "
            f"({resume})")
    elif resume:
        say(f"locks: #{task['id']} attempt {t.nth} continues attempt {t.nth - 1}'s session ({resume})"
            + (f" at {s.cell.label}" if t.fork else ""))
    elif fresh:
        say(f"locks: #{task['id']} attempt {t.nth} starts fresh: {fresh}")
    mark = time.monotonic()
    t.raced, t.raced_first = None, False
    # Where the main checkout stands before the worker starts, to say after it whether it wrote there.
    outside_before = outside_mod.stand(workspace)
    outside_since = datetime.now(UTC).isoformat(timespec="seconds")
    if s.racing and the_plan.race is not None and workspace is not None:
        s.racing = False
        store.add_event(task["id"], "attempt_started", seq=t.nth + 1, cell=the_plan.race.label, race_of=t.nth,
                        model=models.pinned(the_plan.race.model) or the_plan.race.model, max_turns=turns,
                        since_start_s=round(time.monotonic() - clock, 2))
        say(f"locks: #{task['id']} attempt {t.nth} races {the_plan.race.label} beside {s.cell.label}")
        t.raced = _race(launcher, t.spec, s.cell, the_plan.race, workspace, options.verify, baseline)
    if t.raced is not None:
        # What follows (the independent check, the next attempt) works in the task's worktree,
        # which holds the kept try's work: the spec keeps its place, with the kept try's cell.
        t.result = t.raced.result
        t.spec = dataclasses.replace(t.spec, cell=t.raced.cell, model_id=t.raced.spec.model_id,
                                     permission_mode=t.raced.spec.permission_mode)
        if t.raced.cell != s.cell:
            # The higher rung's try goes on: the start's is recorded before it.
            _record_raced(store, task["id"], t.raced, turns, t.selection.names, report, first=True, ran_as=t.nth)
            attempts.append(_raced_attempt(t.raced, turns))
            t.nth, t.raced_first = t.nth + 1, True
        s.cell = t.raced.cell
    else:
        t.result = launcher(t.spec)
    if t.result.fresh:
        say(f"locks: #{task['id']} attempt {t.nth} started fresh: {t.result.fresh}")
    if workspace is not None:
        _outside_write(s, t, outside_before, outside_since)
    keep_session_cost(store, t.result)
    s.session = WorkerSession(t.result.session_id if t.spec.persist_session else "", t.spec.model_id or s.cell.model,
                              s.cell, t.nth)
    t.worker_s = time.monotonic() - mark


def _outside_write(s: _Run, t: _Try, before: Mapping[str, Any] | None, since: str) -> None:
    """Say what an attempt wrote outside its worktree (`locks.outside`): a warning on the report and an
    `outside_write` event naming the paths. Detection after the fact, never a stop and never a block;
    it never fails the run."""
    try:
        found = outside_mod.find(s.workspace, before, "" if t.raced is not None else t.result.session_id, since)
        if not (found["checkout"] or found["tools"]):
            return
        line = outside_mod.warning(t.nth, found, s.workspace.repo_dir)
        s.store.add_event(s.task["id"], "outside_write", seq=t.nth, **outside_mod.data(found))
        s.report.warnings.append(line)
        s.say(f"locks: #{s.task['id']} ⚠ {line}")
    except Exception as exc:  # a detection that cannot read says so in the trace and goes on
        s.store.add_event(s.task["id"], "outside_write_error", seq=t.nth, error=str(exc)[:300])


def _own_check(s: _Run, t: _Try) -> None:
    """locks' own check of what the worker left, and what follows from it: the baseline, the files the check wrote,
    the surfaces the work left."""
    text, store, registry, launcher, the_plan = s.text, s.store, s.registry, s.launcher, s.the_plan
    task, report, say, options, workspace, workdir = s.task, s.report, s.say, s.options, s.workspace, s.workdir
    instruction, verifying, late, ledger = s.instruction, s.verifying, s.late, s.ledger
    corrections, base_commit, baseline, cell = s.corrections, s.base_commit, s.baseline, s.cell
    # Out of turns (or time) before its own check: whatever the check finds next,
    # the work had no room to finish, and room is what the next attempt gets.
    t.outgrew = t.result.failure is Failure.TURNS_EXHAUSTED
    if t.result.passed and launch.mismatch(t.result.summary) and not t.spec.judging:
        # A worker that opens its summary with MISMATCH: reported a task that cannot be met as written,
        # whatever verdict word it used: it ends as a `spec_bug` does (a decision for the person, the
        # work kept and its words quoted in the stop), never as a pass.
        store.add_event(task["id"], "mismatch", seq=t.nth, verdict=t.result.verdict or "pass",
                        summary=clip(t.result.summary, 500))
        say(f"locks: #{task['id']} attempt {t.nth} answered pass but starts with MISMATCH: read as a "
            "spec_bug, not as a pass")
        t.result = dataclasses.replace(t.result, passed=False, failure=Failure.SPEC_BUG, verdict="fail")
    elif t.result.passed and (found := launch.mismatch_line(t.result.summary)) and not t.spec.judging:
        # A line of its summary after the first opens with MISMATCH: the pass stands as answered, and the
        # decision it leaves is said on the report, kept on the task and named by the ending notice
        # (`hooks._open_decision`), never lost in a long summary.
        store.add_event(task["id"], "mismatch", seq=t.nth, verdict=t.result.verdict or "pass", at="line",
                        line=clip(found, 300), summary=clip(t.result.summary, 500))
        line = f"attempt {t.nth} passed with a decision open (the verdict stands as it answered): {clip(found, 300)}"
        report.warnings.append(line)
        say(f"locks: #{task['id']} {line}")
    mark = time.monotonic()
    # What locks' own check writes in the worktree is the check's output, not the
    # worker's: it is committed with the work, and said, since a check that rewrites
    # tracked files may not give the same files on the person's checkout.
    before = isolate.fingerprint(workspace.path) if workspace is not None and options.verify else None
    if baseline is not None and not (t.raced is not None and t.raced.checked):
        baseline.found = None
    t.ahead = None
    # Whether locks' own check already ran, and was compared with the base, on this attempt.
    checked_here = bool(t.raced is not None and t.raced.checked)
    if (t.result.passed and options.verify and not (t.raced is not None and t.raced.checked)) or (
            _settles(t.result, options.verify) and t.result.changed_paths):
        # Where the attempt is now, for whoever watches it (`locks.progress`): its worker is done.
        store.add_event(task["id"], "stage", seq=t.nth, stage="check")
    if t.result.passed and options.verify and not (t.raced is not None and t.raced.checked):
        t.ahead = None if late else _ahead(
            t.result, options=options, verifying=verifying, workspace=workspace, cell=cell, plan=the_plan,
            text=text, spec=t.spec, workdir=workdir, base=base_commit, ledger=ledger, launcher=launcher,
            registry=registry,
            store=store, task=task, corrections=corrections, instruction=instruction,
            since=_read_before(store, task["id"], cell, corrections, workdir if workspace else None))
        t.result = _verified(t.result, options.verify, workdir, baseline)
        checked_here = True
    elif _settles(t.result, options.verify) and (
            isolate.has_changes(workspace) if workspace else bool(t.result.changed_paths)):
        checked_here = True
        unchecked = "it was refused a command" if t.result.failure is Failure.PERMISSION else \
            "it ran out of turns"
        t.result = _settled(t.result, options.verify, workdir, baseline)
        report.unchecked = unchecked if t.result.passed else ""
    if not (t.result.passed or checked_here):
        t.result = _weigh_base_claim(t.result, options.verify, workdir, baseline, workspace, t.spec.criteria)
    t.stands = ""
    if t.result.failure in REPLAN and not t.result.denied and (
            isolate.has_changes(workspace) if workspace else bool(t.result.changed_paths)):
        # A worker that did the work and names a point it cannot settle: does the work stand?
        t.stands = _stands(t.result, options.verify, workdir, baseline)
        if t.stands == "locks" and _only_the_base(t.result, options.verify, baseline):
            # Its open point is the check's failures, and they were all there before
            # the work: nothing is left to decide, and the work passes as it stands.
            t.result = dataclasses.replace(
                t.result, passed=True, failure=None, verdict="pass",
                summary=f"{t.result.summary} (locks: the check's failures it names all fail at the base "
                        "too, so they were there before this work and no decision is left)")
            t.stands = ""
    # What the report and the verdict say of a check that failed only as it does at the base.
    report.preexisting = baseline.found if baseline is not None and (t.result.passed or t.stands) else None
    report.proof = proof_state(baseline, report.preexisting, t.result.passed or bool(t.stands), options.verify)
    # A point its surfaces kept the worker from: the check fails on the very file outside them, so
    # `_stands` cannot say the work stands. It changed files and names the paths to widen by: the
    # work is kept for the orchestrator's decision, not dropped as a wrong task.
    t.widened = bool(not t.stands and t.result.failure in REPLAN and not t.result.denied and (
        isolate.has_changes(workspace) if workspace else bool(t.result.changed_paths))
        and _widen(store, task["id"], options.surfaces, t.result, workdir))
    if before is not None and workspace is not None and \
            (wrote := isolate.rewritten(before, isolate.fingerprint(workspace.path))):
        # A committed build folder the check rebuilt goes back to the base: the check passed on
        # the build it made, and the branch keeps the source alone (`isolate.restore_built`).
        rebuilt = isolate.restore_built(workspace, wrote, f"{task['body']} {' '.join(options.surfaces)}")
        if rebuilt:
            report.rebuilt = {**report.rebuilt, **rebuilt}
            store.add_event(task["id"], "built_restored", command=options.verify, folders=rebuilt)
            inside = tuple(folder + "/" for folder in rebuilt)
            wrote = tuple(p for p in wrote if not p.startswith(inside))
            t.result = dataclasses.replace(t.result, changed_paths=tuple(
                p for p in t.result.changed_paths if not p.startswith(inside)))
        # What exists only because the check ran (untracked before it, written by it) is no part of the
        # work: taken out before the commit, and said (`isolate.made_by_check`).
        made = isolate.made_by_check(workspace, before, wrote, f"{task['body']} {' '.join(options.surfaces)}")
        if made:
            report.check_made = sorted({*report.check_made, *made})
            store.add_event(task["id"], "check_made", command=options.verify, n=len(made),
                            files=list(made[:200]))
            wrote = tuple(p for p in wrote if p not in made)
            t.result = dataclasses.replace(t.result, changed_paths=tuple(
                p for p in t.result.changed_paths if p not in made))
        report.check_output = sorted({*report.check_output, *wrote})
        if wrote:
            store.add_event(task["id"], "check_rewrote", command=options.verify, n=len(wrote),
                            files=list(wrote[:200]))
    t.check_s = time.monotonic() - mark
    strayed = surfaces_mod.outside(options.surfaces, t.result.changed_paths)
    if strayed:
        if workspace is not None:
            isolate.undo(workspace, strayed)
        kept = "undone" if workspace is not None else "left in your checkout, unverified"
        # A stray path is its own finding: it never hides how the check failed. An
        # environment failure, or a check that failed with its own output, keeps its
        # class and its output; only a pass or a failure with nothing to show reads as
        # the task misunderstood (issue #119).
        keeps = t.result.failure is Failure.ENVIRONMENT or (
            t.result.failure is Failure.CODE_BUG and bool(t.result.check_tail))
        t.result = dataclasses.replace(
            t.result, passed=False, failure=t.result.failure if keeps else Failure.APPROACH,
            changed_paths=tuple(p for p in t.result.changed_paths if p not in strayed)
            if workspace is not None else t.result.changed_paths,
            summary=f"changed outside its surfaces ({', '.join(strayed[:5])}), {kept}: {t.result.summary}",
            evidence=f"Surfaces: {', '.join(options.surfaces)}. Changed outside them: {', '.join(strayed)}"
                     + (f"\n{t.result.evidence}" if keeps and t.result.evidence else ""),
            check_tail=t.result.check_tail if keeps else "")
        store.add_event(task["id"], "outside_surfaces", seq=t.nth, paths=strayed[:50],
                        surfaces=list(options.surfaces), undone=workspace is not None)
    # A check that fails only in tests the surfaces leave out, on work that changed files and whose
    # failures are not the base's (the comparison ran in `_verified`): a climb cannot touch them.
    t.outside_tests = tuple(surfaces_mod.failing_outside(options.surfaces, t.result.failing)) if (
        not t.result.passed and not strayed and t.result.failure is Failure.CODE_BUG and not t.result.denied
        and (isolate.has_changes(workspace) if workspace else bool(t.result.changed_paths))
        and t.result.check_tail) else ()


def _owed(s: _Run, t: _Try) -> None:
    """What a pass still owes before it counts: its spec, the neighbour's measurement, a review that read code,
    a plan's blind read."""
    text, store, launcher, the_plan, task = s.text, s.store, s.launcher, s.the_plan, s.task
    attempts, changed, options, workspace = s.attempts, s.changed, s.options, s.workspace
    spec_first, held_to, critic_arm, pinned_start = s.spec_first, s.held_to, s.critic_arm, s.pinned_start
    deciding = s.deciding
    if t.result.passed and spec_first and (owed := specs_mod.owed(the_plan.kind, sorted(
            {*changed, *(isolate.changed(workspace) if workspace else t.result.changed_paths)}))):
        # A spec-first repository takes no build without its spec: the first such pass goes
        # back to the same worker, in its own session, to write it; a second stands as work
        # with one point for the orchestrator, kept on its branch.
        again = any(a.shape.startswith(specs_mod.FIRST_SHAPE) for a in attempts)
        why = specs_mod.first_shape(owed)
        t.result = dataclasses.replace(
            t.result, passed=False, verdict="",
            failure=Failure.SPEC_BUG if again else Failure.INCONCLUSIVE,
            shape="" if again else why,
            summary=f"{why}{' again' if again else ''}: {t.result.summary}")
        if again:
            t.stands = "locks" if options.verify else "worker"
        store.add_event(task["id"], "spec_owed", seq=t.nth, paths=owed[:50], again=again)
    if t.result.passed and held_to and (unmet := evidence_mod.owed(
            store, task["id"], t.nth, t.selection.names,
            sorted({*changed, *(isolate.changed(workspace) if workspace else t.result.changed_paths)}),
            the_plan.kind)):
        # Held to evidence (`locks.evidence`): a pass with no call of the neighbour it owes goes
        # back to the same worker once, in its own session; a second stands as work with one
        # point for the orchestrator, kept on its branch. Never a climb.
        again = any(a.shape.startswith(evidence_mod.SHAPE) for a in attempts)
        why = evidence_mod.shape(unmet)
        t.result = dataclasses.replace(
            t.result, passed=False, verdict="",
            failure=Failure.SPEC_BUG if again else Failure.INCONCLUSIVE,
            shape="" if again else why,
            summary=f"{why}{' again' if again else ''}: {t.result.summary}")
        if again:
            t.stands = "locks" if options.verify else "worker"
        store.add_event(task["id"], "evidence_owed", seq=t.nth, capabilities=[r.capability for r in unmet],
                        again=again)
    if t.result.passed and (the_plan.kind in behavior.REVIEW_KINDS or deciding is not None) \
            and _clean_answer(t.result) and (made := _read_nothing(store, task["id"], t.nth)):
        # A review that reports no finding and whose calls read no code has found nothing because
        # it looked at nothing (`behavior.read_calls`): it goes back to the same worker once, in its
        # own session, to read the change; a second one keeps its shape and climbs as any
        # inconclusive does. Its calls not being logged is no evidence it read nothing (`_read_nothing`).
        again = any(a.shape.startswith(behavior.UNREAD_SHAPE) for a in attempts)
        why = (f"{behavior.UNREAD_SHAPE}: your review reported no finding and none of your {made} calls "
               "read code")
        t.result = dataclasses.replace(
            t.result, passed=False, verdict="", failure=Failure.INCONCLUSIVE, shape=why,
            summary=f"{why}{' (again)' if again else ''}; its answer was held back, not taken as a clean "
                    f"review: {t.result.summary}")
        store.add_event(task["id"], "review_unread", seq=t.nth,
                        **behavior.unread_record("worker", again=again, calls=made))
    t.critic_cost = None
    if t.result.passed and critic_arm == "with" and critique_mod.due(
            t.result.parts, pinned=pinned_start):
        # A plan whose parts a fresh reader could not carry out (`locks.critique`) goes back
        # to the same cell once, in its own session, with what the reader found; its second
        # answer stands whatever the reader says. Never a climb, never a failure.
        again = any(a.shape.startswith(critique_mod.SHAPE) for a in attempts)
        seen = critique_mod.read(launcher, t.spec, text, t.result.parts, t.result.contract, store=store,
                                 task_id=task["id"], nth=t.nth, nth_round=2 if again else 1)
        t.critic_cost = seen.cost_usd
        t.result = dataclasses.replace(t.result, cost_usd=t.result.cost_usd + t.critic_cost)
        if seen.findings and not again:
            why = critique_mod.shape(seen.findings)
            t.result = dataclasses.replace(t.result, passed=False, verdict="", failure=Failure.INCONCLUSIVE,
                                           shape=why, summary=f"{why}: {t.result.summary}")


def _independent(s: _Run, t: _Try) -> None:
    """The independent check of a pass (or its deferral, or the one that ran beside locks' own),
    and the ledger a deciding step settles."""
    text, repo_dir, store, registry, launcher = s.text, s.repo_dir, s.store, s.registry, s.launcher
    the_plan, task, report, say, changed, timing = s.the_plan, s.task, s.report, s.say, s.changed, s.timing
    options, workspace, workdir, instruction = s.options, s.workspace, s.workdir, s.instruction
    verifying, late, deciding, base_commit = s.verifying, s.late, s.deciding, s.base_commit
    baseline, cell = s.baseline, s.cell
    t.review_stop = None
    t.open_blockers = ()
    mark = time.monotonic()
    t.worker_cost = t.result.cost_usd
    if t.result.passed and verifying:
        so_far = list(isolate.changed(workspace)) if workspace else sorted({*changed, *t.result.changed_paths})
        _risk_of_change(the_plan, so_far if (workspace or base_commit) else None, workdir, base_commit)
        needed, rule = risk_mod.verifier_rule(the_plan.risk, cheap=_cheap(cell))
        needed = needed and bool(so_far)
        if not so_far:
            rule = "it changed nothing, so there is nothing to read"
        if needed and baseline is not None and not report.preexisting \
                and (baseline.proof or {}).get("state") == PROOF_FIXED:
            # Its risk is only the heuristic's (words, paths), or a cheap cell's medium change, and locks'
            # check failed at the base and passes now: that proof answers it, and no model reads it again.
            still, proved = risk_mod.verifier_rule(the_plan.risk, cheap=_cheap(cell), proven=True)
            if not still:
                needed, report.proven, rule = False, True, proved
        report.verifier_rule = rule
        sampled = _sampling(store, task, the_plan, cell, options, s.corrections, s.ledger) if needed else None
        if sampled is not None and not sampled.check:
            # Its cell's record earned skip-lot sampling (`locks.trust`): locks' own check read this pass.
            store.add_event(task["id"], "verifier_sampled", seq=t.nth, worker=cell.label, every=sampled.every,
                            level=sampled.level.data(), risk=the_plan.risk.tier, why=sampled.why)
            say(f"locks: #{task['id']} attempt {t.nth} passed; {sampled.why}")
        elif needed and late:
            s.deferred = {"cell": cell, "spec": t.spec, "changed": so_far, "nth": t.nth,
                          "impact": _impact(the_plan, so_far, repo_dir, workdir=workdir, base=base_commit),
                          "index": _index_servers(the_plan, repo_dir, workdir),
                          "rules": [n for n in the_plan.notes if n.get("kind") == notes.CONSTRAINT],
                          "generated": list(report.check_output), "instruction": instruction}
            store.add_event(task["id"], "verifier_deferred", seq=t.nth, risk=the_plan.risk.tier,
                            **({"sampled": sampled.why} if sampled is not None and sampled.why else {}))
            say(f"locks: #{task['id']} attempt {t.nth} passed; its independent check runs after its ending: "
                f"{rule}")
        elif needed:
            store.add_event(task["id"], "stage", seq=t.nth, stage="verifier")
            # The check reads: what it writes in the work it reads is put back (`_read_only`).
            read_from = isolate.snapshot(workspace.path) if workspace is not None else None
            t.result, t.review_stop, s.ledger, s.corrections, t.open_blockers = _independent_check(
                t.result, text=text, kind=the_plan.kind, cell=cell, spec=t.spec, workdir=workdir,
                base=base_commit, changed=so_far, risk=the_plan.risk, ledger=s.ledger,
                corrections=s.corrections, launcher=launcher, store=store, task_id=task["id"], nth=t.nth,
                say=say, outgrew=t.outgrew, registry=registry,
                rules=[n for n in the_plan.notes if n.get("kind") == notes.CONSTRAINT],
                rows=_fixing(options), ahead=_tolerating(t.ahead, report.check_output),
                impact=_impact(the_plan, so_far, repo_dir, workdir=workdir, base=base_commit),
                index=_index_servers(the_plan, repo_dir, workdir), snapshots=workspace is not None,
                sampled=sampled.why if sampled is not None else "", generated=report.check_output,
                instruction=instruction)
            t.ahead = None
            if workspace is not None and read_from is not None:
                _read_only(workspace.path, read_from, store, task["id"], t.nth, say)
    if t.ahead is not None:
        # locks' check failed (or the change needs no check now): what ran beside it is dropped.
        stopped = t.ahead.stop()
        spent = stopped.cost_usd if stopped is not None else 0.0
        t.result = dataclasses.replace(t.result, cost_usd=t.result.cost_usd + spent)
        store.add_event(task["id"], "verifier_dropped", seq=t.nth, cost_usd=round(spent, 4),
                        ran_s=round(t.ahead.beside_s, 2), why="locks' check did not pass")
    t.verifier_s = time.monotonic() - mark
    timing["worker_s"] += t.worker_s
    timing["check_s"] += t.check_s
    timing["verifier_s"] += t.verifier_s
    if t.result.passed and deciding:
        s.settled = ledger_mod.outcome(deciding, t.result.verdicts)
        store.add_event(task["id"], "ledger_decided", seq=t.nth, **s.settled.data())
        if s.settled.stop:
            t.review_stop = stops.Stop("review", s.settled.stop, attempt=t.nth, account=clip(t.result.summary, 2000))


def _record(s: _Run, t: _Try) -> None:
    """Keep the attempt: its row, its events, and its place in the history."""
    store, task, report, say, attempts, changed = s.store, s.task, s.report, s.say, s.attempts, s.changed
    options, project_allowed, cell, turns, session = s.options, s.project_allowed, s.cell, s.turns, s.session
    changed.update(t.result.changed_paths)
    # What checked the work this attempt left: locks' check, or only the worker's own.
    report.check, report.detected = options.verify or "", options.detected
    report.checked = ("locks" if (t.result.passed and options.verify) or t.stands == "locks" else
                      "worker" if (t.result.passed and t.result.evidence.strip()) or t.stands == "worker" else "")
    report.cells.append(cell.label)
    report.served.append(t.result.served_model)
    report.cost_usd += t.result.cost_usd
    # The worker's tool calls reach the store only once the hooks' log is read into it: once
    # here, before anything of this attempt is read from it (its livespec calls, each
    # capability's, whether any call was logged, how it worked). A load that fails leaves the
    # record as it was; it never fails the run.
    with contextlib.suppress(Exception):
        habits.load_events(store)
    # Under the number its worker ran as (and its tool calls are logged under), not the next free
    # row: after an attempt that died the two differ.
    t.seq = store.add_attempt(
        task["id"], seq=t.nth, cell=cell.label, max_turns=turns, passed=int(t.result.passed),
        failure=t.result.failure.value if t.result.failure else None, summary=t.result.summary,
        evidence=kept_evidence(t.result.evidence), cost_usd=t.result.cost_usd,
        input_tokens=t.result.input_tokens, output_tokens=t.result.output_tokens, turns=t.result.turns,
        duration_s=t.result.duration_s, changed_paths=t.result.changed_paths,
        served_model=t.result.served_model or None,
        capabilities=t.selection.names, session_id=session.id or None,
    )
    store.add_event(task["id"], "attempt_finished", seq=t.seq, cell=cell.label, passed=t.result.passed,
                    failure=t.result.failure.value if t.result.failure else None, cost_usd=t.result.cost_usd,
                    turns=t.result.turns, summary=t.result.summary[:500], denied=list(t.result.denied),
                    allow=list(t.result.allow), served_model=t.result.served_model,
                    permission_mode=t.result.permission_mode,
                    **({"project_allowed": list(project_allowed)} if project_allowed else {}),
                    # Whether it went on in an earlier attempt's session; `fresh` says why one due did not.
                    continued=bool(t.spec.resume_session) and not t.result.fresh,
                    **({"fresh": t.result.fresh} if t.result.fresh else {}),
                    changed=list(t.result.changed_paths)[:50],
                    # Whether it used the code index it was handed, and which calls (`locks stats`).
                    **({"livespec_calls": used} if (used := _livespec_calls(
                        store, task["id"], t.nth, t.selection.names)) is not None else {}),
                    # Every capability it was handed, and the calls of its tools (`evidence.calls`).
                    **({"capability_calls": evidence_mod.calls(store, task["id"], t.nth, t.selection.names)}
                       if t.selection.names else {}),
                    # Whether its tool calls reached the log at all: a worker whose hooks did not
                    # run (no plugin where it ran) logs none, and its zeros are not zeros.
                    tools_logged=bool(store.tool_counts(task["id"], t.nth, "")),
                    # How its worker worked, from its own tool calls (`locks.behavior`): observed.
                    **({"behavior": shown} if (shown := behavior.of_attempt(store, task["id"], t.nth)) else {}),
                    # What locks' check said where it failed: shown by `locks show`, the board and
                    # the ending, and handed to the next attempt's brief.
                    **({"check_tail": t.result.check_tail} if t.result.check_tail else {}),
                    # The notes of its brief the worker says it relied on: observed, never a verdict;
                    # a number its brief never carried is left out.
                    # Kept as `[]` when it said none helped, and `notes_unsaid` when its block left the
                    # field out: a brief with notes whose worker said nothing is not "used none".
                    **({"notes_used": [n for n in t.result.notes_used if n in t.briefed_notes]}
                       if t.briefed_notes and t.result.notes_said else {}),
                    **({"notes_unsaid": True} if t.briefed_notes and not t.result.notes_said
                       and not t.result.shape else {}),
                    wall_s=round(t.worker_s, 2), duration_s=round(t.result.duration_s, 2),
                    check_s=round(t.check_s, 2), verifier_s=round(t.verifier_s, 2),
                    input_tokens=t.result.input_tokens, output_tokens=t.result.output_tokens,
                    cache_read_tokens=t.result.cache_read_tokens, cache_write_tokens=t.result.cache_write_tokens,
                    # The attempt's cost holds its independent check's and its plan's blind
                    # reader's (`locks.critique`); each is kept apart here.
                    worker_cost_usd=round(t.worker_cost - (t.critic_cost or 0.0), 4),
                    verifier_cost_usd=round(t.result.cost_usd - t.worker_cost, 4),
                    **({"critique_cost_usd": round(t.critic_cost, 4)} if t.critic_cost is not None else {}),
                    # What the dispatcher's level reads (`locks.capacity`): the API, or the machine, said no.
                    **({"limited": t.result.limited, "retry_after_s": t.result.retry_after_s}
                       if t.result.limited else {}),
                    **({"starved": t.result.starved} if t.result.starved else {}),
                    **({"refused_but_written": list(t.result.overcome)} if t.result.overcome else {}))
    t.attempt = Attempt(cell, turns, t.result.passed, t.result.failure, t.result.summary, t.result.denied,
                        allow=t.result.allow, changed=t.result.changed_paths, evidence=t.result.evidence[-1500:],
                        check_tail=t.result.check_tail,
                        transient=t.result.transient, findings=t.result.findings, network=t.result.network,
                        load=t.result.load, failing=t.result.failing, base_unknown=t.result.base_unknown,
                        shape=t.result.shape, limited=t.result.limited, retry_after_s=t.result.retry_after_s,
                        blockers=t.open_blockers, stands=(bool(t.stands) or t.widened) and t.result.failure in REPLAN,
                        outside=t.outside_tests, not_met=t.result.not_met, number=t.nth)
    attempts.append(t.attempt)
    if t.raced is not None and not t.raced_first:
        # The start's try went on: the rung's, stopped or failed, is recorded after it.
        store.set_move(task["id"], t.seq, "race", f"raced {t.raced.other_cell.label} beside it")
        _record_raced(store, task["id"], t.raced, turns, t.selection.names, report, first=False, ran_as=t.nth + 1)
        if not t.result.passed:
            # Kept in the history before the start's, which goes on: the move is read from
            # the last attempt, and the rung's (only the environment stopped it) is not it.
            attempts.insert(len(attempts) - 1, _raced_attempt(t.raced, turns))
    s.subject = t.result.commit or s.subject
    if t.result.report is not None:
        store.add_event(task["id"], "report", seq=t.seq, passed=t.result.passed, report=t.result.report)
    say(f"locks: #{task['id']} attempt {t.seq} " + ("passed" if t.result.passed else
        f"ended {(t.result.failure or Failure.INCONCLUSIVE).value}: {clip(t.result.summary, 160)}"))


def _conclude(s: _Run, t: _Try) -> bool:
    """End the run on a stop the check set or on a pass. True when the run is over."""
    repo_dir, store, the_plan, task, key, report = s.repo_dir, s.store, s.the_plan, s.task, s.key, s.report
    history, attempts, changed, workspace, workdir = s.history, s.attempts, s.changed, s.workspace, s.workdir
    reach, role_name, base_commit, cell = s.reach, s.role_name, s.base_commit, s.cell
    if t.review_stop is not None:
        report.stop = t.review_stop
        report.status, report.summary = "blocked", t.review_stop.reason
        return True
    if t.result.passed:
        report.status, report.final_cell, report.summary = "done", cell.label, t.result.summary
        if t.result.denied:
            # A refusal that changed nothing: the work passed its check, so it is said, not a stop.
            report.warnings.append(refusal_warning(t.result.denied, t.result.allow))
        report.learned, report.parts, report.contract = t.result.learned, t.result.parts, t.result.contract
        report.criteria = t.result.criteria
        if t.result.constraints:
            # A constraint is kept only when a check failed on this task before it passed: a
            # rule nothing showed is a fact, kept as one.
            if any(not a.passed or a.blockers for a in [*history, *attempts[:-1]]):
                report.constraints = t.result.constraints
            else:
                report.learned = (*report.learned, *t.result.constraints)
        for adapter, status in the_plan.active:
            report.impact += adapter.assess(t.result.changed_paths, repo_dir, status)
        # What git says the work changed, as the independent check is given it: a result's own
        # list is the worker's launch's and may hold less.
        wrote = list(isolate.changed(workspace)) if workspace else sorted({*changed, *t.result.changed_paths})
        report.impact += _links(the_plan, wrote, workdir, base_commit)
        if any(not a.passed and not a.raced for a in attempts) or store.task_has_failed_fix(task["id"]):
            # A pass after failures, in this run or an earlier one (a resume that started
            # fresh passes on its first attempt here): the problem they opened is solved. A race's
            # other try is no failure of the work: a pass beside it opens no problem (`doctor`:
            # `problem-opened-by-a-race`).
            _remember(store, task, key, t.attempt, "worked", t.result, kind=the_plan.kind,
                      role=role_name)
        _solve_matched(store, task, key, cell, t.result)
        if t.result.orientation:
            cells.record_orientation(store, task["id"], t.result.orientation, role=role_name,
                                     areas=cells.of_paths(t.result.changed_paths) or reach)
        return True
    return False


def _move(s: _Run, t: _Try) -> bool:
    """After a failure: remember it, decide the next move (`decide`) and end the run when there is none.
    True when the run is over."""
    store, the_plan, task, key, report, history = s.store, s.the_plan, s.task, s.key, s.report, s.history
    attempts, options, writes, declared_read_only = s.attempts, s.options, s.writes, s.declared_read_only
    workdir, role_name, cell, turns, session = s.workdir, s.role_name, s.cell, s.turns, s.session
    if t.result.failure in _MEMORABLE and t.result.summary:
        _remember(store, task, key, t.attempt, "failed", t.result, kind=the_plan.kind,
                  role=role_name)
    reading = not writes or (declared_read_only and not any(a.changed for a in attempts))
    s.decision = decide(the_plan.ladder, attempts, allow_approval=options.allow_approval, reading=reading,
                        several=_several(the_plan, options, task, attempts),
                        skips=_skips(store, key, the_plan.kind),
                        earlier=[dataclasses.replace(a, not_met=a.not_met or launch.unmet_ids(a.summary))
                                 for a in history],
                        turns_floor=turns_for(the_plan.kind))
    s.resume, s.fresh = _continues(s.decision, session)
    if s.decision.continues and not waited(t.attempt) \
            and sum(not waited(a) for a in attempts) >= options.max_attempts:
        # The ceiling ends the run before the move could run: it was never taken, so no `moved`
        # event, no move on the attempt and no line in the report claim it; the stop says what
        # would have come next (`next_move`).
        report.stop = _ceiling_stop(store, task["id"], options, the_plan, attempts, history, s.decision, t.seq)
        report.status = {"review": "blocked", "turns": "replan"}.get(report.stop.cause, "failed")
        report.summary = report.stop.reason
        return True
    store.set_move(task["id"], t.seq, s.decision.move.value, s.decision.reason)
    to = s.decision.cell.label if s.decision.cell and s.decision.continues else None
    report.moves.append(f"{s.decision.move.value}" + (f" to {to}" if to else "") + f": {s.decision.reason}")
    report.decisions.append(s.decision)
    store.add_event(task["id"], "moved", seq=t.seq, move=s.decision.move.value, reason=s.decision.reason,
                    next_cell=s.decision.cell.label if s.decision.cell else None,
                    from_cell=cell.label, to_cell=to, axis=s.decision.axis,
                    trigger=(t.result.failure or Failure.INCONCLUSIVE).value,
                    because=list(s.decision.because), skipped=list(s.decision.skipped),
                    **({"standard": s.decision.standard} if s.decision.standard else {}),
                    turns_from=turns, turns_to=s.decision.max_turns if s.decision.continues else None,
                    spent_usd=round(report.cost_usd, 4),
                    **(_continuation(s.decision, s.resume, s.fresh) if s.decision.continues else {}),
                    **({"wait_s": s.decision.wait_s, "network": t.attempt.network} if t.attempt.network else {}),
                    **({"wait_s": s.decision.wait_s, "load": t.attempt.load} if t.attempt.load else {}))
    if not s.decision.continues:
        # The worker's own account goes with the reason: "the task is
        # wrong" is only actionable next to what it found wrong.
        report.status = _FINAL_STATUS[s.decision.move]
        report.summary = f"{s.decision.reason}. The last worker's own account: {t.result.summary}" if (
            t.result.summary) else s.decision.reason
        report.stop = stops.Stop(
            _cause(s.decision, t.attempt), s.decision.reason, denied=t.attempt.denied, allow=t.attempt.allow,
            attempt=t.seq,
            next_cell=s.decision.cell.label if s.decision.cell else None,
            account=clip(findings_mod.text(t.attempt.blockers) if s.decision.move is Move.REVIEW
                         else t.result.summary, 2000),
            extra=({"checked": report.checked} if s.decision.move is Move.DECIDE
                   else _limit_extra(store, t.attempt) if _cause(s.decision, t.attempt) == "limit"
                   else stops.turns_extra(t.attempt.max_turns, turns_for(the_plan.kind))
                   if _cause(s.decision, t.attempt) == "turns" else {})
            | ({"widen": widen} if _cause(s.decision, t.attempt) in ("spec", "decision")
               and (widen := list(dict.fromkeys([
                   *(p for p in t.outside_tests if _existing(workdir, p)),
                   *_widen(store, task["id"], options.surfaces, t.result, workdir)]))[:WIDEN_MAX]) else {}))
        return True
    return False


def _next_try(s: _Run, t: _Try) -> None:
    """Prepare the next attempt after a move that goes on: what carries over or is set aside, the wait, the cell."""
    store, task, say, timing, options, workspace = s.store, s.task, s.say, s.timing, s.options, s.workspace
    decision, aside, joined = s.decision, s.aside, s.joined
    if decision.move is Move.NEXT_MODEL and workspace is not None and carries_work(t.attempt):
        # Work locks' own check failed on is work, not a lost bet: the next model starts on it
        # instead of rebuilding it from the base (issue #124). A wrong approach, a repeated
        # answer or an independent check's blockers still start fresh.
        aside.append(f"Attempt {t.seq} ({s.cell.label}) left its changes in this worktree and locks' check "
                     "failed on them. Start from them: fix what the check shows, and undo only what is "
                     "wrong; do not rebuild what is right.")
        store.add_event(task["id"], "work_carried", seq=t.seq, to=decision.cell.label if decision.cell else "")
    elif decision.move is Move.NEXT_MODEL and workspace is not None:
        # A new model starts from the base, not the bet that lost; what the
        # last one did is kept on a ref, and the brief says both.
        ref = isolate.set_aside(workspace, t.seq)
        isolate.reset(workspace)
        if joined and joined["merged"]:
            # The base is where the parts began: the ones that joined cleanly are joined again.
            isolate.join(workspace, joined["merged"], message=_join_message(task["id"], options))
        if ref:
            aside.append(f"Before this attempt the worktree was reset to the base commit {workspace.base[:12]}"
                         f": attempt {t.seq}'s changes ({s.cell.label}) are not in it. They are kept: "
                         f"`git diff {workspace.base[:12]} {ref}` shows them. Take what is right from them, "
                         "not their approach. This reset is locks' own move to a new model, not a "
                         "problem with the task: never report it as a spec or architecture point.")
    if decision.wait_s:
        mark = time.monotonic()
        _pause(store, task["id"], decision.wait_s, say,
               f"the network dropped ({t.attempt.network}); trying {decision.cell.label} again"
               if t.attempt.network else
               f"the check's tests timed out under load ({t.attempt.load}); trying {decision.cell.label} again")
        timing["wait_s"] += time.monotonic() - mark
    s.cell, s.turns = decision.cell, decision.max_turns


def _close(s: _Run) -> None:
    """What ends a run however it ended: the holds released, the worktree closed, the task's status and
    `finished` event written, and what follows the ending started."""
    # A second terminate must not abort the close-out half way.
    terminate = None
    with contextlib.suppress(ValueError):  # signals can be set from the main thread only
        terminate = signal.signal(signal.SIGTERM, signal.SIG_IGN)
    s.held.close()
    _close_worktree(s)
    status = _end_task(s)
    _after(s, status, terminate)


def _close_worktree(s: _Run) -> None:
    """The worktree's end: stacks stopped, the work committed and kept as its status asks."""
    store, task, report, attempts, workspace = s.store, s.task, s.report, s.attempts, s.workspace
    resumed, subject = s.resumed, s.subject
    if workspace is not None:
        report.isolated = True
        try:
            if stopped := isolate.stop_stacks(workspace.path):
                store.add_event(task["id"], "stacks_stopped", projects=stopped)
            report.changed = list(isolate.changed(workspace))
            # Work that outgrew its turns is kept too: the task was not wrong, only big. A
            # cancel stops the work, never throws it away: what it changed stays on its branch.
            # Nor does a resume that ends short drop what an earlier run of it kept.
            outgrew = report.stop is not None and report.stop.cause in ("turns", "split")
            report.branch = isolate.finish(
                workspace, keep=report.status in KEEPS_WORK or outgrew or report.status == "cancelled" or resumed,
                message=isolate.message(task["id"], title=commit_title(task), subject=subject,
                                        summary=attempts[-1].summary if attempts else "",
                                        status="done" if report.status == "done" else report.status,
                                        check_output=len([p for p in report.check_output if p in report.changed])),
            )
            if report.branch:
                with contextlib.suppress(isolate.IsolationError):
                    report.commit = isolate.head(workspace.repo_dir, report.branch)
            if report.branch and report.status == "done":
                # The fix that worked is anchored to the commit a person can check.
                store.set_fix_commit(task["id"], isolate.head(workspace.repo_dir, report.branch))
        except Exception as exc:  # the final status and the `finished` event are written whatever this does
            if report.stop is None:
                report.stop = stops.Stop("environment", f"closing its worktree failed: {exc}"[:500],
                                         attempt=len(attempts) or None)
                report.summary = report.summary or report.stop.reason
                report.status = "blocked"


def _end_task(s: _Run) -> str:
    """The task's final status, its lane, its size and its `finished` event, and the message that reports it."""
    repo_dir, store, the_plan, task, key, report = s.repo_dir, s.store, s.the_plan, s.task, s.key, s.report
    clock, gaps, extended, attempts, changed = s.clock, s.gaps, s.extended, s.attempts, s.changed
    timing, options, workspace, writes, verifying = s.timing, s.options, s.workspace, s.writes, s.verifying
    settled = s.settled
    status = report.status if report.status != "running" else "failed"
    if status != "done" and report.stop is None:
        # Nothing above ended it: an error escaped the loop, and locks, not the work, failed.
        error = sys.exc_info()[1]
        report.stop = stops.Stop("crashed", f"locks itself failed mid-run: {type(error).__name__}: {error}"[:500]
                                 if error else "it ended without a verdict", attempt=len(attempts) or None)
        report.summary = report.summary or report.stop.reason
    store.update_task(task["id"], status=status, final_cell=report.final_cell, result=report.summary,
                      pid=None, current_cell=None)
    if status == "done":
        # Its earlier copies that stopped waited on this work; it is done.
        report.superseded = stops.supersede(store, store.get_task(task["id"]))
        # A resumed task that had paused its lane passed: the queue behind it goes on.
        if store.release_lane(key, task["id"]) or report.superseded:
            dispatch.reopened(task, os.environ)
    # A person's cancel is their call on this task, not a broken state the
    # next one would start on: the queue behind it goes on.
    by_a_person = report.stop is not None and report.stop.cause == "cancelled" and report.stop.who == "you"
    # An investigator's stop is no broken state of the project: the person's queue goes on.
    reading_for_init = '"investigation"' in (store.get_task(task["id"]).get("options") or "")
    if status != "done" and store.get_task(task["id"])["dispatched"] and not by_a_person and not reading_for_init:
        store.pause_lane(key, f"task #{task['id']} ended {status}: {clip(report.summary, 200, one_line=True)}")
    if workspace is None:
        report.changed = sorted(changed)
        report.in_place = _changed_places(repo_dir, report.changed)
    if status == "done":
        # A security problem the worker named is an alert of its own, never only a note among others.
        report.alerts = notes.security_alerts(report.learned, attempts[-1].findings if attempts else ())
    size = _realized(store, task["id"], report, workspace, time.monotonic() - clock)
    drifted = specs_mod.drift(workspace.repo_dir if workspace else repo_dir) \
        if status == "done" and writes and report.changed and config.enabled("specs", os.environ) else None
    if status == "done":
        report.impact += extensions_mod.offers(extended)
    if drifted is not None:
        # The report a `locks run` prints is its ending: it offers the catch-up as the hooks' ending does.
        report.impact += [line.strip() for line in specs_mod.ending_lines(
            task, report.changed, drifted.data(),
            after=f"run:{task['workflow_run']}" if task.get("workflow_run") else f"task:{task['id']}")]
    store.add_event(task["id"], "finished", status=status, final_cell=report.final_cell,
                    cost_usd=round(report.cost_usd, 4), branch=report.branch, impact=report.impact,
                    tip=_tip(workspace, report.branch), base=workspace.base if workspace else None,
                    commit=report.commit, checked=report.checked, isolated=report.isolated,
                    **({"in_place": report.in_place} if report.in_place else {}), alerts=report.alerts,
                    **({"warnings": report.warnings} if report.warnings else {}),
                    **({"rebuilt": report.rebuilt} if report.rebuilt else {}),
                    **({"specs": drifted.data()} if drifted else {}),
                    changed=report.changed[:CHANGED_KEPT], changed_n=len(report.changed),
                    stop=report.stop.data() if report.stop else None,
                    risk=the_plan.risk.data(), points=the_plan.points.points, realized=size.points,
                    realized_why=list(size.reasons),
                    findings=list(attempts[-1].findings)[:30] if status == "done" and attempts else [],
                    wall_s=round(time.monotonic() - clock, 2), attempts=len(attempts),
                    at=round(time.time(), 3), **gaps,
                    **({"suspended_s": asleep} if (asleep := suspend.suspended()) is not None else {}),
                    **{k: round(v, 2) for k, v in timing.items()},
                    **({"ledger": settled.data()} if settled else {}),
                    **({"verdict": verdict_card(store, task["id"], report, options, verifying)}
                       if status == "done" else {}),
                    # Done with locks' check still failing as at the base: apart from a done that passed.
                    **({"check_state": report.check_state} if report.check_state else {}),
                    **({"parts": list(report.parts), "contract": report.contract}
                       if status == "done" and report.parts else {}))
    store.add_message(task["id"], "worker", report.text())
    return status


def _after(s: _Run, status: str, terminate: Any) -> None:
    """What follows the ending: the next step, then the notes, the engram and the late check, detached or not."""
    text, repo_dir, store, registry, launcher = s.text, s.repo_dir, s.store, s.registry, s.launcher
    the_plan, task, key, report, say, notes_ask = s.the_plan, s.task, s.key, s.report, s.say, s.notes_ask
    options, workspace, base_commit, deferred = s.options, s.workspace, s.base_commit, s.deferred
    # The next step, and the work queued after this one, start here, from the engine:
    # no session relays them. Advancing never fails the run that just ended, and never silently.
    try:
        workflows.advance(store, store.get_task(task["id"]), os.environ)
    except Exception as exc:
        store.add_event(task["id"], "workflow_error", error=str(exc)[:300])
        say(f"locks: #{task['id']} could not start the work that waits on it: {exc}")
    if terminate is not None:
        # The close-out is done: what is started from here (the detached after-ending) must not
        # inherit an ignored SIGTERM, and a terminate may stop the rest as it did.
        with contextlib.suppress(ValueError):
            signal.signal(signal.SIGTERM, terminate)
    # What follows the ending, after its ending and the next step are out: filing what it
    # learned (a model call, about 5 s at the median) and the late independent check. No
    # session and no step waits on either; with `detach_after` the command does not either.
    late_check = deferred if status == "done" and deferred is not None and report.branch and report.commit \
        else None
    if late_check is not None:
        report.late_check = True

    checkout = workspace.repo_dir if workspace else repo_dir
    filing = status == "done" and options.keep_learned and config.enabled("notes", os.environ, options.notes)
    _after_ending(store, detach=options.detach_after, task=task, key=key, report=report, plan=the_plan,
                  checkout=checkout, commit=isolate.head(workspace.repo_dir, report.branch)
                  if workspace and report.branch and filing and report.learned else None,
                  notes=filing, engram=status == "done" and options.keep_learned
                  and config.enabled("engram_write", os.environ),
                  notes_ask=notes_ask, late_check=late_check, text=text, base=base_commit,
                  launcher=launcher, registry=registry, say=say)


#: A task the plan sizes at this many points or more is several workers' work: out of turns,
#: it is split (`locks split`) instead of given more (`escalate.decide`'s `several`).
SPLIT_POINTS = 8


#: An attempt that ran out of turns having changed this many files or more showed itself
#: several pieces, whatever the plan sized it (#200: features of 100+ turns climbed to
#: opus/xhigh, where a third of them passed, instead of being split).
SPLIT_FILES = 8


def _several(the_plan: Plan, options: Options, task: Mapping[str, Any],
             attempts: Sequence[Attempt] = ()) -> str:
    """Why this task is several workers' work, or "": a build the plan sized at `SPLIT_POINTS`
    or more, or whose last attempt ran out of turns having changed `SPLIT_FILES` files or more,
    that the session did not send `--whole`, outside a workflow run (a step's parts are its
    plan's) and never a reading kind."""
    if (options.whole or task.get("workflow_run") or the_plan.kind in READ_ONLY_KINDS or options.parts
            or options.integrate or options.ledger):
        return ""
    if the_plan.points.points >= SPLIT_POINTS:
        return f"{the_plan.points.points} points: " + ", ".join(the_plan.points.reasons[:3])
    last = attempts[-1] if attempts else None
    if last and last.failure is Failure.TURNS_EXHAUSTED and len(last.changed) >= SPLIT_FILES:
        return f"its attempt changed {len(last.changed)} files before it ran out of turns"
    return ""


def _limit_extra(store: Store, attempt: Attempt) -> dict[str, Any]:
    """A stop for the account's usage limit: when the limit resets, when the message named it,
    kept on the stop for the resume after it and on the store's meta for the dispatcher."""
    if attempt.retry_after_s is None:
        return {}
    at = (datetime.now(UTC) + timedelta(seconds=float(attempt.retry_after_s))).isoformat(timespec="seconds")
    with contextlib.suppress(sqlite3.Error):
        if (store.meta(stops.LIMIT_META) or "") < at:
            store.set_meta(stops.LIMIT_META, at)
    return {"resets_at": at}


def _blocked_cause(decision: Decision, attempt: Attempt) -> str:
    """What blocked the run, from the failure that led to it."""
    if attempt.failure is Failure.PERMISSION or attempt.denied:
        return "permission"
    if attempt.limited == "usage" and attempt.failure is Failure.ENVIRONMENT:
        return "limit"
    if attempt.base_unknown:
        return "base_unknown"
    if decision.stuck:
        return "same_failures"
    if attempt.network:
        return "network"
    return "load" if attempt.load else "environment"


def _ceiling_stop(store: Store, task_id: int, options: Options, the_plan: Plan, attempts: Sequence[Attempt],
                  history: Sequence[Attempt], decision: Decision, seq: int) -> stops.Stop:
    """The stop of a run whose attempts ceiling was met while its last decision would have gone on. The
    independent check's blockers when they are all that failed it (a `review` stop); a last attempt that ran
    out of turns is a `turns` stop (the raise it called for never ran, and a resume goes on with the next
    step of `stops.resume_turns`, never the starved cap); else the attempts, with the rungs not yet tried."""
    last = attempts[-1]
    would = {"next_move": decision.move.value, "would_be": decision.reason}
    if last.blockers:
        # The work passed its own check; only the independent check's blockers stand.
        return stops.Stop("review", review_reason(last, f"the limit of {options.max_attempts} attempts"),
                          attempt=seq, account=findings_mod.text(last.blockers)[:2000], extra=would)
    if last.failure is Failure.TURNS_EXHAUSTED:
        floor = turns_for(the_plan.kind)
        return stops.Stop(
            "turns", stops.ceiling_turns_reason(last.max_turns, decision.max_turns, options.max_attempts, floor),
            attempt=seq, account=clip(last.summary, 2000), extra=stops.turns_extra(last.max_turns, floor) | would)
    why, kept = stops.attempts_reason(
        len(store.attempts(task_id)) - stops.lost_tries(store, task_id), task_id,
        [c.label for c in the_plan.ladder], [a.cell.label for a in [*history, *attempts]], options.max_attempts)
    return stops.Stop("attempts", why, attempt=seq, extra=kept | would)


def _cause(decision: Decision, attempt: Attempt) -> str:
    """What ended the run, from the move and the failure that led to it."""
    if decision.move is Move.BLOCKED:
        return _blocked_cause(decision, attempt)
    if decision.move is Move.NEEDS_APPROVAL:
        return "approval"
    if decision.move is Move.CONVERGED:
        return "converged"
    if decision.move is Move.REVIEW:
        return "review"
    if decision.move is Move.DECIDE:
        return "decision"
    if decision.move is Move.REPLAN:
        if attempt.failure in (Failure.SPEC_BUG, Failure.ARCHITECTURE_BUG):
            return "spec"
        if decision.split:
            return "split"
        return "turns" if attempt.failure is Failure.TURNS_EXHAUSTED else "ladder"
    return "exhausted"


def _check_cancel(store: Store, task_id: int) -> None:
    if store.cancel_requested(task_id):
        raise Cancelled


#: What waits between tries; a test replaces it.
_sleep = time.sleep


def _pause(store: Store, task_id: int, seconds: int, say: Callable[[str], None], why: str) -> None:
    """Wait before the next try, said once, and stop at once for a cancel: a wait
    that says nothing reads as a run that hung."""
    say(f"locks: #{task_id} {why} in {seconds}s")
    store.add_event(task_id, "waiting", reason=why, seconds=seconds)
    left = float(seconds)
    while left > 0:
        _check_cancel(store, task_id)
        _sleep(min(left, 2.0))
        left -= 2.0
    _check_cancel(store, task_id)


def _waits(store: Store, task_id: int, who: str, say: Callable[[str], None]) -> None:
    """Said once, when a run finds its checkout taken: a wait that says nothing
    reads as a run that hung."""
    say(f"locks: #{task_id} waits: {who} is working in this checkout without a worktree; to work beside it, "
        "run it in its own worktree (without --no-isolate) — a wait is not a hang, do not cancel it for one")
    store.add_event(task_id, "waiting", reason=f"{who} is working in this checkout")


def _cancelled(store: Store, task_id: int, attempt: int | None) -> stops.Stop:
    """A cancel a person asked for says how they asked; a SIGTERM nobody asked
    locks for (a closed terminal, a killed process) says that instead."""
    if store.cancel_requested(task_id):
        asked = store.last_event(task_id, "cancel_requested")
        via = str(((asked or {}).get("data") or {}).get("via") or "cli")
        how = stops.CANCEL_VIA.get(via, via)
        return stops.Stop("cancelled", f"you cancelled it {how} before it finished", by="you", attempt=attempt,
                          extra={"via": via})
    return stops.Stop("signal", "a SIGTERM that did not come from `locks cancel` or the UI stopped it "
                      "(a closed terminal, or the process was killed)", attempt=attempt)


def _later_notes(store: Store, key: str | None, the_plan: Plan, changed: Sequence[str],
                 repo_dir: Path | None = None, base: str | None = None) -> list[str]:
    """The lines of the notes anchored to files the work changed that its first brief did not
    carry (or left out on trial). Never fails a run."""
    if not key or not changed or not config.enabled("notes", os.environ):
        return []
    try:
        found = notes.anchored_to(store, key, changed,
                                  skip=[*(int(n["id"]) for n in the_plan.notes), *the_plan.withheld],
                                  repo_dir=repo_dir, base=base)
    except sqlite3.Error:
        return []
    return notes.brief_lines(found) if found else []


def _livespec_calls(store: Store, task_id: int, nth: int, handed: Sequence[str]) -> dict[str, int] | None:
    """The livespec tools an attempt's worker called, by name and count: {} when it was handed livespec and
    called nothing, None when it was not handed it. The hooks' log is read into the store first, since a
    worker's calls are there only once it is. Never fails a run."""
    if "livespec" not in handed:
        return None
    with contextlib.suppress(OSError):
        habits.load_events(store)
    return store.tool_counts(task_id, nth, "mcp__livespec__")


