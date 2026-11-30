"""Three fixes from the insight of 2026-11-29: a Prisma client's folder in the surfaces, a MISMATCH: line
anywhere in a summary, and an independent check that failed with no finding asked once more."""
from __future__ import annotations

import json

import pytest

from locks import dispatch, flow, launch, surfaces, verifying
from locks.launch import WorkerResult
from locks.matrix import Cell
from locks.reporting import Options

from .conftest import git
from .test_retrial import Script, kind, run

# --- S1: the generated client rides with the schema -------------------------------------------------------


def _prisma(repo, output):
    (repo / "prisma").mkdir()
    line = f'  output   = "{output}"\n' if output else ""
    (repo / "prisma" / "schema.prisma").write_text(
        'datasource db {\n  provider = "postgresql"\n  url = env("U")\n}\n\n'
        f'generator client {{\n  provider = "prisma-client"\n{line}}}\n')


def test_the_generated_client_folder_joins_the_surfaces_of_a_prisma_schema(tmp_path):
    _prisma(tmp_path, "../generated/prisma")
    (tmp_path / "generated" / "prisma").mkdir(parents=True)
    got = surfaces.with_generated_client(("src/**", "prisma"), tmp_path)
    assert got == ("src/**", "prisma", "generated/prisma/**")
    assert surfaces.allows(got, "generated/prisma/internal/class.ts")


def test_nothing_is_added_without_an_output_a_folder_or_the_schema_in_the_surfaces(tmp_path):
    _prisma(tmp_path, None)
    assert surfaces.with_generated_client(("prisma",), tmp_path) == ("prisma",)
    other = tmp_path / "other"
    other.mkdir()
    _prisma(other, "../generated/prisma")
    # the output folder does not exist
    assert surfaces.with_generated_client(("prisma",), other) == ("prisma",)
    (other / "generated" / "prisma").mkdir(parents=True)
    # the surfaces leave the schema out, or are empty
    assert surfaces.with_generated_client(("src/**",), other) == ("src/**",)
    assert surfaces.with_generated_client((), other) == ()


def test_dispatch_judges_a_schema_task_beside_one_writing_its_client_as_touching(tmp_path):
    _prisma(tmp_path, "../generated/prisma")
    (tmp_path / "generated" / "prisma").mkdir(parents=True)
    schema = {"id": 1, "cwd": str(tmp_path), "options": json.dumps({"surfaces": ["prisma"]})}
    client = {"id": 2, "cwd": str(tmp_path), "options": json.dumps({"surfaces": ["generated/prisma/**"]})}
    assert dispatch.declared_surfaces(schema) == ("prisma", "generated/prisma/**")
    decision = flow.by_surfaces(client, [schema])
    assert decision is not None and not decision.parallel
    # a task with no directory recorded keeps what it declared
    assert dispatch.declared_surfaces({"options": json.dumps({"surfaces": ["prisma"]})}) == ("prisma",)


def test_an_output_outside_the_repository_is_never_added(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _prisma(repo, "../../elsewhere")
    (tmp_path / "elsewhere").mkdir()
    assert surfaces.with_generated_client(("prisma",), repo) == ("prisma",)


# --- S2: a MISMATCH: line anywhere ------------------------------------------------------------------------


@pytest.mark.parametrize(("summary", "first", "later"), [
    ("MISMATCH: asked 3, found 2", True, False),
    ("Done.\nMISMATCH: asked 3, found 2", False, True),
    ("Done.\n  mismatch : asked 3", False, True),
    ("Done; there was no MISMATCH: here", False, False),
    ("", False, False),
])
def test_a_mismatch_line_is_read_at_the_start_or_later(summary, first, later):
    assert launch.mismatch(summary) is first
    assert bool(launch.mismatch_line(summary)) is later
    if later:
        assert launch.mismatch_line(summary).lower().startswith("mismatch")


# --- S3: a failing check with no finding is asked again ---------------------------------------------------

FOUND = {"where": "src/a.py:3", "what": "drops the sign", "evidence_class": "deterministic",
         "cause": "introduced", "proof": "pytest -k sign fails"}


class Verifier:
    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def __call__(self, spec):
        self.prompts.append(spec.prompt)
        return self.answers.pop(0)


def _spec(tmp_path):
    return launch.LaunchSpec(prompt="check it", cell=Cell("opus", "high"), launch_dir=tmp_path)


def _failed(**kw):
    return WorkerResult(False, None, "it is wrong", verdict="fail", cost_usd=0.1, session_id="s1", **kw)


def test_a_fail_with_no_finding_is_asked_once_more_and_its_findings_stand(tmp_path):
    ask = Verifier(_failed(findings=(FOUND,)))
    got = verifying._refound(_failed(), _spec(tmp_path), ask)
    assert got.findings == (FOUND,)
    assert got.session_id == "s1"
    assert got.cost_usd == pytest.approx(0.2)
    assert len(ask.prompts) == 1
    assert ask.prompts[0].endswith(verifying.REFIND)


def test_a_second_empty_answer_leaves_the_verdict_for_the_summary_fallback(tmp_path):
    ask = Verifier(_failed())
    got = verifying._refound(_failed(), _spec(tmp_path), ask)
    assert got.verdict == "fail"
    assert not got.findings
    assert len(ask.prompts) == 1


@pytest.mark.parametrize("verdict", [
    WorkerResult(True, None, "fine", verdict="pass"),
    _failed(findings=(FOUND,)),
    WorkerResult(False, None, "unsure", verdict="inconclusive"),
])
def test_a_check_that_passed_found_something_or_did_not_decide_is_not_asked_again(tmp_path, verdict):
    ask = Verifier()
    assert verifying._refound(verdict, _spec(tmp_path), ask) is verdict
    assert not ask.prompts


# --- S1 through a run: a worker's write to the client is no stray path ----------------------------------------


@pytest.mark.usefixtures("no_verifier")
def test_a_run_lets_its_worker_write_the_generated_client_beside_the_schema(git_repo, store):
    _prisma(git_repo, "../generated/prisma")
    (git_repo / "generated" / "prisma").mkdir(parents=True)
    (git_repo / "generated" / "prisma" / "client.ts").write_text("export {}\n")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "prisma")
    wrote = ("generated/prisma/client.ts",)
    said = WorkerResult(True, None, "Added the column.", evidence="ok", cost_usd=0.1, changed_paths=wrote)
    report = run("add a column to the schema", git_repo, store, Options(surfaces=("prisma/schema.prisma",)),
                 registry={}, launcher=Script(said, write=wrote[0]), classifier=kind("implement"))
    assert store.last_event(report.task_id, "outside_surfaces") is None
    assert report.status == "done"
