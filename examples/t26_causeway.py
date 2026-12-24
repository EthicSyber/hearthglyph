"""Tutorial 26: grid tactics, the Greyfen causeway.

Black knights hold the old causeway over the Greyfen, with archers in the watchtower at its far
end. Lead the white knights across: fell their captain, keep yours alive, and use the halberdier,
a job of this tutorial's own, to strike over a friend's shoulder.

    python examples/t26_causeway.py                  # the battle
    python examples/t26_causeway.py --hard 2         # their side two levels stronger
    python examples/t26_causeway.py --save causeway  # the battle and the jobs as files
    python examples/t26_causeway.py --edit           # the battle-map editor on causeway/battle.json
"""
from __future__ import annotations

import sys
from pathlib import Path

from hearthglyph.bench.tactics_ui import TacticsScene
from hearthglyph.engine import Stats
from hearthglyph.engine.tactics import JOBS, STATS, Battle, Job, Placed, TacticsMap, jobs_to_data, save_jobs, \
    save_tactics
from hearthglyph.term import App

TITLE = "The Greyfen causeway"
HERE = Path("causeway")

# --------------------------------------------------------------------- the board, as text
ROWS = [
    '""""""""....##F##.""',
    '"~~~""""....#F.F#.""',
    '"~~~~"""..T.##.##...',
    '""~~""".,,,,,,,,,...',
    '"""""".,,"""""""....',
    '"""~~""",""~~~""TT..',
    '""~~~~"",""~~~""TT..',
    '"""~~""",,""""".....',
    '..TT""""",,,,,,.....',
    '.TTT"""".........^^.',
]
HEIGHTS = [
    "00000000000022222000",
    "00000000000022222000",
    "00000000001022222000",
    "00000000111111111000",
    "00000001100000000000",
    "00000000100000000000",
    "00000000100000000000",
    "00000000110000000000",
    "00110000011111100000",
    "01110000000000000110",
]


# ------------------------------------------------------------------ a job of your own
HALBERDIER = Job("halberdier", "H", 24, 8, 8, 0, 2, 4, 7, 4, 1, "lance", (1, 2), title="Halberdier",
                 about="A long blade on a pole: it strikes from one or two tiles away, over a friend.",
                 growth={"hp": 70, "atk": 45, "defence": 40, "res": 15, "speed": 25, "skill": 40})


def jobs() -> dict[str, Job]:
    """Every job: hearthglyph's ten and the halberdier."""
    return {**JOBS, "halberdier": HALBERDIER}


# ------------------------------------------------------------------- who stands where
def battle() -> TacticsMap:
    """The causeway, with each side's units and the goal."""
    units = [
        Placed("knight", 1, 2, 9, "n", "Aldric", leader=True, look="hero"),
        Placed("halberdier", 1, 3, 8, "n", "Garrow"),
        Placed("swordsman", 1, 1, 8, "n", "Lisle"),
        Placed("archer", 1, 0, 9, "n", "Fen"),
        Placed("cleric", 1, 4, 9, "n", "Mara"),
        Placed("flier", 1, 6, 9, "n", "Wynn", look="griffon"),
        Placed("fighter", 2, 14, 1, "s", "Harrow", leader=True),
        Placed("archer", 2, 13, 1, "s"),
        Placed("archer", 2, 15, 1, "s"),
        Placed("soldier", 2, 12, 3, "w"),
        Placed("knight", 2, 9, 3, "w"),
        Placed("thief", 2, 16, 6, "w"),
    ]
    return TacticsMap(ROWS, HEIGHTS, units, goal="leader", title=TITLE,
                      about="Cross the causeway and fell Harrow, by the watchtower.",
                      jobs=jobs_to_data(jobs()), factions={1: "white", 2: "black"})


# -------------------------------------------------------------------------- playing it
def harder(levels: int):
    """A ``prepare`` for the lab: the other side's units ``levels`` levels on."""
    def prepare(b: Battle) -> None:
        for u in b.units:
            if u.team != 1 and levels:
                u.level += levels
                u.gains = {s: levels for s in STATS}
                u.hp = b.stat(u, "hp")
    return prepare


def play(records: Stats | None = None, levels: int = 0) -> TacticsScene:
    """The battle in the tactics lab, keeping the fewest turns it was won in."""
    records = records if records is not None else Stats("causeway")

    def over(result: str, turns: int) -> None:
        if result == "won":
            records.best("turns", turns, lower=True)
            records.save()
    return TacticsScene(battle(), title=TITLE, on_over=over, prepare=harder(levels))


# ----------------------------------------------------------------------- files for editors
def save(folder: Path = HERE) -> list[Path]:
    """The battle and the jobs as files: the battle-map editor opens the battle, the job
    editor either."""
    folder.mkdir(parents=True, exist_ok=True)
    b, j = folder / "battle.json", folder / "jobs.json"
    save_tactics(b, battle())
    save_jobs(j, jobs())
    return [b, j]


def main() -> None:
    args = sys.argv[1:]
    if args[:1] == ["--save"]:
        for p in save(Path(args[1]) if len(args) > 1 else HERE):
            print(f"wrote {p}")
        return
    if args[:1] == ["--edit"]:
        from hearthglyph.bench.tacticsmapedit import TacticsMapEditor
        path = HERE / "battle.json"
        if not path.exists():
            save()
        App(TacticsMapEditor(path, jobs=jobs()), fps=30, title=f"{TITLE} · editor").run()
        return
    levels = int(args[1]) if args[:1] == ["--hard"] and len(args) > 1 else 0
    App(play(levels=levels), fps=30, title=TITLE).run()


if __name__ == "__main__":
    main()
