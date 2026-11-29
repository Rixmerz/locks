"""What was asked, kept as asked: a request's items as numbered criteria.

A request that lists what it wants (bullets, numbered lines) becomes criteria
`S1..Sn`, each the person's own words, verbatim. Every worker and every check
reads the same words: a paraphrase loses the detail that decides a check. A
worker that claims a pass says, criterion by criterion, whether each is met
and what shows it; a pass that leaves one out, or says one is not met, is not
a pass.

A request in prose has no criteria: splitting sentences would invent
structure the person did not write. Items the request itself puts out of scope
— listed under a line like "Part B (do not touch):" or "Fuera de alcance:", or
marked so on their own line — are no criteria: a pass is never asked to meet
what the person said not to do. The brief names them as left out. Items listed
under a header that says they are evidence (an observed symptom, reproduction
steps, context, background, logs) are no criteria either: a fix that meets the
task does not "meet" a step that reproduces the bug. The brief carries them as
context. An indented line under an item continues that item.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from locks.text import fold

_ITEM = re.compile(r"^\s*(?:[-*•]|\d{1,3}[.)]|\[[ xX]\])\s+(?P<text>\S.*)$")
#: Words that put what follows out of this task's scope.
_OUT_OF_SCOPE = re.compile(
    r"\b(no (?:toques|tocar|modifiques|cambies|implementes|hagas)|fuera de(?:l)? alcance|out of scope|"
    r"do not (?:touch|implement|change|do)|don'?t (?:touch|implement|change|do)|not (?:part of|in scope)|"
    r"no (?:es|forma) parte|para (?:despu[eé]s|m[aá]s adelante)|en otra tarea|in another task|"
    r"next (?:task|phase))\b", re.IGNORECASE)
#: On an item of its own, only words about scope: "- do not touch the header" is a
#: requirement to keep, not an item out of the task.
_ITEM_OUT_OF_SCOPE = re.compile(
    r"\b(fuera de(?:l)? alcance|out of scope|not (?:part of|in scope)|no (?:es|forma) parte|"
    r"para (?:despu[eé]s|m[aá]s adelante)|en otra tarea|in another task|next (?:task|phase))\b", re.IGNORECASE)
#: A header (accents folded, as `text.fold` has them) that says what lists under it is what the person
#: saw or where the work happens, not what to do: it opens the line and the line is short, so "Reproduce
#: and fix these:" stays a list of tasks.
_EVIDENCE = re.compile(
    r"^(?:the |some |my |our |mis |las |los |el |la )?(?:observed|observations?|symptoms?|reproduction|repro steps|"
    r"(?:steps|how) to reproduce|evidence|context|background|logs?|stack ?traces?|what (?:i|we) (?:saw|observed|found)|"
    r"actual behou?r|current behou?r|environment|observad[oa]s?|observacion(?:es)?|sintomas?|reproduccion|"
    r"pasos (?:para|de) reproduc\w+|evidencia|contexto|antecedentes|registros?|entorno|"
    r"lo que (?:vi|observe|encontre))\b", re.IGNORECASE)
_HEADER_WORDS = 7
#: A header (folded) that says what lists under it is what the task asks for: the request's own tasks or its
#: acceptance. Its items are criteria even when there is one (`items`); in free prose one bullet is not a list.
_TASKS = re.compile(
    r"^(?:the |my |our |these |mis |las |los |el |la )?(?:tasks?|acceptance(?: criteria)?|criteria|requirements?|"
    r"deliverables?|to ?do|goals?|objectives?|tareas?|criterios(?: de aceptacion)?|aceptacion|requisitos|"
    r"entregables?|objetivos?)$", re.IGNORECASE)
#: An out-of-scope line that carries its items on the same line, not bulleted: "Out of scope: total()".
_INLINE_OUT = re.compile(r"^\s*(?:out of scope|fuera de(?:l)? alcance)\s*:\s*(?P<rest>\S.*)$", re.IGNORECASE)


def _is_tasks(line: str) -> bool:
    """A header line ending in ":" that names what the request asks for (`_TASKS`): "Tasks:", "Acceptance:"."""
    head = fold(line.strip().lstrip("#*_ ").rstrip(":*_ "))
    return line.rstrip().rstrip("*_").endswith(":") and len(head.split()) <= _HEADER_WORDS and bool(
        _TASKS.match(head))


def _is_evidence(line: str) -> bool:
    """A header line ending in ":" whose own words mark what it lists as evidence, reproduction, context or
    background (English and Spanish, as `classify` reads what people type)."""
    head = fold(line.strip().lstrip("#*_ ").rstrip(":*_ "))
    return line.rstrip().rstrip("*_").endswith(":") and len(head.split()) <= _HEADER_WORDS and bool(
        _EVIDENCE.match(head))


def _split(text: str) -> tuple[list[str], list[str], list[str]]:
    return _parse(text)[:3]


def _parse(text: str) -> tuple[list[str], list[str], list[str], bool]:
    """(in scope, out of scope, context, declared): the listed items; the ones under a line that puts them out of
    scope (a line ending in ':') or marked so themselves set apart; the ones under a header that marks them
    as evidence, reproduction or background. An indented line right under an item continues it. A quoted
    line (it starts with `>`) is context a step was handed, never the step's own words: it is no item and
    no header. `declared` says an in-scope item stands under a header that names what is asked (`_TASKS`), which
    makes even one of them a criterion; an `Out of scope: x` line (not bulleted) puts x out of scope."""
    kept, left, context = [], [], []
    declared = False
    mode = ""  # "" | "out" | "context" | "tasks": what the items under the last header are
    open_item: tuple[list[str], int] | None = None  # the list and index of the item a continuation joins
    for line in text.splitlines():
        if line.lstrip().startswith(">"):
            continue
        match = _ITEM.match(line)
        if match is None:
            if not line.strip():
                open_item = None
            elif open_item is not None and line[:1].isspace():
                target, at = open_item
                target[at] = f"{target[at]} {line.strip()}"
            elif (inline := _INLINE_OUT.match(line)) is not None:
                left.append(inline.group("rest").strip())
                open_item = (left, len(left) - 1)
            else:
                open_item = None
                mode = "out" if line.rstrip().endswith(":") and _OUT_OF_SCOPE.search(line) else \
                    "context" if _is_evidence(line) else "tasks" if _is_tasks(line) else ""
            continue
        item = match.group("text").strip()
        target = left if mode == "out" or _ITEM_OUT_OF_SCOPE.search(item) else context if mode == "context" else kept
        declared = declared or (target is kept and mode == "tasks")
        target.append(item)
        open_item = (target, len(target) - 1)
    return kept, left, context, declared


def items(text: str) -> list[str]:
    """The request's listed items in scope, verbatim, when it lists two or more, or one under a header that
    names what is asked ("Tasks:", "Acceptance:"): in free prose one bullet is incidental, under such a header
    it is the whole request."""
    found, _, _, declared = _parse(text)
    return found if len(found) >= 2 or (found and declared) else []


def left_out(text: str) -> list[str]:
    """The listed items the request itself puts out of scope."""
    return _split(text)[1]


def context(text: str) -> list[str]:
    """The listed items the request gives as evidence, reproduction or background: no criteria."""
    return _split(text)[2]


def ids(text: str) -> tuple[str, ...]:
    return tuple(f"S{i}" for i, _ in enumerate(items(text), 1))


#: A header that opens a section of a dispatched task: `Observed:`, `Tasks:`, `Out of scope:`, `Check:`.
_HEADER = re.compile(r"^[A-Z][^:\n]{0,30}:(?:\s|$)")
_OBSERVED = re.compile(r"^\s*(?:[-*#]+\s*)?\**observed\**\s*:\**\s*(?P<rest>.*)$", re.IGNORECASE)
#: What an observed line can point at: a command or snippet in backticks, a path or a file name (with its
#: line), a quoted output, a line quoted whole (`>`) or a shell prompt.
_SOURCE = re.compile(
    r"`[^`\n]+`|(?:^|[\s(\[=])~?[\w.@-]*/[\w.@/-]+|"
    r"\b[\w-]+\.(?:py|js|jsx|ts|tsx|mjs|md|json|ya?ml|toml|go|rs|rb|php|java|kt|cs|c|h|cpp|sh|txt|log|html|css|sql|"
    r"cfg|ini|lock)\b|\"[^\"\n]{3,}\"|\u201c[^\u201d\n]{3,}\u201d|^\s*(?:>|\$ )")
UNVERIFIED = "unverified note from the dispatcher"


def observed(text: str) -> list[str]:
    """The lines under the request's `Observed:` header, verbatim: its inline text, then each item or line
    up to the next header or the end."""
    lines: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.lstrip().startswith(">"):
            continue
        if (head := _OBSERVED.match(line)) is not None:
            inside = True
            if head.group("rest").strip():
                lines.append(head.group("rest").strip())
            continue
        if not inside:
            continue
        if not line.strip():
            continue
        if not line[:1].isspace() and not _ITEM.match(line) and _HEADER.match(line):
            inside = False
            continue
        item = _ITEM.match(line)
        lines.append(item.group("text").strip() if item else line.strip())
    return lines


def unverified(text: str) -> list[str]:
    """The `Observed:` lines that name no source (a path, a command in backticks, an output quote): kept as
    the dispatcher wrote them, and marked in the brief, since nobody here saw what they say."""
    return [line for line in observed(text) if not _SOURCE.search(line)]


def unverified_section(text: str) -> str:
    """The brief's marking of the `Observed:` lines with no source ("" when every one has one)."""
    lines = unverified(text)
    if not lines:
        return ""
    return (f"Marked as {UNVERIFIED}s: these lines of the request's `Observed:` name no file, command or output "
            "as their source, so nobody saw what they say. They are a lead to check, never a finding, a cause "
            "or a technique to follow:\n" + "\n".join(f"- {line}  [{UNVERIFIED}]" for line in lines))


