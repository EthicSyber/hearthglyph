"""Colours described, compared and exported: the part of ``hearthglyph colors`` that doesn't need a screen.

    describe("#e04a1a")["oklch"]          # 'oklch(61.4% 0.194 36.5)'
    report(["#e04a1a"], ramp=5, contrast="#1d1815")
    export_palette({"ember": "#e04a1a"}, "gpl")      # a GIMP/Aseprite palette

Built on :mod:`hearthglyph.term.chroma`.
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping, Sequence

from ..errors import HearthValueError
from ..term import chroma

#: Formats :func:`export_palette` writes, by name, with the file extension each usually has.
EXPORTS = {"json": ".json", "css": ".css", "python": ".py", "gpl": ".gpl", "hex": ".hex"}


def _pct(v: float) -> str:
    return f"{v * 100:.0f}%"


def describe(c: Any) -> dict[str, Any]:
    """A colour in every form: hex, rgb, hsl, hsv, oklab, oklch (as CSS-style strings), its
    luminance, its contrast on black and on white, and which of the two text reads best on it."""
    h = chroma.to_hex(*chroma.rgb(c))
    r, g, b = chroma.rgb(h)
    hh, s, l = chroma.to_hsl(h)
    vh, vs, vv = chroma.to_hsv(h)
    L, A, B = chroma.to_oklab(h)
    _, C, H = chroma.to_oklch(h)
    return {
        "hex": h,
        "rgb": f"rgb({r} {g} {b})",
        "hsl": f"hsl({hh:.0f} {_pct(s)} {_pct(l)})",
        "hsv": f"hsv({vh:.0f} {_pct(vs)} {_pct(vv)})",
        "oklab": f"oklab({L * 100:.1f}% {A:.3f} {B:.3f})",
        "oklch": f"oklch({L * 100:.1f}% {C:.3f} {H:.1f})",
        "luminance": round(chroma.luminance(h), 4),
        "on_black": round(chroma.contrast(h, "#000000"), 2),
        "on_white": round(chroma.contrast(h, "#ffffff"), 2),
        "text": chroma.readable(h),
    }


def grade(fg: Any, bg: Any) -> dict[str, Any]:
    """How readable ``fg`` text is on ``bg``: the ratio and each WCAG level, normal and large."""
    ratio = chroma.contrast(fg, bg)
    return {"ratio": round(ratio, 2),
            **{f"{lv}{'_large' if large else ''}": ratio >= chroma.LEVELS[lv][large]
               for lv in chroma.LEVELS for large in (False, True)}}


def _name(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "color"


def export_palette(colors: "Mapping[str, str] | Sequence[str]", fmt: str = "json", title: str = "hearthglyph") -> str:
    """A palette as text: ``json`` (name → hex), ``css`` (custom properties), ``python`` (a
    dict), ``gpl`` (a GIMP palette, which Aseprite and most pixel-art tools read) or ``hex``
    (one per line, as Lospec palettes are shared)."""
    if fmt not in EXPORTS:
        raise HearthValueError(f"unknown export format {fmt!r}", hint=", ".join(EXPORTS))
    items = list(colors.items()) if isinstance(colors, Mapping) else \
        [(f"color_{i + 1}", c) for i, c in enumerate(colors)]
    items = [(_name(k), chroma.to_hex(*chroma.rgb(v))) for k, v in items]
    if fmt == "json":
        return json.dumps(dict(items), indent=2) + "\n"
    if fmt == "css":
        return ":root {\n" + "".join(f"  --{k.replace('_', '-')}: {v};\n" for k, v in items) + "}\n"
    if fmt == "python":
        return "PALETTE = {\n" + "".join(f'    "{k}": "{v}",\n' for k, v in items) + "}\n"
    if fmt == "hex":
        return "".join(v[1:] + "\n" for _, v in items)
    lines = ["GIMP Palette", f"Name: {title}", "Columns: 8", "#"]
    lines += [f"{r:3d} {g:3d} {b:3d}\t{k}" for k, v in items for r, g, b in [chroma.rgb(v)]]
    return "\n".join(lines) + "\n"


def _swatch(c: str, on: bool) -> str:
    if not on:
        return ""
    r, g, b = chroma.rgb(c)
    return f"\x1b[48;2;{r};{g};{b}m    \x1b[0m "


def analyse(color: Any, ramp: int | None = None, harmony: str | None = None, contrast: Any = None,
            simulate: str | None = None) -> dict[str, Any]:
    """Everything the command line can print about one colour, as data."""
    out: dict[str, Any] = describe(color)
    h = out["hex"]
    if ramp:
        out["ramp"] = chroma.ramp(h, ramp)
    if harmony:
        out["harmony"] = {"kind": harmony, "colors": chroma.harmony(h, harmony)}
    if contrast is not None:
        out["contrast"] = {"background": chroma.to_hex(*chroma.rgb(contrast)), **grade(h, contrast)}
    if simulate:
        out["simulated"] = {"vision": simulate, "color": chroma.simulate(h, simulate)}
    return out


def report(colors: Sequence[Any], ramp: int | None = None, harmony: str | None = None, contrast: Any = None,
           simulate: str | None = None, swatches: bool = False) -> str:
    """The command line's text output for each colour (``swatches`` adds coloured blocks, for a terminal)."""
    blocks = []
    for c in colors:
        a = analyse(c, ramp, harmony, contrast, simulate)
        h = a["hex"]
        lines = [f"{_swatch(h, swatches)}{h}   {a['rgb']}   {a['hsl']}   {a['oklch']}",
                 f"  contrast: {a['on_black']}:1 on black, {a['on_white']}:1 on white "
                 f"(text on it reads best in {'black' if a['text'] == '#000000' else 'white'})"]
        if "ramp" in a:
            lines.append("  ramp:     " + "  ".join(_swatch(x, swatches) + x for x in a["ramp"]))
        if "harmony" in a:
            lines.append(f"  {harmony}: " + "  ".join(_swatch(x, swatches) + x for x in a["harmony"]["colors"]))
        if "contrast" in a:
            g = a["contrast"]
            passes = [k.replace("_large", " large") for k in ("AAA", "AA", "AAA_large", "AA_large") if g[k]]
            lines.append(f"  on {g['background']}: {g['ratio']}:1 — "
                         + (f"passes {', '.join(passes)}" if passes else "fails WCAG even for large text"))
        if "simulated" in a:
            lines.append(f"  with {simulate}: {_swatch(a['simulated']['color'], swatches)}{a['simulated']['color']}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


__all__ = ["describe", "grade", "export_palette", "EXPORTS", "analyse", "report"]
