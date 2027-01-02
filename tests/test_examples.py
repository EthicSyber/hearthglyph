"""Every tutorial example runs headless and does what its tutorial says."""
import importlib.util
import sys
from pathlib import Path

import pytest

from hearthglyph.errors import HearthErrorGroup
from hearthglyph.term import App, Key

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"example_{name}", EXAMPLES / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_every_example_has_a_tutorial():
    tutorials = "".join(p.read_text("utf-8") for p in (EXAMPLES.parent / "docs" / "tutorials").glob("*.md"))
    for ex in EXAMPLES.glob("t*.py"):
        assert f"examples/{ex.name}" in tutorials, ex.name


def test_t01_counter():
    app = App(load("t01_counter").make_scene(), headless=(50, 12))
    app.feed("+", "+", "+", "-")
    assert "2" in app.step()
    app.feed("r")
    assert "Reset" in app.step()
    app.feed("q")
    app.step()
    assert not app.running


def test_t02_tasks():
    app = App(load("t02_tasks").make_scene(), headless=(80, 20))
    app.step()
    app.feed("a", *"Ship it", "enter")
    screen = app.step()
    assert "Ship it" in screen and "Added" in screen
    app.feed("d")
    assert "Deleted" in app.step()


def test_t03_signup_reports_every_problem():
    mod = load("t03_signup")
    scene = mod.make_scene()
    form = scene.form
    form.raise_errors = True
    with pytest.raises(HearthErrorGroup) as info:
        form.submit()
    assert len(info.value) >= 3
    assert {"user", "email"} <= set(info.value.by_field())


def test_t04_explorer(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "big.bin").write_bytes(b"x" * 5000)
    (tmp_path / "small.txt").write_text("hi", encoding="utf-8")
    app = App(load("t04_explorer").make_scene(tmp_path), headless=(100, 24))
    screen = app.step()
    assert "big.bin" in screen and "small.txt" in screen and "sub" in screen


def test_t05_wizard_without_a_terminal(monkeypatch, capsys):
    answers = iter(["demo-app", "8080", "1", "1", "y"])
    monkeypatch.setattr("builtins.input", lambda *a: next(answers, ""))
    load("t05_wizard").main()
    assert "demo-app" in capsys.readouterr().out


def test_t06_errors_runs(capsys):
    load("t06_errors").main()
    out = capsys.readouterr().out
    assert "did you mean 'blackjack'" in out and "3 problems" in out


def test_t07_higher_always_finishes():
    higher = load("t07_higher").higher
    for seed in range(40):
        st = higher.new_game(higher.make_players("A", 2), seed)
        for p in st.players:
            p.is_human = False
        higher.play_out(st, max_steps=20_000)
        assert st.over and st.winners


def test_t08_whist_scores_partnerships():
    whist = load("t08_whist").whist
    st = whist.new_game(whist.make_players(), 1)
    for p in st.players:
        p.is_human = False
    whist.play_out(st)
    assert st.over
    assert sorted(st.winners) in ([0, 2], [1, 3])
    assert max(st.data["score"]) >= whist.target


def test_t09_crawler():
    app = App(load("t09_crawler").make_scene(seed=3), headless=(80, 30))
    app.step()
    for key in ["right"] * 6 + ["down"] * 6 + ["left"] * 6 + ["up"] * 6:
        app.feed(key)
        app.step(dt=0.05)
    assert app.running


def test_t11_motion():
    mod = load("t11_motion")
    app = App(mod.make_scene(), headless=(70, 22))
    screen = app.step(dt=0.05, frames=60)
    assert "HEARTHGLYPH" in screen and "▸ out_cubic" in screen and "Every frame" in screen
    app.feed("down", "space", "b")
    screen = app.step(dt=0.05, frames=5)
    assert "▸ in_out_sine" in screen and app.scene.fire.alive > 30
    app.feed("t")
    app.step(dt=0.05, frames=15)
    assert "another scene" in app.snapshot() and len(app.stack) == 1
    app.feed("x")
    app.step(dt=0.05, frames=15)
    assert isinstance(app.scene, mod.Motion) and len(app.stack) == 1
    app.feed("q")
    app.step()
    assert not app.running


def test_t12_sketch(tmp_path):
    mod = load("t12_sketch")
    app = App(mod.make_scene(tmp_path), headless=(60, 20))
    assert "Sketch" in app.step() and "Sketch *" not in app.snapshot()
    app.feed("space", "right", "c", "space")
    assert "Sketch *" in app.step()
    sk = app.scene
    assert sk.pixels[0][0] == mod.COLOURS[0] and sk.pixels[0][1] == mod.COLOURS[1]
    app.feed("ctrl+z")
    app.step()
    assert sk.pixels[0][1] == mod.BLANK
    app.feed("ctrl+y", "ctrl+s")
    assert "Saved" in app.step() and "Sketch *" not in app.snapshot()
    app.feed("n")                                      # one undo takes the whole clear back
    app.step()
    assert all(c == mod.BLANK for row in sk.pixels for c in row)
    app.feed("ctrl+z")
    app.step()
    assert sk.pixels[0][1] == mod.COLOURS[1]

    again = App(mod.make_scene(tmp_path), headless=(60, 20))   # reloads the drawing and the colour
    again.step()
    assert again.scene.pixels[0][1] == mod.COLOURS[1] and again.scene.prefs["colour"] == 1

    old = mod.Store("hearthglyph-sketch", version=1, folder=tmp_path / "v1")
    old.save("drawing", [[mod.BLANK] * mod.W for _ in range(mod.H)])
    upgraded = mod.make_scene(tmp_path / "v1")                  # a version-1 file is upgraded
    assert upgraded.store.load("drawing")["title"] == "untitled"

    app.feed("x", "q")                                 # erase a pixel, then try to quit
    app.step()
    assert "without saving" in app.snapshot()


