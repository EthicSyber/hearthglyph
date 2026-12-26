"""The backgrounds of __TITLE__, drawn fresh every frame so things can move.

Each one is a function ``draw(canvas, t)``: ``canvas`` is a
:class:`~hearthglyph.term.pixels.PixelCanvas` the size of the picture, ``t`` the seconds since
the story started. Add one here, put it in ``BACKGROUNDS``, and ``bg its-name`` in the story
shows it.
"""
from __future__ import annotations

import math
from collections.abc import Callable

from hearthglyph.term.pixels import PixelCanvas


def _mix(a: str, b: str, k: float) -> str:
    """The colour ``k`` of the way from ``a`` to ``b``."""
    k = max(0.0, min(1.0, k))
    pa = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    pb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * k):02x}" for x, y in zip(pa, pb))


def shore(c: PixelCanvas, t: float) -> None:
    """The shore at night: a stormy sky, the lighthouse on its rock, its beam sweeping, rain."""
    W, H = c.width, c.height
    sea = int(H * 0.62)
    for y in range(sea):
        c.fill(_mix("#0a0c1c", "#2a3048", y / max(1, sea)), 0, y, W, 1)
    for y in range(sea, H):                                  # the sea, its swell moving
        c.fill(_mix("#14203a", "#0a1020", (y - sea) / max(1, H - sea)), 0, y, W, 1)
    for x in range(0, W, 2):
        y = sea + int(math.sin(x * 0.3 + t * 2.0) * 1.2)
        c.set(x, y, "#4a5a7a")
    tx = int(W * 0.5)                                        # the tower on its rock, far off
    c.polygon([(tx - W * 0.06, sea + 3), (tx - W * 0.03, sea - 3), (tx + W * 0.03, sea - 3), (tx + W * 0.07, sea + 3)],
              "#1a1a22")
    top = int(H * 0.22)
    c.polygon([(tx - 3, sea - 2), (tx - 2, top), (tx + 2, top), (tx + 3, sea - 2)], "#d8d0c0")
    for y in range(top + 3, sea - 2, 5):                     # its red bands
        c.fill("#a83a2a", tx - 2, y, 5, 2)
    c.rect(tx - 2, top - 3, 5, 3, "#ffe08a", fill=True)      # the lamp
    angle = t * 0.9                                          # the beam, swinging round
    reach = W * 0.55 * abs(math.cos(angle))
    side = 1 if math.sin(angle) > 0 else -1
    c.line(tx, top - 2, tx + side * reach, top - 2 - H * 0.03, "#c8b070")
    c.line(tx, top - 2, tx + side * reach * 0.7, top - 1, "#8a7a50")
    for k in range(40):                                      # rain, slanting
        x = (k * 37 + int(t * 30)) % W
        y = (k * 53 + int(t * 60)) % H
        c.line(x, y, x - 1, y + 2, "#5a6a8a")


def lamp_room(c: PixelCanvas, t: float) -> None:
    """The lamp room at the top of the tower: the great lens glowing, rain on the windows."""
    W, H = c.width, c.height
    c.fill("#1c1610")
    for i in range(4):                                       # windows all round
        x0 = int(W * (0.04 + i * 0.25))
        c.rect(x0, int(H * 0.12), int(W * 0.2), int(H * 0.5), "#0c1424", fill=True)
        c.rect(x0, int(H * 0.12), int(W * 0.2), int(H * 0.5), "#4a3a28")
        for k in range(6):
            x = x0 + 1 + (k * 7 + int(t * 9)) % max(1, int(W * 0.2) - 2)
            y = int(H * 0.12) + 1 + (k * 11 + int(t * 20)) % max(1, int(H * 0.5) - 2)
            c.set(x, y, "#3a4a6a")
    c.fill("#2a2016", 0, int(H * 0.7), W, H)                 # the floor
    glow = 0.6 + 0.4 * math.sin(t * 3.1) * math.sin(t * 1.7)
    cx, cy = W // 2, int(H * 0.5)                            # the lens, glowing
    c.ellipse(cx, cy, W * 0.09, H * 0.2, _mix("#7a5a20", "#ffe9a0", glow), fill=True)
    for k in range(-2, 3):
        c.line(cx - W * 0.08, cy + k * H * 0.06, cx + W * 0.08, cy + k * H * 0.06, "#c8a050")
    c.rect(int(cx - W * 0.05), int(H * 0.7), int(W * 0.1), int(H * 0.08), "#4a3a28", fill=True)


BACKGROUNDS: dict[str, Callable[[PixelCanvas, float], None]] = {"shore": shore, "lamp-room": lamp_room}
