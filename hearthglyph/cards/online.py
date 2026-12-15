"""Card games over the network: host a table, others join from their own terminals.

The host runs the game. Everyone else gets, after every move, only what their own seat may see
(hidden cards are sent as backs, never as cards), plus their legal moves when it's their turn,
and sends back which move they chose. The host checks every move. A player who drops out is
replaced by the computer, and can rejoin under the same name to take the seat back.

From the card table: **o** opens "Play online". From the command line::

    hearthglyph hearts --host            # host Hearts; the lobby shows the address to share
    hearthglyph join 192.168.1.20        # join it (":port" if it isn't the default, 7341)

Messages (JSON lines, see :mod:`hearthglyph.term.net`), all with a ``"t"`` type:

* joining: ``hello`` (name, proto) → ``welcome`` (seat, game) or ``error``; ``lobby`` updates
* playing: ``state`` (v, view, actions, mine, log, message, over, result) ↔ ``act`` (v, i)
* ``chat`` (text) both ways; ``bye`` when leaving
"""
from __future__ import annotations

import re
from typing import Any

from ..errors import HearthglyphException
from ..term import (Dialog, Key, Menu, MenuItem, Rect, Scene, Surface, ask_text, confirm, key_hints, panel,
                    current_theme as theme)
from ..term.net import DEFAULT_PORT, Connection, connect, listen, local_addresses, parse_address
from .card import Card
from .game import REGISTRY, Action, CardGame, Player, TableView, Zone
from .ui import TableScene

PROTO = 1
MAX_NAME = 16


# ==================================================================== serialising
def card_code(card: Card | None) -> str | None:
    """A card as text (``"10♥"``, ``"joker-red"``), or None for a hidden card."""
    if card is None:
        return None
    if card.is_joker:
        return f"joker-{card.joker}"
    return card.label


def card_from(code: str | None) -> Card | None:
    """The inverse of :func:`card_code`."""
    return None if code is None else Card.parse(code)


def view_to_data(view: TableView) -> dict[str, Any]:
    """A table view as JSON data. Face-down cards are sent as ``None``: their identity never leaves the host."""
    return {
        "title": view.title, "status": list(view.status),
        "zones": [{"name": z.name, "title": z.title, "layout": z.layout, "area": z.area, "note": z.note,
                   "active": z.active, "order": z.order, "dim": z.dim, "slots": z.slots,
                   "marks": {str(k): v for k, v in z.marks.items()},
                   "cards": [[card_code(c) if up else None, bool(up)] for c, up in z.cards]}
                  for z in view.zones],
    }


def view_from_data(d: dict[str, Any]) -> TableView:
    """A table view received from the host."""
    zones = []
    for z in d.get("zones", []):
        zones.append(Zone(str(z["name"]), str(z.get("title", "")),
                          [(card_from(c), bool(up)) for c, up in z.get("cards", [])],
                          z.get("layout", "row"), z.get("area", "middle"),
                          {int(k): str(v) for k, v in (z.get("marks") or {}).items()}, str(z.get("note", "")),
                          bool(z.get("active")), int(z.get("order", 0)), bool(z.get("dim")), int(z.get("slots", 0))))
    return TableView(str(d.get("title", "")), zones, [str(x) for x in d.get("status", [])])


def action_to_data(a: Action, i: int) -> dict[str, Any]:
    return {"i": i, "label": a.label, "hint": a.hint, "hotkey": a.hotkey, "source": a.source, "target": a.target,
            "cards": [card_code(c) for c in a.cards]}


def action_from_data(d: dict[str, Any]) -> Action:
    return Action("remote", str(d["label"]), tuple(c for c in (card_from(x) for x in d.get("cards", [])) if c),
                  d.get("source"), d.get("target"), int(d["i"]), d.get("hotkey"), str(d.get("hint", "")))


def clean_name(text: str) -> str:
    """A player name that's safe to show: printable, trimmed, at most 16 characters."""
    name = re.sub(r"[^\w .'\-]", "", str(text), flags=re.UNICODE).strip()[:MAX_NAME]
    return name or "Player"


