"""The screen that lists what's published about a program a scan found."""
from __future__ import annotations

from typing import Any, Sequence

from ..term import Column, Keymap, Scene, Table, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.markup import escape
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .weaknesses import NOTICE, REACH, Report, Weakness

__all__ = ["WeaknessScene"]

_WHO = {"N": "anyone", "L": "with a login", "U": "tricks someone", "I": "already on it", "": ""}


class WeaknessScene(Scene):
    """The published weaknesses of one or more programs, worst first, and what to do about them. ``tab`` shows the next
    program, ``l`` only the likely ones, and ``ctrl+y`` copies the list.

    :param reports: from :meth:`~hearthglyph.bench.weaknesses.WeaknessList.look_up`
    """

    def __init__(self, reports: Sequence[Report]):
        self.reports = list(reports)
        self.at = 0
        self.only_likely = False
        self.table = Table([Column("cve", "Number", width=16), Column("score", "Score", width=5, align="right"),
                            Column("severity", "", width=8), Column("used", "Attackers use it", width=16),
                            Column("sure", "Here", width=6), Column("who", "Who could", width=14),
                            Column("text", "What it is", width="1*", fmt=escape)], empty_text="none")
        self.table.focused = True
        self.keymap = Keymap(name="Weaknesses")
        self.keymap.add("Copy the list", self.copy, "ctrl+y", group="Weaknesses")
        self._fill()

    @property
    def report(self) -> Report:
        """The one on screen."""
        return self.reports[self.at]

    def _fill(self) -> None:
        self.table.set_rows([{"cve": w.cve, "score": "" if w.score is None else f"{w.score:.1f}", "severity": w.severity,
                              "used": f"since {w.exploited[:4]}" if w.exploited else "", "sure": "likely" if w.sure == "likely" else "maybe",
                              "who": _WHO[w.reach], "text": w.text, "weakness": w}
                             for w in (self.report.likely if self.only_likely else self.report.found)])

    def copy(self) -> None:
        """Copy the list, tab-separated, with a link for each."""
        self.app.copy("".join(f"{r['cve']}\t{r['score']}\t{r['sure']}\t{r['used']}\t{r['text']}\t{r['weakness'].link}\n" for r in self.table.view))
        self.app.toast("copied")

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev in ("escape", "q"):
                if len(self.app.stack) > 1:
                    self.app.pop(self)
                else:
                    self.app.quit()
                return True
            if ev == "tab" and len(self.reports) > 1:
                self.at = (self.at + 1) % len(self.reports)
                self._fill()
                return True
            if ev == "l":
                self.only_likely = not self.only_likely
                self._fill()
                return True
        return self.table.handle(ev)

    def _about(self, w: Weakness, width: int) -> list[tuple[str, Any]]:
        th = _theme()
        out = [(line, th.text) for line in wrap(w.text, width)[:3]]
        out.append((f"Who could use it: {REACH[w.reach]}", th.text))
        if w.exploited:
            out.append((f"Attackers are known to use it (listed by CISA on {w.exploited})" + (", for ransomware too" if w.ransomware else ""), th.bad))
        if w.why:
            out += [(line, th.warn) for line in wrap("It can't be told from here: " + w.why, width)]
        fixed = f"Fixed in {w.fixed}.  " if w.fixed else f"In versions up to {w.last}.  " if w.last else ""
        out.append((fixed + (self.report.page.format(w.cve) or w.link), th.muted))
        return out

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        r = self.report
        more = f"  ({self.at + 1} of {len(self.reports)})" if len(self.reports) > 1 else ""
        s.text(1, 0, truncate(r.product.text + more, W - 2), th.title)
        s.text(1, 1, truncate(r.text + (f"  · {r.age}" if r.age else ""), W - 2),
               th.warn if r.found else th.muted)
        row = self.table.current
        about = self._about(row["weakness"], W - 4) if row else []
        advice = [line for part in r.advice.split("\n") for line in wrap(part, W - 4)]
        room = H - 12 - len(advice)
        about = about[:max(0, room)]
        top = H - 2 - len(advice) - 1
        box = len(about) + 2 if about else 0
        self.table.draw(panel(s, Rect(0, 2, W, top - 2 - box), "Likely ones" if self.only_likely else "Published weaknesses", focus=True))
        if about:
            inner = panel(s, Rect(0, top - box, W, box), row["cve"])
            for i, (text, style) in enumerate(about):
                inner.text(0, i, truncate(text, inner.width), style)
        for i, line in enumerate(advice):
            s.text(1, top + i, truncate(line, W - 2), th.text)
        s.text(1, H - 2, truncate(NOTICE, W - 2), th.muted)
        key_hints(s, H - 1, ([("tab", "next program")] if len(self.reports) > 1 else [])
                  + [("l", "all of them" if self.only_likely else "likely ones only"), ("ctrl+y", "copy"), ("?", "keys"), ("esc", "back")])
