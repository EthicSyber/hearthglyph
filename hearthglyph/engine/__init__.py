"""hearthglyph.engine - foundations for real-time games, built on the toolkit.

* :mod:`.loop` - the fixed-timestep loop: steady logic steps, smooth drawing between them

The platformer, fighter, RTS and other genres build on these. See docs/ENGINE.md.
"""
from .loop import FixedStep, GameScene, Smooth

__all__ = ["FixedStep", "GameScene", "Smooth"]
