"""Build new card games declaratively.

A game is described as: who plays, what deck, what gets dealt where, which
*moves* exist (a generator that yields the legal options plus an *effect* that
performs one), and when the game ends. The result is a normal
:class:`~hearthglyph.cards.game.CardGame`, so it immediately works with the
terminal table, the AI, the rules pager and ``play_out`` simulations.

A complete game in ~25 lines::

    from hearthglyph.cards.builder import GameBuilder

    g = (GameBuilder("Higher!", key="higher")
         .players(2, 4)
         .hands(5)
         .stock()
         .pile("table", label="Table", layout="row")
         .rules("Play a card higher than the last one or pick the table up.",
                Objective="Be first to empty your hand."))

    @g.move("play")
    def play(ctx):
        top = ctx.top("table")
        for c in ctx.hand:
            if top is None or c.rank > top.rank:
                yield ctx.option(f"Play {c}", cards=[c])

    @play.effect
    def _(ctx, action):
        ctx.move(action.cards[0], ctx.hand, "table")

    @g.move("pick_up")
    def pick_up(ctx):
        if ctx.top("table"):
            yield ctx.option("Pick up the table")

    @pick_up.effect
    def _(ctx, action):
        ctx.move_all("table", ctx.hand)

    @g.end_when
    def _(ctx):
        return [i for i in ctx.players_idx if not ctx.hand_of(i)]

    higher = g.build()          # a CardGame - register() it to show in the launcher
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Iterator

from .card import Card, Pile, standard_deck
from .game import Action, CardGame, GameState, Player, Rulebook, register as _register


class Ctx:
    """Convenience view of the state handed to move generators and effects."""

    def __init__(self, game: "BuiltGame", state: GameState, kind: str = ""):
        self.game = game
        self.state = state
        self._kind = kind
        self._stay = False
        self._advanced = False

    # -- who / what -------------------------------------------------------
    @property
    def rng(self) -> random.Random:
        """The game's random generator (seeded games are reproducible)."""
        return self.state.rng

    @property
    def data(self) -> dict[str, Any]:
        """Free-form game data dict (``state.data``)."""
        return self.state.data

    @property
    def player(self) -> int:
        """Index of the player to act."""
        return self.state.turn

    @property
    def me(self) -> Player:
        """The player to act."""
        return self.state.current

    @property
    def players(self) -> list[Player]:
        """All players."""
        return self.state.players

    @property
    def players_idx(self) -> range:
        """``range`` over player indexes."""
        return range(len(self.state.players))

    @property
    def opponents(self) -> list[int]:
        """Indexes of every player except the one acting."""
        return [i for i in self.players_idx if i != self.player]

    @property
    def hand(self) -> Pile:
        """The acting player's hand pile."""
        return self.state.hand()

    def hand_of(self, i: int) -> Pile:
        """Player ``i``'s hand pile."""
        return self.state.hand(i)

    def pile(self, name: "str | Pile") -> Pile:
        """A pile by name (a Pile passes through)."""
        return name if isinstance(name, Pile) else self.state.piles[name]

    def top(self, name: str) -> Card | None:
        """Top card of a pile (or None)."""
        return self.pile(name).top

    # -- building options ---------------------------------------------------
    def option(self, label: str, *, cards: Iterable[Card] = (), source: str | None = None,
               target: str | None = None, value: Any = None, hint: str = "",
               hotkey: str | None = None) -> Action:
        """Build an Action for the current move (yield these from a move generator)."""
        return Action(self._kind, label, tuple(cards), source, target, value, hotkey, hint)

    # -- doing things ---------------------------------------------------------
    def move(self, card: Card, src: "str | Pile", dst: "str | Pile", face_up: bool | None = None) -> Card:
        """Move ``card`` from one pile to another."""
        s, d = self.pile(src), self.pile(dst)
        s.remove(card)
        d.push(card, face_up)
        return card

    def move_top(self, src: "str | Pile", dst: "str | Pile", n: int = 1, face_up: bool | None = None) -> list[Card]:
        """Move the top ``n`` cards from one pile to another."""
        return self.pile(src).draw_to(self.pile(dst), n, face_up)

    def move_all(self, src: "str | Pile", dst: "str | Pile", face_up: bool | None = None) -> list[Card]:
        """Move every card from one pile to another."""
        s, d = self.pile(src), self.pile(dst)
        moved = list(s.cards)
        s.clear()
        d.extend(moved, face_up)
        return moved

    def draw(self, n: int = 1, src: str = "stock", dst: "str | Pile | None" = None) -> list[Card]:
        """Draw cards (into the current hand by default), recycling if configured."""
        dst_pile = self.hand if dst is None else self.pile(dst)
        out = []
        for _ in range(n):
            if not self.pile(src).cards and not self.game._recycle_into(self.state, src):
                break
            out += self.pile(src).draw_to(dst_pile, 1)
        return out

    def shuffle(self, pile: str) -> None:
        """Shuffle a pile."""
        self.pile(pile).shuffle(self.rng)

    def say(self, text: str) -> None:
        """Add a line to the game log."""
        self.state.say(text)

    def does(self, verb: str, player: int | None = None) -> str:
        """``"You play"`` / ``"Ash plays"`` - subject and verb that agree."""
        p = self.state.players[self.player if player is None else player]
        if p.name == "You":
            return f"You {verb}"
        third = verb + ("es" if verb.endswith(("s", "sh", "ch", "x")) else "s")
        if " " in verb:
            head, rest = verb.split(" ", 1)
            third = (head + ("es" if head.endswith(("s", "sh", "ch", "x")) else "s")) + " " + rest
        return f"{p.name} {third}"

    def stay(self) -> None:
        """Keep the turn (the same player acts again)."""
        self._stay = True

    def next(self, step: int = 1) -> None:
        """Advance the turn yourself (e.g. skip a player) instead of the default +1."""
        self.state.next_turn(step)
        self._advanced = True

    def give_turn(self, player: int) -> None:
        """Make ``player`` act next."""
        self.state.turn = player
        self._advanced = True

    def end(self, winners: "Iterable[int] | int", message: str | None = None) -> None:
        """Finish the game with these winner index(es)."""
        self.state.finish([winners] if isinstance(winners, int) else winners, message)

    def score(self, player: int, points: int) -> None:
        """Add points to a player's score."""
        self.state.players[player].score += points


