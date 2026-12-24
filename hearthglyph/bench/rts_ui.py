"""The real-time strategy lab: choose units and give them orders.

    hearthglyph rts

Your side is blue, on the west bank; the other side is red, across the river. Each has a base:
a yard, a power plant, a refinery whose harvester brings in money, and a barracks. The sidebar
shows your money and power, the minimap, and what the chosen building (or your yard) makes:
click to make one (paid now), right-click for one fewer (paid back); a building made is
**ready**, and clicking it there lets you place it near your others (``[`` ``]`` and enter do
the same from the keyboard, ``b`` goes to your next building that makes things). With the mouse:

- **click** a unit to choose it, **drag** a box round several (units win over buildings),
  **shift** (or ``+`` mode) adds to what's chosen, a **double click** chooses every one of that
  kind on screen;
- **right-click** gives the usual order: on an enemy, attack it; on one of yours, guard it;
  on gold or crystal (or ore) with harvesters chosen, dig it; anywhere else, move there. With a
  building chosen it sets the rally point its new units go to.

Keys: ``a`` attack-move, ``m`` move, ``p`` patrol and ``g`` guard (each then a click on the place),
``h`` hold, ``s`` stop; ``o`` picks a formation (loose, line, column, box, wedge), ``j`` keeps a
group to its slowest one's pace, ``x`` brings twenty more soldiers to try a crowd with;
``l`` sets how well the computer plays the other side (1 to 5, or 0 for not at all; 2 to
begin with), and ``z`` lets it play yours too, to watch; ``w`` turns waypoints on, so orders queue up after the ones they have; ``v`` turns fog of war
off and on, ``tab`` the minimap (click it to look there, right-click it to send what's chosen);
``=`` and ``-`` come in closer and go back out (from 2× to 4×, units are pixel sprites:
:mod:`.rtslooks`); a right-click on one of your APCs with soldiers chosen puts them aboard, and ``d`` lets out
everyone in the chosen APCs; ``e`` chooses every one of the chosen kind on screen; ``u`` fires a charged superweapon (a
spire) that's chosen, at the next place clicked; ``1``–``9`` choose a control group (twice to
look at it), ``ctrl`` and a number, or ``c`` then a number, make one; arrows look about (shift for
further), ``f`` looks at what's chosen, ``n`` turns the sounds off and on (:mod:`.rtssounds`), space pauses, ``r`` starts again, ``q`` quits.
"""
from __future__ import annotations

import functools
import math
import time

from ..engine.commander import LEVELS, Commander
from ..engine.mission import Mission, MissionRun
from ..engine.rts import FORMATIONS, MONEY, TEAM_COLOURS, TERRAINS, Field, Selection, Unit, skirmish
from ..term import Key, Mouse, Scene, Surface, key_hints
from ..term.chroma import mix
from ..term.keys import SHIFT
from ..term.particles import preset
from .rtssounds import Soundboard
from .rtslooks import DIE_SECONDS, Effects, Layer, building_sprite, look_for, shot_pixels, sprite
from ..term.pixels import PixelCanvas

TEAM = {team: colours[0] for team, colours in TEAM_COLOURS.items()}
LOOK = {k: t.look for k, t in TERRAINS.items()}      # each kind of ground's (text, colour, ground colour)
MARK = {"move": ("○", "#8ad07a"), "attack_move": ("✕", "#ff8a6a"), "patrol": ("↻", "#d0b05a"),
        "guard": ("◇", "#7ab0ff"), "attack": ("✕", "#ff5a4a"), "hold": ("■", "#c8c0b0")}
MODES = {"a": "attack_move", "m": "move", "p": "patrol", "g": "guard"}
SHOTS = {"arrow": ("·", "#e8d8a0"), "shell": ("●", "#ffa040"), "bolt": ("•", "#80e0ff"), "blade": ("·", "#ffffff")}
STEP = 1 / 30
DARK = "#06080c"                    # what nobody has seen yet
MINI = 42                           # the minimap's widest, in cells


def dug(f: Field, x: int, y: int, tile: str) -> str:
    """How a tile shows: ground that yields, dug out, shows as dirt."""
    if f.terrain[tile].yields and f.deposits.get((x, y), 0) <= 0:
        return "," if "," in f.terrain else tile
    return tile


def price(f: Field, k) -> str:
    """What a kind costs, short: ``$400 ◆100``."""
    bits = [f"${k.cost}"] if k.cost or not k.costs else []
    for store, amount in k.costs:
        res = next((r for r in f.resources.values() if r.store == store), None)
        bits.append(f"{res.glyph if res else '◆'}{amount}")
    return " ".join(bits)


def _wrap(text: str, width: int) -> list[str]:
    out, line = [], ""
    for word in (text or "").split():
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return out + ([line] if line else [])


@functools.lru_cache(maxsize=256)
def dim(colour: str) -> str:
    """A colour seen before but not now."""
    return mix(colour, "#0a0c12", 0.45)
DOUBLE = 0.4
PANEL = 3                           # rows at the bottom
ZOOMS = (1, 2, 3, 4)                # how close the lab can come: from 2 on, units are sprites
SIDE = 28                           # the sidebar's width


