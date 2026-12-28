"""Background tasks, networking, and card games over a real (loopback) connection."""
import asyncio
import json
import socket

import pytest

from hearthglyph import errors as E
from hearthglyph.cards import REGISTRY
from hearthglyph.cards.card import Card
from hearthglyph.cards.online import (ClientTable, HostLobby, HostTable, JoinScene, card_code, card_from, clean_name,
                                      view_from_data, view_to_data)
from hearthglyph.term import App, Dialog, Scene
from hearthglyph.term.net import connect, listen, parse_address


class Blank(Scene):
    def draw(self, s):
        s.text(0, 0, "blank")


@pytest.fixture
def apps():
    made = []

    def make(scene=None, size=(100, 30), **kw):
        app = App(scene or Blank(), headless=size, **kw)
        app.step()
        made.append(app)
        return app
    yield make
    for a in made:
        a.close()


def pump(*apps, until, timeout=5.0):
    """Step every app until ``until()`` is true."""
    import time
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        for a in apps:
            a.step(dt=0.05)
        if until():
            return True
        time.sleep(0.005)
    return until()


# ----------------------------------------------------------------- tasks
def test_spawn_threads_and_timers(apps):
    app = apps()
    got = []

    async def slow():
        await asyncio.sleep(0.02)
        return "async"
    task = app.spawn(slow, on_done=got.append)
    app.run_in_thread(lambda x: x * 2, 21, on_done=got.append)
    app.call_later(0.2, lambda: got.append("later"))
    ticks = []
    timer = app.every(0.1, lambda: ticks.append(1))
    assert app.wait_until(lambda: len(got) == 3, 3)
    assert sorted(map(str, got)) == ["42", "async", "later"] and task.done and task.result() == "async"
    timer.cancel()
    n = len(ticks)
    app.step(dt=1.0, frames=3)
    assert len(ticks) == n and n >= 1
    with pytest.raises(E.HearthTypeError):
        app.spawn(lambda: 1)
    with pytest.raises(E.HearthValueError):
        app.every(0, lambda: None)


def test_background_errors_follow_the_policy(apps):
    app = apps()
    errs = []

    async def boom():
        raise ValueError("nope")
    app.spawn(boom(), on_error=errs.append)
    assert app.wait_until(lambda: errs, 3) and isinstance(errs[0], ValueError)
    app.spawn(boom())                                    # no on_error: the app's policy (raise)
    with pytest.raises(E.SceneError) as info:
        app.wait_until(lambda: False, 2)
    assert "task" in str(info.value)
    logged = apps(on_error="log")
    t = logged.spawn(boom())
    logged.wait_until(lambda: t.done, 3)
    assert logged.errors and isinstance(t.error, ValueError)
    with pytest.raises(ValueError):
        t.result()


def test_cancel_and_close(apps):
    app = apps()
    got = []

    async def forever():
        await asyncio.sleep(60)
    t = app.spawn(forever(), on_done=got.append)
    t.cancel()
    app.step()
    assert t.cancelled and t.done and not got
    app.close()
    assert app._background is None


# ------------------------------------------------------------------- net
def test_messages_both_ways_and_bad_input(apps):
    app = apps()
    seen, closed = [], []
    srv = listen(app, 0, "127.0.0.1", on_message=lambda c, m: (seen.append(m), c.send({"echo": m["n"]})),
                 on_close=lambda c, r: closed.append(r))
    assert app.wait_until(lambda: srv.ready, 3)
    replies = []
    c = connect(app, "127.0.0.1", srv.port, on_open=lambda c: [c.send({"n": i}) for i in range(5)],
                on_message=lambda c, m: replies.append(m["echo"]))
    assert app.wait_until(lambda: len(replies) == 5, 3) and replies == [0, 1, 2, 3, 4]
    with pytest.raises(E.HearthTypeError):
        c.send({"bad": {1, 2}})
    with pytest.raises(E.HearthTypeError):
        c.send(["not", "a", "dict"])
    # a raw socket that speaks nonsense is hung up on, with a reason
    raw = socket.create_connection(("127.0.0.1", srv.port))
    raw.sendall(b"this is not json\n")
    assert app.wait_until(lambda: any("isn't a message" in r for r in closed), 3)
    raw.close()
    big = socket.create_connection(("127.0.0.1", srv.port))
    big.sendall(b'{"x":"' + b"a" * (300 * 1024) + b'"}\n')
    assert app.wait_until(lambda: any("too big" in r for r in closed), 3)
    big.close()
    srv.close()


