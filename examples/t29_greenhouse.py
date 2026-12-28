"""Tutorial 29: reading your own network. A greenhouse's sensors send readings in a small protocol of their own.
This describes the protocol as data, shows the readings as they pass, and points out what else is worth a look.

    python examples/t29_greenhouse.py                    # a pretend night, played quickly
    python examples/t29_greenhouse.py night.pcap         # a capture file
    python examples/t29_greenhouse.py --live en0         # your own network (needs sudo, or Npcap on Windows)
    python examples/t29_greenhouse.py --save night.pcap  # the pretend night as a file, and greenhouse.json beside it

Keys: ↑↓ choose a finding, and read what it could mean; q quits.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import struct
import textwrap
import time
from pathlib import Path

from hearthglyph.bench.capture import Capturer
from hearthglyph.bench.dissect import read_protocol
from hearthglyph.bench.pcap import Packet, Summarizer, build, packets, write_pcap
from hearthglyph.term import App, Key, Rect, Scene, Surface, key_hints, panel, sparkline
from hearthglyph.term.width import truncate

DESCRIPTION = {
    "name": "greenhouse",
    "title": "Greenhouse",
    "about": "Readings from the sensors on the benches",
    "on": "udp port 4211",
    "fields": [
        {"name": "magic", "type": "text", "length": 2, "expect": "GH"},
        {"name": "kind", "type": "u8", "names": {"1": "reading", "2": "battery low"}},
        {"name": "sensor", "type": "text", "length": "u8"},
        {"name": "heat", "type": "i16", "scale": 0.1, "unit": "°C", "when": "kind == 1"},
        {"name": "damp", "type": "u8", "unit": "%", "when": "kind == 1"},
        {"name": "battery", "type": "u8", "unit": "%"},
    ],
    "info": "{sensor} {kind} {heat} {damp}",
}
GREENHOUSE = read_protocol(DESCRIPTION)

HUB, STRANGER = "192.168.1.2", "192.168.1.66"
SENSORS = {"seedlings": "192.168.1.31", "tomatoes": "192.168.1.32", "ferns": "192.168.1.33"}
DUSK, HOURS, EVERY = 1797285600.0, 9, 300.0         # when the night begins, how long it is, and seconds between readings
FROST = 5.0                                         # too cold for anything in there
SPEED = 900.0                                       # how many times faster the pretend night goes


# ------------------------------------------------------------- a pretend night
def message(sensor: str, heat: float, damp: int, battery: int) -> bytes:
    """A reading, as a sensor sends it."""
    name = sensor.encode()
    if battery < 10:
        return b"GH\x02" + bytes([len(name)]) + name + bytes([battery])
    return b"GH\x01" + bytes([len(name)]) + name + struct.pack("!hBB", round(heat * 10), damp, battery)


def night(seed: int = 4) -> list[Packet]:
    """A night on the network: the sensors, a heater that fails, and something looking round at ten past three."""
    rng, out = random.Random(seed), []

    def send(t: float, *args, **kw) -> None:
        frame = build(*args, **kw)
        out.append(Packet(t, frame, 1, len(frame)))
    for i in range(int(HOURS * 3600 / EVERY)):
        hour = i * EVERY / 3600
        for n, (sensor, address) in enumerate(SENSORS.items()):
            heat = 17 - 6 * math.sin(math.pi * hour / HOURS) + n + rng.uniform(-0.4, 0.4)
            if sensor == "tomatoes" and hour > 5:   # its heater has stopped
                heat -= (hour - 5) * 4
            battery = 80 if sensor != "ferns" else 24 - i // 6
            send(DUSK + i * EVERY + n * 20 + rng.uniform(0, 2), address, HUB, "udp", 50000 + n, 4211,
                 message(sensor, heat, 60 + rng.randrange(9), battery))
    for i, port in enumerate(range(20, 90)):
        t = DUSK + 5.17 * 3600 + i * 0.05
        send(t, STRANGER, HUB, "tcp", 41000 + i, port, flags="S", seq=9)
        send(t + 0.001, HUB, STRANGER, "tcp", port, 41000 + i, flags="SA" if port == 80 else "RA", ack=10)
    return sorted(out, key=lambda p: p.t)


# ------------------------------------------------------------- the screen
class Watch(Scene):
    """The benches, and what's worth a look. ``summary`` sums packets up as they come; ``waiting`` are ones still to
    be played, and without any it only watches (a live capture fills the summary by itself)."""
    animated = True

    def __init__(self, summary: Summarizer, waiting: list[Packet] | None = None, speed: float = SPEED) -> None:
        self.summary, self.waiting, self.speed = summary, waiting or [], speed
        self.now = self.waiting[0].t if self.waiting else 0.0
        self.played = self.seen = self.chosen = 0
        self.benches: dict[str, dict] = {}
        self.findings: list = []
        self.looked = -1.0

    def update(self, dt: float) -> None:
        self.now += dt * self.speed
        while self.played < len(self.waiting) and self.waiting[self.played].t <= self.now:
            self.summary.add(self.waiting[self.played])
            self.played += 1
        heard = self.summary.cap.messages
        for h in heard[self.seen:]:
            self.hear(h)
        self.seen = len(heard)
        if self.app.time - self.looked > 1:         # going over it all takes a moment: once a second will do
            self.looked, self.findings = self.app.time, self.summary.findings()

    def hear(self, h) -> None:
        m = h.message
        if m.protocol.name != "greenhouse" or m.problem:
            return
        bench = self.benches.setdefault(m.get("sensor"), {"heat": [], "damp": 0})
        bench.update(t=h.t, battery=m.get("battery"))
        if m.get("heat") is not None:
            bench["heat"] = [*bench["heat"], m.get("heat")][-300:]
            bench["damp"] = m.get("damp")

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("up", "down"):
            self.chosen += 1 if ev == "down" else -1
            return True
        if isinstance(ev, Key) and ev in ("q", "escape"):
            self.app.quit()
            return True
        return False

    def draw(self, s: Surface) -> None:
        cap = self.summary.cap
        clock = time.strftime("%H:%M", time.gmtime(cap.last)) if cap.last else "--:--"
        s.markup(1, 0, f"[b]The greenhouse[/]  {clock}  [dim]{cap.count:,} packets, {len(cap.messages):,} messages[/]")
        tall = max(5, len(self.benches) + 2)
        b = panel(s, Rect(0, 1, s.width, tall), "Benches")
        for y, (name, x) in enumerate(sorted(self.benches.items())):
            heat = x["heat"][-1] if x["heat"] else 0.0
            colour = "#ff5a4a" if heat < FROST else "#ffcf5a" if heat < FROST + 4 else "#7ccf6b"
            low = "  [#ff5a4a]battery low[/]" if x["battery"] < 10 else ""
            b.markup(0, y, f"{name:<12}[{colour}]{heat:5.1f} °C[/]  {x['damp']:3} %  {sparkline(x['heat'][-(b.width - 45):])}{low}")
        rest = Rect(0, 1 + tall, s.width, s.height - tall - 2)
        f = panel(s, rest, f"Worth a look · {len(self.findings)}")
        self.chosen = max(0, min(self.chosen, len(self.findings) - 1))
        marks = {"problem": "[#ff5a4a]✖[/]", "warning": "[#ffcf5a]![/]", "note": "[#7fb7ff]·[/]"}
        for y, x in enumerate(self.findings[:f.height]):
            f.markup(0, y, marks[x.level])
            f.text(2, y, truncate(x.title, f.width - 2), "bold" if y == self.chosen else "")
        if self.findings:
            why = textwrap.wrap(self.findings[self.chosen].why, max(20, f.width - 2))
            for i, line in enumerate(why):
                f.text(2, len(self.findings) + 1 + i, line, "dim")
        key_hints(s, s.height - 1, [("↑↓", "what it could mean"), ("q", "quit")])


def main(argv: list[str] | None = None) -> Watch | None:
    ap = argparse.ArgumentParser(description="Watch a greenhouse's sensors on the network.")
    ap.add_argument("file", nargs="?", help="a capture file (without one, a pretend night)")
    ap.add_argument("--live", metavar="INTERFACE", help="capture on your own network")
    ap.add_argument("--save", metavar="FILE", help="write the pretend night to a file, and stop")
    args = ap.parse_args(argv)
    if args.save:
        write_pcap(args.save, [(p.t, p.data) for p in night()])
        Path(args.save).with_name("greenhouse.json").write_text(json.dumps(DESCRIPTION, indent=2, ensure_ascii=False), "utf-8")
        print(f"wrote {args.save} and greenhouse.json")
        return None
    if args.live:
        return Watch(Capturer(args.live, protocols=[GREENHOUSE]).start().summary)
    if args.file:
        with open(args.file, "rb") as f:
            waiting = list(packets(f))
    else:
        waiting = night()
    return Watch(Summarizer(protocols=[GREENHOUSE]), waiting)


if __name__ == "__main__":
    scene = main()
    if scene is not None:
        App(scene, title="The greenhouse").run()
