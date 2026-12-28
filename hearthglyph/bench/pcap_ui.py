"""The ``hearthglyph pcap`` screens: a packet capture summed up (who talked to whom, protocols,
sites, DNS lookups) and every packet, decoded and as bytes."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Sequence

from ..errors import HearthglyphException
from ..term import App, Keymap, RecordView, Scene, key_hints, panel, pick_file
from ..term.app import alert
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate
from .decoders import Handshake, describe, one_line
from .expert import Finding
from .filters import Filter
from .pcap import LINKTYPES, Capture, Decoded, Packet, Reassembler, read
from .sockets import hexdump, printable
from .streams import Exchange, HttpMessage, Stream, exchanges, in_flow, show, streams

__all__ = ["PcapScene", "PacketScene", "FollowScene", "ExchangeScene", "HandshakeScene", "FindingScene", "LiveScene", "run_pcap", "run_live", "TABS"]

TABS = ("Summary", "Flows", "Sites", "DNS", "Packets", "HTTP", "Messages", "Handshakes", "Devices", "Findings")


def _human(n: float) -> str:
    for unit in ("B", "kB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
    return ""


def _decimals(view: RecordView, places: int, column: str = "t") -> None:
    """Show a time column with a steady number of decimals (0.000010, not 1e-05)."""
    for col in view.table.columns:
        if col.key == column:
            col.fmt = lambda v, p=places: "" if v is None else f"{v:.{p}f}"
            longest = max([len(col.title) + 2] + [len(f"{r.get(column) or 0:.{places}f}") for r in view.table.rows[:1000]])
            if col.width is not None:
                col.width = max(col.width, longest)


def _info(d: Decoded) -> str:
    what = "; ".join(f"{m.protocol.title} {m.info}" for m in d.messages[:3]) or one_line(d)
    if what:
        return f"{d.sport} → {d.dport} {what}"
    if d.proto == "tcp":
        return f"{d.sport} → {d.dport} [{d.flags}]" + (f" {len(d.payload)} B" if d.payload else "")
    if d.proto == "udp":
        return f"{d.sport} → {d.dport}" + (f" {len(d.payload)} B" if d.payload else "")
    return d.info


class PcapScene(Scene):
    """A capture, summed up. ``tab`` goes through Summary, Flows, Sites, DNS, Packets, HTTP,
    Messages (of described protocols), Handshakes (how encrypted conversations started, with fingerprints) and Devices (what's on the network, by
    its own account) and Findings (what's worth a look, and why); enter on a flow shows its packets, enter on a packet shows it decoded and as bytes, enter
    on an HTTP request shows it with its answer; ``f`` follows a flow's conversation; ``/`` filters any
    table (``app ~ dns``, ``bytes > 10000``); ``ctrl+e`` exports (flows as ``.csv``, or everything
    as ``.json``).

    :param source: a capture file's path, or a :class:`~hearthglyph.bench.pcap.Capture` already read
    :param filter: keep only some of a file's packets (text, or a
        :class:`~hearthglyph.bench.filters.Filter`)
    :param protocols: files describing protocols to look for (see :mod:`hearthglyph.bench.dissect`); ``ctrl+r``
        reads them and the capture again, to try a change to one
    """

    def __init__(self, source: str | Path | Capture, filter: str | Filter = "", protocols: Sequence[str | Path] = ()):
        self.filter = filter
        self.protocols = protocols
        self.path = source.path if isinstance(source, Capture) else str(source)
        self.cap: Capture | None = source if isinstance(source, Capture) else None
        self.error: str | None = None
        self.tab = 0
        self.views: dict[str, RecordView] = {}
        self.flow_filter: Any = None
        self._reading = False
        self.keymap = Keymap(name="Capture")
        if protocols and not isinstance(source, Capture):
            self.keymap.add("Read it again", self.reread, "ctrl+r", group="Capture", hint="after changing a protocol's file")
        self.keymap.add("Export", self.export, "ctrl+e", group="Capture", hint="flows .csv, or all as .json")

    # ---------------------------------------------------------------- loading
    def on_enter(self) -> None:
        if self.cap is not None:
            self._build()
            return
        if self.views or self.error:
            return

        self._read()

    def reread(self) -> None:
        """Read the capture again, with its protocols' files as they are now."""
        self._read(again=True)

    def _read(self, again: bool = False) -> None:
        def done(cap: Capture) -> None:
            self.cap, self.error, self.flow_filter = cap, None, None
            self.views.pop("HTTP", None)
            self._build()
            if again:
                self.app.toast("read again")

        def failed(e: BaseException) -> None:
            if again and self.cap is not None:       # what was there stays
                alert(self.app, "Couldn't read it again", e.describe() if isinstance(e, HearthglyphException) else str(e))
                return
            msg = getattr(e, "message", None) or str(e)
            hint = getattr(e, "hint", None)
            self.error = msg + (f" ({hint})" if hint else "")
        self.app.run_in_thread(lambda: read(self.path, filter=str(self.filter) if self.protocols else self.filter,
                                             protocols=self.protocols), on_done=done, on_error=failed, name="read capture")

    def _rel(self, t: float) -> float:
        return t - (self.cap.first or 0.0) if self.cap and t else 0.0

    def _build(self) -> None:
        cap = self.cap
        assert cap is not None
        flows = [{**f.to_dict(), "names": ", ".join(sorted(f.names)), "_f": f} for f in cap.flows]
        self.views["Flows"] = RecordView(["proto", "a", "b", "app", "packets", "bytes", "duration", "flags", "names"],
                                         flows, app=self.app, title=f"Flows · {len(flows):,}")
        self.views["Flows"].table.on_select = self.show_flow
        sites = [{"t": round(self._rel(t), 3), "client": c, "server": s, "how": h, "name": n}
                 for t, c, s, h, n in cap.names]
        self.views["Sites"] = RecordView(["t", "client", "server", "how", "name"], sites, app=self.app,
                                         title=f"Sites · {len(sites):,}")
        _decimals(self.views["Sites"], 3)
        dns = [{"t": round(self._rel(t), 3), "client": c, "name": n, "type": ty,
                "answer": "(asked)" if a is None else (", ".join(a) or "(nothing)")} for t, c, n, ty, a in cap.dns]
        self.views["DNS"] = RecordView(["t", "client", "name", "type", "answer"], dns, app=self.app,
                                       title=f"DNS · {len(dns):,}")
        _decimals(self.views["DNS"], 3)
        said = [{"t": round(self._rel(m.t), 3), "from": m.src, "to": m.dst, "protocol": m.message.protocol.name,
                 "info": m.message.info, "_n": m.packet} for m in cap.messages]
        total = sum(cap.message_counts.values())
        self.views["Messages"] = RecordView(["t", "from", "to", "protocol", "info"], said, app=self.app, title=f"Messages · {len(said):,}"
                                            + (f" (the first of {total:,})" if total > len(said) else ""))
        self.views["Messages"].table.on_select = self.show_message
        _decimals(self.views["Messages"], 3)
        starts = [{**h.to_dict(), "t": round(self._rel(h.t), 3), "_h": h} for h in cap.handshakes]
        self.views["Handshakes"] = RecordView(["t", "client", "server", "via", "name", "version", "fingerprint", "alpn"],
                                              starts, app=self.app, title=f"Handshakes · {len(starts):,}")
        self.views["Handshakes"].table.on_select = lambda row: self.app.push(HandshakeScene(row["_h"]))
        _decimals(self.views["Handshakes"], 3)
        devices = [{**x, "addresses": ", ".join(x["addresses"]), "names": ", ".join(x["names"]), "kinds": ", ".join(x["kinds"]),
                    "mac": x["mac"] + (" (private)" if x["private_mac"] else ""), "seen": ", ".join(x["seen"])}
                   for x in (d.to_dict() for d in cap.devices)]
        self.views["Devices"] = RecordView(["addresses", "names", "kinds", "vendor", "mac", "seen"], devices, app=self.app,
                                           title=f"Devices · {len(devices):,}")
        found = [{**x.to_dict(), "t": round(self._rel(x.t), 3) if x.t else None, "_x": x} for x in cap.findings]
        self.views["Findings"] = RecordView(["level", "title", "t", "count", "kind"], found, app=self.app,
                                            title=f"Findings · {len(found):,}" if found else "Findings · nothing stands out")
        self.views["Findings"].table.on_select = lambda row: self.app.push(FindingScene(row["_x"]))
        _decimals(self.views["Findings"], 3)
        self._packets()
        for v in self.views.values():
            v.focused = True

    def _packets(self, flow: Any = None) -> None:
        cap = self.cap
        assert cap is not None
        rows = []
        several = len(cap.per_interface) > 1
        pieces = Reassembler()
        for i, (p, d) in enumerate(cap.packets, 1):
            if flow is not None:
                if d.piece is not None:
                    pieces.add(p, d)
                if not in_flow(d, flow, pieces.ports(d)):
                    continue
            rows.append({"no": i, "t": round(self._rel(p.t), 6), "src": d.src or "?", "dst": d.dst or "?",
                         "proto": d.proto or LINKTYPES.get(p.linktype, "?"), "len": p.length, **({"on": cap.interface(p.interface)} if several else {}),
                         "info": _info(d), "_p": (i, p, d)})
        title = f"Packets · {len(rows):,}" + (f" in {flow.a} ↔ {flow.b}" if flow is not None else "")
        if flow is None and cap.count > len(cap.packets):
            title += f" (the first {len(cap.packets):,} of {cap.count:,})"
        self.views["Packets"] = RecordView(["no", "t", "src", "dst", "proto", "len", *(["on"] if several else []), "info"], rows, app=self.app,
                                           title=title)
        _decimals(self.views["Packets"], 6)
        self.views["Packets"].table.on_select = lambda row: self.app.push(PacketScene(*row["_p"]))
        self.views["Packets"].focused = True

    # ----------------------------------------------------------------- actions
    def show_message(self, row: dict) -> None:
        assert self.cap is not None
        if row["_n"] <= len(self.cap.packets):
            self.app.push(PacketScene(row["_n"], *self.cap.packets[row["_n"] - 1]))
        else:
            self.app.toast("its packet wasn't kept: a filter can narrow it down")

    def show_flow(self, row: dict) -> None:
        self.flow_filter = row["_f"]
        self._packets(row["_f"])
        self.tab = TABS.index("Packets")

    def follow(self) -> None:
        """Follow the conversation of the chosen flow, or the one whose packets are showing."""
        row = self.views["Flows"].table.current
        flow = self.flow_filter if TABS[self.tab] == "Packets" else row["_f"] if row else None
        if flow is None:
            return
        cap = self.cap

        def done(found: list[Stream]) -> None:
            if found:
                self.app.push(FollowScene(found))
            else:
                self.app.toast("nothing to follow: only TCP and UDP carry conversations"
                               if flow.proto not in ("tcp", "udp") else "its packets weren't kept", "bad")
        self.app.run_in_thread(lambda: streams(cap, flow), on_done=done, name="follow")

    def _load_http(self) -> None:
        """Read the HTTP out of the capture, the first time it's looked at."""
        if "HTTP" in self.views or self._reading or self.cap is None:
            return
        self._reading = True
        cap = self.cap

        def done(found: list[Exchange]) -> None:
            rows = [{"t": round(self._rel(x.t), 3), "client": x.client, "method": x.method, "url": x.url or x.server,
                     "status": x.status or None, "type": x.type, "bytes": len(x.response.body) if x.response else 0,
                     "note": x.response.note if x.response else "no answer", "_x": x} for x in found]
            view = RecordView(["t", "client", "method", "url", "status", "type", "bytes", "note"], rows, app=self.app,
                              title=f"HTTP · {len(rows):,}")
            view.table.on_select = lambda row: self.app.push(ExchangeScene(row["_x"]))
            view.focused = True
            self.views["HTTP"] = view
            _decimals(view, 3)
        self.app.run_in_thread(lambda: exchanges(cap), on_done=done, name="read http")

    def export(self) -> None:
        if self.cap is None:
            return
        cap = self.cap

        def done(path) -> None:
            p = Path(path)
            try:
                if p.suffix.lower() == ".json":
                    p.write_text(json.dumps(cap.to_dict(), indent=1), "utf-8")
                else:
                    lines = ["proto,a,b,app,packets,bytes,a_bytes,b_bytes,first,duration,flags,names"]
                    for f in cap.flows:
                        d = f.to_dict()
                        lines.append(",".join(str(d[k]) if k != "names" else '"' + " ".join(d[k]) + '"'
                                              for k in ("proto", "a", "b", "app", "packets", "bytes", "a_bytes",
                                                        "b_bytes", "first", "duration", "flags", "names")))
                    p.write_text("\n".join(lines) + "\n", "utf-8")
            except OSError as e:
                self.app.toast(f"couldn't save it: {e.strerror or e}", "bad")
                return
            self.app.toast(f"saved {p.name}")
        stem = Path(self.path).stem if self.path and not self.path.startswith("live on ") else \
            "capture" + self.path[len("live on"):].replace(" ", "-")
        pick_file(self.app, mode="save", patterns=["*.csv", "*.json"], name=f"{stem}-flows.csv", on_pick=done)

    # ------------------------------------------------------------------- keys
    def handle(self, ev) -> bool:
        tab = TABS[self.tab]
        view = self.views.get(tab)
        if isinstance(ev, Key) and ev in ("tab", "shift+tab"):
            self.tab = (self.tab + (1 if ev == "tab" else -1)) % len(TABS)
            return True
        if isinstance(ev, Key) and ev == "escape" and tab == "Packets" and self.flow_filter is not None \
                and view is not None and not view.editing:
            self.flow_filter = None
            self._packets()
            self.tab = TABS.index("Flows")
            return True
        if isinstance(ev, Key) and ev == "f" and self.cap is not None and view is not None and not view.editing \
                and (tab == "Flows" or tab == "Packets" and self.flow_filter is not None):
            self.follow()
            return True
        if view is not None and view.handle(ev):
            return True
        if isinstance(ev, Key) and ev in ("escape", "q"):
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
            return True
        return False

    # ----------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        name = Path(self.path).name if self.path else "capture"
        if self.error:
            s.text(1, 1, truncate(f"✖ {name}: {self.error}", W - 2), th.bad)
            key_hints(s, H - 1, [("q", "quit")])
            return
        if self.cap is None:
            s.text(1, 1, f"reading {name}…", th.muted)
            return
        tabs = "  ".join(f"[{'bold' if i == self.tab else 'dim'}]{t}[/]" for i, t in enumerate(TABS))
        s.markup(1, 0, f"{truncate(name, 30)}  {tabs}")
        tab = TABS[self.tab]
        area = s.sub(0, 1, W, H - 2)
        if tab == "Summary":
            self._draw_summary(panel(area, Rect(0, 0, W, area.height), None))
        elif tab in self.views:
            self.views[tab].draw(area)
        else:
            self._load_http()
            area.text(1, 1, "reading the conversations…", th.muted)
        hints = [("tab", TABS[(self.tab + 1) % len(TABS)]), ("/", "filter"), ("enter", "open"), ("ctrl+e", "export")]
        if tab == "Packets" and self.flow_filter is not None:
            hints.append(("esc", "all packets"))
        if tab == "Flows" or tab == "Packets" and self.flow_filter is not None:
            hints.insert(3, ("f", "follow"))
        key_hints(s, H - 1, hints + [("?", "keys"), ("q", "quit")])

    def _draw_summary(self, b: Surface) -> None:
        th = _theme()
        cap = self.cap
        assert cap is not None
        sm = cap.summary()
        lines: list[tuple[str, Any]] = []
        lines.append((f"{cap.count:,} packets, {_human(cap.bytes)}, over {sm['seconds']:g} seconds", th.title))
        if sm["start"]:
            lines.append((f"from {sm['start']} to {sm['end']}", th.muted))
        lines.append(("link: " + ", ".join(f"{k} ({v:,})" for k, v in sm["link"].items()), th.muted))
        if cap.filter:
            lines.append((f"filter: {cap.filter} (left out {cap.left_out:,} other packets)", th.accent))
        if cap.truncated:
            lines.append((f"{cap.truncated:,} packets were captured cut short (a snap length)", th.warn))
        if cap.undecoded:
            lines.append((f"{cap.undecoded:,} packets couldn't be decoded", th.muted))
        if cap.findings:
            serious = sum(1 for x in cap.findings if x.level == "problem")
            lines.append((f"{len(cap.findings):,} worth a look" + (f", {serious:,} serious" if serious else "")
                          + ": see Findings (shift+tab)", th.bad if serious else th.warn))
        lines.append(("", th.text))
        lines.append(("Protocols", th.title))
        top = cap.protocols.most_common(14)
        width = max((len(k) for k, _ in top), default=4)
        most = top[0][1] if top else 1
        for k, v in top:
            bar = "█" * max(1, int(20 * v / most))
            lines.append((f"  {k:<{width}} {v:>9,}  {bar}", th.text))
        lines.append(("", th.text))
        lines.append(("Top talkers (bytes sent)", th.title))
        for addr, n in cap.talkers.most_common(8):
            lines.append((f"  {addr:<40} {_human(n):>10}", th.text))
        col = b.width // 2 + 2
        right: list[tuple[str, Any]] = [("Biggest flows", th.title)]
        for f in cap.flows[:8]:
            right.append((f"  {f.a} ↔ {f.b}", th.text))
            right.append((f"    {f.proto} {f.app} · {f.packets:,} packets · {_human(f.bytes)}", th.muted))
        if cap.names:
            right += [("", th.text), ("Sites", th.title)]
            from collections import Counter
            for n, k in Counter(x[4] for x in cap.names).most_common(6):
                right.append((f"  {n}  ×{k}", th.text))
        for i, (text, style) in enumerate(lines[: b.height]):
            b.text(0, i, truncate(text, col - 2 if b.width >= 90 else b.width), style)
        if b.width >= 90:
            for i, (text, style) in enumerate(right[: b.height]):
                b.text(col, i, truncate(text, b.width - col), style)


