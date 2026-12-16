"""Real pixels: protocol detection, the escapes for kitty, iTerm2 and sixel, the screen showing
and hiding pictures frame by frame, and dithering for 256- and 16-colour terminals."""
from __future__ import annotations

import base64
import io
import re

import pytest

from hearthglyph.term.buffer import Screen
from hearthglyph.term.color import BASIC, EXTENDED, TRUECOLOR, index_to_rgb, rgb_to_16, rgb_to_256
from hearthglyph.term.graphics import (GraphicsLayer, cell_pixels, detect_graphics, iterm_image, kitty_delete,
                                       kitty_place, kitty_transmit, sixel)
from hearthglyph.term.image import Image, dither, read_png
from hearthglyph.term.terminal import Terminal


@pytest.mark.parametrize("env, want", [
    ({"KITTY_WINDOW_ID": "1", "TERM": "xterm-kitty"}, "kitty"),
    ({"TERM_PROGRAM": "ghostty"}, "kitty"),
    ({"KONSOLE_VERSION": "230800"}, "kitty"),
    ({"TERM_PROGRAM": "iTerm.app"}, "iterm"),
    ({"TERM_PROGRAM": "WezTerm"}, "iterm"),
    ({"LC_TERMINAL": "iTerm2", "TERM": "xterm-256color"}, "iterm"),
    ({"TERM": "foot"}, "sixel"),
    ({"TERM": "mlterm"}, "sixel"),
    ({"TERM_PROGRAM": "Apple_Terminal"}, None),
    ({"TERM": "xterm-256color"}, None),
    ({"TERM_PROGRAM": "iTerm.app", "TMUX": "/tmp/tmux"}, None),          # not through tmux…
    ({"TERM_PROGRAM": "iTerm.app", "TMUX": "x", "HEARTHGLYPH_GRAPHICS": "iterm"}, "iterm"),  # …unless asked
    ({"KITTY_WINDOW_ID": "1", "HEARTHGLYPH_GRAPHICS": "off"}, None),
    ({"HEARTHGLYPH_GRAPHICS": "sixel"}, "sixel"),
])
def test_which_protocol(env, want):
    assert detect_graphics(env) == want


def test_not_on_a_pipe_and_the_cell_size():
    assert detect_graphics({"TERM_PROGRAM": "iTerm.app"}, is_tty=False) is None
    assert Terminal(stream=io.StringIO(), size=(40, 10)).graphics is None
    assert cell_pixels(env={"HEARTHGLYPH_CELL": "9x18"}) == (9, 18)
    assert cell_pixels(env={"HEARTHGLYPH_CELL": "nonsense"}) == (10, 20)
    assert cell_pixels(env={}) == (10, 20)


def _png():
    return Image.from_rows([[(x * 30, y * 30, 90, 255) for x in range(7)] for y in range(5)])


def test_kitty_escapes():
    png = b"\x89PNG" + bytes(range(256)) * 30
    t = kitty_transmit(7, png, chunk=4096)
    parts = re.findall(r"\x1b_G([^;]*);([^\x1b]*)\x1b\\", t)
    assert parts[0][0] == "a=t,f=100,i=7,q=2,m=1" and parts[-1][0] == "m=0"
    assert all(len(p[1]) <= 4096 for p in parts)
    assert base64.b64decode("".join(p[1] for p in parts)) == png
    assert kitty_place(7, 2, 3, 4, 10, 5) == "\x1b[5;4H\x1b_Ga=p,i=7,p=2,c=10,r=5,C=1,q=2\x1b\\"
    assert kitty_delete(7, 2) == "\x1b_Ga=d,d=i,i=7,p=2,q=2\x1b\\"
    assert kitty_delete(7, free=True) == "\x1b_Ga=d,d=I,i=7,q=2\x1b\\"
    assert kitty_delete(free=True) == "\x1b_Ga=d,d=A,q=2\x1b\\"


def test_iterm_escape():
    png = b"\x89PNGdata"
    s = iterm_image(png, 1, 2, 8, 3)
    assert s.startswith("\x1b[3;2H\x1b]1337;File=inline=1;size=8;width=8;height=3;preserveAspectRatio=0;")
    assert s.endswith("\x07") and base64.b64decode(s.split(":", 1)[1][:-1]) == png


