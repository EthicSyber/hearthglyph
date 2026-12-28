"""Versus: rounds and timers, meter and supers, the computer, and the scene."""
from __future__ import annotations

from hearthglyph.engine.fight import METER, TRAINEE, Fight, Fighter, Intent
from hearthglyph.engine.versus import INTRO, LEVELS, Cpu, Match, VersusScene, reach
from hearthglyph.term import App, Key


def play(match: Match, cpus, limit: int = 60 * 60 * 6) -> None:
    for _ in range(limit):
        if match.over:
            return
        on = match.phase == "fight"
        match.step(*(c.intent(match.fight) if on and c else Intent() for c in cpus))
    raise AssertionError("the match never ended")


def test_rounds_knockouts_and_the_match():
    m = Match(rounds=2)
    events = [e for _ in range(INTRO) for e in m.step(Intent(dx=1), Intent(dx=-1))]
    assert ("round", 1) in events and ("fight",) in events and m.phase == "fight"
    a, b = m.fighters
    assert (a.x, b.x) == (m.width / 2 - 40, m.width / 2 + 40)      # nobody moved during the calls
    b.hp = 1
    b.meter = 0
    a.meter = 40
    seen = []
    for _ in range(400):
        near = m.fighters[1].x - m.fighters[0].x < 26
        seen += m.step(Intent(attack="jab") if near else Intent(dx=1))
        if m.round == 2:
            break
    kinds = [e[0] for e in seen]
    assert "ko" in kinds and ("round_won", 0) in seen and m.wins == [1, 0] and m.round == 2
    assert m.fighters[0].meter >= 40 and m.fighters[1].hp == TRAINEE.hp     # meter kept, health back


def test_time_up_and_draws():
    m = Match(rounds=1, seconds=1)
    seen = []
    while not m.over:
        seen += m.step()
    assert ("time",) in seen and ("round_won", None) in seen and m.winner is None and m.wins == [1, 1]
    m = Match(rounds=1, seconds=1)
    for _ in range(INTRO):
        m.step()
    m.fighters[1].hp -= 10
    while not m.over:
        m.step()
    assert m.winner == 0 and m.time_left == 0


def test_meter_and_supers():
    a, b = Fighter(TRAINEE, 100), Fighter(TRAINEE, 130, -1)
    fight = Fight(a, b)
    assert not a.start("inferno")                                 # no meter, no super
    fight.step(Intent(attack="heavy"))
    for _ in range(80):
        fight.step()
    assert a.meter == 110 // 8 and b.meter == 110 // 16
    a.meter = METER
    for d in (2, 3, 6, 2, 3, 6):                                  # 236236 c
        fight.step(Intent(dx=1 if d in (3, 6) else 0, crouch=d in (2, 3)))
    events = fight.step(Intent(dx=1, button="c"))
    assert ("super", 0) in events and a.move.name == "inferno" and a.meter == 0
    dash = Fighter(TRAINEE, 100)
    fight = Fight(dash, Fighter(TRAINEE, 200, -1))
    for dx in (1, 1, 0, 0, 1):                                    # 6, neutral, 6: a dash
        fight.step(Intent(dx=dx))
    assert dash.move is not None and dash.move.name == "dash"
    a2 = Fighter(TRAINEE, 100)
    fight = Fight(a2, Fighter(TRAINEE, 200, -1))
    for d in (2, 3, 6, 2, 3, 6):                                  # no meter: the motion's last part
        fight.step(Intent(dx=1 if d in (3, 6) else 0, crouch=d in (2, 3)))
    fight.step(Intent(dx=1, button="c"))
    assert a2.move is not None and a2.move.name != "inferno"


def test_the_computer_gets_better_with_its_level():
    assert LEVELS[8].react < LEVELS[1].react and LEVELS[8].block > LEVELS[1].block
    assert reach(TRAINEE.moves["kick"]) == 32 and reach(TRAINEE.moves["dash"]) == 0
    wins = 0
    for seed in range(2):
        m = Match()
        play(m, [Cpu(0, 1, seed), Cpu(1, 8, seed + 50)])
        wins += m.winner == 1
    assert wins == 2


