"""What a task's own words ask for, read before any attempt: that it browses, that it changes nothing,
the local servers it names by port, what a one-shot worker does not have for it (said as a note),
the interface change nothing will measure, and the CI jobs its check leaves out. Words and the
checkout only: no model."""
from __future__ import annotations

import os
import re
import socket
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

from locks import capabilities as caps
from locks import ci, config, plugins
from locks.reporting import Options

#: Words that say a task needs a browser, or servers that keep running.
_BROWSER = re.compile(r"\b(browser|navegador|navigate|navega\w*|abr[ie]\w* (?:el )?navegador|screenshot|"
                      r"captura de pantalla|playwright|puppeteer|e2e)\b", re.IGNORECASE)
#: A request that asks to browse: navigate or use a page, a site, a URL or a running app.
_BROWSE = re.compile(
    r"\b(?:browse|navigate|navega\w*|visit|visita\w*|(?:open|abre|abrir|use|usa|usar|explore|explora)\s+"
    r"(?:the\s+|el\s+|la\s+|this\s+|that\s+|your\s+)?(?:running\s+|local\s+)?(?:page|site|website|url|app|"
    r"p[aá]gina|sitio|aplicaci[oó]n)|https?://\S+|localhost:\d+)", re.IGNORECASE)
_SERVER = re.compile(r"(\bdev servers?\b|\blevanta\w*\b|\bstart (?:both |the )?(?:dev )?servers?\b|"
                     r"\bng serve\b|\bnpm (?:run )?(?:start|dev)\b|localhost:\d+)", re.IGNORECASE)
_BROWSER_CAPS = ("browser", "playwright", "chrome", "puppeteer", "rastro")


def asks_to_browse(text: str, options: Options) -> bool:
    """Whether the task's own request asks to browse (`_BROWSE`), or it was sent with a --service:
    the only ways rastro, a cheap headless browser, is handed (`Capability.on_request`)."""
    return bool(options.services) or bool(_BROWSE.search(_QUOTED.sub(" ", text)))
#: A task that tells the worker to start its servers: it needs them, whatever its check, and
#: its worker starts them itself.
_START_SERVERS = re.compile(
    r"(\blevanta\w*\b|\barranca\w*\s+(?:el|la|los|las|ambos)\b|"
    r"\binicia\w*\s+(?:el |la |los |las )?(?:servidor\w*|servicios?|backend|front\w*|api|app)\b|"
    r"\b(?:start|run|spin up|bring up|boot)\s+(?:up\s+)?(?:both |the |all |your |its )?(?:own )?(?:dev |local )?"
    r"(?:servers?|backend|back-?end|frontend|front-?end|front)\b"
    r"(?!\s+(?:tests?|checks?|suites?|specs?|lint\w*|builds?|unit\w*|pruebas?)\b))", re.IGNORECASE)
#: A check that talks to a running server: only then does a task's mention of one
#: say the check needs it. Lint, unit tests and a build do not.
_CHECK_SERVES = re.compile(r"(\b(?:localhost|127\.0\.0\.1|0\.0\.0\.0)\b|\be2e|playwright|cypress|puppeteer|\bcurl\b|"
                           r"\bwget\b|lighthouse|wait-on|start-server-and-test)", re.IGNORECASE)
#: A permission a check is run with (`--allow-net=localhost:8000`): no server it talks to.
_CHECK_GRANTS = re.compile(r"--allow-[\w-]+=\S*", re.IGNORECASE)


#: A task that says in its own words it must change nothing: a validation whose
#: findings are its answer, whatever kind it was filed under. The words must be
#: about the task: "a read-only version history" is a thing to build, and "do not
#: edit any file under src/admin" bounds a change instead of forbidding one.
_READ_ONLY = re.compile(
    r"\bread[- ]only(?:\s*[:)]|\s+(?:validation|audit|review|investigation|check|pass|run|session|task)\b)"
    r"|(?:tarea|validaci[oó]n|auditor[ií]a|revisi[oó]n|investigaci[oó]n|sesi[oó]n)\s+(?:de\s+)?s[oó]lo\s+"
    r"(?:de\s+)?lectura|[,(:]\s*s[oó]lo\s+(?:de\s+)?lectura\s*(?:[).,;\n]|$)"
    r"|\bdo not (?:edit|modify|change|touch)\b[\w ,]{0,25}?\bany (?:repo |repository )?files?\b"
    r"(?!\s+(?:under|inside|outside|other|except|besides|but|in\s+(?!any\b|the\s+repo|this\s+repo)))"
    r"|\bno (?:edites|modifiques|cambies|toques)\b[\w ,]{0,25}?\b(?:ning[uú]n\s+)?archivos?\b"
    r"(?!\s+(?:de|en|bajo|dentro|fuera|salvo|excepto|que)\b)",
    re.IGNORECASE)
