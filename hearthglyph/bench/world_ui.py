"""Places to walk about in true 3D (:mod:`hearthglyph.engine.world3d`).

    hearthglyph world                # the yard, the keep and the Ember Cellar
    hearthglyph world cellar.txt     # a dungeon of yours, in true 3D

1 yard (a tower to climb, a bridge to walk under and over, a pit) · 2 keep (the sector gallery's) ·
3 cellar (a dungeon drawn as text). ↑↓ walk · ←→ turn · a d step aside · r f look up and down ·
space jumps · c looks ahead · t textures · h draws what's hidden too, to compare · g fog ·
m pixel mode · q quits.
"""
from __future__ import annotations

import math
from typing import Any

from ..engine.dungeon import EMBER_CELLAR, TORCH, TORCH_PAL, build_dungeon, load_dungeon
from ..engine.math3d import Vec3
from ..engine.model3d import Actor3D, load_model
from ..engine.render3d import PointLight, Renderer3D
from ..engine.sector import brickwork, flagstones, grass, planks
from ..engine.world3d import Block, Mover3D, Sprite3D, World3D, block, ramp, stairs
from ..term import Key, Scene, Surface, key_hints
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes

HAZE = "#8aa8c8"


def yard() -> World3D:
    """Made for true 3D: floors above floors, slopes, a tower with stairs inside."""
    lawn, slabs, brick, wood = grass(size=4), flagstones(size=2), brickwork(size=2.4), planks()
    green, stone, red, brown = "#3a6a2a", "#6a6660", "#9a5638", "#7a5a3a"
    w = World3D(sky=(HAZE, "#4a78b8", "#24448a"), tile=4)
    # the ground, round a pit with water in it and a slope out
    for lo, hi in (((-20, -4, -20), (20, 0, 4)), ((-20, -4, 12), (20, 0, 20)), ((-20, -4, 4), (6, 0, 12)),
                   ((16, -4, 4), (20, 0, 12))):
        w.add(block(lo, hi, green, [slabs, slabs, slabs, slabs, lawn, slabs], name="ground"))
    w.add(block((6, -4, 4), (16, -2.6, 12), "#2a5a8a", grass(("#2a5a8a", "#2e6290", "#26527e", "#4a7aa8"), 3, 9),
                name="water"))
    w.add(ramp((6, -2.6, 9), (13, 0, 12), "west", stone, slabs, name="slope"))
    # a terrace, a ramp up to it, and a bridge across to the tower
    w.add(block((-16, 0, -16), (-4, 3, -7), red, [brick] * 4 + [slabs, slabs], name="terrace"))
    w.add(ramp((-10, 0, -7), (-6, 3, -1), "north", stone, slabs, name="ramp"))
    w.add(block((-4, 2.7, -13), (8, 3, -10.5), brown, wood, name="bridge"))
    for z in (-13, -10.6):
        w.add(block((-4, 3, z), (8, 3.7, z + 0.1), brown, name="rail"))
    # the tower: four walls with doorways, two floors and the stairs between them
    x0, x1, z0, z1, k, top = 8, 17, -17, -8, 0.5, 6.5
    walls = [((x0, 0, z0), (x1, top, z0 + k)), ((x1 - k, 0, z0 + k), (x1, top, z1 - k)),
             ((x0, 0, z1 - k), (11, top, z1)), ((13, 0, z1 - k), (x1, top, z1)), ((11, 2.4, z1 - k), (13, top, z1)),
             ((x0, 0, z0 + k), (x0 + k, 3, z1 - k)), ((x0, 3, z0 + k), (x0 + k, top, -13)),
             ((x0, 3, -10.5), (x0 + k, top, z1 - k)), ((x0, 5.4, -13), (x0 + k, top, -10.5))]
    for lo, hi in walls:
        w.add(block(lo, hi, red, brick, name="tower"))
    w.add(stairs((14.3, 0, -15.5), (16.5, 3, -9.5), "north", 8, stone, slabs, name="stairs"))
    w.add([block((8.5, 2.7, -16.5), (14.3, 3, -8.5), brown, wood, name="floor"),
           block((14.3, 2.7, -16.5), (16.5, 3, -15.5), brown, wood, name="floor")])
    w.add(stairs((9.3, 3, -16.5), (13.3, top, -14.7), "west", 8, brown, wood, name="stairs"))
    w.add([block((8.5, 6.2, -14.7), (16.5, top, -8.5), brown, wood, name="roof"),
           block((13.3, 6.2, -16.5), (16.5, top, -14.7), brown, wood, name="roof"),
           block((8.5, 6.2, -16.5), (9.3, top, -14.7), brown, wood, name="roof")])
    for lo, hi in (((x0, top, z0), (x1, 7.4, z0 + k)), ((x0, top, z1 - k), (x1, 7.4, z1)),
                   ((x0, top, z0 + k), (x0 + k, 7.4, z1 - k)), ((x1 - k, top, z0 + k), (x1, 7.4, z1 - k))):
        w.add(block(lo, hi, red, brick, name="parapet"))
    # crates to jump up, a wall all round, and something solid where the windmill stands
    for lo, size in (((-3, 0, 6), 1.2), ((-1.8, 0, 6), 1.2), ((-1.8, 1.2, 6), 1.0), ((-0.4, 0, 6.2), 2.2)):
        w.add(block(lo, [v + size for v in lo], brown, planks(size=size), name="crate"))
    for lo, hi in (((-20, 0, -20), (20, 2.5, -19.5)), ((-20, 0, 19.5), (20, 2.5, 20)), ((-20, 0, -19.5), (-19.5, 2.5, 19.5)),
                   ((19.5, 0, -19.5), (20, 2.5, 19.5))):
        w.add(block(lo, hi, stone, slabs, name="wall"))
        w.add(block((lo[0], 2.5, lo[2]), (hi[0], 20, hi[2]), visible=False, name="edge"))        # no climbing out
    mill = block((-14, 0, 8), (-10, 6, 12), name="windmill")
    w.add(Block(mill.mesh, visible=False, name="windmill"))
    for at in ((9.2, 1.2, -9), (15.8, 4.2, -9)):
        s = Sprite3D(at, [list(f) for f in TORCH], TORCH_PAL, 0.5, 8, glow=True, name="torch")
        w.sprites.append(s)
        w.lamps.append(PointLight(Vec3(*at) + (0, 0.5, 0), 7, 1.1))
    return w


