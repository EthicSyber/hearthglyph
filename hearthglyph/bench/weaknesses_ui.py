"""The screen that lists what's published about a program a scan found."""
from __future__ import annotations

from typing import Any, Callable, Sequence

from ..term import Column, Keymap, Scene, Table, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.markup import escape
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .ports import PortResult
from .weaknesses import NOTICE, OLD_DAYS, REACH, Report, Weakness, WeaknessList, fetch_weaknesses, load_weaknesses

__all__ = ["WeaknessScene", "LatestList"]

_WHO = {"N": "anyone", "L": "with a login", "U": "tricks someone", "I": "already on it", "": ""}


class LatestList:
    """The list of weaknesses the scan screens look versions up in, read when it's first needed. :meth:`update` fetches the
    latest one while the screens stay open, and looks up again what was found so far.

    :param known: the list to start with (:func:`~hearthglyph.bench.weaknesses.load_weaknesses`'s, unless you say)
    :param fetch: what fetches the latest (tests pass their own)
    """

    def __init__(self, known: "WeaknessList | None" = None, fetch: Callable[[], WeaknessList] = fetch_weaknesses):
        self._known, self._fetch = known, fetch
        self.updates = 0                                                 # how many times a newer list has come
        self.busy = False
        self._checked: list[Sequence[PortResult]] = []

    @property
    def known(self) -> WeaknessList:
        """The list."""
        if self._known is None:
            self._known = load_weaknesses()
        return self._known

    @property
    def old(self) -> bool:
        """Whether the list has been read and is an old one."""
        return self._known is not None and self._known.age() > OLD_DAYS

    @property
    def text(self) -> str:
        """How old the list is, and which key gets a newer one if it's old. Nothing before it has been read."""
        if self.busy:
            return "fetching the latest list"
        if self._known is None:
            return ""
        return self._known.when + (": u gets the latest" if self.old else "")

    def check(self, results: Sequence[PortResult]) -> None:
        """Look up what was found on a device's ports (see :meth:`~hearthglyph.bench.weaknesses.WeaknessList.check`)."""
        self._checked.append(results)
        self.known.check(results)

    def watch(self, results: Sequence[PortResult]) -> None:
        """Look these up again too when a newer list comes, though they weren't looked up here: they're from a saved scan."""
        self._checked.append(results)

    def forget(self) -> None:
        """Let go of what was found: a new scan is starting."""
        self._checked.clear()

    def update(self, app: Any, then: Callable[[], None] = lambda: None) -> None:
        """Fetch the latest list in the background, look up again what was found, say how it went, and call ``then``."""
        if self.busy:
            return
        self.busy = True

        def fetch() -> tuple[int, WeaknessList]:
            return self.known.day.toordinal(), self._fetch()

        def done(got: tuple[int, WeaknessList]) -> None:
            self.busy = False
            had, new = got
            if new.day.toordinal() <= had:
                app.toast(f"you have the latest: {self.known.when}")
                return
            self._known = new
            self.updates += 1
            for results in list(self._checked):
                new.check(results)
            app.toast(f"{len(new):,} published weaknesses, {new.when}")
            then()

        def failed(e: BaseException) -> None:
            self.busy = False
            app.toast(getattr(e, "message", "") or str(e), "bad")
        app.toast("fetching the latest list of weaknesses")
        app.run_in_thread(fetch, on_done=done, on_error=failed, name="weaknesses")


class WeaknessScene(Scene):
    """The published weaknesses of one or more programs, worst first, and what to do about them. ``tab`` shows the next
    program, ``l`` only the likely ones, ``u`` fetches the latest list, and ``ctrl+y`` copies what's shown.

    :param reports: from :meth:`~hearthglyph.bench.weaknesses.WeaknessList.look_up`
    :param latest: what ``u`` updates, and ``again`` gives the reports afresh once it has
    """

    def __init__(self, reports: Sequence[Report], latest: "LatestList | None" = None,
                 again: "Callable[[], Sequence[Report]] | None" = None):
        self.reports = list(reports)
        self.latest, self._again = latest, again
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

    def fetch(self) -> None:
        """Fetch the latest list, and look these up in it."""
        def then() -> None:
            self.reports = list(self._again() if self._again is not None else ()) or self.reports
            self.at = min(self.at, len(self.reports) - 1)
            self._fill()
        if self.latest is not None:
            self.latest.update(self.app, then)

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
            if ev == "u" and self.latest is not None:
                self.fetch()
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
        x = 1 + s.text(1, 0, truncate(r.product.text + more, W - 2), th.title)
        age = self.latest.text if self.latest is not None else r.age
        if age and x < W - 6:
            old = self.latest is not None and self.latest.old
            s.text(x, 0, truncate(f"  · {age}", W - 1 - x), th.warn if old else th.muted)
        s.text(1, 1, truncate(r.text, W - 2),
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
                  + [("l", "all of them" if self.only_likely else "likely ones only")]
                  + ([("u", "get the latest list")] if self.latest is not None else []) + [("ctrl+y", "copy"), ("?", "keys"), ("esc", "back")])
