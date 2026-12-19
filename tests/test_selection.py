"""Selecting text: TextArea and TextInput (mouse, double-clicks, shift+keys) and the notepad's Edit menu."""
from hearthglyph.term import App, TextArea, TextInput
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.keys import SHIFT, Key, Mouse
from hearthglyph.term.widgets.textarea import word_span

TEXT = "the lamp is lit\nembers glow low\nthe night is long"


def area(text=TEXT, size=(30, 6)):
    a = TextArea(text)
    a.focused = True
    a.draw(Surface(Buffer(*size)))
    return a


def keys(w, *names):
    for n in names:
        w.handle(Key.parse(n))


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_word_span():
    assert word_span("the lamp_2 is", 5) == (4, 10)
    assert word_span("the  lamp", 3) == (3, 5)                    # a run of spaces
    assert word_span("a,b", 1) == (1, 2)                          # a lone comma
    assert word_span("end", 9) == (0, 3) and word_span("", 0) == (0, 0)


def test_shift_keys_select_and_typing_replaces():
    a = area()
    keys(a, "shift+right", "shift+right", "shift+right")
    assert a.selection == ((0, 0), (0, 3)) and a.selected_text == "the"
    keys(a, "A")
    assert a.lines[0] == "A lamp is lit" and a.selection is None
    keys(a, "home", "shift+down", "shift+end")
    assert a.selected_text == "A lamp is lit\nembers glow low"
    keys(a, "left")                                                # lands at the start
    assert (a.row, a.col) == (0, 0) and a.selection is None
    keys(a, "ctrl+shift+right")
    assert a.selected_text == "A"
    keys(a, "escape")
    assert a.selection is None
    assert a.handle(Key.parse("escape")) is False                  # nothing left to drop
    keys(a, "ctrl+l")
    assert a.selected_text == a.text
    keys(a, "ctrl+a")                                              # still the start of the line
    assert a.selection is None and a.col == 0


def test_backspace_cut_copy_and_undo():
    a = area()
    a.select((0, 4), (1, 6))
    assert a.copy() == "lamp is lit\nembers" and a.lines[0] == "the lamp is lit"
    keys(a, "backspace")
    assert a.lines == ["the  glow low", "the night is long"] and (a.row, a.col) == (0, 4)
    keys(a, "ctrl+z")
    assert a.lines[:2] == ["the lamp is lit", "embers glow low"]
    a.select_line(1)
    assert a.cut() == "embers glow low\n" and a.lines == ["the lamp is lit", "the night is long"]
    a.select_all()
    keys(a, "delete")
    assert a.text == ""
    assert a.cut() == "" and a.copy() == ""
    ro = area()
    ro.read_only = True
    ro.select_all()
    assert ro.cut() == "" and ro.text == TEXT and ro.copy() == TEXT


def test_paste_and_enter_replace_the_selection():
    from hearthglyph.term.keys import Paste
    a = area()
    a.select_word(1, 2)
    a.handle(Paste("ashes\nand"))
    assert a.lines[1:3] == ["ashes", "and glow low"]
    a.select((2, 0), (2, 3))
    keys(a, "enter")
    assert a.lines[2:4] == ["", " glow low"]


def test_dragging_double_and_triple_clicks():
    a = area()
    clock = Clock()
    a._clock = clock
    a.handle(Mouse(4, 0, "left", "press"))
    a.handle(Mouse(10, 1, "left", "drag"))
    a.handle(Mouse(10, 1, "left", "release"))
    assert a.selected_text == "lamp is lit\nembers glo"
    clock.now += 1
    a.handle(Mouse(13, 2, "left", "press"))                       # a fresh click drops it
    a.handle(Mouse(13, 2, "left", "release"))
    assert a.selection is None and (a.row, a.col) == (2, 13)
    clock.now += 0.1
    a.handle(Mouse(13, 2, "left", "press"))                       # double: the word
    assert a.selected_text == "long"
    clock.now += 0.1
    a.handle(Mouse(13, 2, "left", "press"))                       # triple: the line
    assert a.selected_text == "the night is long"
    clock.now += 1
    a.handle(Mouse(0, 0, "left", "press"))
    a.handle(Mouse(3, 0, "left", "press", SHIFT))                  # shift+click stretches
    assert a.selected_text == "the"
    a.handle(Mouse(1, 0, "right", "press"))                        # a right-click inside keeps it
    assert a.selected_text == "the"
    a.handle(Mouse(9, 1, "right", "press"))
    assert a.selection is None


