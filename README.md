![hearthglyph](docs/images/brand/banner-wide.jpg)

[![PyPI](https://img.shields.io/pypi/v/hearthglyph?color=ff8c42)](https://pypi.org/project/hearthglyph/)
[![Python](https://img.shields.io/pypi/pyversions/hearthglyph)](https://pypi.org/project/hearthglyph/)
[![CI](https://github.com/EthicSyber/hearthglyph/actions/workflows/ci.yml/badge.svg)](https://github.com/EthicSyber/hearthglyph/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-orange)](LICENSE)

**A terminal toolkit for Python, written from scratch with zero dependencies.** It gives you
flicker-free rendering, modern input, Unicode that stays aligned, widgets, forms and an app
framework, plus inline prompts and progress bars for ordinary scripts. Built on top of it are
**thirteen workbenches** (for files and logs, encoded data, suspicious links, suspicious emails,
HTTP requests, raw sockets, open ports, network health, packet captures, IP addresses, DNS and mail
set-ups, colour, and effects), a **colour library**, **pictures, motion, light, particles, ability effects and sound**, **sprite, map
and adventure editors**, a **card-game framework** with online play, an **RPG and dungeon
toolkit** for making your own adventures (branching conversations, map events, and a battle
engine with monster tactics, rows, limit moves and turn-by-turn play), and a **game engine** for
real-time games, with a platformer, a template to start your own and a level editor.

![The widget gallery](docs/images/showcase-data.svg)

> A hearth is where people gather and tell stories; a glyph is a mark that carries meaning.
> hearthglyph is about making the terminal a place you want to stay a while: every glyph
> placed deliberately, every frame warm and steady.
>
> *Kindle, a little flame in the hearth.* Kindle is the fire of hearthglyph: a fire bestowed in
> the code, to forge programs from the cinders gathered in the hearth. What a little flame Kindle
> is. Yet even a little flame can make a great fire. ([The lore of Kindle](docs/KINDLE.md))

## Install

```sh
pip install hearthglyph
```

Python 3.10 or newer, on macOS, Linux or Windows 10 and later. There are no dependencies.

![The launcher, with Kindle](docs/images/title.gif)

```sh
hearthglyph              # launcher
hearthglyph showcase     # every widget, plus a live input inspector: start here on a new terminal
hearthglyph cards        # fourteen card games
hearthglyph realm        # a short dungeon adventure with active-time battles
hearthglyph chase        # Alien Chase: a UFO drops the aliens, then it's Kindle against them
hearthglyph climb        # Ember Climb: run and jump up to Ash Peak, and put out the Cinder Warden
hearthglyph leveledit    # paint a platformer level, F5 to play it in Ember Climb
hearthglyph arena        # Ember Arena: hold the hearth with six spells against waves from the deep
hearthglyph view FILE    # any file in the right viewer: logs as columns, JSON, CSV, Markdown, hex
hearthglyph new my-app   # a starter project with a test
hearthglyph decode       # Base64, hex, XOR, gzip, JWTs, timestamps...: step by step, or worked out for you
hearthglyph url URL      # take a suspicious link apart, offline: lookalikes, disguises, warning signs
hearthglyph http         # write, send and time HTTP requests, kept in .http files
```

**New here?** [Getting started](docs/QUICKSTART.md) takes ten minutes. After that, the
[tutorials](docs/tutorials/README.md) build twenty complete programs, from a counter to a roguelike,
a health dashboard, a platformer and a spell of your own.

## A taste

A full-screen app is a stack of **scenes**. Each scene handles events and draws:

```python
from hearthglyph.term import App, Key, Scene, panel


class Counter(Scene):
    def __init__(self):
        self.count = 0

    def handle(self, ev):
        if isinstance(ev, Key) and ev in ("+", "-"):
            self.count += 1 if ev == "+" else -1
            return True
        return False

    def draw(self, s):
        panel(s, s.bounds.centered(30, 5), "Counter", focus=True).aligned(1, str(self.count))


App(Counter()).run()
```

Scripts that only need to ask a few questions or show progress don't need an app at all:

```python
from hearthglyph.term.tools import choose, confirm, print_table, prompt, track

name = prompt("Project name", default="ember-app")
kind = choose("Template", ["cli", "web service", "worker"])
if confirm(f"Create {name}?"):
    for f in track(files, label="Writing files"):
        write(f)
print_table(rows, title="Summary")
```

![Inline tools](docs/images/inline-tools.svg)

Piped or redirected, the same calls fall back to plain `input()` and plain text, so they keep
working in CI.

## What it does well

- **No flicker.** Each frame is compared with the last cell by cell, and only the changes are
  sent, inside synchronized-output markers. An unchanged frame writes nothing at all.
- **Unicode stays aligned.** Wide characters, emoji, ZWJ sequences, flags and combining marks
  are measured as grapheme clusters. Overwriting half of a wide character repairs the other half.
- **Modern input.** Pastes arrive as one event. You get SGR mouse with drag and wheel, the kitty
  keyboard protocol, focus events and every modifier combination. Keys compare to strings:
  `if ev == "ctrl+s"`.
- **The terminal always comes back.** The terminal is restored on exit, on exceptions and across
  ctrl+Z / `fg`. Resizes arrive as events.
- **Colour that adapts.** Write any `#hex` colour, and it's converted to 256 or 16 colours, or
  none, to suit the terminal. `NO_COLOR` is respected.
- **Testable.** `App(scene, headless=(80, 24))` runs any interface without a terminal: feed it
  keys, step it, and assert on the screen. `app.screenshot()` exports SVG, which is how every
  image here was made.
- **One error family.** Everything raised derives from `HearthglyphException`, through single
  inheritance. Errors carry causes, hints and context, and forms report every problem at once.

## Widgets

| Group | Widgets |
|---|---|
| Input | `TextInput` (validation, masking, history, word motions, paste), `TextArea` (multi-line editor with undo; both select with the mouse or shift+keys) |
| Controls | `Button`, `Checkbox`, `Switch`, `RadioGroup`, `Select`, `Slider`, `NumberBox`, `ComboBox` (suggests as you type), `MultiSelect`, `ToggleGroup` |
| Getting about | `Accordion` (sections that fold), `Breadcrumbs`, menu bars and right-click menus, toolbars and status bars, windows, `SortableList` and drag and drop |
| Data | `Table` (sort, filter, formatters, 100k+ rows), `Tree` (lazy loading), `JsonView`, `HexView`, `Sparkline`, `BarChart`, `gauge` |
| Logs and records | `LogViewer` (levels, follow a file, Python `logging`), `RecordView` (filters like `status >= 400`, summaries, export), `DiffView` |
| Charts | `LineChart` (braille-smooth, live), `Histogram` |
| Programs | `run_command`, `ProcessPanel` (live output, watch mode), `Jobs` (many at once) |
| Layout | `Tabs`, `SplitPane` (drag the divider), `ScrollView`, `panel`, `Rect.split_rows/split_cols` |
| Forms | `Form` and `Field` with validators; every problem reported at once |
| Feedback | `ProgressBar`, `Spinner`, `LogView`, `Pager`, `Dialog`, toasts |
| Reading | `Markdown` (headings, lists, links, tables, code), `CodeView` (highlighted, line numbers) |
| Dialogs | `CommandPalette` (fuzzy ctrl+p), `FilePicker` (open, save as, choose folder), `DatePicker`, `ask_text` |
| Editing | `GridEditor` (paint, lines, rectangles, ellipses, fill, spray, replace-all, mirror painting, pick up, drag, scroll, undo): the core of tile, level and pixel editors |
| Saving | `Store` (versioned, atomic, self-repairing), `Settings`, `History` (undo/redo) |
| Background | `app.spawn` (asyncio), `run_in_thread`, `call_later`, `every`; `listen`/`connect` for JSON messages over TCP |
| Focus | `FocusGroup`: tab between widgets, click to focus, shortcuts that work anywhere |
| Keys | `Keymap`: named actions, a `?` help where people change keys (remembered), one command palette |
| Apps | `Layouts` (remembers how an app was left), `ask_args` (a form from any argparse parser), `app.copy` (clipboard, over SSH too) |

Every widget works with the keyboard and the mouse, and draws into any surface, so layouts nest
freely.

![A form with every problem reported](docs/images/showcase-form.svg)

Press ctrl+p anywhere in the showcase for the command palette:

![The command palette finding the Reader tab, then a theme](docs/images/palette.gif)

## Motion

`hearthglyph.term.anim` makes things move: easing curves, tweens for numbers, colours and
tuples, timelines, gradients, typewriter and decoding text, particle emitters, and scene
transitions (fade, dissolve, wipe, slide). Everything runs on the `dt` your scene receives, so
it plays at the same speed at any frame rate and tests step through it exactly.

```python
self.anim.to(self.panel, "x", 40, 0.5, "out_back")        # tween any attribute
self.sparks = Particles(rate=30, angle=(240, 300), gravity=4)
self.app.push(Settings(), transition="slide_left")
```

`hearthglyph.term.motion` adds motion that feels physical: easing as CSS writes it
(`cubic_bezier`, `"ease"`, `"overshoot"`), springs that can be retargeted or knocked at any
moment, paths through points or along curves at an even speed, and sprite clips with events
on their frames. For impact there's screen shake that grows with each hit, flashes, a moment's
freeze on a heavy blow, and numbers that pop up and drift away. *Ashen Deep*'s battles use all
of it. **Reduce motion** in Options (or `HEARTHGLYPH_REDUCE_MOTION=1`) keeps things still: no
shaking, freezing or flickering, and fades instead of slides.

A `PixelCanvas` is a picture to paint into, with pixels, lines, rectangles, circles, polygons,
flood fills, sprites and images, drawn at up to eight pixels to a cell: half blocks (1×2), quadrants
(2×2), sextants (2×3), Unicode 16's octants (2×4, square pixels) or braille dots. Each cell keeps
its two most different colours. `pixel_mode()` picks the finest your terminal draws (octants in
Ghostty, kitty and WezTerm; quadrants in Apple Terminal, whose fonts show octants as boxes with
question marks), `pixel_modes()` lists the ones worth offering, and the Colour tab of
`hearthglyph showcase` shows all five.

```python
c = PixelCanvas.for_cells(40, 10, mode=pixel_mode())
c.circle(60, 20, 12, "#ffcf5a", fill=True)
c.draw(s)
```

Sprites turn and scale to any angle and size on the canvas (`blit_transformed`), keeping their
shape whatever the pixels' proportions, with a smooth mode (RotSprite's trick) for clean edges.
`hearthglyph.term.sprites` also has colour cycling, the old way to make water run and torches
flicker by stepping colours round instead of redrawing. `hearthglyph sprites` shows them.

`hearthglyph.term.fov` is field of view on any grid: symmetric shadowcasting (whoever you see can
see you, and walls show without gaps), a radius as a circle, square or diamond, cones for a
guard's torch, and line of sight. `Vision` remembers what's been seen and what it looked like,
for fog of war: in view as it is, remembered faded, the rest dark, saved with the game.

`hearthglyph.term.textfx` types dialogue out letter by letter, pausing after commas and full
stops, with effects written as markup: `"[wave]Welcome[/] to [pulse]Hearthstead[/].
[pause=0.5][shake]Something's wrong...[/]"`. Letters can wave, shake, pulse, cycle through a
rainbow or decode themselves; `[mark]` draws a highlighter stroke behind words as they're typed,
`[shine]` sweeps a glint across them and `[glow]` makes their background breathe; and
`[speed=0.5]` slows the typing. Speech in the engine's
cutscenes uses it, and `on_char` hears each letter for a typing blip.

`hearthglyph.term.weather` fills a scene with rain, a storm (lightning, and thunder for your
sound), snow, a blizzard, falling leaves or petals, rising embers, ash or fog. One kind fades
into the next, wind leans it all one way, and it hands over the post-processing passes for the
light (a storm's gloom, fog thickening). Its animated tiles ripple water across a lake rather
than blinking it all at once, and glow lava, flicker torches and fire, sway grass and run a
waterfall; an engine `Tiles` draws them as they are. `hearthglyph weather` shows every kind
over a small landscape, through the day and night.

`hearthglyph.term.cyber` has the cyber looks: digital rain (half-width katakana, hex or binary,
in green, amber, ice or violet, lighting up a message where it passes), glitches that tear rows,
split colours red and cyan and corrupt blocks, holograms with rolling interference, neon signs
and frames with a halo and a dead letter, HUD brackets and a radar sweep, a boot log and a
hacker typer. `[glitch]` does it to text, the `cyber` theme dresses the widgets in neon, and
`hearthglyph cyber` shows them all.

`hearthglyph.term.retro` draws synthwave (a striped sun, wire mountains and a grid floor
scrolling to the horizon) and the demoscene's classics, a starfield with warp streaks, a
tunnel, plasma, fire and a rotozoomer, into a pixel canvas in any mode. `hearthglyph retro`
shows them all, and `m` switches the pixel mode to compare.

`hearthglyph.term.steampunk` has brass gears that mesh (their teeth interlock and they turn
at the speeds their teeth set), steam, pressure gauges whose needles swing, tremble and redline,
pendulums, riveted panels and Victorian frames, Nixie tubes, a split-flap departures board, a
telegraph tape in Morse, gaslight and sepia passes, airships, parchment and blueprint paper,
and a `brass` theme. `hearthglyph steampunk` puts them in a workshop, a station, the sky, a
blueprint and a parlour.

`hearthglyph.term.iso` draws isometric tile maps on a pixel canvas: diamond tiles with
heights, cliffs and walls, towers with roofs, animated water, and pieces, trees and sprites
standing among them, all drawn back to front. The map turns four ways, pans and zooms, tints
the tiles a piece can reach, finds the walk there, and turns a mouse click into the tile under
it, even with a tall wall in front. `hearthglyph iso` has an island with a castle to walk
about.

`hearthglyph.term.post` runs passes over a finished frame, on the screen or a pixel canvas:
scanlines and a flicker like an old monitor, a vignette, fog that drifts (or thickens beyond a
lantern), fades to any colour, a tint for any hour of the day (`day_night(19.5)`), a palette of
a few colours with ordered dithering (the Game Boy's greens come with it), and dithered wipes
across, from the middle, in a diamond or dissolving. A scene lists its passes in `post`, and
`transition(app, scene, "iris")` (or `"dither"`, `"diamond"`) switches scenes through them.

Menu bars, dropdowns, submenus and right-click menus come from `hearthglyph.term.menubar`,
toolbars, tooltips and status bars from `hearthglyph.term.toolbar`, and windows to drag,
resize, stack, minimise, maximise, tile and cascade from `hearthglyph.term.windows`, and drag
and drop between widgets (cards between lists, text between editors, files dropped on the
terminal) from `hearthglyph.term.dragdrop`. `hearthglyph.term.chrome` makes the menu bar,
toolbar and right-click menus from a scene's command list, as the map, level, sprite and FX
editors do.
Items are actions, so the menus, the command palette and the key help show the same names,
keys, icons and ticks, and an action turned off is greyed out in all of them. Menus open
with F10, a click or Alt and a letter, toggles show pressed on the toolbar, and status bar
sections can be clicked; `hearthglyph ui` is a small notepad with all of them.

`hearthglyph.term.bigtext` writes big text in two pixel fonts (bold 5×7 and small 3×5) for
title screens, scores and announcers: gradients, outlines, shadows, a wave and a shine, on a
pixel canvas or straight onto the screen. An `Announcer` slams calls like "ROUND 1" and
"FIGHT!" onto the screen one after another. `hearthglyph bigtext` shows it all and draws
whatever you type.

`hearthglyph.term.road` draws the roads of the old arcade racers: segments with curves and
hills that ease in and out, kerbs, lane lines, trees and signs shrinking into the distance,
hills that hide what's past them, and other cars. A `RoadCar` drives on it: bends push it
outward, the grass slows it, running into scenery spins it out and back to the road's edge,
and running into another car bumps it aside. `hearthglyph.term.mode7` lays a texture flat
and flies a camera over it, the Mode 7 trick for kart tracks and overworld maps, with fog
towards the horizon and things standing on the floor. `hearthglyph road` has a race, a kart
track and a flight over an island.

`hearthglyph.engine.sector` is a first-person engine in the style of Doom and Dark Forces:
rooms of any shape (sectors) with their own floor and ceiling heights, joined by openings, so
there are steps, ledges, windows, pits and courtyards open to the sky, with textured walls,
floors and ceilings, things standing about, fog, and lights that flicker and pulse, and
looking up and down. Walking climbs steps, slides along walls and falls off ledges. A grid of
characters becomes a level too, which makes it a raycaster as well. `hearthglyph sectors` walks
round a keep and a dungeon.

`hearthglyph.term.distort` has passes that move things rather than recolour them: shockwave
rings that push outward and fade, ripples from a drop in a pond, heat haze over a fire, an
underwater sway, a swirl for portals and a lens that magnifies or pinches. They work on a pixel
canvas in any mode and on plain text, where whole characters move. `hearthglyph distort` has
them all; click to set one off.

`hearthglyph.term.light` lights a grid: coloured lights that fall off softly, flicker or pulse,
aim like spotlights or stream in as beams, are stopped by walls (shadowcasting), and shade a
pixel canvas smoothly between cells, with flames and lava left glowing.

`hearthglyph.term.fx` is a particle system in pixels (embers, sparks, fire, smoke, rain, snow,
magic, healing motes, confetti…, with gravity, drag, wind, glow and blending) and effects built
on it: lightning that forks and flickers and chains between targets, lasers that charge, fire,
sweep and spark where they hit, explosions with a shockwave, auras, trails, portals, shafts of
light and dramatic entrances. They light their surroundings and ask for screen flashes and
shakes, all calmer with reduced motion.

`hearthglyph.term.particles` is particles in cells, for games and anything else: emitters of
any shape (a point, a line, a ring, a cone, a path, the outline of a sprite), behaviours that
stack (gravity, drag, wind, pulling and pushing, swirls, turbulence, orbits, homing, bouncing off
a floor or a game's tiles), colours and glyphs that change over a particle's life, trails,
particles that set off particles where they land or die, layers and blending, all in a pool that
keeps thousands quick, and repeatable from one seed. Twenty-one come ready-made (sparks, embers,
flame, smoke, dust, debris, ash, splashes, bubbles, ice shards, frost mist, leaves, petals, snow,
rain, magic motes, runes, energy arcs, shockwaves, hit sparks and a healing glow):
`fx.add(preset("flame", at=(x, y), width=6))`, and `hearthglyph particles` shows them all.
`hearthglyph.term.abilityfx` puts them together into what an ability looks like, as data you
can save and edit: phases (wind-up, cast, travel, impact, linger) of particles, projectiles,
beams, shake, hit-stop, flashes, tints, sounds and your game's own events, played between a
caster and a target. Nine elements come ready in five kinds each, from a fire bolt to a shadow
aura (`tab` in `hearthglyph particles` casts them). `hearthglyph fxedit` is the FX editor: the
phases and their cues on a timeline, an inspector for each, behaviours and shapes to add to any
particles, the ready-made ones to start from, and a stage that plays it as you work.

`hearthglyph.term.sound` makes sound with no dependencies: a small synthesiser in pure Python
(sine, square, triangle, saw, pulse and noise; slides, jumps and vibrato; an envelope with
punch; filters; a bit-crusher) writes WAV files, and the player the computer already has plays
them (`afplay` on macOS, `paplay`, `pw-play` or `aplay` on Linux, `winsound` on Windows), several
at once, without waiting. Where there's no player, or `HEARTHGLYPH_SOUND=0`, it stays quiet.
`player.play("coin")`; an ability's sound cues play through it. The games have sound now: menus
click as you move through them, Alien Chase steps, catches and wins, the card table deals and
plays its cards, Ashen Deep's blows land with their element's sound from their side of the
screen, and Ember Climb jumps, collects, strikes and celebrates. Options has the volume. Sounds can be panned left and
right by where things are, short tunes are written as notes (`Tune("C5:0.5 E5:0.5 G5:0.5
C6:1.5")`, chords with `+`), and `play_file` plays your own recordings. `hearthglyph sounds` is
the sound maker: sliders for every setting, playing as you change them, random coins, lasers,
explosions, power-ups, hits, jumps and blips, a nudge for "a little different", and saving as
JSON.

```python
fx.add(Lightning((10, 0), (70, 58), branches=3))
fx.add(Beam((8, 30), (90, 30), color="#ff3a5a"))
fx.add(emitter("embers", x=40, y=60))
```

```python
lights = LightMap(w, h, ambient=0.05)
lights.add(Light(12, 8, radius=6, color="#ffb050", flicker=0.4), t=clock, opaque=is_wall, key=level)
lights.shade(canvas, cell=8)
```

```python
x = Spring(0, preset="snappy"); x.kick(-60)               # knocked back, and it springs home
self.shake.add(0.6); dx, dy = self.shake.offset()
player = ClipPlayer({"idle": Clip([0, 1], fps=2),
                     "attack": Clip([2, 3, 4], fps=12, loop=False, events={1: "hit"}, next="idle")})
```

![The motion playground from tutorial 11](docs/images/motion.gif)

| | |
|---|---|
| ![Flame, snow, runes and energy arcs in the particle gallery, then a fire bolt, a lightning beam, an ice burst and a shadow beam](docs/images/particles.gif) | ![Ember Lance in the FX editor, then its bolt given an arc and played again](docs/images/fxedit.gif) |

## Colour

`hearthglyph.term.chroma` is a colour library with no dependencies. It mixes and adjusts in
OKLab and OKLCH, so halfway looks halfway, lightening keeps the hue, and blue to yellow doesn't
go grey in the middle. It shades the way pixel artists do, with shadows turning cool and light
turning warm. It also checks contrast against WCAG, finds harmonies, and shows how a palette
looks to colour-blind players.

```python
from hearthglyph.term import chroma
chroma.ramp("#e04a1a", 5)        # five shades, darkest first: crimson shadow to peach light
chroma.tones("#3e9a3a")          # Tones(light=..., base='#3e9a3a', shadow=...)
chroma.mix("#2040ff", "#ffe020", 0.5, "oklch")
chroma.readable("#3a68a8")       # black or white text, whichever reads better
chroma.confusable({"danger": "#d83a2a", "safe": "#4a9a2a"})   # [('danger', 'safe')]
```

## Record and test

Record anything to an asciicast (`.cast`, no dependencies) or a GIF:

```sh
hearthglyph showcase --record demo.cast        # use it, then quit
hearthglyph play demo.cast
hearthglyph chase --record chase.gif --headless 80x24 --keys "enter wait:2 enter left up wait:1"
```

The GIFs in these docs are made that way, from real runs. Your own apps can call
`app.record("demo.gif")`, and `hearthglyph my_app.py --record demo.gif` works on any script.
GIFs need `pip install 'hearthglyph[gif]'`.

Testing gets a pytest plugin. `pilot` drives an app like a person would, and `snapshot`
compares the screen with a saved copy, showing a diff when it changes:

```python
def test_menu(pilot, snapshot):
    p = pilot(MainMenu(), size=(80, 24))
    p.press("down", "enter").type("Kindle").click("OK")
    snapshot(p)                      # pytest --snapshot-update to create or refresh it
```

## Tools

Thirteen workbenches come with it, built from the same toolkit. Each one has a screen, and a
command-line mode that prints, so it works in pipes and scripts.

```sh
hearthglyph view access.log          # any file in the right viewer; logs become filterable columns
hearthglyph view title.gif           # pictures too: PNG and GIF, zoomed, panned and animated
hearthglyph decode                   # Base64, hex, XOR, gzip, JWTs, timestamps...: step by step, or worked out
hearthglyph url "hxxps://paypa1[.]com/login"   # take a suspicious link apart, offline
hearthglyph http api.http            # write, send and time HTTP requests, kept in .http files
hearthglyph ip 192.168.10.77/26      # an address and its network: kind, hosts, subnets, your lists
hearthglyph dns example.com          # records, a domain's SPF/DMARC/DKIM, and what resolvers say
hearthglyph headers suspicious.eml   # an email's route, its SPF/DKIM/DMARC results, and its warning signs
hearthglyph sockets mail.example.com:25        # talk to a service by hand (TCP, UDP, TLS), or --listen
hearthglyph ports                    # what's listening on this computer, which program, who can reach it
hearthglyph netwatch github.com 192.168.1.1:80   # live latency, loss and traffic, with alerts
hearthglyph pcap capture.pcapng      # a packet capture: flows, protocols, sites, DNS, every packet
hearthglyph colors "#e04a1a"         # shade, match and check colours; keep and export a palette
hearthglyph fx                       # lightning, lasers, explosions, particles: try them, copy the Python
hearthglyph particles                # 21 ready-made particles in cells: fire, smoke, rain, runes…
hearthglyph sounds                   # make sound effects by ear: sliders, random, save as JSON
hearthglyph fxedit                   # build an ability's look phase by phase, and watch it play
hearthglyph weather                  # rain, storms, snow, leaves, embers and fog over animated tiles
hearthglyph cyber                    # digital rain, glitches, neon signs, a HUD, holograms, a boot log
hearthglyph retro                    # synthwave, a starfield, warp, tunnel, plasma, fire, a rotozoomer
hearthglyph steampunk                # brass gears, steam, gauges, a station board, airships, blueprints
hearthglyph iso                      # isometric tiles: an island, a castle, pieces to walk about
hearthglyph sprites                  # sprites turned and scaled, tumbling asteroids, colour cycling
hearthglyph distort                  # shockwaves, ripples, heat haze, underwater, a swirl and a lens
hearthglyph road                     # pseudo-3D: a road race, a Mode 7 kart track, a flight
hearthglyph sectors                  # first person: a keep of sectors and a grid dungeon
hearthglyph bigtext                  # big title text, an announcer, two pixel fonts
hearthglyph ui                       # a notepad: menus, a toolbar, a status bar, tooltips, windows
hearthglyph new my-tool --template tool        # a starter project with a test
hearthglyph new my-game --template platformer  # a platformer to play and change: level, hero, tests
```

| | |
|---|---|
| ![Filtering an access log to failed admin requests, then summarising a column](docs/images/view.gif) | ![Magic peeling four layers off an obfuscated PowerShell command](docs/images/decode.gif) |
| `view`: `/` filters (`status >= 400 and path ~ admin`), `i` summarises, `=` drills down | `decode`: `ctrl+g` works out the recipe; every step's output is a key away |
| ![A faked sign-in link taken apart and scored](docs/images/url.gif) | ![Sending two requests and reading the response and its timing](docs/images/http.gif) |
| `url`: lookalikes, disguises and weighted warning signs; network checks only when asked | `http`: `ctrl+r` sends the request under the cursor; curl in and out |
| ![Turning a red round the hue wheel, then its harmonies, contrast and a theme built round it](docs/images/colors.gif) | ![Lightning, a laser, an explosion, fire and a dramatic entrance in the effects playground](docs/images/fx.gif) |
| `colors`: ramps, harmonies, WCAG contrast, colour-blindness checks and a theme preview; palettes export to CSS, JSON, Python and GIMP/Aseprite | `fx`: every effect and particle preset on a little stage; change colour and size, light the stage, and `y` copies the Python |
| ![Working out 192.168.10.77/26, stepping into a /28, then the same address in disguise](docs/images/ip.gif) | ![Looking up example.com: its records, its mail set-up, what three resolvers say, and the raw answer](docs/images/dns.gif) |
| `ip`: kind, network, bits and subnets as you type; disguised forms caught; your own lists checked | `dns`: a client of its own over UDP and TCP; SPF lookups counted, DMARC, DKIM key sizes, MTA-STS |
| ![A phishing email pasted in and read: warning signs, route, checks and headers](docs/images/headers.gif) | ![Talking to a mail server by hand, then the same bytes as hex](docs/images/sockets.gif) |
| `headers`: the route hop by hop, SPF/DKIM/DMARC results and weighted warning signs, offline | `sockets`: TCP, UDP or TLS, every byte both ways; `f2` shows hex; `--listen` waits for clients |
| ![This computer's listening ports filtered to those open to every network, then a host checked](docs/images/ports.gif) | ![Five hosts watched: a slow spell, a host down and back, and the traffic on each interface](docs/images/netwatch.gif) |
| `ports`: each listening port's program and who can reach it; `c` checks a host (yours only) | `netwatch`: latency, jitter and loss by TCP connect (no admin rights), with alerts |

![A capture read: flows, one flow's packets, a TLS hello decoded, then the sites and DNS lookups](docs/images/pcap.gif)

`pcap`: tcpdump and Wireshark captures read in pure Python, or captured live on Linux and macOS.
Enter on a flow shows its packets; enter on a packet shows it decoded and as bytes.

`url` works offline unless you ask for `--network` (DNS, certificate, redirects without cookies
or scripts, domain age). It also defangs whole messages: `hearthglyph url email.txt --defang`.
`ip` prints too, and reads addresses out of logs: `hearthglyph ip 10.0.0.0/22 --subnets 24`,
`hearthglyph ip 10.0.0.0/25 10.0.0.128/25 --merge`, or `hearthglyph ip access.log --lists office.txt`.
`dns` asks over UDP and TCP with a client of its own: `hearthglyph dns example.com MX --short`,
`hearthglyph dns example.com --mail` for the mail checks, `--compare` to see if resolvers agree.
`headers` reads a pasted or saved email offline: `--own yourcompany.com` weighs lookalikes of your
domain heaviest, and `--network` also checks the sender's DMARC and DKIM keys.
`sockets` shows every byte both ways, as text or hex: `hearthglyph sockets example.com:22 --wait 2`
prints a service's banner, and `hearthglyph sockets --listen 9000` shows what a client sends.
`ports HOST` checks a host's ports by connecting to each: `hearthglyph ports 192.168.1.10 common`
(a host outside your own network needs `--mine`: only check what's yours to test).
`netwatch` times a TCP connection to each host (no admin rights needed, unlike ping):
`hearthglyph netwatch github.com --rounds 5` prints five rounds and a summary.
`pcap` reads tcpdump and Wireshark captures in pure Python (`--format csv` prints the flows), and
captures live on Linux and macOS: `sudo hearthglyph pcap --capture en0 --filter "port 53" --write dns.pcap`.
`colors` prints too: `hearthglyph colors "#e04a1a" --ramp 5 --contrast "#fff"`, or
`--export gpl` for a palette your pixel-art tool can open.
See the [cookbook](docs/COOKBOOK.md#decode-something) for more.

## Card games

Every game is a **rules object** that never touches the screen. It says what's legal, applies
moves, and describes what each player can see. The card table, the computer players and the
tests all use those rules, so a game written once works in all three. Press `?` in any game for
its full rules, or read them all in [GAMES.md](docs/GAMES.md).

| | |
|---|---|
| ![Picking Hearts in the launcher, then passing and playing tricks](docs/images/cards.gif) | ![Klondike, played a move at a time](docs/images/klondike.gif) |
| ![Texas Hold'em](docs/images/cards-holdem.svg) | ![Blackjack](docs/images/cards-blackjack.svg) |
| ![Euchre](docs/images/cards-euchre.svg) | ![Cribbage](docs/images/cards-cribbage.svg) |

**Included:** Texas Hold'em, Blackjack, Jacks or Better video poker, Hearts, Spades, Euchre,
Gin Rummy, Cribbage, Crazy Eights, Go Fish, Klondike (draw 1 and draw 3), FreeCell and War. The AIs range from basic
strategy to equity estimates. Cards come in three sizes, chosen to fit the window.

**Your games keep.** An unfinished game is saved after every move you make: leave, and pick the
game again later to carry on. The launcher keeps your record in every game (won, lost, streaks);
press `s` there for the whole table.

**Make your own** with the `GameBuilder` in about forty lines ([tutorial 7](docs/tutorials/07-card-game.md)),
or with the trick-taking engine ([tutorial 8](docs/tutorials/08-trick-taking.md)).

### Play together

Every multiplayer game can be played over your network. The host runs the game, and each player
only ever receives their own cards:

```sh
hearthglyph hearts --host          # the lobby shows the address to share
hearthglyph join 192.168.1.20      # everyone else
hearthglyph watch 192.168.1.20     # or just watch
```

Empty seats are played by the computer, `/` chats, and a player who drops out can rejoin
and take their seat back. Anyone can watch, from the lobby or once the game has started, and
sees only what's face up on the table. When a game ends everyone is asked for a rematch: the
same seats deal again once everyone still there says yes, and the table keeps count of who has
won how many.

| | |
|---|---|
| ![The host's lobby](docs/images/online-lobby.svg) | ![A guest's view of the table](docs/images/online-table.svg) |
 The same building blocks (`app.spawn`, `listen`, `connect`) are in the
toolkit for your own apps: see [tutorial 15](docs/tutorials/15-network.md).

## Realm: dungeons, quests and battles

Tile maps with shadowcasting field of view, A* and flood fill, drawn as pixel art: every tile a
little picture (shaded trees, cottages, gravestones, rippling water, flickering campfires) with
the heroes and monsters standing on them as sprites. `+` and `-` zoom the map: far keeps the
small sprites, middle outlines them, and close shows Kindle in full battle dress, townsfolk head to
toe and monsters drawn from their battle art. Everyone walks: a step glides to the next tile
with the feet lifting in turn, and the view follows. Dungeons are lit by real light: Kindle's own
flame (wider with the lantern), braziers and campfires that flicker, lava and ember vents that
glow, all stopped by walls, so a lit room can be seen from across a dark hall. Prefer letters?
`v` switches to a classic character map, lit the same way. BSP dungeons and caves where every room is
reachable. Monsters with AI brains, and named foes that lead their own war bands. A party with
jobs, items and equipment. Quests with goals, rewards and a quest log. An active-time battle
engine with elements, statuses, enemy tactics, boss phases and counters, with no UI of its own,
and balanced by simulation.
On screen every move has its effect: blades slash, fireballs fly and burst, ice shatters,
lightning comes down, holy light falls and healing rises, and named foes make an entrance.
Every hero and monster is pixel art, much of it imported from a hand-picked sprite sheet and
recoloured with `scripts/import_sprites.py`.

| | |
|---|---|
| ![Walking through Hearthstead](docs/images/realm-walk.gif) | ![The Foreman makes his entrance; then a power strike, a fireball, a lightning storm and a heal](docs/images/realm-battle.gif) |
| ![Zooming in on Kindle with + and back out with -](docs/images/realm-zoom.gif) | ![Hearthstead](docs/images/realm-explore.svg) |
| ![Old Bram asks for help](docs/images/realm-quest.svg) | ![The Ashen Deep, lantern lit](docs/images/realm-dungeon.svg) |
| ![The Drowned Vault](docs/images/realm-vault.svg) | ![Ashmaw, the Cinder Dragon](docs/images/realm-dragon.svg) |
| ![Talking to Orla, then buying a sword at her forge for cinders](docs/images/realm-shop.gif) | ![Through the Ember Mine by brazier light and lantern](docs/images/realm-light.gif) |

*Ashen Deep* (`hearthglyph realm`) uses all of it. You are Kindle, a little flame in a person's shape, with
Wren the mage and Sera the cleric. Help eight people across a village, a farm, a lake, a
graveyard, a marsh, two forests and a smith's camp: clear the slimes from Tobin's wheat, lay
the Shades to rest for Sister Elwen, clear the skeletons off Sir Aldric's road, hunt the Bog Abomination and Warchief Grub. Then go down
into the dark two-floor dungeon to face Ashmaw, the Cinder Dragon. The money is cinders: spend them
on remedies at Mara's and on weapons and armour at Orla's forge. Progress saves to three slots and an
autosave, with a pause menu on `esc`. Under Mirror Lake there's a second, hand-made dungeon,
the Drowned Vault, and in the foothills a third, the Ember Mine, where Hollis keeps an inn and
Pip sells from his pack. Both were built with the map editor that comes with it:

```sh
hearthglyph mapedit            # paint tiles, place chests, monsters and props, F5 to play it
```

![The map editor](docs/images/mapedit.gif)

Every sprite in the game can be opened, changed and saved with the sprite editor: paint with
lines, rectangles, ellipses, fill and spray, turn on mirror painting (`m`) so one side draws the
other, add colours and animation frames, flip and shift, and watch a live preview at real size,
outlined or not, on different grounds. `t` makes light and shadow tones of a colour the way
pixel artists shade (shadows cool, light warm), and `+` and `-` shade pixels along them. Onion
skin (`u`) shows the frame before while you animate, and the preview can show the sprite as
colour-blind players see it. The map editor paints tiles with the same tools, and maps can use
your sprites: as props (a lamp on the wall), to draw a monster or person, whose battle it
leads in that look, or as tiles of the map's own (animated if the sprite is, and joined at their
edges if you like: water gets foam along the shore and lava a crust and glowing rim the same way). "Copy as Python" (ctrl+e) gives you
the `sprite(...)` code, and `register_sprite()` loads a saved sprite into a game.

```sh
hearthglyph spriteedit lamp.json      # a new sprite (or open one)
hearthglyph spriteedit kindle         # open one of the game's own
hearthglyph spriteedit hero.png       # start from a picture (colours reduced, blown-up pixel art undone)
```

Sprites export as PNG (one frame, or every frame side by side, at any size) from the command
palette, and a PNG or GIF imports as a sprite, a GIF's frames becoming its frames. Behind both
is `hearthglyph.term.image`, which reads PNG and GIF and writes PNG with no dependencies.
`w` previews a figure walking, its feet worked out for it, as it will walk on the map.

![The sprite editor](docs/images/spriteedit.gif)

**Make your own adventure** from maps and sprites like these: a folder with an `adventure.json`
that names its areas, the exits between them, the money, and the foe whose defeat wins. People
can hold conversations that branch on your answers and do things: give and take, set flags that
later answers check, hand out quests, open a shop or start a fight. Events make things happen
where the party goes: a taunt, a wall that opens, an ambush. Each adventure keeps its own
saves. [Making an adventure](docs/ADVENTURES.md) has the details.

```sh
hearthglyph new my-quest --template adventure    # a small one that works, to change
hearthglyph mapedit my-quest                     # the adventure editor: areas, exits, title, goal
hearthglyph play my-quest
hearthglyph adventures                           # every adventure you have, to play, edit or make
```

![The adventure editor: from the village to the cellar and back, then a new exit down](docs/images/adventure.gif)
[Tutorial 9](docs/tutorials/09-roguelike.md) builds a smaller crawler from the same pieces.

## Alien Chase

A small turn-based game, drawn entirely in pixel art. A UFO flies in and beams the aliens down
one at a time; then Kindle, a little living flame, has to catch every alien before one catches
it. The sprites switch between two sizes to fit the window, and everything animates on the app
clock: the UFO's lights, the beam, Kindle's flicker, the aliens' idle bob, sparkles when you
catch one, and the flame burning down to ash when you're caught.

There are three difficulties (easy, normal and hard: more aliens that see farther and are harder
to shake off), and a board of the five best runs, fewest turns first, for each one.

| | |
|---|---|
| ![The UFO beams the aliens down, then the chase is on](docs/images/chase.gif) | ![Kindle against the aliens](docs/images/chase-play.svg) |
| ![Difficulties and the best runs](docs/images/chase-menu.svg) | |

## Ember Climb

A platformer in three levels, made only with the game engine. The beacon on Ash Peak has gone
out, and Kindle climbs up from the hearth to light it. The way goes past walkers and spikes,
through the old ember mine (bats, lifts across the shafts, a lift up over a wall), to the Cinder
Warden at the top. It spits sparks at you and swoops down, then rests, glowing, on the ground,
and that's the only time your sword can reach it. Each level has a best time with a ghost of
your best run, a par time and achievements. The settings and controls are the ones every game
shares, and you rebind keys from the menu.

```sh
hearthglyph climb                   # play
hearthglyph leveledit my-level.txt  # make a level: F5 plays it, F6 from the cursor
hearthglyph climb my-level.txt      # play it
```

| | |
|---|---|
| ![A run through the Hearth](docs/images/climb.gif) | ![The Cinder Warden](docs/images/climb-warden.gif) |
| ![The level editor: paint, then play from the cursor](docs/images/leveledit.gif) | |

To make your own, `hearthglyph new my-game --template platformer` gives you a complete
platformer to change ([the engine's guide](docs/ENGINE.md)), and
[tutorial 18](docs/tutorials/18-platformer.md) builds one from nothing.

## Ember Arena

Hold the hearth against waves from the deep. The spells are Ashen Deep's own (Ember, Frost,
Spark, Smite, Inferno and Mend, with their MP and power), and so are the foes, weaknesses and
all: fire feeds an Ember Slime, frost slows, lightning stops a foe where it stands, and holy
light burns the dead. Every spell is an ability effect played on the new particles, with shake,
hit-stop, flashes and sound, and every wave held brings bigger things up the lanes.

Each look comes from `look_for(ability)` (`hearthglyph.realm.looks`), which gives any of the
RPG's abilities a look worked out from what it is. Give the arena a folder and the six looks are
written there to change in the FX editor:

```sh
hearthglyph arena                       # play: ↑↓ picks a lane, 1–6 cast
hearthglyph arena my-looks              # writes my-looks/ember.json and the rest, then plays with them
hearthglyph fxedit my-looks/ember.json  # change Ember's look, then play again
```

![Wave five of Ember Arena: frost, lightning, an inferno across every lane and holy light](docs/images/arena.gif)

[Tutorial 19](docs/tutorials/19-spells.md) builds a spell of your own from the same pieces.

## Documentation

| | |
|---|---|
| [Getting started](docs/QUICKSTART.md) | install, explore, first app, first script |
| [Tutorials](docs/tutorials/README.md) | twenty complete programs, step by step |
| [Making an adventure](docs/ADVENTURES.md) | your own game for the realm: maps, sprites, exits and a goal |
| [The game engine](docs/ENGINE.md) | real-time games: the loop, entities, physics, cameras, animation, scripts, replays, the level editor |
| [Cookbook](docs/COOKBOOK.md) | short answers to "how do I…?" |
| [Reference](docs/REFERENCE.md) | how it works: rendering, input, scenes, focus, errors, compatibility |
| [API](docs/API.md) · [CLI](docs/CLI.md) · [Games](docs/GAMES.md) | generated references |
| [Testing](docs/TESTING.md) · [Releasing](docs/RELEASING.md) · [Changelog](CHANGELOG.md) | for contributors |

## Project layout

```
hearthglyph/
  errors.py   the exception family
  term/       terminal, input, rendering, markup, layout, apps, themes, inline tools, export,
              motion, colour (chroma), saving, dialogs, recording, keymaps, layouts, logs, diffs,
              processes, viewing
  testing.py  the pytest plugin (pilot and snapshot fixtures)
    widgets/  basic, controls, data, containers, progress, textarea, viewers, explore, charts
  bench/      the workbenches: decode, url (and its network checks), http, ip, dns (and mail checks), headers,
              sockets, ports, netwatch, pcap, colors
  cards/      cards, hand evaluation, rules objects, builder, trick engine, table UI
    games/    the fourteen built-in games
  realm/      geometry, tiles, maps, dungeons, world, RPG model, bestiary, battles, UI,
              the map editor and the sprite editor
  engine/     foundations for real-time games: the fixed-timestep loop, entities and parts,
              the spatial hash, collision and physics, cameras, animation, developer tools,
              scripted sequences, replays and ghosts, settings, controls and achievements,
              the level editor
  games/      launcher (with Kindle), showcase, Alien Chase and its pixel art, Ember Climb,
              Ember Arena
docs/         guides, tutorials, reference and generated pages
examples/     the finished tutorial programs (t01–t20)
scripts/      make_reference.py (generated docs), make_screenshots.py, make_gifs.py
tests/        the test suite (runs headless in seconds)
```

## Development

```sh
git clone https://github.com/EthicSyber/hearthglyph.git
cd hearthglyph
pip install -e . pytest pyflakes
pytest -q
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to set up, what CI checks and how the code is
written, and [TESTING.md](docs/TESTING.md) for what the tests cover and what to check by hand.

## Licence and credit

MIT. See [LICENSE](LICENSE). Made by [EthicSyber](https://github.com/EthicSyber).
