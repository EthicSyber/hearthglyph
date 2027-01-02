"""What to check about an alert, and what could be done: small files that say so for each kind, and hearthglyph's own. Nothing is ever done for you.

::

    got = respond(alert, events)                            # an alert, and the events behind it
    for step in got.check + got.do:
        print(step.text, step.commands)

A file is YAML, with one or several of these, between lines of ``---``::

    title: Somebody is guessing a password
    for:                                # which alerts: any of these
      - attack.t1110                    #   what its rule is tagged with. Those below it, such as attack.t1110.001, count too
      - Many failures for one account   #   the rule's name, or its id
      - known bad                       #   anything from a list of known bad things. And any: every alert
    about: They only need one to be right.
    check:
      - Did one of them work?           # words by themselves
      - text: See who signed in from {address}
        look: {what: sign-in, address: "{address}"}         # a search in the store
      - text: See what {host} did just before and after
        look: {host: "{host}"}
        around: 10                      # only that many minutes before and after
    do:
      - text: Block {address} on this computer
        block: "{address}"              # with hearthglyph's firewall rules, which go back by themselves unless they're kept
      - text: Give {user} a new password
        mac: sudo passwd {user}         # a command for each system that has one
        linux: sudo passwd {user}
        windows: net user {user} *
      - text: See which lists {address} is on
        here: hearthglyph detect --look-up {address}        # one to run where you're reading this, not on the alert's computer

Files of your own go in the folder that :func:`responses_folder` names. They come before hearthglyph's own, and one with the same title takes its place.

What's in braces comes from the alert: ``{user}``, ``{address}``, ``{host}``, ``{program}``, ``{service}``, ``{value}`` (what's on a list of known bad things), ``{first}`` and ``{last}`` (when), and
any other field that all its events have with the same value, such as ``{TaskName}``. A step that needs something the alert doesn't have is left out. Two braces are one: ``{{`` and ``}}``.

Names and addresses in an alert were often chosen by whoever set it off. In a command each is put in quotes, and if there's anything in it that could be more than a name, the command isn't shown.
"""
from __future__ import annotations

import datetime as _dt
import os
import platform
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..errors import HearthglyphException
from ..term.yamlfile import YamlError, parse_yaml_all
from .logs import Event, one_line
from .logsearch import narrowed
from .logstore import Alert
from .rulefile import this_system
from .sigma import _kinds

__all__ = ["respond", "Responding", "Step", "load_responses", "read_responses", "parse_responses", "Response", "responses_folder", "response_lines", "ResponseError"]

OWN = Path(__file__).with_name("own_responses.yml")
_SYSTEMS = {"windows": "Windows", "mac": "macOS", "linux": "Linux"}
_KEYS = {"title", "for", "about", "check", "do"}
_STEP_KEYS = {"text", "look", "block", "around", "here", *_SYSTEMS}
_BRACES = re.compile(r"\{\{|\}\}|\{([A-Za-z_][\w .-]*)\}|[{}]")
# a letter or a digit first, so that it can't be an option, and nothing that means something in a shell, even in quotes
_SAFE = re.compile(r"[^\W_][\w.@:/\\ $+(),=#-]*")
_SAFE_PATH = {"windows": re.compile(r"\\[\w.@:/\\ $+(),=#-]+"), "": re.compile(r"/[\w.@:/ $+(),=#-]+")}
_FIELDS = {"program": ("Image", "NewProcessName", "exe", "SourceImage"), "service": ("ServiceName", "service", "unit"), "task": ("TaskName",), "file": ("TargetFilename", "path", "ImagePath")}
_MOST = 1_000_000


class ResponseError(HearthglyphException):
    """A file of responses can't be read."""


@dataclass
class Step:
    """Something to check or to do: what to do in words (``text``), the ``commands`` for it by system (``here`` is for the computer you're reading this on), what to ``look`` for in the store, as a filter, from ``since`` to ``until`` if those are given, and an address to ``block``. ``why_not`` says why
    a command was left out."""
    text: str
    commands: dict[str, str] = field(default_factory=dict)
    look: str = ""
    since: str = ""
    until: str = ""
    block: str = ""
    why_not: str = ""


