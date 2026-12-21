"""The model viewer: a 3D model on a turntable, playing its clips
(:mod:`hearthglyph.engine.model3d`).

    hearthglyph models              # the samples, then every prop
    hearthglyph models barrel       # one of them
    hearthglyph models knight.obj   # a file of yours, read again whenever you save it

←→ ↑↓ or drag go round and over · + - or the wheel nearer or further · tab the next clip ·
space pauses · , . a step back or on · p picks out each part in turn · n the next sample or prop ·
s flat or smooth · t textures · z spins the turntable or not · c the camera back ·
m pixel mode · q quits.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from ..engine.math3d import Vec3
from ..engine.mesh3d import Mesh, cylinder
from ..engine.model3d import SAMPLES, Actor3D, Model3D, load_model
from ..engine.props3d import PROPS
from ..engine.render3d import Camera3D, Object3D, Renderer3D
from ..errors import HearthglyphException
from ..term import Key, Mouse, Scene, Surface, key_hints
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes

BACK = "#12101a"
SHELF = (*SAMPLES, *(n for n in PROPS if n != "tree"))
"""What ``n`` goes through."""
SIDE = 26
STEP = 1 / 12


class ModelView(Scene):
    """The viewer, for the samples, a file's path or a :class:`~hearthglyph.engine.model3d.Model3D`."""
    animated = True
    key_releases = True
    key_latch = 0.4

    def __init__(self, model: Any = None, mode: str | None = None):
        self.modes = pixel_modes()
        self.mode = mode or pixel_mode()
        if self.mode not in self.modes:
            self.modes += (self.mode,)
        self.renderer = Renderer3D((-1, 1.6, 2), 0.3)
        self.paused = False
        self.spinning = True
        self.chosen: str | None = None                       # the part picked out
        self.angle = 0.0
        self.rest = 0.0                                      # how long a finished clip has stood still
        self.error = ""
        self.sample = SHELF.index(model) if model in SHELF else 0
        self.path = None if model is None or model in SHELF or isinstance(model, Model3D) else Path(model)
        self._look = 0.0                                     # until the file is looked at again
        self._stamp = self._changed()
        self._drag: tuple[int, int] | None = None
        self.show(model if isinstance(model, Model3D) else load_model(self.path) if self.path else self.shelf())
        self.reset()

    # -------------------------------------------------------------- the model
    def shelf(self) -> Model3D:
        """The sample or prop that ``n`` has got to."""
        name = SHELF[self.sample]
        return PROPS[name]().model if name in PROPS else load_model(name)

    def show(self, model: Model3D, clip: str | None = None) -> None:
        """View ``model``, playing ``clip`` (its first, if you don't say)."""
        self.model = model
        clip = clip if clip in model.clips else next(iter(model.clips), None)
        self.actor = Actor3D(model, clip=clip)
        if self.chosen not in model.parts:
            self.chosen = None
        lo, hi = model.reach()                               # so nothing leaves the picture as it moves
        self.middle = Vec3(0, (lo.y + hi.y) / 2, 0)
        far = max(math.hypot(x, z) for x in (lo.x, hi.x) for z in (lo.z, hi.z))
        self.wide, self.high = far, (hi.y - lo.y) / 2
        self.size = max(math.hypot(2 * far, hi.y - lo.y), 1e-3)
        lo, hi = model.bounds
        wide = max(abs(v) for v in (lo.x, hi.x, lo.z, hi.z, self.size * 0.15)) * 1.25
        disc = cylinder(wide, self.size * 0.03, ["#4a4048", "#3a323a"], around=24)
        self.disc = Object3D(Mesh(disc.vertices, disc.faces, ["#3a323a"] * 24 + ["#4a4250", "#3a323a"]),
                             at=(0, lo.y - self.size * 0.015, 0), smooth=False)

    def reset(self) -> None:
        """The camera back where it started."""
        self.far, self.yaw, self.pitch = 1.0, 0.0, 16.0

    def _changed(self) -> int | None:
        if self.path is None:
            return None
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return None

    def reread(self) -> None:
        """Read the file again if it has changed; a bad one is reported and the last kept."""
        now = self._changed()
        if now is None or now == self._stamp:
            return
        self._stamp = now
        try:
            playing = self.actor.clip.name if self.actor.clip else None
            self.show(load_model(self.path), playing)
            self.error = ""
        except HearthglyphException as e:
            self.error = str(e)

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            return self.mouse(ev)
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("tab", "shift+tab"):
            names = list(self.model.clips)
            if names:
                i = names.index(self.actor.clip.name) if self.actor.clip else -1
                self.actor.play(names[(i + (1 if k == "tab" else -1)) % len(names)], restart=True)
        elif k == "space":
            self.paused = not self.paused
        elif k in (",", "."):
            self.paused = True
            c = self.actor.clip
            if c:
                self.actor.seek(self.actor.t + (STEP if k == "." else -STEP))
        elif k == "p":
            names = [None, *self.model.parts]
            self.chosen = names[(names.index(self.chosen) + 1) % len(names)]
        elif k == "n":
            if self.path is None:
                self.sample = (self.sample + 1) % len(SHELF)
                self.show(self.shelf())
        elif k == "s":
            self.renderer.smooth = not self.renderer.smooth
        elif k == "t":
            self.renderer.textures = not self.renderer.textures
        elif k == "z":
            self.spinning = not self.spinning
        elif k == "c":
            self.reset()
            self.angle = 0.0
        elif k in ("+", "=", "-"):
            self.zoom(k != "-")
        elif k == "m":
            self.mode = self.modes[(self.modes.index(self.mode) + 1) % len(self.modes)]
            self.app.toast(f"pixel mode: {self.mode}", "info", 1.2)
        elif k in ("q", "escape"):
            self.app.quit()
        elif k in ("left", "right", "up", "down"):
            pass                                                # read as held keys in update
        else:
            return False
        return True

    def mouse(self, ev: Mouse) -> bool:
        if ev.action in ("scroll_up", "scroll_down"):
            self.zoom(ev.action == "scroll_up")
        elif ev.action == "press" and ev.button == "left":
            self._drag = (ev.x, ev.y)
        elif ev.action == "drag" and self._drag:
            self.go_round((ev.x - self._drag[0]) * 3, (ev.y - self._drag[1]) * 5)
            self._drag = (ev.x, ev.y)
        elif ev.action == "release":
            self._drag = None
        else:
            return False
        return True

    def zoom(self, nearer: bool) -> None:
        self.far = max(0.5, min(5.0, self.far * (1 / 1.12 if nearer else 1.12)))

    def go_round(self, across: float, over: float) -> None:
        self.yaw = (self.yaw - across) % 360
        self.pitch = max(-89.0, min(89.0, self.pitch + over))

    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        held = self.app.held
        self.go_round(held.axis("left", "right") * 90 * dt, held.axis("down", "up") * 60 * dt)
        if self.spinning and not self.paused:
            self.angle = (self.angle + 24 * dt) % 360
        if not self.paused:
            self.actor.update(dt)
            if self.actor.finished:                             # play it over, after a moment
                self.rest += dt
                if self.rest > 0.7:
                    self.rest = 0.0
                    self.actor.play(self.actor.clip.name, restart=True)
        self._look += dt
        if self._look > 0.4:
            self._look = 0.0
            self.reread()

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        side = SIDE if s.width >= SIDE * 3 else 0
        W, H = s.width - side, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode, fill=BACK)
        cam = Camera3D(fov=50)
        k = math.tan(math.radians(cam.fov / 2))                 # far enough off to fit it across and up
        off = max(self.wide / k, self.high * 1.08 / (k * H * 2 / max(1, W))) + self.wide * 0.4
        cam.orbit(self.middle, max(off, 0.3) * self.far, self.yaw, self.pitch)
        self.actor.turn = self.disc.turn = (0, self.angle, 0)
        things = [self.disc, *self.actor.objects()]
        for o in things[1:]:
            part = self.model.parts[o.name]
            o.mesh, o.glow = part.mesh, part.glow
            if self.chosen is not None and o.name == self.chosen:
                o.mesh, o.glow = part.mesh.textured(None).recolored("#ff5ad0"), False
        self.renderer.draw(c, cam, things)
        c.draw(s, 0, 1)
        s.text(0, 0, " " * s.width, "on #10141c")
        s.text(1, 0, f" {self.model.name} ", "bold #10141c on #e0b060")
        if self.error:
            s.text(len(self.model.name) + 5, 0, self.error[:max(0, s.width - len(self.model.name) - 6)],
                   "#ff8a70 on #10141c")
        if side:
            self.draw_side(s.sub(W, 1, side, H))
        hints = [("←→↑↓", "go round"), ("+-", "nearer"), ("tab", "clip"), ("space", "pause"), (",.", "step"),
                 ("p", "part"), ("q", "quit"), ("s", "smooth"), ("t", "textures"), ("z", "spin"), ("m", "pixels")]
        if self.path is None:
            hints.insert(6, ("n", "next"))
        key_hints(s, s.height - 1, hints, 1)

    def draw_side(self, s: Surface) -> None:
        """What it's made of, and its clips."""
        for y in range(s.height):
            s.text(0, y, " " * s.width, "on #161320")
        m, y = self.model, 1
        lo, hi = m.bounds
        dim, lit = "#8a98b0 on #161320", "bold #ffd070 on #161320"
        for label, value in (("vertices", sum(len(p.mesh.vertices) for p in m.parts.values())),
                             ("faces", sum(len(p.mesh.faces) for p in m.parts.values())),
                             ("triangles", m.triangles), ("materials", len(m.materials)),
                             ("size", "×".join(f"{v:.1f}" for v in hi - lo))):
            s.text(2, y, f"{label:<10}{value}"[:s.width - 3], dim)
            y += 1
        y += 1
        s.text(2, y, "clips" if m.clips else "no clips", "#e0b060 on #161320")
        playing = self.actor.clip
        for c in m.clips.values():
            y += 1
            now = c is playing
            s.text(2, y, f"{'▶' if now else ' '} {c.name:<9.9} {c.length:g} s{' ↻' if c.loop else ''}"[:s.width - 3],
                   lit if now else dim)
        if playing:
            y += 1
            n = s.width - 4
            done = round(self.actor.t / playing.length * n)
            s.text(2, y, "━" * done, "#ffd070 on #161320")
            s.text(2 + done, y, "─" * (n - done), "#4a4460 on #161320")
        y += 2
        s.text(2, y, "parts", "#e0b060 on #161320")
        order = m.order
        first = 0
        room = max(1, s.height - y - 2)
        if self.chosen and len(order) > room:
            first = max(0, min(len(order) - room, [p.name for p in order].index(self.chosen) - room // 2))
        for p in order[first:first + room]:
            y += 1
            deep, up = 0, p.parent
            while up:
                deep, up = deep + 1, m.parts[up].parent
            s.text(2, y, (" " * deep * 2 + p.name)[:s.width - 3],
                   "bold #ff5ad0 on #161320" if p.name == self.chosen else dim)


__all__ = ["ModelView"]
