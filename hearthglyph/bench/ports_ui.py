"""The ``hearthglyph ports`` screens: what's listening on this computer, and a connect check of a
host you own."""
from __future__ import annotations

from typing import Any, Callable

from ..errors import HearthglyphException
from ..term import App, Keymap, RecordView, Scene, TextInput, confirm, gauge, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .ports import COMMON, Listening, PortResult, check, findings, is_own_network, listening, parse_ports

__all__ = ["PortsScene", "CheckScene", "run_ports"]

COLUMNS = ["port", "proto", "address", "reach", "service", "process", "pid"]


class PortsScene(Scene):
    """This computer's listening ports: which program, bound where, and who can reach it. ``r``
    looks again; enter talks to the port chosen (in the sockets screen); ``c`` checks a host's
    ports; ``/`` filters (``reach ~ every``, ``process ~ python``).

    :param lister: what lists the ports (:func:`~hearthglyph.bench.ports.listening`; tests pass their own)
    """

    def __init__(self, lister: Callable[[], list[Listening]] | None = None,
                 checker: Callable[..., list[PortResult]] | None = None):
        self.lister = lister or listening
        self.checker = checker
        self.ports: list[Listening] = []
        self.view: RecordView | None = None
        self.busy = False
        self.keymap = Keymap(name="Ports")
        self.keymap.add("Look again", self.refresh, "r", group="Ports")
        self.keymap.add("Check a host's ports", self.check_host, "c", group="Ports")

    def on_enter(self) -> None:
        if self.view is None:
            self.refresh()

    def refresh(self) -> None:
        if self.busy:
            return
        self.busy = True

        def done(found: list[Listening]) -> None:
            self.busy = False
            self.ports = found
            rows = [{"port": p.port, "proto": p.proto, "address": p.address, "reach": p.reach,
                     "service": p.service, "process": p.process, "pid": p.pid or "", "_p": p} for p in found]
            self.view = RecordView(COLUMNS, rows, app=self.app, title="Listening here")
            self.view.table.on_select = self.talk
            self.view.focused = True

        def failed(e: BaseException) -> None:
            self.busy = False
            self.app.toast(f"couldn't list the ports: {e}", "bad")
        self.app.run_in_thread(self.lister, on_done=done, on_error=failed, name="ports")

    def talk(self, row: dict) -> None:
        p: Listening = row["_p"]
        if not p.proto.startswith("tcp"):
            self.app.toast("only TCP ports can be talked to like this", "warn")
            return
        from .sockets_ui import SocketScene
        host = "127.0.0.1" if p.proto == "tcp" else "::1"
        if p.reach == "one address":
            host = p.address
        self.app.push(SocketScene(host, p.port))

    def check_host(self) -> None:
        self.app.push(CheckScene(checker=self.checker))

    def handle(self, ev) -> bool:
        if self.view is not None and self.view.handle(ev):
            return True
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.quit()
            return True
        return False

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        notes = findings(self.ports)
        y = 0
        for level, text in notes[:4]:
            for i, part in enumerate(wrap(("⚠ " if level == "warn" else "· ") + text, W - 4)[:2]):
                s.text(1 if i == 0 else 3, y, truncate(part, W - 2), th.warn if level == "warn" else th.muted)
                y += 1
        if self.view is not None:
            self.view.draw(s.sub(0, y, W, H - 1 - y))
        elif self.busy:
            s.text(1, y, "looking…", th.muted)
        if self.view is not None and not self.ports:
            s.text(1, y + 2, "This system didn't list any (it may need administrator rights).", th.muted)
        key_hints(s, H - 1, [("enter", "talk to it"), ("r", "again"), ("c", "check a host"), ("?", "keys"),
                             ("q", "quit")])