def test_connect_failures_are_explained(apps):
    app = apps()
    reasons = []
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    connect(app, "127.0.0.1", free, on_close=lambda c, r: reasons.append(r))
    assert app.wait_until(lambda: reasons, 5) and "refused" in reasons[0]
    with pytest.raises(E.HearthValueError):
        connect(app, "127.0.0.1", 0)


def test_parse_address():
    assert parse_address("10.0.0.5") == ("10.0.0.5", 7341)
    assert parse_address(" host:9000 ") == ("host", 9000)
    assert parse_address("[::1]:8000") == ("::1", 8000)
    for bad in ("", "host:abc", "host:70000", ":80"):
        with pytest.raises(E.HearthValueError):
            parse_address(bad)


# --------------------------------------------------------- serialisation
def test_hidden_cards_never_leave_the_host():
    game = REGISTRY["hearts"]
    st = game.new_game(game.make_players("You", 3), seed=4)
    data = view_to_data(game.view(st, 0))
    text = json.dumps(data, ensure_ascii=False)
    my_hand = {card_code(c) for c in st.hand(0)}
    their_hand = {card_code(c) for c in st.hand(1)} - my_hand
    assert all(code in text for code in my_hand)
    assert not any(f'"{code}"' in text for code in their_hand)
    back = view_from_data(data)
    assert [z.name for z in back.zones] == [z.name for z in game.view(st, 0).zones]
    assert card_from(card_code(Card.make_joker("red"))).joker == "red"
    assert clean_name("  K\u001bindle[bold]!!  ") == "Kindlebold" and clean_name("") == "Player"


# ------------------------------------------------------- a whole game
def _join(apps, port, name):
    app = apps()
    app.push(JoinScene(f"127.0.0.1:{port}", name))
    return app


def test_a_handover_gets_messages_already_on_their_way(apps):
    """A scene that takes over a connection also gets what arrived before it did (the join screen
    hands its connection to the table, and the host sends two updates back to back)."""
    app = apps()
    got = {"first": [], "second": []}
    srv = listen(app, 0, "127.0.0.1", on_connect=lambda c: [c.send({"n": i}) for i in range(4)])
    assert pump(app, until=lambda: srv.ready)

    def first(conn, msg):
        got["first"].append(msg["n"])
        conn.on_message = lambda c, m: got["second"].append(m["n"])
    conn = connect(app, "127.0.0.1", srv.port, on_message=first)
    import time
    deadline = time.monotonic() + 5
    while conn.open is False and time.monotonic() < deadline:
        time.sleep(0.01)                                 # don't step: let all four arrive first
    time.sleep(0.2)
    assert pump(app, until=lambda: len(got["first"]) + len(got["second"]) == 4)
    assert got == {"first": [0], "second": [1, 2, 3]}


