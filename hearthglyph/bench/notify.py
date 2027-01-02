"""Being told of new alerts: a notification on this computer, or a message to a web address you choose. It's off until you set it up.

::

    settings = load_notify()
    settings.here = "notification"
    settings.quiet = "22:00-07:00"
    save_notify(settings)
    try_notify(settings)                                    # sends a test at once

A collector that's told to (:class:`~hearthglyph.bench.collect.Collector` with ``notifier``) says what its rules found, a few seconds later and all of it together. There are no more than so many
messages in an hour, and none in the quiet hours. Nothing is lost: what wasn't said then is in the next one.

What goes to a web address is only the names of the rules and how often each found something, unless you ask for more: whoever runs that service can read it.
"""
from __future__ import annotations

import base64
import datetime as _dt
import html
import ipaddress
import json
import os
import re
import subprocess
import sys
import time as _time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Mapping, Sequence

from ..errors import HearthglyphException
from .firewall import _no_window
from .sigma import RULE_LEVELS

if TYPE_CHECKING:
    from .logstore import Alert, LogStore

__all__ = ["NotifySettings", "NotifyError", "Notifier", "Message", "load_notify", "save_notify", "try_notify", "notify_message", "NOTIFY_HERE", "NOTIFY_KINDS"]

#: How this computer can say it: a notification like any program's, or a small window that closes by itself.
NOTIFY_HERE = ("notification", "window")
#: What a web address can take: ``auto`` goes by its name, ``ntfy`` is a topic there or on a server of your own, ``slack`` and ``discord`` are their webhooks, and ``json`` is for anything else.
NOTIFY_KINDS = ("auto", "ntfy", "slack", "discord", "json")
_NOTED = "told of alerts"
_TOGETHER = 8                                                          # seconds to wait for more
_LINES = 6
_AGAIN = (60, 120, 300, 900, 1800)                                     # seconds before it's tried again, if it didn't go

Get = Callable[[urllib.request.Request], int]
Run = Callable[[Sequence[str], Mapping[str, str]], "tuple[int | None, str]"]


class NotifyError(HearthglyphException):
    """A setting can't be read, or a message couldn't be sent."""


@dataclass
class NotifySettings:
    """How to be told of alerts. ``here`` is one of :data:`NOTIFY_HERE`, or empty for not on this computer. ``to`` is a web address, or empty, and ``kind`` what it takes, one of
    :data:`NOTIFY_KINDS`. Only alerts that are ``at_least`` so serious count. ``quiet`` are the hours without messages, as ``22:00-07:00``, or empty, and ``most`` is how many there can be in an
    hour. ``more`` sends the computer, the account, the address and what happened to the web address too.
    ``here_since`` and ``to_since`` are when each was turned on, in seconds since 1970: nothing from before is told."""
    here: str = ""
    to: str = ""
    kind: str = "auto"
    at_least: str = "medium"
    quiet: str = ""
    most: int = 6
    more: bool = False
    here_since: float = 0.0
    to_since: float = 0.0

    @property
    def on(self) -> bool:
        """Whether there's any way to be told."""
        return bool(self.here or self.to)

    @property
    def service(self) -> str:
        """What the web address takes, once it's known from its name."""
        if self.kind != "auto":
            return self.kind
        host = (urllib.parse.urlsplit(self.to).hostname or "").lower()
        return {"ntfy.sh": "ntfy", "hooks.slack.com": "slack", "discord.com": "discord", "discordapp.com": "discord", "ptb.discord.com": "discord", "canary.discord.com": "discord"}.get(host, "json")

    @property
    def place(self) -> str:
        """The web address, without what only you should know."""
        host = urllib.parse.urlsplit(self.to).netloc.rpartition("@")[2]
        return f"{host}/…" if host else ""

    def is_quiet(self, now: _dt.datetime) -> bool:
        """Whether that's in the quiet hours."""
        if not self.quiet:
            return False
        begin, end = _hours(self.quiet)
        at = now.hour * 60 + now.minute
        return begin <= at < end if begin < end else at >= begin or at < end

    def check(self) -> None:
        """See whether it all can be.

        :raises NotifyError: something can't
        """
        if self.here and self.here not in NOTIFY_HERE:
            raise NotifyError(f"this computer can't say it with {self.here!r}", hint=f"there are {' and '.join(NOTIFY_HERE)}")
        if self.kind not in NOTIFY_KINDS:
            raise NotifyError(f"there's no kind {self.kind!r}", hint=f"there are {', '.join(NOTIFY_KINDS)}")
        if self.at_least not in RULE_LEVELS:
            raise NotifyError(f"there's no level {self.at_least!r}", hint=f"there are {', '.join(RULE_LEVELS)}")
        if not isinstance(self.most, int) or not 1 <= self.most <= 60:
            raise NotifyError("there can be 1 to 60 messages in an hour")
        if self.quiet:
            _hours(self.quiet)
        if self.to:
            _address(self.to)