# ========================================================================= host
class HostTable(TableScene):
    """The host's table: plays a seat locally and runs remote seats over the network."""

    keeps_history = False

    def __init__(self, game: CardGame, seats: list[dict[str, Any]], server, seed: int | None = None):
        self.seats = seats                     # [{"name", "conn": Connection|None, "local": bool}]
        self.server = server
        self.version = 0
        self.ai_seats_note: set[int] = set()
        # everyone at the table is a person except the computer seats: games that ask people
        # questions (Hearts' passing, say) then ask each of them
        players = [Player(s["name"], bool(s.get("local") or s.get("conn") is not None)) for s in seats]
        super().__init__(game, players, seed)
        server.on_message = self._message
        server.on_connect = self._joined
        server.on_close = self._left

    # seat state ------------------------------------------------------------
    def _remote(self, i: int) -> Connection | None:
        c = self.seats[i].get("conn")
        return c if c is not None and not c.closed else None

    @property
    def human_turn(self) -> bool:
        """True when it's the host's own move."""
        return not self.state.over and self.state.turn == self.viewer

    def _new_game(self) -> None:
        super()._new_game()
        self.viewer = next(i for i, s in enumerate(self.seats) if s.get("local"))
        self.version += 1
        self._broadcast(new_game=True)

    def _refresh(self) -> None:
        super()._refresh()
        if not self.state.over and not self.human_turn:
            cur = self.state.turn
            who = self.state.current.name
            text = f"{who} is choosing…" if self._remote(cur) else f"{who} is thinking…"
            self.menu.set_items([MenuItem(text, None, enabled=False)])
        if hasattr(self, "server"):
            self.version += 1
            self._broadcast()

    def update(self, dt: float) -> None:
        if self.state.over or self.human_turn or self._remote(self.state.turn):
            return
        super().update(dt)                     # the computer plays empty and dropped seats

    # network ------------------------------------------------------------------
    def _state_for(self, seat: int) -> dict[str, Any]:
        st = self.state
        mine = not st.over and st.turn == seat
        actions = [action_to_data(a, i) for i, a in enumerate(self.game.actions(st))] if mine else []
        sent = self.seats[seat].setdefault("sent_log", 0)
        self.seats[seat]["sent_log"] = len(st.log)
        sent_p = self.seats[seat].setdefault("sent_private", 0)
        self.seats[seat]["sent_private"] = len(st.private)
        mine_private = [f"[dim]{line}[/]" for who, line in st.private[sent_p:] if who == seat]
        return {"t": "state", "v": self.version, "seat": seat, "view": view_to_data(self.game.view(st, seat)),
                "actions": actions, "mine": mine, "turn": st.current.name, "log": st.log[sent:] + mine_private,
                "message": st.message, "over": st.over,
                "result": self.game.result_text(st) if st.over else ""}

    def _broadcast(self, new_game: bool = False) -> None:
        for i, s in enumerate(self.seats):
            conn = self._remote(i)
            if conn is not None:
                if new_game:
                    s["sent_log"] = s["sent_private"] = 0
                conn.send(self._state_for(i))

    def _seat_of(self, conn: Connection) -> int | None:
        return next((i for i, s in enumerate(self.seats) if s.get("conn") is conn), None)

    def _message(self, conn: Connection, msg: dict) -> None:
        kind = msg.get("t")
        if kind == "hello":
            self._rejoin(conn, msg)
            return
        seat = self._seat_of(conn)
        if seat is None:
            return
        if kind == "act":
            st = self.state
            if st.over or st.turn != seat or msg.get("v") != self.version:
                conn.send(self._state_for(seat))       # stale or out of turn: just resend the truth
                return
            legal = self.game.actions(st)
            i = msg.get("i")
            if not isinstance(i, int) or not 0 <= i < len(legal):
                conn.send(self._state_for(seat))
                return
            self.game.play(st, legal[i])
            self._refresh()
        elif kind == "chat":
            text = clean_chat(msg.get("text", ""))
            if text:
                self._chat(self.seats[seat]["name"], text)
        elif kind == "bye":
            conn.close("left the table")

    def _chat(self, who: str, text: str) -> None:
        self.log.add(f"[#6fb8ff]{who}:[/] {text}")
        for i, s in enumerate(self.seats):
            c = self._remote(i)
            if c is not None:
                c.send({"t": "chat", "who": who, "text": text})

    def say(self, text: str) -> None:
        """Send a chat line from the host."""
        self._chat(self.seats[self.viewer]["name"], clean_chat(text))

    def _joined(self, conn: Connection) -> None:
        pass                                       # waits for hello

    def _rejoin(self, conn: Connection, msg: dict) -> None:
        name = clean_name(msg.get("name", ""))
        seat = next((i for i, s in enumerate(self.seats) if s.get("dropped") and s["name"] == name), None)
        if seat is None:
            conn.send({"t": "error", "msg": "this game has already started"})
            conn.close("game in progress")
            return
        self.seats[seat].update(conn=conn, dropped=False, sent_log=0, sent_private=0)
        conn.send({"t": "welcome", "seat": seat, "game": self.game.key, "proto": PROTO})
        self.app.toast(f"{name} is back", "good")
        self.log.add(f"[#7ccf6b]{name} rejoined.[/]")
        conn.send(self._state_for(seat))

    def _left(self, conn: Connection, reason: str) -> None:
        seat = self._seat_of(conn)
        if seat is None:
            return
        s = self.seats[seat]
        s["conn"], s["dropped"] = None, True
        self.app.toast(f"{s['name']} left; the computer plays for them", "warn", 3)
        self.log.add(f"[#ffb36b]{s['name']} left ({reason}). The computer takes over until they rejoin.[/]")

    def on_exit(self) -> None:
        self.server.broadcast({"t": "bye", "msg": "the host left"})
        self.server.close()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev == "/":
            ask_text(self.app, "Say", "Message to the table", self.say)
            return True
        return super().handle(ev)


