"""The repository's own check, as locks runs it: the command against the work, the same command at the
base to tell the work's failures from the ones that were already there, the repeated run that tells
a flake from a failure, and what a worker's word about its own failing check is worth against that
record. Deterministic: no model."""
from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import os
import re
import signal
import sqlite3
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from locks import config, isolate, launch, preflight, repo, runtime
from locks import criteria as criteria_mod
from locks.escalate import Failure
from locks.matrix import READ_ONLY_KINDS
from locks.reporting import PROOF_FIXED, PROOF_GREEN, PROOF_STILL
from locks.store import Store
from locks.text import clip, few

#: How long a task's check may run. A full suite on a loaded machine (many workers at once)
#: measured 19:25 on 2026-10-27, past the old 900 s, and every cut was read as a failure.
VERIFY_TIMEOUT_S = 1800


def proof_state(baseline: Baseline | None, found: Mapping[str, Any] | None, stood: bool, command: str | None) -> str:
    """What locks' check proved about this ending, one of three: `fixed` (it failed at the base and passes
    after the work), `green` (it passed before and after: no regression, nothing more), `failing_at_base`
    (it still fails, and only as it did before the work: no passing check at all). "" with no check, a base
    that could not tell, or no ending that stands."""
    if not command or not stood:
        return ""
    if found:
        return PROOF_STILL
    return str((baseline.proof or {}).get("state") or "") if baseline is not None else ""


#: The run of a check at a base gets what the work's own run of it took times this, plus the margin:
#: the base shares the machine with whatever else runs, and a check that fits its limit in the work
#: by minutes may not at the base, where a timeout says nothing of what failed there.
BASE_TIMEOUT_FACTOR, BASE_TIMEOUT_MARGIN_S = 2, 300


def base_timeout_s(took_s: float) -> float:
    """The time a check's run at the base is given, from how long the work's own run took (0 when
    none was seen): never under the limit the work's own run has, and above what it took."""
    return max(VERIFY_TIMEOUT_S, took_s * BASE_TIMEOUT_FACTOR + BASE_TIMEOUT_MARGIN_S)


def _preflight(command: str, workdir: Path, task: Mapping[str, Any], store: Store, say: Callable[[str], None],
               *, installing: bool = False) -> preflight.Result:
    """`locks.preflight` on the task's check, before any attempt of this run: what it could not tell and
    what it warns of are said, what stops it too, and a `preflight` event keeps all of it."""
    flight = preflight.check(command, workdir, asked=f"{task.get('title') or ''}\n{task.get('body') or ''}",
                             installing=installing)
    for line in flight.plan_lines():
        say(f"locks: #{task['id']} {line}")
    store.add_event(task["id"], "preflight", ok=flight.ok, status=flight.status,
                    blockers=[b.line() for b in flight.blockers], unknown=flight.unknown, warnings=flight.warnings)
    if not flight.ok:
        say(f"locks: #{task['id']} {flight.reason()}")
    return flight


