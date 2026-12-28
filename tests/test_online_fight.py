"""Hosting, joining and choosing a fight between two computers: both in this process, over real sockets."""
from __future__ import annotations

import copy
import json
from dataclasses import replace

import pytest

from hearthglyph.engine import online
from hearthglyph.engine.fight import TRAINEE, Character
from hearthglyph.engine.netversus import OnlineVersus
from hearthglyph.engine.online import MOST_PIECES, OnlineFight, OnlineSelect, Parcels, check_fighter, check_stage
from hearthglyph.engine.roster import ROSTER
from hearthglyph.engine.stage import STAGES, Layer, Stage
from hearthglyph.engine.versus import Cpu
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.games.duel import DuelMenu, fighters, stages
from hearthglyph.term import App, Key, Paste
from hearthglyph.term.link import Link

from loopback import joined

WICK = replace(TRAINEE, name="Wick", walk=2, hp=900)
YARD = Stage("The Yard", 400, layers=[Layer("sun", 0.1, "#f0a050"), Layer("prop", 0.5, prop="tree", gap=60)])


class Clock:
    now = 50.0

    def __call__(self):
        return self.now


class Pair:
    """Two players choosing, each in an app of their own, with a clock they share."""

    def __init__(self, spoil=None, sides=({}, {}), **say):
        self.clock = Clock()
        host = Link.host(0, "k", "127.0.0.1", clock=self.clock)
        self.links = joined(host, Link.join("127.0.0.1", "k", host.port, clock=self.clock))
        for _ in range(2000):
            for link in self.links:
                link.poll()
            self.clock.now += 0.01
            if self.links[0].state == self.links[1].state == "open":
                break
        if spoil:
            for i, link in enumerate(self.links):
                link.spoil(*spoil, seed=i)
        self.left = []
        say = {"stages": stages(), "roster": ROSTER, "mode": "quadrant", "seed": 1, "rounds": 1, "seconds": 4, **say}
        self.selects = [OnlineSelect(link, me, name, back=lambda me=me: self.left.append(me), **{**say, **sides[me]})
                        for me, (link, name) in enumerate(zip(self.links, ("Ada", "Sam")))]
        self.apps = [App(scene, headless=(100, 30), mouse=False) for scene in self.selects]
        for app in self.apps:                                # drawn only when looked at, to be quick
            app.really_draw, app.draw = app.draw, lambda: None

    @property
    def scenes(self):
        return [app.scene for app in self.apps]

    def see(self, i):
        self.apps[i].really_draw()
        return self.apps[i].snapshot()

    def run(self, frames=1, until=None, only=None):
        for _ in range(frames):
            for i, app in enumerate(self.apps):
                if only in (None, i):
                    app.step(dt=1 / 60)
            self.clock.now += 1 / 60
            if until and until():
                return True
        return until is None

    def press(self, i, *keys, frames=15):
        for k in keys:
            self.apps[i].feed(Key(k))
        self.run(frames)

    def fighting(self):
        return all(isinstance(s, OnlineVersus) for s in self.scenes)

    def close(self):
        for link in self.links:
            link.close()


@pytest.fixture
def pair():
    made = []

    def make(*args, **say):
        made.append(Pair(*args, **say))
        return made[-1]
    yield make
    for p in made:
        p.close()


