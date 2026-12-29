"""Trying a check on pretend devices, so that you know it works before it's let near a real one.

In a file of checks, each check can have ``tries``::

    "tries": [
      {"about": "anyone can see it", "port": 80, "facts": {"service": "http"},
       "answers": {"/server-status": "Apache Server Status for nas"}, "sees": "who is visiting"},
      {"about": "it's switched off", "port": 80, "facts": {"service": "http"}, "sees": ""}
    ]

``facts`` are what the scan found there (:data:`~hearthglyph.bench.checks.FACTS`). ``answers`` say what the device gives back: to a web page by its
path, or to lines of text by those lines; ``greeting`` is what it says first. A page is only its text, with status 200, unless it starts with
``HTTP/1.1 404 Not Found`` or the like and its headers. A question that isn't there gets no answer. ``sees`` is some of what the check should
say, or empty if it should see nothing; leave it out just to look.

:func:`try_check` does one, and :class:`PretendVisit` is a visit for testing a Python check::

    found = old_tls.visit(PretendVisit(443, {"service": "https", "tls": "TLSv1"}))
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator, Mapping

from ..errors import HearthglyphException
from .checks import FACTS, Check, CheckError, Finding, Line, Visit
from .ports import PortResult
from .services import Certificate, Product, Service

__all__ = ["Try", "Attempt", "PretendVisit", "try_check", "try_all", "record", "RecordingVisit"]

_KEPT = 4000                                          # letters of a real answer that are kept in a try


@dataclass(frozen=True)
class Try:
    """A pretend device to try a check on: the ``port``, the ``facts`` a scan found there, its ``answers``, and what the check should
    say (``sees``: empty for nothing, None if there's no telling)."""
    about: str = ""
    port: int = 80
    facts: Mapping[str, "str | int"] = field(default_factory=dict)
    answers: Mapping[str, str] = field(default_factory=dict)
    sees: "str | None" = None

    def to_dict(self) -> dict[str, Any]:
        return {**({"about": self.about} if self.about else {}), "port": self.port, "facts": dict(self.facts), "answers": dict(self.answers),
                **({} if self.sees is None else {"sees": self.sees})}


def _tries(rows: Any) -> tuple[Try, ...]:
    if not isinstance(rows, list):
        raise CheckError("tries is a list of pretend devices")
    out = []
    for i, t in enumerate(rows, 1):
        if not isinstance(t, dict):
            raise CheckError(f"try {i} isn't a pretend device")
        odd = set(t) - {"about", "port", "facts", "answers", "sees"}
        if odd:
            raise CheckError(f"try {i} has {sorted(odd)[0]!r}, which means nothing here")
        port, facts, answers = t.get("port", 80), t.get("facts", {}), t.get("answers", {})
        if type(port) is not int or not 0 < port < 65536:
            raise CheckError(f"try {i}: port is a number from 1 to 65535")
        if not isinstance(facts, dict) or not all(k in FACTS and (type(v) is int if k == "days_left" else isinstance(v, str)) for k, v in facts.items()):
            raise CheckError(f"try {i}: facts are text, by name ({', '.join(FACTS)}), and days_left is a number")
        if not isinstance(answers, dict) or not all(isinstance(v, str) for v in answers.values()):
            raise CheckError(f"try {i}: answers are text, by what's asked")
        if not isinstance(t.get("about", ""), str) or not isinstance(t.get("sees", ""), str):
            raise CheckError(f"try {i}: about and sees are text")
        out.append(Try(t.get("about", ""), port, facts, answers, t.get("sees")))
    return tuple(out)


def _result(port: int, facts: Mapping[str, Any]) -> PortResult:
    """What a scan would have found, from its facts."""
    f = {k: str(v) for k, v in facts.items()}
    products = [Product(f["product"], f.get("version", ""))] if f.get("product") else []
    certificate = None
    if {"subject", "issuer", "tls", "days_left"} & set(f):
        days = facts.get("days_left")
        certificate = Certificate(f.get("subject", ""), f.get("issuer", ""), [], None if days is None else int(days), f.get("tls", ""))
    return PortResult(port, "open", found=Service(f.get("service", ""), products, f.get("title", ""), f.get("said", ""), f.get("host", ""), f.get("runs", ""), certificate))


def _key(text: str) -> str:
    return text.replace("\r\n", "\n").strip("\n")


def _question(data: bytes) -> str:
    """What was asked, as ``answers`` name it: a web page's path, the lines of text, or bytes in hex."""
    m = re.match(rb"GET (\S+) HTTP/1\.[01]\r\n", data)
    if m:
        return m.group(1).decode("latin-1")
    text = data.decode("latin-1")
    return _key(text) if all(32 <= ord(c) < 127 or c in "\r\n\t" for c in text) else data.hex()


class PretendLine(Line):
    """A conversation with a pretend device."""

    def __init__(self, visit: "PretendVisit"):
        super().__init__(None, None)                                         # type: ignore[arg-type]
        self._visit, self._greeted = visit, False

    def hear(self) -> bytes:
        if self._greeted:
            return b""
        self._greeted = True
        return self._visit._answer("greeting")

    def _exchange(self, data: bytes) -> bytes:
        self._greeted = True
        return self._visit._answer(_question(data))


class PretendVisit(Visit):
    """A visit to a device that isn't there, with the same limits as a real one. Nothing is sent anywhere. ``asked_for`` lists each
    question and its answer (None if it gave none).

    :param port: the port it's on
    :param facts: what a scan found there, by the names in :data:`~hearthglyph.bench.checks.FACTS`
    :param answers: what it gives back, by what's asked: a path, lines of text, bytes as hex, or ``greeting``
    """

    def __init__(self, port: int = 80, facts: "Mapping[str, str | int] | None" = None, answers: "Mapping[str, str | bytes] | None" = None):
        super().__init__("192.0.2.1", _result(port, facts or {}))                    # an address that's never anybody's
        self.answers = {_key(k): v for k, v in (answers or {}).items()}
        self.asked_for: list[tuple[str, "str | None"]] = []

    def _answer(self, question: str) -> bytes:
        got = self.answers.get(question)
        if question != "greeting" or got is not None:
            self.asked_for.append((question, got.decode("latin-1") if isinstance(got, bytes) else got))
        if got is None:
            return b""
        if isinstance(got, bytes):
            return got
        if question.startswith("/"):
            if not got.startswith("HTTP/1."):
                return b"HTTP/1.1 200 OK\r\n\r\n" + got.encode("utf-8")
            head, _, page = got.replace("\r\n", "\n").partition("\n\n")
            return (head.replace("\n", "\r\n") + "\r\n\r\n").encode("latin-1", "replace") + page.encode("utf-8")
        return got.encode("utf-8")

    @contextmanager
    def open(self, plain: bool = False) -> "Iterator[Line]":
        self._allowed()
        yield PretendLine(self)


class RecordingVisit(Visit):
    """A real visit that keeps what was asked and answered, in ``answers``, for a :class:`Try`."""

    def __init__(self, *args: Any, **kw: Any):
        super().__init__(*args, **kw)
        self.answers: dict[str, str] = {}

    def _ask(self, data: bytes, wait: bool, plain: bool = False) -> bytes:
        got = super()._ask(data, wait, plain)
        if got:
            text = got.decode("utf-8", "replace").replace("\r\n", "\n")
            self.answers["greeting" if not data else _question(data)] = text[:_KEPT]
        return got


@dataclass
class Attempt:
    """How a try went: what the check ``found`` (None for nothing), each question it ``asked`` with its answer, and the
    ``problem`` if it couldn't be done. ``right`` is whether that's what the try says it should see (None if it doesn't say)."""
    trying: Try
    found: "Finding | None" = None
    asked: "list[tuple[str, str | None]]" = field(default_factory=list)
    problem: str = ""

    @property
    def right(self) -> "bool | None":
        sees = self.trying.sees
        if self.problem:
            return False
        if sees is None:
            return None
        return self.found is None if not sees else self.found is not None and sees in self.found.text

    @property
    def text(self) -> str:
        """What came of it, in words."""
        if self.problem:
            return self.problem
        said = f"it sees nothing, and shouldn't be so quiet: it should say {self.trying.sees!r}" if self.found is None and self.trying.sees else (
            "it sees nothing" if self.found is None else f"{self.found.severity}: {self.found.text}")
        if self.right is False and self.found is not None:
            said += f" (it should {f'say {self.trying.sees!r}' if self.trying.sees else 'see nothing'})"
        return said


def try_check(check: Check, trying: Try) -> Attempt:
    """Do a check on a pretend device."""
    visit = PretendVisit(trying.port, trying.facts, trying.answers)
    out = Attempt(trying, asked=visit.asked_for)
    if not check.fits(visit.result):
        if trying.sees:
            speaks = visit.found.service
            out.problem = f"it isn't a check for port {trying.port}" + (f" with {speaks} on it" if speaks else ", as nothing says what's on it")
        return out
    try:
        out.found = check.visit(visit)
    except HearthglyphException as e:
        out.problem = e.message
    except Exception as e:                                                       # noqa: BLE001 - somebody's check
        out.problem = f"it went wrong: {type(e).__name__}: {e}"
    return out


def try_all(checks: "list[Check] | tuple[Check, ...]") -> list[tuple[Check, Attempt]]:
    """Do every try of every check."""
    return [(c, try_check(c, t)) for c in checks for t in c.tries]


def record(check: Check, address: str, result: PortResult, timeout: float = 2.0) -> tuple[Attempt, Try]:
    """Do a check on a real port, and make a :class:`Try` of what it answered. Only for what's yours. ``result`` is what a scan found there."""
    visit = RecordingVisit(address, result, timeout)
    problem, found = "", None
    if not check.fits(result):
        speaks = visit.found.service
        problem = f"it isn't a check for port {result.port}" + (f" with {speaks} on it" if speaks else ", as nothing says what's on it")
    else:
        try:
            found = check.visit(visit)
        except HearthglyphException as e:
            problem = e.message
        except OSError as e:
            problem = f"it hung up: {e.strerror or e}"
    facts = dict(visit.facts)
    made = Try(f"a real one, port {result.port}", result.port, facts, visit.answers, None if problem else found.text if found is not None else "")
    return Attempt(made, found, [(q, a) for q, a in visit.answers.items()], problem), made
