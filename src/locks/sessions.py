"""Sessions and turns across attempts: the session the next attempt continues (and why a fresh one
starts), the turns a task of this kind has needed here, what a session has cost so far, and what
came before a dispatched run (the wait to be queued, picked up and spawned). Reads the store and the
clock only: no model."""
from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from locks import launch, models
from locks.escalate import MAX_TURNS_CEILING, Decision, Failure, Move
from locks.matrix import Cell, turns_for
from locks.reporting import WorkerSession
from locks.store import Store

#: How many recent tasks of a kind here that outgrew their turns raise where the next one's start,
#: and how many recent tasks are looked at.
MIN_TURN_SAMPLES, TURN_HISTORY = 2, 10


#: Where the store's meta keeps what a worker session had cost in all, by its id.
SESSION_COST = "session_cost:"


def session_cost(store: Store, session_id: str | None) -> float:
    """What a worker session had cost in all when its last attempt ended, 0 when not known."""
    if not session_id:
        return 0.0
    try:
        return float(store.meta(SESSION_COST + session_id) or 0)
    except ValueError:
        return 0.0


def keep_session_cost(store: Store, result: launch.WorkerResult) -> None:
    """Keep the session's whole cost, so an attempt that continues it counts only what it adds."""
    if result.session_id and result.session_cost_usd > 0:
        store.set_meta(SESSION_COST + result.session_id, repr(result.session_cost_usd))


def turns_from_history(runs: Sequence[Sequence[tuple[int, bool, str | None]]], kind: str, *,
                       large: bool = False) -> tuple[int, str] | None:
    """The turns a task of `kind` starts with when the recent ones here outgrew the kind's
    own and passed with more (each run its attempts' `(max_turns, passed, failure)`): the
    median of what those passes needed, capped. Only ever above the kind's own; None
    when fewer than `MIN_TURN_SAMPLES` needed more (one, for a task of `LARGE_POINTS` or more)."""
    own = turns_for(kind)
    needed = []
    for attempts in runs:
        passes = [turns for turns, passed, _ in attempts if passed]
        if passes and passes[-1] > own and any(
                failure == Failure.TURNS_EXHAUSTED.value and turns <= own for turns, _, failure in attempts):
            needed.append(passes[-1])
    if len(needed) < (1 if large else MIN_TURN_SAMPLES):
        return None
    turns = min(int(statistics.median_low(needed)), MAX_TURNS_CEILING)
    return turns, (f"starts with {turns} turns: {len(needed)} of the last {len(runs)} {kind} tasks here "
                   f"needed more than {own}")


def _continues(decision: Decision, session: WorkerSession | None) -> tuple[str, str]:
    """The session the next attempt continues, and, when one was due and it starts fresh,
    why. More turns on the same cell continue it; more effort on the same model continues
    a fork of it at the new effort, since the approach stood and the depth was missing.
    Any other move is a new bet: a new model must not inherit the old one's approach, and
    a retry is for a launch that broke, unless only its answer's form failed: then the same
    cell answers again in its own session (`Decision.reshape`). A worktree is reset to the base only for another
    model (and undone outside its surfaces only as a wrong approach), so the model tells it."""
    if session is None or decision.cell is None or not (
            decision.move in (Move.MORE_TURNS, Move.MORE_EFFORT) or decision.reshape):
        return "", ""
    before, model = session.attempt, models.pinned(decision.cell.model) or decision.cell.model
    if not session.id:
        return "", f"attempt {before} kept no session to continue"
    if session.model != model:
        return "", f"attempt {before} ran on {session.model}, this one runs on {model}"
    if (decision.move is Move.MORE_TURNS or decision.reshape) and session.cell != decision.cell:
        return "", f"attempt {before} ran at {session.cell.label}, this one at {decision.cell.label}"
    return session.id, ""


def _dead_session(store: Store, task_id: int, cell: Cell,
                  env: Mapping[str, str] | None = None) -> tuple[str, str]:
    """The session a resume goes on in when the task's last attempt lost its worker (an
    `attempt_lost` event, written by the sweep that found the process gone), and why not when
    one was due: the worker's context holds its brief and everything it read, and a fresh worker
    in the same worktree read it all again. Only the same cell on the same model, as more turns
    are; its id is the one the sweep kept on the event, else read from its own calls
    (`phase.session_of`), and its transcript must still be there. The CLI refusing it starts
    fresh as any continuation does (`launch.run`)."""
    from locks import phase, usage

    started, lost = store.last_event(task_id, "attempt_started"), store.last_event(task_id, "attempt_lost")
    if started is None or lost is None or lost["id"] < started["id"]:
        return "", ""
    ended = store.last_event(task_id, "attempt_finished")
    if ended is not None and ended["id"] > started["id"]:
        return "", ""
    data = started["data"]
    seq = data.get("seq")
    if data.get("cell") != cell.label:
        return "", f"attempt {seq}'s worker died at {data.get('cell')}, this one runs at {cell.label}"
    if data.get("model") != (models.pinned(cell.model) or cell.model):
        return "", f"attempt {seq}'s worker died on {data.get('model')}, this one runs on another model"
    try:
        session = str(lost["data"].get("session") or "") or phase.session_of(
            task_id, seq if isinstance(seq, int) else None, env)
        found = usage.transcript_of(session, env) if session else None
    except Exception:  # reading it never fails a run: it starts fresh
        session, found = None, None
    if not session or found is None:
        return "", f"attempt {seq}'s worker died and left no session to go on in"
    return session, ""


