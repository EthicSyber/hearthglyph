"""Alien Chase - a small turn-based grid game, drawn in pixel art.

A UFO flies in and beams the aliens down one by one, then it's Kindle, a little living flame,
against the aliens.
Step onto an alien to catch it; if one steps onto you, you lose. Aliens chase with "grid
sight" (and sometimes fake you out).

Everything on the board is a pixel sprite (see :mod:`.chase_art`), drawn two pixels per cell,
in one of two sizes depending on the window. All animation is driven by the scene clock, so
it runs the same at any frame rate and can be tested headless.
"""
from __future__ import annotations

import math
import random
import time
from typing import Any

from ..realm.geometry import CARDINALS, KEY_DIRS, Vec
from ..realm import mapart
from ..errors import HearthglyphException
from ..term import (Key, PixelCanvas, Rect, Scene, Style, Surface, confirm, draw_pixels, key_hints, panel,
                    current_theme as theme)
from ..term.store import Store, data_dir
from ..term.anim import lerp, out_cubic
from .chase_art import ALIEN, ASH, HERO, PALETTE, TILE, ufo_frame

BG = "#141a10"

# intro timing (seconds)
FLY_IN, MOVE, BEAM, FLY_OUT, VERSUS = 0.9, 0.3, 0.6, 0.7, 1.9
SLIDE = 0.12        # how long a step takes to animate
SPARKLE = 0.5       # how long a caught alien's sparkle lasts

#: How hard each difficulty is: how many aliens, how far they see you, and how often one that
#: sees you wanders off anyway.
DIFFICULTIES: dict[str, dict[str, Any]] = {
    "easy": {"aliens": 4, "sight": 3, "fakeout": 0.45,
             "about": "4 aliens. They only spot you up close and are easily distracted."},
    "normal": {"aliens": 5, "sight": 5, "fakeout": 0.25,
               "about": "5 aliens. They see you 5 squares away and sometimes lose interest."},
    "hard": {"aliens": 7, "sight": 7, "fakeout": 0.1,
             "about": "7 aliens. They see almost the whole board and rarely look away."},
}


class ChaseScores:
    """The best runs (fewest turns) for each difficulty, and how many rounds were won and lost.

    :param folder: where to keep them (hearthglyph's data folder by default)
    """
    KEEP = 5
    NAME = "scores"

    def __init__(self, folder=None):
        self.store = Store("hearthglyph", kind="chase-scores",
                           folder=folder if folder is not None else data_dir("hearthglyph") / "chase")
        try:
            raw = self.store.load(self.NAME, {})
        except HearthglyphException:
            raw = {}
        self._data: dict[str, dict[str, Any]] = {}
        for diff in DIFFICULTIES:
            row = raw.get(diff) if isinstance(raw, dict) else None
            row = row if isinstance(row, dict) else {}
            board = []
            for entry in row.get("best", []) if isinstance(row.get("best"), list) else []:
                if isinstance(entry, dict) and _count(entry.get("turns")):
                    when = entry.get("when")
                    ok = isinstance(when, (int, float)) and not isinstance(when, bool)
                    board.append({"turns": entry["turns"], "when": when if ok else 0})
            board.sort(key=lambda e: (e["turns"], e["when"]))
            self._data[diff] = {"best": board[: self.KEEP],
                                "won": _count(row.get("won")), "lost": _count(row.get("lost"))}

    def board(self, difficulty: str) -> list[dict[str, Any]]:
        """The best runs, fewest turns first: ``[{"turns": 12, "when": <epoch seconds>}, ...]``."""
        return [dict(e) for e in self._data[difficulty]["best"]]

    def best(self, difficulty: str) -> int | None:
        """The fewest turns anyone has won in (``None`` before the first win)."""
        b = self._data[difficulty]["best"]
        return b[0]["turns"] if b else None

    def record(self, difficulty: str) -> tuple[int, int]:
        """``(won, lost)`` rounds."""
        d = self._data[difficulty]
        return d["won"], d["lost"]

    def won(self, difficulty: str, turns: int) -> int | None:
        """Count a win; returns its place on the board (1 = best), or ``None`` if it didn't make it."""
        d = self._data[difficulty]
        d["won"] += 1
        entry = {"turns": int(turns), "when": time.time()}
        board = sorted(d["best"] + [entry], key=lambda e: (e["turns"], e["when"]))
        d["best"] = board[: self.KEEP]
        self._save()
        return board.index(entry) + 1 if entry in d["best"] else None

    def lost(self, difficulty: str) -> None:
        """Count a lost round."""
        self._data[difficulty]["lost"] += 1
        self._save()

    def reset(self, difficulty: str | None = None) -> None:
        """Clear one difficulty's board and record, or all of them."""
        for diff in ([difficulty] if difficulty else list(DIFFICULTIES)):
            self._data[diff] = {"best": [], "won": 0, "lost": 0}
        self._save()

    def _save(self) -> None:
        try:
            self.store.save(self.NAME, self._data)
        except HearthglyphException:
            pass                               # a full disk shouldn't stop the game


