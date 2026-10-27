# Sending work: `cauce run`, its flags, permissions, Node, worktrees, workspaces, the queue

**Dispatch** with Bash, from the repository the work is in:

```bash
cauce run "<the task, written so a stranger could do it>" \
    --verify "<the repo's own check, if one exists: tests, lint, build>"
```

`cauce` is on the Bash tool's PATH while the plugin is enabled (it ships in
the plugin's `bin/`). Its full path is `${CLAUDE_PLUGIN_ROOT}/bin/cauce`:
when `cauce` alone is not found (exit 127 — an older Claude Code, or a
session opened before the plugin was installed), call it by that path. Never
do the work by hand because the command did not resolve.

Run it in the background when it may take a while: it prints its task
number and each attempt on stderr as they happen, and its report when it
stops. A `warning:` line (no browser, servers that must be running) means
the task as written will not get far: say so to the person before waiting
on it. `cauce run … --detach` queues it instead and starts its lane's
dispatcher: it prints the task number at once, and the ending reaches this
session as every queued task's does.

Write the task in full. The worker gets the person's own words from this
session that relate to it (cauce's scribe puts them in its brief), but none
of your reasoning, what you read or what you decided: say in the task what
it needs of those. Add `--verify` whenever the repository has a command that proves the work — a
worker's own claim of success is not evidence, and cauce runs the check
itself, so it needs no permission. The report says what the task cost;
nothing limits it for money: its room is its turns.

When the check is slow (a full suite, an Angular build), add a quick one beside it:
`--verify-fast "<cmd>"`, scoped to the diff. `{files}` is the files the task changed
against its base (space-separated, shell-quoted, deleted ones left out) and `{base}` the
base ref: `--verify-fast 'npx eslint {files} && npx jest --findRelatedTests {files}
--coverage=false'`. The worker is told to run it between edits instead of the full
`--verify`, and cauce runs it itself on a claimed pass before the full check: a red one
goes back to the worker in seconds, with its output. It never decides anything: a quick
pass only lets the full `--verify` run, once, and that alone passes or fails the task;
coverage thresholds belong to the full check. An empty diff skips it. Left out, cauce
derives one only when the repository's files make it safe: ESLint on the changed lintable
files (configured and installed), Jest `--findRelatedTests`, Vitest `related` (called
directly, even when the script is `ng test`), pytest on the changed tests and the tests
that import a changed module, ruff on the changed `.py` files. When it cannot tell (Jest
and Vitest both with no script naming one, a tool not installed) there is none. A task
with no `--verify` has no quick check either. The ending says which one ran and how long
it took beside the full check. `cauce queue add` and `cauce workflow run` take
`--verify-fast` too.
Pass `--kind` with the kind you read the request as, one of `explore`,
`review-routine`, `review-critical`, `plan`, `docs`, `test`, `ui`, `refactor`,
`implement`, `feature`, `debug-repro`, `debug-unclear` (`cauce run --help`
lists them): you have read it already, and cauce's classifier would read it
again in a model call of its own, a few seconds before the worker starts. Left
out, cauce classifies it. A task that must change nothing says
"read-only" in its text: that is enough, whatever kind it gets.

Never pipe a run through `tail`, `head` or `grep`: the pipe hides its exit
code and holds back the lines that say it started. After launching one in
the background, read its output for `task #N started` before telling the
person it is running; a usage error there means nothing ran.

Workers run in Claude Code's auto mode (Haiku workers bypass permissions):
a classifier lets safe commands through, so most work needs no rules. What
it still refuses is named in the report with the rule that lets it through.
Keep rules for every task in this repository with `cauce allow <rule>…` or a
preset (`cauce allow --preset node`), instead of passing `--allow` to each
run; `cauce run --dry-run` lists the rules workers here were refused before.
An absolute path in a rule takes two slashes: `Read(//abs/path)`. The
project's Node (`.nvmrc`, `.node-version`, `engines.node`) is put first on
the workers' PATH for them; when the project declares none and a
dependency needs a newer Node than the PATH has, an installed one that fits
is. A `warning: this task needs Node …` line means none installed fits:
tell the person before waiting on the task.

A worker works in its own worktree on `cauce/task-<id>`: your checkout has
none of it until the branch is merged, and the worker does not see your
uncommitted changes. When the task builds on uncommitted work, or you will
go on in this checkout right after, add `--no-isolate`; a resume keeps it.

Work that spans two or more repositories (an API and its front end) is one
project when the folder that holds them is a workspace: one memory, one
board, and a task that spans both runs in the folder. When a report says
`this task spans N repositories` and they are tracked apart, offer the
person the command it gives (`cauce workspace add <folder> --with …`); run
it only on their yes, since it moves what each repository kept to the
folder. `cauce workspace list` shows the ones they have.

A worker that runs out of turns is checked with `--verify` by cauce itself,
so a large change still gets its tests run; give one whenever a command can
tell whether the work is done.

For work that can wait, queue it instead — `cauce queue add "<task>"`. A
worker picks it up at once, in its own process that outlives this session;
its output says so. Work that needs another task's result first is queued
with `--after <task>`: it starts when that task passes, on the branch it
kept; never sleep or poll to start it yourself. When that task stops short,
its ending says what waits on it; dismissing it takes what waits off the
queue too, and each comes back to you as an ending (`cauce resume N` starts
one on the base). Only when it says `cauce work` runs the queue (the
person turned `autowork` off) start `cauce work` in the background. Whether
a queued task runs beside the others or waits its turn is decided there,
not here.
