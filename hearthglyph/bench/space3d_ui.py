"""The true 3D gallery: spinning shapes, textures, lamps and land, drawn as shaded triangles
with a depth buffer
(:mod:`hearthglyph.engine.render3d`).

    hearthglyph 3d

1 solids (the five regular ones) · 2 shading (a ball and a ring, flat on the left and smooth on
the right) · 3 depth (shapes passing through each other) · 4 field (fly among pillars and gems) ·
5 textures (a crate, a globe, a column) · 6 lamps (two of them circling a dark hall) · 7 land
(hills in the haze).

Pages 1, 2, 3 and 5: ←→ ↑↓ go round and over, + - nearer or further. Pages 4, 6 and 7: ↑↓ fly,
←→ turn, a d aside, r f look up and down. s flat or smooth · t textures · g fog · b back faces
left out or not · z shows the depth buffer · c puts the camera back · m pixel mode · space pauses · q quits.
"""
from __future__ import annotations

import math

from ..engine.mesh3d import (Mesh, box, cube, cylinder, dodecahedron, heightfield, hills, icosahedron, octahedron,
                             sphere, tetrahedron, torus)
from ..engine.render3d import Camera3D, Object3D, PointLight, Renderer3D
from ..engine.sector import brickwork, flagstones, planks
from ..term import Key, Scene, Surface, key_hints
from ..term.mode7 import Texture
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes

PAGES = ("solids", "shading", "depth", "field", "textures", "lamps", "land")

NIGHT = "#0c0a10"
HAZE = "#8aa0b8"
FACES = ("#d8502a", "#e0a83a", "#5a9a5a", "#4a7ac0", "#d8c8a8", "#9a5ab0")

#: Each page's camera: how far off, which way it faces and how high.
ORBITS = {"solids": (7.3, 0.0, 6.0), "shading": (7.5, 0.0, 22.0), "depth": (6.0, 25.0, 24.0),
          "textures": (7.0, 0.0, 18.0)}

#: The flying pages: where the camera starts, and how far down it looks.
STARTS = {"field": ((0, 1.7, 11.5), 0.0), "lamps": ((0, 2.2, 8.5), -12.0), "land": ((0, 6.5, 15.0), -18.0)}


def solids() -> list[Object3D]:
    """The five regular solids, three over two."""
    made = [tetrahedron(1.05), cube(1.3, FACES), octahedron(1.05), dodecahedron(0.95), icosahedron(0.95)]
    places = [(-2.5, 1.15, 0), (0, 1.15, 0), (2.5, 1.15, 0), (-1.25, -1.15, 0), (1.25, -1.15, 0)]
    return [Object3D(m, at=p) for m, p in zip(made, places)]


def shading() -> list[Object3D]:
    """A ball and a ring twice over: flat, then smooth."""
    out = []
    for x, smooth in ((-2.1, False), (2.1, True)):
        out.append(Object3D(sphere(0.85), at=(x, 0, 0), smooth=smooth))
        out.append(Object3D(torus(1.45, 0.28, "#5a9ad0", around=24), at=(x, 0, 0), smooth=smooth))
    return out


def depth() -> list[Object3D]:
    """Shapes that pass through each other, which only a depth buffer gets right."""
    return [Object3D(cube(1.5, FACES)),
            Object3D(torus(1.35, 0.3, "#e0b060", around=24)),
            Object3D(torus(1.35, 0.3, "#7a5ac0", around=24)),
            Object3D(icosahedron(0.5, "#e8e0d0"), at=(0, 0, 0))]


def field() -> list[Object3D]:
    """A tiled floor with pillars and turning gems over it, to fly among."""
    tiles, points = [], [(x * 2.0, 0.0, z * 2.0) for z in range(-6, 7) for x in range(-6, 7)]
    colors = []
    for z in range(12):
        for x in range(12):
            a = z * 13 + x
            tiles.append((a, a + 13, a + 14, a + 1))
            colors.append("#4a3a34" if (x + z) % 2 else "#64503f")
    out = [Object3D(Mesh(points, tiles, colors), two_sided=True, name="floor")]
    pillar = Mesh.join([box(0.8, 3.0, 0.8, "#8a7a68"),
                        box(1.1, 0.3, 1.1, "#a8947c").transformed(Object3D(cube(), at=(0, 1.65, 0)).placed()),
                        box(1.1, 0.3, 1.1, "#a8947c").transformed(Object3D(cube(), at=(0, -1.35, 0)).placed())])
    for x in (-7, -3, 3, 7):
        for z in (-8, -3, 2, 7):
            out.append(Object3D(pillar, at=(x, 1.5, z)))
    gems = (octahedron(0.6), icosahedron(0.6), dodecahedron(0.6, "#c04a6a"))
    for i, z in enumerate((-9, -6, -3, 0, 3)):
        out.append(Object3D(gems[i % 3], at=(0, 1.4, z), name="gem"))
    return out


