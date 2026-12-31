"""Tutorial 32: what happened last night. A small library has a door that takes cards, a catalogue on the web, and the server it runs on.
Each writes a log of its own. This reads all three into the same fields, asks them questions, and follows an answer through every log.

    python examples/t32_library.py                      # last night, made up
    python examples/t32_library.py --write ~/library    # its logs and the door's format, to use with hearthglyph logs
    python examples/t32_library.py ~/library            # logs of your own: files, or folders of them

Keys: ←→ choose a question, ↑↓ an answer, and below is all that the same address or card did. q quits. The logs are only read.
"""
from __future__ import annotations

import argparse
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from hearthglyph.bench.logformat import parse_format
from hearthglyph.bench.logs import Event, LogError, one_line
from hearthglyph.bench.logsearch import narrowed
from hearthglyph.bench.logstore import LogStore
from hearthglyph.term import App, Key, Rect, Scene, Surface, key_hints, panel
from hearthglyph.term.width import truncate

DOOR = """\
# The library's door
format library-door
for door*.log
host door
line {time:%Y-%m-%d %H:%M:%S} | card {card} | {answer}
message card {card}: {answer}
what came-in when answer = "let in"
what went-out when answer = "went out"
what card-refused when answer = refused
level warn when answer = refused

try 2026-12-29 08:41:10 | card 1043 | let in
sees what = came-in and card = 1043
try 2026-12-29 22:47:31 | card 3310 | refused
sees what = card-refused and level = warn
try -- the door was started --
sees nothing
"""
CARDS = {"1043": "Ines", "1077": "Tomas", "2001": "the cleaner"}
HALF_AN_HOUR = 1800


# ------------------------------------------------------------- the questions
@dataclass
class Question:
    words: str
    where: str                                                       # a filter, as hearthglyph logs takes it
    by: tuple[str, ...]                                              # what to count the answers by


@dataclass
class Answer:
    count: int
    words: str
    follow: tuple[str, str] | None = None                            # the field and value that finds the rest of what they did
    when: list[datetime] = field(default_factory=list)


QUESTIONS = [
    Question("Who signed in?", "what = sign-in", ("user", "address")),
    Question("Who couldn't sign in?", "what = sign-in-failed", ("address",)),
    Question("Whose card was refused?", "what = card-refused", ("card",)),
    Question("What did the catalogue refuse?", "status >= 400", ("address", "status")),
]
NOBODY_HERE = "Who signed in while nobody was here?"                 # no filter can ask this one


def ask(store: LogStore, q: Question) -> list[Answer]:
    """A question's answers, the commonest first."""
    if any(name not in store.names for name in ("card", "status") if name in q.where or name in q.by):
        return []                                                    # none of these logs has such a field
    out = []
    for values, n in store.count_by(q.by, q.where).most_common():
        said = [(name, str(v)) for name, v in zip(q.by, values) if v is not None]
        words = "  ".join(CARDS.get(v, f"card {v}, which isn't ours") if name == "card" else v for name, v in said)
        out.append(Answer(n, words, next((x for x in said if x[0] in ("address", "card")), None)))
    return out


def while_empty(store: LogStore) -> list[Answer]:
    """Each sign-in when everybody who'd come in had gone, with how often that address had failed before it."""
    inside: set[str] = set()
    out: list[Answer] = []
    seen_the_door = False
    for e in store.events(where="what = came-in or what = went-out or what = sign-in"):
        if e.what == "sign-in":
            if seen_the_door and not inside:
                failed = store.count(narrowed("what = sign-in-failed", [("address", e.address)]), until=e.when) if e.address else 0
                how = f"by {e.more['method']}" if "method" in e.more else ""
                words = f"{e.when:%H:%M}  {e.user:<9}{e.address:<16}{how:<14}" + (f"after failing {failed} times" if failed else "")
                out.append(Answer(1, words.rstrip(), ("address", e.address) if e.address else None, [e.when]))
            continue
        seen_the_door = True
        (inside.add if e.what == "came-in" else inside.discard)(str(e.more.get("card")))
    return out


