from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.jobedit import FIELDS, JobEditor, fare
from hearthglyph.engine.tactics import JOBS, SAMPLE, load_tactics, save_tactics
from hearthglyph.term import App, Key


def editor(path=None):
    ed = JobEditor(path)
    app = App(ed, headless=(100, 30))
    app.step(dt=0)
    return ed, app


def press(app, *keys):
    for k in keys:
        app.feed(Key(k))
        app.step(dt=0)


def field(ed, key):
    return next(i for i, f in enumerate(FIELDS) if f.key == key)


def test_how_jobs_fare():
    f = fare(JOBS, "swordsman", "fighter")                                   # swords beat axes
    g = fare(JOBS, "fighter", "swordsman")
    assert f.hit > g.hit and f.answer is not None
    assert fare(JOBS, "archer", "knight").answer is None                     # a lance can't answer at two
    assert fare(JOBS, "cleric", "knight") is None                            # it heals instead


def test_editing_a_job_and_the_preview():
    ed, app = editor()
    assert [i["name"] for i in ed.lists["jobs"]] == list(JOBS)
    assert "against, face to face" in app.screen.front.text()
    press(app, "right")
    ed.field = field(ed, "atk")
    press(app, "right", "shift+right")
    assert ed.jobs()["knight"].atk == JOBS["knight"].atk + 11
    ed.field = field(ed, "grows atk")
    press(app, "right")
    assert ed.jobs()["knight"].growth["atk"] == JOBS["knight"].growth.get("atk", 0) + 5
    ed.field = field(ed, "reach")
    press(app, "right")
    assert ed.jobs()["knight"].reach == (1, 2)
    press(app, "left", "left")
    assert ed.jobs()["knight"].reach == (1, 1)                              # never nearer than the near end
    ed.field = field(ed, "weapon")
    press(app, "right")
    assert ed.jobs()["knight"].weapon != "lance"
    press(app, "ctrl+z")
    assert ed.jobs()["knight"].weapon == "lance"
    ed.field = field(ed, "glyph")
    assert not ed.set_value(FIELDS[ed.field], "KK")                          # one character
    assert ed.jobs()["knight"].glyph == "K"


def test_names_follow_and_used_jobs_stay():
    ed, app = editor()
    ed.set_value(FIELDS[field(ed, "name")], "paladin")
    assert "paladin" in ed.jobs() and "knight" not in ed.jobs()
    assert any(p.job == "paladin" for p in ed.battle.units) and not any(p.job == "knight" for p in ed.battle.units)
    assert ed.set_value(FIELDS[field(ed, "name")], "archer") is False        # taken
    assert ed.item["name"] == "paladin"
    press(app, "x")                                                          # Hale is a paladin now
    assert "paladin" in ed.jobs()
    ed.row = list(ed.jobs()).index("thief")
    press(app, "x")
    assert "thief" in ed.jobs()                                              # the ford has a thief too
    press(app, "n")
    assert "thief-copy" in ed.jobs() and len(ed.jobs()) == len(JOBS) + 1
    press(app, "x")
    assert "thief-copy" not in ed.jobs()                                     # nobody is one


def test_saving_into_the_battle_and_playing(tmp_path):
    path = tmp_path / "ford.json"
    save_tactics(path, SAMPLE)
    ed, app = editor(path)
    ed.set_value(FIELDS[field(ed, "move")], 6)
    ed._save(path)
    back = load_tactics(path)
    assert back.rows == SAMPLE.rows and len(back.units) == len(SAMPLE.units)
    assert next(j for j in back.jobs if j["name"] == "knight")["move"] == 6
    assert back.battle().job(back.battle().units[0]).move == 6
    press(app, "g")
    from hearthglyph.bench.tactics_ui import TacticsScene
    assert isinstance(app.scene, TacticsScene) and app.scene.battle.jobs["knight"].move == 6
    press(app, "q")
    assert app.scene is ed
    again = JobEditor(path)
    assert next(i for i in again.lists["jobs"] if i["name"] == "knight")["move"] == 6
    scene, name = _scene("jobedit", build_parser().parse_args(["jobedit", str(path)]))
    assert isinstance(scene, JobEditor) and name == "jobedit"


def test_a_file_of_jobs_on_its_own(tmp_path):
    from hearthglyph.engine.tactics import load_jobs, save_jobs
    from hearthglyph.errors import CorruptSaveError
    import pytest
    path = tmp_path / "jobs.json"
    save_jobs(path, JOBS)
    assert load_jobs(path)["knight"] == JOBS["knight"]
    ed, app = editor(path)
    assert ed.shared and ed.battle is None
    ed.set_value(FIELDS[field(ed, "name")], "paladin")                       # nothing to follow it into
    ed._save(path)
    assert "paladin" in load_jobs(path) and "knight" not in load_jobs(path)
    press(app, "g")
    assert app.scene is ed                                                    # no battle to play
    with_battle = JobEditor(path, battle=SAMPLE)
    assert with_battle.with_jobs().jobs and any(j["name"] == "paladin" for j in with_battle.with_jobs().jobs)
    save_tactics(tmp_path / "b.json", SAMPLE)
    with pytest.raises(CorruptSaveError):
        load_jobs(tmp_path / "b.json")
