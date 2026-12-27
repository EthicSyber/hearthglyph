"""Deckbuilding battles and the run they're part of, with no screen: cards, a hand, energy, enemies
who show what they'll do next, and a climb up a branching map with rewards along the way.

Everything a deck game is made of is data, read from a dict (a JSON file, say) by
:func:`load_catalog`: the cards, the foes, the starting deck and the fights. A card's *effects*
are a list of small steps::

    {"key": "slash", "name": "Plasma slash", "cost": 1, "kind": "attack",
     "effects": [{"do": "damage", "n": 6}], "upgrade": {"effects": [{"do": "damage", "n": 9}]}}

The steps a card (or a foe's move) can take:

* ``damage`` ``n`` (``times``, ``to``: ``enemy`` the default, ``all``, ``random``): hits, less block
* ``block`` ``n``: block, taken off damage before health until your next turn
* ``draw`` ``n``, ``energy`` ``n``, ``heal`` ``n``, ``lose`` ``n`` (health, to yourself)
* ``status`` ``status`` ``n`` (``to``: ``enemy``, ``all`` or ``self``): see :data:`STATUSES`

A foe's moves use the same steps; their ``to`` is ``player`` (the default for damage and for
:data:`HARMFUL` statuses) or ``self``. :class:`Battle` plays one fight, :class:`Run` a whole
climb, and both can be saved as plain data and loaded again.
"""
from __future__ import annotations

import random
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from ..errors import HearthValueError
from ..term.words import known, tr

__all__ = ["Card", "CardInst", "Effect", "FoeKind", "Move", "Catalog", "load_catalog", "Fighter", "Foe", "Battle",
           "Node", "Reward", "Run", "Arm", "ArmInst", "STATUSES", "HARMFUL", "KINDS", "RARITIES", "NODE_KINDS",
           "WHENS", "MAX_LEVEL", "PRICES", "ARM_PRICES", "FORGE_PRICES", "attack_damage", "describe"]

#: The statuses, and what each does.
STATUSES = {
    "charge": "+1 damage on every hit, for the rest of the battle",
    "exposed": "takes half as much again from hits; one less each turn",
    "drained": "deals a quarter less with hits; one less each turn",
    "burn": "loses that much health at the end of its turn, then one less",
    "spikes": "whoever hits it takes that much damage back",
}
#: Statuses that hurt whoever has them (a foe's move puts these on the player unless it says).
HARMFUL = {"exposed", "drained", "burn"}
known("charge", "exposed", "drained", "burn", "spikes")
KINDS = ("attack", "skill", "power")
RARITIES = ("starter", "common", "uncommon", "rare")
NODE_KINDS = ("battle", "elite", "rest", "shop", "shrine", "forge", "boss")
#: When an arm does what it does: at the start of each fight, of each turn, or after each win.
WHENS = ("fight", "turn", "win")
#: How many times a card can be upgraded (Slash, Slash+, Slash++).
MAX_LEVEL = 2
_DOS = {"damage", "block", "draw", "energy", "heal", "lose", "status", "gold"}


def _fail(where: str, message: str) -> HearthValueError:
    return HearthValueError(f"{where}: {message}")


@dataclass(frozen=True)
class Effect:
    """One step of a card or a move: what it does (``do``), how much (``n``), how many times, to
    whom, and the status it gives (for ``do="status"``)."""
    do: str
    n: int = 0
    times: int = 1
    to: str = ""
    status: str = ""

    @classmethod
    def read(cls, data: Mapping[str, Any], where: str) -> "Effect":
        do = data.get("do")
        if do not in _DOS:
            raise _fail(where, f"{do!r} isn't something a card can do (one of {', '.join(sorted(_DOS))})")
        n, times = data.get("n", 0), data.get("times", 1)
        if not isinstance(n, int) or not isinstance(times, int) or n < 0 or not 1 <= times <= 20:
            raise _fail(where, "n is a whole number from 0, times from 1 to 20")
        status = data.get("status", "")
        if do == "status" and status not in STATUSES:
            raise _fail(where, f"{status!r} isn't a status (one of {', '.join(STATUSES)})")
        to = data.get("to", "")
        if to not in ("", "enemy", "all", "random", "self", "player"):
            raise _fail(where, f"to is enemy, all, random, self or player, not {to!r}")
        return cls(do, n, times, to, status)

    def data(self) -> dict[str, Any]:
        out: dict[str, Any] = {"do": self.do}
        for k, v, default in (("n", self.n, 0), ("times", self.times, 1), ("to", self.to, ""),
                              ("status", self.status, "")):
            if v != default:
                out[k] = v
        return out


