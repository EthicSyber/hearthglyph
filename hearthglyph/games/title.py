"""Title screen / launcher for everything in hearthglyph."""
from __future__ import annotations

import math
import random

from .kindle import HEIGHT as KINDLE_H, WIDTH as KINDLE_W, draw_kindle
from ..term import Key, Menu, MenuItem, Paste, Rect, Scene, Style, Surface, key_hints, tr, truncate, current_theme as theme

LOGO = [
    "█ █ █▀▀ ▄▀█ █▀█ ▀█▀ █ █   █▀▀ █   █▄█ █▀█ █ █",
    "█▀█ ██▄ █▀█ █▀▄  █  █▀█   █▄█ █▄▄  █  █▀▀ █▀█",
]

GRADIENT = ["#ffe6a0", "#ffcf5a", "#ffb36b", "#ff8c42", "#ff6a2a", "#e04a1a"]


#: The menu. A value that begins with ``/`` is a group, whose items are under that name; the others are what the ``hearthglyph`` command opens.
MENU: dict[str, list[MenuItem]] = {
    "": [
        MenuItem("Games", "/games", hint="cards · Lady Talos · Ember games · RPG"),
        MenuItem("Editors", "/editors", hint="maps · characters · stories · pictures · sound"),
        MenuItem("Net tools", "/tools", hint="the network · firewall · logs · security"),
        MenuItem("Demos", "/demos", hint="what the engine can do"),
        MenuItem("Options", "options", hint="theme · speed · sound · captions · language"),
        MenuItem("Quit", "quit"),
    ],
    "/games": [
        MenuItem("Card games", "/cards", hint="blackjack · poker · solitaire · more"),
        MenuItem("Lady Talos", "/talos", hint="a story in three games"),
        MenuItem("Ember games", "/ember", hint="Kindle's fourteen, of every kind"),
        MenuItem("RPG", "/rpg", hint="Ashen Deep · adventures of your own"),
    ],
    "/cards": [
        MenuItem("Card Table", "cards", hint="every card game · alone or hosted"),
        MenuItem("Join a Table", "join", hint="play in a game someone hosts"),
        MenuItem("Watch a Table", "watch", hint="see a hosted game, without a seat"),
    ],
    "/talos": [
        MenuItem("Hearth Kingdom", "talos", hint="a visual novel · where it begins"),
        MenuItem("Into the Moor", "moor", hint="a deckbuilder · Lady Talos marches on"),
        MenuItem("The Northern Deep", "deep", hint="a metroidvania · down into the void"),
    ],
    "/ember": [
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
    ],
    "/rpg": [
        MenuItem("Ashen Deep", "realm", hint="dungeon · overworld · ATB battles"),
        MenuItem("Adventures", "adventures", hint="play and make your own"),
    ],
    "/editors": [
        MenuItem("Maps and Levels", "/maps", hint="adventures · platformers · dungeons · 3D"),
        MenuItem("Characters and Fights", "/characters", hint="fighters · monsters · units · loot"),
        MenuItem("Pictures and Effects", "/pictures", hint="sprites · models · effects · colours"),
        MenuItem("Sound", "/sound", hint="effects · beats · songs · voices"),
        MenuItem("Story Editor", "storyedit", hint="visual novels, scene by scene"),
        MenuItem("Checks, Rules and Logs", "/netedit", hint="your own, for the net tools"),
    ],
    "/maps": [
        MenuItem("Map Editor", "mapedit", hint="Ashen Deep's maps, and your adventures'"),
        MenuItem("Platformer Levels", "leveledit", hint="played in Ember Climb"),
        MenuItem("Dungeon Editor", "dungeonedit", hint="first person, a square at a time"),
        MenuItem("3D Level Editor", "worldedit", hint="from above, the side and in 3D"),
        MenuItem("Skirmish Maps", "rtsmap", hint="for real-time strategy"),
        MenuItem("Battle Maps", "tacticsmap", hint="ground, heights and units, for tactics"),
        MenuItem("Stage Editor", "stageedit", hint="where fights happen"),
    ],
    "/characters": [
        MenuItem("Fighter Editor", "fighteredit", hint="a fighter's looks, speed and moves"),
        MenuItem("Move Editor", "moveedit", hint="a move, frame by frame"),
        MenuItem("Monster Editor", "monsteredit", hint="a roguelike's, with the odds of a fight"),
        MenuItem("Loot Editor", "lootedit", hint="what's found, and how often"),
        MenuItem("Unit Editor", "unitedit", hint="for real-time strategy"),
        MenuItem("Job Editor", "jobedit", hint="for tactics, each against the rest"),
        MenuItem("Armoury Editor", "armouryedit", hint="weapons and enemies for 3D levels"),
    ],
    "/pictures": [
        MenuItem("Sprite Editor", "spriteedit", hint="draw and animate pixels"),
        MenuItem("3D Model Editor", "modeledit", hint="boxes, bricks, roofs and more"),
        MenuItem("FX Editor", "fxedit", hint="how an ability looks, phase by phase"),
        MenuItem("Colours", "colors", hint="pick, shade, match and check them"),
    ],
    "/sound": [
        MenuItem("Sound Maker", "sounds", hint="coins, lasers and explosions"),
        MenuItem("Step Sequencer", "sequencer", hint="a beat on a grid"),
        MenuItem("Tracker", "tracker", hint="whole songs, a row at a time"),
        MenuItem("Voice Lab", "voices", hint="blips, made speech and recordings"),
    ],
    "/netedit": [
        MenuItem("Check Editor", "checkedit", hint="what a scan looks for"),
        MenuItem("Firewall Rule Editor", "ruleedit", hint="one file for every system"),
        MenuItem("Log Format Editor", "formatedit", hint="how a log of your own is written"),
        MenuItem("Detection Rule Editor", "detectedit", hint="what to look for in your logs"),
    ],
    "/tools": [
        MenuItem("The Network", "/network", hint="devices · ports · names · requests · captures"),
        MenuItem("Security", "/security", hint="firewall · logs · links · emails · decoding"),
    ],
    "/network": [
        MenuItem("Scan", "scan", hint="the devices on your own network"),
        MenuItem("Ports", "ports", hint="what's listening on this computer"),
        MenuItem("Network Watch", "netwatch", hint="latency, loss and traffic, live"),
        MenuItem("Packet Captures", "pcap", hint="read a .pcap file"),
        MenuItem("DNS", "dns", hint="names, and a domain's mail set-up"),
        MenuItem("IP Addresses", "ip", hint="networks and ranges worked out"),
        MenuItem("HTTP", "http", hint="write, send and save requests"),
        MenuItem("Sockets", "sockets", hint="talk to a service by hand"),
    ],
    "/security": [
        MenuItem("Firewall", "firewall", hint="this computer's rules, in one form"),
        MenuItem("Logs", "logs", hint="this computer's own, read into fields"),
        MenuItem("Detection", "detect", hint="rules tried on this computer's own logs"),
        MenuItem("Links", "url", hint="a URL taken apart, offline"),
        MenuItem("Email Headers", "headers", hint="where it came from, and its warning signs"),
        MenuItem("Decode", "decode", hint="decode, unpack and hash, step by step"),
    ],
    "/demos": [
        MenuItem("Terminal Showcase", "showcase", hint="engine test bench"),
        MenuItem("Pictures and Motion", "/shows", hint="effects · weather · neon · sprites"),
        MenuItem("Worlds", "/worlds", hint="true 3D · first person · islands · made-up maps"),
        MenuItem("Game Engines", "/engines", hint="strategy · tactics · fighting · loot · minds"),
    ],
    "/shows": [
        MenuItem("Effects", "fx", hint="lightning, lasers and entrances"),
        MenuItem("Particles", "particles", hint="sparks, flame, snow and runes"),
        MenuItem("Weather", "weather", hint="rain, storms and fog, by day and night"),
        MenuItem("Distortion", "distort", hint="shockwaves, ripples and heat haze"),
        MenuItem("Cyber", "cyber", hint="digital rain, neon and a radar"),
        MenuItem("Retro", "retro", hint="synthwave, plasma, fire and a tunnel"),
        MenuItem("Steampunk", "steampunk", hint="brass gears, steam and airships"),
        MenuItem("Big Text", "bigtext", hint="title screens and announcers"),
        MenuItem("Sprites", "sprites", hint="turned, scaled and zoomed"),
        MenuItem("Windows and Menus", "ui", hint="a notepad and a task board"),
    ],
    "/worlds": [
        MenuItem("3D", "3d", hint="solids, lamps and hills to fly over"),
        MenuItem("Walk About", "world", hint="a yard, a tower and a keep, in 3D"),
        MenuItem("3D Models", "models", hint="look round them"),
        MenuItem("Sectors", "sectors", hint="first person, round a keep"),
        MenuItem("Roads", "road", hint="a race, a kart track and a flight"),
        MenuItem("Isometric", "iso", hint="an island with a castle"),
        MenuItem("Atlas", "atlas", hint="a made-up country, its towns and people"),
        MenuItem("Generator Lab", "genlab", hint="rooms, caves and terrain, seed by seed"),
    ],
    "/engines": [
        MenuItem("Fight", "fight", hint="choose fighters and a stage"),
        MenuItem("Arcade Ladder", "arcade", hint="one fight after another"),
        MenuItem("Fight Training", "training", hint="a dummy, frames and boxes"),
        MenuItem("Combo Trials", "trials", hint="learn them one by one"),
        MenuItem("Frame Data", "frames", hint="every frame of every attack"),
        MenuItem("Shooting in 3D", "shoot", hint="skeletons, wisps and a golem"),
        MenuItem("Dungeon Crawl", "dungeon", hint="first person, a square at a time"),
        MenuItem("Real-time Strategy", "rts", hint="units, orders and groups"),
        MenuItem("A Mission", "mission", hint="a briefing and objectives"),
        MenuItem("Tower Defence", "defence", hint="six waves at the gate"),
        MenuItem("Tactics", "tactics", hint="heights, jobs and facing"),
        MenuItem("Pathfinding", "paths", hint="hunters, runaways and a crowd"),
        MenuItem("Minds", "minds", hint="guards and goblins that choose"),
        MenuItem("Loot", "loot", hint="chests, rats and the odds"),
    ],
}

