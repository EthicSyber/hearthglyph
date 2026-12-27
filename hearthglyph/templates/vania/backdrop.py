"""What's behind every room: an old mine, drawn in code on a pixel canvas.

``mine(canvas, t, area)`` is called each frame with the seconds gone by (so things can move) and
the area the room is in (so each area can look its own). Change the colours, add things, or write
a backdrop of your own and give it to ``VaniaArt(backdrop=...)`` in game.py.
"""
from __future__ import annotations

import math
import random

#: Each area's rock, from the top of the picture to the bottom.
AREAS = {"upper": ("#120e0c", "#2a1e16"), "lower": ("#0a0c12", "#16202a")}


def mix(a: str, b: str, t: float) -> str:
    """The colour ``t`` of the way from ``a`` to ``b``."""
    t = max(0.0, min(1.0, t))
    ra, ga, ba = (int(a[i:i + 2], 16) for i in (1, 3, 5))
    rb, gb, bb = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * t), round(ga + (gb - ga) * t), round(ba + (bb - ba) * t))


def mine(c, t: float, area: str = "") -> None:
    """Old timber props holding the rock up, lanterns flickering on them, dust drifting down."""
    W, H = c.width, c.height
    if not W or not H:
        return
    top, bottom = AREAS.get(area, AREAS["upper"])
    for y in range(H):
        c.fill(mix(top, bottom, y / max(1, H)), 0, y, W, 1)
    gap = max(12, W // 4)
    for i, x in enumerate(range(gap // 2, W, gap)):          # props: two posts and a cap
        c.fill("#2a1c12", x, H // 5, 2, H)
        c.fill("#2a1c12", x + gap // 2, H // 5, 2, H)
        c.fill("#3a2616", x - 1, H // 5, gap // 2 + 4, 2)
        flicker = 0.75 + 0.25 * math.sin(t * 9 + i * 2.1) * math.sin(t * 3.3 + i)
        lx, ly = x + gap // 4, H // 5 + 4
        for r in (5, 3):                                     # the lantern's glow, then the lantern
            c.circle(lx, ly, r, mix(bottom, "#ffb040", 0.18 * flicker * (6 - r) / 3), fill=True)
        c.fill(mix("#a86010", "#fff0a0", flicker), lx, ly, 1, 2)
    rng = random.Random(5)
    if area == "lower":                                      # water drips in the lower workings
        for _ in range(max(2, W // 20)):
            x, speed = rng.randrange(W), rng.uniform(6, 12)
            y = int((t * speed + rng.uniform(0, H)) % H)
            c.fill("#3a6a8a", x, y, 1, 2)
    for _ in range(max(3, W // 10)):                         # dust, drifting down
        x, speed = rng.randrange(W), rng.uniform(1, 3)
        y = int((t * speed + rng.uniform(0, H)) % H)
        c.set(int(x + math.sin(t + y * 0.2) * 2) % W, y, "#5a4a3a")
