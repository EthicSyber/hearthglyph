"""Weapons and enemies as files, the sums of a fight, their editor and its arena."""
import json
import math
from dataclasses import replace

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.armouryedit import Arena3D, ArmouryEditor
from hearthglyph.bench.modeledit import ModelEditor
from hearthglyph.bench.worldedit import WorldEditor
from hearthglyph.engine.armoury3d import STOCK, Armoury3D, armoury_beside, hits, lasts, per_second, takes
from hearthglyph.engine.kit3d import load_kit
from hearthglyph.engine.level3d import Level3D
from hearthglyph.engine.math3d import Vec3
from hearthglyph.engine.shoot3d import FOES, WEAPONS, Battle3D, Foe3D, Shooter3D, Weapon3D, model_of
from hearthglyph.engine.world3d import Mover3D, World3D, block
from hearthglyph.errors import CorruptSaveError, HearthglyphException, HearthValueError, StorageError
from hearthglyph.term import App, Key, Mouse

AXE = replace(WEAPONS["sword"], name="axe", damage=60, every=0.9)
BRUTE = replace(FOES["skeleton"], name="brute", hp=150, scale=1.3)


def test_there_and_back(tmp_path):
    pot = Weapon3D("pot", "bolt", "", damage=15, splash=2)
    arm = Armoury3D([AXE, replace(STOCK["spark"], damage=3)], [BRUTE, replace(BRUTE, name="thrower", throws=pot)])
    assert arm.weapons["pot"] is pot                                          # what they throw comes along
    path = arm.save(tmp_path / "armoury.json")
    back = Armoury3D.load(path)
    assert back == arm and back.folder == tmp_path
    text = path.read_text(encoding="utf-8")
    assert '"scale": 1.3' in text and '"radius"' not in text and text.count("\n") < 16   # only what's different, one to a line
    assert back.kinds["thrower"].throws == pot and back.kinds["wisp"].throws.damage == 3 and back.arms["crossbow"] is WEAPONS["crossbow"]
    every = Armoury3D(STOCK.values(), FOES.values())
    assert Armoury3D.from_data(json.loads(json.dumps(every.to_data()))) == every and every.kinds == FOES
    assert armoury_beside(tmp_path) == arm and armoury_beside(tmp_path / "nowhere") == Armoury3D()
    Armoury3D([AXE]).save(path)
    assert armoury_beside(tmp_path) == Armoury3D([AXE])                       # read again


@pytest.mark.parametrize("wrong", [
    {"name": ""}, {"name": "health"}, {"name": "x" * 30}, {"name": "x", "damage": "lots"}, {"name": "x", "damage": -1}, {"name": "x", "wings": 2},
    {"name": "x", "way": "wish"}, {"name": "x", "model": "../axe.obj"}, {"name": "x", "model": "spoon"}, {"name": "x", "held": [1, 2]},
    {"name": "x", "color": "loud"}, {"name": "x", "every": 0}, {"name": "x", "clip": True}, {"name": 3}, {}])
def test_weapons_that_make_no_sense(wrong):
    with pytest.raises(CorruptSaveError):
        Armoury3D.from_data({"format": 1, "weapons": [wrong]})


def test_files_that_make_no_sense(tmp_path):
    for bad in ([], {"format": 2}, {"format": 1, "foes": {}}, {"format": 1, "foes": [{"name": "x", "throws": "nothing"}]},
                {"format": 1, "foes": [{"name": "x", "model": ""}]}, {"format": 1, "weapons": [{"name": "x"}, {"name": "x"}]}):
        with pytest.raises(CorruptSaveError):
            Armoury3D.from_data(bad)
    with pytest.raises(StorageError):
        Armoury3D.load(tmp_path / "none.json")
    (tmp_path / "armoury.json").write_text("{nope", encoding="utf-8")
    with pytest.raises(CorruptSaveError, match="armoury.json"):
        Armoury3D.load(tmp_path / "armoury.json")
    with pytest.raises(HearthValueError):                                      # two different sparks
        Armoury3D([Weapon3D("pot", "bolt", "")], [replace(BRUTE, throws=Weapon3D("pot", "bolt", "", damage=1))])


