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


def clip_battle() -> None:
    from hearthglyph.realm.bestiary import spawn_group
    from hearthglyph.realm.ui import Adventure, BattleScene, ExploreScene

    def setup(app: App) -> None:
        app.step()
        app.push(BattleScene(app.scene.adv, spawn_group(["dragon"])))

    record("realm-battle", ExploreScene(Adventure(7)), (96, 28),
           [("wait", 2.5), "enter", ("wait", 0.4), "enter", ("wait", 2.5)], "hearthglyph realm", fps=12, setup=setup)


CLIPS = {"title": clip_title, "motion": clip_motion, "showcase": clip_showcase, "palette": clip_palette,
         "mapedit": clip_mapedit, "chase": clip_chase, "realm": clip_realm, "battle": clip_battle,
         "cards": clip_cards, "klondike": clip_klondike, "shop": clip_shop}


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
