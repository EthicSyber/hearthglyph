"""Raw escape sequences (ECMA-48 / xterm / DEC private modes) and helpers."""
from __future__ import annotations

import re

ESC = "\x1b"
CSI = "\x1b["
OSC = "\x1b]"
ST = "\x1b\\"

RESET = "\x1b[0m"
CLEAR = "\x1b[2J"
CLEAR_EOL = "\x1b[K"
CLEAR_EOS = "\x1b[J"
HOME = "\x1b[H"
BELL = "\x07"

ALT_SCREEN_ON = "\x1b[?1049h"
ALT_SCREEN_OFF = "\x1b[?1049l"
CURSOR_HIDE = "\x1b[?25l"
CURSOR_SHOW = "\x1b[?25h"
AUTOWRAP_OFF = "\x1b[?7l"
AUTOWRAP_ON = "\x1b[?7h"
PASTE_ON = "\x1b[?2004h"
PASTE_OFF = "\x1b[?2004l"
FOCUS_ON = "\x1b[?1004h"
FOCUS_OFF = "\x1b[?1004l"
# kitty keyboard protocol: push flags 1 (disambiguate) + 2 (presses, repeats and releases) +
# 8 (every key as a sequence) + 16 (with the text it types); ask what's on; pop them again.
KEYS_PUSH = "\x1b[>27u"
KEYS_QUERY = "\x1b[?u"
KEYS_POP = "\x1b[<u"
SYNC_BEGIN = "\x1b[?2026h"  # synchronized output: terminal paints the frame atomically
SYNC_END = "\x1b[?2026l"
SAVE_CURSOR = "\x1b7"
RESTORE_CURSOR = "\x1b8"

# mouse tracking: 1000 = clicks, 1002 = clicks + drag, 1003 = all motion; 1006 = SGR encoding
MOUSE_MODES = {"click": "1000", "drag": "1002", "all": "1003"}


def mouse_on(mode: str = "click") -> str:
    return f"\x1b[?{MOUSE_MODES[mode]}h\x1b[?1006h"


def mouse_off(mode: str = "click") -> str:
    return f"\x1b[?1006l\x1b[?{MOUSE_MODES[mode]}l"


def move(x: int, y: int) -> str:
    """Absolute cursor move, 0-based."""
    return f"\x1b[{y + 1};{x + 1}H"


def up(n: int = 1) -> str:
    return f"\x1b[{n}A" if n else ""


def down(n: int = 1) -> str:
    return f"\x1b[{n}B" if n else ""


def right(n: int = 1) -> str:
    return f"\x1b[{n}C" if n else ""


def left(n: int = 1) -> str:
    return f"\x1b[{n}D" if n else ""


def column(x: int) -> str:
    return f"\x1b[{x + 1}G"


def title(text: str) -> str:
    return f"\x1b]2;{text}\x07"


def hyperlink(url: str) -> str:
    """OSC 8 hyperlink open (empty url closes)."""
    return f"\x1b]8;;{url}\x1b\\"


CURSOR_SHAPES = {"default": 0, "block": 2, "underline": 4, "bar": 6}


def cursor_shape(shape: str = "default", blink: bool = False) -> str:
    n = CURSOR_SHAPES[shape]
    if n and blink:
        n -= 1
    return f"\x1b[{n} q"


def scroll_region(top: int, bottom: int) -> str:
    return f"\x1b[{top + 1};{bottom + 1}r"


_SEQ_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"          # CSI
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC
    r"|\x1b[PX^_][^\x1b]*\x1b\\"          # DCS/SOS/PM/APC
    r"|\x1b[@-Z\\-_]"                      # 2-byte
    r"|\x1b[ -/][@-~]"                     # nF
)


def strip(text: str) -> str:
    """Remove all escape sequences from text."""
    return _SEQ_RE.sub("", text)


def split_sequences(text: str) -> list[tuple[str, bool]]:
    """Split text into ``(chunk, is_sequence)`` pieces."""
    out: list[tuple[str, bool]] = []
    pos = 0
    for m in _SEQ_RE.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], False))
        out.append((m.group(), True))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], False))
    return out