def clean_chat(text: Any) -> str:
    return re.sub(r"[\x00-\x1f\x7f\[\]]", "", str(text)).strip()[:200]


# ======================================================================= client
class ClientTable(TableScene):
    """A remote seat: draws what the host sends and sends back moves."""

    keeps_history = False

    def __init__(self, conn: Connection, game_key: str, first: dict[str, Any]):
        self.conn = conn
        game = REGISTRY.get(game_key) or next(iter(REGISTRY.values()))
        self.data: dict[str, Any] = {}
        self._result_shown = False
        self.lost = ""
        super().__init__(game, game.make_players("You"), None)
        conn.on_message = self._message
        conn.on_close = self._closed
        self._message(conn, first)

    # no local game: everything comes from the host
    def _new_game(self) -> None:
        self.state = self.game.new_game(None, 0)   # unused, but keeps the base class happy
        self.viewer = 0
        self.hitboxes = []
        self._ended = False

    @property
    def human_turn(self) -> bool:
        """True when the host says it's this seat's move."""
        return bool(self.data.get("mine")) and not self.lost

    @property
    def is_over(self) -> bool:
        """True once the host says the game has ended."""
        return bool(self.data.get("over"))

    def table_view(self) -> TableView:
        return self._view

    def table_message(self) -> str:
        return self.lost or str(self.data.get("message", ""))

    def _refresh(self) -> None:
        pass

    def update(self, dt: float) -> None:
        pass

    def on_enter(self) -> None:
        pass

    def _message(self, conn: Connection, msg: dict) -> None:
        kind = msg.get("t")
        if kind == "state":
            try:
                self._view = view_from_data(msg.get("view") or {})
                acts = [action_from_data(a) for a in msg.get("actions", [])]
            except (HearthglyphException, KeyError, TypeError, ValueError):
                return                             # a malformed update: keep the last good one
            if msg.get("seat") is not None and self.data.get("over") and not msg.get("over"):
                self.log.clear()
                self._result_shown = False
            self.data = msg
            for line in msg.get("log", []):
                self.log.add(str(line))
            if self.human_turn:
                items = [MenuItem(a.label, a, hint=a.hint, hotkey=a.hotkey) for a in acts]
                keep = self.menu.index
                self.menu.set_items(items)
                self.menu.index = min(keep, max(0, len(items) - 1))
            elif msg.get("over"):
                self.menu.set_items([MenuItem("Game over: waiting for the host", None, enabled=False)])
            else:
                self.menu.set_items([MenuItem(f"{msg.get('turn', '?')} is playing…", None, enabled=False)])
            if msg.get("over") and not self._result_shown and getattr(self, "app", None):
                self._result_shown = True
                self.app.push(Dialog("Game over", str(msg.get("result") or msg.get("message") or ""), ("OK",)))
        elif kind == "chat":
            self.log.add(f"[#6fb8ff]{clean_name(msg.get('who', '?'))}:[/] {clean_chat(msg.get('text', ''))}")
        elif kind == "bye":
            self.lost = "The host closed the table."

    def _closed(self, conn: Connection, reason: str) -> None:
        if not self.lost:
            self.lost = f"Disconnected: {reason}"
        self.menu.set_items([MenuItem("Disconnected: esc to leave", None, enabled=False)])
        if getattr(self, "app", None) and self in self.app.stack:
            self.app.toast("Connection lost", "bad", 4)

    def _choose(self, item: MenuItem) -> None:
        if isinstance(item.value, Action) and self.human_turn:
            self.conn.send({"t": "act", "v": self.data.get("v"), "i": item.value.value})
            self.data = {**self.data, "mine": False}
            self.menu.set_items([MenuItem("Sent…", None, enabled=False)])

    def _confirm_leave(self) -> None:
        if self.lost or self.is_over:
            self._leave()
        else:
            confirm(self.app, "Leave table", "Leave the game? The computer will play your seat.", self._leave)

    def _leave(self) -> None:
        self.conn.send({"t": "bye"})
        self.conn.close("left")
        self.app.pop(self)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev == "/" and not self.lost:
            ask_text(self.app, "Say", "Message to the table",
                     lambda text: self.conn.send({"t": "chat", "text": clean_chat(text)}))
            return True
        return super().handle(ev)


