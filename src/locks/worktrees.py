"""The worktree and the branch a run leaves behind: what a new worktree lacks from the person's
checkout, the checkouts a run with no worktree may change, the commit a kept branch ends on and its
fallback title, how an integrate step joins its parts, the files a task touches and the paths it
would need beyond its surfaces. Git and the filesystem only: no model."""
from __future__ import annotations

import re
import shlex
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from locks import isolate, launch, repo, stops
from locks import points as points_mod
from locks import surfaces as surfaces_mod
from locks.checking import CHECK_OUTPUT_KEPT, Baseline, _against_base, _ran_and_failed, _steady_check, cannot_run
from locks.reporting import Options, Report, in_place_files
from locks.store import Store


def touched_paths(text: str, options: Options, changed: Sequence[str] = ()) -> list[str]:
    """What a task's work touches, for the capabilities about those files: the files and
    folders its request names, its surfaces, the diff a workflow step reads, and what its
    work changed so far."""
    return list(dict.fromkeys([*points_mod.named(text, options.surfaces), *options.touches, *changed]))


_STEP_TAG = re.compile(r"^\[[\w.-]+#\d+ [\w.-]+\]\s*")
_LEAD = re.compile(r"^[A-Z][^:\n]{0,40}:\s+")


def _tip(workspace: isolate.Workspace | None, branch: str | None) -> str | None:
    """The commit a kept branch ends on, kept with the ending: what builds on it can still
    find the work if the branch is ever deleted."""
    if workspace is None or not branch:
        return None
    try:
        return isolate.head(workspace.repo_dir, f"refs/heads/{branch}")
    except (isolate.IsolationError, OSError):
        return None


def commit_title(task: Mapping[str, Any]) -> str:
    """The fallback subject of a kept commit when the worker proposed none: the task's
    title, except for a workflow step, whose title is the step's ("[feature#19 build]
    Build it, with its tests"): its change is its goal, the first line of its text
    without the step's lead-in ("Build this feature: ")."""
    title = str(task.get("title") or "")
    if not _STEP_TAG.match(title):
        return title
    first = next((line.strip() for line in str(task.get("body") or "").splitlines() if line.strip()), "")
    return _LEAD.sub("", first) or _STEP_TAG.sub("", title)


def _join_message(task_id: int, options: Options) -> Callable[[str], str]:
    """The merge commit of each part an integrate step joins: the part it brings, as the history reads it."""
    names = {b["branch"]: b.get("part") or b["branch"] for b in (options.integrate or {}).get("branches") or ()}
    return lambda branch: isolate.message(task_id, title=f"Join the {names.get(branch, branch)} part",
                                          summary=f"Merges {branch}, the part the plan named {names.get(branch)}.")


def _integrate(store: Store, task_id: int, workspace: isolate.Workspace | None, options: Options, report: Report,
               context: list[str], say: Callable[[str], None],
               baseline: Baseline | None = None) -> tuple[dict[str, Any] | None, bool]:
    """Join an integrate step's branches in its worktree, in the plan's order. A clean join
    whose check (the run's `--verify`) passes, or that has none, passes with no worker; a
    conflict, or a check that fails on the joined work, goes to one, told what and why.
    (what was joined, whether a worker must go on); `report` holds the ending otherwise."""
    spec = options.integrate or {}
    branches = [b["branch"] for b in spec.get("branches") or () if b.get("branch")]
    names = {b["branch"]: b.get("part") or b["branch"] for b in spec.get("branches") or ()}
    if workspace is None:
        report.stop = stops.Stop("environment", "an integrate step joins the parts' branches in a worktree of its "
                                 "own, and this run has none (not a git checkout, or isolation is off)")
        report.status, report.summary = "blocked", report.stop.reason
        return None, False
    try:
        joined = isolate.join(workspace, branches, message=_join_message(task_id, options))
    except isolate.IsolationError as exc:
        report.stop = stops.Stop("environment", f"could not join the parts: {exc}"[:500])
        report.status, report.summary = "blocked", report.stop.reason
        return None, False
    store.add_event(task_id, "integrated", merged=joined["merged"], conflict=joined["conflict"],
                    files=joined["files"])
    clean = ", ".join(names[b] for b in joined["merged"]) or "nothing"
    contract = (("\n\nThe contract every part keeps, from the plan, verbatim (context: keep it):\n"
                 + "\n".join(f"> {line}" for line in spec["contract"].splitlines())) if spec.get("contract") else "")
    if joined["conflict"]:
        branch = joined["conflict"]
        rest = " then ".join(f"`git merge --no-edit {b}`" for b in joined["left"][1:])
        say(f"locks: #{task_id} joining {names[branch]} conflicts in {', '.join(joined['files'][:5])}")
        context.append(
            f"Joining the parts in the plan's order: {clean} merged cleanly. Merging `{branch}` (the {names[branch]} "
            f"part) conflicts in: {', '.join(joined['files'])}. Run `git merge --no-edit {branch}` here, resolve "
            "those files so the parts work together and keep the contract, and commit the merge"
            + (f"; then merge the rest in this order, resolving each the same way: {rest}." if rest else ".")
            + contract)
        return joined, True
    summary = f"joined {len(joined['merged'])} parts cleanly ({clean})"
    if not options.verify:
        report.status, report.summary = "done", summary + "; no check was given: the review that follows reads it"
        return joined, False
    code, full = _steady_check(options.verify, workspace.path, baseline)
    output = full[-CHECK_OUTPUT_KEPT:]
    if code == 0:
        report.status, report.summary = "done", f"{summary}; `{options.verify}` passed on the joined work"
        return joined, False
    if (why := cannot_run(code, output)) is not None:
        report.stop = stops.Stop("environment", f"{summary}, but `{options.verify}` could not run here ({why})")
        report.status, report.summary = "blocked", report.stop.reason
        return joined, False
    before, compared = _against_base(baseline, options.verify, full, workspace.path) \
        if _ran_and_failed(code, full) else (False, "")
    if before:
        report.preexisting = baseline.found if baseline is not None else None
        report.status, report.summary = "done", (f"{summary}; `{options.verify}` fails on the joined work only as it "
                                                 "does at the base")
        return joined, False
    context.append(f"The parts merged cleanly ({clean}), but the run's check `{options.verify}` fails on the joined "
                   "work. Make it pass where the parts meet, keeping the contract; change what a part does only as "
                   f"far as that needs. Its output:\n{output[-1500:]}" + (f"\n\n{compared}" if compared else "")
                   + contract)
    return joined, True


