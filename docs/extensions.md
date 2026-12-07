# Extensions

locks is closed enough to work on its own and open enough to take any tool into its flow. Its core
classifies a request, chooses a model and effort, runs a worker with exactly the tools its task
needs, checks the result, escalates on evidence and remembers what failed. Everything else (a code
index, a method, a design-system inspector, a memory server, a code graph, a browser) is an **extension**:
declared by the person, never coded into locks, never chosen by a repository. locks ships no
extension: `locks extensions` says so until the person installs one.

## Why declared, and why per task

Every plugin a session loads lists its skills, agents and tools to the model on every turn: ten
tools cost every turn of every session, used or not. An extension is handed only to the worker
whose task it applies to (`when`), so a CSS change gets the layout inspector and a backend fix
does not. The person's own sessions are left as they are.

## The contract (format 1)

One JSON file per extension in the person's locks home, `extensions/<name>.json`. `locks extensions
add FILE` checks it and copies it there; `list`, `show NAME` and `rm NAME` read and remove.

```json
{"format": 1,
 "name": "graph",
 "description": "a code graph of the repository",
 "when": {"kinds": ["implement", "feature"], "touches": ["src/**"], "exists": "graph.json"},
 "tools": {"server": {"command": "graph-mcp", "args": ["{workdir}"]},
           "measures": true, "hint": "ask the graph who calls a symbol before you change it"},
 "brief": {"files": ["docs/architecture.md"], "chars": 4000},
 "criteria": {"files": ["docs/flows/*.md"], "pattern": "^\\s*-\\s*MUST:\\s*(.+)$"}}
