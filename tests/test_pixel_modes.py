"""PixelCanvas modes (half, quadrant, sextant, octant, braille) and its drawing tools."""
import pytest

from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, PixelCanvas, Scene, pixel_mode, pixel_modes
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.color import Color
from hearthglyph.term.image import Image
from hearthglyph.term.pixels import ASPECT, MODES, block_char, two_colours


def drawn(canvas, mode=None, bg=None):
    cols, rows = canvas.cells if mode is None else PixelCanvas(canvas.width, canvas.height, mode=mode).cells
    buf = Buffer(cols, rows)
    canvas.draw(Surface(buf), bg=bg, mode=mode)
    return buf


def text(buf):
    return ["".join(buf.get(x, y)[0] for x in range(buf.width)) for y in range(buf.height)]


def dots(c):
    return ["".join("#" if c.get(x, y) else "." for x in range(c.width)) for y in range(c.height)]


# --------------------------------------------------------------------- characters
def test_every_pattern_has_its_own_character():
    for mode, (w, h) in MODES.items():
        n = 1 << (w * h)
        chars = [block_char(mode, m) for m in range(n)]
        assert len(set(chars)) == n, mode
    assert block_char("half", 1) == "▀" and block_char("half", 2) == "▄" and block_char("half", 3) == "█"
    assert [block_char("quadrant", m) for m in (1, 2, 4, 8, 6, 15)] == ["▘", "▝", "▖", "▗", "▞", "█"]
    # Unicode's own numbering: sextant 1 is U+1FB00, sextant 23456 is U+1FB3B
    assert block_char("sextant", 1) == "\U0001FB00" and block_char("sextant", 0b111110) == "\U0001FB3B"
    assert block_char("sextant", 0b010101) == "▌" and block_char("sextant", 0b101010) == "▐"
    # octant 3 is U+1CD00, octant 2345678 is U+1CDE5; the rest are older characters
    assert block_char("octant", 0b100) == "\U0001CD00" and block_char("octant", 0b11111110) == "\U0001CDE5"
    assert block_char("octant", 0b11000000) == "▂" and block_char("octant", 0b00000011) == "\U0001FB82"
    assert block_char("octant", 0b00000101) == "▘" and block_char("octant", 1) == "\U0001CEA8"
    assert block_char("braille", 0) == "\u2800" and block_char("braille", 255) == "⣿"
    assert block_char("braille", 0b01) == "⠁" and block_char("braille", 0b10) == "⠈"   # top left, top right
    with pytest.raises(HearthValueError):
        block_char("hex", 1)


def test_octants_are_one_cell_wide_on_every_python():
    from hearthglyph.term.width import display_width
    assert display_width("".join(block_char("octant", m) for m in range(256))) == 256
    assert display_width("".join(block_char("sextant", m) for m in range(64))) == 64


def test_the_svg_and_gif_painters_draw_them_as_shapes():
    from hearthglyph.term.export import _BLOCKS
    assert _BLOCKS[block_char("octant", 0b100)] == [(0.0, 0.25, 0.5, 0.5)]
    assert _BLOCKS[block_char("sextant", 0b110000)] == [(0.0, 2 / 3, 1.0, 1.0)]
    assert _BLOCKS["▙"] == [(0.0, 0.0, 0.5, 0.5), (0.0, 0.5, 1.0, 1.0)]


# --------------------------------------------------------------------- colours
def test_two_colours_per_cell():
    a, b, c = "#ff0000", "#0000ff", "#ee1111"
    assert two_colours([a, b, b, a]) == (0b1001, a, b)
    assert two_colours([a, a, a, a]) == (0b1111, a, None)
    assert two_colours([None, a, None, b]) == (0b1010, a, None)            # one colour on the terminal's
    assert two_colours([None, a, None, b], bg=b) == (0b0010, a, b)         # with a background
    mask, fg, back = two_colours([a, c, b, b, a, c])                       # three colours: the reds go together
    assert mask == 0b110011 and back == b and fg not in (a, b, c) and fg.startswith("#f")
    assert two_colours([None, None]) == (0, None, None)


