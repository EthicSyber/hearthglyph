"""Ember Front: real-time strategy, made only with the strategy engine.

The last of the raiders hold the east, behind a ford, a frozen lake and a lava flow, with a storm
spire at Ashfall. Play the campaign, four missions that each bring in new units (medics and
carriers, rocketeers and hackers, then a superweapon), or a skirmish on any map against the
computer at five levels. The maps and missions are files in ``maps/`` and ``missions/``, made
for the map editor and the mission format::

    hearthglyph front                     # play
    hearthglyph front 2                   # straight into the second mission
    hearthglyph rtsmap maps/mine.json     # make a map of your own...
    hearthglyph front maps                # ...and fight a skirmish on it
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ...bench.rts_ui import RtsScene
from ...engine import Achievement, Achievements, AchievementsScene, Stats
from ...engine.commander import LEVELS
from ...engine.mission import Mission, load_mission
from ...engine.rts import SKIRMISH_MAP, TEAM_COLOURS, TERRAINS, BattleMap, load_map
from ...errors import HearthglyphException
from ...term import Key, Menu, MenuItem, Rect, Scene, Surface, key_hints, panel
from ...term import current_theme as theme

GAME = "front"
HERE = Path(__file__).resolve().parent
MAPS = HERE / "maps"
MISSIONS = HERE / "missions"
SIDES = {1: "blue, from the west", 2: "red, from the east"}


def missions() -> list[Mission]:
    """The campaign's missions, in order."""
    return [load_mission(p) for p in sorted(MISSIONS.glob("*.json"))]


def maps(folder: Path | str | None = None) -> list[BattleMap]:
    """The skirmish maps: the river crossing, the front's own, and any in ``folder``."""
    found = [SKIRMISH_MAP] + [load_map(p) for p in sorted(MAPS.glob("*.json"))]
    if folder is not None:
        for p in sorted(Path(folder).glob("*.json")):
            try:
                found.append(load_map(p))
            except HearthglyphException:
                continue                                  # not a map: something else kept there
    return found


def trophies(stats: Stats, app: Any = None, save: bool = True) -> Achievements:
    """Ember Front's achievements."""
    found = [Achievement(f"done-{i + 1}", m.title.split(". ", 1)[-1], f"Win {m.title.split('. ', 1)[-1]}")
             for i, m in enumerate(missions())]
    found += [Achievement("campaign", "The front holds", "Win every mission of the campaign"),
              Achievement("hard", "Old hand", "Win a skirmish against the computer at level 5"),
              Achievement("quick", "Lightning war", "Win a skirmish in under ten minutes"),
              Achievement("maps", "Every front", "Win a skirmish on every map", hidden=True),
              Achievement("general", "General", "Win 10 skirmishes", stat="skirmish-won", goal=10)]
    return Achievements(GAME, stats, found, app=app, save=save)


def _sounds():
    from .. import options
    return options.sounds()


class FrontMenu(Scene):
    """The title screen: the campaign, a skirmish, achievements.

    :param stats: where records are kept (the game's own store unless given)
    :param sounds: the sound player (the games' own, at the saved volume, unless given)
    :param save: keep records (off for tests)
    :param folder: a folder of maps of your own, for skirmishes
    """

    def __init__(self, stats: Stats | None = None, sounds: Any = None, save: bool = True, folder: Any = None,
                 first: int | None = None):
        self.stats = stats if stats is not None else Stats(GAME, save=save)
        self.sounds = sounds if sounds is not None else (_sounds() if save else None)
        self.save = save
        self.folder = folder
        self.first = first
        self.trophies = trophies(self.stats, save=save)
        self.menu = Menu([MenuItem("Campaign", "campaign", hint="four missions"),
                          MenuItem("Skirmish", "skirmish", hint="any map, against the computer"),
                          MenuItem("Achievements", "trophies"),
                          MenuItem("Quit", "quit")], on_select=self.choose, numbered=True)

    def on_enter(self) -> None:
        self.trophies.app = self.app                    # to show a toast as one's earned
        if self.first is not None:
            first, self.first = self.first, None
            campaign = CampaignMenu(self)
            self.app.push(campaign)
            campaign.play(first)

    def choose(self, item: MenuItem) -> None:
        if item.value == "campaign":
            self.app.push(CampaignMenu(self))
        elif item.value == "skirmish":
            self.app.push(SkirmishMenu(self))
        elif item.value == "trophies":
            self.app.push(AchievementsScene(self.trophies, "Ember Front"))
        else:
            self.stats.save()
            self.app.quit()

    def battle(self, scene: RtsScene) -> None:
        """Play ``scene``, coming back here (or to the menu it came from) when it's left."""
        self.app.push(scene)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.stats.save()
            self.app.quit()
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        r = Rect(0, 0, s.width, s.height).centered(min(58, s.width), min(13, s.height))
        inner = panel(s, r, "Ember Front", focus=True)
        inner.text(0, 0, "The raiders hold the east, behind the ford,", th.muted)
        inner.text(0, 1, "the frozen lake and the storm spire at Ashfall.", th.muted)
        self.menu.draw(inner.sub(0, 3, inner.width, inner.height - 3))
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("enter", "go"), ("esc", "quit")], 1)