def _run_check(command: str, workdir: Path, timeout: float | None = None) -> tuple[int | None, str]:
    """The repository's own check: (exit code, or None on a timeout; its whole output). It has
    `VERIFY_TIMEOUT_S` unless `timeout` says otherwise (the base's run: `base_timeout_s`)."""
    # Its own process group: on a timeout the shell's children, which hold the pipes, die with it.
    proc = subprocess.Popen(command, shell=True, cwd=str(workdir), text=True,  # noqa: S602
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                            env={**os.environ, **runtime.env_for(workdir)})
    try:
        out, err = proc.communicate(timeout=VERIFY_TIMEOUT_S if timeout is None else timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return None, ""
    return proc.returncode, (out + err).strip()


def _timed_check(command: str, workdir: Path, baseline: Baseline | None) -> tuple[int | None, str]:
    """`_run_check`, its duration noted on the baseline: the run at the base is sized from it."""
    mark = time.monotonic()
    ran = _run_check(command, workdir)
    if baseline is not None:
        baseline.took(time.monotonic() - mark)
    return ran


#: How much of a check's output an attempt's evidence keeps.
CHECK_OUTPUT_KEPT = 3000


#: Where a check's run at a base commit is kept (`Store.meta`), and for how long: a task's
#: later attempts, its verifier rounds and its sibling parts on the same base read it there.
BASE_RUN_META, BASE_RUN_KEPT_S = "check_base:", 24 * 3600
#: Where the last base run of a command in a repository that could tell what failed there is kept
#: (`Store.meta`), at whatever commit: what a base that cannot tell is read against. It does not expire.
KNOWN_BASE_META = "check_base_last:"
#: How many failing lines a `check_preexisting` event and an attempt's evidence name.
FAILURES_SHOWN = 10


@dataclass
class Baseline:
    """What a red check is compared with: the same command at the commit the task's work
    started from (`isolate.at_base`). `must_fix` is work whose job is to make a failure go
    away (`_REPRODUCES`): the same failures, untouched, are not its pass."""
    store: Store
    task_id: int
    repo_dir: Path
    base: str
    root: Path
    must_fix: bool = False
    #: How many times the check runs (`flake_fix_runs`): more than one for work that fixes a flake.
    runs: int = 1
    #: Whether the last check's runs disagreed: work that fixes a flake then fails, never excused by the base.
    flaked: bool = False
    #: The last check's account when its failures were all there at the base, else None.
    found: dict[str, Any] | None = None
    #: What the last check's pass proves (`_prove`): the check at the base, set when the check passed.
    proof: dict[str, Any] | None = None
    #: How long the work's own run of the check took, the longest seen: the base's run is sized from it.
    check_s: float = 0.0
    #: Why the last check's failure could not be told from the base's, else "" (`_against_base`).
    unknown: str = ""
    #: A run that started in a folder that is no checkout: each repository inside it and its commit
    #: (`base` is then their line, `isolate.places_label`). Empty for a run in one checkout.
    places: tuple[tuple[str, str], ...] = ()
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _owner: int = field(default_factory=threading.get_ident, repr=False)

    @contextlib.contextmanager
    def _db(self):
        """The store, or one of its own on another thread (a race checks each try in its own)."""
        if threading.get_ident() == self._owner:
            yield self.store
            return
        other = Store(self.store.path)
        try:
            yield other
        finally:
            other.close()

    def took(self, seconds: float) -> None:
        """Note how long a run of the work's own check took: the longest is kept."""
        self.check_s = max(self.check_s, seconds)

    def _known_key(self, command: str) -> str:
        return KNOWN_BASE_META + hashlib.sha256(f"{self.repo_dir}\0{command}".encode()).hexdigest()[:32]

    def known(self, command: str) -> dict[str, Any] | None:
        """The last base run of the command in this repository that could tell what failed there, at
        whatever commit: {"at", "base", "failures"}, or None when none ever could."""
        with self._db() as db:
            kept = db.meta(self._known_key(command))
        try:
            found = json.loads(kept) if kept else None
        except ValueError:
            return None
        return found if isinstance(found, dict) and found.get("base") else None

    @contextlib.contextmanager
    def _base_tree(self):
        """(the base's copy, where the check runs in it): one detached worktree, or a folder of them
        for a run that started in a folder of repositories. The check runs where the work's did: a
        run sent from a folder inside a checkout runs it in that folder's copy, not the root's."""
        if self.places:
            with isolate.at_bases(self.repo_dir, self.places, self.root) as path:
                yield path, path
            return
        with isolate.at_base(self.repo_dir, self.base, self.root) as path:
            top = repo.toplevel(self.repo_dir)
            inside = self.repo_dir.resolve().relative_to(top.resolve()) if top is not None else Path()
            yield path, path / inside if (path / inside).is_dir() else path

    def at_base(self, command: str) -> dict[str, Any]:
        """The command's run at the base: {"code", "failures", "cannot"}, from the store's
        meta when it ran there in the last `BASE_RUN_KEPT_S`, else run now and kept. A run
        that timed out, could not run, lost the network or timed its tests out is `cannot`:
        it cannot tell what was there before. Its time is sized from the work's own run
        (`base_timeout_s`), and the last run that could tell is kept apart (`known`)."""
        digest = hashlib.sha256(f"{self.repo_dir}\0{self.base}\0{command}".encode()).hexdigest()[:32]
        key = BASE_RUN_META + digest
        with self._lock:
            with self._db() as db:
                kept = db.meta(key)
            if kept is not None and not _expired(kept):
                return json.loads(kept)
            try:
                with self._base_tree() as (path, where):
                    code, output = _run_check(command, where, timeout=base_timeout_s(self.check_s))
                    failures = launch.check_failures(output, roots=(where, path))
            except (isolate.IsolationError, OSError) as exc:
                return {"code": None, "failures": [],
                        "cannot": clip(f"no worktree could be made at the base ({exc})", 300, one_line=True)}
            cannot = ("it timed out" if code is None else "" if code == 0 else
                      cannot_run(code, output) or launch.check_timed_out(output) or launch.check_offline(output))
            found = {"at": time.time(), "code": code, "failures": sorted(failures), "cannot": cannot}
            # A timeout, a loaded machine or a dropped network is a moment's: the next try runs it again
            # (a timeout kept would read as the base's answer to every task on the same commit for a day).
            moment = code is None or bool(code and (launch.check_timed_out(output) or launch.check_offline(output)))
            if not moment:
                with self._db() as db:
                    db.set_meta(key, json.dumps(found))
                    db.drop_meta([k for k, v in db.metas(BASE_RUN_META).items() if _expired(v)])
                    if not cannot:
                        db.set_meta(self._known_key(command), json.dumps(
                            {"at": found["at"], "base": self.base, "failures": found["failures"]}))
            return found


def _expired(kept: str) -> bool:
    """A base's run kept longer than `BASE_RUN_KEPT_S`, or that cannot be read."""
    try:
        return time.time() - float(json.loads(kept).get("at") or 0) >= BASE_RUN_KEPT_S
    except (ValueError, AttributeError, TypeError):
        return True


def _against_base(baseline: Baseline | None, command: str, output: str, workdir: Path,
                  claim: str = "") -> tuple[bool, str]:
    """Whether a check that ran and failed on the work failed the same way at the base
    (`launch.preexisting`), and what the next attempt reads of the comparison. Fails closed:
    when the base passes, or no failing line can be read from either output, the failure is the
    work's. A base that could not tell (`_unsure`) is neither: `baseline.unknown` says why. `claim`
    is the worker's own account, which that comparison reads the failing tests against."""
    if baseline is None:
        return False, ""
    baseline.found = None
    baseline.unknown = ""
    if baseline.flaked:
        return False, (f"this work fixes a flaky test, and its check gave different results over {baseline.runs} "
                       "runs: the flake is still there, whatever the base does")
    work = launch.check_failures(output, roots=(workdir, baseline.repo_dir))
    if not work:
        return False, ("locks could not read which tests or files failed from its output, so it cannot tell "
                       "whether they failed before this work: the failure is read as this work's")
    at = baseline.at_base(command)
    short = isolate.base_label(baseline.base)
    if at.get("cannot"):
        return _unsure(baseline, command, work, at, claim)
    if at.get("code") == 0:
        return False, f"at the base commit {short} the same check passes: every failure here is this work's"
    base = frozenset(at.get("failures") or ())
    new, old = sorted(work - base), sorted(work & base)

    def listed(lines: Sequence[str]) -> str:
        more = len(lines) - FAILURES_SHOWN
        return "\n".join(f"  - {clip(x, 200, one_line=True)}" for x in lines[:FAILURES_SHOWN]) + (
            f"\n  - and {more} more" if more > 0 else "")

    if launch.preexisting(work, base, must_fix=baseline.must_fix):
        baseline.found = {"command": command, "base": baseline.base, "n": len(work), "base_n": len(base),
                          "fixed": len(base - work), "added": 0,
                          "failures": [clip(x, 200, one_line=True) for x in sorted(work)[:FAILURES_SHOWN]]}
        with baseline._db() as db:
            db.add_event(baseline.task_id, "check_preexisting", **baseline.found)
        return True, ""
    if not new:
        # Only work that must make a failure go away gets here: the same failures stand.
        return False, (f"this task's job is to make a failure go away, and the same {len(work)} failure(s) fail "
                       f"at the base commit {short} as here: none of them is gone yet\n{listed(old)}")
    said = f"compared with the same check at the base commit {short}: {len(new)} failing line(s) are new with this " \
           f"work, focus on them:\n{listed(new)}"
    if old:
        said += f"\n{len(old)} already failed at the base, before this work (not this task's to fix):\n{listed(old)}"
    return False, said


def _unsure(baseline: Baseline, command: str, work: frozenset[str], at: Mapping[str, Any],
            claim: str) -> tuple[bool, str]:
    """The same check at the base could not tell what fails there (it timed out, or could not run).
    The work's failing tests are read against the last known base result of this check here
    (`Baseline.known`): when every one is in it they were there before, as a base run would have
    said, and the pass stands. Otherwise nothing separates the work's failures from the
    environment's, and they are not charged to the work: `baseline.unknown` says so, with the
    comparison (the last known result, and how many of them the worker's own account names), and
    the task stops as `base unknown`."""
    said = f"at the base commit {baseline.base[:12]} the same check could not tell ({at['cannot']})"
    known = baseline.known(command)
    before = frozenset(known.get("failures") or ()) if known else frozenset()
    if known and launch.preexisting(work, before, must_fix=baseline.must_fix):
        baseline.found = {"command": command, "base": known["base"], "known_at": known["base"], "n": len(work),
                          "base_n": len(before), "fixed": len(before - work), "added": 0,
                          "failures": [clip(x, 200, one_line=True) for x in sorted(work)[:FAILURES_SHOWN]]}
        with baseline._db() as db:
            db.add_event(baseline.task_id, "check_preexisting", **baseline.found)
        return True, ""
    new = sorted(work - before)
    if known is None:
        earlier = "no earlier run of it at a base is known here to compare with"
    elif new:
        earlier = f"{len(new)} of them are not in the last known base result at {known['base'][:12]} ({few(new)})"
    else:
        earlier = (f"all of them are in the last known base result at {known['base'][:12]}, but this task's job is "
                   "to make a failure go away")
    named = sum(1 for line in work if _named(line, claim))
    baseline.unknown = (f"locks' check failed {len(work)} test(s) ({few(sorted(work))}) and {said}; {earlier}; "
                        f"its own account names {named} of the {len(work)} failing test(s)")
    return False, baseline.unknown


#: What a check prints when it could not run at all — its script, its manifest
#: or the Node its tools need is missing. Its exit then says nothing about the
#: work, and a stronger model meets the same wall. npm's EBADENGINE *warning*
#: is not here: it prints on runs that go on and pass.
_CANNOT_RUN = re.compile(
    r"^npm (?:ERR!|error) Missing script: .*$"
    r"|^npm (?:ERR!|error) enoent Could not read package\.json.*$"
    r"|^.*\brequires (?:a minimum )?Node\.js version\b.*$"
    r"|^.*The engine \"node\" is incompatible with this module.*$"
    # A container runtime the check needs and the place it runs in does not have (issue #119).
    r"|^.*\bSail is not running\..*$"
    r"|^.*\bDocker or Podman is not running\..*$"
    r"|^.*Cannot connect to the Docker daemon.*$"
    r"|^.*\bservice \"[^\"]*\" is not running.*$"
    r"|^.*no configuration file provided: not found.*$",
    re.MULTILINE)


def cannot_run(code: int | None, output: str) -> str | None:
    """Why a check that exited non-zero could not run at all, or None when it ran
    and failed. Exit 127 is the shell's "command not found"."""
    if code is None or code == 0:
        return None
    found = _CANNOT_RUN.search(output)
    if found:
        return found.group(0).strip()[:300]
    if code == 127:
        return "exit 127: the shell did not find the command"
    return None


#: A red check with at most this many failing tests runs once more: one that passes then is flaky.
FLAKY_MAX = 3
#: Where a repository's flaky tests are remembered (`Store.meta`), each with how often it flaked.
FLAKY_META = "flaky:"


#: The most of a repository's known flaky tests a brief names.
FLAKY_BRIEFED = 5
#: How many times the check of work that fixes a flaky test runs: a flake that is fixed holds on each.
FLAKE_FIX_RUNS = 3
_FLAKE_FIX = re.compile(
    r"\b(flak(y|e|es|iness)|intermittent\w*|intermitente\w*|sporadic\w*|espor[aá]dic\w*|a veces falla\w*"
    r"|sometimes fails|fails sometimes|(fail\w*|falla\w*|pass\w*|pasa\w*) \d+ (of|de|out of) \d+"
    r"|\d+ (of|de|out of) \d+ (runs?|times|veces|corridas))\b", re.IGNORECASE)


def flake_fix_runs(kind: str, text: str) -> int:
    """How many times a task's check runs: `FLAKE_FIX_RUNS` for writing work whose request is
    about a flaky or intermittent failure, since one run that passes proves nothing of a flake;
    once otherwise."""
    if kind in READ_ONLY_KINDS or not _FLAKE_FIX.search(text or ""):
        return 1
    return FLAKE_FIX_RUNS


def flaky_key(repo_dir: Path) -> str:
    """Where a repository's flaky tests are kept: by its key, so every worktree and session
    of it reads the same ones."""
    return FLAKY_META + hashlib.sha256(str(repo.key(repo_dir) or repo_dir).encode()).hexdigest()[:24]


def known_flaky(store: Store, repo_dir: Path) -> list[str]:
    """The tests locks saw flake here (failed, then passed on the rerun), most often first."""
    try:
        seen = json.loads(store.meta(flaky_key(repo_dir)) or "{}")
    except (ValueError, sqlite3.Error):
        return []
    return [line for line, _ in sorted(seen.items(), key=lambda kv: -int(kv[1] or 0))][:FLAKY_BRIEFED]


def _steady_check(command: str, workdir: Path, baseline: Baseline | None) -> tuple[int | None, str]:
    """The check as `_steady_runs` runs it, and, when it passed, what that pass proves (`_prove`)."""
    if baseline is not None:
        baseline.proof = None
    code, full = _steady_runs(command, workdir, baseline)
    if baseline is not None and code == 0 and config.enabled("check_proof", os.environ):
        baseline.proof = _prove(baseline, command)
    return code, full


def _prove(baseline: Baseline, command: str) -> dict[str, Any]:
    """What a passing check shows, from the same command at the base (`Baseline.at_base`, kept for a
    day per repository, base and command): `fixed` when it failed there and passes now, `green` when it
    passed there too (no regression, nothing more), and no state when the base could not tell. Never
    fails a run."""
    try:
        at = baseline.at_base(command)
    except Exception as exc:  # a proof is never worth a run
        return {"state": "", "why": clip(f"{type(exc).__name__}: {exc}", 200, one_line=True)}
    if at.get("cannot"):
        return {"state": "", "why": clip(str(at["cannot"]), 200, one_line=True)}
    if at.get("code") == 0:
        return {"state": PROOF_GREEN, "base": baseline.base}
    return {"state": PROOF_FIXED, "base": baseline.base, "failed_at_base": len(at.get("failures") or ())}


def _steady_runs(command: str, workdir: Path, baseline: Baseline | None) -> tuple[int | None, str]:
    """The check, run again once when it ran and failed on a few tests (`FLAKY_MAX`): a second
    run that passes means those tests flake, which says nothing of the work. Its pass stands,
    recorded as a `check_flaky` event with the tests and kept per repository; anything else is
    the first run's failure, unchanged. Work that fixes a flake (`Baseline.runs`) gets its runs
    instead (`_repeated_check`)."""
    if baseline is not None:
        baseline.flaked = False
    code, full = _timed_check(command, workdir, baseline)
    if baseline is not None and baseline.runs > 1 and (code == 0 or _ran_and_failed(code, full)):
        return _repeated_check(command, workdir, baseline, code, full)
    if not _ran_and_failed(code, full):
        return code, full
    failing = launch.check_failures(full, roots=(workdir,))
    if not failing or len(failing) > FLAKY_MAX:
        return code, full
    again, second = _timed_check(command, workdir, baseline)
    if again != 0:
        return code, full
    lines = sorted(clip(x, 200, one_line=True) for x in failing)
    if baseline is not None:
        with baseline._db() as db:
            db.add_event(baseline.task_id, "check_flaky", command=command, failures=lines)
            key = flaky_key(baseline.repo_dir)
            seen = json.loads(db.meta(key) or "{}")
            for line in lines:
                seen[line] = int(seen.get(line) or 0) + 1
            db.set_meta(key, json.dumps(dict(sorted(seen.items(), key=lambda kv: -kv[1])[:50])))
    return 0, second + "\n\n" + f"(locks: {len(lines)} test(s) failed on the first run and passed on the second: " \
        + "; ".join(lines) + ")"


def _repeated_check(command: str, workdir: Path, baseline: Baseline, code: int | None,
                    full: str) -> tuple[int | None, str]:
    """The check of work that fixes a flake, run `baseline.runs` times (the first given): it
    passes only when every run does. Every run failing the same tests is one steady failure,
    compared with the base as any is; runs that disagree are the flake still there
    (`Baseline.flaked`), never excused by the base. Kept as a `check_repeated` event."""
    results = [(code, full)]
    while len(results) < baseline.runs and results[-1][0] is not None:
        results.append(_timed_check(command, workdir, baseline))
    failed = [(c, out) for c, out in results if c != 0]
    shapes = {frozenset(launch.check_failures(out, roots=(workdir,))) for _, out in failed}
    steady = not failed or (len(failed) == len(results) and len(shapes) == 1)
    n, passed = len(results), len(results) - len(failed)
    with baseline._db() as db:
        db.add_event(baseline.task_id, "check_repeated", command=command, runs=n, passed=passed, steady=steady)
    if not failed:
        return 0, results[-1][1] + f"\n\n(locks: this work fixes a flaky test: `{command}` ran {n} times and " \
            "passed every time)"
    first = failed[0]
    if steady:
        return first
    baseline.flaked = True
    return (first[0] if first[0] is not None else 1), first[1] + (
        f"\n\n(locks: this work fixes a flaky test, so `{command}` ran {n} times: it passed {passed} of {n}. A "
        "flake that is fixed passes every run; this output is the first run that failed)")


def _verified(result: launch.WorkerResult, command: str, workdir: Path,
              baseline: Baseline | None = None) -> launch.WorkerResult:
    """A claimed pass checked by the repository's own command. The worker does not
    grade itself: a red check turns the pass into a code bug, with the check's
    output as the evidence the next attempt reads. A check that could not run at
    all is the environment's, never a pass and never a bug in the work. A red check
    whose every failing line also fails at the base (`baseline`) was there before the
    work: the pass stands, and that is recorded and said (`_against_base`)."""
    if baseline is not None:
        baseline.found = None
    code, full = _steady_check(command, workdir, baseline)
    output = full[-CHECK_OUTPUT_KEPT:]
    if code is None:
        # The whole check ran past its own time after the worker's own run passed: the machine's
        # load, as tests out of time are (`check_timed_out`), never an answer to climb from.
        timed = f"the whole check ran past {VERIFY_TIMEOUT_S}s"
        return dataclasses.replace(result, passed=False, failure=Failure.ENVIRONMENT, load=timed, starved="load",
                                   evidence=output or timed,
                                   summary=f"`{command}` timed out after the claimed pass ({timed}): "
                                           f"{result.summary}")
    if code == 0:
        return result
    tail = _tail_of(full, workdir, baseline)
    if (why := cannot_run(code, output)) is not None:
        return dataclasses.replace(
            result, passed=False, failure=Failure.ENVIRONMENT, evidence=output, check_tail=tail,
            summary=f"claimed a pass, but `{command}` could not run here ({why}): {result.summary}",
        )
    if timed := launch.check_timed_out(output):
        # The worker's own run passed and most of what failed here are tests out of time:
        # a machine busier than its CPUs, not the work. The level halves on it (`starved`).
        return dataclasses.replace(
            result, passed=False, failure=Failure.ENVIRONMENT, evidence=output, load=timed, starved="load",
            check_tail=tail,
            summary=f"claimed a pass, but `{command}` timed its tests out, as a loaded machine does ({timed}): "
                    f"{result.summary}",
        )
    if dropped := launch.check_offline(output):
        # The check could not reach the network (an install, a fetch): its exit says
        # nothing about the work, and the same check, waited for, may well pass.
        return dataclasses.replace(
            result, passed=False, failure=Failure.ENVIRONMENT, evidence=output, network=dropped,
            check_tail=tail,
            summary=f"claimed a pass, but `{command}` lost the network ({dropped}): {result.summary}",
        )
    before, compared = _against_base(baseline, command, full, workdir, claim=f"{result.summary}\n{result.evidence}")
    if before:
        return result
    shown = f"{output}\n\n{compared}" if compared else output
    failing = launch.check_failures(full, roots=(workdir,))
    if baseline is not None and baseline.unknown:
        # The base could not say what fails there: nothing shows the work caused this, so it is no
        # `code_bug` and no climb (`escalate._unknown_base`).
        return dataclasses.replace(
            result, passed=False, failure=Failure.ENVIRONMENT, evidence=shown, failing=failing,
            base_unknown=baseline.unknown, check_tail=_tail_of(full, workdir, baseline, compared),
            summary=f"claimed a pass, but `{command}` exited {code} and the base could not say whether its failures "
                    f"were there before: {result.summary}",
        )
    return dataclasses.replace(
        result, passed=False, failure=Failure.CODE_BUG, evidence=shown, failing=failing,
        check_tail=_tail_of(full, workdir, baseline, compared),
        summary=f"claimed a pass, but `{command}` exited {code}: {result.summary}",
    )


def _tail_of(full: str, workdir: Path, baseline: Baseline | None, compared: str = "") -> str:
    """What a failed check kept of its output (`launch.check_tail`), the paths of the work's
    directory and of the base's copy taken off."""
    roots = (workdir, baseline.repo_dir) if baseline is not None else (workdir,)
    return launch.check_tail(full, roots, compared)


#: Attempts that stopped before the worker could check its own work, through no
#: verdict of its own: the repository's check is run for them.
_UNCHECKED = frozenset({Failure.TURNS_EXHAUSTED})


def _settles(result: launch.WorkerResult, command: str | None) -> bool:
    """A worker that could not run the command that would show its work — refused
    it, or ran out of turns first — and did not call it a failure: on a
    task that has written something, the repository's own check can still
    decide. Its claim alone never would. Run by locks, the check costs the
    worker nothing, and a red one hands the next attempt the failing output."""
    if not command or result.passed:
        return False
    if result.failure is Failure.PERMISSION:
        return result.verdict in ("inconclusive", "pass")
    return result.failure in _UNCHECKED


def _ran_and_failed(code: int | None, output: str) -> bool:
    """A check that ran and failed on the work: not a timeout, not one that could not run,
    not a loaded machine's or a dropped network's. Only such a failure is compared with the base."""
    return bool(code) and cannot_run(code, output) is None and not launch.check_timed_out(output) \
        and not launch.check_offline(output)


def _settled(result: launch.WorkerResult, command: str, workdir: Path,
             baseline: Baseline | None = None) -> launch.WorkerResult:
    if baseline is not None:
        baseline.found = None
    code, full = _steady_check(command, workdir, baseline)
    output = full[-CHECK_OUTPUT_KEPT:]
    if result.failure is Failure.PERMISSION:
        cause = f"the worker was refused {', '.join(result.denied[:3])}"
    else:
        cause = "the worker ran out of turns before checking its work"
    before, compared = _against_base(baseline, command, full, workdir) if _ran_and_failed(code, full) \
        else (False, "")
    if before:
        return dataclasses.replace(
            result, passed=True, failure=None, evidence=output,
            summary=f"{result.summary} ({cause}; `{command}` failed only as it does at the base, in its place)")
    if code != 0:
        why = "timed out" if code is None else f"exited {code}"
        evidence = f"`{command}` {why}:\n{output}".strip() + (f"\n\n{compared}" if compared else "")
        return dataclasses.replace(result, evidence=evidence, check_tail=_tail_of(full, workdir, baseline, compared),
                                   summary=f"{result.summary} ({cause}; locks ran `{command}`, which {why})")
    return dataclasses.replace(
        result, passed=True, failure=None, evidence=output or f"`{command}` exited 0",
        summary=f"{result.summary} ({cause}; `{command}` passed in its place)",
    )


#: What a worker says when the failure its check shows was there before its work: one pattern per
#: way of saying it, each kept small enough to read.
_BASE_CLAIM = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"pre-?existing|already (?:fail\w*|broken|red)",
    r"(?:fail\w*|red) (?:at|on|in) the base",
    r"(?:at|on) the base (?:commit|branch)",
    r"before (?:my|this|the) (?:change|work)",
    r"not (?:caused|introduced) by (?:my|this|the)",
    r"unrelated to (?:my|this|the) (?:change|work|task)",
))
#: The failures a worker's own account may be of a failure that was already there: not a refusal, not a turn limit.
_CLAIMS_BASE = frozenset({Failure.CODE_BUG, Failure.TEST_BUG, Failure.INCONCLUSIVE, Failure.ENVIRONMENT})


