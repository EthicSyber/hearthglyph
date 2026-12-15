"""Turn a sprite sheet image into hearthglyph pixel art.

    pip install pillow numpy scipy          # only this script needs them; hearthglyph doesn't
    python scripts/import_sprites.py assets/realm-sheet.jpg

Each character on a dark background is found automatically (left to right, top row first),
trimmed, scaled down to a target height in pixels (two pixels per terminal cell), and reduced to
a small palette. The result is written as a Python module of sprites with their own palettes,
ready for :func:`hearthglyph.realm.art.sprite`.

Edit ``SHEET`` below to choose which characters to keep, what to call them and how tall they
should be. Characters mapped to ``None`` are skipped.
"""
from __future__ import annotations

import argparse
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: one entry per character on the sheet, in reading order:
#: (sprite key or None to skip, small height, large height[, crop]), heights in pixels (two per cell).
#: Small sprites fit an 80×24 battle; large ones are used when the window has room. ``crop`` keeps
#: only the top part of the character (0.45 = head and shoulders, for a portrait), or with
#: ``(bottom, left, right)`` fractions, a window into it (to leave out a raised sword, say).
SHEET = [
    ("dragon", 18, 30), ("wraith", 18, 26), ("ogre", 18, 26), ("alien", 14, 20), ("wisp", 14, 18),
    ("skeleton", 18, 26), ("bat", 10, 14),
    ("fungus", 16, 22), ("slime", 12, 16), ("shaman", 18, 28), ("wren", 16, 16), ("tobin", 10, 10, 0.42),
    ("aldric", 12, 12, (0.46, 0.36, 0.86)),
]

#: Colour ramps (dark to light). Each sprite's brightness is mapped onto its ramp, so the shading
#: survives but the colours change. A list of (until, ramp) pairs tints horizontal bands: (0.5,
#: cap) then (1.0, stem) colours the top half one way and the rest another.
BONE = ["#2a2620", "#5a544a", "#9a9286", "#d8d0c0", "#fffaf0"]
SKIN = ["#3a2010", "#8a5a3a", "#d89a72", "#f2c29a", "#fff0e0"]
TINT = {
    "dragon": ["#3a0804", "#8a1a0a", "#d0401a", "#ff7a2a", "#ffc850"],
    "wraith": ["#0c0a14", "#1e1832", "#342a58", "#4e4080", "#6e5ea8", "#8a7ac8", "#ff5a3a"],
    "ogre": ["#141a0c", "#34441c", "#647638", "#98a858", "#d8e098"],
    "alien": ["#14161c", "#3a3e4a", "#6a6e7c", "#a8acb8", "#eceef4"],
    "wisp": ["#4a0c00", "#b8360a", "#ff7a1a", "#ffc040", "#fff6c8"],
    "skeleton": BONE,
    "bat": ["#12061c", "#38185a", "#6a3aa8", "#a87ae0", "#ffd0a0"],
    "fungus": [(0.55, ["#2a0618", "#701a44", "#b03a70", "#e07aa8", "#fff0f4"]),
               (1.0, ["#3a2a18", "#8a6a48", "#d8c0a0", "#f0e0c8", "#fffaf0"])],
    "slime": ["#4a1404", "#b8440e", "#ff8c42", "#ffb86b", "#fff2c8"],
    "shaman": [(0.36, BONE), (1.0, ["#10180a", "#2a4a1a", "#4a7a2a", "#7aa84a", "#d8e890"])],
    "wren": [(0.3, ["#0c1430", "#1c2c6a", "#3456b0", "#5a80e0", "#a8c4ff"]),
             (0.58, ["#3a2a20", "#8a6a50", "#d8b090", "#f0e8e0", "#ffffff"]),
             (1.0, ["#0c1430", "#1c2c6a", "#3456b0", "#5a80e0", "#ffd24a"])],
    "aldric": [(0.22, ["#3a0804", "#8a1a0a", "#c83a1a", "#ff6a3a", "#ffb08a"]),
               (1.0, ["#323a4a", "#4e5868", "#7a8696", "#b0bccc", "#eef2fa"])],
    "tobin": [(0.42, ["#2a1408", "#5a3418", "#8a5a2a", "#b88a4a", "#e8c888"]), (0.86, SKIN),
              (1.0, ["#0c1a30", "#1c3a6a", "#3a68a8", "#5a90d8", "#a8c8ff"])],
}

LETTERS = string.ascii_letters.replace("l", "").replace("I", "").replace("O", "")


def find_characters(img, threshold: int = 45, gap: int = 18, min_area: int = 20_000):
    """Bounding boxes ``(top, bottom, left, right)`` of each character, in reading order."""
    import numpy as np
    from scipy import ndimage
    a = np.asarray(img.convert("RGB")).astype(int)
    mask = a.max(axis=2) > threshold
    labels, _ = ndimage.label(ndimage.binary_dilation(mask, iterations=gap))
    boxes = []
    for ys, xs in ndimage.find_objects(labels):
        if (ys.stop - ys.start) * (xs.stop - xs.start) < min_area:
            continue
        sub = mask[ys, xs]
        rows, cols = np.where(sub.any(axis=1))[0], np.where(sub.any(axis=0))[0]
        boxes.append((ys.start + rows[0], ys.start + rows[-1] + 1, xs.start + cols[0], xs.start + cols[-1] + 1))
    mid = (min(b[0] for b in boxes) + max(b[1] for b in boxes)) / 2
    boxes.sort(key=lambda b: ((b[0] + b[1]) / 2 > mid, b[2]))
    return boxes


