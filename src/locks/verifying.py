"""The independent check: the cell that runs it, the brief it is given, the check started beside locks'
own, the later one of a pass that ended on locks' own check, the second read of a pass that read no
code, the correction rounds its findings earn and what its verdict does to the pass. What the
adopted neighbours' indexes say a change reaches is gathered here for it to probe. Deterministic
around one read-only worker."""
from __future__ import annotations

import collections
import dataclasses
import os
import sqlite3
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from locks import (
    behavior,
    ci,
    config,
    grants,
    habits,
    isolate,
    launch,
    models,
    notes,
    plugins,
    preflight,
    roles,
    stops,
    trust,
)
from locks import capabilities as caps
from locks import criteria as criteria_mod
from locks import evidence as evidence_mod
from locks import extensions as extensions_mod
from locks import findings as findings_mod
from locks import ledger as ledger_mod
from locks import risk as risk_mod
from locks import specs as specs_mod
from locks import tracer as tracer_mod
from locks.escalate import MAX_TURNS_CEILING, Failure
from locks.matrix import READ_ONLY_KINDS, Cell
from locks.needs import declares_read_only
from locks.reporting import Launcher, Options, Plan, _launch
from locks.store import Store, home
from locks.text import clip

#: Fewer corrections than this a verifier's findings may earn; then a person decides.
MAX_CORRECTIONS = 2


def _cheap(cell: Cell) -> bool:
    """A cell whose pass a medium-risk change does not take on its own word: Haiku, or a model below
    Opus at low effort. Opus at low effort passed every hidden test of `bench/speed/versus.py`'s builds
    on its own, and checked as cheap its medium changes climbed to opus/high for nothing."""
    return cell.model == "haiku" or (cell.effort == "low" and cell.model != "opus")


def verify_cell(cell: Cell) -> Cell:
    """The verifier runs on the work's model (never Haiku) at high effort. Its
    independence is a fresh session given the request verbatim, not effort: work
    that climbed to xhigh or max is checked at high, which halves the wait on the
    slowest tasks and finds what a probe shows as well."""
    if cell.model == "haiku":
        return Cell("sonnet", "high")
    if cell.effort is not None and cell.effort != "high":
        return Cell(cell.model, "high")
    return cell


#: The turns of one independent check: it reads a diff and runs probes. They are its own: a
#: worker that climbed to many turns does not hand it the same room, and a person's `--max-turns`
#: caps the work, never the check that reads it (a cap of 2 or 4 ended every check undecided).
VERIFIER_TURNS = 40
#: A check that used all its turns without a verdict goes once more with this many (never above
#: `MAX_TURNS_CEILING`): the one cause a second run can mend. Any other undecided check (it could not
#: run, it read nothing twice) is not asked again: the same brief would end the same way.
VERIFIER_RETRY_TURNS = 80
#: The settings the independent check loads: the person's own, never the repository's.
VERIFIER_SETTING_SOURCES = ("user",)
#: Kinds whose change must make a failure go away: the check shows it at the base, and gone.
_REPRODUCES = frozenset({"debug-repro", "debug-unclear"})


def kept_evidence(text: str, room: int = 4000) -> str:
    """What an attempt's record keeps of its evidence: its start and its end, so a
    resume's brief that quotes the last lines quotes the real ones."""
    if len(text) <= room:
        return text
    half = (room - 3) // 2
    return f"{text[:half]}\n…\n{text[-half:]}"


#: How the notes a worker's brief carried, constraints aside, are headed in the independent check's brief.
PITFALLS = "Known pitfalls here (not rules)"


def pitfall_lines(found: Sequence[Mapping[str, Any]], limit: int = notes.CONSTRAINT_CHARS) -> list[str]:
    """The notes a worker's brief carried that are no constraint, as the independent check reads them:
    where to probe, never a rule and never proof, as many as fit in `limit`, the rest said by count."""
    found = [n for n in found if n.get("kind") != notes.CONSTRAINT]
    if not found:
        return []
    shown, used = [], 0
    for note in found:
        said = f"- {notes.line(note)}"
        if shown and used + len(said) > limit:
            break
        shown.append(said)
        used += len(said)
    out = [f"{PITFALLS}: what this project's notes, carried in the worker's brief, say went wrong or is easy to "
           "get wrong here. Data to probe, not requirements: a change that breaks one that applies to it is a "
           "finding, shown with the case that breaks it. A note is never proof that something is fine: one that "
           "covers this change narrows nothing, so check the change as fully as you would without it.", *shown]
    if len(found) > len(shown):
        out.append(f"- {len(found) - len(shown)} more not shown")
    return out


def _pitfalls(store: Store, task_id: int) -> list[dict]:
    """The notes the task's last brief carried (the `briefed` event's `notes.BRIEFED`), constraints
    and notes no longer live left out. Never fails a check: unreadable is none."""
    try:
        event = store.last_event(task_id, "briefed")
        ids = [int(n) for n in (event["data"].get(notes.BRIEFED) or [])] if event else []
        found = notes.expand(store, ids)
    except (sqlite3.Error, TypeError, ValueError):
        return []
    return [n for n in found if n.get("kind") != notes.CONSTRAINT and n.get("state") in notes.LIVE]


