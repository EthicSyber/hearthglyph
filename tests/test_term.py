import pytest

from hearthglyph.term import (App, Buffer, InputParser, Key, Menu, MenuItem, Mouse, Paste, Rect, Scene, Style,
                              Surface, display_width, graphemes, wrap)
from hearthglyph.term.color import BASIC, EXTENDED, Color, rgb_to_256
from hearthglyph.term.markup import parse, strip
from hearthglyph.term.terminal import Terminal


def test_widths():
    assert display_width("abc") == 3
    assert display_width("漢字") == 4
    assert display_width("♥") == 1
    assert display_width("♥️") == 2          # emoji presentation counts as wide
    assert display_width("é") == 1          # combining accent
    assert display_width("👨‍👩‍👧") == 2           # ZWJ family is one glyph
    assert list(graphemes("🇯🇵x")) == ["🇯🇵", "x"]


def test_wrap():
    assert wrap("the quick brown fox", 9) == ["the quick", "brown fox"]
    assert all(display_width(line) <= 5 for line in wrap("abcdefghijkl", 5))


def test_key_parser():
    p = InputParser()
    evs = p.feed(b"q\x1b[A\x1b[1;5C\x1b[3~\x1bx\x03\x1b[Z\x1bOP")
    assert [str(e) for e in evs] == ["q", "up", "ctrl+right", "delete", "alt+x", "ctrl+c", "shift+tab", "f1"]
    assert p.feed(b"\x1b") == [] and p.pending
    assert p.flush() == [Key("escape")]


def test_split_sequence_across_reads():
    p = InputParser()
    assert p.feed(b"\x1b[") == []
    assert p.feed(b"1;2B") == [Key("down", 1)]
    assert p.feed("é".encode()[:1]) == []
    assert p.feed("é".encode()[1:]) == [Key("é", 0, "é")]


def test_mouse_and_paste():
    p = InputParser()
    m, s, paste = p.feed(b"\x1b[<0;5;3M\x1b[<65;1;1M\x1b[200~line1\r\nline2\x1b[201~")
    assert m == Mouse(4, 2, "left", "press")
    assert s.action == "scroll_down"
    assert paste == Paste("line1\nline2")


def test_key_equality():
    assert Key.parse("ctrl+c") == "ctrl+c"
    assert Key("A", 0, "A") == "A" and Key("a", 0, "a") != "A"
    assert Key("enter") in ("escape", "enter")


def test_color_downsampling():
    c = Color.parse("#ff8800")
    assert c.params(False, BASIC) in ("33", "93", "91")
    assert c.params(False, EXTENDED).startswith("38;5;")
    assert rgb_to_256(0, 0, 0) in (16, 232)
    assert Style.parse("bold red on blue").sgr(BASIC) == "\x1b[0;1;31;44m"


def test_markup():
    spans = parse("[bold]a[/] [A] [[b")
    assert spans[0][0] == "a" and spans[0][1].attrs
    assert strip("[bold red]x[/] [A] [[y") == "x [A] [y"


def test_buffer_wide_repair():
    b = Buffer(6, 1)
    b.put(0, 0, "a漢b")
    b.put(2, 0, "X")                # overwrite right half of 漢
    assert b.lines() == ["a Xb"]


def test_layout():
    a, b, c = Rect(0, 0, 100, 10).split_cols(20, None, 0.25)
    assert (a.w, b.w, c.w) == (20, 55, 25)


def test_renderer_diff_is_minimal():
    t = Terminal(size=(20, 3), depth=1 << 24, force_styling=True, stream=__import__("io").StringIO())
    from hearthglyph.term.buffer import Screen
    sc = Screen(t)
    sc.begin().text(0, 0, "hello world")
    first = sc.render()
    sc.begin().text(0, 0, "hello world")
    assert "hello" not in sc.render()          # unchanged frame writes no text
    sc.begin().text(0, 0, "hello wOrld")
    second = sc.render()
    assert "O" in second and "hello" not in second and len(second) < len(first)


