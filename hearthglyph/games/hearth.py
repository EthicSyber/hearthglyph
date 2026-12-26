"""Ember Hearth: a match-three puzzle that feeds a fire.

    hearthglyph hearth

Swap two neighbouring pieces to line up three or more of a kind; they catch fire and burn away,
the pieces above drop into their place, and new ones tumble in from the top. A line that forms
as they fall burns too, a chain worth more each time. Everything burnt feeds the hearth: fill it
before the moves run out and it flares, the level rises and the moves fill up again.

Bigger matches leave something behind:

- **four in a line** make a *brand*, which burns its whole row (or column) when it burns;
- **an L or a T** makes a *firepot*, which bursts and burns everything around it;
- **five in a line** make a *blaze*: swap it with any piece and every piece of that kind burns.

Keys: the arrows move, enter or space picks a piece up, an arrow then swaps it with that
neighbour (enter again puts it down), ``h`` shows a move, Esc leaves. The best score is kept.
"""
from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from ..errors import HearthglyphException, HearthValueError
from ..term import Key, Rect, Scene, Surface, key_hints, panel
from ..term import current_theme as theme
from ..term.motion import Shake, reduce_motion
from ..term.store import Store, data_dir
from . import options
from .fall import FLAME, FLICKER, tint

__all__ = ["Gem", "HearthGame", "HearthScene", "KINDS", "SIZE", "MOVES", "SWAP_TIME", "BURN_TIME", "FALL_TIME",
           "target_for", "hearth"]

SIZE = 8
MOVES = 25
SWAP_TIME = 0.16
BURN_TIME = 0.35
FALL_TIME = 0.07                 # seconds a piece takes to fall one place
FLARE_TIME = 1.2

#: The kinds of piece: (name, symbol, colour).
KINDS = (("kindling", "╳", "#c98a4a"), ("coal", "■", "#b0503a"), ("ember", "◆", "#ff8a3a"),
         ("flame", "▲", "#ffd27a"), ("rune", "✦", "#b48cff"), ("spirit", "●", "#6ad0ff"))


def target_for(level: int) -> int:
    """How many pieces the hearth takes to fill at ``level``."""
    return 60 + 20 * (level - 1)


@dataclass
class Gem:
    """A piece: its kind (an index into :data:`KINDS`) and what it carries, if anything:
    ``"brand-row"``, ``"brand-col"``, ``"firepot"`` or ``"blaze"`` (a blaze has no kind of its
    own, ``kind`` -1)."""

    kind: int
    special: str = ""


