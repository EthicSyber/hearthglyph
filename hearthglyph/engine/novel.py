"""Visual novels: stories written as plain text, read with portraits, backgrounds and choices.

A story is a text file anyone can write. Scenes start with ``==``; inside them, ``Name: words``
is someone speaking, a line on its own is narration, and a few short words set the stage::

    title: The Lantern
    cast keeper = The Keeper, #ffd27a, elder
    cast wren = Wren, #8ad0ff, child

    == door
    bg hall
    music crypt
    show keeper calm left
    The lamp in the hall gutters.
    keeper: You came back. I thought the dark had you.
    show wren worried right
    wren (worried): It nearly did.
    ? What does Wren say?
    * Tell the truth -> truth {set honest}
    * Say nothing -> quiet
    * Show the key -> key [if found_key]

    == truth
    keeper: Then sit by the fire, and tell it all.
    if honest -> warm
    -> cold

Everything a scene can hold, one to a line:

* ``Name: text``, or ``Name (mood): text`` to change their face as they speak (``Name`` is a
  cast key). Any other line is narration. ``{flag}`` in text shows a flag's value.
* ``bg NAME`` (the background), ``music NAME`` or ``music stop``, ``sound NAME``.
* ``show NAME [MOOD] [left|centre|right]``, ``hide NAME`` or ``hide all``.
* ``wait SECONDS``, ``shake``, ``flash [#colour]``.
* ``set FLAG``, ``set FLAG = value``, ``set FLAG += 2``, ``set FLAG -= 1``, ``clear FLAG``.
* ``-> SCENE`` goes there; ``if CONDITION -> SCENE`` goes there if it holds.
* ``? prompt`` (optional) and then ``* Choice text -> SCENE``, one a line: a choice. A choice can
  carry ``[if CONDITION]`` (only offered when it holds) and ``{set FLAG ...; clear FLAG}``.
* ``end NAME The title of this ending`` ends the story, at the ending called NAME.

A condition is ``flag``, ``not flag``, or ``flag OP value`` with ``OP`` one of ``== != < <= > >=``,
joined with ``and`` / ``or``. Before the first scene: ``title:``, ``start:`` (the first scene by
default) and ``cast KEY = Name, #colour, voice`` (the voice from :data:`~hearthglyph.term.voice.VOICES`).
Blank lines and lines starting with ``#`` are ignored.

:func:`parse_story` reads one (raising :class:`StoryError` with the line number for mistakes),
:func:`check_story` lists what's wrong without raising, :class:`Reading` walks a story step by step
(flags, the stage, the backlog, saves), and :class:`NovelScene` reads it on screen, with art from a
:class:`NovelArt`.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import HearthValueError
from ..term import Key, Rect, Scene, Surface, key_hints, panel
from ..term import current_theme as theme
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes
from ..term.width import wrap
from ..term.words import tr

__all__ = ["Story", "Step", "Character", "Option", "Line", "Choice", "Ending", "Reading", "NovelArt", "NovelScene",
           "StoryError", "parse_story", "load_story", "check_story", "condition_holds", "PLACES", "COMMANDS"]

#: Where someone can stand.
PLACES = ("left", "centre", "right")
#: The words that start a stage line.
COMMANDS = ("bg", "music", "sound", "show", "hide", "wait", "shake", "flash", "set", "clear", "if", "end")
_NAME = re.compile(r"^[A-Za-z_][\w-]*$")
_SPEECH = re.compile(r"^([A-Za-z_][\w-]*)\s*(?:\(([\w-]+)\))?\s*:\s+(.*)$")
_OPS = ("==", "!=", "<=", ">=", "<", ">")


class StoryError(HearthValueError):
    """A mistake in a story, with the line it's on."""


@dataclass(frozen=True)
class Character:
    """Someone in the cast: their key in the script, the name shown, their colour and voice."""
    key: str
    name: str
    colour: str = "#e8d0b0"
    voice: str = ""


@dataclass(frozen=True)
class Option:
    """One choice on offer: its text, where it goes, when it's offered, and what it sets."""
    text: str
    go: str
    when: str = ""
    sets: tuple[str, ...] = ()


@dataclass(frozen=True)
class Step:
    """One line of a scene, read: ``kind`` (``say``, ``narrate``, ``choice``, or a command) and
    what it carries, with the line it came from."""
    kind: str
    args: tuple = ()
    line: int = 0


@dataclass
class Story:
    """A story: its title, cast, scenes (each a list of :class:`Step`) and where it starts."""
    title: str = "A story"
    start: str = ""
    cast: dict[str, Character] = field(default_factory=dict)
    scenes: dict[str, list[Step]] = field(default_factory=dict)

    @property
    def endings(self) -> dict[str, str]:
        """Every ending, as ``{name: title}``, in the order they're written."""
        out: dict[str, str] = {}
        for steps in self.scenes.values():
            for s in steps:
                if s.kind == "end":
                    out.setdefault(s.args[0], s.args[1])
        return out

    def words(self) -> int:
        """How many words are read (spoken, narrated and offered)."""
        n = 0
        for steps in self.scenes.values():
            for s in steps:
                if s.kind in ("say", "narrate"):
                    n += len(s.args[-1].split())
                elif s.kind == "choice":
                    n += sum(len(o.text.split()) for o in s.args[1])
        return n