class CampaignMenu(Scene):
    """The campaign's missions: each opens once the one before it is won. Shows best times."""

    def __init__(self, home: FrontMenu):
        self.home = home
        self.missions = missions()
        self.menu = Menu(on_select=self.choose)
        self.refresh()

    def won(self, i: int) -> bool:
        return bool(self.home.stats.get(f"won-{i + 1}"))

    def open(self, i: int) -> bool:
        return i == 0 or self.won(i - 1)

    def refresh(self) -> None:
        items = []
        for i, m in enumerate(self.missions):
            best = self.home.stats.get(f"time-{i + 1}")
            note = f"won · best {best / 60:.1f} min" if best is not None else ("locked" if not self.open(i) else "new")
            items.append(MenuItem(m.title, i, hint=note, enabled=self.open(i)))
        items.append(MenuItem("Back", None))
        self.menu.set_items(items, keep=True)

    def on_resume(self) -> None:
        self.refresh()

    def choose(self, item: MenuItem) -> None:
        if item.value is None:
            self.app.pop(self)
        else:
            self.play(item.value)

    def play(self, i: int) -> RtsScene:
        """Start mission ``i`` (from 0)."""
        m = self.missions[i]
        scene = RtsScene(mission=m, sounds=self.home.sounds, lab=False, title=f"Ember Front · {m.title}",
                         back=lambda: self.app.pop(self.app.scene), on_over=self._over(i))
        self.home.battle(scene)
        return scene

    def _over(self, i: int) -> Callable[[str, float], None]:
        def over(result: str, seconds: float) -> None:
            stats = self.home.stats
            if result != "won":
                return
            stats.add(f"won-{i + 1}")
            stats.best(f"time-{i + 1}", round(seconds, 1), lower=True)
            if self.home.save:
                self.home.trophies.unlock(f"done-{i + 1}")
                if all(stats.get(f"won-{j + 1}") for j in range(len(self.missions))):
                    self.home.trophies.unlock("campaign")
            stats.save()
        return over

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        r = Rect(0, 0, s.width, s.height).centered(min(62, s.width), min(len(self.missions) + 12, s.height))
        inner = panel(s, r, "Ember Front · Campaign", focus=True)
        item = self.menu.current
        about = self.missions[item.value].briefing if item is not None and isinstance(item.value, int) else ""
        self.menu.draw(inner.sub(0, 0, inner.width, len(self.missions) + 2))
        for j, line in enumerate(_wrap(about, inner.width)[:inner.height - len(self.missions) - 3]):
            inner.text(0, len(self.missions) + 3 + j, line, th.muted)
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("enter", "play"), ("esc", "back")], 1)


