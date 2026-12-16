"""Images: PNG and GIF reading, PNG writing, changing pictures, drawing, the viewer, and
sprites to and from PNG. No Pillow needed: the PNGs here come from a small writer of the
test's own, and the interlaced and animated files were made by Pillow once and kept."""
from __future__ import annotations

import base64
import random
import struct
import zlib

import pytest

from hearthglyph.term import App, Scene
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.image import (Image, ImageError, draw_image, encode_png, image_size, is_image, load_frames,
                                    load_image, quantize, read_gif, read_png, write_png)
from hearthglyph.term.view import ViewScene, views_for
from hearthglyph.term.widgets import ImageView

# --- made by Pillow: an interlaced RGBA PNG, a three-frame GIF (delays 0.05/0.12/0.3 s,
#     transparency, "restore to background"), and an interlaced still GIF
INTERLACED = ('iVBORw0KGgoAAAANSUhEUgAAAAkAAAAHCAYAAADam2dgAAABDklEQVR4XgEDAfz+AHlCvf/yIQZkhHdi//Dzy/9Ndk3/xwcgABWaD2Ty'
              'xtpk40S7AAASRf0AhN+aZMWz0P92rA5kU6c1/2yIkQAg9vcAsCLSAAqW2mQCKtEaZCWv3pzZUFcBmrnCADOo4GU0MLVkoPXO/4RoCv9v'
              'BAUABF+X7gD4XUj/phsyZaRPvptGVwoAEG46AN+t3gGG1NtkzTshnAENQ57/ZEbcZe5Vt5xFzEFksn46mxm+3gHOK9dkIH1Nm84ilGUA'
              'lYrtZNWU1v/REtMAZgL0/95xEP/pk64AIpI9ABcRZWQZBvb/AD1XmQAK0xv/Oq5AZPQftABlPj0AeoxBAPnMGWR/idgA8qUAAMddd/jt'
              'vcb3AAAAAElFTkSuQmCC')
INTERLACED_RGBA = ('eUK9//IhBmSEd2L/8PPL/012Tf/HByAAFZoPZPLG2mTjRLsAEkX9AITfmmTFs9D/dqwOZFOnNf9siJEAIPb3ALAi0gAKltpkPBYXZKmO'
                   'eACeAycAEGXQZIZPFWSguEZkwOvF/zSK3P95mt9km60FZKEKwP9EHqpktLSO//oLH/8KvYD/6ZijALpeoGSHmcEADUOe/3GJemRf3jEA'
                   'pKpyZFYorP9v5ooAPRFhZF2Orv8rsEJklYrtZNWU1v/REtMAZgL0/95xEP/pk64AIpI9ABcRZWQZBvb/PVeZAArTG/86rkBk9B+0AGU+'
                   'PQB6jEEA+cwZZH+J2ADypQAA')
ANIMATED = ('R0lGODlhBgAFAIEAAAAAAP8AHgAAAAAAACH/C05FVFNDQVBFMi4wAwEAAAAh+QQJBQAAACwAAAAABgAFAAAIEgADAAAgcCDBgQILJkRo8CDB'
            'gAAh+QQJDAAAACwAAAAABgAFAIEAAAD/UB4AAAAAAAAIEQABAAggkCDBgQgTFlx4kGBAACH5BAkeAAAALAAAAAAGAAUAgQAAAP+gHgAA'
            'AAAAAAgRAAEEACCwoEGCAwsmHLiQYEAAOw==')
ANIMATED_FRAMES = [
    '/wAe/wAAAAAAAAAA/wAe/wAAAAAAAAAAAAAAAAAAAAD/AB7/AAAAAAAAAAD/AB7/AAAAAP8AHv8AAAAAAAAAAP8AHv8AAAAA/wAe/wAAAAAA'
    'AAAA/wAe/wAAAAAAAAAAAAAAAAAAAAD/AB7/AAAAAAAAAAD/AB7/',
    'AAAAAAAAAAD/UB7/AAAAAAAAAAD/UB7/AAAAAP9QHv8AAAAAAAAAAP9QHv8AAAAA/1Ae/wAAAAAAAAAA/1Ae/wAAAAAAAAAAAAAAAAAAAAD/'
    'UB7/AAAAAAAAAAD/UB7/AAAAAP9QHv8AAAAAAAAAAP9QHv8AAAAA',
    'AAAAAP+gHv8AAAAAAAAAAP+gHv8AAAAA/6Ae/wAAAAAAAAAA/6Ae/wAAAAAAAAAAAAAAAAAAAAD/oB7/AAAAAAAAAAD/oB7/AAAAAP+gHv8A'
    'AAAAAAAAAP+gHv8AAAAA/6Ae/wAAAAAAAAAA/6Ae/wAAAAAAAAAA']
