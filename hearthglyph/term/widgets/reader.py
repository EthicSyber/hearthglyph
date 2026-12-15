"""Reading widgets: a Markdown viewer and a code viewer with syntax highlighting.

* :func:`highlight` splits source code into coloured tokens (Python, JSON, TOML/INI, shell);
  :func:`language_for` guesses the language from a file name.
* :class:`CodeView` shows code with line numbers, a current line, and scrolling both ways.
* :class:`Markdown` renders a useful subset of Markdown: headings, paragraphs, **bold**,
  *italic*, ``code``, ~~strike~~, links (clickable where the terminal supports it), lists,
  quotes, rules, tables and fenced code blocks, all word-wrapped to the width you give it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterator

from ..buffer import Surface
from ..color import Style
from ..keys import Key, Mouse
from ..width import display_width, graphemes
from .basic import DOWN_KEYS, UP_KEYS, T, Widget, scrollbar

Span = tuple[str, Style]
Line = list[Span]

# ===================================================================== highlighting
PY_KEYWORDS = frozenset("""False None True and as assert async await break case class continue def del elif else
except finally for from global if import in is lambda match nonlocal not or pass raise return try type while with
yield""".split())
PY_BUILTINS = frozenset("""abs all any bool bytes callable chr dict dir divmod enumerate filter float format frozenset
getattr hasattr hash hex id input int isinstance issubclass iter len list map max min next object open ord pow print
property range repr reversed round set setattr slice sorted staticmethod classmethod str sum super tuple type vars zip
self cls Exception ValueError TypeError KeyError IndexError RuntimeError OSError""".split())
SH_KEYWORDS = frozenset("if then else elif fi for while do done case esac in function return export local".split())

_PY = re.compile(r"""
 (?P<comment>\#[^\n]*)
|(?P<string>(?:[rRbBuUfF]{1,2})?(?:\"\"\"[\s\S]*?(?:\"\"\"|\Z)|'''[\s\S]*?(?:'''|\Z)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?))
|(?P<decorator>(?<![\w)\]])@[A-Za-z_][\w.]*)
|(?P<number>\b(?:0[xXoObB][\da-fA-F_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?j?|\.\d+)\b)
|(?P<word>[A-Za-z_]\w*)
|(?P<op>[-+*/%=<>!&|^~:]+|[()\[\]{},.;])
""", re.X)
_JSON = re.compile(r"""
 (?P<key>"(?:\\.|[^"\\\n])*"(?=\s*:))
|(?P<string>"(?:\\.|[^"\\\n])*"?)
|(?P<number>-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)
|(?P<keyword>\b(?:true|false|null)\b)
|(?P<op>[{}\[\],:])
""", re.X)
_TOML = re.compile(r"""
 (?P<comment>[\#;][^\n]*)
|(?P<heading>^\s*\[\[?[^\]\n]*\]\]?)
|(?P<key>^\s*[A-Za-z0-9_.\-"]+(?=\s*=))
|(?P<string>\"\"\"[\s\S]*?(?:\"\"\"|\Z)|"(?:\\.|[^"\\\n])*"?|'[^'\n]*'?)
|(?P<number>\b\d[\d_]*(?:\.\d+)?\b)
|(?P<keyword>\b(?:true|false)\b)
|(?P<op>[=\[\],{}])
""", re.X | re.M)
_SH = re.compile(r"""
 (?P<comment>(?<![\w$])\#[^\n]*)
|(?P<string>"(?:\\.|[^"\\])*"?|'[^']*'?)
|(?P<variable>\$\{?[A-Za-z_][\w]*\}?|\$[0-9@#?*$!])
|(?P<flag>(?<=\s)--?[A-Za-z][\w-]*)
|(?P<word>[A-Za-z_][\w-]*)
|(?P<op>[|&;<>()]+)
""", re.X)

LANGUAGES = {"python": _PY, "json": _JSON, "toml": _TOML, "ini": _TOML, "shell": _SH}
_EXT = {".py": "python", ".pyi": "python", ".json": "json", ".toml": "toml", ".ini": "ini", ".cfg": "ini",
        ".sh": "shell", ".bash": "shell", ".zsh": "shell", ".md": "markdown", ".markdown": "markdown"}
_ALIASES = {"py": "python", "python3": "python", "sh": "shell", "bash": "shell", "zsh": "shell", "console": "shell",
            "cfg": "ini", "jsonc": "json"}


def language_for(name: str) -> str | None:
    """The language for a file name (``"python"`` for ``x.py``), or ``None``."""
    low = name.lower()
    for ext, lang in _EXT.items():
        if low.endswith(ext):
            return lang
    return None


def _norm_lang(language: str | None) -> str | None:
    if not language:
        return None
    language = language.lower().strip()
    return _ALIASES.get(language, language)


def tokens(code: str, language: str | None) -> Iterator[tuple[str, str]]:
    """``(text, kind)`` pieces of ``code``. Kinds: keyword, builtin, string, number, comment,
    function, class, decorator, key, heading, variable, flag, op and plain."""
    rx = LANGUAGES.get(_norm_lang(language) or "")
    if rx is None:
        yield code, "plain"
        return
    pos, prev_word = 0, ""
    lang = _norm_lang(language)
    for m in rx.finditer(code):
        if m.start() > pos:
            yield code[pos:m.start()], "plain"
        kind = m.lastgroup or "plain"
        text = m.group()
        if kind == "word":
            if lang == "python":
                if prev_word == "def":
                    kind = "function"
                elif prev_word == "class":
                    kind = "class"
                elif text in PY_KEYWORDS:
                    kind = "keyword"
                elif text in PY_BUILTINS:
                    kind = "builtin"
                else:
                    kind = "plain"
            else:
                kind = "keyword" if text in SH_KEYWORDS else ("function" if pos == 0 or code[pos - 1:pos] in "\n|;&("
                                                              and not prev_word else "plain")
            prev_word = text
        elif kind not in ("op",) or text not in "()":
            prev_word = "" if kind != "plain" else prev_word
        yield text, kind
        pos = m.end()
    if pos < len(code):
        yield code[pos:], "plain"


def code_styles() -> dict[str, Style]:
    """Token kind → style, from the current theme."""
    th = T()
    return {
        "keyword": th.accent, "builtin": th.info, "string": th.good, "number": th.magic,
        "comment": th.muted + Style.parse("italic"), "function": th.title, "class": th.title,
        "decorator": th.warn, "key": th.info, "heading": th.title, "variable": th.magic, "flag": th.warn,
        "op": th.muted, "plain": th.text,
    }


def highlight(code: str, language: str | None = None) -> list[Line]:
    """``code`` as lines of ``(text, style)`` spans, highlighted for ``language``. Tabs become 4 spaces."""
    styles = code_styles()
    lines: list[Line] = [[]]
    for text, kind in tokens(code.replace("\t", "    "), language):
        st = styles.get(kind, styles["plain"])
        parts = text.split("\n")
        for i, part in enumerate(parts):
            if i:
                lines.append([])
            if part:
                lines[-1].append((part, st))
    return lines


def _draw_spans(s: Surface, x: int, y: int, spans: Line, skip: int = 0, base: Style | None = None) -> int:
    """Draw spans on one row, skipping the first ``skip`` columns (horizontal scroll)."""
    for text, st in spans:
        if base is not None:
            st = base + st if st.bg is None else st
        if skip:
            w = display_width(text)
            if w <= skip:
                skip -= w
                continue
            cut = []
            for g in graphemes(text):
                if skip > 0:
                    skip -= display_width(g)
                    continue
                cut.append(g)
            text = "".join(cut)
        x = s.text(x, y, text, st)
        if x >= s.width:
            break
    return x


# ========================================================================= CodeView
class CodeView(Widget):
    """Source code with highlighting, line numbers and a current line.

    Keys (when focused): ↑↓ move the current line, ←→ scroll sideways, pageup/pagedown,
    home/end; the mouse wheel scrolls.

    :param language: ``"python"``, ``"json"``, ``"toml"``, ``"ini"``, ``"shell"``, or ``None`` for
        plain text; guessed from ``path`` when not given
    """
    can_focus = True

    def __init__(self, text: str = "", language: str | None = None, path: str | None = None,
                 line_numbers: bool = True, on_line: Callable[[int], None] | None = None):
        super().__init__()
        self.language = _norm_lang(language) or (language_for(path) if path else None)
        self.line_numbers = line_numbers
        self.on_line = on_line
        self.line = 0
        self.offset = 0
        self.xoffset = 0
        self._height = 1
        self.set_text(text)

    def set_text(self, text: str, language: str | None = None) -> None:
        """Replace the code (and optionally the language); back to the top."""
        if language is not None:
            self.language = _norm_lang(language)
        self.text = text
        self.lines = highlight(text, self.language)
        self.line = self.offset = self.xoffset = 0

    def goto(self, line: int) -> None:
        """Make ``line`` (0-based) current and scroll it into view."""
        self.line = max(0, min(len(self.lines) - 1, line))
        self._follow()
        if self.on_line:
            self.on_line(self.line)

    def _follow(self) -> None:
        h = max(1, self._height)
        if self.line < self.offset:
            self.offset = self.line
        elif self.line >= self.offset + h:
            self.offset = self.line - h + 1

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            pos = self._local_mouse(ev)
            if pos is None:
                return False
            if ev.action == "scroll_up":
                self.offset = max(0, self.offset - 3)
            elif ev.action == "scroll_down":
                self.offset = min(max(0, len(self.lines) - self._height), self.offset + 3)
            elif ev.action == "press":
                self.goto(self.offset + pos[1])
            else:
                return False
            return True
        if not isinstance(ev, Key) or (getattr(self, "_group", None) is not None and not self.focused):
            return False
        page = max(1, self._height - 1)
        if ev in UP_KEYS:
            self.goto(self.line - 1)
        elif ev in DOWN_KEYS:
            self.goto(self.line + 1)
        elif ev == "pageup":
            self.goto(self.line - page)
        elif ev == "pagedown":
            self.goto(self.line + page)
        elif ev in ("home", "g"):
            self.goto(0)
        elif ev in ("end", "G"):
            self.goto(len(self.lines) - 1)
        elif ev in ("left", "h"):
            self.xoffset = max(0, self.xoffset - 4)
        elif ev in ("right", "l"):
            self.xoffset += 4
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        self._height = s.height
        self.offset = max(0, min(self.offset, max(0, len(self.lines) - s.height)))
        gutter = len(str(len(self.lines))) + 2 if self.line_numbers else 0
        body_w = max(1, s.width - gutter - 1)
        for row in range(s.height):
            i = self.offset + row
            if i >= len(self.lines):
                break
            current = i == self.line and self.focused
            base = th.highlight_dim if current else None
            if base is not None:
                s.text(0, row, " " * s.width, base)
            if gutter:
                s.text(0, row, f"{i + 1:>{gutter - 1}} ", th.accent if i == self.line else th.muted)
            _draw_spans(s.sub(gutter, row, body_w, 1), 0, 0, self.lines[i], self.xoffset, base)
        scrollbar(s, s.width - 1, 0, s.height, self.offset, s.height, len(self.lines))


# ========================================================================= Markdown
@dataclass
class _Row:
    spans: Line
    indent: int = 0
    kind: str = ""          # "h1".."h6", "code", "rule", "quote", ""
    anchor: str | None = None


_INLINE = re.compile(r"""
 \\(?P<esc>[\\`*_{}\[\]()\#+\-.!~|>])
|(?P<code>`+)(?P<code_body>.+?)(?P=code)
|!\[(?P<img_alt>[^\]]*)\]\((?P<img_url>[^)\s]+)(?:\s+"[^"]*")?\)
|\[(?P<link_text>[^\]]+)\]\((?P<link_url>[^)\s]+)(?:\s+"[^"]*")?\)
|<(?P<auto>https?://[^>\s]+)>
|(?P<b_mark>\*\*|__)(?P<b_body>.+?)(?P=b_mark)
|~~(?P<s_body>.+?)~~
|(?<![\w*])\*(?P<i1>[^*\s](?:[^*]*[^*\s])?)\*(?![\w*])
|(?<![\w_])_(?P<i2>[^_\s](?:[^_]*[^_\s])?)_(?![\w_])
""", re.X)


def inline(text: str, base: Style) -> Line:
    """Markdown inline formatting as styled spans."""
    th = T()
    out: Line = []
    pos = 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            out.append((_unescape(text[pos:m.start()]), base))
        if m.group("esc") is not None:
            out.append((m.group("esc"), base))
        elif m.group("code"):
            out.append((m.group("code_body").strip() or m.group("code_body"), base + th.warn))
        elif m.group("img_url") is not None:
            alt = m.group("img_alt") or "image"
            out.append((f"[image: {alt}]", base + th.muted + Style(link=m.group("img_url"))))
        elif m.group("link_text") is not None:
            url = m.group("link_url")
            out.extend(inline(m.group("link_text"), base + th.info + Style.parse("underline") + Style(link=url)))
        elif m.group("auto"):
            url = m.group("auto")
            out.append((url, base + th.info + Style.parse("underline") + Style(link=url)))
        elif m.group("b_body") is not None:
            out.extend(inline(m.group("b_body"), base + Style.parse("bold")))
        elif m.group("s_body") is not None:
            out.extend(inline(m.group("s_body"), base + Style.parse("strike")))
        else:
            out.extend(inline(m.group("i1") or m.group("i2"), base + Style.parse("italic")))
        pos = m.end()
    if pos < len(text):
        out.append((_unescape(text[pos:]), base))
    return [sp for sp in out if sp[0]]


def _unescape(text: str) -> str:
    return re.sub(r"\\([\\`*_{}\[\]()#+\-.!~|>])", r"\1", text)


def wrap_spans(spans: Line, width: int) -> list[Line]:
    """Word-wrap styled spans to ``width`` columns (long words are broken)."""
    width = max(1, width)
    words: list[list[Span]] = []          # each word: spans without spaces; None marks a space
    cur: list[Span] = []
    for text, st in spans:
        for piece in re.split(r"(\s+)", text):
            if not piece:
                continue
            if piece.isspace():
                if cur:
                    words.append(cur)
                    cur = []
            else:
                cur.append((piece, st))
    if cur:
        words.append(cur)
    lines: list[Line] = []
    line: Line = []
    used = 0
    space_style = spans[0][1] if spans else Style()
    for word in words:
        w = sum(display_width(t) for t, _ in word)
        if line and used + 1 + w > width:
            lines.append(line)
            line, used = [], 0
        if line:
            line.append((" ", space_style))
            used += 1
        if w > width:                      # break a word that can't fit on any line
            for t, st in word:
                for g in graphemes(t):
                    gw = display_width(g)
                    if used + gw > width:
                        lines.append(line)
                        line, used = [], 0
                    line.append((g, st))
                    used += gw
            continue
        line.extend(word)
        used += w
    if line or not lines:
        lines.append(line)
    return lines


_LIST = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_RULE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
_FENCE = re.compile(r"^\s{0,3}(```+|~~~+)\s*([\w+-]*)")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def slug(text: str) -> str:
    """A heading's anchor, the way GitHub makes them (``"Saving data"`` → ``"saving-data"``)."""
    s = re.sub(r"[^\w\- ]", "", text.lower()).strip()
    return re.sub(r"\s", "-", s)


class Markdown(Widget):
    """A scrollable, word-wrapped Markdown document.

    Keys (when focused): ↑↓ scroll, pageup/pagedown or space, home/end, ``]``/``[`` jump to the
    next/previous heading. The mouse wheel scrolls; clicking a link calls ``on_link(url)``.
    """
    can_focus = True

    def __init__(self, text: str = "", on_link: Callable[[str], None] | None = None):
        super().__init__()
        self.on_link = on_link
        self.offset = 0
        self._height = 1
        self.set_text(text)

    def set_text(self, text: str) -> None:
        """Replace the document and scroll to the top."""
        self.text = text
        self.offset = 0
        self._width = -1
        self._rows: list[_Row] = []

    # -------------------------------------------------------------- parsing
    def _layout(self, width: int) -> None:
        th = T()
        width = max(4, width)
        rows: list[_Row] = []

        def blank() -> None:
            if rows and rows[-1].spans:
                rows.append(_Row([]))

        def para(spans: Line, indent: int = 0, first_prefix: Line | None = None, kind: str = "",
                 prefix_all: Line | None = None) -> None:
            pw = sum(display_width(t) for t, _ in (first_prefix or prefix_all or []))
            for i, line in enumerate(wrap_spans(spans, width - indent - pw)):
                pre = (first_prefix if i == 0 else None) or prefix_all or ([(" " * pw, th.text)] if pw else [])
                rows.append(_Row(list(pre) + line, indent, kind))

        lines = self.text.replace("\t", "    ").split("\n")
        i = 0
        buf: list[str] = []

        def flush() -> None:
            if buf:
                para(inline(" ".join(x.strip() for x in buf), th.text))
                buf.clear()
                blank()

        while i < len(lines):
            raw = lines[i]
            fence = _FENCE.match(raw)
            if fence:
                flush()
                mark, lang = fence.group(1), fence.group(2)
                body = []
                i += 1
                while i < len(lines) and not lines[i].lstrip().startswith(mark[:3]):
                    body.append(lines[i])
                    i += 1
                i += 1
                code_bg = th.panel + Style(fg=None)
                for line in highlight("\n".join(body), lang or None):
                    rows.append(_Row([(" ", code_bg)] + line, 2, "code"))
                blank()
                continue
            if not raw.strip():
                flush()
                i += 1
                continue
            h = _HEADING.match(raw)
            if h and not buf:
                level = len(h.group(1))
                st = th.title if level <= 2 else th.accent
                blank()
                para(inline(h.group(2), st), kind=f"h{level}")
                rows[-1].anchor = slug(h.group(2))
                if level == 1:
                    rows.append(_Row([("━" * min(width, display_width(h.group(2)) + 2), th.border_focus)]))
                elif level == 2:
                    rows.append(_Row([("─" * min(width, display_width(h.group(2)) + 2), th.border)]))
                i += 1
                continue
            if _RULE.match(raw) and not buf:
                blank()
                rows.append(_Row([("─" * width, th.border)], 0, "rule"))
                blank()
                i += 1
                continue
            if raw.lstrip().startswith(">"):
                flush()
                quote = []
                while i < len(lines) and lines[i].lstrip().startswith(">"):
                    quote.append(lines[i].lstrip()[1:].strip())
                    i += 1
                para(inline(" ".join(quote), th.muted + Style.parse("italic")), prefix_all=[("▌ ", th.border_focus)],
                     kind="quote")
                blank()
                continue
            if "|" in raw and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]) and not buf:
                flush()
                table = [raw]
                i += 2
                while i < len(lines) and "|" in lines[i] and lines[i].strip():
                    table.append(lines[i])
                    i += 1
                self._table(rows, table, width)
                blank()
                continue
            item = _LIST.match(raw)
            if item and not buf:
                indent = len(item.group(1)) // 2 * 2
                marker = item.group(2)
                text = [item.group(3)]
                i += 1
                while i < len(lines) and lines[i].strip() and not _LIST.match(lines[i]) \
                        and lines[i].startswith(" " * (len(item.group(1)) + 2)):
                    text.append(lines[i].strip())
                    i += 1
                bullet = "•" if marker in "-*+" else marker
                para(inline(" ".join(text), th.text), indent, first_prefix=[(bullet + " ", th.accent)])
                if i < len(lines) and not lines[i].strip() and not (i + 1 < len(lines) and _LIST.match(lines[i + 1])):
                    blank()
                continue
            buf.append(raw)
            i += 1
        flush()
        while rows and not rows[-1].spans:
            rows.pop()
        self._rows = rows
        self._width = width

    def _table(self, rows: list[_Row], table: list[str], width: int) -> None:
        th = T()
        cells = [[c.strip() for c in line.strip().strip("|").split("|")] for line in table]
        ncol = max(len(r) for r in cells)
        cells = [r + [""] * (ncol - len(r)) for r in cells]
        widths = [max(display_width(_plain(c)) for c in col) for col in zip(*cells)]
        total = sum(widths) + 3 * (ncol - 1)
        if total > width:                       # shrink the widest columns to fit
            over = total - width
            while over > 0 and max(widths) > 3:
                k = widths.index(max(widths))
                widths[k] -= 1
                over -= 1
        for r, row in enumerate(cells):
            spans: Line = []
            for c, cell in enumerate(row):
                st = th.title if r == 0 else th.text
                content = inline(cell, st)
                txt = "".join(t for t, _ in content)
                if display_width(txt) > widths[c]:
                    from ..width import truncate
                    content = [(truncate(txt, widths[c]), st)]
                    txt = content[0][0]
                spans += content + [(" " * (widths[c] - display_width(txt)), st)]
                if c < ncol - 1:
                    spans.append((" │ ", th.border))
            rows.append(_Row(spans))
            if r == 0:
                rows.append(_Row([("─┼─".join("─" * w for w in widths), th.border)]))

    # ---------------------------------------------------------------- usage
    @property
    def headings(self) -> list[tuple[int, str, int]]:
        """``(level, text, row)`` for every heading, after the first draw."""
        out = []
        for n, r in enumerate(self._rows):
            if r.kind.startswith("h"):
                out.append((int(r.kind[1]), "".join(t for t, _ in r.spans), n))
        return out

    def scroll_to(self, anchor: str) -> bool:
        """Scroll to the heading with this anchor (``"saving-data"``); False if there isn't one."""
        for n, r in enumerate(self._rows):
            if r.anchor == anchor.lstrip("#"):
                self.offset = n
                return True
        return False

    def _jump(self, step: int) -> None:
        marks = [row for _, _, row in self.headings]
        if step > 0:
            nxt = [m for m in marks if m > self.offset]
            self.offset = nxt[0] if nxt else self.offset
        else:
            prv = [m for m in marks if m < self.offset]
            self.offset = prv[-1] if prv else 0

    def handle(self, ev) -> bool:
        page = max(1, self._height - 1)
        if isinstance(ev, Mouse):
            pos = self._local_mouse(ev)
            if pos is None:
                return False
            if ev.action == "scroll_up":
                self.offset -= 3
            elif ev.action == "scroll_down":
                self.offset += 3
            elif ev.action == "press":
                url = self._link_at(*pos)
                if url and self.on_link:
                    self.on_link(url)
                return url is not None
            else:
                return False
            return True
        if not isinstance(ev, Key) or (getattr(self, "_group", None) is not None and not self.focused):
            return False
        if ev in UP_KEYS:
            self.offset -= 1
        elif ev in DOWN_KEYS:
            self.offset += 1
        elif ev in ("pageup", "b"):
            self.offset -= page
        elif ev in ("pagedown", "space", "f"):
            self.offset += page
        elif ev in ("home", "g"):
            self.offset = 0
        elif ev in ("end", "G"):
            self.offset = 10 ** 9
        elif ev == "]":
            self._jump(1)
        elif ev == "[":
            self._jump(-1)
        else:
            return False
        return True

    def _link_at(self, x: int, y: int) -> str | None:
        n = self.offset + y
        if not 0 <= n < len(self._rows):
            return None
        r = self._rows[n]
        cx = r.indent
        for text, st in r.spans:
            w = display_width(text)
            if cx <= x < cx + w:
                return st.link
            cx += w
        return None

    def draw(self, s: Surface) -> None:
        super().draw(s)
        body_w = max(4, s.width - 1)
        if self._width != body_w:
            self._layout(body_w)
        self._height = s.height
        self.offset = max(0, min(self.offset, max(0, len(self._rows) - s.height)))
        th = T()
        for y in range(s.height):
            n = self.offset + y
            if n >= len(self._rows):
                break
            r = self._rows[n]
            if r.kind == "code":
                s.text(r.indent, y, " " * max(0, body_w - r.indent), th.panel + Style(fg=None))
            _draw_spans(s.sub(r.indent, y, max(1, body_w - r.indent), 1), 0, 0, r.spans)
        scrollbar(s, s.width - 1, 0, s.height, self.offset, s.height, len(self._rows))


def _plain(cell: str) -> str:
    return "".join(t for t, _ in inline(cell, Style()))


__all__ = ["CodeView", "Markdown", "highlight", "tokens", "language_for", "code_styles", "inline", "wrap_spans", "slug",
           "LANGUAGES"]