def test_choosing_fighting_and_choosing_again(pair):
    p = pair(spoil=(40, 20, 0.05))
    a, b = p.selects
    p.run(20)
    assert "Sam · " + ROSTER[1].name in p.see(0) and "Ada · " in p.see(1)
    p.press(1, "right", "c")
    assert f"Sam · {ROSTER[2].name}" in p.see(0) and a.costume[1] == 1
    p.press(1, "z")
    assert a.chosen == [False, True] and "Ada is still choosing" in p.see(1)
    p.press(0, "z")
    assert a.on_stage and b.on_stage and "ADA CHOOSES THE STAGE" in p.see(1)
    p.press(1, "right", "z")                                 # not for the guest to say
    assert b.on_stage and a.stage_i == 0
    p.press(0, "right", "right")
    assert stages()[2].name in p.see(1) and stages()[2].name in p.see(0)
    p.press(1, "x")
    assert not a.on_stage and a.chosen == [True, False]
    p.press(1, "z")
    p.apps[0].feed(Key("z"))
    assert p.run(60, until=p.fighting)
    left, right = p.scenes
    assert left.stage.name == right.stage.name == stages()[2].name and left.names == right.names == ("Ada", "Sam")
    assert left.match.characters[1].name == ROSTER[2].name
    assert left.match.characters[1].art.palette == right.match.characters[1].art.palette != ROSTER[2].art.palette
    assert p.apps[0].fps == 60
    for i, scene in enumerate(p.scenes):
        scene.cpus[i] = Cpu(i, 6, seed=i + 3)
    assert not left.handle(Key("f"))                         # not in the middle of a fight
    assert p.run(1200, until=lambda: left.finished and right.finished), (left.trouble, right.trouble)
    assert "other fighters" in p.see(0)
    p.press(1, "f", frames=1)
    assert right.choosing and "back to choosing" in p.see(1)
    assert p.run(60, until=lambda: p.scenes == [a, b]) and a.turn == b.turn == 1
    assert p.apps[0].fps == 30 and p.links[0].state == p.links[1].state == "open"
    p.run(30)
    assert a.cursor[0] == 0 and b.cursor[1] == 2 and not any(a.chosen + b.chosen)      # as they were, to change
    p.press(0, "z")
    p.press(1, "left", "left", "z")
    p.press(0, "z", frames=40)
    assert p.fighting() and not p.scenes[0].trouble
    one, two = p.scenes[0].match.characters                  # the same fighter: the right one changes costume
    assert one.name == two.name and one.art.palette != two.art.palette


def test_fighters_and_stages_the_other_side_doesnt_have(pair):
    p = pair(spoil=(30, 30, 0.2), sides=({"roster": [WICK, *fighters()], "stages": [YARD]}, {"roster": ROSTER}))
    a, b = p.selects
    p.run(30)
    assert "Ada · Wick" in p.see(1) and b.fighter(0) is None and not b.parcels.wanted      # not till it's chosen
    p.press(0, "z", frames=2)
    seen = []
    assert p.run(200, until=lambda: seen.append(b.notice()) or b.fighter(0) is not None)
    assert any("fetching Ada's fighter" in n for n in seen)
    assert b.fighter(0) == a.fighter(0) and "health 900 · walk 2" in p.see(1)
    p.press(1, "z", frames=60)
    assert a.on_stage and b.fighter(1).name == ROSTER[1].name
    assert "The Yard" in p.see(1)
    p.apps[0].feed(Key("z"))
    assert p.run(120, until=p.fighting)
    assert p.scenes[1].stage.to_data() == YARD.to_data() and p.scenes[1].match.width == 400
    p.run(200)
    assert not p.scenes[0].trouble and not p.scenes[1].trouble and p.scenes[1].match.phase == "fight"


def test_changing_your_mind_as_it_starts(pair):
    """However the two presses cross on the way, both fight or neither does."""
    ends = set()
    for gap in range(-8, 9, 2):
        p = pair(spoil=(60, 0, 0))
        p.press(0, "z", frames=30)
        p.press(1, "z", frames=30)
        assert all(s.on_stage for s in p.selects)
        first, last = (0, 1) if gap <= 0 else (1, 0)
        keys = {0: "z", 1: "x"}
        p.press(first, keys[first], frames=max(1, abs(gap)))
        p.press(last, keys[last], frames=60)
        both = [isinstance(s, OnlineVersus) for s in p.scenes]
        assert both[0] == both[1] and not any(s.trouble for s in p.scenes)
        ends.add(both[0])
        if not both[0]:
            assert p.selects[0]._going is None and p.selects[0].chosen == [True, False]
        p.close()
    assert ends == {True, False}


def test_leaving_and_being_left(pair):
    p = pair()
    p.run(20)
    p.press(0, "z")
    p.press(0, "escape")
    assert not p.selects[0].chosen[0]                        # esc takes back a choice first
    p.press(0, "escape")
    assert "leave?" in p.see(0)
    p.press(0, "escape")
    assert not p.selects[0].asking
    p.press(0, "escape", "q")
    assert p.left == [0] and p.selects[1].trouble == "Ada left" and "Ada left" in p.see(1)
    p.press(1, "enter")
    assert p.left == [0, 1]


def test_silence_and_closing_the_app(pair):
    p = pair()
    p.run(20)
    p.run(200, only=0)
    assert "waiting for Sam… 7 s" in p.see(0)
    p.apps[1].close()                                        # ctrl+c: nobody presses leave
    p.run(5, only=0)
    assert p.selects[0].trouble == "Sam left"