# ------------------------------------------------------------------ reading the text
def _fail(n: int, message: str, hint: str = "") -> StoryError:
    return StoryError(f"line {n}: {message}", hint=hint or None)


def _condition_ok(text: str) -> bool:
    for part in re.split(r"\s+(?:and|or)\s+", text.strip()):
        part = part.strip()
        if part.startswith("not "):
            part = part[4:].strip()
        bits = part.split()
        if len(bits) == 1 and _NAME.match(bits[0]):
            continue
        if len(bits) == 3 and _NAME.match(bits[0]) and bits[1] in _OPS:
            continue
        return False
    return bool(text.strip())


def _sets_ok(text: str) -> list[str]:
    out = []
    for part in [p.strip() for p in text.split(";") if p.strip()]:
        bits = part.split()
        if bits[0] == "clear" and len(bits) == 2 and _NAME.match(bits[1]):
            out.append(part)
        elif bits[0] == "set" and len(bits) >= 2 and _NAME.match(bits[1]) and (
                len(bits) == 2 or (len(bits) >= 4 and bits[2] in ("=", "+=", "-="))):
            out.append(part)
        else:
            raise ValueError(part)
    return out


def parse_story(text: str) -> Story:
    """Read a story from its text.

    :raises StoryError: for a mistake, naming the line (an unknown command or speaker, a choice
        with nowhere to go, a jump to a scene that isn't there, no scenes)
    """
    story = Story()
    scene: list[Step] | None = None
    pending: tuple[str, list[Option], int] | None = None      # a choice being gathered
    jumps: list[tuple[str, int]] = []

    def flush() -> None:
        nonlocal pending
        if pending is not None:
            prompt, options, at = pending
            if not options:
                raise _fail(at, "a question with no choices after it", "add lines like * Go on -> next")
            scene.append(Step("choice", (prompt, tuple(options)), at))
            pending = None

    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("=="):
            name = line[2:].strip()
            if not _NAME.match(name):
                raise _fail(n, f"a scene needs a one-word name, got {name!r}")
            if scene is not None:
                flush()
            if name in story.scenes:
                raise _fail(n, f"there's already a scene called {name!r}")
            scene = story.scenes[name] = []
            story.start = story.start or name
            continue
        if scene is None:                                    # the header, before any scene
            if line.lower().startswith("title:"):
                story.title = line.split(":", 1)[1].strip() or story.title
            elif line.lower().startswith("start:"):
                story.start = line.split(":", 1)[1].strip()
                jumps.append((story.start, n))
            elif line.startswith("cast "):
                m = re.match(r"^cast\s+([A-Za-z_][\w-]*)\s*=\s*(.+)$", line)
                if not m:
                    raise _fail(n, "a cast line is: cast key = Name, #colour, voice")
                bits = [b.strip() for b in m.group(2).split(",")]
                colour = bits[1] if len(bits) > 1 and bits[1] else "#e8d0b0"
                if not re.match(r"^#[0-9a-fA-F]{6}$", colour):
                    raise _fail(n, f"a colour is #rrggbb, got {colour!r}")
                story.cast[m.group(1)] = Character(m.group(1), bits[0], colour, bits[2] if len(bits) > 2 else "")
            else:
                raise _fail(n, f"before the first scene, only title:, start: and cast lines; got {line!r}",
                            "start a scene with == name")
            continue
        if line.startswith("?"):
            flush()
            pending = (line[1:].strip(), [], n)
            continue
        if line.startswith("*"):
            if pending is None:
                pending = ("", [], n)
            m = re.match(r"^\*\s*(.+?)\s*->\s*([A-Za-z_][\w-]*)\s*(.*)$", line)
            if not m:
                raise _fail(n, "a choice is: * What it says -> scene", "it needs somewhere to go")
            rest, when, sets = m.group(3), "", ()
            for chunk in re.findall(r"\[[^\]]*\]|\{[^}]*\}", rest):
                inner = chunk[1:-1].strip()
                if chunk.startswith("["):
                    if not inner.startswith("if ") or not _condition_ok(inner[3:]):
                        raise _fail(n, f"a choice's condition is [if ...], got {chunk!r}")
                    when = inner[3:].strip()
                else:
                    try:
                        sets = tuple(_sets_ok(inner))
                    except ValueError as e:
                        raise _fail(n, f"can't read {e.args[0]!r} in a choice's {{...}}",
                                    "set flag, set flag = 3, set flag += 1, clear flag") from None
            if re.sub(r"\[[^\]]*\]|\{[^}]*\}", "", rest).strip():
                raise _fail(n, f"something after the choice's scene: {rest!r}")
            pending[1].append(Option(m.group(1), m.group(2), when, sets))
            jumps.append((m.group(2), n))
            continue
        flush()
        if line.startswith("->"):
            target = line[2:].strip()
            if not _NAME.match(target):
                raise _fail(n, f"-> needs a scene's name, got {target!r}")
            scene.append(Step("go", (target,), n))
            jumps.append((target, n))
            continue
        m = _SPEECH.match(line)
        if m and m.group(1) in story.cast:
            scene.append(Step("say", (m.group(1), m.group(2) or "", m.group(3)), n))
            continue
        if m and m.group(1).lower() not in COMMANDS:
            raise _fail(n, f"{m.group(1)!r} isn't in the cast", f"add: cast {m.group(1)} = Name, #ffffff")
        word, _, rest = line.partition(" ")
        rest = rest.strip()
        if word in ("bg", "music", "sound") and rest and _NAME.match(rest.split()[0]) and len(rest.split()) == 1:
            scene.append(Step(word, (rest,), n))
        elif word == "show" and rest:
            bits = rest.split()
            who = bits[0]
            if who not in story.cast:
                raise _fail(n, f"{who!r} isn't in the cast")
            mood = next((b for b in bits[1:] if b not in PLACES), "")
            place = next((b for b in bits[1:] if b in PLACES), "")
            if len(bits) > 3 or sum(b not in PLACES for b in bits[1:]) > 1:
                raise _fail(n, "show is: show name [mood] [left|centre|right]")
            scene.append(Step("show", (who, mood, place), n))
        elif word == "hide" and rest:
            if rest != "all" and rest not in story.cast:
                raise _fail(n, f"{rest!r} isn't in the cast")
            scene.append(Step("hide", (rest,), n))
        elif word == "wait":
            try:
                seconds = float(rest or 1)
            except ValueError:
                raise _fail(n, f"wait is in seconds, got {rest!r}") from None
            scene.append(Step("wait", (max(0.0, min(10.0, seconds)),), n))
        elif word == "shake" and not rest:
            scene.append(Step("shake", (), n))
        elif word == "flash":
            colour = rest or "#ffffff"
            if not re.match(r"^#[0-9a-fA-F]{6}$", colour):
                raise _fail(n, f"a colour is #rrggbb, got {colour!r}")
            scene.append(Step("flash", (colour,), n))
        elif word in ("set", "clear"):
            try:
                scene.append(Step("set", tuple(_sets_ok(line)), n))
            except ValueError:
                raise _fail(n, f"can't read {line!r}", "set flag, set flag = 3, set flag += 1, clear flag") from None
        elif word == "if":
            m2 = re.match(r"^if\s+(.+?)\s*->\s*([A-Za-z_][\w-]*)$", line)
            if not m2 or not _condition_ok(m2.group(1)):
                raise _fail(n, "if is: if condition -> scene", "conditions: flag, not flag, flag >= 2, a and b")
            scene.append(Step("if", (m2.group(1), m2.group(2)), n))
            jumps.append((m2.group(2), n))
        elif word == "end":
            name, _, title = rest.partition(" ")
            if not _NAME.match(name or "x") and name:
                raise _fail(n, f"an ending needs a one-word name, got {name!r}")
            scene.append(Step("end", (name or "end", title.strip() or "The end"), n))
        else:
            scene.append(Step("narrate", (line,), n))
    if scene is None:
        raise StoryError("a story needs at least one scene", hint="start one with == name")
    flush()
    for target, n in jumps:
        if target not in story.scenes:
            raise _fail(n, f"there's no scene called {target!r}")
    return story


