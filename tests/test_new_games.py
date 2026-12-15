"""Euchre, Gin Rummy and Cribbage: the rules that are easy to get wrong."""
import pytest

from hearthglyph import errors as E
from hearthglyph.cards import REGISTRY
from hearthglyph.cards.card import Card, Suit, cards
from hearthglyph.cards.game import Player
from hearthglyph.cards.games.cribbage import peg_points, score_hand
from hearthglyph.cards.games.euchre import effective_suit, power
from hearthglyph.cards.games.gin_rummy import best_melds, lay_off


def c(text):
    return Card.parse(text)


# ------------------------------------------------------------------- Euchre
def test_bowers():
    assert effective_suit(c("Jd"), Suit.HEARTS) == Suit.HEARTS          # the left bower is a trump
    assert effective_suit(c("Jd"), Suit.CLUBS) == Suit.DIAMONDS
    order = sorted(cards("Ah Jh Jd Kh 9h As"), key=lambda x: -power(x, Suit.HEARTS, Suit.SPADES))
    assert [str(x) for x in order] == ["J♥", "J♦", "A♥", "K♥", "9♥", "A♠"]


def test_euchre_following_uses_the_left_bower():
    g = REGISTRY["euchre"]
    st = g.new_game(g.make_players("You", 3), seed=1)
    st.data.update(trump=Suit.HEARTS, maker=0, led=Suit.HEARTS, trick=[(3, c("9h"))])
    st.phase = "play"
    st.hand(0).clear()
    st.hand(0).extend(cards("Jd As Ks"), True)
    assert g.legal_cards(st, 0) == [c("Jd")]                           # must follow hearts with J♦
    st.data["led"] = Suit.DIAMONDS
    assert set(g.legal_cards(st, 0)) == set(cards("Jd As Ks"))         # J♦ isn't a diamond now


def test_euchre_scoring():
    g = REGISTRY["euchre"]
    for tricks, makers_pts, defenders_pts in (([3, 1, 0, 1], 1, 0), ([3, 0, 2, 0], 2, 0), ([1, 2, 1, 1], 0, 2)):
        st = g.new_game(g.make_players("You", 3), seed=2)
        st.data.update(maker=0, trump=Suit.SPADES, tricks=tricks, team_score=[0, 0])
        g.score_hand(st)
        assert st.data["team_score"] == [makers_pts, defenders_pts], tricks


def test_euchre_stick_the_dealer_and_ordering_up():
    g = REGISTRY["euchre"]
    st = g.new_game(g.make_players("You", 3), seed=3)
    for _ in range(4):
        g.play(st, next(a for a in g.actions(st) if a.kind == "pass"))
    assert st.data["round"] == 2
    for _ in range(3):
        g.play(st, next(a for a in g.actions(st) if a.kind == "pass"))
    assert st.turn == st.data["dealer"] and not any(a.kind == "pass" for a in g.actions(st))
    st = g.new_game(g.make_players("You", 3), seed=4)
    up = st.pile("kitty").top
    g.play(st, next(a for a in g.actions(st) if a.kind == "order"))
    assert st.phase == "discard" and st.turn == st.data["dealer"] and up in st.hand(st.data["dealer"]).cards
    g.play(st, g.actions(st)[0])
    assert st.phase == "play" and all(len(st.hand(i)) == 5 for i in range(4))


# --------------------------------------------------------------- Gin Rummy
def test_best_melds_and_lay_off():
    assert best_melds(cards("7s 7h 7c 7d 8d 9d 10d As 2s 3s"))[0] == 0
    assert best_melds(cards("5h 6h 7h 7s 7c"))[0] == 11                 # 7♥ can be used once
    assert best_melds(cards("Ah 2h 3h Qs Ks Ac"))[0] == 21               # Q-K-A isn't a run
    laid, left = lay_off(cards("4d Jc 9s"), [tuple(cards("5d 6d 7d")), tuple(cards("Js Jh Jd"))])
    assert set(laid) == set(cards("4d Jc")) and left == cards("9s")


def _gin_state(seed=1):
    g = REGISTRY["gin_rummy"]
    return g, g.new_game(g.make_players("You", 1), seed)


def test_gin_knock_rules():
    g, st = _gin_state()
    me = st.turn
    top = st.pile("discard").top
    g.play(st, next(a for a in g.actions(st) if a.kind == "take"))
    assert all(a.cards[0] != top for a in g.actions(st))                # can't throw back what you took
    st.hand(me).clear()
    st.hand(me).extend(cards("7s 7h 7c 8d 9d 10d As 2s 3s 4c 9h"), True)
    st.data["from_discard"] = None
    acts = g.actions(st)
    assert any(a.kind == "knock" for a in acts)                          # discard 9♥: deadwood 4
    assert not any(a.kind == "knock" and a.cards[0] == c("7s") for a in acts)
    g.play(st, next(a for a in acts if a.kind == "knock" and a.cards[0] == c("9h")))
    assert st.phase == "hand_over" and sum(st.data["scores"]) > 0 and len(st.pile(f"shown{me}")) == 10


