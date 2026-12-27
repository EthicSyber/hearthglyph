"""__TITLE__: a deckbuilder, made with hearthglyph.

The warden goes into the Thorn Wood with nine cards and a lantern, climbs a branching path of
fights, rests, shops, shrines and forges, takes a card after every win (and an arm after every
elite), and faces the Briar King at the top.

Everything the game is made of is in deck.json: the cards, the arms, the foes, the fights, and
how long and how hard the climb is. Each picture is a sprite in pictures/ (named by a card's,
arm's or foe's ``art``; warden.json is the hero), and the wood behind the fights is drawn in
backdrop.py::

    python game.py              # play
    python game.py --check      # what's wrong with deck.json or the pictures, if anything
    python game.py --seed 7     # the same climb every time

Keys: ←→ pick a card (or a foe), enter plays it, e ends the turn, d shows your deck, m changes
how pictures are drawn, esc leaves (the climb is kept, between places).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from backdrop import wood
from hearthglyph.engine.deck import Catalog, load_catalog
from hearthglyph.errors import HearthglyphException
from hearthglyph.games.moor import DeckArt, MoorScene
from hearthglyph.realm.spriteedit import load_sprite
from hearthglyph.term import App

TITLE = "__TITLE__"
GAME = "__SLUG__"
HERE = Path(__file__).resolve().parent
DECK = HERE / "deck.json"
PICTURES = HERE / "pictures"
HERO = "warden"

#: The words around the climb: the start screen, the map, the places and the ends.
WORDS = {
    "intro": "Something has grown wrong in the Thorn Wood. The warden takes her lantern and her bow and goes in, "
             "path by path, to the heart of it, where the Briar King sits.",
    "map": "The Thorn Wood", "boss": "The Briar King waits",
    "rest": "A hollow oak, dry inside. Time to mend.",
    "shop_name": "A pedlar", "shop_place": "A pedlar: cards for coin", "shop": "A pedlar lost in the wood, glad of trade.",
    "shrine": "A standing stone, still warm from some old blessing.",
    "forge": "A charcoal burner's camp, with an anvil and a fire. For coin they'll make your cards and arms stronger.",
    "won_title": "The wood is quiet", "won": "The Briar King falls, and the thorns draw back from the paths.",
    "lost_title": "Lost in the wood", "lost": "The warden falls among the thorns. Someone else will have to go.",
}


def data() -> dict:
    """deck.json, as it's written."""
    return json.loads(DECK.read_text("utf-8"))


def deck() -> Catalog:
    """The cards, arms, foes and fights, read (and checked) from deck.json."""
    return load_catalog(data())


def pictures(folder: Path = PICTURES) -> dict[str, list]:
    """Every picture in pictures/, by name: its frames, each (rows, palette)."""
    out = {}
    for path in sorted(folder.glob("*.json")):
        sprite = load_sprite(path)
        out[path.stem] = [(list(f), dict(sprite["palette"])) for f in sprite["frames"]]
    return out


def art() -> DeckArt:
    """What the game looks like, from pictures/ and backdrop.py."""
    pics = pictures()

    def pick(name: str, frame: int):
        frames = pics.get(name) or pics[HERO]
        return frames[frame % len(frames)]
    return DeckArt(card=pick, foe=pick, hero=lambda frame: pick(HERO, frame), backdrop=wood, palette={},
                   frames=4, flip_foes=False)


def check() -> list[str]:
    """What's wrong, if anything: deck.json's mistakes, and pictures it names that aren't there."""
    try:
        cat = deck()
    except HearthglyphException as e:
        return [str(e)]
    have = set(pictures())
    wanted = {HERO} | {c.art for c in cat.cards.values()} | {a.art for a in cat.arms.values()} | \
             {f.art for f in cat.foes.values()}
    return [f"there's no picture called {name!r}: add pictures/{name}.json" for name in sorted(wanted - have)]


def game(seed: int | None = None, folder: Path | None = None, music: bool = True) -> MoorScene:
    """The game, ready to run."""
    return MoorScene(seed=seed, folder=folder, music=music, cards=deck(), art=art(), title=TITLE, name=GAME,
                     floors=int(data().get("floors", 10)), hero="The warden", words=WORDS)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--check", action="store_true", help="say what's wrong with deck.json or the pictures")
    ap.add_argument("--seed", type=int, default=None, help="the same climb every time")
    args = ap.parse_args(argv)
    if args.check:
        problems = check()
        for p in problems:
            print(p)
        print("all good" if not problems else f"{len(problems)} to fix")
        return 1 if problems else 0
    try:
        App(game(args.seed)).run()
    except HearthglyphException as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
