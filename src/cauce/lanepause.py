"""A lane never waits for a person who is not watching.

A task that stopped used to pause its whole repository's queue until somebody noticed:
one blocked task left thirteen unrelated ones idle for hours, and nothing said so. Now:

- **Only dependents wait.** A stopped task pauses its lane only when queued work depends on
  it through files (`overlapping`): a task queued after it (`--after`) is held by that hold
  and waits on its own, and one that names or declares no file it changed is no dependent.
- **A pause is bounded.** A lane paused anyway opens by itself after
  `config.lane_unpause_minutes` (`thaw`), unless the stop needs something only the person
  grants (`stops.PERSON_ONLY`: a permission rule, an approval, a folder that is gone).
- **A pause is never quiet.** `Pause.line` is what the endings, `cauce tasks`, the board,
  ACP and `cauce doctor` say of it, with how long it has waited and what opens it.

Read and decided here, never in a GET: `thaw` is the one writer, run by the dispatcher and
the hooks. Light: `dispatch` reads it.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from cauce import after, config, dispatch, stops, surfaces
from cauce.store import Store
from cauce.text import clip

#: A pause's reason starts with the task it waits on (`Store.release_lane` reads the same).
_TASK = re.compile(r"task #(\d+)\b")


def footprint(task: Mapping[str, Any], changed: Sequence[str] = ()) -> tuple[str, ...]:
    """What a task reaches, as surfaces: the files it changed, the ones it declared and the
    ones its own text names."""
    return tuple(dict.fromkeys([*changed, *dispatch.declared_surfaces(task), *dispatch.named_surfaces(task)]))


def overlapping(store: Store, task: Mapping[str, Any], changed: Sequence[str] = ()) -> list[dict]:
    """The queued tasks of its lane that depend on what a stopped task left: the ones whose
    declared or named files touch what it reached. A task held `--after` other work is not
    here: its hold keeps it back, whatever the lane does."""
    mine = footprint(task, changed)
    return [q for q in store.queued_in(task.get("repo")) if q["id"] != task["id"] and not after.held(q)
            and surfaces.touch(mine, footprint(q))]


def hold(store: Store, task: Mapping[str, Any], reason: str, changed: Sequence[str] = ()) -> bool:
    """Pause the lane of a task that stopped, only when queued work depends on it; the rest of
    the queue goes on. `reason` starts with `task #N`. True when it paused."""
    if not overlapping(store, task, changed):
        return False
    store.pause_lane(task.get("repo"), reason)
    return True


@dataclass(frozen=True)
class Pause:
    repo: str | None
    reason: str
    since: datetime
    #: Queued tasks the pause keeps from starting (not the ones held behind other work).
    queued: int
    #: The task it waits on, when its reason names one.
    task_id: int | None
    #: The stop's cause when only the person clears it: the lane then never opens by itself.
    person: str
    #: When it opens by itself; None when it waits on the person.
    opens_at: datetime | None

    def age(self, now: datetime) -> timedelta:
        return max(now - self.since, timedelta(0))

    def due(self, now: datetime) -> bool:
        return self.opens_at is not None and now >= self.opens_at

    def opens(self, now: datetime) -> str:
        """What opens the lane, as a clause."""
        if self.opens_at is None:
            return f"waits on you ({self.person}: only you grant it)"
        if self.due(now):
            return "is past its limit and opens at the next dispatcher pass"
        return f"opens by itself in {_minutes(self.opens_at - now)} min"

    def short(self, now: datetime) -> str:
        """One line for a queued task's row: why it is not starting."""
        return f"its lane is paused and {self.opens(now)}"

    def line(self, now: datetime) -> str:
        """What the lane's stop says of the pause, loudly: since when, how many wait, what opens
        it, and the command that starts them now."""
        return (f"lane {self.repo or '(none)'} is PAUSED for {_minutes(self.age(now))} min with {self.queued} "
                f"queued task(s) not starting: {clip(self.reason, 160, one_line=True)}. It {self.opens(now)}; "
                f"`cauce lanes --unpause {self.repo}` starts them now")

    def data(self, now: datetime) -> dict[str, Any]:
        return {"repo": self.repo, "reason": self.reason, "since": self.since.isoformat(timespec="seconds"),
                "minutes": _minutes(self.age(now)), "queued": self.queued, "task": self.task_id,
                "person": self.person or None,
                "opens_in_min": None if self.opens_at is None else max(_minutes(self.opens_at - now), 0),
                "line": self.line(now)}


def _minutes(span: timedelta) -> int:
    return int(span.total_seconds() // 60)


def _since(value: object) -> datetime | None:
    try:
        found = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=UTC)


def _person(store: Store, reason: str) -> tuple[int | None, str]:
    """The task a pause waits on, and the cause of its stop when only the person clears it."""
    found = _TASK.match(reason)
    task = store.get_task(int(found.group(1))) if found else None
    stop = stops.of(store, task) if task else None
    return (task["id"] if task else None), (stop.cause if stop and stop.cause in stops.PERSON_ONLY else "")


def read(store: Store, lane: Mapping[str, Any], env: Mapping[str, str]) -> Pause | None:
    """A lane's pause, when it is paused and has queued work it keeps back; None otherwise."""
    if not lane.get("paused"):
        return None
    repo = lane.get("repo") or None
    queued = sum(1 for t in store.queued_in(repo) if not after.held(t))
    since = _since(lane.get("paused_at"))
    if not queued or since is None:
        return None
    reason = str(lane.get("reason") or "")
    task_id, person = _person(store, reason)
    opens = None if person else since + timedelta(minutes=config.lane_unpause_minutes(env))
    return Pause(repo, reason, since, queued, task_id, person, opens)


def of(store: Store, repo: str | None, env: Mapping[str, str] | None = None) -> Pause | None:
    """The pause of one repository's lane, if it holds queued work back."""
    lane = store.lane(repo)
    return read(store, lane, os.environ if env is None else env) if lane else None


def pauses(store: Store, env: Mapping[str, str] | None = None) -> list[Pause]:
    """Every lane that is paused with queued work waiting behind it."""
    return [p for p in (read(store, lane, os.environ if env is None else env) for lane in store.lanes()) if p]


def opening(store: Store, repo: str | None, env: Mapping[str, str] | None = None) -> bool:
    """Whether a paused lane (of `repo`, every lane with None) will open by itself: a
    dispatcher that ran work there waits for it rather than leave the queue idle."""
    return any(p.opens_at is not None for p in pauses(store, env) if repo is None or (p.repo or None) == repo)


def thaw(store: Store, env: Mapping[str, str] | None = None, *, now: datetime | None = None) -> list[str | None]:
    """Open every lane that has been paused past its limit and does not wait on the person, and
    say so on the task it waited on. The lanes opened; the dispatcher's pass and the hooks run it."""
    now = now or datetime.now(UTC)
    opened: list[str | None] = []
    for pause in pauses(store, env):
        if pause.due(now):
            store.unpause_lane(pause.repo)
            store.add_event(pause.task_id or 0, "lane_unpaused", repo=pause.repo, queued=pause.queued,
                            minutes=_minutes(pause.age(now)), reason=clip(pause.reason, 200, one_line=True))
            opened.append(pause.repo)
    return opened
