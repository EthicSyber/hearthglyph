"""Input events and an incremental parser for terminal input bytes.

The parser understands:

* UTF-8 text and control keys (``ctrl+a`` … ``ctrl+z``, tab, enter, backspace)
* CSI and SS3 cursor/function keys with xterm modifier encoding (``ctrl+shift+up``)
* ``CSI … ~`` editing keys (insert/delete/home/end/page up/page down/F5-F12)
* the kitty keyboard protocol ``CSI code ; mods u``
* SGR (1006) mouse reports: press, release, drag, move and wheel
* bracketed paste (delivered as one :class:`Paste` event, never as keystrokes)
* focus in/out reports
* Alt/Meta as an ESC prefix, with a lone ESC resolved by a timeout (``flush``)

Keys compare equal to their canonical string, so ``key == "ctrl+c"`` or
``key in ("q", "escape")`` just work.
"""
from __future__ import annotations

import codecs
from dataclasses import dataclass, field

from ..errors import KeySpecError

SHIFT, ALT, CTRL, META = 1, 2, 4, 8
_MOD_ORDER = ((CTRL, "ctrl"), (ALT, "alt"), (SHIFT, "shift"), (META, "meta"))
_MOD_BY_NAME = {"ctrl": CTRL, "control": CTRL, "c": CTRL, "alt": ALT, "option": ALT, "a": ALT,
                "shift": SHIFT, "s": SHIFT, "meta": META, "cmd": META, "super": META}


@dataclass(frozen=True, slots=True, eq=False)
class Key:
    """A key press. ``name`` is the character (``"a"``, ``"A"``, ``"?"``) or a
    key name (``"up"``, ``"enter"``, ``"f5"``); ``text`` is what it would type."""
    name: str
    mods: int = 0
    text: str = ""

    def __str__(self) -> str:
        prefix = "".join(f"{label}+" for bit, label in _MOD_ORDER if self.mods & bit)
        return prefix + self.name

    def __repr__(self) -> str:
        return f"Key({str(self)!r})"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Key):
            return self.name == other.name and self.mods == other.mods
        if isinstance(other, str):
            return str(self) == _canonical(other)
        return NotImplemented

    def __hash__(self) -> int:
        return hash(str(self))

    @property
    def is_printable(self) -> bool:
        """True if the key types text."""
        return bool(self.text)

    @property
    def ctrl(self) -> bool:
        """True if Ctrl was held."""
        return bool(self.mods & CTRL)

    @property
    def alt(self) -> bool:
        """True if Alt/Option was held."""
        return bool(self.mods & ALT)

    @property
    def shift(self) -> bool:
        """True if Shift was held (for named keys; letters arrive already upper-cased)."""
        return bool(self.mods & SHIFT)

    @staticmethod
    def parse(spec: str) -> "Key":
        """Build a Key from ``"ctrl+x"``, ``"up"``, ``"q"``, ``"shift+tab"``."""
        if not isinstance(spec, str) or not spec:
            raise KeySpecError(f"bad key spec {spec!r}", value=spec, hint='e.g. "q", "enter", "ctrl+s"')
        if len(spec) == 1:
            return Key("space" if spec == " " else spec, 0, spec)
        *mods, name = spec.split("+") if spec != "+" else ["+"]
        if name == "" and spec.endswith("+"):
            name = "+"
        m = 0
        for mod in mods:
            if mod.lower() not in _MOD_BY_NAME:
                raise KeySpecError(f"unknown modifier {mod!r} in {spec!r}", value=spec,
                                   hint="modifiers: ctrl, alt, shift, meta")
            m |= _MOD_BY_NAME[mod.lower()]
        if len(name) == 1:
            return Key(name, m, name if not m & (CTRL | ALT) else "")
        name = _ALIASES.get(name.lower(), name.lower())
        return Key(name, m, " " if name == "space" and not m else "")


_ALIASES = {"return": "enter", "esc": "escape", "del": "delete", "bs": "backspace",
            "pgup": "pageup", "pgdn": "pagedown", "page_up": "pageup", "page_down": "pagedown",
            "ins": "insert", "spacebar": "space"}


