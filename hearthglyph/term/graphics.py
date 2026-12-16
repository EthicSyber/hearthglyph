"""Real pixels in terminals that can show them: the kitty graphics protocol (kitty, Ghostty,
Konsole), iTerm2's inline images (iTerm2, WezTerm) and sixel (foot, mlterm, xterm, Windows
Terminal…).

Drawing never depends on this. :meth:`Surface.image <hearthglyph.term.buffer.Surface.image>`
always draws an image as half-block cells, so snapshots, recordings and every other terminal
see those; it also records a *placement*. After each frame the :class:`~hearthglyph.term.buffer.Screen`
hands the placements to a :class:`GraphicsLayer`, which shows the real picture over any
placement that nothing was drawn on top of (a dialog over an image leaves the half blocks, so
the dialog stays readable) and takes it away again when it goes.

Which protocol is used comes from :func:`detect_graphics`: ``HEARTHGLYPH_GRAPHICS`` (``kitty``,
``iterm``, ``sixel``, or ``off``) decides; otherwise it's worked out from the terminal's own
environment variables. Inside tmux or screen nothing is sent unless it's asked for.
"""
from __future__ import annotations

import base64
import os
import sys
import zlib
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from .image import Image, encode_png, quantize

__all__ = ["PROTOCOLS", "detect_graphics", "cell_pixels", "Placement", "GraphicsLayer", "kitty_transmit",
           "kitty_place", "kitty_delete", "iterm_image", "sixel"]

PROTOCOLS = ("kitty", "iterm", "sixel")
DEFAULT_CELL = (10, 20)
ESC = "\x1b"
ST = ESC + "\\"


def detect_graphics(env: Mapping[str, str] | None = None, is_tty: bool = True) -> str | None:
    """``"kitty"``, ``"iterm"``, ``"sixel"`` or None (half blocks only)."""
    env = os.environ if env is None else env
    forced = (env.get("HEARTHGLYPH_GRAPHICS") or "").strip().lower()
    if forced in PROTOCOLS:
        return forced
    if forced in ("off", "none", "no", "0", "blocks", "false"):
        return None
    if not is_tty or env.get("TMUX") or env.get("STY") or env.get("TERM", "").startswith("screen"):
        return None
    term, program = env.get("TERM", ""), env.get("TERM_PROGRAM", "")
    if env.get("KITTY_WINDOW_ID") or "kitty" in term or program == "ghostty" or "ghostty" in term \
            or env.get("KONSOLE_VERSION"):
        return "kitty"
    if program in ("iTerm.app", "WezTerm") or env.get("LC_TERMINAL") == "iTerm2" or "wezterm" in term:
        return "iterm"
    if term.startswith(("foot", "mlterm", "yaft", "contour")) or "sixel" in term:
        return "sixel"
    return None