def test_hosting_joining_playing_and_dropping_out(apps):
    host = apps()
    lobby = HostLobby(REGISTRY["hearts"], 4, "Hosty", port=0, host="127.0.0.1", seed=9)
    host.push(lobby)
    assert pump(host, until=lambda: lobby.server and lobby.server.ready)
    port = lobby.server.port
    a = _join(apps, port, "Alice")
    assert pump(host, a, until=lambda: len(lobby.joined) == 1)   # seated first, so she's seat 1
    b = _join(apps, port, "Alice")                       # same name: renamed, not refused
    assert pump(host, a, b, until=lambda: len(lobby.joined) == 2)
    assert [s["name"] for s in lobby.seats[:3]] == ["Hosty", "Alice", "Alice2"]
    assert pump(host, a, b, until=lambda: "Alice2" in a.snapshot())   # lobby updates reach everyone
    late = [None]

    lobby.start()
    table = host.scene
    assert isinstance(table, HostTable)
    assert pump(host, a, b, until=lambda: isinstance(a.scene, ClientTable) and isinstance(b.scene, ClientTable))
    ca, cb = a.scene, b.scene
    for app in (a, b):                                    # one table each, however the updates arrived
        assert sum(isinstance(sc, ClientTable) for sc in app.stack) == 1
    assert "Hearts" in a.snapshot()
    # play until it's a remote seat's turn, then make that seat's move from its own app
    moved = 0
    for _ in range(200):
        pump(host, a, b, until=lambda: True, timeout=0.05)
        st = table.state
        if st.over:
            break
        game = table.game
        if st.turn == table.viewer and table.human_turn:
            game.play(st, game.ai(st))                   # the host's own moves, chosen by the AI
            table._refresh()
        elif st.turn in (1, 2):
            client = ca if st.turn == 1 else cb
            assert pump(host, a, b, until=lambda: client.human_turn, timeout=5), \
                f"seat {st.turn} never heard it was its turn"   # (fail now, not after 200 tries)
            want = game.actions(st).index(game.ai(st))   # a sensible move, made from the client
            before = (st.turn, len(st.log), version := table.version)
            client.menu.index = want
            client.menu.select()
            assert pump(host, a, b, until=lambda: table.version != version, timeout=5), before
            moved += 1
        if moved >= 6:
            break
    assert moved >= 6
    # a client can't move out of turn or replay an old version
    seat_b = 2
    if table.state.turn != seat_b:
        before = len(table.state.log)
        cb.conn.send({"t": "act", "v": 1, "i": 0})
        pump(host, a, b, until=lambda: False, timeout=0.3)
        assert len(table.state.log) == before
    # chat
    cb.conn.send({"t": "chat", "text": "hello [bold]all[/]"})
    assert pump(host, a, b, until=lambda: "hello" in a.snapshot())
    # Alice drops out: the computer takes her seat; she rejoins and gets it back
    ca.conn.close("network trouble")
    assert pump(host, a, b, until=lambda: table.seats[1].get("dropped"))
    a.pop()
    again = JoinScene(f"127.0.0.1:{port}", "Alice")
    a.push(again)
    assert pump(host, a, b, until=lambda: isinstance(a.scene, ClientTable), timeout=5)
    assert table.seats[1]["conn"] is not None and not table.seats[1].get("dropped")
    stranger = _join(apps, port, "Mallory")
    assert pump(host, stranger, until=lambda: "already started" in stranger.snapshot())
    # the host leaving tells everyone
    host.pop()
    assert pump(host, a, b, until=lambda: "closed the table" in b.snapshot() or "Disconnected" in b.snapshot())
    del late


def test_join_problems_show_in_the_join_screen(apps):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    app = _join(apps, free, "Bob")
    assert pump(app, until=lambda: "refused" in app.snapshot())
    host = apps()
    lobby = HostLobby(REGISTRY["spades"], 4, "H", port=0, host="127.0.0.1")
    host.push(lobby)
    assert pump(host, until=lambda: lobby.server and lobby.server.ready)
    joiners = [_join(apps, lobby.server.port, f"P{i}") for i in range(4)]
    assert pump(host, *joiners, until=lambda: any("full" in j.snapshot() for j in joiners))
    lobby.cancel()
    assert pump(host, *joiners, until=lambda: any("cancelled" in j.snapshot() for j in joiners))
    pump(host, *joiners, until=lambda: False, timeout=0.3)               # the hang-up that follows
    assert any("cancelled" in j.snapshot() for j in joiners)          # doesn't hide the reason


def test_cli_targets_for_online_play():
    from hearthglyph.__main__ import build_parser
    args = build_parser().parse_args(["hearts", "--host", "--players", "3", "--port", "0", "--name", "Me"])
    assert args.host and args.players == 3


