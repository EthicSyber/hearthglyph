"""Fighting-game frame data: boxes, moves, hits and blocks frame by frame, and the lab."""
from __future__ import annotations

import pytest

from hearthglyph.engine.fight import (DOWN, TRAINEE, Box, Fight, Fighter, Intent, Move, frame_bar, overlap,
                                      with_moves)
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App, Key


def duel(gap: float = 34, width: float = 400, at: float = 100):
    a, b = Fighter(TRAINEE, at), Fighter(TRAINEE, at + gap)
    return Fight(a, b, width), a, b


def play(name: str, guard: Intent = Intent(), gap: float = 34):
    """P1 does a move at P2 holding ``guard``; gives back the contact and how many frames
    sooner P1 could act than P2 (the advantage, played out)."""
    fight, a, b = duel(gap)
    fight.step(Intent(attack=name), guard)
    contact, mine, theirs = None, None, None
    for _ in range(200):
        for kind, *rest in fight.step(Intent(), guard):
            if kind in ("hit", "block"):
                contact = rest[0]
        if contact is not None and fight.hitstop == 0:
            mine = mine if mine is not None or not a.actionable else fight.frame
            theirs = theirs if theirs is not None or not b.actionable else fight.frame
            if mine is not None and theirs is not None:
                return contact, theirs - mine, b
    return contact, None, b


def test_boxes_turn_with_their_fighter():
    box = Box(6, 30, 20, 8)
    assert box.at(100, 0, 1) == (106, 30, 126, 38)
    assert box.at(100, 0, -1) == (74, 30, 94, 38)
    assert overlap((0, 0, 10, 10), (9, 9, 20, 20)) and not overlap((0, 0, 10, 10), (10, 0, 20, 10))
    assert Box.from_data(box.to_data()) == box
    with pytest.raises(HearthValueError):
        Box(0, 0, 0, 5)
    with pytest.raises(CorruptSaveError):
        Box.from_data([1, 2])


def test_a_move_is_its_frames():
    kick = TRAINEE.moves["kick"]
    assert kick.total == 25 and frame_bar(kick) == "s" * 8 + "AAA" + "r" * 14
    assert [kick.phase(f) for f in (1, 8, 9, 11, 12, 25, 26)] == ["startup", "startup", "active", "active",
                                                                  "recovery", "recovery", "done"]
    assert kick.on_hit() == 17 - 16 and kick.on_block() == 12 - 16
    assert kick.on_hit(11) == 17 - 14                          # a late (meaty) hit is better
    assert TRAINEE.moves["sweep"].on_hit() == DOWN - 22
    assert Move.from_data(kick.to_data()) == kick
    with pytest.raises(HearthValueError):
        Move("x", 3, 0, 3, hit=(Box(0, 0, 1, 1),))
    with pytest.raises(HearthValueError):
        Move("x", 3, 2, 3, damage=10)                         # damage, but no hit box
    with pytest.raises(HearthValueError):
        Move("x", 3, 2, 3, guard="sideways", hit=(Box(0, 0, 1, 1),))
    with pytest.raises(CorruptSaveError):
        Move.from_data({"name": "x", "startup": "soon"})


@pytest.mark.parametrize("name", ["jab", "kick", "overhead", "heavy", "sweep"])
def test_the_advantage_played_out_matches_the_book(name):
    move = TRAINEE.moves[name]
    contact, adv, b = play(name, gap=30)
    assert contact is not None and not contact.blocked and adv == move.on_hit() == contact.advantage
    assert b.hp == TRAINEE.hp - move.damage
    guard = Intent(dx=1, crouch=move.guard == "low")            # holding back (P2 faces left)
    contact, adv, b = play(name, guard, gap=30)
    assert contact.blocked and adv == move.on_block() and b.hp == TRAINEE.hp - move.chip


def test_guards():
    for name, stand, crouch in (("kick", True, True), ("sweep", False, True), ("overhead", True, False)):
        for low, expect in ((False, stand), (True, crouch)):
            contact, _, _ = play(name, Intent(dx=1, crouch=low), gap=30)
            assert contact.blocked == expect, (name, low)
    unblockable = with_moves(TRAINEE, grab=Move("grab", 5, 2, 20, damage=80, guard="unblockable",
                                                 hit=(Box(4, 10, 16, 20),)))
    fight = Fight(Fighter(unblockable, 100), Fighter(unblockable, 126))
    fight.step(Intent(attack="grab"), Intent(dx=1))
    kinds = [e[0] for _ in range(10) for e in fight.step(Intent(), Intent(dx=1))]
    assert "hit" in kinds and "block" not in kinds


