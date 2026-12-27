"""The words on screen in other languages: menus, key hints, titles, messages.

A program's words are written in its own language, straight in the code. A *words file* for
another language lists them, each followed by ``= `` and its translation, and while that language
is in use the toolkit shows the translation wherever the words appear::

    language: es
    == hearthglyph/games/title.py
    Options
    = Opciones
    ←→ change
    = ←→ cambiar

``==`` lines only say where the words come from, for the translator; a bare ``=`` (or a word not
in the file at all) shows the words as they are. With no language set nothing changes and
nothing is looked up.

Words are found where they're drawn whole: plain text drawn on a surface, menu items and their
hints, key hints, box and panel titles, dialogs (:func:`~hearthglyph.term.app.confirm`,
:func:`~hearthglyph.term.app.alert`) and toasts. Words put together from values, like
``f"Level {n}"``, can't be found that way: write them with :func:`tr` and a ``{}`` to fill in,
``tr("Level {n}", n=level)``, and the words file translates ``Level {n}``.

:func:`collect_words` reads a program's source for the words it shows, and :func:`words_text`
writes the words file to fill in (keeping what's already translated), as
``hearthglyph translate words es`` does for hearthglyph's own games.
"""
from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

from ..errors import HearthValueError

__all__ = ["tr", "known", "language", "set_language", "use_words", "add_words", "words", "parse_words", "load_words",
           "words_text", "collect_words", "LANGUAGE"]

#: What a language code looks like: two or three letters, perhaps a region (``es``, ``pt-BR``).
LANGUAGE = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")
_FIELD = re.compile(r"\{([A-Za-z_]\w*)\}")

_words: dict[str, str] = {}
_language = ""


def tr(text: str, **values: object) -> str:
    """``text`` in the language in use (as it is when there's no translation), with any
    ``{name}`` in it filled from ``values``: ``tr("Level {n}", n=3)``."""
    out = _words.get(text, text) if _words else text
    if values:
        out = _FIELD.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), out)
    return out


def known(*texts: str) -> tuple[str, ...]:
    """Name words a program shows that are put together somewhere :func:`collect_words` can't
    see (a setting's values, say), so they go in the words file; returns them as they are."""
    return texts


def translated(text: str) -> str:
    """``text`` swapped for its translation if it has one (the toolkit calls this where it draws
    words; fast when no language is in use)."""
    return _words.get(text, text) if _words else text


def language() -> str:
    """The language in use (``""`` for the words as written)."""
    return _language


def words() -> dict[str, str]:
    """The translations in use, as ``{words: translation}`` (a copy)."""
    return dict(_words)


def use_words(lang: str, table: Mapping[str, str]) -> None:
    """Use ``table`` (``{words: translation}``) for language ``lang``; ``use_words("", {})`` goes
    back to the words as written."""
    global _language
    if lang and not LANGUAGE.match(lang):
        raise HearthValueError(f"{lang!r} isn't a language code", hint="like es, fr, de or pt-BR")
    _words.clear()
    _words.update({k: v for k, v in table.items() if v})
    _language = lang


def add_words(table: Mapping[str, str]) -> None:
    """Add translations to the ones in use (a program's own, on top of the toolkit's)."""
    _words.update({k: v for k, v in table.items() if v})


def parse_words(text: str) -> tuple[str, dict[str, str]]:
    """Read a words file: its language and ``{words: translation}`` (bare ``=`` lines left out).

    :raises HearthValueError: for a mistake, naming its line
    """
    lang, table, pending = "", {}, None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("=="):
            continue
        if line == "=" or line.startswith("= "):
            if pending is None:
                raise HearthValueError(f"line {n}: a translation with no words above it")
            if line[1:].strip():
                table[pending[0]] = line[1:].strip()
            pending = None
            continue
        if not lang and line.lower().startswith("language:"):
            lang = line.split(":", 1)[1].strip()
            if not LANGUAGE.match(lang):
                raise HearthValueError(f"line {n}: {lang!r} isn't a language code", hint="like es, fr, de or pt-BR")
            continue
        if pending is not None:
            raise HearthValueError(f"line {pending[1]}: these words have no translation under them",
                                   hint="add a line: = the translation")
        pending = (raw.strip(), n)
    if pending is not None:
        raise HearthValueError(f"line {pending[1]}: these words have no translation under them",
                               hint="add a line: = the translation")
    if not lang:
        raise HearthValueError("a words file needs a language: line at the top", hint="language: es")
    return lang, table


