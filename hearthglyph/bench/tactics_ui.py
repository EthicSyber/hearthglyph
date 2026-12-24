"""The tactics lab: play a grid tactics battle (:mod:`hearthglyph.engine.tactics`) from above.

Each tile is four cells across and two down, in its ground's colour, brighter the higher it
stands, with its height in its corner; each unit is its job's letter in its side's colour with an
arrow for the way it faces.

Keys: the arrows (or ``hjkl``) move the cursor, or click a tile. ``enter`` (or space) on one of
your units shows where it can go (blue) and whom it could strike from there (red); ``enter`` on
a tile moves it there. Then choose what it does: ``a`` attack, ``h`` heal, ``w`` wait; for an
attack or heal, the arrows go through who's in reach, with the forecast in the side panel, and
``enter`` strikes. Last, the arrows choose which way it faces and ``enter`` ends its turn. ``esc``
goes back a step (a move can be taken back until it acts). ``n`` goes to the next of your units
still to act, ``e`` ends your phase, ``r`` starts again and ``q`` leaves. The other side is played
by the computer, one unit at a time.

    hearthglyph tactics                     # the sample battle
    hearthglyph tactics battle.json         # one saved with save_tactics
"""
from __future__ import annotations

from ..engine.tactics import SAMPLE, Battle, TacticsMap, Unit
from ..term import Key, Mouse, Scene, Style, Surface, key_hints
from ..term import current_theme as theme

TW, TH = 4, 2                      # cells a tile across and down
SIDE = 30                          # the side panel's width
TEAMS = {1: "#6fb8ff", 2: "#ff6a5a", 3: "#7ccf6b", 4: "#e8c14c"}
ARROWS = {"n": "▲", "e": "▶", "s": "▼", "w": "◀"}
AI_PAUSE = 0.45                    # seconds between the computer's units


def _mix(a: str, b: str, k: float) -> str:
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * k):02x}" for x, y in zip(ca, cb))


