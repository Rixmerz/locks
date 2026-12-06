"""What a run is given and what it hands back: `Options`, `Plan`, `Report`, and the lines that
render them (the verdict card, the proof clause), with the launcher type the loop and its helpers
share. Data and wording only: nothing here imports the loop or a module that decides."""
from __future__ import annotations

import shlex
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from locks import allow as allow_rules
from locks import isolate, launch, roles, stops
from locks import late as late_mod
from locks import points as points_mod
from locks import risk as risk_mod
from locks.adapters import Adapter, Status
from locks.classify import Classification
from locks.escalate import Decision
from locks.matrix import READ_ONLY_KINDS, Cell
from locks.store import Store
from locks.text import clip


class Cancelled(Exception):
    """Raised into a run when someone cancels it; the run stops and cleans up."""

Launcher = Callable[[launch.LaunchSpec], launch.WorkerResult]


@dataclass
class Options:
    max_attempts: int = 6
    allow_approval: bool = False
    isolate: bool = True
    verify: str | None = None
    launch_dir: Path | None = None
    #: None: the kind's own (`matrix.turns_for`).
    max_turns: int | None = None
    use_model_classifier: bool = True
    kind: str | None = None
    start: Cell | None = None
    dry_run: bool = False
    #: None reads the `livespec` setting (on by default).
    livespec: bool | None = None
    #: Permission rules a person granted the workers, e.g. `Bash(npm run build)`.
    allow_tools: tuple[str, ...] = ()
    #: The project's own rules (`grants.project_rules`) are not applied for this run (`--no-project-allow`);
    #: otherwise the `project_allow` setting decides.
    no_project_allow: bool = False
    #: None reads the `notes` setting (on by default): the project's notes in the
    #: brief, and what a passing worker learned filed into them.
    notes: bool | None = None
    #: The commit a new worktree starts from instead of HEAD: a workflow step
    #: builds on the work of the step before it.
    base: str | None = None
    #: A role a person named for this run: it runs as that role, on the kinds it takes.
    role: str | None = None
    #: Where the task may write (`locks.surfaces`): a change outside is undone and fails the attempt.
    surfaces: tuple[str, ...] = ()
    #: The role a workflow step names: used when it is in the project's team,
    #: since a definition a repository commits must not choose beyond the person's team.
    step_role: str | None = None
    #: A workflow step's part in a review ledger (`locks.ledger`): its role, round and rows.
    ledger: dict | None = None
    #: What a passing worker learned is filed in the project's notes (and engram, when
    #: writing there is on). Off for a task whose findings wait on a person's agreement.
    keep_learned: bool = True
    #: Bring the person's uncommitted changes into a new worktree: work the task
    #: builds on that no commit holds yet.
    carry: bool = False
    #: Directories beside the work a worker may read and use (a sibling repository).
    add_dirs: tuple[str, ...] = ()
    #: Servers the task needs up, `command@port`, started and stopped by locks
    #: around the run (`locks.services`): the person's flag, never a file's.
    services: tuple[str, ...] = ()
    #: A workflow run's check, for a step classified when it runs: it becomes the
    #: step's `verify` only when the step turns out to write.
    run_verify: str | None = None
    #: A plan step a workflow fans out over: its pass carries the parts and their contract.
    parts: bool = False
    #: A workflow's integrate step: the parts' branches it joins, in the plan's order
    #: (`{part, task, branch}` each), and the contract they keep.
    integrate: dict | None = None
    #: The files the change a step reads touches (a review's diff): capabilities about
    #: them join it (`Capability.touches`).
    touches: tuple[str, ...] = ()
    #: A workflow step a blind review of its change waits on: that review reads the
    #: request and the diff as the independent verifier would, so the verifier is not
    #: run twice on the same work (`workflows.reviewed_next`).
    reviewed_next: bool = False
    #: The session's word that the task is one piece (`--whole`): out of turns, it gets more.
    whole: bool = False
    #: A TRACER slice (`ready: tracer` on its step): its Definition of Ready is read before any worker.
    ready: str | None = None
    #: What follows a run's ending (filing what it learned, the late independent check) goes on
    #: in a child process, so the command that started it returns at its ending (`locks run`,
    #: `run-queued`). Off, it runs in this process before `run` returns (tests, the bench).
    detach_after: bool = False
    #: A resume's account of where it starts and why (`cli.resume_line`), said in its plan.
    resume_why: str = ""
    #: The loop this task is a round's step of (`locks.loops`): its tools that act are
    #: held by the loop's mode and rules in `locks.mcp_guard`.
    loop: str | None = None
    #: A workflow step a later step forks (`locks.trunks`): its role goes in its brief, never
    #: in its system prompt, which every fork of it would keep.
    trunk_for: bool = False
    #: The trunk this step's first attempt forks (`trunks.source`: its task, step and session),
    #: or why there is none (`missing`).
    trunk: dict | None = None
    #: The orchestrating session this task's first attempt forks (`locks run --fork-session`,
    #: `host_fork.source`: its id), or why there is none (`missing`).
    host_fork: dict | None = None
    #: Where the check came from when no `--verify` was given and locks found one (`ci.detect`): "" when
    #: the check was given. Never stored: a resume finds it again.
    detected: str = ""

    def stored(self) -> dict:
        """What a resumed run is started with again, as the task's `options`. A run
        in the checkout itself resumes there: in a worktree it could not see the
        uncommitted work it was continuing."""
        values = {"verify": None if self.detected else self.verify, "kind": self.kind,
                  "allow_approval": self.allow_approval, "allow_tools": list(self.allow_tools),
                  "no_project_allow": self.no_project_allow,
                  "livespec": self.livespec, "no_isolate": not self.isolate, "role": self.role,
                  "step_role": self.step_role, "surfaces": list(self.surfaces),
                  "ledger": self.ledger, "add_dirs": list(self.add_dirs), "services": list(self.services),
                  "run_verify": self.run_verify, "parts": self.parts, "integrate": self.integrate,
                  "touches": list(self.touches), "reviewed_next": self.reviewed_next, "whole": self.whole,
                  "ready": self.ready,
                  # What `flow.queued_options` reads back: a resume stored without them lost them
                  # for every resume after it (a step's start cell, its turns, its base commit).
                  "start": self.start.label if self.start else None, "max_turns": self.max_turns,
                  "base": self.base, "carry": self.carry, "loop": self.loop,
                  "trunk_for": self.trunk_for, "trunk": self.trunk, "host_fork": self.host_fork,
                  "max_attempts": self.max_attempts if self.max_attempts != Options.max_attempts else None}
        kept = {k: v for k, v in values.items() if v not in (None, [], False)}
        if not self.keep_learned:
            kept["keep_learned"] = False  # a task whose findings wait on a person's word
        if self.livespec is False:
            kept["livespec"] = False  # a person's --no-livespec, not the setting's default
        return kept


