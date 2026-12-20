"""Export screens as SVG or HTML - for docs, bug reports and visual tests.

    from hearthglyph.term.export import to_svg
    svg = to_svg(app.screen.front, title="my app")          # or app.screenshot()
    Path("shot.svg").write_text(svg)

Block elements (``█ ▀ ▄ ▌ ▐ ▁ ▔ ▏ ▕`` and the eighth blocks used by gauges and
sparklines) are drawn as exact rectangles, so card edges, bars and charts stay
crisp at any zoom instead of depending on the viewer's font.
"""
from __future__ import annotations

from html import escape

from ..errors import HearthValueError
from .buffer import CONT, Buffer
from .color import BOLD, DIM, ITALIC, REVERSE, STRIKE, UNDERLINE, Color, Style
from .theme import current as current_theme

# block element -> list of (x0, y0, x1, y1) fractions of the cell
_BLOCKS: dict[str, list[tuple[float, float, float, float]]] = {
    "█": [(0, 0, 1, 1)], "▀": [(0, 0, 1, .5)], "▄": [(0, .5, 1, 1)], "▌": [(0, 0, .5, 1)], "▐": [(.5, 0, 1, 1)],
    "▔": [(0, 0, 1, .125)], "▁": [(0, .875, 1, 1)], "▏": [(0, 0, .125, 1)], "▕": [(.875, 0, 1, 1)],
    "▖": [(0, .5, .5, 1)], "▗": [(.5, .5, 1, 1)], "▘": [(0, 0, .5, .5)], "▝": [(.5, 0, 1, .5)],
    "▚": [(0, 0, .5, .5), (.5, .5, 1, 1)], "▞": [(.5, 0, 1, .5), (0, .5, .5, 1)],
}
for _i, _ch in enumerate("▏▎▍▌▋▊▉", start=1):
    _BLOCKS[_ch] = [(0, 0, _i / 8, 1)]
for _i, _ch in enumerate("▁▂▃▄▅▆▇", start=1):
    _BLOCKS[_ch] = [(0, 1 - _i / 8, 1, 1)]


def _cells(mask: int, columns: int, rows: int) -> list[tuple[float, float, float, float]]:
    """The rectangles of a block character's pixels, each row's neighbours joined."""
    out = []
    for r in range(rows):
        c = 0
        while c < columns:
            if mask >> (r * columns + c) & 1:
                start = c
                while c < columns and mask >> (r * columns + c) & 1:
                    c += 1
                out.append((start / columns, r / rows, c / columns, (r + 1) / rows))
            else:
                c += 1
    return out


def _add_pixel_blocks() -> None:
    from .pixels import MODES, block_char
    for mode in ("quadrant", "sextant", "octant"):
        cols, rows = MODES[mode]
        for mask in range(1, 1 << (cols * rows)):
            _BLOCKS.setdefault(block_char(mode, mask), _cells(mask, cols, rows))


_add_pixel_blocks()

# box drawing -> arms (up, right, down, left) with weight 1 light, 2 heavy, 3 double
_L, _H, _D = 1, 2, 3
_BOX: dict[str, tuple[int, int, int, int]] = {
    "─": (0, _L, 0, _L), "│": (_L, 0, _L, 0), "┌": (0, _L, _L, 0), "┐": (0, 0, _L, _L), "└": (_L, _L, 0, 0),
    "┘": (_L, 0, 0, _L), "├": (_L, _L, _L, 0), "┤": (_L, 0, _L, _L), "┬": (0, _L, _L, _L), "┴": (_L, _L, 0, _L),
    "┼": (_L, _L, _L, _L), "━": (0, _H, 0, _H), "┃": (_H, 0, _H, 0), "┏": (0, _H, _H, 0), "┓": (0, 0, _H, _H),
    "┗": (_H, _H, 0, 0), "┛": (_H, 0, 0, _H), "┣": (_H, _H, _H, 0), "┫": (_H, 0, _H, _H), "┳": (0, _H, _H, _H),
    "┻": (_H, _H, 0, _H), "╋": (_H, _H, _H, _H), "═": (0, _D, 0, _D), "║": (_D, 0, _D, 0), "╔": (0, _D, _D, 0),
    "╗": (0, 0, _D, _D), "╚": (_D, _D, 0, 0), "╝": (_D, 0, 0, _D), "╠": (_D, _D, _D, 0), "╣": (_D, 0, _D, _D),
    "╦": (0, _D, _D, _D), "╩": (_D, _D, 0, _D), "╬": (_D, _D, _D, _D), "╴": (0, 0, 0, _L), "╶": (0, _L, 0, 0),
    "╵": (_L, 0, 0, 0), "╷": (0, 0, _L, 0),
}
_ROUND = {"╭": ("r", "d"), "╮": ("l", "d"), "╰": ("u", "r"), "╯": ("u", "l")}
_DASHED = {"┄": "h", "┈": "h", "╌": "h", "┅": "h", "┆": "v", "┊": "v", "╎": "v", "┇": "v"}


