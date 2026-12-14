"""FreeCell - the solitaire where every card is face up and skill decides almost every deal."""
from __future__ import annotations

import random

from ..card import Card, Pile, Rank, SUITS, standard_deck
from ..game import Action, CardGame, GameState, Player, Rulebook, TableView

RULES = Rulebook(
    "FreeCell",
    "A solitaire with no hidden cards: plan ahead, use the four free cells wisely, and build every "
    "suit from Ace to King on the foundations.",
    players="1",
).section("Layout", """
    - [bold]Tableau[/]: all 52 cards dealt face up into eight columns (four of seven cards, four of six).
    - [bold]Free cells[/]: four spaces that each hold any one card.
    - [bold]Foundations[/]: four piles built up by suit from Ace to King.
""").section("Moves", """
    - Move the top card of a column, or a card from a free cell:
      to a free cell; to a foundation (next card of its suit); or onto a column, building
      [bold]down in alternating colours[/] (a red 9 on a black 10).
    - Any card may go into an empty column.
    - Moving several cards at once is allowed when you have room to do it one at a time:
      a run of up to [bold](free cells + 1) × 2^(empty columns)[/] cards can move together
      (half that when the destination is itself an empty column).
""").section("Winning", """
    Move all 52 cards to the foundations. Almost every deal can be won; [bold]Auto-finish[/] appears
    once the rest is a formality.
""").section("Tips", """
    - Free cells are precious — every card parked there shrinks the runs you can move.
    - Empty columns are worth even more than free cells.
    - Free the Aces and 2s early; look several moves ahead before committing.
""")


def _fits(card: Card, onto: Card | None) -> bool:
    return onto is None or (card.is_red != onto.is_red and int(card.rank) == int(onto.rank) - 1)


def _found_ok(card: Card, pile: Pile) -> bool:
    """Foundation ``found{i}`` holds suit ``SUITS[i]`` only."""
    if card.suit != SUITS[int(pile.name[-1])]:
        return False
    top = pile.top
    return card.rank == Rank.ACE if top is None else int(card.rank) == int(top.rank) + 1