@dataclass(frozen=True)
class Card:
    """A card as the catalog has it: ``key``, ``name``, energy ``cost``, ``kind`` (attack, skill or
    power: a power stays in play, so it's played once a battle), ``rarity``, ``text`` (written for
    the player; made from the effects if empty), ``effects``, whether it's ``exhausted`` once
    played (gone for the rest of the battle), and ``upgrade``, what changes when it's upgraded."""
    key: str
    name: str
    cost: int
    kind: str = "attack"
    rarity: str = "common"
    text: str = ""
    effects: tuple[Effect, ...] = ()
    exhaust: bool = False
    upgrade: Mapping[str, Any] = field(default_factory=dict)
    art: str = ""
    upgrade2: Mapping[str, Any] = field(default_factory=dict)

    @property
    def targets(self) -> bool:
        """Does playing it need an enemy chosen?"""
        return any(e.do == "damage" and e.to in ("", "enemy") or e.do == "status" and e.to in ("", "enemy")
                   for e in self.effects)

    def upgraded(self) -> "Card":
        """The card upgraded once (its name gains a +)."""
        if not self.upgrade:
            return replace(self, name=self.name + "+")
        changes: dict[str, Any] = {"name": self.upgrade.get("name", self.name + "+")}
        for k in ("cost", "text", "exhaust"):
            if k in self.upgrade:
                changes[k] = self.upgrade[k]
        if "effects" in self.upgrade:
            changes["effects"] = tuple(self.upgrade["effects"])
        return replace(self, **changes)

    def at_level(self, level: int) -> "Card":
        """The card upgraded ``level`` times (0 to :data:`MAX_LEVEL`). The second upgrade is
        ``upgrade2`` if the card has one; otherwise each number grows again by as much as the
        first upgrade added (or by a quarter, when the first upgrade only made it cheaper), and the
        name gains another +."""
        if level <= 0:
            return self
        once = self.upgraded()
        if level == 1:
            return once
        if self.upgrade2:
            changes: dict[str, Any] = {"name": self.upgrade2.get("name", once.name + "+")}
            for k in ("cost", "text", "exhaust"):
                if k in self.upgrade2:
                    changes[k] = self.upgrade2[k]
            if "effects" in self.upgrade2:
                changes["effects"] = tuple(self.upgrade2["effects"])
            return replace(once, **changes)
        grown = []
        same = len(once.effects) == len(self.effects) and all(a.do == b.do for a, b in zip(once.effects, self.effects))
        for i, e in enumerate(once.effects):
            before = self.effects[i] if same else e
            step_n, step_t = e.n - before.n, e.times - before.times
            if step_n <= 0 and step_t <= 0:                   # the first upgrade didn't grow it
                step_n = (e.n + 3) // 4 if e.n else 0
            grown.append(replace(e, n=e.n + max(0, step_n), times=min(20, e.times + max(0, step_t))))
        return replace(once, name=once.name + "+", effects=tuple(grown))

    def describe(self) -> str:
        """The card's text: its own, or made from its effects."""
        if self.text:
            return self.text
        return describe(self.effects) + (" " + tr("Exhaust.") if self.exhaust else "")


def describe(effects: Iterable[Effect]) -> str:
    """Plain words for a list of effects: ``Deal 6 damage. Gain 5 block.``"""
    out = []
    for e in effects:                                   # each phrase whole, so it can be translated
        n, times = e.n, e.times
        if e.do == "damage":
            if e.to == "all":
                out.append(tr("Deal {n} damage to every enemy {times} times.", n=n, times=times) if times > 1
                           else tr("Deal {n} damage to every enemy.", n=n))
            elif e.to == "random":
                out.append(tr("Deal {n} damage to a random enemy {times} times.", n=n, times=times) if times > 1
                           else tr("Deal {n} damage to a random enemy.", n=n))
            else:
                out.append(tr("Deal {n} damage {times} times.", n=n, times=times) if times > 1
                           else tr("Deal {n} damage.", n=n))
        elif e.do == "block":
            out.append(tr("Gain {n} block.", n=n))
        elif e.do == "draw":
            out.append(tr("Draw {n} cards.", n=n) if n != 1 else tr("Draw a card."))
        elif e.do == "energy":
            out.append(tr("Gain {n} energy.", n=n))
        elif e.do == "heal":
            out.append(tr("Heal {n}.", n=n))
        elif e.do == "lose":
            out.append(tr("Lose {n} health.", n=n))
        elif e.do == "gold":
            out.append(tr("Gain {n} gold.", n=n))
        elif e.do == "status":
            status = tr(e.status)
            out.append(tr("Gain {n} {status}.", n=n, status=status) if e.to == "self" else
                       tr("Give every enemy {n} {status}.", n=n, status=status) if e.to == "all" else
                       tr("Give {n} {status}.", n=n, status=status))
    return " ".join(out)


@dataclass
class CardInst:
    """A card in a deck: which card, how many times it's been upgraded (``level``, 0 to
    :data:`MAX_LEVEL`), and an id of its own."""
    card: Card
    level: int = 0
    uid: int = 0

    @property
    def upgraded(self) -> bool:
        return self.level > 0

    @property
    def play(self) -> Card:
        """The card as it plays, upgraded as far as it is."""
        return self.card.at_level(self.level)


@dataclass(frozen=True)
class Arm:
    """Something carried into every fight: ``key``, ``name``, ``rarity``, ``when`` it acts (one
    of :data:`WHENS`: at the start of each ``fight``, of each ``turn``, or after each ``win``),
    and ``tiers``, its effects at each tier (tempering moves it up one), with ``art`` for the
    screen."""
    key: str
    name: str
    when: str
    tiers: tuple[tuple[Effect, ...], ...]
    rarity: str = "common"
    art: str = ""

    def effects(self, tier: int = 1) -> tuple[Effect, ...]:
        return self.tiers[max(0, min(len(self.tiers), tier) - 1)]

    def describe(self, tier: int = 1) -> str:
        """What it does at ``tier``: ``At the start of each fight: Gain 6 block.``"""
        what = describe(self.effects(tier))
        return {"fight": tr("At the start of each fight: {what}", what=what),
                "turn": tr("At the start of each turn: {what}", what=what),
                "win": tr("After each win: {what}", what=what)}.get(self.when, what)


@dataclass
class ArmInst:
    """An arm carried, at its ``tier`` (1 to as many tiers as it has)."""
    arm: Arm
    tier: int = 1

    @property
    def top(self) -> bool:
        """Is it as strong as it gets?"""
        return self.tier >= len(self.arm.tiers)

    @property
    def name(self) -> str:
        return self.arm.name + (" " + "I" * self.tier if len(self.arm.tiers) > 1 and self.tier > 1 else "")


@dataclass(frozen=True)
class Move:
    """A foe's move: its ``name``, its ``effects``, and the ``intent`` it shows (attack, defend,
    buff, debuff; made from the effects if empty)."""
    name: str
    effects: tuple[Effect, ...]
    intent: str = ""

    def kind(self) -> str:
        if self.intent:
            return self.intent
        dos = {e.do for e in self.effects}
        if "damage" in dos:
            return "attack"
        if any(e.do == "status" and (e.status in HARMFUL and e.to != "self") for e in self.effects):
            return "debuff"
        if "block" in dos:
            return "defend"
        return "buff"


