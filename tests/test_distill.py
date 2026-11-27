from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from locks import classify, cli, distill, notes
from locks.store import Store

SHOP, BLOG, DOCS = "github.com/acme/shop", "github.com/acme/blog", "/work/docs-site"
#: Not general on its own (a name mid-sentence, a path), so the model is asked.
TOOL = "In Shop the build runs from src/shop/build.py and fails when the lockfile is stale; refresh it first."
TOOL_B = "In Blog the build runs from src/blog/build.py and fails when the lockfile is stale; refresh it first."
#: Three unrelated ideas, each written once per project with the project's name in it.
IDEAS = (
    "In {p} the cache directory survives between runs, so clear the stale compiled artifacts before measuring.",
    "In {p} the timezone must be pinned to UTC in every fixture or the date assertions flap near midnight.",
    "In {p} database migrations run inside a transaction, so a failing statement leaves the schema untouched.",
)


def _note(store: Store, project: str, text: str, topic: str = "environment", *, kind: str | None = None,
          state: str = "current") -> int:
    return store.add_note(project, topic, text[:40], text, author="person", filed_by="person", state=state,
                          kind=kind)


def _model(answer: str | dict | None, calls: list | None = None):
    def ask(system, schema, question, **kw):
        if calls is not None:
            calls.append({"system": system, "schema": schema, "question": question})
        out = answer if isinstance(answer, dict) or answer is None else {"lesson": answer}
        return out, 0.002, "" if out is not None else "the model did not run"
    return ask


def _recurring(store: Store) -> tuple[int, int]:
    return _note(store, SHOP, TOOL), _note(store, BLOG, TOOL_B)


def test_a_note_recurring_in_two_projects_is_one_lesson_and_one_model_call(store: Store):
    a, b = _recurring(store)
    _note(store, DOCS, "Docs are built with a static generator and published by a nightly job in the cloud")
    calls: list = []
    report = distill.run(store, ask=_model("Refresh the lockfile before a build that fails on a stale one.", calls))
    assert len(calls) == 1 and report.asked == 1
    [lesson] = report.lessons
    assert (lesson.projects, lesson.ids, lesson.topic) == (2, (a, b), "environment")
    assert "Shop" in calls[0]["question"] and "Blog" in calls[0]["question"]
    assert "remove every project" in calls[0]["system"]
    assert report.groups == 2 and report.qualifying == 1 and report.notes == 3


def test_min_projects_decides_what_recurs(store: Store):
    _recurring(store)
    assert distill.run(store, min_projects=3, dry_run=True).qualifying == 0
    assert distill.run(store, min_projects=2, dry_run=True).qualifying == 1


def test_only_the_technical_topics_and_live_notes_are_read(store: Store):
    for topic in ("business", "decisions"):
        _note(store, SHOP, TOOL, topic)
        _note(store, BLOG, TOOL_B, topic)
    _note(store, DOCS, TOOL, "code", state="dropped")
    _note(store, SHOP, TOOL, "code", state="replaced")
    assert distill.run(store, dry_run=True).notes == 0
    for topic in distill.TOPICS:
        _note(store, SHOP, f"{TOOL} {topic}", topic)
    report = distill.run(store, dry_run=True)
    assert report.notes == 3 and report.qualifying == 0


def test_a_candidate_note_is_live_and_counts(store: Store):
    _note(store, SHOP, TOOL, state="candidate")
    _note(store, BLOG, TOOL_B, state="review")
    assert distill.run(store, dry_run=True).qualifying == 1


def test_a_tooling_constraint_needs_no_second_project_but_a_client_one_does_not_qualify(store: Store):
    _note(store, SHOP, "Every change keeps ruff clean and the pytest suite green before it merges", "conventions",
          kind=notes.CONSTRAINT)
    _note(store, BLOG, "Invoices for the client must round to two decimals in every report", "conventions",
          kind=notes.CONSTRAINT)
    found, _every, _read = distill.groups(store)
    assert [g.constraint for g in found] == [True] and found[0].projects == 1


