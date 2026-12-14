import io

import pytest

from hearthglyph import errors as E
from hearthglyph.term import (BarChart, Button, Checkbox, Column, Field, FocusGroup, Form, ProgressBar,
                              RadioGroup, ScrollView, Select, Slider, SplitPane, Switch, Table, Tabs, TextArea,
                              TextInput, Tree, TreeNode, sparkline)
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.keys import Key, Mouse, Paste
from hearthglyph.term.widgets import number, required


def surf(w=40, h=10):
    return Surface(Buffer(w, h))


def keys(widget, *specs):
    for s in specs:
        widget.handle(Key.parse(s) if isinstance(s, str) else s)


def test_controls():
    hits = []
    b = Button("Go", lambda: hits.append(1))
    b.focused = True
    b.draw(surf())
    keys(b, "enter", "space")
    assert hits == [1, 1]
    c = Checkbox("x")
    c.focused = True
    keys(c, "space")
    assert c.value is True
    sw = Switch("y", True)
    sw.focused = True
    keys(sw, "enter")
    assert sw.value is False
    r = RadioGroup(["a", "b", "c"])
    r.focused = True
    keys(r, "down", "down", "space")
    assert r.value == "c"
    sl = Slider(0, 10, 5)
    sl.focused = True
    keys(sl, "right", "right", "shift+left", "end")
    assert sl.value == 10
    with pytest.raises(E.HearthValueError):
        Slider(5, 1)
    with pytest.raises(E.HearthValueError):
        RadioGroup([])


def test_select_dropdown():
    s = Select(["one", "two", "three"])
    s.focused = True
    s.draw(surf())
    keys(s, "enter", "down", "down", "enter")
    assert s.value == "three" and not s.open
    full = surf(40, 10)
    keys(s, "enter")
    s.draw_overlay(full)
    assert "two" in full.buffer.text()


def test_table_sort_filter_select():
    rows = [dict(n="b", v=2), dict(n="a", v=3), dict(n="c", v=1)]
    picked = []
    t = Table([Column("n"), Column("v", align="right")], rows, on_select=picked.append)
    t.sort_by("v")
    assert [r["n"] for r in t.view] == ["c", "b", "a"]
    t.sort_by("v")
    assert [r["n"] for r in t.view] == ["a", "b", "c"]
    t.filter("b")
    assert [r["n"] for r in t.view] == ["b"]
    t.filter("")
    assert t.current["n"] == "b"            # the selection survives filtering
    t.focused = True
    t.draw(surf())
    keys(t, "down", "enter")
    assert picked == [dict(n="c", v=1)]
    with pytest.raises(E.HearthKeyError):
        t.sort_by("nope")
    with pytest.raises(E.HearthKeyError):
        Table([Column("missing")], [dict(n=1)]).draw(surf())


def test_tree_lazy_and_navigation():
    root = TreeNode("root", expanded=True)
    root.add("a")
    lazy = root.add("lazy", loader=lambda n: [TreeNode("x"), TreeNode("y")])
    t = Tree(root)
    t.focused = True
    keys(t, "down", "down", "right")
    assert lazy.expanded and [c.label for c in lazy.children] == ["x", "y"]
    keys(t, "down")
    assert t.current.label == "x"
    keys(t, "left")
    assert t.current is lazy


def test_textarea_editing():
    ta = TextArea("ab")
    ta.focused = True
    keys(ta, "end", "enter")
    for ch in "cd":
        keys(ta, ch)
    ta.handle(Paste("1\n2"))
    assert ta.text == "ab\ncd1\n2"
    keys(ta, "ctrl+z")
    assert ta.text == "ab\ncd"
    keys(ta, "home", "backspace")
    assert ta.text == "abcd"
    with pytest.raises(E.HearthIndexError):
        ta.goto(9)


def test_textinput_validation_and_mask():
    ti = TextInput(mask="•", validate=lambda v: (_ for _ in ()).throw(ValueError("bad")) if v == "x" else None)
    ti.focused = True
    keys(ti, "x")
    with pytest.raises(E.ValidationError) as info:
        ti.validate()
    assert isinstance(info.value.cause, ValueError)
    s = surf()
    ti.draw(s)
    assert "•" in s.buffer.text() and "x" not in s.buffer.text()