#: What has to be known before these can open: a title, and what to ask.
ASKS = {
    "join": ("Join a Table", "The host's address, such as 192.168.1.20"),
    "watch": ("Watch a Table", "The host's address, such as 192.168.1.20"),
    "sockets": ("Sockets", "Where to connect: a name or an address, and a port, HOST:PORT"),
}


def group_of(value: str) -> str:
    """The group an item is in (``""`` is the first menu).

    :raises KeyError: it's in none
    """
    for name, items in MENU.items():
        if any(i.value == value for i in items):
            return name
    raise KeyError(value)


def path_to(group: str) -> list[str]:
    """The names of a group and of those it's in, from the outside: ``["Games", "Ember games"]``."""
    out: list[str] = []
    while group:
        above = group_of(group)
        out.insert(0, tr(next(i.label for i in MENU[above] if i.value == group)))
        group = above
    return out


def find(words: str, most: int = 40) -> list[MenuItem]:
    """What has all these words in its name, in what's said of it, or in the names of its groups. The names that begin with them are first."""
    from ..cards.game import REGISTRY
    wanted = words.casefold().split()
    found = []
    places = [(i, name) for name, items in MENU.items() for i in items if str(i.value)[0] != "/"]
    places += [(MenuItem(g.name, key), "/cards") for key, g in REGISTRY.items()]
    for n, (i, group) in enumerate(places):
        where = path_to(group)
        name = tr(i.label).casefold()
        if all(w in " ".join([name, i.label, str(i.value), tr(i.hint) if i.hint else "", i.hint, *where]).casefold() for w in wanted):
            rank = 0 if name.startswith(words.casefold().strip()) or i.value == words.strip() else 1 if all(w in name for w in wanted) else 2
            found.append((rank, n, MenuItem(i.label, i.value, hint=" › ".join(where))))
    return [x[2] for x in sorted(found, key=lambda x: x[:2])[:most]]