@dataclass(frozen=True)
class FoeKind:
    """A kind of foe: ``key``, ``name``, health from ``hp[0]`` to ``hp[1]``, its ``moves``, taken in
    turn (``pattern="cycle"``) or at random without the same twice running (``"random"``), and its
    ``art`` name for the screen."""
    key: str
    name: str
    hp: tuple[int, int]
    moves: tuple[Move, ...]
    pattern: str = "cycle"
    art: str = ""


@dataclass
class Catalog:
    """Everything a deck game is made of: ``cards`` and ``foes`` by key, the ``starter`` deck (card
    keys), the fights (``encounters``: lists of foe keys under ``battle``, ``elite`` and ``boss``),
    the player's starting ``hp`` and ``gold``, ``energy`` a turn and ``hand`` size, the
    ``arms`` there are to find (by key), with those carried from the start (``starter_arms``),
    and how much tougher foes get with each floor climbed (``deeper``: 0.05 adds a twentieth of
    their health a floor; the boss is as written)."""
    cards: dict[str, Card]
    foes: dict[str, FoeKind]
    starter: list[str]
    encounters: dict[str, list[list[str]]]
    hp: int = 70
    gold: int = 99
    energy: int = 3
    hand: int = 5
    title: str = ""
    arms: dict[str, Arm] = field(default_factory=dict)
    starter_arms: list[str] = field(default_factory=list)
    deeper: float = 0.0               # each floor up adds this share to the health of the foes (not the boss)


def load_catalog(data: Mapping[str, Any]) -> Catalog:
    """Read a deck game's catalog from plain data (a JSON file's contents).

    :raises HearthValueError: for a mistake, naming where it is
    """
    if not isinstance(data, Mapping):
        raise HearthValueError("a deck game is a JSON object with cards, foes, starter and encounters")
    cards: dict[str, Card] = {}
    for i, c in enumerate(data.get("cards") or []):
        where = f"card {c.get('key', i) if isinstance(c, Mapping) else i}"
        if not isinstance(c, Mapping) or not isinstance(c.get("key"), str) or not c["key"]:
            raise _fail(where, "a card needs a key")
        if c["key"] in cards:
            raise _fail(where, "two cards have this key")
        cost = c.get("cost", 1)
        if not isinstance(cost, int) or not 0 <= cost <= 9:
            raise _fail(where, "cost is a whole number from 0 to 9")
        kind, rarity = c.get("kind", "attack"), c.get("rarity", "common")
        if kind not in KINDS:
            raise _fail(where, f"kind is one of {', '.join(KINDS)}")
        if rarity not in RARITIES:
            raise _fail(where, f"rarity is one of {', '.join(RARITIES)}")
        effects = tuple(Effect.read(e, where) for e in c.get("effects") or [])
        if not effects:
            raise _fail(where, "a card needs at least one effect")
        ups = []
        for name in ("upgrade", "upgrade2"):
            up = dict(c.get(name) or {})
            if "effects" in up:
                up["effects"] = tuple(Effect.read(e, f"{where} ({name})") for e in up["effects"])
            if "cost" in up and (not isinstance(up["cost"], int) or not 0 <= up["cost"] <= 9):
                raise _fail(where, f"the {name}'s cost is a whole number from 0 to 9")
            ups.append(up)
        cards[c["key"]] = Card(c["key"], str(c.get("name", c["key"])), cost, kind, rarity, str(c.get("text", "")),
                               effects, bool(c.get("exhaust", False)), ups[0], str(c.get("art", c["key"])), ups[1])
    if not cards:
        raise HearthValueError("a deck game needs cards")
    foes: dict[str, FoeKind] = {}
    for i, f in enumerate(data.get("foes") or []):
        where = f"foe {f.get('key', i) if isinstance(f, Mapping) else i}"
        if not isinstance(f, Mapping) or not isinstance(f.get("key"), str) or not f["key"]:
            raise _fail(where, "a foe needs a key")
        hp = f.get("hp", 10)
        hp = (hp, hp) if isinstance(hp, int) else tuple(hp) if isinstance(hp, (list, tuple)) and len(hp) == 2 else ()
        if not hp or not all(isinstance(h, int) and h >= 1 for h in hp) or hp[0] > hp[1]:
            raise _fail(where, "hp is a whole number, or [least, most]")
        moves = []
        for j, m in enumerate(f.get("moves") or []):
            if not isinstance(m, Mapping):
                raise _fail(where, f"move {j + 1} isn't an object")
            effects = tuple(Effect.read(e, f"{where}, move {j + 1}") for e in m.get("effects") or [])
            if not effects:
                raise _fail(where, f"move {j + 1} needs at least one effect")
            moves.append(Move(str(m.get("name", f"move {j + 1}")), effects, str(m.get("intent", ""))))
        if not moves:
            raise _fail(where, "a foe needs at least one move")
        pattern = f.get("pattern", "cycle")
        if pattern not in ("cycle", "random"):
            raise _fail(where, "pattern is cycle or random")
        foes[f["key"]] = FoeKind(f["key"], str(f.get("name", f["key"])), hp, tuple(moves), pattern,
                                 str(f.get("art", f["key"])))
    if not foes:
        raise HearthValueError("a deck game needs foes")
    starter = list(data.get("starter") or [])
    for k in starter:
        if k not in cards:
            raise _fail("starter", f"there's no card called {k!r}")
    if not starter:
        raise _fail("starter", "the starting deck needs cards")
    encounters: dict[str, list[list[str]]] = {}
    for kind in ("battle", "elite", "boss"):
        groups = (data.get("encounters") or {}).get(kind) or []
        if not groups:
            raise _fail("encounters", f"there are no {kind} fights")
        for g in groups:
            if not isinstance(g, list) or not 1 <= len(g) <= 4 or any(k not in foes for k in g):
                raise _fail("encounters", f"a {kind} fight is a list of 1 to 4 foe keys: {g!r}")
        encounters[kind] = [list(g) for g in groups]
    arms: dict[str, Arm] = {}
    for i, a in enumerate(data.get("arms") or []):
        where = f"arm {a.get('key', i) if isinstance(a, Mapping) else i}"
        if not isinstance(a, Mapping) or not isinstance(a.get("key"), str) or not a["key"]:
            raise _fail(where, "an arm needs a key")
        if a["key"] in arms:
            raise _fail(where, "two arms have this key")
        when, rarity = a.get("when", "fight"), a.get("rarity", "common")
        if when not in WHENS:
            raise _fail(where, f"when is one of {', '.join(WHENS)}")
        if rarity not in RARITIES:
            raise _fail(where, f"rarity is one of {', '.join(RARITIES)}")
        tiers = a.get("tiers") or ([a["effects"]] if a.get("effects") else [])
        if not isinstance(tiers, list) or not 1 <= len(tiers) <= 3:
            raise _fail(where, "an arm has 1 to 3 tiers, each a list of effects")
        read = tuple(tuple(Effect.read(e, f"{where}, tier {t + 1}") for e in tier or []) for t, tier in enumerate(tiers))
        if any(not t for t in read):
            raise _fail(where, "every tier needs at least one effect")
        arms[a["key"]] = Arm(a["key"], str(a.get("name", a["key"])), when, read, rarity, str(a.get("art", a["key"])))
    starter_arms = list(data.get("starter_arms") or [])
    for k in starter_arms:
        if k not in arms:
            raise _fail("starter_arms", f"there's no arm called {k!r}")
    nums = {k: data.get(k, d) for k, d in (("hp", 70), ("gold", 99), ("energy", 3), ("hand", 5))}
    for k, v in nums.items():
        if not isinstance(v, int) or v < (0 if k == "gold" else 1):
            raise _fail(k, "a whole number above 0")
    deeper = data.get("deeper", 0)
    if not isinstance(deeper, (int, float)) or not 0 <= deeper <= 1:
        raise _fail("deeper", "a share from 0 to 1 (0.05 makes foes a twentieth tougher each floor)")
    return Catalog(cards, foes, starter, encounters, nums["hp"], nums["gold"], nums["energy"], nums["hand"],
                   str(data.get("title", "")), arms, starter_arms, float(deeper))