GIF_INTERLACED = ('R0lGODdhCwAJAIIAALXResCalDrhfyuZdsFNcLUqjEdbgzohnCwAAAAACwAJAAAIVAAPCCwwIIABAgMOACgQAIABAQQACChwwMBBAhAR'
                  'DgDQMIAAAQoHbNxowOPEiQdFEjhQAEBBlgMKtCwgYEDKAAY5lgxQgAABAxKBCsBpU4ABigcDAgA7')
GIF_INTERLACED_RGBA = (
    'OiGc/zohnP86IZz/tSqM/yuZdv/AmpT/R1uD/8FNcP8rmXb/OiGc/7XRev+1Koz/wJqU/7XRev9HW4P/OuF//8FNcP+10Xr/OuF//7UqjP86'
    'IZz/R1uD/0dbg//BTXD/wU1w/zrhf//BTXD/wU1w/yuZdv8rmXb/tdF6/8CalP+10Xr/wJqU/zrhf/864X//OiGc/7XRev8rmXb/K5l2/7XR'
    'ev8rmXb/tdF6/0dbg//AmpT/OuF//zrhf/+1Koz/OuF//7UqjP9HW4P/wU1w/yuZdv8rmXb/wU1w/zohnP+1Koz/tdF6/yuZdv/AmpT/OiGc'
    '/7UqjP8rmXb/tSqM/7UqjP+10Xr/tSqM/zrhf/8rmXb/R1uD/8FNcP8rmXb/wJqU/8CalP9HW4P/tdF6/8CalP9HW4P/wJqU/8CalP+1Koz/'
    'wU1w/8FNcP9HW4P/tdF6/zrhf/9HW4P/tdF6/zrhf//AmpT/wJqU/yuZdv9HW4P/OuF//0dbg/+1Koz/OiGc/0dbg//BTXD/')


# ------------------------------------------------------------ a tiny PNG writer of our own
def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _filter(ftype: int, line: bytes, prev: bytes, bpp: int) -> bytes:
    out = bytearray()
    for i, x in enumerate(line):
        a = line[i - bpp] if i >= bpp else 0
        b = prev[i]
        c = prev[i - bpp] if i >= bpp else 0
        if ftype == 0:
            pred = 0
        elif ftype == 1:
            pred = a
        elif ftype == 2:
            pred = b
        elif ftype == 3:
            pred = (a + b) >> 1
        else:
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            pred = a if pa <= pb and pa <= pc else b if pb <= pc else c
        out.append((x - pred) & 255)
    return bytes(out)


def make_png(w, h, ctype, depth, samples, plte=None, trns=None, filters=(0, 1, 2, 3, 4)):
    """A PNG from rows of samples (each row a flat list), one filter type per row in turn."""
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    bpp = max(1, ch * depth // 8)
    raw, prev = bytearray(), bytes((w * ch * depth + 7) // 8)
    for y, row in enumerate(samples):
        if depth == 16:
            line = b"".join(struct.pack(">H", v) for v in row)
        elif depth == 8:
            line = bytes(row)
        else:
            per, line = 8 // depth, bytearray()
            for i in range(0, len(row), per):
                byte = 0
                for k, v in enumerate(row[i:i + per]):
                    byte |= v << (8 - depth * (k + 1))
                line.append(byte)
            line = bytes(line)
        f = filters[y % len(filters)]
        raw += bytes([f]) + _filter(f, line, prev, bpp)
        prev = line
    out = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, 0))
    if plte:
        out += _chunk(b"PLTE", b"".join(bytes(c) for c in plte))
    if trns is not None:
        out += _chunk(b"tRNS", trns)
    return out + _chunk(b"IDAT", zlib.compress(bytes(raw))) + _chunk(b"IEND", b"")


RNG = random.Random(7)


@pytest.mark.parametrize("depth", [1, 2, 4, 8, 16])
def test_grey_pngs_at_every_depth(depth):
    top = (1 << depth) - 1
    rows = [[RNG.randrange(top + 1) for _ in range(13)] for _ in range(5)]
    img = read_png(make_png(13, 5, 0, depth, rows))
    for y, row in enumerate(rows):
        for x, v in enumerate(row):
            g = v >> 8 if depth == 16 else v * 255 // top
            assert img.get(x, y) == (g, g, g, 255)