def test_different_versions(pair, monkeypatch):
    p = pair()
    real = p.selects[1].message
    p.selects[1].message = lambda: {**real(), "v": "9.9.9"}
    p.run(10)
    assert p.selects[0].trouble.startswith("Sam has hearthglyph 9.9.9 and you have ")


def test_nonsense_while_choosing(pair):
    p = pair()
    p.run(20)
    a, b = p.selects
    good = b.message()
    for bad in ({}, {"s": "0"}, {"s": True}, {"g": 1}, {"s": 0, "p": 7}, {"s": 0, "p": ["x" * 32, 0, 1, "zz"]},
                {**good, "r": -1}, {**good, "r": 99, "d": "short"}, {**good, "r": 99, "d": None},
                {**good, "r": 99, "w": "\x1b[2J"}, {**good, "r": 99, "ok": 1}, {**good, "r": 99, "c": 1 << 40},
                {**good, "r": 99, "ask": ["x", [0]]}, {**good, "s": 5, "ok": True}):
        if bad.get("ask") != ["x", [0]]:
            a._hear(bad)
        else:
            assert a.parcels.answer(bad["ask"]) == []
    assert a._theirs["r"] == good["r"] and not a.trouble and a.chosen == [False, False]
    host = a.message()
    for bad in ({"rules": None}, {"rules": [0, 99, False]}, {"rules": [2, "x", False]}, {"st": 3}, {"go": "x"}):
        assert b._read({**host, **bad}) is None
    assert b._read(host)["rules"] == (1, 4, False)
    with pytest.raises(HearthValueError):
        OnlineSelect(p.links[0], 3)


def test_a_fighter_that_cant_be_used(pair, monkeypatch):
    p = pair(sides=({"roster": [WICK]}, {}))
    a, b = p.selects
    data = WICK.to_data(compact=True)
    data["moves"][0]["startup"] = "soon"
    a._ids[0] = a.parcels.offer(data)                        # one that never went through the checks
    p.press(0, "z", frames=60)
    assert b.trouble.startswith("Ada's fighter can't be used")
    p.run(1)
    assert b.fighter(0) is None


def test_fighters_that_cant_be_sent_are_left_out(pair):
    broken = replace(TRAINEE, name="Giant", hp=10 ** 7)
    p = pair(sides=({"roster": [broken, WICK]}, {}))
    assert [c.name for c in p.selects[0].roster] == ["Wick"] and p.selects[0].left_out[0].startswith("Giant: ")
    with pytest.raises(HearthValueError, match="none of these"):
        OnlineSelect(p.links[0], 0, roster=[broken])


def test_checked_fighters():
    for ch in [*fighters(), *ROSTER, TRAINEE]:
        back = check_fighter(json.loads(json.dumps(ch.to_data(compact=True))))
        assert back.to_data() == Character.from_data(ch.to_data()).to_data()


def change(data, path, value):
    data = copy.deepcopy(data)
    at = data
    for k in path[:-1]:
        at = at[k]
    at[path[-1]] = value
    return data


@pytest.mark.parametrize("path, value", [
    (["hp"], float("inf")), (["hp"], 0), (["hp"], 10 ** 9), (["name"], "\x1b[31mred"), (["name"], ""), (["name"], "x" * 300),
    (["moves"], []), (["moves"], 5), (["moves", 0, "startup"], 2.5), (["moves", 0, "startup"], 50_000),
    (["moves", 0, "active"], True), (["moves", 0, "damage"], -5), (["moves", 0, "hitstop"], 90_000),
    (["moves", 0, "crouching"], "yes"), (["moves", 0, "nonsense"], 1), (["moves", 0, "hit"], [[0, 0]]),
    (["normals"], {"z": "no such"}), (["throw_button"], 4), (["commands"], [["236", 5, "jab"]]),
    (["art", "look", "head"], 90_000), (["art", "look", "thigh"], "long"), (["art", "look", "skin"], "skinny"),
    (["art", "palette", "a"], "beige-ish"), (["art", "palette", "a"], None), (["art", "fps"], 0),
    (["art", "frames"], {"idle": []}), (["art", "frames"], {"idle": [""]}), (["art", "frames"], {"idle": ["a" * 250]}),
    (["art", "frames"], {"idle": ["aa", "a"]}), (["art", "states", "idle"], [3]), (["art", "costumes"], {"x": {"a": "beige-ish"}}),
    (["art"], [1, 2]), (["walk"], "fast"), (["push"], None)])
