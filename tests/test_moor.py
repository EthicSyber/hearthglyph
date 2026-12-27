"""Lady Talos: Into the Moor, the deckbuilder."""
from hearthglyph.engine.deck import Battle, Run
from hearthglyph.games import moor_art
from hearthglyph.games.moor import CATALOG, MoorScene, catalog
from hearthglyph.term import App, Key
from hearthglyph.term.words import collect_words, set_language, use_words


def app_for(scene, size=(110, 32)):
    app = App(scene, headless=size)
    app.step(dt=0)
    return app


def press(app, key, dt=0.05):
    app.feed(Key(key))
    app.step(dt=dt)


def play_on(app, scene, limit=4000):
    """Play the climb with simple choices until it ends (or the limit)."""
    for _ in range(limit):
        st = scene.state
        if st == "end":
            return
        if st == "battle":
            b = scene.run.battle
            if scene.queue:
                press(app, "enter")
            elif b is None or b.over:
                app.step(dt=0.4)
            else:
                ok = [i for i in range(len(b.hand)) if b.can_play(i)]
                if ok:
                    scene.sel = ok[0]
                    press(app, "enter")
                    if scene.target is not None:
                        press(app, "right")
                        press(app, "enter")
                else:
                    press(app, "e")
        elif st == "shop":
            scene.sel = len(scene.run.stock) + len(scene.run.arm_stock) + 1     # leave
            press(app, "enter")
        elif st == "forge":
            if scene.run.gold >= 40 and scene.picking != "forge-card":
                press(app, "enter")                              # upgrade a card once
                press(app, "enter")
                press(app, "escape")
            scene.sel = 2                                        # and leave
            press(app, "enter")
        elif st == "shrine":
            press(app, "enter")                                  # upgrade a card
            press(app, "enter")
        else:
            press(app, "enter")


def test_the_catalog_and_every_picture_it_names():
    cat = catalog()
    assert cat.title == "Lady Talos: Into the Moor" and len(cat.starter) == 10
    pal = moor_art.palette()
    for card in cat.cards.values():
        assert card.art in moor_art.CARD_ART, card.key
        for f in range(moor_art.FRAMES):
            rows = moor_art.card_picture(card.art, f)
            assert all(k in pal or k == "." for row in rows for k in row)
    for foe in cat.foes.values():
        assert foe.art in moor_art.FOE_ART or foe.art == "vlad", foe.key
        rows = moor_art.foe_picture(foe.art)
        assert all(k in pal or k == "." for row in rows for k in row)
    assert moor_art.card_picture("slash", 0) != moor_art.card_picture("slash", 1)   # the flames flicker
    assert moor_art.card_picture("no such art")                                     # a plain glow


def test_the_moor_paints_at_any_size():
    from hearthglyph.term.pixels import PixelCanvas
    for w, h in ((0, 0), (1, 1), (20, 8), (200, 90)):
        c = PixelCanvas(w, h)
        moor_art.moor(c, 1.5)


def test_two_foes_of_a_kind_are_told_apart():
    cat = catalog()
    b = Battle([], [cat.foes["archer"], cat.foes["archer"], cat.foes["soldier"]], 50, 50, seed=1)
    assert [f.name for f in b.foes] == ["Void archer A", "Void archer B", "Void soldier"]


def test_a_whole_climb_played_on_screen(tmp_path):
    scene = MoorScene(seed=5, folder=tmp_path, music=False)
    app = app_for(scene)
    press(app, "enter")                                          # begin the march
    assert scene.state == "map" and scene.run is not None
    play_on(app, scene)
    assert scene.state == "end" and scene.result in ("won", "lost")
    assert scene.stats["climbs"] == 1 and scene.stats["best"] >= 1
    press(app, "enter")                                          # and back to the start
    assert scene.state == "start" and "run" not in scene.saved


def test_choosing_a_foe_to_strike(tmp_path):
    scene = MoorScene(seed=2, folder=tmp_path, music=False)
    app = app_for(scene)
    press(app, "enter")
    r = scene.run
    r.battle = Battle(r.deck, [r.catalog.foes["archer"], r.catalog.foes["soldier"]], r.hp, r.max_hp, seed=3)
    r.at = r.map[0][0]
    scene._start_battle()
    for _ in range(20):
        app.step(dt=0.1)
    b = r.battle
    scene.sel = next(i for i, c in enumerate(b.hand) if c.play.targets)
    press(app, "enter")
    assert scene.target == 0
    press(app, "right")
    assert scene.target == 1
    before = b.foes[1].hp
    press(app, "enter")
    assert scene.target is None and b.foes[1].hp < before and b.foes[0].hp == b.foes[0].max_hp
    press(app, "escape")                                         # hurry what's showing, then esc twice leaves
    press(app, "escape")
    press(app, "escape")


def test_every_screen_draws_at_any_size(tmp_path):
    scene = MoorScene(seed=9, folder=tmp_path, music=False)
    app = app_for(scene)
    press(app, "enter")
    r = scene.run
    sizes = ((40, 12), (64, 20), (90, 26), (140, 44))
    seen = set()
    for kind in ("battle", "reward", "rest", "shop", "shrine", "pick", "map", "end", "start"):
        if kind == "battle":
            scene._enter_place()
        elif kind == "reward":
            b = r.battle
            for f in b.foes:
                f.hp = 0
            b.end_turn()
            scene.queue.clear()
            scene._after_battle()
        elif kind in ("rest", "shop", "shrine"):
            r.reward = None
            r.at = type(r.map[0][0])(1, 0, kind)
            r.done_here = False
            if kind == "shop":
                r.stock = [(c, 50) for c in list(r.catalog.cards.values())[3:8]]
            scene.state, scene.sel = kind, 0
        elif kind == "pick":
            scene.back_state, scene.picking, scene.state = "shrine", "upgrade-shrine", "pick"
        elif kind == "end":
            scene.state, scene.result = "end", "won"
        else:
            scene.state = kind
        seen.add(scene.state)
        for size in sizes:
            App(scene, headless=size).step(dt=0.05)
    assert seen == {"battle", "reward", "rest", "shop", "shrine", "pick", "map", "end", "start"}