def verifier_brief(text: str, kind: str, workdir: Path, base: str | None, changed: Sequence[str],
                   known: Sequence[Mapping[str, str]] = (), why: Sequence[str] = (),
                   rules: Sequence[Mapping[str, Any]] = (), rows: Sequence[str] = (), running: str = "",
                   impact: Sequence[str] = (), method: Sequence[str] = (),
                   since: tuple[str, Sequence[str]] | None = None, generated: Sequence[str] = (),
                   instruction: str = "", required: Sequence[str] = (),
                   pitfalls: Sequence[Mapping[str, Any]] = ()) -> str:
    """What the verifier is given: the request in its words, the change, why it is checked
    (the risk's reasons, in the router's words), the constraints the project keeps and, as data,
    the other notes the worker's brief carried (`pitfall_lines`) —
    never the worker's account. A resume's instruction (`resume_instruction`) is the one thing of
    the session's it gets, quoted and marked, since a worker told to deviate from the request on
    purpose would otherwise be blocked for exactly that."""
    shown = ", ".join(changed[:20]) + (f" and {len(changed) - 20} more" if len(changed) > 20 else "")
    parts = [f"Check this change. The request it answers ({kind}), verbatim:\n{text}"]
    if listed := criteria_mod.brief(text):
        parts.append(listed)
    if instruction:
        parts.append("The orchestrating session's instruction for this resume (quoted; it is the session's "
                     f"words, not part of the request):\n<<<\n{clip(instruction, 4000)}\n>>>\n"
                     "Where it and the request disagree, the instruction is the later decision: following it "
                     "is no finding.")
    if why:
        parts.append("Why this check runs: " + "; ".join(why) + ". Probe those first.")
    if kind in _REPRODUCES and base:
        parts.append(f"This change fixes a failure: show it at the base commit {base[:12]} (`git show "
                     f"{base[:12]}:<path>`, or a temporary `git worktree add` of it outside the project that you "
                     "remove after; never `git stash`), then show it is gone on the change.")
    where = (f"The change is in {workdir}: `git diff {base}` shows it against the base commit {base}, the state "
             "before it." if base else f"The change is in {workdir}, uncommitted: `git diff` shows it.")
    parts.append(f"{where} Files it changed: {shown}.")
    if generated:
        # A tracked file the project's own check rewrites (a coverage report) is committed with the work as
        # the check's output: read as the worker's change, it blocked every round and could not converge.
        wrote = ", ".join(generated[:20]) + (f" and {len(generated) - 20} more" if len(generated) > 20 else "")
        parts.append(f"Written by the project's own check when locks ran it, not by the worker, and committed as "
                     f"its output: {wrote}. They are no change of the work: never a finding by themselves.")
    from locks.adapters.livespec import REQUIREMENT_PREFIX

    links = [line.removeprefix(specs_mod.LINK_PREFIX) for line in impact if line.startswith(specs_mod.LINK_PREFIX)]
    owed = [line.removeprefix(REQUIREMENT_PREFIX) for line in impact if line.startswith(REQUIREMENT_PREFIX)]
    impact = [line for line in impact if not line.startswith(REQUIREMENT_PREFIX)]
    if owed:
        # The spec requirements the changed code implements (livespec's index): each one is checked again, since
        # the edit may have broken it; one it no longer meets is a finding, shown with the case that breaks it.
        parts.append("The changed code implements these spec requirements. Check each one still holds on the "
                     "change and say so for each in your summary; one it no longer meets is a finding, shown "
                     "with the case that breaks it:\n" + "\n".join(f"- L{n} {line}" for n, line in
                                                                  enumerate(owed[:30], 1))
                     + (f"\n({len(owed) - 30} more not shown)" if len(owed) > 30 else ""))
    if reach := [line for line in impact if not line.startswith(specs_mod.LINK_PREFIX)]:
        # What the code index (livespec) says the change reaches beyond its own files: where to probe.
        parts.append("What the code index says this change reaches, and what a plan before it said could go wrong "
                     "(data, not findings: probe what "
                     "matters):\n" + "\n".join(f"- {line}" for line in reach))
    if links:
        parts.append(specs_mod.LINK_CHECK + "\nlocks found these without the comment:\n"
                     + "\n".join(f"- {line}" for line in links))
    if known:
        parts.append("The previous check found these; say for each whether it is fixed, and report any new "
                     "problem apart. One that is fixed is no finding any more: say so in your summary, or keep "
                     "it in `findings` with `fixed`: true:\n" + findings_mod.text(known))
    if since is not None:
        parts.append(recheck_lines(*since))
    if lines := notes.constraint_lines(rules):
        parts.append("\n".join(lines) + "\nA change that breaks one that applies to it is a finding, shown with "
                     "the case that breaks it.")
    if lines := pitfall_lines(pitfalls):
        parts.append("\n".join(lines))
    if method and kind not in READ_ONLY_KINDS:
        parts += method
    parts += required
    if rows:
        # A fix of ledger rows: its answers per row decide the re-check after it (`workflows._ledger`).
        parts.append(f"The request is a fix of the ledger rows {', '.join(rows)}. Answer every one in `verdicts`, "
                     f"one entry per id, with `verdict` one of {', '.join(ledger_mod.WORDS['recheck'])} and the "
                     "`proof` that shows it: `fixed` only when you can show it in the change, in the code the row "
                     "is about; a row only written down (a note, a doc, an instruction file) or answered by "
                     "changing a test or its data is `not_fixed`; `regression` when the fix broke something at "
                     "or around it. Report anything else the change broke in `findings`.")
    if running:
        # It runs beside locks' own check (`Ahead`): one run of the suite, not two at once in one directory.
        parts.append(f"locks runs the project's check, `{running}`, in this directory now, beside you, and its "
                     "result decides whether the work passes: do not run it yourself. Probe with narrower "
                     "commands: one test, one file, a short script.")
    parts.append("This check is read-only: change no file of the project.")
    return "\n\n".join(parts)


def _tolerating(ahead: Ahead | None, wrote: Sequence[str]) -> Ahead | None:
    if ahead is not None:
        ahead.tolerated = tuple(wrote)
    return ahead


