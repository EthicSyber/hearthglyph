"""Tutorial 24: a fight in true 3D, the Cold Smithy.

The smith's forge has gone out, and ember beetles have come up through the cracks to feed on what
heat is left. Cross the yard, take the smith's hammer from the anvil, and put down the bellows
golem: it carries the key to the back gate, and it calls beetles to help it as it's hurt. Bolts
glance off the beetles' shells; the hammer cracks them.

    python examples/t24_smithy.py               # play
    python examples/t24_smithy.py --save smithy # the level, the armoury and the models as files
    python examples/t24_smithy.py --edit        # the level editor on smithy/the-cold-smithy.json
"""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

from hearthglyph.engine import Stats
from hearthglyph.engine.armoury3d import Armoury3D
from hearthglyph.engine.kit3d import Kit3D
from hearthglyph.engine.level3d import ARMOURY, Level3D
from hearthglyph.engine.shoot3d import FOES, FoeKind3D, Shooter3D, Weapon3D
from hearthglyph.term import App

TITLE = "The Cold Smithy"
HERE = Path("smithy")


# ----------------------------------------------------------------------- a beetle, made of pieces
def beetle() -> Kit3D:
    """An ember beetle: a shell, a head, six legs and glowing spots, with five movements."""
    k = Kit3D("ember beetle")
    k.add("ball", low=(-0.28, 0.12, -0.36), high=(0.28, 0.42, 0.3), color="#5a1a12", part="body")      # the shell
    k.add("box", low=(-0.03, 0.38, -0.34), high=(0.03, 0.43, 0.28), color="#1a0a08", part="body")      # where it opens
    for x, z in ((-0.12, -0.12), (0.12, -0.12), (-0.1, 0.1), (0.1, 0.1)):
        k.add("ball", low=(x - 0.05, 0.36, z - 0.05), high=(x + 0.05, 0.43, z + 0.05), color="#ff8a2a", glow=True, part="body")
    k.add("box", low=(-0.12, 0.14, 0.26), high=(0.12, 0.3, 0.44), color="#2a0e0a", part="head")
    for x in (-0.06, 0.06):
        k.add("box", low=(x - 0.04, 0.12, 0.42), high=(x + 0.04, 0.16, 0.56), color="#c8a070", part="head", turn=-x * 200)
    for i, z in enumerate((-0.18, 0.0, 0.18)):
        for side, x in (("l", -1), ("r", 1)):
            lo, hi = sorted((x * 0.22, x * 0.44))
            k.add("box", low=(lo, 0.0, z - 0.025), high=(hi, 0.24, z + 0.025), color="#2a0e0a", part=f"leg_{side}{i}")
    k.joint("body", (0, 0.25, 0))
    k.joint("head", (0, 0.24, 0.28), "body")
    for i, z in enumerate((-0.18, 0.0, 0.18)):
        for side, x in (("l", -1), ("r", 1)):
            k.joint(f"leg_{side}{i}", (x * 0.22, 0.22, z), "body")

    def movement(name: str, length: float, loop: bool, keys: dict[str, list[tuple[float, tuple]]]) -> None:
        k.clips.append({"name": name, "length": length, "loop": loop, "smooth": True, "when": "always",
                        "keys": [{"part": part, "at": at, "turn": list(turn[:3]), "move": list(turn[3:]) or [0, 0, 0]}
                                 for part, steps in keys.items() for at, turn in steps]})
    legs = [f"leg_{s}{i}" for i in range(3) for s in "lr"]
    movement("idle", 2.0, True, {"head": [(0, (0, -10, 0)), (1, (0, 10, 0)), (2, (0, -10, 0))]})
    movement("walk", 0.4, True, {leg: [(0, (0, 25 * (-1) ** n, 0)), (0.2, (0, -25 * (-1) ** n, 0)), (0.4, (0, 25 * (-1) ** n, 0))]
                                 for n, leg in enumerate(legs)})
    movement("attack", 0.5, False, {"body": [(0, (0, 0, 0)), (0.2, (-20, 0, 0, 0, 0.08, -0.1)), (0.32, (10, 0, 0, 0, 0, 0.25)),
                                            (0.5, (0, 0, 0))]})
    movement("hurt", 0.3, False, {"body": [(0, (0, 0, 0)), (0.1, (-12, 15, 0)), (0.3, (0, 0, 0))]})
    movement("fall", 0.6, False, {"body": [(0, (0, 0, 0)), (0.6, (0, 0, 180, 0, 0.3, 0))]})
    k.check()
    return k


def hammer() -> Kit3D:
    """The smith's hammer, pointing towards +z as it's held, with its face downward."""
    k = Kit3D("smith's hammer")
    k.add("box", low=(-0.02, -0.02, -0.2), high=(0.02, 0.02, 0.6), surface="planks", color="#6a4428", name="haft")
    k.add("box", low=(-0.05, -0.16, 0.5), high=(0.05, 0.06, 0.64), color="#4a4e56", name="head")
    k.add("box", low=(-0.06, -0.19, 0.49), high=(0.06, -0.16, 0.65), color="#8a909a", name="face")
    k.add("wedge", low=(-0.04, 0.06, 0.52), high=(0.04, 0.14, 0.62), color="#4a4e56", name="peen")
    return k


