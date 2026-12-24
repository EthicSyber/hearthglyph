"""__TITLE__: a grid tactics game, made with hearthglyph's tactics engine.

Lead the white knights through the battles in order, each opening when the one before is won:
fell the other side's captain and keep your own alive. The battles and the jobs (every unit's
stats, move, weapon and growth, the ranger is this game's own) are files, and the game is the
engine's public API, so it's a place to start from:

    python game.py                              # the menu
    python game.py --battle 2                   # straight into the second battle
    python game.py --edit                       # the battle-map editor on the first battle: g plays it
    python game.py --edit battles/2-the-mill.json
    python game.py --jobs                       # the job editor on jobs.json

Choose a unit with enter or a click, then where it goes, then what it does; the README lists
the keys.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hearthglyph.bench.jobedit import JobEditor
from hearthglyph.bench.tactics_ui import TacticsScene
from hearthglyph.bench.tacticsmapedit import TacticsMapEditor
from hearthglyph.engine import GameSettings, Stats
from hearthglyph.engine.tactics import TacticsMap, jobs_to_data, load_jobs, load_tactics
from hearthglyph.errors import HearthglyphException
from hearthglyph.term import App, Key, Menu, MenuItem, Rect, Scene, Surface, key_hints, panel
from hearthglyph.term import current_theme as theme

HERE = Path(__file__).resolve().parent
TITLE = "__TITLE__"
GAME = "__SLUG__"
BATTLES = HERE / "battles"
JOBS = HERE / "jobs.json"


def jobs() -> dict:
    """This game's jobs, by name."""
    return load_jobs(JOBS)


def battle_files() -> list[Path]:
    """The battles, in the order of their file names."""
    return sorted(BATTLES.glob("*.json"), key=lambda p: p.name)


def battles() -> list[TacticsMap]:
    """The battles, in order, each fought with this game's jobs (unless it has its own)."""
    found = []
    for path in battle_files():
        b = load_tactics(path)
        if not b.jobs:
            b.jobs = jobs_to_data(jobs())
        found.append(b)
    return found


def fight(battle: TacticsMap, on_over=None, back=None) -> TacticsScene:
    """A battle to play, against the computer."""
    return TacticsScene(battle, on_over=on_over, back=back, title=f"{TITLE} · {battle.title}")


class Title(Scene):
    """The menu: each battle (open once the one before is won, with your best number of turns),
    and the editors.

    :param keep: keep records (off for tests)
    """

    def __init__(self, keep: bool = True):
        self.records = Stats(GAME, save=keep)
        self.battles = battles()
        self.menu = Menu(on_select=self.choose)
        self.refresh()

    def open(self, i: int) -> bool:
        return i == 0 or bool(self.records.get(f"won-{i}"))

    def refresh(self) -> None:
        items = []
        for i, b in enumerate(self.battles):
            best = self.records.get(f"turns-{i + 1}")
            hint = f"won · best {int(best)} turns" if best else ("ready" if self.open(i) else "locked")
            items.append(MenuItem(b.title, ("battle", i), hint=hint, enabled=self.open(i)))
        items += [MenuItem("Edit a battle", ("edit", None)), MenuItem("Edit the jobs", ("jobs", None)),
                  MenuItem("Quit", ("quit", None))]
        self.menu.set_items(items, keep=True)

    def on_resume(self) -> None:
        self.refresh()

    def choose(self, item: MenuItem) -> None:
        kind, i = item.value
        back = lambda: self.app.pop(self.app.scene)               # noqa: E731
        if kind == "battle":
            self.app.push(fight(self.battles[i], on_over=lambda r, turns: self.over(i, r, turns), back=back))
        elif kind == "edit":
            self.app.push(editor(back=back))
        elif kind == "jobs":
            self.app.push(job_editor(back=back))
        else:
            self.records.save()
            self.app.quit()

    def over(self, i: int, result: str, turns: int) -> None:
        """A battle won or lost: a win opens the next, and the fewest turns are kept."""
        if result == "won":
            self.records.set(f"won-{i + 1}", 1)
            self.records.best(f"turns-{i + 1}", turns, lower=True)
        self.records.save()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.records.save()
            self.app.quit()
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        r = Rect(0, 0, s.width, s.height).centered(min(56, s.width), min(len(self.menu.items) + 6, s.height))
        inner = panel(s, r, TITLE, focus=True)
        won = sum(1 for i in range(len(self.battles)) if self.records.get(f"won-{i + 1}"))
        inner.text(0, 0, f"Battles won: {won} of {len(self.battles)}" if won else "Grid tactics.", theme().muted)
        self.menu.draw(inner.sub(0, 2, inner.width, inner.height - 2))
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("enter", "go"), ("esc", "quit")], 1)


def editor(path: "str | Path | None" = None, back=None) -> TacticsMapEditor:
    """The battle-map editor, with this game's jobs (g plays the battle)."""
    return TacticsMapEditor(path if path is not None else battle_files()[0], back=back, jobs=jobs())


def job_editor(back=None) -> JobEditor:
    """The job editor on jobs.json (g plays the first battle with them)."""
    return JobEditor(JOBS, back=back, battle=load_tactics(battle_files()[0]))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--battle", type=int, metavar="N", help="play a battle (1 is the first)")
    ap.add_argument("--edit", nargs="?", const="", metavar="FILE", help="edit a battle (the first unless given)")
    ap.add_argument("--jobs", action="store_true", help="edit the jobs")
    args = ap.parse_args(argv)
    try:
        if args.edit is not None:
            scene, what = editor(args.edit or None), "battle-map editor"
        elif args.jobs:
            scene, what = job_editor(), "job editor"
        elif args.battle is not None:
            found = battles()
            if not 1 <= args.battle <= len(found):
                raise SystemExit(f"{TITLE}: there's no battle {args.battle} (1 to {len(found)})")
            scene, what = fight(found[args.battle - 1]), found[args.battle - 1].title
        else:
            GameSettings().apply()
            scene, what = Title(), ""
    except HearthglyphException as e:
        print(f"{TITLE}: {e}", file=sys.stderr)
        return 1
    App(scene, fps=30, title=f"{TITLE} · {what}" if what else TITLE).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
