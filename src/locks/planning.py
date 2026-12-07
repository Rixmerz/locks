"""The plan of a task, made before any attempt: its kind (rules, then Haiku for the rest), the team and
the role that fills it, the cell it starts on, the
capabilities handed to it, the risk and the size it is expected to be, and every note the plan says
of what it found. Classification and reads only: no worker runs here."""
from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from locks import allow as allow_rules
from locks import capabilities as caps
from locks import ci, config, grants, habits, isolate, models, notes, repo, roles, runtime, standards, teams, trust
from locks import extensions as extensions_mod
from locks import points as points_mod
from locks import predict as predict_mod
from locks import risk as risk_mod
from locks.checking import FLAKE_FIX_RUNS, flake_fix_runs, known_flaky
from locks.classify import Classification, by_rules, classify, narrow, opens_with_change
from locks.matrix import PROBATION, READ_ONLY_KINDS, ladder_for, reach
from locks.needs import _beside_ci, _unmeasured, _unmet, asks_to_browse, declares_read_only
from locks.reporting import Options, Plan
from locks.sessions import TURN_HISTORY, turns_from_history
from locks.starting import choose_start, race_cell
from locks.store import Store, home
from locks.worktrees import _spans, touched_paths

#: A task this large (points) starts on more turns after one earlier task of its kind here outgrew
#: them, not two: a large first try that runs out costs the most to repeat.
LARGE_POINTS = 8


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
         *, classifier: Callable[[str], Classification] | None = None) -> Plan:
    catalog = roles.load()
    team, members, team_notes = _team(options, repo.key(repo_dir), catalog)
    covered = roles.kinds_of(members)

    if options.kind:
        classification = narrow(_caller_kind(options, text), covered)
    elif classifier is not None:
        classification = narrow(classifier(text), covered)
    else:
        classification = classify(text, use_model=options.use_model_classifier, cwd=home(), kinds=covered)
    kind = classification.kind

    neighbour_notes: list[str] = []
    context: list[str] = []
    role, why = roles.pick(kind, members, repo_dir)
    neighbour_notes += team_notes
    risk = risk_mod.of_request(text, kind)
    size = points_mod.of_request(text, kind, risk, surfaces=options.surfaces, where=repo_dir)
    size = points_mod.corrected(size, kind, *standards.size_ratio(store, repo.key(repo_dir), kind))
    if role is not None:
        missing = [s for s in (*role.skills, *role.on_demand) if roles.find_skill(s) is None]
        if missing:
            neighbour_notes.append(f"role {role.name}: skill(s) {', '.join(missing)} not found; put each in "
                                   f"{home() / 'skills'}/<name>/SKILL.md or install it for Claude Code")
        absent = [c for c in role.capabilities if c not in registry]
        if absent:
            neighbour_notes.append(f"role {role.name}: capability {', '.join(absent)} is not in your registry "
                                   "here; the workers run without it")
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
    # The extensions the person installed (`locks.extensions`) that apply, each taken by its trial; a writing
    # worker gets their files, as data.
    extended, extension_arms = extensions_mod.choose(
        store, key, extensions_mod.applying(extensions_mod.load(home())[0], kind, touched_paths(text, options),
                                            repo_dir), int(hashlib.sha256(text.encode()).hexdigest()[:8], 16))
    if extended:
        neighbour_notes.append("extensions: " + ", ".join(e.name for e in extended))
    if kind not in READ_ONLY_KINDS and (given := extensions_mod.brief_lines(extended, repo_dir)):
        context += given
    selected = _with_role(caps.select(registry, kind, workdir=repo_dir, paths=touched_paths(text, options),
                                      reading=kind in READ_ONLY_KINDS,
                                      asked=asks_to_browse(text, options)), role, registry, repo_dir)
    names = tuple(dict.fromkeys(selected.names))
    # A cheaper cell below the ladder, on trial where the first rung already passes here
    # (`trust.probation_arm`); one a standard made the start (`standards.rungs_of`) climbs into the ladder.
    arm, arm_why = trust.probation_arm(
        store, key, kind, size.points, start, tier=risk.tier,
        eligible=(options.start is None and not options.resume_why and options.isolate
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
                tuple(context), tuple(known), role, team, why,
                risk, turns, size, standard.data() if standard is not None else None, race,
                probation={"arm": arm, "cell": PROBATION[kind].label} if arm else None,
                withheld=tuple(int(n["id"]) for n in withheld), recalled=recalled or None,
                predicted=predicted,
                extensions=tuple(extended), extension_arms=extension_arms)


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