@dataclass
class Response:
    """One entry of a file: its ``title``, which alerts it's for (``fits``), what to know (``about``), what to ``check`` and what to ``do``, both as they're written in the file, and its ``path``."""
    title: str
    fits: list[str]
    about: str = ""
    check: list[dict[str, Any]] = field(default_factory=list)
    do: list[dict[str, Any]] = field(default_factory=list)
    path: str = ""

    def to_dict(self) -> dict[str, Any]:
        """It, ready for JSON."""
        return {"title": self.title, "for": self.fits, "about": self.about, "check": self.check, "do": self.do, "path": self.path}

    def rank(self, alert: Alert) -> int:
        """How well it fits an alert: 5 if it names its rule, 4 for a list of known bad things, 3 if it has one of its tags, 2 if it has a wider one, 1 if it's for any alert, else 0."""
        about = alert.about
        names = {alert.rule.lower(), alert.key.lower(), str(about.get("id", "")).lower()} - {""}
        tags = {str(t).lower() for t in about.get("tags", ())}
        best = 0
        for x in self.fits:
            x = x.lower()
            if x in names:
                return 5
            if x == "known bad" and str(about.get("id", "")).startswith("known-bad "):
                best = max(best, 4)
            elif x in tags:
                best = max(best, 3)
            elif any(t.startswith(x + ".") for t in tags):
                best = max(best, 2)
            elif x == "any":
                best = max(best, 1)
        return best


@dataclass
class Responding:
    """What :func:`respond` found for an alert: the ``titles`` of what fits, what to know (``about``), the steps to ``check`` and to ``do``, filled in. ``system`` is the one the alert's computer
    has, ``windows``, ``mac`` or ``linux``, or empty if that isn't known, ``host`` its name, and ``here`` whether it's this computer. ``problems`` are files that couldn't be read."""
    titles: list[str] = field(default_factory=list)
    about: list[str] = field(default_factory=list)
    check: list[Step] = field(default_factory=list)
    do: list[Step] = field(default_factory=list)
    system: str = ""
    host: str = ""
    here: bool = False
    rule: str = ""
    problems: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """It, ready for JSON."""
        return {**self.__dict__, "check": [vars(s) for s in self.check], "do": [vars(s) for s in self.do]}


# --------------------------------------------------------------------- the files
def responses_folder() -> Path:
    """Where files of your own go, each called something.yml. It may not be there yet."""
    from ..term.store import data_dir
    return data_dir("hearthglyph", create=False) / "responses"


def _words(v: Any, what: str) -> str:
    if not isinstance(v, (str, int, float)) or isinstance(v, bool) or not str(v).strip():
        raise ResponseError(f"{what} should be words")
    return " ".join(str(v).split())


def _step(v: Any, where: str) -> dict[str, Any]:
    if not isinstance(v, dict):
        v = {"text": v}
    if odd := sorted(str(k) for k in set(v) - _STEP_KEYS):
        raise ResponseError(f"{where} has {', '.join(odd)}, which isn't known", hint=f"there are {', '.join(sorted(_STEP_KEYS))}")
    if "text" not in v:
        raise ResponseError(f"{where} has no text")
    out: dict[str, Any] = {k: _words(x, f"{where}: {k}") for k, x in v.items() if k not in ("look", "around")}
    if "look" in v:
        if not isinstance(v["look"], dict) or not v["look"]:
            raise ResponseError(f"{where}: look should be fields and their values, such as {{what: sign-in, user: \"{{user}}\"}}")
        out["look"] = {_words(k, f"{where}: look"): _words(x, f"{where}: look") for k, x in v["look"].items()}
    if "around" in v:
        if "look" not in v or not isinstance(v["around"], int) or not 1 <= v["around"] <= 10000:
            raise ResponseError(f"{where}: around is a number of minutes, and goes with look")
        out["around"] = v["around"]
    for text in [*(x for k, x in out.items() if k not in ("look", "around")), *out.get("look", {}).values()]:
        for m in _BRACES.finditer(text):
            if m[0] in "{}":
                raise ResponseError(f"{where} has a brace by itself in {one_line(text, 80)!r}", hint="a name goes between two, such as {user}, and {{ is a brace")
    return out