def test_the_larger_share_of_a_cell_is_its_background():
    # a mostly-brass cell is a small dark glyph on brass, so a terminal that doesn't fill the
    # whole cell with block characters leaves no dark seam through the brass
    brass, dark = "#e8c060", "#1c140c"
    for mode, n in (("quadrant", 4), ("sextant", 6), ("octant", 8), ("braille", 8)):
        c = PixelCanvas(2, n // 2, fill=brass, mode=mode)
        c.set(0, 0, dark)
        ch, st = drawn(c, mode).get(0, 0)
        assert st.bg == Color.parse(brass) and st.fg == Color.parse(dark), mode
        assert ch == {"quadrant": "▘", "braille": "⠁"}.get(mode, ch)
    c = PixelCanvas(2, 2, fill=dark, mode="half")                             # half blocks: no majority
    c.set(0, 0, brass)
    assert drawn(c, "half").get(0, 0)[0] == "▀"


def test_drawing_in_each_mode():
    c = PixelCanvas(4, 4)
    c.set(0, 0, "#ff0000")
    assert text(drawn(c, "quadrant")) == ["▘ ", "  "]
    assert text(drawn(c, "octant")) == ["\U0001CEA8 "]
    assert text(drawn(c, "braille")) == ["⠁ "]
    c.fill("#ffffff")
    buf = drawn(c, "sextant")
    assert buf.width == 2 and buf.height == 2
    ch, st = buf.get(0, 0)
    assert ch == " " and st.bg is not None                                    # one colour: a coloured space
    c.mode = "quadrant"
    assert c.cells == (2, 2) and c.aspect == 2.0
    c.fill("#000000", 0, 0, 1, 4)                                             # left column black
    assert text(drawn(c)) == ["▌▐"[0] + " ", "▌ "]
    with pytest.raises(HearthValueError):
        c.mode = "tiny"
    with pytest.raises(HearthValueError):
        PixelCanvas.for_cells(2, 2, "tiny")
    empty = PixelCanvas.for_cells(-3, 2, "octant")                            # too small a window: nothing
    assert empty.width == 0 and empty.cells == (0, 2) and text(drawn(empty)) == ["", ""]


def test_for_cells_and_a_scene():
    for mode, (w, h) in MODES.items():
        c = PixelCanvas.for_cells(10, 3, mode, fill="#102030")
        assert (c.width, c.height, c.cells, c.mode) == (10 * w, 3 * h, (10, 3), mode)
        assert c.aspect == ASPECT[mode]

    class Night(Scene):
        def draw(self, s):
            c = PixelCanvas.for_cells(s.width, s.height, "octant", fill="#14202e")
            c.circle(c.width / 2, c.height / 2, 10, "#ffcf5a", fill=True)
            c.draw(s)
    app = App(Night(), headless=(30, 8))
    shot = app.step()
    assert any("\U0001CD00" <= ch <= "\U0001CDE5" for ch in shot)          # octants where the edge is


# --------------------------------------------------------------------- shapes
def test_lines_rects_and_ellipses():
    c = PixelCanvas(9, 5)
    c.line(0, 0, 8, 4, "#fff")
    assert c.get(0, 0) and c.get(8, 4) and sum(1 for v in c.px if v) == 9
    c.clear()
    c.line(1, 2, 7, 2, "#fff", width=3)
    assert dots(c)[1:4] == ["#########"] * 3                                  # a square brush, past the ends too
    c.clear()
    c.rect(1, 1, 7, 3, "#fff")
    assert dots(c) == [".........", ".#######.", ".#.....#.", ".#######.", "........."]
    c.rect(0, 0, 9, 5, "#f00", fill=True)
    assert all(v == "#f00" for v in c.px)
    c = PixelCanvas(11, 11)
    c.circle(5, 5, 4, "#fff", fill=True)
    rows = dots(c)
    assert rows == [r[::-1] for r in rows] and rows == rows[::-1]                  # symmetric
    assert rows[5] == ".#########." and rows[0] == "..........."
    c.clear()
    c.circle(5, 5, 4, "#fff")
    assert dots(c)[5] == ".#.......#." and c.get(5, 5) is None
    q = PixelCanvas(11, 11, mode="quadrant")                                        # tall pixels: half as many rows
    q.circle(5, 5, 4, "#fff", fill=True)
    assert sum(1 for r in dots(q) if "#" in r) == 5


def test_polygons_floods_and_lines():
    c = PixelCanvas(10, 10)
    c.polygon([(1, 1), (8, 1), (8, 8), (1, 8)], "#fff")
    assert sum(1 for v in c.px if v) == 64
    c.clear()
    c.polygon([(1, 1), (8, 1), (8, 8)], "#fff", fill=False)
    assert c.get(1, 1) and c.get(8, 8) and c.get(7, 2) is None
    c.clear()
    c.rect(2, 2, 6, 6, "#fff")
    assert c.flood(4, 4, "#f00") == 16 and c.get(4, 4) == "#f00" and c.get(1, 1) is None
    assert c.flood(0, 0, "#00f") == 100 - 36 and c.flood(0, 0, "#00f") == 0 and c.flood(-1, 0, "#000") == 0
    c.clear()
    c.lines([(0, 0), (9, 0), (9, 9)], "#fff", closed=True)
    assert c.get(5, 0) and c.get(9, 5) and c.get(5, 5)


def test_sprites_images_and_canvases():
    c = PixelCanvas(8, 4)
    c.blit(0, 0, ["R.", "RR"], {"R": "#f00"}, scale=2)
    assert dots(c) == ["##......", "##......", "####....", "####...."]
    c.clear()
    c.blit(0, 0, ["R..", "RRR"], {"R": "#f00"}, flip=True)
    assert dots(c)[:2] == ["..#.....", "###....."]
    c.clear()
    c.blit(0, 0, ["R"], {"R": "#f00"}, tint=lambda col: "#00f")
    assert c.get(0, 0) == "#00f"
    with pytest.raises(HearthValueError):
        c.blit(0, 0, ["X"], {"R": "#f00"})
    img = Image.from_sprite(["AB", ".A"], {"A": "#102030", "B": "#ffffff"})
    c.clear()
    c.image(img, 6, 2)
    assert c.get(6, 2) == "#102030" and c.get(7, 2) == "#ffffff" and c.get(6, 3) is None and c.get(7, 3)
    other = PixelCanvas(2, 2)
    other.set(1, 1, "#0f0")
    c.canvas(other, -1, -1)
    assert c.get(0, 0) == "#0f0" and sum(1 for v in c.px if v) == 4


def test_pixel_mode_follows_the_terminal():
    assert pixel_mode({}) == "quadrant"
    assert pixel_mode({"TERM_PROGRAM": "Apple_Terminal"}) == "quadrant"
    assert pixel_mode({"TERM_PROGRAM": "ghostty"}) == "octant"
    assert pixel_mode({"TERM": "xterm-kitty"}) == "octant"
    assert pixel_mode({"TERM_PROGRAM": "WezTerm"}) == "octant"
    assert pixel_mode({"WT_SESSION": "1"}) == "sextant"
    assert pixel_mode({"HEARTHGLYPH_PIXELS": "Half", "TERM_PROGRAM": "ghostty"}) == "half"
    assert pixel_mode({"HEARTHGLYPH_PIXELS": "nonsense"}) == "quadrant"


def test_pixel_modes_leave_out_octants_where_fonts_lack_them():
    every = ("half", "quadrant", "sextant", "octant")
    assert pixel_modes({"TERM_PROGRAM": "Apple_Terminal"}) == every[:3]          # boxes with ? marks there
    assert pixel_modes({}) == pixel_modes({"WT_SESSION": "1"}) == every[:3]
    assert pixel_modes({"TERM_PROGRAM": "ghostty"}) == every
    assert pixel_modes({"TERM_PROGRAM": "Apple_Terminal", "HEARTHGLYPH_PIXELS": "octant"}) == every
    from hearthglyph.bench.iso_ui import IsoScene
    from hearthglyph.bench.retro_ui import RetroScene
    for scene in (IsoScene, RetroScene):
        assert scene(mode="octant").modes[-1] == "octant"                      # asked for, so kept


def test_the_showcase_shows_each_mode():
    from hearthglyph.games.showcase import ShowcaseScene
    app = App(ShowcaseScene(), headless=(110, 32))
    app.step()
    app.feed("alt+6")
    shot = app.step(frames=2)
    assert all(m in shot for m in ("quadrant", "sextant", "octant", "braille")) and "PixelCanvas mode" in shot


def test_canvases_are_clipped_and_leave_the_rest_alone():
    from hearthglyph.term.buffer import Buffer, Rect, Surface
    whole = PixelCanvas(9, 7, mode="quadrant")                       # part cells at the right and bottom
    for y in range(7):
        for x in range(9):
            if (x * 5 + y * 3) % 4:
                whole.set(x, y, ("#ff0000", "#00ff00", "#0000ff")[(x + y) % 3])
    big = Buffer(5, 4)
    whole.draw(Surface(big, Rect(0, 0, 5, 4)))
    for x, y in ((-2, -1), (3, 2), (0, 0), (-9, 0), (9, 9)):
        small = Buffer(6, 5)
        whole.draw(Surface(small, Rect(0, 0, 6, 5)).sub(1, 1, 4, 3), x, y)
        for cy in range(5):
            for cx in range(6):
                fx, fy = cx - 1 - x, cy - 1 - y
                inside = 1 <= cx < 5 and 1 <= cy < 4 and 0 <= fx < 5 and 0 <= fy < 4
                assert small.get(cx, cy) == (big.get(fx, fy) if inside else Buffer(1, 1).get(0, 0))