def test_games_ask_every_person_and_keep_secrets():
    from hearthglyph.cards.game import Player
    game = REGISTRY["hearts"]
    st = game.new_game([Player("A", True), Player("B", True), Player("C"), Player("D")], seed=2)
    assert st.phase == "pass" and st.turn == 0
    while st.turn == 0 and st.phase == "pass":
        game.play(st, game.ai(st))
    assert st.phase == "pass" and st.turn == 1             # B is asked too, not chosen for
    while st.phase == "pass":
        game.play(st, game.ai(st))
    assert not any("received" in line for line in st.log)  # nothing secret in the public log
    assert {who for who, line in st.private if "received" in line} == {0, 1}
    eights = REGISTRY["crazy_eights"]
    st = eights.new_game([Player("A", True), Player("B", True)], seed=5)
    for _ in range(60):
        if st.over:
            break
        acts = eights.actions(st)
        draw = next((a for a in acts if "Draw" in a.label), None)
        eights.play(st, draw or eights.ai(st))
    drew = [line for line in st.log if "draw" in line.lower()]
    assert drew and not any(c in line for line in drew for c in ("♠", "♥", "♦", "♣") if "drew" in line)
    assert any("You drew" in line for _, line in st.private)


def test_finding_this_machines_address_never_waits_on_name_lookups(monkeypatch):
    import hearthglyph.term.net as net

    def slow(*a, **k):
        raise AssertionError("looked up a name: this can stall for seconds on macOS")
    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostname"):
        monkeypatch.setattr(net.socket, name, slow)
    monkeypatch.setattr(net, "_ADDR_CACHE", (0.0, []))
    addrs = net.local_addresses()
    assert addrs[-1] == "127.0.0.1"
    assert net.local_addresses() == addrs                  # cached


@pytest.mark.parametrize("key, seats", [("cribbage", 2), ("gin_rummy", 2), ("euchre", 4)])
def test_new_games_play_online(apps, key, seats):
    host = apps()
    lobby = HostLobby(REGISTRY[key], seats, "Hosty", port=0, host="127.0.0.1", seed=3)
    host.push(lobby)
    assert pump(host, until=lambda: lobby.server and lobby.server.ready)
    guest = _join(apps, lobby.server.port, "Guest")
    assert pump(host, guest, until=lambda: len(lobby.joined) == 1)
    lobby.start()
    table = host.scene
    assert pump(host, guest, until=lambda: isinstance(guest.scene, ClientTable))
    client, game = guest.scene, table.game
    moved = 0
    for _ in range(300):
        st = table.state
        if st.over or moved >= 8:
            break
        if table.human_turn:
            game.play(st, game.ai(st))
            table._refresh()
        elif st.turn == 1 and pump(host, guest, until=lambda: client.human_turn, timeout=2):
            want = game.actions(st).index(game.ai(st))
            version = table.version
            client.menu.index = want
            client.menu.select()
            assert pump(host, guest, until=lambda: table.version != version, timeout=2)
            moved += 1
        else:
            pump(host, guest, until=lambda: False, timeout=0.05)
    assert moved >= 8 or table.state.over
    shown = json_of(client)
    hand_host = {str(x) for x in table.state.hand(0).cards}
    assert not any(code in shown for code in hand_host - {str(x) for x in table.state.hand(1).cards}
                   if table.state.phase not in ("hand_over",) and not table.state.over)


def json_of(client):
    return json.dumps(client.data.get("view", {}), ensure_ascii=False)


# ------------------------------------------------------------ watching and rematches
def _table_of(apps, key="crazy_eights", seats=2, seed=5):
    host = apps()
    lobby = HostLobby(REGISTRY[key], seats, "Hosty", port=0, host="127.0.0.1", seed=seed)
    host.push(lobby)
    assert pump(host, until=lambda: lobby.server and lobby.server.ready)
    return host, lobby


def _play_out(table, *apps_, clients=(), limit=3000):
    """Play the game to the end: the host's own moves and each client's, all chosen by the AI."""
    game = table.game
    for _ in range(limit):
        st = table.state
        if st.over:
            return True
        if table.human_turn:
            game.play(st, game.ai(st))
            table._refresh()
            continue
        client = next((c for i, c in clients if i == st.turn and table._remote(i)), None)
        if client is not None:
            assert client.data.get("seat") == st.turn, "that client sits somewhere else"
            assert pump(*apps_, until=lambda: client.human_turn, timeout=5), f"seat {st.turn} never heard"
            want = game.actions(st).index(game.ai(st))
            version = table.version
            client.menu.index = want
            client.menu.select()
            pump(*apps_, until=lambda: table.version != version, timeout=2)
        else:
            pump(*apps_, until=lambda: False, timeout=0.02)
    return table.state.over


