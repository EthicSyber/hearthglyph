"""Named actions with key bindings: one place for what a key does, what the palette lists and
what the ``?`` help shows, with bindings people can change and that are remembered.

    keys = Keymap()

    @keys.action("Save", "ctrl+s", group="File")
    def save(): ...

    keys.add("Next page", self.next_page, "n", "pagedown", group="View")

A scene with a ``keymap`` attribute has its actions run by the app, and ``app.keymap`` holds the
ones that work everywhere. ``app.keymap.standard()`` adds ``?`` (the key help, where bindings can
be changed) and ``ctrl+p`` (the command palette, listing every action).

Keys with Ctrl or Alt held, and function keys, run their action before the scene sees them.
Plain keys (letters, enter, arrows) go to the scene first and run an action only if the scene
didn't use them, so typing in a text box never sets off a binding.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from ..errors import HearthKeyError, HearthTypeError, HearthValueError, KeySpecError, StorageError
from .keys import ALT, CTRL, Key

__all__ = ["Action", "Keymap", "is_early", "keymaps_for", "all_commands", "show_keys", "KeyHelp"]


def _norm(spec: "str | Key") -> str:
    if isinstance(spec, Key):
        return str(spec)
    try:
        return str(Key.parse(spec))
    except KeySpecError as e:
        raise KeySpecError(f"{spec!r} isn't a key", value=spec, cause=e,
                           hint='write keys like "q", "enter", "ctrl+s", "shift+tab", "f5"') from e


def is_early(spec: "str | Key") -> bool:
    """True for keys that run their action before the scene sees them: anything with Ctrl or
    Alt, and function keys."""
    k = spec if isinstance(spec, Key) else Key.parse(_norm(spec))
    return bool(k.mods & (CTRL | ALT)) or re.fullmatch(r"f\d{1,2}", k.name) is not None


def key_label(spec: str) -> str:
    """How a key is shown: ``ctrl+s`` → ``Ctrl+S``, ``pagedown`` → ``PgDn``."""
    names = {"pageup": "PgUp", "pagedown": "PgDn", "escape": "Esc", "enter": "Enter", "space": "Space",
             "backspace": "Bksp", "delete": "Del", "insert": "Ins", "tab": "Tab", "home": "Home", "end": "End",
             "up": "↑", "down": "↓", "left": "←", "right": "→"}
    if spec.endswith("++"):
        mods, name = spec[:-2].split("+"), "+"
    elif spec == "+":
        mods, name = [], "+"
    else:
        *mods, name = spec.split("+")
    shown = names.get(name, name.upper() if re.fullmatch(r"f\d+", name) else name)
    if mods and len(shown) == 1:
        shown = shown.upper()
    return "+".join([m.capitalize() for m in mods if m] + [shown])


@dataclass
class Action:
    """Something to do, with the keys that do it.

    :param id: a stable name for it (``"file.save"``); bindings are remembered by it
    :param label: what it's called in the palette and the help
    :param run: called with no arguments
    :param keys: the keys it starts with
    :param group: a heading in the help and palette ("File", "View")
    :param hint: a short description
    :param when: if given, the action only runs (and shows as available) while this returns True
    :param palette: list it in the command palette
    :param icon: a character or two for toolbars and menus (``"💾"``, ``"⎘"``, ``"+"``)
    :param checked: for something that's on or off (or one of a set): ``True``/``False``, or a
        function saying which; menus, toolbars and the palette show a tick (or a dot, ``radio``)
    :param radio: it's one choice of several (shown ● or ○ rather than ✓)
    :param off: turned off by :meth:`Keymap.enable` (as well as anything ``when`` says)

    One action is the single place a command lives: the menu bar, right-click menus, toolbars,
    the command palette and the key help all show it, enabled, ticked and labelled the same.
    """
    id: str
    label: str
    run: Callable[[], Any]
    keys: tuple[str, ...] = ()
    group: str = ""
    hint: str = ""
    when: Callable[[], bool] | None = None
    palette: bool = True
    default_keys: tuple[str, ...] = field(default=(), repr=False)
    icon: str = ""
    checked: "Callable[[], bool] | bool | None" = None
    radio: bool = False
    off: bool = False

    @property
    def enabled(self) -> bool:
        """Whether it can run now."""
        if self.off:
            return False
        try:
            return self.when is None or bool(self.when())
        except Exception:                    # noqa: BLE001 - a broken check means "not now"
            return False

    @property
    def is_checked(self) -> bool | None:
        """Whether it's ticked now (None for actions that aren't on or off)."""
        c = self.checked
        if c is None:
            return None
        try:
            return bool(c()) if callable(c) else bool(c)
        except Exception:                    # noqa: BLE001 - a broken check shows unticked
            return False

    @property
    def mark(self) -> str:
        """What menus show before its label: ✓ or ● when on, ○ for a choice that's off, a space
        for a toggle that's off, nothing otherwise."""
        on = self.is_checked
        if on is None:
            return ""
        if self.radio:
            return "●" if on else "○"
        return "✓" if on else " "

    def trigger(self) -> bool:
        """Run it if it's enabled; returns whether it ran."""
        if not self.enabled:
            return False
        self.run()
        return True

    @property
    def changed(self) -> bool:
        """True if its keys differ from the ones it started with."""
        return tuple(self.keys) != tuple(self.default_keys)


