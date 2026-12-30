"""Tutorial 31: firewall rules for a small shop. A bakery has a till, an office Mac and a box of files, and guests on its Wi-Fi.
This writes each computer's rules from one description, shows who can reach what, and learns from what was stopped last night.

    python examples/t31_bakery.py                       # who can reach what, and what was stopped
    python examples/t31_bakery.py --save ~/bakery       # a rule file for each computer, tried first
    python examples/t31_bakery.py --log pfirewall.log   # what was stopped, from a log of your own

Keys: ↑↓ choose what was stopped, a let it in from now on, u take the last one back, q quits. No firewall is changed.
"""
from __future__ import annotations

import argparse
import ipaddress
from dataclasses import dataclass, field
from pathlib import Path

from hearthglyph.bench.allowed import Connection, Here, decide
from hearthglyph.bench.firewall import FirewallError
from hearthglyph.bench.fwlog import LogEntry, Together, parse_log, read_log, suggest, together
from hearthglyph.bench.rulefile import parse_rules, translate
from hearthglyph.bench.ruletry import Tried, try_rules
from hearthglyph.term import App, Key, Rect, Scene, Surface, key_hints, panel
from hearthglyph.term.width import truncate, wrap

SHOP = ipaddress.ip_network("192.168.1.0/24")


# ------------------------------------------------------------- the bakery
@dataclass
class Computer:
    address: str
    system: str                                                      # windows, mac or linux
    offers: dict[str, tuple[int, tuple[str, ...]]] = field(default_factory=dict)      # a port, and who it's for


COMPUTERS = {
    "till": Computer("192.168.1.11", "windows"),
    "office": Computer("192.168.1.12", "mac", {"screen": (5900, ("till",))}),
    "box": Computer("192.168.1.10", "linux", {"files": (445, ("till", "office")), "recipes": (8000, ("shop",)), "sign in": (22, ("office",))}),
}
OTHERS = {"oven": "192.168.1.30", "a guest": "192.168.50.23", "the internet": "203.0.113.9"}
EVERYONE = {**{name: c.address for name, c in COMPUTERS.items()}, **OTHERS}
NEVER = ("a guest", "the internet")                                  # whatever else changes, not these


def rules_for(name: str, more: tuple[str, ...] = ()) -> str:
    """A computer's rule file: what it offers, to whom, and what must be so. ``more`` holds rules learnt since."""
    me = COMPUTERS[name]
    out = [f"# The bakery's {name}", "default in block log", "default out allow", "", "allow in ping from local"]
    for what, (port, friends) in me.offers.items():
        who = "local" if "shop" in friends else ", ".join(EVERYONE[f] for f in friends)
        out.append(f'allow in tcp {port} from {who} as "{what}"')
    out += [*more, "", "# What must be so, whatever is added", f"# try on {SHOP}"]
    for what, (port, friends) in me.offers.items():
        out += [f"# try in tcp {port} from {EVERYONE[f]}: allow" for f in friends if f != "shop"]
        out += [f"# try in tcp {port} from {EVERYONE[f]}: block" for f in NEVER]
    out += [f"# try in ping from {EVERYONE['a guest']}: block"]
    return "\n".join(out) + "\n"


def broken(name: str, text: str) -> list[Tried]:
    """What must be so, and isn't, with these rules."""
    return [t for t in try_rules(text, systems=[COMPUTERS[name].system]) if t.right is False]


def reach(rules: dict[str, str]) -> dict[tuple[str, str, str], tuple[bool, str]]:
    """Who can reach what: for each visitor, computer and thing it offers, yes or no, and the rule that decides."""
    out = {}
    for name, me in COMPUTERS.items():
        wall = parse_rules(rules[name]).firewall(me.system)
        for what, (port, _) in me.offers.items():
            for who, address in EVERYONE.items():
                if who != name:
                    answer = decide(wall, Connection("in", "tcp", port, address, me.address), Here((SHOP,)))
                    rule = answer.ways[0].rule
                    out[who, name, what] = (answer.verdict == "allow", "no rule names it" if rule is None else rule.name or rule.raw)
    return out


