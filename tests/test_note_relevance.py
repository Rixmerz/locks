"""Which notes a worker's brief carries: the ones its request is about, before the ones that only
share its files or its common words; a fresh candidate of the repository; notes to review last,
marked unproven. Rebuilt from a task whose brief carried sixteen notes about error codes and spec
validation, and missed the two about the very rule its check then failed on."""
from __future__ import annotations

from pathlib import Path

import pytest

from locks import notes, planning, repo
from locks.reporting import Options
from locks.store import Store

from .conftest import git

# The request as a dispatch writes it: a preamble of common words first, so its first twelve words
# say nothing of what it is about, then the files it names, then what it is about.
REQUEST = (
    "Request from the owner, translated, verbatim: the idea is in general to put the information on the "
    "pages short and clear for anyone, without words people do not know.\n"
    "Files: data/plans.ts, docs/spec/general.md, docs/spec/pricing.md.\n"
    "Remove the jargon from the public pages: every banned word (webhook, glossary, cron) gets a "
    "plain-language explanation beside it, or goes."
)
FILES = ("data/plans.ts", "docs/spec/general.md", "docs/spec/pricing.md")

# Notes about the files the request names, on other matters entirely.
CODE_NOTES = (
    "apiGet and apiPost drop error codes and keep only the English message",
    "Lead error codes are upper case in every response of the backend",
    "openspec validate strict already fails on the base before any change",
    "A spec requirement rewritten needs a test that carries its identifier",
    "The plans table keeps prices in cents, never in floats",
    "The yearly renewal date is computed from the first payment, not the signup",
    "Spec identifiers are never reused once a requirement is removed",
)
# Notes that share only the request's common words.
COMMON_NOTES = (
    "The information on public pages is cached for one hour by the server",
    "Every page reads the owner's information from the settings table",
    "Public pages render on the server first, the client hydrates after",
    "The pages for anyone without a session redirect to the public home",
    "General information of a page lives in its meta block, short and clear",
)
JARGON = "Public copy avoids unexplained jargon: every technical term gets a plain-language explanation"
GUARD = ("Plain-language guard: a banned word such as webhook, glossary or cron may only appear in a block "
         "that carries its explanation")


def _code_and_common_notes(store: Store, key: str, where: Path) -> list[int]:
    ids = []
    for i, text in enumerate(CODE_NOTES):
        nid, _ = notes.add(store, key, text, topic="code", author="session", filed_by="haiku", repo_dir=where,
                           paths=[FILES[i % len(FILES)]])
        ids.append(nid)
    for text in COMMON_NOTES:
        ids.append(notes.add(store, key, text, topic="code", author="session", filed_by="haiku")[0])
    return ids


def _merged_task(store: Store, git_repo: Path, key: str) -> int:
    """A task of this repository that ended a moment ago, its branch merged into the checkout."""
    task = store.create_task("add the plain-language guard", status="done", source="queue", repo=key)["id"]
    git(git_repo, "checkout", "-q", "-b", f"locks/task-{task}")
    (git_repo / "guard.test.ts").write_text("// guard\n")
    git(git_repo, "add", "-A")
    git(git_repo, "commit", "-q", "-m", "the guard")
    git(git_repo, "checkout", "-q", "main")
    git(git_repo, "merge", "-q", "--no-ff", f"locks/task-{task}", "-m", "merge the guard")
    return task


def _the_case(store: Store, git_repo: Path) -> tuple[str, int, int]:
    key = repo.key(git_repo)
    _code_and_common_notes(store, key, git_repo)
    jargon, _ = notes.add(store, key, JARGON, topic="conventions", author="session", filed_by="haiku")
    task = _merged_task(store, git_repo, key)
    guard = notes.file_facts(store, key, [GUARD], author="worker", source=f"task #{task}", task_id=task,
                             ask=lambda *a, **kw: (None, 0.0, "no model"))[0]["id"]
    return key, jargon, guard


@pytest.mark.parametrize("fusion", ["on", "off"])
def test_a_brief_carries_the_notes_its_request_is_about_before_ones_on_its_files_or_common_words(
        git_repo: Path, store: Store, monkeypatch: pytest.MonkeyPatch, fusion: str):
    monkeypatch.setenv("LOCKS_NOTES", "on")
    monkeypatch.setenv("LOCKS_NOTE_TRIALS", "on")
    monkeypatch.setenv("LOCKS_RECALL_FUSION", fusion)
    _key, jargon, guard = _the_case(store, git_repo)

    got = planning.plan(REQUEST, git_repo, store, Options(kind="implement", notes=True), {})

    briefed = [int(n["id"]) for n in got.notes]
    assert {jargon, guard} <= set(briefed)
    assert guard not in got.withheld  # a fresh candidate is carried by its first brief