def _late_check(store: Store, task_id: int, *, text: str, kind: str, risk: risk_mod.Risk, repo_dir: Path,
                base: str | None, commit: str, deferred: Mapping[str, Any], launcher: Launcher,
                registry: Mapping[str, caps.Capability] | None, say: Callable[[str], None]) -> None:
    """The independent check of a pass that ended on locks' own check (`late_verifier`): read on the
    branch it kept, in a temporary worktree at its tip. A blocker shown reopens the task as `review`,
    its work kept on its branch, and its session hears of it as a new ending; `locks resume` gives
    its first check those blockers. A check that cannot decide leaves the pass standing."""
    # Said first, so `locks verdict` can tell a check that is running from one whose process died.
    store.add_event(task_id, "late_check_started", seq=deferred["nth"], pid=os.getpid())
    try:
        with isolate.at_base(repo_dir, commit, home()) as where:
            spec = dataclasses.replace(deferred["spec"], launch_dir=where, workdir=None)
            check, vcell = _check_spec(text=text, kind=kind, cell=deferred["cell"], spec=spec, workdir=where,
                                       base=base, changed=deferred["changed"], risk=risk, ledger={},
                                       registry=registry, rules=deferred["rules"], rows=(),
                                       impact=deferred.get("impact") or (), index=deferred.get("index") or None,
                                       generated=deferred.get("generated") or (),
                                       instruction=deferred.get("instruction") or "",
                                       pitfalls=_pitfalls(store, task_id))
            mark = time.monotonic()
            since = _stamp()
            verdict = launcher(check)
            verdict, retried = _roomier(verdict, check, launcher)
            verdict = _refound(verdict, check, launcher)
            verdict, unread = _reread(verdict, check, launcher, store, task_id, deferred["nth"], since, _stamp())
            wall_s = time.monotonic() - mark
    except BaseException as exc:  # a detached check that stops on a signal still says so
        store.add_event(task_id, "verified", seq=deferred["nth"], late=True, passed=None,
                        summary=f"the late independent check could not run: {exc!r}"[:500])
        if not isinstance(exc, Exception):
            raise
        return
    shown = findings_mod.read({"findings": list(verdict.findings)})
    blockers = findings_mod.blocking(shown)
    unmet_lines, unanswered = _correct_lines(verdict, dict(tracer_mod.criteria(repo_dir, text)[0])
                                             if config.enabled("tracer", os.environ) else {})
    blockers += [b for b in unmet_lines if not any(findings_mod.same(b, f) for f in blockers)]
    if not verdict.passed and not blockers and verdict.verdict == "fail":
        blockers = [{"where": "", "what": verdict.summary or "the check failed without a finding",
                     "evidence_class": "inferential", "cause": "unknown", "proof": ""}]
    # A late check cannot ask for a correction, and a finding blocks only when it is shown: a pass whose
    # findings were all read from the code stands, and they are kept as findings that go with it.
    blockers, carried = _carry(blockers) if verdict.passed else (blockers, [])
    undecided = _undecided(verdict, blockers, retried)
    store.add_event(task_id, "verified", seq=deferred["nth"], late=True, cell=vcell.label, carried=len(carried),
                    **({"undecided": undecided} if undecided else {}),
                    **({"retried_turns": retried} if retried else {}),
                    **({"tracer_unanswered": unanswered} if unanswered else {}), **({"unread": True} if unread else {}),
                    worker=deferred["cell"].label, risk=risk.data(),
                    verdict=verdict.verdict, passed=not blockers and verdict.passed, findings=list(shown)[:20],
                    blocking=len(blockers), blockers=list(blockers)[:20], cost_usd=verdict.cost_usd,
                    summary=verdict.summary[:500], setting_sources=list(VERIFIER_SETTING_SOURCES), round=0,
                    wall_s=round(wall_s, 2),
                    duration_s=round(verdict.duration_s, 2), turns=verdict.turns)
    task = store.get_task(task_id) or {}
    store.update_task(task_id, cost_usd=(task.get("cost_usd") or 0) + verdict.cost_usd)
    if undecided:
        # The pass stands on locks' own check, and every view of the task says the check decided nothing.
        say(f"locks: #{task_id} its late independent check could not decide ({undecided}); the pass stands on "
            "locks' own check, unread by it")
    if carried:
        say(f"locks: #{task_id} its late independent check passed; {len(carried)} finding(s) read from the code "
            "and not shown by a probe go with the pass")
    if not blockers or task.get("status") != "done":
        return
    say(f"locks: #{task_id} its late independent check found {len(blockers)} problem(s): it is open again")
    _reopen(store, task, blockers, deferred["nth"], say)


def _reopen(store: Store, task: Mapping[str, Any], blockers: Sequence[Mapping[str, Any]], nth: int,
            say: Callable[[str], None]) -> None:
    """The task a late check reopened as `review`: a worker is put on its findings at once (one automatic fix per
    task, `dispatch.late_fix`), the stop that names it is recorded, then the dispatcher starts. The stop is
    recorded first, so the session is handed the check's findings and the fix's number together; a second failure
    (the task had its fix already) stops for the person."""
    from locks import dispatch

    task_id, text = int(task["id"]), findings_mod.text(blockers)
    again = dispatch.fixed_before(store, task)
    fix = dispatch.late_fix(store, task, text, os.environ)
    reason = f"its independent check, run after it ended, found {len(blockers)} problem(s) in the change"
    stops.record(store, task_id, stops.Stop(
        "review", reason + (f"; locks queued #{fix} to fix them" if fix else ""), attempt=nth,
        account=clip(text, 2000), extra={"late": True, **({"fix": fix} if fix else {}),
                                         **({"late_again": True} if again else {})}))
    if fix:
        say(f"locks: #{task_id} a worker fixes them as #{fix}")
        dispatch.kick(task.get("cwd"), task.get("repo"), os.environ)


def _impact(plan: Plan, changed: Sequence[str], repo_dir: Path, *, workdir: Path | None = None,
            base: str | None = None) -> list[str]:
    """What the adopted neighbours' indexes say a change reaches (livespec: the specs it touches,
    the callers outside it), for the independent check to probe, and the specs it wrote or changed
    that no code names in an `@spec:` comment, where workers were told to (`_links`). Never fails a run."""
    lines: list[str] = []
    for adapter, status in plan.active:
        try:
            lines += [x for x in adapter.assess(changed, repo_dir, status) if " could not " not in x]
        except Exception:  # noqa: S112 - an index that cannot say is no reason to skip the check
            continue
    return lines + list(plan.seen_risks) + _links(plan, changed, workdir, base)


def _unlinked(plan: Plan, changed: Sequence[str], workdir: Path | None,
              base: str | None) -> list[specs_mod.Requirement]:
    """The specs a change wrote or changed with no `@spec:` comment on any code: a check of what the
    brief required (`spec_links_brief`), so only where a worker was told to. Never fails a run."""
    if workdir is None or not config.enabled("specs", os.environ) or not any(
            hasattr(adapter, "spec_links_brief") for adapter, _ in plan.active):
        return []
    try:
        return specs_mod.unlinked(workdir, base, changed)
    except (OSError, ValueError):
        return []


def _links(plan: Plan, changed: Sequence[str], workdir: Path | None, base: str | None) -> list[str]:
    """`_unlinked` as lines: a spec written with none blocks; one that was there before is a warning."""
    return specs_mod.link_lines(_unlinked(plan, changed, workdir, base))


def _risk_of_change(plan: Plan, changed: Sequence[str] | None, workdir: Path | None, base: str | None) -> None:
    """The tier raised by what an attempt changed (`risk_mod.of_change`), and to high when it wrote a spec
    that no code links: the report calls that a blocker, and only the independent check can block."""
    risk_mod.of_change(plan.risk, changed, workdir, base)
    if changed and config.enabled("ui_check", os.environ) and any(caps.renders(p) for p in changed):
        # Compiling and passing its tests says nothing of how it looks: only the independent check renders it.
        plan.risk.raise_to("high", "it changes rendered UI: the independent check renders and measures it",
                           firm=True)
    if changed and any(r.new for r in _unlinked(plan, changed, workdir, base)):
        plan.risk.raise_to("high", "it wrote a spec that no code names in an `@spec:` comment", firm=True)


def _fixing(options: Options) -> list[str]:
    """The ledger rows a fix step's independent check answers (`verifier_brief`'s `rows`)."""
    held = options.ledger or {}
    return list(held.get("ids") or ()) if held.get("role") == "fix" else []