def test_a_constraint_in_a_business_topic_is_never_read(store: Store):
    _note(store, SHOP, "Keep the build and the tests green", "business", kind=notes.CONSTRAINT)
    assert distill.run(store, dry_run=True).notes == 0


def test_a_text_that_is_already_general_is_a_lesson_without_the_model(store: Store):
    plain = "Pin the interpreter in CI so a local upgrade cannot change what the suite checks."
    _note(store, SHOP, plain, "conventions")
    _note(store, BLOG, plain, "conventions")
    calls: list = []
    report = distill.run(store, ask=_model("never used", calls))
    assert calls == [] and report.general == 1 and report.asked == 0
    assert [lesson.text for lesson in report.lessons] == [plain]


def test_a_lesson_that_keeps_a_project_name_is_dropped_not_rewritten(store: Store):
    _recurring(store)
    report = distill.run(store, ask=_model("Refresh the lockfile before the shop build runs."))
    assert report.lessons == [] and report.dropped == 1


@pytest.mark.parametrize("leak", [
    "Point the build at 10.20.30.40 and refresh the lockfile.",
    "Fetch the lockfile from https://registry.example.org/pkg before a build.",
    "Ask ana@example.org to refresh the lockfile before a build.",
    "Run the build on builder-3.internal after refreshing the lockfile.",
    "Refresh the lockfile in /srv/builds before a build.",
    "Refresh the lockfile, see PAY-1234, before a build.",
])
def test_a_lesson_with_an_address_url_host_path_or_ticket_is_dropped(store: Store, leak: str):
    _recurring(store)
    report = distill.run(store, ask=_model(leak))
    assert report.lessons == [] and report.dropped == 1


def test_a_word_the_person_denies_drops_the_lesson(store: Store):
    _recurring(store)
    answer = "Refresh the lockfile with Orbit before a build."
    assert len(distill.run(store, ask=_model(answer)).lessons) == 1
    report = distill.run(store, deny=["orbit"], ask=_model(answer))
    assert report.lessons == [] and report.dropped == 1


def test_a_checkout_directory_is_denied_too(store: Store, tmp_path: Path):
    _recurring(store)
    where = tmp_path / "zephyrine"
    where.mkdir()
    store.create_task("fix it", status="queued", source="locks", repo=SHOP, cwd=str(where))
    assert distill.run(store, ask=_model("Refresh the zephyrine lockfile before a build.")).dropped == 1
    assert distill.run(store, ask=_model("Refresh the lockfile before a build.")).dropped == 0


@pytest.mark.parametrize("project, leak", [
    ("/Users/jdoe/code/acme-payments", "Refresh the Acme lockfile before a build."),
    ("/Users/jdoe/code/acme-payments", "Refresh the payments lockfile before a build."),
    ("/Users/jdoe/code/acme-payments", "Refresh the acme payments lockfile before a build."),
    ("/Users/jdoe/code/acme-payments", "Refresh the acme_payments lockfile before a build."),
    ("/Users/jdoe/code/acme-payments", "Refresh the AcmePayments lockfile before a build."),
    ("zeta-ledger", "Refresh the zeta ledger lockfile before a build."),
    ("zeta-ledger", "Refresh the zeta lockfile before a build."),
    ("zeta-ledger", "Refresh the zeta-ledger lockfile before a build."),
    ("OrbitCore", "Refresh the Orbit lockfile before a build."),
])
def test_the_parts_of_a_compound_project_name_are_denied(store: Store, project: str, leak: str):
    _recurring(store)
    _note(store, project, "A note of another project")
    report = distill.run(store, ask=_model(leak))
    assert report.lessons == []
    assert report.dropped == 1
    assert len(distill.run(store, ask=_model("Refresh the lockfile before a build.")).lessons) == 1