# ------------------------------------------------------------------------------------------ battles
@dataclass
class Fighter:
    """Someone in a battle: health, block and statuses (``{name: amount}``)."""
    name: str
    hp: int
    max_hp: int
    block: int = 0
    statuses: dict[str, int] = field(default_factory=dict)

    @property
    def alive(self) -> bool:
        return self.hp > 0

    def give(self, status: str, n: int) -> None:
        if n:
            self.statuses[status] = self.statuses.get(status, 0) + n

    def has(self, status: str) -> int:
        return self.statuses.get(status, 0)


@dataclass
class Foe(Fighter):
    """A foe in a battle: a :class:`Fighter` with its kind and the move it will make next."""
    kind: FoeKind | None = None
    next: int = 0
    turns: int = 0

    @property
    def move(self) -> Move:
        assert self.kind is not None
        return self.kind.moves[self.next]


def attack_damage(n: int, attacker: Fighter, target: Fighter | None) -> int:
    """How much a hit of ``n`` does once the attacker's charge and drain and the target's
    exposure are counted (before block)."""
    n += attacker.has("charge")
    if attacker.has("drained"):
        n = n * 3 // 4
    if target is not None and target.has("exposed"):
        n = n * 3 // 2
    return max(0, n)


class Battle:
    """One fight. ``deck`` is the cards (:class:`CardInst`), ``foes`` the kinds to fight, ``hp`` and
    ``max_hp`` the player's health. Play cards with :meth:`play`, end the turn with
    :meth:`end_turn`; :attr:`events` lists what happened, for the screen to show, naming who it
    happened to (two foes of a kind are told apart by a letter: "Void archer A", "Void archer B")."""

    def __init__(self, deck: Iterable[CardInst], foes: Iterable[FoeKind], hp: int, max_hp: int,
                 seed: Any = None, energy: int = 3, hand: int = 5, name: str = "You",
                 arms: Iterable[ArmInst] = ()):
        self.rng = random.Random(seed)
        self.arms = [a for a in arms if a.arm.when in ("fight", "turn")]
        self.player = Fighter(name, hp, max_hp)
        self.foes: list[Foe] = []
        for kind in foes:
            hp_ = self.rng.randint(*kind.hp)
            self.foes.append(Foe(kind.name, hp_, hp_, kind=kind, next=0 if kind.pattern == "cycle"
                                 else self.rng.randrange(len(kind.moves))))
        names = [f.name for f in self.foes]
        seen: dict[str, int] = {}
        for f in self.foes:                              # two of a kind are told apart: "Archer A", "Archer B"
            if names.count(f.name) > 1:
                seen[f.name] = seen.get(f.name, 0) + 1
                f.name = f"{f.name} {chr(64 + seen[f.name])}"
        self.draw_pile: list[CardInst] = list(deck)
        self.rng.shuffle(self.draw_pile)
        self.hand: list[CardInst] = []
        self.discard: list[CardInst] = []
        self.exhausted: list[CardInst] = []
        self.in_play: list[CardInst] = []                # powers
        self.max_energy, self.hand_size = energy, hand
        self.energy = 0
        self.turn = 0
        self.events: list[tuple] = []
        self._start_turn()

    # ------------------------------------------------------------------ the state
    @property
    def won(self) -> bool:
        return all(not f.alive for f in self.foes)

    @property
    def lost(self) -> bool:
        return not self.player.alive

    @property
    def over(self) -> bool:
        return self.won or self.lost

    def living(self) -> list[Foe]:
        return [f for f in self.foes if f.alive]

    def intent(self, foe: Foe) -> tuple[str, str]:
        """What ``foe`` will do next, as (kind, numbers): ``("attack", "7×2")``."""
        move = foe.move
        hits = [(attack_damage(e.n, foe, self.player), e.times) for e in move.effects if e.do == "damage"]
        if hits:
            return move.kind(), " + ".join(f"{n}×{t}" if t > 1 else str(n) for n, t in hits)
        blocks = sum(e.n for e in move.effects if e.do == "block")
        return move.kind(), str(blocks) if blocks else ""

    # ------------------------------------------------------------------ cards
    def draw(self, n: int) -> int:
        """Draw ``n`` cards (shuffling the discards back when the pile runs out); how many came."""
        got = 0
        for _ in range(n):
            if not self.draw_pile:
                if not self.discard:
                    break
                self.draw_pile, self.discard = self.discard, []
                self.rng.shuffle(self.draw_pile)
                self.events.append(("shuffle",))
            if len(self.hand) >= 10:
                break
            self.hand.append(self.draw_pile.pop())
            got += 1
        if got:
            self.events.append(("draw", got))
        return got

    def can_play(self, index: int) -> bool:
        if self.over or not 0 <= index < len(self.hand):
            return False
        return self.hand[index].play.cost <= self.energy

    def play(self, index: int, target: int | None = None) -> bool:
        """Play the card at ``index`` in the hand, at foe ``target`` if it needs one (the first
        living foe if not given). False if it can't be played."""
        if not self.can_play(index):
            return False
        inst = self.hand[index]
        card = inst.play
        foe = None
        if card.targets:
            alive = self.living()
            if target is not None and 0 <= target < len(self.foes) and self.foes[target].alive:
                foe = self.foes[target]
            elif alive:
                foe = alive[0]
            else:
                return False
        self.hand.pop(index)
        self.energy -= card.cost
        self.events.append(("play", card.key, card.name))
        for e in card.effects:
            self._apply(e, self.player, foe, from_player=True)
            if self.over:
                break
        if card.kind == "power":
            self.in_play.append(inst)
        elif card.exhaust:
            self.exhausted.append(inst)
            self.events.append(("exhaust", card.name))
        else:
            self.discard.append(inst)
        if self.won:
            self.events.append(("won",))
        return True

    # ------------------------------------------------------------------ effects
    def _hit(self, n: int, attacker: Fighter, target: Fighter) -> None:
        if not target.alive:
            return
        dmg = attack_damage(n, attacker, target)
        blocked = min(target.block, dmg)
        target.block -= blocked
        target.hp = max(0, target.hp - (dmg - blocked))
        self.events.append(("hit", target.name, dmg - blocked, blocked))
        if target.has("spikes") and attacker.alive:
            attacker.hp = max(0, attacker.hp - target.has("spikes"))
            self.events.append(("spikes", attacker.name, target.has("spikes")))
            self._check_death(attacker)
        self._check_death(target)

    def _check_death(self, who: Fighter) -> None:
        if not who.alive and not any(e[:2] == ("die", who.name) and e[2] is who for e in self.events):
            who.block = 0
            self.events.append(("die", who.name, who))

    def _apply(self, e: Effect, actor: Fighter, target: Fighter | None, from_player: bool) -> None:
        if e.do == "damage":
            for _ in range(e.times):
                if from_player:
                    if e.to == "all":
                        victims: list[Fighter] = list(self.living())
                    elif e.to == "random":
                        alive = self.living()
                        victims = [self.rng.choice(alive)] if alive else []
                    else:
                        victims = [target] if target is not None and target.alive else self.living()[:1]
                else:
                    victims = [self.player]
                for v in victims:
                    self._hit(e.n, actor, v)
                if self.over:
                    return
        elif e.do == "block":
            actor.block += e.n
            self.events.append(("block", actor.name, e.n))
        elif e.do == "draw" and from_player:
            self.draw(e.n)
        elif e.do == "energy" and from_player:
            self.energy += e.n
            self.events.append(("energy", e.n))
        elif e.do == "heal":
            got = min(e.n, actor.max_hp - actor.hp)
            actor.hp += got
            self.events.append(("heal", actor.name, got))
        elif e.do == "lose":
            actor.hp = max(0, actor.hp - e.n)
            self.events.append(("hit", actor.name, e.n, 0))
            self._check_death(actor)
        elif e.do == "status":
            if from_player:
                whom: list[Fighter] = [actor] if e.to == "self" else list(self.living()) if e.to == "all" \
                    else [target] if target is not None else []
            else:
                own = e.to == "self" or (e.to == "" and e.status not in HARMFUL)
                whom = [actor] if own else list(self.living()) if e.to == "all" else [self.player]
            for w in whom:
                w.give(e.status, e.n)
                self.events.append(("status", w.name, e.status, e.n))

    def _end_of_turn(self, who: Fighter) -> None:
        burn = who.has("burn")
        if burn and who.alive:
            who.hp = max(0, who.hp - burn)
            self.events.append(("burn", who.name, burn))
            self._check_death(who)
        for s in ("burn", "exposed", "drained"):
            if who.statuses.get(s):
                who.statuses[s] -= 1
                if who.statuses[s] <= 0:
                    del who.statuses[s]

    # ------------------------------------------------------------------ turns
    def _start_turn(self) -> None:
        self.turn += 1
        self.player.block = 0
        self.energy = self.max_energy
        self.events.append(("turn", self.turn))
        self.draw(self.hand_size)
        for a in self.arms:                              # the arms carried: some each fight, some each turn
            if a.arm.when == "turn" or self.turn == 1:
                self.events.append(("arm", a.name))
                target = self.living()[0] if self.living() else None
                for e in a.arm.effects(a.tier):
                    self._apply(e, self.player, target, from_player=True)
                    if self.over:
                        return

    def end_turn(self) -> None:
        """End the player's turn: the hand is discarded, each foe makes its move, and the next turn
        starts (unless the battle is over)."""
        if self.over:
            return
        self.discard += self.hand
        self.hand = []
        self._end_of_turn(self.player)
        if self.over:
            self.events.append(("lost",) if self.lost else ("won",))
            return
        for foe in self.living():
            foe.block = 0
        for foe in list(self.foes):
            if not foe.alive:
                continue
            move = foe.move
            self.events.append(("move", foe.name, move.name))
            for e in move.effects:
                self._apply(e, foe, foe, from_player=False)
                if self.lost:
                    break
            if self.lost:
                self.events.append(("lost",))
                return
            self._end_of_turn(foe)
            self._choose(foe)
        if self.won:
            self.events.append(("won",))
            return
        self._start_turn()

    def _choose(self, foe: Foe) -> None:
        assert foe.kind is not None
        foe.turns += 1
        n = len(foe.kind.moves)
        if foe.kind.pattern == "cycle":
            foe.next = foe.turns % n
        elif n > 1:
            foe.next = self.rng.choice([i for i in range(n) if i != foe.next])