# ----------------------------------------------------------------------- the armoury
def armoury(folder: Path) -> Armoury3D:
    """The hammer, the beetles and the bellows golem; their models are files in ``folder``."""
    smith = Weapon3D("smith's hammer", "swing", "hammer.obj", damage=40, reach=2.2, every=0.8, push=6, hits="blunt",
                      sound="thud", held=(0.31, -0.2, 0.4, 0.75))
    shell = (("pierce", 0.3), ("blunt", 1.5))                     # bolts glance off; a hammer cracks it
    ember = FoeKind3D("ember beetle", "beetle.obj", hp=30, speed=3.8, damage=7, reach=1.3, every=1.0, windup=0.3,
                      height=0.5, radius=0.4, scale=1.3, flinch=0.5, sound="hiss", takes=shell)
    golem = replace(FOES["golem"], name="bellows golem", hp=240, summons="ember beetle", summon_at=(0.66, 0.33),
                    takes=(("pierce", 0.5), ("blunt", 1.3)))
    return Armoury3D([smith], [ember, golem], folder)


# ----------------------------------------------------------------------- the level
def level(folder: Path = HERE) -> Level3D:
    """The yard, the smithy and the back gate."""
    lv = Level3D(TITLE, sky="dusk", start=(0, 0, 14, 0), intro="The forge is cold. Find the hammer on the anvil.", fog=40)
    lv.folder = folder
    lv.armoury = armoury(folder)
    lv.add("block", low=[-12, -1, -16], high=[12, 0, 18], surface="cobbles", name="the yard")
    for low, high in (([-12, 0, -16], [-11, 3, 18]), ([11, 0, -16], [12, 3, 18]), ([-12, 0, 17], [12, 3, 18])):
        lv.add("block", low=low, high=high, surface="stonework", name="yard wall")
    lv.add("room", low=[-8, 0, -12], high=[8, 4.5, -2], name="the smithy", surface="brickwork", floor="flagstones")
    lv.add("hole", low=[-1.2, 0.4, -2.4], high=[1.2, 2.9, -1.6])                 # its front door, open
    lv.add("block", low=[-1, 0.4, -8], high=[1, 1.1, -7], surface="iron", name="the anvil")
    lv.add("weapon", at=[0, 1.1, -7.2], weapon="smith's hammer")
    lv.add("block", low=[-12, 0, -16], high=[-1.2, 4, -15], surface="stonework", name="back wall")
    lv.add("block", low=[1.2, 0, -16], high=[12, 4, -15], surface="stonework", name="back wall")
    lv.add("door", low=[-1.2, 0, -16], high=[1.2, 3, -15], surface="iron", key="back gate", name="the back gate")
    lv.add("block", low=[-12, -1, -24], high=[12, 0, -16], surface="grass", name="the lane")
    lv.add("exit", low=[-1.5, 0, -22], high=[1.5, 3, -20])
    lv.add("foe", at=[0, 0.4, -10], foe="bellows golem", turn=180, carries="back gate", name="the bellows golem")
    for x, z in ((-5, 6), (4, 3), (-3, -5), (5, -9)):
        lv.add("foe", at=[x, 0.4 if z < -2 else 0, z], foe="ember beetle", turn=180)
    lv.add("weapon", at=[3, 0, 12], weapon="crossbow")
    lv.add("supply", at=[-6, 0, 10], supply="bolts")
    lv.add("supply", at=[6.5, 0.4, -4], supply="health")
    for x in (-7.5, 7.5):
        lv.add("prop", prop="torch", at=[x, 2.2, -7], turn=90 if x < 0 else -90)
    lv.add("prop", prop="well", at=[-6, 0, 2])
    lv.add("prop", prop="barrel", at=[9, 0, 12])
    lv.add("lamp", at=[0, 3.5, -10], reach=9)
    return lv


# ----------------------------------------------------------------------- the game
class Smithy(Shooter3D):
    """The level, with a best time kept between plays (``records`` off for playtests and tests)."""

    def __init__(self, lv: Level3D | None = None, records: Stats | None = None, **more):
        self.records = records if records is not None else Stats("cold-smithy")
        super().__init__(lv or level(), weapons=("sword",), on_finish=self.out, **more)

    def out(self, seconds: float) -> None:
        if self.records.best("time", round(seconds, 2), lower=True):
            self.say(f"A new best: out in {seconds:.1f} s.")


def save(folder: Path = HERE) -> list[Path]:
    """Write the level, its armoury and the two models, for the level, armoury and model editors."""
    folder.mkdir(parents=True, exist_ok=True)
    lv = level(folder)
    return [beetle().save(folder / "beetle.obj"), hammer().save(folder / "hammer.obj"), lv.armoury.save(folder / ARMOURY),
            lv.save(folder / "the-cold-smithy.json")]


def main() -> None:
    if "--save" in sys.argv:
        folder = Path(sys.argv[sys.argv.index("--save") + 1]) if len(sys.argv) > sys.argv.index("--save") + 1 else HERE
        for path in save(folder):
            print(f"wrote {path}")
        return
    if "--edit" in sys.argv:
        from hearthglyph.bench.worldedit import WorldEditor
        if not (HERE / "the-cold-smithy.json").exists():
            save()
        App(WorldEditor(HERE / "the-cold-smithy.json", play_with=lambda lv, **more: Smithy(lv, Stats("cold-smithy", save=False), **more)),
            title=f"{TITLE} · level editor").run()
        return
    if not (HERE / "beetle.obj").exists():                        # the models have to be files to be loaded
        save()
    App(Smithy(), fps=30, title=TITLE).run()


if __name__ == "__main__":
    main()
