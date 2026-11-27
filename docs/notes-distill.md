# Distilling notes into lessons

`locks notes distill` reads the notes of every project in the store and writes the ideas that recur
across them as a few short, general development lessons, in one Markdown file for a person to review.

```
locks notes distill [--min-projects N] [--max N] [--deny WORD]... [--out PATH] [--dry-run]
```

## What it does

1. **Selects.** Notes in the topics `code`, `environment` and `conventions` (never `business` or
   `decisions`) that are live (`current`, `candidate` or `review`; never `dropped` or `replaced`).
   Two notes say the same thing by the test the notes already use to tell two alike
   (`text.reads_alike` at 0.8, as `notes.same_as`), joined across projects; a group qualifies when its
   idea is in at least `--min-projects` distinct projects (default 2). A note of kind `constraint` whose
   words are about tooling (tests, lint, build, git, installs…) and not a client qualifies alone.
2. **Generalises.** One Haiku call per group, told to remove every project, client, company, person,
   host, IP, URL, path, ticket id and product name and keep the technique, in at most two or three
   sentences. A group that holds a note already general (a sentence or two with no name, address or
   path) takes that note and asks no model. The model reads at most five notes of a group, secrets
   masked first; an empty answer or a failed call is no lesson, never the note's own text.
3. **Checks, after the model and without it.** Each lesson is masked with `masking.SECRET_STRICT`, then
   dropped, never rewritten, if it still holds: a project or repository name or path the store knows
   (note projects, and the repositories and directories tasks ran in, each segment and each word of a
   compound name too: `acme-payments` denies `acme`, `payments`, `acme payments` and `AcmePayments`), a
   host name (with or without a dot, `host:port`), an IP address, an email, a URL, a path, a ticket id in
   either case (`PAY-123`, `pay-123`), what the notes themselves write as a host, path or ticket (harvested
   from the candidate notes' text), or a word given with `--deny` (repeatable). A
   lesson over about 400 characters or three sentences is dropped too, and so is one that repeats a
   lesson already kept. Every drop is counted and said, never printed.
4. **Writes.** `<locks home>/distill/lessons-<date>.md` (or `--out`), mode 0600: per lesson its text,
   its topic, how many projects and notes back it (counts, no names) and the note ids, to look up with
   `locks notes show` in the project they belong to. The path and the counts are printed.
   `--max` caps the lessons (default 40, the groups with most projects first, and the model is not
   asked past the cap). `--dry-run` prints the counts and asks nothing, writes nothing.

## What it never does

- **Publish.** It writes one local file and sends nothing anywhere. The model sees at most five masked
  notes per group, as filing notes already does.
- **Write into a repository.** `--out` inside a git checkout is refused, and so is a file that is not
  one this command wrote.
- **Edit a role, a brief or a setting.** Nothing it writes is read by locks again.
- **Promise a lesson is clean.** The denylist catches what it knows. A name the store does not hold
  and the model kept (a product written in lowercase) passes: read every lesson before you carry it
  anywhere, and `--deny` the words you find.

## Carrying a lesson into a bundled role

A lesson reaches a worker only through a role, and a role changes only by measured trial.

1. Read the file; delete or reword what is not general. Few lessons beat many: workers use about a
   tenth of the notes a brief carries, and extra brief text has measured worse on writing work.
2. Put the lesson, as one line, in the body of the bundled role file it belongs to
   (`src/locks/roles/`), in a change of its own, as a pull request a person reviews.
3. Try it before it ships. A role's lessons are tried in arms per repository by the role trials
   (`role_trials`, `revisions`): the candidate against the current text until each arm has
   `ROLE_TRIAL` first tries, adopted only where it passed first tries no worse and did better on
   attempts or blockers. `locks roles revisions` reads the record. A lesson that does not win is
   dropped.