def cell_pixels(fd: int | None = None, size: tuple[int, int] | None = None,
                env: Mapping[str, str] | None = None) -> tuple[int, int]:
    """How big one cell is in pixels, ``(width, height)``: ``HEARTHGLYPH_CELL`` (``10x20``),
    else what the terminal reports for its window, else 10×20."""
    env = os.environ if env is None else env
    forced = env.get("HEARTHGLYPH_CELL", "")
    if "x" in forced:
        try:
            w, h = (int(v) for v in forced.lower().split("x", 1))
            if w > 0 and h > 0:
                return w, h
        except ValueError:
            pass
    if fd is not None and sys.platform != "win32" and size:
        try:
            import fcntl
            import struct
            import termios
            rows, cols, xpx, ypx = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
            if xpx and ypx and cols and rows:
                return max(1, xpx // cols), max(1, ypx // rows)
        except (OSError, ImportError, ValueError):
            pass
    return DEFAULT_CELL


# ------------------------------------------------------------------------- escapes
def _move(x: int, y: int) -> str:
    return f"{ESC}[{y + 1};{x + 1}H"


def kitty_transmit(image_id: int, png: bytes, chunk: int = 4096) -> str:
    """Send a PNG to kitty to keep as image ``image_id`` (shown later with :func:`kitty_place`)."""
    data = base64.b64encode(png).decode("ascii")
    parts = [data[i:i + chunk] for i in range(0, len(data), chunk)] or [""]
    out = []
    for n, part in enumerate(parts):
        more = 1 if n < len(parts) - 1 else 0
        keys = f"a=t,f=100,i={image_id},q=2,m={more}" if n == 0 else f"m={more}"
        out.append(f"{ESC}_G{keys};{part}{ST}")
    return "".join(out)


def kitty_place(image_id: int, placement: int, x: int, y: int, cols: int, rows: int) -> str:
    """Show kept image ``image_id`` over ``cols``×``rows`` cells from ``(x, y)``, as placement
    ``placement`` (placing it again with the same number moves it), without moving the cursor."""
    return f"{_move(x, y)}{ESC}_Ga=p,i={image_id},p={placement},c={cols},r={rows},C=1,q=2{ST}"


def kitty_delete(image_id: int | None = None, placement: int | None = None, free: bool = False) -> str:
    """Take a placement off the screen (or, with no ids, every one); ``free`` forgets the image too."""
    if image_id is None:
        return f"{ESC}_Ga=d,d={'A' if free else 'a'},q=2{ST}"
    if placement is None:
        return f"{ESC}_Ga=d,d={'I' if free else 'i'},i={image_id},q=2{ST}"
    return f"{ESC}_Ga=d,d={'I' if free else 'i'},i={image_id},p={placement},q=2{ST}"


def iterm_image(png: bytes, x: int, y: int, cols: int, rows: int) -> str:
    """iTerm2's inline image, stretched over ``cols``×``rows`` cells from ``(x, y)``."""
    data = base64.b64encode(png).decode("ascii")
    return (f"{_move(x, y)}{ESC}]1337;File=inline=1;size={len(png)};width={cols};height={rows};"
            f"preserveAspectRatio=0;doNotMoveCursor=1:{data}\x07")


def sixel(img: Image, colors: int = 64, background: tuple[int, int, int] | None = None) -> str:
    """The image as a sixel string (``ESC P q … ESC \\``): colours reduced to ``colors``;
    see-through pixels are left alone (or painted ``background``)."""
    if background is not None:
        img = img.over(background)
    palette, idx = quantize(img, colors)
    w, h = img.width, img.height
    out = [f"{ESC}P0;1;0q\"1;1;{w};{h}"]
    for i, (r, g, b) in enumerate(palette):
        out.append(f"#{i};2;{r * 100 // 255};{g * 100 // 255};{b * 100 // 255}")
    for top in range(0, h, 6):
        rows = min(6, h - top)
        bits: dict[int, bytearray] = {}
        for k in range(rows):
            base = (top + k) * w
            bit = 1 << k
            for x in range(w):
                v = idx[base + x]
                if v is None:
                    continue
                line = bits.get(v)
                if line is None:
                    line = bits[v] = bytearray(w)
                line[x] |= bit
        first = True
        for v, line in bits.items():
            if not first:
                out.append("$")                        # back to the start of this band
            first = False
            out.append(f"#{v}")
            out.append(_rle(line))
        out.append("-")                                # next band
    out.append(ST)
    return "".join(out)


def _rle(line: bytearray) -> str:
    out = []
    i, n = 0, len(line)
    while i < n:
        j = i
        while j < n and line[j] == line[i]:
            j += 1
        ch = chr(63 + line[i])
        run = j - i
        out.append(f"!{run}{ch}" if run > 3 else ch * run)
        i = j
    return "".join(out).rstrip("?") or "?"


# ------------------------------------------------------------------------- placements
@dataclass
class Placement:
    """An image on screen: ``cols``×``rows`` cells from ``(x, y)``. ``picture`` is the
    full-resolution image to show there (or a function ``(cols, rows, cell_w, cell_h) -> Image``
    called only when the image is really sent); ``key`` names it so it isn't encoded twice.
    ``cells`` is what the half blocks look like, to tell whether anything was drawn over it."""
    x: int
    y: int
    cols: int
    rows: int
    picture: "Image | Callable[[int, int, int, int], Image]"
    key: Any = None
    cells: list[tuple[list[str], list[Any]]] = field(default_factory=list, repr=False)

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.cols, self.rows

    def make(self, cell: tuple[int, int]) -> Image:
        p = self.picture
        return p(self.cols, self.rows, cell[0], cell[1]) if callable(p) else p


class GraphicsLayer:
    """Shows placements with one protocol, remembering what's on screen between frames."""

    def __init__(self, protocol: str, cell: tuple[int, int] = DEFAULT_CELL, cache: int = 48):
        if protocol not in PROTOCOLS:
            raise ValueError(f"unknown graphics protocol {protocol!r}")
        self.protocol = protocol
        self.cell = cell
        self._shown: dict[tuple[int, int, int, int], tuple[Any, int]] = {}    # rect → (key, kitty image id)
        self._encoded: OrderedDict[Any, tuple[int, bytes | str]] = OrderedDict()
        self._next_id = 1
        self._places: dict[tuple[int, int, int, int], int] = {}             # rect → kitty placement number
        self._cache = cache
        self._sent_ids: set[int] = set()                                    # kitty images it holds
        self.sent = 0                                                       # pictures sent (for tests)

    def _key(self, p: Placement) -> Any:
        if p.key is not None:
            return (p.key, p.cols, p.rows, self.cell)
        img = p.picture if isinstance(p.picture, Image) else None
        if img is None:
            return (id(p.picture), p.cols, p.rows, self.cell)
        return (img.width, img.height, zlib.crc32(img.data), p.cols, p.rows)

    def _encode(self, p: Placement, key: Any, height: int) -> tuple[int, bytes | str] | None:
        hit = self._encoded.get(key)
        if hit is not None:
            self._encoded.move_to_end(key)
            return hit
        img = p.make(self.cell)
        if not img.width or not img.height:
            return None
        if self.protocol == "sixel":
            cw, ch = self.cell
            target = (p.cols * cw, p.rows * ch)
            if (img.width, img.height) != target:
                img = img.resized(*target, smooth=img.width > target[0])
            data: bytes | str = sixel(img)
        else:
            data = encode_png(img)
        hit = (self._next_id, data)
        self._next_id += 1
        self._encoded[key] = hit
        return hit

    def frame(self, placements: list[Placement], written: dict[int, tuple[int, int]], full: bool,
              size: tuple[int, int]) -> str:
        """Escapes that bring the screen up to date. ``written`` is ``{row: (first, last)}`` of
        the cells the frame just wrote; ``full`` means the screen was cleared first."""
        out: list[str] = []
        if full:
            if self.protocol == "kitty" and self._shown:
                out.append(kitty_delete())
            self._shown.clear()
        width, height = size
        want: dict[tuple[int, int, int, int], tuple[Placement, Any]] = {}
        for p in placements:
            if p.cols <= 0 or p.rows <= 0 or p.x < 0 or p.y < 0 or p.x + p.cols > width or p.y + p.rows > height:
                continue
            if self.protocol == "sixel" and p.y + p.rows >= height:     # the last row would scroll the screen
                continue
            want[p.rect] = (p, self._key(p))
        # what went away, or was drawn over
        for rect in list(self._shown):
            if rect not in want or want[rect][1] != self._shown[rect][0]:
                key, image_id = self._shown.pop(rect)
                if self.protocol == "kitty":
                    out.append(kitty_delete(image_id, self._places.get(rect, 1)))
        for rect, (p, key) in want.items():
            touched = any(y in written and written[y][0] < p.x + p.cols and written[y][1] >= p.x
                          for y in range(p.y, p.y + p.rows))
            if rect in self._shown and (self.protocol == "kitty" or not touched):
                continue
            enc = self._encode(p, key, height)
            if enc is None:
                continue
            image_id, data = enc
            if self.protocol == "kitty":
                if image_id not in self._sent_ids:
                    out.append(kitty_transmit(image_id, data))        # type: ignore[arg-type]
                    self._sent_ids.add(image_id)
                place = self._places.setdefault(rect, len(self._places) + 1)
                out.append(kitty_place(image_id, place, p.x, p.y, p.cols, p.rows))
            elif self.protocol == "iterm":
                out.append(iterm_image(data, p.x, p.y, p.cols, p.rows))     # type: ignore[arg-type]
            else:
                out.append(_move(p.x, p.y) + str(data))
            self._shown[rect] = (key, image_id)
            self.sent += 1
        # forget old encodings (kitty: free the image too, unless it's on screen)
        on_screen = {v[1] for v in self._shown.values()}
        while len(self._encoded) > self._cache:
            key, (image_id, _) = next(iter(self._encoded.items()))
            if image_id in on_screen:
                self._encoded.move_to_end(key)
                if all(v[0] in on_screen for v in self._encoded.values()):
                    break
                continue
            self._encoded.pop(key)
            if self.protocol == "kitty" and image_id in self._sent_ids:
                out.append(kitty_delete(image_id, free=True))
                self._sent_ids.discard(image_id)
        return "".join(out)

    def clear(self) -> str:
        """Escapes that take every picture off the screen (and free kitty's copies)."""
        self._shown.clear()
        if self.protocol == "kitty":
            self._encoded.clear()
            self._sent_ids.clear()
            return kitty_delete(free=True)
        return ""