def _slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") or "action"


class Keymap:
    """A set of actions and their keys.

    :param path: a JSON file to remember changed bindings in (loaded now, saved on each change)
    :param name: shown as the heading for these actions in the help (``"Editor"``)
    """

    def __init__(self, path: "str | os.PathLike[str] | None" = None, name: str = ""):
        self.actions: dict[str, Action] = {}
        self.path = Path(path) if path is not None else None
        self.name = name
        self._saved: dict[str, list[str]] = {}
        self.problems: list[str] = []
        if self.path is not None:
            self._load()

    @classmethod
    def for_app(cls, app_name: str, file: str = "keys.json", name: str = "") -> "Keymap":
        """A keymap remembered in the app's config folder (``config_dir(app_name)/file``)."""
        from .store import config_dir
        return cls(config_dir(app_name) / file, name)

    # ------------------------------------------------------------ actions
    def add(self, label: str, run: Callable[[], Any], *keys: str, id: str | None = None, group: str = "",
            hint: str = "", when: Callable[[], bool] | None = None, palette: bool = True, icon: str = "",
            checked: "Callable[[], bool] | bool | None" = None, radio: bool = False) -> Action:
        """Add an action (replacing one with the same id). Returns it.

        :raises KeySpecError: for a key that can't be read
        """
        if not callable(run):
            raise HearthTypeError(f"the action for {label!r} must be callable", value=run)
        aid = id or (f"{_slug(group)}.{_slug(label)}" if group else _slug(label))
        norm = tuple(dict.fromkeys(_norm(k) for k in keys))
        act = Action(aid, label, run, norm, group, hint, when, palette, norm, icon, checked, radio)
        if aid in self._saved:
            act.keys = tuple(self._saved[aid])
        self.actions[aid] = act
        return act

    def action(self, label: str, *keys: str, **kw: Any) -> Callable[[Callable[[], Any]], Callable[[], Any]]:
        """Decorator form of :meth:`add`: ``@keys.action("Save", "ctrl+s")``."""
        def wrap(fn: Callable[[], Any]) -> Callable[[], Any]:
            self.add(label, fn, *keys, **kw)
            return fn
        return wrap

    def remove(self, id: str) -> None:
        """Take an action out."""
        self.actions.pop(id, None)

    def trigger(self, id: str) -> bool:
        """Run action ``id`` if it's enabled; returns whether it ran."""
        return self[id].trigger()

    def enable(self, id: str, on: bool = True) -> None:
        """Turn action ``id`` on or off everywhere it shows (menus, toolbars, palette, keys)."""
        self[id].off = not on

    def state(self, id: str) -> tuple[bool, bool | None]:
        """Whether action ``id`` is enabled, and whether it's ticked (None if it isn't on or off)."""
        a = self[id]
        return a.enabled, a.is_checked

    def __getitem__(self, id: str) -> Action:
        try:
            return self.actions[id]
        except KeyError:
            raise HearthKeyError(f"no action {id!r}", key=id, hint=f"actions: {sorted(self.actions)}") from None

    def __contains__(self, id: object) -> bool:
        return id in self.actions

    def __iter__(self):
        return iter(self.actions.values())

    def __len__(self) -> int:
        return len(self.actions)

    # ------------------------------------------------------------ keys
    def find(self, key: "str | Key") -> Action | None:
        """The action a key runs (the first one that's enabled), or None."""
        k = _norm(key)
        for a in self.actions.values():
            if k in a.keys and a.enabled:
                return a
        return None

    def keys_for(self, id: str) -> tuple[str, ...]:
        """The keys bound to an action."""
        return self[id].keys

    def match(self, ev: Any, early: bool | None = None) -> Action | None:
        """The action a key event would run, or None.

        :param early: only consider keys that run before the scene (True), only the others
            (False), or both (None)
        """
        if not isinstance(ev, Key):
            return None
        if early is not None and is_early(ev) != early:
            return None
        return self.find(ev)

    def handle(self, ev: Any, early: bool | None = None) -> bool:
        """Run the action for a key event; True if one ran."""
        act = self.match(ev, early)
        if act is None:
            return False
        act.run()
        return True

    def bind(self, id: str, *keys: str) -> list[tuple[str, str]]:
        """Set an action's keys (none: it has no key). A key used by another action in this keymap
        is taken from it. Returns ``[(key, id it was taken from)]``; remembered if there's a ``path``."""
        act = self[id]
        norm = tuple(dict.fromkeys(_norm(k) for k in keys))
        taken = self._take(norm, id)
        act.keys = norm
        self._changed()
        return taken

    def add_key(self, id: str, key: str) -> list[tuple[str, str]]:
        """Give an action one more key (taken from any other action that had it)."""
        act = self[id]
        k = _norm(key)
        if k in act.keys:
            return []
        taken = self._take((k,), id)
        act.keys = act.keys + (k,)
        self._changed()
        return taken

    def unbind(self, id: str, key: str | None = None) -> None:
        """Remove one key from an action, or all of them."""
        act = self[id]
        act.keys = () if key is None else tuple(k for k in act.keys if k != _norm(key))
        self._changed()

    def reset(self, id: str | None = None) -> None:
        """Put one action's keys (or every action's) back to how they started."""
        for a in ([self[id]] if id else list(self.actions.values())):
            self._take(a.default_keys, a.id)
            a.keys = a.default_keys
        self._changed()

    def _take(self, keys: Iterable[str], keep: str) -> list[tuple[str, str]]:
        taken = []
        for k in keys:
            for other in self.actions.values():
                if other.id != keep and k in other.keys:
                    other.keys = tuple(x for x in other.keys if x != k)
                    taken.append((k, other.id))
        return taken

    def conflicts(self) -> dict[str, list[str]]:
        """Keys bound to more than one action: ``{key: [ids]}``."""
        seen: dict[str, list[str]] = {}
        for a in self.actions.values():
            for k in a.keys:
                seen.setdefault(k, []).append(a.id)
        return {k: ids for k, ids in seen.items() if len(ids) > 1}

    # ------------------------------------------------------------ saving
    def _load(self) -> None:
        p = self.path
        if p is None or not p.exists():
            return
        try:
            data = json.loads(p.read_text("utf-8"))
        except (OSError, ValueError) as e:
            self.problems.append(f"couldn't read {p.name}: {e}")
            return
        if not isinstance(data, dict) or not isinstance(data.get("keys", {}), dict):
            self.problems.append(f"{p.name} isn't a key file; using the usual keys")
            return
        for aid, keys in data.get("keys", {}).items():
            if not isinstance(keys, list):
                continue
            good = []
            for k in keys:
                try:
                    good.append(_norm(k))
                except (KeySpecError, TypeError):
                    self.problems.append(f"ignored {k!r} for {aid}")
            self._saved[str(aid)] = good

    def overrides(self) -> dict[str, list[str]]:
        """The bindings that differ from the usual ones: ``{id: keys}``."""
        out = {aid: list(keys) for aid, keys in self._saved.items() if aid not in self.actions}
        for a in self.actions.values():
            if a.changed:
                out[a.id] = list(a.keys)
        return out

    def save(self, path: "str | os.PathLike[str] | None" = None) -> None:
        """Write the changed bindings (only those) to ``path`` or :attr:`path`.

        :raises StorageError: if it can't be written
        """
        p = Path(path) if path is not None else self.path
        if p is None:
            raise HearthValueError("this keymap has no file to save to", hint="pass a path")
        from .store import atomic_write
        data = {"version": 1, "keys": self.overrides()}
        try:
            atomic_write(p, json.dumps(data, indent=2, sort_keys=True) + "\n")
        except OSError as e:
            raise StorageError(f"couldn't save keys to {p}", cause=e, hint=str(e)) from e

    def _changed(self) -> None:
        self._saved = {aid: keys for aid, keys in self._saved.items() if aid not in self.actions}
        if self.path is not None:
            try:
                self.save()
            except StorageError as e:
                self.problems.append(str(e))

    # ------------------------------------------------------------ the rest of the system
    def commands(self) -> list:
        """The actions as palette :class:`~hearthglyph.term.dialogs.Command` objects."""
        from .dialogs import Command
        return [Command(a.label, a.run, a.hint, key_label(a.keys[0]) if a.keys else "", a.group, a.enabled,
                        a.icon, a.is_checked, a.radio)
                for a in self.actions.values() if a.palette]

    def standard(self, help_keys: Iterable[str] = ("?", "f1"), palette_keys: Iterable[str] = ("ctrl+p",)) -> "Keymap":
        """Add the key help and the command palette as actions (for ``app.keymap``)."""
        self.add("Keys and commands", lambda: show_keys(self._app()), *help_keys, id="app.keys", group="App",
                 hint="see and change key bindings")
        self.add("Command palette", lambda: _open_palette(self._app()), *palette_keys, id="app.palette",
                 group="App", hint="run any command by name", palette=False)
        return self

    _app_ref: Any = None

    def _app(self) -> Any:
        if self._app_ref is None:
            raise HearthValueError("this keymap isn't an app's keymap", hint="use app.keymap.standard()")
        return self._app_ref

    def __repr__(self) -> str:
        return f"Keymap({len(self.actions)} actions{', ' + str(self.path) if self.path else ''})"


