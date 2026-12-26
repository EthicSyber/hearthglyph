"""The pictures of Hearth Kingdom: Lady Talos, all drawn in code: the cast's portraits in their
moods and the backgrounds of Helms Gate.

Every portrait is built on a :class:`Pix`, a small grid painted with shapes (ellipses, polygons,
lines) and finished with an outline, then turned into rows of letters and a palette, as
:class:`~hearthglyph.engine.novel.NovelArt` takes them. :func:`art` gives the whole set.
"""
from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence

from ..engine.novel import NovelArt
from ..term.pixels import PixelCanvas

W, H = 40, 64                     # every portrait's size: head to mid-thigh, so armoured legs show
TALL = H
FRAMES = 4                        # frames of the flames along her blade

# One palette for the whole cast; each letter is a colour.
PALETTE = {
    ".": None,
    "o": "#110d18",                                   # outline
    # skin and faces
    "S": "#f2d3c0", "s": "#d6a48e", "r": "#b87e6c", "w": "#ffffff", "m": "#b0566a", "M": "#7a2c3c",
    "e": "#4a8cff", "E": "#14234a", "t": "#ff4ab4",   # blue eyes, dark lash, a tear of plasma light
    # Talos: silver hair, violet-grey armour, the silver crest, magenta plasma
    "H": "#eef0f8", "h": "#bcc2d2", "d": "#80869a",
    "V": "#5a5072", "v": "#383148", "u": "#857aa6", "K": "#16121e",      # her dark greyish-violet bodysuit
    "J": "#5e626e", "j": "#34363e",                                     # her grey cape
    "T": "#9a9eac", "k": "#646876", "l": "#c4c8d4",                     # her grey armour plates
    "D": "#4a424c",                                                     # a mouth seen through a beard
    "O": "#a060ff",                                                     # Vlad's one violet eye
    "C": "#d8dce8", "c": "#9aa0b4",
    "P": "#ff3aa8", "p": "#ffe2f4", "Q": "#9a2a7a", "q": "#ff8ad0",
    "G": "#d4d8e4", "g": "#7a8094",
    # the azure military: steel-blue plate, silver edges, cyan glow, blue capes
    "A": "#3a64a8", "a": "#22406e", "L": "#6a94d4", "B": "#62d8f8", "b": "#c8f4ff", "N": "#1c2e5a", "n": "#2a4c9a",
    "Y": "#c8ccd8", "y": "#8a90a4",                   # grey beard and hair
    # the void: black armour, stolen pink, deep violet
    "X": "#1c1824", "x": "#2c2638", "Z": "#4a3a60", "z": "#7a3aa8", "I": "#ff5ac8", "i": "#ffc0ec",
    "F": "#3a2a4a",
}


