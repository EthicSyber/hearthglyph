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
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
os.environ["HEARTHGLYPH_DATA_DIR"] = tempfile.mkdtemp(prefix="hearthglyph-shots-")   # never touch real saves
os.environ["HEARTHGLYPH_SOUND"] = "0"                                                  # GIFs are silent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "images"

from hearthglyph.term import App, Scene  # noqa: E402
from hearthglyph.term.gif import Painter, save_gif  # noqa: E402

Step = "str | tuple[str, float]"
_COLLECT: list | None = None            # set by tour(): clips hand their frames over instead of saving


def record(name: str, scene: Scene | Callable[[App], None], size: tuple[int, int], script: list,
           title: str, fps: float = 15.0, seed: int = 7, setup: Callable[[App], None] | None = None,
           until: Callable[[], bool] | None = None) -> Path:
    """Run ``script`` and save every frame.

    Script items: ``("wait", seconds)`` records that long; a key spec presses a key and records
    one frame; ``("call", fn)`` runs ``fn(app)`` without recording. With ``until``, the
    recording ends a second after it first comes true.
    """
    random.seed(seed)
    app = App(scene, headless=size)
    if setup:
        setup(app)
    painter = Painter(*size, title)
    dt = 1.0 / fps
    frames: list = []

    left = [None]

    def shoot(n: int) -> None:
        for _ in range(n):
            if left[0] == 0:
                return
            app.step(dt=dt)
            frames.append(painter.paint(app.screen.front))
            if left[0] is not None:
                left[0] -= 1
            elif until is not None and until():
                left[0] = round(fps)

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
    if _COLLECT is not None:
        _COLLECT.append((frames, fps))
        return path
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
    sys.modules[name] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def clip_title() -> None:
    from hearthglyph.games.title import TitleScene
    script = [("wait", 2.0), "enter", ("wait", 1.4), "enter", ("wait", 1.4), "escape", ("wait", 0.4), "escape", ("wait", 0.6)] + typed("logs", 0.15) + [("wait", 2.0)]
    record("title", TitleScene(), (84, 26), script, "hearthglyph", fps=10, seed=3)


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


# ----------------------------------------------------------------------- network tools
# Every one of these runs on made-up data (documentation addresses and example.com), never this
# computer's network, so the GIFs are the same everywhere.
def settled(test: Callable[[], bool], limit: float = 5.0) -> tuple:
    """A script step that waits (in real time, unrecorded) for background work to finish."""
    return ("call", lambda app: app.wait_until(test, limit))


def clip_ip() -> None:
    from hearthglyph.bench.ip import parse
    from hearthglyph.bench.ip_ui import IpScene
    from hearthglyph.term import Store
    store = Store("hearthglyph", folder=Path(tempfile.mkdtemp()))
    lists = {"office": [parse("192.168.10.0/24").network], "vpn": [parse("10.8.0.0/16").network]}
    script: list = [("wait", 0.6)] + typed("192.168.10.77/26", 0.06) + [("wait", 2.2)]
    script += ["pagedown", ("wait", 0.6), "pagedown", ("wait", 0.8), "down", ("wait", 0.3), "down",
               ("wait", 0.5), "enter", ("wait", 2.0), "ctrl+z", ("wait", 1.0)]
    script += ["ctrl+a", "ctrl+k", ("wait", 0.3)] + typed("3232238157", 0.05) + [("wait", 2.0), "tab", ("wait", 2.0)]
    record("ip", IpScene("", lists=lists, store=store), (112, 30), script, "hearthglyph ip", fps=12,
           setup=lambda app: app.keymap.standard())


