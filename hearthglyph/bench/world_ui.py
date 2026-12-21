"""Places to walk about in true 3D (:mod:`hearthglyph.engine.world3d`).

    hearthglyph world                # the yard, the keep and the Ember Cellar
    hearthglyph world lantern-keep   # a level made with the editor: find the key and the way out
    hearthglyph world mine.json      # one of yours
    hearthglyph world cellar.txt     # a dungeon of yours, in true 3D

1 yard (a tower to climb, a bridge to walk under and over, a pit) · 2 keep (the sector gallery's) ·
3 cellar (a dungeon drawn as text). ↑↓ walk · ←→ turn · a d step aside · r f look up and down ·
space jumps · e opens a door ahead · n the next sky (day, overcast, dusk, night) · c looks ahead · t textures · h draws what's hidden too, to compare · g fog ·
m pixel mode · q quits.
"""
from __future__ import annotations

import math
from typing import Any

from ..engine.dungeon import EMBER_CELLAR, build_dungeon, load_dungeon
from ..engine.math3d import Mat4
from ..engine.mesh3d import cylinder
from ..engine.model3d import Actor3D, load_model
from ..engine.props3d import (banner, barrel, boulder, bush, crate, fence, house, lamp_post, oak, pine, pot, statue, torch,
                              tuft, well)
from ..engine.render3d import Renderer3D
from ..engine.sector import brickwork, flagstones, grass, planks
from ..engine.sky3d import SKIES
from ..engine.surfaces import cobbles, rock, stonework
from ..engine.world3d import Block, Mover3D, World3D, block, ramp, stairs
from ..term import Key, Scene, Surface, key_hints
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes

#: How each sky lights the yard: the light's direction, how bright the shade is, and the haze.
LIGHTS = {"day": ((-1.2, 1.4, 1), 0.42, "#a8c0d8"), "dusk": ((-1, 0.5, -0.6), 0.34, "#c08070"),
          "night": ((0.8, 0.9, -1), 0.16, "#141c38"), "overcast": ((0, 1, 0.2), 0.6, "#a0a4a8")}


