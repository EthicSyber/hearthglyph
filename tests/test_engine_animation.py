"""Animation: transitions as data, triggers, priorities, parameters read from the entity, facing,
frame events, layers painted together, palette swaps, text art, the sample character, and the
guide's training example."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from hearthglyph.engine import (Animation, Body, Box, Health, Look, Physics, Position, Sprite, Tiles, Transition,
                                Velocity, World, compose, mirror_rows, mirror_text, recolor)
from hearthglyph.engine import sample
from hearthglyph.errors import HearthValueError, RegistryError
from hearthglyph.term import App, Scene
from hearthglyph.term.motion import Clip

DT = 1 / 60


def clips():
    return {"idle": Clip([0]), "run": Clip([1, 2], fps=10, events={0: "step"}),
            "attack": Clip([3, 4], fps=10, loop=False, events={1: "hit"}, next="idle", priority=1),
            "hurt": Clip([5], fps=10, loop=False, next="idle", priority=2)}


def text_clips():
    return {k: Clip([f"{k}{i}" for i in range(len(c.frames))], fps=c.fps, loop=c.loop, events=c.events,
                    next=c.next, priority=c.priority) for k, c in clips().items()}


# ------------------------------------------------------------------------------ transitions
def test_conditions_are_data():
    t = Transition("run", {"speed>": 0.5, "ground": True, "mood!=": "sad", "hp<=": 3})
    a = Animation(clips())
    a.set(speed=1.0, ground=True, mood="happy", hp=3)
    assert t.applies(a, "idle", False, set())
    a.set(hp=4)
    assert not t.applies(a, "idle", False, set())
    a.set(hp=2, mood=None)
    assert t.applies(a, "idle", False, set())
    a.set(speed="fast")                                       # can't compare: not true
    assert not t.applies(a, "idle", False, set())
    assert not Transition("run", {"missing": 1}).applies(a, "idle", False, set())
    assert not t.applies(a, "run", False, set())              # already there
    assert Transition("run", lambda anim: anim.params["hp"] == 2).applies(a, "idle", False, set())
    for when in ({"": 1}, {">": 1}, 5):
        with pytest.raises(HearthValueError):
            Transition("run", when)
    with pytest.raises(HearthValueError):
        Transition("")


def test_sources_triggers_after_and_data():
    a = Animation(clips())
    assert Transition("run", source=["idle", "hurt"]).applies(a, "hurt", False, set())
    assert not Transition("run", source="attack").applies(a, "idle", False, set())
    hurt = Transition("hurt", trigger="hurt")
    assert not hurt.applies(a, "hurt", False, set()) and hurt.applies(a, "hurt", False, {"hurt"})
    assert not Transition("idle", after=True).applies(a, "attack", False, set())
    assert Transition("idle", after=True).applies(a, "attack", True, set())
    t = Transition.from_data({"to": "run", "when": {"speed>": 1}, "from": "idle", "force": True})
    assert t.source == "idle" and t.force
    with pytest.raises(HearthValueError):
        Transition.from_data({"to": "run", "speed": 1})


def test_animation_checks_its_clips():
    with pytest.raises(HearthValueError):
        Animation({})
    with pytest.raises(RegistryError):
        Animation(clips(), transitions=[Transition("fly")])
    with pytest.raises(RegistryError):
        Animation(clips(), start="fly")
    a = Animation(clips(), transitions=[{"to": "run", "when": {"speed>": 0}}])
    assert isinstance(a.transitions[0], Transition)
    with pytest.raises(HearthValueError):
        a.face(0)


# ---------------------------------------------------------------------------- in a world
def make(world, **kw):
    return world.spawn(Position(0, 0), Velocity(), Animation(text_clips(), **kw))


RULES = [Transition("hurt", trigger="hurt", force=True), Transition("attack", trigger="attack"),
         Transition("run", {"speed>": 0.5}), Transition("idle", {"speed<=": 0.5})]


def test_rules_follow_the_entity_and_events_are_reported():
    w = World()
    got = []
    e = make(w, transitions=RULES, on_event=lambda ent, name: got.append((ent.id, name)))
    a = e[Animation]
    w.step(DT)
    assert a.state == "idle" and e[Sprite].glyph == "idle0"   # a Sprite is made for it
    e[Velocity].dx = 5
    w.step(DT)
    assert a.state == "run" and a.params["speed"] == 5 and got == [(e.id, "step")]
    e[Velocity].dx = -5
    w.step(DT)
    assert a.facing == -1 and e[Sprite].glyph == "0nur"      # text mirrored
    a.trigger("attack")
    w.step(DT)
    assert a.state == "attack" and a.events == []
    e[Velocity].dx = 0
    a.trigger("attack")                                       # restarts, as a trigger should
    for _ in range(12):
        w.step(DT)
    assert (e.id, "hit") in got and (e.id, "end:attack") in got and a.state == "idle"
    assert a.facing == -1                                     # still facing the last way it moved
    a.trigger("nothing")                                      # unused triggers don't linger
    w.step(DT)
    assert a._triggers == set()


def test_priorities_and_forcing():
    w = World()
    e = make(w, transitions=[Transition("run", {"go": True}), Transition("hurt", trigger="hurt", force=True)])
    a = e[Animation]
    a.play("attack")
    a.set(go=True)
    w.step(DT)
    assert a.state == "attack"                                # run can't interrupt an attack
    a.trigger("hurt")
    w.step(DT)
    assert a.state == "hurt"                                  # but getting hurt can
    a.play("idle", force=True)
    assert a.state == "idle" and not a.finished and "idle" in repr(a)


def test_body_parameters_and_no_flip():
    w = World()
    Physics(Tiles([" " * 40, "#" * 40])).attach(w)
    e = w.spawn(Position(20, -2), Body(), Animation(text_clips(), flip=False))
    w.step(DT)
    a = e[Animation]
    assert a.params["ground"] is False and a.params["vy"] > 0 and "air_time" in a.params
    e[Velocity].dx = -3
    for _ in range(60):
        w.step(DT)
    assert a.params["ground"] is True and a.facing == 1       # flip off: stays facing right
    manual = w.spawn(Position(0, 0), Velocity(-1, 0), Animation(text_clips(), auto=False))
    w.step(DT)
    assert manual[Animation].params == {} and manual[Animation].facing == 1


# ----------------------------------------------------------------------------------- layers
BODY = [["AA", "AA"], ["aA", "Aa"]]
HAT = [["H.."], ["..H"]]


def test_compose_paints_layers_in_order_with_offsets():
    body = Look(BODY, {"A": "#ff0000", "a": "#00ff00"}, name="body")
    hat = Look(HAT, {"H": "#0000ff"}, name="hat", dx=-1, dy=-1)
    rows, pal = compose([body, hat], 0)                       # the hat sits up and to the left
    blue, red = "\ue000", "\ue001"                          # keys in the order colours are met
    assert rows == [blue + "..", "." + red * 2, "." + red * 2]
    assert pal == {blue: "#0000ff", red: "#ff0000"}
    assert compose([body, hat], 0, mirrored=True)[0] == [".." + blue, red * 2 + ".", red * 2 + "."]
    rows, pal = compose([body, hat], 7)                       # past the end: each layer's last frame
    assert pal[rows[0][1]] == "#0000ff" and pal[rows[1][0]] == "#00ff00" and pal[rows[1][1]] == "#ff0000"
    hat.visible = False
    assert compose([body, hat], 0) == compose([body], 0)
    assert compose([hat], 0) == ([], {})
    with pytest.raises(HearthValueError):
        Look([["X"]], {})
    with pytest.raises(HearthValueError):
        Look([], {})


def test_equip_unequip_and_the_cache():
    body = Look(BODY, {"A": "#ff0000", "a": "#00ff00"}, name="body")
    a = Animation({"idle": Clip([0, 1], fps=1)}, layers=[body])
    first = a.art()
    assert a.art() is first                                   # remembered
    a.equip(Look(HAT, {"H": "#0000ff"}, name="hat"))
    assert a.art() is not first and len(a.art()[1]) == 2
    a.equip(Look([["S"]], {"S": "#ffffff"}, name="shirt"), above="body")
    assert [l.name for l in a.layers] == ["body", "shirt", "hat"]
    a.equip(Look(HAT, {"H": "#ffff00"}, name="hat"))          # replaced in place
    assert [l.name for l in a.layers] == ["body", "shirt", "hat"] and a.layer("hat").palette["H"] == "#ffff00"
    assert a.unequip("shirt").name == "shirt" and a.unequip("shirt") is None and a.layer("shirt") is None
    with pytest.raises(RegistryError):
        a.equip(Look(HAT, {"H": "#0"}, name="cape"), above="cloak")
    a.layer("hat").palette["H"] = "#123456"
    a.changed()
    assert "#123456" in a.art()[1].values()


def test_palette_swaps_and_mirroring():
    pal = {"B": "#D8501C", "F": "#f0c090"}
    assert recolor(pal, {"#d8501c": "#3050c0"}) == {"B": "#3050c0", "F": "#f0c090"} and pal["B"] == "#D8501C"
    assert mirror_rows(["ab", "c"]) == ["ba", ".c"]
    assert mirror_text("/(<") == ">)\\"
    assert mirror_text(" O \n/|\\\n/  ") == " O\n/|\\\n  \\"


def test_layered_art_reaches_the_sprite_and_the_screen():
    w = World()
    e = w.spawn(Position(1, 0), Animation({"idle": Clip([0])},
                                          layers=[Look([["AA", "AA"]], {"A": "#ff0000"})]))
    w.step(DT)
    assert e[Sprite].pixels and e[Sprite].palette

    class V(Scene):
        def draw(self, s):
            w.draw(s, 1.0)
    assert App(V(), headless=(5, 2)).step().splitlines()[0] == " ▀▀"


def test_multi_line_text_sprites_draw_with_see_through_spaces():
    w = World()
    w.spawn(Position(0, 0), Sprite("####\n####\n####"))
    w.spawn(Position(1, 0), Sprite(" O \n/|\\", depth=1))
    w.spawn(Position(0, -5), Sprite("a\nb"))                 # off the top
    w.spawn(Position(2, 2), Sprite("x\ny"))                  # partly off the bottom

    class V(Scene):
        def draw(self, s):
            w.draw(s, 1.0)
    rows = App(V(), headless=(5, 3)).step().splitlines()
    assert rows[0] == "##O#" and rows[1] == "#/|\\" and rows[2] == "##x#"


# ------------------------------------------------------------------------- the sample hero
def test_the_sample_character_has_every_frame_on_every_layer():
    a = sample.kindle()
    n = len(sample.BODY)
    assert len(sample.SWORD) == n == len(sample.HELMET)
    assert [l.name for l in a.layers] == ["body", "sword", "helmet"]
    assert max(max(c.frames) for c in a.player.clips.values()) == n - 1
    blue = sample.kindle(tunic="#3050c0", sword=False, helmet=False)
    assert [l.name for l in blue.layers] == ["body"] and "#3050c0" in blue.layers[0].palette.values()


def test_the_sample_character_runs_jumps_falls_and_lands():
    w = World()
    ph = Physics(Tiles(["        "] * 6 + ["#" * 30])).attach(w)
    hero = w.spawn(Position(2, 3), Box(4, 3), Body(), Velocity(), sample.kindle())
    seen = []

    def step(n=1):
        for _ in range(n):
            w.step(DT)
            if not seen or seen[-1] != hero[Animation].state:
                seen.append(hero[Animation].state)
    step(30)
    hero[Velocity].dx = 6
    step(20)
    ph.jump(hero, 15)
    step(60)
    hero[Velocity].dx = 0
    step(10)
    assert seen == ["idle", "run", "jump", "fall", "run", "idle"]


# ----------------------------------------------------------------------------- the guide
def test_the_guides_training_example():
    md = Path(__file__).resolve().parent.parent / "docs" / "ENGINE.md"
    code = next(c for c in re.findall(r"```python\n(.*?)```", md.read_text(encoding="utf-8"), re.S)
                if "class Training" in c)
    ns: dict = {}
    exec(compile(code, "ENGINE.md", "exec"), ns)
    scene = ns["Training"]()
    app = App(scene, headless=(40, 8), fps=30)
    app.term.feed("\x1b[?27u\x1b[1;1:1C")
    for i in range(60):
        if i == 30:
            app.term.feed("\x1b[1;1:3C")
        if i in (35, 45, 55):
            app.term.feed("\x1b[120u\x1b[120;1:3u")              # x: attack
        app.step()
    assert scene.dummy[Health].hp == 2 and "dummy 2/5" in app.snapshot()
    app.term.feed("\x1b[104u\x1b[104;1:3u")                     # h: helmet off
    app.step(frames=2)
    assert [l.name for l in scene.hero[Animation].layers] == ["body", "sword"]
    app.term.feed("\x1b[104u\x1b[104;1:3u")                     # and on again
    app.step(frames=2)
    assert [l.name for l in scene.hero[Animation].layers] == ["body", "sword", "helmet"]