def load_words(*paths: "str | Path") -> tuple[str, dict[str, str]]:
    """Read words files (later ones win where they translate the same words), skipping any that
    aren't there; their language and the translations together.

    :raises HearthValueError: for a mistake in one, or files in different languages
    """
    lang, table = "", {}
    for p in paths:
        p = Path(p)
        if not p.exists():
            continue
        try:
            text = p.read_text("utf-8")
        except OSError as e:
            raise HearthValueError(f"couldn't read {p}", hint=str(e)) from e
        try:
            this, more = parse_words(text)
        except HearthValueError as e:
            raise HearthValueError(f"{p.name}: {e.message}", hint=e.hint) from e
        if lang and this != lang:
            raise HearthValueError(f"{p.name} is in {this}, not {lang}")
        lang = this
        table.update(more)
    return lang, table


def set_language(lang: str, *paths: "str | Path") -> bool:
    """Use language ``lang`` from the words files at ``paths`` (those that are there); ``""``
    goes back to the words as written. False (and nothing changes) if none of them is there."""
    if not lang:
        use_words("", {})
        return True
    found, table = load_words(*paths)
    if not found:
        return False
    if found != lang:
        raise HearthValueError(f"the words files are in {found}, not {lang}")
    use_words(lang, table)
    return True


# --------------------------------------------------------------------- finding a program's words
_SHOWN = {"MenuItem": ((0,), ("label", "hint")), "_say": ((0,), ()), "say": ((0,), ()), "known": ((0, 1, 2, 3, 4, 5, 6, 7, 8, 9), ()), "confirm": ((1, 2), ("title", "body", "yes", "no")),
          "alert": ((1, 2), ("title", "body")), "toast": ((0,), ("text",)), "panel": ((2,), ("title",)),
          "box": ((), ("title", "footer")), "text": ((2,), ()), "tr": ((0,), ()), "Dialog": ((0, 1), ())}


_KEY = re.compile(r"^((ctrl|shift|alt|cmd)\+)*(\S{1,3}|enter|esc|escape|space|tab|backspace|del|delete|home|end|"
                  r"pgup|pgdn|f\d{1,2}|[a-z]+-?[a-z]*)(\s?[/·,]\s?\S+)*$")


_NOT_WORDS = re.compile(r"^([a-z]+\.)+[a-z_]+$|^[a-z_]+\.(json|py|txt|story|words|png)$|^\S+=\S*$")


def _hint_list(node: ast.AST) -> list[str]:
    """The actions in a list of key hints written out (``[("enter", "on"), ("b", "back")]``)."""
    if not isinstance(node, (ast.List, ast.Tuple)) or not node.elts:
        return []
    out = []
    for e in node.elts:
        if not (isinstance(e, ast.Tuple) and len(e.elts) == 2 and isinstance(e.elts[0], ast.Constant)
                and isinstance(e.elts[0].value, str)):
            return []
        key, actions = e.elts[0].value, _strings(e.elts[1])
        if len(key) > 14 or not _KEY.match(key) or not actions or not all(any(ch.isalpha() for ch in a)
                                                                           for a in actions):
            return []
        out += actions
    return out


def _strings(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.Tuple, ast.List)):
        return [s for e in node.elts for s in _strings(e)]
    if isinstance(node, ast.IfExp):                   # "auto" if x else "stop auto": both
        return _strings(node.body) + _strings(node.orelse)
    return []


