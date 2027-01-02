# Cookbook

Short answers to "how do I…?". Each recipe stands on its own. For the reasons behind them, see
the [reference](REFERENCE.md).

**Apps:** [quit on escape](#quit-on-escape) · [open a second screen](#open-a-second-screen) ·
[ask before quitting](#ask-before-quitting) · [animate](#animate-something) ·
[tween a value](#tween-a-value) · [particles](#sparks-embers-and-confetti) · [transitions](#change-scene-with-a-transition) ·
[run something every few seconds](#run-something-every-few-seconds) · [notifications](#show-a-notification) ·
[change the theme](#change-the-theme) · [save data](#save-data-safely) · [remember settings](#remember-settings) ·
[do slow work without freezing](#do-slow-work-without-freezing) · [talk over the network](#talk-over-the-network) ·
[undo and redo](#undo-and-redo) · [keep running after an error](#keep-running-after-an-error) ·
[debug overlay](#see-what-is-going-on)
**Drawing:** [centre a box](#centre-a-box) · [sidebar layout](#sidebar-and-main-area) ·
[styled text](#style-text) · [user text in markup](#put-user-text-in-markup) ·
[long text](#fit-long-text) · [pixel art](#draw-pixel-art) · [compose sprites](#compose-a-scene-from-many-sprites) · [gauges and sparklines](#draw-a-gauge-or-sparkline) ·
[a live line chart](#a-live-line-chart) · [a histogram](#a-histogram) ·
[footer key hints](#show-key-hints)
**Widgets:** [tabs](#tabs) · [scrolling](#scroll-a-long-area) · [dropdowns](#dropdowns-over-other-widgets) ·
[global shortcuts](#a-shortcut-that-works-anywhere) · [progress in an app](#progress-inside-an-app) ·
[text editor](#a-text-editor) · [a widget of your own](#write-your-own-widget) ·
[command palette](#a-command-palette) · [keys people can change](#keys-people-can-change) ·
[menu bars](#a-menu-bar-and-right-click-menus) · [toolbars](#a-toolbar-a-status-bar-and-tooltips) · [windows](#windows-inside-an-app) · [more controls](#numbers-suggestions-toggles-and-folds) · [drag and drop](#drag-and-drop) · [menus from commands](#menus-and-a-toolbar-from-a-command-list) ·
[show logging in the app](#show-python-logging-in-the-app) · [open or save a file](#let-people-pick-a-file) ·
[show Markdown](#show-markdown) · [show code](#show-highlighted-code) · [pick a date](#pick-a-date) ·
[ask for a line of text](#ask-for-a-line-of-text) · [an editable grid](#an-editable-grid)
**Data:** [a CSV or JSON file as a table](#a-csv-or-json-file-as-a-table) · [a big table](#a-table-with-lots-of-rows) ·
[explore JSON](#explore-json) · [follow a log file](#follow-a-log-file) · [look at bytes](#look-at-bytes) ·
[run a command and watch its output](#run-a-command-and-watch-its-output) · [rerun a command every few seconds](#rerun-a-command-every-few-seconds) ·
[run several commands at once](#run-several-commands-at-once) · [a log as columns](#a-log-as-columns) ·
[filter rows](#filter-rows) · [summarise a column](#summarise-a-column) · [export rows](#export-rows) ·
[compare two texts](#compare-two-texts) · [compare two JSON values](#compare-two-json-values) ·
[copy to the clipboard](#copy-to-the-clipboard)
**Scripts:** [a live status line](#a-live-status-line) · [require a terminal](#require-a-terminal) ·
[a form for a command-line tool](#a-form-for-a-command-line-tool) · [look at any file](#look-at-any-file) ·
[start a new project](#start-a-new-project) · [decode something](#decode-something) · [check a suspicious link](#check-a-suspicious-link) · [defang a whole message](#defang-a-whole-message) · [try an HTTP request](#try-an-http-request) · [remember the layout](#remember-how-the-app-was-left) ·
[handle escape in prompts](#handle-escape-in-prompts)
**Errors:** [catch everything](#catch-everything-hearthglyph-raises) ·
[convert at a boundary](#convert-errors-at-a-boundary) · [validate several things](#validate-several-things-at-once)
**Games:** [launch one card game](#launch-one-card-game) · [new card game](#a-new-card-game-in-a-few-lines) ·
[deterministic deals](#deterministic-deals) · [a dungeon](#generate-a-dungeon) ·
[your own money and a shop](#your-own-money-and-a-shop) · [a steady game loop](#a-steady-game-loop) ·
[know which keys are held](#know-which-keys-are-held) · [follow the hero with a camera](#follow-the-hero-with-a-camera) · [an animated hero](#an-animated-hero) · [see what the game is doing](#see-what-the-game-is-doing) · [a cutscene](#a-cutscene) · [replay a run](#replay-a-run) · [controls players can change](#controls-players-can-change)
**Testing:** [snapshot test](#snapshot-test-an-app) · [drive an app in a test](#drive-an-app-in-a-test) ·
[save a screenshot](#save-a-screenshot) · [record a demo](#record-a-demo)

---

## Apps

### Quit on escape

```python
def handle(self, ev):
    if isinstance(ev, Key) and ev in ("q", "escape"):
        self.app.quit()
        return True
    return False
```

### Open a second screen

```python
self.app.push(SettingsScene())     # open it over this one
self.app.pop()                     # from SettingsScene: go back
self.app.replace(GameScene())      # swap this one for another
```

The scene underneath gets `on_resume()` when it's shown again.

### Ask before quitting

```python
from hearthglyph.term import confirm

if ev == "q":
    confirm(self.app, "Quit", "Unsaved changes will be lost.", self.app.quit, yes="Quit", no="Stay")
```

### Animate something

```python
class Clock(Scene):
    animated = True                  # redraw every tick, even without input

    def __init__(self):
        self.t = 0.0

    def update(self, dt):
        self.t += dt

    def draw(self, s):
        s.aligned(s.height // 2, f"{self.t:5.1f}s")
```

`App(..., fps=60)` makes it smoother (1–240).

### Tween a value

```python
from hearthglyph.term.anim import Animator

self.anim = Animator()                                 # in __init__
self.anim.to(self, "panel_x", 40, 0.5, "out_back")      # numbers, colours or tuples
self.anim.to(self, "accent", "#ff8c42", 1.0)            # fade a colour

def update(self, dt):
    self.anim.update(dt)
```

Curves are in `EASINGS` (`out_cubic`, `out_bounce`, `in_out_sine`…). Chain steps with a
`Timeline`; see [tutorial 11](tutorials/11-motion.md).

### Sparks, embers and confetti

```python
from hearthglyph.term.anim import Particles

self.sparks = Particles(rate=30, speed=(2, 6), angle=(240, 300), gravity=4, seed=1)
self.sparks.x, self.sparks.y = 40, 12
self.sparks.update(dt)                                 # in update
self.sparks.draw(s)                                    # in draw
self.sparks.burst(50)                                  # an explosion
```

For more, `hearthglyph.term.particles` has emitters of any shape (a ring, a line, a cone, a
path, the outline of a sprite), behaviours that stack, trails, layers and particles that set off
more particles where they land or die:

```python
from hearthglyph.term.particles import (Bounce, Drag, Emitter, Gravity, ParticleSystem, Ring,
                                        Turbulence)

fx = ParticleSystem(seed=1)
puff = Emitter(rate=0, life=(0.3, 0.6), speed=(1, 3), glyphs="°·", colors=("#a09080", "#403830"))
fx.add(Emitter(Ring(2), rate=0, burst=80, speed=(8, 16), angle="out", life=(0.8, 1.6),
               behaviours=[Gravity(25), Drag(1), Turbulence(4), Bounce(floor=20, bounce=0.3)],
               colors=("#ffffff", "#ffcf5a", "#ff8c42", "#5a1a0a"), glyphs="✦*·", trail=2,
               mode="glow", on_hit=(puff, 2), at=(40, 12)))
fx.update(dt)                                          # in update
fx.draw(s, origin=camera_origin)                       # in draw; layer=0 or 1 to split them
```

Or start from one of the 21 ready-made ones (`hearthglyph particles` shows them all and copies
the Python), changing what you like:

```python
from hearthglyph.term.particles import preset

fx.add(preset("flame", at=(20, 18), width=6))
fx.add(preset("raindrop", at=(40, 0), width=80, floor=23))      # splashes where it lands
fx.add(preset("hit_spark", at=(x, y), colors=("#ffffff", "#8ac8ff")))
```

### Play a sound

```python
from hearthglyph.term.sound import Player, Sound

self.sounds = Player(volume=0.8)                       # silent where the computer has no player
self.sounds.play("coin")                               # returns at once
self.sounds.play(Sound(wave="square", freq=300, slide=1600, sustain=0.1))   # your own
```

The ready-made ones are in `SOUNDS` (blip, select, coin, jump, hit, hurt, explosion, laser,
powerup, and the abilities' charge, cast, whoosh, chime, zap, thud, splash, hum and hiss).
`HEARTHGLYPH_SOUND=0` silences everything; tests are silent unless it's `1`.

```python
from hearthglyph.term.sound import Sound, Tune, pan_for

self.sounds.play("hit", pan=pan_for(foe.x - camera_x, view_width))     # from where it happened
self.sounds.play(Tune("C5:0.5 E5:0.5 G5:0.5 C6:1.5", tempo=160))        # a little fanfare
self.sounds.play(Tune("C4+E4+G4:2 | F4+A4+C5:2", instrument=Sound(wave="triangle", release=0.3)))
self.sounds.play_file("sounds/door.wav", volume=0.7)                     # a recording of your own
self.sounds.add("boom", Sound.from_data(json.loads(Path("boom.json").read_text(encoding="utf-8"))))
```

### Play music under a game

```python
from hearthglyph.term.music import Music, Song, load_song

self.music = Music(volume=settings.volume("music"))     # a player of its own
self.music.play(load_song("songs/title.json"))          # written in `hearthglyph tracker`
# ...and in update(): self.music.update(), which starts it again when it ends
self.music.stop()

march = Song(bpm=132, patterns={"A": [["C5", "E4", "C3", "kick"], ["", "", "", "hat"],
                                      ["G4", "", "", "snare"], ["", "", "", "hat"]]}, order=["A", "A"])
```

A cell is a note (`"C#4"`), a note on another instrument with how loud (`"C#4 bass 6"`), a drum on
its own (`"kick"`), `"off"`, or nothing (the note before goes on). `INSTRUMENTS` are lead, square,
soft, bell, pluck, bass, power, pad, kick, snare, hat and tom; `Song(instruments={...})` adds your own.

### Give an ability its look

```python
from hearthglyph.term.abilityfx import Cast, ELEMENT_FX, AbilityFX

look = ELEMENT_FX["ice"]["bolt"].copy()                # or AbilityFX.load("frostbolt.json")
look.phase("travel").cues[0]["projectile"]["speed"] = 45
self.cast = Cast(look, caster=hero, target=wolf, particles=self.fx, shake=self.shake,
                 flash=self.flash, hitstop=self.hitstop, sounds=self.sounds, on_event=self.cue)

def cue(self, name, cast):
    if name == "hit":                                  # the moment it lands
        wolf.hp -= 12
```

Each step, `self.cast.update(dt)` before `self.fx.update(dt)`; each frame, draw the particles and
then `self.cast.draw(s, origin)` for its projectile or beam. `flash.tint(wolf, colour)` gives the
target's colour while it's flashing or frozen blue. `look.save("frostbolt.json")` keeps your
changes as data, and `hearthglyph fxedit frostbolt.json` edits it while you watch.

### Change scene with a transition

```python
self.app.push(Settings(), transition="slide_left")
self.app.replace(Title(), transition="fade", duration=0.6)
```

The kinds: `fade`, `dissolve`, `wipe`, `slide_left`, `slide_right`, `slide_up`, `slide_down`.

### Save data safely

```python
from hearthglyph.term import Store

store = Store("my-app", version=1)
store.save("slot1", {"level": 3}, meta={"title": "Floor 3"})
data = store.load("slot1", default=None)
for info in store.list():                    # newest first, without loading the data
    print(info.name, info.when, info.meta, "ok" if info.ok else "damaged")
```

Writes are atomic and checksummed, damaged saves fall back to their backup, and
`migrations={1: upgrade}` upgrades old files. See [tutorial 12](tutorials/12-saving.md).

### Remember settings

```python
from hearthglyph.term import Settings, Store

prefs = Settings(Store("my-app"), {"theme": "ember", "speed": 1.0})
prefs["speed"] = 1.5                         # saved straight away
```

### Undo and redo

```python
from hearthglyph.term import History

history = History(limit=200)
history.do("rename", lambda: setattr(doc, "name", new), lambda: setattr(doc, "name", old))
history.undo()
with history.group("paste"):                 # several changes, one undo
    ...
title = "Doc" + (" *" if history.dirty else "")   # after history.mark_saved()
```

### Do slow work without freezing

```python
self.app.run_in_thread(load_report, path, on_done=self.show, on_error=self.oops)   # blocking code
self.app.spawn(fetch_scores(), on_done=self.show)                                   # async code
self.timer = self.app.every(5.0, self.refresh)                                      # on the app's clock
```

Results arrive on the app's thread, so it's safe to update widgets in `on_done`.

### Talk over the network

```python
from hearthglyph.term.net import connect, listen

server = listen(app, 7341, on_message=lambda conn, msg: conn.send({"echo": msg}))
conn = connect(app, "192.168.1.20", 7341, on_open=lambda c: c.send({"hello": 1}),
               on_message=lambda c, msg: ..., on_close=lambda c, why: ...)
```

Dicts as JSON lines; failures arrive as `on_close` reasons, never exceptions. See
[tutorial 15](tutorials/15-network.md).

### A quick link for a game in real time

```python
from hearthglyph.term.link import Link

link = Link.host(7341)                                       # link.key is for the other player, who does:
# link = Link.join("192.168.1.20", "k7mq-2xwd-p4tn-9hvc")    # your address, and that key

def update(self, dt):                                        # every frame, on both sides
    for msg in link.poll():                                  # what's arrived; this keeps the link going too
        self.other = msg["x"]
    link.send({"x": self.x})                                 # may not arrive: send the latest every frame
```

UDP, so a lost message never holds up the next. `connect` and `listen` are for what must arrive. See
[tutorial 28](tutorials/28-volley.md). To watch what's on the network and decode it, see
[tutorial 29](tutorials/29-greenhouse.md). To find what's on it and what needs putting right, see
[tutorial 30](tutorials/30-pottery.md). To say who may reach it, see [tutorial 31](tutorials/31-bakery.md).
To read what your computers wrote down, whatever wrote it, see [tutorial 32](tutorials/32-library.md).
To be told when something in there matters, see [tutorial 33](tutorials/33-museum.md).

### Run something every few seconds

```python
def update(self, dt):
    self.elapsed += dt
    if self.elapsed >= 5:
        self.elapsed = 0
        self.refresh_data()
```

`update` runs at a fixed rate even when `animated` is `False`. Set `animated = True` only if
something has to be redrawn on every tick.

### Show a notification

```python
self.app.toast("Saved")                       # info
self.app.toast("Disk nearly full", "warn", ttl=5)
self.app.toast("Upload failed", "bad")
```

### Change the theme

```python
App(scene, theme="frost")          # ember (default), frost, mono

from hearthglyph.term import set_theme
set_theme("mono")                  # at any time
```

### Keep running after an error

```python
App(scene, on_error="dialog")                      # show it and carry on
App(scene, on_error="log", log_file="app.log")     # write it down and carry on
```

### See what is going on

```python
App(scene, debug=True)       # F12: frame time, bytes written, colour depth, the scene stack, the last event, errors
```

---

## Drawing

### Centre a box

```python
box = panel(s, s.bounds.centered(40, 10), "Title")
```

### Sidebar and main area

```python
side, main = s.bounds.split_cols(24, None, gap=1)
top, rest = main.split_rows(3, None)
panel(s, side, "Files")
```

### Style text

```python
s.text(0, 0, "plain")
s.text(0, 1, "styled", "bold #ff8c42 on #1d1815")
s.markup(0, 2, "[green]ok[/] [dim]·[/] [bold red]2 failed[/]")
s.text(0, 3, "themed", current_theme().accent)
```

### Put user text in markup

```python
from hearthglyph.term import escape_markup

log.add(f"[bold]{escape_markup(username)}[/] joined")
```

Without it, a name like `[admin]` would be read as a style.

### Fit long text

```python
from hearthglyph.term import truncate, wrap

s.text(0, 0, truncate(path, s.width))               # "…" at the end, never splits a wide character
for i, line in enumerate(wrap(paragraph, s.width)):
    s.text(0, 1 + i, line)
```

### Draw pixel art

```python
from hearthglyph.term import draw_pixels

HEART = [
    ".RR.RR.",
    "RRRRRRR",
    ".RRRRR.",
    "..RRR..",
    "...R...",
]
draw_pixels(s, 2, 0, HEART, {"R": "#ff5a4a"})   # x in cells, y in *pixels* (two per cell)
```

Each cell shows two pixels with `▀`, so moving `y` by one is a half-cell step. Kindle on the
title screen (`hearthglyph/games/kindle.py`) is drawn this way, animated by changing the
frame and palette over time.

### Compose a scene from many sprites

```python
from hearthglyph.term import PixelCanvas

c = PixelCanvas(s.width, s.height * 2, "#1b2a17")   # two pixels per cell, vertically
c.fill("#2a6a2a", 10, 4, 6, 6)                      # a bush
c.blit(12, 2, HEART, {"R": "#ff5a4a"})              # sprites overlap in the order you paint them
c.draw(s)
```

Use a canvas rather than many `draw_pixels` calls when things overlap: each cell's two pixels come
from whatever was painted last. The pixel map in `hearthglyph realm` works this way.

### Digital rain, glitches and neon

```python
from hearthglyph.term.cyber import AMBER, DigitalRain, Glitch, Hologram, brackets, draw_neon, neon_box

class Den(Scene):
    animated = True

    def __init__(self):
        self.rain = DigitalRain(colors=AMBER, density=0.5)
        self.rain.message("FOLLOW THE EMBER", 30, 10)     # lit where the rain has passed
        self.t = 0.0

    def update(self, dt):
        self.t += dt
        self.rain.update(dt, self.app.screen.width, self.app.screen.height)

    def draw(self, s):
        self.rain.draw(s, bg="#05060c")
        draw_neon(s, 4, 2, "OPEN 24H", "#ff3aa0", self.t, flicker=0.4)
        neon_box(s, Rect(40, 2, 24, 6), "#3ae8ff", self.t)
        brackets(s, Rect(10, 8, 20, 6), "#3ae8ff", size=3)
        self.post = [Glitch(0.3)]                         # now and then the screen tears
```

`Hologram("#3ae8ff")` turns a frame into a flickering projection, `Radar(blips).draw(s, x, y,
cols, rows)` sweeps, `BootLog` and `HackerTyper` scroll and type, and `"[glitch]DENIED[/]"`
tears words in text effects. `hearthglyph --theme cyber` puts any app in neon.

### Big titles and an announcer

```python
from hearthglyph.term.bigtext import FIRE, Announcer, draw_big, draw_big_cells

def draw(self, s):
    c = PixelCanvas.for_cells(s.width, s.height, pixel_mode())
    draw_big(c, None, 6, "EMBER QUEST", scale=3, colors=FIRE, outline="#1a0a04",
             shadow="#000000", wave=1, t=self.t, shine="#ffffff")       # None: centred across
    self.calls.draw(c)
    c.draw(s)
    draw_big_cells(s, 2, s.height - 4, f"SCORE {self.score}", font="small")   # onto the cells

self.calls = Announcer(on_slam=lambda text: self.shake())
self.calls.say("ROUND 1")
self.calls.say("FIGHT!", colors=("#ffffff", "#ff3a3a"), style="slam")   # or "drop", "slide"
```

Call `self.calls.update(dt)` each frame. `measure(text)` and `cells_size(text)` say how big
it will be, and `text_rows(text)` gives the letters as a sprite to turn or scale.

### Walk round in first person

```python
from hearthglyph.engine.sector import Level, Mover, SectorView

level = Level()
level.add_sector([(0, 0), (12, 0), (12, 8), (0, 8)], floor=0, ceil=4, wall="#8a7a64", name="hall")
level.add_sector([(12, 2), (13, 2), (13, 6), (12, 6)], floor=0.5, ceil=4, name="step")
level.add_sector([(13, 0), (24, 0), (24, 8), (13, 8)], floor=1.0, ceil=6, sky=True, name="yard")
level.link()                                     # shared edges become openings

you = Mover(level, 3, 4, angle=90)              # angles are clockwise from north: 90 is east
view = SectorView(level, fog="#101018")

def update(self, dt):
    you.walk(forward=4 * dt * self.ahead, right=0)   # walls stop you, steps are climbed
    you.turn(90 * dt * self.turning)
    you.update(dt)                                    # climbing and falling

def draw(self, s):
    c = PixelCanvas.for_cells(s.width, s.height, pixel_mode())
    view.draw(c, you.camera)
    c.draw(s)
```

Rooms take textures (`wall_texture=bricks()`, `floor_texture=flagstones()`) and a light
`effect` ("flicker", "pulse", "strobe"); `view.draw(c, you.camera, things=[Thing(x, y, ART,
PALETTE, width=0.9)], t=clock)` stands things about, hidden behind walls and ledges.
A dungeon can be drawn as text instead: `build_dungeon(TEXT)` from
`hearthglyph.engine.dungeon` reads `#` walls, `.` floors, `D` doors, `K` keys, `@` the start and
`E` the way out (and more; `hearthglyph dungeonedit` paints them), and `DungeonWalk(dungeon)`
plays it. `Machines(level)` adds doors (`door("gate", key="iron")`), lifts (`lift("lift")`), things that
happen as you walk in (`on_enter`) and switches (`on_use`); call `machines.use(you)` on the use key
and `machines.update(dt, [you])` every step. `you.look(degrees)` looks up and down by shearing the
view. `Level.from_grid(rows, legend)` makes
a level from characters (one sector a cell, `{"#": {"wall": "#7a6a5a"}, ".": {"floor": 0, "ceil":
3}}`): a raycaster's world. `view.depth` holds each column's nearest wall after a draw, and
`view.project(canvas, camera, x, y, z)` puts a point on the screen, for things standing about.

### A racing road and a Mode 7 floor

```python
from hearthglyph.term.mode7 import Billboard, Mode7, Texture
from hearthglyph.term.road import Road, RoadCar, RoadView

road = Road()
road.straight(30).curve(60, 4).hill(60, 25).curve(80, -4).level(30)    # bends right, then left
road.scenery(TREE, TREE_PALETTE, every=4, side=-1.7, width=1100)
view = RoadView(road, fog="#a8d0f8")
car = RoadCar(road)

def update(self, dt):
    for event in car.update(dt, steer=self.steer, gas=True):   # "crash", "bump", "grass", "lap"...
        if event == "crash":
            self.sounds.play("thud")

def draw(self, s):
    c = PixelCanvas.for_cells(s.width, s.height, pixel_mode())
    view.draw(c, car.z, car.x)                         # x: −1 the left edge, 1 the right
    c.blit_transformed(c.width / 2, c.height - 4, CAR, CAR_PALETTE, angle=car.angle, square=True)
    c.draw(s)

track = Mode7(Texture(TRACK, TRACK_PALETTE, scale=1.5), x=72, y=100, angle=90, fog="#b8d8f8")
track.turn(45 * dt)
track.move(20 * dt)
track.draw(canvas)
track.billboards(canvas, [Billboard(80, 96, CONE, CONE_PALETTE, width=1)])
```

`car.angle` is how far it has spun after a crash, and `car.rumble` a pixel of judder on the
grass. `view.draw(..., traffic=[(z, Sprite(x, CAR, PALETTE))])` puts other cars on the road
(pass them to `car.update(..., traffic=...)` to run into them). `Mode7.project` and `unproject` turn
floor points into pixels and back (where the mouse is pointing on a map), and
`canvas.blit_scaled` stretches pixel art to any size, cheaply.

### Shockwaves, heat haze and underwater

```python
from hearthglyph.term.distort import HeatHaze, Shockwave, Underwater
from hearthglyph.term.post import apply

def explode(self, x, y):                          # where, as shares of the screen: 0.5 is the middle
    self.waves.append(Shockwave(x, y, start=self.t))

def draw(self, s):
    c = PixelCanvas.for_cells(s.width, s.height, pixel_mode())
    self.level.draw(c)
    self.waves = [w for w in self.waves if not w.done(self.t)]
    apply(c, self.waves + [HeatHaze(area=(0.4, 0.3, 0.2, 0.5))], self.t)   # over the forge
    c.draw(s)
```

Sizes are in cells across, so an effect looks the same in every pixel mode. `Underwater()`
sways a whole scene (put it in a scene's `post` list to sway text too), `Ripple(x, y)` rolls
rings out of a spot, `Swirl(x, y)` twists for a portal, and `Lens(x, y, power=0.6)` magnifies
(below 0 it pinches).

### Turn, scale and colour-cycle sprites

```python
from hearthglyph.term.sprites import PaletteCycle

def draw(self, s):
    c = PixelCanvas.for_cells(s.width, s.height, pixel_mode())
    c.blit_transformed(40, 20, SHIP, PALETTE, angle=self.heading, scale=2, smooth=True, square=True)
    c.blit(0, 30, WATERFALL, FALLS.palette(PALETTE, self.t))      # the water runs, nothing redrawn
    c.draw(s)

FALLS = PaletteCycle(("1234", 10), ("xyz", 7))       # letters 1–4 step round 10 times a second
```

Angles are clockwise degrees, `scale` is any size (or `(across, down)`), the sprite turns about
its middle or a `pivot`, and `square=True` keeps art drawn with square pixels in proportion on
quadrants and sextants. `transform()` gives the turned rows to keep, `cycle_colours()` and
`canvas.recolor()` cycle colours already painted on a canvas.

### An isometric map you can click

```python
from hearthglyph.term.iso import DIRT, GRASS, STONE, WATER, IsoMap, IsoPawn, IsoTile, IsoTree, rippling

LEGEND = {".": IsoTile(GRASS, DIRT), "~": IsoTile(rippling(WATER), walkable=False),
          "#": IsoTile(STONE, height=2, walkable=False), "^": IsoTile(STONE, height=3, roof="#a8402a")}
m = IsoMap(["~~~~~~", "~..#^~", "~....~", "~~~~~~"], LEGEND,
           heights=["000000", "001000", "000000", "000000"])          # one tile a level up
hero = IsoPawn(1.5, 2.5, "#4a8ae0", ring="#ffe070")

def draw(self, s):
    self.canvas = c = PixelCanvas.for_cells(s.width, s.height, pixel_mode())
    reach = m.reach(int(hero.x), int(hero.y), 4)                     # where it can get to in 4
    m.draw(c, things=[hero, IsoTree(4.5, 2.5)], t=self.t, marks={p: "#a8e0ff" for p in reach})
    c.draw(s)

def handle(self, ev):
    if isinstance(ev, Mouse) and ev.action == "press":
        tile = m.pick_cell(self.canvas, ev.x, ev.y)                   # the tile under the click
        walk = tile and m.path((int(hero.x), int(hero.y)), tile)      # [(1, 2), (2, 2), ...]
```

`m.view.turn = 1` turns the map a quarter, `m.scroll(dx, dy)` and `m.look_at(x, y)` move the
camera, `m.view.tile` zooms (a tile's width in cells), `m.cell_of(canvas, x, y, z)` says where
to write a name over a piece, and anything with `x`, `y` and `draw(canvas, sx, sy, look)` can
stand on the map.

### Brass gears, gauges and a station board

```python
from hearthglyph.term.steampunk import (Gauge, Gear, SplitFlap, Ticker, draw_nixie, mesh_on, riveted_panel,
                                        Sepia, Gaslight)

c = PixelCanvas.for_cells(40, 14, pixel_mode())
big = Gear(teeth=18, radius=20, x=24, y=30, speed=0.15)
small = mesh_on(c, big, Gear(teeth=9, metal="copper"), angle=-15)   # interlocked, twice as fast
gauge = Gauge(40, red=80, label="PSI")

def update(self, dt):
    gauge.value = boiler.pressure            # the needle swings there on a spring, and trembles
    gauge.update(dt)
    board.update(dt)                          # flips letter by letter

def draw(self, s):
    c.fill("#1c140c")
    for gear in (big, small):
        gear.draw(c, self.t)
    gauge.draw(c, 70, 20, 10)
    c.draw(s)
    inner = riveted_panel(s, Rect(42, 0, 30, 6), title="BOILER No. 3")
    draw_nixie(s, inner.x, inner.y, "1886", self.t)
    self.post = [Sepia(0.4), Gaslight()]

board = SplitFlap("10:15  HEARTHSTEAD")
board.set("10:42  ASH PEAK")
```

`Ticker("ARRIVING STOP", speed=8)` runs a Morse tape, `steam(at)` is a puff of steam for a
valve, `Pendulum`, `Airship`, `parchment(canvas)`, `blueprint(canvas)` and `ornate_frame`
are there too, and `hearthglyph --theme brass` puts any app in brass.

### A synthwave sunset, plasma and a tunnel

```python
from hearthglyph.term import PixelCanvas, pixel_mode
from hearthglyph.term.retro import Plasma, Starfield, Synthwave, Tunnel

class Intro(Scene):
    animated = True

    def __init__(self):
        self.sky = Synthwave(speed=1.5)
        self.t = 0.0

    def update(self, dt):
        self.t += dt

    def draw(self, s):
        c = PixelCanvas.for_cells(s.width, s.height, pixel_mode())
        self.sky.draw(c, self.t)                  # or Plasma(), Tunnel(), Fire(), Rotozoom(sprite, palette)
        c.draw(s)
```

`Starfield(speed=6)` streaks into warp (call its `update(dt)`), and `ramp(colours, n)` makes
palettes for them all. Octants show the most detail; a whole 100 × 30 screen of plasma draws in
about 30 ms.

### Rain, snow, storms and tiles that move

```python
from hearthglyph.term.post import apply, day_night
from hearthglyph.term.weather import TILE_ANIMS, Weather

class Game(Scene):
    animated = True

    def __init__(self):
        self.weather = Weather("rain", intensity=0.8, wind=2)
        self.weather.on_event = lambda name: play("explosion", volume=0.3) if name == "thunder" else None
        self.t = 0.0

    def update(self, dt):
        self.t += dt
        self.weather.update(dt, self.app.screen.width, self.app.screen.height)

    def draw(self, s):
        tiles.draw(s, origin, look={"solid": ("█", "#5a4c43"), "one_way": TILE_ANIMS["lava"]}, t=self.t)
        glyph, style = TILE_ANIMS["water"].look(x, y, self.t)        # any cell, anywhere
        self.weather.draw(s)
        apply(s, [*self.weather.passes(), day_night(self.hour)], self.t)

self.weather.set("storm", intensity=1.5, fade=3)    # the rain thickens into a storm
```

The kinds are `clear`, `rain`, `storm`, `snow`, `blizzard`, `leaves`, `petals`, `embers`, `ash`
and `fog`. A storm's lightning comes as an `on_event("lightning")` with a flash in `passes()`,
and `"thunder"` follows a moment later. `TileAnim(glyphs, colors, speed, wave, flicker, bg)`
makes your own.

### Dialogue that types out, waves and shakes

```python
from hearthglyph.term.textfx import EffectText, draw_effects

line = EffectText("Hello, traveller! [wave]Welcome[/] to [bold #ffcf5a][pulse]Hearthstead[/][/]. "
                  "[pause=0.5][shake]Something's wrong in the deep...[/]",
                  cps=40, on_char=lambda ch: play("blip", volume=0.3))

def update(self, dt):
    line.update(dt)                    # types on, and moves the effects

def handle(self, ev):
    if ev == "enter":
        if line.done:
            self.next_line()
        else:
            line.skip()                # the first press finishes the typing

def draw(self, s):
    s.box(box)
    line.draw(s, box.x + 2, box.y + 1, width=box.w - 4, room=0)   # room=0: waves stay inside the box

draw_effects(s, 2, 0, "[bold #ff8c42][wave]EMBER ARENA[/][/]", self.t)   # a title, fully typed
```

The tags are `wave`, `shake`, `pulse` (`[pulse=#ff5a4a]` for a colour), `rainbow`, `scramble`,
`mark` (a highlighter stroke behind the words, `[mark=#2a5a2a]`), `shine`, `glow` (`[glow=#5a3a8a]`),
`pause=seconds` and `speed=factor`, mixed with style tags as usual. Letters move by whole
cells, so a wave drops letters into the row below a one-line title, or between lines drawn with
`spacing=2`; in a packed paragraph it ripples their brightness instead. Reduced motion keeps
the letters still. The engine's `say(...)` takes the same markup.

### Scanlines, a vignette, fog and the time of day

```python
from hearthglyph.term.post import Fog, GAMEBOY, Palette, Scanlines, Vignette, Wipe, apply, day_night

class Game(Scene):
    animated = True

    def __init__(self):
        self.hour = 17.0
        self.post = [Vignette(0.5), day_night(self.hour)]   # run over this scene after it's drawn

    def update(self, dt):
        self.hour = (self.hour + dt * 0.1) % 24               # a day goes by in four minutes
        self.post[1] = day_night(self.hour)

self.post.append(Fog(around=(px, py), radius=8))           # clear round the lantern, thick beyond
self.app.post = [Scanlines(0.3, flicker=0.05)]              # over everything, toasts too
apply(canvas, [Palette(GAMEBOY, dither=True)])              # a pixel canvas, four greens
transition(self.app, NextLevel(), "iris")                   # or "dither", "diamond"
```

On the screen, passes work in half-cell rows, the way half-block pixel art is drawn, so
scanlines fall between pixel rows and dithering is as fine as the pixels. `Wipe(kind,
progress)` covers the frame in a dithered pattern, to animate yourself. Reduced motion stops the
fog drifting and the scanlines flickering.

### See only what's in view, and remember the rest

```python
from hearthglyph.term.fov import Vision, fov, line_of_sight

def wall(x, y):
    return level[y][x] == "#"

vision = Vision(width, height)
vision.look(px, py, 8, wall)                          # after every move
vision.remember_visible(lambda x, y: level[y][x])     # what each cell looked like

for y in range(height):
    for x in range(width):
        ch = level[y][x] if vision.is_visible(x, y) else vision.recall(x, y)
        color = vision.tint("#c8b090", x, y)          # faded when only remembered
        if ch is not None and color is not None:
            s.text(x, y, ch, color)

torch = fov(gx, gy, 10, wall, width, height, cone=(facing, 70))   # a guard's torch, 70° wide
if (px, py) in torch:
    ...                                               # seen
```

Sight is symmetric: if the guard's cell is in yours, yours is in the guard's. `line_of_sight(a,
b, wall)` answers one pair. `vision.to_data()` goes in a save, and `vision.shade(canvas, cell=8)`
fades a pixel map the same way.

### Draw finer: four, six or eight pixels to a cell

```python
from hearthglyph.term import PixelCanvas, pixel_mode

c = PixelCanvas.for_cells(s.width, s.height, mode=pixel_mode())   # octants where the terminal draws them
c.fill("#14202e")
c.circle(c.width * 0.7, c.height * 0.3, 10, "#ffcf5a", fill=True)  # round, whatever the mode
c.polygon([(0, c.height), (c.width // 3, c.height // 3), (c.width * 2 // 3, c.height)], "#5a6a7a")
c.line(0, c.height - 1, c.width - 1, 0, "#ff8c42", width=2)
c.flood(1, 1, "#1a2a40")                                          # fill the area around a point
c.blit(4, 4, HEART, {"R": "#ff5a4a"}, scale=2)
c.draw(s)
```

`quadrant` is 2×2 pixels to a cell, `sextant` 2×3, `octant` 2×4 (square pixels, eight to a cell)
and `braille` dots 2×4; `half` is the 1×2 of the recipes above. A cell still has only two colours,
so a cell whose pixels hold more is split into its two most different groups. `pixel_mode()`
picks the finest the terminal draws well, and `HEARTHGLYPH_PIXELS=octant` (or any mode) overrides
it. The Colour tab of `hearthglyph showcase` shows each mode, to see which your font has.

### Draw a gauge or sparkline

```python
from hearthglyph.term import gauge, sparkline

gauge(s, 0, 0, 20, hp, max_hp, fill="green", label=f"{hp}/{max_hp}")
s.text(0, 1, sparkline(history, width=30), "#6fb8ff")
```

### A live line chart

```python
from hearthglyph.term import LineChart

self.cpu = LineChart(lo=0, hi=100, maxlen=600, title="CPU", unit="%")
self.app.every(1.0, lambda: self.cpu.push(read_cpu()))      # newest on the right
self.net = LineChart({"in": [], "out": []}, title="Network", unit=" kB/s")
self.net.push({"in": 120, "out": 80})
```

Lines are drawn with braille dots, two across and four down in each cell, so they're much
smoother than block characters. The scale fits what's on screen unless you fix `lo` and `hi`.

### A histogram

```python
from hearthglyph.term import Histogram, histogram

self.latency = Histogram(times_ms, title="Latency", unit="ms")   # .add(more) later
histogram(times_ms, bins=10)            # [(start, end, count), ...] without the widget
```

### Show key hints

```python
from hearthglyph.term import key_hints

key_hints(s, s.height - 1, [("↑↓", "move"), ("enter", "open"), ("q", "quit")])
```

---

## Widgets

### Tabs

```python
tabs = Tabs(["Overview", "Logs", "Settings"])

def draw(self, s):
    body = self.tabs.draw(s)          # draws the tab row, returns the area below it
    [self.draw_overview, self.draw_logs, self.draw_settings][self.tabs.index](body)
```

`ctrl+pagedown`/`ctrl+pageup` switch tabs, and so does clicking a title.

### Scroll a long area

```python
view = ScrollView()

def draw(self, s):
    self.view.draw(s, height=200, paint=lambda c: self.paint_everything(c))
```

`paint` draws into a surface 200 rows tall, and only the visible part is shown. The view scrolls
with the wheel, the arrows and page up/down. `view.scroll_to(y)` brings a row into view.

### Dropdowns over other widgets

Draw the `Select` normally, then call its overlay **last** so the open list covers everything:

```python
self.size.draw(row)
...
self.size.draw_overlay(s)        # or form.draw_overlays(s) for a whole form
```

### A shortcut that works anywhere

Handle it in your scene **before** passing the event to the focus group:

```python
def handle(self, ev):
    if ev == "ctrl+s":
        self.save()
        return True
    return self.focus.handle(ev)
```

### Progress inside an app

```python
bar = ProgressBar(total=len(files), label="Copying", unit="files")
bar.advance()                          # one more done
bar.draw(row)                          # shows the bar, percentage, rate and time left
```

### A text editor

```python
editor = TextArea(open("notes.txt").read(), line_numbers=True)
```

It supports arrows, home/end, page up/down, ctrl+arrow word jumps, the mouse, paste and undo
(`ctrl+z`). `editor.value` is the text.

Text is selected by dragging, double-clicking a word, triple-clicking a line, shift+clicking, or
holding shift with the moving keys; ctrl+l selects everything. Typing, pasting, backspace and
delete replace the selection. Wire up cut and copy yourself, as the app owns the clipboard:

```python
self.keymap.add("Cut", lambda: self.app.copy(editor.cut()), "ctrl+x")
self.keymap.add("Copy", lambda: self.app.copy(editor.copy()), "ctrl+g")   # g for grab: ctrl+c quits
```

Terminals can't send Cmd+C, and Ctrl+Shift+C arrives as Ctrl+C, so the notepad (`hearthglyph ui`)
copies with ctrl+g (or ctrl+insert) and selects all with ctrl+l, keeping ctrl+a and ctrl+e for
the start and end of a line.

`editor.selection` is `((row, col), (row, col))` or None, `editor.selected_text` its text, and
`editor.select((0, 4), (2, 0))` sets it. `TextInput` selects the same way, with `select(4, 9)`.

### Write your own widget

```python
from hearthglyph.term import Key, Widget


class Stars(Widget):
    can_focus = True

    def __init__(self, value=3):
        super().__init__()
        self.value = value

    def handle(self, ev):
        if isinstance(ev, Key) and ev in ("left", "right"):
            self.value = max(0, min(5, self.value + (1 if ev == "right" else -1)))
            return True
        return False

    def draw(self, s):
        super().draw(s)                  # remembers where it was drawn, for mouse hit-testing
        style = current_theme().accent if self.focused else None
        s.text(0, 0, "★" * self.value + "☆" * (5 - self.value), style)
```

It works in a `FocusGroup`, and it works as a form field because it has a `.value`.

---

### A command palette

```python
from hearthglyph.term import Command, open_palette

def commands(self):
    return [Command("Save", self.save, key="ctrl+s", group="File"),
            Command("Theme: frost", lambda: set_theme("frost"), group="View")]

# in handle():
if ev == "ctrl+p":
    open_palette(self.app, self.commands)      # pass the method: rebuilt on each open
```

With a keymap (next recipe) you don't need this: `app.keymap.standard()` makes `ctrl+p` list
every action, plus a scene's own `commands`.

### Keys people can change

```python
from hearthglyph.term import App, Keymap, Scene, run_action

class Editor(Scene):
    def __init__(self):
        self.keymap = Keymap.for_app("my-editor", name="Editor")    # remembered in the config folder
        self.keymap.add("Save", self.save, "ctrl+s", group="File")
        self.keymap.add("Next match", self.next_match, "n", "f3", group="Search", hint="find again")

app = App(Editor())
app.keymap.standard()                    # ? shows every key (and changes them), ctrl+p runs anything
```

An action's keys are listed in the `?` help and the palette, so they never drift apart. In the
help, enter gives the chosen action a new key, `ctrl+a` adds one, `ctrl+d` clears them and
`ctrl+r` puts the usual ones back; only the changes are saved.

Ctrl and Alt keys and function keys run their action before the scene sees them. Plain keys go
to the scene first and run an action only if the scene didn't use them, so typing into a text
box never sets one off. Actions in `app.keymap` work in every scene except dialogs.

An action is the one place a command lives, so give it everything menus and toolbars need:

```python
self.keymap.add("Save", self.save, "ctrl+s", group="File", icon="💾",
                when=lambda: self.dirty)                       # greyed out until there's a change
self.keymap.add("Show grid", self.toggle_grid, "g", group="View",
                checked=lambda: self.grid)                     # ticked while it's on
self.keymap.add("Zoom 100%", lambda: self.zoom(1), id="view.zoom-1", group="View",
                checked=lambda: self.scale == 1, radio=True)   # one of several: ● or ○
self.keymap.enable("file.save", False)                         # off everywhere at once
run_action(self.app, "view.zoom-1")                            # what a menu item or button does
```

The palette and the key help show the icon and the tick, and the menu bar, right-click
menus and toolbars do the same.

### Your program in other languages

Write the words in your own language, straight in the code. A *words file* for another language
lists them, each followed by `= ` and its translation, and while that language is in use the
toolkit shows the translation wherever the words are drawn whole: text on a surface, menu items
and hints, key hints, box and panel titles, dialogs and toasts.

```
language: es
Save
= Guardar
Level {n}
= Nivel {n}
```

```python
from hearthglyph.term import set_language, tr
from hearthglyph.term.words import collect_words, words_text

set_language("es", "words/es.words")          # "" goes back to the words as written
title = tr("Level {n}", n=3)                    # words put together from values: tr() and {}

found = collect_words(["mygame"])               # every word the program shows, by file
text = words_text(found, "fr")                  # a French words file to fill in
```

Words built with an f-string can't be found where they're drawn: write them with `tr()` and a
`{name}` to fill in. A setting's values or other words put together elsewhere can be listed
with `known("slow", "fast")`, so `collect_words` finds them. A word with no translation (or a
bare `=`) shows as written, and with no language set nothing is looked up at all.
`hearthglyph translate words es` does the same for hearthglyph's own games: Options → Language
switches them.

### A menu bar and right-click menus

```python
from hearthglyph.term.menubar import Dropdown, Entry, MenuBar, open_context_menu

class Editor(Scene):
    def __init__(self):
        self.keymap = Keymap(name="Editor")
        self.keymap.add("Save", self.save, "ctrl+s", id="file.save", icon="↓", when=self.dirty)
        self.keymap.add("Show grid", self.grid, "g", id="view.grid", checked=lambda: self.show_grid)
        self.menubar = MenuBar([
            Dropdown("&File", ["file.save", "-", Entry("Quit", self.app_quit, key="Ctrl+Q")]),
            Dropdown("&View", ["view.grid", Dropdown("Zoom", ["view.zoom-1", "view.zoom-2"])]),
        ])

    def handle(self, ev):
        if self.menubar.handle(ev, self.app):          # F10, a click on a title, or Alt+F / Alt+V
            return True
        if isinstance(ev, Mouse) and ev.button == "right" and ev.action == "press":
            open_context_menu(self.app, ["edit.cut", "edit.copy", "edit.paste"], ev.x, ev.y)
            return True

    def draw(self, s):
        self.menubar.draw(s.sub(0, 0, s.width, 1))
```

Menu items are action ids, so a menu shows each action's label, keys, icon and tick, and
greys it out when the action is off; `Entry` is for one-off items and `"-"` draws a line.
While a menu is open, ↑↓ move, → opens a submenu or the next menu, a letter runs the item it
starts, and a click outside closes it.

### A toolbar, a status bar and tooltips

```python
from hearthglyph.term.toolbar import Section, StatusBar, Tool, Toolbar, Tooltip

self.toolbar = Toolbar(["file.new", "file.save", "|", "view.grid", "|", "view.zoom-1", "view.zoom-2",
                        Tool("?", self.help, "Help", tip="what everything does")], focus_keys=("f6",))
self.status = StatusBar([
    Section(lambda: self.message),                                      # takes the room left
    Section(lambda: f"Ln {self.row + 1}", width=10, align="right", tip="where the cursor is"),
    Section(lambda: self.theme, width=8, on_click=self.next_theme, tip="click for the next theme"),
])
self.tips = Tooltip()

def handle(self, ev):
    if self.toolbar.handle(ev, self.app) or self.status.handle(ev):
        return True

def update(self, dt):
    if self.tips.update(dt, self.toolbar.tip() or self.status.tip()):
        self.app.dirty = True                         # a tooltip came or went

def draw(self, s):
    self.toolbar.draw(s.sub(0, 1, s.width, 1))
    self.status.draw(s.sub(0, s.height - 1, s.width, 1))
    self.tips.draw(s)                                 # last, over everything
```

Buttons named by action id take the action's icon, tooltip (label, key and hint) and
enabled state; toggles and radio choices show pressed while ticked. With `focus_keys`, that
key puts the keyboard on the toolbar: ←→ move, enter presses, esc leaves, and the tooltip
shows at once.

### Windows inside an app

```python
from hearthglyph.term.windows import Desktop, Window

self.desk = Desktop()
notes = self.desk.add(Window("Notes", TextArea(text), x=2, y=1, w=40, h=12,
                             on_close=lambda w: not self.unsaved))     # False keeps it open
self.desk.add(Window(lambda: f"Log ({len(self.lines)})", LogView(), x=20, y=6, w=50, h=10))

self.keymap.add("Next window", self.desk.next, "f7")
self.keymap.add("Tile", self.desk.tile)
self.keymap.add("Move with keys", self.desk.move_mode, "f4")   # arrows, shift+arrows, enter

def handle(self, ev):
    return self.desk.handle(ev)

def draw(self, s):
    self.desk.draw(s.sub(0, 1, s.width, s.height - 2))
```

Drag a window by its title, resize it by the ◢ in its corner, and use the ─ □ × buttons to
minimise (to a taskbar along the bottom), maximise or close it. The window on top has the
keys, and only its widget is `focused`. `desk.minimise()`, `maximise()`, `close()` and
`cascade()` work on the focused window or one you pass.

### Numbers, suggestions, toggles and folds

```python
from hearthglyph.term import Accordion, Breadcrumbs, ComboBox, FocusGroup, MultiSelect, NumberBox, ToggleGroup

wick = NumberBox(2.5, low=0, high=10, step=0.5, decimals=1, unit="cm")    # ↑↓, wheel, − +, or type it
town = ComboBox(TOWNS, placeholder="type a town…", free=False)            # suggests as you type
jobs = MultiSelect(["trim wicks", "fill oil", "clean glass"], values=["fill oil"])
flame = ToggleGroup(["Low", "Mid", "High"], value="Mid")                    # one at a time
style = ToggleGroup(["Bold", "Italic", "Underline"], multiple=True)         # any number
where = Breadcrumbs(["Road", "Hearthstead", "Bridge"], on_pick=self.go_back)
help = Accordion([("Keys", KEYS_TEXT), ("Mouse", MOUSE_TEXT)], single=True)
self.group = FocusGroup(wick, town, jobs, flame, style, where, help)      # tab between them

def draw(self, s):
    ...                                    # draw each into its place
    self.group.draw_overlays(s)            # last: the town suggestions over everything
```

Each has `value` (`jobs.value` is a list, `style.value` too) and `on_change`, like the other
controls, and works in a `Form`. `where.push("North post")` goes a step further, and the
breadcrumbs give way to … at the left when they don't fit.

### Menus and a toolbar from a command list

A scene that already lists its commands for the palette gets a menu bar, a toolbar and
right-click menus from the same list, one menu per `group`:

```python
from hearthglyph.term.chrome import Chrome

self.chrome = Chrome(self.commands, order=["File", "Edit", "View"],
                     tools=[("Save", "↓"), "|", ("Undo", "↶"), ("Redo", "↷")],
                     context=lambda x, y: self.chrome.entries("Edit"))

def handle(self, ev):
    if self.chrome.handle(ev, self.app):
        return True
    ...

def draw(self, s):
    s = self.chrome.draw(s)          # the bars on top; lay the rest out in what's left
    ...
    self.chrome.draw_tips()
```

It's all worked out again as it's drawn, so a command named "Undo paint" or greyed out with
`enabled=False` shows that way in the menu and on the toolbar. `context(x, y)` returning None
lets a right-click through to the widgets, and `hide=[...]` keeps a long group off the bar
(it stays in the palette). The map, level, sprite and FX editors are built this way. Give the
scene `mouse_moves = True` so the toolbar's tooltips follow the mouse.

### Drag and drop

```python
from hearthglyph.term import DragDrop, SortableList, TextArea

todo = SortableList(["trim the wicks", "fill the oil"], group="board")   # same group: cards move
done = SortableList([], group="board", empty="drop cards here")         # between them
notes = TextArea("")                                                    # takes dragged text
self.dnd = DragDrop([todo, done, notes], on_drop=lambda data, target: self.app.toast(data.label))

def handle(self, ev):
    if self.dnd.handle(ev):        # first: once a drag starts, it takes the mouse
        return True
    ...

def draw(self, s):
    ...
    self.dnd.draw(s)               # last: the dragged thing follows the mouse
```

A press becomes a drag once the mouse moves two cells (or a row), so clicks still work, and
escape cancels it. Lists open a gap where the card will land; shift+↑↓ (or `[` `]`) reorders
with the keys. Selected text in a `TextArea` drags too: within the editor it moves, into
another editor or a `TextInput` it's copied.

Your own widgets take part with up to four methods: `drag_from(x, y)` returns a
`DragData(kind, value, label, effect="move")` or None, `drop_accepts(data)` and `drop(data, x,
y)` take one, and `drag_done(data, target)` lets the source give up what moved. While a drop
would land, `widget.drop_hover` is `(data, x, y)`, for drawing where.

Terminals can't pass on files dragged from the desktop; they paste the paths instead.
`dropped_paths(ev.text)` on a `Paste` gives them back as `Path`s (or None for ordinary text):

```python
if isinstance(ev, Paste) and (paths := dropped_paths(ev.text)):
    for path in paths:
        self.open(path)
```

### Show Python logging in the app

```python
self.log = LogViewer()
self.log.capture_logging(self.app, "myapp", level="DEBUG")   # from on_enter
logging.getLogger("myapp.db").warning("slow query")          # shows up, coloured by level
```

Records logged from other threads arrive on the app's thread, and the handler is removed when
the app closes.

### Let people pick a file

```python
from hearthglyph.term import pick_file

pick_file(self.app, "~/Documents", patterns=["*.md"], on_pick=self.open)
pick_file(self.app, mode="save", name="report.txt", on_pick=self.save_as)
pick_file(self.app, mode="folder", on_pick=self.use_folder)
```

### Show Markdown

```python
from hearthglyph.term import Markdown

self.doc = Markdown(Path("README.md").read_text(), on_link=self.app.toast)
self.doc.draw(panel(s, None, "Readme"))      # ↑↓, pageup/pagedown, ] and [ for headings
```

### Show highlighted code

```python
from hearthglyph.term import CodeView

self.code = CodeView(Path("app.py").read_text(), path="app.py")   # python, json, toml, ini, shell
self.code.goto(41)                                                 # line 42, scrolled into view
```

### Pick a date

```python
import datetime as dt
from hearthglyph.term import DatePicker

self.cal = DatePicker(min_date=dt.date.today(), on_select=self.book)
self.cal.draw(s.sub(0, 0, DatePicker.WIDTH, DatePicker.HEIGHT))
```

### Ask for a line of text

```python
from hearthglyph.term import ask_text

ask_text(self.app, "Rename", "New name", self.rename, value=self.name,
         validate=lambda v: None if v.strip() else (_ for _ in ()).throw(HearthValueError("can't be empty")))
```

### An editable grid

```python
from hearthglyph.term import GridEditor

self.grid = GridEditor(40, 20, fill=" ", render=lambda v, x, y: (v, None))
self.grid.brush = "#"                    # space paints, r rectangle, f fill, i pick up, ctrl+z undo
```

See [tutorial 14](tutorials/14-maps.md) for the map editor built on it.

---

## Data

### A CSV or JSON file as a table

```python
from hearthglyph.term import table_for

self.table = table_for("access.csv")     # or .tsv, .json, .jsonl, CSV text, or a list of dicts
```

Columns are sized to what's in them, and columns that hold only numbers are right-aligned and
sort as numbers. For the rows themselves, `read_csv(path)` and `read_records(data)` give
`(column names, rows)`.

### A table with lots of rows

`Table` copes with hundreds of thousands of rows: it draws only what's on screen, typing more of a
filter narrows the last result, and rows added to a sorted table go straight to their place.

```python
self.table.extend(new_rows)              # or .append(row) as each one arrives
self.table.filter("404")                 # case-insensitive, across every column
self.table.sort_by("bytes")              # again to reverse
```

### Explore JSON

```python
from hearthglyph.term import JsonView

self.view = JsonView(data)               # opens as you go; big lists a few hundred items at a time
self.view.find("admin")                  # select the next key or value containing it
self.view.path                           # '$.users[3].roles[1]'
```

### Follow a log file

```python
from hearthglyph.term import LogViewer

self.log = LogViewer()
self.log.follow(self.app, "/var/log/app.log")   # like tail -f, from on_enter
self.log.set_filter("timeout", min_level="warn")
```

Lines are coloured by level. Scrolling up stops following, and `end` picks it up again. Log
rotation, truncation and a file that disappears and comes back are all handled; for the lines
alone, without the widget, use `follow_file(app, path, on_lines)`.

### Look at bytes

```python
from hearthglyph.term import HexView

self.hex = HexView("firmware.bin")       # or bytes; files are read a page at a time
self.hex.find("de ad be ef")             # hex with spaces, or text
self.hex.describe()                      # '0x1f0  41 'A'  65  0b01000001'
```

### Run a command and watch its output

```python
from hearthglyph.term import ProcessPanel

self.build = ProcessPanel(["make", "test"])
self.build.start(self.app)               # from on_enter; r reruns, c cancels
```

The status line shows the time while it runs, then the exit code; error output is red. For
the output alone, without the panel:

```python
from hearthglyph.term import run_command

proc = run_command(self.app, ["ping", "-c", "3", "example.org"],
                   on_line=lambda stream, text: self.log.add(text, stream),
                   on_exit=lambda p: self.app.toast(f"exit {p.returncode}"))
proc.cancel()                            # asks it to stop, then makes it, children included
```

A program that can't start doesn't raise: its `state` is `"failed"` and `error` says why.
Anything still running when the app closes is stopped.

Many programs hold their output back when it isn't going to a terminal, so it arrives in bursts
or only at the end. Python programs are told not to; for others, on macOS and Linux, add
`pty=True` and the command runs in a pseudo-terminal, writing line by line as it would in a real
one (output and errors then arrive together).

### Rerun a command every few seconds

```python
self.disk = ProcessPanel(["df", "-h"], every=2)     # like watch -d: changes are highlighted
```

### Run several commands at once

```python
from hearthglyph.term import Jobs, JobsPanel

jobs = Jobs(self.app, limit=4, on_done=lambda j: self.app.toast(str(j.counts())))
for host in hosts:
    jobs.add(["ping", "-c", "1", host], name=host)
self.panel = JobsPanel(jobs)             # a table of jobs, and the chosen one's output
```

### A log as columns

```python
from hearthglyph.term import RecordView

self.view = RecordView.from_log("/var/log/nginx/access.log", app=self.app)
```

The format is worked out from the lines: web server access logs (nginx and Apache), syslog, JSON
Lines and `key=value` logs. For anything else, give a regular expression with named groups:

```python
self.view = RecordView.from_log("app.log", r"(?P<time>\S+ \S+) (?P<level>\w+) (?P<message>.*)", app=self.app)
```

In the view, `/` filters, `=` and `-` keep or drop rows like the current cell, `i` shows a
summary of the current column, `x` hides a column, `y` copies the row and `e` exports. For the
records without the widget, `parse_log(lines)` and `read_log(path)` give `(columns, rows)`.

### Filter rows

```python
from hearthglyph.term import compile_query

keep = compile_query('status >= 400 and path ~ "/admin"', columns)
errors = [r for r in rows if keep(r)]
```

Numbers compare as numbers and times as times (`time >= "2024-10-10 13:00"`); `~` is a regular
expression, `*` matches anything in `path = /api/*`, a word on its own is searched for anywhere in
the row, and `and`, `or`, `not` and brackets combine them. A mistake raises `QueryError`, with
`position` pointing at it and, for a misspelt column, the name you probably meant.

### Summarise a column

```python
from hearthglyph.term.logs import numeric_summary, per_interval, top_values

top_values(rows, "ip", 5)                # [('10.0.0.5', 812), ...]
numeric_summary(rows, "bytes")           # count, sum, min, max, mean, median, p95
per_interval(rows, "time", 60)           # events per minute, empty minutes included
```

### Export rows

```python
from hearthglyph.term.logs import export, to_csv

export(rows, ["time", "status", "path"], "errors.csv")   # or .json, or .jsonl
text = to_csv(rows, columns)
```

### Compare two texts

```python
from hearthglyph.term import DiffView

self.diff = DiffView(Path("old.conf").read_text(), Path("new.conf").read_text(),
                     old_name="old.conf", new_name="new.conf")
```

Side by side when the screen is wide enough, one above the other otherwise (`s` switches), with
the changed characters in a line highlighted. `n` and `N` jump between changes, `a` shows every
line and `w` ignores changes in spacing. Without the widget, `diff_lines(old, new)` gives the
hunks and `unified(old, new)` the text `diff -u` would print.

### Compare two JSON values

```python
from hearthglyph.term import diff_json

for change in diff_json(old, new, key="id"):
    print(change)                        # ~ $.users[id=2].name: "Ann" → "Anne"
```

Objects are compared key by key. Lists are compared by position, or, with `key=`, by a field that
identifies their items, so inserting one doesn't make every later one look changed. Passing two
JSON values to `DiffView` shows them as indented JSON with sorted keys.

### Copy to the clipboard

```python
self.app.copy(text)                      # also kept in self.app.clipboard
```

This asks the terminal to do it (OSC 52), which works over SSH too. Most modern terminals accept
it; tmux needs `set -g set-clipboard on`. macOS Terminal ignores it, so on a Mac (when not over
SSH) the text goes through `pbcopy` as well.

---

## Scripts

### A live status line

```python
from hearthglyph.term.tools import Live

with Live() as live:
    for i, job in enumerate(jobs):
        live.update(lambda s: s.markup(0, 0, f"[bold]{i}/{len(jobs)}[/] {job.name}"))
        job.run()
```

### A form for a command-line tool

```python
import argparse
from hearthglyph.term import ask_args

parser = argparse.ArgumentParser(prog="backup", description="Copy a folder somewhere safe.")
parser.add_argument("source")
parser.add_argument("--to", required=True)
parser.add_argument("--dry-run", action="store_true")
args = ask_args(parser)                  # with arguments: parsed as usual; with none: a form
if args is None:
    raise SystemExit("cancelled")
```

Flags become checkboxes, `choices` a dropdown and everything else a text box, filled in with
the defaults and checked with each argument's own `type`. Arguments that take several values
are typed with spaces between them. `form_for(parser, on_submit)` gives the form alone, to put
in your own screen.

### Remember how the app was left

```python
from hearthglyph.term import Layouts

self.layouts = Layouts.for_app("my-tool").attach(self.app)     # saved when the app closes
self.layouts.remember("main split", self.split)
self.layouts.remember("results", self.table)
self.layouts["last folder"] = str(folder)                       # small values of your own
```

Split sizes, the chosen tab, a table's sort and filter, a log's filter and level, a record
view's filter and columns, and a diff's view options are all remembered. A widget of your own
can join in by having `layout_state()` and `restore_layout(state)`.

### Look at any file

```sh
hearthglyph view access.log              # records in columns: / filters, i summarises
hearthglyph view data.json               # a table if it's a list of objects, otherwise a tree
hearthglyph view app.log --follow        # like tail -f, coloured by level
hearthglyph view old.yaml new.yaml       # what changed
hearthglyph view                         # choose a file first
```

`v` switches to another way of looking at the same file (a JSON list as a table, a tree or text;
anything as hex). From Python, `view("access.log")` does the same, and `ViewScene(path)` is the
screen on its own.

### Start a new project

```sh
hearthglyph new my-app                   # a task list: table, keys, palette, saving, layout
hearthglyph new my-tool --template tool  # argparse form, background scan, filterable table
cd my-tool && python tool.py && pytest
```

Each comes with a test that drives it headless, and a README with the line for recording a GIF.

### Decode something

```sh
hearthglyph decode                                   # the workbench: input, recipe, each step's output
pbpaste | hearthglyph decode --magic                 # work out the layers and print the result
hearthglyph decode blob.txt --recipe "from_base64 | xor key=5a key_format=hex | gunzip"
hearthglyph decode --text 1700000000 --recipe timestamp
hearthglyph decode --list                            # every operation and its settings
```

In the workbench, `ctrl+g` works out a recipe, `a` adds a step, enter changes its settings,
space switches it off, and choosing a step shows what it made: text, or hex when it isn't text.
Recipes are saved by name (`ctrl+s`, `ctrl+o`). From Python:

```python
from hearthglyph.bench.decode import Recipe, magic

Recipe.parse("from_base64 | gunzip").run(data).output
magic(data).recipe.text()                # 'from_base64 | inflate | from_hex'
```

JWTs are decoded but never verified, and say so. Magic only tries decoders the input could fit,
keeps an XOR guess only if it reads like language, and leaves random-looking data alone.

### Check a suspicious link

```sh
hearthglyph url "hxxps://paypa1[.]com[.]account-verify[.]top/login"   # the screen (ctrl+n: network checks)
hearthglyph url "https://example.com/x" --network                     # DNS, certificate, redirects, age
hearthglyph url inbox.eml --format markdown > report.md               # every URL in a file
hearthglyph url urls.txt --own contoso.com,contoso.net --format csv   # lookalikes of yours count most
```

By default it never visits the link or looks anything up. It takes the address apart and undoes
the usual disguises:
- the real host behind `user@host`;
- an IP written as one big number, or in hex;
- percent-encoded names, and look-alike letters from other alphabets;
- addresses hidden inside the query string.

It compares the name with well-known sites and with your own domains, then adds up the warning
signs: each one has points and a reason.

The network checks run only when you ask (`--network`, or `ctrl+n` after a confirmation):
- they look up the name;
- they read the TLS certificate, even an untrusted one, and say why it isn't trusted;
- they follow the redirects one at a time, with no cookies and no scripts, reading only the
  start of each page;
- they ask the registry (RDAP, then WHOIS) when the domain was registered.

Addresses inside your own network are never visited unless you add `--allow-private`. From
Python:

```python
from hearthglyph.bench.url import assess
from hearthglyph.bench.netcheck import check

a = assess(url, own=["contoso.com"])
a.score, a.verdict, [str(s) for s in a.signs]
check(a).lines()                          # only when you mean to contact the site
```

The list of domain endings is compact. For exact answers on rare endings, download the Public
Suffix List and call `load_suffixes(path)`.

### Defang a whole message

```sh
hearthglyph url email.txt --defang > safe.txt      # URLs, domains, IPs and emails, the rest untouched
hearthglyph url safe.txt --refang                  # and back
pbpaste | hearthglyph url --indicators             # list what's in it, by kind
```

`defang_text(text)` and `extract_indicators(text)` do the same from Python. File names like
`setup.py` and `README.md` are left alone.

### Try an HTTP request

```sh
hearthglyph http                          # starts with two example requests
hearthglyph http api.http                 # a file of requests
hearthglyph http https://example.com/health --send --include      # print the response, like curl -i
hearthglyph http api.http --send --pick "Make one" --format json  # one named request, as JSON
```

Requests are plain text, in the `.http` shape VS Code's REST Client and JetBrains use. Requests
are separated by `###` lines, and `@name = value` fills in `{{name}}`:

```http
@host = https://api.example.com

### List items
GET {{host}}/items?limit=5
Accept: application/json

### Make one
POST {{host}}/items
Content-Type: application/json

{"name": "kindle"}
```

On the screen:
- `ctrl+r` sends the request the cursor is in;
- the response shows its body (JSON indented), headers, redirects and a timing bar (DNS,
  connect, TLS, wait, download);
- `ctrl+t` copies the request as a curl command, and `ctrl+u` pastes one in;
- `ctrl+g` lists what you've sent before.

From Python:

```python
from hearthglyph.bench.http import parse_requests, send, from_curl

r = send(parse_requests(text)[0])
r.status, r.timing, r.json()
```

### Require a terminal

```python
from hearthglyph.term import Terminal

Terminal().require_tty()     # raises NotATerminalError with a helpful hint when piped
```

### Handle escape in prompts

```python
from hearthglyph.errors import CancelledError

try:
    name = prompt("Name")
except CancelledError:
    print("Cancelled.")
    raise SystemExit(1)
```

---

## Errors

### Catch everything hearthglyph raises

```python
from hearthglyph.errors import HearthglyphException

try:
    App(scene).run()
except HearthglyphException as err:
    print(err.describe())
```

### Convert errors at a boundary

```python
from hearthglyph.errors import converting

with converting("couldn't load the save file", path=path):
    data = json.loads(Path(path).read_text())
```

A `FileNotFoundError` comes out as a `HearthOSError` and a `JSONDecodeError` as a
`HearthValueError`, each with the original as `.cause`.

### Validate several things at once

```python
from hearthglyph.errors import ErrorCollector

with ErrorCollector("config is invalid") as errors:
    for key in ("host", "port", "user"):
        with errors.check(key):
            validate(key, config.get(key))
# raises one HearthErrorGroup listing every bad key
```

---

## Games

### Launch one card game

```sh
hearthglyph cards holdem
```

```python
from hearthglyph.cards import ui
ui.run("klondike")
```

### A new card game in a few lines

See [tutorial 7](tutorials/07-card-game.md). In short:

```python
g = GameBuilder("Snap", key="snap").players(2).hands("all").pile("table")
# ... @g.move(...) and @effect, @g.end_when ...
register(g.build())
```

### Deterministic deals

```python
st = game.new_game(game.make_players("You", 3), seed=42)
```

The same seed always gives the same deal, and the same play from there gives the same game.

### Generate a dungeon

```python
import random
from hearthglyph.realm import bsp_dungeon, cave

d = bsp_dungeon(80, 40, random.Random(7))      # rooms joined by corridors
c = cave(60, 30, random.Random(7))             # organic caves
print(len(d.rooms), d.start, d.exit)
```

### Your own money and a shop

What a game calls its money is a `Currency` on the party; every reward, price and message uses
it. A shop is a list of what it sells, each item optionally held back until a quest is done.

```python
from hearthglyph.realm import Currency, Party, make_hero, shop
from hearthglyph.realm.shops import buy, sell

shells = Currency("shells", "shell", "◎", "#cfe8ff")
party = Party([make_hero("Ren", "rogue")], currency=shells)
party.money = 100

stall = shop("harbour", "Harbour Stall", "Old Ness", "Fresh off the boats.",
             ["potion", "antidote", ("hi_potion", "marsh")])   # hi-potions once the "marsh" quest is done
buy(party, stall, "potion")     # (True, "Bought Potion for 30 shells.")
sell(party, stall, "potion")    # (True, "Sold Potion for 15 shells.")
```

Give a person the shop with `npc(..., shop="harbour")`, and `ShopScene` (in
`hearthglyph.realm.ui`) is the screen for it.

### A steady game loop

Run the logic in fixed steps and draw between them, so the game is the same at any frame rate
(see [the game engine](ENGINE.md#the-game-loop)):

```python
from hearthglyph.engine import GameScene

class Runner(GameScene):
    rate = 60
    def __init__(self):
        self.pos = self.smooth(0.0, 5.0)
    def fixed_update(self, dt):          # always 1/60 s
        self.pos.move(12 * dt, 0)
    def draw(self, s):
        x, y = self.pos.at(self.alpha)
        s.text(round(x), round(y), "@")
```

### Know which keys are held

In a game scene, `self.keys` each step (see [held keys](ENGINE.md#held-keys)):

```python
def fixed_update(self, dt):
    self.vx = 8 * self.keys.axis("left", "right")
    if self.keys.tapped("space"):
        self.jump()
```

Anywhere else, `app.held.is_held("right")` and `app.held.held_for("space")`. Real releases come
from kitty, Ghostty, WezTerm, iTerm2, foot and Windows; elsewhere a key is held until it stops
repeating.

### Follow the hero with a camera

```python
from hearthglyph.engine import Camera

self.camera = Camera(self.hero, deadzone=(10, 4), bounds=Camera.bounds_of(tiles))
# each step, after the world moves:
self.camera.update(dt)
# when drawing:
origin = self.camera.origin(self.alpha, s)
tiles.draw(s, origin)
self.world.draw(s, self.alpha, origin=origin)
```

See [cameras](ENGINE.md#cameras) for pans, shake, parallax and split screen.

### An animated hero

```python
from hearthglyph.engine.sample import kindle

hero = world.spawn(Position(2, 4), Box(4, 3), Body(), Velocity(), kindle(on_event=on_event))
hero[Animation].trigger("attack")     # on_event(hero, "hit") when the blade lands
hero[Animation].unequip("helmet")
```

It runs, jumps, falls and stands by itself, from its velocity and body. See
[animation](ENGINE.md#animation) to make your own clips, rules and layers.

### See what the game is doing

```python
from hearthglyph.engine import DevOverlay, HotReload, TimeControls

def on_enter(self):
    DevOverlay(world=self.world, camera=self.camera, scene=self).attach(self.app)   # F3, F4
    TimeControls(self).attach(self.app)            # F5 pause, F6 step, F7/F8 slower/faster
    HotReload().attach(self.app).tiles(self.physics.tiles, "level.txt")
```

F3 shows frame rate, redraws, logic steps and system times; F4 outlines entity boxes; F5 to F9
pause, step and change the speed; saving
`level.txt` changes the level in the running game. See [developer tools](ENGINE.md#developer-tools).

### A cutscene

```python
from hearthglyph.engine import Director, walk_to, say, wait

def opening(d):
    yield walk_to(hero, 16)
    yield say("Halt! Who goes there?", who=warden)    # until director.advance()
    yield wait(0.5)

director = Director().attach(world)
director.start(opening, name="cutscene")
```

Draw the speech with `director.draw_speech(s, origin)` and call `director.advance()` on a key.
See [scripted sequences](ENGINE.md#scripted-sequences) for pans, events, timers and boss patterns.

### Replay a run

```python
replay = scene.record()
# ... later
scene.stop_recording().save("run.replay")

again = MyGame()
again.play(Replay.load("run.replay"))     # plays back exactly
```

Use `self.keys` for input and `self.rng` for random numbers, and it replays the same. See
[replays and ghosts](ENGINE.md#replays-and-ghosts) for checking and for ghosts of a best run.

### Controls players can change

```python
from hearthglyph.engine import Controls, GameSettings, SettingsScene

controls = Controls("my-game", {"jump": ["up", "space"], "attack": ["x"]})
act = controls.read(self.keys)            # in fixed_update
if act.tapped("jump"): ...
app.push(SettingsScene(GameSettings(), controls))   # the menu, with rebinding
```

See [settings, controls and achievements](ENGINE.md#settings-controls-and-achievements).

---

## Testing

### Snapshot test an app

```python
def test_title():
    app = App(TitleScene(), headless=(80, 24))
    assert "hearthglyph" in app.step()
```

### Drive an app in a test

```python
def test_save_flow(pilot, snapshot):          # fixtures from hearthglyph's pytest plugin
    p = pilot(MyApp(), size=(80, 24))
    p.press("ctrl+s").type("notes.md").press("enter")
    assert "Saved" in p.screen
    snapshot(p)                               # pytest --snapshot-update to (re)create it
```

### Save a screenshot

```python
Path("shot.svg").write_text(app.screenshot(title="My app"))
Path("shot.html").write_text(app.screenshot("html"))
```

The SVG includes a window frame and draws borders and block characters as shapes, so it looks the
same whatever fonts the viewer has.

### Record a demo

```sh
hearthglyph showcase --record demo.cast                  # use it, quit: saved
hearthglyph my_app.py --record demo.gif                  # your own program (GIFs need hearthglyph[gif])
hearthglyph chase --record chase.gif --headless 80x24 --keys "enter wait:2 enter left up wait:1"
hearthglyph play demo.cast                               # watch it back
```

From code: `app.record("demo.gif")` before `app.run()`, or
`record_script(scene, "demo.gif", "ctrl+p type:reader enter wait:2")` with no terminal at all.
