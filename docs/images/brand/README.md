# Brand assets

The hearthglyph mascot is **Kindle**, a small faceted ember with a face, sitting inside the
`< >` of a terminal prompt. Kindling is what gets a fire going, and hearthglyph is what you
build a terminal program on. Kindle's story is in [the lore of Kindle](../../KINDLE.md).

| File | Size | Use |
|---|---|---|
| `banner.jpg` | 2576×1449 | mascot and name together: the full-resolution original |
| `banner-wide.jpg` | 1600×507 | the README header |
| `wordmark.jpg` | 2576×1449 | the name on its own |
| `wordmark-wide.jpg` | 1600×507 | where the mascot would be too small to read |
| `mascot.jpg` | 2576×1449 | the mascot inside the brackets |
| `mascot-wide.jpg` | 1600×507 | the docs index header |
| `mascot-square.jpg` | full size, 1:1 | the mascot inside the brackets, square |
| `mascot-square.png` | 512×512 | the mascot alone, for avatars |
| `icon-512.png`, `icon-128.png` | 512, 128 | app and org icons (mascot with brackets) |
| `social-preview.jpg` | 1280×640 | the GitHub social preview (Settings → General → Social preview) |

The palette matches the default `ember` theme: accent `#ff8c42` on a near-black `#15110f`.

The website has a Kindle for each of its other themes, in `themes/<theme>/` (`icon-128.png`,
`icon-512.png`, `banner-wide.jpg`), and shows the one that goes with the theme it's in: icy blue
for `frost`, old gold for `brass`, silver for `mono`, and for `cyber` a neon magenta Kindle
between cyan brackets, its two colours. They're made from the originals here by
`python scripts/make_brand.py` (with Pillow), which turns the hue and fades the darkest pixels into
each theme's background; run it again after changing an original.

The website's header shows a little kindling flame beside API: hearthglyph's own, drawn in
`scripts/make_site.py` (`KINDLE_MARK`), with the flame in the theme's accent and a pale core. The
PyPI button beside GitHub is hearthglyph's own too (`PYPI_MARK`): a crate of kindling with its
flame rising out, in the header's line style, rather than PyPI's logo.

![Kindle, the hearthglyph mascot](mascot-square.png)