def collect_words(paths: Iterable["str | Path"], root: "str | Path | None" = None) -> list[tuple[str, str]]:
    """The words a program shows, read from its source files (folders are searched for ``.py``
    files), as ``(file, words)`` in the order they're written, each once. Found where they're
    written whole: menu items and hints, key hints, dialogs, toasts, box and panel titles, text
    drawn on a surface, and :func:`tr`; and in the JSON catalogs of deck games (see
    :mod:`hearthglyph.engine.deck`), the names of cards, arms, foes and moves, and in metroidvania
    worlds (:mod:`hearthglyph.engine.vania`) the names of areas, rooms and foes. ``root`` makes the file
    names relative."""
    paths = list(paths)
    files: list[Path] = []
    for p in paths:
        p = Path(p)
        files += sorted(p.rglob("*.py")) if p.is_dir() else [p]
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for f in files:
        try:
            tree = ast.parse(f.read_text("utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        name = str(f.relative_to(root)) if root is not None else str(f)
        nodes = sorted((n for n in ast.walk(tree) if isinstance(n, (ast.Call, ast.List))),
                       key=lambda n: (n.lineno, n.col_offset))
        for call in nodes:
            if isinstance(call, ast.List):              # key hints kept in a list for later
                found = _hint_list(call)
                for s in found:
                    if s not in seen and not s.startswith(("#", "=")):
                        seen.add(s)
                        out.append((name, s))
                continue
            fn = call.func
            what = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", None)
            found: list[str] = []
            if what == "key_hints" and len(call.args) >= 3 and isinstance(call.args[2], (ast.List, ast.Tuple)):
                found = [s for e in call.args[2].elts if isinstance(e, ast.Tuple) and len(e.elts) == 2
                         for s in _strings(e.elts[1])]
            elif what in _SHOWN:
                at, names = _SHOWN[what]
                if what == "Dialog" and len(call.args) > 2:
                    found += _strings(call.args[2])
                found += [s for i in at if i < len(call.args) for s in _strings(call.args[i])
                          if what != "text" or isinstance(call.args[i], ast.Constant)]
                found += [s for k in call.keywords if k.arg in names for s in _strings(k.value)]
            for s in found:
                s = s.strip()
                if (any(ch.isalpha() for ch in s) and "\n" not in s and s not in seen
                        and not s.startswith(("#", "=", "[")) and not _NOT_WORDS.match(s)):
                    seen.add(s)
                    out.append((name, s))
    for p in paths:                                     # and the words of deck games kept as data
        p = Path(p)
        for f in sorted(p.rglob("*.json")) if p.is_dir() else [p] if p.suffix == ".json" else []:
            name = str(f.relative_to(root)) if root is not None else str(f)
            for s in _deck_words(f):
                if s not in seen:
                    seen.add(s)
                    out.append((name, s))
    return out


def _deck_words(path: Path) -> list[str]:
    """The names a deck game's catalog shows (its title, cards, their text, arms, foes and
    their moves), or a metroidvania's world (its title, areas, rooms and foes), or nothing for a
    JSON file that's neither."""
    import json
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, dict) and isinstance(data.get("rooms"), dict) and "screen" in data:   # a metroidvania's world
        found = [data.get("title"), *(data.get("areas") or {}).values()]
        found += [r.get("name") for r in data["rooms"].values() if isinstance(r, dict)]
        found += [r["hint"].get("text") for r in data["rooms"].values()
                  if isinstance(r, dict) and isinstance(r.get("hint"), dict)]
        found += [f.get("name") for f in (data.get("foes") or {}).values() if isinstance(f, dict)]
        return [s.strip() for s in found if isinstance(s, str) and s.strip()]
    if not isinstance(data, dict) or not isinstance(data.get("cards"), list) or not isinstance(data.get("foes"), list):
        return []
    found = [data.get("title")]
    for c in data["cards"]:
        if isinstance(c, dict):
            found += [c.get("name"), c.get("text")]
    found += [a.get("name") for a in data.get("arms") or [] if isinstance(a, dict)]
    for foe in data["foes"]:
        if isinstance(foe, dict):
            found.append(foe.get("name"))
            found += [m.get("name") for m in foe.get("moves") or [] if isinstance(m, dict)]
    return [s.strip() for s in found if isinstance(s, str) and s.strip()]


def words_text(found: Iterable[tuple[str, str]], lang: str, old: Mapping[str, str] | None = None,
               title: str = "") -> str:
    """A words file for ``lang``: each of ``found`` (``(file, words)``, as :func:`collect_words`
    gives) under its file, with its translation from ``old`` where there is one. Translations in
    ``old`` of words no longer found are kept at the end as comments."""
    if not LANGUAGE.match(lang):
        raise HearthValueError(f"{lang!r} isn't a language code", hint="like es, fr, de or pt-BR")
    old = old or {}
    out = [f"# {title or 'The words on screen'}: {lang}",
           "# Under each line is its translation, after \"= \". A bare = shows the words as they are.",
           "# Keep anything in {braces}, and keys' names (enter, esc, ←→) as they are.",
           f"language: {lang}"]
    where, known = None, set()
    for f, text in found:
        if f != where:
            out += ["", f"== {f}"]
            where = f
        known.add(text)
        out += [text, f"= {old[text]}" if old.get(text) else "="]
    gone = [(k, v) for k, v in old.items() if k not in known and v]
    if gone:
        out += ["", "# Words no longer shown (kept so the work isn't lost):"]
        for k, v in gone:
            out += [f"# {k}", f"#   = {v}"]
    return "\n".join(out) + "\n"
