"""The plan of a task, made before any attempt: its kind (rules, then Haiku for the rest), the team and
the role that fills it, the neighbours' indexes brought current, the cell it starts on, the
capabilities handed to it, the risk and the size it is expected to be, and every note the plan says
of what it found. Classification and reads only: no worker runs here."""
from __future__ import annotations

import concurrent.futures
import contextlib
import hashlib
import os
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from locks import allow as allow_rules
from locks import capabilities as caps
from locks import ci, config, grants, habits, isolate, models, notes, repo, roles, runtime, standards, teams, trust
from locks import dossier as dossier_mod
from locks import extensions as extensions_mod
from locks import points as points_mod
from locks import predict as predict_mod
from locks import risk as risk_mod
from locks import specs as specs_mod
from locks import surfaces as surfaces_mod
from locks import tracer as tracer_mod
from locks.adapters import ABSENT, UNREADABLE, Adapter, Status, default_adapters
from locks.adapters.livespec import is_test_path
from locks.checking import FLAKE_FIX_RUNS, flake_fix_runs, known_flaky
from locks.classify import Classification, by_rules, classify, narrow, opens_with_change
from locks.matrix import PROBATION, READ_ONLY_KINDS, ladder_for, reach
from locks.needs import _beside_ci, _unmeasured, _unmet, asks_to_browse, declares_read_only
from locks.reporting import Options, Plan
from locks.sessions import TURN_HISTORY, turns_from_history
from locks.starting import _index_of, choose_start, race_cell
from locks.store import Store, home
from locks.text import clip
from locks.worktrees import _spans, touched_paths

#: A task this large (points) starts on more turns after one earlier task of its kind here outgrew
#: them, not two: a large first try that runs out costs the most to repeat.
LARGE_POINTS = 8


def adopted(options: Options, adapters: Sequence[Adapter] | None) -> list[Adapter]:
    if adapters is not None:
        return list(adapters)
    return default_adapters(os.environ, livespec=options.livespec)


def _bring_current(adapter: Adapter, status: Status, repo_dir: Path, options: Options,
                   say: Callable[[str], None] | None) -> tuple[Status, list[str]]:
    """An adopted neighbour's index made current before the worker starts: built or refreshed and
    waited for up to the person's `livespec_wait`, so the worker orients by it; started in the
    background when that is 0 or the neighbour has no way to wait. The status afterwards, and what
    the plan says. Past the wait the task starts without the index, said, and the index keeps building."""
    # An unreadable index (a `group_db` with no `project` table, issue #123) is rebuilt as a
    # missing one is: a worker briefed on it would get nothing from it.
    missing = (status.state in (ABSENT, UNREADABLE) and getattr(adapter, "indexes", True)
               and getattr(adapter, "indexable", lambda _d: True)(repo_dir) and adapter.server() is not None)
    if not (missing or status.stale):
        return status, []
    what = "index" if missing else "refresh"
    meanwhile = "this task runs without it" if missing else "this task uses the index as it is"
    failed = getattr(adapter, "last_failure", lambda _d: None)(repo_dir)
    if failed:
        # Said once: a failure every plan repeats until the checkout moves is noise.
        if options.dry_run or not getattr(adapter, "failure_said", lambda _d: False)(repo_dir):
            return status, [f"{adapter.name}: its last index here failed ({clip(failed, 160)}); not "
                            f"tried again until the checkout moves; {meanwhile}"]
        return status, []
    if adapter.server() is None:
        return status, [f"{adapter.name}: cannot {what} here; {meanwhile}"]
    wait_s = config.livespec_wait(os.environ)
    ensure = getattr(adapter, "ensure_fresh", None) if wait_s > 0 else None
    if options.dry_run:
        where = f"before the worker starts (waits up to {wait_s} s)" if ensure else "in the background"
        return status, [f"{adapter.name}: would {what} {where}"]
    if ensure is not None:
        done = ensure(repo_dir, wait_s, say=say)
        return adapter.inspect(repo_dir), [line for found in done if (line := found.line())]
    if adapter.refresh_in_background(repo_dir, home() / f"{adapter.name}-index.log"):
        return status, [f"{adapter.name}: {what}ing in the background; {meanwhile}"]
    return status, [f"{adapter.name}: already {what}ing in the background; {meanwhile}"]


