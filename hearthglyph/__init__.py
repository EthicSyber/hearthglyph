"""hearthglyph - a from-scratch terminal toolkit, with card-game and RPG libraries built on it.

* :mod:`hearthglyph.term`   - the toolkit (input, colour, rendering, widgets, apps, inline tools)
* :mod:`hearthglyph.cards`  - card-game rule objects, builder, trick engine, terminal table
* :mod:`hearthglyph.realm`  - tiles, maps, dungeons, RPG model, ATB battles
* :mod:`hearthglyph.errors` - the exception hierarchy (everything derives from HearthglyphException)
"""
from .errors import HearthErrorGroup, HearthglyphException

__version__ = "0.15.0"
__all__ = ["HearthglyphException", "HearthErrorGroup", "__version__"]
