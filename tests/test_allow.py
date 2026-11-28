from __future__ import annotations

import pytest

from locks import allow


@pytest.mark.parametrize(
    ("command", "prefixes"),
    [
        ('~/bin/search -n -i "a|b;c" src; echo "exit $?"; git status --short', ["~/bin/search", "git status"]),
        ("source ~/.nvm/nvm.sh >/dev/null && nvm use 22 >/dev/null && npx tsc --noEmit 2>&1 | tail -15",
         ["source ~/.nvm/nvm.sh", "nvm", "npx tsc", "tail"]),
        ("cd /repo; python3 - <<'EOF'\nimport json; print(1)\nEOF", ["python3"]),
        ("bash -c 'source ~/.nvm/nvm.sh && npm run build'", ["source ~/.nvm/nvm.sh", "npm run build"]),
        ("FOO=1 BAR=2 npm run test -- --watch", ["npm run test"]),
        ("python -m pytest -q tests", ["python -m pytest"]),
        ("npm --prefix web run lint", ["npm"]),
        ('sed -i "s/a/b/" src/x.ts', ["sed"]),
        ("echo hi; cd x; true", []),
        ("$(which node) app.js", []),
        ('npm "unterminated', ["npm unterminated"]),
    ],
)
def test_a_shell_line_becomes_one_prefix_per_command_it_chains(command, prefixes):
    assert allow.commands(command) == prefixes


def test_every_tool_gets_a_rule_a_person_can_pass():
    assert allow.rules("Bash", {"command": "npm run build && npx eslint src"}) == [
        "Bash(npm run build:*)", "Bash(npx eslint:*)"]
    assert allow.rules("Bash", {"command": "cd src"}) == []  # a bare `Bash` would allow every command
    # an absolute path takes two slashes; one would be read from the settings file
    assert allow.rules("Write", {"file_path": "/tmp/report.md"}) == ["Write(//tmp/report.md)"]
    assert allow.rules("Read", {"file_path": "//tmp/x"}) == ["Read(//tmp/x)"]
    assert allow.rules("Edit", {"file_path": "src/app.ts"}) == ["Edit(src/app.ts)"]
    assert allow.rules("NotebookEdit", {"notebook_path": "/n.ipynb"}) == ["NotebookEdit(//n.ipynb)"]
    assert allow.rules("WebFetch", {"url": "https://docs.example.org/a"}) == ["WebFetch(domain:docs.example.org)"]
    assert allow.rules("WebFetch", {"url": "not a url"}) == []
    assert allow.rules("Glob", None) == ["Glob"]


def test_refusals_recorded_as_calls_are_read_back_to_rules():
    cut = 'Bash(~/bin/search -n "a|b" src; echo "exit $?"; g...)'
    assert allow.from_refusals([cut, "Bash(npx tsc --noEmit)", "Read(/abs/file)", "Glob", "Bash(npx tsc -p x)"]) == (
        "Bash(~/bin/search:*)", "Bash(npx tsc:*)", "Read(//abs/file)", "Glob")
    assert allow.from_refusals(["WebFetch(https://example.org/x)"]) == ("WebFetch(domain:example.org)",)


def test_a_refusal_cut_short_keeps_every_whole_program_it_names():
    refused = [
        'Bash(~/bin/search -n -i "role" app/src/core api/src/middleware api/src/rou...)',  # cut in its arguments
        "Bash(sed -n 1,14p a.js; cd ..; git status --short; git log -...)",
        "Bash(cd /work/api && grep -rn \"onlyAdmin\" src; sed -i \"s/, 're...)",  # cut inside a quote
        "Bash(cd /work/api && source ~/.nvm/nvm.sh >/dev/null; nvm use ...)",
        'Bash(cd /work/app && PATH="$HOME/.nvm/versions/node/v22/b...)',  # only an assignment before the cut
        "Bash(g...)",  # the program itself was cut
    ]
    assert allow.from_refusals(refused) == (
        "Bash(~/bin/search:*)", "Bash(sed:*)", "Bash(git status:*)", "Bash(git log:*)", "Bash(grep:*)",
        "Bash(source ~/.nvm/nvm.sh:*)", "Bash(nvm:*)")


def test_no_suggestion_is_a_bare_tool_name_that_allows_everything_the_tool_does():
    """`cd app && echo hi` chains no program a rule can name: the suggestion used to be a bare `Bash`,
    which allows every command, printed as `--allow 'Bash'`."""
    for command in ("cd app && echo hi", "echo hi; true", "$(which node) app.js", ""):
        assert allow.rules("Bash", {"command": command}) == [], command
    assert allow.rules("Bash", None) == [] and allow.rules("Bash", {}) == []
    for tool in ("Read", "Write", "Edit", "MultiEdit", "NotebookEdit"):
        assert allow.rules(tool, {}) == [], tool  # no path: a rule of the tool alone allows every file
    # read back from what an older task recorded
    assert allow.from_refusals(["Bash(cd app && echo hi)", "Bash", "Read", "Write()", "Bash(npm run build)"]) == (
        "Bash(npm run build:*)",)
    # a tool with no pattern of its own keeps the only rule that names it
    assert allow.rules("mcp__browser__navigate", {"url": "x"}) == ["mcp__browser__navigate"]
    assert allow.from_refusals(["Glob", "mcp__browser"]) == ("Glob", "mcp__browser")