#: Kinds whose worker reads and answers: one given a request that orders a change cannot do it.
_READING_KINDS = frozenset({"chat", "explore", "review-routine", "review-critical"})


def _caller_kind(options: Options, text: str) -> Classification:
    """The kind a caller passed with `--kind`. A reading kind given a request that opens with a verb of
    change ("Implement the export…") is widened to `implement`, said in the plan: its worker could only
    stop on the change it was refused. A tag in the text is the person's word and keeps it; so does a
    request that says it changes nothing, a question, and a workflow step, whose definition chose it."""
    given = Classification(str(options.kind), "medium", "rule", "chosen by the caller")
    if (given.kind not in _READING_KINDS or options.step_role or options.ledger is not None or options.touches
            or not opens_with_change(text) or text.rstrip().endswith("?")
            or declares_read_only(given.kind, text)
            or ((tagged := by_rules(text)) is not None and tagged.reason.startswith("tagged"))):
        return given
    return Classification("implement", "medium", "rule",
                          f"--kind {given.kind} widened to implement: the request opens with a change, "
                          "and a reading worker cannot make one")


def plan(text: str, repo_dir: Path, store: Store, options: Options, registry: Mapping[str, caps.Capability],
         *, classifier: Callable[[str], Classification] | None = None,
         adapters: Sequence[Adapter] | None = None, say: Callable[[str], None] | None = None) -> Plan:
    catalog = roles.load()
    team, members, team_notes = _team(options, repo.key(repo_dir), catalog)
    covered = roles.kinds_of(members)

    def classified() -> Classification:
        if options.kind:
            return narrow(_caller_kind(options, text), covered)
        if classifier is not None:
            return narrow(classifier(text), covered)
        return classify(text, use_model=options.use_model_classifier, cwd=home(), kinds=covered)

    # The kind and the neighbours' indexes are found side by side: neither needs the other, and each
    # waits on a process (Haiku's answer, ~4 s; an index built or refreshed, up to `livespec_wait`).
    # A real plan took 13.7 s doing them one after the other.
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(classified)
        brought = [(adapter, *_bring_current(adapter, adapter.inspect(repo_dir), repo_dir, options, say))
                   for adapter in adopted(options, adapters)]
        classification = pending.result()
    kind = classification.kind

    neighbour_notes: list[str] = []
    statuses: list[Status] = []
    active: list[tuple[Adapter, Status]] = []
    context: list[str] = []
    dossier_stats: dict[str, int] | None = None
    raise_rungs, critical = 0, False
    # The symbols the request reaches, when an index could say: None when none could.
    reached: int | None = None
    for adapter, status, index_notes in brought:
        neighbour_notes += index_notes
        statuses.append(status)
        if not status.present:
            continue
        active.append((adapter, status))
        briefing = adapter.brief(text, repo_dir, status)
        context += briefing.lines
        raise_rungs = max(raise_rungs, briefing.raise_rungs)
        critical = critical or briefing.critical
        if briefing.reached is not None:
            reached = max(reached or 0, briefing.reached)
        neighbour_notes += briefing.reasons

    if critical and kind == "review-routine" and (not covered or "review-critical" in covered):
        kind = "review-critical"
        neighbour_notes.append("the code under review implements a critical spec: reviewed as critical")
    role, why = roles.pick(kind, members, repo_dir)
    neighbour_notes += team_notes
    risk = risk_mod.of_request(text, kind)
    size = points_mod.of_request(text, kind, risk, surfaces=options.surfaces, reached=reached, where=repo_dir)
    size = points_mod.corrected(size, kind, *standards.size_ratio(store, repo.key(repo_dir), kind))
    if role is not None:
        missing = [s for s in (*role.skills, *role.on_demand) if roles.find_skill(s) is None]
        if missing:
            neighbour_notes.append(f"role {role.name}: skill(s) {', '.join(missing)} not found; put each in "
                                   f"{home() / 'skills'}/<name>/SKILL.md or install it for Claude Code")
        absent = [c for c in role.capabilities if c not in registry and c not in {a.name for a, _ in active}]
        if absent:
            neighbour_notes.append(f"role {role.name}: capability {', '.join(absent)} is not in your registry "
                                   "or an adopted neighbour here; the workers run without it")
    if len(text) >= points_mod.LONG_CHARS and size.points > points_mod.on_scale(0):
        # Said so a session can trim it: length alone moves a request up the scale (issue #118).
        neighbour_notes.append(f"its length ({len(text):,} characters) adds to its size ({size.points} points), "
                               "and the size can raise where it starts: a shorter request may start lower")
    ladder = ladder_for(kind)
    key = repo.key(repo_dir)
    # The standard of the task's band here: where tasks of its kind and size start, as measured.
    standard = standards.for_plan(store, key, kind, size.points, pinned=options.start is not None,
                                  explicit_turns=bool(options.max_turns)) if key else None
    if options.start is not None:
        start, reasons = options.start, ["pinned by the caller"]
    else:
        if standard is not None and standard.cell is not None:
            start, reasons = standard.cell, []
        else:
            start, reasons = choose_start(
                ladder, classification.complexity,
                # A writing kind's pass is checked, so a pass where it started says the cells
                # below were never shown to fail; a reading kind's is its answer, kept as before.
                store.landings(kind, repo=key, climbs=kind not in READ_ONLY_KINDS) if key else [],
                store.landings(kind, climbs=kind not in READ_ONLY_KINDS),
                writes=kind not in READ_ONLY_KINDS, kind=kind,
            )
        # The index raises a reading kind's start only, as a high complexity does: a build whose named
        # symbol had many callers started a rung up and passed the same hidden tests in four times the
        # time (`bench/speed/versus.py`, Z). The reasons stay in the plan either way.
        if raise_rungs and kind in READ_ONLY_KINDS:
            raised = min(_index_of(ladder, start) + raise_rungs, len(ladder) - 1)
            if ladder[raised] != start:
                start = ladder[raised]
                reasons.append(f"one rung up for what the code index found ({start.label})")
    if standard is not None:
        reasons += standard.reasons
    turns = None
    if not options.max_turns and standard is not None and standard.turns:
        turns = standard.turns
    elif not options.max_turns and key:
        raised_turns = turns_from_history(store.turn_history(kind, repo=key, limit=TURN_HISTORY), kind,
                                          large=size.points >= LARGE_POINTS)
        if raised_turns:
            turns, why = raised_turns
            reasons.append(why)
    habits.load_events(store)
    learned = habits.recipes(store, kind, repo=repo.key(repo_dir))
    if learned:
        context.append("Steps that came before passing attempts on this kind of task here: "
                       + "; ".join(learned) + ". Use them unless the task says otherwise.")
    if kind not in READ_ONLY_KINDS and (flaky := known_flaky(store, repo_dir)):
        # Every worker met them on its own; what locks saw is said once, to all of them.
        context.append("Tests known to flake in this repository (locks saw each fail and then pass when the "
                       "same check ran again): " + "; ".join(flaky) + ". One of them failing alone says nothing "
                       "about your change: run it again before changing code for it, and name it in `summary`.")
    check = options.verify or options.run_verify
    if kind not in READ_ONLY_KINDS and (unmeasured := _unmeasured(kind, touched_paths(text, options), registry)):
        neighbour_notes.append(unmeasured)
    neighbour_notes += _unmet(text, registry, served=bool(options.services), verify=check, where=repo_dir)
    if check and kind not in READ_ONLY_KINDS:
        neighbour_notes += _beside_ci(repo_dir, check, options.services, ci.quiet(store, repo.key(repo_dir)))
    if kind not in READ_ONLY_KINDS and (several := readmes(text, repo_dir)):
        reasons.append(several)
    if check and flake_fix_runs(kind, text) > 1:
        reasons.append(f"this work fixes a flaky test: `{check}` runs {FLAKE_FIX_RUNS} times and must pass "
                       "every time, since one pass says nothing of a flake")
    if check and (weak := ci.weak(check, repo_dir)):
        neighbour_notes.append(weak)
    if check and (bypass := ci.bypassed(check, repo_dir)):
        neighbour_notes.append(bypass)
    if spans := _spans(repo_dir, options.add_dirs):
        neighbour_notes.append(spans)
    if not options.base and kind not in READ_ONLY_KINDS and (old := isolate.behind_trunk(repo_dir)):
        reasons.append(old)
    for lag in models.lagging(store):
        neighbour_notes.append(f"workers last ran {lag['workers']} for `{lag['alias']}` while your sessions use "
                               f"{lag['sessions']}: the installed Claude Code's alias is older. Pin it with "
                               f"`{lag['command']}`, or update Claude Code")
    mode = grants.mode_for(start.model)
    applied = _project_allowed(options, repo_dir)
    seen = _refused_here(store, repo.key(repo_dir),
                         (*options.allow_tools, *grants.granted(repo.key(repo_dir)), *applied), mode)
    if mode != "auto":
        neighbour_notes.append(grants.announce(mode) or f"workers run in {mode} mode on every rung")
    if applied:
        neighbour_notes.append(ALLOWED_SAID + ", ".join(applied))
    node = runtime.node_bin(repo_dir)
    if node is not None:
        neighbour_notes.append(f"workers run node {node.version} from {node.bin} ({node.source})")
    elif runtime.wanted(repo_dir) is None and (unmet := runtime.needed(repo_dir)[1]):
        neighbour_notes.append(unmet)
    if seen:
        neighbour_notes.append("workers here were refused before: " + ", ".join(f"{r} ×{n}" for r, n in seen)
                               + ". Pass the ones this task needs with --allow, or a worker stops on them")
    expected = store.expected_cost(kind, repo=repo.key(repo_dir)) or store.expected_cost(kind)
    if expected:
        neighbour_notes.append(f"finished {kind} tasks cost ${expected[0]:.2f} on average (last {expected[1]})")
    known: list[dict] = []
    withheld: list[dict] = []
    recalled: dict[str, str] = {}
    key = repo.key(repo_dir)
    if key and config.enabled("notes", os.environ, options.notes):
        if not options.dry_run:
            notes.review(store, key, repo_dir)
        # A note written on work not merged where the task starts is said to be so; the
        # project's constraints come apart, as requirements, every one that fits.
        # By the code it touches (the notes anchored to the files it names, its surfaces, a step's
        # diff) and by its words, strictly: one word in common puts an unrelated note in its brief.
        touched = touched_paths(text, options)
        found = notes.recall(store, key, text, paths=touched, limit=6, strict=True)
        mixed = notes.recall(store, key, text, paths=touched, limit=6, strict=True, fuse=True) \
            if notes.recall_on() else found
        if [n["id"] for n in mixed] != [n["id"] for n in found]:
            # The code and the words found different notes: which order the brief takes is on trial.
            side, side_why = notes.recall_arm(store, key, int(hashlib.sha256(text.encode()).hexdigest()[:8], 16))
            recalled = {notes.RECALL_KEY: side, "recall_why": side_why}
            found = mixed if side == "fused" else found
        # What a task wrote of the code on a branch not merged where this one starts describes a tree
        # the worker does not have: left out, and said (the primer's rule, `cells.holds`).
        found, unheld = notes.holding(store, found, repo_dir, options.base or "HEAD")
        if unheld:
            neighbour_notes.append(f"notes: {len(unheld)} left out, written on work not merged where this task "
                                   "starts (" + ", ".join(f"#{n['id']}" for n in unheld) + ")")
        known = notes.unmerged([n for n in found if n.get("kind") != notes.CONSTRAINT], repo_dir, options.base)
        # A worker's candidate note goes without in turn, so it is weighed against its absence (`notes.arms`).
        known, withheld = notes.arms(store, known)
        if withheld:
            neighbour_notes.append(f"notes: {len(withheld)} candidate(s) left out on trial ("
                                   + ", ".join(f"#{n['id']}" for n in withheld) + ")")
        if known:
            context += notes.brief_lines(known)
            neighbour_notes.append(f"notes: {len(known)} from this project's memory ("
                                   + ", ".join(f"#{n['id']} {n['topic']}" for n in known) + ")")
        kept_rules = notes.constraints(store, key)
        if kept_rules:
            context += notes.constraint_lines(kept_rules)
            neighbour_notes.append(f"constraints: {len(kept_rules)} this project keeps")
            known = [*known, *kept_rules]
    # A repository that follows TRACER (`docs/tracer/`): its writing workers read the method first.
    if kind not in READ_ONLY_KINDS and config.enabled("tracer", os.environ) and (
            method := tracer_mod.brief_lines(repo_dir, text)):
        context += method
        neighbour_notes.append(f"tracer: this repository follows TRACER; its audience, floors, anti-patterns "
                               f"and {len(tracer_mod.flows_for(repo_dir, text))} named flow(s) go in the brief")
    # The extensions the person installed (`locks.extensions`) that apply, each taken by its trial; a writing
    # worker gets their files, as data.
    extended, extension_arms = extensions_mod.choose(
        store, key, extensions_mod.applying(extensions_mod.load(home())[0], kind, touched_paths(text, options),
                                            repo_dir), int(hashlib.sha256(text.encode()).hexdigest()[:8], 16))
    if extended:
        neighbour_notes.append("extensions: " + ", ".join(e.name for e in extended))
    if kind not in READ_ONLY_KINDS and (given := extensions_mod.brief_lines(extended, repo_dir)):
        context += given
    # A repository that keeps OpenSpec specs: its writing workers keep the ones they reach.
    if kind not in READ_ONLY_KINDS and config.enabled("specs", os.environ) and (
            drifted := specs_mod.drift(repo_dir, options.base or "HEAD")):
        first = kind in specs_mod.FIRST_KINDS and specs_mod.first(store, key)
        context += specs_mod.brief_lines(drifted, first=first)
        for adapter, _ in active:
            # Where the index can read them, a spec the work writes is linked to its code (`@spec:` comments).
            context += getattr(adapter, "spec_links_brief", lambda _dir: [])(repo_dir)
        if first:
            neighbour_notes.append("spec-first: this repository accepts no build without its spec; a pass that "
                                   "writes none goes back to its worker once, then to the orchestrator")
        if drifted.behind:
            neighbour_notes.append(f"specs: {drifted.text()}; the worker is told to keep the ones it reaches")
    # What the neighbours' indexes hold on the request, asked by locks before the worker starts and
    # briefed as data (`Livespec.dossier`): the worker is not handed the index to ask it itself.
    named = touched_paths(text, options)
    dossier_text = ""
    for adapter, status in active:
        make = getattr(adapter, "dossier", None)
        if make is None:
            continue
        try:
            found = make(text, repo_dir, status, kind=kind, paths=named)
        except Exception:  # an index that cannot say costs the plan nothing
            found = None
        if found is not None and found.text:
            dossier_text = "\n\n".join(filter(None, [dossier_text, found.text]))
            dossier_stats = {"chars": found.chars, "symbols": found.symbols, "specs": found.specs}
            if dossier_mod.briefed():
                neighbour_notes.append(f"{adapter.name}: {found.symbols} symbol(s) and {found.specs} spec(s) "
                                       "from its index are in the brief"
                                       + ("; the dossier trial decides whether the worker gets them"
                                          if dossier_mod.enabled() else ""))
            else:
                neighbour_notes.append(f"{adapter.name}: {found.symbols} symbol(s) and {found.specs} spec(s) "
                                       "from its index read by locks; the brief carries none (`dossier` is off)")
    if options.surfaces:
        reasons += _tests_left_out(options.surfaces, repo_dir, active)
    selected = _with_role(caps.select(registry, kind, workdir=repo_dir, paths=touched_paths(text, options),
                                      reading=kind in READ_ONLY_KINDS,
                                      asked=asks_to_browse(text, options)), role, registry, repo_dir)
    names = tuple(dict.fromkeys([*selected.names, *(a.name for a, _ in active)]))
    # A cheaper cell below the ladder, on trial where the first rung already passes here
    # (`trust.probation_arm`); one a standard made the start (`standards.rungs_of`) climbs into the ladder.
    arm, arm_why = trust.probation_arm(
        store, key, kind, size.points, start, tier=risk.tier,
        eligible=(options.start is None and not raise_rungs and not options.resume_why and options.isolate
                  and not options.launch_dir and not options.ledger and not options.integrate and not options.parts))
    if arm == "probation":
        start = PROBATION[kind]
    if arm_why:
        reasons.append(arm_why)
    if start == PROBATION.get(kind):
        ladder = reach(kind)
    # A start one rung up for a task shaped like ones that failed their first try here, where the
    # rung above rescued them (`locks.predict`): a raise read from the record, never a lower start.
    predicted = None
    if options.start is None and arm != "probation" and key and config.enabled("predict", os.environ):
        found = predict_mod.shape(kind, size.points, risk.tier, len(risk_mod.areas(risk)))
        if (got := predict_mod.start(store, key, kind, found, start, ladder)) is not None:
            start, predicted = got
            reasons.append(predict_mod.line(predicted))
    race, race_why = race_cell(store, key, kind, ladder, start, options)
    if race_why:
        reasons.append(race_why)
    return Plan(kind, classification, ladder, start, reasons + neighbour_notes, names,
                tuple(context), tuple(statuses), tuple(active), tuple(known), role, team, why,
                risk, turns, size, standard.data() if standard is not None else None, race,
                probation={"arm": arm, "cell": PROBATION[kind].label} if arm else None,
                withheld=tuple(int(n["id"]) for n in withheld), recalled=recalled or None,
                dossier=dossier_stats, dossier_text=dossier_text, predicted=predicted,
                extensions=tuple(extended), extension_arms=extension_arms)


