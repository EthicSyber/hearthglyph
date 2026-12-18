"""Windows console support: modes, input records and resize, through the Win32 API.

hearthglyph talks to every terminal in escape sequences. On Windows 10 (1809) and later,
the console understands them in both directions once the right modes are on: output
sequences with ``ENABLE_VIRTUAL_TERMINAL_PROCESSING`` and input sequences with
``ENABLE_VIRTUAL_TERMINAL_INPUT``. Then keys, mouse reports and pastes arrive as the
same text a macOS or Linux terminal sends, and go through the same
:class:`~hearthglyph.term.keys.InputParser`.

Where the console can't send input sequences (older consoles, or with
``HEARTHGLYPH_WINDOWS_INPUT=legacy``), :class:`RecordDecoder` turns the console's key
and mouse records into the same sequences instead, so the rest of hearthglyph never
needs to know which kind of console it is running in.

Everything here uses ``ctypes``; there are no dependencies. The Win32 calls go through
a ``kernel32`` object that can be replaced, which is how the tests run on any platform.
"""
from __future__ import annotations

import ctypes
import os
import sys
from dataclasses import dataclass, field
from typing import Callable, NamedTuple, Union

from ..errors import TerminalError


# --------------------------------------------------------------------- constants
ENABLE_PROCESSED_INPUT = 0x0001
ENABLE_LINE_INPUT = 0x0002
ENABLE_ECHO_INPUT = 0x0004
ENABLE_WINDOW_INPUT = 0x0008
ENABLE_MOUSE_INPUT = 0x0010
ENABLE_INSERT_MODE = 0x0020
ENABLE_QUICK_EDIT_MODE = 0x0040
ENABLE_EXTENDED_FLAGS = 0x0080
ENABLE_VIRTUAL_TERMINAL_INPUT = 0x0200

ENABLE_PROCESSED_OUTPUT = 0x0001
ENABLE_WRAP_AT_EOL_OUTPUT = 0x0002
ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004

KEY_EVENT = 0x0001
MOUSE_EVENT = 0x0002
WINDOW_BUFFER_SIZE_EVENT = 0x0004
MENU_EVENT = 0x0008
FOCUS_EVENT = 0x0010

RIGHT_ALT_PRESSED = 0x0001
LEFT_ALT_PRESSED = 0x0002
RIGHT_CTRL_PRESSED = 0x0004
LEFT_CTRL_PRESSED = 0x0008
SHIFT_PRESSED = 0x0010

FROM_LEFT_1ST_BUTTON_PRESSED = 0x0001
RIGHTMOST_BUTTON_PRESSED = 0x0002
FROM_LEFT_2ND_BUTTON_PRESSED = 0x0004
MOUSE_MOVED = 0x0001
DOUBLE_CLICK = 0x0002
MOUSE_WHEELED = 0x0004
MOUSE_HWHEELED = 0x0008

WAIT_OBJECT_0 = 0x0000
WAIT_TIMEOUT = 0x0102
INFINITE = 0xFFFFFFFF

VK_BACK, VK_TAB, VK_RETURN, VK_MENU, VK_ESCAPE = 0x08, 0x09, 0x0D, 0x12, 0x1B
VK_SPACE = 0x20

#: Environment variable choosing the input mode: ``vt`` (the default, falling back to
#: ``legacy`` when the console refuses) or ``legacy`` (always decode the records).
ENV_INPUT = "HEARTHGLYPH_WINDOWS_INPUT"

# Keys that legacy records report only by virtual-key code. Letters are CSI finals
# (``ESC [ 1 ; mods X``); numbers are ``ESC [ n ; mods ~``.
_VK_SEQ: dict[int, Union[str, int]] = {
    0x26: "A", 0x28: "B", 0x27: "C", 0x25: "D", 0x24: "H", 0x23: "F", 0x0C: "E",
    0x2D: 2, 0x2E: 3, 0x21: 5, 0x22: 6,
    0x70: "P", 0x71: "Q", 0x72: "R", 0x73: "S",
    0x74: 15, 0x75: 17, 0x76: 18, 0x77: 19, 0x78: 20, 0x79: 21, 0x7A: 23, 0x7B: 24,
}


