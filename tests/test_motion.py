"""Motion: bezier easing, springs, paths, sprite clips, and the effects of a hit, with and
without reduced motion; and the battle screen using them."""
from __future__ import annotations

import math

import pytest

from hearthglyph.errors import HearthValueError, RegistryError
from hearthglyph.term.anim import EASINGS, Tween, ease, transition
from hearthglyph.term.motion import (SPRINGS, Clip, ClipPlayer, Flash, HitStop, Path, Popups, Shake, Spring, along,
                                     cubic_bezier, reduce_motion, set_reduce_motion, steps)


# ------------------------------------------------------------------------------ easing
def test_css_curves_match_their_known_values():
    e = ease("ease")
    assert e(0) == 0 and e(1) == 1
    assert abs(e(0.5) - 0.8024) < 0.001                     # CSS "ease" halfway is about 0.80
    assert abs(ease("ease_in_out")(0.5) - 0.5) < 1e-6
    assert abs(ease("ease_in")(0.25) - 0.0933) < 0.001
    linear = cubic_bezier(0, 0, 1, 1)
    assert all(abs(linear(k / 10) - k / 10) < 1e-4 for k in range(11))
    assert max(ease("overshoot")(k / 50) for k in range(51)) > 1.05      # goes past, then settles
    assert min(ease("anticipate")(k / 50) for k in range(51)) < -0.02    # pulls back first
    for name in ("ease", "ease_in", "ease_out", "ease_in_out", "overshoot", "anticipate"):
        assert name in EASINGS
    with pytest.raises(HearthValueError):
        cubic_bezier(1.5, 0, 0, 1)


def test_bezier_curves_go_one_way_when_their_y_stays_in_range():
    curve = cubic_bezier(0.1, 0.7, 0.9, 0.3)
    values = [curve(k / 200) for k in range(201)]
    assert all(b >= a - 1e-9 for a, b in zip(values, values[1:]))


def test_steps():
    s = steps(4)
    assert [s(k) for k in (0, 0.24, 0.25, 0.6, 0.99, 1)] == [0, 0, 0.25, 0.5, 0.75, 1]
    assert steps(2, jump_end=False)(0) == 0.5
    with pytest.raises(HearthValueError):
        steps(0)


# ------------------------------------------------------------------------------ springs
def test_springs_reach_their_target_and_bouncy_ones_overshoot():
    for preset in SPRINGS:
        sp = Spring(0.0, preset=preset)
        sp.target = 10
        seen = [sp.update(1 / 60) for _ in range(600)]
        assert abs(sp.value - 10) < 0.02 and sp.settled, preset
        if preset == "bouncy":
            assert max(seen) > 11
        if preset == "stiff":
            assert max(seen) <= 10.05
    sp = Spring((0.0, 0.0), target=(3.0, -4.0))
    for _ in range(300):
        sp.update(1 / 30)                                   # big steps stay stable
    assert sp.value == pytest.approx((3.0, -4.0), abs=0.01) and sp.vector


def test_kicks_come_back_and_bad_springs_are_refused():
    sp = Spring(0.0, preset="snappy")
    sp.kick(50)
    first = sp.update(0.03)
    assert first > 0.5
    for _ in range(120):
        sp.update(1 / 60)
    assert abs(sp.value) < 0.02
    with pytest.raises(HearthValueError):
        Spring(0, stiffness=0)
    with pytest.raises(HearthValueError):
        Spring(0, preset="wobbly")
    with pytest.raises(HearthValueError):
        Spring((0, 0)).target = (1, 2, 3)


