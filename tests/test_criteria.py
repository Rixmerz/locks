from __future__ import annotations

from pathlib import Path

from locks import criteria


def test_items_the_request_puts_out_of_scope_are_no_criteria():
    text = ("Arregla la parte A:\n- el boton guarda\n- el total redondea\n- no toques el header\n\n"
            "Parte B (no tocar):\n\n- migrar la tabla\n- renombrar el campo\n\nY al final:\n"
            "- un test nuevo\n- el reporte, para despues")
    assert criteria.items(text) == ["el boton guarda", "el total redondea", "no toques el header", "un test nuevo"]
    assert criteria.left_out(text) == ["migrar la tabla", "renombrar el campo", "el reporte, para despues"]
    brief = criteria.brief(text)
    assert "S4: un test nuevo" in brief and "Out of scope, as the request says" in brief
    assert "- migrar la tabla" in brief.split("Out of scope")[1]
    # A constraint before the list is no header: its items stay.
    assert criteria.items("No toques nada fuera de src.\n- a uno\n- b dos") == ["a uno", "b dos"]
    only_out = criteria.brief("Out of scope:\n- x\n- y")
    assert only_out.startswith("Out of scope") and "S1" not in only_out


def test_a_quoted_list_is_context_and_no_criteria():
    own = "Fix the total:\n- rounds once\n- keeps the sign\n\nThe request this fix comes from:\n"
    quoted = "\n".join(f"> {line}" for line in ["- one", "- two", "- three", "1. four", "2) five"])
    assert criteria.items(own + quoted) == ["rounds once", "keeps the sign"]
    assert criteria.ids(own + quoted) == ("S1", "S2")
    assert "five" not in criteria.brief(own + quoted)
    # A text whose only list is quoted lists nothing.
    assert criteria.items(quoted) == [] and criteria.ids("Fix it.\n" + quoted) == ()
    # Indented quotes are quotes too, and a quoted scope line neither opens nor closes the skipping.
    scoped = "Do these:\n- a\n- b\n  > Out of scope:\n- c"
    assert criteria.items(scoped) == ["a", "b", "c"] and criteria.left_out(scoped) == []
    assert criteria.left_out("> Out of scope:\n> - x\n- y\n- z") == []


def test_what_the_request_observed_or_how_to_reproduce_it_is_context_not_criteria():
    text = ("Fix the discount total.\n\nObserved:\n- Order #12 shows 81.0\n- the log says rounded twice\n\n"
            "Steps to reproduce:\n1. Open the cart\n2. Observe 81.0 instead of 90.0\n\n"
            "Tasks:\n- round the total once\n- keep the sign of a refund\n")
    assert criteria.items(text) == ["round the total once", "keep the sign of a refund"]
    assert criteria.ids(text) == ("S1", "S2")
    assert criteria.context(text) == ["Order #12 shows 81.0", "the log says rounded twice", "Open the cart",
                                      "Observe 81.0 instead of 90.0"]
    brief = criteria.brief(text)
    assert "S2: keep the sign of a refund" in brief and "S3" not in brief
    assert "- Observe 81.0 instead of 90.0" in brief.split("context")[1]
    assert criteria.left_out(text) == []
    # Spanish, as people type it, accents or not.
    es = ("Contexto:\n- fallaba en produccion\n\nSíntomas:\n- el total sale 81\n\n"
          "Hacer:\n- redondear una vez\n- test nuevo")
    assert criteria.items(es) == ["redondear una vez", "test nuevo"] and len(criteria.context(es)) == 2
    # Words that merely contain one, or a header that gives work, keep their items as criteria.
    work = "Reproduce and fix these:\n- a uno\n- b dos\n\nContext matters, so be careful.\n- c tres"
    assert criteria.items(work) == ["a uno", "b dos", "c tres"] and criteria.context(work) == []


def test_a_request_with_plain_bullets_and_no_headers_behaves_as_before():
    plain = "- the button saves\n- the total rounds\n* a new test\n[ ] docs\n1. numbered"
    assert criteria.items(plain) == ["the button saves", "the total rounds", "a new test", "docs", "numbered"]
    assert criteria.context(plain) == [] and "context" not in criteria.brief(plain)


def test_an_indented_line_under_an_item_continues_it_and_nothing_is_cut():
    text = ("Do:\n- round the total once\n  Acceptance: 90.0 for the order above\n    and 0 for an empty cart\n"
            "- keep the sign\n\nOut of scope:\n- the invoice layout\n  (another team owns it)\n")
    assert criteria.items(text) == ["round the total once Acceptance: 90.0 for the order above and 0 for an "
                                    "empty cart", "keep the sign"]
    assert criteria.left_out(text) == ["the invoice layout (another team owns it)"]
    long = "x" * 900 + " end"
    assert criteria.items(f"- {long}\n- b")[0] == long


def test_the_headers_the_dispatch_docs_teach_are_the_ones_the_reader_understands():
    root = Path(__file__).resolve().parent.parent
    for doc in (root / "commands" / "orchestration.md", root / "src" / "locks" / "guides" / "dispatch.md"):
        text = doc.read_text(encoding="utf-8")
        assert "`Observed:`" in text and "`Tasks:`" in text and "Out of scope:" in text and "Check:" in text, doc
    task = ("Observed:\n- order 12 shows 81.0 (log: /tmp/x.log)\n\nTasks:\n- round once\n"
            "  Acceptance: total is 90.0 for order 12\n- keep the sign\n\nOut of scope:\n- the invoice layout\n"
            "Check: npm test\n")
    assert criteria.items(task) == ["round once Acceptance: total is 90.0 for order 12", "keep the sign"]
    assert criteria.context(task) == ["order 12 shows 81.0 (log: /tmp/x.log)"]
    assert criteria.left_out(task) == ["the invoice layout"]
