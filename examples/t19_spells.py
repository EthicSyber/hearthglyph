"""Tutorial 19 - an ability of your own: Ember Lance, cast at a training dummy.

    python examples/t19_spells.py             # 1 casts Ember Lance, 2 Frost Nova, 3 Drain · q quits
    python examples/t19_spells.py --save      # writes ember-lance.json, to open in hearthglyph fxedit

Ember Lance is built from the pieces 0.11 added: a sound made by hand, ready-made particles
changed and given new behaviours, and the phases of an ability (wind-up, cast, travel, impact,
linger) with shake, hit-stop and flashes, played by a Cast that tells the scene when it hits.
"""
from __future__ import annotations

import sys

from hearthglyph.term import App, Key, Scene, Surface, key_hints
from hearthglyph.term.abilityfx import ELEMENT_FX, AbilityFX, Cast, Phase
from hearthglyph.term.motion import Flash, HitStop, Shake
from hearthglyph.term.particles import ParticleSystem
from hearthglyph.term.sound import Player, Sound

# --- a sound of its own (made by ear in `hearthglyph sounds`, then copied as Python)
LANCE = Sound(wave="saw", freq=180, slide=900, vibrato=(0.06, 22), attack=0.05, sustain=0.25, release=0.15,
              volume=0.45, lowpass=2400)
SIZZLE = Sound(wave="noise", freq=6000, slide=-8000, sustain=0.1, release=0.4, volume=0.4, highpass=1200)

EMBERS = ["#fff6c8", "#ffcf5a", "#ff8c42", "#a02000"]

# --- the ability: phases of cues, all plain data
EMBER_LANCE = AbilityFX("ember lance", [
    Phase("wind-up", 0.45, [
        # embers pulled in to the caster's hand: a ring of them, attracted
        {"particles": "ember", "at": "caster", "changes": {
            "shape": {"Ring": {"radius": 5}}, "rate": 60, "life": [0.3, 0.5], "colors": EMBERS,
            "behaviours": [{"Attract": {"target": "caster", "strength": 90}}]}},
        {"sound": "lance"},
        {"flash": {"who": "caster", "color": "#ffcf5a", "seconds": 0.45}},
    ]),
    Phase("travel", 0, [
        {"projectile": {"glyph": "➤", "color": "#fff6c8", "speed": 55, "arc": 0}},
        {"particles": "flame", "at": "projectile", "changes": {"width": 1, "rate": 80, "colors": EMBERS}},
    ]),
    Phase("impact", 0.3, [
        {"particles": "spark", "at": "target", "changes": {"burst": 60, "colors": EMBERS}},
        {"particles": "shockwave", "at": "target", "changes": {"colors": EMBERS}},
        {"event": "hit"}, {"sound": "sizzle"}, {"sound": "thud", "volume": 0.6},
        {"shake": 0.5}, {"hitstop": 0.07},
        {"flash": {"who": "target", "color": "#ffffff", "seconds": 0.2, "alt": "#ff8c42"}},
    ]),
    Phase("linger", 1.0, [
        {"particles": "smoke", "at": "target", "changes": {"life": [0.6, 1.2]}},
        {"tint": {"who": "target", "color": "#ff8c42", "seconds": 1.0}},
        {"event": "burn", "after": 0.5},
    ]),
], element="fire")

SPELLS = {"1": ("Ember Lance", EMBER_LANCE, 12), "2": ("Frost Nova", ELEMENT_FX["ice"]["burst"], 8),
          "3": ("Drain", None, 6)}


def drain() -> AbilityFX:
    """A ready-made one, changed: the shadow beam, with its lingering smoke pulled back to the caster."""
    look = ELEMENT_FX["shadow"]["beam"].copy()
    look.name = "drain"
    for cue in look.phase("linger").cues:
        if cue.get("particles"):
            cue["at"] = "target"
            cue["changes"]["add_behaviours"] = [{"Attract": {"target": "caster", "strength": 70}}]
            cue["changes"]["life"] = [0.8, 1.4]
    return look


class Training(Scene):
    """A caster, a dummy, and spells to throw at it."""
    animated = True

    def __init__(self):
        self.fx = ParticleSystem(seed=1)
        self.shake, self.flash, self.hitstop = Shake(max_x=2, max_y=1), Flash(), HitStop()
        self.sounds = Player(volume=0.7)
        self.sounds.add("lance", LANCE)
        self.sounds.add("sizzle", SIZZLE)
        self.casts: list[Cast] = []
        self.dummy_hp = 100
        self.log = "1 Ember Lance · 2 Frost Nova · 3 Drain"
        self.caster, self.dummy = (8, 12), (52, 12)

    def cast(self, key: str) -> Cast:
        name, look, damage = SPELLS[key]
        look = look or drain()

        def cue(event: str, cast: Cast) -> None:          # the ability tells us what happens when
            if event == "hit":
                self.dummy_hp = max(0, self.dummy_hp - damage)
                self.log = f"{name} hits for {damage}!"
            elif event == "burn":
                self.dummy_hp = max(0, self.dummy_hp - 2)
                self.log = "It burns for 2 more."
        c = Cast(look, self.caster, self.dummy, particles=self.fx, shake=self.shake, flash=self.flash,
                 hitstop=self.hitstop, sounds=self.sounds, on_event=cue)
        self.casts.append(c)
        return c

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if str(ev) in SPELLS:
                self.cast(str(ev))
                return True
            if ev in ("q", "escape"):
                self.sounds.stop()
                self.app.quit()
                return True
        return False

    def update(self, dt: float) -> None:
        self.shake.update(dt)
        self.flash.update(dt)
        dt = self.hitstop.scale(dt)                        # a heavy blow stops time for a moment
        for c in self.casts:
            c.update(dt)
        self.casts = [c for c in self.casts if not c.done]
        self.fx.update(dt)

    def draw(self, s: Surface) -> None:
        dx, dy = self.shake.offset()
        origin = (-dx, -dy)
        s.text(self.caster[0] + dx, self.caster[1] + dy, "@", "bold " + self.flash.tint(self.caster, "#ffd27a"))
        s.text(self.dummy[0] - 1 + dx, self.dummy[1] - 1 + dy, "\\o/", self.flash.tint(self.dummy, "#c8b090"))
        s.text(self.dummy[0] + dx, self.dummy[1] + dy, "█", self.flash.tint(self.dummy, "#8a7060"))
        for c in self.casts:
            c.draw(s, origin)
        self.fx.draw(s, origin=origin)
        s.text(2, 1, f"Dummy {self.dummy_hp:3d}/100", "bold #e8e0d4")
        s.text(2, 2, self.log, "#9aa4b0")
        key_hints(s, s.height - 1, [("1", "Ember Lance"), ("2", "Frost Nova"), ("3", "Drain"), ("q", "quit")], 1)


def make_scene() -> Training:
    return Training()


def main() -> None:
    if "--save" in sys.argv:
        print(f"wrote {EMBER_LANCE.save('ember-lance.json')} (try: hearthglyph fxedit ember-lance.json)")
        return
    App(Training(), title="Spells").run()


if __name__ == "__main__":
    main()