@pytest.mark.parametrize("leak", [
    "SSH into prod-db-01 and refresh the lockfile before a build.",
    "Run the build on buildbox:8080 and refresh the lockfile.",
    "Refresh the lockfile in src/led/handlers before a build.",
    "Refresh the lockfile in src/handlers before a build.",
    "Refresh the lockfile, see pay-123, before a build.",
])
def test_a_host_without_a_dot_a_port_a_directory_or_a_lowercase_ticket_is_dropped(store: Store, leak: str):
    _recurring(store)
    report = distill.run(store, ask=_model(leak))
    assert report.lessons == []
    assert report.dropped == 1


@pytest.mark.parametrize("fine", [
    "Read and write files as utf-8 and compare sha-256 digests before a build.",
    "Use and/or in a build condition and refresh the lockfile.",
])
def test_what_is_general_in_those_shapes_is_kept(store: Store, fine: str):
    _recurring(store)
    assert len(distill.run(store, ask=_model(fine)).lessons) == 1


def test_a_host_or_path_a_note_writes_is_denied_by_name(store: Store):
    _note(store, SHOP, "Run the suite on buildbox before a push; the build there reads the stale lockfile first")
    _note(store, BLOG, "Run the suite on buildbox:8080 before a push; the build there reads the stale lockfile first")
    deny = distill.denylist(store, texts=["see buildbox:8080 and srv/led/x", "Run the suite on buildbox:8080"])
    assert deny.hit("Run the suite on buildbox before a push.")
    assert deny.hit("Keep srv/led/x clean.")
    assert not distill.denylist(store).hit("Run the suite on a machine before a push.")
    report = distill.run(store, ask=_model("Run the suite on buildbox before a push and refresh the lockfile."))
    assert report.lessons == []
    assert report.dropped == 1


def test_a_secret_in_a_lesson_is_masked_before_it_is_kept(store: Store):
    _recurring(store)
    report = distill.run(store, ask=_model("Never set password=changeme-changeme in a build; refresh the lockfile."))
    [lesson] = report.lessons
    assert "changeme" not in lesson.text and "[secret]" in lesson.text and report.masked == 1


def test_a_lesson_the_model_leaves_empty_or_too_long_is_not_kept(store: Store):
    _recurring(store)
    assert distill.run(store, ask=_model("")).unanswered == 1
    assert distill.run(store, ask=_model(None)).unanswered == 1
    assert distill.run(store, ask=_model({"lesson": 3})).unanswered == 1
    long = " ".join(f"Refresh the lockfile {i}." for i in range(5))
    report = distill.run(store, ask=_model(long))
    assert report.too_long == 1 and report.lessons == []


def test_max_caps_the_lessons_and_the_model_calls(store: Store):
    for idea in IDEAS:
        for project in (SHOP, BLOG):
            _note(store, project, idea.format(p=project[-4:].title()))
    calls: list = []
    answers = iter(["Clear stale artifacts before measuring.", "Pin the timezone in fixtures.", "unused"])

    def ask(system, schema, question, **kw):
        calls.append(question)
        return {"lesson": next(answers)}, 0.0, ""

    report = distill.run(store, max_lessons=2, ask=ask)
    assert len(report.lessons) == 2 and len(calls) == 2 and report.beyond_cap == 1


def test_the_same_lesson_twice_is_kept_once(store: Store):
    for idea in IDEAS[:2]:
        for project in (SHOP, BLOG):
            _note(store, project, idea.format(p=project[-4:].title()))
    report = distill.run(store, ask=_model("Refresh the lockfile before the step."))
    assert len(report.lessons) == 1 and report.duplicate == 1


def test_the_file_counts_and_never_names(store: Store):
    a, b = _recurring(store)
    report = distill.run(store, ask=_model("Refresh the lockfile before a build that fails on a stale one."))
    text = distill.render(report, date(2026, 1, 2))
    assert "## L1" in text and "Refresh the lockfile" in text and "- topic: environment" in text
    assert "2 project(s), 2 note(s)" in text and f"#{a}, #{b}" in text
    assert "acme" not in text and "shop" not in text.lower().replace("nothing here is published", "")


