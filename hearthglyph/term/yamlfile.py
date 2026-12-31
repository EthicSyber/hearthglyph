"""Reading YAML: the part of it that settings and rule files are written in.

::

    doc = parse_yaml('''
    title: Oven too hot
    ovens: [1, 2]
    says: |
      two lines,
      kept as they are
    ''')
    doc["ovens"]                    # [1, 2]

It reads maps, lists, text in every style YAML has, comments, and files of several documents. ``null``, ``true``, ``false`` and plain numbers are what
they look like; anything else is text, as it was written: ``yes``, ``0x10``, ``007``, ``1.10`` and ``2026-12-31`` too.

What it doesn't read, it refuses with the line it's on, and never guesses at: anchors (``&``, ``*``), tags (``!``) and ``? `` keys. A key that's there twice
in one map is refused too, as one of them would be lost. Nothing in a file can run anything, or take much more room or time than its length.
"""
from __future__ import annotations

import re
from typing import Any

from ..errors import HearthglyphException

__all__ = ["parse_yaml", "parse_yaml_all", "YamlError"]

_DEEPEST = 60
_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,17})(\.\d{1,15})?")
_ESCAPES = {"0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r", "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\",
            "N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029"}
_REFUSED = {"&": "names for a part of the file (&) aren't read", "*": "a value can't begin with * unless it's in quotes", "!": "tags (!) aren't read", "%": "a value can't begin with %",
            "@": "a value can't begin with @", "`": "a value can't begin with `"}


class YamlError(HearthglyphException):
    """A YAML file can't be read. ``line`` is the number of the line that's wrong."""

    def __init__(self, message: str, line: int = 0, hint: str | None = None):
        super().__init__(f"line {line}: {message}" if line else message, hint=hint)
        self.line = line


def parse_yaml(text: str) -> Any:
    """The one document in a YAML text, as maps, lists, text, numbers, True, False and None.

    :raises YamlError: it can't be read, or there are several documents
    """
    got = parse_yaml_all(text)
    if len(got) > 1:
        raise YamlError(f"there are {len(got)} documents in it, and one was expected")
    return got[0] if got else None


def parse_yaml_all(text: str) -> list[Any]:
    """Every document in a YAML text, those between lines of ``---``. Empty ones are left out.

    :raises YamlError: it can't be read
    """
    parts: list[tuple[int, list[str]]] = [(1, [])]
    for n, line in enumerate(re.split(r"\r\n|\r|\n", text.removeprefix("\ufeff")), 1):
        if line.startswith("---") and (len(line) == 3 or line[3] in " \t"):
            parts.append((n, [" " * 3 + line[3:]]))
        elif re.match(r"\.\.\.(?:[ \t]+#|[ \t]*$)", line):
            parts.append((n + 1, []))
        elif line.startswith("%") and not any(x.strip() for x in parts[-1][1]):
            continue
        else:
            parts[-1][1].append(line)
    if parts[-1][1] and not parts[-1][1][-1]:                          # after the last line break there's nothing, not an empty line
        parts[-1][1].pop()
    out = []
    for first, lines in parts:
        reader = _Reader(lines, first)
        if reader.skip():
            out.append(reader.document())
    return out


def _plain(text: str) -> Any:
    """What a value without quotes is."""
    if text in ("", "~", "null", "Null", "NULL"):
        return None
    if text in ("true", "True", "TRUE"):
        return True
    if text in ("false", "False", "FALSE"):
        return False
    if m := _NUMBER.fullmatch(text):
        n = float(text) if m[1] else int(text)
        if str(n) == text:
            return n
    return text


def _uncommented(text: str) -> tuple[str, bool]:
    """A plain value without the comment after it, and whether there was one."""
    m = re.search(r"(?:^|[ \t])#", text)
    return (text[:m.start()].rstrip(), True) if m else (text.rstrip(), False)