# ------------------------------------------------------------- last night
def last_night() -> list[LogEntry]:
    """What the box's firewall wrote down, made up here: its kernel's own words, as Linux has them."""
    line = ("2026-12-30T{0:02}:{1:02}:07+0000 box kernel: hearthglyph block [no rule names it] IN=eth0 OUT= MAC= SRC={2} DST=192.168.1.10 LEN=60 TTL=64 "
            "PROTO=TCP SPT={3} DPT={4} WINDOW=64240 SYN URGP=0")
    lines = [line.format(1 + i // 30, 2 * (i % 30), EVERYONE["a guest"], 40000 + i, 445 if i % 3 else 22) for i in range(42)]
    lines += [line.format(4 + i, 0, EVERYONE["oven"], 50000 + i, 445) for i in range(4)]
    return parse_log("\n".join(lines))


# ------------------------------------------------------------- the screen
class Bakery(Scene):
    """Who can reach what, and what was stopped. Rules are only added if everything that must be so still is."""

    def __init__(self, entries: list[LogEntry]) -> None:
        self.stopped: list[Together] = together(x for x in entries if x.verdict != "allow")
        self.learnt: list[str] = []
        self.chosen, self.said = 0, ""
        self.work_out()

    def work_out(self) -> None:
        self.rules = {name: rules_for(name, tuple(self.learnt) if name == "box" else ()) for name in COMPUTERS}
        self.reach = reach(self.rules)

    def let_in(self) -> None:
        """Add the line that lets in what's chosen, unless it breaks something that must be so."""
        line = suggest(self.stopped[self.chosen].last) if self.stopped else ""
        if not line or line in self.learnt:
            self.said = "there's nothing to add for that one"
            return
        wrong = broken("box", rules_for("box", (*self.learnt, line)))
        if wrong:
            self.said = f"No. This has to stay so: {wrong[0].trying.words}: {wrong[0].trying.expected}"
            return
        self.learnt.append(line)
        self.said = f"Added: {line}"
        self.work_out()

    def take_back(self) -> None:
        if self.learnt:
            self.said = f"Taken back: {self.learnt.pop()}"
            self.work_out()

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("up", "down"):
            self.chosen, self.said = max(0, min(self.chosen + (1 if ev == "down" else -1), len(self.stopped) - 1)), ""
        elif ev == "a":
            self.let_in()
        elif ev == "u":
            self.take_back()
        elif ev in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        offers = [(name, what) for name, me in COMPUTERS.items() for what in me.offers]
        t = panel(s, Rect(0, 0, s.width, len(EVERYONE) + 4), "Who can reach what")
        for i, (name, what) in enumerate(offers):
            t.text(16 + 15 * i, 0, f"{name}'s", "dim")
            t.text(16 + 15 * i, 1, what, "bold")
        for y, who in enumerate(EVERYONE, 2):
            t.text(0, y, who)
            for i, (name, what) in enumerate(offers):
                yes = self.reach.get((who, name, what), (None, ""))[0]
                t.markup(16 + 15 * i, y, {True: "[#7ccf6b]✔ yes[/]", False: "[#8a8078]· no[/]", None: "[dim]itself[/]"}[yes])
        top = len(EVERYONE) + 4
        b = panel(s, Rect(0, top, s.width, max(3, s.height - top - 7)), "Stopped at the box last night")
        for y, x in enumerate(self.stopped[:b.height]):
            who = next((n for n, a in EVERYONE.items() if a == x.last.source), "somebody")
            b.text(0, y, truncate(f"{'▸' if y == self.chosen else ' '} {x.count:>3}×  {who:<13} {x.last.text}", b.width), "bold" if y == self.chosen else "")
        d = panel(s, Rect(0, s.height - 7, s.width, 6), "What to do about it")
        line = suggest(self.stopped[self.chosen].last) if self.stopped else ""
        told = [f"To let it in, the box's rules would say:  {line}"] if line else ["Nothing."]
        for y, text in enumerate([*told, *wrap(self.said, max(10, d.width))][:d.height]):
            d.text(0, y, truncate(text, d.width), "bold" if y >= len(told) else "")
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("a", "let it in"), ("u", "take it back"), ("q", "quit")])


def save(folder: Path) -> None:
    """Write each computer's rules, but none of them if one doesn't do what it must."""
    rules = {name: rules_for(name) for name in COMPUTERS}
    for name, text in rules.items():
        left_out = translate(parse_rules(text), COMPUTERS[name].system, [SHOP]).left_out
        if broken(name, text) or left_out:
            raise SystemExit(f"{name}'s rules don't do what they must, so nothing was written")
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in rules.items():
        (folder / f"{name}.rules").write_text(text, encoding="utf-8")
        print(f"wrote {folder / f'{name}.rules'}, for {COMPUTERS[name].system}")


def main(argv: list[str] | None = None) -> Bakery | None:
    ap = argparse.ArgumentParser(description="A small shop's firewall rules, and who they let in.")
    ap.add_argument("--save", metavar="FOLDER", help="write a rule file for each computer, and stop")
    ap.add_argument("--log", metavar="FILE", help="a firewall's log to learn from (without one, a night that's made up)")
    args = ap.parse_args(argv)
    if args.save:
        save(Path(args.save).expanduser())
        return None
    try:
        return Bakery(read_log(Path(args.log).expanduser()) if args.log else last_night())
    except FirewallError as e:
        raise SystemExit(e.message) from None


if __name__ == "__main__":
    scene = main()
    if scene is not None:
        App(scene, title="The bakery's firewall").run()