class CheckScene(Scene):
    """Check a host's ports: type ``host ports`` (``192.168.1.10 common``, ``nas.local 22,80,443``,
    ``10.0.0.5 8000-8100``) and press enter. A host outside this computer and your private network
    is checked only after you confirm it's yours to test. Up to 1024 ports at a time.

    :param checker: what checks (:func:`~hearthglyph.bench.ports.check`; tests pass their own)
    """

    def __init__(self, text: str = "", checker: Callable[..., list[PortResult]] | None = None,
                 timeout: float = 1.0, start: bool = False):
        self.input = TextInput(text, placeholder="a host and ports: 192.168.1.10 common, or nas.local 22,80,443")
        self.input.focused = True
        self.checker = checker or check
        self.timeout = timeout
        self.results: list[PortResult] | None = None
        self.host = ""
        self.error: str | None = None
        self.busy = False
        self.done_n = self.total = 0
        self.show_all = False
        self.top = 0
        self._start = start and bool(text.strip())
        self.keymap = Keymap(name="Check")
        self.keymap.add("Show closed ports too", self.toggle_all, "ctrl+t", group="Check")
        self.keymap.add("Copy the results", self.copy, "ctrl+y", group="Check")

    def on_enter(self) -> None:
        if self._start:
            self._start = False
            self.run()

    def parsed(self) -> tuple[str, list[int]]:
        parts = self.input.value.split(None, 1)
        if not parts:
            raise HearthglyphException("type a host, then the ports", hint="like 192.168.1.10 common")
        return parts[0], parse_ports(parts[1] if len(parts) > 1 else ",".join(map(str, COMMON)))

    def run(self) -> None:
        if self.busy:
            return
        try:
            host, ports = self.parsed()
        except HearthglyphException as e:
            self.error = e.message + (f" ({e.hint})" if e.hint else "")
            return
        self.error = None
        if is_own_network(host):
            self._go(host, ports)
        else:
            confirm(self.app, "Is it yours?", f"{host} isn't this computer or on your private network. Check its "
                    f"{len(ports)} port{'s' if len(ports) != 1 else ''} only if it's yours, or you have permission "
                    "to test it: checking other people's computers can be against the law and their rules.",
                    lambda: self._go(host, ports), yes="It's mine: check it", no="Cancel")

    def _go(self, host: str, ports: list[int]) -> None:
        self.busy, self.host, self.results, self.top = True, host, None, 0
        self.done_n, self.total = 0, len(ports)

        def progress(n: int, total: int) -> None:
            self.done_n = n
            self.app.call_soon(lambda: None)

        def done(found: list[PortResult]) -> None:
            self.busy, self.results = False, found

        def failed(e: BaseException) -> None:
            self.busy = False
            self.error = getattr(e, "message", None) or str(e)
        fn, timeout = self.checker, self.timeout
        self.app.run_in_thread(lambda: fn(host, ports, timeout=timeout, progress=progress), on_done=done,
                               on_error=failed, name="port check")

    def toggle_all(self) -> None:
        self.show_all = not self.show_all

    def shown(self) -> list[PortResult]:
        return [r for r in self.results or [] if self.show_all or r.state == "open"]

    def copy(self) -> None:
        if self.results is not None:
            self.app.copy("\n".join(f"{r.port}\t{r.state}\t{r.service}\t{r.banner}" for r in self.shown()))
            self.app.toast("copied")

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev == "enter":
            self.run()
        elif ev in ("up", "down", "pageup", "pagedown"):
            self.top = max(0, self.top + {"up": -1, "down": 1, "pageup": -10, "pagedown": 10}[ev])
        elif ev == "escape":
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
        else:
            return self.input.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        self.input.draw(panel(s, Rect(0, 0, W, 3), "Check a host's ports", focus=True))
        if self.error:
            s.text(1, 3, truncate("✖ " + self.error, W - 2), th.bad)
        if self.busy:
            s.text(1, 3, f"checking {self.host}: {self.done_n} of {self.total}", th.muted)
            gauge(s, 36, 3, max(4, W - 38), self.done_n, max(1, self.total))
        res = self.results
        box = panel(s, Rect(0, 4, W, H - 5), None)
        if res is None:
            if not self.busy:
                tips = ["Each port gets a TCP connection and nothing more; if it says hello first, that's shown.",
                        "open: something answered · closed: refused · filtered: no answer (a firewall, or nobody home)",
                        "", "Only check hosts that are yours, or that you have permission to test."]
                for i, t in enumerate(tips):
                    box.text(0, i, truncate(t, box.width), th.muted)
        else:
            counts = {k: sum(1 for r in res if r.state == k) for k in ("open", "closed", "filtered")}
            if not self.error:
                s.text(1, 3, truncate(f"{self.host}: {counts['open']} open, {counts['closed']} closed, "
                                      f"{counts['filtered']} filtered" + ("" if self.show_all else "  (ctrl+t: all)"),
                                      W - 2), th.title)
            rows = self.shown()
            self.top = min(self.top, max(0, len(rows) - box.height))
            for i, r in enumerate(rows[self.top:self.top + box.height]):
                style = th.good if r.state == "open" else th.muted
                ms = f"{r.ms:5.0f} ms" if r.ms is not None else " " * 8
                box.text(0, i, truncate(f"{r.port:>5}  {r.state:<8} {ms}  {r.service:<14} {r.banner}", box.width),
                         style)
            if not rows:
                box.text(0, 0, "nothing open", th.muted)
        key_hints(s, H - 1, [("enter", "check"), ("ctrl+t", "all/open"), ("ctrl+y", "copy"), ("?", "keys"),
                             ("esc", "back")])


def run_ports(host: str = "", ports: str = "", **app_options: Any) -> None:
    """Open the ports screen (this computer's), or the check screen for ``host``."""
    scene: Scene = CheckScene(f"{host} {ports}".strip(), start=True) if host else PortsScene()
    app = App(scene, title="ports", **app_options)
    app.keymap.standard()
    app.run()