class Pix:
    """A small grid to paint a portrait on with shapes, then read off as rows."""

    def __init__(self, w: int = W, h: int = H):
        self.w, self.h = w, h
        self.c = [["."] * w for _ in range(h)]

    def set(self, x: float, y: float, k: str) -> None:
        x, y = int(round(x)), int(round(y))
        if 0 <= x < self.w and 0 <= y < self.h:
            self.c[y][x] = k

    def get(self, x: int, y: int) -> str:
        return self.c[y][x] if 0 <= x < self.w and 0 <= y < self.h else "."

    def ell(self, cx: float, cy: float, rx: float, ry: float, k: str, only: str | None = None) -> None:
        for y in range(max(0, int(cy - ry - 1)), min(self.h, int(cy + ry + 2))):
            for x in range(max(0, int(cx - rx - 1)), min(self.w, int(cx + rx + 2))):
                if ((x + .5 - cx) / rx) ** 2 + ((y + .5 - cy) / ry) ** 2 <= 1 and (only is None or self.c[y][x] in only):
                    self.c[y][x] = k

    def poly(self, pts: Sequence[tuple[float, float]], k: str, only: str | None = None) -> None:
        ys = [p[1] for p in pts]
        for y in range(max(0, int(min(ys))), min(self.h, int(max(ys)) + 1)):
            py = y + .5
            xs = []
            for i in range(len(pts)):
                (x1, y1), (x2, y2) = pts[i], pts[i - 1]
                if (y1 > py) != (y2 > py):
                    xs.append(x1 + (py - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for a, b in zip(xs[::2], xs[1::2]):
                for x in range(max(0, int(math.ceil(a - .5))), min(self.w, int(math.floor(b - .5)) + 1)):
                    if only is None or self.c[y][x] in only:
                        self.c[y][x] = k

    def rect(self, x0: int, y0: int, x1: int, y1: int, k: str, only: str | None = None) -> None:
        for y in range(max(0, y0), min(self.h, y1 + 1)):
            for x in range(max(0, x0), min(self.w, x1 + 1)):
                if only is None or self.c[y][x] in only:
                    self.c[y][x] = k

    def line(self, x0: float, y0: float, x1: float, y1: float, k: str) -> None:
        n = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        for i in range(n + 1):
            t = i / max(1, n)
            self.set(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, k)

    def outline(self, k: str = "o") -> None:
        """Ring everything drawn with ``k`` (the dark line that makes pixel art read)."""
        add = [(x, y) for y in range(self.h) for x in range(self.w) if self.c[y][x] == "."
               and any(self.get(x + dx, y + dy) not in (".", k) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))]
        for x, y in add:
            self.c[y][x] = k

    def rows(self) -> tuple[str, ...]:
        return tuple("".join(r) for r in self.c)


def _grain(p: Pix, base: str, dark: str, light: str, seed: int, density: float = 0.08) -> None:
    """Texture: a scatter of darker and lighter pixels over everything drawn in ``base`` (worn
    metal, woven cloth), the same every time for the same ``seed``."""
    rng = random.Random(seed)
    for y in range(p.h):
        for x in range(p.w):
            if p.c[y][x] == base and rng.random() < density:
                p.c[y][x] = dark if rng.random() < 0.85 else light         # mostly wear, a rare glint


def _rivets(p: Pix, pts: Sequence[tuple[float, float]], k: str = "Y") -> None:
    for x, y in pts:
        p.set(x, y, k)


def _flames(p: Pix, x0: float, y0: float, x1: float, y1: float, frame: int) -> None:
    """Fiery pink flames licking along a plasma blade: a different flicker for each ``frame``."""
    rng = random.Random(frame * 97 + int(x0 * 7 + y0 * 3))
    n = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
    nx, ny = (y1 - y0), -(x1 - x0)
    ln = math.hypot(nx, ny) or 1
    nx, ny = nx / ln, ny / ln
    for i in range(n + 1):
        if rng.random() > 0.8:
            continue
        t = i / max(1, n)
        x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
        for side in (-1, 1):
            if rng.random() < 0.3:
                continue
            reach = rng.choice((1, 2, 2, 3))                          # a tongue of flame, 1 to 3 long
            for j in range(reach):
                d = 2.2 + j * 0.9
                fx, fy = x + nx * d * side, y + ny * d * side - j * 0.8
                k = "q" if j == 0 else ("P" if j == 1 else "Q")
                if p.get(int(round(fx)), int(round(fy))) == ".":
                    p.set(fx, fy, k)
    if rng.random() < 0.7:                                            # sparks thrown off the tip
        p.set(x1 + rng.uniform(-3, 3), y1 + rng.uniform(-1, 2), "p")


# ------------------------------------------------------------------ shared parts
def _face(p: Pix, mood: str, cx: float = 20, eyes: str = "e", top: float = 13.5, male: bool = False,
          old: bool = False) -> None:
    """A face from the front: skin, eyes, brows and a mouth set by ``mood``."""
    p.ell(cx, top, 6.4, 8, "S")
    p.ell(cx, top + 4.5, 4.6 if not male else 5.2, 3.4, "S")
    for dx, dy in ((-6, 3.5), (-5, 5.5), (-4, 6.5), (6, 3.5), (5, 5.5), (4, 6.5)):
        p.set(cx + dx, top + dy, "s")
    ey = int(top - 0.5)
    for ex in (cx - 4, cx + 2):
        p.rect(int(ex), ey, int(ex) + 2, ey, "E")
        if mood != "hurt_eyes":
            p.rect(int(ex), ey + 1, int(ex) + 2, ey + 1, eyes)
            p.set(ex + 1, ey + 1, "E")
            p.set(ex + (0 if ex < cx else 2), ey + 1, "w")
    brow = {"grim": (0.6, -0.6), "defiant": (1.0, -1.0), "cold": (1.0, -1.0), "sad": (-0.8, 0.8),
            "worried": (-0.8, 0.8), "shaken": (-1.0, 1.0), "hurt": (-0.6, 0.8)}.get(mood, (0, 0))
    bc = "d" if not old else "y"
    p.line(cx - 5, ey - 1 - brow[0] * 0.0, cx - 2, ey - 1.5 + brow[0], bc)
    p.line(cx + 2, ey - 1.5 + brow[0], cx + 5, ey - 1, bc)
    p.set(cx, top + 3.5, "s")
    my = int(top + 5.5)
    if mood in ("smile", "triumph", "proud"):
        p.rect(int(cx - 1), my, int(cx + 1), my, "m")
        p.set(cx - 2, my - 1, "m")
        p.set(cx + 2, my - 1, "m")
    elif mood in ("defiant", "shaken", "hurt"):
        p.rect(int(cx - 1), my, int(cx + 1), my, "M")
        p.rect(int(cx - 1), my - 1, int(cx + 1), my - 1, "m")
    elif mood in ("sad", "worried"):
        p.rect(int(cx - 1), my, int(cx + 1), my, "m")
        p.set(cx - 2, my + 1, "m")
        p.set(cx + 2, my + 1, "m")
    else:
        p.rect(int(cx - 1), my, int(cx + 1), my, "m")
    if old:                                           # lines at the eyes' corners
        p.set(cx - 6, top, "s")
        p.set(cx + 6, top, "s")


def _blade(p: Pix, x0: float, y0: float, x1: float, y1: float, colour: str = "P", core: str = "p",
           glow: str = "Q") -> None:
    """A plasma blade from (x0, y0) to (x1, y1): a hot core, its colour, a soft glow at the edges."""
    n = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
    nx, ny = (y1 - y0), -(x1 - x0)
    ln = math.hypot(nx, ny) or 1
    nx, ny = nx / ln, ny / ln
    for i in range(n + 1):
        t = i / max(1, n)
        x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
        for d, k in ((-1.6, glow), (1.6, glow)):
            if p.get(int(round(x + nx * d)), int(round(y + ny * d))) == ".":
                p.set(x + nx * d, y + ny * d, k)
        p.set(x + nx * 0.8, y + ny * 0.8, colour)
        p.set(x - nx * 0.8, y - ny * 0.8, colour)
        p.set(x, y, core)


def _ring_hilt(p: Pix, cx: float, cy: float, r: float = 3.2, steel: str = "G", dark: str = "g") -> None:
    """The ring guard: a steel circle with little prongs, the grip running through it."""
    p.ell(cx, cy, r + 0.9, r + 0.9, steel)
    p.ell(cx, cy, r - 0.5, r - 0.5, ".", only=steel)
    for a in range(0, 360, 60):
        p.set(cx + math.cos(math.radians(a)) * (r + 1.6), cy + math.sin(math.radians(a)) * (r + 1.6), dark)
    p.set(cx, cy, "P")


def _holo_shield(p: Pix, cx: float, cy: float, rx: float = 7.5, ry: float = 10.5) -> None:
    """The pink honeycomb holo-shield: a translucent hexagon with a lattice of light."""
    pts = [(cx - rx * 0.55, cy - ry), (cx + rx * 0.55, cy - ry), (cx + rx, cy - ry * 0.35), (cx + rx, cy + ry * 0.4),
           (cx, cy + ry), (cx - rx, cy + ry * 0.4), (cx - rx, cy - ry * 0.35)]
    p.poly(pts, "Q")
    for i in range(len(pts)):
        p.line(*pts[i - 1], *pts[i], "q")
    for row in range(-3, 4):
        for col in range(-2, 3):
            hx, hy = cx + col * 4 + (2 if row % 2 else 0), cy + row * 3
            if p.get(int(hx), int(hy)) in "Qq":
                p.set(hx, hy, "q")
                p.set(hx + 1, hy, "q")
    p.set(cx, cy, "p")


def _long_hair_back(p: Pix, light: str = "h", shade: str = "d") -> None:
    p.poly([(11, 6), (29, 6), (33, 16), (34, 40), (30, 44), (10, 44), (6, 40), (7, 16)], light)
    p.line(9, 22, 8, 40, shade)
    p.line(31, 22, 32, 40, shade)


def _long_hair_front(p: Pix, length: float = 38) -> None:
    p.poly([(12, 3), (28, 3), (30, 6), (31, 10), (9, 10), (10, 6)], "H")
    p.poly([(13, 7), (27, 7), (28, 11), (25, 9.5), (23, 12), (21, 9), (18, 12), (16, 9.5), (13, 12)], "H")
    for x0, x1 in ((16, 14), (20, 19), (24, 26)):
        p.line(x0, 4, x1, 9, "h")
    end = length
    p.poly([(13, 9), (14, 20), (12.5, end - 8), (10, end), (8, end - 2), (10, 22), (11, 10)], "H")
    p.poly([(27, 9), (26, 20), (27.5, end - 8), (30, end), (32, end - 2), (30, 22), (29, 10)], "H")
    p.line(12, 14, 9.5, end - 4, "h")
    p.line(28, 14, 30.5, end - 4, "h")


def _crest(p: Pix, cx: float, cy: float, metal: str = "C", shade: str = "c") -> None:
    """The winged crest of Hearth: a small shield between two swept wings."""
    p.poly([(cx, cy - 1), (cx + 1.5, cy), (cx + 1, cy + 2.5), (cx, cy + 3.5), (cx - 1, cy + 2.5), (cx - 1.5, cy)], metal)
    p.line(cx - 2, cy, cx - 6, cy - 2, metal)
    p.line(cx - 2, cy + 1, cx - 5, cy, shade)
    p.line(cx + 2, cy, cx + 6, cy - 2, metal)
    p.line(cx + 2, cy + 1, cx + 5, cy, shade)


RAISE = 3                         # how far the shoulders sit above where they first did (a shorter neck)


def _knight_body(p: Pix, main: str = "A", dark: str = "a", light: str = "L", edge: str = "Y", glow: str = "B",
                 under: str = "a", heavy: bool = False, seed: int = 21) -> None:
    """A knight in plate from the neck to mid-thigh: layered pauldrons, a shaped breastplate with a
    centre ridge, lit on one side and shaded on the other, faulds at the waist, tassets, and
    armoured thighs with knee guards; glowing trim and rivets, and worn steel."""
    b = p.h
    k = 3 if heavy else 0                                   # a heavy knight is broader everywhere
    p.poly([(2 - k, 30), (12 - k, 24), (28 + k, 24), (38 + k, 30), (38 + k, 46), (2 - k, 46)], main)
    p.poly([(15, 24), (25, 24), (24, 27), (16, 27)], under)                  # the gorget
    p.line(15, 25, 25, 25, edge)
    # the breastplate: a ridge down the middle, a lit side and a shaded side, a lower plate
    p.poly([(9 - k, 27), (31 + k, 27), (30 + k, 38), (26 + k, 45), (14 - k, 45), (10 - k, 38)], main)
    p.poly([(10 - k, 28), (19.5, 28), (19.5, 44), (14 - k, 44), (10.5 - k, 37)], light, only=main)
    p.poly([(20.5, 28), (30 + k, 28), (29.5 + k, 37), (26 + k, 44), (20.5, 44)], main)
    p.line(20, 27, 20, 45, edge)
    p.line(10 - k, 38, 30 + k, 38, dark)
    p.line(11 - k, 39, 29 + k, 39, light)
    for x0, x1 in ((9 - k, 14 - k), (31 + k, 26 + k)):                      # glowing trim along its edges
        p.line(x0, 28, x1, 45, glow)
    # pauldrons: two lames each, with silver edges
    for side in (-1, 1):
        cx = 20 + side * (14 + k)
        for j, y in enumerate((25, 29)):
            p.poly([(cx - 6 - k, y + 2), (cx, y - 1), (cx + 6 + k, y + 2), (cx + 5 + k, y + 6), (cx - 5 - k, y + 6)],
                   light if j == 0 else main)
            p.line(cx - 6 - k, y + 2, cx + 6 + k, y + 2, edge)
    # faulds: lames round the waist
    for y in (46, 48, 50):
        p.poly([(12 - k, y), (28 + k, y), (28.5 + k, y + 2), (11.5 - k, y + 2)], main)
        p.line(12 - k, y, 28 + k, y, light)
        p.line(11.5 - k, y + 2, 28.5 + k, y + 2, dark)
    # tassets over the thighs, then the thighs and knee guards
    p.rect(11 - k, 52, 19, b - 1, main)
    p.rect(21, 52, 29 + k, b - 1, main)
    p.line(20, 52, 20, b - 1, "o")
    for x0, x1 in ((11 - k, 19), (21, 29 + k)):
        p.poly([(x0, 52), (x1, 52), (x1, 56), (x0 + 1, 57)], light if x0 < 20 else main)
        p.line(x0, 52, x1, 52, edge)
        p.line(x0 + 1, 57, x1, 56, dark)
        p.line(x0 + 1, 58, x0 + 1, b - 4, light)                          # light down the thigh plate
        cx = (x0 + x1) / 2
        p.ell(cx, b - 1.5, (x1 - x0) / 2 - 0.5, 2.6, light)                # the knee guard
        p.line(x0 + 1, b - 4, x1 - 1, b - 4, edge)
        p.set(cx, b - 2, glow)
    _rivets(p, ((7 - k, 28), (33 + k, 28), (12, 40), (28, 40), (14, 47), (26, 47)), edge)
    _grain(p, main, dark, light, seed, 0.05)


def _neck(p: Pix) -> None:
    p.rect(17, 20, 23, 27 - RAISE, "s")
    p.rect(18, 20, 22, 24 - RAISE, "S")


# ------------------------------------------------------------------ the cast
def _talos_body(p: Pix) -> None:
    """Her grey cape behind, the fitted dark greyish-violet bodysuit with its figure (a shaped
    bust, a narrow waist, the hips, and the suit's legs to mid-thigh), and grey armour over it."""
    b = p.h
    p.poly([(4, 26), (36, 26), (40, b), (0, b)], "j")                          # the cape, in shadow behind her
    for x0, x1 in ((4, 0), (36, 40), (6, 3), (34, 37), (8, 6), (32, 34)):
        p.line(x0, 27 + abs(x0 - 20) // 6, x1, b - 1, "J")
    p.poly([(9, 25), (31, 25), (31.5, 31), (30, 38), (27, 45), (26.5, 48), (29.5, 54), (29.5, b), (11.5, b),
            (10.5, 54), (13.5, 48), (13, 45), (10, 38), (8.5, 31)], "V")     # the bodysuit's figure
    for cx in (15.3, 24.7):                                                  # the bust: lit above, shadow beneath
        p.ell(cx, 34.2, 5.5, 4.4, "v", only="V")
        p.ell(cx, 33.6, 5.4, 4.2, "u", only="Vv")
        p.ell(cx, 34.3, 4.6, 3.4, "V", only="u")
        p.set(cx - 1.5, 31.5, "l")                                           # a glint on the armoured fabric
    p.line(20, 32, 20, 38, "v")
    p.line(13.5, 44, 15, 50, "v")                                            # waist and hips
    p.line(26.5, 44, 25, 50, "v")
    p.line(11, 53, 14, 55, "u")
    p.line(29, 53, 26, 55, "u")
    # the suit's legs: a seam down each, light on the outer thigh, knee plates, a thigh pouch
    p.line(20, 55, 20, b - 1, "o")
    p.line(19.5, 54, 20.5, 54, "v")
    for x in (15.5, 24.5):
        p.line(x, 56, x, b - 1, "v")
    p.line(12.5, 56, 12.5, b - 1, "u")
    p.line(27.5, 56, 27.5, b - 1, "u")
    p.rect(13, b - 3, 18, b - 1, "T")
    p.rect(22, b - 3, 27, b - 1, "T")
    p.line(13, b - 3, 18, b - 3, "l")
    p.line(22, b - 3, 27, b - 3, "l")
    p.rect(22, 56, 26, 59, "k")
    p.line(21, 57, 28, 57, "k")
    p.set(24, 58, "q")
    p.poly([(15, 24), (25, 24), (24, 27), (16, 27)], "K")                    # the high collar
    # grey armour over the suit: pauldrons, a plated corset, a belt at the waist
    p.poly([(3, 30), (11, 24), (14, 26), (13, 31), (7, 35), (3, 36)], "T")
    p.poly([(37, 30), (29, 24), (26, 26), (27, 31), (33, 35), (37, 36)], "T")
    p.line(4, 30, 11, 25, "l")
    p.line(36, 30, 29, 25, "l")
    p.line(4, 34, 12, 30, "k")
    p.line(36, 34, 28, 30, "k")
    _rivets(p, ((6, 31), (9, 29), (34, 31), (31, 29)), "l")
    for y, x0, x1 in ((40, 14.5, 25.5), (42, 15, 25)):
        p.line(x0, y, x1, y, "T")
        p.line(x0 + 0.5, y + 1, x1 - 0.5, y + 1, "k")
    p.rect(13, 46, 27, 47, "k")
    p.rect(18, 45, 22, 48, "T")
    p.rect(19, 46, 21, 47, "q")
    p.rect(11, 50, 14, 53, "k")
    p.line(9.5, 31, 13, 45, "q")                                              # pink seams of light
    p.line(30.5, 31, 27, 45, "q")
    p.line(11, 49, 11.5, b - 4, "q")
    p.line(29, 49, 28.5, b - 4, "q")
    _grain(p, "V", "v", "u", 11, 0.05)                                        # the suit's weave
    _grain(p, "j", "K", "J", 12, 0.06)                                        # the cape's cloth
    _grain(p, "T", "k", "l", 13, 0.08)                                        # worn steel


def talos(mood: str = "", frame: int = 0) -> tuple[str, ...]:
    """Lady Talos: long silver hair, a fitted dark greyish-violet bodysuit under grey armour and a
    grey cape, the silver winged crest, the magenta ring-guarded plasma sword, and (when shielding)
    the pink honeycomb holo-shield. ``frame`` picks the flicker of the flames along the blade."""
    p = Pix(W, TALL)
    _long_hair_back(p)
    p.line(14, 8, 10, 42, "d")                        # strands in the hair behind
    p.line(26, 8, 30, 42, "d")
    p.line(17, 7, 13, 40, "h")
    _talos_body(p)
    _crest(p, 20, 28)
    _neck(p)
    _face(p, mood)
    if mood == "hurt":
        p.line(23, 9, 25, 12, "r")                    # a cut above the eye
        p.set(26, 13, "r")
        p.line(29, 34, 33, 38, "r")                   # the arrow wound at her shoulder
        p.line(30, 34, 34, 38, "Q")
    if mood == "sad":
        p.set(24, 15, "b")                            # a tear
    _long_hair_front(p, length=33)                    # locks over her shoulders, not over the figure
    if mood == "triumph":                             # the blade raised high
        p.rect(4, 26, 8, 30, "K")
        p.rect(5, 27, 7, 29, "u")
        _ring_hilt(p, 6, 23)
        p.rect(5, 30, 7, 34, "g")
        _blade(p, 6, 19, 6, 0)
        _flames(p, 6, 19, 6, 0, frame)
    elif mood == "hurt":                              # the blade lowered, guttering
        p.rect(3, 44, 7, 48, "K")
        p.rect(4, 45, 6, 47, "u")
        _ring_hilt(p, 5, 41)
        _blade(p, 5, 37, 9, 24, colour="Q", core="q", glow="F")
        if frame % 2:
            _flames(p, 5, 37, 9, 24, frame)            # it gutters: flames only now and then
    else:                                             # the blade held up before her
        p.rect(4, 44, 8, 48, "K")
        p.rect(5, 45, 7, 47, "u")
        p.rect(5, 41, 7, 52, "g")
        _ring_hilt(p, 6, 39.5)
        _blade(p, 6, 36, 6, 1 if mood != "grim" else 4)
        _flames(p, 6, 36, 6, 1 if mood != "grim" else 4, frame)
    if mood == "shield":
        p.rect(31, 40, 35, 44, "K")                   # her left gauntlet, and the shield it throws
        _holo_shield(p, 32, 38, 7, 10)
    p.outline()
    return p.rows()


def halloran(mood: str = "") -> tuple[str, ...]:
    """Captain Halloran of the Honor Guard: azure plate with silver edges, a blue cape, a closed great
    helm with silver wings and a blue plume, and the crested kite shield of the Guard."""
    p = Pix()
    p.poly([(4, 30), (36, 30), (40, 64), (0, 64)], "N")             # the cape behind
    _grain(p, "N", "a", "n", 25, 0.06)
    _knight_body(p, seed=31)
    p.line(2, 33, 12, 27, "Y")
    p.line(38, 33, 28, 27, "Y")                                      # silver edges on the pauldrons
    _crest(p, 20, 35 - RAISE, "C", "c")
    _great_helm(p, visor="B" if mood != "worried" else "L")
    # the kite shield of the Honor Guard on his left arm, the crest on it
    p.poly([(29, 34), (38, 34), (38, 44), (33.5, 52), (29, 44)], "n")
    p.line(29, 34, 38, 34, "Y")
    p.line(38, 34, 38, 44, "Y")
    p.line(29, 34, 29, 44, "Y")
    p.line(29, 44, 33.5, 52, "Y")
    p.line(38, 44, 33.5, 52, "Y")
    _crest(p, 33.5, 39, "B", "L")
    p.outline()
    return p.rows()


def _great_helm(p: Pix, cx: float = 20, top: float = 3, visor: str = "B") -> None:
    """The Honor Guard's great helm: closed, a cyan T of a visor, silver wings, a blue plume."""
    p.poly([(cx - 7, top + 6), (cx + 7, top + 6), (cx + 7.5, top + 17), (cx + 4, top + 21), (cx - 4, top + 21),
            (cx - 7.5, top + 17)], "A")
    p.ell(cx, top + 6.5, 7, 5.5, "A")
    p.ell(cx - 3, top + 6, 2.5, 3.5, "L", only="A")
    p.rect(int(cx - 5), int(top + 10), int(cx + 5), int(top + 11), "N")
    p.rect(int(cx - 4), int(top + 10), int(cx + 4), int(top + 10), visor)
    p.rect(int(cx), int(top + 11), int(cx), int(top + 16), visor)
    p.line(cx, top + 1, cx, top + 9, "Y")                                   # the silver ridge
    for s in (-1, 1):                                                        # the wings
        p.poly([(cx + s * 6.5, top + 8), (cx + s * 12, top - 1), (cx + s * 11, top + 4), (cx + s * 8, top + 10)], "Y")
        p.line(cx + s * 7, top + 7, cx + s * 11, top + 1, "y")
    p.poly([(cx - 1, top), (cx + 1, top), (cx + 2, top - 4), (cx - 3, top - 3)], "n")   # the plume
    p.poly([(cx - 4, top + 20), (cx + 4, top + 20), (cx + 3, top + 23), (cx - 3, top + 23)], "a")   # the gorget


def _azure_helm(p: Pix, cx: float = 20, top: float = 4, visor: str = "B", plume: str = "") -> None:
    """An azure knight's closed helm: steel-blue, a glowing visor slit, silver ridge."""
    p.ell(cx, top + 9, 7.2, 9.5, "A")
    p.ell(cx - 2, top + 7, 3, 5, "L", only="A")
    p.rect(int(cx - 5), int(top + 9), int(cx + 5), int(top + 10), "N")
    p.rect(int(cx - 4), int(top + 9), int(cx + 4), int(top + 9), visor)
    p.line(cx, top, cx, top + 7, "Y")
    p.poly([(cx - 4, top + 14), (cx + 4, top + 14), (cx + 2, top + 18), (cx - 2, top + 18)], "a")
    if plume:
        p.poly([(cx - 1, top - 1), (cx + 1, top - 1), (cx + 6, top + 4), (cx + 3, top + 5)], plume)


def sera(mood: str = "") -> tuple[str, ...]:
    """Sera of the Azure Knights: closed steel-blue helm with a cyan slit and a blue plume, a cyan
    plasma sword, a hexagonal holo-shield."""
    p = Pix()
    _knight_body(p, seed=32)
    _crest(p, 20, 35 - RAISE)
    _azure_helm(p, plume="n")
    p.rect(30, 43, 34, 47, "a")
    p.rect(31, 44, 33, 46, "L")
    _blade(p, 32, 42, 34, 14, colour="B", core="b", glow="n")
    p.rect(31, 42, 33, 50, "y")
    p.rect(29, 41, 35, 42, "Y")                                      # a plain crossguard
    hx, hy = 7, 40
    pts = [(hx - 5, hy - 7), (hx + 5, hy - 7), (hx + 7, hy), (hx + 5, hy + 7), (hx - 5, hy + 7), (hx - 7, hy)]
    p.poly(pts, "n")
    for i in range(len(pts)):
        p.line(*pts[i - 1], *pts[i], "B")
    p.line(hx - 4, hy, hx + 4, hy, "B")
    p.line(hx, hy - 6, hx, hy + 6, "B")
    p.outline()
    return p.rows()


def kestrel(mood: str = "") -> tuple[str, ...]:
    """Kestrel, a plasma archer: light azure armour, a closed helm with a wide cyan visor under a blue
    cowl, and the bow's string of light."""
    p = Pix()
    _knight_body(p, seed=33)
    _crest(p, 20, 35 - RAISE)
    p.ell(20, 12.5, 8.5, 10.5, "n")                                    # the cowl
    p.line(11.5, 14, 13, 25, "N")
    p.line(28.5, 14, 27, 25, "N")
    p.ell(20, 13, 6.4, 8, "A")                                        # the helm inside it
    p.ell(18, 11, 2.4, 3.5, "L", only="A")
    p.rect(14, 12, 26, 14, "N")
    p.rect(15, 13, 25, 13, "B")                                       # a wide visor, for an archer's eye
    p.poly([(16, 19), (24, 19), (23, 22), (17, 22)], "a")
    p.line(20, 15, 20, 20, "a")
    # the bow, held across, its string of light
    for t in range(0, 31):
        a = math.radians(-70 + t * 140 / 30)
        p.set(33 + math.cos(a) * 6, 38 + math.sin(a) * 15, "Y")
    p.line(37, 24, 37, 52, "B")
    p.line(24, 38, 37, 38, "b")                                      # an arrow of light, nocked
    p.outline()
    return p.rows()


def brannoc(mood: str = "") -> tuple[str, ...]:
    """Brannoc of the Honor Battalion: heavy power armour, a cyan-visored helm, a plasma cannon on
    his shoulder and a tower shield."""
    p = Pix()
    _knight_body(p, heavy=True, seed=34)
    _crest(p, 20, 32)
    p.ell(20, 14, 8.5, 9.5, "A")
    p.ell(17, 11, 3, 4, "L", only="A")
    p.rect(13, 14, 27, 16, "N")
    p.rect(14, 15, 26, 15, "B")
    p.poly([(14, 21), (26, 21), (24, 26), (16, 26)], "a")
    p.rect(18, 22, 22, 25, "B" if mood != "grim" else "n")           # vents on the jaw
    # the cannon over his right shoulder
    p.rect(26, 18, 39, 23, "a")
    p.rect(27, 19, 38, 22, "y")
    for x in range(28, 38, 3):
        p.rect(x, 19, x + 1, 22, "B")
    p.ell(39, 20.5, 1.2, 2.5, "b")
    # the tower shield on his left arm
    p.poly([(0, 34), (9, 32), (11, 60), (0, 62)], "N")
    p.line(0, 34, 9, 32, "Y")
    p.line(4, 36, 5, 58, "B")
    p.outline()
    return p.rows()


def vlad(mood: str = "") -> tuple[str, ...]:
    """Vlad Wilhelmson: once of the Honor Guard, now crowned in the void: black armour veined with
    deep violet, a crown of darkness, iron-grey hair, and eyes burning her stolen pink."""
    p = Pix()
    p.poly([(3, 28), (37, 28), (40, 64), (0, 64)], "F")              # the void, wrapped round him
    for x in range(1, 40, 4):
        p.line(x, 63, x + (2 if x % 2 else -2), 48, "Z")
    _knight_body(p, main="X", dark="K", light="x", edge="Z", glow="z", under="K", seed=35)
    for side in (-1, 1):                                             # spikes on his pauldrons
        cx = 20 + side * 14
        for dx in (-3, 0, 3):
            p.poly([(cx + dx - 1.2, 25), (cx + dx + 1.2, 25), (cx + dx + side * 1.5, 19)], "X")
            p.set(cx + dx + side * 1.5, 20, "Z")
    p.rect(15, 22, 25, 26, "x")                                      # a high black gorget
    for y in (23, 25):
        p.line(15, y, 25, y, "Z")
    for y in (31, 35):                                               # violet seams in the breastplate
        p.line(12, y, 28, y, "z")
    p.line(13, 54, 13, 61, "z")
    p.line(27, 54, 27, 61, "z")
    # the old crest, cut away: a scar where the wings were
    p.line(14, 30, 26, 33, "c")
    _grain(p, "F", "Z", "X", 24, 0.05)
    _neck(p)
    p.ell(20, 8, 7, 5, "y")                                          # iron-grey hair, swept back
    _face(p, "cold" if mood != "smile" else "smile", eyes="O", male=True, old=True)
    p.rect(21, 11, 25, 15, "K")                                      # the eye patch over his left eye
    p.line(25, 11, 27, 9, "K")
    p.line(21, 11, 14, 8, "K")                                       # and its strap across his brow
    p.set(23, 13, "x")
    p.line(25, 9, 23, 17, "r")                                       # an old scar down his cheek
    p.poly([(15, 18.5), (25, 18.5), (24, 22), (21, 24), (19, 24), (16, 22)], "y", only="Ssm")  # a short grey beard
    p.rect(18, 19, 22, 19, "D")                                      # his mouth: a dark line in the beard
    if mood == "smile":
        p.set(17, 18, "D")
        p.set(23, 18, "D")
    elif mood == "shaken":
        p.rect(19, 20, 21, 20, "D")
    # the crown of darkness: black spikes with pink sparks at their tips
    p.rect(11, 4, 29, 6, "X")
    for i, x in enumerate(range(12, 29, 4)):
        tall = 7 if i == 2 else (5 if i in (1, 3) else 4)
        p.poly([(x - 2, 4.5), (x + 2, 4.5), (x, 4.5 - tall)], "X")
        p.set(x, 5 - tall + 1, "I")
    for x in range(12, 29, 2):
        p.set(x, 5, "Z")
    p.set(20, 5, "I")
    if mood != "shaken":
        p.set(16, 13, "w")                                           # a glint in the violet eye
    p.outline()
    return p.rows()


CAST: dict[str, tuple[Callable[[str], tuple[str, ...]], tuple[str, ...]]] = {
    "talos": (talos, ("grim", "defiant", "sad", "shield", "hurt", "shaken", "triumph")),
    "halloran": (halloran, ("worried", "proud")),
    "sera": (sera, ("ready",)),
    "kestrel": (kestrel, ("ready",)),
    "brannoc": (brannoc, ("grim",)),
    "vlad": (vlad, ("smile", "cold", "shaken")),
}


def portraits() -> dict[tuple[str, str], object]:
    """Every portrait in every mood, keyed as NovelArt wants them."""
    pal = {k: v for k, v in PALETTE.items() if v}
    out = {}
    for key, (draw, moods) in CAST.items():
        for mood in ("",) + moods:
            if key == "talos":                                       # her blade's flames flicker
                out[(key, mood)] = [(talos(mood, f), pal) for f in range(FRAMES)]
            else:
                out[(key, mood)] = (draw(mood), pal)
    return out


# ------------------------------------------------------------------ backgrounds
def _mix(a: str, b: str, t: float) -> str:
    ra, ga, ba = (int(a[i:i + 2], 16) for i in (1, 3, 5))
    rb, gb, bb = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    t = max(0.0, min(1.0, t))
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * t), round(ga + (gb - ga) * t), round(ba + (bb - ba) * t))