def load_story(path: "str | Path") -> Story:
    """Read a story from a file (UTF-8).

    :raises StoryError: for a mistake in it, or a file that can't be read
    """
    try:
        text = Path(path).read_text("utf-8")
    except OSError as e:
        raise StoryError(f"couldn't read {path}", hint=str(e)) from e
    return parse_story(text)


def check_story(text: str) -> list[str]:
    """What's wrong with a story's text, as messages (empty when it's fine): the first mistake
    that stops it being read, else scenes nothing leads to, and scenes that run off the end."""
    try:
        story = parse_story(text)
    except StoryError as e:
        return [str(e)]
    problems = []
    reached = {story.start}
    for steps in story.scenes.values():
        for s in steps:
            if s.kind in ("go", "if"):
                reached.add(s.args[-1])
            elif s.kind == "choice":
                reached.update(o.go for o in s.args[1])
    for name, steps in story.scenes.items():
        if name not in reached:
            problems.append(f"nothing leads to the scene {name!r}")
        if not steps or steps[-1].kind not in ("go", "end", "choice"):
            problems.append(f"the scene {name!r} doesn't end with ->, a choice or end, so it stops there")
    return problems


# ------------------------------------------------------------------ flags and conditions
def _value(text: str) -> Any:
    try:
        return int(text)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return text.strip("\"'")


