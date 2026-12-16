"""Images: read PNG and GIF files, write PNG, resize them and draw them in the terminal.

No dependencies: PNG is decoded with :mod:`zlib` (every colour type, bit depth, ``tRNS``
transparency and interlacing), GIF with its own LZW decoder (every frame, with delays,
transparency and disposal). An :class:`Image` is RGBA, eight bits per channel::

    img = load_image("photo.png")
    small = img.fit(80, 48)                     # fits 80×24 cells, two pixels per cell
    draw_image(surface, 0, 0, small)
    img.crop(0, 0, 16, 16).scaled(4).save("corner.png")

    for frame, delay in load_frames("spinner.gif"):   # every frame of an animation
        ...

Drawing uses the half block ``▀``, two pixels per cell, like :mod:`.pixels`. Pixels that are
partly see-through are blended over ``bg``; fully see-through ones leave the cell as it was.
"""
from __future__ import annotations

import struct
import zlib
from collections import Counter
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from ..errors import HearthValueError
from .buffer import Surface
from .color import Color, Style

__all__ = ["Image", "ImageError", "load_image", "load_frames", "read_png", "encode_png", "write_png", "read_gif",
           "draw_image", "image_size", "quantize", "dither", "IMAGE_SUFFIXES", "is_image"]

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
IMAGE_SUFFIXES = (".png", ".gif")
MAX_PIXELS = 64_000_000                 # refuse anything bigger than 8000×8000 (a corrupt or hostile header)

RGBA = tuple[int, int, int, int]
RGB = tuple[int, int, int]


class ImageError(HearthValueError):
    """A file that isn't an image this module can read, or a broken one."""


