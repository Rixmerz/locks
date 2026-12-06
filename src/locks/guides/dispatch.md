# Sending work: `locks run`, its flags, permissions, Node, worktrees, workspaces, the queue

**Dispatch** with Bash, from the repository the work is in:

```bash
locks run - --verify "<the repo's own check, if one exists: tests, lint, build>" <<'EOF'
<the task, written so a stranger could do it>
EOF
```

**Write the task as headed parts**: `Request:` (the person's own words, quoted, nothing of yours),
`Observed:` (only what you read or ran, one line each, **each ending in its source**: a file path, or
the command in backticks, or a quoted output line), `Tasks:` (one item each, with a measurable
acceptance), `Out of scope:`, `Check:` (the exact command).

**A cause, or a technique to use, goes in neither `Request:` nor `Observed:` unless the person said
it.** The worker gets your words and none of your reasoning: a root cause you guessed after a look at
two files, or "use exact Decimal arithmetic", becomes the task, and the worker follows it instead of
finding what is wrong. Say what was seen and where; leave the why to the worker. locks keeps an
`Observed:` line that names no source (no path, no command in backticks, no quoted output) and marks it
in the brief as an "unverified note from the dispatcher": the worker is told to check it, not to
believe it. Items under `Observed:`, `Steps to reproduce:`, `Context:` or `Background:` (or `Contexto:`,
`Síntomas:`) are evidence: the brief carries them as context and no `S#` asks a pass to meet them.
Items under `Tasks:` are the criteria, and an indented line under an item continues it (its
`Acceptance:`). An acceptance the repository contradicts (a count of tests the file cannot have) is
reported by the worker as a `MISMATCH:` with the work done to its intent; it is not padded to match.

**Send the task on stdin through a quoted heredoc** (`-` as the text, `<<'EOF'`),
never inside double quotes. In a double-quoted argument the shell runs every
backtick and `$(…)` before locks sees the request: a task that quoted
`` `locks merge N` `` ran it, and started with those words missing. A quoted
heredoc passes the text as it is (`locks run - < request.md` reads a file the
same way); an empty stdin is refused (exit 2). `locks queue add -` takes it
the same way. Where a task id is wanted, a word that is not `N` or `#N` is
refused in one line (`locks merge`, `locks pr`), never a traceback.

`locks` is on the Bash tool's PATH while the plugin is enabled (it ships in
the plugin's `bin/`). Its full path is `${CLAUDE_PLUGIN_ROOT}/bin/locks`:
when `locks` alone is not found (exit 127 — an older Claude Code, or a
session opened before the plugin was installed), call it by that path. Never
do the work by hand because the command did not resolve.

Run it in the background when it may take a while, with the Bash tool's own
background run, or `--detach`: never with a trailing `&`, whose child dies with
the call's shell. It prints its task
number and each attempt on stderr as they happen, and its report when it
stops. A `warning:` line (no browser, servers that must be running) means
the task as written will not get far: say so to the person before waiting
on it. `locks run … --detach` queues it instead and starts its lane's
dispatcher: it prints the task number at once, and the ending reaches this
session as every queued task's does.

Write the task in full. The worker gets the person's own words from this
session that relate to it (locks' scribe puts them in its brief), but none
of your reasoning, what you read or what you decided: say in the task what
it needs of those. Add `--verify` whenever the repository has a command that proves the work — a
worker's own claim of success is not evidence, and locks runs the check
itself, so it needs no permission. The report says what the task cost;
nothing limits it for money: its room is its turns.
Pass `--kind` with the kind you read the request as, one of `explore`,
`review-routine`, `review-critical`, `plan`, `docs`, `test`, `ui`, `refactor`,
`implement`, `feature`, `debug-repro`, `debug-unclear` (`locks run --help`
lists them): you have read it already, and locks' classifier would read it
again in a model call of its own, a few seconds before the worker starts. Left
out, locks classifies it. A task that must change nothing says
"read-only" in its text: that is enough, whatever kind it gets.

A worktree is where the worker is pointed, not a sandbox. After each attempt
locks warns ("wrote outside its worktree", an `outside_write` event) when your
main checkout changed since before the launch, or the worker's Write/Edit calls
named paths outside the worktree. It detects; it does not prevent or undo, does
not see what a shell command wrote, and cannot tell your own edits from the
worker's: read the named paths before you merge.

A passing task may end with "its independent check is still running": that check
reads the kept branch after the ending, in another process, and a problem it
shows reopens the task, and locks queues one fix task for it on its own (from its
branch, or from the current one when that branch was merged; a second failure is
yours). `locks verdict N --wait` (the command the ending names)
prints its verdict as one line and JSON and exits 0 passed, 1 failed (the task
is open again), 6 still running when the wait ends, 7 none (nothing was
deferred, it decided nothing, or its process was lost). `locks tasks` and
`locks show N` mark a done task whose late check is out or failed.

Never pipe a run through `tail`, `head` or `grep`: the pipe hides its exit
code and holds back the lines that say it started. After launching one in
the background, read its output for `task #N started` before telling the
person it is running; a usage error there means nothing ran.

Workers run in Claude Code's auto mode, every model alike (a climb never
changes the permission regime), and the commands the project's own files ask
for (its tests, make, npm scripts, the `--verify` program) are allowed at
launch and listed in the run's output ("pre-approved for this project (on top of auto mode)", additions to the worker's normal tools, not a closed list; off with
`--no-project-allow` or the `project_allow` setting). A classifier lets safe
commands through, so most work needs no more rules. A refusal on a task that
passed its check is a warning, not a stop. What
it still refuses is named in the report with the rule that lets it through.
Keep rules for every task in this repository with `locks allow <rule>…` or a
preset (`locks allow --preset node`), instead of passing `--allow` to each
run; `locks run --dry-run` lists the rules workers here were refused before.
An absolute path in a rule takes two slashes: `Read(//abs/path)`. The
project's Node (`.nvmrc`, `.node-version`, `engines.node`) is put first on
the workers' PATH for them; when the project declares none and a
dependency needs a newer Node than the PATH has, an installed one that fits
is. A `warning: this task needs Node …` line means none installed fits:
tell the person before waiting on the task.