# --------------------------------------------------------------------- records
class KeyRecord(NamedTuple):
    """A console key record: key down or up, repeat count, virtual key, character, modifier state."""
    down: bool
    repeat: int
    vk: int
    char: str
    state: int


class MouseRecord(NamedTuple):
    """A console mouse record (buffer coordinates)."""
    x: int
    y: int
    buttons: int
    state: int
    flags: int


class SizeRecord(NamedTuple):
    """The console buffer changed size."""
    width: int
    height: int


class FocusRecord(NamedTuple):
    """The console window gained or lost focus."""
    focused: bool


Record = Union[KeyRecord, MouseRecord, SizeRecord, FocusRecord]


def _mods_param(state: int) -> int:
    """The xterm modifier parameter (1 = none) for a control-key state."""
    m = 0
    if state & SHIFT_PRESSED:
        m |= 1
    if state & (LEFT_ALT_PRESSED | RIGHT_ALT_PRESSED):
        m |= 2
    if state & (LEFT_CTRL_PRESSED | RIGHT_CTRL_PRESSED):
        m |= 4
    return m + 1


# Virtual keys with a kitty protocol code of their own.
_VK_KITTY = {VK_BACK: 127, VK_TAB: 9, VK_RETURN: 13, VK_ESCAPE: 27, VK_SPACE: 32,
             0x10: 57441, 0x11: 57442, 0x12: 57443, 0xA0: 57441, 0xA1: 57447, 0xA2: 57442, 0xA3: 57448,
             0xA4: 57443, 0xA5: 57449, 0x5B: 57444, 0x5C: 57450, 0x14: 57358, 0x90: 57360, 0x91: 57359}


def _vk_code(rec: KeyRecord) -> int | None:
    """The kitty protocol code of a key record's key, without Shift: ``a`` for A, ``1`` for !."""
    vk = rec.vk
    if vk in _VK_KITTY:
        return _VK_KITTY[vk]
    if 0x41 <= vk <= 0x5A:
        return vk + 32                           # a to z
    if 0x30 <= vk <= 0x39:
        return vk                                # 0 to 9
    if 0x60 <= vk <= 0x69:
        return 57399 + vk - 0x60                 # keypad 0 to 9
    ch = rec.char
    if ch and ch != "\x00" and ch.isprintable():
        return ord(ch.lower())                   # punctuation: its own character
    return None


def _is_altgr(state: int) -> bool:
    """AltGr is reported as right Alt plus left Ctrl; its characters are plain text."""
    return bool(state & RIGHT_ALT_PRESSED and state & LEFT_CTRL_PRESSED)