def test_gin_undercut_and_gin_bonus():
    g, st = _gin_state(2)
    me, other = st.turn, 1 - st.turn
    st.phase = "discard"
    st.hand(me).clear()
    st.hand(me).extend(cards("7s 7h 7c 8d 9d 10d As 2s 3s 5c Kh"), True)
    st.hand(other).clear()
    st.hand(other).extend(cards("Ah Ad 2h 3h 4h 5h 6h 9c 9h 9s"), True)  # deadwood 2 (A♦)... after melds
    st.data["from_discard"] = None
    g.play(st, next(a for a in g.actions(st) if a.kind == "knock" and a.cards[0] == c("Kh")))
    assert st.data["scores"][other] > 25 and st.data["scores"][me] == 0   # undercut
    g, st = _gin_state(3)
    me, other = st.turn, 1 - st.turn
    st.phase = "discard"
    st.hand(me).clear()
    st.hand(me).extend(cards("7s 7h 7c 8d 9d 10d As 2s 3s 4s Kh"), True)
    st.hand(other).clear()
    st.hand(other).extend(cards("Ah 3c 5h 7d 9c Jh Qs Kc 2d 4d"), True)
    st.data["from_discard"] = None
    g.play(st, next(a for a in g.actions(st) if a.kind == "gin"))
    other_dw = best_melds(st.hand(other).cards)[0]
    assert st.data["scores"][me] == 25 + other_dw


# ---------------------------------------------------------------- Cribbage
@pytest.mark.parametrize("hand, starter, crib, expected", [
    ("5h 5d 5s Jc", "5c", False, 29),
    ("5h 5d 5s 5c", "10h", False, 28),
    ("3h 4d 5s 5c", "9h", False, 8),
    ("2h 4h 6h 8h", "Kc", False, 4),
    ("2h 4h 6h 8h", "Kc", True, 0),          # a crib flush needs the starter too
    ("2h 4h 6h 8h", "Kh", True, 5),
    ("2c 4d 6s 8h", "Kc", False, 0),
    ("Jh 4d 6s 8c", "2h", False, 1),          # his nobs
    ("7h 8d 9s 9c", "9h", False, 17),         # fifteen 2, three of a kind 6, triple run 9
])
def test_hand_scores(hand, starter, crib, expected):
    pts, parts = score_hand(cards(hand), c(starter), crib)
    assert pts == expected, parts


def test_pegging_points():
    assert peg_points(cards("5h 10s"), 15)[0] == 2
    assert peg_points(cards("7h 7s 7d"), 21)[0] == 6
    assert peg_points(cards("3h 5s 4d"), 12)[0] == 3
    assert peg_points(cards("3h 5s 4d 6c"), 18)[0] == 4
    assert peg_points(cards("Kh Qs Jd Ac"), 31)[0] == 2
    assert peg_points(cards("4h 4s 5d"), 13)[0] == 0


def test_cribbage_reaching_121_ends_at_once():
    g = REGISTRY["cribbage"]
    st = g.new_game(g.make_players("You", 1), seed=5)
    while st.phase == "discard":
        g.play(st, g.ai(st))
    assert st.phase == "peg" and len(st.pile("crib")) == 4
    me = st.turn
    st.data["scores"] = [0, 0]
    st.data["scores"][me] = 119
    st.data.update(count=10, sequence=[c("Kh")])
    st.hand(me).clear()
    st.hand(me).extend(cards("5d 2c"), True)
    g.play(st, next(a for a in g.actions(st) if a.cards and a.cards[0] == c("5d")))   # fifteen for 2
    assert st.over and st.winners == [me] and st.data["scores"][me] == 121


def test_cribbage_go_is_offered_when_you_cant_play():
    g = REGISTRY["cribbage"]
    st = g.new_game(g.make_players("You", 1), seed=6)
    while st.phase == "discard":
        g.play(st, g.ai(st))
    me = st.turn
    st.data["count"] = 28
    st.hand(me).clear()
    st.hand(me).extend(cards("Kh 9d"), True)
    assert [a.kind for a in g.actions(st)] == ["go"]


# ------------------------------------------------------------ several people
@pytest.mark.parametrize("key", ["cribbage", "gin_rummy", "euchre"])
def test_new_games_with_every_seat_a_person(key):
    g = REGISTRY[key]
    players = [Player(f"P{i}", True) for i in range(g.default_players)]
    st = g.new_game(players, seed=7)
    for _ in range(5000):
        if st.over:
            break
        g.play(st, g.ai(st))
    assert st.over
    assert not any("drew" in line or "received" in line for line in st.log)   # secrets stay private


def test_illegal_moves_are_refused():
    g = REGISTRY["gin_rummy"]
    st = g.new_game(g.make_players("You", 1), seed=1)
    from hearthglyph.cards.game import Action
    with pytest.raises(E.IllegalActionError):
        g.play(st, Action("discard", "Discard nonsense", (c("Ah"),)))