@pytest.mark.parametrize("name", ["sword", "crossbow", "staff"])
@pytest.mark.parametrize("hp", [70, 260, 700])
def test_the_sums_are_what_happens(name, hp):
    w = World3D([block((-20, -1, -20), (20, 0, 20))])
    foe = replace(FOES["golem"], hp=hp, speed=0, damage=0, flinch=0, sight=0.1)
    gun = replace(WEAPONS[name], push=0.0)
    heard = []
    b = Battle3D(w, Mover3D(w, (0, 0, 0)), [Foe3D(w, foe, (0, 0, -1.7))], (name,), {"bolts": 99, "embers": 99},
                 lambda e, x: heard.append((b.t, e)), arms={name: gun}, seed=1)
    b.health = 1e9                                                             # a burst this near hurts you too
    while b.left and b.t < 60:
        b.fire(Vec3(0, -0.2, -1))
        b.update(1 / 120)
    shots = [t for t, e in heard if e == "fire"]
    assert len(shots) == hits(gun, foe) and shots[-1] - shots[0] == pytest.approx(takes(gun, foe), abs=0.02 * len(shots) + 0.02)


def test_kinds_of_damage(tmp_path):
    stone = replace(FOES["golem"], name="stone", takes=(("blunt", 1.5), ("pierce", 0.1)))
    maul = Weapon3D("maul", "swing", "sword", damage=50, hits="blunt")
    assert WEAPONS["crossbow"].kind == "pierce" and WEAPONS["sword"].kind == "cut" and WEAPONS["staff"].kind == "fire" and maul.kind == "blunt"
    assert stone.taken("pierce") == 0.1 and stone.taken("fire") == 1.0
    assert hits(WEAPONS["crossbow"], stone) == math.ceil(260 / 3) and hits(maul, stone) == 4
    w = World3D([block((-20, -1, -20), (20, 0, 20))])
    heard = []
    b = Battle3D(w, Mover3D(w, (0, 0, 0)), [Foe3D(w, stone, (0, 0, -1.7))], ("crossbow",), {"bolts": 9}, lambda e, x: heard.append(e), seed=1)
    b.fire(Vec3(0, -0.2, -1))
    assert b.foes[0].hp == pytest.approx(257) and "shrug" in heard
    arm = Armoury3D([maul], [stone])
    back = Armoury3D.from_data(json.loads(json.dumps(arm.to_data())))
    assert back == arm and arm.to_data()["foes"][0]["takes"] == {"blunt": 1.5, "pierce": 0.1}
    for wrong in ({"name": "x", "hits": "ice"}, ):
        with pytest.raises(CorruptSaveError):
            Armoury3D.from_data({"format": 1, "weapons": [wrong]})
    for wrong in ({"name": "x", "takes": {"ice": 1}}, {"name": "x", "takes": {"cut": -1}}, {"name": "x", "takes": [1]}):
        with pytest.raises(CorruptSaveError):
            Armoury3D.from_data({"format": 1, "foes": [wrong]})


def test_how_long_you_last():
    w = World3D([block((-20, -1, -20), (20, 0, 20))])
    b = Battle3D(w, Mover3D(w, (0, 0, 0)), [Foe3D(w, FOES["golem"], (0, 0, -1.7), 180)], (), seed=2)
    began = None
    while b.alive and b.t < 60:
        if began is None and b.foes[0].state == "attack":
            began = b.t
        b.update(1 / 60)
    n, seconds = lasts(FOES["golem"])
    assert n == 4 and b.t - began == pytest.approx(seconds, rel=0.15)
    assert lasts(FOES["wisp"], throwing=True)[0] == 10 and lasts(BRUTE, throwing=True) == (math.inf, math.inf)
    harmless = replace(AXE, damage=0)
    assert hits(harmless, BRUTE) == takes(harmless, BRUTE) == math.inf and per_second(harmless) == 0
    assert per_second(WEAPONS["sword"]) == 68 and per_second(WEAPONS["crossbow"]) == pytest.approx(180 / 5)


