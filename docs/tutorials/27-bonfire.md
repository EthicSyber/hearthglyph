# 27. Sound of your own

**You'll build** the bonfire. A fire burns low in the dark while a fiddle tune goes round. Press
space on the beat to feed it: it crackles and climbs. Press off the beat and it sinks. Keep it fed
for eight beats and the drums come in on the next bar, with a chime over the top, until you miss
again. Along the way, you use:
- sounds of your own, made from the synth's settings;
- a song written in code, with an intro and layers of channels;
- `Music` playing it, changing layer on the bar and playing a stinger;
- keeping time with the music: the beat, a pulse and the beats as they come;
- an ambience bed under it all;
- captions, so the game can be played without hearing it;
- the song saved for the tracker.

The finished program is [`examples/t27_bonfire.py`](../../examples/t27_bonfire.py).

```sh
python examples/t27_bonfire.py
python examples/t27_bonfire.py --save bonfire.json
```

Everything here comes from `hearthglyph.term.sound`, `hearthglyph.term.music`,
`hearthglyph.term.ambience` and `hearthglyph.term.soundview`, and [Sound](../ENGINE.md#sound) and
[Music](../ENGINE.md#music) in the engine's guide cover them in more depth. For a whole game to
start from, `hearthglyph new my-game --template rhythm` makes a rhythm game with two songs, best
scores and the tracker and sequencer to write more. Ember Beat (`hearthglyph beat`) is the same
game with the games' own songs.

## Sounds of your own

A `Sound` is a wave, a pitch, an envelope and what shapes it. Three are this tutorial's own:

```python
SPARK = Sound(wave="noise", freq=6000, sustain=0.01, release=0.12, highpass=1500, drop=(12, 0.03), volume=0.5,
              name="spark")
CHIME = Sound(wave="sine", freq=1320, fm=(3.5, 0.6), decay=0.6, level=0, sustain=0.6, release=0.3,
              echo=(0.18, 0.4), volume=0.4, name="chime")
FIZZLE = Sound(wave="pink", sustain=0.05, release=0.25, lowpass=900, sweep=200, volume=0.35, name="fizzle")
```

The spark is a burst of high noise, the highs kept by `highpass` and a quick `drop` in pitch at
its start. The chime is a sine bent by a second wave (`fm`) into a bell, decaying to nothing
(`level=0`), with an `echo`. The fizzle is soft pink noise whose filter sweeps down from 900 Hz to
200, as a fire dies. `hearthglyph sounds` is the place to find settings like these by ear. Its
panel shows the Python for the sound you've made, ready to paste in.

## A song, in code

A song is channels, patterns of rows with a cell for each channel, and an order. This one has an
intro (the bass alone, once) and two layers:

```python
return Song(title=TITLE, bpm=100, patterns={"I": intro, "A": pattern(tune, bass), "B": pattern(low, bass2)},
            intro=["I"], order=["A", "B", "A", "B"],
            layers={"embers": ["lead", "bass"], "blaze": ["lead", "harmony", "bass", "drums"]})
```

A cell is a note (`"A5"`), a note with how loud (`"A2 7"`), a drum (`"kick"`), or nothing, so the
note before goes on. The four channels are the ones a new song has: a lead, a harmony, a bass and
drums. A layer is a set of them to play, here the tune and bass alone (the embers) or everything
(the blaze).

## Playing it, and changing layer on the bar

```python
self.music.play(song(), layer="embers")
...
self.music.layer("blaze", on="bar")           # the drums come in on the next bar
self.music.sting(CHIME, on="bar", duck=0.6)
```

`play` starts the intro, then the order, round and round, with only the embers' channels.
`layer(..., on="bar")` waits for the next bar and brings the others in, carrying on from where
the song is. `sting` plays the chime on the same bar with the music ducked under it. Both happen
in `music.update()` when the bar comes, so the scene calls it each frame.

## Keeping time

```python
def on_beat(music: Music, within: float = 0.18) -> bool:
    part = music.beat() % 1.0
    return part <= within or part >= 1 - within
```

The scene says `animated = True`: it changes without a key being pressed (the flames, the
music's beat), and a scene that does must say so, or the terminal only redraws it when a key
comes in. `music.beat()` is how many beats into the song it is: 3.1 is just after the fourth. A press
counts as on the beat within a fifth of a beat either side. The flames flicker with
`music.pulse()`, which is 1 on each beat and falls away, and `music.new_beats()` says how many
beats began since the last frame, so the fire can burn down a little every bar when nobody feeds
it.

## A bed under it, and captions

```python
self.ambience.play("fire", fade_in=2)
self.captions.names.update({"spark": "fire crackles", "chime": "chime", "fizzle": "fire sinks"})
self.player.captions = self.captions
self.captions.attach(self.app)
```

The ambience loops a fire's low roar with crackles coming and going over it. With captions on
the player, every sound it plays is written in the bottom right of the screen, such as
`[fire crackles ×3]` or `[fire sinks]`, so someone who can't hear the game can still tell how
they're doing. The music and the ambience follow the player's buses (`follows=self.player`), so
turning down `player.set_bus("music", 0.5)` turns down the song.

## Saving the song

```python
save_song("bonfire.json", song())
```

`python examples/t27_bonfire.py --save bonfire.json` writes it, and `hearthglyph tracker
bonfire.json` opens it: change the tune there, and the tracker keeps the intro and the layers.
`W` in the tracker writes it as a MIDI file for any music program.

## Testing it

The scene takes its music, player and ambience, so a test gives it ones that only listen and a
clock it moves itself:

```python
now = [0.0]
player = Player(command=heard.append, enabled=True, clock=lambda: now[0])
music = Music(Player(command=lambda p: None, enabled=True), clock=lambda: now[0], follows=player)
scene = mod.play(records, music=music, player=player, ambience=amb)
for i in range(1, 9):
    now[0] = i * s.beat_seconds + 0.02         # just after each beat
    app.feed(Key("space"))
    app.step(dt=0)
assert scene.blazing and music.layer_name == "embers"     # the drums wait for the bar
```

The tutorial's test in `tests/test_examples.py` plays eight beats, moves the clock to the bar and
checks that the layer changed and the music ducked under the chime, then presses off the beat
and checks the fire sank and its caption showed.