A worker works in its own worktree on `locks/task-<id>`: your checkout has
none of it until the branch is merged, and the worker does not see your
uncommitted changes. When the task builds on uncommitted work, or you will
go on in this checkout right after, add `--no-isolate`; a resume keeps it.

Work that spans two or more repositories (an API and its front end) is one
project when the folder that holds them is a workspace: one memory, one
board, and a task that spans both runs in the folder. When a report says
`this task spans N repositories` and they are tracked apart, offer the
person the command it gives (`locks workspace add <folder> --with …`); run
it only on their yes, since it moves what each repository kept to the
folder. `locks workspace list` shows the ones they have.

**livespec is a step of the work, not a tool the worker may ignore.** Before a worker
starts, locks indexes or refreshes the repository's livespec index (incrementally) and waits
for it up to `livespec_wait` seconds: 120 by default, `locks config livespec_wait 30` changes
it, 0 never waits. In a folder that holds several repositories it does each repository, never
the folder. Past the wait the task starts without the index: its plan says `still indexing …
this task runs without it` (`uses the index as it is` where a stale one exists), and the
index keeps building for the next task. With an index, locks reads it itself (no model, no tool for
the worker) and the worker's brief carries the answers as data, a dossier: the symbols the request
names and those of the files it names (where, signature, calls, callers, tests, specs), the specs its
words find with their requirement text, and for writing work the helpers whose names are close to
one it says to add. Bounded; what does not fit is said by count. The worker is not handed livespec's
server; only the independent check keeps it, read-only.
A task that writes or changes an OpenSpec spec must put
`@spec:<capability>-<requirement-name>` on the functions that implement it: the report and the
independent check name the specs it touched that no code names (a block for a spec the change
wrote, which also raises its risk to high so that check runs; a warning for one that was already
there). `locks stats` compares the tokens a run
spent, by kind, with livespec called against not called; `locks doctor` names repositories
whose index is missing or stale, and specs no code implements.

A worker that runs out of turns is checked with `--verify` by locks itself,
so a large change still gets its tests run; give one whenever a command can
tell whether the work is done.

For work that can wait, queue it instead — `locks queue add - <<'EOF'` … `EOF`. A
worker picks it up at once, in its own process that outlives this session;
its output says so. Work that needs another task's result first is queued
with `--after <task>`: it starts when that task passes, on the branch it
kept; never sleep or poll to start it yourself. When that task stops short,
its ending says what waits on it; dismissing it takes what waits off the
queue too, and each comes back to you as an ending (`locks resume N` starts
one on the base). Only when it says `locks work` runs the queue (the
person turned `autowork` off) start `locks work` in the background. Whether
a queued task runs beside the others or waits its turn is decided there,
not here.

## Where the check runs

A worker works in a worktree: a fresh copy with
only what git carries. A check that needs what the checkout holds and git
does not (a running Docker Compose or Sail stack named after the folder, a
gitignored `.env`, a local database) cannot run there: add `--no-isolate`,
and chain such tasks `--after` so one works in the checkout at a time. Not
sure? `locks run --dry-run` says what keeps the check from starting. Describe
the environment as the worker will find it, not as you see it ("the server
is up" is true in your checkout, not in a worktree). A surface covers every
file the request implies: deployment or proxy work holds its compose and CI
files too. To steer a resume, add to it: `locks resume N --unattended - <<'EOF'`.