@dataclass
class MoveDef:
    kind: str
    label: str
    options: Callable[[Ctx], Iterator[Action]]
    effect_fn: Callable[[Ctx, Action], None] | None = None

    def effect(self, fn: Callable[[Ctx, Action], None]) -> Callable[[Ctx, Action], None]:
        self.effect_fn = fn
        return fn


@dataclass
class PileSpec:
    name: str
    label: str | None
    layout: str
    area: str
    face_up: bool


@dataclass
class BuildSpec:
    name: str
    key: str
    min_players: int = 2
    max_players: int = 4
    default_players: int = 2
    deck: Callable[[], list[Card]] = standard_deck
    hand_size: int | Callable[[int], int] = 0
    hand_layout: str = "fan"
    hand_private: bool = True
    hand_sort: bool = True
    deal_face_up: bool = True
    piles: list[PileSpec] = field(default_factory=list)
    stock_name: str | None = None
    stock_layout: str = "stack"
    flips: list[tuple[str, str, int]] = field(default_factory=list)
    recycle: tuple[str, str, int] | None = None
    setup_hooks: list[Callable[[Ctx], None]] = field(default_factory=list)
    moves: list[MoveDef] = field(default_factory=list)
    end_fn: Callable[[Ctx], Any] | None = None
    ai_fn: Callable[[Ctx, list[Action]], Action] | None = None
    status_fn: Callable[[Ctx, int], list[str]] | None = None
    status_replace: bool = False
    rulebook: Rulebook | None = None
    deal_all: bool = False


