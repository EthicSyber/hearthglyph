import pytest

from hearthglyph.bench.rts_ui import RtsScene
from hearthglyph.bench.unitedit import UnitEditor
from hearthglyph.engine.commander import Commander
from hearthglyph.engine.rts import KINDS, Field, UnitKind, skirmish
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key, Mouse

ROWS = ["#" * 30] + ["#" + "." * 28 + "#" for _ in range(10)] + ["#" * 30]


def run(f, seconds):
    for _ in range(int(seconds * 30)):
        f.step(1 / 30)


def test_superweapon_kinds():
    spire = KINDS["spire"]
    assert spire.charge == 180 and spire.blast == 3.5 and spire.price == {"money": 2000, "crystal": 200}
    assert "spire" in KINDS["yard"].builds and UnitKind.from_data(spire.to_data()) == spire
    with pytest.raises(HearthValueError):
        UnitKind("x", "x", charge=10, blast=2)                      # a unit can't be one
    with pytest.raises(HearthValueError):
        UnitKind("x", "x", speed=0, charge=10)                      # no blast


def test_charging_and_striking():
    f = Field(ROWS, fog=False)
    f.add("plant", 1, 1, 1)
    spire = f.add("spire", 1, 1, 4)
    heard = []
    f.on_event = lambda name, data: heard.append(name)
    with pytest.raises(HearthValueError):
        f.strike(spire, (20.5, 5.5))
    run(f, 90)
    assert 89 < spire.charged < 91 and not f.ready_to_strike(spire)
    run(f, 91)
    assert f.ready_to_strike(spire) and heard.count("charged") == 1
    soldiers = [f.add("soldier", 2, 20 + i, 5) for i in range(3)]
    far = f.add("soldier", 2, 27, 9)
    tank = f.add("tank", 2, 20, 6)
    factory = f.add("factory", 2, 22, 6)
    hit = f.strike(spire, (21.0, 5.5))
    assert set(hit) == {*soldiers, tank, factory} and far not in hit and "strike" in heard
    assert not any(s.alive for s in soldiers) and not tank.alive and far.hp == far.kind.hp
    assert factory.hp == 600 - 360                                  # shells do more to buildings
    assert spire.charged == 0 and not f.ready_to_strike(spire)


def test_low_power_charges_slowly():
    f = Field(ROWS, fog=False)
    spire = f.add("spire", 1, 1, 4)                                # no plant: low power
    assert f.low_power(1)
    run(f, 60)
    assert 29 < spire.charged < 31


def test_the_computer_fires_where_it_hurts():
    f = skirmish(fog=False)
    them = Commander(f, 2, level=5)
    spire = f.add("spire", 2, 76, 22)
    spire.charged = spire.kind.charge
    them.think()
    assert spire.charged == 0                                       # it's fired
    yard = next(u for u in f.units if u.kind.name == "yard" and u.team == 1)
    assert yard.hp < yard.kind.hp


def test_the_computer_builds_one_when_rich():
    f = skirmish(fog=False)
    me = Commander(f, 1, level=5)
    f.add("factory", 1, 14, 22)
    for name in ("plant", "barracks", "refinery", "plant", "turret", "barracks", "plant", "turret", "refinery",
                 "plant", "turret"):
        f.ready.setdefault(1, []).append(name)
    me.think()
    f.money[1], f.stock[1] = 9000, {"crystal": 500}
    yard = next(u for u in f.units if u.kind.name == "yard" and u.team == 1)
    yard.queue.clear()
    me.think()
    assert "spire" in yard.queue or "spire" in f.ready.get(1, [])


def test_the_lab_fires_one():
    scene = RtsScene(level=0)
    app = App(scene, headless=(110, 32))
    f = scene.field
    spire = f.add("spire", 1, 13, 22)
    scene.sel.set([spire])
    app.feed(Key.parse("u"))
    app.step(dt=0)
    assert scene.message == "The spire is 0% charged." and scene.mode == ""
    spire.charged = spire.kind.charge - 0.05
    app.step(dt=0.1)
    assert scene.message.startswith("Your spire is charged")
    app.feed(Key.parse("u"))
    app.step(dt=0)
    assert scene.mode == "strike" and "charged: u strikes" in app.screen.front.text()
    target = next(u for u in f.units if u.kind.name == "yard" and u.team == 2)
    scene.look_at(target.at)
    app.step(dt=0)
    cell = scene._cell(*target.at)
    app.feed(Mouse(cell[0], cell[1], "left", "press"))
    app.step(dt=0)
    assert scene.message.startswith("Strike!") and target.hp < target.kind.hp and spire.charged == 0


def test_the_unit_editor_shows_superweapons():
    ed = UnitEditor()
    app = App(ed, headless=(120, 34))
    app.feed(Key.parse("tab"))
    app.step(dt=0)
    ed.row = [b["name"] for b in ed.items].index("spire")
    app.step(dt=0)
    assert "a superweapon: 300 (shell)" in app.screen.front.text()