def _box_paths(ch: str, x: float, y: float, cw: float, lh: float, fg: str, sw: float) -> list[str]:
    """Vector strokes for a box-drawing character in the cell at x, y."""
    cx, cy = x + cw / 2, y + lh / 2
    ends = {"u": (cx, y), "r": (x + cw, cy), "d": (cx, y + lh), "l": (x, cy)}
    out = []
    if ch in _ROUND:
        a, b = _ROUND[ch]
        (ax, ay), (bx, by) = ends[a], ends[b]
        out.append(f'<path d="M{ax:.1f} {ay:.1f} Q{cx:.1f} {cy:.1f} {bx:.1f} {by:.1f}" fill="none" '
                   f'stroke="{fg}" stroke-width="{sw:.2f}"/>')
        return out
    if ch in _DASHED:
        if _DASHED[ch] == "h":
            d = f"M{x:.1f} {cy:.1f} H{x + cw:.1f}"
            dash = cw / 4
        else:
            d = f"M{cx:.1f} {y:.1f} V{y + lh:.1f}"
            dash = lh / 6
        out.append(f'<path d="{d}" stroke="{fg}" stroke-width="{sw:.2f}" stroke-dasharray="{dash:.1f} {dash:.1f}"/>')
        return out
    for arm, weight in zip("urdl", _BOX[ch]):
        if not weight:
            continue
        ex, ey = ends[arm]
        if weight == _D:
            off = sw * 1.3
            for k in (-off, off):
                if arm in "ud":
                    out.append(f'<path d="M{cx + k:.1f} {cy:.1f} V{ey:.1f}" stroke="{fg}" stroke-width="{sw * 0.8:.2f}"/>')
                else:
                    out.append(f'<path d="M{cx:.1f} {cy + k:.1f} H{ex:.1f}" stroke="{fg}" stroke-width="{sw * 0.8:.2f}"/>')
        else:
            w = sw * (2 if weight == _H else 1)
            # extend half a stroke past the centre so corners join cleanly
            sx = cx - (w / 2 if arm == "r" else -w / 2 if arm == "l" else 0)
            sy = cy - (w / 2 if arm == "d" else -w / 2 if arm == "u" else 0)
            out.append(f'<path d="M{sx:.1f} {sy:.1f} L{ex:.1f} {ey:.1f}" stroke="{fg}" stroke-width="{w:.2f}"/>')
    return out


FONT = "ui-monospace, 'SF Mono', Menlo, 'Cascadia Mono', 'DejaVu Sans Mono', Consolas, monospace"


def _hex(c: Color | None, fallback: str) -> str:
    rgb = c.rgb() if c is not None else None
    if rgb is None:
        return fallback
    return "#%02x%02x%02x" % rgb


def _mix(a: str, b: str, t: float) -> str:
    ar, ag, ab = (int(a[i:i + 2], 16) for i in (1, 3, 5))
    br, bg, bb = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (round(ar + (br - ar) * t), round(ag + (bg - ag) * t), round(ab + (bb - ab) * t))