def _count(v: Any) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0

BEAM_COLOURS = {"e": "#d8ffc8", "E": "#7fe8c0", "f": "#b8f0ff"}
SPARK_COLOURS = {"*": "#fff6c8", "+": "#ffd24a", "x": "#c8ccd8"}
LOST = dict(PALETTE, **ASH)


def ease_out(k: float) -> float:
    """Fast start, gentle stop (cubic), clamped to 0..1."""
    return out_cubic(min(1.0, max(0.0, k)))


def ease_in_out(k: float) -> float:
    """Gentle start and stop (smoothstep), clamped to 0..1."""
    k = min(1.0, max(0.0, k))
    return k * k * (3 - 2 * k)


def scale(rows: list[str], k: int) -> list[str]:
    """Blow a sprite up ``k`` times (each pixel becomes a k×k block)."""
    return [("".join(ch * k for ch in row)) for row in rows for _ in range(k)]


def _big_alien(t: float) -> tuple[list[str], dict[str, str]]:
    """The tall alien for the versus card (from the realm's sprite sheet), bobbing slightly."""
    from ..realm import art
    if "alien" in art.SPRITES:
        return art.frame("alien", t, large=True), art.palette("alien", large=True)
    return scale(ALIEN["large"][int(t * 3) % 2], 2), PALETTE


