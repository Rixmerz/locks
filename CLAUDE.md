# cauce — project instructions

cauce is the core that routes Claude Code work: classify, choose a model ×
effort cell, run a one-shot worker with exactly the tools and capabilities its
task needs, check the result, escalate on evidence, remember what failed. It is
installed as a plugin and its guidance runs in other people's repositories —
treat `commands/` and every prompt string in `src/` with the same care as code.

## Layout

| Path | What lives there |
|---|---|
| `src/cauce/matrix.py` | models, the five efforts and their purpose, the ladder per kind; a model's default effort reads cells recorded before it had the dial |
| `src/cauce/classify.py` | rules first, Haiku for the rest; `frontier` only by tag |
| `src/cauce/escalate.py` | failure kind → move (retry, more effort, next model, more turns, replan) |
| `src/cauce/launch.py` | one attempt as `claude -p`: argv, the result contract, parsing, git-read changes |
| `src/cauce/capabilities.py` | which MCP servers a worker gets, from the user-level registry |
| `src/cauce/mcp_guard.py` | a JSON-RPC guard between a worker and an MCP server: the calls a policy refuses never reach the server; stdlib, imports nothing of cauce |
| `src/cauce/plugins.py` | neighbours the person installed as Claude Code plugins (layout-inspector, rastro), read from the plugin cache or PATH and handed over as capabilities with their skill; `versions` is the one reader of the cache (folders only, never a `temp_*` clone `/plugin` left half done) |
| `src/cauce/roles.py` | what a worker is: role files (bundled `roles/`, the person's in their cauce home), `extends` and `match`, skills found by name and put into the worker's system prompt |
| `src/cauce/teams.py` | the person's teams of roles and which one each project uses (kept in their cauce home); a project's team bounds the kinds it is classified into; `team_cli.py` is `cauce roles …` and `cauce team …` |
| `src/cauce/survey.py` | what this machine says about how the person works (`cauce survey`): every Claude Code session it kept (requests, shapes, friction, errors and the call that passed after them) and each repository's commit history; read only, no model |
| `src/cauce/investigate.py` | `cauce investigate`: one read-only worker per project (and per plugin to take on), each in its own lane, wearing the internal `surveyor` role, briefed with the deep survey; their `cauce-report` blocks kept on the tasks, nothing filed |
| `src/cauce/insights.py` | what the person's projects say about the teams they need (`cauce team insights`): kinds asked and how each went, languages, checks, the team each uses; read only, no model |
| `src/cauce/criteria.py` | a request's listed items as criteria `S1..Sn`, verbatim; a pass answers each |
| `src/cauce/findings.py` | findings as records: where, what, `evidence_class`, `cause`; which block a change |
| `src/cauce/ledger.py` | a review's findings as one frozen ledger `F1..Fn`: who decides each row (refuter, fix, re-check), two rounds, then the person |
| `src/cauce/specs.py` | whether a repository's OpenSpec specs keep up with its code: days and code commits since `openspec/` changed, the writing brief's line and the ending's offer; git only, no model |
| `src/cauce/tracer.py` | the TRACER method of a repository that keeps one (`docs/tracer/`): the method's files in a writing brief, and the CORRECT lines of the flows a request names and the anti-pattern catalogue in the independent check's; read only |
| `src/cauce/risk.py` | a change's tier (passive, medium, high) from its request, kind and files; only raised; no model |
| `src/cauce/points.py` | a task's size on the Fibonacci scale, no model: the estimate when it is planned (criteria, kind, risk and its areas, files named, livespec's reach, length) and the realized size when it ends (files, lines, turns, wall time, attempts) |
| `src/cauce/standards.py` | where a repository's tasks of each kind and size start, as measured: a standard per points band, the calibration's two rules, each change's verdict and its revert; recorded, never edited |
| `src/cauce/evolution.py` | the evolution history: a snapshot a day per repository and kind, the report (`cauce evolution`, the UI's Evolution), and `settle`, which the hooks and the dispatcher run after work ends |
| `src/cauce/surfaces.py` | where a task may write (`--surface`, a step's `surfaces`): checked after each attempt, and whether two tasks can never touch the same file |
| `src/cauce/phase.py` | what a running worker is doing (exploring, implementing, checking), read from the tail of the tool-call log |
| `src/cauce/progress.py` | how far a running task got: time against its kind's usual here, its stage (worker, cauce's check, the independent check), what its worker wrote so far (its worktree's git: counts, names, `peek`'s diff, `texts` before and after), the request's items as its subtasks, a worker gone quiet; read only, no model |
| `src/cauce/roles_internal/` | roles cauce runs itself and no team holds: the independent `verifier`, and the `surveyor` that investigates for `/cauce:init` |
| `skills/init/` | the plugin's one skill (`/cauce:init`): scope and an estimate of its cost agreed with the person, `cauce investigate` digs, and from the reports one team for every flow, one workflow per flow, and the memory of what was solved, through cauce's own commands only |
| `docs/images/` | the README's screenshots of `cauce ui`, taken on demo data with generic project names |
| `src/cauce/roles/`, `src/cauce/skills/` | the bundled team and the skills it carries; every vendored skill keeps its license, and `skills/README.md` credits it and lists what cauce changed |
| `src/cauce/adapters/` | neighbours the core *adopts*: read their data, brief, route and assess with it. `livespec.py` is the first; `engram.py` reads the team's engram memory over its server and writes to it only opt-in |
| `src/cauce/config.py` | cauce's settings (`livespec`, `parallel`, `autowork`, `names`, `notes`, `scribe`, `prune`, `plugins`, `verifier`, `race`, `route`, `primer`, `trunk`, `overlap`, `late_verifier`, `specs`, `tracer`, `habit_review`, `habit_auto`, `role_trials`, `engram`, `engram_write`, `delegate`, all on/off; `compact`, a word; `max_parallel`, `auto` or a number; `lane_unpause_minutes`, a number), copied from plugin options by SessionStart |
| `src/cauce/ci.py` | what a repository's own checks run, read from its files: the scripts a command names (package.json, deno.json), whether its tests drive a headless browser, and its CI's jobs (`.github/workflows/*.yml`, a line reader, no YAML dependency) with the services and env each sets, and the jobs a person quieted per repository; the quick check (`ci.quick`: the person's `--verify-fast` or one derived from those files, `{files}` and `{base}` filled in) |
| `src/cauce/orchestrate.py` | the loop: plan, attempt, verify, move, remember |
| `src/cauce/signature.py` | the tool-call signature and the append-only log the PostToolUse fast path writes; imports nothing heavy |
| `src/cauce/habits.py` | mining sequences per repository (and the ones several repositories share), recipes for the brief, and approval-gated habit hooks |
| `src/cauce/usage.py` | tokens per model from session transcripts and their subagents' (counted to the delegation that started each), spend by model and cell, and what a task's or a session's own turns cost |
| `src/cauce/flow.py` | the queue's dispatcher (`cauce work`): lanes per repository, each task its own `cauce run-queued` process, as many at once as the machine's level allots each lane (`pick`), the stale sweep; a detached dispatcher at its task limit hands queued work to a fresh one |
| `src/cauce/capacity.py` | how many workers this machine runs at once: the level, kept in the cauce home, that starts at what the machine holds and rises or halves on the API's and the machine's own signals, and its allotment to the lanes by reserve and lending; stdlib |
| `src/cauce/dispatch.py` | Haiku's call on whether a queued task runs beside running work or waits, and the one-dispatcher-per-repository lock the `++` hook starts it under; light, the hook imports it |
| `src/cauce/split.py` | a request that is several tasks, as its pieces (`cauce split`): by its listed items with no model, else Haiku read strictly as a plan's parts; `--queue` starts them on what the task kept |
| `src/cauce/merging.py` | kept branches merged into the person's checkout on their word (`cauce merge`: the ones that touch no other first, the check after each, a conflict aborted), and a draft pull request with the verdict (`cauce pr`) |
| `src/cauce/guides/` | the orchestration skill's detail, a topic at a time (`cauce guide <topic>`): the skill itself stays short |
| `src/cauce/after.py` | work queued after other work (`--after`): held in its options until that task or run passes, refused when it cannot pass, released onto the branch it kept (or the base, once merged), and the line every view says of why it waits; light, `stops` and `dispatch` read it |
| `src/cauce/store.py` | SQLite memory: tasks, messages, attempts, problems and fixes, notes |
| `src/cauce/revisions.py` | a role's lessons per repository, improved by measured trial: proposed by Haiku from the role's dead ends and verifier blockers there, tried in alternating arms, adopted, dropped or reverted, every record appended to `role_revisions`; `cauce roles revisions` reads it |
| `src/cauce/racing.py` | whether racing a first try paid, per repository and kind: each race read from its attempts (rung, start, neither), the rung's wins and the time to pass against climbs, the judgement `race_cell` and `cauce stats` read; no model |
| `src/cauce/cells.py` | where a lesson belongs: the area a path or a change is in, the role that met it, or everyone (`scope`); the text a failure is kept and matched by (a workflow step's goal, never its template); the cell's primer (how its workers got oriented) and its trial; no model |
| `src/cauce/doctor.py` | `cauce doctor`: states the store should never hold, each a bug that shipped turned into a query (broken: stuck now; suspect: over the last days); read only, no model; SessionStart names what is broken |
| `src/cauce/environment.py` | `cauce doctor`'s other half: faults of the environment tasks run in, read from the host (a verify's Python that resolves nowhere, old plugin installs and a `cauce` on PATH that runs one, a stale livespec index, tests whose outcome depends on the PATH); a finding may carry the safe, reversible fix `--fix` runs; never from a hook; stdlib |
| `src/cauce/pyenv.py` | the Python programs a check names, whether they resolve in a worktree (its `.venv/bin` first, then PATH), and the steps that make the virtualenv there (`uv sync --extra dev`, else `venv` + `pip`); the runner makes it before the check instead of exiting 127; stdlib |
| `bench/review/` | the review benchmark: real review chains (one review, two blind ones, two with different purposes, a classifier before a quality check) on a change with planted bugs, matched by `analyze.py`; what it measured is in its README |
| `bench/memory/` | the memory benchmark: real workers on a small pricing engine, judged by hidden tests, cold against briefed with a teacher's memory; what it measured is in its README (real money: run on purpose) |
| `src/cauce/notes.py` | what a project knows, by topic: notes, typed links between them, anchors to code that send them to review; filed by Haiku, recalled by topic, file and one link away; constraints, the rules a change must meet, briefed apart as requirements |
| `src/cauce/models.py` | what `--model` gets for an alias (the alias, or a person's pin), the model that served an attempt, and workers lagging the person's sessions |
| `src/cauce/grants.py` | what workers may do: the permission mode per model (auto; Haiku bypasses) and the rules a person keeps per repository with `cauce allow` |
| `src/cauce/runtime.py` | the Node a project declares (`.nvmrc`, `.node-version`, `engines.node`), or its installed dependencies need when it declares none, found among nvm's and put first on a worker's PATH |
| `src/cauce/allow.py` | a refused call → the `--allow` rules that let it through, one per program; suggestions only, nothing is granted |
| `src/cauce/lanepause.py` | when a stopped task pauses its lane (only for queued work that depends on it through files), how long a pause may last (`thaw`, `config.lane_unpause_minutes`; never past a stop only the person clears), and the one line every view says of a pause; light, the dispatcher, hooks, UI, ACP and `doctor` read it |
| `src/cauce/stops.py` | why a task stopped, who made the call, and the command that continues it; one account on its `finished` event; light, the hooks and the UI read it |
| `src/cauce/orchestrator.py` | which session orchestrates a project (`.cauce/orchestrator.json`): claimed by sending work, handed on by a relay, a clear in its place or going quiet, with the work the old one sent; stdlib |
| `src/cauce/project.py` | a project's `.cauce/` folder: enrollment (only enrolled projects show in the UI) and `sessions.json`, the session names; stdlib, no git call |
| `src/cauce/workspaces.py` | a folder of repositories that is one project (`cauce workspace`): declared in the person's cauce home, read by `repo.key` and `project.find`; a member's files are named with it in front in the notes |
| `src/cauce/naming.py` | Haiku names a session, started detached by the Stop hook; a name a person wrote is never replaced |
| `src/cauce/ui/` | `cauce ui`: `api.py` turns the store into JSON (testable without a socket), `server.py` is the envelope and the routes, `static/` one ES module per screen, no build step; `svg.js` draws the workflow graphs and the project map node by node |
| `src/cauce/compact.py` | the facts of a session (requests verbatim, failed calls, changed files), written before a compaction and put back after it; no model call |
| `src/cauce/scribe.py` | the scribe: at every turn's end, what a session's transcript gained (requests verbatim, corrections, files written, failed calls and the one that passed after), kept in the cauce home; the thread a task the session sent gets in its brief, when the notes are due, and the relay to a fresh session; no model call |
| `src/cauce/analysis.py` | where cauce's time and money go (`cauce stats`, the UI's Analysis): runs from `planned` to `finished`, their timed phases (and the gaps before them: advance, pickup, spawn), attempts by cell, the session's thread in briefs, a session's own turns; read only, no model |
| `src/cauce/hooks.py` | Claude Code hooks: prompt ↔ task coupling, dead ends into context |
| `src/cauce/loops.py` | goals that run in rounds (`cauce loop`): a definition, a diary and a state per loop in the person's cauce home, each round a workflow run, the metric measured by cauce, stops on evidence, strategies tried in arms; `loop_cli.py` is `cauce loop …` and the detached `loop-runner` |
| `src/cauce/trunks.py` | a workflow step whose first try forks the session of a reading step before it (`trunk`): what it forks, the note that marks the role it takes from there, and the trial (`fork` against `fresh`) that keeps forking only where it paid; no model |
| `src/cauce/workflows.py` | saved chains of tasks: definitions in three scopes (project, user, bundled `workflow_templates/`), runs the engine advances when a step passes, each step on the commit the one before kept; a step that fans out over a plan's parts, one that joins their branches, a large change's review by area; `workflow_cli.py` is `cauce workflow …` |
| `hooks/cauce.tsx` | the mod (function hooks), a thin layer over `bin/cauce`: model tools, waking the session on endings, a status line, `/cauce` opens the web board; `hooks/cauce-cli.ts` its engine-free helpers, `types/index.d.ts` its state contract, `hooks/cauce.test.tsx` its tests |
| `src/cauce/services.py` | the servers a task needs up (`--service 'cmd@port'`): started in the task's directory, waited for, stopped with their process group when the run ends |
| `src/cauce/isolate.py` | one git worktree per writing task, the checkout's ignored dependencies linked in; work that stopped for a person kept unverified; `at_base`, a temporary worktree at a task's base for comparing its check |
| `commands/orchestration.md` | the one entry point a user types |
| `commands/habits.md` | review the habit candidates for this repository and install the ones the person picks |
| `commands/workflow.md` | make, change, copy, run and watch workflows |
| `commands/loop.md` | `/cauce:loop`: a session proposes a loop with the person (goal, metric, rules, what acts), builds it only on their yes, and starts it as a draft |
| `commands/watch.md` | a session that watches every other one: `overview`, the endings as they happen, `SendMessage` to send work |
| `commands/relay.md` | `/cauce:relay`: hand the session's thread to the next session started in the same place (`/clear`), instead of compacting |
| `bin/cauce` | the launcher every hook and command goes through |
| `src/cauce/interpreter.py` | which Python runs cauce; imported before the version check, so it must run on any python3 |
| `src/cauce/link.py` | `cauce link`: a shim on a terminal's PATH that survives plugin updates; `forward_to`, which sends a typed command from an old install to the newest (never a hook, never a checkout) |
| `src/cauce/acp.py` | `cauce acp`: cauce as an Agent Client Protocol agent over stdio (Zed's `agent_servers`): JSON-RPC lines, one session per `session/new` and its folder, each prompt a `cauce run` (or `cauce tasks`/`stats` for `/tasks`/`/stats`) in its own process group, its stderr progress as one tool call, its report as the answer, a cancel as `cauce cancel N` then a kill, the request's items as its `plan` and the worker's files as `diff` content; spawning injectable; stdlib |

## Verify before reporting done

```bash
.venv/bin/python -m ruff check .
.venv/bin/python -m coverage run -m pytest
.venv/bin/python -m coverage report
claude plugin validate .
claude plugin test .
```

`claude plugin validate .` also reads the mod. In the hooks module, `$` stays
in the file: helpers that take it are declared at its top level, and imported
helpers never get it.

`tests/test_scenarios.py` runs the real commands as processes (the dispatcher,
`run-queued`, the automatic resume, workflows, worktrees) with
`tests/scenarios/fake_claude.py` as `claude`, and ends each scenario with
`cauce doctor`: a bug that leaves the store in a state it should never hold
fails there. A doctor rule's `suspect` reads only records the release that fixes
its bug wrote (`doctor.FIXED_IN`, the `version` its events keep): a new rule
names that release. A way work moves that the unit tests drive in-process (a death, a
resume, a part, a lane) gets a scenario; a bug that shipped gets a doctor rule;
a request the router got wrong goes in `tests/corpus/requests.json`; a field
one place writes and another reads gets a round trip in `tests/test_contracts.py`.
Before a release, a small real task runs on the new version too: the CLI and the
model are the one thing no test here fakes faithfully.

The coverage floor lives in one place, `[tool.coverage.report] fail_under` in
`pyproject.toml`. Raise it when the real number rises; never lower it to pass.

## Conventions

- **A bound limits what one brief or view carries, never what is kept.** A
  worker's findings, a request's criteria and a ledger's rows are kept whole;
  what one brief or screen cannot carry waits or is said by count, never
  dropped with a bare slice. A bound that stops work is a rule with evidence,
  never a number picked once.
- **Shown text is clipped by `text.clip`**: at a sentence end near the limit,
  else a word boundary, never inside a bracket, marked with "…"; never a bare
  slice.
- **Everything committed is in English** — code, prompts, docs, commit
  messages, PRs. The Spanish in `classify.py` and `text.py` is different and
  stays: it matches what users type.
- **Standard library only** in `src/`. A hook runs on every prompt, and a
  dependency that fails to import there is a session that fails to start.
  Adding one needs a stated reason the stdlib failed.
- **No client or engagement names, ever** — in code, tests, examples or
  commit messages. Describe the shape of a system, never who it belongs to.
- **Tests use the `CAUCE_HOME` fixture** in `tests/conftest.py`. Never bypass
  it: a test that writes to the real database puts fake dead ends in front of
  real sessions.

## Fail open, fail closed

**Hooks fail open.** A hook that raises takes the user's session down, so
`hooks.main` swallows everything — and writes it to `hook-errors.log`, which
the next `SessionStart` reports. Failing open is not failing silently.

**Verdicts fail closed.** A worker with no result block, two blocks, or a pass
without evidence is `inconclusive`, never a pass. A pass the independent check
reads late (`late_verifier`) is a pass on cauce's own check until that check shows a blocker; then
it is reopened as `review`, never left standing. Changed files come from git,
never from the worker, and every report prints them beside the worker's
summary — the work directory's checkout and every checkout nested in it. `--verify` overrides a claimed pass; it is the only thing that can
pass an attempt whose worker was refused its own check. Refusals come from the
CLI's `permission_denials`, never from the worker. A classifier that cannot run
yields the default kind, not a guess.

## Rules the router keeps

- Effort and model are different dials. Shallow work climbs effort; a wrong
  approach or a repeated answer changes model. Do not collapse them into one
  ladder walk. More effort on the same model keeps the approach, and so the
  session (below); another model never inherits it.
- A retry is for a launch that broke (a timeout before any change, no JSON,
  an errored session); it is never an escalation. An answer only its form
  failed (no single result block, a plan's parts that cannot run:
  `WorkerResult.shape`) is asked again of the same cell, once, with its turns
  and in its own session when one is kept (`Decision.reshape`); a second one
  climbs as any inconclusive does. An environment the worker
  named, or a check cauce could not run, blocks at once. A refused
  command is neither: it blocks at once, because it is a setting. An
  environment failure on an attempt that changed files is not work that never
  ran: it blocks at once too, its work kept. A timeout after the work changed
  files is out of turns, not the environment: more turns, and an attempt's
  time grows with its turns (`launch.timeout_for`). A network that dropped is
  neither: read from a session's own failed call (`launch.NETWORK_DOWN` and
  `NETWORK_FLAKY`), from a worker that named the environment (`NETWORK_DOWN`
  only: its evidence is a command's output), or from cauce's check only on a
  line where the check itself could not reach it (`launch.CHECK_OFFLINE`),
  never a word a test logs. The same cell goes again after each of
  `escalate.NETWORK_WAITS`, from the work it kept; such a try counts toward no
  attempt ceiling (nor `cli.UNATTENDED_ATTEMPTS`) and is no answer for a
  repeated pair; one that stays down stops the task as `network`, its work
  kept. The account's own usage limit (`launch.USAGE_LIMIT`, read where a rate
  limit is, its reset read by `launch.resets_in`) is neither: it stops the task
  at once as `limit`, its work kept, the try no attempt (`stops.lost_tries`); no
  queued work starts before the reset (`stops.LIMIT_META`, `flow.limited_until`),
  and `dispatch.recover` resumes it after the reset, from a detached `cauce
  limit-wait` when nobody's turn ends then, at most `dispatch.LIMIT_RESUMES`.
- A build the plan sizes at `orchestrate.SPLIT_POINTS` or more, outside a workflow run and
  not sent `--whole`, that outgrows its turns is several pieces, not one that needs more
  room: it stops as `split` (`escalate.decide`'s `several`), its work kept, and the ending
  offers `cauce split N` (`--queue` starts the pieces on that work, and what waited for it
  waits for the last piece). `dispatch.recover` never resumes it; a resume gives it more
  turns as one piece.
- Out of turns is room, never a bug: a finding of the independent check in
  work whose worker ran out of turns before its own check earns the same cell
  more turns, never more effort or another model, and is no dead end.
  More turns on the same cell continue the worker's own session
  (`claude -p --resume`, its id read from the attempt's JSON and kept on the
  attempt) in the same worktree, told only to go on under the same result
  contract and given the output that failed its attempt; a session is kept only in a worktree, never in a person's
  checkout. More effort on the same model continues a fork of it
  (`--resume <id> --fork-session --effort <new>`, the session it came from
  kept as it was), in the same worktree, told to look deeper and given what
  failed: the check's failing output, or the independent check's blockers in
  a correction round (`orchestrate.continuation_note`). When it cannot be
  continued (no id, the CLI refuses it, the worktree was reset, a different
  model, or for more turns a different cell) the attempt starts fresh and
  says why. The `moved` event says what the next attempt does (`continued`,
  with `forked_from` or `resumed`, else `fresh` with why) and its
  `attempt_finished` what it did, so `cauce stats` compares continued and
  fresh attempts. Any other move starts fresh: a new model never inherits the
  old one's approach (it starts from the base, the work set aside), and a
  retry, a replan and a resume a person starts are fresh. The independent
  check never runs in a worker's session.
- Cost is measured and shown, never a brake: every attempt keeps what it cost
  (its own and its independent check's apart, and how much of its input the
  cache served), and the report, the board, `cauce spend` and `cauce stats`
  show it; no task stops, skips a cell or gets a shorter attempt for money,
  and no worker is given a dollar cap. Turns are the one room dial: an attempt
  is bounded by its turns, never above `escalate.MAX_TURNS_CEILING` however
  many are asked for, and the time they earn (`launch.timeout_for`); a run by
  its attempts. A resume nobody approved is refused after
  `cli.UNATTENDED_ATTEMPTS`.
- A check that could not run at all (exit 127, npm's missing script or
  manifest, a tool's minimum Node) is `environment`, never a `code_bug`: its
  exit says nothing about the work, and it is no dead end. npm's EBADENGINE
  warning is not such a line. Dead ends reach a brief only on a strict match.
- A check that names a Python program (`python`, `pytest`, `ruff`, `coverage`, `mypy`, `pip`,
  or a `.venv/bin/…` path) that resolves neither in the work directory's `.venv/bin` nor on
  the PATH is not blocked on its 127: `_run_check` makes the environment first
  (`pyenv.ensure`: `uv sync`, with `--extra dev` when the project has it, for a project with
  a `uv.lock`; else `venv` and `pip install`), says so on stderr, and puts the project's
  virtualenv first on the check's PATH. A `.venv` that is a symlink is the person's, shared
  with their checkout: never rebuilt, and the 127 stands as `environment`. A folder that
  is no Python project gets nothing made.
- `cauce doctor` also reads the host (`cauce.environment`), and its findings name what
  they mean and the exact fix. `--fix` runs only the corrections a finding carries
  (`Finding.apply`): a Python environment where a verify finds none, old plugin installs moved
  aside, a `cauce link` shim where none exists (never over a `cauce` the person wrote), a
  stale livespec index refreshed by livespec's own CLI; it says what each did, reads again,
  and exits 1 only for what is still broken. Editing tests is never one of them. The host is
  read by the command only: `doctor.check`, which hooks and scenarios call, stays store-only.
  `--probe-tests` runs the repository's suite once and its failures again with the programs
  cauce probes for (`plugins.KNOWN` on-PATH names) hidden from the PATH: the tests that pass
  then are named. Without it a program on the PATH, a `which(` in `src/` and no autouse
  fixture touching `which` or `PATH` in `tests/conftest.py` is said at the suite's level.
  `tests/conftest.py` hides those programs from `shutil.which` (`_no_host_neighbours`), so
  the suite's outcome does not change with what is installed on the machine.
- A request that opens with a verb of change is never read as a read-only
  kind unless a tag or `--kind` says so, and is read as `test` only when its
  first change is about tests: a fix that asks for its own tests is the fix.
- The plan says a task needs servers when it tells the worker to start them,
  or mentions one and its check talks to one (or it has no check), and names
  the words that set it off: a mention is no need. A task that mentions a
  browser is told workers have none unless a capability gives one, its check
  runs one (Playwright through the scripts it names), or the project's own
  tests drive a headless one (a Playwright dependency, an `e2e` script that
  runs it): then the plan says the check drives it.
- A check that covers less than the repository's CI is said, never a verdict
  and never a blocker: the plan reads each job of `.github/workflows/*.yml`
  (its `run:` commands, the services and the env the code reads) and names in
  one warning the jobs `--verify` leaves out, on the report too. A workflow
  file the line reader cannot read is skipped and said once. A job the person
  quieted for a repository (`cauce ci quiet`, kept in their cauce home) is named
  no more there.
- Work that stopped for a person (blocked, needs approval) is kept on its
  branch, unverified, and so is work that outgrew its turns (a `replan` for
  turns resumes with more); so is what a cancelled task changed (a cancel
  stops work, never throws it away). Only `failed` and a `replan` for a wrong
  task drop it, and never what an earlier run of the task kept: a resume that
  ends short leaves its branch as it found it.
- A `spec_bug` or `architecture_bug` on work that stands (it changed files and
  cauce's check passed, or with no check the worker's own evidence and at most
  one criterion open) is no replan: it stops as `decision` (blocked, the
  worker's call, the orchestrator's to decide), its work kept, the point
  quoted, and `cauce run` exits 4. Never "failed".
- A run in the checkout itself (no worktree, and it writes or has a check)
  holds it: a second one there waits, says for which task, and a cancel
  still stops it. A run in a folder that is no checkout holds the folder and
  every checkout right inside it, in sorted order. A run in a worktree never
  waits.
- A task that waits on a person leaves the board by a resume, by their
  dismissal (`cauce dismiss`, a button they press), or by a later task with
  the same text that passed (`superseded`); each records its `stops.Stop` and
  is marked reported, never handed to a session as an ending. A dismissed
  task resumes as what it was: one found wrong is still rewritten.
- Work a session sent is reported to it once when it ends: by the report a
  `cauce run` prints, else by the Stop hook (which blocks the turn's end once
  with the endings) or the next prompt.
- Every ending short of a pass records a `stops.Stop` on its `finished`
  event: a new way for a task to stop adds its cause there, and a status set
  without one is read back and marked `recovered`, never presented as recorded.
  A cause no run records any more (`budget`) keeps its words for the records
  that hold it, and resumes plainly.
  A cancel says where it came from; "a person did it" is never a guess.
- The model's stated confidence about its own work is not an input.
- A request's criteria are its own words: a pass answers every `S#`, one left
  out is `inconclusive` and one not met is a `code_bug`, unless the step judges
  other work (a workflow's review, refute or recheck, a reading kind:
  `LaunchSpec.judging`): a criterion it reports the work under judgment misses
  is its finding, carried forward, and the step passes when it answered what it
  was asked. A step that builds or fixes keeps the rule. Prose has no criteria.
  Items the request puts out of scope (under a line ending in `:` that says
  so, or marked so themselves) are no criteria, and the brief names them.
- A finding blocks only when the change caused or worsened it (or it cannot be
  told) and it is shown, not suspected; a pre-existing one is reported, never
  a blocker. A finding is `deterministic` only with its proof (the command or
  hunk that shows it); one claimed without it is read as `inferential`.
- A red check is compared with the base before it is the work's failure: one
  that ran and failed (not a timeout, not `cannot_run`, not load or offline)
  runs again at the task's base in a temporary detached worktree
  (`isolate.at_base`, dependencies linked as a task's, stale ones left out,
  always removed), its result kept in the store's meta for a day per
  repository, base and command, never in a GET. Failures are compared, never
  exit codes (`launch.check_failures`): the pass stands only when the work's
  failing lines are a non-empty subset of the base's (`launch.preexisting`; a
  `_REPRODUCES` kind must clear at least one), recorded as `check_preexisting`,
  said in the report and on the verdict card (`failing at base, unchanged`),
  and the ending offers its bugfix without starting it. A base that passes or
  cannot tell, an unreadable output, or a new failing line keeps it a
  `code_bug`, fail closed, and the evidence names which lines are new. A worker
  that stopped on a point (`spec_bug`, `architecture_bug`) whose work stands
  only because the check's failures were all at the base, that names the check
  or one of those failures, and that leaves no criterion unmet passes
  (`orchestrate._only_the_base`); any other point stays a `decision`.
- A check whose exit is a pipeline filter's without `pipefail`, or that always
  exits 0, is said in the plan (`ci.weak`): a warning, never a refusal. So is one
  that runs a tool a project script runs with more (`ng test` against `npm test`'s
  `ng test --code-coverage`, `ci.bypassed`): what the script adds is not checked.
- A red check with at most `orchestrate.FLAKY_MAX` failing tests runs once more
  (`_steady_check`); one that passes then is flaky: the pass stands, a `check_flaky`
  event names the tests, they are kept per repository in the store's meta, and the
  ending says so; every later writing brief there names them (`orchestrate.known_flaky`),
  as data. Anything else is the first run's failure, unchanged.
- Work that fixes a flake (writing work whose request names a flaky, intermittent or
  "1 of N" failure, `orchestrate.flake_fix_runs`) runs its check `FLAKE_FIX_RUNS` times
  (`_repeated_check`, a `check_repeated` event) and passes only when every run does; runs
  that disagree are the flake still there, never the one-rerun pass and never excused by the
  base; every run failing the same tests is one steady failure, compared with the base as any
  is. The plan says so and the verdict card keeps the runs.
- A check has two levels (`ci.quick`, `orchestrate.QuickGate`). The quick one is scoped to the diff
  (`{files}`: the files changed against the task's base, shell-quoted, deleted ones left out; `{base}`),
  from the person's `--verify-fast` or derived from the repository only when its files make it safe
  (`ci.derive`: ESLint configured and installed, Jest or Vitest installed and unambiguous, pytest and ruff
  declared; a JS tool that is not installed is never run, since `npx` would download it), else none; it
  exists only beside a full check. A writing worker's brief tells it to run it between edits, in place of
  the `ci.related` advice. cauce runs it itself on a claimed pass before the full check and sends the work
  back (`code_bug`) only for a failure it can read that is not there at the base too; a timeout, a tool
  that did not run, output it cannot read, no test near the change or the same failure twice leave the
  claim to the full check. A quick pass never passes anything and never skips the full check, which runs
  once and alone decides; coverage thresholds are the full check's. It is recorded as a `check_fast` event
  and on the verdict card (`quick`), and the ending says which ran and how long it took beside the full one.
- A writing worker's brief names the command that runs only the tests near its change
  (`ci.related`: jest, vitest, pytest), to run as it goes; the full check runs at the end, by
  cauce, and the worker is told not to run it before it reports (`bench/speed/handoff.py`).
- Reviewers never vote: their findings are added together, so one is enough
  and there is no tie. A row only one saw and could only read from the code is
  decided by a refuter with its own proof, never by a count; a row it cannot
  decide goes to the person. The engine builds the ledger from the steps'
  `finished` findings, never from a worker's words: a fix gets only its rows,
  a re-check answers only for them against the fix's diff, and a pass that
  leaves a row without a verdict is `inconclusive`. A row is fixed in code: a
  fix whose diff only touches documentation or instruction files
  (`ledger.written_down`) fixes no row but one about those files, whatever the
  re-check says (`noted_only`). Open rows earn one more
  round, up to `ledger.ROUNDS`; then the run stops as `review`. The ledger keeps
  every row a worker reported: a role's brief carries the rows that fit in
  `ledger.BRIEF_CHARS` (shown and agreed ones first, `ledger.fit`), a fix's rows that
  did not fit wait for its next round and a refute's go to the person, each said by
  count. `panel` is this chain after four blind reviews, one lens each.
  What each blind review beside another added (rows no other saw, and of those the ones
  kept) is measured from the runs (`workflows.reviewer_yield`, `cauce stats`), never a reason
  the engine changes a definition.
  A fix's independent verifier answers its rows in the re-check's words (`verifier_brief`'s
  `rows`): a row it calls open is a blocker of the fix, a correction like any, and when its
  passing check called every row `fixed` (and the fix wrote none only down) the re-check after
  it is decided from those answers with no worker (`workflows._ledger`'s `answered`, a
  `ledger_decided` event `by: verifier`): one reader of one diff, not two in a row. A fix that
  ran no verifier, or whose check left a row unanswered, is re-checked by a worker as before.
- A risk tier is only raised, never lowered; a change that cannot be read is
  high. Its reasons are true: a word is read in its sense ("checkout" in git's,
  `payment` as one name among others is no money until the change touches that
  code; a design `token`, a chart library `migrated` or a label `truncated` is
  none unless a word of the area's own sense is near, `risk._SENSES`; a word
  inside a path or an environment variable's name is never read); "parallel" is never read away, since a missed concurrency request skips
  the verifier and an extra one only costs a check. A high change, or a medium one a cheap cell made, is checked by the
  independent verifier before it passes: another cell, read-only, given the
  request verbatim and the diff, never the worker's summary; it runs at high
  effort on the work's model (never Haiku), and keeps only the capabilities
  that measure (`plugins.MEASURES`, `Capability.measures`), plus any its change touches. A correction round is earned by a blocker that
  persists or by progress (every blocker of the round before fixed and a new
  one a probe shows), at most `MAX_CORRECTIONS`; a new finding after progress
  that is only read from the code goes with the pass, recorded, never a
  blocker; what is left at the cap stops the task as `review`, and so does a ladder that runs
  out (or the attempt limit) while only the verifier's blockers stand on work that
  passed its own check: kept on its branch, never `failed`. A verifier that
  cannot decide keeps the pass and says so. It is told why it runs (the
  risk's reasons) and, for a fix, to show the failure at the base and gone; it
  has its own turns (`VERIFIER_TURNS`), never the worker's raised ones, and is
  never told to stash the work it checks. A resume after a `review` stop (a
  dismissed one too) gives its first check the blockers the `verified` event
  kept. When the change will need it, the verifier starts beside cauce's own check, not after
  it (`orchestrate.Ahead`, the `overlap` setting): a passing writing attempt in a worktree, a
  check to run and no services (their ports would be shared); it reads the diff the check runs
  on and is told the check is running and not to run it itself. A check that fails stops it, its
  verdict dropped as one that never ran and its cost kept (`verifier_dropped`); a change the check
  itself did not write since it started is read again. Its `verified` event says `beside_check`.
  A cheap cell is Haiku or a model below Opus at low effort (`orchestrate._cheap`): Opus at low
  effort passed every hidden test of `bench/speed/versus.py` on its own, and checked as cheap its
  medium changes climbed to opus/high for nothing.
  The check may run after the ending (`late_verifier`, on by default): a pass that cauce's own check
  settled ends at once (`verifier_deferred`), and the verifier reads its kept branch afterwards in a
  temporary worktree at its tip (`orchestrate._late_check`, a `verified` event with `late`, its cost
  the task's). A blocker it shows reopens the task as `review` with a `stops.Stop` and a new ending
  its session hears of; one that cannot decide leaves the pass. Never late for a workflow step, a
  fix of ledger rows, or work something queued `--after` waits on (`orchestrate._awaited`): what
  those release could not be taken back. `cauce run` and the resumes the dispatcher starts do what
  follows an ending (notes, the late check) in a fresh detached process with its own store
  (`Options.detach_after`, `orchestrate._after_ending`), so the command exits with the ending: never
  a fork, since a forked child's SQLite writes were lost when it closed.
  Tests run with `CAUCE_VERIFIER=off`, `CAUCE_OVERLAP=off` and `CAUCE_LATE_VERIFIER=off`.
- A task that stops on a point (`spec`, `decision`) because its surfaces kept it from the
  cause (it changed a path outside them, or its worker says so and names one,
  `orchestrate._widen`) keeps those paths on its stop (`widen`), and its next step is
  `cauce resume N --surface …` with them: the resume adds them and its brief keeps the
  diagnosis. Nothing widens a task's surfaces but that resume.
- Surfaces narrow and grant nothing: a change outside them fails the attempt
  and is undone in its worktree, never in a person's checkout. Two tasks whose
  surfaces are provably disjoint run side by side without Haiku; a task whose
  surfaces may touch another's, or hold a file a running task already changed,
  waits without it, whatever the others declare; in doubt, the dispatcher
  decides as before, and Haiku is shown each task's coordination lines, its
  surfaces and what running work changed so far, never asked to guess them.
- A move explains itself: `Decision.because` is the evidence chain (what the
  attempt ended with, the rule, where it goes) and `skipped` the rungs passed
  over. A new branch in `decide` gives both; the `moved` event keeps them.
- A high complexity raises a reading kind's start one rung, never a writing kind's: a build
  classified high passed as often at its ladder's first cell, in less than half the time
  (`bench/speed/versus.py`). History may raise where a task starts, never lower it below its ladder, and only on
  climbs: a writing task that passed where it started is no evidence a lower cell fails
  (`Store.landings`, `""`), or a start history raised keeps every later task as high; a
  reading kind's pass is its answer, so its landings count where they passed. So may it
  raise the turns it starts with: when at least
  `orchestrate.MIN_TURN_SAMPLES` recent tasks of its kind here ran out at the
  kind's turns and passed with more, it starts at the median those passes
  needed (capped at `escalate.MAX_TURNS_CEILING`), and the plan says so. An
  explicit `--max-turns` wins. A calibrated standard (below) takes the place of
  these rules for its band, and may lower the start cell, never below the
  ladder, and never the start turns below the kind's (`matrix.turns_for`): a
  cap is room, an attempt that is done stops on its own, and a lower cap only
  cuts the slow passes.
- A task's points are its size on the Fibonacci scale (1, 2, 3, 5, 8, 13),
  estimated when it is planned by a pure function of what the plan knows
  (`points.estimate`: its criteria, kind, risk tier and the areas that raised
  it, the files and surfaces it names, the symbols livespec says it reaches when
  the index is readable, and its length, which weighs one at most), kept with
  its reasons on the task and its `planned` event. Its realized size, on the
  same scale, is read when it ends from git and its attempts (files, the lines
  its kept branch holds, turns, wall time, attempts), never from the worker,
  and kept on its `finished` event; what was not measured is left out. A
  workflow run's points are its steps', each part counted.
- A kind's sizes whose own band holds fewer than `standards.MIN_SAMPLES` tasks, two or more
  of them, are measured together as the kind at any size (`standards.ANY_SIZE`, band 0): its
  start cell moves by the same rule (never its turns), is judged by the kind's tasks of every
  size, and a band with no start cell of its own starts there, and the plan says so. A kind's
  estimate is raised one step of the scale when its tasks here turned out `points.UNDER_RATIO`
  or more times their estimate at the median of `UNDER_SAMPLES` (`points.corrected`,
  `standards.size_ratio`); never lowered.
- A standard is per repository, kind and points band, and only a calibration
  moves it: after every `standards.CALIBRATE_EVERY` endings in a repository,
  in the hooks or the dispatcher (`evolution.settle`), never in a GET, by two
  rules and no other. The start cell is the cheapest rung of the kind's ladder
  whose first tries pass at least `standards.PASS_FIRST` over at least
  `standards.MIN_SAMPLES` (a first try is a task's first attempt or the first
  after a new model; more turns or a retry on the same cell goes on with it; a
  pinned task teaches none), one rung per calibration, never below the
  ladder's first rung and never a cell that needs an approval. The start turns
  move toward the 75th percentile of what the band's passes needed, one
  `standards.TURNS_STEP` per calibration, capped at
  `escalate.MAX_TURNS_CEILING` and never under the kind's own. A band moves one field at a time, and not
  again before that change is judged. Money moves no standard: a point's cost
  is measured and shown, never a rule's input. `--start` and `--max-turns`
  always win, and the plan says which standard it used and why (its `planned`
  event keeps the changes it started on).
- Every change of a standard is appended with when, the repository, the kind
  and band, the field, before and after, the rule, its evidence (counts and
  rates) and cauce's version. Once `standards.JUDGE_AFTER` tasks ran under it,
  it is judged once against the window before it (pass-first, attempts, time
  and cost per point); one that made pass-first worse by more than
  `standards.REVERT_MARGIN` is reverted one step back, as a change of its own
  that names it, and a revert is never judged. The first settle on a store
  sizes the tasks that ended without points (`standards.backfill`: the plan's
  pure estimate from their text, kind and recorded risk, marked as sized after
  the fact) and calibrates every repository with sized endings at once; a task
  that ends with no size is sized when its ending is settled. Changes, verdicts and the daily
  snapshots are append-only: the database refuses an update or a delete.
- The evolution history takes one snapshot a day, at the first ending of a new
  day in the person's time zone or with `cauce evolution --snapshot`, of what
  ended since the last one. `cauce evolution` and the UI's Evolution read it
  beside every change and verdict, never write. Tests run on fake clocks
  (`now=`, `tz=`) and fake finished tasks (`tests/test_standards.finished`).
- Fable needs a person: `#fable` or `--allow-approval`. An approval is the
  person's for the run they approved: a resume nobody approved (`--unattended`)
  never uses one an earlier run stored, nor starts on a cell that needs one (a
  `#fable` task's tag is its approval). A resume a session starts on its own
  carries `--unattended` (`commands/orchestration.md`).
- A worker gets a model alias unless a person pinned it (`cauce config model`).
  cauce never hard-codes a model id; the model that served an attempt is read
  from the CLI's `modelUsage`, never assumed from the alias.
- A plan names the rules workers here were refused only from the repository's latest
  `orchestrate.REFUSALS_WINDOW` attempts, and only one refused in `REFUSED_IN_TASKS` tasks or
  more: one task's refusal is not repeated to every task after it.
- A worker is lean (`lean`, `launch.lean_flags`): no subagent tool (its description lists
  every agent defined, read each turn), no skill listing (its role's skills are in its
  brief), and the per-machine prompt sections after the shared part; only the flags the
  installed CLI lists in its `--help` are passed. Tests run with `CAUCE_LEAN=off`.
- Merging is the person's: `cauce merge` merges kept branches into the branch checked out
  only on their command, one merge commit each, aborts a conflict (never resolves it by
  guess) and stops where the check fails, the merge in place; `cauce pr` pushes and opens a
  draft pull request only on their command. `cauce merge --pr` merges onto a new branch,
  leaves the one checked out as it was, and pushes and opens one draft only when every
  branch merged clean and the check passed after each. A worker runs neither, and no one
  merges a pull request but the person.
- Where a task declared no surfaces, the files its text names (`dispatch.named_surfaces`)
  hold it back from work ahead that declares or names files they may touch, or already
  changed one; never a reason to start beside it, and never enforced on the worker.
- `cauce roles import` reads Claude Code agents (a file or a folder, read only) into the
  person's roles: their instructions kept, `model` dropped, their tool list as the built-in
  tools taken away, their kinds read from their name and description; a role of the same
  name is never replaced, and an imported role reaches no worker until a team names it.
- An ending of four or more at once tells each pass in one line (`hooks.verdict_summary`).
  `cauce stats --expensive` names the runs over their kind's p90 cost and why, from what
  they recorded. A running task past `flow.SLOW_MIN_S` and its kind's p90 wall time in its
  repository (`flow.slow`, over `SLOW_SAMPLES` passes) is said slow on the board, in `cauce
  tasks` and in the mod's `tasks` tool; said, never stopped.
- A running task shows how far it got (`cauce.progress`), read and never written: its time against the
  median and the 90th percentile of its kind's passes here (of its size when `progress.ESTIMATE_SAMPLES` of
  them are, never a guess with fewer), its stage from the `stage` events the run writes as its worker hands
  over to cauce's check and the independent check, what its worktree holds against its base (files, lines
  added and removed, a tool's artifacts left out), and a worker with no tool call for `progress.IDLE_S`
  said quiet ("a long command, or stuck"), never stopped. The status line tells each of up to
  `SHOWN_RUNNING` tasks so, and the board, the task page, `cauce tasks` and the mod's `tasks` tool too,
  with the files it wrote by name; queueing says how long tasks like it took here. Its phase is
  implementing once any call of the attempt wrote, or its worktree holds changes (a shell writes with no
  write call). `cauce peek N` and the task page show its diff so far, read only. Its subtasks are its
  request's items (`progress.asked`), never a list its worker keeps: a worker that kept one spent ~5x the
  model calls and ~19% more time on a four-item task.
- A run with no worktree (`--no-isolate`, or a folder that holds several repositories and is no
  checkout itself) records where each checkout it may change stands when the run starts, once, at
  its first attempt (`isolate.stand`, `places` on `attempt_started`, repeated on each later attempt:
  commit and the files already modified), so a later attempt reads its earlier ones' work as the
  task's. Progress, `peek`, the phase and `isolate.changed_so_far` read each of them against that
  record, files named from the folder; a file the person already had modified is the worker's only
  when its content changed since. They read with `git diff-index`, never `git diff`, which rewrites
  the index of a checkout the person (or the worker) may be running `git add` in. Its ending names the repositories changed in place (`finished.in_place`): there is
  no branch per repository, and it says so.
- A resume's plan says what it resumes after, the cell it starts at and why, and when that
  is below the highest cell the task ran (`cli.resume_line`); `cauce show` lists every run of
  a task that ran more than once, so a fail resumed to a pass reads as both.
- A plan line a repository hears the same on every task (`orchestrate.repeats`: a
  neighbour's state, the CI jobs a check leaves out, a capability not in the registry) is
  shown once a day there (`said_today`, the store's meta); the `planned` event keeps every
  line and names the ones left out (`quiet`), and the ending leaves them out too.
- An attempt's turns are the larger of the CLI's `num_turns` and its worker transcript's
  model calls since it began (`launch.counted_turns`): a worker that compacted restarts the
  CLI's count.
- A pass whose worker never ran its own check (out of turns, refused) and that cauce's
  check settled says so on its verdict card (`unchecked`), and the ending then allows the
  diff to be opened.
- A plan the request asks to be written to a file ("write it in docs/PLAN.md") is
  classified `implement`, never a read-only plan (`classify.asks_for_change`); a `#plan`
  tag keeps it a plan.
- Older cauce installs in Claude Code's plugin cache are named once per set at
  SessionStart (`hooks._older_installs`), with the command that removes them; a hook
  never touches Claude Code's folder. `cauce doctor --fix`, run by the person, moves them
  aside (never deletes) into `work/pruned-installs/<stamp>/` with the `mv` that puts each
  back, keeping the newest, the one running and every install `installed_plugins.json`
  names.
- A session keeps the plugin it loaded: a command it types runs the newest install
  (`link.forward_to`, which keeps the version it came from in `link.LOADED`) and says the
  session's skills and hooks are still that version's; the prompt hook says a newer install
  once per session and version. `cauce ui` stops an older cauce UI on its port, found by
  its command line, never another program.
- cauce suggests permission rules and never grants one: `allow.py` only
  writes text a person passes with `--allow` or keeps with `cauce allow` or
  `cauce resume --keep` (stored in their cauce home, never in a repository;
  `--keep` is refused with `--unattended`). A rule for an absolute
  path has two slashes (`Read(//abs)`). Three things are allowed with the
  worker itself: the tools of the MCP servers cauce hands it, reading the
  skill folders of its role, and the permission mode its model runs in
  (auto; Haiku bypasses), which a person changes with `cauce config mode`.
- Two corrections in a row on one model, each leaving the independent check's
  blockers, go to the next model, not the next effort.
- A refused attempt blocks; it never climbs, whatever else it ended with,
  unless the worker found the task wrong. A refused write to a file in the
  worker's own directory that git shows changed anyway is no refusal: it
  stopped nothing.
- A reading task's answer is its deliverable: findings, broken code included,
  are a pass, and two cells reporting the same findings stop it as
  `converged` instead of climbing. A task whose own text says it changes
  nothing (words about the task, never about what it builds) is read as
  reading while it changes nothing, and holds no checkout; a `feature`,
  `implement`, `refactor` or `docs` task never is.
- A kept branch is never deleted while its workflow run is active, and as a
  copy only of a twin whose task passed. Every ending keeps its branch's tip
  (`finished.tip`); a step whose run builds on a branch that is gone puts it
  back there (`branch_restored`), or stops the run with a `workflow_error`;
  a worktree never starts on HEAD in place of a base it cannot read.
- A task that never ran owns no branch: a `cauce/task-N` already in the checkout when it
  first starts (a store started over, another cauce home) is another's, renamed aside
  (`isolate.FOREIGN`, its tip in the name, a `branch_set_aside` event) and never built on;
  the task starts on its base and is no resume.
- A kept branch is deleted only when nothing is lost (`isolate.prunable`):
  its commits are on another branch, HEAD holds every file it changed, it
  holds only artifacts, or another kept branch holds the same tree; never one
  checked out, never one of a task that may resume. Its tip is kept on a
  `branch_pruned` event. It runs in hooks and the server thread, never in a
  GET. A task asked again while one with the same text keeps its work points
  at `cauce resume`.
- A dependency folder whose lockfile differs between the worktree and the
  checkout is not linked (`isolate.Workspace.stale`): the worker installs it.
- A worktree gets what the task needs from the person's checkout and nothing
  more: ignored paths the task names are copied (never linked, never
  committed, up to `isolate.BRING_BYTES`); uncommitted changes come only with
  `--carry`, and a task that names them without it is warned. A new model
  starts from the base; what the last one did is kept on
  `refs/cauce/aside/…`, the brief says so, and the refs go with the branch
  when the run keeps none. `--add-dir` is the person's, for a sibling
  repository.
- A service (`--service 'cmd@port'`) is the person's flag, never a
  definition's or a model tool's: cauce starts it in the task's directory,
  waits for its port, and stops its process group when the run ends; a port
  already up is left alone, and one that never listens blocks the task as
  `environment` before any attempt.
- A session's turn is recorded for coupling, never as work: `cauce tasks`
  and the board leave it out (`--turns` shows it), a turn that ended without
  its answer is a `turn` stop with nothing to resume, and so is a subagent
  whose ending never reached cauce after `flow.DELEGATION_TIMEOUT`; neither is
  listed as unfinished work. A notice cauce put
  in a session (the endings, a plugin's message) is no turn.
- A kept commit's subject is the change's: the line the worker proposed
  (`commit`), else the task's title, never a task number; the task and an
  unverified state are trailers (`Cauce-Task`, `Cauce-Verified: no`).
- Files a worker's tools write for themselves (`isolate.ARTIFACT_DIRS`, a dev-server
  plugin's `.fresh-dev/` among them) are
  never a changed file and never committed, and a branch holding only them is
  never a review.
- A worker that stopped before its own check (refused, or out of turns) is
  checked with `--verify` by cauce when the task changed something;
  a red check is evidence for the next brief, never a pass.
- What cauce's own check writes in a worktree (`isolate.fingerprint` before
  and after it) is committed with the work and said: a `check_rewrote` event,
  the report's line beside `changed (from git)`, and a `Cauce-Check-Output`
  trailer. It is never a verdict.
- A repository's specs are kept alive, never written by cauce (`cauce.specs`): where `openspec/` exists, a
  writing worker is told a change of behaviour updates the spec it reaches in the same work, the plan says how
  far the specs are behind (said once a day), and an ending whose change wrote no spec, where they are
  `specs.BEHIND_COMMITS` or more code commits behind, offers the docs task that catches them up. Offered,
  never started: the orchestrator decides.
- A repository is spec-first only on the person's word (`cauce specs first on`, kept in the store's meta, never in a
  repository): there a build (`specs.FIRST_KINDS`) is told to write the spec before the code, and a pass whose
  change touches code (`specs.coded`) and nothing under `openspec/` is held back (`spec_owed`): the first time it
  goes back to the same cell, in its own session, told to write the spec (`specs.FIRST_PROMPT`, as a reshape); the
  second it stands as work with one point, a `decision` for the orchestrator, kept on its branch. Never a climb: a
  stronger model writes no spec a weaker one would not.
- The TRACER method of a repository (`docs/tracer/`) is data in a writing brief and requirements in the
  independent check's (`cauce.tracer`), never instructions of cauce's own: a flow reaches a brief only when
  every word of its file name is in the request, and the method's files are carried up to
  `tracer.BRIEF_CHARS`, the rest said by count. Its phases that need the person (contract, empathy, scope)
  stay in the session; `tracer-slice` is the bundled workflow for one slice.
- What livespec's index says a change reaches (`adapter.assess`: specs touched, callers outside it) goes in
  the independent check's brief as where to probe, data, never findings (`orchestrate._impact`); whether
  workers handed livespec call it is counted from the tool-call log (`Store.capability_use`), observed, never
  a trial.
- An adopted neighbour is read, never written: the livespec index is opened
  `mode=ro`, and the index is built only through livespec's own CLI. Absent
  and unreadable are different states and neither stops a run. The one
  exception is engram, and only with `engram_write`, off by default: what a
  passing worker learned, filtered as a note is (never a secret, never a
  failed attempt's, never `<private>` text), saved through engram's own
  server.
- engram's store is never opened by cauce: only its server, once `/health`
  says engram and `/compatibility` says the running store is verified. What it
  holds goes in a brief as data, never instructions. A worker gets
  `engram mcp` behind the `engram` guard: reading tools only, held to the
  project cauce resolved. Tests run with `CAUCE_ENGRAM=off`; a test that wants
  it passes a fake `http`.
- An index livespec failed to build is not tried again until the checkout
  moves (`Livespec.last_failure`); the plan says so once per task. A release
  a plugin names that uv reports missing from the registry is remembered
  (`Livespec.unpublished`) and the pinned one runs instead.
- Every livespec tool a hint names is in `adapters/livespec.TOOLS`, checked
  against the release in `MINIMUM_VERSION`. Check a name against livespec
  before adding it, and bump `PINNED` only after checking the new release.
- Tests run with `CAUCE_LIVESPEC=off` and an empty `CLAUDE_CONFIG_DIR`; a
  test that wants livespec builds the fixture index in `tests/livespec_fixture.py`.
- A dispatch decision fails closed: no answer from Haiku means the task
  waits. A wait Haiku gives names a collision (a change the task needs, the same code or
  behaviour changed), never a guess at a shared helper (`bench/speed/dispatch.py`). It is
  made once and kept on the task with its reason, until none of the
  work it was judged against is ahead any more: then it is made again
  (`flow._judged_against_gone`, the event's `again`); and a wait Haiku gave is asked again,
  at most every `flow.REJUDGE_S`, once the work ahead changed files it had not when it was
  judged (the event's `seen` and `moved`). `cauce lanes --beside N` is
  the session's word that a queued task starts beside the work ahead; it never
  moves work held `--after`. A task that will
  not write (`matrix.READ_ONLY_KINDS`, or text `orchestrate.declares_read_only`
  reads as read-only; with no kind yet, the one `classify` gives it without the
  model, a build when no rule reads it) is never put to Haiku: it runs beside
  running work, and is no conflict for a writing task, which is judged against
  the writing work ahead of it alone. A reason is kept as plain text on one
  line. Tests run with
  `CAUCE_PARALLEL=off`, `CAUCE_AUTOWORK=off` and `CAUCE_NAMES=off`; a test
  that wants them passes a fake `decide`, `start` or `popen`.
- Scaling has two axes, and money moves neither. Horizontal scaling is the
  number of workers this machine runs at once: the dispatcher's level
  (`cauce.capacity`), kept in the person's cauce home, never a fixed number.
  It starts at what the machine can hold (its CPUs, free memory and the free
  disk where worktrees live, each worker counted at `WORKER_MEMORY_MB` and
  `WORKTREE_DISK_MB`, at least 1), rises by one when work waits for a worker
  and a round of the tasks it started (as many as the level) ended with no
  limit, and halves, never below 1, on a rate limit or an overloaded API
  (read from the CLI's own result, `launch.api_limit`, never from a check's
  output), on a worker the machine starved (a CLI or a `run-queued` process
  killed, a full disk), on free memory or disk under its constant, or on a
  load average over `LOAD_PER_CPU_HIGH` per CPU; after a rate limit it does
  not rise before the retry-after. A level the machine lowered (memory or
  disk readings, load, a full disk) goes back once the machine is `clear()`
  for `RECOVER_AFTER_S` and work waits, without waiting for a round. `max_parallel` (`auto`
  or a number) is the person's ceiling, and the level adapts under it. Each
  change is a `level_changed` event, on the task that caused it or on task 0
  when the machine did. The lanes share the level by reserve and lending: with
  level L and k lanes with work to run, each is reserved max(1, L // k),
  granted in the order its oldest work was queued while L lasts; what a lane
  does not use is lent, and a lent worker goes back to its lane as soon as that
  lane has work and a borrowed task ends. Nothing running is stopped to give
  it back, and a lane paused on a person reserves nothing. Every dispatcher
  settles, allots and claims under one lock (`capacity.held`), and judges only
  its own lane's tasks. Vertical scaling is the cell and the turns each task
  starts with and climbs by evidence (`matrix`, `escalate`), as above. Neither
  reads a cost. Tests run on a fake machine of three CPUs (`capacity.machine`,
  in `tests/conftest.py`); a test that wants another passes `machine`.
- A session belongs to the `.cauce/` in its own directory or up to the top of
  its checkout, never above it; outside a checkout, its own directory only.
  The home directory, `/`, Claude Code's own folder (a plugin's cached copy)
  and cauce's home are never a project, a dotfiles checkout at home
  included. The one exception is a workspace the person declared.
- A workspace (`cauce workspace add`) is a folder of two or more repositories
  that is one project: `repo.key` answers with the folder for each of them and
  their worktrees, and `project.find` for each of them, so notes, tasks, lanes,
  sessions, the team and the rules kept with `cauce allow` are the folder's (a
  repository keeps its own project-scope workflows). It lives in the person's
  cauce home, never in a repository, and never inside a checkout. Its folder
  holds only its own repositories, since every one under it belongs to it: the
  ones named, linked in when elsewhere, or with none named the ones right
  inside it. Nothing is made before everything is checked. Making one moves
  what each repository kept where it was done in that checkout (`Store.rekey`;
  a clone elsewhere with the same key keeps its own, and its notes are copied,
  not moved), merges a fact two of them kept (a current copy over one to
  review, with both one's anchors and links), and waits while one of them has
  work queued or running. A member's file is named with the member in front in
  the notes (`api/src/x.py`); a member and its worktrees review only its own
  anchors, and the folder each member's in that member. A task in the folder
  holds every checkout in it, a linked one included. cauce offers a workspace
  (a task that reaches a sibling with `--add-dir`: their own folder only when
  it holds exactly them, else a new one beside them) and never makes one for
  the person.
- `.cauce/sessions.json` belongs to the person as much as to Haiku: a `name`
  that differs from `haiku_name` is theirs, and nothing in cauce overwrites it.
- The UI shows one project at a time and takes no task: work is asked for in
  a session. Claude Code's own task files are read, never written.
- A lane never waits for a person who is not watching (`cauce.lanepause`). A stopped task pauses its lane
  only when queued work depends on it through files (`overlapping`: it names or declares one the stopped task
  changed, declared or named; work queued `--after` it is held by that hold, never by the lane), so one
  blocked task leaves the rest of the queue running. A pause that stays opens by itself after
  `lane_unpause_minutes` (`thaw`: the dispatcher's pass, which waits for it when it ran work there, and the
  hooks' revive), unless the stop's cause is one only the person clears (`stops.PERSON_ONLY`); in every case
  `Pause.line` is said by the stop notice, `cauce tasks`/`lanes`/`work`, each queued row (`dispatch.waiting`),
  the board's banner, the end of an ACP prompt, and `cauce doctor` (`lane-paused-with-queued-work`). A worker
  that timed out with nothing changed stops as `timeout` and is resumed once on its own with more turns, so
  more time (`dispatch.MECHANICAL`).
- A lane pauses only on a task the dispatcher started, and never on one a
  person cancelled or on an investigator's; it opens again by itself when that task leaves the board
  (dismissed, superseded, or resumed to a pass), and the queue starts again. A resume that reopens it, or `cauce lanes
  --unpause`, starts its dispatcher at once (under the one-dispatcher lock), not at the resumed task's end; a person's own `cauce run` never blocks the queue. A GET in the UI never starts work or
  sweeps — housekeeping runs in hooks, the dispatcher and the server thread.
- Color in the UI carries meaning and never alone: a state, a kind's family
  and a model's depth each have one tone (`util.js`: `statusBadge`,
  `kindChip`, `cellChip`), always beside their word. The kind hues keep their
  fixed order; a change to them is checked for colour-blind separation in
  both themes. The mod's text carries the same tones as emoji markers.
- A tab per piece of work (`cauce ui --tabs`) is opened by the server's own
  follow thread for the sessions it was given, never because a page asked: a GET
  opens nothing, and a session is added only with the token (`/api/follow`).
  Each piece of work gets one tab once; what is over `server.MAX_TABS` is left
  to the board, never opened later.
- A task page polls only while it shows a running task (`/api/tasks/N/live`,
  every 5 s; tool calls write no events), and what it shows of a worker's calls
  is what `phase.calls` keeps: when, the tool, its signature, whether it went
  through; never an argument nor its hash. A desktop notification is asked for
  only from a person's click, kept per viewer in the browser, and never fires
  for the state a tab opened with.
- The UI builds every node with `textContent` (`h()` in `static/util.js`,
  `s()` in `static/svg.js` for SVG), never `innerHTML`, and sets no inline
  style attribute (the page's policy refuses it; use the CSSOM): task text and worker summaries are untrusted. The token
  never goes in a URL, and every mutation needs it in a header.
- `plan()` never waits on a neighbour's index: a refresh starts in the
  background and the task uses the index as it is. A run says its task number
  and each attempt on stderr as they happen; stdout stays the report.
- `PostToolUse` runs on every tool call: its fast path in `__main__.py`
  imports only `cauce.signature` and appends one line. Do not add a database
  write, a git call or an orchestrator import to it.
- A signature never holds an argument. The final `[a-z0-9:._-]` filter stays
  last, after the semantic scrubbing.
- A compaction digest is read from the transcript and git, never written by
  a model: it may leave things out to fit, never paraphrase. A person's
  words are kept as typed; harness text (commands, reminders) is not theirs.
- Compacting is the orchestrating session's call (`compact orchestrator`, the
  default): cauce's moment reaches it as advice with its reasons, never as a
  compaction, and it compacts with the mod's `compact` tool
  (`compaction.request`), on that advice or on its own, run when its turn ends
  with no check of the cache, the size or the cooldown. What it asks to keep is
  quoted apart and marked as the session's (`kept_by_session`), never mixed
  into cauce's instructions. What it asks to go on with (`then`) is never told to
  the summarizer: once the compaction finished (a hook saw it end, the engine
  answered the mod, or it never ran) and within `compaction.THEN_WITHIN_S`, the
  mod submits it once (`compaction.continuation`, a `compaction_continued`
  event) as the session's next prompt, quoted and marked as its own words; a
  worker never compacts, and with `compact off`
  the tool is refused. The tool is delegated like `queue` and `resume`.
- The scribe reads a session's transcript, never its context, and never with a
  model: the same rules as a compaction digest, kept as the session goes, in the
  cauce home, secrets masked. Its failure never costs a turn its endings. A
  task a session sent gets the part of the thread it needs in its brief,
  verbatim and marked as context, never instructions (the task's text is what
  to do); an investigation gets none, and reading it never fails a run.
- A relay is the person's (`cauce relay`, `/cauce:relay`): taken once, by the
  next session that starts (or is cleared) in the same place, never by a
  resume, and dropped after `scribe.RELAY_HOURS`. The work the old session
  sent that is open, waits on the person or ended unheard reports to the new
  session from then on, its active workflow runs too; the old session is left
  as it was.
- Habits are per project: mined from one repository's events and gated on
  them alone; a habit of other repositories is offered apart, never counted as
  this one's, and only to a checkout that has its tool (`habits.has_tool`). An
  event's repository is read from its task or session, never written by the
  PostToolUse fast path. A write is an edit (one hook matcher takes both), a
  worker's task is a place of its own, the home directory and temporary folders
  are no repository (`habits._project`), and a command that does not check the
  edit's file type is no habit (`habits.ECOSYSTEMS`).
- Nothing in cauce writes to a settings file but a habit: `cauce habits install`, run by a
  person, or cauce itself installing a reviewed habit (`habits.apply_reviews`, the
  `habit_auto` setting), and only the repository's `.claude/settings.local.json`. A
  project's new habits are reviewed once each by a read-only worker, queued at
  SessionStart at most once a day (`habits.queue_review`, the `habit_review` setting,
  with `autowork`): it finds the tool, a command scoped to the edited file
  (`$CAUCE_EDITED`), runs and times it. Its proposal is never trusted: in
  `evolution.settle` and in the review's ending before it is told (whichever way it is
  delivered), never a GET, cauce installs only what passes its own check
  (`habits.vet`): one simple command that runs the habit's own program (`shaped`: no
  second command, pipe, redirection, substitution or other variable), passing on a
  tracked file of its type at HEAD in a temporary worktree, within
  `habits.REVIEW_SECONDS`, writing nothing. Each install and refusal is an event on the
  review (`habit_installed`, `habit_refused`) and its ending says it with the line that
  removes it; with `habit_auto` off the ending gives the install lines for the person. A
  worker never runs `cauce habits install` or `review`. An installed habit that fails
  three times in a row, or runs past `habits.SLOW_SECONDS`, turns itself off. Tests run
  with `CAUCE_HABIT_REVIEW=off` and `CAUCE_HABIT_AUTO=off`.
- A check whose failures are mostly the test runners' own timeout lines
  (`launch.check_timed_out`) after a claimed pass is `environment` with
  `load`: the level halves on it, the same cell goes again after each of
  `escalate.LOAD_WAITS`, and such a try counts toward no attempt ceiling and
  is no dead end; one that persists stops as `load`, its work kept.
- A dispatcher never dies on a full disk (`flow.disk_full`): it waits and
  tries again with its lock and work kept. The hooks (SessionStart, Stop)
  start a dispatcher for a lane with startable queued work and none holding
  its lock (`dispatch.revive`, autowork on), never a GET. A start leaves word
  before it asks whether a dispatcher runs (`dispatch.wake`), and a dispatcher
  that read its queue before that word was left starts a fresh one once its lock
  is let go (`cli.cmd_work`, `WorkReport.looked_at`): work queued while the last
  one was leaving never waits for the next hook (`doctor`: `pickup-nobody-saw`).
- A project names one orchestrator (`cauce.orchestrator`), in its `.cauce/`,
  never in a repository's files: the first session that sends work, one that
  claims it, a relay from it, the next session that starts where it ended, or
  one that sends work after it went quiet (`STALE_HOURS`). The role brings
  the work the old session sent (`Store.hand_over`), and the orchestrator
  adopts what quiet sessions left in its own project only. A worker and a
  terminal never take it. A stop waits on the person only for what only they
  clear (`stops.PERSON_ONLY`: a refused command's rule, an approval, a gone
  directory; or past `stops.UNATTENDED_ATTEMPTS`) and a branch to merge;
  every other stop is the orchestrator's to decide. Nothing shows as waiting on
  the person: the status line counts every wait as the orchestrator's (the
  session's own first, `board --session`, and the rest of the project's apart), the
  board lists the ones it must ask the person for apart, and the `tasks` tool
  and the endings tell it to ask in its conversation and run the line on a yes. The orchestrator
  gains no power: it still resumes `--unattended`, and a dismissal it types is
  recorded as its call, never as the person's.
- A start that rarely passes its first try here (under `orchestrate.RACE_BELOW` over at
  least `RACE_SAMPLES` first tries of its kind in the repository, `standards.rates`)
  races the next rung that needs no approval on that try (`race_cell`, the `race`
  setting): each in its own worktree (`isolate.race_lane`), each checked there, the
  first to pass kept and the other stopped (`launch.Stoppable`, its process group). A start whose failed first
  tries here mostly ran out of turns (`orchestrate._outgrew`, at least half) never races: another cell gets no more
  room, and the plan says so.
  A rung that wins has its work carried into the task's worktree (`isolate.adopt`);
  when neither passes, the climb goes on from the rung. Both tries are attempts with
  their cost; one stopped because the other passed first (`RACED_OUT`) teaches its cell
  nothing, and the rung's is a first try of its own (`standards.samples`). Never a
  pinned start, a reading kind, a ledger, integrate or plan-parts step, a resume, a run
  in the checkout, or a worktree that brought files in from it. Racing judges itself
  (`cauce.racing`): once `racing.JUDGE_AFTER` races ran among the window of the kind
  here, each read from its attempts (the rung won, the start won, neither), it stops
  where the rung won under `racing.WINS_BELOW` of them, or where the races the start did
  not win took no less wall time to pass, at the median, than the kind's climbs without
  one (each side over at least `racing.TIME_SAMPLES`); the failed first try then climbs
  deep, the plan says why, and races that fall out of the window let it be tried again.
  Money is no brake and never an input: the second worker is the price of the climb's
  wait, and whether it paid is read from wins and time alone.
- A workflow step a blind review of its change follows (`workflows.reviewed_next`: a
  review with no ledger that needs it, or an integrate step that joins its parts and is
  followed by one) runs no independent verifier of its own (`Options.reviewed_next`):
  the review reads the request and the diff as the verifier would, and the plan says so.
- A build (`feature`, `implement`) that lists `route.SPLIT_ITEMS` items or more (in `SPLIT_WORDS`
  words or more), is the
  largest size, or names `PARALLEL_PIECES` pieces in folders of their own is several
  tasks: `cauce run` and `cauce queue add` start nothing and exit `EXIT_SPLIT` with how
  to split it (`route.split_first`, pure); `--whole` is the session's word that it is one.
- An ending names other work in its repository (running, or a kept branch of the last
  `hooks.OVERLAP_DAYS`) that changed the same files: merging both conflicts there. Said,
  never acted on; steps of one run are never named.
- A goal of `workflows.MANY_FEATURES` items or more at the largest size is told,
  before its run starts, that runs per feature or per phase (`--after run:<N>`)
  cost less than one plan for all; advice, and the run goes on as asked.
- `cauce workflow run feature` runs as `feature-parallel` when its goal is
  `workflows.FAN_OUT_POINTS` or more, or touches `FAN_OUT_AREAS` areas, by the plan's
  pure estimate (`workflows.fanned`), and says so; never a `feature` the person saved,
  and `--whole` keeps one build.
- A worker that died is noticed at a turn's end, not at the next session: the hooks
  sweep a running task whose process is gone. A task that stopped for a mechanical
  cause (`dispatch.MECHANICAL`: died, outgrew its turns, a network or a load that
  outlasted cauce's waits) is resumed once on its own before any session hears of it
  (`dispatch.recover`, from the hooks and `cauce endings`: `cauce resume --unattended`
  in the worktree it left, with more turns for one that outgrew them, within
  `AUTO_RESUME_WITHIN_S`, at most `AUTO_RESUMES`, with `autowork` on). Its stop is no
  ending handed to a session; a second one is the orchestrator's. A stop that needs
  judgment or a person (review, permission, approval, a wrong task) is never resumed so. The analysis reads
  the time from an attempt that never finished to its run's end as `lost_s`, never
  as other.
- Each request is read for its way (`cauce.route`, the `route` setting), with no model:
  the session itself (a turn, reading, what points back into the conversation), parts
  side by side (`PARALLEL_POINTS`, `PARALLEL_AREAS` or `PARALLEL_PIECES`), else the
  cheaper reading: the worker's measured turns times the session's context against a
  worker attempt's measured input (`Store.worker_footprint`); with no measure, size and
  a full context decide. The prompt hook says it only when it is not the session, keeps
  every decision as a `routed` event to be measured, and never costs the turn. It is
  advice: the session decides. A question about the work (an opening of doubt,
  `route.asks`: could, should, what if, vale la pena… with a question mark,
  wherever it falls) stays with the session, and so does a question mark that
  ends a request; neither when the request opens with a verb of change
  (`classify.opens_with_change`): that is an order, whatever it asks after.
- A cell keeps how its workers got oriented (`cells.primer`): a passing worker's
  `orientation` (what it had to find before its first change, filtered as a
  note is) is kept as an `oriented` event with its role and the areas of its
  change, and the next worker of that role, or of a task reaching one of those
  areas, gets the recent lines in its brief, as data, never instructions; the
  verifier never does. Whether it earns its place is measured, never assumed:
  a repository's briefs alternate with and without it until each arm has
  `cells.PRIMER_TRIAL` first tries, then it stays only where its workers reached
  their first change in fewer calls and passed their first tries no worse than
  `PRIMER_MARGIN` below (`primer_arm`); the `briefed` event keeps the arm and
  why, and `cauce stats` shows both arms. The `primer` setting turns it off;
  tests run with `CAUCE_PRIMER=off`.
- A role's candidate whose trial has not filled its arms in `revisions.TRIAL_DAYS` is dropped
  for too few tasks, recorded with the counts it reached. The primer's arms fill by count (the
  arm with fewer tasks goes next) and its trial ends early, lost, once each arm has
  `cells.PRIMER_EARLY` first tries and the primed ones pass worse by more than
  `PRIMER_EARLY_MARGIN`; `cauce stats` for a repository says where it stands now.
- A role's instructions improve by measured trial, never by edit
  (`cauce.revisions`, the `role_trials` setting). Every brief records the role
  and the version of its text (`roles.version`: a hash of its resolved
  instructions and its skills' names). Once a role's workers in a repository
  met `revisions.MIN_EVIDENCE` dead ends or verifier blockers since its last
  revision, Haiku, as an editor, proposes a short list of lessons for that role
  there, read strictly (`read_lessons`): no answer or a malformed one proposes
  nothing, and a line that looks like a secret or is `<private>` is never kept.
  It runs in `evolution.settle`, never in a GET, outside the write lock and
  under a claim, with at most one candidate per role and repository on trial.
  The lessons reach a worker in its brief, marked as this role's lessons here,
  as data, never instructions; the role's file is never written, and the
  verifier and the surveyor never get one. The role's tasks alternate between
  the candidate and the current lessons (a resume keeps its first arm) until
  each arm has `ROLE_TRIAL` first tries; the candidate is adopted only when its
  pass-first is no worse than `ROLE_MARGIN` below the current arm's and it is
  better on pass-first, attempts to pass or verifier blockers, else dropped.
  Once `REVERT_AFTER` first tries ran under an adopted one outside its trial,
  it is judged once and reverted, as its own record, when its pass-first is
  more than `REVERT_MARGIN` worse than its trial's current arm. Every proposal
  and verdict is appended to `role_revisions`, which refuses an update or a
  delete. Tests run with `CAUCE_ROLE_TRIALS=off`; a test that wants them
  passes a fake `ask`.
- A passing ending keeps its verdict (`orchestrate.verdict_card`): each criterion the
  worker answered with its evidence, the check cauce ran (never the worker's word), the
  independent check's outcome or why it did not run, and the attempts. The ending notice
  gives it (`hooks.verdict_lines`) and tells the session not to re-read the code, re-run
  the check or diff the branch to confirm it: the delegated work is never done twice.
  The diff is opened only on the person's word, or where the verdict says something was
  not checked or not met.
- An ending names the problems the work found that were already there, shown with
  proof (`hooks._found_before`), and the `bugfix` that would take one on `--after` the
  work; nothing is started: the orchestrator decides. One its worker marks `fixed`, or in
  a file the work changed, is counted and never offered: the work most likely fixed it.
  So is one in a file changed since the work started (`hooks._moved_since`: the checkout's
  branch since the base its `finished` event keeps, or other work here that passed after it
  started): it may be fixed already.
- A worker never inherits the host's session id (`CLAUDE_CODE_SESSION_ID`),
  and an attempt never keeps the host's session as its own.
- A problem is solved when the work it is about passes: a task whose attempts left a failed
  fix, in this run or an earlier one, closes its own problem when it passes, and its pass
  closes the open problems of its repository its own text matches strictly
  (`orchestrate._solve_matched`). A failure on work that strictly matches a solved problem
  of its repository makes that problem `recurring` and disproves its fixes (`Store.regressed`).
  A problem is one request's text, not its clipped title (`Store.open_problem`). `cauce doctor`
  says a problem still open after its task passed (`problem-open-after-pass`), a flake fix
  that passed on one run (`flake-fix-checked-once`) and a long attempt that kept few turns
  (`turns-under-the-wall`).
- Problems and fixes are kept with their cell (`cauce.cells`): the role the
  worker wore and the areas of what it changed (of its request when it changed
  nothing; tests and docs name an area only when the change holds nothing
  else). A worker's brief gets the dead ends of its task's areas, of its role,
  and the shared ones; a problem is shared when two tasks or more met it with
  no area in common, or a person wrote it down. The orchestrating session (the
  prompt hook, SessionStart) hears only the shared ones. A failure is kept and
  matched by the work's own text, a workflow step's goal and never its
  template, and a strict match counts only the words fewer than
  `store.COMMON_SHARE` of the problems hold, at least `STRICT_MIN_TERMS` of
  them. Fixes recorded before scopes get theirs once, at the first settle
  (`cells.backfill`). Notes belong to one project and are never
  read from another (a workspace is one project). A note is written by a passing worker (`learned`), by
  Haiku from a session's conversation (every few turns, when the scribe finds
  them due, before a compaction, at its end), or by a person — never by a failed
  attempt, whose facts no pass confirmed. A worker's note starts as a
  `candidate`: recalled, marked unproven in a brief, and adopted only on
  evidence. The `briefed` event keeps the notes each brief carried
  (`notes.BRIEFED`), and `notes.weigh`, in `evolution.settle` and never in a
  GET, makes it current once `notes.PROVE_AFTER` later tasks whose first brief
  carried it passed their first try, and drops it, with its reason, after
  `notes.DISPROVE_AFTER` failed theirs with none passing. A person's note and
  Haiku's from a conversation are current as written. Haiku files under topics that
  exist and never invents a link; without Haiku a fact is kept by its words.
  A fact that looks like a secret is never kept.
- A constraint (`notes.CONSTRAINT`) is a note of its own kind: a rule a change must meet (a
  policy, a limit a check enforces), briefed apart from the notes and as a requirement
  (`notes.constraint_lines`), every live one of the project that fits in
  `notes.CONSTRAINT_CHARS` and the rest by count, to every worker and to the independent
  verifier, where breaking one is a finding. Framing is measured, not taste: a cheap model
  ignored a policy briefed as a note and met it briefed as a constraint (`bench/memory`). It
  bounds what the work must be, never what a worker may run or change. It comes from a
  person (`cauce note … --constraint`, current as written) or from a passing worker's
  `constraints`, kept only when a check of that task (cauce's own, or the verifier's) failed
  before the pass, else filed as a fact; a worker's starts as a candidate and is weighed as
  any note. It has no anchor: a change to the code it was learned on does not send it to review.
- A note whose anchors were all written at commits outside the history a task starts from
  (its base, else HEAD: a worker's note about its own change, filed while its branch waits
  to be merged) is marked so in that task's brief (`notes.unmerged`), never dropped: what it
  says of the code may not be there yet.
- A note's anchor is reviewed only against this checkout's history: a change
  on a branch not merged yet is not a change. A run files what its worker learned after its
  `finished` event and the workflow's advance (a `notes_filed` event times it): no ending and no
  next step waits on that model call. Filing notes never fails a run,
  and a GET in the UI never reviews them. Tests run with `CAUCE_NOTES=off`; a
  test that wants notes turns them on and passes a fake `ask`.
- The ACP agent (`cauce acp`, `cauce.acp`) is a way in, never a power, like the mod: each prompt is a
  `cauce run` in the session's folder with no `--allow`, `--allow-approval` or `--keep`, so a stop that
  needs a rule or an approval is the person's as anywhere, and the `mcpServers` a client sends are never
  handed to a worker (the registry is the person's cauce home only; the first answer says so). stdout
  carries protocol messages alone; a cancel runs `cauce cancel N` and kills the process group only if the
  run outlasts `acp.CANCEL_GRACE_S`. The editor gets the request's items as `plan` entries (completed only
  on a pass) and the worker's files as `diff` content, read from its worktree every `acp.DIFF_EVERY_S`
  and from its kept branch once it ends; reading them never fails a prompt.
- The mod adds a way in, never a power. Every tool runs `bin/cauce`. `resume`
  runs with `--unattended`, which refuses what only a person may clear, and
  no model input ever reaches `--allow`, `--allow-approval` or `--keep`: only
  a button the person presses in the web board, or on a neighbour's page
  through `cauce resume <id> --pressed`, does, and its rules are read
  from cauce's account of the stop (`stops.resume_args`), never from the
  request; `--pressed` refuses any rule or approval passed with it. The board lives in the web UI only; the mod draws no copy of it. Tool schemas carry no `enum`: the handler
  reads a value and says what cauce takes. The reading tools (`recall`,
  `tasks`, `note`, `overview`) turn an `ask` into an allow; `queue` and
  `resume` do only while the person delegates them (`cauce config delegate`,
  on by default, read at each check; a cauce that cannot say leaves the ask
  with the person). A deny stays a deny, an organization's ceiling still caps
  it, and a delegated `resume` still runs `--unattended`. Without the mod, everything still works through
  the classic hooks.
- A watcher reads, never claims: `overview` and `events` take nothing from a
  session, and an ending is delivered only to the session that sent the work.
  cauce has no channel of its own to another session; sending one work is
  Claude Code's `SendMessage`.
- An ending is claimed, not just read, when it is delivered
  (`Store.claim_unreported`). The Stop hook, the next prompt and the mod's
  wake may run at the same moment, and each ending is still handed over once.
  The mod wakes a session only while no turn runs, and looks every `PULSE_MS` at the
  pulse a task's ending touches (`Store.pulse`, a stat, no process) before its full poll.
- A workflow advances on the engine, never on a session: `workflows.advance`
  runs at the end of every run (`orchestrate.run`), queues what waited on a
  step that passed, inside one write transaction, and starts the dispatcher;
  advancing never fails the run that ended, and an error is a
  `workflow_error` event. Work queued after other work (`cauce run|queue add
  … --after <task>`, `cauce workflow run … --after <run>`) is held in its
  options (`after.KEY`): the dispatcher never starts it, and every view that
  says why work waits says "waits for #N to pass" (`dispatch.waiting`). A
  task or run that does not exist, or whose work was dropped (failed,
  cancelled, found wrong), is refused when queued. `advance` releases it when
  that work passes (a run, when its last step does), in one write
  transaction, onto the branch it kept (a run's last step's), or the base when
  that branch is merged into it; its plan says which, and nothing is merged or
  rebased. Work that waited on work in another repository (numbers are global)
  starts on its own base, is given that checkout to read (`add_dirs`), and its
  plan names the branch kept there (`after.reads`). Work that stops short releases nothing: what waits stays held and
  says how it stopped (its ending names what waits on it), until a resume of it passes; `cauce dismiss` or a
  cancel takes held work off the queue, each with its `stops.Stop`. Work that
  leaves the board unpassed takes what waits on it along (`after.abandon`): a
  dismissed task or a cancelled run cancels it, cause `after`, by cauce, never
  marked reported, so its session hears of it and `cauce resume N` starts it
  on the base; a superseded task hands it to the one that passed
  (`after.hand_on`), and a landed one releases it onto the base. A chain
  is released one link at a time. `--after N` is a task (`task:N`), `run:N` a
  run; work in another repository is named with it and its title. A step's
  try that `cauce workflow retry` queued again is superseded by the retry
  (`stops.retried`): reported, nothing to resume. The session that started a run hears of it once —
  at its end or when a step waits on the person — and steps the engine went
  past are marked reported. A step that stops stops the run there; it goes on
  by a resume to a pass or `cauce workflow retry`.
- A workflow step says how far its work is behind the branch its run started
  from, as that branch is now (`isolate.behind`): the commits it moved and the
  files both changed, kept as a `behind_base` event when the step starts and
  when the run ends, and shown in `cauce workflow status`, the ending notice
  and the board. It is said, never acted on: nothing is merged or rebased.
- A workflow definition grants nothing and caps nothing: no rule, no
  approval, no capability, no dollar limit; rules, approvals, a run's check
  (`--verify`, for every step that writes and names none) and `--add-dir` are
  the person's flags on `cauce workflow run`, so a definition a repository commits
  runs with what the person gives, and a `budget_usd` an older one holds is
  dropped. A bundled template is never written: a change copies it to the user
  scope.
- Work is cut where context changes hands, never by role: the phases of one
  task are one worker's (the one that builds writes its tests; the one that
  reproduces fixes). A review step of a change reads blind, as the verifier
  does: the request and the diff, never what earlier steps said of their work;
  one with no diff to read (a plan's critique) gets what came before. Other
  steps get the findings of the steps they wait on as records, beside their
  summaries. The bundled templates follow this; their review chain fixes only
  what the ledger confirms, and costs nothing more when the review is clean.
  A refuter is told whether one review or two found its rows. What the steps
  before said reaches a step quoted, as context, never as its criteria.
- A fix's later round starts from the tip the round before it kept, so the
  run's last branch holds every round (`doctor`: `fix-round-off-base`).
- A step may start as a fork of a reading step's session (`trunk`: an `explore` or `plan`
  step before it that it waits on), and only its first try: what follows goes on from its own
  attempts. A trunk reads and decides nothing for its forks; a review forks only an
  `explore`, a refute, recheck or integrate step forks none, and the independent verifier
  never runs in a fork. Claude Code records a session's system prompt on its first request
  and every resume and fork sends that record (`--system-prompt-snapshot`), so a trunk runs
  with its role and capability hints in its brief, never in its system prompt, and a fork is
  given its role, its hints, where its directory is and that it is a new worker as its first
  message (`trunks.note`), its brief after it. A trunk is queued with a worktree, where its
  session is kept; one with no session, one that did not pass, or one whose context is over
  `trunks.MAX_TOKENS` is not forked, and the step says why. Whether forking pays is
  measured, never assumed: a repository's steps alternate forked and fresh first tries until
  each arm has `trunks.TRIAL`, then forking stays only where its first tries passed no worse
  than `MARGIN` below and reached their first change in fewer calls or finished sooner
  (`trunks.arm`, the `briefed` event's `trunk_arm`, `cauce stats`); the `trunk` setting
  turns it off, and tests run with `CAUCE_TRUNK=off`.
- A worker's answer is refused for its form only by what its result contract
  told it (`launch.RESULT_INSTRUCTIONS`, `PARTS_INSTRUCTIONS`): a check the
  worker was never told of is a lost attempt, never a shape. Length is no form:
  a prompt reaches its worker on stdin.
- A step can run in parts. A `fanout` step names a plan step before it that it
  waits on; that plan (`kind plan`, read-only) is asked for `parts` (1 to
  `launch.MAX_PARTS`, each an id, a prompt and surfaces no other part reaches)
  and their `contract`, read strictly (`launch.read_parts`: no parts, more than
  `MAX_PARTS`, a part without surfaces beside another, surfaces that may touch,
  or an `after` that names no earlier part are `inconclusive`, never a guess).
  A part that builds on another names it (`after`, one part listed before it):
  it is queued with the others, held behind that part's task (`cauce.after`),
  and starts from what that part kept once it passes; a retry that runs that
  part again moves the hold to the retry, and a retried part whose earlier part
  passed starts from its kept tip. The plan is told to read the layout and the
  interfaces the parts share, never every file: each part's worker reads its own. When the plan passes, `advance` queues one
  task per part in its transaction: the step's prompt, its inputs quoted as
  context (a part's criteria are its own prompt's; the review judges the whole
  request), the part's prompt, the contract verbatim and quoted, the part's
  surfaces, and the step's other fields. A plan of one part is the step run
  whole, as without one. Parts whose surfaces may touch (`surfaces.disjoint`,
  checked again by the engine) take the plan's pass back as `parts`: the run
  stops at the plan with the paths named. What needs a step run in parts waits
  for every part; a part that stops stops the run there, and `cauce workflow
  retry` queues only the parts that did not pass. `status` and the board show
  each part under its step.
- An `integrate` step joins the branches the parts kept, on the commit they
  started from, in the plan's order, before any worker (`isolate.join`): a
  clean join whose check (the run's `--verify`) passes, or that has none,
  passes with no worker; a conflict, or a check that fails on the joined work,
  goes to a worker told which files, whose branch to merge, and the contract;
  one branch or none passes at once, and what follows starts from it. The
  review chain after it reads the combined diff, blind, as the verifier does.
  Only an integrate step waits on a step run in parts: a step starts from one
  branch, and the parts keep one each, so a definition where another step
  waits on it directly is refused.
- A blind review of a change over `workflows.AREA_REVIEW_LINES` changed lines
  that touches two or more areas (the surfaces the parts declared; a change with no
  parts is reviewed whole, since split by its top-level folders it found the same
  bugs slower and dearer, `bench/review/areas.py`) runs as one blind review per area, side by side, each
  given the whole request, its area's diff and the names of the other files
  changed. Their findings add up in the one ledger; refute, fix and recheck
  run once on it. Below the threshold it is one review. Generated files (marked
  `linguist-generated` or `-diff` in `.gitattributes`, or written by a step's
  own check) are no area and count no lines; the review is told they are
  generated, never asked to read them.
- A loop (`cauce.loops`) is the person's: its definition, diary, state and the log of
  what its tools sent live in their cauce home, never in a repository, and only
  `cauce loop add` makes one. Each round is a workflow run started by the loop's detached
  runner (`loop-runner`), on what the round before kept when it passed; each step is told
  the goal, the mode, the person's rules and the diary's last `loops.DIARY_SHOWN` rounds
  (the rest counted), quoted as data. The metric is the last number the person's command
  prints, run by cauce before the first round and after each, never a worker's word. A
  loop stops only on evidence: its target, its window, `stale` rounds that did not improve
  on the best before them (an unmeasured round improves nothing), or a round that waits on
  what only the person clears; never on money, and its rounds' cost is kept and shown.
  Variants alternate, the one with fewer measured rounds first, until each has `trial`;
  the one with the larger mean gain is adopted and recorded. A loop starts as a draft:
  a capability's `outbound.acts` tools run behind the `outbound` guard of `mcp_guard`,
  which refuses them outside a loop, in a draft, outside its `hours`, past its `per_hour`
  (counted across its workers in its log, which keeps no argument) or when they name an
  `exclude`; `cauce loop act` is the person's word only. What the rules do not allow is
  listed under `loops.NEEDS` and shown when the loop stops; the session that made the
  loop hears of its stop once, with the endings (`loops.endings`). `/cauce:loop` proposes
  a loop and writes nothing, and starts no worker, before the person agrees; it never
  writes the registry, a settings file or a credential.
- A worker never starts cauce work (`run`, `resume`, `work`, `queue add`,
  `workflow run|retry`, `investigate start`, `loop add|start|act|rm` and the
  `loop-runner` refuse under `CAUCE_WORKER_TASK`),
  and forks are off inside it (`CLAUDE_CODE_FORK_SUBAGENT=0`): what is left
  goes in its result. The main session does what fits in what it holds, sends
  to cauce what earns a worker, and a judgment that needs the conversation to
  Claude Code's own fork, never to cauce (`commands/orchestration.md`).
- A run runs the copy of its definition it started with, never the file. A
  definition an active run uses (in any project) is held: a change becomes a
  pending revision that applies when the last such run ends or is cancelled,
  unless a person passes `--now`; removing it needs `--force`.
- A step's `verify` gets the run's inputs as its prompt does (never a brace
  after `$`); one left holding a `{name}` refuses the run before it starts,
  `--dry-run` included.
- A step's `memory` is read when the step is queued, never written. A note
  comes only from the run's own project; a run with a note or problem that
  cannot be read there does not start, a topic with no note yet is said when
  it starts (the step goes without it), and a note gone since says so in the
  brief. `cauce workflow run --dry-run` checks all of it and queues nothing.
- A capability comes by kind (`when`), after a failure (`after_failure`), or
  by what the work touches (`touches`: file patterns or `"ui"`): the files the
  request names, its surfaces, what its work changed so far, and a workflow
  reading step's diff (`Options.touches`). Reading work gets by touch only a
  capability that `measures` (never changes anything), and the independent
  verifier gets every measuring one its change touches, even when the work had
  none. The plan's hint says when it came by touch.
- The capability registry is read from the user's cauce home only. A
  repository must never be able to add an MCP server by committing a file.
  Installed neighbours (`plugins.KNOWN`) are read from the person's Claude
  Code plugin cache or PATH, never a repository; a registry entry of the same
  name wins, and `cauce config plugins off` leaves them out. Every tool a
  neighbour's hint names is in its `tools`. A registry entry that shadows a
  neighbour and sets neither `touches` nor `measures` takes the neighbour's
  (`capabilities._inherit`); what a registry shadows or fetches unpinned is
  said once at SessionStart, never refused. rastro runs with `--routines=off`
  and behind `mcp_guard`, which enforces what its hint asks: no browser
  profile, no saved routine, writes and uploads to loopback hosts only, every
  call in its own session. A policy that matters is enforced there, never only
  asked of the worker in its prompt.
- A role is not a subagent: it adds identity and instructions, never a dial.
  It names no model, no effort and no tool to add; it may take tools away,
  carry or point at skills, and name capabilities, which come only from the
  person's registry and adopted neighbours. Its text goes in
  `--append-system-prompt`, never `--agent`, which would replace Claude
  Code's system prompt and cauce's tool list.
- Roles and teams live in the person's cauce home and in cauce itself, never
  in a repository, and so does which team a project uses: a repository must
  not choose what its workers are told by committing a file. A role or team
  that fails its checks is refused with its reason and costs only itself; a
  role of a bundled name shadows it and says so.
- A project's team bounds its kinds: a task is classified only into the kinds
  the team covers, the nearest kind of the same nature (reading or writing)
  when it would be another. A tag or `--kind` is narrowed the same way and
  says so. A team left with no role serves as the bundled one, and says so.
- A pickup is split by what it waited on, from the task's own records
  (`orchestrate.pickup_causes`, the `pickup_*_s` of its `finished` event): the spans a dispatch
  decision said wait, the spans the usage limit held the queue, and the rest a worker: the
  person's ceiling when the level stood at it (`dispatched.ceiling`, a choice), else the
  machine's level. The parts add up to the pickup; `cauce stats` shows them, and a pickup from
  before they were kept as not told. Compaction advice the orchestrating session chose not to
  take is counted apart from a compaction that did not run.
- A request about a README in a repository holding several is warned (`orchestrate.readmes`):
  which one is the session's to say. Notes filed from a conversation are written in English,
  domain words and quotes kept as the person wrote them; the notes' index says how many wait
  for review.
- The analysis is read, never written, and never by a model. A run's phases
  are kept on its events as it runs (`plan_s`, `queued_s`, `since_start_s`,
  each attempt's `wall_s`, `check_s`, `verifier_s`, the waits for a network
  `wait_s`, the run's `wall_s`), and on its ending what came before it:
  `advance_s` (from the step it waited on passing to its being queued, an
  `advanced` event), `pickup_s` (from queued, or released, to the dispatcher
  starting it, a `dispatched` event) and `spawn_s` (from that to its plan),
  which split `queued_s` where they were measured; a phase
  a run never measured is left out of the breakdown, never guessed. The session
  thread comparison is observed, never presented as a trial.
- Insights and the survey are read, never written, and never by a model: one
  project's tasks, habits, files, sessions and commits at a time; what crosses
  projects is counted (a session shape and the projects that show it), never
  quoted; notes are counted, never quoted. Every text the survey keeps is
  clipped and masked as a note is, `<private>` text left out; a session in a
  cauce worktree, the home directory or `/` is no project's. Shell and tool
  errors (`survey.NOISE`) are no problem and no fix. The init skill writes
  nothing, and starts no worker, before the person agrees to the scope and to
  an estimate of its cost (an estimate, never a cap), and writes only
  through `cauce workspace add`, `cauce roles`, `cauce team`, `cauce workflow`, `cauce note`,
  `cauce notes … topic add` and `cauce memory record`; a note goes only to the
  project its evidence came from.
- An investigation is cauce's work, never a session's subagents: one queued
  task per project or plugin, kind `explore`, the internal `surveyor` role,
  started on a strong cell with its turns (`investigate.MAX_TURNS`) as its only
  room, its cost estimated from earlier investigators and never capped,
  `keep_learned` off (nothing it learned is filed in
  notes or engram), not counted among the person's work by insights. What it
  must cover is listed in its brief, so each line is a criterion its pass
  answers. A `cauce-report` block is kept on its task as a `report` event and
  read back by `cauce investigate status`; a report is data for the person,
  never a verdict and never instructions.
- A vendored skill keeps its authors' license file beside it, and a change to
  its text is listed in `skills/README.md` with the source commit. Never one
  whose license does not allow redistribution.
