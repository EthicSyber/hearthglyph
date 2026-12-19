"""Sprite files and the sprite editor: ``hearthglyph spriteedit [FILE.json | SPRITE]``.

A sprite file is a palette and one or more frames, each a list of rows where a letter is a
colour from the palette and ``.`` is see-through. Like map files, the rows sit one per line, so a
sprite reads like a picture in any text editor::

    {"format": "hearthglyph-sprite", "version": 1, "key": "lamp", "name": "Lamp", "fps": 2.5,
     "glow": "y",
     "palette": {"y": "#ffd24a", "Y": "#b8862a", "k": "#2a1c14"},
     "frames": [
      [".kk.",
       "kyyk",
       ".YY."]
     ]}

``glow`` names the letters that glow: the outline next to them is a warm ember instead of dark
(see :func:`hearthglyph.realm.art.outline`). ``ramps`` (optional) lists families of shades, each
a string of palette letters from darkest to lightest (``["rRH", "Ssl"]``); the editor's shading
brush steps along them. :func:`register_sprite` adds a sprite to the game's
art, and the editor can open any sprite the game already has.

The editor paints with :class:`~hearthglyph.term.GridEditor` (lines, shapes, fill, spray, mirror
painting, picking a colour up, undo and redo) and keeps a palette you can add to and change. It
shades with :mod:`hearthglyph.term.chroma`: ``t`` makes light and shadow tones of a colour, and
``+``/``-`` (or the mouse, as a shading brush) step pixels lighter or darker along their ramp.
It has animation frames with onion skin (``u`` shows the frame before, faintly), flips and
shifts across every frame, and a live preview at real size, outlined or not, on different
grounds, and as colour-blind players see it. "Copy as Python" puts the ``sprite(...)`` code for
it on the clipboard.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..errors import (CorruptSaveError, HearthErrorGroup, HearthglyphException, HearthValueError, SaveVersionError,
                      StorageError, ValidationError)
from ..term import (App, Command, GridEditor, Key, Rect, Scene, Style, Surface, alert, ask_text, confirm,
                    draw_pixels, key_hints, open_palette, panel, pick_file, current_theme as theme)
from ..term import chroma
from ..term.chrome import Chrome
from ..term.store import atomic_write
from ..term.width import truncate
from . import art

if TYPE_CHECKING:
    from ..term.image import Image

FORMAT = "hearthglyph-sprite"
VERSION = 1
#: Letters a palette can use, in the order new colours take them.
LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
MAX_SIZE = 64
MAX_FRAMES = 16
CLEAR = "."
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
#: Grounds the preview can stand on.
GROUNDS = [("dark", "#1d1815"), ("grass", "#3e7a2e"), ("stone", "#5a5652"), ("sand", "#d8c08a"), ("snow", "#eef2f6")]


# ======================================================================= the format
def blank_sprite(width: int = 12, height: int = 16, key: str = "untitled") -> dict[str, Any]:
    """An empty sprite with a small starting palette."""
    return {"format": FORMAT, "version": VERSION, "key": key, "name": key.replace("_", " ").title(), "fps": 2.5,
            "glow": "", "palette": {"k": "#1a1210", "s": "#f2c29a", "S": "#c98a64", "r": "#e04a1a",
                                    "R": "#9a2414", "w": "#f4f0e8"},
            "frames": [[CLEAR * width for _ in range(height)]]}


def sprite_data(key: str, large: bool = False) -> dict[str, Any]:
    """A sprite the game already has (``art.SPRITES``, or a townsperson's close-up from
    ``mapart.PEOPLE`` as ``"people:bram"``) as sprite-file data."""
    if key.startswith("people:"):
        from .mapart import PEOPLE
        look = key.split(":", 1)[1]
        if look not in PEOPLE:
            raise HearthValueError(f"there's nobody called {look!r}", hint=f"one of {', '.join(PEOPLE)}")
        pal, drawings = PEOPLE[look]
        frames, palette, glow, name = [drawings[max(drawings)]], pal, "", look.title()
    else:
        if key not in art.SPRITES:
            raise HearthValueError(f"no sprite called {key!r}", hint="art.SPRITES has every sprite's name")
        frames = list(art.LARGE[key] if large and key in art.LARGE else art.SPRITES[key])
        palette, glow, name = art.palette(key, large), art.GLOW.get(key, ""), key.replace("_", " ").title()
    width = max(len(r) for f in frames for r in f)
    frames = [[r.replace(" ", CLEAR).ljust(width, CLEAR) for r in f] for f in frames]
    used = {ch for f in frames for r in f for ch in r} - {CLEAR}
    return {"format": FORMAT, "version": VERSION, "key": key.replace("people:", ""), "name": name,
            "fps": 2.5, "glow": "".join(ch for ch in glow if ch in used),
            "palette": {k: v for k, v in palette.items() if k in used}, "frames": frames}


def check_sprite(data: Any) -> list[str]:
    """What's wrong with sprite data (an empty list if nothing)."""
    out: list[str] = []
    if not isinstance(data, dict):
        return ["a sprite is a JSON object"]
    key = data.get("key")
    if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", key):
        out.append(f"key {key!r} should be lower-case letters, digits and _ (like \"lamp\")")
    pal = data.get("palette")
    if not isinstance(pal, dict) or not pal:
        out.append("the palette needs at least one colour")
        pal = {}
    for k, v in pal.items():
        if len(k) != 1 or k not in LETTERS:
            out.append(f"palette key {k!r} should be one letter or digit")
        if not isinstance(v, str) or not _HEX.match(v):
            out.append(f"colour {k!r} is {v!r}; colours look like #ff8c42")
    frames = data.get("frames")
    if not isinstance(frames, list) or not frames:
        return out + ["a sprite needs at least one frame"]
    if len(frames) > MAX_FRAMES:
        out.append(f"{len(frames)} frames is too many (at most {MAX_FRAMES})")
    size = None
    for i, f in enumerate(frames, 1):
        if not isinstance(f, list) or not f or not all(isinstance(r, str) for r in f):
            out.append(f"frame {i} should be a list of rows (strings)")
            continue
        widths = {len(r) for r in f}
        if len(widths) > 1:
            out.append(f"frame {i}'s rows aren't all the same width")
            continue
        here = (widths.pop(), len(f))
        if not (1 <= here[0] <= MAX_SIZE and 1 <= here[1] <= MAX_SIZE):
            out.append(f"frame {i} is {here[0]}×{here[1]}; sprites are 1×1 to {MAX_SIZE}×{MAX_SIZE}")
        if size is None:
            size = here
        elif here != size:
            out.append(f"frame {i} is {here[0]}×{here[1]} but frame 1 is {size[0]}×{size[1]}")
        unknown = sorted({ch for r in f for ch in r} - set(pal) - {CLEAR})
        if unknown:
            out.append(f"frame {i} uses {', '.join(repr(c) for c in unknown)}, which aren't in the palette")
    fps = data.get("fps", 2.5)
    if not isinstance(fps, (int, float)) or not 0 < fps <= 30:
        out.append(f"fps {fps!r} should be a number above 0, up to 30")
    if not isinstance(data.get("glow", ""), str):
        out.append("glow should be a string of palette letters, like \"FfO\"")
    ramps = data.get("ramps", [])
    if not isinstance(ramps, list) or not all(isinstance(r, str) for r in ramps):
        out.append("ramps should be a list of strings of palette letters, darkest first, like [\"rRH\"]")
    else:
        for r in ramps:
            if len(r) < 2 or len(set(r)) != len(r) or not set(r) <= set(pal):
                out.append(f"ramp {r!r} should be two or more different palette letters")
    return out


