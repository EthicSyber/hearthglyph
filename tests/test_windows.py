"""Windows console support, run on any platform against a simulated kernel32."""
from __future__ import annotations

import ctypes
import os
import threading
import time

import pytest

from hearthglyph.errors import TerminalError
from hearthglyph.term import App, InputParser, Key, Mouse, Resize, Scene
from hearthglyph.term import winconsole as wc
from hearthglyph.term.caps import detect_depth
from hearthglyph.term.color import BASIC, TRUECOLOR
from hearthglyph.term.terminal import Terminal

IN, OUT = 101, 202


# ------------------------------------------------------------------ the fake console
def key(ch: str = "", vk: int = 0, state: int = 0, down: bool = True, repeat: int = 1) -> wc.INPUT_RECORD:
    r = wc.INPUT_RECORD()
    r.EventType = wc.KEY_EVENT
    k = r.Event.KeyEvent
    k.bKeyDown, k.wRepeatCount, k.wVirtualKeyCode = down, repeat, vk
    k.uChar.UnicodeChar = ord(ch) if ch else 0
    k.dwControlKeyState = state
    return r


def mouse(x, y, buttons=0, flags=0, state=0) -> wc.INPUT_RECORD:
    r = wc.INPUT_RECORD()
    r.EventType = wc.MOUSE_EVENT
    m = r.Event.MouseEvent
    m.dwMousePosition.X, m.dwMousePosition.Y = x, y
    m.dwButtonState, m.dwEventFlags, m.dwControlKeyState = buttons, flags, state
    return r


def size(w, h) -> wc.INPUT_RECORD:
    r = wc.INPUT_RECORD()
    r.EventType = wc.WINDOW_BUFFER_SIZE_EVENT
    r.Event.WindowBufferSizeEvent.dwSize.X, r.Event.WindowBufferSizeEvent.dwSize.Y = w, h
    return r


def focus(on: bool) -> wc.INPUT_RECORD:
    r = wc.INPUT_RECORD()
    r.EventType = wc.FOCUS_EVENT
    r.Event.FocusEvent.bSetFocus = on
    return r


def menu() -> wc.INPUT_RECORD:
    r = wc.INPUT_RECORD()
    r.EventType = wc.MENU_EVENT
    return r


def vt_text(text: str) -> list[wc.INPUT_RECORD]:
    """What a VT-input console sends for typed text: one key-down record per UTF-16 unit."""
    units = text.encode("utf-16-le", "surrogatepass")
    out = []
    for i in range(0, len(units), 2):
        ch = units[i:i + 2].decode("utf-16-le", "surrogatepass")
        out += [key(ch), key(ch, down=False)]
    return out


class FakeKernel32:
    """The parts of kernel32 that hearthglyph uses, backed by a list of records."""

    def __init__(self, vt_input=True, vt_output=True):
        self.modes = {IN: 0x1F7, OUT: 0x0003}       # what a fresh cmd.exe console reports
        self.vt_input, self.vt_output = vt_input, vt_output
        self.queue: list[wc.INPUT_RECORD] = []
        self.lock = threading.Lock()
        self.origin = (0, 0)
        self.waits: list[int] = []
        self.gone = False

    def GetConsoleMode(self, h, ref):
        if h not in self.modes:
            return 0
        ref._obj.value = self.modes[h]
        return 1

    def SetConsoleMode(self, h, mode):
        if h not in self.modes:
            return 0
        if h == IN and mode & wc.ENABLE_VIRTUAL_TERMINAL_INPUT and not self.vt_input:
            return 0
        if h == OUT and mode & wc.ENABLE_VIRTUAL_TERMINAL_PROCESSING and not self.vt_output:
            return 0
        self.modes[h] = mode
        return 1

    def WaitForSingleObject(self, h, ms):
        if self.gone:
            return 0xFFFFFFFF
        self.waits.append(ms)
        with self.lock:
            if self.queue:
                return wc.WAIT_OBJECT_0
        time.sleep(min(ms, 5) / 1000)
        return wc.WAIT_TIMEOUT

    def GetNumberOfConsoleInputEvents(self, h, ref):
        with self.lock:
            ref._obj.value = len(self.queue)
        return 1

    def ReadConsoleInputW(self, h, arr, n, ref):
        with self.lock:
            take, self.queue = self.queue[:n], self.queue[n:]
        for i, r in enumerate(take):
            arr[i] = r
        ref._obj.value = len(take)
        return 1

    def GetConsoleScreenBufferInfo(self, h, ref):
        ref._obj.srWindow.Left, ref._obj.srWindow.Top = self.origin
        return 1

    def push(self, *records):
        with self.lock:
            for r in records:
                self.queue.extend(r if isinstance(r, list) else [r])