def _hours(text: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d{1,2}):(\d\d) ?- ?(\d{1,2}):(\d\d)", text.strip())
    if m:
        begin, end = int(m[1]) * 60 + int(m[2]), int(m[3]) * 60 + int(m[4])
        if int(m[2]) < 60 and int(m[4]) < 60 and begin < 1440 and end <= 1440 and begin != end:
            return begin, end % 1440 if end == 1440 and begin else end
    raise NotifyError(f"can't read {text!r} as quiet hours", hint="from when until when, by this computer's clock: 22:00-07:00")


def _address(text: str) -> None:
    try:
        got = urllib.parse.urlsplit(text)
        host, _ = got.hostname or "", got.port
    except ValueError:
        host = ""
    if not host or not text.isascii() or re.search(r"[\s\x00-\x1f\x7f]", text) or got.scheme not in ("http", "https"):
        raise NotifyError("that isn't a web address", hint="it begins with https://")
    if got.scheme == "http":
        try:
            a = ipaddress.ip_address(host)
            near = a.is_private or a.is_loopback
        except ValueError:
            near = host == "localhost" or host.endswith(".local")
        if not near:
            raise NotifyError("http would send it so that anybody on the way can read it", hint="use https://. http is only for your own network")


# ------------------------------------------------------------------- the settings
def _path() -> Path:
    from ..term.store import data_dir
    return data_dir("hearthglyph", create=False) / "notify.json"


def load_notify() -> NotifySettings:
    """How you want to be told, as it was saved. It's off if nothing was.

    :raises NotifyError: the file with it is damaged
    """
    try:
        got = json.loads(_path().read_text(encoding="utf-8"))
        kinds = {"most": int, "more": bool, "here_since": (int, float), "to_since": (int, float)}
        out = NotifySettings(**{f.name: got[f.name] for f in fields(NotifySettings) if f.name in got and isinstance(got[f.name], kinds.get(f.name, str))})     # type: ignore[arg-type]
    except FileNotFoundError:
        return NotifySettings()
    except (OSError, ValueError, TypeError) as e:
        raise NotifyError(f"can't read {_path()}: {getattr(e, 'strerror', None) or 'it is damaged'}", hint="delete it to set notifications up again") from None
    out.check()
    return out


def save_notify(settings: NotifySettings) -> None:
    """Keep how you want to be told, in a file that only this account can read. A collector that's running goes by it within a few seconds.

    :raises NotifyError: something in it can't be, or it can't be written
    """
    from ..term.store import _replace
    from .logstore import StoreError, _private_file
    settings.check()
    try:
        before = load_notify()
    except NotifyError:
        before = NotifySettings()
    now = _time.time()
    settings.here_since = before.here_since if settings.here and before.here else now if settings.here else 0.0
    settings.to_since = before.to_since if settings.to and before.to else now if settings.to else 0.0
    path = _path()
    new = path.with_name(f"{path.name}.{os.getpid()}.new")
    try:
        new.unlink(missing_ok=True)
        _private_file(new)
        new.write_text(json.dumps({f.name: getattr(settings, f.name) for f in fields(settings)}, indent=2) + "\n", encoding="utf-8")
        _replace(new, path)
    except (OSError, StoreError) as e:
        raise NotifyError(f"can't write {path}: {getattr(e, 'strerror', None) or e}") from None
    finally:
        new.unlink(missing_ok=True)