def test_t13_notes(tmp_path):
    mod = load("t13_notes")
    (tmp_path / "todo.md").write_text("# Todo\n\n- **milk**\n", encoding="utf-8")
    (tmp_path / "skip.py").write_text("x = 1", encoding="utf-8")
    app = App(mod.make_scene(tmp_path, tmp_path / "data"), headless=(80, 24))
    assert "Notes" in app.step()
    app.feed("ctrl+o")
    screen = app.step()
    assert "todo.md" in screen and "skip.py" not in screen
    app.feed(*"todo", "enter")
    screen = app.step()
    assert "Todo" in screen and "• milk" in screen and "**" not in screen
    app.feed("ctrl+e", "ctrl+end", "end", "space", *"and", "space", *"eggs")
    assert "todo.md *" in app.step()
    app.feed("ctrl+o")                                  # unsaved: asks first
    assert "Discard" in app.step()
    app.feed("escape")                                  # esc means "Keep editing"
    app.step()
    app.feed("ctrl+s")
    assert "Saved todo.md" in app.step()
    assert (tmp_path / "todo.md").read_text(encoding="utf-8").endswith("and eggs")
    app.feed("ctrl+n", *"fresh", "ctrl+s")              # new note: save asks for a name
    app.step()
    app.feed("tab", "ctrl+u")
    for _ in range(20):
        app.feed("backspace")
    app.feed(*"fresh.md", "enter")
    app.step()
    assert (tmp_path / "fresh.md").read_text(encoding="utf-8") == "fresh"
    again = App(mod.make_scene(tmp_path, tmp_path / "data"), headless=(80, 24))
    again.step()
    again.feed("ctrl+p", *"todo")                        # recent files are in the palette
    assert "Recent: todo.md" in again.step()


def test_t15_chat():
    import time
    mod = load("t15_chat")
    host = App(mod.make_scene("host", name="Ash", port=0, bind="127.0.0.1"), headless=(70, 14))
    assert host.wait_until(lambda: host.scene.server.ready, 5)
    port = host.scene.server.port
    guest = App(mod.make_scene("join", f"127.0.0.1:{port}", "Bo"), headless=(70, 14))

    def both(pred):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            host.step(dt=0.05)
            guest.step(dt=0.05)
            if pred():
                return True
            time.sleep(0.005)
        return False
    assert both(lambda: "Bo joined" in host.snapshot())
    guest.feed(*"hi [bold]there", "enter")
    assert both(lambda: "hi [bold]there" in host.snapshot())          # markup in messages is shown, not obeyed
    host.feed(*"welcome", "enter")
    assert both(lambda: "Ash: welcome" in guest.snapshot())
    guest.close()
    host.close()


def test_t16_health():
    from hearthglyph.bench.http import HttpError, Response
    mod = load("t16_health")
    calls = []

    def fake_send(req):
        calls.append(req.url)
        if "down" in req.url:
            raise HttpError("couldn't connect to down.test:443: Connection refused")
        status = 503 if "sick" in req.url else 200
        return Response(status, "OK", [], b"", req.url, timing={"total": 40.0 + len(calls)})

    sc = mod.Health(["https://ok.test", "https://sick.test", "https://down.test"], every=5, sender=fake_send,
                    certs=lambda url: 10 if "ok" in url else 90)
    app = App(sc, headless=(100, 24))
    app.step()
    assert app.wait_until(lambda: all(s.checks for s in sc.sites), 5)
    shot = app.step()
    assert "0 of 3 up" in shot
    states = {s.url: s.state for s in sc.sites}
    assert states == {"https://ok.test": "warn", "https://sick.test": "down", "https://down.test": "down"}
    assert "10d" in shot and "Connection refused" not in shot and "ms" in shot
    app.feed("down", "down")
    shot = app.step()
    assert "down.test" in shot and "✖ couldn't connect" in shot
    before = len(calls)
    app.step(dt=5.1)                                       # the next round of checks
    assert app.wait_until(lambda: len(calls) >= before + 3, 5)
    app.feed("a", *"new.test", "enter")
    app.step()
    assert app.wait_until(lambda: sc.sites[-1].checks == 1, 5)
    assert sc.sites[-1].url == "https://new.test" and sc.sites[-1].state == "up"
    app.feed("d")
    app.step()
    assert len(sc.sites) == 3
    app.feed("q")
    app.step()
    assert not app.running


def test_t17_arena():
    import random

    from hearthglyph.realm import ABILITIES, Battle, auto_command
    from hearthglyph.realm.rpg import STATUS_EFFECTS, STATUSES
    before = set(ABILITIES)
    mod = load("t17_arena")
    assert set(ABILITIES) - before <= {"shield_bash", "brace", "hex", "quickshot", "field_dressing", "tail_lash",
                                       "bellow", "acid_spit"}
    try:
        sc = mod.Arena("wait", seed=3)
        app = App(sc, headless=(100, 30))
        for _ in range(60):
            app.step(dt=0.1)
            if sc.hero is not None:
                break
        assert sc.hero is not None and sc.battle.paused                 # waiting for a command
        shot = app.step()
        assert "The Pit Wyrm" in shot and "Quickshot" in shot and "back row" in shot
        app.feed("enter")                                               # Attack: one foe, no need to ask
        app.step()
        assert any("Wyrm takes" in t or "misses" in t.lower() for t in sc.log.lines)
        app.feed("m")                                                    # turn by turn: a new fight
        for _ in range(60):
            app.step(dt=0.1)
            if sc.hero is not None:
                break
        assert sc.battle.mode == "turn" and "Round 1" in app.step() and sc.battle.enemies[0].hp == 420
        app.feed("m")                                                    # then active time
        app.step()
        assert sc.battle.mode == "active"
        app.feed("tab")                                                  # let it fight
        for _ in range(4000):
            app.step(dt=0.1)
            if sc.battle.over:
                break
        assert sc.battle.over and ("enter: fight again" in app.step())
        app.feed("enter")
        app.step()
        assert not sc.battle.over

        def fight(seed):
            b = Battle(mod.fighters(), [mod.wyrm()], random.Random(seed), rules=mod.RULES)
            while not b.over:
                b.tick(0.1)
                hero = b.next_ready()
                if hero is not None and not b.over:
                    b.execute(auto_command(b, hero))
            return b.outcome == "victory"
        assert 0.25 < sum(fight(s) for s in range(60)) / 60 < 0.8       # hard, not hopeless
    finally:
        for k in ("dazed", "hexed", "braced"):
            STATUSES.pop(k, None)
            STATUS_EFFECTS.pop(k, None)
        for k in set(ABILITIES) - before:
            ABILITIES.pop(k)


