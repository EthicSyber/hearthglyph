"""The particle gallery: every ready-made particle of :mod:`hearthglyph.term.particles`, on a
stage, with the Python to make it.

    hearthglyph particles

↑↓ choose · enter plays it (again) · space pauses · a: all at once · c copies the Python ·
x clears · tab: the ability effects (every element in every kind, cast from left to right,
with sound where the computer can play it; m turns it off and on) ·
q quits. Particles that keep going (fire, snow...) run until you choose another.
"""
from __future__ import annotations

from ..term import Key, Rect, Scene, Surface, key_hints, panel
from ..term import current_theme as theme
from ..term.abilityfx import ELEMENT_FX, KINDS, Cast
from ..term.motion import Flash, Shake
from ..term.particles import PRESETS, Emitter, ParticleSystem, preset
from ..term.sound import Player
from ..term.width import truncate

#: What each looks like best at, and the keywords the gallery passes (the stage is 0-1 across
#: and down; "floor" is the ground row).
PLACES: dict[str, tuple[float, float, dict]] = {
    "spark": (0.5, 0.45, {"floor": True}), "ember": (0.5, 0.85, {}), "flame": (0.5, 0.85, {"width": 8}),
    "smoke": (0.5, 0.85, {}), "dust": (0.5, 0.92, {}), "debris": (0.5, 0.6, {"floor": True}),
    "ash": (0.5, 0.0, {"width": "stage"}), "splash": (0.5, 0.9, {"floor": True}), "bubble": (0.5, 0.95, {}),
    "ice_shard": (0.5, 0.5, {}), "frost_mist": (0.5, 0.9, {"width": 24}), "leaf": (0.5, 0.0, {"width": "stage"}),
    "petal": (0.5, 0.0, {"width": "stage"}), "snowflake": (0.5, 0.0, {"width": "stage"}),
    "raindrop": (0.5, 0.0, {"width": "stage", "floor": True}), "magic_mote": (0.5, 0.5, {}),
    "rune": (0.5, 0.85, {}), "energy_arc": (0.2, 0.5, {"to": "stage"}), "shockwave": (0.5, 0.5, {}),
    "hit_spark": (0.5, 0.5, {}), "heal_glow": (0.5, 0.75, {}),
}


def make(name: str, w: int, h: int) -> tuple[Emitter, str]:
    """The emitter for ``name`` on a stage ``w`` × ``h``, and the Python that makes it."""
    fx_, fy, opts = PLACES.get(name, (0.5, 0.5, {}))
    at = (round(w * fx_), round(min(h - 2, h * fy)))
    kw: dict = {}
    for k, v in opts.items():
        if k == "floor":
            kw["floor"] = h - 1
        elif v == "stage":
            kw[k] = (round(w * 0.6), 0) if k == "to" else w
        else:
            kw[k] = v
    args = "".join(f", {k}={v!r}" for k, v in kw.items())
    return preset(name, at, **kw), f"fx.add(preset({name!r}, at={at}{args}))"