class _Reader:
    """Goes through one document, line by line."""

    def __init__(self, lines: list[str], first: int) -> None:
        self.lines, self.first = lines, first
        self.at = 0
        self.deep = 0

    def wrong(self, message: str, line: int | None = None) -> YamlError:
        return YamlError(message, self.first + (self.at if line is None else line))

    def skip(self) -> bool:
        """Go to the next line that says something. False if there's none."""
        while self.at < len(self.lines):
            text = self.lines[self.at].lstrip(" ")
            if text and text[0] == "\t" and text.strip() and text.strip()[0] != "#":
                raise self.wrong("a line begins with a tab: YAML wants spaces")
            if text.strip() and text.lstrip()[0] != "#":
                return True
            self.at += 1
        return False

    def indent(self) -> int:
        line = self.lines[self.at]
        return len(line) - len(line.lstrip(" "))

    def document(self) -> Any:
        got = self.block(-1)
        if self.skip():
            raise self.wrong("this doesn't belong to what's above it: look at the spaces before it")
        return got

    # ------------------------------------------------------------ maps and lists
    def block(self, outer: int) -> Any:
        """What begins on this line, which is further in than ``outer``."""
        self.deep += 1
        if self.deep > _DEEPEST:
            raise self.wrong("it's too deep: maps and lists inside each other")
        indent = self.indent()
        text = self.lines[self.at][indent:]
        if text.startswith("-") and text[1:2] in ("", " ", "\t"):
            got: Any = self.sequence(indent)
        elif self.key(text) is not None:
            got = self.mapping(indent)
        else:
            self.lines[self.at] = text
            got = self.value(text, outer)
        self.deep -= 1
        return got

    def sequence(self, indent: int) -> list[Any]:
        out: list[Any] = []
        while self.skip() and self.indent() == indent:
            line = self.lines[self.at]
            if line[indent] != "-" or line[indent + 1:indent + 2] not in ("", " ", "\t"):
                break
            rest = line[indent + 1:]
            if not _uncommented(rest)[0].strip():
                self.at += 1
                out.append(self.block(indent) if self.skip() and self.indent() > indent else None)
                continue
            self.lines[self.at] = " " * (indent + 1 + len(rest) - len(rest.lstrip())) + rest.lstrip()
            out.append(self.block(indent))
        if self.at < len(self.lines) and self.skip() and self.indent() > indent:
            raise self.wrong("this doesn't belong to what's above it: look at the spaces before it")
        return out

    def mapping(self, indent: int) -> dict[Any, Any]:
        out: dict[Any, Any] = {}
        while self.skip() and self.indent() == indent:
            text = self.lines[self.at][indent:]
            found = self.key(text)
            if found is None:
                raise self.wrong("a key with : after it was expected here")
            key, rest = found
            if key in out:
                raise self.wrong(f"{key!r} is here twice, and only one can count")
            if not _uncommented(rest)[0].strip():
                self.at += 1
                inner = self.skip() and (self.indent() > indent or self.indent() == indent and re.match(r"-(?:[ \t]|$)", self.lines[self.at][indent:]) is not None)
                out[key] = self.block(indent if self.at < len(self.lines) and self.indent() > indent else indent - 1) if inner else None
            else:
                out[key] = self.value(rest.lstrip(), indent)
        if self.at < len(self.lines) and self.skip() and self.indent() > indent:
            raise self.wrong("this doesn't belong to what's above it: look at the spaces before it")
        return out

    def key(self, text: str) -> "tuple[Any, str] | None":
        """The key that a line begins with, and what comes after its colon. None if it isn't one."""
        if text[:1] in "\"'":
            end = _quote_end(text, 0)
            if end < 0:
                return None
            m = re.match(r"[ \t]*:(?=[ \t]|$)", text[end:])
            return (self.unquoted(text[:end], self.at), text[end + m.end():]) if m else None
        if text[:1] == "?" and text[1:2] in ("", " "):
            raise self.wrong("keys that begin with ? aren't read")
        if text[:1] in "[{|>#":
            return None
        m = re.search(r":(?=[ \t]|$)|[ \t]#", text)
        if m is None or m[0] != ":":
            return None
        if text[0] in "&!":
            raise self.wrong(_REFUSED[text[0]])
        return _key(text[:m.start()].rstrip()), text[m.end():]

    # ------------------------------------------------------------------- values
    def value(self, text: str, outer: int) -> Any:
        """A value that begins on this line, and goes on in the lines below that are further in than ``outer``."""
        c = text[0]
        if c in "|>":
            return self.literal(text, outer)
        if c in "\"'":
            start, whole = self.at, text
            if (end := _quote_end(whole, 0)) < 0:
                whole = "\n".join([text, *self.lines[self.at + 1:]])
                if (end := _quote_end(whole, 0)) < 0:
                    raise self.wrong(f"the {c} is never closed", start)
                self.at += whole.count("\n", 0, end)
                whole = whole[:(whole + "\n").index("\n", end)]
            self.rest(whole[end:])
            self.at += 1
            return self.unquoted(whole[:end], start)
        if c in "[{":
            return self.flow(text)
        if c in _REFUSED:
            raise self.wrong(_REFUSED[c])
        if re.match(r"[-?:](?:[ \t]|$)", text):
            raise self.wrong(f"a value can't begin with {c} and a space unless it's in quotes")
        said, comment = _uncommented(text)
        if re.search(r":(?:[ \t]|$)", said):
            raise self.wrong("there's a : in this value, so it needs quotes round it")
        self.at += 1
        blank, more = 0, False
        while not comment and self.at < len(self.lines):               # a value can go on in the lines below it
            line = self.lines[self.at]
            if not line.strip():
                blank += 1
                self.at += 1
                continue
            if self.indent() <= outer or line.lstrip()[0] == "#":
                break
            if self.key(line.strip()) is not None:
                raise self.wrong("this doesn't belong to what's above it: look at the spaces before it")
            part, comment = _uncommented(line.strip())
            said += ("\n" * blank or " ") + part
            blank, more = 0, True
            self.at += 1
        return said if more else _plain(said)

    def rest(self, text: str) -> None:
        """Make sure that nothing but a comment comes after a value."""
        if text.strip() and not re.match(r"[ \t]+#", text):
            raise self.wrong(f"this is left over after a value: {text.strip()[:40]}")

    def unquoted(self, text: str, line: int) -> str:
        """A text in quotes, without them."""
        body = text[1:-1]
        if text[0] == "'":
            return _folded(body).replace("''", "'")

        def escape(m: "re.Match[str]") -> str:
            c = m[1]
            if c in _ESCAPES:
                return _ESCAPES[c]
            if c == "\n":
                return ""
            size = {"x": 2, "u": 4, "U": 8}.get(c, 0)
            digits = m[2] or ""
            if not size or len(digits) < size or int(digits[:size], 16) > 0x10ffff:
                raise self.wrong(f"\\{c} isn't something that can be written in double quotes: a backslash there is \\\\", line)
            return chr(int(digits[:size], 16)) + digits[size:]
        # line breaks first, except those a backslash is before, then what the backslashes stand for
        return re.sub(r"\\(?:(?=[xuU])(.)([0-9A-Fa-f]{0,8})|([\s\S]))", lambda m: escape(m) if m[1] else escape(_One(m[3])), _folded(body, True))   # type: ignore[arg-type]

    def literal(self, text: str, outer: int) -> str:
        """The lines under a | or a >."""
        head = re.fullmatch(r"([|>])(?:([+-])([1-9])?|([1-9])([+-])?)?(?:[ \t]+#.*|[ \t]*)", text)
        if head is None:
            raise self.wrong(f"this can't come after a {text[0]}: {text[1:].strip()[:40]}")
        keep, size = head[2] or head[5] or "", int(head[3] or head[4] or 0)
        self.at += 1
        indent = max(outer, 0) + size if size else 0
        got: list[str] = []
        while self.at < len(self.lines):
            line = self.lines[self.at]
            if line.strip(" "):
                here = self.indent()
                if here <= outer or indent and here < indent:
                    break
                indent = indent or here
            got.append(line)
            self.at += 1
        got = [x[indent:] if indent else "" for x in got]
        end = len(got)
        while end and not got[end - 1]:
            end -= 1
        body, tail = got[:end], len(got) - end
        if head[1] == "|":
            said = "\n".join(body)
        else:
            said, blank = "", 0
            for n, line in enumerate(body):
                if not line:
                    blank += 1
                    continue
                apart = line[0] in " \t" or n and body[n - 1 - blank][:1] in (" ", "\t")
                said += line if not n else ("\n" * (blank + 1) if apart and said else "\n" * blank or " ") + line if said or blank == 0 else "\n" * blank + line
                blank = 0
        return said + ("" if keep == "-" or not body and keep != "+" else "\n" * (1 + tail if body else tail) if keep == "+" else "\n")

    # ------------------------------------------------------- [lists] and {maps: }
    def flow(self, text: str) -> Any:
        """A list in [ ] or a map in { }, which may go on over several lines."""
        start = self.at
        parts = [text]
        self.at += 1
        depth_at = _flow_end(text, 0, [])
        state: list[str] = depth_at[1]
        end = depth_at[0]
        size = len(text)
        while end < 0:
            if self.at >= len(self.lines):
                raise self.wrong(f"the {text[0]} is never closed", start)
            line = self.lines[self.at]
            end, state = _flow_end(line, 0, state)
            if end >= 0:
                end += size + 1
            size += len(line) + 1
            parts.append(line)
            self.at += 1
        whole = "\n".join(parts)
        self.at -= 1
        self.rest(whole[end:])
        self.at += 1
        got, _ = self.flow_value(whole[:end], 0, start, 0)
        return got

    def flow_value(self, text: str, i: int, line: int, deep: int) -> tuple[Any, int]:
        if deep > _DEEPEST:
            raise self.wrong("it's too deep: maps and lists inside each other", line)
        c = text[i]
        if c in "\"'":
            end = _quote_end(text, i)
            return self.unquoted(text[i:end], line), end
        if c not in "[{":
            m = re.compile(r"(?:[^,\[\]{}:\s#]|:(?![\s,\[\]{}])|(?<!\s)#|\s+(?![\s,\[\]{}:#]|$))+").match(text, i)
            if m is None:
                raise self.wrong(f"a value was expected in the brackets, and this is there: {text[i:i + 20].strip()}", line)
            if c in _REFUSED or re.match(r"\?(?:[\s,\]}]|$)", m[0] + text[m.end():m.end() + 1]):
                raise self.wrong(_REFUSED.get(c, "keys that begin with ? aren't read"), line)
            return _plain(re.sub(r"\s*\n\s*", " ", m[0])), m.end()
        close = "]" if c == "[" else "}"
        out: Any = [] if c == "[" else {}
        i = _blank(text, i + 1)
        while text[i] != close:
            if text[i] == ",":
                raise self.wrong("there's a comma with nothing before it", line)
            key, i = self.flow_value(text, i, line, deep + 1)
            i = _blank(text, i)
            pair = text[i] == ":"
            value: Any = None
            if pair:
                i = _blank(text, i + 1)
                if text[i] not in "," + close:
                    value, i = self.flow_value(text, i, line, deep + 1)
                    i = _blank(text, i)
            if c == "[":
                out.append({_hashed(key): value} if pair else key)
            else:
                if isinstance(key, (dict, list)):
                    raise self.wrong("a key can't be a list or a map", line)
                if key in out:
                    raise self.wrong(f"{key!r} is here twice, and only one can count", line)
                out[key] = value
            if text[i] == ",":
                i = _blank(text, i + 1)
            elif text[i] != close:
                raise self.wrong(f"a comma or a {close} was expected in the brackets before {text[i:i + 20].strip()}", line)
        return out, i + 1


