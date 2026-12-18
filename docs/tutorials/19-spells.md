# 19. An ability of your own

**You'll build** Ember Lance: embers gather in the caster's hand, a bolt of fire flies at a
training dummy, sparks and a shockwave burst where it lands, and the dummy burns for a moment
after. You'll make its sound by ear, change ready-made particles and add behaviours to them,
write the ability as phases of cues, and play it with shake, hit-stop, flashes and sound. You'll
also change one of the 45 ready-made abilities, and open your own in the FX editor.

The finished program is [`examples/t19_spells.py`](../../examples/t19_spells.py).

```sh
python examples/t19_spells.py             # 1, 2 and 3 cast; q quits
python examples/t19_spells.py --save      # writes ember-lance.json
hearthglyph fxedit ember-lance.json       # and edit it while it plays
```

## The pieces

0.11 added four layers, each built on the one before:

| | |
|---|---|
| `hearthglyph.term.particles` | emitters, shapes and behaviours, and 21 ready-made particles (`hearthglyph particles`) |
| `hearthglyph.term.sound` | a synthesiser and a player (`hearthglyph sounds` makes sounds by ear) |
| `hearthglyph.term.abilityfx` | an ability's look as data: phases of cues, played by a `Cast` |
| `hearthglyph fxedit` | the editor for that data, with a stage that plays it |

## A sound of its own

Open `hearthglyph sounds`. Press 4 for a random power-up, then shape it with the sliders: a saw
wave, the pitch sliding up, a little vibrato, the low-pass rounding off the top. When it sounds
like a lance charging, press `c` to copy the Python:

```python
LANCE = Sound(wave="saw", freq=180, slide=900, vibrato=(0.06, 22), attack=0.05, sustain=0.25,
              release=0.15, volume=0.45, lowpass=2400)
SIZZLE = Sound(wave="noise", freq=6000, slide=-8000, sustain=0.1, release=0.4, volume=0.4,
               highpass=1200)

self.sounds = Player(volume=0.7)
self.sounds.add("lance", LANCE)        # now an ability can ask for "lance" by name
self.sounds.add("sizzle", SIZZLE)
```

A `Player` plays through the computer's own player without waiting. Where there's no player it
stays quiet, so the same code runs everywhere.

## Phases and cues

An ability is phases in order. Each phase lasts a while and holds cues that fire as it starts:

```python
EMBER_LANCE = AbilityFX("ember lance", [
    Phase("wind-up", 0.45, [...]),
    Phase("travel", 0, [...]),          # 0: it lasts as long as the flight
    Phase("impact", 0.3, [...]),
    Phase("linger", 1.0, [...]),
], element="fire")
```

The wind-up gathers embers. `"ember"` is a ready-made particle; `changes` give it a ring to be
born on and replace its behaviours with one that pulls them into the caster:

```python
{"particles": "ember", "at": "caster", "changes": {
    "shape": {"Ring": {"radius": 5}}, "rate": 60, "life": [0.3, 0.5], "colors": EMBERS,
    "behaviours": [{"Attract": {"target": "caster", "strength": 90}}]}},
{"sound": "lance"},
{"flash": {"who": "caster", "color": "#ffcf5a", "seconds": 0.45}},
```

`"behaviours"` replaces the preset's own and `"add_behaviours"` adds to them. A behaviour's
`"target"` can be `"caster"`, `"target"` or `"projectile"`, and follows them as they move.

The travel phase is the projectile, with a trail of flame that follows it:

```python
{"projectile": {"glyph": "➤", "color": "#fff6c8", "speed": 55, "arc": 0}},
{"particles": "flame", "at": "projectile", "changes": {"width": 1, "rate": 80, "colors": EMBERS}},
```

The impact is where the game happens: `{"event": "hit"}` tells your code it landed, and the
rest makes it feel like it did:

```python
{"particles": "spark", "at": "target", "changes": {"burst": 60, "colors": EMBERS}},
{"particles": "shockwave", "at": "target", "changes": {"colors": EMBERS}},
{"event": "hit"}, {"sound": "sizzle"}, {"sound": "thud", "volume": 0.6},
{"shake": 0.5}, {"hitstop": 0.07},
{"flash": {"who": "target", "color": "#ffffff", "seconds": 0.2, "alt": "#ff8c42"}},
```

What lingers can come later in its phase with `"after"`:

```python
{"tint": {"who": "target", "color": "#ff8c42", "seconds": 1.0}},
{"event": "burn", "after": 0.5},
```

## Casting it

```python
def cast(self, key):
    name, look, damage = SPELLS[key]

    def cue(event, cast):                   # the ability tells us what happens when
        if event == "hit":
            self.dummy_hp -= damage
        elif event == "burn":
            self.dummy_hp -= 2
    self.casts.append(Cast(look, self.caster, self.dummy, particles=self.fx, shake=self.shake,
                           flash=self.flash, hitstop=self.hitstop, sounds=self.sounds, on_event=cue))
```

Each frame, the scene moves everything on and draws it:

```python
def update(self, dt):
    self.shake.update(dt)
    self.flash.update(dt)
    dt = self.hitstop.scale(dt)             # a heavy blow stops time for a moment
    for c in self.casts:
        c.update(dt)
    self.casts = [c for c in self.casts if not c.done]
    self.fx.update(dt)

def draw(self, s):
    dx, dy = self.shake.offset()
    s.text(self.dummy[0] + dx, self.dummy[1] + dy, "█", self.flash.tint(self.dummy, "#8a7060"))
    for c in self.casts:
        c.draw(s, (-dx, -dy))               # the projectile and any beam
    self.fx.draw(s, origin=(-dx, -dy))      # the particles
```

`flash.tint(thing, colour)` gives the thing's colour while it's flashing or tinted, and its own
colour otherwise. The caster and target are the keys, so a game passes the entities (or their
positions) it already has. With reduced motion on, the shake, hit-stop and screen flashes are
left out and everything else plays.

## Changing a ready-made one

Every element comes in five kinds (`bolt`, `beam`, `burst`, `strike`, `aura`), and they're the
same data. Drain is the shadow beam with its lingering smoke pulled back to the caster:

```python
look = ELEMENT_FX["shadow"]["beam"].copy()
for cue in look.phase("linger").cues:
    if cue.get("particles"):
        cue["at"] = "target"
        cue["changes"]["add_behaviours"] = [{"Attract": {"target": "caster", "strength": 70}}]
```

## In the editor

`python examples/t19_spells.py --save` writes `ember-lance.json`, and `hearthglyph fxedit
ember-lance.json` opens it. Space plays it; the timeline shows each phase and cue, and the
inspector changes them while you watch. Ctrl+P adds behaviours and shapes to particles. Saved,
it loads back with `AbilityFX.load("ember-lance.json")`, so a game's abilities can live in files
that you tune without touching the code.

## Testing it

```python
def test_ember_lance_hits_and_burns():
    sc = Training()
    App(sc, headless=(64, 16)).step()
    cast = sc.cast("1")
    while not cast.done:
        cast.update(1 / 30)
        sc.fx.update(1 / 30)
    assert sc.dummy_hp == 100 - 12 - 2
```

Tests are silent (the player doesn't play under pytest unless `HEARTHGLYPH_SOUND=1`), and a
`Cast` runs the same with or without a screen.

## Where next

- Give a game's abilities their looks: Ember Climb's Cinder Warden spits its sparks with code; it
  could be an `AbilityFX` in a file instead.
- Make a `strike` for melee hits: no projectile, just an impact and a flash.
- Pan the sounds to where things happen: `player.play("hit", pan=pan_for(x, width))`.