class PacketScene(Scene):
    """One packet: what it is, and its bytes (``h`` switches the payload between hex and text)."""

    def __init__(self, number: int, packet: Packet, decoded: Decoded):
        self.number, self.p, self.d = number, packet, decoded
        self.top = 0
        self.as_text = False

    def lines(self) -> list[str]:
        p, d = self.p, self.d
        when = ""
        if p.t:
            us = int(round(p.t * 1e6))
            when = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(us // 1_000_000)) + f".{us % 1_000_000:06d}Z"
        out = [f"Packet {self.number}  {when}",
               f"{p.length:,} bytes on the wire, {len(p.data):,} captured, link {LINKTYPES.get(p.linktype, p.linktype)}"]
        if d.proto:
            out.append(f"{d.proto.upper()}  {d.src} → {d.dst}" + (f"  (IPv{d.ip})" if d.ip else ""))
        if d.sport or d.dport:
            out.append(f"ports {d.sport} → {d.dport}" + (f"  flags {d.flags}" if d.flags else ""))
        if d.info:
            out.append(d.info)
        from .pcap import http_request
        if d.payload:
            req = http_request(d.payload)
            if d.messages:
                out += [ln for m in d.messages for ln in ["", *m.lines()]]
            else:
                out += describe(d)
            if req:
                req = tuple(printable(x.encode()) for x in req)
                out.append(f"HTTP {req[0]} {req[1]}" + (f" (host {req[2]})" if req[2] else ""))
            out += ["", f"Payload ({len(d.payload):,} bytes)"]
            out += printable(d.payload[:4096]).split("\n") if self.as_text else hexdump(d.payload[:4096])
        out += ["", "The whole packet"] + hexdump(p.data[:8192])
        return out

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("escape", "q", "backspace"):
            self.app.pop(self)
        elif ev == "h":
            self.as_text = not self.as_text
        elif ev in ("up", "down", "pageup", "pagedown"):
            self.top = max(0, self.top + {"up": -1, "down": 1, "pageup": -15, "pagedown": 15}[ev])
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        th = _theme()
        b = panel(s, Rect(0, 0, s.width, s.height - 1), f"Packet {self.number}", focus=True)
        lines = self.lines()
        self.top = min(self.top, max(0, len(lines) - b.height))
        for i, line in enumerate(lines[self.top:self.top + b.height]):
            b.text(0, i, truncate(line, b.width), th.title if i + self.top == 0 else th.text)
        key_hints(s, s.height - 1, [("↑↓", "scroll"), ("h", "payload as " + ("hex" if self.as_text else "text")),
                                    ("esc", "back")])


class _Reading(Scene):
    """Lines to scroll through, some of them coloured by who sent them, with ``h`` for hex."""
    name = ""

    def __init__(self) -> None:
        self.top = 0
        self.as_hex = False
        self._lines: tuple[Any, list[tuple[str, str]]] | None = None

    def key(self) -> Any:
        """What the lines depend on, besides ``h``: they're made again when it changes."""
        return None

    def lines(self) -> list[tuple[str, str]]:
        """``(who, text)``: a (the client), b, note or title."""
        raise NotImplementedError

    def hints(self) -> list[tuple[str, str]]:
        return []

    def _hex(self) -> tuple[str, str]:
        return "h", "as text" if self.as_hex else "as hex"

    def _shown(self) -> list[tuple[str, str]]:
        key = (self.as_hex, self.key())
        if self._lines is None or self._lines[0] != key:
            self._lines = (key, self.lines())
        return self._lines[1]

    def save(self, name: str, data: bytes) -> None:
        """Save some bytes exactly as they were sent (asks where)."""
        def done(path: Any) -> None:
            try:
                Path(path).write_bytes(data)
            except OSError as e:
                self.app.toast(f"couldn't save it: {e.strerror or e}", "bad")
                return
            self.app.toast(f"saved {Path(path).name}")
        if data:
            pick_file(self.app, mode="save", name=name, on_pick=done)
        else:
            self.app.toast("there's nothing to save", "bad")

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        moves = {"up": -1, "down": 1, "pageup": -15, "pagedown": 15, "home": -10 ** 9, "end": 10 ** 9}
        if ev in ("escape", "q", "backspace"):
            self.app.pop(self)
        elif ev == "h":
            self.as_hex, self.top = not self.as_hex, 0
        elif ev in tuple(moves):
            self.top = max(0, self.top + next(v for k, v in moves.items() if ev == k))
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        th = _theme()
        b = panel(s, Rect(0, 0, s.width, s.height - 1), self.name, focus=True)
        lines = self._shown()
        self.top = min(self.top, max(0, len(lines) - b.height))
        styles = {"a": th.accent, "b": th.text, "note": th.warn, "title": th.title}
        for i, (who, line) in enumerate(lines[self.top:self.top + b.height]):
            b.text(0, i, truncate(line, b.width), styles[who])
        key_hints(s, s.height - 1, [("↑↓", "scroll")] + self.hints() + [("esc", "back")])


#: The most of one side's turn, and of a body, put on the screen (saving gives all of it)
_SHOW = 256 * 1024


class FollowScene(_Reading):
    """A conversation, put back together: ``→`` from the side that opened it, ``←`` from the other. ``w`` shows
    both sides or one, ``h`` everything as hex, ``s`` saves what one side sent, exactly; left and right go
    between conversations when the same ports were used more than once.

    :param found: from :func:`~hearthglyph.bench.streams.streams`
    """
    name = "Conversation"
    WAYS = (("both sides", "ab"), ("→ only", "a"), ("← only", "b"))

    def __init__(self, found: list[Stream]):
        super().__init__()
        self.found = found
        self.index = self.way = 0

    def key(self) -> Any:
        return self.index, self.way

    def lines(self) -> list[tuple[str, str]]:
        s = self.found[self.index]
        out = [("title", s.title())]
        if len(self.found) > 1:
            out.append(("note", f"conversation {self.index + 1} of {len(self.found)} on these ports"))
        for side, t, data, missing in s.turns():
            if side not in self.WAYS[self.way][1]:
                continue
            arrow = "→" if side == "a" else "←"
            if missing:
                out.append(("note", f"{arrow} {missing:,} bytes weren't captured"))
                continue
            out.append(("title", f"{arrow} {t - s.first:.3f}s  {len(data):,} B"))
            out += [(side, "  " + ln) for ln in show(data[:_SHOW], self.as_hex)]
            if len(data) > _SHOW:
                out.append(("note", f"  ... and {len(data) - _SHOW:,} more bytes"))
        return out

    def hints(self) -> list[tuple[str, str]]:
        more = [("←→", "next conversation")] if len(self.found) > 1 else []
        return [self._hex(), ("w", self.WAYS[(self.way + 1) % 3][0]), ("s", "save a side")] + more

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev == "w":
            self.way, self.top = (self.way + 1) % 3, 0
        elif isinstance(ev, Key) and ev == "s":
            side = self.WAYS[self.way][1]
            if len(side) > 1:
                self.app.toast("choose a side to save first, with w")
            else:
                self.save("sent.bin" if side == "a" else "answered.bin", self.found[self.index].data(side))
        elif isinstance(ev, Key) and ev in ("left", "right"):
            self.index, self.top = (self.index + (1 if ev == "right" else -1)) % len(self.found), 0
        else:
            return super().handle(ev)
        return True


class ExchangeScene(_Reading):
    """An HTTP request and its answer, with their headers and bodies (unpacked); ``s`` saves the answer's body."""
    name = "HTTP"

    def __init__(self, exchange: Exchange):
        super().__init__()
        self.x = exchange

    def lines(self) -> list[tuple[str, str]]:
        x = self.x
        out = [("title", f"{x.client} → {x.server}")]

        def message(side: str, m: HttpMessage | None, none: str) -> None:
            out.append(("note", ""))
            if m is None:
                out.append(("note", none))
                return
            out.append(("title", m.line))
            out.extend((side, f"{k}: {v}") for k, v in m.headers)
            if m.note:
                out.append(("note", m.note))
            if m.body:
                out.append(("note", ""))
                out.extend((side, ln) for ln in show(m.body[:_SHOW], self.as_hex))
                if len(m.body) > _SHOW:
                    out.append(("note", f"... and {len(m.body) - _SHOW:,} more bytes"))
        message("a", x.request, "the request wasn't captured")
        message("b", x.response, "no answer was captured")
        return out

    def hints(self) -> list[tuple[str, str]]:
        return [self._hex(), ("s", "save the body")]

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev == "s":
            self.save(self.x.filename, self.x.response.body if self.x.response else b"")
            return True
        return super().handle(ev)


class HandshakeScene(_Reading):
    """How an encrypted conversation started: who, the versions, and both sides' fingerprints."""
    name = "Handshake"

    def __init__(self, handshake: Handshake):
        super().__init__()
        self.h = handshake

    def lines(self) -> list[tuple[str, str]]:
        h = self.h
        ssh = h.via == "ssh"
        out = [("title", f"{h.via.upper()} {h.client} → {h.server}"), ("note", "")]
        if not ssh:
            out.append(("b", f"site asked for      {h.name or '(none given)'}"))
        out.append(("b", f"version             {h.version or '?'}" + ("" if h.answer else " (the newest offered)")))
        for label, value in (("offered inside", h.alpn), ("cipher chosen", h.cipher), ("client", h.client_software),
                             ("server", h.server_software), ("client, HASSH" if ssh else "client, JA4", h.fingerprint),
                             ("client, JA3", h.ja3), ("server, HASSH" if ssh else "server, JA3S", h.answer)):
            if value:
                out.append(("b", f"{label:<20}{value}"))
        return out + [("note", ""), ("note", "The same program makes the same fingerprint wherever it connects. It's a hint, not proof:"),
                      ("note", "programs can share one, or copy another's.")]


class FindingScene(_Reading):
    """Something worth a look: what was seen, and what it could mean."""
    name = "Finding"

    def __init__(self, finding: Finding):
        super().__init__()
        self.x = finding
        self.width = 80

    def key(self) -> Any:
        return self.width

    def draw(self, s: Surface) -> None:
        self.width = s.width
        super().draw(s)

    def lines(self) -> list[tuple[str, str]]:
        import textwrap
        x = self.x
        width = max(20, min(100, self.width - 4))
        out = [("title", ln) for ln in textwrap.wrap(x.title, width)] + [("note", "")]
        out += [("b", ln) for ln in textwrap.wrap(x.why, width)] + [("note", "")]
        for label, value in (("how serious", x.level), ("from", x.who), ("to", x.where), ("seen", f"{x.count:,} time{'' if x.count == 1 else 's'}"),
                             ("first", time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(x.t)) + "Z" if x.t else "")):
            if value:
                out.append(("b", f"{label:<13}{value}"))
        return out


