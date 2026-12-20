"""Ember Duel: a fighting game in the Kindle world, made from fighter, stage and ending files.

Four fighters (``fighters/1-kindle.json`` … ``4-lamplighter.json``), the Cinder Warden at the
top of the arcade ladder (``fighters/boss-cinder-warden.json``), five stages (``stages/``) and
an ending for each fighter (``endings.json``). Everything else comes from the engine: arcade,
versus against the computer or a friend, training, combo trials and replays. Open any of the
files in ``hearthglyph fighteredit``, ``moveedit`` or ``stageedit`` to change them.

    hearthglyph duel
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from ...engine.fight import Character
from ...engine.stage import Stage
from ...term import Key, Menu, MenuItem, Rect, Scene, Surface, key_hints
from ...term.bigtext import FIRE, cells_size, draw_big_cells
from ...term.pixels import pixel_mode

FOLDER = Path(__file__).parent
GAME = "duel"


def fighters(folder: Path = FOLDER) -> list[Character]:
    """The roster, in file order (not the boss)."""
    return [Character.load(p) for p in sorted((folder / "fighters").glob("*.json"))
            if not p.name.startswith("boss")]


def boss(folder: Path = FOLDER) -> Character | None:
    """The boss at the top of the arcade ladder (None if there's no ``boss-*.json``)."""
    found = sorted((folder / "fighters").glob("boss*.json"))
    return Character.load(found[0]) if found else None


def stages(folder: Path = FOLDER) -> list[Stage]:
    return [Stage.load(p) for p in sorted((folder / "stages").glob("*.json"))]


def endings(folder: Path = FOLDER) -> dict[str, str]:
    path = folder / "endings.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


class DuelMenu(Scene):
    """Ember Duel's menu: arcade, versus, two players, training, combo trials, replays.

    :param folder: where the game's files are (this package's own, unless given)
    :param back: called when leaving, instead of quitting
    """
    animated = True

    def __init__(self, folder: Path | str = FOLDER, sounds=None, stats=None, replays: Path | str | None = None,
                 mode: str | None = None, back: Callable[[], Any] | None = None, seed: int | None = None):
        folder = Path(folder)
        self.roster, self.boss, self.stages, self.endings = fighters(folder), boss(folder), stages(folder), endings(folder)
        self.sounds, self.back, self.seed = sounds, back, seed
        if stats is None:
            from ...engine.settings import Stats
            stats = Stats(GAME)
        self.stats = stats
        self.replays = Path(replays) if replays is not None else None
        self.mode = mode or pixel_mode()
        self.level = 4
        self.lanes = False
        self.t = 0.0
        self.menu = Menu([], on_select=self._go, numbered=True)
        self._items()

    def _items(self) -> None:
        self.menu.set_items([
            MenuItem("Arcade", "arcade", hint="four fights to the Cinder Warden"),
            MenuItem("Versus the computer", "versus", hint=f"level {self.level} (← → to change)"),
            MenuItem("Two players", "two", hint="one keyboard"),
            MenuItem("Training", "training", hint="a dummy, frame data, recordings"),
            MenuItem("Combo trials", "trials", hint="six combos per fighter"),
            MenuItem("Watch a replay", "replay", hint="fights saved with s"),
            MenuItem(f"Sidesteps: {'on' if self.lanes else 'off'}", "lanes", hint="3D-style lanes (↑, ↓↓)"),
            MenuItem("Back" if self.back else "Quit", "quit"),
        ], keep=True)

    # ------------------------------------------------------------------ flow
    def _go(self, item: MenuItem) -> None:
        from ...engine.arcade import arcade
        from ...engine.select import SelectScene
        from ...engine.trials import trials
        v = item.value
        common = {"mode": self.mode, "sounds": self.sounds, "seed": self.seed, "back": self._home}
        if v == "arcade":
            self.app.push(arcade(self.roster, lanes=self.lanes, stats=self.stats, boss=self.boss, stages=self.stages,
                                 endings=self.endings, **common))
        elif v in ("versus", "two"):
            self.app.push(SelectScene(self.roster, two=v == "two", level=self.level, stages=self.stages,
                                      lanes=self.lanes, replays=self.replays, **common))
        elif v == "training":
            self.app.push(self._training())
        elif v == "trials":
            self.app.push(trials(self.roster, stats=self.stats, stage=self.stages[0], **common))
        elif v == "replay":
            self._replay()
        elif v == "lanes":
            self.lanes = not self.lanes
            self._items()
        else:
            self.leave()

    def _home(self) -> None:
        """Back here from a mode's first screen."""
        self.app.pop(self.app.scene)

    def _training(self) -> Scene:
        from ...engine.select import SelectScene
        from ...engine.training import TrainingScene

        def start(you: Character, _p2, _stage) -> None:
            scene = TrainingScene(you, stage=self.stages[0], lanes=self.lanes, mode=self.mode, sounds=self.sounds,
                                  seed=self.seed, back=lambda _w: (select.app.pop(scene), select.after()))
            select.app.push(scene)
        select = SelectScene(self.roster, solo=True, mode=self.mode, start=start, back=self._home,
                             sounds=self.sounds, seed=self.seed)
        return select

    def _replay(self) -> None:
        from ...engine.versus import FightReplay, VersusScene
        from ...errors import HearthglyphException
        from ...term import alert, pick_file
        folder = self.replays
        if folder is None or not folder.exists() or not any(folder.glob("*.json")):
            alert(self.app, "No replays yet", "When a fight is over, press s to save it; it shows up here.")
            return

        def watch(path) -> None:
            try:
                replay = FightReplay.load(path)
            except HearthglyphException as e:
                alert(self.app, "Can't play that", e.describe())
                return
            scene = VersusScene(replay=replay, mode=self.mode, sounds=self.sounds,
                                back=lambda _w: self.app.pop(scene))
            self.app.push(scene)
        pick_file(self.app, folder, patterns=("*.json",), on_pick=watch)

    def leave(self) -> None:
        if self.back is not None:
            self.back()
        else:
            self.app.quit()

    # ----------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            k = str(ev)
            if k in ("escape", "q"):
                self.leave()
                return True
            item = self.menu.items[self.menu.index] if self.menu.items else None
            if item is not None and item.value == "versus" and k in ("left", "right"):
                self.level = max(1, min(8, self.level + (1 if k == "right" else -1)))
                self._items()
                return True
        return self.menu.handle(ev)

    def update(self, dt: float) -> None:
        self.t += min(dt, 0.1)

    # ------------------------------------------------------------------ draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        s.fill(" ", "on #0f0b09")
        for i in range(W):                                # embers drifting up behind
            y = int((H - 1) - ((self.t * (3 + i % 5) + i * 7.3) % H))
            if (i * 13) % 5 == 0:
                s.text(i, y, "·" if i % 3 else "*", f"#{'ff8c42' if i % 2 else 'b3542c'} on #0f0b09")
        top = 1
        w, h = cells_size("EMBER DUEL", mode=self.mode)
        if w <= W - 2 and h + len(self.menu.items) + 8 <= H:
            draw_big_cells(s, (W - w) // 2, top, "EMBER DUEL", colors=FIRE, mode=self.mode, wave=1.0, t=self.t)
        else:                                              # too small for the big letters
            h = 1
            s.text((W - 10) // 2, top, "EMBER DUEL", "bold #ff8c42 on #0f0b09")
        sub = "a fighting game in the Kindle world"
        y = top + h + 1
        s.text((W - len(sub)) // 2, y, sub, "#8a8178 on #0f0b09")
        names = " · ".join(c.name for c in self.roster)
        s.text(max(0, (W - len(names)) // 2), y + 1, names[:W], "#b3542c on #0f0b09")
        r = Rect(0, 0, W, H).centered(56, len(self.menu.items))
        r = Rect(r.x, min(H - len(self.menu.items) - 2, y + 3), r.w, r.h)
        self.menu.draw(s.sub(r))
        key_hints(s, H - 1, [("↑↓", "choose"), ("enter", "open"), ("← →", "level"), ("esc", "back")], 1)


__all__ = ["DuelMenu", "FOLDER", "boss", "endings", "fighters", "stages"]