class Image:
    """A picture: ``width`` × ``height`` RGBA pixels, row by row, in a :class:`bytearray`."""

    __slots__ = ("width", "height", "data")

    def __init__(self, width: int, height: int, data: "bytes | bytearray | None" = None):
        if width < 0 or height < 0:
            raise ImageError(f"an image can't be {width}×{height}")
        if width * height > MAX_PIXELS:
            raise ImageError(f"{width}×{height} is too big", hint=f"at most {MAX_PIXELS:,} pixels")
        self.width, self.height = width, height
        size = width * height * 4
        if data is None:
            self.data = bytearray(size)
        else:
            if len(data) != size:
                raise ImageError(f"{width}×{height} RGBA needs {size} bytes, not {len(data)}")
            self.data = bytearray(data)

    # making them ------------------------------------------------------------
    @classmethod
    def new(cls, width: int, height: int, fill: "RGBA | RGB | str" = (0, 0, 0, 0)) -> "Image":
        """A blank image, filled with one colour (``#hex``, ``(r, g, b)`` or ``(r, g, b, a)``)."""
        img = cls(width, height)
        px = _rgba(fill)
        if px != (0, 0, 0, 0):
            img.data[:] = bytes(px) * (width * height)
        return img

    @classmethod
    def from_rows(cls, rows: Sequence[Sequence[RGBA]]) -> "Image":
        """From a list of rows of ``(r, g, b, a)`` pixels."""
        h = len(rows)
        w = len(rows[0]) if h else 0
        img = cls(w, h)
        out = img.data
        i = 0
        for row in rows:
            if len(row) != w:
                raise ImageError("every row needs the same number of pixels")
            for p in row:
                out[i:i + 4] = bytes(p)
                i += 4
        return img

    @classmethod
    def from_sprite(cls, rows: Sequence[str], palette: Mapping[str, str], clear: str = ". ") -> "Image":
        """From sprite rows (one character per pixel, looked up in ``palette``; ``clear``
        characters are see-through), as used by :mod:`.pixels` and sprite files."""
        w = max((len(r) for r in rows), default=0)
        img = cls(w, len(rows))
        cache: dict[str, bytes] = {}
        for y, row in enumerate(rows):
            base = y * w * 4
            for x, ch in enumerate(row):
                if ch in clear:
                    continue
                b = cache.get(ch)
                if b is None:
                    if ch not in palette:
                        raise ImageError(f"{ch!r} isn't in the palette")
                    b = cache[ch] = bytes(_rgba(palette[ch]))
                img.data[base + x * 4: base + x * 4 + 4] = b
        return img

    def copy(self) -> "Image":
        return Image(self.width, self.height, self.data)

    # pixels -----------------------------------------------------------------
    def get(self, x: int, y: int) -> RGBA:
        """The pixel at ``(x, y)`` as ``(r, g, b, a)``; outside the image, see-through black."""
        if 0 <= x < self.width and 0 <= y < self.height:
            i = (y * self.width + x) * 4
            d = self.data
            return d[i], d[i + 1], d[i + 2], d[i + 3]
        return 0, 0, 0, 0

    def set(self, x: int, y: int, colour: "RGBA | RGB | str") -> None:
        """Set one pixel (ignored outside the image)."""
        if 0 <= x < self.width and 0 <= y < self.height:
            i = (y * self.width + x) * 4
            self.data[i:i + 4] = bytes(_rgba(colour))

    def rows(self) -> list[list[RGBA]]:
        """Every pixel, as rows of ``(r, g, b, a)``."""
        d, w = self.data, self.width
        return [[tuple(d[i:i + 4]) for i in range((y * w) * 4, (y * w + w) * 4, 4)]  # type: ignore[misc]
                for y in range(self.height)]

    def colors(self, min_alpha: int = 128) -> Counter:
        """How many pixels of each colour, as ``{(r, g, b): count}``, counting only pixels at
        least ``min_alpha`` opaque."""
        d = self.data
        out: Counter = Counter()
        for i in range(0, len(d), 4):
            if d[i + 3] >= min_alpha:
                out[(d[i], d[i + 1], d[i + 2])] += 1
        return out

    @property
    def opaque(self) -> bool:
        """True if no pixel is see-through at all."""
        return all(a == 255 for a in self.data[3::4])

    # changing them ----------------------------------------------------------
    def crop(self, x: int, y: int, w: int, h: int) -> "Image":
        """The part ``w``×``h`` from ``(x, y)`` (what falls outside the image is see-through)."""
        out = Image(max(0, w), max(0, h))
        for row in range(out.height):
            sy = y + row
            if not 0 <= sy < self.height:
                continue
            x0, x1 = max(x, 0), min(x + w, self.width)
            if x0 >= x1:
                continue
            src = (sy * self.width + x0) * 4
            dst = (row * out.width + (x0 - x)) * 4
            out.data[dst:dst + (x1 - x0) * 4] = self.data[src:src + (x1 - x0) * 4]
        return out

    def scaled(self, factor: int) -> "Image":
        """Bigger by a whole number, every pixel a ``factor``×``factor`` block (crisp pixel art)."""
        if factor < 1:
            raise ImageError("the factor is a whole number from 1")
        if factor == 1:
            return self.copy()
        w = self.width
        out = Image(w * factor, self.height * factor)
        stride = w * factor * 4
        for y in range(self.height):
            src = self.data[y * w * 4:(y + 1) * w * 4]
            row = bytearray()
            for i in range(0, len(src), 4):
                row += src[i:i + 4] * factor
            for k in range(factor):
                o = (y * factor + k) * stride
                out.data[o:o + stride] = row
        return out

    def block_size(self) -> int:
        """The biggest whole number this image looks blown up by: 8 for pixel art saved at ×8
        (every pixel an 8×8 block), 1 for an ordinary picture."""
        from math import gcd
        g = gcd(self.width, self.height)
        w, d = self.width, self.data
        for k in sorted((k for k in range(2, g + 1) if g % k == 0), reverse=True):
            ok = True
            for y in range(self.height):
                row = d[y * w * 4:(y + 1) * w * 4]
                if y % k:
                    if row != d[(y - y % k) * w * 4:(y - y % k + 1) * w * 4]:
                        ok = False
                        break
                    continue
                for x in range(0, w, k):
                    block = row[x * 4:x * 4 + 4] * k
                    if row[x * 4:(x + k) * 4] != block:
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                return k
        return 1

    def unscaled(self) -> "Image":
        """Pixel art blown up by a whole number, back at its own size (see :meth:`block_size`)."""
        k = self.block_size()
        if k == 1:
            return self.copy()
        return self.resized(self.width // k, self.height // k, smooth=False)

    def resized(self, width: int, height: int, smooth: bool | None = None) -> "Image":
        """Resized to ``width``×``height``. Shrinking averages each block of pixels (``smooth``,
        the default when getting smaller); growing repeats them (nearest neighbour)."""
        width, height = max(1, width), max(1, height)
        if (width, height) == (self.width, self.height):
            return self.copy()
        if smooth is None:
            smooth = width < self.width or height < self.height
        out = Image(width, height)
        sw, sh, d, o = self.width, self.height, self.data, out.data
        if not sw or not sh:
            return out
        if not smooth:
            xs = [min(sw - 1, x * sw // width) for x in range(width)]
            for y in range(height):
                sy = min(sh - 1, y * sh // height)
                base = sy * sw * 4
                di = y * width * 4
                for sx in xs:
                    si = base + sx * 4
                    o[di:di + 4] = d[si:si + 4]
                    di += 4
            return out
        # box filter: average every source pixel that falls in each destination pixel, weighting
        # colour by alpha so see-through pixels don't darken the edges
        for y in range(height):
            y0 = y * sh // height
            y1 = max(y0 + 1, (y + 1) * sh // height)
            for x in range(width):
                x0 = x * sw // width
                x1 = max(x0 + 1, (x + 1) * sw // width)
                r = g = b = a = n = 0
                for sy in range(y0, y1):
                    i = (sy * sw + x0) * 4
                    for _ in range(x0, x1):
                        al = d[i + 3]
                        r += d[i] * al
                        g += d[i + 1] * al
                        b += d[i + 2] * al
                        a += al
                        n += 1
                        i += 4
                di = (y * width + x) * 4
                if a:
                    o[di] = (r + a // 2) // a
                    o[di + 1] = (g + a // 2) // a
                    o[di + 2] = (b + a // 2) // a
                    o[di + 3] = (a + n // 2) // n
        return out

    def fit(self, width: int, height: int, upscale: bool = False) -> "Image":
        """The biggest copy that fits ``width``×``height`` pixels, keeping its shape. Never bigger
        than it is unless ``upscale`` (and then by whole numbers, so pixel art stays crisp)."""
        if not self.width or not self.height:
            return self.copy()
        k = min(width / self.width, height / self.height)
        if k >= 1:
            whole = int(k)
            return self.scaled(whole) if upscale and whole > 1 else self.copy()
        return self.resized(max(1, round(self.width * k)), max(1, round(self.height * k)))

    def over(self, background: "RGB | str") -> "Image":
        """Every pixel blended over a solid colour: an image with no see-through pixels."""
        br, bg_, bb = _rgba(background)[:3]
        out = self.copy()
        d = out.data
        for i in range(0, len(d), 4):
            a = d[i + 3]
            if a == 255:
                continue
            d[i] = (d[i] * a + br * (255 - a) + 127) // 255
            d[i + 1] = (d[i + 1] * a + bg_ * (255 - a) + 127) // 255
            d[i + 2] = (d[i + 2] * a + bb * (255 - a) + 127) // 255
            d[i + 3] = 255
        return out

    def paste(self, other: "Image", x: int, y: int) -> None:
        """Copy ``other`` onto this image at ``(x, y)``, blending by its alpha."""
        for row in range(other.height):
            ty = y + row
            if not 0 <= ty < self.height:
                continue
            for col in range(other.width):
                tx = x + col
                if not 0 <= tx < self.width:
                    continue
                si = (row * other.width + col) * 4
                sa = other.data[si + 3]
                if not sa:
                    continue
                di = (ty * self.width + tx) * 4
                if sa == 255:
                    self.data[di:di + 4] = other.data[si:si + 4]
                    continue
                da = self.data[di + 3]
                out_a = sa + da * (255 - sa) // 255
                for k in range(3):
                    c = (other.data[si + k] * sa + self.data[di + k] * da * (255 - sa) // 255)
                    self.data[di + k] = c // out_a if out_a else 0
                self.data[di + 3] = out_a

    def save(self, path: "str | Path") -> Path:
        """Write as a PNG (see :func:`write_png`)."""
        return write_png(path, self)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Image) and (self.width, self.height, self.data) == (other.width, other.height,
                                                                                    other.data)

    def __repr__(self) -> str:
        return f"Image({self.width}×{self.height})"


def _rgba(c: "RGBA | RGB | str | Sequence[int]") -> RGBA:
    if isinstance(c, str):
        rgb = Color.parse(c).rgb()
        if rgb is None:
            raise ImageError(f"{c!r} isn't a colour a pixel can be")
        return rgb[0], rgb[1], rgb[2], 255
    t = tuple(int(v) for v in c)
    if len(t) == 3:
        return t[0], t[1], t[2], 255
    if len(t) == 4:
        return t  # type: ignore[return-value]
    raise ImageError(f"a pixel is (r, g, b) or (r, g, b, a), not {c!r}")


# ------------------------------------------------------------------------------ PNG
_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
_ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


def read_png(data: bytes) -> Image:
    """Decode PNG bytes. Raises :class:`ImageError` for anything that isn't a sound PNG."""
    if not data.startswith(PNG_SIGNATURE):
        raise ImageError("not a PNG file")
    pos = len(PNG_SIGNATURE)
    header = None
    palette: list[RGBA] = []
    trns = b""
    idat = bytearray()
    ended = False
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        crc = data[pos + 8 + length:pos + 12 + length]
        if len(body) != length or len(crc) != 4:
            raise ImageError("the PNG file is cut short")
        if zlib.crc32(kind + body) != struct.unpack(">I", crc)[0]:
            raise ImageError(f"the PNG's {kind.decode('latin-1')} chunk is damaged (bad checksum)")
        pos += 12 + length
        if kind == b"IHDR":
            if length != 13:
                raise ImageError("the PNG header is the wrong size")
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            if length % 3:
                raise ImageError("the PNG palette is the wrong size")
            palette = [(body[i], body[i + 1], body[i + 2], 255) for i in range(0, length, 3)]
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            ended = True
            break
        elif not kind[0] & 0x20:                      # a critical chunk we don't know
            raise ImageError(f"the PNG uses a feature this reader doesn't know ({kind.decode('latin-1')})")
    if header is None:
        raise ImageError("the PNG has no header")
    width, height, depth, ctype, method, filt, interlace = header
    if ctype not in _CHANNELS or depth not in _DEPTHS[ctype] or method or filt or interlace > 1:
        raise ImageError(f"the PNG has an unknown kind of pixels (colour type {ctype}, {depth} bits)")
    if width * height > MAX_PIXELS:
        raise ImageError(f"{width}×{height} is too big", hint=f"at most {MAX_PIXELS:,} pixels")
    if ctype == 3 and not palette:
        raise ImageError("the PNG uses a palette but has none")
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as e:
        if not ended:
            raise ImageError("the PNG file is cut short") from None
        raise ImageError(f"the PNG's pixels are damaged ({e})") from None

    channels = _CHANNELS[ctype]
    bits = channels * depth
    bpp = max(1, bits // 8)
    img = Image(width, height)
    if ctype == 3:
        for i in range(min(len(trns), len(palette))):
            r, g, b, _ = palette[i]
            palette[i] = (r, g, b, trns[i])
    key = None
    if trns and ctype in (0, 2):
        vals = struct.unpack(">" + "H" * (len(trns) // 2), trns[:len(trns) // 2 * 2])
        key = vals[:1] if ctype == 0 else vals[:3]

    passes = _ADAM7 if interlace else ((0, 0, 1, 1),)
    pos = 0
    for x0, y0, dx, dy in passes:
        pw = (width - x0 + dx - 1) // dx if width > x0 else 0
        ph = (height - y0 + dy - 1) // dy if height > y0 else 0
        if not pw or not ph:
            continue
        stride = (pw * bits + 7) // 8
        prev = bytearray(stride)
        for row in range(ph):
            if pos + 1 + stride > len(raw):
                raise ImageError("the PNG's pixels are cut short")
            ftype = raw[pos]
            line = bytearray(raw[pos + 1:pos + 1 + stride])
            pos += 1 + stride
            _unfilter(ftype, line, prev, bpp)
            prev = line
            _put_row(img, line, x0, y0 + row * dy, dx, pw, ctype, depth, palette, key)
    return img


def _unfilter(ftype: int, line: bytearray, prev: bytearray, bpp: int) -> None:
    n = len(line)
    if ftype == 0:
        return
    if ftype == 1:
        for i in range(bpp, n):
            line[i] = (line[i] + line[i - bpp]) & 255
    elif ftype == 2:
        for i in range(n):
            line[i] = (line[i] + prev[i]) & 255
    elif ftype == 3:
        for i in range(n):
            left = line[i - bpp] if i >= bpp else 0
            line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
    elif ftype == 4:
        for i in range(n):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
    else:
        raise ImageError(f"the PNG uses an unknown filter ({ftype})")


def _samples(line: bytearray, depth: int, count: int) -> list[int]:
    if depth == 8:
        return list(line[:count])
    if depth == 16:
        return [(line[i] << 8) | line[i + 1] for i in range(0, count * 2, 2)]
    per = 8 // depth
    mask = (1 << depth) - 1
    out = []
    for i in range(count):
        byte = line[i // per]
        shift = 8 - depth * (i % per + 1)
        out.append((byte >> shift) & mask)
    return out


def _put_row(img: Image, line: bytearray, x0: int, y: int, dx: int, count: int, ctype: int, depth: int,
             palette: list[RGBA], key: tuple[int, ...] | None) -> None:
    ch = _CHANNELS[ctype]
    s = _samples(line, depth, count * ch)
    top = (1 << depth) - 1
    d = img.data
    w = img.width

    def to8(v: int) -> int:
        return v >> 8 if depth == 16 else v * 255 // top

    for k in range(count):
        v = s[k * ch:(k + 1) * ch]
        if ctype == 3:
            if v[0] >= len(palette):
                raise ImageError("the PNG uses a colour its palette doesn't have")
            px = palette[v[0]]
        elif ctype == 0:
            g = to8(v[0])
            px = (g, g, g, 0 if key is not None and v[0] == key[0] else 255)
        elif ctype == 2:
            px = (to8(v[0]), to8(v[1]), to8(v[2]), 0 if key is not None and tuple(v) == key else 255)
        elif ctype == 4:
            g = to8(v[0])
            px = (g, g, g, to8(v[1]))
        else:
            px = (to8(v[0]), to8(v[1]), to8(v[2]), to8(v[3]))
        i = (y * w + x0 + k * dx) * 4
        d[i:i + 4] = bytes(px)


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def encode_png(img: Image) -> bytes:
    """PNG bytes for ``img``. Images of 256 colours or fewer are written with a palette (small
    files for pixel art); others as RGB, or RGBA if any pixel is see-through."""
    w, h, d = img.width, img.height, img.data
    colours: dict[bytes, int] = {}
    for i in range(0, len(d), 4):
        px = bytes(d[i:i + 4])
        if px not in colours:
            colours[px] = len(colours)
            if len(colours) > 256:
                break
    if len(colours) <= 256:
        order = sorted(colours, key=lambda p: (p[3] == 255, colours[p]))      # see-through first (short tRNS)
        index = {p: i for i, p in enumerate(order)}
        depth = 8 if len(order) > 16 else 4 if len(order) > 4 else 2 if len(order) > 2 else 1
        per = 8 // depth
        raw = bytearray()
        for y in range(h):
            raw.append(0)
            row = [index[bytes(d[i:i + 4])] for i in range((y * w) * 4, (y * w + w) * 4, 4)]
            if depth == 8:
                raw += bytes(row)
            else:
                for start in range(0, w, per):
                    byte = 0
                    for k, v in enumerate(row[start:start + per]):
                        byte |= v << (8 - depth * (k + 1))
                    raw.append(byte)
        plte = b"".join(p[:3] for p in order)
        alphas = bytes(p[3] for p in order if p[3] != 255)
        chunks = [_chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, 3, 0, 0, 0)), _chunk(b"PLTE", plte)]
        if alphas:
            chunks.append(_chunk(b"tRNS", alphas))
    else:
        alpha = not img.opaque
        ctype = 6 if alpha else 2
        raw = bytearray()
        for y in range(h):
            row = d[(y * w) * 4:(y * w + w) * 4]
            if not alpha:
                del row[3::4]
            # the "Up" filter: cheap, and usually much smaller than none for photos and gradients
            raw.append(2 if y else 0)
            if y:
                prev = d[((y - 1) * w) * 4:(y * w) * 4]
                if not alpha:
                    prev = bytearray(prev)
                    del prev[3::4]
                raw += bytes((a - b) & 255 for a, b in zip(row, prev))
            else:
                raw += row
        chunks = [_chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0))]
    chunks.append(_chunk(b"IDAT", zlib.compress(bytes(raw), 9)))
    chunks.append(_chunk(b"IEND", b""))
    return PNG_SIGNATURE + b"".join(chunks)


def write_png(path: "str | Path", img: Image) -> Path:
    """Save ``img`` as a PNG file (written whole, then moved into place)."""
    from .store import atomic_write
    p = Path(path)
    atomic_write(p, encode_png(img))
    return p


# ------------------------------------------------------------------------------ GIF
def read_gif(data: bytes) -> list[tuple[Image, float]]:
    """Decode a GIF into its frames, each a whole picture as it appears on screen, with how
    long it shows in seconds. A still GIF has one frame."""
    if data[:6] not in (b"GIF87a", b"GIF89a"):
        raise ImageError("not a GIF file")
    if len(data) < 13:
        raise ImageError("the GIF file is cut short")
    w, h, flags, bg_index, _ = struct.unpack("<HHBBB", data[6:13])
    if w * h > MAX_PIXELS:
        raise ImageError(f"{w}×{h} is too big")
    pos = 13
    global_table: list[RGB] = []
    if flags & 0x80:
        n = 2 << (flags & 7)
        global_table = [tuple(data[pos + i * 3:pos + i * 3 + 3]) for i in range(n)]  # type: ignore[misc]
        pos += n * 3
    canvas = Image(w, h)
    frames: list[tuple[Image, float]] = []
    delay, transparent, disposal = 0.1, None, 0
    while pos < len(data):
        kind = data[pos]
        pos += 1
        if kind == 0x3B:                                    # trailer
            break
        if kind == 0x21:                                    # extension
            if pos >= len(data):
                break
            label = data[pos]
            pos += 1
            blocks, pos = _sub_blocks(data, pos)
            if label == 0xF9 and len(blocks) >= 4:            # graphic control
                packed = blocks[0]
                disposal = (packed >> 2) & 7
                cs = struct.unpack("<H", blocks[1:3])[0]
                delay = cs / 100 if cs else 0.1
                transparent = blocks[3] if packed & 1 else None
            continue
        if kind != 0x2C:
            raise ImageError(f"the GIF has something this reader doesn't know (0x{kind:02x})")
        if pos + 9 > len(data):
            raise ImageError("the GIF file is cut short")
        fx, fy, fw, fh, fflags = struct.unpack("<HHHHB", data[pos:pos + 9])
        pos += 9
        table = global_table
        if fflags & 0x80:
            n = 2 << (fflags & 7)
            table = [tuple(data[pos + i * 3:pos + i * 3 + 3]) for i in range(n)]  # type: ignore[misc]
            pos += n * 3
        if not table:
            raise ImageError("the GIF has no colours")
        if pos >= len(data):
            raise ImageError("the GIF file is cut short")
        min_code = data[pos]
        pos += 1
        blocks, pos = _sub_blocks(data, pos)
        indices = _lzw(blocks, min_code, fw * fh)
        if fflags & 0x40:
            indices = _deinterlace(indices, fw, fh)
        before = canvas.copy() if disposal == 3 else None
        rgba = [bytes((r, g, b, 255)) for r, g, b in table]
        cd = canvas.data
        for row in range(fh):
            ty = fy + row
            if ty >= h:
                break
            line = indices[row * fw:(row + 1) * fw]
            span = min(fw, w - fx)
            if span <= 0:
                break
            base = (ty * w + fx) * 4
            if transparent is None and all(v < len(rgba) for v in line[:span]):
                cd[base:base + span * 4] = b"".join(rgba[v] for v in line[:span])
                continue
            for col, v in enumerate(line[:span]):
                if v == transparent or v >= len(rgba):
                    continue
                i = base + col * 4
                cd[i:i + 4] = rgba[v]
        frames.append((canvas.copy(), delay))
        if disposal == 2:                                   # back to the background (see-through)
            for row in range(fy, min(h, fy + fh)):
                i = (row * w + fx) * 4
                end = (row * w + min(w, fx + fw)) * 4
                canvas.data[i:end] = bytes(end - i)
        elif disposal == 3 and before is not None:
            canvas = before
        delay, transparent, disposal = 0.1, None, 0
    if not frames:
        raise ImageError("the GIF has no pictures in it")
    _ = bg_index
    return frames


def _sub_blocks(data: bytes, pos: int) -> tuple[bytes, int]:
    out = bytearray()
    while pos < len(data):
        n = data[pos]
        pos += 1
        if not n:
            break
        out += data[pos:pos + n]
        pos += n
    return bytes(out), pos


def _lzw(data: bytes, min_code: int, limit: int) -> list[int]:
    if not 1 <= min_code <= 11:
        raise ImageError("the GIF's pixels are damaged")
    clear = 1 << min_code
    end = clear + 1
    size = min_code + 1
    mask = (1 << size) - 1
    table: list[bytes] = [bytes((i,)) for i in range(clear)] + [b"", b""]
    out = bytearray()
    prev: bytes | None = None
    buf = nbits = 0
    pos, n = 0, len(data)
    while len(out) < limit:
        while nbits < size:
            if pos >= n:
                return list(out[:limit])
            buf |= data[pos] << nbits
            pos += 1
            nbits += 8
        code = buf & mask
        buf >>= size
        nbits -= size
        if code == clear:
            del table[clear + 2:]
            size = min_code + 1
            mask = (1 << size) - 1
            prev = None
            continue
        if code == end:
            break
        if code < len(table) and (code < clear or code > end):
            entry = table[code]
            if prev is not None:
                table.append(prev + entry[:1])
        elif prev is not None and code == len(table):
            entry = prev + prev[:1]
            table.append(entry)
        else:
            raise ImageError("the GIF's pixels are damaged")
        out += entry
        prev = entry
        if len(table) == (1 << size) and size < 12:
            size += 1
            mask = (1 << size) - 1
    return list(out[:limit])


def _deinterlace(indices: list[int], w: int, h: int) -> list[int]:
    out = [0] * (w * h)
    src = 0
    for start, step in ((0, 8), (4, 8), (2, 4), (1, 2)):
        for y in range(start, h, step):
            out[y * w:(y + 1) * w] = indices[src:src + w]
            src += w
    return out


# ------------------------------------------------------------------------------ files
def is_image(path: "str | Path") -> bool:
    """True if the file starts like a PNG or GIF (whatever its name)."""
    try:
        with open(path, "rb") as f:
            head = f.read(8)
    except OSError:
        return False
    return head.startswith(PNG_SIGNATURE) or head[:6] in (b"GIF87a", b"GIF89a")


def load_frames(path: "str | Path") -> list[tuple[Image, float]]:
    """Every frame of an image file with its delay in seconds (a PNG is one frame)."""
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        raise ImageError(f"can't read {path}: {e.strerror or e}") from None
    if data.startswith(PNG_SIGNATURE):
        return [(read_png(data), 0.0)]
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return read_gif(data)
    raise ImageError(f"{Path(path).name} isn't a PNG or GIF")


def load_image(path: "str | Path") -> Image:
    """The picture in a PNG or GIF file (a GIF's first frame)."""
    return load_frames(path)[0][0]


# ------------------------------------------------------------------------------ colours
def quantize(img: Image, max_colors: int = 16, palette: "Iterable[RGB | str] | None" = None,
             min_alpha: int = 128) -> tuple[list[RGB], list[int | None]]:
    """Reduce ``img`` to a few colours: ``(palette, index per pixel)``, the index ``None`` for
    pixels less than ``min_alpha`` opaque. With ``palette``, pixels are matched to those colours;
    otherwise up to ``max_colors`` are chosen (all of them if it has that few; else by median
    cut). Matching is by how alike colours look (OKLab), not by raw RGB."""
    from . import chroma
    counts = img.colors(min_alpha)
    if palette is not None:
        chosen = [_rgba(c)[:3] for c in palette]
    elif len(counts) <= max_colors:
        chosen = sorted(counts, key=lambda c: -counts[c])
    else:
        chosen = _median_cut(counts, max_colors)
    if not chosen:
        return [], [None] * (img.width * img.height)
    labs = [chroma.to_oklab(c) for c in chosen]

    def near(c: RGB) -> int:
        L, a, b = chroma.to_oklab(c)
        return min(range(len(labs)), key=lambda i: (labs[i][0] - L) ** 2 + (labs[i][1] - a) ** 2
                   + (labs[i][2] - b) ** 2)

    lookup = {c: near(c) for c in counts}
    d = img.data
    idx: list[int | None] = []
    for i in range(0, len(d), 4):
        idx.append(lookup[(d[i], d[i + 1], d[i + 2])] if d[i + 3] >= min_alpha else None)
    return chosen, idx


def _median_cut(counts: Counter, n: int) -> list[RGB]:
    boxes = [list(counts.items())]
    while len(boxes) < n:
        best, axis, spread = None, 0, -1
        for bi, box in enumerate(boxes):
            if len(box) < 2:
                continue
            for k in range(3):
                vals = [c[k] for c, _ in box]
                s = max(vals) - min(vals)
                if s > spread:
                    best, axis, spread = bi, k, s
        if best is None:
            break
        box = sorted(boxes.pop(best), key=lambda cw: cw[0][axis])
        total = sum(w for _, w in box)
        run, cut = 0, 1
        for i, (_, w) in enumerate(box):
            run += w
            if run >= total / 2:
                cut = max(1, min(len(box) - 1, i + 1))
                break
        boxes += [box[:cut], box[cut:]]
    out = []
    for box in sorted(boxes, key=lambda b: -sum(w for _, w in b)):
        total = sum(w for _, w in box)
        out.append(tuple(round(sum(c[k] * w for c, w in box) / total) for k in range(3)))
    return out  # type: ignore[return-value]


_BAYER4 = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)


def dither(img: Image, depth: int, method: str = "floyd") -> Image:
    """``img`` in only the colours a terminal of colour ``depth`` has (256: the xterm cube and
    greys; 16: the basic colours), with the difference spread around so gradients and photos
    don't break into bands. ``method`` is ``"floyd"`` (Floyd–Steinberg: smoothest, best for
    still pictures) or ``"ordered"`` (a fixed pattern that doesn't crawl between the frames of
    an animation). A truecolor ``depth`` returns a copy unchanged."""
    from .color import EXTENDED, index_to_rgb, rgb_to_16, rgb_to_256
    if depth > EXTENDED or depth <= 0:
        return img.copy()
    if method not in ("floyd", "ordered"):
        raise ImageError(f"unknown dithering {method!r}", hint="floyd or ordered")
    to_index = rgb_to_256 if depth == EXTENDED else rgb_to_16
    cache: dict[RGB, RGB] = {}

    def nearest(r: int, g: int, b: int) -> RGB:
        key = (r, g, b)
        hit = cache.get(key)
        if hit is None:
            hit = cache[key] = index_to_rgb(to_index(r, g, b))
        return hit

    out = img.copy()
    d, w, h = out.data, out.width, out.height
    if method == "ordered":
        spread = 40 if depth == EXTENDED else 150
        for y in range(h):
            for x in range(w):
                i = (y * w + x) * 4
                if d[i + 3] < 128:
                    continue
                t = (_BAYER4[(y % 4) * 4 + x % 4] + 0.5) / 16 - 0.5
                off = int(t * spread)
                r, g, b = nearest(min(255, max(0, d[i] + off)), min(255, max(0, d[i + 1] + off)),
                                  min(255, max(0, d[i + 2] + off)))
                d[i], d[i + 1], d[i + 2] = r, g, b
        return out
    err = [[0.0] * (w + 2) for _ in range(3)]
    for y in range(h):
        nxt = [[0.0] * (w + 2) for _ in range(3)]
        for x in range(w):
            i = (y * w + x) * 4
            if d[i + 3] < 128:
                continue
            want = [min(255.0, max(0.0, d[i + k] + err[k][x + 1])) for k in range(3)]
            got = nearest(int(want[0] + 0.5), int(want[1] + 0.5), int(want[2] + 0.5))
            for k in range(3):
                e = want[k] - got[k]
                err[k][x + 2] += e * 7 / 16
                nxt[k][x] += e * 3 / 16
                nxt[k][x + 1] += e * 5 / 16
                nxt[k][x + 2] += e / 16
                d[i + k] = got[k]
        err = nxt
    return out


# ------------------------------------------------------------------------------ drawing
_styles: dict[tuple, Style] = {}


def _cell_style(top: RGB | None, bottom: RGB | None) -> Style:
    key = (top, bottom)
    st = _styles.get(key)
    if st is None:
        if len(_styles) > 20000:
            _styles.clear()
        st = _styles[key] = Style(fg=Color("rgb", top) if top else None, bg=Color("rgb", bottom) if bottom else None)
    return st


def image_size(img: Image) -> tuple[int, int]:
    """``(columns, rows)`` the image takes when drawn: one column per pixel, two pixels per row."""
    return img.width, (img.height + 1) // 2


def draw_image(s: Surface, x: int, y: int, img: Image, bg: "RGB | str | None" = None) -> None:
    """Draw ``img`` with its top-left at cell ``(x, y)``, two pixels per cell. Pixels that are
    partly see-through are blended over ``bg`` (when given); see-through ones (alpha below 128
    without a ``bg``, or 0 with one) leave the cell as it was."""
    back = _rgba(bg)[:3] if bg is not None else None
    w, h, d = img.width, img.height, img.data

    def px(i: int) -> RGB | None:
        a = d[i + 3]
        if a == 255:
            return d[i], d[i + 1], d[i + 2]
        if back is None:
            return (d[i], d[i + 1], d[i + 2]) if a >= 128 else None
        if not a:
            return None
        return tuple((d[i + k] * a + back[k] * (255 - a) + 127) // 255 for k in range(3))  # type: ignore[return-value]

    for cy in range((h + 1) // 2):
        ty = cy * 2
        for cx in range(w):
            top = px((ty * w + cx) * 4)
            bottom = px(((ty + 1) * w + cx) * 4) if ty + 1 < h else None
            if top is None and bottom is None:
                continue
            if top is not None:
                s.text(x + cx, y + cy, "▀", _cell_style(top, bottom if bottom is not None else back))
            else:
                s.text(x + cx, y + cy, "▄", _cell_style(bottom, back))
