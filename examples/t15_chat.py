"""Tutorial 15 - background work and networking: a chat room for your local network.

    python examples/t15_chat.py host            # start a room (shows the address to share)
    python examples/t15_chat.py join HOST[:PORT] [name]

Keys: type and press enter to send, esc quits.
"""
import sys

from hearthglyph.term import App, Key, LogView, Paste, Rect, Scene, Surface, TextInput, escape_markup, key_hints, panel
from hearthglyph.term.net import DEFAULT_PORT, connect, listen, local_addresses, parse_address


class Chat(Scene):
    def __init__(self, mode: str = "host", address: str = "", name: str = "host", port: int = DEFAULT_PORT,
                 bind: str = "0.0.0.0") -> None:
        self.mode, self.name = mode, name
        self.log = LogView(500)
        self.input = TextInput(placeholder="say something…", on_submit=self.send)
        self.input.focused = True
        self.server = self.conn = None
        self.status = "starting…"
        self.address, self.port, self.bind = address, port, bind

    def on_enter(self) -> None:
        if self.mode == "host":
            # listen() returns at once; on_ready runs (on the app's thread) once it's listening
            self.server = listen(self.app, self.port, self.bind, on_ready=self.ready, on_error=self.failed,
                                 on_connect=lambda c: self.add(f"[dim]someone connected from {c.peer}[/]"),
                                 on_message=self.relay, on_close=self.gone)
        else:
            host, port = parse_address(self.address)
            self.conn = connect(self.app, host, port, on_open=self.joined, on_message=self.heard,
                                on_close=lambda c, why: self.set_status(f"disconnected: {why}"))

    # ------------------------------------------------------------ hosting
    def ready(self, server) -> None:
        where = next((a for a in local_addresses() if not a.startswith("127.")), "127.0.0.1")
        self.set_status(f"hosting · others join with: {where}:{server.port}")

    def failed(self, exc) -> None:
        self.set_status(f"couldn't host: {exc}")

    def relay(self, conn, msg: dict) -> None:
        """A message from someone: show it and pass it on to everyone else."""
        if msg.get("t") == "hello":
            conn.data["name"] = str(msg.get("name", "?"))[:16]
            self.add(f"[#7ccf6b]{escape_markup(conn.data['name'])} joined[/]")
            self.server.broadcast({"t": "said", "who": "", "text": f"{conn.data['name']} joined"})
        elif msg.get("t") == "say":
            who, text = conn.data.get("name", "?"), str(msg.get("text", ""))[:500]
            self.add(f"[#6fb8ff]{escape_markup(who)}:[/] {escape_markup(text)}")
            self.server.broadcast({"t": "said", "who": who, "text": text}, exclude=conn)

    def gone(self, conn, why: str) -> None:
        self.add(f"[dim]{escape_markup(conn.data.get('name', 'someone'))} left ({why})[/]")

    # ------------------------------------------------------------ joining
    def joined(self, conn) -> None:
        conn.send({"t": "hello", "name": self.name})
        self.set_status(f"connected to {conn.peer}")

    def heard(self, conn, msg: dict) -> None:
        if msg.get("t") == "said":
            who = msg.get("who")
            text = escape_markup(str(msg.get("text", "")))
            self.add(f"[#6fb8ff]{escape_markup(str(who))}:[/] {text}" if who else f"[dim]{text}[/]")

    # ------------------------------------------------------------- shared
    def send(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        self.input.value, self.input.cursor = "", 0
        self.add(f"[bold]{escape_markup(self.name)}:[/] {escape_markup(text)}")
        if self.server is not None:
            self.server.broadcast({"t": "said", "who": self.name, "text": text})
        elif self.conn is not None:
            self.conn.send({"t": "say", "text": text})

    def add(self, line: str) -> None:
        self.log.add(line)

    def set_status(self, text: str) -> None:
        self.status = text

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev == "escape":
            self.app.quit()
            return True
        if isinstance(ev, (Key, Paste)):
            return self.input.handle(ev)
        return self.log.handle(ev)

    def draw(self, s: Surface) -> None:
        box = panel(s, Rect(0, 0, s.width, s.height - 1), f"Chat · {self.status}", focus=True)
        self.log.draw(box.sub(0, 0, box.width, box.height - 2))
        box.text(0, box.height - 1, "› ", "bold #ff8c42")
        self.input.draw(box.sub(2, box.height - 1, box.width - 2, 1))
        key_hints(s, s.height - 1, [("enter", "send"), ("esc", "quit")], 1)


def make_scene(mode: str = "host", address: str = "", name: str = "host", **kw) -> Scene:
    return Chat(mode, address, name, **kw)


if __name__ == "__main__":
    args = sys.argv[1:] or ["host"]
    if args[0] == "join" and len(args) >= 2:
        scene = make_scene("join", args[1], args[2] if len(args) > 2 else "guest")
    else:
        scene = make_scene("host")
    App(scene, title="Chat").run()