class ParticlesScene(Scene):
    """The particle gallery."""
    animated = True

    def __init__(self, seed: int | None = 1):
        self.particle_names = list(PRESETS)
        self.ability_names = [f"{el} {k}" for el in ELEMENT_FX for k in KINDS]
        self.abilities = False
        self.indexes = [0, 0]
        self.fx = ParticleSystem(seed=seed)
        self.paused = False
        self.stage = (60, 20)
        self.current: Emitter | None = None
        self.casts: list[Cast] = []
        self.shake, self.flash = Shake(max_x=2, max_y=1), Flash()
        self.sounds = Player(volume=0.6)                   # the abilities' sounds, where it can

    @property
    def names(self) -> list[str]:
        return self.ability_names if self.abilities else self.particle_names

    @property
    def index(self) -> int:
        return self.indexes[self.abilities]

    @index.setter
    def index(self, i: int) -> None:
        self.indexes[self.abilities] = i

    @property
    def name(self) -> str:
        return self.names[self.index]

    def spots(self) -> tuple[tuple[int, int], tuple[int, int]]:
        """Where the caster and the target stand on the stage."""
        w, h = self.stage
        return (max(2, w // 6), h - 4), (w - max(3, w // 6), h - 4)

    def play(self, name: str | None = None, keep: bool = False) -> Emitter | Cast:
        """Start ``name`` (the chosen one), stopping what's running unless ``keep``."""
        name = name or self.name
        if self.abilities:
            el, kind = name.split(" ")
            caster, target = self.spots()
            cast = Cast(ELEMENT_FX[el][kind], caster, target, particles=self.fx, shake=self.shake, flash=self.flash,
                        sounds=self.sounds)
            self.casts.append(cast)
            return cast
        if not keep and self.current is not None:
            self.current.stop()
        e, _ = make(name, *self.stage)
        self.current = self.fx.add(e)
        return e

    def code(self) -> str:
        if self.abilities:
            el, kind = self.name.split(" ")
            caster, target = self.spots()
            return ("from hearthglyph.term.abilityfx import Cast, ELEMENT_FX\n"
                    "from hearthglyph.term.particles import ParticleSystem\n\nfx = ParticleSystem()\n"
                    f"cast = Cast(ELEMENT_FX[{el!r}][{kind!r}], caster={caster}, target={target}, particles=fx)\n"
                    "cast.update(dt); fx.update(dt)            # each step\n"
                    "fx.draw(surface); cast.draw(surface)       # each frame")
        return ("from hearthglyph.term.particles import ParticleSystem, preset\n\nfx = ParticleSystem()\n"
                + make(self.name, *self.stage)[1] + "\nfx.update(dt)          # each step\nfx.draw(surface)       # each frame")

    def choose(self, by: int) -> None:
        self.index = (self.index + by) % len(self.names)
        self.play()

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("up", "k"):
            self.choose(-1)
        elif k in ("down", "j"):
            self.choose(1)
        elif k == "enter":
            self.play(keep=True)
        elif k == "space":
            self.paused = not self.paused
        elif k == "a":
            for n in self.names:
                self.play(n, keep=True)
        elif k == "tab":
            self.abilities = not self.abilities
            self.fx.clear()
            self.casts.clear()
            self.current = None
            self.play()
        elif k == "c":
            self.app.copy(self.code())
            self.app.toast("Copied the Python", "good", 2)
        elif k == "x":
            self.fx.clear()
            self.casts.clear()
            self.current = None
        elif k == "m":
            self.sounds.enabled = not self.sounds.enabled
            self.app.toast("Sound " + ("on" if self.sounds.available else "off" if not self.sounds.enabled
                                       else "on, but this computer has no player"), "info", 2)
        elif k in ("q", "escape"):
            self.sounds.stop()
            self.app.quit()
        else:
            return False
        return True

    def on_enter(self) -> None:
        self.play()

    def update(self, dt: float) -> None:
        if not self.paused:
            for c in self.casts:
                c.update(dt)
            self.casts = [c for c in self.casts if not c.done]
            self.fx.update(dt)
            self.shake.update(dt)
            self.flash.update(dt)

    def draw(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        side = min(24, W // 3)
        lst = panel(s, Rect(0, 0, side, H - 1), "Abilities" if self.abilities else "Particles", focus=True)
        top = max(0, min(self.index - lst.height // 2, len(self.names) - lst.height))
        for row, n in enumerate(self.names[top:top + lst.height]):
            i = top + row
            on = i == self.index
            lst.text(0, row, truncate(("▶ " if on else "  ") + n.replace("_", " "), lst.width),
                     th.accent if on else th.text)
        dx, dy = self.shake.offset()
        stage = panel(s, Rect(side, 0, W - side, H - 1), f"{self.name.replace('_', ' ')} · {len(self.fx)} particles"
                      + (" · paused" if self.paused else ""), focus=False)
        if (stage.width, stage.height) != self.stage:
            self.stage = (stage.width, stage.height)
        if self.abilities:
            caster, target = self.spots()
            for who, glyph, base in ((caster, "@", "#ffd27a"), (target, "W", "#c070e0")):
                stage.text(who[0] + dx, who[1] + dy, glyph, "bold " + self.flash.tint(who, base))
            for c in self.casts:
                c.draw(stage, (-dx, -dy))
            self.fx.draw(stage, origin=(-dx, -dy))
            doc = "phases: " + " → ".join(p.name for p in ELEMENT_FX[self.name.split(" ")[0]][
                self.name.split(" ")[1]].phases)
        else:
            self.fx.draw(stage)
            doc = " ".join((PRESETS[self.name].__doc__ or "").split()).replace("``", "")
        stage.text(0, 0, truncate(doc, stage.width), th.muted)
        key_hints(s, H - 1, [("↑↓", "choose"), ("enter", "again"), ("tab", "particles" if self.abilities
                                                                         else "abilities"),
                             ("space", "pause"), ("a", "all"), ("c", "copy Python"), ("x", "clear"), ("q", "quit")], 1)


def run_particles(**app_options) -> None:
    from ..term import App
    App(ParticlesScene(), **app_options).run()
