"""Pixel-art map rendering: every tile a little picture, every character a sprite.

The map is composed on a :class:`~hearthglyph.term.PixelCanvas` and drawn two pixels per cell.
A tile is ``N`` × ``N`` pixels (``N`` = 4 or 6, i.e. 4×2 or 6×3 cells). Drawing happens in two
passes: first the ground of every tile, then, row by row from the top, the *tall* things (trees,
rocks, houses, people, monsters) so that whatever stands lower on the screen overlaps whatever
stands behind it.

Ground and objects are painted by small procedures rather than stored bitmaps, so they work at
any tile size and vary from tile to tile. Characters use hand-drawn sprites; monsters are shrunk
from their battle art (:mod:`.art`).
"""
from __future__ import annotations

import math
from functools import lru_cache

from ..term import PixelCanvas
from . import art
from .geometry import Vec

# ----------------------------------------------------------------- colour helpers


def _rgb(c: str) -> tuple[int, int, int]:
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def _hex(r: float, g: float, b: float) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, int(v))) for v in (r, g, b)))


@lru_cache(maxsize=4096)
def mix(a: str, b: str, k: float) -> str:
    """Blend colour ``a`` towards ``b`` by ``k`` (0..1)."""
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return _hex(ra + (rb - ra) * k, ga + (gb - ga) * k, ba + (bb - ba) * k)


def dim(c: str) -> str:
    """How a remembered-but-unseen pixel looks in the dark."""
    return mix(c, "#0c0a09", 0.72)


