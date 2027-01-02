"""Tutorial 33: somebody is up. A small museum's alarm panel writes down who turns it on and off, which cabinet is opened, and who signs in to its web page.
This watches it through one night with rules, its own and hearthglyph's, stops when one goes off, and gathers what belongs together in a case.

    python examples/t33_museum.py                      # a night that's made up
    python examples/t33_museum.py --try                # the rules, tried on an ordinary week first
    python examples/t33_museum.py --write ~/museum     # its logs and rules, to use with hearthglyph detect

Keys: space goes on, ↑↓ choose an alert, n says it's normal here, c puts it in the case, s saves the case. q quits. Nothing is ever done about an alert but by you.
"""
from __future__ import annotations

import argparse
import json
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from hearthglyph.bench.alerts import Watcher
from hearthglyph.bench.cases import Cases, save_case
from hearthglyph.bench.logs import Event, one_line, read_logs
from hearthglyph.bench.logsearch import narrowed
from hearthglyph.bench.logstore import Alert, LogStore
from hearthglyph.bench.respond import load_responses, parse_responses, respond
from hearthglyph.bench.risk import risk_scores
from hearthglyph.bench.rulesets import load_rules
from hearthglyph.bench.sigma import parse_rules
from hearthglyph.bench.tryrule import try_rules
from hearthglyph.term import App, Key, Rect, Scene, Surface, ask_text, key_hints, panel
from hearthglyph.term.width import truncate, wrap

DRAFT = """\
title: A cabinet opened with the alarm on
description: The cabinets are opened by day, when the alarm is off.
logsource:
  product: hearthglyph
detection:
  opened:
    what: cabinet-opened
    alarm: 'on'
  condition: opened
level: high
"""
RULES = DRAFT.replace("  condition: opened\n", """\
  round:                        # Olek reads the damp in cabinet 4 every night
    user: olek
    cabinet: 4
  condition: opened and not round
""") + """\
---
title: The alarm turned off over the web
name: off_by_web
logsource:
  product: hearthglyph
detection:
  off:
    what: alarm-off
    by: web
  condition: off
level: medium
---
title: A cabinet opened
name: opened
logsource:
  product: hearthglyph
detection:
  opened:
    what: cabinet-opened
  condition: opened
level: informational
---
title: Alarm turned off over the web, then a cabinet opened
description: Nobody here turns the alarm off over the web. Whoever did wanted what's in that cabinet.
correlation:
  type: temporal_ordered
  rules: [off_by_web, opened]
  group-by: [host]
  timespan: 30m
level: critical
"""
WHAT_TO_DO = """\
title: A cabinet was opened
for: [A cabinet opened with the alarm on, "Alarm turned off over the web, then a cabinet opened"]
check:
  - Ring the guard, and ask where they are
  - text: See what else the panel wrote down
    look: {host: panel}
do:
  - Don't go in alone. If nobody of yours is there, ring the police
  - Keep the cameras' recordings of tonight
"""
LEVELS = {"critical": "#ff5f5f", "high": "#ff8f5f", "medium": "#ffd75f"}


# ------------------------------------------------------------- what the panel writes
def line(when: datetime, what: str, message: str, **more: object) -> dict[str, object]:
    return {"time": when.astimezone().isoformat(), "host": "panel", "program": "alarm", "what": what, "message": message, **more}


def a_day(day: datetime, extra: list[dict[str, object]] | None = None) -> list[dict[str, object]]:
    """An ordinary day: Marta turns the alarm off in the morning and on at night, a cabinet is opened for cleaning, and Olek makes his round."""
    def at(h: int, m: int) -> datetime:
        return day + timedelta(hours=h, minutes=m)
    some = [line(at(8, 2), "alarm-off", "turned off at the door by marta", user="marta", by="door"), line(at(8, 20), "cabinet-opened", "cabinet 2 opened by marta", user="marta", cabinet=2, alarm="off"),
            line(at(18, 31), "alarm-on", "turned on at the door by marta", user="marta", by="door"), line(at(22, 0), "cabinet-opened", "cabinet 4 opened by olek", user="olek", cabinet=4, alarm="on")]
    return sorted(some + (extra or []), key=lambda x: str(x["time"]))


TONIGHT = datetime(2026, 12, 29)


def ordinary_week() -> list[dict[str, object]]:
    return [x for n in range(7, 0, -1) for x in a_day(TONIGHT - timedelta(days=n))]


