"""How much a change can hurt, read from its request, its kind and what it
changed: `passive`, `medium` or `high`, with the reasons.

High is any of: it touches data (a migration, a schema, a delete), security
(auth, secrets, crypto, permissions), money (payments, billing), a contract
others consume (an API spec, a protocol, a public interface), concurrency,
delivery (CI, deploy, infrastructure), or it changes code with no test changed
beside it, so nothing would catch a mistake. A tier is only ever raised: the
request sets where it starts, and each attempt's files can raise it, never
lower it. A change that cannot be read (no checkout) is high: not knowing is
not safe.

A reason must be true, so a word is read in its context: "checkout" in git's
sense (`git checkout`, "this checkout", "a read-only checkout", a checkout
path, a worktree) is no money; a design "token", a chart library "migrated" or
a label "truncated" is no security and no data, unless a word of the area's own
sense is near (`_SENSES`); "lock" in a dependency lockfile (`package-lock`, "lock file")
is no concurrency; a "schema" of a config or a linter (`$schema`, a JSON schema, eslint's) is
no data; "deploy" said not to change ("no deployment changes") or about a linter's config is no
delivery, unless the change touches deploy files; a word inside a path or an environment variable's
name is no word of the request, and "payment" as one name in a list of names (an event, an enum) is no
money until the change touches payment code. "Parallel" is never read away: a
request that only mentions tasks running beside each other is still treated as
concurrency, since a missed one skips the verifier and an extra one only costs
a check.

No model is asked. The tier decides one thing: whether a passing change is
checked again by an independent verifier before it counts.
"""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

TIERS = ("passive", "medium", "high")

_TEXT = (
    ("data", re.compile(r"\b(migrat\w*|schema|drop\s+(table|column)|backfill|delete\s+from|truncate|data ?loss|"
                        r"base de datos|database)\b", re.I)),
    ("security", re.compile(r"\b(auth(?:entic\w*|oriz\w*|oris\w*)?|login|password|secret|token|credential|"
                            r"crypt\w*|oauth|jwt|"
                            r"session cookie|csrf|xss|injection|vulnerab\w*|segurid\w*|contraseñ\w*|"
                            # Enforcement: the first four say it alone, the last three only beside
                            # their own sense (`_SENSES`).
                            r"bypass\w*|sandbox\w*|allow-?list\w*|allow list\w*|deny-?list\w*|"
                            r"permissions?|polic(?:y|ies)|guards?)\b", re.I)),
    ("money", re.compile(r"\b(payment\w*|billing|invoice\w*|checkout|refund\w*|pago\w*|factur\w*|cobro\w*)\b", re.I)),
    ("concurrency", re.compile(r"\b(race|deadlock|concurren\w*|thread\w*|mutex|lock(ing)?|async|parallel\w*)\b",
                               re.I)),
    ("contract", re.compile(r"\b(public api|breaking change|endpoint\w*|protocol|webhook\w*|api contract|"
                            r"openapi|graphql schema)\b", re.I)),
    ("delivery", re.compile(r"\b(deploy\w*|ci pipeline|github actions|dockerfile|kubernetes|terraform|"
                            r"release|infra\w*)\b", re.I)),
)
_PATHS = (
    ("money", ("**/*payment*", "**/*billing*", "**/*invoice*", "**/*refund*")),
    ("data", ("**/migrations/**", "**/migrate/**", "*.sql", "**/schema.*", "**/schema/**", "**/alembic/**",
              "**/prisma/schema.prisma")),
    ("security", ("**/auth/**", "**/*auth*.*", "**/*security*", "**/*crypto*", "**/*permission*", "**/.env*",
                  "**/*secret*")),
    ("contract", ("**/openapi*.*", "**/swagger*.*", "*.proto", "**/*.proto", "**/*.graphql", "**/api/**/*.d.ts")),
    ("delivery", (".github/workflows/*", "**/Dockerfile", "Dockerfile", "**/docker-compose*.yml", "*.tf",
                  "**/*.tf", "**/k8s/**", "**/helm/**", ".gitlab-ci.yml", "**/deploy/**")),
)
#: The areas a path can be in, read by `locks.cells` too.
PATH_AREAS = _PATHS
#: What follows "checkout" in a shop, and what a request about a shop says elsewhere.
_SHOP_NOUN = re.compile(r"\s+(?:totals?|pages?|flow|forms?|buttons?|carts?|prices?|amounts?|steps?|screens?|"
                        r"summary|process|fees?|tax(?:es)?|discounts?|coupons?|items?|lines?|api|endpoints?)\b", re.I)