@dataclass
class Plan:
    kind: str
    classification: Classification
    ladder: tuple[Cell, ...]
    start: Cell
    reasons: list[str]
    capabilities: tuple[str, ...]
    #: What adopted neighbours said before the first attempt, for the brief.
    context: tuple[str, ...] = ()
    neighbours: tuple[Status, ...] = ()
    #: The adopted neighbours that are present, with their status.
    active: tuple[tuple[Adapter, Status], ...] = ()
    #: The project's notes the workers are shown.
    notes: tuple[dict, ...] = ()
    #: The role the workers run as, and the team it came from.
    role: roles.Role | None = None
    team: str = ""
    role_why: str = ""
    #: How much the change can hurt, from the request; attempts may raise it.
    risk: risk_mod.Risk = field(default_factory=risk_mod.Risk)
    #: The turns the first attempt starts with when history raised them; None: the kind's own.
    turns: int | None = None
    #: The task's size on the Fibonacci scale, from what the plan knows (`locks.points`).
    points: points_mod.Score = field(default_factory=lambda: points_mod.Score(1))
    #: What it took from the standard of its band (`locks.standards`): None outside a repository.
    standard: dict | None = None
    #: The rung its first try races beside the start (`race_cell`): None when it does not.
    race: Cell | None = None
    #: The arm of a probation trial it starts in (`trust.probation_arm`): None outside one.
    probation: dict | None = None
    #: The candidate notes its brief left out by their trial (`notes.arms`).
    withheld: tuple[int, ...] = ()
    #: What the plan steps before it in its workflow run said could go wrong (`methods.run_risks`),
    #: for its independent check, as where to probe.
    seen_risks: tuple[str, ...] = ()
    #: The order its notes came in when the code and the words found different ones (`notes.recall_arm`).
    recalled: dict | None = None
    #: Lines of the plan this repository already heard today (`said_today`): kept, not shown again.
    quiet: frozenset[str] = frozenset()
    #: What the neighbours' indexes held on the request, read by locks and briefed as data
    #: (`Livespec.dossier`): its size in characters, the symbols and the specs it carried.
    dossier: dict[str, int] | None = None
    #: The dossier's text, kept apart from `context`: a task's first brief carries it or not by the
    #: dossier trial (`locks.dossier`), and a task's `dossier` stats say what it would carry.
    dossier_text: str = ""
    #: The start raised one rung on this repository's record of the task's shape (`locks.predict`), with
    #: its evidence; None when the start came from the rules alone.
    predicted: dict[str, Any] | None = None
    #: The extensions this task takes (`locks.extensions`), by their trials, and the arms each drew.
    extensions: tuple[Any, ...] = ()
    extension_arms: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class WorkerSession:
    """The last attempt's Claude Code session, as the next attempt may continue it."""
    #: The session id; "" when none was kept (not in a worktree, or the CLI gave none).
    id: str
    #: What ran it: the model id a person pinned, else the alias.
    model: str
    cell: Cell
    attempt: int


