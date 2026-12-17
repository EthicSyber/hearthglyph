"""Render the animated GIFs in docs/images/: real frames from the real code, played back.

    pip install 'hearthglyph[gif]'      # Pillow and fontTools
    python scripts/make_gifs.py              # all of them
    python scripts/make_gifs.py motion chase # just these

Each clip drives a scene headlessly, steps time at a fixed rate and paints every frame with
hearthglyph.term.gif (the same painter ``app.record("x.gif")`` uses). Randomness is seeded, so
a GIF only changes when the code does. For one-off recordings, the command line is simpler:
``hearthglyph showcase --record x.gif --headless 100x30 --keys "ctrl+p type:reader enter wait:2"``.
"""
from __future__ import annotations

import importlib.util
import os
import random
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
os.environ["HEARTHGLYPH_DATA_DIR"] = tempfile.mkdtemp(prefix="hearthglyph-shots-")   # never touch real saves
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "images"

from hearthglyph.term import App, Scene  # noqa: E402
from hearthglyph.term.gif import Painter, save_gif  # noqa: E402

Step = "str | tuple[str, float]"


def record(name: str, scene: Scene | Callable[[App], None], size: tuple[int, int], script: list,
           title: str, fps: float = 15.0, seed: int = 7, setup: Callable[[App], None] | None = None) -> Path:
    """Run ``script`` and save every frame.

    Script items: ``("wait", seconds)`` records that long; a key spec presses a key and records
    one frame; ``("call", fn)`` runs ``fn(app)`` without recording.
    """
    random.seed(seed)
    app = App(scene, headless=size)
    if setup:
        setup(app)
    painter = Painter(*size, title)
    dt = 1.0 / fps
    frames: list = []

    def shoot(n: int) -> None:
        for _ in range(n):
            app.step(dt=dt)
            frames.append(painter.paint(app.screen.front))

    app.step(dt=dt)
    for item in script:
        if isinstance(item, tuple) and item[0] == "wait":
            shoot(max(1, round(item[1] * fps)))
        elif isinstance(item, tuple) and item[0] == "call":
            item[1](app)
        else:
            app.feed(item)
            shoot(1)
    path = OUT / f"{name}.gif"
    save(frames, path, fps)
    kb = path.stat().st_size // 1024
    print(f"docs/images/{name}.gif  {len(frames)} frames, {kb} KiB")
    return path


def save(frames: list, path: Path, fps: float) -> None:
    """Save the frames as a looping GIF (one shared palette, so colours don't shimmer)."""
    save_gif(frames, path, 1.0 / fps)


