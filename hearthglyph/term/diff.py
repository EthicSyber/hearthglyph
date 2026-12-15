"""Comparing text and JSON: changed lines grouped into hunks, with the changed characters
inside a line marked, and JSON compared key by key.

Use :class:`~hearthglyph.term.widgets.DiffView` to show a diff on screen.
"""
from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from typing import Any, Sequence

__all__ = ["DiffLine", "Hunk", "diff_lines", "unified", "Change", "diff_json", "as_lines"]


@dataclass
class DiffLine:
    """One line of a diff.

    :ivar kind: ``" "`` the same in both, ``"-"`` only in the old text, ``"+"`` only in the new
    :ivar text: the line
    :ivar old: its line number in the old text (1-based; None for an added line)
    :ivar new: its line number in the new text (None for a removed line)
    :ivar spans: for a changed line, the ``(start, end)`` character ranges that differ
    """
    kind: str
    text: str
    old: int | None
    new: int | None
    spans: list[tuple[int, int]] = field(default_factory=list)


@dataclass
class Hunk:
    """A run of changes with a little unchanged text around it."""
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[DiffLine]

    @property
    def header(self) -> str:
        """The ``@@ -a,b +c,d @@`` line."""
        def part(start: int, count: int) -> str:
            return str(start) if count == 1 else f"{start},{count}"
        return f"@@ -{part(self.old_start, self.old_count)} +{part(self.new_start, self.new_count)} @@"


def as_lines(value: Any) -> list[str]:
    """Text as lines; a list of strings as it is; anything else as indented JSON with sorted
    keys (so two objects line up key by key)."""
    if isinstance(value, str):
        return value.splitlines()
    if isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
        return [v.rstrip("\r\n") for v in value]
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, default=str).splitlines()