# ------------------------------------------------------------------------------ paths
def test_paths_go_at_an_even_speed():
    p = Path.line((0, 0), (10, 0), (10, 30))
    assert p.length == pytest.approx(40, abs=0.01)
    assert p.at(0.25) == pytest.approx((10, 0), abs=0.05)   # a quarter of the way is the corner
    assert p.at(0.5) == pytest.approx((10, 10), abs=0.05)
    assert p.at(-1) == (0, 0) and p.at(2) == pytest.approx((10, 30))
    assert p.angle(0.1) == pytest.approx(0, abs=1) and p.angle(0.9) == pytest.approx(90, abs=1)
    pts = p.points(9)
    gaps = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
    assert max(gaps) - min(gaps) < 0.1


def test_arcs_curves_and_joining():
    arc = Path.arc((0, 0), 10, 0, 180)
    for k in (0, 0.2, 0.5, 0.8, 1):
        assert math.dist(arc.at(k), (0, 0)) == pytest.approx(10, abs=0.05)
    assert arc.at(0.5) == pytest.approx((0, 10), abs=0.1)
    assert arc.length == pytest.approx(math.pi * 10, rel=0.01)
    through = Path.through((0, 0), (10, 5), (20, 0))
    assert through.at(0) == (0, 0) and through.at(1) == (20, 0)
    assert any(math.dist(through.at(k / 50), (10, 5)) < 0.3 for k in range(51))   # it passes the middle point
    loop = Path.through((0, 0), (10, 0), (10, 10), closed=True)
    assert loop.at(1) == pytest.approx((0, 0))
    both = Path.line((0, 0), (5, 0)).then(Path.line((5, 0), (5, 5)))
    assert both.length == pytest.approx(10, abs=0.01)
    with pytest.raises(HearthValueError):
        Path.through((1, 1))


def test_moving_along_a_path():
    seen = []
    tw = along(Path.line((0, 0), (8, 0)), 1.0, "linear", on_update=seen.append)
    assert tw.value == (0, 0)
    tw.update(0.5)
    assert tw.value == pytest.approx((4, 0), abs=0.01) and seen
    tw.update(0.6)
    assert tw.done and tw.value == pytest.approx((8, 0))


# ------------------------------------------------------------------------------ clips
def _player(**kw):
    return ClipPlayer({"idle": Clip([0, 1], fps=2),
                       "attack": Clip(["wind", "swing", "hit", "back"], fps=10, loop=False, events={2: "hit"},
                                      next="idle", priority=1),
                       "hurt": Clip(["ow"], fps=5, loop=False, next="idle", priority=2),
                       "wave": Clip([5, 6], fps=4, events={0: "step"})}, **kw)


def test_clips_play_report_their_events_and_return_to_idle():
    heard = []
    p = _player(on_event=heard.append)
    assert p.name == "idle" and p.frame == 0
    p.update(0.6)
    assert p.frame == 1
    p.play("attack")
    assert p.frame == "wind"
    assert p.update(0.12) == [] and p.frame == "swing"
    assert p.update(0.1) == ["hit"] and p.frame == "hit"
    events = p.update(0.25)
    assert events == ["end:attack"] and p.name == "idle"
    assert heard == ["hit", "end:attack"]


def test_a_long_frame_skips_no_events_and_loops_repeat_theirs():
    p = _player()
    p.play("attack")
    assert p.update(1.0) == ["hit", "end:attack"] and p.name == "idle"
    p.play("wave")
    assert p.update(0.01) == ["step"]                       # its first frame starts
    assert p.update(1.0).count("step") == 2


def test_priorities_and_mistakes():
    p = _player()
    p.play("hurt")
    assert not p.play("attack")                              # a hurt isn't interrupted by an attack
    assert p.name == "hurt" and p.play("attack", force=True)
    p.play("attack")
    assert p.play("hurt") and p.name == "hurt"               # but a hurt interrupts an attack
    lone = ClipPlayer({"once": Clip([1, 2], fps=10, loop=False)})
    assert lone.update(1) == ["end:once"] and lone.finished and lone.frame == 2 and lone.update(1) == []
    with pytest.raises(RegistryError):
        p.play("dance")
    with pytest.raises(HearthValueError):
        Clip([])
    with pytest.raises(HearthValueError):
        ClipPlayer({})