_SHOP = re.compile(r"\b(carts?|baskets?|pric(?:e|es|ing)|stripe|paypal|currenc(?:y|ies)|tax(?:es)?|discounts?|coupons?|"
                   r"purchas\w*|shop\w*|e-?commerce|skus?|merchants?|shipping|pay|paid)\b", re.I)
_DETERMINER = re.compile(r"\b(?:the|this|that|your|their|its|our|my|own|a|an|each|every|same|person's)\s+$", re.I)
_BUILD = re.compile(r"\b(?:add|build|implement|create|design|redesign|ship)\s+(?:a|an|the)\s+$", re.I)
#: Three names or more in a list (`client_approval`, `payment`, `access`): labels, one of them a word.
_NAME = r"[`'\"]?[^\W\d]\w*[`'\"]?"
_NAMES = re.compile(rf"{_NAME}(?:\s*(?:,|\||/|\bor\b|\band\b)\s*{_NAME}){{2,}}", re.I)


def _line(text: str, found: re.Match[str]) -> str:
    start = text.rfind("\n", 0, found.start()) + 1
    end = text.find("\n", found.end())
    return text[start:end if end >= 0 else len(text)]


def _git_checkout(text: str, found: re.Match[str]) -> bool:
    """Whether "checkout" is git's: `git checkout`, a path, a worktree, "this checkout" with no shop near it."""
    before, after = text[max(0, found.start() - 60):found.start()], text[found.end():found.end() + 40]
    if re.search(r"\bgit\s+$", before, re.I) or re.search(r"\bworktrees?\s+$", before, re.I):
        return True
    if before.endswith(("/", "\\")) or after.startswith(("/", "\\")):
        return True
    if re.match(r"(?:'s)?\s+(?:paths?|dir|directory|folders?|root)\b", after, re.I):
        return True
    if re.search(r"\b(?:read-only|local|clean|fresh|separate|sibling|second|other)\s+$", before, re.I) \
            and not _SHOP_NOUN.match(after):
        return True
    return bool(_DETERMINER.search(before)) and not _BUILD.search(before) and not _SHOP_NOUN.match(after) \
        and not _SHOP.search(text)


def _a_name(text: str, found: re.Match[str]) -> bool:
    """A word used as a label: one of a list of names, or quoted before "event"."""
    line, start = _line(text, found), found.start() - (text.rfind("\n", 0, found.start()) + 1)
    quoted = found.start() > 0 and text[found.start() - 1] in "`'\""
    if quoted and re.match(r"[`'\"]\s+events?\b", text[found.end():]):
        return True
    return any(m.start() <= start < m.end() and ("_" in m.group(0) or "`" in m.group(0))
               for m in _NAMES.finditer(line))