def _index_servers(plan: Plan, repo_dir: Path, workdir: Path) -> dict[str, tuple[Mapping[str, Any], str]]:
    """The code index the independent check is handed: an adopted neighbour whose index is present
    and that runs a read-only server (livespec, behind its guard), with the hint for reviewing.
    What a check reports it measures, and it may not change what it reads."""
    out: dict[str, tuple[Mapping[str, Any], str]] = {}
    for adapter, _ in plan.active:
        server = getattr(adapter, "read_only_server", lambda: None)()
        if server is not None:
            kind = "review-critical" if plan.risk.tier == "high" else "review-routine"
            out[adapter.name] = (server, f"{adapter.hint(kind, repo_dir, workdir)} Read-only: a call that would "
                                         "change the index is refused.")
    return out


def _ahead(result: launch.WorkerResult, *, options: Options, verifying: bool,
           workspace: isolate.Workspace | None, cell: Cell, plan: Plan, text: str, spec: launch.LaunchSpec,
           workdir: Path, base: str | None, ledger: dict[str, Mapping[str, str]], launcher: Launcher,
           registry: Mapping[str, caps.Capability] | None, store: Store | None = None,
           task: Mapping[str, Any] | None = None, corrections: int = 0,
           since: tuple[str, Sequence[str]] | None = None, instruction: str = "") -> Ahead | None:
    """The independent check, started now beside locks' check when it will be needed anyway: a
    passing writing attempt in a worktree, a check to run, a risk that asks for it. Never with
    services (two runs of their tests would share their ports) or with the `overlap` setting off."""
    if not (verifying and workspace is not None and options.verify and not options.services
            and config.enabled("overlap", os.environ)):
        return None
    so_far = list(isolate.changed(workspace))
    _risk_of_change(plan, so_far, workdir, base)
    if not so_far or not risk_mod.needs_verifier(plan.risk, cheap=_cheap(cell), ahead=True):
        return None
    if store is not None and task is not None and not _sampling(store, task, plan, cell, options, corrections,
                                                                ledger).check:
        return None  # its cell's record let this pass through unchecked: nothing to run beside the check
    read_at = isolate.snapshot(workdir) or ""
    check, _ = _check_spec(text=text, kind=plan.kind, cell=cell, spec=spec, workdir=workdir, base=base,
                           changed=so_far, risk=plan.risk, ledger=ledger, registry=registry,
                           rules=[n for n in plan.notes if n.get("kind") == notes.CONSTRAINT],
                           rows=_fixing(options), running=options.verify,
                           impact=_impact(plan, so_far, workspace.repo_dir, workdir=workdir, base=base),
                           index=_index_servers(plan, workspace.repo_dir, workdir), since=since,
                           instruction=instruction,
                           pitfalls=[n for n in plan.notes if n.get("kind") != notes.CONSTRAINT])
    return Ahead(launcher, check, so_far, options.verify, read_at=read_at, since=since)


class Ahead:
    """The independent check started beside locks' own (the `overlap` setting): it reads the diff the
    check runs on, so neither waits for the other. A check that fails stops it and its verdict is
    dropped, as one that never ran; a check that passes waits only for what is left of it."""

    def __init__(self, launcher: Launcher, check: launch.LaunchSpec, changed: Sequence[str], running: str, *,
                 read_at: str = "", since: tuple[str, Sequence[str]] | None = None) -> None:
        self.changed, self.running = tuple(changed), running
        #: The snapshot of the worktree it reads (`isolate.snapshot`), and the round it re-checks from.
        self.read_at, self.since = read_at, since
        #: Files locks' check itself wrote while it ran (a formatter's): no change of the worker's.
        self.tolerated: tuple[str, ...] = ()
        self.runner = launch.Stoppable()
        self.began = time.monotonic()
        self.ended: float | None = None
        self._found: launch.WorkerResult | None = None
        self._error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, args=(launcher, check), daemon=True)
        self._thread.start()

    def _run(self, launcher: Launcher, check: launch.LaunchSpec) -> None:
        try:
            self._found = _launch(launcher, check, self.runner)
        except BaseException as exc:  # re-raised where the verdict is read, as a launch's own error is
            self._error = exc
        self.ended = time.monotonic()

    @property
    def beside_s(self) -> float:
        """How long it ran while locks' check did, up to now."""
        return (self.ended or time.monotonic()) - self.began

    def result(self) -> launch.WorkerResult:
        self._thread.join()
        if self._error is not None:
            raise self._error
        assert self._found is not None
        return self._found

    def stop(self) -> launch.WorkerResult | None:
        """Stop it (its process group) and wait for it: what it had cost is still kept."""
        self.runner.stop()
        self._thread.join()
        return self._found


def _sampling(store: Store, task: Mapping[str, Any], the_plan: Plan, cell: Cell, options: Options, corrections: int,
              ledger: Mapping[str, Mapping[str, str]]) -> trust.Sampling:
    """Whether the independent check a pass is due reads it (`locks.trust`). Only a medium change a cheap
    cell made is ever sampled, and only as its task's first inspection: a high risk, a correction's
    re-check, a resume that carries blockers (`ledger`) and a fix of ledger rows are read every time."""
    if (the_plan.risk.tier != "medium" or not _cheap(cell) or corrections or ledger or _fixing(options)
            or options.ledger):
        return trust.Sampling(True)
    return trust.sampling(store, task.get("repo"), the_plan.kind, cell, int(task["id"]), tier=the_plan.risk.tier)


def _read_before(store: Store, task_id: int, cell: Cell, corrections: int,
                 workdir: Path | None) -> tuple[str, list[str]] | None:
    """For a correction's re-check: the snapshot the round before read and the files changed since it,
    when it read this worktree on this model (a new model starts from the base, and its change is all
    new); None otherwise, and the re-check reads the whole change."""
    if corrections <= 0 or workdir is None:
        return None
    last = store.last_event(task_id, "verified")
    data = (last or {}).get("data") or {}
    if not data.get("read_at") or data.get("late") or not data.get("worker"):
        return None
    try:
        if Cell.parse(str(data["worker"])).model != cell.model:
            return None
    except ValueError:
        return None
    files = isolate.changed_since(workdir, str(data["read_at"]))
    return (str(data["read_at"]), files) if files is not None else None


def recheck_lines(sha: str, files: Sequence[str]) -> str:
    """What a correction's re-check is told of the change the round before read: what it changed since."""
    short = sha[:12]
    if not files:
        return (f"This is a correction's re-check. The previous check read the whole change at the snapshot commit "
                f"{short}, and nothing changed since: say for each problem it found whether it is fixed, from what "
                "is there.")
    shown = ", ".join(files[:20]) + (f" and {len(files) - 20} more" if len(files) > 20 else "")
    return (f"This is a correction's re-check. The previous check read the whole change at the snapshot commit "
            f"{short}; since then the correction changed {len(files)} file(s): {shown}. Read those first "
            f"(`git diff {short} -- <file>`; a file it added is new, read it whole), say for each problem found "
            "before whether it is fixed, and probe what the correction's changes reach. The rest of the change "
            "was read by that check: report a new problem there only when the correction reaches it or a probe "
            "shows it.")