class GameBuilder:
    """Describe a card game declaratively and ``build()`` it into a CardGame."""
    def __init__(self, name: str, key: str | None = None):
        self.spec = BuildSpec(name, key or name.lower().replace(" ", "_"))
        self.spec.rulebook = Rulebook(name, "")

    # -- structure -------------------------------------------------------------
    def players(self, lo: int, hi: int | None = None, default: int | None = None) -> "GameBuilder":
        """Allowed player counts (and the default)."""
        self.spec.min_players, self.spec.max_players = lo, hi or lo
        self.spec.default_players = default or lo
        return self

    def deck(self, factory: "Callable[[], list[Card]] | list[Card]") -> "GameBuilder":
        """The deck: a factory returning cards, or a list of cards."""
        self.spec.deck = factory if callable(factory) else (lambda f=list(factory): list(f))
        return self

    def hands(self, size: "int | Callable[[int], int] | str", layout: str = "fan", private: bool = True,
              sort: bool = True, face_up: bool = True) -> "GameBuilder":
        """Deal ``size`` cards to each player (``"all"`` deals the whole deck out;
        a callable gets the player count)."""
        if size == "all":
            self.spec.deal_all = True
            size = 0
        self.spec.hand_size = size  # type: ignore[assignment]
        self.spec.hand_layout, self.spec.hand_private, self.spec.hand_sort = layout, private, sort
        self.spec.deal_face_up = face_up
        return self

    def pile(self, name: str, label: str | None = None, layout: str = "stack", area: str = "middle",
             face_up: bool = True) -> "GameBuilder":
        """Declare a shared pile with a layout (row, fan, stack, cascade, hidden, mini) and area."""
        self.spec.piles.append(PileSpec(name, label, layout, area, face_up))
        return self

    def stock(self, name: str = "stock", label: str = "Stock", layout: str = "stack") -> "GameBuilder":
        """The undealt remainder of the deck, face down."""
        self.spec.stock_name = name
        self.spec.stock_layout = layout
        self.spec.piles.insert(0, PileSpec(name, label, layout, "middle", False))
        return self

    def flip(self, src: str = "stock", dst: str = "discard", n: int = 1) -> "GameBuilder":
        """At setup, turn ``n`` cards from ``src`` face up onto ``dst``."""
        self.spec.flips.append((src, dst, n))
        return self

    def recycle(self, src: str = "discard", into: str = "stock", keep_top: int = 1) -> "GameBuilder":
        """When ``into`` runs dry, shuffle ``src`` (minus its top cards) back into it."""
        self.spec.recycle = (src, into, keep_top)
        return self

    # -- documentation ------------------------------------------------------------
    def rules(self, summary: str, players: str = "", controls: str = "",
              glossary: dict[str, str] | None = None, **sections: str) -> "GameBuilder":
        """Write the rulebook: a summary plus sections as keyword arguments."""
        rb = self.spec.rulebook
        assert rb is not None
        rb.summary = summary
        rb.players = players or f"{self.spec.min_players}–{self.spec.max_players}"
        rb.controls = controls
        rb.glossary.update(glossary or {})
        for heading, body in sections.items():
            rb.section(heading.replace("_", " "), body)
        return self

    def section(self, heading: str, body: str) -> "GameBuilder":
        """Add one rulebook section."""
        assert self.spec.rulebook is not None
        self.spec.rulebook.section(heading, body)
        return self

    # -- behaviour (decorators) ---------------------------------------------------
    def on_setup(self, fn: Callable[[Ctx], None]) -> Callable[[Ctx], None]:
        """Decorator: extra setup ``fn(ctx)`` after dealing."""
        self.spec.setup_hooks.append(fn)
        return fn

    def move(self, kind: str, label: str | None = None) -> Callable[[Callable[[Ctx], Iterator[Action]]], MoveDef]:
        """Decorator: a move generator ``fn(ctx)`` yielding legal options; add ``.effect``."""
        def deco(fn: Callable[[Ctx], Iterator[Action]]) -> MoveDef:
            md = MoveDef(kind, label or kind.replace("_", " ").title(), fn)
            self.spec.moves.append(md)
            return md
        return deco

    def end_when(self, fn: Callable[[Ctx], Any]) -> Callable[[Ctx], Any]:
        """``fn(ctx)`` returns winner index(es) when the game is over, else None/[]"""
        self.spec.end_fn = fn
        return fn

    def ai(self, fn: Callable[[Ctx, list[Action]], Action]) -> Callable:
        """Decorator: computer play ``fn(ctx, actions) -> action``."""
        self.spec.ai_fn = fn
        return fn

    def status(self, fn: Callable[[Ctx, int], list[str]] | None = None, *, replace: bool = False):
        """Side-panel markup lines: ``fn(ctx, viewer)``. Added below the player list, or
        used instead of it with ``@g.status(replace=True)``."""
        def deco(f):
            self.spec.status_fn = f
            self.spec.status_replace = replace
            return f
        return deco(fn) if fn is not None else deco

    def build(self, register: bool = False) -> "BuiltGame":
        """Create the CardGame (``register=True`` adds it to the launcher)."""
        game = BuiltGame(self.spec)
        if register:
            _register(game)
        return game


