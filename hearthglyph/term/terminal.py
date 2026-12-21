"""The :class:`Terminal`: modes, input, size, and attribute-style formatting.

Example::

    from hearthglyph.term import Terminal

    term = Terminal()
    print(term.bold_ember("Welcome") + " to " + term.markup("[italic sky]hearthglyph[/]"))

    with term.session(mouse=True):          # raw input, alt screen, hidden cursor
        while (key := term.inkey(timeout=1)) != "q":
            ...

Everything a ``session`` changes is restored on exit - including after an
exception, Ctrl-Z suspend (re-entered automatically on resume) and at
interpreter exit.

On Windows the console is driven through :mod:`hearthglyph.term.winconsole`:
the same escape sequences in both directions, so apps run unchanged.
"""
from __future__ import annotations

import atexit
import io
import os
import select
import signal
import sys
import time
from collections import deque
from contextlib import contextmanager
from typing import Iterator

from ..errors import HearthAttributeError, NotATerminalError, StyleError, TerminalError, converting
from . import ansi, winconsole
from .caps import detect_depth, supports_sync_output
from .color import Style
from .keys import Event, InputParser, Key, Resize
from .markup import render as render_markup
from .width import display_width, wrap as wrap_plain

try:  # POSIX only; the engine still imports (headless) without them
    import termios
except ImportError:  # pragma: no cover
    termios = None  # type: ignore[assignment]


class FormattingString(str):
    """A style sequence that can also wrap text: ``term.bold_red("hi")``."""

    def __new__(cls, seq: str, normal: str = ansi.RESET):
        obj = super().__new__(cls, seq)
        obj._normal = normal if seq else ""
        return obj

    def __call__(self, *text: object) -> str:
        return str.__str__(self) + "".join(map(str, text)) + self._normal


