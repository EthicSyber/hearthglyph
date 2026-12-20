# Reference

This page explains how hearthglyph works and why it's built that way. For a list of every
class and function, see the [API](API.md). For step-by-step guides, see the
[tutorials](tutorials/README.md).

- [The big picture](#the-big-picture)
- [Rendering](#rendering)
- [Text width](#text-width)
- [Colour and style](#colour-and-style)
- [Markup](#markup)
- [Input](#input)
- [Apps and scenes](#apps-and-scenes)
- [Layout](#layout)
- [Widgets and focus](#widgets-and-focus)
- [Inline tools](#inline-tools)
- [Errors](#errors)
- [Cards](#cards)
- [Realm](#realm)
- [Terminal compatibility](#terminal-compatibility)
- [Environment variables](#environment-variables)
- [Conventions](#conventions)
- [Glossary](#glossary)

## The big picture

hearthglyph is in four layers. Each depends only on the ones below it:

| Package | What it is |
|---|---|
| `hearthglyph.errors` | the exception family and its helpers; depends on nothing |
| `hearthglyph.term` | the terminal toolkit: terminal I/O, rendering, input, apps, widgets, inline tools |
| `hearthglyph.cards` | card-game rules objects, a builder, a trick-taking engine and a generic card table |
| `hearthglyph.realm` | tile maps, dungeon generation, field of view, pathfinding and an active-time battle system |

`hearthglyph.games` holds the launcher and demo programs. Nothing else imports it.

The only thing hearthglyph needs is the Python standard library (`termios`, `select`, `signal`,
`unicodedata`, and `ctypes` on Windows). The escape sequences every modern terminal understands are
written out directly, and capabilities are detected from the environment.

## Rendering

Drawing never writes to the terminal directly. You draw into a **Buffer**: a grid of cells, each
holding one grapheme and a `Style`. A **Surface** is a clipped, offset view of part of a buffer,
and every drawing call goes through one. `Surface.sub(...)` makes a smaller surface inside it.

The **Screen** keeps two buffers: what's on the terminal now, and the frame you just drew. At the
end of each frame it compares them and writes only the differences:

- runs of changed cells are grouped, so the cursor moves as little as possible
- style changes are sent as the smallest SGR change from the previous cell's style
- the whole update is wrapped in *synchronized output* (`CSI ? 2026 h/l`) where supported, so the
  terminal shows it all at once and nothing flickers
- a resize or `Screen.invalidate()` forces a full repaint

This makes redrawing everything on every frame cheap. Scenes don't need to track what changed.

## Text width

Terminals lay text out in cells, and not every character is one cell wide. `display_width()`
handles:

- **wide** East Asian characters and most emoji: 2 cells
- **combining** marks, zero-width joiners and variation selectors: 0 cells, attached to the previous character
- **grapheme clusters**: 👨‍👩‍👧 or 🇳🇿 is one unit, never split
- **VS16** (U+FE0F) makes a text-style symbol display as emoji: 2 cells
- control characters: 0 cells

Inside a buffer, a wide character takes its cell plus a *continuation* cell. Writing over either
half clears both, so a half-overwritten emoji never leaves garbage behind. `truncate()` and
`wrap()` work in cells, so they never split a character or a cluster.

## Colour and style

A `Style` combines a foreground, a background and attributes (bold, dim, italic, underline,
blink, reverse, strike). `Style.parse` reads the usual text form:

```
"bold #ff8c42 on rgb(29,24,21)"     "underline color214"     "dim italic bright_cyan"
```

Colours can be named colours (`red`, `bright_blue`, and a few extras such as `ember`), `#rrggbb`,
`#rgb`, `rgb(r,g,b)` or a palette index (`color0`–`color255`). Theme roles like `accent` and
`muted` aren't colour names: get them as styles with `current_theme().accent`.

You can always use full 24-bit colour. When the terminal supports less, the colour is converted
as it's written out:

| Depth | Used when | Conversion |
|---|---|---|
| truecolor | `COLORTERM=truecolor`, kitty, iTerm2, WezTerm, VS Code, Ghostty… | none |
| 256 | `TERM` contains `256`, Apple Terminal | nearest of the 6×6×6 cube and grey ramp |
| 16 | anything else | nearest basic colour |
| none | `NO_COLOR`, not a TTY, `TERM=dumb` | attributes only (bold, reverse…) |

**Themes** are sets of styles for named roles (`accent`, `panel`, `border`, `muted`, `good`, `bad`…). Three are
built in: `ember` (the default), `frost`, `mono`, `cyber` (neon on near-black) and `brass`
(polished brass on dark wood). `App(theme="frost")` or `set_theme()` switches
theme, and `Theme(...)` defines your own. A scene can keep a look of its own whatever the theme:
set its `theme` (a name or a `Theme`), and it draws in that one, as do dialogs and toasts over it
that have none of their own. The realm's screens keep to `ember` this way.

## Markup

Anything that takes text can usually take **markup** as well:

```
"[bold]bold[/] [red on white]warning[/] [#ff8c42]hex[/] [link=https://example.com]link[/link]"
```

- `[style]` opens a style; it can be anything `Style.parse` accepts.
- `[/]` closes the most recent style; `[/bold]` closes a named one.
- `[[` is a literal `[`. `escape_markup(text)` escapes user text before you put it inside markup.
- Malformed markup is shown as written, never raised. Markup often holds user text, so a stray
  `[` shouldn't crash a program.

## Input

`Terminal` puts the TTY in raw mode and an `InputParser` turns the bytes into events:

| Event | Fields | Comes from |
|---|---|---|
| `Key` | `name`, `text`, `mods` | keys, including ctrl/alt/shift combinations |
| `Mouse` | `x`, `y`, `button`, `action`, `mods` | SGR mouse reports (`CSI < … M/m`) |
| `Paste` | `text` | bracketed paste, so pasted text never runs as key presses |
| `Focus` | `gained` | terminal focus reporting |
| `KeyRelease` | `name`, `mods` | a key let go (kitty keyboard protocol and Windows, when asked for) |
| `KeyboardMode` | `flags` | the terminal's answer when key releases are asked for |
| `Resize` | `width`, `height` | `SIGWINCH` (via a self-pipe) |

**Keys compare equal to their spec string:** `ev == "ctrl+s"`, `ev in ("q", "escape")`. Specs
are lower-case modifiers in the order `ctrl+alt+shift+`, then the key name. A shifted letter is
just the capital (`"A"`, not `"shift+a"`). An invalid spec raises `KeySpecError`.

Understood: CSI and SS3 arrows and function keys, xterm modifier parameters (`CSI 1;5C`), the
kitty keyboard protocol (`CSI … u`), alt as an ESC prefix, and ctrl letters. A lone escape is
told apart from the start of a sequence by a short timeout (`escdelay`, 30 ms).

**Held keys.** Terminals send a key when it's pressed and as it repeats; most never say when it's
let go. A scene with `key_releases = True` (every `GameScene`) asks for more: terminals that speak
the kitty keyboard protocol (kitty, Ghostty, WezTerm, Alacritty, iTerm2, foot) then mark repeats
(`Key.repeat`) and send a `KeyRelease` when a key goes up, and on Windows the console's key-up
records are used. Releases go only to scenes that asked; other scenes see presses and repeats as
before. `app.held` (`HeldKeys`) keeps track of what's down either way: exactly where releases
arrive, and elsewhere by timing out a key once its repeats stop (half a second after a press,
0.15 s after a repeat, 0.75 s for a key silenced by another key pressed after it). See [the game engine](ENGINE.md#held-keys).

**Mouse** coordinates are 0-based cells. `action` is `press`, `release`, `drag`, `move`,
`scroll_up` or `scroll_down`. The `mouse=` setting chooses what's reported: `"drag"` (also
`True`, the default: clicks, the wheel, and moves while a button is held), `"click"` (no drags),
`"all"` (every move, for hover) or `False`. A scene with `mouse_moves = True` switches a
`"drag"` session to every move while it runs, for tooltips and hover.

**Suspend and resume:** ctrl+Z restores the terminal before stopping, and `fg` puts the app back
and redraws. The terminal is restored on normal exit, on exceptions and through `atexit`.

## Apps and scenes

An `App` runs a **stack of scenes**. The top scene gets input. Scenes are drawn from the topmost
*opaque* scene upwards, so a dialog (`opaque = False`) draws over the scene beneath it.
A scene's `post` list of passes (`hearthglyph.term.post`: a vignette, scanlines, a day/night tint)
runs over the frame right after that scene is drawn, so a dialog above it isn't touched;
`app.post` runs over the whole frame, toasts and all.

Each loop iteration:

1. wait for input until the next tick is due
2. send each event to the top scene's `handle` (`ctrl+c` always quits; with `debug=True`, F12 toggles the debug overlay)
3. call `update(dt)` on the top scene at a fixed rate (`fps`, default 30)
4. if anything changed, or the scene is `animated`: draw and flush

| Scene hook | When |
|---|---|
| `on_enter()` | pushed onto the stack (`self.app` is already set) |
| `on_exit()` | popped off |
| `on_resume()` | the scene above it was popped |
| `handle(ev) -> bool` | an event arrived; return `True` if used |
| `update(dt)` | every tick |
| `draw(s)` | a frame is needed |

Stack operations: `app.push(scene)`, `app.pop()`, `app.replace(scene)` and `app.quit()`.
`push` and `replace` take `transition="fade"` (or `dissolve`, `wipe`, `slide_left`…) to animate
the change; input waits until it's done.

**Motion** lives in `hearthglyph.term.anim`. Everything there is a function of time you pass in,
usually `dt` from `update`, so it never reads the clock and runs identically headless:

| Piece | Does |
|---|---|
| `EASINGS`, `ease()` | named easing curves, 0..1 → 0..1 |
| `Tween` | numbers, colours or tuples from A to B, with delay, repeat and yoyo |
| `Timeline` | tweens in sequence or together, waits, callbacks, repeats |
| `Animator` | animates attributes or dict keys; a new animation on the same one replaces it |
| `Frames` | sprite frames at a rate: loop, ping-pong or once |
| `Gradient`, `lerp_color`, `pulse` | colour blending |
| `typewriter`, `scramble`, `draw_gradient`, `draw_wave` | text effects |
| `Particles` | an emitter with colour and glyph over each particle's life |

Text drawn without a background keeps the background already in the cell, so labels on a
filled panel don't punch holes in it.

**Saving** lives in `hearthglyph.term.store` and `hearthglyph.term.history`:

| Piece | Does |
|---|---|
| `data_dir`, `config_dir` | the per-user folder for an app on macOS, Linux and Windows (`HEARTHGLYPH_DATA_DIR` overrides) |
| `atomic_write` | replace a file in one step, optionally keeping a `.bak` |
| `Store` | named JSON saves: atomic, checksummed, versioned with migrations, falling back to backups |
| `Settings` | preferences with defaults, saved as they change, tolerant of hand-edited files |
| `History` | undo/redo with groups, a limit and `dirty` tracking |

Problems on disk raise `StorageError`, or one of its two refinements: `CorruptSaveError` and
`SaveVersionError`.

**Headless mode** (`App(scene, headless=(w, h))`) runs everything except the terminal. Feed it
events with `feed()`, run it with `step()`, and read the screen with `snapshot()` or
`screenshot()`. See [tutorial 10](tutorials/10-testing.md).

**Error policy:** `on_error` is `"raise"` (the default), `"dialog"` or `"log"`; see [Errors](#errors).

## Layout

`Rect(x, y, width, height)` is an immutable rectangle. `split_rows(*sizes, gap=0)` and
`split_cols(...)` divide one. A size can be:

| Size | Meaning |
|---|---|
| `int` | that many cells |
| `float` 0–1 | that fraction of the total |
| `None`, `"*"` | an equal share of what's left |
| `"3*"` | three shares of what's left |

Fixed and fractional sizes are given out first and the stars share the rest. If the fixed sizes
don't fit, they shrink in proportion. Negative sizes, bad strings and fractions above 1 raise
`LayoutError`. Other helpers: `inset(n)`, `centered(w, h)`, `contains(x, y)`.

`panel(s, rect, title, focus=False, border="rounded", glass=None)` draws a framed box and returns
the surface inside it. With `glass=0.8`, the panel's colour is laid over what's already drawn
instead of a solid fill, so a map shows faintly through a talk box and its text stays readable. `BORDERS` lists the styles: `rounded`, `light`, `heavy`, `double`, `thick`,
`ascii` and `none`.

## Widgets and focus

A widget is a plain object with state. It has `draw(s)` and `handle(ev) -> bool`, and you call
both from your scene. Nothing is registered globally. Common attributes:

| Attribute | Meaning |
|---|---|
| `can_focus` | whether it takes keyboard focus |
| `focused` | set by its `FocusGroup` |
| `disabled` | skipped by focus; drawn dimmed |
| `rect` | where it was last drawn, used for mouse hit-testing |

A **FocusGroup** owns focus for a set of widgets:

- `tab` and `shift+tab` move focus, skipping disabled widgets
- a mouse press focuses the widget under the pointer
- keys go to the focused widget first; if it doesn't use one, other widgets get the chance (so
  global shortcuts such as `ctrl+pagedown` on `Tabs` work from anywhere)
- mouse events go to whatever is under the pointer

Containers (`Form`, `Tabs`, `SplitPane`, `ScrollView`) manage their children the same way.
Overlays (an open `Select`) are drawn last with `draw_overlay(s)` or `Form.draw_overlays(s)`.

The full list is in the [capabilities page](CAPABILITIES.md#widgets) and the [API](API.md#widgets-basics).

## Inline tools

`hearthglyph.term.tools` is for ordinary scripts that print as they go. They use a **Live**
region: the tool draws a few lines, then later moves the cursor back up and redraws them in place.
Nothing switches to the alternate screen, so everything stays in the scrollback afterwards.

Raw mode is only switched on while a question is being asked. Spinners animate on a daemon
thread. With no TTY (piped, redirected, CI) every tool falls back to plain text, and questions
use `input()`.

## Errors

### The design

1. **Single inheritance.** Every class has exactly one parent, and the family has one root:
   `HearthglyphException`. Each standard error kind has a counterpart (`HearthValueError`,
   `HearthKeyError`, `HearthOSError`…), and more specific errors refine those. The test suite
   checks this for every subclass.
2. **No standard bases.** None of these classes inherit from `ValueError`, `KeyError` and so on.
   That makes `except HearthglyphException` catch exactly hearthglyph's errors, and
   `except ValueError` never catches them by surprise. When standard errors from your code or the
   standard library pass through hearthglyph, they're **translated** into the counterpart class,
   and the original is kept as `cause`.
3. **Composition rather than mixins.** Extra information is carried, not inherited:
   `message`, `hint`, `context`, `field`, `cause`, `root_cause`, `describe()`.
4. **Composite groups.** `HearthErrorGroup` holds other errors, including other groups. It
   supports `len()` (the number of leaves), iteration, `leaves()`, `by_field()`, `subgroup(cls)`,
   `add()` and `raise_if_any()`.

```
HearthglyphException
├── HearthValueError
│   ├── ColorError, StyleError, KeySpecError, LayoutError
│   └── ValidationError
├── HearthTypeError
├── HearthAttributeError
├── HearthLookupError
│   ├── HearthKeyError ── RegistryError
│   └── HearthIndexError
├── HearthRuntimeError
│   ├── StateError ── IllegalActionError
│   ├── CancelledError
│   ├── RenderError
│   └── SceneError
├── HearthNotImplementedError
├── HearthOSError ── TerminalError ── NotATerminalError
├── HearthTimeoutError
└── HearthErrorGroup
```

### Helpers

| Helper | Use |
|---|---|
| `translate(exc, message=None)` | standard exception → the matching hearthglyph one (`cause` set) |
| `with converting(message, **context):` | translate anything raised inside the block |
| `@converts` | the same for a whole function |
| `ErrorCollector(message)` | `with c.check(field):` blocks collect errors; raises one group at the end |
| `Registry(kind)` | a dict whose unknown keys raise `RegistryError` with "did you mean…" |

The one exception to rule 2 is `Terminal.__getattr__`: names that start with `_` raise a plain
`AttributeError`, because Python's `copy`, `pickle` and `hasattr` depend on it.

### Errors in apps

With `on_error="raise"`, an exception in a scene restores the terminal and is re-raised as a
`SceneError`. Its `cause` is the original exception and its `context` holds the scene and phase
(`handle`, `update` or `draw`). With `"dialog"` the error is shown and the app keeps running, and
a scene that fails while drawing is closed so it can't fail on every frame. With `"log"` the
error is written to `log_file`. The command line prints hearthglyph errors as a single line, and
exits with status 1.

## Cards

A **card game** is a `CardGame` rules object with no UI. It defines:

| Method | Returns |
|---|---|
| `make_players(name, opponents)` | the seats |
| `setup(state)` | deals and sets up piles |
| `actions(state)` | the legal `Action`s for the player to act |
| `apply(state, action)` | performs one; `play()` does the same but checks legality |
| `view(state, viewer)` | a `TableView`: zones of cards, status lines and the log, as one player sees them |
| `ai(state, actions)` | a computer player's choice |
| `rulebook` | the rules, shown with `?` and in [GAMES.md](GAMES.md) |

The **TableScene** draws any game from its view alone. It chooses the card size (small 7×5,
medium 9×7, large 11×9) that fits the terminal, and `+`/`-` override that. Hidden cards stay
hidden: other players' hands are only drawn face down, because the view never contains their
faces.

`GameBuilder` builds games from piles, moves and effects. `TrickGame` is a trick-taking engine
with hooks. Both are covered in tutorials [7](tutorials/07-card-game.md) and
[8](tutorials/08-trick-taking.md).

## Realm

| Piece | What it is |
|---|---|
| `TileMap` | a grid of tile keys; `walkable`, `transparent`, `fov`, `line_of_sight`, `path` (A*), `flood`, `explore` |
| `tile()` / `TILES` | tile definitions: glyph, colours, tags (`locked`, `hazard`, `stairs`…) |
| `bsp_dungeon`, `cave` | generators; every walkable cell is reachable |
| `Area`, `World` | maps with entities; overworld screens; links between areas |
| `Entity` + brains | `Chase`, `Wander`, `Guard`: each decides one step at a time; a chaser that loses you goes to where it last saw you |
| `npc`, `elite` | people (who can give quests) and named foes that lead a fixed group into battle |
| `Quest`, `QuestLog`, `QUESTS` | goals (`defeat` N of a monster, `slay` a named foe, `find` an item), rewards, progress |
| `mapart.render` | the pixel-art map: procedural tiles, tall objects and sprites drawn back to front onto a `PixelCanvas` |
| `SPRITES`, `sprite` | pixel art for heroes, monsters and portraits, drawn two pixels per cell; sprites can have their own palette and a large version |
| `scripts/import_sprites.py` | turns a sprite sheet image into sprites (needs Pillow, NumPy and SciPy; hearthglyph itself doesn't) |
| `Party`, `Combatant`, `JOBS`, `ITEMS`, `ABILITIES` | the party, jobs, items and abilities; an affinity for `"physical"` resists weapons |
| `Battle` | a battle engine without a UI: commands go in, `BattleEvent`s come out |
| `realm.ui` (`ExploreScene`, `BattleScene`…) | the UI used by `hearthglyph realm` |

Field of view is the toolkit's symmetric shadowcasting (`term.fov`), pathfinding is the engine's
A* (`engine.paths`), and the generators are the engine's rooms and caves (`engine.generate`). Battle
balance is tuned by running thousands of simulated fights, which you can repeat with
`tests/test_realm.py`.

## Terminal compatibility

hearthglyph is written for modern terminal emulators (macOS Terminal, iTerm2, kitty, WezTerm,
Ghostty, Alacritty, the VS Code terminal, GNOME Terminal, tmux, Windows Terminal). Requirements:

- a terminal on macOS or Linux, or a console on Windows 10 or later
- UTF-8

On Windows, hearthglyph switches the console into its escape-sequence modes, so keys, the
mouse, pastes and colours arrive and work as they do elsewhere. Windows Terminal handles all of
it; the older console window (conhost) handles keys and colours, and the mouse on recent
versions of Windows 10 and 11. If keys come through wrong, set `HEARTHGLYPH_WINDOWS_INPUT=legacy`
to read the console's key and mouse records instead. Ctrl+Z suspend is a POSIX feature and does
nothing on Windows.

The **Inspector** tab of `hearthglyph showcase` shows exactly what your terminal sends, and the
**Colour** tab shows how colours and wide characters render.

Known differences:

- Apple Terminal has no truecolor, so colours use 256-colour mode, and pictures are dithered to it.
- Pictures show at their own sharpness in kitty, Ghostty and Konsole (kitty's protocol), iTerm2
  and WezTerm (iTerm2's) and foot and mlterm (sixel); elsewhere they're half blocks. Anything
  drawn over a picture (a dialog) shows over its half blocks, and the picture comes back after.
- Some terminals draw certain emoji wider or narrower than Unicode says. The Colour tab of the showcase shows how yours behaves.
- Under tmux, set `set -g extended-keys on` for ctrl+shift combinations and `set -as terminal-features ',*:RGB'` for truecolor.
- Key releases (for games) come from kitty, Ghostty, WezTerm, Alacritty, iTerm2 (with its
  setting that lets apps change how keys are reported), foot and Windows. Apple Terminal, the
  Linux console and tmux don't send them, so held keys are worked out from repeats: a tap counts
  as held for half a second, and a key silenced by another (running, then jumping) is latched
  for 0.75 s after the last key event.

## Environment variables

| Variable | Effect |
|---|---|
| `NO_COLOR` | no colours (attributes still apply) |
| `HEARTHGLYPH_COLOR` / `FORCE_COLOR` | force a depth: `0`, `16`, `256` or `truecolor` |
| `HEARTHGLYPH_NOSYNC` | don't use synchronized output |
| `HEARTHGLYPH_GRAPHICS` | real pixels for pictures: `kitty`, `iterm`, `sixel`, or `off` for half blocks only (otherwise worked out from the terminal; never inside tmux or screen unless set) |
| `HEARTHGLYPH_REDUCE_MOTION` | `1`: keep movement to a minimum (no shaking or freezing, no flickering, fades instead of slides) |
| `HEARTHGLYPH_PIXELS` | how a `PixelCanvas` chooses to draw with `pixel_mode()`: `half`, `quadrant`, `sextant`, `octant` or `braille` (otherwise worked out from the terminal) |
| `HEARTHGLYPH_CELL` | the size of a cell in pixels, like `10x20`, when the terminal doesn't report it (sixel needs it) |
| `COLUMNS`, `LINES` | the size when it can't be read from the TTY |

## Conventions

- Coordinates are `(x, y)` from the top left, in cells; sizes are `(width, height)`.
- Widget labels, log lines and titles accept markup; `escape_markup()` user text you put into them.
- Callbacks are named `on_<event>` and called with the widget's value.
- Randomness always comes from an `rng` you can pass in, so seeds reproduce games and dungeons exactly.
- Public names have docstrings, and the [API](API.md) is generated from them.

## Glossary

| Term | Meaning |
|---|---|
| **cell** | one character position on the terminal |
| **grapheme** | what a reader sees as one character, even if it's several code points |
| **SGR** | "select graphic rendition": the escape sequence that sets colours and attributes |
| **scene** | one screen of an app; apps hold a stack of them |
| **surface** | a clipped rectangle of a buffer that you draw into |
| **opaque** | a scene that hides the scenes beneath it |
| **live region** | lines an inline tool redraws in place |
| **view** | what one player can see of a card game |
| **brain** | the strategy that moves a realm entity |
