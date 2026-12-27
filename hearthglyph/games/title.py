"""Title screen / launcher for everything in hearthglyph."""
from __future__ import annotations

import math
import random

from .kindle import HEIGHT as KINDLE_H, WIDTH as KINDLE_W, draw_kindle
from ..term import Key, Menu, MenuItem, Rect, Scene, Style, Surface, key_hints, tr, current_theme as theme

LOGO = [
    "█ █ █▀▀ ▄▀█ █▀█ ▀█▀ █ █   █▀▀ █   █▄█ █▀█ █ █",
    "█▀█ ██▄ █▀█ █▀▄  █  █▀█   █▄█ █▄▄  █  █▀▀ █▀█",
]

GRADIENT = ["#ffe6a0", "#ffcf5a", "#ffb36b", "#ff8c42", "#ff6a2a", "#e04a1a"]


class TitleScene(Scene):
    animated = True

    def __init__(self):
        self.t = 0.0
        self.sparks = [[random.random(), random.random(), random.uniform(0.3, 1)] for _ in range(70)]
        self.menu = Menu([
            MenuItem("Ashen Deep", "realm", hint="dungeon · overworld · ATB battles"),
            MenuItem("Adventures", "adventures", hint="play and make your own"),
            MenuItem("Card Table", "cards", hint="blackjack · poker · solitaire · more"),
            MenuItem("Alien Chase", "chase", hint="UFO invasion · turn-based chase"),
            MenuItem("Ember Climb", "climb", hint="platformer · three levels · a boss"),
            MenuItem("Ember Arena", "arena", hint="spells · waves from the deep"),
            MenuItem("Ember Crypt", "crypt", hint="first person · three dungeons · the Warden"),
            MenuItem("Ember Hold", "hold", hint="true 3D · the Ash Road · the Cinder Warden"),
            MenuItem("Ember Front", "front", hint="real-time strategy · a campaign · skirmishes"),
            MenuItem("Ember Banners", "banners", hint="grid tactics · four battles · the black knights"),
            MenuItem("Ember Duel", "duel", hint="fighting · arcade · versus · training"),
            MenuItem("Ember Delve", "delve", hint="roguelike · a town above · six floors down"),
            MenuItem("Ember Beat", "beat", hint="rhythm · six songs · three ways hard"),
            MenuItem("Ember Fall", "fall", hint="falling blocks · rows burn · cinders blast"),
            MenuItem("Ember Hearth", "hearth", hint="match three · feed the hearth"),
            MenuItem("Ember Drive", "drive", hint="a road racer at night · boost"),
            MenuItem("Ember Wing", "wing", hint="shoot-'em-up · red lasers · wardens"),
            MenuItem("Lady Talos", "talos", hint="a visual novel · Hearth Kingdom"),
            MenuItem("Into the Moor", "moor", hint="a deckbuilder · Lady Talos marches on"),
            MenuItem("The Northern Deep", "deep", hint="a metroidvania · down into the void"),
            MenuItem("Terminal Showcase", "showcase", hint="engine test bench"),
            MenuItem("Options", "options", hint="theme · speed · sound · captions · language"),
            MenuItem("Quit", "quit"),
        ], on_select=self._go, numbered=True)

    def on_enter(self) -> None:
        self._music("title")

    def on_resume(self) -> None:
        self._music("title")                    # back from a game: the title's song again

    def _music(self, name: str) -> None:
        from .options import game_settings, play_music
        game_settings().captions.attach(self.app)        # shown when the Captions option is on
        play_music(self.app, name)

    def _go(self, item: MenuItem) -> None:
        v = item.value
        from .options import SONG_FOR
        if v in SONG_FOR:
            self._music(SONG_FOR[v])
        if v == "realm":
            from ..realm.ui import RealmStartScene
            self.app.push(RealmStartScene())
        elif v == "adventures":
            from ..realm.library import AdventuresScene
            self.app.push(AdventuresScene())
        elif v == "cards":
            from ..cards.ui import CardsLauncher
            self.app.push(CardsLauncher())
        elif v == "chase":
            from .chase import ChaseMenu
            self.app.push(ChaseMenu())
        elif v == "climb":
            from .climb import LevelSelect
            self.app.push(LevelSelect())
        elif v == "crypt":
            from .crypt import EmberCrypt
            from .options import sounds
            self.app.push(EmberCrypt(sounds=sounds()))
        elif v == "hold":
            from .hold import hold
            from .options import sounds
            self.app.push(hold(sounds=sounds()))
        elif v == "front":
            from .front import front
            from .options import sounds
            self.app.push(front(sounds=sounds()))
        elif v == "banners":
            from .banners import banners
            self.app.push(banners())
        elif v == "duel":
            from .duel import DuelMenu
            from .options import sounds
            from ..__main__ import _replays
            self.app.push(DuelMenu(sounds=sounds(), replays=_replays(), back=lambda: self.app.pop(self.app.scene)))
        elif v == "delve":
            from .delve import delve
            from .options import sounds
            self.app.push(delve(sounds=sounds(), back=lambda: self.app.pop(self.app.scene)))
        elif v == "beat":
            from .beat import BeatMenu
            self.app.push(BeatMenu())
        elif v == "fall":
            from .fall import FallScene
            self.app.push(FallScene())
        elif v == "hearth":
            from .hearth import HearthScene
            self.app.push(HearthScene())
        elif v == "drive":
            from .drive import DriveScene
            self.app.push(DriveScene())
        elif v == "wing":
            from .wing import WingScene
            self.app.push(WingScene())
        elif v == "talos":
            from .talos import TalosScene
            self.app.push(TalosScene())
        elif v == "moor":
            from .moor import MoorScene
            self.app.push(MoorScene())
        elif v == "deep":
            from .deep import DeepScene
            self.app.push(DeepScene())
        elif v == "arena":
            from .arena import ArenaScene
            self.app.push(ArenaScene())
        elif v == "options":
            from .options import OptionsScene
            self.app.push(OptionsScene())
        elif v == "showcase":
            from .showcase import ShowcaseScene
            self.app.push(ShowcaseScene())
        else:
            self.app.quit()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.quit()
            return True
        return self.menu.handle(ev)

    def update(self, dt: float) -> None:
        self.t += dt
        for sp in self.sparks:
            sp[1] -= dt * 0.06 * sp[2]
            sp[0] += math.sin(self.t * 2 + sp[2] * 9) * dt * 0.01
            if sp[1] < 0:
                sp[0], sp[1], sp[2] = random.random(), 1.0, random.uniform(0.3, 1)

    def draw(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        s.fill(" ", "on #0f0b09")
        for x, y, k in self.sparks:
            cy = int(y * H)
            heat = 1 - y
            ch = "·" if k < 0.6 else ("*" if k < 0.85 else "✦")
            col = GRADIENT[min(len(GRADIENT) - 1, int(heat * len(GRADIENT)))]
            s.text(int(x * W) % max(1, W), cy, ch, Style.parse(f"{col} on #0f0b09"))
        lw = max(len(l) for l in LOGO)
        kh = (KINDLE_H + 1) // 2
        show_kindle = W >= lw + KINDLE_W + 6 and H >= 21
        top = max(kh - 4 if show_kindle else 1, H // 2 - 8)
        x0 = (W - lw) // 2
        if show_kindle:
            block = KINDLE_W + 3 + lw
            kx = (W - block) // 2
            x0 = kx + KINDLE_W + 3
            draw_kindle(s, kx, top - kh + 5, self.t, bg="#0f0b09")
        for row, line in enumerate(LOGO):
            for i, ch in enumerate(line):
                if ch == " ":
                    continue
                k = (i / lw + self.t * 0.15 + row * 0.1) % 1
                col = GRADIENT[int(abs(math.sin(k * math.pi)) * (len(GRADIENT) - 1))]
                s.text(x0 + i, top + row, ch, Style.parse(f"bold {col} on #0f0b09"))
        tagline = tr("terminal toolkit · card table · realm")
        s.text(max(0, x0 + (lw - len(tagline)) // 2), top + 3, tagline, Style.parse("#8a8178 on #0f0b09"))
        r = Rect(0, 0, W, H).centered(62, len(self.menu.items))
        r = Rect(r.x, top + 6, r.w, max(3, min(r.h, H - 2 - (top + 6))))   # scrolls on a short screen
        s.fill(" ", th.panel, r.inset(-2, -1))
        self.menu.draw(s.sub(r))
        motto = "a little flame in the hearth"
        if r.y + r.h + 2 < H - 2 and W >= len(motto) + 4:
            s.text((W - len(motto)) // 2, r.y + r.h + 2, motto, Style.parse("italic #b3542c on #0f0b09"))
        key_hints(s, H - 1, [("↑↓", "choose"), ("enter", "open"), ("q", "quit")], 1)