def sections(text: str) -> tuple[str, str, str]:
    """The request's listed parts as brief sections: (what it gives as context, its criteria, what it puts
    out of scope), each "" when the request lists none. A brief orders them as the person reads a task:
    what was seen first, then what to meet, then what to leave alone."""
    found = items(text)
    outside = left_out(text)
    given = context(text)
    said = ""
    if given:
        said = ("What the request gives as context (evidence, reproduction, background), in its words: "
                "use it, it is no criterion and `criteria` does not answer it:\n"
                + "\n".join(f"- {item}" for item in given))
    wanted = ""
    if found:
        lines = "\n".join(f"S{i}: {item}" for i, item in enumerate(found, 1))
        wanted = ("The request's criteria, in the person's words. Check each one; a pass says for every one "
                  "whether it is met and what shows it, in `criteria`. Before you build to a number or a state one "
                  "names (a count of passing tests, a file), run its command once, or look, to see what is true "
                  "now: one the repository contradicts is reported as a mismatch, never met by adding "
                  "work:\n" + lines)
    left = ""
    if outside:
        left = ("Out of scope, as the request says: do not do these, and they are no criteria of yours:\n"
                + "\n".join(f"- {item}" for item in outside))
    return said, wanted, left


def brief(text: str) -> str:
    """The criteria, what is out of scope and the given context in one block ("" when the request lists
    none): for a check, which reads them together. A worker's brief takes `sections` apart."""
    said, wanted, left = sections(text)
    return "\n\n".join(p for p in (wanted, left, said) if p)


def read(block: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    """The criteria a result block reports: id, met, evidence; strings and booleans only."""
    raw = block.get("criteria")
    if not isinstance(raw, list):
        return ()
    out = []
    for c in raw:
        if isinstance(c, dict) and isinstance(c.get("id"), str) and isinstance(c.get("met"), bool):
            out.append({"id": c["id"].strip().upper(), "met": c["met"],
                        "evidence": str(c.get("evidence") or "")[:500]})
    return tuple(out)


def unmet(expected: Sequence[str], reported: Sequence[Mapping[str, Any]]) -> tuple[list[str], list[str]]:
    """The criteria a pass leaves out, and the ones it says are not met."""
    said = {c["id"]: c["met"] for c in reported}
    return [i for i in expected if i not in said], [i for i in expected if said.get(i) is False]