def _der(tag: int, body: bytes) -> bytes:
    n = len(body)
    size = bytes([n]) if n < 128 else bytes([0x80 | ((n.bit_length() + 7) // 8)]) + n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([tag]) + size + body


def _rsa_key(bits: int) -> str:
    """A made-up RSA public key of the right size (DKIM checks read only its size)."""
    import base64
    rng = random.Random(bits)
    n = (1 << (bits - 1)) | rng.getrandbits(bits - 1) | 1
    to_int = lambda v: _der(0x02, (b"\x00" if v.bit_length() % 8 == 0 else b"") + v.to_bytes((v.bit_length() + 7) // 8, "big"))
    key = _der(0x30, to_int(n) + to_int(65537))
    algo = _der(0x30, _der(0x06, bytes.fromhex("2a864886f70d010101")) + b"\x05\x00")
    return base64.b64encode(_der(0x30, algo + _der(0x03, b"\x00" + key))).decode()


def clip_dns() -> None:
    from hearthglyph.bench.dns import Answer, Message, Record
    from hearthglyph.bench.dns_ui import DnsScene
    zone = {
        ("example.com.", "A"): ["93.184.215.14"],
        ("example.com.", "AAAA"): ["2606:2800:21f:cb07:6820:80da:af6b:8b2c"],
        ("example.com.", "MX"): [{"preference": 10, "exchange": "mx1.example.com."},
                                 {"preference": 20, "exchange": "mx2.example.com."}],
        ("example.com.", "NS"): ["a.iana-servers.net.", "b.iana-servers.net."],
        ("example.com.", "TXT"): [{"strings": ["v=spf1 include:_spf.example.net mx ~all"]},
                                  {"strings": ["site-verification=k1ndl3"]}],
        ("example.com.", "CAA"): [{"flags": 0, "tag": "issue", "value": "letsencrypt.org"}],
        ("example.com.", "SOA"): [{"mname": "ns.icann.org.", "rname": "noc.dns.icann.org.", "serial": 2026121701,
                                   "refresh": 7200, "retry": 3600, "expire": 1209600, "minimum": 3600}],
        ("mx1.example.com.", "A"): ["192.0.2.25"],
        ("mx2.example.com.", "A"): ["192.0.2.26"],
        ("_spf.example.net.", "TXT"): [{"strings": ["v=spf1 ip4:198.51.100.0/24 ip4:203.0.113.0/24 ~all"]}],
        ("_dmarc.example.com.", "TXT"): [{"strings": ["v=DMARC1; p=quarantine; pct=100; rua=mailto:dmarc@example.com"]}],
        ("selector1._domainkey.example.com.", "TXT"): [{"strings": [f"v=DKIM1; k=rsa; p={_rsa_key(2048)}"]}],
        ("s2024._domainkey.example.com.", "TXT"): [{"strings": [f"v=DKIM1; k=rsa; p={_rsa_key(1024)}"]}],
        ("_smtp._tls.example.com.", "TXT"): [{"strings": ["v=TLSRPTv1; rua=mailto:tls@example.com"]}],
    }

    def ask(name: str, rtype: str = "A", server: str | None = None, **_: object) -> Answer:
        key = (name.lower().rstrip(".") + ".", rtype)
        m = Message(id=7, qr=True, rd=True, ra=True, questions=[(key[0], rtype)], edns={"payload": 1232})
        if key in zone:
            m.answers = [Record(key[0], rtype, 3600, d) for d in zone[key]]
        elif not any(n == key[0] for n, _ in zone):
            m.rcode = 3
        ms = 8.0 + sum(map(ord, (server or "") + name + rtype)) % 30
        return Answer(name, rtype, server or "192.168.1.1", m, ms, "udp", 120)

    scene = DnsScene("", "192.168.1.1", ask=ask, resolvers=["1.1.1.1", "8.8.8.8", "9.9.9.9"])
    done = settled(lambda: not scene.busy)
    script: list = [("wait", 0.6)] + typed("example.com", 0.06) + ["enter", done, ("wait", 2.6)]
    script += ["tab", done, ("wait", 3.2), "tab", done, ("wait", 2.2), "tab", done, ("wait", 2.4)]
    record("dns", scene, (112, 30), script, "hearthglyph dns", fps=12, setup=lambda app: app.keymap.standard())


SUSPICIOUS_EMAIL = """\
Delivered-To: alex@example.com
Received: by 2002:a05:6a10:1234 with SMTP id abc123; Tue, 15 Dec 2026 09:14:07 -0800 (PST)
Authentication-Results: mx.example.com;
       dkim=none;
       spf=softfail (example.com: domain of billing@paypa1-secure.top does not designate 203.0.113.9 as permitted sender) smtp.mailfrom=billing@paypa1-secure.top;
       dmarc=fail (p=NONE sp=NONE dis=NONE) header.from=paypa1-secure.top
Received: from mail.paypa1-secure.top (unknown [203.0.113.9])
        by mx.example.com with ESMTP id x9si123
        for <alex@example.com>; Tue, 15 Dec 2026 09:14:05 -0800 (PST)
Received: from [192.168.1.20] (helo=localhost)
        by mail.paypa1-secure.top with esmtpa (Exim 4.96); Tue, 15 Dec 2026 17:13:58 +0000
From: "service@paypal.com" <billing@paypa1-secure.top>
Reply-To: paypal.resolution.center@gmail.com
To: alex@example.com
Subject: =?UTF-8?Q?Urgent=3A_your_account_is_suspended?=
Date: Tue, 15 Dec 2026 17:13:50 +0000
Message-ID: <20261215171350.1234@localhost>
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="b1"

--b1
Content-Type: text/html; charset=utf-8

<p>Please <a href="http://198.51.100.7/paypal.com/login.php">https://www.paypal.com/signin</a> now.</p>
--b1
Content-Type: application/octet-stream; name="invoice.pdf.exe"
Content-Disposition: attachment; filename="invoice.pdf.exe"
Content-Transfer-Encoding: base64

TVqQAAMAAAAEAAAA//8AALgAAAA=
--b1--
"""


def clip_headers() -> None:
    from hearthglyph.bench.headers_ui import HeadersScene
    from hearthglyph.term.keys import Paste
    script: list = [("wait", 1.0), Paste(SUSPICIOUS_EMAIL), ("wait", 1.6), "ctrl+r", ("wait", 4.2)]
    for pause in (2.4, 2.8, 2.0):
        script += ["tab", ("wait", pause)]
    record("headers", HeadersScene("", own=["example.com"]), (112, 30), script,
           "hearthglyph headers", fps=12, setup=lambda app: app.keymap.standard())


def clip_sockets() -> None:
    import socket
    import threading
    from hearthglyph.bench.sockets_ui import SocketScene
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    port = 2525
    try:
        srv.bind(("127.0.0.1", port))
    except OSError:
        srv.bind(("127.0.0.1", 0))
        port = srv.getsockname()[1]
    srv.listen(1)
    replies = {"EHLO": "250-mail.example.com greets you\r\n250-SIZE 52428800\r\n250-STARTTLS\r\n250 SMTPUTF8\r\n",
               "NOOP": "250 OK\r\n", "QUIT": "221 Bye\r\n"}

    def serve() -> None:                         # a pretend mail server
        conn, _ = srv.accept()
        time.sleep(0.3)                          # answers come a moment later, so every frame is the same each run
        conn.sendall(b"220 mail.example.com ESMTP ready\r\n")
        buf = b""
        while True:
            data = conn.recv(1024)
            if not data:
                break
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                word = line.decode().strip().split(" ")[0].upper()
                time.sleep(0.3)
                conn.sendall(replies.get(word, "502 not here\r\n").encode())
                if word == "QUIT":
                    conn.close()
                    return
    threading.Thread(target=serve, daemon=True).start()
    scene = SocketScene("127.0.0.1", port, ending="CRLF")
    seen = lambda n: settled(lambda: scene.transcript.version >= n)
    script: list = [settled(lambda: scene.conn is not None), ("wait", 0.3), seen(2), ("wait", 1.4)] + typed("EHLO me", 0.07) + ["enter", seen(4), ("wait", 1.8)]
    script += typed("NOOP", 0.07) + ["enter", seen(6), ("wait", 1.4), "f2", ("wait", 2.6), "f2", ("wait", 0.4)]
    script += typed("QUIT", 0.07) + ["enter", ("call", lambda app: app.wait_until(lambda: scene.conn is None or
                                                                             not scene.conn.open, 2)), ("wait", 2.0)]
    record("sockets", scene, (112, 26), script, f"hearthglyph sockets localhost:{port}", fps=12,
           setup=lambda app: app.keymap.standard())
    srv.close()


def clip_ports() -> None:
    from hearthglyph.bench.ports import Listening, PortResult
    from hearthglyph.bench.ports_ui import PortsScene
    mine = [Listening("tcp", "127.0.0.1", 5432, 811, "postgres"), Listening("tcp6", "::", 22, 102, "sshd"),
            Listening("tcp", "0.0.0.0", 22, 102, "sshd"), Listening("tcp", "0.0.0.0", 3389, 1420, "xrdp"),
            Listening("tcp", "127.0.0.1", 8000, 2231, "python3"), Listening("tcp", "0.0.0.0", 6379, 977, "redis-server"),
            Listening("udp", "0.0.0.0", 5353, 640, "mDNSResponder"), Listening("tcp", "192.168.1.20", 8080, 2290, "node"),
            Listening("udp", "127.0.0.1", 53, 512, "dnsmasq"), Listening("tcp6", "::1", 631, 330, "cupsd")]
    found = {22: (2.1, "SSH-2.0-OpenSSH_9.6"), 80: (1.4, ""), 139: (1.9, ""), 443: (1.5, ""), 445: (1.8, ""),
             8080: (2.6, "")}

    def checker(host: str, ports, timeout: float = 1.0, progress=None, **_: object) -> list:
        ports = list(ports)
        if progress:
            progress(len(ports), len(ports))
        return [PortResult(p, "open", *found[p]) if p in found else PortResult(p, "closed", 0.9) for p in ports]

    scene = PortsScene(lister=lambda: mine, checker=checker)
    script: list = [("wait", 3.0), "/", ("wait", 0.3)] + typed("reach ~ every", 0.06) + ["enter", ("wait", 2.6)]
    script += ["escape", ("wait", 0.6), "c", ("wait", 0.6)] + typed("192.168.1.10 common", 0.05)
    script += ["enter", settled(lambda: not getattr(app_scene(), "busy", False)), ("wait", 3.0)]
    record("ports", scene, (112, 28), script, "hearthglyph ports", fps=12, setup=keep_app)


_app: list = []


def keep_app(app: App) -> None:
    """Remember the app (for steps that wait on whatever screen is on top), with the usual keys."""
    _app[:] = [app]
    app.keymap.standard()


def app_scene():
    return _app[0].scene


def clip_netwatch() -> None:
    import types
    from hearthglyph.bench import netwatch
    from hearthglyph.bench.netwatch_ui import NetwatchScene
    from hearthglyph.term import Store
    clock = [1797325200.0]                                  # 17 Dec 2026, 09:00 UTC: the same every time
    base = {"1.1.1.1": 9.0, "dns.google": 14.0, "github.com": 38.0, "192.168.1.1": 2.0, "nas.local": 3.5}
    rnd = [0]

    def prober(host: str, port: int, timeout: float) -> tuple:     # probes run in threads: seed each one
        rng = random.Random(f"{host} {rnd[0]}")
        if host == "nas.local" and 14 <= rnd[0] <= 19:
            return None, "timed out"
        if host == "github.com" and 7 <= rnd[0] <= 10:
            return 260.0 + rng.random() * 80, ""
        return base[host] * (0.8 + rng.random() * 0.5), ""

    traffic = {"en0": [0, 0], "utun4": [0, 0]}
    rng = random.Random(3)

    def counters() -> dict:
        traffic["en0"][0] += int(900_000 + rng.random() * 2_400_000)
        traffic["en0"][1] += int(80_000 + rng.random() * 300_000)
        traffic["utun4"][0] += int(40_000 + rng.random() * 90_000)
        traffic["utun4"][1] += int(20_000 + rng.random() * 40_000)
        return {k: (a, b) for k, (a, b) in traffic.items()}

    real = netwatch.time
    netwatch.time = types.SimpleNamespace(time=lambda: clock[0], monotonic=lambda: clock[0], sleep=real.sleep,
                                          perf_counter=real.perf_counter, strftime=real.strftime,
                                          localtime=real.gmtime)
    try:
        scene = NetwatchScene(list(base), every=3600, store=Store("hearthglyph", folder=Path(tempfile.mkdtemp())),
                              prober=prober, counter_reader=counters, keep=False)

        def rounds(n: int) -> list:
            out: list = []
            for _ in range(n):
                def one(app: App) -> None:
                    rnd[0] += 1
                    clock[0] += 2.0
                    scene.watch.round()
                    scene.rates = scene.counters.rates()
                    scene._chart()
                out += [("call", one), ("wait", 0.25)]
            return out
        def start(app: App) -> None:              # its own timer is off (every=3600); say what we play at
            app.wait_until(lambda: not scene.busy, 5)
            scene.every = 2.0
        script: list = [("call", start)]
        script += rounds(12) + ["down", "down"] + rounds(10) + ["down", "down"] + rounds(10) + [("wait", 1.5)]
        record("netwatch", scene, (112, 30), script, "hearthglyph netwatch", fps=12,
               setup=lambda app: app.keymap.standard())
    finally:
        netwatch.time = real


def _client_hello(name: str) -> bytes:
    import struct
    host = name.encode()
    sni = struct.pack("!HBH", len(host) + 3, 0, len(host)) + host
    ext = struct.pack("!HH", 0, len(sni)) + sni + struct.pack("!HH", 0x10, 5) + b"\x00\x03\x02h2"
    body = b"\x03\x03" + bytes(range(32)) + b"\x00" + struct.pack("!H", 2) + b"\x13\x01" + b"\x01\x00"
    body += struct.pack("!H", len(ext)) + ext
    hs = b"\x01" + len(body).to_bytes(3, "big") + body
    return b"\x16\x03\x01" + struct.pack("!H", len(hs)) + hs


def sample_capture() -> Path:
    """A made-up capture: a laptop looking names up, opening a few sites, setting its clock, and a port scan."""
    import struct

    from hearthglyph.bench.dns import Message, Record, encode_message
    from hearthglyph.bench.pcap import build, write_pcap
    rng = random.Random(11)
    me, router = "192.168.1.20", "192.168.1.1"
    sites = [("github.com", "140.82.121.3"), ("docs.python.org", "151.101.0.223"), ("pypi.org", "151.101.64.223"),
             ("example.com", "93.184.215.14"), ("fonts.gstatic.com", "142.250.74.35")]
    items: list = []
    t = 1797325200.0
    sport = 52100
    for i, (name, addr) in enumerate(sites):
        q = Message(id=100 + i, rd=True, questions=[(name, "A")])
        a = Message(id=100 + i, qr=True, rd=True, ra=True, questions=[(name + ".", "A")],
                    answers=[Record(name + ".", "A", 300, addr)])
        items += [(t, build(me, router, "udp", 50300 + i, 53, encode_message(q))),
                  (t + 0.012, build(router, me, "udp", 53, 50300 + i, encode_message(a)))]
        t += 0.02
        sport += 1
        hello, got = _client_hello(name), 1
        said = 1 + len(hello)
        items += [(t, build(me, addr, "tcp", sport, 443, flags="S", seq=0)),
                  (t + 0.02, build(addr, me, "tcp", 443, sport, flags="SA", seq=0, ack=1)),
                  (t + 0.021, build(me, addr, "tcp", sport, 443, flags="A", seq=1, ack=1)),
                  (t + 0.022, build(me, addr, "tcp", sport, 443, hello, seq=1, ack=1))]
        t += 0.05
        for _ in range(rng.randint(6, 40)):
            t += rng.random() * 0.03
            size = rng.randint(600, 1400)
            items.append((t, build(addr, me, "tcp", 443, sport, bytes(size), seq=got, ack=said)))
            got += size
            if rng.random() < 0.4:
                items.append((t + 0.001, build(me, addr, "tcp", sport, 443, flags="A", seq=said, ack=got)))
        t += 0.3
    page = b"<!doctype html>\n<title>Example</title>\n<h1>Hello from the example page</h1>\n" + b"<p>More of it.</p>\n" * 12
    asked = b"GET /index.html HTTP/1.1\r\nHost: example.com\r\nUser-Agent: curl/8.4\r\n\r\n"
    answer = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\n\r\n" % len(page) + page
    web, seq = "93.184.215.14", 1
    items += [(t, build(me, web, "tcp", 52200, 80, flags="S", seq=0)), (t + 0.02, build(web, me, "tcp", 80, 52200, flags="SA", seq=0, ack=1)),
              (t + 0.021, build(me, web, "tcp", 52200, 80, asked, seq=1, ack=1))]
    for k in range(0, len(answer), 200):
        items.append((t + 0.05 + k / 1e5, build(web, me, "tcp", 80, 52200, answer[k:k + 200], seq=seq + k, ack=1 + len(asked))))
    for k in range(3):                               # its clock, set by NTP
        ntp = [int((t + k * 0.4 + d + 2_208_988_800) * 2 ** 32) for d in (-30.0, 0.0, 0.01, 0.0101)]
        items += [(t + k * 0.4, build(me, "17.253.34.123", "udp", 123, 123, struct.pack("!4B2I4s4Q", 0x23, 0, 6, 0, 0, 0, b"", 0, 0, 0, ntp[1]))),
                  (t + k * 0.4 + 0.02, build("17.253.34.123", me, "udp", 123, 123,
                                             struct.pack("!4B2I4s4Q", 0x24, 1, 6, 236, 0, 66, b"GPSs", ntp[0], ntp[1], ntp[2], ntp[3])))]
    for k, port in enumerate(range(20, 60)):         # something looking round
        items += [(t + 1 + k * 0.03, build("192.168.1.66", me, "tcp", 41000 + k, port, flags="S", seq=9)),
                  (t + 1.001 + k * 0.03, build(me, "192.168.1.66", "tcp", port, 41000 + k, flags="SA" if port == 22 else "RA", ack=10))]
    for k in range(6):
        items.append((t + k * 0.5, build("192.168.1.31", "224.0.0.251", "udp", 5353, 5353, bytes(80))))
        items.append((t + k * 0.5 + 0.1, build(me, "1.1.1.1", "icmp")))
    items.sort(key=lambda x: x[0])
    path = Path(tempfile.mkdtemp()) / "laptop.pcap"
    write_pcap(path, items)
    return path


def clip_pcap() -> None:
    from hearthglyph.bench.pcap_ui import PcapScene
    scene = PcapScene(str(sample_capture()))
    script: list = [settled(lambda: scene.cap is not None or scene.error is not None), ("wait", 2.6),
                    "tab", ("wait", 1.4), "down", ("wait", 0.3), "enter", ("wait", 1.4)]
    script += ["down", ("wait", 0.2), "down", ("wait", 0.2), "down", ("wait", 0.3), "enter", ("wait", 2.2),
               "escape", ("wait", 0.4), "escape", ("wait", 0.4), "tab", ("wait", 0.8), "tab", ("wait", 0.8), "tab", ("wait", 0.5),
               "tab", settled(lambda: "HTTP" in scene.views), ("wait", 0.8), "enter", ("wait", 2.0), "escape", ("wait", 0.3),
               "tab", ("wait", 0.8), "down", ("wait", 0.3), "enter", ("wait", 2.2), "escape", ("wait", 0.3), "tab", ("wait", 1.0), "tab", ("wait", 0.3),
               "tab", ("wait", 1.4), "enter", ("wait", 2.8)]
    record("pcap", scene, (112, 30), script, "hearthglyph pcap laptop.pcap", fps=12,
           setup=lambda app: app.keymap.standard())


def clip_greenhouse() -> None:
    """Tutorial 29: a pretend night, played quickly."""
    record("greenhouse", example("t29_greenhouse").main([]), (104, 22), [("wait", 38.0), "down", ("wait", 2.5)],
           "python examples/t29_greenhouse.py", fps=8)


def clip_scan() -> None:
    """A made-up home: its devices found, one's ports and the published weaknesses of what's there, then the safe checks.
    Nothing is sent anywhere."""
    import ipaddress
    import socket
    from functools import partial

    from hearthglyph.bench import scan_ui
    from hearthglyph.bench.checks import Checker
    from hearthglyph.bench.checktry import PretendVisit
    from hearthglyph.bench.portscan import PortScanner
    from hearthglyph.bench.scan import Heard, LocalNetwork, Scanner
    from hearthglyph.bench.services import Certificate, Product, Service
    from hearthglyph.bench.weaknesses_ui import LatestList
    home = "192.168.1."
    devices = {1: ("gateway", "00:11:22:00:00:01", 1.8), 12: ("nas", "00:11:22:00:00:12", 2.4), 20: ("Studio Mac", "00:11:22:00:00:20", 3.9),
               31: ("Lounge TV", "00:11:22:00:00:31", 7.2), 44: ("Ada's phone", "02:11:22:00:00:44", 38.0), 77: ("", "00:11:22:00:00:77", 11.0)}
    kinds = {20: {"SSH", "file sharing"}, 31: {"media player"}, 77: {"camera"}}
    page = lambda title: Service("http", title=title)                                              # noqa: E731
    there = {1: {53: Service(), 80: page("Router")}, 20: {22: Service("ssh", [Product("OpenSSH", "10.7", cpe="openbsd:openssh")])},
             12: {22: Service("ssh", [Product("OpenSSH", "7.4", cpe="openbsd:openssh")]), 80: page("Files"), 443: Service(
                 "https", [Product("nginx", "1.18.0", cpe="f5:nginx")], "Files", certificate=Certificate("nas", "nas", days_left=-12, tls="TLSv1.3")),
                 6379: Service("redis")},
             31: {8008: Service("http")}, 77: {23: Service("telnet", said="login:"), 80: page("Camera")}}
    things = {home + str(n): x for n, x in there.items()}

    class Wire:
        """The home, as a scan sees it."""
        def __init__(self) -> None:
            self.heard: list = []

        def ping(self, a: str) -> None:
            n = int(a.rsplit(".", 1)[1])
            if n in devices:
                self.heard.append(Heard(a, "ping", devices[n][2]))
                if n in kinds:
                    self.heard.append(Heard(a, "mdns", names={devices[n][0]} - {""}, kinds=kinds[n]))
        can_ping = True
        networks = [LocalNetwork("en0", home + "20", ipaddress.ip_network(home + "0/24"))]
        nudge = lambda self, a: None                                                              # noqa: E731
        knock = lambda self, a, port: True                                                        # noqa: E731
        call_out = lambda self: None                                                              # noqa: E731
        ask_mdns = lambda self, names: None                                                       # noqa: E731
        neighbours = lambda self: {home + str(n): d[1] for n, d in devices.items()}               # noqa: E731
        name_of = lambda self, a: devices.get(int(a.rsplit(".", 1)[1]), ("",))[0]                 # noqa: E731
        describe = lambda self, a, location: ("", "")                                             # noqa: E731
        close = lambda self: None                                                                 # noqa: E731

        def listen(self, wait: float) -> list:
            time.sleep(min(wait, 0.002))
            out, self.heard = self.heard, []
            return out

    def visit(address: str, result, timeout: float, turn) -> PretendVisit:
        pretend = PretendVisit(result.port, answers={"PING": "+PONG"} if result.port == 6379 else {"/": "A page"})
        pretend.result = result
        return pretend
    dialler = example("t30_pottery").PretendDialler
    latest = LatestList()

    def prober(addresses, ports, pace, timeout, on_change) -> PortScanner:
        return PortScanner(addresses, ports, 1000, timeout, dialler({a: things.get(a, {}) for a in addresses}), on_change,
                           identify=lambda a, port, turn: things[a][port], look_up=lambda results: latest.check(results))
    scene = scan_ui.ScanScene(networks=lambda: Wire.networks, scanner=lambda a, pace, timeout, on_change: Scanner(a, 1000, 0.3, Wire(), on_change),
                              prober=prober, latest=latest)
    script: list = [settled(lambda: bool(scene.input.value)), ("wait", 1.6), "enter", settled(lambda: scene.scan is not None and scene.scan.finished and not scene.busy, 20),
                    ("wait", 2.4), "down", ("wait", 0.4), "enter", settled(lambda: getattr(app_scene(), "device", None) is not None and not app_scene().busy, 20),
                    ("wait", 2.6), "w", ("wait", 2.8), "escape", ("wait", 0.4), "c", settled(lambda: not getattr(app_scene(), "busy", False), 20), ("wait", 4.0)]
    real, scan_ui.Checker = scan_ui.Checker, partial(Checker, visit=visit)
    called, socket.gethostname = socket.gethostname, lambda: devices[20][0]             # not the name of whoever makes this
    try:
        record("scan", scene, (116, 28), script, "hearthglyph scan", fps=10, setup=keep_app)
    finally:
        scan_ui.Checker, socket.gethostname = real, called


def clip_checkedit() -> None:
    """The tutorial's check for a kiln: tried as it's typed, its other try, then a mistake."""
    import json

    from hearthglyph.bench.checkedit import CheckEditor
    kiln = json.loads(json.dumps(example("t30_pottery").KILN))
    path = Path(tempfile.mkdtemp()) / "kiln.json"
    path.write_text(json.dumps({"checks": [kiln]}, indent=2, ensure_ascii=False), "utf-8")
    scene = CheckEditor(path)

    def to(word: str, end: bool = False) -> tuple:
        def go(app: App) -> None:
            row = next(i for i, line in enumerate(scene.area.lines) if word in line)
            scene.area.goto(row, len(scene.area.lines[row]) if end else scene.area.lines[row].index(word))
        return ("call", go)
    script: list = [("wait", 2.4), "ctrl+t", ("wait", 2.0), "ctrl+t", ("wait", 0.8), to("Kiln at"), ("wait", 0.8)] + typed("The ", 0.12) + [
        ("wait", 2.4)] + ["backspace", ("wait", 0.1)] * 4 + [("wait", 1.4), to('"severity"', True), ("wait", 0.4), "backspace", ("wait", 2.4), ",", ("wait", 1.8)]
    record("checkedit", scene, (116, 28), script, "hearthglyph checkedit kiln.json", fps=10, setup=lambda app: app.keymap.standard())


def clip_pottery() -> None:
    """Tutorial 30: the week's jobs, and what to do about each."""
    scene = example("t30_pottery").main([])
    record("pottery", scene, (106, 24), [settled(lambda: scene.scan is not None, 20), ("wait", 3.0)] + ["down", ("wait", 2.0)] * 5,
           "python examples/t30_pottery.py", fps=8)


def clip_firewall() -> None:
    """A made-up computer's rules: one in full, a connection tried, then its weak spots."""
    from hearthglyph.bench.firewall import parse_nft
    from hearthglyph.bench.firewall_ui import FirewallScene
    wall = parse_nft("""table inet filter {
\tset office {
\t\ttype ipv4_addr
\t\tflags interval
\t\telements = { 10.0.0.5, 192.168.1.0/24 }
\t}
\tchain input {
\t\ttype filter hook input priority filter; policy drop;
\t\tct state established,related accept comment "replies"
\t\tiifname "lo" accept
\t\tip saddr @office tcp dport 22 accept comment "sign in"
\t\ttcp dport { 80, 443 } accept comment "web server"
\t\ttcp dport 3306 accept comment "database"
\t\ttcp dport 23 drop
\t\tip saddr 192.168.1.40 tcp dport 443 drop comment "the old printer"
\t\ticmp type echo-request limit rate 5/second accept comment "pings"
\t}
\tchain output {
\t\ttype filter hook output priority filter; policy accept;
\t\ttcp dport 25 reject comment "no mail from here"
\t}
}
""")
    scene = FirewallScene([wall], source="server.nft")
    script: list = [("wait", 1.6), "down", ("wait", 0.4), "down", ("wait", 0.6), "enter", ("wait", 2.4), "escape", ("wait", 0.5), "t", ("wait", 0.6)]
    script += typed("in tcp 22 from 203.0.113.9", 0.07) + ["enter", ("wait", 2.4)] + ["backspace"] * 11 + typed("192.168.1.50", 0.07) + ["enter", ("wait", 2.4), "escape", ("wait", 0.5), "w", ("wait", 2.6),
                                                                                                                                       "down", ("wait", 2.4)]
    record("firewall", scene, (116, 28), script, "hearthglyph firewall server.nft", fps=10, setup=lambda app: app.keymap.standard())


def clip_ruleedit() -> None:
    """The bakery's rules in the editor: what a rule becomes, a mistake, one that breaks a try, then a connection tried."""
    from hearthglyph.bench.ruleedit import RuleEditor
    path = Path(tempfile.mkdtemp()) / "box.rules"
    path.write_text(example("t31_bakery").rules_for("box"), "utf-8")
    scene = RuleEditor(path, networks=[])

    def to(word: str) -> tuple:
        def go(app: App) -> None:
            row = next(i for i, line in enumerate(scene.area.lines) if word in line)
            scene.area.goto(row)
        return ("call", go)
    script: list = [("wait", 1.0), to('as "files"'), ("wait", 2.6), to('as "sign in"'), ("wait", 1.0), "end", "enter"] + typed("allow in tpc 445", 0.08) + [("wait", 2.2)]
    script += ["backspace"] * 7 + typed("tcp 445", 0.08) + [("wait", 3.0)] + typed(" from 192.168.1.30", 0.07) + [("wait", 1.6), "ctrl+t", ("wait", 0.6)] + typed("445 from 192.168.1.30", 0.06) + [
        "enter", ("wait", 3.2)]
    record("ruleedit", scene, (124, 30), script, "hearthglyph ruleedit box.rules", fps=10, setup=lambda app: app.keymap.standard())


def clip_bakery() -> None:
    """Tutorial 31: who can reach what, a guest kept out, and the oven let in."""
    scene = example("t31_bakery").main([])
    record("bakery", scene, (104, 26), [("wait", 2.4), "a", ("wait", 2.6), "down", ("wait", 0.5), "down", ("wait", 1.2), "a", ("wait", 3.0), "u", ("wait", 1.2), "a", ("wait", 1.6)],
           "python examples/t31_bakery.py", fps=8)


def _a_store() -> Path:
    """A store with the tutorial's night in it, and a quieter week before."""
    from datetime import timedelta

    from hearthglyph.bench.logformat import parse_format
    from hearthglyph.bench.logstore import LogStore
    library = example("t32_library")
    folder = Path(tempfile.mkdtemp())
    library.write(folder)
    with LogStore(folder / "logs.db") as store:
        store.add_logs([folder / name for name in library.last_night()], formats=[parse_format(library.DOOR)])
        night = list(store.events())
        for day in range(1, 7):
            store.add([replace(e, when=e.when - timedelta(days=day)) for i, e in enumerate(night) if e.when and e.address != "203.0.113.50" and (i + day) % 7])
    return folder / "logs.db"


def clip_logs() -> None:
    """The search screen: a week of a small library's logs, failed sign-ins counted, and one address followed."""
    from hearthglyph.bench.logsearch_ui import SearchScene
    script: list = [("wait", 2.2), "/", ("wait", 0.4)] + typed("what = sign-in-failed", 0.06) + ["enter", ("wait", 1.8)] + ["right", ("wait", 0.2)] * 2
    script += ["i", ("wait", 2.6), "escape", ("wait", 0.4), "/", ("wait", 0.3), "ctrl+a", "ctrl+k"] + typed("address = 203.0.113.50 and what != sign-in-failed", 0.05) + ["enter", ("wait", 1.4)]
    script += ["home", ("wait", 1.0), "enter", ("wait", 3.6)]
    record("logs", SearchScene(_a_store()), (120, 30), script, "hearthglyph logs --stored", fps=10, setup=lambda app: app.keymap.standard())


def clip_formatedit() -> None:
    """A format for the door's log: worked out from its lines, then given names of its own."""
    from hearthglyph.bench.formatedit import FormatEditor
    folder = Path(tempfile.mkdtemp())
    example("t32_library").write(folder)
    (folder / "door.logformat").unlink()
    scene = FormatEditor(folder / "door.logformat", folder / "door.log")
    script: list = [("wait", 2.4), ("call", lambda app: scene.area.goto(4)), "end"] + ["backspace", ("wait", 0.05)] * 6 + typed("{answer}", 0.08) + [("wait", 2.2), "enter"]
    script += typed("what card-refused when answer = refused", 0.06) + ["enter"] + typed("level warn when answer = refused", 0.06) + [("wait", 0.8)]
    script += [("call", lambda app: scene.area.goto(len(scene.area.lines) - 1)), "end"] + typed("try 2026-12-29 22:47:31 | card 3310 | refused", 0.03) + ["enter"]
    script += typed("sees what = card-refused and level = warn", 0.05) + [("wait", 4.0)]
    record("formatedit", scene, (124, 30), script, "hearthglyph formatedit door.logformat door.log", fps=10,
           setup=lambda app: app.keymap.standard())


def clip_library() -> None:
    """Tutorial 32: who couldn't sign in, whose card was refused, and a sign-in in the night followed into another log."""
    scene = example("t32_library").main([])
    record("library", scene, (104, 30), [("wait", 2.0), "right", ("wait", 2.4), "right", ("wait", 2.0), "right", ("wait", 1.4), "right", ("wait", 2.2), "down", ("wait", 4.0)],
           "python examples/t32_library.py", fps=8)
    scene.close()


def _a_night() -> Path:
    """The museum's night of tutorial 33 in a folder, and a store in which rules have watched it, after the library's."""
    from hearthglyph.bench.alerts import Watcher
    from hearthglyph.bench.logstore import LogStore
    from hearthglyph.bench.rulesets import load_rules
    museum, library = example("t33_museum"), example("t32_library")
    folder = Path(tempfile.mkdtemp())
    museum.write(folder)
    library.write(folder / "library")
    with LogStore(folder / "logs.db") as store:
        watcher = Watcher(store, load_rules(["own", folder / "museum.yml"]).rules)
        store.add_logs([folder / "library" / "auth.log", folder / "week.jsonl", folder / "tonight.jsonl"])
        while watcher.step()[1]:
            pass
    return folder


def clip_detect() -> None:
    """Rules tried on the museum's night: what they found, then one of them with its events."""
    from hearthglyph.bench.detect import detect_logs
    from hearthglyph.bench.detect_ui import DetectScene
    from hearthglyph.bench.rulesets import load_rules
    folder = _a_night()
    got = detect_logs([folder / "tonight.jsonl"], load_rules(["own", folder / "museum.yml"]))
    script: list = [("wait", 2.6), "down", ("wait", 0.9), "down", ("wait", 1.6), "enter", ("wait", 3.0), "escape", ("wait", 0.6), "up", ("wait", 0.3), "up", ("wait", 1.0), "enter", ("wait", 2.0),
                    "enter", ("wait", 3.4)]
    record("detect", DetectScene(got), (120, 30), script, "hearthglyph detect --rules own --rules museum.yml tonight.jsonl", fps=8, setup=lambda app: app.keymap.standard())


def clip_alerts() -> None:
    """The alerts of two nights: one with the events behind it, and what to check and do about it."""
    from hearthglyph.bench.alerts_ui import AlertsScene
    script: list = [("wait", 3.2), "enter", ("wait", 2.8), "w", ("wait", 3.0)] + ["down", ("wait", 0.5)] * 4 + [("wait", 3.0)]
    record("alerts", AlertsScene(_a_night() / "logs.db"), (120, 32), script, "hearthglyph detect --alerts", fps=8, setup=lambda app: app.keymap.standard())


def clip_detectedit() -> None:
    """A rule for the museum, tried on an ordinary week as it's written, and an exception for the guard's round."""
    from hearthglyph.bench.detectedit import DetectEditor
    folder = _a_night()
    draft = example("t33_museum").DRAFT.replace("    alarm: 'on'\n", "")
    (folder / "cabinets.yml").write_text(draft, encoding="utf-8")
    scene = DetectEditor(folder / "cabinets.yml", [folder / "week.jsonl"])

    def ready(app: App) -> None:
        app.wait_until(lambda: scene.trial is not None, 10)
    script: list = [("call", ready), ("wait", 2.6), ("call", lambda app: scene.area.goto(6)), "end", "enter"] + typed("alarm: 'on'", 0.12) + [("wait", 3.2), "ctrl+t", ("wait", 2.0)]
    script += typed("cabinet", 0.15) + [("wait", 0.8), "enter", ("wait", 3.6)]
    record("detectedit", scene, (124, 28), script, "hearthglyph detectedit cabinets.yml week.jsonl", fps=10, setup=lambda app: app.keymap.standard())


def clip_museum() -> None:
    """Tutorial 33: the guard, which was all right, a password guessed, and a cabinet opened after the alarm was turned off over the web."""
    scene = example("t33_museum").main([])
    script: list = [("wait", 9.0), "n", ("wait", 1.8), "space", ("wait", 2.4), "space", ("wait", 1.6), "space", ("wait", 2.8), "up", ("wait", 0.6), "c", ("wait", 1.2), "space", ("wait", 5.0), "c", ("wait", 2.5)]
    record("museum", scene, (110, 34), script, "python examples/t33_museum.py", fps=8)
    scene.close()


def _replay_of_chunks(run: str, chunk: int = 9):
    """A Replay from runs written in chunks of steps (as in tests/test_climb.py)."""
    from hearthglyph.engine import Replay
    from hearthglyph.term.held import KeyFrame
    hold = {"R": {"right"}, "RJ": {"right", "up"}, "Rj": {"right", "up"}, "N": set(), "L": {"left"},
            "LJ": {"left", "up"}, "J": {"up"}, "RX": {"right"}}
    rep, prev, tick = Replay(seed=1), set(), 0
    for c in run.split():
        for i in range(chunk):
            held = set(hold[c]) - ({"up"} if c == "Rj" and i >= 3 else set()) | ({"x"} if c == "RX" and i == 0 else set())
            rep.add(tick, KeyFrame(frozenset(held), frozenset(held - prev), frozenset(prev - held)))
            prev, tick = held, tick + 1
    return rep


def clip_climb() -> None:
    """The Hearth, run through by the search that the tests use (its keys played back)."""
    spec = importlib.util.spec_from_file_location("test_climb", ROOT / "tests" / "test_climb.py")
    tests = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tests)  # type: ignore[union-attr]
    from hearthglyph.games import climb
    game = climb.Climb(climb.levels()[0])
    script: list = [("wait", 1.2), "enter", ("wait", 1.0), "enter", ("wait", 1.0), "enter", ("wait", 0.4),
                    "enter", ("call", lambda app: game.play(_replay_of_chunks(tests.RUNS["1-hearth"]))),
                    ("wait", 12.0)]
    record("climb", game, (84, 20), script, "hearthglyph climb", fps=15)


class WardenPolicy:
    """Keys for a fight with the Cinder Warden: keep moving under it, strike while it rests."""

    def __init__(self, game):
        self.g, self.prev, self.way, self.tick = game, frozenset(), 1, 0

    def keys(self):
        from hearthglyph.engine import Velocity
        from hearthglyph.term.held import KeyFrame
        g, held = self.g, set()
        hx = g.world.box_of(g.hero)[0]
        w = g.warden.entity if g.warden is not None else None
        if w is not None and w.alive:
            wx, _, ww, _ = g.world.box_of(w)
            if g.warden.resting:
                spot = wx - 3 if hx < wx else wx + ww + 1
                if abs(hx - spot) > 0.6:
                    held.add("right" if spot > hx else "left")
                elif self.tick % 16 == 0:
                    held.add("x")
            else:
                self.way = -1 if hx > 74 else 1 if hx < 50 else self.way
                me, top = hx + 1, g.world.box_of(g.hero)[1]
                for s in g.world.tagged("spark"):                # will it reach him, and where?
                    sx, sy, _, _ = g.world.box_of(s)
                    v = s[Velocity]
                    if abs(v.dx) < 0.1 or (sx - me) * v.dx > 0:
                        continue
                    when = (me - sx) / v.dx
                    at = sy + v.dy * when
                    if when < 0.8 and top - 1 < at < top + 3:
                        self.way = 1 if v.dx > 0 else -1          # run ahead of it
                low = g.world.box_of(w)[1] > 4.5                 # swooping: keep well away
                if low and abs(wx + ww / 2 - me) < 8:
                    self.way = 1 if wx + ww / 2 < me else -1
                if (hx > 76 and self.way > 0) or (hx < 47 and self.way < 0):
                    self.way = 0
                if self.way:
                    held.add("right" if self.way > 0 else "left")
                else:
                    self.way = 1 if hx < 60 else -1
        else:
            held.add("right")
        self.tick += 1
        held = frozenset(held)
        frame = KeyFrame(held, held - self.prev, self.prev - held)
        self.prev = held
        return frame


def warden_game(seed: int):
    """Ash Peak at the Warden's arena, played by :class:`WardenPolicy` (the keys of each step are
    the policy's)."""
    from hearthglyph.engine import Animation, Position
    from hearthglyph.games import climb
    g = climb.Climb(climb.levels()[2])
    g.seed = seed
    g.hero[Position].jump(g.warden.arena + 3, 9)
    g.checkpoint = (g.warden.arena + 3, 9)                        # as if it had come this far
    policy, original = WardenPolicy(g), g.fixed_update

    def step(dt):
        frame = policy.keys()
        if "x" in frame.pressed:                                 # face it, then swing
            w = g.warden.entity
            g.hero[Animation].face(1 if g.world.box_of(w)[0] > g.world.box_of(g.hero)[0] else -1)
        g._state()["keys"] = frame
        original(dt)
    g.fixed_update = step
    return g


def clip_warden(seed: int = 2) -> None:
    game = warden_game(seed)
    record("climb-warden", game, (84, 20), [("wait", 40.0)], "hearthglyph climb", fps=15,
           setup=lambda app: game.director.stop("intro"), until=lambda: game.won)


def clip_leveledit() -> None:
    from hearthglyph.games import climb
    ed = climb.editor(Path(tempfile.mkdtemp()) / "my-level.txt")
    script: list = [("wait", 0.6), "ctrl+p", ("wait", 0.4)] + typed("hearth", 0.08) + [("wait", 0.4), "enter",
                                                                                       ("wait", 0.8)]
    for k in ["up"] * 3 + ["right"] * 9:
        script += [k, ("wait", 0.05)]
    script += ["2", ("wait", 0.3), "r", ("wait", 0.2)] + [k for k in ["right"] * 5] + ["space", ("wait", 0.5),
                                                                                       "up", "5", "space"]
    for k in ["right"] * 2:
        script += [k, "space", ("wait", 0.15)]
    script += [("wait", 0.4), "down", "down", "left", "left", "left", "left", ("wait", 0.4), "f6", ("wait", 0.5)]
    for _ in range(10):
        script += ["right", ("wait", 0.1)]
    script += ["up", ("wait", 0.1), "right", ("wait", 0.1), "right", ("wait", 0.1), "right", ("wait", 1.0),
               "escape", ("wait", 0.5), "down", ("wait", 0.2), "down", ("wait", 0.2), "down", ("wait", 0.3), "enter",
               ("wait", 1.2)]
    record("leveledit", ed, (100, 24), script, "hearthglyph leveledit my-level.txt", fps=12)


def clip_particles() -> None:
    """The particle gallery: a few of the ready-made particles, then abilities (tab)."""
    from hearthglyph.bench.particles_ui import ParticlesScene
    sc = ParticlesScene(seed=1)

    def pick(name: str, abilities: bool = False) -> list:
        names = sc.ability_names if abilities else sc.particle_names
        return [("call", lambda app, n=name: sc.indexes.__setitem__(int(abilities), names.index(n) - 1)), "down"]
    steps: list = [("wait", 1.0)]
    for name in ("flame", "snowflake", "rune", "energy_arc"):
        steps += pick(name) + [("wait", 1.3)]
    steps += ["tab", ("wait", 0.2)]
    for name in ("fire bolt", "lightning beam", "ice burst", "shadow beam"):
        steps += pick(name, True) + [("wait", 2.2)]
    record("particles", sc, (100, 26), steps, "hearthglyph particles", fps=12)


def clip_fxedit() -> None:
    """The FX editor: Ember Lance from tutorial 19 plays, then its bolt gets an arc."""
    from hearthglyph.bench.fxeditor import FXEditor
    from hearthglyph.term.sound import Player
    path = Path(tempfile.mkdtemp()) / "ember-lance.json"
    example("t19_spells").EMBER_LANCE.save(path)
    steps: list = [("wait", 2.6)]
    for _ in range(5):
        steps += ["down", ("wait", 0.12)]
    steps += [("wait", 0.4), "enter", ("wait", 0.4), "down", ("wait", 0.2), "down", ("wait", 0.2), "down",
              ("wait", 0.4)]
    for _ in range(4):
        steps += ["right", ("wait", 0.15)]
    steps += [("wait", 0.3), "space", ("wait", 2.8)]
    record("fxedit", FXEditor(path, player=Player(enabled=False)), (100, 26), steps,
           "hearthglyph fxedit ember-lance.json", fps=12)


def arena_bot(sc) -> None:
    """Plays Ember Arena well enough to watch: heal low, burn crowds, hit weaknesses."""
    if sc.stage != "play" or sc.cooldown > 0:
        return
    foes = [f for f in sc.foes if f.alive]
    if sc.hp < 60 and sc.mp >= 4:
        sc.cast(5)
        return
    if len(foes) >= 4 and sc.mp >= 10:
        sc.cast(4)
        return
    if not foes:
        return
    f = min(foes, key=lambda f: f.x)
    if sc.mp < 14 and f.x > sc.wall + 25:                     # save MP while they're far off
        return
    if f.lane != sc.mage.lane:
        sc.mage.lane += 1 if f.lane > sc.mage.lane else -1
        sc.cooldown = 0.12
        return

    def worth(i: int) -> float:
        sp = sc.spells[i]
        k = sc.affinity(f, sp.element) * (2 if sp.element == "holy" and f.key in ("skeleton", "shade", "wraith")
                                          else 1)
        return k - sp.mp * 0.01
    best = max(range(4), key=worth)
    if sc.mp >= sc.spells[best].mp:
        sc.cast(best)


def clip_arena() -> None:
    """Ember Arena in wave three, played by a bot."""
    from hearthglyph.games.arena import MAX_MP, ArenaScene
    from hearthglyph.term.sound import Player
    sc = ArenaScene(seed=5, scores=None, sounds=Player(enabled=False))
    update = sc.update

    def playing(dt: float) -> None:
        arena_bot(sc)
        update(dt)
    sc.update = playing                                       # type: ignore[method-assign]

    def warm_up(app: App) -> None:                            # waves one and two, unrecorded
        while (sc.wave < 3 or len(sc.foes) < 5) and sc.stage == "play":
            app.step(dt=1 / 12)
        sc.mp = MAX_MP
    record("arena", sc, (90, 24), [("wait", 12.0)], "hearthglyph arena", fps=12, setup=warm_up)


def clip_ui() -> None:
    """UI 2.0 in the notepad: the menus, then a card dragged across the task board."""
    from hearthglyph.bench.ui_ui import NotepadScene
    from hearthglyph.term.keys import Mouse
    probe = NotepadScene()                                   # where the board's lists land, at this size
    papp = App(probe, headless=(100, 28))
    papp.step(dt=0)
    probe.open_board()
    papp.step(dt=0)
    r, d = (lst._rows for lst in probe.desk.focused.content.lists[:2])
    path = [Mouse(r.x + 3, r.y + 1, "left", "press"), Mouse(r.x + 3, r.y + 2, "left", "drag")]
    path += [Mouse(r.x + 3 + (d.x - r.x) * k // 6, r.y + 2, "left", "drag") for k in range(1, 7)]
    path += [Mouse(d.x + 3, d.y + 1, "left", "drag")]
    sc = NotepadScene()
    steps: list = [("wait", 0.8), "f10", ("wait", 0.9), "right", ("wait", 0.7), "right", ("wait", 0.7),
                   "down", ("wait", 0.6), "escape", ("wait", 0.3), ("call", lambda app: sc.open_board()),
                   ("wait", 0.8)]
    for ev in path:
        steps += [ev, ("wait", 0.15)]
    steps += [("wait", 0.4), Mouse(d.x + 3, d.y + 1, "left", "release"), ("wait", 1.4)]
    record("ui", sc, (100, 28), steps, "hearthglyph ui", fps=12)


def clip_sectors() -> None:
    """First person: up the keep's steps to the landing, a look at the courtyard sky."""
    from hearthglyph.bench.sectors_ui import SectorsScene
    sc = SectorsScene(mode="octant")
    steps: list = [("wait", 0.8)]
    steps += [k for _ in range(28) for k in ("up", ("wait", 0.12))]       # across the hall and up the steps
    steps += [k for _ in range(2) for k in ("r", ("wait", 0.12))]          # a look up
    steps += [k for _ in range(12) for k in ("up", ("wait", 0.12))]        # onto the landing, the courtyard ahead
    steps += [("wait", 0.8), "2", ("wait", 0.3)]
    steps += [k for _ in range(14) for k in ("up", ("wait", 0.12))]        # the dungeon
    steps += [("wait", 0.6)]
    record("sectors", sc, (100, 28), steps, "hearthglyph sectors", fps=12)


def clip_retro() -> None:
    from hearthglyph.bench.retro_ui import RetroScene
    record("retro", RetroScene(mode="octant"), (100, 26),
           [("wait", 2.4), "3", ("wait", 1.6), "5", ("wait", 1.6), "6", ("wait", 1.6)], "hearthglyph retro", fps=12)


def clip_cyber() -> None:
    from hearthglyph.bench.cyber_ui import CyberScene
    record("cyber", CyberScene(), (100, 26), [("wait", 2.6), "3", ("wait", 1.8), "4", ("wait", 1.8)],
           "hearthglyph cyber", fps=12)


def clip_steampunk() -> None:
    from hearthglyph.bench.steampunk_ui import SteampunkScene
    record("steampunk", SteampunkScene(mode="octant"), (100, 26), [("wait", 2.4), "2", ("wait", 2.0), "3", ("wait", 1.8)],
           "hearthglyph steampunk", fps=12)


def clip_weather() -> None:
    from hearthglyph.bench.weather_ui import WeatherScene
    from hearthglyph.term.sound import Player
    record("weather", WeatherScene(sounds=Player(enabled=False)), (100, 26),
           [("wait", 1.6), "3", ("wait", 1.8), "5", ("wait", 1.8)], "hearthglyph weather", fps=12)


def clip_bigtext() -> None:
    from hearthglyph.bench.bigtext_ui import BigTextScene
    record("bigtext", BigTextScene(mode="octant"), (100, 26), [("wait", 2.4), "2", ("wait", 3.2)],
           "hearthglyph bigtext", fps=12)


def crawl_bot(sc, dt: float) -> None:
    """One step of a player for Ember Crypt: fight what's in sight (back off from big ones and
    cast), else head for the key (round locked doors), then the way out, up only by lifts."""
    import math

    from hearthglyph.engine.crawl import can_see
    d, you = sc.dungeon, sc.you
    lifts = {s for tag in d.lifts for s in d.level.tagged(tag)}
    locked = {p for door in d.doors.values() if door["key"] for p in door["cells"]}

    def face(x: float, y: float) -> float:
        want = math.degrees(math.atan2(x - you.x, -(y - you.y))) % 360
        diff = (want - you.angle + 540) % 360 - 180
        you.turn(max(-270 * dt, min(270 * dt, diff)))
        return abs(diff)
    foes = [c for c in sc.creatures if c.alive and math.hypot(c.x - you.x, c.y - you.y) < 9
            and can_see(d.level, (you.x, you.y, you.z + 1.4), (c.x, c.y, c.z), you.sector)]
    if foes:
        c = min(foes, key=lambda c: math.hypot(c.x - you.x, c.y - you.y))
        far = math.hypot(c.x - you.x, c.y - you.y)
        if face(c.x, c.y) < 12:
            if c.kind.hp > 50 and far < c.kind.reach + 1.2 and sc.embers >= sc.bolt_cost:
                you.walk(-4.8 * dt, 0)
                sc.bolt()
            elif far < 1.9:
                sc.strike()
            elif sc.embers >= sc.bolt_cost:
                sc.bolt()
            elif far > 2.0 and c.kind.hp <= 50:
                you.walk(3.0 * dt, 0)
        return
    keys = [k for k in d.keys if k.visible]
    goal = d.cell_of(keys[0].x, keys[0].y) if keys else next(c for c, s in d.cells.items() if s == d.exits[0])
    ok = (lambda n: n not in locked) if keys else (lambda n: True)

    def floor(c):
        return 0.0 if d.cells[c] in lifts else d.level.sectors[d.cells[c]].floor
    here = d.cell_of(you.x, you.y)
    prev, todo = {here: None}, [here]
    for cell in todo:
        for n in ((cell[0] + 1, cell[1]), (cell[0] - 1, cell[1]), (cell[0], cell[1] + 1), (cell[0], cell[1] - 1)):
            if n in d.cells and n not in prev and ok(n) and (floor(n) - floor(cell) <= 0.6 or d.cells[cell] in lifts):
                prev[n] = cell
                todo.append(n)
    if goal not in prev:
        return
    step = goal
    while prev.get(step) not in (None, here):
        step = prev[step]
    if face(*d.centre(*step)) < 30 and not you.walk(3.9 * dt, 0):
        you.walk(1.5 * dt, 3.0 * dt)
    sc.machines.use(you, keys=sc.keys)


def clip_crypt() -> None:
    """Ember Crypt: the Warden's Hall, with the key in hand, through the hall past the Warden."""
    from hearthglyph.engine import Stats
    from hearthglyph.games.crypt import EmberCrypt
    from hearthglyph.term.sound import Player
    sc = EmberCrypt(start=2, stats=Stats("crypt", save=False), save=False, mode="quadrant",
                    sounds=Player(enabled=False))
    update = sc.update

    def playing(dt: float) -> None:
        crawl_bot(sc, dt)
        update(dt)
    sc.update = playing                                       # type: ignore[method-assign]

    def warm_up(app: App) -> None:                            # to the key and back to the courtyard, unrecorded
        while not sc.keys and not sc.dead:
            app.step(dt=1 / 12)
        while sc.dungeon.cell_of(sc.you.x, sc.you.y)[1] < 5 and not sc.dead:     # the courtyard, near the hall
            app.step(dt=1 / 12)
        sc.hp, sc.embers = sc.hp_max, float(sc.embers_max)
    record("crypt", sc, (90, 26), [("wait", 30.0)], "hearthglyph crypt", fps=10, setup=warm_up,
           until=lambda: sc.finished)


def clip_dungeonedit() -> None:
    """The dungeon editor: the view from inside as the cursor moves and turns, some water painted,
    then played from the cursor."""
    from hearthglyph.games import crypt
    ed = crypt.editor(Path(tempfile.mkdtemp()) / "my-crypt.txt")
    ed.mode = "octant"
    script: list = [("wait", 0.6), "ctrl+p", ("wait", 0.4)] + typed("cellar", 0.08) + [("wait", 0.4), "enter",
                                                                                       ("wait", 0.8)]
    for k in ["down", "right"] * 3 + ["right"] * 4:
        script += [k, ("wait", 0.18)]
    script += ["v", ("wait", 0.7), "v", ("wait", 0.7)]
    script += ["9", ("wait", 0.3), "r", ("wait", 0.2)] + ["right", "right", "down"] + ["space", ("wait", 1.0)]
    script += ["V", ("wait", 0.6), "up", ("wait", 0.2), "f6", ("wait", 0.6)]
    script += [k for _ in range(14) for k in ("up", ("wait", 0.1))]
    script += [k for _ in range(6) for k in ("right", ("wait", 0.1))] + [("wait", 0.5), "escape", ("wait", 1.0)]
    record("dungeonedit", ed, (110, 28), script, "hearthglyph dungeonedit my-crypt.txt", fps=12)


def clip_duel() -> None:
    """Ember Duel: Kindle and Pip in the Ember Mine, the computer playing both, from the first call."""
    from hearthglyph.engine.versus import VersusScene
    from hearthglyph.games.duel import fighters, stages
    roster, places = fighters(), stages()
    sc = VersusScene(roster[0], roster[2], level=6, left_level=6, stage=places[1], mode="quadrant", seed=3)
    record("duel", sc, (96, 28), [("wait", 12.0)], "hearthglyph duel", fps=12)


def clip_online() -> None:
    """Ember Duel online: both players' screens side by side, choosing together, then the fight."""
    from PIL import Image

    from hearthglyph.engine.online import OnlineSelect
    from hearthglyph.engine.versus import Cpu
    from hearthglyph.games.duel import fighters, stages
    from hearthglyph.term.link import Link
    now, fps, size = [0.0], 12, (68, 24)
    host = Link.host(0, "k", "127.0.0.1", clock=lambda: now[0])
    links = [host, Link.join("127.0.0.1", "k", host.port, clock=lambda: now[0])]
    while not links[0].state == links[1].state == "open":
        for link in links:
            link.poll()
        now[0] += 0.01
    for i, link in enumerate(links):
        link.spoil(delay=20, seed=i)
    apps = [App(OnlineSelect(link, me, name, fighters(), stages(), mode="quadrant", seed=5), headless=size)
            for me, (link, name) in enumerate(zip(links, ("Ada", "Sam")))]
    painters = [Painter(*size, "hearthglyph duel --host"), Painter(*size, "hearthglyph duel --join 192.168.1.20 --key …")]
    frames = []

    def shoot(seconds: float) -> None:
        for _ in range(round(seconds * fps)):
            for _ in range(60 // fps):
                for app in apps:
                    app.step(dt=1 / 60)
                now[0] += 1 / 60
            shots = [p.paint(app.screen.front) for p, app in zip(painters, apps)]
            both = Image.new("RGB", (shots[0].width * 2 + 8, shots[0].height), (0, 0, 0))
            both.paste(shots[0], (0, 0))
            both.paste(shots[1], (shots[0].width + 8, 0))
            frames.append(both)

    shoot(0.5)
    for who, key, seconds in ((1, "right", 0.4), (0, "right", 0.4), (1, "right", 0.4), (1, "z", 0.4), (0, "z", 0.6),
                              (0, "right", 0.6), (0, "z", 0.4)):
        apps[who].feed(key)
        shoot(seconds)
    for me, app in enumerate(apps):                       # each computer plays its own side
        app.scene.cpus[me] = Cpu(me, 6, seed=me + 4)
    shoot(11.0)
    for link in links:
        link.close()
    if _COLLECT is not None:
        _COLLECT.append((frames, fps))
        return
    save(frames, OUT / "online.gif", fps)
    print(f"docs/images/online.gif  {len(frames)} frames, {(OUT / 'online.gif').stat().st_size // 1024} KiB")


def clip_moveedit() -> None:
    """The move editor: the kick stepped through frame by frame, its hit box moved and widened, played."""
    from hearthglyph.bench.moveedit import MoveEditor
    ed = MoveEditor(mode="quadrant")
    script: list = [("wait", 0.6), "down", ("wait", 0.5)]
    script += [k for _ in range(10) for k in (".", ("wait", 0.15))]
    script += ["tab", ("wait", 0.3), "right", ("wait", 0.3), "right", ("wait", 0.5), "tab", ("wait", 0.3)]
    script += [k for k in ("right", "right", "]", "]", "]", "up") for k in (k, ("wait", 0.25))]
    script += ["space", ("wait", 2.5)]
    record("moveedit", ed, (110, 30), script, "hearthglyph moveedit", fps=12)


def clip_training() -> None:
    """Training: boxes on, the dummy blocking, a jab into a kick, an overhead, then a sweep."""
    from hearthglyph.engine.training import TrainingScene
    from hearthglyph.games.duel import fighters, stages
    roster = fighters()
    sc = TrainingScene(roster[0], roster[3], stage=stages()[0], mode="quadrant", seed=1)

    def close(app: App) -> None:
        you, it = sc.match.fighters
        you.x = it.x - 28
    script: list = [("call", close), "b", ("wait", 0.4), "1", "1", ("wait", 0.6), "z", ("wait", 0.08), "x",
                    ("wait", 1.2), "1", ("wait", 0.3), "right", "c", ("wait", 1.4), "down", "x", ("wait", 1.6)]
    record("training", sc, (96, 28), script, "hearthglyph training", fps=12)


def delve_step(run) -> None:
    """One turn of a simple player: wear better things, drink when low, fight what's next to
    you, pick things up, then head for the stairs (down, or up with the prize)."""
    from hearthglyph.engine.paths import DijkstraMap
    from hearthglyph.engine.rogue import SLOTS
    h, f = run.hero, run.floor
    score = lambda t: sum(t.stats.values()) if t else -1          # noqa: E731
    for i, t in enumerate(h.pack):
        slot = SLOTS.get(t.base.kind)
        if slot and t is not h.worn.get(slot) and score(t) > score(h.worn.get(slot)):
            run.act("use", i)
            return
    if h.hp * 3 < h.max_hp:
        for i, t in enumerate(h.pack):
            if t.base.kind == "potion":
                run.act("use", i)
                return
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        if f.actor_at(h.at[0] + dx, h.at[1] + dy):
            run.act("move", dx, dy)
            return
    if f.items.get(h.at) and len(h.pack) < 18:
        run.act("get")
        return
    goal = f.up if run.carrying_prize() else (f.down or f.map.exit)
    if h.at == goal:
        run.act("up" if run.carrying_prize() else "down")
        return
    seen = [c for c in f.items if f.vision.is_visible(*c) and len(h.pack) < 18]
    people = {p.at for p in run.life.people} if run.depth == 0 and run.life else set()
    nxt = DijkstraMap(f.grid, seen or [goal]).step(*h.at, blocked=people)
    if nxt is None:
        run.act("wait")
    else:
        run.act("move", nxt[0] - h.at[0], nxt[1] - h.at[1])


def clip_delve() -> None:
    """Ember Delve: a moment in the town, then the first floor, played turn by turn."""
    from hearthglyph.engine import Stats
    from hearthglyph.games.delve import DelveScene
    sc = DelveScene(1, stats=Stats("delve", save=False), save=False)

    def down(app: App) -> None:                               # to the well, unrecorded
        run = sc.run
        run.hero.at = run.floor.down
        run.act("down")
    script: list = [("wait", 1.5), ("call", down), ("wait", 0.5)]
    script += [k for _ in range(110) for k in (("call", lambda app: delve_step(sc.run)), ("wait", 0.1))]
    record("delve", sc, (100, 30), script + [("wait", 1.0)], "hearthglyph delve", fps=10)


def clip_monsteredit() -> None:
    """The monster editor: the Cinder Warden's attack lowered and raised as the odds of beating it
    swing from sure to hopeless, then a goblin tried in a real fight."""
    from hearthglyph.bench.monsteredit import MonsterEditor
    here = os.getcwd()
    os.chdir(tempfile.mkdtemp())                              # (a plain "monsters.json" in the title)
    try:
        _monsteredit(MonsterEditor("monsters.json"))
    finally:
        os.chdir(here)


def _monsteredit(ed) -> None:
    script: list = [("wait", 0.8)] + [k for k in ("down",) * 6 for k in (k, ("wait", 0.15))]
    script += ["right", ("wait", 0.4)] + [k for k in ("down",) * 5 for k in (k, ("wait", 0.12))]
    script += [k for k in ("left",) * 4 for k in (k, ("wait", 0.5))]
    script += [k for k in ("right",) * 8 for k in (k, ("wait", 0.5))]
    script += [("wait", 0.6), "escape", ("wait", 0.3)] + [k for k in ("up",) * 3 for k in (k, ("wait", 0.15))]
    script += ["g", ("wait", 1.0)]
    script += [k for k in ("right", "right", "right", "left", "right", "right") for k in (k, ("wait", 0.35))]
    script += [("wait", 0.6), "escape", ("wait", 0.8)]
    record("monsteredit", ed, (110, 30), script, "hearthglyph monsteredit monsters.json", fps=10)


def clip_genlab() -> None:
    """The generator lab: rooms, caves, terrain and wave function collapse, a few seeds each."""
    from hearthglyph.bench.genlab import GenLab
    script: list = [("wait", 1.0), "space", ("wait", 0.9), "p", ("wait", 1.2), "p"]
    for kind in ("2", "3", "4"):
        script += [kind, ("wait", 1.1), "space", ("wait", 1.1)]
    record("genlab", GenLab(seed=4), (110, 30), script + [("wait", 0.6)], "hearthglyph genlab", fps=10)


def clip_minds() -> None:
    """The minds gallery: guards on behaviour trees patrolling, chasing and searching, their trees
    lit as they think; then goblins weighing their choices."""
    from hearthglyph.bench.minds_ui import MindsScene
    from hearthglyph.term.fov import line_of_sight
    sc = MindsScene(seed=3)

    def near_a_guard(app: App) -> None:                        # step into the first guard's sight
        g = sc.creatures[0]
        spots = [c for c in sc.g.cells() if 4 <= abs(c[0] - g.at[0]) + abs(c[1] - g.at[1]) <= 6
                 and line_of_sight(c, g.at, sc.opaque)]
        sc.you = min(spots, key=lambda c: (c[0], c[1]))
        sc.chosen = 0
    def hit_back(app: App) -> None:                            # strike the guard if it's next to you
        g = sc.creatures[0]
        dx, dy = g.at[0] - sc.you[0], g.at[1] - sc.you[1]
        if g.alive and abs(dx) + abs(dy) == 1:
            sc.move_you(dx, dy)
    script: list = [("wait", 0.5), "t", ("wait", 2.0), ("call", near_a_guard), ("wait", 2.6)]
    script += [k for _ in range(3) for k in (("call", hit_back), ("wait", 0.35))]
    script += [("wait", 3.0), "2", ("wait", 5.0)]
    record("minds", sc, (110, 30), script, "hearthglyph minds", fps=10)


def clip_deep() -> None:
    """Ashen Deep's first floor: down the cave with a lantern, a sign read through a see-through
    box, then on into the dark."""
    from hearthglyph.realm.ui import Adventure, ExploreScene, SayScene
    adv = Adventure(7)
    adv.area_key = "deep1"
    adv.pos = next(p for (k, p) in adv.world.links if k == "deep1")
    sc = ExploreScene(adv, prefs={"autosave": False})

    def sign(app: App) -> None:
        app.push(SayScene([("", "THE ASHEN DEEP\n\nTurn back.\n\n(Someone has scratched underneath: "
                                 "'bring a lantern')")], adv.area))
    steps: list = [("wait", 0.8), ("call", sign), ("wait", 2.2), "enter", ("wait", 0.4)]
    path = adv.area.map.path(adv.pos, max((c for c in adv.area.map.cells() if adv.area.map.walkable(*c)),
                                          key=lambda c: adv.area.map.flood(adv.pos).get(c, -1)))
    here = adv.pos
    for cell in path[:22]:
        d = cell - here
        steps += [{(1, 0): "right", (-1, 0): "left", (0, 1): "down", (0, -1): "up"}[(d.x, d.y)], ("wait", 0.22)]
        here = cell
    record("realm-deep", sc, (100, 30), steps + [("wait", 0.8)], "hearthglyph realm", fps=12)


TOURS = {
    "tour-apps": [("showcase", 0, 3.5), ("palette", 0.4, 5.0), ("ui", 0.5, 7.0)],
    "tour-pictures": [("particles", 2.6, 4.0), ("retro", 0.2, 3.6), ("cyber", 0.2, 3.4), ("steampunk", 0.2, 3.4),
                      ("weather", 1.4, 3.4), ("bigtext", 2.2, 3.2), ("space3d", 4.0, 4.5)],
    "tour-games": [("cards", 0, 4.0), ("battle", 2.0, 5.0), ("climb", 2.0, 4.5), ("arena", 2.0, 4.0),
                   ("crypt", 1.0, 6.0), ("duel", 2.5, 6.0), ("online", 3.6, 7.0), ("delve", 2.0, 6.0), ("hold", 3.0, 7.0),
                   ("front", 2.0, 7.0), ("banners", 4.5, 7.0), ("beat", 3.0, 6.0),
                   ("fall", 1.6, 4.5), ("hearth", 0.8, 5.0), ("drive", 2.5, 4.5), ("wing", 4.0, 4.5),
                   ("talos", 4.0, 6.0), ("moor", 3.0, 7.0), ("northdeep", 1.0, 6.0)],
    "tour-workshops": [("mapedit", 0.5, 5.0), ("spriteedit", 1.0, 5.0), ("leveledit", 0.5, 5.0),
                       ("dungeonedit", 2.5, 6.0), ("fxedit", 0.5, 5.0), ("moveedit", 1.0, 5.0),
                       ("monsteredit", 2.8, 5.0), ("worldedit", 0.5, 5.0), ("armouryedit", 2.5, 5.0),
                       ("rtsmap", 1.0, 5.0), ("unitedit", 0.5, 5.0), ("tacticsmap", 0.5, 5.0),
                       ("jobedit", 0.5, 4.0), ("tracker", 0.5, 5.0), ("sequencer", 1.2, 4.5),
                       ("sounds", 0.5, 4.0), ("voices", 0.4, 4.0), ("adventure", 0.5, 4.0),
                       ("storyedit", 1.0, 5.5)],
    "tour-tools": [("view", 0.2, 3.5), ("decode", -3.5, 3.5), ("url", -4.5, 4.5), ("dns", -4.0, 4.0),
                   ("pcap", -4.0, 4.0), ("scan", 1.8, 6.5), ("firewall", 9.2, 6.5), ("logs", 23.0, 6.3), ("alerts", 2.6, 7.6), ("netwatch", 1.0, 4.0)],
}
"""Each README section's GIF: a few seconds of several clips, one after another, as (clip, start,
seconds); a start below 0 counts back from the clip's end."""
TOUR_FPS = 10
TOUR_WIDTH = 1014                                          # wider clips are made to fit


def tour(name: str) -> None:
    """Record the clips of one tour and join them, each centred on a frame the size of the biggest."""
    global _COLLECT
    from PIL import Image
    parts = []
    for clip, start, seconds in TOURS[name]:
        _COLLECT = []
        try:
            CLIPS[clip]()
        finally:
            got, _COLLECT = _COLLECT, None
        frames, fps = got[-1]
        if start < 0:
            start = max(0.0, len(frames) / fps + start)
        picked = []
        for k in range(round(seconds * TOUR_FPS)):
            i = round((start + k / TOUR_FPS) * fps)
            if i >= len(frames):
                break
            f = frames[i]
            if f.width > TOUR_WIDTH * 1.05:                  # a little over is let be: shrinking it would only blur it
                f = f.resize((TOUR_WIDTH, round(f.height * TOUR_WIDTH / f.width)), Image.Resampling.LANCZOS)
            picked.append(f)
        parts.append(picked)
    w = max(f.width for part in parts for f in part)
    h = max(f.height for part in parts for f in part)
    back = Painter(1, 1).bg0
    out = []
    for part in parts:
        for f in part:
            canvas = Image.new("RGB", (w, h), back)
            canvas.paste(f, ((w - f.width) // 2, (h - f.height) // 2))
            out.append(canvas)
    path = OUT / f"{name}.gif"
    save(out, path, TOUR_FPS)
    print(f"docs/images/{name}.gif  {len(out)} frames, {path.stat().st_size // 1024} KiB")


def hold_bot(g, state: dict) -> None:
    """One frame of a player for Ember Hold: fight what's in sight (the crossbow once it's carried),
    else walk on to the next of ``state["goals"]``, turning no faster than a person would."""
    import math

    from hearthglyph.engine.math3d import Vec3
    from hearthglyph.engine.shoot3d import Trail3D
    b, you = g.battle, g.you
    b.health = b.most_health                                   # the clip shows the way, not a death
    if "way" not in state:
        state["way"] = Trail3D(g.world, reach=110)

    def face(yaw: float) -> bool:
        turn = (yaw - you.yaw + 180) % 360 - 180
        you.yaw += max(-9.0, min(9.0, turn))
        return abs(turn) < 12
    foes = [f for f in b.foes if f.alive and f.middle.distance(you.eyes) < 16 and g.world.sees(you.eyes, f.middle)]
    if foes:
        look = min(foes, key=lambda f: f.middle.distance(you.eyes)).middle - you.eyes
        if face(math.degrees(math.atan2(look.x, -look.z))):
            shoot = "crossbow" in b.weapons and (b.ammo.get("bolts") or b.loaded.get("crossbow"))
            b.choose(b.weapons.index("crossbow") if shoot else 0)
            b.fire(look)
        if b.weapon.way == "swing" and look.length > 1.9:
            you.walk(0.12)
        return
    goals = state["goals"]
    while goals and Vec3(goals[0][0] - you.at.x, 0, goals[0][2] - you.at.z).length < 0.8:
        goals.pop(0)
    if not goals:
        return
    state["way"].update(goals[0], 300)
    step = (state["way"].onward(you.at) or Vec3(*goals[0])) - you.at
    far = math.hypot(step.x, step.z)
    if far > 0.05 and face(math.degrees(math.atan2(step.x, -step.z))):
        you.move(step.x / far * 0.16, step.z / far * 0.16)


def clip_hold() -> None:
    """Ember Hold: up the Ash Road at dusk, past the village to the crossbow, wolves and wisps on the way."""
    from hearthglyph.games.hold import EmberHold
    from hearthglyph.term.sound import Player
    g = EmberHold(save=False, seed=1, mode="quadrant", sounds=Player(enabled=False))
    state = {"goals": [(0, 0, 26), (6.4, 0, 14.2), (6.8, 0, 2.6), (0, 0, -21)]}
    update = g.update

    def playing(dt: float) -> None:
        hold_bot(g, state)
        update(dt)
    g.update = playing                                        # type: ignore[method-assign]
    record("hold", g, (90, 26), [("wait", 16.0)], "hearthglyph hold", fps=10)


def clip_space3d() -> None:
    """The 3D gallery: the solids turning, textures, lamps round a dark hall, and hills in the haze."""
    from hearthglyph.bench.space3d_ui import Space3DScene
    script: list = [("wait", 2.5), "5", ("wait", 2.5), "6", ("wait", 3.0), "7"]
    script += [("wait", 1.0)] + [k for k in ("left",) * 12 for k in (k, ("wait", 0.15))] + [("wait", 1.0)]
    record("space3d", Space3DScene(mode="quadrant"), (100, 30), script, "hearthglyph 3d", fps=10)


def clip_worldedit() -> None:
    """The 3D level editor on the Lantern Keep: the views as the cross moves, one view big, then played."""
    from hearthglyph.bench.worldedit import WorldEditor
    ed = WorldEditor("lantern-keep", mode="quadrant")
    script: list = [("wait", 1.0)] + [k for k in ("left",) * 6 + ("up",) * 4 for k in (k, ("wait", 0.15))]
    script += ["tab", ("wait", 0.4), "tab", ("wait", 0.4), "tab", ("wait", 0.4), "v", ("wait", 1.2), "v", ("wait", 0.6)]
    script += ["f5", ("wait", 0.8)] + [k for k in ("up",) * 14 for k in (k, ("wait", 0.12))]
    script += [k for k in ("left",) * 6 for k in (k, ("wait", 0.12))] + [("wait", 0.8), "escape", ("wait", 0.8)]
    record("worldedit", ed, (120, 36), script, "hearthglyph worldedit lantern-keep", fps=10)


def clip_armouryedit() -> None:
    """The armoury editor on Ember Hold's: a wolf turning, the sums of each fight, then the arena."""
    from hearthglyph.bench.armouryedit import ArmouryEditor
    from hearthglyph.games.hold import level_files
    here = os.getcwd()
    os.chdir(tempfile.mkdtemp())                              # (a plain "armoury.json" in the title)
    try:
        shutil.copytree(level_files()[0].parent, "hold")
        os.chdir("hold")
        ed = ArmouryEditor("armoury.json", mode="quadrant")
        script: list = [("wait", 1.5), "tab", ("wait", 0.8)] + [k for k in ("down",) * 3 for k in (k, ("wait", 0.6))]
        def fight(app: App) -> None:                          # the arena, played by the same bot as Ember Hold
            arena, state = app.scene, {"goals": []}
            arena.battle.rng = random.Random(7)                   # (the arena isn't seeded)
            update = arena.update

            def playing(dt: float) -> None:
                hold_bot(arena, state)
                update(dt)
            arena.update = playing                            # type: ignore[method-assign]
        script += [("wait", 1.0), "g", ("call", fight), ("wait", 6.0), "escape", ("wait", 0.6)]
        record("armouryedit", ed, (110, 32), script, "hearthglyph armouryedit armoury.json", fps=10)
    finally:
        os.chdir(here)


def _fighting(field, team: int) -> "tuple[float, float] | None":
    """Where the most of ``team``'s units are fighting, or None."""
    busy = [u for u in field.alive() if not u.kind.building and u.order is not None and u.order.kind == "attack"]
    busy = busy or [u for u in field.alive() if not u.kind.building and u.cool > 0 and u.kind.damage > 0]
    if not busy:
        return None
    x = sorted(u.x for u in busy)[len(busy) // 2]
    y = sorted(u.y for u in busy)[len(busy) // 2]
    return (x, y)


def _watched(scene, warm: float, zoom: int, follow: bool = True):
    """Both sides played by the computer, fog off, warmed up unrecorded until there's a fight."""
    def setup(app: App) -> None:
        scene.watch(True)
        scene.say("")
        while scene.field.time < warm or (_fighting(scene.field, 1) is None and scene.field.time < warm + 240):
            app.step(dt=1 / 10)
        scene.set_zoom(zoom)
        at = _fighting(scene.field, 1)
        if at is not None:
            scene.look_at(at)
        scene.say("")
    def look(app: App) -> None:
        at = _fighting(scene.field, 1)
        if follow and at is not None:
            scene.look_at(at)
    return setup, look


def clip_front() -> None:
    """Ember Front: a skirmish on Ashfall up close, both sides played by the computer."""
    from hearthglyph.games.front import maps
    from hearthglyph.bench.rts_ui import RtsScene
    battle = next(m for m in maps() if m.title == "Ashfall")
    scene = RtsScene(make=lambda: battle.field(seed=3), level=4, seed=3, lab=True,
                     title="Ember Front · Ashfall · level 4")
    setup, look = _watched(scene, 150, 3)
    script: list = []
    for _ in range(6):
        script += [("call", look), ("wait", 2.0)]
    record("front", scene, (110, 32), script, "hearthglyph front", fps=10, setup=setup)


def clip_rts() -> None:
    """The strategy lab from afar: two bases built up by the computer, waves crossing the river."""
    from hearthglyph.bench.rts_ui import RtsScene
    scene = RtsScene(level=3, seed=5)
    setup, look = _watched(scene, 240, 1)
    script: list = [("wait", 4.0), "=", ("wait", 3.0), "=", ("call", look), ("wait", 4.0)]
    record("rts", scene, (110, 32), script, "hearthglyph rts", fps=10, setup=setup)


def clip_rtsmap() -> None:
    """The map editor: a lake painted, the west half mirrored onto the east, then played."""
    from hearthglyph.bench.rtsmapedit import RtsMapEditor
    here = os.getcwd()
    os.chdir(tempfile.mkdtemp())
    try:
        ed = RtsMapEditor()
        script: list = [("wait", 1.0), "%", "b", "b"]
        for k in ("left",) * 16 + ("up",) * 6:
            script += [k, ("wait", 0.05)]
        for k in ("enter", "right", "enter", "right", "enter", "down", "enter", "left", "enter", "left", "enter"):
            script += [k, ("wait", 0.15)]
        script += [("wait", 0.8), "m", ("wait", 0.8), "w", ("wait", 2.0), "g", ("wait", 3.0), "q", ("wait", 0.6)]
        record("rtsmap", ed, (110, 32), script, "hearthglyph rtsmap", fps=10)
    finally:
        os.chdir(here)


def clip_unitedit() -> None:
    """The unit editor: down the units with who beats whom, then a trial fight."""
    from hearthglyph.bench.unitedit import UnitEditor
    ed = UnitEditor()
    script: list = [("wait", 1.2)]
    for _ in range(4):
        script += ["down", ("wait", 0.8)]
    script += ["g", ("wait", 0.4), "=", ("wait", 9.0), "q", ("wait", 0.6), "tab", ("wait", 1.2), "tab",
               ("wait", 1.2)]
    record("unitedit", ed, (110, 32), script, "hearthglyph unitedit", fps=10)


def _both_sides(scene) -> Callable[[App], None]:
    """A call for a script: the computer plays the player's side too, when it's their phase."""
    def go(app: App) -> None:
        if scene.mode == "idle":
            scene.mode, scene.ai_wait = "ai", 0.3
    return go


def clip_tactics() -> None:
    """The tactics lab up close: the ford, the white knights against the black, the computer playing
    both sides; the board turned once."""
    from hearthglyph.bench.tactics_ui import TacticsScene
    scene = TacticsScene(seed=3)
    go = _both_sides(scene)
    script: list = []
    for i in range(12):
        script += [("call", go), ("wait", 1.0)]
        if i == 6:
            script += ["t", ("wait", 0.4)]
    record("tactics", scene, (110, 32), script, "hearthglyph tactics", fps=10)


def clip_banners() -> None:
    """Ember Banners: the title, the first battle's briefing, then the ford fought up close."""
    from hearthglyph.engine import Stats
    from hearthglyph.games.banners import BannersMenu
    menu = BannersMenu(stats=Stats("banners", save=False), save=False)
    state: dict = {}

    def fight(app: App) -> None:
        state["scene"] = app.scene.fight()

    def go(app: App) -> None:
        _both_sides(state["scene"])(app)
    script: list = [("wait", 1.5), "enter", ("wait", 2.5), ("call", fight)]
    for _ in range(10):
        script += [("call", go), ("wait", 1.0)]
    record("banners", menu, (110, 32), script, "hearthglyph banners", fps=10)


def clip_tacticsmap() -> None:
    """The battle-map editor: a forest painted, a hill raised, a knight put down as the white hero, then up
    close and turned."""
    from hearthglyph.bench.tacticsmapedit import TacticsMapEditor
    here = os.getcwd()
    os.chdir(tempfile.mkdtemp())
    try:
        ed = TacticsMapEditor()
        script: list = [("wait", 1.0), "T"]
        for k in ("left",) * 3 + ("down",) * 2:
            script += [k, ("wait", 0.05)]
        for k in ("enter", "right", "enter", "down", "enter", "left", "enter"):
            script += [k, ("wait", 0.15)]
        script += ["tab", ("wait", 0.5), "3"]
        for k in ("enter", "right", "enter", "+", "+"):
            script += [k, ("wait", 0.2)]
        script += ["tab", ("wait", 0.5)]
        for k in ("j",) * 9:
            script += [k, ("wait", 0.08)]
        script += ["down", "enter", ("wait", 0.4), "k", ("wait", 0.6), "v", ("wait", 2.5), "r", ("wait", 2.0),
                   "v", ("wait", 0.8)]
        record("tacticsmap", ed, (110, 32), script, "hearthglyph tacticsmap", fps=10)
    finally:
        os.chdir(here)


def clip_jobedit() -> None:
    """The job editor: down the jobs with how each fares against the rest, then a knight made stronger."""
    from hearthglyph.bench.jobedit import JobEditor
    ed = JobEditor()
    script: list = [("wait", 1.2)]
    for _ in range(4):
        script += ["down", ("wait", 0.9)]
    for _ in range(4):
        script += ["up", ("wait", 0.15)]
    script += ["right", ("wait", 0.5)]
    for _ in range(4):
        script += ["down", ("wait", 0.15)]
    for _ in range(3):
        script += ["shift+right", ("wait", 0.6)]
    script += [("wait", 1.5)]
    record("jobedit", ed, (110, 32), script, "hearthglyph jobedit", fps=10)


def clip_tracker() -> None:
    """The tracker: the starter tune played with its play head, a line written on the piano, a copy
    of the pattern in the order."""
    from hearthglyph.bench.tracker import Tracker
    from hearthglyph.term.sound import Player
    now = [0.0]
    ed = Tracker(player=Player(command=lambda p: None, enabled=False), clock=lambda: now[0])

    def tick(app: App) -> None:
        now[0] += 0.1
    script: list = [("wait", 0.8), " "]
    for _ in range(30):
        script += [("call", tick), ("wait", 0.1)]
    script += [" ", ("wait", 0.4), "tab"]
    for k in ("z", "c", "b", "c", "q", "b", "c", "z"):
        script += [k, ("wait", 0.25)]
    script += [("wait", 0.6), "o", ("wait", 0.4), "k", ("wait", 0.8), "o", ("wait", 0.6), "0", ("wait", 0.3), "0",
               ("wait", 1.0)]
    record("tracker", ed, (110, 32), script, "hearthglyph tracker", fps=10)


def clip_beat() -> None:
    """Ember Beat: the march on normal, played by a steady hand: perfect after perfect, the combo
    climbing, the line throbbing on the beat, the spectrum beside it."""
    from hearthglyph.games.beat import BeatScene, LEAD_IN
    from hearthglyph.term.music import Music
    from hearthglyph.term.sound import Player
    now = [0.0]
    music = Music(Player(command=lambda p: None, enabled=True), clock=lambda: now[0])
    scene = BeatScene("march", "normal", music, folder=OUT / ".beat")
    fps = 15
    pressed: set = set()

    def tick(app: App) -> None:
        if scene.started:
            now[0] += 1 / fps
        for i, n in enumerate(scene.notes):
            if i not in pressed and scene.started and n.at <= scene.now() + 0.02:
                pressed.add(i)
                app.feed("dfjk"[n.lane])
    script: list = []
    for _ in range(round((LEAD_IN + 9) * fps)):
        script += [("call", tick), ("wait", 1 / fps)]
    record("beat", scene, (80, 26), script, "hearthglyph beat", fps=fps)


def clip_sequencer() -> None:
    """The step sequencer: a random beat, played with the head running along it, a kick and a lead
    note added as it goes."""
    from hearthglyph.bench.sequencer import Sequencer
    from hearthglyph.term.music import Music
    from hearthglyph.term.sound import Player
    now = [0.0]
    seq = Sequencer(music=Music(Player(command=lambda p: None, enabled=True), clock=lambda: now[0]), seed=3)

    def tick(app: App) -> None:
        now[0] += 0.1
    script: list = [("wait", 0.6), "r", ("wait", 0.6), "enter"]
    for _ in range(24):
        script += [("call", tick), ("wait", 0.1)]
    for k in ("down", "down", "down", "down", "down", "right", "right", "space", "right", "right", "space", "]"):
        script += [k, ("call", tick), ("wait", 0.1)]
    for _ in range(24):
        script += [("call", tick), ("wait", 0.1)]
    record("sequencer", seq, (96, 14), script, "hearthglyph sequencer", fps=10)


def clip_voices() -> None:
    """The voice lab: the guard's line typed out with each speaker's blips."""
    from hearthglyph.bench.voicelab import VoiceLab
    from hearthglyph.term.sound import Player
    lab = VoiceLab(player=Player(command=lambda p: None, enabled=True))
    script: list = [("wait", 0.5), "enter", ("wait", 2.4), "right", "right", "enter", ("wait", 2.4), "right",
                    "right", "right", "enter", ("wait", 2.6)]
    record("voices", lab, (80, 14), script, "hearthglyph voices", fps=10)


def clip_sounds() -> None:
    """The sound maker: random coins, lasers and aliens rolled, each with its wave and spectrum, and
    a setting changed by ear."""
    from hearthglyph.bench.soundmaker import SoundMaker
    from hearthglyph.term.sound import Player
    maker = SoundMaker(player=Player(command=lambda p: None, enabled=True), seed=5)
    script: list = [("wait", 0.6)]
    for k in ("2", "8", "9", "6"):
        script += [k, ("wait", 0.9)]
    for _ in range(6):
        script += ["right", ("wait", 0.15)]
    script += [("wait", 0.8)]
    record("sounds", maker, (100, 30), script, "hearthglyph sounds", fps=10)


def clip_fall() -> None:
    """Ember Fall: a stack nearly full, pieces landing with a flare, two rows burning away, a
    cinder going off and what's left settling."""
    from hearthglyph.games.fall import HEIGHT, HIDDEN, SHAPES, WIDTH, Cell, FallScene, Piece
    scene = FallScene(seed=11, folder=OUT / ".fall", music=False)
    g = scene.game
    rng = random.Random(4)
    colours = [c for _, _, c in SHAPES.values()]
    bottom = HEIGHT + HIDDEN - 1
    for y in range(bottom - 5, bottom + 1):
        for x in range(WIDTH):
            full = y >= bottom - 1
            if (full and x != 9) or (not full and rng.random() < 0.55 and x < 8):
                g.board[y][x] = Cell(rng.choice(colours), cinder=(full and x == 3 and y == bottom))
    g.queue = [Piece("spar"), Piece("fork"), Piece("hook")] + g.queue
    g.piece = Piece("log", x=4, y=2)

    def put(kind, x, turn=0):
        def go(app: App) -> None:
            g.piece = Piece(kind, turn=turn, x=x, y=2)
        return go
    script: list = [("wait", 0.8), "left", ("wait", 0.2), "left", ("wait", 0.3), "space", ("wait", 0.9),
                    ("call", put("spar", 7, 1)), ("wait", 0.6), "space", ("wait", 2.4),
                    ("call", put("fork", 3)), ("wait", 0.5), "up", ("wait", 0.4), "space", ("wait", 1.4)]
    record("fall", scene, (60, 25), script, "hearthglyph fall", fps=12)


def clip_hearth() -> None:
    """Ember Hearth: a brand in the bottom row, moves found and made, lines burning, the brand
    taking its row, pieces tumbling and the hearth filling."""
    from hearthglyph.games.hearth import Gem, HearthScene
    scene = HearthScene(seed=5, folder=OUT / ".hearth", music=False)
    g = scene.game
    g.heat = 44
    g.board[7][3] = Gem(g.board[7][3].kind, "brand-row")

    def move(app: App) -> None:
        if g.state == "idle" and g.hint():
            a, b = g.hint()
            scene.cursor = b
            g.swap(a, b)
    script: list = [("wait", 0.8)]
    for _ in range(5):
        script += [("call", move), ("wait", 1.6)]
    record("hearth", scene, (76, 21), script, "hearthglyph hearth", fps=12)


def clip_drive() -> None:
    """Ember Drive: the black car through bends and over a hill at night, passing cars, the kindle
    filling and burning for a boost."""
    from hearthglyph.games.drive import DriveScene
    scene = DriveScene(seed=3, folder=OUT / ".drive", music=False)
    g = scene.game
    g.state, g.clock = "racing", 0.0
    g.car.speed = g.car.max_speed * 0.8
    g.kindle = 0.75
    L = g.road.segment_length

    def lane() -> float:                       # the lane with no car close ahead, nearest first
        ahead = [r.x for r in g.rivals if (r.z - g.car.z) % g.road.length < L * 12]
        lanes = sorted((-0.55, 0.0, 0.55), key=lambda x: abs(x - g.car.x))
        return next((x for x in lanes if all(abs(x - a) > 0.4 for a in ahead)), lanes[0])

    def held(name: str) -> bool:               # a driver who keeps to a clear lane
        want = lane() - g.car.x + g.road.segment_at(g.car.z).curve * 0.03
        return (name == "right" and want > 0.06) or (name == "left" and want < -0.06)
    scene.held = held

    def burn(app: App) -> None:
        g.kindle = 1.0
        g.burn()
        scene._said("boost")
    record("drive", scene, (80, 24), [("wait", 3.0), ("call", burn), ("wait", 4.0)], "hearthglyph drive", fps=12)


def clip_wing() -> None:
    """Ember Wing: the ship with three red lasers against a warden firing back, until it falls."""
    from hearthglyph.games.wing import BOSS_EVERY, WingScene
    scene = WingScene(seed=2, folder=OUT / ".wing", music=False)
    g = scene.game
    g.wave, g.power, g.pause = BOSS_EVERY - 1, 3, 0.2

    def held(name: str) -> bool:               # a pilot under the target, out of the embers' way
        foe = g.foes[0] if g.foes else None
        want = foe.x if foe else g.x
        near = [s for s in g.shots if not s.mine and 0 < g.y - s.y < 18 and abs(s.x - g.x) < 5]
        if near:
            want = g.x + (6 if near[0].x < g.x else -6)
        return (name == "right" and want > g.x + 1) or (name == "left" and want < g.x - 1)
    scene.held = held

    def finish(app: App) -> None:
        if g.foes:
            g.foes[0].hp = 1
    record("wing", scene, (60, 26), [("wait", 6.0), ("call", finish), ("wait", 2.5)], "hearthglyph wing", fps=12)


def clip_talos() -> None:
    """Hearth Kingdom: Lady Talos: the alarm at Helms Gate, Halloran's report, then Vlad on the
    speakers at the breach, his knights' eyes burning her stolen pink."""
    from hearthglyph.games.talos import TalosScene
    scene = TalosScene(folder=OUT / ".talos", music=False)

    def jump(scene_name: str, lines: int):
        def go(app: App) -> None:
            r = scene.reading
            r.current = None
            r._goto(scene_name)
            for _ in range(lines):
                r.next()
            scene.shown_chars = 0.0
            scene._cues()
        return go
    script: list = [("wait", 2.2), "enter", ("wait", 0.6), "enter", ("wait", 2.4), "enter", ("wait", 2.6),
                    ("call", jump("voice", 3)), ("wait", 2.0), "enter", ("wait", 1.6), "enter", ("wait", 2.6)]
    record("talos", scene, (84, 26), script, "hearthglyph talos", fps=12)


def clip_moor() -> None:
    """Lady Talos: Into the Moor: the march begun, the first fight, a look along the hand at the
    cards drawn large, Tourmaline Strike aimed at the archer, the shield raised, and the void's
    turn."""
    import tempfile
    from hearthglyph.games.moor import MoorScene
    scene = MoorScene(seed=0, folder=tempfile.mkdtemp(), music=False, mode="quadrant")   # it keeps the climb
    script: list = [("wait", 2.0), "enter", ("wait", 1.6), "enter", ("wait", 1.4), "right", ("wait", 0.9),
                    "right", ("wait", 0.9), "left", "left", ("wait", 1.0), "enter", ("wait", 0.6), "right",
                    ("wait", 0.6), "enter", ("wait", 1.6), "enter", ("wait", 1.2), "e", ("wait", 3.2)]
    record("moor", scene, (92, 28), script, "hearthglyph moor", fps=8)


def clip_northdeep() -> None:
    """Lady Talos: The Northern Deep: down the Descent and into the Glass Gallery, a soldier struck
    down, a leap to the ledges, then the Void Warden at his gate."""
    import tempfile
    from hearthglyph.games.deep import DeepScene
    scene = DeepScene(folder=tempfile.mkdtemp(), music=False, mode="quadrant")
    held: set[str] = set()
    scene.held = lambda name: name in held

    def hold(*names: str):
        def go(app: App) -> None:
            held.clear()
            held.update(names)
        return go

    def warden(app: App) -> None:
        g = scene.game
        g._enter(g.world.rooms["warden"], 5.0, 16.0)
        held.clear()
    script: list = [("wait", 1.2), ("call", hold("right")), ("wait", 2.2), ("call", hold()), "x", ("wait", 0.4), "x",
                    ("wait", 0.4), ("call", hold("right")), ("wait", 0.6), "space", ("call", hold("right", "space")),
                    ("wait", 0.8), ("call", hold("right")), ("wait", 1.2), ("call", warden), ("wait", 0.8),
                    ("call", hold("right")), ("wait", 0.7), ("call", hold()), "x", ("wait", 0.3), "x", ("wait", 0.3),
                    "space", ("wait", 0.5), "x", ("wait", 1.4)]
    record("northdeep", scene, (96, 28), script, "hearthglyph deep", fps=8)


def clip_storyedit() -> None:
    """The story editor on Lady Talos's script: the map following the cursor, a jump followed to
    its scene, a mistake typed and marked, then the story played from the scene you're in."""
    from hearthglyph.engine.storyedit import StoryEditor
    from hearthglyph.games.talos import STORY
    from hearthglyph.games.talos_art import art
    text = STORY.read_text("utf-8")
    scene = StoryEditor(text, path=OUT / ".storyedit.story", art=art())
    start = next(i for i, line in enumerate(text.splitlines()) if line.startswith("* Rally")) - 4

    def to(row: int):
        def go(app: App) -> None:
            scene.area.goto(row)
        return go
    script: list = [("call", to(start)), ("wait", 1.0)]
    script += [k for _ in range(4) for k in ("down", ("wait", 0.3))]
    script += [("wait", 0.6), "ctrl+o", ("wait", 1.4), "end", "enter"]
    script += [k for ch in "-> moor" for k in (ch, ("wait", 0.07))]
    script += [("wait", 1.8)] + ["backspace"] * 8 + [("wait", 0.8), "ctrl+p", ("wait", 2.2), "enter", ("wait", 2.4)]
    record("storyedit", scene, (100, 28), script, "hearthglyph storyedit talos", fps=12)


CLIPS = {"title": clip_title, "motion": clip_motion, "showcase": clip_showcase, "palette": clip_palette,
         "mapedit": clip_mapedit, "adventure": clip_adventure, "spriteedit": clip_spriteedit, "chase": clip_chase, "realm": clip_realm, "zoom": clip_zoom, "light": clip_light, "fx": clip_fx, "battle": clip_battle,
         "cards": clip_cards, "klondike": clip_klondike, "shop": clip_shop, "view": clip_view,
         "decode": clip_decode, "url": clip_url, "colors": clip_colors, "http": clip_http,
         "ip": clip_ip, "dns": clip_dns, "headers": clip_headers, "sockets": clip_sockets, "ports": clip_ports,
         "netwatch": clip_netwatch, "pcap": clip_pcap, "greenhouse": clip_greenhouse, "scan": clip_scan, "checkedit": clip_checkedit, "pottery": clip_pottery,
         "firewall": clip_firewall, "ruleedit": clip_ruleedit, "bakery": clip_bakery,
         "logs": clip_logs, "formatedit": clip_formatedit, "library": clip_library,
         "detect": clip_detect, "alerts": clip_alerts, "detectedit": clip_detectedit, "museum": clip_museum,
         "climb": clip_climb, "warden": clip_warden,
         "leveledit": clip_leveledit, "particles": clip_particles, "fxedit": clip_fxedit, "arena": clip_arena,
         "ui": clip_ui, "sectors": clip_sectors, "retro": clip_retro, "cyber": clip_cyber, "steampunk": clip_steampunk,
         "weather": clip_weather, "bigtext": clip_bigtext, "crypt": clip_crypt, "dungeonedit": clip_dungeonedit,
         "duel": clip_duel, "online": clip_online, "moveedit": clip_moveedit, "training": clip_training, "delve": clip_delve,
         "monsteredit": clip_monsteredit, "genlab": clip_genlab, "minds": clip_minds, "deep": clip_deep,
         "hold": clip_hold, "space3d": clip_space3d, "worldedit": clip_worldedit, "armouryedit": clip_armouryedit,
         "front": clip_front, "rts": clip_rts, "rtsmap": clip_rtsmap, "unitedit": clip_unitedit,
         "tactics": clip_tactics, "banners": clip_banners, "tacticsmap": clip_tacticsmap, "jobedit": clip_jobedit,
         "tracker": clip_tracker, "beat": clip_beat, "sequencer": clip_sequencer, "voices": clip_voices,
         "sounds": clip_sounds, "fall": clip_fall,
         "hearth": clip_hearth, "drive": clip_drive,
         "wing": clip_wing, "talos": clip_talos, "storyedit": clip_storyedit,
         "moor": clip_moor, "northdeep": clip_northdeep}
CLIPS.update({name: (lambda n=name: tour(n)) for name in TOURS})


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