#: The most tests outside a task's surfaces its plan names.
LEFT_OUT_TESTS = 6


def _tests_left_out(surfaces: Sequence[str], repo_dir: Path,
                    active: Sequence[tuple[Any, Any]]) -> list[str]:
    """The plan's warning when the index says tests exercise the files in a task's surfaces and
    the surfaces leave them out: a change of behaviour there fails them, and a worker cannot fix
    them. Nothing without an index or such a test. A surface that is a glob or a folder names no
    file the index can be asked about."""
    files = {s for s in surfaces if not any(c in s for c in "*?[")}
    tests: list[str] = []
    for adapter, status in active:
        reach = getattr(adapter, "_reach", None)
        found: Any = ()
        if reach is not None and files:
            with contextlib.suppress(Exception):  # an index that cannot say costs the plan nothing
                found = reach(files, status)
        if not isinstance(found, str) and found:
            tests += [p for (p,) in found[1] if is_test_path(p) and not surfaces_mod.allows(surfaces, p)]
    tests = list(dict.fromkeys(tests))
    if not tests:
        return []
    more = len(tests) - LEFT_OUT_TESTS
    return [f"this task's surfaces leave out {len(tests)} test(s) the index says exercise them: "
            + ", ".join(tests[:LEFT_OUT_TESTS]) + (f" and {more} more" if more > 0 else "")
            + "; a change of behaviour there needs them in its surfaces"]