@dataclass
class RecordDecoder:
    """Turns console input records into the text a VT terminal would have sent.

    ``vt=True``: the console already sends sequences, so key characters are passed on
    (UTF-16 surrogate pairs joined) and mouse and focus records are ignored, since
    they come as sequences too. ``vt=False``: keys, mouse and focus are translated.

    ``mouse`` is the reporting mode the app asked for (``None``, ``"click"``, ``"drag"``
    or ``"all"``), and ``focus`` whether focus reports were asked for. ``origin`` gives
    the buffer row and column of the window's top-left corner, because legacy mouse
    records use buffer coordinates.

    ``keyboard=True`` (with ``vt=False``) turns key records into the kitty keyboard
    protocol's sequences, with presses, repeats and releases and the text each key types,
    so held keys work as in terminals that speak it."""
    vt: bool = True
    mouse: str | None = None
    focus: bool = False
    origin: Callable[[], tuple[int, int]] = lambda: (0, 0)
    keyboard: bool = False
    _high: str = ""
    _buttons: int = 0
    _down: set = field(default_factory=set)

    def decode(self, records: "list[Record]") -> tuple[str, bool]:
        """Returns ``(text, resized)``: the text for the parser and whether a resize was seen."""
        out: list[str] = []
        resized = False
        for rec in records:
            if isinstance(rec, KeyRecord):
                out.append(self._key(rec))
            elif isinstance(rec, SizeRecord):
                resized = True
            elif isinstance(rec, MouseRecord):
                if not self.vt:
                    out.append(self._mouse(rec))
            elif isinstance(rec, FocusRecord):
                if not self.vt and self.focus:
                    out.append("\x1b[I" if rec.focused else "\x1b[O")
        return "".join(out), resized

    # -- keys ----------------------------------------------------------------
    def _text(self, ch: str, count: int) -> str:
        """Join UTF-16 halves: a high surrogate waits for its partner."""
        if not ch:
            return ""
        o = ord(ch)
        if 0xD800 <= o <= 0xDBFF:
            self._high = ch
            return ""
        if 0xDC00 <= o <= 0xDFFF:
            high, self._high = self._high, ""
            if not high:
                return ""                      # an orphan low half: drop it
            ch = (high + ch).encode("utf-16-le", "surrogatepass").decode("utf-16-le")
            return ch                          # the pair is one character, never repeated
        self._high = ""
        return ch * max(1, count)

    def _key(self, rec: KeyRecord) -> str:
        if self.keyboard and not self.vt:
            return self._kitty_key(rec)
        if not rec.down:
            # Alt+numpad codes arrive with the release of Alt.
            if rec.vk == VK_MENU and rec.char and rec.char != "\x00":
                return self._text(rec.char, 1)
            return ""
        if self.vt:
            return self._text(rec.char, rec.repeat) if rec.char else ""
        return self._legacy_key(rec)

    def _kitty_key(self, rec: KeyRecord) -> str:
        """A key record as the kitty protocol sends it: ``CSI code ; mods : event ; text u``,
        or the legacy form with an event type for arrows, function and editing keys."""
        if not rec.down and rec.vk == VK_MENU and rec.char and rec.char != "\x00":
            return self._text(rec.char, 1)            # an Alt+numpad character
        code = _vk_code(rec)
        seq = _VK_SEQ.get(rec.vk)
        if code is None and seq is None:
            return ""
        mods = _mods_param(rec.state)
        if _is_altgr(rec.state):
            mods = 1 + (mods - 1 & 1)                 # AltGr characters are plain text
        out = []
        if not rec.down:
            self._down.discard(rec.vk)
            events = [3]
        else:
            first = 2 if rec.vk in self._down else 1
            self._down.add(rec.vk)
            events = [first] + [2] * (max(1, rec.repeat) - 1)
        for ev in events:
            if seq is not None:
                if isinstance(seq, int):
                    out.append(f"\x1b[{seq};{mods}:{ev}~")
                else:
                    out.append(f"\x1b[1;{mods}:{ev}{seq}")
                continue
            text = ""
            ch = rec.char if rec.char and rec.char != "\x00" else ""
            if ev != 3 and ch.isprintable() and ch and not (mods - 1) & 6:     # no Ctrl or Alt
                text = ";" + ":".join(str(ord(c)) for c in ch)
            out.append(f"\x1b[{code};{mods}:{ev}{text}u")
        return "".join(out)

    def _legacy_key(self, rec: KeyRecord) -> str:
        count = max(1, rec.repeat)
        state = rec.state
        mods = _mods_param(state)
        seq = _VK_SEQ.get(rec.vk)
        if seq is not None:
            if isinstance(seq, int):
                one = f"\x1b[{seq};{mods}~" if mods > 1 else f"\x1b[{seq}~"
            elif mods > 1:
                one = f"\x1b[1;{mods}{seq}"
            elif seq in "PQRS":
                one = "\x1bO" + seq
            else:
                one = "\x1b[" + seq
            return one * count
        ctrl = bool(state & (LEFT_CTRL_PRESSED | RIGHT_CTRL_PRESSED))
        alt = bool(state & (LEFT_ALT_PRESSED | RIGHT_ALT_PRESSED))
        shift = bool(state & SHIFT_PRESSED)
        if _is_altgr(state):
            ctrl = alt = False
        if rec.vk == VK_TAB and shift:
            return "\x1b[Z" * count
        if rec.vk == VK_BACK:
            one = "\x08" if ctrl else "\x7f"
            return ("\x1b" + one if alt else one) * count
        if rec.vk == VK_SPACE and ctrl:
            return "\x00" * count
        if not rec.char or rec.char == "\x00":
            return ""                          # a modifier on its own, or a key with no text
        text = self._text(rec.char, count)
        if alt and text and len(text) == count:
            return "".join("\x1b" + c for c in text)
        return text

    # -- mouse ---------------------------------------------------------------
    def _mouse(self, rec: MouseRecord) -> str:
        if not self.mouse:
            return ""
        left, top = self.origin()
        x, y = rec.x - left + 1, rec.y - top + 1
        if x < 1 or y < 1:
            return ""
        mod = 0
        if rec.state & SHIFT_PRESSED:
            mod |= 4
        if rec.state & (LEFT_ALT_PRESSED | RIGHT_ALT_PRESSED):
            mod |= 8
        if rec.state & (LEFT_CTRL_PRESSED | RIGHT_CTRL_PRESSED):
            mod |= 16
        if rec.flags & (MOUSE_WHEELED | MOUSE_HWHEELED):
            delta = ctypes.c_short((rec.buttons >> 16) & 0xFFFF).value
            if rec.flags & MOUSE_HWHEELED:
                code = 67 if delta < 0 else 66     # left / right
            else:
                code = 64 if delta > 0 else 65     # up / down
            return f"\x1b[<{code | mod};{x};{y}M"
        out = []
        pressed = rec.buttons & 0x7
        for bit, code in ((FROM_LEFT_1ST_BUTTON_PRESSED, 0), (FROM_LEFT_2ND_BUTTON_PRESSED, 1),
                          (RIGHTMOST_BUTTON_PRESSED, 2)):
            was, now = bool(self._buttons & bit), bool(pressed & bit)
            if now and not was:
                out.append(f"\x1b[<{code | mod};{x};{y}M")
            elif was and not now:
                out.append(f"\x1b[<{code | mod};{x};{y}m")
        moved = rec.flags & MOUSE_MOVED and pressed == self._buttons
        self._buttons = pressed
        if moved:
            if pressed and self.mouse in ("drag", "all"):
                code = 0 if pressed & 1 else 1 if pressed & 4 else 2
                out.append(f"\x1b[<{code | mod | 32};{x};{y}M")
            elif not pressed and self.mouse == "all":
                out.append(f"\x1b[<{3 | mod | 32};{x};{y}M")
        return "".join(out)