def test_holding_back_walks_away_unless_an_attack_is_coming():
    fight, a, b = duel()
    x = b.x
    fight.step(Intent(), Intent(dx=1))
    assert b.x > x                                             # walked back
    x = b.x
    fight.step(Intent(attack="overhead"), Intent(dx=1))
    fight.step(Intent(), Intent(dx=1))
    assert b.x == x and b.blocking                             # held their ground, guarding


def test_hitstop_freezes_everything_and_pushback_slides():
    fight, a, b = duel(gap=30)
    fight.step(Intent(attack="heavy"))
    while not fight.hitstop:
        fight.step()
    frozen = (a.frame, b.frame, a.x, b.x)
    for _ in range(fight.hitstop):
        fight.step()
        assert (a.frame, b.frame, a.x, b.x) == frozen
    for _ in range(20):
        fight.step()
    assert b.x > frozen[3]                                     # pushed back


def test_the_wall_pushes_the_attacker_instead():
    fight = Fight(Fighter(TRAINEE, 160), Fighter(TRAINEE, 190), width=196)
    a, b = fight.fighters
    fight.step(Intent(attack="heavy"))
    for _ in range(60):
        fight.step()
    assert b.x == pytest.approx(196 - TRAINEE.push.w / 2) and a.x < 160


def test_push_boxes_keep_fighters_apart():
    fight, a, b = duel(gap=40)
    for _ in range(60):
        fight.step(Intent(dx=1), Intent(dx=-1))               # walking into each other
    assert b.x - a.x >= TRAINEE.push.w - 1e-6


def test_trades_combos_and_a_knockout():
    fight, a, b = duel(gap=30)
    fight.step(Intent(attack="jab"), Intent(attack="jab"))
    hits = [e for _ in range(8) for e in fight.step() if e[0] == "hit"]
    assert len(hits) == 2 and a.hp == b.hp == TRAINEE.hp - 30  # both landed on the same frame
    stunner = with_moves(TRAINEE, poke=Move("poke", 3, 2, 4, damage=10, hitstun=30, hitstop=0,
                                            pushback=0, hit=(Box(6, 30, 20, 8),)))
    fight = Fight(Fighter(stunner, 100), Fighter(stunner, 130))
    a, b = fight.fighters
    combos = []
    for _ in range(3):
        fight.step(Intent(attack="poke"))
        for _ in range(9):
            combos += [e[1].combo for e in fight.step() if e[0] == "hit"]
    assert combos == [1, 2, 3]
    b.hp = 5
    fight.step(Intent(attack="poke"))
    events = [e for _ in range(9) for e in fight.step()]
    assert ("ko", 1) in events and fight.over and b.state == "down"


def test_the_frame_lab():
    from hearthglyph.bench.frames_ui import DUMMY, FramesScene
    sc = FramesScene(mode="quadrant")
    app = App(sc, headless=(100, 26))
    app.step(dt=0)
    app.feed(Key("d"), Key("d"))                               # guard standing
    app.step(dt=0)
    assert DUMMY[sc.dummy] == "guard standing"
    app.feed(Key("space"))                                     # pause, then a frame at a time
    app.step(dt=0)
    app.feed(Key("2"))
    app.step(dt=0)
    for _ in range(60):
        app.feed(Key("."))
        app.step(dt=0)
    assert sc.result == "kick blocked: -4 (the book says -4)"
    assert "active" in sc.strips[0] and "freeze" in sc.strips[0] and "blockstun" in sc.strips[1]
    screen = app.screen.front.text()
    assert "kick blocked: -4" in screen and "sweep" in screen


def test_the_lab_keeps_short_hit_boxes_in_view():
    from hearthglyph.bench.frames_ui import FramesScene
    sc = FramesScene(mode="quadrant")
    App(sc, headless=(100, 26)).step(dt=0)
    assert sc.key_latch == 0.4
    sc.queued = "jab"                                          # two active frames: easily missed at 30 fps
    seen = []
    for _ in range(30):
        sc.step()
        seen.append(bool(sc.glow[0]))
        if sc.fight.hitstop:
            assert sc.glow[0] and sc.glow[0][0][2]             # held through the freeze, marked as a hit
    first = seen.index(True)
    assert sum(seen) >= sc.GLOW + 2 and not any(seen[first + sum(seen):])