class TitleScene(Scene):
    """The menu ``hearthglyph`` opens with. What isn't a game is opened by the command, as if its name had been typed: the app ends, and :attr:`wanted` says
    what to open before it comes back."""

    animated = True

    def __init__(self) -> None:
        self.t = 0.0
        self.sparks = [[random.random(), random.random(), random.uniform(0.3, 1)] for _ in range(70)]
        self.group = ""
        self.query = ""
        self.wanted: list[str] = []
        self.sorry = ""                         # why what was wanted couldn't be opened, said once
        self._at: dict[str, str] = {}           # what was chosen last in each group
        self.menu = Menu(MENU[""], on_select=self._go, numbered=True)

    # ---- moving about
    def open_group(self, name: str, at: str = "") -> None:
        """Show a group, with the item ``at`` chosen, or the one that was the last time."""
        if not self.query and self.menu.current:
            self._at[self.group] = self.menu.current.value
        self.group, self.query = name, ""
        self._show(MENU[name], at or self._at.get(name, ""))

    def choose(self, value: str) -> None:
        """Go to an item, whichever group it's in, without opening it."""
        self.open_group(group_of(value), value)

    def search(self, words: str) -> None:
        """Show what fits, or the group again if there's nothing to look for."""
        if words.strip():
            if not self.query and self.menu.current:
                self._at[self.group] = self.menu.current.value
            self.query = words
            self._show(find(words))
        elif self.query:
            self.query = ""
            self._show(MENU[self.group], self._at.get(self.group, ""))

    def _show(self, items: list[MenuItem], at: str = "") -> None:
        self.menu.numbered = not self.query
        self.menu.set_items(items)
        self.menu.index = next((n for n, i in enumerate(items) if i.value == at), 0)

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
        if v.startswith("/"):
            self.open_group(v)
            return
        if v == "pcap":
            from ..term import pick_file
            pick_file(self.app, patterns=("*.pcap", "*.pcapng", "*.cap"), on_pick=lambda path: self._want(v, str(path)))
            return
        if v in ASKS:
            from ..term import ask_text
            ask_text(self.app, *ASKS[v], on_submit=lambda text: self._want(v, text.strip()) if text.strip() else None)
            return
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
        elif v == "quit":
            self.app.quit()
        else:
            self._want(v)

    def _want(self, *command: str) -> None:
        self.wanted = list(command)
        self.app.quit()

    def handle(self, ev) -> bool:
        if isinstance(ev, Paste):
            self.search(self.query + " ".join(ev.text.split())[:60])
            return True
        if isinstance(ev, Key):
            if ev == "escape" and self.query:
                self.search("")
            elif ev in ("escape", "backspace", "left") and self.group and not self.query:
                self.open_group(group_of(self.group), self.group)
            elif ev in ("escape", "q") and not self.query:
                self.app.quit()
            elif ev == "backspace" and self.query:
                self.search(self.query[:-1])
            elif ev.text.isprintable() and ev.text and (self.query or not ev.text.isdigit() and ev.text != " ") and len(self.query) < 40:
                self.search(self.query + ev.text)
            else:
                return self.menu.handle(ev)
            return True
        return self.menu.handle(ev)

    def update(self, dt: float) -> None:
        self.t += dt
        if self.sorry:
            from ..term.app import alert
            from ..term.markup import escape
            alert(self.app, "It couldn't be opened", escape(self.sorry))
            self.sorry = ""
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
        r = Rect(0, 0, W, H).centered(62, max(1, len(self.menu.items)))
        r = Rect(r.x, top + 6, r.w, max(3, min(r.h, H - 2 - (top + 6))))   # scrolls on a short screen
        s.fill(" ", th.panel, r.inset(-2, -1))
        self.menu.draw(s.sub(r))
        if self.query:
            s.text(r.x, r.y - 1, truncate(tr("Find:") + " " + self.query + "▏", r.w), th.accent)
            if not self.menu.items:
                s.text(r.x + 2, r.y, tr("nothing has that name"), th.muted)
        elif self.group:
            s.text(r.x, r.y - 1, truncate(" › ".join(path_to(self.group)), r.w), th.accent)
        motto = "a little flame in the hearth"
        if r.y + r.h + 2 < H - 2 and W >= len(motto) + 4:
            s.text((W - len(motto)) // 2, r.y + r.h + 2, motto, Style.parse("italic #b3542c on #0f0b09"))
        key_hints(s, H - 1, [("↑↓", "choose"), ("enter", "open"), ("a-z", "find")] + ([("esc", "back")] if self.group or self.query else [])
                  + ([("q", "quit")] if not self.query else []), 1)