def globe() -> Texture:
    """A small world map: seas, two continents, ice at the top and bottom."""
    rows = ["iiiiiiiiiiiiiiiiiiiiiiii",
            "iiwwggiiiwwwwgggggiiwwii",
            "wwwgggggwwwwggggggggggww",
            "wwwwggggwwwwwgsssggggwww",
            "wwwwwggwwwwwssssswggwwww",
            "wwwwwwgggwwwwggggwwwgwww",
            "wwwwwwggggwwwwgggwwwwwww",
            "wwwwwwgggwwwwwggwwwwggww",
            "wwwwwwggwwwwwwwwwwwwggww",
            "wwwwwwgwwwwwwwwwwwwwwwww",
            "wiiwwwwwiiiwwwwwwiiiwwww",
            "iiiiiiiiiiiiiiiiiiiiiiii"]
    return Texture(rows, {"w": "#2a5a9a", "g": "#4a8a3a", "s": "#d0b070", "i": "#e0e8f0"}, scale=0.3)


def textures() -> list[Object3D]:
    """A crate, a globe and a brick column on a stone floor."""
    floor = heightfield([[0.0] * 2] * 2, 9.0, "#6a6660", texture=flagstones())
    column = Mesh.join([cylinder(0.7, 2.4, texture=brickwork(size=2.2)),
                        cylinder(0.95, 0.25, "#a8947c").transformed(Object3D(cube(), at=(0, 1.3, 0)).placed())])
    return [Object3D(floor, at=(0, -1.3, 0)),
            Object3D(cube(1.7, texture=planks(size=1.7)), at=(-2.6, 0, 0)),
            Object3D(sphere(1.15, around=20, down=12, texture=globe()), at=(0, 0.1, 0), smooth=True),
            Object3D(column, at=(2.6, -0.1, 0), smooth=True)]


def lamps() -> tuple[list[Object3D], list[PointLight]]:
    """A dark hall of brick columns, and the two lamps that go round it."""
    out = [Object3D(heightfield([[0.0] * 15] * 15, 1.3, "#6a6660", flagstones()), smooth=True)]
    stone = "#8a8274"
    column = Mesh.join([cylinder(0.6, 3.0, "#8a5a40", around=12, texture=brickwork(size=1.9)),
                        box(1.6, 0.35, 1.6, stone).transformed(Object3D(cube(), at=(0, -1.55, 0)).placed()),
                        cylinder(0.62, 0.4, stone, around=12, top=0.9).transformed(
                            Object3D(cube(), at=(0, 1.55, 0)).placed())])
    for x in (-3.5, 3.5):
        for z in (-5, 0, 5):
            out.append(Object3D(column, at=(x, 1.7, z), smooth=True))
    lights = [PointLight(reach=10.0, strength=2.6), PointLight(reach=10.0, strength=2.6)]
    for color in ("#ffd070", "#ffb050"):
        out.append(Object3D(octahedron(0.16, color), glow=True, name="lamp"))
    return out, lights


def land() -> list[Object3D]:
    """Hills by a sea, with trees on the lower slopes."""
    ground = hills(size=36, cells=24, height=5.0, seed=11, scale=10)
    tree = Mesh.join([cylinder(0.5, 1.5, "#2e5a26", around=6, top=0).transformed(
                          Object3D(cube(), at=(0, 1.15, 0)).placed()),
                      cylinder(0.12, 0.5, "#6a4a2e", around=4).transformed(
                          Object3D(cube(), at=(0, 0.25, 0)).placed())])
    out = [Object3D(ground, smooth=True, name="ground")]
    for i, p in enumerate(ground.vertices):
        if 0.7 < p.y < 2.2 and (i * 2654435761 >> 7) % 7 == 0:
            out.append(Object3D(tree, at=p, turn=(0, i * 40, 0), name="tree"))
    return out


