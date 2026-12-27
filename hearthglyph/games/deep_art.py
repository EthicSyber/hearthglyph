"""The pictures of Lady Talos: The Northern Deep, all drawn in code: Talos small enough to run and
leap (in every move she makes), the void's soldiers and its four great ones, what's waiting to be
found, and the three places of the deep: the Black Glass Halls, the Drowned Vaults and the Throne
of Stolen Light, each with its own stone and what's behind it.

Each picture is a :class:`~hearthglyph.games.talos_art.Pix` grid drawn with the same shapes as the
novel's portraits and finished with an outline; :func:`art` gathers them into a
:class:`~hearthglyph.engine.vania.VaniaArt`.
"""
from __future__ import annotations

import math
import random
from functools import lru_cache

from ..engine.vania import VaniaArt
from ..term.pixels import PixelCanvas
from .moor_art import COLOURS
from .talos_art import Pix, _mix

__all__ = ["art", "hero", "foe", "thing", "backdrop", "palette", "AREA_COLOURS", "MUSIC"]

#: Each area's song.
MUSIC = {"halls": "crypt", "vaults": "climb", "throne": "front"}


def palette() -> dict[str, str]:
    return {k: v for k, v in COLOURS.items() if v}


# ------------------------------------------------------------------ Talos, small
HW, HH = 20, 30                   # her sprite's size