class WorldScene(Scene):
    """The gallery, or a dungeon file."""
    animated = True
    key_releases = True
    key_latch = 0.4

    def __init__(self, dungeon: Any = None, mode: str | None = None):
        self.modes = pixel_modes()
        self.mode = mode or pixel_mode()
        if self.mode not in self.modes:
            self.modes += (self.mode,)
        self.t = 0.0
        self.message, self.said = "", 0.0
        dark = dict(fog="#06060a", skip_hidden=True)
        self.actors: list[Actor3D] = []
        self.golem: Actor3D | None = None
        self.chest: Actor3D | None = None
        if dungeon is not None:
            d = load_dungeon(dungeon)
            w = World3D.from_dungeon(d)
            self.pages = ((d.name, w, Mover3D.at_start(w, d), Renderer3D((-1, 2, 1.5), 0.6, fog_end=d.fog_end, **dark)),)
        else:
            from .sectors_ui import keep, keep_things
            w = yard()
            k = World3D.from_level(keep(), keep_things())
            d = build_dungeon(EMBER_CELLAR)
            c = World3D.from_dungeon(d)
            self.pages = (
                ("yard", w, Mover3D(w, (2, 0, 3), 330),
                 Renderer3D((-1.2, 1.8, 1), 0.4, fog=HAZE, fog_start=18, fog_end=70, skip_hidden=True)),
                ("keep", k, Mover3D(k, (3, 0, 5), 90), Renderer3D((-1, 2, 1.5), 0.6, fog_end=45, **dark)),
                ("cellar", c, Mover3D.at_start(c, d), Renderer3D((-1, 2, 1.5), 0.6, fog_end=d.fog_end, **dark)))
            self.golem = Actor3D(load_model("golem"), (0, 0, -3), clip="walk")
            self.chest = Actor3D(load_model("chest"), (12.5, 6.5, -9.6), (0, 180, 0))
            self.actors = [self.golem, self.chest, Actor3D(load_model("windmill"), (-12, 0, 10), (0, 40, 0), clip="turn")]
        self.fogs = [r.fog for _, _, _, r in self.pages]
        self.page = 0

    @property
    def world(self) -> World3D:
        return self.pages[self.page][1]

    @property
    def you(self) -> Mover3D:
        return self.pages[self.page][2]

    @property
    def renderer(self) -> Renderer3D:
        return self.pages[self.page][3]

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        r = self.renderer
        if len(k) == 1 and k.isdigit() and 1 <= int(k) <= len(self.pages):
            self.page = int(k) - 1
        elif k == "space":
            self.you.jump()
        elif k == "c":
            self.you.pitch = 0.0
        elif k == "t":
            r.textures = not r.textures
        elif k == "h":
            r.skip_hidden = not r.skip_hidden
        elif k == "g":
            r.fog = None if r.fog else self.fogs[self.page]
        elif k == "m":
            self.mode = self.modes[(self.modes.index(self.mode) + 1) % len(self.modes)]
            self.app.toast(f"pixel mode: {self.mode}", "info", 1.2)
        elif k in ("q", "escape"):
            self.app.quit()
        elif k in ("left", "right", "up", "down", "a", "d", "r", "f"):
            pass                                                # read as held keys in update
        else:
            return False
        return True

    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        self.t += dt
        held, you = self.app.held, self.you
        you.turn(held.axis("left", "right") * 110 * dt)
        you.look(held.axis("f", "r") * 60 * dt)
        ahead, aside = held.axis("down", "up"), held.axis("a", "d")
        if ahead or aside:
            k = 0.75 if ahead and aside else 1.0
            you.walk(ahead * 5.0 * k * dt, aside * 4.0 * k * dt)
        you.update(dt)
        if self.page == 0 and self.golem and self.chest:
            self.live(dt, self.golem, self.chest)

    def live(self, dt: float, golem: Actor3D, chest: Actor3D) -> None:
        """The golem does its rounds in front of the bridge; the chest opens as you come near."""
        a = self.t * 0.35
        golem.at = (math.sin(a) * 4 + 1, 0, math.cos(a) * 3 - 5)
        golem.turn = (0, math.degrees(math.atan2(math.cos(a) * 4, -math.sin(a) * 3)), 0)
        near = self.you.at.distance(chest.at) < 2.5
        if near != (chest.clip is not None and chest.clip.name == "open"):
            chest.play("open" if near else "close")
        for actor in self.actors:
            actor.update(dt)

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode, fill="#06060a")
        r, you = self.renderer, self.you
        things = [o for a in self.actors for o in a.objects()] if self.page == 0 else []
        self.world.draw(r, c, you.camera, things, self.t)
        mx, my = c.width // 2, c.height // 2                    # a crosshair
        for dx, dy in ((-2, 0), (2, 0), (0, -1), (0, 1)):
            c.set(mx + dx, my + dy, "#f0e0c0")
        c.draw(s, 0, 1)
        s.text(0, 0, " " * W, "on #10141c")
        x = 1
        for i, (name, *_) in enumerate(self.pages):
            label = f" {i + 1} {name} "
            s.text(x, 0, label, "bold #10141c on #e0b060" if i == self.page else "#c8b890 on #10141c")
            x += len(label) + 1
        on = "in the air" if not you.on_ground else f"on the {you.ground.name.split()[0]}" if you.ground and you.ground.name \
            else "standing"
        info = f"{on} · height {you.at.y:.1f} · {r.shown} pieces of {len(self.world.pieces) + len(things)}, " \
               f"{r.drawn} triangles" + ("" if r.skip_hidden else " · hidden too") + " "
        if x + len(info) <= W:
            s.text(W - len(info), 0, info, "#8a98b0 on #10141c")
        key_hints(s, s.height - 1, [("↑↓", "walk"), ("←→", "turn"), ("ad", "aside"), ("rf", "look"), ("space", "jump"),
                                    ("t", "textures"), ("h", "hidden"), ("q", "quit"), ("1–3", "place"), ("g", "fog"),
                                    ("m", "pixels"), ("c", "level")], 1)


__all__ = ["WorldScene", "yard"]
