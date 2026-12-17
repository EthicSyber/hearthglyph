"""Tutorial 17 - your own battles: a pit fight.

    python examples/t17_arena.py
    python examples/t17_arena.py --turns

Two fighters of your own against the Pit Wyrm, with your own abilities, statuses, rules and
screen, on the battle engine from hearthglyph.realm. When a fighter is ready, choose what they
do (↑↓ and enter, or the first letter). Keys: m switches between waiting, active time and turn
by turn · tab fights for you · n starts again · q quits.
"""
from __future__ import annotations

import random
import sys

from hearthglyph.realm import MODES, Battle, Combatant, Command, Party, Rules, ability, auto_command, status
from hearthglyph.realm.rpg import STATUSES
from hearthglyph.realm.rules import describe_ability
from hearthglyph.term import App, Key, LogView, Menu, MenuItem, Rect, Scene, Surface, gauge, key_hints, panel

# --- statuses and abilities ------------------------------------------------
status("dazed", "Dazed", "#c8c8ff", "Loses turns until something hits them.", skip=True, wake=True)
status("hexed", "Hexed", "#b070ff", "Takes a third more damage, and guards worse.",
       taken={"physical": 1.3, "magic": 1.3}, stats={"defense": 0.8})
status("braced", "Braced", "#ffcf5a", "Takes half damage from blows.", taken={"physical": 0.5}, harmful=False)

ability("shield_bash", "Shield Bash", "physical", "enemy", mp=4, scale="medium", dtype="blunt",
        status="dazed", chance=0.35, status_turns=2, description="May leave them seeing stars.")
ability("brace", "Brace", "status", "self", mp=3, status="braced", status_turns=3,
        description="Plant your feet.")
ability("hex", "Hex", "status", "enemy", mp=5, status="hexed", status_turns=4,
        description="Everything hurts it more.")
ability("quickshot", "Quickshot", "physical", "enemy", mp=3, scale="light", hits=2, dtype="pierce",
        ranged=True, description="Two arrows, from anywhere.")
ability("field_dressing", "Field Dressing", "heal", "ally", 40, mp=6, description="Close a wound.")
# the wyrm's
ability("tail_lash", "Tail Lash", "physical", "enemy_row", scale="medium", dtype="blunt")
ability("bellow", "Bellow", "status", "enemies", status="dazed", chance=0.4, status_turns=1)
ability("acid_spit", "Acid Spit", "magic", "enemy_spread", scale="heavy", element="poison")

RULES = Rules(crit_multiplier=2.0)            # criticals hurt more in the pit


# --- fighters ----------------------------------------------------------------
def fighters() -> Party:
    brannoc = Combatant("Brannoc", max_hp=150, hp=150, max_mp=16, mp=16, atk=19, defense=14, mag=4, res=7,
                        spd=10, luck=5, is_hero=True, dtype="blunt",
                        abilities=["attack", "shield_bash", "brace"])
    ilsa = Combatant("Ilsa", max_hp=100, hp=100, max_mp=30, mp=30, atk=14, defense=9, mag=15, res=12, spd=14,
                     luck=8, is_hero=True, dtype="pierce", row="back",
                     abilities=["attack", "quickshot", "hex", "field_dressing"])
    return Party([brannoc, ilsa])


def wyrm() -> Combatant:
    return Combatant(
        "The Pit Wyrm", max_hp=420, hp=420, atk=21, defense=12, mag=16, res=10, spd=9, luck=4,
        abilities=["attack", "tail_lash", "acid_spit"], exp_reward=100, money_reward=50,
        affinities={"pierce": 1.25},
        tactics=[{"if": {"every": 4}, "use": "bellow", "on": "all_heroes"},
                 {"if": {"hero_hp_below": 0.3}, "use": "attack", "on": "weakest_hero"}],
        phases=[{"at": 0.4, "say": "The wyrm coils, hissing; its scales flush red!", "stats": {"atk": 1.2},
                 "abilities": ["attack", "tail_lash", "acid_spit", "bellow"]}],
        reactions=[{"when": "physical", "use": "attack", "on": "attacker", "chance": 0.2,
                    "say": "The wyrm snaps back!"}])


# --- the screen ----------------------------------------------------------------
COLORS = {"damage": "#ff8a5a", "heal": "#7ccf6b", "status": "#c8a0ff", "cure": "#7ccf6b", "ko": "#ff5a4a",
          "phase": "#ff8c42", "victory": "#ffd24a", "defeat": "#ff5a4a", "miss": "#8a8178"}


