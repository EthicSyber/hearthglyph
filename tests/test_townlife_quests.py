import json

import pytest

from hearthglyph.bench.atlas_ui import AtlasScene
from hearthglyph.engine.loot import sample_forge, sample_tables
from hearthglyph.engine.places import town
from hearthglyph.engine.questgen import (TEMPLATES, Ingredients, Progress, Quest, QuestBoard, Stage, make_quest)
from hearthglyph.engine.townlife import Activity, Schedule, TownLife, clock_minutes, clock_text
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App, Key


def test_schedules():
    s = Schedule.of(("0:00", "home", "sleeping"), ("7:30", "work", "working"), ("18:00", "inn", "drinking"),
                    ("22:00", "home", "sleeping"))
    assert s.at(clock_minutes("7:29")).doing == "sleeping" and s.at(clock_minutes("7:30")).doing == "working"
    assert s.at(clock_minutes("23:00")).place == "home" and s.at(24 * 60 + 8 * 60).doing == "working"
    nxt, wait = s.next_after(clock_minutes("21:00"))
    assert nxt.place == "home" and wait == 60
    nxt, wait = s.next_after(clock_minutes("23:00"))
    assert nxt.start == 0 and wait == 60
    assert clock_text(24 * 60 + 61) == "01:01"
    with pytest.raises(HearthValueError):
        Schedule([])
    with pytest.raises(HearthValueError):
        Schedule([Activity(24 * 60, "home", "x")])


def test_townsfolk_keep_their_day():
    tw = town("Emberley", 4, 2)
    life = TownLife(tw, seed=4, folk=2)
    assert len(life.people) == 2 * len(tw.find("home"))
    workers = [p for p in life.people if p.work is not None]
    assert {p.work.kind for p in workers} == {b.kind for b in tw.buildings if b.kind != "home"}
    assert all(life.where(p) == "at home" for p in life.people if p.schedule.at(life.minute).place == "home")
    life.advance(60 * 4)                                    # 10 am: everyone where their day says
    for p in life.people:
        want = p.schedule.at(life.minute)
        if want.place in ("work", "home", "temple"):
            place = {"work": p.work, "home": p.home}.get(want.place) or tw.find("temple")[0]
            assert place.room.contains(*p.at), (p.name, p.job, want, p.at)
    smith = next(p for p in life.people if p.job == "smith")
    assert smith.doing == "at the anvil"
    life.advance(60 * 9)                                    # 7 pm: the smith is at the inn
    assert tw.find("inn")[0].room.contains(*smith.at) and smith in life.at_building(tw.find("inn")[0])
    walls = {(x, y) for y, row in enumerate(tw.map.rows) for x, c in enumerate(row) if c == "#"}
    for _ in range(48):                                     # nobody walks through a wall
        life.advance(30)
        assert not {p.at for p in life.people} & walls
    again = TownLife(town("Emberley", 4, 2), seed=4, folk=2)
    again.advance(60 * 4 + 60 * 9 + 30 * 48)
    assert [p.at for p in again.people] == [p.at for p in life.people]


def ingredients():
    return Ingredients(["Wren", "Hollis", "Pip", "Maren"], ["the Old Mill", "Ashen Deep"], ["ember slime", "rat"],
                       ["candles", "iron ore"], home="Emberley")


def test_quests_from_templates():
    ing = ingredients()
    for t in TEMPLATES:
        q = make_quest(ing, 3, kind=t.kind, level=2)
        assert q.kind == t.kind and q.giver in ing.people and q.stages and q.gold > 0
        assert "{" not in q.title + q.offer + "".join(s.text for s in q.stages)
        assert q.to_data() == make_quest(ing, 3, kind=t.kind, level=2).to_data()
    with pytest.raises(HearthValueError):
        make_quest(Ingredients(["Wren"], []), 1, kind="hunt")
    with pytest.raises(HearthValueError):
        Stage("juggle", "balls")
    rich = make_quest(ing, 3, kind="hunt", loot=sample_tables()["boss"], forge=sample_forge())
    assert rich.reward and rich.gold > make_quest(ing, 3, kind="hunt").gold
    board = QuestBoard(ing, 4, seed=1)
    assert len(board) == 4 and len({q.giver for q in board}) == 4


def test_playing_a_quest_through():
    p = Progress()
    p.beat("ember slime", 5)                               # old kills don't count
    p.talk("Pip")
    q = make_quest(ingredients(), 5, kind="hunt")
    q.accept(p)
    assert q.state == "active" and q.current.goal == "reach"
    p.reach(q.place)
    assert q.update(p) == [f"Done: Go to {q.place}"]
    monster, need = q.current.target, q.current.count
    for i in range(need - 1):
        p.beat(monster)
        q.update(p)
        assert q.done_so_far(p) == (i + 1, need)
    p.beat(monster)
    assert q.update(p)[-1] == f"Go back to {q.giver}." and q.state == "ready"
    assert "thanks you" in q.turn_in()[0] and q.state == "done"
    with pytest.raises(HearthValueError):
        q.turn_in()
    e = make_quest(ingredients(), 2, kind="escort")
    e.accept(p)
    who = e.current.target
    p.reach(e.place)                                       # alone: doesn't count
    p.talk(who)
    e.update(p)
    assert e.current.goal == "bring"
    p.reach(e.place)
    e.update(p)
    assert e.state == "active"
    p.follow(who)
    p.reach(e.place)
    e.update(p)
    assert e.state == "ready"
    back = Quest.from_data(json.loads(json.dumps(e.to_data())))
    assert back.to_data() == e.to_data()
    with pytest.raises(CorruptSaveError):
        Quest.from_data({"key": "x"})


def test_the_atlas_life_and_quests():
    scene = AtlasScene()
    app = App(scene, headless=(100, 28))
    app.feed(Key("4"))
    app.step(dt=0)
    assert scene.animated and scene.life.clock in app.screen.front.text()
    start = scene.life.minute
    app.step(dt=0.1)
    assert scene.life.minute == pytest.approx(start + 0.1 * 15)
    for k in ("space", "right", "down"):
        app.feed(Key(k))
    app.step(dt=0)
    assert not scene.animated and scene.speed == 2 and scene.person == 1
    assert scene.life.people[1].name in app.screen.front.text()
    app.feed(Key("5"))
    app.step(dt=0)
    q = scene.board.quests[0]
    assert q.title in app.screen.front.text()
    app.feed(Key("enter"))
    for _ in range(len(q.stages)):
        app.feed(Key("d"))
    app.feed(Key("t"))
    app.step(dt=0)
    assert q.state == "done" and "thanks you" in app.screen.front.text()
