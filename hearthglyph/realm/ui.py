"""Terminal scenes for the realm: exploration, ATB battles, inventory, party, endings."""
from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Callable
from dataclasses import dataclass, field

from ..term import (App, Key, LogView, Menu, MenuItem, Mouse, Pager, PixelCanvas, Rect, Scene, Style, Surface,
                    alert, confirm, draw_pixels, gauge, key_hints, open_palette, panel, current_theme as theme)
from ..term.buffer import Buffer
from ..term.color import Color
from ..term.motion import Flash, HitStop, Popups, Shake, Spring, reduce_motion
from .lighting import EMISSIVE, AreaLight
from ..term.dialogs import Command as PaletteCommand
from ..term.markup import length as mlen
from . import art, mapart
from .battle import Battle, BattleEvent, Command, apply_item, auto_command
from .battlefx import BattleFX
from .rules import DEFAULT as DEFAULT_RULES
from .rules import describe_ability
from .walking import Walker
from .bestiary import TIER_SCALE, roll_encounter, spawn_group
from .geometry import KEY_DIRS, Vec
from .rpg import ABILITIES, ELEMENT_COLOR, ITEMS, JOBS, STATUSES, Combatant, Party, default_party, exp_to_next
from .quests import QUESTS, QuestLog
from .shops import SHOPS, Shop, buy, sell, sellable
from .tiles import TILES
from .save import AUTOSAVE, save_game
from .world import SH, SW, Area, Entity, World, ashen_deep
from ..errors import HearthglyphException, HearthValueError
from ..term.words import translated

PLAYER_STYLE = Style.parse("bold #ffffff")
MEMORY_STYLE = Style.parse("#3d3631 on #0c0a09")
SIDEBAR = 30


# ======================================================================= model
@dataclass
class Adventure:
    """Everything that persists across scenes for one play-through."""
    seed: int = 7
    world: World = field(init=False)
    party: Party = field(default_factory=default_party)
    rng: random.Random = field(init=False)
    area_key: str = ""
    pos: Vec = Vec(0, 0)
    respawn: tuple[str, Vec] | None = None
    battles: int = 0
    steps: int = 0
    won: bool = False
    talked: set = field(default_factory=set)
    quests: QuestLog = field(default_factory=QuestLog)
    play_time: float = 0.0
    source: str | None = None                # an adventure folder to play instead of Ashen Deep
    original_entities: dict = field(init=False, repr=False)
    story: dict | None = field(init=False, default=None, repr=False)

    def __post_init__(self) -> None:
        if self.source:
            from .adventure import build_world, load_adventure, setup_party
            self.source = str(Path(self.source).resolve())
            self.story = load_adventure(self.source)
            self.world = build_world(self.story)
            setup_party(self.party, self.story)
        else:
            from .content import unregister_content
            unregister_content()                       # no adventure's own monsters in Ashen Deep
            self.world = ashen_deep(self.seed)
        self.original_entities = {k: list(a.entities) for k, a in self.world.areas.items()}
        self.rng = random.Random(self.seed * 31 + 1)
        self.area_key = self.world.start_area
        self.pos = self.world.start_pos
        self.respawn = (self.area_key, self.pos)

    @property
    def area(self) -> Area:
        return self.world.areas[self.area_key]

    @property
    def goal(self) -> str | None:
        """The foe whose defeat wins an adventure (None in Ashen Deep, where it's Ashmaw)."""
        return ((self.story or {}).get("goal") or {}).get("defeat")

    @property
    def rules(self):
        """The damage model's numbers: the usual ones, or as the adventure changes them."""
        from .rules import Rules
        return Rules.from_dict((self.story or {}).get("rules")) if self.story else DEFAULT_RULES

    @property
    def title(self) -> str:
        return self.story["title"] if self.story else "Ashen Deep"

    @property
    def light(self) -> int:
        return 8 if self.party.has_key("lantern") else 3


def _put(s: Surface, x: int, y: int, ch: str, st: Style) -> None:
    """Fast single-cell write (map rendering hot path)."""
    ax, ay = s.rect.x + x, s.rect.y + y
    if s.clip.contains(ax, ay):
        b: Buffer = s.buffer
        b._set(ay * b.width + ax, ax, ch, st)


FLAME = ("#ffcf5a", "#ff8c42", "#ffb36b", "#fff0b0")
_ENTITY_STYLES: dict[tuple, Style] = {}


def _ent_style(fg: str, bg, extra: str = "bold") -> Style:
    key = (fg, bg, extra)
    st = _ENTITY_STYLES.get(key)
    if st is None:
        st = _ENTITY_STYLES[key] = Style.parse(f"{extra} {fg}".strip()) + Style(bg=bg)
    return st


def draw_area(s: Surface, area: Area, cam: Vec, visible: set | None, player: Vec | None,
              blink: bool = False, clock: float = 0.0, light=None) -> None:
    """Draw ``area`` with ``cam`` as the top-left map cell (may be negative to centre).

    ``clock`` animates water, fire and swaying grass, and makes the player's flame flicker.
    ``light`` (a :class:`~hearthglyph.term.light.LightMap` over the area) colours each tile by
    the light on it.
    """
    m = area.map
    ents = {e.pos: e for e in area.entities}
    for vy in range(s.height):
        my = cam.y + vy
        if my < 0 or my >= m.height:
            continue
        for vx in range(s.width):
            mx = cam.x + vx
            if mx < 0 or mx >= m.width:
                continue
            t = TILES[m.tiles[my * m.width + mx]]
            if visible is not None and (mx, my) not in visible:
                if m.explored[my * m.width + mx]:
                    _put(s, vx, vy, t.glyph, MEMORY_STYLE)
                continue
            ch, st = t.look(mx, my, clock)
            bg = st.bg
            e = ents.get((mx, my))
            if e is not None:
                ch, fg, extra = e.glyph, e.color, "bold"
                if e.kind == "chest" and e.data.get("open"):
                    ch, fg, extra = "□", "#7a6040", ""
                elif e.glyph in ("S", "W"):                # shades and wraiths flicker
                    fg = (("#9a88e8", "#6a5aa8", "#c8b8ff") if e.glyph == "S" else
                          ("#7a6ab0", "#4e4080", "#ff5a3a"))[int(clock * 5 + mx) % 3]
                elif e.kind == "elite":
                    fg = e.color if int(clock * 3) % 2 else "#ffd24a"
                elif e.kind == "npc" and e.data.get("quest"):
                    ch = "☺"
                if e.stun > 0 and blink:
                    extra = "dim"
                st = _ent_style(fg, bg, extra)
            if player is not None and (mx, my) == player:
                ch, st = "@", _ent_style(FLAME[int(clock * 6) % len(FLAME)], bg)
            elif light is not None:
                st = _lit(st, light, mx, my)
            _put(s, vx, vy, ch, st)


_LIT: dict[tuple, Style] = {}


def _lit(st: Style, light, x: int, y: int) -> Style:
    """``st`` with its colours under the light at ``(x, y)`` (flames and lava keep theirs)."""
    i = y * light.width + x
    if light.ambient == (1.0, 1.0, 1.0) and i not in light.touched:
        return st
    lv = light.at(x, y)
    key = (st, int(lv[0] * 24), int(lv[1] * 24), int(lv[2] * 24))
    out = _LIT.get(key)
    if out is None:
        if len(_LIT) > 20000:
            _LIT.clear()
        q = (key[1] / 24, key[2] / 24, key[3] / 24)

        def f(c):
            rgb = c.rgb() if c is not None else None
            if rgb is None:
                return c
            hx = "#{:02x}{:02x}{:02x}".format(*rgb)
            return c if hx in EMISSIVE else Color.parse(light.apply(hx, q))
        out = _LIT[key] = Style(fg=f(st.fg), bg=f(st.bg), attrs=st.attrs, link=st.link)
    return out


# ================================================================= explore
#: The look of the realm's screens: Kindle's ember, whatever theme the rest of hearthglyph wears.
REALM_THEME = "ember"
#: How solid the talk boxes are over the map (the rest lets the map show faintly through).
GLASS = 0.78


class RealmScene(Scene):
    """A realm screen: it draws in :data:`REALM_THEME`, and so do dialogs opened over it."""
    theme = REALM_THEME


def _veil(s: Surface, amount: float = 0.5) -> None:
    """Darken everything drawn so far (the map behind a box), colours and all."""
    from ..term.post import Fade, apply
    apply(s, [Fade(amount, "#0a0604")])