class RtsScene(Scene):
    """The lab. ``field`` is made by ``make()`` (the sample skirmish by default).

    :param level: the computer's level on the other side (0 for none)
    :param back: called to leave (escape with nothing chosen, or q), when another scene opened this one
    :param title: what the top line calls it
    :param mission: a mission to play instead of a skirmish
    :param sounds: a :class:`~hearthglyph.term.sound.Player` for the battle's sounds (None: silent)
    :param team: your side in a skirmish (a mission says its own)
    :param on_over: ``fn(result, seconds)`` once, when it's ``"won"`` or ``"lost"``
    :param lab: False for a game: the lab's own tools (``x``, ``z``, ``v`` and ``l``) are off
    """

    animated = True
    mouse_moves = True                  # to show where a building would go

    def __init__(self, make=None, seed: int = 1, clock=time.monotonic, level: int = 2, back=None,
                 title: str = "Strategy lab", mission: Mission | None = None, sounds=None, team: int = 1,
                 on_over=None, lab: bool = True):
        super().__init__()
        self.new_field = make or (lambda: skirmish(seed=seed, on_event=self._event))
        self.clock = clock
        self.level = level              # the computer's, 0 for none
        self.back = back                # called to leave, when another scene opened this one
        self.mission = mission          # played instead of a plain skirmish, if given
        self.title = mission.title if mission is not None and title == "Strategy lab" else title
        self.seed = seed
        self.sounds = sounds            # a Player for the game's sounds (None: silent)
        self.team = team                # your side, in a skirmish (a mission says its own)
        self.on_over = on_over          # fn(result, seconds) once it's won or lost
        self.lab = lab                  # False in a game: no free soldiers, watching, fog or level keys
        self.hearing = True             # n turns the sounds off and on
        self.reset()

    # ------------------------------------------------------------------ state
    def reset(self) -> None:
        self.run: MissionRun | None = None
        if self.mission is not None:
            self.run = MissionRun(self.mission, seed=self.seed, on_event=self._event, on_say=self.say)
            self.field: Field = self.run.field
        else:
            self.field = self.new_field()
        if self.field.on_event is None:
            self.field.on_event = self._event
        self.sel = Selection(self.field, team=self.mission.player if self.mission is not None else self.team)
        self.briefing = bool(self.mission is not None and self.mission.briefing)   # shown first, paused
        if self.field.fog:
            self.field.look()
        self.them: Commander | None = None
        self._heard = 0
        self.over = ""                  # "won" or "lost"
        self.watching: list[Commander] = []     # the computer playing your side too
        self.set_level(self.level)
        self.board = Soundboard(self.sounds, self.field, self.sel.team)
        teams = {u.team for u in self.field.units if u.kind.building}
        self.bases = self.sel.team in teams and len(teams) > 1   # won and lost by buildings only if both have some
        self.board.on = self.hearing
        self.cam = [0, 0]
        self.mode = ""                  # an order waiting for its place
        self.queue = False              # waypoints
        self.formation = "loose"
        self.together = False           # keep to the slowest one's pace
        self.adding = False             # the + mode, for terminals that keep shift-clicks
        self.assigning = False          # c pressed: the next number makes a group
        self.paused = False
        self.drag: tuple[float, float, float, float] | None = None
        self.pings: list[tuple[float, float, str, float]] = []
        self.patrol: list[tuple[float, float]] = []
        self.message = "Drag round your units, then right-click somewhere to send them."
        self.messages_at = 0.0
        self.acc = 0.0
        self._click: tuple[float, int | None] | None = None
        self.size = (0, 0)
        self.losses = {1: 0, 2: 0}
        self.minimap = True
        self.placing = ""                # a ready building being placed
        self.hover: tuple[float, float] | None = None
        self.items: list[tuple[int, str, str]] = []                  # sidebar rows: (row, "make"/"place", name)
        self.pick = 0                    # the sidebar row chosen with [ and ]
        self.maker_id: int | None = None # the building whose list the sidebar shows
        self.mini_at: tuple[int, int, int, int, int] | None = None     # x, y, cols, rows, tiles a pixel
        self.known: dict[int, tuple[float, float, str, int]] = {}    # enemy buildings seen: id → x, y, glyph, team
        self.zoom = getattr(self, "zoom", 1)                          # 1, 2 or 3: how close (kept on r)
        self.fx = Effects(tile=self.tile())
        self.dying: list[tuple[float, float, float, object, int, float]] = []   # time, x, y, kind, team, facing
        self.was: dict[int, tuple[float, float]] = {}                 # where each unit was last frame

    def _event(self, name: str, data: dict) -> None:
        team = getattr(getattr(self, "sel", None), "team", 1)
        fx = getattr(self, "fx", None)
        board = getattr(self, "board", None)
        if board is not None and board.field is self.field:
            board.hear(name, data)
        if fx is not None and name in ("shot", "hit", "died", "strike"):
            self._effect(name, data)
        if name == "hacked":
            u = data["unit"]
            if data["team"] == team:
                self.say(f"Your hacker took their {u.kind.name}" + (f" for {int(u.taken_until - self.field.time)} s."
                                                                      if u.taken_until else ".") if data["by"] else
                         f"The {u.kind.name} is yours.")
            elif data["was"] == team:
                self.say(f"Their hacker took your {u.kind.name}!")
            self.pings.append((u.x, u.y, "attack", self.field.time))
        elif name == "released":
            u = data["unit"]
            if team in (data["team"], data["was"]):
                self.say(f"The {u.kind.name} is {'back with you' if data['team'] == team else 'theirs again'}.")
        elif name == "through":
            self.say(f"One got through the gate: {data['count']} so far.")
        elif name == "charged":
            self.say(f"Your {data['unit'].kind.name} is charged: choose it and press u." if data["team"] == team
                     else f"Warning: their {data['unit'].kind.name} is charged!")
        elif name == "strike" and data["team"] != team:
            self.pings.append((data["at"][0], data["at"][1], "attack", self.field.time))
            self.say(f"Their {data['unit'].kind.name} struck: {data['hit']} hit.")
        elif name == "ready" and data["team"] == team:
            self.say(f"A {data['kind']} is ready: click it in the sidebar to place it.")
        elif name == "low power" and data["team"] == team:
            self.say("Low power: build a plant, or things take twice as long.")
        if name == "died":
            self.losses[data["unit"].team] = self.losses.get(data["unit"].team, 0) + 1

    def click(self, name: str) -> None:
        """A sound of the screen's own: ``choose``, ``ack.move``, ``ack.attack``, ``cant``..."""
        board = getattr(self, "board", None)
        if board is not None:
            board.ui(name)

    def say(self, text: str) -> None:
        self.message = text
        self.messages_at = self.field.time

    # ----------------------------------------------------------- coordinates
    def tile(self) -> tuple[int, int]:
        """Cells to a tile, across and down, at this zoom."""
        z = getattr(self, "zoom", 1)
        return 2 * z, z

    def view_tiles(self) -> tuple[int, int]:
        W, H = self.size
        tw, th = self.tile()
        return max(1, (W - SIDE) // tw), max(1, (H - 1 - PANEL) // th)

    def set_zoom(self, zoom: int) -> None:
        """Come in closer (2 or 3: units as sprites) or go back out (1), keeping the middle."""
        zoom = max(ZOOMS[0], min(ZOOMS[-1], zoom))
        if zoom == self.zoom:
            return
        x0, y0, x1, y1 = self.on_screen()
        self.zoom = zoom
        self.fx = Effects(tile=self.tile())
        self.look_at(((x0 + x1) / 2, (y0 + y1) / 2))
        self.say(f"Zoom {zoom}×" + (": units drawn as sprites." if zoom > 1 else "."))

    # ------------------------------------------------------------- building
    def maker(self) -> Unit | None:
        """The building whose list the sidebar shows: the chosen one, if it makes anything, else
        the last one looked at, else the yard."""
        team = self.sel.team
        chosen = [u for u in self.sel.ours if u.kind.builds]
        if chosen:
            self.maker_id = chosen[0].id
            return chosen[0]
        last = self.field.by_id(self.maker_id) if self.maker_id is not None else None
        if last is not None and last.team == team:
            return last
        makers = [u for u in self.field.alive(team) if u.kind.builds]
        return next((u for u in makers if u.kind.name == "yard"), makers[0] if makers else None)

    def make(self, name: str) -> bool:
        b = self.maker()
        if b is None:
            self.say("Nothing of yours can make that.")
            self.click("cant")
            return False
        reason = self.field.produce(b, name)
        self.say(f"{name} on the way." if not reason else f"Can't make a {name}: {reason}.")
        self.click("cant" if reason else "choose")
        return not reason

    def unmake(self, name: str) -> None:
        b = self.maker()
        if b is None:
            return
        for i in range(len(b.queue) - 1, -1, -1):
            if b.queue[i] == name:
                self.field.cancel(b, i)
                self.say(f"One {name} fewer: the money's back.")
                return

    def put_down(self, at: tuple[float, float]) -> bool:
        """Place the building being placed with its middle near ``at``."""
        k = self.field.kind(self.placing)
        x, y = int(at[0]) - (k.size[0] - 1) // 2, int(at[1]) - (k.size[1] - 1) // 2
        reason = self.field.can_place(self.sel.team, self.placing, x, y)
        if reason:
            self.say(f"Can't put the {self.placing} there: {reason}.")
            self.click("cant")
            return False
        self.field.place(self.sel.team, self.placing, x, y)
        self.say(f"The {self.placing} is up.")
        self.placing = ""
        return True

    def to_world(self, x: int, y: int) -> tuple[float, float] | None:
        """The point in the world under screen cell ``(x, y)``, or None off the map."""
        vw, vh = self.view_tiles()
        tw, th = self.tile()
        tx, ty = x // tw, (y - 1) // th
        if y < 1 or not (0 <= tx < vw and 0 <= ty < vh):
            return None
        wx, wy = tx + self.cam[0], ty + self.cam[1]
        if not (0 <= wx < self.field.width and 0 <= wy < self.field.height):
            return None
        return (wx + 0.5, wy + 0.5)

    def look_at(self, at: tuple[float, float]) -> None:
        vw, vh = self.view_tiles()
        self.cam = [int(at[0] - vw / 2), int(at[1] - vh / 2)]
        self._clamp()

    def _clamp(self) -> None:
        vw, vh = self.view_tiles()
        self.cam[0] = max(0, min(self.cam[0], self.field.width - vw)) if self.field.width > vw else 0
        self.cam[1] = max(0, min(self.cam[1], self.field.height - vh)) if self.field.height > vh else 0

    def on_screen(self) -> tuple[float, float, float, float]:
        vw, vh = self.view_tiles()
        return (self.cam[0], self.cam[1], self.cam[0] + vw, self.cam[1] + vh)

    # ---------------------------------------------------------------- orders
    def order(self, kind: str, at: tuple[float, float] | None = None, target: Unit | None = None,
              queue: bool | None = None) -> int:
        """Give what's chosen an order (only the player's own units take it)."""
        units = self.sel.ours
        if not units:
            self.say("Choose some of your units first.")
            self.click("cant")
            return 0
        if self.watching:
            self.say("You're watching: z takes your side back.")
            return 0
        q = self.queue if queue is None else queue
        n = self.field.command(units, kind, at=at, target=target, queue=q, formation=self.formation,
                               together=self.together)
        if at is not None and n:
            self.pings.append((at[0], at[1], kind, self.field.time))
        if n:
            self.click("ack.attack" if kind in ("attack", "attack_move") else "ack.move")
        words = {"move": "moving", "attack": "attacking", "attack_move": "attack-moving", "patrol": "patrolling",
                 "guard": "guarding", "hold": "holding", "stop": "stopping"}[kind]
        if all(u.kind.building for u in units) and kind == "move":
            self.say("Rally point set: new units will gather there.")
        elif n:
            self.say(f"{n} {words}" + (" (after their other orders)" if q and kind not in ("hold", "stop") else ""))
        return n

    def seen_at(self, x: float, y: float) -> Unit | None:
        """The unit at a point, if your side can see it."""
        u = self.field.unit_at(x, y)
        return u if u is not None and self.field.sees(self.sel.team, u) else None

    def reinforce(self, n: int) -> list[Unit]:
        """``n`` more soldiers for your side, round your barracks (or your first unit)."""
        home = next((u for u in self.field.alive(self.sel.team) if u.kind.building), None) \
            or next(iter(self.field.alive(self.sel.team)), None)
        if home is None:
            return []
        spots = [p for p in self.field.spots((home.x + 4, home.y), n + 8)
                 if self.field.unit_at(*p, reach=0.5) is None][:n]
        return [self.field.add("soldier", self.sel.team, *p) for p in spots]

    def smart(self, at: tuple[float, float]) -> None:
        """A right-click's order."""
        under = self.seen_at(*at)
        if under is not None and under.team == self.sel.team and under.kind.holds and self._board(under):
            return
        if under is not None and under.team != self.sel.team:
            self.order("attack", target=under, at=under.at)
        elif under is not None and under not in self.sel and not under.kind.building:
            self.order("guard", target=under, at=under.at)
        elif self._dig(at):
            return
        else:
            self.order("move", at=at)

    def _board(self, carrier) -> bool:
        """Chosen soldiers sent aboard one of your carriers (a right-click on it)."""
        f = self.field
        riders = [u for u in self.sel.ours if u is not carrier and f.can_board(u, carrier)]
        if not riders or self.watching:
            return False
        room = carrier.kind.holds - len(carrier.cargo)
        f.command(riders[:room], "board", target=carrier)
        self.click("ack.move")
        self.say(f"{min(room, len(riders))} boarding the {carrier.kind.name}"
                 + (f"; {len(riders) - room} more won't fit." if len(riders) > room else "."))
        return True

    def _dig(self, at: tuple[float, float]) -> bool:
        """Chosen harvesters sent to dig where a right-click lands, if there's something to dig."""
        f = self.field
        what = f.yields(int(at[0]), int(at[1]))
        diggers = [u for u in self.sel.ours if u.kind.carry and u.kind.takes(what)] if what else []
        if not diggers or self.watching:
            return False
        f.command(diggers, "harvest", at=(int(at[0]) + 0.5, int(at[1]) + 0.5))
        self.click("ack.move")
        rest = [u for u in self.sel.ours if u not in diggers]
        if rest:
            f.command(rest, "move", at=at, formation=self.formation, together=self.together)
        self.say(f"{len(diggers)} harvester{'s' if len(diggers) > 1 else ''} to dig {what} there.")
        return True

    def place(self, at: tuple[float, float]) -> None:
        """A left-click while an order waits for its place."""
        mode = self.mode
        if mode == "strike":
            self.mode = ""
            spire = next((u for u in self.sel.ours if self.field.ready_to_strike(u)), None)
            if spire is not None:
                hit = self.field.strike(spire, at)
                self.pings.append((at[0], at[1], "attack", self.field.time))
                self.say(f"Strike! {len(hit)} hit.")
            return
        if mode == "patrol":
            self.order("patrol", at=at)
        elif mode == "guard":
            under = self.seen_at(*at)
            if under is not None and under.team == self.sel.team:
                self.order("guard", target=under, at=under.at)
            else:
                self.order("guard", at=at)
        elif mode == "attack_move":
            under = self.seen_at(*at)
            if under is not None and under.team != self.sel.team:
                self.order("attack", target=under, at=under.at)
            else:
                self.order("attack_move", at=at)
        else:
            self.order("move", at=at)
        self.mode = ""

    # ----------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            return self._mouse(ev)
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if self.briefing:
            if k == "q":
                self.leave()
            elif k in ("enter", "space", "escape", "i"):
                self.briefing = False
            return True
        if k == "i" and self.mission is not None:
            self.briefing = True
            return True
        if self.assigning and k in "123456789" and len(k) == 1:
            self.assigning = False
            n = self.sel.assign(k)
            self.say(f"Group {k}: {n} units." if n else f"Group {k} is empty now.")
            return True
        self.assigning = False
        if k in ("[", "]") and self.items:
            self.pick = (self.pick + (1 if k == "]" else -1)) % len(self.items)
            return True
        if k == "enter" and self.items:
            _, what, name = self.items[min(self.pick, len(self.items) - 1)]
            if what == "place":
                self.placing = name
                self.say(f"Placing a {name}: click where it goes, right-click or esc to stop.")
            else:
                self.make(name)
            return True
        if k == "backspace" and self.items:
            self.unmake(self.items[min(self.pick, len(self.items) - 1)][2])
            return True
        if k == "b":
            makers = [u for u in self.field.alive(self.sel.team) if u.kind.builds]
            if makers:
                now = self.maker()
                nxt = makers[(makers.index(now) + 1) % len(makers)] if now in makers else makers[0]
                self.sel.set([nxt])
                self.maker_id = nxt.id
                self.pick = 0
                self.say(f"The {nxt.kind.name}'s list.")
            return True
        if k.startswith("ctrl+") and len(k) == 6 and k[-1] in "123456789":
            n = self.sel.assign(k[-1])
            self.say(f"Group {k[-1]}: {n} units.")
        elif len(k) == 1 and k in "123456789":
            if self.sel.recall(k, now=self.clock()):
                mid = self.sel.middle()
                if mid:
                    self.look_at(mid)
            if not self.sel.groups.get(k):
                self.say(f"No group {k} yet: choose some units, then c and {k} (or ctrl+{k}).")
        elif k == "c":
            self.assigning = True
            self.say("Which group? Press 1 to 9.")
        elif k == "d":
            carriers = [u for u in self.sel.ours if u.kind.holds]
            if not carriers:
                self.say("Choose a carrier first (an APC); right-click it with soldiers to fill it.")
            else:
                out = sum(len(self.field.unload(c)) for c in carriers)
                self.say(f"{out} let out." if out else "Nobody's aboard.")
        elif k == "u":
            spires = [u for u in self.sel.ours if u.kind.charge]
            if not spires:
                self.say("Choose a superweapon first (a spire).")
            elif not any(self.field.ready_to_strike(u) for u in spires):
                u = spires[0]
                self.say(f"The {u.kind.name} is {int(100 * u.charged / u.kind.charge)}% charged.")
            elif self.watching:
                self.say("You're watching: z takes your side back.")
            else:
                self.mode = "strike"
                self.say("Strike: click where, anywhere you can see or have seen. Esc thinks better of it.")
        elif k in MODES:
            if not self.sel.ours:
                self.say("Choose some of your units first.")
            else:
                self.mode = MODES[k]
                self.say({"attack_move": "Attack-move: click where to go, fighting on the way.",
                          "move": "Move: click where to go.", "patrol": "Patrol: click the other end of the round.",
                          "guard": "Guard: click a spot or one of your units."}[self.mode])
        elif k == "h":
            self.order("hold")
        elif k == "s":
            self.order("stop")
        elif k == "n":
            self.hearing = self.board.on = not self.hearing
            self.say("Sounds on." if self.hearing else "Sounds off.")
        elif k == "o":
            self.formation = FORMATIONS[(FORMATIONS.index(self.formation) + 1) % len(FORMATIONS)]
            movers = [u for u in self.sel.ours if not u.kind.building]
            if len(movers) > 1:                       # the chosen ones take it up straight away
                ends = [u.orders[-1].at if u.orders and u.orders[-1].at and u.orders[-1].kind == "move" else u.at
                        for u in movers]
                mid = (sum(p[0] for p in ends) / len(ends), sum(p[1] for p in ends) / len(ends))
                self.field.command(movers, "move", at=mid, formation=self.formation, together=self.together)
                self.say(f"Formation: {self.formation}, taken up where they're going.")
            else:
                self.say(f"Formation: {self.formation}, for the next order.")
        elif k in ("z", "l", "v", "x") and not self.lab:
            self.say("That's one of the lab's tools: not in a game.")
        elif k == "z":
            self.watch(not self.watching)
        elif k == "l" and self.run is not None:
            self.say("The mission says how well the computer plays.")
        elif k == "l":
            self.set_level((self.level + 1) % (len(LEVELS) + 1))
            self.say(f"The computer plays at level {self.level}." if self.level else "The computer's stopped playing.")
        elif k == "=":
            self.set_zoom(self.zoom + 1)
        elif k == "-":
            self.set_zoom(self.zoom - 1)
        elif k == "v":
            self.field.fog = not self.field.fog
            self.say("Fog of war on: you see what your units see." if self.field.fog else "Fog of war off.")
        elif k == "tab":
            self.minimap = not self.minimap
        elif k == "j":
            self.together = not self.together
            self.say("Together: groups keep to the slowest one's pace." if self.together else
                     "Together off: each goes at its own pace.")
        elif k == "x" and self.run is not None:
            self.say("No free soldiers in a mission.")
        elif k == "x":
            made = self.reinforce(20)
            self.say(f"{len(made)} more soldiers by the barracks: try moving a crowd.")
        elif k == "w":
            self.queue = not self.queue
            self.say("Waypoints on: orders queue up." if self.queue else "Waypoints off: orders replace the last.")
        elif k == "+":
            self.adding = not self.adding
            self.say("Adding on: clicks and boxes add to what's chosen." if self.adding else "Adding off.")
        elif k == "e":
            units = self.sel.ours
            if units:
                same = self.sel.same_kind(units[0], self.on_screen())
                self.say(f"{len(same)} {units[0].kind.name}s on screen.")
        elif k == "f":
            mid = self.sel.middle()
            if mid:
                self.look_at(mid)
        elif k in ("left", "right", "up", "down", "shift+left", "shift+right", "shift+up", "shift+down"):
            far = 12 if k.startswith("shift+") else 4
            dx, dy = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}[k.split("+")[-1]]
            self.cam[0] += dx * far
            self.cam[1] += dy * far
            self._clamp()
        elif k == "space":
            self.paused = not self.paused
        elif k == "r":
            self.reset()
        elif k == "escape":
            if self.placing:
                self.placing = ""
            elif self.mode or self.drag:
                self.mode, self.drag = "", None
            elif self.sel.units:
                self.sel.clear()
            else:
                self.leave()
        elif k == "q":
            self.leave()
        else:
            return False
        return True

    def mini_world(self, x: int, y: int) -> tuple[float, float] | None:
        """The point in the world under minimap cell ``(x, y)``, or None if it's not on the minimap."""
        if not self.minimap or self.mini_at is None:
            return None
        mx, my, cols, rows, k = self.mini_at
        if not (mx <= x < mx + cols and my <= y < my + rows):
            return None
        wx = min(self.field.width - 0.5, (x - mx + 0.5) * k)
        wy = min(self.field.height - 0.5, ((y - my) * 2 + 1) * k)
        return (wx, wy)

    def _mouse(self, ev: Mouse) -> bool:
        if ev.x >= self.size[0] - SIDE and self.drag is None and ev.action == "press":
            for row, what, name in self.items:
                if row == ev.y:
                    self.pick = self.items.index((row, what, name))
                    if what == "place":
                        self.placing = "" if ev.button == "right" else name
                        if self.placing:
                            self.say(f"Placing a {name}: click where it goes, right-click or esc to stop.")
                    elif ev.button == "right":
                        self.unmake(name)
                    else:
                        self.make(name)
                    return True
        mini = self.mini_world(ev.x, ev.y)
        if mini is not None and self.drag is None:
            if ev.button == "left" and ev.action in ("press", "drag"):
                self.look_at(mini)
                return True
            if ev.button == "right" and ev.action == "press":
                self.mode = ""
                self.smart(mini)
                return True
            if ev.action in ("press", "release", "drag"):
                return True
        if self.placing:
            spot = self.to_world(ev.x, ev.y)
            self.hover = spot
            if ev.action == "press" and ev.button == "left" and spot is not None:
                self.put_down(spot)
                return True
            if ev.action == "press" and ev.button == "right":
                self.placing = ""
                return True
            if ev.action != "move":
                return True
        at = self.to_world(ev.x, ev.y)
        adding = bool(ev.mods & SHIFT) or self.adding
        if ev.action == "press" and ev.button == "left":
            if at is None:
                return True
            if self.mode:
                self.place(at)
                return True
            self.drag = (at[0], at[1], at[0], at[1])
            return True
        if ev.action == "drag" and ev.button in ("left", "none") and self.drag is not None:
            if at is not None:
                self.drag = (self.drag[0], self.drag[1], at[0], at[1])
            return True
        if ev.action == "release" and self.drag is not None:
            x0, y0, x1, y1 = self.drag
            if at is not None:
                x1, y1 = at
            self.drag = None
            if abs(x1 - x0) < 1 and abs(y1 - y0) < 1:
                self._clicked(x0, y0, adding)
            else:
                (lx, hx), (ly, hy) = sorted((x0, x1)), sorted((y0, y1))
                found = self.sel.box(lx - 0.5, ly - 0.5, hx + 0.5, hy + 0.5, add=adding)
                self.say(self._summary() if found else "Nothing of yours there.")
                if found:
                    self.click("choose")
            return True
        if ev.action == "press" and ev.button == "right":
            self.mode = ""
            if at is not None:
                self.smart(at)
            return True
        if ev.action in ("scroll_up", "scroll_down"):
            self.cam[1] += -3 if ev.action == "scroll_up" else 3
            self._clamp()
            return True
        if ev.action in ("scroll_left", "scroll_right"):
            self.cam[0] += -3 if ev.action == "scroll_left" else 3
            self._clamp()
            return True
        return False

    def _clicked(self, x: float, y: float, adding: bool) -> None:
        now = self.clock()
        if self.field.unit_at(x, y) is not None and self.seen_at(x, y) is None:
            x, y = -9.0, -9.0                           # hidden in the fog: as good as nothing there
        u = self.sel.click(x, y, add=adding)
        before = self._click
        self._click = (now, u.id if u else None)
        if u is not None and before is not None and before[1] == u.id and now - before[0] <= DOUBLE \
                and u.team == self.sel.team:
            same = self.sel.same_kind(u, self.on_screen())
            self.say(f"{len(same)} {u.kind.name}s on screen.")
            return
        self.say(self._summary() if u else "")
        if u is not None and u.team == self.sel.team:
            self.click("choose")

    # ------------------------------------------------------------------ time
    def leave(self) -> None:
        if self.back is not None:
            self.back()
        elif self.app is not None:
            self.app.quit()

    def set_level(self, level: int) -> None:
        """The computer plays the other side at ``level`` (1 to 5), or not at all (0)."""
        self.level = level
        if self.run is not None:
            self.them = None                                # the mission says who the computer plays
            return
        others = sorted({u.team for u in self.field.units if u.team != self.sel.team})
        self.them = Commander(self.field, others[0], level, seed=self.seed) if level and others else None
        self._heard = 0

    def watch(self, on: bool) -> None:
        """Let the computer play your side as well (at the other side's level, or 3), fog off, to
        watch; or take your side back."""
        if on:
            self.watching = [Commander(self.field, self.sel.team, self.level or 3, seed=self.seed + 7)]
            if self.them is None:
                self.set_level(3)
            self.field.fog = False
            self.sel.clear()
            self.say("Watching the computer play both sides. z takes your side back.")
        else:
            self.watching = []
            self.field.fog = True
            self.say("Your side's yours again.")

    def _effect(self, name: str, data: dict) -> None:
        f, u = self.field, data["unit"]
        team = self.sel.team
        if name == "shot" and f.sees(team, u):
            self.fx.fired(u.x + math.cos(u.facing) * 0.4, u.y + math.sin(u.facing) * 0.4, u.kind.weapon)
        elif name == "hit" and f.sees(team, data["target"]) and data["target"].alive:
            t = data["target"]
            self.fx.landed(t.x, t.y, u.kind.weapon, big=u.kind.splash > 0)
        elif name == "died" and (f.sees(team, u) or u.team == team):
            machine = u.kind.armour in ("heavy", "light") and u.kind.role != "infantry" or u.kind.moves != "land"
            self.fx.died(u.x, u.y, machine, u.kind.building)
            if not u.kind.building:
                self.dying.append((f.time, u.x, u.y, u.kind, u.team, u.facing))
        elif name == "strike":
            self.fx.struck(data["at"][0], data["at"][1], u.kind.blast)

    def _sparkle(self) -> None:
        """Green motes on whoever a medic heals; sparks on what a hacker's working on."""
        f, team = self.field, self.sel.team
        for u in f.alive():
            target = u.healing or u.hacking
            if target is not None and f.sees(team, target):
                at = self.fx.at(target.x, target.y)
                colours = ("#e0ffe8", "#6af08a", "#2a8a4a") if u.healing is not None else \
                    ("#ffffff", "#a8f0ff", "#62c8ff")
                self.fx.particles.add(preset("hit_spark", at=at, burst=3, colors=colours))

    def update(self, dt: float) -> None:
        self.board.flush(self.on_screen())
        self.fx.update(0 if self.paused or self.briefing else dt)
        if not (self.paused or self.briefing) and int(self.field.time * 3) != int((self.field.time - dt) * 3):
            self._sparkle()
        if self.paused or self.briefing:
            return
        self.acc = min(self.acc + dt, 0.25)
        while self.acc >= STEP:
            self.acc -= STEP
            if self.run is not None:
                self.run.step(STEP)
            else:
                self.field.step(STEP)
            if self.them is not None:
                self.them.update(STEP)
            for c in self.watching:
                c.update(STEP)
        if self.run is not None:
            if self.run.result and not self.over:
                self.say(f"You {self.run.result}: {self.run.why} r plays again.")
                self.finish(self.run.result)
            self._tidy()
            return
        if self.them is not None and self.them.waves > self._heard:
            self._heard = self.them.waves
            out = sum(1 for i in self.them._wave_ids if self.field.by_id(i) is not None)
            self.say(f"Their wave {self.them.waves} is coming: {out} units.")
            self.board.warn("warn.wave")
        if not self.over and self.bases:
            mine = any(u.kind.building for u in self.field.alive(self.sel.team))
            theirs = any(u.kind.building for u in self.field.alive() if u.team != self.sel.team)
            if not theirs or not mine:
                self.say("You won: their last building's down. r plays again." if mine else
                         "You lost your last building. r plays again.")
                self.finish("won" if mine else "lost")
        self._tidy()

    def finish(self, result: str) -> None:
        """The game's over: ``"won"`` or ``"lost"``, with its sound, and ``on_over`` told."""
        if self.over:
            return
        self.over = result
        self.click(result)
        if self.on_over is not None:
            self.on_over(result, self.field.time)

    def _tidy(self) -> None:
        self.pings = [p for p in self.pings if self.field.time - p[3] < 0.8]
        hidden = [u for u in self.sel.units if not self.field.sees(self.sel.team, u)]
        if hidden:
            self.sel.set([u for u in self.sel.units if u not in hidden])

    # ------------------------------------------------------------------ draw
    def _summary(self) -> str:
        units = self.sel.units
        if not units:
            return "Nothing chosen."
        if len(units) == 1:
            u = units[0]
            side = "yours" if u.team == self.sel.team else "theirs"
            rank = f", {u.rank_name}" if u.rank else ""
            kills = f" · {u.kills} beaten" if u.kills else ""
            if u.kind.holds:
                kills += f" · carrying {len(u.cargo)}/{u.kind.holds} (d lets them out)"
            if u.taken_until:
                kills += f" · taken for {max(0, int(u.taken_until - self.field.time))} s more"
            if u.kind.charge:
                kills += " · charged: u strikes" if self.field.ready_to_strike(u) else \
                    f" · {int(100 * u.charged / u.kind.charge)}% charged"
            return f"{u.kind.label} ({side}{rank}) · {u.hp}/{u.kind.hp} · {u.doing}{kills}"
        counts: dict[str, int] = {}
        for u in units:
            counts[u.kind.name] = counts.get(u.kind.name, 0) + 1
        return ", ".join(f"{n} {k}{'s' if n > 1 else ''}" for k, n in counts.items())

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        self.size = (W, H)
        self._clamp()
        f = self.field
        vw, vh = self.view_tiles()
        mine, theirs = len(f.alive(1)), len(f.alive(2))
        s.text(0, 0, " " * W, "on #10141c")
        them = f"computer level {self.level}" if self.them else "computer off"
        if self.run is not None:
            levels = sorted({c.level for c in self.run.commanders.values()})
            them = "computer level " + "/".join(map(str, levels)) if levels else "no computer"
        if self.watching:
            them = f"watching level {self.watching[0].level} against level {self.them.level if self.them else 0}"
        s.text(1, 0, f"{self.title} · {int(f.time) // 60}:{int(f.time) % 60:02d} · yours {mine} · theirs {theirs}"
                     f" · {them}" + (f" · you {self.over}" if self.over else "")
                     + (" · paused" if self.paused else ""), "#c8c0b0 on #10141c")
        for ty in range(vh):
            wy = ty + self.cam[1]
            if wy >= f.height:
                break
            for tx in range(vw):
                wx = tx + self.cam[0]
                if wx >= f.width:
                    break
                tile = f.rows[wy][wx]
                tile = dug(f, wx, wy, tile)
                text, fg, bg = f.terrain[tile].look
                if not f.visible(self.sel.team, wx, wy):
                    if f.explored(self.sel.team, wx, wy):
                        fg, bg = dim(fg), dim(bg)
                    else:
                        text, fg, bg = "  ", DARK, DARK
                if self.zoom == 1:
                    s.text(tx * 2, ty + 1, text, f"{fg} on {bg}")
                else:
                    line = text * self.zoom
                    for j in range(self.zoom):
                        s.text(tx * 2 * self.zoom, ty * self.zoom + 1 + j, line, f"{fg} on {bg}")
        if self.zoom > 1:
            self._close_up(s)
            self._side(s)
            if self.briefing:
                self._briefing(s)
            self._panel(s)
            return
        chosen = self.sel.units
        for u in chosen:                                  # paths and orders of what's chosen
            if u.team != self.sel.team:
                continue
            for cx, cy in u.path[:14]:
                self._put(s, cx + 0.5, cy + 0.5, "·", TEAM[u.team], keep_bg=True, right=True)
            for o in u.orders:
                spots = o.points if o.kind == "patrol" else ([o.at] if o.at else [])
                for p in spots:
                    mark, colour = MARK.get(o.kind, ("○", "#c8c0b0"))
                    self._put(s, p[0], p[1], mark, colour, keep_bg=True, right=True)
            if u.kind.building and u.rally:
                self._put(s, u.rally[0], u.rally[1], "⚑", "#ffd27a", keep_bg=True)
        team = self.sel.team
        for u in f.alive():
            if u.team != team and u.kind.building and f.sees(team, u):
                self.known[u.id] = (u.x, u.y, u.kind.name, u.team)
        alive = {u.id for u in f.alive()}
        for uid, (x, y, name, side) in list(self.known.items()):
            if uid not in alive and f.visible(team, x, y):
                del self.known[uid]                     # seen to be gone
            elif not f.visible(team, x, y):
                self._building(s, x, y, f.kind(name), dim(TEAM.get(side, "#c8c0b0")), shown=False)
        for u in sorted(f.alive(), key=lambda u: (u.kind.building is False, u.id)):
            if not f.sees(team, u):
                continue
            colour = TEAM.get(u.team, "#c8c0b0")
            if u.kind.building:
                self._building(s, u.x, u.y, u.kind, colour, chosen=u in self.sel, unit=u)
                continue
            glyph = u.kind.glyph
            if u in self.sel:
                self._put(s, u.x, u.y, glyph, f"bold #10141c on {colour}", raw=True)
            else:
                self._put(s, u.x, u.y, glyph, f"bold {colour}", keep_bg=True)
            if u.load:
                res = f.resources.get(u.carrying)
                self._put(s, u.x, u.y, res.glyph if res else "∴", res.colour if res else "#e8c050",
                          keep_bg=True, right=True)
            elif u.rank and u.hp == u.kind.hp:
                self._put(s, u.x, u.y, "'" if u.rank == 1 else '"', "bold #ffd27a", keep_bg=True, right=True)
            elif u.hp < u.kind.hp:
                share = u.hp / u.kind.hp
                pip = "▁▂▃▄▅▆▇"[min(6, int(share * 7))]
                self._put(s, u.x, u.y, pip, "#7ad06a" if share > 0.5 else "#e0b040" if share > 0.25 else "#ff5a4a",
                          keep_bg=True, right=True)
        for shot in f.shots:                              # in flight, where your side can see
            if shot.team == team or f.visible(team, shot.x, shot.y):
                mark, colour = SHOTS.get(shot.weapon, ("·", "#ffffff"))
                self._put(s, shot.x, shot.y, mark, f"bold {colour}", keep_bg=True, right=shot.x % 1 >= 0.5)
        if self.placing and self.hover is not None:
            k = f.kind(self.placing)
            x0 = int(self.hover[0]) - (k.size[0] - 1) // 2
            y0 = int(self.hover[1]) - (k.size[1] - 1) // 2
            ok = not f.can_place(team, self.placing, x0, y0)
            for j in range(k.size[1]):
                for i in range(k.size[0]):
                    c = self._cell(x0 + i + 0.5, y0 + j + 0.5)
                    if c is not None:
                        s.text(c[0], c[1], k.glyph + " " if (i, j) == (0, 0) else "  ",
                               f"bold #10141c on {'#5ac05a' if ok else '#d05a4a'}")
        for x, y, kind, t in self.pings:
            if int((f.time - t) * 8) % 2 == 0:
                mark, colour = MARK.get(kind, ("○", "#ffffff"))
                self._put(s, x, y, mark, "bold " + colour, keep_bg=True)
        if self.drag is not None:
            self._box(s, *self.drag)
        self._side(s)
        if self.briefing:
            self._briefing(s)
        self._panel(s)

    def _close_up(self, s: Surface) -> None:
        """The field at 2× or 3×: buildings and units as sprites in quadrant pixels, shots with
        their trails, the dying going down, and the effects; marks over them."""
        f, team = self.field, self.sel.team
        tw, th = self.tile()
        pw, ph = tw * 2, th * 2                                # quadrant pixels to a tile
        vw, vh = self.view_tiles()
        cx0, cy0 = self.cam
        layer = Layer()
        now = f.time
        frame = int(now * 6)

        def at(x: float, y: float, w: int, h: int) -> tuple[int, int]:
            return round((x - cx0) * pw - w / 2), round((y - cy0) * ph - h / 2)
        for uid, (x, y, name, side) in list(self.known.items()):
            if not f.visible(team, x, y):
                k = f.kind(name)
                pix = building_sprite(name, (pw, ph), k.size, dim(TEAM.get(side, "#c8c0b0")))
                layer.add(pix, *at(x, y, pw * k.size[0], ph * k.size[1]))
        alive = f.alive()
        for u in alive:
            if u.kind.building and f.sees(team, u):
                hurt = 1 - u.hp / u.kind.hp if u.kind.hp else 0.0
                hurt = 0.0 if hurt <= 0.5 else 0.6 if hurt <= 0.75 else 0.9     # three looks, so few to keep
                pix = building_sprite(u.kind.name, (pw, ph), u.kind.size, TEAM.get(u.team, "#c8c0b0"), u in self.sel,
                                      u.kind.damage > 0 and not u.kind.charge, hurt, frame % 2 if hurt > 0.75 else 0,
                                      0.0 if math.cos(u.facing) >= -0.2 else math.pi)
                layer.add(pix, *at(u.x, u.y, pw * u.kind.size[0], ph * u.kind.size[1]))
        self.dying = [d for d in self.dying if now - d[0] < DIE_SECONDS]
        for t0, x, y, kind, side, facing in self.dying:
            if f.visible(team, x, y):
                share = round((now - t0) / DIE_SECONDS * 4) / 4
                pix = sprite(look_for(kind), "die", 0, facing, (pw, ph), TEAM.get(side, "#c8c0b0"), share)
                layer.add(pix, *at(x, y, pw, ph))
        moved = {}
        for u in alive:
            if u.kind.building or not f.sees(team, u):
                continue
            last = self.was.get(u.id)
            moved[u.id] = (u.x, u.y)
            going = last is not None and (abs(last[0] - u.x) + abs(last[1] - u.y)) > 1e-3
            busy = u.healing is not None or u.hacking is not None
            state = "attack" if busy and frame % 3 else \
                "attack" if u.cool > u.kind.every - 0.15 and u.kind.damage > 0 and u.hits else \
                "move" if going or (u.path and u.order is not None) else "idle"
            pix = sprite(look_for(u.kind), state, frame, u.facing, (pw, ph), TEAM.get(u.team, "#c8c0b0"))
            layer.add(pix, *at(u.x, u.y, pw, ph))
        self.was = moved
        for shot in f.shots:
            if shot.team == team or f.visible(team, shot.x, shot.y):
                hx, hy = at(shot.x, shot.y, 0, 0)
                tx, ty = shot.target.x - shot.x, shot.target.y - shot.y
                for dx, dy, colour in shot_pixels(shot.weapon, tx, ty):
                    layer.add(((colour,),), hx + dx, hy + dy)
        W = s.width
        view = (0, 1, min(vw * tw, W - SIDE), 1 + vh * th)

        def ground(sx: int, sy: int) -> str:
            wx, wy = int(sx / tw) + cx0, int((sy - 1) / th) + cy0
            if not (0 <= wx < f.width and 0 <= wy < f.height):
                return DARK
            look = f.terrain[dug(f, wx, wy, f.rows[wy][wx])].look
            if f.visible(team, wx, wy):
                return look[2]
            return dim(look[2]) if f.explored(team, wx, wy) else DARK
        layer.draw(s, (0, 1), view, ground)
        self.fx.draw(s, origin=(-cx0 * tw, -cy0 * th + 1))
        for u in alive:                                       # what's chosen, and health
            if not f.sees(team, u):
                continue
            w, h = u.kind.size if u.kind.building else (1, 1)
            left = round((u.x - w / 2 - cx0) * tw)
            top = round((u.y - h / 2 - cy0) * th) + 1
            right, bottom = left + w * tw - 1, top + h * th - 1
            if u in self.sel:
                for x, y, ch in ((left, top, "▛"), (right, bottom, "▟")):
                    if view[0] <= x < view[2] and view[1] <= y < view[3]:
                        s.text(x, y, ch, f"#ffd27a on {ground(x, y)}")
            if u.hp < u.kind.hp and view[0] <= right < view[2] and view[1] <= top < view[3]:
                share = u.hp / u.kind.hp
                s.text(right, top, "▁▂▃▄▅▆▇"[min(6, int(share * 7))],
                       f"{'#7ad06a' if share > 0.5 else '#e0b040' if share > 0.25 else '#ff5a4a'} on {ground(right, top)}")
        for u in self.sel.units:                                # where they're going
            if u.team != team:
                continue
            for o in u.orders:
                for p in (o.points if o.kind == "patrol" else ([o.at] if o.at else [])):
                    mark, colour = MARK.get(o.kind, ("○", "#c8c0b0"))
                    self._put(s, p[0], p[1], mark, colour, keep_bg=True)
            if u.kind.building and u.rally:
                self._put(s, u.rally[0], u.rally[1], "⚑", "#ffd27a", keep_bg=True)
        if self.placing and self.hover is not None:
            k = f.kind(self.placing)
            x0 = int(self.hover[0]) - (k.size[0] - 1) // 2
            y0 = int(self.hover[1]) - (k.size[1] - 1) // 2
            ok = not f.can_place(team, self.placing, x0, y0)
            for j in range(k.size[1] * th):
                for i in range(k.size[0] * tw):
                    x, y = (x0 - cx0) * tw + i, (y0 - cy0) * th + 1 + j
                    if view[0] <= x < view[2] and view[1] <= y < view[3]:
                        s.text(x, y, k.glyph if (i, j) == (0, 0) else " ",
                               f"bold #10141c on {'#5ac05a' if ok else '#d05a4a'}")
        for x, y, kind, t in self.pings:
            if int((f.time - t) * 8) % 2 == 0:
                mark, colour = MARK.get(kind, ("○", "#ffffff"))
                self._put(s, x, y, mark, "bold " + colour, keep_bg=True)
        if self.drag is not None:
            self._box(s, *self.drag)

    def _panel(self, s: Surface) -> None:
        """The two lines at the foot: what's chosen, then news and what's on, and the keys."""
        W, H = s.width, s.height
        f = self.field
        row = H - PANEL
        s.text(0, row, " " * W, "on #161a22")
        s.text(1, row, self._summary()[:W - 2], "#e8e0d0 on #161a22")
        bits = []
        if self.placing:
            bits.append(f"placing a {self.placing}: click the ground · esc stops")
        elif self.mode:
            bits.append(f"{self.mode.replace('_', '-')}: click a place · esc cancels")
        if not f.fog:
            bits.append("fog off")
        if self.formation != "loose":
            bits.append(f"formation {self.formation}")
        if self.together:
            bits.append("together")
        if self.queue:
            bits.append("waypoints on")
        if self.adding:
            bits.append("adding on")
        groups = [f"{g}:{len(ids)}" for g, ids in sorted(self.sel.groups.items()) if ids]
        if groups:
            bits.append("groups " + " ".join(groups))
        if self.losses[1] or self.losses[2]:
            bits.append(f"lost {self.losses[1]} · beaten {self.losses[2]}")
        fresh = self.message if self.message != self._summary() and f.time - self.messages_at < 4 \
            and not (self.placing and self.message.startswith("Placing")) else ""
        line = " · ".join(([fresh] if fresh else []) + bits)
        if not line and len(self.sel.units) == 1:
            u = self.sel.units[0]
            line = f"{u.kind.role} · {u.kind.about}" if u.kind.role else u.kind.about
        s.text(0, row + 1, " " * W, "on #161a22")
        s.text(1, row + 1, line[:W - 2], "#a8a090 on #161a22")
        key_hints(s, H - 1, [("drag", "choose"), ("right-click", "order"), ("a", "attack-move"), ("p", "patrol"),
                             ("g", "guard"), ("h", "hold"), ("s", "stop"), ("o", "formation"), ("w", "waypoints"),
                             ("c 1-9", "group"), ("b", "buildings"), ("l", "level"), ("z", "watch"), ("v", "fog"), ("tab", "map"), ("= -", "zoom"), ("x", "more"),
                             ("arrows", "look"), ("space", "pause"), ("q", "quit")]
                  if self.mission is None else
                  [("drag", "choose"), ("right-click", "order"), ("i", "briefing"), ("a", "attack-move"),
                   ("p", "patrol"), ("g", "guard"), ("h", "hold"), ("s", "stop"), ("o", "formation"),
                   ("c 1-9", "group"), ("b", "buildings"), ("tab", "map"), ("= -", "zoom"), ("arrows", "look"),
                   ("space", "pause"), ("r", "again"), ("q", "quit")], 1)

    def _briefing(self, s: Surface) -> None:
        """The mission's briefing and objectives, in a box over the field."""
        m = self.mission
        W, H = s.width, s.height
        w = min(70, W - 4)
        lines = [(m.title, "bold #ffd27a")] + [("", "")]
        lines += [(chunk, "#e8e0d0") for chunk in _wrap(m.briefing, w - 4)] + [("", "")]
        lines += [("Objectives", "bold #c8c0b0")]
        for o, state in self.run.objectives():
            mark = {"done": "✓", "failed": "✗"}.get(state, "○")
            note = self.run.note(o)
            for i, chunk in enumerate(_wrap(o.text + (" (if you can)" if o.optional else "") +
                                            (f" ({note})" if note else ""), w - 8)):
                lines.append((f"  {mark if i == 0 else ' '} {chunk}", "#a8a090" if o.optional else "#e8e0d0"))
        lines += [("", ""), ("enter or space to begin · i shows this again · q quits", "#6a6470")]
        h = len(lines) + 2
        x0, y0 = (W - w) // 2, max(1, (H - h) // 2)
        for j in range(h):
            s.text(x0, y0 + j, " " * w, "on #161a26")
        for j, (text, style) in enumerate(lines):
            if text:
                s.text(x0 + 2, y0 + 1 + j, text[:w - 4], f"{style} on #161a26")

    def _objectives(self, s: Surface, x0: int, top: int, bottom: int, bg: str) -> int:
        """The mission's objectives at the foot of the sidebar; the row they start on."""
        rows = []
        for o, state in self.run.objectives():
            mark, colour = {"done": ("✓", "#6ad06a"), "failed": ("✗", "#ff6a5a")}.get(state, ("○", "#e8e0d0"))
            note = self.run.note(o)
            for i, chunk in enumerate(_wrap(o.text + (f" ({note})" if note else ""), SIDE - 6)):
                rows.append((f"{mark if i == 0 else ' '} {chunk}", colour if not o.optional or state else "#a8a090"))
        start = max(top, bottom - len(rows) - 1)
        if start >= bottom - 1:
            return bottom
        s.text(x0 + 2, start, "Objectives (i)", f"bold #c8c0b0 on {bg}")
        for j, (text, colour) in enumerate(rows[:bottom - start - 1]):
            s.text(x0 + 2, start + 1 + j, text, f"{colour} on {bg}")
        return start

    def _side(self, s: Surface) -> None:
        """The sidebar: money and power, the minimap, and what the chosen building makes."""
        f, team = self.field, self.sel.team
        W, H = s.width, s.height
        x0, bottom = W - SIDE, H - PANEL
        bg = "#12161e"
        for y in range(1, bottom):
            s.text(x0, y, " " * SIDE, f"on {bg}")
        s.text(x0, 1, "│", f"#2a3040 on {bg}")
        if self.run is not None:
            bottom = self._objectives(s, x0, 12, bottom, bg)
        made, used = f.power(team)
        s.text(x0 + 2, 1, f"$ {f.money.get(team, 0)}", f"bold #e8c050 on {bg}")
        at = x0 + 2
        for store, amount in self.stores(team).items():
            res = next((r for r in f.resources.values() if r.store == store), None)
            text = f"{res.glyph if res else '◆'} {amount} {store}"
            if at + len(text) > x0 + SIDE - 1:
                break
            s.text(at, 2, text, f"bold {res.colour if res else '#c8c0b0'} on {bg}")
            at += len(text) + 2
        low = used > made
        s.text(x0 + 13, 1, f"⚡ {made}/{used}" + (" LOW" if low else ""),
               f"bold {'#ff6a5a' if low else '#7ad06a'} on {bg}")
        y = 3
        if self.minimap:
            y = self._minimap(s, x0 + 2, y, SIDE - 4) + 1
        else:
            self.mini_at = None
        self.items = []
        b = self.maker()
        if b is None or y >= bottom - 1:
            return
        s.text(x0 + 2, y, f"{b.kind.name.capitalize()} makes:", f"bold #c8c0b0 on {bg}")
        y += 1
        for name in f.ready.get(team, []):
            if y >= bottom:
                break
            self.items.append((y, "place", name))
            self._item(s, x0, y, f"▶ {name}", "ready · place", "#ffd27a", bg)
            y += 1
        for name in b.kind.builds:
            if y >= bottom:
                break
            k = f.kind(name)
            reason = f.why_not(team, name, b)
            count = b.queue.count(name)
            if b.queue and b.queue[0] == name:
                share = b.progress / k.time
                status = "▰" * int(share * 6) + "▱" * (6 - int(share * 6)) + (f" ×{count}" if count > 1 else "")
                colour = "#e8e0d0"
            elif count:
                status, colour = f"×{count} waiting", "#c8c0b0"
            elif reason and not reason.startswith("needs ") or (reason and "more" not in reason):
                status, colour = reason.replace("needs a ", "needs "), "#6a6470"
            else:
                status, colour = price(f, k), "#e8e0d0" if not reason else "#a08060"
            self.items.append((y, "make", name))
            self._item(s, x0, y, f"{k.glyph} {name}", status, colour, bg)
            y += 1
        if y < bottom:
            s.text(x0 + 2, y, "click makes · right undoes"[:SIDE - 3], f"#6a6470 on {bg}")

    def stores(self, team: int) -> dict[str, int]:
        """The stores besides money worth showing: those something costs, or the side holds."""
        f = self.field
        makes = {n for b in f.alive(team) if b.kind.building for n in b.kind.builds}
        wanted = {n for k in f.kinds.values() if k.name in makes or not makes for n, _ in k.costs}
        return {n: v for n, v in f.stores(team).items() if n != MONEY and (n in wanted or v)} | \
            {n: 0 for n in sorted(wanted) if n not in f.stores(team)}

    def _item(self, s: Surface, x0: int, y: int, label: str, status: str, colour: str, bg: str) -> None:
        picked = self.items and self.items[min(self.pick, len(self.items) - 1)][0] == y
        back = "#222838" if picked else bg
        s.text(x0 + 1, y, " " * (SIDE - 1), f"on {back}")
        s.text(x0 + 2, y, label[:12], f"bold {colour} on {back}")
        s.text(x0 + SIDE - 1 - len(status[:13]), y, status[:13], f"{colour} on {back}")

    def _building(self, s: Surface, x: float, y: float, kind, colour: str, chosen: bool = False,
                  shown: bool = True, unit: Unit | None = None) -> None:
        """A building over its tiles, its letter in the top left, health at the top right."""
        w, h = kind.size
        left, top = round(x - w / 2), round(y - h / 2)
        fill = mix(colour, "#0a0c12", 0.25 if chosen else 0.55)
        for j in range(h):
            for i in range(w):
                c = self._cell(left + i + 0.5, top + j + 0.5)
                if c is None:
                    continue
                text = "  "
                if (i, j) == (0, 0):
                    text = kind.glyph + " "
                s.text(c[0], c[1], text, f"bold {'#10141c' if chosen else colour} on {fill}")
        if unit is not None and unit.hp < kind.hp:
            share = unit.hp / kind.hp
            c = self._cell(left + w - 0.5, top + 0.5)
            if c is not None:
                pip = "▁▂▃▄▅▆▇"[min(6, int(share * 7))]
                s.text(c[0] + 1, c[1], pip, f"{'#7ad06a' if share > 0.5 else '#e0b040' if share > 0.25 else '#ff5a4a'} on {fill}")

    def _minimap(self, s: Surface, mx: int, my: int, cols: int) -> int:
        """The whole field small at ``(mx, my)``, at most ``cols`` wide: ground, fog, units and the
        view. Returns the row below it."""
        f, team = self.field, self.sel.team
        k = max(1, math.ceil(f.width / cols))
        pw, ph = math.ceil(f.width / k), math.ceil(f.height / k)
        rows = (ph + 1) // 2
        canvas = PixelCanvas(pw, ph)
        for py in range(ph):
            for px in range(pw):
                wx, wy = min(f.width - 1, px * k + k // 2), min(f.height - 1, py * k + k // 2)
                tile = f.rows[wy][wx]
                tile = dug(f, wx, wy, tile)
                colour = f.terrain[tile].look[1]
                if not f.visible(team, wx, wy):
                    colour = dim(colour) if f.explored(team, wx, wy) else DARK
                canvas.set(px, py, colour)
        for uid, (x, y, name, side) in self.known.items():
            if not f.visible(team, x, y):
                canvas.set(int(x) // k, int(y) // k, dim(TEAM.get(side, "#c8c0b0")))
        for u in f.alive():
            if f.sees(team, u):
                colour = "#ffd27a" if u in self.sel else TEAM.get(u.team, "#c8c0b0")
                for cx, cy in u.cells:
                    canvas.set(cx // k, cy // k, colour)
        x0, y0, x1, y1 = self.on_screen()
        ax, ay = int(x0) // k, int(y0) // k
        bx, by = min(pw - 1, (int(x1) - 1) // k), min(ph - 1, (int(y1) - 1) // k)
        canvas.rect(ax, ay, bx - ax + 1, by - ay + 1, "#8a8478")
        canvas.draw(s, mx, my, bg=DARK)
        self.mini_at = (mx, my, pw, rows, k)
        return my + rows

    def _cell(self, x: float, y: float) -> tuple[int, int] | None:
        """The cell a tile's mark goes in: the tile itself at 1×, its middle when closer."""
        vw, vh = self.view_tiles()
        tw, th = self.tile()
        tx, ty = int(x) - self.cam[0], int(y) - self.cam[1]
        if not (0 <= tx < vw and 0 <= ty < vh):
            return None
        return (tx * tw + (tw // 2 - 1 if tw > 2 else 0), ty * th + 1 + th // 2)

    def _put(self, s: Surface, x: float, y: float, text: str, style: str, keep_bg: bool = False,
             right: bool = False, raw: bool = False) -> None:
        c = self._cell(x, y)
        if c is None:
            return
        cx = c[0] + (1 if right else 0)
        if keep_bg:
            bg = self.field.ground(int(x), int(y)).look[2]
            style = f"{style} on {bg}"
        s.text(cx, c[1], text, style)

    def _box(self, s: Surface, x0: float, y0: float, x1: float, y1: float) -> None:
        lo_x, hi_x = sorted((int(x0), int(x1)))
        lo_y, hi_y = sorted((int(y0), int(y1)))
        vw, vh = self.view_tiles()
        tw, th = self.tile()
        a = (max(0, lo_x - self.cam[0]) * tw, max(0, lo_y - self.cam[1]) * th + 1)
        b = (min(vw - 1, hi_x - self.cam[0]) * tw + tw - 1, min(vh - 1, hi_y - self.cam[1]) * th + th)
        if a[0] > b[0] or a[1] > b[1]:
            return
        style = "bold #ffd27a"
        for x in range(a[0], b[0] + 1):
            s.text(x, a[1], "─", style)
            s.text(x, b[1], "─", style)
        for y in range(a[1], b[1] + 1):
            s.text(a[0], y, "│", style)
            s.text(b[0], y, "│", style)
        for x, y, ch in ((a[0], a[1], "┌"), (b[0], a[1], "┐"), (a[0], b[1], "└"), (b[0], b[1], "┘")):
            s.text(x, y, ch, style)


__all__ = ["MARK", "MODES", "RtsScene", "TEAM"]
