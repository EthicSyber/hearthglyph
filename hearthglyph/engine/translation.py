"""Translating a visual novel: the story written once, and a file for each other language with
every line the reader sees, in the order it's read, and its translation beneath it.

A translation sits beside its story, named with the language's code: ``talos.story`` and
``talos.es.story``. ``hearthglyph translate talos.story es`` writes one to fill in (or brings an
old one up to date as the story changes), and ``hearthglyph novel talos.story --lang es`` reads
the story in that language. A translation file looks like this::

    language: es
    title: Hearth Kingdom: Lady Talos
    = Reino de Hearth: Lady Talos
    cast talos: Lady Talos
    =

    == alarm
    The alarms of Helms Gate have been screaming for an hour.
    = Las alarmas de Helms Gate llevan una hora aullando.
    halloran: The outer wall is gone, my lady.
    = El muro exterior ha caído, mi señora.
    ? Talos looks at the twenty who are left.
    = Talos mira a los veinte que quedan.
    * Rally them. The gate holds while we do.
    = Reúnelos. La puerta resiste mientras lo hagamos.
    end held: The gate holds
    = La puerta resiste

Each line of the story (narration, someone's words with who says them, a question, a choice, an
ending's title, the title and the cast's names) is followed by ``= `` and its translation. A line
left as a bare ``=`` is shown as the story has it. Only the words change: the scenes, choices,
flags and endings are the story's own, so saves carry across languages. ``{flag}`` in a line must
stay in its translation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from .novel import Option, Step, Story, StoryError, load_story

__all__ = ["Translation", "parse_translation", "load_translation", "translate", "translation_text",
           "check_translation", "progress", "translations_for", "translation_path", "untranslated", "original_for",
           "load_translated", "LANGUAGE"]

#: What a language code looks like: two or three letters, perhaps a region (``es``, ``pt-BR``).
LANGUAGE = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")
_FLAG = re.compile(r"\{([A-Za-z_][\w-]*)\}")


@dataclass
class Translation:
    """A story's words in another language: ``language`` (its code) and ``lines``, the translation
    of each line keyed by ``(scene, line)`` as the story has it (scene ``""`` for the title and
    cast). ``at`` keeps the file's line number for each."""
    language: str = ""
    lines: dict[tuple[str, str], str] = field(default_factory=dict)
    at: dict[tuple[str, str], int] = field(default_factory=dict)

    def get(self, scene: str, line: str, default: str) -> str:
        return self.lines.get((scene, line)) or default


def _fail(n: int, message: str, hint: str = "") -> StoryError:
    return StoryError(f"line {n}: {message}", hint=hint or None)


def parse_translation(text: str) -> Translation:
    """Read a translation file.

    :raises StoryError: for a mistake, naming the line (no ``language:``, a translation with no
        line above it, two lines in a row without a translation between)
    """
    tr = Translation()
    scene = ""
    pending: tuple[str, int] | None = None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("=="):
            if pending is not None:
                raise _fail(pending[1], "this line has no translation under it", "add a line: = the translation")
            scene = line[2:].strip()
            continue
        if line == "=" or line.startswith("= "):
            if pending is None:
                raise _fail(n, "a translation with no line from the story above it")
            words = line[1:].strip()
            if words:
                tr.lines[(scene, pending[0])] = words
            tr.at[(scene, pending[0])] = pending[1]
            pending = None
            continue
        if not tr.language and not scene and line.lower().startswith("language:"):
            tr.language = line.split(":", 1)[1].strip()
            if not LANGUAGE.match(tr.language):
                raise _fail(n, f"{tr.language!r} isn't a language code", "like es, fr, de or pt-BR")
            continue
        if pending is not None:
            raise _fail(pending[1], "this line has no translation under it", "add a line: = the translation")
        pending = (line, n)
    if pending is not None:
        raise _fail(pending[1], "this line has no translation under it", "add a line: = the translation")
    if not tr.language:
        raise StoryError("a translation needs a language: line at the top", hint="language: es")
    return tr


def load_translation(path: "str | Path") -> Translation:
    """Read a translation file (UTF-8).

    :raises StoryError: for a mistake in it, or a file that can't be read
    """
    try:
        text = Path(path).read_text("utf-8")
    except OSError as e:
        raise StoryError(f"couldn't read {path}", hint=str(e)) from e
    return parse_translation(text)


def _entries(story: Story) -> list[tuple[str, str]]:
    """Every line a reader sees, as ``(scene, line)`` in the order it's written, each once."""
    out: list[tuple[str, str]] = [("", f"title: {story.title}")]
    out += [("", f"cast {c.key}: {c.name}") for c in story.cast.values()]
    for name, steps in story.scenes.items():
        for s in steps:
            if s.kind == "say":
                out.append((name, f"{s.args[0]}: {s.args[2]}"))
            elif s.kind == "narrate":
                out.append((name, s.args[0]))
            elif s.kind == "choice":
                if s.args[0]:
                    out.append((name, f"? {s.args[0]}"))
                out += [(name, f"* {o.text}") for o in s.args[1]]
            elif s.kind == "end":
                out.append((name, f"end {s.args[0]}: {s.args[1]}"))
    return list(dict.fromkeys(out))


