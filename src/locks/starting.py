"""Where a writing task starts on its ladder and whether its first try is raced: the rung the record of
this repository and kind supports, the second launch beside the first, the attempt that lost the
race and how it is kept, and the check on the winner. Deterministic around the two workers the loop
launches."""
from __future__ import annotations

import dataclasses
import os
from collections.abc import Sequence
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor
from concurrent.futures import wait as wait_for
from dataclasses import dataclass
from pathlib import Path

from locks import config, isolate, launch, models, racing, standards
from locks.checking import Baseline, _verified
from locks.escalate import Attempt, Failure, Skip
from locks.matrix import READ_ONLY_KINDS, Cell
from locks.reporting import Launcher, Options, Report, _launch
from locks.store import Store, home
from locks.text import clip
from locks.verifying import kept_evidence

#: How many finished tasks of a kind it takes before history moves the start.
MIN_REPO_SAMPLES = 3
MIN_GLOBAL_SAMPLES = 5


#: Reading kinds a high complexity does not raise: their first rung is measured as enough. None now:
#: a plan's first rung is sonnet/high (`bench/speed/plans.py`), and the one it rises to is opus/high,
#: which drew the same parts as opus/xhigh and opus/max (`bench/speed/plan.py`).
UNRAISED_KINDS: frozenset[str] = frozenset()