@pytest.mark.parametrize("ctype, depth", [(2, 8), (2, 16), (4, 8), (4, 16), (6, 8), (6, 16)])
def test_colour_and_alpha_pngs_with_every_filter(ctype, depth):
    ch = {2: 3, 4: 2, 6: 4}[ctype]
    top = (1 << depth) - 1
    rows = [[RNG.randrange(top + 1) for _ in range(7 * ch)] for _ in range(10)]
    img = read_png(make_png(7, 10, ctype, depth, rows))
    to8 = (lambda v: v >> 8) if depth == 16 else (lambda v: v)
    for y, row in enumerate(rows):
        for x in range(7):
            s = [to8(v) for v in row[x * ch:(x + 1) * ch]]
            want = (s[0], s[1], s[2], 255) if ctype == 2 else (s[0], s[0], s[0], s[1]) if ctype == 4 else tuple(s)
            assert img.get(x, y) == want


@pytest.mark.parametrize("depth", [1, 2, 4, 8])
def test_palette_pngs_with_see_through_colours(depth):
    n = 1 << depth
    plte = [(RNG.randrange(256), RNG.randrange(256), RNG.randrange(256)) for _ in range(n)]
    trns = bytes([0, 128])                                 # the first colour clear, the second half
    rows = [[RNG.randrange(n) for _ in range(11)] for _ in range(4)]
    img = read_png(make_png(11, 4, 3, depth, rows, plte=plte, trns=trns))
    for y, row in enumerate(rows):
        for x, v in enumerate(row):
            alpha = trns[v] if v < len(trns) else 255
            assert img.get(x, y) == plte[v] + (alpha,)


def test_colour_keys_make_one_colour_see_through():
    grey = read_png(make_png(3, 1, 0, 8, [[10, 20, 10]], trns=struct.pack(">H", 10)))
    assert [grey.get(x, 0)[3] for x in range(3)] == [0, 255, 0]
    rgb = read_png(make_png(2, 1, 2, 8, [[1, 2, 3, 4, 5, 6]], trns=struct.pack(">HHH", 4, 5, 6)))
    assert rgb.get(0, 0) == (1, 2, 3, 255) and rgb.get(1, 0)[3] == 0


def test_interlaced_png_matches_what_pillow_reads():
    img = read_png(base64.b64decode(INTERLACED))
    assert (img.width, img.height) == (9, 7)
    assert img.data == bytearray(base64.b64decode(INTERLACED_RGBA))


@pytest.mark.parametrize("damage, words", [
    (lambda b: b"GIF89a" + b[6:], "not a PNG"),
    (lambda b: b[:40], "cut short"),
    (lambda b: b[:30] + bytes([b[30] ^ 0xFF]) + b[31:], "bad checksum"),
    (lambda b: b[:8] + _chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 3, 2, 0, 0, 0)) + b[33:], "unknown kind"),
    (lambda b: b[:33] + _chunk(b"XyZw", b"??") + b[33:], "doesn't know"),
    (lambda b: b[:8] + _chunk(b"IHDR", struct.pack(">IIBBBBB", 100000, 100000, 8, 2, 0, 0, 0)) + b[33:], "too big"),
])
def test_broken_pngs_are_explained(damage, words):
    good = make_png(2, 2, 2, 8, [[1, 2, 3, 4, 5, 6]] * 2)
    with pytest.raises(ImageError) as e:
        read_png(damage(good))
    assert words in e.value.message


@pytest.mark.parametrize("n", [1, 2, 3, 5, 17, 256, 400])
def test_writing_and_reading_back(n, tmp_path):
    cols = [(RNG.randrange(256), RNG.randrange(256), RNG.randrange(256), RNG.choice([0, 255, 255, 90]))
            for _ in range(n)]
    img = Image.from_rows([[cols[(y * 23 + x) % n] for x in range(23)] for y in range(19)])
    data = encode_png(img)
    assert read_png(data) == img
    ctype, depth = data[25], data[24]
    if n <= 256:
        assert ctype == 3 and depth == (1 if n <= 2 else 2 if n <= 4 else 4 if n <= 16 else 8)
    else:
        assert ctype in (2, 6)
    path = write_png(tmp_path / "x.png", img)
    assert load_image(path) == img and is_image(path) and not is_image(tmp_path / "missing.png")


def test_opaque_pictures_are_written_without_alpha():
    img = Image.from_rows([[(x * 9 % 256, y * 7 % 256, (x * y) % 256, 255) for x in range(30)] for y in range(30)])
    data = encode_png(img)
    assert data[25] == 2 and read_png(data) == img
    img.set(3, 3, (1, 2, 3, 7))
    assert encode_png(img)[25] == 6 and read_png(encode_png(img)) == img


