"""What follows a run's ending: filing what its worker learned in the project's notes and the team's
engram, the fix kept with its cell, the open problems the work's text matches, the late independent
check, and the detached process that does it when the run's command is not to wait. Writes the store
and the notes; the one model call is the notes' filing."""
from __future__ import annotations

import contextlib
import os
import pickle
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from locks import after, cells, launch, notes
from locks import capabilities as caps
from locks import notes as notes_mod
from locks.escalate import Attempt
from locks.matrix import Cell
from locks.reporting import Launcher, Plan, Report
from locks.store import Store, home
from locks.text import clip
from locks.verifying import _late_check


def _awaited(store: Store, task_id: int) -> bool:
    """Whether queued work waits on this task (`--after`): what its pass releases could not be held
    back by a blocker found after it."""
    return any(after.hold(t) == {"task": task_id} for t in store.queued_everywhere())


def _follow_ending(store: Store, *, task: dict, key: str | None, report: Report, plan: Plan, checkout: Path,
                   commit: str | None, notes: bool, engram: bool, notes_ask: notes_mod.Ask | None,
                   late_check: Mapping[str, Any] | None, text: str, base: str | None, launcher: Launcher,
                   registry: Mapping[str, caps.Capability] | None, say: Callable[[str], None]) -> None:
    """What follows a run's ending: filing what its worker learned (a model call, about 5 s at the
    median, timed apart by a `notes_filed` event), giving it to engram, and the late independent
    check. No session and no step waits on any of it."""
    mark = time.monotonic()
    if notes and report.learned:
        _note(store, task, key, report, plan, checkout, commit, notes_ask)
    if notes and report.constraints and key:
        kept = notes_mod.file_constraints(store, key, report.constraints, author="worker",
                                          source=f"task #{task['id']}", task_id=task["id"])
        if kept:
            report.noted = [*report.noted, *kept]
            store.add_event(task["id"], "noted", notes=kept, constraints=True)
    if engram and report.learned:
        _to_engram(store, task, report, plan, checkout)
    if notes and report.learned:
        store.add_event(task["id"], "notes_filed", notes_s=round(time.monotonic() - mark, 2))
    if late_check is not None and report.commit:
        _late_check(store, task["id"], text=text, kind=plan.kind, risk=plan.risk, repo_dir=checkout, base=base,
                    commit=report.commit, deferred=late_check, launcher=launcher, registry=registry, say=say)


#: Starts the detached process (a test passes its own).
_spawn = subprocess.Popen


def _quiet(_: str) -> None:
    """What a detached process says: nothing, its output is closed."""


def _after_ending(store: Store, *, detach: bool, **work: Any) -> None:
    """Run `_follow_ending`: in a fresh process when `detach` (the command that started the run
    returns at once), else here. Fresh, never a fork: a SQLite connection does not survive one,
    and a forked child's writes were lost when it closed. Its arguments go in a file in the locks
    home that the process reads and removes; work that cannot be written so runs here."""
    if detach:
        name = ""
        try:
            spool = home() / "work"
            spool.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(prefix="after-", suffix=".pickle", dir=spool)
            with os.fdopen(fd, "wb") as fh:
                pickle.dump({**work, "say": _quiet}, fh)
            source = str(Path(__file__).resolve().parents[1])
            code = (f"import sys; sys.path.insert(0, {source!r}); "
                    f"from locks.orchestrate import _detached; _detached({name!r})")
            _spawn([sys.executable, "-c", code], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, start_new_session=True, env=dict(os.environ))
            return
        except Exception:  # what cannot be detached runs here, as before
            with contextlib.suppress(Exception):
                os.unlink(name)
    _follow_ending(store, **work)


def _detached(path: str) -> None:
    """The detached process `_after_ending` starts: read its work, remove the file, run it on a
    store of its own. An error is kept where the next SessionStart reports it."""
    try:
        with open(path, "rb") as fh:
            work = pickle.load(fh)  # noqa: S301 - written by this locks, in the person's own locks home
        os.unlink(path)
        store = Store.open()
        try:
            _follow_ending(store, **work)
        finally:
            store.close()
    except BaseException:
        with contextlib.suppress(Exception):
            from locks import hooks
            hooks.note_error(home(), "after-ending")