# ------------------------------------------------------------- last night
def last_night() -> dict[str, str]:
    """The three logs, made up here. Each writes the time in its own way, but it's always this computer's own time."""
    begin = datetime(2026, 12, 29)

    def at(text: str, day: int = 0) -> datetime:
        h, m, s = map(int, text.split(":"))
        return begin + timedelta(days=day, hours=h, minutes=m, seconds=s)
    door = [(at("08:41:10"), "1043", "let in"), (at("08:55:42"), "1077", "let in"), (at("17:32:05"), "1077", "went out"), (at("18:06:51"), "1043", "went out"),
            (at("19:01:20"), "2001", "refused"), (at("19:01:26"), "2001", "let in"), (at("20:15:09"), "2001", "went out"),
            *((at("22:47:31") + timedelta(seconds=4 * i), "3310", "refused") for i in range(3)), (at("08:38:47", 1), "1043", "let in")]

    key, stranger = "ED25519 SHA256:made+up", "203.0.113.50"
    signed = [(at("09:12:30"), f"Accepted publickey for ines from 192.168.4.12 port 50122 ssh2: {key}"),
              (at("21:20:14"), f"Accepted publickey for ines from 198.51.100.24 port 50817 ssh2: {key}"),
              *((at("01:36:02", 1) + timedelta(seconds=17 * i), f"Failed password for {'invalid user ' * (i % 3 == 1)}{('root', 'admin', 'returns')[i % 3]} from {stranger} port {41000 + i} ssh2")
                for i in range(194)),
              (at("02:31:17", 1), f"Accepted password for returns from {stranger} port 41194 ssh2"),
              (at("03:00:01", 1), f"Accepted publickey for backup from 192.168.4.20 port 39004 ssh2: {key}")]

    asked = [(at("09:05:00") + timedelta(minutes=11 * i, seconds=7 * i % 60), f"192.0.2.{20 + i * 7 % 23}", ("/", "/search?q=lighthouses", "/book/7120", "/hours")[i % 4], 200) for i in range(74)]
    asked += [(at("23:10:00") + timedelta(seconds=2 * i), "192.0.2.77", path, 404) for i, path in enumerate(("/wp-login.php", "/.env", "/backup.zip", "/phpmyadmin/"))]
    asked += [(at("02:33:40", 1), stranger, "/admin/", 200), (at("02:34:12", 1), stranger, "/admin/members", 200), (at("02:34:55", 1), stranger, "/admin/members.csv", 200)]
    asked.sort()
    return {
        "door.log": "-- the door was started --\n" + "".join(f"{t:%Y-%m-%d %H:%M:%S} | card {card} | {answer}\n" for t, card, answer in door),
        "auth.log": "".join(f"{t:%Y-%m-%dT%H:%M:%S} server sshd[{700 + i}]: {text}\n" for i, (t, text) in enumerate(signed)),
        "access.log": "".join(f'{who} - - [{t.astimezone():%d/%b/%Y:%H:%M:%S %z}] "GET {path} HTTP/1.1" {status} {184_220 if path.endswith("csv") else 2_310} "-" "-"\n'
                              for t, who, path, status in asked),
    }