class Space3DScene(Scene):
    """The gallery."""
    animated = True
    key_releases = True
    key_latch = 0.4                    # without releases, moving stops soon after you turn

    def __init__(self, mode: str | None = None):
        self.page = 0
        self.t = 0.0
        self.paused = False
        self.show_depth = False
        self.modes = pixel_modes()
        self.mode = mode or pixel_mode()
        if self.mode not in self.modes:
            self.modes += (self.mode,)
        hall, lights = lamps()
        self.things = [solids(), shading(), depth(), field(), textures(), hall, land()]
        self.renderers = [Renderer3D(fog_start=4, fog_end=22) for _ in PAGES]
        self.renderers[5] = Renderer3D(None, 0.16, lights=lights, fog=NIGHT, fog_start=7, fog_end=26)
        self.renderers[6] = Renderer3D((-2, 1.6, 1), 0.3, fog=HAZE, fog_start=9, fog_end=36)
        self.orbits: dict[str, list[float]] = {}
        self.cameras = [Camera3D() for _ in PAGES]
        for i in range(len(PAGES)):
            self.reset(i)
        self.spin()

    @property
    def camera(self) -> Camera3D:
        return self.cameras[self.page]

    @property
    def renderer(self) -> Renderer3D:
        return self.renderers[self.page]

    def reset(self, page: int | None = None) -> None:
        """A page's camera (this one's by default) back where it started."""
        page = self.page if page is None else page
        name = PAGES[page]
        if name in ORBITS:
            self.orbits[name] = list(ORBITS[name])
            self.cameras[page] = Camera3D(fov=60).orbit((0, 0, 0), *ORBITS[name])
        else:
            at, down = STARTS[name]
            self.cameras[page] = Camera3D(at, pitch=down, fov=75)

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if len(k) == 1 and k.isdigit() and 1 <= int(k) <= len(PAGES):
            self.page = int(k) - 1
        elif k == "s":
            r = self.renderer
            r.smooth = not r.smooth
            for o in self.things[self.page]:                   # the shading page's two sides change places
                if o.smooth is not None:
                    o.smooth = not o.smooth
            self.app.toast("shading changed", "info", 1.2)
        elif k == "t":
            self.renderer.textures = not self.renderer.textures
        elif k == "g":
            r = self.renderer
            r.fog = (HAZE if PAGES[self.page] == "land" else NIGHT) if r.fog is None else None
        elif k == "b":
            self.renderer.cull = not self.renderer.cull
            self.app.toast("back faces left out" if self.renderer.cull else "back faces drawn too", "info", 1.2)
        elif k == "z":
            self.show_depth = not self.show_depth
        elif k == "c":
            self.reset()
        elif k == "m":
            self.mode = self.modes[(self.modes.index(self.mode) + 1) % len(self.modes)]
            self.app.toast(f"pixel mode: {self.mode}", "info", 1.2)
        elif k == "space":
            self.paused = not self.paused
        elif k in ("q", "escape"):
            self.app.quit()
        elif k in ("+", "=", "-") and PAGES[self.page] in self.orbits:
            o = self.orbits[PAGES[self.page]]
            o[0] = max(2.0, min(20.0, o[0] * (1.12 if k == "-" else 1 / 1.12)))
        elif k in ("left", "right", "up", "down", "a", "d", "r", "f"):
            pass                                                # read as held keys in update
        else:
            return False
        return True

    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        if not self.paused:
            self.t += dt
        held = self.app.held
        across, along = held.axis("left", "right"), held.axis("down", "up")
        name = PAGES[self.page]
        cam = self.camera
        if name in self.orbits:
            o = self.orbits[name]
            o[1] = (o[1] - across * 80 * dt) % 360
            o[2] = max(-89.0, min(89.0, o[2] + along * 60 * dt))
            cam.orbit((0, 0, 0), *o)
        else:
            cam.turn(across * 100 * dt, held.axis("f", "r") * 60 * dt)
            cam.move(along * 6 * dt, held.axis("a", "d") * 5 * dt)
        self.spin()

    def spin(self) -> None:
        """Turn everything to where it is at this moment."""
        t = self.t
        for i, o in enumerate(self.things[0]):
            o.turn = (t * 31 + i * 20, t * 43 + i * 35, 0)
        for i, o in enumerate(self.things[1]):
            o.turn = (62 + 24 * (i % 2) * _wave(t * 0.2), t * 40, 0) if i % 2 else (0, t * 25, 0)
        a, b, c, d = self.things[2]
        a.turn = (t * 20, t * 33, 0)
        b.turn = (90 + t * 40, 0, 0)
        c.turn = (0, t * 26, 90)
        d.at = (0, 1.25 * _wave(t * 0.16), 0)
        d.turn = (t * 60, t * 40, 0)
        for i, o in enumerate(o for o in self.things[3] if o.name == "gem"):
            o.turn = (0, t * 60 + i * 30, 15)
            x, _, z = o.at
            o.at = (x, 1.4 + 0.25 * _wave(t * 0.3 + i * 0.2), z)
        crate, ball, column = self.things[4][1:]
        crate.turn, ball.turn, column.turn = (t * 17, t * 29, 0), (0, t * 24, 12), (0, -t * 15, 0)
        for i, (o, lamp) in enumerate(zip((o for o in self.things[5] if o.name == "lamp"), self.renderers[5].lights)):
            a = t * (0.7 if i else -0.5) + i * 2.0
            o.at = lamp.at = (math.sin(a) * (2.2 + 3 * i), 1.7 + 0.4 * math.sin(a * 2.3), math.cos(a) * 4 + 0.5)

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        r = self.renderer
        c = PixelCanvas.for_cells(W, H, self.mode, fill=HAZE if PAGES[self.page] == "land" else NIGHT)
        r.draw(c, self.camera, self.things[self.page])
        if self.show_depth:
            self.paint_depth(c)
        c.draw(s, 0, 1)
        if PAGES[self.page] == "shading" and H > 6:
            left, right = ("smooth", "flat") if r.smooth else ("flat", "smooth")
            for x, label in ((W * 3 // 10, left), (W * 7 // 10, right)):
                if not (self.orbits["shading"][1] + 90) % 360 < 180:       # seen from behind they've swapped
                    label = left if label == right else right
                s.text(x - len(label) // 2, s.height - 2, label, "#8a98b0")
        s.text(0, 0, " " * W, "on #10141c")
        x = 1
        for i, page in enumerate(PAGES):
            label = f" {i + 1} {page} "
            s.text(x, 0, label, "bold #10141c on #e0b060" if i == self.page else "#c8b890 on #10141c")
            x += len(label) + 1
        info = f"{r.drawn} triangles" + (" · fog" if r.fog else "") + ("" if r.textures else " · plain") + \
            ("" if r.cull else " · backs") + (" · depth" if self.show_depth else "") + " "
        if x + len(info) <= W:
            s.text(W - len(info), 0, info, "#8a98b0 on #10141c")
        move = [("↑↓", "fly"), ("←→", "turn"), ("ad", "aside"), ("rf", "look")] if PAGES[self.page] in STARTS else \
            [("←→↑↓", "go round"), ("+-", "nearer")]
        key_hints(s, s.height - 1, [("1–7", "page"), *move, ("s", "shade"), ("t g", "look"), ("z", "depth"),
                                    ("q", "quit"), ("m", "pixels"), ("space", "pause"), ("c", "reset"), ("b", "backs")], 1)

    def paint_depth(self, c: PixelCanvas) -> None:
        """The depth buffer instead of the colours: the nearer, the brighter."""
        shown = [d for d in self.renderer.depth if d]
        if not shown:
            return
        near, far = max(shown), min(shown)
        greys = ["#%02x%02x%02x" % (v, v, min(255, v + 12)) for v in range(32, 249, 8)]
        k = (len(greys) - 1) / max(1e-9, near - far)
        for i, d in enumerate(self.renderer.depth):
            c.px[i] = greys[int((d - far) * k)] if d else NIGHT


def _wave(turns: float) -> float:
    """-1 to 1 and back, once a turn, easing at the ends."""
    t = turns % 1.0 * 2
    t = t if t <= 1 else 2 - t
    return t * t * (3 - 2 * t) * 2 - 1


__all__ = ["Space3DScene", "PAGES", "solids", "shading", "depth", "field", "textures", "lamps", "land", "globe"]
