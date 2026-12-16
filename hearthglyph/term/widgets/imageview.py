"""ImageView: a PNG or GIF (or any :class:`~hearthglyph.term.image.Image`) on screen, two
pixels per cell, with zoom, panning, a background for see-through pixels, and animation.

In a terminal that shows real pixels (see :mod:`~hearthglyph.term.graphics`) the picture is
shown at its own sharpness over the half blocks; in a 256- or 16-colour terminal it's dithered
(set :attr:`ImageView.depth`, which :class:`~hearthglyph.term.view.ViewScene` does).

Keys: ``+``/``-`` zoom, ``0`` fit the space, ``1`` actual size, arrows (or ``hjkl``) pan,
``b`` background (checks, dark, light), ``space`` pause or play an animation, ``,``/``.`` step a
frame. The wheel zooms too.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Sequence

from ..buffer import Surface
from ..image import Image, dither, load_frames
from ..keys import Key, Mouse
from ..width import truncate
from .basic import T, Widget

ZOOMS = (1, 2, 3, 4, 6, 8, 12, 16)
BACKGROUNDS = (("checks", None), ("dark", (24, 22, 20)), ("light", (238, 236, 232)))
_CHECK = ((58, 56, 54), (40, 38, 36))
CHECK_SIZE = 4


class ImageView(Widget):
    """Shows an image file, an :class:`Image`, or frames ``[(Image, seconds), …]``.

    ``zoom`` is ``None`` to fit the space (never bigger than actual size, unless the image is
    tiny: small pixel art is blown up by whole numbers to fill it), or a whole number of screen
    pixels per image pixel.
    """
    can_focus = True

    def __init__(self, source: "str | os.PathLike[str] | Image | Sequence[tuple[Image, float]]",
                 zoom: int | None = None, background: str = "checks"):
        super().__init__()
        if isinstance(source, Image):
            self.frames: list[tuple[Image, float]] = [(source, 0.0)]
            self.name = ""
        elif isinstance(source, (str, os.PathLike)):
            self.frames = load_frames(source)
            self.name = Path(source).name
        else:
            self.frames = list(source)
            self.name = ""
        self.zoom = zoom
        self.background = next((i for i, (n, _) in enumerate(BACKGROUNDS) if n == background), 0)
        self.frame = 0
        self.playing = len(self.frames) > 1
        self.clock = 0.0
        self.pan_x = self.pan_y = 0
        self._cache: dict[tuple, Image] = {}
        self._area = (0, 0)
        self._shown = (1.0, 0, 0)                  # scale, width, height of what was last drawn
        self.depth: int | None = None              # the terminal's colour depth; below truecolor, dither
        self._id = id(self)

    # ---------------------------------------------------------------- facts
    @property
    def image(self) -> Image:
        """The frame showing now."""
        return self.frames[self.frame][0]

    @property
    def size(self) -> tuple[int, int]:
        return self.image.width, self.image.height

    def describe(self) -> str:
        """``320×240 · 8 frames · fit (50%) · checks``."""
        w, h = self.size
        parts = [f"{w}×{h}"]
        if len(self.frames) > 1:
            parts.append(f"frame {self.frame + 1}/{len(self.frames)}" + ("" if self.playing else " · paused"))
        scale = self._shown[0]
        pct = f"{scale * 100:.0f}%"
        parts.append(f"fit ({pct})" if self.zoom is None else f"×{self.zoom}")
        parts.append(BACKGROUNDS[self.background][0])
        return " · ".join(parts)

    # ---------------------------------------------------------------- changes
    def zoom_in(self) -> None:
        cur = self.zoom if self.zoom is not None else max(1, int(self._shown[0]))
        self.zoom = next((z for z in ZOOMS if z > cur), ZOOMS[-1])

    def zoom_out(self) -> None:
        if self.zoom is None:
            return
        smaller = [z for z in ZOOMS if z < self.zoom]
        self.zoom = smaller[-1] if smaller else None
        if self.zoom is None:
            self.pan_x = self.pan_y = 0

    def fit(self) -> None:
        self.zoom, self.pan_x, self.pan_y = None, 0, 0

    def actual_size(self) -> None:
        self.zoom = 1

    def pan(self, dx: int, dy: int) -> None:
        self.pan_x += dx
        self.pan_y += dy
        self._clamp_pan()

    def step(self, n: int = 1) -> None:
        """Show the next (or, with -1, the previous) frame."""
        self.frame = (self.frame + n) % len(self.frames)
        self.clock = 0.0

    def update(self, dt: float) -> None:
        """Advance an animation by ``dt`` seconds."""
        if not self.playing or len(self.frames) < 2:
            return
        self.clock += dt
        for _ in range(len(self.frames)):
            delay = self.frames[self.frame][1] or 0.1
            if self.clock < delay:
                break
            self.clock -= delay
            self.frame = (self.frame + 1) % len(self.frames)

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse) and self._local_mouse(ev) is not None:
            if ev.action == "scroll_up":
                self.zoom_in()
                return True
            if ev.action == "scroll_down":
                self.zoom_out()
                return True
            return False
        if not isinstance(ev, Key) or not self.focused:
            return False
        step = 8 * (self.zoom or 1)
        moves = {"left": (-step, 0), "h": (-step, 0), "right": (step, 0), "l": (step, 0),
                 "up": (0, -step), "k": (0, -step), "down": (0, step), "j": (0, step)}
        if ev in ("+", "="):
            self.zoom_in()
        elif ev in ("-", "_"):
            self.zoom_out()
        elif ev == "0":
            self.fit()
        elif ev == "1":
            self.actual_size()
        elif ev == "b":
            self.background = (self.background + 1) % len(BACKGROUNDS)
            self._cache.clear()
        elif ev == "space" and len(self.frames) > 1:
            self.playing = not self.playing
        elif ev == "." and len(self.frames) > 1:
            self.playing = False
            self.step(1)
        elif ev == "," and len(self.frames) > 1:
            self.playing = False
            self.step(-1)
        elif str(ev) in moves and self.zoom is not None:
            self.pan(*moves[str(ev)])
        else:
            return False
        return True

    # ---------------------------------------------------------------- drawing
    def _picture(self, view: Image, colour):
        """What a terminal with real pixels shows: the picture at its own detail, not the half
        blocks (made only if it's really sent)."""
        zoom, pan_x, pan_y = self.zoom, self.pan_x, self.pan_y
        src = self.image

        def make(cols: int, rows: int, cw: int, ch: int) -> Image:
            if zoom is None:
                pic = src
            else:
                pic = src.crop(pan_x // zoom, pan_y // zoom, -(-view.width // zoom), -(-view.height // zoom))
            target_w, target_h = cols * cw, rows * ch
            k = min(target_w // max(1, pic.width), target_h // max(1, pic.height))
            if k > 1:                                          # small or pixel art: crisp, whole numbers
                pic = pic.scaled(k)
            elif pic.width > target_w * 2 or pic.height > target_h * 2:
                pic = pic.fit(target_w, target_h)              # much bigger than needed: less to send
            if colour is not None and not pic.opaque:
                pic = pic.over(colour)
            return pic
        return make

    def _scaled(self) -> Image:
        aw, ah = self._area
        img = self.image
        key = (self.frame, self.zoom, aw, ah)
        out = self._cache.get(key)
        if out is None:
            if len(self._cache) > 64:
                self._cache.clear()
            if self.zoom is None:
                out = img.fit(aw, ah, upscale=max(img.width, img.height) <= 64)
            else:
                out = img.scaled(self.zoom) if self.zoom > 1 else img
            self._cache[key] = out
        return out

    def _clamp_pan(self) -> None:
        aw, ah = self._area
        _, w, h = self._shown
        self.pan_x = max(0, min(self.pan_x, max(0, w - aw)))
        self.pan_y = max(0, min(self.pan_y, max(0, h - ah)))
        self.pan_y -= self.pan_y % 2                # keep whole cells

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        W, H = s.width, s.height - 1
        if W <= 0 or H <= 0:
            return
        self._area = (W, H * 2)
        img = self._scaled()
        self._shown = (img.width / max(1, self.image.width), img.width, img.height)
        self._clamp_pan()
        view = img
        if img.width > W or img.height > H * 2:
            view = img.crop(self.pan_x, self.pan_y, min(W, img.width), min(H * 2, img.height))
        name, colour = BACKGROUNDS[self.background]
        ox = max(0, (W - view.width) // 2)
        oy = max(0, (H - (view.height + 1) // 2) // 2)
        state = (self.frame, self.zoom, view.width, view.height, self.pan_x, self.pan_y, self.background)
        cells = self._cache.get(("cells", self.depth) + state)
        if cells is None:
            cells = view
            if colour is None and not view.opaque:
                cells = _checks(view.width, view.height)
                cells.paste(view, 0, 0)
            elif colour is not None and not view.opaque:
                cells = view.over(colour)
            if self.depth is not None:
                cells = dither(cells, self.depth, "ordered" if len(self.frames) > 1 else "floyd")
            self._cache[("cells", self.depth) + state] = cells
        s.image(ox, oy, cells, picture=self._picture(view, colour), key=(self._id,) + state)
        hints = []
        if self.zoom is not None and (img.width > W or img.height > H * 2):
            hints.append("arrows pan")
        if len(self.frames) > 1:
            hints.append("space play/pause · , . frame")
        hints += ["+ - zoom · 0 fit", "b background"]
        info = self.describe() + "   " + " · ".join(hints)
        s.text(0, s.height - 1, truncate(info, W), th.muted)


def _checks(w: int, h: int) -> Image:
    out = Image(w, h)
    a, b = bytes(_CHECK[0] + (255,)), bytes(_CHECK[1] + (255,))
    for y in range(h):
        row = bytearray()
        for x in range(w):
            row += a if ((x // CHECK_SIZE) + (y // CHECK_SIZE)) % 2 == 0 else b
        out.data[y * w * 4:(y + 1) * w * 4] = row
    return out