def _corridor(c: PixelCanvas, t: float, light: str, glow: float) -> tuple[int, int, int, int]:
    """A bulkhead corridor in one-point perspective: floor, ceiling, ribbed walls, lights along
    the ceiling pulsing ``light``. Returns the far wall's box."""
    W, H = c.width, c.height
    fx0, fx1, fy0, fy1 = int(W * 0.36), int(W * 0.64), int(H * 0.22), int(H * 0.68)
    c.fill("#14161e")
    for y in range(H):                                            # ceiling and floor bands
        if y < fy0:
            k = y / max(1, fy0)
            c.fill(_mix("#0a0b10", "#1c2030", k), 0, y, W, 1)
        elif y > fy1:
            k = (y - fy1) / max(1, H - fy1)
            c.fill(_mix("#22252e", "#0c0d12", k), 0, y, W, 1)
    for y in range(fy0, fy1 + 1):                                 # side walls
        c.fill("#1a1d28", 0, y, fx0, 1)
        c.fill("#1a1d28", fx1, y, W - fx1, 1)
    for i in range(1, 7):                                         # ribs, closer together towards the far wall
        k = 1 - 0.6 ** i
        lx = int(fx0 * k)
        rx = int(W - (W - fx1) * k)
        top, bot = int(fy0 * k), int(H - (H - fy1) * k)
        for x in (lx, rx):
            c.line(x, top, x, bot, "#2c3142")
        c.line(lx, top, rx, top, "#262a38")
        c.line(lx, bot, rx, bot, "#2a2e3a")
        on = (math.sin(t * 3.0 - i) * 0.5 + 0.5) * glow + (1 - glow)
        lamp = _mix("#3a1010", light, on)
        c.fill(lamp, lx + 1, top + 1, max(1, (rx - lx) // 10), 1)
        c.fill(lamp, rx - max(1, (rx - lx) // 10), top + 1, max(1, (rx - lx) // 10), 1)
    c.rect(fx0, fy0, fx1 - fx0, fy1 - fy0, "#262a36", fill=True)
    return fx0, fy0, fx1, fy1


def gate_hall(c: PixelCanvas, t: float) -> None:
    """Inside Helms Gate: the bulkheads under red alarm light, the great doors shut at the end."""
    fx0, fy0, fx1, fy1 = _corridor(c, t, "#ff2a2a", 0.8)
    mid = (fx0 + fx1) // 2
    c.rect(fx0 + 1, fy0 + 1, mid - fx0 - 1, fy1 - fy0 - 1, "#3a4258", fill=True)
    c.rect(mid + 1, fy0 + 1, fx1 - mid - 2, fy1 - fy0 - 1, "#3a4258", fill=True)
    c.line(mid, fy0, mid, fy1, "#0c0d12")
    for y in range(fy0 + 3, fy1, 4):
        c.line(fx0 + 2, y, fx1 - 3, y, "#2a3042")
    pulse = math.sin(t * 3.0) * 0.5 + 0.5
    c.fill(_mix("#401010", "#ff3030", pulse), mid - 2, fy0 - 2, 5, 1)          # the alarm over the doors
    shake = int(math.sin(t * 7.0) * 1.2) if int(t) % 3 == 0 else 0
    c.line(mid + shake, fy0 + 2, mid + shake, fy1 - 2, "#0c0d12")


def _void_assassin() -> tuple[str, ...]:
    """A void assassin, small, for the backdrop: hooded, cloaked, eyes of stolen pink, a violet
    dagger in each hand."""
    p = Pix(16, 26)
    p.poly([(5, 2), (11, 2), (13, 7), (12, 11), (4, 11), (3, 7)], "X")       # the hood
    p.rect(6, 6, 10, 8, "K")
    p.set(6.5, 7, "I")
    p.set(9.5, 7, "I")
    p.poly([(3, 11), (13, 11), (15, 24), (1, 24)], "x")                     # the cloak
    p.poly([(5, 11), (11, 11), (10, 19), (6, 19)], "X")
    p.line(8, 11, 8, 19, "z")
    p.rect(5, 19, 7, 25, "X")                                               # legs
    p.rect(9, 19, 11, 25, "X")
    p.line(2, 15, 0, 10, "z")                                               # the twin daggers
    p.line(14, 15, 16, 10, "z")
    p.set(0, 10, "i")
    p.set(15, 11, "i")
    p.outline()
    return p.rows()


def _void_soldier() -> tuple[str, ...]:
    """A void soldier, small, for the backdrop: a black helm with a violet visor, plate, a rifle."""
    p = Pix(18, 26)
    p.ell(9, 5, 3.5, 4, "X")                                                # helm
    p.rect(6, 4, 12, 5, "z")                                                # visor
    p.poly([(3, 9), (15, 9), (14, 18), (4, 18)], "X")                       # breastplate
    p.poly([(2, 9), (6, 8), (6, 12), (2, 12)], "x")                         # pauldrons
    p.poly([(16, 9), (12, 8), (12, 12), (16, 12)], "x")
    p.line(9, 9, 9, 18, "Z")
    p.rect(5, 18, 8, 25, "X")
    p.rect(10, 18, 13, 25, "X")
    p.rect(1, 13, 17, 14, "K")                                              # the rifle across him
    p.rect(14, 12, 17, 12, "z")
    p.set(17, 13, "I")
    p.outline()
    return p.rows()


_BACKDROP: dict[str, tuple[str, ...]] = {}


def breach(c: PixelCanvas, t: float) -> None:
    """The breach: the great doors torn open, the void beyond, and its knights' stolen pink eyes."""
    fx0, fy0, fx1, fy1 = _corridor(c, t, "#ff2a2a", 0.4)
    w, h = fx1 - fx0, fy1 - fy0
    for y in range(fy0, fy1 + 1):                                 # the void beyond, deep violet
        k = (y - fy0) / max(1, h)
        c.fill(_mix("#2a1040", "#08040c", k), fx0, y, w, 1)
    for i in range(8):                                            # the torn edges of the doors
        y = fy0 + i * h // 8
        c.line(fx0, y, fx0 + (3 if i % 2 else 1), y + h // 8, "#3a4258")
        c.line(fx1, y, fx1 - (3 if i % 2 else 1), y + h // 8, "#3a4258")
    for k in range(9):                                            # void knights in the dark, pink eyes
        x = fx0 + 3 + (k * 7) % max(4, w - 6)
        y = fy1 - 4 - (k * 3) % max(2, h // 3)
        c.fill("#0c0810", x - 1, y - 1, 3, 6)
        flick = 1 if math.sin(t * 2 + k) > -0.7 else 0
        if flick:
            c.set(x - 1, y, "#ff5ac8")
            c.set(x + 1, y, "#ff5ac8")
    if not _BACKDROP:
        _BACKDROP["assassin"], _BACKDROP["soldier"] = _void_assassin(), _void_soldier()
    pal = {k: v for k, v in PALETTE.items() if v}
    glow = {**pal, "I": "#ff5ac8" if math.sin(t * 3) > -0.6 else "#8a2a6a"}
    for name, at, bob in (("assassin", 0.3, 0.0), ("soldier", 0.72, 1.7)):  # in the doorway, close
        rows = _BACKDROP[name]
        scale = max(0.5, h * 0.8 / len(rows))
        x = fx0 + w * at
        y = fy1 + math.sin(t * 1.4 + bob) * 0.6
        c.blit_transformed(x, y, rows, glow, scale=scale, pivot=(len(rows[0]) / 2, len(rows)))
    for k in range(14):                                           # dust falling
        x = (k * 37 + int(t * 9)) % c.width
        y = (k * 23 + int(t * 14)) % c.height
        c.set(x, y, "#4a4a58")


def tunnels(c: PixelCanvas, t: float) -> None:
    """The old tunnels under the gate: rough stone arches, a lamp swinging, the dark ahead."""
    W, H = c.width, c.height
    c.fill("#0a0908")
    for i in range(6, 0, -1):                                     # arches, nearer ones bigger
        k = i / 6
        rx, ry = W * 0.48 * k, H * 0.55 * k
        cx, cy = W / 2, H * 0.62
        shade = _mix("#3a3228", "#0e0c0a", 1 - k)
        for a in range(0, 181, 3):
            x = cx + math.cos(math.radians(a)) * rx
            y = cy - math.sin(math.radians(a)) * ry
            c.set(int(x), int(y), shade)
            c.set(int(x), int(y) + 1, shade)
        c.line(int(cx - rx), int(cy), int(cx - rx), H - 1, shade)
        c.line(int(cx + rx), int(cy), int(cx + rx), H - 1, shade)
    sway = math.sin(t * 1.6) * W * 0.04
    lx, ly = int(W * 0.5 + sway), int(H * 0.2)
    c.line(int(W * 0.5), 0, lx, ly, "#2a241c")
    for r, col in ((5, "#3a2a10"), (3, "#7a5a20"), (1, "#ffd27a")):
        c.circle(lx, ly + 1, r, col, fill=True)
    c.fill("#1a1712", 0, int(H * 0.85), W, H)


def dawn(c: PixelCanvas, t: float) -> None:
    """Dawn over Helms Gate: a sky going from night to rose and gold, mountains, the gate's towers."""
    W, H = c.width, c.height
    for y in range(H):
        k = y / max(1, H)
        col = _mix("#1a1840", "#c86a7a", k * 1.4) if k < 0.6 else _mix("#e8906a", "#ffd27a", (k - 0.6) * 2.5)
        c.fill(col, 0, y, W, 1)
    sun = int(H * 0.62 - min(H * 0.1, t * 0.4))
    c.circle(W // 2, sun, max(2, H // 8), "#fff0c0", fill=True)
    for k, (base, col) in enumerate(((0.62, "#4a3a58"), (0.72, "#2e2440"))):    # two ranges of mountains
        for x in range(W):
            y = H * base - (math.sin(x * 0.11 + k * 2) * 0.5 + math.sin(x * 0.037 + k) * 0.5 + 1) * H * 0.07
            c.line(x, int(y), x, H - 1, col)
    gx0, gx1 = int(W * 0.38), int(W * 0.62)                       # the gate, black against the dawn
    c.rect(gx0, int(H * 0.5), gx1 - gx0, H, "#14101c", fill=True)
    for x in (gx0, gx1 - max(3, W // 20)):
        c.rect(x, int(H * 0.38), max(3, W // 20), H, "#14101c", fill=True)
    c.rect((gx0 + gx1) // 2 - 2, int(H * 0.62), 5, H, "#3a2a20", fill=True)
    for k in range(6):                                            # embers drifting up
        x = (k * 41 + int(t * 6)) % W
        y = H - 1 - (k * 17 + int(t * 10)) % H
        c.set(x, y, "#ffb060")


def void_hall(c: PixelCanvas, t: float) -> None:
    """The hall of black glass in the northern deep, where the void keeps its crown."""
    W, H = c.width, c.height
    for y in range(H):
        c.fill(_mix("#06040a", "#1a0c26", y / max(1, H)), 0, y, W, 1)
    for i in range(7):                                            # glass pillars, glinting pink
        x = int(W * (0.08 + i * 0.14))
        c.rect(x, int(H * 0.1), max(2, W // 30), int(H * 0.75), "#120c1a", fill=True)
        glint = int((t * 0.7 + i * 0.3) * 10) % 10 == 0
        c.line(x, int(H * 0.1), x, int(H * 0.85), "#ff5ac8" if glint else "#3a2a4a")
    c.rect(int(W * 0.42), int(H * 0.72), int(W * 0.16), int(H * 0.14), "#1c1424", fill=True)   # the altar
    c.fill("#0a0610", 0, int(H * 0.86), W, H)


BACKGROUNDS: dict[str, Callable[[PixelCanvas, float], None]] = {
    "gate-hall": gate_hall, "breach": breach, "tunnels": tunnels, "dawn": dawn, "void-hall": void_hall,
}


def art() -> NovelArt:
    """Every picture of the story, ready for :class:`~hearthglyph.engine.novel.NovelScene`."""
    return NovelArt(backgrounds=dict(BACKGROUNDS), portraits=portraits())


__all__ = ["Pix", "PALETTE", "CAST", "BACKGROUNDS", "art", "portraits", "talos", "halloran", "sera", "kestrel",
           "brannoc", "vlad", "gate_hall", "breach", "tunnels", "dawn", "void_hall", "W", "H"]
