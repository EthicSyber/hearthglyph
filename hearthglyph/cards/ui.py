"""The terminal card table: plays *any* CardGame, plus the rules pager and launcher."""
from __future__ import annotations

import random
import time
from dataclasses import dataclass

from ..term import App, Dialog, Key, LogView, Menu, MenuItem, Mouse, Pager, Rect, Scene, Surface, current_theme as theme
from ..term import confirm, key_hints, panel
from ..term.markup import length as mlen
from .card import Card
from .game import REGISTRY, Action, CardGame, GameState, Player, TableView, Zone
from .saved import CardStats, GameRecord, SavedGames, index_of
from .render import CASCADE_DOWN, CASCADE_UP, SIZES, SMALL, CardSize, badge, draw_card, draw_slot, mini
from ..term.words import translated

AREAS = ("top", "middle", "bottom")
MIN_FAN_STEP = 3


@dataclass
class _Placed:
    zone: Zone
    x: int
    y: int
    w: int
    h: int
    step: int


def _cascade_rows(cards: list[tuple[Card, bool]], size: CardSize) -> list[int]:
    return [size.h if i == len(cards) - 1 else (CASCADE_UP if up else CASCADE_DOWN)
            for i, (_, up) in enumerate(cards)]


def measure(z: Zone, max_w: int, size: CardSize = SMALL) -> tuple[int, int, int]:
    """(width, height, step) of a zone at a card size, including title and marks rows."""
    n = max(len(z.cards), z.slots)
    cw, ch = size.w, size.h
    title_w = mlen(z.title) + (mlen(z.note) + 3 if z.note else 0) + (2 if z.active else 0) + 1
    marks = 1 if z.marks else 0
    step = cw + 1
    if z.layout == "mini":
        w = sum(len(c.label) + 1 for c, _ in z.cards) if n else 3
        return max(w, title_w), 2, 0
    if z.layout == "cascade":
        h = sum(_cascade_rows(z.cards, size)) if n else ch
        return cw, 1 + h + marks, 0
    if z.layout in ("stack", "hidden"):
        w = cw
    elif z.layout == "spread":
        step = max(3, size.fan_step - 1)
        w = cw + step * max(0, n - 1)
    else:  # row / fan
        natural = cw + 1 if z.layout == "row" else size.fan_step
        step = natural
        if n > 1 and cw + step * (n - 1) > max_w:
            step = max(2, (max_w - cw) // (n - 1))
        w = cw + step * max(0, n - 1)
    lift = 1 if (z.area == "bottom" and z.layout in ("row", "fan")) else 0  # room to raise a selected card
    return max(w, min(title_w, max_w)), 1 + lift + ch + marks, step


def natural_width(z: Zone, size: CardSize) -> int:
    return measure(z, 10 ** 6, size)[0]


def min_width(z: Zone, size: CardSize) -> int:
    n = len(z.cards)
    if z.layout in ("row", "fan") and n > 1:
        return size.w + MIN_FAN_STEP * (n - 1)
    return natural_width(z, size)


def plan(view: TableView, size: CardSize, width: int):
    """Lay zones out in bands (top/middle/bottom), wrapping rows that don't fit.
    Returns ``(bands, heights)``; used both to draw and to choose a card size."""
    bands: dict[str, list[list[_Placed]]] = {}
    heights: dict[str, int] = {}
    for area in AREAS:
        zones = sorted((z for z in view.zones if z.area == area), key=lambda z: z.order)
        rows: list[list[_Placed]] = [[]]
        x = 0
        widths = sum(measure(z, width, size)[0] for z in zones)
        gaps = max(1, len(zones) - 1)
        gap = 2 if widths + 2 * gaps <= width else (1 if widths + gaps <= width else 0)
        for z in zones:
            w, h, step = measure(z, width, size)
            if rows[-1] and x + w > width:
                rows.append([])
                x = 0
            rows[-1].append(_Placed(z, x, 0, w, h, step))
            x += w + gap
        rows = [r for r in rows if r]
        bands[area] = rows
        heights[area] = sum(max(p.h for p in r) + 1 for r in rows)
    return bands, heights


def fits(view: TableView, size: CardSize, width: int, height: int) -> bool:
    bands, heights = plan(view, size, width)
    if sum(heights.values()) > height:
        return False
    for rows in bands.values():
        for row in rows:
            for p in row:
                n = len(p.zone.cards)
                if p.zone.layout in ("row", "fan") and n > 1 and p.step < MIN_FAN_STEP:
                    return False
                if p.w > width:
                    return False
    return True


def layout_need(view: TableView, size: CardSize) -> tuple[int, int, int]:
    """(natural width, minimum width, height) a view needs at a card size."""
    nat = mn = height = 0
    for area in AREAS:
        zs = [z for z in view.zones if z.area == area]
        if not zs:
            continue
        nat = max(nat, sum(natural_width(z, size) for z in zs) + 2 * (len(zs) - 1))
        mn = max(mn, sum(min_width(z, size) for z in zs))
        height += max(measure(z, 10 ** 6, size)[1] for z in zs) + 1
    return nat, mn, height


class TableScene(Scene):
    """Generic table for any :class:`CardGame`.

    Unfinished games are saved after each of your moves and can be resumed
    (``resume=True`` picks up the saved game if there is one); finished games count
    towards your statistics. See :mod:`hearthglyph.cards.saved`."""
    animated = True
    state: GameState
    keeps_history = True   # online tables turn saving and statistics off

    def __init__(self, game: CardGame, players: list[Player] | None = None, seed: int | None = None,
                 *, resume: bool = False):
        self.game = game
        self._players_cfg = players
        self.seed = seed
        self.menu = Menu(on_select=self._choose, on_change=lambda _i: None, show_hints=True)
        self.log = LogView()
        self.size_choice: CardSize | None = None   # None = fit the terminal automatically
        self.size: CardSize = SMALL
        self.record: GameRecord | None = None
        self.resumed = False
        self._want_resume = resume
        self._new_game()

    # ----------------------------------------------------------------- state
    def _new_game(self) -> None:
        resumed = None
        if self.keeps_history and self._want_resume:
            resumed = SavedGames().resume(self.game)
        self._want_resume = False
        self.resumed = resumed is not None
        if resumed is not None:
            self.record, self.state = resumed
        else:
            players = [Player(p.name, p.is_human) for p in self._players_cfg] if self._players_cfg else None
            seed = self.seed if self.seed is not None else random.SystemRandom().randrange(2 ** 31)
            self.state = self.game.new_game(players, seed)
            self.record = GameRecord(self.game.key, seed, [(p.name, p.is_human) for p in self.state.players])
        self.viewer = next((i for i, p in enumerate(self.state.players) if p.is_human), 0)
        self.log.clear()
        self._log_i = 0
        self._private_i = 0
        self._ai_t = 0.0
        self._ended = False
        self.hitboxes: list[tuple[Rect, Zone, int]] = []
        self._refresh()

    @property
    def human_turn(self) -> bool:
        return not self.state.over and self.state.current.is_human

    # What the table shows. Network tables override these three (see cards/online.py).
    def table_view(self) -> TableView:
        """What this seat sees."""
        return self.game.view(self.state, self.viewer)

    def table_message(self) -> str:
        """The headline (the latest thing that happened)."""
        return translated(self.state.message)

    @property
    def is_over(self) -> bool:
        """True once the game has ended."""
        return self.state.over

    def _refresh(self) -> None:
        st = self.state
        for line in st.log[self._log_i:]:
            self.log.add(translated(line))
        self._log_i = len(st.log)
        for who, line in st.private[self._private_i:]:
            if who == self.viewer:
                self.log.add(f"[dim]{line}[/]")
        self._private_i = len(st.private)
        if st.over:
            self.menu.set_items([MenuItem("Game over", None, enabled=False)])
            if not self._ended:
                self._ended = True
                self._count_result()
                if hasattr(self, "app"):
                    self._show_result()
            return
        if self.human_turn:
            items = [MenuItem(a.label, a, hint=a.hint, hotkey=a.hotkey) for a in self.game.actions(st)]
            cur = self.menu.current
            prev_key = (cur.value.kind, cur.value.cards, cur.value.value) if cur and isinstance(cur.value, Action) else None
            prev_index = self.menu.index
            self.menu.set_items(items)
            keys = [(it.value.kind, it.value.cards, it.value.value) for it in items]
            if prev_key in keys:
                self.menu.index = keys.index(prev_key)
            elif items:
                self.menu.index = min(prev_index, len(items) - 1)
        else:
            self.menu.set_items([MenuItem(f"{st.current.name} is thinking…", None, enabled=False)])

    def on_enter(self) -> None:
        if self.state.over and self._ended:
            self._show_result()

    # ------------------------------------------------------- saving and stats
    def _act(self, action: Action, human: bool) -> None:
        """Make a move, note it in the record, and save after each of your moves."""
        legal = self.game.actions(self.state)
        if human:
            self.game.play(self.state, action)
        else:
            self.game.apply(self.state, action)
        _play("card")
        if self.record is not None:
            self.record.add(index_of(legal, action), human)
            if human and self.keeps_history and not self.state.over:
                try:
                    SavedGames().save(self.record)
                except Exception:              # a full or read-only disk: play on unsaved
                    pass

    def _count_result(self) -> None:
        self.stats_row: dict | None = None
        if not self.keeps_history:
            return
        try:
            SavedGames().delete(self.game.key)
            self.stats_row = CardStats().finished(self.game.key, self.viewer in self.state.winners)
        except Exception:
            pass

    def abandon(self) -> None:
        """Give up the current game: its save is deleted and it counts as abandoned."""
        if not self.keeps_history or self.state.over:
            return
        try:
            if self.record is not None and self.record.human_moves:
                CardStats().abandoned(self.game.key)
            SavedGames().delete(self.game.key)
        except Exception:
            pass

    def _show_result(self) -> None:
        _play("victory" if self.viewer in self.state.winners else "defeat")
        text = self.game.result_text(self.state)
        if self.state.message and self.state.message not in text:
            text += "\n" + self.state.message
        row = getattr(self, "stats_row", None)
        if row:
            text += f"\n\n[dim]{self.game.name}: {CardStats.summary(row)}[/]"
        self.app.push(Dialog("Game over", text, ("Play again", "Back to games"), self._after_result))

    def _after_result(self, choice: str) -> None:
        if choice == "Play again":
            self._new_game()
        else:
            self.app.pop(self)

    def _choose(self, item: MenuItem) -> None:
        if isinstance(item.value, Action) and self.human_turn:
            self._act(item.value, True)
            self._refresh()

    # ----------------------------------------------------------------- loop
    def update(self, dt: float) -> None:
        if self.state.over or self.human_turn:
            return
        self._ai_t += dt
        if self._ai_t >= self.game.ai_delay:
            self._ai_t = 0.0
            self._act(self.game.ai(self.state), False)
            self._refresh()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev in ("?", "f1"):
                self.app.push(RulesScene(self.game))
                return True
            if ev == "escape":
                self._confirm_leave()
                return True
            if ev in ("+", "=", "-", "_"):
                self._resize_cards(1 if ev in ("+", "=") else -1)
                return True
        if isinstance(ev, Mouse) and ev.action == "press" and ev.button == "left" and self._click_card(ev):
            return True
        if self.menu.handle(ev) or self.log.handle(ev):
            return True
        if isinstance(ev, Key) and ev == "q":
            self._confirm_leave()
            return True
        return False

    def _resize_cards(self, step: int) -> None:
        """+ / - step through auto → small → medium → large."""
        order: list[CardSize | None] = [None, *SIZES]
        i = order.index(self.size_choice)
        self.size_choice = order[max(0, min(len(order) - 1, i + step))]
        label = self.size_choice.name if self.size_choice else "auto (fit terminal)"
        self.app.toast(f"Card size: {label}", "info", 1.5)

    def pick_size(self, view: TableView, W: int, H: int) -> tuple[CardSize, int]:
        """Largest card size whose layout fits, and the side-panel width to use."""
        if W < 64:
            return self.size_choice or SMALL, 0
        candidates = [self.size_choice] if self.size_choice else list(reversed(SIZES))
        for size in candidates:
            nat, _, _ = layout_need(view, size)
            side = max(24, min(38, W - nat - 2))
            if self.size_choice or fits(view, size, W - side - 2, H - 2):
                return size, side
        nat, _, _ = layout_need(view, SMALL)
        return SMALL, max(24, min(38, W - nat - 2))

    def _confirm_leave(self) -> None:
        if self.is_over:
            self.app.pop(self)
            return
        if not self.keeps_history:
            confirm(self.app, "Leave table", "Abandon this game and return to the game list?",
                    lambda: self.app.pop(self))
            return
        if self.record is None or not self.record.human_moves:
            self.app.pop(self)                 # nothing played yet: nothing to keep or lose
            return

        def chosen(choice: str | None) -> None:
            if choice == "Abandon":
                self.abandon()
                self.app.pop(self)
            elif choice == "Save and leave":
                self.app.pop(self)
        self.app.push(Dialog("Leave table", f"Your game is saved after every move. Pick {self.game.name} again "
                             "to carry on, or abandon it (it counts as abandoned in your statistics).",
                             ("Save and leave", "Abandon", "Keep playing"), chosen))

    def _click_card(self, ev: Mouse) -> bool:
        for rect, zone, idx in reversed(self.hitboxes):
            if rect.contains(ev.x, ev.y):
                card = zone.cards[idx][0]
                matches = [n for n, it in enumerate(self.menu.items)
                           if isinstance(it.value, Action) and card in it.value.cards
                           and (it.value.source in (None, zone.name) or zone.name.startswith("hand"))]
                if not matches:
                    return True
                if self.menu.index in matches:
                    self.menu.select()  # second click plays it
                else:
                    self.menu.index = matches[0]
                return True
        return False

    # ----------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        th = theme()
        view = self.table_view()
        W, H = s.width, s.height
        # header / footer
        s.fill(" ", th.panel, Rect(0, 0, W, 1))
        x = s.text(1, 0, "♠♥♦♣ ", th.accent)
        x = s.text(x, 0, view.title, th.title)
        msg = self.table_message()
        if msg:
            s.text(x, 0, "  ·  ", th.muted)
            s.markup(x + 5, 0, msg[: max(0, W - x - 6)], th.text)
        # card size and side-panel width adapt to the terminal
        self.size, side = self.pick_size(view, W, H)
        key_hints(s, H - 1, [("↑↓", "choose"), ("enter", "play"), ("?", "rules"), ("+/-", f"cards: {self.size.name}"
                                                                             + ("" if self.size_choice else " (auto)")),
                               ("esc", "leave")], 1)
        table = Rect(1, 1, W - side - 2, H - 2)
        if side:
            self._draw_side(s, Rect(W - side, 1, side, H - 2), view)
        else:
            table = Rect(1, 1, W - 2, H - 13)
            self._draw_side(s, Rect(0, H - 12, W, 11), view)
        self._draw_table(s.sub(table), view)

    def _selected_action(self) -> Action | None:
        it = self.menu.current
        return it.value if it and isinstance(it.value, Action) else None

    def _draw_side(self, s: Surface, r: Rect, view: TableView) -> None:
        th = theme()
        status_h = len(view.status) + 2 if view.status else 0
        menu_h = len(self.menu.items) + 2
        log_min = 5
        if status_h + menu_h + log_min > r.h:
            status_h = max(3 if status_h else 0, r.h - menu_h - log_min)
        if status_h + menu_h + log_min > r.h:
            menu_h = max(3, r.h - status_h - log_min)
        rows = r.split_rows(status_h, menu_h, None)
        if status_h:
            inner = panel(s, rows[0], "Table")
            for i, line in enumerate(view.status):
                inner.markup(1, i, line, th.text)
        whose = "Your move" if self.human_turn else ("Finished" if self.is_over else
                                                     "Watching" if getattr(self, "watching", False) else "Waiting")
        inner = panel(s, rows[1], whose, focus=self.human_turn)
        self.menu.draw(inner)
        inner = panel(s, rows[2], "Log")
        self.log.draw(inner.sub(1, 0, inner.width - 1, inner.height))

    def _draw_table(self, s: Surface, view: TableView) -> None:
        self.hitboxes = []
        act = self._selected_action()
        bands, heights = plan(view, self.size, s.width)
        top_h, mid_h, bot_h = heights["top"], heights["middle"], heights["bottom"]
        y_top = 0
        y_bot = max(top_h + mid_h, s.height - bot_h)
        y_mid = max(top_h, (top_h + y_bot - mid_h) // 2) if mid_h else top_h
        for area, y0 in (("top", y_top), ("middle", y_mid), ("bottom", y_bot)):
            y = y0
            for row in bands[area]:
                row_w = max(p.x + p.w for p in row)
                off = max(0, (s.width - row_w) // 2)
                for p in row:
                    self._draw_zone(s, p.zone, off + p.x, y, p.w, p.step, act)
                y += max(p.h for p in row) + 1

    def _draw_zone(self, s: Surface, z: Zone, x: int, y: int, w: int, step: int, act: Action | None) -> None:
        th = theme()
        involved = act is not None and z.name in (act.source, act.target)
        tstyle = th.accent if (z.active or involved) else th.muted
        title = ("▶ " if z.active else "") + z.title
        tx = s.text(x, y, title[:max(0, w)], tstyle)
        if z.note and tx < x + w + 12:
            s.text(tx, y, f" · {z.note}", th.text if z.active else th.muted)
        y += 1
        sel_cards = set(act.cards) if act and (act.source in (None, z.name) or z.name.startswith("hand")) else set()
        size = self.size
        cw, ch = size.w, size.h
        n = len(z.cards)
        if z.layout == "mini":
            cx = x
            for c, up in z.cards:
                cx = s.markup(cx, y, mini(c, up)) + 1
            return
        if n == 0 and not z.slots:
            draw_slot(s, x, y, "K" if z.layout == "cascade" else (z.title if len(z.title) == 1 else ""),
                      selected=involved, size=size)
            return
        if z.layout in ("stack", "hidden"):
            c, up = z.cards[-1]
            draw_card(s, x, y, c, up, size=size, selected=involved or c in sel_cards)
            self._hit(s, x, y, cw, ch, z, n - 1)
            if z.layout == "hidden" or n > 1:
                badge(s, x, y, f"×{n}", size, up)
            return
        if z.layout == "cascade":
            cy = y
            for i, ((c, up), r) in enumerate(zip(z.cards, _cascade_rows(z.cards, size))):
                draw_card(s, x, cy, c, up, size=size, rows=r, selected=c in sel_cards and up)
                self._hit(s, x, cy, cw, r, z, i)
                cy += r
            return
        raise_sel = z.area == "bottom" and z.layout in ("fan", "row")
        if raise_sel:
            y += 1
        for i in range(n, z.slots):  # reserved but still empty positions (e.g. turn and river)
            draw_slot(s, x + i * step, y, size=size)
        for i, (c, up) in enumerate(z.cards):
            cx = x + i * step
            last = i == len(z.cards) - 1
            visible_w = cw if last or z.layout == "row" and step > cw else min(cw, step)
            sel = up and c in sel_cards
            dy = -1 if (sel and raise_sel) else 0
            draw_card(s, cx, y + dy, c, up, size=size, selected=sel, dim=z.dim)
            self._hit(s, cx, y + dy, visible_w, ch, z, i)
            if i in z.marks:
                label = z.marks[i]
                s.text(cx + (min(cw, visible_w if not last else cw) - len(label)) // 2, y + ch, label, th.accent)

    def _hit(self, s: Surface, x: int, y: int, w: int, h: int, z: Zone, idx: int) -> None:
        ax, ay = s.to_abs(x, y)
        self.hitboxes.append((Rect(ax, ay, w, h), z, idx))


class RulesScene(Scene):
    """Full-screen rules pager for a game."""

    def __init__(self, game: CardGame):
        self.game = game
        self.pager = Pager(game.rulebook.to_markup())

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q", "?", "enter", "backspace"):
            self.app.pop(self)
            return True
        return self.pager.handle(ev)

    def draw(self, s: Surface) -> None:
        r = Rect(0, 0, s.width, s.height).centered(min(84, s.width), s.height)
        inner = panel(s, r.inset(1, 0) if r.w > 4 else r, f"Rules · {self.game.name}", focus=True,
                      footer="↑↓ / space scroll · esc close")
        self.pager.draw(inner.sub(1, 0, inner.width - 1, inner.height))


def _players_hint(g: CardGame) -> str:
    if g.max_players == 1:
        return "solo"
    return f"{g.min_players}p" if g.min_players == g.max_players else f"{g.min_players}-{g.max_players}p"


def _when(ts: float | None) -> str:
    if not ts:
        return "earlier"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


class CardsLauncher(Scene):
    """Lists every registered game (built-in and custom) with its summary, your record
    in it, and whether there's an unfinished game to resume."""

    def __init__(self):
        self.menu = Menu(on_select=self._open, on_change=lambda _i: self._preview(), numbered=True)
        self.pager = Pager("")
        self.saves = SavedGames()
        self._load()

    def _load(self) -> None:
        self.stats = CardStats()
        items = [MenuItem(g.name, g, hint=("saved · " if self.saves.has(g.key) else "") + _players_hint(g))
                 for g in REGISTRY.values()]
        self.menu.set_items(items, keep=True)
        self._preview()

    def on_resume(self) -> None:
        self._load()

    def _preview(self) -> None:
        it = self.menu.current
        if it:
            g: CardGame = it.value
            rb = g.rulebook
            text = (f"# {rb.title}\n{rb.summary}\n\n[dim]Players:[/] {rb.players}\n"
                    f"[dim]Your record:[/] {CardStats.summary(self.stats.get(g.key))}\n")
            rec = self.saves.load(g.key)
            if rec is not None:
                text += (f"[dim]Saved game:[/] {rec.human_moves} move{'' if rec.human_moves == 1 else 's'} in, "
                         f"saved {_when(self.saves.saved_at(g.key))}\n")
            text += "\n" + "\n".join(f"- {h}" for h, _ in rb.sections)
            text += "\n\n[dim]enter: play   r: read the full rules   s: statistics[/]"
            self.pager.set_text(text)

    def _open(self, item: MenuItem) -> None:
        game: CardGame = item.value
        rec = self.saves.load(game.key)
        if rec is None:
            self._start(game)
            return
        opts = [MenuItem(f"Resume ({rec.human_moves} move{'' if rec.human_moves == 1 else 's'} in)", "resume"),
                MenuItem("New game (abandon the saved one)", "new")]

        def pick(choice: MenuItem) -> None:
            self.app.pop()
            if choice.value == "resume":
                table = TableScene(game, resume=True)
                self.app.push(table)
                if not table.resumed:
                    self.app.toast("The saved game couldn't be restored, so here's a new one.", "warning", 3)
            else:
                if rec.human_moves:
                    self.stats.abandoned(game.key)
                self.saves.delete(game.key)
                self._start(game)
        self.app.push(_Picker(f"{game.name}: saved game", opts, pick))

    def _start(self, game: CardGame) -> None:
        if game.max_players > 1 and game.min_players != game.max_players:
            opts = [MenuItem(f"{n} opponent{'s' if n > 1 else ''}", n)
                    for n in range(max(1, game.min_players - 1), game.max_players)]

            def start(choice: MenuItem) -> None:
                self.app.pop()
                self.app.push(TableScene(game, game.make_players("You", choice.value)))
            self.app.push(_Picker(f"{game.name}: opponents", opts, start))
        else:
            self.app.push(TableScene(game))

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("r", "?") and self.menu.current:
            self.app.push(RulesScene(self.menu.current.value))
            return True
        if isinstance(ev, Key) and ev == "s":
            self.app.push(StatsScene(self.menu.current.value.key if self.menu.current else None))
            return True
        if isinstance(ev, Key) and ev == "o":
            from .online import OnlineMenu
            self.app.push(OnlineMenu(self.menu.current.value if self.menu.current else None))
            return True
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
            return True
        return self.menu.handle(ev) or self.pager.handle(ev)

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        s.aligned(0, "[bold #ffb36b]♠ ♥  The Card Table  ♦ ♣[/]", markup=True)
        cols = Rect(1, 2, W - 2, H - 4).split_cols(34, None, gap=1)
        self.menu.draw(panel(s, cols[0], "Games", focus=True).sub(1, 0))
        self.pager.draw(panel(s, cols[1], "About").sub(1, 0))
        key_hints(s, H - 1, [("enter", "play"), ("o", "online"), ("r", "rules"), ("s", "statistics"),
                             ("esc", "back")], 1)


class StatsScene(Scene):
    """Your record in every card game: played, won, lost, abandoned and streaks."""

    COLUMNS = (("Game", 0), ("Played", 8), ("Won", 6), ("Lost", 6), ("Win %", 7), ("Abandoned", 11),
               ("Streak", 8), ("Best", 6))

    def __init__(self, key: str | None = None):
        self.stats = CardStats()
        self.menu = Menu(on_select=lambda _it: None)
        self._load(key)

    def _load(self, key: str | None = None) -> None:
        self.stats = CardStats()
        games = list(REGISTRY.values())
        self.menu.set_items([MenuItem(g.name, g.key) for g in games], keep=key is None)
        if key is not None:
            keys = [g.key for g in games]
            if key in keys:
                self.menu.index = keys.index(key)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q", "s"):
            self.app.pop(self)
            return True
        if isinstance(ev, Key) and ev in ("x", "delete") and self.menu.current:
            key, name = self.menu.current.value, self.menu.current.label
            if any(self.stats.get(key).values()):
                confirm(self.app, "Reset statistics", f"Clear your record in {name}?",
                        lambda: (self.stats.reset(key), self._load()), yes="Clear", no="Keep")
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        s.aligned(0, "[bold #ffb36b]♠ ♥  Statistics  ♦ ♣[/]", markup=True)
        r = Rect(1, 2, W - 2, H - 4)
        inner = panel(s, r, "Your record", focus=True)
        cols = list(range(len(self.COLUMNS)))
        for drop in (5, 6, 7, 3):              # narrow: abandoned, streak, best, then lost go first
            if inner.width - 2 - sum(self.COLUMNS[c][1] for c in cols[1:]) >= 19:
                break
            cols.remove(drop)
        name_w = max(8, min(22, inner.width - 2 - sum(self.COLUMNS[c][1] for c in cols[1:])))
        widths = [name_w] + [self.COLUMNS[c][1] for c in cols[1:]]

        def row(y: int, cells: list[str], style) -> None:
            x = 1
            for i, (cell, w) in enumerate(zip([cells[c] for c in cols], widths)):
                if x >= inner.width:
                    break
                text = cell[:w - 1] if i == 0 else cell.rjust(w - 1)
                inner.text(x, y, text[: max(0, inner.width - x)], style)
                x += w
        row(0, [c for c, _ in self.COLUMNS], th.muted)
        top = max(0, min(self.menu.index - (inner.height - 3), len(self.menu.items) - (inner.height - 2)))
        totals = {k: 0 for k in ("played", "won", "lost", "abandoned")}
        for n, it in enumerate(self.menu.items):
            st = self.stats.get(it.value)
            for k in totals:
                totals[k] += st[k]
            y = 1 + n - top
            if not 1 <= y < inner.height - 1:
                continue
            pct = f"{100 * st['won'] // st['played']}%" if st["played"] else "–"
            sel = n == self.menu.index
            if sel:
                inner.fill(" ", th.highlight, Rect(0, y, inner.width, 1))
            row(y, [it.label, str(st["played"]), str(st["won"]), str(st["lost"]), pct, str(st["abandoned"]),
                    str(st["streak"]), str(st["best"])], th.highlight if sel else (th.text if st["played"] else th.muted))
        pct = f"{100 * totals['won'] // totals['played']}%" if totals["played"] else "–"
        row(inner.height - 1, ["All games", str(totals["played"]), str(totals["won"]), str(totals["lost"]), pct,
                               str(totals["abandoned"]), "", ""], th.accent)
        key_hints(s, H - 1, [("↑↓", "choose"), ("x", "reset a game"), ("esc", "back")], 1)


class _Picker(Scene):
    opaque = False

    def __init__(self, title: str, items: list[MenuItem], on_pick):
        self.title = title
        self.menu = Menu(items, on_select=on_pick)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        s.recolor("dim")
        want = max([34, mlen(self.title) + 8] + [mlen(it.label) + 8 for it in self.menu.items])
        r = Rect(0, 0, s.width, s.height).centered(min(want, s.width), len(self.menu.items) + 2)
        self.menu.draw(panel(s, r, self.title, focus=True).sub(1, 0))


def run(game: CardGame | str | None = None, **kw) -> None:
    """Open the card table (or a specific game) in the terminal."""
    if game is None:
        App(CardsLauncher(), title="hearthglyph · cards", **kw).run()
        return
    if isinstance(game, str):
        game = REGISTRY[game]
    App(TableScene(game, resume=True), title=f"hearthglyph · {game.name}", **kw).run()


def _play(name: str) -> None:
    """A sound at the table, at the games' volume (nothing where there's no sound)."""
    from ..games.options import play
    play(name)
