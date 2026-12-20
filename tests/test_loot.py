import json
from collections import Counter

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.loot_ui import LootScene
from hearthglyph.engine.loot import (AFFIXES, PREFIX, RARITIES, SUFFIX, Affix, Base, Forge, Gold, LootTable,
                                     Rarity, sample_forge, sample_tables)
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App, Key


def test_making_things():
    f = sample_forge()
    a, b = f.make("sword", 5, level=10), f.make("sword", 5, level=10)
    assert a.to_data() == b.to_data() and a.name == b.name
    seen = Counter()
    for seed in range(400):
        x = f.make("sword", seed, level=12)
        seen[x.rarity.name] += 1
        assert len(x.affixes) <= x.rarity.affixes[1]
        groups = [a.group for a, _ in x.affixes if a.group]
        assert len(groups) == len(set(groups))                          # one element at most
        assert all(a.tags == () or {"weapon", "blade", "melee"} & set(a.tags) for a, _ in x.affixes)
        assert sum(a.kind == PREFIX for a, _ in x.affixes) <= 2 and sum(a.kind == SUFFIX for a, _ in x.affixes) <= 2
        for a, nums in x.affixes:
            assert set(nums) == set(a.stats)
    assert set(seen) == {r.name for r in RARITIES}
    assert seen["common"] > seen["rare"] > seen["legendary"]
    low = Counter(f.make("ring", s, level=1).rarity.name for s in range(200))
    assert set(low) <= {"common", "uncommon"}                           # rarer ones wait for their level
    epic = f.make("staff", 3, level=9, rarity="epic")
    assert epic.rarity.name == "epic" and epic.stats["magic"] >= round(6 * 1.45)
    pot = f.make("potion", 1, count=3)
    assert pot.name == "Healing Potion ×3" and not pot.affixes and pot.price == 36
    named = f.make("dagger", 0, rarity="legendary", level=12)
    pre = [a for a, _ in named.affixes if a.kind == PREFIX]
    assert named.name.startswith(pre[0].name if pre else "Dagger")
    with pytest.raises(HearthValueError):
        f.make("spoon")


def test_luck_and_chances():
    f = sample_forge()
    plain, lucky = f.chances(10), f.chances(10, luck=1)
    assert sum(plain.values()) == pytest.approx(1) and sum(lucky.values()) == pytest.approx(1)
    assert lucky["legendary"] > plain["legendary"] * 4 and lucky["common"] < plain["common"]
    assert "epic" not in f.chances(5)
    many = Counter(f.roll_rarity(__import__("random").Random(i), 10, 1.0).name for i in range(3000))
    assert abs(many["legendary"] / 3000 - lucky["legendary"]) < 0.03


def test_tables():
    f, t = sample_forge(), sample_tables()
    assert t["chest"].roll(f, 9, level=4).things[0].to_data() == t["chest"].roll(f, 9, level=4).things[0].to_data()
    boss = t["boss"].roll(f, 2, level=10)
    assert boss.gold >= 80 and 2 <= len(boss) <= 3
    nothing = sum(not t["rat"].roll(f, s).things and not t["rat"].roll(f, s).gold for s in range(300))
    assert 120 < nothing < 240                                          # about 6 in 10
    ch = t["chest"].chances()
    assert ch["gear"] == pytest.approx(5 / 12) and sum(ch.values()) == pytest.approx(1)
    assert "amulet" not in t["gear"].chances(1) and "amulet" in t["gear"].chances(3)
    rich = sum(t["chest"].roll(f, s, level=11).gold for s in range(200))
    poor = sum(t["chest"].roll(f, s, level=1).gold for s in range(200))
    assert rich > poor * 2
    loop = LootTable([("sword", 1)])
    loop.entries.append(type(loop.entries[0])(loop, 5))
    with pytest.raises(HearthValueError):
        for s in range(20):
            loop.roll(f, s)
    with pytest.raises(HearthValueError):
        LootTable([])
    with pytest.raises(HearthValueError):
        Gold(5, 2)


def test_saving_forges_tables_and_finds():
    f, t = sample_forge(), sample_tables()
    f2 = Forge.from_data(json.loads(json.dumps(f.to_data())))
    t2 = LootTable.from_data(json.loads(json.dumps(t["chest"].to_data())))
    for seed in range(30):
        a = [x.to_data() for x in t["chest"].roll(f, seed, level=9, luck=1)]
        b = [x.to_data() for x in t2.roll(f2, seed, level=9, luck=1)]
        assert a == b
        for x, d in zip(t["chest"].roll(f, seed, level=9, luck=1), json.loads(json.dumps(a))):
            back = f2.load_loot(d)
            assert back.name == x.name and back.stats == x.stats and back.price == x.price
    shared = LootTable.from_data({"entries": [[{"table": "gear"}, 1]], "rolls": [2, 2]}, {"gear": t["gear"]})
    assert len(shared.roll(f, 1)) == 2
    with pytest.raises(CorruptSaveError):
        Forge.from_data({"bases": [{"name": "no key"}]})
    with pytest.raises(CorruptSaveError):
        f.load_loot({"base": "sword", "affixes": [["nope", {}]]})
    with pytest.raises(CorruptSaveError):
        LootTable.from_data({"entries": [[{"gold": [1]}, 1]]})


def test_rules_are_checked():
    with pytest.raises(HearthValueError):
        Affix("x", "X", "middle")
    with pytest.raises(HearthValueError):
        Affix("x", "X", PREFIX, {"fire": (5, 1)})
    with pytest.raises(HearthValueError):
        Rarity("odd", 1, affixes=(3, 1))
    tiny = Forge([Base("rock", "Rock", "junk")], AFFIXES)               # only untagged affixes fit
    rock = tiny.make("rock", 2, rarity="legendary", level=20)
    assert rock.affixes and all(not a.tags for a, _ in rock.affixes)


def test_the_gallery():
    scene = LootScene(seed=4)
    app = App(scene, headless=(100, 28))
    app.step(dt=0)
    assert "The chest dropped" in app.screen.front.text()
    for k in ["right"] * 7 + ["]"] * 4 + ["m", "down", "space", "tab"]:
        app.feed(Key(k))
    app.step(dt=0)
    assert scene.level == 8 and scene.luck == 1 and scene.seed == 5 and scene.name == "boss"
    assert scene.many is None and "1000 rolls" not in app.screen.front.text()
    app.feed(Key("m"))
    app.step(dt=0)
    assert scene.many["rolls"] == 1000 and "1000 rolls" in app.screen.front.text()
    assert scene.python().startswith("sample_tables()['boss'].roll(sample_forge(), 5, level=8, luck=1")
    got, _ = _scene("loot", build_parser().parse_args(["loot"]))
    assert isinstance(got, LootScene)