def console(k: FakeKernel32, env=None, out=True) -> wc.WindowsConsole:
    return wc.WindowsConsole(0, 1 if out else None, kernel32=k, handle_of={0: IN, 1: OUT}.__getitem__,
                             env=env or {})


def events(text: str) -> list:
    p = InputParser()
    return p.feed(text) + p.flush()


def legacy(*records) -> str:
    d = wc.RecordDecoder(vt=False, mouse="all", focus=True)
    return d.decode([wc.convert(r) for r in records])[0]


# ------------------------------------------------------------------ VT input records
def test_vt_records_pass_text_through():
    d = wc.RecordDecoder(vt=True)
    recs = [wc.convert(r) for r in vt_text("h\x1b[A\x1b[<0;3;4M")]
    text, resized = d.decode(recs)
    assert text == "h\x1b[A\x1b[<0;3;4M" and not resized
    assert events(text) == [Key("h", 0, "h"), Key("up"), Mouse(2, 3, "left", "press", 0)]


def test_vt_records_join_surrogate_pairs_even_across_reads():
    d = wc.RecordDecoder(vt=True)
    recs = [wc.convert(r) for r in vt_text("a🐉b")]
    assert d.decode(recs[:3])[0] == "a"               # the high half waits
    assert d.decode(recs[3:])[0] == "🐉b"
    assert d.decode([wc.KeyRecord(True, 1, 0, "\udc00", 0)])[0] == ""   # an orphan low half is dropped


def test_vt_records_repeat_and_ignore_key_up_and_mouse_records():
    d = wc.RecordDecoder(vt=True, mouse="all", focus=True)
    recs = [wc.convert(r) for r in (key("x", repeat=3), key("x", down=False), mouse(1, 1, 1),
                                    focus(True), key("", vk=0x10))]
    assert d.decode(recs) == ("xxx", False)


def test_alt_numpad_character_arrives_on_alt_release():
    for vt in (True, False):
        d = wc.RecordDecoder(vt=vt)
        assert d.decode([wc.convert(key("é", vk=wc.VK_MENU, down=False))])[0] == "é"
        assert d.decode([wc.convert(key("", vk=wc.VK_MENU, down=False))])[0] == ""


def test_size_records_report_a_resize():
    d = wc.RecordDecoder(vt=True)
    assert d.decode([wc.convert(size(90, 30))]) == ("", True)
    assert wc.convert(menu()) is None


# ------------------------------------------------------------------ legacy key records
CTRL, ALT, SHIFT = wc.LEFT_CTRL_PRESSED, wc.LEFT_ALT_PRESSED, wc.SHIFT_PRESSED


