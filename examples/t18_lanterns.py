"""Tutorial 18 - a platformer of your own: Lantern Run.

    python examples/t18_lanterns.py            # play
    python examples/t18_lanterns.py --edit     # edit the level, F5 plays it

Light the three lanterns, and the gate to the flag opens. Everything is hearthglyph.engine:
the fixed-step loop, entities, physics, the camera, Kindle's animation, controls, a scripted
moment, a best time with a ghost, and the level editor. Keys: ← → run · ↑ or space jump (hold it
for higher) · ↓ drops through a ledge · esc quits.
"""
from __future__ import annotations

import sys
from pathlib import Path

from hearthglyph.engine import (PLATFORMER_BRUSHES, Body, Box, Brain, Brush, Camera, Controls, Director, GameScene,
                                GhostTrack, LevelEditor, LevelFile, Layer, Patrol, Physics, Position, Solid, Sprite,
                                Stats, Tiles, Trigger, Velocity, World, draw_layers, keep_best, pan_to, say,
                                spawn_ghost, wait)
from hearthglyph.engine.sample import kindle
from hearthglyph.term import App, Key, Surface, key_hints
from hearthglyph.term.store import Store

# --- the level ----------------------------------------------------------------
LEVEL = """\
; name: Lantern Run
                                                             |
                                                             |
                                                      L      |
                 L                      L           =====    |                  $
               =====                             $           |                =====                $
                                               =====         |                                    ====
  @     $ $                   e     M                   e    |                        e                   G
#######################   ##########         ###################     #######################    ################
#######################   ##########         ###################     #######################    ################
"""
LEGEND = {"#": "solid", "=": "one_way"}            # every other character places a thing
BRUSHES = PLATFORMER_BRUSHES + (Brush("L", "a lantern", "ǒ", "#8a8a8a"),
                                Brush("|", "the gate", "▓", "#8a6a40"))
RUN, JUMP = 9.0, 20.0
CONTROLS = {"left": ["left", "a"], "right": ["right", "d"], "jump": ["up", "space", "w"], "drop": ["down", "s"]}
HILLS = Layer(["      ▁▂▃▂▁              ▁▂▄▅▄▂▁          ", "  ▁▂▃▅▆▆▆▅▃▂▁       ▁▂▃▅▇██▇▅▃▂▁        "],
              style="#2e3a52", factor=0.3, at=(0, 3))


def walker(e, world, dt):
    """Walk, and turn round at walls and edges."""
    st = e[Brain].state
    x, y, w, h = world.box_of(e)
    ahead = x + w + 0.05 if st["dir"] > 0 else x - 0.05
    if e[Body].wall or st["tiles"].at(ahead, y + h + 0.5) is None:
        st["dir"] = -st["dir"]
    e[Velocity].dx = 3 * st["dir"]


