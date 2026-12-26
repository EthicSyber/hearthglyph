"""Ember Fall: a falling-block puzzle that burns.

    hearthglyph fall

Pieces of kindling fall into a pit ten wide; move and turn them as they fall and fill whole
rows. A full row catches fire and burns away, and the rows above drop into its place. Some
pieces carry a **cinder**, a glowing cell: when a row with a cinder in it burns, the cinder
detonates, blasting the cells around it away too. What's left above a blast settles into the
gaps, and if that fills another row, it burns as well, a chain worth more each time.

Now and then a **brand** falls, a piece of five cells (a cross, an arch, a hook) to find room
for. Every ten rows burned the level rises and the pieces fall faster. The game ends when a
piece can't come in at the top.

Keys: ←→ move, ↑ or ``x`` turn clockwise, ``z`` anticlockwise, ↓ drops faster, space drops at
once, ``c`` holds the piece for later (once a piece), ``p`` pauses, Esc leaves. The best score
is kept.
"""
from __future__ import annotations

import math
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..errors import HearthglyphException, HearthValueError
from ..term import Key, Rect, Scene, Surface, key_hints, panel
from ..term import current_theme as theme
from ..term.motion import Shake, reduce_motion
from ..term.store import Store, data_dir
from . import options

__all__ = ["Piece", "FallGame", "FallScene", "SHAPES", "BRANDS", "WIDTH", "HEIGHT", "BURN_TIME", "BLAST_TIME",
           "speed_for", "fall", "tint", "FLICKER"]

WIDTH, HEIGHT = 10, 20
HIDDEN = 2                       # rows above the top where pieces come in
BURN_TIME = 0.45                 # seconds a full row takes to burn away
BLAST_TIME = 0.3                 # seconds a cinder's blast shows
LOCK_TIME = 0.5                  # seconds a piece rests before it's set
LOCK_MOVES = 15                  # moves that put off setting it, at most
CINDER_CHANCE = 0.22
LAND_TIME = 0.3                  # seconds a piece glows as it lands
#: How a burning cell's glow looks, frame by frame: shading over a dark-tinted background, so it
#: seems lit from inside and flickers.
FLICKER = ("▒▒", "▒▓", "▓▒", "▒▒", "░▒", "▒░", "▓▓", "▒▒")


def tint(colour: str, k: float) -> str:
    """``colour`` (``#rrggbb``) darkened to ``k`` of itself (or brightened, above 1)."""
    r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v * k))) for v in (r, g, b))

#: The pieces of kindling: (cells on an n×n grid, n, colour).
SHAPES = {
    "spar": ([(0, 1), (1, 1), (2, 1), (3, 1)], 4, "#ffb347"),
    "log": ([(0, 0), (1, 0), (0, 1), (1, 1)], 2, "#d98c3a"),
    "fork": ([(1, 0), (0, 1), (1, 1), (2, 1)], 3, "#e2603a"),
    "twig": ([(1, 0), (2, 0), (0, 1), (1, 1)], 3, "#c9a227"),
    "gnarl": ([(0, 0), (1, 0), (1, 1), (2, 1)], 3, "#b5442e"),
    "crook": ([(0, 0), (0, 1), (1, 1), (2, 1)], 3, "#e8853f"),
    "hook": ([(2, 0), (0, 1), (1, 1), (2, 1)], 3, "#f2c063"),
}
#: The brands: pieces of five cells that fall now and then.
BRANDS = {
    "cross": ([(1, 0), (0, 1), (1, 1), (2, 1), (1, 2)], 3, "#ff6b4a"),
    "arch": ([(0, 0), (2, 0), (0, 1), (1, 1), (2, 1)], 3, "#ff8f5a"),
    "pothook": ([(0, 0), (0, 1), (0, 2), (1, 2), (2, 2)], 3, "#ffa35a"),
}
ALL = {**SHAPES, **BRANDS}
KICKS = ((0, 0), (-1, 0), (1, 0), (0, -1), (-2, 0), (2, 0), (0, 1))
LINE_SCORE = (0, 100, 300, 500, 800, 1100)


