"""hearthglyph.engine - foundations for real-time games, built on the toolkit.

* :mod:`.loop` - the fixed-timestep loop: steady logic steps, smooth drawing between them
* :mod:`.entities` - entities made of parts (components), systems, prefabs, drawing by depth
* :mod:`.spatial` - a spatial hash: what's near a point or inside an area, quickly
* :mod:`.physics` - collisions with tiles and solids, gravity and jumping, platforms, raycasts
* :mod:`.camera` - cameras that follow, parallax layers, pans, shake and split screen

The platformer, fighter, RTS and other genres build on these. See docs/ENGINE.md.
"""
from .camera import Camera, Layer, draw_layers, split
from .entities import (Box, Brain, Entity, Health, Lifetime, Position, Sprite, Velocity, World, brains, lifetimes,
                       movement)
from .loop import FixedStep, GameScene, Smooth
from .physics import Body, Hit, Patrol, Physics, Solid, Tiles, Trigger, line_of_sight, raycast
from .spatial import SpatialHash

__all__ = ["FixedStep", "GameScene", "Smooth", "World", "Entity", "Position", "Velocity", "Box", "Sprite",
           "Health", "Brain", "Lifetime", "brains", "movement", "lifetimes", "SpatialHash",
           "Physics", "Tiles", "Body", "Solid", "Trigger", "Patrol", "Hit", "raycast", "line_of_sight",
           "Camera", "Layer", "draw_layers", "split"]
