# Getting started

This guide takes about ten minutes. By the end you'll have hearthglyph installed, have seen what
it can do, and have written a full-screen app and an ordinary script that uses the inline tools.

## 1. Install

hearthglyph needs **Python 3.10 or newer** on **macOS, Linux or Windows** (10 or later), and
nothing else: it has no dependencies. On Windows, Windows Terminal gives the best results.

```sh
pip install hearthglyph
```

To work from a clone instead:

```sh
git clone https://github.com/EthicSyber/hearthglyph.git
cd hearthglyph
python -m venv .venv && source .venv/bin/activate
pip install -e .
```

Check it worked:

```sh
hearthglyph --version
```

## 2. Look around

```sh
hearthglyph
```

This opens the title screen, where Kindle, the hearthglyph mascot, flickers beside the logo. Use the arrow keys and enter (or the mouse) to try things out. **Options** there sets the colour theme and the speed for every game:

| Target | What you'll see |
|---|---|
| `hearthglyph showcase` | Every widget in a gallery, plus a live input inspector, colour and Unicode checks. **Start here on a new terminal.** |
| `hearthglyph cards` | The card table with fourteen games. Press `?` in any game for its full rules. |
| `hearthglyph realm` | *Ashen Deep*: an overworld, a dark dungeon and active-time battles. |
| `hearthglyph chase` | A small turn-based grid game, with three difficulties and a high-score board. |
| `hearthglyph climb` | Ember Climb, a platformer in three levels with a boss at the top, made only with the game engine. |
| `hearthglyph leveledit` | The platformer level editor: paint a level, play it with F5 (or from the cursor with F6), then `hearthglyph climb my-level.txt`. |

![The widget gallery](images/showcase-data.svg)

Things to try in the showcase:

- **Data tab** (`alt+2`): press `tab` to reach the table, `s` to sort, type in the filter box, and drag the divider with the mouse.
- **Controls tab** (`alt+1`): fill in the form badly and press `ctrl+s`. Every problem is reported at once.
- **Motion tab** (`alt+7`): every easing curve side by side, text effects and a particle emitter.

  ![The Motion tab](images/showcase-motion.gif)
- **Reader tab** (`alt+8`): Markdown beside highlighted code. Press `ctrl+p` and choose "Open a file" to browse.
- **ctrl+p** anywhere: the command palette. Type a few letters of what you want.
- **Inspector tab** (`alt+5`): press any key combination, click, scroll or paste, and see exactly what arrives.

`ctrl+c` always quits. On macOS and Linux, Ctrl+Z suspends (unless the program uses it itself, to
undo) and `fg` brings you back, with the terminal
restored both ways.

## 3. Your first app

Save this as `counter.py`:

```python
from hearthglyph.term import App, Key, Scene, panel


class Counter(Scene):
    def __init__(self):
        self.count = 0

    def handle(self, ev):
        if isinstance(ev, Key) and ev in ("+", "up"):
            self.count += 1
        elif isinstance(ev, Key) and ev in ("-", "down"):
            self.count -= 1
        elif isinstance(ev, Key) and ev == "q":
            self.app.quit()
        else:
            return False
        return True

    def draw(self, s):
        box = panel(s, s.bounds.centered(30, 5), "Counter", focus=True)
        box.aligned(1, f"[bold]{self.count}[/]", markup=True)


App(Counter()).run()
```

```sh
python counter.py
```

That's the whole model:

- A **Scene** handles events and draws.
- An **App** runs a stack of scenes.
- A **Surface** is somewhere to draw. `panel()` draws a framed box and gives you the inside.

The [first tutorial](tutorials/01-first-app.md) builds this out step by step.

## 4. Your first script

Not everything needs a full-screen app. The inline tools work in any script:

```python
from hearthglyph.term.tools import prompt, choose, confirm, track, print_table

name = prompt("Project name", default="ember-app")
kind = choose("Template", ["cli", "web service", "worker"])
if confirm(f"Create {name}?"):
    for step in track(range(50), label="Working"):
        pass
    print_table([dict(name=name, template=kind)], title="Done")
```

![Inline tools](images/inline-tools.svg)

When a script's output is piped or redirected, the same calls fall back to plain `input()` and
plain text, so they keep working in CI.

## 5. Test it without a terminal

Every app can run *headless*, which is how hearthglyph tests itself:

```python
from hearthglyph.term import App

app = App(Counter(), headless=(40, 10))
app.feed("+", "+", "+")
screen = app.step()
assert "3" in screen
```

`app.screenshot()` gives you the current frame as an SVG, and that's how the images in these docs
were made.

## Where next

- [Tutorials](tutorials/README.md): ten step-by-step guides, from a counter to a card game and a roguelike.
- [Cookbook](COOKBOOK.md): short answers to "how do I…?".
- [Reference](REFERENCE.md): how the pieces work and why.
- [API](API.md): every class and function.
- [Card games](GAMES.md): the full rules of every built-in game.