# ------------------------------------------------------------------------------ impact
def test_shake_grows_with_trauma_and_settles():
    small, big = Shake(max_x=4, max_y=2, seed=1), Shake(max_x=4, max_y=2, seed=1)
    small.add(0.3)
    big.add(1.0)
    def biggest(sh):
        most = 0
        for i in range(97):
            sh.t = i / 97
            most = max(most, abs(sh.offset()[0]))
        return most
    assert biggest(big) > biggest(small)
    big.update(5)
    assert not big.active and big.offset() == (0, 0)
    big.add(2)
    assert big.trauma == 1


def test_flashes_flicker_then_go():
    f = Flash()
    f.hit("golem", "#ffffff", 0.2, alt="#ff0000")
    assert f.active("golem") and f.amount("golem") > 0.4
    colours = set()
    for _ in range(6):
        colours.add(f.color("golem"))
        f.update(0.025)
    assert colours == {"#ffffff", "#ff0000"}
    assert f.tint("golem", "#000000") != "#000000"
    f.update(1)
    assert not f.active("golem") and f.color("golem") is None and f.tint("golem", "#123456") == "#123456"
    key = ["unhashable"]                                     # any object can be a key
    f.hit(key, "#fff")
    assert f.active(key)


def test_hitstop_freezes_then_lets_time_go():
    h = HitStop(longest=0.2)
    assert h.scale(0.016) == 0.016
    h.freeze(0.05)
    h.freeze(0.03)                                           # doesn't add up
    assert h.frozen and h.scale(0.04) == 0
    assert h.scale(0.04) == pytest.approx(0.03)
    assert not h.frozen
    h.freeze(5)
    assert h.left == 0.2


def test_popups_rise_stack_and_fade():
    pops = Popups(duration=1.0, rise=2)
    pops.add("a", "-10")
    pops.update(0.3)
    pops.add("a", "-20", big=True)
    both = pops.for_key("a")
    assert [p.text for p, _ in both] == ["-10", "-20"] and [up for _, up in both] == [1, 0]
    assert both[0][0].dy < 0 and both[1][0].dy == 0
    pops.update(0.6)
    assert "dim" in pops.style(both[0][0])
    pops.update(1)
    assert len(pops) == 0 and pops.for_key("a") == []


def test_reduce_motion_keeps_things_still():
    set_reduce_motion(True)
    assert reduce_motion()
    sh = Shake()
    sh.add(1)
    sh.update(0.01)
    assert sh.offset() == (0, 0)
    h = HitStop()
    h.freeze(0.1)
    assert not h.frozen
    sp = Spring(0.0)
    sp.target = 5
    assert sp.value == 5
    sp.kick(100)
    assert sp.update(0.05) == 5
    f = Flash()
    f.hit("x", "#ffffff", 0.2, alt="#ff0000")
    colours = set()
    for _ in range(8):
        colours.add(f.color("x"))
        f.update(0.02)
    assert colours == {"#ffffff"} and f.amount("x") <= 0.5      # one soft glow, no strobe
    pops = Popups()
    p = pops.add("k", "+5")
    pops.update(0.3)
    assert p.dy == 0
    tw = along(Path.line((0, 0), (9, 0)), 2.0)
    tw.update(0.001)
    assert tw.done and tw.value == pytest.approx((9, 0))


def test_reduce_motion_turns_slides_into_fades():
    from hearthglyph.term import App, Scene

    class A(Scene):
        def draw(self, s):
            s.text(0, 0, "A")
    app = App(A(), headless=(20, 5))
    app.step()
    set_reduce_motion(True)
    tr = transition(app, A(), "slide_left", 0.2)
    assert tr.kind == "fade"
    set_reduce_motion(False)
    tr.finish()
    assert transition(app, A(), "wipe", 0.2).kind == "wipe"


