"""Ember Banners: grid tactics, made only with the tactics engine.

Mordane's black knights hold the river country. Lead Hale and the white knights through four
battles: over the ford, up to the hill fort, along the marsh road and to the black gate, where
Mordane himself waits. In each, fell the other side's captain, and keep Hale alive. Your units
carry their levels from battle to battle, others join your banner on the way, and one who falls
is gone for good, unless you fight that battle again straight away (``a``) to save them. The battles are files in ``battles/``, made for the battle-map editor::

    hearthglyph banners                       # play
    hearthglyph banners 3                     # straight into a battle (a practice, not the campaign)
    hearthglyph tacticsmap battles/2-the-hill-fort.json    # see how one's made
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Callable

from ...bench.tactics_ui import TacticsScene
from ...engine import Achievement, Achievements, AchievementsScene, Stats
from ...engine.tactics import JOBS, Battle, TacticsMap, jobs_from_data, load_tactics
from ...term import Key, Menu, MenuItem, Rect, Scene, Surface, key_hints, panel
from ...term import current_theme as theme
from ...term.store import Store, data_dir

GAME = "banners"
TITLE = "Ember Banners"
HERE = Path(__file__).resolve().parent
BATTLES = HERE / "battles"
PLAYER = 1
HERO = "Hale"
QUICK = 6                         # turns, for the quick win
VETERAN = 5                       # the level a veteran reaches
#: What's told when each battle is won.
AFTER = ("The vanguard breaks and runs for the hills. Hale's banner flies over the ford.",
         "The hill fort is yours, and from its walls the marsh road runs east.",
         "Sorrel falls in the reeds. Past the marsh, the black gate stands against the sky.",
         "Mordane falls at his own gate, and the white banners fly over the river country again.")


def battles() -> list[TacticsMap]:
    """The campaign's battles, in order."""
    return [load_tactics(p) for p in sorted(BATTLES.glob("*.json"))]


def trophies(stats: Stats, app: Any = None, save: bool = True) -> Achievements:
    """Ember Banners' achievements."""
    found = [Achievement(f"done-{i + 1}", b.title, f"Win {b.title}") for i, b in enumerate(battles())]
    found += [Achievement("campaign", "The banners fly", "Win every battle of the campaign"),
              Achievement("all", "No one left behind", "Win the campaign with nobody fallen", hidden=True),
              Achievement("unhurt", "Not a scratch", "Win a battle without losing a unit"),
              Achievement("quick", "Swift banners", f"Win a battle in {QUICK} turns or fewer"),
              Achievement("veteran", "Veteran", f"Bring a unit to level {VETERAN}")]
    return Achievements(GAME, stats, found, app=app, save=save)