def _unsixel(data: str) -> dict[tuple[int, int], tuple[int, int, int]]:
    """Just enough of a sixel decoder to check what was drawn: {(x, y): (r, g, b)}."""
    body = data[data.index("q") + 1:data.rindex("\x1b\\")]
    body = re.sub(r'^"[\d;]*', "", body)
    colours, pixels = {}, {}
    cur = x = band = 0
    i = 0
    while i < len(body):
        c = body[i]
        if c == "#":
            m = re.match(r"#(\d+)(;2;(\d+);(\d+);(\d+))?", body[i:])
            n = int(m.group(1))
            if m.group(2):
                colours[n] = tuple(round(int(m.group(k)) * 255 / 100) for k in (3, 4, 5))
            cur = n
            i += len(m.group(0))
            continue
        if c == "$":
            x = 0
        elif c == "-":
            x, band = 0, band + 1
        elif c == "!":
            m = re.match(r"!(\d+)(.)", body[i:])
            run, ch = int(m.group(1)), m.group(2)
            for _ in range(run):
                bits = ord(ch) - 63
                for k in range(6):
                    if bits >> k & 1:
                        pixels[(x, band * 6 + k)] = colours[cur]
                x += 1
            i += len(m.group(0))
            continue
        elif "?" <= c <= "~":
            bits = ord(c) - 63
            for k in range(6):
                if bits >> k & 1:
                    pixels[(x, band * 6 + k)] = colours[cur]
            x += 1
        i += 1
    return pixels


def test_sixel_draws_every_pixel_and_skips_clear_ones():
    img = Image.from_rows([[(255, 0, 0, 255) if (x + y) % 3 else (0, 0, 255, 255) for x in range(13)]
                           for y in range(9)])
    img.set(4, 4, (0, 0, 0, 0))
    got = _unsixel(sixel(img))
    assert (4, 4) not in got and len(got) == 13 * 9 - 1
    for (x, y), c in got.items():
        want = img.get(x, y)[:3]
        assert all(abs(a - b) <= 3 for a, b in zip(c, want))
    wide = Image.new(40, 2, "#00ff00")
    assert "!40" in sixel(wide)                            # runs are compressed


def _screen(protocol, size=(40, 12)):
    out = io.StringIO()
    t = Terminal(stream=out, size=size)
    t.graphics = protocol
    return Screen(t)


def _frame(sc, img, at=(2, 1), cover=False, key=None):
    s = sc.begin()
    if img is not None:
        s.image(at[0], at[1], img, key=key)
    if cover:
        s.text(at[0] + 1, at[1] + 1, "a dialog")
    return sc.render()


def test_kitty_sends_once_places_hides_and_brings_back():
    sc = _screen("kitty")
    img = _png()
    first = _frame(sc, img)
    assert first.count("a=t,f=100") == 1 and first.count("a=p,") == 1
    data = "".join(re.findall(r"\x1b_G[^;]*;([^\x1b]*)\x1b\\", first))
    assert read_png(base64.b64decode(data)) == img             # the very picture
    assert "a=t" not in _frame(sc, img) and "a=p" not in _frame(sc, img)
    covered = _frame(sc, img, cover=True)
    assert "a=d,d=i" in covered and "a=p" not in covered
    back = _frame(sc, img)
    assert "a=p," in back and "a=t" not in back                 # placed again, not sent again
    moved = _frame(sc, img, at=(5, 3))
    assert "a=d,d=i" in moved and "\x1b[4;6H\x1b_Ga=p" in moved
    gone = _frame(sc, None)
    assert "a=d,d=i" in gone
    sc.clear_graphics()
    assert sc.term.stream.getvalue().endswith("\x1b_Ga=d,d=A,q=2\x1b\\")


def test_iterm_and_sixel_redraw_only_when_their_cells_were_written():
    for protocol, mark in (("iterm", "1337;File"), ("sixel", "\x1bP0;1;0q")):
        sc = _screen(protocol)
        img = _png()
        assert _frame(sc, img).count(mark) == 1
        assert mark not in _frame(sc, img)
        assert mark not in _frame(sc, img, cover=True)            # a dialog over it: the half blocks show
        assert _frame(sc, img).count(mark) == 1                 # and when it goes, the picture comes back
        sc.invalidate()
        assert _frame(sc, img).count(mark) == 1                 # a full repaint shows it again


