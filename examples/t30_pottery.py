"""Tutorial 30: a health check for your network. A pottery has a till, a kiln that's on the network and a box of files.
Once a week this looks round, and makes one list of jobs from all it finds, the most pressing first.

    python examples/t30_pottery.py                          # a pretend pottery
    python examples/t30_pottery.py --save ~/pottery.json    # the same as a file, and kiln.json beside it (or .html, a report)
    python examples/t30_pottery.py --live                   # your own network
    python examples/t30_pottery.py --live --since ~/home.json --save ~/home.json    # and what's new since last time

Keys: ↑↓ choose a job, r look round again, q quits.
"""
from __future__ import annotations

import argparse
import json
import textwrap
import time
from dataclasses import dataclass
from pathlib import Path

from hearthglyph.bench.checks import Checker, Visit, load_checks, read_checks
from hearthglyph.bench.checktry import PretendVisit
from hearthglyph.bench.portscan import Reply, scan_ports
from hearthglyph.bench.ports import PortResult
from hearthglyph.bench.scan import Host, Scan, discover, local_networks, outside, parse_targets
from hearthglyph.bench.scanfile import compare, load_scan, save_scan
from hearthglyph.bench.services import Certificate, Product, Service, identify
from hearthglyph.bench.weaknesses import load_weaknesses
from hearthglyph.term import App, Key, Rect, Scene, Surface, key_hints, panel
from hearthglyph.term.width import truncate

PORTS = "22,23,80,443,445,3389,6379,8080"
LEVELS = ("high", "medium", "low")

# A check of our own: the kiln has a page that says how hot it is, with buttons for anyone who finds it
KILN = {
    "name": "kiln-open",
    "title": "Anyone can work the kiln",
    "severity": "high",
    "service": "http",
    "asks": [{"name": "page", "get": "/status"}],
    "finds": [{"from": "page", "match": "Kiln at (\\d+) °C.*Set target", "say": "It's at $1 °C, and its page would change that for anyone"}],
    "why": "Anyone on the network could set it to 1300 °C, or turn it off with a week's work inside.",
    "fix": "Set a password on the kiln's own page, under Settings. If it has none, keep it on a network of its own.",
    "tries": [
        {"about": "no password", "facts": {"service": "http"}, "answers": {"/status": "Kiln at 1240 °C. Set target: 1260"}, "sees": "at 1240 °C"},
        {"about": "it asks for one", "facts": {"service": "http"}, "answers": {"/status": "HTTP/1.1 401 Unauthorized\n\nSign in"}, "sees": ""},
    ],
}


def our_checks() -> list:
    """The safe ones that come with hearthglyph, none of which signs in, and ours."""
    return [c for c in load_checks() if not c.guest] + read_checks(json.dumps({"checks": [KILN]}))


# ------------------------------------------------------------- looking round
def look_round(scan: Scan, ports: str = PORTS, dialler=None, ask=identify, visit=Visit) -> Scan:
    """Try the ports of every device in ``scan``, find out what's on the open ones, look the versions up and do the checks.
    The last three are who to ask: the real network, unless a pretend one is passed."""
    devices = scan_ports([h.address for h in scan.found], ports, dialler=dialler, identify=ask)
    published, checks = load_weaknesses(), our_checks()
    for device in devices.values():
        published.check(device.open)
    Checker(devices.values(), checks, visit=visit).run()
    scan.add_ports(devices, ports)
    scan.checks = [c.name for c in checks]
    return scan


def your_network(target: str = "") -> Scan:
    """Your own network, for real."""
    scan = discover(target or None)
    return look_round(scan) if scan.hosts else scan


# ------------------------------------------------------------- one list of jobs
@dataclass
class Job:
    level: str
    where: str
    what: str
    why: str
    fix: str
    new: bool = False