def _spans(repo_dir: Path, add_dirs: Sequence[str]) -> str | None:
    """A task that reaches a sibling repository (`--add-dir`) outside the workspace
    of its own: said once, with the command that makes them one project. Never done
    for the person: a workspace moves what each repository kept."""
    from locks import workspaces

    own = repo.toplevel(repo_dir)
    tops = [t for t in (repo.toplevel(Path(d).expanduser()) for d in add_dirs) if t is not None and t != own]
    if own is None or not tops:
        return None
    folder = workspaces.of(own)
    apart = [t for t in tops if folder is None or workspaces.of(t) != folder]
    if not apart:
        return None
    named = [own, *apart] if folder is None else apart
    spans = (f"this task spans {len(apart) + 1} repositories ({', '.join(t.name for t in [own, *apart])}): tracked "
             "apart, each keeps its own notes and board")
    choice = ("making them one project is the person's choice, never locks': it moves what each repository kept "
              "(notes, tasks, rules) to that folder")
    if folder is None:
        # Only a folder that exists and holds exactly these: a workspace's folder holds only
        # its own repositories, and a path nobody made is no offer.
        parent = own.parent
        try:
            held = {c.resolve() for c in parent.iterdir() if (c / ".git").exists()}
        except OSError:
            held = set()
        if held != {t.resolve() for t in named} or parent == Path.home().resolve() or parent == Path("/"):
            return (f"{spans}; a workspace needs a folder that holds just them, which the person makes (or "
                    f"links them into) before `locks workspace add <folder> --with …`; {choice}")
        folder = parent
    flags = " ".join(f"--with {shlex.quote(str(t))}" for t in named)
    return (f"{spans}; `locks workspace add {shlex.quote(str(folder))} {flags}` would make them one project, "
            f"tracked in that folder; {choice}")


#: The most paths outside its surfaces a stop offers to widen them by.
WIDEN_MAX = 5
_SURFACE_WORDS = re.compile(r"\b(surfaces?|superficies?|outside (my|the|its) (scope|allowed)|not allowed to "
                            r"(change|touch|edit)|may not (change|touch|edit))\b", re.IGNORECASE)


def _tracked_by_name(workdir: Path, name: str) -> str | None:
    """The one tracked file whose basename is exactly `name`, as its path from the work directory;
    None when none matches or several do (a guess between them would name the wrong file)."""
    try:
        done = subprocess.run(["git", "ls-files", "-z"], cwd=str(workdir), capture_output=True, text=True,
                              timeout=isolate.GIT_TIMEOUT_S, check=False, env=isolate.git_env())
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    same = [f for f in done.stdout.split("\0") if f and f.rsplit("/", 1)[-1] == name]
    return same[0] if len(same) == 1 else None


def _existing(workdir: Path, path: str) -> str | None:
    """`path` as a file or folder of the work directory offers it: itself when it is there, a bare
    name's one tracked file (`_tracked_by_name`) instead, else None. A name a worker wrote from
    memory (`test_learning.py` for `tests/test_learning.py`) names nothing a resume could widen."""
    if ".." in path.split("/"):
        return None
    if (workdir / path).exists():
        return path
    return None if "/" in path else _tracked_by_name(workdir, path)


