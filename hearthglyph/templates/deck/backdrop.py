"""What's behind every fight: the Thorn Wood at night, drawn in code on a pixel canvas.

``wood(canvas, t)`` is called each frame with the seconds gone by, so things can move. Change the
colours, add trees, or write a backdrop of your own and give it to ``DeckArt(backdrop=...)`` in
game.py.
"""
from __future__ import annotations

import math
import random


def mix(a: str, b: str, t: float) -> str:
    """The colour ``t`` of the way from ``a`` to ``b``."""
    t = max(0.0, min(1.0, t))
    ra, ga, ba = (int(a[i:i + 2], 16) for i in (1, 3, 5))
    rb, gb, bb = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * t), round(ga + (gb - ga) * t), round(ba + (bb - ba) * t))


def wood(c, t: float) -> None:
    """Moonlight through the trees, fireflies drifting, mist along the ground."""
    W, H = c.width, c.height
    if not W or not H:
        return
    ground = int(H * 0.65)
    for y in range(H):                                     # the sky, then the forest floor
        if y < ground:
            c.fill(mix("#060a14", "#1a2a3a", y / max(1, ground)), 0, y, W, 1)
        else:
            c.fill(mix("#1a2016", "#0a0c08", (y - ground) / max(1, H - ground)), 0, y, W, 1)
    rng = random.Random(3)
    trunks = [(rng.randrange(W), i % 2) for i in range(max(3, W // 14))]
    for x, far in trunks:                                  # far trunks, pale
        if far:
            c.fill("#1c2a2c", x, 0, 2, ground)
    c.circle(int(W * 0.16), int(H * 0.12), max(2, H // 12), "#d8e4f0", fill=True)   # the moon, between them
    for x, far in trunks:                                  # and near trunks, dark, in front
        if not far:
            c.fill("#0c1210", x, 0, 4, ground + 3)
    for i in range(10):                                    # fireflies
        x = (rng.randrange(W) + math.sin(t * 0.7 + i) * 4) % max(1, W)
        y = ground - rng.randrange(max(1, ground // 2)) + math.cos(t + i * 2) * 2
        if math.sin(t * 3 + i * 1.7) > 0:
            c.set(int(x), int(y), "#ffe68a")
    for band in range(2):                                  # mist drifting along the ground
        y = ground + 1 + band * 2
        for x in range(W):
            if math.sin((x + t * (5 + band * 3)) * 0.15 + band) > 0.5:
                c.set(x, y, "#3a4a4a")
