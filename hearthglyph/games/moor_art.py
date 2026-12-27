"""The pictures of Lady Talos: Into the Moor, all drawn in code: a picture for every card, the
void's soldiers close up with their weapons, and Envordius Moor behind them.

Each card's picture is a :class:`~hearthglyph.games.talos_art.Pix` grid (32 × 24, or 40 × 30
for a face), painted with the same shapes and parts as the novel's portraits and finished with
an outline. Some are faces with their weapons (Lady Talos and her blade, the knights of the
guard), some the weapons alone (her ring-guarded blade, the honeycomb holo-shield, the plasma
core), some the land; some have frames, so the flames along a blade flicker. :func:`card_picture` gives one, :func:`foe_picture` a foe, and
:func:`moor` paints the moor onto a :class:`~hearthglyph.term.pixels.PixelCanvas`.
"""
from __future__ import annotations

import math
import random
from collections.abc import Callable
from functools import lru_cache

from ..term.pixels import PixelCanvas
from .talos_art import (PALETTE, Pix, _blade, _crest, _flames, _grain, _holo_shield, _mix, _ring_hilt, brannoc,
                        halloran, kestrel, sera, talos, vlad)

__all__ = ["CW", "CH", "FW", "FH", "FRAMES", "COLOURS", "CARD_ART", "FOE_ART", "card_picture", "foe_picture",
           "hero_picture", "moor", "palette"]

CW, CH = 32, 24                   # a card's picture
FW, FH = 32, 36                   # a foe, close up: head, shoulders and weapon
FRAMES = 4

# The palette: the novel's, and a few more for the moor and the void's own glow.
COLOURS = dict(PALETTE)
COLOURS.update({
    "1": "#b44cff", "2": "#ecc4ff", "3": "#302b3c", "4": "#4c4462", "5": "#120e1a",     # void glow, plate
    "6": "#1e1630", "7": "#2e2244", "8": "#47335e", "9": "#6a4a7e",                       # moor sky, dusk
    "!": "#0e0c12", "@": "#2a2620", "#": "#4a4230",                                        # peat, ground
    "$": "#0a1a30", "%": "#123a66", "&": "#2a6ab0",                                        # azure hall
    "*": "#ffb27a", "+": "#ffe6b0", "=": "#ff7a4a",                                        # dawn, embers
    "~": "#3a8cff", "^": "#cfe8ff",                                                        # gauntlet sparks
})


def palette() -> dict[str, str]:
    """Every colour the pictures use, as :meth:`PixelCanvas.blit` takes it."""
    return {k: v for k, v in COLOURS.items() if v}