def in_place_files(names: Sequence[str], changed: Sequence[str]) -> dict[str, list[str]]:
    """The changed files of a run with no worktree, grouped by the checkout (one of `names`, the
    path from the folder it started in) that holds them; files in none of them are under the
    folder itself, "(the folder)". Only the checkouts that changed."""
    found: dict[str, list[str]] = {}
    for path in changed:
        owner = next((n for n in sorted(names, key=len, reverse=True) if path.startswith(n + "/")), "(the folder)")
        found.setdefault(owner, []).append(path)
    return dict(sorted(found.items()))


#: The most plan reasons `locks run` prints for a task; the rest by count (`locks show N` has them all).
PLAN_REASONS_SHOWN = 3
#: The most characters of a writing worker's answer `locks run` prints; the rest is kept whole on the task.
REPORT_ANSWER_SHOWN = 800


@dataclass
class Report:
    task_id: int | None
    status: str
    plan: Plan
    cells: list[str] = field(default_factory=list)
    #: The model that served each attempt, as the CLI reported it ("" when it did not).
    served: list[str] = field(default_factory=list)
    moves: list[str] = field(default_factory=list)
    #: Each move's full account: where it went, along which dial, and why.
    decisions: list[Decision] = field(default_factory=list)
    final_cell: str | None = None
    cost_usd: float = 0.0
    branch: str | None = None
    summary: str = ""
    impact: list[str] = field(default_factory=list)
    #: What the task changed, from git — never from the worker.
    changed: list[str] = field(default_factory=list)
    #: Files locks' own check wrote in the worktree (`isolate.rewritten`): committed as its output, and said.
    check_output: list[str] = field(default_factory=list)
    #: Files that exist only because locks' own check ran (created by it, untracked before it): taken out
    #: of the worktree, never committed with the work (`isolate.made_by_check`).
    check_made: list[str] = field(default_factory=list)
    #: Committed build folders the check rebuilt, put back as at the base (`isolate.restore_built`): by
    #: folder, the files that differed. The branch keeps the source alone; whoever merges rebuilds.
    rebuilt: dict[str, int] = field(default_factory=dict)
    #: Whether it worked in a worktree; outside one, its changes are in the checkout.
    isolated: bool = False
    #: The checkouts, by name from the folder the run started in, that a run with no worktree changed in
    #: place: a folder that holds several repositories is no checkout, and has none per repository.
    in_place: list[str] = field(default_factory=list)
    #: What checked the work it left: "locks" (its check, or `--verify`, passed), "worker"
    #: (only the worker's own check, not re-run by locks), or "" (nothing passed).
    checked: str = ""
    #: The commit its kept branch ends on.
    commit: str | None = None
    #: Why it stopped short of a pass, and who made that call.
    stop: stops.Stop | None = None
    #: Earlier copies of this task, same text, taken off the board by its pass.
    superseded: list[int] = field(default_factory=list)
    #: What the passing worker answered for each criterion `S#` of the request: id, met, evidence.
    criteria: tuple[dict[str, Any], ...] = ()
    #: What the passing worker learned, and where each fact was filed in the notes.
    learned: tuple[str, ...] = ()
    noted: list[dict] = field(default_factory=list)
    #: Its independent check runs after this ending (`late_verifier`): a blocker it shows reopens it.
    late_check: bool = False
    #: Rules the passing worker says a failing check of this task showed (`notes.CONSTRAINT`).
    constraints: tuple[str, ...] = ()
    #: A passing plan's parts and the contract they keep, for the workflow step that fans out over it.
    parts: tuple[dict, ...] = ()
    contract: str = ""
    #: Things a pass carries that a person should read: a refusal that stopped nothing (`escalate.refusal_warning`).
    warnings: list[str] = field(default_factory=list)
    #: Security problems the passing worker named (`alerts`), secrets masked.
    alerts: list[str] = field(default_factory=list)
    #: locks' check failed only as it does at the base (`Baseline.found`): what it found, else None.
    preexisting: dict[str, Any] | None = None
    #: What locks' passing check proves (`_prove`): "fixed" (failed at the base, passes now), "green" (passed
    #: at both), "failing_at_base" (it still fails, only as at the base: `preexisting`), "" when unproven.
    proof: str = ""
    #: The check locks ran ("" when none was given or found), and where it came from when locks found it.
    check: str = ""
    detected: str = ""
    #: The independent check was left out because locks' check proved the fix (`needs_verifier`'s `proven`).
    proven: bool = False
    #: The rule (`risk.verifier_rule`) that ran the independent check or left it out, in its words.
    verifier_rule: str = ""
    #: The store's number of the run's first attempt: a resume's attempts go on from the task's last, not from 1.
    first_attempt: int = 1
    #: Why the passing worker never ran its own check (out of turns, refused), when locks' passed in its place.
    unchecked: str = ""

    @property
    def check_state(self) -> str:
        """`failing_at_base` for a task that ended `done` while locks' check still fails as it did at the base
        (the work stands, the failures predate it, and no check passed), else "": the machine-readable half of
        `status_word`, kept on the `finished` event and every JSON that carries a task's ending."""
        return PROOF_STILL if self.status == "done" and self.proof == PROOF_STILL else ""

    def status_word(self) -> str:
        """The status as a headline says it: "done", or `stops.STILL_FAILING_STATUS` when the check still fails."""
        return stops.status_word(self.status, self.check_state)

    def checked_text(self) -> str:
        """What checked the work, said as it is: "unverified" only when no check locks ran passed."""
        if self.checked == "locks":
            if self.proof == PROOF_STILL:
                return "locks' own check still FAILS, as it did at the base: not a passing check"
            how = {PROOF_FIXED: ", which failed at the base and passes now",
                   PROOF_GREEN: ", which was green before and after (no regression, no proof the change works)"
                   }.get(self.proof, "")
            return "checked by locks' own run of its check" + (
                f" `{self.check}`, detected: no --verify was given" if self.detected else "") + how
        if self.checked == "worker":
            return f"{UNCHECKED}; the worker's own check was not re-run by locks"
        return "unverified"

    def text(self) -> str:
        # Warnings first; a task's reasons past the first few are counted, and `locks show N` keeps them all.
        # A dry run has no task to show them from, so it says them all.
        heard = [r for r in self.plan.reasons if r not in self.plan.quiet]
        ordered = [*warnings(heard), *(r for r in heard if not r.startswith(WARNINGS))]
        shown = ordered if self.task_id is None else ordered[:PLAN_REASONS_SHOWN]
        start = f"start {self.plan.start.label}" + "".join(f"\n  · {r}" for r in shown)
        if len(ordered) > len(shown):
            start += f"\n  · {len(ordered) - len(shown)} more reason(s): `locks show {self.task_id}` has them"
        lines = [
            f"task #{self.task_id}: {self.status_word()}" if self.task_id else f"plan: {self.status}",
            f"kind {self.plan.kind} ({self.plan.classification.source}: {self.plan.classification.reason})",
            f"ladder {' → '.join(c.label for c in self.plan.ladder)}",
            start,
        ]
        if self.plan.role is not None:
            lines.append(f"role {self.plan.role.name} ({self.plan.role.scope}) of the {self.plan.team} team: "
                         f"{self.plan.role_why}")
        lines.append(f"risk {self.plan.risk.tier}" + (f": {'; '.join(self.plan.risk.reasons)}"
                                                      if self.plan.risk.reasons else ""))
        lines.append(f"points {self.plan.points.line()}")
        lines += [line for status in self.plan.neighbours if (line := status.line()) not in self.plan.quiet]
        if self.plan.quiet:
            lines.append(f"({len(self.plan.quiet)} note(s) this repository already heard today left out: "
                         f"`locks show {self.task_id}` keeps them)")
        if self.task_id is None:
            # A dry run shows what the first worker would be handed.
            lines += self.plan.context
            if self.plan.dossier_text:
                lines.append(self.plan.dossier_text)
        if self.plan.capabilities:
            lines.append(f"capabilities {', '.join(self.plan.capabilities)}")
        for i, (cell, move) in enumerate(zip(self.cells, [*self.moves, ""], strict=False), 1):
            model = self.served[i - 1] if i <= len(self.served) and self.served[i - 1] else ""
            lines.append(f"attempt {i + self.first_attempt - 1} {cell}" + (f" [{model}]" if model else "")
                         + (f" → {move}" if move else ""))
            if i <= len(self.decisions):
                d = self.decisions[i - 1]
                lines += [f"    · {line}" for line in d.because[1:]]
                lines += [f"    · skipped {line}" for line in d.skipped]
        if self.final_cell:
            lines.append(f"{'done at' if self.check_state else 'passed at'} {self.final_cell}"
                         + (", its check still failing as at the base" if self.check_state else ""))
        if self.cost_usd:
            lines.append(f"cost ${self.cost_usd:.2f}")
        if self.task_id and self.plan.kind not in READ_ONLY_KINDS:
            more = len(self.changed) - 8
            shown = ", ".join(self.changed[:8]) + (f" and {more} more" if more > 0 else "")
            lines.append(f"changed (from git): {shown or 'nothing'}")
            if self.check_output:
                more = len(self.check_output) - 8
                wrote = ", ".join(self.check_output[:8]) + (f" and {more} more" if more > 0 else "")
                lines.append(f"written by the check itself ({len(self.check_output)}, committed as its output; "
                             f"a check that rewrites tracked files may give other files in your checkout): {wrote}")
            if self.check_made:
                more = len(self.check_made) - 8
                made = ", ".join(self.check_made[:8]) + (f" and {more} more" if more > 0 else "")
                lines.append(f"made by the check itself, not committed ({len(self.check_made)}): {made}; they exist "
                             "only because the check ran")
            if self.rebuilt:
                folders = ", ".join(f"{folder}/ ({n} file{'s' if n != 1 else ''})"
                                    for folder, n in sorted(self.rebuilt.items()))
                lines.append(f"build output left as at the base, not committed: {folders}; the check passed on "
                             "the build it made, so rebuild after merging")
        at = f" (commit {self.commit[:12]})" if self.commit else ""
        if self.branch and self.status == "cancelled":
            lines.append(f"branch {self.branch} keeps what it did before the cancel, unverified: "
                         f"`git diff HEAD...{self.branch}` shows it; `git branch -D {self.branch}` drops it")
        elif self.branch and self.status == "done":
            lines.append(f"branch {self.branch}{at} — review it, then merge it; your checkout has none of it until "
                         f"then; {self.checked_text()}")
            if self.late_check:
                lines.append("its independent check is still running, after this ending: "
                             f"`{late_mod.command(self.task_id)}` returns its verdict (exit 0 passed, 1 failed, "
                             "6 still running); a problem it shows reopens the task, queues a fix "
                             "worker for it on its own and reaches this session as a new ending")
        elif self.branch:
            then = ("decide the open point, then merge it" if self.stop is not None and self.stop.cause == "decision"
                    else f"or `locks resume {self.task_id}` once the block is cleared")
            lines.append(f"branch {self.branch}{at} keeps this task's work, {self.checked_text()}: review it with "
                         f"`git diff HEAD...{self.branch}`, {then}")
        elif self.task_id and self.changed and not self.isolated:
            # No worktree (asked for, or a folder that is no checkout): there is no
            # branch to review, the files themselves are the work.
            if self.in_place:
                counts = ", ".join(f"{name} ({len(files)} file{'s' if len(files) != 1 else ''})"
                                   for name, files in in_place_files(self.in_place, self.changed).items())
                lines.append(f"these changes are in your checkouts, repository by repository: {counts}; the run had "
                             f"no worktree (it started in a folder that holds several repositories), so none of them "
                             f"has a branch to review or merge; {self.checked_text()}")
            else:
                lines.append(f"these changes are in your checkout (the run had no worktree), {self.checked_text()}")
        elif self.task_id and self.status != "done" and self.changed:
            lines.append("nothing of it was kept")
        if said := preexisting_line(self.preexisting):
            lines.append(said)
        if self.proof in (PROOF_FIXED, PROOF_GREEN):
            lines.append(proof_line(self.proof, {"command": self.check}))
        if self.status == "done" and not self.check and self.plan.kind not in READ_ONLY_KINDS and self.changed:
            lines.append(f"{UNCHECKED}: no --verify was given and none was found in the project's manifests, so "
                         "nothing ran the tests; give one with `--verify`")
        lines += self.impact
        if self.superseded:
            lines.append("off the board: " + ", ".join(f"#{i}" for i in self.superseded)
                         + ", earlier copies of this task that had stopped")
        lines += [f"⚠ security: {alert}" for alert in self.alerts]
        lines += [f"⚠ {warning}" for warning in self.warnings]
        if self.noted:
            lines.append("notes: " + "; ".join(
                f"{'kept' if n['new'] else 'already known as'} #{n['id']} [{n['topic']}] {n['title']}"
                for n in self.noted))
        if self.summary:
            # A reading kind's report is its deliverable, whole; a writing worker's answer is cut, its rest kept.
            if self.task_id is None or self.plan.kind in READ_ONLY_KINDS or len(self.summary) <= REPORT_ANSWER_SHOWN:
                lines.append(self.summary)
            else:
                lines.append(clip(self.summary, REPORT_ANSWER_SHOWN))
                lines.append(f"the worker's whole answer is kept on the task: `locks show {self.task_id}` prints it")
        if self.stop is not None and self.task_id:
            lines.append(f"stopped by {stops.WHO.get(self.stop.who, self.stop.who)}: {stops.what_to_do(self.stop)}")
            command = stops.next_step(self.task_id, self.stop)
            if command:
                lines.append(f"  {command}")
            rules = self.stop.allow or allow_rules.from_refusals(self.stop.denied)
            if self.stop.cause == "permission" and rules:
                lines.append("  or, for every task in this repository: locks allow "
                             + " ".join(shlex.quote(r) for r in rules))
        return "\n".join(lines)