def test_fighters_that_arent_right(path, value):
    data = json.loads(json.dumps(fighters()[0].to_data(compact=True)))
    with pytest.raises(CorruptSaveError):
        check_fighter(change(data, path, value))


def test_checked_stages():
    for st in [*stages(), *STAGES.values(), YARD]:
        assert check_stage(json.loads(json.dumps(st.to_data()))) == st
    good = json.loads(json.dumps(YARD.to_data()))
    for path, value in ((["width"], 50_000), (["sky"], []), (["sky"], ["blurple"]), (["floor"], 3), (["pattern"], "lava"),
                        (["layers", 0, "count"], 90_000), (["layers", 1, "gap"], 0.01), (["layers", 0, "size"], 9_000),
                        (["layers", 0, "seed"], 1.5), (["layers"], good["layers"] * 40), (["name"], 5)):
        with pytest.raises(CorruptSaveError):
            check_stage(change(good, path, value))
    for junk in (None, [], 3, {"layers": 3}, [[[[[[[[[[[[[[1]]]]]]]]]]]]]]):
        with pytest.raises(CorruptSaveError):
            check_stage(junk)
        with pytest.raises(CorruptSaveError):
            check_fighter(junk)


def test_parcels(monkeypatch):
    a, b = Parcels(), Parcels()
    data = {"rows": [[i * 7919 % 1009 for i in range(400)] for _ in range(20)], "x": 1.5}
    digest = a.offer(data)
    assert digest == b.offer(json.loads(json.dumps(data)))   # the same thing, the same name
    b = Parcels()
    assert b.ask() is None and not b.take([digest, 0, 1, "x"])        # nothing that wasn't asked for
    b.want(digest)
    assert b.ask() == [digest, [0]]
    rounds = 0
    while (ask := b.ask()) is not None:
        for piece in a.answer(ask)[rounds % 2:]:             # some go missing
            assert b.take(piece) and not b.take(piece)
        rounds += 1
        assert 0 <= b.progress <= 1 and rounds < 50
    assert b.got[digest] == data
    assert a.answer(["?", [0]]) == a.answer(None) == a.answer([digest, ["0", -1, 999]]) == []

    lie = a.offer({"other": 1})
    b.want("0" * 32)
    b.take(["0" * 32, 0, 1, a.mine[lie][0]])
    assert "0" * 32 in b.broken and not b.wanted
    b.want("1" * 32)
    assert not b.take(["1" * 32, 0, MOST_PIECES + 1, "x"]) and not b.take(["1" * 32, 0, 1, "x" * 5000])
    assert b.take(["1" * 32, 0, 1, "!!"]) and "1" * 32 in b.broken

    monkeypatch.setattr(online, "MOST_DATA", 1000)           # something that unzips to far more than it should
    c = Parcels()
    c.want(digest)
    while (ask := c.ask()) is not None:
        for piece in a.answer(ask):
            c.take(piece)
    assert digest in c.broken and digest not in c.got
    with pytest.raises(HearthValueError, match="too big"):
        c.offer(data)


# ------------------------------------------------------------------------- hosting and joining
def scene_app(**kw):
    kw.setdefault("saved", {"name": "Ada", "address": ""})
    scene = OnlineFight(fighters(), stages(), mode="quadrant", **kw)
    return scene, App(scene, headless=(80, 30), mouse=False)


def press(app, *keys):
    for k in keys:
        app.feed(Key(k, text=k if len(k) == 1 else ""))
    app.step(dt=1 / 60)