#: What a task quotes or puts in parentheses is usually evidence about something else (what another
#: task did: "read-only", (a read-only review)). A parenthesis that opens with the declaration is the
#: task's own, whatever follows it: "Investigate (read-only) a timezone bug", "(read-only: report the
#: cause)", and the same in Spanish ("solo lectura").
_QUOTED = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d|`[^`\n]*`')
_ASIDE = re.compile(r"\((?!\s*(?:read[- ]only|s[oó]lo\s+(?:de\s+)?lectura)\s*[:;,)])[^()\n]*\)", re.IGNORECASE)
#: Kinds whose work is the change itself: whatever their text says is read-only,
#: they write. Every misreading of a task as read-only was one of these.
_BUILDS = frozenset({"feature", "implement", "refactor", "docs"})


def declares_read_only(kind: str | None, text: str) -> bool:
    """Whether the task says in its own words that it changes nothing. A build kind never does, and what
    the text quotes or puts in an aside describes something else, so it is not read."""
    if kind in _BUILDS:
        return False
    return bool(_READ_ONLY.search(_ASIDE.sub(" ", _QUOTED.sub(" ", text))))


_PORT = re.compile(r"(?:localhost|127\.0\.0\.1):(\d{2,5})\b")


def _listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def _all_listening(text: str) -> bool:
    """A task that names its local servers by port, every one of them up: the
    servers it needs are running, and saying otherwise is noise."""
    ports = {int(p) for p in _PORT.findall(text) if 0 < int(p) < 65536}
    return bool(ports) and all(_listening(p) for p in ports)


def _unmet(text: str, registry: Mapping[str, caps.Capability], *, served: bool = False,
           verify: str | None = None, where: Path | None = None) -> list[str]:
    """What a task asks for that a one-shot worker does not have, said before any
    money is spent: a worker has no browser unless a capability gives it one, or
    its check or the project's own tests drive a headless one (`ci.browser`), and
    a server it starts ends with it. A task that tells its worker to start its servers
    is said to have them started by its worker, never sent to `--service`; a task whose
    check needs no server (lint, tests, a build) is not told to start one for a word in
    its text, a host and port it names as context included."""
    notes = []
    if _BROWSER.search(text) and not any(k in name.lower() for name in registry for k in _BROWSER_CAPS):
        driven = ci.browser(where, verify) if where is not None else None
        if driven:
            notes.append(f"the browser this task needs is driven headless: {driven}")
        else:
            notes.append("this task needs a browser and workers have none: register a browser MCP server in "
                         "your locks capabilities.json (`locks capabilities --example` has one) and allow its "
                         "tools (--allow 'mcp__browser'), or check the pages yourself")
    mention, started = _SERVER.search(text), _START_SERVERS.search(text)
    if started and not served:
        notes.append(f"this task tells its worker to start its servers ({started.group(0).strip()!r}): the worker "
                     "starts them itself, and they stop when it finishes")
    elif mention and not served and not _all_listening(text) and (
            not verify or _CHECK_SERVES.search(_CHECK_GRANTS.sub(" ", verify))):
        notes.append(f"this task mentions {mention.group(0)!r}: if its work needs running servers, pass them with "
                     "--service 'npm run dev@4200' (locks starts each before the work and stops it after), or "
                     "start them yourself before dispatching; a server a worker starts stops when it finishes")
    return notes


def _unmeasured(kind: str, paths: Sequence[str], registry: Mapping[str, caps.Capability]) -> str:
    """Said when a change to the interface will be checked with nothing that measures a rendered
    page, and why: the `plugins` setting is off, or no such neighbour is installed. Empty when
    the work is no UI or something that measures it is in the registry."""
    if kind != "ui" and not any(caps.matches(path, caps.UI_FILES) for path in paths):
        return ""
    if any(c.measures and c.touches for c in registry.values()):
        return ""
    lacking = plugins.without_browser(os.environ) if config.enabled("plugins", os.environ) else []
    why = ("the `plugins` setting is off (`locks config plugins on`)" if not config.enabled("plugins", os.environ)
           else f"{', '.join(lacking)} is installed but this machine has no Chromium for it, so it is not "
                f"handed (`{plugins.BROWSER_FIX}`, or `LAYOUT_INSPECTOR_CHROMIUM` naming one)" if lacking
           else "the layout-inspector plugin is not installed and `layout-inspector-mcp` is not on PATH (install it: "
                 "`claude plugin install layout-inspector@rixmerz`, then `playwright install chromium` in its "
                 "environment, as its README says)")
    return (f"layout-inspector: this change touches the interface and nothing in your registry measures a rendered "
            f"page, so the independent check judges it by reading: {why}")


def _beside_ci(repo_dir: Path, check: str, services: Sequence[str], quieted: Collection[str] = ()) -> list[str]:
    """The jobs of the repository's CI the task's check leaves out, in one note (a warning:
    a pass here is not CI's), and the workflow files that could not be read, said once.
    Never a verdict and never a blocker; a job the person quieted here is not named."""
    note, unreadable = ci.left_out(repo_dir, check, services, quieted)
    lines = [note] if note else []
    if unreadable:
        lines.append(f"CI: {', '.join(unreadable)} could not be read; it is left out of what this check is "
                     "compared with")
    return lines