def parse_sprite(data: Any, name: str = "sprite") -> dict[str, Any]:
    """Check sprite data and fill in defaults.

    :raises CorruptSaveError: it isn't a sprite file
    :raises SaveVersionError: it's from a newer version
    :raises HearthErrorGroup: it has problems (each a :class:`~hearthglyph.errors.ValidationError`)
    """
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise CorruptSaveError(f"{name} isn't a hearthglyph sprite", hint=f'it needs "format": "{FORMAT}"')
    if not isinstance(data.get("version"), int) or data["version"] > VERSION:
        raise SaveVersionError(f"{name} is from a newer version (sprite format {data.get('version')})")
    data = {"fps": 2.5, "glow": "", "ramps": [], **data}
    data.setdefault("name", str(data.get("key", "sprite")).replace("_", " ").title())
    problems = check_sprite(data)
    if problems:
        raise HearthErrorGroup(f"{name} has {len(problems)} problem{'s' * (len(problems) > 1)}",
                               [ValidationError(p) for p in problems])
    return data


def dumps_sprite(data: dict[str, Any]) -> str:
    """Sprite data as JSON with one row per line."""
    head = {k: v for k, v in data.items() if k not in ("palette", "frames")}
    pal = json.dumps(data["palette"], ensure_ascii=False)
    frames = ",\n  ".join("[" + ",\n   ".join(json.dumps(r) for r in f) + "]" for f in data["frames"])
    return json.dumps(head, ensure_ascii=False)[:-1] + f',\n "palette": {pal},\n "frames": [\n  {frames}\n ]\n}}\n'


def save_sprite(path: "str | Path", data: dict[str, Any]) -> Path:
    """Write a sprite file safely (the old file stays until the new one is complete)."""
    problems = check_sprite(data)
    if problems:
        raise HearthErrorGroup("the sprite can't be saved", [ValidationError(p) for p in problems])
    return atomic_write(Path(path), dumps_sprite(data))


def load_sprite(path: "str | Path") -> dict[str, Any]:
    """Read and check a sprite file (raises like :func:`parse_sprite`, or
    :class:`~hearthglyph.errors.StorageError` if it can't be read)."""
    path = Path(path)
    try:
        text = path.read_text("utf-8")
    except OSError as e:
        raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
    try:
        data = json.loads(text)
    except ValueError as e:
        raise CorruptSaveError(f"{path.name} isn't valid JSON", cause=e, path=str(path)) from e
    return parse_sprite(data, path.name)


def register_sprite(data: dict[str, Any]) -> str:
    """Add a sprite (file data) to the game's art under its key, so code can use it like any
    other: as a combatant's battle art (``Combatant.sprite``), an entity's ``data["sprite"]`` on
    the map, or a portrait. Returns the key."""
    data = parse_sprite({"format": FORMAT, "version": VERSION, **data})
    art.sprite(data["key"], *[list(f) for f in data["frames"]], palette=dict(data["palette"]))
    if data.get("glow"):
        art.GLOW[data["key"]] = data["glow"]
    else:
        art.GLOW.pop(data["key"], None)
    return data["key"]


def python_source(data: dict[str, Any]) -> str:
    """The code that registers this sprite with :func:`~hearthglyph.realm.art.sprite`."""
    key = data["key"]
    name = key.upper() + "_PALETTE"
    items = [f'"{k}": "{v}"' for k, v in data["palette"].items()]
    lines = [f"{name} = {{"] + ["    " + ", ".join(items[i:i + 4]) + "," for i in range(0, len(items), 4)] + ["}"]
    frames = ", ".join("[\n" + "".join(f'    "{r}",\n' for r in f) + "]" for f in data["frames"])
    lines.append(f'sprite("{key}", {frames}, palette={name})')
    if data.get("glow"):
        lines.append(f'GLOW["{key}"] = "{data["glow"]}"')
    return "\n".join(lines) + "\n"


# ======================================================================= the editor
# ------------------------------------------------------------------ PNG
def sprite_image(data: dict[str, Any], frame: int | None = None, scale: int = 1) -> "Image":
    """The sprite as an :class:`~hearthglyph.term.image.Image`: one ``frame``, or every frame
    side by side (a sheet) when ``frame`` is None; each pixel ``scale``×``scale``."""
    from ..term.image import Image
    frames = data["frames"] if frame is None else [data["frames"][frame]]
    w = max((len(r) for f in frames for r in f), default=0)
    h = max((len(f) for f in frames), default=0)
    sheet = Image(w * len(frames), h)
    for i, rows in enumerate(frames):
        sheet.paste(Image.from_sprite(rows, data["palette"], clear=CLEAR + " "), i * w, 0)
    return sheet.scaled(scale) if scale > 1 else sheet


def export_png(data: dict[str, Any], path: "str | Path", frame: int | None = None, scale: int = 1) -> Path:
    """Save the sprite as a PNG: one ``frame``, or a sheet of every frame side by side."""
    if not 1 <= scale <= 32:
        raise HearthValueError("the scale is a whole number from 1 to 32")
    return sprite_image(data, frame, scale).save(path)