def test_form_collects_all_errors():
    done = []
    f = Form([Field("name", "Name", TextInput(), [required]),
              Field("age", "Age", TextInput("abc"), [number(integer=True)]),
              Field("ok", "OK", Checkbox("fine"))], on_submit=done.append)
    f.raise_errors = True
    with pytest.raises(E.HearthErrorGroup) as info:
        f.submit()
    assert set(info.value.by_field()) == {"name", "age"} and not done
    f["name"].widget.value = "Ash"
    f["age"].widget.value = "30"
    assert f.submit() and done == [{"name": "Ash", "age": "30", "ok": False}]
    with pytest.raises(E.HearthValueError):
        Form([Field("a", "A", TextInput()), Field("a", "A", TextInput())])


def test_focus_group_and_tabs():
    a, b = TextInput(), Checkbox("x")
    g = FocusGroup(a, b)
    assert a.focused
    g.handle(Key.parse("tab"))
    assert b.focused and not a.focused
    tabs = Tabs(["one", "two"])
    g2 = FocusGroup(tabs, TextInput())
    g2.handle(Key.parse("tab"))
    g2.handle(Key.parse("ctrl+pagedown"))   # global shortcut even when not focused
    assert tabs.index == 1


def test_split_and_scroll():
    sp = SplitPane(ratio=0.25)
    a, b = sp.draw(surf(41, 5))
    assert a.width == 10 and b.width == 30
    sp.handle(Mouse(10, 0, "left", "press"))
    sp.handle(Mouse(20, 0, "left", "drag"))
    sp.handle(Mouse(20, 0, "left", "release"))
    assert abs(sp.ratio - 0.5) < 0.05
    sv = ScrollView()
    sv.focused = True
    s = surf(20, 5)
    sv.draw(s, 50, lambda c: [c.text(0, i, f"row{i}") for i in range(50)])
    keys(sv, "pagedown")
    sv.draw(s, 50, lambda c: [c.text(0, i, f"row{i}") for i in range(50)])
    assert "row4" in s.buffer.text()


def test_charts_and_progress():
    assert sparkline([0, 5, 10]) == "▁▄█"
    assert len(sparkline(range(100), width=10)) == 10
    BarChart({"a": 1, "b": 2}).draw(surf())
    p = ProgressBar(10)
    p.advance(5)
    assert p.fraction == 0.5 and "50.0%" in p.summary()
    with pytest.raises(E.HearthValueError):
        p.update(-1)


def test_inline_tools_render_without_tty():
    from hearthglyph.term import Terminal
    from hearthglyph.term.tools import print_panel, print_table, print_tree
    out = io.StringIO()
    t = Terminal(stream=out)
    print_table([dict(a=1, b="x")], title="T", file=out, term=t)
    root = TreeNode("r")
    root.add("c")
    print_tree(root, file=out, term=t)
    print_panel("hi", title="P", file=out, term=t)
    text = out.getvalue()
    assert "T" in text and "└─" in text and "hi" in text and "\x1b[" not in text  # plain when not a tty


def test_screenshot_export_svg_and_html():
    from hearthglyph.term import App, Scene, panel

    class S(Scene):
        def draw(self, s):
            panel(s, s.bounds, "Hi <&>", focus=True).text(0, 0, "a  b █ ▌", "bold red on #102030")

    app = App(S(), headless=(30, 5))
    app.step()
    svg = app.screenshot(title="t")
    assert svg.startswith("<svg") and svg.rstrip().endswith("</svg>")
    assert "&lt;&amp;&gt;" in svg                    # text is escaped
    assert "<path" in svg and "<rect" in svg         # box drawing and blocks become shapes
    import xml.dom.minidom
    xml.dom.minidom.parseString(svg)                 # well-formed
    html = app.screenshot("html")
    assert "<pre" in html and "Hi &lt;&amp;&gt;" in html


def test_widget_subclass_without_super_init_still_works():
    from hearthglyph.term import FocusGroup, Widget

    class Bare(Widget):
        can_focus = True

        def __init__(self):
            pass

    g = FocusGroup(Bare(), Bare())
    assert g.handle(Key("tab")) in (True, False)
    assert not g.widgets[0].disabled