# ------------------------------------------------------------------- ctypes side
# Fixed-width fields, so the layout is the Win32 one on every platform (DWORD and BOOL are
# 32-bit on Windows but ctypes.wintypes makes them 64-bit on Linux and macOS).
_WORD, _DWORD, _BOOL, _SHORT = ctypes.c_uint16, ctypes.c_uint32, ctypes.c_int32, ctypes.c_int16


class _COORD(ctypes.Structure):
    _fields_ = [("X", _SHORT), ("Y", _SHORT)]


class _SMALL_RECT(ctypes.Structure):
    _fields_ = [("Left", _SHORT), ("Top", _SHORT),
                ("Right", _SHORT), ("Bottom", _SHORT)]


class _CHAR(ctypes.Union):
    # A UTF-16 code unit as a number: wchar_t isn't 16 bits everywhere, and a lone
    # surrogate half has to survive the trip.
    _fields_ = [("UnicodeChar", _WORD), ("AsciiChar", ctypes.c_char)]


class _KEY_EVENT_RECORD(ctypes.Structure):
    _fields_ = [("bKeyDown", _BOOL), ("wRepeatCount", _WORD),
                ("wVirtualKeyCode", _WORD), ("wVirtualScanCode", _WORD),
                ("uChar", _CHAR), ("dwControlKeyState", _DWORD)]


