"""The ``hearthglyph headers`` screen: paste an email's headers (or open a ``.eml``) and read what
they say: the verdict and warning signs, the route it took, the receiving server's checks, every
header, and the links and attachments in the body."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Sequence

from ..errors import HearthglyphException
from ..term import App, Keymap, Scene, TextArea, confirm, gauge, key_hints, panel, pick_file
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .headers import Analysis, HeaderError, _duration, analyse, network_findings

__all__ = ["HeadersScene", "run_headers", "TABS"]

TABS = ("Summary", "Route", "Checks", "Headers", "Body")
LEVEL_STYLE = {"good": "good", "info": "muted", "warn": "warn", "bad": "bad"}


class HeadersScene(Scene):
    """Paste an email's headers into the box and press ``ctrl+r`` (or open a ``.eml`` with
    ``ctrl+o``). Then ``tab`` goes through Summary, Route, Checks, Headers and Body; ``e``
    goes back to the text; ``ctrl+n`` checks the sender over DNS (after asking); ``ctrl+y`` copies
    the report.

    :param checker: what runs the DNS checks (:func:`~hearthglyph.bench.headers.network_findings`
        by default; tests pass their own)
    """

    def __init__(self, text: str = "", own: Sequence[str] = (), checker: Callable[[Analysis], list] | None = None):
        self.own = list(own)
        self.editor = TextArea(text)
        self.editor.focused = True
        self.analysis: Analysis | None = None
        self.error: str | None = None
        self.editing = True
        self.tab = 0
        self.top = 0
        self.net: list | None = None
        self.net_busy = False
        self.net_error: str | None = None
        self.checker = checker
        self.keymap = Keymap(name="Headers")
        self.keymap.add("Read them", self.run, "ctrl+r", group="Headers")
        self.keymap.add("Back to the text", self.edit, group="Headers", hint="e")
        self.keymap.add("Open an email (.eml)", self.open, "ctrl+o", group="Headers")
        self.keymap.add("Check the sender over DNS", self.ask_network, "ctrl+n", group="Headers",
                        hint="its DMARC, and each DKIM signature's key")
        self.keymap.add("Copy the report", self.copy, "ctrl+y", group="Headers")
        if text.strip():
            self.run()

    # -------------------------------------------------------------- actions
    def run(self) -> None:
        try:
            self.analysis, self.error = analyse(self.editor.text, self.own), None
        except HeaderError as e:
            self.analysis, self.error = None, e.message + (f" ({e.hint})" if e.hint else "")
            return
        self.editing, self.tab, self.top = False, 0, 0
        self.net, self.net_error = None, None

    def edit(self) -> None:
        self.editing = True

    def open(self) -> None:
        def done(path) -> None:
            try:
                data = Path(path).read_bytes()
            except OSError as e:
                self.app.toast(f"couldn't read it: {e.strerror or e}", "bad")
                return
            self.editor.text = data.decode("utf-8", "replace")
            try:
                self.analysis, self.error = analyse(data, self.own), None
            except HearthglyphException as e:
                self.analysis, self.error = None, e.message
                return
            self.editing, self.tab, self.top, self.net = False, 0, 0, None
        pick_file(self.app, patterns=["*.eml", "*.txt", "*"], on_pick=done)

    def copy(self) -> None:
        if self.analysis:
            text = self.analysis.text()
            if self.net:
                text += "\nSender checks (DNS)\n" + "\n".join(f"  {f}" for f in self.net) + "\n"
            self.app.copy(text)
            self.app.toast("report copied")

    def ask_network(self) -> None:
        a = self.analysis
        if a is None or self.net_busy:
            return
        if not a.from_domain and not a.dkim_signatures:
            self.app.toast("there's no sender domain to check", "warn")
            return
        confirm(self.app, "Check the sender", f"This asks DNS about {a.from_domain or 'the signers'}: its DMARC "
                "record, and the key for each DKIM signature. Nothing is sent to the sender.",
                self.run_network, yes="Check", no="Cancel")

    def run_network(self) -> None:
        a = self.analysis
        if a is None:
            return
        fn = self.checker or network_findings
        self.net_busy, self.net_error = True, None

        def done(found: list) -> None:
            if a is self.analysis:
                self.net, self.net_busy = found, False
                self.tab = TABS.index("Checks")

        def failed(e: BaseException) -> None:
            self.net_busy, self.net_error = False, getattr(e, "message", None) or str(e)
        self.app.run_in_thread(lambda: fn(a), on_done=done, on_error=failed, name="sender checks")

    # ----------------------------------------------------------------- keys
    def handle(self, ev) -> bool:
        if self.editing:
            if isinstance(ev, Key) and ev == "escape":
                if self.analysis is not None:
                    self.editing = False
                elif len(self.app.stack) > 1:
                    self.app.pop(self)
                else:
                    self.app.quit()
                return True
            return self.editor.handle(ev)
        if not isinstance(ev, Key):
            return False
        if ev == "tab":
            tabs = self._tabs()
            self.tab = (self.tab + 1) % len(tabs)
            self.top = 0
        elif ev == "shift+tab":
            self.tab = (self.tab - 1) % len(self._tabs())
            self.top = 0
        elif ev in ("up", "down"):
            self.top = max(0, self.top + (1 if ev == "down" else -1))
        elif ev in ("pageup", "pagedown"):
            self.top = max(0, self.top + (10 if ev == "pagedown" else -10))
        elif ev in ("e", "enter"):
            self.editing = True
        elif ev in ("escape", "q"):
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
        else:
            return False
        return True

    def _tabs(self) -> tuple[str, ...]:
        a = self.analysis
        return TABS if a is not None and a.has_body else TABS[:-1]

    # -------------------------------------------------------------- drawing
    def lines(self, width: int) -> list[tuple[str, str]]:
        """What the current tab shows, as (text, style name) lines."""
        a = self.analysis
        if a is None:
            return []
        tab = self._tabs()[min(self.tab, len(self._tabs()) - 1)]
        out: list[tuple[str, str]] = []

        def add(text: str, style: str = "text", indent: int = 0) -> None:
            for i, part in enumerate(wrap(text, max(10, width - indent - 2)) or [""]):
                out.append((" " * (indent if i == 0 else indent + 2) + part, style))
        if tab == "Summary":
            for k, v in (("From", f"{a.from_name} <{a.from_addr}>" if a.from_name else a.from_addr),
                         ("Reply-To", ", ".join(a.reply_to)), ("Return-Path", a.return_path),
                         ("Subject", a.subject), ("Date", f"{a.date:%a %d %b %Y %H:%M %z}" if a.date else ""),
                         ("Sent with", a.mailer)):
                if v:
                    for i, part in enumerate(wrap(v, max(10, width - 14)) or [""]):
                        out.append(((f"{k:<12}" if i == 0 else " " * 12) + part, "text"))
            out.append(("", "text"))
            if a.signs:
                out.append(("Warning signs", "title"))
                for sgn in sorted(a.signs, key=lambda x: -x.weight):
                    add(str(sgn), "bad" if sgn.weight >= 25 else "warn" if sgn.weight >= 10 else "text", 2)
            else:
                out.append(("Nothing stands out.", "good"))
            if a.notes:
                out.append(("", "text"))
                for n in a.notes:
                    add("· " + n, "muted")
        elif tab == "Route":
            if not a.hops:
                add("No Received headers: the route isn't in what was pasted.", "muted")
            total = a.total_delay
            if total is not None:
                add(f"{len(a.hops)} hops, {_duration(total)} from first to last", "muted")
                out.append(("", "text"))
            for i, h in enumerate(a.hops, 1):
                came = h.from_rdns or h.from_host or "(inside the receiver)"
                ip = f" [{h.from_ip}]" if h.from_ip and h.from_ip != came else ""
                delay = f"  +{_duration(h.delay)}" if h.delay is not None else ""
                add(f"{i}. {came}{ip}", "title")
                add(f"→ {h.by_host or '?'}  {h.protocol}{'  encrypted' if h.tls else ''}{delay}",
                    "warn" if h.delay is not None and (h.delay > 600 or h.delay < -300) else "text", 3)
                if h.from_host and h.from_rdns and h.from_host.lower() != h.from_rdns:
                    add(f"called itself {h.from_host}", "muted", 3)
                if h.date:
                    add(f"{h.date:%Y-%m-%d %H:%M:%S %z}", "muted", 3)
        elif tab == "Checks":
            if a.auth:
                add(f"What {a.auth[0].server or 'the receiving server'} concluded", "title")
                for r in a.auth:
                    style = "good" if r.result == "pass" else "bad" if r.result in ("fail", "permerror") else "warn"
                    add(str(r), style, 2)
                    if r.comment:
                        add(r.comment, "muted", 4)
            else:
                add("No Authentication-Results header.", "muted")
            others = [r for r in a.all_auth if r not in a.auth]
            if others:
                out.append(("", "text"))
                add("Earlier servers said (they can be forged; trust your own server's)", "muted")
                for r in others:
                    add(f"{r.server}: {r}", "muted", 2)
            if a.received_spf:
                out.append(("", "text"))
                add("Received-SPF: " + a.received_spf, "text")
            if a.dkim_signatures:
                out.append(("", "text"))
                add("DKIM signatures", "title")
                for sig in a.dkim_signatures:
                    add(f"{sig.get('d', '?')} (selector {sig.get('s', '?')}, {sig.get('a', '?')})", "text", 2)
                    if sig.get("h"):
                        add("signs: " + sig["h"].replace(":", ", "), "muted", 4)
            if self.net_busy:
                out += [("", "text"), ("checking the sender over DNS…", "muted")]
            elif self.net_error:
                out += [("", "text"), ("✖ " + self.net_error, "bad")]
            elif self.net is not None:
                out.append(("", "text"))
                add("The sender, checked over DNS", "title")
                for f in self.net:
                    add(str(f), LEVEL_STYLE[f.level], 2)
            else:
                out.append(("", "text"))
                add("ctrl+n checks the sender's DMARC and DKIM keys over DNS.", "muted")
        elif tab == "Headers":
            for k, v in a.headers:
                add(f"{k}: {v}", "text")
        else:
            if a.attachments:
                add("Attachments", "title")
                for att in a.attachments:
                    add(f"{att['name']}  ({att['type']}, {att['size']:,} bytes)", "text", 2)
                out.append(("", "text"))
            add(f"Links ({len(a.links)})", "title")
            for href, label in a.links:
                from .url import defang
                add(defang(href), "text", 2)
                if label and label != href:
                    add(f"shown as: {label}", "muted", 4)
        return out

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        if self.editing:
            box = panel(s, Rect(0, 0, W, H - 1), "Paste an email's headers (or the whole message)", focus=True)
            if not self.editor.text.strip():
                tips = ["In most mail apps: Show original, View source, or View message source.",
                        "Paste it all here, then ctrl+r. Or ctrl+o opens a saved .eml file.", "",
                        "Nothing is contacted unless you ask (ctrl+n checks the sender over DNS)."]
                for i, t in enumerate(tips):
                    box.text(1, 1 + i, truncate(t, box.width - 2), th.muted)
            else:
                self.editor.draw(box)
            if self.error:
                s.text(1, H - 2, truncate("✖ " + self.error, W - 2), th.bad)
            key_hints(s, H - 1, [("ctrl+r", "read them"), ("ctrl+o", "open .eml"), ("?", "keys"), ("esc", "quit")])
            return
        a = self.analysis
        assert a is not None
        colour = th.bad if a.score >= 50 else th.warn if a.score >= 20 else th.good
        s.text(1, 0, f"{a.verdict.upper()}  {a.score}/100", colour + "bold")
        gauge(s, 30, 0, max(4, W - 32), a.score, 100, fill=colour)
        s.text(1, 1, truncate(a.subject or "(no subject)", W - 2), th.text + "bold")
        tabs = self._tabs()
        self.tab = min(self.tab, len(tabs) - 1)
        names = "  ".join(f"[{'bold' if i == self.tab else 'dim'}]{t}[/]" for i, t in enumerate(tabs))
        box = panel(s, Rect(0, 2, W, H - 3), None)
        s.markup(2, 2, f" {names} ")
        lines = self.lines(box.width)
        self.top = min(self.top, max(0, len(lines) - box.height))
        for i, (text, style) in enumerate(lines[self.top:self.top + box.height]):
            box.text(0, i, truncate(text, box.width), getattr(th, style, th.text))
        key_hints(s, H - 1, [("tab", tabs[(self.tab + 1) % len(tabs)]), ("e", "edit"), ("ctrl+n", "check sender"),
                             ("ctrl+y", "copy"), ("ctrl+o", "open"), ("?", "keys"), ("q", "quit")])


def run_headers(text: str = "", own: Sequence[str] = (), **app_options: Any) -> None:
    """Open the headers screen (with ``text`` already read, if given)."""
    app = App(HeadersScene(text, own), title="headers", **app_options)
    app.keymap.standard()
    app.run()