def _claims_base(result: launch.WorkerResult) -> bool:
    """Whether a worker's report that did not pass says the check's failure was there before its
    work: a finding it marks `pre-existing`, or words that say so."""
    if any(f.get("cause") == "pre-existing" for f in result.findings):
        return True
    said = f"{result.summary}\n{result.evidence}"
    return any(pattern.search(said) for pattern in _BASE_CLAIM)


def _weigh_base_claim(result: launch.WorkerResult, command: str | None, workdir: Path,
                      baseline: Baseline | None, workspace: isolate.Workspace | None,
                      expected: tuple[str, ...] = ()) -> launch.WorkerResult:
    """A worker that wrote something and says the check fails as it did before its work: the claim is
    checked, never taken or dropped. locks runs the check and compares it with the base
    (`_against_base`): when every failing line was there too and every criterion the request lists
    (`expected`) is answered and met, the work passes; otherwise the worker's report stands as it was,
    with the comparison added for the next attempt to read. A check that passes, or cannot run, leaves
    the report alone, and so does an answer whose form failed (`shape`): with no single result block
    there is no report to weigh."""
    if not command or result.denied or result.shape or result.failure not in _CLAIMS_BASE \
            or not _claims_base(result):
        return result
    if not (isolate.has_changes(workspace) if workspace else bool(result.changed_paths)):
        return result
    if baseline is not None:
        baseline.found = None
    code, full = _steady_check(command, workdir, baseline)
    if not _ran_and_failed(code, full):
        return result
    before, compared = _against_base(baseline, command, full, workdir)
    left_out, not_met = criteria_mod.unmet(expected, result.criteria)
    if before and not left_out and not not_met and all(c.get("met") for c in result.criteria):
        return dataclasses.replace(
            result, passed=True, failure=None, verdict="pass", evidence=full[-CHECK_OUTPUT_KEPT:],
            summary=f"{result.summary} (locks: it said `{command}` failed before its work, and locks' own run "
                    "at the base shows the same failures, so the work passes as it stands)")
    if not compared:
        return result
    return dataclasses.replace(result, evidence=f"{result.evidence}\n\nwhat the worker said of the base, checked "
                                                f"by locks: {compared}".strip())