class ChaseScene(Scene):
    """The Alien Chase game.

    :param width: board width in squares
    :param height: board height in squares
    :param aliens: how many aliens the UFO drops (the difficulty's number by default)
    :param sight: how far (in squares) aliens can see the hero (likewise)
    :param fakeout: chance an alien that sees you moves randomly anyway (likewise)
    :param seed: makes the board and the aliens' choices reproducible
    :param intro: play the UFO and versus intro before each round
    :param difficulty: ``"easy"``, ``"normal"`` or ``"hard"`` (see :data:`DIFFICULTIES`)
    :param scores: a :class:`ChaseScores` to record wins and losses in (none by default)
    """
    animated = True

    def __init__(self, width: int = 15, height: int = 8, aliens: int | None = None, sight: int | None = None,
                 fakeout: float | None = None, seed: int | None = None, intro: bool = True,
                 difficulty: str = "normal", scores: ChaseScores | None = None):
        preset = DIFFICULTIES[difficulty]
        self.difficulty = difficulty
        self.scores = scores
        self.w, self.h = width, height
        self.n = preset["aliens"] if aliens is None else aliens
        self.sight = preset["sight"] if sight is None else sight
        self.fakeout = preset["fakeout"] if fakeout is None else fakeout
        self.rng = random.Random(seed)
        self.intro = intro
        self.t = 0.0
        self.size = "small"
        self.reset()

    # --- set-up -------------------------------------------------------------
    def reset(self) -> None:
        """Start a new round (with the intro, if enabled)."""
        rng = self.rng
        self.walls = {Vec(rng.randrange(self.w), rng.randrange(2, self.h)) for _ in range(self.w * self.h // 12)}
        self.player = Vec(self.w // 2, 0)
        self.walls.discard(self.player)
        free = [Vec(x, y) for x in range(self.w) for y in range(3, self.h) if Vec(x, y) not in self.walls]
        self.aliens = rng.sample(free, min(self.n, len(free)))   # distinct cells: no stacking
        self.drop_order = sorted(range(len(self.aliens)), key=lambda i: self.aliens[i].x)
        self.player_prev = self.player
        self.aliens_prev = list(self.aliens)
        self.moved_at = -1.0
        self.sparkles: list[tuple[Vec, float]] = []
        self.ended_at = 0.0
        self.turn = 1
        self.caught = 0
        self.state = "play"          # play | won | lost
        self.phase = "intro" if self.intro else "play"
        self.phase_start = self.t
        self.message = "Catch every alien. Don't let them catch you!"

    def skip_intro(self) -> None:
        """Jump straight to play."""
        self.phase = "play"
        self.phase_start = self.t

    # --- rules (unchanged from the emoji version) ----------------------------
    def _free(self, p: Vec) -> bool:
        return 0 <= p.x < self.w and 0 <= p.y < self.h and p not in self.walls

    def _alien_step(self, a: Vec, others: set[Vec]) -> Vec:
        """Grid sight: chase when close, with an occasional random fakeout."""
        dx, dy = self.player.x - a.x, self.player.y - a.y
        if abs(dx) <= self.sight and abs(dy) <= self.sight and self.rng.random() >= self.fakeout:
            d = Vec((dx > 0) - (dx < 0), 0) if abs(dx) >= abs(dy) else Vec(0, (dy > 0) - (dy < 0))
        else:
            d = self.rng.choice(CARDINALS)
        new = a + d
        return new if self._free(new) and new not in others else a

    def move(self, d: Vec) -> None:
        """Move the hero one square, then let every alien take a step."""
        new = self.player + d
        if not self._free(new):
            self.message = "Bump."
            _play("bump")
            return
        self.player_prev, self.aliens_prev = self.player, list(self.aliens)
        self.moved_at = self.t
        self.player = new
        if new in self.aliens:
            i = self.aliens.index(new)
            del self.aliens[i], self.aliens_prev[i]
            self.sparkles.append((new, self.t))
            self.caught += 1
            self.message = f"Caught one! {len(self.aliens)} left."
            _play("coin")
            if not self.aliens:
                self.state, self.ended_at = "won", self.t
                _play("fanfare")
                self.message = f"You caught them all in {self.turn} turns!"
                if self.scores is not None:
                    best = self.scores.best(self.difficulty)
                    place = self.scores.won(self.difficulty, self.turn)
                    if place == 1 and (best is None or self.turn < best):
                        self.message += " A new best!"
                    elif place is not None:
                        self.message += f" That's #{place} on the board."
                return
        moved: list[Vec] = []
        for a in self.aliens:
            nxt = self._alien_step(a, set(moved) | set(self.aliens) - {a})
            if nxt == self.player and self.state != "lost":
                self.state, self.ended_at = "lost", self.t
                _play("defeat")
                self.message = f"An alien got you on turn {self.turn}."
                if self.scores is not None:
                    self.scores.lost(self.difficulty)
            moved.append(nxt)
        self.aliens = moved
        self.turn += 1
        if self.state == "play":
            _play("step")

    # --- input and time -------------------------------------------------------
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("escape", "q"):
            self.app.pop(self)
            return True
        if self.phase != "play":
            self.skip_intro()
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
            return True   # invalid keys don't cost a turn
        self.move(d)
        return True

    def update(self, dt: float) -> None:
        self.t += dt
        if self.phase == "intro" and self._intro_state() is None:
            self.phase, self.phase_start = "versus", self.t
        elif self.phase == "versus" and self.t - self.phase_start >= VERSUS:
            self.phase, self.phase_start = "play", self.t
        self.sparkles = [(p, t0) for p, t0 in self.sparkles if self.t - t0 < SPARKLE]

    # --- the intro ---------------------------------------------------------------
    def _ufo_x(self, i: int) -> float:
        """UFO left edge (cells) when hovering over the i-th dropped alien."""
        tw, _ = TILE[self.size]
        a = self.aliens[self.drop_order[i]]
        return a.x * tw + tw / 2 - 8

    def _intro_state(self):
        """Where the intro is: ``(ufo_x, beaming_index, landed, k)`` or None when it's over.

        ``landed`` is how many aliens are already down; ``k`` (0..1) is how far the current
        beam has got.
        """
        t = self.t - self.phase_start
        n = len(self.drop_order)
        tw, _ = TILE[self.size]
        start, end = -18.0, self.w * tw + 4.0
        if n == 0:
            return None
        if t < FLY_IN:
            return lerp(start, self._ufo_x(0), ease_out(t / FLY_IN)), None, 0, 0.0
        t -= FLY_IN
        prev = self._ufo_x(0)
        for i in range(n):
            target = self._ufo_x(i)
            move = MOVE if i else 0.0
            if t < move:
                return lerp(prev, target, ease_in_out(t / move)), None, i, 0.0
            t -= move
            if t < BEAM:
                return target, i, i, t / BEAM
            t -= BEAM
            prev = target
        if t < FLY_OUT:
            k = t / FLY_OUT
            return lerp(prev, end, k * k), None, n, 0.0
        return None

    # --- drawing -------------------------------------------------------------------
    def _pick_size(self, s: Surface) -> None:
        tw, th = TILE["large"]
        self.size = "large" if self.w * tw + 2 <= s.width and self.h * th + 6 <= s.height else "small"

    def _tween(self, prev: Vec, cur: Vec) -> tuple[float, float]:
        k = ease_out((self.t - self.moved_at) / SLIDE) if self.moved_at >= 0 else 1.0
        return lerp(prev.x, cur.x, k), lerp(prev.y, cur.y, k)

    def _put(self, inner: Surface, sprite: list[str], fx: float, fy: float, palette=PALETTE,
             dy_px: int = 0, height: int | None = None) -> None:
        """Blit a sprite standing on square ``(fx, fy)``: centred, feet on the square's bottom edge."""
        N = TILE[self.size][0]
        h = height or len(sprite)
        x = round(fx * N) + (N - len(sprite[0])) // 2
        y = round(fy * N) + N - h + dy_px
        self._c.blit(x, y, sprite, palette)

    def _obstacle(self, p: Vec) -> str:
        """Each obstacle is a boulder, a tree or a pine (the same one every frame)."""
        return ("rock", "tree", "pine", "tree", "rock")[(p.x * 7 + p.y * 13 + 3) % 5]

    def _paint_ground(self) -> None:
        N = TILE[self.size][0]
        c = self._c
        for ty in range(self.h):
            for tx in range(self.w):
                g = mapart.ground("grass", N, tx, ty, self.t)
                for j in range(N):
                    row = (ty * N + j) * c.width + tx * N
                    c.px[row:row + N] = g[j * N:(j + 1) * N]

    def _paint_obstacle(self, p: Vec) -> None:
        N = TILE[self.size][0]
        for dx, dy, col in mapart.obj(self._obstacle(p), N, p.x, p.y, self.t):
            self._c.set(p.x * N + dx, p.y * N + dy, col)

    def draw(self, s: Surface) -> None:
        th_ = theme()
        self._pick_size(s)
        tw, th = TILE[self.size]
        bw, bh = self.w * tw + 2, self.h * th + 2
        r = Rect(0, 0, s.width, s.height).centered(bw, bh + 4)
        label = f"Alien Chase · {self.difficulty} · turn {self.turn}" if bw >= 40 else f"Turn {self.turn}"
        inner = panel(s, Rect(r.x, r.y, bw, bh), label, focus=True)
        N = TILE[self.size][0]
        self._c = PixelCanvas(self.w * N, self.h * N)
        self._paint_ground()

        intro = self._intro_state() if self.phase == "intro" else None
        if self.phase == "intro" and intro is not None:
            self._draw_intro(inner, intro)
            self._c.draw(inner, bg=BG)
        elif self.phase == "versus":
            for wpos in sorted(self.walls, key=lambda p: p.y):
                self._paint_obstacle(wpos)
            self._c.draw(inner, bg=BG)
            self._draw_versus(inner)
        else:
            self._draw_board(inner)
            self._c.draw(inner, bg=BG)

        st = {"won": th_.good, "lost": th_.bad}.get(self.state, th_.text)
        if self.phase == "play":
            s.aligned(r.y + bh, self.message, st)
            best = self.scores.best(self.difficulty) if self.scores is not None else None
            s.aligned(r.y + bh + 1, f"caught {self.caught}   aliens left {len(self.aliens)}"
                      + (f"   best {best} turns" if best else ""), th_.muted)
            if self.state != "play":
                s.aligned(r.y + bh + 2, "Play again? [y/n]", th_.accent)
        else:
            s.aligned(r.y + bh, "Incoming…" if self.phase == "intro" else "Get ready!", th_.accent)
            s.aligned(r.y + bh + 1, "any key to skip", th_.muted)
        key_hints(s, s.height - 1, [("wasd", "move"), ("esc", "back")], 1)

    def _draw_board(self, inner: Surface) -> None:
        """Obstacles, aliens and Kindle, painted top to bottom so nearer things overlap."""
        frames = ALIEN[self.size]
        layers: list[tuple[float, int, object]] = [(p.y, 0, p) for p in self.walls]
        for i, (prev, cur) in enumerate(zip(self.aliens_prev, self.aliens)):
            fx, fy = self._tween(prev, cur)
            layers.append((fy, 1, (frames[int(self.t * 2.5 + i) % 2], fx, fy)))
        layers.append((self._tween(self.player_prev, self.player)[1], 2, None))
        for _, kind, what in sorted(layers, key=lambda l: (l[0], l[1])):
            if kind == 0:
                self._paint_obstacle(what)
            elif kind == 1:
                sprite, fx, fy = what
                self._put(inner, sprite, fx, fy)
            else:
                self._draw_hero(inner)
        for pos, t0 in self.sparkles:
            self._draw_sparkle(inner, pos, (self.t - t0) / SPARKLE)

    def _draw_hero(self, inner: Surface) -> None:
        fx, fy = self._tween(self.player_prev, self.player)
        pal, dy, frame = PALETTE, 0, int(self.t * 5) % 2
        if self.state == "lost":
            # the flame sputters, then goes out
            since = self.t - self.ended_at
            pal = LOST if since > 0.6 or int(since * 10) % 2 == 0 else PALETTE
            frame = 0
        elif self.state == "won":
            dy = -1 if int((self.t - self.ended_at) * 4) % 2 == 0 else 0
        self._put(inner, HERO[self.size][frame], fx, fy, pal, dy)

    def _draw_sparkle(self, inner: Surface, pos: Vec, k: float) -> None:
        tw, th = TILE[self.size]
        w, h = tw, th * 2
        r = 0.5 + k * (w / 2 + 1)
        cx, cy = (w - 1) / 2, (h - 1) / 2
        rows = []
        for y in range(-2, h + 2):
            row = ""
            for x in range(-2, w + 2):
                d = math.hypot(x - cx, (y - cy) * 1.0)
                on = abs(d - r) < 0.6 and (x + y + int(k * 8)) % 2 == 0
                row += ("*" if k < 0.4 else "+" if k < 0.75 else "x") if on else "."
            rows.append(row)
        self._c.blit(pos.x * tw - 2, pos.y * th * 2 - 2, rows, SPARK_COLOURS)

    def _draw_intro(self, inner: Surface, state) -> None:
        ufo_x, beaming, landed, k = state
        tw, th = TILE[self.size]
        frames = ALIEN[self.size]
        layers = [(p.y, 0, p) for p in self.walls]
        for j in range(landed):
            a = self.aliens[self.drop_order[j]]
            layers.append((a.y, 1, (frames[int(self.t * 2.5 + j) % 2], a)))
        for _, kind, what in sorted(layers, key=lambda l: (l[0], l[1])):
            if kind == 0:
                self._paint_obstacle(what)
            else:
                self._put(inner, what[0], what[1].x, what[1].y)
        if beaming is not None:
            a = self.aliens[self.drop_order[beaming]]
            top, bottom = 6, a.y * th * 2 + th * 2          # beam from under the UFO to the tile's foot
            reach = top + (bottom - top) * min(1.0, k / 0.45)
            centre = a.x * tw + tw / 2
            rows = []
            for y in range(top, int(reach)):
                f = (y - top) / max(1, bottom - top)
                half = lerp(2.0, tw / 2 + 0.5, f)
                left = int(round(centre - half))
                width = max(1, int(round(centre + half)) - left)
                ch = "efE"[int(y / 2 - self.t * 14) % 3]
                rows.append((left, ch * width))
            x0 = min((left for left, _ in rows), default=0)
            self._c.blit(x0, top, [" " * (left - x0) + body for left, body in rows], BEAM_COLOURS)
            if k > 0.45:                                    # the alien materialises, top row first
                sprite = frames[0]
                shown = math.ceil(len(sprite) * min(1.0, (k - 0.45) / 0.45))
                self._put(inner, sprite[:shown], a.x, a.y, height=len(sprite))
        self._c.blit(round(ufo_x), 1 if math.sin(self.t * 6) > 0 else 0, ufo_frame(self.t), PALETTE)

    def _draw_versus(self, inner: Surface) -> None:
        k = (self.t - self.phase_start) / VERSUS
        card_w, card_h = 46, 12
        cx = (inner.width - card_w) // 2
        cy = max(0, (inner.height - card_h) // 2)
        card = inner.sub(Rect(cx, cy, card_w, card_h))
        card.fill(" ", f"on {BG}")
        th_ = theme()
        slide = ease_out(k / 0.35)
        hero = scale(HERO["large"][int(self.t * 5) % 2], 2)   # 12×12 pixels: 12×6 cells
        draw_pixels(card, round(lerp(-14, 2, slide)), 8, hero, PALETTE, bg=BG)
        alien, alien_pal = _big_alien(self.t)
        aw = len(alien[0])
        draw_pixels(card, round(lerp(card_w + 2, card_w - 8 - aw // 2, slide)), 20 - len(alien), alien,
                    alien_pal, bg=BG)       # bottoms line up with Kindle's
        if k > 0.3:
            pulse = "#ffd24a" if int(self.t * 8) % 2 else "#ff8c42"
            card.aligned(6, "V S", Style.parse(f"bold {pulse} on {BG}"))
        card.text(2, card_h - 2, "KINDLE".center(12), Style.parse(f"bold #ff8c42 on {BG}"))
        card.text(card_w - 14, card_h - 2, "ALIENS".center(12), Style.parse(f"bold #c8ccd8 on {BG}"))
        if k > 0.8:
            card.aligned(card_h - 2, "GO!", th_.accent)


class ChaseMenu(Scene):
    """Alien Chase's start screen: pick a difficulty, see the best runs, play.

    :param scores: where wins and losses are recorded (:class:`ChaseScores` by default)
    :param opts: shared options, which remember the last difficulty (``None``: don't remember)
    :param seed: passed to every round (for reproducible boards)
    """
    animated = True

    def __init__(self, scores: ChaseScores | None = None, opts=..., seed: int | None = None):
        self.scores = scores if scores is not None else ChaseScores()
        if opts is ...:
            from .options import _load
            opts = _load()
        self.opts = opts
        saved = opts.get("chase_difficulty", "normal") if opts is not None else "normal"
        self.difficulty = saved if saved in DIFFICULTIES else "normal"
        self.seed = seed
        self.t = 0.0

    def _set(self, difficulty: str) -> None:
        self.difficulty = difficulty
        if self.opts is not None:
            try:
                self.opts["chase_difficulty"] = difficulty
            except HearthglyphException:
                pass

    def play(self) -> None:
        """Start a round at the chosen difficulty."""
        self.app.push(ChaseScene(seed=self.seed, difficulty=self.difficulty, scores=self.scores))

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        names = list(DIFFICULTIES)
        if ev in ("escape", "q"):
            self.app.pop(self)
        elif ev in ("left", "right", "a", "d", "h", "l", "up", "down", "w", "s", "k", "j"):
            step = -1 if ev in ("left", "a", "h", "up", "w", "k") else 1
            self._set(names[(names.index(self.difficulty) + step) % len(names)])
        elif ev in ("1", "2", "3"):
            self._set(names[int(str(ev)) - 1])
        elif ev in ("enter", "space"):
            self.play()
        elif ev in ("x", "delete"):
            diff = self.difficulty
            if self.scores.board(diff) or any(self.scores.record(diff)):
                confirm(self.app, "Clear scores", f"Clear the {diff} board and record?",
                        lambda: self.scores.reset(diff), yes="Clear", no="Keep")
        return True

    def update(self, dt: float) -> None:
        self.t += dt

    def draw(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        r = Rect(0, 0, W, H).centered(min(64, W), min(28, H - 1))
        inner = panel(s, r, "Alien Chase", focus=True)
        iw = inner.width
        y = 0
        if inner.height >= 18 and iw >= 36:                       # Kindle and an alien, face to face
            hero = scale(HERO["large"][int(self.t * 5) % 2], 2)
            alien, alien_pal = _big_alien(self.t)
            gap = 12
            x0 = (iw - (len(hero[0]) + gap + len(alien[0]))) // 2
            hh, ah = (len(hero) + 1) // 2, (len(alien) + 1) // 2
            tall = max(hh, ah)
            draw_pixels(inner, x0, tall - hh, hero, PALETTE)          # feet on the same line
            draw_pixels(inner, x0 + len(hero[0]) + gap, tall - ah, alien, alien_pal)
            inner.text(x0 + len(hero[0]) + gap // 2 - 1, tall - hh // 2 - 1, "vs", th.accent)
            y = tall + 1
        names = list(DIFFICULTIES)
        x = max(0, (iw - sum(len(n) + 4 for n in names)) // 2)
        for i, name in enumerate(names):
            label = f" {i + 1} {name} "
            x = inner.text(x, y, label, th.highlight if name == self.difficulty else th.muted) + 2
        y += 2
        for line in _wrap(DIFFICULTIES[self.difficulty]["about"], iw)[:2]:
            inner.aligned(y, line, th.text)
            y += 1
        y += 1
        won, lost = self.scores.record(self.difficulty)
        inner.aligned(y, f"Best runs on {self.difficulty} (fewest turns)", th.title)
        y += 1
        board = self.scores.board(self.difficulty)
        if not board:
            inner.aligned(y, "No wins yet. Be the first!", th.muted)
            y += 1
        for n, e in enumerate(board):
            if y >= inner.height - 1:
                break
            when = time.strftime("%Y-%m-%d", time.localtime(e["when"])) if e["when"] else ""
            inner.aligned(y, f"{n + 1}.  {e['turns']:>3} turns   {when}", th.accent if n == 0 else th.text)
            y += 1
        if y < inner.height:
            inner.aligned(inner.height - 1, f"won {won} · lost {lost}" if won or lost else "", th.muted)
        key_hints(s, H - 1, [("←→", "difficulty"), ("enter", "play"), ("x", "clear scores"), ("esc", "back")], 1)


def _wrap(text: str, width: int) -> list[str]:
    out, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    return out + ([line] if line else [])


def _play(name: str) -> None:
    """A sound for the chase, at the games' volume (nothing where there's no sound)."""
    from .options import play
    play(name)
