"""The ``hearthglyph scan`` screen: the devices on your network, found as you watch."""
from __future__ import annotations

from typing import Any, Callable, Sequence

from ..errors import HearthglyphException
from ..term import App, Column, Keymap, Scene, Table, TextInput, confirm, gauge, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.markup import escape
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .scan import Host, LocalNetwork, Scan, Scanner, local_networks, outside, parse_targets

__all__ = ["ScanScene", "run_scan", "HOW"]

#: The ways a device can have answered, in plain words
HOW = {"ping": "a ping", "port": "a connection", "neighbour": "its hardware address", "mdns": "mDNS", "upnp": "UPnP",
       "windows": "Windows' names"}
_SIDE = 40


def _number(address: str) -> tuple[int, ...]:
    return tuple(int(p) for p in address.split("."))


class ScanScene(Scene):
    """Find the devices on a network. Type what to scan (this computer's network is filled in for you) and
    press enter; devices appear as they answer. Then enter checks the chosen device's ports, ``r`` scans
    again, ``t`` changes what to scan, ``x`` stops, ``s`` sorts and ``ctrl+y`` copies the list. An address
    that isn't on a private network is scanned only after you confirm that it's yours to test.

    :param targets: what to scan; with some given, it starts at once
    :param pace: questions a second
    :param networks: what lists this computer's networks, and ``scanner`` what scans (tests pass their own)
    :param mine: whether you've already said that addresses outside your network are yours to test
    """

    def __init__(self, targets: Sequence[str] = (), pace: float = 100, timeout: float = 1.5, mine: bool = False,
                 networks: Callable[[], list[LocalNetwork]] | None = None, scanner: Callable[..., Scanner] | None = None,
                 checker: Callable[..., Any] | None = None):
        self.networks = networks or local_networks
        self.scanner = scanner or Scanner
        self.checker = checker
        self.pace, self.timeout, self.mine = pace, timeout, mine
        self.nets: list[LocalNetwork] = []
        self.input = TextInput(" ".join(targets), placeholder="192.168.1.0/24, 192.168.1.1-50 or nas.local")
        self.input.focused = True
        self.table = Table([Column("address", width=15, sort_key=_number), Column("name", width="3*", fmt=escape),
                            Column("what", "What it is", width="4*", fmt=escape),
                            Column("mac", "Hardware address", width=17), Column("ms", "ms", width=6, align="right")],
                           on_select=self.check, empty_text="nothing yet")
        self.table.sort_by("address")
        self.rows: dict[str, dict[str, Any]] = {}
        self.scan: Scan | None = None
        self.now: Scanner | None = None
        self.error = ""
        self._start = bool(targets)
        self._dirty = False
        self.keymap = Keymap(name="Scan")
        self.keymap.add("Stop", self.stop, "ctrl+x", group="Scan")
        self.keymap.add("Copy the list", self.copy, "ctrl+y", group="Scan")

    # ---------------------------------------------------------------- running
    def on_enter(self) -> None:
        def done(nets: list[LocalNetwork]) -> None:
            self.nets = nets
            if nets and not self.input.value and self.now is None:
                self.input.value = nets[0].target
                self.input.cursor = len(self.input.value)
        if not self.nets:
            self.app.run_in_thread(self.networks, on_done=done, on_error=lambda e: None, name="networks")
        if self._start:
            self._start = False
            self.run()

    @property
    def busy(self) -> bool:
        """Whether it's scanning."""
        return self.now is not None and self.now.progress < 1 and self.now.error is None

    def run(self) -> None:
        """Scan what's typed."""
        if self.busy:
            return
        texts = self.input.value.replace(",", " ").split()
        self.error = "" if texts else "say what to scan, like 192.168.1.0/24"
        if not texts:
            return

        def failed(e: BaseException) -> None:
            self.error = (getattr(e, "message", "") or str(e)) + (f" ({e.hint})" if getattr(e, "hint", None) else "")
        # a name has to be looked up first, which can take a while
        self.app.run_in_thread(lambda: parse_targets(texts), on_done=self._ready, on_error=failed, name="targets")

    def _ready(self, addresses: list[str]) -> None:
        away = [] if self.mine else outside(addresses)
        if not away:
            self._go(addresses)
            return
        what = f"{away[0]} isn't" if len(away) == 1 else f"{len(away):,} of these addresses, from {away[0]}, aren't"
        confirm(self.app, "Is it yours?", f"{what} on a private network. Scan only what's yours, or what you have "
                "permission to test: scanning other people's computers can be against the law and their rules.",
                lambda: self._go(addresses), yes="It's mine: scan it", no="Cancel")

    def _go(self, addresses: list[str]) -> None:
        if self.busy:
            return
        try:
            self.now = self.scanner(addresses, pace=self.pace, timeout=self.timeout, on_change=self._heard)
        except HearthglyphException as e:
            self.error = e.message
            return
        self.rows.clear()
        self.table.set_rows([])
        self.scan = None
        self._focus(False)
        self.now.start()

    def _heard(self) -> None:                                        # from the scanner's thread
        if not self._dirty:
            self._dirty = True
            self.app.call_soon(self._refresh)

    def _refresh(self) -> None:
        self._dirty = False
        if self.now is None:
            return
        if self.now.error is not None:
            e = self.now.error
            self.error = getattr(e, "message", "") or str(e)
        self.scan = self.now.so_far()
        for gone in set(self.rows) - set(self.scan.hosts):
            del self.rows[gone]
        for h in self.scan.found:
            row = self.rows.setdefault(h.address, {})                # the same row each time, so the choice stays put
            ms = "" if h.ms is None else f"{h.ms:.1f}" if h.ms < 10 else f"{h.ms:.0f}"
            row.update(address=h.address, name=h.name, what=h.what + ("silent now" if not h.what else " (silent now)") * h.quiet,
                       mac=h.mac, ms=ms, host=h)
        self.table.set_rows(self.rows.values())

    # ---------------------------------------------------------------- actions
    def _focus(self, typing: bool) -> None:
        self.input.focused, self.table.focused = typing, not typing

    def stop(self) -> None:
        """Stop the scan, keeping what it found."""
        if self.now is not None and self.busy:
            self.now.stop()

    def check(self, row: dict[str, Any]) -> None:
        """Check the chosen device's ports."""
        from .ports_ui import CheckScene
        self.app.push(CheckScene(f"{row['address']} common", checker=self.checker, start=True))

    def copy(self) -> None:
        """Copy the list, tab-separated."""
        if self.rows:
            self.app.copy("\n".join("\t".join((r["address"], r["name"], r["what"], r["mac"])) for r in self.table.view) + "\n")
            self.app.toast("copied")

    def on_exit(self) -> None:
        self.stop()

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return self.table.handle(ev)
        if self.input.focused:
            if ev == "enter":
                self.run()
            elif ev == "escape" and self.now is not None:
                self._focus(False)
            elif ev == "escape":
                self._leave()
            else:
                return self.input.handle(ev)
            return True
        if ev == "r":
            self.run()
        elif ev in ("t", "tab"):
            self._focus(True)
        elif ev == "x":
            self.stop()
        elif ev in ("escape", "q"):
            self._leave()
        else:
            return self.table.handle(ev)
        return True

    def _leave(self) -> None:
        self.stop()
        if len(self.app.stack) > 1:
            self.app.pop(self)
        else:
            self.app.quit()

    # ---------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        self.input.draw(panel(s, Rect(0, 0, W, 3), "Find the devices on a network", focus=self.input.focused))
        if self.error:
            s.text(1, 3, truncate("✖ " + self.error, W - 2), th.bad)
        elif self.busy:
            doing = f"{self.now.doing}: {len(self.rows)} found"      # type: ignore[union-attr]
            s.text(1, 3, truncate(doing, W - 2), th.muted)
            if W > 60:
                gauge(s, 46, 3, W - 48, self.now.progress, 1.0)      # type: ignore[union-attr]
        elif self.scan is not None:
            n = len(self.scan.hosts)
            s.text(1, 3, truncate(f"{n} device{'s' if n != 1 else ''} among {self.scan.asked:,} "
                                  f"address{'es' if self.scan.asked != 1 else ''}, in {self.scan.seconds:.0f} s", W - 2), th.title)
        if self.now is None:
            self._welcome(panel(s, Rect(0, 4, W, H - 5), None))
        else:
            notes = [part for n in (self.scan.notes if self.scan else []) for part in wrap("· " + n, W - 4)][:4]
            side = _SIDE if W >= 100 else 0
            height = H - 5 - len(notes)
            self.table.draw(panel(s, Rect(0, 4, W - side, height), "Devices", focus=self.table.focused))
            if side:
                self._details(panel(s, Rect(W - side, 4, side, height), "This one"))
            for i, line in enumerate(notes):
                s.text(1, H - 1 - len(notes) + i, truncate(line, W - 2), th.muted)
        if self.input.focused:
            hints = [("enter", "scan"), ("esc", "back" if self.now is not None else "quit")]
        elif self.busy:
            hints = [("x", "stop"), ("enter", "check its ports"), ("?", "keys"), ("q", "quit")]
        else:
            hints = [("enter", "check its ports"), ("r", "again"), ("t", "scan something else"), ("s", "sort"),
                     ("ctrl+y", "copy"), ("?", "keys"), ("q", "quit")]
        key_hints(s, H - 1, hints)

    def _welcome(self, box: Surface) -> None:
        th = _theme()
        y = 0
        if self.nets:
            box.text(0, y, "This computer is on:", th.title)
            for net in self.nets[:6]:
                y += 1
                box.text(2, y, truncate(f"{str(net.network):<18} {net.name}, as {net.address}" + (" (the way to the internet)" * net.main),
                                        box.width - 2), th.text)
            y += 2
        for text in ("Each address is asked a few harmless questions, at a steady pace: a ping, its name, and what it is. "
                     "Nothing is logged in to.",
                     "Scan only networks that are yours, or that you have permission to test. A café's or an office's "
                     "Wi-Fi is somebody else's."):
            for part in wrap(text, box.width - 1):
                if y < box.height:
                    box.text(0, y, part, th.muted)
                y += 1
            y += 1

    def _details(self, box: Surface) -> None:
        th = _theme()
        row = self.table.current
        if row is None:
            return
        h: Host = row["host"]
        lines = [(h.name or h.address, th.title), (h.address, th.text)]
        if h.what:
            lines.append((h.what, th.text))
        lines.append(("", th.text))
        if h.mac:
            lines.append((h.mac, th.text))
        if h.made_up:
            lines.append(("A made-up hardware address, as phones and virtual machines use.", th.muted))
        if h.software:
            lines.append((f"Runs {h.software}", th.text))
        others = [f"{n} ({'its network' if k == 'dns' else HOW.get(k, k)})" for k, n in sorted(h.named.items()) if n != h.name]
        if others:
            lines.append(("Also called " + ", ".join(others), th.muted))
        if h.ports:
            lines.append(("Accepts connections on " + ", ".join(map(str, sorted(h.ports))), th.text))
        if h.quiet:
            lines.append(("This computer remembers it, but it hasn't answered: asleep, or gone.", th.warn))
        elif h.how:
            lines.append(("Answered with " + ", ".join(HOW.get(k, k) for k in sorted(h.how)), th.muted))
        y = 0
        for text, style in lines:
            for part in wrap(text, box.width) or [""]:
                if y < box.height:
                    box.text(0, y, truncate(part, box.width), style)
                y += 1


def run_scan(targets: Sequence[str] = (), pace: float = 100, timeout: float = 1.5, mine: bool = False,
             **app_options: Any) -> None:
    """Open the scan screen."""
    app = App(ScanScene(targets, pace, timeout, mine), title="scan", **app_options)
    app.keymap.standard()
    app.run()
