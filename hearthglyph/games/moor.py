"""Lady Talos: Into the Moor, a deckbuilder. The march into Envordius Moor, after the gate held.

    hearthglyph moor

The dawn came and Helms Gate held. Now the heir of Hearth leads the Azure Guard into the
darkened moor, fight by fight, to the heart of it, where Vlad Wilhelmson waits. Start with ten
cards; climb a branching path of battles, elites, rests, shops and shrines; take a new card
after every win; and face him at the top.

Each turn you have three energy and five cards. Cards cost energy: attacks hurt, skills guard
and help, powers stay with you for the rest of the fight. The void show what they mean to do
next (the mark over each: an attack and how hard, a guard, a buff or a curse), so you can
choose whether to strike first or shield yourself.

Keys: ←→ pick a card (or a foe), enter plays it, ``e`` ends the turn, ``d`` shows your deck,
``m`` changes the picture's pixels, Esc leaves (the climb is kept, between places). The cards
and foes are data, in ``hearthglyph/games/decks/moor.json``
(:mod:`hearthglyph.engine.deck` plays them); their pictures are drawn in
:mod:`hearthglyph.games.moor_art`.
"""
from __future__ import annotations

import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..engine.deck import MAX_LEVEL, Arm, ArmInst, Battle, Card, Catalog, Run, load_catalog
from ..errors import HearthglyphException
from ..term import Key, Rect, Scene, Surface, key_hints, panel
from ..term import current_theme as theme
from ..term.motion import Shake, reduce_motion
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes
from ..term.store import Store, data_dir
from ..term.width import wrap
from ..term.words import known, tr
from . import options
from . import moor_art

__all__ = ["CATALOG", "DeckArt", "MoorScene", "WORDS", "catalog", "moor", "ICONS", "KIND_COLOURS"]

CATALOG = Path(__file__).resolve().parent / "decks" / "moor.json"

#: A mark for each kind of place on the map.
ICONS = {"battle": "✕", "elite": "✸", "rest": "▲", "shop": "¤", "shrine": "✚", "forge": "⚒", "boss": "♛"}
PLACE_COLOURS = {"battle": "#c8b8d8", "elite": "#ff6a8a", "rest": "#ffb27a", "shop": "#ffd27a",
                 "shrine": "#7fd3ff", "forge": "#ff9a4a", "boss": "#c15cff"}
ARM_COLOUR = "#ffd27a"
#: The colour of each kind of card, and of each rarity's name.
KIND_COLOURS = {"attack": "#ff5a9a", "skill": "#5ab8ff", "power": "#c08aff"}
RARITY_COLOURS = {"starter": "#b8b0c8", "common": "#e8e0f0", "uncommon": "#7fd3ff", "rare": "#ffd27a"}
INTENTS = {"attack": ("✕", "#ff5a6a"), "defend": ("▣", "#5ab8ff"), "buff": ("▲", "#ffd27a"),
           "debuff": ("▼", "#c15cff")}
STATUS_MARKS = {"charge": ("+", "#ffd27a"), "exposed": ("◎", "#ff8a5a"), "drained": ("↓", "#8aa0ff"),
                "burn": ("≈", "#ff6a3a"), "spikes": ("✶", "#ff8ad0")}
known("battle", "elite", "rest", "shop", "shrine", "forge", "boss", "arm")
known("attack", "skill", "power", "starter", "common", "uncommon", "rare")


#: The words that tell the story around the climb, which a game of your own can change
#: (``MoorScene(words={...})``): the start screen's ``intro``, the ``map``'s name, what the ``boss``
#: place says, the ``rest``, ``shop`` (``shop_name``, ``shop_place`` on the map), ``shrine`` and
#: ``forge`` screens, and the ends (``won_title``, ``won``, ``lost_title``, ``lost``).
WORDS = dict(zip(("intro", "map", "boss", "rest", "shop_name", "shop_place", "shop"), known(
    "The dawn came and Helms Gate held. Now the heir of Hearth leads the Azure Guard into Envordius Moor, "
    "fight by fight, to the heart of it, where Vlad Wilhelmson waits.",
    "Envordius Moor", "Vlad Wilhelmson waits", "A fire in the lee of a stone. The guard sees to their kit.",
    "A sutler", "A sutler: cards for gold", "A sutler of the guard, with a cart of cards and arms.")))
WORDS.update(zip(("shrine", "forge", "won_title", "won", "lost_title", "lost"), known(
    "A shrine of Hearth, its light still burning in the dark.",
    "The guard's armourers have set up a forge in the lee of a cairn. For gold they will make your cards and "
    "arms stronger, as often as you can pay.",
    "The moor is cleansed", "Vlad Wilhelmson is beaten, and the stolen light goes out of the moor.",
    "Fallen in the moor", "The heir of Hearth falls, and the guard carry her home.")))


def catalog(path: "str | Path | None" = None) -> Catalog:
    """The game's cards and foes, read from ``moor.json`` (or ``path``)."""
    return load_catalog(json.loads(Path(path or CATALOG).read_text("utf-8")))


@dataclass
class DeckArt:
    """The pictures a deck game draws: ``card(art, frame)`` and ``foe(art, frame)`` give pixel
    rows, ``hero(frame)`` the player's figure (or None), ``backdrop(canvas, t)`` paints behind a
    fight, and ``palette`` colours the rows; ``frames`` of each picture are played in turn. Any of
    them may give ``(rows, palette)`` instead, a picture with colours of its own (a sprite file's)."""
    card: Callable[[str, int], Sequence[str]] = moor_art.card_picture
    foe: Callable[[str, int], Sequence[str]] = moor_art.foe_picture
    hero: Callable[[int], Sequence[str]] | None = moor_art.hero_picture
    backdrop: Callable[[PixelCanvas, float], None] = moor_art.moor
    palette: dict[str, str] = field(default_factory=moor_art.palette)
    frames: int = moor_art.FRAMES
    flip_foes: bool = True            # foes drawn facing right are turned to face the hero (not the boss)


def _pic(value: Any, palette: dict[str, str]) -> tuple[Sequence[str], dict[str, str]]:
    """Rows and their colours, from a picture given as rows or as (rows, palette)."""
    if isinstance(value, tuple) and len(value) == 2 and isinstance(value[1], dict):
        return value[0], value[1]
    return value, palette


def _blit_fit(c: PixelCanvas, rows: Sequence[str], palette: dict[str, str], x: float, y: float, w: float, h: float,
              anchor: str = "centre", flip: bool = False, scale: float = 1.0) -> tuple[float, float, float, float]:
    """Draw ``rows`` as large as fits the box (x, y, w, h) of canvas pixels with square pixels on
    screen; returns where it went."""
    tall = len(rows)
    wide = max((len(r) for r in rows), default=0)
    if not tall or not wide or w <= 0 or h <= 0:
        return (x, y, 0, 0)
    if flip:
        rows = [r[::-1].rjust(wide, ".") for r in rows]
    fit = min(h / tall, w / (wide * c.aspect)) * scale
    pw, ph = wide * fit * c.aspect, tall * fit
    px = x + (w - pw) / 2
    py = y + (h - ph) if anchor == "bottom" else y + (h - ph) / 2
    c.blit_scaled(px, py, rows, palette, pw, ph)
    return (px, py, pw, ph)


def _dim(colour: str, k: float = 0.45) -> str:
    try:
        r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    except (ValueError, IndexError):
        return colour
    return "#%02x%02x%02x" % (int(r * k), int(g * k), int(b * k))