def test_pictures_half_off_the_surface_or_on_the_last_row_stay_half_blocks():
    sc = _screen("kitty", size=(20, 6))
    s = sc.begin()
    s.sub(0, 0, 5, 6).image(0, 0, _png())                      # wider than its surface
    assert "a=p" not in sc.render()
    six = _screen("sixel", size=(20, 6))
    assert "\x1bP" not in _frame(six, _png(), at=(0, 3))        # would reach the bottom row and scroll
    assert "\x1bP" in _frame(six, _png(), at=(0, 1))


def test_a_function_makes_the_sharp_picture_only_when_it_is_sent():
    sc = _screen("iterm")
    calls = []

    def sharp(cols, rows, cw, ch):
        calls.append((cols, rows, cw, ch))
        return Image.new(cols * cw, rows * ch, "#ff8c42")
    s = sc.begin()
    s.image(0, 0, Image.new(4, 4, "#ff8c42"), picture=sharp, key="sharp")
    sc.render()
    assert calls == [(4, 2, 10, 20)]
    s = sc.begin()
    s.image(0, 0, Image.new(4, 4, "#ff8c42"), picture=sharp, key="sharp")
    s.text(0, 0, "x")
    sc.render()
    s = sc.begin()
    s.image(0, 0, Image.new(4, 4, "#ff8c42"), picture=sharp, key="sharp")
    out = sc.render()
    assert "1337;File" in out and len(calls) == 1               # encoded once, sent twice


def test_the_layer_forgets_old_pictures():
    layer = GraphicsLayer("kitty", cache=2)
    out = ""
    for n in range(5):
        img = Image.new(2, 2, (n * 40, 0, 0))
        from hearthglyph.term.graphics import Placement
        out += layer.frame([Placement(0, 0, 2, 1, img)], {}, False, (10, 5))
    assert out.count("a=t,") == 5 and out.count("d=I") == 3      # older ones freed
    with pytest.raises(ValueError):
        GraphicsLayer("braille")


def test_no_protocol_means_nothing_extra_is_written():
    out = io.StringIO()
    t = Terminal(stream=out, size=(20, 6))
    sc = Screen(t)
    assert sc.graphics is None
    data = _frame(sc, _png())
    assert "\x1b_G" not in data and "1337" not in data and "▀" in data


# ------------------------------------------------------------------------------ dithering
def _gradient():
    return Image.from_rows([[(x * 4, 90 + y, 255 - x * 4, 255) for x in range(64)] for y in range(16)])


@pytest.mark.parametrize("depth, to", [(EXTENDED, rgb_to_256), (BASIC, rgb_to_16)])
@pytest.mark.parametrize("method", ["floyd", "ordered"])
def test_dithering_uses_only_the_terminals_colours(depth, to, method):
    img = _gradient()
    img.set(0, 0, (9, 9, 9, 0))
    out = dither(img, depth, method)
    for (r, g, b) in out.colors():
        assert index_to_rgb(to(r, g, b)) == (r, g, b)            # exactly a colour it has
    assert out.get(0, 0)[3] == 0                                  # see-through stays see-through
    plain = Image.from_rows([[index_to_rgb(to(*img.get(x, y)[:3])) + (255,) for x in range(64)]
                             for y in range(16)])
    avg = lambda im: sum(im.get(x, y)[0] for x in range(64) for y in range(16)) / (64 * 16)
    # spreading the error keeps the average colour closer than rounding each pixel does
    if method == "floyd" and depth == EXTENDED:
        assert abs(avg(out) - avg(img)) <= abs(avg(plain) - avg(img)) + 1


def test_truecolor_isnt_dithered_and_bad_methods_are_refused():
    img = _gradient()
    assert dither(img, TRUECOLOR) == img
    with pytest.raises(Exception, match="unknown dithering"):
        dither(img, EXTENDED, "noise")


def test_the_viewer_dithers_for_older_terminals(tmp_path):
    from hearthglyph.term import App
    from hearthglyph.term.image import write_png
    from hearthglyph.term.view import ViewScene
    path = write_png(tmp_path / "g.png", _gradient())
    app = App(ViewScene(path), headless=(70, 20))
    app.step()
    view = app.scene.widget
    assert view.depth is None or view.depth >= EXTENDED
    view.depth = EXTENDED
    app.step()
    cells = [k for k in view._cache if k[0] == "cells" and k[1] == EXTENDED]
    assert cells
    shown = view._cache[cells[0]]
    assert all(index_to_rgb(rgb_to_256(*c)) == c for c in shown.colors())
