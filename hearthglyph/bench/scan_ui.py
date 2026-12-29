"""The ``hearthglyph scan`` screens: the devices on your network, found as you watch, and the open ports of each."""
from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Sequence

from ..errors import HearthglyphException, HearthValueError
from ..term import App, Column, Keymap, Scene, Table, TextInput, ask_text, confirm, gauge, key_hints, panel, pick_file
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.markup import escape
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .ports import PortResult, service_name
from .portscan import DevicePorts, PortScanner, Ports, parse_spec, ranges
from . import services
from .scan import Host, LocalNetwork, Scan, Scanner, local_networks, outside, parse_targets
from .scanfile import Change, Comparison, compare, load_scan, remember, save_scan, when
from .checks import Check, Checker, choose, load_checks
from .weaknesses import WeaknessList
from .weaknesses_ui import LatestList, WeaknessScene

__all__ = ["ScanScene", "DeviceScene", "ChangesScene", "run_scan", "port_prober", "HOW"]

#: The ways a device can have answered, in plain words
HOW = {"ping": "a ping", "port": "a connection", "neighbour": "its hardware address", "mdns": "mDNS", "upnp": "UPnP",
       "windows": "Windows' names"}
_SIDE = 40


PORTS_HELP = "common, all, udp, or numbers like 22,80,8000-8100 and udp:53,123"


def _opened(device: DevicePorts | None) -> str:
    """A device's open ports, written shortly."""
    if device is None:
        return ""
    return Ports(tuple(r.port for r in device.open if r.proto == "tcp"), tuple(r.port for r in device.open if r.proto == "udp")).text


def _whats_there(r: PortResult) -> str:
    """What's on a port, or what usually is."""
    if r.found is not None and r.found.text:
        return ", ".join([r.found.text] + [p.text for p in r.found.products[1:]])
    if r.found is not None and r.found.note:
        return r.found.note
    if r.found is not None and r.found.service:
        return ""
    return f"usually {r.service}" if r.service else "not known"


def _weak(r: PortResult) -> str:
    """How many weaknesses are published for what's on a port, shortly: the likely ones, or else those that may apply."""
    out = []
    for report in r.weak or ():
        if report.found:
            rows = report.likely or report.found
            used = sum(bool(w.exploited) for w in rows)
            out.append(("" if report.likely else "maybe ") + str(len(rows)) + (f", {used} used" if used else ""))
    return " + ".join(out)


def port_prober(book: "services.Book | None" = None, known: "WeaknessList | LatestList | None" = None) -> Callable[..., PortScanner]:
    """What makes a :class:`~hearthglyph.bench.portscan.PortScanner` that asks what's running, too, and looks up what's
    published about it (in ``known``, or else :func:`~hearthglyph.bench.weaknesses.load_weaknesses`)."""
    lists = known if known is not None else LatestList()

    def make(*args: Any, **kw: Any) -> PortScanner:
        return PortScanner(*args, identify=lambda address, port, turn: services.identify(address, port, turn=turn, book=book),
                           look_up=lists.check, **kw)
    return make


def _seen(device: DevicePorts) -> list[str]:
    """What the checks saw on a device, a line each."""
    return [f"‼ port {r.port}: {f.title}. {f.text} ({f.severity})" for r in device.open for f in r.checks or ()]


def _start_checks(scene: Any, devices: Sequence[DevicePorts], then: Callable[[], None] = lambda: None) -> "Checker | None":
    """Do a scene's checks on these devices in the background, say how it went, and call ``then``."""
    try:
        checks = scene.checks if scene.checks is not None else choose(load_checks(), "all")
        job = Checker(devices, checks, scene.pace)
    except HearthglyphException as e:
        scene.app.toast(e.message, "bad")
        return None
    if not job.total:
        scene.app.toast("no checks fit what's open here")
        then()
        return None

    told: list[bool] = []

    def heard() -> None:
        scene.app.call_soon(done)

    def done() -> None:
        if told or (job.progress < 1 and job.error is None):
            return
        told.append(True)
        if job.error is not None:
            scene.app.toast(getattr(job.error, "message", "") or str(job.error), "bad")
            then()
            return
        n = len(job.found)
        scene.app.toast(("stopped: " if not job.finished else "") + (f"{n} thing{'s' if n != 1 else ''} to look at" if n else
                        "the checks saw nothing wrong, which isn't proof that it's safe") + (f"; {len(job.problems)} went wrong" if job.problems else ""),
                        "warn" if n else "info")
        then()
    job.on_change = heard
    job.start()
    return job


def _number(address: str) -> tuple[int, ...]:
    return tuple(int(p) for p in address.split("."))


