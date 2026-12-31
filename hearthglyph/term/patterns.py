"""Regular expressions that can't take for ever, for patterns that somebody else wrote.

Python's own ``re`` tries one way through a pattern after another, and with some patterns, such as ``(a+)+b``, a short text has more ways than could ever be
tried. A :class:`Pattern` follows every way at once instead, so the time it takes grows with the length of the text and no faster. ::

    p = Pattern(r"-e(nc?)?\\s+[A-Za-z0-9+/=]{40,}", ignore_case=True)
    p.search(command_line)               # True or False

It only says whether the pattern is somewhere in a text. It reads what most patterns are made of: ``.`` and sets, ``* + ? {n,m}``, ``|``, groups, ``^ $ \\A \\Z \\b
\\B``, ``\\d \\w \\s`` and their opposites, and ``(?i)``. What needs to go back over the text can't be done this way: looking ahead or behind (``(?=``), and
naming what an earlier group matched (``\\1``). Those are refused with a :class:`PatternError`.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Union

from ..errors import HearthglyphException

__all__ = ["Pattern", "PatternError"]

_MOST_STATES = 4000
_MOST_KEPT = 20_000
_MOST_WORK = 4_000_000
_DEEPEST = 60


class PatternError(HearthglyphException):
    """A pattern can't be read, or has something in it that isn't done here."""


_Test = Callable[[str], bool]
_START, _LINE, _WORD, _OTHER, _END = "start", "line", "word", "other", "end"


def _digit(c: str) -> bool:
    return c.isdecimal()


def _word(c: str) -> bool:
    return c.isalnum() or c == "_"


_SPACE = re.compile(r"\s")


def _space(c: str) -> bool:
    return _SPACE.match(c) is not None


_KINDS: dict[str, _Test] = {"d": _digit, "w": _word, "s": _space, "D": lambda c: not _digit(c), "W": lambda c: not _word(c), "S": lambda c: not _space(c)}
_LETTERS = {"n": "\n", "r": "\r", "t": "\t", "f": "\f", "v": "\v", "a": "\a", "e": "\x1b", "0": "\0"}
_CLASSES = {"alpha": str.isalpha, "digit": _digit, "alnum": str.isalnum, "space": _space, "upper": str.isupper, "lower": str.islower,
            "xdigit": lambda c: c in "0123456789abcdefABCDEF", "punct": lambda c: c.isprintable() and not c.isalnum() and not c.isspace()}
# a part of a pattern: ("char", test), ("at", where), ("all", parts), ("any", parts) or ("times", part, least, most)
_Part = Union["tuple[str, Any]", "tuple[str, Any, int, Any]"]


def _either(c: str) -> tuple[str, ...]:
    """A letter and its other cases."""
    return tuple({c, *(x for x in (c.lower(), c.upper()) if len(x) == 1)})


class _Parser:
    def __init__(self, text: str, ignore_case: bool, lines: bool, dot_all: bool) -> None:
        self.text, self.i = text, 0
        self.fold, self.lines, self.dot_all = ignore_case, lines, dot_all
        self.deep = 0

    def wrong(self, message: str) -> PatternError:
        return PatternError(f"{message}, in the pattern {self.text[:80]}")

    def whole(self) -> _Part:
        got = self.any_of()
        if self.i < len(self.text):
            raise self.wrong("there's a ) too many")
        return got

    def any_of(self) -> _Part:
        self.deep += 1
        if self.deep > _DEEPEST:
            raise self.wrong("there are too many groups inside each other")
        ways = [self.all_of()]
        while self.text[self.i:self.i + 1] == "|":
            self.i += 1
            ways.append(self.all_of())
        self.deep -= 1
        return ways[0] if len(ways) == 1 else ("any", ways)

    def all_of(self) -> _Part:
        out: list[_Part] = []
        while self.i < len(self.text) and self.text[self.i] not in "|)":
            part = self.one()
            if part is None:
                continue
            times = self.times()
            if times is not None:
                if part[0] == "at":
                    raise self.wrong("there's nothing to repeat")
                part = ("times", part, *times)
                if self.text[self.i:self.i + 1] == "?":                # as few as possible: it's found or not all the same
                    self.i += 1
                elif self.text[self.i:self.i + 1] == "+":
                    raise self.wrong("a + after a repeat isn't done here")
                if self.times() is not None:
                    raise self.wrong("something is repeated twice")
            out.append(part)
        return out[0] if len(out) == 1 else ("all", out)

    def times(self) -> "tuple[int, int | None] | None":
        c = self.text[self.i:self.i + 1]
        if c and c in "*+?":
            self.i += 1
            return {"*": (0, None), "+": (1, None), "?": (0, 1)}[c]
        m = re.compile(r"\{(\d{1,9})?(?:(,)(\d{1,9})?)?\}").match(self.text, self.i) if c == "{" else None
        if m is None or not (m[1] or m[3]):
            return None
        self.i = m.end()
        least = int(m[1] or 0)
        most = int(m[3]) if m[3] else None if m[2] else least
        if most is not None and most < least:
            raise self.wrong(f"{m[0]} has its numbers the wrong way round")
        if max(least, most or 0) > _MOST_STATES:
            raise self.wrong(f"{m[0]} is too many times")
        return least, most

    def one(self) -> "_Part | None":
        c = self.text[self.i]
        self.i += 1
        if c == "(":
            return self.group()
        if c == "[":
            return "char", self.set()
        if c == ".":
            return "char", (lambda x: True) if self.dot_all else (lambda x: x != "\n")
        if c == "^":
            return "at", "line start" if self.lines else "start"
        if c == "$":
            return "at", "line end" if self.lines else "last end"
        if c in "*+?":
            raise self.wrong("there's nothing to repeat")
        if c != "\\":
            return self.letter(c)
        e = self.text[self.i:self.i + 1]
        if e in ("b", "B", "A", "Z", "z"):
            self.i += 1
            return "at", {"b": "edge", "B": "no edge", "A": "start"}.get(e, "end")
        got = self.escaped()
        return ("char", got) if callable(got) else self.letter(got)

    def letter(self, c: str) -> _Part:
        some = _either(c) if self.fold else (c,)
        return "char", (lambda x: x in some) if len(some) > 1 else (lambda x: x == c)

    def escaped(self) -> "str | _Test":
        """What a backslash and the letter after it stand for."""
        if self.i >= len(self.text):
            raise self.wrong("a backslash at the end stands for nothing")
        c = self.text[self.i]
        self.i += 1
        if c in _KINDS:
            return _KINDS[c]
        if c in "xu":
            m = re.compile(r"[0-9A-Fa-f]{2}" if c == "x" else r"[0-9A-Fa-f]{4}").match(self.text, self.i) or re.compile(r"\{([0-9A-Fa-f]{1,6})\}").match(self.text, self.i)
            if m is None or int(m[0].strip("{}"), 16) > 0x10ffff:
                raise self.wrong(f"\\{c} needs the number of a letter")
            self.i = m.end()
            return chr(int(m[0].strip("{}"), 16))
        if c in _LETTERS:
            return _LETTERS[c]
        if c.isdigit() or c in "gk":
            raise self.wrong(f"what an earlier group matched (\\{c}) can't be used here")
        if c.isalpha() and c.isascii():
            raise self.wrong(f"\\{c} isn't known here")
        return c

    def group(self) -> "_Part | None":
        fold, lines, dot_all = self.fold, self.lines, self.dot_all
        if self.text[self.i:self.i + 1] == "?":
            m = re.compile(r"\?(?:P?<[A-Za-z_]\w*>|([imsu]*)(?:-([ims]+))?([:)]))").match(self.text, self.i)
            if m is None:
                what = self.text[self.i:self.i + 3]
                raise self.wrong("looking ahead or behind isn't done here" if re.match(r"\?<?[=!]", what) else f"({what[:2]} isn't done here")
            self.i = m.end()
            for flag in m[1] or "":
                self.fold, self.lines, self.dot_all = self.fold or flag == "i", self.lines or flag == "m", self.dot_all or flag == "s"
            for flag in m[2] or "":
                self.fold, self.lines, self.dot_all = self.fold and flag != "i", self.lines and flag != "m", self.dot_all and flag != "s"
            if m[3] == ")":                                            # for the rest of the group it's in
                return None
        got = self.any_of()
        if self.text[self.i:self.i + 1] != ")":
            raise self.wrong("a ( is never closed")
        self.i += 1
        self.fold, self.lines, self.dot_all = fold, lines, dot_all
        return got if got[0] != "at" else ("all", [got])

    def set(self) -> _Test:
        text = self.text
        out = text[self.i:self.i + 1] == "^"
        self.i += out
        letters: set[str] = set()
        ranges: list[tuple[str, str]] = []
        kinds: list[_Test] = []
        first = True
        while True:
            c = text[self.i:self.i + 1]
            if not c:
                raise self.wrong("a [ is never closed")
            if c == "]" and not first:
                self.i += 1
                break
            first = False
            if m := re.compile(r"\[:(\w+):\]").match(text, self.i):
                if m[1] not in _CLASSES:
                    raise self.wrong(f"{m[0]} isn't known here")
                self.i = m.end()
                kinds.append(_CLASSES[m[1]])
                continue
            low = self.member()
            if callable(low):
                kinds.append(low)
                continue
            if text[self.i:self.i + 1] == "-" and text[self.i + 1:self.i + 2] not in ("", "]"):
                here = self.i
                self.i += 1
                high = self.member()
                if callable(high):
                    self.i = here                                      # [a-\d]: the - is only a -
                    letters.add(low)
                    continue
                if high < low:
                    raise self.wrong(f"{low}-{high} is the wrong way round")
                ranges.append((low, high))
            else:
                letters.add(low)

        def has(c: str) -> bool:
            return c in letters or any(a <= c <= b for a, b in ranges) or any(k(c) for k in kinds)
        if self.fold:
            return lambda c: any(map(has, _either(c))) != out
        return lambda c: has(c) != out

    def member(self) -> "str | _Test":
        c = self.text[self.i]
        self.i += 1
        if c != "\\":
            return c
        if self.text[self.i:self.i + 1] == "b":
            self.i += 1
            return "\b"
        return self.escaped()


class _State(dict):                                                    # type: ignore[type-arg]
    """Every place in the pattern that the text so far can have led to, and where each letter leads from there."""
    __slots__ = ("places", "before")

    def __init__(self, places: frozenset[int], before: str) -> None:
        super().__init__()
        self.places, self.before = places, before


class Pattern:
    """A regular expression to look for in any text, in a time that only grows with the text's length.

    :param text: the pattern
    :param ignore_case: whether ``a`` and ``A`` are the same
    :param lines: whether ``^`` and ``$`` are where any line begins and ends, not only the text
    :param dot_all: whether ``.`` is any letter, a line break too
    :raises PatternError: it can't be read, or has something that isn't done here
    """

    def __init__(self, text: str, ignore_case: bool = False, lines: bool = False, dot_all: bool = False) -> None:
        self.text = text
        self._kind: list[str] = []
        self._what: list[Any] = []
        self._next: list[Any] = []
        self._begin = self._build(_Parser(text, ignore_case, lines, dot_all).whole(), self._add("found", None, None))
        self._states: dict[tuple[frozenset[int], str], _State] = {}
        self._kept = 0
        self._work = 0

    def __repr__(self) -> str:
        return f"Pattern({self.text!r})"

    def _add(self, kind: str, what: Any, then: Any) -> int:
        if len(self._kind) >= _MOST_STATES:
            raise PatternError(f"the pattern is too big: {self.text[:80]}", hint="numbers in {} make as many copies of what they repeat")
        self._kind.append(kind)
        self._what.append(what)
        self._next.append(then)
        return len(self._kind) - 1

    def _build(self, part: _Part, then: int) -> int:
        """Add a part that goes on to ``then``. Gives where it begins."""
        kind = part[0]
        if kind in ("char", "at"):
            return self._add(kind, part[1], then)
        if kind == "all":
            for x in reversed(part[1]):
                then = self._build(x, then)
            return then
        if kind == "any":
            return self._add("ways", None, [self._build(x, then) for x in part[1]])
        _, inner, least, most = part                                   # type: ignore[misc]
        if most is None:
            again = self._add("ways", None, [then])
            self._next[again].append(self._build(inner, again))
            then = again
        else:
            after = then
            for _ in range(most - least):
                then = self._add("ways", None, [after, self._build(inner, then)])
        for _ in range(least):
            then = self._build(inner, then)
        return then

    def _follow(self, state: _State, after: str) -> "list[int] | None":
        """The letters that can come next, for what's before and after this place in the text. None if the pattern has been found."""
        todo, seen, out = [*state.places, self._begin], set(state.places), []
        seen.add(self._begin)
        before = state.before
        while todo:
            n = todo.pop()
            kind = self._kind[n]
            if kind == "char":
                out.append(n)
                continue
            if kind == "found":
                return None
            if kind == "ways":
                more = self._next[n]
            else:
                where = self._what[n]
                if where == "start":
                    here = before == _START
                elif where == "line start":
                    here = before in (_START, _LINE)
                elif where == "end":
                    here = after == _END
                elif where == "last end":
                    here = after in (_END, "last line")
                elif where == "line end":
                    here = after in (_END, _LINE, "last line")
                else:
                    here = ((before == _WORD) != (after == _WORD)) == (where == "edge")
                more = (self._next[n],) if here else ()
            for x in more:
                if x not in seen:
                    seen.add(x)
                    todo.append(x)
        self._work += len(seen)
        return out

    def _step(self, state: _State, c: str, last: bool) -> "_State | None":
        kind = ("last line" if last else _LINE) if c == "\n" else _WORD if _word(c) else _OTHER
        some = self._follow(state, kind)
        if some is None:
            return None
        self._work += len(some)
        places = frozenset(self._next[n] for n in some if self._what[n](c))
        before = _LINE if c == "\n" else kind
        new = self._states.get((places, before))
        if new is None:
            new = self._states[places, before] = _State(places, before)
        return new

    def search(self, text: str) -> bool:
        """Whether the pattern is anywhere in a text.

        :raises PatternError: it was made to take as long as it can, and was given up
        """
        self._work = 0
        state = self._states.get((frozenset(), _START))
        if state is None:
            state = self._states[frozenset(), _START] = _State(frozenset(), _START)
        end = len(text) - 1
        for i, c in enumerate(text):
            try:
                new = state[c]
            except KeyError:
                last = i == end and c == "\n"
                new = self._step(state, c, last)
                if not last:                                           # what a line break means depends on whether it's the last thing there is
                    state[c] = new
                    self._kept += 1
                    if self._kept > _MOST_KEPT:
                        self._states.clear()
                        self._kept = 0
                if self._work > _MOST_WORK:
                    raise PatternError(f"it takes too long: {self.text[:80]}") from None
            else:
                if i == end and c == "\n":
                    new = self._step(state, c, True)
            if new is None:
                return True
            state = new
        return self._follow(state, _END) is None
