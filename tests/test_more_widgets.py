"""UI 2.0 step 5: the smaller widgets (hearthglyph.term.widgets.extras) and the notepad's sampler."""
import pytest

from hearthglyph.errors import HearthIndexError, HearthValueError
from hearthglyph.term import App
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.keys import Key, Mouse
from hearthglyph.term.widgets import FocusGroup
from hearthglyph.term.widgets.extras import Accordion, Breadcrumbs, ComboBox, Fold, MultiSelect, NumberBox, ToggleGroup


def drawn(w, width=40, height=8):
    buf = Buffer(width, height)
    w.draw(Surface(buf))
    return buf, ["".join(buf.chars[y * width:(y + 1) * width]).rstrip() for y in range(height)]


def keys(w, *names):
    w.focused = True
    for n in names:
        w.handle(Key.parse(n))


def test_accordions():
    changed = []
    a = Accordion([Fold("One", "first\nsecond"), ("Two", "third"), Fold("Three", "x", open=True)],
                  on_change=lambda i, on: changed.append((i, on)))
    _, rows = drawn(a)
    assert rows[:4] == ["▸ One", "▸ Two", "▾ Three", "  x"]
    keys(a, "enter")
    _, rows = drawn(a)
    assert rows[:3] == ["▾ One", "  first", "  second"] and changed == [(0, True)]
    keys(a, "down", "down", "left")
    assert not a.folds[2].open
    one = Accordion([("A", "a"), ("B", "b")], single=True)
    one.toggle(0)
    one.toggle(1)
    assert [f.open for f in one.folds] == [False, True]
    buf, _ = drawn(one)
    one.handle(Mouse(0, 0, "left", "press"))
    assert [f.open for f in one.folds] == [True, False]
    with pytest.raises(HearthValueError):
        Accordion([])
    with pytest.raises(HearthIndexError):
        one.toggle(5)


def test_breadcrumbs():
    picked = []
    b = Breadcrumbs(["Home", ("Docs", "/docs"), "API"], on_pick=lambda i, v: picked.append(v))
    _, rows = drawn(b)
    assert rows[0] == "Home › Docs › API" and b.value == "API"
    b.handle(Mouse(8, 0, "left", "press"))                      # on Docs
    assert picked == ["/docs"] and [p[0] for p in b.parts] == ["Home", "Docs"]
    b.push("Guide")
    keys(b, "backspace")
    assert b.value == "/docs"
    long = Breadcrumbs(["Somewhere", "rather", "far", "down", "the", "road"])
    _, rows = drawn(long, width=20)
    assert rows[0].startswith("…") and rows[0].endswith("road") and len(rows[0]) <= 20
    keys(long, "left", "left", "enter")
    assert long.value == "down"
    with pytest.raises(HearthIndexError):
        long.pick(9)


def test_number_boxes():
    seen = []
    n = NumberBox(2.5, low=0, high=5, step=0.5, decimals=1, unit="cm", on_change=seen.append)
    _, rows = drawn(n, width=20)
    assert rows[0].startswith("[−]") and rows[0].endswith("2.5 cm [+]")
    keys(n, "up", "up", "pgup")
    assert n.value == 5.0 and seen == [3.0, 3.5, 5.0]               # kept within high
    keys(n, "home")
    assert n.value == 0
    keys(n, "1", ".", "2", "5", "enter")
    assert n.value == 1.2                                           # rounded to one place
    keys(n, "4", "escape")
    assert n.value == 1.2 and n.typing is None
    drawn(n, width=20)
    n.handle(Mouse(18, 0, "left", "press"))                         # the + button
    n.handle(Mouse(5, 0, "none", "scroll_down"))
    assert n.value == 1.2
    whole = NumberBox(7)
    keys(whole, "+", "+", "-")
    assert whole.value == 8 and isinstance(whole.value, int)
    with pytest.raises(HearthValueError):
        NumberBox(step=0)
    with pytest.raises(HearthValueError):
        NumberBox(low=5, high=1)


