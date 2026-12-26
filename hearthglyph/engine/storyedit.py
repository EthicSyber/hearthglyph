"""Writing a visual novel: the story's text on the left, and on the right a map of its scenes
and where each one leads, redrawn as you type, with what's wrong with it underneath.

The scene your cursor is in is lit on the map, with the endings that can be reached from it.
``ctrl+t`` plays the story from the start and ``ctrl+p`` from the scene you're in, in the reader,
:class:`~hearthglyph.engine.novel.NovelScene`; to start from a scene it reads the story up to it
quietly, choosing the way there (:func:`read_to`), so the flags and the stage are as they'd be. ``ctrl+o`` follows the
jump or choice on the line you're on to its scene; ``ctrl+g`` goes to the line of the first
mistake. ``ctrl+s`` keeps it; ``esc`` goes back, asking first if there are changes.

The pieces the map is built from are plain functions, for tools of your own::

    story = parse_story(text)
    story_map(story)["alarm"]       # [Exit("choice", "rally", "Rally the guard"), ...]
    endings_from(story, "alarm")    # ["held", "light", ...]

See :mod:`hearthglyph.engine.novel` for what a story can say.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ..errors import HearthglyphException
from ..term import Key, Rect, Scene, Surface, TextArea, atomic_write, confirm, key_hints, panel
from ..term import current_theme as theme
from ..term.width import wrap
from .novel import (Choice, Ending, NovelArt, NovelScene, Reading, Story, StoryError, check_story, load_story,
                    parse_story)
from .translation import (Translation, check_translation, original_for, parse_translation, progress, translate,
                          translation_text, untranslated)

__all__ = ["Exit", "StoryEditor", "STARTER", "endings_from", "path_to", "read_to", "scene_at", "scene_lines",
           "story_map", "storyedit"]

WORDS_A_MINUTE = 200           # how fast a story is read, for the time it takes

STARTER = """\
title: A new story
start: opening

cast guide = The guide, #7ad7ff, lady

== opening
bg dawn
show guide
guide: You're awake. Good. We haven't much time.
? What do you do?
* Ask where you are -> where
* Follow without a word -> road {set trust += 1}

== where
guide: Somewhere between one story and the next.
-> road

== road
The road runs on, out of the light.
if trust -> trusted
end alone Walking alone

== trusted
guide (smile): You'll do.
end together Together
"""

_HEADER = re.compile(r"^\s*==\s*(\S+)")
_MISSING = re.compile(r"there's no scene called '([^']+)'")
_ARROW = re.compile(r"->\s*([A-Za-z_][\w-]*)")


@dataclass(frozen=True)
class Exit:
    """One way out of a scene: ``kind`` is ``go`` (``-> scene``), ``if`` (a jump when its
    condition holds), ``choice`` (a choice's option, ``label`` its words) or ``end`` (an ending,
    ``target`` its name and ``label`` its title)."""
    kind: str
    target: str
    label: str = ""


def scene_lines(text: str) -> dict[str, int]:
    """Where each scene starts in a story's text, as ``{name: line}`` (lines count from 1), in
    the order they're written. Works on text with mistakes in it too."""
    out: dict[str, int] = {}
    for n, line in enumerate(text.splitlines(), 1):
        m = _HEADER.match(line)
        if m:
            out.setdefault(m.group(1), n)
    return out


def scene_at(text: str, line: int) -> str | None:
    """The scene the given line (from 1) is in, or None before the first scene."""
    found = None
    for name, at in scene_lines(text).items():
        if at <= line:
            found = name
    return found


def story_map(story: Story) -> dict[str, list[Exit]]:
    """Every scene of a story with its ways out, in the order they're written."""
    out: dict[str, list[Exit]] = {}
    for name, steps in story.scenes.items():
        exits: list[Exit] = []
        for s in steps:
            if s.kind == "go":
                exits.append(Exit("go", s.args[-1]))
            elif s.kind == "if":
                exits.append(Exit("if", s.args[-1], s.args[0]))
            elif s.kind == "choice":
                exits += [Exit("choice", o.go, o.text) for o in s.args[1]]
            elif s.kind == "end":
                exits.append(Exit("end", s.args[0], s.args[1]))
        out[name] = exits
    return out


def endings_from(story: Story, scene: str) -> list[str]:
    """The endings a reader could reach from ``scene``, in the order they're written, taking
    every jump and choice as open (conditions aren't weighed)."""
    paths = story_map(story)
    seen, todo, found = set(), [scene], set()
    while todo:
        here = todo.pop()
        if here in seen or here not in paths:
            continue
        seen.add(here)
        for e in paths[here]:
            if e.kind == "end":
                found.add(e.target)
            else:
                todo.append(e.target)
    return [name for name in story.endings if name in found]