def _alike(a: str, b: str, near: int = 12) -> bool:
    """Two #rrggbb colours too close to tell apart (dim text over a see-through panel), so a
    run of text isn't split between them."""
    if a == b:
        return True
    try:
        return all(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) <= near for i in (1, 3, 5))
    except (ValueError, IndexError):
        return False


def _colors(st: Style, fg0: str, bg0: str) -> tuple[str, str | None]:
    fg = _hex(st.fg, fg0)
    bg = _hex(st.bg, bg0) if st.bg is not None else None
    if st.attrs & REVERSE:
        fg, bg = (bg or bg0), fg
    if st.attrs & DIM:
        fg = _mix(fg, bg or bg0, 0.45)
    return fg, bg


def to_svg(buffer: Buffer, *, title: str | None = None, font_size: float = 14.0, chrome: bool = True,
           padding: int = 14) -> str:
    """Render a Buffer as a standalone SVG image (optionally in a window frame)."""
    if font_size <= 0:
        raise HearthValueError("font_size must be positive")
    th = current_theme()
    fg0 = _hex(th.text.fg, "#e8e0d4")
    bg0 = _hex(th.base.bg, "#15110f")
    cw, lh = font_size * 0.6, font_size * 1.3
    top = 30 if chrome else 0
    W = buffer.width * cw + 2 * padding
    H = buffer.height * lh + 2 * padding + top
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" '
           f'viewBox="0 0 {W:.1f} {H:.1f}" font-family="{escape(FONT)}" font-size="{font_size}">']
    out.append(f'<rect width="100%" height="100%" rx="{10 if chrome else 0}" fill="{bg0}"/>')
    if chrome:
        out.append(f'<rect width="100%" height="{top}" rx="10" fill="{_mix(bg0, "#ffffff", 0.06)}"/>')
        out.append(f'<rect y="{top - 10}" width="100%" height="10" fill="{_mix(bg0, "#ffffff", 0.06)}"/>')
        for i, col in enumerate(("#ff5f57", "#febc2e", "#28c840")):
            out.append(f'<circle cx="{18 + i * 20}" cy="{top / 2}" r="6" fill="{col}"/>')
        if title:
            out.append(f'<text x="{W / 2:.1f}" y="{top / 2 + 4.5:.1f}" text-anchor="middle" '
                       f'fill="{_mix(fg0, bg0, 0.4)}" font-size="{font_size * 0.9:.1f}">{escape(title)}</text>')
    ox, oy = padding, padding + top
    rects: list[str] = []
    texts: list[str] = []
    for y in range(buffer.height):
        ty = oy + y * lh
        cells: list[tuple[int, str, str, str | None, int, int]] = []  # x, ch, fg, bg, attrs, width
        x = 0
        while x < buffer.width:
            ch, st = buffer.get(x, y)
            if ch == CONT:
                x += 1
                continue
            wide = x + 1 < buffer.width and buffer.get(x + 1, y)[0] == CONT
            fg, bg = _colors(st, fg0, bg0)
            cells.append((x, ch, fg, bg, st.attrs, 2 if wide else 1))
            x += 2 if wide else 1
        # backgrounds: merge runs of the same colour
        run_start, run_bg, run_end = None, None, 0
        for cx, ch, fg, bg, attrs, w in cells + [(buffer.width, "", "", None, 0, 0)]:
            bgv = bg if bg not in (None, bg0) else None
            if bgv != run_bg or (run_start is not None and cx != run_end):
                if run_bg is not None:
                    rects.append(f'<rect x="{ox + run_start * cw:.1f}" y="{ty:.1f}" '
                                 f'width="{(run_end - run_start) * cw + 0.4:.1f}" height="{lh + 0.4:.1f}" fill="{run_bg}"/>')
                run_start, run_bg = cx, bgv
            run_end = cx + w
        # foregrounds: block elements as rects, text merged into same-style ASCII runs
        i = 0
        while i < len(cells):
            cx, ch, fg, bg, attrs, w = cells[i]
            px = ox + cx * cw
            if ch in _BLOCKS:
                shape = _BLOCKS[ch]
                n, j = 1, i + 1
                if len(shape) == 1 and shape[0][0] == 0 and shape[0][2] == 1:  # full-width: merge the run
                    while j < len(cells) and cells[j][1] == ch and cells[j][2] == fg and cells[j][0] == cx + n:
                        n += 1
                        j += 1
                for x0, y0, x1, y1 in shape:
                    width = (x1 - x0) * cw + (n - 1) * cw
                    rects.append(f'<rect x="{px + x0 * cw:.1f}" y="{ty + y0 * lh:.1f}" '
                                 f'width="{width + 0.3:.1f}" height="{(y1 - y0) * lh + 0.3:.1f}" fill="{fg}"/>')
                i = j
                continue
            if ch in _BOX or ch in _ROUND or ch in _DASHED:
                rects.extend(_box_paths(ch, px, ty, cw, lh, fg, font_size / 12))
                i += 1
                continue
            if not ch.strip():
                i += 1
                continue
            text, n, j = ch, w, i + 1
            if ch.isascii():
                while j < len(cells):
                    nx, nch, nfg, _nbg, nattrs, nw = cells[j]
                    if nch in _BLOCKS or not nch.isascii() or nx != cx + n:
                        break
                    if not nch.strip() and j + 1 < len(cells) and not cells[j + 1][1].strip():
                        break  # never put runs of spaces in text: some renderers collapse them
                    if nch.strip() and (not _alike(nfg, fg) or nattrs != attrs):
                        break
                    text += nch
                    n += nw
                    j += 1
                text = text.rstrip()
                n = len(text)
            attr = [f'x="{px:.1f}"', f'y="{ty + lh * 0.78:.1f}"', f'fill="{fg}"']
            if attrs & BOLD:
                attr.append('font-weight="bold"')
            if attrs & ITALIC:
                attr.append('font-style="italic"')
            deco = [d for bit, d in ((UNDERLINE, "underline"), (STRIKE, "line-through")) if attrs & bit]
            if deco:
                attr.append(f'text-decoration="{" ".join(deco)}"')
            if ch.isascii():
                attr.append(f'textLength="{n * cw:.1f}" lengthAdjust="spacingAndGlyphs"')
            texts.append(f'<text {" ".join(attr)}>{escape(text)}</text>')
            i = j
    out.extend(rects)
    out.append('<g xml:space="preserve" style="white-space:pre">')
    out.extend(texts)
    out.append("</g></svg>")
    return "\n".join(out) + "\n"