def _talos(pose: str, frame: int) -> Pix:
    """Lady Talos, 20 × 30, facing right: long silver hair, blue eyes, the violet suit under grey
    plate, the silver winged crest, a grey cape, the gauntlet's blue glow and her ring-guarded
    magenta blade."""
    p = Pix(HW, HH)
    lean = {"run": 1, "dash": 2, "strike": 1}.get(pose, 0)
    step = frame % 2
    cx = 10 + lean                                            # the middle of her body
    flow = {"run": 3, "dash": 6, "jump": 2, "fall": 1, "hurt": 2}.get(pose, 1)
    lift = {"jump": -1, "fall": 1}.get(pose, 0)               # the cape lifts as she falls
    # the cape, behind, in two folds
    p.poly([(cx - 3, 9), (cx + 1, 9), (cx - 1 - flow * 0.5, 25 + lift), (cx - 5 - flow, 24 + lift)], "J")
    p.line(cx - 2, 10, cx - 4 - flow * 0.7, 23 + lift, "j")
    p.line(cx, 10, cx - 2 - flow * 0.4, 24 + lift, "j")
    # her hair, long, down her back
    p.poly([(cx - 3, 2), (cx + 3, 2), (cx + 2, 14), (cx - 4 - flow * 0.3, 15)], "h")
    p.line(cx - 2, 4, cx - 3 - flow * 0.3, 14, "d")
    # the legs: the suit's trousers, knee plates, dark boots
    def leg(x0: float, x1: float, top: int = 19, foot: int = 28, kx: float | None = None) -> None:
        p.line(x0, top, x1, foot - 1, "V")
        p.line(x0 + 1, top, x1 + 1, foot - 1, "V")
        k = kx if kx is not None else (x0 + x1) / 2
        p.set(k, (top + foot) // 2, "T")
        p.set(k + 1, (top + foot) // 2, "l")
        p.rect(int(x1), foot - 1, int(x1) + 2, foot, "K")
    if pose in ("jump", "cling"):
        leg(cx - 2, cx - 2, foot=25)
        leg(cx + 1, cx + 3, foot=23)
    elif pose == "fall":
        leg(cx - 2, cx - 3, foot=28)
        leg(cx + 1, cx + 2, foot=28)
    elif pose in ("run", "dash"):
        a, b = (3, -2) if step else (-2, 3)
        leg(cx - 2, cx - 2 + a)
        leg(cx + 1, cx + 1 + b)
    else:
        leg(cx - 2, cx - 2)
        leg(cx + 1, cx + 1)
    # the body: fitted suit, grey plate at the shoulders and waist, the crest, a belt and its pink buckle
    p.poly([(cx - 3, 9), (cx + 3, 9), (cx + 2, 15), (cx + 3, 19), (cx - 3, 19), (cx - 2, 15)], "V")
    p.line(cx - 2, 10, cx - 2, 18, "u")                       # light down her side
    p.ell(cx - 3, 9.5, 1.8, 1.4, "T")                         # pauldrons
    p.ell(cx + 3, 9.5, 1.8, 1.4, "T")
    p.set(cx - 3, 9, "l")
    p.set(cx + 3, 9, "l")
    p.line(cx - 1, 12, cx + 1, 12, "C")                       # the winged crest
    p.set(cx - 2, 11, "C")
    p.set(cx + 2, 11, "C")
    p.set(cx, 13, "c")
    p.rect(int(cx - 3), 16, int(cx + 3), 16, "k")             # the belt
    p.set(cx, 16, "P")
    p.set(cx + 2, 17, "Q")                                    # a pouch
    # the head: face, a blue eye, silver hair framing it
    p.ell(cx + 0.5, 5.5, 2.8, 3.3, "S")
    p.set(cx + 2, 5, "e")
    p.set(cx + 2, 4, "E")
    p.set(cx + 3, 7, "s")
    p.set(cx + 1, 8, "m")
    p.rect(int(cx - 2), 1, int(cx + 3), 2, "H")
    p.rect(int(cx - 2), 2, int(cx - 2), 9, "H")
    p.rect(int(cx - 1), 3, int(cx - 1), 6, "H")
    p.set(cx + 3, 3, "H")
    p.set(cx, 1, "w")                                         # a shine on her hair
    # her arms, the blue-glowing gauntlet, and the blade in its ring guard
    if pose == "strike":
        p.line(cx + 2, 10, cx + 6, 9, "T")
        p.set(cx + 6, 9, "~")
        p.ell(cx + 7, 8, 1.2, 1.2, "G")
        p.line(cx + 7, 7, 19, 1 + step, "P")
        p.line(cx + 8, 7, 19, 3 + step, "p")
        p.set(19, 5 + step, "q")
    elif pose == "shield":
        p.rect(int(cx + 3), 11, int(cx + 4), 13, "T")
        p.set(cx + 4, 13, "~")
        p.poly([(cx + 5, 6), (cx + 8, 8), (cx + 8, 18), (cx + 5, 20), (cx + 4, 13)], "Q")
        p.line(cx + 6, 7, cx + 6, 19, "q")
        for y in (9, 12, 15, 18):
            p.set(cx + 7, y, "q")
    elif pose == "cling":
        p.line(cx + 2, 10, cx + 5, 6, "T")
        p.set(cx + 5, 6, "~")
        p.line(cx - 2, 11, cx - 5, 15, "T")
    else:
        p.line(cx + 2, 10, cx + 3, 15, "T")
        p.set(cx + 3, 15, "~")                                # the gauntlet's blue glow
        p.ell(cx + 3.5, 14, 1.2, 1.2, "G")
        tip = cx + 3 + (4 if pose == "hurt" else 1)
        p.line(cx + 4, 13, tip, 5 if pose != "hurt" else 9, "P")
        p.set(tip, 5 if pose != "hurt" else 9, "p")
    if pose == "dash":                                        # a trail of pink behind her
        for i in range(6):
            p.set(i, 11 + (i % 3) * 3, "q" if i % 2 else "P")
    if pose == "hurt":
        p.set(cx + 2, 5, "w")
    p.outline()
    return p


@lru_cache(maxsize=None)
def hero(state: str, frame: int = 0) -> tuple[tuple[str, ...], dict[str, str]]:
    """Talos as she is: stand, run, jump, fall, cling, dash, strike, shield or hurt."""
    pose = {"stand": "stand", "run": "run", "jump": "jump", "fall": "fall", "cling": "cling", "dash": "dash",
            "strike": "strike", "shield": "shield", "hurt": "hurt"}.get(state, "stand")
    return _talos(pose, frame % 2 if pose in ("run", "strike") else 0).rows(), palette()


# ------------------------------------------------------------------ the void
def _soldier(p: Pix, cx: float, helm: bool = True, gun: bool = False) -> None:
    p.rect(int(cx - 2), 9, int(cx + 2), 16, "3")
    p.rect(int(cx - 3), 9, int(cx + 3), 10, "4")
    p.line(cx - 1, 12, cx + 1, 12, "1")
    p.rect(int(cx - 2), 17, int(cx - 1), 22, "3")
    p.rect(int(cx + 1), 17, int(cx + 2), 22, "3")
    if helm:
        p.ell(cx, 5, 3, 3.4, "3")
        p.rect(int(cx - 2), 5, int(cx + 2), 5, "1")
    else:
        p.poly([(cx - 4, 10), (cx, 0), (cx + 4, 10)], "X")
        p.ell(cx, 6, 2.2, 2.4, "5")
        p.set(cx - 1, 6, "I")
        p.set(cx + 1, 6, "I")
    if gun:
        p.rect(int(cx - 3), 12, int(cx + 6), 13, "5")
        p.set(cx + 6, 12, "1")


def foe_soldier(frame: int) -> Pix:
    p = Pix(12, 24)
    _soldier(p, 6, helm=True, gun=True)
    return p


def foe_archer(frame: int) -> Pix:
    p = Pix(12, 24)
    _soldier(p, 5, helm=False)
    for i in range(12):
        a = math.radians(-70 + i * 12.7)
        p.set(8 + math.cos(a) * 3, 12 + math.sin(a) * 7, "4")
    p.line(2, 12, 11, 12, "1")
    return p


def foe_assassin(frame: int) -> Pix:
    p = Pix(12, 24)
    _soldier(p, 6, helm=False)
    p.line(9, 14, 11, 19 - frame % 2, "1")
    p.line(3, 14, 1, 19 - frame % 2, "1")
    return p


def foe_wisp(frame: int) -> Pix:
    p = Pix(10, 10)
    p.ell(5, 4, 3.4, 3.4, "z")
    p.ell(5, 4, 2, 2, "1")
    p.set(4, 4, "i")
    p.set(6, 4, "i")
    for i in range(3):
        p.set(3 + i * 2, 8 + (i + frame) % 2, "F")
    return p


def foe_hound(frame: int) -> Pix:
    p = Pix(20, 12)
    p.ell(10, 6, 7, 3.2, "3")
    p.ell(16, 4, 3, 2.6, "3")
    p.poly([(18, 4), (20, 6), (17, 6)], "3")
    p.set(17, 4, "I")
    for x in (6, 9, 12, 15):
        p.line(x, 8, x + (frame % 2 * 2 - 1), 11, "3")
    for x in range(5, 15, 3):
        p.set(x, 3, "1")
    return p


def boss_warden(frame: int) -> Pix:
    """The Void Warden: a great armoured knight behind a tower shield of violet hexes."""
    p = Pix(24, 36)
    p.rect(6, 12, 17, 28, "3")
    p.rect(4, 11, 19, 14, "4")
    for x in (5, 18):
        p.ell(x, 12, 3, 2.2, "4")
    p.ell(12, 7, 4.5, 5, "3")
    p.rect(9, 7, 15, 8, "5")
    p.rect(10, 7, 14, 7, "1")
    p.rect(7, 29, 10, 35, "3")
    p.rect(13, 29, 16, 35, "3")
    p.poly([(16, 14), (23, 14), (23, 32), (19, 35), (16, 32)], "X")
    for row in range(4):
        for col in range(2):
            hx, hy = 18 + col * 3 + row % 2, 17 + row * 4
            p.poly([(hx - 1, hy), (hx, hy - 1), (hx + 1, hy), (hx, hy + 1)], "1" if (row + frame) % 2 else "z")
    p.line(4, 26, 2, 6, "2")
    p.line(5, 26, 3, 6, "1")
    return p


def boss_sentinel(frame: int) -> Pix:
    """The Glass Sentinel: a giant of black glass, crystal growing from it in stolen pink."""
    p = Pix(28, 34)
    p.poly([(6, 12), (22, 12), (25, 26), (20, 33), (8, 33), (3, 26)], "X")
    p.poly([(9, 3), (19, 3), (21, 12), (7, 12)], "x")
    p.set(11, 7, "I")
    p.set(17, 7, "I")
    p.line(12, 10, 16, 10, "1")
    for cx, cy, h in ((4, 10, 6), (24, 10, 6), (9, 2, 4), (19, 2, 4), (14, 1, 5)):
        p.poly([(cx - 1.5, cy), (cx, cy - h), (cx + 1.5, cy)], "1" if frame % 2 else "2")
    for x in range(6, 22, 4):
        p.line(x, 16, x + 2, 28, "z")
    p.rect(1, 18, 4, 22, "x")
    p.rect(24, 18, 27, 22, "x")
    return p


def boss_captain(frame: int) -> Pix:
    """The Lancer Captain: a hooded void lancer, cloak torn, a great violet glaive."""
    p = Pix(24, 38)
    p.poly([(5, 12), (17, 12), (21, 36), (2, 36)], "X")
    p.poly([(7, 13), (11, 13), (9, 35), (4, 35)], "x")
    p.poly([(6, 12), (11, 1), (16, 12)], "X")
    p.ell(11, 8, 2.6, 2.8, "5")
    p.set(10, 8, "I")
    p.set(12, 8, "I")
    p.line(19, 37, 21, 3, "4")
    p.poly([(21, 3), (23, 0 + frame % 2), (23, 8), (20, 9)], "1")
    p.line(22, 1, 21, 8, "2")
    p.rect(14, 18, 20, 20, "3")
    return p


def boss_crown(frame: int) -> Pix:
    """The Hollow Crown: the empty crowned armour the void grew around, its heart the stolen light."""
    p = Pix(36, 48)
    p.poly([(8, 16), (28, 16), (32, 34), (26, 46), (10, 46), (4, 34)], "X")
    p.poly([(10, 18), (18, 18), (17, 44), (11, 44), (7, 34)], "x")
    for x in (4, 31):
        p.ell(x, 18, 5, 3.6, "4")
        for i in range(3):
            p.poly([(x - 3 + i * 3, 15), (x - 2 + i * 3, 10), (x - 1 + i * 3, 15)], "Z")
    p.ell(18, 9, 6, 7, "X")
    p.ell(18, 10, 4, 4.5, "5")                                  # hollow: nothing inside the helm
    p.set(16, 10, "I")
    p.set(20, 10, "I")
    p.rect(11, 2, 25, 3, "Z")
    for x in range(11, 26, 3):
        p.poly([(x, 2), (x + 1, -3), (x + 2, 2)], "1" if (x + frame) % 2 else "z")
    glow = "p" if frame % 2 else "P"
    p.ell(18, 28, 3.5, 3.5, "I")                                # the stolen light, a heart in its chest
    p.ell(18, 28, 2, 2, glow)
    for i in range(6):
        a = math.radians(i * 60 + frame * 25)
        p.set(18 + math.cos(a) * 6, 28 + math.sin(a) * 5, "1")
    return p


FOES = {"soldier": foe_soldier, "archer": foe_archer, "assassin": foe_assassin, "wisp": foe_wisp, "hound": foe_hound,
        "warden": boss_warden, "sentinel": boss_sentinel, "captain": boss_captain, "crown": boss_crown}


@lru_cache(maxsize=None)
def foe(art: str, frame: int = 0) -> tuple[tuple[str, ...], dict[str, str]]:
    """A foe, facing right (the scene turns it to face her)."""
    draw = FOES.get(art, foe_soldier)
    p = draw(frame % 2)
    p.outline()
    return p.rows(), palette()


# ------------------------------------------------------------------ what's to be found
POWER_COLOURS = {"map": ("C", "c"), "dash": ("q", "P"), "climb": ("u", "V"), "light": ("+", "*"), "edge": ("P", "p"),
                 "double": ("b", "B"), "shield": ("q", "Q"), "core": ("p", "I")}


@lru_cache(maxsize=None)
def thing(kind: str, power: str = "", frame: int = 0) -> tuple[tuple[str, ...], dict[str, str]] | None:
    """A power's orb (each its own colour), a heart of pink tourmaline, or a shrine of Hearth."""
    p = Pix(12, 12)
    if kind == "power":
        a, b = POWER_COLOURS.get(power, ("P", "p"))
        p.ell(6, 6, 4.2, 4.2, a)
        p.ell(5, 5, 1.8, 1.8, b)
        for i in range(4):
            ang = math.radians(i * 90 + (frame % 4) * 22)
            p.set(6 + math.cos(ang) * 5.5, 6 + math.sin(ang) * 5.5, b)
    elif kind == "heart":
        p.poly([(6, 2), (10, 6), (6, 11), (2, 6)], "P")
        p.poly([(6, 3), (8, 6), (6, 9)], "p" if frame % 2 else "q")
    elif kind == "shrine":
        p.rect(3, 6, 8, 11, "y")
        p.rect(2, 10, 9, 11, "Y")
        p.poly([(5.5, 0), (8, 3), (5.5, 6), (3, 3)], "B" if frame % 2 else "b")
    else:
        return None
    p.outline()
    return p.rows(), palette()


# ------------------------------------------------------------------ the three places
AREA_COLOURS = {
    "halls": {"stone": "#1a1424", "light": "#3a2e4e", "dark": "#0c0a12", "glint": "#ff5ac8", "ledge": "#5a4a6e"},
    "vaults": {"stone": "#243040", "light": "#3e5066", "dark": "#121a24", "glint": "#62d8f8", "ledge": "#4e6a7e"},
    "throne": {"stone": "#2a1426", "light": "#4e2a42", "dark": "#140a12", "glint": "#ffd27a", "ledge": "#6a3a5a"},
}


def _stone(area: str):
    col = AREA_COLOURS[area]

    def paint(c: PixelCanvas, x: int, y: int, w: int, h: int, ch: str, t: float) -> None:
        c.fill(col["stone"], x, y, w, h)
        seed = (x * 7349 + y * 1031) & 0xffff
        if seed % 5 == 0:
            c.set(x + seed % max(1, w), y + (seed // 7) % max(1, h), col["light"])
        if seed % 17 == 0:                                     # a glint in the glass, now and then
            if int(t * 2 + seed) % 6 == 0:
                c.set(x + (seed // 3) % max(1, w), y + (seed // 11) % max(1, h), col["glint"])
        c.fill(col["dark"], x, y + h - 1, w, 1) if h > 2 else None
    return paint


def _ledge(area: str):
    col = AREA_COLOURS[area]

    def paint(c: PixelCanvas, x: int, y: int, w: int, h: int, ch: str, t: float) -> None:
        c.fill(col["ledge"], x, y, w, max(1, h // 3))
        c.fill(col["light"], x, y, w, 1)
    return paint


def _crystal(c: PixelCanvas, x: int, y: int, w: int, h: int, ch: str, t: float) -> None:
    glow = 0.5 + 0.5 * math.sin(t * 3 + x * 0.3)
    c.fill(_mix("#7a2a7a", "#ff8ad0", glow * 0.4), x, y, w, h)
    c.line(x, y + h - 1, x + w - 1, y, "#ffc0ec")


def _seal(c: PixelCanvas, x: int, y: int, w: int, h: int, ch: str, t: float) -> None:
    c.fill("#1c0a24", x, y, w, h)
    if int(t * 4 + y) % 3:
        c.fill("#b44cff", x + w // 2, y, 1, h)


def _bosswall(c: PixelCanvas, x: int, y: int, w: int, h: int, ch: str, t: float) -> None:
    c.fill("#3a0a2a", x, y, w, h)
    c.fill("#ff5ac8" if int(t * 3) % 2 else "#a03a8a", x, y + h // 2, w, 1)


def backdrop(c: PixelCanvas, t: float, area: str) -> None:
    """What's behind a room: black glass pillars with pink in them, drowned arches and falling
    water, or the throne's crimson banners and the stolen light pulsing."""
    W, H = c.width, c.height
    if not W or not H:
        return
    col = AREA_COLOURS.get(area, AREA_COLOURS["halls"])
    for y in range(H):
        c.fill(_mix(col["dark"], "#020104", y / max(1, H)), 0, y, W, 1)
    rng = random.Random(len(area))
    if area == "vaults":
        for i in range(max(2, W // 40)):                       # arches
            ax = rng.randrange(W)
            for a in range(0, 180, 6):
                r = H * 0.35
                c.set(int(ax + math.cos(math.radians(a)) * r), int(H * 0.6 - math.sin(math.radians(a)) * r), "#1a2430")
        for i in range(W // 10):                               # water dripping
            x = rng.randrange(W)
            y = int((rng.random() * H + t * 18) % H)
            c.set(x, y, "#3a6a8a")
    elif area == "throne":
        for i in range(max(2, W // 30)):                       # banners
            bx = rng.randrange(W)
            sway = math.sin(t + i) * 1.5
            c.fill("#3a0a1e", int(bx + sway), 0, 4, int(H * 0.5))
            c.set(int(bx + 1 + sway), int(H * 0.5), "#ffd27a")
        pulse = 0.5 + 0.5 * math.sin(t * 1.5)
        c.circle(W // 2, H // 3, max(2, H // 6), _mix("#1a0a18", "#4a1a3a", pulse), fill=True)
    else:
        for i in range(max(3, W // 18)):                       # black glass pillars
            px = rng.randrange(W)
            c.fill("#100c18", px, 0, 3, H)
            if int(t * 1.5 + i) % 5 == 0:
                c.set(px + 1, rng.randrange(H), "#ff5ac8")


def art() -> VaniaArt:
    """The whole look of the Northern Deep."""
    tiles = {area: {"#": _stone(area), "=": _ledge(area)} for area in AREA_COLOURS}
    return VaniaArt(hero=hero, foe=foe, thing=thing, backdrop=backdrop, palette=palette(), fps=8.0,
                    tiles={"C": _crystal, "S": _seal, "B": _bosswall}, area_tiles=tiles, hero_tiles=2.9, zoom=1.5)