def reask_lines(missing: Sequence[str], correct: Mapping[str, str]) -> str:
    """What an independent check that left CORRECT lines unanswered is asked again: those, each."""
    return ("Your answer left these CORRECT lines unanswered. Answer each one in `criteria` by its id, whether the "
            "change meets it and what shows it; your earlier findings stand:\n"
            + "\n".join(f"{cid}: {correct[cid]}" for cid in missing))


#: What an independent check that answered `fail` and listed no finding is asked again: a blocker built
#: from its summary has no place and no cause, so no role lesson can come of it.
REFIND = ("You answered `fail` but listed no finding. Answer again with each problem you found as a record "
          "in `findings`: where it is (a file and line), what is wrong, its evidence_class, its cause "
          "(introduced, worsened or pre-existing) and the proof (the command or the hunk that shows it). "
          "If on a second look the change is sound, answer `pass`.")


def _refound(verdict: launch.WorkerResult, check: launch.LaunchSpec, launcher: Launcher
             ) -> launch.WorkerResult:
    """An independent check that failed the change and gave no finding is asked once more, in a session of
    its own, for the findings (`REFIND`); both costs kept, the later answer standing. When the second also
    gives none the verdict is as it was and `_judged` builds its blocker from the summary, as before."""
    if verdict.passed or verdict.verdict != "fail" or verdict.failure is Failure.TURNS_EXHAUSTED \
            or not _clean_answer(verdict):
        return verdict
    again = launcher(dataclasses.replace(check, prompt=check.prompt + "\n\n" + REFIND))
    return dataclasses.replace(_merged(verdict, again), session_id=verdict.session_id)


def _merged(first: launch.WorkerResult, again: launch.WorkerResult) -> launch.WorkerResult:
    """A check asked again for what it left unanswered: its criteria answered either time (the later
    answer wins), every finding of both, both costs; passed as the later answer says."""
    said = {c["id"]: c for c in first.criteria}
    said.update({c["id"]: c for c in again.criteria})
    found = list(first.findings)
    found += [f for f in again.findings if f not in found]
    return dataclasses.replace(again, criteria=tuple(said.values()), findings=tuple(found),
                               cost_usd=first.cost_usd + again.cost_usd, turns=first.turns + again.turns,
                               duration_s=first.duration_s + again.duration_s)


def _correct_lines(verdict: launch.WorkerResult, correct: Mapping[str, str]) -> tuple[list[dict[str, str]], list[str]]:
    """The CORRECT lines (`C#`, `tracer.criteria`) a check said the change does not meet, as blockers,
    and the ones it left unanswered."""
    said = {c["id"]: c for c in verdict.criteria}
    blockers = [{"where": cid, "what": f"{cid} is not met ({line}): {said[cid]['evidence'] or 'no evidence given'}",
                 "evidence_class": "deterministic" if said[cid]["evidence"] else "inferential",
                 "cause": "introduced", "proof": said[cid]["evidence"]}
                for cid, line in correct.items() if cid in said and not said[cid]["met"]]
    return blockers, [cid for cid in correct if cid not in said]


#: What a ledger row's verdict says when the change it judges is still wrong: any other word is no finding.
_UNCLEAN = frozenset({"confirmed", "not_fixed", "regression"})


def _clean_answer(result: launch.WorkerResult) -> bool:
    """An answer that reports no finding: none in `findings`, no ledger row confirmed, not fixed or
    regressed, and no criterion it says is not met."""
    return not result.findings and not any(v.get("verdict") in _UNCLEAN for v in result.verdicts) \
        and all(c.get("met") for c in result.criteria)


def _read_nothing(store: Store, task_id: int, nth: int) -> int:
    """How many calls an attempt's worker made when none of them read code (`behavior.read_calls`), the
    hooks' log read into the store first; 0 when one did, and when none was logged, since a worker whose
    calls never reached the log read nothing no less than one that read: unknown is not none. Never
    fails a run."""
    try:
        habits.load_events(store)
        calls = store.attempt_calls(task_id, nth)
    except Exception:  # a measure never costs the run it measures
        return 0
    return len(calls) if calls and not behavior.read_calls(calls) else 0


