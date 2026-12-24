import json
import math

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.rts_ui import RtsScene
from hearthglyph.bench.unitedit import ARENA, UnitEditor
from hearthglyph.engine.rts import (ABOUT, KINDS, RESOURCES, TERRAINS, VERSUS, about_from_data, load_rules, save_rules,
                                    terrain_from_data)
from hearthglyph.term import App, Key


def press(app, *keys):
    for k in keys:
        app.feed(Key.parse(k))
    app.step(dt=0)


def field(ed, key):
    return next(f for f in ed.fields(ed.names[ed.which]) if f.key == key)


def test_the_four_lists_and_who_beats_whom():
    ed = UnitEditor()
    assert ed.names == ["units", "buildings", "weapons", "armours", "ground", "resources"]
    assert ed.resources() == RESOURCES and ed.stores() == ["crystal"]
    assert ed.terrain() == TERRAINS
    assert {u["name"] for u in ed.lists["units"]} == {k.name for k in KINDS.values() if not k.building}
    assert {b["name"] for b in ed.lists["buildings"]} == {k.name for k in KINDS.values() if k.building}
    assert ed.weapons() == list(VERSUS) and set(ed.armours()) == {a for r in VERSUS.values() for a in r}
    kinds, versus, about = ed.rules()
    assert kinds == KINDS and versus == VERSUS and about == ABOUT
    tank, soldier = KINDS["tank"], KINDS["soldier"]
    assert ed.duel(tank, soldier, versus) < ed.duel(soldier, tank, versus)
    assert ed.duel(soldier, KINDS["harvester"], versus) < math.inf
    assert ed.duel(KINDS["harvester"], soldier, versus) == math.inf


def test_changes_that_break_the_rules_are_refused():
    ed = UnitEditor()
    app = App(ed, headless=(120, 34))
    ed.row = [u["name"] for u in ed.items].index("tank")
    assert not ed.set_value(field(ed, "name"), "soldier")          # taken
    assert not ed.set_value(field(ed, "speed"), 0)                 # a unit must move
    assert ed.set_value(field(ed, "damage"), 45) and ed.rules()[0]["tank"].damage == 45
    press(app, "ctrl+z")
    assert ed.rules()[0]["tank"].damage == KINDS["tank"].damage


def test_renames_follow_through():
    ed = UnitEditor()
    ed.which, ed.row = 1, [b["name"] for b in ed.lists["buildings"]].index("barracks")
    assert ed.set_value(field(ed, "name"), "hall")
    kinds = ed.rules()[0]
    assert "hall" in kinds and all("barracks" not in (k.needs + k.builds) for k in kinds.values())
    assert any("hall" in k.builds for k in kinds.values())
    ed.which, ed.row = 3, ed.armours().index("heavy")
    assert ed.set_value(field(ed, "name"), "plate")
    kinds, versus, _ = ed.rules()
    assert kinds["tank"].armour == "plate" and versus["shell"]["plate"] == VERSUS["shell"]["heavy"]
    ed.which, ed.row = 2, ed.weapons().index("bolt")
    assert ed.set_value(field(ed, "name"), "lance")
    assert all(k.weapon != "bolt" for k in ed.rules()[0].values())


def test_new_armours_and_weapons():
    ed = UnitEditor()
    app = App(ed, headless=(120, 34))
    press(app, "tab", "tab", "tab", "n")
    new = ed.item["name"]
    assert all(versus[new] == 1.0 for versus in ed.rules()[1].values())
    press(app, "x")
    assert new not in ed.armours() and all(new not in r for r in ed.rules()[1].values())
    press(app, "tab", "tab", "tab", "n")                            # units: a copy of the soldier
    assert ed.item["name"] == "soldier-copy" and "soldier-copy" in ed.rules()[0]


def test_save_and_open_again(tmp_path):
    path = tmp_path / "rules.json"
    ed = UnitEditor(path)
    App(ed, headless=(120, 34))
    ed.which, ed.row = 2, 0
    assert ed.set_value(field(ed, "about"), "Old and sharp.")
    ed.which, ed.row = 0, 0
    assert ed.set_value(field(ed, "hp"), 75)
    ed.save()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert about_from_data(data)["blade"] == "Old and sharp."
    kinds, versus = load_rules(path)
    assert kinds["soldier"].hp == 75 and versus == VERSUS
    again = UnitEditor(path)
    assert again.rules()[0]["soldier"].hp == 75 and again.rules()[2]["blade"] == "Old and sharp."
    save_rules(tmp_path / "plain.json", KINDS, VERSUS)
    assert UnitEditor(tmp_path / "plain.json").rules()[:2] == (KINDS, VERSUS)