# --------------------------------------------------------------------- what's said
@dataclass(frozen=True)
class Message:
    """What's said: a ``title``, the ``lines`` below it, how many alerts it's about (``count``), and how often each rule found something (``rules``)."""
    title: str
    lines: tuple[str, ...]
    count: int = 0
    rules: tuple[tuple[str, int], ...] = ()

    @property
    def text(self) -> str:
        """The lines, one below the other."""
        return "\n".join(self.lines)


def _plain(text: str, most: int = 200) -> str:
    t = " ".join("".join(c if c.isprintable() else " " for c in text[:most * 4]).split())
    return t if len(t) <= most else t[:most - 1] + "…"


def notify_message(alerts: "Sequence[Alert]", more: bool = False) -> Message:
    """What to say about alerts: the rules' names and how many each found, the most serious first.

    :param more: say about each which computer, account and address it was, and what happened
    """
    n = len(alerts)
    some = sorted(alerts, key=lambda a: (-RULE_LEVELS.index(a.level), -a.last.timestamp()))
    counts = Counter(_plain(a.rule, 120) for a in some)
    title = f"hearthglyph: {n:,} alerts" if n != 1 else "hearthglyph: an alert"
    if more:
        lines = [_plain(f"{a.rule}: " + ", ".join(x for x in (a.user, a.address, a.host) if x) + (f". {x}" if (x := a.text or a.message) else ""), 400) for a in some[:_LINES]]
        left = n - len(lines)
    else:
        lines = [f"{many:,} × {rule}" if many > 1 else rule for rule, many in counts.items()][:_LINES]
        left = n - sum(list(counts.values())[:_LINES])
    return Message(title, (*lines, *([f"and {left:,} more"] if left else [])), n, tuple(counts.items()))


# --------------------------------------------------------------- on this computer
_MAC = {"notification": "display notification (item 2 of argv) with title (item 1 of argv)", "window": "display alert (item 1 of argv) message (item 2 of argv) giving up after 45"}
# the name is Windows PowerShell's own: a program without one of its own isn't allowed to show any
_WINDOWS = {"notification": r"""$ErrorActionPreference = 'Stop'
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$text = [xml]'<toast><visual><binding template="ToastText02"><text id="1"></text><text id="2"></text></binding></visual></toast>'
$parts = $text.GetElementsByTagName('text')
$null = $parts.Item(0).AppendChild($text.CreateTextNode($env:HEARTHGLYPH_TITLE))
$null = $parts.Item(1).AppendChild($text.CreateTextNode($env:HEARTHGLYPH_TEXT))
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($text.OuterXml)
$from = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe')
$may = ''
try { $may = "$($from.Setting)" } catch { }
if ($may -like 'Disabled*') { throw "Windows' settings keep its notifications back: $may" }
$from.Show((New-Object Windows.UI.Notifications.ToastNotification $xml))
Start-Sleep -Milliseconds 500""",
            "window": "$null = (New-Object -ComObject WScript.Shell).Popup($env:HEARTHGLYPH_TEXT, 45, $env:HEARTHGLYPH_TITLE, 0x1030)"}


def _start(command: Sequence[str], settings: Mapping[str, str]) -> "tuple[int | None, str]":
    try:
        done = subprocess.run(list(command), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="locale", errors="replace", timeout=90, env={**os.environ, **settings}, **_no_window())
    except (OSError, subprocess.SubprocessError) as e:
        return None, str(e)
    return done.returncode, done.stderr or done.stdout