# ======================================================================== lobby
class HostLobby(Scene):
    """Waiting for players: shows the address to share and who has joined."""

    def __init__(self, game: CardGame, players: int | None = None, name: str = "You", port: int = DEFAULT_PORT,
                 host: str = "0.0.0.0", seed: int | None = None):
        self.game = game
        n = players or game.default_players
        self.n = max(game.min_players, min(game.max_players, n))
        self.name, self.port, self.host, self.seed = clean_name(name), port, host, seed
        self.seats: list[dict[str, Any]] = [{"name": self.name, "local": True}] + [
            {"name": "", "conn": None} for _ in range(self.n - 1)]
        self.server = None
        self.status = "Starting…"
        self.addresses = ["127.0.0.1"]
        self.menu = Menu([MenuItem("Start the game", "start"), MenuItem("Cancel", "cancel")], on_select=self._pick)

    def on_enter(self) -> None:
        self._listen(self.port)
        self.app.run_in_thread(local_addresses, on_done=lambda a: setattr(self, "addresses", a),
                               on_error=lambda e: None)

    def _listen(self, port: int) -> None:
        self.server = listen(self.app, port, self.host, on_message=self._message, on_close=self._left,
                             on_ready=self._ready, on_error=lambda e: self._failed(e, port), max_clients=self.n + 2)

    def _ready(self, srv) -> None:
        self.status = "Waiting for players"

    def _failed(self, exc: BaseException, port: int) -> None:
        if port != 0:
            self.status = f"Port {port} is busy; using another…"
            self._listen(0)
        else:
            self.status = f"Couldn't start: {exc}"

    @property
    def joined(self) -> list[dict[str, Any]]:
        """The seats people have taken (not counting yours)."""
        return [s for s in self.seats[1:] if s.get("conn") is not None]

    def _message(self, conn: Connection, msg: dict) -> None:
        if msg.get("t") != "hello" or conn.data.get("seat") is not None:
            if msg.get("t") == "bye":
                conn.close("left the lobby")
            return
        if msg.get("proto") != PROTO:
            conn.send({"t": "error", "msg": "different hearthglyph versions: update both"})
            conn.close("version mismatch")
            return
        free = next((i for i, s in enumerate(self.seats) if not s.get("local") and s.get("conn") is None), None)
        if free is None:
            conn.send({"t": "error", "msg": "the table is full"})
            conn.close("table full")
            return
        name = clean_name(msg.get("name", ""))
        taken = {s["name"] for s in self.seats if s.get("name")}
        base, k = name, 2
        while name in taken:
            name = f"{base[:MAX_NAME - 2]}{k}"
            k += 1
        self.seats[free].update(name=name, conn=conn)
        conn.data["seat"] = free
        conn.send({"t": "welcome", "seat": free, "game": self.game.key, "proto": PROTO, "name": name})
        self.app.toast(f"{name} joined", "good")
        self._lobby()

    def _left(self, conn: Connection, reason: str) -> None:
        for s in self.seats:
            if s.get("conn") is conn:
                self.app.toast(f"{s['name']} left", "warn")
                s.update(name="", conn=None)
        self._lobby()

    def _lobby(self) -> None:
        names = [s["name"] or "(open)" for s in self.seats]
        if self.server:
            self.server.broadcast({"t": "lobby", "game": self.game.name, "seats": names})

    def _pick(self, it: MenuItem) -> None:
        if it.value == "start":
            self.start()
        else:
            self.cancel()

    def start(self) -> None:
        """Fill open seats with the computer and deal."""
        if self.server is None or not self.server.ready:
            return
        names = ["Ash", "Brand", "Cinder", "Flint", "Pyra", "Smolder"]
        k = 0
        for s in self.seats:
            if not s.get("name"):
                s["name"] = names[k % len(names)] + " (cpu)"
                k += 1
        self.server.on_message = self.server.on_close = None
        table = HostTable(self.game, self.seats, self.server, self.seed)
        self.app.replace(table)

    def cancel(self) -> None:
        """Close the lobby, telling anyone who joined."""
        if self.server:
            self.server.broadcast({"t": "bye", "msg": "the host cancelled"})
            self.server.close()
        self.app.pop(self)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev == "escape":
            self.cancel()
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        r = Rect(0, 0, s.width, s.height).centered(min(64, s.width - 2), min(s.height - 1, 10 + self.n))
        box = panel(s, r, f"Hosting {self.game.name}", focus=True, footer=self.status)
        port = self.server.port if self.server and self.server.ready else self.port
        addrs = [a for a in self.addresses if not a.startswith("127.")] or ["127.0.0.1"]
        box.text(0, 0, "Others join with:", th.muted)
        box.text(0, 1, f"hearthglyph join {addrs[0]}" + (f":{port}" if port != DEFAULT_PORT else ""), th.accent)
        for i, seat in enumerate(self.seats):
            who = seat["name"] + (" (you)" if seat.get("local") else "") if seat.get("name") else \
                "open: the computer plays if nobody joins"
            box.text(0, 3 + i, f"Seat {i + 1}  ", th.muted)
            box.text(8, 3 + i, who, th.text if seat.get("name") else th.muted)
        self.menu.draw(box.sub(0, 4 + self.n, box.width, 2))