# ============================================================================= clips
def example(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "examples" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def clip_title() -> None:
    from hearthglyph.games.title import TitleScene
    record("title", TitleScene(), (84, 26), [("wait", 4.0)], "hearthglyph", seed=3)


def clip_motion() -> None:
    record("motion", example("t11_motion").make_scene(), (66, 21),
           [("wait", 2.0), "down", "down", ("wait", 1.6), "down", ("wait", 1.4), "b", ("wait", 1.2)],
           "python examples/t11_motion.py")


def clip_showcase() -> None:
    from hearthglyph.games.showcase import ShowcaseScene
    record("showcase-motion", ShowcaseScene(), (100, 24), ["alt+7", ("wait", 3.5)], "hearthglyph showcase")


def clip_palette() -> None:
    from hearthglyph.games.showcase import ShowcaseScene
    script = [("wait", 0.6), "ctrl+p", ("wait", 0.5)]
    for ch in "reader":
        script += [ch, ("wait", 0.12)]
    script += [("wait", 0.5), "enter", ("wait", 1.2), "ctrl+p", ("wait", 0.4)]
    for ch in "frost":
        script += [ch, ("wait", 0.12)]
    script += [("wait", 0.4), "enter", ("wait", 1.5)]
    record("palette", ShowcaseScene(), (110, 30), script, "hearthglyph showcase", fps=12)


def clip_mapedit() -> None:
    from hearthglyph.realm import maps
    from hearthglyph.realm.editor import MapEditor
    tmp = Path(tempfile.mkdtemp()) / "vault.json"
    tmp.write_text(maps.builtin_path("vault").read_text("utf-8"), "utf-8")
    script: list = [("wait", 0.8)]
    for k in ["down"] * 8 + ["right"] * 6:
        script += [k, ("wait", 0.04)]
    script += ["b", ("wait", 0.3)] + [ch for ch in "lava"] + [("wait", 0.4), "enter", ("wait", 0.3), "r"]
    for k in ["right"] * 4 + ["down"] * 2:
        script += [k, ("wait", 0.06)]
    script += ["space", ("wait", 0.6), "tab", ("wait", 0.3)]
    for k in ["left"] * 5:
        script += [k, ("wait", 0.05)]
    script += ["c", ("wait", 0.3)]
    script += [ch for ch in "flame"] + [("wait", 0.4), "enter", ("wait", 0.6), "ctrl+z", ("wait", 0.5),
                                         "ctrl+y", ("wait", 0.5), "f5", ("wait", 1.0)]
    for k in ["right", "right", "down", "down", "right", "right"]:
        script += [k, ("wait", 0.25)]
    script += [("wait", 0.8)]
    record("mapedit", MapEditor(tmp), (100, 26), script, "hearthglyph mapedit", fps=12)


def clip_adventure() -> None:
    from hearthglyph.realm.adventure import write_sample
    from hearthglyph.realm.adveditor import AdventureEditor
    folder = Path(tempfile.mkdtemp()) / "lamp-quest"
    write_sample(folder)
    script: list = [("wait", 1.0)]
    for k in ["right"] * 20 + ["up"] * 5:                   # over the cave: its exit to the cellar
        script += [k, ("wait", 0.03)]
    script += [("wait", 0.8), "]", ("wait", 1.2), "[", ("wait", 0.8)]
    script += ["right", ("wait", 0.3)]                      # back at the start (switching areas goes there): one step over
    script += ["tab", ("wait", 0.4), "o", ("wait", 0.9), "enter", ("wait", 0.7)]
    script += typed("cellar") + [("wait", 0.4), "enter", ("wait", 0.8), "enter", ("wait", 1.2)]
    script += ["ctrl+s", ("wait", 1.0), "f6", ("wait", 1.6), "enter", ("wait", 0.6)]
    record("adventure", AdventureEditor(folder), (104, 26), script, "hearthglyph mapedit lamp-quest", fps=12)


def clip_spriteedit() -> None:
    from hearthglyph.realm.spriteedit import SpriteEditor, blank_sprite
    data = blank_sprite(8, 11, key="lantern")
    data["palette"] = {"k": "#2a1c14", "Y": "#b8862a", "y": "#ffd24a", "F": "#fff0b0", "f": "#ffcf5a",
                       "O": "#ff8c42"}
    data["glow"] = "FfO"
    order = [".", "k", "Y", "y", "F", "f", "O"]
    at, brush = [0, 0], ["k"]
    script: list = [("wait", 0.8)]

    def go(x, y):
        dx, dy = x - at[0], y - at[1]
        for k in ["right"] * max(dx, 0) + ["left"] * max(-dx, 0) + ["down"] * max(dy, 0) + ["up"] * max(-dy, 0):
            script.extend([k, ("wait", 0.03)])
        at[:] = [x, y]

    def colour(c):
        i, j = order.index(brush[0]), order.index(c)
        script.extend([("." if j > i else ","), ("wait", 0.08)] * abs(j - i))
        brush[0] = c

    def rect(c, x0, y0, x1, y1):
        colour(c)
        go(x0, y0)
        script.extend(["r", ("wait", 0.05)])
        go(x1, y1)
        script.extend(["space", ("wait", 0.25)])

    def dot(c, x, y):
        colour(c)
        go(x, y)
        script.extend(["space", ("wait", 0.08)])

    script.extend(["m", ("wait", 0.5)])                     # mirror painting: the lantern is symmetric
    rect("k", 1, 2, 3, 9)                                   # half the body; the mirror paints the rest
    rect("Y", 2, 2, 3, 2)                                   # brass top and base
    rect("Y", 2, 9, 3, 9)
    rect(".", 2, 4, 3, 8)                                   # clear glass
    for x, y in ((3, 0), (2, 1)):                           # the handle
        dot("k", x, y)
    rect("k", 2, 10, 3, 10)
    script.extend(["m", "m", "m", ("wait", 0.4)])           # mirror off: the flame leans
    rect("f", 3, 6, 4, 8)                                   # the flame
    dot("O", 3, 8)
    dot("F", 3, 5)
    dot("F", 4, 6)
    go(2, 2)                                                # shade the brass: tones, then light on the left
    script.extend(["i", ("wait", 0.3), "t", ("wait", 0.8), "+", ("wait", 0.3)])
    go(2, 9)
    script.extend(["+", ("wait", 0.3)])
    go(5, 2)
    script.extend(["-", ("wait", 0.3)])
    go(5, 9)
    script.extend(["-", ("wait", 0.6)])
    script.extend([("wait", 0.4), "d", "u", ("wait", 0.4)])  # a second frame over a ghost of the first
    brush[0] = "Y"
    order[:] = [".", "k", "a", "Y", "b", "y", "F", "f", "O"]   # tones added a shadow (a) and a light (b)
    dot(".", 3, 5)
    dot("F", 4, 5)
    dot("f", 3, 6)
    dot("O", 4, 8)
    script.extend([("wait", 0.8), "u", ("wait", 0.4), "o", ("wait", 1.0), "g", ("wait", 1.2), "g", ("wait", 1.2)])
    record("spriteedit", SpriteEditor(data=data), (80, 20), script, "hearthglyph spriteedit", fps=12)


def clip_chase() -> None:
    from hearthglyph.games.chase import ChaseMenu, ChaseScores
    board = ChaseScores()                          # (the data folder is a temporary one)
    for turns in (23, 27, 31):
        board.won("normal", turns)
    keys = ["left", ("wait", 0.4), "left", ("wait", 0.4), "up", ("wait", 0.4), "up", ("wait", 0.4),
            "left", ("wait", 0.4), "down", ("wait", 0.6)]
    menu = [("wait", 1.0), "right", ("wait", 0.7), "left", ("wait", 0.9), "enter"]
    record("chase", ChaseMenu(board, None, seed=4), (80, 26),
           menu + [("wait", 7.2), "enter", ("wait", 0.6)] + keys, "hearthglyph chase", fps=12)


def pick_good_move(app: App) -> None:
    """Point the table's menu at the move the computer would make for you (then press enter)."""
    table = app.scene
    best = table.game.ai(table.state)
    for i, item in enumerate(table.menu.items):
        if item.value == best:
            table.menu.index = i
            return


def good_moves(n: int, pause: float) -> list:
    out: list = []
    for _ in range(n):
        out += [("call", pick_good_move), ("wait", pause / 2), "enter", ("wait", pause / 2)]
    return out


def clip_cards() -> None:
    from hearthglyph.cards import REGISTRY
    from hearthglyph.cards.ui import CardsLauncher, TableScene
    keys = list(REGISTRY)
    browse = []
    for _ in range(keys.index("hearts")):
        browse += ["down", ("wait", 0.25)]

    def seat(app: App) -> None:                    # the same deal every time
        app.replace(TableScene(REGISTRY["hearts"], seed=12))

    play = good_moves(9, 1.0)
    record("cards", CardsLauncher(), (104, 32),
           [("wait", 0.8)] + browse + [("wait", 1.2), "enter", ("call", seat), ("wait", 1.0)] + play + [("wait", 1.0)],
           "hearthglyph cards", fps=10)


def clip_klondike() -> None:
    from hearthglyph.cards import REGISTRY
    from hearthglyph.cards.ui import TableScene
    play = good_moves(12, 0.8)
    record("klondike", TableScene(REGISTRY["klondike"], seed=3), (104, 32), [("wait", 1.0)] + play + [("wait", 1.0)],
           "hearthglyph klondike", fps=10)


def clip_shop() -> None:
    from hearthglyph.realm.geometry import Vec
    from hearthglyph.realm.ui import Adventure, DialogueScene, ExploreScene
    adv = Adventure(3)
    adv.party.money = 540
    adv.area_key = "ow:1,2"
    orla = next(e for e in adv.area.entities if e.name == "Orla")
    adv.pos = next(orla.pos + Vec(dx, 0) for dx in (-1, 1, -2, 2) if adv.area.map.walkable(*(orla.pos + Vec(dx, 0))))
    ex = ExploreScene(adv)

    def talk(app: App) -> None:
        app.push(DialogueScene(ex, orla))

    record("realm-shop", ex, (100, 30),
           [("wait", 0.8), ("call", talk), ("wait", 1.6), "t", ("wait", 1.4),
            "down", ("wait", 0.4), "down", ("wait", 0.4), "down", ("wait", 1.2), "enter", ("wait", 1.4),
            "enter", ("wait", 1.4), "tab", ("wait", 1.4), "escape", ("wait", 1.0)],
           "hearthglyph realm", fps=10)


def clip_realm() -> None:
    from hearthglyph.realm.ui import Adventure, ExploreScene
    walk = []
    for k in ["left", "left", "left", "up", "up", "up", "up", "right", "right"]:
        walk += [k, ("wait", 0.25)]
    record("realm-walk", ExploreScene(Adventure(7)), (84, 26), [("wait", 0.6)] + walk + [("wait", 0.8)],
           "hearthglyph realm", fps=12)


def clip_zoom() -> None:
    from hearthglyph.realm.ui import Adventure, ExploreScene
    prefs = {"pixel_map": True, "autosave": False, "map_zoom": 4}
    steps: list = [("wait", 0.8)]
    for k in ["left", "left", "up"]:
        steps += [k, ("wait", 0.3)]
    steps += [("wait", 0.4), "+", ("wait", 1.0), "+", ("wait", 1.2)]
    for k in ["up", "up", "right", "right"]:
        steps += [k, ("wait", 0.35)]
    steps += [("wait", 0.8), "-", ("wait", 0.9), "-", ("wait", 1.0)]
    record("realm-zoom", ExploreScene(Adventure(7), prefs=prefs), (110, 36), steps, "hearthglyph realm", fps=12)


def clip_light() -> None:
    """Through the Ember Mine: the waystation's braziers, a dark gallery, the lava's glow."""
    from hearthglyph.realm.geometry import Vec
    from hearthglyph.realm.ui import Adventure, ExploreScene
    adv = Adventure(7)
    adv.area_key, adv.pos = "mine", Vec(8, 3)
    adv.party.add("lantern")                      # a wider circle of light, so there's more to see
    prefs = {"pixel_map": True, "autosave": False, "map_zoom": 6}
    steps: list = [("wait", 1.2)]
    for k in ["right"] * 9 + ["down"] * 2:
        steps += [k, ("wait", 0.25)]
    steps += [("wait", 1.0)]

    def setup(app: App) -> None:
        app.scene.monsters_move = False
        for e in list(app.scene.adv.area.entities):
            if e.hostile:
                app.scene.adv.area.entities.remove(e)      # a quiet walk, no fights
    record("realm-light", ExploreScene(adv, prefs=prefs), (90, 28), steps, "hearthglyph realm", fps=8, setup=setup)


def clip_fx() -> None:
    """The effects playground: lightning, a laser, an explosion, fire, then a dramatic entrance."""
    from hearthglyph.bench.fx_ui import ITEMS, FXScene
    names = [i.name for i in ITEMS]

    def pick(name: str) -> list:
        return [("call", lambda app, n=name: setattr(app.scene, "index", names.index(n))), "enter"]
    steps: list = [("wait", 0.4)]
    steps += pick("Lightning") + [("wait", 1.0)]
    steps += pick("Laser") + [("wait", 1.5)]
    steps += pick("Explosion") + [("wait", 1.4), "x"]
    steps += pick("Fire") + pick("Embers") + [("wait", 1.6), "x"]
    steps += pick("Dramatic entrance") + [("wait", 3.4)]
    record("fx", FXScene(), (100, 30), steps, "hearthglyph fx", fps=12)


def clip_battle() -> None:
    """The Foreman makes his entrance, then a power strike, a fireball, a lightning storm and a heal."""
    from hearthglyph.realm.battle import Command
    from hearthglyph.realm.bestiary import spawn_group
    from hearthglyph.realm.geometry import Vec
    from hearthglyph.realm.ui import Adventure, BattleScene, ExploreScene
    from hearthglyph.realm.world import Entity

    def setup(app: App) -> None:
        app.step()
        adv = app.scene.adv
        for h in adv.party.members:
            h.mp = h.max_mp = 99
            h.hp = h.max_hp = h.max_hp * 3                 # nobody falls before the clip is over
        foreman = Entity("The Foreman", "Q", "#ff8c42", Vec(0, 0), "elite")
        app.push(BattleScene(adv, spawn_group(["golem", "golem", "shaman"]), foreman))

    def cast(who: int, key: str, on: str = "first") -> tuple:
        def run(app: App) -> None:
            sc = app.scene
            b = sc.battle
            foes = [e for e in b.enemies if e.alive]
            targets = {"first": foes[:1], "last": foes[-1:], "all": foes, "self": b.heroes[:1]}[on]
            if key == "mend":
                b.heroes[0].hp = max(1, b.heroes[0].hp // 3)
            sc._run(Command("ability", b.heroes[who], targets, ability=key))
        return ("call", run)
    record("realm-battle", ExploreScene(Adventure(7)), (110, 30),
           [("wait", 3.4), cast(0, "power_strike"), ("wait", 1.1), cast(1, "ember", "last"), ("wait", 1.2),
            cast(1, "tempest", "all"), ("wait", 1.4), cast(2, "mend", "self"), ("wait", 1.4)],
           "hearthglyph realm", fps=9, setup=setup)


def typed(text: str, pause: float = 0.05) -> list:
    out: list = []
    for ch in text:
        out += ["space" if ch == " " else ch, ("wait", pause)]
    return out


def sample_access_log(n: int = 3000) -> Path:
    """A made-up web server log, the same every time."""
    from datetime import datetime, timedelta, timezone
    rng = random.Random(5)
    t0 = datetime(2026, 12, 15, 9, 0, tzinfo=timezone(timedelta(hours=-5)))
    paths = ["/", "/index.html", "/admin/login", "/admin/users", "/api/v1/items", "/static/app.js"]
    lines = []
    for i in range(n):
        t = t0 + timedelta(seconds=i * 1.2)
        st = rng.choice([200] * 12 + [301, 304, 403, 404, 500])
        lines.append(f'10.0.{rng.randint(0, 3)}.{rng.randint(1, 20)} - - [{t.strftime("%d/%b/%Y:%H:%M:%S %z")}] '
                     f'"{rng.choice(["GET", "GET", "POST"])} {rng.choice(paths)} HTTP/1.1" {st} '
                     f'{rng.randint(0, 50000)} "-" "{rng.choice(["Mozilla/5.0", "curl/8.4", "Googlebot/2.1"])}"')
    path = Path(tempfile.mkdtemp()) / "access.log"
    path.write_text("\n".join(lines) + "\n", "utf-8")
    return path


def clip_view() -> None:
    from hearthglyph.term.view import ViewScene
    log = sample_access_log()
    script = [("wait", 1.2), "/", ("wait", 0.3)] + typed("status >= 400 and path ~ admin") + \
        [("wait", 0.4), "enter", ("wait", 1.4)]
    script += ["right", ("wait", 0.15)] * 4 + ["i", ("wait", 2.2), "left", ("wait", 0.15), "=", ("wait", 2.0)]
    record("view", ViewScene(log), (112, 30), script, "hearthglyph view access.log", fps=12,
           setup=lambda app: app.keymap.standard())


def clip_decode() -> None:
    import base64
    import gzip
    from hearthglyph.bench.decode_ui import DecodeScene
    secret = b'{"user": "kindle", "role": "admin", "note": "even a little flame can make a great fire"}'
    inner = base64.b64encode(gzip.compress(secret, mtime=0)).decode()
    data = b"powershell.exe -NoP -W Hidden -enc " + base64.b64encode(f"$d='{inner}'".encode("utf-16-le"))
    script = [("wait", 1.5), "ctrl+g", ("wait", 2.0)]
    script += ["up", ("wait", 1.2), "up", ("wait", 1.2), "up", ("wait", 1.4), "end", ("wait", 2.0)]
    record("decode", DecodeScene(data), (112, 28), script, "hearthglyph decode", fps=12,
           setup=lambda app: app.keymap.standard())


def clip_url() -> None:
    from hearthglyph.bench.url_ui import UrlScene
    url = "hxxps://secure-login.paypa1.com.account-verify[.]top/signin?next=https%3A%2F%2Fcollect.example%2Fsteal"
    script = [("wait", 0.8)] + typed(url, 0.02) + [("wait", 0.5), "enter", ("wait", 3.5)]
    script += ["ctrl+a", "ctrl+k"] + typed("https://www.amazon.com@203.0.113.9/invoice.pdf.exe", 0.03)
    script += [("wait", 0.4), "enter", ("wait", 3.0)]
    record("url", UrlScene("", own=[]), (112, 28), script, "hearthglyph url", fps=12,
           setup=lambda app: app.keymap.standard())


def clip_colors() -> None:
    from hearthglyph.bench.colors_ui import ColorsScene
    from hearthglyph.term import Store
    store = Store("hearthglyph", folder=Path(tempfile.mkdtemp()))       # never the real palette
    script: list = [("wait", 1.0)]
    script += [k for _ in range(3) for k in ("right", ("wait", 0.12))]          # a little lighter
    script += ["down", "down", ("wait", 0.3)]
    script += [k for _ in range(6) for k in ("shift+right", ("wait", 0.12))]    # round the hue
    script += [("wait", 0.6), "a", ("wait", 0.4), "2", ("wait", 1.6), "3", ("wait", 1.6), "4", ("wait", 1.4)]
    script += ["/"] + ["backspace"] * 7 + typed("#3e9a3a", 0.05) + ["enter", ("wait", 0.4), "a", ("wait", 1.6)]
    script += ["6", ("wait", 1.6), "1", ("wait", 1.2)]
    record("colors", ColorsScene("#e04a1a", store=store), (104, 28), script, "hearthglyph colors", fps=12,
           setup=lambda app: app.keymap.standard())


def clip_http() -> None:
    import http.server
    import json
    import socketserver
    import threading
    from hearthglyph.bench import http as hhttp
    from hearthglyph.bench.http_ui import HttpScene

    class Api(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def version_string(self):
            return "nginx"

        def date_time_string(self, timestamp=None):
            return "Tue, 15 Dec 2026 12:00:00 GMT"          # the same every time, so the GIF is too

        def _go(self):
            n = int(self.headers.get("Content-Length") or 0)
            sent = json.loads(self.rfile.read(n) or b"null")
            if self.command == "POST":
                out = {"id": 42, "created": True, "item": sent}
                status = 201
            else:
                out = {"items": [{"id": 1, "name": "ember"}, {"id": 2, "name": "cinder"},
                                 {"id": 3, "name": "kindle"}], "limit": 3}
                status = 200
            body = json.dumps(out).encode()
            time.sleep(0.03)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        do_GET = do_POST = _go

        def log_message(self, *a):
            pass

    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    def send(req):                               # show it as api.example.com, send it to the local server
        local = hhttp.Request(req.method, req.url.replace("https://api.example.com", f"http://127.0.0.1:{port}"),
                              req.headers, req.body, req.name, req.follow, req.verify, req.timeout)
        resp = hhttp.send(local)
        resp.url = req.url
        resp.tls = "TLSv1.3"
        resp.timing = {"dns": 11.8, "connect": 24.3, "tls": 31.6, "wait": 48.2, "download": 1.4, "total": 117.3}
        return resp

    text = ("@host = https://api.example.com\n@token = demo-token\n\n### List items\nGET {{host}}/items?limit=3\n"
            "Authorization: Bearer {{token}}\n\n### Make one\nPOST {{host}}/items\nContent-Type: application/json\n"
            "\n{\"name\": \"flame\", \"size\": \"little\"}\n")
    scene = HttpScene(text, sender=send)

    def finish(app: App) -> None:
        app.wait_until(lambda: not scene.busy, 5)

    script = [("wait", 1.0), ("call", lambda app: scene.editor.goto(4, 0)), "ctrl+r", ("call", finish),
              ("wait", 2.5), ("call", lambda app: scene.editor.goto(9, 0)), ("wait", 0.6), "ctrl+r",
              ("call", finish), ("wait", 2.0), "tab", "h", ("wait", 2.0)]
    record("http", scene, (112, 28), script, "hearthglyph http", fps=12, setup=lambda app: app.keymap.standard())
    srv.shutdown()


CLIPS = {"title": clip_title, "motion": clip_motion, "showcase": clip_showcase, "palette": clip_palette,
         "mapedit": clip_mapedit, "adventure": clip_adventure, "spriteedit": clip_spriteedit, "chase": clip_chase, "realm": clip_realm, "zoom": clip_zoom, "light": clip_light, "fx": clip_fx, "battle": clip_battle,
         "cards": clip_cards, "klondike": clip_klondike, "shop": clip_shop, "view": clip_view,
         "decode": clip_decode, "url": clip_url, "colors": clip_colors, "http": clip_http}


def main(argv: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    names = argv or list(CLIPS)
    unknown = [n for n in names if n not in CLIPS]
    if unknown:
        sys.exit(f"unknown clip(s): {', '.join(unknown)} (choose from {', '.join(CLIPS)})")
    for n in names:
        t = time.perf_counter()
        CLIPS[n]()
        print(f"  {time.perf_counter() - t:.1f}s")


if __name__ == "__main__":
    main(sys.argv[1:])