def _card_name(card: Card) -> str:
    """A card's name in the games' language, with a + for each upgrade."""
    base = card.name.rstrip("+")
    return tr(base) + "+" * (len(card.name) - len(base))


def _arm_name(inst: ArmInst) -> str:
    """An arm's name in the games' language, with its tier (II, III) once tempered."""
    return tr(inst.arm.name) + (" " + "I" * inst.tier if inst.tier > 1 else "")


def _lit(colour: str, k: float = 0.6) -> str:
    try:
        r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    except (ValueError, IndexError):
        return colour
    return "#%02x%02x%02x" % tuple(int(v + (255 - v) * k) for v in (r, g, b))


class MoorScene(Scene):
    """Lady Talos: Into the Moor, played. ``seed`` fixes the climb; ``folder`` keeps the climb
    between places, and the wins. ``cards`` is another catalog (a :class:`Catalog`), ``art``
    other pictures, ``title`` the name shown and ``name`` the key the climb is kept under, for a
    deck game of your own."""

    animated = True

    def __init__(self, seed: Any = None, folder: Any = None, back: Callable[[], Any] | None = None,
                 music: bool = True, cards: Catalog | None = None, art: DeckArt | None = None,
                 title: str | None = None, name: str = "moor", floors: int = 16, mode: str | None = None,
                 hero: str = "Lady Talos", words: dict[str, str] | None = None):
        self.cards = cards or catalog()
        self.art = art or DeckArt()
        self.title = title or self.cards.title or "Into the Moor"
        self.name, self.floors, self.hero = name, floors, hero
        self.words = {**WORDS, **(words or {})}
        self.seed, self.folder, self.back, self.music = seed, folder, back, music
        self.mode = mode or pixel_mode()
        self.t = 0.0
        self.shake = Shake(max_x=2, max_y=1, decay=3.0)
        self.run: Run | None = None
        self.state = "start"
        self.sel = 0                    # the card, place or line picked
        self.target: int | None = None  # the foe aimed at, while choosing one
        self.queue: list[tuple] = []    # battle events still to show
        self.wait = 0.0
        self.floats: list[list] = []    # [who, text, colour, life]
        self.shown: dict[str, list[int]] = {}
        self.dying: dict[int, float] = {}
        self.hit_at: dict[str, float] = {}
        self.acting = ""
        self.flash = ""
        self.picking = ""               # upgrade-rest, upgrade-shrine, remove-shrine, remove-shop, forge-card, forge-arm, look
        self.chosen_arm: str | None = None   # the arm picked from an elite's reward, before its card
        self.back_state = "map"
        self.result = ""
        self.saved = self._load()
        self.stats = self.saved.get("stats", {"wins": 0, "climbs": 0, "best": 0})

    # ------------------------------------------------------------------ keeping the climb
    def _store(self) -> Store:
        return Store("hearthglyph", kind="progress", folder=self.folder if self.folder is not None
                     else data_dir("hearthglyph"))

    def _load(self) -> dict:
        try:
            data = self._store().load(self.name, default={})
            return data if isinstance(data, dict) else {}
        except HearthglyphException:
            return {}

    def _keep(self, run: bool = True) -> None:
        data = {"stats": self.stats}
        if run and self.run is not None and not self.run.over:
            data["run"] = self.run.save()
        try:
            self._store().save(self.name, data)
        except HearthglyphException:
            pass
        self.saved = data

    # ------------------------------------------------------------------ moving between screens
    def on_enter(self) -> None:
        if self.music:
            options.play_music(self.app, "march")

    def leave(self) -> None:
        if self.state == "map":
            self._keep()
        if self.back is not None:
            self.back()
        else:
            self.app.pop(self)

    def begin(self, carry_on: bool = False) -> None:
        if carry_on and self.saved.get("run"):
            try:
                self.run = Run.load(self.cards, self.saved["run"])
            except HearthglyphException:
                self.run = None
        if self.run is None or not carry_on:
            self.run = Run(self.cards, seed=self.seed, floors=self.floors)
            self.stats["climbs"] = self.stats.get("climbs", 0) + 1
        self.to_map()

    def to_map(self) -> None:
        self.state, self.sel, self.flash = "map", 0, ""
        self._keep()

    def _enter_place(self) -> None:
        r = self.run
        choices = r.choices()
        if not choices:
            return
        node = choices[min(self.sel, len(choices) - 1)]
        kind = r.go(node)
        self.sel = 0
        if r.battle is not None:
            self._start_battle()
        else:
            self.state = kind
            options.play("select")

    def _start_battle(self) -> None:
        b = self.run.battle
        self.state, self.target, self.acting = "battle", None, ""
        self.queue, self.floats, self.dying, self.hit_at = [], [], {}, {}
        self._snap()
        self.queue = list(b.events)
        b.events.clear()
        if self.run.at is not None and self.run.at.kind in ("elite", "boss"):
            options.play("charge")
        if self.music and getattr(self, "app", None) is not None:
            options.play_music(self.app, "front" if self.run.at and self.run.at.kind == "boss" else "march")

    def _snap(self) -> None:
        b = self.run.battle if self.run else None
        if b is None:
            return
        self.shown = {f.name: [f.hp, f.block] for f in [b.player, *b.foes]}

    def _where(self, name: str) -> object:
        b = self.run.battle
        if b is None or name == b.player.name:
            return "player"
        for i, f in enumerate(b.foes):
            if f.name == name:
                return i
        return "player"

    # ------------------------------------------------------------------ keys
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k == "m":
            modes = list(pixel_modes())
            self.mode = modes[(modes.index(self.mode) + 1) % len(modes)] if self.mode in modes else modes[0]
            self.flash = tr("pixels: {mode}", mode=self.mode)
            return True
        handler = getattr(self, "_key_" + self.state.replace("-", "_"), None)
        return bool(handler(k)) if handler is not None else False

    def _move(self, k: str, n: int) -> bool:
        if n and k in ("left", "up"):
            self.sel = (self.sel - 1) % n
        elif n and k in ("right", "down"):
            self.sel = (self.sel + 1) % n
        elif k.isdigit() and 1 <= int(k) <= n:
            self.sel = int(k) - 1
        else:
            return False
        return True

    def _key_start(self, k: str) -> bool:
        items = self._start_items()
        if k == "escape":
            self.leave()
        elif k in ("enter", "space", " "):
            what = items[self.sel][1]
            if what == "leave":
                self.leave()
            else:
                self.begin(carry_on=what == "carry")
        else:
            return self._move(k, len(items))
        return True

    def _start_items(self) -> list[tuple[str, str]]:
        items = []
        if self.saved.get("run"):
            items.append((tr("Carry on the march"), "carry"))
        items.append((tr("Begin the march"), "new"))
        items.append((tr("Leave"), "leave"))
        return items

    def _key_map(self, k: str) -> bool:
        r = self.run
        if k == "escape":
            self.leave()
        elif k == "d":
            self._look("map")
        elif k in ("enter", "space", " "):
            self._enter_place()
        else:
            return self._move(k, len(r.choices()))
        return True

    def _look(self, back: str) -> None:
        self.back_state, self.picking, self.state, self.sel = back, "look", "pick", 0

    def _key_battle(self, k: str) -> bool:
        b = self.run.battle
        if self.queue:
            if k in ("enter", "space", " ", "escape"):
                while self.queue:                                  # hurry the foes along
                    self._show(self.queue.pop(0), quiet=True)
                self._snap()
            return True
        if b is None or b.over:
            return True
        if self.target is not None:                                # choosing a foe
            living = [i for i, f in enumerate(b.foes) if f.alive]
            if k == "escape":
                self.target = None
            elif k in ("left", "right", "up", "down"):
                at = living.index(self.target) if self.target in living else 0
                self.target = living[(at + (1 if k in ("right", "down") else -1)) % len(living)]
            elif k in ("enter", "space", " "):
                self._play(self.sel, self.target)
            return True
        if k == "escape":
            self.flash = tr("Esc again leaves; the climb is kept from the last place") if self.flash != "esc" else ""
            if self.flash == "":
                self.state = "map"
                self.leave()
            else:
                self.flash = "esc"
            return True
        if k == "e":
            b.end_turn()
            self._queue()
        elif k == "d":
            self._look("battle")
        elif k in ("enter", "space", " "):
            if not b.hand:
                return True
            if not b.can_play(self.sel):
                self.flash = tr("Not enough energy")
                options.play("bump", volume=0.4)
                return True
            card = b.hand[self.sel].play
            living = [i for i, f in enumerate(b.foes) if f.alive]
            if card.targets and len(living) > 1:
                self.target = living[0]
            else:
                self._play(self.sel, living[0] if living else None)
        elif not self._move(k, len(b.hand)):
            return False
        if self.flash == "esc":
            self.flash = ""
        return True

    def _play(self, index: int, target: int | None) -> None:
        b = self.run.battle
        card = b.hand[index].play
        if b.play(index, target):
            options.play("whoosh" if card.kind == "attack" else "select", volume=0.5)
            self.sel = min(self.sel, max(0, len(b.hand) - 1))
            self.target = None
            self.flash = ""
            self._queue()

    def _queue(self) -> None:
        b = self.run.battle
        self.queue += b.events
        b.events.clear()

    def _key_reward_arm(self, k: str) -> bool:
        arms = self.run.reward.arms if self.run.reward else []
        if k in ("enter", "space", " "):
            self.chosen_arm = arms[self.sel].key if self.sel < len(arms) else None
            options.play("powerup" if self.chosen_arm else "select")
            self.state, self.sel = "reward", 0
        elif k in ("s", "escape"):
            self.chosen_arm = None
            self.state, self.sel = "reward", 0
        elif k == "d":
            self._look("reward-arm")
        else:
            return self._move(k, len(arms) + 1)
        return True

    def _key_reward(self, k: str) -> bool:
        r = self.run
        cards = r.reward.cards if r.reward else []
        if k in ("enter", "space", " "):
            choice = cards[self.sel].key if self.sel < len(cards) else None
            r.take(choice, arm=self.chosen_arm)
            self.chosen_arm = None
            options.play("chime" if choice else "select")
            self.to_map()
        elif k in ("s", "escape"):
            r.take(None, arm=self.chosen_arm)
            self.chosen_arm = None
            self.to_map()
        elif k == "d":
            self._look("reward")
        else:
            return self._move(k, len(cards) + 1)
        return True

    def _key_rest(self, k: str) -> bool:
        if k in ("enter", "space", " "):
            if self.sel == 0:
                self.run.rest()
                options.play("chime")
                self.to_map()
            else:
                self.back_state, self.picking, self.state, self.sel = "rest", "upgrade-rest", "pick", 0
        elif k == "d":
            self._look("rest")
        else:
            return self._move(k, 2)
        return True

    def _key_shop(self, k: str) -> bool:
        r = self.run
        cards, arms = len(r.stock), len(r.arm_stock)
        n = cards + arms + 2
        if k == "escape":
            r.leave()
            self.to_map()
        elif k in ("enter", "space", " "):
            if self.sel < cards + arms:
                bought = r.buy(self.sel) if self.sel < cards else r.buy_arm(self.sel - cards)
                if bought:
                    options.play("chime")
                    self.flash = ""
                    self.sel = min(self.sel, len(r.stock) + len(r.arm_stock) + 1)
                else:
                    self.flash = tr("Not enough gold")
                    options.play("bump", volume=0.4)
            elif self.sel == cards + arms:
                if len(r.deck) <= 5:
                    self.flash = tr("Your deck can't be smaller than five cards")
                elif r.gold < r.remove_price:
                    self.flash = tr("Not enough gold")
                else:
                    self.back_state, self.picking, self.state, self.sel = "shop", "remove-shop", "pick", 0
            else:
                r.leave()
                self.to_map()
        elif k == "d":
            self._look("shop")
        else:
            return self._move(k, n)
        return True

    def _key_shrine(self, k: str) -> bool:
        if k == "escape":
            self.run.leave()
            self.to_map()
        elif k in ("enter", "space", " "):
            if self.sel == 0:
                self.back_state, self.picking, self.state, self.sel = "shrine", "upgrade-shrine", "pick", 0
            elif self.sel == 1:
                if len(self.run.deck) <= 5:
                    self.flash = tr("Your deck can't be smaller than five cards")
                else:
                    self.back_state, self.picking, self.state, self.sel = "shrine", "remove-shrine", "pick", 0
            else:
                self.run.leave()
                self.to_map()
        elif k == "d":
            self._look("shrine")
        else:
            return self._move(k, 3)
        return True

    def _key_forge(self, k: str) -> bool:
        r = self.run
        if k == "escape":
            r.leave()
            self.to_map()
        elif k in ("enter", "space", " "):
            if self.sel == 0:
                self.back_state, self.picking, self.state, self.sel = "forge", "forge-card", "pick", 0
            elif self.sel == 1:
                if not r.arms:
                    self.flash = tr("You carry no arms yet")
                else:
                    self.back_state, self.picking, self.state, self.sel = "forge", "forge-arm", "pick", 0
            else:
                r.leave()
                self.to_map()
        elif k == "d":
            self._look("forge")
        else:
            return self._move(k, 3)
        return True

    def _pickable(self) -> list[int]:
        deck = self.run.deck
        if self.picking.startswith("upgrade") or self.picking == "forge-card":
            return [i for i, c in enumerate(deck) if c.level < MAX_LEVEL]
        if self.picking == "forge-arm":
            return [i for i, a in enumerate(self.run.arms) if not a.top]
        return list(range(len(deck)))

    def _key_pick(self, k: str) -> bool:
        r = self.run
        idx = self._pickable()
        if k == "escape" or (self.picking == "look" and k == "d"):
            self.state, self.sel = self.back_state, 0
            self.flash = ""
            return True
        if k in ("enter", "space", " ") and idx and self.picking.startswith("forge"):
            i = idx[min(self.sel, len(idx) - 1)]
            done = r.forge(card=i) if self.picking == "forge-card" else r.forge(arm=i)
            if done:
                options.play("powerup")
                self.flash = ""
                if not self._pickable():
                    self.state, self.sel = "forge", 0
            else:
                self.flash = tr("Not enough gold")
                options.play("bump", volume=0.4)
            return True
        if k in ("enter", "space", " ") and idx and self.picking != "look":
            i = idx[min(self.sel, len(idx) - 1)]
            if self.picking == "upgrade-rest":
                r.rest(upgrade=i)
            elif self.picking == "upgrade-shrine":
                r.shrine(upgrade=i)
            elif self.picking == "remove-shrine":
                r.shrine(remove=i)
            elif self.picking == "remove-shop":
                if r.remove(i):
                    self.state, self.sel = "shop", 0
                    options.play("hiss")
                    return True
            options.play("powerup" if self.picking.startswith("upgrade") else "hiss")
            self.to_map()
            return True
        return self._move(k, len(idx))

    def _key_end(self, k: str) -> bool:
        if k in ("enter", "space", " "):
            self.run = None
            self.saved = self._load()
            self.state, self.sel = "start", 0
        elif k == "escape":
            self.leave()
        return True

    # ------------------------------------------------------------------ time passing
    def update(self, dt: float) -> None:
        self.t += dt
        self.shake.update(dt)
        for f in self.floats:
            f[3] -= dt
        self.floats = [f for f in self.floats if f[3] > 0]
        for i in list(self.dying):
            self.dying[i] -= dt
        if self.state != "battle":
            return
        self.wait -= dt
        while self.queue and self.wait <= 0:
            self.wait += self._show(self.queue.pop(0))
        if not self.queue:
            self.wait = max(0.0, self.wait)
            self._snap()
            self.acting = ""
            b = self.run.battle
            if b is not None and b.over and not self.floats:
                self._after_battle()

    def _show(self, ev: tuple, quiet: bool = False) -> float:
        """Show one thing that happened in the fight; how long before the next."""
        kind = ev[0]
        sh = self.shown
        if kind == "hit":
            name, dmg, blocked = ev[1], ev[2], ev[3]
            if name in sh:
                sh[name][0] = max(0, sh[name][0] - dmg)
                sh[name][1] = max(0, sh[name][1] - blocked)
            where = self._where(name)
            text = f"-{dmg}" if dmg else tr("blocked")
            self.floats.append([where, text, "#ff5a6a" if where == "player" else "#ffffff", 0.9])
            self.hit_at[name] = self.t
            if not quiet:
                if where == "player":
                    options.play("hurt", volume=0.5)
                    self.shake.add(0.25 if dmg else 0.08)
                else:
                    options.play("clash", volume=0.45)
                    self.shake.add(0.1)
            return 0.22
        if kind == "block":
            if ev[1] in sh:
                sh[ev[1]][1] += ev[2]
            self.floats.append([self._where(ev[1]), f"+{ev[2]} ▣", "#5ab8ff", 0.8])
            if not quiet:
                options.play("thud", volume=0.35)
            return 0.15
        if kind == "heal":
            if ev[1] in sh:
                sh[ev[1]][0] += ev[2]
            self.floats.append([self._where(ev[1]), f"+{ev[2]} ♥", "#7ccf6b", 0.9])
            if not quiet:
                options.play("chime", volume=0.5)
            return 0.15
        if kind == "burn":
            if ev[1] in sh:
                sh[ev[1]][0] = max(0, sh[ev[1]][0] - ev[2])
            self.floats.append([self._where(ev[1]), f"-{ev[2]} ≈", "#ff6a3a", 0.9])
            if not quiet:
                options.play("hiss", volume=0.5)
            return 0.2
        if kind == "spikes":
            if ev[1] in sh:
                sh[ev[1]][0] = max(0, sh[ev[1]][0] - ev[2])
            self.floats.append([self._where(ev[1]), f"-{ev[2]} ✶", "#ff8ad0", 0.9])
            return 0.15
        if kind == "status":
            mark, colour = STATUS_MARKS.get(ev[2], ("•", "#ffffff"))
            self.floats.append([self._where(ev[1]), f"{mark} {tr(ev[2])} {ev[3]}", colour, 1.0])
            if not quiet:
                options.play("charge" if ev[2] in ("charge", "spikes") else "hiss", volume=0.35)
            return 0.15
        if kind == "move":
            if not self.acting:                                   # the foes' guard drops as they begin
                for f in self.run.battle.foes:
                    if f.name in sh:
                        sh[f.name][1] = 0
            self.acting = ev[1]
            self.flash = tr("{who}: {move}", who=self._named(ev[1]), move=tr(ev[2]))
            return 0.45
        if kind == "die":
            where = self._where(ev[1])
            if isinstance(where, int):
                self.dying[where] = 0.6
            if not quiet:
                options.play("explosion", volume=0.35)
            return 0.3
        if kind == "energy":
            self.floats.append(["player", f"+{ev[1]} ◆", "#ffd27a", 0.8])
            if not quiet:
                options.play("powerup", volume=0.4)
            return 0.1
        if kind == "arm":
            self.floats.append(["player", f"◈ {self._arm_name(ev[1])}", ARM_COLOUR, 1.0])
            return 0.25
        if kind == "turn":
            if self.run.battle is not None:
                sh.setdefault(self.run.battle.player.name, [0, 0])[1] = 0
            if ev[1] > 1:
                self.flash = tr("Turn {n}", n=ev[1])
            self.acting = ""
            return 0.15
        if kind == "shuffle":
            if not quiet:
                options.play("whoosh", volume=0.3)
            return 0.05
        if kind == "won":
            if not quiet:
                options.play("win")
            self.flash = tr("The void falls back")
            return 0.6
        if kind == "lost":
            if not quiet:
                options.play("defeat")
            return 0.8
        return 0.0

    def _named(self, name: str) -> str:
        base, _, letter = name.rpartition(" ")
        if base and len(letter) == 1 and letter.isupper():
            return f"{tr(base)} {letter}"
        return tr(name)

    def _after_battle(self) -> None:
        r = self.run
        boss = r.at is not None and r.at.kind == "boss"
        r.finish()
        self.target, self.flash = None, ""
        if r.lost or r.won:
            self.result = "won" if r.won else "lost"
            self.stats["best"] = max(self.stats.get("best", 0), (r.at.floor + 1) if r.at else 0)
            if r.won:
                self.stats["wins"] = self.stats.get("wins", 0) + 1
            self._keep(run=False)
            self.state = "end"
            if self.music and getattr(self, "app", None) is not None:
                options.play_music(self.app, "title" if r.won else "crypt")
            return
        self.chosen_arm = None
        self.state, self.sel = ("reward-arm" if r.reward and r.reward.arms else "reward"), 0
        if self.music and getattr(self, "app", None) is not None and boss:
            options.play_music(self.app, "march")

    # ------------------------------------------------------------------ drawing: cards
    def _frame(self) -> int:
        return 0 if reduce_motion() else int(self.t * 8) % max(1, self.art.frames)

    def _picture(self, s: Surface, rect: Rect, art: str, dim: bool = False) -> None:
        if rect.w <= 0 or rect.h <= 0:
            return
        c = PixelCanvas.for_cells(rect.w, rect.h, self.mode, fill="#0a0810")
        rows, pal = _pic(self.art.card(art, self._frame()), self.art.palette)
        if dim:
            pal = {k: _dim(v) for k, v in pal.items()}
        _blit_fit(c, rows, pal, 0, 0, c.width, c.height)
        c.draw(s, rect.x, rect.y)

    def big_card(self, s: Surface, rect: Rect, card: Card, lit: bool = True, playable: bool = True,
                 price: int | None = None, note: str = "") -> None:
        """A card drawn large: its name and cost, its picture, its kind and what it does."""
        th = theme()
        colour = KIND_COLOURS.get(card.kind, "#c8c8c8")
        edge = colour if lit else _dim(colour, 0.6)
        s.fill(" ", f"on {_dim(colour, 0.12)}", rect)
        s.box(rect, "heavy" if lit else "rounded", edge)
        inner = Rect(rect.x + 1, rect.y + 1, rect.w - 2, rect.h - 2)
        if inner.w < 4 or inner.h < 3:
            return
        cost = f"◆{card.cost}"
        s.text(inner.x, inner.y, cost, f"bold {'#ffd27a' if playable else '#ff5a4a'}")
        name = _card_name(card)
        s.text(inner.x + len(cost) + 1, inner.y, name[:max(0, inner.w - len(cost) - 1)],
               f"bold {RARITY_COLOURS.get(card.rarity, '#ffffff')}")
        text = card.describe()
        lines = wrap(tr(text) if tr(text) != text else text, inner.w)
        text_h = min(len(lines), max(1, inner.h // 3))
        pic_h = max(0, inner.h - 2 - text_h - (1 if note or price is not None else 0))
        self._picture(s, Rect(inner.x, inner.y + 1, inner.w, pic_h), card.art, dim=not playable)
        y = inner.y + 1 + pic_h
        kind = tr(card.kind) + (" · " + tr(card.rarity) if card.rarity != "starter" else "")
        s.text(inner.x, y, kind[:inner.w], colour)
        for i, line in enumerate(lines[:text_h]):
            s.text(inner.x, y + 1 + i, line, th.text)
        if price is not None:
            s.text(inner.x, rect.y + rect.h - 2, tr("{gold} gold", gold=price)[:inner.w], "bold #ffd27a")
        elif note:
            s.text(inner.x, rect.y + rect.h - 2, note[:inner.w], th.muted)

    def small_card(self, s: Surface, x: int, y: int, w: int, h: int, card: Card, lit: bool, playable: bool) -> None:
        th = theme()
        colour = KIND_COLOURS.get(card.kind, "#c8c8c8")
        r = Rect(x, y, w, h)
        s.fill(" ", f"on {_dim(colour, 0.14 if lit else 0.08)}", r)
        s.box(r, "heavy" if lit else "rounded", colour if lit else _dim(colour, 0.55))
        if w < 5:
            return
        s.text(x + 1, y + 1, f"{card.cost}", f"bold {'#ffd27a' if playable else '#ff5a4a'}")
        name = _card_name(card)
        s.text(x + 2, y + 1, name[:w - 3], f"{'bold ' if lit else ''}{RARITY_COLOURS.get(card.rarity, '#ffffff')}"
               if playable else th.muted)
        if h > 4:
            self._picture(s, Rect(x + 1, y + 2, w - 2, h - 3), card.art, dim=not playable)

    # ------------------------------------------------------------------ drawing: screens
    def draw(self, s: Surface) -> None:
        s.fill(" ", "on #0a0810")
        getattr(self, "_draw_" + self.state.replace("-", "_"))(s)

    def _side(self, W: int) -> int:
        return 0 if W < 70 else max(24, min(34, W // 3))

    def _draw_start(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        c = PixelCanvas.for_cells(W, max(1, H - 1), self.mode)
        self.art.backdrop(c, self.t)
        if self.art.hero is not None:
            _blit_fit(c, *_pic(self.art.hero(self._frame()), self.art.palette), c.width * 0.05, c.height * 0.05,
                      c.width * 0.4, c.height * 0.95, anchor="bottom")
        c.draw(s, 0, 0)
        bw = min(46, W - 2)
        items = self._start_items()
        bh = min(H - 1, 12 + len(items))
        box = Rect(max(0, W - bw - 2), max(0, (H - 1 - bh) // 2), bw, bh)
        inner = panel(s, box, self.title, focus=True, glass=0.82)
        intro = tr(self.words["intro"])
        lines = wrap(intro, max(1, inner.width))
        for i, line in enumerate(lines[:inner.height - len(items) - 3]):
            inner.text(0, i, line, th.text)
        y = inner.height - len(items) - 2
        for i, (label, _) in enumerate(items):
            inner.text(0, y + i, ("▶ " if i == self.sel else "  ") + label, th.accent if i == self.sel else th.text)
        st = self.stats
        inner.text(0, inner.height - 1, tr("Climbs {climbs} · won {wins} · highest floor {best}",
                                           climbs=st.get("climbs", 0), wins=st.get("wins", 0), best=st.get("best", 0))
                   [:inner.width], th.muted)
        key_hints(s, H - 1, [("↑↓", "choose"), ("⏎", "go"), ("m", "pixels"), ("esc", "leave")], 1)

    def _status_line(self, s: Surface, x: int, y: int, w: int) -> None:
        r = self.run
        th = theme()
        x = s.text(x, y, f"♥ {r.hp}/{r.max_hp}", "bold #ff6a8a") + 2
        x = s.text(x, y, tr("{gold} gold", gold=r.gold), "#ffd27a") + 2
        x = s.text(x, y, tr("{n} cards", n=len(r.deck)), th.text) + 2
        floor = (r.at.floor + 1) if r.at else 0
        s.text(x, y, tr("floor {n} of {total}", n=floor, total=r.floors), th.muted)

    def _arms_line(self, s: Surface, x: int, y: int, w: int) -> None:
        if self.run is not None and self.run.arms and w > 4:
            line = "◈ " + " · ".join(_arm_name(a) for a in self.run.arms)
            s.text(x, y, line[:w], ARM_COLOUR)

    def _arm_name(self, name: str) -> str:
        for a in self.run.arms if self.run else []:
            if a.name == name:
                return _arm_name(a)
        return tr(name)

    def _draw_map(self, s: Surface) -> None:
        th = theme()
        r = self.run
        W, H = s.width, s.height
        c = PixelCanvas.for_cells(W, max(1, H - 1), self.mode)
        self.art.backdrop(c, self.t * 0.5)
        c.draw(s, 0, 0)
        mw = min(W - 2, 56)
        box = Rect(max(0, (W - mw) // 2), 0, mw, H - 1)
        inner = panel(s, box, tr(self.words["map"]), focus=True, glass=0.78)
        self._status_line(inner, 0, 0, inner.width)
        self._arms_line(inner, 0, 1, inner.width)
        rows = inner.height - 4
        choices = r.choices()
        pick = choices[min(self.sel, len(choices) - 1)] if choices else None
        here = r.at.floor if r.at else -1
        per = 2
        show = max(1, rows // per)
        top_floor = min(r.floors - 1, max(show - 1, here + show - 2))
        for f in range(r.floors):
            if not top_floor - show < f <= top_floor:
                continue
            y = 3 + (top_floor - f) * per
            nodes = r.map[f]
            for node in nodes:
                x = self._node_x(node, inner.width)
                if f + 1 < r.floors and f < top_floor:
                    for j in node.links:
                        tx = self._node_x(r.map[f + 1][j], inner.width)
                        mark = "│" if tx == x else ("╱" if tx > x else "╲")
                        mx = (x + tx) // 2 if tx != x else x
                        on = r.at is not None and node is r.at or (r.at is None and False)
                        inner.text(mx, y - 1, mark, "#7a5a9a" if on else "#3a2e4a")
                icon = ICONS.get(node.kind, "?")
                colour = PLACE_COLOURS.get(node.kind, "#ffffff")
                style = colour
                if node is r.at:
                    style = f"bold #0a0810 on {colour}"
                elif node is pick:
                    style = f"bold #0a0810 on {_lit(colour, 0.3)}" if int(self.t * 3) % 2 else f"bold {colour}"
                elif f < here:
                    style = _dim(colour, 0.4)
                inner.text(x, y, icon, style)
        if pick is not None:
            what = {"battle": tr("A fight"), "elite": tr("An elite: harder, better cards"),
                    "rest": tr("A rest: heal, or sharpen a card"), "shop": tr(self.words["shop_place"]),
                    "shrine": tr("A shrine: better a card, or let one go"),
                    "forge": tr("A forge: stronger cards and arms, for gold"),
                    "boss": tr(self.words["boss"])}.get(pick.kind, "")
            inner.text(0, inner.height - 1, ("▶ " + what)[:inner.width], th.accent)
        if self.flash:
            inner.text(0, inner.height - 1, self.flash[:inner.width], th.warn)
        key_hints(s, H - 1, [("←→", "choose a way"), ("⏎", "go"), ("d", "deck"), ("esc", "leave")], 1)

    def _node_x(self, node, width: int) -> int:
        n = len(self.run.map[node.floor])
        return int((node.index + 1) * width / (n + 1))

    def _draw_battle(self, s: Surface) -> None:
        th = theme()
        b = self.run.battle
        W, H = s.width, s.height
        side = self._side(W)
        aw = W - side
        hand_h = min(9, max(5, H // 3))
        field_h = max(4, H - 1 - hand_h)
        dx, dy = self.shake.offset()
        c = PixelCanvas.for_cells(aw, field_h, self.mode)
        self.art.backdrop(c, self.t)
        cw = c.width / max(1, aw)
        ch = c.height / max(1, field_h)
        spots: dict[object, tuple[int, int]] = {}
        if self.art.hero is not None:
            hx, hy, hw, hh = _blit_fit(c, *_pic(self.art.hero(self._frame()), self.art.palette), 0, c.height * 0.02,
                                       c.width * 0.3, c.height * 1.0, anchor="bottom")
            spots["player"] = (int((hx + hw / 2) / cw), max(0, int(hy / ch) + 2))
        if b is not None:
            n = len(b.foes)
            left, span = c.width * 0.32, c.width * 0.66
            for i, f in enumerate(b.foes):
                gone = not f.alive and self.dying.get(i, 0) <= 0
                if gone and not (self.queue and f.name in self.shown and self.shown[f.name][0] > 0):
                    continue
                kind = f.kind.art if f.kind else ""
                rows, pal = _pic(self.art.foe(kind, self._frame()), self.art.palette)
                boss = self.run.at is not None and self.run.at.kind == "boss"
                tall = 0.98 if boss else 0.74
                if self.t - self.hit_at.get(f.name, -9) < 0.12:
                    pal = {k: _lit(v, 0.7) for k, v in pal.items()}
                elif not f.alive:
                    pal = {k: _dim(v, max(0.1, self.dying.get(i, 0))) for k, v in pal.items()}
                box_x = left + span * i / n
                bob = 0 if reduce_motion() else math.sin(self.t * 2 + i) * 0.8
                fx, fy, fw, fh = _blit_fit(c, rows, pal, box_x, c.height * (1 - tall) + bob, span / n,
                                           c.height * tall, anchor="bottom", flip=self.art.flip_foes and not boss)
                spots[i] = (int((fx + fw / 2) / cw), max(0, int(fy / ch)))
        c.draw(s, dx, dy)
        self._arms_line(s, 1, 0, max(0, int(aw * 0.3)))
        if b is not None:
            for i, f in enumerate(b.foes):
                if i in spots:
                    self._foe_label(s, f, i, spots[i], aw, b)
        stack: dict[object, int] = {}
        for who, text, colour, life in self.floats:              # numbers rising, stacked, never on her face
            if who in spots:
                x, y = spots[who]
                n = stack[who] = stack.get(who, -1) + 1
                rise = int((1 - life) * 2)
                if who == "player":
                    x, y = x + 9, y + 6
                s.text(max(0, min(aw - len(text), x - len(text) // 2)), max(0, min(field_h - 1, y + 3 + n - rise)),
                       text, f"bold {colour}")
        self._hand(s, Rect(0, field_h, aw, hand_h), b)
        if side:
            bigr = Rect(aw, 0, side, H - 1)
            if b is not None and b.hand and not self.queue:
                i = min(self.sel, len(b.hand) - 1)
                self.big_card(s, bigr, b.hand[i].play, playable=b.can_play(i),
                              note=tr("enter: choose a foe") if self.target is None and b.hand[i].play.targets
                              and len(b.living()) > 1 else "")
            else:
                inner = panel(s, bigr, tr("The void"), focus=False)
                y = 0
                for f in b.foes if b is not None else []:
                    if not f.alive:
                        continue
                    kind, nums = b.intent(f)
                    icon, colour = INTENTS.get(kind, ("•", "#ffffff"))
                    inner.text(0, y, self._named(f.name)[:inner.width], "bold #c8b8e8")
                    inner.text(0, y + 1, f"{icon} {tr(f.move.name)} {nums}"[:inner.width], colour)
                    y += 3
        hints = [("←→", "card"), ("⏎", "play"), ("e", "end turn"), ("d", "deck"), ("esc", "leave")]
        if self.target is not None:
            hints = [("←→", "foe"), ("⏎", "strike"), ("esc", "back")]
        elif self.queue:
            hints = [("⏎", "hurry")]
        key_hints(s, H - 1, hints, 1)
        if self.flash and self.flash != "esc":
            s.text(max(0, aw - len(self.flash) - 1), field_h - 1, self.flash, th.warn)

    def _foe_label(self, s: Surface, f, i: int, spot: tuple[int, int], aw: int, b: Battle) -> None:
        x, y = spot
        y = max(5 if f.statuses else 4, y)                       # a tall foe's label stays on screen
        hp, block = self.shown.get(f.name, [f.hp, f.block])
        name = self._named(f.name)
        if f.alive or self.queue:
            kind, nums = b.intent(f)
            icon, colour = INTENTS.get(kind, ("•", "#ffffff"))
            label = f"{icon} {nums}".strip()
            s.text(max(0, x - len(label) // 2), max(0, y - 1), label, f"bold {colour}")
        wide = 12
        lx = max(0, min(aw - wide - 1, x - wide // 2))
        aimed = self.target == i
        s.text(lx, max(0, y - 3), ("▼ " if aimed else "") + name[:wide], "bold #ffd27a" if aimed else "bold #d8c8f0")
        filled = round(wide * hp / max(1, f.max_hp))
        s.text(lx, max(0, y - 2), "█" * filled, "#c15cff")
        s.text(lx + filled, max(0, y - 2), "░" * (wide - filled), "#3a2e4a")
        tag = f"{hp}/{f.max_hp}" + (f" ▣{block}" if block else "")
        s.text(lx + wide + 1 if lx + wide + 1 + len(tag) < aw else lx, max(0, y - 2) + (0 if lx + wide + 1 + len(tag) < aw else 1),
               tag, "#d8c8f0")
        marks = " ".join(f"{STATUS_MARKS[k][0]}{v}" for k, v in f.statuses.items() if k in STATUS_MARKS and v)
        if marks:
            s.text(lx, max(0, y - 4), marks[:wide + 6], "#ffb27a")

    def _hand(self, s: Surface, r: Rect, b: Battle | None) -> None:
        th = theme()
        if b is None or r.h < 3:
            return
        p = b.player
        hp, block = self.shown.get(p.name, [p.hp, p.block])
        x = s.text(r.x + 1, r.y, f"♥ {hp}/{p.max_hp}", "bold #ff6a8a") + 1
        if block:
            x = s.text(x, r.y, f"▣ {block}", "bold #5ab8ff") + 1
        x = s.text(x + 1, r.y, "◆" * b.energy + "◇" * max(0, b.max_energy - b.energy), "bold #ffd27a")
        x = s.text(x + 1, r.y, tr("{n} energy", n=b.energy), "#ffd27a") + 2
        for k, v in p.statuses.items():
            if k in STATUS_MARKS and v:
                mark, colour = STATUS_MARKS[k]
                x = s.text(x, r.y, f"{mark}{tr(k)} {v}", colour) + 2
        piles = tr("draw {d} · discard {x} · gone {g}", d=len(b.draw_pile), x=len(b.discard), g=len(b.exhausted))
        if r.x + r.w - len(piles) - 1 > x:
            s.text(r.x + r.w - len(piles) - 1, r.y, piles, th.muted)
        n = len(b.hand)
        if not n:
            s.text(r.x + 2, r.y + 2, tr("No cards left: e ends the turn"), th.muted)
            return
        cw = max(6, min(16, (r.w - 2) // n))
        over = cw * n > r.w - 2
        step = (r.w - 2 - cw) / max(1, n - 1) if over else cw
        ch = r.h - 1
        for i, inst in enumerate(b.hand):
            if i == self.sel:
                continue
            self.small_card(s, r.x + 1 + int(i * step), r.y + 2, cw, ch - 1, inst.play, False, b.can_play(i))
        i = min(self.sel, n - 1)
        self.small_card(s, r.x + 1 + int(i * step), r.y + 1, cw, ch, b.hand[i].play, not self.queue,
                        b.can_play(i))
        if not self._side(s.width + 0):                           # no room for the big card: say what it does
            text = b.hand[i].play.describe()
            s.text(r.x + 1, r.y + r.h - 1, text[:r.w - 2], th.text)

    def _draw_reward(self, s: Surface) -> None:
        th = theme()
        r = self.run
        W, H = s.width, s.height
        cards = r.reward.cards if r.reward else []
        top = panel(s, Rect(0, 0, W, 3), tr("Victory"), focus=True)
        top.text(0, 0, tr("+{gold} gold. Take a card into your deck, or none.", gold=r.reward.gold if r.reward else 0)
                 [:top.width], th.accent)
        n = max(1, len(cards))
        cw = min(30, (W - 2) // n - 1)
        chh = H - 6
        x0 = (W - (cw + 1) * n) // 2
        for i, card in enumerate(cards):
            self.big_card(s, Rect(x0 + i * (cw + 1), 3, cw, chh), card, lit=i == self.sel)
        skip = tr("Take none")
        s.text(max(0, (W - len(skip) - 4) // 2), H - 2, ("▶ " if self.sel >= len(cards) else "  ") + skip,
               th.accent if self.sel >= len(cards) else th.muted)
        key_hints(s, H - 1, [("←→", "choose"), ("⏎", "take"), ("s", "take none"), ("d", "deck")], 1)

    def _menu_screen(self, s: Surface, title: str, intro: str, items: list[str], preview: Card | None = None,
                     price: int | None = None, arm: tuple[Arm, int] | None = None) -> None:
        th = theme()
        W, H = s.width, s.height
        side = self._side(W) if preview is not None or arm is not None else 0
        c = PixelCanvas.for_cells(W - side, max(1, H - 1), self.mode)
        self.art.backdrop(c, self.t * 0.5)
        c.draw(s, 0, 0)
        bw = min(W - side - 2, 54)
        bh = min(H - 1, 7 + len(items) + len(wrap(intro, max(1, bw - 4))))
        box = Rect(max(0, (W - side - bw) // 2), max(0, (H - 1 - bh) // 2), bw, bh)
        inner = panel(s, box, title, focus=True, glass=0.8)
        self._status_line(inner, 0, 0, inner.width)
        self._arms_line(inner, 0, 1, inner.width)
        y = 3
        for line in wrap(intro, max(1, inner.width)):
            inner.text(0, y, line, th.text)
            y += 1
        y += 1
        top = max(0, min(self.sel - (inner.height - y - 2), len(items) - (inner.height - y - 1)))
        for i, label in enumerate(items[top:], top):
            if y + i - top >= inner.height - 1:
                break
            inner.text(0, y + i - top, (("▶ " if i == self.sel else "  ") + label)[:inner.width],
                       th.accent if i == self.sel else th.text)
        if self.flash:
            inner.text(0, inner.height - 1, self.flash[:inner.width], th.warn)
        if side and preview is not None:
            self.big_card(s, Rect(W - side, 0, side, H - 1), preview, price=price)
        elif side and arm is not None:
            self.big_arm(s, Rect(W - side, 0, side, H - 1), arm[0], 1, price=arm[1])

    def _draw_rest(self, s: Surface) -> None:
        r = self.run
        heal = max(1, r.max_hp * 3 // 10)
        self._menu_screen(s, tr("A rest"), tr(self.words["rest"]),
                          [tr("Rest: heal {n}", n=min(heal, r.max_hp - r.hp)), tr("Sharpen: upgrade a card")])
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("⏎", "go"), ("d", "deck")], 1)

    def _draw_shop(self, s: Surface) -> None:
        r = self.run
        items = [f"{_card_name(c)}  {tr('{gold} gold', gold=p)}" for c, p in r.stock]
        items += [f"◈ {tr(a.name)}  {tr('{gold} gold', gold=p)}" for a, p in r.arm_stock]
        items += [tr("Take a card out: {gold} gold", gold=r.remove_price), tr("Leave")]
        cards = len(r.stock)
        card = r.stock[self.sel] if self.sel < cards else None
        arm = r.arm_stock[self.sel - cards] if cards <= self.sel < cards + len(r.arm_stock) else None
        self._menu_screen(s, tr(self.words["shop_name"]), tr(self.words["shop"]), items,
                          card[0] if card else None, card[1] if card else None, arm=arm)
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("⏎", "buy"), ("d", "deck"), ("esc", "leave")], 1)

    def _draw_shrine(self, s: Surface) -> None:
        self._menu_screen(s, tr("A shrine"), tr(self.words["shrine"]),
                          [tr("Upgrade a card"), tr("Let a card go"), tr("Walk on")])
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("⏎", "go"), ("d", "deck"), ("esc", "walk on")], 1)

    def _draw_forge(self, s: Surface) -> None:
        self._menu_screen(s, tr("A forge"), tr(self.words["forge"]),
                          [tr("Upgrade a card"), tr("Temper an arm"), tr("Leave")])
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("⏎", "go"), ("d", "deck"), ("esc", "leave")], 1)

    def _draw_reward_arm(self, s: Surface) -> None:
        th = theme()
        r = self.run
        W, H = s.width, s.height
        arms = r.reward.arms if r.reward else []
        top = panel(s, Rect(0, 0, W, 3), tr("An arm from the elite"), focus=True)
        top.text(0, 0, tr("Take one of these into every fight, or none. The card comes next.")[:top.width], ARM_COLOUR)
        n = max(1, len(arms))
        cw = min(32, (W - 2) // n - 1)
        x0 = (W - (cw + 1) * n) // 2
        for i, arm in enumerate(arms):
            self.big_arm(s, Rect(x0 + i * (cw + 1), 3, cw, H - 6), arm, 1, lit=i == self.sel)
        skip = tr("Take none")
        s.text(max(0, (W - len(skip) - 4) // 2), H - 2, ("▶ " if self.sel >= len(arms) else "  ") + skip,
               th.accent if self.sel >= len(arms) else th.muted)
        key_hints(s, H - 1, [("←→", "choose"), ("⏎", "take"), ("s", "take none"), ("d", "deck")], 1)

    def big_arm(self, s: Surface, rect: Rect, arm: Arm, tier: int = 1, lit: bool = True, price: int | None = None,
                note: str = "") -> None:
        """An arm drawn large: its name and tier, its picture, when it acts and what it does."""
        th = theme()
        edge = ARM_COLOUR if lit else _dim(ARM_COLOUR, 0.6)
        s.fill(" ", f"on {_dim(ARM_COLOUR, 0.1)}", rect)
        s.box(rect, "double" if lit else "rounded", edge)
        inner = Rect(rect.x + 1, rect.y + 1, rect.w - 2, rect.h - 2)
        if inner.w < 4 or inner.h < 3:
            return
        name = "◈ " + _arm_name(ArmInst(arm, tier))
        s.text(inner.x, inner.y, name[:inner.w], f"bold {ARM_COLOUR}")
        lines = wrap(arm.describe(tier), inner.w)
        text_h = min(len(lines), max(1, inner.h // 3))
        pic_h = max(0, inner.h - 2 - text_h - (1 if note or price is not None else 0))
        self._picture(s, Rect(inner.x, inner.y + 1, inner.w, pic_h), arm.art)
        y = inner.y + 1 + pic_h
        tiers = "◆" * tier + "◇" * (len(arm.tiers) - tier)
        kind = tr("arm") + (" · " + tr(arm.rarity) if arm.rarity != "starter" else "")
        s.text(inner.x, y, f"{kind}  {tiers}"[:inner.w], ARM_COLOUR)
        for i, line in enumerate(lines[:text_h]):
            s.text(inner.x, y + 1 + i, line, th.text)
        if price is not None:
            s.text(inner.x, rect.y + rect.h - 2, tr("{gold} gold", gold=price)[:inner.w], "bold #ffd27a")
        elif note:
            s.text(inner.x, rect.y + rect.h - 2, note[:inner.w], th.muted)

    def _draw_pick(self, s: Surface) -> None:
        th = theme()
        r = self.run
        W, H = s.width, s.height
        side = self._side(W)
        idx = self._pickable()
        title = {"look": tr("Your deck"), "upgrade-rest": tr("Upgrade a card"), "upgrade-shrine": tr("Upgrade a card"),
                 "remove-shrine": tr("Let a card go"), "remove-shop": tr("Take a card out"),
                 "forge-card": tr("Upgrade a card"), "forge-arm": tr("Temper an arm")}.get(self.picking, "")
        lw = W - side
        inner = panel(s, Rect(0, 0, lw, H - 1), title, focus=True)
        if self.picking.startswith("forge"):
            self._status_line(inner, 0, 0, inner.width)
        top_row = 2 if self.picking.startswith("forge") else 0
        if self.picking == "forge-arm":
            arms = r.arms
            if not idx:
                inner.text(0, top_row, tr("Every arm is as strong as it gets"), th.muted)
                key_hints(s, H - 1, [("esc", "back")], 1)
                return
            sel = min(self.sel, len(idx) - 1)
            for n, i in enumerate(idx):
                mark = "▶ " if n == sel else "  "
                price = r.forge_price(arm=i)
                inner.text(0, top_row + n, f"{mark}{_arm_name(arms[i])}  {tr('{gold} gold', gold=price)}"[:inner.width],
                           th.accent if n == sel else ARM_COLOUR)
            if side:
                a = arms[idx[sel]]
                self.big_arm(s, Rect(lw, 0, side, H - 1), a.arm, a.tier + 1, price=r.forge_price(arm=idx[sel]))
            if self.flash:
                inner.text(0, inner.height - 1, self.flash[:inner.width], th.warn)
            key_hints(s, H - 1, [("↑↓", "choose"), ("⏎", "temper"), ("esc", "back")], 1)
            return
        if self.picking == "look" and r.battle is not None and self.back_state == "battle":
            b = r.battle
            groups = [b.hand, sorted(b.draw_pile, key=lambda c: c.card.name), b.discard, b.exhausted, b.in_play]
            cards = [inst for g in groups for inst in g]
            idx = list(range(len(cards)))
        else:
            cards = r.deck
        if self.picking == "look" and r.arms:                        # the arms carried, along the bottom
            line = "◈ " + " · ".join(_arm_name(a) for a in r.arms)
            inner.text(0, inner.height - 1, line[:inner.width], ARM_COLOUR)
        if not idx:
            inner.text(0, top_row, tr("No card can be chosen"), th.muted)
            key_hints(s, H - 1, [("esc", "back")], 1)
            return
        sel = min(self.sel, len(idx) - 1)
        cols = max(1, inner.width // 24)
        rows = max(1, inner.height - top_row - (1 if self.picking == "look" and r.arms else 0))
        first = max(0, (sel // cols - rows + 1) * cols)
        for n, i in enumerate(idx[first:first + cols * rows]):
            inst = cards[i]
            card = inst.play
            col, row = n % cols, n // cols
            mark = "▶ " if first + n == sel else "  "
            label = f"{mark}{card.cost} {_card_name(card)}"
            inner.text(col * 24, top_row + row, label[:23],
                       th.accent if first + n == sel else KIND_COLOURS.get(card.kind, th.text))
        if side:
            inst = cards[idx[sel]]
            ups = self.picking.startswith("upgrade") or self.picking == "forge-card"
            show = inst.card.at_level(inst.level + 1) if ups else inst.play
            price = r.forge_price(card=idx[sel]) if self.picking == "forge-card" else None
            self.big_card(s, Rect(lw, 0, side, H - 1), show, price=price,
                          note=tr("upgraded") if ups and price is None else "")
        if self.flash and self.picking.startswith("forge"):
            inner.text(0, inner.height - 1, self.flash[:inner.width], th.warn)
        if self.picking == "look":
            key_hints(s, H - 1, [("←→", "look"), ("esc", "back")], 1)
        elif self.picking == "forge-card":
            key_hints(s, H - 1, [("←→", "choose"), ("⏎", "upgrade"), ("esc", "back")], 1)
        else:
            key_hints(s, H - 1, [("←→", "choose"), ("⏎", "this one"), ("esc", "back")], 1)

    def _draw_end(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        c = PixelCanvas.for_cells(W, max(1, H - 1), self.mode)
        self.art.backdrop(c, self.t)
        won = self.result == "won"
        if won:
            c.fill("#3a1a2a")
            for y in range(c.height):
                c.fill(moor_art._mix("#ffb27a", "#2a1430", y / max(1, c.height)), 0, y, c.width, 1)
        if self.art.hero is not None:
            rows, pal = _pic(moor_art.hero_picture(self._frame(), "triumph" if won else "hurt")
                             if self.art.hero is moor_art.hero_picture else self.art.hero(self._frame()), self.art.palette)
            _blit_fit(c, rows, pal, c.width * 0.05, 0, c.width * 0.4, c.height, anchor="bottom")
        c.draw(s, 0, 0)
        r = self.run
        bw = min(44, W - 2)
        box = Rect(max(0, W - bw - 2), max(0, (H - 1 - 10) // 2), bw, min(10, H - 1))
        inner = panel(s, box, tr(self.words["won_title"] if won else self.words["lost_title"]), focus=True, glass=0.82)
        words = tr(self.words["won"] if won else self.words["lost"])
        for i, line in enumerate(wrap(words, max(1, inner.width))[:4]):
            inner.text(0, i, line, th.text)
        floor = (r.at.floor + 1) if r and r.at else 0
        inner.text(0, inner.height - 3, tr("Reached floor {n} of {total} with {cards} cards", n=floor,
                                           total=r.floors if r else self.floors, cards=len(r.deck) if r else 0)
                   [:inner.width], th.accent)
        inner.text(0, inner.height - 1, tr("enter: again · esc: leave"), th.muted)


def moor(seed: Any = None, folder: Any = None) -> MoorScene:
    """Lady Talos: Into the Moor, ready to run: ``App(moor()).run()``."""
    return MoorScene(seed=seed, folder=folder)
