"""Render the animated GIFs in docs/images/: real frames from the real code, played back.

    pip install pillow fonttools
    python scripts/make_gifs.py              # all of them
    python scripts/make_gifs.py motion chase # just these

Each clip drives a scene headlessly, steps time at a fixed rate and paints every frame's
buffer to an image (backgrounds, block elements and box drawing as shapes, everything else
through a monospace font). Randomness is seeded, so a GIF only changes when the code does.
"""
from __future__ import annotations

import importlib.util
import os
import random
import sys
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
os.environ["HEARTHGLYPH_DATA_DIR"] = tempfile.mkdtemp(prefix="hearthglyph-shots-")   # never touch real saves
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "images"

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover - a dev-only script
    sys.exit("make_gifs.py needs Pillow: pip install pillow fonttools")

from hearthglyph.term import App, Scene  # noqa: E402
from hearthglyph.term.buffer import CONT, Buffer  # noqa: E402
from hearthglyph.term.color import BOLD  # noqa: E402
from hearthglyph.term.export import _BLOCKS, _BOX, _DASHED, _ROUND, _colors, _hex, _mix  # noqa: E402
from hearthglyph.term.theme import current as current_theme  # noqa: E402

FONT_SIZE = 15
CELL_W, CELL_H = 9, 18          # DejaVu Sans Mono at 15px is 9 wide; 18 gives square half-block pixels
PAD, TOP = 12, 28

# Fonts, best first. The first one found is the main font; the rest fill in missing glyphs.
FONT_PATHS = [
    "/System/Library/Fonts/Menlo.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/Library/Fonts/DejaVuSansMono.ttf",
    "C:/Windows/Fonts/consola.ttf",
]
BOLD_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/Library/Fonts/DejaVuSansMono-Bold.ttf",
    "C:/Windows/Fonts/consolab.ttf",
]
FALLBACK_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Apple Symbols.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/usr/share/fonts/opentype/unifont/unifont.otf",
]


def _first(paths: list[str]) -> str | None:
    return next((p for p in paths if Path(p).exists()), None)


class Fonts:
    """The main font plus fallbacks, picking whichever has each glyph."""

    def __init__(self) -> None:
        main = _first(FONT_PATHS)
        if main is None:
            sys.exit("make_gifs.py couldn't find a monospace font (looked for Menlo and DejaVu Sans Mono)")
        self.chain = [(ImageFont.truetype(main, FONT_SIZE), self._cmap(main))]
        bold = _first(BOLD_PATHS)
        self.bold = ImageFont.truetype(bold, FONT_SIZE) if bold else self.chain[0][0]
        for p in FALLBACK_PATHS:
            if Path(p).exists():
                self.chain.append((ImageFont.truetype(p, FONT_SIZE), self._cmap(p)))

    @staticmethod
    def _cmap(path: str) -> set[int] | None:
        try:
            from fontTools.ttLib import TTCollection, TTFont
        except ImportError:
            return None
        font = TTCollection(path).fonts[0] if path.endswith(".ttc") else TTFont(path, lazy=True)
        return set(font.getBestCmap() or {})

    @lru_cache(maxsize=None)
    def pick(self, ch: str, bold: bool) -> ImageFont.FreeTypeFont:
        cp = ord(ch[0])
        for i, (font, cmap) in enumerate(self.chain):
            if cmap is None or cp in cmap:
                return self.bold if bold and i == 0 else font
        return self.chain[0][0]


def _rgb(h: str) -> tuple[int, int, int]:
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