def test_t18_lanterns(tmp_path, monkeypatch):
    from hearthglyph.engine import LevelEditor, LevelFile, Position
    mod = load("t18_lanterns")
    g = mod.LanternRun()
    app = App(g, headless=(80, 16), fps=60)
    app.term.feed("\x1b[?27u\x1b[1;1:1C")                     # hold right (with key releases)
    app.step(frames=40)
    assert g.hero[Position].x > 6 and g.stats["coins"] >= 1
    gate = list(g.gate)
    for lantern in g.lanterns:                                 # light them all: the gate opens
        g.hero[Position].jump(lantern[Position].x - 1, lantern[Position].y - 2)
        app.step(frames=2)
    assert "3 of 3 lanterns lit" in app.snapshot() and g.director.running("cutscene")
    app.step(frames=300)
    assert not any(b.alive for b in gate) and not g.director.running("cutscene")
    flag = g.world.tagged("goal")[0]
    g.hero[Position].jump(flag[Position].x - 4, flag[Position].y - 1)
    app.step(frames=40)
    assert g.won and g.stats.get("time") is not None and g.store.load("ghost")
    monkeypatch.chdir(tmp_path)                                # the editor, and playing from it
    ed = mod.editor()
    assert isinstance(ed, LevelEditor) and not ed.problems and ed.meta["name"] == "Lantern Run"
    app = App(ed, headless=(100, 24))
    app.step()
    app.feed("f5")
    app.step()
    assert isinstance(app.scene, mod.LanternRun) and app.scene.back is not None
    app.feed("escape")
    app.step()
    assert app.scene is ed
    app.feed("ctrl+s")
    app.step()
    assert LevelFile.load(tmp_path / "lantern-run.txt").find("L")


def test_t19_spells(tmp_path, monkeypatch):
    from hearthglyph.term.abilityfx import AbilityFX
    mod = load("t19_spells")
    sc = mod.Training()
    app = App(sc, headless=(64, 16))
    app.step()
    cast = sc.cast("1")
    while not cast.done:
        cast.update(1 / 30)
        sc.fx.update(1 / 30)
    assert sc.dummy_hp == 100 - 12 - 2 and cast.events == ["sound:lance", "hit", "sound:sizzle", "sound:thud", "burn"]
    app.feed("2")
    app.step(frames=60)
    assert sc.dummy_hp == 86 - 8 and "Frost Nova hits" in app.snapshot()
    look = mod.drain()
    assert look.phase("linger").cues[0]["changes"]["add_behaviours"][0]["Attract"]["target"] == "caster"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["t19_spells.py", "--save"])
    mod.main()
    assert AbilityFX.load(tmp_path / "ember-lance.json").to_data() == mod.EMBER_LANCE.to_data()


def test_t20_desk(tmp_path):
    from hearthglyph.term.keys import Mouse, Paste
    from hearthglyph.term.menubar import MenuScene
    mod = load("t20_desk")
    sc = mod.Office(tmp_path / "log.txt")
    app = App(sc, headless=(80, 24))
    app.step(dt=0)
    dark, lit = sc.rounds.dark._rows, sc.rounds.lit._rows
    app.feed(Mouse(dark.x + 2, dark.y, "left", "press"), Mouse(dark.x + 2, dark.y + 2, "left", "drag"),
             Mouse(lit.x + 2, lit.y, "left", "drag"), Mouse(lit.x + 2, lit.y, "left", "release"))
    app.step(dt=0)
    assert sc.rounds.lit.items == ["North Bridge"] and "lit North Bridge" in sc.log.text
    app.feed("f5", "f7")                                     # light the next; bring the log up
    app.step(dt=0)
    assert sc.rounds.lit.items == ["North Bridge", "Mill Ford"] and sc.desk.focused.content is sc.log
    log = sc.log._surface.rect
    dark = sc.rounds.dark._rows
    app.feed(Mouse(dark.x + 2, dark.y, "left", "press"), Mouse(dark.x + 2, dark.y + 2, "left", "drag"),
             Mouse(log.x + 2, log.y + log.h - 1, "left", "drag"), Mouse(log.x + 2, log.y + log.h - 1, "left", "release"))
    app.step(dt=0)
    assert "Old Kiln" in sc.log.text and "Old Kiln" in sc.rounds.dark.items      # copied into the log, kept
    sc.log.select_all()
    app.feed("ctrl+g")
    app.step(dt=0)
    assert app.clipboard == sc.log.text
    app.feed(Mouse(log.x + 2, log.y + 1, "right", "press"))
    app.step(dt=0)
    assert isinstance(app.scene, MenuScene) and "Copy" in [i.label for i in app.scene.levels[0]["items"]]
    app.feed("escape", "f10", "enter")                       # File ▸ Save the log
    app.step(dt=0)
    assert (tmp_path / "log.txt").read_text(encoding="utf-8").startswith("Lamp log")
    f = tmp_path / "route.txt"
    f.write_text("past the mill", encoding="utf-8")
    app.feed(Paste(f'"{f}"'))
    app.step(dt=0)
    assert sc.desk.focused.label == "route.txt" and sc.message == "opened route.txt"