# ------------------------------------------------------------------- step 2: inputs and combos
def press(*steps):
    """Intents from a little script: "2", "3", "6z" (forward and z), "." nothing, "4" back."""
    out = []
    for s in steps:
        d = s[0] if s and s[0].isdigit() else "5"
        button = s[-1] if s and s[-1].isalpha() else None
        dx = {"6": 1, "3": 1, "9": 1, "4": -1, "1": -1, "7": -1}.get(d, 0)
        out.append(Intent(dx=dx, crouch=d in "123", button=button))
    return out


def run(fight, intents, other=None):
    events = []
    for it in intents:
        events += fight.step(it, other or Intent())
    return events


def test_numpad_and_motions():
    from hearthglyph.engine.fight import Command, InputLog, numpad
    assert numpad(1, False, 1) == 6 and numpad(1, False, -1) == 4 and numpad(-1, True, 1) == 1
    assert numpad(0, True, 1) == 2 and numpad(0, False, -1) == 5

    def log(*dirs):
        out = InputLog()
        for f, d in enumerate(dirs):
            out.add(f, d, None)
        return out

    for dirs, motion, made in [((5, 2, 3, 6), "236", True), ((5, 2, 3), "236", True),      # (lenient: 23)
                               ((2, 2, 6, 6), "236", False), ((6, 6, 6), "66", False),       # held is not two
                               ((6, 5, 6), "66", True), ((6, 2, 3), "623", True),
                               ((2, 3, 6) + (5,) * 10, "236", False),                       # too long ago
                               ((4,) * 35 + (6,), "[4]6", True), ((4,) * 10 + (6,), "[4]6", False),
                               ((1,) * 31 + (3, 6), "[4]6", True)]:
        assert log(*dirs).motion(motion, len(dirs) - 1) is made, (dirs, motion)
    assert Command("236", "z", "rush").label == "↓↘→ z" and Command("[4]6", "c", "x").label == "←…→ c"
    with pytest.raises(HearthValueError):
        Command("2x6", "z", "rush")


def test_buttons_become_moves():
    fight, a, b = duel(gap=80)
    run(fight, press("z"))
    assert a.move.name == "jab"
    fight, a, b = duel(gap=80)
    run(fight, press("2", "2x"))
    assert a.move.name == "sweep"                              # crouching x
    fight, a, b = duel(gap=80)
    run(fight, press("2", "3", "6z"))
    assert a.move.name == "rush"                               # a quarter circle forward
    fight, a, b = duel(gap=80)
    run(fight, press("6", "2", "3x"))
    assert a.move.name == "rising"
    fight, a, b = duel(gap=80)
    run(fight, press(*["4"] * 35, "6", "6c"))
    assert a.move.name == "charge"
    fight, a, b = duel(gap=80)
    run(fight, press("6c"))
    assert a.move.name == "overhead"
    fight, a, b = duel(gap=80)
    x = a.x
    run(fight, press("6", ".", "6") + press(*["."] * 20))
    assert a.x > x + 30                                        # a dash
    with pytest.raises(HearthValueError):
        with_moves(TRAINEE).__class__("Bad", TRAINEE.moves, normals={"z": "nothing"})


def test_the_buffer_and_cancels_make_combos():
    fight, a, b = duel(gap=80)
    run(fight, press("x", *["."] * 22, "z", *["."] * 4))
    assert a.move.name == "jab"                                # pressed 3 frames early, it still came out
    fight, a, b = duel(gap=28)
    events = run(fight, press("z", *["."] * 7, "x", *["."] * 14, "2", "3", "6z", *["."] * 40))
    hits = [e[1] for e in events if e[0] == "hit"]
    assert [(h.move.name, h.combo) for h in hits] == [("jab", 1), ("kick", 2), ("rush", 3)]
    assert [h.damage for h in hits] == [30, 60, 72]            # the third hit scaled to 0.8
    assert b.hp == TRAINEE.hp - 162
    fight, a, b = duel(gap=80)                                 # a whiff can't be cancelled
    run(fight, press("z", *["."] * 6, "x"))
    assert a.move.name == "jab" and not a.can_cancel("kick")


