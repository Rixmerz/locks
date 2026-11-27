"""`locks notes distill`: the notes that recur across the person's projects, as a few short, general
development lessons, written to a file for the person to review.

It publishes nothing, writes no repository file and changes no role: what a bundled role ships is
decided later by a person and tried in arms by the role trials (`docs/notes-distill.md`). No lesson
reaches the file by the model's word alone: after it, every lesson is masked (`SECRET_STRICT`) and
dropped, never rewritten, when it still holds a project, host, address, URL, path, ticket id or a
word the person denied. No model reads a project's notes beyond the few that back one group.

Stdlib only; the model is the one `notes` files with (`notes._ask`).
"""
from __future__ import annotations

import os
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from locks import notes, repo
from locks.masking import SECRET_STRICT
from locks.store import Store, home
from locks.text import clip, fold, reads_alike, words

#: Topics a lesson may come from: how code works, how it is run, how things are done. Never the
#: domain (`business`) nor how a project evolved (`decisions`): those are about one project.
TOPICS = ("code", "environment", "conventions")
MIN_PROJECTS = 2
MAX_LESSONS = 40
#: What `notes.same_as` calls the same fact, so two notes alike here are alike there.
SAME = 0.8
#: A word held by more notes than this tells nothing about which two are alike: it is not indexed.
COMMON_WORD = 50
#: How many notes of a group (one per project first) the model reads, and how much of each.
SAMPLE_NOTES = 5
NOTE_CHARS = 400
#: A lesson is a sentence or two: longer is the model summarising, not distilling, and is dropped.
LESSON_CHARS = 400
MAX_SENTENCES = 3
#: A note this short and plain needs no model to be a lesson.
GENERAL_CHARS = 280
HEADER = "# Distilled development lessons"

#: A constraint is about tooling when its words say so and are not about a client.
_TOOLING = re.compile(
    r"\b(tests?|pytest|jest|vitest|ruff|lint\w*|ci|builds?|npm|pnpm|yarn|uv|pip|venv|git|commits?|branch\w*|"
    r"merge\w*|docker\w*|compil\w*|typecheck\w*|type check\w*|mypy|eslint|format\w*|coverage|scripts?|cli|"
    r"install\w*|dependenc\w*|lockfiles?|node|python|hooks?|migrations?|deploy\w*)\b")
_CLIENT = re.compile(r"\b(clients?|clientes?|customers?|business|negocio)\b")

_TLDS = ("com|net|org|io|dev|cl|co|app|ai|edu|gov|internal|local|corp|lan|cloud|info|biz|xyz|us|uk|es|mx|"
         "ar|br|pe")
#: A relative path with one slash is a path only under a folder a repository names this way (`and/or` is not).
_DIRS = "src|lib|app|apps|packages|pkg|cmd|internal|services|tests?|docs|scripts|config|bin|build|dist"
_COMMON_HYPHENATED = ("utf|sha|iso|rfc|tls|ssl|aes|md|ipv|http|python|py|node|es|win|cp|latin|ascii|utc|gmt|rsa|"
                      "crc|blake|base|top|step|phase|level|tier|part|day|week|release|version")
#: What a lesson must not hold whoever the model was told to leave it out for. Hosts, addresses,
#: addresses of mail, URLs and paths are read in any case; a ticket id by its capitals.
_LEAKS = re.compile(
    r"\b(?:https?|ftp|ssh|wss?|git)://\S+|\bwww\.\S+"
    r"|[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
    rf"|\b(?:[a-z0-9-]+\.)+(?:{_TLDS})\b"
    r"|\b(?:\d{1,3}\.){3}\d{1,3}\b|\b(?:[0-9a-f]{1,4}:){3,7}[0-9a-f]{1,4}\b"
    r"|(?:^|[\s`'\"(=])(?:~|\.{1,2})?/[\w.@-]+(?:/[\w.@-]+)*"
    r"|\b[a-z]:\\[\w\\.-]+"
    r"|\b[\w.-]+(?:/[\w.-]+)+\.\w{1,5}\b"
    r"|\b[\w.@-]+(?:/[\w.@-]+){2,}"
    rf"|\b(?:{_DIRS})/[\w.@-]+"
    r"|\b[a-z][\w.-]*:\d{2,5}\b"
    r"|(?<!\w)#\d{2,}\b",
    re.IGNORECASE)
#: A ticket id (`PAY-123`, `pay-123`) and a host with no dot (`prod-db-01`) share a shape: words joined by
#: hyphens, ending in a number. What is general in that shape (`utf-8`, `sha-256`) is let through.
_TICKET = re.compile(
    rf"\b(?!(?:{_COMMON_HYPHENATED})-)[a-z][a-z0-9]+(?:-[a-z0-9]+)*-\d{{1,6}}\b", re.IGNORECASE)