def test_dragging_past_the_edges():
    a = area("\n".join(f"line {n}" for n in range(20)), size=(20, 5))
    a.handle(Mouse(2, 2, "left", "press"))
    for _ in range(3):                                             # below the view: a line at a time
        a.handle(Mouse(30, 9, "left", "drag"))
        a.draw(Surface(Buffer(20, 5)))
    assert (a.row, a.col) == (7, 6) and a.top == 3
    for _ in range(10):                                            # and back up past the top
        a.handle(Mouse(0, -1, "left", "drag"))
        a.draw(Surface(Buffer(20, 5)))
    a.handle(Mouse(0, -1, "left", "release"))
    assert a.selection == ((0, 0), (2, 2)) and a.top == 0


def test_the_selection_is_drawn():
    a = area()
    a.select((0, 4), (1, 3))
    buf = Buffer(30, 6)
    a.draw(Surface(buf))
    from hearthglyph.term.theme import current
    picked = current().selection
    def style(x, y):
        return buf.get(x, y)[1]
    assert style(4, 0) == picked and style(3, 0) != picked
    assert style(15, 0) == picked                                  # the line break
    assert style(2, 1) == picked and style(3, 1) != picked


def test_text_input_selection():
    t = TextInput("ember glow")
    t.focused = True
    t.draw(Surface(Buffer(20, 1)))
    keys(t, "ctrl+l")
    assert t.selected_text == "ember glow"
    keys(t, "end", "home", "shift+end")
    assert t.selected_text == "ember glow"
    keys(t, "x")
    assert t.value == "x" and t.cursor == 1
    t.value, t.cursor = "ember glow", 10
    keys(t, "ctrl+shift+left")
    assert t.selected_text == "glow"
    keys(t, "backspace")
    assert t.value == "ember "
    t.value, t.cursor = "ember glow", 0
    clock = Clock()
    t._clock = clock
    t.handle(Mouse(1, 0, "left", "press"))
    t.handle(Mouse(4, 0, "left", "drag"))
    t.handle(Mouse(4, 0, "left", "release"))
    assert t.selection == (1, 4) and t.copy() == "mbe"
    clock.now += 1
    t.handle(Mouse(7, 0, "left", "press"))
    clock.now += 0.1
    t.handle(Mouse(7, 0, "left", "press"))
    assert t.selected_text == "glow"
    assert t.cut() == "glow" and t.value == "ember "
    secret = TextInput("hunter", mask="•")
    secret.select_all()
    assert secret.copy() == "" and secret.cut() == "" and secret.value == "hunter"


def test_the_notepad_cuts_and_copies_the_selection():
    from hearthglyph.bench.ui_ui import NotepadScene
    sc = NotepadScene()
    app = App(sc, headless=(90, 26))
    app.step(dt=0)
    a = sc.area
    first = a.lines[0]
    a.goto(0, 0)
    a.select_word()
    word = a.selected_text
    sc.keymap.trigger("edit.copy")
    assert app.clipboard == word and sc.status == f"copied {len(word)} characters"
    assert sc.where() == f"{len(word)} chars selected"
    app.feed("ctrl+x")
    app.step(dt=0)
    assert app.clipboard == word and a.lines[0] == first[len(word):]
    sc.keymap.trigger("edit.paste")
    assert a.lines[0] == first
    app.feed("ctrl+l", "ctrl+g")                                     # select all, then grab it
    app.step(dt=0)
    assert app.clipboard == a.text and "lines" in sc.status and app.running
    a.clear_selection()
    sc.keymap.trigger("edit.copy")                                  # nothing selected: the line
    assert app.clipboard == a.lines[a.row] and sc.status == "copied a line"


def test_a_drag_stays_with_its_window():
    from hearthglyph.bench.ui_ui import NotepadScene
    sc = NotepadScene()
    app = App(sc, headless=(90, 26))
    app.step(dt=0)
    win = sc.desk.focused
    r = sc.area._surface.rect                                       # where the note's text is
    x, y = r.x, r.y
    app.feed(Mouse(x, y, "left", "press"), Mouse(x + 6, y, "left", "drag"),
             Mouse(89, 25, "left", "drag"), Mouse(89, 25, "left", "release"))
    app.step(dt=0)
    assert sc.area.selection is not None and sc.desk.focused is win
    assert sc.desk._grab is None
