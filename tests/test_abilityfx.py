"""Ability effects as data (hearthglyph.term.abilityfx)."""
import json

import pytest

from hearthglyph.bench.particles_ui import ParticlesScene
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App, Scene
from hearthglyph.term.abilityfx import ELEMENT_FX, ELEMENTS, KINDS, AbilityFX, Cast, Phase, element_fx
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.particles import ParticleSystem

DT = 1 / 30


def play(cast, fx, seconds=6.0):
    t = 0.0
    while not cast.done and t < seconds:
        cast.update(DT)
        fx.update(DT)
        t += DT
    return t


def test_every_element_in_every_kind_plays_through():
    assert len(ELEMENTS) == 9 and KINDS == ("bolt", "beam", "burst", "strike", "aura")
    for el in ELEMENTS:
        for kind in KINDS:
            fx, seen = ParticleSystem(seed=1), []
            cast = Cast(ELEMENT_FX[el][kind], (10, 10), (50, 12), particles=fx, on_event=lambda n, c: seen.append(n))
            t = play(cast, fx)
            assert cast.done and t < 4.5, (el, kind, t)
            assert ("buff" if kind == "aura" else "hit") in seen
            assert any(s.startswith("sound:") for s in seen)
            assert len(fx) == 0


def test_saved_and_loaded_as_data(tmp_path):
    fx = element_fx("ice", "bolt")
    data = fx.to_data()
    assert json.loads(json.dumps(data)) == data
    assert [p["name"] for p in data["phases"]] == ["wind-up", "cast", "travel", "impact", "linger"]
    path = fx.save(tmp_path / "frostbolt.json")
    back = AbilityFX.load(path)
    assert back.to_data() == data and back.element == "ice"
    changed = fx.copy()
    changed.phase("travel").cues[0]["projectile"]["speed"] = 5
    assert fx.phase("travel").cues[0]["projectile"]["speed"] == 32            # a copy is its own
    (tmp_path / "bad.json").write_text("{nope", encoding="utf-8")
    with pytest.raises(CorruptSaveError):
        AbilityFX.load(tmp_path / "bad.json")
    with pytest.raises(CorruptSaveError):
        AbilityFX.from_data({"name": "x", "phases": [{"name": "a", "cues": [{"boom": 1}]}]})


def test_mistakes_are_caught():
    for cue in ({"explode": 1}, {"shake": 1, "sound": "x"}, {"particles": "sparks"},
                {"particles": "spark", "at": "sky"}, {"flash": {"who": "everyone"}}):
        with pytest.raises(HearthValueError):
            Phase("p", 0.2, [cue])
    with pytest.raises(HearthValueError):
        Phase("p", -1)
    with pytest.raises(HearthValueError):
        AbilityFX("nothing", [])
    with pytest.raises(HearthValueError):
        element_fx("lava")
    with pytest.raises(HearthValueError):
        element_fx("fire", "kick")
    with pytest.raises(HearthValueError):
        element_fx("fire").phase("finale")
    with pytest.raises(HearthValueError):
        Cast(element_fx("fire"), (0, 0), speed=0)


def test_a_projectile_flies_from_caster_to_target_in_an_arc():
    fx = AbilityFX("rock", [Phase("travel", 0, [{"projectile": {"glyph": "o", "speed": 20, "arc": 3}},
                                                {"particles": "dust", "at": "projectile"}])])
    cast = Cast(fx, (0, 10), (40, 10))
    assert cast.length == pytest.approx(2.0)                            # 40 cells at 20 a second
    assert cast.projectile_at() == (0, 10)
    cast.update(1.0)
    x, y = cast.projectile_at()
    assert x == pytest.approx(20) and y == pytest.approx(7)            # halfway, at the top of the arc
    assert cast.emitters[0][0].x == pytest.approx(20)                  # its particles follow it
    cast.update(1.01)
    assert cast.finished and cast.projectile is None