def _canonical(spec: str) -> str:
    try:
        return str(Key.parse(spec))
    except KeySpecError:
        return spec


@dataclass(frozen=True, slots=True)
class Mouse:
    """Mouse event in 0-based cell coordinates.

    ``button``: ``left`` ``middle`` ``right`` ``none``;
    ``action``: ``press`` ``release`` ``drag`` ``move`` ``scroll_up`` ``scroll_down``
    ``scroll_left`` ``scroll_right``."""
    x: int
    y: int
    button: str
    action: str
    mods: int = 0


@dataclass(frozen=True, slots=True)
class Paste:
    text: str


@dataclass(frozen=True, slots=True)
class Resize:
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class Focus:
    gained: bool


Event = Key | Mouse | Paste | Resize | Focus

_PASTE_START = object()
_PASTE_END = "\x1b[201~"

_CSI_LETTER = {"A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end",
               "E": "begin", "P": "f1", "Q": "f2", "R": "f3", "S": "f4"}
_CSI_TILDE = {1: "home", 2: "insert", 3: "delete", 4: "end", 5: "pageup", 6: "pagedown",
              7: "home", 8: "end", 11: "f1", 12: "f2", 13: "f3", 14: "f4", 15: "f5",
              17: "f6", 18: "f7", 19: "f8", 20: "f9", 21: "f10", 23: "f11", 24: "f12"}
_KITTY_SPECIAL = {13: "enter", 9: "tab", 27: "escape", 127: "backspace", 8: "backspace", 32: "space",
                  57399: "0", 57400: "1", 57401: "2", 57402: "3", 57403: "4", 57404: "5",
                  57405: "6", 57406: "7", 57407: "8", 57408: "9", 57414: "enter"}


def _xterm_mods(param: str | None) -> int:
    if not param:
        return 0
    try:
        return max(0, int(param.split(":")[0]) - 1)
    except ValueError:
        return 0


def char_key(ch: str) -> Key:
    """Translate a single input character into a Key."""
    o = ord(ch)
    if ch in ("\r", "\n"):
        return Key("enter", 0, "\n")
    if ch == "\t":
        return Key("tab", 0, "\t")
    if ch in ("\x7f", "\x08"):
        return Key("backspace")
    if ch == "\x1b":
        return Key("escape")
    if o == 0:
        return Key("space", CTRL)
    if 1 <= o <= 26:
        return Key(chr(ord("a") + o - 1), CTRL)
    if 28 <= o <= 31:
        return Key("\\]^_"[o - 28], CTRL)
    if ch == " ":
        return Key("space", 0, " ")
    return Key(ch, 0, ch)