def _launch(launcher: Launcher, spec: launch.LaunchSpec, runner: launch.Stoppable) -> launch.WorkerResult:
    if launcher is launch.run:
        return launch.run(spec, runner=runner)
    return launcher(spec)


#: How the plan's reasons a person should hear before the work starts begin: what
#: the task needs and workers lack, and what stopped workers here before.
WARNINGS = ("this task needs", "this task mentions", "this task spans", "workers here were refused before", "task #",
            "CI also runs", "this task's check", "base: ", "this task's surfaces leave out")


def warnings(reasons: Sequence[str]) -> list[str]:
    return [r for r in reasons if r.startswith(WARNINGS)]


#: The most of one criterion's evidence a verdict keeps.
CRITERION_EVIDENCE = 240


def verdict_card(store: Store, task_id: int, report: Report, options: Options, verifying: bool) -> dict[str, Any]:
    """What the passing work was held to, kept with its ending so the session that sent it
    reads the verdict instead of re-reading the code: each criterion `S#` the worker
    answered with its evidence, the repository's check that locks ran (never the worker's
    word), the independent check's outcome or why it did not run, and how many attempts it
    took. Read from locks' records and git only."""
    verified = store.last_event(task_id, "verified")
    if verified is not None:
        data = verified["data"] or {}
        independent = {"ran": True, "passed": bool(data.get("passed")), "blocking": int(data.get("blocking") or 0),
                       **({"undecided": str(data["undecided"])} if data.get("undecided") else {}),
                       # CORRECT lines of the request's flows it left unanswered: no one checked them.
                       **({"unchecked": list(data["tracer_unanswered"])} if data.get("tracer_unanswered") else {}),
                       # It reported no finding twice and read no code either time (`_reread`): it decided nothing.
                       **({"unread": True} if data.get("unread") else {})}
    elif (skipped := store.last_event(task_id, "verifier_sampled")) is not None:
        # Its cell's record earned skip-lot sampling (`locks.trust`), and this pass was not drawn.
        independent = {"ran": False, "sampled": True, "every": int((skipped["data"] or {}).get("every") or 1),
                       "why": str((skipped["data"] or {}).get("why") or "")}
    elif store.last_event(task_id, "verifier_deferred") is not None:
        # The late check (`late_verifier`): it runs after this ending, on the kept branch.
        independent = {"ran": False, "late": True,
                       "why": "it runs after this ending; a blocker it shows reopens the task as review "
                              "and queues its fix"}
    elif options.reviewed_next:
        independent = {"ran": False, "why": "a blind review step of this workflow reads the change next"}
    elif not verifying:
        independent = {"ran": False, "why": "it changed nothing to check, or the verifier is off"}
    elif report.proven:
        independent = {"ran": False, "proven": True,
                       "why": report.verifier_rule or f"its risk ({report.plan.risk.tier}) comes from the request's "
                       "words and paths alone, and locks' check failed at the base and passes now: that proof "
                       "stands in for it"}
    else:
        independent = {"ran": False, "why": report.verifier_rule
                       or f"its risk ({report.plan.risk.tier}) does not call for one"}
    return {
        "criteria": [{"id": str(c.get("id")), "met": bool(c.get("met")),
                      "evidence": " ".join(str(c.get("evidence") or "").split())[:CRITERION_EVIDENCE]}
                     for c in report.criteria if isinstance(c, Mapping)],
        "check": _check_card(options.verify, report.preexisting,
                             store.last_event(task_id, "check_repeated"), report.proof,
                             options.detected) if options.verify else None,
        **({"no_check": UNCHECKED} if not options.verify and report.plan.kind not in READ_ONLY_KINDS else {}),
        "independent": independent,
        "attempts": len(report.cells),
        **({"unchecked": f"the worker never ran its own check ({report.unchecked}); locks' check passed in its "
                         "place, so its criteria are its word alone"} if report.unchecked else {}),
    }