@pytest.mark.parametrize("record, expected", [
    (key(vk=0x26), "up"), (key(vk=0x28), "down"), (key(vk=0x25), "left"), (key(vk=0x27), "right"),
    (key(vk=0x26, state=CTRL), "ctrl+up"), (key(vk=0x25, state=SHIFT | ALT), "alt+shift+left"),
    (key(vk=0x24), "home"), (key(vk=0x23), "end"), (key(vk=0x21), "pageup"), (key(vk=0x22), "pagedown"),
    (key(vk=0x2D), "insert"), (key(vk=0x2E), "delete"), (key(vk=0x2E, state=SHIFT), "shift+delete"),
    (key(vk=0x70), "f1"), (key(vk=0x73), "f4"), (key(vk=0x70, state=CTRL), "ctrl+f1"),
    (key(vk=0x74), "f5"), (key(vk=0x7B), "f12"), (key(vk=0x79, state=SHIFT), "shift+f10"),
    (key("\t", vk=wc.VK_TAB), "tab"), (key("\t", vk=wc.VK_TAB, state=SHIFT), "shift+tab"),
    (key("\r", vk=wc.VK_RETURN), "enter"), (key("\x1b", vk=wc.VK_ESCAPE), "escape"),
    (key("\x08", vk=wc.VK_BACK), "backspace"), (key("\x08", vk=wc.VK_BACK, state=ALT), "alt+backspace"),
    (key(" ", vk=wc.VK_SPACE, state=CTRL), "ctrl+space"),
    (key("\x13", vk=0x53, state=CTRL), "ctrl+s"), (key("x", vk=0x58, state=ALT), "alt+x"),
    (key("q", vk=0x51), "q"), (key("Q", vk=0x51, state=SHIFT), "Q"),
])
def test_legacy_keys(record, expected):
    assert events(legacy(record)) == [Key.parse(expected)]


def test_legacy_altgr_characters_are_plain_text():
    altgr = wc.RIGHT_ALT_PRESSED | wc.LEFT_CTRL_PRESSED
    assert events(legacy(key("@", vk=0x51, state=altgr), key("€", vk=0x45, state=altgr))) == \
        [Key("@", 0, "@"), Key("€", 0, "€")]


def test_legacy_ignores_lone_modifiers_and_key_up():
    assert legacy(key(vk=0x10, state=SHIFT), key(vk=0x11, state=CTRL), key("a", vk=0x41, down=False)) == ""


def test_legacy_repeat_counts():
    assert events(legacy(key(vk=0x28, repeat=3))) == [Key("down")] * 3
    assert legacy(key("z", vk=0x5A, repeat=2)) == "zz"
    assert legacy(key("z", vk=0x5A, repeat=2, state=ALT)) == "\x1bz\x1bz"


def test_legacy_surrogates_and_repeat_zero():
    assert legacy(key("\ud83d", vk=0), key("\ude00", vk=0), key("k", vk=0x4B, repeat=0)) == "😀k"


# ------------------------------------------------------------------ legacy mouse records
def test_legacy_mouse_press_release_and_wheel():
    d = wc.RecordDecoder(vt=False, mouse="click")
    out = d.decode([wc.convert(r) for r in (
        mouse(4, 2, wc.FROM_LEFT_1ST_BUTTON_PRESSED), mouse(4, 2, 0),
        mouse(1, 1, wc.RIGHTMOST_BUTTON_PRESSED, state=CTRL), mouse(1, 1, 0),
        mouse(0, 0, 120 << 16, wc.MOUSE_WHEELED), mouse(0, 0, (-120 & 0xFFFF) << 16, wc.MOUSE_WHEELED),
        mouse(3, 3, wc.FROM_LEFT_1ST_BUTTON_PRESSED), mouse(5, 3, wc.FROM_LEFT_1ST_BUTTON_PRESSED, wc.MOUSE_MOVED),
        mouse(6, 6, 0, wc.MOUSE_MOVED),
    )])[0]
    assert events(out) == [
        Mouse(4, 2, "left", "press", 0), Mouse(4, 2, "left", "release", 0),
        Mouse(1, 1, "right", "press", Key.parse("ctrl+a").mods), Mouse(1, 1, "right", "release", 0),
        Mouse(0, 0, "none", "scroll_up", 0), Mouse(0, 0, "none", "scroll_down", 0),
        Mouse(3, 3, "left", "press", 0),                      # click mode: no drag, no motion
        Mouse(6, 6, "left", "release", 0),
    ]