def test_a_trial_in_the_lab_and_back():
    ed = UnitEditor()
    app = App(ed, headless=(120, 34))
    ed.row = [u["name"] for u in ed.items].index("tank")
    press(app, "v")
    assert ed.others()[ed.against] == "ranger"
    press(app, "g")
    lab = app.scene
    assert isinstance(lab, RtsScene) and lab.title == f"{ARENA} tanks against {ARENA} rangers"
    mine = [u for u in lab.field.units if u.team == 1]
    assert len(mine) == ARENA and all(u.kind.name == "tank" for u in mine)
    app.step(dt=1 / 30)
    assert not lab.over                                               # no buildings: not lost at once
    for _ in range(30 * 30):
        lab.field.step(1 / 30)
    assert not any(u.alive for u in lab.field.units if u.team == 2)
    press(app, "q")
    assert app.scene is ed


def test_kinds_of_ground(tmp_path):
    path = tmp_path / "rules.json"
    ed = UnitEditor(path)
    app = App(ed, headless=(120, 34))
    press(app, "tab", "tab", "tab", "tab")
    assert ed.names[ed.which] == "ground" and "grass" in app.screen.front.text()
    ed.row = [g["key"] for g in ed.items].index("%")
    app.step(dt=0)
    assert "burns 12 a second" in app.screen.front.text()
    assert not ed.set_value(field(ed, "key"), "%%")                 # one character
    assert not ed.set_value(field(ed, "key"), ".")                  # grass has it
    assert ed.set_value(field(ed, "harm"), 30.0)
    press(app, "n")
    new = ed.item
    assert len(new["key"]) == 1 and new["key"] not in TERRAINS and new["name"] == "lava (copy)"
    assert ed.set_value(field(ed, "name"), "magma") and ed.set_value(field(ed, "text"), "^^")
    ed.save()
    ground = terrain_from_data(json.loads(path.read_text(encoding="utf-8")))
    assert ground["%"].harm == 30 and ground[new["key"]].name == "magma" and ground[new["key"]].look[0] == "^^"
    again = UnitEditor(path)
    assert again.terrain() == ground
    for row in range(len(ed.items)):                               # every impassable one gone: refused
        if not ed.lists["ground"][row].get("walk", True):
            ed.row = row
            ed.set_value(field(ed, "walk"), True)
    assert any(not t.walk for t in ed.terrain().values())


def test_resources_and_other_costs(tmp_path):
    path = tmp_path / "rules.json"
    ed = UnitEditor(path)
    app = App(ed, headless=(120, 34))
    for _ in range(5):
        press(app, "tab")
    assert ed.names[ed.which] == "resources"
    ed.row = [r["name"] for r in ed.items].index("crystal")
    app.step(dt=0)
    assert "needed by: lancer" in app.screen.front.text() and "found in: crystal" in app.screen.front.text()
    press(app, "n")
    assert ed.item["name"] == "crystal-copy"
    assert ed.set_value(field(ed, "name"), "spice") and ed.set_value(field(ed, "worth"), 2)
    assert "spice" in ed.stores() and "found in: no ground yet" in (app.step(dt=0) or app.screen.front.text())
    ed.which, ed.row = 0, [u["name"] for u in ed.lists["units"]].index("lancer")
    assert not ed.set_value(field(ed, "costs"), {"mithril": 5})     # nothing fills it
    assert ed.set_value(field(ed, "costs"), {"spice": 40, "crystal": 10})
    assert ed.rules()[0]["lancer"].price == {"money": 400, "crystal": 10, "spice": 40}
    ed.row = [u["name"] for u in ed.lists["units"]].index("harvester")
    assert not ed.set_value(field(ed, "digs"), ["mithril"])
    assert ed.set_value(field(ed, "digs"), ["ore", "spice"])
    ed.which, ed.row = 4, [g["key"] for g in ed.lists["ground"]].index("&")
    assert ed.set_value(field(ed, "yields"), "spice")
    ed.save()
    data = json.loads(path.read_text(encoding="utf-8"))
    from hearthglyph.engine.rts import resources_from_data
    assert resources_from_data(data)["spice"].worth == 2 and terrain_from_data(data)["&"].yields == "spice"
    assert UnitEditor(path).rules()[0]["harvester"].digs == ("ore", "spice")


def test_from_the_command_line(tmp_path):
    scene, name = _scene("unitedit", build_parser().parse_args(["unitedit", str(tmp_path / "r.json")]))
    assert isinstance(scene, UnitEditor) and name == "unitedit" and scene.path == str(tmp_path / "r.json")
    App(scene, headless=(120, 34)).step(dt=0)