#: What a pass says when no check ran but the worker's own words: locks was given none and found none.
UNCHECKED = "unchecked: the worker's word only"

#: What a verdict card says of a check that fails only as it does at the base.
FAILING_AT_BASE = "failing at base, unchanged"


def proof_line(proof: str, check: Mapping[str, Any]) -> str:
    """The one clause of a verdict that says what the check proved, in the same words everywhere."""
    command = check.get("command") or "its check"
    if proof == PROOF_STILL:
        return (f"locks' check `{command}` FAILS, as it did at the base: {check.get('failures')} failure(s) predate "
                "the work, so this is not a passing check")
    if proof == PROOF_FIXED:
        return f"locks' check `{command}` failed at the base and passes now: the change fixed it"
    if proof == PROOF_GREEN:
        return (f"locks' check `{command}` passed at the base and passes now: no regression, and no proof the change "
                "works")
    return f"locks' check `{command}` passed"


def _check_card(command: str, found: Mapping[str, Any] | None,
                repeated: Mapping[str, Any] | None = None, proof: str = "", detected: str = "") -> dict[str, Any]:
    """The verdict card's check, in one of three states (`proof`): `fixed` (it failed at the base and passes),
    `green` (it passed before and after), `failing_at_base` (it still fails, with the failures the base has:
    the work stood, but the check did not pass, `passed` is false and `stood` says it was no stop). No
    state when the base could not tell. Work that fixes a flake says how many runs it passed (`runs`)."""
    runs = {"runs": int((repeated.get("data") or {}).get("runs") or 1)} if repeated else {}
    runs |= {"detected": detected} if detected else {}
    if not found:
        return {"command": command, "passed": True, **runs, **({"proof": proof} if proof else {})}
    return {"command": command, "passed": False, "stood": True, "proof": PROOF_STILL, **runs,
            "state": FAILING_AT_BASE, "base": str(found.get("base") or ""),
            "failures": int(found.get("n") or 0), "fixed": int(found.get("fixed") or 0)}


