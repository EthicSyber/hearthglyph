"""The ``hearthglyph sockets`` screen: a conversation with a network service, byte by byte, or a
port listened on and everyone who connects."""
from __future__ import annotations

from typing import Any

from ..errors import HearthglyphException
from ..term import App, Keymap, Scene, TextInput, key_hints, panel, pick_file
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate
from .sockets import ENDINGS, Connection, Listener, SocketError, Transcript, parse_input

__all__ = ["SocketScene", "run_sockets"]

WAY_STYLE = {"in": "text", "out": "accent", "note": "muted"}


class SocketScene(Scene):
    """Talk to ``host:port`` (or, with ``listen``, wait on a port). Type and press enter to send.

    ``f2`` shows the bytes as hex, ``f3`` takes what you type as hex, ``f4`` changes the line
    ending sent (none, LF, CRLF), ``f5`` connects again, ``f6`` shows times, ``tab`` picks who to
    answer when listening, ``f8`` hangs up on them, ``ctrl+s`` saves the transcript (``.txt``,
    ``.json``, or ``.bin`` for the bytes received).
    """

    def __init__(self, host: str = "", port: int = 0, proto: str = "tcp", listen: bool = False,
                 bind: str = "127.0.0.1", echo: bool = False, verify: bool = True, ending: str = "LF"):
        self.host, self.port, self.proto = host, port, proto
        self.listen, self.bind, self.echo, self.verify = listen, bind, echo, verify
        self.ending = ending
        self.transcript = Transcript()
        self.conn: Connection | None = None
        self.ear: Listener | None = None
        self.error: str | None = None
        self.busy = False
        self.hex_view = False
        self.hex_input = False
        self.times = False
        self.top: int | None = None                       # None: follow the newest
        self.input = TextInput(placeholder="type and press enter to send (\\r \\n \\t \\x00 work)")
        self.input.focused = True
        self.keymap = Keymap(name="Sockets")
        self.keymap.add("Show bytes as hex", self.toggle_hex_view, "f2", group="Sockets")
        self.keymap.add("Type hex", self.toggle_hex_input, "f3", group="Sockets", hint="48 65 6c 6c 6f")
        self.keymap.add("Line ending", self.next_ending, "f4", group="Sockets", hint="none, LF, CRLF")
        self.keymap.add("Connect again", self.reconnect, "f5", group="Sockets")
        self.keymap.add("Show times", self.toggle_times, "f6", group="Sockets")
        self.keymap.add("Hang up on them", self.kick, "f8", group="Sockets", hint="when listening")
        self.keymap.add("Save the transcript", self.save, "ctrl+s", group="Sockets", hint=".txt, .json or .bin")

    # ------------------------------------------------------------ connecting
    def on_enter(self) -> None:
        self.reconnect()

    def on_exit(self) -> None:
        self.close()

    def _wake(self) -> None:
        app = getattr(self, "app", None)
        if app is not None:
            app.call_soon(lambda: None)                  # redraw on the app's thread

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
        if self.ear is not None:
            self.ear.close()

    def reconnect(self) -> None:
        if self.busy:
            return
        self.close()
        self.error = None
        if self.listen:
            try:
                self.ear = Listener(self.port, self.proto, self.bind, self.echo, self._wake, self.transcript).start()
            except HearthglyphException as e:
                self.error = e.message + (f" ({e.hint})" if e.hint else "")
            return
        if not self.host:
            self.error = "nothing to connect to: hearthglyph sockets HOST:PORT"
            return
        self.busy = True
        conn = Connection(self.host, self.port, self.proto, verify=self.verify, on_change=self._wake,
                          transcript=self.transcript)

        def done(_: Any) -> None:
            self.busy, self.conn = False, conn

        def failed(e: BaseException) -> None:
            self.busy = False
            msg = getattr(e, "message", None) or str(e)
            hint = getattr(e, "hint", None)
            self.error = msg + (f" ({hint})" if hint else "")
            self.transcript.add("note", note="✖ " + self.error)
        self.app.run_in_thread(conn.open, on_done=done, on_error=failed, name="connect")

    # --------------------------------------------------------------- talking
    def send(self) -> None:
        try:
            data = parse_input(self.input.value, self.hex_input, self.ending)
        except HearthglyphException as e:
            self.app.toast(e.message, "bad")
            return
        try:
            if self.ear is not None:
                self.ear.send(data)
            elif self.conn is not None:
                self.conn.send(data)
            else:
                raise SocketError("not connected" + (": f5 connects again" if not self.busy else " yet"))
        except SocketError as e:
            self.app.toast(e.message, "bad")
            return
        self.input.value, self.input.cursor = "", 0
        self.top = None

    def toggle_hex_view(self) -> None:
        self.hex_view = not self.hex_view

    def toggle_hex_input(self) -> None:
        self.hex_input = not self.hex_input
        self.input.placeholder = ("hex bytes, like 48 65 6c 6c 6f" if self.hex_input else
                                  "type and press enter to send (\\r \\n \\t \\x00 work)")

    def next_ending(self) -> None:
        names = list(ENDINGS)
        self.ending = names[(names.index(self.ending) + 1) % len(names)]

    def toggle_times(self) -> None:
        self.times = not self.times

    def kick(self) -> None:
        if self.ear is not None and self.ear.current:
            self.ear.kick()

    def save(self) -> None:
        def done(path) -> None:
            try:
                self.transcript.save(path)
            except HearthglyphException as e:
                self.app.toast(e.message, "bad")
                return
            self.app.toast(f"saved {path.name}")
        pick_file(self.app, mode="save", patterns=["*.txt", "*.json", "*.bin"], name="transcript.txt", on_pick=done)

    # ------------------------------------------------------------------ keys
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev == "enter":
            self.send()
        elif ev == "tab" and self.ear is not None and self.ear.peers:
            names = list(self.ear.peers)
            i = names.index(self.ear.current) if self.ear.current in names else -1
            self.ear.current = names[(i + 1) % len(names)]
        elif ev in ("pageup", "pagedown", "up", "down"):
            step = {"pageup": -10, "pagedown": 10, "up": -1, "down": 1}[ev]
            n = len(self.transcript.lines("hex" if self.hex_view else "text", self.times))
            top = self.top if self.top is not None else max(0, n - self._rows)
            top = max(0, top + step)
            self.top = None if top >= n - self._rows else top
        elif ev == "escape":
            self.close()
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
        else:
            return self.input.handle(ev)
        return True

    # --------------------------------------------------------------- drawing
    _rows = 10

    def status(self) -> str:
        t = self.transcript
        if self.listen:
            ear = self.ear
            if ear is None:
                return "not listening"
            who = f"answering {ear.current}" if ear.current else "nobody connected yet"
            return f"listening on {self.proto.upper()} {ear.port} · {len(ear.peers)} connected · {who}"
        if self.busy:
            return f"connecting to {self.host}:{self.port}…"
        c = self.conn
        state = "connected" if c is not None and c.open_ else "not connected"
        tls = ""
        if c is not None and c.tls:
            tls = f" · {c.tls['version']}" + ("" if c.tls["trusted"] else " (certificate not checked)")
        return f"{self.proto.upper()} {self.host}:{self.port} · {state}{tls} · {t.bytes_out:,} B sent, {t.bytes_in:,} B received"

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        s.text(1, 0, truncate(self.status(), W - 2), th.title)
        if self.error and not self.transcript.chunks:
            s.text(1, 1, truncate("✖ " + self.error, W - 2), th.bad)
        box = panel(s, Rect(0, 1, W, H - 5), "Transcript" + (" · hex" if self.hex_view else ""))
        self._rows = box.height
        lines = self.transcript.lines("hex" if self.hex_view else "text", self.times)
        top = max(0, len(lines) - box.height) if self.top is None else min(self.top, max(0, len(lines) - box.height))
        for i, (way, line) in enumerate(lines[top:top + box.height]):
            box.text(0, i, truncate(line, box.width), getattr(th, WAY_STYLE[way], th.text))
        if not lines:
            box.text(0, 0, "nothing yet", th.muted)
        mode = f"{'hex' if self.hex_input else 'text'} · ending {self.ending}"
        self.input.draw(panel(s, Rect(0, H - 4, W, 3), f"Send ({mode})", focus=True))
        hints = [("enter", "send"), ("f2", "hex view"), ("f3", "hex input"), ("f4", "ending"), ("f5", "again")]
        if self.listen:
            hints += [("tab", "next peer"), ("f8", "hang up")]
        hints += [("ctrl+s", "save"), ("esc", "quit")]
        key_hints(s, H - 1, hints)


def run_sockets(**options: Any) -> None:
    """Open the sockets screen (``host``, ``port``, ``proto``, ``listen``... as :class:`SocketScene`
    takes them; anything else goes to the :class:`~hearthglyph.term.App`)."""
    scene_keys = ("host", "port", "proto", "listen", "bind", "echo", "verify", "ending")
    scene = SocketScene(**{k: options.pop(k) for k in scene_keys if k in options})
    app = App(scene, title="sockets", **options)
    app.keymap.standard()
    app.run()