def speed_for(level: int) -> float:
    """Seconds a piece takes to fall a row at ``level``."""
    return max(0.05, 0.8 * 0.85 ** (level - 1))


def _turn(cells: list[tuple[int, int]], n: int, times: int) -> list[tuple[int, int]]:
    for _ in range(times % 4):
        cells = [(n - 1 - y, x) for x, y in cells]
    return cells


@dataclass
class Piece:
    """A falling piece: its kind, which way it's turned (0-3), where its grid's corner is, and
    which of its cells (if any) is a cinder."""

    kind: str
    turn: int = 0
    x: int = 3
    y: int = 0
    cinder: int | None = None
    shape: tuple | None = field(default=None, repr=False, compare=False)   # (cells, n, colour); a built-in by kind

    @property
    def form(self) -> tuple:
        """``(cells, n, colour)``: its own shape, or the built-in one of its kind."""
        return self.shape if self.shape is not None else ALL[self.kind]

    def cells(self, turn: int | None = None, x: int | None = None, y: int | None = None) -> list[tuple[int, int, bool]]:
        """Its cells on the board, ``(x, y, cinder)``."""
        base, n, _ = self.form
        turned = _turn(list(base), n, self.turn if turn is None else turn)
        ox, oy = (self.x if x is None else x), (self.y if y is None else y)
        return [(ox + cx, oy + cy, i == self.cinder) for i, (cx, cy) in enumerate(turned)]

    @property
    def colour(self) -> str:
        return self.form[2]


@dataclass
class Cell:
    colour: str
    cinder: bool = False


