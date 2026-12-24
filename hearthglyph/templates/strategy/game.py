"""__TITLE__: a real-time strategy game, made with hearthglyph's strategy engine.

Fight a skirmish on a map against the computer, or play the missions. The maps, the missions and
the rules (every kind of unit and building, the weapons and the ground) are all files, and the game
is the engine's public API, so it's a place to start from:

    python game.py                              # the menu
    python game.py --map 2 --level 3            # a skirmish on the second map, against level 3
    python game.py --mission 1                  # the first mission
    python game.py --edit                       # the map editor on the first map: g plays it
    python game.py --edit maps/2-ridges.json
    python game.py --units                      # the unit editor on rules.json

Click to choose, drag a box round several, right-click to send them; the sidebar builds. The
README lists the keys.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from hearthglyph.bench.rts_ui import RtsScene
from hearthglyph.bench.rtsmapedit import RtsMapEditor
from hearthglyph.bench.unitedit import UnitEditor
from hearthglyph.engine import GameSettings, Stats
from hearthglyph.engine.commander import LEVELS
from hearthglyph.engine.mission import Mission, load_mission
from hearthglyph.engine.rts import BattleMap, load_map, resources_from_data, rules_from_data, terrain_from_data
from hearthglyph.errors import HearthglyphException
from hearthglyph.term import App, Key, Menu, MenuItem, Rect, Scene, Surface, key_hints, panel
from hearthglyph.term import current_theme as theme

HERE = Path(__file__).resolve().parent
TITLE = "__TITLE__"
GAME = "__SLUG__"
MAPS = HERE / "maps"
MISSIONS = HERE / "missions"
RULES = HERE / "rules.json"


def rules() -> dict:
    """The rules file's data: kinds of unit and building, weapons against armour, ground and
    resources."""
    return json.loads(RULES.read_text("utf-8"))


def maps() -> list[Path]:
    """The maps, in the order of their file names."""
    return sorted(MAPS.glob("*.json"), key=lambda p: p.name)


def missions() -> list[Mission]:
    """The missions, in order, each played by this game's rules."""
    found = []
    for path in sorted(MISSIONS.glob("*.json"), key=lambda p: p.name):
        m = load_mission(path)
        if m.rules is None:
            m.rules = rules()
        found.append(m)
    return found


def skirmish(battle: BattleMap, level: int = 2, team: int = 1, on_over=None, back=None, sounds=None) -> RtsScene:
    """A battle on ``battle`` by this game's rules, against the computer at ``level``."""
    data = rules()
    kinds, versus = rules_from_data(data)
    terrain, resources = terrain_from_data(data), resources_from_data(data)
    return RtsScene(make=lambda: battle.field(kinds, versus, terrain=terrain, resources=resources), level=level,
                    team=team, lab=False, on_over=on_over, back=back, sounds=sounds,
                    title=f"{TITLE} · {battle.title or 'Skirmish'} · level {level}")


def mission(m: Mission, on_over=None, back=None, sounds=None) -> RtsScene:
    """A mission to play."""
    return RtsScene(mission=m, lab=False, on_over=on_over, back=back, sounds=sounds, title=f"{TITLE} · {m.title}")