class TacticsScene(Scene):
    """The tactics lab.

    :param battle: what to play (the sample battle unless given)
    :param seed: for the dice
    :param back: called when it's left (else the app quits)
    :param title: what the top line calls it
    :param on_over: ``fn(result, turns)`` once, when it's ``"won"`` or ``"lost"``
    """

    animated = True

    def __init__(self, battle: TacticsMap | None = None, seed: int = 1, back=None, title: str = "Tactics lab",
                 on_over=None):
        self.map = battle or SAMPLE
        self.seed, self.back, self.title, self.on_over = seed, back, title, on_over
        self._styles: dict[str, Style] = {}
        self.reset()

    # ----------------------------------------------------------------- state
    def reset(self) -> None:
        self.battle: Battle = self.map.battle(seed=self.seed)
        self.battle.on_event = self._event
        self.player = self.battle.player
        mine = self.battle.alive(self.player)
        self.cursor = mine[0].at if mine else (0, 0)
        self.mode = "idle"            # idle, move, act, target, face, ai, over
        self.chosen: Unit | None = None
        self.came_from = None
        self.options: list = []       # who's in reach, choosing a target
        self.actions: list = []       # (key, name) of what the chosen unit can do
        self.pick = 0
        self.floats: list[list] = []  # [x, y, text, colour, seconds left]
        self.message = f"{self.map.title or 'Battle'}: your phase. Choose a unit and press enter."
        self.ai_wait = 0.0
        self.over: str | None = None
        self.scroll = (0, 0)

    def say(self, text: str) -> None:
        self.message = text

    def _event(self, name: str, data: dict) -> None:
        if name == "strike":
            s = data["strike"]
            text = ("CRIT " if s.crit else "") + str(s.damage) if s.hit else "miss"
            self.floats.append([s.at.x, s.at.y, text, "#ffd060" if s.crit else "#ffffff" if s.hit else "#9a9aa0", 1.1])
        elif name == "healed":
            self.floats.append([data["target"].x, data["target"].y, f"+{data['amount']}", "#7ccf6b", 1.1])
        elif name == "died":
            u = data["unit"]
            self.say(f"{self._name(u)} has fallen.")
        elif name == "level":
            u = data["unit"]
            self.floats.append([u.x, u.y, f"LV {data['level']}", "#b98cff", 1.4])

    def _name(self, u: Unit) -> str:
        return u.name or self.battle.job(u).title or u.job

    # ----------------------------------------------------------------- the player's choices
    def ready(self) -> list[Unit]:
        return [u for u in self.battle.alive(self.player) if not u.acted]

    def choose(self, c) -> None:
        """Enter on tile ``c``, by the mode."""
        b = self.battle
        if self.mode == "idle":
            u = b.unit_at(c)
            if u is None:
                return
            if u.team != self.player:
                self.say(f"{self._name(u)}, theirs: {self._brief(u)}")
                return
            if u.acted:
                self.say(f"{self._name(u)} has acted this phase.")
                return
            self.chosen, self.mode = u, "move"
            self.say(f"{self._name(u)}: enter on a blue tile to go there (or on itself to stay).")
        elif self.mode == "move":
            u = self.chosen
            if c not in b.reach(u):
                self.say("It can't get there.")
                return
            self.came_from = (u.at, u.facing)
            b.move(u, c)
            self.open_actions()
        elif self.mode == "target":
            self.strike()
        elif self.mode == "face":
            self.finish()

    def open_actions(self) -> None:
        u = self.chosen
        b = self.battle
        self.actions = []
        if b.targets(u):
            self.actions.append(("h", "heal") if b.job(u).heals else ("a", "attack"))
        self.actions.append(("w", "wait"))
        self.mode = "act"
        self.say(f"{self._name(u)}: " + ", ".join(f"{k} {name}" for k, name in self.actions) + ", esc to go back.")

    def act(self, what: str) -> None:
        u = self.chosen
        if what in ("attack", "heal"):
            self.options = self.battle.targets(u)
            if not self.options:
                return
            self.pick = 0
            self.mode = "target"
            self.cursor = self.options[0].at
            self.say("The arrows choose whom; enter to go ahead, esc to go back.")
        else:
            self.mode = "face"
            self.say("Which way does it face? The arrows, then enter.")

    def strike(self) -> None:
        u, v = self.chosen, self.options[self.pick]
        if self.battle.job(u).heals:
            got = self.battle.heal(u, v)
            self.say(f"{self._name(u)} heals {self._name(v)} by {got}.")
        else:
            blows = self.battle.attack(u, v)
            hits = sum(s.damage for s in blows if s.by is u)
            self.say(f"{self._name(u)} strikes {self._name(v)} for {hits}." if v.alive else self.message)
        self.came_from = None
        if u.alive:
            self.mode = "face"
            self.cursor = u.at
        else:
            self.end_turn_of_unit()

    def finish(self) -> None:
        u = self.chosen
        if u is not None and u.alive and not u.acted:
            self.battle.wait(u)
        self.end_turn_of_unit()

    def end_turn_of_unit(self) -> None:
        self.chosen, self.mode, self.came_from = None, "idle", None
        if self.judge():
            return
        left = self.ready()
        if not left:
            self.end_phase()
        else:
            self.cursor = left[0].at

    def undo_move(self) -> None:
        u = self.chosen
        if u is not None and self.came_from is not None and not u.acted:
            (u.x, u.y), u.facing = self.came_from
            u.moved = False
            self.came_from = None

    def end_phase(self) -> None:
        if self.mode in ("ai", "over"):
            return
        self.chosen, self.came_from = None, None
        self.battle.end_phase()
        if self.judge():
            return
        if self.battle.phase != self.player:
            self.mode = "ai"
            self.ai_wait = AI_PAUSE
            self.say(f"Their phase (turn {self.battle.turn}).")
        else:
            self.mode = "idle"
            self.say(f"Turn {self.battle.turn}: your phase.")

    def judge(self) -> bool:
        result = self.battle.outcome()
        if result is None:
            return False
        if self.over is None:
            self.over = result
            self.mode = "over"
            self.say(("You won" if result == "won" else "You lost") + f" in {self.battle.turn} turns. r plays again.")
            if self.on_over is not None:
                self.on_over(result, self.battle.turn)
        return True

    def _brief(self, u: Unit) -> str:
        b = self.battle
        return f"{b.job(u).title or u.job}, {u.hp}/{b.stat(u, 'hp')} health, level {u.level}"

    # ----------------------------------------------------------------- events
    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            if ev.action == "press" and ev.button == "left":
                c = self.cell_at(ev.x, ev.y)
                if c is not None:
                    if self.mode == "target":
                        hit = next((i for i, v in enumerate(self.options) if v.at == c), None)
                        if hit is not None:
                            if hit == self.pick:
                                self.strike()
                            else:
                                self.pick, self.cursor = hit, c
                        return True
                    self.cursor = c
                    if self.mode in ("idle", "move"):
                        self.choose(c)
                return True
            return False
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("q", "ctrl+c"):
            self.leave()
            return True
        if k == "r":
            self.reset()
            return True
        if self.mode in ("ai", "over"):
            return True
        moves = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0),
                 "k": (0, -1), "j": (0, 1), "h": (-1, 0), "l": (1, 0)}
        if self.mode == "face" and k in moves:
            self.battle.face(self.chosen, {(0, -1): "n", (0, 1): "s", (-1, 0): "w", (1, 0): "e"}[moves[k]])
            return True
        if self.mode == "target" and k in moves:
            dx, dy = moves[k]
            self.pick = (self.pick + (1 if dx + dy > 0 else -1)) % len(self.options)
            self.cursor = self.options[self.pick].at
            return True
        if self.mode == "act":
            for key, name in self.actions:
                if k == key:
                    self.act(name)
                    return True
            if k == "escape":
                self.undo_move()
                self.mode = "move"
                self.cursor = self.chosen.at
                self.say("Back: choose where it goes.")
            return True
        if k in moves:
            dx, dy = moves[k]
            x, y = self.cursor
            self.cursor = (max(0, min(self.battle.board.width - 1, x + dx)),
                           max(0, min(self.battle.board.height - 1, y + dy)))
            return True
        if k in ("enter", "space"):
            self.choose(self.cursor)
            return True
        if k == "escape":
            if self.mode == "target":
                self.open_actions()
            elif self.mode == "face":
                self.mode = "act" if not self.chosen.acted else "face"
                if self.chosen.acted:
                    self.say("It has acted: choose which way it faces, then enter.")
                else:
                    self.open_actions()
            elif self.mode == "move":
                self.chosen, self.mode = None, "idle"
                self.say("")
            else:
                self.leave()
            return True
        if k == "n" and self.mode == "idle":
            left = self.ready()
            if left:
                i = next((n for n, u in enumerate(left) if u.at == self.cursor), -1)
                self.cursor = left[(i + 1) % len(left)].at
            return True
        if k == "e" and self.mode == "idle":
            self.end_phase()
            return True
        return False

    def leave(self) -> None:
        if self.back is not None:
            self.back()
        else:
            self.app.quit()

    def update(self, dt: float) -> None:
        for f in self.floats:
            f[4] -= dt
        self.floats = [f for f in self.floats if f[4] > 0]
        if self.mode != "ai":
            return
        self.ai_wait -= dt
        if self.ai_wait > 0:
            return
        b = self.battle
        left = [u for u in sorted(b.alive(b.phase), key=lambda u: (-b.job(u).reach[1], b.stat(u, "speed"), u.id))
                if not u.acted]
        if not left or b.outcome() is not None:
            b.end_phase()
            if self.judge():
                return
            if b.phase == self.player:
                self.mode = "idle"
                mine = self.ready()
                if mine:
                    self.cursor = mine[0].at
                self.say(f"Turn {b.turn}: your phase.")
            else:
                self.ai_wait = AI_PAUSE
            return
        u = left[0]
        self.cursor = u.at
        b.play(u)
        if u.alive:
            self.cursor = u.at
        self.ai_wait = AI_PAUSE
        self.judge()

    # ----------------------------------------------------------------- drawing
    def style(self, spec: str) -> Style:
        st = self._styles.get(spec)
        if st is None:
            st = self._styles[spec] = Style.parse(spec)
        return st

    def view(self) -> tuple[int, int, int, int]:
        """(left, top, tiles across, tiles down) of the board on screen."""
        w, h = getattr(self, "size", (100, 30))
        across = max(1, min(self.battle.board.width, (w - SIDE - 1) // TW))
        down = max(1, min(self.battle.board.height, (h - 3) // TH))
        cx, cy = self.cursor
        sx, sy = self.scroll
        sx = min(max(sx, cx - across + 2), max(0, cx - 1))
        sy = min(max(sy, cy - down + 2), max(0, cy - 1))
        sx = max(0, min(sx, self.battle.board.width - across))
        sy = max(0, min(sy, self.battle.board.height - down))
        self.scroll = (sx, sy)
        return sx, sy, across, down

    def cell_at(self, x: int, y: int):
        sx, sy, across, down = self.view()
        col, row = x // TW, (y - 1) // TH
        if x < 0 or y < 1 or col >= across or row >= down:
            return None
        return (sx + col, sy + row)

    def draw(self, s: Surface) -> None:
        self.size = (s.width, s.height)
        th = theme()
        b = self.battle
        sx, sy, across, down = self.view()
        s.text(0, 0, f" {self.title} · {self.map.title} · turn {b.turn} · "
                     f"{'your' if b.phase == self.player else 'their'} phase ".ljust(s.width)[:s.width], th.title)
        reach = b.reach(self.chosen) if self.mode == "move" and self.chosen else {}
        danger = set()
        if self.mode == "move" and self.chosen:
            for c in reach:
                for v in b.alive():
                    if v.team != self.chosen.team and b.in_reach(self.chosen, v.at, c):
                        danger.add(v.at)
        targets = {v.at for v in self.options} if self.mode == "target" else set()
        for row in range(down):
            for col in range(across):
                c = (sx + col, sy + row)
                g = b.board.ground(c)
                hgt = b.board.h(c)
                fg, bg = g.look
                bg = _mix(bg, "#ffffff", min(0.45, hgt * 0.08)) if hgt else bg
                if c in reach:
                    bg = _mix(bg, "#3a7ae8", 0.5)
                if c in danger or c in targets:
                    bg = _mix(bg, "#e84a3a", 0.55)
                x0, y0 = col * TW, 1 + row * TH
                pattern = {"forest": "♣ ♣ ", "hill": "^ ^ ", "marsh": "˷ ˷ ", "water": "≈ ≈ ", "rock": "▓▓▓▓",
                           "fort": "▙▟▙▟", "sand": ". . ", "road": "    ", "bridge": "════"}.get(g.name, "    ")
                s.text(x0, y0, pattern, self.style(f"{fg} on {bg}"))
                s.text(x0, y0 + 1, "    ", self.style(f"{fg} on {bg}"))
                if hgt:
                    s.text(x0 + 3, y0, str(hgt), self.style(f"{_mix(bg, '#000000', 0.6)} on {bg}"))
                u = b.unit_at(c)
                if u is not None:
                    colour = TEAMS.get(u.team, "#c8c0b0")
                    if u.acted and u.team == b.phase:
                        colour = _mix(colour, "#808080", 0.6)
                    s.text(x0 + 1, y0 + 1, b.job(u).glyph + ARROWS[u.facing], self.style(f"bold {colour} on {bg}"))
                    if u.leader:
                        s.text(x0, y0, "★", self.style(f"#ffd060 on {bg}"))
                if c == self.cursor:
                    s.text(x0, y0 + 1, "[", self.style(f"bold #ffffff on {bg}"))
                    s.text(x0 + 3, y0 + 1, "]", self.style(f"bold #ffffff on {bg}"))
        for x, y, text, colour, _ in self.floats:
            if sx <= x < sx + across and sy <= y < sy + down:
                s.text((x - sx) * TW, 1 + (y - sy) * TH, text[:6], self.style(f"bold {colour}"))
        self.draw_side(s, s.width - SIDE, 1, SIDE, s.height - 3)
        s.text(0, s.height - 2, self.message[:s.width].ljust(s.width), th.text)
        hints = {"idle": [("enter", "choose"), ("n", "next"), ("e", "end phase"), ("r", "again"), ("q", "leave")],
                 "move": [("enter", "go here"), ("esc", "back")],
                 "act": list(self.actions) + [("esc", "back")],
                 "target": [("←→", "whom"), ("enter", "go"), ("esc", "back")],
                 "face": [("arrows", "face"), ("enter", "done")],
                 "ai": [("q", "leave")], "over": [("r", "again"), ("q", "leave")]}[self.mode]
        key_hints(s, s.height - 1, hints, 1)

    def draw_side(self, s: Surface, x: int, y: int, w: int, h: int) -> None:
        th = theme()
        b = self.battle
        lines: list[tuple[str, object]] = []
        u = b.unit_at(self.cursor)
        if self.mode == "target" and self.options:
            a, v = self.chosen, self.options[self.pick]
            f = b.forecast(a, v)
            lines.append((f"{self._name(a)} → {self._name(v)}", th.title))
            if f.heal:
                lines.append((f"heals {f.heal}", th.good))
            else:
                lines.append((f"damage {f.damage}{' ×2' if f.times > 1 else ''}  hit {f.hit}%  crit {f.crit}%", th.text))
                lines.append((f"from the {f.side}" + (f", {f.height:+d} high" if f.height else ""), th.muted))
                if f.answer is not None:
                    fa = f.answer
                    lines.append((f"answer: {fa.damage}{' ×2' if fa.times > 1 else ''}  hit {fa.hit}%", th.warn))
                else:
                    lines.append(("no answer", th.good))
            lines.append(("", th.text))
        if u is not None:
            j = b.job(u)
            lines.append((f"{self._name(u)}{' ★' if u.leader else ''}", th.title))
            lines.append((f"{j.title or j.name}, level {u.level}  ({'yours' if u.team == self.player else 'theirs'})",
                          th.muted))
            lines.append((f"health {u.hp}/{b.stat(u, 'hp')}", th.text))
            lines.append((f"atk {b.stat(u, 'atk')}  mag {b.stat(u, 'magic')}  def {b.stat(u, 'defence')}  "
                          f"res {b.stat(u, 'res')}", th.text))
            lines.append((f"spd {b.stat(u, 'speed')}  skl {b.stat(u, 'skill')}  move {b.stat(u, 'move')}  "
                          f"jump {j.jump}", th.text))
            near, far = j.reach
            lines.append((f"{j.weapon}, reach {near}" + (f"–{far}" if far > near else ""), th.muted))
        g = b.board.ground(self.cursor)
        lines.append(("", th.text))
        lines.append((f"{g.name}, height {b.board.h(self.cursor)}" +
                      (f", cover {g.cover}" if g.cover else "") + (f", armour {g.armour}" if g.armour else ""), th.muted))
        lines.append(("", th.text))
        for team in b.teams:
            left = len(b.alive(team))
            lines.append((f"{'yours' if team == self.player else f'side {team}'}: {left} standing",
                          self.style(TEAMS.get(team, "#c8c0b0"))))
        for i, (text, st) in enumerate(lines[:h]):
            s.text(x, y + i, (" " + text)[:w].ljust(w), st)