class _One:
    """A single escaped letter, in the shape of a match."""

    def __init__(self, c: str) -> None:
        self.c = c

    def __getitem__(self, n: int) -> str:
        return self.c if n == 1 else ""


def _key(text: str) -> Any:
    got = _plain(text)
    return text if got is None and text else got


def _hashed(key: Any) -> Any:
    return str(key) if isinstance(key, (dict, list)) else key


def _blank(text: str, i: int) -> int:
    """Past the blanks and comments."""
    while True:
        while text[i] in " \t\n":
            i += 1
        if text[i] != "#" or i and text[i - 1] not in " \t\n":
            return i
        end = text.find("\n", i)
        i = len(text) - 1 if end < 0 else end


def _quote_end(text: str, i: int) -> int:
    """Where a quoted text that begins at ``i`` is over, or -1."""
    m = re.compile(r"'(?:[^']|'')*+'" if text[i] == "'" else r'"(?:[^"\\]|\\[\s\S])*+"').match(text, i) if _POSSESSIVE else None
    if _POSSESSIVE:
        return m.end() if m else -1
    q, n = text[i], i + 1
    while True:
        n = text.find(q, n)
        if n < 0:
            return -1
        if q == "'":
            if text[n + 1:n + 2] != "'":
                return n + 1
            n += 2
            continue
        back = n
        while back > i + 1 and text[back - 1] == "\\":
            back -= 1
        if (n - back) % 2 == 0:
            return n + 1
        n += 1


