"""The FX editor (hearthglyph fxedit), and shapes and behaviours as data in ability cues."""
import json

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.fxeditor import FXDoc, FXEditor, blank, cue_fields, describe
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App
from hearthglyph.term.abilityfx import CUE_KINDS, AbilityFX, Cast, Phase
from hearthglyph.term.particles import (Attract, Gravity, ParticleSystem, Ring, behaviour_from_data,
                                        changes_from_data, preset, shape_from_data)
from hearthglyph.term.sound import SOUNDS, Player


def test_shapes_and_behaviours_as_data():
    assert isinstance(shape_from_data({"Ring": {"radius": 3, "width": 1}}), Ring)
    g = behaviour_from_data({"Gravity": {"strength": 5}})
    assert isinstance(g, Gravity) and g.ay == pytest.approx(5)
    pull = behaviour_from_data({"Attract": {"target": "caster"}}, lambda name: (1.0, 2.0) if name == "caster" else None)
    assert isinstance(pull, Attract) and pull.target() == (1.0, 2.0)
    assert behaviour_from_data({"Attract": {"target": [4, 5]}}).target == (4, 5)
    for bad in ({"Wobble": {}}, {"Gravity": 3}, {"Gravity": {}, "Drag": {}}, {"Gravity": {"pull": 3}}):
        with pytest.raises(HearthValueError):
            behaviour_from_data(bad)
    with pytest.raises(HearthValueError):
        behaviour_from_data({"Attract": {"target": "caster"}})               # nothing says where that is
    ch = changes_from_data({"life": [0.2, 0.4], "add_behaviours": [{"Drag": {"amount": 2}}]})
    e = preset("spark", **ch)
    assert e.life == (0.2, 0.4) and len(e.behaviours) == 3                     # the preset's two, and one more


def test_an_ability_cue_can_compose_an_emitter():
    fx = AbilityFX("drain", [Phase("a", 0.5, [{"particles": "magic_mote", "at": "target", "changes": {
        "shape": {"Ring": {"radius": 3}}, "behaviours": [{"Attract": {"target": "caster", "strength": 80}}],
        "rate": 60}}])])
    ps = ParticleSystem(seed=1)
    cast = Cast(fx, (5, 10), (40, 10), particles=ps)
    for _ in range(20):
        cast.update(1 / 30)
        ps.update(1 / 30)
    e = cast.emitters[0][0]
    assert isinstance(e.shape, Ring) and len(e.behaviours) == 1
    assert sum(e.vx[i] for i in range(e.n)) < 0                               # pulled back to the caster


def test_the_document_edits_checks_and_undoes(tmp_path):
    doc = FXDoc()
    rows = doc.rows()
    assert rows[0] == ("phase", 0) and ("cue", 1, 0) in rows
    doc.add_cue(0, {"shake": 0.5})
    assert doc.data["phases"][0]["cues"][-1] == {"shake": 0.5} and doc.dirty
    doc.set(("cue", 0, 2), ("shake",), 0.7)
    assert doc.item(("cue", 0, 2)) == {"shake": 0.7}
    with pytest.raises(HearthValueError):
        doc.set(("cue", 0, 0), ("particles",), "confetti")                     # not a preset: refused
    assert doc.item(("cue", 0, 0))["particles"] == "magic_mote"
    assert doc.move(("cue", 0, 2), 1) == ("cue", 1, 0)                         # over the edge, into the next
    assert doc.move(("phase", 0), 1) == ("phase", 1) and doc.data["phases"][1]["name"] == "wind-up"
    doc.undo()
    assert doc.data["phases"][0]["name"] == "wind-up"
    doc.add_phase(2, "echo")
    assert [p["name"] for p in doc.data["phases"]] == ["wind-up", "impact", "linger", "echo"]
    doc.remove(("phase", 3))
    doc.remove(("phase", 0))
    doc.remove(("phase", 0))
    with pytest.raises(HearthValueError):
        doc.remove(("phase", 0))
    doc.save(tmp_path / "x.json")
    assert AbilityFX.load(tmp_path / "x.json").to_data() == doc.data and not doc.dirty
    ns: dict = {}
    exec(FXDoc(blank()).python(), ns)
    assert ns["LOOK"].to_data() == blank().to_data()


def test_every_kind_of_cue_has_fields_and_a_description():
    from hearthglyph.bench.fxeditor import NEW_CUES
    for kind in CUE_KINDS:
        cue = NEW_CUES[kind]
        Phase("p", 0.2, [cue])                                                  # each starts valid
        assert cue_fields(cue)[-1].path == ("after",) and describe(cue)


def start(**kw):
    ed = FXEditor(player=Player(enabled=False), **kw)
    app = App(ed, headless=(110, 30))
    app.step()
    return ed, app


def test_editing_in_the_editor(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ed, app = start()
    assert "wind-up" in app.snapshot() and ed.cast is not None
    app.feed("down", "a")                                                       # add a cue to the wind-up
    app.step()
    app.feed(*"shake", "enter")
    app.step()
    assert ed.doc.item(ed.row) == {"shake": 0.3}
    app.feed("tab", "right", "right")                                           # its amount, up twice
    app.step()
    assert ed.doc.item(ed.row) == {"shake": 0.4}
    app.feed("down", "right")                                                   # starts after 0.05 s
    app.step()
    assert ed.doc.item(ed.row) == {"shake": 0.4, "after": 0.05}
    app.feed("tab", "]")                                                        # move it down
    app.step()
    app.feed("ctrl+z", "ctrl+z")
    app.step()
    assert ed.doc.item(("cue", 0, 2)) == {"shake": 0.4}
    app.feed("space")
    app.step(frames=20)
    assert ed.cast is not None and ed.particles.count >= 0
    ed.path = tmp_path / "quake.json"
    app.feed("ctrl+s")
    app.step()
    assert AbilityFX.load(tmp_path / "quake.json").to_data() == ed.doc.data
    scene, title = _scene("fxedit", build_parser().parse_args(["fxedit", str(tmp_path / "quake.json")]))
    assert isinstance(scene, FXEditor) and scene.doc.data == ed.doc.data and title == "FX editor"


def test_particles_get_behaviours_and_shapes_from_the_palette():
    ed, app = start()
    ed.select(("cue", 0, 0))
    ed.add_behaviour("Vortex")
    ed.set_shape("Ring")
    cue = ed.doc.item(("cue", 0, 0))
    assert cue["changes"]["add_behaviours"] == [{"Vortex": {"target": "target", "strength": 30}}]
    assert cue["changes"]["shape"] == {"Ring": {"radius": 3}}
    ed.play()
    for _ in range(10):
        ed.update(1 / 30)
    assert ed.cast.emitters and isinstance(ed.cast.emitters[0][0].shape, Ring)
    ed.start_from("ice", "beam")                                               # unsaved: it asks first
    assert ed.doc.data["name"] == "new ability" and "Discard" in app.step()
    ed.doc.dirty = False
    ed.start_from("ice", "beam")
    assert ed.doc.data["name"] == "ice beam" and ed.doc.dirty


def test_sounds_play_as_it_plays(tmp_path):
    heard = []
    ed = FXEditor(player=Player(command=heard.append, enabled=True, folder=tmp_path))
    App(ed, headless=(110, 30)).step()
    assert ed.sounds.played[0] == "charge" and "charge" in SOUNDS


def test_a_broken_file_says_so(tmp_path):
    (tmp_path / "bad.json").write_text(json.dumps({"name": "x"}), encoding="utf-8")
    ed, app = start(path=tmp_path / "bad.json")
    app.step(frames=2)
    assert "Couldn't open" in app.snapshot()