def parse_responses(text: str, path: str = "") -> list[Response]:
    """The responses in a file's text.

    :param path: where it's from, to say so
    :raises ResponseError: it isn't such a file, or something in it is wrong
    """
    try:
        docs = parse_yaml_all(text)
    except YamlError as e:
        raise ResponseError(e.message, hint=e.hint) from None
    out = []
    for n, doc in enumerate(docs, 1):
        where = f"number {n}" if len(docs) > 1 else "it"
        if not isinstance(doc, dict):
            raise ResponseError(f"{where} isn't a response: it has no title")
        if odd := sorted(str(k) for k in set(doc) - _KEYS):
            raise ResponseError(f"{where} has {', '.join(odd)}, which isn't known", hint=f"there are {', '.join(sorted(_KEYS))}")
        if "title" not in doc:
            raise ResponseError(f"{where} has no title")
        title = _words(doc["title"], "the title")
        fits = doc.get("for")
        fits = [_words(x, f"{title}: for") for x in (fits if isinstance(fits, list) else [fits] if fits else [])]
        if not fits:
            raise ResponseError(f"{title}: it doesn't say which alerts it's for", hint="for: a rule's name or id, a tag such as attack.t1110, known bad, or any")
        steps = {}
        for name in ("check", "do"):
            some = doc.get(name) or []
            steps[name] = [_step(x, f"{title}: {name} {i}") for i, x in enumerate(some if isinstance(some, list) else [some], 1)]
        if not steps["check"] and not steps["do"]:
            raise ResponseError(f"{title}: there's nothing to check or to do")
        out.append(Response(title, fits, _words(doc["about"], f"{title}: about") if doc.get("about") else "", steps["check"], steps["do"], path))
    if not out:
        raise ResponseError("there's nothing in it")
    return out


def read_responses(path: "str | os.PathLike[str]") -> list[Response]:
    """The responses in a file.

    :raises ResponseError: it can't be read, or something in it is wrong
    """
    try:
        if os.path.getsize(path) > _MOST:
            raise ResponseError(f"{path} is too big for a file of responses")
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        raise ResponseError(f"can't read {path}: {getattr(e, 'strerror', None) or 'it is not text in UTF-8'}") from None
    try:
        return parse_responses(text, str(path))
    except ResponseError as e:
        raise ResponseError(f"{path}: {e.message}", hint=e.hint) from None


def load_responses() -> tuple[list[Response], list[str]]:
    """Your own responses, then hearthglyph's, but for those of which you have one with the same title. And what couldn't be read."""
    mine: list[Response] = []
    problems = []
    folder = responses_folder()
    for path in sorted(p for p in folder.glob("*") if p.suffix.lower() in (".yml", ".yaml")) if folder.is_dir() else []:
        try:
            mine += read_responses(path)
        except ResponseError as e:
            if not path.exists():                                      # it was taken away just now
                continue
            problems.append(e.message + (f" ({e.hint})" if e.hint else ""))
    have = {x.title.lower() for x in mine}
    own = parse_responses(OWN.read_text(encoding="utf-8"))
    return mine + [x for x in own if x.title.lower() not in have], problems


# --------------------------------------------------------------- filling them in
def _common(events: Sequence[Event]) -> dict[str, str]:
    """The fields that are the same in all events."""
    rows = [e.row() for e in events]
    first = rows[0] if rows else {}
    return {k: str(v) for k, v in first.items() if v not in (None, "") and isinstance(v, (str, int, float)) and all(r.get(k) == v for r in rows[1:])}