def condition_holds(text: str, flags: Mapping[str, Any]) -> bool:
    """Whether a condition holds for these flags (``a and b or c`` reads as ``(a and b) or c``)."""
    for alternative in re.split(r"\s+or\s+", text.strip()):
        if all(_one(part.strip(), flags) for part in re.split(r"\s+and\s+", alternative)):
            return True
    return False


def _one(part: str, flags: Mapping[str, Any]) -> bool:
    negate = part.startswith("not ")
    if negate:
        part = part[4:].strip()
    bits = part.split()
    if len(bits) == 1:
        ok = bool(flags.get(bits[0]))
    else:
        have, want = flags.get(bits[0], 0), _value(bits[2])
        try:
            ok = {"==": have == want, "!=": have != want, "<": have < want, "<=": have <= want,
                  ">": have > want, ">=": have >= want}[bits[1]]
        except TypeError:
            ok = False
    return ok != negate


def _apply(sets: Sequence[str], flags: dict[str, Any]) -> None:
    for part in sets:
        bits = part.split()
        if bits[0] == "clear":
            flags.pop(bits[1], None)
        elif len(bits) == 2:
            flags[bits[1]] = True
        else:
            value = _value(" ".join(bits[3:]))
            if bits[2] == "=":
                flags[bits[1]] = value
            else:
                have = flags.get(bits[1], 0)
                have = have if isinstance(have, (int, float)) and not isinstance(have, bool) else 0
                amount = value if isinstance(value, (int, float)) else 0
                flags[bits[1]] = have + amount if bits[2] == "+=" else have - amount


# ------------------------------------------------------------------ walking a story
@dataclass(frozen=True)
class Line:
    """Something to read: ``who`` (a cast key, or "" for narration) and the ``text``."""
    who: str
    text: str


@dataclass(frozen=True)
class Choice:
    """A choice to make: the prompt and the options on offer now."""
    prompt: str
    options: tuple[Option, ...]


@dataclass(frozen=True)
class Ending:
    """The story is over: which ending, and its title."""
    name: str
    title: str