# --- the command ---------------------------------------------------------------------------


@pytest.fixture
def model(monkeypatch):
    calls: list = []
    monkeypatch.setattr(classify, "ask_haiku", _model("Refresh the lockfile before a build that fails on a stale one.",
                                                      calls))
    return calls


def _filled(_isolated_home: Path) -> None:
    s = Store.open()
    try:
        _recurring(s)
    finally:
        s.close()


def test_the_command_writes_the_dated_file_under_the_locks_home(_isolated_home: Path, model, capsys):
    _filled(_isolated_home)
    assert cli.main(["notes", "distill"]) == 0
    out = capsys.readouterr().out
    files = list((_isolated_home / "distill").glob("lessons-*.md"))
    assert len(files) == 1 and f"lessons: {files[0]}" in out and "1 lesson(s)" in out
    assert files[0].stat().st_mode & 0o777 == 0o600
    assert "Refresh the lockfile" in files[0].read_text()
    assert len(model) == 1


def test_the_command_writes_where_out_says(_isolated_home: Path, model, tmp_path: Path, capsys):
    _filled(_isolated_home)
    target = tmp_path / "review" / "mine.md"
    assert cli.main(["notes", "distill", "--out", str(target)]) == 0
    assert str(target) in capsys.readouterr().out and target.read_text().startswith(distill.HEADER)
    assert cli.main(["notes", "distill", "--out", str(target)]) == 0


def test_a_dry_run_prints_counts_asks_nothing_and_writes_nothing(_isolated_home: Path, model, capsys):
    _filled(_isolated_home)
    assert cli.main(["notes", "distill", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "1 group(s) recur" in out and "dry run" in out and "lessons:" not in out
    assert model == [] and not (_isolated_home / "distill").exists()


def test_the_command_reports_what_it_dropped_and_prints_none_of_it(_isolated_home: Path, monkeypatch, capsys):
    _filled(_isolated_home)
    monkeypatch.setattr(classify, "ask_haiku", _model("Refresh the shop lockfile before a build."))
    assert cli.main(["notes", "distill", "--deny", "lockfile"]) == 0
    out = capsys.readouterr().out
    assert "1 dropped" in out and "no lesson to write" in out and "shop lockfile" not in out
    assert not (_isolated_home / "distill").exists()


def test_the_command_refuses_a_file_inside_a_checkout_and_one_it_did_not_write(_isolated_home: Path, model,
                                                                              git_repo: Path, tmp_path: Path, capsys):
    _filled(_isolated_home)
    assert cli.main(["notes", "distill", "--out", str(git_repo / "lessons.md")]) == 2
    assert "inside a git checkout" in capsys.readouterr().err and not (git_repo / "lessons.md").exists()
    mine = tmp_path / "notes.txt"
    mine.write_text("my own words\n")
    assert cli.main(["notes", "distill", "--out", str(mine)]) == 2
    assert mine.read_text() == "my own words\n"


@pytest.mark.parametrize("flag", ["--max", "--min-projects"])
def test_the_numbers_are_positive(flag: str):
    with pytest.raises(SystemExit):
        cli.main(["notes", "distill", flag, "0"])


def test_the_model_never_sees_a_secret(store: Store):
    _note(store, SHOP, TOOL + " token=changeme-changeme is in the file.")
    _note(store, BLOG, TOOL_B + " token=changeme-changeme is in the file.")
    calls: list = []
    distill.run(store, ask=_model("Refresh the lockfile before a build.", calls))
    assert calls and all("changeme-changeme" not in c["question"] for c in calls)
    assert json.dumps(calls[0]["schema"])


def test_a_store_that_knows_no_project_has_nothing_to_deny(store: Store):
    assert distill.denylist(store).pattern is None
    assert not distill.denylist(store).hit("Refresh the lockfile before a build.")
    assert distill.denylist(store, ["Orbit"]).hit("use orbit here")