#: A capitalised word in the middle of a sentence is a name, not a technique.
_NAME = re.compile(r"(?<=[a-z,;:]\s)[A-Z][a-z]{2,}")
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
#: Path segments that name nobody: a project at `/Users/x/work/api` is `x` and `api`, not `work`.
_GENERIC = frozenset({
    "users", "user", "home", "var", "tmp", "src", "lib", "usr", "opt", "github", "gitlab", "bitbucket", "com",
    "org", "git", "work", "worktrees", "projects", "repos", "code", "dev", "app", "apps", "api", "web", "core",
    "main", "private", "mnt", "data", "share", "local", "www", "http", "https", "tools", "tool", "libs", "service",
    "services", "server", "backend", "frontend", "site", "docs", "test", "tests", "build", "scripts", "platform",
    "common", "shared", "utils", "util", "mobile", "internal", "public", "project", "repo", "new", "old"})
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")

LESSON_PROMPT = (
    "You turn project notes into one short, general development lesson. You are given several notes from "
    "different projects that say the same thing. Write the lesson as one or two sentences that any developer "
    "could use in another project, in English, in the imperative or as a plain fact. Keep only the technique: "
    "remove every project, repository, client, company, person, team, host, server, IP address, URL, file path, "
    "ticket id, issue number, version-specific detail that names a product of a client, and product name. If "
    "the notes are only about one system and no general technique is left once those are gone, answer an empty "
    "lesson. Never quote a note, never invent a fact the notes do not say, never include a secret."
)
LESSON_SCHEMA: dict[str, Any] = {
    "type": "object", "properties": {"lesson": {"type": "string"}}, "required": ["lesson"],
    "additionalProperties": False}


@dataclass(frozen=True, slots=True)
class Group:
    """Notes that say one thing: the ids behind it, the projects they came from, its topic, and
    the texts the model reads (one per project first, the shortest of each)."""

    ids: tuple[int, ...]
    projects: int
    topic: str
    texts: tuple[str, ...]
    constraint: bool


@dataclass(frozen=True, slots=True)
class Lesson:
    text: str
    topic: str
    projects: int
    ids: tuple[int, ...]
    constraint: bool


@dataclass(slots=True)
class Report:
    """What a run did, by count: nothing here names a project or quotes a note."""

    notes: int = 0
    candidates: int = 0
    groups: int = 0
    qualifying: int = 0
    asked: int = 0
    general: int = 0
    unanswered: int = 0
    masked: int = 0
    dropped: int = 0
    too_long: int = 0
    duplicate: int = 0
    beyond_cap: int = 0
    usd: float = 0.0
    lessons: list[Lesson] = field(default_factory=list)


# --- what must never be in a lesson ---------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Denylist:
    """Every project and checkout the store knows, and the words the person denied, as one pattern
    on folded text; plus the shapes (`_LEAKS`) that are never general."""

    pattern: re.Pattern[str] | None

    def hit(self, text: str) -> bool:
        return bool(_LEAKS.search(text) or _TICKET.search(text)
                    or (self.pattern is not None and self.pattern.search(fold(text))))


def _names(place: str) -> Iterable[str]:
    """What a project key or a path names: the whole, each segment, each word of a segment (`acme-payments`,
    `AcmePayments`: `acme`, `payments`) and the segment run together."""
    yield place
    for seg in re.split(r"[\\/]+", place):
        parts = [fold(p) for p in re.split(r"[^A-Za-z0-9]+", _CAMEL.sub(" ", seg)) if p]
        for name in (fold(seg), "".join(parts), *parts):
            if len(name) >= 3 and name not in _GENERIC:
                yield name


def harvest(texts: Iterable[str]) -> set[str]:
    """Hosts, addresses, paths, URLs and ticket ids the notes themselves write, and the host of a `host:port`:
    the shapes in `_LEAKS` catch most of them in a lesson, this catches the same thing written plainly."""
    found: set[str] = set()
    for text in texts:
        for m in (*_LEAKS.finditer(text), *_TICKET.finditer(text)):
            token = fold(m.group()).strip(" \t`'\"(=,;:)")
            found.add(token)
            if re.fullmatch(r"[a-z][\w.-]*:\d{2,5}", token):
                found.add(token.split(":")[0])
    return {t for t in found if len(t) >= 3}


def denylist(store: Store, deny: Iterable[str] = (), texts: Iterable[str] = ()) -> Denylist:
    """The project keys of the notes, the repositories and directories tasks ran in, their names (`_names`),
    what `texts` write plainly (`harvest`) and `deny`. A word matches whole; a key or a path as written."""
    places = {*store.note_projects(), *(str(p.get(k)) for p in store.projects() for k in ("repo", "cwd")
                                        if p.get(k))}
    tokens = {fold(t).strip("/\\ ") for place in places for t in _names(place)}
    tokens |= {fold(w).strip() for w in deny} | harvest(texts)
    tokens = {t for t in tokens if t}
    if not tokens:
        return Denylist(None)
    ordered = sorted(tokens, key=len, reverse=True)
    return Denylist(re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(t) for t in ordered) + r")(?![a-z0-9])"))