def test_watching_from_the_lobby_and_after_the_start(apps):
    from hearthglyph.cards.online import WATCHER
    host, lobby = _table_of(apps, "hearts", 4, seed=9)
    port = lobby.server.port
    a = _join(apps, port, "Alice")
    w = apps()
    w.push(JoinScene(f"127.0.0.1:{port}", "Wanda", watch=True))
    assert pump(host, a, w, until=lambda: len(lobby.joined) == 1 and len(lobby.watchers) == 1)
    assert pump(host, a, w, until=lambda: "Watching: Wanda" in a.snapshot() and "Watching: Wanda" in host.snapshot())
    assert pump(host, a, w, until=lambda: "Watching Hearts" in w.snapshot())
    lobby.start()
    table = host.scene
    assert pump(host, a, w, until=lambda: isinstance(w.scene, ClientTable) and isinstance(a.scene, ClientTable))
    watcher = w.scene
    assert watcher.watching and not watcher.human_turn
    assert [x["name"] for x in table.watchers] == ["Wanda"]
    assert pump(host, a, w, until=lambda: "Watching ·" in w.snapshot() or "Watching" in w.snapshot())

    # nobody's hand is face up for a watcher: only what the whole table can see
    def hands_hidden():
        shown = {c for z in watcher._view.zones for c, up in z.cards if up and c is not None}
        secret = {c for p in table.state.piles.values() if p.private and p.owner is not None for c in p.cards}
        return not (shown & secret)
    assert hands_hidden()
    assert json.loads(json.dumps(table._state_for(-1, {"name": "x"})))["actions"] == []
    assert table._state_for(-1, {"name": "x"})["seat"] is None
    for _ in range(12):                                     # a few moves later, still hidden
        st = table.state
        if table.human_turn:
            table.game.play(st, table.game.ai(st))
            table._refresh()
        pump(host, a, w, until=lambda: False, timeout=0.05)
    assert hands_hidden()
    # a watcher can't make a move, but can chat
    watcher.conn.send({"t": "act", "v": table.version, "i": 0})
    before = len(table.state.log)
    pump(host, a, w, until=lambda: False, timeout=0.2)
    assert len(table.state.log) == before or table.state.turn != WATCHER
    watcher.conn.send({"t": "chat", "text": "go Alice"})
    assert pump(host, a, w, until=lambda: "Wanda (watching):" in a.snapshot() + "".join(table.log.lines))

    # someone arriving late is offered a place to watch instead
    late = _join(apps, port, "Larry")
    assert pump(host, late, until=lambda: "press w" in late.snapshot())
    late.feed("w")
    assert pump(host, late, until=lambda: isinstance(late.scene, ClientTable))
    assert late.scene.watching and len(table.watchers) == 2
    # watchers leave without asking, and the host forgets them
    late.feed("escape")
    assert pump(host, late, until=lambda: len(table.watchers) == 1)


def test_room_to_watch_is_limited(apps, monkeypatch):
    from hearthglyph.cards import online
    monkeypatch.setattr(online, "MAX_WATCHERS", 1)
    host, lobby = _table_of(apps)
    port = lobby.server.port
    one, two = apps(), apps()
    one.push(JoinScene(f"127.0.0.1:{port}", "One", watch=True))
    assert pump(host, one, until=lambda: len(lobby.watchers) == 1)
    two.push(JoinScene(f"127.0.0.1:{port}", "Two", watch=True))
    assert pump(host, two, until=lambda: "too many people are watching" in two.snapshot())


def test_old_versions_are_told_to_update(apps):
    host, lobby = _table_of(apps)
    app = apps()
    got = []
    conn = connect(app, "127.0.0.1", lobby.server.port, on_message=lambda c, m: got.append(m),
                   on_open=lambda c: c.send({"t": "hello", "name": "Old", "proto": 1}))
    assert pump(host, app, until=lambda: got)
    assert got[0]["t"] == "error" and "versions" in got[0]["msg"]
    conn.close("done")