# ------------------------------------------------------------------ backdrops for the cards
def _sky(p: Pix, bands: str, ground: str = "", horizon: int = 17) -> None:
    """Bands of sky from the top down, and the ground below the horizon."""
    for y in range(p.h):
        if ground and y >= horizon:
            k = ground[min(len(ground) - 1, (y - horizon) * len(ground) // max(1, p.h - horizon))]
        else:
            k = bands[min(len(bands) - 1, y * len(bands) // max(1, horizon if ground else p.h))]
        p.rect(0, y, p.w - 1, y, k)


def _moor_back(p: Pix, seed: int = 1) -> None:
    """Envordius Moor at dusk: violet sky, low hills, a dead tree, peat."""
    _sky(p, "5667788", "@!!", 17)
    rng = random.Random(seed)
    for x in range(p.w):                                     # low hills
        top = 15 + round(1.5 * math.sin(x * 0.35 + seed) + rng.random() * 0.6)
        p.rect(x, top, x, 16, "6")
    tx = 4 + seed * 7 % 24
    p.line(tx, 16, tx, 9, "!")                                # a dead tree
    p.line(tx, 11, tx - 3, 8, "!")
    p.line(tx, 12, tx + 2, 9, "!")
    for _ in range(5):                                        # stars, faint
        p.set(rng.randrange(p.w), rng.randrange(8), "9")


def _hall_back(p: Pix) -> None:
    """The azure hall of the guard: steel-blue, a row of lamps."""
    _sky(p, "$$%%%$$")
    for x in range(2, p.w, 8):
        p.rect(x, 0, x, p.h - 1, "N")
        p.set(x, 4, "B")


def _dark_back(p: Pix, glow: str = "Q") -> None:
    _sky(p, "55666655")
    p.ell(p.w / 2, p.h / 2, 13, 10, "7")
    p.ell(p.w / 2, p.h / 2, 9, 7, "8")


# ------------------------------------------------------------------ the cards' pictures
def _gauntlet(p: Pix, x: float, y: float) -> None:
    """Her gauntleted hand on a grip."""
    p.rect(int(x - 2), int(y - 1), int(x + 2), int(y + 2), "K")
    p.rect(int(x - 1), int(y), int(x + 1), int(y + 1), "u")
    p.set(x + 2, y - 1, "l")


def art_slash(frame: int) -> Pix:
    """Her face, and the blade held up beside it, flames running along it."""
    p = _face_card(talos("grim", frame), lambda q: _moor_back(q, 1))
    for i in range(10):                                       # a swing's trail behind it
        a = math.radians(250 + i * 8)
        p.set(6 + math.cos(a) * 30, 34 + math.sin(a) * 30, "Q")
    return p


def art_twin(frame: int) -> Pix:
    p = Pix(CW, CH)
    _moor_back(p, 2)
    _blade(p, 7, 19, 25, 3)
    _blade(p, 25, 19, 7, 3)
    _flames(p, 7, 19, 25, 3, frame)
    _flames(p, 25, 19, 7, 3, frame + 2)
    p.ell(16, 11, 2, 2, "p")                                  # where they cross
    _ring_hilt(p, 5, 21, 2)
    _ring_hilt(p, 27, 21, 2)
    return p


def art_sweep(frame: int) -> Pix:
    p = Pix(CW, CH)
    _moor_back(p, 3)
    for x in (6, 13, 20):                                     # the void, hooded, swept aside
        p.poly([(x, 20), (x + 2, 12), (x + 4, 20)], "X")
        p.ell(x + 2, 12, 1.6, 1.8, "X")
        p.set(x + 2, 12, "I")
    for i in range(26):                                       # the wide arc of the blade
        a = math.radians(150 + i * 5)
        for r, k in ((17, "q"), (16, "P"), (15, "Q")):
            p.set(16 + math.cos(a) * r * 1.2, 24 + math.sin(a) * r * 0.8, k)
    _blade(p, 26, 14, 31, 4)
    _flames(p, 26, 14, 31, 4, frame)
    _ring_hilt(p, 25, 16, 2)
    return p


def _crop(rows: tuple[str, ...], x: int, y: int, w: int = CW, h: int = CH) -> list[str]:
    return [r[x:x + w].ljust(w, ".") for r in rows[y:y + h]]


FACE_W, FACE_H = 40, 30           # a face with its weapon: the top of a portrait


def _face_card(rows: tuple[str, ...], back: Callable[[Pix], None], y: int = 0) -> Pix:
    """A portrait's head and shoulders, with what they hold, over a backdrop."""
    p = Pix(FACE_W, FACE_H)
    back(p)
    _over(p, _crop(rows, 0, y, FACE_W, FACE_H))
    return p


def _over(p: Pix, rows: list[str]) -> None:
    for y, r in enumerate(rows):
        for x, k in enumerate(r):
            if k != ".":
                p.set(x, y, k)


def art_tourmaline(frame: int) -> Pix:
    """Her face, close, the pink of her birthstone flaring by it."""
    p = Pix(CW, CH)
    _dark_back(p)
    _over(p, _crop(talos("defiant", frame), 4, 2))
    for i, (gx, gy) in enumerate(((27, 4), (4, 6), (28, 15))):
        if (frame + i) % 2 == 0:
            p.set(gx, gy, "p")
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                p.set(gx + dx, gy + dy, "P")
    return p


def art_heir(frame: int) -> Pix:
    """The heir of Hearth, her blade raised high."""
    p = Pix(CW, CH)
    _sky(p, "****++")
    p.ell(16, 24, 18, 6, "=")
    _over(p, _crop(talos("triumph", frame), 0, 0))
    return p


def art_shield(frame: int) -> Pix:
    """Her face over the honeycomb shield thrown from her gauntlet, violet arrows breaking on it."""
    p = _face_card(talos("shield", frame), lambda q: _moor_back(q, 4), y=6)
    for i, y in enumerate((6, 14, 22)):
        x = 33 - (frame * 2 + i * 3) % 6
        if p.get(x, y) in "56789!@":
            p.line(x, y, x + 6, y, "1")
            p.set(x, y, "2")
    return p


def art_honeycomb(frame: int) -> Pix:
    p = Pix(CW, CH)
    _moor_back(p, 5)
    for row in range(5):                                      # a wall of light, cell by cell
        for col in range(6):
            hx, hy = 3 + col * 5 + (2 if row % 2 else 0), 3 + row * 4
            p.poly([(hx - 2, hy), (hx - 1, hy - 2), (hx + 1, hy - 2), (hx + 2, hy), (hx + 1, hy + 2), (hx - 1, hy + 2)],
                   "Q" if (row + col + frame) % 4 else "q")
            p.set(hx, hy, "q")
    p.ell(16, 18, 3, 5, "K")                                  # her shape behind it
    p.ell(16, 12, 2, 2.2, "K")
    return p


def art_rally(frame: int) -> Pix:
    p = Pix(CW, CH)
    _hall_back(p)
    for cx, top in ((7, 7), (25, 7), (16, 4)):                # the guard, helmed
        p.ell(cx, top + 6, 4.5, 6, "A")
        p.ell(cx - 1.5, top + 4, 1.6, 3, "L", only="A")
        p.rect(int(cx - 3), int(top + 6), int(cx + 3), int(top + 6), "B")
        p.line(cx, top, cx, top + 4, "Y")
        p.poly([(cx - 6, top + 12), (cx + 6, top + 12), (cx + 7, CH), (cx - 7, CH)], "a")
        _crest(p, cx, top + 15)
    p.line(29, 1, 29, 22, "Y")                                # a spear raised, a pennant
    p.poly([(29, 1), (23, 3), (29, 5)], "n")
    return p


def art_volley(frame: int) -> Pix:
    """Kestrel, helmed under her cowl, and her cyan arrows falling."""
    p = _face_card(kestrel("ready"), _hall_back)
    for i in range(6):
        x = (i * 9 + frame * 3) % 44 - 4
        y = (i * 7 + frame * 2) % 26
        if p.get(x, y) in "$%&N":
            p.line(x, y, x + 4, y + 3, "B")
            p.set(x + 4, y + 3, "b")
    return p


def art_spark(frame: int) -> Pix:
    p = Pix(CW, CH)
    _dark_back(p)
    p.poly([(10, 23), (11, 15), (21, 15), (22, 23)], "k")     # her left gauntlet, the fist
    p.rect(11, 18, 21, 19, "~")                               # its band of blue light
    p.ell(16, 12, 7, 5, "T")
    p.ell(13, 10, 3, 2, "l", only="T")
    for x in (12, 15, 18):
        p.line(x, 8, x, 13, "k")
    p.rect(9, 11, 11, 15, "T")                                # the thumb
    rng = random.Random(frame)
    for _ in range(5):                                        # blue lightning off the knuckles
        x, y = 16 + rng.uniform(-6, 6), 7
        for _ in range(5):
            nx, ny = x + rng.uniform(-3, 3), y - rng.uniform(1, 2)
            p.line(x, y, nx, ny, "~")
            x, y = nx, ny
        p.set(x, y, "^")
    return p


def art_brand(frame: int) -> Pix:
    p = Pix(CW, CH)
    _dark_back(p)
    for i in range(16):                                       # embers rising
        rng = random.Random(i)
        x = rng.randrange(4, 28)
        y = (rng.randrange(24) - frame * 2) % 24
        p.set(x, y, "=" if i % 3 else "*")
    p.ell(16, 13, 8, 8, "Q")
    p.ell(16, 13, 6, 6, "5")
    _crest(p, 16, 11, metal="P", shade="Q")                   # the crest burning
    _flames(p, 10, 21, 22, 21, frame)
    _flames(p, 9, 18, 9, 8, frame + 1)
    _flames(p, 23, 18, 23, 8, frame + 2)
    return p


def art_breath(frame: int) -> Pix:
    p = Pix(CW, CH)
    _sky(p, "6789*++", "!!", 16)
    p.ell(16, 16, 4, 4, "+")                                  # the sun coming up
    for x in range(p.w):
        top = 14 + round(2 * math.sin(x * 0.4))
        p.rect(x, top, x, 15, "5")
    p.poly([(21, 15), (14 - frame % 2, 18), (16, 23), (21, 23)], "J")   # the cape lifting in the wind
    p.poly([(20, 23), (21, 14), (25, 14), (26, 23)], "V")       # her, looking out over the moor
    p.rect(21, 14, 25, 15, "T")
    p.ell(23, 11, 2.2, 2.6, "H")
    p.poly([(21, 11), (25, 11), (26, 17), (20, 17)], "H")       # long silver hair
    p.line(23, 17, 23, 23, "P")
    return p


def art_core(frame: int) -> Pix:
    p = Pix(CW, CH)
    _dark_back(p)
    p.ell(16, 12, 6, 6, "Q")
    p.ell(16, 12, 4.5, 4.5, "P")
    p.ell(15, 11, 2.2, 2.2, "p")
    for k in range(3):                                        # arcs circling it
        for i in range(30):
            a = math.radians(i * 12 + frame * 15 + k * 60)
            x = 16 + math.cos(a) * 11
            y = 12 + math.sin(a) * 4
            rx, ry = x - 16, y - 12
            ang = math.radians(k * 60)
            px, py = 16 + rx * math.cos(ang) - ry * math.sin(ang) * 2, 12 + rx * math.sin(ang) * 0.4 + ry * math.cos(ang)
            if p.get(int(round(px)), int(round(py))) not in "QPp":
                p.set(px, py, "q" if i % 3 else "p")
    return p


def art_aegis(frame: int) -> Pix:
    p = Pix(CW, CH)
    _moor_back(p, 6)
    for i in range(12):                                       # thorns of light
        a = math.radians(i * 30 + frame * 7)
        p.line(16 + math.cos(a) * 9, 12 + math.sin(a) * 9, 16 + math.cos(a) * 14, 12 + math.sin(a) * 11, "q")
    _holo_shield(p, 16, 12, 8, 10)
    return p


def art_cannon(frame: int) -> Pix:
    """Brannoc of the Honor Battalion, the cannon on his shoulder firing."""
    p = _face_card(brannoc("grim"), lambda q: _moor_back(q, 7))
    if frame % 2 == 0:                                        # the muzzle flash
        p.ell(38, 10, 2.5, 2.5, "b")
        p.set(38, 10, "w")
    return p


def art_sera(frame: int) -> Pix:
    """Sera of the Azure Knights, her cyan blade up."""
    p = _face_card(sera("ready"), _hall_back)
    if frame % 2:
        p.set(31, 15, "b")
    return p


def art_order(frame: int) -> Pix:
    """Captain Halloran in the great helm of the Honor Guard, the crested shield before him."""
    return _face_card(halloran("proud"), _hall_back)


def art_crest(frame: int) -> Pix:
    p = Pix(CW, CH)
    _dark_back(p)
    cx, cy = 16, 10
    p.poly([(cx, cy - 4), (cx + 5, cy - 1), (cx + 4, cy + 7), (cx, cy + 11), (cx - 4, cy + 7), (cx - 5, cy - 1)], "C")
    p.poly([(cx, cy - 2), (cx + 3, cy), (cx + 2, cy + 6), (cx, cy + 8)], "c")
    for s in (-1, 1):                                         # the wings
        p.poly([(cx + s * 5, cy), (cx + s * 15, cy - 6), (cx + s * 13, cy - 1), (cx + s * 15, cy + 1),
                (cx + s * 12, cy + 3), (cx + s * 5, cy + 4)], "C")
        p.line(cx + s * 6, cy + 1, cx + s * 13, cy - 3, "c")
    p.set(cx, cy + 2, "P" if frame % 2 else "p")
    return p


def art_lastlight(frame: int) -> Pix:
    p = Pix(CW, CH)
    _sky(p, "5")
    for i in range(16):                                       # light breaking out
        a = math.radians(i * 22.5 + frame * 5)
        p.line(16, 12, 16 + math.cos(a) * 20, 12 + math.sin(a) * 15, "Q" if i % 2 else "P")
    p.ell(16, 12, 7, 6, "q")
    p.ell(16, 12, 4, 4, "p")
    p.ell(16, 12, 2, 2, "w")
    _flames(p, 2, 23, 30, 23, frame)
    return p


def art_storm(frame: int) -> Pix:
    p = Pix(CW, CH)
    _sky(p, "55667", "!", 20)
    rng = random.Random(frame * 5 + 1)
    for _ in range(4):                                        # bolts of pink light coming down
        x, y = rng.uniform(3, 29), 0
        while y < 20:
            nx, ny = x + rng.uniform(-3, 3), y + rng.uniform(2, 4)
            p.line(x, y, nx, ny, "P")
            x, y = nx, ny
        p.ell(x, 20, 2, 1, "p")
    return p


def art_ring(frame: int) -> Pix:
    """Her ring guard close up, tempered: the steel ring, its prongs, the grip through it."""
    p = Pix(CW, CH)
    _dark_back(p)
    _ring_hilt(p, 16, 11, 6.5)
    p.rect(14, 18, 18, 23, "g")                              # the grip
    p.rect(15, 18, 17, 23, "G")
    _blade(p, 16, 4, 16, 0)
    for i in range(6):                                       # sparks off the anvil
        a = math.radians(i * 60 + frame * 20)
        p.set(16 + math.cos(a) * 10, 11 + math.sin(a) * 7, "*" if i % 2 else "+")
    return p


CARD_ART: dict[str, Callable[[int], Pix]] = {
    "slash": art_slash, "twin": art_twin, "sweep": art_sweep, "tourmaline": art_tourmaline, "heir": art_heir,
    "shield": art_shield, "honeycomb": art_honeycomb, "rally": art_rally, "volley": art_volley,
    "spark": art_spark, "brand": art_brand, "breath": art_breath, "core": art_core, "aegis": art_aegis,
    "cannon": art_cannon, "sera": art_sera, "order": art_order, "crest": art_crest,
    "lastlight": art_lastlight, "storm": art_storm, "ring": art_ring,
}


def _blank(frame: int) -> Pix:
    p = Pix(CW, CH)
    _dark_back(p)
    p.ell(16, 12, 4, 4, "Q")
    return p


@lru_cache(maxsize=None)
def card_picture(art: str, frame: int = 0) -> tuple[str, ...]:
    """The picture for a card's ``art`` name (a plain glow for one it doesn't know), as rows."""
    p = CARD_ART.get(art, _blank)(frame % FRAMES)
    p.outline()
    return p.rows()


# ------------------------------------------------------------------ the void, close up
def _bust(p: Pix, bulk: float = 0, glow: str = "1") -> None:
    """Armoured shoulders and chest: layered pauldrons, a breastplate with seams of violet light."""
    w = 10 + bulk
    p.poly([(16 - w, 22), (16 + w, 22), (16 + w - 1, FH), (16 - w + 1, FH)], "3")
    p.poly([(16 - w + 2, 23), (15, 23), (15, FH), (16 - w + 3, FH)], "4")          # light on its left half
    p.line(16, 23, 16, FH - 1, "5")
    for y in (28, 32):
        p.line(16 - w + 2, y, 16 + w - 2, y, "5")
    p.line(16 - 5, 26, 16 - 2, 31, glow)                                          # seams of stolen light
    p.line(16 + 5, 26, 16 + 2, 31, glow)
    p.set(16, 25, glow)
    for s in (-1, 1):                                                              # the pauldrons, in two lames
        cx = 16 + s * (w - 1)
        p.ell(cx, 21, 5 + bulk * 0.3, 3.6, "3")
        p.ell(cx - s, 20, 3.4, 2.2, "4")
        p.line(cx - 4, 23.5, cx + 4, 23.5, "5")
        p.set(cx + s * 2, 20, glow)
    p.poly([(12, 17), (20, 17), (21, 22), (11, 22)], "5")                          # the gorget


def _hood(p: Pix, cx: float = 16, top: float = 2) -> None:
    """A deep hood, two eyes burning out of the dark inside it."""
    p.poly([(cx - 9, 24), (cx - 7, top + 6), (cx, top), (cx + 7, top + 6), (cx + 9, 24)], "X")
    p.line(cx, top + 1, cx - 6, top + 10, "x")
    p.ell(cx, top + 10, 4.6, 5.4, "5")
    for ex in (cx - 2, cx + 2):
        p.set(ex, top + 10, "I")
        p.set(ex, top + 9, "i")
    p.poly([(cx - 4, top + 13), (cx + 4, top + 13), (cx + 3, top + 16), (cx - 3, top + 16)], "3")   # a mask


def _helm(p: Pix, cx: float = 16, top: float = 2, big: float = 0) -> None:
    """A closed helm: a ridge, a slit of violet light, cheek plates."""
    p.ell(cx, top + 8, 6.5 + big, 8 + big * 0.5, "3")
    p.ell(cx - 2, top + 5, 2.6, 4, "4", only="3")
    p.line(cx, top, cx, top + 6, "4")
    p.rect(int(cx - 5 - big), int(top + 8), int(cx + 5 + big), int(top + 10), "5")
    p.rect(int(cx - 4 - big), int(top + 9), int(cx + 4 + big), int(top + 9), "1")
    p.set(cx + 2, top + 9, "2")
    for s in (-1, 1):
        p.line(cx + s * 3, top + 12, cx + s * 5, top + 14, "5")


def _void_glow(p: Pix, seed: int, frame: int) -> None:
    """Wisps of the void curling off the armour."""
    rng = random.Random(seed * 13 + frame)
    for _ in range(6):
        x, y = rng.uniform(1, FW - 1), rng.uniform(4, FH - 3)
        if p.get(int(x), int(y)) == ".":
            p.set(x, y, "z")
            p.set(x, y - 1, "F")


def foe_soldier(frame: int) -> Pix:
    p = Pix(FW, FH)
    _bust(p)
    _helm(p)
    p.poly([(4, 33), (27, 24), (29, 27), (6, 36)], "5")       # the rifle, held across
    p.line(6, 34, 27, 26, "4")
    p.ell(29, 25.5, 1.8, 1.8, "1")                            # its violet cell, at the muzzle
    p.set(29, 25, "2")
    p.rect(9, 30, 12, 33, "4")                                # the hands on it
    p.rect(20, 26, 23, 29, "4")
    return p


def foe_archer(frame: int) -> Pix:
    p = Pix(FW, FH)
    _bust(p, -1)
    _hood(p)
    for i in range(24):                                       # the bow, drawn
        a = math.radians(-75 + i * 6.5)
        p.set(23 + math.cos(a) * 5, 20 + math.sin(a) * 15, "4")
    p.line(24, 6, 24, 34, "x")
    p.line(8, 20, 31, 20, "1")                                # a violet arrow, nocked
    p.set(31, 20, "2")
    p.set(30, 19, "1")
    p.set(30, 21, "1")
    p.rect(21, 19, 24, 22, "4")
    return p


def foe_assassin(frame: int) -> Pix:
    p = Pix(FW, FH)
    _bust(p, -1.5)
    _hood(p)
    for s in (-1, 1):                                         # twin daggers crossed before the chest
        x0 = 16 - s * 7
        p.rect(int(x0 - 1), 29, int(x0 + 1), 32, "4")
        p.line(x0 + s, 28, x0 + s * 9, 19, "1")
        p.line(x0, 28, x0 + s * 8, 19, "2")
    return p


def foe_guard(frame: int) -> Pix:
    p = Pix(FW, FH)
    _bust(p)
    _helm(p)
    p.line(5, 32, 3, 8, "1")                                  # the violet sword, raised
    p.line(6, 32, 4, 8, "2")
    p.rect(3, 31, 8, 34, "4")
    p.poly([(25, 20), (31, 24), (31, FH - 2), (25, FH + 2), (19, FH - 2), (19, 24)], "z")   # the crystal shield
    p.poly([(25, 22), (29, 25), (29, FH - 3), (25, FH), (21, FH - 3), (21, 25)], "1")
    p.line(25, 22, 25, FH - 1, "2")
    return p


def foe_lancer(frame: int) -> Pix:
    p = Pix(FW, FH)
    _bust(p, -1)
    _hood(p)
    p.line(26, FH - 1, 27, 6, "4")                            # the glaive, upright
    p.poly([(27, 6), (30, 0), (30, 9), (26, 10)], "1")
    p.line(29, 1, 28, 9, "2")
    p.rect(24, 26, 28, 29, "4")
    return p


def foe_rocketeer(frame: int) -> Pix:
    p = Pix(FW, FH)
    _bust(p, 1)
    p.rect(8, 11, 31, 17, "3")                                # the launcher on the shoulder
    p.rect(9, 12, 30, 12, "4")
    p.rect(14, 15, 26, 15, "5")
    p.ell(31, 14, 1.8, 3.2, "1")
    p.set(31, 14, "2")
    p.rect(22, 18, 25, 22, "4")
    _helm(p, 13, 2)
    return p


def foe_heavy(frame: int) -> Pix:
    p = Pix(FW, FH)
    _bust(p, 2.5)
    _helm(p, 15, 1, big=1)
    p.rect(0, 26, 6, 34, "3")                                 # the arm cannon
    p.rect(0, 27, 1, 33, "1")
    p.poly([(21, 16), (31, 16), (31, FH), (21, FH)], "3")      # the hex tower shield
    for row in range(4):
        for col in range(2):
            hx, hy = 23 + col * 5 + (2 if row % 2 else 0), 20 + row * 5
            if hx < 31:
                p.poly([(hx - 2, hy), (hx, hy - 2), (hx + 2, hy), (hx, hy + 2)], "1")
    return p


FOE_ART: dict[str, Callable[[int], Pix]] = {
    "soldier": foe_soldier, "archer": foe_archer, "assassin": foe_assassin, "guard": foe_guard,
    "lancer": foe_lancer, "rocketeer": foe_rocketeer, "heavy": foe_heavy,
}


@lru_cache(maxsize=None)
def foe_picture(art: str, frame: int = 0) -> tuple[str, ...]:
    """A foe close up, head and shoulders with its weapon, as rows: one of :data:`FOE_ART`, or
    ``vlad`` (the novel's portrait of him), or a hooded shape for a name it doesn't know."""
    if art == "vlad":
        return vlad("cold")
    draw = FOE_ART.get(art)
    if draw is None:
        p = Pix(FW, FH)
        _bust(p)
        _hood(p)
    else:
        p = draw(frame)
    _grain(p, "3", "5", "4", seed=len(art))
    _void_glow(p, len(art), frame)
    p.outline()
    return p.rows()


def hero_picture(frame: int = 0, mood: str = "grim") -> tuple[str, ...]:
    """Lady Talos as she stands on the field (the novel's portrait, blade flames and all)."""
    return talos(mood, frame % FRAMES)


# ------------------------------------------------------------------ the moor
def moor(c: PixelCanvas, t: float, seed: int = 7) -> None:
    """Envordius Moor behind a fight: a bruised violet sky, far hills, dead trees, mist drifting
    across the peat, and pools holding the void's light."""
    W, H = c.width, c.height
    if not W or not H:
        return
    horizon = int(H * 0.58)
    for y in range(H):
        if y < horizon:
            c.fill(_mix("#0c0816", "#3a2650", y / max(1, horizon)), 0, y, W, 1)
        else:
            c.fill(_mix("#1a1420", "#0a080c", (y - horizon) / max(1, H - horizon)), 0, y, W, 1)
    rng = random.Random(seed)
    for _ in range(W // 6):                                   # stars
        x, y = rng.randrange(W), rng.randrange(max(1, horizon // 2))
        if (int(t * 2) + x) % 7:
            c.set(x, y, "#6a5a8a")
    for x in range(W):                                        # far hills
        top = horizon - 2 - round(H * 0.05 * (1 + math.sin(x * 0.07 + seed)) + H * 0.02 * math.sin(x * 0.23))
        c.fill("#1a1226", x, top, 1, horizon - top)
    for i in range(3):                                        # dead trees on the skyline
        tx = int(W * (0.18 + 0.33 * i)) + rng.randrange(-4, 5)
        th = int(H * 0.25)
        c.line(tx, horizon, tx, horizon - th, "#0a0810")
        c.line(tx, horizon - th // 2, tx - th // 3, horizon - th + 2, "#0a0810")
        c.line(tx, horizon - th // 3, tx + th // 4, horizon - th // 2 - 3, "#0a0810")
    for i in range(4):                                        # pools of stolen light
        px, py = rng.randrange(W), horizon + 2 + rng.randrange(max(1, H - horizon - 2))
        glow = 0.5 + 0.5 * math.sin(t * 1.5 + i)
        c.fill(_mix("#2a1440", "#7a3aa8", glow * 0.6), px - 3, py, 7, 1)
    for band in range(3):                                     # mist drifting
        y = horizon + band * max(1, (H - horizon) // 3)
        for x in range(W):
            if math.sin((x + t * (6 + band * 3)) * 0.12 + band * 2) > 0.55:
                c.set(x, y, "#4a3a5e")