def _ramp(stops: list[str], k: float) -> list[float]:
    cols = [[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in stops]
    k = min(1.0, max(0.0, k)) * (len(cols) - 1)
    i = min(int(k), len(cols) - 2)
    f = k - i
    return [a + (b - a) * f for a, b in zip(cols[i], cols[i + 1])]


def tint(small, opaque, spec):
    """Map each pixel's brightness onto a colour ramp (or one ramp per horizontal band)."""
    import numpy as np
    bands = spec if isinstance(spec[0], tuple) else [(1.0, spec)]
    lum = small.astype(float) @ [0.3, 0.55, 0.15]
    lo, hi = np.percentile(lum[opaque], 3), np.percentile(lum[opaque], 99.5)
    k = (lum - lo) / max(1.0, hi - lo)
    out = small.astype(float).copy()
    h = small.shape[0]
    for y in range(h):
        ramp = next(r for until, r in bands if (y + 0.5) / h <= until + 1e-9)
        for x in range(small.shape[1]):
            out[y, x] = _ramp(ramp, k[y, x])
    return out.astype("uint8")


def to_sprite(img, box, height: int, colours: int = 10, threshold: int = 45, coverage: float = 0.4,
              tint_spec=None):
    """Scale one character down and quantise it: ``(rows, palette)``."""
    import numpy as np
    from PIL import Image
    top, bottom, left, right = box
    crop = img.convert("RGB").crop((left, top, right, bottom))
    width = max(1, round(crop.width * height / crop.height))
    a = np.asarray(crop).astype(float)
    alpha = Image.fromarray(((a.max(axis=2) > threshold) * 255).astype("uint8"))
    small_alpha = np.asarray(alpha.resize((width, height), Image.BOX)) / 255
    # average colour of the *opaque* source pixels only, so edges don't go dark
    weighted = Image.fromarray((a * (a.max(axis=2, keepdims=True) > threshold)).astype("uint8"))
    small = np.asarray(weighted.resize((width, height), Image.BOX)).astype(float)
    small = small / np.maximum(small_alpha[..., None], 1e-6)
    small = np.clip(small * 1.08, 0, 255).astype("uint8")
    opaque = small_alpha > coverage
    if tint_spec:
        small = tint(small, opaque, tint_spec)
    from PIL import ImageFilter
    sharp = Image.fromarray(small).filter(ImageFilter.UnsharpMask(radius=1.2, percent=90, threshold=2))
    q = sharp.quantize(colors=colours, method=Image.Quantize.MEDIANCUT)
    idx = np.asarray(q)
    pal = q.getpalette()[: colours * 3]
    used = sorted({int(i) for i in idx[opaque]})
    letter = {i: LETTERS[n] for n, i in enumerate(used)}
    palette = {letter[i]: "#{:02x}{:02x}{:02x}".format(*pal[i * 3: i * 3 + 3]) for i in used}
    rows = ["".join(letter[int(idx[y, x])] if opaque[y, x] else "." for x in range(width)) for y in range(height)]
    while rows and set(rows[0]) == {"."}:
        rows.pop(0)
    return rows, palette


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("image", type=Path)
    p.add_argument("-o", "--out", type=Path, default=ROOT / "hearthglyph" / "realm" / "art_sheet.py")
    args = p.parse_args(argv)
    from PIL import Image
    img = Image.open(args.image)
    boxes = find_characters(img)
    if len(boxes) != len(SHEET):
        print(f"found {len(boxes)} characters but SHEET lists {len(SHEET)}", file=sys.stderr)
        return 1
    out = ['"""Pixel art imported from a sprite sheet by scripts/import_sprites.py. Don\'t edit by hand.',
           "",
           "SHEET_SPRITES maps a sprite key to {size: (palette, rows)}, with sizes \"small\" and \"large\".",
           '"""', "", "SHEET_SPRITES = {"]
    for entry, box in zip(SHEET, boxes):
        key, small_h, large_h = entry[:3]
        if key is None:
            continue
        if len(entry) > 3:                                   # keep only part of the character
            top, bottom, left, right = box
            crop = entry[3] if isinstance(entry[3], tuple) else (entry[3], 0.0, 1.0)
            w = right - left
            box = (top, top + int((bottom - top) * crop[0]), left + int(w * crop[1]), left + int(w * crop[2]))
        out.append(f"    {key!r}: {{")
        for size, height in (("small", small_h), ("large", large_h)):
            rows, palette = to_sprite(img, box, height, tint_spec=TINT.get(key))
            out.append(f"        {size!r}: (")
            out.append("            {" + ", ".join(f"{k!r}: {v!r}" for k, v in palette.items()) + "},")
            out.append("            [")
            out += [f"                {r!r}," for r in rows]
            out.append("            ],")
            out.append("        ),")
            print(f"{key:10} {size:5} {len(rows[0])}×{len(rows)} px, {len(palette)} colours")
        out.append("    },")
    out.append("}")
    args.out.write_text("\n".join(out) + "\n", "utf-8")
    print(f"wrote {args.out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