def test_terminal_formatting():
    t = Terminal(force_styling=True, depth=16, stream=__import__("io").StringIO())
    assert t.bold_red("x") == "\x1b[0;1;31mx\x1b[0m"
    assert t.length(t.red("hé")) == 2
    plain = Terminal(stream=__import__("io").StringIO())
    assert plain.bold("x") == "x"              # no styling when not a tty


def test_app_headless_menu():
    picked = []

    class S(Scene):
        def __init__(self):
            self.m = Menu([MenuItem("one", 1), MenuItem("two", 2, hotkey="t")], on_select=lambda i: picked.append(i.value))

        def handle(self, ev):
            return self.m.handle(ev)

        def draw(self, s):
            self.m.draw(s)

    app = App(S(), headless=(20, 4))
    app.feed("down", "enter", "t")
    out = app.step()
    assert picked == [2, 2] and "two" in out


def test_draw_pixels_two_per_cell():
    import pytest
    from hearthglyph.errors import HearthValueError
    from hearthglyph.term import draw_pixels, pixel_size
    s = Surface(Buffer(4, 3))
    draw_pixels(s, 0, 0, ["AB", ".B", "A."], {"A": "#ff0000", "B": "#00ff00"})
    assert pixel_size(["AB", ".B", "A."]) == (2, 2)
    assert s.buffer.get(0, 0)[0] == "▀"          # opaque top pixel, transparent bottom
    assert s.buffer.get(1, 0)[0] == "▀"          # both opaque
    assert s.buffer.get(0, 1)[0] == "▀"          # last row on its own
    assert s.buffer.get(1, 1)[0] == " "          # fully transparent: untouched
    draw_pixels(s, 2, 1, ["A"], {"A": "red"})    # odd pixel row -> bottom half of cell 0
    assert s.buffer.get(2, 0)[0] == "▄"
    with pytest.raises(HearthValueError):
        draw_pixels(s, 0, 0, ["Z"], {})


def test_kindle_animates_and_fits():
    from hearthglyph.games import kindle
    frames = {tuple(kindle.frame(t / 10)) for t in range(60)}
    assert len(frames) > 2                        # flicker and blink
    assert all(len(r) == kindle.WIDTH for r in kindle.frame(0))
    assert kindle.palette(0) != kindle.palette(1.3)
    s = Surface(Buffer(kindle.WIDTH, (kindle.HEIGHT + 1) // 2))
    kindle.draw_kindle(s, 0, 0, 0.5)
    assert "▀" in s.buffer.text()


def test_ctrl_z_goes_to_the_program_first(monkeypatch):
    from hearthglyph.term import App, Key, Scene
    from hearthglyph.term.dialogs import Command

    class Plain(Scene):
        uses = False

        def handle(self, ev):
            return self.uses

    class Undoes(Plain):
        def commands(self):
            return [Command("Undo", print, key="ctrl+z", enabled=False)]
    for scene, uses, stops in ((Plain(), False, 1), (Plain(), True, 0), (Undoes(), False, 0)):
        scene.uses = uses
        app = App(scene, headless=(20, 5))
        stopped = []
        monkeypatch.setattr(app.term, "suspend", lambda: stopped.append(1))
        app.feed(Key("ctrl+z"))
        app.step(dt=0)
        assert len(stopped) == stops


def test_a_session_can_have_ctrl_z_as_a_key():
    import os
    termios = pytest.importorskip("termios")
    from hearthglyph.term.terminal import Terminal
    main, end = os.openpty()
    with os.fdopen(end, "r", encoding="utf-8") as inp, open(os.devnull, "w", encoding="utf-8") as out:
        t = Terminal(out, inp)
        t._set_raw(True)
        before = termios.tcgetattr(inp.fileno())
        t._set_raw(True, suspend=False)
        after = termios.tcgetattr(inp.fileno())
        assert before[6][termios.VSUSP] == b"\x1a" != after[6][termios.VSUSP]
        assert after[3] & termios.ISIG and after[6][termios.VINTR] == b"\x03"      # ctrl+c still stops it
        t.suspend()                                                  # not in a session: nothing happens
    os.close(main)
