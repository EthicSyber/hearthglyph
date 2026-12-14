"""Klondike solitaire (draw 1 or draw 3)."""
from __future__ import annotations

import random

from ..card import Card, Pile, Rank, SUITS, standard_deck
from ..game import Action, CardGame, GameState, Player, Rulebook, TableView, Zone

RULES = Rulebook(
    "Klondike Solitaire",
    "The classic patience game. Build all four suits up from Ace to King on the foundations.",
    players="1",
).section("Layout", """
    - [bold]Tableau[/]: seven columns. Column 1 has one card, column 7 has seven; only the top card of each starts face up.
    - [bold]Stock[/]: the rest of the deck, face down.
    - [bold]Waste[/]: cards turned over from the stock. Only its top card is playable.
    - [bold]Foundations[/]: four piles, one per suit, built up A, 2, 3 … K.
""").section("Moves", """
    - Turn cards from the stock to the waste (one at a time, or three in Draw 3 mode). When the stock is empty you may turn the waste back over to make a new stock.
    - Move the top waste card, or the top card of a column, onto a foundation if it is the next card of that suit.
    - Build down in the tableau in [bold]alternating colours[/]: a red 7 can go on a black 8.
    - Move any face-up sequence (a run) from one column to another, as long as its first card fits.
    - Only a [bold]King[/] (or a run starting with a King) may fill an empty column.
    - When a face-down card is uncovered it is turned face up automatically.
    - Cards may also be taken back from a foundation onto the tableau if they fit.
""").section("Winning", """
    The game is won when all 52 cards are on the foundations. When the stock and waste are empty and every
    tableau card is face up, [bold]Auto-complete[/] finishes the game for you.
""").section("Tips", """
    - Prefer moves that turn over face-down cards, especially in the longest columns.
    - Don't empty a column unless you have a King ready to fill it.
    - Don't rush low cards to the foundations if you may need them to hold a run in the tableau.
""")


def _fits_tableau(card: Card, onto: Card | None) -> bool:
    if onto is None:
        return card.rank == Rank.KING
    return card.is_red != onto.is_red and int(card.rank) == int(onto.rank) - 1  # type: ignore[arg-type]


def _fits_foundation(card: Card, pile: Pile) -> bool:
    """Foundation ``found{i}`` holds suit ``SUITS[i]`` only."""
    if card.suit != SUITS[int(pile.name[-1])]:
        return False
    top = pile.top
    if top is None:
        return card.rank == Rank.ACE
    return int(card.rank) == int(top.rank) + 1  # type: ignore[arg-type]