def sprite_from_image(img: "Image", key: str = "imported", frame_width: int | None = None,
                      max_colors: int = 32, shrink: bool = True) -> dict[str, Any]:
    """Sprite data from a picture. ``frame_width`` cuts a sheet into frames (left to right);
    colours are reduced to ``max_colors`` (see :func:`~hearthglyph.term.image.quantize`), and
    pixels less than half opaque become clear. A picture bigger than a sprite can be is shrunk
    to fit (unless ``shrink`` is False, which raises instead). Pixel art saved blown up (every
    pixel a 4×4 or 8×8 block) comes back at its own size first."""
    from ..term.image import quantize
    if not 1 <= max_colors <= len(LETTERS):
        raise HearthValueError(f"a sprite can have 1 to {len(LETTERS)} colours")
    k = img.block_size()
    if k > 1 and (frame_width is None or frame_width % k == 0):
        img = img.unscaled()
        frame_width = frame_width // k if frame_width else None
    fw = frame_width or img.width
    if fw < 1 or img.width % fw:
        raise HearthValueError(f"a {img.width}-pixel-wide picture doesn't split into frames {fw} wide",
                               hint="give a width it divides into exactly")
    count = img.width // fw
    if count > MAX_FRAMES:
        raise HearthValueError(f"that's {count} frames; a sprite has at most {MAX_FRAMES}")
    frames = [img.crop(i * fw, 0, fw, img.height) for i in range(count)]
    if fw > MAX_SIZE or img.height > MAX_SIZE:
        if not shrink:
            raise HearthValueError(f"{fw}×{img.height} is bigger than a sprite can be ({MAX_SIZE}×{MAX_SIZE})")
        k = MAX_SIZE / max(fw, img.height)
        frames = [f.resized(max(1, int(fw * k)), max(1, int(img.height * k))) for f in frames]
    from ..term.image import Image
    sheet = Image(sum(f.width for f in frames), frames[0].height)
    for i, f in enumerate(frames):
        sheet.paste(f, i * f.width, 0)
    colours, idx = quantize(sheet, max_colors)
    letters = LETTERS[:len(colours)]
    palette = {letters[i]: "#{:02x}{:02x}{:02x}".format(*c) for i, c in enumerate(colours)}
    w = frames[0].width
    out = []
    for i in range(len(frames)):
        rows = []
        for y in range(sheet.height):
            row = idx[y * sheet.width + i * w: y * sheet.width + (i + 1) * w]
            rows.append("".join(CLEAR if v is None else letters[v] for v in row))
        out.append(rows)
    data = blank_sprite(w, sheet.height, key=_key_from(key) or "imported")
    data["palette"], data["frames"] = palette, out
    return data


def import_png(path: "str | Path", frame_width: int | None = None, max_colors: int = 32) -> dict[str, Any]:
    """Sprite data from a PNG or GIF file (a GIF's frames become the sprite's frames, unless
    ``frame_width`` cuts its first picture into frames instead)."""
    from ..term.image import Image, load_frames
    p = Path(path)
    pictures = load_frames(p)
    if len(pictures) > 1 and frame_width is None:
        first = pictures[0][0]
        pictures = pictures[:MAX_FRAMES]
        sheet = Image(first.width * len(pictures), first.height)
        for i, (img, _) in enumerate(pictures):
            sheet.paste(img, i * first.width, 0)
        data = sprite_from_image(sheet, p.stem, first.width, max_colors)
        delay = pictures[0][1] or 0.4
        data["fps"] = round(min(30.0, max(0.5, 1 / delay)), 1)
        return data
    return sprite_from_image(pictures[0][0], p.stem, frame_width, max_colors)


def _key_from(text: str) -> str:
    k = re.sub(r"[^a-z0-9_]+", "_", text.strip().lower()).strip("_")
    return k if k[:1].isalpha() else "sprite"


def _scale(text: str) -> int:
    try:
        n = int(text.strip())
    except ValueError:
        raise HearthValueError("a whole number, like 8") from None
    if not 1 <= n <= 32:
        raise HearthValueError("1 to 32")
    return n


def _frame_width(text: str) -> int | None:
    if not text.strip():
        return None
    try:
        n = int(text.strip())
    except ValueError:
        raise HearthValueError("a whole number of pixels, or empty") from None
    if n < 1:
        raise HearthValueError("at least 1")
    return n


def _size(text: str) -> tuple[int, int]:
    try:
        w, h = (int(v) for v in text.lower().replace(" ", "").split("x"))
    except ValueError:
        raise HearthValueError("type a size like 12x16") from None
    if not (1 <= w <= MAX_SIZE and 1 <= h <= MAX_SIZE):
        raise HearthValueError(f"sprites are 1×1 to {MAX_SIZE}×{MAX_SIZE}")
    return w, h


def _colour(text: str) -> tuple[str | None, str]:
    """``"#ff8c42"`` or ``"q #ff8c42"`` (a letter, then the colour)."""
    parts = text.split()
    letter = None
    if len(parts) == 2:
        letter, text = parts
        if len(letter) != 1 or letter not in LETTERS:
            raise HearthValueError("the letter is one of a-z, A-Z or 0-9")
    text = text.strip().lower()
    if not text.startswith("#"):
        text = "#" + text
    if len(text) == 4:
        text = "#" + "".join(c * 2 for c in text[1:])
    if not _HEX.match(text):
        raise HearthValueError("type a colour like #ff8c42 (or q #ff8c42 to pick its letter)")
    return letter, text