class Title(Scene):
    """The menu: a skirmish (←→ change the map and the computer's level), each mission, and the
    editors. Wins and best times are kept.

    :param keep: keep records (off for tests)
    """

    def __init__(self, keep: bool = True, sounds=None):
        self.records = Stats(GAME, save=keep)
        self.sounds = sounds if sounds is not None else (GameSettings().sounds if keep else None)
        self.map_at, self.level = 0, 2
        self.missions = missions()
        self.menu = Menu(on_select=self.choose)
        self.refresh()

    def refresh(self) -> None:
        battle = load_map(maps()[self.map_at])
        items = [MenuItem("Skirmish", ("skirmish", None), hint="enter to play"),
                 MenuItem("  Map", ("map", None), hint=battle.title or maps()[self.map_at].stem),
                 MenuItem("  Computer", ("level", None), hint=f"level {self.level} of {len(LEVELS)}")]
        for i, m in enumerate(self.missions):
            best = self.records.get(f"time-{i + 1}")
            items.append(MenuItem(m.title, ("mission", i), hint=f"won · best {best / 60:.1f} min" if best else "mission"))
        items += [MenuItem("Edit a map", ("edit", None)), MenuItem("Edit the units", ("units", None)),
                  MenuItem("Quit", ("quit", None))]
        self.menu.set_items(items, keep=True)

    def on_resume(self) -> None:
        self.refresh()

    def change(self, what: str, step: int) -> None:
        if what == "map":
            self.map_at = (self.map_at + step) % len(maps())
        elif what == "level":
            self.level = (self.level - 1 + step) % len(LEVELS) + 1
        self.refresh()

    def play(self, scene: RtsScene) -> RtsScene:
        self.app.push(scene)
        return scene

    def choose(self, item: MenuItem) -> None:
        kind, i = item.value
        back = lambda: self.app.pop(self.app.scene)               # noqa: E731
        if kind == "skirmish":
            self.play(skirmish(load_map(maps()[self.map_at]), self.level, on_over=self.skirmish_over, back=back,
                               sounds=self.sounds))
        elif kind in ("map", "level"):
            self.change(kind, 1)
        elif kind == "mission":
            self.play(mission(self.missions[i], on_over=lambda r, s: self.mission_over(i, r, s), back=back,
                              sounds=self.sounds))
        elif kind == "edit":
            self.app.push(editor(back=back))
        elif kind == "units":
            self.app.push(UnitEditor(RULES, back=back))
        else:
            self.records.save()
            self.app.quit()

    def skirmish_over(self, result: str, seconds: float) -> None:
        """A skirmish won or lost: count the wins, and the best level beaten."""
        if result == "won":
            self.records.add("wins")
            self.records.most("best-level", self.level)
        self.records.save()

    def mission_over(self, i: int, result: str, seconds: float) -> None:
        """A mission won or lost: keep the best time."""
        if result == "won":
            self.records.best(f"time-{i + 1}", round(seconds, 1), lower=True)
        self.records.save()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.records.save()
            self.app.quit()
            return True
        item = self.menu.current
        if isinstance(ev, Key) and ev in ("left", "right") and item is not None and item.value[0] in ("map", "level"):
            self.change(item.value[0], 1 if ev == "right" else -1)
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        r = Rect(0, 0, s.width, s.height).centered(min(56, s.width), min(len(self.menu.items) + 6, s.height))
        inner = panel(s, r, TITLE, focus=True)
        wins = int(self.records.get("wins") or 0)
        inner.text(0, 0, f"Skirmishes won: {wins}" if wins else "Real-time strategy.", theme().muted)
        self.menu.draw(inner.sub(0, 2, inner.width, inner.height - 2))
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("←→", "change"), ("enter", "go"), ("esc", "quit")], 1)


def editor(path: "str | Path | None" = None, back=None) -> RtsMapEditor:
    """The map editor, with this game's rules (g plays the map)."""
    return RtsMapEditor(path if path is not None else maps()[0], RULES, back=back)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--map", metavar="N|FILE", help="a skirmish on a map: its number, or a file")
    ap.add_argument("--level", type=int, default=2, choices=range(1, len(LEVELS) + 1), help="the computer's level")
    ap.add_argument("--mission", type=int, metavar="N", help="play a mission (1 is the first)")
    ap.add_argument("--edit", nargs="?", const="", metavar="FILE", help="edit a map (the first unless given)")
    ap.add_argument("--units", action="store_true", help="edit the units, buildings and weapons")
    args = ap.parse_args(argv)
    try:
        sounds = GameSettings().sounds
        if args.edit is not None:
            scene, what = editor(args.edit or None), "map editor"
        elif args.units:
            scene, what = UnitEditor(RULES), "unit editor"
        elif args.mission is not None:
            found = missions()
            if not 1 <= args.mission <= len(found):
                raise SystemExit(f"{TITLE}: there's no mission {args.mission} (1 to {len(found)})")
            scene, what = mission(found[args.mission - 1], sounds=sounds), found[args.mission - 1].title
        elif args.map is not None:
            path = maps()[int(args.map) - 1] if args.map.isdigit() and 1 <= int(args.map) <= len(maps()) else Path(args.map)
            scene, what = skirmish(load_map(path), args.level, sounds=sounds), "skirmish"
        else:
            GameSettings().apply()
            scene, what = Title(), ""
    except HearthglyphException as e:
        print(f"{TITLE}: {e}", file=sys.stderr)
        return 1
    App(scene, fps=30, title=f"{TITLE} · {what}" if what else TITLE).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