class ExploreScene(RealmScene):
    animated = True

    def __init__(self, adv: Adventure | None = None, prefs=None, intro: str | None = None):
        self._intro = intro                      # shown once the scene is up (an adventure's opening)
        self.walker = Walker()                   # glides and walk frames for whoever steps
        self.quake = Shake()                     # events can shake the screen
        self._watching: dict[tuple[str, int], bool] = {}   # flag and foe events: what they last saw
        self._entered = False
        self.adv = adv or Adventure()
        self.prefs = prefs if prefs is not None else _prefs()
        self.log = LogView()
        self.visible: set | None = None
        self.trans: dict | None = None
        self.invuln = 0.0
        self.pending: Entity | None = None
        self.flash = 0.0
        self.clock = 0.0
        self.pixel = bool(self.prefs.get("pixel_map", True))   # v toggles the classic character map
        z = self.prefs.get("map_zoom", 0)
        self.zoom = z if z in mapart.ZOOMS else 0               # + and - step through; 0 fits the window
        self._last_n = 4
        self._bump_msg = ""
        self._recompute()
        self.say(f"[bold #ffb36b]{self.adv.area.name}[/]. Arrows/WASD to move, ? for help.")

    # ------------------------------------------------------------ helpers
    def say(self, text: str) -> None:
        self.log.add(translated(text))

    def light_for(self, area=None) -> AreaLight:
        """The light in an area (the one the party is in by default), kept between frames."""
        area = area or self.adv.area
        lights = self.__dict__.setdefault("_lights", {})
        al = lights.get(id(area))
        if al is None or al.area is not area:
            al = lights[id(area)] = AreaLight(area)
        return al

    def _relight(self) -> AreaLight:
        al = self.light_for()
        al.update(self.clock, self.adv.pos, self.adv.light)
        return al

    def _recompute(self) -> None:
        a = self.adv.area
        if a.dark:
            al = self._relight()
            self.visible = al.visible(self.adv.pos, self.adv.light)
            a.map.explore(self.visible)
        else:
            self.visible = None

    def _enter_area(self, key: str, pos: Vec, slide: Vec | None = None) -> None:
        old = self.adv.area
        self.adv.area_key = key
        self.adv.pos = pos
        if slide is not None:
            self.trans = dict(old=old, dir=slide, t=0.0)
        else:
            self.flash = 0.3
        self._recompute()
        a = self.adv.area
        self.say(f"[bold #ffb36b]{a.name}[/]" + (" — it is pitch dark." if a.dark and not
                                               self.adv.party.has_key("lantern") else ""))
        self.fire("enter")

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if self.trans or self.pending:
            return True
        if isinstance(ev, Key):
            d = KEY_DIRS.get(str(ev))
            if d is not None:
                self.try_move(d)
                return True
            if ev in ("i", "tab"):
                self.app.push(InventoryScene(self.adv))
            elif ev in ("p", "c"):
                self.app.push(PartyScene(self.adv))
            elif ev in ("?", "f1"):
                self.app.push(HelpScene())
            elif ev == "m":
                self.app.push(MapScene(self.adv))
            elif ev == "j":
                self.app.push(QuestLogScene(self.adv))
            elif ev == "v":
                self.pixel = not self.pixel
                _set_pref(self.app, self.prefs, "pixel_map", self.pixel)
                self.app.toast("Pixel map" if self.pixel else "Classic map", "info", 1.2)
            elif ev in ("+", "="):
                self.step_zoom(1)
            elif ev in ("-", "_"):
                self.step_zoom(-1)
            elif ev == "ctrl+p":
                open_palette(self.app, self.commands)
            elif ev in ("escape", "q", "ctrl+s"):
                if ev == "ctrl+s":
                    self.app.push(SaveLoadScene(self.adv, "save"))
                else:
                    self.app.push(PauseScene(self))
            else:
                return False
            return True
        if isinstance(ev, Mouse) and ev.action == "press" and getattr(self, "_map_surface", None):
            s = self._map_surface
            if s.hit(ev.x, ev.y):
                lx, ly = s.to_local(ev.x, ev.y)
                if self.pixel and getattr(self, "_pix", None):
                    cam, N = self._pix
                    target = Vec((lx + cam.x) // N, (ly * 2 + cam.y) // N)
                else:
                    target = Vec(lx + self._cam.x, ly + self._cam.y)
                path = self.adv.area.map.path(self.adv.pos, target, max_nodes=800)
                if path:
                    self.try_move(path[0] - self.adv.pos)
                return True
        return False

    def try_move(self, d: Vec) -> None:
        adv, a = self.adv, self.adv.area
        new = adv.pos + d
        m = a.map
        if not m.in_bounds(*new):
            if a.kind == "overworld" and a.screen is not None:
                nx, ny = a.screen + d
                nxt = adv.world.screen_at(nx, ny)
                if nxt is not None:
                    wrap = Vec(new.x % SW, new.y % SH)
                    self._enter_area(nxt.key, wrap, slide=d)
            return
        ent = a.entity_at(new, blocking_only=True)
        if ent is not None:
            self._interact(ent)
            return
        t = m[new]
        key = m.key(*new)
        if key == "door":
            m[new] = "door_open"
        elif t.has("locked"):
            if adv.party.use_key("small_key"):
                m[new] = "stairs_down" if key == "sealed" else "door_open"
                self.say("[#ffd24a]The key turns. The seal crumbles away.[/]")
                self.app.toast("Used a Small Key", "warn")
            else:
                self._bump(t.description or "It's locked.")
            return
        elif t.has("sign"):
            alert(self.app, "Sign", a.signs.get(new, "The words have worn away."))
            return
        elif not t.walkable:
            self._bump({"water": "The water is too deep to wade.", "lava": "Molten rock. Absolutely not.",
                        "tree": "", "pine": "", "wall": ""}.get(key, f"A {t.name} blocks the way."))
            return
        adv.pos = new
        adv.steps += 1
        self._bump_msg = ""
        t = m[new]
        if t.has("rest"):
            adv.party.rest()
            adv.respawn = (adv.area_key, new)
            self.say("[#ff8c42]You rest by the fire. The party is fully restored.[/]")
            self.app.toast("Party restored ♥", "good")
            self.autosave()
        link = adv.world.links.get((adv.area_key, new))
        if link and t.has("stairs"):
            self._enter_area(link[0], link[1])
            return
        self._recompute()
        self.fire("step", (new.x, new.y))
        self._check_contact()

    # ------------------------------------------------------------- events
    def fire(self, trigger: str, pos: "tuple[int, int] | None" = None) -> int:
        """Run the area's events waiting for ``trigger`` (at ``pos``); returns how many ran."""
        from .dialogue import flag_store
        from .events import matches
        a = self.adv.area
        ran = 0
        for i, ev in enumerate(getattr(a, "events", None) or []):
            when = ev.get("when") or {}
            if not matches(when, trigger, pos):
                continue
            ran += self._happen(a, i, ev, flag_store(self.adv.world.flags))
        return ran

    def _happen(self, a: Area, i: int, ev: dict, store: dict) -> int:
        from .dialogue import PartyContext
        from .events import Script, event_key
        done = event_key(a.key, i)
        if ev.get("once", True) and store.get(done):
            return 0
        script = Script({"nodes": {}}, PartyContext(self.adv))
        if not script.holds(ev.get("if")):
            return 0
        if ev.get("once", True):
            store[done] = True
        self._act(ev.get("do"), script)
        return 1

    def _watch(self) -> None:
        """Flag and foe events happen when what they wait for becomes true."""
        from .dialogue import flag_store
        a = self.adv.area
        store = flag_store(self.adv.world.flags)
        for i, ev in enumerate(getattr(a, "events", None) or []):
            when = ev.get("when") or {}
            if "flag" in when:
                now = bool(store.get(when["flag"]))
            elif "defeated" in when:
                now = bool(store.get(f"defeated:{when['defeated']}"))
            else:
                continue
            key = (a.key, i)
            if now and not self._watching.get(key, False):
                self._happen(a, i, ev, store)
            self._watching[key] = now

    def _act(self, actions, script) -> None:
        """Do an event's actions: changes at once, lines said one box at a time, and then
        whatever it opens (a shop, a night at the inn, a fight)."""
        a, adv = self.adv.area, self.adv
        pages: list[tuple[str, str]] = []
        for act in actions if isinstance(actions, list) else [actions] if actions else []:
            if not isinstance(act, dict):
                continue
            if "say" in act:
                lines = act["say"] if isinstance(act["say"], list) else [act["say"]]
                pages += [(act.get("who", ""), script.say(str(x))) for x in lines]
            if "tile" in act and "at" in act:
                p = Vec(*act["at"])
                if a.map.in_bounds(*p):
                    a.map[p] = act["tile"]
                    a._tile_lights = None                # walls changed: light and sight again
                    self.__dict__.get("_lights", {}).pop(id(a), None)
                    self._recompute()
            if "remove" in act:
                for e in [e for e in a.entities if e.name == act["remove"]]:
                    a.remove(e)
            if "teleport" in act:
                t = act["teleport"]
                if len(t) == 3 and t[0] in adv.world.areas:
                    self._enter_area(t[0], Vec(t[1], t[2]))
                    a = self.adv.area
                elif len(t) == 2:
                    adv.pos = Vec(*t)
                    self._recompute()
            if "shake" in act:
                self.quake.add(float(act["shake"]))
            rest = {k: v for k, v in act.items()
                    if k not in ("say", "who", "tile", "at", "remove", "teleport", "shake") or (k == "who" and "learn" in act)}
            if rest:
                script.run(rest)
        for m in script.messages:
            self.say(f"[#ffd27a]{m}[/]")
        script.messages.clear()
        opened = script.opened

        def then() -> None:
            if opened is None:
                return
            if opened[0] == "shop":
                key = opened[1] if isinstance(opened[1], str) else None
                if key in SHOPS:
                    self.app.push(ShopScene(adv, SHOPS[key]))
            elif opened[0] == "inn":
                keeper = Entity("The inn", "☺", "#ffd27a", adv.pos, "npc", data={"inn": opened[1]})
                self.stay_at_inn(keeper, opened[1])
            elif opened[0] == "fight":
                self.start_fight(opened[1], "Foes", opened[2])
        if pages and self.app is not None:
            self.app.push(SayScene(pages, self.adv.area, then))
        else:
            then()

    def _bump(self, msg: str) -> None:
        if msg and msg != self._bump_msg:
            self.say(f"[dim]{msg}[/]")
        self._bump_msg = msg

    def _interact(self, e: Entity) -> None:
        adv = self.adv
        if e.hostile:
            self._start_battle(e)
        elif e.kind == "chest":
            if e.data["open"]:
                self._bump("The chest is empty.")
                return
            e.data["open"] = True
            item = ITEMS[e.data["item"]]
            msg = adv.party.add(item.key, e.data.get("n", 1))
            self.say(f"[bold #ffd24a]You open the chest.[/] {msg}")
            self.app.toast(f"{item.glyph} {item.name}", "warn")
            self.fire("open", (e.pos.x, e.pos.y))
            if item.key == "lantern":
                self._recompute()
                alert(self.app, "Lantern", "You found Bram's old lantern!\n\nDark places will now be lit "
                                           "much farther around you.")
            elif item.key == "small_key":
                self.say("[dim]Small keys open locked doors and seals.[/]")
            elif item.key == "heart_vessel":
                self.say("[#ff6b8a]Your party feels hardier: +20 max HP each.[/]")
            for title in adv.quests.update(adv.party):
                self.say(f"[#ffd24a]◆ {title}: done! Go back and say so.[/]")
                self.app.toast(f"◆ {title}: done!", "good")
        elif e.kind == "prop":
            if e.data.get("text"):
                alert(self.app, e.name, e.data["text"])
            else:
                self._bump(f"{e.name}.")
        elif e.kind == "npc":
            if e.data.get("dialogue"):
                self.app.push(TalkScene(self, e))
                return
            if e.data.get("quest") or e.data.get("inn") is not None:
                self.app.push(DialogueScene(self, e))
                return
            if e.data.get("shop") in SHOPS:
                self.app.push(ShopScene(adv, SHOPS[e.data["shop"]], e))
                return
            lines = e.data["lines"]
            if e.name in adv.talked or not lines:
                alert(self.app, e.name, "...")
                return
            adv.talked.add(e.name)
            alert(self.app, e.name, "\n\n".join(lines))

    # ------------------------------------------------------------- battles
    def _check_contact(self) -> None:
        if self.invuln > 0:
            return
        for e in self.adv.area.entities:
            if e.hostile and e.pos == self.adv.pos and e.stun <= 0:
                self._start_battle(e)
                return

    def _start_battle(self, e: Entity) -> None:
        if self.pending:
            return
        self.pending = e
        self.flash = 0.45

    def start_fight(self, monsters: list[str], who: str = "", won: str | None = None) -> None:
        """A fight that doesn't come from bumping into a monster (a conversation that ends in
        one): ``monsters`` by bestiary key; when the party wins, flag ``won`` is set."""
        e = Entity(who or "Foes", "!", "#ff5a4a", self.adv.pos, "monster", tier=self.adv.area.tier,
                   data={"encounter": list(monsters), "won_flag": won, "talked_into": True})
        self.pending = e
        self._launch_battle()

    def _launch_battle(self) -> None:
        e = self.pending
        assert e is not None
        adv = self.adv
        scale = 1.0
        if e.data.get("encounter"):
            enemies = spawn_group(e.data["encounter"], e.data.get("scale", 1.0) * TIER_SCALE.get(e.tier, 1.0))
        else:
            enemies = roll_encounter("boss" if e.kind == "boss" else e.tier, adv.rng, scale)
        if e.data.get("battle_sprite") in art.SPRITES and enemies:
            enemies[0].sprite = e.data["battle_sprite"]          # a map's own monster leads in its own look
        adv.battles += 1
        mode, speed = battle_settings(self.prefs)
        self.app.push(BattleScene(adv, enemies, e, mode=mode, speed=speed))

    def on_resume(self) -> None:
        e = self.pending
        self.pending = None
        bs = getattr(self, "_last_battle", None)
        if e is None or bs is None:
            return
        outcome = bs.outcome
        self._last_battle = None
        if outcome == "victory":
            self.adv.area.remove(e)
            if e.data.get("won_flag"):
                from .dialogue import flag_store
                flag_store(self.adv.world.flags)[e.data["won_flag"]] = True
            slain = e.name if e.kind in ("elite", "boss") else None
            for msg in self.adv.quests.record_battle([c.key for c in bs.enemies], slain, self.adv.party):
                self.say(f"[#ffd24a]◆ {msg}[/]")
                self.app.toast(f"◆ {msg}", "good" if "done" in msg else "info")
            if e.kind in ("elite", "boss"):
                from .dialogue import flag_store
                flag_store(self.adv.world.flags)[f"defeated:{e.name}"] = True   # people can talk about it
            if e.kind == "elite":
                self.say(f"[bold #ffb36b]{e.name} is defeated![/]")
            if e.kind == "boss" or (e.kind == "elite" and self.adv.goal == e.name):
                self.adv.won = True
                self.app.push(VictoryScene(self.adv))
        elif outcome == "fled" and e.data.get("talked_into"):
            self.invuln = 2.0
            self.say("[dim]You back away.[/]")
        elif outcome == "fled":
            e.stun = 3.0
            self.invuln = 2.0
            self.say("[dim]You slip away.[/]")
        elif outcome == "defeat":
            self.app.push(GameOverScene(self.adv, self))

    def stay_at_inn(self, keeper: Entity, price: int | None = None) -> bool:
        """Pay ``keeper``'s inn price (or ``price``) for a night: the party is restored and wakes
        up here if it falls. False (and nothing paid) when the party can't afford it."""
        adv = self.adv
        price = int(keeper.data.get("inn") or 0) if price is None else int(price)
        if not adv.party.spend(price):
            short = price - adv.party.money
            self.say(f"[#ff5a4a]A room is {adv.party.currency.amount(price)}. "
                     f"You need {adv.party.currency.amount(short)} more.[/]")
            if getattr(self, "app", None):
                self.app.toast(f"Not enough {adv.party.currency.name}", "warn")
            return False
        adv.party.rest()
        adv.respawn = (adv.area_key, adv.pos)
        self.say(f"[#ff8c42]You spend the night at {keeper.name}'s. The party is fully restored.[/]")
        if getattr(self, "app", None):
            self.app.toast("Party restored ♥", "good")
        self.autosave()
        return True

    def respawn(self) -> None:
        adv = self.adv
        adv.party.rest()
        lost = adv.party.money // 2
        adv.party.money -= lost
        key, pos = adv.respawn or (adv.world.start_area, adv.world.start_pos)
        adv.area_key, adv.pos = key, pos
        self.invuln = 2.5
        self._recompute()
        self.say(f"[#ff8c42]You wake by the fire, aching. {adv.party.currency.amount(lost)} {'is' if lost == 1 else 'are'} gone.[/]")

    # --------------------------------------------------------------- time
    def commands(self) -> list[PaletteCommand]:
        """What ctrl+p offers while exploring."""
        app, adv = self.app, self.adv

        def toggle_map() -> None:
            self.pixel = not self.pixel
            _set_pref(app, self.prefs, "pixel_map", self.pixel)
        return [
            PaletteCommand("Save game", lambda: app.push(SaveLoadScene(adv, "save")), key="ctrl+s", group="Game"),
            PaletteCommand("Load game", lambda: app.push(SaveLoadScene(adv, "load", on_load=self._loaded)), group="Game"),
            PaletteCommand("Pause menu", lambda: app.push(PauseScene(self)), key="esc", group="Game"),
            PaletteCommand("Quests", lambda: app.push(QuestLogScene(adv)), key="j", group="View"),
            PaletteCommand("Items", lambda: app.push(InventoryScene(adv)), key="i", group="View"),
            PaletteCommand("Party", lambda: app.push(PartyScene(adv)), key="p", group="View"),
            PaletteCommand("World map", lambda: app.push(MapScene(adv)), key="m", group="View"),
            PaletteCommand("Classic map" if self.pixel else "Pixel map", toggle_map, key="v", group="View"),
            PaletteCommand("Zoom in", lambda: self.step_zoom(1), key="+", group="View",
                           hint="closer: more detail on the characters"),
            PaletteCommand("Zoom out", lambda: self.step_zoom(-1), key="-", group="View",
                           hint="farther: more of the world in view"),
            PaletteCommand("Help", lambda: app.push(HelpScene()), key="?", group="View"),
            PaletteCommand("Quit to title", self._quit, group="Game"),
        ]

    def _loaded(self, adv: Adventure) -> None:
        if self.app.stack and self.app.stack[-1] is self:
            self.app.replace(ExploreScene(adv, self.prefs), transition="fade", duration=0.4)

    def _quit(self) -> None:
        self.autosave()
        self.app.pop(self)

    def autosave(self, quiet: bool = False) -> bool:
        """Save to the autosave slot if that's switched on. Never raises: a failed save is a toast."""
        if not self.prefs.get("autosave", True) or self.adv.won:
            return False
        try:
            save_game(self.adv, AUTOSAVE)
        except HearthglyphException as e:
            if getattr(self, "app", None):
                self.app.toast(f"Autosave failed: {e.message}", "bad", 4)
            return False
        if not quiet and getattr(self, "app", None):
            self.app.toast("Saved ✓", "info", 1.2)
        return True

    def update(self, dt: float) -> None:
        self.walker.update(dt)
        self.quake.update(dt)
        if self._intro and self.app and self.app.scene is self:
            text, self._intro = self._intro, None
            alert(self.app, self.adv.title, text)
        if self.app and self.app.scene is self and not self.trans and not self.pending:
            if not self._entered:
                self._entered = True
                self.fire("enter")
            self._watch()
        self.clock += dt
        self.adv.play_time += dt
        if self.trans:
            self.trans["t"] += dt / 0.35
            if self.trans["t"] >= 1:
                self.trans = None
            return
        if self.flash > 0:
            self.flash -= dt
            if self.flash <= 0 and self.pending:
                self._launch_battle()
            return
        if self.pending:
            return
        self.invuln = max(0.0, self.invuln - dt)
        a, adv = self.adv.area, self.adv
        for e in list(a.entities):
            if not e.hostile or e.brain is None:
                continue
            if e.stun > 0:
                e.stun -= dt
                continue
            if a.dark and e.pos.manhattan(adv.pos) > 14:
                continue
            e.timer += dt
            if e.timer < e.brain.interval:
                continue
            e.timer = 0.0
            d = e.brain.step(e, a, adv.pos, adv.rng)
            if not d:
                continue
            new = e.pos + d
            if new == adv.pos:
                if self.invuln <= 0:
                    self._start_battle(e)
                    return
                continue
            if a.map.in_bounds(*new) and a.monster_can_enter(new):
                e.pos = new

    # --------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        side = SIDEBAR if W >= 70 else 0
        log_h = 4
        view = Rect(0, 0, W - side, H - log_h - 1)
        qx, qy = self.quake.offset()
        self._draw_map(s.sub(view.x + qx, view.y + qy, view.w, view.h))
        if side:
            self._draw_sidebar(s.sub(W - side, 0, side, H - 1))
        lr = Rect(0, H - log_h - 1, W - side, log_h)
        s.fill(" ", th.panel, lr)
        self.log.draw(s.sub(lr.inset(1, 0)))
        key_hints(s, H - 1, [("move", "arrows"), ("i", "items"), ("j", "quests"), ("p", "party"), ("m", "map"),
                             ("v", "view"), ("?", "help"), ("esc", "menu")], 1)
        if self.flash > 0 and self.pending:  # battle transition: shimmering bands
            k = int((0.45 - self.flash) / 0.45 * view.h)
            for y in range(0, view.h, 2):
                if (y // 2) % 2 == (k % 2):
                    s.recolor(Style.parse("reverse"), Rect(0, y, view.w, 1))
        elif self.flash > 0:
            s.recolor("dim", view)

    def _camera(self, a: Area, vw: int, vh: int, pos: Vec) -> Vec:
        m = a.map
        cx = (m.width - vw) // 2 if m.width <= vw else max(0, min(m.width - vw, pos.x - vw // 2))
        cy = (m.height - vh) // 2 if m.height <= vh else max(0, min(m.height - vh, pos.y - vh // 2))
        return Vec(cx, cy)

    ZOOM_NAMES = {4: "far", 6: "middle", 8: "close"}

    def _tile_size(self, s: Surface) -> int:
        """The chosen zoom; until one is chosen, 6-pixel tiles on very big windows and 4-pixel
        tiles otherwise (more of the world in view)."""
        if self.zoom in mapart.ZOOMS:
            return self.zoom
        return 6 if s.width >= 150 and s.height >= 40 else 4

    def step_zoom(self, d: int) -> None:
        """Zoom the pixel map in (``d`` = 1) or out (-1): far 4-pixel tiles, middle 6 and close 8,
        where the characters are drawn in more detail. The choice is remembered."""
        if not self.pixel:
            self.app.toast("Zoom works on the pixel map (v switches to it)", "info", 1.6)
            return
        zooms = mapart.ZOOMS
        now = self.zoom if self.zoom in zooms else self._last_n
        i = max(0, min(len(zooms) - 1, zooms.index(now) + d))
        if zooms[i] == now:
            self.app.toast("Closest zoom" if d > 0 else "Farthest zoom", "info", 1.0)
            return
        self.zoom = zooms[i]
        _set_pref(self.app, self.prefs, "map_zoom", self.zoom)
        self.app.toast(f"Zoom: {self.ZOOM_NAMES[self.zoom]}", "info", 1.0)

    def _pixel_cam(self, a: Area, N: int, w: int, h: int, pos: Vec, off: tuple[int, int] = (0, 0)) -> Vec:
        """The pixel at the canvas origin, keeping ``pos`` (drawn ``off`` pixels from its tile,
        mid-step) in the middle of the view."""
        mw, mh = a.map.width * N, a.map.height * N
        cx = (mw - w) // 2 if mw <= w else max(0, min(mw - w, pos.x * N + off[0] + N // 2 - w // 2))
        cy = (mh - h) // 2 if mh <= h else max(0, min(mh - h, pos.y * N + off[1] + N // 2 - h // 2))
        return Vec(cx, cy)

    def _walks(self, a: Area, N: int) -> tuple[dict[int, tuple[int, int, int]], tuple[int, int, int]]:
        """Who is mid-step: everyone's pixel offset and walk frame, and Kindle's."""
        w = self.walker
        w.track("player", self.adv.pos, a.key)
        walks: dict[int, tuple[int, int, int]] = {}
        w.forget({"player"} | {id(e) for e in a.entities})    # the gone are forgotten (ids get reused)
        for e in a.entities:
            if e.kind in ("chest", "item"):
                continue
            w.track(id(e), e.pos, a.key)
            if w.walking(id(e)):
                walks[id(e)] = w.state(id(e), N)
        return walks, w.state("player", N)

    def _draw_pixel_map(self, s: Surface) -> None:
        a = self.adv.area
        N = self._last_n = self._tile_size(s)
        c = PixelCanvas(s.width, s.height * 2, "#000000")
        if self.trans:
            old, d, t = self.trans["old"], self.trans["dir"], min(1.0, self.trans["t"])
            t = 1 - (1 - t) ** 3
            ow, oh = old.map.width * N, old.map.height * N
            shift = Vec(int(d.x * ow * t), int(d.y * oh * t))
            cam_old = self._pixel_cam(old, N, c.width, c.height, self.adv.pos - Vec(d.x * old.map.width,
                                                                                      d.y * old.map.height))
            cam_new = self._pixel_cam(a, N, c.width, c.height, self.adv.pos)
            mapart.render(c, old, cam_old + shift, N, self.clock)
            mapart.render(c, a, cam_new + shift - Vec(d.x * ow, d.y * oh), N, self.clock, None, self.adv.pos)
            self._pix = (cam_new, N)
        else:
            walks, mine = self._walks(a, N)
            cam = self._pixel_cam(a, N, c.width, c.height, self.adv.pos, mine[:2])
            blink = self.invuln > 0 and int(self.clock * 6) % 2 == 0
            mapart.render(c, a, cam, N, self.clock, self.visible, self.adv.pos, player_blink=blink,
                          walks=walks, player_walk=mine)
            self._relight().shade(c, N, cam, self.visible)
            self._pix = (cam, N)
        c.draw(s, bg="#000000")

    def _draw_map(self, s: Surface) -> None:
        a = self.adv.area
        if self.pixel:
            self._map_surface = s
            self._cam = self._camera(a, s.width, s.height, self.adv.pos)
            self._draw_pixel_map(s)
            return
        blink = int(self.clock * 6) % 2 == 0
        self._map_surface = s
        if self.trans:
            old, d, t = self.trans["old"], self.trans["dir"], min(1.0, self.trans["t"])
            t = 1 - (1 - t) ** 3  # ease out
            ow, oh = old.map.width, old.map.height
            shift = Vec(int(d.x * ow * t), int(d.y * oh * t))
            cam_old = self._camera(old, s.width, s.height, self.adv.pos)
            cam_new = self._camera(a, s.width, s.height, self.adv.pos)
            draw_area(s, old, cam_old + shift, None, None, clock=self.clock)
            draw_area(s, a, cam_new + shift - Vec(d.x * ow, d.y * oh), None, None, clock=self.clock)
            self._cam = cam_new
            return
        self._cam = self._camera(a, s.width, s.height, self.adv.pos)
        show_player = self.invuln <= 0 or blink
        draw_area(s, a, self._cam, self.visible, self.adv.pos if show_player else None, blink, self.clock,
                  light=self._relight().map)

    def _draw_sidebar(self, s: Surface) -> None:
        th = theme()
        adv = self.adv
        inner = panel(s, None, adv.area.name, focus=True)
        y = 0
        for m in adv.party.members:
            job = JOBS[m.job]
            alive = m.alive
            name_st = th.text if alive else th.bad
            inner.markup(0, y, f"[#ffb36b]{job.glyph}[/] ", th.text)
            inner.text(2, y, f"{m.name}", name_st + Style.parse("bold"))
            inner.text(inner.width - 5, y, f"Lv{m.level:>2}", th.muted)
            y += 1
            hp_col = "#7ccf6b" if m.hp > m.max_hp * 0.5 else ("#e8c14c" if m.hp > m.max_hp * 0.2 else "#ff5a4a")
            gauge(inner, 0, y, inner.width, m.hp, m.max_hp, fill=hp_col, label=f"HP {m.hp}/{m.max_hp}")
            y += 1
            st = " ".join(STATUSES[k][0][:3] for k in m.statuses if k != "defend")
            inner.markup(0, y, f"[#6fb8ff]MP {m.mp}/{m.max_mp}[/] [dim]{st}[/]")
            y += 2
        inner.markup(0, y, adv.party.currency.markup(adv.party.money))
        y += 1
        keys = adv.party.key_items
        line = "  ".join(f"{ITEMS[k].glyph} {ITEMS[k].name}" + (f"×{n}" if n > 1 else "")
                         for k, n in keys.items() if n > 0 and k != "heart_vessel")
        for chunk in _wrap_words(line, inner.width):
            inner.markup(0, y, f"[#ffd27a]{chunk}[/]")
            y += 1
        y += 1
        potions = adv.party.inventory.get("potion", 0)
        inner.markup(0, y, f"[dim]Potions[/] {potions}   [dim]Battles[/] {adv.battles}")
        y += 2
        active = adv.quests.active()
        ready = [k for k in active if adv.quests.status(k) == "ready"]
        if active:
            inner.markup(0, y, f"[#ffd24a]◆[/] {len(active)} quest{'s' if len(active) > 1 else ''}"
                               + (f" [#7ccf6b]({len(ready)} ready)[/]" if ready else "") + " [dim]· j[/]")
        else:
            inner.markup(0, y, "[dim]◆ no quests yet[/]")


def _wrap_words(text: str, width: int) -> list[str]:
    from ..term.width import wrap
    return wrap(text, width) if text else []


# =================================================================== battle
class BattleScene(RealmScene):
    """A fight. Every attack, ability and item plays its effect (:mod:`.battlefx`): blades slash,
    fireballs fly and burst, lightning strikes, healing rises. Hits land with the effects of
    :mod:`hearthglyph.term.motion` when the effect arrives: numbers pop up, the one hit flashes and
    is knocked back on a spring, the attacker lunges, heavy blows shake the screen and stop time
    for a moment. Elites and bosses make an entrance. All of it calms down with reduced motion."""
    animated = True

    def __init__(self, adv: Adventure, enemies: list[Combatant], source: Entity | None = None,
                 mode: str = "wait", speed: float = 1.0):
        self.adv = adv
        self.source = source
        self.battle = Battle(adv.party, enemies, adv.rng, mode=mode, rules=adv.rules, speed=speed)
        self.log = LogView(200)
        self.popups = Popups(duration=1.0, rise=2)
        self.flash = Flash()
        self.shake = Shake(max_x=2, max_y=1, decay=1.8)
        self.hitstop = HitStop()
        self.springs: dict[int, Spring] = {}               # each fighter's sideways nudge, in cells
        self.auto = False
        self.hero: Combatant | None = None
        self.stage = "wait"   # wait | command | skill | item | target | result
        self.menu = Menu(on_select=self._on_command, marker="▸ ")
        self.sub = Menu(on_select=self._on_sub, marker="▸ ")
        self.targets: list[list[Combatant]] = []
        self.target_i = 0
        self.pending: Command | None = None
        self.end_t = 0.0
        self.clock = 0.0
        self.bfx = BattleFX(seed=adv.rng.randrange(1 << 30))
        self._later: list[tuple[float, Callable[[], None]]] = []   # hits waiting for their effect to land
        self._dying: set[int] = set()                  # fallen foes still shown until the blow lands
        boss = any(e.boss for e in enemies)
        names = ", ".join(e.name for e in enemies)
        self._entrance: tuple[Combatant, str, str, bool] | None = None
        if boss:
            opening = "Ashmaw, the Cinder Dragon, rises from the magma!"
            lead = next(e for e in enemies if e.boss)
            self._entrance = (lead, lead.name.upper(), "The Cinder Dragon", True)
        elif source is not None and source.kind == "elite":
            opening = f"{source.name} attacks with {len(enemies) - 1} more!" if len(enemies) > 1 else f"{source.name} attacks!"
            if enemies:
                kind = re.sub(r" [A-Z]$", "", enemies[0].name)          # "Slag Golem A" is a Slag Golem
                sub = kind if kind.lower() != source.name.lower() else ""
                self._entrance = (enemies[0], source.name.upper(), sub, False)
        else:
            opening = names + " attack!"
        self.say(f"[bold #ff8c42]{opening}[/]")

    def say(self, text: str) -> None:
        self.log.add(translated(text))

    # ----------------------------------------------------------- commands
    def _open_command(self, hero: Combatant) -> None:
        self.hero = hero
        self.stage = "command"
        b = self.battle
        items = [MenuItem("Attack", "attack", hotkey="a"),
                 MenuItem("Skills", "skill", enabled=bool(hero.known_abilities()), hotkey="s"),
                 MenuItem("Items", "item", enabled=bool(b.usable_items()), hotkey="i"),
                 MenuItem("Defend", "defend", hotkey="d"),
                 MenuItem("Row", "row", hint="to the " + ("back" if hero.row == "front" else "front"), hotkey="r"),
                 MenuItem("Flee", "flee", enabled=b.can_flee, hotkey="f")]
        combo = b.combo_for(hero)
        limit = b.limit_for(hero)
        if combo is not None:
            items.insert(0, MenuItem(f"Combo: {combo[0].name}", "combo", hotkey="c"))
        if limit is not None:
            items.insert(0, MenuItem(f"Limit: {limit.name}", "limit", hotkey="l"))
        self.menu.set_items(items)
        self.battle.paused = False

    def _on_command(self, item: MenuItem) -> None:
        hero = self.hero
        if hero is None:
            return
        v = item.value
        if v == "attack":
            self._choose_target(Command("attack", hero), "enemy")
        elif v == "skill":
            b = self.battle
            self.sub.set_items([MenuItem(f"{a.name}", a.key, enabled=b.can_use(hero, a),
                                         hint=f"{a.mp} MP" if a.mp else "") for a in hero.known_abilities()])
            self.stage = "skill"
            self.battle.paused = True
        elif v == "item":
            self.sub.set_items([MenuItem(it.name, it.key, hint=f"×{n}") for it, n in self.battle.usable_items()])
            self.stage = "item"
            self.battle.paused = True
        elif v == "defend":
            self._run(Command("defend", hero))
        elif v == "row":
            self._run(Command("row", hero))
        elif v == "limit":
            ab = self.battle.limit_for(hero)
            if ab is not None:
                self._choose_target(Command("limit", hero, ability=ab.key), ab.target)
        elif v == "combo":
            got = self.battle.combo_for(hero)
            if got is not None:
                self._choose_target(Command("combo", hero, ability=got[0].key), got[0].target)
        elif v == "flee":
            self._run(Command("flee", hero))

    def _on_sub(self, item: MenuItem) -> None:
        hero = self.hero
        if self.stage == "skill":
            ab = ABILITIES[item.value]
            self._choose_target(Command("ability", hero, ability=ab.key), ab.target)
        elif self.stage == "item":
            it = ITEMS[item.value]
            self._choose_target(Command("item", hero, item=it.key), it.target)

    def _choose_target(self, cmd: Command, target_type: str) -> None:
        opts = self.battle.target_options(cmd.actor, target_type)
        if not opts:
            self.say("[dim]No valid target.[/]")
            return
        self.pending = cmd
        self.targets = opts
        # default: weakest foe / most hurt ally
        if target_type == "enemy":
            self.target_i = min(range(len(opts)), key=lambda i: opts[i][0].hp)
        elif target_type == "ally":
            self.target_i = min(range(len(opts)), key=lambda i: opts[i][0].hp / opts[i][0].max_hp)
        else:
            self.target_i = 0
        self._prev_stage = self.stage
        self.stage = "target"
        self.battle.paused = True

    def _run(self, cmd: Command) -> None:
        self.stage = "wait"
        self.pending = None
        self.hero = None
        self.battle.paused = False
        self._events(self.battle.execute(cmd))

    # --------------------------------------------------------------- events
    def _events(self, events: list[BattleEvent]) -> None:
        """Log each event at once; play each action's effect and show its hits as they land."""
        i = 0
        while i < len(events):
            e = events[i]
            j = i + 1
            if e.cause:                                  # one action's events, played together
                while j < len(events) and events[j].cause == e.cause and events[j].actor is e.actor:
                    j += 1
            group = events[i:j]
            targets: list[Combatant] = []
            for g in group:
                if g.target is not None and g.kind not in ("info", "limit") and g.target not in targets:
                    targets.append(g.target)
            if e.cause == "defend":
                targets = []
            delays = self.bfx.play(e.cause, e.actor, targets) if e.cause else {}
            for g in group:
                self._show(g, delays.get(id(g.target), 0.0) if g.target is not None else 0.0)
            i = j

    def _show(self, e: BattleEvent, delay: float) -> None:
        color = {"damage": "#ff6b5a", "heal": "#7ccf6b", "miss": "#8a8178", "status": "#b98cff",
                 "cure": "#7ccf6b", "ko": "#ff5a4a", "revive": "#ffd27a", "steal": "#ffd24a", "phase": "#ff8c42",
                 "limit": "#ffd27a",
                 "victory": "#ffd24a", "defeat": "#ff5a4a", "fled": "#6fb8ff", "mp": "#6fb8ff"}.get(e.kind, "#e8e0d4")
        if e.element != "none" and e.kind == "damage":
            color = ELEMENT_COLOR.get(e.element, color)
        self.say(f"[{color}]{e.text}[/]")
        if e.kind in ("victory", "defeat"):
            _play(e.kind)
        elif e.kind == "fled":
            _play("jump")
        if e.kind == "ko" and e.target is not None and not e.target.is_hero and delay > 0:
            self._dying.add(id(e.target))
        def land(e: BattleEvent = e, color: str = color) -> None:
            self._land(e, color)
        if delay > 0:
            self._later.append((delay, land))
        else:
            land()

    def _land(self, e: BattleEvent, color: str) -> None:
        """An event's blow arrives: its number, flash, knockback, shake, sound."""
        _play_event(e)
        if e.target is not None and e.kind in ("damage", "heal", "miss", "revive", "mp"):
            txt = {"damage": f"-{e.amount}", "heal": f"+{e.amount}", "miss": "miss", "revive": "UP!",
                   "mp": f"+{e.amount} MP"}[e.kind]
            crit, weak = "Critical!" in e.text, "super effective" in e.text
            heavy = e.kind == "damage" and (crit or e.amount >= e.target.max_hp * 0.25)
            if crit or weak:
                txt += " CRIT!" if crit else " WEAK!"
            self.popups.add(e.target, txt, f"bold {color}", big=heavy)
            if e.kind == "damage":
                self._impact(e, heavy)
        elif e.kind == "limit" and e.target is not None:
            self.bfx.phase(e.target)                       # the gauge breaks: light pours off them
            self.popups.add(e.target, "LIMIT!", "bold #ffd27a", big=True)
            self.shake.add(0.3)
        elif e.kind == "phase" and e.target is not None:
            self.bfx.phase(e.target)
            self.popups.add(e.target, "!", "bold #ff8c42", big=True)
            self.shake.add(0.45)
            self.hitstop.freeze(0.15)
        elif e.kind == "ko" and e.target is not None:
            self._dying.discard(id(e.target))
            self.bfx.knocked_out(e.target)
            self.hitstop.freeze(0.12)
            self.shake.add(0.35)

    def spring(self, c: Combatant) -> Spring:
        """The spring that nudges ``c`` sideways (knockback, a lunge)."""
        sp = self.springs.get(id(c))
        if sp is None:
            sp = self.springs[id(c)] = Spring(0.0, preset="snappy")
        return sp

    def _impact(self, e: BattleEvent, heavy: bool) -> None:
        target = e.target
        is_hero = target in self.battle.heroes
        self.flash.hit(target, "#ffffff", 0.25, alt=ELEMENT_COLOR.get(e.element, "#ff5a4a"))
        away = 1 if is_hero else -1                             # heroes stand on the right
        self.spring(target).kick(away * (90 if heavy else 60))  # knocked back, away from the attacker
        if e.actor is not None and e.actor is not target and e.element == "none":
            self.spring(e.actor).kick(away * 70)                  # the attacker lunges the same way, in
        if is_hero:
            self.shake.add(0.25 + 0.6 * min(1.0, e.amount / max(1, target.max_hp)))
        elif heavy:
            self.shake.add(0.3)
        if heavy:
            self.hitstop.freeze(0.08)

    def update(self, dt: float) -> None:
        self.popups.update(dt)
        self.flash.update(dt)
        self.shake.update(dt)
        for sp in self.springs.values():
            sp.update(dt)
        dt = self.hitstop.scale(dt)                 # a heavy blow stops the fight for a moment
        self.clock += dt
        self.bfx.update(dt)
        tr = self.bfx.take_trauma()
        if tr:
            self.shake.add(tr * 0.6)
        if self._later:
            due = [fn for t, fn in self._later if t <= dt]
            self._later = [(t - dt, fn) for t, fn in self._later if t > dt]
            for fn in due:
                fn()
        if self._entrance is not None and self.bfx.width:
            c, title, sub, boss = self._entrance
            self._entrance = None
            if self.bfx.make_entrance(c, title, sub, boss) is not None:
                self.battle.paused = True
        if self.bfx.entrance is not None:            # nobody moves while a foe makes its entrance
            return
        if self.battle.paused and self.stage == "wait":
            self.battle.paused = False
        b = self.battle
        if b.over:
            if self.stage != "result":
                self.stage = "result"
                self.end_t = 0.0
                self._result_lines = self._result_text()
            self.end_t += dt
            return
        self._events(b.tick(dt))
        if b.over:
            return
        if self.stage == "wait":
            hero = b.next_ready()
            if hero:
                if self.auto:
                    self._run(auto_command(b, hero))
                else:
                    self._open_command(hero)
        elif self.hero is not None and not self.hero.alive:
            self.stage = "wait"
            self.hero = None

    def _result_text(self) -> list[str]:
        b = self.battle
        if b.outcome == "victory" and b.rewards:
            r = b.rewards
            lines = ["[bold #ffd24a]Victory![/]", "", f"EXP  {r.exp}", f"{b.party.currency.title} {r.money}"]
            lines += [f"[#ffd27a]{m}[/]" for m in r.messages]
            return lines
        if b.outcome == "fled":
            return ["[#6fb8ff]Escaped![/]"]
        return ["[bold #ff5a4a]The party has fallen…[/]"]

    # --------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        b = self.battle
        if self.bfx.entrance is not None:
            if isinstance(ev, Key) and ev in ("enter", "space", "escape"):
                ent = self.bfx.entrance
                ent.t = max(ent.t, ent.duration - 0.3)          # on with the fight
            return True
        if self.stage == "result":
            if isinstance(ev, Key) and ev in ("enter", "space", "escape") and self.end_t > 0.4:
                self._finish()
            return True
        if isinstance(ev, Key) and ev == "tab":
            self.auto = not self.auto
            self.app.toast(f"Auto-battle {'on' if self.auto else 'off'}", "info", 1.2)
            if self.auto and self.stage in ("command", "skill", "item", "target") and self.hero:
                self._run(auto_command(b, self.hero))
            return True
        if isinstance(ev, Key) and ev == "?":
            self.app.push(HelpScene("battle"))
            return True
        if self.stage == "command":
            if isinstance(ev, Key) and ev in ("left", "right") and self.hero:
                b.skip(self.hero)
                nxt = b.next_ready()
                if nxt and nxt is not self.hero:
                    self._open_command(nxt)
                return True
            return self.menu.handle(ev)
        if self.stage in ("skill", "item"):
            if isinstance(ev, Key) and ev in ("escape", "backspace"):
                self.stage = "command"
                b.paused = False
                return True
            return self.sub.handle(ev)
        if self.stage == "target":
            if isinstance(ev, Key):
                if ev in ("escape", "backspace"):
                    self.stage = getattr(self, "_prev_stage", "command")
                    b.paused = self.stage != "command"
                    return True
                if ev in ("left", "up", "a", "w", "k", "h"):
                    self.target_i = (self.target_i - 1) % len(self.targets)
                elif ev in ("right", "down", "d", "s", "j", "l"):
                    self.target_i = (self.target_i + 1) % len(self.targets)
                elif ev in ("enter", "space") and self.pending:
                    self.pending.targets = self.targets[self.target_i]
                    self._run(self.pending)
                return True
            if isinstance(ev, Mouse) and ev.action == "press":
                for i, opt in enumerate(self.targets):
                    r = self._hit.get(id(opt[0]))
                    if r and r.contains(ev.x, ev.y):
                        if i == self.target_i and self.pending:
                            self.pending.targets = opt
                            self._run(self.pending)
                        else:
                            self.target_i = i
                        return True
        return False

    def _finish(self) -> None:
        explore = next((s for s in reversed(self.app.stack) if isinstance(s, ExploreScene)), None)
        if explore is not None:
            explore._last_battle = self.battle
            for line in self.log.lines:
                pass
            b = self.battle
            if b.outcome == "victory" and b.rewards:
                explore.say(f"[#ffd24a]Victory![/] +{b.rewards.exp} EXP, +{b.party.currency.amount(b.rewards.money)}.")
                for m in b.rewards.messages:
                    explore.say(f"[#ffd27a]{m}[/]")
        self.app.pop(self)

    # ---------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        self._hit: dict[int, Rect] = {}
        boss = any(e.boss for e in self.battle.enemies)
        self._bg = "#1a0f0c" if boss else "#12100e"
        s.fill(" ", Style.parse(f"on {self._bg}"), Rect(0, 0, W, H))
        bottom_h = 8
        field_r = Rect(0, 2, W, H - bottom_h - 3)
        # top log (last 2 lines)
        lines = list(self.log.lines)[-2:]
        for i, line in enumerate(lines):
            s.markup(2, i, line, th.text if i == len(lines) - 1 else th.muted)
        self._draw_enemies(s.sub(field_r))
        # bottom panels
        br = Rect(0, H - bottom_h - 1, W, bottom_h)
        left, right = br.split_cols(24, None)
        self._draw_commands(s, left)
        self._draw_party(s, right)
        hints = [("tab", "auto " + ("ON" if self.auto else "off")), ("?", "help")]
        if self.stage == "target":
            hints = [("←→", "target"), ("enter", "confirm"), ("esc", "back")] + hints
        elif self.stage == "command":
            hints = [("↑↓", "choose"), ("←→", "next hero")] + hints
        key_hints(s, H - 1, hints, 1)
        if self.stage == "result":
            self._draw_result(s)

    def _sprite_style(self, c: Combatant) -> Style:
        st = Style.parse(f"bold {c.color}")
        if self.flash.active(c):
            st = Style.parse("bold #ffffff on #a02000")
        return st

    def _palette(self, c: Combatant, large: bool = False) -> dict[str, str]:
        if self.flash.active(c):
            if reduce_motion():                         # a soft glow rather than a strobe
                return {k: self.flash.tint(c, v) for k, v in art.palette(c.sprite, large).items()}
            return art.flat(c.sprite, self.flash.color(c) or "#ffffff", large)
        if not c.alive:
            return art.flat(c.sprite, "#3a3430", large)
        return art.palette(c.sprite, large)

    def _nudge(self, c: Combatant) -> int:
        sp = self.springs.get(id(c))
        return round(sp.value) if sp is not None else 0

    def _popups(self, s: Surface, c: Combatant, x: int, w: int, y: int) -> None:
        for p, up in self.popups.for_key(c):
            text = p.text
            s.text(x + (w - mlen(text)) // 2, y + p.dy - up, text, self.popups.style(p))

    def _draw_enemies(self, s: Surface) -> None:
        """Monsters on the left (pixel art when it fits), the party's sprites on the right, all
        painted on one pixel canvas with the battle's effects over them."""
        th = theme()
        enemies = self.battle.enemies
        heroes = self.battle.heroes
        hero_w = sum(art.size(h.sprite)[0] + 4 for h in heroes if h.sprite) + 2      # +2 for the outline
        hero_w += 3 if any(h.row == "back" for h in heroes) else 0
        pix = all(e.sprite in art.SPRITES for e in enemies)

        def widths(pixels: bool, large: bool = False) -> list[int]:
            return [max(art.size(e.sprite, large)[0] if pixels else max((len(l) for l in e.art), default=3),
                        mlen(e.name)) for e in enemies]

        # the large art when every enemy has it, it's tall enough to fit, and the row is wide enough
        large = pix and all(e.sprite in art.LARGE for e in enemies) and \
            max(art.size(e.sprite, True)[1] for e in enemies) + 3 <= s.height and \
            sum(widths(True, True)) + 4 * (len(enemies) - 1) + hero_w <= s.width
        ws = widths(pix, large)
        show_heroes = s.width - hero_w >= sum(ws) + 4 * (len(enemies) - 1) + 4 and s.width >= 70
        room = s.width - (hero_w if show_heroes else 0)
        if pix and sum(ws) + 4 * (len(enemies) - 1) > room:
            pix, ws = False, widths(False)
        total = sum(ws) + 4 * (len(enemies) - 1)
        x = max(0, (room - total) // 2)
        sx, sy = self.shake.offset()
        if sx or sy:                                    # the whole stage shakes
            s = s.sub(sx, sy, s.width, s.height)
        bg = getattr(self, "_bg", None)
        canvas = PixelCanvas(max(0, s.width), max(0, s.height) * 2, bg)
        bfx = self.bfx
        targeted = set(id(c) for c in self.targets[self.target_i]) if self.stage == "target" else set()
        labels: list[Callable[[], None]] = []           # text drawn once the canvas is down
        for i, (e, w) in enumerate(zip(enemies, ws)):
            if pix:
                sw, h = art.size(e.sprite, large)
            else:
                sw, h = w, len(e.art)
            y = max(1, s.height - h - 3)
            nx = max(0, x + self._nudge(e) - (3 if e.row == "back" else 0))      # the back row stands back
            bfx.place(e, nx + (w - sw) // 2, y * 2, sw, h * 2)
            if e.alive or id(e) in self._dying:
                if pix:
                    bob = 1 if int(self.clock * 2 + i) % 2 else 0
                    canvas.blit(nx + (w - sw) // 2, y * 2 + bob, art.frame(e.sprite, self.clock + i * 0.3, large=large),
                                self._palette(e, large))
                else:
                    def text_art(e=e, nx=nx, w=w, y=y) -> None:
                        st = self._sprite_style(e)
                        for j, line in enumerate(e.art):
                            s.text(nx + (w - len(line)) // 2, y + j, line, st)
                    labels.append(text_art)

                def label(e=e, x=x, w=w, y=y, h=h, nx=nx) -> None:
                    name_st = th.accent if id(e) in targeted else th.text
                    s.text(x + (w - mlen(e.name)) // 2, y + h, e.name, name_st)
                    gauge(s, x + max(0, (w - 10) // 2), y + h + 1, min(10, w), e.hp, e.max_hp, fill="#c0392b")
                    if id(e) in targeted and int(self.clock * 4) % 2 == 0:
                        s.text(x + w // 2, y - 1, "▼", th.accent)
                    ax, ay = s.to_abs(x, y)
                    self._hit[id(e)] = Rect(ax, ay, w, h + 2)
                    self._popups(s, e, nx, w, y - 1)
                labels.append(label)
            x += w + 4
        if show_heroes:
            hx = s.width - hero_w + 1
            for h in heroes:
                if not h.sprite:
                    continue
                sw, sh = art.size(h.sprite)
                sw += 2                                            # the outline adds a pixel each side
                step = -2 if h is self.hero else 0                 # the hero choosing an action hops up a row
                y = max(1, s.height - sh - 2)
                rows = art.frame(h.sprite, self.clock) if h.alive else art.SPRITES[h.sprite][0]
                rows = art.outline(rows, art.GLOW.get(h.sprite, "") if h.alive else "")
                nx = hx + self._nudge(h) + (3 if h.row == "back" else 0)
                py = y * 2 - 2 + step + (0 if h.alive else 2)
                canvas.blit(nx, py, rows, dict(self._palette(h), **art.OUTLINE_PALETTE))
                bfx.place(h, nx, py, sw, len(rows))

                def hero_label(h=h, hx=hx, sw=sw, sh=sh, y=y, nx=nx) -> None:
                    label_st = th.accent if h is self.hero else (th.text if h.alive else th.bad)
                    s.text(hx + (sw - mlen(h.name)) // 2, y + sh, h.name, label_st)
                    self._popups(s, h, nx, sw, y - 1)
                labels.append(hero_label)
                hx += sw + 2
        bfx.draw(canvas)
        canvas.draw(s, bg=bg)
        ent = bfx.entrance
        if ent is not None and ent.title_shown() > 0:
            labels = []                                 # just the card while a foe makes its entrance
            self._title_card(s, ent.title, ent.subtitle, ent.title_shown())
        for draw in labels:
            draw()

    def _title_card(self, s: Surface, title: str, subtitle: str, shown: float) -> None:
        """An entrance's name, centred near the top, fading in."""
        dim = "" if shown >= 0.6 else " dim"
        y = max(0, s.height // 5)
        s.text((s.width - mlen(title)) // 2, y, title, Style.parse(f"bold{dim} #ffd890"))
        if subtitle:
            s.text((s.width - mlen(subtitle)) // 2, y + 1, subtitle, Style.parse(f"italic{dim} #c8b8a0"))

    def _draw_commands(self, s: Surface, r: Rect) -> None:
        th = theme()
        if self.stage in ("command", "target") and self.hero or self.stage in ("skill", "item"):
            title = self.hero.name if self.hero else "Command"
            inner = panel(s, r, title, focus=True)
            if self.stage in ("skill", "item"):
                self.sub.draw(inner)
                cur = self.sub.current
                if cur:
                    if self.stage == "skill":
                        ab = ABILITIES[cur.value]
                        what = describe_ability(ab, self.hero.attack_type(ab) if self.hero else "")
                        desc = f"{what} — {ab.description}" if ab.description else what
                    else:
                        desc = ITEMS[cur.value].description
                    s.text(r.x + 1, r.y - 1, desc[: s.width - 2], th.muted)
            elif self.stage == "target":
                opt = self.targets[self.target_i]
                label = "All" if len(opt) > 1 else opt[0].name
                inner.markup(0, 0, f"[dim]Target:[/] [bold]{label}[/]")
                inner.text(0, 2, "←→ choose", th.muted)
                inner.text(0, 3, "enter confirm", th.muted)
            else:
                self.menu.draw(inner)
        else:
            b = self.battle
            inner = panel(s, r, f"Round {max(1, b.round)}" if b.mode == "turn" else "Active Time")
            msg = "Auto-battle" if self.auto else ("Waiting…" if b.mode == "wait" else "")
            inner.text(0, 0, msg, th.muted)

    def _draw_party(self, s: Surface, r: Rect) -> None:
        th = theme()
        b = self.battle
        inner = panel(s, r, f"Party · Round {max(1, b.round)}" if b.mode == "turn" else "Party")
        targeted = set(id(c) for c in self.targets[self.target_i]) if self.stage == "target" else set()
        w = inner.width
        for i, m in enumerate(self.battle.heroes):
            y = i * 2
            active = m is self.hero
            mark = "▶" if active else ("▸" if id(m) in targeted and int(self.clock * 4) % 2 == 0 else " ")
            name_st = (th.accent if active else th.text) if m.alive else th.bad
            if self.flash.active(m):
                name_st = Style.parse("bold #ffffff on #a02000")
            inner.text(0, y, f"{mark}{m.name:<8}", name_st)
            hp_w = max(8, (w - 30) // 2)
            hp_col = "#7ccf6b" if m.hp > m.max_hp * 0.5 else ("#e8c14c" if m.hp > m.max_hp * 0.2 else "#ff5a4a")
            gauge(inner, 10, y, hp_w, m.hp, m.max_hp, fill=hp_col, label=f"{m.hp}/{m.max_hp}")
            inner.markup(11 + hp_w, y, f"[#6fb8ff]{m.mp:>3}[/][dim]MP[/]")
            atb_x = 11 + hp_w + 7
            full = m.atb >= 100
            gauge(inner, atb_x, y, max(6, w - atb_x - 1), m.atb, 100,
                  fill="#ffcf5a" if not full or int(self.clock * 4) % 2 else "#fff2b0")
            sts = " ".join(STATUSES[k][0][:4] for k in m.statuses if k != "defend")
            if "defend" in m.statuses:
                sts = "Guard " + sts
            if m.row == "back":
                sts = "Back " + sts
            if sts:
                inner.markup(1, y + 1, f"[dim]{sts.strip()}[/]")
            if m.alive and m.charge > 0:                  # the limit gauge, under the time gauge
                ready = m.charge >= 100
                gauge(inner, atb_x, y + 1, max(6, w - atb_x - 1), m.charge, 100,
                      fill="#ff7a3a" if not ready or int(self.clock * 4) % 2 else "#ffd27a",
                      label="LIMIT" if ready else "")
            ax, ay = inner.to_abs(0, y)
            self._hit[id(m)] = Rect(ax, ay, w, 1)
            for p, up in self.popups.for_key(m)[-1:]:
                inner.text(w - mlen(p.text) - 1, y + 1, p.text, self.popups.style(p))

    def _draw_result(self, s: Surface) -> None:
        lines = getattr(self, "_result_lines", [])
        w = max(30, max((mlen(l) for l in lines), default=10) + 6)
        r = Rect(0, 0, s.width, s.height).centered(w, len(lines) + 4)
        inner = panel(s, r, "Battle over", focus=True, footer="enter")
        for i, line in enumerate(lines):
            inner.markup(2, i + 1, line)


# ================================================================ inventory
class InventoryScene(RealmScene):
    def __init__(self, adv: Adventure):
        self.adv = adv
        self.menu = Menu(on_select=self._pick)
        self.who = Menu(on_select=self._apply)
        self.item = None
        self._load()

    def _load(self) -> None:
        inv = self.adv.party.inventory
        items = [MenuItem(ITEMS[k].name, k, hint=f"×{n}") for k, n in sorted(inv.items()) if n > 0
                 and ITEMS[k].kind == "consumable" and ITEMS[k].target in ("ally", "allies", "ally_dead")]
        gear = [MenuItem(ITEMS[k].name, k, hint="wear" + (f" ×{n}" if n > 1 else "")) for k, n in
                sorted(inv.items(), key=lambda kv: ITEMS[kv[0]].name) if n > 0 and ITEMS[k].is_gear]
        self.menu.set_items(items + gear or [MenuItem("(nothing usable)", None, enabled=False)], keep=True)

    def _pick(self, it: MenuItem) -> None:
        self.item = ITEMS[it.value]
        if self.item.is_gear:
            self.who.set_items(_wearers(self.adv.party, self.item.key))
            return
        if self.item.target == "allies":
            self._use(self.adv.party.members)
            return
        need_dead = self.item.target == "ally_dead"
        self.who.set_items([MenuItem(f"{m.name}  {m.hp}/{m.max_hp} HP", m, enabled=(not m.alive) == need_dead)
                            for m in self.adv.party.members])

    def _apply(self, it: MenuItem) -> None:
        if self.item is not None and self.item.is_gear:
            self.app.toast(self.adv.party.equip(it.value, self.item.key), "good")
            self.item = None
            self._load()
            return
        self._use([it.value])

    def _use(self, targets) -> None:
        inv = self.adv.party.inventory
        inv[self.item.key] -= 1
        if inv[self.item.key] <= 0:
            del inv[self.item.key]
        for ev in apply_item(self.item, targets):
            self.app.toast(ev.text, "good")
        self.item = None
        self._load()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "i", "q", "tab"):
            if self.item:
                self.item = None
            else:
                self.app.pop(self)
            return True
        return (self.who if self.item else self.menu).handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        r = Rect(0, 0, s.width, s.height).centered(min(76, s.width), min(22, s.height))
        cols = r.split_cols(34, None, gap=1)
        inner = panel(s, cols[0], "Items", focus=self.item is None)
        self.menu.draw(inner.sub(0, 0, inner.width, inner.height - 3))
        cur = self.menu.current
        if cur and cur.value:
            inner.text(0, inner.height - 2, ITEMS[cur.value].description[: inner.width], th.muted)
        title = ("Who wears it?" if self.item.is_gear else "Use on…") if self.item else "Key items & gear"
        right = panel(s, cols[1], title, focus=self.item is not None)
        if self.item:
            self.who.draw(right)
            return
        y = 0
        for k, n in self.adv.party.key_items.items():
            if n > 0:
                it = ITEMS[k]
                right.markup(0, y, f"[#ffd27a]{it.glyph} {it.name}[/]" + (f" ×{n}" if n > 1 else ""))
                y += 1
                right.text(2, y, it.description[: right.width - 2], th.muted)
                y += 1
        y += 1
        for m in self.adv.party.members:
            gear = ", ".join(ITEMS[v].name for v in m.equipment.values()) or "—"
            right.markup(0, y, f"[bold]{m.name}[/]: {gear}")
            y += 1


class PartyScene(RealmScene):
    def __init__(self, adv: Adventure):
        self.adv = adv
        self.i = 0

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev in ("escape", "p", "q", "c"):
                self.app.pop(self)
            elif ev in ("left", "a", "h", "up", "w", "k"):
                self.i = (self.i - 1) % len(self.adv.party.members)
            elif ev in ("right", "d", "l", "down", "s", "j", "tab"):
                self.i = (self.i + 1) % len(self.adv.party.members)
            return True
        return False

    def draw(self, s: Surface) -> None:
        th = theme()
        m = self.adv.party.members[self.i]
        job = JOBS[m.job]
        r = Rect(0, 0, s.width, s.height).centered(min(76, s.width), min(22, s.height))
        inner = panel(s, r, f"{job.glyph} {m.name} · {job.name} · Lv {m.level}", focus=True,
                      footer="←→ switch hero · esc close")
        inner.text(0, 0, job.description, th.muted)
        gauge(inner, 0, 2, 24, m.hp, m.max_hp, fill="#7ccf6b", label=f"HP {m.hp}/{m.max_hp}")
        gauge(inner, 26, 2, 16, m.mp, m.max_mp, fill="#6fb8ff", label=f"MP {m.mp}/{m.max_mp}")
        gauge(inner, 44, 2, max(6, inner.width - 44), m.exp, exp_to_next(m.level), fill="#ffcf5a",
              label=f"EXP {m.exp}/{exp_to_next(m.level)}")
        labels = [("ATK", "atk"), ("DEF", "defense"), ("MAG", "mag"), ("RES", "res"), ("SPD", "spd"), ("LCK", "luck")]
        for i, (lab, key) in enumerate(labels):
            base, total = getattr(m, key), m.stat(key)
            bonus = f" [#7ccf6b]+{total - base}[/]" if total > base else ""
            inner.markup((i % 3) * 16, 4 + i // 3, f"[dim]{lab}[/] {total:>3}{bonus}")
        y = 7
        inner.text(0, y, "Abilities", th.title)
        y += 1
        for a in m.known_abilities():
            if y >= inner.height - 3:
                break
            inner.markup(0, y, f"[bold]{a.name:<13}[/][#6fb8ff]{(str(a.mp) + ' MP') if a.mp else '':>6}[/]  "
                         f"[dim]{describe_ability(a, m.attack_type(a))}[/]")
            y += 1
        upcoming = [x for x in job.abilities if ABILITIES[x].level > m.level]
        if upcoming and y < inner.height - 1:
            nxt = ABILITIES[upcoming[0]]
            inner.markup(0, inner.height - 1, f"[dim]Next: {nxt.name} at level {nxt.level}[/]")


class DialogueScene(RealmScene):
    """Talking to someone: their portrait, what they say, and what you can answer."""
    opaque = False

    def __init__(self, explore: "ExploreScene", person: Entity):
        self.explore = explore
        self.adv = explore.adv
        self.person = person
        self.key = person.data.get("quest")
        self.q = QUESTS[self.key] if self.key else None
        log = self.adv.quests
        log.update(self.adv.party)
        self.status = log.status(self.key) if self.q else "done"
        inn = person.data.get("inn")
        if self.q is None:
            lines = person.data.get("lines") or []
            self.text = "\n".join(lines) if lines else "Come in, come in. Mind the step."
            options = [MenuItem("Goodbye", "close")]
        elif self.status == "new":
            self.text = self.q.offer
            options = [MenuItem("Accept", "accept", hotkey="y"), MenuItem("Not now", "close", hotkey="n")]
        elif self.status == "active":
            done, need = log.progress(self.key, self.adv.party)
            self.text = f"{self.q.waiting}\n\n[dim]{self.q.goal_text()}: {done}/{need}[/]"
            options = [MenuItem("I'm on it", "close")]
        elif self.status == "ready":
            self.text = self.q.thanks
            options = [MenuItem("Thank you", "turn_in")]
        else:
            self.text = self.q.after
            options = [MenuItem("Goodbye", "close")]
        self.shop = SHOPS.get(person.data.get("shop") or "")
        if self.shop is not None:
            options.insert(len(options) - 1 if len(options) > 1 else 0,
                           MenuItem(f"Let's trade ({self.shop.name})", "trade", hotkey="t"))
        if inn is not None:
            cur = self.adv.party.currency
            options.insert(len(options) - 1 if len(options) > 1 else 0,
                           MenuItem(f"Stay the night ({cur.symbol} {inn})", "inn", hotkey="r"))
            if self.q is None:
                self.text += (f"\n\n[dim]A night here costs {cur.amount(inn)}. Everyone wakes up restored, "
                              "and if the party falls, this is where you'll wake.[/]")
        self.menu = Menu(options, on_select=self._pick, marker="▸ ")

    def _pick(self, item: MenuItem) -> None:
        adv, ex = self.adv, self.explore
        if item.value == "accept":
            adv.quests.accept(self.key)
            ex.say(f"[#ffd24a]◆ New quest: {self.q.title}[/] [dim]({self.q.goal_text()})[/]")
            self.app.toast(f"◆ {self.q.title}", "warn")
            gift = self.person.data.get("gift")
            if gift and self.person.name not in adv.talked:
                adv.talked.add(self.person.name)
                ex.say(adv.party.add(gift, 3))
            for title in adv.quests.update(adv.party):
                ex.say(f"[#ffd24a]◆ {title}: done already![/]")
        elif item.value == "turn_in":
            msgs = adv.quests.turn_in(self.key, adv.party)
            for m in msgs:
                ex.say(f"[#ffd27a]{m}[/]")
            self.app.toast(f"◆ {self.q.title} complete!", "good")
        elif item.value == "trade":
            self.app.pop(self)
            self.app.push(ShopScene(adv, self.shop, self.person))
            return
        elif item.value == "inn":
            self.app.pop(self)
            ex.stay_at_inn(self.person)
            return
        self.app.pop(self)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
            return True
        self.menu.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        th = theme()
        _veil(s)
        w = min(72, s.width - 2)
        portrait = self.person.data.get("portrait")
        pw = 12 if portrait in art.SPRITES else 0
        lines = []
        for para in self.text.split("\n"):
            lines += _wrap_words(para, w - pw - 4) or [""]
        h = max(7, len(lines) + 2) + len(self.menu.items) + 2
        r = Rect(0, 0, s.width, s.height).centered(w, min(h + 2, s.height))
        title = self.person.name + (f" · {self.q.title}" if self.q and self.status != "done" else "")
        inner = panel(s, r, title, focus=True, glass=GLASS)
        if pw:
            rows = art.SPRITES[portrait][0]
            inner.fill(" ", "on #1d1815", Rect(0, 0, 11, (len(rows) + 3) // 2))
            draw_pixels(inner, (11 - len(rows[0])) // 2, 1, rows, art.palette(portrait), bg="#1d1815")
        for i, line in enumerate(lines[: inner.height - len(self.menu.items) - 1]):
            inner.markup(pw, i, line, th.text)
        if self.status == "new":
            inner.markup(pw, len(lines) + 1, f"[#ffd24a]Reward:[/] [dim]{self.q.reward_text(self.adv.party.currency)}[/]")
        my = inner.height - len(self.menu.items)
        self.menu.draw(inner.sub(Rect(pw, my, inner.width - pw, len(self.menu.items))))


def _change_text(change: dict[str, int]) -> str:
    """``ATK +3  RES -1`` as markup (green up, red down)."""
    if not change:
        return "[dim]no change[/]"
    names = {"atk": "ATK", "defense": "DEF", "mag": "MAG", "res": "RES", "spd": "SPD", "luck": "LCK",
             "hp": "HP", "mp": "MP"}
    return "  ".join(f"[{'#7ccf6b' if d > 0 else '#ff5a4a'}]{names.get(k, k.upper())} {d:+d}[/]"
                     for k, d in change.items())


def _wearers(party: Party, key: str) -> list[MenuItem]:
    """A menu of heroes who could wear ``key``, each with what it would change."""
    from ..term.markup import strip
    items = []
    for m in party.members:
        old = m.equipment.get(ITEMS[key].slot)
        items.append(MenuItem(f"{m.name:<7} {strip(_change_text(party.gear_change(m, key)))}", m,
                              hint=f"has {ITEMS[old].name}" if old in ITEMS else ""))
    return items


class SayScene(RealmScene):
    """Lines an event says, one box at a time (with the speaker's portrait when they're someone
    in the area); ``then()`` once the last is read."""
    opaque = False

    def __init__(self, pages: list[tuple[str, str]], area: "Area | None" = None,
                 then: Callable[[], None] | None = None):
        self.pages, self.i, self.then = pages, 0, then
        self.area = area

    def _next(self) -> None:
        self.i += 1
        if self.i >= len(self.pages):
            self.app.pop(self)
            if self.then is not None:
                self.then()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("enter", "space", "escape", "q"):
            self._next()
        elif isinstance(ev, Mouse) and ev.kind == "press":
            self._next()
        return True

    def draw(self, s: Surface) -> None:
        th = theme()
        _veil(s)
        who, text = self.pages[min(self.i, len(self.pages) - 1)]
        portrait = None
        if who and self.area is not None:
            person = next((e for e in self.area.entities if e.name == who), None)
            if person is not None:
                portrait = (person.data.get("portrait") or person.data.get("battle_sprite")
                            or person.data.get("sprite"))
        w = min(64, s.width - 2)
        pw = 12 if portrait in art.SPRITES else 0
        lines = _wrap_words(text, w - pw - 4) or [""]
        h = max(5 if pw else 3, len(lines) + 2)
        r = Rect(0, 0, s.width, s.height).centered(w, min(h + 2, s.height))
        inner = panel(s, r, who or None, focus=True, glass=GLASS)
        if pw:
            rows = art.SPRITES[portrait][0]
            draw_pixels(inner, (11 - len(rows[0])) // 2, 0, rows, art.palette(portrait), bg="#1d1815")
        for i, line in enumerate(lines[: inner.height - 1]):
            inner.markup(pw, i, line, th.text)
        more = "▸" if self.i < len(self.pages) - 1 else "■"
        s.text(r.right - 3, r.bottom - 1, more, th.accent)


class TalkScene(RealmScene):
    """A conversation that branches (:mod:`.dialogue`): their portrait and what they say, and
    your answers; what you pick can give and take, pay, set flags, take on quests, and end in a
    shop, a night at the inn or a fight. Someone who keeps a shop or an inn but whose
    conversation never opens it offers it first thing, as people without one do."""
    opaque = False

    def __init__(self, explore: "ExploreScene", person: Entity, tree: dict | None = None):
        from .dialogue import Conversation, PartyContext
        self.explore = explore
        self.adv = explore.adv
        self.person = person
        self.tree = tree or person.data["dialogue"]
        self.talk = Conversation(self.tree, PartyContext(self.adv), person.name)
        self.adv.talked.add(person.name)
        self._extra = self._offers()
        self._first = True
        self._build()

    def _offers(self) -> list[MenuItem]:
        """Trade and inn for people whose conversation doesn't open them itself."""
        text = json.dumps(self.tree)
        out = []
        shop = SHOPS.get(self.person.data.get("shop") or "")
        if shop is not None and '"shop"' not in text:
            out.append(MenuItem(f"Let's trade ({shop.name})", ("shop", True), hotkey="t"))
        inn = self.person.data.get("inn")
        if inn is not None and '"inn"' not in text:
            out.append(MenuItem(f"Stay the night ({self.adv.party.currency.symbol} {inn})", ("inn", int(inn)), hotkey="r"))
        return out

    def _build(self) -> None:
        t = self.talk
        self.text = t.text
        items = [MenuItem(c.text, c) for c in t.choices]
        if not items:
            items = [MenuItem("…" if t._node().get("next") else "Goodbye", "on")]
        if self._first and self._extra:
            items = items[:-1] + self._extra + items[-1:] if len(items) > 1 else self._extra + items
        self.menu = Menu(items, on_select=self._pick, marker="▸ ")

    def _pick(self, item: MenuItem) -> None:
        t, ex = self.talk, self.explore
        self._first = False
        if isinstance(item.value, tuple):
            t.opened = item.value
        elif item.value == "on":
            t.go_on()
        else:
            t.choose(item.value)
        for m in t.messages:
            ex.say(f"[#ffd27a]{m}[/]")
            if m.startswith("New quest"):
                self.app.toast(f"◆ {m[len('New quest: '):]}", "warn")
        t.messages.clear()
        if not t.done:
            self._build()
            return
        self.app.pop(self)
        opened = t.opened
        if opened is None:
            return
        if opened[0] == "shop":
            key = opened[1] if isinstance(opened[1], str) else self.person.data.get("shop")
            if key in SHOPS:
                self.app.push(ShopScene(self.adv, SHOPS[key], self.person))
        elif opened[0] == "inn":
            ex.stay_at_inn(self.person, opened[1])
        elif opened[0] == "fight":
            ex.start_fight(opened[1], self.person.name, opened[2])

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
            return True
        self.menu.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        th = theme()
        _veil(s)
        w = min(72, s.width - 2)
        portrait = self.person.data.get("portrait")
        pw = 12 if portrait in art.SPRITES else 0
        lines: list[str] = []
        for para in self.text.split("\n"):
            lines += _wrap_words(para, w - pw - 4) or [""]
        h = max(7, len(lines) + 2) + len(self.menu.items) + 2
        r = Rect(0, 0, s.width, s.height).centered(w, min(h + 2, s.height))
        inner = panel(s, r, self.person.name, focus=True, glass=GLASS)
        if pw:
            rows = art.SPRITES[portrait][0]
            inner.fill(" ", "on #1d1815", Rect(0, 0, 11, (len(rows) + 3) // 2))
            draw_pixels(inner, (11 - len(rows[0])) // 2, 1, rows, art.palette(portrait), bg="#1d1815")
        for i, line in enumerate(lines[: inner.height - len(self.menu.items) - 1]):
            inner.markup(pw, i, line, th.text)
        self.menu.draw(inner.sub(Rect(pw, inner.height - len(self.menu.items), inner.width - pw, len(self.menu.items))))


class ShopScene(RealmScene):
    """Buying and selling at a shop: a Buy list and a Sell list, what each thing does for each
    hero, and the party's money in its own currency."""
    opaque = False

    def __init__(self, adv: "Adventure", shop: Shop, keeper: Entity | None = None):
        self.adv = adv
        self.shop = shop
        self.keeper = keeper
        self.tab = "buy"
        self.menu = Menu(on_select=self._pick, show_hints=True)
        self.who = Menu(on_select=self._wear)
        self.bought: str | None = None          # gear just bought, waiting for "who wears it?"
        self.note = shop.greeting
        self._load()

    def _done(self, quest: str) -> bool:
        return self.adv.quests.status(quest) == "done"

    def _load(self) -> None:
        p, cur = self.adv.party, self.adv.party.currency
        if self.tab == "buy":
            items = [MenuItem(ITEMS[k].name, k, hint=f"{cur.symbol} {self.shop.price(k)}")
                     for k in self.shop.available(self._done)]
            empty = "(nothing for sale)"
        else:
            items = [MenuItem(ITEMS[k].name + (f" ×{p.inventory[k]}" if p.inventory[k] > 1 else ""), k,
                              hint=f"{cur.symbol} {self.shop.offer(k)}") for k in sellable(p, self.shop)]
            empty = "(nothing they'd buy)"
        self.menu.set_items(items or [MenuItem(empty, None, enabled=False)], keep=True)

    def _switch(self, tab: str) -> None:
        if tab != self.tab:
            self.tab = tab
            self.menu.index = 0
            self._load()

    def _pick(self, it: MenuItem) -> None:
        if it.value is None:
            return
        p = self.adv.party
        if self.tab == "buy":
            ok, msg = buy(p, self.shop, it.value, self._done)
            self.note = msg
            self.app.toast(msg, "good" if ok else "warn", 2)
            if ok and ITEMS[it.value].is_gear:
                self.bought = it.value
                self.who.set_items(_wearers(p, it.value) + [MenuItem("Keep it in the pack", None)])
        else:
            ok, msg = sell(p, self.shop, it.value)
            self.note = msg
            self.app.toast(msg, "good" if ok else "warn", 2)
        self._load()

    def _wear(self, it: MenuItem) -> None:
        if self.bought is not None and it.value is not None:
            msg = self.adv.party.equip(it.value, self.bought)
            self.note = msg
            self.app.toast(msg, "good", 2)
        self.bought = None
        self._load()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if self.bought is not None:
                if ev in ("escape", "q"):
                    self.bought = None              # it stays in the pack
                    return True
                return self.who.handle(ev) or True
            if ev in ("escape", "q"):
                self.app.pop(self)
                return True
            if ev in ("tab", "left", "right", "h", "l"):
                self._switch({"buy": "sell", "sell": "buy"}[self.tab] if ev == "tab"
                             else ("buy" if ev in ("left", "h") else "sell"))
                return True
            if ev in ("b", "s"):
                self._switch("buy" if ev == "b" else "sell")
                return True
        if self.bought is not None:
            return self.who.handle(ev) or True
        return self.menu.handle(ev) or True

    def draw(self, s: Surface) -> None:
        th = theme()
        p = self.adv.party
        _veil(s)
        r = Rect(0, 0, s.width, s.height).centered(min(84, s.width), min(24, s.height))
        inner = panel(s, r, self.shop.name, focus=True,
                      footer="tab buy/sell · enter " + ("buy" if self.tab == "buy" else "sell") + " · esc leave")
        W, H = inner.width, inner.height
        # what was last said, and the purse
        purse = p.currency.markup(p.money)
        inner.markup(max(0, W - mlen(purse) - 1), 0, purse)
        who = f"{self.shop.keeper}: " if self.note == self.shop.greeting else ""
        for i, line in enumerate(_wrap_words(who + self.note, max(10, W - mlen(purse) - 3))[:2]):
            inner.text(0, i, line, th.muted)
        # tabs
        y0 = 3
        x = 0
        for tab, label in (("buy", " Buy "), ("sell", " Sell ")):
            st = th.highlight if tab == self.tab else th.muted
            x = inner.text(x, y0, label, st) + 1
        body = Rect(0, y0 + 2, W, H - y0 - 2)
        left_w = min(34, max(20, W // 2 - 2))
        cols = body.split_cols(left_w, None, gap=2) if W >= 44 else [body, None]
        self.menu.draw(inner.sub(cols[0]))
        right = cols[1]
        if right is None:
            return
        rs = inner.sub(right)
        cur = self.menu.current
        if self.bought is not None:
            rs.text(0, 0, f"Who wears the {ITEMS[self.bought].name}?", th.title)
            self.who.draw(rs.sub(0, 2, rs.width, rs.height - 2))
            return
        if not cur or not cur.value:
            locked = self.shop.locked(self._done)
            if locked and self.tab == "buy" and self.shop.locked_note:
                for i, line in enumerate(_wrap_words(self.shop.locked_note, rs.width)):
                    rs.text(0, i, line, th.muted)
            return
        it = ITEMS[cur.value]
        rs.text(0, 0, it.name, th.title)
        y = 1
        for line in _wrap_words(it.description, rs.width)[:3]:
            rs.text(0, y, line, th.text)
            y += 1
        y += 1
        if self.tab == "buy":
            price = self.shop.price(it.key)
            short = price - p.money
            rs.markup(0, y, f"Price  {p.currency.markup(price)}" + (f"  [#ff5a4a]({short} short)[/]" if short > 0 else ""))
        else:
            rs.markup(0, y, f"They pay  {p.currency.markup(self.shop.offer(it.key))}")
        y += 1
        owned = p.inventory[it.key]
        rs.markup(0, y, f"[dim]In your pack: {owned}[/]")
        y += 2
        if it.is_gear and y < rs.height:
            rs.text(0, y, "If worn:", th.muted)
            y += 1
            for m in p.members:
                if y >= rs.height:
                    break
                old = m.equipment.get(it.slot)
                tail = "  [dim]wearing it[/]" if old == it.key else ""
                rs.markup(0, y, f"[bold]{m.name:<7}[/] {_change_text(p.gear_change(m, it.key)) if not tail else ''}{tail}")
                y += 1
        note = _wrap_words(self.shop.locked_note, rs.width) if self.tab == "buy" and self.shop.locked(self._done) else []
        if note and y + len(note) < rs.height:
            for i, line in enumerate(note):
                rs.text(0, rs.height - len(note) + i, line, th.muted)


class QuestLogScene(RealmScene):
    """Every quest you've been given: what's left to do, and what's done."""
    opaque = False

    def __init__(self, adv: Adventure):
        self.adv = adv

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            self.app.pop(self)
        return True

    def draw(self, s: Surface) -> None:
        th = theme()
        _veil(s)
        log = self.adv.quests
        keys = log.active() + log.finished()
        w = min(76, s.width - 2)
        r = Rect(0, 0, s.width, s.height).centered(w, min(s.height - 2, 4 + 3 * max(1, len(keys))))
        inner = panel(s, r, f"Quests · {len(log.finished())}/{len(QUESTS)} done", focus=True, footer="any key")
        if not keys:
            inner.text(0, 0, "No quests yet. People in the villages and camps need help: talk to them.", th.muted)
            return
        y = 0
        for k in keys:
            q = QUESTS[k]
            st = log.status(k)
            done, need = log.progress(k, self.adv.party)
            mark = {"active": "[#ffd24a]◆[/]", "ready": "[#7ccf6b]◆[/]", "done": "[dim]◇[/]"}[st]
            state = {"active": f"[dim]{done}/{need}[/]", "ready": f"[#7ccf6b]return to {q.giver}[/]",
                     "done": "[dim]done[/]"}[st]
            inner.markup(0, y, f"{mark} [bold]{q.title}[/]  {state}")
            inner.markup(2, y + 1, f"[dim]{q.goal_text()} · for {q.giver} · {q.reward_text(self.adv.party.currency)}[/]"[: inner.width + 40])
            y += 3
            if y >= inner.height - 1:
                break


class MapScene(RealmScene):
    """Overview of the overworld screens (visited ones are named)."""
    opaque = False

    def __init__(self, adv: Adventure):
        self.adv = adv

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            self.app.pop(self)
        return True

    def draw(self, s: Surface) -> None:
        th = theme()
        _veil(s)
        gw, gh = self.adv.world.grid
        cw, ch = 18, 3
        r = Rect(0, 0, s.width, s.height).centered(gw * cw + 4, gh * ch + 4)
        inner = panel(s, r, "World map", focus=True, footer="any key")
        cur = self.adv.area.screen
        for (key, a) in self.adv.world.areas.items():
            if a.screen is None:
                continue
            x, y = a.screen.x * cw + 1, a.screen.y * ch
            here = cur == a.screen
            st = th.highlight if here else th.text
            inner.text(x, y, f"{a.name[:cw - 2]:^{cw - 2}}", st)
            inner.text(x, y + 1, ("@" if here else "·").center(cw - 2), th.accent if here else th.muted)
        if cur is None:
            inner.aligned(inner.height - 1, f"You are in {self.adv.area.name}", th.accent)


HELP = """# How to play
You are Kindle, a little flame in a person's shape, leading Wren and Sera into the Ashen Deep: a land
gone to ash, where the dragon Ashmaw is waking. Ash is what's left when a fire goes out. Go down and
light it again.

# Exploring
- Move with the arrow keys, WASD or hjkl. You can also click a tile to step towards it.
- Walk off the edge of the overworld to travel to the next screen.
- Walk into chests to open them and into people to talk.
- People with a ☺ have a quest. Accept it, do it, then go back to them for a reward. [bold]j[/] shows your quests.
- Money here is cinders (✦). Battles and quests earn them.
- Mara in Hearthstead sells remedies, and Orla's forge in the foothills sells weapons, armour and
  charms. Talk to them and choose "Let's trade". Bring Orla what she asks for and she forges finer steel.
- A cave in the foothills leads down to the Ember Mine. Hollis keeps a waystation at the top: a night
  there restores everyone for a few cinders. Pip the peddler sells odds and ends beside her.
- Gear you buy or find can be put on from the shop or from your items ([bold]i[/]).
- Named foes (they glow) lead a whole group into battle. Some people want them gone.
- Campfires fully restore the party and become your respawn point. So does a night at an inn.
- Monsters chase you on sight. Touch one (or let it touch you) to fight.
- Dungeons are dark; you only see what your light reaches. A lantern helps a lot.
- Locked doors and sealed stairs need a Small Key.

# Battles
- Each fighter has an ATB gauge that fills over time; faster fighters act more often.
- When a hero's gauge is full, choose Attack, Skills, Items, Defend, Row or Flee.
- While you browse Skills, Items or pick a target, time stops (wait mode).
- The pause menu's Battles setting switches to active time (time never stops) or turn by turn
  (rounds, fastest first); Battle speed makes fights quicker or slower.
- The back row hits and is hit half as hard by blows (not bows or spells). Being hurt fills a
  hero's limit gauge; full, they have a Limit, and two charged heroes may have a Combo.
- Exploit weaknesses: slimes and slag golems hate ice, skeletons hate holy and fire, bats and ogres
  hate bolt.
- Shades and Wraiths shrug off weapons. Use magic: fire and holy light hurt them most.
- Some foes absorb an element and are healed by it!
- Statuses: Poison, Sleep, Blind and Slow hurt; Haste, Protect, Shell and Regen help.
- Press Tab for auto-battle, and ←→ to let a different ready hero act first.

# Saving
- [bold]esc[/] pauses: save, load, settings and quit. [bold]ctrl+s[/] saves straight away.
- There are three save slots, plus an autosave made at every campfire and when you quit.
- The title screen's Continue picks up from your most recent save.

# Keys
- [bold]v[/] switches between the pixel-art map and the classic character map.
- [bold]+[/] and [bold]-[/] zoom the pixel map: closer shows the characters in more detail, farther shows more of the world.
- [bold]i[/] items · [bold]j[/] quests · [bold]p[/] party · [bold]m[/] world map · [bold]?[/] help · [bold]esc[/] menu · [bold]ctrl+s[/] save
- [bold]ctrl+p[/] finds any command by typing part of its name.
"""


class HelpScene(RealmScene):
    def __init__(self, topic: str = ""):
        self.pager = Pager(HELP)
        if topic == "battle":
            self.pager.offset = 13

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q", "?", "enter"):
            self.app.pop(self)
            return True
        return self.pager.handle(ev)

    def draw(self, s: Surface) -> None:
        r = Rect(0, 0, s.width, s.height).centered(min(80, s.width), s.height)
        self.pager.draw(panel(s, r, "Help", focus=True, footer="esc close").sub(1, 0))


class GameOverScene(RealmScene):
    def __init__(self, adv: Adventure, explore: ExploreScene):
        self.adv = adv
        self.explore = explore
        self.menu = Menu([MenuItem("Rise again where you last rested", "retry"),
                          MenuItem("Return to title", "quit")], on_select=self._pick)

    def _pick(self, it: MenuItem) -> None:
        self.app.pop(self)
        if it.value == "retry":
            self.explore.respawn()
        else:
            self.app.pop(self.explore)

    def handle(self, ev) -> bool:
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        s.fill(" ", "on #0a0606")
        s.aligned(s.height // 2 - 4, "G A M E   O V E R", "bold #ff5a4a")
        s.aligned(s.height // 2 - 2, "The embers gutter… but they are not out.", "#8a8178")
        r = Rect(0, 0, s.width, s.height).centered(40, 4).move(0, 2)
        self.menu.draw(s.sub(r.inset(1, 0)))


class VictoryScene(RealmScene):
    animated = True

    def __init__(self, adv: Adventure):
        self.adv = adv
        self.t = 0.0
        self.sparks = [(random.random(), random.random(), random.random()) for _ in range(60)]

    def update(self, dt: float) -> None:
        self.t += dt

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and self.t > 1.5:
            explore = next((x for x in self.app.stack if isinstance(x, ExploreScene)), None)
            self.app.pop(explore or self)
        return True

    def draw(self, s: Surface) -> None:
        s.fill(" ", "on #120806")
        for x0, y0, sp in self.sparks:
            y = int((y0 - self.t * (0.05 + sp * 0.1)) % 1 * s.height)
            x = int(x0 * s.width)
            s.text(x, y, "·*✦"[int(sp * 3)], Style.parse("#ff8c42" if sp < 0.5 else "#ffd27a"))
        mid = s.height // 2
        s.aligned(mid - 5, "♛", "bold #ffd24a")
        if self.adv.story:
            s.aligned(mid - 3, self.adv.title.upper(), "bold #ffb36b")
            s.aligned(mid - 1, f"{self.adv.goal} is defeated. The adventure is won.", "#e8e0d4")
        else:
            s.aligned(mid - 3, "THE EMBER CROWN IS YOURS", "bold #ffb36b")
            s.aligned(mid - 1, "Ashmaw is ash. The Deep goes quiet, and warm.", "#e8e0d4")
            done = len(self.adv.quests.finished())
            s.aligned(mid, f"Quests completed: {done} of {len(QUESTS)}", "#ffd27a")
        p = self.adv.party
        s.aligned(mid + 1, f"Battles: {self.adv.battles}   Steps: {self.adv.steps}   {p.currency.title}: {p.money}", "#8a8178")
        s.aligned(mid + 2, "   ".join(f"{m.name} Lv{m.level}" for m in p.members), "#8a8178")
        if self.t > 1.5:
            s.aligned(mid + 5, "press any key", "dim")


# ================================================================ saving and pausing
def _prefs():
    """Ashen Deep's settings, or plain defaults if they can't be read (a read-only home, say)."""
    from .save import DEFAULT_SETTINGS, settings
    try:
        return settings()
    except HearthglyphException:
        return dict(DEFAULT_SETTINGS)


def battle_settings(prefs) -> tuple[str, float]:
    """The battle mode and speed the settings ask for (the usual ones if they make no sense)."""
    from .battle import MODES
    from .save import BATTLE_SPEEDS
    mode = prefs.get("battle_mode", "wait")
    return (mode if mode in MODES else "wait"), BATTLE_SPEEDS.get(prefs.get("battle_speed", "normal"), 1.0)


#: How the battle modes are named in the menus.
MODE_NAMES = {"active": "active time", "wait": "wait while choosing", "turn": "turn by turn"}


def _set_pref(app, prefs, key: str, value) -> None:
    try:
        prefs[key] = value
    except HearthglyphException as e:
        if app:
            app.toast(f"Couldn't save settings: {e.message}", "bad", 3)


def _clock(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"


def _describe(info) -> str:
    """One line about a save for the slot list (menu hints are plain text)."""
    m = info.meta or {}
    if not info.ok and not info.version:
        return "⚠ damaged; can't be read"
    levels = "/".join(str(v) for v in m.get("levels", [])) or "?"
    bits = [str(m.get("area", "?")), f"Lv {levels}", _clock(float(m.get("play_time", 0))), info.when]
    if m.get("won"):
        bits.insert(1, "♛ won")
    if not info.ok:
        bits.append("⚠ damaged, will use its backup")
    return " · ".join(bits)


class SaveLoadScene(RealmScene):
    """Pick a slot to save to or load from. ``d`` deletes a save."""
    opaque = False

    def __init__(self, adv: Adventure | None, mode: str = "load", on_load=None, source: str | None = None):
        from .save import AUTOSAVE as AUTO, SLOTS, saves_for
        if mode not in ("save", "load"):
            raise HearthValueError(f"mode must be 'save' or 'load', not {mode!r}", value=mode)
        self.adv, self.mode, self.on_load = adv, mode, on_load
        try:
            self.store = saves_for(adv.source if adv is not None else source)   # each adventure has its own
            self.store_error = ""
        except HearthglyphException as e:              # e.g. the data folder can't be made
            self.store, self.store_error = None, e.message
        self.names = ([AUTO] if mode == "load" else []) + list(SLOTS)
        self.error = ""
        self.menu = Menu([], on_select=self._pick, marker="▸ ")
        self._refresh()

    def _refresh(self) -> None:
        try:
            if self.store is None:
                raise HearthValueError(self.store_error)
            infos = {i.name: i for i in self.store.list()}
            self.error = ""
        except HearthglyphException as e:
            infos, self.error = {}, e.message
        self.infos = infos
        items = []
        for n in self.names:
            label = "Autosave" if n == AUTOSAVE else f"Slot {n[-1]}"
            info = infos.get(n)
            hint = _describe(info) if info else "empty"
            enabled = self.mode == "save" or info is not None   # damaged ones too, so d can delete them
            items.append(MenuItem(label, n, enabled=enabled, hint=hint))
        self.menu.set_items(items, keep=True)

    def _pick(self, it: MenuItem) -> None:
        name = it.value
        if self.mode == "save":
            if name in self.infos:
                confirm(self.app, "Overwrite", f"Replace the save in {it.label}?", lambda: self._save(name, it.label))
            else:
                self._save(name, it.label)
            return
        self._load(name)

    def _save(self, name: str, label: str) -> None:
        if self.store is None:
            alert(self.app, "Couldn't save", self.store_error)
            return
        try:
            save_game(self.adv, name, self.store)
        except HearthglyphException as e:
            alert(self.app, "Couldn't save", e.describe())
            return
        self.app.toast(f"Saved to {label} ✓", "good", 1.6)
        self.app.pop(self)

    def _load(self, name: str) -> None:
        from .save import load_game
        if self.store is None:
            alert(self.app, "Couldn't load", self.store_error)
            return
        try:
            adv = load_game(name, self.store)
        except HearthglyphException as e:
            alert(self.app, "Couldn't load", e.describe())
            self._refresh()
            return
        self.app.pop(self)
        if self.on_load:
            self.on_load(adv)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev in ("escape", "q", "backspace"):
                self.app.pop(self)
                return True
            if ev in ("d", "delete") and self.menu.current and self.menu.current.value in self.infos:
                it = self.menu.current

                def delete() -> None:
                    try:
                        self.store.delete(it.value)
                    except HearthglyphException as e:
                        alert(self.app, "Couldn't delete", e.describe())
                    self._refresh()
                confirm(self.app, "Delete", f"Delete the save in {it.label}? This can't be undone.", delete)
                return True
        self.menu.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        _veil(s)
        w = min(84, s.width - 2)
        h = min(s.height - 2, len(self.names) + 4 + bool(self.error))
        r = Rect(0, 0, s.width, s.height).centered(w, h)
        title = "Save game" if self.mode == "save" else "Load game"
        inner = panel(s, r, title, focus=True, footer="enter choose · d delete · esc back")
        if self.error:
            inner.text(0, 0, f"⚠ {self.error}"[: inner.width], "#ff6b6b")
        self.menu.draw(inner.sub(0, 1 + bool(self.error), inner.width, inner.height - 1))


class PauseScene(RealmScene):
    """The pause menu: resume, save, load, settings, help, quit."""
    opaque = False

    def __init__(self, explore: ExploreScene):
        self.explore = explore
        self.menu = Menu([], on_select=self._pick, marker="▸ ")
        self._items()

    def _items(self) -> None:
        p = self.explore.prefs
        on = lambda v: "on" if v else "off"  # noqa: E731
        self.menu.set_items([
            MenuItem("Resume", "resume"),
            MenuItem("Save game", "save", hint="ctrl+s"),
            MenuItem("Load game", "load"),
            MenuItem("Pixel map", "pixel", hint=on(self.explore.pixel)),
            MenuItem("Map zoom", "zoom", hint={0: "fit the window", 4: "far", 6: "middle", 8: "close"}
                     .get(self.explore.zoom, "fit the window")),
            MenuItem("Autosave", "autosave", hint=on(p.get("autosave", True))),
            MenuItem("Battles", "battle_mode", hint=MODE_NAMES.get(battle_settings(p)[0], "")),
            MenuItem("Battle speed", "battle_speed", hint=p.get("battle_speed", "normal")),
            MenuItem("Help", "help"),
            MenuItem("Quit to title", "quit"),
        ], keep=True)

    def _pick(self, it: MenuItem) -> None:
        ex, app = self.explore, self.app
        v = it.value
        if v == "resume":
            app.pop(self)
        elif v == "save":
            app.push(SaveLoadScene(ex.adv, "save"))
        elif v == "load":
            app.push(SaveLoadScene(ex.adv, "load", on_load=self._loaded))
        elif v == "pixel":
            ex.pixel = not ex.pixel
            _set_pref(app, ex.prefs, "pixel_map", ex.pixel)
        elif v == "zoom":
            order = [0] + list(mapart.ZOOMS)
            ex.zoom = order[(order.index(ex.zoom if ex.zoom in order else 0) + 1) % len(order)]
            _set_pref(app, ex.prefs, "map_zoom", ex.zoom)
        elif v == "autosave":
            _set_pref(app, ex.prefs, "autosave", not ex.prefs.get("autosave", True))
        elif v == "battle_mode":
            from .battle import MODES
            mode = battle_settings(ex.prefs)[0]
            _set_pref(app, ex.prefs, "battle_mode", MODES[(MODES.index(mode) + 1) % len(MODES)])
        elif v == "battle_speed":
            from .save import BATTLE_SPEEDS
            names = list(BATTLE_SPEEDS)
            now = ex.prefs.get("battle_speed", "normal")
            _set_pref(app, ex.prefs, "battle_speed", names[(names.index(now) + 1) % len(names)] if now in names else "normal")
        elif v == "help":
            app.push(HelpScene())
        elif v == "quit":
            app.pop(self)
            ex.autosave()
            if ex in app.stack:
                app.pop(ex)
            return
        self._items()

    def _loaded(self, adv: Adventure) -> None:
        app = self.app
        app.pop(self)
        new = ExploreScene(adv, self.explore.prefs)
        if app.stack and app.stack[-1] is self.explore:
            app.replace(new, transition="fade", duration=0.4)
        else:
            app.push(new, transition="fade", duration=0.4)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
            return True
        self.menu.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        _veil(s)
        a = self.explore.adv
        r = Rect(0, 0, s.width, s.height).centered(min(56, s.width - 2), min(s.height - 2, len(self.menu.items) + 4))
        inner = panel(s, r, "Paused", focus=True, footer=f"{a.area.name} · {_clock(a.play_time)} played")
        self.menu.draw(inner.sub(1, 1, inner.width - 2, inner.height - 2))


class RealmStartScene(RealmScene):
    """Ashen Deep's front door: continue the latest save, start a new game, or load one."""

    def __init__(self, seed: int | None = None, source: str | None = None):
        """``source`` is an adventure folder to play instead of Ashen Deep (its saves are its own).

        :raises HearthglyphException: the adventure can't be loaded (see :func:`~hearthglyph.realm.adventure.load_adventure`)
        """
        self.seed = seed
        self.source = str(Path(source).resolve()) if source else None
        self.story = None
        if self.source:
            from .adventure import load_adventure
            from .library import remember
            self.story = load_adventure(self.source)
            remember(self.source)                    # it's on the Adventures list from now on
        self.menu = Menu([], on_select=self._pick, marker="▸ ")
        self._items()

    def _items(self) -> None:
        from .save import latest, saves_for
        try:
            store = saves_for(self.source)
            listed = store.list()
            last = latest(store)
        except HearthglyphException:
            listed, last = [], None
        info = next((i for i in listed if i.name == last), None) if last else None
        self.latest = last
        items = []
        if info is not None:
            items.append(MenuItem("Continue", "continue", hint=_describe(info)))
        items += [MenuItem("New game", "new", hint="a new world" if self.seed is None else f"seed {self.seed}"),
                  MenuItem("Load game", "load", enabled=bool(listed)),
                  MenuItem("Back", "back")]
        self.menu.set_items(items)

    def _start(self, adv: Adventure, intro: str | None = None) -> None:
        self.app.replace(ExploreScene(adv, intro=intro), transition="fade", duration=0.4)

    def _pick(self, it: MenuItem) -> None:
        from .save import load_game
        v = it.value
        if v == "continue":
            try:
                self._start(load_game(self.latest, source=self.source))
            except HearthglyphException as e:
                alert(self.app, "Couldn't continue", e.describe())
                self._items()
        elif v == "new":
            seed = self.seed if self.seed is not None else random.randrange(1, 10_000)
            try:
                adv = Adventure(seed, source=self.source)
            except HearthglyphException as e:          # the folder changed since this screen opened
                alert(self.app, "Couldn't start", e.describe())
                return
            self._start(adv, (self.story or {}).get("intro") or None)
        elif v == "load":
            self.app.push(SaveLoadScene(None, "load", on_load=self._start, source=self.source))
        else:
            self.app.pop(self)

    def on_resume(self) -> None:
        self._items()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        s.fill(" ", "on #0f0b09")
        top = max(1, s.height // 2 - 7)
        if self.story:
            s.aligned(top, self.story["title"], "bold #ff8c42")
            s.aligned(top + 1, f"an adventure · {Path(self.source).name}", "#8a8178")
        else:
            s.aligned(top, "A S H E N   D E E P", "bold #ff8c42")
            s.aligned(top + 1, "a village in trouble, a dark dungeon, and a dragon", "#8a8178")
        w = min(s.width - 2, 92)
        r = Rect((s.width - w) // 2, top + 3, w, len(self.menu.items) + 2)
        self.menu.draw(panel(s, r, None, focus=True).sub(1, 0))
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("enter", "open"), ("esc", "back")], 1)


def run(seed: int | None = None, source: str | None = None, **kw) -> None:
    """Play Ashen Deep, or the adventure folder ``source``."""
    start = RealmStartScene(seed, source)
    App(start, title=f"hearthglyph · {start.story['title'] if start.story else 'Ashen Deep'}", **kw).run()


#: Each element's sound when it lands (the ability effects' sounds).
ELEMENT_SOUND = {"fire": "whoosh", "ice": "chime", "bolt": "zap", "holy": "chime", "poison": "hiss"}


def _play(name: str, **kw) -> None:
    """A sound in Ashen Deep, at the games' volume (nothing where there's no sound)."""
    from ..games.options import play
    play(name, **kw)


def _play_event(e: BattleEvent) -> None:
    """The sound of a battle event landing: from the foes' side (left) or the heroes' (right)."""
    t = e.target
    pan = None if t is None else (0.4 if t.is_hero else -0.4)
    if e.kind == "damage":
        heavy = t is not None and ("Critical!" in e.text or e.amount >= t.max_hp * 0.25)
        _play(ELEMENT_SOUND.get(e.element, "hit"), pan=pan)
        if heavy:
            _play("thud", pan=pan)
    else:
        name = {"heal": "chime", "miss": "bump", "revive": "powerup", "mp": "select", "limit": "powerup",
                "phase": "explosion", "status": "hiss", "cure": "chime", "steal": "coin",
                "ko": "hurt" if t is not None and t.is_hero else "thud"}.get(e.kind)
        if name:
            _play(name, pan=pan)