class Arena(Scene):
    animated = True

    def __init__(self, mode: str = "wait", seed: int | None = None) -> None:
        self.mode = mode
        self.rng = random.Random(seed)
        self.auto = False
        self.log = LogView(200)
        self.menu = Menu(on_select=self.chose)
        self.start()

    # --- the fight -----------------------------------------------------------
    def start(self) -> None:
        self.battle = Battle(fighters(), [wyrm()], self.rng, mode=self.mode, rules=RULES)
        self.hero: Combatant | None = None             # who we're choosing for
        self.pending: Command | None = None            # a command still needing its target
        self.log.add(f"[bold]The Pit Wyrm[/] rises from the sand. ({MODE_NAMES[self.mode]})")

    def update(self, dt: float) -> None:
        b = self.battle
        if b.over:
            return
        self.show(b.tick(dt))
        if self.hero is None:
            hero = b.next_ready()
            if hero is not None and self.auto:
                self.show(b.execute(auto_command(b, hero)))
            elif hero is not None:
                self.choose_for(hero)

    def show(self, events) -> None:
        for e in events:
            color = COLORS.get(e.kind, "")
            self.log.add(f"[{color}]{e.text}[/]" if color else e.text)

    def run(self, cmd: Command) -> None:
        self.hero = self.pending = None
        self.battle.paused = False
        self.show(self.battle.execute(cmd))

    # --- choosing ----------------------------------------------------------------
    def choose_for(self, hero: Combatant) -> None:
        self.hero = hero
        self.battle.paused = True                       # in wait mode, time stops while you choose
        b = self.battle
        items = [MenuItem("Attack", Command("attack", hero), hotkey="a")]
        for ab in hero.known_abilities():
            items.append(MenuItem(f"{ab.name} [dim]{ab.mp} MP · {describe_ability(ab, hero.attack_type())}[/]",
                                  Command("ability", hero, ability=ab.key), enabled=b.can_use(hero, ab)))
        items.append(MenuItem("Defend", Command("defend", hero), hotkey="d"))
        items.append(MenuItem("Row", Command("row", hero), hint=f"to the {'back' if hero.row == 'front' else 'front'}"))
        self.menu.set_items(items)

    def chose(self, item: MenuItem) -> None:
        cmd: Command = item.value
        if self.pending is not None:                    # this was the target
            self.pending.targets = item.value
            self.run(self.pending)
            return
        if cmd.kind in ("defend", "row"):
            self.run(cmd)
            return
        kind = "enemy" if cmd.kind == "attack" else self.ability_target(cmd)
        options = self.battle.target_options(cmd.actor, kind)
        if len(options) == 1:                           # only one choice: no need to ask
            cmd.targets = options[0]
            self.run(cmd)
        else:
            self.pending = cmd
            self.menu.set_items([MenuItem(" and ".join(c.name for c in group), group) for group in options])

    def ability_target(self, cmd: Command) -> str:
        from hearthglyph.realm import ABILITIES
        return ABILITIES[cmd.ability].target

    # --- keys ----------------------------------------------------------------------
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("q", "ctrl+c"):
            self.app.quit()
        elif ev == "m":
            self.mode = MODES[(MODES.index(self.mode) + 1) % len(MODES)]
            self.start()
        elif ev == "n" or (ev == "enter" and self.battle.over):
            self.start()
        elif ev == "tab":
            self.auto = not self.auto
            if self.auto and self.hero is not None:
                hero, self.hero = self.hero, None
                self.run(auto_command(self.battle, hero))
        elif ev == "escape" and self.pending is not None:
            self.pending = None
            self.choose_for(self.hero)
        elif self.hero is not None:
            return self.menu.handle(ev)
        return True

    # --- drawing -----------------------------------------------------------------
    def draw(self, s: Surface) -> None:
        b = self.battle
        top, middle, log_r = Rect(0, 0, s.width, s.height - 1).split_rows(4, max(8, len(b.heroes) * 2 + 2), None)
        party_r, menu_r = middle.split_cols(0.55, None)
        self.draw_fighter(panel(s, top, f"Round {max(1, b.round)}" if b.mode == "turn" else "The Pit"), b.enemies)
        self.draw_fighter(panel(s, party_r, "Your fighters"), b.heroes)
        title = self.hero.name if self.hero else ("Victory!" if b.outcome == "victory" else
                                                  "Defeated…" if b.over else "Waiting…")
        inner = panel(s, menu_r, title, focus=self.hero is not None)
        if self.hero is not None:
            self.menu.draw(inner)
        elif b.over:
            inner.text(0, 0, "enter: fight again")
        self.log.draw(panel(s, log_r, "What happened"))
        key_hints(s, s.height - 1, [("m", MODE_NAMES[self.mode]), ("tab", "auto " + ("on" if self.auto else "off")),
                                       ("n", "start again"), ("q", "quit")])

    def draw_fighter(self, s: Surface, who: list[Combatant]) -> None:
        for i, c in enumerate(who):
            y = i * 2
            mark = "▶" if c is self.hero else " "
            s.text(0, y, f"{mark}{c.name:<13}", "bold" if c.alive else "#ff5a4a")
            width = max(10, s.width - 34)
            gauge(s, 15, y, width, c.hp, c.max_hp, fill="#7ccf6b" if c.hp > c.max_hp * 0.3 else "#ff5a4a",
                  label=f"{c.hp}/{c.max_hp}")
            if c.max_mp:
                s.markup(16 + width, y, f"[#6fb8ff]{c.mp:>3}[/] MP")
            if self.battle.mode != "turn" and c.alive:
                gauge(s, 24 + width, y, 8, c.atb, 100, fill="#ffcf5a")
            words = [f"[{STATUSES[k][1]}]{STATUSES[k][0]}[/]" for k in c.statuses if k in STATUSES and k != "defend"]
            s.markup(1, y + 1, " ".join((["[dim]back row[/]"] if c.row == "back" else []) + words))


MODE_NAMES = {"wait": "wait while choosing", "active": "active time", "turn": "turn by turn"}


def main() -> None:
    App(Arena("turn" if "--turns" in sys.argv else "wait")).run()


if __name__ == "__main__":
    main()