#: Words read in another sense when the words around them say so, and none of the
#: area's own: (area, the word's start, its other sense, its own sense nearby).
_ANYWHERE = re.compile(r"")
_SENSES = (
    ("security", "token",
     re.compile(r"\b(design|css|colou?rs?|themes?|styles?|styling|palettes?|tailwind|typograph\w*|spacing|"
                r"radius|shadows?|fonts?)\b|--[a-z]", re.I),
     re.compile(r"\b(auth\w*|sessions?|jwt|bearer|api|api[ -]?keys?|leak\w*|expir\w*|revok\w*|rotat\w*|"
                r"secrets?|oauth|login|refresh|access|csrf|"
                r"credentials?|passwords?|sign(?:ed|ing)?)\b", re.I)),
    ("data", "migrat",
     re.compile(r"\b(charts?|components?|svg|librar(?:y|ies)|frameworks?|echarts|d3|css|styles?|ui|views?|"
                r"islands?|react|preact|vue|svelte|widgets?|icons?|pages?|routes?|templates?|apps?)\b", re.I),
     re.compile(r"\b(databases?|schemas?|tables?|columns?|rows?|records?|sql|backfill\w*|postgres\w*|mysql|"
                r"sqlite|prisma|alembic|tenants?|users? data|data model)\b", re.I)),
    ("data", "schema",
     re.compile(r"\$schema|\b(json[ -]?schemas?|eslint\w*|lint\w*|config\w*|tsconfig|prettier|biome|ajv|zod|yaml|"
                r"settings|validat\w*|editor|vs ?code|intellisense)\b", re.I),
     re.compile(r"\b(databases?|tables?|columns?|rows?|records?|sql|backfill\w*|postgres\w*|mysql|sqlite|prisma|"
                r"alembic|migrat\w*|indexes|indices|foreign keys?|data model|tenants?)\b", re.I)),
    ("delivery", "deploy",
     re.compile(r"\b(eslint\w*|lint\w*|prettier|biome|formatt\w*|typecheck\w*|tsconfig|editorconfig|"
                r"code style|style guide)\b", re.I),
     re.compile(r"\b(pipelines?|ci|cd|docker\w*|kubernetes|k8s|helm|terraform|infra\w*|rollouts?|rollbacks?|"
                r"github actions|workflows?|render\.yaml|vercel|netlify|heroku|fly\.io|servers?|hosting)\b",
                re.I)),
    # Words of enforcement that are security only beside another: "permission to merge",
    # "the retry policy" and "a guard clause" are none. The other sense is anywhere.
    ("security", "permission", _ANYWHERE,
     re.compile(r"\b(grant\w*|refus\w*|den(?:y|ies|ied|ying)|polic(?:y|ies))\b", re.I)),
    ("security", "polic", _ANYWHERE,
     re.compile(r"\b(enforc\w*|guard\w*|refus\w*|bypass\w*)\b", re.I)),
    ("security", "guard", _ANYWHERE,
     re.compile(r"\b(polic(?:y|ies)|refus\w*|bypass\w*)\b", re.I)),
    ("data", "truncat",
     re.compile(r"\b(text|labels?|ellipsis|strings?|titles?|names?|characters?|chars|lines?|words?|axis|"
                r"captions?|overflow)\b", re.I),
     re.compile(r"\b(tables?|databases?|sql|rows|records|logs?|history|data)\b", re.I)),
)
#: How far around a word its sense is read.
_SENSE_WINDOW = 80
#: What is never a word of the request's own: a path, an environment variable's name.
_UNREAD = re.compile(r"(?:~|\.{1,2})?/[\w.\-/]+|\b[\w.-]+(?:/[\w.-]+)+\.\w+\b|\b[\w.-]+(?:/[\w.-]+){2,}"
                     r"|\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")


#: A harness tag copied into a request (`<artifact-content-authored-by-others/>`): never the person's words.
_HARNESS_TAG = re.compile(r"</?[a-z]+(?:-[a-z]+)+/?>", re.I)


def _masked(text: str) -> str:
    """The text with paths, environment variable names and harness tags blanked, positions kept: a
    word inside `MECHA_TEST_TRUNCATE` or `src/migrations/x.ts` is no word of the request."""
    text = _HARNESS_TAG.sub(lambda m: " " * len(m.group(0)), text)
    return _UNREAD.sub(lambda m: " " * len(m.group(0)), text)


def _other_sense(area: str, text: str, found: re.Match[str]) -> bool:
    word = found.group(0).lower()
    for sense_area, start, other, own in _SENSES:
        if sense_area == area and word.startswith(start):
            near = text[max(0, found.start() - _SENSE_WINDOW):found.end() + _SENSE_WINDOW]
            return bool(other.search(near)) and not own.search(near)
    return False