class Campaign:
    """Where the campaign has got to: the next battle, your units' levels and experience, and
    who has fallen. Kept between plays in hearthglyph's data folder (unless ``save`` is off).

    :param folder: where to keep it (tests); hearthglyph's data folder by default
    """
    NAME = "banners-campaign"

    def __init__(self, save: bool = True, folder: Any = None):
        self.store = Store("hearthglyph", kind="progress", folder=folder if folder is not None else data_dir("hearthglyph")) \
            if save else None
        self.next = 0
        self.roster: dict[str, dict] = {}      # name → {"level", "xp", "gains"}
        self.fallen: list[str] = []
        self.last: dict | None = None          # how it stood before the last battle, while someone fell in it
        if self.store is not None:
            data = self.store.load(self.NAME, default={})
            if isinstance(data, dict):
                self._read(data)
                self.last = data.get("last") if isinstance(data.get("last"), dict) else None

    def _read(self, data: dict) -> None:
        self.next = int(data.get("next", 0))
        self.roster = {str(k): dict(v) for k, v in dict(data.get("roster", {})).items()}
        self.fallen = [str(n) for n in data.get("fallen", [])]

    def _state(self) -> dict:
        return copy.deepcopy({"next": self.next, "roster": self.roster, "fallen": self.fallen})

    def keep(self) -> None:
        if self.store is not None:
            self.store.save(self.NAME, {**self._state(), "last": self.last})

    def start_over(self) -> None:
        self.next, self.roster, self.fallen, self.last = 0, {}, [], None
        self.keep()

    def again(self) -> bool:
        """Go back to before the last battle, which someone fell in, to fight it again; False
        if there's nothing to go back to."""
        if self.last is None:
            return False
        self._read(self.last)
        self.last = None
        self.keep()
        return True

    @property
    def done(self) -> bool:
        return self.next >= len(battles())

    def ready(self, battle: TacticsMap) -> TacticsMap:
        """``battle`` with your fallen taken off it."""
        out = copy.deepcopy(battle)
        out.units = [p for p in out.units if not (p.team == PLAYER and p.name in self.fallen)]
        return out

    def joining(self, battle: TacticsMap) -> list[str]:
        """Who joins your banner in ``battle`` (named, and not seen before)."""
        return [p.name for p in battle.units if p.team == PLAYER and p.name and p.name not in self.roster
                and p.name not in self.fallen]

    def prepare(self, battle: Battle) -> None:
        """Give your units in ``battle`` the levels, experience and gains they've earned."""
        for u in battle.units:
            kept = self.roster.get(u.name) if u.team == PLAYER else None
            if kept:
                u.level, u.xp = int(kept.get("level", 1)), int(kept.get("xp", 0))
                u.gains = {str(k): int(v) for k, v in dict(kept.get("gains", {})).items()}
                u.hp = battle.stat(u, "hp")

    def won(self, battle: Battle) -> list[str]:
        """Keep what your units earned in a won ``battle``; those who fell are gone for good.
        Returns who fell."""
        before = self._state()
        fell = []
        for u in battle.units:
            if u.team != PLAYER or not u.name:
                continue
            if u.alive:
                self.roster[u.name] = {"level": u.level, "xp": u.xp, "gains": dict(u.gains)}
            else:
                fell.append(u.name)
                self.roster.pop(u.name, None)
                if u.name not in self.fallen:
                    self.fallen.append(u.name)
        self.next += 1
        self.last = before if fell else None
        self.keep()
        return fell


class BannersMenu(Scene):
    """The title screen: the campaign, a practice battle, achievements.

    :param stats: where records are kept (the game's own store unless given)
    :param save: keep records and the campaign (off for tests)
    :param first: go straight into practising this battle (from 0)
    :param folder: where the campaign is kept (tests)
    """

    def __init__(self, stats: Stats | None = None, save: bool = True, first: int | None = None, folder: Any = None):
        self.stats = stats if stats is not None else Stats(GAME, save=save)
        self.save = save
        self.first = first
        self.campaign = Campaign(save=save, folder=folder)
        self.trophies = trophies(self.stats, save=save)
        self.menu = Menu(on_select=self.choose, numbered=True)
        self.refresh()

    def refresh(self) -> None:
        c = self.campaign
        go = "Campaign" if c.next == 0 else ("Campaign (won)" if c.done else "Continue the campaign")
        hint = "four battles" if c.next == 0 else ("again from the ford" if c.done else battles()[c.next].title)
        self.menu.set_items([MenuItem(go, "campaign", hint=hint),
                             MenuItem("Practice", "practice", hint="any battle, with nothing kept"),
                             MenuItem("Achievements", "trophies"), MenuItem("Quit", "quit")], keep=True)

    def on_enter(self) -> None:
        self.trophies.app = self.app
        if self.first is not None:
            first, self.first = self.first, None
            practice = PracticeMenu(self)
            self.app.push(practice)
            practice.play(first)

    def on_resume(self) -> None:
        self.refresh()

    def choose(self, item: MenuItem) -> None:
        if item.value == "campaign":
            if self.campaign.done:
                self.campaign.start_over()
            self.app.push(CampaignScene(self))
        elif item.value == "practice":
            self.app.push(PracticeMenu(self))
        elif item.value == "trophies":
            self.app.push(AchievementsScene(self.trophies, TITLE))
        else:
            self.stats.save()
            self.app.quit()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.stats.save()
            self.app.quit()
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        r = Rect(0, 0, s.width, s.height).centered(min(60, s.width), min(13, s.height))
        inner = panel(s, r, TITLE, focus=True)
        inner.text(0, 0, "Mordane's black knights hold the river country.", th.muted)
        inner.text(0, 1, "Raise the white banners and take it back.", th.muted)
        self.menu.draw(inner.sub(0, 3, inner.width, inner.height - 3))
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("enter", "go"), ("esc", "quit")], 1)