class Klondike(CardGame):
    name = "Klondike (Draw 1)"
    key = "klondike"
    rulebook = RULES
    min_players = max_players = default_players = 1
    ai_delay = 0.25

    def __init__(self, draw: int = 1):
        self.draw_count = draw
        if draw != 1:
            self.name, self.key = f"Klondike (Draw {draw})", f"klondike{draw}"

    def setup(self, players: list[Player], rng: random.Random) -> GameState:
        st = GameState(players=players[:1], rng=rng)
        stock = st.add_pile(Pile("stock", layout="hidden", area="top", label="Stock", default_face=False))
        st.add_pile(Pile("waste", layout="spread", area="top", label="Waste"))
        for i in range(4):
            st.add_pile(Pile(f"found{i}", layout="stack", area="top", label=f"{SUITS[i].symbol}"))
        for i in range(7):
            st.add_pile(Pile(f"tab{i}", layout="cascade", area="middle", label=f"T{i + 1}"))
        stock.extend(standard_deck(), False)
        stock.shuffle(rng)
        for i in range(7):
            for j in range(i + 1):
                stock.draw_to(st.pile(f"tab{i}"), 1, j == i)
        st.data.update(moves=0, passes=0, idle=0)
        st.say(f"Draw {self.draw_count}. Good luck!")
        return st

    # -------------------------------------------------------------- actions
    def actions(self, st: GameState) -> list[Action]:
        if st.over:
            return []
        acts: list[Action] = []
        waste = st.pile("waste")
        founds = [st.pile(f"found{i}") for i in range(4)]
        tabs = [st.pile(f"tab{i}") for i in range(7)]
        if self._can_autocomplete(st):
            acts.append(Action("auto", "Auto-complete ✨", hotkey="a"))
        # to foundation
        if waste.top:
            for f in founds:
                if _fits_foundation(waste.top, f):
                    acts.append(Action("move", f"{waste.top} waste → foundation", (waste.top,), "waste", f.name))
                    break
        for i, t in enumerate(tabs):
            if t.top and t.top_face_up:
                for f in founds:
                    if _fits_foundation(t.top, f):
                        acts.append(Action("move", f"{t.top} T{i + 1} → foundation", (t.top,), t.name, f.name))
                        break
        # runs between columns (prefer ones that uncover a face-down card)
        runs = []
        for i, t in enumerate(tabs):
            first_up = next((k for k, f in enumerate(t.face_up) if f), None)
            if first_up is None:
                continue
            for k in range(first_up, len(t)):
                card = t.cards[k]
                for j, dst in enumerate(tabs):
                    if i == j or not _fits_tableau(card, dst.top):
                        continue
                    if dst.top is None and k == 0:
                        continue  # king already at the bottom of a column: pointless
                    n = len(t) - k
                    reveals = k == first_up and k > 0
                    label = f"{card}{f'+{n - 1}' if n > 1 else ''} T{i + 1} → T{j + 1}"
                    runs.append((not reveals, k != first_up, Action("move", label, tuple(t.cards[k:]), t.name, dst.name,
                                                                     value=n, hint="reveals" if reveals else "")))
        acts += [a for *_, a in sorted(runs, key=lambda r: (r[0], r[1]))]
        if waste.top:
            for j, dst in enumerate(tabs):
                if _fits_tableau(waste.top, dst.top):
                    acts.append(Action("move", f"{waste.top} waste → T{j + 1}", (waste.top,), "waste", dst.name))
        stock = st.pile("stock")
        if stock.cards:
            acts.append(Action("draw", f"Draw {self.draw_count} from stock", hotkey="d", hint="d"))
        elif waste.cards:
            acts.append(Action("recycle", "Turn the waste over", hotkey="d", hint="d"))
        for f in founds:
            if f.top:
                for j, dst in enumerate(tabs):
                    if _fits_tableau(f.top, dst.top) and dst.top is not None:
                        acts.append(Action("move", f"{f.top} foundation → T{j + 1}", (f.top,), f.name, dst.name))
        acts.append(Action("resign", "Give up", hint=""))
        return acts

    def _can_autocomplete(self, st: GameState) -> bool:
        if st.pile("stock").cards or st.pile("waste").cards:
            return False
        return all(all(st.pile(f"tab{i}").face_up) for i in range(7))

    def apply(self, st: GameState, a: Action) -> None:
        d = st.data
        if a.kind == "draw":
            st.pile("stock").draw_to(st.pile("waste"), self.draw_count, True)
            d["idle"] += 1
        elif a.kind == "recycle":
            waste = st.pile("waste")
            cards = list(reversed(waste.clear()))
            st.pile("stock").extend(cards, False)
            d["passes"] += 1
            d["idle"] += 1
            st.say("Waste turned over.")
        elif a.kind == "move":
            src, dst = st.pile(a.source), st.pile(a.target)
            n = a.value or 1
            moved = src.take(n)
            dst.extend([c for c, _ in moved], True)
            if src.name.startswith("tab") and src.cards and not src.top_face_up:
                src.flip_top(True)
            d["moves"] += 1
            d["idle"] = 0
            st.message = a.label
        elif a.kind == "auto":
            self._autocomplete(st)
        elif a.kind == "resign":
            st.finish([], "You gave up. The cards win this time.")
            return
        if all(len(st.pile(f"found{i}")) == 13 for i in range(4)):
            st.finish([0], f"You won in {d['moves']} moves!")

    def _autocomplete(self, st: GameState) -> None:
        progress = True
        while progress:
            progress = False
            for i in range(7):
                t = st.pile(f"tab{i}")
                if not t.top:
                    continue
                for j in range(4):
                    f = st.pile(f"found{j}")
                    if _fits_foundation(t.top, f):
                        t.draw_to(f, 1, True)
                        st.data["moves"] += 1
                        progress = True
                        break

    def ai(self, st: GameState) -> Action:
        acts = self.actions(st)
        if st.data["idle"] > len(st.pile("stock")) + len(st.pile("waste")) + 2:
            return acts[-1]  # cycled the whole stock without progress: give up
        for a in acts:
            if a.kind == "auto":
                return a
        for a in acts:
            if a.kind == "move" and a.target.startswith("found"):
                return a
        for a in acts:
            if a.kind == "move" and a.hint == "reveals":
                return a
        for a in acts:
            if a.kind == "move" and a.source == "waste":
                return a
        for a in acts:
            if a.kind in ("draw", "recycle"):
                return a
        return acts[-1]

    def view(self, st: GameState, viewer: int) -> TableView:
        zones = []
        for p in sorted(st.piles.values(), key=lambda p: p.order):
            note = ""
            if p.name == "stock":
                note = str(len(p))
            cards = p.visible(viewer)
            if p.name == "waste":
                cards = cards[-(3 if self.draw_count == 3 else 1):]
            zones.append(Zone(p.name, p.title, cards, p.layout, p.area, note=note, order=p.order))
        d = st.data
        found = sum(len(st.pile(f"found{i}")) for i in range(4))
        status = [f"[bold]Foundations[/] {found}/52", f"[dim]Moves[/] {d['moves']}   [dim]Passes[/] {d['passes']}",
                  f"[dim]Mode[/]  Draw {self.draw_count}"]
        return TableView(self.name, zones, status)