def _team(options: Options, key: str | None, catalog: roles.Catalog) -> tuple[str, list[roles.Role], list[str]]:
    """The roles a task here may run as: the one a person named, or the project's team."""
    lines: list[str] = []
    if options.role:
        try:
            if options.role in roles.INTERNAL and options.role not in catalog.roles:
                return "locks' own", [roles.internal(options.role, catalog)], []
            return "named for this run", [catalog.get(options.role)], []
        except roles.RoleError as exc:
            # A queued or resumed task whose role is gone since: it runs, as its team.
            lines.append(f"{exc}: the project's team serves")
    team, why = teams.of(key, catalog)
    members, missing = team.members(catalog)
    lines += [] if team.name == teams.BUNDLED else [why]
    if options.step_role:
        named = [r for r in members if r.name == options.step_role]
        if named:
            return team.name, named, [*lines, f"the workflow step runs as {options.step_role}, of this team"]
        lines.append(f"the workflow step names {options.step_role}, which is not in the {team.name} team: "
                     "the team picks the role")
    if missing:
        lines.append(f"the {team.name} team names role(s) that are not there: {', '.join(missing)}")
    if catalog.refused:
        lines.append("roles refused: " + "; ".join(f"{n} ({why})" for n, why in sorted(catalog.refused.items())))
    if not members:
        # A team whose roles are all gone limits nothing: the bundled one serves.
        bundled = teams.bundled(catalog)
        lines.append(f"the {team.name} team has no role left: the {bundled.name} team serves")
        return bundled.name, bundled.members(catalog)[0], lines
    return team.name, members, lines


