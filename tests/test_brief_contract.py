"""The brief's shape: a short result contract, the request first and verbatim, what the dispatcher
did not see marked as such, and roles that do not repeat what the contract owns."""
from __future__ import annotations

import re
from pathlib import Path

from locks import criteria, launch, orchestrate
from locks.matrix import Cell

ROOT = Path(__file__).resolve().parent.parent
#: What a fresh attempt's fixed text may take: the person's task gets the room.
CONTRACT_CHARS = 2000


def plain(tmp_path: Path, **kw) -> launch.LaunchSpec:
    return launch.LaunchSpec(prompt="do it", cell=Cell("sonnet", "high"), launch_dir=tmp_path, **kw)


def test_the_contract_of_a_fresh_attempt_is_bounded(tmp_path):
    told = launch.instructions(plain(tmp_path))
    assert told == launch.RESULT_INSTRUCTIONS
    assert len(told) <= CONTRACT_CHARS, len(told)


def test_the_contracts_own_example_is_a_parseable_result_block(tmp_path):
    example = launch.result_block(launch.RESULT_INSTRUCTIONS)
    assert example is not None and example["verdict"] == "pass"
    reply = "done.\n" + launch.RESULT_INSTRUCTIONS[launch.RESULT_INSTRUCTIONS.index("```"):]
    assert launch.result_block(reply) == example
    for key in ("summary", "evidence", "commit", "learned", "orientation", "notes_used", "constraints",
                "criteria", "findings", "verdicts"):
        assert key in example, key
    for word in ("pass", "fail", "inconclusive", "spec_bug", "environment"):
        assert f"`{word}`" in launch.RESULT_INSTRUCTIONS or word in launch.RESULT_INSTRUCTIONS


def test_the_contract_tells_a_worker_to_report_a_mismatch_not_to_pad(tmp_path):
    told = launch.RESULT_INSTRUCTIONS
    assert "MISMATCH:" in told and "never add" in told and "spec_bug" in told
    assert "known defect" in told and "expected behaviour" in told


def test_what_only_some_tasks_need_is_added_only_to_those(tmp_path):
    base = launch.instructions(plain(tmp_path))
    assert "evidence_class" not in base and '"F1"' not in base and '"S1"' not in base
    assert "evidence_class" in launch.instructions(plain(tmp_path, judging=True))
    assert '"S1"' in launch.instructions(plain(tmp_path, criteria=("S1",)))
    assert '"F1"' in launch.instructions(plain(tmp_path, verdicts=("F1",), verdict_words=("fixed",)))


def build(text: str, tmp_path: Path, **kw) -> str:
    return orchestrate.brief(text, kw.pop("kind", "implement"), tmp_path, [], [], kw.pop("verify", "npm test"),
                             kw.pop("writes", True), **kw)


def test_a_brief_has_a_fixed_order_and_the_request_untouched(tmp_path):
    text = ("Fix the rounding of three-line orders.\n\n  keep   odd spacing\tand tabs é\n"
            "Observed:\n- order 12 shows 81.0 (log: /tmp/x.log)\n\nTasks:\n- round once\n"
            "  Acceptance: total is 90.0\n- keep the sign\n\nOut of scope:\n- the invoice layout\n"
            "Check: npm test\n")
    prompt = build(text, tmp_path, context=["A note the project keeps."])
    assert prompt.startswith(f"{orchestrate.TASK_LABEL}\n{text}")  # byte for byte, first
    at = [prompt.index(mark) for mark in (
        "What the request gives as context", "A note the project keeps.", "The request's criteria",
        "Out of scope, as the request says", "When you report a pass, it is checked by running: npm test")]
    assert at == sorted(at) and len(set(at)) == 5
    assert prompt.index(text) == prompt.index(orchestrate.TASK_LABEL) + len(orchestrate.TASK_LABEL) + 1
    # the contract follows the brief: launch puts it last on stdin
    assert (prompt + "\n\n" + launch.instructions(plain(tmp_path))).endswith(launch.RESULT_INSTRUCTIONS)


def test_a_read_only_brief_and_the_attempts_before_the_criteria(tmp_path):
    text = "Explain the export.\n\nTasks:\n- list the files\n- say who calls it\n"
    prompt = build(text, tmp_path, kind="explore", writes=False, verify=None)
    assert prompt.index("The request's criteria") < prompt.index("This task is read-only")
    assert prompt.startswith(orchestrate.TASK_LABEL + "\n" + text)


OBSERVED = ("Request: \"the receipt rounding is still off for three-line orders\"\n"
            "Observed: I looked at the project\n"
            "- the root cause is float arithmetic\n"
            "- `pytest -q tests/test_receipt.py` fails on test_three_lines\n"
            "- src/receipt.py:41 rounds each line before the sum\n"
            "- the log says \"total 81.0 expected 90.0\"\n"
            "- It is probably the Decimal context\n"
            "Tasks:\n- fix it\n")


def test_observed_lines_without_a_source_are_kept_and_marked(tmp_path):
    assert criteria.unverified(OBSERVED) == ["I looked at the project", "the root cause is float arithmetic",
                                             "It is probably the Decimal context"]
    prompt = build(OBSERVED, tmp_path)
    assert prompt.startswith(f"{orchestrate.TASK_LABEL}\n{OBSERVED}")
    marked = [line for line in prompt.splitlines() if line.endswith(f"[{criteria.UNVERIFIED}]")]
    assert [line.removeprefix("- ").removesuffix(f"  [{criteria.UNVERIFIED}]") for line in marked] == \
        criteria.unverified(OBSERVED)
    assert criteria.UNVERIFIED in prompt


def test_a_task_without_an_observed_section_is_marked_nowhere(tmp_path):
    assert criteria.unverified("Fix the rounding.\nTasks:\n- a\n- b\n") == []
    assert criteria.UNVERIFIED not in build("Fix the rounding.", tmp_path)
    sourced = "Observed:\n- `ls` shows no tests\n- see src/a.py:3\n- got \"boom\" from the run\nTasks:\n- fix"
    assert criteria.unverified(sourced) == [] and criteria.unverified_section(sourced) == ""


def test_an_observed_section_ends_at_the_next_header():
    text = "Observed: it broke\n- the cause is x\nTasks:\n- do the thing with no source\n"
    assert criteria.observed(text) == ["it broke", "the cause is x"]


def test_the_dispatch_guidance_separates_the_request_from_what_was_seen():
    for doc in (ROOT / "commands" / "orchestration.md", ROOT / "src" / "locks" / "guides" / "dispatch.md"):
        text = " ".join(doc.read_text(encoding="utf-8").split())
        assert "`Request:`" in text or "Request:" in text, doc
        assert "`Observed:`" in text and "unverified note from the dispatcher" in text, doc
        assert re.search(r"cause", text) and "technique" in text, doc


#: What the contract owns: the block it asks for and the words of a verdict. A role that says them again
#: can drift from it or contradict it.
OWNED = ("locks-result", "locks-report", "inconclusive", "spec_bug", "architecture_bug", "test_bug", "code_bug",
         "MISMATCH", "verdict")


def test_no_role_repeats_what_the_contract_owns():
    roles = sorted((ROOT / "src" / "locks" / "roles").glob("*.md"))
    assert roles
    said = {r.name: [w for w in OWNED if w in r.read_text(encoding="utf-8")] for r in roles}
    assert {name: words for name, words in said.items() if words} == {}
    for word in ("locks-result", "inconclusive", "spec_bug"):
        assert word in launch.RESULT_INSTRUCTIONS, word
