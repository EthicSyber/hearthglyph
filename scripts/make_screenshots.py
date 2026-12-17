"""Render the screenshots in docs/images/ (real frames from the real code, exported as SVG).

    python scripts/make_screenshots.py

Each shot drives a scene headlessly with a few key presses, then saves
``app.screenshot()``. Randomness is seeded so the images only change when the
code does.
"""
from __future__ import annotations

import importlib.util
import os
import tempfile
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["HEARTHGLYPH_DATA_DIR"] = tempfile.mkdtemp(prefix="hearthglyph-shots-")   # never touch real saves
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "images"

from hearthglyph.term import App, Rect, Scene, Surface, current_theme  # noqa: E402
from hearthglyph.term.buffer import Buffer  # noqa: E402
from hearthglyph.term.export import to_svg  # noqa: E402


def example(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "examples" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def shoot(name: str, scene: Scene, size: tuple[int, int], keys=(), frames: int = 3, dt: float = 0.1,
          title: str | None = None) -> None:
    random.seed(7)
    app = App(scene, headless=size)
    for k in keys:
        if isinstance(k, tuple) and k[0] == "frames":
            app.step(dt=dt, frames=k[1])
            continue
        app.feed(k)
        app.step(dt=dt)
    app.step(dt=dt, frames=frames)
    (OUT / f"{name}.svg").write_text(app.screenshot(title=title or name), encoding="utf-8")
    print(f"docs/images/{name}.svg")


def type_text(text: str) -> list[str]:
    return [("space" if ch == " " else ch) for ch in text]


def inline_tools_shot() -> None:
    """The set-up wizard's final output, painted the way the inline tools print it."""
    from hearthglyph.term.widgets import Column, ProgressBar, Table
    th = current_theme()
    buf = Buffer(80, 20)
    s = Surface(buf)
    s.text(0, 0, "─" * 32 + " project setup " + "─" * 33, th.border)
    answers = [("Project name", "my-app"), ("Port", "3000"), ("Template", "web service"),
               ("Extras", "tests, docker, ci"), ("Create my-app?", "Yes")]
    for i, (q, a) in enumerate(answers, start=1):
        x = s.text(0, i, "?", th.accent)
        x = s.markup(x + 1, i, f"[bold]{q}[/]", th.text)
        s.text(x + 1, i, a, th.accent)
    s.text(0, 6, "✔", th.good)
    s.text(2, 6, "Fetching templates…", th.text)
    bar = ProgressBar(40, "Writing files", show_eta=False)
    bar.update(40)
    bar.draw(s.sub(0, 7, 79, 1))
    rows = [dict(setting="name", value="my-app"), dict(setting="port", value="3000"),
            dict(setting="template", value="web service"), dict(setting="extras", value="tests, docker, ci")]
    table = Table([Column("setting", width=10), Column("value", width=18)], rows)
    inner = s.box(Rect(0, 8, 31, 7), "rounded", th.border, title="Summary", title_style=th.title)
    table.draw(s.sub(inner))
    inner = s.box(Rect(0, 15, 43, 3), "rounded", th.border, title="Done", title_style=th.title)
    s.markup(inner.x + 1, inner.y, "[bold]my-app[/] is ready. Run [#ffb36b]make dev[/] to start.", th.text)
    (OUT / "inline-tools.svg").write_text(to_svg(buf, title="python examples/t05_wizard.py"), encoding="utf-8")
    print("docs/images/inline-tools.svg")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    from hearthglyph.cards.game import REGISTRY
    from hearthglyph.cards.ui import TableScene
    from hearthglyph.games.showcase import ShowcaseScene
    from hearthglyph.realm.bestiary import roll_encounter
    from hearthglyph.realm.ui import Adventure, BattleScene, ExploreScene

    # --- toolkit
    from hearthglyph.games.title import TitleScene
    random.seed(3)
    shoot("title", TitleScene(), (84, 26), [("frames", 8)], title="hearthglyph")
    random.seed(7)
    shoot("showcase-data", ShowcaseScene(), (112, 32), ["alt+2", ("frames", 30), "tab", "tab", "right"],
          title="hearthglyph showcase")
    from hearthglyph.games.chase import ChaseScene
    import tempfile
    from hearthglyph.games.chase import ChaseMenu, ChaseScores
    board = ChaseScores(tempfile.mkdtemp())
    for turns in (23, 27, 31, 38):
        board.won("normal", turns)
    board.lost("normal")
    for e in board._data["normal"]["best"]:
        e["when"] = 1797249600                     # a fixed date (noon UTC), so the picture doesn't change daily
    shoot("chase-menu", ChaseMenu(board, None), (80, 28), [("frames", 6)], dt=0.1, title="hearthglyph chase")
    shoot("chase-intro", ChaseScene(seed=4), (80, 24), [("frames", 24)], dt=0.05, title="hearthglyph chase")
    shoot("chase-versus", ChaseScene(seed=4), (80, 24), [("frames", 136)], dt=0.05, title="hearthglyph chase")
    shoot("chase-play", ChaseScene(seed=4, intro=False), (100, 32), ["left", "left"], dt=0.05,
          title="hearthglyph chase")
    random.seed(7)
    shoot("showcase-reader", ShowcaseScene(), (120, 34), ["alt+8"], title="hearthglyph showcase")
    shoot("showcase-palette", ShowcaseScene(), (100, 26), ["ctrl+p", *"theme"], title="hearthglyph showcase")
    random.seed(7)
    form_keys = type_text("Ash") + ["tab"] + type_text("ash@example") + ["tab"] + type_text("hunter2") + ["ctrl+s"]
    shoot("showcase-form", ShowcaseScene(), (112, 32), form_keys, title="hearthglyph showcase")
    inline_tools_shot()

    # --- tutorials
    shoot("t01-counter", example("t01_counter").make_scene(), (60, 11), ["+", "+", "+"], title="t01_counter.py")
    shoot("t02-tasks", example("t02_tasks").make_scene(), (92, 22),
          ["down", "space", "a"] + type_text("Write the docs") + ["enter"], title="t02_tasks.py")
    shoot("t03-signup", example("t03_signup").make_scene(), (100, 26),
          type_text("ash") + ["tab"] + type_text("ash@example.com") + ["ctrl+s"], title="t03_signup.py")
    shoot("t04-explorer", example("t04_explorer").make_scene(ROOT), (110, 28),
          ["down", "down", "enter", "tab", "tab"], title="t04_explorer.py")
    shoot("t09-crawler", example("t09_crawler").make_scene(), (100, 26), ["right", "right", "down", "down"],
          title="t09_crawler.py")
    t12 = example("t12_sketch")
    sketch = t12.make_scene(Path(tempfile.mkdtemp()))
    flame = ["..........a.............", ".........aa.............", "........aba....a........",
             ".......abba...aa........", "......abbbaa.aba........", ".....abbcbbaabba........",
             ".....abbccbbbbba........", "....abbcccbbcbba........", "....abbccccccbba........",
             "....abbcccdccbba........", ".....abbccdccbba........", "......abbccccba.........",
             ".......aabbbbaa.........", ".........aaaa..........."]
    cols = {"a": t12.COLOURS[0], "b": t12.COLOURS[1], "c": "#fff0b0", "d": "#ffffff"}
    for y, row in enumerate(flame):
        for x, ch in enumerate(row):
            if ch in cols:
                sketch.pixels[y + 1][x + 4] = cols[ch]
    shoot("t12-sketch", sketch, (70, 15), ["right"] * 18 + ["down"] * 5, title="t12_sketch.py")
    notes_dir = Path(tempfile.mkdtemp())
    (notes_dir / "garden.md").write_text(
        "# Garden plan\n\nSpring jobs, roughly in order. **Water** everything after planting.\n\n"
        "## Beds\n\n- tomatoes by the *south* fence\n- beans up the trellis\n- herbs in pots: basil, thyme\n\n"
        "| Bed | Crop | Sown |\n|---|---|---|\n| 1 | tomato | March |\n| 2 | beans | April |\n\n"
        "> Plant the beans after the last frost.\n\n```python\nwatering = {\"tomato\": 2, \"beans\": 3}  # days\n```\n", encoding="utf-8")
    notes = example("t13_notes").make_scene(notes_dir, Path(tempfile.mkdtemp()))
    shoot("t13-notes", notes, (78, 26), ["ctrl+o", *"garden", "enter"], title="t13_notes.py")
    whist = example("t08_whist").whist
    shoot("t08-whist", TableScene(whist, seed=2), (104, 32), frames=12, dt=0.3, title="t08_whist.py")

    # --- card games
    shoot("cards-holdem", TableScene(REGISTRY["holdem"], seed=5), (150, 42), frames=40, dt=0.3,
          title="hearthglyph holdem")
    shoot("cards-klondike", TableScene(REGISTRY["klondike"], seed=2), (150, 46), title="hearthglyph klondike")
    shoot("cards-euchre", TableScene(REGISTRY["euchre"], seed=6), (120, 34), ["o", "enter"], frames=24, dt=0.3,
          title="hearthglyph euchre")
    shoot("cards-cribbage", TableScene(REGISTRY["cribbage"], seed=5), (120, 34),
          ["enter", "enter"], frames=16, dt=0.3, title="hearthglyph cribbage")
    shoot("cards-blackjack", TableScene(REGISTRY["blackjack"], seed=4), (110, 30), ["enter"],
          title="hearthglyph blackjack")
    shoot("cards-hearts", TableScene(REGISTRY["hearts"], REGISTRY["hearts"].make_players("You", 3), seed=4),
          (120, 36), ["enter", "down", "enter", "down", "enter", "p"], frames=14, dt=0.3, title="hearthglyph hearts")

    # --- online play: a host and a guest in one process, over loopback
    import time as _time
    from hearthglyph.cards.online import ClientTable, HostLobby, JoinScene
    host = App(Scene(), headless=(84, 22))
    lobby = HostLobby(REGISTRY["hearts"], 4, "Kindle", port=0, host="127.0.0.1", seed=3)
    host.push(lobby)
    host.wait_until(lambda: lobby.server is not None and lobby.server.ready)
    guest = App(Scene(), headless=(120, 34))
    guest.push(JoinScene(f"127.0.0.1:{lobby.server.port}", "Wren"))

    def both(pred, timeout=5.0):
        end = _time.monotonic() + timeout
        while _time.monotonic() < end and not pred():
            host.step(dt=0.05)
            guest.step(dt=0.05)
            _time.sleep(0.005)
    both(lambda: len(lobby.joined) == 1 and "Wren" in host.snapshot())
    lobby.status = "Waiting for players"
    host.step()
    (OUT / "online-lobby.svg").write_text(host.screenshot(title="hearthglyph hearts --host"), encoding="utf-8")
    print("docs/images/online-lobby.svg")
    lobby.start()
    table = host.scene
    both(lambda: isinstance(guest.scene, ClientTable))
    for _ in range(40):                       # play until it's Wren's turn to pick cards to pass
        if guest.scene.human_turn:
            break
        if table.human_turn:
            table.game.play(table.state, table.game.ai(table.state))
            table._refresh()
        both(lambda: False, 0.1)
    both(lambda: guest.scene.human_turn)
    guest.scene.menu.index = min(2, len(guest.scene.menu.items) - 1)
    guest.step()
    (OUT / "online-table.svg").write_text(guest.screenshot(title="hearthglyph join 192.168.1.20"), encoding="utf-8")
    print("docs/images/online-table.svg")
    host.close()
    guest.close()

    # --- realm
    adv = Adventure(7)
    shoot("realm-explore", ExploreScene(adv), (82, 24), ["left", "left", "up", "up", "up"],
          title="hearthglyph realm")
    adv = Adventure(7)
    ex = ExploreScene(adv)
    app_scene = BattleScene(adv, roll_encounter("forest", random.Random(3)))
    random.seed(7)
    app = App(ex, headless=(96, 28))
    app.step()
    app.push(app_scene)
    app.step(dt=0.1, frames=45)
    app.feed("enter")
    app.step(dt=0.1, frames=3)
    (OUT / "realm-battle.svg").write_text(app.screenshot(title="hearthglyph realm"), encoding="utf-8")
    print("docs/images/realm-battle.svg")

    from hearthglyph.realm.bestiary import spawn_group
    from hearthglyph.realm.ui import DialogueScene
    adv = Adventure(7)
    ex = ExploreScene(adv)
    app = App(ex, headless=(90, 26))
    app.step(dt=0.1, frames=4)
    app.push(DialogueScene(ex, next(e for e in adv.area.entities if e.name == "Old Bram")))
    app.step()
    (OUT / "realm-quest.svg").write_text(app.screenshot(title="hearthglyph realm"), encoding="utf-8")
    print("docs/images/realm-quest.svg")
    app = App(ExploreScene(Adventure(7)), headless=(96, 28))
    app.step()
    app.push(BattleScene(app.scene.adv, spawn_group(["dragon"])))
    app.step(dt=0.1, frames=17)                      # Ashmaw's entrance, title card and all
    (OUT / "realm-dragon.svg").write_text(app.screenshot(title="hearthglyph realm"), encoding="utf-8")
    print("docs/images/realm-dragon.svg")

    from hearthglyph.realm.geometry import Vec
    adv = Adventure(7)
    adv.party.add("lantern")
    d = adv.world.areas["deep1"]
    mons = [e for e in d.entities if e.hostile]
    sk = next(e for e in mons if e.name.startswith("Skeleton"))
    adv.area_key = "deep1"
    adv.pos = next(sk.pos + Vec(dx, 0) for dx in (-3, -4, 3, 4) if d.map.walkable(*(sk.pos + Vec(dx, 0))))
    free = [p for p in d.map.flood(adv.pos) if p.manhattan(adv.pos) in (2, 3, 4) and d.entity_at(p) is None]
    for e, p in zip([e for e in mons if e is not sk][:4], free[::3]):
        e.pos = p
    for e in mons:
        e.brain = None
    app = App(ExploreScene(adv), headless=(100, 30))
    app.step(dt=0.1, frames=3)
    (OUT / "realm-dungeon.svg").write_text(app.screenshot(title="hearthglyph realm"), encoding="utf-8")
    print("docs/images/realm-dungeon.svg")

    adv = Adventure(7)
    adv.party.add("lantern")
    adv.area_key, adv.pos = "vault", Vec(13, 4)
    for e in adv.area.entities:
        e.brain = None
    app = App(ExploreScene(adv), headless=(100, 30))
    app.step(dt=0.1, frames=3)
    (OUT / "realm-vault.svg").write_text(app.screenshot(title="hearthglyph realm"), encoding="utf-8")
    print("docs/images/realm-vault.svg")

    from hearthglyph.realm.shops import SHOPS
    from hearthglyph.realm.ui import ShopScene
    adv = Adventure(3)
    adv.party.money = 540
    adv.area_key = "ow:1,2"
    orla = next(e for e in adv.area.entities if e.name == "Orla")
    adv.pos = next(orla.pos + Vec(dx, 0) for dx in (-1, 1, -2, 2) if adv.area.map.walkable(*(orla.pos + Vec(dx, 0))))
    ex = ExploreScene(adv)
    app = App(ex, headless=(100, 30))
    app.step(dt=0.1, frames=2)
    app.push(ShopScene(adv, SHOPS["forge"], orla))
    app.feed("down", "down", "down")
    app.step(dt=0.1)
    (OUT / "realm-shop.svg").write_text(app.screenshot(title="hearthglyph realm"), encoding="utf-8")
    print("docs/images/realm-shop.svg")


if __name__ == "__main__":
    main()