def yard() -> World3D:
    """Made for true 3D: floors above floors, slopes, a tower with stairs inside."""
    lawn, slabs, brick, wood = grass(size=4), flagstones(size=2), brickwork(size=2.4), planks()
    earth, street, castle = rock("#6a5a48", 3), cobbles(size=3), stonework()
    green, stone, red, brown = "#3a6a2a", "#6a6660", "#9a5638", "#7a5a3a"
    w = World3D(sky=SKIES["day"], tile=4)
    # the ground, round a pit with water in it and a slope out
    for lo, hi in (((-20, -4, -20), (20, 0, 4)), ((-20, -4, 12), (20, 0, 20)), ((-20, -4, 4), (6, 0, 12)),
                   ((16, -4, 4), (20, 0, 12))):
        w.add(block(lo, hi, green, [earth] * 4 + [lawn, earth], name="ground"))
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
    for at, size, turn in (((-2.4, 0, 6.6), 1.2, 0), ((-1.2, 0, 6.6), 1.2, 0), ((-1.2, 1.2, 6.6), 1.0, 12), ((0.7, 0, 7.2), 2.2, 0)):
        w.place(crate(size), at, turn)
    # a paved street past a house and a well
    w.add(block((-20, 0, 0.5), (4, 0.06, 3.5), stone, street, name="street"))
    w.place(house(6, 5, 2, 1), (-15.5, 0, 16), 180)
    w.place(house(5, 4.4, 1, 2), (3, 0, 16.4), 180)
    w.place(well(), (-6.5, 0, 12.5), 20)
    w.place(statue(), (-3.5, 0, -1.6), 20)
    w.place(lamp_post(), (-7, 0, 4.2))
    w.place(lamp_post(), (3.2, 0, 4.2))
    for at in ((4.6, 0, 13.4), (5.5, 0, 13.6), (10.2, 3, -9.2), (9.3, 0, -9.4)):
        w.place(barrel(), at, at[0] * 40)
    w.place(pot(), (5, 0, 12.5))
    w.place(pot("#8a7a5a"), (15.6, 6.5, -15.6))
    for x in (9.8, 14.4):
        w.place(banner(), (x, 3.3, -7.86))
    for i, at in enumerate(((-17, 0, -3), (-13.5, 0, -2), (17.8, 0, 1.4), (18, 0, 15), (12, 0, 17), (-6, 0, 17.6))):
        w.place(oak(i % 3), at, i * 70, 1.0 + 0.12 * (i % 3))
    for i, at in enumerate(((-18, 0, -17.5), (-1, 0, -17.5), (3, 0, -16.5), (18.5, 0, -5), (-18.2, 0, 7.5))):
        w.place(pine(i % 3), at, i * 50, 1.15)
    for i, at in enumerate(((-12, 0, 3.9), (7.2, 0, -7), (-3.2, 0, 14), (9, 0, 14), (17.6, 0, -9))):
        w.place(bush(i % 3, berries="#c03040" if i % 2 else None), at, i * 80)
    for i, at in enumerate(((1.2, 0, -14), (18, 0, 9), (-9.5, 0, 7), (7.5, -2.6, 5.6))):
        w.place(boulder(i), at, i * 60, 0.8 + 0.2 * (i % 2))
    for i in range(34):                                            # grass and flowers here and there
        x, z = (i * 7.31 + 3.1) % 37 - 18.5, (i * 11.17 + 5.7) % 37 - 18.5
        if w.trace((x, 0.8, z), (x, 0.7, z), (0.5, 0.6, 0.5)).block is None and w.sees((x, 9, z), (x, 0.2, z)) \
                and not (6 < x < 16 and 4 < z < 12):
            w.place(tuft(i % 4, flowers=((), (), ("#e0c040", "#e8e0f0"), ("#d05080", "#e0c040"))[i % 4]), (x, 0, z), i * 33, 0.7)
    w.place(fence(3.2), (17.8, 0, 12.6))
    for lo, hi in (((-20, 0, -20), (20, 2.5, -19.5)), ((-20, 0, 19.5), (20, 2.5, 20)), ((-20, 0, -19.5), (-19.5, 2.5, 19.5)),
                   ((19.5, 0, -19.5), (20, 2.5, 19.5))):
        w.add(block(lo, hi, stone, castle, name="wall"))
        w.add(block((lo[0], 2.5, lo[2]), (hi[0], 20, hi[2]), visible=False, name="edge"))        # no climbing out
    w.place(load_model("windmill"), (-12, 0, 10), 40)
    mill = cylinder(1.1, 5, around=8).transformed(Mat4.translation(-12, 2.5, 10))
    w.add(Block(mill, visible=False, name="windmill"))
    for at in ((8.75, 1.1, -9.2), (16.2, 4.1, -9)):
        w.place(torch(), at)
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
        self.keys: set[str] = set()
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
                 Renderer3D(*LIGHTS["day"][:2], fog=LIGHTS["day"][2], fog_start=18, fog_end=70, skip_hidden=True)),
                ("keep", k, Mover3D(k, (3, 0, 5), 90), Renderer3D((-1, 2, 1.5), 0.6, fog_end=45, **dark)),
                ("cellar", c, Mover3D.at_start(c, d), Renderer3D((-1, 2, 1.5), 0.6, fog_end=d.fog_end, **dark)))
            self.golem = Actor3D(load_model("golem"), (0, 0, -3), clip="walk")
            self.chest = Actor3D(load_model("chest"), (12.5, 6.5, -9.6), (0, 180, 0))
            self.actors = [self.golem, self.chest]
        self.fogs = [r.fog for _, _, _, r in self.pages]
        self.page = 0
        self.sky = "day"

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
        elif k == "e":
            said = self.world.use(self.you, self.keys)
            if said and said.startswith("locked"):
                self.app.toast(said.capitalize() + ".", "info", 2.5)
        elif k == "n":
            if self.world.sky:
                names = list(SKIES)
                self.sky = names[(names.index(self.sky) + 1) % len(names)]
                for i, (_, w, _, other) in enumerate(self.pages):
                    if w.sky:
                        w.sky = SKIES[self.sky]
                        if i == 0:
                            other.light, other.ambient, haze = LIGHTS[self.sky]
                            other.fog = self.fogs[0] = haze
                self.app.toast(self.sky, "info", 1.0)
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
        self.world.update(dt, [you])
        for p in self.world.take(you):
            self.keys.add(p.data.get("key", p.name))
            self.app.toast(f"You pick up the {p.data.get('key', p.name)} key.", "info", 2.5)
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
        key_hints(s, s.height - 1, [("↑↓", "walk"), ("←→", "turn"), ("ad", "aside"), ("rf", "look"), ("space", "jump"), ("e", "open"),
                                    ("t", "textures"), ("n", "sky"), ("h", "hidden"), ("q", "quit"), ("1–3", "place"), ("g", "fog"),
                                    ("m", "pixels"), ("c", "level")], 1)


__all__ = ["WorldScene", "yard"]