def jobs(scan: Scan, before: Scan | None = None) -> list[Job]:
    """What there is to do, the most pressing first. ``before`` is an earlier scan, to say what's new since."""
    changes = compare(before, scan).new if before is not None else []
    new = {(c.address, c.port, c.kind) for c in changes}
    out = []
    for h in scan.found:
        name = h.name or h.address
        if (h.address, 0, "device") in new:
            out.append(Job("low", name, "A device that wasn't here before", "It may be a guest's phone. It may be something nobody remembers.",
                           "Find out whose it is. If nobody knows, change the Wi-Fi password.", True))
        for r in h.checked.open if h.checked is not None else ():
            where = f"{name} port {r.port}"
            fresh = (h.address, r.port, "port") in new or (h.address, 0, "device") in new
            for f in r.checks or ():
                out.append(Job(f.severity, where, f"{f.title}. {f.text}", f.why, f.fix, fresh or (h.address, r.port, "check") in new))
            for report in r.weak or ():
                if report.found:
                    worst = max((w.score or 0 for w in report.likely), default=0)
                    level = "high" if any(w.exploited for w in report.likely) else "medium" if worst >= 7 else "low"
                    out.append(Job(level, where, f"{report.product.text}: {report.text}", "Attackers read the same lists.", report.advice,
                                   fresh or (h.address, r.port, "weakness") in new))
    return sorted(out, key=lambda j: (LEVELS.index(j.level), not j.new))


# ------------------------------------------------------------- a pretend pottery
SHELF = {22: Service("ssh", [Product("OpenSSH", "7.4", cpe="openbsd:openssh")]),
         443: Service("https", title="Shelf", certificate=Certificate("shelf", "shelf", days_left=-12, tls="TLSv1.3"))}
LAST_WEEK = {
    ("192.168.1.1", "router"): {80: Service("http", title="Router")},
    ("192.168.1.8", "kiln"): {80: Service("http", title="Kiln")},
    ("192.168.1.9", "shelf"): SHELF,
}
THIS_WEEK = {
    **LAST_WEEK,
    ("192.168.1.9", "shelf"): {**SHELF, 6379: Service("redis")},                      # somebody has been trying things out
    ("192.168.1.23", ""): {23: Service("telnet", said="login:")},                     # and what's this?
}
ANSWERS = {("192.168.1.8", 80): KILN["tries"][0]["answers"], ("192.168.1.9", 6379): {"PING": "+PONG"}}
MONDAY = 1798448400.0


class PretendDialler:
    """What the port scan asks through. Everything's there and answers at once: open if it's in ``things``, else refused."""

    def __init__(self, things: dict[str, dict[int, Service]]) -> None:
        self.things, self.replies = things, []

    @property
    def waiting(self) -> int:
        return len(self.replies)

    def dial(self, address: str, port: int, proto: str = "tcp") -> bool:
        self.replies.append(Reply(address, PortResult(port, "open" if port in self.things[address] else "closed", 1.0)))
        return True

    def listen(self, wait: float) -> list[Reply]:
        heard, self.replies = self.replies, []
        return heard

    def close(self) -> None:
        pass


def pottery(week: dict = THIS_WEEK, when: float = MONDAY) -> Scan:
    """A look round the pottery, which isn't there. Nothing is sent anywhere."""
    hosts = {address: Host(address, how={"ping"}, named={"dns": name} if name else {}) for address, name in week}
    things = {address: services for (address, _), services in week.items()}

    def visit(address: str, result: PortResult, timeout: float, turn) -> PretendVisit:
        pretend = PretendVisit(result.port, answers=ANSWERS.get((address, result.port)))
        pretend.result = result                                                      # what the scan found there
        return pretend
    scan = Scan(asked=254, started=when, hosts=hosts, finished=True, targets="192.168.1.1-192.168.1.254")
    return look_round(scan, dialler=PretendDialler(things), ask=lambda address, port, turn: things[address][port], visit=visit)