def test_rests_shops_and_shrines_by_their_keys(tmp_path):
    scene = MoorScene(seed=4, folder=tmp_path, music=False)
    app = app_for(scene)
    press(app, "enter")
    r = scene.run
    node = type(r.map[0][0])
    r.at, r.done_here, r.hp = node(1, 0, "rest"), False, 30
    scene.state, scene.sel = "rest", 0
    press(app, "enter")                                          # rest: heal
    assert r.hp > 30 and scene.state == "map"
    r.at, r.done_here = node(2, 0, "shrine"), False
    scene.state, scene.sel = "shrine", 0
    press(app, "enter")                                          # upgrade a card
    assert scene.state == "pick" and scene.picking == "upgrade-shrine"
    press(app, "enter")
    assert any(c.upgraded for c in r.deck) and scene.state == "map"
    r.at, r.done_here, r.gold = node(3, 0, "shop"), False, 500
    r.stock = [(r.catalog.cards["cannon"], 75)]
    scene.state, scene.sel = "shop", 0
    press(app, "enter")                                          # buy it
    assert any(c.card.key == "cannon" for c in r.deck) and r.gold == 425
    scene.sel = len(r.stock)                                     # take a card out
    press(app, "enter")
    assert scene.state == "pick" and scene.picking == "remove-shop"
    size = len(r.deck)
    press(app, "enter")
    assert len(r.deck) == size - 1 and scene.state == "shop"
    press(app, "escape")
    assert scene.state == "map"


def test_the_climb_is_kept_between_places(tmp_path):
    scene = MoorScene(seed=11, folder=tmp_path, music=False)
    app = app_for(scene)
    press(app, "enter")
    first = scene.run
    press(app, "escape")                                         # leave from the map: kept
    again = MoorScene(folder=tmp_path, music=False)
    app = app_for(again)
    assert again.state == "start" and again._start_items()[0][1] == "carry"
    press(app, "enter")
    assert again.run is not None and again.run.seed == first.seed and again.state == "map"
    assert [[n.kind for n in f] for f in again.run.map] == [[n.kind for n in f] for f in first.map]


def test_its_words_are_found_and_translated(tmp_path):
    found = [w for _, w in collect_words([CATALOG.parent])]
    assert "Plasma Slash" in found and "Void archer" in found and "Stolen light" in found
    from hearthglyph.games.options import words_files
    assert set_language("es", *words_files("es"))
    cat = catalog()
    assert cat.cards["slash"].describe() == "Inflige 6 de daño."
    use_words("", {})
    assert cat.cards["slash"].describe() == "Deal 6 damage."
    r = Run(cat, seed=1)
    assert r.choices()


def test_an_elites_arm_the_forge_and_the_shops_arms(tmp_path):
    from hearthglyph.engine.deck import Reward
    scene = MoorScene(seed=6, folder=tmp_path, music=False)
    app = app_for(scene)
    press(app, "enter")
    r = scene.run
    assert r.floors == 16 and [a.arm.key for a in r.arms] == ["heart"]
    node = type(r.map[0][0])
    r.at, r.done_here = node(4, 0, "elite"), False
    r.reward = Reward(40, [r.catalog.cards["twin"]], [r.catalog.arms["ring"], r.catalog.arms["cell"]])
    scene.state, scene.sel = "reward-arm", 0
    press(app, "right")
    press(app, "enter")                                          # the cell
    assert scene.state == "reward" and scene.chosen_arm == "cell"
    press(app, "enter")                                          # and the card
    assert [a.arm.key for a in r.arms] == ["heart", "cell"] and r.deck[-1].card.key == "twin"
    r.at, r.done_here, r.gold = node(6, 0, "forge"), False, 200
    scene.state, scene.sel = "forge", 0
    press(app, "enter")
    assert scene.picking == "forge-card"
    press(app, "enter")
    press(app, "enter")                                          # the first card, twice: Plasma Slash++
    assert r.deck[0].level == 2 and r.gold == 200 - 40 - 70
    press(app, "escape")
    r.gold = 50
    press(app, "down")
    press(app, "enter")                                          # temper an arm: not enough gold
    assert scene.picking == "forge-arm"
    press(app, "enter")
    assert scene.flash and r.arms[0].tier == 1
    press(app, "escape")
    scene.sel = 2
    press(app, "enter")
    assert scene.state == "map"
    r.at, r.done_here, r.gold = node(8, 0, "shop"), False, 500
    r.stock, r.arm_stock = [], [(r.catalog.arms["cape"], 150)]
    scene.state, scene.sel = "shop", 0
    press(app, "enter")
    assert r.arms[-1].arm.key == "cape" and r.gold == 350
    for size in ((50, 16), (110, 32)):                           # every new screen draws small and large
        for state in ("forge", "reward-arm", "pick"):
            scene.state, scene.picking = state, "forge-arm"
            r.reward = Reward(10, [], [r.catalog.arms["ring"]])
            App(scene, headless=size).step(dt=0.05)