@pytest.mark.parametrize("fuse", [False, True])
def test_recall_ranks_notes_sharing_the_request_s_rare_words_first(git_repo: Path, store: Store, fuse: bool):
    key, jargon, guard = _the_case(store, git_repo)

    found = notes.recall(store, key, REQUEST, paths=FILES, limit=6, strict=True, fuse=fuse)

    ids = [int(n["id"]) for n in found]
    assert ids[:2] == [guard, jargon] or ids[:2] == [jargon, guard]


def test_a_candidate_a_task_here_filed_today_is_in_the_next_brief_until_its_trial_withholds_it(
        git_repo: Path, store: Store, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LOCKS_NOTES", "on")
    monkeypatch.setenv("LOCKS_NOTE_TRIALS", "on")
    monkeypatch.setenv("LOCKS_RECALL_FUSION", "off")
    key = repo.key(git_repo)
    task = _merged_task(store, git_repo, key)
    guard = notes.file_facts(store, key, [GUARD], author="worker", source=f"task #{task}", task_id=task,
                             ask=lambda *a, **kw: (None, 0.0, "no model"))[0]["id"]
    assert store.get_note(guard)["state"] == notes.CANDIDATE

    first = planning.plan("Explain every banned word: webhook, glossary, cron, plain-language", git_repo, store,
                          Options(kind="implement", notes=True), {})
    assert guard in [int(n["id"]) for n in first.notes]

    # A later brief: the one before carried it, so its trial now leaves it out on purpose, and says so.
    reader = store.create_task("the next one", status="running", source="queue", repo=key)["id"]
    store.add_event(reader, "briefed", **{notes.BRIEFED: [guard]})
    second = planning.plan("Explain every banned word: webhook, glossary, cron, plain-language", git_repo, store,
                           Options(kind="implement", notes=True), {})
    assert guard in second.withheld and guard not in [int(n["id"]) for n in second.notes]


def _scored(store: Store, key: str, text: str, state: str) -> int:
    # Straight into the store: `notes.add` would read near-identical fixture facts as one note.
    nid = store.add_note(key, "code", text[:80], text, author="session", filed_by="haiku", state=state)
    if state == "review":
        store.update_note(nid, state=state, state_reason="its code changed")
    return nid


def test_notes_to_review_come_after_current_and_candidate_ones_and_are_marked_unproven(store: Store):
    key = "github.com/o/site"
    review = [_scored(store, key, text, "review") for text in (
        "Banned word glossary sits in the home hero behind a plain-language tooltip",
        "Webhook is spelled out on the pricing cards by the plain-language guard's list",
        "Cron appears in the footer and needs its banned word explanation next to it",
        "The signup form says glossary twice; plain-language copy replaced one of them",
        "Contact block once used webhook and cron before the guard banned word lists",
        "About timeline: glossary and webhook explained inline, cron removed entirely",
    )]
    current = _scored(store, key, "The plain-language guard bans glossary on the home page", "current")
    candidate = _scored(store, key, "The plain-language guard bans webhook on the pricing page", notes.CANDIDATE)
    # Enough other notes that the request's words are rare among them, as in a project's real memory.
    subjects = ("invoices", "taxes", "refunds", "exports", "sessions", "uploads", "backups", "queues")
    verbs = ("rounds", "retries", "logs", "caches", "signs", "batches")
    for subject in subjects:
        for verb in verbs:
            _scored(store, key, f"The {subject} service {verb} its {subject} records nightly", "current")

    found = notes.recall(store, key, "plain-language guard: banned word glossary webhook cron", limit=6, hops=0,
                         strict=True)

    ids = [int(n["id"]) for n in found]
    assert ids[:2] in ([current, candidate], [candidate, current])  # review notes take no place before them
    assert set(ids[2:]) <= set(review)
    lines = notes.brief_lines(notes.expand(store, [review[0], current]))
    assert lines[1].startswith(f"- #{current} ")  # a brief says the proven note first
    assert "unproven" in lines[2] and "TO REVIEW" in lines[2]


def test_a_note_workers_named_before_never_takes_the_place_of_one_the_request_s_words_score_higher(store: Store):
    key = "github.com/o/site"
    rare = _scored(store, key, "Plain-language guard: banned word glossary, webhook and cron need explanations",
                   "current")
    named = _scored(store, key, "The guard test runs on every public page", "current")
    for subject in ("invoices", "taxes", "refunds", "exports", "sessions", "uploads", "backups", "queues"):
        _scored(store, key, f"The {subject} service batches its {subject} records nightly", "current")
    task = store.create_task("x", status="done", source="locks", repo=key, cwd="/tmp")
    for _ in range(notes.RELIED_TO_PROMOTE):
        store.add_event(task["id"], "attempt_finished", notes_used=[named])

    found = notes.recall(store, key, "plain-language guard on every public page: banned word glossary webhook cron",
                         limit=1, hops=0)

    assert [int(n["id"]) for n in found] == [rare]