#: "lock" as a dependency lockfile: `package-lock`, `yarn.lock`, "lock file", "lock-file".
_LOCKFILE_BEFORE = re.compile(r"(?:\b(?:package|pnpm|npm|yarn|bun|deno|cargo|poetry|composer|gemfile|pipfile|uv)"
                              r"[-.]|\.)$", re.I)
_LOCKFILE_AFTER = re.compile(r"[ -]?files?\b", re.I)
#: A word said not to change: "no deployment changes", "without deploying", "sin deploy".
_NEGATED = re.compile(r"\b(?:no|not|don.?t|without|never|nor|zero|sin|ni|nada de)\s+(?:\w+\s+){0,2}$", re.I)


#: A line that opens by saying what is not asked: "No public API renames", "Never touch x".
_NO_LINE = re.compile(r"^[\s>*\-\u2022\d.)]*(?:no|not|never|without|don.?t|sin|ni)\b((?:\s+\S+){0,3}?)\s*$", re.I)
_BULLET = re.compile(r"^\s*(?:[>*\-\u2022]|\d+[.)])\s")
_OUT_OF_SCOPE = re.compile(r"out of scope", re.I)
#: A sentence or clause break: what follows is a new statement.
_BREAK = re.compile(r"[.;!?]|\b(?:but|pero|and then|then)\b", re.I)
#: The coordination sentence a wave brief carries: "other agents are editing other files concurrently".
_COORDINATION = re.compile(r"\bother\s+(?:agents?|workers?|tasks?|sessions?)\b", re.I)


def _said_not_asked(text: str, found: re.Match[str]) -> bool:
    """Whether the word is part of a "No …" phrase (within its first words, before any break) or a
    list item / clause under "Out of scope". Anything else on such a line stays the request's."""
    start = text.rfind("\n", 0, found.start()) + 1
    line = _line(text, found)
    lead = text[start:found.start()]
    if _NO_LINE.match(lead + " " + found.group(0)) and not _BREAK.search(lead):
        return True
    if _OUT_OF_SCOPE.search(lead):
        return not _BREAK.search(lead[_OUT_OF_SCOPE.search(lead).end():])
    if not _BULLET.match(line):
        return False
    for earlier in reversed(text[:start].split("\n")[:-1]):
        if not earlier.strip():
            return False
        if _OUT_OF_SCOPE.search(earlier):
            return True
        if not _BULLET.match(earlier):
            return False
    return False


def _lockfile(text: str, found: re.Match[str]) -> bool:
    before, after = text[max(0, found.start() - 12):found.start()], text[found.end():found.end() + 8]
    return bool(_LOCKFILE_BEFORE.search(before) or _LOCKFILE_AFTER.match(after))


def _own_sense(area: str, text: str, found: re.Match[str]) -> bool:
    word = found.group(0).lower()
    near = text[max(0, found.start() - _SENSE_WINDOW):found.end() + _SENSE_WINDOW]
    return any(sense_area == area and word.startswith(start) and own.search(near)
               for sense_area, start, _, own in _SENSES)


def _not_meant(area: str, text: str, found: re.Match[str]) -> bool:
    """Whether the word found is used in another sense than the one its area is about."""
    word = found.group(0).lower()
    if _other_sense(area, text, found) or _said_not_asked(text, found):
        return True
    if area == "concurrency" and word.startswith("concurren"):
        # A brief's own coordination sentence, not a request about concurrency.
        sentence = re.split(r"[.;!?\n]", text[max(0, found.start() - 80):found.start()])[-1]
        return bool(_COORDINATION.search(sentence))
    if area == "concurrency" and word == "lock":
        return _lockfile(text, found)
    if area == "delivery" and word.startswith("deploy"):
        # Said not to change, and no word of delivery's own near it: context, not the change.
        return bool(_NEGATED.search(text[max(0, found.start() - 40):found.start()])) \
            and not _own_sense(area, text, found)
    if area == "money" and word == "checkout":
        return _git_checkout(text, found)
    if area == "money":
        return _a_name(text, found)
    # "parallel" always counts: a request about tasks running beside each other is read
    # as concurrency too, because a missed one skips the verifier and an extra one only
    # costs a check.
    return False


