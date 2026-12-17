"""The ``hearthglyph ip`` screens: one address, network or range worked out; or every address in a
file, in a table."""
from __future__ import annotations

import ipaddress
import os
from pathlib import Path
from typing import Any, Sequence

from ..errors import HearthglyphException, StorageError
from ..term import App, Keymap, RecordView, Scene, Store, TextInput, ask_text, key_hints, panel, pick_file
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .ip import IpError, Network, analyse, find_addresses, kind_of, load_lists, on_lists, report, split

__all__ = ["IpScene", "IpListScene", "saved_lists", "save_lists", "run_ip"]

STORE_KEY = "ip-lists"
TABS = ("Subnets", "Lists")


def saved_lists(store: Store | None = None) -> dict[str, list[Network]]:
    """Your lists, as kept by the screen (``ctrl+o`` adds one from a file)."""
    try:
        got = (store or Store("hearthglyph")).load(STORE_KEY, default={})
    except StorageError:
        return {}
    out: dict[str, list[Network]] = {}
    for name, entries in (got.items() if isinstance(got, dict) else ()):
        nets = []
        for e in entries if isinstance(entries, list) else ():
            try:
                nets.append(ipaddress.ip_network(str(e), strict=False))
            except ValueError:
                pass
        out[str(name)] = nets
    return out


def save_lists(lists: dict[str, Sequence[Network]], store: Store | None = None) -> None:
    (store or Store("hearthglyph")).save(STORE_KEY, {k: [str(n) for n in v] for k, v in lists.items()})