def test_legacy_mouse_drag_and_motion_modes():
    held = wc.FROM_LEFT_1ST_BUTTON_PRESSED
    recs = [mouse(1, 1, held), mouse(2, 1, held, wc.MOUSE_MOVED), mouse(2, 1, 0), mouse(5, 5, 0, wc.MOUSE_MOVED)]
    drag = events(wc.RecordDecoder(vt=False, mouse="drag").decode([wc.convert(r) for r in recs])[0])
    assert [m.action for m in drag] == ["press", "drag", "release"]
    anything = events(wc.RecordDecoder(vt=False, mouse="all").decode([wc.convert(r) for r in recs])[0])
    assert [m.action for m in anything] == ["press", "drag", "release", "move"]
    assert wc.RecordDecoder(vt=False, mouse=None).decode([wc.convert(r) for r in recs]) == ("", False)


def test_legacy_mouse_uses_window_coordinates():
    d = wc.RecordDecoder(vt=False, mouse="click", origin=lambda: (0, 100))
    out = d.decode([wc.convert(mouse(7, 105, 1)), wc.convert(mouse(7, 50, 0))])[0]
    assert events(out) == [Mouse(7, 5, "left", "press", 0)]   # a release above the window is dropped


def test_legacy_focus_reports_only_when_asked():
    assert legacy(focus(True), focus(False)) == "\x1b[I\x1b[O"
    assert wc.RecordDecoder(vt=False).decode([wc.convert(focus(True))]) == ("", False)


# ------------------------------------------------------------------ console modes
def test_raw_mode_with_vt_input():
    k = FakeKernel32()
    c = console(k)
    saved = c.save()
    c.set_raw(signals=True, mouse="click")
    m = k.modes[IN]
    assert c.vt_input and m & wc.ENABLE_VIRTUAL_TERMINAL_INPUT
    assert not m & (wc.ENABLE_LINE_INPUT | wc.ENABLE_ECHO_INPUT | wc.ENABLE_QUICK_EDIT_MODE | wc.ENABLE_MOUSE_INPUT)
    assert m & wc.ENABLE_EXTENDED_FLAGS and m & wc.ENABLE_WINDOW_INPUT and m & wc.ENABLE_PROCESSED_INPUT
    assert k.modes[OUT] & wc.ENABLE_VIRTUAL_TERMINAL_PROCESSING
    c.set_raw(signals=False)
    assert not k.modes[IN] & wc.ENABLE_PROCESSED_INPUT          # Ctrl+C arrives as a key
    c.restore(saved)
    assert k.modes == {IN: 0x1F7, OUT: 0x0003}


def test_raw_mode_falls_back_to_legacy_records():
    k = FakeKernel32(vt_input=False)
    c = console(k)
    c.set_raw(mouse="click")
    assert not c.vt_input and not c.decoder.vt
    assert k.modes[IN] & wc.ENABLE_MOUSE_INPUT and not k.modes[IN] & wc.ENABLE_VIRTUAL_TERMINAL_INPUT
    k.push(key(vk=0x26))
    assert c.read_text() == ("\x1b[A", False)


def test_legacy_mode_can_be_forced():
    k = FakeKernel32()
    c = console(k, env={wc.ENV_INPUT: "Legacy"})
    c.set_raw()
    assert not c.vt_input and not k.modes[IN] & wc.ENABLE_VIRTUAL_TERMINAL_INPUT


def test_not_a_console():
    k = FakeKernel32()
    with pytest.raises(TerminalError):
        wc.WindowsConsole(5, None, kernel32=k, handle_of=lambda fd: 999, env={})
    with pytest.raises(TerminalError):
        wc.WindowsConsole(5, None, kernel32=k, handle_of=lambda fd: (_ for _ in ()).throw(OSError()), env={})
    assert wc.open_console(5, None) is None or os.name == "nt"


def test_enable_vt_output():
    hand = {1: OUT, 2: 999}.__getitem__
    assert wc.enable_vt_output(1, kernel32=FakeKernel32(), handle_of=hand)
    assert not wc.enable_vt_output(1, kernel32=FakeKernel32(vt_output=False), handle_of=hand)
    assert wc.enable_vt_output(2, kernel32=FakeKernel32(), handle_of=hand)       # a pipe: nothing to do
    assert wc.enable_vt_output(None)