# --- the game -----------------------------------------------------------------
class LanternRun(GameScene):
    rate = 60                                       # logic steps a second, whatever the frame rate

    def __init__(self, text: str = LEVEL, back=None, store: Store | None = None):
        self.back = back                            # set when the level editor is playing it
        self.store = store if store is not None else Store("lantern-run")
        self.stats = Stats("lantern-run")
        self.controls = Controls("lantern-run", CONTROLS)
        self.message = ""
        self.won = False
        self.elapsed = 0.0
        level = LevelFile.parse(text)
        self.tiles = Tiles(level.rows, legend=LEGEND)
        self.world = World()
        self.physics = Physics(self.tiles, gravity=60, on_touch=self.touch).attach(self.world)
        self.director = Director().attach(self.world)
        self.lanterns, self.gate, start = [], [], (2, 2)
        for y, row in enumerate(level.rows):
            for x, ch in enumerate(row):
                if ch == "@":
                    start = (x - 1, y - 2)          # his feet on the @
                elif ch == "$":
                    self.world.spawn(Position(x, y), Trigger(), Sprite("$", "bold #ffd24a"), tags=("coin",))
                elif ch == "L":
                    self.lanterns.append(self.world.spawn(Position(x, y), Trigger(once=True),
                                                          Sprite("ǒ", "#8a8a8a"), tags=("lantern",)))
                elif ch == "|":
                    self.gate.append(self.world.spawn(Position(x, y), Box(1, 1), Solid(), Sprite("▓", "#8a6a40")))
                elif ch == "e":
                    self.world.spawn(Position(x, y), Box(2, 1), Body(), Velocity(), Sprite("ᴥᴥ", "bold #c070e0"),
                                     Brain(walker, {"tiles": self.tiles, "dir": -1}), tags=("foe",))
                elif ch == "M":
                    self.world.spawn(Position(x, y), Box(4, 1), Solid(one_way=True), Sprite("▀▀▀▀", "#c8a060"),
                                     Patrol([(x, y), (x + 5, y)], speed=3, wait=0.5))
                elif ch == "G":
                    self.world.spawn(Position(x, y - 1), Box(1, 2), Trigger(), Sprite("⚑\n┃", "bold #ffd27a"),
                                     tags=("goal",))
        self.start = start
        self.hero = self.world.spawn(Position(*start), Box(2, 3, ox=1), Body(), Velocity(), kindle(sword=False))
        self.camera = Camera(self.hero, deadzone=(10, 4), lookahead=0.2, bounds=Camera.bounds_of(self.tiles))
        self.track = GhostTrack.recording(self.world, self.hero, self.rate)
        best = None if back else self.store.load("ghost", default=None)
        if best:
            spawn_ghost(self.world, GhostTrack.from_data(best), layers=list(kindle(sword=False).layers))

    # what touching things does
    def touch(self, body, other) -> None:
        if body != self.hero:
            return
        if other.tagged("coin"):
            other.destroy()
            self.stats.add("coins")
        elif other.tagged("lantern"):
            other[Sprite].glyph, other[Sprite].style = "ǒ", "bold #ffcf5a"
            other.untag("lantern")
            lit = sum(not e.tagged("lantern") for e in self.lanterns)
            self.message = f"{lit} of {len(self.lanterns)} lanterns lit"
            if lit == len(self.lanterns):
                self.director.start(self.open_gate, name="cutscene")
        elif other.tagged("foe"):
            self.hero[Position].jump(*self.start)   # back to the start
            self.camera.snap()
        elif other.tagged("goal") and not self.won:
            self.finish()

    def open_gate(self, d):
        """A scripted moment: the camera goes to the gate, it sinks, and back to the hero."""
        if not self.gate:
            return
        x, y = tuple(self.gate[-1][Position])
        yield pan_to(self.camera, x, y, seconds=0.8)
        yield say("The gate grinds open.", seconds=1.2)
        for block in self.gate:                     # top first, one block at a time
            yield wait(0.12)
            block.destroy()
            self.camera.shake(0.15)
        self.camera.release()
        yield wait(0.3)

    def finish(self) -> None:
        self.won = True
        self.track.stop()
        if self.back is not None:                   # a playtest: nothing is kept
            self.message = "Made it! esc goes back to the editor."
            return
        new_best = self.stats.best("time", round(self.elapsed, 2), lower=True)
        keep_best(self.store, "ghost", self.track)
        self.stats.save()
        self.message = f"Made it in {self.elapsed:.1f} s" + (" — a new best!" if new_best else "!")

    # --- each step: input, then the world
    def fixed_update(self, dt: float) -> None:
        act = self.controls.read(self.keys)
        hero = self.hero
        if self.won or self.director.running("cutscene"):
            hero[Velocity].dx = 0                    # no control while the gate opens
        else:
            hero[Velocity].dx = RUN * act.axis("left", "right")
            if act.tapped("jump"):
                self.physics.jump(hero, JUMP)
            if act.let_go("jump"):
                self.physics.cut_jump(hero)          # a short tap is a short hop
            if act.tapped("drop"):
                self.physics.drop(hero)
        self.world.step(dt)
        self.camera.update(dt)
        if not self.won:
            self.elapsed += dt
        if hero[Position].y > self.tiles.height + 4:   # fell into a pit
            hero[Position].jump(*self.start)
            self.camera.snap()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            if self.back is not None:
                self.back()
            else:
                self.stats.save()
                self.app.quit()
            return True
        return False

    # --- drawing, between steps
    def draw(self, s: Surface) -> None:
        origin = self.camera.origin(self.alpha, s)
        draw_layers(s, [HILLS], origin)
        self.tiles.draw(s, origin, look={"solid": ("█", "#5a4c43"), "one_way": ("▔", "#c8a060")})
        self.world.draw(s, self.alpha, origin=origin)
        self.director.draw_speech(s, origin)
        s.text(1, 0, f"{self.elapsed:5.1f} s", "#c8d0d8")
        best = self.stats.get("time")
        if best is not None:
            s.text(10, 0, f"best {best:.1f} s", "#7d8d99")
        if self.message:
            s.text(1, 1, self.message, "#ffcf5a")
        key_hints(s, s.height - 1, [("←→", "run"), ("↑", "jump"), ("↓", "drop"), ("esc", "quit")], 1)


# --- the level editor ---------------------------------------------------------
def editor(path: str = "lantern-run.txt") -> LevelEditor:
    """Edit a copy of the level; F5 plays it in LanternRun."""
    level = LevelFile.load(path) if Path(path).exists() else LevelFile.parse(LEVEL)
    return LevelEditor(path, brushes=BRUSHES, playtest=lambda text, back: LanternRun(text, back=back), level=level)


def make_scene():
    return LanternRun()


def main() -> None:
    if "--edit" in sys.argv:
        App(editor(), title="Lantern Run · level editor").run()
    else:
        App(LanternRun(), title="Lantern Run").run()


if __name__ == "__main__":
    main()
