"""The ``hearthglyph detect --known-bad`` screen: the lists of known bad addresses, names, links and files."""
from __future__ import annotations

from typing import Any, Callable

from ..term import App, Keymap, Menu, Scene, ask_text, key_hints, panel
from ..term.app import alert, confirm
from ..term.buffer import Surface
from ..term.dialogs import pick_file
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .detect_ui import _style
from .knownbad import KEY_PAGES, PUBLISHED_LISTS, BadList, add_bad_list, bad_lists, fetch_bad_list, keep_service_key, look_up, remove_bad_list, service_key, too_soon
from .logs import one_line
from .logs_ui import _aside, _trouble
from .sigma import RULE_LEVELS

__all__ = ["BadListsScene", "run_bad_lists"]


class _Level(Scene):
    """How serious it is to find something that's on a list."""
    app_keys = False
    opaque = False

    def __init__(self, chosen: Callable[[str], None]) -> None:
        self.menu = Menu([(x, x) for x in reversed(RULE_LEVELS)], on_select=self._select)
        self.menu.index = RULE_LEVELS[::-1].index("medium")
        self.chosen = chosen

    def _select(self, item: Any) -> None:
        self.app.pop(self)
        self.chosen(item.value)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
        else:
            self.menu.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        s.recolor("dim")
        r = Rect(0, 0, s.width, s.height).centered(min(60, s.width - 2), min(len(self.menu.items) + 2, s.height - 2))
        self.menu.draw(panel(s, r, "How serious is it to find one of these?", focus=True, footer="enter choose · esc back"))


