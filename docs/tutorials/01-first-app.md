# 1. Your first app: a counter

**You'll build** a full-screen counter: `+` and `-` change a number, `r` resets it, `q` quits.
**Finished code:** [`examples/t01_counter.py`](../../examples/t01_counter.py)

![The counter](../images/t01-counter.svg)

## The two pieces: App and Scene

A hearthglyph program is an **App** running a stack of **Scenes**. A scene is one screen. It does
three things, all optional:

| Method | Called | Job |
|---|---|---|
| `handle(ev)` | for every key, mouse, paste or resize event | react; return `True` if you used it |
| `update(dt)` | every tick (30 times a second by default) | animate, run timers |
| `draw(s)` | whenever something changed | paint the screen onto surface `s` |

Start with the smallest possible scene:

```python
from hearthglyph.term import App, Scene


class Counter(Scene):
    def draw(self, s):
        s.text(0, 0, "hello")


App(Counter()).run()
```

`App.run()` switches the terminal into app mode: raw input, the alternate screen, a hidden cursor
and mouse reporting. When it ends it puts everything back, even if your code raises an exception.
Press `ctrl+c` to quit for now.

## Drawing

`s` is a **Surface**: a rectangle you can draw into, with coordinates starting at its top-left
corner. Anything drawn outside it is clipped. The basics:

```python
s.text(2, 1, "plain text", "bold #ff8c42")        # x, y, text, style
s.markup(2, 2, "[green]mixed[/] [dim]styles[/]")   # inline markup
s.aligned(3, "centred", "italic")                  # align on a row
s.fill(" ", "on #1d1815")                          # paint a background
```

Styles are strings like `"bold red on blue"`, `"#ff8c42"` or `"underline color214"`. You can use
any hex colour: on a terminal with fewer colours, hearthglyph picks the nearest one automatically.

**Panels** draw a framed box and give you the inside as a new surface:

```python
from hearthglyph.term import panel

box = panel(s, s.bounds.centered(34, 7), "Counter", focus=True)
box.aligned(1, "[bold]0[/]", markup=True)
```

`s.bounds` is the surface's own rectangle, and `.centered(w, h)` gives a centred rectangle of that
size. `focus=True` highlights the frame.

## Handling keys

Events arrive in `handle`. Keys compare equal to strings, so you can write them the way you'd say
them:

```python
from hearthglyph.term import Key


def handle(self, ev):
    if not isinstance(ev, Key):
        return False
    if ev in ("+", "=", "up"):
        self.count += 1
    elif ev in ("-", "down"):
        self.count -= 1
    elif ev in ("q", "escape"):
        self.app.quit()
    else:
        return False
    return True
```

Key names are what you'd expect: `"a"`, `"A"`, `"enter"`, `"escape"`, `"tab"`, `"shift+tab"`,
`"up"`, `"pagedown"`, `"f5"`, `"ctrl+s"`, `"alt+x"`, `"ctrl+shift+up"`.

`self.app` is set as soon as the scene is pushed, so a scene can always reach its app:
`self.app.quit()`, `self.app.toast("Saved")`, `self.app.push(OtherScene())`.

Returning `True` tells the app the event was used. After any event the screen is redrawn. Only
the cells that actually changed are sent to the terminal, so redrawing everything is cheap.

## Putting it together

```python
from hearthglyph.term import App, Key, Scene, Surface, panel


class Counter(Scene):
    def __init__(self) -> None:
        self.count = 0

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("+", "=", "up"):
            self.count += 1
        elif ev in ("-", "down"):
            self.count -= 1
        elif ev == "r":
            self.count = 0
            self.app.toast("Reset!")
        elif ev in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        box = panel(s, s.bounds.centered(34, 7), "Counter", focus=True)
        colour = "green" if self.count > 0 else ("red" if self.count < 0 else "white")
        box.aligned(1, f"[bold {colour}]{self.count}[/]", markup=True)
        box.aligned(3, "[dim]+/- change · r reset · q quit[/]", markup=True)


App(Counter(), title="Counter").run()
```

`self.app.toast()` shows a short notification in the corner for a couple of seconds.

## Things to try

- Add `animated = True` to the class and an `update(self, dt)` that counts up by itself.
- Change the look everywhere with `App(..., theme="frost")`.
- Make the count follow the mouse wheel: handle `Mouse` events whose `action` is `"scroll_up"` or `"scroll_down"`.

**Next:** [Layout and widgets](02-layout-and-widgets.md).
