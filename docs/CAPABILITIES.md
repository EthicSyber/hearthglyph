# What hearthglyph can do

Everything in one place: the toolkit, the pictures and motion, the games, the editors and the
workbenches, with a GIF or screenshot of each. The [README](../README.md) is the short tour;
[docs](README.md) has the guides and the reference.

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

## The menu

`hearthglyph` without anything else opens a menu of all of it: **Games** (card games, Lady Talos, Ember games and RPG), **Editors**, **Net tools** and **Demos**.
Enter opens a group or what's chosen, and escape goes back to where you were. Start typing to find something by name, whichever group it's in: `duel`,
`firewall`, `klondike`. When you leave an editor or a net tool, the menu is there again. Each also opens by its own name, such as `hearthglyph scan`;
`hearthglyph --help` and [CLI.md](CLI.md) list them.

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

![A form with every problem reported](images/showcase-form.svg)

Press ctrl+p anywhere in the showcase for the command palette:

![The command palette finding the Reader tab, then a theme](images/palette.gif)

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

![Rain, a storm and a blizzard over animated water, torches and lava](images/weather.gif)

`hearthglyph.term.cyber` has the cyber looks: digital rain (half-width katakana, hex or binary,
in green, amber, ice or violet, lighting up a message where it passes), glitches that tear rows,
split colours red and cyan and corrupt blocks, holograms with rolling interference, neon signs
and frames with a halo and a dead letter, HUD brackets and a radar sweep, a boot log and a
hacker typer. `[glitch]` does it to text, the `cyber` theme dresses the widgets in neon, and
`hearthglyph cyber` shows them all.

![Digital rain, neon signs and a HUD in the cyber gallery](images/cyber.gif)

`hearthglyph.term.retro` draws synthwave (a striped sun, wire mountains and a grid floor
scrolling to the horizon) and the demoscene's classics, a starfield with warp streaks, a
tunnel, plasma, fire and a rotozoomer, into a pixel canvas in any mode. `hearthglyph retro`
shows them all, and `m` switches the pixel mode to compare.

![Synthwave, warp, plasma and fire in the retro gallery](images/retro.gif)

`hearthglyph.term.steampunk` has brass gears that mesh (their teeth interlock and they turn
at the speeds their teeth set), steam, pressure gauges whose needles swing, tremble and redline,
pendulums, riveted panels and Victorian frames, Nixie tubes, a split-flap departures board, a
telegraph tape in Morse, gaslight and sepia passes, airships, parchment and blueprint paper,
and a `brass` theme. `hearthglyph steampunk` puts them in a workshop, a station, the sky, a
blueprint and a parlour.

![Meshed gears, gauges and a pendulum in the workshop, then the station board and airships](images/steampunk.gif)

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

