"""Alien Chase - a small turn-based grid game.

Step onto an alien to catch it; if one steps onto you, you lose. Aliens chase
with "grid sight" (and sometimes fake you out). Emoji are rendered two cells
wide by the engine, so the board stays aligned.
"""
from __future__ import annotations

import random

from ..realm.geometry import CARDINALS, KEY_DIRS, Vec
from ..term import Key, Rect, Scene, Style, Surface, key_hints, panel, current_theme as theme

PLAYER, ALIEN, WALL = "😁", "👽", "🧱"
GROUND = Style.parse("#3a4a2a on #141a10")


class ChaseScene(Scene):
    def __init__(self, width: int = 15, height: int = 10, aliens: int = 5, sight: int = 5,
                 fakeout: float = 0.25, seed: int | None = None):
        self.w, self.h, self.n, self.sight, self.fakeout = width, height, aliens, sight, fakeout
        self.rng = random.Random(seed)
        self.reset()

    def reset(self) -> None:
        rng = self.rng
        self.walls = {Vec(rng.randrange(self.w), rng.randrange(2, self.h)) for _ in range(self.w * self.h // 12)}
        self.player = Vec(self.w // 2, 0)
        self.walls.discard(self.player)
        free = [Vec(x, y) for x in range(self.w) for y in range(3, self.h)
                if Vec(x, y) not in self.walls]
        self.aliens = rng.sample(free, min(self.n, len(free)))  # distinct cells: no stacking
        self.turn = 1
        self.caught = 0
        self.state = "play"  # play | won | lost
        self.message = "Catch every alien. Don't let them catch you!"

    def _free(self, p: Vec) -> bool:
        return 0 <= p.x < self.w and 0 <= p.y < self.h and p not in self.walls

    def _alien_step(self, a: Vec, others: set[Vec]) -> Vec:
        """Grid sight: chase when close, with an occasional random fakeout."""
        dx, dy = self.player.x - a.x, self.player.y - a.y
        if abs(dx) <= self.sight and abs(dy) <= self.sight and self.rng.random() >= self.fakeout:
            if abs(dx) >= abs(dy):
                d = Vec((dx > 0) - (dx < 0), 0)
            else:
                d = Vec(0, (dy > 0) - (dy < 0))
        else:
            d = self.rng.choice(CARDINALS)
        new = a + d
        return new if self._free(new) and new not in others else a

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("escape", "q"):
            self.app.pop(self)
            return True
        if self.state != "play":
            if ev in ("y", "enter", "r"):
                self.reset()
            elif ev == "n":
                self.app.pop(self)
            return True
        d = KEY_DIRS.get(str(ev))
        if d is None:
            self.message = "Move with WASD / arrows."
            return True  # invalid keys no longer cost a turn
        new = self.player + d
        if not self._free(new):
            self.message = "Bump."
            return True
        self.player = new
        if new in self.aliens:
            self.aliens.remove(new)
            self.caught += 1
            self.message = f"Caught one! {len(self.aliens)} left."
            if not self.aliens:
                self.state = "won"
                self.message = f"You caught them all in {self.turn} turns!"
                return True
        moved: list[Vec] = []
        for a in self.aliens:
            nxt = self._alien_step(a, set(moved) | set(self.aliens) - {a})
            if nxt == self.player:
                self.state = "lost"
                self.message = f"An alien got you on turn {self.turn}."
            moved.append(nxt)
        self.aliens = moved
        self.turn += 1
        return True

    def draw(self, s: Surface) -> None:
        th = theme()
        bw, bh = self.w * 2 + 2, self.h + 2
        r = Rect(0, 0, s.width, s.height).centered(bw, bh + 4)
        inner = panel(s, Rect(r.x, r.y, bw, bh), f"Alien Chase · turn {self.turn}", focus=True)
        inner.fill(" ", GROUND)
        for y in range(self.h):
            for x in range(self.w):
                p = Vec(x, y)
                if p in self.walls:
                    inner.text(x * 2, y, WALL)
                elif p == self.player:
                    inner.text(x * 2, y, PLAYER)
                elif p in self.aliens:
                    inner.text(x * 2, y, ALIEN)
                else:
                    inner.text(x * 2, y, "· ", GROUND)
        st = {"won": th.good, "lost": th.bad}.get(self.state, th.text)
        s.aligned(r.y + bh, self.message, st)
        s.aligned(r.y + bh + 1, f"caught {self.caught}   aliens left {len(self.aliens)}", th.muted)
        if self.state != "play":
            s.aligned(r.y + bh + 2, "Play again? [y/n]", th.accent)
        key_hints(s, s.height - 1, [("wasd", "move"), ("esc", "back")], 1)