# ------------------------------------------------------------- the screen
class Rounds(Scene):
    """The list of jobs. ``look`` does the looking, on another thread, and gives a scan and the one before it (or None)."""

    def __init__(self, look) -> None:
        self.look = look
        self.scan: Scan | None = None
        self.before: Scan | None = None
        self.jobs: list[Job] = []
        self.chosen, self.busy, self.problem = 0, False, ""

    def on_enter(self) -> None:
        self.go()

    def go(self) -> None:
        if not self.busy:
            self.busy, self.problem = True, ""
            self.app.run_in_thread(self.look, on_done=self.done, on_error=self.failed)

    def done(self, found) -> None:
        self.scan, self.before = found
        self.jobs, self.busy, self.chosen = jobs(self.scan, self.before), False, 0

    def failed(self, error: BaseException) -> None:
        self.busy, self.problem = False, str(error)

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("up", "down"):
            self.chosen = max(0, min(self.chosen + (1 if ev == "down" else -1), len(self.jobs) - 1))
        elif ev == "r":
            self.go()
        elif ev in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        if self.problem or self.scan is None:
            s.text(1, 0, self.problem or "Looking round…")
        else:
            day = time.strftime("%d %B", time.gmtime(self.scan.started))
            since = f", {sum(j.new for j in self.jobs)} new since {time.strftime('%d %B', time.gmtime(self.before.started))}" if self.before else ""
            s.markup(1, 0, f"[b]{day}[/]  {len(self.scan.found)} devices, {len(self.jobs)} jobs{since}{'  [dim]looking again…[/]' if self.busy else ''}")
        tall = max(4, s.height - 11)
        b = panel(s, Rect(0, 1, s.width, tall), "To do")
        marks = {"high": "[#ff5a4a]✖[/]", "medium": "[#ffcf5a]![/]", "low": "[#7fb7ff]·[/]"}
        first = max(0, self.chosen - b.height + 1)
        for y, j in enumerate(self.jobs[first:first + b.height]):
            b.markup(0, y, marks[j.level] + ("  [#7ccf6b]new[/]" if j.new else ""))
            b.text(7, y, truncate(f"{j.where:<20} {j.what}", b.width - 7), "bold" if first + y == self.chosen else "")
        d = panel(s, Rect(0, 1 + tall, s.width, s.height - tall - 2), "What to do about it")
        if self.jobs:
            j, y = self.jobs[self.chosen], 0
            for text, style in ((j.what, "bold"), (j.why, "dim"), (j.fix, "")):
                for line in textwrap.wrap(text, max(20, d.width)):
                    d.text(0, y, line, style)
                    y += 1
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("r", "look again"), ("q", "quit")])


def main(argv: list[str] | None = None) -> Rounds | None:
    ap = argparse.ArgumentParser(description="Look round a network, and make a list of what to put right.")
    ap.add_argument("--live", metavar="NETWORK", nargs="?", const="", help="your own network, such as 192.168.1.0/24 (without one, the one you're on)")
    ap.add_argument("--since", metavar="FILE", help="an earlier scan, to say what's new")
    ap.add_argument("--save", metavar="FILE", help="write the scan (.json, .html or .csv), print the jobs, and stop")
    args = ap.parse_args(argv)
    if args.live is not None:
        target = args.live or next((n.target for n in local_networks()), "")
        if not target:
            ap.error("this computer doesn't seem to be on a network: say which, like --live 192.168.1.0/24")
        if outside(parse_targets([target])):
            ap.error("that isn't a private network, and this is only for your own")

    def look() -> tuple[Scan, Scan | None]:
        before = load_scan(args.since) if args.since else None
        if args.live is not None:
            return your_network(target), before
        return pottery(), before or pottery(LAST_WEEK, MONDAY - 7 * 86400)
    if not args.save:
        return Rounds(look)
    scan, before = look()
    path = save_scan(scan, Path(args.save).expanduser(), compare(before, scan) if before is not None else None)
    if args.live is None:
        path.with_name("kiln.json").write_text(json.dumps({"checks": [KILN]}, indent=2, ensure_ascii=False), "utf-8")
    for j in jobs(scan, before):
        print(f"{j.level:<7}{'new  ' if j.new else '     '}{j.where}: {j.what}")
    print(f"wrote {path}")
    return None


if __name__ == "__main__":
    scene = main()
    if scene is not None:
        App(scene, title="The pottery's rounds").run()