class BuiltGame(CardGame):
    def __init__(self, spec: BuildSpec):
        self.spec = spec
        self.name = spec.name
        self.key = spec.key
        self.rulebook = spec.rulebook or Rulebook(spec.name, "")
        self.min_players, self.max_players = spec.min_players, spec.max_players
        self.default_players = spec.default_players
        self._moves = {m.kind: m for m in spec.moves}

    def setup(self, players: list[Player], rng: random.Random) -> GameState:
        sp = self.spec
        st = GameState(players=players, rng=rng)
        for i in range(len(players)):
            st.add_pile(Pile(f"hand{i}", layout=sp.hand_layout, area="auto", owner=i,
                             private=sp.hand_private, label=players[i].name, default_face=sp.deal_face_up))
        for ps in sp.piles:
            st.add_pile(Pile(ps.name, layout=ps.layout, area=ps.area, label=ps.label, default_face=ps.face_up))
        deck = Pile("_deck", sp.deck(), default_face=False, layout="none")
        deck.shuffle(rng)
        n = len(players)
        size = sp.hand_size(n) if callable(sp.hand_size) else sp.hand_size
        if sp.deal_all:
            i = 0
            while deck.cards:
                deck.draw_to(st.hand(i % n), 1, sp.deal_face_up)
                i += 1
        else:
            for _ in range(size):
                for i in range(n):
                    deck.draw_to(st.hand(i), 1, sp.deal_face_up)
        if sp.stock_name:
            deck.draw_to(st.piles[sp.stock_name], len(deck), False)
        if sp.hand_sort:
            for i in range(n):
                st.hand(i).sort()
        for src, dst, k in sp.flips:
            st.piles[src].draw_to(st.piles[dst], k, True)
        for hook in sp.setup_hooks:
            hook(Ctx(self, st))
        return st

    def _recycle_into(self, state: GameState, pile: str) -> bool:
        rc = self.spec.recycle
        if not rc or rc[1] != pile:
            return False
        src, into, keep = rc
        s = state.piles[src]
        if len(s) <= keep:
            return False
        moving = s.cards[: len(s) - keep]
        keep_cards = s.take(keep)
        s.clear()
        s.extend([c for c, _ in keep_cards], True)
        dst = state.piles[into]
        dst.extend(moving, False)
        dst.shuffle(state.rng)
        state.say("Reshuffled the discards into the stock.")
        return True

    def actions(self, state: GameState) -> list[Action]:
        if state.over:
            return []
        out: list[Action] = []
        for md in self.spec.moves:
            ctx = Ctx(self, state, md.kind)
            out.extend(md.options(ctx) or ())
        if not out:
            out.append(Action("_pass", "Pass (no legal move)"))
        return out

    def apply(self, state: GameState, action: Action) -> None:
        ctx = Ctx(self, state, action.kind)
        md = self._moves.get(action.kind)
        if md and md.effect_fn:
            md.effect_fn(ctx, action)
        elif action.kind == "_pass":
            state.say(("You pass." if state.current.name == "You" else f"{state.current.name} passes."))
        if not state.over and self.spec.end_fn:
            res = self.spec.end_fn(ctx)
            if res is not None and res != []:
                state.finish([res] if isinstance(res, int) else res)
        if not state.over and not ctx._stay and not ctx._advanced:
            state.next_turn()

    def ai(self, state: GameState) -> Action:
        acts = self.actions(state)
        if self.spec.ai_fn:
            return self.spec.ai_fn(Ctx(self, state), acts)
        good = [a for a in acts if a.kind not in ("draw", "pass", "_pass")]
        return state.rng.choice(good or acts)

    def view(self, state: GameState, viewer: int):
        v = super().view(state, viewer)
        if self.spec.status_fn:
            extra = self.spec.status_fn(Ctx(self, state), viewer)
            v.status = extra if self.spec.status_replace else v.status + extra
        return v