class SkirmishMenu(Scene):
    """Set up a skirmish: the map, your side and the computer's level (enter or ←→ changes
    each), then start."""

    def __init__(self, home: FrontMenu):
        self.home = home
        self.maps = maps(home.folder)
        self.map_at, self.side, self.level = 0, 1, 2
        self.menu = Menu(on_select=self.choose)
        self.refresh()

    @property
    def chosen(self) -> BattleMap:
        return self.maps[self.map_at]

    def refresh(self) -> None:
        m = self.chosen
        self.menu.set_items([MenuItem("Map", "map", hint=m.title or "untitled"),
                             MenuItem("Your side", "side", hint=SIDES.get(self.side, f"side {self.side}")),
                             MenuItem("Computer", "level", hint=f"level {self.level} of {len(LEVELS)}"),
                             MenuItem("Start", "start"), MenuItem("Back", "back")], keep=True)

    def change(self, what: str, step: int) -> None:
        if what == "map":
            self.map_at = (self.map_at + step) % len(self.maps)
            if self.side not in self.chosen.teams:
                self.side = self.chosen.teams[0]
        elif what == "side":
            teams = self.chosen.teams
            self.side = teams[(teams.index(self.side) + step) % len(teams)] if self.side in teams else teams[0]
        elif what == "level":
            self.level = (self.level - 1 + step) % len(LEVELS) + 1
        self.refresh()

    def choose(self, item: MenuItem) -> None:
        if item.value in ("map", "side", "level"):
            self.change(item.value, 1)
        elif item.value == "start":
            self.start()
        else:
            self.app.pop(self)

    def start(self) -> RtsScene:
        """Play the skirmish as it's set up."""
        battle, level, side = self.chosen, self.level, self.side
        scene = RtsScene(make=lambda: battle.field(), level=level, team=side, sounds=self.home.sounds, lab=False,
                         title=f"Ember Front · {battle.title or 'Skirmish'} · level {level}",
                         back=lambda: self.app.pop(self.app.scene), on_over=self._over(battle, level))
        self.home.battle(scene)
        return scene

    def _over(self, battle: BattleMap, level: int) -> Callable[[str, float], None]:
        def over(result: str, seconds: float) -> None:
            stats = self.home.stats
            stats.add("skirmishes")
            if result != "won":
                return
            stats.add("skirmish-won")
            stats.most("best-level", level)
            stats.set(f"map-{battle.title}", 1)
            if self.home.save:
                if level == len(LEVELS):
                    self.home.trophies.unlock("hard")
                if seconds < 600:
                    self.home.trophies.unlock("quick")
                if all(stats.get(f"map-{m.title}") for m in self.maps):
                    self.home.trophies.unlock("maps")
            stats.save()
        return over

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
            return True
        item = self.menu.current
        if isinstance(ev, Key) and ev in ("left", "right") and item is not None and item.value in ("map", "side", "level"):
            self.change(item.value, 1 if ev == "right" else -1)
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        m = self.chosen
        w = min(max(48, m.width + 4), s.width)
        about = _wrap(m.about or "", w - 4)[:3]
        r = Rect(0, 0, s.width, s.height - 2).centered(w, min(8 + len(about) + -(-m.height // 2) + 2, s.height - 2))
        inner = panel(s, r, "Ember Front · Skirmish", focus=True)
        self.menu.draw(inner.sub(0, 0, inner.width, 5))
        for j, line in enumerate(about):
            inner.text(0, 6 + j, line, th.muted)
        top = 7 + len(about)
        thumbnail(inner, 0, top, m, inner.width, inner.height - top)
        wins = self.home.stats.get("skirmish-won") or 0
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("←→", "change"), ("enter", "go"), ("esc", "back")], 1)
        if wins:
            s.text(1, s.height - 2, f"Skirmishes won: {int(wins)}", th.muted)


def thumbnail(s: Surface, x: int, y: int, battle: BattleMap, width: int, height: int) -> tuple[int, int]:
    """A small picture of a map, in its ground's colours with each side's buildings in its
    colour, as wide as ``width`` cells at most and ``height`` rows; returns the cells it took."""
    from ...term import Style
    if width <= 0 or height <= 0:
        return 0, 0
    step = max(1, -(-battle.width // width), -(-battle.height // (2 * height)))
    owner = {cell: t.team for t in battle.things for cell in battle.cells(t)}

    def colour(px: int, py: int) -> str:
        block = [(px + i, py + j) for j in range(step) for i in range(step)]
        team = next((owner[c] for c in block if c in owner), None)
        if team is not None:
            return TEAM_COLOURS.get(team, ("#c8c0b0",))[0]
        ground = TERRAINS.get(battle.rows[min(py, battle.height - 1)][min(px, battle.width - 1)])
        return ground.look[2] if ground is not None and ground.walk else \
            ground.look[1] if ground is not None else "#303030"
    cols, rows = -(-battle.width // step), -(-battle.height // (2 * step))
    cols, rows = min(cols, width), min(rows, height)
    for row in range(rows):
        for col in range(cols):
            top, bottom = colour(col * step, row * 2 * step), colour(col * step, row * 2 * step + step)
            s.text(x + col, y + row, "▀", Style.parse(f"{top} on {bottom}"))
    return cols, rows


def _wrap(text: str, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    if line:
        lines.append(line)
    return lines


def front(first: int | None = None, sounds: Any = None, folder: Any = None) -> FrontMenu:
    """The game, from its title screen (or straight into mission ``first``, from 0)."""
    return FrontMenu(sounds=sounds, folder=folder, first=first)


__all__ = ["FrontMenu", "CampaignMenu", "SkirmishMenu", "front", "missions", "maps", "trophies", "thumbnail",
           "GAME", "MAPS", "MISSIONS"]
