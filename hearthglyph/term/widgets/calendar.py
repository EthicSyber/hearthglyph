"""A month calendar for picking a date."""
from __future__ import annotations

import calendar as _cal
import datetime as dt
from typing import Callable

from ...errors import HearthTypeError, HearthValueError
from ..buffer import Surface
from ..keys import Key, Mouse
from .basic import T, Widget

_DAY_NAMES = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]


def _add_months(d: dt.date, n: int) -> dt.date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return d.replace(year=y, month=m, day=min(d.day, _cal.monthrange(y, m)[1]))


class DatePicker(Widget):
    """A month grid. Move with the arrows, change month with pageup/pagedown (year with
    shift), ``t`` jumps to today, enter or a click picks the day.

    :param value: the starting date (today by default)
    :param min_date: earliest date that can be picked
    :param max_date: latest date that can be picked
    :param first_weekday: 0 for Monday (default) … 6 for Sunday
    :param on_select: called with the chosen :class:`datetime.date`
    :param marked: dates to highlight (deadlines, events)

    It needs 22 columns and 8 rows.
    """
    can_focus = True
    WIDTH, HEIGHT = 22, 8

    def __init__(self, value: dt.date | None = None, min_date: dt.date | None = None,
                 max_date: dt.date | None = None, first_weekday: int = 0,
                 on_select: Callable[[dt.date], None] | None = None, marked=()):
        super().__init__()
        for name, v in (("value", value), ("min_date", min_date), ("max_date", max_date)):
            if v is not None and not isinstance(v, dt.date):
                raise HearthTypeError(f"{name} must be a datetime.date", field=name, value=v)
        if min_date and max_date and min_date > max_date:
            raise HearthValueError("min_date is after max_date", value=(min_date, max_date))
        if not isinstance(first_weekday, int) or not 0 <= first_weekday <= 6:
            raise HearthValueError("first_weekday must be 0 (Monday) to 6 (Sunday)", value=first_weekday)
        self.min_date, self.max_date = min_date, max_date
        self.first_weekday = first_weekday
        self.on_select = on_select
        self.marked = set(marked)
        self.value = self._clamp(value or dt.date.today())
        self.selected: dt.date | None = None
        self._cells: dict[tuple[int, int], dt.date] = {}

    def _clamp(self, d: dt.date) -> dt.date:
        if self.min_date and d < self.min_date:
            return self.min_date
        if self.max_date and d > self.max_date:
            return self.max_date
        return d

    def allowed(self, d: dt.date) -> bool:
        """True if ``d`` is inside min_date..max_date."""
        return not (self.min_date and d < self.min_date) and not (self.max_date and d > self.max_date)

    def move(self, days: int = 0, months: int = 0) -> None:
        """Move the highlighted day (clamped to the allowed range)."""
        d = self.value
        try:
            if months:
                d = _add_months(d, months)
            d = d + dt.timedelta(days=days)
        except (OverflowError, ValueError):
            return
        self.value = self._clamp(d)

    def pick(self, d: dt.date | None = None) -> None:
        """Choose a date (the highlighted one by default)."""
        d = d or self.value
        if not self.allowed(d):
            return
        self.value = self.selected = d
        if self.on_select:
            self.on_select(d)

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            pos = self._local_mouse(ev)
            if pos is None:
                return False
            if ev.action == "scroll_up":
                self.move(months=-1)
            elif ev.action == "scroll_down":
                self.move(months=1)
            elif ev.action == "press":
                x, y = pos
                if y == 0 and x <= 1:
                    self.move(months=-1)
                elif y == 0 and x >= self.WIDTH - 2:
                    self.move(months=1)
                else:
                    d = self._cells.get((x // 3, y))
                    if d is not None:
                        self.pick(d)
            else:
                return False
            return True
        if not isinstance(ev, Key) or (getattr(self, "_group", None) is not None and not self.focused):
            return False
        moves = {"left": (-1, 0), "right": (1, 0), "up": (-7, 0), "down": (7, 0), "pageup": (0, -1),
                 "pagedown": (0, 1), "shift+pageup": (0, -12), "shift+pagedown": (0, 12)}
        if str(ev) in moves:
            d, m = moves[str(ev)]
            self.move(d, m)
        elif ev == "home":
            self.value = self._clamp(self.value.replace(day=1))
        elif ev == "end":
            self.value = self._clamp(self.value.replace(day=_cal.monthrange(self.value.year, self.value.month)[1]))
        elif ev == "t":
            self.value = self._clamp(dt.date.today())
        elif ev in ("enter", "space"):
            self.pick()
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        v = self.value
        title = f"{_cal.month_name[v.month]} {v.year}"
        s.text(0, 0, "‹", th.accent)
        s.text(max(1, (self.WIDTH - len(title)) // 2), 0, title, th.title)
        s.text(self.WIDTH - 1, 0, "›", th.accent)
        names = _DAY_NAMES[self.first_weekday:] + _DAY_NAMES[:self.first_weekday]
        for i, n in enumerate(names):
            weekend = (i + self.first_weekday) % 7 >= 5
            s.text(i * 3 + 1, 1, n, th.muted if not weekend else th.warn)
        cal = _cal.Calendar(self.first_weekday)
        today = dt.date.today()
        self._cells = {}
        for row, week in enumerate(cal.monthdatescalendar(v.year, v.month)):
            for col, d in enumerate(week):
                y = row + 2
                self._cells[(col, y)] = d
                txt = f"{d.day:>2}"
                if d.month != v.month or not self.allowed(d):
                    st = th.muted + "dim"
                elif d == v:
                    st = th.highlight if self.focused else th.highlight_dim
                elif d == self.selected:
                    st = th.accent
                elif d in self.marked:
                    st = th.info + "bold"
                elif d == today:
                    st = th.good + "underline"
                else:
                    st = th.text
                if d == v:
                    s.text(col * 3, y, f"[{txt}]" if not self.focused else f" {txt} ", st)
                else:
                    s.text(col * 3 + 1, y, txt, st)


__all__ = ["DatePicker"]