def _widen(store: Store, task_id: int, surfaces: Sequence[str], result: launch.WorkerResult,
           workdir: Path) -> list[str]:
    """The paths a task that stopped on a point would need beyond its surfaces: the ones its
    attempts changed outside them (undone), and the ones its worker names when it says its
    surfaces kept it from them. Only paths that exist in `workdir` are offered (a bare name is
    resolved to its one tracked file, `_existing`). Offered as a resume with them added
    (`stops.next_step`), so the diagnosis is not lost to a new task; never applied on its own."""
    if not surfaces:
        return []
    strayed = [str(p) for e in store.events_of(task_id, "outside_surfaces") for p in e["data"].get("paths") or ()]
    said = f"{result.summary}\n{result.evidence}"
    named = points_mod.named(said) if _SURFACE_WORDS.search(said) else []
    # A path git reported as changed is real even when undone (a new file the stray write created);
    # a path in the worker's words is only a name until the work directory has it.
    found = [*((p.strip("/"), True) for p in strayed), *((p.strip("/"), False) for p in named)]
    there = (at for p, real in found if p and "*" not in p and not surfaces_mod.dependency(p)
             if (at := p if real else _existing(workdir, p)))
    return list(dict.fromkeys(p for p in there if not surfaces_mod.allows(surfaces, p)))[:WIDEN_MAX]


def _twins(store: Store, task: Mapping[str, object], repo_dir: Path) -> list[int]:
    """Earlier tasks here with the same text that stopped and keep their work on a branch."""
    if repo.toplevel(repo_dir) is None:
        return []
    body = (task.get("body") or "").strip()
    return [t["id"] for t in store.list_tasks(repo=task.get("repo"), status=list(stops.DISMISSABLE),
                                              source=("locks", "queue"), limit=200)
            if t["id"] != task["id"] and (t.get("body") or "").strip() == body and isolate.kept(repo_dir, t["id"])]


def _fill_worktree(store: Store, task_id: int, workspace: isolate.Workspace, text: str, carry: bool,
                   say: Callable[[str], None]) -> list[str]:
    """What a new worktree lacks that the task needs, from the person's checkout: their
    uncommitted changes (brought with `carry`, else warned about when the task names
    them), and the ignored paths the task names (copied). Brief lines for each."""
    lines = []
    dirty = isolate.dirty(workspace.repo_dir)
    named = isolate.named_in(text, dirty)
    if carry and dirty:
        carried = isolate.carry(workspace, dirty)
        store.add_event(task_id, "carried", paths=carried[:100])
        say(f"locks: #{task_id} brought {len(carried)} uncommitted change(s) from your checkout into its worktree")
        lines.append("The person's uncommitted changes were brought into this worktree, as a starting point: "
                     + ", ".join(carried[:15]) + (f" and {len(carried) - 15} more" if len(carried) > 15 else ""))
    elif named:
        store.add_event(task_id, "uncommitted", paths=named[:100])
        say(f"locks: #{task_id} warning: {', '.join(named[:5])} have uncommitted changes in your checkout that "
            "its worktree does not have; commit them, or run it with --carry to bring them")
        lines.append("These files have uncommitted changes in the person's checkout that are not in this worktree: "
                     + ", ".join(named[:15]) + ". If the task needs that work, say so (`environment`) rather than "
                     "recreating it.")
    copied, big = isolate.bring(workspace, isolate.ignored_named(workspace, text))
    if copied:
        lines.append("Copied from the person's checkout (ignored by git, so never committed): " + ", ".join(copied))
    if big:
        lines.append("Named by the task but ignored by git and too big to copy here: " + ", ".join(big)
                     + ". If the task needs them, say so (`environment`).")
    return lines


def in_place_checkouts(repo_dir: Path) -> list[Path]:
    """The checkouts a run with no worktree in `repo_dir` may change: its own, or, in a folder that
    is no checkout, the ones inside it (the ones `launch.tracked_state` reads)."""
    top = repo.toplevel(repo_dir)
    return [top] if top is not None else launch.nested_checkouts(repo_dir)


def _changed_places(repo_dir: Path, changed: Sequence[str]) -> list[str]:
    """The checkouts inside a folder that is none that a run with no worktree changed files in, by
    name; [] in a checkout, whose one place needs no name."""
    if repo.toplevel(repo_dir) is not None:
        return []
    names = [c.relative_to(repo_dir).as_posix() for c in launch.nested_checkouts(repo_dir)]
    return [n for n in in_place_files(names, changed) if n != "(the folder)"]


def _base_places(folder: Path) -> tuple[tuple[str, str], ...]:
    """Each repository inside a folder that is no checkout, by its path from the folder, with the
    commit it is at: what a check run from that folder is compared at. A repository with no commit
    yet has no base to run at and is left out; () in a checkout, which has one commit."""
    if repo.toplevel(folder) is not None:
        return ()
    found = ((c.relative_to(folder).as_posix(), _head(c)) for c in launch.nested_checkouts(folder))
    return tuple((name, commit) for name, commit in found if commit)


def _head(repo_dir: Path) -> str | None:
    try:
        return isolate.head(repo_dir, "HEAD")
    except isolate.IsolationError:
        return None