def test_rematches_need_everyone_and_keep_a_tally(apps):
    host, lobby = _table_of(apps, "crazy_eights", 3, seed=5)
    port = lobby.server.port
    g = _join(apps, port, "Guest")
    w = apps()
    w.push(JoinScene(f"127.0.0.1:{port}", "Wanda", watch=True))
    assert pump(host, g, w, until=lambda: len(lobby.joined) == 1 and len(lobby.watchers) == 1)
    lobby.start()
    table = host.scene
    assert pump(host, g, w, until=lambda: isinstance(g.scene, ClientTable) and isinstance(w.scene, ClientTable))
    client, watcher = g.scene, w.scene
    assert _play_out(table, host, g, w, clients=[(1, client)])
    assert pump(host, g, w, until=lambda: client.is_over and watcher.is_over)
    first_winners = [table.seats[i]["name"] for i in table.state.winners]

    # everyone is asked: the host by a dialog, the guest by a dialog and the menu
    assert "Rematch" in host.snapshot() and "Rematch" in g.snapshot()
    assert "Games won:" in host.snapshot()
    labels = [it.label for it in client.menu.items]
    assert labels[:2] == ["Rematch", "Leave the table"] and "Waiting for Hosty, Guest" in labels[-1]
    assert "Rematch" not in [it.label for it in watcher.menu.items]

    # the host says yes: still waiting for the guest
    host.feed("enter")                                      # "Rematch" in the host's dialog
    assert pump(host, g, w, until=lambda: table.ready == {0})
    assert table.state.over
    assert pump(host, g, w, until=lambda: "Waiting for Guest" in client.menu.items[-1].label)
    assert "Hosty wants a rematch" in "".join(table.log.lines)

    # the guest says yes from the dialog: the next game is dealt for everyone
    g.feed("enter")
    assert pump(host, g, w, until=lambda: not table.state.over and table.games == 2)
    assert pump(host, g, w, until=lambda: not client.is_over and not watcher.is_over)
    assert all(not isinstance(sc, Dialog) for app in (host, g, w) for sc in app.stack)
    assert table.seed == 6                                   # a new deal, not the same one again
    assert sum(table.series.values()) == 1 and table.series[first_winners[0]] == 1
    assert "Game 2." in "".join(client.log.lines) and "Games won:" in client.data["series"]
    assert watcher.watching and watcher.data["game_no"] == 2


def test_leaving_at_the_end_and_dealing_without_everyone(apps):
    host, lobby = _table_of(apps, "crazy_eights", 3, seed=2)
    port = lobby.server.port
    g1 = _join(apps, port, "One")
    assert pump(host, g1, until=lambda: len(lobby.joined) == 1)       # seated first, so One is seat 1
    g2 = _join(apps, port, "Two")
    assert pump(host, g1, g2, until=lambda: len(lobby.joined) == 2)
    lobby.start()
    table = host.scene
    assert pump(host, g1, g2, until=lambda: isinstance(g1.scene, ClientTable) and isinstance(g2.scene, ClientTable))
    c1, c2 = g1.scene, g2.scene
    assert _play_out(table, host, g1, g2, clients=[(1, c1), (2, c2)])
    assert pump(host, g1, g2, until=lambda: c1.is_over and c2.is_over)
    for app in (host, g1, g2):
        app.feed("escape")                                  # "Not yet": close the dialogs
    pump(host, g1, g2, until=lambda: False, timeout=0.2)

    # One says yes from the menu; Two leaves: then only the host is missing
    c1.menu.index = 0
    c1.menu.select()
    assert pump(host, g1, g2, until=lambda: 1 in table.ready)
    c2.menu.index = 1
    c2.menu.select()                                        # "Leave the table"
    assert pump(host, g1, g2, until=lambda: table.seats[2].get("dropped"))
    assert table.waiting() == [0] and table.state.over
    # the host deals anyway: the computer plays Two's seat
    item = next(it for it in table.menu.items if it.value == "deal")
    table._choose(item)
    assert not table.state.over and table.games == 2
    assert pump(host, g1, until=lambda: not c1.is_over)


def test_cli_watch_target():
    from hearthglyph.__main__ import build_parser, TARGETS
    assert "watch" in TARGETS
    assert build_parser().parse_args(["watch", "10.0.0.2"]).what == "watch"