def test_read_drains_more_than_one_batch_and_skips_menu_events():
    k = FakeKernel32()
    c = console(k)
    c.set_raw()
    k.push([key("a")] * (wc.WindowsConsole.BATCH + 10), menu(), size(80, 25))
    recs = c.read()
    assert len(recs) == wc.WindowsConsole.BATCH + 11 and recs[-1] == wc.SizeRecord(80, 25)
    assert c.read() == [] and not c.wait(0)


def test_wait_failure_and_window_origin():
    k = FakeKernel32()
    k.origin = (3, 40)
    c = console(k)
    assert c.window_origin() == (3, 40)
    assert console(k, out=False).window_origin() == (0, 0)
    k.gone = True
    with pytest.raises(TerminalError):
        c.wait(0.1)


# ------------------------------------------------------------------ the Terminal on Windows
@pytest.fixture
def windows(monkeypatch):
    """A Terminal that thinks it is on Windows: a pty supplies isatty, the fake supplies the console."""
    if not hasattr(os, "openpty"):
        pytest.skip("needs a pty to stand in for the console's file descriptors")
    k = FakeKernel32()
    master, slave = os.openpty()
    handles = {}

    def open_console(in_fd, out_fd):
        handles.update({in_fd: IN, out_fd: OUT})
        return wc.WindowsConsole(in_fd, out_fd, kernel32=k, handle_of=handles.__getitem__, env={})

    monkeypatch.setattr(wc, "IS_WINDOWS", True)
    monkeypatch.setattr(wc, "open_console", open_console)
    monkeypatch.setattr(wc, "enable_vt_output", lambda fd: k.vt_output)
    out = os.fdopen(os.dup(slave), "w", encoding="utf-8")
    inp = os.fdopen(os.dup(slave), "r", encoding="utf-8")
    stop = threading.Event()

    def drain():                                     # keep the pty from filling up
        while not stop.is_set():
            try:
                if not os.read(master, 65536):
                    break
            except OSError:
                break

    t = threading.Thread(target=drain, daemon=True)
    t.start()
    yield k, out, inp
    stop.set()
    out.close()
    inp.close()
    os.close(slave)
    os.close(master)
    t.join(1)


def test_terminal_session_on_windows(windows):
    k, out, inp = windows
    term = Terminal(out, inp, size=(80, 24))
    assert term.input_is_tty and term._win is not None
    with term.session(mouse=True):
        assert k.modes[IN] & wc.ENABLE_VIRTUAL_TERMINAL_INPUT
        k.push(vt_text("a\x1b[1;5A"))
        assert term.inkey(1) == Key("a", 0, "a")
        assert term.inkey(1) == Key.parse("ctrl+up")
        k.push(vt_text("\x1b"))
        assert term.inkey(1) == Key("escape")        # a lone ESC resolves after escdelay
        assert term.inkey(0.05) is None
        term.size = (100, 30)                        # the window was dragged
        assert term.inkey(1) == Resize(100, 30)
        k.push(size(100, 30))                        # its record changes nothing more
        assert term.inkey(0.05) is None
        term.size = (90, 30)
        k.push(size(90, 30))
        assert term.inkey(1) == Resize(90, 30) and term.inkey(0.05) is None
        assert not term.kbhit(0)
        k.push(vt_text("z"))
        assert term.kbhit(0) and term.inkey() == Key("z", 0, "z")
    assert k.modes == {IN: 0x1F7, OUT: 0x0003}
    assert max(k.waits) <= 100                        # waits are short, so Ctrl+C and resizes get through


def test_terminal_raw_and_legacy_console(windows):
    k, out, inp = windows
    k.vt_input = False
    term = Terminal(out, inp, size=(80, 24))
    with term.raw():
        assert not k.modes[IN] & wc.ENABLE_LINE_INPUT
        k.push(key(vk=0x7B), key("\x03", vk=0x43, state=CTRL))
        assert term.inkey(1) == Key("f12") and term.inkey(1) == Key.parse("ctrl+c")
    assert k.modes[IN] == 0x1F7