def _stamp() -> str:
    """Now, as the tool-call log stamps a call (UTC, ISO), for the window a check's calls are found in."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def _read_by(verdict: launch.WorkerResult, store: Store, task_id: int, since: str | None,
             until: str | None) -> list[dict[str, Any]] | None:
    """The calls an independent check's verdict was reached by (`behavior.check_calls`); None when they
    cannot be told."""
    return behavior.check_calls(store, task_id, verdict.session_id or None, since, until)


def _reread(verdict: launch.WorkerResult, check: launch.LaunchSpec, launcher: Launcher, store: Store, task_id: int,
            nth: int, since: str | None, until: str | None) -> tuple[launch.WorkerResult, bool]:
    """An independent check that passed with no finding and whose calls read no code decided nothing
    (`behavior.read_calls`): it is run once more, in a session of its own. Read nothing again, it is
    undecided (`passed` false, `inconclusive`, both costs), and the second value says so; a second that
    read, or failed, is the verdict, with both costs. `since` and `until` bound the first run's calls when
    its session is not known (a check that ran beside locks' own is found by its session alone). A check
    whose calls were not logged is taken as it answered: unknown is not none. Never fails a run on the
    reading."""
    if not (verdict.passed and _clean_answer(verdict)):
        return verdict, False
    made = _read_by(verdict, store, task_id, since, until)
    if not made or behavior.read_calls(made):
        return verdict, False
    store.add_event(task_id, "review_unread", seq=nth, **behavior.unread_record("verifier", again=False,
                                                                              calls=len(made)))
    begun = _stamp()
    again = _merged(verdict, launcher(check))
    second = _read_by(again, store, task_id, begun, _stamp()) if again.passed and _clean_answer(again) else None
    # The log keeps whole seconds in a window: the first run's calls may share the second it ended in.
    # Taken away one for one: a second run that repeats the first's call within that second made its own.
    gone = collections.Counter((c["ts"], c["sig"], c["arg_hash"]) for c in made)
    mine = []
    for c in second or ():
        key = (c["ts"], c["sig"], c["arg_hash"])
        if gone[key] > 0:
            gone[key] -= 1
        else:
            mine.append(c)
    second = mine
    if not second or behavior.read_calls(second):
        return again, False
    store.add_event(task_id, "review_unread", seq=nth, **behavior.unread_record("verifier", again=True,
                                                                              calls=len(second)))
    return dataclasses.replace(
        again, passed=False, verdict="inconclusive", failure=None,
        summary=f"the independent check reported no finding twice and read no code either time: {again.summary}"), True


def _found_check(options: Options, the_plan: Plan, text: str, repo_dir: Path) -> Options:
    """A writing task sent with no check gets the project's own (`ci.detect`, the `detect_check` setting):
    named in the plan as detected, never a person's word. One that cannot start here (`preflight`) is not
    used and is said; with none found the plan says the task will end unchecked. Never for work that
    reads, a workflow's step (its run's check is its own), or a task that was given a check."""
    if options.verify or options.run_verify or options.detected or the_plan.kind in READ_ONLY_KINDS \
            or declares_read_only(the_plan.kind, text) or not config.enabled("detect_check", os.environ):
        return options
    found = ci.detect(repo_dir)
    if found is None:
        the_plan.reasons.append("unchecked: no --verify was given and no test command was found in its manifests: "
                                "a pass rests on the worker's word only")
        return options
    command, source = found
    flight = preflight.check(command, repo_dir, asked=text)
    if not flight.ok:
        the_plan.reasons.append(f"unchecked: no --verify was given; `{command}` ({source}) was found but cannot "
                                f"start here ({clip(flight.reason(), 200, one_line=True)}): a pass rests on the "
                                "worker's word only")
        return options
    the_plan.reasons.append(f"check: no --verify was given; locks detected `{command}` from {source} and uses it "
                            "as the check")
    return dataclasses.replace(options, verify=command, detected=f"{command} ({source})")


def _independent_check(result: launch.WorkerResult, *, text: str, kind: str, cell: Cell, spec: launch.LaunchSpec,
                       workdir: Path, base: str | None, changed: Sequence[str], risk: risk_mod.Risk,
                       ledger: dict[str, Mapping[str, str]], corrections: int, launcher: Launcher, store: Store,
                       task_id: int, nth: int, say: Callable[[str], None], outgrew: bool = False,
                       registry: Mapping[str, caps.Capability] | None = None,
                       rules: Sequence[Mapping[str, Any]] = (), rows: Sequence[str] = (),
                       ahead: Ahead | None = None, impact: Sequence[str] = (),
                       index: Mapping[str, tuple[Mapping[str, Any], str]] | None = None,
                       snapshots: bool = False, sampled: str = "", generated: Sequence[str] = (),
                       instruction: str = ""
                       ) -> tuple[launch.WorkerResult, stops.Stop | None, dict[str, Mapping[str, str]], int,
                                  tuple[dict[str, str], ...]]:
    """A pass checked again by a worker that verifies the request, not the work.

    The first problems it finds earn one correction. A later round is earned by
    a problem that survived (until `MAX_CORRECTIONS`), or by progress: every
    problem of the round before fixed, and a new one a probe shows. A new problem
    found after that progress and only read from the code does not stop the work:
    the pass stands and carries it, for a person to read. Whatever is left at the
    cap stops the task for a person, its work kept. A check that could not decide
    leaves the pass standing, and says so. Work whose worker ran out of turns
    before its own check (`outgrew`) failed for room, not for a bug: the next
    attempt gets more turns on the same cell, never a stronger model.

    A correction's re-check in a worktree (`snapshots`) reads first what the correction changed since
    the snapshot the round before read (`_read_before`), the rest of the change being read already."""
    since = _read_before(store, task_id, cell, corrections, workdir if snapshots else None)
    check, vcell = _check_spec(text=text, kind=kind, cell=cell, spec=spec, workdir=workdir, base=base,
                               changed=changed, risk=risk, ledger=ledger, registry=registry, rules=rules, rows=rows,
                               running=ahead.running if ahead is not None else "", impact=impact, index=index,
                               since=since, generated=generated, instruction=instruction,
                               pitfalls=_pitfalls(store, task_id))
    needed, rule = risk_mod.verifier_rule(risk, cheap=_cheap(cell))
    say(f"locks: #{task_id} attempt {nth} passed; an independent check at {vcell.label}: "
        + (rule if needed else "a re-read of the work it already read, after a correction or for ledger rows")
        + (" (it ran beside locks' check)" if ahead is not None else ""))
    mark = time.monotonic()
    beside = ahead is not None and set(changed) <= {*ahead.changed, *ahead.tolerated} and ahead.since == since
    ran_from = ran_to = None  # the window its calls are found in, when its session is not known (not beside)
    if beside:
        assert ahead is not None
        verdict, overlapped_s = ahead.result(), ahead.beside_s
        mark, read_at = ahead.began, ahead.read_at
    else:
        if ahead is not None:
            ahead.stop()  # the check changed what it read: read the change as it stands now
        read_at = (isolate.snapshot(workdir) or "") if snapshots else ""
        ran_from = _stamp()
        verdict, overlapped_s = launcher(check), 0.0
        ran_to = _stamp()
    verdict, retried = _roomier(verdict, check, launcher)
    correct = dict(tracer_mod.criteria(workdir, text)[0]) if config.enabled("tracer", os.environ) else {}
    reasked: list[str] = []
    if correct and (missing := _correct_lines(verdict, correct)[1]):
        # It left CORRECT lines unanswered: asked once more for those alone, in a session of its own.
        reasked = missing
        again = launcher(dataclasses.replace(check, prompt=check.prompt + "\n\n" + reask_lines(missing, correct)))
        # Its reading is the first run's: the session stays the first's, whatever the re-ask did.
        verdict = dataclasses.replace(_merged(verdict, again), session_id=verdict.session_id)
    verdict = _refound(verdict, check, launcher)
    # A clean answer that read no code decided nothing: it is run once more (`_reread`).
    verdict, unread = _reread(verdict, check, launcher, store, task_id, nth, ran_from, ran_to)
    wall_s = time.monotonic() - mark
    fixing = tuple(rows)
    return _judged(result, verdict, vcell=vcell, wall_s=wall_s, overlapped_s=overlapped_s, beside=beside, risk=risk,
                   ledger=ledger, corrections=corrections, store=store, task_id=task_id, nth=nth, say=say,
                   outgrew=outgrew, rows=fixing, correct=correct,
                   recorded={**({"tracer_reasked": reasked} if reasked else {}), **({"unread": True} if unread else {}),
                       **({"retried_turns": retried} if retried else {}),
                       "worker": cell.label, **({"read_at": read_at} if read_at else {}),
                       **({"delta": {"since": since[0], "files": list(since[1])[:50], "n": len(since[1])}}
                          if since is not None else {}),
                       **({"sampled": sampled} if sampled else {})})


def _roomier(verdict: launch.WorkerResult, check: launch.LaunchSpec, launcher: Launcher
             ) -> tuple[launch.WorkerResult, int]:
    """An independent check that used all its turns before a verdict goes once more, with
    `VERIFIER_RETRY_TURNS`, in a session of its own: out of turns is room, never a finding. Both costs are
    kept; the second answer stands. The second value is the turns of the retry, 0 when there was none."""
    if verdict.passed or verdict.failure is not Failure.TURNS_EXHAUSTED:
        return verdict, 0
    turns = min(VERIFIER_RETRY_TURNS, MAX_TURNS_CEILING)
    again = launcher(dataclasses.replace(check, max_turns=turns, timeout_s=launch.timeout_for(turns)))
    return _merged(verdict, again), turns


def _undecided(verdict: launch.WorkerResult, blockers: Sequence[Any], retried: int = 0) -> str:
    """Why an independent check decided nothing, in words, "" when it decided (a pass, or a blocker)."""
    if verdict.passed or blockers:
        return ""
    why = clip(verdict.summary or "it gave no verdict", 200, one_line=True)
    if verdict.failure is Failure.TURNS_EXHAUSTED:
        why = f"it used all its turns without a verdict ({why})"
    return why + (f"; asked again with {retried} turns" if retried else "")


def _check_spec(*, text: str, kind: str, cell: Cell, spec: launch.LaunchSpec, workdir: Path, base: str | None,
                changed: Sequence[str], risk: risk_mod.Risk, ledger: Mapping[str, Mapping[str, str]],
                registry: Mapping[str, caps.Capability] | None, rules: Sequence[Mapping[str, Any]],
                rows: Sequence[str], running: str = "", impact: Sequence[str] = (),
                index: Mapping[str, tuple[Mapping[str, Any], str]] | None = None,
                since: tuple[str, Sequence[str]] | None = None,
                generated: Sequence[str] = (), instruction: str = "",
                pitfalls: Sequence[Mapping[str, Any]] = ()) -> tuple[launch.LaunchSpec, Cell]:
    """The independent check's launch: its cell, its brief and the capabilities that measure, and
    the code index (`index`: name -> read-only server and its hint) where the repository has one."""
    role = roles.internal("verifier")
    vcell = verify_cell(cell)
    # It keeps only the capabilities that measure, the work's and any the change touches: what it reports,
    # it measures.
    measures = caps.measuring(registry or {})
    measured_by = plugins.measure_hints()
    hints = {name: measured_by.get(name) or measures[name].hint
             for name in [*spec.mcp_servers, *measures] if name in measured_by or name in measures}
    measuring = {name: server for name, server in spec.mcp_servers.items() if name in hints}
    touched = caps.select({n: c for n, c in measures.items() if n not in measuring}, kind, workdir=workdir,
                          paths=changed, reading=True)
    measuring.update(touched.servers)
    hints = {name: hints[name] for name in measuring}
    for name, (server, hint) in (index or {}).items():
        measuring[name], hints[name] = server, hint
    fixing = tuple(rows)
    # The CORRECT lines of the flows the request names, each a criterion the check answers (`tracer.criteria`).
    lines = tracer_mod.criteria(workdir, text)[0] if config.enabled("tracer", os.environ) else []
    check = dataclasses.replace(
        spec, criteria=(*spec.criteria, *(cid for cid, _ in lines)),
        prompt=verifier_brief(text, kind, workdir, base, changed, list(ledger.values()), risk.reasons,
                                    rules=rules, rows=fixing, running=running, impact=impact,
                                    method=tracer_mod.verifier_lines(workdir, text, tuple(measuring))
                                    if config.enabled("tracer", os.environ) else (), since=since,
                                    generated=generated, instruction=instruction, pitfalls=pitfalls,
                                    required=[*(evidence_mod.ui_check_lines(changed, tuple(measuring))
                                          if config.enabled("ui_check", os.environ) else ()),
                                        *extensions_mod.verifier_lines(extensions_mod.applying(
                                            extensions_mod.load(home())[0], kind, changed, workdir), workdir)]),
        verdicts=fixing, verdict_words=ledger_mod.WORDS["recheck"] if fixing else (),
        cell=vcell, max_turns=VERIFIER_TURNS,
        # Its calls are never the worker's: the log keeps them under no attempt, so what a worker used
        # (`evidence.owed`, `capability_calls`, `behavior`) is read from its own calls alone.
        env=_verifier_env(spec.env),
        # Its own session, never the worker's: it reads the request and the diff, not the work's account.
        resume_session="", fork_session=False, resume_note="", persist_session=False,
        # Not the repository's settings files: hooks and rules it commits never reach the check that judges it.
        setting_sources=VERIFIER_SETTING_SOURCES,
        timeout_s=launch.timeout_for(VERIFIER_TURNS),
        model_id=models.pinned(vcell.model), permission_mode=grants.mode_for(vcell.model),
        disallowed_tools=tuple(dict.fromkeys([*spec.disallowed_tools, *launch.WRITE_TOOLS])),
        append_system_prompt="\n\n".join([roles.brief(role).system_prompt,
                                           *(f"{name}: {hint}" for name, hint in hints.items() if hint)]),
        mcp_servers=measuring,
        allowed_tools=tuple(r for r in spec.allowed_tools
                            if not r.startswith("mcp__") or r.removeprefix("mcp__") in measuring)
        + tuple(f"mcp__{name}" for name in [*touched.servers, *(index or {})]))
    return check, vcell


def _read_only(path: Path, read_from: str, store: Store, task_id: int, nth: int,
               say: Callable[[str], None]) -> list[str]:
    """What the independent check wrote in the worktree it read, put back as it was before it ran:
    its write tools are taken away, but a shell writes too, and what it wrote would be committed as
    the work. Said and kept as a `verifier_wrote` event; never a verdict. Never fails a run."""
    try:
        wrote = isolate.changed_since(path, read_from) or []
        if not wrote:
            return []
        left = isolate.put_back(path, read_from, wrote)
    except Exception:  # a guard never costs the run it guards
        return []
    store.add_event(task_id, "verifier_wrote", seq=nth, files=wrote[:200], n=len(wrote), left=left[:50])
    say(f"locks: #{task_id} the independent check wrote {len(wrote)} file(s) in the work it read; put back"
        + (f", {len(left)} could not be" if left else ""))
    return wrote


def _verifier_env(env: Mapping[str, str]) -> dict[str, str]:
    """A worker's environment for the independent check of its attempt: the same task (it starts no
    locks work), its attempt marked as the check's, which the tool-call log keeps as no attempt."""
    out = dict(env)
    if out.get("LOCKS_WORKER_ATTEMPT"):
        out["LOCKS_WORKER_ATTEMPT"] = out["LOCKS_WORKER_ATTEMPT"] + "-verify"
    return out


