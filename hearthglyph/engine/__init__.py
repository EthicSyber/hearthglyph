"""hearthglyph.engine - foundations for real-time games, built on the toolkit.

* :mod:`.loop` - the fixed-timestep loop: steady logic steps, smooth drawing between them
* :mod:`.entities` - entities made of parts (components), systems, prefabs, drawing by depth
* :mod:`.spatial` - a spatial hash: what's near a point or inside an area, quickly
* :mod:`.physics` - collisions with tiles and solids, gravity and jumping, platforms, raycasts
* :mod:`.camera` - cameras that follow, parallax layers, pans, shake and split screen
* :mod:`.animation` - clips chosen by rules, facing, frame events, sprites in layers
* :mod:`.devtools` - the developer overlay and hot reload
* :mod:`.script` - scripted sequences (cutscenes, boss patterns), the event bus and game-time timers
* :mod:`.replay` - replays that play a game back exactly, and ghosts of a best run
* :mod:`.rollback` - games of two players on two computers: guess, and go back when the guess was wrong
* :mod:`.settings` - shared game settings, controls players can rebind, achievements and stats
* :mod:`.leveledit` - text level files and the level editor, with playtesting in place
* :mod:`.novel` - visual novels: stories as plain text, read with portraits, backgrounds and choices
* :mod:`.deck` - deckbuilders: cards, battles with enemies who show their intent, a run up a branching map
* :mod:`.vania` - metroidvanias: rooms joined at their edges, powers that open the way, bosses, a map

The platformer, fighter, RTS and other genres build on these. See docs/ENGINE.md.
"""
from .animation import (Animation, Look, Transition, animate, compose, load_look, look_from_sprite, mirror_rows,
                        mirror_text, recolor, save_look)
from .camera import Camera, Layer, draw_layers, split
from .devtools import SPEEDS, DevOverlay, HotReload, TimeControls, draw_box
from .entities import (Box, Brain, Entity, Health, Lifetime, Position, Sprite, Velocity, World, animations, brains,
                       lifetimes, movement)
from .leveledit import PLATFORMER_BRUSHES, Brush, LevelEditor, LevelFile, blank_level, check_level
from .loop import FixedStep, GameScene, Smooth
from .physics import Body, Hit, Patrol, Physics, Solid, Tiles, Trigger, line_of_sight, raycast
from .replay import Ghost, GhostTrack, Replay, fade_palette, ghosts, keep_best, spawn_ghost
from .script import (Bus, Command, Director, Speech, Task, call, emit, move_to, next_step, pan_to, play, race, say,
                     together, wait, wait_for, wait_until, walk_to)
from .settings import (Achievement, Achievements, AchievementsScene, ActionFrame, Controls, GameSettings,
                       SettingsScene, Stats)
from .spatial import SpatialHash

__all__ = ["FixedStep", "GameScene", "Smooth", "World", "Entity", "Position", "Velocity", "Box", "Sprite",
           "Health", "Brain", "Lifetime", "brains", "movement", "lifetimes", "SpatialHash",
           "Physics", "Tiles", "Body", "Solid", "Trigger", "Patrol", "Hit", "raycast", "line_of_sight",
           "Camera", "Layer", "draw_layers", "split", "Animation", "Look", "Transition", "animate", "animations",
           "compose", "recolor", "mirror_rows", "mirror_text", "load_look", "save_look", "look_from_sprite",
           "DevOverlay", "HotReload", "TimeControls", "SPEEDS", "draw_box", "Director", "Task", "Bus", "Command", "Speech", "wait", "next_step",
           "wait_until", "wait_for", "call", "emit", "move_to", "walk_to", "pan_to", "play", "say", "together", "race",
           "Replay", "GhostTrack", "Ghost", "ghosts", "spawn_ghost", "keep_best", "fade_palette",
           "GameSettings", "Controls", "ActionFrame", "SettingsScene", "Stats", "Achievement", "Achievements",
           "AchievementsScene", "Brush", "PLATFORMER_BRUSHES", "LevelFile", "LevelEditor", "blank_level",
           "check_level"]