try:
    re.compile("a*+")
    _POSSESSIVE = True
except re.error:                                                       # before Python 3.11
    _POSSESSIVE = False


def _flow_end(line: str, i: int, state: list[str]) -> tuple[int, list[str]]:
    """Go over one line of what's in brackets. Gives where the last bracket closes (-1 if it doesn't yet), and what's open: brackets, and a quote."""
    while i < len(line):
        c = line[i]
        if state and state[-1] in "\"'":
            if c == "\\" and state[-1] == '"':
                i += 1
            elif c == state[-1]:
                state.pop()                                            # '' closes and opens again, which comes to the same
        elif c in "\"'" and (not i or line[i - 1] in " \t,[{:'\""):
            state.append(c)
        elif c in "[{":
            state.append(c)
        elif c in "]}":
            state.pop()
            if not state:
                return i + 1, state
        elif c == "#" and (not i or line[i - 1] in " \t"):
            break
        i += 1
    return -1, state


def _folded(text: str, double: bool = False) -> str:
    """A quoted text over several lines, put together: one line break is a space, and more are one fewer."""
    if "\n" not in text:
        return text
    lines = text.split("\n")
    out, blank, joined = [lines[0].rstrip(" \t")], 0, False
    for n, line in enumerate(lines[1:], 1):
        before = lines[n - 1].rstrip(" \t") if double and not blank else ""
        last = n == len(lines) - 1
        part = line.lstrip(" \t") if last else line.strip(" \t")
        joined = lines[n - 1].endswith("\\") and (len(before) - len(before.rstrip("\\"))) % 2 == 1
        if not part and not last and not joined:
            blank += 1
            continue
        out.append("\n" if joined else "\n" * blank or " ")            # a backslash at the end: joined with nothing between
        out.append(part)
        blank = 0
    return "".join(out)