def test_combo_boxes_suggest_as_you_type():
    picks = []
    c = ComboBox(["Hearthstead", "Ash Peak", "Riverside", "North Bridge"], free=False, on_pick=picks.append)
    c.focused = True
    buf = Buffer(40, 10)
    s = Surface(buf)
    c.draw(s.sub(2, 1, 20, 1))
    for ch in "ri":
        c.handle(Key.parse(ch))
    assert c.open and [m[0] for m in c.matches][:2] == ["Riverside", "North Bridge"]
    c.draw_overlay(s)
    assert "Riverside" in "".join(buf.chars[2 * 40:3 * 40])        # just under the box
    c.handle(Key.parse("down"))
    c.handle(Key.parse("enter"))
    assert c.value == "North Bridge" and picks == ["North Bridge"] and not c.open
    for _ in range(12):
        c.handle(Key.parse("backspace"))
    for ch in "zz":
        c.handle(Key.parse(ch))
    c.leave()
    assert c.value == "North Bridge"                                # only the options: back to the good one
    free = ComboBox(["a", "b"])
    free.focused = True
    free.handle(Key.parse("q"))
    free.leave()
    assert free.value == "q"
    free.value = ""                                                 # nothing typed: every option
    free.draw(s.sub(2, 5, 10, 1))
    free.handle(Key.parse("down"))
    free.draw_overlay(s)
    free.handle(Mouse(free._overlay.x + 1, free._overlay.y + 1, "left", "press"))
    assert free.value == "b"
    group = FocusGroup(free)
    group.draw_overlays(s)                                          # any widget's overlay is drawn
    with pytest.raises(HearthValueError):
        ComboBox([])


def test_multi_select_and_toggle_groups():
    m = MultiSelect(["oil", "wicks", ("glass", "G")], values=["wicks"])
    keys(m, "space", "down", "down", "space")
    assert m.value == ["oil", "wicks", "G"]
    keys(m, "a")
    assert m.value == []
    keys(m, "a")
    assert len(m.value) == 3
    _, rows = drawn(m, height=3)
    assert rows[0].startswith("[✓] oil")
    m.handle(Mouse(1, 1, "left", "press"))
    assert m.value == ["oil", "G"]
    with pytest.raises(HearthValueError):
        MultiSelect(["a"], values=["z"])
    one = ToggleGroup(["Low", "Mid", "High"], value="Mid")
    keys(one, "right", "enter")
    assert one.value == "High"
    one.press(2)
    assert one.value == "High"                                      # one is always pressed
    maybe = ToggleGroup(["On"], allow_none=True)
    assert maybe.value is None
    maybe.press(0)
    maybe.press(0)
    assert maybe.value is None
    many = ToggleGroup(["B", "I", "U"], multiple=True, value=["I"])
    keys(many, "left", "enter", "right", "right", "enter")          # from I: B pressed, then U
    assert many.value == ["B", "I", "U"]
    _, rows = drawn(many)
    assert rows[0] == " B │ I │ U"
    many.handle(Mouse(5, 0, "left", "press"))
    assert many.value == ["B", "U"]
    with pytest.raises(HearthValueError):
        ToggleGroup(["a"], value="b")


def test_the_sampler_window():
    from hearthglyph.bench.ui_ui import NotepadScene, Sampler
    sc = NotepadScene()
    app = App(sc, headless=(90, 32))
    app.step(dt=0)
    win = sc.open_sampler()
    assert sc.open_sampler() is win and isinstance(win.content, Sampler)
    app.step(dt=0)
    app.feed("tab", "right", "enter", "tab", "tab", "up")
    app.step(dt=0)
    p = win.content
    assert p.flame.value == "High" and p.wick.value == 3.0 and sc.status == "wick 3.0 cm"
    assert not sc.keymap.state("file.new")[0]                       # no note in front: nothing to clear
    app.feed("ctrl+w")
    app.step(dt=0)
    assert win not in sc.desk.windows                               # the sampler closes without asking
