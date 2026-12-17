"""Writing a person's conversation in the map editor: the conversation as JSON on the left, what's
wrong with it on the right as you type, and ``ctrl+t`` to try it (with a fresh party, in a box
like the game's). ``ctrl+s`` keeps it; ``esc`` goes back without it.

See :mod:`hearthglyph.realm.dialogue` for what a conversation can say and do.
"""
from __future__ import annotations

import json
from typing import Any, Callable

from ..term import Key, Menu, MenuItem, Rect, Scene, Surface, TextArea, confirm, panel
from ..term import current_theme as theme
from .dialogue import Conversation, PartyContext, from_lines

__all__ = ["ConversationEditor", "TryTalk", "starter"]


def starter(name: str, lines: list[str] | None = None) -> dict[str, Any]:
    """A conversation to start from: what they already say, and a question with two answers."""
    tree = from_lines(lines or [f"Hello. I'm {name}."])
    tree["nodes"]["hello"]["choices"] = [
        {"text": "Tell me about this place.", "go": "about"},
        {"text": "Goodbye."}]
    tree["nodes"]["about"] = {"say": "Not much to tell. Yet.", "next": "hello"}
    return tree


class ConversationEditor(Scene):
    """Edit ``tree`` (a conversation) for ``name``; ``on_save(tree)`` when kept. ``check(tree)``
    lists its problems (the map's, with the game's items, quests and shops)."""

    def __init__(self, name: str, tree: Any, on_save: Callable[[Any], Any],
                 check: Callable[[Any], list[str]], portrait: str | None = None, title: str = "conversation",
                 tryable: bool = True):
        self.name, self.on_save, self.check, self.portrait = name, on_save, check, portrait
        self.title, self.tryable = title, tryable
        self.original = json.dumps(tree, indent=2, ensure_ascii=False)
        self.area = TextArea(self.original, line_numbers=True, tab_size=2, on_change=lambda _t: self._recheck())
        self.area.focused = True
        self.tree: Any = tree
        self.problems: list[str] = []
        self._recheck()

    def _recheck(self) -> None:
        text = "\n".join(self.area.lines)
        try:
            self.tree = json.loads(text)
        except json.JSONDecodeError as e:
            self.tree = None
            self.problems = [f"error: line {e.lineno}, column {e.colno}: {e.msg}"]
            return
        self.problems = self.check(self.tree)

    @property
    def errors(self) -> list[str]:
        return [p for p in self.problems if p.startswith("error")]

    @property
    def changed(self) -> bool:
        return "\n".join(self.area.lines) != self.original

    def save(self) -> None:
        if self.errors:
            self.app.toast("Fix the problems first", "warn", 2)
            return
        self.on_save(self.tree)
        self.app.pop(self)

    def leave(self) -> None:
        if not self.changed:
            self.app.pop(self)
            return
        confirm(self.app, "Leave the conversation?", "Your changes to it won't be kept.", lambda: self.app.pop(self),
                yes="Leave it", no="Keep writing")

    def try_it(self) -> None:
        if not self.tryable:
            return
        if self.errors or not isinstance(self.tree, dict):
            self.app.toast("Fix the problems first", "warn", 2)
            return
        self.app.push(TryTalk(self.name, self.tree, self.portrait))

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev == "ctrl+s":
                self.save()
                return True
            if ev == "ctrl+t":
                self.try_it()
                return True
            if ev == "escape":
                self.leave()
                return True
        self.area.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        th = theme()
        side = max(28, min(44, s.width // 3))
        left = Rect(0, 0, s.width - side, s.height - 1)
        inner = panel(s, left, f"{self.name}'s {self.title}", focus=True)
        self.area.draw(inner)
        right = Rect(s.width - side, 0, side, s.height - 1)
        box = panel(s, right, "Problems" if self.problems else "Ready")
        y = 0
        if not self.problems:
            box.text(0, 0, "Nothing wrong." + (" ctrl+t to try it." if self.tryable else ""), th.good)
        for p in self.problems:
            kind, _, msg = p.partition(": ")
            style = th.bad if kind == "error" else th.warn
            box.text(0, y, "✗" if kind == "error" else "!", style)
            for line in _wrap(msg, box.width - 2):
                if y >= box.height:
                    break
                box.text(2, y, line, style)
                y += 1
        s.text(0, s.height - 1, " ctrl+s keep · " + ("ctrl+t try it · " if self.tryable else "") + "esc back ", th.muted)


def _wrap(text: str, width: int) -> list[str]:
    out, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    return out + ([line] if line else [])


class TryTalk(Scene):
    """A conversation tried out with a fresh party: what would be given, paid or opened is
    noted, not done."""
    opaque = False

    def __init__(self, name: str, tree: dict[str, Any], portrait: str | None = None):
        from .ui import Adventure
        self.name, self.tree = name, tree
        self.ctx = PartyContext(Adventure(1))
        self.talk = Conversation(tree, self.ctx, name)
        self.notes: list[str] = []
        self._build()

    def _build(self) -> None:
        t = self.talk
        items = [MenuItem(c.text, c) for c in t.choices] or [
            MenuItem("…" if t._node().get("next") else "(the end)", "on")]
        self.menu = Menu(items, on_select=self._pick, marker="▸ ")

    def _pick(self, item: MenuItem) -> None:
        t = self.talk
        if item.value == "on":
            t.go_on()
        else:
            t.choose(item.value)
        self.notes += t.messages
        t.messages.clear()
        if t.opened is not None:
            what = {"shop": "a shop opens", "inn": "a night at the inn", "fight": "a fight starts"}[t.opened[0]]
            self.notes.append(f"(here {what})")
        if t.done:
            self.notes.append("(the conversation ends)")
            self.menu = Menu([MenuItem("Back to writing", "back")], on_select=lambda _i: self.app.pop(self))
            return
        self._build()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
            return True
        self.menu.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        th = theme()
        s.recolor("dim")
        w = min(72, s.width - 2)
        lines: list[str] = []
        for para in (self.talk.text if not self.talk.done else "").split("\n"):
            lines += _wrap(para, w - 4) or [""]
        notes = self.notes[-4:]
        h = len(lines) + len(notes) + len(self.menu.items) + 5
        r = Rect(0, 0, s.width, s.height).centered(w, min(h, s.height))
        inner = panel(s, r, f"{self.name} (trying it out)", focus=True)
        for i, line in enumerate(lines[: max(0, inner.height - len(self.menu.items) - len(notes) - 1)]):
            inner.text(0, i, line, th.text)
        for j, n in enumerate(notes):
            inner.text(0, inner.height - len(self.menu.items) - len(notes) - 1 + j, n, th.muted)
        self.menu.draw(inner.sub(Rect(0, inner.height - len(self.menu.items), inner.width, len(self.menu.items))))