def test_the_env_variable_turns_it_on(monkeypatch):
    import importlib

    import hearthglyph.term.motion as m
    monkeypatch.setenv("HEARTHGLYPH_REDUCE_MOTION", "1")
    try:
        importlib.reload(m)
        assert m.reduce_motion()
    finally:
        monkeypatch.delenv("HEARTHGLYPH_REDUCE_MOTION")
        importlib.reload(m)
    assert not m.reduce_motion()


def test_tweens_still_work_with_the_new_curves():
    tw = Tween(0, 100, 1.0, "overshoot")
    tw.update(0.5)
    assert 0 < tw.value


# ------------------------------------------------------------------------------ battles
def _battle():
    from hearthglyph.realm.bestiary import spawn_group
    from hearthglyph.realm.ui import Adventure, BattleScene
    from hearthglyph.term import App
    adv = Adventure(7)
    bs = BattleScene(adv, spawn_group(["golem", "goblin"], 1.0))
    app = App(bs, headless=(110, 34))
    app.step()
    return app, bs


def test_a_heavy_hit_pops_flashes_knocks_back_shakes_and_stops_time():
    from hearthglyph.realm.battle import BattleEvent
    app, bs = _battle()
    golem, kindle = bs.battle.enemies[0], bs.battle.heroes[0]
    bs._events([BattleEvent("damage", "Kindle hits Slag Golem for 48. Critical!", golem, 48, "none", kindle)])
    assert bs.flash.active(golem) and bs.hitstop.frozen and bs.shake.active
    (pop, _), = bs.popups.for_key(golem)
    assert pop.text == "-48 CRIT!" and pop.big
    clock = bs.clock
    app.step(dt=0.04)
    assert bs.clock == clock                                 # frozen for a moment
    assert bs._nudge(golem) < 0 and bs._nudge(kindle) < 0     # knocked left; Kindle lunged left
    assert "-48 CRIT!" in app.snapshot()
    for _ in range(40):
        app.step(dt=0.05)
    assert bs.clock > clock and bs._nudge(golem) == 0 and not bs.flash.active(golem) and not bs.shake.active
    assert bs.popups.for_key(golem) == []


def test_hurt_heroes_shake_the_screen_and_kos_stop_time():
    from hearthglyph.realm.battle import BattleEvent
    app, bs = _battle()
    wren, golem = bs.battle.heroes[1], bs.battle.enemies[0]
    bs._events([BattleEvent("damage", "Slag Golem mauls Wren for 5.", wren, 5, "none", golem)])
    assert bs.shake.trauma > 0.2 and not bs.hitstop.frozen and bs._nudge(golem) == 0
    app.step(dt=0.03)
    assert bs._nudge(wren) > 0 and bs._nudge(golem) > 0       # Wren knocked right, the golem lunged right
    bs._events([BattleEvent("ko", "Goblin falls.", bs.battle.enemies[1])])
    assert bs.hitstop.frozen
    bs._events([BattleEvent("damage", "A spell hits Wren.", wren, 3, "fire", None)])
    bs._events([BattleEvent("heal", "Sera heals Wren.", wren, 9)])
    assert [p.text for p, _ in bs.popups.for_key(wren)][-2:] == ["-3", "+9"]


def test_battles_with_reduced_motion():
    from hearthglyph.realm.battle import BattleEvent
    set_reduce_motion(True)
    app, bs = _battle()
    golem, kindle = bs.battle.enemies[0], bs.battle.heroes[0]
    bs._events([BattleEvent("damage", "Kindle hits Slag Golem for 48. Critical!", golem, 48, "none", kindle)])
    assert not bs.hitstop.frozen and bs.shake.offset() == (0, 0)
    app.step(dt=0.03)
    assert bs._nudge(golem) == 0 and bs._nudge(kindle) == 0
    palette = bs._palette(golem)
    assert len(set(palette.values())) > 1                      # a glow over its colours, not a white silhouette
    assert "-48 CRIT!" in app.snapshot()