def _note(store: Store, task: dict, key: str | None, report: Report, the_plan: Plan, checkout: Path,
          commit: str | None, ask: notes.Ask | None) -> None:
    """File what the passing worker learned in the project's notes, anchored to
    the files it changed as its branch has them. Never fails the run: the work
    passed, and a note that could not be filed is said in the report."""
    if not key:
        return
    lookups = [(a, s) for a, s in the_plan.active if hasattr(a, "symbols_named")]

    def symbols_of(fact: str) -> list[tuple[str, str]]:
        return [x for adapter, status in lookups for x in adapter.symbols_named(fact, status)]

    try:
        report.noted = notes.file_facts(
            store, key, report.learned, author="worker", source=f"task #{task['id']}", task_id=task["id"],
            repo_dir=checkout, paths=report.changed, commit=commit, symbols_of=symbols_of if lookups else None,
            ask=ask)
    except Exception as exc:  # a pass is not undone by its notes
        report.impact.append(f"notes: what the worker learned could not be filed ({type(exc).__name__}: {exc})")
        return
    if report.noted:
        store.add_event(task["id"], "noted", notes=report.noted)


def _to_engram(store: Store, task: dict, report: Report, the_plan: Plan, checkout: Path) -> None:
    """Give the team's engram what a passing worker learned, when the person turned
    it on. The facts are the ones notes would keep: never a secret. Never fails
    the run, and a save that failed is said in the report."""
    found = next(((a, s) for a, s in the_plan.active if a.name == "engram"), None)
    if found is None:
        report.impact.append("engram: what the worker learned was not saved (no verified engram server answered)")
        return
    adapter, status = found
    facts = [f for f in (notes.clean_fact(x) for x in report.learned) if f]
    try:
        saved = adapter.remember(facts, project=str(status.data.get("project") or ""), task_id=task["id"],
                                 title=task["title"], directory=checkout)
    except Exception as exc:  # a pass is not undone by a neighbour
        report.impact.append(f"engram: what the worker learned could not be saved ({type(exc).__name__}: {exc})")
        return
    if saved:
        report.impact.append(f"engram: saved {len(saved)} memories to {status.data.get('project')} "
                             f"(#{', #'.join(map(str, saved))})")
        store.add_event(task["id"], "engram_saved", project=status.data.get("project"), ids=saved)


def _solve_matched(store: Store, task: Mapping[str, Any], key: str | None, cell: Cell,
                   result: launch.WorkerResult) -> list[int]:
    """The open problems of this repository the passing work's own text matches strictly (as a
    dead end is matched): the work was about them, and its pass solves them (a later task that
    finishes what an earlier one diagnosed). Each gets a fix that worked, by this task. Never
    another repository's."""
    solved = []
    if key is None:
        return solved
    for problem in store.search(cells.memory_text(store, task), repo=key, limit=10, strict=True):
        problem_id = int(problem["id"])
        if problem["repo"] != key or problem["state"] == "solved" or any(
                f["task_id"] == task["id"] for f in problem["fixes"] if f["outcome"] == "worked"):
            continue
        store.add_fix(problem_id, f"{cell.label}: task #{task['id']}, whose text matched it, passed: "
                      f"{clip(result.summary, 300)}", "worked", repo=key, evidence=result.evidence,
                      task_id=task["id"], areas=cells.of_paths(result.changed_paths) or None)
        solved.append(problem_id)
    return solved


def _remember(store: Store, task: dict, key: str | None, attempt: Attempt, outcome: str,
              result: launch.WorkerResult, *, role: str | None, kind: str) -> None:
    """A fix kept with its cell: the role the worker wore and the areas of what it changed
    (of its request when it changed nothing), matched later by the work's own text."""
    goal = cells.memory_text(store, task)
    problem = store.open_problem(task["title"], repo=key, symptom=goal[:1000])
    if outcome == "failed":
        # Work about a problem that was solved here failing again: that fix did not hold.
        store.regressed(goal, repo=key, task_id=int(task["id"]), keep=problem)
    store.add_fix(
        problem, f"{attempt.cell.label}: {result.summary}", outcome, repo=key,
        why=str(attempt.failure or "") if outcome == "failed" else "",
        evidence=result.evidence, task_id=task["id"], role=role,
        areas=cells.of_paths(result.changed_paths) or cells.of_request(goal, kind),
    )