class JoinScene(Scene):
    """Connecting to a host, then waiting in its lobby until the game starts."""

    def __init__(self, address: str, name: str = "Player"):
        self.host, self.port = parse_address(address)
        self.name = clean_name(name)
        self.status = f"Connecting to {self.host}:{self.port}…"
        self.seats: list[str] = []
        self.game_key = ""
        self.game_name = ""
        self.failed = False
        self.conn: Connection | None = None

    def on_enter(self) -> None:
        self.conn = connect(self.app, self.host, self.port, on_open=self._open, on_message=self._message,
                            on_close=self._closed)

    def _open(self, conn: Connection) -> None:
        self.status = "Connected; saying hello…"
        conn.send({"t": "hello", "name": self.name, "proto": PROTO})

    def _message(self, conn: Connection, msg: dict) -> None:
        kind = msg.get("t")
        if kind == "welcome":
            self.game_key = str(msg.get("game", ""))
            g = REGISTRY.get(self.game_key)
            self.game_name = g.name if g else self.game_key
            if msg.get("name"):
                self.name = clean_name(msg["name"])
            self.status = "Waiting for the host to start"
        elif kind == "lobby":
            self.seats = [clean_name(x) if x != "(open)" else x for x in msg.get("seats", [])]
            self.game_name = str(msg.get("game", self.game_name))
        elif kind == "state" and self.game_key:
            if self.app.scene is self:             # (once the table has taken over, it gets these)
                self.app.replace(ClientTable(conn, self.game_key, msg))
        elif kind == "error":
            self.failed = True
            self.status = f"The host said: {clean_chat(msg.get('msg', 'no'))}"
        elif kind == "bye":
            self.failed = True
            text = clean_chat(msg.get("msg", "")) or "the host closed the table"
            self.status = text[:1].upper() + text[1:]

    def _closed(self, conn: Connection, reason: str) -> None:
        if self in getattr(self.app, "stack", []) and not self.failed:
            self.failed = True                     # keep the host's own explanation if it sent one
            self.status = reason[:1].upper() + reason[1:]

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q", "enter"):
            if self.conn and not self.conn.closed:
                self.conn.send({"t": "bye"})
                self.conn.close("left")
            self.app.pop(self)
        return True

    def draw(self, s: Surface) -> None:
        th = theme()
        r = Rect(0, 0, s.width, s.height).centered(min(64, s.width - 2), min(s.height - 1, 8 + len(self.seats)))
        box = panel(s, r, f"Joining {self.game_name or 'a table'}", focus=True, footer="esc leave")
        box.text(0, 0, self.status[: box.width], th.bad if self.failed else th.text)
        box.text(0, 1, f"You are {self.name}", th.muted)
        for i, who in enumerate(self.seats):
            box.text(0, 3 + i, f"Seat {i + 1}  ", th.muted)
            box.text(8, 3 + i, who, th.muted if who == "(open)" else th.text)


