"""Inline style markup: ``"[bold ember]Fire[/] deals [red]12[/red] damage"``.

* ``[style words]`` opens a style layered on top of the current one
* ``[/]`` (or ``[/anything]``) closes the most recent tag
* ``[[`` is a literal ``[``
* a bracketed word that is not a valid style (``[A]``, ``[x2]``) stays literal text
"""
from __future__ import annotations

import re
from functools import lru_cache

from ..errors import HearthValueError
from .color import Style, style as to_style, TRUECOLOR
from .width import display_width

_TAG = re.compile(r"\[\[|\[(/?)([^\[\]\n]*)\]")


@lru_cache(maxsize=2048)
def _parse_cached(text: str, base: Style) -> tuple[tuple[str, Style], ...]:
    spans: list[tuple[str, Style]] = []
    stack = [base]
    pos = 0
    buf: list[str] = []

    def emit(chunk: str) -> None:
        if chunk:
            if spans and not buf and spans[-1][1] == stack[-1]:
                spans[-1] = (spans[-1][0] + chunk, stack[-1])
            else:
                spans.append((chunk, stack[-1]))

    for m in _TAG.finditer(text):
        emit(text[pos:m.start()])
        pos = m.end()
        if m.group(0) == "[[":
            emit("[")
            continue
        closing, body = m.group(1), m.group(2)
        if closing:
            if len(stack) > 1:
                stack.pop()
            continue
        try:
            st = Style.parse(body) if body.strip() else None
        except HearthValueError:
            st = None  # not a style: keep the bracketed text literally
        if st is None:
            emit(m.group(0))
        else:
            stack.append(stack[-1] + st)
    emit(text[pos:])
    return tuple(spans)


def parse(text: str, base: "Style | str | None" = None) -> list[tuple[str, Style]]:
    """Parse markup into ``(text, Style)`` spans."""
    return list(_parse_cached(text, to_style(base)))


def strip(text: str) -> str:
    """Markup text with all tags removed."""
    return "".join(t for t, _ in _parse_cached(text, Style.NONE))  # type: ignore[attr-defined]


def length(text: str) -> int:
    """Display width of markup text."""
    return display_width(strip(text))


def escape(text: str) -> str:
    """Escape user text so brackets are never read as tags."""
    return text.replace("[", "[[")


def render(text: str, depth: int = TRUECOLOR, base: "Style | str | None" = None) -> str:
    """Markup to a string with SGR sequences (for printing outside a Screen)."""
    out = []
    for chunk, st in parse(text, base):
        out.append(chunk if st.is_plain else st.sgr(depth) + chunk + "\x1b[0m")
    return "".join(out)