class Reading:
    """A story being read. :meth:`next` goes on to the next thing to read (a :class:`Line`, a
    :class:`Choice` or an :class:`Ending`), carrying out the stage lines on the way; :meth:`choose`
    answers a choice. ``flags``, ``stage`` (background, music, who's shown where and how), the
    ``backlog`` of what's been read, and ``cues`` (sounds, waits, shakes and flashes the screen
    hasn't shown yet) are kept as it goes; :meth:`save` and :meth:`load` keep a place.

    :raises StoryError: if a story loops round with nothing to read (a hundred steps through
        jumps with no line, choice or ending)
    """

    LIMIT = 1000

    def __init__(self, story: Story, flags: dict[str, Any] | None = None):
        self.story = story
        self.flags: dict[str, Any] = dict(flags or {})
        self.scene, self.at = story.start, 0
        self.stage: dict[str, Any] = {"bg": "", "music": "", "shown": {}}   # shown: key -> [mood, place]
        self.backlog: list[Line] = []
        self.cues: list[tuple] = []
        self.current: Line | Choice | Ending | None = None
        self.scenes_seen: set[str] = {story.start}

    def text(self, raw: str) -> str:
        """``raw`` with ``{flag}`` filled in (unknown flags are left as written)."""
        return re.sub(r"\{([A-Za-z_][\w-]*)\}", lambda m: str(self.flags.get(m.group(1), m.group(0))), raw)

    def _goto(self, scene: str) -> None:
        self.scene, self.at = scene, 0
        self.scenes_seen.add(scene)

    def next(self) -> Line | Choice | Ending:
        """Go on to the next thing to read and return it (an :class:`Ending` again once over)."""
        if isinstance(self.current, Ending):
            return self.current
        if isinstance(self.current, Choice):
            return self.current                              # answer it first
        for _ in range(self.LIMIT):
            steps = self.story.scenes[self.scene]
            if self.at >= len(steps):                        # ran off the end of a scene
                self.current = Ending("end", "The end")
                return self.current
            s = steps[self.at]
            self.at += 1
            k = s.kind
            if k == "say":
                who, mood, words = s.args
                if mood:
                    shown = self.stage["shown"].get(who)
                    if shown is not None:
                        shown[0] = mood
                self.current = Line(who, self.text(words))
                self.backlog.append(self.current)
                return self.current
            if k == "narrate":
                self.current = Line("", self.text(s.args[0]))
                self.backlog.append(self.current)
                return self.current
            if k == "choice":
                prompt, options = s.args
                offered = tuple(o for o in options if not o.when or condition_holds(o.when, self.flags))
                if not offered:
                    continue                                 # nothing on offer: carry on past it
                self.current = Choice(self.text(prompt), offered)
                return self.current
            if k == "end":
                self.current = Ending(*s.args)
                return self.current
            if k == "go":
                self._goto(s.args[0])
            elif k == "if":
                if condition_holds(s.args[0], self.flags):
                    self._goto(s.args[1])
            elif k == "set":
                _apply(s.args, self.flags)
            elif k in ("bg", "music"):
                self.stage[k] = "" if s.args[0] == "stop" else s.args[0]
                self.cues.append((k, self.stage[k]))
            elif k == "show":
                who, mood, place = s.args
                shown = self.stage["shown"]
                old = shown.get(who, ["", "centre"])
                shown[who] = [mood or old[0], place or old[1]]
            elif k == "hide":
                if s.args[0] == "all":
                    self.stage["shown"].clear()
                else:
                    self.stage["shown"].pop(s.args[0], None)
            else:                                            # sound, wait, shake, flash
                self.cues.append((k, *s.args))
        raise StoryError(f"the story goes round and round near the scene {self.scene!r} with nothing to read")

    def choose(self, index: int) -> Line | Choice | Ending:
        """Answer the choice on offer with option ``index`` and go on.

        :raises StoryError: if there's no choice on offer, or no such option
        """
        if not isinstance(self.current, Choice):
            raise StoryError("there's no choice to make")
        options = self.current.options
        if not 0 <= index < len(options):
            raise StoryError(f"there's no option {index + 1}; there are {len(options)}")
        o = options[index]
        _apply(o.sets, self.flags)
        self.backlog.append(Line("", f"» {o.text}"))
        self.current = None
        self._goto(o.go)
        return self.next()

    @property
    def over(self) -> bool:
        return isinstance(self.current, Ending)

    def take_cues(self) -> list[tuple]:
        """The cues gathered since last asked (and forget them)."""
        out, self.cues = self.cues, []
        return out

    def save(self) -> dict[str, Any]:
        """Where the reading is, as plain data (for a :class:`~hearthglyph.term.store.Store`)."""
        at = self.at - (1 if isinstance(self.current, (Line, Choice, Ending)) else 0)
        return {"scene": self.scene, "at": max(0, at), "flags": dict(self.flags),
                "stage": {"bg": self.stage["bg"], "music": self.stage["music"],
                          "shown": {k: list(v) for k, v in self.stage["shown"].items()}},
                "backlog": [[ln.who, ln.text] for ln in self.backlog[-200:]], "seen": sorted(self.scenes_seen)}

    def load(self, data: Mapping[str, Any]) -> Line | Choice | Ending:
        """Go back to a saved place and return what's to read there.

        :raises StoryError: if the save is for a scene this story doesn't have
        """
        scene = data.get("scene")
        if scene not in self.story.scenes:
            raise StoryError(f"the save is at a scene this story doesn't have ({scene!r})")
        self.scene, self.at = scene, int(data.get("at", 0))
        self.flags = dict(data.get("flags", {}))
        st = data.get("stage", {})
        self.stage = {"bg": st.get("bg", ""), "music": st.get("music", ""),
                      "shown": {k: list(v) for k, v in st.get("shown", {}).items() if k in self.story.cast}}
        self.backlog = [Line(w, t) for w, t in data.get("backlog", [])]
        self.scenes_seen = set(data.get("seen", [scene]))
        self.current = None
        self.cues = [("bg", self.stage["bg"]), ("music", self.stage["music"])]
        if self.backlog and self.story.scenes[scene][self.at:self.at + 1] and \
                self.story.scenes[scene][self.at].kind in ("say", "narrate"):
            self.backlog.pop()                               # it's read again, not twice
        return self.next()


# ------------------------------------------------------------------ the art
@dataclass
class NovelArt:
    """What a story looks like: ``backgrounds`` by name, each a function drawing it into a
    :class:`~hearthglyph.term.pixels.PixelCanvas` (``draw(canvas, t)``, ``t`` seconds, for
    flickering lights), and ``portraits`` by ``(cast key, mood)`` (or ``(key, "")`` for any
    mood), each pixel art rows and a palette as :meth:`PixelCanvas.blit` takes, or a list of such
    frames to animate (a flickering flame, a blink), played at ``fps`` frames a second. Anyone
    without a portrait is drawn as a plain shape in their colour."""
    backgrounds: dict[str, Callable[[PixelCanvas, float], None]] = field(default_factory=dict)
    portraits: dict[tuple[str, str], Any] = field(default_factory=dict)
    fps: float = 8.0

    def portrait(self, key: str, mood: str, t: float = 0.0) -> tuple[Sequence[str], Mapping[str, str]] | None:
        """The portrait for ``key`` in ``mood`` (or their any-mood one) at ``t`` seconds."""
        found = self.portraits.get((key, mood)) or self.portraits.get((key, ""))
        if isinstance(found, list):                       # frames of an animation
            return found[int(t * self.fps) % len(found)] if found else None
        return found


def _dim(colour: str, k: float = 0.45) -> str:
    try:
        r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    except (ValueError, IndexError):
        return colour
    return "#%02x%02x%02x" % (int(r * k), int(g * k), int(b * k))


