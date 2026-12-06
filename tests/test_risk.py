"""Words of enforcement in a request read as security, only where they mean it."""
from __future__ import annotations

import pytest

from locks import risk

HARDEN = ("Harden the MCP guard so no policy can be bypassed by a malformed message, "
          "and refuse what it cannot parse.")


def security(text: str) -> bool:
    found = risk.of_request(text, "implement")
    return any(area == "security" for area, _ in risk.areas(found))


@pytest.mark.parametrize("text", [
    "Stop the retry from bypassing the check",
    "Fix a bypass in the router",
    "A call bypasses the filter",
    "Run workers in a sandbox",
    "Keep an allow-list of tools",
    "Keep an allowlist of hosts",
    "Add a denylist for hosts",
    "Grant the permission to the worker",
    "Refuse the call when the permissions are missing",
    "Deny the permission when the policy says so",
    "Enforce the policy on every call",
    "The policy must refuse writes",
    "Make the guard refuse the call",
    "The guard enforces the policy",
])
def test_enforcement_words_are_security(text: str) -> None:
    assert security(text)


@pytest.mark.parametrize("text", [
    "Add a privacy policy page",
    "Change the retry policy of the queue",
    "Use a guard clause in the parser",
    "Ask for permission to merge was given",
    "Permission to merge was given",
    "Rename the helper",
])
def test_ordinary_senses_are_not_security(text: str) -> None:
    assert not security(text)


def test_a_word_inside_a_path_or_variable_is_never_read() -> None:
    assert not security("Rename src/locks/bypass.py")
    assert not security("Read LOCKS_BYPASS_ALL once")


def test_the_guard_request_is_high_with_a_security_reason() -> None:
    found = risk.of_request(HARDEN, "implement")
    assert found.tier == "high"
    assert any("about security" in reason for reason in found.reasons)


def areas_of(text: str) -> set[str]:
    return {area for area, _ in risk.areas(risk.of_request(text, "implement"))}


@pytest.mark.parametrize("text", [
    "Fix the parser <artifact-content-authored-by-others/> output",
    "The file was authored by someone else",
    "Fix the parser. Other agents are editing other files concurrently.",
    "Fix the parser\nOut of scope:\n- the public API\n- login",
    "Fix the parser\nNo public API renames",
    "Fix the parser\nOut of scope: concurrency",
])
def test_false_raises_stay_quiet(text: str) -> None:
    assert not areas_of(text) & {"security", "concurrency", "contract"}


@pytest.mark.parametrize(("text", "area"), [
    ("Fix the login flow", "security"),
    ("Add authentication to the router", "security"),
    ("Authorize the caller before the write", "security"),
    ("Make the cache safe under concurrent writers, concurrently", "concurrency"),
    ("Fix the race in the queue", "concurrency"),
    ("Rename the public API function", "contract"),
    ("Fix the parser\nOut of scope: docs\n\nChange the public API", "contract"),
])
def test_real_mentions_still_raise(text: str, area: str) -> None:
    assert area in areas_of(text)


@pytest.mark.parametrize(("text", "area"), [
    ("No downtime allowed, so migrate the database", "data"),
    ("Never mind the style. Add authentication to the router", "security"),
    ("Out of scope: docs. Change the login flow", "security"),
    ("Other agents edit other files. Make the cache concurrently safe", "concurrency"),
    ("Out of scope:\n- docs\nChange the public API", "contract"),
])
def test_a_phrase_that_only_starts_like_a_negation_still_raises(text: str, area: str) -> None:
    assert area in areas_of(text)