class FreeCell(CardGame):
    name = "FreeCell"
    key = "freecell"
    rulebook = RULES
    min_players = max_players = default_players = 1
    ai_delay = 0.2

    def setup(self, players: list[Player], rng: random.Random) -> GameState:
        st = GameState(players=players[:1], rng=rng)
        for i in range(4):
            st.add_pile(Pile(f"cell{i}", layout="stack", area="top", label=f"Cell {i + 1}"))
        for i in range(4):
            st.add_pile(Pile(f"found{i}", layout="stack", area="top", label=SUITS[i].symbol))
        for i in range(8):
            st.add_pile(Pile(f"tab{i}", layout="cascade", area="middle", label=f"T{i + 1}"))
        deck = standard_deck()
        rng.shuffle(deck)
        for k, c in enumerate(deck):
            st.pile(f"tab{k % 8}").push(c, True)
        st.data.update(moves=0, history=[])
        st.say("All cards face up. Plan ahead!")
        return st

    def _cells(self, st):
        return [st.pile(f"cell{i}") for i in range(4)]

    def _tabs(self, st):
        return [st.pile(f"tab{i}") for i in range(8)]

    def _founds(self, st):
        return [st.pile(f"found{i}") for i in range(4)]

    def capacity(self, st: GameState, to_empty: bool) -> int:
        free = sum(1 for c in self._cells(st) if not c.cards)
        empty = sum(1 for t in self._tabs(st) if not t.cards) - (1 if to_empty else 0)
        return (free + 1) * (2 ** max(0, empty))

    def _run_start(self, t: Pile) -> int:
        k = len(t) - 1
        while k > 0 and _fits(t.cards[k], t.cards[k - 1]):
            k -= 1
        return k

    def actions(self, st: GameState) -> list[Action]:
        if st.over:
            return []
        acts: list[Action] = []
        cells, tabs, founds = self._cells(st), self._tabs(st), self._founds(st)
        if self._safe_auto(st, dry=True):
            acts.append(Action("auto", "Auto-finish ✨" if self._all_ordered(st) else "Send safe cards home",
                               hotkey="a", hint="a"))
        sources = [(p, f"C{i + 1}") for i, p in enumerate(cells)] + [(p, f"T{i + 1}") for i, p in enumerate(tabs)]
        for p, lab in sources:
            if p.top is not None:
                for f in founds:
                    if _found_ok(p.top, f):
                        acts.append(Action("move", f"{p.top} {lab} → home", (p.top,), p.name, f.name, 1))
                        break
        for i, t in enumerate(tabs):
            if not t.cards:
                continue
            start = self._run_start(t)
            for j, dst in enumerate(tabs):
                if i == j:
                    continue
                cap = self.capacity(st, dst.top is None)
                for k in range(start, len(t)):
                    n = len(t) - k
                    if n > cap or not _fits(t.cards[k], dst.top):
                        continue
                    if dst.top is None and k == 0:
                        continue  # moving a whole column into an empty one is pointless
                    label = f"{t.cards[k]}{f'+{n - 1}' if n > 1 else ''} T{i + 1} → T{j + 1}"
                    acts.append(Action("move", label, tuple(t.cards[k:]), t.name, dst.name, n))
                    if dst.top is None:
                        break  # one entry per empty target is enough
        for i, c in enumerate(cells):
            if c.top is not None:
                for j, dst in enumerate(tabs):
                    if _fits(c.top, dst.top):
                        acts.append(Action("move", f"{c.top} C{i + 1} → T{j + 1}", (c.top,), c.name, dst.name, 1))
        free = next((c for c in cells if not c.cards), None)
        if free is not None:
            for i, t in enumerate(tabs):
                if t.top is not None:
                    acts.append(Action("move", f"{t.top} T{i + 1} → cell", (t.top,), t.name, free.name, 1))
        if st.data["history"]:
            acts.append(Action("undo", "Undo", hotkey="u", hint="u"))
        acts.append(Action("resign", "Give up"))
        return acts

    def _snapshot(self, st: GameState):
        return [(p.name, list(p.cards)) for p in st.piles.values()]

    def _restore(self, st: GameState, snap) -> None:
        for name, cards in snap:
            p = st.pile(name)
            p.cards = list(cards)
            p.face_up = [True] * len(cards)

    def apply(self, st: GameState, a: Action) -> None:
        d = st.data
        if a.kind == "undo":
            self._restore(st, d["history"].pop())
            d["moves"] += 1
            st.message = "Undone."
            return
        if a.kind == "resign":
            st.finish([], "You gave up on this deal.")
            return
        d["history"].append(self._snapshot(st))
        if len(d["history"]) > 200:
            d["history"].pop(0)
        if a.kind == "auto":
            self._safe_auto(st)
        else:
            src, dst = st.pile(a.source), st.pile(a.target)
            dst.extend([c for c, _ in src.take(a.value or 1)], True)
            d["moves"] += 1
            st.message = a.label
        if all(len(f) == 13 for f in self._founds(st)):
            st.finish([0], f"Solved in {d['moves']} moves!")

    def _all_ordered(self, st: GameState) -> bool:
        return all(self._run_start(t) == 0 or not t.cards for t in self._tabs(st))

    def _safe_auto(self, st: GameState, dry: bool = False) -> bool:
        """Move cards home while it can't hurt: a card is safe when both opposite-colour
        cards one rank lower are already home (or everything is in order)."""
        founds = self._founds(st)
        ordered = self._all_ordered(st)
        moved = False
        progress = True
        while progress:
            progress = False
            for p in self._cells(st) + self._tabs(st):
                c = p.top
                if c is None:
                    continue
                f = next((f for f in founds if _found_ok(c, f)), None)
                if f is None:
                    continue
                low = int(c.rank) - 1
                safe = ordered or c.rank <= Rank.TWO or all(
                    len(ff) >= low for ff, s in zip(founds, SUITS) if s.is_red != c.is_red)
                if safe:
                    if dry:
                        return True
                    p.draw_to(f, 1, True)
                    st.data["moves"] += 1
                    moved = progress = True
        return moved

    def ai(self, st: GameState) -> Action:
        acts = [a for a in self.actions(st) if a.kind != "undo"]
        if st.data["moves"] > 400:
            return acts[-1]
        for a in acts:
            if a.kind == "auto":
                return a
        for a in acts:
            if a.kind == "move" and a.target.startswith("found"):
                return a
        tab_moves = [a for a in acts if a.kind == "move" and a.source.startswith("tab") and a.target.startswith("tab")
                     and st.pile(a.target).top is not None]
        if tab_moves:
            return st.rng.choice(tab_moves)
        cell_back = [a for a in acts if a.kind == "move" and a.source.startswith("cell")]
        if cell_back:
            return cell_back[0]
        to_cell = [a for a in acts if a.kind == "move" and a.target.startswith("cell")]
        if to_cell and st.rng.random() < 0.7:
            return st.rng.choice(to_cell)
        return acts[-1]

    def view(self, st: GameState, viewer: int) -> TableView:
        v = super().view(st, viewer)
        found = sum(len(f) for f in self._founds(st))
        free = sum(1 for c in self._cells(st) if not c.cards)
        v.status = [f"[bold]Home[/] {found}/52", f"[dim]Moves[/] {st.data['moves']}",
                    f"[dim]Free cells[/] {free}", f"[dim]Max run[/] {self.capacity(st, False)} cards"]
        for z in v.zones:
            if z.name.startswith("cell") or z.name.startswith("found"):
                z.note = ""
        return v
