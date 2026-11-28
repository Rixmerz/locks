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


def _is_evidence(line: str) -> bool:
    """A header line ending in ":" whose own words mark what it lists as evidence, reproduction, context or
    background (English and Spanish, as `classify` reads what people type)."""
    head = fold(line.strip().lstrip("#*_ ").rstrip(":*_ "))
    return line.rstrip().rstrip("*_").endswith(":") and len(head.split()) <= _HEADER_WORDS and bool(
        _EVIDENCE.match(head))


def _split(text: str) -> tuple[list[str], list[str], list[str]]:
    """(in scope, out of scope, context): the listed items; the ones under a line that puts them out of
    scope (a line ending in ':') or marked so themselves set apart; the ones under a header that marks them
    as evidence, reproduction or background. An indented line right under an item continues it. A quoted
    line (it starts with `>`) is context a step was handed, never the step's own words: it is no item and
    no header."""
    kept, left, context = [], [], []
    mode = ""  # "" | "out" | "context": what the items under the last header are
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
            else:
                open_item = None
                mode = "out" if line.rstrip().endswith(":") and _OUT_OF_SCOPE.search(line) else \
                    "context" if _is_evidence(line) else ""
            continue
        item = match.group("text").strip()
        target = left if mode == "out" or _ITEM_OUT_OF_SCOPE.search(item) else context if mode == "context" else kept
        target.append(item)
        open_item = (target, len(target) - 1)
    return kept, left, context


def items(text: str) -> list[str]:
    """The request's listed items in scope, verbatim, when it lists two or more."""
    found = _split(text)[0]
    return found if len(found) >= 2 else []


def left_out(text: str) -> list[str]:
    """The listed items the request itself puts out of scope."""
    return _split(text)[1]


def context(text: str) -> list[str]:
    """The listed items the request gives as evidence, reproduction or background: no criteria."""
    return _split(text)[2]


def ids(text: str) -> tuple[str, ...]:
    return tuple(f"S{i}" for i, _ in enumerate(items(text), 1))


def brief(text: str) -> str:
    """The criteria for the brief, or "" when the request lists none."""
    found = items(text)
    outside = left_out(text)
    given = context(text)
    parts = []
    if found:
        lines = "\n".join(f"S{i}: {item}" for i, item in enumerate(found, 1))
        parts.append("The request's criteria, in the person's words. Check each one; a pass says for every one "
                     "whether it is met and what shows it, in `criteria`:\n" + lines)
    if outside:
        parts.append("Out of scope, as the request says: do not do these, and they are no criteria of yours:\n"
                     + "\n".join(f"- {item}" for item in outside))
    if given:
        parts.append("What the request gives as context (evidence, reproduction, background), in its words: "
                     "use it, it is no criterion and `criteria` does not answer it:\n"
                     + "\n".join(f"- {item}" for item in given))
    return "\n\n".join(parts)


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
