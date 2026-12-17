"""The ``hearthglyph dns`` screen: a name's records, its mail set-up, what different resolvers
say about it, and the raw answer."""
from __future__ import annotations

from typing import Any, Callable, Sequence

from ..term import App, Keymap, Scene, TextInput, ask_text, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .dns import (COMMON_TYPES, PUBLIC_RESOLVERS, TYPES, Answer, DnsError, agreement, answer_text, query,
                  system_resolvers)

__all__ = ["DnsScene", "run_dns", "TABS"]

TABS = ("Records", "Mail", "Compare", "Raw")
LEVEL_STYLE = {"good": "good", "info": "muted", "warn": "warn", "bad": "bad"}


class DnsScene(Scene):
    """Look a name up. Type a name (or an address, for its PTR), optionally followed by record
    types (``example.com MX TXT``), and press enter. ``tab`` switches between Records, Mail (SPF,
    DMARC, DKIM and the rest), Compare (what other resolvers say) and Raw (the answer, as dig
    shows it); each is asked when you first open it. ``ctrl+s`` chooses the server, ``ctrl+y``
    copies what's shown.

    :param ask: what asks the questions (:func:`~hearthglyph.bench.dns.query` by default; tests
        pass their own, with the same arguments)
    """

    def __init__(self, text: str = "", server: str | None = None, ask: Callable[..., Answer] | None = None,
                 resolvers: Sequence[str] | None = None, tab: int = 0):
        self.input = TextInput(text, placeholder="a name and record types (example.com MX), or an address")
        self.input.focused = True
        self.server = server
        self.ask = ask or query
        self.resolvers = list(resolvers) if resolvers is not None else None
        self.tab = tab
        self.results: dict[str, Any] = {}
        self.busy: set[str] = set()
        self.errors: dict[str, str] = {}
        self.top = 0
        self.asked: tuple[str, tuple[str, ...]] | None = None
        self.keymap = Keymap(name="DNS")
        self.keymap.add("Choose the server", self.choose_server, "ctrl+s", group="DNS",
                        hint="blank for this computer's resolver")
        self.keymap.add("Copy what's shown", self.copy, "ctrl+y", group="DNS")
        self.keymap.add("Ask again", lambda: self.run(again=True), "ctrl+r", group="DNS")
        self._start = bool(text)

    def on_enter(self) -> None:
        if self._start:                                         # asked for on the command line
            self._start = False
            self.run()

    # ------------------------------------------------------------- asking
    def parsed(self) -> tuple[str, tuple[str, ...]]:
        parts = self.input.value.split()
        if not parts:
            return "", ()
        types = tuple(p.upper() for p in parts[1:])
        return parts[0], types

    def run(self, again: bool = False) -> None:
        """Ask the current tab's question about what's in the box (once per name, unless ``again``)."""
        name, types = self.parsed()
        if not name:
            return
        bad = [t for t in types if t not in TYPES and not t.startswith("TYPE")]
        if bad:
            self.errors = {"all": f"unknown record type {bad[0]} (try {', '.join(COMMON_TYPES)})"}
            return
        if (name, types) != self.asked:
            self.asked = (name, types)
            self.results, self.errors, self.top = {}, {}, 0
        tab = TABS[self.tab]
        if (tab in self.results or tab in self.busy) and not again:
            return
        work = self._work(tab, name, types)
        self.busy.add(tab)
        self.errors.pop(tab, None)
        key = (name, types)

        def done(result: Any) -> None:
            self.busy.discard(tab)
            if key == self.asked:
                self.results[tab] = result

        def failed(e: BaseException) -> None:
            self.busy.discard(tab)
            if key == self.asked:
                self.errors[tab] = getattr(e, "message", None) or str(e)
        self.app.run_in_thread(work, on_done=done, on_error=failed, name=f"dns {tab.lower()}")

    def _work(self, tab: str, name: str, types: tuple[str, ...]) -> Callable[[], Any]:
        srv, ask = self.server, self.ask
        if tab == "Records":
            wanted = types or COMMON_TYPES
            if _is_address(name):
                wanted = ("PTR",)

            def records() -> dict[str, Any]:
                from concurrent.futures import ThreadPoolExecutor

                def one(t: str) -> tuple[str, Any]:
                    try:
                        return t, ask(name, t, srv)
                    except DnsError as e:
                        return t, e
                with ThreadPoolExecutor(max_workers=8) as pool:
                    return dict(pool.map(one, wanted))
            return records
        if tab == "Mail":
            from .mailauth import check_mail
            return lambda: check_mail(name, srv, ask=lambda n, t: ask(n, t, srv))
        if tab == "Compare":
            t = types[0] if types else ("PTR" if _is_address(name) else "A")
            servers = self.resolvers or list(dict.fromkeys(system_resolvers() + list(PUBLIC_RESOLVERS)))

            def comparing() -> list[tuple[str, Any]]:
                from concurrent.futures import ThreadPoolExecutor

                def one(s: str) -> tuple[str, Any]:
                    try:
                        return s, ask(name, t, s)
                    except DnsError as e:
                        return s, e
                with ThreadPoolExecutor(max_workers=8) as pool:
                    return list(pool.map(one, servers))
            return comparing
        t = types[0] if types else ("PTR" if _is_address(name) else "A")
        return lambda: ask(name, t, srv)

    def choose_server(self) -> None:
        def done(text: str) -> None:
            self.server = text.strip() or None
            self.asked = None
            self.run()
        ask_text(self.app, "DNS server", "Ask which server? (an address, address:port, or blank for this computer's)",
                 on_submit=done, value=self.server or "")

    def copy(self) -> None:
        lines = [t for t, _ in self.lines(200)]
        if lines:
            self.app.copy("\n".join(lines))
            self.app.toast("copied")

    # --------------------------------------------------------------- keys
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev == "enter":
            self.run()
        elif ev == "tab":
            self.tab = (self.tab + 1) % len(TABS)
            self.top = 0
            if self.asked:
                self.run()
        elif ev in ("pageup", "pagedown"):
            self.top = max(0, self.top + (-10 if ev == "pageup" else 10))
        elif ev in ("up", "down"):
            self.top = max(0, self.top + (-1 if ev == "up" else 1))
        elif ev == "escape":
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
        else:
            return self.input.handle(ev)
        return True

    # -------------------------------------------------------------- drawing
    def lines(self, width: int) -> list[tuple[str, str]]:
        """What the current tab shows, as (text, style name) lines."""
        tab = TABS[self.tab]
        if "all" in self.errors:
            return [("✖ " + self.errors["all"], "bad")]
        if tab in self.errors:
            return [("✖ " + self.errors[tab], "bad")]
        if tab in self.busy:
            return [("asking…", "muted")]
        got = self.results.get(tab)
        if got is None:
            return [("press enter to ask", "muted")] if self.asked or self.input.value.strip() else []
        out: list[tuple[str, str]] = []
        if tab == "Records":
            for t, a in got.items():
                if isinstance(a, DnsError):
                    out.append((f"{t:<6} ✖ {a.message}", "bad"))
                    continue
                recs = a.records(t) or [r for r in a.answers if r.type == "CNAME"]
                head = f"{t:<6} {a.rcode}" if a.rcode != "NOERROR" else f"{t:<6}"
                if not recs:
                    out.append((f"{head} {'(none)' if a.rcode == 'NOERROR' else ''}".rstrip(), "muted"))
                for i, r in enumerate(recs):
                    lead = head if i == 0 else " " * 6
                    via = f" ({r.type} for {r.name})" if r.type != t else ""
                    for j, part in enumerate(wrap(r.text + via, max(10, width - 16)) or [""]):
                        out.append(((f"{lead} {r.ttl:>7}  " if j == 0 else " " * 16) + part, "text"))
                out.append(("", "text"))
            ms = [a.ms for a in got.values() if isinstance(a, Answer)]
            srv = next((a.server for a in got.values() if isinstance(a, Answer)), self.server or "")
            if ms:
                out.append((f"from {srv}, {max(ms):.0f} ms at most", "muted"))
        elif tab == "Mail":
            for title, sec in got.sections.items():
                out.append((title, "title"))
                for r in sec["records"]:
                    for j, part in enumerate(wrap(r, max(10, width - 4))):
                        out.append(("  " + part, "text"))
                for f in sec["findings"]:
                    for j, part in enumerate(wrap(str(f), max(10, width - 4))):
                        out.append((("  " if j == 0 else "    ") + part, LEVEL_STYLE[f.level]))
                out.append(("", "text"))
        elif tab == "Compare":
            groups = agreement(got)
            names = {s: PUBLIC_RESOLVERS.get(s, "yours" if s in system_resolvers() else "") for s, _ in got}
            out.append(("They all agree." if len(groups) == 1 else f"They give {len(groups)} different answers.",
                        "good" if len(groups) == 1 else "warn"))
            out.append(("", "text"))
            for answer, servers in groups.items():
                for part in wrap(answer, max(10, width - 2)):
                    out.append((part, "bad" if answer.startswith("✖") else "text"))
                for s in servers:
                    a = dict(got)[s]
                    ms = f"{a.ms:6.0f} ms" if isinstance(a, Answer) else " " * 9
                    out.append((f"  {ms}  {s}" + (f"  ({names[s]})" if names.get(s) else ""), "muted"))
                out.append(("", "text"))
        else:
            out += [(ln, "text") for ln in answer_text(got).splitlines()]
        return out

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        server = self.server or "this computer's resolver"
        self.input.draw(panel(s, Rect(0, 0, W, 3), f"Name · asking {server}", focus=True))
        tabs = "  ".join(f"[{'bold' if i == self.tab else 'dim'}]{name}[/]" for i, name in enumerate(TABS))
        box = panel(s, Rect(0, 3, W, H - 4), None)
        s.markup(2, 3, f" {tabs} ")
        lines = self.lines(box.width)
        if not lines and not self.asked:
            tips = ["Type a name and press enter: its A, AAAA, CNAME, MX, NS, TXT, SOA and CAA records.",
                    "Add types to ask for those instead: example.com MX TXT. An address asks for its PTR.",
                    "", "Mail checks SPF, DMARC and DKIM (and MX, MTA-STS, TLS reporting, BIMI).",
                    "Compare asks this computer's resolvers and the public ones, and shows where they differ.",
                    "Raw is the whole answer, as dig shows it."]
            lines = [(t, "muted") for t in tips]
        self.top = min(self.top, max(0, len(lines) - box.height))
        for i, (text, style) in enumerate(lines[self.top:self.top + box.height]):
            box.text(0, i, truncate(text, box.width), getattr(th, style, th.text))
        key_hints(s, H - 1, [("enter", "ask"), ("tab", TABS[(self.tab + 1) % len(TABS)]), ("ctrl+s", "server"),
                             ("ctrl+r", "again"), ("ctrl+y", "copy"), ("?", "keys"), ("esc", "quit")])


def _is_address(text: str) -> bool:
    import ipaddress
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return False


def run_dns(text: str = "", server: str | None = None, tab: int = 0, **app_options: Any) -> None:
    """Open the DNS screen."""
    app = App(DnsScene(text, server, tab=tab), title="dns", **app_options)
    app.keymap.standard()
    app.run()