def to_html(buffer: Buffer, *, title: str = "hearthglyph") -> str:
    """Render a Buffer as a standalone HTML page (a ``<pre>`` with coloured spans)."""
    th = current_theme()
    fg0 = _hex(th.text.fg, "#e8e0d4")
    bg0 = _hex(th.base.bg, "#15110f")
    rows = []
    for y in range(buffer.height):
        runs: list[list[str]] = []          # [css, text]
        for x in range(buffer.width):
            ch, st = buffer.get(x, y)
            if ch == CONT:
                continue
            fg, bg = _colors(st, fg0, bg0)
            css = [] if fg == fg0 else [f"color:{fg}"]
            if bg and bg != bg0:
                css.append(f"background:{bg}")
            if st.attrs & BOLD:
                css.append("font-weight:bold")
            if st.attrs & ITALIC:
                css.append("font-style:italic")
            if st.attrs & UNDERLINE:
                css.append("text-decoration:underline")
            key = ";".join(css)
            if runs and runs[-1][0] == key:
                runs[-1][1] += ch
            else:
                runs.append([key, ch])
        rows.append("".join(f'<span style="{k}">{escape(t)}</span>' if k else escape(t) for k, t in runs).rstrip())
    body = "\n".join(rows)
    return (f"<!doctype html><meta charset='utf-8'><title>{escape(title)}</title>"
            f"<body style='margin:0;background:{bg0}'><pre style='margin:16px;font:14px/1.3 {FONT};"
            f"color:{fg0}'>{body}</pre></body>\n")


__all__ = ["to_svg", "to_html"]