#: Kinds whose work touches nothing a person ships: no verifier.
_PASSIVE_KINDS = frozenset({"chat", "explore", "docs", "plan", "classify"})
_HIGH_KINDS = frozenset({"review-critical", "frontier"})
_DOCS = frozenset({".md", ".rst", ".txt", ".adoc"})
_TEST = re.compile(r"(^|/)(tests?|spec|__tests__)(/|$)|(_test|\.test|\.spec|_spec)\.[a-z]+$|(^|/)test_[^/]+$")
_CODE = frozenset({".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".kt", ".cs", ".rb", ".php",
                   ".swift", ".lua", ".c", ".cc", ".cpp", ".h", ".hpp", ".sh", ".sql", ".vue", ".svelte"})


@dataclass
class Risk:
    tier: str = "passive"
    reasons: list[str] = field(default_factory=list)
    #: The reasons no passing check can answer (`firm`): change nothing could catch, a rendering only
    #: the independent check does, a kind that asks for it. The rest are the request's and the paths'
    #: words, a heuristic; a check that failed before the work and passes after it answers those
    #: (`needs_verifier`). Kept in the process only: what the events keep is the tier and the reasons.
    firm: list[str] = field(default_factory=list)
    #: What the changed files held, read by `of_change`: code that is not a test and not only comments (a
    #: cheap cell's medium change is read by the independent check only then, `verifier_rule`).
    code: bool = False
    #: The tier and reasons a documentation-only change replaced (`of_change`), put back when a later attempt's
    #: files are not documentation only. Kept in the process only.
    before: tuple[str, list[str], list[str]] | None = None

    def raise_to(self, tier: str, reason: str, *, firm: bool = False) -> None:
        if TIERS.index(tier) > TIERS.index(self.tier):
            self.tier = tier
        if reason not in self.reasons:
            self.reasons.append(reason)
        if firm and reason not in self.firm:
            self.firm.append(reason)

    def data(self) -> dict[str, object]:
        return {"tier": self.tier, "reasons": list(self.reasons)}


def of_request(text: str, kind: str) -> Risk:
    """Where a task's risk starts, from its words and its kind."""
    risk = Risk("passive" if kind in _PASSIVE_KINDS else "medium")
    if kind in _HIGH_KINDS:
        risk.raise_to("high", f"a {kind} task", firm=True)
    read = _masked(text)
    for area, pattern in _TEXT:
        found = next((m for m in pattern.finditer(read) if not _not_meant(area, read, m)), None)
        if found and kind not in _PASSIVE_KINDS:
            risk.raise_to("high", f"the request is about {area} ({found.group(0).strip()!r})")
    return risk


#: The reason `of_request` gives for an area, read back by `areas`.
_ABOUT = re.compile(r"^the request is about (\w+) \((['\"])(.*)\2\)$")


def areas(risk: Risk) -> list[tuple[str, str]]:
    """The areas the request is about, each with the word that showed it: what a task's
    size counts (`locks.points`)."""
    return [(m.group(1), m.group(3)) for m in map(_ABOUT.match, risk.reasons) if m]


def path_matches(path: str, patterns: Iterable[str]) -> bool:
    name = PurePosixPath(path).name
    return any(fnmatch.fnmatch(path, p) or fnmatch.fnmatch(name, p) for p in patterns)


_matches = path_matches


#: Code files one change touches past which it is read as broad, whatever else it is: a change of 86
#: files that removed a feature passed as medium with no independent check (#3281 of a field report).
WIDE_FILES = 40


#: Files a test search reads, and how much of each: the search is bounded, a big repository is read in part
#: and a code file it did not find a test for is read as untested (fail toward checking).
TESTS_READ = 3000
TEST_BYTES = 200_000
#: Folders no test lives in.
_SKIP_DIRS = frozenset({".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "target", ".tox",
                        ".mypy_cache", ".pytest_cache", "vendor", ".next"})