def test_launch_and_juggle():
    fight, a, b = duel(gap=24)
    events = run(fight, press("6", "2", "3x"))
    for k in range(90):
        events += fight.step(Intent(button="z" if k % 3 == 0 else None))
    hits = [e[1] for e in events if e[0] == "hit"]
    assert hits[0].move.name == "rising" and len(hits) >= 2 and hits[1].combo == 2
    assert b.state in ("down", "idle") and b.y == 0
    fight, a, b = duel(gap=24)
    b.state, b.juggle = "air", 4                                # juggled out: out of reach
    assert b.hurtboxes() == []
    fight, a, b = duel(gap=24)
    run(fight, press("6", "2", "3x"))
    assert a.hurtboxes() == []                                  # untouchable as it starts


def test_throws_and_breaking_them():
    fight, a, b = duel(gap=20)
    events = run(fight, press("v", *["."] * 40))
    kinds = [e[0] for e in events]
    assert kinds[:2] == ["grab", "throw"] and b.hp == TRAINEE.hp - 120 and b.x < a.x   # over to the other side
    for when in (4, 6, 12):                                   # as it grabs, in the freeze, a little after
        fight, a, b = duel(gap=20)
        fight.step(Intent(button="v"))
        events = []
        for k in range(30):
            events += fight.step(Intent(), Intent(button="v" if k == when else None))
        assert "tech" in [e[0] for e in events] and b.hp == TRAINEE.hp, when
    fight, a, b = duel(gap=20)
    fight.step(Intent(button="v"))
    events = [e for k in range(40) for e in fight.step(Intent(), Intent(button="v" if k == 25 else None))]
    assert "throw" in [e[0] for e in events]                    # too late
    fight, a, b = duel(gap=20)                                  # nothing to grab in blockstun
    b.state, b.stun = "blockstun", 30
    assert "grab" not in [e[0] for e in run(fight, press("v", *["."] * 10))]


def test_the_lab_reads_buttons_and_counts_combos():
    from hearthglyph.bench.frames_ui import FramesScene
    sc = FramesScene(mode="quadrant")
    app = App(sc, headless=(110, 30))
    app.step(dt=0)
    sc.held = lambda name: False                               # (no held keys: the axis is 0)
    for key in ["z"] + [None] * 7 + ["x"] + [None] * 20:
        if key:
            sc.pressed.append(key)
        sc.step()
    assert sc.combo == "2 hits · 90 damage"
    app.feed(Key("t"))
    app.step(dt=0)
    assert sc.tech
    sc.reset()
    sc.pressed.append("v")
    for _ in range(40):
        sc.step()
    assert "broken" in sc.result
    app.dirty = True
    app.step(dt=0)
    screen = app.screen.front.text()
    assert "your inputs" in screen and "↓↘→ z" in screen


def test_dragon_punch_without_the_down_alone_and_the_lab_shows_charge_and_dashes():
    fight, a, b = duel(gap=30)
    events = run(fight, press("6", "6", "3", "3", "3x", *["."] * 20))
    assert a.move is None or a.move.name == "rising"           # forward, down-forward, down-forward
    assert any(e[0] == "hit" and e[1].move.name == "rising" for e in events)   # and it reaches
    from hearthglyph.bench.frames_ui import FramesScene
    sc = FramesScene(mode="quadrant")
    app = App(sc, headless=(110, 30))
    app.step(dt=0)
    sc.axis = lambda: -1                                       # holding back
    for _ in range(40):
        sc.step()
    assert sc.charged() == 40
    app.dirty = True
    app.step(dt=0)
    assert "ready" in app.screen.front.text()
    sc.reset()
    sc.axis = lambda: 0
    sc.queued = "dash"
    sc.step()
    app.dirty = True
    app.step(dt=0)
    row = next(line for line in app.screen.front.lines() if "dash" in line and "(moves)" in line)
    assert row                                                 # (drawn bold while dashing)