@dataclass
class FallGame:
    """The rules, without the screen: a board, the piece falling, the ones to come, the score.
    :meth:`tick` moves time on; what happens (a row burning, a cinder going off) is added to
    :attr:`events` for the screen to show and sound.

    Pieces of your own: ``shapes`` and ``brands`` as :data:`SHAPES` (a name for each, its cells
    on an n×n grid, n, its colour); brands come one in every other bag of shapes, and none if
    ``brands`` is empty. ``cinders`` is the chance a piece carries a cinder.

    :raises HearthValueError: for no shapes, or a piece whose cells don't fit its grid
    """

    seed: int | None = None
    level: int = 1
    board: list = field(default_factory=lambda: [[None] * WIDTH for _ in range(HEIGHT + HIDDEN)])
    score: int = 0
    rows: int = 0
    over: bool = False
    shapes: dict | None = None
    brands: dict | None = None
    cinders: float = CINDER_CHANCE

    def __post_init__(self) -> None:
        self.shapes = dict(SHAPES if self.shapes is None else self.shapes)
        self.brands = dict(BRANDS if self.brands is None else self.brands)
        if not self.shapes:
            raise HearthValueError("a falling-block game needs at least one shape")
        for name, form in {**self.shapes, **self.brands}.items():
            try:
                cells, n, colour = form
                ok = bool(cells) and 1 <= int(n) <= 5 and all(0 <= x < n and 0 <= y < n for x, y in cells)
            except (TypeError, ValueError):
                ok = False
            if not ok:
                raise HearthValueError(f"the piece {name!r} doesn't fit its grid",
                                       hint="cells are (x, y) pairs from 0 to n-1, with n from 1 to 5")
        if not 0 <= self.cinders <= 1:
            raise HearthValueError(f"cinders is a chance from 0 to 1, got {self.cinders!r}")
        self.rng = random.Random(self.seed)
        self.bag: list[str] = []
        self.bags = 0
        self.queue: list[Piece] = [self._draw() for _ in range(3)]
        self.held: Piece | None = None
        self.held_this_piece = False
        self.piece: Piece | None = None
        self.fall_clock = 0.0
        self.lock_clock = 0.0
        self.lock_moves = 0
        self.burning: list[int] = []         # rows on fire
        self.blasts: list[tuple[int, int]] = []   # cinders going off
        self._ash: list[int] = []            # burnt rows waiting for the blast to finish
        self.anim = 0.0                      # seconds into the burning or the blast
        self.chain = 0
        self.events: list[tuple] = []
        self.soft = False
        self._hard = False
        self._next_piece()

    # ------------------------------------------------------------------ pieces
    def _draw(self) -> Piece:
        if not self.bag:
            self.bag = list(self.shapes)
            self.rng.shuffle(self.bag)
            self.bags += 1
            if self.bags % 2 == 0 and self.brands:       # a brand in every other bag
                self.bag.insert(self.rng.randrange(len(self.bag) + 1), self.rng.choice(list(self.brands)))
        kind = self.bag.pop()
        form = self.shapes.get(kind) or self.brands[kind]
        cinder = self.rng.randrange(len(form[0])) if self.rng.random() < self.cinders else None
        return Piece(kind, cinder=cinder, shape=tuple(form))

    def _start(self, piece: Piece) -> None:
        n = piece.form[1]
        piece.turn, piece.x, piece.y = 0, (WIDTH - n) // 2, 0
        self.piece = piece
        self.fall_clock = self.lock_clock = 0.0
        self.lock_moves = 0
        if not self.fits(piece.cells()):
            self.over = True
            self.events.append(("over",))

    def _next_piece(self) -> None:
        self.queue.append(self._draw())
        self._start(self.queue.pop(0))
        self.held_this_piece = False

    def fits(self, cells) -> bool:
        return all(0 <= x < WIDTH and y < HEIGHT + HIDDEN and (y < 0 or self.board[y][x] is None)
                   for x, y, _ in cells)

    def ghost(self) -> int:
        """How far the piece would drop."""
        p = self.piece
        d = 0
        while self.fits(p.cells(y=p.y + d + 1)):
            d += 1
        return d

    @property
    def busy(self) -> bool:
        """True while rows burn or cinders blast (the pieces wait)."""
        return bool(self.burning or self.blasts)

    # ------------------------------------------------------------------ moves
    def move(self, dx: int) -> bool:
        if self.over or self.busy or self.piece is None:
            return False
        p = self.piece
        if self.fits(p.cells(x=p.x + dx)):
            p.x += dx
            self._moved()
            return True
        return False

    def rotate(self, way: int = 1) -> bool:
        """Turn the piece (1 clockwise, -1 anticlockwise), nudging it off a wall or the stack if
        it must."""
        if self.over or self.busy or self.piece is None:
            return False
        p = self.piece
        turn = (p.turn + way) % 4
        for dx, dy in KICKS:
            if self.fits(p.cells(turn=turn, x=p.x + dx, y=p.y + dy)):
                p.turn, p.x, p.y = turn, p.x + dx, p.y + dy
                self._moved()
                return True
        return False

    def _moved(self) -> None:
        if not self.fits(self.piece.cells(y=self.piece.y + 1)) and self.lock_moves < LOCK_MOVES:
            self.lock_clock = 0.0
            self.lock_moves += 1

    def hard_drop(self) -> int:
        if self.over or self.busy or self.piece is None:
            return 0
        d = self.ghost()
        self.piece.y += d
        self.score += 2 * d
        self.events.append(("drop", d))
        self._hard = True
        self._lock()
        self._hard = False
        return d

    def hold(self) -> bool:
        if self.over or self.busy or self.held_this_piece or self.piece is None:
            return False
        out = self.piece
        if self.held is None:
            self.held = Piece(out.kind, cinder=out.cinder)
            self._next_piece()
        else:
            self.held, back = Piece(out.kind, cinder=out.cinder), self.held
            self._start(back)
        self.held_this_piece = True
        return True

    # ------------------------------------------------------------------ time
    def tick(self, dt: float) -> None:
        """Move time on by ``dt`` seconds."""
        if self.over:
            return
        if self.busy:
            self.anim += dt
            if self.burning and self.anim >= BURN_TIME:
                self._burnt()
            elif self.blasts and not self.burning and self.anim >= BLAST_TIME:
                self._blasted()
            return
        if self.piece is None:
            return
        step = speed_for(self.level) / (20 if self.soft else 1)
        self.fall_clock += dt
        while self.fall_clock >= step and self.piece is not None and not self.busy:
            self.fall_clock -= step
            p = self.piece
            if self.fits(p.cells(y=p.y + 1)):
                p.y += 1
                if self.soft:
                    self.score += 1
            else:
                break
        if self.piece is not None and not self.fits(self.piece.cells(y=self.piece.y + 1)):
            self.lock_clock += dt
            if self.lock_clock >= LOCK_TIME:
                self._lock()

    def _lock(self) -> None:
        p = self.piece
        for x, y, cinder in p.cells():
            if y >= 0:
                self.board[y][x] = Cell(p.colour, cinder)
        self.piece = None
        self.events.append(("lock", p.kind, [(x, y) for x, y, _ in p.cells()], self._hard))
        if all(y < HIDDEN for _, y, _ in p.cells()):              # set wholly above the pit: out
            self.over = True
            self.events.append(("over",))
            return
        self.chain = 0
        self._check()

    def _check(self) -> None:
        full = [y for y in range(HEIGHT + HIDDEN) if all(self.board[y])]
        if full:
            self.burning, self.anim = full, 0.0
            self.events.append(("burn", list(full), self.chain))
        else:
            self._next_piece()

    def _burnt(self) -> None:
        rows = self.burning
        n = len(rows)
        self.rows += n
        self.score += round(LINE_SCORE[min(n, 5)] * self.level * (1 + 0.5 * self.chain))
        self.blasts = [(x, y) for y in rows for x in range(WIDTH) if self.board[y][x].cinder]
        self.burning = []
        if self.blasts:
            self.anim = 0.0
            self.events.append(("blast", list(self.blasts)))
            for y in rows:                                # the burnt rows are ash now
                self.board[y] = [None] * WIDTH
            self._ash = rows
            return
        self._clear(rows)
        self._after()

    def _blasted(self) -> None:
        gone = 0
        cols: set[int] = set()
        for bx, by in self.blasts:
            for y in range(by - 1, by + 2):
                for x in range(bx - 1, bx + 2):
                    if 0 <= x < WIDTH and 0 <= y < HEIGHT + HIDDEN and self.board[y][x] is not None:
                        self.board[y][x] = None
                        gone += 1
                    if 0 <= x < WIDTH:
                        cols.add(x)
        self.score += 25 * gone * self.level
        self.blasts = []
        self._clear(self._ash)
        self._ash = []
        self._settle(cols)
        self._after()

    def _clear(self, rows: list[int]) -> None:
        """Take ``rows`` out; the rows above drop into their place."""
        keep = [r for i, r in enumerate(self.board) if i not in set(rows)]
        self.board = [[None] * WIDTH for _ in rows] + keep

    def _settle(self, cols: set[int]) -> None:
        """In each of ``cols``, what's above a gap falls into it."""
        for x in cols:
            stack = [self.board[y][x] for y in range(HEIGHT + HIDDEN) if self.board[y][x] is not None]
            for y in range(HEIGHT + HIDDEN):
                self.board[y][x] = None
            for i, cell in enumerate(reversed(stack)):
                self.board[HEIGHT + HIDDEN - 1 - i][x] = cell

    def _after(self) -> None:
        self.level = 1 + self.rows // 10
        self.chain += 1
        self._check()