def _sentences(text: str) -> int:
    return len(_SENTENCE_END.findall(text)) + (0 if text[-1:] in (".", "!", "?") else 1)


def _clean(text: str, deny: Denylist) -> tuple[str, bool] | None:
    """A lesson as it is kept (secrets masked), or None when it holds a denied token. Dropped, never
    rewritten: a lesson that leaked once is not trusted with what is left."""
    one = " ".join(text.split())
    masked = SECRET_STRICT.sub("[secret]", one)
    return None if deny.hit(masked) else (masked, masked != one)


def _already_general(text: str, deny: Denylist) -> bool:
    """A note that is a sentence or two with no name, address or path in it: no model needed."""
    one = " ".join(text.split())
    return (len(one) <= GENERAL_CHARS and _sentences(one) <= 2 and not deny.hit(one)
            and not _NAME.search(one) and SECRET_STRICT.search(one) is None)


# --- which notes, and which of them say the same --------------------------------------------


def _candidates(store: Store) -> list[dict]:
    found: list[dict] = []
    for project in store.note_projects():
        found += store.notes(project, topics=TOPICS, states=notes.LIVE, limit=100_000)
    return found


def _components(rows: Sequence[Mapping[str, Any]]) -> list[list[int]]:
    """Indexes of `rows` joined when two notes read alike (`reads_alike` at `SAME`, as `notes.same_as`
    does): an identical text, or a pair that shares enough of the words few notes hold. ponytail: the
    word index is a filter, a pair sharing none of its rare words is never compared; fine at the few
    thousand notes a person keeps, swap for shingling if it ever is not."""
    parent = list(range(len(rows)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(i: int, j: int) -> None:
        parent[find(i)] = find(j)

    texts = [" ".join(fold(r["text"]).split()) for r in rows]
    same: dict[str, int] = {}
    for i, t in enumerate(texts):
        join(i, same.setdefault(t, i))
    bags = [set(words(t)) for t in texts]
    index: dict[str, list[int]] = {}
    for i, bag in enumerate(bags):
        for w in bag:
            index.setdefault(w, []).append(i)
    rare = {w for w, at in index.items() if len(at) <= COMMON_WORD}
    for i, bag in enumerate(bags):
        shared = Counter(j for w in bag & rare for j in index[w] if j > i and find(j) != find(i))
        mine = len(bag & rare)
        for j, n in shared.items():
            if n * 2 >= min(mine, len(bags[j] & rare)) and find(i) != find(j) and reads_alike(texts[i], texts[j], SAME):
                join(i, j)
    out: dict[int, list[int]] = {}
    for i in range(len(rows)):
        out.setdefault(find(i), []).append(i)
    return list(out.values())


def _tooling(row: Mapping[str, Any]) -> bool:
    if row.get("kind") != notes.CONSTRAINT:
        return False
    text = fold(f"{row['title']} {row['text']}")
    return bool(_TOOLING.search(text)) and not _CLIENT.search(text)


def _group(rows: Sequence[Mapping[str, Any]]) -> Group:
    by_project: dict[str, list[Mapping[str, Any]]] = {}
    for r in sorted(rows, key=lambda r: (len(r["text"]), r["id"])):
        by_project.setdefault(r["project"], []).append(r)
    firsts = [rs[0] for rs in by_project.values()]
    rest = [r for rs in by_project.values() for r in rs[1:]]
    sample = (sorted(firsts, key=lambda r: (len(r["text"]), r["id"])) + rest)[:SAMPLE_NOTES]
    topics = Counter(r["topic"] for r in rows)
    topic = max(TOPICS, key=lambda t: (topics.get(t, 0), -TOPICS.index(t)))
    return Group(ids=tuple(sorted(int(r["id"]) for r in rows)), projects=len(by_project), topic=topic,
                 texts=tuple(r["text"] for r in sample), constraint=any(_tooling(r) for r in rows))


def groups(store: Store, *, min_projects: int = MIN_PROJECTS,
           rows: Sequence[dict] | None = None) -> tuple[list[Group], int, int]:
    """(the groups worth a lesson, ranked: most projects, then most notes; every group; the notes
    read). Facts and constraints are grouped apart, as `notes.same_as` keeps them."""
    rows = _candidates(store) if rows is None else rows
    every: list[Group] = []
    for kind in (None, notes.CONSTRAINT):
        part = [r for r in rows if r.get("kind") == kind]
        every += [_group([part[i] for i in c]) for c in _components(part)]
    worth = [g for g in every if g.projects >= min_projects or g.constraint]
    worth.sort(key=lambda g: (-g.projects, -len(g.ids), g.ids[0]))
    return worth, len(every), len(rows)


# --- the lesson -------------------------------------------------------------------------------


def _question(group: Group) -> str:
    lines = [f"Topic: {group.topic}", f"The same idea, from {group.projects} project(s):", ""]
    lines += [f"{i}. {SECRET_STRICT.sub('[secret]', clip(t, NOTE_CHARS, one_line=True))}"
              for i, t in enumerate(group.texts, 1)]
    return "\n".join(lines)


def _lesson_of(group: Group, deny: Denylist, ask: notes.Ask, report: Report) -> str | None:
    """The group's lesson before the checks after the model: a note that is already general, or what
    the model made of them (None when it answered nothing)."""
    for t in group.texts:
        if _already_general(t, deny):
            report.general += 1
            return " ".join(t.split())
    report.asked += 1
    out, usd, _why = ask(LESSON_PROMPT, LESSON_SCHEMA, _question(group), cwd=home())
    report.usd += float(usd or 0.0)
    said = (out or {}).get("lesson")
    if not isinstance(said, str) or not said.strip():
        report.unanswered += 1
        return None
    return " ".join(said.split())


def _keep(group: Group, text: str, deny: Denylist, report: Report) -> Lesson | None:
    """The checks after the model, in order: size, masking, the denylist, a lesson already kept."""
    if len(text) > LESSON_CHARS or _sentences(text) > MAX_SENTENCES:
        report.too_long += 1
        return None
    cleaned = _clean(text, deny)
    if cleaned is None:
        report.dropped += 1
        return None
    final, masked = cleaned
    report.masked += masked
    if any(reads_alike(final, k.text, SAME) for k in report.lessons):
        report.duplicate += 1
        return None
    return Lesson(final, group.topic, group.projects, group.ids, group.constraint)


def run(store: Store, *, min_projects: int = MIN_PROJECTS, max_lessons: int = MAX_LESSONS,
        deny: Iterable[str] = (), dry_run: bool = False, ask: notes.Ask | None = None) -> Report:
    """Distil the store's notes. A dry run counts the groups and calls no model."""
    rows = _candidates(store)
    worth, every, read = groups(store, min_projects=min_projects, rows=rows)
    report = Report(notes=read, candidates=sum(len(g.ids) for g in worth), groups=every, qualifying=len(worth))
    if dry_run:
        return report
    guard = denylist(store, deny, (f"{r['title']} {r['text']}" for r in rows))
    model = notes._ask(ask)
    for i, group in enumerate(worth):
        if len(report.lessons) >= max_lessons:
            report.beyond_cap = len(worth) - i
            break
        text = _lesson_of(group, guard, model, report)
        lesson = _keep(group, text, guard, report) if text else None
        if lesson is not None:
            report.lessons.append(lesson)
    return report


# --- the file ---------------------------------------------------------------------------------


def default_path(on: date) -> Path:
    return home() / "distill" / f"lessons-{on.isoformat()}.md"


def render(report: Report, on: date) -> str:
    """The Markdown the person reviews: each lesson, its topic, how many projects and notes back it
    (counts) and the note ids to look up here. No project, path or note text."""
    out = [HEADER, "", f"Written {on.isoformat()} by `locks notes distill`, for review. Nothing here is published "
           "and no role was changed; the ids are for `locks notes show` in the project they belong to.", ""]
    for n, lesson in enumerate(report.lessons, 1):
        out += [f"## L{n}", "", lesson.text, "",
                f"- topic: {lesson.topic}" + (" (a constraint)" if lesson.constraint else ""),
                f"- backed by: {lesson.projects} project(s), {len(lesson.ids)} note(s)",
                f"- note ids: {', '.join(f'#{i}' for i in lesson.ids)}", ""]
    out += ["---", "", counts_line(report), ""]
    return "\n".join(out)


def counts_line(report: Report) -> str:
    return (f"{len(report.lessons)} lesson(s) from {report.qualifying} group(s) of {report.candidates} note(s); "
            f"{report.dropped} dropped for holding a denied token, {report.too_long} too long, "
            f"{report.duplicate} repeated, {report.unanswered} the model left empty, {report.masked} masked")


def write(path: Path, text: str) -> Path:
    """Write the file, mode 0600. Never into a git checkout (a lesson is not a repository's), and
    never over a file this command did not write."""
    path = path.expanduser().absolute()
    near = path.parent
    while not near.exists():
        near = near.parent
    if repo.toplevel(near) is not None:
        raise ValueError(f"{path} is inside a git checkout: lessons are never written into a repository")
    if path.exists() and not path.read_text(encoding="utf-8", errors="replace").startswith(HEADER):
        raise ValueError(f"{path} exists and is not a distilled lessons file: pick another --out")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.chmod(path, 0o600)
    return path