def _values(alert: Alert, events: Sequence[Event]) -> dict[str, str]:
    have = _common(events)
    for name, fields in _FIELDS.items():
        if name == "program" or name not in have:                      # a log's own program is what wrote it
            got = next((have[f] for f in fields if f in have), "")
            have.pop(name, None)
            if got:
                have[name] = got
    for name in ("host", "user", "address"):                           # the alert knows better: it has seen more events than are kept
        have.pop(name, None)
        if value := getattr(alert, name):
            have[name] = value
    have.update({"rule": alert.rule, "first": f"{alert.first.astimezone():%Y-%m-%d %H:%M}", "last": f"{alert.last.astimezone():%Y-%m-%d %H:%M}"})
    if alert.about.get("value"):
        have["value"] = str(alert.about["value"])
    return have


class _Missing(Exception):
    """The alert doesn't have what a step needs."""


class _Unsafe(Exception):
    """A value can't be put in a command."""


def _fill(text: str, values: Mapping[str, str], put: Callable[[str, str], str]) -> str:
    def one(m: "re.Match[str]") -> str:
        if m[1] is None:
            return m[0][0]
        if m[1] not in values:
            raise _Missing
        return put(m[1], values[m[1]])
    return _BRACES.sub(one, text)


def _in_command(name: str, value: str, system: str) -> str:
    """A value as one word of a command. It can't begin like an option: that's / on Windows too, where \\ begins a path."""
    if name == "user":
        value = value.rpartition("\\")[2]                              # without the computer or the domain it belongs to
    if len(value) > 300 or not value.isprintable() or value.strip("\\ ") != value.strip("\\") or value.endswith("\\") or not (
            _SAFE.fullmatch(value) or _SAFE_PATH["windows" if system == "windows" else ""].fullmatch(value)):
        raise _Unsafe(name)
    return value if re.fullmatch(r"[A-Za-z0-9/][A-Za-z0-9_.:/-]*", value) else f"'{value}'"


def _quoted(text: str, system: str) -> str:
    """A filter, quoted for a shell. What can't be in quotes in all of them makes it unsafe."""
    if not text.isprintable() or re.search("['`$\\\\!%\u2018\u2019\u201a\u201b\u201c\u201d\u201e]", text) or system == "windows" and '"' in text:
        raise _Unsafe("")
    return f"'{text}'"


def _filled(step: Mapping[str, Any], values: Mapping[str, str], systems: Sequence[str], alert: Alert) -> Step:
    """One step for an alert.

    :raises _Missing: it needs something the alert doesn't have
    """
    out = Step(_fill(step["text"], values, lambda _, v: one_line(v, 200)))
    look = {k: _fill(v, values, lambda _, x: x) for k, v in step.get("look", {}).items()}
    block = _fill(step["block"], values, lambda _, v: v) if "block" in step else ""
    for system in ("here",) if "here" in step else systems:
        if system not in step:
            continue
        mine = this_system() if system == "here" else system
        try:
            out.commands[system] = _fill(step[system], values, lambda name, v: _in_command(name, v, mine))
        except _Unsafe as e:
            out.why_not = f"there's something in {{{e}}} that could mean more than a name to a shell, so the command isn't shown. Look at it with care"
    if look:                                                           # a * stands for anything, and whoever chose a name may have put one there
        out.look = narrowed("", [(k, "".join(f"[{c}]" if c in "*?[" else c for c in v)) for k, v in look.items()])
        if minutes := step.get("around"):
            some = _dt.timedelta(minutes=minutes)
            out.since, out.until = (f"{x.astimezone():%Y-%m-%d %H:%M}" for x in (alert.first - some, alert.last + some))
    if block:
        from .apply import _blockable
        from .firewall import FirewallError
        try:
            net = _blockable(block)
            out.block = str(net[0]) if net.num_addresses == 1 else str(net)
        except FirewallError as e:
            raise _Missing from e                                      # not one that could be blocked
        for system in systems:
            out.commands[system] = ("py -m hearthglyph" if system == "windows" else 'sudo "$(which hearthglyph)"') + f" firewall --block {out.block}"
    return out