class Painter:
    """Paints Buffers to RGB images, in a window frame like the SVG screenshots."""

    def __init__(self, width: int, height: int, title: str) -> None:
        th = current_theme()
        self.fg0 = _hex(th.text.fg, "#e8e0d4")
        self.bg0 = _hex(th.base.bg, "#15110f")
        self.w, self.h = width, height
        self.size = (width * CELL_W + 2 * PAD, height * CELL_H + 2 * PAD + TOP)
        self.fonts = Fonts()
        frame = Image.new("RGB", self.size, _rgb(self.bg0))
        d = ImageDraw.Draw(frame)
        d.rectangle([0, 0, self.size[0], TOP], fill=_rgb(_mix(self.bg0, "#ffffff", 0.06)))
        for i, col in enumerate(("#ff5f57", "#febc2e", "#28c840")):
            cx, cy = 18 + i * 20, TOP // 2
            d.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], fill=_rgb(col))
        f = self.fonts.chain[0][0]
        tw = d.textlength(title, font=f)
        d.text(((self.size[0] - tw) / 2, TOP / 2), title, font=f, fill=_rgb(_mix(self.fg0, self.bg0, 0.4)), anchor="lm")
        self.frame = frame

    def paint(self, buf: Buffer) -> Image.Image:
        img = self.frame.copy()
        d = ImageDraw.Draw(img)
        ox, oy = PAD, PAD + TOP
        for y in range(min(buf.height, self.h)):
            for x in range(min(buf.width, self.w)):
                ch, st = buf.get(x, y)
                if ch == CONT:
                    continue
                fg, bg = _colors(st, self.fg0, self.bg0)
                x0, y0 = ox + x * CELL_W, oy + y * CELL_H
                wide = x + 1 < buf.width and buf.get(x + 1, y)[0] == CONT
                cw = CELL_W * (2 if wide else 1)
                if bg is not None and bg != self.bg0:
                    d.rectangle([x0, y0, x0 + cw - 1, y0 + CELL_H - 1], fill=_rgb(bg))
                if ch == " " or not ch:
                    continue
                if ch in _BLOCKS:
                    for a, b, c, e in _BLOCKS[ch]:
                        d.rectangle([x0 + round(a * CELL_W), y0 + round(b * CELL_H),
                                     x0 + round(c * CELL_W) - 1, y0 + round(e * CELL_H) - 1], fill=_rgb(fg))
                    continue
                if ch in _BOX or ch in _ROUND or ch in _DASHED:
                    self._box(d, ch, x0, y0, _rgb(fg))
                    continue
                font = self.fonts.pick(ch, bool(st.attrs & BOLD))
                d.text((x0 + cw / 2, y0 + CELL_H / 2), ch, font=font, fill=_rgb(fg), anchor="mm")
        return img

    @staticmethod
    def _box(d: ImageDraw.ImageDraw, ch: str, x: int, y: int, fg: tuple[int, int, int]) -> None:
        cx, cy = x + CELL_W // 2, y + CELL_H // 2
        ends = {"u": (cx, y), "r": (x + CELL_W - 1, cy), "d": (cx, y + CELL_H - 1), "l": (x, cy)}
        if ch in _ROUND:                       # a quarter circle joining the two arms
            r = 4
            a, b = _ROUND[ch]
            sx = 1 if "r" in (a, b) else -1
            sy = 1 if "d" in (a, b) else -1
            ox, oy = cx + sx * r, cy + sy * r       # centre of the arc
            d.line([(ox, cy), ends["r" if sx > 0 else "l"]], fill=fg)
            d.line([(cx, oy), ends["d" if sy > 0 else "u"]], fill=fg)
            start = {(1, 1): 180, (-1, 1): 270, (1, -1): 90, (-1, -1): 0}[(sx, sy)]
            d.arc([ox - r, oy - r, ox + r, oy + r], start, start + 90, fill=fg)
            return
        if ch in _DASHED:
            if _DASHED[ch] == "h":
                for i in range(0, CELL_W, 4):
                    d.line([(x + i, cy), (x + i + 1, cy)], fill=fg)
            else:
                for i in range(0, CELL_H, 5):
                    d.line([(cx, y + i), (cx, y + i + 2)], fill=fg)
            return
        for arm, weight in zip("urdl", _BOX[ch]):
            if not weight:
                continue
            ex, ey = ends[arm]
            if weight == 3:
                for k in (-1, 1):
                    if arm in "ud":
                        d.line([(cx + k, cy), (cx + k, ey)], fill=fg)
                    else:
                        d.line([(cx, cy + k), (ex, cy + k)], fill=fg)
            else:
                d.line([(cx, cy), (ex, ey)], fill=fg, width=2 if weight == 2 else 1)


Step = "str | tuple[str, float]"


def record(name: str, scene: Scene | Callable[[App], None], size: tuple[int, int], script: list,
           title: str, fps: float = 15.0, seed: int = 7, setup: Callable[[App], None] | None = None) -> Path:
    """Run ``script`` and save every frame.

    Script items: ``("wait", seconds)`` records that long; a key spec presses a key and records
    one frame; ``("call", fn)`` runs ``fn(app)`` without recording.
    """
    random.seed(seed)
    app = App(scene, headless=size)
    if setup:
        setup(app)
    painter = Painter(*size, title)
    dt = 1.0 / fps
    frames: list[Image.Image] = []

    def shoot(n: int) -> None:
        for _ in range(n):
            app.step(dt=dt)
            frames.append(painter.paint(app.screen.front))

    app.step(dt=dt)
    for item in script:
        if isinstance(item, tuple) and item[0] == "wait":
            shoot(max(1, round(item[1] * fps)))
        elif isinstance(item, tuple) and item[0] == "call":
            item[1](app)
        else:
            app.feed(item)
            shoot(1)
    path = OUT / f"{name}.gif"
    save(frames, path, fps)
    kb = path.stat().st_size // 1024
    print(f"docs/images/{name}.gif  {len(frames)} frames, {kb} KiB")
    return path


