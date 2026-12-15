# 10. Testing your app

**You'll write** tests for the earlier tutorials, without a terminal. These are the same
techniques hearthglyph uses on itself. See
[`tests/test_examples.py`](../../tests/test_examples.py) for the real thing.

## Headless apps

Give an `App` a size instead of a terminal:

```python
from hearthglyph.term import App

app = App(Counter(), headless=(40, 10))
```

Then drive it:

| Call | Does |
|---|---|
| `app.feed("+", "ctrl+s", "enter")` | queues events (strings are key specs) |
| `app.feed(Mouse(5, 2, "left", "press"))` | queues any event object |
| `app.step()` | processes the queue, ticks once, draws, and returns the screen as text |
| `app.step(dt=0.1, frames=30)` | runs 30 ticks of 0.1 s each (animations, AI turns) |
| `app.snapshot()` | the current screen as text |
| `app.screenshot()` | the current screen as an SVG image (`fmt="html"` for HTML) |

```python
def test_counter_counts():
    app = App(Counter(), headless=(40, 10))
    app.feed("+", "+", "+", "-")
    assert "2" in app.step()


def test_counter_quits():
    app = App(Counter(), headless=(40, 10))
    app.feed("q")
    app.step()
    assert not app.running
```

## The pytest plugin: pilot and snapshot

Installing hearthglyph also installs a pytest plugin with two fixtures, so the same tests get
shorter. `pilot` starts a scene headless and drives it:

```python
def test_counter(pilot):
    p = pilot(Counter(), size=(40, 10))
    p.press("+", "+", "+").press("-")
    assert "2" in p.screen
    p.type("hello world")            # a key per character
    p.click("Reset")                 # clicks wherever that text is
    p.wait(1.5)                      # let animations and timers run
    p.resize(60, 20)
```

Each action advances one frame, so `p.screen` (or `"text" in p`) is always current.
`p.find("Save")` gives the `(x, y)` of some text, and `p.lines` gives the screen as a list.
Apps started by `pilot` keep their saves and settings in a temporary folder.

`snapshot` compares the screen with a saved copy, kept beside your tests in
`__snapshots__/<test file>/<test name>.txt`:

```python
def test_counter_looks_right(pilot, snapshot):
    p = pilot(Counter(), size=(40, 10))
    p.press("+")
    snapshot(p)                      # the text on screen
    snapshot(p, fmt="svg")           # or an SVG, colours and all
```

The first run fails with a note on how to create the snapshot:

```sh
pytest --snapshot-update     # writes the snapshots; commit them with your code
```

After that, any change shows as a diff of the lines that differ. Rerun with `--snapshot-update`
when the change is what you wanted.

## Testing widgets directly

Widgets don't need an app at all, just a buffer to draw into:

```python
from hearthglyph.term import Table, Column
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.keys import Key


def test_table_sorts():
    t = Table([Column("n"), Column("v")], [dict(n="b", v=2), dict(n="a", v=1)])
    t.sort_by("v")
    assert [r["n"] for r in t.view] == ["a", "b"]
    s = Surface(Buffer(30, 5))
    t.draw(s)
    assert "a" in s.buffer.text()
```

## Testing errors

```python
import pytest
from hearthglyph.errors import HearthErrorGroup


def test_form_reports_everything():
    form = Signup().form
    form.raise_errors = True
    with pytest.raises(HearthErrorGroup) as info:
        form.submit()
    assert {"user", "email", "terms"} <= set(info.value.by_field())
```

To check that your app handles a crashing scene, use `on_error="dialog"` and look for the dialog
in the snapshot. With the default `on_error="raise"`, use `pytest.raises(SceneError)` and inspect
`.cause`.

## Testing card games

Games need no screen at all. Mark every player as a computer and let them play:

```python
def test_higher_always_finishes():
    for seed in range(50):
        st = higher.new_game(higher.make_players("A", 2), seed)
        for p in st.players:
            p.is_human = False
        higher.play_out(st, max_steps=10_000)
        assert st.over and st.winners
```

Seeds make deals reproducible, so a failing seed can be replayed exactly. Use `game.play()`
instead of `apply()` in tests that feed actions, because it raises `IllegalActionError` on
anything illegal.

## Testing terminal behaviour

To test something that depends on real terminal input bytes, feed them through the parser:

```python
from hearthglyph.term import InputParser

events = InputParser().feed(b"\x1b[1;5C\x1b[<0;10;5M")
assert str(events[0]) == "ctrl+right"
```

`Terminal(stream=io.StringIO(), size=(80, 24), force_styling=True)` captures exactly what would be
written to the terminal.

That's the end of the tutorials. The [cookbook](../COOKBOOK.md) has short recipes for everything
else.