class SpriteEditor(Scene):
    """Edit one sprite. Give a ``path`` (a sprite file), the ``key`` of one of the game's sprites,
    or ``data``; a new sprite otherwise."""
    mouse_moves = True                         # the toolbar's tooltips follow the mouse

    def __init__(self, path: "str | Path | None" = None, data: dict[str, Any] | None = None,
                 key: str | None = None):
        self.path: Path | None = None
        self.open_error: str | None = None
        self.grid = GridEditor(1, 1, CLEAR, render=self._render, cell_width=2)
        self.grid.focused = True
        self.chrome = Chrome(self.commands,
                             order=["File", "Edit", "Paint", "Colours", "Shading", "Frames", "Change", "Preview"],
                             tools=[("Open…", "⌂"), ("Save", "↓"), "|", ("Undo", "↶"), ("Redo", "↷"), "|",
                                    ("Choose a colour", "◧"), "|", ("Previous frame", "◂"), ("Next frame", "▸"),
                                    ("Copy this frame", "⧉"), ("Onion skin", "◐"), "|",
                                    ("Flip left-right", "⇋"), ("Flip upside down", "⇵"), "|",
                                    ("Play / pause", "▶"), ("Walk in the preview", "♙"),
                                    ("Outline in the preview", "▢")],
                             context=self._context)
        self.palette: dict[str, str] = {}
        self.frames: list[list[str]] = []
        self.cur = 0
        self.meta: dict[str, Any] = {}
        self.clock = 0.0
        self.playing = True
        self.outline = False
        self.ground = 0
        self.onion = False
        self.walk = False                        # the preview walks (art.walk_cycle of the frame)
        self.vision: str | None = None             # preview as a colour-blind player sees it
        if path is not None and not Path(path).exists():
            self._use(blank_sprite(key=_key_from(Path(path).stem)), Path(path))      # a new file
        elif path is not None:
            self.open(Path(path), quiet=True)
        elif key is not None:
            self._use(sprite_data(key))
        else:
            self._use(data or blank_sprite())

    # ------------------------------------------------------------ state
    def _use(self, data: dict[str, Any], path: Path | None = None) -> None:
        self.palette = dict(data["palette"])
        self.frames = [list(f) for f in data["frames"]]
        self.meta = {k: data.get(k) for k in ("key", "name", "fps", "glow")}
        self.meta["fps"] = self.meta["fps"] or 2.5
        self.meta["glow"] = self.meta["glow"] or ""
        self.meta["ramps"] = tuple(data.get("ramps") or ())
        self.cur = 0
        self.grid.load([list(r) for r in self.frames[0]])
        self.grid.history.mark_saved()
        self.grid.brush = next(iter(self.palette), CLEAR)
        self.path = path

    def _store(self) -> None:
        self.frames[self.cur] = ["".join(r) for r in self.grid.rows()]

    def data(self) -> dict[str, Any]:
        """The sprite as sprite-file data."""
        self._store()
        meta = {**self.meta, "ramps": [r for r in self.meta.get("ramps", ()) if set(r) <= set(self.palette)]}
        if not meta["ramps"]:
            del meta["ramps"]
        return {"format": FORMAT, "version": VERSION, **meta, "palette": dict(self.palette),
                "frames": [list(f) for f in self.frames]}

    def _state(self, store: bool = True) -> tuple:
        if store:
            self._store()
        return tuple(tuple(f) for f in self.frames), tuple(self.palette.items()), self.cur, tuple(self.meta.items())

    def _restore(self, st: tuple) -> None:
        frames, pal, cur, meta = st
        self.frames, self.palette, self.cur, self.meta = [list(f) for f in frames], dict(pal), cur, dict(meta)
        self.grid.load([list(r) for r in self.frames[cur]], keep_history=True)
        if self.grid.brush != CLEAR and self.grid.brush not in self.palette:
            self.grid.brush = next(iter(self.palette), CLEAR)

    def change(self, label: str, fn) -> None:
        """Run ``fn`` (which changes frames, palette, current frame or properties) as one undoable step."""
        before = self._state()
        fn()
        after = self._state(store=False)           # the canvas still shows the old state
        if after != before:
            self._restore(after)
            self.grid.history.record(label, lambda: self._restore(after), lambda: self._restore(before))

    @property
    def dirty(self) -> bool:
        return self.grid.history.dirty

    @property
    def size(self) -> tuple[int, int]:
        return self.grid.width, self.grid.height

    # ------------------------------------------------------------ colours
    def colours(self) -> list[str]:
        """The brushes in order: see-through first, then the palette."""
        return [CLEAR] + list(self.palette)

    def step_colour(self, d: int) -> None:
        self.shading_brush(None)
        cs = self.colours()
        i = cs.index(self.grid.brush) if self.grid.brush in cs else 0
        self.grid.brush = cs[(i + d) % len(cs)]

    def add_colour(self, text: str) -> str:
        """Add a colour (``"#ff8c42"``, or ``"q #ff8c42"`` to choose its letter); it becomes the brush."""
        letter, hexa = _colour(text)
        if letter is None:
            letter = next((c for c in LETTERS if c not in self.palette), None)
            if letter is None:
                raise HearthValueError("the palette is full")
        self.change(f"colour {letter}", lambda: self.palette.__setitem__(letter, hexa))
        self.grid.brush = letter
        return letter

    def set_colour(self, letter: str, text: str) -> None:
        _l, hexa = _colour(text)
        self.change(f"colour {letter}", lambda: self.palette.__setitem__(letter, hexa))

    def remove_colour(self, letter: str) -> None:
        """Take a colour out of the palette; its pixels become see-through."""
        def go():
            self._store()
            self.frames = [[r.replace(letter, CLEAR) for r in f] for f in self.frames]
            del self.palette[letter]
        self.change(f"remove colour {letter}", go)

    def used(self, letter: str) -> int:
        self._store()
        return sum(r.count(letter) for f in self.frames for r in f)

    # ------------------------------------------------------------ shading
    def add_tones(self, n: int = 3) -> list[str]:
        """Make ``n`` shades of the brush colour (with :func:`~hearthglyph.term.chroma.ramp`): it
        stays in the middle, darker ones go before it in the palette and lighter ones after, and
        the family is remembered as a ramp for shading. Returns the letters, darkest first."""
        k = self.grid.brush
        if k == CLEAR or k not in self.palette:
            self.app.toast("Choose a colour to shade first", "warn", 2)
            return []
        shades = chroma.ramp(self.palette[k], n, spread=0.28 if n <= 3 else 0.42)
        mid = n // 2
        taken = set(self.palette)
        letters, new = [], {}
        for i, col in enumerate(shades):
            if i == mid:
                letters.append(k)
                continue
            same = next((x for x, v in self.palette.items() if v == col and x != k), None)
            letter = same or next((c for c in LETTERS if c not in taken), None)
            if letter is None:
                self.app.toast("The palette is full", "warn", 2)
                return []
            taken.add(letter)
            new[letter] = col
            letters.append(letter)

        def go():
            pal = {}
            for x, v in self.palette.items():
                if x == k:
                    for y in letters:
                        pal[y] = v if y == k else new.get(y, self.palette.get(y))
                elif x not in letters:
                    pal[x] = v
            self.palette = pal
            ramps = [r for r in self.meta.get("ramps", ()) if not set(r) & set(letters)]
            self.meta["ramps"] = tuple(ramps) + ("".join(letters),)
        self.change(f"shades of {k}", go)
        return letters

    def ramp_of(self, letter: str) -> str | None:
        """The ramp (darkest first) ``letter`` belongs to, if one is known."""
        return next((r for r in self.meta.get("ramps", ()) if letter in r), None)

    def shade_of(self, letter: str, d: int) -> str:
        """The next lighter (``d=1``) or darker (``d=-1``) shade of ``letter``: along its ramp, or
        else the closest palette colour of the same hue that's lighter or darker. Unchanged at
        the end of a ramp, for see-through, or if there's nothing to step to."""
        if letter == CLEAR or letter not in self.palette:
            return letter
        ramp = self.ramp_of(letter)
        if ramp:
            i = ramp.index(letter) + d
            return ramp[i] if 0 <= i < len(ramp) else letter
        L, a, b = chroma.to_oklab(self.palette[letter])
        best = None
        for k, v in self.palette.items():
            if k == letter or self.ramp_of(k):
                continue
            L2, a2, b2 = chroma.to_oklab(v)
            if (L2 - L) * d <= 0.015 or math.hypot(a2 - a, b2 - b) > 0.06:
                continue
            if best is None or abs(L2 - L) < best[0]:
                best = (abs(L2 - L), k)
        return best[1] if best else letter

    def shade_here(self, d: int) -> int:
        """Shade the pixel under the cursor (and its reflections) a step lighter or darker."""
        return self.grid.paint_many([(self.grid.x, self.grid.y)], None, "lighter" if d > 0 else "darker",
                                    fn=lambda v: self.shade_of(v, d))

    def shading_brush(self, d: int | None) -> None:
        """Make the mouse (and space, shapes and spray) shade lighter (1) or darker (-1); None paints again."""
        if d is None:
            self.grid.brush_fn, self.grid.brush_fn_label = None, ""
        else:
            self.grid.brush_fn = lambda v: self.shade_of(v, d)
            self.grid.brush_fn_label = "shading lighter" if d > 0 else "shading darker"

    def adjust_colour(self, how: str) -> None:
        """Change the brush colour itself (every pixel using it changes): ``lighten``, ``darken``,
        ``saturate``, ``desaturate``, ``warm`` or ``cool``."""
        k = self.grid.brush
        if k == CLEAR:
            self.app.toast("See-through has no colour to change", "warn", 2)
            return
        self.set_colour(k, getattr(chroma, how)(self.palette[k]))

    def next_vision(self) -> None:
        order = (None,) + chroma.VISION
        self.vision = order[(order.index(self.vision) + 1) % len(order)]

    # ------------------------------------------------------------ frames
    def goto(self, i: int) -> None:
        i %= len(self.frames)
        if i != self.cur:
            self.change(f"frame {i + 1}", lambda: setattr(self, "cur", i))

    def duplicate_frame(self) -> None:
        if len(self.frames) >= MAX_FRAMES:
            self.app.toast(f"At most {MAX_FRAMES} frames", "warn", 2)
            return

        def go():
            self.frames.insert(self.cur + 1, list(self.frames[self.cur]))
            self.cur += 1
        self.change("copy frame", go)

    def blank_frame(self) -> None:
        if len(self.frames) >= MAX_FRAMES:
            self.app.toast(f"At most {MAX_FRAMES} frames", "warn", 2)
            return
        w, h = self.size

        def go():
            self.frames.insert(self.cur + 1, [CLEAR * w for _ in range(h)])
            self.cur += 1
        self.change("new frame", go)

    def delete_frame(self) -> None:
        if len(self.frames) == 1:
            self.app.toast("A sprite needs one frame", "warn", 2)
            return

        def go():
            del self.frames[self.cur]
            self.cur = min(self.cur, len(self.frames) - 1)
        self.change("delete frame", go)

    def move_frame(self, d: int) -> None:
        j = self.cur + d
        if not 0 <= j < len(self.frames):
            return

        def go():
            self.frames[self.cur], self.frames[j] = self.frames[j], self.frames[self.cur]
            self.cur = j
        self.change("move frame", go)

    # -------------------------------------------------------- transforms
    def _every_frame(self, label: str, fn) -> None:
        def go():
            self._store()
            self.frames = [fn(list(f)) for f in self.frames]
        self.change(label, go)

    def flip(self, horizontal: bool = True) -> None:
        """Mirror every frame left to right (or top to bottom)."""
        self._every_frame("flip", (lambda f: [r[::-1] for r in f]) if horizontal else (lambda f: f[::-1]))

    def shift(self, dx: int, dy: int) -> None:
        """Move the drawing in every frame (what falls off one side comes back on the other)."""
        def move(f):
            w, h = len(f[0]), len(f)
            return ["".join(f[(y - dy) % h][(x - dx) % w] for x in range(w)) for y in range(h)]
        self._every_frame("shift", move)

    def resize(self, width: int, height: int, anchor: str = "bottom") -> None:
        """Change the size of every frame. New space is see-through; the drawing keeps its
        bottom middle (so feet stay on the ground) unless ``anchor`` is ``"top-left"``."""
        def fit(f):
            w, h = len(f[0]), len(f)
            ox = 0 if anchor == "top-left" else (width - w) // 2
            oy = 0 if anchor == "top-left" else height - h
            return ["".join(f[y - oy][x - ox] if 0 <= y - oy < h and 0 <= x - ox < w else CLEAR
                            for x in range(width)) for y in range(height)]
        self._every_frame(f"resize to {width}×{height}", fit)

    def set_meta(self, **changes: Any) -> None:
        self.change("properties", lambda: self.meta.update(changes))

    # ------------------------------------------------------------ dialogs
    def choose_colour(self) -> None:
        def make(k):
            hint = "see-through" if k == CLEAR else self.palette[k]
            return Command(f"{k}  {hint}", lambda: (self.shading_brush(None), setattr(self.grid, "brush", k)),
                           group="Colour",
                           hint=f"{self.used(k)} px" if k != CLEAR else "")
        open_palette(self.app, [make(k) for k in self.colours()], placeholder="Colour to paint with…")

    def ask_add_colour(self) -> None:
        ask_text(self.app, "New colour", "A colour like #ff8c42 (or q #ff8c42 to pick its letter)",
                 self.add_colour, validate=lambda t: _colour(t))

    def ask_edit_colour(self) -> None:
        k = self.grid.brush
        if k == CLEAR:
            self.app.toast("See-through has no colour to change", "warn", 2)
            return
        ask_text(self.app, f"Colour {k}", "New colour", lambda t: self.set_colour(k, t), value=self.palette[k],
                 validate=lambda t: _colour(t))

    def ask_remove_colour(self) -> None:
        k = self.grid.brush
        if k == CLEAR:
            return
        n = self.used(k)
        if n:
            confirm(self.app, f"Remove {k}", f"{n} pixel{'s' * (n > 1)} use {k}; they'll become see-through.",
                    lambda: self.remove_colour(k), yes="Remove", no="Keep it")
        else:
            self.remove_colour(k)

    def ask_resize(self) -> None:
        ask_text(self.app, "Resize", "New size (width x height); the drawing keeps its feet on the ground",
                 lambda t: self.resize(*_size(t)), value=f"{self.size[0]}x{self.size[1]}", validate=_size)

    def ask_properties(self) -> None:
        def key(text):
            k = re.sub(r"[^a-z0-9_]+", "_", text.strip().lower()).strip("_")
            if not k or not k[0].isalpha():
                raise HearthValueError("start with a letter, like lamp or old_lamp")
            return k

        def named(text):
            k = key(text)
            ask_text(self.app, "Sprite", "Letters that glow (their outline is warm), or nothing",
                     lambda g: self.set_meta(key=k, name=text.strip(), glow="".join(
                         dict.fromkeys(c for c in g if c in self.palette))), value=self.meta.get("glow", ""))
        ask_text(self.app, "Sprite", "Its name (the key is made from it)", named, value=self.meta.get("name") or "",
                 validate=key)

    def ask_fps(self) -> None:
        def fps(text):
            try:
                v = float(text)
            except ValueError:
                raise HearthValueError("type a number, like 2.5") from None
            if not 0 < v <= 30:
                raise HearthValueError("above 0, up to 30")
            return v
        ask_text(self.app, "Speed", "Frames per second", lambda t: self.set_meta(fps=fps(t)),
                 value=str(self.meta.get("fps", 2.5)), validate=fps)

    def copy_python(self) -> None:
        self.app.copy(python_source(self.data()))
        self.app.toast("Copied the sprite(...) code", "good", 2)

    # ------------------------------------------------------------- files
    def open(self, path: Path, quiet: bool = False) -> None:
        try:
            data = load_sprite(path)
        except HearthglyphException as e:
            msg = e.describe() if not hasattr(e, "leaves") else e.message + ":\n\n" + "\n".join(
                f"• {x.message}" for x in e.leaves())
            if quiet or not getattr(self, "app", None):
                self._use(blank_sprite())
                self.open_error = msg
                return
            alert(self.app, "Couldn't open", msg)
            return
        self._use(data, path)

    def open_game_sprite(self) -> None:
        from .mapart import PEOPLE
        cmds = [Command(k, (lambda k=k: self._unless_dirty(lambda: self._use(sprite_data(k)))), group="Sprite",
                        hint="{}×{}".format(*art.size(k))) for k in sorted(art.SPRITES)]
        cmds += [Command(f"{k} (large)", (lambda k=k: self._unless_dirty(lambda: self._use(sprite_data(k, True)))),
                         group="Sprite") for k in sorted(art.LARGE) if art.LARGE[k] != art.SPRITES[k]]
        cmds += [Command(f"{k} (townsperson)", (lambda k=k: self._unless_dirty(
            lambda: self._use(sprite_data("people:" + k)))), group="People") for k in PEOPLE]
        open_palette(self.app, cmds, placeholder="Open one of the game's sprites…")

    def choose_file(self) -> None:
        self._unless_dirty(lambda: pick_file(self.app, self.path.parent if self.path else Path.cwd(),
                                             patterns=["*.json"], on_pick=lambda p: self.open(p)))

    def save(self, then=None) -> None:
        if self.path is None:
            pick_file(self.app, Path.cwd(), mode="save", name=f"{self.meta.get('key') or 'sprite'}.json",
                      on_pick=lambda p: (setattr(self, "path", p), self.save(then)))
            return
        try:
            save_sprite(self.path, self.data())
        except HearthglyphException as e:
            alert(self.app, "Not saved", e.describe() if not hasattr(e, "leaves")
                  else "Fix these first:\n\n" + "\n".join(f"• {x.message}" for x in e.leaves()))
            return
        self.grid.history.mark_saved()
        self.app.toast(f"Saved {self.path.name}", "good", 2)
        if then:
            then()

    def export_png(self) -> None:
        """Ask for a scale and a file, then save this frame (or every frame as a sheet) as a PNG."""
        def go(choice: str):
            frame = self.cur if choice == "frame" else None

            def scaled(text: str) -> None:
                scale = _scale(text)
                base = self.meta.get("key") or "sprite"
                name = f"{base}.png" if frame is None else f"{base}-{self.cur + 1}.png"
                where = self.path.parent if self.path else Path.cwd()

                def save(p: Path) -> None:
                    try:
                        export_png(self.data(), p, frame, scale)
                    except HearthglyphException as e:
                        alert(self.app, "Not exported", e.describe())
                        return
                    self.app.toast(f"Saved {p.name}", "good", 2)
                pick_file(self.app, where, mode="save", name=name, on_pick=save)
            ask_text(self.app, "Export as PNG", "How big is each pixel? (1 = actual size)", scaled, value="8",
                     validate=_scale)
        if len(self.frames) == 1:
            go("frame")
            return
        open_palette(self.app, [Command("This frame", lambda: go("frame"), group="Export"),
                                Command(f"Every frame, side by side ({len(self.frames)})", lambda: go("sheet"),
                                        group="Export")], placeholder="Export what?")

    def import_png(self) -> None:
        """Pick a PNG or GIF and turn it into a sprite (asking how wide each frame is)."""
        def picked(p: Path) -> None:
            def cut(text: str) -> None:
                try:
                    data = import_png(p, _frame_width(text))
                except HearthglyphException as e:
                    alert(self.app, "Couldn't import", e.describe())
                    return
                self._use(data)
                self.app.toast(f"{p.name}: {len(data['frames'])} frame(s), {len(data['palette'])} colours", "good", 3)
            ask_text(self.app, "Import", "How wide is each frame? (empty: one frame, or a GIF's own frames)", cut,
                     value="", validate=_frame_width)
        self._unless_dirty(lambda: pick_file(self.app, self.path.parent if self.path else Path.cwd(),
                                             patterns=["*.png", "*.gif"], on_pick=picked))

    def new(self) -> None:
        self._unless_dirty(lambda: ask_text(self.app, "New sprite", "Size (width x height)",
                                            lambda t: self._use(blank_sprite(*_size(t))), value="12x16",
                                            validate=_size))

    def _unless_dirty(self, action) -> None:
        if self.dirty:
            confirm(self.app, "Unsaved changes", "Discard the changes to this sprite?", action, yes="Discard",
                    no="Keep editing")
        else:
            action()

    def quit(self) -> None:
        self._unless_dirty(lambda: self.app.pop(self))

    # ------------------------------------------------------------- input
    def commands(self) -> list[Command]:
        h = self.grid.history
        return [
            Command("Save", self.save, key="ctrl+s", group="File"),
            Command("Open…", self.choose_file, key="ctrl+o", group="File"),
            Command("Open a game sprite…", self.open_game_sprite, key="ctrl+g", group="File"),
            Command("New sprite…", self.new, key="ctrl+n", group="File"),
            Command("Export as PNG…", self.export_png, group="File", hint="a frame or a sheet"),
            Command("Import a PNG or GIF…", self.import_png, group="File", hint="up to 32 colours"),
            Command("Copy as Python", self.copy_python, key="ctrl+e", group="File",
                    hint="the sprite(...) code"),
            Command("Choose a colour", self.choose_colour, key="b", group="Colours"),
            Command("Next colour", lambda: self.step_colour(1), key=".", group="Colours"),
            Command("Previous colour", lambda: self.step_colour(-1), key=",", group="Colours"),
            Command("Add a colour…", self.ask_add_colour, key="n", group="Colours"),
            Command("Change this colour…", self.ask_edit_colour, key="e", group="Colours"),
            Command("Remove this colour", self.ask_remove_colour, group="Colours"),
            Command("Make light and shadow tones", lambda: self.add_tones(3), key="t", group="Shading",
                    hint="3 shades"),
            Command("Make a five-shade ramp", lambda: self.add_tones(5), group="Shading"),
            Command("Shade lighter here", lambda: self.shade_here(1), key="+", group="Shading"),
            Command("Shade darker here", lambda: self.shade_here(-1), key="-", group="Shading"),
            Command("Mouse shades lighter", lambda: self.shading_brush(1), group="Shading"),
            Command("Mouse shades darker", lambda: self.shading_brush(-1), group="Shading"),
            Command("Mouse paints the brush colour", lambda: self.shading_brush(None), group="Shading"),
            *[Command(f"{label} this colour", (lambda h=h: self.adjust_colour(h)), group="Colours")
              for label, h in (("Lighten", "lighten"), ("Darken", "darken"), ("Brighten", "saturate"),
                               ("Grey out", "desaturate"), ("Warm", "warm"), ("Cool", "cool"))],
            Command("Next frame", lambda: self.goto(self.cur + 1), key="]", group="Frames"),
            Command("Previous frame", lambda: self.goto(self.cur - 1), key="[", group="Frames"),
            Command("Copy this frame", self.duplicate_frame, key="d", group="Frames"),
            Command("Add a blank frame", self.blank_frame, group="Frames"),
            Command("Delete this frame", self.delete_frame, group="Frames"),
            Command("Move frame earlier", lambda: self.move_frame(-1), group="Frames"),
            Command("Move frame later", lambda: self.move_frame(1), group="Frames"),
            Command("Speed…", self.ask_fps, group="Frames", hint=f"{self.meta.get('fps')} fps"),
            Command("Flip left-right", lambda: self.flip(True), key="h", group="Change"),
            Command("Flip upside down", lambda: self.flip(False), key="v", group="Change"),
            Command("Shift left", lambda: self.shift(-1, 0), key="alt+left", group="Change"),
            Command("Shift right", lambda: self.shift(1, 0), key="alt+right", group="Change"),
            Command("Shift up", lambda: self.shift(0, -1), key="alt+up", group="Change"),
            Command("Shift down", lambda: self.shift(0, 1), key="alt+down", group="Change"),
            Command("Resize…", self.ask_resize, group="Change"),
            Command("Name and glow…", self.ask_properties, group="Change"),
            Command("Play / pause the preview", self.toggle_play, key="p", group="Preview",
                    checked=bool(self.playing)),
            Command("Outline in the preview", self.toggle_outline, key="o", group="Preview",
                    checked=bool(self.outline)),
            Command("Next ground", self.next_ground, key="g", group="Preview"),
            Command("Walk in the preview", self.toggle_walk, key="w", group="Preview", checked=bool(self.walk)),
            Command("Onion skin (the frame before, faintly)", self.toggle_onion, key="u", group="Frames",
                    checked=bool(self.onion)),
            Command("Preview as: " + (self.vision or "everyone sees it"), self.next_vision, group="Preview",
                    hint="colour-blindness"),
            *self.grid.paint_commands("Paint"),
            Command("Undo " + (h.undo_label or ""), h.undo, key="ctrl+z", group="Edit", enabled=h.can_undo),
            Command("Redo " + (h.redo_label or ""), h.redo, key="ctrl+y", group="Edit", enabled=h.can_redo),
            Command("Quit", self.quit, key="q", group="File"),
        ]

    def toggle_play(self) -> None:
        self.playing = not self.playing

    def toggle_walk(self) -> None:
        """Preview the frame walking, as it will on the map (its feet worked out for it)."""
        self.walk = not self.walk
        if self.walk:
            self.playing = True

    def toggle_onion(self) -> None:
        self.onion = not self.onion

    def toggle_outline(self) -> None:
        self.outline = not self.outline

    def next_ground(self) -> None:
        self.ground = (self.ground + 1) % len(GROUNDS)

    def _context(self, x: int, y: int):
        """Right-click off the canvas: frames and the usual few (on it, it picks up the colour)."""
        if self.grid.contains(x, y):
            return None
        return self.chrome.entries(where=lambda c: c.group == "Frames"
                                   or c.label.split(" ")[0] in ("Undo", "Redo", "Save"))

    def handle(self, ev) -> bool:
        if self.chrome.handle(ev, self.app):
            return True
        if isinstance(ev, Key):
            k = str(ev)
            if k == "ctrl+p":
                open_palette(self.app, self.commands)
                return True
            if k == "q" and self.grid.anchor:
                return self.grid.handle(ev)
            if k == "=":
                k = "+"
            for c in self.commands():
                if c.key == k:
                    c.action()
                    return True
        return self.grid.handle(ev)

    def update(self, dt: float) -> None:
        if self.chrome.update(dt) and self.app:
            self.app.dirty = True
        if self.playing:
            self.clock += dt
        if self.open_error and self.app:
            msg, self.open_error = self.open_error, None
            alert(self.app, "Couldn't open", msg)

    # ------------------------------------------------------------- drawing
    def _render(self, v: str, x: int, y: int):
        if v == CLEAR or v not in self.palette:
            back = "#57524e" if (x + y) % 2 else "#4a4542"                     # a checkerboard dark colours show on
            if self.onion and len(self.frames) > 1:
                before = self.frames[(self.cur - 1) % len(self.frames)]
                ghost = before[y][x] if y < len(before) and x < len(before[y]) else CLEAR
                if ghost in self.palette:
                    back = chroma.mix(back, self.palette[ghost], 0.35)
            return " ", "on " + back
        return " ", "on " + self.palette[v]

    def preview_frame(self) -> list[str]:
        self._store()
        i = int(self.clock * float(self.meta.get("fps") or 2.5)) % len(self.frames) if self.playing else self.cur
        rows = self.frames[i]
        if self.walk:
            rows = list(art.walk_cycle(tuple(self.frames[self.cur]))[int(self.clock * 8) % 4])
        return list(art.outline(rows, self.meta.get("glow", "")) if self.outline else rows)

    def draw(self, s: Surface) -> None:
        full = s
        s = self.chrome.draw(s)
        W, H = s.width, s.height
        side = min(34, max(0, W - 20))
        title = (self.path.name if self.path else "new sprite") + (" *" if self.dirty else "")
        w, h = self.size
        box = panel(s, Rect(0, 0, W - side, H - 1), f"{title} · {self.meta.get('name')}", focus=True,
                    footer=f"{w}×{h} · frame {self.cur + 1}/{len(self.frames)}")
        gw, gh = w * 2, h                                    # centre the canvas when it fits
        if gw <= box.width and gh <= box.height:
            box = box.sub((box.width - gw) // 2, (box.height - gh) // 2, gw, gh)
        self.grid.draw(box)
        if side >= 16:
            self._sidebar(panel(s, Rect(W - side, 0, side, H - 1), "Sprite", focus=False))
        key_hints(s, H - 1, [("space", "paint"), ("x", "erase"), ("b", "colour"), ("r l c", "shapes"),
                             ("m", "mirror"), ("[ ]", "frame"), ("d", "copy"), ("f10", "menus"),
                             ("ctrl+p", "all")], 1)
        self.chrome.draw_tips(full)

    def _sidebar(self, b: Surface) -> None:
        th = theme()
        y = 0
        brush = self.grid.brush
        b.text(0, y, "brush ", th.muted)
        if brush == CLEAR:
            b.text(6, y, "see-through", th.title)
        else:
            b.text(6, y, "  ", Style.parse("on " + self.palette.get(brush, "#ff00ff")))
            b.text(9, y, f"{brush} {self.palette.get(brush, '?')}", th.title)
        y += 1
        x0, y0 = self.grid.x, self.grid.y
        here = self.grid.cells[y0][x0]
        b.text(0, y, truncate(f"at {x0},{y0}: " + ("see-through" if here == CLEAR else here), b.width), th.muted)
        y += 1
        b.text(0, y, truncate(self.grid.status(), b.width), th.accent if self.grid.anchor else th.muted)
        y += 2
        # the palette, in columns of swatches, above the preview
        preview_rows = (self.size[1] + 3) // 2 + 1
        per = max(1, b.width // 6)
        for i, k in enumerate(self.palette):
            if y + i // per >= b.height - preview_rows:
                break
            cx, cy = (i % per) * 6, y + i // per
            b.text(cx, cy, "  ", Style.parse("on " + self.palette[k]))
            b.text(cx + 2, cy, k, th.accent if k == brush else th.text)
        y += (len(self.palette) + per - 1) // per + 1
        glow = self.meta.get("glow") or ""
        info = f"{len(self.frames)} frame{'s' * (len(self.frames) > 1)} · {self.meta.get('fps')} fps"
        b.text(0, y, truncate(info + (f" · glow {glow}" if glow else ""), b.width), th.muted)
        y += 1
        ground_name, ground = GROUNDS[self.ground]
        b.text(0, y, truncate(("▶ playing" if self.playing else "❚❚ paused") + f" · {ground_name}", b.width),
               th.muted)
        y += 1
        flags = [f for f, on in (("outline", self.outline), ("walking", self.walk), ("onion", self.onion),
                                 (self.vision, self.vision)) if on]
        if flags:
            b.text(0, y, truncate(" · ".join(flags), b.width), th.muted)
            y += 1
        # the preview, at real size, standing on the ground
        rows = self.preview_frame()
        py = max(2 * y, 2 * b.height - len(rows) - 1)        # feet one pixel above the bottom
        for yy in range(py // 2, b.height):
            b.text(0, yy, " " * b.width, Style.parse("on " + ground))
        pal = {**self.palette, **art.OUTLINE_PALETTE}
        if self.vision:
            pal = {k: chroma.simulate(v, self.vision) for k, v in pal.items()}
        draw_pixels(b, max(0, (b.width - len(rows[0])) // 2), py, rows, pal, bg=ground)


def editor_for(arg: "str | None") -> SpriteEditor:
    """The editor for a command-line argument: a sprite file (new if it doesn't exist yet), one
    of the game's sprites by name (``kindle``, ``people:bram``), a PNG or GIF to start from, or
    nothing for a new sprite."""
    if arg is None:
        return SpriteEditor()
    if Path(arg).suffix.lower() in (".png", ".gif") and Path(arg).is_file():
        return SpriteEditor(data=import_png(arg))
    if not arg.endswith(".json") and not Path(arg).exists() and (arg in art.SPRITES or arg.startswith("people:")):
        return SpriteEditor(key=arg)
    return SpriteEditor(arg)


def run(arg: "str | None" = None, **kw) -> None:
    """Open the sprite editor in the terminal."""
    App(editor_for(arg), title="hearthglyph sprite editor", **kw).run()


__all__ = ["SpriteEditor", "FORMAT", "VERSION", "blank_sprite", "sprite_data", "check_sprite", "parse_sprite",
           "load_sprite", "save_sprite", "dumps_sprite", "register_sprite", "python_source", "editor_for", "run",
           "sprite_image", "export_png", "sprite_from_image", "import_png"]