# ------------------------------------------------------------------ the screen
@dataclass
class Spark:
    x: float
    y: float
    vx: float
    vy: float
    life: float
    colour: str


FLAME = ("#fff2b0", "#ffd27a", "#ff9a3a", "#e0502a", "#8a2a1a", "#3a1a12")


class FallScene(Scene):
    """Ember Fall, played. ``seed`` fixes the pieces; ``folder`` keeps the best score (the game
    data folder unless given)."""

    animated = True

    def __init__(self, seed: int | None = None, folder: Any = None, back: Callable[[], Any] | None = None,
                 music: bool = True, make: Callable[[], FallGame] | None = None, title: str = "Ember Fall",
                 name: str = "fall"):
        # ``make`` makes the game (pieces of your own); ``title`` heads the pit; ``name`` keeps its best
        self.make, self.title, self.name = make, title, name
        self.game = make() if make is not None else FallGame(seed)
        self.folder = folder
        self.back = back
        self.music = music
        self.paused = False
        self.shake = Shake(max_x=2, max_y=1, decay=2.2)
        self.sparks: list[Spark] = []
        self.rng = random.Random(seed)
        self.t = 0.0
        self.best = self._best()
        self.saved = False
        self.landed: set[tuple[int, int]] = set()
        self.land_t = 0.0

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
            options.play_music(self.app, "front")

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
        if g.over:
            if k in ("enter", "space", " "):
                self.app.replace(FallScene(folder=self.folder, back=self.back, music=False, make=self.make,
                                           title=self.title, name=self.name))
            elif k == "q":
                self.leave()
            return True
        if k == "p":
            self.paused = not self.paused
        elif self.paused:
            return True
        elif k in ("left", "right"):
            g.move(-1 if k == "left" else 1)
        elif k in ("up", "x"):
            if g.rotate(1):
                options.play("select", volume=0.4)
        elif k == "z":
            if g.rotate(-1):
                options.play("select", volume=0.4)
        elif k == "down":
            g.soft = True
            g.tick(speed_for(g.level) / 20 + 1e-6)
            g.soft = False
        elif k in ("space", " "):
            g.hard_drop()
        elif k == "c":
            g.hold()
        else:
            return False
        return True

    def update(self, dt: float) -> None:
        self.t += dt
        self.land_t = max(0.0, self.land_t - dt)
        self.shake.update(dt)
        for s in self.sparks:
            s.x += s.vx * dt
            s.y += s.vy * dt
            s.vy += 6 * dt
            s.life -= dt
        self.sparks = [s for s in self.sparks if s.life > 0]
        if not self.paused:
            self.game.tick(dt)
        self._react()                       # a key's drop can end it too

    def _react(self) -> None:
        g = self.game
        for ev in g.events:
            kind = ev[0]
            if kind == "lock":
                options.play("thud", volume=0.7 if ev[3] else 0.45)
                self.landed, self.land_t = set(ev[2]), LAND_TIME
                cells = set(ev[2])
                for x, y in ev[2]:                       # embers puff out from under it
                    if (x, y + 1) not in cells:
                        for _ in range(3 if ev[3] else 1):
                            self._spark(x + 0.5, y - HIDDEN + 0.9, up=None)
                if ev[3]:
                    self.shake.add(0.12)
            elif kind == "drop" and ev[1] > 2:
                options.play("whoosh", volume=0.5)
            elif kind == "burn":
                options.play("hiss", pitch=min(6, 2 * ev[2]))
                for y in ev[1]:
                    for x in range(WIDTH):
                        for _ in range(2):
                            self._spark(x + self.rng.random(), y - HIDDEN, up=True)
            elif kind == "blast":
                options.play("explosion")
                self.shake.add(0.35 + 0.15 * len(ev[1]))
                for x, y in ev[1]:
                    for _ in range(14):
                        self._spark(x + 0.5, y - HIDDEN + 0.5, up=False)
            elif kind == "over":
                options.play("hurt")
                self._finish()
        g.events.clear()

    def _spark(self, x: float, y: float, up: bool | None) -> None:
        """A spark: rising from a fire (``up``), flung from a blast (False), or puffed sideways
        as a piece lands (None)."""
        if reduce_motion() and len(self.sparks) > 30:
            return
        r = self.rng
        if up:
            vx, vy, life = r.uniform(-1.5, 1.5), r.uniform(-9, -4), r.uniform(0.4, 0.9)
        elif up is None:
            vx, vy, life = r.choice((-1, 1)) * r.uniform(2, 6), r.uniform(-3, -1), r.uniform(0.2, 0.45)
        else:
            vx, vy, life = r.uniform(-8, 8), r.uniform(-8, 4), r.uniform(0.4, 0.9)
        self.sparks.append(Spark(x, y, vx, vy, life, r.choice(FLAME[:4])))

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
    def ember(self, x: int, y: int, colour: str, lit: bool = False) -> tuple[str, str]:
        """How an ember cell looks now: its colour glowing through a dark tint of itself, the
        shading shifting so each one flickers on its own (the falling piece a little brighter)."""
        phase = (x * 7 + y * 13) % len(FLICKER)
        frame = FLICKER[(int(self.t * 6) + phase) % len(FLICKER)] if not reduce_motion() else "▒▒"
        return frame, f"{tint(colour, 1.15 if lit else 1.0)} on {tint(colour, 0.38 if lit else 0.3)}"

    def _cell(self, s: Surface, ox: int, oy: int, x: int, y: int, text: str, style: str) -> None:
        if y >= 0:
            s.text(ox + 1 + x * 2, oy + 1 + y, text, style)

    def draw(self, s: Surface) -> None:
        th = theme()
        g = self.game
        W, H = s.width, s.height
        dx, dy = self.shake.offset()
        bw, bh = WIDTH * 2 + 2, HEIGHT + 2
        ox = max(0, (W - bw - 26) // 2) + dx
        oy = max(0, (H - 1 - bh) // 2) + dy
        panel(s, Rect(ox, oy, bw, bh), self.title, focus=True)
        glow = 0.5 + 0.5 * math.sin(self.t * 8)
        cinder_style = "bold " + ("#fff2b0" if glow > 0.5 else "#ff7a2a")
        p = min(1.0, g.anim / BURN_TIME) if g.burning else 0.0
        for y in range(HIDDEN, HEIGHT + HIDDEN):
            on_fire = y in g.burning
            for x in range(WIDTH):
                c = g.board[y][x]
                if on_fire:                                    # burning away, left to right a little
                    q = min(1.0, max(0.0, p * 1.4 - x * 0.04))
                    stage = min(len(FLAME) - 1, int(q * len(FLAME)))
                    glyph = ("▓▓", "▓▒", "▒▒", "▒░", "░░", "  ")[stage]
                    self._cell(s, ox, oy, x, y - HIDDEN, glyph, f"{FLAME[stage]} on #2a1208")
                elif c is not None:
                    if c.cinder:
                        self._cell(s, ox, oy, x, y - HIDDEN, "◆◆", f"{cinder_style} on #5a1a0a")
                    elif self.land_t and (x, y) in self.landed:      # just landed: flaring, then cooling
                        k = self.land_t / LAND_TIME
                        colour = FLAME[0] if k > 0.66 else FLAME[1] if k > 0.33 else c.colour
                        self._cell(s, ox, oy, x, y - HIDDEN, "▓▓", f"bold {colour} on {tint(c.colour, 0.6)}")
                    else:
                        self._cell(s, ox, oy, x, y - HIDDEN, *self.ember(x, y, c.colour))
            if on_fire and y - HIDDEN - 1 >= 0 and p < 0.8:      # flames licking the row above
                for x in range(WIDTH):
                    if self.rng.random() < 0.5 - p * 0.5 and g.board[y - 1][x] is None:
                        self._cell(s, ox, oy, x, y - HIDDEN - 1, self.rng.choice(("^ ", " ^", "⌃⌃")),
                                   self.rng.choice(FLAME[:3]))
        for sp in self.sparks:                               # over empty cells only
            sx, sy = int(sp.x), int(sp.y)
            if 0 <= sx < WIDTH and 0 <= sy < HEIGHT and g.board[sy + HIDDEN][sx] is None:
                s.text(ox + 1 + sx * 2 + (1 if sp.x - sx > 0.5 else 0), oy + 1 + sy, "•" if sp.life > 0.3 else "·",
                       sp.colour)
        if g.blasts:                                          # the cinders going off: a flash, a ring, smoke
            q = min(1.0, g.anim / BLAST_TIME)
            for bx, by in g.blasts:
                for yy in range(by - 1, by + 2):
                    for xx in range(bx - 1, bx + 2):
                        if not (0 <= xx < WIDTH and HIDDEN <= yy < HEIGHT + HIDDEN):
                            continue
                        ring = max(abs(xx - bx), abs(yy - by))
                        if q < 0.33:
                            look = ("▒▒", "#ff9a3a on #3a1a0a") if ring else ("✶✶", "bold #ffffff on #ffd27a")
                        elif q < 0.66:
                            look = ("✶✶", "bold #fff2b0 on #ff7a2a") if ring else ("░░", "#ffd27a on #5a2a0a")
                        else:
                            look = ("░░", "#6a4a3a") if self.rng.random() < 0.7 else ("··", "#8a6a5a")
                        self._cell(s, ox, oy, xx, yy - HIDDEN, *look)
        if g.piece is not None and not g.over:
            d = g.ghost()
            for x, y, _ in g.piece.cells(y=g.piece.y + d):
                self._cell(s, ox, oy, x, y - HIDDEN, "░░", "#4a3a2a")
            for x, y, cinder in g.piece.cells():
                if cinder:
                    self._cell(s, ox, oy, x, y - HIDDEN, "◆◆", f"{cinder_style} on #5a1a0a")
                else:
                    self._cell(s, ox, oy, x, y - HIDDEN, *self.ember(x, y, g.piece.colour, lit=True))
        side = Rect(ox + bw + 2, oy, 22, bh)
        if side.x + side.w <= W:
            info = panel(s, side, "Kindling", focus=False)
            lines = [(f"score {g.score:,}", th.accent), (f"best  {max(self.best, g.score):,}", th.text),
                     (f"rows  {g.rows}", th.text), (f"level {g.level}", th.text), ("", th.text), ("next", th.muted)]
            for i, (text, style) in enumerate(lines):
                info.text(0, i, text, style)
            y = len(lines)
            for piece in g.queue[:3]:
                y = self._mini(info, y, piece) + 1
            info.text(0, y, "held", th.muted)
            if g.held is not None:
                self._mini(info, y + 1, g.held)
        if self.paused:
            r = Rect(ox, oy + bh // 2 - 1, bw, 3)
            s.text(r.x + bw // 2 - 3, r.y + 1, " paused ", "bold #10141c on #ffd27a")
        if g.over:
            r = Rect(0, 0, W, H).centered(min(34, W), min(7, H))
            box = panel(s, r, "The fire's out", focus=True)
            box.text(0, 0, f"Score {g.score:,}", th.accent)
            box.text(0, 1, f"Best  {max(self.best, g.score):,}", th.text)
            box.text(0, 2, f"Rows  {g.rows} · level {g.level}", th.text)
            box.text(0, 4, "enter: again · esc: leave", th.muted)
        key_hints(s, H - 1, [("←→", "move"), ("↑ z", "turn"), ("↓", "faster"), ("space", "drop"), ("c", "hold"),
                             ("p", "pause"), ("esc", "leave")], 1)

    def _mini(self, s: Any, y: int, piece: Piece) -> int:
        """Draw a small piece from row ``y``; returns the row after it."""
        base, n, colour = piece.form
        rows = max(cy for _, cy in base) + 1
        for i, (cx, cy) in enumerate(base):
            style = "bold #fff2b0" if i == piece.cinder else colour
            if i == piece.cinder:
                s.text(1 + cx * 2, y + cy, "◆◆", style)
            else:
                s.text(1 + cx * 2, y + cy, "▒▒", f"{colour} on {tint(colour, 0.3)}")
        return y + rows


def fall(seed: int | None = None, folder: Any = None) -> FallScene:
    """Ember Fall."""
    return FallScene(seed, folder)
