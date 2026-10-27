"""What a repository's own checks run: its scripts, whether they drive a browser, and its CI."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from cauce import ci

from .conftest import git

WORKFLOW = """\
# CI: the suite in memory, against Postgres, and the browser tests.
name: CI
on:
  pull_request:
  push:
env:
  DENO_VERSION: 2.9.7
jobs:
  verify:
    name: Check and build
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - run: deno install --frozen-lockfile
      - run: deno task check  # fmt, lint and the suite
      - run: deno task build
  postgres:
    runs-on: ubuntu-24.04
    services:
      postgres:
        image: postgres:16
        env:
          POSTGRES_HOST_AUTH_METHOD: trust
        ports:
          - 5432:5432
        options: >-
          --health-cmd "pg_isready -U postgres"
          --health-retries 12
    steps:
      - uses: actions/checkout@v4
      - name: Make a key
        run: |
          key="$(openssl rand -base64 48)"

          echo "KEY=${key}" >> "${GITHUB_ENV}"
      - name: Run the suite against the service
        env:
          DATABASE_URL: postgres://postgres@localhost:5432/app_test
          APP_TRUNCATE: "1"
        run: deno test -A tests/
  e2e:
    needs: verify
    runs-on: ubuntu-24.04
    steps:
    - run: deno task e2e
  deploy:
    runs-on: ubuntu-24.04
    steps:
      - run: ./deploy.sh
