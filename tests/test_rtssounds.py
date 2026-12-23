from hearthglyph.bench.rts_ui import RtsScene
from hearthglyph.bench.rtssounds import ON_SCREEN, PRIORITY, RTS_SOUNDS, WARNING_GAP, Heard, Soundboard, sound_for
from hearthglyph.engine.rts import ARMOURS, VERSUS, Field
from hearthglyph.term import App, Key, Mouse
from hearthglyph.term.sound import Player, Sound, Tune

VIEW = (0.0, 0.0, 20.0, 10.0)


def field(fog: bool = False) -> Field:
    rows = ["." * 60 for _ in range(30)]
    rows[3] = "." * 8 + "~~~" + "." * 49                                                # a pool for a boat
    return Field(rows, fog=fog)


def test_every_sound_is_made_and_named():
    for name, s in RTS_SOUNDS.items():
        assert isinstance(s, (Sound, Tune)) and len(s.render(8000)) > 0, name
        assert name.split(".")[0] in PRIORITY, name
    for weapon in VERSUS:
        assert f"fire.{weapon}" in RTS_SOUNDS
    for armour in ARMOURS:
        assert f"hit.{armour}" in RTS_SOUNDS
    for what in ("soldier", "vehicle", "ship", "building"):
        assert f"die.{what}" in RTS_SOUNDS
    assert RTS_SOUNDS["fire.rail"].name == "fire.rail" and set(ON_SCREEN) <= set(RTS_SOUNDS)


def test_what_each_event_sounds_like():
    f = field()
    soldier, tank = f.add("soldier", 1, 3, 3), f.add("tank", 2, 6, 3)
    boat, yard = f.add("gunboat", 2, 9, 3), f.add("yard", 1, 12, 5)
    assert sound_for("shot", {"unit": tank, "target": soldier}, 1) == "fire.shell"
    assert sound_for("hit", {"unit": tank, "target": soldier}, 1) == "hit.none"
    assert sound_for("hit", {"unit": soldier, "target": tank}, 1) == "hit.heavy"
    assert sound_for("hit", {"unit": tank, "target": yard}, 1) == "hit.building"
    assert [sound_for("died", {"unit": u}, 1) for u in (soldier, tank, boat, yard)] == \
        ["die.soldier", "die.vehicle", "die.ship", "die.building"]
    assert sound_for("made", {"unit": soldier}, 1) == "made" and sound_for("made", {"unit": tank}, 1) is None
    assert sound_for("ready", {"team": 1, "kind": "plant"}, 1) == "built"
    assert sound_for("low power", {"team": 2}, 1) is None and sound_for("low power", {"team": 1}, 1) == "warn.power"
    assert sound_for("charged", {"team": 2}, 1) == "warn.charged" and sound_for("spotted", {}, 1) is None


def test_the_board_picks_what_matters():
    f = field()
    a, b = f.add("soldier", 1, 3, 3), f.add("tank", 2, 5, 3)
    board = Soundboard(None, f, team=1)
    for _ in range(8):
        board.hear("shot", {"unit": a, "target": b})
    board.hear("died", {"unit": b, "by": a})
    board.hear("hit", {"unit": a, "target": b})
    played = board.flush(VIEW)
    assert [p[0] for p in played] == ["die.vehicle", "hit.heavy", "fire.blade"]         # most important first, no repeats
    assert board.flush(VIEW) == []
    board.hear("shot", {"unit": a, "target": b})
    assert board.flush(VIEW) == []                                                       # too soon after the last
    f.step(0.2)
    board.hear("shot", {"unit": a, "target": b})
    assert [p[0] for p in board.flush(VIEW)] == ["fire.blade"]
    board.ui("ack.move")
    assert board.flush(VIEW) == [("ack.move", 1.0, 0.0)]


def test_loud_near_and_quiet_far():
    board = Soundboard(None, field(), team=1)
    assert board.level((10, 5), VIEW)[0] == 1.0
    assert board.level((24, 5), VIEW)[0] == 0.6 and board.level((30, 5), VIEW)[0] == 0.3
    assert board.level((50, 5), VIEW)[0] == 0.0
    assert board.level((1, 5), VIEW)[1] < 0 < board.level((19, 5), VIEW)[1]               # left and right
    assert board.level(None, VIEW) == (1.0, 0.0)


def test_nothing_from_the_fog_and_warnings_now_and_then():
    f = field(fog=True)
    mine = f.add("soldier", 1, 3, 3)
    theirs = f.add("tank", 2, 50, 25)
    f.look()
    board = Soundboard(None, f, team=1)
    board.hear("shot", {"unit": theirs, "target": mine})
    played = [p[0] for p in board.flush(VIEW)]
    assert "fire.shell" not in played
    far = f.add("soldier", 1, 40, 20)
    board.hear("hit", {"unit": theirs, "target": far})                                   # hit off the screen
    assert "warn.attack" in [p[0] for p in board.flush(VIEW)]
    board.hear("hit", {"unit": theirs, "target": far})
    assert "warn.attack" not in [p[0] for p in board.flush(VIEW)]
    f.time += WARNING_GAP + 1
    assert board.warn("warn.attack") and not board.warn("warn.attack")
    board.hear("delivered", {"unit": far, "amount": 100, "to": None, "resource": "ore", "store": "money"})
    assert board.flush((0.0, 0.0, 20.0, 10.0)) == [("warn.attack", 1.0, 0.0)]           # a quiet one, off the screen


def test_a_weapon_of_your_own_has_a_stand_in():
    board = Soundboard(None, field(), team=1)
    board.waiting.append(Heard("fire.laser", (5, 5), 1))
    assert board.flush(VIEW) == [("fire.laser", 1.0, -0.32)]


def test_the_lab_makes_its_sounds(tmp_path):
    started = []
    player = Player(command=started.append, enabled=True, folder=tmp_path)
    scene = RtsScene(level=0, sounds=player)
    app = App(scene, headless=(110, 32))
    app.step(dt=0)
    f = scene.field
    soldier = next(u for u in f.units if u.kind.name == "soldier" and u.team == 1)
    scene.look_at(soldier.at)
    app.step(dt=0)
    x, y = (int((soldier.x - scene.cam[0]) * 2), int((soldier.y - scene.cam[1])) + 1)
    app.feed(Mouse(x, y, "left", "press"))
    app.feed(Mouse(x, y, "left", "release"))
    app.step(dt=1 / 30)
    app.step(dt=1 / 30)
    assert soldier in scene.sel and "choose" in player.played
    scene.order("move", at=(soldier.x + 2, soldier.y))
    app.step(dt=1 / 30)
    assert player.played[-1] == "ack.move" and started
    enemy = f.add("tank", 2, int(soldier.x) + 3, int(soldier.y))
    for _ in range(60):
        app.step(dt=1 / 30)
    assert any(n.startswith(("fire.", "hit.")) for n in player.played)
    app.feed(Key.parse("n"))
    app.step(dt=0)
    assert not scene.hearing and scene.message == "Sounds off."
    before = len(player.played)
    scene.order("stop")
    for _ in range(10):
        app.step(dt=1 / 30)
    assert len(player.played) == before and enemy is not None
    app.feed(Key.parse("r"))
    app.step(dt=0)
    assert scene.board.field is scene.field and not scene.board.on                      # kept off over a restart