def test_t21_cellar(tmp_path, monkeypatch):
    import math

    from hearthglyph.engine import Stats
    from hearthglyph.engine.dungeon import check_dungeon
    from hearthglyph.engine.dungeonedit import DungeonEditor
    from hearthglyph.engine.leveledit import LevelFile
    mod = load("t21_cellar")
    assert check_dungeon(LevelFile.parse(mod.LEVEL), mod.BRUSHES, mod.LEGEND) == []
    g = mod.Cellar(stats=Stats("lamplit-cellar", save=False))
    app = App(g, headless=(80, 24))
    app.step(dt=0)
    d, you = g.dungeon, g.you
    gate = d.cells[d.doors["gate 1"]["cells"][0]]
    assert len(g.lamps) == 3 and {c.kind.name for c in g.creatures} == {"moth"}

    def stand(x, y, facing):
        you.x, you.y, you.angle = x, y, facing
        you.sector = d.level.sector_at(x, y)

    gx, gy = d.centre(*d.doors["gate 1"]["cells"][0])
    stand(gx, gy - 2, 180)                                     # at the gate: it won't open
    app.feed(Key("space"))
    app.step(dt=0)
    assert "Light the lamps" in g.message and g.machines.doors[gate].state == "closed"
    for i, lamp in enumerate(g.lamps):                         # light them, facing each from beside it
        for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2)):
            if d.level.sector_at(lamp.x + dx, lamp.y + dy) is not None:
                stand(lamp.x + dx, lamp.y + dy, math.degrees(math.atan2(-dx, dy)) % 360)
                break
        dark = d.level.sectors[d.level.sector_at(lamp.x, lamp.y)].light
        assert g.light() and g.lit == i + 1
        assert d.level.sectors[d.level.sector_at(lamp.x, lamp.y)].light > dark
    assert "gate grinds open" in g.message and g.machines.doors[gate].state in ("opening", "open")
    assert not g.light()                                       # nothing left to light
    for _ in range(40):
        g.update(1 / 30)
    out = next(c for c, s in d.cells.items() if s == d.exits[0])
    stand(gx, gy - 1, 180)
    for _ in range(400):                                       # down through the gate, to the way out
        if g.finished:
            break
        tx, ty = d.centre(*out)
        you.angle = math.degrees(math.atan2(tx - you.x, -(ty - you.y))) % 360
        you.walk(0.12, 0)
        g.update(1 / 30)
    assert g.finished and g.best["time"] > 0 and "best yet" in g.message
    monkeypatch.chdir(tmp_path)                                # the editor, and playing from it
    ed = mod.editor()
    assert isinstance(ed, DungeonEditor) and not ed.problems and "l" in ed.by_char
    app = App(ed, headless=(110, 30))
    app.step(dt=0)
    app.feed(Key("f5"))
    app.step(dt=0)
    assert isinstance(app.scene, mod.Cellar) and app.scene.back is not None
    app.feed(Key("escape"))
    app.step(dt=0)
    assert app.scene is ed
    app.feed(Key("ctrl+s"))
    app.step(dt=0)
    assert LevelFile.load(tmp_path / "lamplit-cellar.txt").find("l")


def test_t22_yard(tmp_path):
    from hearthglyph.engine.arcade import ArcadeScene
    from hearthglyph.engine.fight import DOWN, Character, Fight, Fighter, Intent
    from hearthglyph.engine.trials import TrialsScene
    from hearthglyph.engine.versus import VersusScene
    from test_trials_replays import land
    mod = load("t22_yard")
    swing = mod.SWING
    assert swing.on_hit() == DOWN - (swing.active - 1 + swing.recovery) == 17 and swing.on_block() == -11
    wick = mod.wick()
    assert wick.art.frames["swing"] != wick.art.frames["heavy"] and "ember" in wick.art.costumes
    a, b = Fighter(wick, 100), Fighter(wick, 126, -1)
    fight = Fight(a, b)
    for dx, crouch in ((0, True), (-1, True), (-1, False)):   # 2, 1, 4 ...
        fight.step(Intent(dx=dx, crouch=crouch))
    fight.step(Intent(dx=-1, button="x"))                     # ... x
    assert a.move.name == "lamp swing"
    trials = TrialsScene(wick, trials=mod.TRIALS, stage=mod.YARD, mode="quadrant", seed=1)
    App(trials, headless=(100, 30))
    for i, trial in enumerate(trials.trials):
        trials.go(i)
        assert land(trials, trial), trial.name
    climb = mod.climb()
    assert isinstance(climb, ArcadeScene) and [r.opponent.name for r in climb.plan.rungs] == ["Soot", "the Smith"]
    assert climb.plan.rungs[-1].boss and climb.plan.rungs[-1].level == 4 and "Wick" in climb.plan.endings
    app = App(climb, headless=(100, 30))
    app.step(dt=0.5)
    app.feed(Key("enter"))
    app.step(dt=0)
    assert isinstance(app.scene, VersusScene) and app.scene.stage.name == "Lantern Yard"
    path = tmp_path / "wick.json"
    assert mod.main(["--save", str(path)]) == 0
    back = Character.load(path)
    assert back.moves["lamp swing"] == swing and back.art.frames == wick.art.frames


def test_t23_warrens(tmp_path, capsys):
    from hearthglyph.bench.lootedit import LootEditor
    from hearthglyph.bench.monsteredit import MonsterEditor
    from hearthglyph.engine.rogue import load_game
    from test_delve import play
    mod = load("t23_warrens")
    g = mod.game()
    assert sum(k.boss for k in g.kinds) == 1 and all(not k.loot or k.loot in g.tables for k in g.kinds)
    run = mod.new_run(1)
    assert isinstance(run, mod.CandleRun) and run.hero.wax == mod.WAX and run.hero.worn["weapon"].name == "Snuffer"
    tall = run.hero.sight
    run.act("wait")
    assert run.hero.wax == mod.WAX - 1
    run.hero.wax = 1
    run.act("wait")
    assert run.hero.wax == 0 and run.hero.sight == 2 < tall and "goes out" in run.log[-1]
    assert run.light_stub() and run.hero.wax == mod.STUB - 1 and run.hero.sight > 2      # lit, then a turn burns
    assert not any(t.base.kind == "wax" for t in run.hero.pack)
    assert not run.light_stub() and "no stubs" in run.log[-1]
    run.hero.pack.append(run.forge.make("stub", run.rng, count=2))
    run.hero.wax = mod.MOST
    assert not run.light_stub() and "as tall" in run.log[-1]
    won = play(mod.new_run(1), 3000)                          # a bot fetches the Last Candle
    assert won.over == "won" and won.carrying_prize() and won.beaten.get("king")
    scene = mod.CandleScene(5)
    app = App(scene, headless=(100, 30))
    for key in ("right", "down", ".", "w"):
        app.feed(Key(key))
    app.step(dt=0)
    text = app.screen.front.text()
    assert "The Candle Warrens · floor 1 of 3" in text and "light a stub" in text and "wax" in text
    assert scene.run.hero.wax > mod.WAX - 3                   # the stub Pell set out with is lit
    assert mod.main(["--odds"]) == 0
    out = capsys.readouterr().out
    assert "floor 3 the Wax King" in out and "floor 1 dusk moth      won 100%" in out
    folder = tmp_path / "warrens"
    assert mod.main(["--save", str(folder)]) == 0
    back = load_game(folder)
    assert back.kinds == g.kinds and back.depth == 3 and set(back.tables) == set(g.tables)
    run = mod.new_run(2, back)
    assert isinstance(run, mod.CandleRun) and run.hero.name == "Pell" and run.prize == mod.PRIZE
    for editor in (MonsterEditor(folder / "monsters.json"), LootEditor(folder / "loot.json")):
        App(editor, headless=(100, 30)).step(dt=0)