# ------------------------------------------------------------------------------- GIF
def test_animated_gif_frames_delays_and_disposal():
    frames = read_gif(base64.b64decode(ANIMATED))
    assert [round(d, 2) for _, d in frames] == [0.05, 0.12, 0.3]
    for (img, _), want in zip(frames, ANIMATED_FRAMES):
        assert img.data == bytearray(base64.b64decode(want))


def test_interlaced_gif():
    (img, delay), = read_gif(base64.b64decode(GIF_INTERLACED))
    assert img.data == bytearray(base64.b64decode(GIF_INTERLACED_RGBA)) and delay == 0.1


def test_broken_gifs_are_explained(tmp_path):
    good = base64.b64decode(ANIMATED)
    for bad, words in ((b"PNG", "not a GIF"), (good[:10], "cut short"), (good[:13] + b"\x3b", "no pictures"),
                       (b"GIF89a" + struct.pack("<HHBBB", 2, 2, 0, 0, 0) + b"\x99", "doesn't know")):
        with pytest.raises(ImageError) as e:
            read_gif(bad)
        assert words in e.value.message
    p = tmp_path / "notes.txt"
    p.write_text("hello", encoding="utf-8")
    with pytest.raises(ImageError):
        load_frames(p)
    with pytest.raises(ImageError):
        load_frames(tmp_path / "missing.gif")


# ---------------------------------------------------------------------- changing them
def _checker(w, h):
    return Image.from_rows([[(255, 0, 0, 255) if (x + y) % 2 else (0, 0, 255, 255) for x in range(w)]
                            for y in range(h)])


def test_crop_scale_resize_and_fit():
    img = _checker(4, 3)
    c = img.crop(2, 1, 4, 4)                               # hangs off the edge: see-through there
    assert (c.width, c.height) == (4, 4) and c.get(0, 0) == img.get(2, 1) and c.get(3, 3)[3] == 0
    big = img.scaled(3)
    assert (big.width, big.height) == (12, 9) and big.get(5, 4) == img.get(1, 1)
    assert big.block_size() == 3 and big.unscaled() == img and img.block_size() == 1
    half = Image.new(4, 4, (200, 100, 0)).resized(2, 2)
    assert half.get(1, 1) == (200, 100, 0, 255)
    avg = _checker(2, 2).resized(1, 1)
    assert avg.get(0, 0) == (128, 0, 128, 255)             # averaged, not picked
    assert img.fit(2, 2).width == 2 and img.fit(400, 400) == img
    assert img.fit(400, 400, upscale=True).width == 400 // 4 * 4
    nearest = img.resized(8, 6, smooth=False)
    assert nearest.get(7, 5) == img.get(3, 2)


def test_see_through_pixels_dont_darken_when_shrunk():
    img = Image.from_rows([[(255, 255, 255, 255), (0, 0, 0, 0)]])
    assert img.resized(1, 1).get(0, 0) == (255, 255, 255, 128)


def test_over_paste_colours_and_sprites():
    img = Image.from_sprite(["r.", ".R"], {"r": "#ff0000", "R": "#800000"})
    assert img.get(0, 0) == (255, 0, 0, 255) and img.get(1, 0) == (0, 0, 0, 0)
    assert img.colors() == {(255, 0, 0): 1, (128, 0, 0): 1}
    assert img.over("#ffffff").get(1, 0) == (255, 255, 255, 255) and img.over((0, 0, 0)).opaque
    canvas = Image.new(3, 3, "#0000ff")
    half = Image.new(1, 1, (255, 0, 0, 128))
    canvas.paste(half, 1, 1)
    r, g, b, a = canvas.get(1, 1)
    assert a == 255 and r == 128 and b == 127
    canvas.paste(img, 2, 2)
    assert canvas.get(2, 2) == (255, 0, 0, 255)
    with pytest.raises(ImageError):
        Image.from_sprite(["x"], {})
    with pytest.raises(ImageError):
        Image(2, 2, b"123")
    with pytest.raises(ImageError):
        img.scaled(0)