class _MOUSE_EVENT_RECORD(ctypes.Structure):
    _fields_ = [("dwMousePosition", _COORD), ("dwButtonState", _DWORD),
                ("dwControlKeyState", _DWORD), ("dwEventFlags", _DWORD)]


class _WINDOW_BUFFER_SIZE_RECORD(ctypes.Structure):
    _fields_ = [("dwSize", _COORD)]


class _MENU_EVENT_RECORD(ctypes.Structure):
    _fields_ = [("dwCommandId", ctypes.c_uint32)]


class _FOCUS_EVENT_RECORD(ctypes.Structure):
    _fields_ = [("bSetFocus", _BOOL)]


class _EVENT(ctypes.Union):
    _fields_ = [("KeyEvent", _KEY_EVENT_RECORD), ("MouseEvent", _MOUSE_EVENT_RECORD),
                ("WindowBufferSizeEvent", _WINDOW_BUFFER_SIZE_RECORD),
                ("MenuEvent", _MENU_EVENT_RECORD), ("FocusEvent", _FOCUS_EVENT_RECORD)]


class INPUT_RECORD(ctypes.Structure):
    """The Win32 ``INPUT_RECORD`` structure."""
    _fields_ = [("EventType", _WORD), ("Event", _EVENT)]


class CONSOLE_SCREEN_BUFFER_INFO(ctypes.Structure):
    """The Win32 ``CONSOLE_SCREEN_BUFFER_INFO`` structure."""
    _fields_ = [("dwSize", _COORD), ("dwCursorPosition", _COORD), ("wAttributes", _WORD),
                ("srWindow", _SMALL_RECT), ("dwMaximumWindowSize", _COORD)]


def convert(rec: "INPUT_RECORD") -> "Record | None":
    """One ``INPUT_RECORD`` as a :data:`Record` (``None`` for menu events and unknown types)."""
    t = rec.EventType
    if t == KEY_EVENT:
        k = rec.Event.KeyEvent
        return KeyRecord(bool(k.bKeyDown), int(k.wRepeatCount), int(k.wVirtualKeyCode),
                         chr(k.uChar.UnicodeChar) if k.uChar.UnicodeChar else "", int(k.dwControlKeyState))
    if t == MOUSE_EVENT:
        m = rec.Event.MouseEvent
        return MouseRecord(m.dwMousePosition.X, m.dwMousePosition.Y, int(m.dwButtonState),
                           int(m.dwControlKeyState), int(m.dwEventFlags))
    if t == WINDOW_BUFFER_SIZE_EVENT:
        s = rec.Event.WindowBufferSizeEvent.dwSize
        return SizeRecord(s.X, s.Y)
    if t == FOCUS_EVENT:
        return FocusRecord(bool(rec.Event.FocusEvent.bSetFocus))
    return None


def load_kernel32():
    """The real ``kernel32`` with argument and result types set (Windows only)."""
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    H, D, B = wintypes.HANDLE, _DWORD, _BOOL
    k.GetConsoleMode.argtypes, k.GetConsoleMode.restype = [H, ctypes.POINTER(D)], B
    k.SetConsoleMode.argtypes, k.SetConsoleMode.restype = [H, D], B
    k.WaitForSingleObject.argtypes, k.WaitForSingleObject.restype = [H, D], D
    k.GetNumberOfConsoleInputEvents.argtypes = [H, ctypes.POINTER(D)]
    k.GetNumberOfConsoleInputEvents.restype = B
    k.ReadConsoleInputW.argtypes = [H, ctypes.POINTER(INPUT_RECORD), D, ctypes.POINTER(D)]
    k.ReadConsoleInputW.restype = B
    k.GetConsoleScreenBufferInfo.argtypes = [H, ctypes.POINTER(CONSOLE_SCREEN_BUFFER_INFO)]
    k.GetConsoleScreenBufferInfo.restype = B
    k.FlushConsoleInputBuffer.argtypes, k.FlushConsoleInputBuffer.restype = [H], B
    return k