def test_levels_use_the_armoury_beside_them(tmp_path):
    load_kit("sword").save(tmp_path / "axe.obj")
    lv = Level3D("Hall", sky="none", start=(0, 0.4, 5, 0))
    lv.add("room", low=[-5, 0, -9], high=[5, 4, 7])
    lv.folder = tmp_path
    with pytest.raises(HearthValueError, match="brute"):
        lv.add("foe", at=[0, 0.4, -6], foe="brute")
    Armoury3D([replace(AXE, model="axe.obj")], [BRUTE, replace(FOES["skeleton"], hp=5)]).save(tmp_path / "armoury.json")
    lv.add("foe", at=[0, 0.4, -6], foe="brute")
    lv.add("foe", at=[2, 0.4, -6], foe="skeleton")
    lv.add("weapon", at=[0, 0.4, 4], weapon="axe")
    with pytest.raises(HearthValueError):
        lv.add("weapon", at=[0, 0.4, 4], weapon="spark")                      # there's nothing of it to pick up
    lv.save(tmp_path / "hall.json")
    sc = Shooter3D(Level3D.load(tmp_path / "hall.json"), mode="quadrant")
    app = App(sc, headless=(80, 24))
    app.step(dt=0.01)
    assert [f.hp for f in sc.battle.foes] == [150, 5]
    app.held.press("up")
    for _ in range(12):
        app.step(dt=0.05)
    assert sc.battle.weapon.name == "axe" and sc.battle.weapon.damage == 60
    was = model_of(str(tmp_path / "axe.obj"))
    assert model_of(str(tmp_path / "axe.obj")) is was
    (tmp_path / "axe.obj").unlink()
    with pytest.raises(StorageError, match="axe.obj"):
        Level3D.load(tmp_path / "hall.json").build()
    (tmp_path / "armoury.json").unlink()
    with pytest.raises(HearthValueError, match="brute"):
        Level3D.load(tmp_path / "hall.json").build()
    lv.armoury = Armoury3D([AXE], [BRUTE])                                    # or one of the program's
    assert Shooter3D(lv.copy(), mode="quadrant").battle.foes[0].hp == 150


def open_editor(path, size=(120, 34)):
    ed = ArmouryEditor(path, mode="quadrant")
    app = App(ed, headless=size)

    def press(*keys):
        for k in keys:
            app.feed(Key(k))
            app.step(dt=0.02)
    app.step(dt=0.02)
    return ed, app, press


def test_editing_the_armoury(tmp_path):
    path = tmp_path / "armoury.json"
    ed, app, press = open_editor(path)
    text = app.screen.front.text()
    assert "34 an attack, 68 a second" in text and "golem" in text and not ed.dirty
    press("n")                                                               # a copy of the sword
    assert ed.item["name"] == "sword-copy"
    names = [f.label for f in ed.fields("weapons")]

    def field(label):
        return ed.fields(ed.names[ed.which])[[f.label for f in ed.fields(ed.names[ed.which])].index(label)]
    assert "held up" in names and ed.set_value(field("name"), "axe") and ed.set_value(field("damage"), 60.0)
    assert ed.set_value(field("held size"), 1.1) and ed.item["held"][3] == 1.1 and ed.value(field("held right")) == 0.31
    assert not ed.set_value(field("name"), "staff") and ed.item["name"] == "axe"     # there's one already
    ed.row = 0
    ed.changed()
    assert not ed.set_value(field("name"), "blade")                            # hearthglyph's keep their names
    press("x")
    assert len(ed.items) == 5                                                  # and stay
    ed.set_value(field("damage"), 99.0)
    app.step(dt=0.02)
    assert "sword ~" in app.screen.front.text() and ed.arm.weapons["sword"].damage == 99
    press("x")
    assert ed.item["damage"] == 34 and set(ed.arm.weapons) == {"axe"}          # as it came
    press("ctrl+z", "ctrl+z")
    assert ed.item.get("damage") == 34.0
    # enemies
    press("tab", "down", "n")
    takes = {f.label: f for f in ed.fields("enemies")}
    assert ed.set_value(takes["takes pierce"], 0.2) and ed.item["takes"] == {"pierce": 0.2} and ed.value(takes["takes cut"]) == 1.0
    assert ed.set_value(takes["takes pierce"], 1.0) and "takes" not in ed.item
    assert ed.set_value(takes["summons"], "skeleton") and ed.item["summon_at"] == [0.5]
    assert ed.set_value(takes["summons at"], "66% 33%")
    assert ed.item["summon_at"] == [0.66, 0.33] and ed.value(takes["summons at"]) == "66% 33%" and ed.thing.summon_at == (0.66, 0.33)
    assert not ed.set_value(takes["summons at"], "lots")
    assert ed.set_value(takes["summons at"], "") and "summons" not in ed.item and "summon_at" not in ed.item
    ed.set_value(field("throws"), "staff")
    ed.set_value(field("name"), "hurler")
    assert ed.thing.throws == WEAPONS["staff"]
    press("ctrl+s")
    assert not ed.dirty and Armoury3D.load(path).kinds["hurler"].throws.name == "staff"
    # a weapon that's thrown takes a new name along with it
    press("tab")
    ed.row = [i["name"] for i in ed.items].index("staff")
    press("n")
    ed.set_value(field("name"), "torch")
    ed.lists["enemies"][-1]["throws"] = "torch"
    ed.set_value(field("name"), "brand")
    assert next(e for e in ed.lists["enemies"] if e.get("throws") == "brand")
    press("q")
    assert app.scene is not ed                                                 # it asks first
    press("escape")
    again, app, press = open_editor(path, (80, 14))                            # too small for every field
    app.feed(Mouse(3, 4, "left", "press"))
    app.step(dt=0.02)
    assert again.row == 2 and again.pane == "list"
    app.feed(Mouse(30, 4, "left", "press"))
    press(*["down"] * 14)
    assert again.pane == "fields" and again.field == 16 and "sound" in app.screen.front.text()