def _turns_session(store: Store, task_id: int, cell: Cell,
                   env: Mapping[str, str] | None = None) -> tuple[str, str]:
    """The session a resume of a task whose last attempt ran out of turns goes on in, and why not when one was
    due: the attempt's worker holds its brief and what it read, and more turns on the same cell are a
    continuation (`_continues`), whoever asks for them. Only the same cell on the same model, its session kept
    and its transcript still there; ("", "") for a task that did not stop on turns."""
    from locks import usage

    rows = store.attempts(task_id)
    last = rows[-1] if rows else None
    if last is None or last.get("failure") != Failure.TURNS_EXHAUSTED.value:
        return "", ""
    seq, session = last["seq"], str(last.get("session_id") or "")
    if last.get("cell") != cell.label:
        return "", f"attempt {seq} ran at {last.get('cell')}, this one runs at {cell.label}"
    if not session:
        return "", f"attempt {seq} kept no session to continue"
    try:
        found = usage.transcript_of(session, env)
    except Exception:  # reading it never fails a run: it starts fresh
        found = None
    if found is None:
        return "", f"attempt {seq}'s session {session} is no longer on this machine"
    return session, ""


def _continuation(decision: Decision, resume: str, fresh: str) -> dict[str, object]:
    """What a `moved` event says of the next attempt's session: continued or not, the
    session it goes on in (a fork for more effort), and why one due starts fresh. The
    attempt's own `attempt_finished` says whether it did (`fresh`: the CLI refused it)."""
    out: dict[str, object] = {"continued": bool(resume)}
    if resume:
        out["forked_from" if decision.move is Move.MORE_EFFORT else "resumed"] = resume
    if fresh:
        out["fresh"] = fresh
    return out


def _gaps(store: Store, task_id: int, began: float) -> dict[str, float]:
    """What came before a dispatched run of this task: `advance_s` (from the step it waited
    on passing to its being queued), `pickup_s` (from queued, or released from behind other
    work, to the dispatcher starting it) and `spawn_s` (from that to this run's start). Only
    what this run's own events measured, since its last ending; nothing is guessed."""
    ended = store.last_event(task_id, "finished")
    since = ended["id"] if ended else 0
    out: dict[str, float] = {}
    advanced = store.last_event(task_id, "advanced")
    took = ((advanced or {}).get("data") or {}).get("advance_s")
    if advanced and advanced["id"] > since and isinstance(took, int | float):
        out["advance_s"] = round(float(took), 3)
    dispatched = store.last_event(task_id, "dispatched")
    at = ((dispatched or {}).get("data") or {}).get("at")
    if not dispatched or dispatched["id"] <= since or not isinstance(at, int | float):
        return out
    out["spawn_s"] = round(max(began - at, 0.0), 3)
    released = store.last_event(task_id, "released")
    task = store.get_task(task_id) or {}
    queued = _epoch(released["ts"] if released and released["id"] > since else task.get("created_at"))
    if queued is not None:
        out["pickup_s"] = round(max(at - queued, 0.0), 3)
        out.update(pickup_causes(store, task_id, queued, at, dispatched["data"] or {}))
    return out


#: What a task's pickup waited on, each a key of its `finished` event: work ahead it was judged
#: to wait for, the account's usage limit, the person's ceiling of workers, the machine's level.
PICKUP_CAUSES = ("pickup_conflict_s", "pickup_limit_s", "pickup_ceiling_s", "pickup_level_s")


def pickup_causes(store: Store, task_id: int, queued: float, at: float, dispatched: Mapping[str, Any]
                  ) -> dict[str, float]:
    """Its pickup (`queued` to `at`, epoch seconds) split by what it waited on, from its own
    records: the spans a dispatch decision said wait (`dispatch_decided`, until the next one),
    the spans a usage limit held the queue (`limit_waiting`), and the rest a worker: the
    person's ceiling when the level stood at it (`dispatched.ceiling`, a choice), else the
    machine's level. The parts add up to the pickup; nothing is guessed."""
    whole = max(at - queued, 0.0)
    if not whole:
        return {}
    spans: dict[str, float] = {"pickup_conflict_s": 0.0, "pickup_limit_s": 0.0}
    held_from: float | None = None
    for event in store.events_of(task_id, "dispatch_decided"):
        when = _epoch(event["ts"])
        if when is None or when >= at:
            continue
        if held_from is not None:
            spans["pickup_conflict_s"] += max(min(when, at) - max(held_from, queued), 0.0)
            held_from = None
        if not event["data"].get("parallel"):
            held_from = when
    if held_from is not None:
        spans["pickup_conflict_s"] += max(at - max(held_from, queued), 0.0)
    for event in store.events_of(task_id, "limit_waiting"):
        when, until = _epoch(event["ts"]), event["data"].get("until")
        if when is not None and isinstance(until, int | float):
            spans["pickup_limit_s"] += max(min(float(until), at) - max(when, queued), 0.0)
    known = min(spans["pickup_conflict_s"] + spans["pickup_limit_s"], whole)
    rest = whole - known
    ceiling, level = dispatched.get("ceiling"), dispatched.get("level")
    chosen = isinstance(ceiling, int) and isinstance(level, int) and level >= ceiling
    spans["pickup_ceiling_s" if chosen else "pickup_level_s"] = rest
    return {k: round(v, 3) for k, v in spans.items() if v}


def _epoch(stamp: str | None) -> float | None:
    """A stored timestamp as seconds since the epoch; None when it cannot be read."""
    try:
        then = datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    return (then if then.tzinfo else then.replace(tzinfo=UTC)).timestamp()


def _seconds_since(stamp: str | None) -> float | None:
    """Seconds from a stored timestamp to now; None when it cannot be read."""
    try:
        then = datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    return round(max((datetime.now(UTC) - then).total_seconds(), 0.0), 1)