def translate(story: Story, tr: Translation) -> Story:
    """The story with its words in ``tr``'s language (lines not yet translated stay as they are).
    Scenes, choices, flags and endings are unchanged, so a save from one language loads in another."""
    def t(scene: str, key: str, default: str) -> str:
        return tr.get(scene, key, default)
    cast = {k: replace(c, name=t("", f"cast {k}: {c.name}", c.name)) for k, c in story.cast.items()}
    scenes: dict[str, list[Step]] = {}
    for name, steps in story.scenes.items():
        out = []
        for s in steps:
            if s.kind == "say":
                who, mood, words = s.args
                s = replace(s, args=(who, mood, t(name, f"{who}: {words}", words)))
            elif s.kind == "narrate":
                s = replace(s, args=(t(name, s.args[0], s.args[0]),))
            elif s.kind == "choice":
                prompt, options = s.args
                prompt = t(name, f"? {prompt}", prompt) if prompt else prompt
                options = tuple(Option(t(name, f"* {o.text}", o.text), o.go, o.when, o.sets) for o in options)
                s = replace(s, args=(prompt, options))
            elif s.kind == "end":
                s = replace(s, args=(s.args[0], t(name, f"end {s.args[0]}: {s.args[1]}", s.args[1])))
            out.append(s)
        scenes[name] = out
    return Story(title=t("", f"title: {story.title}", story.title), start=story.start, cast=cast, scenes=scenes)


def progress(story: Story, tr: Translation) -> tuple[int, int]:
    """How many of the story's lines are translated, and how many there are."""
    entries = _entries(story)
    return sum(1 for e in entries if tr.lines.get(e)), len(entries)


def untranslated(story: Story, tr: Translation) -> list[tuple[str, str]]:
    """The story's lines not yet translated, as ``(scene, line)``."""
    return [e for e in _entries(story) if not tr.lines.get(e)]


def check_translation(story: Story, tr: Translation) -> list[str]:
    """What's wrong with a translation of ``story``, as messages (empty when it's complete and
    right): a ``{flag}`` missing or added in a line, lines the story no longer has, and how many
    lines aren't translated yet."""
    problems = []
    known = set(_entries(story))
    for key, words in tr.lines.items():
        n = tr.at.get(key, 0)
        if key not in known:
            where = f"the scene {key[0]!r}" if key[0] else "the title and cast"
            problems.append(f"line {n}: the story no longer has this line in {where}: {key[1]!r}")
            continue
        if sorted(_FLAG.findall(key[1])) != sorted(_FLAG.findall(words)):
            problems.append(f"line {n}: the translation should keep {', '.join('{' + f + '}' for f in _FLAG.findall(key[1])) or 'no {flags}'}")
    done, total = progress(story, tr)
    if done < total:
        problems.append(f"{total - done} of {total} lines aren't translated yet")
    return problems


def translation_text(story: Story, language: str, tr: Translation | None = None, source: str = "") -> str:
    """A translation file for ``story`` in ``language``: every line it has, in order, each with
    its translation from ``tr`` if there is one (else a bare ``=`` to fill in). Lines in ``tr`` the
    story no longer has are kept at the end as comments, so no work is lost."""
    if not LANGUAGE.match(language):
        raise StoryError(f"{language!r} isn't a language code", hint="like es, fr, de or pt-BR")
    tr = tr or Translation(language)
    head = [f"# {story.title}: the {language} translation" + (f" of {source}" if source else ""),
            "# Under each line of the story, write it in your language after \"= \".",
            "# A line left as a bare = is shown as the story has it. Keep any {flag} as it is.",
            f"language: {language}"]
    out = head[:]
    scene = None
    for name, line in _entries(story):
        if name != scene:
            if name:
                out += ["", f"== {name}"]
            scene = name
        words = tr.lines.get((name, line), "")
        out += [line, f"= {words}" if words else "="]
    known = set(_entries(story))
    stale = [(k, w) for k, w in tr.lines.items() if k not in known]
    if stale:
        out += ["", "# Lines the story no longer has (kept so the work isn't lost):"]
        for (name, line), words in stale:
            out += [f"# [{name or 'title and cast'}] {line}", f"#   = {words}"]
    return "\n".join(out) + "\n"


def translation_path(story_path: "str | Path", language: str) -> Path:
    """Where a story's translation into ``language`` goes: ``talos.story`` → ``talos.es.story``."""
    p = Path(story_path)
    return p.with_name(f"{p.stem}.{language}{p.suffix}")


def translations_for(story_path: "str | Path") -> dict[str, Path]:
    """The translations beside a story, as ``{language: path}``."""
    p = Path(story_path)
    out = {}
    for q in sorted(p.parent.glob(f"{p.stem}.*{p.suffix}")):
        lang = q.name[len(p.stem) + 1:-len(p.suffix)] if p.suffix else q.name[len(p.stem) + 1:]
        if LANGUAGE.match(lang):
            out[lang] = q
    return out


def original_for(path: "str | Path") -> Path | None:
    """The story a translation file belongs to (``talos.es.story`` → ``talos.story``), if it's there."""
    p = Path(path)
    stem, _, lang = p.stem.rpartition(".")
    if not stem or not LANGUAGE.match(lang):
        return None
    q = p.with_name(stem + p.suffix)
    return q if q.exists() else None


def load_translated(story_path: "str | Path", language: str | None) -> Story:
    """A story read in ``language`` (its own words if None, or if it's the story's own).

    :raises StoryError: if there's no translation into that language beside it
    """
    story = load_story(story_path)
    if not language:
        return story
    path = translation_path(story_path, language)
    if not path.exists():
        have = ", ".join(translations_for(story_path)) or "none yet"
        raise StoryError(f"there's no {language} translation of {Path(story_path).name}",
                         hint=f"translations: {have}; make one with: hearthglyph translate {story_path} {language}")
    return translate(story, load_translation(path))