def test_t24_smithy(tmp_path, monkeypatch):
    import math

    from hearthglyph.bench.worldedit import WorldEditor
    from hearthglyph.engine import Stats
    from hearthglyph.engine.armoury3d import Armoury3D, hits
    from hearthglyph.engine.kit3d import load_kit
    from hearthglyph.engine.level3d import Level3D
    from hearthglyph.engine.math3d import Vec3
    from hearthglyph.engine.shoot3d import Trail3D
    monkeypatch.chdir(tmp_path)
    mod = load("t24_smithy")
    files = mod.save()
    assert [p.name for p in files] == ["beetle.obj", "hammer.obj", "armoury.json", "the-cold-smithy.json"]
    kit = load_kit(tmp_path / "smithy" / "beetle.obj")
    assert {c["name"] for c in kit.clips} == {"idle", "walk", "attack", "hurt", "fall"}
    arm = Armoury3D.load(tmp_path / "smithy" / "armoury.json")
    beetle, hammer, crossbow = arm.kinds["ember beetle"], arm.arms["smith's hammer"], arm.arms["crossbow"]
    assert hits(hammer, beetle) == 1 and hits(crossbow, beetle) == 4             # bolts glance off the shell
    g = mod.Smithy(Level3D.load(tmp_path / "smithy" / "the-cold-smithy.json"), Stats("cold-smithy", save=False), mode="quadrant", seed=1)
    app = App(g, headless=(40, 12), fps=30)
    app.step(dt=0)
    golem = next(f for f in g.battle.foes if f.kind.name == "bellows golem")
    assert golem.carries == "back gate" and g.world.use(g.you, g.keys) is None

    def head(goal, pace, turn=True):
        you = g.you
        step = Vec3(*goal) - you.at
        if math.hypot(step.x, step.z) > 1.5:                                    # near enough, straight there
            way.update(tuple(goal), 300)
            step = (way.onward(you.at) or Vec3(*goal)) - you.at
        far = math.hypot(step.x, step.z)
        if far > 0.05:
            if turn:
                you.yaw = math.degrees(math.atan2(step.x, -step.z))
            you.move(step.x / far * pace, step.z / far * pace)

    way = Trail3D(g.world, reach=90)

    def go(goal, seconds=60, near=0.8, done=lambda: False):
        end = g.time + seconds
        while g.time < end and not g.finished:
            b, you = g.battle, g.you
            b.health = b.most_health                                            # the route, not the fight, is on trial here
            foes = [f for f in b.foes if f.alive and f.middle.distance(you.eyes) < 12 and g.world.sees(you.eyes, f.middle)]
            if foes:
                look = min(foes, key=lambda f: f.middle.distance(you.eyes)).middle - you.eyes
                you.yaw = math.degrees(math.atan2(look.x, -look.z))
                b.choose(b.weapons.index("smith's hammer") if "smith's hammer" in b.weapons else 0)
                b.fire(look)
                if look.length > 1.8:                                           # round the anvil to it
                    head(min(foes, key=lambda f: f.middle.distance(you.eyes)).body.at, 0.12, turn=False)
            else:
                if Vec3(goal[0] - you.at.x, 0, goal[2] - you.at.z).length < near or done():
                    return True
                head(goal, 0.16)
            app.step(dt=1 / 30)
        return g.finished
    assert go((0, 0.4, -6.6), near=0.1, done=lambda: "smith's hammer" in g.battle.weapons)
    for goal in ((0, 0.4, -4), (9.5, 0, -1), (9.5, 0, -13.8), (0, 0, -13.8)):
        assert go(goal), goal
    assert "smith's hammer" in g.battle.weapons and "back gate" in g.keys and not golem.alive
    assert golem.summoned == 2 and g.battle.beaten >= 5                         # it called two beetles as it was hurt
    g.you.yaw = 0                                                               # facing the back gate
    assert g.world.use(g.you, g.keys) == "opening"
    assert go((0, 0, -21)) and g.finished and g.records["time"] > 0
    ed = WorldEditor(tmp_path / "smithy" / "the-cold-smithy.json", play_with=lambda lv, **more: mod.Smithy(lv, Stats("x", save=False), **more))
    app = App(ed, headless=(120, 36))
    app.step(dt=0)
    assert ed.trouble == "" and "ember beetle" in ed.fighting("foe")
    app.feed(Key("f5"))
    app.step(dt=0)
    assert isinstance(app.scene, mod.Smithy)


def test_t25_emberford(tmp_path, monkeypatch):
    from hearthglyph.engine import Stats
    from hearthglyph.engine.commander import Commander
    from hearthglyph.engine.mission import MissionRun, load_mission
    from hearthglyph.engine.rts import load_map, load_rules
    monkeypatch.chdir(tmp_path)
    mod = load("t25_emberford")
    files = mod.save()
    assert [p.name for p in files] == ["map.json", "rules.json", "mission.json"]
    kinds, versus = load_rules(tmp_path / "emberford" / "rules.json")
    assert "mortar" in kinds["factory"].builds and kinds["mortar"].reach == 9.0
    assert load_map(tmp_path / "emberford" / "map.json").problems(kinds) == []
    m = load_mission(tmp_path / "emberford" / "mission.json")
    run = MissionRun(m, seed=2)
    you = Commander(run.field, 1, 3, seed=3)
    while not run.result and run.field.time < 400:
        run.step(1 / 30)
        you.update(1 / 30)
    assert run.result == "won" and run.field.time >= 240                        # held for four minutes
    idle = MissionRun(m, seed=2)
    while not idle.result and idle.field.time < 400:
        idle.step(1 / 30)
    assert idle.result == "lost"                                                  # the waves take it if you do nothing
    records = Stats("emberford", save=False)
    scene = mod.play(records)
    app = App(scene, headless=(110, 32))
    app.step(dt=0)
    assert not scene.lab and scene.briefing
    app.feed(Key("enter"))                                                         # past the briefing
    app.step(dt=0)
    scene.field.time = 250.0
    scene.run.end("won", "Held.")
    app.step(dt=1 / 30)
    assert records["time"] == 250.0
    sk = mod.skirmish(3)
    App(sk, headless=(110, 32)).step(dt=0)
    assert sk.them is not None and sk.them.level == 3 and "mortar" in sk.field.kinds