def _silhouette(colour: str) -> tuple[list[str], dict[str, str]]:
    rows = ["....aaaa....", "...aaaaaa...", "...aaaaaa...", "....aaaa....", ".....aa.....", "..aaaaaaaa..",
            ".aaaaaaaaaa.", "aaaaaaaaaaaa", "aaaaaaaaaaaa", "aaaaaaaaaaaa", "aaaaaaaaaaaa", "aaaaaaaaaaaa"]
    return rows, {"a": colour}


# ------------------------------------------------------------------ on screen
class NovelScene(Scene):
    """A story read on screen: the background, who's on stage, and a box of words along the
    bottom that types itself out (with their voice's blips, if ``sounds`` plays them).

    enter, space or → go on (finishing the line first if it's still typing); ↑↓ and enter, or the
    numbers, choose; ``b`` shows what's been read; ``a`` reads on by itself; tab skips ahead to
    the next choice; ``h`` hides the words to see the picture; ``m`` draws the pictures in the next
    pixel mode; ``s`` saves and ``l`` loads (when ``store`` is given); esc leaves.

    :param story: the :class:`Story`
    :param art: how it looks (a :class:`NovelArt`)
    :param sounds: a :class:`~hearthglyph.term.sound.Player` for voices and ``sound`` lines
    :param music: called with a song's name when a story's ``music`` changes ("" to stop)
    :param store: a :class:`~hearthglyph.term.store.Store` for the save and the endings reached
    :param name: what to keep them under in the store
    :param back: called on leaving (the scene pops itself if not given)
    :param on_end: called with the :class:`Ending` when the story ends
    """

    animated = True
    SPEED = 45.0                       # letters a second

    def __init__(self, story: Story, art: NovelArt | None = None, sounds: Any = None,
                 music: Callable[[str], Any] | None = None, store: Any = None, name: str = "",
                 back: Callable[[], Any] | None = None, on_end: Callable[[Ending], Any] | None = None,
                 mode: str | None = None, sound_bank: Mapping[str, Any] | None = None):
        self.story, self.art = story, art or NovelArt()
        self.sounds, self.music_cb, self.store, self.name = sounds, music, store, name or _slug(story.title)
        self.back, self.on_end = back, on_end
        self.sound_bank = sound_bank
        self.mode = mode or pixel_mode()
        self.reading = Reading(story)
        self.t = 0.0
        self.shown_chars = 0.0
        self.cursor = 0
        self.auto = False
        self.skip = False
        self.hidden = False
        self.log_open = False
        self.log_scroll = 0
        self.wait = 0.0
        self.shake = 0.0
        self.flash: tuple[str, float] | None = None
        self.toast = ""
        self.toast_time = 0.0
        self.talkers: dict[str, Any] = {}
        self.auto_wait = 0.0
        self.ended = False
        self.reading.next()
        self._cues()

    # -------------------------------------------------------------- the store
    def _load_store(self) -> dict:
        if self.store is None:
            return {}
        try:
            return dict(self.store.load(self.name, default={}))
        except Exception:          # a broken save is no save
            return {}

    def _save_store(self, data: dict) -> bool:
        if self.store is None:
            return False
        try:
            self.store.save(self.name, data)
            return True
        except Exception:
            return False

    @property
    def endings_reached(self) -> list[str]:
        return list(self._load_store().get("endings", []))

    def save(self) -> bool:
        """Keep the place (``s``); False with no store, or when it can't be written."""
        ok = self._save_store({**self._load_store(), "save": self.reading.save()})
        self._say("Saved" if ok else "Couldn't save")
        return ok

    def load(self) -> bool:
        """Go back to the kept place (``l``); False when there isn't one."""
        data = self._load_store().get("save")
        if not data:
            self._say("Nothing saved yet")
            return False
        try:
            self.reading.load(data)
        except Exception:
            self._say("The save doesn't fit this story")
            return False
        self.ended = False
        self.shown_chars = 0.0
        self.cursor = 0
        self._cues()
        self._say("Loaded")
        return True

    # -------------------------------------------------------------- going on
    @property
    def now(self) -> Line | Choice | Ending | None:
        return self.reading.current

    def _say(self, text: str, seconds: float = 1.5) -> None:
        self.toast, self.toast_time = tr(text), seconds

    def _typing(self) -> bool:
        now = self.now
        return isinstance(now, Line) and self.shown_chars < len(now.text)

    def advance(self) -> None:
        """What enter does: finish typing the line, else go on to the next."""
        now = self.now
        if self.wait > 0:
            return
        if self._typing():
            self.shown_chars = float(len(now.text))
            return
        if isinstance(now, Line):
            self.reading.next()
            self.shown_chars = 0.0
            self.cursor = 0
            self._cues()

    def choose(self, index: int) -> None:
        if isinstance(self.now, Choice) and 0 <= index < len(self.now.options):
            self.reading.choose(index)
            self.shown_chars = 0.0
            self.cursor = 0
            self.skip = False
            self._cues()

    def _cues(self) -> None:
        for cue in self.reading.take_cues():
            kind = cue[0]
            if kind == "music" and self.music_cb is not None:
                try:
                    self.music_cb(cue[1])
                except Exception:
                    pass
            elif kind == "sound" and self.sounds is not None:
                sound = (self.sound_bank or {}).get(cue[1], cue[1])
                try:
                    self.sounds.play(sound)
                except Exception:
                    pass
            elif kind == "wait" and not self.skip:
                self.wait = cue[1]
            elif kind == "shake":
                self.shake = 0.5
            elif kind == "flash":
                self.flash = (cue[1], 0.35)
        if isinstance(self.now, Ending) and not self.ended:
            self.ended = True
            data = self._load_store()
            reached = list(data.get("endings", []))
            if self.now.name not in reached:
                reached.append(self.now.name)
            data["endings"] = reached
            self._save_store(data)
            if self.on_end is not None:
                self.on_end(self.now)

    def leave(self) -> None:
        if self.back is not None:
            self.back()
        else:
            self.app.pop(self)

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if self.log_open:
            if k in ("b", "escape", "enter", "q"):
                self.log_open = False
            elif k == "up":
                self.log_scroll += 1
            elif k == "down":
                self.log_scroll = max(0, self.log_scroll - 1)
            return True
        if k == "escape":
            self.leave()
            return True
        if self.hidden:
            self.hidden = False
            return True
        now = self.now
        if isinstance(now, Ending):
            if k in ("enter", "space", " "):
                self.leave()
            elif k == "l":
                self.load()
            return True
        if isinstance(now, Choice):
            n = len(now.options)
            if k == "up":
                self.cursor = (self.cursor - 1) % n
            elif k == "down":
                self.cursor = (self.cursor + 1) % n
            elif k in ("enter", "space", " "):
                self.choose(self.cursor)
            elif len(k) == 1 and k.isdigit() and 1 <= int(k) <= n:
                self.choose(int(k) - 1)
            elif k in ("b", "s", "l", "h"):
                return self._common(k)
            return True
        if k in ("enter", "space", " ", "right"):
            self.advance()
        elif k == "a":
            self.auto = not self.auto
            self._say("Reading on by itself" if self.auto else "Reading on when you say")
        elif k == "tab":
            self.skip = True
            self._say("Skipping to the next choice")
        elif k == "m":
            self.next_mode()
        elif k in ("b", "s", "l", "h"):
            return self._common(k)
        else:
            return False
        return True

    def next_mode(self) -> str:
        """Draw the pictures in the next pixel mode (``m``): some terminals draw some modes'
        characters more cleanly than others, without gaps between rows."""
        modes = list(pixel_modes())
        if self.mode not in modes:
            modes.append(self.mode)
        self.mode = modes[(modes.index(self.mode) + 1) % len(modes)]
        self._say(tr("pixels: {mode}", mode=self.mode))
        return self.mode

    def _common(self, k: str) -> bool:
        if k == "b":
            self.log_open, self.log_scroll = True, 0
        elif k == "s":
            self.save()
        elif k == "l":
            self.load()
        elif k == "h":
            self.hidden = True
        return True

    def update(self, dt: float) -> None:
        dt = min(dt, 0.2)
        self.t += dt
        self.toast_time = max(0.0, self.toast_time - dt)
        self.shake = max(0.0, self.shake - dt)
        if self.flash:
            colour, left = self.flash
            self.flash = (colour, left - dt) if left - dt > 0 else None
        if self.wait > 0:
            self.wait = max(0.0, self.wait - dt)
            return
        now = self.now
        if self.skip:
            if isinstance(now, Line):
                self.reading.next()
                self.shown_chars = 0.0
                self._cues()
            else:
                self.skip = False
            return
        if isinstance(now, Line):
            before = int(self.shown_chars)
            self.shown_chars = min(float(len(now.text)), self.shown_chars + self.SPEED * dt)
            if int(self.shown_chars) != before:
                self._blip(now)
            if self.auto and not self._typing():
                self.auto_wait += dt
                if self.auto_wait > 1.2 + len(now.text) / 60:
                    self.auto_wait = 0.0
                    self.advance()

    def _blip(self, line: Line) -> None:
        if self.sounds is None or not line.who:
            return
        who = self.story.cast.get(line.who)
        if who is None or not who.voice:
            return
        talker = self.talkers.get(who.key)
        if talker is None:
            try:
                from ..term.voice import Talker
                talker = self.talkers[who.key] = Talker(self.sounds, who.voice, every=3)
            except Exception:
                return
        try:
            talker.typed(line.text[:int(self.shown_chars)])
        except Exception:
            pass

    # -------------------------------------------------------------- drawing
    BOX = 7                            # rows for the words

    def draw(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        box_h = 0 if self.hidden else min(self.BOX, max(4, H // 3))
        pic_h = max(1, H - box_h - (0 if self.hidden else 1))
        c = PixelCanvas.for_cells(W, pic_h, self.mode, fill="#050407")
        r = self.reading
        draw_bg = self.art.backgrounds.get(r.stage["bg"])
        if draw_bg is not None:
            draw_bg(c, self.t)
        speaking = self.now.who if isinstance(self.now, Line) else ""
        shown = r.stage["shown"]
        for key, (mood, place) in shown.items():
            who = self.story.cast.get(key)
            if who is None:
                continue
            art = self.art.portrait(key, mood, self.t) or _silhouette(who.colour)
            rows, palette = art
            tall = max(1, len(rows))
            centre = {"left": 0.22, "centre": 0.5, "right": 0.78}.get(place, 0.5)
            dim = (lambda col: _dim(col)) if speaking and speaking != key else None
            wide = max(len(row) for row in rows)
            if place == "right":                              # facing in from the right
                rows = [row[::-1].rjust(wide, ".") for row in rows]
            if dim is not None:
                palette = {k: dim(v) for k, v in palette.items()}
            fit = c.height * 0.95 / tall                      # as tall as the picture allows,
            if fit >= 1:                                      # in whole pixels when there's room
                fit = int(fit)
            height = tall * fit                               # drawn with square pixels on screen,
            width = wide * fit * c.aspect                     # however tall the canvas's pixels are
            c.blit_scaled(c.width * centre - width / 2, c.height - height, rows, palette, width, height)
        if self.flash:
            colour, left = self.flash
            if left > 0.18:
                c.fill(colour)
        ox = (1 if int(self.t * 30) % 2 else -1) * round(self.shake * 4) if self.shake else 0
        c.draw(s, ox, 0)
        if self.log_open:
            self._draw_log(s, th)
            return
        if self.hidden:
            return
        box = Rect(0, pic_h, W, box_h)
        now = self.now
        speaker = self.story.cast.get(now.who) if isinstance(now, Line) and now.who else None
        inner = panel(s, box, None if speaker else self.story.title, focus=True)
        if speaker is not None:                               # the speaker's name, in their colour
            s.text(box.x + 2, box.y, f" {speaker.name} ", f"bold {speaker.colour}")
        if isinstance(now, Line):
            text = now.text[:int(self.shown_chars)]
            style = th.text if now.who else th.muted
            for i, row in enumerate(wrap(text, max(1, inner.width - 1))[:inner.height]):
                inner.text(0, i, row, style)
            if not self._typing() and int(self.t * 2) % 2:
                inner.text(max(0, inner.width - 1), inner.height - 1, "▼", th.accent)
        elif isinstance(now, Choice):
            row = 0
            if now.prompt:
                inner.text(0, 0, now.prompt[:inner.width], th.muted)
                row = 1
            for i, o in enumerate(now.options):
                if row >= inner.height:
                    break
                mark = "▶ " if i == self.cursor else "  "
                inner.text(0, row, f"{mark}{i + 1}. {o.text}"[:inner.width], th.accent if i == self.cursor else th.text)
                row += 1
        elif isinstance(now, Ending):
            inner.text(0, 0, f"— {now.title} —"[:inner.width], th.accent)
            reached = self.endings_reached
            total = len(self.story.endings) or 1
            inner.text(0, 1, tr("Endings found: {found} of {total}", found=len(reached), total=total)[:inner.width],
                       th.text)
            inner.text(0, inner.height - 1, tr("enter: leave · l: load the save")[:inner.width], th.muted)
        if self.toast_time > 0:
            s.text(max(0, W - len(self.toast) - 2), 0, f" {self.toast} ", th.accent)
        hints = [("enter", "go on"), ("b", "read back"), ("a", "auto" if not self.auto else "stop auto"),
                 ("tab", "skip"), ("h", "hide"), ("esc", "leave")]
        if self.store is not None:
            hints[4:4] = [("s", "save"), ("l", "load")]
        if isinstance(now, Choice):
            hints = [("↑↓", "choose"), ("enter", "pick"), ("b", "read back"), ("esc", "leave")]
        key_hints(s, H - 1, hints, 1)

    def _draw_log(self, s: Surface, th: Any) -> None:
        W, H = s.width, s.height
        box = Rect(2, 1, max(10, W - 4), max(4, H - 3))
        inner = panel(s, box, "Read back", focus=True)
        rows: list[tuple[str, Any]] = []
        for ln in self.reading.backlog:
            who = self.story.cast.get(ln.who)
            if who:
                rows.append((who.name, f"bold {who.colour}"))
            rows += [(row, th.text if ln.who else th.muted) for row in wrap(ln.text, max(1, inner.width - 2))]
            rows.append(("", th.text))
        end = max(0, len(rows) - self.log_scroll)
        start = max(0, end - inner.height)
        for i, (text, style) in enumerate(rows[start:end]):
            inner.text(1, i, text, style)
        key_hints(s, H - 1, [("↑↓", "scroll"), ("b", "back to the story")], 1)


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "story"
