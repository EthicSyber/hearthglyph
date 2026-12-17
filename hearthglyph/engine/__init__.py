"""hearthglyph.engine - foundations for real-time games, built on the toolkit.

* :mod:`.loop` - the fixed-timestep loop: steady logic steps, smooth drawing between them
* :mod:`.entities` - entities made of parts (components), systems, prefabs, drawing by depth
* :mod:`.spatial` - a spatial hash: what's near a point or inside an area, quickly

The platformer, fighter, RTS and other genres build on these. See docs/ENGINE.md.
"""
from .entities import (Box, Brain, Entity, Health, Lifetime, Position, Sprite, Velocity, World, brains, lifetimes,
                       movement)
from .loop import FixedStep, GameScene, Smooth
from .spatial import SpatialHash

__all__ = ["FixedStep", "GameScene", "Smooth", "World", "Entity", "Position", "Velocity", "Box", "Sprite",
           "Health", "Brain", "Lifetime", "brains", "movement", "lifetimes", "SpatialHash"]