#: The stems of a file too common to name a module on their own (`index`, `utils`): found only with their folder.
_GENERIC = frozenset({"index", "main", "app", "utils", "util", "init", "__init__", "mod", "lib", "common", "helpers",
                      "types", "config", "setup", "base", "core", "api", "models", "views", "test", "tests"})
_TEST_AFFIX = re.compile(r"^(?:test_|tests_)|(?:_test|_tests|\.test|\.spec|_spec)$")
_CODE_EXT = r"(?:\.(?:js|jsx|ts|tsx|mjs|cjs|vue|svelte|py|rb|php|go|rs))?"


def _test_listing(root: Path) -> list[str]:
    """The test files of the repository `root` is in, as POSIX paths from its top: git's own list (tracked and
    not ignored), else a walk."""
    try:
        done = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others",
                               "--exclude-standard", "--full-name"],
                              capture_output=True, text=True, timeout=20, check=False)
        found = [p for p in done.stdout.split("\0") if p] if done.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        found = []
    if not found:
        for folder, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
            found += [(Path(folder) / n).relative_to(root).as_posix() for n in names]
    return [p for p in found if _TEST.search(p) and PurePosixPath(p).suffix.lower() in _CODE]


def _top(root: Path) -> Path:
    try:
        done = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"], capture_output=True,
                              text=True, timeout=20, check=False)
        return Path(done.stdout.strip()) if done.returncode == 0 and done.stdout.strip() else root
    except (OSError, subprocess.SubprocessError):
        return root


def _unit(path: str) -> tuple[str, str, str]:
    """(the name a test says it by, its folder's name, the path without its extension): `calc/pricing.py` is
    ("pricing", "calc", "calc/pricing"); a package's entry file (`index.ts`, `__init__.py`, `mod.rs`) is its
    folder's."""
    p = PurePosixPath(path)
    stem = p.stem
    if stem in ("index", "__init__", "mod") and p.parent.name:
        return p.parent.name, p.parent.parent.name, p.parent.as_posix()
    return stem, p.parent.name, p.with_suffix("").as_posix()


def _references(code: str) -> re.Pattern[str]:
    """What in a test's text names the code file `code`: its path or dotted module (its folders from any
    depth), an import line that names it, a quoted module specifier that ends in it. A name common to many
    files (`utils`, `index`) counts only beside its folder."""
    name, folder, bare = _unit(code)
    parts = bare.split("/")
    tails = ["/".join(parts[i:]) for i in range(len(parts)) if len(parts) - i >= 2]
    slashed = [re.escape(t) for t in tails]
    dotted = [re.escape(t.replace("/", ".")) for t in tails]
    n, f = re.escape(name), re.escape(folder)
    pieces = [rf"(?<![\w./-])(?:{'|'.join(slashed)})\b" if slashed else "",
              rf"(?<![\w])(?:{'|'.join(dotted)})\b" if dotted else ""]
    if name in _GENERIC and folder:
        pieces.append(rf"^\s*from\s+[\w.]*\b{f}\s+import\s+[^\n]*\b{n}\b")
    else:
        pieces += [rf"^\s*(?:from|import|use|using|require|include|#include)\b[^\n]*\b{n}\b",
                   rf"""['"](?:[^'"\n]*/)?{n}{_CODE_EXT}['"]"""]
    found = [p for p in pieces if p]
    return re.compile("|".join(found) if found else r"(?!)", re.M)