def _system(events: Iterable[Event]) -> str:
    """Which system wrote the events, or empty."""
    from .coverage import _logs_of, _Seen
    seen = _Seen()
    for e in events:
        for kind in _kinds(e):
            seen.kinds[kind] += 1
    return _logs_of(seen)[1]


def _is_here(host: str) -> bool:
    return not host or host.lower().partition(".")[0] == platform.node().lower().partition(".")[0]


def respond(alert: Alert, events: Sequence[Event], responses: "Sequence[Response] | None" = None, system: str = "") -> Responding:
    """What to check about an alert and what could be done, with its names filled in. Nothing is done.

    Those of your own that fit are all used, and of hearthglyph's, those that fit best: what's for its rule by name, then for its tags, and then for any alert.

    :param events: the events behind it (:meth:`~hearthglyph.bench.logstore.LogStore.alert_events`)
    :param responses: what to choose from: :func:`load_responses` unless you say
    :param system: the alert's computer's system, if you know better than its events: ``windows``, ``mac`` or ``linux``
    """
    problems: list[str] = []
    if responses is None:
        responses, problems = load_responses()
    here = _is_here(alert.host)
    system = system or _system(events) or (this_system() if here else "")
    out = Responding(system=system, host=alert.host, here=here, rule=alert.rule, problems=problems)
    ranked = [(x, x.rank(alert)) for x in responses]
    best = max((rank for x, rank in ranked if not x.path), default=0)
    some = [x for x, rank in ranked if x.path and rank or not x.path and rank == best > 0]
    if best > 1:                                                       # one that's for any alert is only for when nothing else fits
        some = [x for x in some if x.rank(alert) > 1]
    values = _values(alert, events)
    seen: set[str] = set()
    for x in some:
        out.titles.append(x.title)
        out.about += [x.about] if x.about else []
        for name, mine in (("check", out.check), ("do", out.do)):
            for raw in getattr(x, name):
                try:
                    step = _filled(raw, values, [system] if system else list(_SYSTEMS), alert)
                except _Missing:
                    continue
                if step.text.lower() in seen or not step.commands and not step.why_not and not step.look and any(s in raw for s in _SYSTEMS):
                    continue                                           # said already, or only for other systems
                seen.add(step.text.lower())
                mine.append(step)
    return out


def look_command(step: Step) -> str:
    """The command that looks for something in the store, for this computer, or empty if it can't be put in one."""
    system = this_system() or "linux"
    try:
        return f"hearthglyph logs --stored --filter {_quoted(step.look, system)}" + (f" --since '{step.since}' --until '{step.until}'" if step.since else "")
    except _Unsafe:
        return ""


def response_lines(r: Responding) -> list[tuple[str, str]]:
    """It in lines, and what each is: ``title``, ``head``, ``text``, ``muted``, ``warn`` or ``command``."""
    out = [("title", one_line(r.rule, 300))]
    out += [("muted", x) for x in r.about]
    where = one_line(r.host, 60) or "its computer"
    on = ("on this computer" if r.here else f"on {where}") + (f" ({_SYSTEMS[r.system]})" if r.system else "")
    for head, steps in (("What to check", r.check), ("What could be done", r.do)):
        if not steps:
            continue
        out += [("text", ""), ("head", head)]
        for n, step in enumerate(steps, 1):
            out.append(("text", f"{n}. {step.text}"))
            if step.look:
                out.append(("command", command) if (command := look_command(step)) else ("text", f"   in the store: {step.look}"))
            for system, command in step.commands.items():
                if not r.system and system in _SYSTEMS:
                    out.append(("text", f"   {_SYSTEMS[system]}:"))
                out.append(("command", command))
            out += [("warn", "   " + step.why_not)] if step.why_not else []
    if any(s.commands.keys() - {"here"} for s in r.check + r.do):
        out += [("text", ""), ("muted", ("Those that begin with hearthglyph are for here. " if not r.here else "") + f"The {'others' if not r.here else 'commands'} are to be run {on}"
                                + (", in PowerShell, run as administrator" if r.system == "windows" else "") + ". hearthglyph runs none of them by itself.")]
    return out