def _with_role(selection: caps.Selection, role: roles.Role | None, registry: Mapping[str, caps.Capability],
               workdir: Path) -> caps.Selection:
    """The capabilities the role names, from the person's registry, beside the ones
    the kind gets. A role names capabilities; it never brings one."""
    if role is None:
        return selection
    wanted = {name: registry[name] for name in role.capabilities if name in registry
              and name not in selection.servers}
    if not wanted:
        return selection
    extra = caps.select(wanted, "", workdir=workdir, every=True)
    return caps.Selection({**selection.servers, **extra.servers}, (*selection.hints, *extra.hints),
                          (*selection.names, *extra.names), (*selection.read_dirs, *extra.read_dirs))


#: The repository's latest attempts a refusal is read from: an older one is history, not a warning.
REFUSALS_WINDOW = 40
#: The tasks a rule must have been refused in, within that window, before a plan names it.
REFUSED_IN_TASKS = 2


def _project_allowed(options: Options, where: Path) -> tuple[str, ...]:
    """The rules the project's own files ask of its workers (`grants.project_rules`), unless the run
    or the `project_allow` setting turned them off: applied at launch, never read from a refusal."""
    if options.no_project_allow or not config.enabled("project_allow", os.environ):
        return ()
    return grants.project_rules(where, options.verify)