def test_the_scene_with_two_players_and_against_the_computer():
    scene = VersusScene(level=None, mode="quadrant", seed=1)
    app = App(scene, headless=(100, 30))
    app.step(dt=0)
    assert scene.keys[0]["buttons"] == ("f", "g", "h", "t") and scene.match.characters[1].art.palette != \
        scene.match.characters[0].art.palette                     # the same fighter, in other colours
    for _ in range(INTRO + 2):
        scene.step()
    app.feed(Key("f"))
    app.step(dt=0)
    scene.step()
    assert scene.match.fighters[0].move is not None and scene.match.fighters[0].move.name == "jab"
    app.feed(Key("k"))
    app.step(dt=0)
    scene.step()
    assert scene.match.fighters[1].move.name == "kick"
    text = app.screen.front.text()
    assert "TRAINEE" in text and "round 1" in text and "meter" in text

    left = []
    scene = VersusScene(level=8, left_level=1, mode="quadrant", seed=2, back=left.append)
    app = App(scene, headless=(100, 30))
    for _ in range(60 * 60 * 6):
        scene.step()
        if scene.match.over:
            break
    assert scene.match.winner == 1 and scene.announcer.queue or scene.announcer.current
    app.dirty = True
    app.step(dt=0.5)
    assert "rematch" in app.screen.front.text()
    app.feed(Key("enter"))
    app.step(dt=0)
    assert scene.match.round == 1 and not scene.match.over
    app.feed(Key("escape"))
    app.feed(Key("q"))
    app.step(dt=0)
    assert left == [None]


def test_versus_from_the_command_line(tmp_path):
    from hearthglyph.__main__ import _scene, build_parser
    path = tmp_path / "trainee.json"
    TRAINEE.save(path)
    scene, _ = _scene("versus", build_parser().parse_args(["versus", str(path), "--level", "7"]))
    assert isinstance(scene, VersusScene) and scene.cpus[1].level == 7 and scene.cpus[0] is None
    scene, _ = _scene("versus", build_parser().parse_args(["versus", "--two"]))
    assert scene.cpus == [None, None]


def test_sidestepping_in_a_fight_with_lanes():
    from hearthglyph.engine.fight import LANE, SIDE_FRAMES, SIDE_SPEED

    def whiffs(move: str, **kw) -> bool:
        a, b = Fighter(TRAINEE, 100), Fighter(TRAINEE, 126, -1)
        fight = Fight(a, b, **kw)
        seen = fight.step(Intent(attack=move), Intent(side=1))
        for _ in range(40):
            seen += fight.step()
        return not any(e[0] in ("hit", "block") for e in seen)
    assert whiffs("overhead", lanes=True)                  # slow and straight: stepped out of its way
    assert not whiffs("overhead")                           # no lanes: no sidestep
    assert not whiffs("heavy", lanes=True)                  # a sweeping swing tracks
    assert not whiffs("jab", lanes=True)                    # too quick to step away from
    assert SIDE_FRAMES * SIDE_SPEED > LANE
    a = Fighter(TRAINEE, 100)
    fight = Fight(a, Fighter(TRAINEE, 200, -1), lanes=True)
    events = []
    for crouch in (True, True, False, True):               # down twice: a step out of the screen
        events += fight.step(Intent(crouch=crouch))
    assert ("side", 0) in events and a.state == "side"
    for _ in range(SIDE_FRAMES):
        fight.step()
    assert a.state == "idle" and a.z < -LANE
    for _ in range(60):                                     # and back in line again
        fight.step()
    assert a.z == 0


def test_the_scene_with_lanes():
    scene = VersusScene(level=8, mode="quadrant", seed=4, lanes=True)
    app = App(scene, headless=(100, 30))
    for _ in range(INTRO + 2):
        scene.step()
    app.feed(Key("up"))
    app.step(dt=0)
    scene.step()
    assert scene.match.fighters[0].state == "side"
    for _ in range(6):
        scene.step()
    app.dirty = True
    app.step(dt=0)
    assert "sidestep" in app.screen.front.text() and scene.match.fighters[0].z > 0


def test_the_computer_rests_after_its_own_attacks():
    """Room to act: once it has started an attack of its own, it waits before the next (a
    combo off a hit, or punishing what it blocked, can still come sooner)."""
    assert [LEVELS[n].rest for n in (1, 3, 8)] == [50, 40, 15]
    a, b = Fighter(TRAINEE, 100), Fighter(TRAINEE, 124, -1)
    fight = Fight(a, b)
    cpu = Cpu(1, 3, seed=5)
    starts = []
    for frame in range(600):
        intent = cpu.intent(fight)
        if intent.attack:
            starts.append(frame)
        fight.step(Intent(), intent)
    gaps = [y - x for x, y in zip(starts, starts[1:])]
    assert len(starts) >= 4 and sum(g >= LEVELS[3].rest for g in gaps) * 2 >= len(gaps)
    assert len(starts) <= 600 // LEVELS[3].rest * 2


def test_perfect_only_for_a_round_won_unhurt():
    for hurt in (False, True):
        m = Match(rounds=2, seconds=1)
        m.fighters[1].hp -= 100
        m.fighters[0].hp -= 50 * hurt
        seen = []
        while m.round == 1:
            seen += m.step()
        assert (("perfect", 0) in seen) != hurt and ("round_won", 0) in seen