# -------------------------------------------------------------------------------------------- a run
@dataclass
class Node:
    """A place on the map: its ``floor``, ``index`` along the floor, ``kind`` (one of
    :data:`NODE_KINDS`) and ``links``, the indexes on the next floor it leads to."""
    floor: int
    index: int
    kind: str
    links: list[int] = field(default_factory=list)


@dataclass
class Reward:
    """What winning a fight gives: ``gold``, ``cards`` to choose one of (or none), and after an
    elite, ``arms`` to choose one of too."""
    gold: int
    cards: list[Card]
    arms: list[Arm] = field(default_factory=list)


PRICES = {"common": 50, "uncommon": 75, "rare": 150}
ARM_PRICES = {"starter": 100, "common": 110, "uncommon": 150, "rare": 210}
#: What the forge charges: to upgrade a card to level 1 or 2, to temper an arm to tier 2 or 3.
FORGE_PRICES = {"card": (40, 70), "arm": (90, 140)}
REMOVE_PRICE = 75


class Run:
    """A climb up a map of ``floors`` floors with a deck built along the way, from the ``catalog``.

    :meth:`choices` are the places you can go next; :meth:`go` goes, which starts a battle
    (:attr:`battle`), a rest (:meth:`rest`), a shop (:attr:`stock` and :attr:`arm_stock`,
    :meth:`buy`, :meth:`buy_arm`, :meth:`remove`), a shrine (:meth:`shrine`) or a forge
    (:meth:`forge`). After a battle, :meth:`finish` collects it and :meth:`take` the card (and,
    after an elite, the arm) you choose from the :attr:`reward`. The :attr:`arms` carried act in
    every fight. The run is won when the boss at the top falls."""

    def __init__(self, catalog: Catalog, seed: Any = None, floors: int = 12):
        if not 4 <= floors <= 30:
            raise HearthValueError("a run has 4 to 30 floors")
        self.catalog, self.seed, self.floors = catalog, seed if seed is not None else random.randrange(1 << 30), floors
        self.rng = random.Random(self.seed)
        self.max_hp = self.hp = catalog.hp
        self.gold = catalog.gold
        self._uid = 0
        self.deck: list[CardInst] = [self._inst(catalog.cards[k]) for k in catalog.starter]
        self.arms: list[ArmInst] = [ArmInst(catalog.arms[k]) for k in catalog.starter_arms]
        self.arm_stock: list[tuple[Arm, int]] = []
        self.map: list[list[Node]] = self._make_map()
        self.at: Node | None = None
        self.battle: Battle | None = None
        self.reward: Reward | None = None
        self.stock: list[tuple[Card, int]] = []
        self.remove_price = REMOVE_PRICE
        self.done_here = False
        self.won = False
        self.fights = 0

    def _inst(self, card: Card, level: int = 0) -> CardInst:
        self._uid += 1
        return CardInst(card, int(level), self._uid)

    # ------------------------------------------------------------------ the map
    def _make_map(self) -> list[list[Node]]:
        floors = []
        for f in range(self.floors):
            if f == self.floors - 1:
                kinds = ["boss"]
            elif f == 0:
                kinds = ["battle"] * 3
            elif f == self.floors - 2:
                kinds = ["rest"] * self.rng.randint(2, 3)
            else:
                width = self.rng.randint(2, 4)
                kinds = [self._kind_for(f) for _ in range(width)]
                if f == self.floors // 2:              # a shop or a shrine somewhere halfway
                    kinds[self.rng.randrange(width)] = self.rng.choice(["shop", "shrine"])
                if f == self.floors * 2 // 3 and "forge" not in kinds:   # and a forge two thirds up
                    kinds[self.rng.randrange(width)] = "forge"
            floors.append([Node(f, i, k) for i, k in enumerate(kinds)])
        for f in range(self.floors - 1):
            here, there = floors[f], floors[f + 1]
            for node in here:                          # each leads to one or two places nearby
                pos = node.index * (len(there) - 1) / max(1, len(here) - 1) if len(here) > 1 else (len(there) - 1) / 2
                near = sorted({max(0, min(len(there) - 1, round(pos + d))) for d in (-0.5, 0.5)})
                node.links = near if self.rng.random() < 0.55 else [self.rng.choice(near)]
            for j in range(len(there)):                # and every place can be reached
                if not any(j in n.links for n in here):
                    nearest = min(here, key=lambda n: abs(n.index / max(1, len(here) - 1) - j / max(1, len(there) - 1)))
                    nearest.links = sorted(set(nearest.links) | {j})
        return floors

    def _kind_for(self, floor: int) -> str:
        roll = self.rng.random()
        if floor >= 3 and roll < 0.15:
            return "elite"
        if floor >= 2 and roll < 0.26:
            return "rest"
        if roll < 0.33:
            return "shop"
        if roll < 0.38:
            return "shrine"
        if floor >= 3 and roll < 0.44:
            return "forge"
        return "battle"

    def choices(self) -> list[Node]:
        """Where you can go next (nowhere while a battle, a reward or this place isn't done)."""
        if self.won or self.lost or self.battle is not None or self.reward is not None:
            return []
        if self.at is None:
            return list(self.map[0])
        if not self.done_here or self.at.floor + 1 >= self.floors:
            return []
        return [self.map[self.at.floor + 1][i] for i in self.at.links]

    @property
    def lost(self) -> bool:
        return self.hp <= 0

    @property
    def over(self) -> bool:
        return self.won or self.lost

    def go(self, node: Node) -> str:
        """Go to ``node`` (one of :meth:`choices`); its kind. A fight starts :attr:`battle`, a shop
        fills :attr:`stock`."""
        if node not in self.choices():
            raise HearthValueError("you can't go there from here")
        self.at, self.done_here = node, False
        if node.kind in ("battle", "elite", "boss"):
            groups = self.catalog.encounters[node.kind]
            foes = [self.catalog.foes[k] for k in self.rng.choice(groups)]
            grow = 1 + self.catalog.deeper * node.floor if node.kind != "boss" else 1
            if grow != 1:                                  # deeper in, tougher foes
                foes = [replace(k, hp=(round(k.hp[0] * grow), round(k.hp[1] * grow))) for k in foes]
            self.fights += 1
            self.battle = Battle(self.deck, foes, self.hp, self.max_hp, seed=f"{self.seed}:{self.fights}",
                                 energy=self.catalog.energy, hand=self.catalog.hand, arms=self.arms)
        elif node.kind == "shop":
            self.stock = [(c, PRICES[c.rarity] + self.rng.randint(-8, 8)) for c in self._offer(5, shop=True)]
            self.arm_stock = [(a, ARM_PRICES[a.rarity] + self.rng.randint(-10, 10)) for a in self._offer_arms(2)]
        return node.kind

    def _offer_arms(self, n: int) -> list[Arm]:
        have = {a.arm.key for a in self.arms}
        pool = [a for a in self.catalog.arms.values() if a.key not in have and a.rarity != "starter"]
        weights = {"common": 50, "uncommon": 35, "rare": 15}
        out: list[Arm] = []
        while pool and len(out) < n:
            arm = self.rng.choices(pool, [weights[a.rarity] for a in pool])[0]
            out.append(arm)
            pool.remove(arm)
        return out

    def _offer(self, n: int, elite: bool = False, shop: bool = False) -> list[Card]:
        pool = [c for c in self.catalog.cards.values() if c.rarity != "starter"]
        weights = {"common": 55, "uncommon": 40 if elite or shop else 34, "rare": 20 if elite else 10}
        out: list[Card] = []
        while pool and len(out) < n:
            card = self.rng.choices(pool, [weights[c.rarity] for c in pool])[0]
            out.append(card)
            pool.remove(card)
        return out

    # ------------------------------------------------------------------ after a fight
    def finish(self) -> Reward | None:
        """Collect a finished battle: the health it left you with, and (if you won) the
        :attr:`reward`. None if the battle isn't over."""
        b = self.battle
        if b is None or not b.over:
            return None
        self.hp = b.player.hp
        self.battle = None
        if b.lost:
            return None
        kind = self.at.kind if self.at else "battle"
        if kind == "boss":
            self.won = True
            self.done_here = True
            return Reward(0, [])
        for a in self.arms:                            # arms that act after a win
            if a.arm.when == "win":
                for e in a.arm.effects(a.tier):
                    if e.do == "heal":
                        self.hp = min(self.max_hp, self.hp + e.n)
                    elif e.do == "gold":
                        self.gold += e.n
        gold = self.rng.randint(35, 50) if kind == "elite" else self.rng.randint(15, 25)
        self.gold += gold
        self.reward = Reward(gold, self._offer(3, elite=kind == "elite"),
                             self._offer_arms(2) if kind == "elite" else [])
        return self.reward

    def take(self, key: str | None, arm: str | None = None) -> None:
        """Take one of the reward's cards into the deck (None takes none), and ``arm``, one of its
        arms (or none), and move on."""
        if self.reward is None:
            raise HearthValueError("there's no reward to take")
        if key is not None:
            card = next((c for c in self.reward.cards if c.key == key), None)
            if card is None:
                raise HearthValueError(f"{key!r} isn't one of the cards on offer")
            self.deck.append(self._inst(card))
        if arm is not None:
            found = next((a for a in self.reward.arms if a.key == arm), None)
            if found is None:
                raise HearthValueError(f"{arm!r} isn't one of the arms on offer")
            self.arms.append(ArmInst(found))
        self.reward = None
        self.done_here = True

    # ------------------------------------------------------------------ rests, shops, shrines
    def rest(self, upgrade: int | None = None) -> None:
        """At a rest: heal three tenths of your health, or upgrade the deck's card at index
        ``upgrade``."""
        if self.at is None or self.at.kind != "rest" or self.done_here:
            raise HearthValueError("you're not at a rest")
        if upgrade is None:
            self.hp = min(self.max_hp, self.hp + max(1, self.max_hp * 3 // 10))
        else:
            self._upgrade(upgrade)
        self.done_here = True

    def _upgrade(self, index: int) -> None:
        if not 0 <= index < len(self.deck) or self.deck[index].level >= MAX_LEVEL:
            raise HearthValueError("that card can't be upgraded")
        self.deck[index].level += 1

    def buy_arm(self, index: int) -> bool:
        """Buy the arm at ``index`` in the shop's :attr:`arm_stock`; False if you can't afford it."""
        if self.at is None or self.at.kind != "shop" or not 0 <= index < len(self.arm_stock):
            raise HearthValueError("there's nothing there to buy")
        arm, price = self.arm_stock[index]
        if self.gold < price:
            return False
        self.gold -= price
        self.arms.append(ArmInst(arm))
        self.arm_stock.pop(index)
        return True

    def forge_price(self, card: int | None = None, arm: int | None = None) -> int | None:
        """What the forge asks to upgrade the deck's card at ``card`` or temper the arm at ``arm``
        (None when it can't go further)."""
        if card is not None:
            level = self.deck[card].level
            return FORGE_PRICES["card"][level] if level < MAX_LEVEL else None
        if arm is not None:
            a = self.arms[arm]
            return FORGE_PRICES["arm"][min(a.tier, 2) - 1] if not a.top else None
        return None

    def forge(self, card: int | None = None, arm: int | None = None) -> bool:
        """At a forge, pay to upgrade the deck's card at ``card`` or temper the arm at ``arm``
        once; as often as you can pay, until you :meth:`leave`. False if you can't afford it."""
        if self.at is None or self.at.kind != "forge" or self.done_here:
            raise HearthValueError("you're not at a forge")
        if (card is None) == (arm is None):
            raise HearthValueError("the forge works on one card or one arm")
        if card is not None and not 0 <= card < len(self.deck) or arm is not None and not 0 <= arm < len(self.arms):
            raise HearthValueError("there's no such card or arm")
        price = self.forge_price(card, arm)
        if price is None:
            raise HearthValueError("it can't be made any stronger")
        if self.gold < price:
            return False
        self.gold -= price
        if card is not None:
            self.deck[card].level += 1
        else:
            self.arms[arm].tier += 1
        return True

    def buy(self, index: int) -> bool:
        """Buy the card at ``index`` in the shop's :attr:`stock`; False if you can't afford it."""
        if self.at is None or self.at.kind != "shop" or not 0 <= index < len(self.stock):
            raise HearthValueError("there's nothing there to buy")
        card, price = self.stock[index]
        if self.gold < price:
            return False
        self.gold -= price
        self.deck.append(self._inst(card))
        self.stock.pop(index)
        return True

    def remove(self, index: int) -> bool:
        """At a shop, pay to take the deck's card at ``index`` out (the price goes up each time);
        False if you can't afford it."""
        if self.at is None or self.at.kind != "shop" or not 0 <= index < len(self.deck) or len(self.deck) <= 5:
            raise HearthValueError("that card can't be taken out here")
        if self.gold < self.remove_price:
            return False
        self.gold -= self.remove_price
        self.remove_price += 25
        self.deck.pop(index)
        return True

    def leave(self) -> None:
        """Leave a shop, a forge, or a shrine (without taking its gift)."""
        if self.at is None or self.at.kind not in ("shop", "shrine", "forge"):
            raise HearthValueError("there's nothing to leave")
        self.stock, self.arm_stock = [], []
        self.done_here = True

    def shrine(self, upgrade: int | None = None, remove: int | None = None) -> None:
        """At a shrine, for free: upgrade the deck's card at ``upgrade`` or take out the one at
        ``remove``."""
        if self.at is None or self.at.kind != "shrine" or self.done_here:
            raise HearthValueError("you're not at a shrine")
        if (upgrade is None) == (remove is None):
            raise HearthValueError("a shrine upgrades one card or takes one out")
        if upgrade is not None:
            self._upgrade(upgrade)
        else:
            if not 0 <= remove < len(self.deck) or len(self.deck) <= 5:
                raise HearthValueError("that card can't be taken out")
            self.deck.pop(remove)
        self.done_here = True

    # ------------------------------------------------------------------ saving
    def save(self) -> dict[str, Any]:
        """The run as plain data (between places: a battle in progress isn't kept)."""
        return {"seed": self.seed, "floors": self.floors, "hp": self.hp, "max_hp": self.max_hp, "gold": self.gold,
                "deck": [[c.card.key, c.level] for c in self.deck], "arms": [[a.arm.key, a.tier] for a in self.arms],
                "map": [[[n.kind, n.links] for n in floor] for floor in self.map],
                "at": [self.at.floor, self.at.index] if self.at else None, "done": self.done_here or
                self.battle is not None or self.reward is not None, "won": self.won, "fights": self.fights,
                "remove_price": self.remove_price, "rng": _rng_state(self.rng)}

    @classmethod
    def load(cls, catalog: Catalog, data: Mapping[str, Any]) -> "Run":
        """A run from :meth:`save`'s data.

        :raises HearthValueError: if it doesn't fit the catalog
        """
        try:
            run = cls(catalog, data["seed"], data["floors"])
            run.hp, run.max_hp, run.gold = int(data["hp"]), int(data["max_hp"]), int(data["gold"])
            run.deck = []
            for key, level in data["deck"]:
                run.deck.append(run._inst(catalog.cards[key], max(0, min(MAX_LEVEL, int(level)))))
            if "arms" in data:
                run.arms = [ArmInst(catalog.arms[key], max(1, min(len(catalog.arms[key].tiers), int(tier))))
                            for key, tier in data["arms"]]
            run.map = [[Node(f, i, k, list(links)) for i, (k, links) in enumerate(floor)]
                       for f, floor in enumerate(data["map"])]
            if data.get("at"):
                f, i = data["at"]
                run.at = run.map[f][i]
            run.done_here = bool(data.get("done"))
            run.won, run.fights = bool(data.get("won")), int(data.get("fights", 0))
            run.remove_price = int(data.get("remove_price", REMOVE_PRICE))
            if data.get("rng"):
                run.rng.setstate(_rng_from(data["rng"]))
        except (KeyError, TypeError, ValueError, IndexError) as e:
            raise HearthValueError("the saved run doesn't fit this game", hint=str(e)) from e
        return run


def _rng_state(rng: random.Random) -> list:
    version, internal, gauss = rng.getstate()
    return [version, list(internal), gauss]


def _rng_from(data: list) -> tuple:
    version, internal, gauss = data
    return (version, tuple(internal), gauss)