def covering(root: Path, code: Sequence[str]) -> dict[str, str]:
    """Each code file with the first test of the repository that covers it: a test file named for it
    (`test_pricing.py`, `pricing_test.go`, `pricing.test.ts`, `pricing.spec.ts`) or whose text imports or
    names its path or module. A file with none is left out. Read from `root`'s checkout, at most
    `TESTS_READ` test files of `TEST_BYTES` each."""
    top = _top(root)
    tests = sorted(_test_listing(root))[:TESTS_READ]
    names: dict[str, str] = {}
    for t in tests:
        names.setdefault(_TEST_AFFIX.sub("", PurePosixPath(t).stem.lower()), t)
    texts: dict[str, str] = {}

    def text_of(t: str) -> str:
        if t not in texts:
            try:
                with open(top / t, encoding="utf-8", errors="replace") as fh:
                    texts[t] = fh.read(TEST_BYTES)
            except OSError:
                texts[t] = ""
        return texts[t]

    found: dict[str, str] = {}
    for c in code:
        name, folder = _unit(c)[0].lower(), _unit(c)[1]
        if not (name in _GENERIC and folder) and name in names:
            found[c] = names[name]
            continue
        seen = _references(c)
        hit = next((t for t in tests if seen.search(text_of(t))), None)
        if hit is not None:
            found[c] = hit
    return found


#: What a documentation-only change is said to be, whether it is prose files or only comments in code files: the
#: one reason, wherever it is read.
DOCS_ONLY = "it changed documentation only (prose files, or comments and docstrings in code): no behaviour changed"

#: The comment markers of a line of source, by extension: a diff whose every changed line is blank or starts with
#: one is comments only. A trailing comment after code is code, and a block comment's inner line without `*` is
#: not told from code here (`_comment_only_lines` says no): cheaply decidable only.
_LINE_COMMENTS = {
    **dict.fromkeys((".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".kt", ".cs", ".swift", ".c", ".cc",
                     ".cpp", ".h", ".hpp", ".vue", ".svelte", ".php"), ("//", "/*", "*", "*/")),
    **dict.fromkeys((".rb", ".sh"), ("#",)), ".lua": ("--",), ".sql": ("--",), ".py": ("#",),
}


