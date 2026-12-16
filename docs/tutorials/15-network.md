# 15. Background work and networking

**You'll build** a chat room for your local network: one person hosts, others join from their
own terminals. Along the way you'll see how hearthglyph runs slow work without freezing the
screen. The finished program is [`examples/t15_chat.py`](../../examples/t15_chat.py).

```sh
python examples/t15_chat.py host                  # shows the address to share
python examples/t15_chat.py join 192.168.1.20 Bo  # on another machine (or terminal)
```

The card games use the same pieces for online play. See [Playing card games online](#playing-card-games-online).

## The app's thread, and everything else

Your scenes, widgets and the screen belong to the app's thread. Anything that waits (a network
reply, a big file, a slow calculation) has to happen somewhere else, or the screen freezes. The
app gives you four ways, and in all of them results come back to the app's thread, where
changing scenes and widgets is safe:

```python
app.spawn(fetch(), on_done=self.show, on_error=self.oops)     # a coroutine, on a background asyncio loop
app.run_in_thread(load_file, path, on_done=self.loaded)       # an ordinary blocking function
app.call_later(2.0, self.hide_banner)                         # once, on the app's clock
self.timer = app.every(1.0, self.tick)                        # repeatedly; self.timer.cancel()
```

`spawn` and `run_in_thread` return a `Task` with `done`, `result()`, `error` and `cancel()`.
An error with no `on_error` is handled like any error in a scene: by default it stops the app
and shows you the traceback (see `App(on_error=...)`). From another thread of your own, use
`app.call_soon(fn)` to get back to the app's thread.

The background loop starts the first time you need it and stops when the app ends. Headless
apps stop it with `app.close()`.

## Messages over the network

`hearthglyph.term.net` sends dicts as JSON, one per line, over TCP. Hosting:

```python
self.server = listen(self.app, 7341, on_ready=self.ready, on_message=self.relay,
                     on_connect=..., on_close=self.gone)

def relay(self, conn, msg):
    if msg.get("t") == "say":
        self.server.broadcast({"t": "said", "who": conn.data["name"], "text": msg["text"]}, exclude=conn)
```

Joining:

```python
self.conn = connect(self.app, host, port, on_open=self.joined, on_message=self.heard,
                    on_close=lambda conn, why: self.set_status(f"disconnected: {why}"))
self.conn.send({"t": "hello", "name": "Bo"})
```

Every callback runs on the app's thread. `conn.data` is a dict for your own notes about a
connection, such as a name or a seat.

Things go wrong on networks, and none of it raises into your app:

| What happens | You get |
|---|---|
| nobody listening | `on_close(conn, "nobody is listening on … (connection refused)")` |
| no answer | `on_close(conn, "no answer from … (timed out)")` after `timeout=` seconds |
| a bad address | `on_close(conn, "can't find 'hots' (check the address)")` |
| the port is taken when hosting | `on_error(exc)` from `listen`; pass `port=0` to get any free port (then `server.port`) |
| broken JSON, a huge line, or a non-dict | that connection is closed, with the reason |

`parse_address("host:port")` turns what people type into `(host, port)`, and
`local_addresses()` lists this machine's addresses to show in a lobby.

**Trust.** Messages aren't encrypted, and anyone who can reach the port can connect. Use it on
networks you trust. Treat everything that arrives as untrusted: check types, clamp lengths,
and escape text before showing it in markup (`escape_markup`). The chat does all three.

## Playing card games online

Every multiplayer card game can be played over the network. In the card table, press **o**,
or:

```sh
hearthglyph hearts --host                 # the lobby shows: hearthglyph join 192.168.1.20
hearthglyph join 192.168.1.20             # on each other machine
hearthglyph watch 192.168.1.20            # to watch without a seat
```

The host starts when ready, and empty seats are played by the computer. During the game, `/`
chats. Watchers (up to eight) can arrive in the lobby or later; someone who tries to join a
game that's already started is offered a place to watch with `w`. At the end, everyone at the
table is asked **Rematch** or **Not yet**. The next game is dealt once everyone still there has
said yes, or when the host chooses **Deal now**; whoever leaves instead has their seat played
by the computer. The table keeps a tally ("Games won: Hosty 2, Alice 1").

How it stays fair: the host runs the game. Each player receives only what their seat may see:
face-down cards travel as backs, never as cards, so nobody can read another hand from the
traffic. Players send back which of their legal moves they chose, and the host checks it
against the moves allowed right now, with a version number so that a move made on an old
screen is ignored. If someone drops out, the computer plays their seat until they rejoin
under the same name. A watcher gets the game's `view()` for seat `-1`, a seat nobody sits in,
so every hand is face down for them too; a game's own `view()` only has to cope with a viewer
who has no hand.

This works for any game made with the card framework, including your own from
[tutorial 7](07-card-game.md), because it only uses the game's `view()` and `actions()`.

## Testing networked apps

Headless apps can talk to each other in one test process over the loopback address. Step them
in turns until something happens:

```python
host = App(make_scene("host", port=0, bind="127.0.0.1"), headless=(70, 14))
host.wait_until(lambda: host.scene.server.ready)
guest = App(make_scene("join", f"127.0.0.1:{host.scene.server.port}", "Bo"), headless=(70, 14))
# step both until "Bo joined" appears on the host's screen...
```

See `test_t15_chat` in [`tests/test_examples.py`](../../tests/test_examples.py), and
`tests/test_online.py` for a whole game of Hearts played by three apps.