class ScanScene(Scene):
    """Find the devices on a network. Type what to scan (this computer's network is filled in for you) and
    press enter; devices appear as they answer. Then enter shows the chosen device's open ports, ``p`` tries
    ports on every device found, ``c`` does the safe checks on what's open, ``r`` scans again,
    ``u`` fetches the latest list of weaknesses, ``n`` says what's new since an earlier scan, ``e`` scans again
    every so often, ``ctrl+s`` saves and ``o`` opens a saved one, ``t`` changes what to scan, ``x`` stops, ``s`` sorts and
    ``ctrl+y`` copies the list. An address that isn't on a private network is scanned only after you confirm
    that it's yours to test.

    :param targets: what to scan; with some given, it starts at once
    :param pace: questions a second
    :param networks: what lists this computer's networks, ``scanner`` what finds devices and ``prober`` what tries
        their ports (tests pass their own)
    :param ports: ports to try on every device, as soon as they're found (see
        :func:`~hearthglyph.bench.portscan.parse_spec`)
    :param checks: the checks ``c`` does (:func:`~hearthglyph.bench.checks.load_checks`'s, unless you say), and ``check`` whether
        to do them by themselves once ports have been tried
    :param latest: the list of weaknesses, which ``u`` updates; give a ``prober`` of your own the same one
    :param opened: a saved scan to show, instead of scanning
    :param before: an earlier scan to say what's new since, and ``repeat`` how many minutes to leave between scans (0: only one)
    :param mine: whether you've already said that addresses outside your network are yours to test
    """

    def __init__(self, targets: Sequence[str] = (), pace: float = 100, timeout: float = 1.5, mine: bool = False,
                 networks: Callable[[], list[LocalNetwork]] | None = None, scanner: Callable[..., Scanner] | None = None,
                 prober: Callable[..., PortScanner] | None = None, ports: str = "",
                 checks: "Sequence[Check] | None" = None, check: bool = False, latest: "LatestList | None" = None,
                 opened: "Scan | None" = None, before: "Scan | None" = None, repeat: float = 0.0):
        self.latest = latest or LatestList()
        self.opened, self.before, self.repeat = opened, before, repeat
        self.since: Comparison | None = None                         # what's new in the scan on show
        self.news: list[tuple[float, Change]] = []                   # and in every one so far, for a repeated scan
        self._timer: Any = None
        self._again: list[str] = []                                  # the addresses a repeated scan asks
        self._over = True                                            # the scan on show has been compared
        self.checks, self._then_checks = checks, check
        self.checking: Checker | None = None
        self.networks = networks or local_networks
        self.scanner = scanner or Scanner
        self.prober = prober or port_prober(None, self.latest)
        self.spec = ports or "common"
        self._then_ports = self._wants_ports = bool(ports)
        self._wants_checks = check
        self.probe: PortScanner | None = None
        self.checked: dict[str, DevicePorts] = {}                    # what's known of each device's ports
        self.tried = ""
        self.pace, self.timeout, self.mine = pace, timeout, mine
        self.nets: list[LocalNetwork] = []
        self.input = TextInput(" ".join(targets), placeholder="192.168.1.0/24, 192.168.1.1-50 or nas.local")
        self.input.focused = True
        self.table = Table([Column("address", width=15, sort_key=_number), Column("name", width="3*", fmt=escape),
                            Column("what", "What it is", width="4*", fmt=escape),
                            Column("open", "Open ports", width="3*"), Column("mac", "Hardware address", width=17),
                            Column("ms", "ms", width=6, align="right")],
                           on_select=self.look, empty_text="nothing yet")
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
        self.keymap.add("Save it", self.save, "ctrl+s", group="Scan")
        self.keymap.add("Open a saved scan", self.open, "ctrl+o", group="Scan")
        self.keymap.add("Get the latest list of weaknesses", self.fetch, "f5", group="Scan")

    # ---------------------------------------------------------------- running
    def on_enter(self) -> None:
        def done(nets: list[LocalNetwork]) -> None:
            self.nets = nets
            if nets and not self.input.value and self.now is None:
                self.input.value = nets[0].target
                self.input.cursor = len(self.input.value)
        if not self.nets:
            self.app.run_in_thread(self.networks, on_done=done, on_error=lambda e: None, name="networks")
            self.app.run_in_thread(lambda: self.latest.known, on_error=lambda e: None, name="weaknesses")    # to say how old it is
        if self.opened is not None and self.scan is None:
            self.show(self.opened)
        elif self._start:
            self._start = False
            self.run()

    @property
    def busy(self) -> bool:
        """Whether it's scanning, for devices or for ports, or checking."""
        return any(job is not None and job.progress < 1 and job.error is None for job in (self.now, self.probe, self.checking))

    def run(self) -> None:
        """Scan what's typed."""
        if self.busy:
            return
        self._wait_no_more()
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
        self.scan, self.probe, self.tried = None, None, ""
        self.checked = {}
        self.latest.forget()
        self._focus(False)
        self.opened, self.since, self._over, self._again = None, None, False, addresses
        self.now.start()

    def _heard(self) -> None:                                        # from the scanner's thread
        if not self._dirty:
            self._dirty = True
            self.app.call_soon(self._refresh)

    def _refresh(self) -> None:
        self._dirty = False
        if self.now is None and self.opened is None:
            return
        for job in (self.now, self.probe):
            if job is not None and job.error is not None:
                self.error = getattr(job.error, "message", "") or str(job.error)
        self.scan = self.now.so_far() if self.now is not None else replace(self.opened, hosts={a: h._copy() for a, h in self.opened.hosts.items()})  # type: ignore[union-attr, type-var]
        if self.probe is not None:
            self.checked.update(self.probe.so_far())
        if self.tried:
            self.scan.add_ports(self.checked, self.tried)
        elif self.checked:                                           # only some devices' own screens tried theirs
            self.scan.add_ports(self.checked, self.scan.ports or parse_spec(self.spec).text)
        if any(r.checks is not None for d in self.checked.values() for r in d.open) and not self.scan.checks:
            self.scan.checks = [c.name for c in self._checks()]
        for gone in set(self.rows) - set(self.scan.hosts):
            del self.rows[gone]
        for h in self.scan.found:
            row = self.rows.setdefault(h.address, {})                # the same row each time, so the choice stays put
            ms = "" if h.ms is None else f"{h.ms:.1f}" if h.ms < 10 else f"{h.ms:.0f}"
            row.update(address=h.address, name=h.name, what=h.what + ("silent now" if not h.what else " (silent now)") * h.quiet,
                       mac=h.mac, ms=ms, host=h, open=_opened(h.checked))
        self.table.set_rows(self.rows.values())
        if self.now is None:
            self._settled()
        elif self._then_ports and self.scan.finished and self.now.progress >= 1:
            self._then_ports = False
            self.try_ports(self.spec)
            if self.probe is None:                                   # there was nothing to try
                self._then_checks = False
                self._settled()
        elif self._then_checks and self.probe is not None and self.probe.finished:
            self._then_checks = False
            self.check()
        elif not self.busy:
            self._settled()

    def _checks(self) -> list[Check]:
        return list(self.checks) if self.checks is not None else choose(load_checks(), "all")

    # ---------------------------------------------------------------- files, and what's new
    def _settled(self) -> None:
        """A scan is over, and its ports and checks if they were asked for: say what's new, and wait for the next one."""
        if self.scan is None or self.busy:
            return
        if self.before is not None and not (self._over and self.repeat):  # a repeated scan is compared once, with the one before
            self.since = compare(self.before, self.scan)
        if self._over or self.now is None:
            return
        self._over = True
        if self.since is not None and self.since.new:
            self.news += [(self.scan.started, c) for c in self.since.new]
            n = len(self.since.new)
            self.app.toast(f"{n} new thing{'s' if n != 1 else ''}: n shows {'them' if n != 1 else 'it'}", "warn")
        if self.repeat and self.scan.finished:
            self.before = remember(self.before, self.scan) if self.before is not None else self.scan
            self._wait()

    def _wait(self) -> None:
        self._wait_no_more()
        self._next = time.time() + self.repeat * 60
        self._timer = self.app.call_later(self.repeat * 60, self._repeat)

    def _wait_no_more(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _repeat(self) -> None:
        self._timer = None
        if self.busy:
            self._wait()
            return
        self._then_ports, self._then_checks = self._wants_ports, self._wants_checks
        self._go(self._again)

    def every(self) -> None:
        """Ask how often to scan again."""
        def chosen(text: str) -> None:
            self._wait_no_more()
            self.repeat = 0.0 if text.strip() in ("", "0") else float(text)
            if self.repeat and self.scan is not None and self.now is not None and not self.busy:
                self.before = remember(self.before, self.scan) if self.before is not None else self.scan
                self._wait()

        def check(text: str) -> None:
            try:
                fine = text.strip() in ("", "0") or 1 <= float(text) <= 10080
            except ValueError:
                fine = False
            if not fine:
                raise HearthValueError("a number of minutes from 1 to 10080 (a week), or 0")
        ask_text(self.app, "Scan again every so often", "Minutes between scans (0 to stop). It points out what's new each time.", on_submit=chosen,
                 value=f"{self.repeat or 30:g}", validate=check, width=66)

    def show(self, scan: Scan) -> None:
        """Show a saved scan."""
        self.stop()
        self._wait_no_more()
        self.now, self.probe, self.tried, self.error, self.repeat = None, None, "", "", 0.0
        self.opened, self.since, self._over = scan, None, True
        self.checked = {a: h.checked for a, h in scan.hosts.items() if h.checked is not None}
        self.latest.forget()
        for d in self.checked.values():
            self.latest.watch(d.open)
        self.spec = scan.ports or self.spec
        self.rows.clear()
        self.table.set_rows([])
        self._focus(False)
        self._refresh()

    def _load(self, title: str, then: Callable[[Scan], None]) -> None:
        def picked(path: Path) -> None:
            try:
                scan = load_scan(path)
            except HearthglyphException as e:
                self.app.toast(e.message, "bad")
                return
            then(scan)
        pick_file(self.app, patterns=["*.json"], on_pick=picked, title=title)

    def open(self) -> None:
        """Choose a saved scan and show it."""
        if self.busy:
            self.app.toast("it's still busy", "warn")
            return
        self._load("Open a saved scan", self.show)

    def save(self) -> None:
        """Save what was found: .json to open or compare later, .html for a report, .csv for a table."""
        if self.scan is None or self.busy:
            self.app.toast("it's still busy" if self.busy else "there's nothing to save yet", "warn")
            return

        def write(path: Path) -> None:
            assert self.scan is not None
            try:
                save_scan(self.scan, path, self.since)
            except HearthglyphException as e:
                self.app.toast(e.message, "bad")
                return
            self.app.toast(f"saved {path.name}")

        def named(text: str) -> None:
            path = Path(text.strip()).expanduser()
            if path.exists():
                confirm(self.app, "Replace it?", f"{path.name} is there already.", lambda: write(path), yes="Replace it", no="Cancel")
            else:
                write(path)
        ask_text(self.app, "Save this scan", "A name ending in .json (to open or compare), .html (a report) or .csv (a table)", on_submit=named,
                 value=time.strftime("scan-%Y-%m-%d.json", time.localtime(self.scan.started or None)), width=74)

    def changes(self) -> None:
        """Show what's new since an earlier scan, choosing it first if there isn't one."""
        if self.scan is None or self.busy:
            self.app.toast("it's still busy" if self.busy else "scan first, or open a saved scan", "warn")
            return
        if self.news and self.repeat:
            self.app.push(ChangesScene(self.since, self.news, self._choose))
        elif self.since is not None:
            self.app.push(ChangesScene(self.since, (), self._choose))
        else:
            self._choose()

    def _choose(self) -> None:
        def then(scan: Scan) -> None:
            assert self.scan is not None
            self.before, self.since, self.news = scan, compare(scan, self.scan), []
            if isinstance(self.app.scene, ChangesScene):
                self.app.pop(self.app.scene)
            self.app.push(ChangesScene(self.since, (), self._choose))
        self._load("What's new since which scan?", then)

    # ---------------------------------------------------------------- actions
    def _focus(self, typing: bool) -> None:
        self.input.focused, self.table.focused = typing, not typing

    def stop(self) -> None:
        """Stop the scan, keeping what it found."""
        for job in (self.now, self.probe, self.checking):
            if job is not None:
                job.stop()

    def check(self) -> None:
        """Do the safe checks on every open port found so far."""
        if self.busy or not self.checked:
            self.app.toast("it's still busy" if self.busy else "try some ports first: p", "warn")
            return
        self._wants_checks = True
        self.checking = _start_checks(self, list(self.checked.values()), self._refresh)

    def fetch(self) -> None:
        """Fetch the latest list of weaknesses, and look up again what was found."""
        self.latest.update(self.app)

    def ask_ports(self) -> None:
        """Ask which ports to try on every device found, then try them."""
        if self.busy or not self.rows:
            self.app.toast("it's still scanning" if self.busy else "no devices to try", "warn")
            return
        ask_text(self.app, "Try ports on every device", PORTS_HELP, on_submit=self.try_ports, value=self.spec, width=74)

    def try_ports(self, spec: str) -> None:
        """Try these ports on every device found (apart from those that are silent now)."""
        found = [a for a, row in self.rows.items() if not row["host"].quiet]
        if self.busy or not found:
            return
        try:
            ports = parse_spec(spec)
            self.probe = self.prober(found, ports, pace=self.pace, timeout=self.timeout, on_change=self._heard)
        except HearthglyphException as e:
            self.app.toast(e.message + (f" ({e.hint})" if e.hint else ""), "bad")
            return
        self.spec, self.tried = spec, ports.text
        self._wants_ports = True
        self.checked = {}
        self.probe.start()

    def look(self, row: dict[str, Any]) -> None:
        """Show the chosen device's open ports, trying them first if that hasn't been done."""
        address = row["address"]

        def found(device: DevicePorts) -> None:
            self.checked[address] = device
            self._heard()
        self.app.push(DeviceScene(row["host"], self.spec, lambda: self.checked.get(address), pace=self.pace,
                                  timeout=self.timeout, prober=self.prober, on_found=found, checks=self.checks,
                                  latest=self.latest))

    def copy(self) -> None:
        """Copy the list, tab-separated."""
        if self.rows:
            self.app.copy("\n".join("\t".join((r["address"], r["name"], r["what"], r["mac"], r["open"])) for r in self.table.view) + "\n")
            self.app.toast("copied")

    def on_exit(self) -> None:
        self.stop()
        self._wait_no_more()

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return self.table.handle(ev)
        if self.input.focused:
            if ev == "enter":
                self.run()
            elif ev == "escape" and self.scan is not None:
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
        elif ev == "p":
            self.ask_ports()
        elif ev == "c":
            self.check()
        elif ev == "u":
            self.fetch()
        elif ev == "n":
            self.changes()
        elif ev == "e":
            self.every()
        elif ev == "o":
            self.open()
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
            checking = self.checking is not None and self.checking.progress < 1
            job: Any = self.checking if checking else self.probe or self.now
            n = sum(len(d.open) for d in self.checked.values()) if self.probe else len(self.rows)
            s.text(1, 3, truncate(f"{job.doing}: {n} {'open' if self.probe else 'found'}", W - 2), th.muted)
            if W > 60:
                gauge(s, 46, 3, W - 48, job.progress, 1.0)
        elif self.scan is not None:
            n = len(self.scan.hosts)
            s.text(1, 3, truncate(f"{n} device{'s' if n != 1 else ''} among {self.scan.asked:,} "
                                  f"address{'es' if self.scan.asked != 1 else ''}, in {self.scan.seconds:.0f} s"
                                  + (f"; ports tried: {self.spec}" if self.tried else "") + self._about_time(), W - 2),
                   th.warn if self.since is not None and self.since.new else th.title)
        if self.now is None and self.opened is None:
            self._welcome(panel(s, Rect(0, 4, W, H - 5), None))
        else:
            old = [f"weaknesses: {self.latest.text}"] if self.latest.old and self.checked else []
            notes = [part for n in old + (self.scan.notes if self.scan else []) for part in wrap("· " + n, W - 4)][:4]
            side = _SIDE if W >= 100 else 0
            height = H - 5 - len(notes)
            self.table.draw(panel(s, Rect(0, 4, W - side, height), "Devices", focus=self.table.focused))
            if side:
                self._details(panel(s, Rect(W - side, 4, side, height), "This one"))
            for i, line in enumerate(notes):
                s.text(1, H - 1 - len(notes) + i, truncate(line, W - 2), th.muted)
        if self.input.focused:
            hints = [("enter", "scan"), ("esc", "back" if self.scan is not None else "quit"), ("ctrl+o", "open a saved one")]
        elif self.busy:
            hints = [("x", "stop"), ("enter", "its ports"), ("?", "keys"), ("q", "quit")]
        else:
            hints = [("enter", "its ports"), ("p", "ports of them all"), ("c", "check"), ("n", "what's new"), ("ctrl+s", "save"), ("r", "again"),
                     ("e", "every so often"), ("t", "scan something else"), ("o", "open"), ("u", "latest weaknesses"),
                     ("ctrl+y", "copy"), ("?", "keys"), ("q", "quit")]
        key_hints(s, H - 1, hints)

    def _about_time(self) -> str:
        """When a saved scan was made, what's new, and when the next one is."""
        assert self.scan is not None
        out = f", on {when(self.scan.started)}" if self.opened is not None else ""
        if self.since is not None:
            n = len(self.since.new)
            out += f"; {n or 'nothing'} new" + (" (n)" if n else "")
        if self._timer is not None:
            out += "; again at " + time.strftime("%H:%M", time.localtime(self._next))
        return out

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
        if self.latest.text and y < box.height:
            text = self.latest.text.replace(": u gets the latest", "")
            said = text + "…" if self.latest.busy else f"Weaknesses are looked up in the {text}. F5 gets the latest."
            box.text(0, y, truncate(said, box.width - 1), th.warn if self.latest.old else th.muted)

    def _details(self, box: Surface) -> None:
        th = _theme()
        row = self.table.current
        if row is None:
            return
        h: Host = row["host"]
        lines = [(h.name or h.address, th.title), (h.address, th.text)]
        if h.what:
            lines.append((h.what, th.text))
        lines += [("● New: " + c.text, th.warn) for c in (self.since.new if self.since is not None else ()) if c.address == h.address]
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
        if h.checked is not None:
            known = [r for r in h.checked.open if r.found is not None and (r.found.text or r.found.service)]
            lines.append((f"Open: {_opened(h.checked) or 'none of those tried'}", th.text))
            lines += [(f"{r.port} {_whats_there(r) or r.found.service}", th.text) for r in known]     # type: ignore[union-attr]
            lines += [(f"⚠ {r.port}: {w.text}", th.warn) for r in known for w in r.weak or () if w.found]
            lines += [(text, th.bad) for text in _seen(h.checked)]
            lines += [("⚠ " + text, th.warn) for text in h.checked.remarks]
        elif h.ports:
            lines.append(("Accepts connections on " + ranges(h.ports), th.text))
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


class ChangesScene(Scene):
    """What's new since an earlier scan. ``o`` compares with another one, and ``ctrl+y`` copies the list.

    :param since: from :func:`~hearthglyph.bench.scanfile.compare`
    :param news: for a repeated scan, everything new so far, as (when, change) pairs
    :param choose: called for ``o``
    """

    def __init__(self, since: "Comparison | None", news: "Sequence[tuple[float, Change]]" = (), choose: "Callable[[], None] | None" = None):
        self.since, self.choose = since, choose
        rows = [(at, c) for at, c in reversed(news)] if news else [(0.0, c) for c in (since.new + since.other if since is not None else ())]
        self.table = Table(([Column("when", width=16)] if news else [Column("new", "", width=1)])
                           + [Column("address", width=15, sort_key=_number), Column("name", width="1*", fmt=escape), Column("text", "What", width="4*", fmt=escape)],
                           empty_text="nothing's different")
        self.news = bool(news)
        self.table.focused = True
        self.table.set_rows([{"when": when(at), "new": "●" if c.new else "", "address": c.address, "name": c.name, "text": c.text} for at, c in rows])
        self.keymap = Keymap(name="What's new")
        self.keymap.add("Copy the list", self.copy, "ctrl+y", group="What's new")

    def copy(self) -> None:
        """Copy the list, tab-separated."""
        self.app.copy("".join("\t".join((*([r["when"]] if self.news else []), "new" if r["new"] else "changed", r["address"], r["name"], r["text"])) + "\n"
                              for r in self.table.view))
        self.app.toast("copied")

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev in ("escape", "q"):
                if len(self.app.stack) > 1:
                    self.app.pop(self)
                else:
                    self.app.quit()
                return True
            if ev == "o" and self.choose is not None:
                self.choose()
                return True
        return self.table.handle(ev)

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        n = len(self.table.rows)
        said = f"{n} new thing{'s' if n != 1 else ''} so far" if self.news else self.since.text if self.since is not None else ""
        s.text(1, 0, truncate(said[:1].upper() + said[1:], W - 2), th.title)
        row = self.table.current
        below = [(line, th.text) for line in wrap(row["text"], W - 4)[:4]] if row else []
        below += [(line, th.muted) for note in (self.since.notes if self.since is not None else ()) for line in wrap("· not compared: " + note, W - 4)]
        below = below[:max(0, H - 9)]
        self.table.draw(panel(s, Rect(0, 1, W, H - 2 - len(below)), "What's new", focus=True))
        for i, (text, style) in enumerate(below):
            s.text(1, H - 1 - len(below) + i, truncate(text, W - 2), style)
        key_hints(s, H - 1, ([("o", "since another scan")] if self.choose is not None else []) + [("ctrl+y", "copy"), ("?", "keys"), ("esc", "back")])


class DeviceScene(Scene):
    """One device's open ports, with what's running on each and how many weaknesses are published for it. Enter talks to the
    chosen one by hand (TCP), ``w`` lists its weaknesses, ``c`` does the safe checks, ``k`` starts a check of your own for it, ``p`` tries other ports, ``r`` tries them again, ``a`` lists the closed and silent ones too, ``x`` stops and ``ctrl+y`` copies the list.

    ``u`` fetches the latest list of weaknesses, too.

    :param spec: the ports to try, unless ``known`` already has an answer
    :param known: gives what's known of its ports, or None
    :param on_found: called with what's found
    :param latest: the list of weaknesses, which ``u`` updates; give a ``prober`` of your own the same one
    :param checks: the checks ``c`` does (:func:`~hearthglyph.bench.checks.load_checks`'s, unless you say)
    """

    def __init__(self, host: Host, spec: str = "common", known: Callable[[], DevicePorts | None] | None = None,
                 pace: float = 100, timeout: float = 1.5, prober: Callable[..., PortScanner] | None = None,
                 on_found: Callable[[DevicePorts], None] | None = None, checks: "Sequence[Check] | None" = None,
                 latest: "LatestList | None" = None):
        self.latest = latest or LatestList()
        self.checks = checks
        self.checking: Checker | None = None
        self.host, self.spec, self.pace, self.timeout = host, spec, pace, timeout
        self.known = known or (lambda: None)
        self.prober = prober or port_prober(None, self.latest)
        self.on_found = on_found
        self.probe: PortScanner | None = None
        self.show_all = False
        self.table = Table([Column("port", width=6, align="right"), Column("proto", "", width=4),
                            Column("state", width=10),
                            Column("speaks", "Speaks", width=14, fmt=escape),
                            Column("service", "What's there", width="1*", fmt=escape),
                            Column("weak", "Weaknesses", width=20), Column("ms", "ms", width=6, align="right")],
                           on_select=self.talk, empty_text="")
        self.table.focused = True
        self._shown: Any = None
        self.keymap = Keymap(name="Device")
        self.keymap.add("Stop", self.stop, "ctrl+x", group="Device")
        self.keymap.add("Copy the list", self.copy, "ctrl+y", group="Device")
        self.keymap.add("Get the latest list of weaknesses", self.fetch, "f5", group="Device")

    @property
    def device(self) -> DevicePorts | None:
        """What's known so far."""
        return self.probe.so_far()[self.host.address] if self.probe is not None else self.known()

    @property
    def busy(self) -> bool:
        """Whether it's trying ports, or checking."""
        return any(job is not None and job.progress < 1 and job.error is None for job in (self.probe, self.checking))

    def on_enter(self) -> None:
        if self.known() is None:
            self.run(self.spec)

    def on_exit(self) -> None:
        self.stop()

    def run(self, spec: str) -> None:
        """Try these ports."""
        if self.busy:
            return
        try:
            self.probe = self.prober([self.host.address], parse_spec(spec), pace=self.pace, timeout=self.timeout,
                                     on_change=self._heard)
        except HearthglyphException as e:
            self.app.toast(e.message + (f" ({e.hint})" if e.hint else ""), "bad")
            return
        self.spec = spec
        self.probe.start()

    def _heard(self) -> None:                                        # from the scanner's thread
        probe = self.probe
        if probe is not None and probe.progress >= 1 and self.on_found is not None:
            self.app.call_soon(self.on_found, probe.so_far()[self.host.address])
        else:
            self.app.call_soon(lambda: None)

    def stop(self) -> None:
        """Stop, keeping what's been found."""
        for job in (self.probe, self.checking):
            if job is not None:
                job.stop()

    def check(self) -> None:
        """Do the safe checks on its open ports."""
        device = self.device
        if self.busy or device is None:
            self.app.toast("it's still busy", "warn")
            return
        self.checking = _start_checks(self, [device])

    def copy(self) -> None:
        """Copy the list, tab-separated."""
        self.app.copy("".join(f"{r['port']}/{r['proto']}\t{r['state']}\t{r['speaks']}\t{r['service']}\t{r['weak']}\n" for r in self.table.view))
        self.app.toast("copied")

    def fetch(self) -> None:
        """Fetch the latest list of weaknesses, and look up again what was found."""
        self.latest.update(self.app)

    def weaknesses(self) -> None:
        """List what's published about what's on the chosen port."""
        row = self.table.current
        r = row.get("result") if row else None
        reports = [w for w in (r.weak if r is not None else None) or () if w.found]
        if reports:
            self.app.push(WeaknessScene(reports, self.latest, lambda: [w for w in r.weak or () if w.found]))
        elif r is not None and r.weak:
            self.app.toast(f"{r.weak[0].product.name}: {r.weak[0].text}")
        else:
            self.app.toast("nothing to look up on this port")

    def write_check(self) -> None:
        """Start a check of your own for the chosen port, in the check editor."""
        row = self.table.current
        r = row.get("result") if row else None
        if r is None or r.proto != "tcp":
            self.app.toast("only open TCP ports can be checked", "warn")
            return
        from .checkedit import CheckEditor
        self.app.push(CheckEditor(on=(self.host.address, r)))

    def talk(self, row: dict[str, Any]) -> None:
        """Talk to a port by hand."""
        if row["proto"] != "tcp" or row["state"] != "open":
            self.app.toast("only open TCP ports can be talked to like this", "warn")
            return
        from .sockets_ui import SocketScene
        self.app.push(SocketScene(self.host.address, row["port"]))

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev in ("escape", "q"):
                if len(self.app.stack) > 1:
                    self.app.pop(self)
                else:
                    self.app.quit()
                return True
            if ev == "r":
                self.run(self.spec)
                return True
            if ev == "x":
                self.stop()
                return True
            if ev == "c":
                self.check()
                return True
            if ev == "u":
                self.fetch()
                return True
            if ev == "k":
                self.write_check()
                return True
            if ev == "w":
                self.weaknesses()
                return True
            if ev == "a":
                self.show_all = not self.show_all
                return True
            if ev == "p":
                if not self.busy:
                    ask_text(self.app, f"Try ports on {self.host.address}", PORTS_HELP, on_submit=self.run, value=self.spec,
                             width=74)
                return True
        return self.table.handle(ev)

    def _more(self, width: int) -> list[str]:
        """What else the chosen port said, and what the checks saw there."""
        row = self.table.current
        r = row.get("result") if row else None
        if r is None or r.found is None:
            return []
        f, out = r.found, []
        for seen in r.checks or ():
            out += [f"‼ {seen.title}: {seen.text}. {seen.why}".rstrip(), f"  To fix it: {seen.fix}" if seen.fix else ""]
        out = [line for text in out if text for line in wrap(text, width)]
        for w in r.weak or ():
            out.append(f"{'⚠' if w.found else ' '} {w.product.name}: {w.text}" + ("  (w lists them)" if w.found else ""))
        if f.title:
            out.append(f"  Its page is called {f.title!r}")
        if f.said and f.said != f.text:
            out.append(f"  It said {f.said!r}")
        if f.host or f.runs:
            out.append("  It gives " + " and ".join(x for x in (f"its name as {f.host}" if f.host else "", f"its system as {f.runs}" if f.runs else "") if x))
        c = f.certificate
        if c is not None:
            left = "" if c.days_left is None else f", {c.days_left} days left" if c.days_left >= 0 else ", expired"
            out.append(f"  Its certificate is for {c.subject or 'nobody'}, signed by {'itself' if c.issuer == c.subject else c.issuer or 'nobody'}{left} ({c.tls})")
        return out

    def _fill(self, device: DevicePorts) -> None:
        now = (self.show_all, len(device.open), device.tried, sum((r.found is not None) + (r.weak is not None) for r in device.open),
               id(self.probe), self.latest.updates)
        if now == self._shown:
            return
        self._shown = now
        rows = [{"port": r.port, "proto": r.proto, "state": "open", "service": _whats_there(r),
                 "speaks": r.found.service if r.found is not None else "", "result": r, "weak": _weak(r),
                 "ms": "" if r.ms is None else f"{r.ms:.0f}"} for r in device.open]
        if self.show_all:
            for state, those in (("closed", device.closed), ("no answer", device.silent)):
                rows += [{"port": port, "proto": proto, "state": state, "speaks": "", "weak": "", "ms": "",
                          "service": f"usually {service_name(port, proto)}" if service_name(port, proto) else ""}
                         for proto, port in those]
            rows.sort(key=lambda r: (r["proto"], r["port"]))
        self.table.set_rows(rows)

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        h, device = self.host, self.device
        s.text(1, 0, truncate(f"{h.name or h.address}  {h.address if h.name else ''}  {h.what}".rstrip(), W - 2), th.title)
        if self.probe is not None and self.probe.error is not None:
            s.text(1, 1, truncate("✖ " + (getattr(self.probe.error, "message", "") or str(self.probe.error)), W - 2), th.bad)
        elif device is not None:
            s.text(1, 1, truncate(f"{len(device.open)} open, {device.refused:,} closed, {device.unanswered:,} no answer"
                                  + (f"  · weaknesses: {self.latest.text}" if self.latest.text and not self.busy else ""), W - 2), th.muted)
            if self.busy and W > 60:
                job: Any = self.probe if self.checking is None or self.checking.progress >= 1 else self.checking
                gauge(s, 46, 1, W - 48, job.progress, 1.0)
        notes: list[str] = []
        if device is not None:
            self._fill(device)
            notes += [truncate(line, W - 4) for line in self._more(W - 4)]
            chosen = self.table.current
            for r in device.open:
                if r.checks and (chosen is None or chosen.get("result") is not r):
                    notes += [truncate(f"‼ port {r.port}: {seen.title}", W - 4) for seen in r.checks]
            for text in device.remarks:
                notes += wrap("⚠ " + text, W - 4)
            if any(proto == "udp" for proto, _p in device.silent):
                notes += wrap("· a UDP port that doesn't answer may be open or not: there's no telling", W - 4)
            notes = notes[:max(0, min(9, H - 11))]
        self.table.empty_text = "none open so far" if self.busy else "none of these are open"
        self.table.draw(panel(s, Rect(0, 2, W, H - 3 - len(notes)), "All ports tried" if self.show_all else "Open ports", focus=True))
        for i, line in enumerate(notes):
            s.text(1, H - 1 - len(notes) + i, truncate(line, W - 2), th.bad if line.startswith("‼") else th.warn if line.startswith("⚠") else th.muted)
        key_hints(s, H - 1, ([("x", "stop")] if self.busy else [("enter", "talk to it"), ("w", "weaknesses"), ("c", "check"), ("r", "again"), ("p", "other ports")])
                  + [("a", "only open" if self.show_all else "closed too"), ("?", "keys"), ("esc", "back")]
                  + ([] if self.busy else [("k", "write a check"), ("u", "latest weaknesses")]))


def run_scan(targets: Sequence[str] = (), pace: float = 100, timeout: float = 1.5, mine: bool = False, ports: str = "",
             book: "services.Book | None" = None, known: "WeaknessList | None" = None,
             checks: "Sequence[Check] | None" = None, check: bool = False, opened: "Scan | None" = None, before: "Scan | None" = None,
             repeat: float = 0.0, **app_options: Any) -> None:
    """Open the scan screen (see :class:`ScanScene`), on a saved scan if one is ``opened``."""
    latest = LatestList(known)
    app = App(ScanScene(targets, pace, timeout, mine, ports=ports, prober=port_prober(book, latest), checks=checks, check=check,
                        latest=latest, opened=opened, before=before, repeat=repeat), title="scan", **app_options)
    app.keymap.standard()
    app.run()