class CampaignScene(Scene):
    """The next battle of the campaign: its story, who joins you and who's fallen, and your
    units with their levels; ``enter`` fights it, ``n`` starts the campaign over."""

    def __init__(self, home: BannersMenu):
        self.home = home
        self.note = ""
        self.sure = False

    @property
    def campaign(self) -> Campaign:
        return self.home.campaign

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("escape", "q"):
            self.app.pop(self)
        elif ev == "enter":
            if self.campaign.done:
                self.app.pop(self)
            else:
                self.fight()
        elif ev == "a" and self.campaign.last is not None:
            self.campaign.again()
            self.note = ""
            self.fight()
        elif ev == "n":
            if self.sure:
                self.campaign.start_over()
                self.note, self.sure = "The campaign starts again at the ford.", False
            else:
                self.note, self.sure = "Press n again to start over: every level and every fallen unit is forgotten.", True
            return True
        else:
            return False
        self.sure = False
        return True

    def fight(self) -> TacticsScene:
        """Fight the next battle."""
        i = self.campaign.next
        battle = self.campaign.ready(battles()[i])
        scene = TacticsScene(battle, seed=i + 1, title=f"{TITLE} · {battle.title}",
                             back=lambda: self.app.pop(self.app.scene), prepare=self.campaign.prepare, again=False)
        scene.on_over = self._over(i, scene)
        self.app.push(scene)
        return scene

    def _over(self, i: int, scene: TacticsScene) -> Callable[[str, int], None]:
        def over(result: str, turns: int) -> None:
            stats, home = self.home.stats, self.home
            if result != "won":
                self.note = "Hale's banner fell back. Gather yourselves and try again."
                return
            fell = self.campaign.won(scene.battle)
            stats.add(f"won-{i + 1}")
            stats.best(f"turns-{i + 1}", turns, lower=True)
            levels = [int(r.get("level", 1)) for r in self.campaign.roster.values()]
            if home.save:
                home.trophies.unlock(f"done-{i + 1}")
                if not fell:
                    home.trophies.unlock("unhurt")
                if turns <= QUICK:
                    home.trophies.unlock("quick")
                if levels and max(levels) >= VETERAN:
                    home.trophies.unlock("veteran")
                if self.campaign.done:
                    home.trophies.unlock("campaign")
                    if not self.campaign.fallen:
                        home.trophies.unlock("all")
            stats.save()
            self.note = AFTER[i] if i < len(AFTER) else ""
            if fell:
                self.note += f" Fallen: {', '.join(fell)}. Press a to fight it again and save them."
        return over

    def draw(self, s: Surface) -> None:
        th = theme()
        c = self.campaign
        every = battles()
        r = Rect(0, 0, s.width, s.height).centered(min(70, s.width), min(24, s.height))
        if c.done:
            inner = panel(s, r, f"{TITLE} · Won", focus=True)
            lines = _wrap(self.note or AFTER[-1], inner.width) + [""] + _wrap(
                "Every battle is won." + (" Nobody fell." if not c.fallen else f" Remembered: {', '.join(c.fallen)}."),
                inner.width)
            for j, line in enumerate(lines[:inner.height]):
                inner.text(0, j, line, th.text if j else th.accent)
            again = [("a", f"fight {every[c.last['next']].title} again")] if c.last is not None else []
            key_hints(s, s.height - 1, [("enter", "back")] + again, 1)
            return
        battle = c.ready(every[c.next])
        inner = panel(s, r, f"{TITLE} · {c.next + 1} of {len(every)}: {battle.title}", focus=True)
        row = 0
        if self.note:
            for line in _wrap(self.note, inner.width):
                inner.text(0, row, line, th.accent)
                row += 1
            row += 1
        for line in _wrap(battle.about, inner.width):
            inner.text(0, row, line, th.text)
            row += 1
        row += 1
        joins = c.joining(battle) if c.next else []
        if joins:
            inner.text(0, row, f"Joining you: {', '.join(joins)}", th.good)
            row += 1
        if c.fallen:
            inner.text(0, row, f"Fallen: {', '.join(c.fallen)}", th.muted)
            row += 1
        row += 1
        jobs = jobs_from_data(battle.jobs) if battle.jobs else JOBS
        for p in battle.units:
            if p.team != PLAYER or row >= inner.height:
                continue
            kept = c.roster.get(p.name, {})
            job = jobs.get(p.job)
            inner.text(0, row, f"{job.glyph if job else '?'} {p.name or p.job:<10} {job.title if job else p.job:<12}"
                               f" level {int(kept.get('level', 1))}" + ("  ★ leader" if p.leader else ""),
                       th.text if kept or not c.next else th.good)
            row += 1
        hints = [("enter", "fight")]
        if c.last is not None:
            hints.append(("a", f"fight {every[c.last['next']].title} again"))
        key_hints(s, s.height - 1, hints + [("n", "start over"), ("esc", "back")], 1)