ALLOWED_SAID = "pre-approved for this project (on top of auto mode): "


def refresh_allowed(the_plan: Plan, options: Options, where: Path) -> None:
    """Make the plan's "pre-approved for this project" reason say the rules the run applies: the plan wrote it
    before the check was known (a detected one, an extension's), and a rule the check asks for
    (`grants.project_rules`) is part of what the launch allows, so stdout, stderr and the attempts agree."""
    applied = _project_allowed(options, where)
    line = ALLOWED_SAID + ", ".join(applied) if applied else ""
    at = next((i for i, r in enumerate(the_plan.reasons) if r.startswith(ALLOWED_SAID)), None)
    if at is None:
        if line:
            the_plan.reasons.append(line)
    elif line:
        the_plan.reasons[at] = line
    else:
        del the_plan.reasons[at]


def _refused_here(store: Store, key: str | None, granted: Sequence[str], mode: str) -> list[tuple[str, int]]:
    """The rules workers in this repository lacked most often lately, past refusals read
    back to rules when an older run did not record them, the granted ones aside.

    Only refusals among the repository's latest `REFUSALS_WINDOW` attempts, of a rule
    refused in `REFUSED_IN_TASKS` tasks or more: one task's refusal is that task's, and
    is not repeated to every task after it. Only in the mode the next worker runs in:
    what `acceptEdits` refused, auto mode may well let through. An attempt that did not
    record its mode ran before auto mode, under `acceptEdits`."""
    if not key:
        return []
    counts: dict[str, int] = {}
    tasks: dict[str, set[int]] = {}
    for row in store.refusals(key, limit=REFUSALS_WINDOW):
        if (row.get("mode") or grants.FALLBACK_MODE) != mode:
            continue
        for rule in dict.fromkeys(row["allow"] or allow_rules.from_refusals(row["denied"])):
            if rule not in granted:
                counts[rule] = counts.get(rule, 0) + 1
                tasks.setdefault(rule, set()).add(int(row["task_id"]))
    shown = {rule: n for rule, n in counts.items() if len(tasks[rule]) >= REFUSED_IN_TASKS}
    return sorted(shown.items(), key=lambda kv: (-kv[1], kv[0]))[:8]


def readmes(text: str, repo_dir: Path) -> str | None:
    """A warning when a request about a README is made in a repository that holds several (a
    fork's, a package's beside the top one's): which one it means is the session's to say, and
    the top one is the one its host shows. None when it holds one or the request names none."""
    if not re.search(r"\breadme\b", text, re.IGNORECASE):
        return None
    top = repo.toplevel(repo_dir) or repo_dir
    found = sorted({str(p.relative_to(top)) for pattern in ("README*", "*/README*")
                    for p in top.glob(pattern) if p.is_file() and not any(
                        part.startswith(".") or part == "node_modules" for part in p.relative_to(top).parts)})
    if len(found) < 2:
        return None
    return (f"this task mentions a README and this repository has {len(found)}: {', '.join(found[:6])}; the one at "
            "the top is the one its host shows. Make sure the task names the one it means")