def write(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in {**last_night(), "door.logformat": DOOR}.items():
        (folder / name).write_text(text, encoding="utf-8")


# ------------------------------------------------------------- the screen
class Library(Scene):
    """The questions with when each was, the answers to one of them, and everything that one answer's address or card did."""

    def __init__(self, store: LogStore, room: tempfile.TemporaryDirectory) -> None:
        self.store, self.room = store, room
        self.answers = [*((q.words, ask(store, q)) for q in QUESTIONS), (NOBODY_HERE, while_empty(store))]
        self.slots = [t for t, _ in store.over_time(step=HALF_AN_HOUR).bars][-48:]
        self.charts = [dict(store.over_time(q.where, step=HALF_AN_HOUR).bars) if found else {} for q, (_, found) in zip(QUESTIONS, self.answers)]
        self.charts.append({t: 1 for t in self.slots for a in self.answers[-1][1] for w in a.when if t <= w < t + timedelta(seconds=HALF_AN_HOUR)})
        self.question = self.answer = 0
        self.look()

    def look(self) -> None:
        """Find everything that the chosen answer's address or card did, in every log."""
        found = self.answers[self.question][1]
        self.follow = found[self.answer].follow if found else None
        self.did: list[Event] = list(self.store.events(where=narrowed("", [self.follow]))) if self.follow else []

    def close(self) -> None:
        """Close the store, and then its folder can go."""
        self.store.close()
        self.room.cleanup()

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("left", "right"):
            self.question, self.answer = (self.question + (1 if ev == "right" else -1)) % len(self.answers), 0
        elif ev in ("up", "down"):
            self.answer = max(0, min(self.answer + (1 if ev == "down" else -1), len(self.answers[self.question][1]) - 1))
        elif ev in ("q", "escape"):
            self.app.quit()
            return True
        else:
            return False
        self.look()
        return True

    def draw(self, s: Surface) -> None:
        top = panel(s, Rect(0, 0, s.width, len(self.answers) + 3), "Last night")
        chart = max(0, min(len(self.slots), top.width - 46))
        for y, ((words, found), bars) in enumerate(zip(self.answers, self.charts)):
            here = y == self.question
            top.text(0, y, truncate(f"{'▸' if here else ' '} {words:<37} {sum(a.count for a in found):>4}", top.width), "bold" if here else "")
            most = max(bars.values(), default=0)
            for x, t in enumerate(self.slots[-chart:] if chart else []):
                n = bars.get(t, 0)
                top.text(46 + x, y, "▁▂▃▄▅▆▇█"[-(-7 * n // most)] if n else "·", "#ffb454" if n else "dim")
        for x in range(0, chart - 4, 12):
            top.text(46 + x, len(self.answers), f"{self.slots[-chart:][x]:%H:%M}", "dim")

        words, found = self.answers[self.question]
        a = panel(s, Rect(0, top.height + 2, s.width, 7), words)
        first = max(0, self.answer - a.height + 1)
        for y, x in enumerate(found[first:first + a.height], first):
            a.text(0, y - first, truncate(f"{'▸' if y == self.answer else ' '} {x.count:>4}×  {x.words}", a.width), "bold" if y == self.answer else "")
        if not found:
            a.text(0, 0, "Nobody, and nothing.", "dim")

        under = top.height + 9
        b = panel(s, Rect(0, under, s.width, max(3, s.height - under - 1)), f"All that {' '.join(self.follow)} did, in every log" if self.follow else "What else they did")
        shown = self.did if len(self.did) <= b.height else self.did[-max(0, b.height - 1):]
        if len(shown) < len(self.did):
            b.text(0, 0, f"{len(self.did) - len(shown)} before these", "dim")
        for y, e in enumerate(shown, int(len(shown) < len(self.did))):
            b.text(0, y, truncate(f"{e.when:%H:%M:%S}  {e.host or 'website':<8} {e.what or '-':<15} {one_line(e.message)}" if e.when else one_line(e.message), b.width))
        key_hints(s, s.height - 1, [("←→", "question"), ("↑↓", "answer"), ("q", "quit")])


def main(argv: list[str] | None = None) -> Library | None:
    ap = argparse.ArgumentParser(description="Three logs, read into the same fields and asked the same questions.")
    ap.add_argument("logs", nargs="*", metavar="LOG", help="logs of your own, or folders of them (without any, a night that's made up)")
    ap.add_argument("--write", metavar="FOLDER", help="write the made-up logs there, with the door's format, and stop")
    args = ap.parse_args(argv)
    if args.write:
        write(Path(args.write).expanduser())
        print(f"wrote door.log, auth.log, access.log and door.logformat in {args.write}")
        return None
    room = tempfile.TemporaryDirectory(prefix="library-", ignore_cleanup_errors=True)
    if not args.logs:
        write(Path(room.name))
    store = LogStore(Path(room.name) / "night.db")
    try:
        store.add_logs([Path(x).expanduser() for x in args.logs] or [Path(room.name) / x for x in last_night()], formats=[parse_format(DOOR)])
        if not len(store):
            raise LogError("there's nothing in those logs")
        return Library(store, room)
    except LogError as e:
        store.close()
        room.cleanup()
        raise SystemExit(e.message) from None


if __name__ == "__main__":
    scene = main()
    if scene is not None:
        try:
            App(scene, title="The library, last night").run()
        finally:
            scene.close()