def test_quantize_keeps_few_colours_and_cuts_many():
    few = Image.from_sprite(["abcb", "a..c"], {"a": "#102030", "b": "#ff0000", "c": "#00ff00"})
    palette, idx = quantize(few, 8)
    assert sorted(palette) == sorted([(16, 32, 48), (255, 0, 0), (0, 255, 0)])
    assert idx[5] is None and palette[idx[0]] == (16, 32, 48)
    rows = [[(x * 8, y * 8, 128, 255) for x in range(32)] for y in range(32)]
    palette, idx = quantize(Image.from_rows(rows), 6)
    assert len(palette) == 6 and None not in idx
    palette, idx = quantize(few, palette=["#000000", "#ffffff"])
    assert palette == [(0, 0, 0), (255, 255, 255)] and idx[0] == 0 and idx[1] == 1   # dark blue-grey; red


# ---------------------------------------------------------------------------- drawing
def test_drawing_two_pixels_per_cell():
    img = Image.from_sprite(["ab", "c.", "d."], {"a": "#ff0000", "b": "#00ff00", "c": "#0000ff", "d": "#ffffff"})
    assert image_size(img) == (2, 2)
    buf = Buffer(4, 3)
    surf = Surface(buf)
    draw_image(surf, 1, 0, img)
    (ach, ast), (bch, bst) = buf.get(1, 0), buf.get(2, 0)
    assert ach == "▀" and ast.fg.rgb() == (255, 0, 0) and ast.bg.rgb() == (0, 0, 255)
    assert bch == "▀" and bst.fg.rgb() == (0, 255, 0) and bst.bg is None
    assert buf.get(1, 1)[0] == "▀" and buf.get(2, 1)[0] == " "      # the clear half of the last row is left alone
    clear_top = Image.from_sprite([".", "a"], {"a": "#ff0000"})
    draw_image(surf, 0, 2, clear_top, bg="#000000")
    ch, st = buf.get(0, 2)
    assert ch == "▄" and st.bg.rgb() == (0, 0, 0)
    ghost = Image.new(1, 2, (255, 255, 255, 128))
    draw_image(surf, 3, 2, ghost, bg="#000000")
    assert buf.get(3, 2)[1].fg.rgb() == (128, 128, 128)


# ------------------------------------------------------------------------------ viewer
class _Show(Scene):
    """Just one widget, given the keys."""

    def __init__(self, widget):
        self.widget = widget
        widget.focused = True

    def handle(self, ev):
        return self.widget.handle(ev)

    def draw(self, s):
        self.widget.draw(s)


def test_image_view_zooms_pans_plays_and_describes(tmp_path):
    path = tmp_path / "anim.gif"
    path.write_bytes(base64.b64decode(ANIMATED))
    assert views_for(path)[0][0] == "image" and [n for n, _ in views_for(path)] == ["image", "hex"]
    app = App(ViewScene(path), headless=(60, 20))
    app.step()
    view = app.scene.widget
    assert isinstance(view, ImageView) and view.playing and len(view.frames) == 3
    assert app.scene.animated                               # so the live app redraws every tick
    assert "6×5" in app.snapshot() and "frame 1/3" in view.describe()
    view.frame, view.clock = 0, 0.0
    view.update(0.06)
    assert view.frame == 1
    view.update(0.12 + 0.3)
    assert view.frame == 0                                  # round again after every delay

    def press(*keys):
        app.feed(*keys)
        app.step(dt=0)
    press("space", ".")
    assert not view.playing and view.frame == 1 and "paused" in view.describe() and not app.scene.animated
    press(",")
    assert view.frame == 0
    assert "fit (" in view.describe()
    press("+")
    assert view.zoom is not None
    press("0")
    assert view.zoom is None
    press("1")
    assert view.zoom == 1 and "×1" in view.describe()
    press("b")
    assert "dark" in view.describe()


def test_image_view_pans_a_big_picture_and_stays_inside_it():
    big = Image.new(300, 200, "#336699")
    view = ImageView(big, zoom=1)
    app = App(_Show(view), headless=(60, 20))
    app.step()
    app.feed("right", "right", "down")
    app.step()
    assert view.pan_x == 16 and view.pan_y == 8
    view.pan(10_000, 10_000)
    app.step()
    assert view.pan_x == 300 - 60 and view.pan_y == 200 - 38
    assert "arrows pan" in app.snapshot()


def test_png_shows_as_an_image_in_view(tmp_path):
    path = write_png(tmp_path / "dot.png", Image.from_sprite(["ab", "ba"], {"a": "#ff8c42", "b": "#1d1815"}))
    app = App(ViewScene(path), headless=(60, 20))
    app.step()
    assert "[image]" in app.snapshot() and "2×2" in app.snapshot()
    app.feed("v")
    app.step()
    assert app.scene.kind == "hex"