def test_t26_causeway(tmp_path, monkeypatch):
    from hearthglyph.engine import Stats
    from hearthglyph.engine.tactics import load_jobs, load_tactics
    monkeypatch.chdir(tmp_path)
    mod = load("t26_causeway")
    b = mod.battle()
    assert b.problems({"white", "black"}) == [] and b.goal == "leader"
    fight = b.battle(seed=1)
    garrow = next(u for u in fight.units if u.name == "Garrow")
    assert fight.job(garrow).reach == (1, 2)
    thief = next(u for u in fight.units if u.job == "thief")
    f = fight.forecast(garrow, thief, (thief.x - 2, thief.y))
    assert f.damage > 0 and f.answer is None                                    # two tiles off: no answer

    def wins(levels):
        n = 0
        for seed in range(6):
            s = b.battle(seed=seed)
            mod.harder(levels)(s)
            while s.outcome() is None and s.turn < 40:
                s.play_ai()
            n += s.outcome() == "won"
        return n
    easy, hard = wins(0), wins(3)
    assert easy >= 4 and hard < easy
    files = mod.save()
    assert [p.name for p in files] == ["battle.json", "jobs.json"]
    assert load_tactics(tmp_path / "causeway" / "battle.json").units[1].job == "halberdier"
    assert "halberdier" in load_jobs(tmp_path / "causeway" / "jobs.json")
    records = Stats("causeway", save=False)
    scene = mod.play(records, levels=1)
    app = App(scene, headless=(100, 30))
    app.step(dt=0)
    assert scene.battle.units[-1].level == 2                                     # prepared a level on
    for u in scene.battle.units:
        if u.team == 2 and u.leader:
            u.hp = 0
    scene.judge()
    assert records["turns"] == 1


def test_t27_bonfire(tmp_path, monkeypatch):
    from hearthglyph.engine import Stats
    from hearthglyph.term.ambience import Ambience
    from hearthglyph.term.music import Music, load_song
    from hearthglyph.term.sound import Player
    monkeypatch.chdir(tmp_path)
    mod = load("t27_bonfire")
    s = mod.song()
    assert s.intro == ["I"] and set(s.layers) == {"embers", "blaze"} and s.bar_seconds == pytest.approx(2.4)
    assert all(abs(v) < 1 for v in s.opening().render())
    now = [0.0]
    heard = []
    player = Player(command=heard.append, enabled=True, clock=lambda: now[0], folder=tmp_path / "s")
    music = Music(Player(command=lambda p: None, enabled=True), clock=lambda: now[0], follows=player)
    amb = Ambience(Player(command=lambda p: None, enabled=True), clock=lambda: now[0], seed=1)
    records = Stats("bonfire", save=False)
    scene = mod.play(records, music=music, player=player, ambience=amb)
    app = App(scene, headless=(70, 24))
    app.step(dt=0)
    assert music.layer_name == "embers" and amb.bed.name == "fire" and scene.heat == 3
    beat = s.beat_seconds
    for i in range(1, 9):                                                          # eight on the beat
        now[0] = i * beat + 0.02
        app.feed(Key("space"))
        app.step(dt=0)
    assert scene.streak == 8 and scene.heat == 11 and scene.blazing and records["streak"] == 8
    assert music.layer_name == "embers"                                            # waiting for the bar
    now[0] = 4 * s.bar_seconds
    app.step(dt=0)
    assert music.layer_name == "blaze" and music.share() < 1                       # the chime, the music ducked
    assert "fire crackles" in " ".join(t for t, _ in scene.captions.current()) or "chime" in app.snapshot()
    now[0] += beat / 2                                                             # off the beat
    app.feed(Key("space"))
    app.step(dt=0)
    assert scene.streak == 0 and scene.heat == 9 and records["streak"] == 8
    assert "fire sinks" in app.snapshot()
    for _ in range(2):
        now[0] += beat
        app.feed(Key("space"))
        app.step(dt=0)                                                             # half a beat off each time
    assert scene.heat == 5 and not scene.blazing
    assert "streak 0" in app.snapshot()
    path = tmp_path / "bonfire.json"
    from hearthglyph.term.music import save_song
    save_song(path, s)
    assert load_song(path).layers == s.layers


def test_t27_bonfire_redraws_on_its_own():
    assert load("t27_bonfire").Bonfire.animated is True


def test_t28_volley():
    import random

    from hearthglyph.engine.rollback import BadLine
    from hearthglyph.term.link import Link
    mod = load("t28_volley")
    game, rng = mod.Volley(), random.Random(3)
    saved, played = game.snapshot(), []
    inputs = [((rng.randrange(-1, 2), True), (rng.randrange(-1, 2), True)) for _ in range(4000)]
    for pair in inputs:
        played.append(game.step(*pair))
    assert {e[0] for events in played for e in events} == {"wall", "hit", "point", "won", "start"}
    end = game.snapshot()
    game.restore(saved)                                       # from the same place, the same game
    assert [game.step(*pair) for pair in inputs] == played and game.snapshot() == end

    a, b = mod.side(0), mod.side(1)                           # two sides, a bad line between them
    there, back = (BadLine(delay=4, jitter=3, loss=0.2, seed=n) for n in (1, 2))
    for _ in range(1500):
        for msg in back.arrived():
            a.hear(msg)
        for msg in there.arrived():
            b.hear(msg)
        a.advance((rng.randrange(-1, 2), True))
        b.advance((rng.randrange(-1, 2), True))
        there.send(a.message())
        back.send(b.message())
    known = min(a.known, b.known)
    assert known > 1400 and a.inputs()[:known] == b.inputs()[:known]
    assert a.backs > 50 and a.desync is b.desync is None
    for bad in (None, [0], [2, True], [0, 1], ["up", True], [True, True]):
        with pytest.raises((ValueError, TypeError)):
            mod.read_input(bad)

    scene = mod.play([])                                      # against the robot
    app = App(scene, headless=(80, 24))
    for _ in range(60 * 40):
        app.update(1 / 60)
        if scene.said.endswith("again"):
            break
    assert scene.said == "They win! space plays again" and scene.rollback.game.score[1] == 5
    assert scene.said in app.step(dt=0)
    app.feed(Key("space"))
    app.step(dt=1 / 60)
    for _ in range(60):
        app.update(1 / 60)
    assert scene.rollback.game.score == [0, 0] and scene.said == ""

    host = mod.play(["--host", "--port", "0"])                # two scenes, over a real link
    apps = [App(host, headless=(80, 24))]
    assert host.link.key in apps[0].step(dt=0)
    guest = mod.play(["--join", f"127.0.0.1:{host.link.port}", host.link.key])
    assert isinstance(guest.link, Link)
    apps.append(App(guest, headless=(80, 24)))
    assert apps[1].wait_until(lambda: apps[0].step(1 / 60) is not None and guest.rollback.known > 10)
    apps[1].feed(Key("up"))
    assert apps[1].wait_until(lambda: apps[0].step(1 / 60) is not None and host.rollback.game.paddles[1] < 38)
    apps[1].close()
    assert apps[0].wait_until(lambda: "left" in apps[0].snapshot())
    apps[0].close()
    with pytest.raises(SystemExit):
        mod.play(["--join", "", "k"])