def _realized(store: Store, task_id: int, report: Report, workspace: isolate.Workspace | None,
              wall_s: float) -> points_mod.Score:
    """The size the task turned out to be, from what git and its attempts measured: the files it
    changed, the lines its kept branch holds (none counted without one), every attempt's turns,
    and the wall time of this run and the ones before it."""
    attempts = store.attempts(task_id)
    lines = None
    if workspace is not None and report.branch:
        counted = isolate.numstat(workspace.repo_dir, workspace.base, report.branch)
        lines = sum(n for n, _ in counted) if counted is not None else None
    before = sum(float(e["data"].get("wall_s") or 0) for e in store.events_of(task_id, "finished"))
    return points_mod.realized(files=len(report.changed), lines=lines,
                               turns=sum(int(a["turns"] or 0) for a in attempts),
                               minutes=(before + wall_s) / 60, attempts=len(attempts))


def preexisting_line(found: Mapping[str, Any] | None) -> str:
    """The report's line for a check whose failures were all there before the work."""
    if not found:
        return ""
    fixed, n, command = int(found.get("fixed") or 0), int(found.get("n") or 0), found.get("command")
    failures = f"{n} failure{'' if n == 1 else 's'}"
    # "its 1 failure here was there", "its 3 failures here were all there": the verb agrees with the count.
    were = "was" if n == 1 else "were all"
    # The work stood, and the check did not pass: said so, never as a passing check.
    verdict = "; the check still FAILS, so it is not a pass of the check"
    if known := found.get("known_at"):
        return (f"`{command}` fails with {failures}, all in the last known base result at {str(known)[:12]} (this "
                "task's base run could not tell): they were there before this work, not caused by it"
                + (f", and {fixed} more that failed then pass now" if fixed else "") + verdict)
    if not fixed:
        return (f"`{command}` fails at the base too, with the same {failures}: they were there before this work, "
                "not caused by it" + verdict)
    return (f"`{command}` fails at the base too: its {failures} here {were} there before this work, not caused "
            f"by it, and {fixed} more that failed at the base pass now" + verdict)


PROOF_FIXED, PROOF_GREEN, PROOF_STILL = "fixed", "green", "failing_at_base"