# ======================================================================== the app side
def keymaps_for(app: Any) -> list[Keymap]:
    """The keymaps active now: the top scene's (if it has one), then the app's."""
    out = []
    scene = app.scene
    km = getattr(scene, "keymap", None) if scene is not None else None
    if isinstance(km, Keymap):
        out.append(km)
    if getattr(scene, "app_keys", True) and isinstance(getattr(app, "keymap", None), Keymap):
        out.append(app.keymap)
    return out


def _prefix(mark: str, icon: str) -> str:
    """What goes before a label in lists: the tick or dot, then the icon."""
    parts = [p for p in (mark, icon) if p]
    return " ".join(parts) + " " if parts else ""


def find_action(app: Any, id: str) -> Action | None:
    """Action ``id`` from the keymaps active now (the scene's first, then the app's), or None."""
    for km in keymaps_for(app) + [getattr(app, "keymap", None)]:
        if isinstance(km, Keymap) and id in km:
            return km[id]
    return None


def run_action(app: Any, id: str) -> bool:
    """Run action ``id`` (found as :func:`find_action` finds it) if it's there and enabled;
    returns whether it ran. Menus and toolbars call this."""
    a = find_action(app, id)
    return a.trigger() if a is not None else False


def all_commands(app: Any) -> list:
    """Everything the palette should list: the scene's and the app's actions, plus a scene's own
    ``commands`` (a list of Command, or a method returning one)."""
    from .dialogs import Command
    out: list = []
    scene = app.scene
    for km in keymaps_for(app):
        out += km.commands()
    extra = getattr(scene, "commands", None) if scene is not None else None
    if callable(extra):
        extra = extra()
    if isinstance(extra, (list, tuple)):
        titles = {c.title for c in out}
        out += [c for c in extra if isinstance(c, Command) and c.title not in titles]
    return out


