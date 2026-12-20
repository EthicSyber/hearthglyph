import json
import shutil
from pathlib import Path

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.dataedit import Field, parse, show
from hearthglyph.bench.lootedit import LootEditor
from hearthglyph.bench.monsteredit import MonsterEditor
from hearthglyph.engine.loot import sample_forge, sample_tables, tables_from_data, tables_to_data
from hearthglyph.engine.rogue import KINDS, Hero, Kind, RogueScene, Run, fight_odds, load_game
from hearthglyph.errors import CorruptSaveError, HearthValueError, StorageError
from hearthglyph.term import App, Key

TEMPLATE = Path(__file__).resolve().parents[1] / "hearthglyph" / "templates" / "roguelike"


def test_monsters_as_data_and_their_odds():
    for k in KINDS:
        assert Kind.from_data(json.loads(json.dumps(k.to_data()))) == k
    with pytest.raises(HearthValueError):
        Kind("x", "x", "xx", "#fff", 1, 1)
    with pytest.raises(HearthValueError):
        Kind("x", "x", "x", "#fff", 1, 1, depths=(4, 2))
    with pytest.raises(CorruptSaveError):
        Kind.from_data({"key": "x"})
    rat = fight_odds(KINDS[0], 1)
    warden = fight_odds(next(k for k in KINDS if k.boss), 3)
    assert rat["won"] == 1 and rat["hurt"] < 0.1 and warden["won"] < 0.5
    tables = sample_tables()
    back = tables_from_data(json.loads(json.dumps(tables_to_data(tables))))
    assert back["chest"].entries[0].thing is back["gear"]                     # shared, not copied
    with pytest.raises(CorruptSaveError):
        tables_from_data({"chest": {"entries": [[{"table": "gear"}, 1]]}})


def test_games_from_folders(tmp_path):
    shutil.copytree(TEMPLATE, tmp_path / "g")
    g = load_game(tmp_path / "g")
    assert g.name == "__TITLE__" and g.depth == 4 and g.prize == "the Kobold Crown"
    run = g.run(3)
    assert run.hero.worn["weapon"].base.key == "club" and run.hero.pack[1].count == 2
    assert "prize" not in g.forge.bases                                        # the run's own copy
    assert isinstance(g.scene(1), RogueScene)

    class Mine(Run):
        pass

    run = g.run(4, rules=Mine, hero=Hero("Ash"))                              # rules and a hero of its own
    assert type(run) is Mine and run.hero.name == "Ash" and run.hero.worn["weapon"].base.key == "club"
    assert type(g.scene(2, rules=Mine).run) is Mine
    (tmp_path / "g" / "monsters.json").write_text("{nope", encoding="utf-8")
    with pytest.raises(CorruptSaveError):
        load_game(tmp_path / "g")
    with pytest.raises(StorageError):
        load_game(tmp_path / "nowhere")


def test_fields_read_and_show():
    assert parse(Field("s", "s", "stats"), "attack 3, speed -1") == {"attack": 3, "speed": -1}
    assert parse(Field("s", "s", "stats"), "fire 2-6") == {"fire": [2, 6]}
    assert parse(Field("d", "d", "pair"), "2-5") == [2, 5] and parse(Field("t", "t", "tags"), "a, b") == ["a", "b"]
    assert show(Field("s", "s", "stats"), {"fire": [2, 6], "attack": 3}) == "fire 2–6, attack +3"
    with pytest.raises(ValueError):
        parse(Field("c", "c", "choice", choices=("a", "b")), "c")


def test_the_monster_editor(tmp_path):
    path = tmp_path / "monsters.json"
    ed = MonsterEditor(path)
    app = App(ed, headless=(100, 26))
    for k in ("down", "right", "down", "down", "down", "down", "right", "right"):   # bat's health +2
        app.feed(Key(k))
    app.step(dt=0)
    assert ed.items[1]["hp"] == KINDS[1].hp + 2 and ed.dirty and "wins" in app.screen.front.text()
    app.feed(Key("ctrl+z"))
    app.feed(Key("ctrl+z"))                                                    # one step each
    app.feed(Key("escape"))
    app.feed(Key("n"))
    app.step(dt=0)
    assert ed.items[1]["hp"] == KINDS[1].hp and ed.items[2]["key"] == "bat-copy" and len(ed.items) == len(KINDS) + 1
    ed.row = 2
    assert not ed.set_value(next(f for f in ed.fields("monsters") if f.key == "key"), "rat")     # taken
    assert not ed.set_value(next(f for f in ed.fields("monsters") if f.key == "hp"), 0)          # too low
    app.feed(Key("ctrl+s"))
    app.step(dt=0)
    saved = json.loads(path.read_text("utf-8"))["monsters"]
    assert len(saved) == len(KINDS) + 1 and not ed.dirty
    ed.row = 0
    app.feed(Key("g"))
    app.step(dt=0)
    trial = app.scene
    assert isinstance(trial, RogueScene) and any(a.kind.key == "rat" for a in trial.run.floor.actors)
    app.feed(Key("q"))
    app.step(dt=0)
    assert app.scene is ed
    assert MonsterEditor(path).items == saved


def test_the_loot_editor(tmp_path):
    path = tmp_path / "loot.json"
    ed = LootEditor(path)
    app = App(ed, headless=(100, 26))
    app.step(dt=0)
    assert "Made at each rarity" in app.screen.front.text() and "table" in app.screen.front.text()
    stats = next(f for f in ed.fields("bases") if f.key == "stats")
    assert ed.set_value(stats, {"attack": 12}) and ed.forge.bases["sword"].stats == {"attack": 12}
    app.feed(Key("tab"))
    app.feed(Key("tab"))
    app.step(dt=0)
    assert ed.names[ed.which] == "rarities"
    while len(ed.items) > 1:
        assert ed.change(lambda: ed.items.pop())
    assert not ed.change(lambda: ed.items.pop())                               # one rarity at least
    ed._save(path)
    forge = __import__("hearthglyph.engine.loot", fromlist=["Forge"]).Forge.from_data(json.loads(path.read_text("utf-8")))
    assert len(forge.rarities) == 1 and forge.bases["sword"].stats == {"attack": 12}
    for name in ("monsteredit", "lootedit"):
        got, _ = _scene(name, build_parser().parse_args([name]))
        assert got.path is None and got.items
    assert sample_forge().bases["sword"].stats == {"attack": 8}