def _only_the_base(result: launch.WorkerResult, command: str | None, baseline: Baseline | None) -> bool:
    """A worker that stopped on a point (`spec_bug`, `architecture_bug`) whose point is the
    check failing on what already failed at the base: the check's failures were all there
    before the work (`baseline.found`), the worker names the check or one of those failures,
    and every criterion it answered is met. Anything else stays a decision."""
    if not command or baseline is None or not baseline.found:
        return False
    if any(not c.get("met") for c in result.criteria):
        return False
    said = f"{result.summary}\n{result.evidence}"
    failing = [str(line) for line in baseline.found.get("failures") or ()]
    return command in said or any(_named(line, said) for line in failing)


def _named(line: str, said: str) -> bool:
    """A failing line a worker's words name: its longest path or test name appears in them."""
    words = sorted((w for w in re.split(r"[\s:'\"()]+", line) if len(w) >= 6), key=len, reverse=True)
    return bool(words) and words[0] in said


def _stands(result: launch.WorkerResult, command: str | None, workdir: Path,
            baseline: Baseline | None = None) -> str:
    """Whether the work of a worker that reported a failure of the task (`spec_bug`,
    `architecture_bug`) stands anyway: "locks" when the repository's check, run by locks,
    passes on it; "worker" when there is none to run and the worker's own check is its
    evidence (shown, with at most the one criterion the open point leaves unmet); "" otherwise."""
    if command:
        if baseline is not None:
            baseline.found = None
        code, output = _steady_check(command, workdir, baseline)
        return "locks" if code == 0 or (_ran_and_failed(code, output) and _against_base(
            baseline, command, output, workdir)[0]) else ""
    unmet = sum(1 for c in result.criteria if not c.get("met"))
    return "worker" if result.evidence.strip() and unmet <= 1 and unmet < max(len(result.criteria), 1) else ""
