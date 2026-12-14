import pytest

from hearthglyph.cards import REGISTRY, GameBuilder, cards
from hearthglyph.cards.evaluate import best_hand, blackjack_total, jacks_or_better, rank5
from hearthglyph.cards.games.blackjack import Blackjack
from hearthglyph.cards.ui import TableScene
from hearthglyph.term import App


def test_blackjack_aces_are_soft():
    assert blackjack_total(cards("As Ad")) == (12, True)        # one ace drops to 1
    assert blackjack_total(cards("As Ad 9c")) == (21, True)
    assert blackjack_total(cards("Ks 7d As")) == (18, False)
    assert blackjack_total(cards("Ks Qd 5c")) == (25, False)


def test_poker_ranks():
    assert rank5(cards("As Ks Qs Js 10s")).name == "Royal Flush"
    assert rank5(cards("Ah 2d 3c 4s 5h")).tiebreak == (5,)       # the wheel
    assert rank5(cards("2h 2d 3c 3s 5h")) > rank5(cards("Ah Ad Kc Qs 5h"))
    assert rank5(cards("Kh Kd Kc 2s 2h")).name == "Full House"
    assert best_hand(cards("As Ad Ac Kd Ks 2c 3h"))[0].name == "Full House"
    assert jacks_or_better(cards("Jh Jd 3c 7s 9h")) == "Jacks or Better"
    assert jacks_or_better(cards("10h 10d 3c 7s 9h")) is None


@pytest.mark.parametrize("key", sorted(REGISTRY))
def test_every_game_finishes_under_ai(key):
    g = REGISTRY[key]
    if hasattr(g, "sims"):
        g.sims = 15  # keep the poker AI quick in tests
    for seed in range(8):
        st = g.new_game(g.make_players("You", g.default_players - 1), seed)
        for p in st.players:
            p.is_human = False
        g.play_out(st, 50_000)
        assert st.over


@pytest.mark.parametrize("key", sorted(REGISTRY))
def test_every_game_renders(key):
    app = App(TableScene(REGISTRY[key], seed=1), headless=(100, 32))
    out = app.step()
    assert REGISTRY[key].rulebook.title.split()[0] in out or REGISTRY[key].name.split()[0] in out


def test_blackjack_split_and_double_flow():
    bj = Blackjack()
    st = bj.new_game(seed=0)
    bj.apply(st, next(a for a in bj.actions(st) if a.kind == "bet"))
    assert st.phase in ("play", "insurance", "result")
    assert st.players[0].chips < 500 or st.phase == "result"


def test_builder_minimal_game():
    g = (GameBuilder("Snap", key="snap_test").players(2).hands(3).stock()
         .pile("table", layout="row").rules("Play cards."))

    @g.move("play")
    def play(ctx):
        for c in ctx.hand:
            yield ctx.option(f"Play {c}", cards=[c])

    @play.effect
    def _(ctx, a):
        ctx.move(a.cards[0], ctx.hand, "table")

    @g.end_when
    def _(ctx):
        return [i for i in ctx.players_idx if not ctx.hand_of(i).cards] or None

    game = g.build()
    st = game.new_game(seed=3)
    for p in st.players:
        p.is_human = False
    game.play_out(st)
    assert st.over and st.winners == [0]
    assert "Play cards." in game.rulebook.to_text()


def test_rulebooks_are_complete():
    for g in REGISTRY.values():
        text = g.rulebook.to_text()
        assert len(text) > 200 and g.rulebook.sections, g.key


def test_holdem_conserves_chips_and_finishes():
    from hearthglyph.cards.games import TexasHoldem
    g = TexasHoldem(sims=15)
    for seed in range(6):
        st = g.new_game(g.make_players("You", 3), seed)
        for p in st.players:
            p.is_human = False
        total = sum(p.chips for p in st.players) + g.pot(st)   # blinds are already posted
        for _ in range(20_000):
            if st.over:
                break
            g.apply(st, g.ai(st))
            live_pot = g.pot(st) if st.phase == "betting" and not st.over else 0
            assert sum(p.chips for p in st.players) + live_pot == total
        assert st.over


def test_side_pots():
    from hearthglyph.cards.games import TexasHoldem
    from hearthglyph.cards.game import Player
    g = TexasHoldem()
    st = g.new_game([Player("A"), Player("B"), Player("C")], 1)
    seats = g.seats(st)
    # A all-in for 100 with the best hand, B and C put in 300 each; B beats C
    for i, amt in enumerate((100, 300, 300)):
        seats[i] = type(seats[i])(committed=amt)
        st.players[i].chips = 0 if i == 0 else 700
    st.pile("board").clear()
    st.pile("board").extend(cards("2c 7d 9h Js 3s"), True)
    for i, hole in enumerate(("Ah As", "Kh Ks", "Qh Qd")):
        st.pile(f"hand{i}").clear()
        st.pile(f"hand{i}").extend(cards(hole), True)
    g._showdown(st)
    assert st.players[0].chips == 300      # main pot: 3 x 100
    assert st.players[1].chips == 700 + 400  # side pot: 2 x 200
    assert st.players[2].chips == 700


def test_hearts_hands_score_26():
    from hearthglyph.cards.games import Hearts
    h = Hearts()
    for seed in range(5):
        st = h.new_game(h.make_players("You", 3), seed)
        for p in st.players:
            p.is_human = False
        while not st.over:
            before, hand_no = [p.score for p in st.players], st.data["hand_no"]
            h.apply(st, h.ai(st))
            if st.data["hand_no"] != hand_no or st.over:
                assert sum(p.score - b for p, b in zip(st.players, before)) in (26, 78)


def test_foundations_are_suit_specific():
    from hearthglyph.cards.games.klondike import _fits_foundation
    from hearthglyph.cards.card import Pile
    assert _fits_foundation(cards("As")[0], Pile("found0"))       # found0 = spades
    assert not _fits_foundation(cards("Ah")[0], Pile("found0"))


def test_card_sizes_render_without_bleed():
    from hearthglyph.cards.render import LARGE, MEDIUM, SMALL, draw_card
    from hearthglyph.term.buffer import Buffer, Surface
    for size in (SMALL, MEDIUM, LARGE):
        b = Buffer(size.w + 2, size.h + 2)
        draw_card(Surface(b), 1, 1, cards("10h")[0], True, size=size)
        for y in range(b.height):
            for x in range(b.width):
                st = b.get(x, y)[1]
                inside = 1 <= x <= size.w and 2 <= y <= size.h - 1
                if st.bg is not None and st.bg.rgb() == (0xF4, 0xEC, 0xD8):
                    assert inside, (size.name, x, y)   # face colour never outside the outline
