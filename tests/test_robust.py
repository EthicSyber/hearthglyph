"""Fuzzing: every screen survives random keys, clicks, drags, pastes and resizes, at any size.

Each run is seeded, so a failure names the seed that reproduces it.
"""
import random

import pytest

from hearthglyph.term import App, Mouse, Paste, Resize

KEYS = ["up", "down", "left", "right", "enter", "space", "tab", "shift+tab", "escape", "backspace", "delete",
        "home", "end", "pageup", "pagedown", "ctrl+s", "ctrl+z", "ctrl+pagedown", "alt+1", "alt+2", "alt+3",
        "alt+4", "alt+5", "alt+6", "alt+7", "f1", "a", "d", "s", "w", "h", "j", "k", "l", "i", "p", "m", "v",
        "y", "n", "r", "1", "2", "3", "+", "-", "?", "x", "z"]
SIZES = [(20, 8), (34, 12), (52, 16), (80, 24), (132, 42)]


def _scenes():
    from hearthglyph.cards import REGISTRY
    from hearthglyph.cards.ui import CardsLauncher, TableScene
    from hearthglyph.games.chase import ChaseScene
    from hearthglyph.games.showcase import ShowcaseScene
    from hearthglyph.games.title import TitleScene
    from hearthglyph.realm.bestiary import spawn_group
    from hearthglyph.realm.ui import (Adventure, BattleScene, DialogueScene, ExploreScene, InventoryScene, MapScene,
                                      PartyScene, QuestLogScene)

    def battle():
        adv = Adventure(3)
        return BattleScene(adv, spawn_group(["dragon"]) if random.random() < 0.3 else spawn_group(["slime", "bat"]))

    def dialogue():
        ex = ExploreScene(Adventure(4))
        return DialogueScene(ex, next(e for e in ex.adv.area.entities if e.name == "Old Bram"))

    makers = {
        "dialogue": dialogue,
        "title": TitleScene,
        "showcase": ShowcaseScene,
        "cards": CardsLauncher,
        "chase": lambda: ChaseScene(seed=1),
        "explore": lambda: ExploreScene(Adventure(5)),
        "battle": battle,
        "inventory": lambda: InventoryScene(Adventure(2)),
        "party": lambda: PartyScene(Adventure(2)),
        "worldmap": lambda: MapScene(Adventure(2)),
        "quests": lambda: QuestLogScene(Adventure(2)),
    }
    for key in REGISTRY:
        makers[f"table:{key}"] = (lambda k: lambda: TableScene(REGISTRY[k]))(key)
    return makers


SCENES = _scenes()


def _event(rng: random.Random, w: int, h: int):
    r = rng.random()
    if r < 0.72:
        return rng.choice(KEYS)
    if r < 0.9:
        action = rng.choice(["press", "release", "drag", "scroll_up", "scroll_down", "move"])
        return Mouse(rng.randrange(w), rng.randrange(h), "left" if action != "move" else "none", action)
    if r < 0.95:
        return Paste(rng.choice(["hello", "x" * 200, "line1\nline2", "émoji 🔥 ok", ""]))
    return Resize(rng.choice([20, 40, 80, 120]), rng.choice([8, 12, 24, 40]))


@pytest.mark.parametrize("name", sorted(SCENES))
def test_fuzz_scene(name):
    for seed in range(3):
        rng = random.Random(f"{name}:{seed}")
        random.seed(seed)
        size = SIZES[seed % len(SIZES)] if seed < 2 else rng.choice(SIZES)
        app = App(SCENES[name](), headless=size)
        app.step()
        w, h = size
        for _ in range(160):
            if not app.running or not app.stack:
                break
            ev = _event(rng, w, h)
            if isinstance(ev, Resize):
                w, h = ev.width, ev.height
            app.feed(ev)
            app.step(dt=rng.choice([0.0, 0.016, 0.1, 0.5]))
        # it must still draw at every size afterwards
        for size2 in SIZES:
            if app.running and app.stack:
                app.feed(Resize(*size2))
                app.step(dt=0.05)


def test_tiny_and_huge_windows_draw():
    for name, make in SCENES.items():
        for size in [(1, 1), (5, 3), (12, 5), (300, 90)]:
            app = App(make(), headless=size)
            app.step(dt=0.1, frames=2)