def test_terminal_nul_and_old_console(windows, monkeypatch):
    k, out, inp = windows
    monkeypatch.setattr(wc, "open_console", lambda i, o: None)     # isatty(NUL) is true, but it isn't a console
    term = Terminal(out, inp, size=(80, 24))
    assert not term.input_is_tty and term.inkey(0) is None
    k.vt_output = False
    old = Terminal(out, inp, size=(80, 24))
    assert old.bold_red("x") == "x" and old.depth == 0


def test_app_runs_on_windows(windows):
    k, out, inp = windows
    seen = []

    class Echo(Scene):
        def handle(self, event):
            if isinstance(event, Key):
                seen.append(str(event))
                if event == "q":
                    self.app.quit()
                return True
            return False

        def draw(self, s):
            s.text(0, 0, "keys: " + " ".join(seen))

    app = App(Echo(), term=Terminal(out, inp, size=(40, 10)))
    k.push(vt_text("hi\x1b[B"), key(vk=0x26), vt_text("q"))
    done = threading.Thread(target=app.run, daemon=True)
    done.start()
    done.join(5)
    assert not done.is_alive()
    assert seen == ["h", "i", "down", "q"]           # the legacy record is ignored in VT mode
    assert k.modes == {IN: 0x1F7, OUT: 0x0003}


def test_colour_depth_on_windows():
    assert detect_depth({}, True, platform="win32") == TRUECOLOR
    assert detect_depth({"WT_SESSION": "x", "TERM": "xterm"}, True, platform="linux") == TRUECOLOR
    assert detect_depth({}, True, platform="linux") == BASIC
    assert detect_depth({"NO_COLOR": "1"}, True, platform="win32") == 0


def test_structures_match_win32_sizes():
    assert ctypes.sizeof(wc.INPUT_RECORD) == 20
    assert ctypes.sizeof(wc.CONSOLE_SCREEN_BUFFER_INFO) == 22


# ------------------------------------------------------------------ saving on Windows
def test_atomic_write_retries_a_briefly_locked_file(tmp_path, monkeypatch):
    from hearthglyph.term import store
    real, calls = os.replace, []

    def flaky(src, dst):
        calls.append(dst)
        if len(calls) <= 2:
            raise PermissionError("in use")
        real(src, dst)

    monkeypatch.setattr(store, "RETRY_REPLACE", True)
    monkeypatch.setattr(store, "time", type("T", (), {"sleep": staticmethod(lambda s: None)}))
    monkeypatch.setattr(store.os, "replace", flaky)
    path = tmp_path / "save.json"
    store.atomic_write(path, "one")
    assert path.read_text(encoding="utf-8") == "one" and len(calls) == 3

    def locked(src, dst):
        raise PermissionError("in use")

    monkeypatch.setattr(store.os, "replace", locked)
    with pytest.raises(store.StorageError):
        store.atomic_write(path, "two")
    assert path.read_text(encoding="utf-8") == "one" and [p.name for p in tmp_path.iterdir()] == ["save.json"]
    monkeypatch.setattr(store, "RETRY_REPLACE", False)
    calls.clear()
    monkeypatch.setattr(store.os, "replace", flaky)
    with pytest.raises(store.StorageError):
        store.atomic_write(path, "three")
    assert len(calls) == 1


def test_windows_file_names():
    from hearthglyph.term.dialogs import windows_name_problem
    assert windows_name_problem("notes.md") is None and windows_name_problem("con-notes.md") is None
    assert "reserved" in windows_name_problem("CON")
    assert "reserved" in windows_name_problem("nul.txt") and "reserved" in windows_name_problem("Com1.log")
    assert ": ?" in windows_name_problem("why?: now")
    assert "dot or a space" in windows_name_problem("draft.")


def test_save_dialog_refuses_windows_names(tmp_path, monkeypatch):
    from hearthglyph.term import dialogs
    from hearthglyph.term.dialogs import pick_file
    monkeypatch.setattr(dialogs, "WINDOWS_NAMES", True)
    app = App(Scene(), headless=(80, 24))
    picked = []
    pick_file(app, tmp_path, mode="save", on_pick=picked.append)
    app.step()
    app.feed("tab", *"aux.txt", "enter")
    assert "reserved name" in app.step() and not picked