def path_to(story: Story, start: str, scene: str) -> list[str] | None:
    """The shortest run of scenes from ``start`` to ``scene`` (both included), taking every jump
    and choice as open, or None if ``scene`` can't be reached from there."""
    paths = story_map(story)
    came: dict[str, str | None] = {start: None}
    todo = [start]
    while todo:
        here = todo.pop(0)
        if here == scene:
            out = [here]
            while came[out[-1]] is not None:
                out.append(came[out[-1]])
            return out[::-1]
        for e in paths.get(here, []):
            if e.kind != "end" and e.target not in came and e.target in story.scenes:
                came[e.target] = here
                todo.append(e.target)
    return None


def read_to(story: Story, scene: str, limit: int = 20000) -> dict[str, Any] | None:
    """Read ``story`` from its start to the beginning of ``scene`` and return the place as
    :meth:`Reading.save` data, with the flags set and the stage as they'd be by then; None if no
    way of choosing gets there. At each choice it tries the way that looks shortest first, and
    others when a condition turns the reading aside."""
    left = [limit]

    def walk(r: Reading, now: Any) -> dict[str, Any] | None:
        while left[0] > 0:
            left[0] -= 1
            if r.scene == scene:
                return r.save()
            if isinstance(now, Ending):
                return None
            if isinstance(now, Choice):
                route = path_to(story, r.scene, scene)
                want = route[1] if route and len(route) > 1 else None
                order = sorted((i for i, o in enumerate(now.options) if path_to(story, o.go, scene)),
                               key=lambda i: now.options[i].go != want)
                here = r.save()
                for i in order:
                    branch = Reading(story)
                    branch.load(here)
                    found = walk(branch, branch.choose(i))
                    if found is not None:
                        return found
                return None
            now = r.next()
        return None

    r = Reading(story)
    return walk(r, r.next())


