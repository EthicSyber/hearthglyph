"""Fighting stages: layers, files, the built-in ones, the stage editor and fighting on them."""
from __future__ import annotations

import pytest

from hearthglyph.bench.stageedit import StageEditor
from hearthglyph.engine.stage import KINDS, PROPS, STAGES, Layer, Stage, stage
from hearthglyph.engine.versus import VersusScene
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App, Key
from hearthglyph.term.pixels import PixelCanvas


def test_stages_and_layers_as_data(tmp_path):
    for key, st in STAGES.items():
        again = Stage.from_data(st.to_data())
        assert again.to_data() == st.to_data(), key
        c = PixelCanvas(100, 40, mode="quadrant")
        st.draw(c, 30, 0.5, 36, t=1.0)
        assert len(set(c.px)) > 6, key                     # something was drawn
    path = tmp_path / "s.json"
    STAGES["harbour"].save(path)
    assert stage(path).name == "Night Harbour" and stage("peak").name == "Snow Peak"
    assert stage(None).name == "Dusk Road"
    assert Layer("hills").to_data() == {"kind": "hills", "depth": 0.5, "color": "#2a1428"}
    with pytest.raises(HearthValueError):
        stage("nowhere")
    with pytest.raises(HearthValueError):
        Layer("cloud")
    with pytest.raises(HearthValueError):
        Layer("prop", prop="dragon")
    with pytest.raises(CorruptSaveError):
        Stage.from_data({"pattern": "lava"})
    for rows, palette in PROPS.values():                 # every prop: even rows, every letter coloured
        assert len({len(r) for r in rows}) == 1 and set("".join(rows)) - {"."} <= set(palette)


def test_parallax():
    """A deeper layer moves more as the view scrolls."""
    def drawn(layer, ox):
        c = PixelCanvas(60, 30, mode="quadrant")
        Stage(sky=("#000000",), layers=[layer], pattern="none").draw(c, ox, 1.0, 26)
        return [i % 60 for i, p in enumerate(c.px) if p == "#ffffff"]
    near = Layer("prop", 1.0, prop="lantern", x=40, y=4, size=20)
    far = Layer("prop", 0.25, prop="lantern", x=40, y=4, size=20)
    palette = PROPS["lantern"][1]
    palette_y = palette["y"]
    PROPS["lantern"][1]["y"] = "#ffffff"
    try:
        n0, n1 = min(drawn(near, 0)), min(drawn(near, 20))
        f0, f1 = min(drawn(far, 0)), min(drawn(far, 20))
    finally:
        PROPS["lantern"][1]["y"] = palette_y
    assert n0 - n1 == 20 and f0 - f1 == 5


def test_the_stage_editor(tmp_path):
    ed = StageEditor("shrine", mode="quadrant")
    app = App(ed, headless=(110, 32))
    app.step(dt=0)
    assert ed.path is None and ed.stage.name == "Lantern Shrine"
    keys = lambda *ks: [(app.feed(Key(k)), app.step(dt=0)) for k in ks]
    keys("down", "down", "tab")                             # the hills' settings
    assert ed.layer.kind == "hills"
    keys("right")
    assert ed.stage.layers[1].depth == 0.25 and ed.dirty
    keys("down", "right")                                   # its colour turns
    assert ed.stage.layers[1].color != STAGES["shrine"].layers[1].color
    keys("tab", "down", "down")
    n = len(ed.stage.layers)
    ed.add("sun")
    assert len(ed.stage.layers) == n + 1 and ed.layer.kind == "sun" and ed.pane == 1
    keys("[")
    assert ed.stage.layers[ed.item - 1].kind == "sun" and ed.stage.layers[ed.item].kind == "prop"
    keys("x")
    assert len(ed.stage.layers) == n
    ed.item, ed.pane = 0, 1
    ed.row = ed.names().index("pattern")
    keys("right")
    assert ed.stage.pattern == "grass"
    ed.row = ed.names().index("width")
    for _ in range(20):
        keys("left")
    assert ed.stage.width == 120                            # and no narrower: refused
    keys(".", ".")
    assert ed.ox == 0                                       # nothing to scroll at 120 wide (the view is wider)
    for _ in range(30):
        keys("ctrl+z")
    assert ed.stage.to_data() == STAGES["shrine"].to_data()
    path = tmp_path / "mine.json"
    ed.path = path
    keys("ctrl+s")
    assert Stage.load(path).name == "Lantern Shrine" and not ed.dirty
    keys("f5")
    assert isinstance(app.scene, VersusScene) and app.scene.stage.name == "Lantern Shrine"
    keys("escape", "q")
    assert app.scene is ed
    assert set(KINDS) == {c.label.split()[-1].lower() for c in ed.commands() if c.group == "Add"}


def test_versus_on_a_stage_from_the_command_line(tmp_path):
    from hearthglyph.__main__ import _scene, build_parser
    scene, _ = _scene("versus", build_parser().parse_args(["versus", "--stage", "harbour"]))
    assert scene.stage.name == "Night Harbour" and scene.match.width == 320
    path = tmp_path / "wide.json"
    wide = STAGES["peak"].copy()
    wide.width = 480
    wide.save(path)
    scene, _ = _scene("versus", build_parser().parse_args(["versus", "--stage", str(path)]))
    assert scene.match.width == 480
    scene, _ = _scene("stageedit", build_parser().parse_args(["stageedit", str(path)]))
    assert isinstance(scene, StageEditor) and scene.path == path and scene.stage.width == 480