def _carry(blockers: Sequence[dict[str, str]]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """The blockers split by how they are known: the ones a probe shows stay blockers, the ones only
    read from the code go with the pass (a finding blocks only when it is shown). The one rule
    behind the first check's carried findings (after progress) and the late check's (a pass verdict),
    where no correction can be asked for."""
    carried = [f for f in blockers if f["evidence_class"] != "deterministic"]
    return [f for f in blockers if f not in carried], carried


def _judged(result: launch.WorkerResult, verdict: launch.WorkerResult, *, vcell: Cell, wall_s: float,
            overlapped_s: float, beside: bool, risk: risk_mod.Risk, ledger: dict[str, Mapping[str, str]],
            corrections: int, store: Store, task_id: int, nth: int, say: Callable[[str], None], outgrew: bool,
            rows: Sequence[str], recorded: Mapping[str, Any] | None = None, correct: Mapping[str, str] | None = None
            ) -> tuple[launch.WorkerResult, stops.Stop | None, dict[str, Mapping[str, str]], int,
                       tuple[dict[str, str], ...]]:
    """What the independent check's verdict does to the pass: a correction, a stop, or nothing."""
    cost = result.cost_usd + verdict.cost_usd
    shown = findings_mod.read({"findings": list(verdict.findings)})
    blockers = findings_mod.blocking(shown)
    # A CORRECT line of a flow the request names that the check says the change does not meet blocks it,
    # as a finding does; one it left unanswered is said, never taken as met.
    unmet_lines, unanswered = _correct_lines(verdict, correct or {})
    blockers += [b for b in unmet_lines if not any(findings_mod.same(b, f) for f in blockers)]
    # A row of the fix it says is still open is a problem of this change, as a finding is.
    answered = {v["id"]: v for v in verdict.verdicts if v["id"] in rows}
    blockers += [{"where": v["id"], "what": f"{v['id']} is {v['verdict'].replace('_', ' ')}: {v['proof']}",
                  "evidence_class": "deterministic" if v["proof"] else "inferential", "cause": "introduced",
                  "proof": v["proof"]}
                 for v in answered.values() if v["verdict"] != "fixed"
                 and not any(findings_mod.same({"where": v["id"], "what": v["proof"]}, b) for b in blockers)]
    if not verdict.passed and not blockers and verdict.verdict == "fail":
        blockers = [{"where": "", "what": verdict.summary or "the check failed without a finding",
                     "evidence_class": "inferential", "cause": "unknown", "proof": ""}]
    decided = verdict.passed or bool(blockers)
    still = [f for f in blockers if any(findings_mod.same(f, g) for g in ledger.values())]
    # Progress: the round before had problems and none of them is left.
    progress = corrections > 0 and not still
    blockers, carried = _carry(blockers) if progress else (blockers, [])
    undecided = _undecided(verdict, blockers, int((recorded or {}).get("retried_turns") or 0))
    store.add_event(task_id, "verified", seq=nth, cell=vcell.label, risk=risk.data(), verdict=verdict.verdict,
                    passed=not blockers and decided, findings=list(shown)[:20], blocking=len(blockers),
                    blockers=list(blockers)[:20],
                    carried=len(carried), cost_usd=verdict.cost_usd, summary=verdict.summary[:500],
                    setting_sources=list(VERIFIER_SETTING_SOURCES), round=corrections, wall_s=round(wall_s, 2),
                    duration_s=round(verdict.duration_s, 2),
                    turns=verdict.turns, **({"verdicts": list(answered.values())} if rows else {}), **(recorded or {}),
                    **({"undecided": undecided} if undecided else {}),
                    **({"tracer_unanswered": unanswered} if unanswered else {}),
                    **({"beside_check": True, "beside_check_s": round(overlapped_s, 2)} if beside else {}))
    if not decided:
        say(f"locks: #{task_id} the independent check could not decide ({undecided}); "
            "the pass stands on locks' own check")
        return dataclasses.replace(result, cost_usd=cost, evidence=result.evidence + "\n\n[independent check "
                                   f"inconclusive: {clip(verdict.summary, 300)}]"), None, ledger, corrections, ()
    if not blockers:
        if carried:
            say(f"locks: #{task_id} the earlier problems are fixed; {len(carried)} new one(s) read from the code "
                "go with the pass")
            return dataclasses.replace(
                result, cost_usd=cost, findings=(*result.findings, *carried),
                evidence=result.evidence + "\n\n[independent check: the problems it found before are fixed. "
                f"New, read from the code and not shown by a probe, for a person to read:\n"
                f"{findings_mod.text(carried)[:1500]}]"), None, ledger, corrections, ()
        return dataclasses.replace(result, cost_usd=cost), None, ledger, corrections, ()
    found = findings_mod.text(blockers)
    failure = Failure.TURNS_EXHAUSTED if outgrew else Failure.CODE_BUG
    room = " (the worker had run out of turns before checking its own work)" if outgrew else ""
    if corrections == 0 or ((still or progress) and corrections < MAX_CORRECTIONS):
        if corrections == 0 or progress:
            ledger = {findings_mod.key(f): f for f in blockers}
        say(f"locks: #{task_id} the independent check found {len(blockers)} problem(s): a correction")
        failed = dataclasses.replace(
            result, passed=False, failure=failure, cost_usd=cost,
            summary=f"the independent check found {len(blockers)} problem(s) this change caused{room}: "
                    f"{result.summary}",
            evidence=f"The independent check found:\n{found}\n\nIts probes:\n{verdict.evidence[-1500:]}")
        return failed, None, ledger, corrections + 1, tuple(blockers)
    why = (f"after {MAX_CORRECTIONS} corrections it still shows problems the earlier checks had not"
           if progress else f"the same problem survived {MAX_CORRECTIONS} corrections" if len(still) == len(blockers)
           else f"after {MAX_CORRECTIONS} corrections a problem it found before is still there, beside new ones")
    stop = stops.Stop("review", f"the independent check still finds problems; {why}", attempt=nth,
                      account=clip(found, 2000))
    failed = dataclasses.replace(result, passed=False, failure=failure, cost_usd=cost,
                                 summary=f"the independent check still finds problems{room}: {result.summary}",
                                 evidence=found)
    return failed, stop, ledger, corrections, tuple(blockers)