class HearthGame:
    """The rules, without the screen. :meth:`swap` tries a move; :meth:`tick` moves time on
    through swapping, burning and falling; what happens is added to :attr:`events`.

    ``kinds`` is how many of :data:`KINDS` are on the board, or kinds of your own as
    ``(name, symbol, colour)``: fewer kinds make more lines (from 3 to 8).

    :raises HearthValueError: for fewer than three kinds, or more than eight
    """

    def __init__(self, seed: int | None = None, kinds: "int | Sequence[tuple[str, str, str]]" = len(KINDS)):
        self.rng = random.Random(seed)
        pieces = tuple(KINDS[:kinds]) if isinstance(kinds, int) else tuple(tuple(k) for k in kinds)
        if not 3 <= len(pieces) <= 8 or (isinstance(kinds, int) and kinds > len(KINDS)):
            raise HearthValueError(f"a match-three board needs 3 to 8 kinds of piece, got {len(pieces)}")
        for p in pieces:
            if len(p) != 3 or len(str(p[1])) != 1:
                raise HearthValueError(f"a kind of piece is (name, one symbol, colour), got {p!r}")
        self.pieces = pieces                   # (name, symbol, colour) for each kind
        self.kinds = len(pieces)
        self.level = 1
        self.score = 0
        self.moves = MOVES
        self.heat = 0                          # pieces fed to the hearth this level
        self.chain = 0
        self.state = "idle"                    # idle, swap, unswap, burn, fall, flare, over
        self.clock = 0.0
        self.swapping: tuple[tuple[int, int], tuple[int, int]] | None = None
        self.burning: set[tuple[int, int]] = set()
        self.drops: dict[tuple[int, int], int] = {}     # where a piece is now: how far it fell
        self._made: list[tuple[tuple[int, int], Gem]] = []
        self._spent: set[tuple[int, int]] = set()
        self.events: list[tuple] = []
        self.board = self._fresh()

    # ------------------------------------------------------------------ the board
    def _random(self) -> Gem:
        return Gem(self.rng.randrange(self.kinds))

    def _fresh(self) -> list[list[Gem]]:
        while True:
            board = [[None] * SIZE for _ in range(SIZE)]
            for y in range(SIZE):
                for x in range(SIZE):
                    choices = list(range(self.kinds))
                    if x >= 2 and board[y][x - 1].kind == board[y][x - 2].kind:
                        choices.remove(board[y][x - 1].kind)
                    if y >= 2 and board[y - 1][x].kind == board[y - 2][x].kind and board[y - 1][x].kind in choices:
                        choices.remove(board[y - 1][x].kind)
                    board[y][x] = Gem(self.rng.choice(choices))
            self.board = board
            if self.hint() is not None:
                return board

    def at(self, x: int, y: int) -> Gem:
        return self.board[y][x]

    def runs(self) -> list[list[tuple[int, int]]]:
        """Every line of three or more of a kind, as its cells (a blaze matches nothing)."""
        found = []
        for horizontal in (True, False):
            for a in range(SIZE):
                b = 0
                while b < SIZE:
                    cells = [(b, a)] if horizontal else [(a, b)]
                    kind = self._kind(*cells[0])
                    c = b + 1
                    while c < SIZE and kind >= 0 and self._kind(*((c, a) if horizontal else (a, c))) == kind:
                        cells.append((c, a) if horizontal else (a, c))
                        c += 1
                    if len(cells) >= 3 and kind >= 0:
                        found.append(cells)
                    b = c
        return found

    def _kind(self, x: int, y: int) -> int:
        g = self.board[y][x]
        return -1 if g is None else g.kind

    def hint(self) -> tuple[tuple[int, int], tuple[int, int]] | None:
        """A swap that makes a match (a blaze swapped with anything counts), or None."""
        for y in range(SIZE):
            for x in range(SIZE):
                for dx, dy in ((1, 0), (0, 1)):
                    nx, ny = x + dx, y + dy
                    if nx >= SIZE or ny >= SIZE:
                        continue
                    if self.board[y][x].special == "blaze" or self.board[ny][nx].special == "blaze":
                        return (x, y), (nx, ny)
                    self._exchange((x, y), (nx, ny))
                    ok = bool(self.runs())
                    self._exchange((x, y), (nx, ny))
                    if ok:
                        return (x, y), (nx, ny)
        return None

    def _exchange(self, a: tuple[int, int], b: tuple[int, int]) -> None:
        (ax, ay), (bx, by) = a, b
        self.board[ay][ax], self.board[by][bx] = self.board[by][bx], self.board[ay][ax]

    # ------------------------------------------------------------------ moves
    def swap(self, a: tuple[int, int], b: tuple[int, int]) -> bool:
        """Try swapping two neighbours. True if it starts (it may still swap back if it makes no
        match); False if it can't be tried now."""
        if self.state != "idle" or abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1:
            return False
        if not all(0 <= v < SIZE for v in (*a, *b)):
            return False
        self._exchange(a, b)
        self.swapping, self.state, self.clock = (a, b), "swap", 0.0
        self.events.append(("swap", a, b))
        return True

    def tick(self, dt: float) -> None:
        """Move time on by ``dt`` seconds."""
        if self.state in ("idle", "over"):
            return
        self.clock += dt
        if self.state == "swap" and self.clock >= SWAP_TIME:
            self._swapped()
        elif self.state == "unswap" and self.clock >= SWAP_TIME:
            self.swapping, self.state = None, "idle"
        elif self.state == "burn" and self.clock >= BURN_TIME:
            self._burnt()
        elif self.state == "fall" and self.clock >= FALL_TIME * max([1, *self.drops.values()]):
            self.drops = {}
            self._resolve()
        elif self.state == "flare" and self.clock >= FLARE_TIME:
            self.state = "idle"

    def _swapped(self) -> None:
        a, b = self.swapping
        ga, gb = self.at(*a), self.at(*b)
        burn: set[tuple[int, int]] = set()
        if ga.special == "blaze" or gb.special == "blaze":         # a blaze: every piece of the other's kind
            other = gb if ga.special == "blaze" else ga
            kind = other.kind if other.special != "blaze" else self.rng.randrange(self.kinds)
            burn = {(x, y) for y in range(SIZE) for x in range(SIZE) if self.board[y][x].kind == kind}
            burn |= {a, b}
            self._spent = {a if ga.special == "blaze" else b}       # this blaze has done its burning
            self.events.append(("blaze", kind))
        runs = self.runs()
        if not runs and not burn:
            self._exchange(a, b)                                       # no match: back it goes
            self.state, self.clock = "unswap", 0.0
            self.events.append(("miss", a, b))
            return
        self.moves -= 1
        self.chain = 0
        self._start_burn(runs, burn, moved=(b, a))

    def _start_burn(self, runs: list[list[tuple[int, int]]], extra: set[tuple[int, int]],
                    moved: tuple[tuple[int, int], ...] = ()) -> None:
        cells = set(extra)
        made: list[tuple[tuple[int, int], Gem]] = []
        for group in self._groups(runs):
            cells |= group["cells"]
            special = group["special"]
            if special:
                spot = next((m for m in moved if m in group["cells"]), min(group["cells"]))
                kind = -1 if special == "blaze" else self.at(*spot).kind
                made.append((spot, Gem(kind, special)))
        cells = self._spread(cells)
        self._spent = set()
        for spot, gem in made:                       # what a big match leaves isn't burnt itself
            cells.discard(spot)
        self.burning = cells
        self._made = made
        self.state, self.clock = "burn", 0.0
        self.events.append(("burn", sorted(cells), self.chain, [g.special for _, g in made]))

    def _groups(self, runs: list[list[tuple[int, int]]]) -> list[dict]:
        """Join crossing lines of one kind; say what each group leaves behind."""
        groups: list[dict] = []
        for run in runs:
            horizontal = run[0][1] == run[-1][1]
            joined = None
            for g in groups:
                if g["cells"] & set(run) and self.at(*run[0]).kind == g["kind"]:
                    joined = g
                    break
            if joined:
                joined["cells"] |= set(run)
                joined["dirs"].add(horizontal)
                joined["longest"] = max(joined["longest"], len(run))
            else:
                groups.append({"cells": set(run), "dirs": {horizontal}, "longest": len(run),
                               "kind": self.at(*run[0]).kind, "row": horizontal})
        for g in groups:
            if g["longest"] >= 5:
                g["special"] = "blaze"
            elif len(g["dirs"]) == 2:
                g["special"] = "firepot"
            elif g["longest"] == 4:
                g["special"] = "brand-row" if g["row"] else "brand-col"
            else:
                g["special"] = ""
        return groups

    def _spread(self, cells: set[tuple[int, int]]) -> set[tuple[int, int]]:
        """Burning brands and firepots set more alight, and those set more, until nothing new."""
        todo, done = list(cells), set(cells)
        while todo:
            x, y = todo.pop()
            g = self.board[y][x]
            more: list[tuple[int, int]] = []
            if g.special == "brand-row":
                more = [(i, y) for i in range(SIZE)]
            elif g.special == "brand-col":
                more = [(x, i) for i in range(SIZE)]
            elif g.special == "firepot":
                more = [(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                        if 0 <= x + dx < SIZE and 0 <= y + dy < SIZE]
            elif g.special == "blaze" and (x, y) not in self._spent:
                kind = self.rng.randrange(self.kinds)
                more = [(i, j) for j in range(SIZE) for i in range(SIZE) if self.board[j][i].kind == kind]
            if g.special:
                self.events.append(("special", g.special, (x, y)))
            for c in more:
                if c not in done:
                    done.add(c)
                    todo.append(c)
        return done

    def _burnt(self) -> None:
        n = len(self.burning)
        self.score += n * 10 * (self.chain + 1) * self.level
        self.heat += n
        for x, y in self.burning:
            self.board[y][x] = None
        for (x, y), gem in self._made:
            self.board[y][x] = gem
        self._made = []
        self.burning = set()
        self._fall()

    def _fall(self) -> None:
        """Pieces drop into the gaps; new ones come in from the top."""
        self.drops = {}
        for x in range(SIZE):
            kept = [(y, self.board[y][x]) for y in range(SIZE) if self.board[y][x] is not None]
            missing = SIZE - len(kept)
            # new pieces start above the top, in a stack, so they tumble in after the rest
            column = [(i - missing, self._random()) for i in range(missing)] + kept
            for y, (old_y, gem) in enumerate(column):
                if old_y != y:
                    self.drops[(x, y)] = y - old_y
                self.board[y][x] = gem
        self.state, self.clock = "fall", 0.0
        self.events.append(("fall", dict(self.drops)))

    def _resolve(self) -> None:
        runs = self.runs()
        if runs:
            self.chain += 1
            self._start_burn(runs, set())
            return
        if self.heat >= target_for(self.level):                  # the hearth flares
            self.heat = 0
            self.level += 1
            self.moves = MOVES
            self.score += 500 * (self.level - 1)
            self.state, self.clock = "flare", 0.0
            self.events.append(("flare", self.level))
            return
        if self.moves <= 0:
            self.state = "over"
            self.events.append(("over",))
            return
        if self.hint() is None:                                  # nothing to do: shake them up
            self.board = self._fresh()
            self.events.append(("shuffle",))
        self.state = "idle"


# ------------------------------------------------------------------ the screen
TILE_W, TILE_H = 4, 2


class HearthScene(Scene):
    """Ember Hearth, played. ``seed`` fixes the pieces; ``folder`` keeps the best score."""

    animated = True

    def __init__(self, seed: int | None = None, folder: Any = None, back: Callable[[], Any] | None = None,
                 music: bool = True, make: Callable[[], HearthGame] | None = None, title: str = "Ember Hearth",
                 name: str = "hearth"):
        # ``make`` makes the game (pieces of your own); ``title`` heads the board; ``name`` keeps its best
        self.make, self.title, self.name = make, title, name
        self.game = make() if make is not None else HearthGame(seed)
        self.folder = folder
        self.back = back
        self.music = music
        self.cursor = (SIZE // 2, SIZE // 2)
        self.held: tuple[int, int] | None = None
        self.shown_hint: tuple | None = None
        self.shake = Shake(max_x=2, max_y=1, decay=2.5)
        self.sparks: list[list[float]] = []      # x, y, vx, vy, life
        self.rng = random.Random(seed)
        self.t = 0.0
        self.best = self._best()
        self.saved = False
        self.flash = ""

    def _store(self) -> Store:
        return Store("hearthglyph", kind="progress", folder=self.folder if self.folder is not None
                     else data_dir("hearthglyph"))

    def _best(self) -> int:
        try:
            return int(self._store().load(self.name, default={}).get("best", 0))
        except HearthglyphException:
            return 0

    def on_enter(self) -> None:
        if self.music:
            options.play_music(self.app, "cards")

    def leave(self) -> None:
        if self.back is not None:
            self.back()
        else:
            self.app.pop(self)

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        g = self.game
        k = str(ev)
        if k == "escape":
            self.leave()
            return True
        if g.state == "over":
            if k in ("enter", "space", " "):
                self.app.replace(HearthScene(folder=self.folder, back=self.back, music=False, make=self.make,
                                             title=self.title, name=self.name))
            return True
        moves = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
        if k in moves:
            dx, dy = moves[k]
            x, y = self.cursor
            to = (max(0, min(SIZE - 1, x + dx)), max(0, min(SIZE - 1, y + dy)))
            if self.held is not None and to != self.held:
                if g.swap(self.held, to):
                    self.cursor, self.held = to, None
            else:
                self.cursor = to
        elif k in ("enter", "space", " "):
            self.held = None if self.held is not None else self.cursor
        elif k == "h":
            self.shown_hint = g.hint()
        else:
            return False
        self.shown_hint = None if k != "h" else self.shown_hint
        return True

    def update(self, dt: float) -> None:
        self.t += dt
        self.shake.update(dt)
        for s in self.sparks:
            s[0] += s[2] * dt
            s[1] += s[3] * dt
            s[3] += 9 * dt
            s[4] -= dt
        self.sparks = [s for s in self.sparks if s[4] > 0]
        self.game.tick(dt)
        self._react()

    def _react(self) -> None:
        for ev in self.game.events:
            kind = ev[0]
            if kind == "swap":
                options.play("whoosh", volume=0.35)
            elif kind == "miss":
                options.play("thud", volume=0.4)
                self.shake.add(0.1)
            elif kind == "burn":
                options.play("hiss", pitch=min(7, 2 * ev[2]))
                for x, y in ev[1]:
                    for _ in range(2 if not reduce_motion() else 0):
                        self._spark(x + 0.5, y + 0.5)
                if any(ev[3]):
                    options.play("chime", volume=0.6)
            elif kind == "special":
                options.play("explosion" if ev[1] == "firepot" else "zap", volume=0.6)
                self.shake.add(0.25 if ev[1] == "firepot" else 0.15)
            elif kind == "blaze":
                options.play("powerup")
                self.shake.add(0.3)
            elif kind == "flare":
                options.play("win")
                self.flash = f"The hearth flares! Level {ev[1]}"
            elif kind == "shuffle":
                self.flash = "No moves left: shaken up"
            elif kind == "over":
                options.play("hurt")
                self._finish()
        self.game.events.clear()

    def _spark(self, x: float, y: float) -> None:
        r = self.rng
        self.sparks.append([x, y, r.uniform(-3, 3), r.uniform(-7, -2), r.uniform(0.3, 0.7)])

    def _finish(self) -> None:
        if self.saved:
            return
        self.saved = True
        if self.game.score > self.best:
            self.best = self.game.score
            try:
                store = self._store()
                store.save(self.name, {**store.load(self.name, default={}), "best": self.best})
            except HearthglyphException:
                pass

    # ------------------------------------------------------------------ draw
    def _offsets(self) -> dict[tuple[int, int], tuple[float, float]]:
        """Where each moving piece is drawn, in tiles off its place."""
        g = self.game
        out: dict[tuple[int, int], tuple[float, float]] = {}
        if g.state in ("swap", "unswap") and g.swapping:
            (ax, ay), (bx, by) = g.swapping
            left = 1 - min(1.0, g.clock / SWAP_TIME)          # each slides from the other's place to its own
            out[(ax, ay)] = ((bx - ax) * left, (by - ay) * left)
            out[(bx, by)] = ((ax - bx) * left, (ay - by) * left)
        elif g.state == "fall":
            for (x, y), d in g.drops.items():
                fallen = min(d, g.clock / FALL_TIME)
                out[(x, y)] = (0.0, -(d - fallen))
        return out

    def _tile(self, s: Surface, px: int, py: int, gem: Gem, here: bool, held: bool, burn: float | None,
              phase: int) -> None:
        if gem is None:
            return
        if burn is not None:                                       # burning: through the flames to ash
            stage = min(len(FLAME) - 1, int(burn * len(FLAME)))
            sym = "✶" if gem.special == "blaze" else self.game.pieces[gem.kind][1]
            heat = tint(FLAME[min(stage + 2, len(FLAME) - 1)], 0.55 - 0.08 * stage)
            lick = (int(self.t * 14) + phase) % 2 and not reduce_motion()
            if stage < 4:                                          # flames lick up off the piece
                s.text(px, py, " ▲ ▲" if lick else "▲ ▲ ", f"bold {FLAME[stage]} on {heat}")
                s.text(px, py + 1, f" {sym}{sym} ", f"bold {FLAME[stage + 1]} on {heat}")
            else:                                                  # and leave a little ash
                s.text(px, py, "    ", f"on {heat}")
                s.text(px, py + 1, " ·· " if stage == 4 else "    ", f"#8a6a5a on {heat}")
            return
        if gem.special == "blaze":
            hue = FLAME[int(self.t * 10 + phase) % 3]
            top, bottom, style = "✶✶✶✶", "✶✶✶✶", f"bold {hue} on #5a1a0a"
        else:
            _, sym, colour = self.game.pieces[gem.kind]
            glow = 0.32 + 0.06 * math.sin(self.t * 4 + phase) if not reduce_motion() else 0.32
            bg = tint(colour, glow)
            if held:
                bg = tint(colour, 0.6)
            style = f"bold {colour} on {bg}"
            top = bottom = f" {sym}{sym} "
            if gem.special.startswith("brand"):
                top = f"━{sym}{sym}━" if gem.special == "brand-row" else f"┃{sym}{sym}┃"
                bottom = top
            elif gem.special == "firepot":
                top, bottom = f"╭{sym}{sym}╮", f"╰{sym}{sym}╯"
        s.text(px, py, top, style)
        s.text(px, py + 1, bottom, style)
        if here:
            s.text(px - 1, py, "▐", "#ffd27a")
            s.text(px + TILE_W, py, "▌", "#ffd27a")
            s.text(px - 1, py + 1, "▐", "#ffd27a")
            s.text(px + TILE_W, py + 1, "▌", "#ffd27a")

    def draw(self, s: Surface) -> None:
        th = theme()
        g = self.game
        W, H = s.width, s.height
        dx, dy = self.shake.offset()
        bw, bh = SIZE * (TILE_W + 1) + 3, SIZE * TILE_H + 2
        ox = max(0, (W - bw - 26) // 2) + dx
        oy = max(0, (H - 1 - bh) // 2) + dy
        panel(s, Rect(ox, oy, bw, bh), self.title, focus=True)
        offs = self._offsets()
        burn = min(1.0, g.clock / BURN_TIME) if g.state == "burn" else None
        for y in range(SIZE):
            for x in range(SIZE):
                gem = g.board[y][x]
                ox2, oy2 = offs.get((x, y), (0.0, 0.0))
                fy = y + oy2
                if fy < -0.5:
                    continue                                       # still above the top
                px = ox + 2 + round((x + ox2) * (TILE_W + 1))
                py = oy + 1 + round(fy * TILE_H)
                self._tile(s, px, py, gem, (x, y) == self.cursor and g.state != "over",
                           (x, y) == self.held, burn if (x, y) in g.burning else None, x * 3 + y * 5)
        if self.shown_hint:
            for hx, hy in self.shown_hint:
                s.text(ox + 2 + hx * (TILE_W + 1) + 1, oy + 1 + hy * TILE_H + TILE_H - 1, "··", "bold #ffffff")
        for sx, sy, _, _, life in self.sparks:
            px, py = ox + 2 + int(sx * (TILE_W + 1)), oy + 1 + int(sy * TILE_H)
            if ox < px < ox + bw - 1 and oy < py < oy + bh - 1 and (px - ox - 2) % (TILE_W + 1) == TILE_W:
                s.text(px, py, "•" if life > 0.3 else "·", self.rng.choice(FLAME[:3]))
        side = Rect(ox + bw + 2, oy, 24, bh)
        if side.x + side.w <= W:
            info = panel(s, side, "The hearth", focus=False)
            target = target_for(g.level)
            lines = [(f"score {g.score:,}", th.accent), (f"best  {max(self.best, g.score):,}", th.text),
                     (f"level {g.level}", th.text), (f"moves {g.moves}", th.text), ("", th.text),
                     (f"fed {min(g.heat, target)} of {target}", th.muted)]
            for i, (text, style) in enumerate(lines):
                info.text(0, i, text, style)
            tall = max(3, info.height - len(lines) - 2)
            full = g.heat / target
            for i in range(tall):                                  # the hearth, filling from the bottom
                lit = (tall - i) / tall <= full
                row = len(lines) + 1 + i
                if not lit:
                    info.text(2, row, "        ", "on #1e1410")
                    continue
                hue = FLAME[min(2, (tall - i) * 3 // (tall + 1))]          # white-hot at the bottom
                for c in range(4):                                 # embers glowing, each flickering
                    f = FLICKER[(c * 7 + i * 3 + int(self.t * 9)) % len(FLICKER)] if not reduce_motion() else FLICKER[0]
                    info.text(2 + 2 * c, row, f, f"{hue} on {tint(hue, 0.35)}")
            if g.state == "flare" or (full >= 1 and g.state != "over"):
                info.text(0, info.height - 1, "it flares!", "bold #ffd27a")
        if self.flash and g.state in ("flare", "idle") and g.state != "over":
            s.text(ox + 2, oy + bh, self.flash[:bw], "#ffd27a")
            if g.state == "idle" and self.flash.startswith("The hearth"):
                self.flash = ""
        if g.state == "over":
            r = Rect(0, 0, W, H).centered(min(34, W), min(7, H))
            box = panel(s, r, "The fire's out", focus=True)
            box.text(0, 0, f"Score {g.score:,}", th.accent)
            box.text(0, 1, f"Best  {max(self.best, g.score):,}", th.text)
            box.text(0, 2, f"Level {g.level}", th.text)
            box.text(0, 4, "enter: again · esc: leave", th.muted)
        key_hints(s, H - 1, [("↑↓←→", "move"), ("⏎", "pick up"), ("then ←→↑↓", "swap"), ("h", "a move"),
                             ("esc", "leave")], 1)


def hearth(seed: int | None = None, folder: Any = None) -> HearthScene:
    """Ember Hearth."""
    return HearthScene(seed, folder)