# ------------------------------------------------------------------- step 3: fighters as data
def test_poses_are_drawn_from_angles():
    from hearthglyph.engine.fightart import HEIGHT, POSES, WIDTH, Look, Pose, draw_pose, sample_art
    rows = draw_pose(Pose())
    assert len(rows) == HEIGHT and {len(r) for r in rows} == {WIDTH}
    assert rows[-1].strip(".") and not rows[0].strip(".")     # feet on the floor, room above the head
    assert set("".join(rows)) <= set(".abcdef")
    lifted = draw_pose(Pose(lift=10))
    assert not lifted[-1].strip(".") and lifted[-11].strip(".")
    other = draw_pose(Pose(), Look(gi="#202020"))
    assert other == rows                                       # colours are the palette's business
    art = sample_art(Look(gi="#202020"))
    assert art.palette["b"] == "#202020" and set(art.frames) == set(POSES)
    assert art.pose_for("idle", 0) == art.frames["idle"] and art.pose_for("idle", 15) == art.frames["idle2"]
    assert art.pose_for("attack", 3, "jab", "active", 2, 1) == art.frames["jab"]
    assert art.pose_for("attack", 3, "kick", "recovery", 14, 13) == art.frames["kick_ready"]


def test_a_fighter_picks_its_picture():
    fight, a, b = duel(gap=60)
    art = TRAINEE.art
    assert a.sprite() == art.frames["idle"]
    fight.step(Intent(button="z"))
    assert a.sprite() == art.frames["jab_ready"]
    for _ in range(4):
        fight.step()
    assert a.phase == "active" and a.sprite() == art.frames["jab"]
    b.state, b.crouching = "blockstun", True
    assert b.sprite() == art.frames["crouch_block"]
    b.state = "down"
    assert b.sprite() == art.frames["down"]
    plain = Fighter(with_moves(TRAINEE).__class__("Boxes", TRAINEE.moves), 0)
    assert plain.sprite() is None


def test_fighters_are_files(tmp_path):
    from hearthglyph.engine.fight import Character
    path = TRAINEE.save(tmp_path / "trainee.json")
    back = Character.load(path)
    assert back.to_data() == TRAINEE.to_data() and back.moves == TRAINEE.moves
    assert back.commands == TRAINEE.commands and back.art.frames == TRAINEE.art.frames
    (tmp_path / "bad.json").write_text('{"name": "x"}', encoding="utf-8")
    with pytest.raises(CorruptSaveError):
        Character.load(tmp_path / "bad.json")
    (tmp_path / "worse.json").write_text("{", encoding="utf-8")
    with pytest.raises(CorruptSaveError):
        Character.load(tmp_path / "worse.json")
    from hearthglyph.__main__ import _scene, build_parser
    scene, _ = _scene("frames", build_parser().parse_args(["frames", str(path)]))
    assert scene.character.name == "Trainee"


def test_the_lab_draws_the_fighters():
    from hearthglyph.bench.frames_ui import FramesScene
    sc = FramesScene(mode="quadrant")
    app = App(sc, headless=(110, 30))
    app.step(dt=0)
    skin = TRAINEE.art.palette["a"]
    from hearthglyph.term.pixels import PixelCanvas
    c = PixelCanvas.for_cells(76, 23, "quadrant", fill="#0c0e14")
    sc.draw_stage(c)
    assert skin in c.px                                         # the picture is drawn
    assert sc._mirrored(TRAINEE.art.frames["idle"])[10] == TRAINEE.art.frames["idle"][10][::-1]


def test_a_slow_dragon_punch_and_jab_into_it():
    from hearthglyph.engine.fight import InputLog
    log = InputLog()
    for f, d in enumerate((6,) * 20 + (3,) * 25):             # forward a while, then down-forward held long
        log.add(f, d, None)
    assert log.motion("623", 44)
    log = InputLog()
    for f, d in enumerate((5,) * 20 + (3,) * 25):             # down-forward alone isn't one
        log.add(f, d, None)
    assert not log.motion("623", 44)
    fight, a, b = duel(gap=30)                                  # jab, then (cancelled) a dragon punch
    intents = press("z", ".", ".", ".", ".", *["6"] * 4, *["3"] * 12, "3x", *["."] * 30)
    hits = [e[1].move.name for e in run(fight, intents) if e[0] == "hit"]
    assert hits == ["jab", "rising"]
    fight, a, b = duel(gap=30)                                  # down and x alone is still the sweep
    run(fight, press("6", ".", *["2"] * 10, "2x"))
    assert a.move.name == "sweep"
