"""Cell buffers, drawing surfaces and the diffing screen renderer.

* :class:`Buffer` - a grid of cells (grapheme + style). Wide characters take a
  cell plus a continuation cell; overwriting half of a wide character repairs the
  other half so the grid never gets out of step with the terminal.
* :class:`Surface` - a clipped, offset view onto a buffer (cheap: make as many
  as you like per frame).
* :class:`Screen` - double-buffered renderer. Each frame only the cells that
  changed are written, cursor moves are minimised, styles are only re-sent when
  they change, and the whole frame is wrapped in synchronized-output markers so
  the terminal paints it atomically (no tearing or flicker).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from . import ansi
from .color import Style, style as to_style
from .layout import Rect
from .markup import parse as parse_markup
from .width import cluster_width, graphemes, display_width, truncate
from .words import _words

if TYPE_CHECKING:
    from .terminal import Terminal

NONE = Style.NONE  # type: ignore[attr-defined]
CONT = ""  # continuation cell (right half of a wide character)

BORDERS = {
    "light":   "┌┐└┘─│",
    "heavy":   "┏┓┗┛━┃",
    "double":  "╔╗╚╝═║",
    "rounded": "╭╮╰╯─│",
    "ascii":   "++++-|",
    "thick":   "▛▜▙▟▀▌",
    "none":    "      ",
}


class Buffer:
    """A grid of cells (grapheme + style). Wide characters take a cell plus a continuation cell."""
    __slots__ = ("width", "height", "chars", "styles", "cursor", "images")

    def __init__(self, width: int, height: int, style: Style = NONE):
        self.width, self.height = max(0, width), max(0, height)
        self.chars: list[str] = [" "] * (self.width * self.height)
        self.styles: list[Style] = [style] * (self.width * self.height)
        self.cursor: tuple[int, int] | None = None
        self.images: list = []                 # graphics.Placement: pictures shown over their cells

    def clear(self, style: Style = NONE) -> None:
        """Blank every cell (with ``style``) and forget the cursor."""
        n = self.width * self.height
        self.chars = [" "] * n
        self.styles = [style] * n
        self.cursor = None
        self.images = []

    def resize(self, width: int, height: int) -> None:
        """Change size, keeping the overlapping content."""
        old = (self.width, self.height, self.chars, self.styles)
        self.__init__(width, height)  # type: ignore[misc]
        ow, oh, oc, os_ = old
        for y in range(min(oh, self.height)):
            for x in range(min(ow, self.width)):
                self.chars[y * self.width + x] = oc[y * ow + x]
                self.styles[y * self.width + x] = os_[y * ow + x]
        for y in range(self.height):  # never leave a dangling wide half at the new edge
            i = y * self.width
            if self.width and self.chars[i] == CONT:
                self.chars[i] = " "
            if self.width and self.width < ow and self.chars[i + self.width - 1] != CONT \
                    and cluster_width(self.chars[i + self.width - 1] or " ") == 2:
                self.chars[i + self.width - 1] = " "

    def get(self, x: int, y: int) -> tuple[str, Style]:
        """``(text, style)`` of the cell at x, y."""
        i = y * self.width + x
        return self.chars[i], self.styles[i]

    def _set(self, i: int, x: int, ch: str, st: Style) -> None:
        chars = self.chars
        if chars[i] == CONT and x > 0:
            chars[i - 1] = " "
        if x + 1 < self.width and chars[i + 1] == CONT:
            chars[i + 1] = " "
        chars[i] = ch
        if st.bg is None:                       # no background given: keep the one already there
            old = self.styles[i].bg
            if old is not None:
                st = Style(st.fg, old, st.attrs, st.link)
        self.styles[i] = st

    def put(self, x: int, y: int, text: str, style: Style = NONE, clip: Rect | None = None) -> int:
        """Write a single line of text; returns the x after the last cell."""
        if clip is None:
            cx0, cx1, cy0, cy1 = 0, self.width, 0, self.height
        else:
            cx0, cx1 = max(0, clip.x), min(self.width, clip.right)
            cy0, cy1 = max(0, clip.y), min(self.height, clip.bottom)
        if not cy0 <= y < cy1:
            return x + display_width(text)
        row = y * self.width
        last = -1
        for cl in graphemes(text):
            w = cluster_width(cl)
            if w == 0:
                if last >= 0 and ord(cl[0]) >= 0x20:  # combining mark joins previous cell
                    self.chars[last] += cl
                continue
            if x >= cx1:
                break
            if x < cx0:
                if x + w > cx0:  # wide char straddling the left clip edge
                    self._set(row + cx0, cx0, " ", style)
                x += w
                continue
            i = row + x
            if w == 2:
                if x + 1 >= cx1:
                    self._set(i, x, " ", style)
                    return x + 2
                self._set(i, x, cl, style)
                self._set(i + 1, x + 1, CONT, style)
            else:
                self._set(i, x, cl, style)
            last = i
            x += w
        return x

    def fill(self, rect: Rect, ch: str = " ", style: Style = NONE) -> None:
        """Fill a rectangle with ``ch`` in ``style``."""
        r = rect.intersect(Rect(0, 0, self.width, self.height))
        if r.empty:
            return
        if len(ch) == 1 and cluster_width(ch) == 1:
            for y in range(r.y, r.bottom):
                for x in range(r.x, r.right):
                    self._set(y * self.width + x, x, ch, style)
        else:
            for y in range(r.y, r.bottom):
                x = r.x
                while x < r.right:
                    x = self.put(x, y, ch, style, r)

    def recolor(self, rect: Rect, style: Style) -> None:
        """Layer ``style`` over existing cells without touching their text."""
        r = rect.intersect(Rect(0, 0, self.width, self.height))
        for y in range(r.y, r.bottom):
            for x in range(r.x, r.right):
                i = y * self.width + x
                self.styles[i] = self.styles[i] + style

    def lines(self) -> list[str]:
        """Plain-text rows (for tests and snapshots)."""
        out = []
        for y in range(self.height):
            row = self.chars[y * self.width:(y + 1) * self.width]
            out.append("".join(c for c in row if c != CONT).rstrip())
        return out

    def text(self) -> str:
        """The whole buffer as plain text (rows joined with newlines)."""
        return "\n".join(self.lines())


class Surface:
    """A clipped, translated view of a :class:`Buffer`. All coordinates passed
    to drawing methods are relative to the surface."""

    def __init__(self, buffer: Buffer, rect: Rect | None = None, clip: Rect | None = None):
        self.buffer = buffer
        self.rect = rect or Rect(0, 0, buffer.width, buffer.height)
        full = Rect(0, 0, buffer.width, buffer.height)
        self.clip = self.rect.intersect(clip or full).intersect(full)

    # geometry ----------------------------------------------------------------
    @property
    def width(self) -> int:
        """Width of the surface in cells."""
        return self.rect.w

    @property
    def height(self) -> int:
        """Height of the surface in cells."""
        return self.rect.h

    @property
    def bounds(self) -> Rect:
        """``Rect(0, 0, width, height)`` in local coordinates."""
        return Rect(0, 0, self.rect.w, self.rect.h)

    def image(self, x: int, y: int, img, picture=None, key=None, bg=None) -> tuple[int, int]:
        """Draw an :class:`~hearthglyph.term.image.Image` at ``(x, y)`` as half blocks (two pixels
        per cell), and where the terminal can show real pixels, show ``picture`` there instead
        (by default ``img`` itself; or a sharper version, or a function ``(cols, rows, cell_w,
        cell_h) -> Image`` that makes one when it's needed). ``key`` names the picture so it's
        only encoded once. Returns the ``(cols, rows)`` it covers.

        The real picture is shown only while the whole image is on the surface and nothing
        is drawn over it afterwards; otherwise the half blocks are what's seen."""
        from .image import draw_image
        cols, rows = img.width, (img.height + 1) // 2
        draw_image(self, x, y, img, bg=bg)
        ax, ay = self.rect.x + x, self.rect.y + y
        r = Rect(ax, ay, cols, rows)
        if cols and rows and self.clip.intersect(r) == r:
            from .graphics import Placement
            buf = self.buffer
            cells = [(buf.chars[(ay + k) * buf.width + ax:(ay + k) * buf.width + ax + cols],
                      buf.styles[(ay + k) * buf.width + ax:(ay + k) * buf.width + ax + cols]) for k in range(rows)]
            buf.images.append(Placement(ax, ay, cols, rows, picture if picture is not None else img, key, cells))
        return cols, rows

    def sub(self, x: int | Rect, y: int = 0, w: int | None = None, h: int | None = None) -> "Surface":
        """A child surface at a local position (or Rect), clipped to this one."""
        if isinstance(x, Rect):
            x, y, w, h = x.x, x.y, x.w, x.h
        w = self.rect.w - x if w is None else w
        h = self.rect.h - y if h is None else h
        return Surface(self.buffer, Rect(self.rect.x + x, self.rect.y + y, w, h), self.clip)

    def to_abs(self, x: int, y: int) -> tuple[int, int]:
        """Local coordinates to absolute screen coordinates."""
        return self.rect.x + x, self.rect.y + y

    def to_local(self, x: int, y: int) -> tuple[int, int]:
        """Absolute screen coordinates to local ones."""
        return x - self.rect.x, y - self.rect.y

    def hit(self, x: int, y: int) -> bool:
        """Is an absolute screen coordinate (e.g. a mouse event) inside this surface?"""
        return self.clip.contains(x, y)

    # drawing -----------------------------------------------------------------
    def text(self, x: int, y: int, text: str, style: "Style | str | None" = None) -> int:
        """Draw plain text; returns the local x after it. Newlines start new rows. Words with a
        translation in the language in use (:mod:`hearthglyph.term.words`) are drawn translated."""
        if _words:
            text = _words.get(text, text)
        st = to_style(style)
        if "\n" in text:
            for n, line in enumerate(text.split("\n")):
                end = self.text(x, y + n, line, st)
            return end
        ax, ay = self.to_abs(x, y)
        return self.buffer.put(ax, ay, text, st, self.clip) - self.rect.x

    def markup(self, x: int, y: int, text: str, base: "Style | str | None" = None) -> int:
        """Draw ``[style]markup[/]`` text on one row; returns the local x after it."""
        for chunk, st in parse_markup(text, base):
            x = self.text(x, y, chunk, st)
        return x

    def aligned(self, y: int, text: str, style: "Style | str | None" = None, align: str = "center",
                markup: bool = False, x: int = 0, width: int | None = None) -> None:
        """Draw text on row ``y`` aligned left / center / right within ``width``."""
        from .markup import length, strip
        width = self.width - x if width is None else width
        w = length(text) if markup else display_width(text)
        if w > width:
            text = truncate(strip(text) if markup else text, width)
            markup, w = False, display_width(text)
        off = {"left": 0, "center": (width - w) // 2, "right": width - w}[align]
        (self.markup if markup else self.text)(x + off, y, text, style)

    def fill(self, ch: str = " ", style: "Style | str | None" = None, rect: Rect | None = None) -> None:
        """Fill the surface (or ``rect``) with a character and style."""
        r = (rect or self.bounds).move(self.rect.x, self.rect.y).intersect(self.clip)
        self.buffer.fill(r, ch, to_style(style))

    def clear(self, style: "Style | str | None" = None) -> None:
        """Fill with spaces in ``style``."""
        self.fill(" ", style)

    def recolor(self, style: "Style | str", rect: Rect | None = None) -> None:
        """Layer ``style`` over existing cells without changing their text (dimming, highlights)."""
        r = (rect or self.bounds).move(self.rect.x, self.rect.y).intersect(self.clip)
        self.buffer.recolor(r, to_style(style))

    def hline(self, x: int, y: int, w: int, ch: str = "─", style=None) -> None:
        """Draw a horizontal line of ``w`` cells."""
        self.text(x, y, ch * max(0, w), style)

    def vline(self, x: int, y: int, h: int, ch: str = "│", style=None) -> None:
        """Draw a vertical line of ``h`` cells."""
        for i in range(max(0, h)):
            self.text(x, y + i, ch, style)

    def box(self, rect: Rect | None = None, border: str = "rounded", style=None, title: str | None = None,
            title_style=None, align: str = "left", fill: "Style | str | None" = None,
            footer: str | None = None) -> Rect:
        """Draw a border (optionally filled, with markup title/footer). Returns the inner rect."""
        r = rect or self.bounds
        if r.w < 2 or r.h < 2:
            return Rect(r.x, r.y, 0, 0)
        tl, tr, bl, br, hz, vt = BORDERS.get(border, border)
        st = to_style(style)
        if fill is not None:
            self.fill(" ", fill, r)
            st = to_style(fill) + st
        self.text(r.x, r.y, tl + hz * (r.w - 2) + tr, st)
        self.text(r.x, r.bottom - 1, bl + hz * (r.w - 2) + br, st)
        for yy in range(r.y + 1, r.bottom - 1):
            self.text(r.x, yy, vt, st)
            self.text(r.right - 1, yy, vt, st)
        for label, yy in ((title, r.y), (footer, r.bottom - 1)):
            if label and _words:
                label = _words.get(label, label)
            if label:
                from .markup import length
                lw = min(length(label) + 2, r.w - 4)
                lx = {"left": r.x + 2, "center": r.x + (r.w - lw) // 2, "right": r.right - lw - 2}[align]
                sub = self.sub(lx, yy, lw, 1)
                sub.markup(0, 0, " " + label + " ", st + to_style(title_style))
        return r.inset(1)

    def set_cursor(self, x: int, y: int) -> None:
        """Show the hardware cursor at a local position this frame (text input)."""
        ax, ay = self.to_abs(x, y)
        if self.clip.contains(ax, ay):
            self.buffer.cursor = (ax, ay)


class Screen:
    """Double-buffered, diffing renderer bound to a Terminal."""

    def __init__(self, term: "Terminal"):
        self.term = term
        w, h = term.size
        self.front = Buffer(w, h)
        self.back = Buffer(w, h)
        self._full = True
        self.frames = 0
        self.bytes_written = 0
        self.last_cells = 0                    # cells written by the latest frame
        self.last_bytes = 0                    # bytes written by the latest frame
        self.graphics = None                   # a graphics.GraphicsLayer when real pixels can be shown
        protocol = getattr(term, "graphics", None)
        if protocol:
            from .graphics import GraphicsLayer
            self.graphics = GraphicsLayer(protocol, getattr(term, "cell_pixels", (10, 20)))

    @property
    def size(self) -> tuple[int, int]:
        """``(width, height)`` in cells."""
        return self.back.width, self.back.height

    def resize(self, width: int | None = None, height: int | None = None) -> None:
        """Resize both buffers (defaults to the terminal size) and force a full repaint."""
        if width is None or height is None:
            width, height = self.term.size
        self.front = Buffer(width, height)
        self.back = Buffer(width, height)
        self._full = True

    def invalidate(self) -> None:
        """Force the next render to repaint everything (after suspend/resume etc.)."""
        self._full = True

    def _uncovered(self, p) -> bool:
        """True if the cells under placement ``p`` still hold exactly its half blocks."""
        b = self.back
        for k, (chars, styles) in enumerate(p.cells):
            i = (p.y + k) * b.width + p.x
            if b.chars[i:i + p.cols] != chars or b.styles[i:i + p.cols] != styles:
                return False
        return True

    def clear_graphics(self) -> None:
        """Take every real picture off the screen (when the app ends)."""
        if self.graphics is not None:
            data = self.graphics.clear()
            if data:
                self.term.write(data)
                self.term.flush()

    def begin(self, style: "Style | str | None" = None) -> Surface:
        """Start a frame: clear the back buffer and return a surface over it."""
        self.back.clear(to_style(style))
        return Surface(self.back)

    def render(self) -> str:
        """Write the difference between this frame and the last one. Returns what was written."""
        back, front = self.back, self.front
        w, h = back.width, back.height
        depth = self.term.depth
        out = [ansi.SYNC_BEGIN] if self.term.sync else []
        if self._full:
            out.append(ansi.RESET + ansi.CLEAR)
        cur: Style | None = None
        link: str | None = None
        cx = cy = -1
        bc, bs, fc, fs = back.chars, back.styles, front.chars, front.styles
        full = self._full
        written: dict[int, tuple[int, int]] | None = {} if self.graphics is not None else None
        count = 0
        for y in range(h):
            row = y * w
            x = 0
            while x < w:
                i = row + x
                ch = bc[i]
                if ch == CONT:
                    x += 1
                    continue
                st = bs[i]
                wide = x + 1 < w and bc[i + 1] == CONT
                if not full and ch == fc[i] and (st is fs[i] or st == fs[i]) and \
                        (not wide or (fc[i + 1] == CONT and (bs[i + 1] is fs[i + 1] or bs[i + 1] == fs[i + 1]))):
                    x += 1
                    continue
                if full and ch == " " and st.bg is None and not st.attrs:
                    x += 1  # cleared screen already shows a blank here
                    continue
                if cy != y or cx != x:
                    out.append(ansi.move(x, y))
                if st is not cur and st != cur:
                    if st.link != link:
                        out.append(ansi.hyperlink(st.link or ""))
                        link = st.link
                    out.append(st.sgr(depth))
                    cur = st
                out.append(ch)
                count += 1
                if written is not None:
                    lo_hi = written.get(y)
                    written[y] = (x, x + (1 if wide else 0)) if lo_hi is None else (lo_hi[0], x + (1 if wide else 0))
                x += 2 if wide else 1
                # After any non-ASCII glyph, don't trust the terminal's idea of its
                # width: re-anchor the cursor explicitly before the next write.
                cx, cy = (x, y) if ch.isascii() else (-1, -1)
        if link:
            out.append(ansi.hyperlink(""))
        out.append(ansi.RESET)
        if self.graphics is not None:
            shown = [p for p in back.images if self._uncovered(p)]
            pics = self.graphics.frame(shown, written or {}, full, (w, h))
            if pics:
                out.append(pics)
        if back.cursor is not None:
            out.append(ansi.move(*back.cursor) + ansi.CURSOR_SHOW)
        elif front.cursor is not None or self._full:
            out.append(ansi.CURSOR_HIDE)
        if self.term.sync:
            out.append(ansi.SYNC_END)
        data = "".join(out)
        self.term.write(data)
        self.term.flush()
        self.bytes_written += len(data)
        self.frames += 1
        self.last_cells, self.last_bytes = count, len(data)
        self.front, self.back = back, front
        self._full = False
        return data