def run_pcap(path: str, filter: str | Filter = "", protocols: Sequence[str] = (), **app_options: Any) -> None:
    """Open a capture file, whole or only the packets a ``filter`` keeps."""
    app = App(PcapScene(path, filter, protocols), title="pcap", **app_options)
    app.keymap.standard()
    app.run()


class LiveScene(Scene):
    """A live capture as it happens: counts, protocols, the biggest flows, sites and DNS, updated
    twice a second. ``s`` stops and opens the whole capture (flows, packets and the rest);
    ``q`` stops and quits.

    :param capturer: a :class:`~hearthglyph.bench.capture.Capturer` not yet started
    """

    def __init__(self, capturer: Any):
        self.capturer = capturer
        self.error: str | None = None
        self._worth: list[Finding] = []
        self._looked = 0.0
        self.keymap = Keymap(name="Live capture")
        self.keymap.add("Stop and look at it all", self.finish, "s", group="Live capture")

    def on_enter(self) -> None:
        if self.capturer.running or self.error:
            return
        try:
            self.capturer.start()
        except Exception as e:                                    # noqa: BLE001 - shown on screen
            msg = getattr(e, "message", None) or str(e)
            hint = getattr(e, "hint", None)
            self.error = msg + (f" ({hint})" if hint else "")
            return
        self.app.every(0.5, lambda: None)                         # redraw twice a second

    def on_exit(self) -> None:
        self.capturer.stop()

    def finish(self) -> None:
        self.capturer.stop()
        cap = self.capturer.summary.result()
        cap.path = (self.capturer.files or [self.capturer.write_path])[-1] or f"live on {self.capturer.iface}"
        self.app.replace(PcapScene(cap))

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.capturer.stop()
            self.app.quit()
            return True
        return False

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        c = self.capturer
        if self.error:
            s.text(1, 1, truncate("✖ " + self.error, W - 2), th.bad)
            key_hints(s, H - 1, [("q", "quit")])
            return
        cap = c.summary.result()
        secs = time.time() - c.started if c.started else 0
        state = "capturing" if c.running else "stopped"
        head = (f"{state} on {c.iface} · {cap.count:,} packets · {_human(cap.bytes)} · {secs:.0f}s"
                + (f" · filter: {c.filter}" + (" (in the kernel)" if c.in_kernel else "") if str(c.filter) else "")
                + (f" · saving to {Path((c.files or [c.write_path])[-1]).name}" if c.write_path else ""))
        if cap.dropped:
            head += f" · missed {cap.dropped:,}"
        if time.monotonic() - self._looked > 2:
            self._looked, self._worth = time.monotonic(), c.summary.findings()
        serious = [x for x in self._worth if x.level == "problem"]
        s.text(1, 0, truncate(head, W - 2), th.title if c.running else th.muted)
        if self._worth and not c.error:
            text = f"! {serious[0].title}" if serious else f"{len(self._worth):,} worth a look"
            more = f" (and {len(self._worth) - 1:,} more worth a look)" if serious and len(self._worth) > 1 else ""
            s.text(1, 1, truncate(text + more, W - 2), th.bad if serious else th.muted)
        if c.error:
            s.text(1, 1, truncate("✖ " + c.error, W - 2), th.bad)
        half = W // 2
        top_h = max(6, (H - 3) // 2)
        left = panel(s, Rect(0, 2, half, top_h), "Protocols")
        most = cap.protocols.most_common(left.height)
        peak = most[0][1] if most else 1
        for i, (k, v) in enumerate(most):
            left.text(0, i, truncate(f"{k:<8} {v:>8,}  " + "█" * max(1, int((left.width - 20) * v / peak)),
                                     left.width), th.text)
        right = panel(s, Rect(half, 2, W - half, top_h), "Biggest flows")
        with c.summary.lock:
            flows = sorted(c.summary._flows.values(), key=lambda f: -f.bytes)[: right.height]
        for i, f in enumerate(flows):
            right.text(0, i, truncate(f"{f.a} ↔ {f.b}  {f.app} {_human(f.bytes)}", right.width), th.text)
        sites = panel(s, Rect(0, 2 + top_h, half, H - 3 - top_h), "Sites")
        for i, (_t, _c, _s, how, name) in enumerate(reversed(cap.names[-sites.height:])):
            sites.text(0, i, truncate(f"{how:<4} {name}", sites.width), th.text)
        dns = panel(s, Rect(half, 2 + top_h, W - half, H - 3 - top_h), "DNS")
        asked = [q for q in cap.dns if q[4] is not None] or cap.dns
        for i, (_t, _c, name, ty, ans) in enumerate(reversed(asked[-dns.height:])):
            dns.text(0, i, truncate(f"{name} {ty} → {', '.join(ans) if ans else '…'}", dns.width), th.text)
        key_hints(s, H - 1, [("s", "stop and look at it all"), ("q", "stop and quit")])


def run_live(iface: str, filter: str | Filter = "", write: str | None = None, count: int | None = None,
             seconds: float | None = None, rotate: str = "", keep: int | None = None, protocols: Sequence[str] = (), **app_options: Any) -> None:
    """Capture live on ``iface`` (or several, with commas between), showing it as it happens."""
    from .capture import Capturer
    app = App(LiveScene(Capturer(iface, filter, write, count, seconds, rotate=rotate, keep=keep, protocols=protocols)), title="pcap", **app_options)
    app.keymap.standard()
    app.run()