def test_t29_greenhouse(tmp_path, capsys):
    from hearthglyph.bench.pcap import read
    mod = load("t29_greenhouse")
    reading = mod.message("tomatoes", 16.5, 64, 80)
    assert reading.hex(" ") == "47 48 01 08 74 6f 6d 61 74 6f 65 73 00 a5 40 50"          # as the tutorial shows it
    m = mod.GREENHOUSE.read(reading)[0]
    assert m.info == "tomatoes reading 16.5 °C 64 %" and m.get("heat") == 16.5
    assert mod.GREENHOUSE.read(mod.message("ferns", 16, 60, 9))[0].info == "ferns battery low"
    assert mod.GREENHOUSE.read(b"something else") == [] and mod.night() == mod.night()

    scene = mod.main([])
    app = App(scene, headless=(110, 30))
    for _ in range(40 * 10):
        app.update(1 / 10)
    shot = app.step(dt=0)
    assert scene.benches["tomatoes"]["heat"][-1] < mod.FROST < scene.benches["seedlings"]["heat"][-1]
    assert [f.kind for f in scene.findings] == ["port-scan"] + ["on-the-clock"] * 3
    assert "battery low" in shot and "tried 70 ports" in shot and "Open: 80." in shot
    app.feed(Key("down"))
    assert "calling home" in " ".join(app.step(dt=0).split())

    assert mod.main(["--save", str(tmp_path / "night.pcap")]) is None and "wrote" in capsys.readouterr().out
    cold = read(tmp_path / "night.pcap", protocols=[tmp_path / "greenhouse.json"], filter="greenhouse.heat < 5")
    assert cold.count > 5 and {h.message.get("sensor") for h in cold.messages} == {"tomatoes"}
    assert len(mod.main([str(tmp_path / "night.pcap")]).waiting) == len(mod.night())


def test_t30_pottery(tmp_path, capsys, monkeypatch):
    from hearthglyph.bench import services
    from hearthglyph.bench.checks import load_checks, read_checks
    from hearthglyph.bench.checktry import try_all
    from hearthglyph.bench.scanfile import load_scan

    def never(*a, **k):
        raise AssertionError("the pretend pottery asked a real network")
    monkeypatch.setattr(services._Talk, "open", never)
    mod = load("t30_pottery")
    tried = [a for _, a in try_all(read_checks(mod.json.dumps({"checks": [mod.KILN]})))]
    assert [a.text for a in tried] == ["high: It's at 1240 °C, and its page would change that for anyone", "it sees nothing"] and all(a.right for a in tried)

    before = mod.pottery(mod.LAST_WEEK, mod.MONDAY - 7 * 86400)
    todo = mod.jobs(mod.pottery(), before)
    assert [(j.where, j.level, j.new) for j in todo[:2]] == [("shelf port 6379", "high", True), ("kiln port 80", "high", False)]
    assert {j.where for j in todo if j.new} == {"shelf port 6379", "192.168.1.23 port 23", "192.168.1.23"}
    assert any("OpenSSH 7.4" in j.what for j in todo) and not any(j.new for j in mod.jobs(mod.pottery()))

    scene = mod.main([])
    app = App(scene, headless=(104, 24))
    assert "Looking round" in app.step()
    assert app.wait_until(lambda: scene.scan is not None, 20)
    shot = app.step()
    assert "4 devices" in shot and "3 new since 21 December" in shot and "redis.conf" in shot
    app.feed(Key("down"))
    assert "Set a password on the kiln" in app.step()
    app.feed("r")
    assert "looking again" in app.step() and app.wait_until(lambda: not scene.busy, 20)
    scene.look = never
    app.feed("r")
    assert app.wait_until(lambda: not scene.busy, 20) and "asked a real network" in app.step()

    assert mod.main(["--save", str(tmp_path / "p.json")]) is None and "high   new  shelf port 6379" in capsys.readouterr().out
    assert len(load_scan(tmp_path / "p.json").hosts) == 4 and any(c.name == "kiln-open" for c in load_checks(tmp_path / "kiln.json"))
    mod.main(["--since", str(tmp_path / "p.json"), "--save", str(tmp_path / "p.html")])
    assert "new  " not in capsys.readouterr().out and "<html" in (tmp_path / "p.html").read_text(encoding="utf-8")
    with pytest.raises(SystemExit):
        mod.main(["--live", "8.8.8.8"])
    assert "isn't a private network" in capsys.readouterr().err