class OnlineMenu(Scene):
    """Host or join, with your name and the last address remembered."""
    opaque = False

    def __init__(self, game: CardGame | None = None):
        self.game = game
        self.prefs = _prefs()
        self.menu = Menu([], on_select=self._pick)
        self._items()

    def _items(self) -> None:
        g = self.game
        items = []
        if g is not None and g.max_players > 1:
            items.append(MenuItem(f"Host {g.name}", "host", hint=f"{g.min_players}-{g.max_players} players"))
        elif g is not None:
            items.append(MenuItem(f"{g.name} is for one player", None, enabled=False))
        items += [MenuItem("Join a game…", "join", hint=self.prefs.get("address", "")),
                  MenuItem(f"Your name: {self.prefs.get('name', 'Player')}", "name")]
        self.menu.set_items(items, keep=True)

    def _pick(self, it: MenuItem) -> None:
        if it.value == "host":
            g = self.game
            if g.min_players == g.max_players:
                self.app.replace(HostLobby(g, g.max_players, self.prefs.get("name", "Host")))
                return
            opts = [MenuItem(f"{n} players", n) for n in range(max(2, g.min_players), g.max_players + 1)]
            from .ui import _Picker

            def chosen(m: MenuItem) -> None:
                self.app.pop()
                self.app.replace(HostLobby(g, m.value, self.prefs.get("name", "Host")))
            self.app.push(_Picker(f"{g.name}: players at the table", opts, chosen))
        elif it.value == "join":
            def go(text: str) -> None:
                _set(self.prefs, "address", text.strip())
                self.app.replace(JoinScene(text, self.prefs.get("name", "Player")))
            ask_text(self.app, "Join a game", "The host's address (shown in their lobby)", go,
                     value=self.prefs.get("address", ""), validate=parse_address)
        elif it.value == "name":
            def named(text: str) -> None:
                _set(self.prefs, "name", clean_name(text))
                self._items()
            ask_text(self.app, "Your name", f"Up to {MAX_NAME} characters", named, value=self.prefs.get("name", ""))

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        s.recolor("dim")
        r = Rect(0, 0, s.width, s.height).centered(min(60, s.width - 2), len(self.menu.items) + 4)
        box = panel(s, r, "Play online", focus=True, footer="esc back")
        self.menu.draw(box.sub(1, 1, box.width - 2, box.height - 1))
        key_hints(s, s.height - 1, [("enter", "choose"), ("esc", "back")], 1)


def _prefs():
    from ..term import Settings, Store
    from ..term.store import data_dir
    try:
        return Settings(Store("hearthglyph", kind="cards-online", folder=data_dir("hearthglyph") / "cards"),
                        {"name": "Player", "address": ""})
    except HearthglyphException:
        return {"name": "Player", "address": ""}


def _set(prefs, key: str, value: str) -> None:
    try:
        prefs[key] = value
    except HearthglyphException:
        pass


__all__ = ["HostLobby", "HostTable", "JoinScene", "ClientTable", "OnlineMenu", "view_to_data", "view_from_data",
           "card_code", "card_from", "clean_name", "PROTO"]