def _h(*v: int) -> int:
    h = 2166136261
    for x in v:
        h = ((h ^ (x & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
    h ^= h >> 15
    return (h * 2246822519) & 0xFFFFFFFF


# ------------------------------------------------------------------- ground
GROUND = {
    # key: (base colours to pick from per pixel, speckle colours, speckle chance /1000)
    "grass": (("#3d6b2e", "#41722f", "#3a6630"), ("#5e9a4a", "#2f5524"), 110),
    "graveyard": (("#34382f", "#383c33", "#30342c"), ("#4a4f44", "#262a22"), 90),
    "ash": (("#463c36", "#4a403a", "#423832"), ("#5e524a", "#ff7a2a"), 60),
    "sand": (("#c8b07a", "#c0a872", "#cdb682"), ("#a8905e", "#e0cc98"), 90),
    "path": (("#7e603c", "#86663f", "#7a5c3a"), ("#a8885a", "#5e4630"), 140),
    "floor": (("#2c2622", "#2a2420", "#2e2824"), ("#3a322c", "#221c18"), 120),
    "chapel_floor": (("#4a4540", "#45403b"), ("#55504a", "#3a3530"), 80),
    "rocky": (("#5a4e44", "#54483e", "#5e5248"), ("#6e6258", "#463c34"), 140),
    "void": (("#000000",), ("#000000",), 0),
}
ANIMATED = {"water", "shallows", "lava", "bog", "tall_grass", "crops", "reeds", "campfire", "brazier",
            "ember_vent", "sealed"}


def _speckle(key: str, N: int, x: int, y: int) -> list[str]:
    base, spots, chance = GROUND[key]
    out = []
    for j in range(N):
        for i in range(N):
            h = _h(x, y, i, j, 7)
            c = base[h % len(base)]
            if h % 1000 < chance:
                c = spots[(h >> 10) % len(spots)]
            out.append(c)
    return out


def _waves(N: int, x: int, y: int, t: float, base: str, mid: str, light: str, speed: float, every: int = 3):
    out = []
    for j in range(N):
        gy = y * N + j
        for i in range(N):
            gx = x * N + i
            phase = math.sin(gx * 0.55 + gy * 1.3 - t * speed) + math.sin(gx * 0.21 - t * speed * 0.6)
            c = base
            if phase > 1.2:
                c = light
            elif phase > 0.4:
                c = mid
            if (gy % every == 0) and phase > 1.6:
                c = light
            out.append(c)
    return out


def _lava(N: int, x: int, y: int, t: float) -> list[str]:
    """Molten rock: rolling glow, with dark crust drifting on it, bright cracks round the crust,
    and now and then a bubble that swells and pops."""
    out = _waves(N, x, y, t, "#a02000", "#e04a10", "#ffc040", 1.1)
    s = 8 / N                                         # the same pattern at every zoom
    for j in range(N):
        gy = (y * N + j) * s
        for i in range(N):
            gx = (x * N + i) * s
            v = (math.sin(gx * 0.32 + t * 0.35) * math.sin(gy * 0.37 - t * 0.27)
                 + 0.6 * math.sin((gx - gy) * 0.19 + t * 0.4))
            if v > 0.95:
                out[j * N + i] = "#3a1206" if v > 1.15 else "#5a1e0a"
            elif v > 0.8:
                out[j * N + i] = "#ffd860"                     # where the crust cracks
    h = _h(x, y, 7)
    phase = (t * 0.7 + (h % 100) / 100) % 1.0
    if h % 3 == 0 and phase > 0.75:                   # a bubble
        r = 0 if phase < 0.9 else 1
        cx, cy = N // 2 + (h >> 4) % 2 - 1, N // 2 + (h >> 6) % 2 - 1
        for dj in range(-r, r + 1):
            for di in range(-r, r + 1):
                if 0 <= cx + di < N and 0 <= cy + dj < N:
                    out[(cy + dj) * N + cx + di] = "#fff0a0" if phase > 0.93 else "#ffb040"
    return out


def _glints(out: list[str], N: int, x: int, y: int, t: float, color: str) -> list[str]:
    """Sun on water: a pixel here and there catches the light for a moment."""
    slot = int(t * 3)
    for k in range(2):
        h = _h(x, y, slot, k)
        if h % 5 == 0:
            out[(h >> 8) % (N * N)] = color
    return out


#: A map's own tiles (see :func:`register_tile`): key → (frames scaled per tile size, fps, ground, joins).
CUSTOM: dict[str, dict] = {}


def register_tile(key: str, sprite: dict, ground_tile: str = "floor", joins: bool = False) -> None:
    """Draw tile ``key`` with ``sprite`` (sprite-file data; scaled to each tile size, animated
    when it has frames). Where it's see-through, ``ground_tile`` shows; ``joins`` gives it an
    edge where it meets other tiles."""
    CUSTOM[key] = {"sprite": sprite, "fps": float(sprite.get("fps") or 2.5), "ground": ground_tile,
                   "joins": joins, "sized": {}}
    if len(sprite["frames"]) > 1:
        ANIMATED.add(key)
    else:
        ANIMATED.discard(key)


def _custom_frame(key: str, N: int, f: int) -> tuple["str | None", ...]:
    spec = CUSTOM[key]
    got = spec["sized"].get((N, f))
    if got is None:
        from .spriteedit import sprite_image
        img = sprite_image(spec["sprite"], f).resized(N, N)
        got = tuple(None if a < 128 else f"#{r:02x}{g:02x}{b:02x}" for r, g, b, a in
                    (img.get(i, j) for j in range(N) for i in range(N)))
        spec["sized"][(N, f)] = got
    return got


def _custom(key: str, N: int, x: int, y: int, t: float) -> list[str]:
    spec = CUSTOM[key]
    n = len(spec["sprite"]["frames"])
    px = _custom_frame(key, N, int(t * spec["fps"]) % n if n > 1 else 0)
    if all(c is not None for c in px):
        return list(px)
    under = ground(spec["ground"], N, x, y, t)
    return [c if c is not None else u for c, u in zip(px, under)]


def ground(key: str, N: int, x: int, y: int, t: float) -> list[str]:
    """The ground pixels (N×N, row by row) of a tile."""
    if key in GROUND:
        return _cached_ground(key, N, x, y)
    if key in CUSTOM:
        return _custom(key, N, x, y, t)
    if key == "water":
        return _glints(_waves(N, x, y, t, "#1e5a8a", "#2a6e9e", "#7fc0f0", 1.6), N, x, y, t, "#e8f6ff")
    if key == "shallows":
        return _waves(N, x, y, t, "#3a7aa8", "#4a8ab8", "#a8d8ff", 1.3)
    if key == "lava":
        return _lava(N, x, y, t)
    if key == "bog":
        out = _waves(N, x, y, t, "#3e4a22", "#4a5a2a", "#6e7e3a", 0.7, every=5)
        if _h(x, y, 3) % 5 == 0 and math.sin(t * 2 + x) > 0.7:          # a bubble
            out[(N // 2) * N + N // 2] = "#8a9a5a"
        return out
    if key in ("tall_grass", "crops", "reeds"):
        under = {"tall_grass": "grass", "crops": "path", "reeds": "grass"}[key]
        out = list(_cached_ground(under, N, x, y)) if key != "reeds" else _waves(N, x, y, t, "#3e4a22", "#4a5a2a",
                                                                                     "#6e7e3a", 0.7, every=5)
        col_hi, col_lo = {"tall_grass": ("#7cc25e", "#4e8a3a"), "crops": ("#f0d070", "#c0a040"),
                          "reeds": ("#9aaa5a", "#6a7a3a")}[key]
        sway = 1 if math.sin(t * 2.2 + x * 0.8) > 0.6 else 0
        for i in range(0, N, 2 if N == 4 else 2):
            top = 0 if _h(x, y, i) % 3 else 1
            for j in range(top, N):
                xi = i + (sway if j < N // 2 else 0)
                if 0 <= xi < N:
                    out[j * N + xi] = col_hi if j < N // 2 else col_lo
        return out
    if key == "flowers":
        out = list(_cached_ground("grass", N, x, y))
        petals = ("#e88aa8", "#ffd24a", "#f0f0ff", "#c08aff", "#ff8c6a")
        for k in range(2 if N == 4 else 3):
            h = _h(x, y, k, 99)
            i, j = h % N, (h >> 8) % N
            out[j * N + i] = petals[(h >> 16) % len(petals)]
        return out
    if key == "bridge":
        return ["#8a5a32" if (i % 2 == 0 or N == 4 and i == 3) else "#6a4226" for j in range(N) for i in range(N)]
    if key == "ember_vent":
        out = list(_cached_ground("ash", N, x, y))
        glow = "#ffb000" if math.sin(t * 6 + x * 3 + y) > 0 else "#ff6a2a"
        for k in range(N):
            out[(k * N) + (k + _h(x, y) % 2) % N] = glow if k % 2 == 0 else "#c03a1a"
        return out
    return list(_cached_ground("grass", N, x, y))


@lru_cache(maxsize=20000)
def _cached_ground(key: str, N: int, x: int, y: int) -> tuple[str, ...]:
    return tuple(_speckle(key, N, x, y))


#: tiles whose picture is an object standing on another kind of ground
OBJECT_GROUND = {
    "tree": "grass", "pine": "grass", "rock": "grass", "dead_tree": "bog", "fence": "grass", "well": "grass",
    "campfire": "grass", "sign": "grass", "anvil": "ash", "grave": "graveyard", "brazier": "floor",
    "stairs_down": "floor", "stairs_up": "floor", "sealed": "floor", "rubble": "floor", "mountain": "rocky",
    "cave": "rocky", "door_open": "floor",
}
#: tiles painted completely by their object (no ground shows)
SOLID = {"house", "roof", "window", "door", "wall", "cracked", "locked", "ruin", "void"}


def ground_key(key: str) -> str:
    """Which ground a tile stands on."""
    if key in SOLID:
        return "void"
    return OBJECT_GROUND.get(key, key)


# ------------------------------------------------------------------ objects
def _disc(cx: float, cy: float, rx: float, ry: float, i: float, j: float) -> float:
    return ((i - cx) / rx) ** 2 + ((j - cy) / ry) ** 2


def obj(key: str, N: int, x: int, y: int, t: float) -> list[tuple[int, int, str]]:
    """Pixels ``(dx, dy, colour)`` of a tile's object, relative to the tile's top-left.

    ``dy`` can be negative: tall things (trees, mountains, gravestones) rise into the tile above.
    """
    if key in ANIMATED:
        return _obj(key, N, x, y, t)
    return _cached_obj(key, N, x, y)


@lru_cache(maxsize=20000)
def _cached_obj(key: str, N: int, x: int, y: int) -> tuple:
    return tuple(_obj(key, N, x, y, 0.0))


def _obj(key: str, N: int, x: int, y: int, t: float) -> list[tuple[int, int, str]]:
    out: list[tuple[int, int, str]] = []
    h = _h(x, y, 31)
    put = out.append
    if key == "tree":
        rise = N // 2 + (h % 2)
        greens = ("#2a6a2a", "#3a8a36", "#4fa242", "#8ccf6a") if h % 3 else ("#2a5e2e", "#367a36", "#46923e", "#7cbf5e")
        cx, cy, rx, ry = (N - 1) / 2, (N - rise) / 2 - 0.5, N / 2 + 0.3, (N + rise) / 2 - 0.6
        for j in range(-rise, N):
            for i in range(N):
                d = _disc(cx, cy, rx, ry, i, j)
                if d < 1 and j < N - 1:
                    light = (cx - i) * 0.5 + (cy - j) * 0.7                 # lit from the top-left
                    k = 0 if light < -1 else 1 if light < 0.3 else 2 if light < 1.4 else 3
                    if d > 0.75 and k > 0:
                        k -= 1
                    if _h(x, y, i, j) % 9 == 0 and k < 3:
                        k += 1
                    put((i, j, greens[k]))
        for j in range(N - 2, N):                                           # the trunk
            put((N // 2 - (1 if N == 6 else 0), j, "#5a3a1e"))
            if N == 6:
                put((N // 2, j, "#6e4a28"))
        return out
    if key == "pine":
        rise = N // 2 + 1
        dark, mid, light = ("#173a22", "#2a6a3c", "#5aa866")
        height = N + rise - 1
        for j in range(-rise, N - 1):
            row = j + rise
            half = (row + 1.5) / height * (N / 2 + 0.4)
            if row % 3 == 0 and row > 0:
                half -= 0.8                                                  # tiers
            for i in range(N):
                off = i - (N - 1) / 2
                if abs(off) <= half:
                    edge = abs(off) > half - 1
                    put((i, j, light if off < 0 and edge else dark if off > 0 and edge else mid))
        for j in (N - 1,):
            put((N // 2 - (1 if N == 6 else 0), j, "#5a3a1e"))
            put((N // 2 - (0 if N == 6 else 1), j, "#4a2e16"))
        return out
    if key == "dead_tree":
        trunk = "#6a5a4a"
        for j in range(-N // 2, N):
            put((N // 2, j, trunk))
        for k in range(1, N // 2 + 1):
            put((N // 2 - k, -N // 2 + k, "#7a6a58"))
            if N // 2 + k < N:
                put((N // 2 + k, -N // 2 + k + 1, "#5a4a3a"))
        return out
    if key == "rock":
        for j in range(N // 3, N):
            for i in range(N):
                d = _disc((N - 1) / 2, N * 0.65, N / 2, N * 0.42, i, j)
                if d < 1:
                    put((i, j, "#b0a698" if (i + j) < N * 0.9 else "#8a8070" if d < 0.6 else "#6a6050"))
        return out
    if key in ("mountain", "cave"):
        rise = N // 2
        for j in range(-rise, N):
            row = j + rise
            half = (row + 1) / (N + rise) * (N / 2 + 1)
            for i in range(N):
                off = i - (N - 1) / 2
                if abs(off) <= half:
                    c = "#e8e4dc" if row < 2 else ("#a89a8a" if off < 0 else "#7a6e62")
                    put((i, j, c))
        if key == "cave":
            for j in range(N // 3, N):
                for i in range(N // 4, N - N // 4):
                    put((i, j, "#0a0806" if j > N // 3 or N // 4 < i < N - N // 4 - 1 else "#3a2e26"))
            put((N // 2, N - 1, "#ffcf5a"))                                  # warm glow inside
        return out
    if key in ("house", "window", "door"):
        for j in range(N):
            for i in range(N):
                mortar = j % 2 == 1 or (i + (j // 2) % 2 * 2) % 4 == 0
                put((i, j, "#8a5a3a" if mortar else "#b07a50"))
        if key == "window":
            for j in range(1, N - 1):
                for i in range(1, N - 1):
                    put((i, j, "#ffd27a" if (i + j) % 3 else "#fff0b0"))
        if key == "door":
            for j in range(1, N):
                for i in range(N // 4, N - N // 4):
                    put((i, j, "#6a4226" if i != N // 2 else "#5a3820"))
            put((N - N // 4 - 1, N // 2 + 1, "#ffd24a"))
        return out
    if key == "roof":
        for j in range(N):
            for i in range(N):
                put((i, j, "#c04a2a" if (i + j) % 3 else "#8a3018"))
        for i in range(N):
            put((i, 0, "#e06a40"))
        return out
    if key in ("wall", "cracked", "locked", "ruin"):
        base, face, edge = (("#5a4c43", "#6e5e52", "#3e322c") if key != "ruin" else ("#7a7570", "#9a9590", "#5a5550"))
        for j in range(N):
            for i in range(N):
                brick = (j // 2 + (i + (j // 2) % 2 * 2) // 3) % 2
                c = face if j < N // 3 else (base if brick else mix(base, edge, 0.4))
                if j % 2 == 1 and j >= N // 3:
                    c = edge
                if key == "ruin" and _h(x, y, i, j) % 5 == 0:
                    continue                                                 # broken gaps
                put((i, j, c))
        if key == "cracked":
            for k in range(N):
                put((k // 2 + 1, k, "#1a1410"))
        if key == "locked":
            for j in range(1, N):
                for i in range(N // 4, N - N // 4):
                    put((i, j, "#8a6a20"))
            put((N // 2, N // 2, "#ffd24a"))
        return out
    if key == "fence":
        for i in range(N):
            put((i, N // 2 - 1, "#a07a4a"))
            put((i, N - 2, "#8a6a3a"))
        for j in range(N // 2 - 2, N):
            put((0, j, "#6a4a2a"))
        return out
    if key == "well":
        for j in range(N):
            for i in range(N):
                d = _disc((N - 1) / 2, (N - 1) / 2 + 0.5, N / 2, N / 2 - 0.4, i, j)
                if d < 1:
                    put((i, j, "#9ab0c8" if d > 0.45 else "#1e4a6a" if d > 0.15 else "#6fb8ff"))
        return out
    if key == "anvil":
        for i in range(N):
            put((i, N // 2, "#9aa6b4"))
        for i in range(N // 4, N - N // 4):
            put((i, N // 2 + 1, "#5e6874"))
        put((N // 2, N - 1, "#3e4650"))
        return out
    if key in ("campfire", "brazier"):
        if key == "campfire":
            for i in range(N):
                put((i, N - 1, "#6a4226"))
                put((N - 1 - i, N - 2, "#5a3820")) if N == 6 else None
        else:
            for i in range(1, N - 1):
                put((i, N - 1, "#5e6874"))
            put((0, N - 2, "#5e6874"))
            put((N - 1, N - 2, "#5e6874"))
        flames = ("#fff0b0", "#ffcf5a", "#ff8c42", "#e04a1a")
        for j in range(-N // 2, N - 1):
            for i in range(1, N - 1):
                f = math.sin(t * 9 + i * 1.7 + j) * 0.8 + (j + N // 2) / N * 2.4 - abs(i - (N - 1) / 2) * 0.9
                if f > 0.4:
                    put((i, j, flames[min(3, int(f))]))
        return out
    if key == "sign":
        for j in range(N // 2, N):
            put((N // 2, j, "#6a4a2a"))
        for j in range(1, N // 2 + 1):
            for i in range(0, N):
                put((i, j, "#e8d0a0" if j > 1 else "#c8a878"))
        return out
    if key == "grave":
        for j in range(-1, N - 1):
            for i in range(N // 4, N - N // 4):
                if j == -1 and i in (N // 4, N - N // 4 - 1):
                    continue
                put((i, j, "#a8a49e" if i == N // 4 else "#8a8580"))
        put((N // 2, N // 2 - 1, "#5a5550"))
        return out
    if key in ("stairs_down", "stairs_up", "sealed"):
        for j in range(N):
            for i in range(N):
                put((i, j, "#1a1410" if j % 2 else "#6a5a4a"))
        if key == "sealed":
            glow = "#ff6a2a" if math.sin(t * 4) > 0 else "#c03a1a"
            for i in range(N):
                put((i, 0, glow))
                put((i, N - 1, glow))
        elif key == "stairs_up":
            put((N // 2, N // 2, "#ffcf5a"))
        return out
    if key == "rubble":
        for k in range(3):
            hh = _h(x, y, k, 5)
            put((hh % N, (hh >> 8) % N, "#7a6a5a"))
        return out
    if key == "door_open":
        for j in range(N):
            put((0, j, "#6a4226"))
        return out
    return out


TALL = {"tree", "pine", "dead_tree", "mountain", "cave", "grave", "campfire", "brazier", "sign", "rock"}


# ----------------------------------------------------------------- characters
PLAYER = {
    4: [".FF.", "OfFO", ".ss.", "RRRR", ".RR.", ".dd.", ".k.k"],
    6: ["..F.F.", ".FfFfF", ".OfOfO", ".lsoso", "..ssS.", ".HRRr.", "sHRRrs", ".bbyb.", ".d..D.", ".k..k."],
}
PLAYER_FLICKER = {
    4: ["F..F", "FfFO", ".ss.", "RRRR", ".RR.", ".dd.", ".k.k"],
    6: [".F.F..", "FfFfF.", "OfOfO.", ".lsoso", "..ssS.", ".HRRr.", "sHRRrs", ".bbyb.", ".d..D.", ".k..k."],
}
PERSON = {
    4: [".hh.", ".ss.", "CCCC", ".CC.", ".bb.", ".b.b"],
    6: ["..hh..", ".hssh.", "..ss..", ".CCCC.", "sCCCCs", ".CCCC.", ".CCCC.", ".b..b."],
    8: ["..hhhh..", ".hhhhhh.", ".hssssh.", ".sksskS.", "..ssSs..", "...ss...", ".CCcCCC.", "sCCcCCCs",
        "sCCcCCCs", ".CCcCCC.", ".bbYbbb.", "..bb.bb.", "..bb.bb.", ".BBB.BBB"],
}
_SKIN = {"s": "#f2c29a", "S": "#c98a64", "k": "#2a1c14"}

#: The townsfolk, by look (their portrait key): a palette, and drawings for each zoom. Map files
#: can give a person one of these with ``"look"``.
PEOPLE: dict[str, tuple[dict[str, str], dict[int, list[str]]]] = {
    # Old Bram: grey hair and beard, a brown coat, a lantern
    "bram": ({"s": "#f2c29a", "S": "#c98a64", "k": "#2a1c14", "h": "#e0dcd4", "H": "#a8a49c",
              "c": "#9a7650", "C": "#7a5a3a", "D": "#4e3824", "b": "#5a4632", "B": "#2e2218",
              "Y": "#8a6a2a", "y": "#ffd24a", "F": "#fff0b0"}, {
        4: [".hh.", "hss.", "CCCY", ".CCy", ".b.b"],
        6: [".hhh....",
            "hhssH...",
            ".kssk...",
            ".hhhH...",
            "cChhCDY.",
            "sCCCDYyY",
            ".CCCD.Y.",
            ".b..b...",
            ".B..BB..",
            ],
        8: ["..hhhh....",
            ".hhhhHh...",
            ".hssssH...",
            ".hksskH...",
            "..sSssS...",
            "..hhhhH...",
            ".chhhHCD..",
            "ccCChCCDs.",
            "cCCCCCCDY.",
            ".cCCCCDYyY",
            ".cCCCCDYFY",
            ".bbb.bb.Y.",
            ".bb..bb...",
            ".BB..BBB..",
            ],
        }),
    # Mara: a green headscarf and dress, a basket of herbs
    "mara": ({"s": "#f2c29a", "S": "#c98a64", "k": "#2a1c14", "h": "#4ea83a", "H": "#2e7a24",
              "r": "#d8483a", "c": "#9ae88a", "C": "#6ac85a", "D": "#3e8a34", "w": "#f0e8d8",
              "t": "#a8783a", "T": "#6a4a22", "g": "#3e9a3a", "B": "#4a3222"}, {
        4: [".hh.", "hss.", "CwCg", "CCCC", ".B.B"],
        6: [".hhhH..",
            "hssssH.",
            ".kssk..",
            "..sS...",
            ".cCCDs.",
            "scwwCgg",
            ".cCCCtt",
            "cCCCCDD",
            ".B..B..",
            ],
        8: ["..hhhh....",
            ".hhhhhH...",
            ".hssssH...",
            ".hksskh...",
            "..ssrs....",
            "...sS.....",
            "..cCCCD...",
            ".ccCCCCDs.",
            ".scwwwCgg.",
            "..cwwwCtt.",
            ".ccCCCCDT.",
            ".cCCCCCDD.",
            "cCCCCCCDDD",
            "..BB..BB..",
            ],
        }),
    # Sir Aldric: steel armour, a red plume, a sword
    "aldric": ({"m": "#eef2fa", "M": "#b0bccc", "n": "#7a8696", "N": "#4e5868", "k": "#1a1a22",
              "r": "#e04a2a", "R": "#8a1a0a", "y": "#ffd24a", "W": "#f4f8ff", "t": "#7a4e2a"}, {
        4: [".r..", ".MM.", "mkkn", "MyyM", ".M.N"],
        6: ["..r.....",
            ".mMMn...",
            "mkkkkn.W",
            ".MMMn..W",
            "mMyyMnyy",
            "mMMMMnNt",
            ".MMMMn..",
            ".Mn.Mn..",
            ".NN.NN..",
            ],
        8: ["...rR.....",
            "..rRR.....",
            "..mMMn....",
            ".mMMMMn...",
            ".mkkkkn..W",
            ".mMMMMn..W",
            "..MMMn...W",
            ".mMMMMMn.W",
            "mMMyyMMnyy",
            "mMMMMMMnNt",
            ".nMMMMnN..",
            ".MMn.MMn..",
            ".MMn.MMn..",
            ".NNN.NNN..",
            ],
        }),
    # Tobin: a straw hat, blue overalls, a pitchfork
    "tobin": ({"s": "#f2c29a", "S": "#c98a64", "k": "#2a1c14", "y": "#f0d070", "Y": "#c8a040",
              "h": "#8a5a2a", "w": "#f0e8d8", "W": "#c8c0b0", "c": "#5a90d8", "C": "#3a68a8",
              "D": "#1c3a6a", "B": "#4a3222", "t": "#a8783a", "m": "#b0bccc"}, {
        4: [".yy.", "YYYY", "tss.", "tCC.", ".c.D"],
        6: ["m.m.m...",
            "mmmyy...",
            "t.yyyy..",
            "tYYYYYY.",
            "t.kssk..",
            "twwcwW..",
            "tsCCCs..",
            "t.cCD...",
            "t.c.D...",
            "..B.B...",
            ],
        8: [".m.m.m....",
            ".mmmmm....",
            "..t..yyy..",
            "..t.yyyyy.",
            "..tYYYYYYY",
            "..t.kssk..",
            "..t.sSss..",
            "..twwcwWw.",
            "..tsCCCCs.",
            "..t.cCCD..",
            "..t.cCCD..",
            "..t.cC.D..",
            "..t.cC.D..",
            "....BB.BB.",
            ],
        }),
    # Wynn: a wide brown hat, a blue shirt, a fishing rod
    "wynn": ({"s": "#f2c29a", "S": "#c98a64", "k": "#2a1c14", "h": "#a87a4a", "H": "#6a4a2a",
              "c": "#6a9ae8", "C": "#3a6ac8", "D": "#22447e", "b": "#6a5a4a", "B": "#3a2e22",
              "t": "#9a6a3a", "l": "#8aa0b8"}, {
        4: [".hh.", "hhhH", ".ss.", "CCCC", ".b.b"],
        6: ["......tt",
            "..hhh.t.",
            "hhhhhHtl",
            ".ssssSt.",
            ".kssk.tl",
            ".cCCDst.",
            "scCCD...",
            ".b..b...",
            ".B..B...",
            ],
        8: ["........tt",
            "...hhh..tl",
            "..hhhhH.t.",
            "hhhhhhhHtl",
            "..ssssS.t.",
            "..kssks.tl",
            "..ssSss.t.",
            "...sss..t.",
            ".cCCCCDst.",
            "scCCCCD...",
            ".cCCCCD...",
            "..bb.bb...",
            "..bb.bb...",
            ".BBB.BBB..",
            ],
        }),
    # Sister Elwen: a white hood and robe, a gold emblem
    "elwen": ({"s": "#f2c29a", "S": "#c98a64", "k": "#2a1c14", "w": "#fffaf0", "W": "#e2d8c8",
              "X": "#a89a88", "y": "#ffe27a", "Y": "#d8a43a", "B": "#6a4a2e"}, {
        4: [".ww.", "wssX", "WyWX", "WWWX", ".B.B"],
        6: [".wwWW..",
            "wWssWX.",
            "wskskX.",
            ".WsSWX.",
            "wWyYWX.",
            "wsYWWX.",
            "wWWWWX.",
            "wWWWWXX",
            ".B..B..",
            ],
        8: ["..wwWW....",
            ".wwWWWX...",
            ".wWssWX...",
            ".wskskX...",
            ".wWssWX...",
            "..WSsWX...",
            ".wWWWWWX..",
            "wwWyYWWXs.",
            "wsWYYWWX..",
            ".wWWWWWX..",
            ".wWWWWWX..",
            "wwWWWWWXX.",
            "wWWWWWWXX.",
            "..BB..BB..",
            ],
        }),
    # Ranger Hask: a green hood and cloak, a brown beard, a bow
    "hask": ({"s": "#f2c29a", "S": "#c98a64", "k": "#2a1c14", "c": "#6aba5a", "C": "#3e9a3a",
              "D": "#24602a", "h": "#7a4a24", "H": "#4e2e16", "b": "#6a4a2e", "B": "#3a2a1a",
              "t": "#a8783a", "T": "#6a4a22", "l": "#e8e0d4"}, {
        4: [".CC.", "Csst", "ChhT", "CCCt", ".b.b"],
        6: [".cCCD..t",
            "csssD.tl",
            "cksskDtl",
            ".hhhH.Tl",
            "cChhCDsl",
            "cCCCCD.l",
            "cbbbbD.t",
            ".b..b...",
            ".B..B...",
            ],
        8: ["..cCCD....",
            ".cCCCCD..t",
            ".cssssD.tl",
            ".cksskD.tl",
            ".csSssD.Tl",
            "..hhhH..Tl",
            ".cChhHCD.l",
            "cCCChCCDsl",
            "cCCCCCCD.l",
            "cCbbbbCD.t",
            ".CCCCCDD..",
            "..bb.bb...",
            "..bb.bb...",
            ".BBB.BBB..",
            ],
        }),
    # Orla: red hair, a grey apron over a red shirt, a hammer
    "orla": ({"s": "#f2c29a", "S": "#c98a64", "k": "#2a1c14", "h": "#e8582a", "H": "#a8341a",
              "r": "#d84a3a", "c": "#e06a3a", "C": "#b84a2a", "a": "#9aa0ac", "A": "#6a7080",
              "b": "#5a4632", "B": "#2e2218", "m": "#b0bccc", "M": "#5e6874", "t": "#8a5a32",
              "D": "#7a2a16"}, {
        4: [".hh.", "hssh", "cCCC", ".aa.", ".b.b"],
        6: [".hhhH...",
            "hssssh..",
            "hskskhmM",
            "..ssS.mM",
            ".cCCCDt.",
            "saaaAst.",
            ".aaaA...",
            ".aaaA...",
            ".b..b...",
            ".B..B...",
            ],
        8: ["..hhhh....",
            ".hhhhhH...",
            "hhssssHh..",
            "hhksskHh..",
            "h.ssrs.h..",
            "...sS..mM.",
            "..cCCCDmM.",
            ".ccaaaCDt.",
            ".saaaaAst.",
            "..aaaaA...",
            "..aaaaA...",
            "..aaaaA...",
            "..bb.bb...",
            ".BBB.BBB..",
            ],
        }),
    "hollis": ({"s": "#f0c49c", "S": "#c48a62", "k": "#2a1c14", "h": "#d8d0c4", "H": "#a89c8c", "a": "#f0e8d8", "A": "#c8c0b0", "c": "#8a3a2a", "C": "#5e2418", "B": "#3a2a1e", "m": "#c8a060", "M": "#8a6a3a", "w": "#a8d8ff"}, {
        4: [
            ".hh.",
            "hssh",
            ".ss.",
            "acca",
            ".a.a",
            ],
        6: [
            "..hhh...",
            ".hhhhh..",
            ".hkssk..",
            ".hsSss..",
            "..hhh...",
            ".acccam.",
            "sacccaM.",
            ".aaaaa..",
            ".aa.aa..",
            ".BB.BB..",
            ],
        8: [
            "...hhh....",
            "..hhhhh...",
            "..hssssh..",
            "..hkssk...",
            "..hsSSs...",
            "...hhh....",
            "..cacccac.",
            ".scaaaaacm",
            ".scaaaaacM",
            "..CaaaaaC.",
            "..CaaaaaC.",
            "...aa.aa..",
            "...CC.CC..",
            "...BB.BB..",
            ],
        }),
    "pip": ({"s": "#e8b48a", "S": "#b8805a", "k": "#2a1c14", "r": "#c86a2a", "g": "#5a8a3a", "G": "#3a6020", "p": "#b89060", "P": "#7a5a34", "B": "#3a2a1e", "y": "#ffd24a", "t": "#a8783a", "T": "#6a4a2a"}, {
        4: [
            "gg..",
            "ss.P",
            "GGPP",
            ".B.B",
            ],
        6: [
            ".ggg....",
            "ggggg...",
            ".kssk...",
            ".ssSs.PP",
            ".GGGGPpP",
            "sGGGGPpP",
            ".GyGGPPP",
            ".ttt....",
            ".B.B....",
            ],
        8: [
            "..ggg.....",
            ".ggggg....",
            "ggggggg...",
            "..ksks....",
            "..ssSs.PPP",
            "..rrrr.PpP",
            ".GGGGGPPpP",
            "sGGyGGPPPP",
            "sGGGGGPpP.",
            ".GGGGG.PP.",
            "..tttt....",
            "..t..t....",
            "..T..T....",
            ".BB..BB...",
            ],
        }),
}

CHEST = {
    4: ["....", "yYYy", "YyyY", "YYYY"],
    6: ["......", ".yyyy.", "yYYYYy", "YyKyyY", "YYYYYY", "BBBBBB"],
    8: ["........", ".yyyyyy.", "yYYYYYYy", "YYYyyYYY", "BBBKKBBB", "YYYYYYYY", "YYYyyYYY", "BBBBBBBB"],
}
CHEST_OPEN = {
    4: ["....", "B..B", "YyyY", "YYYY"],
    6: ["......", "BBBBBB", "Y....Y", "YyyyyY", "YYYYYY", "BBBBBB"],
    8: ["........", "BBBBBBBB", "Y......Y", "Y.yyyy.Y", "YyyyyyyY", "YYYYYYYY", "YYYYYYYY", "BBBBBBBB"],
}
#: At the closest zoom, Kindle is the full-size battle sprite.
PLAYER[8] = list(art.SPRITES["kindle"][0])
PLAYER_FLICKER[8] = list(art.SPRITES["kindle"][1])
OUTLINE = art.OUTLINE_PALETTE["@"]
_PAL = dict(art.PALETTE, h="#6a4a2a", Y="#b8862a", y="#ffd24a", K="#1a1210", B="#3e2a1a")
_PAL.update(art.OUTLINE_PALETTE)
#: Kindle on the map, at every zoom: her own palette, with the outline colours.
PLAYER_PAL = dict(art.palette("kindle"), **art.OUTLINE_PALETTE)

#: The tile sizes the map can be drawn at, from far to close.
ZOOMS = (4, 6, 8)


WARM = "%"                        # the edge next to flame: a deep ember, so fire still glows


def outlined(rows: "list[str] | tuple[str, ...]", glow: str = "") -> tuple[str, ...]:
    """A sprite with a one-pixel dark edge (see :func:`hearthglyph.realm.art.outline`)."""
    return art.outline(rows, glow)


def _sized(table: dict, N: int) -> list[str]:
    """The drawing for tile size ``N``, or the nearest smaller one."""
    if N in table:
        return table[N]
    return table[max([k for k in table if k <= N] or [min(table)])]


@lru_cache(maxsize=256)
def shrink(key: str, height: int, max_width: int) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...]]:
    """A monster's battle art scaled down to ``height`` pixels (no wider than ``max_width``).

    Each target pixel takes the most common colour in its source block, if enough of the block
    is filled (thin things like bones are kept with a low threshold).
    """
    big = key in art.LARGE
    src = art.frame(key, 0.0, large=big)
    pal = art.palette(key, large=big)
    sh, sw = len(src), len(src[0])
    scale = max(1.0, sh / height, sw / max_width)          # smaller, never blown up
    th, tw = max(1, round(sh / scale)), max(1, round(sw / scale))
    rows = []
    for ty in range(th):
        y0, y1 = int(ty * scale), max(int(ty * scale) + 1, int((ty + 1) * scale))
        row = ""
        for tx in range(tw):
            x0, x1 = int(tx * scale), max(int(tx * scale) + 1, int((tx + 1) * scale))
            counts: dict[str, int] = {}
            total = 0
            for yy in range(y0, min(y1, sh)):
                for xx in range(x0, min(x1, sw)):
                    total += 1
                    ch = src[yy][xx]
                    if ch != ".":
                        counts[ch] = counts.get(ch, 0) + 1
            filled = sum(counts.values())
            row += max(counts, key=counts.get) if counts and filled / max(1, total) >= 0.3 else "."
        rows.append(row)
    return tuple(rows), tuple(sorted(pal.items()))


#: Hand-drawn monsters for the small (4-pixel) tiles, where shrinking the battle art loses too much.
MAP_PAL = {
    "x": "#ece4d6", "X": "#a89e90", "k": "#140e0c",
    "o": "#ffb36b", "O": "#ff8c42", "R": "#c04a10",
    "p": "#9a6ad8", "P": "#5a3496", "N": "#ff4a6a",
    "g": "#7ee06a", "G": "#3e9a3a", "y": "#ffd24a", "b": "#7a5232",
    "v": "#d0488a", "V": "#8a2458", "w": "#f2e4cc",
    "F": "#fff0b0", "f": "#ffcf5a",
    "c": "#9aac52", "C": "#5e6e2c", "t": "#6a4a2a",
    "m": "#3e7a2e", "s": "#e8e0d4",
    "a": "#3a2e5e", "A": "#0c0a14", "n": "#a898f0", "E": "#ff5a3a",
    "l": "#a8c070", "L": "#6a7a40", "i": "#e08aa0",
    "d": "#d8481c", "D": "#7a1a0a", "Z": "#ffc850",
    "q": "#8a7e74", "Q": "#5e544c", "j": "#3a332e", **art.OUTLINE_PALETTE,
}
MAP4 = {
    "skeleton": [".xxx.", "xkxkx", ".xxx.", "..x..", "xxxxx", "x.X.x", "x.x.x", ".x.x.", ".x.x."],
    "slime": [".oO..", "oOOOo", "OkOkO", "OOOOO", "RRRRR"],
    "bat": ["P....P", "PP..PP", "PPppPP", ".pNNp.", "..pp.."],
    "goblin": ["g...g", "ggggg", ".yky.", ".ggg.", "bbbbb", ".bbb.", ".G.G."],
    "fungus": [".vvv.", "vwvwv", "VVVVV", "..w..", ".wkw.", ".www.", ".w.w."],
    "wisp": ["..F.", ".fF.", "fFFf", "fkfk", "OffO", ".OO."],
    "ogre": [".cccc.", ".ckkc.", ".cccc.", "cccccc", "cCbbCc", "c.bb.c", ".CC.CC", ".CC.CC"],
    "shaman": ["s.s..", "sssst", "skskt", ".ss.t", "mmmmt", "mmmm.", ".mm..", ".b.b."],
    "shade": [".aaa.", "aAAAa", "aNANa", "aAAAa", "nAAAn", "aAAAa", "a.a.a"],
    "wraith": [".aa..", "aAAa.", "aEAEa", "aAAAa", "nAAAn", "aAAAa", "aAAAa", "n.a.n"],
    "abomination": [".llll.", "lkllkl", "lliill", "llllll", "ilLLli", ".llll.", ".L..L."],
    "golem": [".QQQ.", "QFkFQ", ".QOQ.", "QqfqQ", "Q.Q.Q", ".Q.Q.", "jj.jj"],
    "dragon": ["D.......D.", "dD.....Dd.", ".dddddd...", "ddZkdddd.d", "ddddddddd.", ".dZZZZdd..",
               ".dddddddd.", "dd.dd.dd..", "D..D..D..."],
}

MONSTER_SPRITE = {"Slime": "slime", "Goblin": "goblin", "Bat": "bat", "Bats": "bat", "Spore Cap": "fungus",
                  "Shaman": "shaman", "Skeleton": "skeleton", "Skeletons": "skeleton", "Wisp": "wisp",
                  "Wisps": "wisp", "Ogre": "ogre", "Shade": "shade", "Shades": "shade", "Wraith": "wraith",
                  "Abomination": "abomination", "Bog Abomination": "abomination",
                  "Golem": "golem", "Golems": "golem", "Slag Golem": "golem", "Warchief Grub": "shaman",
                  "Ashmaw": "dragon"}


def entity_sprite(e, N: int, t: float) -> tuple[list[str] | tuple[str, ...], dict[str, str]] | None:
    """Pixels and palette for an entity on the map (None: no sprite, draw nothing)."""
    if e.kind == "chest":
        return _sized(CHEST_OPEN if e.data.get("open") else CHEST, N), _PAL
    if e.kind == "npc" and e.data.get("sprite") not in art.SPRITES:
        look = PEOPLE.get(e.data.get("look") or e.data.get("portrait") or "")
        if look is not None:
            pal, drawings = look
            return _sized(drawings, N), dict(pal, **art.OUTLINE_PALETTE)
        pal = dict(_PAL, C=e.color, c=mix(e.color, "#ffffff", 0.3))       # anyone else: a tinted person
        return _sized(PERSON, N), pal
    key = e.data.get("sprite") or MONSTER_SPRITE.get(e.name) or MONSTER_SPRITE.get(e.name.rstrip("s"))
    if key is None:
        return None
    if N == 4 and key in MAP4:
        return MAP4[key], MAP_PAL
    if key not in art.SPRITES:
        return None
    big = e.kind in ("boss",)
    height = N * (3 if big else 2) - (0 if big else 1)
    rows, pal = shrink(key, height, N * (3 if big else 2))
    return rows, dict(pal, **art.OUTLINE_PALETTE)


# ------------------------------------------------------------------ autotiling
#: Tiles that join their neighbours: which tiles count as the same (no edge between them), and
#: the edge's colours, outermost first (the first can shimmer: the time and position pick it).
JOINS: dict[str, tuple[frozenset[str], tuple[str, ...]]] = {
    "water": (frozenset({"water", "shallows", "bridge"}), ("#d8ecff", "#8ac0e8")),
    "shallows": (frozenset({"water", "shallows", "bridge"}), ("#cfe4f4", "#9ac8e4")),
    "lava": (frozenset({"lava"}), ("#2a0e06", "#ff7a20")),
    "bog": (frozenset({"bog", "reeds", "dead_tree"}), ("#2a3416",)),
}
FOAM = {"water", "shallows"}


def _edge_colors(key: str) -> tuple[frozenset[str], tuple[str, ...]]:
    if key in JOINS:
        return JOINS[key]
    spec = CUSTOM[key]
    cols = [c for c in _custom_frame(key, 8, 0) if c is not None] or ["#808080"]
    avg = "#%02x%02x%02x" % tuple(sum(int(c[k:k + 2], 16) for c in cols) // len(cols) for k in (1, 3, 5))
    spec.setdefault("edge", (frozenset({key}), (mix(avg, "#000000", 0.55),)))
    return spec["edge"]


def _edges(canvas: PixelCanvas, m, key: str, tx: int, ty: int, bx: int, by: int, N: int, t: float,
           lit: bool) -> None:
    """Edge the tile at ``(tx, ty)`` where it meets tiles that aren't its kind: foam at the
    water's edge, a crust and a glowing rim round lava, a bank round bog, a dark line round a
    map's own joining tiles. Corners round off, inside and out."""
    same, colors = _edge_colors(key)

    def other(dx: int, dy: int) -> bool:
        x, y = tx + dx, ty + dy
        if not (0 <= x < m.width and 0 <= y < m.height):
            return False
        return m.tiles[y * m.width + x] not in same
    n, s_, w, e = other(0, -1), other(0, 1), other(-1, 0), other(1, 0)
    corners = [(0, 0, other(-1, -1) and not n and not w), (N - 1, 0, other(1, -1) and not n and not e),
               (0, N - 1, other(-1, 1) and not s_ and not w), (N - 1, N - 1, other(1, 1) and not s_ and not e)]
    if not (n or s_ or w or e or any(c for _, _, c in corners)):
        return
    foam = key in FOAM
    depth = len(colors) if N >= 6 else 1
    for j in range(N):
        for i in range(N):
            d = min(j if n else N, N - 1 - j if s_ else N, i if w else N, N - 1 - i if e else N)
            if d >= depth:
                if not any(c and abs(i - ci) + abs(j - cj) < depth for ci, cj, c in corners):
                    continue
                d = min(abs(i - ci) + abs(j - cj) for ci, cj, c in corners if c)
            c = colors[d]
            if foam and d == 0 and math.sin(t * 2.2 + (tx * N + i) * 0.7 + (ty * N + j) * 0.5) < -0.3:
                c = colors[-1]                                 # the foam laps
            elif key == "lava" and d == 1 and math.sin(t * 3 + tx + ty) > 0.5:
                c = "#ffd860"                                  # the rim brightens and dims
            canvas.set(bx + i, by + j, c if lit else dim(c))


# -------------------------------------------------------------------- renderer
def render(canvas: PixelCanvas, area, cam: Vec, N: int, t: float, visible=None, player: Vec | None = None,
           player_blink: bool = False, ox: int = 0, oy: int = 0,
           walks: "dict[int, tuple[int, int, int]] | None" = None,
           player_walk: tuple[int, int, int] = (0, 0, -1)) -> None:
    """Paint ``area`` onto ``canvas`` with pixel ``cam`` at the canvas origin (offset by ``ox, oy``).

    ``visible`` is the set of tiles in view (dark areas); remembered tiles are dimmed and unknown
    ones left black. ``player`` is drawn as Kindle. Anyone walking (``walks`` by ``id`` of the
    entity, and ``player_walk`` for Kindle: ``(dx, dy, frame)`` from a
    :class:`~hearthglyph.realm.walking.Walker`) is drawn that many pixels off their tile, in
    that frame of :func:`~hearthglyph.realm.art.walk_cycle`.
    """
    m = area.map
    W, H = canvas.width, canvas.height
    tx0, ty0 = (cam.x - ox) // N, (cam.y - oy) // N
    tx1, ty1 = tx0 + W // N + 2, ty0 + H // N + 3
    seen = None if visible is None else visible
    explored = m.explored

    def state(x: int, y: int) -> int:                # 2 visible, 1 remembered, 0 unknown
        if seen is None:
            return 2
        if (x, y) in seen:
            return 2
        return 1 if explored[y * m.width + x] else 0

    px = canvas.px
    for ty in range(max(0, ty0), min(m.height, ty1)):
        for tx in range(max(0, tx0), min(m.width, tx1)):
            st = state(tx, ty)
            if st == 0:
                continue
            key = m.tiles[ty * m.width + tx]
            g = ground(ground_key(key), N, tx, ty, t)
            bx, by = tx * N - cam.x + ox, ty * N - cam.y + oy
            for j in range(N):
                yy = by + j
                if not 0 <= yy < H:
                    continue
                row = yy * W
                for i in range(N):
                    xx = bx + i
                    if 0 <= xx < W:
                        c = g[j * N + i]
                        px[row + xx] = c if st == 2 else dim(c)
            if key in JOINS or key in CUSTOM and CUSTOM[key]["joins"]:
                _edges(canvas, m, key, tx, ty, bx, by, N, t, st == 2)
            if key not in TALL:
                for dx, dy, c in obj(key, N, tx, ty, t):
                    canvas.set(bx + dx, by + dy, c if st == 2 else dim(c))

    ents: dict[tuple[int, int], list] = {}
    for e in area.entities:
        ents.setdefault((e.pos.x, e.pos.y), []).append(e)
    for ty in range(max(0, ty0), min(m.height, ty1 + 2)):
        for tx in range(max(0, tx0 - 1), min(m.width, tx1 + 1)):
            st = state(tx, ty)
            if st == 0:
                continue
            key = m.tiles[ty * m.width + tx]
            bx, by = tx * N - cam.x + ox, ty * N - cam.y + oy
            if key in TALL:
                for dx, dy, c in obj(key, N, tx, ty, t):
                    canvas.set(bx + dx, by + dy, c if st == 2 else dim(c))
            if st != 2:
                continue
            for e in ents.get((tx, ty), ()):
                spr = entity_sprite(e, N, t)
                if spr is None:
                    continue
                rows, pal = spr
                wx, wy, wf = walks.get(id(e), (0, 0, -1)) if walks else (0, 0, -1)
                if wf >= 0 and e.kind != "boss":
                    rows = art.walk_cycle(tuple(rows))[wf]
                drop = 0
                if N >= 6:                                   # closer in: characters get a dark edge
                    rows, drop = outlined(rows), 1
                w, h = len(rows[0]), len(rows)
                bob = 1 if e.hostile and wf < 0 and math.sin(t * 4 + tx) > 0.6 else 0
                tint = None
                if e.stun > 0 and int(t * 6) % 2:
                    tint = dim
                elif e.name in ("Shade", "Shades", "Wraith") and int(t * 5 + tx) % 3 == 0:
                    tint = lambda c: mix(c, "#000000", 0.4)          # flicker
                elif e.kind == "elite" and int(t * 3) % 2:
                    tint = lambda c: mix(c, "#ffd24a", 0.35)         # named foes glow
                canvas.blit(bx + wx + (N - w) // 2, by + wy + N - h - bob + drop, rows, pal, tint)
            if player is not None and (tx, ty) == (player.x, player.y) and not player_blink:
                rows = _sized(PLAYER_FLICKER if int(t * 5) % 2 else PLAYER, N)
                px_, py_, pf = player_walk
                if pf >= 0:
                    rows = art.walk_cycle(tuple(rows))[pf]
                drop = 0
                if N >= 6:
                    rows, drop = outlined(rows, art.GLOW["kindle"]), 1
                canvas.blit(bx + px_ + (N - len(rows[0])) // 2, by + py_ + N - len(rows) + drop, rows, PLAYER_PAL)


__all__ = ["MAP4", "MAP_PAL", "PEOPLE", "ZOOMS", "JOINS", "CUSTOM", "register_tile", "outlined", "OUTLINE", "render", "ground", "obj", "entity_sprite", "shrink", "mix", "dim", "TALL", "SOLID"]