![The notepad's menus, then a card dragged across the task board](images/ui.gif)

`hearthglyph.term.bigtext` writes big text in two pixel fonts (bold 5×7 and small 3×5) for
title screens, scores and announcers: gradients, outlines, shadows, a wave and a shine, on a
pixel canvas or straight onto the screen. An `Announcer` slams calls like "ROUND 1" and
"FIGHT!" onto the screen one after another. `hearthglyph bigtext` shows it all and draws
whatever you type.

![ROUND 1 and FIGHT! slammed onto the screen by the announcer](images/bigtext.gif)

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
looking up and down. Walking climbs steps, slides along walls and falls off ledges. Doors open and close, lifts carry you up, and rooms can greet you as you walk in. A grid of
characters becomes a level too, which makes it a raycaster as well. `hearthglyph sectors` walks
round a keep and a dungeon. Dungeons can be drawn as text (walls, water, doors, keys, lifts,
torches, the way out) and played with `hearthglyph dungeon`, and `hearthglyph dungeonedit` paints
them from above with the view from inside beside the map, built again as you paint.

![Across the keep's hall, up the steps to the landing, then into the dungeon](images/sectors.gif)

`hearthglyph.engine.render3d` is true 3D: meshes of coloured faces drawn as triangles with a
depth buffer, so shapes can turn any way, pass through each other and be looked at from
anywhere, above and below included. Faces are shaded flat or smoothly by far-off lights and by lamps,
wear textures in true perspective, and fade into fog. `hearthglyph.engine.mesh3d` has the shapes
(boxes, the regular solids, spheres, rings, cylinders, cones, land from noise) and makes your
own; `hearthglyph 3d` spins them, sends lamps round a dark hall and flies over hills.
`hearthglyph.engine.model3d` puts meshes together into models with moving parts, in OBJ files
other 3D programs can open, and plays their animations; `hearthglyph models` shows them.
`hearthglyph.engine.world3d` makes places to walk about in: solid blocks, slopes and stairs with
floors above floors, someone who walks, jumps and falls among them, and any sector level or
text dungeon turned into true 3D. `hearthglyph world` has a tower to climb and a bridge to walk
under and over. There are trees, barrels, statues, torches and houses to put in it
(`hearthglyph.engine.props3d`), and skies with clouds, a sun and stars. Doors slide, lifts carry
you, and `hearthglyph.engine.level3d` keeps whole levels as files. `hearthglyph worldedit` makes
them: from above, the front, the side and in 3D at once, with a key to play the level where it is.
`hearthglyph modeledit` builds items and buildings to put in them, from bricks, boxes, cylinders,
roofs and arches, with doors that swing, lids that lift and wheels that turn. Put enemies and weapons
in a level and it's a first-person fight (`hearthglyph.engine.shoot3d`): `hearthglyph shoot`.
`hearthglyph armouryedit` makes weapons and enemies of your own, with the sums of each fight and an
arena to try them in. `hearthglyph new my-shooter --template shooter` starts a game of your own from two
levels, an enemy and a weapon, and [tutorial 24](tutorials/24-smithy.md) builds a small one in code.

![The 3D gallery: the solids turning, textures in perspective, lamps round a dark hall, and hills in the haze](images/space3d.gif)

| | |
|---|---|
| ![The 3D level editor on the Lantern Keep: from above, the front, the side and in 3D, then played](images/worldedit.gif) | ![The armoury editor on Ember Hold's: the sums of each fight, then two wolves in the arena](images/armouryedit.gif) |

`hearthglyph.engine.rts` is real-time strategy: units chosen by a click, a box or a control group,
given orders (move, attack, attack-move, patrol, guard, hold) and moving as a crowd in formations
on one shared flow field; fog of war and a minimap; harvesters bringing in ore, gold and crystal;
bases of buildings with power, production and a tech tree; weapons against armour, veterans,
medics, hackers, carriers, ships, hovercraft and a superweapon; and kinds of ground from swamp to
lava. Every kind of unit, building, weapon, armour and ground is data, kept in one rules file.
`hearthglyph.engine.commander` plays a side at five levels, building, scouting and attacking in
waves, and `hearthglyph.engine.mission` turns a map into a mission with a briefing, objectives and
triggers (tower defence is one: `hearthglyph defence`). `hearthglyph rts` is the lab to try it in:
from afar every unit is a letter; zoomed in, a hand-drawn pixel sprite in energy armour, every
building has its own drawing and burns as it's hurt, and every shot, hit and death has a sound
made by the synth. `hearthglyph rtsmap` paints maps and mirrors them fair, `hearthglyph unitedit`
edits the rules with who beats whom and a trial fight, `hearthglyph new my-war --template strategy`
starts a game of your own, and [tutorial 25](tutorials/25-emberford.md) builds a small one in code.

![The strategy lab: two bases built up by the computer from afar, then closer, the waves meeting at the bridge](images/rts.gif)

| | |
|---|---|
| ![The map editor: lava painted, the west half mirrored onto the east, then played](images/rtsmap.gif) | ![The unit editor: down the units with who beats whom, then tanks against soldiers in a trial](images/unitedit.gif) |

`hearthglyph.engine.tactics` is grid tactics, a unit at a time: jobs with their own stats, move,
jump and reach, ground that slows, hides and heals, height that helps the one above, facing that
makes a strike from the side or behind count for more, the weapon triangle, a forecast of every
strike before it's made, levels that grow by each job's chances, and a computer side that plans
with the forecast. `hearthglyph tactics` plays a battle up close on an isometric board, every unit
a pixel sprite, with the white and black knights as factions to dress each side in;
`hearthglyph tacticsmap` paints battles, `hearthglyph jobedit` edits jobs with how each fares
against the rest, `hearthglyph new my-war --template tactics` starts a game of your own, and
[tutorial 26](tutorials/26-causeway.md) builds a small one in code.

![The tactics lab up close: the ford, the white knights against the black, the computer playing both sides](images/tactics.gif)

| The battle-map editor | The job editor |
|---|---|
| ![The battle-map editor: a forest painted, a hill raised, a knight put down as the white hero, then up close and turned](images/tacticsmap.gif) | ![The job editor: down the jobs with how each fares against the rest, then a knight made stronger](images/jobedit.gif) |

`hearthglyph.engine.fight` is the start of fighting games: moves made of startup, active and
recovery frames, hit and hurt boxes, hitstun and blockstun, guards high and low, chip damage,
pushback and hit-stop, played a frame at a time. `hearthglyph frames` is a lab to watch it: a
dummy to hit, each fighter's frames in a strip, and the advantage after every exchange. A fight
can be kept at any frame and gone back to, and plays out the same again from there, which is what
`hearthglyph.engine.rollback` uses for games of two players on two computers: it guesses what the
other side is pressing, and puts it right when it hears. `hearthglyph.engine.netversus` is the versus
screen played that way, and `hearthglyph.engine.online` is hosting, joining and choosing fighters
together, with fighters the other side doesn't have sent across and checked.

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
(sine, square, triangle, saw, pulse, and white, pink and brown noise; slides, jumps, vibrato, FM
and a pitch drop; an envelope with punch, decay to a held level and tremolo; low-pass, high-pass,
resonant and band-pass filters that can sweep; a pulse width that slides; a second oscillator,
unison, chords, drive, ring modulation and echo; a bit-crusher) writes WAV files, and the player the computer already has plays
them (`afplay` on macOS, `paplay`, `pw-play` or `aplay` on Linux, `winsound` on Windows), several
at once, without waiting. Where there's no player, or `HEARTHGLYPH_SOUND=0`, it stays quiet.
`player.play("coin")`; an ability's sound cues play through it. The games have sound now: menus
click as you move through them, Alien Chase steps, catches and wins, the card table deals and
plays its cards, Ashen Deep's blows land with their element's sound from their side of the
screen, and Ember Climb jumps, collects, strikes and celebrates. Options has the volume, and the music's. Sounds can be panned left and
right by where things are, and go through buses with their own volumes: a voice can duck the
music and the effects under it, footsteps can be limited so they never pile up, a sound heard
often can vary its pitch a little each time, and the most important sound wins when every voice
is busy. Music can duck, fade in and out, and change volume without starting over,
and follow a game's mood: an intro before the loop, layers of channels brought in and taken out
(the drums when a fight starts), a change of song on the next bar or at the end of the loop, and
stingers on the beat. Sounds can
come from a place in the world: quieter with distance, from their side, muffled through each
wall between, and ringing in the reverb of a cell, a room, a hall, a church or a cave. Ambience
loops a bed under a place (wind, rain, fire, a cave, the sea, night, a machine) with drips,
crackles, crickets and gulls coming and going over it. Characters can have voices: blips as
their words type out, a made voice that reads lines aloud (a robot, a spirit, a beast), and
recordings trimmed, pitched, reversed, put on a radio or rung in a hall, by ear in the voice
lab (`hearthglyph voices`). Sound can be seen too: waveforms, spectra and levels to draw, a
pulse on each beat of the music for things to move with, and captions for players who can't
hear, each sound written on screen with an arrow for its side and speech's words shown, with
a mono setting for one ear or one speaker. Both are in every game's Options. Short tunes are written as notes (`Tune("C5:0.5 E5:0.5 G5:0.5
C6:1.5")`, chords with `+`), and `play_file` plays your own recordings. `hearthglyph sounds` is
the sound maker: sliders for every setting, playing as you change them, random coins, lasers,
explosions, power-ups, hits, jumps, blips, aliens and beams, a nudge for "a little different", and saving as
JSON.

| | |
|---|---|
| ![The sound maker: a coin, a jump, an alien and a beam rolled at random, each with its wave and spectrum, then a pitch raised by ear](images/sounds.gif) | ![The voice lab: a guard's line typed out in the hero's, the child's and the beast's blips](images/voices.gif) |

`hearthglyph.term.music` writes songs for the same synth, as a tracker does: a few channels (a
lead, a harmony, a bass and drums to start with), patterns of rows with a note or a drum in each
cell, and an order the patterns play in. Instruments are sounds; one with no sustain of its own
is held as long as its note, a drum plays its own length, and any sound from the sound maker can
be one. `Music().play(song)` plays a song under a game, round and round, and `hearthglyph
tracker` is the tracker to write them in: the keyboard is a piano, notes sound as you write them,
space plays the song with a play head running down the rows, and ctrl+e writes it as a WAV file.
Notes can slide, waver and play as chords, rows copy, cut, paste and move up and down by the
semitone or the octave, and an instrument opens in the sound maker to be reshaped for the song.
Songs go out as MIDI files any music program opens, and MIDI files come in as songs, their parts
shared out to the lead, harmony, bass and drums and their repeats turned into an order.
The games have music now: the title screen, Ember Banners, Ember Front and Ember Hold, Ember
Climb, Ember Crypt and Ember Delve, and the card table each have a song, made off the game's
thread the first time and played round and round under it, with its own volume in Options. The
songs are tracker files in `hearthglyph/games/songs/`, so `hearthglyph tracker
hearthglyph/games/songs/title.json` opens the title's.

![The tracker: the starter tune played with its play head, a line written on the piano, a copy of the pattern in the order](images/tracker.gif)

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

![The motion playground from tutorial 11](images/motion.gif)

| | |
|---|---|
| ![Flame, snow, runes and energy arcs in the particle gallery, then a fire bolt, a lightning beam, an ice burst and a shadow beam](images/particles.gif) | ![Ember Lance in the FX editor, then its bolt given an arc and played again](images/fxedit.gif) |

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

Seventeen workbenches come with it, built from the same toolkit. Each one has a screen, and a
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
hearthglyph scan                     # the devices on your own network: names, what they are, how they answered
hearthglyph firewall                 # your firewall's rules in one form, on macOS, Linux and Windows
hearthglyph logs                     # logs of every kind in the same fields: who signed in, what failed, what was blocked
hearthglyph detect                   # detection rules tried on those logs: what each one found, and why
hearthglyph netwatch github.com 192.168.1.1:80   # live latency, loss and traffic, with alerts
hearthglyph pcap capture.pcapng      # a packet capture: flows, protocols, sites, DNS, every packet
hearthglyph colors "#e04a1a"         # shade, match and check colours; keep and export a palette
hearthglyph fx                       # lightning, lasers, explosions, particles: try them, copy the Python
hearthglyph particles                # 21 ready-made particles in cells: fire, smoke, rain, runes…
hearthglyph sounds                   # make sound effects by ear: sliders, random, save as JSON
hearthglyph voices [line.wav]        # voices: blips, made speech, a recording trimmed and pitched
hearthglyph tracker                  # write chiptune songs: patterns, an order, a keyboard piano
hearthglyph tracker tune.mid         # bring in a MIDI file as a song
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
hearthglyph 3d                       # true 3D: solids, shading, textures, lamps, hills to fly over
hearthglyph world                    # walk about in true 3D: a tower, a bridge, a pit, a dungeon
hearthglyph world lantern-keep       # a level to play: find the key, ride the lift, get out
hearthglyph shoot                    # fight through the Bone Cellar: sword, crossbow and fire staff
hearthglyph worldedit keep.json      # the 3D level editor: four views, F5 to play
hearthglyph armouryedit              # weapons and enemies for your 3D levels, with an arena to try them
hearthglyph modeledit cart.obj       # the 3D model editor: build things to put in it
hearthglyph models golem.obj         # the 3D model viewer: clips, parts, read again as you save
hearthglyph frames                   # fighting-game frame data: hit a dummy, watch every frame
hearthglyph moveedit                 # a fighter's moves frame by frame: numbers, boxes, pictures
hearthglyph fighteredit              # a fighter's body, colours, poses, buttons and costumes
hearthglyph versus                   # fight the computer (--level 1-8), or a friend (--two)
hearthglyph versus --lanes           # 3D-style, with sidesteps (up, or down twice)
hearthglyph training                 # a dummy to practise on, frame data and recordings
hearthglyph fight                    # choose fighters, costumes and a stage, then fight
hearthglyph arcade                   # climb a ladder of opponents to the boss and an ending
hearthglyph trials                   # combo trials to land on the dummy
hearthglyph replay FIGHT.json        # watch a saved fight again
hearthglyph stageedit shrine         # a fighting stage's sky, floor and layers
hearthglyph hold                     # Ember Hold: true 3D, the Ash Road to the Cinder Warden
hearthglyph front                    # Ember Front: real-time strategy, a campaign and skirmishes
hearthglyph banners                  # Ember Banners: grid tactics, four battles with the white and black knights
hearthglyph crypt                    # Ember Crypt: three dungeons, rats, ghouls, wisps and the Warden
hearthglyph duel                     # Ember Duel: a fighting game, four fighters and the Cinder Warden
hearthglyph delve                    # Ember Delve: a roguelike, a town above and six floors below
hearthglyph beat                     # Ember Beat: a rhythm game to the games' own songs
hearthglyph fall                     # Ember Fall: falling blocks; full rows burn, cinders blast
hearthglyph hearth                   # Ember Hearth: match three, feed the hearth before the moves run out
hearthglyph drive                    # Ember Drive: a road racer at night; laps buy time, passing stokes a boost
hearthglyph wing                     # Ember Wing: a shoot-'em-up, red lasers, waves and wardens
hearthglyph novel my.story           # read a visual novel written as a plain-text story
hearthglyph storyedit my.story       # write one, with a map of its scenes and branches, and play it
hearthglyph translate my.story es    # start (or bring up to date) its Spanish translation
hearthglyph novel my.story --lang es # read it in Spanish
hearthglyph --lang es                # every game's menus and messages in Spanish
hearthglyph translate words fr       # start the games' words in French
hearthglyph talos                    # Hearth Kingdom: Lady Talos, a visual novel with four endings
hearthglyph moor                     # Lady Talos: Into the Moor, a deckbuilder: a climb through Envordius Moor
hearthglyph vania WORLD.json         # play a metroidvania whose world is a JSON file
hearthglyph deep                     # Lady Talos: The Northern Deep, a metroidvania down into the void
hearthglyph sequencer                # a step sequencer: a beat on a grid, saved as a song
hearthglyph monsteredit              # a roguelike's monsters, with the odds of each fight
hearthglyph lootedit                 # things, affixes and rarities, with drops rolled as you edit
hearthglyph paths                    # pathfinding: hunters, flankers, runaways and a crowd
hearthglyph rts                      # the strategy lab: choose units, control groups and orders, with sounds
hearthglyph tactics                  # grid tactics up close: jobs, height, facing and ground, against the computer
hearthglyph tacticsmap               # paint a tactics board and its heights, set out the units, play it
hearthglyph jobedit                  # a tactics battle's jobs, with how each fares against the rest
hearthglyph unitedit                 # a strategy game's units, buildings, weapons and tech tree
hearthglyph rtsmap                   # paint a strategy map, set out each side's start, play it
hearthglyph mission                  # a strategy mission: a briefing, objectives and triggers
hearthglyph defence                  # tower defence: towers beside a winding road, six waves
hearthglyph genlab                   # the generator lab: rooms, caves, terrain, maps from an example
hearthglyph minds                    # guards on behaviour trees, goblins weighing their needs
hearthglyph loot                     # loot tables: rarities, affixes and the odds
hearthglyph atlas                    # names, an overworld, towns, townsfolk's days and quests
hearthglyph dungeon                  # first person: find the key and the way out of the Ember Cellar
hearthglyph dungeonedit cellar.txt   # paint a dungeon from above, watch it from inside, play it
hearthglyph bigtext                  # big title text, an announcer, two pixel fonts
hearthglyph ui                       # a notepad: menus, a toolbar, a status bar, tooltips, windows
hearthglyph new my-tool --template tool        # a starter project with a test
hearthglyph new my-game --template platformer  # a platformer to play and change: level, hero, tests
hearthglyph new my-crawl --template dungeon    # a first-person crawl: dungeons as text, an imp, tests
hearthglyph new my-bricks --template blocks    # a falling-block puzzle whose pieces are a file
hearthglyph new my-gems --template match       # a match-three puzzle whose pieces are a file
hearthglyph new my-race --template racer       # a road racer whose course is a file
hearthglyph new my-wing --template shmup       # a shoot-'em-up whose waves are a file
hearthglyph new my-tale --template novel       # a visual novel whose story is a plain text file
hearthglyph new my-deck --template deck        # a deckbuilder whose cards, arms and foes are a file
hearthglyph new my-mine --template vania       # a metroidvania whose world is a file
hearthglyph new my-protocol --template protocol # a network protocol described in a file, decoded in captures
hearthglyph new my-checks --template check      # checks of your own for scans, with pretend devices to try them on
hearthglyph new my-rules --template firewall    # firewall rules for every system in one file, connections to try on them, and tests
hearthglyph new my-logs --template logs         # a log format of your own, with lines to try it on, a sample log, and tests
hearthglyph new my-rules --template detect      # detection rules of your own, logs they should and shouldn't find something in, and tests
hearthglyph pack my-mine                       # the game, its files and hearthglyph as my-mine.pyz:
                                               #   python my-mine.pyz runs it anywhere, nothing to install
```

| | |
|---|---|
| ![Filtering an access log to failed admin requests, then summarising a column](images/view.gif) | ![Magic peeling four layers off an obfuscated PowerShell command](images/decode.gif) |
| `view`: `/` filters (`status >= 400 and path ~ admin`), `i` summarises, `=` drills down | `decode`: `ctrl+g` works out the recipe; every step's output is a key away |
| ![A faked sign-in link taken apart and scored](images/url.gif) | ![Sending two requests and reading the response and its timing](images/http.gif) |
| `url`: lookalikes, disguises and weighted warning signs; network checks only when asked | `http`: `ctrl+r` sends the request under the cursor; curl in and out |
| ![Turning a red round the hue wheel, then its harmonies, contrast and a theme built round it](images/colors.gif) | ![Lightning, a laser, an explosion, fire and a dramatic entrance in the effects playground](images/fx.gif) |
| `colors`: ramps, harmonies, WCAG contrast, colour-blindness checks and a theme preview; palettes export to CSS, JSON, Python and GIMP/Aseprite | `fx`: every effect and particle preset on a little stage; change colour and size, light the stage, and `y` copies the Python |
| ![Working out 192.168.10.77/26, stepping into a /28, then the same address in disguise](images/ip.gif) | ![Looking up example.com: its records, its mail set-up, what three resolvers say, and the raw answer](images/dns.gif) |
| `ip`: kind, network, bits and subnets as you type; disguised forms caught; your own lists checked | `dns`: a client of its own over UDP and TCP; SPF lookups counted, DMARC, DKIM key sizes, MTA-STS |
| ![A phishing email pasted in and read: warning signs, route, checks and headers](images/headers.gif) | ![Talking to a mail server by hand, then the same bytes as hex](images/sockets.gif) |
| `headers`: the route hop by hop, SPF/DKIM/DMARC results and weighted warning signs, offline | `sockets`: TCP, UDP or TLS, every byte both ways; `f2` shows hex; `--listen` waits for clients |
| ![This computer's listening ports filtered to those open to every network, then a host checked](images/ports.gif) | ![Five hosts watched: a slow spell, a host down and back, and the traffic on each interface](images/netwatch.gif) |
| `ports`: each listening port's program and who can reach it; `c` checks a host (yours only) | `netwatch`: latency, jitter and loss by TCP connect (no admin rights), with alerts |

![A capture read: flows, a TLS hello decoded, a web page put back together, a clock being set, then a port scan pointed out](images/pcap.gif)

`pcap`: tcpdump and Wireshark captures read in pure Python, or captured live on Linux, macOS and Windows (with Npcap).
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
`scan` finds the devices on your own network without administrator rights. The screen fills in the network this
computer is on and waits for enter; `hearthglyph scan 192.168.1.0/24 --format csv` prints a list (or `text` or
`json`), and `--networks` says which networks you're on. It asks in several ways, since phones and PCs often
ignore some: a ping, the system's neighbour table (nothing on your network can be reached without giving its
hardware address, so even a silent computer shows up), mDNS and UPnP for names and what things are, and Windows'
names. A device that's only remembered from before is marked as silent now. It asks at most `--pace` questions a
second (100 unless you say, 1000 at most), so 254 addresses take about 15 seconds. Scan only networks
that are yours: addresses that aren't private need `--mine`. On macOS, a terminal that finds nothing but this
computer may need turning on under System Settings, Privacy & Security, Local Network.

![A network scanned: its devices, one's open ports, the safe checks and the published weaknesses of what's there](images/scan.gif)

**Open ports:** enter on a device shows its open ports, and `p` tries ports on every device found; from the
command line it's `hearthglyph scan --ports common,udp`. Ports are `common`, `all` (every TCP port), numbers
like `22,80,8000-8100`, or `udp` for the few UDP services with a harmless question to ask, such as the time or a
version (`udp:53,123` picks some). Each TCP port gets a connection, closed again at once. They're told apart as
open, closed (refused) and no answer, and a silent UDP port could be either. Questions go out at the same `--pace`,
spread over the devices, so the common ports of ten devices take about 5 seconds and every port of one about 11
minutes (`--pace 1000` makes that about a minute). A device whose firewall ignores them takes several times
longer, since each one has to be waited for. Enter on an open one talks to it by hand.

**What's there:** each open TCP port is then asked what it is. Many services say so as soon as something connects
(SSH, mail, FTP, MariaDB); the others get a request any client would make, such as a web server's front page,
Redis' version or a Windows PC's first greeting, which has its name and its build. You see the program and its
version where it gives them, a page's title, and who a TLS certificate is for and whether it has expired. It
never logs in and never guesses a password, and printers' raw ports and industrial controllers are sent nothing,
because some would print it or act on it. A name with a question mark, such as `dns?`, is only what usually
listens on that port. A version is what the service says about itself: Linux systems often fix a problem without
changing the number.

**Safe checks:** `c` on a device's ports, or on the list of devices, checks what's open for things that can be
seen for certain. Each one says why it matters and how to fix it. `hearthglyph scan --check all` does them after a
port scan, and `--check list` says which there are. They look for:

- things that answer anyone, without a login: Redis, memcached, MongoDB, Elasticsearch, Docker, Jupyter, remote
  desktops (VNC), and lists of shares (rsync)
- web pages that show too much: a `.git` folder, a list of files, Apache's status page
- logins that aren't encrypted: telnet, FTP, mail, and web pages that ask for a password
- old or weak protection: SSL 3 and TLS 1.0 and 1.1, SSH 1, SMB 1 file sharing, certificates out of date, and Remote
  Desktop that shows its sign-in screen to anyone

No check guesses a password, tries an exploit or changes anything. Three more sign in the way strangers are invited to,
as anonymous or as a guest: `ftp-anonymous`, `mqtt-open` and `files-guest`, which says which Windows file shares anyone
can open. That still counts as a login, so `all` and the `c` key leave them out until you name them:
`--check all,files-guest`, or all three with `--check all,ftp-anonymous,mqtt-open,files-guest`.

`--checks mine.json` adds your own:

```json
{"checks": [{"name": "status-page", "title": "Server status for everyone", "severity": "low", "service": ["http", "https"],
             "asks": [{"name": "page", "get": "/server-status"}],
             "finds": [{"from": "page", "match": "Apache Server Status", "say": "It shows who is visiting what"}],
             "why": "Visitors' addresses and pages are nobody else's business.",
             "fix": "Allow it only from the computer itself."}]}
```

A check can ask up to four things, and only harmless ones: a plain web page, or lines such as `PING`, `INFO` and
`EHLO`. Anything else is refused when the file is read, which makes a check from somebody else far less of a worry. For
harder ones, `--checks harder.py` runs functions with `@check(...)` above them, which can send bytes too. A Python file is
a program: run only ones you've read.

`hearthglyph checkedit mine.json` is an editor for these files. Each check can have `tries`: pretend devices, what they
answer, and what the check should say of them. The editor does them as you type, beside the file, and shows what was
asked, what came back, and any mistake. `ctrl+n` adds a check to start from, and `f6` does the check on a real port of
yours and offers to keep the answers as a new try. In the ports of a device, `k` starts a check for the chosen one.
`hearthglyph scan --checks mine.json --check try` does every try without a network, and
`hearthglyph new my-checks --template check` makes a project with examples and tests. [Tutorial 30](tutorials/30-pottery.md) writes a check for a kiln.

![A check written in the editor: each pretend device tried as it's typed, and a mistake pointed out](images/checkedit.gif)

**Known weaknesses:** each version found is looked up in a list of published weaknesses (CVEs) that comes with
hearthglyph, and the ones attackers are known to use come first. In the ports of a device, `w` lists them: the
number, how serious it is out of 10 (7 or more counts as serious), who could use it (anyone, someone with a login, someone already on that
computer), and the version that fixes it. `hearthglyph scan --ports common` prints how many, and `--weaknesses` every
one. `hearthglyph scan --look-up "openssh 9.6p1"` looks one up without scanning.

It only compares versions. Nothing is tried on the device, so it can't say that somebody could break in, and
finding nothing doesn't mean it's safe. Each one is *likely*, or *maybe* where it can't be told from here: Ubuntu,
Debian, Red Hat and others often fix a weakness without changing the version, so it says how to check on that
computer instead. One that's only in a tool for connecting to others, such as `scp`, is a *maybe* as well.

The list has the programs a scan can name, about 5,700 weaknesses, and says how old it is. `u` on the scan
screens fetches the latest one and looks up what was found again (F5 does too, even while you type), and so does
`hearthglyph scan --update`. The whole list is fetched, so nobody learns what's on your network. It never fetches by
itself, and it's made again every week. It's made from the US National
Vulnerability Database's records and CISA's list of weaknesses in use. This product uses the NVD API but is not
endorsed or certified by the NVD.

**Saving and comparing:** `ctrl+s` saves a scan. A name ending in `.json` can be opened again (`o`, or `ctrl+o` while you
type) and compared, `.html` is a report to read or print, and `.csv` is a table. `n` says what's new since an earlier
scan: devices, open ports, changed programs, published weaknesses, and things the checks saw. `e` scans again every so
often, and points out anything new. From the command line:

```sh
hearthglyph scan --ports common --check all --save report.html       # a report
hearthglyph scan --ports common --since home.json --save home.json   # what's new since last time, then remember this one
hearthglyph scan --repeat 30 --ports common --format text            # every half an hour, what's new
hearthglyph scan --open home.json                                    # look at it again, without scanning
```

The report starts with what to look at first and how to fix it. It's one page with no scripts, and it fetches nothing.
A device is known again by its hardware address, or else by its address or its name, so a new address doesn't make it
new. Phones make up hardware addresses, so one may be called new when it isn't. Something that wasn't looked at last time isn't called new
either: it's listed as not compared. A device that has gone to sleep is remembered, so it isn't new when it wakes up.
A saved scan says a lot about a network, so keep it to yourself.

`--services mine.json` adds patterns of your own, tried before the ones that come with it (which are in
`hearthglyph/bench/services.json`, in the same form):

```json
{"asks": [{"name": "kettle", "ports": [7777], "send": "HOW HOT?\r\n"}],
 "patterns": [{"from": "kettle", "match": "^HOT ([\\d.]+)", "service": "kettle", "name": "Kettle", "version": "$1"}]}
```

**The firewall:** `hearthglyph firewall` shows the rules of the firewall this computer already has, in one form on every
system, and changes nothing. It says whether the firewall is on, what happens when no rule decides, and how it chooses
between rules, since they differ: in nftables the first rule that fits decides, in pf the last, and on Windows a block
beats an allow. Enter shows a rule in full, with the firewall's own words; `/` filters, `a` shows the rules that are
turned off too, and `tab` goes to the next firewall, since a Mac has two. Many Windows rules come with an explanation of
their own, shown there with what Windows' words mean (`Teredo`, `LocalSubnet`) and which store app a rule is for.

| System | What it reads | Needs |
|---|---|---|
| Windows | Windows Firewall: the settings for each kind of network, and every rule | nothing |
| macOS | the application firewall (which programs may take connections), and pf (ports and addresses) | sudo for pf |
| Linux | nftables, which also holds the rules made by ufw, firewalld and newer iptables | sudo, and the `nft` command |

If part of a rule has no place in the common form, it's shown under "only if" in the firewall's own words, so a rule never
looks wider than it is. Rules that only change addresses (NAT) are counted, not listed. With sudo, a virtual environment
needs the whole path: `sudo "$(which hearthglyph)" firewall`. It reads rules saved on another computer too:

```sh
ssh server sudo nft list ruleset > server.nft
hearthglyph firewall server.nft
hearthglyph firewall --format csv > rules.csv      # or text, or json
```

![A server's rules: one in full, two connections held up against them, then the weak spots](images/firewall.gif)

**Would this be allowed?** `t` on that screen, or `--allowed` on the command line, takes a connection in plain words and says
whether it would be let through, and which rule decides. Nothing is sent: it only reads the rules.

```sh
hearthglyph firewall --allowed "in tcp 22 from 192.168.1.50"
hearthglyph firewall --allowed "out udp 53 to 1.1.1.1"
hearthglyph firewall --allowed "in tcp 445 on public"           # Windows: on that kind of network
hearthglyph firewall server.nft --allowed "in ping"             # rules saved from another computer
```

Leave the program out and it looks for the one listening on that port here; name it with `for` (`in tcp 8000 for
python.exe`). If the answer turns on something it can't know, it says "it depends" and lists each way it could go: who it's from,
which program, or a part of a rule in the firewall's own words. Rules that differ only in their program share a line. A Mac's two firewalls both have to let a connection
through, so without sudo the answer for pf is missing. It's about the first packet of a new connection, and it doesn't take rules
that change addresses (NAT) into account. In a script, it exits with 0 for yes, 1 for no and 3 for "it depends".

**The audit:** `w` on that screen, or `--audit` on the command line, looks for weak spots, and says why each matters and how to
fix it. It changes nothing.

```sh
hearthglyph firewall --audit                    # with sudo on macOS and Linux, to see everything
hearthglyph firewall server.nft --audit         # rules saved from another computer
```

| What it looks for | For example |
|---|---|
| a firewall that's off, or lets in what no rule names | IPv4 is covered and IPv6 was forgotten |
| services that shouldn't be open to everyone | a database, file sharing or remote desktop |
| rules that never decide, because another one always does | a block below an allow that covers it |
| programs that run any script | Python, allowed on every port on public networks |
| rules left behind | programs that are gone or ran from a temporary folder, and one rule for each old version |

On this computer it also lists what's listening and who the firewall lets reach it: anyone, only your own network, or nobody. If it depends on something, it says on what.
A rule is only said never to decide if another one clearly covers all of it. Rules that are turned off aren't looked at. In a
script, it exits with 1 if there's a high or medium weak spot. An audit that finds nothing isn't a promise that there's nothing.

**One rule file for every system:** write the rules once, in a small file, and hearthglyph writes them out for Windows Firewall,
for pf and the application firewall on macOS, and for nftables. Nothing is changed until you ask for it with `--apply`.

```text
# home.rules
default in block
default out allow

office = 192.168.1.0/24, 10.0.0.5          # a name for some addresses
web = 80, 443                              # or for some ports

allow in tcp 22 from office as "sign in"
allow in tcp web, 8000-8010 from local     # local: the networks the computer is on
allow in ping
block out udp 53 to 8.8.8.8

[windows]                                  # from here on, only for that system
allow in tcp 3389 from local on private
allow in tcp for "C:\Tools\kiln.exe"
```

The order of the rules doesn't matter: a rule that blocks beats one that allows, and what no rule names gets the default. A rule
says `allow`, `block` or `refuse` (turn it away, and say so), then `in` or `out`, and then what it's about: `tcp`, `udp`, `tcp, udp`
or `ping`, with ports; `from` and `to`; `on private`, `public` or `domain` (Windows' kinds of network); `by en0`, for one interface;
`for` a program; and `as` a name. Sections are `[windows]`, `[mac]`, `[linux]` and `[all]`. A mistake is explained with its line.

```sh
hearthglyph firewall home.rules                                  # read it, ask it or audit it like any other rules
hearthglyph firewall home.rules --allowed "in tcp 22 from 192.168.1.9"
hearthglyph firewall home.rules --for linux                      # or mac, or windows: written out
sudo "$(which hearthglyph)" firewall home.rules --changes        # against the rules here now (no sudo on Windows)
```

`--changes` tries a connection for each rule, in the file and in the firewall, and lists those the two would treat differently. A
rule that a system can't keep to exactly is left out, with the reason, and never made wider: neither pf nor nftables can tell which
program a connection is for. On macOS and Linux, `local` is this computer's IPv4 networks and IPv6's link-local addresses. Replies, what
stays on the computer, and the few messages IPv6 can't do without are always let through.

**Putting it in place, with a way back:** `--apply` shows exactly what it would do, what had to be left out and what to look out for
(what's listening now that others could no longer reach, or that you'd lock yourself out over ssh), and then asks. The rules
go back by themselves after a minute, unless you type `keep`.

```sh
sudo "$(which hearthglyph)" firewall home.rules --apply                     # on Windows: a terminal run as administrator, without sudo
sudo "$(which hearthglyph)" firewall home.rules --apply --undo-after 120    # two minutes to try it
sudo "$(which hearthglyph)" firewall --keep-it                              # from another window, over ssh for one
sudo "$(which hearthglyph)" firewall --undo                                 # back to how it was
```

A second program waits to put things back. It's started before anything is changed, and goes on if you're cut off or close the
window. Only hearthglyph's own rules are ever changed:

| | its own | how long it lasts |
|---|---|---|
| Linux | a table, `inet hearthglyph` | until the computer restarts, or `--undo` |
| macOS | an anchor, `com.apple/hearthglyph`. `/etc/pf.conf` isn't changed | until the computer restarts, or `--undo` |
| Windows | a group of rules, `hearthglyph`, and what happens to what no rule names, which `--undo` puts back | until `--undo` |

Other rules still count: what another firewall stops stays stopped, and on Windows what another rule lets in is still let in. On a
Mac, rules about programs are left out, since they'd go in a list that macOS keeps itself, and connections that are open may be cut
off. If Windows restarts during the trial, nothing puts it back until you use `--undo`.

**Only blocking something:** `default in leave` and `default out leave` leave what the file doesn't name to the other rules. `firewall --block 203.0.113.9` makes such a file for
one address, or adds it to the one you name, and puts it in place in the same careful way.

**Blocklists:** others publish lists of addresses that only do harm, and a rule file can block a whole list by name.

```sh
hearthglyph firewall --fetch drop                                # saves drop.txt: networks run by criminals, by The Spamhaus Project
hearthglyph firewall --fetch https://example.org/list.txt --out other.txt
```

```text
bad = list "drop.txt"                      # next to the rule file: an address, a network or a range on each line

block in from bad
block out to bad
```

A list is only fetched when you ask, and none comes with hearthglyph. It reads plain lists, CSV and JSON lines. Since a list is made by somebody
else, some addresses are left out of it, and it says which: this computer's own networks and the servers it asks for names, private and
link-local addresses, multicast, and networks so wide that they can't be meant. Lists change every day: fetch it again and `--apply`
again, and you're told when it's more than a week old. Windows has no lists of its own, so a long one becomes several rules, for up to 10,000 networks.

**What was blocked:** a firewall can write down what it stops, and `--blocked` (or `b` on the screen) reads it: what it was, how often, by which
rule, and the line for a rule file that would let it in. On the screen new ones appear as they happen, and `ctrl+y` copies the line.

```sh
sudo "$(which hearthglyph)" firewall --blocked                   # Linux and Windows: this computer's log so far
sudo "$(which hearthglyph)" firewall --blocked --follow          # as it happens
hearthglyph firewall pfirewall.log --blocked --format json       # a log from somewhere else
```

When rules go in, connections that were open already can be cut off, and their packets turn up here too. They're marked "part way through a
connection" and come last, and `--follow` shows the same thing again only the 10th, 100th and 1,000th time.

A firewall only logs what it's told to, and in a rule file that's the word `log`:

```text
default in block log
refuse in tcp 23 log as "no telnet"
```

| | where it's written | which rule it was |
|---|---|---|
| Linux | the kernel's log, at most ten lines a second for each rule. It reads ufw's and others' lines too | its name is in the line |
| macOS | nowhere: pf shows it as it happens, so it's `--follow`, or a file that `tcpdump -w` saved from `pflog0` | pf says |
| Windows | `pfirewall.log`, for everything that's blocked, not one rule | worked out from the rules here now |

**The workshop:** `hearthglyph ruleedit home.rules` is an editor for rule files. As you type, it says what's wrong and on which line, what the
rule the cursor is on becomes on Windows, macOS and Linux (or why one of them leaves it out), and how the connections you try come out. `ctrl+t` tries one
and keeps it in the file, `ctrl+n` adds a rule to start from, and `ctrl+g` goes to a mistake. It changes no firewall.

What's tried is kept in comments, so the file is still a rule file like any other:

```text
# try on 192.168.1.0/24                    the network that local stands for, here
# try in tcp 22 from 192.168.1.50: allow
# try in tcp 22 from 203.0.113.9: block
```

`hearthglyph firewall home.rules --tries` tries them all, for each system, and exits with 1 if one comes out differently. In a section such as `[mac]` they're only
for that system. `hearthglyph new my-rules --template firewall` makes a project with rules, tries and tests.
[Tutorial 31](tutorials/31-bakery.md) writes the rules of a small shop.

![A rule file in the editor: what a rule becomes on each system, a mistake pointed out, a rule added and a connection tried](images/ruleedit.gif)

**The live filter (Linux only):** `--live` holds each new connection, says which program it is and what it was looked up as, and asks you. nftables can't tell
which program a connection is for, so this is also how rules for one program work on Linux. macOS and Windows have rules for programs of their own.

```sh
sudo "$(which hearthglyph)" firewall --live                                # ask about everything
sudo "$(which hearthglyph)" firewall home.rules --live                     # ask about what no rule names, and keep what you add
sudo "$(which hearthglyph)" firewall home.rules --live --format text       # ask nobody: keep to the file, and print what's stopped
```

`y` lets it through and `n` turns it away, for now: the same again gets the same answer until there's been none for a minute. `a` always allows and
`b` always blocks, by the rule that's shown, which goes at the end of the file, under `[linux]`. `tab` makes that rule wider: this address, your own network,
anywhere, or anything the program sends. If nobody answers in 30 seconds (`--answer-in`), the file's default counts, and without a file it's blocked.

- It only lasts while it runs. If it's killed, the kernel lets everything through its table from then on, so nothing gets stuck.
- It comes after the computer's other rules: what they stop is never asked about.
- It doesn't hold up connections that were open already, what stays on the computer, what passes through for containers, or anything but TCP, UDP and pings.
- A rule for a program goes by its path, so one for `/usr/bin/python3` counts for every script it runs. The screen shows how it was started.
- A program that has sent something and gone at once can't always be told.

**Logs:** `hearthglyph logs FILE ...` reads logs of any kind into the same fields, so that one filter works on all of them. Give it
files, a folder, or `-` for what's piped in; it works out what each one is, and puts everything in order of time. Nothing is changed.

```sh
hearthglyph logs /var/log/auth.log /var/log/nginx --since 2d
hearthglyph logs auth.log --filter "what = sign-in-failed and address = 203.0.113.*"
hearthglyph logs server/ --filter "level >= warn" --format csv > trouble.csv      # or text, or json
```

| Log | How to get it into a file |
|---|---|
| Linux and macOS system logs, Linux's audit log, a program's own, nginx, Apache, IIS, Windows Firewall | they're files already |
| the systemd journal | `journalctl -o json --since today > journal.json` |
| the macOS log | `log show --last 1h --style ndjson > mac.json` (any other style works too) |
| Windows events | `wevtutil epl Security security.evtx` in a terminal run as administrator, or "Save All Events As" in Event Viewer, as .evtx or XML |
| JSON, one object to a line or a list, and `key=value` | |

A Windows `.evtx` file can be read on any computer: copy it to a Mac and give it by name. The file doesn't have Windows' sentence for each
event, which stays on the PC. The commonest events have one of ours, and the rest show their number and values. Events in a damaged part are
marked as such, and the others are read. Saving a log from Event Viewer is better than copying the file Windows has open, whose last events may be
missing.

![A week of logs searched: failed sign-ins counted by user, then what one address did after them, and what happened around it](images/logs.gif)

**A log format of your own:** a program that writes its log in its own way can have a format, a small text file:

```
format oven
for oven*.log
line {time:%d.%m.%Y %H:%M:%S} [{level}] oven {oven}: {heat:number} degrees
line {time:%d.%m.%Y %H:%M:%S} [{level}] {message}
level HOT is error, OK is info
what oven-hot when heat > 240

try 30.12.2026 10:15:02 [HOT] oven 2: 251 degrees
sees level = error and oven = 2 and heat = 251
```

```sh
hearthglyph formatedit oven.logformat oven.log           # the editor. With a log, it works out a start from its lines
hearthglyph logs --log-format oven.logformat oven.log    # read a log with it
hearthglyph logs --log-format oven.logformat --tries     # try the lines it has for that
hearthglyph logs --keep-format oven.logformat            # from now on, the logs it's for are read with it
hearthglyph logs --log-formats                           # which are kept. --forget-format oven stops it
```

- A name in braces stands for what differs from one line to the next. `time level what host program user address port pid message` have a place of
  their own, and any other name can be filtered on: `--filter "heat > 200"`.
- The editor shows what each line to try is read as while you type, and how many lines of the log fit. `ctrl+t` adds the next one that doesn't, `ctrl+l`
  works out a pattern from a line you paste, and `f6` keeps the format.
- A format that's kept is used for the files its `for` names, or without one, for logs that it fits at least half the lines of. The collector and the
  forwarder use it too, each on its own computer and for the account it runs as: with sudo, that's the administrator's.
- A line that fits nothing is still kept, as an event with only a message, and counted.
- A format can only read, and no line makes it take very long, so one from somebody else is safe to use. If you share yours, look at its lines to try
  first: they're from your log.
- [Tutorial 32](tutorials/32-library.md) writes one for a door that takes cards, and reads its log beside a server's and a website's.
- `python -m pydoc hearthglyph.bench.logformat` has everything a format can say, and `hearthglyph new my-logs --template logs` makes a project with
  one, a sample log and tests.

![A format worked out from a log's first line, then made to fit the rest, with a line to try](images/formatedit.gif)

Without a file it reads this computer's own log, and `--follow` shows what happens from now on. On the screen, `f` does.

```sh
hearthglyph logs                                         # the last hour on macOS, the last day elsewhere
hearthglyph logs --since 7d --filter "what = sign-in-failed"
hearthglyph logs --follow --filter "level >= warn"       # this computer's, as it happens
hearthglyph logs --follow /var/log/nginx/access.log      # or what's added to a file
```

| System | What it reads | Needs |
|---|---|---|
| Linux | the systemd journal, or the files in `/var/log` | sudo, or the `adm` or `systemd-journal` group, for more than your own events |
| Linux, with auditd | the audit log too, `/var/log/audit/audit.log`: programs starting and files being changed, as far as its rules say | sudo |
| macOS | what's about signing in and administrator rights, and the errors of programs that aren't Apple's; `--everything` for all of it, which is thousands of lines a minute | an administrator's account |
| Windows | the System, Application, Security and Defender event logs, and where there are such, those of PowerShell, Sysmon, the firewall, AppLocker, scheduled tasks and some others | a terminal run as administrator for Security, which has the sign-ins, and for Sysmon |

Since macOS 15, `sudo` doesn't write down who used it or for which command, only what it refused. All that shows is that it was run
(`admin-tried`), and that a password was accepted (`password-accepted`). To have each use written down, so that it shows as `admin` with who and
which command, give it a settings file of one line, and check that its settings are still right. Deleting the file undoes it.

```sh
echo "Defaults log_allowed" | sudo tee /etc/sudoers.d/log_allowed
sudo visudo -c
```

**Keeping events:** logs are thrown away by the computers that write them, often after days. The store keeps their events in one file on this
computer, and nothing leaves it.

```sh
hearthglyph logs /var/log/auth.log --store               # add what's in a file, or a folder
hearthglyph logs --store --since 7d                      # or this computer's own log
hearthglyph logs --stored --filter "what = sign-in-failed" --since 30d
hearthglyph logs --stored --filter 'host == "old-pc"' --remove  # delete those for good, once you've said yes
hearthglyph logs --limit 90d,2GB                         # keep 90 days, and 2 GB at most
```

- An event is there once, however often its log is read, so a log can be added again as it grows. A line that a log has three times is there three times.
- Until you say otherwise it keeps 2 GB, and for ever. What's over a limit is deleted, the oldest first, and can't be brought back. An event that's already
  too old isn't added, and the command says so: that matters when you add an old log.
- It's `logs.db` in hearthglyph's data folder, or where `--store-file` says, and only your account can read it. It isn't encrypted. Deleting the file
  (while nothing uses it) empties the store.
- Two events count as the same if their time and words are, so an identical line from two computers that don't give their names is kept once.

**Gathering them all the time:** `--collect` keeps adding events to the store until ctrl+c.

```sh
hearthglyph logs --collect                                     # this computer's own log
hearthglyph logs --collect /var/log/nginx/access.log           # and a file, as it grows
hearthglyph logs --collect --syslog                            # and what other devices send to port 5514
hearthglyph logs --collect --syslog=192.168.1.10:5514 --allow 192.168.1.1 --not-own
```

- The next time, it carries on where it left off: files from where they'd been read to, and this computer's own log from when it stopped.
- A file that's put aside (`access.log.1`) is read to its end before the new one. If it was packed (`.gz`) while the collector was stopped, what
  hadn't been read is missed, and it says so.
- To send a router's log here, look for "remote log" or "syslog server" in its settings, and give it this computer's address and port 5514. If it can
  only send to 514, `--syslog=514` needs sudo on macOS and Linux. This computer's firewall may have to let the port in.
- Syslog has no passwords and isn't encrypted, so anyone on the network can send events in any device's name. That's why it's only taken from private
  addresses unless you `--allow` others, why each event has the address it came from in `sender`, and why a device that sends more than 500 messages
  a second for long has the rest left out, with an event that says how many. Over UDP, messages can also be lost on the way without a word.
- A device that doesn't give its name goes by its address. One whose clock is more than a day off gets the time its message came, and keeps its
  own in `said_time`.
- One collector at a time adds to a store. Searching it meanwhile is fine.

**From several computers:** the collector runs on one, and the others send it what they gather.

```sh
hearthglyph logs --new-key omen                                # on the collector's computer: a key for the one you'll call omen
hearthglyph logs --collect --receive                           # there too: this computer's own log, and what others send to port 5515
hearthglyph logs --forward 192.168.1.10                        # on the omen: its own log. It asks for the key the first time
hearthglyph logs --stored --filter 'via == "omen"'             # what came from it
```

- `--forward` takes files, `--filter`, `--not-own` and `--syslog` as `--collect` does, so a computer can send only what matters: `--filter 'level >= warn'`.
- What's sent is encrypted with the TLS that comes with Python. The key holds a secret and the fingerprint of the collector's certificate, so nothing,
  not even the key, is sent to anything else that answers at that address.
- Copy the key by a way you trust, such as a password manager or a USB stick. Whoever has it can add events, though not read or delete any.
  `--forget-key omen` takes it back at once. `--list-keys` shows who has one, and when they last sent something.
- While the collector can't be reached, events wait in a file only your account can read, and are sent when it's back, also after a restart. It
  keeps up to 500 MB, or what `--limit` says; if it fills up, the oldest go. What's been sent is deleted from it after a day.
- The name you gave the computer is in `via`, whatever the events say about themselves.
- Events are only taken from private addresses unless `--allow` says others. The collector's firewall has to let port 5515 in.
- The key that's kept on the sending computer, and the collector's certificate (`logs.db.pem`, beside the store), are files only your account can
  read. If the certificate is lost, every computer needs a new key.

**Starting by itself:** with `--at-start`, the collector or the forwarder starts whenever you sign in, without a window, and again if it stops.

```sh
hearthglyph logs --collect --receive --at-start                # shows what it would set up, and asks first
hearthglyph logs --forward 192.168.1.10 --at-start             # the same on a computer that sends
hearthglyph logs --at-start                                    # what's set up, whether it's at work, and the last it said
hearthglyph logs --not-at-start                                # stop it, and don't start it any more. What's been gathered stays
```

- It's for your account: launchd does it on macOS, systemd on Linux, and the Task Scheduler on Windows. There's one at a time, and setting up another takes
  its place. On Linux it runs while you're signed in, unless you `loginctl enable-linger`; set up as root, it starts with the computer. Without systemd it can't.
- It gathers with the options you give, files with their whole path. A forwarder's key isn't among them: it's asked for first, and kept as it always is.
- On Windows, set it up from a terminal that's run as an administrator to have the Security log, with the sign-ins. It then runs as an administrator too,
  so any program of yours that can change Python's or hearthglyph's files could become one. From an ordinary terminal it goes without that log.
- macOS tells you that something was added that runs in the background, and has it in System Settings, under Login Items, as python. It may keep it from files in Desktop,
  Documents and Downloads.
- What it has to say goes to `collector.log` in hearthglyph's data folder, which only your account can read and which doesn't grow past about 2 MB. What can't be done,
  such as when a file isn't there yet or another collector is at work, it tries again until it can.
- When hearthglyph is updated it ends by itself after a minute or two, and the new one is started within a few more. If you take hearthglyph out for good, `--not-at-start` first.

**Searching them:** a filter goes over the whole store. `--by` counts by a field, or several together, and `--chart` shows when it was.

```sh
hearthglyph logs --stored --filter "what = sign-in-failed" --by address,user
hearthglyph logs --stored --filter "level >= error" --chart --since 7d --step 1h
hearthglyph logs --stored --by program --chart                 # a small chart for each program
hearthglyph logs access.log --by status                        # files too, without the store
hearthglyph logs --filter "host = web* and level >= warn" --by host --save-search web-trouble
hearthglyph logs --search web-trouble --since 1d               # that search, for the last day
```

`hearthglyph logs --searches` lists yours and those that come with it: `failed-sign-ins`, `sign-ins`, `admin`, `accounts`, `trouble`, `crashes`,
`installed` and `covered-tracks`. What you add to `--search` narrows it, and `--by none` shows the events instead of counting them. A time such as
`--since 7d` is kept as you wrote it, so it's always the last 7 days.

**The search screen:** `hearthglyph logs --stored` without `--by`, `--chart` or `--format`, or `--search` with a search that counts nothing.

| Key | What it does |
|---|---|
| `/` | type a filter, enter searches |
| `=` `-` | keep only the value in the chosen column, or leave it out |
| `i` | count the chosen column's values, over all that fits |
| `tab` | to the chart, where `←→` choose a bar and enter zooms in, then to the counts, where enter keeps only the chosen value |
| `t` | set the time: `7d`, `today`, `2026-12-01 to 2026-12-24` |
| `backspace` | back to the search before |
| `p` | only warnings and worse |
| `f` | keep up with what's added, while a collector runs |
| `w` `o` | keep the search by name, open one |
| enter | the event in full, with what happened around it. `h` there shows every computer, not only the same one |

The list shows the last 5,000 events that fit; the chart and the counts are of all of them.

Every event has `time`, `level`, `what`, `host`, `program`, `user`, `address`, `port` and `message` where the log says so, and whatever else
it had under the log's own names. `what` is what happened, for the events that matter most: `sign-in`, `sign-in-failed`, `admin`,
`account-added`, `service-failed`, `program-crashed`, `blocked`, `log-cleared` and others. On the screen, enter shows an event in full with
the log's own words, `/` filters, `p` keeps warnings and worse, and `i` sums a column up. A line that fits no kind of log is kept as it was
written, and counted. Times that don't say their zone are taken to be in this computer's: `--zone utc` changes that.

**Detection rules:** `hearthglyph detect` tries rules on logs, and shows what each one found. The rules are [Sigma's](https://sigmahq.io), the open format
most published detection rules are written in.

```sh
hearthglyph detect                                       # this computer's own log
hearthglyph detect --update                              # fetch Sigma's published rules, and keep them for whenever you name none
hearthglyph detect security.evtx sysmon.evtx
hearthglyph detect --stored --since 7d --at-least high   # everything in the store from the last week
hearthglyph detect /var/log/nginx --rules my-rules/ --format json              # rules of your own instead, and text, json or csv
hearthglyph detect security.evtx --unused                # the rules that weren't used, and why
hearthglyph detect --stored --coverage                   # which can work on each computer, and what to turn on
```

| Rules | What they are |
|---|---|
| hearthglyph's own | 23, about what matters on any computer and needs nothing turned on: a cleared log, a new administrator, a sign-in from the internet, one that works after ten that failed, Defender turned off, a service installed from an odd place, and so on |
| Sigma's published ones | over a thousand, by hundreds of authors. `--update` fetches [their latest release](https://github.com/SigmaHQ/sigma/releases) from GitHub, only when you ask: `u` on the screen does too |
| yours, kept | those you keep with `--keep-rule`, or `f6` in the editor. They're used whenever you name none, and one with the same id takes the other's place |
| others | `--rules` takes a file, a folder or a .zip, and then only those are used. `--rules own --rules fetched --rules kept --rules mine/` has them all |

`--update --rule-set core+` fetches a larger set, and `core++` and `all` larger ones still, each with more false alarms. The published rules are under the
[Detection Rule License](https://github.com/SigmaHQ/Detection-Rule-License), which asks that whoever wrote a rule is named with what it finds, so they always are.

For each rule there's how serious it is, who wrote it, and the events it found, with what in each event it was looking for. On the screen, enter opens a rule:
what it looks for in words, what else can set it off, and its events. `n` lists the rules that weren't used, and `c` says which can work on each computer.

![Rules tried on a museum's night: what they found, then one rule with its events and why](images/detect.gif)

**What it can't tell you:** a rule only finds what a log has. Most rules for Windows need records of programs starting, which Windows
doesn't keep until it's told to. So it always says how many rules had no event of their kind to look at, and how many can't be used: those for kinds of
log that aren't read (cloud services, most network devices), and exceptions to other rules. Finding nothing doesn't mean that nothing happened.

**Rules of your own:** `hearthglyph detectedit` is an editor for them. Beside the rule it shows what it finds in your logs while you type.

```sh
hearthglyph detectedit                                   # a new rule, tried on the store, or on this computer's own log if there's none
hearthglyph detectedit oven.yml oven.jsonl               # a file, tried on logs that you name
hearthglyph detect --keep-rule oven.yml                  # use it from now on. f6 in the editor does too
hearthglyph detect --kept-rules
hearthglyph detect --forget-rule oven.yml
hearthglyph new my-rules --template detect               # two rules, a log they find something in, one they shouldn't, and tests
```

| Key | What it does |
|---|---|
| `f2` | everything the rule finds, with why |
| `ctrl+t` | leave out something that's usual: choose what the events have in common, and the exception is written for you |
| `ctrl+n` | add something a rule can have: values, networks, patterns, words, exceptions, or only if there are many of them |
| `ctrl+g` | go to the mistake |
| `f5` | read the logs again |
| `ctrl+s` `f6` | save the file, and keep the rule so that it's used from now on |

- It says how often the rule would have gone off, for how many of the events of its kind, and how many alerts that is. It warns you if that's too often to be of use: more than ten alerts a day,
  or a quarter of all the events of its kind.
- It's tried on the latest 20,000 events, so a rule that finds nothing may only be about something that hasn't happened. If there's no event of its kind at all, it says so.
- You don't have to start from nothing. `w` on an event, in `hearthglyph logs` and everywhere else, writes a rule that finds it. `e` on a rule that found something, or on an alert, opens that rule:
  hearthglyph's own and the published ones as a copy, which takes their place once you keep it.
- A collector that's running takes up a rule you keep within a minute, unless it was started with `--rules`.

![A rule for cabinets opened with the alarm on, tried as it's written, and an exception for the guard's round](images/detectedit.gif)

[Tutorial 33](tutorials/33-museum.md) writes rules for a museum's alarm, and watches it through one night.

**Rules that watch:** while `hearthglyph logs --collect` gathers, the rules are tried on each event as it comes, from every computer that sends here. What they find is
said at once, and kept in the store beside the events.

```sh
hearthglyph logs --collect --receive                     # gather, with hearthglyph's own rules and those you've fetched watching
hearthglyph logs --collect --at-least high               # only the serious ones. --rules names others, and --no-detect has none
hearthglyph detect --alerts                              # what they've found, on a screen
hearthglyph detect --alerts --since 7d --at-least high --format json          # with the events behind each
```

- The same thing again is one alert with a count: the same rule, computer, user and address, until it's been quiet for a day. Rules that are `low` or `informational`
  have one for each computer. For a rule over several events, it's the same values of what it puts them together by.
- Where the rules have got to is written together with the alerts, or neither is. So after a restart, or a power cut, none is missed or there twice. What was
  gathered while no rules watched is tried on when they next do.
- The first time, they begin with what's added from then on. `hearthglyph detect --stored` tries the rules on what was there before.
- Rules that change, or that `--update` fetches, are read again within a minute or so.
- An alert has the latest 200 of its events. It outlives them if the store gets too big, but not the time that `--limit` gives, and deleting all its events with
  `--remove` deletes it too.

**Going through alerts:** in a terminal, `--alerts` opens a screen with the most serious first. New ones appear by themselves while a collector runs.

| Key | |
|---|---|
| `enter` | the alert, with the events behind it. `enter` on one of those has all of it, and what happened around it |
| `d` | you've looked at it: it's out of sight until something is added to it |
| `n` | it's normal here: choose what about it is, and why |
| `N` | all that's normal here, with why, since when and how often it kept an alert back. `t` takes one back |
| `a` | those to look at, all of them, or those put away as normal |
| `/` | filter: `address = 203.0.113.9`, `level >= high` |

What's normal here is a rule and a filter: if every event that the rule found fits it, there's no alert. The choices go from just like this alert (this computer, this user, this address, this
program) to everything that the rule finds, and you can write a filter of your own. The first is the safest: what somebody else does is still found. So is an alert for several
events as soon as one of them doesn't fit. Nothing is deleted: the events are in the store, and `hearthglyph detect` still finds them. Taking it back brings back the alerts that were put away, but
not those that were never made.

```sh
hearthglyph detect --normal-here 12 --because "the backup signs in every night"          # what's just like alert 12 (--alerts --format text has the numbers)
hearthglyph detect --normal-here 12 --filter 'user = backup and host = attic'
hearthglyph detect --normal                              # what's normal here
hearthglyph detect --not-normal 3                        # take one back
```

**Who stands out:** `--risks` adds the alerts up for each computer, account and address, so that several small things about one of them show, where each by itself didn't look like much.

```sh
hearthglyph detect --risks                               # or r on the alerts screen
```

| An alert that's | informational | low | medium | high | critical |
|---|---|---|---|---|---|
| gives | 1 | 5 | 20 | 50 | 100 |

- Half of that is gone after a day, half of the rest after another, and so on. More alerts from the same rule count half as much each time, so one noisy rule doesn't add up to much.
- A score has a level by the same numbers: four different `low` ones come to a `medium`. Below the list is what each rule adds to it.
- Alerts that you've looked at count too, and what's normal here doesn't. Nor does a computer's own address for itself, such as 127.0.0.1.
- It only knows what alerts say. A high score is a reason to look, not proof of anything.

**Known bad things:** other people keep lists of addresses, names, links and files that are up to no good. hearthglyph comes with none of them, and fetches one only when you ask.

```sh
hearthglyph detect --fetch-list drop                     # a published list
hearthglyph detect --add-list from-a-friend.csv --list-level high
hearthglyph detect --known-bad                           # those you have, on a screen: L on the alerts screen too
hearthglyph detect --look-up 203.0.113.9                 # an address, a name, a link or a file's hash
hearthglyph detect --update-lists                        # fetch them all again
hearthglyph detect --stored --rules known                # look for nothing else, in all that's stored
```

| List | What's on it | By | Level |
|---|---|---|---|
| `drop` | networks taken over or run by criminals | [Spamhaus](https://www.spamhaus.org/drop/) | medium |
| `attackers` | addresses that attacked somebody's server in the last two days | [blocklist.de](https://www.blocklist.de/en/export.html) | low |
| `phishing` | names of sites that trick people out of passwords and money | [CERT Polska](https://cert.pl/en/warning-list/) | medium |
| `malware` | addresses, names, links and files of harmful software | [abuse.ch ThreatFox](https://threatfox.abuse.ch/), with a free key from [auth.abuse.ch](https://auth.abuse.ch/) | high |
| `links` | links that harmful software was downloaded from | [abuse.ch URLhaus](https://urlhaus.abuse.ch/), with the same key | high |

- A list of your own can have one thing on each line, be a hosts file, a table (CSV) whose columns have names, JSON, STIX 2 or what MISP saves, in a .zip too. Private networks and ones too wide to be meant are left out.
- It's all looked up on this computer, so nobody learns what's in your logs. A key is kept in a file only your account can read.
- Each list is a few rules like any others. Somebody who signed in from an address on it is `high`, somebody who was kept out is `low`, and the rest has the list's level.
- A collector notices a new list within a minute. It looks for what's new on it in the events there are already too, so an address that turns out to be bad next week is still found.
- Addresses come from an event's fields, and names, links and hashes from its message too. A name also finds the names under it: `bad.example` finds `www.bad.example`. Names only show if a log
  has them, such as a name server's, a proxy's or Sysmon's, and hashes need Sysmon or something like it.
- Lists are sometimes wrong, and addresses change hands. Each find says how old its list is, and one that's older than it's good for (a week for `attackers`, a month for the others that are
  published) gives lower levels until it's fetched again. They aren't fetched by themselves.

**Being told:** hearthglyph can tell you of new alerts while `hearthglyph logs --collect` runs, with `--at-start` too. It's off until you set it up.

```sh
hearthglyph detect --notify                              # how you're told, on a screen: o on the alerts screen too
hearthglyph detect --notify-here notification            # on this computer. window is a small window instead, which closes by itself
hearthglyph detect --notify-to https://ntfy.sh/a-long-name-nobody-guesses
hearthglyph detect --notify-to                           # asks for the address, without showing it
hearthglyph detect --notify-quiet 22:00-07:00 --notify-level high --notify-most 3
hearthglyph detect --notify-test                         # send a test
```

- A web address can be an [ntfy](https://docs.ntfy.sh/) topic, for your phone, a [Slack](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/) or
  [Discord](https://docs.discord.com/developers/resources/webhook) webhook, or one of your own, which gets JSON. `--notify-kind` says which, for an ntfy server of your own.
- Only the rules' names and how many alerts there are go to a web address, because whoever runs it can read them. `--notify-more yes` sends the computer, the account, the address and what
  happened too. What this computer shows always has them.
- Anybody who knows an ntfy topic's name can read it, and anybody who has a webhook can write to it. So the address is kept in a file only your account can read, and only its first part is shown.
- Alerts that come within a few seconds are one message. There are at most six in an hour, and none in the quiet hours. What waits isn't lost: it's in the next one.
- It's about new alerts that are `medium` or more. The same thing again only adds to its alert, and isn't said again. What you've looked at by then, or what's normal here, is left out.
- A message that didn't go is tried again, less and less often, and the collector says so.
- On macOS, notifications come from Script Editor, and some versions show none for a program in a terminal without saying so. Choose `window` if the test doesn't show. Linux needs `notify-send`.

![Alerts from a night of logs: one with the events behind it, then what to check about it and what could be done](images/alerts.gif)

**What to do:** `w` on an alert says what to check about it, and what could be done. hearthglyph proposes, and you decide: none of it is ever run for you.

```sh
hearthglyph detect --respond 12                          # the same for alert 12, printed
hearthglyph detect --responses                           # everything that's known, and where your own files go
hearthglyph detect --responses house.yml                 # is this file right?
sudo "$(which hearthglyph)" firewall --block 203.0.113.9       # block an address. On Windows: a terminal run as administrator, without sudo
sudo "$(which hearthglyph)" firewall --unblock 203.0.113.9
```

- The names and addresses are filled in, and the commands are for the system that the alert's computer has: PowerShell for Windows, even if you're reading it on a Mac. Most come with how to take
  them back. On the screen, enter opens a search in the store, and copies anything else.
- Names in an alert were often chosen by whoever set it off. In a command they're in quotes, and one with anything in it that could mean more to a shell leaves the command out, and says so.
- `--block` is `--apply` with one address: it shows the rules and asks, and they go back by themselves unless you keep them. What's blocked is in a small rule file of its own. If you
  use a rule file already, name it, and the address is added there. It won't block your own network or this computer's name server.
- Blocking stops new connections. What's open already may go on, so there's a command that cuts it.

A file of your own is a few lines of YAML, and comes before hearthglyph's. One with the same title takes its place:

```yaml
title: The backup signs in from outside
for: [Signed in from the internet]        # a rule's name or id, a tag such as attack.t1110, known bad, or any
check:
  - text: See when {user} signed in before
    look: {what: sign-in, user: "{user}"}
do:
  - Ring whoever looks after the backup
  - text: Stop {user} until then
    linux: sudo usermod --lock {user}
```

**Cases:** a case gathers what belongs together until you know what it was: alerts, events of any kind and your own notes.

```sh
hearthglyph detect --cases                               # the list, on a screen
hearthglyph detect --new-case "Who is trying ana's password?" --put 12 --put 14
hearthglyph detect --case 1 --note "Asked Ana. She wasn't at work that day"
hearthglyph detect --case 1 --save ana.html              # a report to read or print: .html, .md, or .json with everything
hearthglyph detect --case 1 --close "An old password in her phone"
```

- `c` puts something in a case: an alert, an event with what happened around it, one that a search found, or everything about whoever stands out. `C` on the alerts screen shows the cases.
- In a case, `w` writes a note, `x` takes something out, `o` closes it with what came of it, and `p` saves a report. Closing it marks its alerts as looked at.
- What's in a case is a copy, so it's still there when the store has dropped its oldest events. If you delete events yourself (`logs --stored --remove`), they're deleted from cases too;
  those that the store had dropped before go when you delete the case.
- While a case is open, an alert in it is brought up to date. A closed one stays as it was.
- A report has names, addresses and what people did. Only your account can read the file, so think about who you give it to.

**Which rules can work:** `--coverage` goes through the same logs, and says for each computer how many of the rules for it can work, by what they look at: those
that have had an event to look at, those that have their log but haven't had what they look at in it, and those that can't. Below is what to turn on for the rest,
with how many rules each would help, the commands, and the ones that undo them.

| On | What isn't recorded unless you turn it on |
|---|---|
| Windows | programs starting: Sysmon, which is a part of Windows 11, or the Security log's own record of them |
| Windows | all that PowerShell is given, and the commands it runs |
| Linux | programs starting: auditd, with a rule for it |
| macOS | programs starting: macOS has no log of it, so the rules for Macs can't be used |

Windows' own record of programs would also have each time hearthglyph asks Windows for a log, every few seconds while it collects. Those are left out.

hearthglyph turns nothing on. Think before you do: a record of every command has the passwords that were typed in commands, and whoever can read the log can read
those, on that computer and on the one you gather its events on.

**A rule of your own** is a small file:

```yaml
title: Somebody tried many names
author: Ana Baker
logsource:
    product: hearthglyph
detection:
    tried:
        what: unknown-user
    usual:
        address|cidr: 192.168.1.0/24
    condition: tried and not usual
level: medium
```

`product: hearthglyph` is for any event, with the fields `hearthglyph logs` shows: `what`, `user`, `address`, `program`, `message` and whatever else the
log has. With `service: oven` it's only for logs of that kind, such as a format of your own. A rule can only read, and one whose pattern would take
for ever is given up and named.

**Rules over several events** go by other rules, which say what the events are. Sigma calls them correlations. This one finds somebody who tried five names:

```yaml
title: Five names from one address
correlation:
    type: value_count
    rules: [name_tried]
    group-by: [address]
    timespan: 10m
    condition:
        field: user
        gte: 5
level: high
---
title: A name was tried
name: name_tried
logsource:
    product: hearthglyph
detection:
    tried:
        what: [sign-in-failed, unknown-user]
    condition: tried
```

| `type` | What it looks for, within the `timespan` |
|---|---|
| `event_count` | so many events |
| `value_count` | so many different values of a `field` |
| `value_sum`, `value_avg` | numbers in a `field` that come to so much, or are so much on average |
| `temporal` | something that each of its `rules` finds, in any order, or so many of them with a `condition` |
| `temporal_ordered` | the same, in the order they're listed |

The events have to have the same values in the `group-by` fields: one that doesn't have the field isn't counted, and you're told if none of them do. `aliases` are for
fields that have different names in different rules. The rules in `rules` can be over several events too, and count from when they were complete. They find nothing
by themselves, as Sigma has it, unless the rule says `generate: true`. The time slides, so ten in ten minutes are found whenever the ten minutes began. Only a condition that more events could spoil, such as
`lt: 5`, waits: its time begins with the first event, and it's told once that's over. What's found is one find for as long as it goes on, with the latest 200 events
behind it. `value_percentile` isn't read, as Sigma doesn't say how it's worked out.

`netwatch` times a TCP connection to each host (no admin rights needed, unlike ping):
`hearthglyph netwatch github.com --rounds 5` prints five rounds and a summary.
`pcap` reads tcpdump and Wireshark captures in pure Python (`--format csv` prints the flows), and
captures live on Linux, macOS and Windows: `sudo hearthglyph pcap --capture en0 --filter "port 53" --write dns.pcap`.
`--filter` works on files as well: `hearthglyph pcap capture.pcapng --filter "tcp port 443 and not net 10.0.0.0/8"`.

**Following a conversation:** `f` on a flow puts it back together, whatever order its packets came in, and
the HTTP tab lists every request with its answer. `hearthglyph pcap capture.pcapng --filter "port 80" --follow`
prints the conversations, and `--extract found/` saves the files HTTP carried. What's inside TLS and QUIC
stays private. Saved files aren't checked, so treat them as you would a stranger's.

**Who's talking:** sites are named for QUIC as well as TLS. The Handshakes tab shows how each encrypted
conversation started, with a fingerprint of the program that started it (JA4 and JA3, or HASSH for SSH): the
same program gives the same one, which helps to spot one that doesn't belong. The Devices tab lists what's on
the network by the names devices give themselves in DHCP and mDNS. HTTP/2 is read where it isn't encrypted.

**What's worth a look:** the Findings tab, the printed summary and the live screen point out trouble (packets
sent again, connections that are slow, refused or never answered, lookups that fail) and what could be
someone up to no good (TCP port scans and sweeps, traffic that calls home on the clock, passwords sent in
the open, old encryption, two devices claiming one address, a second DHCP server). Enter on one says what it
could mean, and the innocent reasons too. They're hints, not proof: a quiet list doesn't mean all is well. In
Python they're `read("capture.pcapng").findings`.

A live capture's filter runs in the kernel, so the packets it drops cost next to nothing. `--capture en0,lo0`
captures on several interfaces at once, and `any` on all of them; the list of packets then says where each came
from. For a capture that runs for days, `--write day.pcap --rotate 100MB --keep 10` starts a new file at every
100 MB (or `--rotate 1h`, every hour) and deletes the oldest of its own, so it never fills the disk.

**Your own protocols:** describe one in a JSON file, and captures decode it. This is a garden lamp's:

```json
{"name": "lamp", "title": "Garden lamps", "on": "udp port 4210",
 "fields": [
   {"name": "magic", "type": "u16", "expect": "0x4C50", "show": "hex"},
   {"name": "kind", "type": "u8", "names": {"1": "hello", "2": "level"}},
   {"name": "level", "type": "u8", "when": "kind == 2", "unit": "%"},
   {"name": "lamp", "type": "text", "length": "u8"}],
 "info": "{kind} {lamp} {level}"}
```

`hearthglyph pcap capture.pcapng --protocol lamp.json` shows the messages in the Messages tab, and each field on its
packet. Change the file, press `ctrl+r`, and both are read again. `--messages` prints them, and all of it works live
too. Filters can look inside: `--filter "lamp.level > 50"`. Descriptions have groups, repeats, choices, bits, flags
and sums over earlier fields; what's wrong with one is said by field. A description is only data: nothing in it runs.
MQTT, Modbus, NTP, STUN and Wake-on-LAN come with it: `hearthglyph pcap --protocols` says where their files are, as
examples. The full list of what a description can say is in the API reference, under `Protocol`.

**On Windows**, install [Npcap](https://npcap.com) first (Wireshark's installer offers it too).
`hearthglyph pcap --interfaces` lists what it can capture on, by the names in Windows' settings:
`hearthglyph pcap --capture Wi-Fi`, or `--capture loopback` for traffic within the computer. If Npcap was
installed for administrators only, open the terminal as administrator.

| In a filter | Keeps |
|---|---|
| `tcp`, `udp`, `icmp`, `arp`, `ip`, `ip6` | packets of that protocol (`icmp6`, `igmp`, `gre`, `esp`, `ospf` and `sctp` too) |
| `host 10.0.0.5`, `src 10.0.0.5`, `dst example.com` | packets to or from an address, or a name looked up once |
| `net 10.0.0.0/8`, `src net fe80::/10` | packets to or from a network |
| `port 443`, `dst port 8000-8100`, `port dns` | packets to or from a TCP or UDP port, a range, or a service |
| `len > 1000`, `payload = 0` | packets by size in bytes: the whole packet, or what TCP or UDP carries |
| `mqtt`, `mqtt.topic contains porch`, `lamp.level > 50` | described protocols, by what's in their messages |
| `syn`, `ack`, `fin`, `rst`, `psh`, `urg` | TCP packets with that flag |
| `port 80,443` | any of several values |
| `and`, `or`, `not`, `( )` | tests joined; `not` binds tightest, then `and`, then `or` |

`colors` prints too: `hearthglyph colors "#e04a1a" --ramp 5 --contrast "#fff"`, or
`--export gpl` for a palette your pixel-art tool can open.
See the [cookbook](COOKBOOK.md#decode-something) for more.

## Card games

Every game is a **rules object** that never touches the screen. It says what's legal, applies
moves, and describes what each player can see. The card table, the computer players and the
tests all use those rules, so a game written once works in all three. Press `?` in any game for
its full rules, or read them all in [GAMES.md](GAMES.md).

| | |
|---|---|
| ![Picking Hearts in the launcher, then passing and playing tricks](images/cards.gif) | ![Klondike, played a move at a time](images/klondike.gif) |
| ![Texas Hold'em](images/cards-holdem.svg) | ![Blackjack](images/cards-blackjack.svg) |
| ![Euchre](images/cards-euchre.svg) | ![Cribbage](images/cards-cribbage.svg) |

**Included:** Texas Hold'em, Blackjack, Jacks or Better video poker, Hearts, Spades, Euchre,
Gin Rummy, Cribbage, Crazy Eights, Go Fish, Klondike (draw 1 and draw 3), FreeCell and War. The AIs range from basic
strategy to equity estimates. Cards come in three sizes, chosen to fit the window.

**Your games keep.** An unfinished game is saved after every move you make: leave, and pick the
game again later to carry on. The launcher keeps your record in every game (won, lost, streaks);
press `s` there for the whole table.

**Make your own** with the `GameBuilder` in about forty lines ([tutorial 7](tutorials/07-card-game.md)),
or with the trick-taking engine ([tutorial 8](tutorials/08-trick-taking.md)).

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
| ![The host's lobby](images/online-lobby.svg) | ![A guest's view of the table](images/online-table.svg) |
 The same building blocks (`app.spawn`, `listen`, `connect`) are in the
toolkit for your own apps: see [tutorial 15](tutorials/15-network.md). For games in real time there's
also a quick link over UDP (`hearthglyph.term.link`), where a lost message never holds up the next.

## Realm: dungeons, quests and battles

Tile maps with symmetric shadowcasting field of view, A* and flood fill (from the toolkit's field of
view and the engine's pathfinding), drawn as pixel art: every tile a
little picture (shaded trees, cottages, gravestones, rippling water, flickering campfires) with
the heroes and monsters standing on them as sprites. `+` and `-` zoom the map: far keeps the
small sprites, middle outlines them, and close shows Kindle in full battle dress, townsfolk head to
toe and monsters drawn from their battle art. Everyone walks: a step glides to the next tile
with the feet lifting in turn, and the view follows. Dungeons are lit by real light: Kindle's own
flame (wider with the lantern), braziers and campfires that flicker, lava and ember vents that
glow, all stopped by walls, so a lit room can be seen from across a dark hall. Prefer letters?
`v` switches to a classic character map, lit the same way. The realm keeps Kindle's ember look
whatever theme you've chosen, and its talk boxes are see-through, with the map darkened behind. Dungeons and caves from the engine's
generators, where every room is reachable. Monsters with AI brains that hunt where they last saw
you, and named foes that lead their own war bands. A party with
jobs, items and equipment. Quests with goals, rewards and a quest log. An active-time battle
engine with elements, statuses, enemy tactics, boss phases and counters, with no UI of its own,
and balanced by simulation.
On screen every move has its effect: blades slash, fireballs fly and burst, ice shatters,
lightning comes down, holy light falls and healing rises, and named foes make an entrance.
Every hero and monster is pixel art, much of it imported from a hand-picked sprite sheet and
recoloured with `scripts/import_sprites.py`.

| | |
|---|---|
| ![Walking through Hearthstead](images/realm-walk.gif) | ![The Foreman makes his entrance; then a power strike, a fireball, a lightning storm and a heal](images/realm-battle.gif) |
| ![Zooming in on Kindle with + and back out with -](images/realm-zoom.gif) | ![Hearthstead](images/realm-explore.svg) |
| ![Old Bram asks for help](images/realm-quest.svg) | ![The Ashen Deep, lantern lit](images/realm-dungeon.svg) |
| ![The Drowned Vault](images/realm-vault.svg) | ![Ashmaw, the Cinder Dragon](images/realm-dragon.svg) |
| ![Talking to Orla, then buying a sword at her forge for cinders](images/realm-shop.gif) | ![Through the Ember Mine by brazier light and lantern](images/realm-light.gif) |
| ![The Ashen Deep's first floor: a sign read through a see-through box, then into the dark](images/realm-deep.gif) | |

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

![The map editor](images/mapedit.gif)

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

![The sprite editor](images/spriteedit.gif)

**Make your own adventure** from maps and sprites like these: a folder with an `adventure.json`
that names its areas, the exits between them, the money, and the foe whose defeat wins. People
can hold conversations that branch on your answers and do things: give and take, set flags that
later answers check, hand out quests, open a shop or start a fight. Events make things happen
where the party goes: a taunt, a wall that opens, an ambush. Each adventure keeps its own
saves. [Making an adventure](ADVENTURES.md) has the details.

```sh
hearthglyph new my-quest --template adventure    # a small one that works, to change
hearthglyph mapedit my-quest                     # the adventure editor: areas, exits, title, goal
hearthglyph play my-quest
hearthglyph adventures                           # every adventure you have, to play, edit or make
```

![The adventure editor: from the village to the cellar and back, then a new exit down](images/adventure.gif)
[Tutorial 9](tutorials/09-roguelike.md) builds a smaller crawler from the same pieces.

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
| ![The UFO beams the aliens down, then the chase is on](images/chase.gif) | ![Kindle against the aliens](images/chase-play.svg) |
| ![Difficulties and the best runs](images/chase-menu.svg) | |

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
| ![A run through the Hearth](images/climb.gif) | ![The Cinder Warden](images/climb-warden.gif) |
| ![The level editor: paint, then play from the cursor](images/leveledit.gif) | |

To make your own, `hearthglyph new my-game --template platformer` gives you a complete
platformer to change ([the engine's guide](ENGINE.md)), and
[tutorial 18](tutorials/18-platformer.md) builds one from nothing.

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

![Wave five of Ember Arena: frost, lightning, an inferno across every lane and holy light](images/arena.gif)

[Tutorial 19](tutorials/19-spells.md) builds a spell of your own from the same pieces.

## Ember Hold

First person in true 3D, made only with the game engine. The hearth of Ember Hold has gone cold.
Walk the Ash Road at dusk through the village to the hold's gate, past its guard golem, find the key to the forge stair in the Cinder Halls,
and put out the Cinder Warden in the Forge: it carries the key to the way out, and its stone hardly
feels bolts, so find the maul. Ash wolves run at you, spiders swarm round a black widow queen, and
wraiths come in four kinds: shades, royal wraiths that throw violet fire, armoured wraiths that blades
glance off, and a wraith king who guards the way out. The Forge's door shuts behind you. Somewhere in
the Cinder Halls a hidden shrine holds a cinder lord. Your weapons, bolts, embers and health come with you from level to level, and a fall
starts that level again with what you brought. Aim with the mouse, or use the keys (`o` changes
them). Each level keeps a best time, and `0` shows the achievements.

![Up the Ash Road at dusk, through the village, with ash wolves on the way](images/hold.gif)

```sh
hearthglyph hold                      # play
hearthglyph hold 3                    # start in the Forge, with only a sword
hearthglyph worldedit my-hold.json    # make a level: F5 fights in it
hearthglyph armouryedit               # make weapons and enemies, and try them in an arena
```

The levels, the enemies and their models are files in `hearthglyph/games/hold/levels/`, made with the
level, armoury and model editors. `hearthglyph new my-game --template shooter` starts a game like it.

## Ember Front

Real-time strategy, made only with the strategy engine. The last of the raiders hold the east,
behind a ford, a frozen lake and a lava flow, with a storm spire at Ashfall. The campaign is four
missions, each opening when the one before is won, and each bringing something new: building a
base and a squad in *First light*; medics and an APC getting a squad over a guarded ford in *The
ford*; rocketeers and hackers against a tank works in *Cold iron*; and their storm spire, which
charges and strikes anywhere, in *Storm over Ashfall*. A skirmish is any map (the river crossing,
Frost pass, Ashfall, or yours) on either side, against the computer at five levels. Every unit is a
sprite up close, every fight has its sounds, and missions keep best times; there are achievements
too.

![An Ember Front skirmish on Ashfall up close: armoured squads, tanks and a buggy fighting by the lava](images/front.gif)

```sh
hearthglyph front                     # play
hearthglyph front 3                   # straight into Cold iron
hearthglyph rtsmap maps/mine.json     # make a map of your own...
hearthglyph front maps                # ...and fight a skirmish on it
```

The maps and missions are files in `hearthglyph/games/front/`: maps for the map editor, missions
in the mission format, with their briefings, objectives and triggers. `hearthglyph new my-game
--template strategy` starts a game like it, with two maps, a mission, rules with a unit of its own and
the editors, and [tutorial 25](tutorials/25-emberford.md) builds a smaller one from the pieces.

## Ember Banners

Grid tactics made only with the tactics engine. Mordane's black knights hold the river country,
and Hale leads the white knights back through four battles: over *The ford*, up to *The hill
fort*, along *The marsh road* where riders on dark wings hunt, and to *The black gate*, where
Mordane himself waits. In each, fell the other side's captain and keep Hale alive. Your units
carry their levels from battle to battle, Tamsin, Ilsa on her griffon and Bram join on the way,
and one who falls is gone for good, unless you fight that battle again straight away to save
them. Any battle can be practised with nothing kept, and there are achievements.


![Ember Banners: the title, then the ford fought up close](images/banners.gif)

```sh
hearthglyph banners                   # play
hearthglyph banners 3                 # practise The marsh road
hearthglyph tacticsmap hearthglyph/games/banners/battles/4-the-black-gate.json   # see how one's made
```

The battles are files in `hearthglyph/games/banners/battles/`, made for the battle-map editor.
`hearthglyph new my-game --template tactics` starts a game like it, with two battles, jobs with one of
its own and the editors, and [tutorial 26](tutorials/26-causeway.md) builds a smaller one from the
pieces.

## Ember Crypt

A first-person crawl made only with the game engine: below the hearth, the cellar stair goes
down to a drowned crypt, and under that is the hall the Warden keeps. In each, find the gold key,
open the locked door and get out. Rats rush you, ghouls shuffle after you, wisps keep their
distance and throw sparks, and the Warden takes a lot of putting down. Swing with `x` when they're
close, cast an ember bolt with `z` (embers come back slowly), pick up hearts and ember flasks,
and ride the lifts up to the ledges. Each dungeon keeps a best time, and there are achievements
(`t`).

```sh
hearthglyph crypt                     # play
hearthglyph dungeonedit my-crypt.txt  # draw a dungeon: F5 plays it, F6 from the cursor
hearthglyph crypt my-crypt.txt        # play it
```

| | |
|---|---|
| ![Through the Warden's Hall with the key: the Warden, and the way out](images/crypt.gif) | ![The dungeon editor: the view from inside turns, water is painted, then played from the cursor](images/dungeonedit.gif) |

The dungeons are text files, one character a square, painted in the dungeon editor with a view
from inside beside the map ([the engine's guide](ENGINE.md#dungeons-drawn-as-text)).
`hearthglyph new my-crawl --template dungeon` gives you a crawl of your own to change, with two
dungeons and a creature of its own, and [tutorial 21](tutorials/21-crawl.md) builds one from the
pieces.

## Ember Duel

A fighting game in the Kindle world, made from files the engine reads: Kindle, all-round;
Hollis the miner, slow and heavy; Pip, small and quick; and the Lamplighter, tall, with the
longest reach. At the top of the arcade ladder waits the Cinder Warden. Each fighter has two
other costumes, six combo trials and an ending; five stages, from the Hearth to the Ember Mine
and Ash Peak.

```sh
hearthglyph duel                      # arcade, versus, two players, online, training, trials, replays
hearthglyph duel --host               # play someone on another computer: shows an address and a key
hearthglyph duel --join 192.168.1.20 --key k7mq-2xwd-p4tn-9hvc
```

| | |
|---|---|
| ![Kindle and Pip in the Ember Mine, the computer playing both](images/duel.gif) | ![Training: boxes on, the dummy blocking, then a sweep](images/training.gif) |

![Online: both players' screens side by side, choosing their fighters, then the fight](images/online.gif)

![The move editor: the kick frame by frame, its startup changed, its hit box moved and widened](images/moveedit.gif)

The fighters are files in `hearthglyph/games/duel/fighters/`, the stages in `stages/` and the
endings in `endings.json`: open them in `hearthglyph fighteredit`, `moveedit` and `stageedit`.
The menu sets the computer's level (← →) and turns sidesteps on. **Play online** hosts or joins a fight
between two computers: both choose their fighters, the host the stage, with rematches and
replays ([how to set it up, at home or across the internet](ONLINE.md), and
[how it works](ENGINE.md#hosting-joining-and-choosing-together)). Games made with the fighter template have it
too, and [tutorial 28](tutorials/28-volley.md) makes a game for two computers from scratch.
`hearthglyph new my-fighter --template fighter` starts a fighting game of your own the same
way: two fighters, a stage and endings, ready to change, and [tutorial 22](tutorials/22-fighter.md)
builds one in code: a fighter with a move of its own, a stage, a ladder with a boss. The [engine's
guide](ENGINE.md#fighting-frame-data) covers the fighting engine from frame data up.

## Ember Delve

A roguelike under a town. The hearths of Emberwell went cold when the Cinder Warden carried the
Ember Heart down the old well; climb down six floors, new every game (rooms on some, caves on
others), and carry it back up. You see only what's in your line of sight, and remember what
you've seen. Rats, bats, ember slimes, goblin packs, skeletons and cinder wisps sleep until they
see you, then chase you down, and the cowardly ones run off when hurt. Everything they drop
comes with a rarity and affixes (*Keen Sword of the Bear*), to wear or sell your life for.

```sh
hearthglyph delve                     # arrows move and fight, g picks up, > < stairs, i your pack
```

| | |
|---|---|
| ![A moment in Emberwell, then the first floor: fights, a sword and chain mail found and worn](images/delve.gif) | ![The monster editor: the Cinder Warden's attack lowered and raised as the odds of beating it swing, then a goblin fought](images/monsteredit.gif) |
| ![The generator lab: rooms, caves, terrain and maps learnt from an example, a few seeds each](images/genlab.gif) | ![The minds gallery: a guard spots you, chases and hits, then runs off wounded; goblins weigh their needs](images/minds.gif) |

Above, the townsfolk keep to their day: the smith at the anvil, the innkeeper serving, everyone
at the inn of an evening. Walk into someone to talk; a `!` has a job for you (a hunt below, an
errand in town). Rest at the inn and buy potions at the shop. It's made only with the engine's
public pieces: [generation](ENGINE.md#procedural-generation), [field of view](API.md#field-of-view),
[pathfinding](ENGINE.md#pathfinding), [minds](ENGINE.md#minds-behaviour-trees-and-utility-ai),
[loot](ENGINE.md#loot), [places and quests](ENGINE.md#places-names-overworlds-and-towns), and
the turn-based [roguelike engine](ENGINE.md#a-roguelike) that ties them together.
`hearthglyph new my-delve --template roguelike` starts one of your own, made of three files
(how deep and what for, the monsters, the loot) that `hearthglyph monsteredit` and
`hearthglyph lootedit` change, and [tutorial 23](tutorials/23-roguelike.md) builds a small one in
code, with rules of its own.

## Ember Fall

A falling-block puzzle that burns. Pieces of kindling, each cell an ember glowing from inside and flickering on its own, fall into a
pit ten wide: move them, turn them, drop them, hold one for later, and fill whole rows. A piece
flares white-hot as it lands and cools to its colour, embers puffing out from under it. A full row catches fire and burns away
cell by cell, sparks flying up, and the rows above drop into its place. Some pieces carry a
cinder, a glowing cell: when its row burns, the cinder detonates, blasting the cells around it
away with a shake, and what's left above settles into the gaps; if that fills another row, it
burns too, a chain worth half as much again each time. Now and then a brand falls, a piece of
five cells. Every ten rows the level rises and the pieces fall faster; the best score is kept.

```sh
hearthglyph fall
```

![Ember Fall: pieces landing with a flare, two rows burning away, a cinder going off and what's left settling](images/fall.gif)

`hearthglyph new my-bricks --template blocks` starts a falling-block game of your own: its pieces
(their cells, their colours, which come now and then, how often one carries a cinder) are in
`pieces.json`, and `python game.py --pieces` draws them all to check. `FallGame` takes
`shapes`, `brands` and `cinders`, and `FallScene` a game to make, a title and a name to keep its
best score under.

## Ember Hearth

A match-three that feeds a fire. The board is eight by eight, full of kindling, coal, embers,
flame, runes and spirits. Move with the arrows, press enter to pick a piece up and an arrow to
swap it with its neighbour: if that makes a line of three or more, the line burns away in licking
flames, the pieces above tumble into the gap, new ones drop in from the top, and any lines they
make burn too, a chain worth more each time. A swap that makes nothing slides back and costs no
move. Four in a line leaves a brand behind, which burns its whole row or column when it goes; an
L or a T leaves a firepot, which bursts three by three; five in a line leaves a blaze, which,
swapped with any piece, burns every piece of that kind. Every burnt piece feeds the hearth beside
the board: fill it before the moves run out and it flares, the moves fill up again and the next
level asks for more. `h` shows a move if you're stuck, a board with none left is shaken up, and
the best score is kept.

```sh
hearthglyph hearth
```

![Ember Hearth: moves made one after another, lines burning in licking flames, pieces tumbling into the gaps, and the hearth filling until it flares](images/hearth.gif)

`hearthglyph new my-gems --template match` starts a match-three game of your own, its pieces (a
name, a symbol and a colour for each, from three kinds to eight) in `pieces.json`. `HearthGame`
takes `kinds` of your own, and `HearthScene` a game to make, a title and a name.

## Ember Drive

A road racer at night. Your car is metallic black, with ember tail lights, an ember strip
between them and fire pouring from its exhausts; the road winds and climbs towards a horizon
glowing like coals, braziers flickering beside it and dead trees beyond. Steer with the arrows,
hold `↑` for speed and `↓` to brake (the throttle stays on by itself at first, as not every
terminal says when a key is let go: `a` switches it). Get as far as you can before the clock
runs out; every lap of the course puts forty seconds back. Passing other cars and running flat
out stoke the kindle meter, and when it's full, space burns it: a boost, the flames growing
and licking off the car's corners. Hit the scenery and you spin out; run into the back of a car
and you're slowed. The best distance is kept. It's built on the
[pseudo-3D road](COOKBOOK.md#a-racing-road-and-a-mode-7-floor) that `hearthglyph road` shows.

```sh
hearthglyph drive
```

![Ember Drive: the black car through bends and over a hill at night, passing cars, the kindle filling and burning for a boost](images/drive.gif)

`hearthglyph new my-race --template racer` starts a racer of your own, its course in
`course.json`: the road piece by piece (straights, bends, hills), the clock, the other cars, the
scenery, the road's colours and your car's. `road_from` makes a road from such a list, `DriveGame`
takes it with `rivals`, `scenery`, `start_time` and `lap_time`, and `DriveScene` a game to make, a
title, a name, `colours` and `car`.

## Ember Wing

A shoot-'em-up through the ash fields. Your ship is dark gunmetal, with orange running lights
on its wings and nose and an engine burning orange, and it fires red lasers. Waves of ash drones
sweep across, dive in a V and weave down in pairs; gunships hold the top of the screen and fire
embers back at you; cinder rocks tumble through. Every fifth wave a warden ship comes, its core
glowing, firing aimed bursts, fans and rings in turn. Shoot what comes and catch the sparks that
fall from it: a second and third laser, or a shield that takes one hit. Losing a ship costs a
laser and leaves you safe for a moment; lose all three and it's over. Fly with the arrows; space
fires, or `f` leaves it firing by itself. The best score is kept.

```sh
hearthglyph wing
```

![Ember Wing: the ship with three red lasers against a warden firing rings of embers back, until the warden falls in a burst](images/wing.gif)

`hearthglyph new my-wing --template shmup` starts a shoot-'em-up of your own, its game in
`waves.json`: the kinds of wave in the order they come round, how often a warden comes, when the
gunships join, how many ships, and your ship's and lasers' colours. `WingGame` takes `waves`,
`lives`, `warden_every` and `gunships_from`, and `WingScene` a game to make, a title, a name,
`ship` and `laser`.

## Ember Beat

A rhythm game to the games' own songs. Notes fall down four lanes in time with the music: the
kick drum down the left, the snare and toms down the right, the tune in the middle two, lower
notes left and higher right. Press `d f j k` (or the arrows) as each reaches the line: right on
the beat is perfect, a little off good, further off ok, and one let past a miss. Hits in a row
build a combo that multiplies the score, the line throbs on every beat, and the song's spectrum
dances beside the score. Easy keeps to the beat, normal adds the off-beats, hard everything, and
the best score for each song and difficulty is kept. If the notes feel early or late on your
speakers, `-` and `=` in the menu move them ten milliseconds at a time. The charts come from the
songs themselves, so a song written in the tracker can be played.

```sh
hearthglyph beat                      # choose a song and how hard
hearthglyph beat march hard           # straight in
hearthglyph sequencer                 # a beat on a grid, saved as a song the tracker opens
```

| | |
|---|---|
| ![Ember Beat: the march on normal, perfect after perfect, the combo climbing, the line throbbing on the beat, the song's spectrum beside the score](images/beat.gif) | ![The step sequencer: a random beat played with the head running along it, a lead note added as it goes](images/sequencer.gif) |

`hearthglyph sequencer` is a step sequencer: eight rows (kick, snare, hat, tom, bass, lead, bell
and power chords) of sixteen steps, switched on and off, accented, played round and round, with
changes heard from the next time round so the beat never stops; `r` makes a random beat to start
from, and ctrl+s saves it as a song, a channel a row. `hearthglyph new my-drums --template rhythm`
starts a rhythm game of your own, with two songs to change and room for more, and
[tutorial 27](tutorials/27-bonfire.md) builds a fire you feed in time with the music: sounds and a
song of its own, layers changing on the bar, a stinger, ambience and captions.

## Visual novels

Stories written as plain text: scenes, people speaking, narration, choices that go to other
scenes, flags that remember what you chose, and endings. A few short words set the stage (the
background, who stands where and how they look, music, sounds, a shake or a flash), and the
reader shows it: the background drawn each frame, the one speaking bright and the rest dimmed,
the words typing out in their voice, with a read-back of what's gone, reading on by itself,
skipping to the next choice, saves, and the endings you've found. A mistake in a story names its
line. `hearthglyph novel my.story` reads any story; [the guide](ENGINE.md#visual-novels) shows how
to write one.

The story editor (`hearthglyph storyedit my.story`) shows the text beside a map of every scene and
where it leads, redrawn as you type: the scene your cursor is in is lit, with the endings still
reachable from it, jumps to scenes not yet written are marked, and mistakes are listed as you
make them. It plays the story from the start or from the scene you're in, and follows a jump to
its scene. `hearthglyph storyedit talos` opens a copy of Lady Talos's script, played with her art.

`hearthglyph new my-tale --template novel` starts a visual novel of your own: a short story in
`story.story` (a lighthouse keeper, her apprentice, a storm and a ship, and two endings), portraits
to draw in the sprite editor (one file for each mood, a blink in a sprite's frames), backgrounds
that move, written in `backgrounds.py`, `python game.py --edit` for the story editor, and tests
that read every path to every ending, and the story in Spanish as well (`python game.py --lang es`).

A story can be read in other languages. Its translation is a file beside it (`my.es.story`)
holding every line the reader sees, each followed by its translation; only the words change, so
saves carry across languages. `hearthglyph translate my.story es` writes it ready to fill in and
brings it up to date when the story changes, keeping what's done; the story editor shows how many
lines each scene still has to translate and plays it in that language; and
`hearthglyph novel my.story --lang es` reads it. Lady Talos comes in Spanish
(`hearthglyph talos --lang es`), as does the template's story, to show how it's done.

The games' own words (menus, key hints, titles, messages) come in Spanish too: choose it in
Options → Language, or run any game with `--lang es`, and Lady Talos follows when the language
has a translation of her story. The words are kept in `hearthglyph/games/words/es.words`, each
English line followed by its Spanish; `hearthglyph translate words fr` starts another language
(or brings one up to date), and any language with a words file shows in the Options list.
The toolkit does the same for programs made with it: see
[Your program in other languages](COOKBOOK.md#your-program-in-other-languages).

![The story editor on Lady Talos's script: the map lighting the scene the cursor is in, a jump to a scene not yet written marked in red, then the story played from that scene](images/storyedit.gif)

## Hearth Kingdom: Lady Talos

A visual novel. Lady Talos, heir of the Kingdom of Hearth, holds Helms Gate with the twenty
knights she has left. The void knights hammering at the doors were her father's own; their
commander, Vlad Wilhelmson of the Honor Guard, crowned himself in the void and stole the colour of
her birthstone, pink tourmaline, for its light. Now he wants the heir of Hearth. Her choices
decide who stands with her, what she says to him, and what she does at the gate's plasma core,
and they lead to one of four endings; the endings found are kept. Everyone is drawn as pixel art
in their moods (Talos with her ring-guarded magenta blade and honeycomb holo-shield, Captain
Halloran, the Azure Knights, the Honor Battalion and Vlad in his crown of darkness), the
backgrounds move (alarm lights, falling dust, a swinging lamp, the dawn), and everyone speaks in
a voice of their own. The story is a plain text file, `hearthglyph/games/stories/talos.story`,
read by the [visual novel engine](ENGINE.md#visual-novels).

```sh
hearthglyph talos
hearthglyph talos --lang es          # in Spanish
```

![Hearth Kingdom: Lady Talos: the alarms at Helms Gate, Talos taking the report, then Vlad Wilhelmson at the breach, his knights' eyes burning her stolen pink](images/talos.gif)

## Lady Talos: Into the Moor

A deckbuilder that follows on from the gate that held. Lady Talos leads the Azure Guard into
Envordius Moor, fight by fight, to the heart of it, where Vlad Wilhelmson waits. Start with ten
cards and climb sixteen floors of battles, elites, rests, shops, shrines and forges, taking a new
card after every win, to face him at the top. Every elite also gives up an arm to carry into
every fight (a tempered ring guard, a honeycomb emitter, a charged plasma cell, a storm
gauntlet and more), and the forge upgrades cards twice and tempers arms twice, for gold; the
void grow tougher the deeper she goes. Each turn brings three energy and five cards: attacks,
skills that guard and help, and powers that stay for the rest of the fight. The void show what
they'll do next, so you choose whether to strike first or raise the shield.

Every card has a picture drawn in code, large beside the hand: faces with their weapons (Talos
and her ring-guarded blade, flames running along it; Captain Halloran in the great helm; Sera,
Kestrel and Brannoc), weapons alone (the honeycomb holo-shield, the plasma core, the winged
crest) and the moor itself. Talos faces the void across the field, the void close up with their
weapons (soldiers, archers, assassins, guards, lancers, rocketeers, battalion heavies) and Vlad
at the top. The climb is kept between places, and the cards and foes are data,
`hearthglyph/games/decks/moor.json`, played by the [deckbuilding engine](ENGINE.md#deckbuilders).
It speaks Spanish too (Options → Language, or `--lang es`).

```sh
hearthglyph moor
```

`hearthglyph new my-deck --template deck` starts a deck game of your own on the same screen: a
warden in the Thorn Wood, her cards, arms and foes in `deck.json`, their pictures as sprites to
draw in the sprite editor, and tests that play a whole climb through.

![Lady Talos: Into the Moor: the march begun, the first fight against a void soldier and archer, the cards looked through and drawn large, Tourmaline Strike aimed at the archer, the shield raised, and the void's turn](images/moor.gif)

## Lady Talos: The Northern Deep

A metroidvania. Under the moor the void goes down and down, and somewhere at the bottom is what
Vlad Wilhelmson's power came from. Talos goes down to end it: through the Black Glass Halls, the
Drowned Vaults and the Throne of Stolen Light, twenty-six rooms in three places. Eight powers wait
along the way, each opening somewhere she couldn't go before: the map of the deep, the void-dash
across the Chasm's spikes, wall climbing up the Sluice, the tourmaline lantern for the dark rooms,
the tempered edge that breaks the pink crystal, the double leap, the holo-shield against the
Gauntlet of Bolts, and the plasma core that breaks the void's seals. Hearts hide where only a
later power reaches; shrines keep the game; the Void Warden, the Glass Sentinel and the Lancer
Captain guard the way, and the Hollow Crown waits at the end. Talos runs and leaps as pixel art
in every move she makes, with her blade, her cape and her silver hair, and each place has its
own stone, what's behind it, and its own song. The world is a JSON file,
`hearthglyph/games/deep/world.json`, played by the [metroidvania engine](ENGINE.md#metroidvanias).

```sh
hearthglyph deep
```

`hearthglyph new my-mine --template vania` starts a metroidvania of your own: a miner going down
an old mine to the Coal Wyrm, six rooms drawn as rows of tiles in `world.json`, two powers, their
pictures as sprites to draw in the sprite editor, and `python game.py --check` to say whether it
can still be finished as you change it.

![Lady Talos: The Northern Deep: Talos at the shrine in the Descent, running into the Glass Gallery, her blade sweeping, then the Void Warden at his gate](images/northdeep.gif)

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
              sockets, ports, scan, firewall, logs, detect, netwatch, pcap, colors
  cards/      cards, hand evaluation, rules objects, builder, trick engine, table UI
    games/    the fourteen built-in games
  realm/      geometry, tiles, maps, dungeons, world, RPG model, bestiary, battles, UI,
              the map editor and the sprite editor
  engine/     foundations for real-time games: the fixed-timestep loop, entities and parts,
              the spatial hash, collision and physics, cameras, animation, developer tools,
              scripted sequences, replays and ghosts, settings, controls and achievements,
              the level editor, first person (sectors, dungeons, creatures, the dungeon editor),
              true 3D (maths, meshes, the renderer),
              fighting (frame data, versus, rollback, stages, training, select, arcade, trials),
              worlds and minds (pathfinding, generation, behaviour trees, loot, places, town
              life, quests, the roguelike)
  games/      launcher (with Kindle), showcase, Alien Chase and its pixel art, Ember Climb,
              Ember Arena, Ember Crypt, Ember Hold, Ember Front, Ember Duel, Ember Delve, Ember Beat,
              Ember Fall, Ember Hearth, Ember Drive, Ember Wing, Hearth Kingdom: Lady Talos
              (talos, talos_art and stories/), Lady Talos: Into the Moor (moor, moor_art
              and decks/), Lady Talos: The Northern Deep (deep, deep_art and deep/)
docs/         guides, tutorials, reference and generated pages
examples/     the finished tutorial programs (t01–t28)
scripts/      make_reference.py (generated docs), make_screenshots.py, make_gifs.py, make_brand.py
tests/        the test suite (runs headless in seconds)
```