def tonight() -> list[dict[str, object]]:
    """The same, and then what nobody expected."""
    def at(h: int, m: int, s: int = 0) -> datetime:
        return TONIGHT + timedelta(hours=h, minutes=m, seconds=s)
    stranger = "203.0.113.50"
    extra = [line(at(22, 4), "cabinet-opened", "cabinet 5 opened by olek", user="olek", cabinet=5, alarm="on")]
    extra += [line(at(24, 40, 11 * n), "sign-in-failed", "wrong password for installer", user="installer", address=stranger) for n in range(38)]
    extra += [line(at(24, 47, 9), "sign-in", "installer signed in to the web page", user="installer", address=stranger),
              line(at(25, 12), "alarm-off", "turned off on the web page by installer", user="installer", address=stranger, by="web"),
              line(at(25, 21), "cabinet-opened", "cabinet 7 opened", cabinet=7, alarm="off"),
              line(at(25, 29), "alarm-on", "turned on on the web page by installer", user="installer", address=stranger, by="web")]
    return a_day(TONIGHT, extra)


def write(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, some in (("week.jsonl", ordinary_week()), ("tonight.jsonl", tonight())):
        (folder / name).write_text("".join(json.dumps(x) + "\n" for x in some), encoding="utf-8")
    (folder / "museum.yml").write_text(RULES, encoding="utf-8")
    (folder / "what-to-do.yml").write_text(WHAT_TO_DO, encoding="utf-8")


def try_them(week: Path) -> list[str]:
    """What the draft and the finished rules would have found in an ordinary week."""
    events = read_logs([week]).events
    out = []
    for name, text in (("the draft", DRAFT), ("the rules", RULES)):
        for x in try_rules(parse_rules(text)[0], events).tried:
            out += [f"{name}: {x.rule.title}", f"    {x.said}", *(f"    ▲ {w}" for w in x.warnings)]
    return out


# ------------------------------------------------------------- the screen
class Museum(Scene):
    """The night as it goes by, the alerts, and what to do about the chosen one."""
    animated = True

    def __init__(self, room: tempfile.TemporaryDirectory) -> None:
        self.room, folder = room, Path(room.name)
        write(folder)
        self.coming = read_logs([folder / "tonight.jsonl"]).events
        self.store = LogStore(folder / "night.db")
        self.watcher = Watcher(self.store, [*load_rules(["own"]).rules, *parse_rules(RULES)[0]])
        self.what_to_do = [*parse_responses(WHAT_TO_DO), *load_responses()[0]]
        self.cases = Cases(self.store)
        self.case = 0
        self.now = self.coming[0].when or datetime.now().astimezone()
        self.passed: list[Event] = []
        self.alerts: list[Alert] = []
        self.at = 0
        self.waiting = False
        self.said = ""

    def close(self) -> None:
        self.store.close()
        self.room.cleanup()

    # -------------------------------------------------------- the night goes by
    def update(self, dt: float) -> None:
        if not self.waiting and self.coming:
            self.go_on(timedelta(minutes=150 * dt))

    def go_on(self, time: timedelta) -> None:
        """Let some time go by: what's written in it is stored, and the rules look at it. A new alert stops the clock."""
        end = self.now + time
        while self.coming and not self.waiting and self.coming[0].when <= end:
            e = self.coming.pop(0)
            self.now = e.when
            self.passed.append(e)
            self.store.add([e])
            new, _ = self.watcher.step()
            self.look_again(new[-1].number if new else 0)
            if new:
                self.waiting = True
                self.said = f"{new[-1].level}: {new[-1].rule}"
        if not self.waiting:
            self.now = end if self.coming else self.now

    def look_again(self, number: int = 0) -> None:
        """Read the alerts again, and choose one by its number."""
        number = number or (self.alerts[self.at].number if self.alerts else 0)
        self.alerts = sorted(self.store.alerts(), key=lambda a: a.number)
        self.at = next((n for n, a in enumerate(self.alerts) if a.number == number), max(0, len(self.alerts) - 1))

    # -------------------------------------------------------- what you decide
    def normal(self, alert: Alert) -> None:
        """This is normal here: whoever it was may open that cabinet, and only that one."""
        e = self.store.alert_events(alert.number)[-1]
        where = narrowed("", [(k, v) for k, v in (("user", e.user), ("cabinet", e.more.get("cabinet")), ("address", e.address)) if v])
        self.store.add_normal(alert, where, because="asked, and it was all right")
        self.said = f"normal from now on: {where}"
        self.look_again()

    def put_in_case(self, alert: Alert) -> None:
        if not self.case:
            self.case = self.cases.new("The night of the 29th", alerts=[alert]).number
        else:
            self.cases.add(self.case, alerts=[alert])
        self.said = f"it's in case {self.case}"

    def save(self) -> None:
        if not self.case:
            self.said = "nothing is in a case yet: c puts the chosen alert in one"
            return

        def noted(text: str) -> None:
            if text.strip():
                self.cases.note(self.case, text)
            self.said = f"saved {save_case(self.cases.get(self.case), Path('museum-case.html')).name}: open it in a browser"
        ask_text(self.app, "Save the case", "What did you find out?", on_submit=noted)

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        chosen = self.alerts[self.at] if self.alerts else None
        if ev == "space":
            self.waiting, self.said = not self.waiting, ""
        elif ev in ("up", "down"):
            self.at = max(0, min(self.at + (1 if ev == "down" else -1), len(self.alerts) - 1))
        elif ev == "n" and chosen:
            self.normal(chosen)
        elif ev == "c" and chosen:
            self.put_in_case(chosen)
        elif ev == "s":
            self.save()
        elif ev in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        clock = f"{self.now:%H:%M}" + (", and the night is over" if not self.coming else ", stopped" if self.waiting else "")
        top = panel(s, Rect(0, 0, s.width, 8), clock)
        for y, e in enumerate(self.passed[-top.height:]):
            top.text(0, y, truncate(f"{e.when:%H:%M:%S}  {one_line(e.message)}" + (f" from {e.address}" if e.address else ""), top.width))

        mid = panel(s, Rect(0, 8, s.width, 9), "Alerts")
        room = mid.height - 1
        first = max(0, self.at - room + 1)
        for y, a in enumerate(self.alerts[first:first + room]):
            here = first + y == self.at
            mid.text(0, y, "▸" if here else " ", "bold")
            mid.text(2, y, f"{a.level:<14}", LEVELS.get(a.level, "dim"))
            mid.text(16, y, truncate(f"{a.first:%H:%M}  {a.rule}" + (f"  ({a.count} events)" if a.count > 1 else ""), max(0, mid.width - 16)), "bold" if here else "")
        out = [f"{r.name} {r.score:.0f}" for r in risk_scores(self.alerts, now=self.now)[:4]]
        mid.text(0, room, truncate("Stands out: " + ", ".join(out) if out else "All quiet.", mid.width), "#ffb454" if out else "dim")

        low = panel(s, Rect(0, 17, s.width, max(3, s.height - 18)), "What to do")
        y = 0
        if self.alerts:
            a = self.alerts[self.at]
            got = respond(a, self.store.alert_events(a.number), self.what_to_do)
            rows = [(x, "") for x in [a.text or a.message, a.about.get("description", "")] if x]
            rows += [(f"? {x.text}", "#8fd3ff") for x in got.check[:3]] + [(f"! {x.text}", "#ffb454") for x in got.do[:3]]
            for text, style in rows:
                for part in wrap(one_line(text), low.width):
                    low.text(0, y, part, style)
                    y += 1
        if self.said and s.height > 1:
            s.text(1, s.height - 2, truncate(f" {self.said} ", s.width - 2), "reverse")
        key_hints(s, s.height - 1, [("space", "go on" if self.waiting else "stop"), ("↑↓", "alert"), ("n", "normal here"), ("c", "to the case"), ("s", "save it"), ("q", "quit")])


def main(argv: list[str] | None = None) -> Museum | None:
    ap = argparse.ArgumentParser(description="A museum's alarm panel, watched through one night.")
    ap.add_argument("--try", action="store_true", dest="tries", help="try the rules on an ordinary week, and stop")
    ap.add_argument("--write", metavar="FOLDER", help="write the made-up logs and the rules there, and stop")
    args = ap.parse_args(argv)
    if args.write:
        write(Path(args.write).expanduser())
        print(f"wrote week.jsonl, tonight.jsonl, museum.yml and what-to-do.yml in {args.write}")
        return None
    room = tempfile.TemporaryDirectory(prefix="museum-", ignore_cleanup_errors=True)
    if args.tries:
        write(Path(room.name))
        print("\n".join(try_them(Path(room.name) / "week.jsonl")))
        room.cleanup()
        return None
    return Museum(room)


if __name__ == "__main__":
    scene = main()
    if scene is not None:
        try:
            App(scene, title="The museum, tonight").run()
        finally:
            scene.close()