def _os_handle(fd: int):
    import msvcrt  # type: ignore[import-not-found]
    return msvcrt.get_osfhandle(fd)


class WindowsConsole:
    """The console behind a pair of file descriptors.

    :param in_fd: the input descriptor (usually 0)
    :param out_fd: the output descriptor (usually 1), or ``None``
    :param kernel32: the Win32 API; :func:`load_kernel32` by default
    :param handle_of: maps a descriptor to its Win32 handle; ``msvcrt.get_osfhandle`` by default
    :raises TerminalError: if ``in_fd`` is not a console (a file, a pipe or ``NUL``)
    """

    BATCH = 64

    def __init__(self, in_fd: int, out_fd: int | None = None, *, kernel32=None,
                 handle_of: Callable[[int], object] | None = None, env=None):
        self.k = kernel32 if kernel32 is not None else load_kernel32()
        handle_of = handle_of or _os_handle
        env = os.environ if env is None else env
        try:
            self.hin = handle_of(in_fd)
            self.hout = handle_of(out_fd) if out_fd is not None else None
        except OSError as e:
            raise TerminalError("input is not a Windows console", cause=e) from e
        self.input_mode = self._get(self.hin)
        if self.input_mode is None:
            raise TerminalError("input is not a Windows console",
                                hint="run it in Windows Terminal or a console window, not through a pipe")
        self.output_mode = self._get(self.hout) if self.hout is not None else None
        self.prefer_legacy = env.get(ENV_INPUT, "").strip().lower() == "legacy"
        self.vt_input = False
        self.decoder = RecordDecoder(vt=False, origin=self.window_origin)
        self._records = (INPUT_RECORD * self.BATCH)()

    # -- modes ---------------------------------------------------------------
    def _get(self, handle) -> int | None:
        mode = _DWORD()
        if not self.k.GetConsoleMode(handle, ctypes.byref(mode)):
            return None
        return int(mode.value)

    def _set(self, handle, mode: int) -> bool:
        return bool(self.k.SetConsoleMode(handle, mode))

    def enable_vt_output(self) -> bool:
        """Turn on escape-sequence output; False on consoles that can't (before Windows 10)."""
        if self.output_mode is None:
            return False
        mode = self._get(self.hout)
        if mode is None:
            return False
        if mode & ENABLE_VIRTUAL_TERMINAL_PROCESSING:
            return True
        return self._set(self.hout, mode | ENABLE_VIRTUAL_TERMINAL_PROCESSING | ENABLE_PROCESSED_OUTPUT)

    def save(self) -> tuple[int | None, int | None]:
        """The current input and output modes, for :meth:`restore`."""
        return self._get(self.hin), (self._get(self.hout) if self.hout is not None else None)

    def restore(self, saved: tuple[int | None, int | None]) -> None:
        """Put back modes from :meth:`save` (errors are ignored: this runs on the way out)."""
        inp, outp = saved
        try:
            if inp is not None:
                self._set(self.hin, inp)
            if outp is not None and self.hout is not None:
                self._set(self.hout, outp)
        except Exception:
            pass

    def set_raw(self, signals: bool = True, mouse: str | None = None, focus: bool = False,
                keyboard: bool = False) -> None:
        """Unbuffered, no-echo input, with input sequences when the console supports them.

        ``signals=False`` delivers Ctrl+C as a key instead of interrupting. ``keyboard=True``
        reads key records directly (not the console's sequences), so key repeats and releases
        can be reported as the kitty keyboard protocol would."""
        base = self._get(self.hin)
        if base is None:
            raise TerminalError("could not read the console mode")
        mode = base & ~(ENABLE_LINE_INPUT | ENABLE_ECHO_INPUT | ENABLE_QUICK_EDIT_MODE |
                        ENABLE_MOUSE_INPUT | ENABLE_VIRTUAL_TERMINAL_INPUT | ENABLE_PROCESSED_INPUT)
        mode |= ENABLE_EXTENDED_FLAGS | ENABLE_WINDOW_INPUT       # extended flags: quick-edit really goes off
        if signals:
            mode |= ENABLE_PROCESSED_INPUT
        self.vt_input = False
        if not self.prefer_legacy and not keyboard:
            self.vt_input = self._set(self.hin, mode | ENABLE_VIRTUAL_TERMINAL_INPUT)
        if not self.vt_input:
            legacy = mode | (ENABLE_MOUSE_INPUT if mouse else 0)
            if not self._set(self.hin, legacy):
                raise TerminalError("could not switch the console to raw mode")
        self.enable_vt_output()
        self.decoder = RecordDecoder(vt=self.vt_input, mouse=mouse, focus=focus, origin=self.window_origin,
                                     keyboard=keyboard)

    # -- input ---------------------------------------------------------------
    def wait(self, timeout: float | None) -> bool:
        """True once input records are waiting (``timeout`` seconds, ``None`` = forever)."""
        ms = INFINITE if timeout is None else max(0, int(timeout * 1000 + 0.5))
        r = self.k.WaitForSingleObject(self.hin, ms)
        if r == WAIT_OBJECT_0:
            return True
        if r == WAIT_TIMEOUT:
            return False
        raise TerminalError("waiting for console input failed", hint="the console went away")

    def pending(self) -> int:
        """How many input records are waiting."""
        n = _DWORD()
        if not self.k.GetNumberOfConsoleInputEvents(self.hin, ctypes.byref(n)):
            raise TerminalError("reading the console failed", hint="the console went away")
        return int(n.value)

    def read(self) -> list[Record]:
        """Read the waiting records without blocking (an empty list if there are none)."""
        out: list[Record] = []
        while self.pending():
            n = _DWORD()
            if not self.k.ReadConsoleInputW(self.hin, self._records, self.BATCH, ctypes.byref(n)):
                raise TerminalError("reading the console failed", hint="the console went away")
            for i in range(int(n.value)):
                rec = convert(self._records[i])
                if rec is not None:
                    out.append(rec)
            if n.value < self.BATCH:
                break
        return out

    def read_text(self) -> tuple[str, bool]:
        """The waiting input as VT text, and whether the console was resized."""
        return self.decoder.decode(self.read())

    def window_origin(self) -> tuple[int, int]:
        """Buffer column and row of the window's top-left corner."""
        if self.hout is None:
            return 0, 0
        info = CONSOLE_SCREEN_BUFFER_INFO()
        try:
            if self.k.GetConsoleScreenBufferInfo(self.hout, ctypes.byref(info)):
                return info.srWindow.Left, info.srWindow.Top
        except Exception:
            pass
        return 0, 0


def enable_vt_output(fd: int | None, *, kernel32=None, handle_of: Callable[[int], object] | None = None) -> bool:
    """Turn on escape-sequence output for a console descriptor.

    True when sequences will work (already on, turned on, or not a console at all, such as a
    file or a pipe into another program); False for a console that refuses (before Windows 10)."""
    if fd is None:
        return True
    try:
        k = kernel32 if kernel32 is not None else load_kernel32()
        h = (handle_of or _os_handle)(fd)
        mode = _DWORD()
        if not k.GetConsoleMode(h, ctypes.byref(mode)):
            return True                        # not a console
        if mode.value & ENABLE_VIRTUAL_TERMINAL_PROCESSING:
            return True
        return bool(k.SetConsoleMode(h, mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING | ENABLE_PROCESSED_OUTPUT))
    except (OSError, AttributeError, ImportError):
        return True


def open_console(in_fd: int, out_fd: int | None) -> WindowsConsole | None:
    """The console for these descriptors, or ``None`` if input is not a console."""
    try:
        return WindowsConsole(in_fd, out_fd)
    except (TerminalError, OSError, AttributeError):
        return None


IS_WINDOWS = sys.platform == "win32"