class BadListsScene(Scene):
    """The lists that are kept here, and the published ones that could be, with the chosen one below. Enter or ``f`` fetches it, ``a`` adds one from a file, ``l`` looks something up, ``u`` fetches
    all there are again and ``D`` takes one away.

    :param fetch: what fetches one, by its name and a key: :func:`~hearthglyph.bench.knownbad.fetch_bad_list`
    """

    def __init__(self, fetch: "Callable[[str, str], BadList]" = lambda name, key: fetch_bad_list(name, key=key)) -> None:
        self._get = fetch
        self.lists: list[BadList] = []
        self.problems: list[str] = []
        self.busy = ""
        self.said: list[tuple[bool, str]] = []                         # whether it went well, and what came of it
        self.at = 0
        self.keymap = Keymap(name="Lists")
        for name, do, key in (("Fetch it, or read it again", self.fetch, "f"), ("Add one from a file", self.add, "a"), ("Look something up", self.look, "l"),
                              ("Fetch all of them again", self.update_all, "u"), ("Take it away", self.forget, "D")):
            self.keymap.add(name, do, key, group="Lists")

    def on_enter(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        """See which lists there are."""
        self.problems = []
        self.lists = bad_lists(self.problems)
        self.at = max(0, min(self.at, len(self.names) - 1))

    @property
    def names(self) -> list[str]:
        """All there are: those that are here, and then the published ones that aren't."""
        here = [x.name for x in self.lists]
        return here + [x for x in PUBLISHED_LISTS if x not in here]

    @property
    def current(self) -> BadList | None:
        """The chosen list, if it's here."""
        return self.lists[self.at] if self.at < len(self.lists) else None

    def _work(self, names: list[str], key: str = "") -> None:
        """Fetch lists, one after the other."""
        if self.busy:
            return
        self.said = [(True, why) for name in names if (why := too_soon(name))]
        left = [x for x in names if not too_soon(x)]

        def go() -> None:
            if not left:
                self.busy = ""
                self.refresh()
                return
            name = left.pop(0)
            self.busy = f"fetching {PUBLISHED_LISTS[name].title if name in PUBLISHED_LISTS else name}…"

            def done(got: BadList) -> None:
                if key:
                    keep_service_key(PUBLISHED_LISTS[name].key, key)
                self.said += [(True, got.text), *((True, x) for x in got.notes)]
                go()

            def failed(e: BaseException) -> None:
                self.said.append((False, _trouble(e)))
                go()
            _aside(self.app, lambda: self._get(name, key), done, failed)
        go()

    def fetch(self) -> None:
        """Fetch the chosen list, or read it from its file again."""
        name = self.names[self.at]
        it = PUBLISHED_LISTS.get(name)
        if it is not None and it.key and not service_key(it.key):
            ask_text(self.app, f"{it.title} needs a key", f"{KEY_PAGES[it.key]} gives you one for nothing. Paste it here", lambda text: self._work([name], text.strip()), width=84)
            return
        self._work([name])

    def update_all(self) -> None:
        """Fetch every list that's here again."""
        if self.lists:
            self._work([x.name for x in self.lists])

    def add(self) -> None:
        """Add a list from a file."""
        def chosen(path: Any) -> None:
            def with_level(level: str) -> None:
                self.busy = f"reading {path}…"

                def done(got: BadList) -> None:
                    self.busy, self.said = "", [(True, got.text)]
                    self.refresh()

                def failed(e: BaseException) -> None:
                    self.busy, self.said = "", [(False, _trouble(e))]
                _aside(self.app, lambda: add_bad_list(path, level=level), done, failed)
            self.app.push(_Level(with_level))
        if not self.busy:
            pick_file(self.app, on_pick=chosen)

    def look(self) -> None:
        """Look an address, a name, a link or a hash up."""
        def show(text: str) -> None:
            def done(got: Any) -> None:
                alert(self.app, one_line(text, 60), "\n\n".join(one_line(x.text, 600) for x in got[:6]) + (f"\n\nand {len(got) - 6} more" if len(got) > 6 else "")
                      or "It's on none of the lists that are here. That doesn't mean it's harmless.")
            _aside(self.app, lambda: look_up(text), done, lambda e: self.app.toast(_trouble(e), "bad"))
        ask_text(self.app, "Look something up", "An address, a name, a link or a file's hash", show, width=84)

    def forget(self) -> None:
        """Take the chosen list away, if you're sure."""
        x = self.current
        if x is None or self.busy:
            return

        def go() -> None:
            def failed(e: BaseException) -> None:
                self.app.toast(_trouble(e), "bad")
            _aside(self.app, lambda: remove_bad_list(x.name), lambda _: self.refresh(), failed)
        confirm(self.app, "Take this list away?", f"{one_line(x.title, 200)}\n\nNothing on it is looked for any more. The alerts it gave stay.", go, yes="Take it away", no="Keep")

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        last = len(self.names) - 1
        if ev in ("up", "down"):
            self.at = max(0, min(last, self.at + (1 if ev == "down" else -1)))
        elif ev in ("home", "end"):
            self.at = 0 if ev == "home" else last
        elif ev == "enter":
            self.fetch()
        elif ev in ("escape", "q"):
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
        else:
            return False
        return True

    def about(self) -> list[tuple[str, Any]]:
        """What's said about the chosen list, with how it looks."""
        th = _theme()
        x = self.current
        it = PUBLISHED_LISTS.get(self.names[self.at])
        if x is None:
            assert it is not None
            return [(f"{it.title}: {it.about}", th.text), (f"by {it.by}", th.muted), (f"Not fetched yet: enter fetches it from {it.urls[0].split('/')[2]}." + (f" It needs a key from {it.key}, which costs nothing." if it.key else ""), th.accent)]
        out = [(x.text, th.warn if x.old else th.text), (f"{x.level}: that's what an alert is when something on it turns up, more if somebody signed in from there, less if they were kept out", _style(x.level))]
        return out + ([(x.about, th.text)] if x.about else []) + [(f"by {x.by}" if x.by else f"from {x.source}", th.muted), *((n, th.muted) for n in x.notes)]

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        y = 0
        for good, text in [*((False, x) for x in self.problems), *self.said[-6:]]:
            for line in wrap(("· " if good else "✖ ") + one_line(text, 600), W - 2)[:3]:
                s.text(1, y, line, th.accent if good else th.bad)
                y += 1
        if self.busy:
            s.text(1, y, truncate("· " + one_line(self.busy), W - 2), th.accent)
            y += 1
        low = min(8, max(4, (H - 1 - y) // 2))
        names = self.names
        box = panel(s, Rect(0, y, W, H - 1 - low - y), f"Known bad: {len(self.lists):,} list{'s' * (len(self.lists) != 1)} here")
        first = max(0, min(self.at - box.height // 2, len(names) - box.height))
        for row, n in enumerate(range(first, min(len(names), first + box.height))):
            x = self.lists[n] if n < len(self.lists) else None
            if x is not None:
                text, style = f"{x.name:<12} {x.level:<13} {x.what}, {x.age_words}", th.warn if x.old else th.text
            else:
                text, style = f"{names[n]:<12} {'not fetched':<13} {PUBLISHED_LISTS[names[n]].about}", th.muted
            if n == self.at:
                box.fill(" ", th.selection, Rect(0, row, box.width, 1))
            box.text(0, row, truncate(one_line(text), box.width), th.selection if n == self.at else style)
        box = panel(s, Rect(0, H - 1 - low, W, low), names[self.at])
        lines = [(part, style) for text, style in self.about() for part in wrap(one_line(text, 600), box.width)]
        for row, (text, style) in enumerate(lines[:box.height]):
            box.text(0, row, text, style)
        key_hints(s, H - 1, [("enter", "fetch it"), ("a", "add a file"), ("l", "look something up"), ("u", "fetch all again"), ("D", "take away"), ("?", "keys"), ("q", "back" if len(self.app.stack) > 1 else "quit")])


def run_bad_lists(**app_options: Any) -> None:
    """Open the screen with the lists of known bad things."""
    app = App(BadListsScene(), title="known bad", **app_options)
    app.keymap.standard()
    app.run()