def choose_start(
    ladder: Sequence[Cell],
    complexity: str,
    repo_landings: Sequence[str],
    global_landings: Sequence[str],
    *,
    writes: bool = False,
    kind: str | None = None,
) -> tuple[Cell, list[str]]:
    """The cell the first attempt runs at, and why.

    History only ever *raises* the start. A kind that always climbs two rungs up
    in this repository starts there and skips two failed attempts; a kind that
    passes where it starts (a landing of "", `Store.landings`) is no reason to
    start higher, wherever it started. A high complexity raises a reading kind's
    start one rung, never a writing kind's: a build classified high passed as often
    at its ladder's first cell, five times sooner (`bench/speed/versus.py`). A plan classified
    high rises from sonnet/high to opus/high (`UNRAISED_KINDS` holds the kinds that would not).
    """
    index, reasons = 0, []
    if complexity == "high" and len(ladder) > 1 and not writes and kind not in UNRAISED_KINDS:
        index = 1
        reasons.append("classified as high complexity: one rung up")
    samples, where = (repo_landings, "this repository") if len(repo_landings) >= MIN_REPO_SAMPLES else (
        global_landings, "all repositories")
    if len(samples) >= (MIN_REPO_SAMPLES if where == "this repository" else MIN_GLOBAL_SAMPLES):
        positions = sorted(_index_of(ladder, Cell.parse(label)) if label else 0 for label in samples)
        learned = positions[(len(positions) - 1) // 2]
        if learned > index:
            index = learned
            reasons.append(f"in {where}, half of the last {len(samples)} tasks of this kind "
                           f"had to climb to {ladder[learned].label} or above")
    if not reasons:
        reasons.append("the ladder's first cell")
    return ladder[index], reasons


def _index_of(ladder: Sequence[Cell], cell: Cell) -> int:
    if cell in ladder:
        return ladder.index(cell)
    key = cell.sort_key()
    below = [i for i, c in enumerate(ladder) if c.sort_key() <= key]
    return below[-1] if below else 0


#: A start whose first tries passed less often than this here, over at least `RACE_SAMPLES`
#: of them, races the next rung on its first try (`race_cell`).
RACE_BELOW = 0.5
RACE_SAMPLES = 4


def race_cell(store: Store, key: str | None, kind: str, ladder: Sequence[Cell], start: Cell,
              options: Options) -> tuple[Cell | None, str]:
    """The rung a task's first try races beside its start, and why; (None, "") when it does
    not race. A climb after a first try that failed is a whole attempt more of waiting: where
    the start's first tries pass less than `RACE_BELOW` of the time in this repository, the
    next rung that needs no approval runs at the same time, each in its own worktree, and
    the first that passes its check is kept (the other is stopped). Money is no brake, so the
    second worker is the price of the time. Never a pinned start, a reading kind, a step that
    decides a ledger, joins parts or plans them, work in the person's checkout, or with
    `race` off. Racing judges itself (`racing.judge`): where its record says it rarely
    paid here, the start does not race, the climb goes deep instead, and the reason says
    so beside no rung."""
    if (not key or options.start is not None or kind in READ_ONLY_KINDS or not options.isolate
            or options.launch_dir or options.ledger or options.integrate or options.parts
            or not config.enabled("race", os.environ)):
        return None, ""
    after = list(ladder)[_index_of(ladder, start) + 1:]
    rung = next((c for c in after if not c.needs_approval), None)
    if rung is None:
        return None, ""
    mine = [t for t in standards.ended(store, repo=key) if t.kind == kind]
    window = mine[-standards.WINDOW:]
    passed, tried = standards.rates(window).get(start.label, [0, 0])
    if tried < RACE_SAMPLES or passed / tried >= RACE_BELOW:
        return None, ""
    outgrew, failed = _outgrew(window, start.label)
    if failed and outgrew * 2 >= failed:
        # Out of turns is room, never the cell: a rung beside it outgrows the same turns.
        return None, (f"its first try does not race {start.label} against {rung.label}, though {passed} of {tried} "
                      f"first tries at {start.label} passed here: {outgrew} of the {failed} that failed ran out of "
                      "turns, which another cell does not fix; work this size passes in smaller tasks or with more "
                      "turns")
    record = racing.judge(window, mine)
    if not record.pays:
        return None, (f"its first try does not race {start.label} against {rung.label}, though {passed} of {tried} "
                      f"first tries at {start.label} passed here: {record.why}")
    return rung, (f"its first try races {start.label} against {rung.label}: {passed} of {tried} first tries at "
                  f"{start.label} passed here; the first to pass its check is kept, the other stopped"
                  + (f" ({record.why})" if record.races else ""))


def _outgrew(tasks: Sequence[standards.Ended], label: str) -> tuple[int, int]:
    """Of the tasks whose first try ran on `label` and failed, how many ran out of turns on it,
    and how many failed: a race gives the try another cell, never more room."""
    outgrew = failed = 0
    for task in tasks:
        first = standards.samples(task.attempts) if not task.pinned else []
        if not first or first[0][0] != label or first[0][1]:
            continue
        failed += 1
        outgrew += any(a.get("failure") == Failure.TURNS_EXHAUSTED.value and a.get("cell") == label
                       for a in task.attempts)
    return outgrew, failed


@dataclass
class Raced:
    """What a race's first try came to: the try that goes on (the one that passed, else the
    higher rung's, unless only the environment stopped it) and the one recorded beside it."""

    result: launch.WorkerResult
    cell: Cell
    spec: launch.LaunchSpec
    other: launch.WorkerResult
    other_cell: Cell
    #: The kept try's check already ran, in the worktree its work came from.
    checked: bool


def _skips(store: Store, key: str | None, kind: str) -> dict[tuple[str, str], Skip]:
    """The standards' skips in force for this kind here, as `escalate.decide` takes them."""
    return {pair: Skip(s["onto"], s["change"], s["because"])
            for pair, s in standards.active_skips(store, key, kind).items()}


#: The move a race's stopped try is kept with: it says nothing of its cell (`standards.samples`).
RACED_OUT = racing.RACED_OUT


def _record_raced(store: Store, task_id: int, raced: Raced, turns: int, capabilities: Sequence[str],
                  report: Report, *, first: bool, ran_as: int) -> int:
    """Keep the try a race did not go on with, as an attempt of its own: its cost, its cell
    and what it said. When it is the start's (`first`), the rung's that goes on follows it as
    a new start (`race`); a try stopped because the other passed first teaches no cell."""
    o = raced.other
    stopped = o.summary.startswith("stopped:")
    seq = store.add_attempt(
        task_id, seq=ran_as, cell=raced.other_cell.label, max_turns=turns, passed=0,
        failure=(o.failure or Failure.INCONCLUSIVE).value, summary=o.summary, evidence=kept_evidence(o.evidence),
        cost_usd=o.cost_usd, input_tokens=o.input_tokens, output_tokens=o.output_tokens, turns=o.turns,
        duration_s=o.duration_s, changed_paths=o.changed_paths, served_model=o.served_model or None,
        capabilities=capabilities)
    store.add_event(task_id, "attempt_finished", seq=seq, cell=raced.other_cell.label, passed=False,
                    failure=(o.failure or Failure.INCONCLUSIVE).value, cost_usd=o.cost_usd, turns=o.turns,
                    summary=o.summary[:500], raced=True, stopped=stopped, wall_s=round(o.duration_s, 2),
                    input_tokens=o.input_tokens, output_tokens=o.output_tokens,
                    cache_read_tokens=o.cache_read_tokens, cache_write_tokens=o.cache_write_tokens,
                    worker_cost_usd=round(o.cost_usd, 4), served_model=o.served_model,
                    **({"check_tail": o.check_tail} if o.check_tail else {}))
    if stopped:
        store.set_move(task_id, seq, RACED_OUT, "the other try passed its check first")
    elif first:
        store.set_move(task_id, seq, "race", f"raced {raced.cell.label} beside it")
    else:
        # Neither passed and the start's went on: the start's row takes the next move, so the race
        # is marked here, where nothing overwrites it (`racing.outcome`, `standards.samples`).
        store.set_move(task_id, seq, racing.RACED_BESIDE, f"raced beside {raced.cell.label}, which went on")
    report.cells.append(raced.other_cell.label)
    report.served.append(o.served_model)
    report.cost_usd += o.cost_usd
    return seq


def _raced_attempt(raced: Raced, turns: int) -> Attempt:
    o = raced.other
    return Attempt(raced.other_cell, turns, False, o.failure or Failure.INCONCLUSIVE, o.summary, o.denied,
                   allow=o.allow, changed=o.changed_paths, evidence=o.evidence[-1500:], transient=o.transient,
                   findings=o.findings, failing=o.failing, base_unknown=o.base_unknown,
                   check_tail=o.check_tail, raced=o.summary.startswith("stopped:"))


def _race(launcher: Launcher, spec: launch.LaunchSpec, start: Cell, rung: Cell, workspace: isolate.Workspace,
          verify: str | None, baseline: Baseline | None = None) -> Raced | None:
    """Run the start and the rung side by side, each in its own worktree, each checked in it:
    the first that passes is kept and the other stopped. The task's worktree ends holding the
    kept try's work. None when the second worktree cannot be made: the try runs alone."""
    try:
        lane = isolate.race_lane(workspace, home())
    except (isolate.IsolationError, OSError):
        return None
    there = str(lane.path)
    second = dataclasses.replace(
        spec, cell=rung, model_id=models.pinned(rung.model),
        launch_dir=lane.path, prompt=spec.prompt.replace(str(workspace.path), there),
        env={**spec.env, "LOCKS_WORKER_ATTEMPT": spec.env.get("LOCKS_WORKER_ATTEMPT", "") + "-race"},
        resume_session="", fork_session=False)
    runners = (launch.Stoppable(), launch.Stoppable())

    def side(i: int, run_spec: launch.LaunchSpec, where: Path) -> launch.WorkerResult:
        found = _launch(launcher, run_spec, runners[i])
        if found.passed and verify and not runners[i].stopped:
            found = _verified(found, verify, where, baseline)
        return found

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {pool.submit(side, 0, spec, workspace.path): 0, pool.submit(side, 1, second, lane.path): 1}
            done: dict[int, launch.WorkerResult] = {}
            pending = set(futures)
            winner = None
            while pending and winner is None:
                finished, pending = wait_for(pending, return_when=FIRST_COMPLETED)
                for future in finished:
                    done[futures[future]] = future.result()
                    if done[futures[future]].passed and winner is None:
                        winner = futures[future]
                if winner is not None:
                    for i in (0, 1):
                        if i != winner:
                            runners[i].stop()
            for future in pending:
                done[futures[future]] = future.result()
        if winner is None:
            # Neither passed: the climb goes on from the higher rung, unless only the environment stopped it.
            winner = 0 if done[1].failure is Failure.ENVIRONMENT and done[0].failure is not Failure.ENVIRONMENT else 1
        loser = 1 - winner
        lost = done[loser]
        if done[winner].passed:
            lost = dataclasses.replace(lost, passed=False, summary=clip(
                f"stopped: {(start, rung)[winner].label} passed its check first. {lost.summary}", 2000))
        kept = done[winner]
        if winner == 1:
            isolate.adopt(lane, workspace)
            # Its session lived in the race's worktree, which goes: what follows starts fresh.
            kept = dataclasses.replace(kept, session_id="")
        return Raced(kept, (start, rung)[winner], (spec, second)[winner], lost, (start, rung)[loser],
                     checked=bool(verify) and kept.passed)
    finally:
        isolate.drop(lane)