def test_cues_after_a_moment_and_things_that_move():
    spot = [10.0, 5.0]
    fx = AbilityFX("late", [Phase("a", 1.0, [{"event": "early"}, {"event": "late", "after": 0.5},
                                             {"particles": "heal_glow", "at": "target"}])])
    seen = []
    cast = Cast(fx, (0, 0), lambda: tuple(spot), on_event=lambda n, c: seen.append(n))
    assert seen == ["early"]
    cast.update(0.4)
    assert seen == ["early"]
    spot[0] = 30.0
    cast.update(0.2)
    assert seen == ["early", "late"] and cast.emitters[0][0].x == 30.0
    fast = Cast(fx, (0, 0), (1, 1), speed=2)
    fast.update(0.51)
    assert fast.finished


def test_shake_hitstop_and_flashes_and_reduced_motion():
    fx = AbilityFX("bonk", [Phase("hit", 0.1, [{"shake": 0.5}, {"hitstop": 0.05},
                                                {"flash": {"who": "target", "color": "#ff0000", "seconds": 0.2}},
                                                {"flash": {"who": "screen", "color": "#ffffff"}},
                                                {"tint": {"who": "caster", "color": "#00ff00", "seconds": 1}}])])
    cast = Cast(fx, (0, 0), (5, 0))
    assert cast.shake.trauma == 0.5 and cast.hitstop.frozen
    assert cast.flash.active("screen") and cast.flash.color((5, 0)) == "#ff0000"
    try:
        set_reduce_motion(True)
        calm = Cast(fx, (0, 0), (5, 0))
        assert calm.shake.trauma == 0 and not calm.hitstop.frozen and not calm.flash.active("screen")
        assert calm.flash.active((5, 0)) and calm.flash.active((0, 0))     # the target and caster still flash
    finally:
        set_reduce_motion(False)


def test_a_beam_is_drawn_between_them():
    fx = AbilityFX("ray", [Phase("cast", 0.5, [{"beam": {"colors": ["#ffffff"], "glyph": "="}}])])
    cast = Cast(fx, (2, 3), (20, 3))

    class S(Scene):
        def draw(self, s):
            cast.draw(s)
    app = App(S(), headless=(30, 6))
    app.step()
    assert app.snapshot().split("\n")[3].strip() == "=" * 17


def test_the_gallery_casts_them():
    sc = ParticlesScene()
    app = App(sc, headless=(90, 24))
    app.step()
    app.feed("tab")
    app.step(frames=5)
    assert "Abilities" in app.snapshot() and sc.name == "fire bolt" and sc.casts
    assert "ELEMENT_FX['fire']['bolt']" in sc.code()
    for _ in range(4):
        app.feed("down")
    app.step(frames=60)
    assert sc.name == "fire aura" and "wind-up → cast → linger" in app.snapshot()
    app.feed("tab")
    app.step()
    assert sc.name == "spark" and not sc.casts


def test_recolor_changes_every_colour_but_white_flashes():
    from hearthglyph.term.abilityfx import ELEMENT_FX
    cols = ["#f0fff0", "#a8f0a0", "#5ac86a", "#1a5a2a"]
    for kind in ("bolt", "beam", "burst", "strike", "aura"):
        look = ELEMENT_FX["fire"][kind].recolor(cols)
        for ph in look.phases:
            for c in ph.cues:
                if "changes" in c and "colors" in c["changes"]:
                    assert c["changes"]["colors"] == cols
                if "projectile" in c:
                    assert c["projectile"]["color"] == cols[1]
                if "beam" in c:
                    assert set(c["beam"]["colors"]) <= set(cols)
                if "tint" in c:
                    assert c["tint"]["color"] == cols[2]
                if "flash" in c and c["flash"]["who"] == "target":
                    assert c["flash"]["color"] == "#ffffff" and c["flash"]["alt"] == cols[2]
        assert ELEMENT_FX["fire"][kind].to_data() != look.to_data()          # the original is left alone
    assert ELEMENT_FX["ice"]["aura"].recolor(cols, tint="#123456").phases[-1].cues[-1]["tint"]["color"] == "#123456"
    with pytest.raises(HearthValueError):
        ELEMENT_FX["ice"]["bolt"].recolor(["#ffffff"])