"""


@pytest.fixture
def project(git_repo: Path) -> Path:
    (git_repo / "deno.json").write_text(json.dumps({
        "tasks": {"check": "deno fmt --check . && deno lint . && deno task test",
                  "test": "APP_DB=memory deno test -A tests/", "build": "vite build",
                  "e2e": {"command": "deno test -A e2e/", "dependencies": ["build"]}},
        "imports": {"postgres": "npm:postgres@3.4.7"}}))
    (git_repo / "db.ts").write_text('const url = Deno.env.get("DATABASE_URL");\n'
                                    'const truncate = Deno.env.get("APP_TRUNCATE");\n')
    (git_repo / ".github" / "workflows").mkdir(parents=True)
    (git_repo / ".github" / "workflows" / "ci.yml").write_text(WORKFLOW)
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "ci")
    return git_repo


# --- the line reader ---------------------------------------------------------------------


def test_the_line_reader_takes_the_shapes_a_workflow_is_written_in():
    doc = ci.read(WORKFLOW)
    assert doc["name"] == "CI" and doc["on"] == {"pull_request": None, "push": None}
    assert doc["jobs"]["verify"]["steps"][2] == {"run": "deno task check"}
    service = doc["jobs"]["postgres"]["services"]["postgres"]
    assert service["image"] == "postgres:16" and service["ports"] == ["5432:5432"]
    assert service["options"].startswith('--health-cmd "pg_isready -U postgres"')
    key = doc["jobs"]["postgres"]["steps"][1]["run"]
    assert key.splitlines()[0] == 'key="$(openssl rand -base64 48)"' and key.splitlines()[-1].startswith("echo")
    assert doc["jobs"]["postgres"]["steps"][2]["env"]["APP_TRUNCATE"] == "1"
    assert doc["jobs"]["e2e"]["steps"] == [{"run": "deno task e2e"}]
    assert ci.read("a: 'it''s'\nb: [1, 2]\nc: \"x # y\"\n") == {"a": "it's", "b": "[1, 2]", "c": "x # y"}


@pytest.mark.parametrize("text", ["jobs:\n  a: b\n c: d\n", "just a line\n", "jobs: [\n"])
def test_a_shape_it_does_not_take_is_unreadable_not_a_guess(text):
    with pytest.raises(ci.Unreadable):
        doc = ci.read(text)
        if not isinstance(doc, dict) or not isinstance(doc.get("jobs"), dict):
            raise ci.Unreadable("no jobs")


# --- scripts and the browser ---------------------------------------------------------------


def test_a_command_runs_the_scripts_it_names(project):
    ran = ci.runs("deno task check", project)
    assert ran[0] == "deno task check" and "APP_DB=memory deno test -A tests/" in ran
    # a task's dependencies run before it
    assert ci.runs("deno task e2e", project) == ["deno task e2e", "deno task build && deno test -A e2e/",
                                                 "vite build"]
    (project / "package.json").write_text(json.dumps({"scripts": {"test": "vitest", "e2e": "npm run pw",
                                                                  "pw": "playwright test", "loop": "npm run loop"}}))
    assert ci.runs("npm test", project) == ["npm test", "vitest"]
    assert ci.runs("npm run e2e", project)[-1] == "playwright test"
    assert ci.runs("npm run loop", project) == ["npm run loop", "npm run loop"]  # a cycle ends
    assert ci.runs("npm ci && npm run nothing", project) == ["npm ci && npm run nothing"]


def test_a_check_that_runs_playwright_drives_the_browser(project):
    assert ci.browser(project, None) is None and ci.browser(project, "deno task check") is None
    assert "playwright" in ci.browser(project, "npx playwright test --project chromium")
    (project / "deno.json").write_text(json.dumps({"tasks": {"e2e": "npx playwright test"}}))
    assert ci.browser(project, "deno task e2e") == "its check runs playwright (`deno task e2e`)"


@pytest.mark.parametrize(("files", "why"), [
    ({"package.json": {"devDependencies": {"@playwright/test": "1.56.1"}}}, "@playwright/test in package.json"),
    ({"deno.json": {"imports": {"pw": "npm:playwright-core@1.56.1"}}}, "playwright-core in deno.json"),
    ({"deno.lock": {"specifiers": {"npm:playwright@1.56.1": "1.56.1"}}}, "playwright in deno.lock"),
    ({"package.json": {"scripts": {"test:e2e": "playwright test"}}}, "its test:e2e script runs playwright"),
])
def test_the_project_s_own_tests_drive_a_headless_browser(git_repo, files, why):
    for name, content in files.items():
        (git_repo / name).write_text(json.dumps(content))
    assert ci.browser(git_repo, None) == f"the project's own tests drive a headless browser ({why})"


def test_a_deno_jsonc_with_comments_is_read(git_repo):
    (git_repo / "deno.jsonc").write_text('{\n  // the tasks\n  "tasks": {"e2e": "playwright test", /* x */},\n}\n')
    assert ci.scripts(git_repo) == {"e2e": "playwright test"}


# --- what CI runs and a check leaves out ------------------------------------------------------


def test_ci_jobs_carry_their_commands_services_and_env(project):
    jobs, unreadable = ci.jobs(project)
    assert unreadable == []
    by = {j.name: j for j in jobs}
    assert by["postgres"].services == ("postgres",)
    assert by["postgres"].env == ("DENO_VERSION", "DATABASE_URL", "APP_TRUNCATE")
    assert by["postgres"].commands[-1] == "deno test -A tests/"
    assert by["verify"].commands == ("deno install --frozen-lockfile", "deno task check", "deno task build")


def test_a_check_that_covers_less_than_ci_names_the_jobs_it_leaves_out(project, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("APP_TRUNCATE", raising=False)
    note, unreadable = ci.left_out(project, "deno task check")
    assert unreadable == []
    # the suite runs, but not the build, not against the database, and the browser tests not at all; a
    # deploy is no check; DENO_VERSION is CI's own, no code reads it
    assert note == ("CI also runs: verify (`deno task build`); postgres (a postgres service, DATABASE_URL, "
                    "APP_TRUNCATE); e2e (`deno task e2e`), which this check does not" + ci.QUIET_HINT)
    covering = "DATABASE_URL=postgres://localhost/app APP_TRUNCATE=1 deno task check && deno task e2e"
    assert ci.left_out(project, covering) == (None, [])
    # an env the check runs with is set; a service the task starts is up
    monkeypatch.setenv("DATABASE_URL", "postgres://localhost/app")
    monkeypatch.setenv("APP_TRUNCATE", "1")
    assert ci.left_out(project, "deno task check && deno task e2e", services=("pg_ctl start@5432",))[0] == (
        "CI also runs: postgres (a postgres service), which this check does not" + ci.QUIET_HINT)
    assert ci.left_out(project, "deno task check && deno task e2e", services=("postgres -D data@5432",)) == (None, [])


def test_a_job_is_covered_only_when_the_check_runs_every_command_it_checks_with(git_repo):
    (git_repo / ".github" / "workflows").mkdir(parents=True)
    (git_repo / ".github" / "workflows" / "ci.yml").write_text(
        "jobs:\n  test:\n    steps:\n      - uses: actions/checkout@v4\n      - run: npm ci\n"
        "      - run: npx --yes playwright-core@1.56.1 install chromium\n      - run: |\n"
        "          KEY=\"$(openssl rand -hex 8)\"\n          echo \"KEY=$KEY\" >> \"$GITHUB_ENV\"\n"
        "      - run: npm run lint\n      - run: npm test\n      - run: npm run build\n"
        "  setup:\n    steps:\n      - run: npm ci\n")
    # one command of three is no cover, and the note names the ones left out; installs and the shell's
    # bookkeeping are no check, so a job that only readies itself is none either
    assert ci.left_out(git_repo, "npm run lint")[0] == (
        "CI also runs: test (`npm test`, `npm run build`), which this check does not" + ci.QUIET_HINT)
    assert ci.left_out(git_repo, "npm test")[0] == (
        "CI also runs: test (`npm run lint`, `npm run build`), which this check does not" + ci.QUIET_HINT)
    assert ci.left_out(git_repo, "npm run lint && npm test && npm run build") == (None, [])
    # a command continued on the next line is one command, and printing a tool's version checks nothing
    (git_repo / ".github" / "workflows" / "ci.yml").write_text(
        "jobs:\n  test:\n    steps:\n      - run: |\n          python -m pytest \\\n            -q\n"
        "          node --version\n          npx tsc --noEmit\n")
    assert ci.left_out(git_repo, "python -m pytest -q && npx tsc --noEmit") == (None, [])
    assert ci.left_out(git_repo, "npx tsc --noEmit")[0] == (
        "CI also runs: test (`python -m pytest -q`), which this check does not" + ci.QUIET_HINT)
    # a check behind a `cd` or an `export` is still a check, and `-v` is verbose, not a version
    (git_repo / ".github" / "workflows" / "ci.yml").write_text(
        "jobs:\n  test:\n    steps:\n      - run: npm ci\n      - run: cd api && npm test\n"
        "      - run: pip install -e .\n      - run: pytest -v\n      - run: export CI=1 && ruff check .\n")
    assert ci.left_out(git_repo, "npm run lint")[0] == (
        "CI also runs: test (`npm test`, `pytest -v`, `ruff check .`), which this check does not" + ci.QUIET_HINT)
    assert ci.left_out(git_repo, "cd api && npm test && pytest -v && ruff check .") == (None, [])


def test_an_unreadable_workflow_is_skipped_and_said(project):
    (project / ".github" / "workflows" / "broken.yaml").write_text("jobs:\n  a: b\n c: d\n")
    jobs, unreadable = ci.jobs(project)
    assert unreadable == [".github/workflows/broken.yaml"] and {j.name for j in jobs} >= {"postgres"}
    (project / ".github" / "workflows" / "ci.yml").unlink()
    assert ci.left_out(project, "deno task check") == (None, [".github/workflows/broken.yaml"])


def test_no_ci_says_nothing(git_repo, tmp_path):
    assert ci.jobs(git_repo) == ([], []) and ci.left_out(git_repo, "npm test") == (None, [])
    assert ci.jobs(tmp_path / "nowhere") == ([], [])


def test_a_check_that_runs_a_tool_its_script_runs_with_more_is_said(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {
        "test": "ng test --code-coverage --watch=false", "lint": "eslint src", "build": "ng build"}}))
    said = ci.bypassed("npx ng test --watch=false", tmp_path)
    assert said.startswith("this task's check `npx ng test --watch=false` runs `ng` itself, while `npm test` runs "
                           "`ng test --code-coverage --watch=false`: what it adds (--code-coverage) is not checked")
    assert "`--verify 'npm test'`" in said
    # through the script, the same command, another tool, or no project: nothing to say
    assert ci.bypassed("npm test", tmp_path) is None
    assert ci.bypassed("ng test --code-coverage --watch=false", tmp_path) is None
    assert ci.bypassed("pytest -q", tmp_path) is None
    assert ci.bypassed("ng build", tmp_path) is None
    assert ci.bypassed("npx ng test", None) is None
    assert "`npm run lint`" in ci.bypassed("CI=1 npx eslint", tmp_path)


def test_the_runner_a_check_uses_gives_the_command_for_the_tests_near_a_change(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"test": "jest --coverage", "e2e": "vitest"}}))
    assert ci.related("npm test", tmp_path) == ("jest", "npx jest --findRelatedTests {files}")
    assert ci.related("npm run e2e", tmp_path)[0] == "vitest"
    assert ci.related("python3 -m pytest -q", None)[0] == "pytest"
    assert ci.related("cargo test", None) is None


def test_a_job_quieted_here_is_named_in_no_plan(project, monkeypatch, capsys):
    from cauce import cli, repo
    from cauce.store import Store

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("APP_TRUNCATE", raising=False)
    monkeypatch.chdir(project)
    assert cli.main(["ci", "quiet", "e2e", "postgres"]) == 0
    assert "quiet here: e2e, postgres" in capsys.readouterr().out
    store = Store.open()
    try:
        quieted = ci.quiet(store, repo.key(project))
    finally:
        store.close()
    note, _ = ci.left_out(project, "deno task check", quieted=quieted)
    assert note == "CI also runs: verify (`deno task build`), which this check does not" + ci.QUIET_HINT
    assert cli.main(["ci"]) == 0
    listed = capsys.readouterr().out
    assert "e2e  (quiet)" in listed and "verify\n" in listed + "\n"
    assert cli.main(["ci", "speak", "postgres"]) == 0 and "quiet here: e2e" in capsys.readouterr().out


# --- the quick check ---------------------------------------------------------------------------


def _node(where: Path, deps: dict[str, str], scripts: dict[str, str] | None = None, *, installed=None,
          config: str | None = None) -> Path:
    """A JS project: its manifest, the tools it has installed (`node_modules/.bin`) and an ESLint config."""
    (where / "package.json").write_text(json.dumps({"devDependencies": deps, "scripts": scripts or {}}))
    for tool in [d for d in deps if "/" not in d] if installed is None else installed:  # a scoped package has no binary
        (where / "node_modules" / ".bin").mkdir(parents=True, exist_ok=True)
        (where / "node_modules" / ".bin" / tool).write_text("#!/bin/sh\n")
    if config:
        (where / config).write_text("export default [];\n")
    return where


def _python(where: Path, manifest: str = "", **files: str) -> Path:
    """A Python project: a pyproject with `manifest` in it, and files named `pkg__mod_py` → `pkg/mod.py`."""
    (where / "pyproject.toml").write_text(manifest)
    for name, text in files.items():
        path = where / name.replace("__", "/").replace("_py", ".py")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return where


def test_a_quick_checks_placeholders_fill_in_one_pass_and_every_name_is_one_shell_word(tmp_path):
    import shlex
    import subprocess

    names = ["src/my file.ts", "it's.ts", "a;b.ts", "$(touch pwned).ts", "{base}.ts", "tab\tname.ts"]
    said = ci.expand("npx eslint {files}", names, "abc123")
    assert shlex.split(said) == ["npx", "eslint", *names]
    assert ci.expand("npx eslint {files}", ["src/my file.ts", "c.ts"], "abc") == "npx eslint 'src/my file.ts' c.ts"
    diff = ci.expand("git diff {base} -- {files}", ["a b"], "HEAD~1")
    assert shlex.split(diff) == ["git", "diff", "HEAD~1", "--", "a b"]
    # the shell's own `${files}` and a brace expansion are no placeholders; a name that looks like an option is not one
    assert ci.expand("echo ${files} {a,b} {files}", ["x"], "b") == "echo ${files} {a,b} x"
    assert ci.expand("tool {files}", ["-rf.ts"], "b") == "tool ./-rf.ts"
    # run for real: names with spaces and shell metacharacters reach the command whole, and nothing runs
    (tmp_path / "my file.ts").write_text("x\n")
    (tmp_path / "$(touch pwned).ts").write_text("x\n")
    proc = subprocess.run(ci.expand("ls {files}", ["my file.ts", "$(touch pwned).ts"], "b"), shell=True,
                          cwd=tmp_path, capture_output=True, text=True, check=False)
    assert proc.returncode == 0
    assert not (tmp_path / "pwned").exists()


def test_a_given_quick_check_is_taken_as_typed_and_an_empty_diff_gives_it_nothing_to_run(tmp_path):
    given = ci.quick(tmp_path, "  npx eslint {files} && npx jest --findRelatedTests {files} --coverage=false  ")
    assert given.source == "--verify-fast"
    assert given.command(["src/a b.ts"], "abc") == \
        "npx eslint 'src/a b.ts' && npx jest --findRelatedTests 'src/a b.ts' --coverage=false"
    assert given.command([], "abc") is None
    assert ci.quick(tmp_path, "make fast BASE={base}").command(["x"], "abc") == "make fast BASE=abc"
    assert ci.quick(tmp_path, "   ") is None  # nothing given, nothing derivable here
    assert "<the files you changed>" in given.shown("abc") and "{files}" not in given.shown("abc")


def test_eslint_runs_on_the_changed_files_it_lints_when_the_project_has_it_configured_and_installed(tmp_path):
    quick = ci.derive(_node(tmp_path, {"eslint": "^9"}, config="eslint.config.js"))
    assert quick.source == "derived: eslint"
    assert quick.command(["src/a.ts", "src/my file.tsx", "README.md", "styles.css"], "b") \
        == "npx eslint src/a.ts 'src/my file.tsx'"
    assert quick.command(["README.md"], "b") is None


def test_jest_runs_the_tests_related_to_the_change_without_coverage(tmp_path):
    quick = ci.derive(_node(tmp_path, {"jest": "^29"}, {"test": "jest --coverage"}))
    assert quick.source == "derived: jest"
    assert quick.command(["src/a.js", "docs/x.md"], "b") == "npx jest --findRelatedTests src/a.js --coverage=false"


def test_vitest_is_called_directly_even_when_the_script_is_ng_test(tmp_path):
    quick = ci.derive(_node(tmp_path, {"vitest": "^3", "@angular/cli": "^20"}, {"test": "ng test --code-coverage"},
                            installed=["vitest"]))
    assert quick.command(["src/app/a b.ts"], "b") == \
        "npx vitest related 'src/app/a b.ts' --run --coverage.enabled=false"


def test_eslint_and_the_test_runner_chain_and_each_takes_only_what_it_can_run(tmp_path):
    quick = ci.derive(_node(tmp_path, {"eslint": "^9", "jest": "^29"}, config=".eslintrc.json"))
    assert quick.source == "derived: eslint + jest"
    assert quick.command(["src/a.ts"], "b") == \
        "npx eslint src/a.ts && npx jest --findRelatedTests src/a.ts --coverage=false"
    assert "<the lintable files you changed> && npx jest" in quick.shown("b").replace("npx eslint ", "")


def test_pytest_runs_the_changed_tests_and_the_ones_that_import_a_changed_module(tmp_path):
    _python(tmp_path, "[tool.pytest.ini_options]\n", src__pkg__mod_py="X = 1\n", src__pkg____init___py="",
            tests__test_mod_py="from pkg import mod\n", tests__test_other_py="import json\n",
            tests__test_dotted_py="import pkg.mod as m\n", tests__helpers_py="def h(): ...\n",
            tests__test_relative_py="from .helpers import h\n", tests__test_broken_py="def (: mod\n",
            tests__test_climbs_py="from ... import mod\n")
    quick = ci.derive(tmp_path)
    assert quick.source == "derived: pytest"
    # a module: the tests importing it, however they spell it
    assert quick.command(["src/pkg/mod.py"], "b") == "python -m pytest -x -q tests/test_dotted.py tests/test_mod.py"
    # a changed test runs itself; a helper the tests import by relative import finds them
    assert quick.command(["tests/test_other.py"], "b") == "python -m pytest -x -q tests/test_other.py"
    assert quick.command(["tests/helpers.py"], "b") == "python -m pytest -x -q tests/test_relative.py"
    # a package's __init__ is the package: every test importing it; a file that cannot be parsed, or a
    # relative import that climbs out of the project, is no import of it
    assert quick.command(["src/pkg/__init__.py"], "b") == \
        "python -m pytest -x -q tests/test_dotted.py tests/test_mod.py"
    # a module nothing imports, or a file that is no Python, names no test: nothing to run
    assert quick.command(["src/pkg/lonely.py", "README.md"], "b") is None


def test_ruff_checks_the_changed_python_files_and_a_coverage_plugin_is_switched_off_for_pytest(tmp_path):
    manifest = '[tool.ruff]\nline-length = 100\n[project.optional-dependencies]\ndev = ["pytest", "pytest-cov"]\n'
    _python(tmp_path, manifest, pkg__mod_py="X = 1\n", tests__test_mod_py="from pkg import mod\n")
    quick = ci.derive(tmp_path)
    assert quick.source == "derived: ruff + pytest"
    assert quick.command(["pkg/mod.py", "notes.md"], "b") == \
        "python -m ruff check pkg/mod.py && python -m pytest -x -q --no-cov tests/test_mod.py"
    assert quick.command(["notes.md"], "b") is None


def test_a_ruff_toml_alone_gives_ruff_and_no_tests(tmp_path):
    _python(tmp_path, "", pkg__mod_py="X = 1\n")
    (tmp_path / "ruff.toml").write_text("line-length = 100\n")
    assert ci.derive(tmp_path).command(["pkg/mod.py"], "b") == "python -m ruff check pkg/mod.py"


@pytest.mark.parametrize("build", [
    pytest.param(lambda p: None, id="no manifest at all"),
    pytest.param(lambda p: _node(p, {"eslint": "^9"}), id="eslint with no config"),
    pytest.param(lambda p: _node(p, {"eslint": "^9"}, installed=[], config="eslint.config.js"),
                 id="eslint configured but not installed: npx would download it"),
    pytest.param(lambda p: _node(p, {"jest": "^29"}, installed=[]), id="jest declared but not installed"),
    pytest.param(lambda p: _node(p, {"jest": "^29", "vitest": "^3"}, {"test": "ng test"}),
                 id="jest and vitest both, and no script says which runs the tests"),
    pytest.param(lambda p: _node(p, {"jest": "^29", "vitest": "^3"}, {"test": "vitest run && jest"}),
                 id="a script that runs both"),
    pytest.param(lambda p: _node(p, {"mocha": "^10", "@types/jest": "^29"}), id="a runner cauce does not know"),
    pytest.param(lambda p: _python(p, "[project]\nname = 'x'\n"), id="python with no linter or test runner declared"),
])
def test_no_quick_check_is_derived_when_the_repository_leaves_it_unclear(tmp_path, build):
    build(tmp_path)
    assert ci.derive(tmp_path) is None


def test_two_test_runners_are_told_apart_by_the_script_that_runs_the_tests(tmp_path):
    quick = ci.derive(_node(tmp_path, {"jest": "^29", "vitest": "^3"}, {"test": "vitest run --coverage"}))
    assert quick.source == "derived: vitest"


def test_a_quick_check_is_said_with_its_time_beside_the_full_checks(tmp_path):
    from cauce.text import span

    assert [span(s) for s in (0.4, 4, 59.6, 60, 192, 3725)] == ["0s", "4s", "1m 00s", "1m 00s", "3m 12s", "1h 02m"]
    said = ci.quick_said({"source": "derived: eslint + jest", "outcome": "passed", "fast_s": 4.2, "full_s": 192})
    assert said == "quick check (derived: eslint + jest) passed in 4s; the full check, run once, took 3m 12s"
    assert ci.quick_said({"source": "--verify-fast", "outcome": "failed", "fast_s": 3}) == \
        "quick check (--verify-fast) failed in 3s; the full check did not run"
    assert ci.quick_said({"source": "--verify-fast", "outcome": "skipped", "why": "the diff is empty",
                          "full_s": 70}) == \
        "quick check (--verify-fast) skipped (the diff is empty); the full check, run once, took 1m 10s"