def test_the_arena(tmp_path):
    ed, app, press = open_editor(tmp_path / "armoury.json")
    press("down", "v", "+", "g")
    sc = app.scene
    assert isinstance(sc, Arena3D) and [f.kind.name for f in sc.battle.foes] == ["golem"] * 3 and sc.battle.weapon.name == "crossbow"
    press("escape", "down", "down", "g")
    assert app.scene is not ed and not isinstance(app.scene, Arena3D)           # nobody can hold a spark
    press("enter")
    press("tab", "down", "down", "-", "-", "g")
    sc = app.scene
    assert isinstance(sc, Arena3D) and sc.foes == 1 and sc.battle.weapons == ["sword", "crossbow", "staff"]
    foe = sc.battle.foes[0]
    sc.battle.harm(foe, 1000)
    app.step(dt=0.02)
    assert "Beaten in" in app.screen.front.text()
    press("enter")
    assert sc.battle.left == 1 and sc.battle.foes[0] is not foe
    for _ in range(100):
        app.step(dt=0.1)
    assert sc.battle.health < 100                                              # it finds you
    press("escape")
    assert app.scene is ed


def test_from_the_level_editor(tmp_path):
    load_kit("skeleton").save(tmp_path / "bones.obj")
    lv = Level3D("Hall", sky="none", start=(0, 0.4, 5, 0))
    lv.add("room", low=[-5, 0, -9], high=[5, 4, 7])
    lv.save(tmp_path / "hall.json")
    ed = WorldEditor(tmp_path / "hall.json", mode="quadrant")
    app = App(ed, headless=(120, 36))
    app.step(dt=0.01)
    app.feed(Key("ctrl+e"))
    app.step(dt=0.01)
    inner = app.scene
    assert isinstance(inner, ArmouryEditor)
    for k in ("tab", "n"):
        app.feed(Key(k))
        app.step(dt=0.01)
    f = {f.label: f for f in inner.fields("enemies")}
    assert f["model"].choices[0] == "bones.obj" and inner.set_value(f["model"], "bones.obj") and inner.set_value(f["name"], "bones")
    app.feed(Key("e"))
    app.step(dt=0.01)
    assert isinstance(app.scene, ModelEditor)
    for k in ("q", "ctrl+s", "q"):
        app.feed(Key(k))
        app.step(dt=0.01)
    assert app.scene is ed and ed.fighting("foe") == ("skeleton", "golem", "wisp", "bones")
    ed.choose("foe", foe="bones")
    ed.put()
    assert ed.item["foe"] == "bones" and len(ed.world.actors) == 1 and "bones" in ed.options("foe") and not ed.trouble
    (tmp_path / "armoury.json").write_text("{nope", encoding="utf-8")
    ed.rebuild()
    app.step(dt=0.01)
    assert "armoury.json" in ed.trouble and ed.fighting("foe")[-1] == "wisp"
    with pytest.raises(HearthglyphException):
        ArmouryEditor(tmp_path / "armoury.json")


def test_the_command(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    scene, _ = _scene("armouryedit", build_parser().parse_args(["armouryedit"]))
    assert isinstance(scene, ArmouryEditor) and str(scene.path) == "armoury.json"
