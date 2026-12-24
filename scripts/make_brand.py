"""Makes Kindle's look for each of the website's themes: the icon and the banner, recoloured from
the ember originals in docs/images/brand into docs/images/brand/themes/<theme>/.

Each theme moves Kindle's colour round to its own (frost an icy blue, brass old gold, mono silver;
cyber has cyan brackets round a magenta Kindle, its two colours), and the darkest pixels take the
theme's own background, so the pictures sit on its pages without a seam. The website shows the one
that goes with the theme it's in.

    python scripts/make_brand.py          # needs Pillow, as the GIF script does
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "docs" / "images" / "brand"
EMBER_HUE = 25                     # degrees: Kindle's orange

# A look: the hue to move to (None: no colour at all), how much colour to keep, how bright, and
# the theme's background for the darkest pixels.
LOOKS = {
    "frost": (200, 0.70, 1.00, "#0e1418"),
    "mono": (None, 0.0, 1.00, "#101011"),
    "cyber": (188, 1.00, 1.00, "#07080f"),
    "cyber-magenta": (322, 1.00, 1.00, "#07080f"),
    "brass": (38, 0.80, 0.95, "#1c140c"),
}
# Each theme's look: one, or (brackets, Kindle) for two, with where the brackets end on each side.
THEMES = {
    "frost": "frost",
    "mono": "mono",
    "brass": "brass",
    "cyber": ("cyber", "cyber-magenta"),
}
# Where the brackets end, across the picture: at its middle row, and how much further in they reach
# per unit up or down from it (the chevrons' slant).
SPLITS = {"icon": (0.27, 0.73, 0.0), "banner": (0.125, 0.875, 0.24)}
FILES = {"icon-128.png": "icon", "icon-512.png": "icon", "banner-wide.jpg": "banner"}


def recolour(img: Image.Image, look: tuple) -> Image.Image:
    """``img`` in another colour: its hue turned, its colour and brightness scaled, and its darkest
    pixels faded into the background."""
    hue, sat, val, bg = look
    h, s, v = img.convert("RGB").convert("HSV").split()
    if hue is not None:
        turn = round((hue - EMBER_HUE) / 360 * 256)
        h = h.point(lambda x: (x + turn) % 256)
    s = s.point(lambda x: min(255, round(x * sat)))
    v = v.point(lambda x: min(255, round(x * val)))
    out = Image.merge("HSV", (h, s, v)).convert("RGB")
    dark = img.convert("RGB").convert("HSV").split()[2].point(lambda x: min(255, round(x / 0.16)))
    return Image.composite(out, Image.new("RGB", img.size, bg), dark)


def two_tone(img: Image.Image, outer: tuple, inner: tuple, split: tuple[float, float, float],
             soft: float = 0.02) -> Image.Image:
    """The brackets in one look and Kindle (and the name) in another, blended across a soft seam
    that follows the chevrons' slant."""
    w, h = img.size
    left, right, slant = split
    sw, sh = max(1, w // 4), max(1, h // 4)                 # worked out small, then smoothed up
    mask = Image.new("L", (sw, sh))
    px = []
    for j in range(sh):
        dy = abs((j + 0.5) / sh - 0.5)
        a, b = left + slant * dy, right - slant * dy
        for i in range(sw):
            t = (i + 0.5) / sw
            px.append(round(255 * max(0.0, min(1.0, (t - a) / soft, (b - t) / soft))))
    mask.putdata(px)
    return Image.composite(recolour(img, inner), recolour(img, outer), mask.resize((w, h), Image.BILINEAR))


def themed(name: str, img: Image.Image, kind: str) -> Image.Image:
    look = THEMES[name]
    if isinstance(look, tuple):
        return two_tone(img, LOOKS[look[0]], LOOKS[look[1]], SPLITS[kind])
    return recolour(img, LOOKS[look])


def main() -> None:
    for theme in THEMES:
        out = BRAND / "themes" / theme
        out.mkdir(parents=True, exist_ok=True)
        for name, kind in FILES.items():
            src = Image.open(BRAND / name)
            pic = themed(theme, src, kind)
            if name.endswith(".png"):
                pic.save(out / name)
            else:
                pic.save(out / name, quality=88, optimize=True)
            print(out.relative_to(ROOT) / name)


if __name__ == "__main__":
    main()