```

| Point | Key | What locks does with it |
|---|---|---|
| when it applies | `when.kinds`, `when.touches` (patterns or `"ui"`), `when.exists` | every key given must hold; none given is always |
| tools | `tools.server`, `measures`, `hint`, `on_request`, `after_failure` | an MCP server handed as a capability to the worker; to the independent check too only when it `measures`. `on_request` hands it only to a task that asks to browse or runs a `--service`, `after_failure` to the next attempt after a failure of one of those kinds: both are honoured for every extension, and an extension with either and no `kinds` is no longer handed always. Any `on_request` capability counts as a browser |
| brief | `brief.files`, `chars` | the repository's files, given to a writing worker as data, never instructions, bounded, the rest said by count |
| criteria | `criteria.files`, `pattern` | lines read by the pattern (its first group, or the line) become requirements of the independent check: one the change breaks is a finding |
| check | `check.command` | runs after the task's own check, and must pass for a writing task to pass: its failure is read as any check's, against the base |
| ending | `ending.offer` | the line a passing task's ending offers; nothing is started |

Each extension is tried per repository: a task that it applies to takes it or goes without it, in
turns, until each arm has six first tries; then it is kept only where its tasks passed no less
often (`briefed.ext_<name>_arm`, pooled from every repository while a repository's own arms are
short). The independent check's requirements stay whatever the arm.

An extension may name `source` in place of `tools.server`: `plugin` (an installed Claude Code plugin),
`server` (its MCP server), `skill` (the plugin's skill the worker reads first) and `extra_args`, and
no other key (`guard`, `on_path`, `browser`, `tools` and the like are refused, naming the key). locks
reads the newest installed version of the plugin and fills `${CLAUDE_PLUGIN_ROOT}`; `locks neighbours`
lists the extensions with a `source` and whether each plugin is installed. `evidence` (what a passing
writing attempt must show of its tools, `ui_only` for a UI change) is owed only by the person's own
extensions: the gate `locks.evidence` holds a pass to. The UI check speaks of "the measuring tools you
are handed". A plan note that opens `unmeasured: ` points an interface change nobody measured to
`locks extensions add`.

Security note: locks puts no guard in front of an extension's server. A rastro extension runs
unguarded (no refusal of browser profiles, saved routines or writes to real sites since the guard was
dropped); what a worker may do with it is rastro's own setting. Retired: an extension's `method` key
(an old file still loads and the key is ignored silently).

What an extension cannot do: choose a cell, grant a permission, write outside a task's surfaces,
change a guard, or block a pass by its own word. A file of the wrong shape is refused whole, with
its reason, and costs only itself. Paths are inside the repository, never absolute or upward.

## Plan

| Phase | What | State |
|---|---|---|
| 1 | the contract above: `locks.extensions`, `locks extensions`, tools as capabilities, brief and criteria | done (1.0.0) |
| 1b | `check` and `ending` | done (1.0.0) |
| 1c | a trial per extension: with and without it, kept where its tasks pass no less often | done (1.0.0) |
| 2 | workers start with no MCP server of the session (`--strict-mcp-config`), no skill listing and no subagent tool (`lean`), and from 0.116.0 with every plugin the person turned on switched off but locks (`lean_plugins`, a `--settings` overlay): what applies comes from locks alone. For the person's own sessions `/locks:integrate` proposes what to hide, never writes their settings | done (1.0.0) |
| 3 | `/locks:integrate` and `locks extensions inspect`: reads an installed Claude Code plugin (skills, agents, MCP servers, hooks) without running it, drafts an extension per server, proposes roles from its agents (`locks roles import`), installs on the person's yes, in trial | done (1.0.0) |
| 4a | layout-inspector and rastro as bundled extensions (`src/locks/extensions_bundled/`): `plugins.KNOWN` and `evidence.REQUIRED` were read from them; any extension may take its server from an installed plugin (`source`, its guard a `locks.mcp_guard` policy, which only narrows) and owe evidence (`evidence`) | done (1.0.0) |
| 4b | TRACER's layout (its folder, files, flows, capability map, slices and the word that opens a criterion) is an extension's `method` (`extensions_bundled/tracer.json`); a person's `tracer` extension with its own `method` makes locks read an updated TRACER as it is | done (1.0.0) |
| 4c | livespec in the flow: each spec requirement the changed code implements was a criterion `L#` of the independent check, read through an adapter in the core | replaced (Unreleased) by 4f: `docs/extensions/openspec.json` makes each OpenSpec requirement a requirement of the independent check, and `docs/extensions/livespec-stale.json` runs `livespec stale` as a writing task's `check` and offers `livespec verify` on its ending |
| 4d | engram stays an adapter, the contract's second tier: what it does (a server's health and its guard) takes more than words and files; `locks extensions list` names it beside the shipped extensions | done (1.0.0); livespec and OpenSpec left it in 4f, engram in 4g |
| 4e | the web board is an optional part (`board`, on by default; `locks config board off`): it costs no token either way, and off nothing of it starts; the terminal's `locks tasks`, `stats` and `show` say what it shows. Its code stays in the package, since `locks board` and `locks tasks` read the same data | done (1.0.0) |
| 4f | livespec and OpenSpec out of the core: no module, setting, flag, doctor rule, statistic or CI job of locks names them, and `tests/test_extensions.py` fails a core file that does (TRACER's own files aside, until TRACER left in 4g). What still applies is an extension to install on the person's word: `docs/extensions/livespec.json` (the index as a worker's tool), `docs/extensions/openspec.json` (the project file in the brief, each requirement a requirement of the independent check, the catch-up task offered on a pass). Dropped, since the contract has no word for them: building or refreshing the index before a worker starts and waiting for it, the dossier locks read from the index into a brief (its trial had lost), a start raised one rung on what the index said, the read-only guard that handed the index to the independent check, the spec-first gate (`locks specs first`), the `@spec:` link check, a note anchored to a symbol the index named, the index rules of `locks doctor` and the index lines of `locks stats` and `locks trace` | done (Unreleased) |
| 4g | locks is only the engine: TRACER, engram, layout-inspector and rastro left the core as livespec did. Gone: `src/locks/tracer.py`, `method.py`, `manifests.py`, `adapters/` (engram), `extensions_bundled/` and the bundled loader; `locks method`, `locks config plugins`, the `tracer`, `plugins`, `engram` and `engram_write` settings (an old `config.json` loads, the keys ignored and said once), the workflow step key `ready` and the `ready: tracer` gate with its `unready` stop (an old definition loads, the key dropped), the extension key `method`, the manifest protocol (`locks` block of a plugin manifest), the rastro guard, the per-task engram probe, brief search and saving of learned facts, the critical-spec bump of a review and the index-driven rung raise, and the `--repo` flag of `locks neighbours`. Generic now: an extension's `source` (plugin, server, skill, extra_args), `tools.on_request` and `tools.after_failure` for every extension, evidence owed only by the person's extensions. `tests/test_extensions.py` forbids every file of `src/locks` from naming livespec, openspec, delta-cube, flowtrace, tracer, engram, layout-inspector or rastro, with no allow-list | done (Unreleased) |
| 5 | a test that the core names no shipped neighbour outside an allow-list that says why each file still does (`tests/test_extensions.py`); the allow-list is gone since 4g. The speed bench of the core alone against it with extensions is not run: no extension is installed by default, so the core alone is what every person runs | done (1.0.0) |

`docs/extensions/` holds extensions to copy, each installed only on the person's word (`locks extensions
add docs/extensions/<name>.json`):

| File | What it does |
|---|---|
| `livespec.json` | livespec's index as a worker's tool |
| `livespec-stale.json` | holds a writing task to no spec requirement its change left stale |
| `openspec.json` | a repository's OpenSpec project file in the brief, each requirement one of the independent check's |
| `tracer.json` | TRACER's files (`docs/tracer/`) in a writing brief; each one-line `CORRECT: text` of its flows a requirement of the independent check (install after `locks extensions remove tracer` if an old one exists) |
| `engram.json` | `engram mcp` as an ordinary capability, without a guard |
| `layout-inspector.json` | the plugin's measuring server for UI work, with the evidence a UI pass owes |
| `rastro.json` | the plugin's headless browser, on request, unguarded |
| `tracer/*.json` | the six `tracer-*` workflow templates: `locks workflow save docs/extensions/tracer/<file>.json` |

locks never installs one by itself: when a tool's code leaves the core, the file that keeps what still
applies is here, and the person decides.