@dataclass
class InputParser:
    """Feed raw bytes, get events. Call :meth:`flush` after the escape timeout
    to resolve a pending lone ESC into the ``escape`` key."""
    _buf: str = ""
    _paste: list[str] | None = None
    _decoder: codecs.IncrementalDecoder = field(
        default_factory=lambda: codecs.getincrementaldecoder("utf-8")("replace"))

    @property
    def pending(self) -> bool:
        """True while bytes are waiting (e.g. a lone ESC that may start a sequence)."""
        return bool(self._buf)

    def feed(self, data: bytes | str) -> list[Event]:
        """Parse raw input bytes; returns complete events."""
        self._buf += data if isinstance(data, str) else self._decoder.decode(data)
        return self._parse(final=False)

    def flush(self) -> list[Event]:
        """Resolve anything pending (a lone ESC becomes the escape key)."""
        return self._parse(final=True)

    # -- internals -----------------------------------------------------------
    def _parse(self, final: bool) -> list[Event]:
        out: list[Event] = []
        s, i = self._buf, 0
        while i < len(s):
            if self._paste is not None:
                end = s.find(_PASTE_END, i)
                if end < 0:
                    keep = 0 if final else len(_PASTE_END) - 1
                    cut = max(i, len(s) - keep)
                    self._paste.append(s[i:cut])
                    i = cut
                    if final and self._paste:
                        out.append(Paste("".join(self._paste)))
                        self._paste = None
                    break
                self._paste.append(s[i:end])
                out.append(Paste("".join(self._paste).replace("\r\n", "\n").replace("\r", "\n")))
                self._paste = None
                i = end + len(_PASTE_END)
                continue
            ch = s[i]
            if ch == "\x1b":
                ev, n = self._escape(s, i, final)
                if n == 0:
                    break
                if ev is _PASTE_START:
                    self._paste = []
                elif ev is not None:
                    out.append(ev)  # type: ignore[arg-type]
                i += n
                continue
            if ch == "\r" and i + 1 < len(s) and s[i + 1] == "\n":
                i += 1  # CRLF -> one enter
            out.append(char_key(ch))
            i += 1
        self._buf = s[i:]
        return out

    def _escape(self, s: str, i: int, final: bool):
        if i + 1 >= len(s):
            return (Key("escape"), 1) if final else (None, 0)
        nxt = s[i + 1]
        if nxt == "[":
            j = i + 2
            while j < len(s) and "\x30" <= s[j] <= "\x3f":
                j += 1
            while j < len(s) and "\x20" <= s[j] <= "\x2f":
                j += 1
            if j >= len(s):
                if final:
                    return Key("[", ALT), 2
                return None, 0
            return self._csi(s[i + 2:j], s[j]), j - i + 1
        if nxt == "O":
            if i + 2 >= len(s):
                return (Key("O", ALT | SHIFT), 2) if final else (None, 0)
            f = s[i + 2]
            name = _CSI_LETTER.get(f)
            return (Key(name) if name else None), 3
        if nxt == "\x1b":
            return Key("escape"), 1  # the second ESC starts its own sequence
        k = char_key(nxt)
        return Key(k.name, k.mods | ALT), 2

    def _csi(self, params: str, final: str):
        if params.startswith("<") and final in "Mm":
            try:
                b, x, y = (int(p) for p in params[1:].split(";"))
            except ValueError:
                return None
            mods = (SHIFT if b & 4 else 0) | (ALT if b & 8 else 0) | (CTRL if b & 16 else 0)
            motion = bool(b & 32)
            base = b & ~(4 | 8 | 16 | 32)
            if base >= 64:
                action = ("scroll_up", "scroll_down", "scroll_left", "scroll_right")[(base - 64) & 3]
                return Mouse(x - 1, y - 1, "none", action, mods)
            button = ("left", "middle", "right", "none")[base & 3]
            if final == "m":
                action = "release"
            elif motion:
                action = "move" if button == "none" else "drag"
            else:
                action = "press"
            return Mouse(x - 1, y - 1, button, action, mods)
        parts = params.split(";") if params else []
        if final == "~":
            try:
                code = int(parts[0]) if parts and parts[0] else 0
            except ValueError:
                return None
            if code == 200:
                return _PASTE_START
            if code == 201:
                return None
            name = _CSI_TILDE.get(code)
            return Key(name, _xterm_mods(parts[1] if len(parts) > 1 else None)) if name else None
        if final in _CSI_LETTER:
            return Key(_CSI_LETTER[final], _xterm_mods(parts[1] if len(parts) > 1 else None))
        if final == "Z":
            return Key("tab", SHIFT)
        if final == "I" and not params:
            return Focus(True)
        if final == "O" and not params:
            return Focus(False)
        if final == "u":
            try:
                code = int(parts[0].split(":")[0])
            except (ValueError, IndexError):
                return None
            mods = _xterm_mods(parts[1] if len(parts) > 1 else None)
            if code in _KITTY_SPECIAL:
                name = _KITTY_SPECIAL[code]
                return Key(name, mods, (" " if name == "space" else "") if not mods & (CTRL | ALT) else "")
            ch = chr(code)
            if mods & SHIFT and ch.isalpha() and not mods & (CTRL | ALT):
                return Key(ch.upper(), 0, ch.upper())
            return Key(ch, mods, ch if not mods & (CTRL | ALT) else "")
        return None