def save(frames: list[Image.Image], path: Path, fps: float) -> None:
    """Quantise to one shared palette (no shimmering between frames) and save a looping GIF."""
    step = max(1, len(frames) // 12)
    sample = Image.new("RGB", (frames[0].width, frames[0].height * len(frames[::step])))
    for i, f in enumerate(frames[::step]):
        sample.paste(f, (0, i * frames[0].height))
    palette = sample.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    out = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    out[0].save(path, save_all=True, append_images=out[1:], duration=round(1000 / fps), loop=0,
                optimize=False, disposal=1)


# ============================================================================= clips
def example(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "examples" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def clip_title() -> None:
    from hearthglyph.games.title import TitleScene
    record("title", TitleScene(), (84, 26), [("wait", 4.0)], "hearthglyph", seed=3)


def clip_motion() -> None:
    record("motion", example("t11_motion").make_scene(), (66, 21),
           [("wait", 2.0), "down", "down", ("wait", 1.6), "down", ("wait", 1.4), "b", ("wait", 1.2)],
           "python examples/t11_motion.py")


def clip_showcase() -> None:
    from hearthglyph.games.showcase import ShowcaseScene
    record("showcase-motion", ShowcaseScene(), (100, 24), ["alt+7", ("wait", 3.5)], "hearthglyph showcase")


def clip_palette() -> None:
    from hearthglyph.games.showcase import ShowcaseScene
    script = [("wait", 0.6), "ctrl+p", ("wait", 0.5)]
    for ch in "reader":
        script += [ch, ("wait", 0.12)]
    script += [("wait", 0.5), "enter", ("wait", 1.2), "ctrl+p", ("wait", 0.4)]
    for ch in "frost":
        script += [ch, ("wait", 0.12)]
    script += [("wait", 0.4), "enter", ("wait", 1.5)]
    record("palette", ShowcaseScene(), (110, 30), script, "hearthglyph showcase", fps=12)


def clip_chase() -> None:
    from hearthglyph.games.chase import ChaseScene
    keys = ["left", ("wait", 0.4), "left", ("wait", 0.4), "up", ("wait", 0.4), "up", ("wait", 0.4),
            "left", ("wait", 0.4), "down", ("wait", 0.6)]
    record("chase", ChaseScene(seed=4), (80, 24), [("wait", 7.2), "enter", ("wait", 0.6)] + keys,
           "hearthglyph chase", fps=12)


def clip_realm() -> None:
    from hearthglyph.realm.ui import Adventure, ExploreScene
    walk = []
    for k in ["left", "left", "left", "up", "up", "up", "up", "right", "right"]:
        walk += [k, ("wait", 0.25)]
    record("realm-walk", ExploreScene(Adventure(7)), (84, 26), [("wait", 0.6)] + walk + [("wait", 0.8)],
           "hearthglyph realm", fps=12)


def clip_battle() -> None:
    from hearthglyph.realm.bestiary import spawn_group
    from hearthglyph.realm.ui import Adventure, BattleScene, ExploreScene

    def setup(app: App) -> None:
        app.step()
        app.push(BattleScene(app.scene.adv, spawn_group(["dragon"])))

    record("realm-battle", ExploreScene(Adventure(7)), (96, 28),
           [("wait", 2.5), "enter", ("wait", 0.4), "enter", ("wait", 2.5)], "hearthglyph realm", fps=12, setup=setup)


CLIPS = {"title": clip_title, "motion": clip_motion, "showcase": clip_showcase, "palette": clip_palette, "chase": clip_chase,
         "realm": clip_realm, "battle": clip_battle}


def main(argv: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    names = argv or list(CLIPS)
    unknown = [n for n in names if n not in CLIPS]
    if unknown:
        sys.exit(f"unknown clip(s): {', '.join(unknown)} (choose from {', '.join(CLIPS)})")
    for n in names:
        t = time.perf_counter()
        CLIPS[n]()
        print(f"  {time.perf_counter() - t:.1f}s")


if __name__ == "__main__":
    main(sys.argv[1:])