def _open_palette(app: Any) -> None:
    from .dialogs import CommandPalette
    if isinstance(app.scene, CommandPalette):
        return
    from .dialogs import open_palette
    commands = all_commands(app)                    # gathered now, while the scene is on top
    open_palette(app, commands)


def show_keys(app: Any, keymaps: "Iterable[Keymap] | None" = None) -> "KeyHelp":
    """Open the key help over the current scene (``keymaps`` defaults to the active ones)."""
    if isinstance(app.scene, KeyHelp):
        return app.scene
    help_scene = KeyHelp(list(keymaps) if keymaps is not None else keymaps_for(app))
    app.push(help_scene)
    return help_scene


# ======================================================================== the help overlay
from .app import Scene  # noqa: E402  (app.py imports this module lazily)
from .buffer import Surface  # noqa: E402
from .layout import Rect  # noqa: E402
from .theme import current as _theme  # noqa: E402
from .widgets import TextInput, panel, scrollbar  # noqa: E402
from .width import display_width, truncate  # noqa: E402


class KeyHelp(Scene):
    """Every action and its keys, grouped; type to search.

    ↑↓ choose, enter gives the chosen action a new key (replacing its keys), ``ctrl+a`` adds
    another key, ``ctrl+d`` removes its keys, ``ctrl+r`` puts its usual keys back, esc closes.
    Changes are remembered when the keymap has a file.
    """
    opaque = False
    app_keys = False

    def __init__(self, keymaps: list[Keymap], width: int = 72):
        self.keymaps = keymaps
        self.width = width
        self.input = TextInput(placeholder="type to search", on_change=lambda _v: self._filter())
        self.input.focused = True
        self.index = 0
        self.offset = 0
        self.capturing: str | None = None          # "set" or "add" while waiting for a key
        self.message = ""
        self.rows: list[tuple[str, Keymap | None, Action | None]] = []
        self._filter()

    def _filter(self) -> None:
        q = self.input.value.strip().lower()
        rows: list[tuple[str, Keymap | None, Action | None]] = []
        for km in self.keymaps:
            groups: dict[str, list[Action]] = {}
            for a in km:
                text = f"{a.group} {a.label} {a.hint} {' '.join(a.keys)} {' '.join(key_label(k) for k in a.keys)}"
                if q and q not in text.lower():
                    continue
                groups.setdefault(a.group or km.name or "Keys", []).append(a)
            for g, acts in groups.items():
                rows.append((g, None, None))
                rows += [("", km, a) for a in acts]
        self.rows = rows
        self.index = 0
        self._step(1)

    def _step(self, d: int) -> None:
        n = len(self.rows)
        for _ in range(n):
            if 0 <= self.index < n and self.rows[self.index][2] is not None:
                return
            self.index = (self.index + d) % n

    @property
    def current(self) -> tuple[Keymap, Action] | None:
        """The chosen ``(keymap, action)``."""
        if 0 <= self.index < len(self.rows) and self.rows[self.index][2] is not None:
            _, km, a = self.rows[self.index]
            return km, a                                              # type: ignore[return-value]
        return None

    def _assign(self, key: Key) -> None:
        cur = self.current
        if cur is None:
            return
        km, a = cur
        k = str(key)
        taken = km.bind(a.id, k) if self.capturing == "set" else km.add_key(a.id, k)
        notes = [f"taken from {km.actions[aid].label}" for _, aid in taken if aid in km.actions]
        for other in self.keymaps[self.keymaps.index(km) + 1:]:     # keymaps listed later lose to this one here
            hidden = other.find(k)
            if hidden is not None:
                notes.append(f"{hidden.label} still has it elsewhere")
        self.message = f"{key_label(k)} → {a.label}" + (f" ({'; '.join(notes)})" if notes else "")
        self.capturing = None

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return True
        if self.capturing:
            if ev == "escape":
                self.capturing = None
                self.message = "unchanged"
            else:
                self._assign(ev)
            return True
        cur = self.current
        if ev == "escape" or (ev in ("?", "f1") and not self.input.value):
            self.app.pop(self)
        elif ev == "up":
            self.index -= 1
            self._step(-1)
        elif ev == "down":
            self.index = (self.index + 1) % max(1, len(self.rows))
            self._step(1)
        elif ev == "enter" and cur:
            self.capturing, self.message = "set", f"press the new key for {cur[1].label} (esc: keep it)"
        elif ev == "ctrl+a" and cur:
            self.capturing, self.message = "add", f"press another key for {cur[1].label} (esc: never mind)"
        elif ev == "ctrl+d" and cur:
            cur[0].unbind(cur[1].id)
            self.message = f"{cur[1].label} has no key now"
        elif ev == "ctrl+r" and cur:
            cur[0].reset(cur[1].id)
            self.message = f"{cur[1].label} has its usual keys again"
        else:
            self.input.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        th = _theme()
        s.recolor("dim")
        w = min(self.width, s.width - 2)
        h = min(s.height - 2, max(8, len(self.rows) + 6))
        r = Rect((s.width - w) // 2, max(0, (s.height - h) // 2), w, h)
        foot = "enter change · ctrl+a add · ctrl+d clear · ctrl+r reset · esc close"
        box = panel(s, r, "Keys", focus=True, footer=truncate(foot, max(0, w - 6)))
        box.text(0, 0, "› ", th.accent)
        self.input.draw(box.sub(2, 0, box.width - 2, 1))
        msg_y = box.height - 1
        lst = box.sub(0, 2, box.width, max(1, box.height - 3))
        if not self.rows:
            lst.text(1, 0, "nothing matches", th.muted)
        if self.index < self.offset:
            self.offset = max(0, self.index - 1)
        elif self.index >= self.offset + lst.height:
            self.offset = self.index - lst.height + 1
        keys_w = 22
        for row in range(lst.height):
            i = self.offset + row
            if i >= len(self.rows):
                break
            head, km, a = self.rows[i]
            if a is None:
                lst.text(1, row, truncate(head, lst.width - 2), th.title)
                continue
            sel = i == self.index
            base = th.highlight if sel else (th.text if a.enabled else th.muted)
            lst.text(0, row, " " * (lst.width - 1), base)
            keys = "  ".join(key_label(k) for k in a.keys) or "—"
            if sel and self.capturing:
                keys = "press a key…"
            lst.text(2, row, truncate(keys, keys_w - 1), base if sel else (th.accent if a.keys else th.muted))
            label = _prefix(a.mark, a.icon) + a.label + (" •" if a.changed else "")
            x = lst.text(2 + keys_w, row, truncate(label, max(0, lst.width - keys_w - 4)), base)
            if a.hint and x + 3 + display_width(a.hint) < lst.width - 1:
                lst.text(x + 2, row, truncate(a.hint, lst.width - x - 3), base if sel else th.muted)
        scrollbar(lst, lst.width - 1, 0, lst.height, self.offset, lst.height, len(self.rows))
        if self.message:
            box.text(0, msg_y, truncate(self.message, box.width), th.info)
