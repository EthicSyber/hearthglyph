"""Fuzzing: every screen survives random keys, clicks, drags, pastes and resizes, at any size.

Each run is seeded, so a failure names the seed that reproduces it.
"""
import random

import pytest

from hearthglyph.term import App, CommandPalette, FilePicker, Key, Mouse, Paste, Resize, Scene

KEYS = ["up", "down", "left", "right", "enter", "space", "tab", "shift+tab", "escape", "backspace", "delete",
        "home", "end", "pageup", "pagedown", "ctrl+s", "ctrl+z", "ctrl+pagedown", "alt+1", "alt+2", "alt+3",
        "alt+4", "alt+5", "alt+6", "alt+7", "f1", "a", "d", "s", "w", "h", "j", "k", "l", "i", "p", "m", "v",
        "y", "n", "r", "1", "2", "3", "+", "-", "?", "x", "z", "b", "t", "ctrl+s", "ctrl+p", "ctrl+h", "f2",
        "[", "]", "pagedown", "~", "f5", "c", "e", "tab", "ctrl+z", "ctrl+y"]
SIZES = [(20, 8), (34, 12), (52, 16), (80, 24), (132, 42)]


def _scenes():
    from hearthglyph.cards import REGISTRY
    from hearthglyph.cards.ui import CardsLauncher, TableScene
    from hearthglyph.games.chase import ChaseScene
    from hearthglyph.games.showcase import ShowcaseScene
    from hearthglyph.games.title import TitleScene
    from hearthglyph.realm.bestiary import spawn_group
    from hearthglyph.realm.ui import (Adventure, BattleScene, DialogueScene, ExploreScene, InventoryScene, MapScene,
                                      PartyScene, PauseScene, QuestLogScene, RealmStartScene, SaveLoadScene)

    def battle():
        adv = Adventure(3)
        return BattleScene(adv, spawn_group(["dragon"]) if random.random() < 0.3 else spawn_group(["slime", "bat"]))

    def dialogue():
        ex = ExploreScene(Adventure(4))
        return DialogueScene(ex, next(e for e in ex.adv.area.entities if e.name == "Old Bram"))

    def _shop_scene():
        from hearthglyph.realm.shops import SHOPS
        from hearthglyph.realm.ui import ShopScene
        adv = Adventure(2)
        adv.party.money = random.choice([0, 75, 5000])
        return ShopScene(adv, SHOPS[random.choice(["forge", "remedies"])])

    def _card_stats_scene():
        from hearthglyph.cards.saved import CardStats
        from hearthglyph.cards.ui import StatsScene
        stats = CardStats()
        for key in ("hearts", "war", "klondike"):
            stats.finished(key, random.random() < 0.5)
        return StatsScene("war")

    makers = {
        "dialogue": dialogue,
        "title": TitleScene,
        "showcase": ShowcaseScene,
        "cards": CardsLauncher,
        "card-stats": _card_stats_scene,
        "shop": _shop_scene,
        "chase": lambda: ChaseScene(seed=1),
        "explore": lambda: ExploreScene(Adventure(5)),
        "battle": battle,
        "inventory": lambda: InventoryScene(Adventure(2)),
        "party": lambda: PartyScene(Adventure(2)),
        "worldmap": lambda: MapScene(Adventure(2)),
        "quests": lambda: QuestLogScene(Adventure(2)),
        "realm-start": lambda: RealmStartScene(seed=3),
        "pause": lambda: PauseScene(ExploreScene(Adventure(2))),
        "saveload": lambda: SaveLoadScene(Adventure(2), random.choice(["save", "load"])),
        "palette": _palette_scene,
        "mapedit": _mapedit_scene,
        "online-menu": lambda: _online_menu(),
        "host-lobby": lambda: _host_lobby(),
        "filepicker": lambda: _picker_scene(),
    }
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "fuzz_t11", Path(__file__).resolve().parent.parent / "examples" / "t11_motion.py")
    motion = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(motion)
    makers["motion"] = motion.make_scene
    for key in REGISTRY:
        makers[f"table:{key}"] = (lambda k: lambda: TableScene(REGISTRY[k]))(key)
    return makers


class _Host(Scene):
    """A plain scene that opens a dialog when it starts (and again after it closes)."""

    def __init__(self, make):
        self.make = make

    def on_enter(self):
        self.app.push(self.make())

    def handle(self, ev):
        if isinstance(ev, Key) and ev == "f2":
            self.app.push(self.make())
            return True
        return False

    def draw(self, s):
        s.fill("·")


def _palette_scene():
    from hearthglyph.term import Command
    cmds = [Command(f"Command {i} {w}", lambda: None, key="ctrl+x" if i % 3 else "", group="G" * (i % 2))
            for i, w in enumerate(["save", "load", "quit", "émoji 🔥", "very long " * 8, "x"] * 5)]
    return _Host(lambda: CommandPalette(cmds))


def _picker_scene():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    return _Host(lambda: FilePicker(root, random.choice(["open", "save", "folder"]), patterns=random.choice([(), ("*.py",)])))


def _mapedit_scene():
    from hearthglyph.realm import maps
    from hearthglyph.realm.editor import MapEditor
    return MapEditor(maps.builtin_path("vault")) if random.random() < 0.5 else MapEditor()


def _online_menu():
    from hearthglyph.cards import REGISTRY
    from hearthglyph.cards.online import OnlineMenu
    return _Host(lambda: OnlineMenu(REGISTRY[random.choice(["hearts", "klondike", "spades"])]))


def _host_lobby():
    from hearthglyph.cards import REGISTRY
    from hearthglyph.cards.online import HostLobby
    return HostLobby(REGISTRY[random.choice(["hearts", "blackjack", "go_fish"])], None, "Fuzz", port=0,
                     host="127.0.0.1")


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


@pytest.fixture(autouse=True)
def _scratch_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)          # anything a fuzzed save dialog writes lands here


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


@pytest.mark.parametrize("kind", ["fade", "dissolve", "wipe", "slide_left", "slide_right", "slide_up", "slide_down"])
def test_transitions_survive_resizes_and_input(kind):
    from hearthglyph.games.chase import ChaseScene
    from hearthglyph.games.title import TitleScene
    rng = random.Random(kind)
    app = App(TitleScene(), headless=(60, 20))
    app.step()
    for i in range(6):
        app.push(ChaseScene(seed=i) if i % 2 else TitleScene(), transition=kind, duration=0.3)
        for _ in range(8):
            w, h = rng.choice(SIZES + [(1, 1), (3, 2)])
            app.feed(Resize(w, h), rng.choice(KEYS))
            app.step(dt=0.05)
    app.step(dt=0.1, frames=10)
    from hearthglyph.term.anim import TransitionScene
    assert app.stack and not any(isinstance(sc, TransitionScene) for sc in app.stack)