class Terminal:
    """The terminal: modes, input, size and formatting.

    Use ``session()`` for full-screen apps, ``inkey()`` to read events, and
    attribute styles like ``term.bold_red("text")`` for formatted output."""
    def __init__(self, stream=None, infile=None, *, depth: int | None = None,
                 size: tuple[int, int] | None = None, force_styling: bool = False,
                 escdelay: float = 0.03):
        self.stream = stream if stream is not None else sys.__stdout__
        self._infile = infile if infile is not None else sys.__stdin__
        self._out_fd = _fileno(self.stream)
        self._in_fd = _fileno(self._infile)
        self.is_tty = self._out_fd is not None and os.isatty(self._out_fd)
        self.input_is_tty = self._in_fd is not None and os.isatty(self._in_fd)
        self._styling = force_styling or self.is_tty
        self._win: winconsole.WindowsConsole | None = None
        self._win_saved = None
        self._last_size: tuple[int, int] | None = None
        vt_ok = True
        if winconsole.IS_WINDOWS:
            if self.input_is_tty:          # isatty is also true for NUL: only a real console counts
                self._win = winconsole.open_console(self._in_fd, self._out_fd if self.is_tty else None)
                self.input_is_tty = self._win is not None
            if self.is_tty:
                vt_ok = winconsole.enable_vt_output(self._out_fd)
                if not vt_ok and not force_styling:
                    self._styling = False  # a console from before Windows 10 would print the codes
        if depth is None:
            depth = detect_depth(os.environ, (self.is_tty and vt_ok) or force_styling)
        self.depth = depth
        self.sync = supports_sync_output() and (self.is_tty or force_styling)
        from .graphics import detect_graphics
        self.graphics: str | None = detect_graphics(os.environ) if self.is_tty and vt_ok and depth > 0 else None
        self._size_override = size
        self.escdelay = escdelay
        self.parser = InputParser()
        self._events: deque[Event] = deque()
        self._wake_r = self._wake_w = None
        self._resized = False
        self._in_session = False
        self._session_cfg: dict = {}
        self._saved_attrs = None
        self._old_handlers: dict[int, object] = {}
        self.on_resume = None  # callback after Ctrl-Z/fg

    # ------------------------------------------------------------------ size
    @property
    def size(self) -> tuple[int, int]:
        """``(columns, rows)``; overridable for tests."""
        if self._size_override:
            return self._size_override
        for fd in (self._out_fd, self._in_fd):
            if fd is not None:
                try:
                    s = os.get_terminal_size(fd)
                    return s.columns, s.lines
                except OSError:
                    pass
        try:
            return int(os.environ["COLUMNS"]), int(os.environ["LINES"])
        except (KeyError, ValueError):
            return 80, 24

    @size.setter
    def size(self, value: tuple[int, int] | None) -> None:
        """``(columns, rows)``; overridable for tests."""
        self._size_override = value

    @property
    def cell_pixels(self) -> tuple[int, int]:
        """How big a cell is in pixels ``(width, height)``, as the terminal reports it (10×20 if
        it doesn't; ``HEARTHGLYPH_CELL=WxH`` overrides)."""
        from .graphics import cell_pixels
        return cell_pixels(self._out_fd if self.is_tty else None, self.size)

    @property
    def width(self) -> int:
        """Number of columns."""
        return self.size[0]

    @property
    def height(self) -> int:
        """Number of rows."""
        return self.size[1]

    # ------------------------------------------------------------------ output
    def write(self, text: str) -> None:
        """Write raw text to the output stream."""
        self.stream.write(text)

    def flush(self) -> None:
        """Flush the output stream (errors from a closed stream are ignored)."""
        try:
            self.stream.flush()
        except (OSError, ValueError):
            pass

    # ------------------------------------------------- attribute-style API
    def __getattr__(self, name: str) -> FormattingString:
        if name.startswith("_"):
            # Python's attribute protocol (hasattr, copy, pickle) requires a plain
            # AttributeError for private and dunder names.
            raise AttributeError(name)
        spec = _attr_to_spec(name)
        try:
            st = Style.parse(spec)
        except StyleError as e:
            raise HearthAttributeError(f"Terminal has no attribute or style {name!r}", cause=e,
                                       hint="style attributes look like bold_red or bold_white_on_blue") from e
        return self.style(st)

    def style(self, spec: "Style | str") -> FormattingString:
        """A FormattingString for a Style or style spec: ``term.style("bold red")("hi")``."""
        st = spec if isinstance(spec, Style) else Style.parse(spec)
        if not self._styling:
            return FormattingString("")
        return FormattingString(st.sgr(self.depth))

    def markup(self, text: str) -> str:
        """Render ``[bold red]markup[/]`` to an escape-coded string."""
        if not self._styling:
            from .markup import strip
            return strip(text)
        return render_markup(text, self.depth)

    def print(self, text: str = "", end: str = "\n") -> None:
        """Print markup text with a trailing newline."""
        self.write(self.markup(text) + end)
        self.flush()

    @property
    def normal(self) -> str:
        """The reset sequence (empty when not styling)."""
        return ansi.RESET if self._styling else ""

    @property
    def clear(self) -> str:
        """Home the cursor and clear the screen."""
        return ansi.HOME + ansi.CLEAR if self._styling else ""

    def move_xy(self, x: int, y: int) -> str:
        """Sequence that moves the cursor to x, y (0-based)."""
        return ansi.move(x, y) if self._styling else ""

    def move_yx(self, y: int, x: int) -> str:
        """Like :meth:`move_xy` with arguments swapped."""
        return self.move_xy(x, y)

    def color_rgb(self, r: int, g: int, b: int) -> FormattingString:
        """Foreground colour from r, g, b."""
        return self.style(Style.parse(f"#{r:02x}{g:02x}{b:02x}"))

    def on_color_rgb(self, r: int, g: int, b: int) -> FormattingString:
        """Background colour from r, g, b."""
        return self.style(Style.parse(f"on #{r:02x}{g:02x}{b:02x}"))

    def link(self, url: str, text: str) -> str:
        """An OSC 8 hyperlink (plain text when not styling)."""
        if not self._styling:
            return text
        return ansi.hyperlink(url) + text + ansi.hyperlink("")

    @staticmethod
    def strip_seqs(text: str) -> str:
        """Remove every escape sequence from text."""
        return ansi.strip(text)

    @staticmethod
    def length(text: str) -> int:
        """Display width of a string, ignoring escape sequences."""
        return display_width(ansi.strip(text))

    def ljust(self, text: str, width: int | None = None, fill: str = " ") -> str:
        """Pad on the right to ``width`` display cells, ignoring escape sequences."""
        width = self.width if width is None else width
        return text + fill * max(0, width - self.length(text))

    def rjust(self, text: str, width: int | None = None, fill: str = " ") -> str:
        """Pad on the left to ``width`` display cells."""
        width = self.width if width is None else width
        return fill * max(0, width - self.length(text)) + text

    def center(self, text: str, width: int | None = None, fill: str = " ") -> str:
        """Centre within ``width`` display cells."""
        width = self.width if width is None else width
        gap = max(0, width - self.length(text))
        return fill * (gap // 2) + text + fill * (gap - gap // 2)

    def wrap(self, text: str, width: int | None = None) -> list[str]:
        """Word-wrap text that may contain escape sequences; styles that are
        open at a line break are re-applied on the next line."""
        width = self.width if width is None else width
        if ansi.strip(text) == text:
            return wrap_plain(text, width)
        out: list[str] = []
        for para in text.split("\n"):
            line, lw, has_word, active = "", 0, False, ""
            for word in para.split(" "):
                ww = self.length(word)
                if has_word and lw + 1 + ww > width:
                    out.append(line + (ansi.RESET if active else ""))
                    line, lw, has_word = active, 0, False
                elif has_word:
                    line += " "
                    lw += 1
                line += word
                lw += ww
                has_word = has_word or ww > 0
                for chunk, is_seq in ansi.split_sequences(word):
                    if is_seq and chunk.startswith("\x1b[") and chunk.endswith("m"):
                        active = "" if chunk in ("\x1b[0m", "\x1b[m") else active + chunk
            out.append(line)
        return out

    # ------------------------------------------------------------------ modes
    def _require_tty(self) -> bool:
        return termios is not None and self.input_is_tty and self._win is None

    @contextmanager
    def raw(self, signals: bool = True) -> Iterator[None]:
        """Unbuffered, no-echo input. With ``signals=False`` Ctrl-C/Z arrive as keys."""
        if self._win is not None:
            saved = self._win.save()
            try:
                self._win.set_raw(signals)
                yield
            finally:
                self._win.restore(saved)
            return
        if not self._require_tty():
            yield
            return
        with converting("could not read terminal settings"):
            saved = termios.tcgetattr(self._in_fd)
        try:
            self._set_raw(signals)
            yield
        finally:
            termios.tcsetattr(self._in_fd, termios.TCSADRAIN, saved)

    def _set_raw(self, signals: bool, suspend: bool = True) -> None:
        try:
            attrs = termios.tcgetattr(self._in_fd)
        except termios.error as e:
            raise TerminalError("could not switch the terminal to raw mode", cause=e) from e
        iflag, oflag, cflag, lflag = attrs[0], attrs[1], attrs[2], attrs[3]
        iflag &= ~(termios.BRKINT | termios.ICRNL | termios.INPCK | termios.ISTRIP | termios.IXON)
        lflag &= ~(termios.ECHO | termios.ICANON | termios.IEXTEN)
        if not signals:
            lflag &= ~termios.ISIG
        cc = list(attrs[6])
        cc[termios.VMIN] = 1
        cc[termios.VTIME] = 0
        if not suspend:                                           # ctrl+z comes as a key
            try:
                cc[termios.VSUSP] = os.fpathconf(self._in_fd, "PC_VDISABLE")
            except (OSError, ValueError):
                cc[termios.VSUSP] = 0
        termios.tcsetattr(self._in_fd, termios.TCSADRAIN, [iflag, oflag, cflag, lflag, attrs[4], attrs[5], cc])

    @contextmanager
    def cbreak(self) -> Iterator[None]:
        """Context manager for unbuffered input with signals enabled."""
        with self.raw(signals=True):
            yield

    @contextmanager
    def _mode(self, on: str, off: str) -> Iterator[None]:
        self.write(on)
        self.flush()
        try:
            yield
        finally:
            self.write(off)
            self.flush()

    def fullscreen(self):
        """Context manager for the alternate screen."""
        return self._mode(ansi.ALT_SCREEN_ON + ansi.HOME + ansi.CLEAR, ansi.ALT_SCREEN_OFF)

    def hidden_cursor(self):
        """Context manager that hides the cursor."""
        return self._mode(ansi.CURSOR_HIDE, ansi.CURSOR_SHOW)

    def mouse(self, mode: str = "click"):
        """Context manager enabling mouse reporting (``click``, ``drag`` or ``all``)."""
        return self._mode(ansi.mouse_on(mode), ansi.mouse_off(mode))

    def bracketed_paste(self):
        """Context manager enabling bracketed paste."""
        return self._mode(ansi.PASTE_ON, ansi.PASTE_OFF)

    def focus_events(self):
        """Context manager enabling focus in/out reports."""
        return self._mode(ansi.FOCUS_ON, ansi.FOCUS_OFF)

    def _enter_seq(self) -> str:
        c = self._session_cfg
        seq = ansi.ALT_SCREEN_ON + ansi.HOME + ansi.CLEAR + ansi.CURSOR_HIDE + ansi.AUTOWRAP_OFF
        if c.get("paste"):
            seq += ansi.PASTE_ON
        if c.get("mouse"):
            seq += ansi.mouse_on(c["mouse"])
        if c.get("focus"):
            seq += ansi.FOCUS_ON
        if c.get("title"):
            seq += ansi.title(c["title"])
        if c.get("key_releases") and self._win is None:
            seq += ansi.KEYS_PUSH + ansi.KEYS_QUERY
        return seq

    def _leave_seq(self) -> str:
        c = self._session_cfg
        seq = ansi.RESET
        if c.get("key_releases") and self._win is None:
            seq += ansi.KEYS_POP
        if c.get("focus"):
            seq += ansi.FOCUS_OFF
        if c.get("mouse"):
            seq += ansi.mouse_off(c["mouse"])
        if c.get("paste"):
            seq += ansi.PASTE_OFF
        return seq + ansi.AUTOWRAP_ON + ansi.CURSOR_SHOW + ansi.cursor_shape() + ansi.ALT_SCREEN_OFF

    def _enter(self) -> None:
        if self._win is not None:
            c = self._session_cfg
            self._win_saved = self._win.save()
            self._win.set_raw(c.get("signals", True), mouse=c.get("mouse"), focus=bool(c.get("focus")),
                              keyboard=bool(c.get("key_releases")))
            self._last_size = self.size
        elif self._require_tty():
            try:
                self._saved_attrs = termios.tcgetattr(self._in_fd)
            except termios.error as e:
                raise TerminalError("could not read terminal settings", cause=e) from e
            self._set_raw(self._session_cfg.get("signals", True), self._session_cfg.get("suspend_key", True))
        self.write(self._enter_seq())
        self.flush()

    def _leave(self) -> None:
        try:
            self.write(self._leave_seq())
            self.flush()
        except (OSError, ValueError):
            pass  # output already gone (closed pipe): still restore the input side
        if self._win is not None and self._win_saved is not None:
            self._win.restore(self._win_saved)
        if self._saved_attrs is not None and self._require_tty():
            try:
                termios.tcsetattr(self._in_fd, termios.TCSADRAIN, self._saved_attrs)
            except termios.error:
                pass

    def require_tty(self) -> None:
        """Raise :class:`NotATerminalError` unless input and output are a terminal."""
        if not (self.is_tty and self.input_is_tty):
            raise NotATerminalError("this program needs an interactive terminal",
                                    hint="run it directly in a terminal, not through a pipe or file")

    @contextmanager
    def session(self, *, mouse: "bool | str" = False, paste: bool = True, focus: bool = False,
                signals: bool = True, title: str | None = None,
                key_releases: bool = False, suspend_key: bool = True) -> Iterator["Terminal"]:
        """Full-screen app mode: raw input, alternate screen, hidden cursor, no
        autowrap, bracketed paste, optional mouse/focus reporting, live resize
        events, and correct Ctrl-Z suspend/resume. Everything is restored on exit.

        ``key_releases=True`` asks for key repeats and releases too (see
        :meth:`enable_key_releases`). ``suspend_key=False`` has Ctrl-Z arrive as a key, for the
        program to use (to undo, say) or to pass on to :meth:`suspend`."""
        self._session_cfg = dict(mouse="drag" if mouse is True else (mouse or None), paste=paste,
                                 focus=focus, signals=signals, title=title, key_releases=key_releases, suspend_key=suspend_key)
        self._in_session = True
        self._enter()
        atexit.register(self._emergency_restore)
        self._install_signals()
        try:
            yield self
        finally:
            self._uninstall_signals()
            self._leave()
            self._in_session = False
            atexit.unregister(self._emergency_restore)

    def _emergency_restore(self) -> None:
        if self._in_session:
            try:
                self._leave()
            except Exception:
                pass

    # ---------------------------------------------------------------- signals
    def _install_signals(self) -> None:
        if not hasattr(signal, "SIGWINCH"):
            return
        try:
            self._wake_r, self._wake_w = os.pipe()
            os.set_blocking(self._wake_r, False)
            os.set_blocking(self._wake_w, False)
            self._old_handlers[signal.SIGWINCH] = signal.signal(signal.SIGWINCH, self._on_winch)
            if self._session_cfg.get("signals", True):
                self._old_handlers[signal.SIGTSTP] = signal.signal(signal.SIGTSTP, self._on_tstp)
        except ValueError:  # not the main thread: resize is still detected by polling
            self._wake_r = self._wake_w = None

    def _uninstall_signals(self) -> None:
        for sig, handler in self._old_handlers.items():
            try:
                signal.signal(sig, handler)  # type: ignore[arg-type]
            except (ValueError, TypeError):
                pass
        self._old_handlers.clear()
        for fd in (self._wake_r, self._wake_w):
            if fd is not None:
                os.close(fd)
        self._wake_r = self._wake_w = None

    def _wake(self) -> None:
        if self._wake_w is not None:
            try:
                os.write(self._wake_w, b"!")
            except OSError:
                pass

    def _on_winch(self, signum, frame) -> None:
        self._resized = True
        self._wake()

    def _on_tstp(self, signum, frame) -> None:
        self._leave()
        signal.signal(signal.SIGTSTP, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGTSTP)
        # ...process is stopped here until `fg`...
        signal.signal(signal.SIGTSTP, self._on_tstp)
        self._enter()
        self._resized = True  # forces a full repaint
        if self.on_resume:
            self.on_resume()
        self._wake()

    def suspend(self) -> None:
        """Stop the program and go back to the shell, as Ctrl-Z does, until ``fg``. Nothing happens
        outside a session, or where there's no such thing (Windows)."""
        stop = getattr(signal, "SIGTSTP", None)
        if self._in_session and stop in self._old_handlers:
            self._on_tstp(stop, None)

    @property
    def in_session(self) -> bool:
        """True inside :meth:`session` (full-screen app mode)."""
        return self._in_session

    @property
    def key_releases(self) -> bool:
        """True once key releases have been asked for in this session."""
        return bool(self._session_cfg.get("key_releases")) if self._session_cfg else False

    def enable_key_releases(self) -> None:
        """Ask for key repeats and releases for the rest of the session (games that need to
        know which keys are held). Terminals that speak the kitty keyboard protocol (kitty,
        Ghostty, WezTerm, iTerm2, foot and others) then send :class:`~.keys.KeyRelease` events,
        and answer with a :class:`~.keys.KeyboardMode`; others ignore the request. On Windows
        the console's own key-up records are used. Undone when the session ends, and redone
        after Ctrl-Z and ``fg``."""
        if self._session_cfg.get("key_releases"):
            return
        self._session_cfg["key_releases"] = True
        if not self._in_session:
            return
        if self._win is not None:
            c = self._session_cfg
            self._win.set_raw(c.get("signals", True), mouse=c.get("mouse"), focus=bool(c.get("focus")),
                              keyboard=True)
        else:
            self.write(ansi.KEYS_PUSH + ansi.KEYS_QUERY)
            self.flush()

    def enable_mouse_moves(self) -> None:
        """Ask for the mouse's every move, not only drags (mode 1003), for the rest of the
        session, so hover effects and tooltips work. Does nothing when the session has no mouse
        or only asked for clicks."""
        c = self._session_cfg
        if not c or c.get("mouse") in (None, "click", "all"):
            return
        old, c["mouse"] = c["mouse"], "all"
        if not self._in_session:
            return
        if self._win is not None:
            self._win.set_raw(c.get("signals", True), mouse="all", focus=bool(c.get("focus")),
                              keyboard=bool(c.get("key_releases")))
        else:
            self.write(ansi.mouse_off(old) + ansi.mouse_on("all"))
            self.flush()

    @property
    def mouse_moves(self) -> bool:
        """True when the session reports every move of the mouse."""
        return bool(self._session_cfg) and self._session_cfg.get("mouse") == "all"

    # ------------------------------------------------------------------ input
    def push_event(self, event: Event | str) -> None:
        """Inject an event (strings like ``"ctrl+s"`` become keys). Useful for tests/macros."""
        self._events.append(Key.parse(event) if isinstance(event, str) else event)

    def read_line(self, prompt: str = "") -> str:
        """Plain line input (outside a session). Raises NotATerminalError at end of input."""
        try:
            return input(prompt)
        except EOFError as e:
            raise NotATerminalError("no more input available", cause=e) from e

    def feed(self, data: bytes | str) -> None:
        """Feed raw input bytes through the parser (tests, recorded sessions)."""
        self._events.extend(self.parser.feed(data))

    def inkey(self, timeout: float | None = None) -> Event | None:
        """Wait up to ``timeout`` seconds (``None`` = forever) for the next event."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if self._resized:
                self._resized = False
                return Resize(*self.size)
            if self._events:
                return self._events.popleft()
            if self._win is not None:
                if self._windows_input(deadline):
                    continue
                return None
            if self._in_fd is None or not self.input_is_tty:
                if self.parser.pending:
                    self._events.extend(self.parser.flush())
                    continue
                if timeout is not None:
                    time.sleep(max(0.0, timeout))
                return None
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            if self.parser.pending:  # a lone ESC (or partial sequence): give the rest time to arrive
                remaining = self.escdelay
            fds = [self._in_fd] + ([self._wake_r] if self._wake_r is not None else [])
            try:
                ready, _, _ = select.select(fds, [], [], remaining)
            except InterruptedError:
                continue
            if self._wake_r is not None and self._wake_r in ready:
                try:
                    os.read(self._wake_r, 64)
                except OSError:
                    pass
                continue
            if self._in_fd in ready:
                try:
                    data = os.read(self._in_fd, 4096)
                except (BlockingIOError, InterruptedError):
                    continue
                if not data:  # end of input (pty closed, ssh dropped): don't spin
                    raise TerminalError("terminal input was closed",
                                        hint="the controlling terminal went away")
                self._events.extend(self.parser.feed(data))
                continue
            if self.parser.pending:
                self._events.extend(self.parser.flush())
                continue
            if deadline is not None and time.monotonic() >= deadline:
                return None

    def _windows_input(self, deadline: float | None) -> bool:
        """One wait on the console (at most a tenth of a second, so resizes and Ctrl+C are
        noticed). True when there may be something to return; False at the deadline."""
        size = self.size
        if self._last_size is None:
            self._last_size = size
        elif size != self._last_size:          # conhost doesn't always send a record for this
            self._last_size = size
            self._resized = True
            return True
        remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
        if self.parser.pending:
            remaining = self.escdelay
        wait = 0.1 if remaining is None else min(remaining, 0.1)
        if self._win.wait(wait):
            text, resized = self._win.read_text()
            if resized and self.size != self._last_size:
                self._last_size = self.size
                self._resized = True
            if text:
                self._events.extend(self.parser.feed(text))
            return True
        if self.parser.pending:
            self._events.extend(self.parser.flush())
            return True
        return deadline is None or time.monotonic() < deadline

    def kbhit(self, timeout: float = 0) -> bool:
        """True if input is waiting (within ``timeout`` seconds)."""
        if self._events:
            return True
        if self._win is not None:
            return self._win.wait(timeout)
        if self._in_fd is None or not self.input_is_tty:
            return False
        r, _, _ = select.select([self._in_fd], [], [], timeout)
        return bool(r)


def _fileno(f) -> int | None:
    try:
        return f.fileno() if f is not None else None
    except (AttributeError, io.UnsupportedOperation, ValueError):
        return None


def _attr_to_spec(name: str) -> str:
    """``bold_bright_red_on_ember`` -> ``"bold bright_red on ember"``."""
    toks = name.split("_")
    out, i = [], 0
    while i < len(toks):
        t = toks[i]
        if t == "on":
            out.append("on")
        elif t == "bright" and i + 1 < len(toks):
            out.append("bright_" + toks[i + 1])
            i += 1
        else:
            out.append(t)
        i += 1
    return " ".join(out)
