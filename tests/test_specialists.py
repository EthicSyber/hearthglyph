import pytest

from hearthglyph.bench.rts_ui import RtsScene
from hearthglyph.bench.rtslooks import LOOKS, look_for, sprite
from hearthglyph.bench.unitedit import UnitEditor
from hearthglyph.engine.rts import HACK_TIME, KINDS, ORDERS, VERSUS, Field, UnitKind
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key

ROWS = ["#" * 24] + ["#" + "." * 22 + "#" for _ in range(8)] + ["#" * 24]


def run(f, seconds):
    for _ in range(int(seconds * 30)):
        f.step(1 / 30)


def test_the_new_kinds():
    for name in ("medic", "sniper", "rocketeer", "hacker", "apc", "buggy", "armory"):
        assert name in KINDS and name in LOOKS or KINDS[name].building
    assert {"medic", "sniper", "rocketeer", "hacker"} <= set(KINDS["barracks"].builds)
    assert {"apc", "buggy"} <= set(KINDS["factory"].builds) and "armory" in KINDS["yard"].builds
    assert all(KINDS[n].needs == ("armory",) for n in ("sniper", "rocketeer", "hacker"))
    assert VERSUS["rail"]["none"] > 1 > VERSUS["rail"]["heavy"] and VERSUS["rocket"]["heavy"] > 1 > VERSUS["rocket"]["none"]
    assert {"board", "unload"} <= set(ORDERS) and HACK_TIME == 3.0
    for name in ("medic", "hacker", "apc"):
        assert UnitKind.from_data(KINDS[name].to_data()) == KINDS[name]
    with pytest.raises(HearthValueError):
        UnitKind("x", "x", heal=-1)
    for name in ("medic", "sniper", "rocketeer", "hacker", "apc", "buggy"):
        assert len(sprite(look_for(KINDS[name]), "attack", 0, 0.0, (16, 8), "#5aa8ff")) == 8


def test_medics_heal_soldiers_not_machines():
    f = Field(ROWS, fog=False)
    s = f.add("soldier", 1, 3, 3)
    tank = f.add("tank", 1, 5, 3)
    s.hp, tank.hp = 10, 50
    m = f.add("medic", 1, 4, 3)
    run(f, 3)
    assert 10 + 8 <= s.hp <= 10 + 9 and tank.hp == 50 and m.healing is s and "healing" in m.doing
    far = f.add("soldier", 1, 10, 3)
    far.hp = 5
    s.hp = s.kind.hp
    run(f, 6)
    assert m.distance(far) <= m.kind.reach + 0.5 and far.hp > 5                     # it went to them
    assert f.can_heal(s) and not f.can_heal(tank)


def test_hackers_take_machines_over_for_a_while():
    f = Field(ROWS, fog=False)
    tank = f.add("tank", 2, 12, 5)
    h = f.add("hacker", 1, 6, 5)
    heard = []
    f.on_event = lambda name, data: heard.append((name, data.get("team"))) if name in ("hacked", "released") else None
    assert f.can_hack(tank) and not f.can_hack(f.add("soldier", 2, 20, 2)) and f.can_hack(f.add("turret", 2, 20, 7))
    f.command([h], "attack", target=tank)
    run(f, 2)
    assert 0 < h.hacked < HACK_TIME and "hacking a tank" in h.doing and tank.team == 2
    run(f, 3)
    assert tank.team == 1 and tank.taken_from == 2 and ("hacked", 1) in heard and h.order is None
    h.hp = 0
    run(f, KINDS["hacker"].hacks)
    assert tank.team == 2 and ("released", 2) in heard


def test_carriers():
    f = Field(ROWS, fog=False)
    apc = f.add("apc", 1, 6, 6)
    riders = [f.add("soldier", 1, 2 + i, 2) for i in range(8)]
    assert not f.can_board(f.add("tank", 1, 18, 2), apc) and not f.can_board(f.add("soldier", 2, 18, 4), apc)
    taken = f.command(riders, "board", target=apc)
    assert taken == 8
    run(f, 5)
    assert len(apc.cargo) == 6 and all(u not in f.units for u in apc.cargo)            # six fit
    left = [u for u in riders if u not in apc.cargo]
    assert len(left) == 2 and all(u in f.units for u in left)
    f.command([apc], "unload", at=(18.5, 6.5))
    run(f, 6)
    assert not apc.cargo and all(u in f.units for u in riders) and all(u.aboard is None for u in riders)
    assert sum(1 for u in riders if abs(u.x - 18.5) < 3) == 6
    f.command(riders[:3], "board", target=apc)
    run(f, 6)
    assert len(apc.cargo) == 3
    apc.hp = 0
    f.step(1 / 30)
    assert all(u in f.units and u.hp == u.kind.hp // 2 for u in riders[:3])          # out, and hurt


def test_the_lab():
    scene = RtsScene(level=0)
    app = App(scene, headless=(110, 32))
    f = scene.field
    apc = f.add("apc", 1, 16, 20)
    mine = [u for u in f.units if u.kind.name == "soldier" and u.team == 1]
    scene.sel.set(mine)
    scene.smart(apc.at)
    assert scene.message.startswith(f"{len(mine)} boarding the apc")
    for _ in range(30 * 6):
        app.step(dt=1 / 30)
    assert len(apc.cargo) == len(mine)
    scene.sel.set([apc])
    app.step(dt=0)
    assert f"carrying {len(mine)}/6" in app.screen.front.text()
    app.feed(Key.parse("d"))
    app.step(dt=0)
    assert scene.message == f"{len(mine)} let out." and not apc.cargo
    tank = f.add("tank", 2, 20, 22)
    h = f.add("hacker", 1, 18, 22)
    scene.sel.set([h])
    scene.smart(tank.at)
    for _ in range(30 * 5):
        app.step(dt=1 / 30)
    assert tank.team == 1 and scene.message.startswith("Your hacker took their tank")


def test_the_unit_editor():
    ed = UnitEditor()
    App(ed, headless=(120, 34))
    ed.row = [u["name"] for u in ed.items].index("medic")
    keys = {f.key for f in ed.fields("units")}
    assert {"heal", "hacks", "holds"} <= keys
    assert ed.value(next(f for f in ed.fields("units") if f.key == "heal")) == 3.0