def _say_here(how: str, m: Message, run: Run, system: str) -> None:
    title, text, extra = m.title, _plain_lines(m.text), {}
    if system == "darwin":
        command = ["/usr/bin/osascript", "-e", "on run argv", "-e", _MAC[how], "-e", "end run", title, text]
    elif system == "win32":
        tool = os.environ.get("SystemRoot", r"C:\Windows") + r"\System32\WindowsPowerShell\v1.0\powershell.exe"
        command = [tool, "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(("$ProgressPreference = 'SilentlyContinue'\n" + _WINDOWS[how]).encode("utf-16-le")).decode("ascii")]
        extra = {"HEARTHGLYPH_TITLE": title, "HEARTHGLYPH_TEXT": text}
    else:
        if how == "window":
            raise NotifyError("on Linux there's only the notification")
        command = ["notify-send", "--app-name=hearthglyph", "--", title, html.escape(text, quote=False)]
    code, said = run(command, extra)
    if code != 0:
        words = _plain(re.sub(r"<[^>]*>|_x000[AD]_|#< CLIXML", " ", said), 300)
        raise NotifyError(f"this computer couldn't show it: {words or f'it stopped with {code}'}", hint="the package libnotify-bin, or libnotify, has notify-send" if code is None and system not in ("darwin", "win32") else None)


def _plain_lines(text: str) -> str:
    return "\n".join(_plain(x, 400) for x in text.split("\n"))


# --------------------------------------------------------------- to a web address
class _NoOther(urllib.request.HTTPRedirectHandler):
    """A message goes where it was meant to go, or nowhere."""

    def redirect_request(self, *_: Any, **__: Any) -> None:
        return None


def _post(request: urllib.request.Request) -> int:
    with urllib.request.build_opener(_NoOther).open(request, timeout=20) as r:
        r.read(1000)
        return r.status


def _request(s: NotifySettings, m: Message) -> urllib.request.Request:
    kind = s.service
    body: Any
    headers = {"User-Agent": "hearthglyph", "Content-Type": "application/json"}
    if kind == "ntfy":
        headers = {"User-Agent": "hearthglyph", "Title": m.title, "Content-Type": "text/plain; charset=utf-8"}
        data = m.text.encode("utf-8")[:3900].decode("utf-8", "ignore").encode("utf-8")
    else:
        if kind == "slack":
            safe = m.text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            body = {"text": f"*{m.title}*\n{safe}"}
        elif kind == "discord":
            body = {"content": f"**{m.title}**\n" + re.sub(r"([\\*_~`|>\[\]])", r"\\\1", m.text)[:1800], "allowed_mentions": {"parse": []}}
        else:
            body = {"title": m.title, "text": m.text, "alerts": m.count, "rules": [{"rule": rule, "count": n} for rule, n in m.rules]}
        data = json.dumps(body).encode("utf-8")
    to = urllib.parse.urlsplit(s.to)
    who, at, host = to.netloc.rpartition("@")
    if at:                                                             # a name and a password in the address
        headers["Authorization"] = "Basic " + base64.b64encode(urllib.parse.unquote(who).encode("utf-8")).decode("ascii")
    return urllib.request.Request(to._replace(netloc=host, fragment="").geturl(), data=data, headers=headers, method="POST")


def _send_away(s: NotifySettings, m: Message, post: Get) -> None:
    try:
        post(_request(s, m))
    except urllib.error.HTTPError as e:
        why = {401: "it wants to know who you are", 403: "it isn't allowed", 404: "there's nothing at that address", 410: "that address has been given up", 429: "it's had too many"}.get(e.code, "")
        if 300 <= e.code < 400:
            why = "it sends on to another address, which isn't followed"
        raise NotifyError(f"{s.place} didn't take it: it answered {e.code}" + (f", {why}" if why else "")) from None
    except (OSError, ValueError) as e:                                 # what goes wrong can have the address in it
        raise NotifyError(f"couldn't send it to {s.place}: {_plain(str(getattr(e, 'reason', None) or e).replace(s.to, s.place), 200)}") from None


def try_notify(settings: NotifySettings, post: Get = _post, run: Run = _start, system: str = "") -> list[tuple[str, str]]:
    """Send a test to everywhere that's set up, at once, whatever the hour: what each place is, and what went wrong there, or nothing."""
    settings.check()
    m = Message("hearthglyph: a test", ("This is how you'll be told of alerts.",), 0)
    out = []
    for name, place in _places(settings):
        try:
            _say_here(settings.here, m, run, system or sys.platform) if name == "here" else _send_away(settings, m, post)
            out.append((place, ""))
        except NotifyError as e:
            out.append((place, e.message + (f" ({e.hint})" if e.hint else "")))
    return out


def _places(s: NotifySettings) -> list[tuple[str, str]]:
    return ([("here", "this computer")] if s.here else []) + ([("away", s.place)] if s.to else [])


# ----------------------------------------------------------------- while it's gathered
class Notifier:
    """Tells of the alerts in a store that haven't been told of. How far it's got is kept in the store, so nothing is said twice or left out after a restart.

    :param settings: what gives the settings each time: :func:`load_notify`, unless you say
    :param post: what sends a request away
    :param run: what runs a command on this computer
    :param clock: what time it is, in seconds since 1970
    """

    def __init__(self, settings: Callable[[], NotifySettings] = load_notify, post: Get = _post, run: Run = _start, system: str = "", clock: Callable[[], float] = _time.time) -> None:
        self._settings, self._post, self._run, self._clock = settings, post, run, clock
        self._system = system or sys.platform
        self._failed: dict[str, tuple[int, float, str]] = {}           # for each place: how often it went wrong since it last went well, when to try again, and where it was going
        self.sent = 0

    def step(self, store: "LogStore") -> list[str]:
        """Say what there is to say, if it's time to. What went wrong is what it gives back."""
        s = self._settings()
        if not s.on:
            return []
        now = self._clock()
        there = store.noted(_NOTED)
        noted: dict[str, Any] = there if isinstance(there, dict) else {}
        if s.is_quiet(_dt.datetime.fromtimestamp(now)):
            return []
        wrong = []
        for name, place in reversed(_places(s)):                       # a window here can stay open for a while
            one = noted.get(name) or {}
            sent = [t for t in one.get("sent", ()) if now - 3600 < t <= now]
            times, again, where = self._failed.get(name, (0, 0.0, ""))
            target = s.to if name == "away" else s.here
            if len(sent) >= s.most or now < again and where == target:
                continue
            levels = RULE_LEVELS[RULE_LEVELS.index(s.at_least):]
            new = store._alerts(f"id > ? AND made >= ? AND normal IS NULL AND coalesce(done, 0) < changed AND level IN ({', '.join('?' * len(levels))})",
                                (int(one.get("upto", 0)), int((s.here_since if name == "here" else s.to_since) * 1e6), *levels))
            if not new or now - min(a.made.timestamp() for a in new) < _TOGETHER:
                continue
            try:
                if name == "here":
                    _say_here(s.here, notify_message(new, True), self._run, self._system)
                else:
                    _send_away(s, notify_message(new, s.more), self._post)
            except NotifyError as e:
                self._failed[name] = (times + 1, now + _AGAIN[min(times, len(_AGAIN) - 1)], target)
                wrong.append(f"you couldn't be told of alerts on {place}: {e.message}" + (f" ({e.hint})" if e.hint else "") + ". It's tried again")
                continue
            self._failed.pop(name, None)
            self.sent += 1
            noted[name] = {"upto": max(a.number for a in new), "sent": [*sent, now]}
            store.note(_NOTED, noted)
        return wrong
