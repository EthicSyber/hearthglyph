"""Tutorial 22: a fighting game of your own, the Lantern Yard.

Wick the lamplighter fights in the yard behind the lamp office: the sample fighter with a new
look, a costume, and a move of Wick's own, the Lamp Swing (↓↙← x), with its own frame data, hit
box and picture. Beat Soot, then the Smith, for Wick's ending; or fight one match, train, try
the combo trials, or save Wick as a file to open in the fighter and move editors.

    python examples/t22_yard.py                 # the ladder: Soot, then the Smith
    python examples/t22_yard.py --versus        # one match against Soot (--level 1-8)
    python examples/t22_yard.py --training      # a dummy, and Wick's trials (--trials)
    python examples/t22_yard.py --save wick.json   # Wick as a file: hearthglyph moveedit wick.json
"""
from __future__ import annotations

import argparse
from dataclasses import replace

from hearthglyph.engine.arcade import ArcadeScene, ladder
from hearthglyph.engine.fight import TRAINEE, Box, Character, Command, Move
from hearthglyph.engine.fightart import POSES, Look, sample_art
from hearthglyph.engine.stage import Layer, Stage
from hearthglyph.engine.training import TrainingScene
from hearthglyph.engine.trials import Trial, TrialsScene
from hearthglyph.engine.versus import VersusScene
from hearthglyph.term import App

# ------------------------------------------------------------------------- Wick's move
SWING = Move("lamp swing", startup=11, active=4, recovery=20, damage=95, chip=12,
             hitstun=20, blockstun=12, pushback=12, knockdown=True, tracks=True,
             hit=(Box(4, 18, 34, 18),))


def wick() -> Character:
    """The sample fighter as Wick: a new look and costume, and the Lamp Swing."""
    look = Look(gi="#2a3458", gi_shade="#1a2038", belt="#f0c060", hair="#d8d0c0")
    art = sample_art(look)
    art.poses["swing"] = replace(POSES["heavy"], lean=18, f_arm=100, f_fore=95)
    art.redraw(["swing"])
    art.moves["lamp swing"] = {"startup": ["heavy_ready"], "active": ["swing"], "recovery": ["heavy", "idle"]}
    art.costumes["ember"] = {"b": "#8a2a24", "c": "#5a1a18", "d": "#f0c060"}
    return replace(TRAINEE, name="Wick", hp=950,
                   moves={**TRAINEE.moves, "lamp swing": SWING},
                   commands=(*TRAINEE.commands, Command("214", "x", "lamp swing")),
                   art=art)


# ---------------------------------------------------------------------- the others
def soot() -> Character:
    return replace(TRAINEE, name="Soot", walk=1.9,
                   art=sample_art(Look(gi="#3a3a3a", gi_shade="#242424", belt="#e07a2a", hair="#1a1414")))


def smith() -> Character:
    """The boss: big, slow, and hits hard."""
    look = Look(gi="#6a3a2a", gi_shade="#4a2618", belt="#2a2a2a", skin="#b07a5a", skin_shade="#7a4a38",
                torso=17.0, thigh=13.0, upper_arm=10.0, forearm=10.5, head=4.6)
    heavier = {name: replace(m, damage=round(m.damage * 1.3)) for name, m in TRAINEE.moves.items()}
    return replace(TRAINEE, name="the Smith", hp=1400, walk=1.2, back=0.9, moves=heavier,
                   stand_hurt=(Box(-9, 0, 18, 46),), art=sample_art(look))


# ------------------------------------------------------------------------- the stage
YARD = Stage("Lantern Yard", sky=("#10142a", "#2a2a50", "#6a4a60", "#d08a60"),
             floor="#4a3a2a", edge="#7a6448", lines="#2a2018", pattern="boards",
             layers=[Layer("stars", 0.05, "#f0e8d0", count=40, seed=3),
                     Layer("hills", 0.2, "#24203a", size=36, seed=6),
                     Layer("prop", 0.5, prop="house", x=90, y=0, size=34, gap=150),
                     Layer("band", 0.85, "#5a4030", y=0, size=10, style="planks"),
                     Layer("prop", 0.9, prop="lantern", x=30, y=44, size=24, gap=80)])

ENDINGS = {"Wick": "The Smith's hammer rings once more, and is still. [pause=0.4]Wick lights the "
                   "yard's last lamp, and the whole street [glow]glows[/glow]."}

TRIALS = [Trial("Into the swing", ("jab", "lamp swing"), "Jab, then ↓↙← x as it connects."),
          Trial("Kick, swing", ("kick", "lamp swing"), "Kick, then ↓↙← x as it hits.")]


# ------------------------------------------------------------------------- the modes
def climb() -> ArcadeScene:
    plan = ladder(wick(), [soot()], boss=smith(), stages=[YARD], start=2, top=3, endings=ENDINGS, seed=1)
    return ArcadeScene(wick(), plan)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Tutorial 22: the Lantern Yard")
    ap.add_argument("--versus", action="store_true", help="one match against Soot")
    ap.add_argument("--level", type=int, default=3, choices=range(1, 9), help="the computer's level")
    ap.add_argument("--training", action="store_true", help="a dummy to practise on")
    ap.add_argument("--trials", action="store_true", help="Wick's combo trials")
    ap.add_argument("--save", metavar="FILE", help="save Wick as a fighter file, and stop")
    args = ap.parse_args(argv)
    if args.save:
        wick().save(args.save, compact=True)
        print(f"saved {args.save}: hearthglyph fighteredit {args.save}  (or moveedit)")
        return 0
    if args.versus:
        scene = VersusScene(wick(), soot(), level=args.level, stage=YARD)
    elif args.training:
        scene = TrainingScene(wick(), stage=YARD)
    elif args.trials:
        scene = TrialsScene(wick(), trials=TRIALS, stage=YARD)
    else:
        scene = climb()
    App(scene).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