class IpScene(Scene):
    """One address, network or range: what it is, the network around it with its bits drawn,
    its subnets, and which of your lists it's on. It's worked out as you type.

    ``↑``/``↓`` choose a subnet and ``enter`` goes into it (``ctrl+z`` comes back);
    ``pageup``/``pagedown`` make the subnets bigger or smaller; ``tab`` switches between Subnets
    and Lists; ``ctrl+o`` adds a list of yours from a file; ``ctrl+y`` copies the report.
    """

    def __init__(self, query: str = "", lists: dict[str, Sequence[Network]] | None = None,
                 store: Store | None = None):
        self.store = store or Store("hearthglyph")
        self.lists: dict[str, list[Network]] = dict(lists) if lists is not None else saved_lists(self.store)
        self.input = TextInput(query, placeholder="an address, network or range: 10.1.2.3/24, 192.168.0.0/16, "
                                                  "10.0.0.1-10.0.0.50, 2001:db8::/48")
        self.input.focused = True
        self.found: dict[str, Any] | None = None
        self.error: str | None = None
        self.tab = 0
        self.sub_prefix: int | None = None
        self.sub_i = 0
        self.sub_top = 0
        self.past: list[str] = []
        self._ran = None
        self.keymap = Keymap(name="IP")
        self.keymap.add("Copy the report", self.copy_report, "ctrl+y", group="IP")
        self.keymap.add("Add a list from a file", self.add_list, "ctrl+o", group="IP",
                        hint="one address, network or range a line; or JSON of named lists")
        self.keymap.add("Forget a list…", self.forget_list, group="IP")
        self.keymap.add("Back to the last one", self.back, "ctrl+z", group="IP")
        self.run()

    # ----------------------------------------------------------- working out
    def run(self) -> None:
        text = self.input.value.strip()
        if text == self._ran:
            return
        self._ran = text
        self.sub_prefix, self.sub_i, self.sub_top = None, 0, 0
        if not text:
            self.found, self.error = None, None
            return
        try:
            self.found, self.error = analyse(text, self.lists), None
        except IpError as e:
            self.found, self.error = None, e.message

    @property
    def network(self) -> Network | None:
        n = (self.found or {}).get("network")
        return ipaddress.ip_network(n["network"]) if n else None

    def subnets(self) -> tuple[list[Network], int, int] | None:
        """The subnets shown: (the first few, how many in all, their prefix)."""
        net = self.network
        if net is None:
            r = (self.found or {}).get("range")
            if r:
                blocks = [ipaddress.ip_network(b) for b in r["blocks"]]
                return blocks, len(blocks), -1
            return None
        if net.prefixlen >= net.max_prefixlen:
            return None
        if self.sub_prefix is None:
            self.sub_prefix = min(net.max_prefixlen, net.prefixlen + (2 if net.version == 4 else 16))
        self.sub_prefix = max(net.prefixlen + 1, min(net.max_prefixlen, self.sub_prefix))
        subs, total = split(net, self.sub_prefix)
        return subs, total, self.sub_prefix

    def go(self, text: str) -> None:
        """Look at ``text`` instead (ctrl+z comes back)."""
        if self.input.value.strip():
            self.past.append(self.input.value)
            del self.past[:-50]
        self.input.value = text
        self.input.cursor = len(text)
        self.run()

    def back(self) -> None:
        if self.past:
            self.input.value = self.past.pop()
            self.input.cursor = len(self.input.value)
            self.run()

    def copy_report(self) -> None:
        if self.found:
            self.app.copy(report(self.found))
            self.app.toast("report copied")

    def add_list(self) -> None:
        def done(path) -> None:
            try:
                got = load_lists(path)
            except HearthglyphException as e:
                self.app.toast(e.message, "bad", 5)
                return
            self.lists.update(got)
            try:
                save_lists(self.lists, self.store)
            except StorageError as e:
                self.app.toast(f"couldn't keep it: {e.message}", "bad")
            names = ", ".join(got)
            self.app.toast(f"added {names} ({sum(len(v) for v in got.values())} entries)")
            self._ran = None
            self.run()
            self.tab = 1
        pick_file(self.app, patterns=["*.txt", "*.json", "*.list", "*"], on_pick=done)

    def forget_list(self) -> None:
        if not self.lists:
            self.app.toast("you haven't added any lists")
            return

        def done(name: str) -> None:
            if self.lists.pop(name.strip(), None) is None:
                self.app.toast(f"no list called {name.strip()!r}", "warn")
                return
            save_lists(self.lists, self.store)
            self._ran = None
            self.run()
        ask_text(self.app, "Forget a list", "Which? " + ", ".join(self.lists), on_submit=done)

    # ------------------------------------------------------------------ keys
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        subs = self.subnets()
        if ev == "tab":
            self.tab = (self.tab + 1) % len(TABS)
        elif ev in ("up", "down") and subs and self.tab == 0:
            self.sub_i = max(0, min(len(subs[0]) - 1, self.sub_i + (1 if ev == "down" else -1)))
        elif ev in ("pageup", "pagedown") and subs and subs[2] > 0:
            self.sub_prefix = (self.sub_prefix or 0) + (1 if ev == "pagedown" else -1)
            self.sub_i = self.sub_top = 0
        elif ev == "enter":
            if subs and self.tab == 0 and subs[0]:
                self.go(str(subs[0][min(self.sub_i, len(subs[0]) - 1)]))
        elif ev == "escape":
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
        else:
            used = self.input.handle(ev)
            self.run()
            return used
        return True

    # --------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        self.input.draw(panel(s, Rect(0, 0, W, 3), "Address, network or range", focus=True))
        if self.error:
            s.text(1, 3, truncate("✖ " + self.error, W - 2), th.bad)
        f = self.found
        if f is None:
            if not self.error:
                tips = ["Type an address, a network or a range: everything is worked out here, nothing is looked up.",
                        "", "  192.168.10.77/26        an address and the network around it",
                        "  10.0.0.1 255.255.240.0  a netmask (or a wildcard mask, 0.0.15.255)",
                        "  10.0.0.5 - 20           the blocks that cover exactly a range",
                        "  2001:db8::/48           IPv6 too", "  3232235777              a disguised address",
                        "", "ctrl+o adds a list of yours (office, VPN, blocked…) to check addresses against."]
                for i, t in enumerate(tips):
                    s.text(2, 4 + i, truncate(t, W - 4), th.muted)
            key_hints(s, H - 1, [("ctrl+o", "add a list"), ("?", "keys"), ("esc", "quit")])
            return
        top = 3 + (1 if self.error else 0)
        if f.get("disguised"):
            s.text(1, top, truncate("⚠ written in a disguised form, as attackers do to slip past filters", W - 2),
                   th.warn)
            top += 1
        left_w = max(36, min(56, W // 2))
        info_h = max(8, min(13, (H - top - 1) // 2 + 2))
        self._draw_left(panel(s, Rect(0, top, left_w, info_h), self._left_title()), f)
        self._draw_right(panel(s, Rect(left_w, top, W - left_w, info_h), self._right_title()), f)
        y = top + info_h
        tabs = "  ".join(f"[{'bold' if i == self.tab else 'dim'}]{name}[/]" for i, name in enumerate(TABS))
        box = panel(s, Rect(0, y, W, H - y - 1), None)
        s.markup(2, y, f" {tabs} ")
        if self.tab == 0:
            self._draw_subnets(box)
        else:
            self._draw_lists(box)
        hints = [("tab", TABS[(self.tab + 1) % 2])]
        if self.subnets():
            hints += [("↑↓ enter", "go into"), ("pgup pgdn", "size")]
        hints += ([("ctrl+z", "back")] if self.past else []) + [("ctrl+y", "copy"), ("?", "keys"), ("esc", "quit")]
        key_hints(s, H - 1, hints)

    def _left_title(self) -> str:
        f = self.found or {}
        if f.get("address"):
            return f"Address · IPv{f['address']['version']}"
        if f.get("range"):
            return "Range"
        return "Network"

    def _right_title(self) -> str:
        f = self.found or {}
        if f.get("address") and f.get("network"):
            return "Its network"
        if f.get("address"):
            return "What it is"
        return "Bits" if f.get("network") else "Blocks"

    def _rows(self, b: Surface, rows: list[tuple[str, Any]], y: int = 0) -> int:
        th = _theme()
        for k, v in rows:
            if v in (None, ""):
                continue
            for i, line in enumerate(wrap(str(v), max(1, b.width - 11)) or [""]):
                if y >= b.height:
                    return y
                if i == 0:
                    b.text(0, y, truncate(k, 10), th.muted)
                b.text(11, y, truncate(line, b.width - 11), th.text)
                y += 1
        return y

    def _draw_left(self, b: Surface, f: dict[str, Any]) -> None:
        a, n, r = f.get("address"), f.get("network"), f.get("range")
        if a:
            inside = a.get("ipv4_inside")
            self._rows(b, [("address", a["address"]), ("kind", a["kind"]), ("what", a["note"]),
                           ("full", a.get("full")), ("number", f"{a['integer']:,}"), ("hex", a["hex"]),
                           ("reverse", a["reverse"]), ("class", a.get("class")),
                           ("inside", f"{inside['address']} ({inside['how']})" if inside else None)])
        elif n:
            self._draw_network(b, n)
        elif r:
            self._rows(b, [("from", r["start"]), ("to", r["end"]), ("addresses", f"{r['addresses']:,}"),
                           ("blocks", f"{len(r['blocks'])} CIDR block{'s' if len(r['blocks']) != 1 else ''} "
                                      "cover it exactly (below)")])

    def _draw_network(self, b: Surface, n: dict[str, Any]) -> None:
        hosts = f"{n['first']} – {n['last']}"
        self._rows(b, [("network", n["network"]), ("kind", n["kind"]), ("netmask", n["netmask"]),
                       ("wildcard", n["wildcard"]), ("hosts", hosts), ("usable", f"{n['usable']:,}"),
                       ("broadcast", n.get("broadcast")),
                       ("this one", f"{n['address']}: {n['role']}" if n.get("address") else None),
                       ("before", n.get("previous")), ("after", n.get("next")), ("inside", n.get("parent"))])

    def _draw_right(self, b: Surface, f: dict[str, Any]) -> None:
        a, n = f.get("address"), f.get("network")
        if a and n:
            self._draw_network(b, n)
        elif n:
            self._draw_bits(b, n)
        elif a and a["version"] == 6:
            self._draw_bits(b, None, a)
            inside = a.get("ipv4_inside")
            if inside and b.height > 3:
                b.text(0, 2, truncate(f"{inside['how']}: carries {inside['address']}", b.width), _theme().text)
        elif a:
            y = self._rows(b, [("binary", a["binary"])])
            self._draw_bits(b, None, a, y + 1)
        else:
            r = f.get("range") or {}
            for i, blk in enumerate(r.get("blocks", [])[: b.height]):
                b.text(0, i, blk, _theme().text)

    def _draw_bits(self, b: Surface, n: dict[str, Any] | None, a: dict[str, Any] | None = None, y: int = 0) -> None:
        """The address's bits, network part in the accent colour and host part dim (IPv4), or its
        groups (IPv6)."""
        th = _theme()
        net = ipaddress.ip_network(n["network"]) if n else None
        addr = ipaddress.ip_address(a["address"]) if a else net.network_address
        if addr.version == 6:
            groups = addr.exploded.split(":")
            prefix = net.prefixlen if net else 128
            x = 0
            for i, g in enumerate(groups):
                if x + 5 > b.width:
                    break
                style = th.accent if i * 16 < prefix else th.muted
                x = b.text(x, y, g, style)
                x = b.text(x, y, ":" if i < 7 else "", th.muted)
            if net is not None:
                b.text(0, y + 2, truncate(f"/{prefix}: the first {prefix} of 128 bits are the network", b.width),
                       th.muted)
            return
        bits = "".join(f"{byte:08b}" for byte in addr.packed)
        prefix = net.prefixlen if net else 32
        x = 0
        for i, bit in enumerate(bits):
            if i and i % 8 == 0:
                x = b.text(x, y, ".", th.muted)
            x = b.text(x, y, bit, (th.accent + "bold") if i < prefix else th.muted)
        if net is not None and b.height > y + 2:
            b.text(0, y + 1, truncate(f"{prefix} network bits, {32 - prefix} host bits", b.width), th.muted)
            b.text(0, y + 3, truncate(n["note"], b.width), th.muted)

    def _draw_subnets(self, b: Surface) -> None:
        th = _theme()
        subs = self.subnets()
        if subs is None:
            b.text(0, 0, "A single address has no subnets. Add a prefix (like /24) to see its network's.", th.muted)
            return
        nets, total, prefix = subs
        if prefix < 0:
            b.text(0, 0, f"The {total} block{'s' if total != 1 else ''} that cover the range exactly:", th.muted)
        else:
            more = f" (the first {len(nets):,} shown)" if total > len(nets) else ""
            b.text(0, 0, truncate(f"{total:,} subnets of /{prefix}, {nets[0].num_addresses:,} addresses each{more}",
                                  b.width), th.muted)
        rows = b.height - 1
        self.sub_i = min(self.sub_i, len(nets) - 1)
        if self.sub_i < self.sub_top:
            self.sub_top = self.sub_i
        elif self.sub_i >= self.sub_top + rows:
            self.sub_top = self.sub_i - rows + 1
        for i, net in enumerate(nets[self.sub_top:self.sub_top + rows]):
            k = self.sub_top + i
            first, last = (net[1], net[-2]) if net.version == 4 and net.prefixlen < 31 else (net[0], net[-1])
            mark = "▸ " if k == self.sub_i else "  "
            span = f"{first} – {last}"
            line = f"{mark}{str(net):<{20 if net.version == 4 else 44}} {span:<{33 if net.version == 4 else 82}}"
            hits = on_lists(net, self.lists) if self.lists else []
            if hits:
                line += " on " + ", ".join(h for h, _ in hits)
            b.text(0, 1 + i, truncate(line, b.width), th.accent if k == self.sub_i else th.text)

    def _draw_lists(self, b: Surface) -> None:
        th = _theme()
        if not self.lists:
            b.text(0, 0, "No lists yet. ctrl+o adds one from a file: one address, network or range a line,", th.muted)
            b.text(0, 1, 'or JSON of named lists, like {"office": ["10.20.0.0/16"], "vpn": ["10.99.0.0/24"]}.',
                   th.muted)
            return
        hits = {h["list"]: h["entry"] for h in (self.found or {}).get("lists", [])}
        for i, (name, entries) in enumerate(list(self.lists.items())[: b.height]):
            mark = ("✔", th.good) if name in hits else ("·", th.muted)
            b.text(0, i, mark[0], mark[1])
            detail = f"in {hits[name]}" if name in hits else f"{len(entries)} entr{'y' if len(entries) == 1 else 'ies'}"
            b.text(2, i, truncate(f"{name:<20} {detail}", b.width - 2), th.text if name in hits else th.muted)


class IpListScene(Scene):
    """Every address in a file (or some text), with how often it appears, what kind it is and
    which of your lists it's on. Enter opens one; ``/`` filters (``kind ~ public``, ``count > 3``)."""

    def __init__(self, text: str, title: str = "addresses", lists: dict[str, Sequence[Network]] | None = None,
                 store: Store | None = None):
        self.store = store or Store("hearthglyph")
        self.lists = dict(lists) if lists is not None else saved_lists(self.store)
        self.found = find_addresses(text)
        self.title = title
        self.view: RecordView | None = None

    def on_enter(self) -> None:
        rows = []
        for addr, n in self.found:
            rows.append({"address": str(addr), "count": n, "kind": kind_of(addr)[0],
                         "lists": ", ".join(name for name, _ in on_lists(addr, self.lists))})
        self.view = RecordView(["address", "count", "kind", "lists"], rows, app=self.app, title=self.title)
        self.view.table.on_select = lambda row: self.app.push(IpScene(row["address"], self.lists, self.store))
        self.view.focused = True

    def handle(self, ev) -> bool:
        if self.view is not None and self.view.handle(ev):
            return True
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.quit()
            return True
        return False

    def draw(self, s: Surface) -> None:
        if not self.found:
            s.text(1, 1, "no IP addresses found in that", _theme().muted)
            key_hints(s, s.height - 1, [("q", "quit")])
            return
        if self.view is not None:
            self.view.draw(s.sub(0, 0, s.width, s.height - 1))
        key_hints(s, s.height - 1, [("enter", "open"), ("?", "keys"), ("q", "quit")])


def run_ip(target: str = "", lists: dict[str, Sequence[Network]] | None = None, **app_options: Any) -> None:
    """Open the IP screen: one address, network or range, or a file's addresses as a table."""
    scene: Scene
    if target and os.path.isfile(target):
        scene = IpListScene(Path(target).read_text("utf-8", errors="replace"), os.path.basename(target), lists)
    else:
        scene = IpScene(target, lists)
    app = App(scene, title="ip", **app_options)
    app.keymap.standard()
    app.run()