def _spans(a: str, b: str) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    sa: list[tuple[int, int]] = []
    sb: list[tuple[int, int]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            if i2 > i1:
                sa.append((i1, i2))
            if j2 > j1:
                sb.append((j1, j2))
    return sa, sb


def diff_lines(old: Any, new: Any, context: int = 3, ignore_space: bool = False) -> list[Hunk]:
    """The changes between two texts, as hunks.

    :param old: the old text (a string, a list of lines, or JSON-like data - see :func:`as_lines`)
    :param new: the new text
    :param context: how many unchanged lines to show around each change (a negative number
        shows everything as one hunk)
    :param ignore_space: treat lines that differ only in spacing as the same
    """
    a, b = as_lines(old), as_lines(new)
    if ignore_space:
        ka = [" ".join(x.split()) for x in a]
        kb = [" ".join(x.split()) for x in b]
    else:
        ka, kb = a, b
    sm = difflib.SequenceMatcher(None, ka, kb, autojunk=False)
    if context < 0:
        groups = [sm.get_opcodes()] if a or b else []
    else:
        groups = list(sm.get_grouped_opcodes(context))
        if groups and all(tag == "equal" for g in groups for tag, *_ in g):
            groups = []
    hunks = []
    for g in groups:
        lines: list[DiffLine] = []
        for tag, i1, i2, j1, j2 in g:
            if tag == "equal":
                lines += [DiffLine(" ", b[j1 + k], i1 + k + 1, j1 + k + 1) for k in range(i2 - i1)]
                continue
            olds = [DiffLine("-", a[i], i + 1, None) for i in range(i1, i2)]
            news = [DiffLine("+", b[j], None, j + 1) for j in range(j1, j2)]
            if tag == "replace":
                for x, y in zip(olds, news):      # mark what changed inside lines that are alike
                    if difflib.SequenceMatcher(None, x.text, y.text, autojunk=False).quick_ratio() >= 0.4:
                        x.spans, y.spans = _spans(x.text, y.text)
            lines += olds + news
        i1, j1 = g[0][1], g[0][3]
        i2, j2 = g[-1][2], g[-1][4]
        hunks.append(Hunk(i1 + 1 if i2 > i1 else i1, i2 - i1, j1 + 1 if j2 > j1 else j1, j2 - j1, lines))
    return hunks


def unified(old: Any, new: Any, old_name: str = "old", new_name: str = "new", context: int = 3) -> str:
    """A unified diff as text (what ``diff -u`` prints), or ``""`` if they're the same."""
    hunks = diff_lines(old, new, context)
    if not hunks:
        return ""
    out = [f"--- {old_name}", f"+++ {new_name}"]
    for h in hunks:
        out.append(h.header)
        out += [ln.kind + ln.text for ln in h.lines]
    return "\n".join(out) + "\n"


# ======================================================================== JSON
@dataclass
class Change:
    """One difference between two JSON values.

    :ivar path: where, like ``$.users[2].name``
    :ivar kind: ``"added"``, ``"removed"`` or ``"changed"``
    :ivar old: the old value (None when added)
    :ivar new: the new value (None when removed)
    """
    path: str
    kind: str
    old: Any = None
    new: Any = None

    def __str__(self) -> str:
        def show(v: Any) -> str:
            return json.dumps(v, ensure_ascii=False, default=str)
        if self.kind == "added":
            return f"+ {self.path}: {show(self.new)}"
        if self.kind == "removed":
            return f"- {self.path}: {show(self.old)}"
        return f"~ {self.path}: {show(self.old)} → {show(self.new)}"


def _key(k: Any) -> str:
    k = str(k)
    if k.isidentifier():
        return "." + k
    return "[" + json.dumps(k, ensure_ascii=False) + "]"


def diff_json(old: Any, new: Any, key: "str | Sequence[str] | None" = None, path: str = "$") -> list[Change]:
    """What changed between two JSON values, key by key.

    Objects are compared by key. Lists are compared by position, unless ``key`` names a field
    (like ``"id"``) that identifies the objects in them: then items are matched by that field,
    so inserting one item doesn't make every later one look changed. ``key`` may also be a list
    of field names to try in turn.

    ``1`` and ``1.0`` count as equal; ``true`` and ``1`` don't.
    """
    keys = [key] if isinstance(key, str) else list(key or [])
    out: list[Change] = []
    _walk(old, new, keys, path, out)
    return out


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


def _id_field(a: list, b: list, keys: list[str]) -> str | None:
    for k in keys:
        if (a or b) and all(isinstance(x, dict) and k in x for x in a + b):
            unique = True
            for side in (a, b):
                ids = [json.dumps(x[k], sort_keys=True, default=str) for x in side]
                unique = unique and len(set(ids)) == len(ids)
            if unique:
                return k
    return None


def _walk(a: Any, b: Any, keys: list[str], path: str, out: list[Change]) -> None:
    if isinstance(a, dict) and isinstance(b, dict):
        for k in a:
            if k not in b:
                out.append(Change(path + _key(k), "removed", a[k], None))
            else:
                _walk(a[k], b[k], keys, path + _key(k), out)
        for k in b:
            if k not in a:
                out.append(Change(path + _key(k), "added", None, b[k]))
        return
    if isinstance(a, list) and isinstance(b, list):
        idf = _id_field(a, b, keys) if keys else None
        if idf:
            def ident(x: Any) -> str:
                return json.dumps(x[idf], sort_keys=True, default=str)
            olds = {ident(x): (i, x) for i, x in enumerate(a)}
            news = {ident(x): (i, x) for i, x in enumerate(b)}
            for k, (i, x) in olds.items():
                label = f"{path}[{idf}={k}]"
                if k not in news:
                    out.append(Change(label, "removed", x, None))
                else:
                    _walk(x, news[k][1], keys, label, out)
            for k, (i, x) in news.items():
                if k not in olds:
                    out.append(Change(f"{path}[{idf}={k}]", "added", None, x))
            return
        for i in range(max(len(a), len(b))):
            p = f"{path}[{i}]"
            if i >= len(b):
                out.append(Change(p, "removed", a[i], None))
            elif i >= len(a):
                out.append(Change(p, "added", None, b[i]))
            else:
                _walk(a[i], b[i], keys, p, out)
        return
    if not _same(a, b):
        out.append(Change(path, "changed", a, b))