def _git_out(root: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=20,
                              check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _without_docstrings(source: str) -> str | None:
    """The Python AST of `source` with every docstring removed, as a string; None when it does not parse."""
    import ast

    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                node.body = body[1:] or [ast.Pass()]
    return ast.dump(tree, annotate_fields=False, include_attributes=False)


def _comment_only_lines(root: Path, base: str, path: str, markers: tuple[str, ...]) -> bool:
    diff = _git_out(root, "diff", "-U0", "--no-color", base, "--", path)
    if not diff:
        return False
    lines = [ln[1:].strip() for ln in diff.splitlines()
             if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
    return bool(lines) and all(not ln or ln.startswith(markers) for ln in lines)


def comments_only(root: Path, base: str, path: str) -> bool:
    """Whether the change to a code file since `base` touches only comments and docstrings: for Python, its AST
    without docstrings equals the base's; for the languages of `_LINE_COMMENTS`, every changed line of the diff
    is blank or a comment line. False when it cannot be told (a new or deleted file, an unreadable one, another
    language): fail toward checking."""
    suffix = PurePosixPath(path).suffix.lower()
    if suffix == ".py":
        old = _git_out(root, "show", f"{base}:{path}")
        try:
            new = (root / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return False
        before, after = (_without_docstrings(old) if old is not None else None), _without_docstrings(new)
        return before is not None and before == after
    markers = _LINE_COMMENTS.get(suffix)
    return markers is not None and _comment_only_lines(root, base, path, markers)


def documentation_only(changed: Sequence[str], root: Path | None, base: str | None) -> bool:
    """Whether every changed file is prose (`_DOCS`) or a code file whose change is comments and docstrings only
    (`comments_only`, which needs the checkout and the base the work started from)."""
    if not changed:
        return False
    for path in changed:
        suffix = PurePosixPath(path).suffix.lower()
        if suffix in _DOCS:
            continue
        if suffix not in _CODE or root is None or not base or not comments_only(root, base, path):
            return False
    return True


def of_change(risk: Risk, changed: Sequence[str] | None, root: Path | None = None,
              base: str | None = None) -> Risk:
    """The tier raised by what an attempt changed. None means it could not be read. Code changed with no
    test changed beside it is high only when no test of the repository covers it (`covering`, read from
    `root`); a change every file of which a test already references is medium. With no `root` a test must
    be among the changed files. A change that is documentation only (`documentation_only`: prose, or comments
    and docstrings in code, compared with `base`) is passive with the one reason `DOCS_ONLY`, unless a reason
    no check answers (`Risk.firm`) stands: the one place a tier is lowered, and put back when a later
    attempt's files are not documentation only."""
    if risk.before is not None:
        risk.tier, risk.reasons, risk.firm = risk.before[0], list(risk.before[1]), list(risk.before[2])
        risk.before = None
    risk.code = False
    if changed is None:
        risk.raise_to("high", "what changed could not be read", firm=True)
        return risk
    if not risk.firm and documentation_only(changed, root, base):
        risk.before = (risk.tier, list(risk.reasons), list(risk.firm))
        risk.tier, risk.reasons = "passive", [DOCS_ONLY]
        return risk
    for area, patterns in _PATHS:
        hit = next((p for p in changed if _matches(p, patterns)), None)
        if hit:
            risk.raise_to("high", f"it changed {area} ({hit})")
    code = [p for p in changed if PurePosixPath(p).suffix.lower() in _CODE and not _TEST.search(p)]
    tests = [p for p in changed if _TEST.search(p)]
    risk.code = bool(code)
    if code and not tests:
        covered = covering(root, code) if root is not None else {}
        bare = [p for p in code if p not in covered]
        if root is None:
            risk.raise_to("high", f"it changed code ({code[0]}{' and more' if len(code) > 1 else ''}) "
                                  "and no test beside it", firm=True)
        elif bare:
            risk.raise_to("high", f"it changed code ({bare[0]}{' and more' if len(bare) > 1 else ''}) that no "
                                  "test in the repository references", firm=True)
        else:
            by = sorted(set(covered.values()))
            risk.raise_to("medium", f"it changed code that tests already in the repository cover "
                                    f"({', '.join(by[:3])}{' and more' if len(by) > 3 else ''})")
    elif code:
        risk.raise_to("medium", "it changed code and its tests")
    if len(code) >= WIDE_FILES:
        risk.raise_to("high", f"it changed {len(code)} files of code, a broad change", firm=True)
    return risk


def needs_verifier(risk: Risk, *, cheap: bool, proven: bool = False, ahead: bool = False) -> bool:
    """Whether a passing change is read again by the independent check. High: yes, unless `proven` (locks' own
    check failed before the work and passes after it) and the tier is the heuristic's alone (no `Risk.firm`
    reason: changed code no test covers, a change that could not be read, a broad one, rendered UI, a spec no
    code names, a kind that asks). Medium: only when a cheap cell made it, `proven` does not answer it
    (the check did not prove the fix) and the change is code (`Risk.code`, not a test or documentation).
    `ahead`: asked before locks' check has run, when nothing is proven yet: a cheap cell's medium change
    never starts one beside it. Passive: never."""
    return verifier_rule(risk, cheap=cheap, proven=proven, ahead=ahead)[0]


def verifier_rule(risk: Risk, *, cheap: bool, proven: bool = False, ahead: bool = False) -> tuple[bool, str]:
    """`needs_verifier`'s answer and the rule that gave it, in the words the run prints when it runs or skips
    the independent check."""
    if risk.tier == "high":
        if proven and not risk.firm:
            return False, ("risk high from the request's words and paths alone, and locks' check failed at the "
                           "base and passes now: that proof stands in for it")
        return True, "risk high: its independent check always runs"
    if risk.tier == "medium":
        if not cheap:
            return False, "risk medium on a cell above the cheap ones: locks' check stands for the pass"
        if not risk.code:
            return False, "risk medium on a cheap cell, but the change is not code (tests, config, docs)"
        if proven:
            return False, ("risk medium on a cheap cell, but locks' check failed at the base and passes now: it "
                           "proved the fix")
        if ahead:
            return False, "risk medium on a cheap cell: asked only once locks' check has said whether it proved the fix"
        return True, ("risk medium on a cheap cell: its change is code and locks' check did not prove the fix, "
                      "so it is read")
    return False, "risk passive: nothing that runs changed, so nothing is read"
