"""The weather gallery: every kind of :class:`~hearthglyph.term.weather.Weather` over a small
landscape with animated tiles (a lake, a waterfall, lava, torches, grass), and the time of day.

    hearthglyph weather

1–0 choose the weather · ←→ wind · ↑↓ how heavy · t: the time of day moves on (T: back) ·
d: day and night go round by themselves · m: thunder on and off · q quits.
"""
from __future__ import annotations

from ..term import Key, Rect, Scene, Surface, key_hints
from ..term.post import Vignette, apply, day_night
from ..term.sound import Player
from ..term.weather import TILE_ANIMS, WEATHER, Weather

#: The landscape: ``~`` lake, ``|`` waterfall, ``%`` lava, ``i`` torch, ``"`` grass, ``#`` rock,
#: ``^`` hill, ``*`` sparkles over the lake.
LAND = [
    "                                                                  ##        ",
    "                                                                 ###|       ",
    "              ^^                                                ####|       ",
    "            ^^^^^^              ^^                              ####|       ",
    "          ^^^^^^^^^^          ^^^^^^                           #####|       ",
    "        ^^^^^^^^^^^^^^      ^^^^^^^^^^                         #####|###    ",
    '""""""""""""""""""""""""""""""""""""""""""""""""""""""""""""""""#####~~~~~###',
    '""""""""""""i"""""""""""i""""""""""""""""""""""""""""""""""""""~~~~~~~~~~~~~',
    '"""""""""""###""""""""""###""""""""""""""""""""%%%%%%""""""""~~~~*~~~~~~~~~~',
    '"""""""""""""""""""""""""""""""""""""""""""%%%%%%%%%%""""""~~~~~~~~~~*~~~~~~',
]

TILES = {"~": "water", "|": "waterfall", "%": "lava", "i": "torch", '"': "grass", "*": "sparkle"}
STILL = {"#": ("█", "#4a4440"), "^": ("▲", "#3a4a3a")}

KEYS = "1234567890"


class WeatherScene(Scene):
    """The gallery."""
    animated = True

    def __init__(self, seed: int = 1, sounds: Player | None = None):
        self.weather = Weather("rain", intensity=1.0, wind=1.5, seed=seed)
        self.weather.on_event = self._event
        self.sounds = sounds if sounds is not None else Player(volume=0.5)
        self.hour = 15.0
        self.cycle = False
        self.t = 0.0
        self.size = (80, 24)

    def _event(self, name: str) -> None:
        if name == "thunder":
            self.sounds.play("explosion", volume=0.35)

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        w = self.weather
        if k in KEYS and KEYS.index(k) < len(WEATHER):
            w.set(WEATHER[KEYS.index(k)], fade=1.5)
        elif k in ("left", "right"):
            w.set(w.kind, wind=max(-12.0, min(12.0, w.wind + (-1.5 if k == "left" else 1.5))), fade=0.5)
        elif k in ("up", "down"):
            w.set(w.kind, intensity=round(max(0.2, min(2.0, w.intensity + (0.2 if k == "up" else -0.2))), 1),
                  fade=0.5)
        elif k in ("t", "T"):
            self.hour = (self.hour + (1.5 if k == "t" else -1.5)) % 24
        elif k == "d":
            self.cycle = not self.cycle
        elif k == "m":
            self.sounds.enabled = not self.sounds.enabled
            self.app.toast("Thunder " + ("on" if self.sounds.enabled else "off"), "info", 1.5)
        elif k in ("q", "escape"):
            self.sounds.stop()
            self.app.quit()
        else:
            return False
        return True

    def update(self, dt: float) -> None:
        self.t += dt
        if self.cycle:
            self.hour = (self.hour + dt * 0.8) % 24          # a day in half a minute
        self.weather.update(dt, *self.size)

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height - 2
        self.size = (W, H)
        s.fill(" ", "on #182030")
        for y in range(H):                                   # the sky, darker overhead
            k = y / max(1, H)
            s.fill(" ", f"on #{int(0x18 + 0x30 * k):02x}{int(0x20 + 0x38 * k):02x}{int(0x30 + 0x40 * k):02x}",
                   Rect(0, y, W, 1))
        top = max(0, H - len(LAND))
        for row, line in enumerate(LAND):
            y = top + row
            for x in range(W):
                ch = line[x % len(line)]
                if ch in TILES:
                    glyph, st = TILE_ANIMS[TILES[ch]].look(x, y, self.t)
                    s.text(x, y, glyph, st if " on " in st else st + (" on #2a3a1a" if ch in 'i"' else ""))
                elif ch in STILL:
                    s.text(x, y, *STILL[ch])
        self.weather.draw(s)
        apply(s.sub(0, 0, W, H), [*self.weather.passes(), day_night(self.hour), Vignette(0.35)], self.t)
        w = self.weather
        s.text(1, 0, f" {w.kind} · heavy {w.intensity:.1f} · wind {w.wind:+.1f} · {int(self.hour):02d}:"
                     f"{int(self.hour % 1 * 60):02d}{' (going round)' if self.cycle else ''} · {w.particles} falling ",
               "bold #e8e0d4 on #2a2420")
        key_hints(s, s.height - 1, [("1–0", "weather"), ("←→", "wind"), ("↑↓", "heavier"), ("t", "time"),
                                    ("d", "day and night"), ("m", "thunder"), ("q", "quit")], 1)
        s.text(1, s.height - 2, "  ".join(f"{KEYS[i]} {k}" for i, k in enumerate(WEATHER)), "#9aa4b0 on #2a2420")


__all__ = ["WeatherScene", "LAND", "TILES"]