def test_t31_bakery(tmp_path, capsys):
    from hearthglyph.bench.audit import audit
    from hearthglyph.bench.firewall import read_file
    mod = load("t31_bakery")
    for name in mod.COMPUTERS:
        assert not mod.broken(name, mod.rules_for(name))
    assert [t.trying.words for t in mod.broken("box", mod.rules_for("box", ("allow in tcp 445",)))] == ["in tcp 445 from 192.168.50.23", "in tcp 445 from 203.0.113.9"]
    found = mod.reach({name: mod.rules_for(name) for name in mod.COMPUTERS})
    assert found["till", "box", "files"] == (True, "files") and found["oven", "box", "files"] == (False, "no rule names it")
    assert not any(yes for (who, *_), (yes, _) in found.items() if who in mod.NEVER)

    scene = mod.main([])
    app = App(scene, headless=(104, 30))
    assert "28×  a guest" in app.step()
    app.feed("a")
    assert "No. This has to stay so: in tcp 445 from 192.168.50.23: block" in app.step() and not scene.learnt
    app.feed("down", "down", "a")
    assert "Added: allow in tcp 445 from 192.168.1.30" in app.step() and scene.reach["oven", "box", "files"][0]
    app.feed("a")
    assert "nothing to add" in app.step()
    app.feed("u")
    assert "Taken back" in app.step() and not scene.reach["oven", "box", "files"][0]

    assert mod.main(["--save", str(tmp_path / "shop")]) is None and "box.rules, for linux" in capsys.readouterr().out
    assert not [f for f in audit(read_file(tmp_path / "shop" / "box.rules")).findings if f.severity in ("high", "medium")]
    log = tmp_path / "pfirewall.log"
    log.write_text("nothing here\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="nothing from a firewall"):
        mod.main(["--log", str(log)])
    log.write_text("#Version: 1.5\n#Fields: date time action protocol src-ip dst-ip src-port dst-port\n", encoding="utf-8")
    empty = mod.main(["--log", str(log)])
    app = App(empty, headless=(104, 30))
    app.feed("down", "a", "u")
    assert "nothing to add" in app.step()
    mod.COMPUTERS["box"].offers["files"] = (445, ("a guest",))
    with pytest.raises(SystemExit, match="nothing was written"):
        mod.main(["--save", str(tmp_path / "other")])
    assert not (tmp_path / "other").exists()


def test_t32_library(tmp_path, capsys):
    from hearthglyph.bench.logformat import parse_format, try_format
    from hearthglyph.bench.logs import read_logs
    mod = load("t32_library")
    assert all(t.right for t in try_format(parse_format(mod.DOOR)))
    scene = mod.main([])
    found = mod.while_empty(scene.store)
    assert [a.words.split()[:2] for a in found] == [["21:20", "ines"], ["02:31", "returns"], ["03:00", "backup"]]
    assert ["after failing 194 times" in a.words for a in found] == [False, True, False]

    app = App(scene, headless=(104, 30))
    assert "192.168.4.12" in app.step()
    app.feed("right")
    assert "194×  203.0.113.50" in app.step()
    app.feed("right")
    assert "card 3310, which isn't ours" in app.step() and len(scene.did) == 3
    app.feed("left", "left", "left", "down")
    screen = app.step()
    assert "All that address 203.0.113.50 did" in screen and "GET /admin/members.csv 200" in screen and "before these" in screen
    for size in ((60, 14), (30, 8), (200, 60)):
        assert "Last night" in App(scene, headless=size).step()
    scene.close()

    assert mod.main(["--write", str(tmp_path / "library")]) is None and "door.logformat" in capsys.readouterr().out
    again = mod.main([str(tmp_path / "library")])
    assert len(again.store) == 291                                   # the format beside the logs isn't taken for one
    again.close()
    got = read_logs([tmp_path / "library"], where="what = card-refused", formats=[parse_format(mod.DOOR)])
    assert len(got.events) == 4 and got.unread == 1

    web = mod.main([str(tmp_path / "library" / "access.log")])       # no door and no sign-ins
    app = App(web, headless=(104, 30))
    app.feed("down", "up", "left")
    assert "Nobody, and nothing." in app.step()
    web.close()
    (tmp_path / "empty.log").write_text("", encoding="utf-8")
    with pytest.raises(SystemExit, match="nothing in those logs"):
        mod.main([str(tmp_path / "empty.log")])
    with pytest.raises(SystemExit, match="there's no file"):
        mod.main([str(tmp_path / "gone.log")])


def test_t33_museum(tmp_path, capsys, monkeypatch):
    from hearthglyph.bench.detect import detect_logs
    from hearthglyph.bench.respond import read_responses
    from hearthglyph.bench.sigma import read_rules
    monkeypatch.chdir(tmp_path)
    mod = load("t33_museum")
    assert mod.main(["--try"]) is None
    said = capsys.readouterr().out
    assert "the draft: A cabinet opened with the alarm on\n    It goes off 7 times" in said and said.count("Nothing found") == 2

    assert mod.main(["--write", str(tmp_path / "museum")]) is None and "museum.yml" in capsys.readouterr().out
    rules = read_rules([tmp_path / "museum" / "museum.yml"])
    week = detect_logs([tmp_path / "museum" / "week.jsonl"], rules)
    assert week.read == 28 and week.found == []
    night = detect_logs([tmp_path / "museum" / "tonight.jsonl"], rules)
    assert [f.rule.level for f in night.found] == ["critical", "high"]
    titles = {r.title for r in rules.rules}
    assert set(read_responses(tmp_path / "museum" / "what-to-do.yml")[0].fits) <= titles

    scene = mod.main([])
    app = App(scene, headless=(110, 34))

    def on() -> str:
        for _ in range(2000):
            app.step(dt=0.1)
            if scene.waiting or not scene.coming:
                break
        return app.step(dt=0)
    screen = on()
    assert "22:04, stopped" in screen and "cabinet 5 opened by olek" in screen and "? Ring the guard" in screen and "olek 50" in screen
    app.feed("s", "n")
    assert "normal from now on: user = olek and cabinet = 5" in app.step(dt=0) and "All quiet." in app.step(dt=0)
    app.feed("space")
    assert "00:40, stopped" in on()
    app.feed("space")
    assert "00:41, stopped" in on() and "(10 events)" in app.step(dt=0)
    app.feed("space")
    assert "00:47, stopped" in on() and "An address got in after many failures" in app.step(dt=0)
    app.feed("up", "c", "space")
    screen = on()
    assert "01:21, stopped" in screen and "Alarm turned off over the web, then a cabinet opened" in screen and "Don't go in alone" in screen
    app.feed("c", "s")
    app.step(dt=0)
    app.feed(*"nobody", "enter")
    assert "saved museum-case.html" in app.step(dt=0)
    page = (tmp_path / "museum-case.html").read_text(encoding="utf-8")
    assert "cabinet 7 opened" in page and "nobody" in page and "203.0.113.50" in page
    app.feed("space")
    assert "the night is over" in on()
    for size in ((60, 14), (30, 8), (200, 60)):
        App(scene, headless=size).step(dt=0)
    scene.close()
