"""Command line: ``hearthglyph [target] [options]`` (or ``python -m hearthglyph``)."""
from __future__ import annotations

import argparse
import sys

TARGETS = {
    "title": "launcher with everything below (default)",
    "showcase": "widget gallery, live input inspector, colour and Unicode checks",
    "cards": "the card table: pick any registered game",
    "realm": "Ashen Deep: overworld, dark dungeon, active-time battles",
    "chase": "Alien Chase: Kindle against the aliens a UFO beams down",
}


def build_parser() -> argparse.ArgumentParser:
    """The argument parser (also used to generate docs/CLI.md)."""
    from .cards.game import REGISTRY
    games_help = ", ".join(REGISTRY)
    ap = argparse.ArgumentParser(
        prog="hearthglyph",
        description="hearthglyph: a terminal toolkit, with card games and an RPG built on it.",
        epilog="Card games can be opened directly by key: " + games_help,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("what", nargs="?", default="title", metavar="TARGET",
                    help="what to open: " + ", ".join(TARGETS) + ", or a card game key")
    ap.add_argument("--theme", choices=["ember", "frost", "mono"], default=None,
                    help="colour theme for every screen (default: ember)")
    ap.add_argument("--seed", type=int, default=None,
                    help="random seed, for repeatable card deals and worlds")
    ap.add_argument("--no-mouse", action="store_true", help="don't turn on mouse reporting")
    ap.add_argument("--fps", type=int, default=30, help="redraw rate for animated screens (1-240, default 30)")
    ap.add_argument("--debug", action="store_true", help="enable the F12 debug overlay")
    ap.add_argument("--log", metavar="FILE", default=None, help="write a debug log to FILE")
    ap.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    return ap


def _version() -> str:
    from . import __version__
    return __version__


def main(argv: list[str] | None = None) -> int:
    """Entry point for the ``hearthglyph`` command."""
    ap = build_parser()
    args = ap.parse_args(argv)
    from .errors import HearthglyphException
    from .term import set_theme
    if args.theme:
        set_theme(args.theme)
    try:
        return _launch(args, ap)
    except HearthglyphException as e:
        print(f"hearthglyph: {e}", file=sys.stderr)
        return 1


def _launch(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    from .cards.game import REGISTRY
    from .term import App
    kw = dict(mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
    w = args.what
    if w == "title":
        from .games.title import TitleScene
        App(TitleScene(), title="hearthglyph", **kw).run()
    elif w == "realm":
        from .realm.ui import Adventure, ExploreScene
        App(ExploreScene(Adventure(args.seed or 7)), title="Ashen Deep", **kw).run()
    elif w == "cards":
        from .cards.ui import CardsLauncher
        App(CardsLauncher(), title="Card Table", **kw).run()
    elif w in REGISTRY:
        from .cards.ui import TableScene
        App(TableScene(REGISTRY[w], seed=args.seed), title=REGISTRY[w].name, **kw).run()
    elif w == "chase":
        from .games.chase import ChaseScene
        App(ChaseScene(seed=args.seed), title="Alien Chase", **kw).run()
    elif w == "showcase":
        from .games.showcase import ShowcaseScene
        App(ShowcaseScene(), title="Showcase", **kw).run()
    else:
        ap.error(f"unknown target {w!r} (try: {', '.join(TARGETS)}, or a card game key)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