class PracticeMenu(Scene):
    """Any of the campaign's battles, fought with nothing kept."""

    def __init__(self, home: BannersMenu):
        self.home = home
        self.battles = battles()
        self.menu = Menu([MenuItem(b.title, i, hint=self._hint(i)) for i, b in enumerate(self.battles)]
                         + [MenuItem("Back", None)], on_select=self.choose)

    def _hint(self, i: int) -> str:
        best = self.home.stats.get(f"turns-{i + 1}")
        return f"best {int(best)} turns" if best is not None else ""

    def choose(self, item: MenuItem) -> None:
        if item.value is None:
            self.app.pop(self)
        else:
            self.play(item.value)

    def play(self, i: int) -> TacticsScene:
        b = self.battles[i]
        scene = TacticsScene(copy.deepcopy(b), seed=i + 1, title=f"{TITLE} · {b.title} (practice)",
                             back=lambda: self.app.pop(self.app.scene))
        self.app.push(scene)
        return scene

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        r = Rect(0, 0, s.width, s.height).centered(min(64, s.width), min(len(self.battles) + 12, s.height))
        inner = panel(s, r, f"{TITLE} · Practice", focus=True)
        self.menu.draw(inner.sub(0, 0, inner.width, len(self.battles) + 2))
        item = self.menu.current
        about = self.battles[item.value].about if item is not None and isinstance(item.value, int) else ""
        for j, line in enumerate(_wrap(about, inner.width)[:inner.height - len(self.battles) - 3]):
            inner.text(0, len(self.battles) + 3 + j, line, th.muted)
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("enter", "play"), ("esc", "back")], 1)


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


def banners(first: int | None = None) -> BannersMenu:
    """The game, from its title screen (or straight into practising battle ``first``, from 0)."""
    return BannersMenu(first=first)


__all__ = ["BannersMenu", "Campaign", "CampaignScene", "PracticeMenu", "banners", "battles", "trophies", "AFTER",
           "BATTLES", "GAME", "TITLE"]