class StoryEditor(Scene):
    """Edit a story's ``text``. ``path`` is where ``ctrl+s`` writes it (or call ``on_save(text)``
    instead); ``art`` is what the reader draws when you play it (silhouettes without).

    With ``translating`` (the story itself), the text is a translation of it
    (:mod:`hearthglyph.engine.translation`): the map shows how many lines each scene still has to
    translate, ``ctrl+g`` goes to the next line not yet translated, and playing reads the story in
    the translation's language."""

    def __init__(self, text: str = STARTER, path: "str | Path | None" = None,
                 on_save: Callable[[str], Any] | None = None, art: NovelArt | None = None,
                 translating: Story | None = None):
        self.path = Path(path) if path is not None else None
        self.on_save, self.art, self.translating = on_save, art, translating
        self.translation: Translation | None = None
        self.original = text
        self.area = TextArea(text, line_numbers=True, tab_size=2, on_change=lambda _t: self._recheck())
        self.area.focused = True
        self.story: Story | None = None
        self.readable = False                # the text reads as a story as it stands
        self.stale = False                   # the map is the last story that could be read
        self.missing: set[str] = set()       # scenes jumped to that aren't written yet
        self.problems: list[str] = []
        self.scroll = 0
        self._recheck()

    # -------------------------------------------------------------- reading it as you type
    @property
    def text(self) -> str:
        return "\n".join(self.area.lines)

    def _recheck(self) -> None:
        text = self.text
        if self.translating is not None:
            try:
                self.translation = parse_translation(text)
            except StoryError as e:
                self.problems = [str(e)]
                self.readable = False
                self.stale = self.story is not None
                return
            self.problems = check_translation(self.translating, self.translation)
            self.story = translate(self.translating, self.translation)
            self.readable, self.stale = True, False
            return
        self.problems = check_story(text)
        missing: set[str] = set()
        for _ in range(50):                  # a jump to an unwritten scene still maps: stand one in
            try:
                story = parse_story(text + "".join(f"\n== {m}\n-> {m}\n" for m in sorted(missing)))
            except StoryError as e:
                m = _MISSING.search(str(e))
                if m and m.group(1) not in missing:
                    missing.add(m.group(1))
                    continue
                self.readable = False
                self.stale = self.story is not None
                return
            for m in missing:
                del story.scenes[m]
            self.story, self.missing, self.stale = story, missing, False
            self.readable = not missing
            return

    @property
    def errors(self) -> list[str]:
        """The problems that stop the story being read (the rest are warnings)."""
        return [] if self.readable else self.problems

    @property
    def changed(self) -> bool:
        return self.text != self.original

    @property
    def scene(self) -> str | None:
        """The scene the cursor is in."""
        return scene_at(self.text, self.area.row + 1)

    # -------------------------------------------------------------- doing things
    def save(self) -> bool:
        text = self.text.rstrip("\n") + "\n"
        try:
            if self.on_save is not None:
                self.on_save(text)
            elif self.path is not None:
                atomic_write(self.path, text)
            else:
                return False
        except (HearthglyphException, OSError) as e:
            self._toast(f"Couldn't keep it: {e}", "error")
            return False
        self.original = self.text
        self._toast("Kept" + (" (it has mistakes)" if self.errors else ""), "warn" if self.errors else "ok")
        return True

    def play(self, scene: str | None = None) -> bool:
        """Read the story in the reader, from ``scene`` (the start if None)."""
        if self.errors or self.story is None:
            self._toast("Fix the mistake first (ctrl+g goes to it)", "warn")
            return False
        story, place = self.story, None
        if scene is not None and scene != story.start:
            place = read_to(story, scene)        # read up to it, so the flags and stage are set
            if place is None:
                story = replace(story, start=scene)
        reader = NovelScene(story, self.art, name="storyedit")
        if place is not None:
            reader.reading.load(place)
            reader.shown_chars = 0.0
            reader._cues()
        reader.back = lambda: self.app.pop(reader)
        reader.on_end = None
        self.app.push(reader)
        return True

    def follow(self) -> bool:
        """Go to the scene the jump or choice on the cursor's line leads to."""
        if self.translating is not None:
            return False
        m = _ARROW.search(self.area.lines[self.area.row])
        if not m:
            return False
        at = scene_lines(self.text).get(m.group(1))
        if at is None:
            self._toast(f"There's no scene called {m.group(1)!r} yet", "warn")
            return False
        self.area.goto(at - 1)
        return True

    def next_untranslated(self) -> bool:
        """Go to the next line of a translation still to fill in (a bare ``=``), round from the top."""
        lines = self.area.lines
        n = len(lines)
        for k in range(1, n + 1):
            i = (self.area.row + k) % n
            if lines[i].strip() == "=":
                self.area.goto(i, 1)
                return True
        return False

    def first_problem(self) -> bool:
        """Go to the line of the first problem that names one (in a translation with no mistakes,
        to the next line still to translate)."""
        if self.translating is not None and not self.errors:
            return self.next_untranslated()
        for p in self.problems:
            m = re.match(r"line (\d+)", p)
            if m:
                self.area.goto(int(m.group(1)) - 1)
                return True
            m = re.search(r"scene '([^']+)'", p)
            if m and m.group(1) in scene_lines(self.text):
                self.area.goto(scene_lines(self.text)[m.group(1)] - 1)
                return True
        return False

    def leave(self) -> None:
        if not self.changed:
            self.app.pop(self)
            return
        confirm(self.app, "Leave the story?", "Your changes to it won't be kept.", lambda: self.app.pop(self),
                yes="Leave it", no="Keep writing")

    def _toast(self, text: str, kind: str = "info") -> None:
        app = getattr(self, "app", None)
        if app is not None:
            app.toast(text, kind, 2)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            k = str(ev)
            if k == "ctrl+s":
                self.save()
                return True
            if k == "ctrl+t":
                self.play()
                return True
            if k == "ctrl+p":
                self.play(self.scene)
                return True
            if k == "ctrl+o":
                self.follow()
                return True
            if k == "ctrl+g":
                self.first_problem()
                return True
            if k == "escape":
                self.leave()
                return True
        self.area.handle(ev)
        return True

    # -------------------------------------------------------------- the map
    def map_lines(self) -> list[tuple[str, str]]:
        """The map as lines of text, each with what it is: ``scene``, ``here`` (the scene the
        cursor is in), ``go``, ``choice``, ``if``, ``end`` or ``missing`` (a jump to a scene
        that isn't written yet); for a translation, each scene with ``todo`` when it still has
        lines to translate."""
        if self.story is None:
            return []
        out: list[tuple[str, str]] = []
        here = self.scene
        if self.translating is not None and self.translation is not None:
            left: dict[str, int] = {}
            for scene, _line in untranslated(self.translating, self.translation):
                left[scene] = left.get(scene, 0) + 1
            for name in ["", *self.translating.scenes]:
                label = name or "title and cast"
                todo = left.get(name, 0)
                kind = "here" if name == (here or "") else ("todo" if todo else "scene")
                out.append((f"{label}: {todo} to translate" if todo else f"{label} ✓", kind))
            return out
        for name, exits in story_map(self.story).items():
            if name in self.missing:
                continue
            start = " (start)" if name == self.story.start else ""
            out.append((f"{name}{start}", "here" if name == here else "scene"))
            for e in exits:
                if e.kind == "end":
                    out.append((f"  ✦ {e.label}", "end"))
                    continue
                missing = e.target not in self.story.scenes
                if e.kind == "choice":
                    out.append((f"  ▸ {e.target}: {e.label}", "missing" if missing else "choice"))
                elif e.kind == "if":
                    out.append((f"  → {e.target} if {e.label}", "missing" if missing else "if"))
                else:
                    out.append((f"  → {e.target}", "missing" if missing else "go"))
        return out

    def summary(self) -> str:
        if self.story is None:
            return ""
        if self.translating is not None and self.translation is not None:
            done, total = progress(self.translating, self.translation)
            return f"{self.translation.language}: {done} of {total} lines translated"
        words = self.story.words()
        mins = max(1, round(words / WORDS_A_MINUTE))
        return f"{len(self.story.scenes)} scenes · {len(self.story.endings)} endings · {words} words · ~{mins} min"

    def draw(self, s: Surface) -> None:
        th = theme()
        side = max(30, min(52, s.width * 2 // 5))
        left = Rect(0, 0, s.width - side, s.height - 1)
        name = self.path.name if self.path else (self.story.title if self.story else "story")
        inner = panel(s, left, f"{name}{' •' if self.changed else ''}", focus=True)
        self.area.draw(inner)

        notes: list[tuple[str, Any]] = []
        for p in self.problems:
            bad = p in self.errors
            for i, line in enumerate(wrap(p, side - 6) or [p]):
                mark = ("✗ " if bad else "! ") if i == 0 else "  "
                notes.append((mark + line, th.bad if bad else th.warn))
        low = min(len(notes) + 2, max(3, (s.height - 1) // 3)) if notes else 0
        right = Rect(s.width - side, 0, side, s.height - 1 - low)
        title = "Map (as last read)" if self.stale else ("Translation" if self.translating is not None else "Map")
        box = panel(s, right, title)
        if box.height <= 0:
            return
        box.text(0, 0, self.summary()[:box.width], th.muted)
        here = self.scene
        y = 1
        if self.story is not None and here in self.story.scenes and not self.stale and self.translating is None:
            ends = endings_from(self.story, here)
            names = ", ".join(self.story.endings[e] for e in ends) or "none"
            for line in wrap(f"From {here}: {names}", box.width)[:2]:
                box.text(0, y, line, th.accent)
                y += 1
        rows = self.map_lines()
        view = max(0, box.height - y)
        if view:
            at = next((i for i, (_t, k) in enumerate(rows) if k == "here"), 0)
            if at < self.scroll:
                self.scroll = at
            elif at >= self.scroll + view:
                self.scroll = at - view + 1
            self.scroll = max(0, min(self.scroll, max(0, len(rows) - view)))
            styles = {"here": th.accent, "scene": th.text, "go": th.muted, "choice": th.text, "if": th.muted,
                      "end": th.good, "missing": th.bad, "todo": th.warn}
            for i, (line, kind) in enumerate(rows[self.scroll:self.scroll + view]):
                box.text(0, y + i, (("▶ " if kind == "here" else "") + line)[:box.width], styles[kind])
        if notes:
            pbox = panel(s, Rect(s.width - side, s.height - 1 - low, side, low), "Problems")
            for i, (line, style) in enumerate(notes[:pbox.height]):
                pbox.text(0, i, line[:pbox.width], style)
        if self.translating is not None:
            hints = [("ctrl+s", "keep"), ("ctrl+t", "play"), ("ctrl+p", "from here"),
                     ("ctrl+g", "next to translate" if not self.errors else "mistake"), ("esc", "back")]
        else:
            hints = [("ctrl+s", "keep"), ("ctrl+t", "play"), ("ctrl+p", "from here"), ("ctrl+o", "follow"),
                     ("ctrl+g", "mistake"), ("esc", "back")]
        key_hints(s, s.height - 1, hints, 1)


def storyedit(path: "str | Path | None" = None, art: NovelArt | None = None) -> StoryEditor:
    """The story editor for a file: what it says if it's there, else a story to start from, kept
    to that file (``story.story`` in this folder when no file is given). A file named for a story
    and a language beside that story (``talos.es.story`` beside ``talos.story``) is edited as its
    translation, started for you if it isn't there yet."""
    p = Path(path) if path is not None else Path("story.story")
    source = original_for(p)                       # talos.es.story beside talos.story: a translation
    original = load_story(source) if source is not None else None
    try:
        if p.exists():
            text = p.read_text("utf-8")
        elif original is not None:
            text = translation_text(original, p.stem.rpartition(".")[2], source=source.name)
        else:
            text = STARTER
    except OSError as e:
        raise StoryError(f"couldn't read {p}", hint=str(e)) from e
    return StoryEditor(text, p, art=art, translating=original)