def test_hosting_and_joining_from_the_form():
    host, a = scene_app(port=0, command="hearthglyph duel")
    a.step(dt=0)
    assert "Host a fight" in a.snapshot() and host.row == "host"
    press(a, "enter")
    assert host.stage == "hosting" and a.wait_until(lambda: bool(host.addresses))
    text, link = a.snapshot(), host.link
    assert link.key in text and f"hearthglyph duel --join {host.where()} --key {link.key}" in text
    press(a, "c")
    assert a.clipboard == f"{host.where()} {link.key}" and "copied" in a.snapshot()

    kept = {"name": "", "address": ""}
    guest, b = scene_app(saved=kept)
    press(b, "up")
    press(b, *["backspace"] * 6, "S", "a", "m", "down", "down")
    assert guest.row == "address"
    b.feed(Paste(f"127.0.0.1:{link.port} {link.key.upper()}"))        # both at once
    b.step(dt=0)
    assert guest.row == "join" and guest.key.value == link.key.upper()
    press(b, "enter")
    assert b.wait_until(lambda: a.step(dt=1 / 60) is not None and isinstance(a.scene, OnlineSelect)
                        and isinstance(b.scene, OnlineSelect))
    assert kept == {"name": "Sam", "address": f"127.0.0.1:{link.port}"}
    assert (a.scene.me, b.scene.me) == (0, 1)
    assert b.wait_until(lambda: a.step(dt=1 / 60) is not None and a.scene.other == "Sam" and b.scene.other == "Ada")
    a.close()
    b.close()
    assert link.state == "closed"


def test_joining_that_doesnt_work():
    left = []
    guest, app = scene_app(back=lambda: left.append(1))
    press(app, "down", "down", "down", "enter")
    assert guest.row == "join" and "type an address" in app.snapshot()
    guest.address.value = "127.0.0.1"
    press(app, "enter")
    assert "type the key" in app.snapshot() and guest.row == "key"
    guest.key.value, guest.address.value = "k", "127.0.0.1:99999"
    press(app, "enter")
    assert "ports go from" in app.snapshot()
    host = Link.host(0, "other", "127.0.0.1")
    guest.address.value = f"127.0.0.1:{host.port}"
    press(app, "enter")
    assert guest.stage == "joining" and "Joining 127.0.0.1" in app.snapshot()
    assert app.wait_until(lambda: guest.link is not None)
    guest.link.wait = 0.1
    assert app.wait_until(lambda: guest.stage == "form") and "is the key right?" in app.snapshot()
    press(app, "enter")
    press(app, "escape")                                     # given up before it was ready
    app.wait_until(lambda: False, timeout=0.1)
    assert guest.stage == "form" and guest.link is None and not left
    press(app, "escape")
    assert left == [1]
    host.close()
    app.close()


def test_a_busy_port_and_typing_from_the_top():
    first = Link.host(0)
    host, app = scene_app(port=first.port)
    press(app, "up")
    assert host.row == "name"
    press(app, "q", "enter")                                 # q is a letter here
    assert host.name.value == "Adaq" and host.row == "host"
    press(app, "enter")
    assert host.link.port != first.port and f"Port {first.port} is busy" in app.snapshot()
    press(app, "escape")
    assert host.stage == "form" and host.link is None
    press(app, "down")
    press(app, *"::1", "enter")
    assert host.address.value == "::1" and host.row == "key"
    app.close()
    first.close()


def test_the_command_line_and_the_menu(tmp_path):
    from hearthglyph.__main__ import _scene, build_parser, main
    ap = build_parser()
    path = tmp_path / "wick.json"
    WICK.save(path, compact=True)
    menu, _ = _scene("duel", ap.parse_args(["duel", str(path), "--host", "--port", "0", "--name", "Ada", "--lag", "80"]))
    assert isinstance(menu, DuelMenu) and menu.roster[-1].name == "Wick"
    app = App(menu, headless=(100, 30))
    host = app.scene
    assert isinstance(host, OnlineFight) and host.stage == "hosting" and host.link._spoil[0] == 0.08
    assert host.name.value == "Ada" and host.command == "hearthglyph duel" and host.roster is menu.roster
    press(app, "escape")
    press(app, "escape")
    assert app.scene is menu                                 # and only once
    press(app, *["up"] * 9)
    menu.menu.index = [i.value for i in menu.menu.items].index("online")
    press(app, "enter")
    assert isinstance(app.scene, OnlineFight) and app.scene.stage == "form"
    app.close()

    menu, _ = _scene("duel", ap.parse_args(["duel", "--join", "192.168.1.20"]))
    app = App(menu, headless=(100, 30))
    assert app.scene.row == "key" and app.scene.stage == "form" and app.scene.address.value == "192.168.1.20"
    app.close()
    for bad in (["duel", "--host", "--join", "x"], ["hearts", "--join", "x"], ["duel", "--host", "--lag", "-1"],
                ["maze", "--host"]):
        with pytest.raises(SystemExit):
            main(bad)
