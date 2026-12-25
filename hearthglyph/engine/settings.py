"""What every game shares: settings (volume, colour aids, shake, flashes, reduced motion), controls
players can rebind, a settings menu, and achievements and stats.

Settings are kept with hearthglyph's other options, so the title screen's Options and every
game's settings menu agree. Controls, stats and achievements are kept per game::

    from hearthglyph.engine.settings import GameSettings, Controls, SettingsScene, Stats, Achievements

    settings = GameSettings()
    controls = Controls("platformer", {"left": ["left", "a"], "right": ["right", "d"],
                                       "jump": ["up", "space", "w"], "attack": ["x", "j"]})

    def fixed_update(self, dt):
        act = controls.read(self.keys)                 # actions instead of keys; replays still work
        self.hero[Velocity].dx = 8 * act.axis("left", "right")
        if act.tapped("jump"): ...

    app.push(SettingsScene(settings, controls))        # from the pause menu

    stats = Stats("platformer")
    trophies = Achievements("platformer", stats, [
        Achievement("first-coin", "Shiny", "Pick up a coin", stat="coins", goal=1),
        Achievement("hoard", "Hoarder", "Pick up 500 coins", stat="coins", goal=500),
        Achievement("secret", "Down the well", "Find the well", hidden=True),
    ], app=app)                                        # toasts when one is earned
    stats.add("coins")                                 # and "Shiny" is unlocked
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..errors import HearthglyphException, HearthValueError, RegistryError
from ..term import Key, Menu, MenuItem, Rect, Scene, Surface, key_hints, panel
from ..term import current_theme as theme
from ..term.chroma import aid_palette, boost_contrast, daltonize
from ..term.held import KeyFrame, key_name
from ..term.keymap import key_label
from ..term.motion import set_reduce_motion
from ..term.store import Settings, Store, data_dir

COLOR_AIDS = ("off", "protanopia", "deuteranopia", "tritanopia", "high_contrast")
SHAKES = {"full": 1.0, "half": 0.5, "off": 0.0}
VOLUMES = ("volume", "effects_volume", "music_volume")
DEFAULTS = {"volume": 80, "effects_volume": 100, "music_volume": 70, "color_aid": "off", "shake": "full",
            "flashes": "on", "reduce_motion": "off", "captions": "off", "mono": "off"}
CHOICES = {"color_aid": COLOR_AIDS, "shake": tuple(SHAKES), "flashes": ("on", "off"), "reduce_motion": ("off", "on"),
           "captions": ("off", "on"), "mono": ("off", "on")}
LABELS = {"volume": "Volume", "effects_volume": "Effects", "music_volume": "Music", "captions": "Captions",
          "mono": "Mono sound", "color_aid": "Colour aid", "shake": "Screen shake", "flashes": "Flashes",
          "reduce_motion": "Reduce motion"}
NOTES = {
    "volume": "How loud everything is.",
    "effects_volume": "Sound effects, as a share of the volume.",
    "music_volume": "Music, as a share of the volume.",
    "captions": "Each sound written on screen as it plays, with an arrow for its side, and speech's words.",
    "mono": "Every sound in the middle, for one ear or one speaker.",
    "color_aid": "Colours changed so they're easier to tell apart: for red-blind (protanopia), "
                 "green-blind (deuteranopia) or blue-blind (tritanopia) sight, or stronger contrast.",
    "shake": "How much the screen shakes on hits and explosions.",
    "flashes": "Bright flashes of the whole screen. Turn off if flashing light is a problem for you.",
    "reduce_motion": "No shaking or freezes, fewer flashes, fades instead of slides.",
}


def _show(key: str) -> str:
    """A key as a controls list shows it: letters as capitals (``A``), the rest as key help does."""
    return key.upper() if len(key) == 1 and key.isalpha() else key_label(key)


def _store(folder: Any = None, kind: str = "options") -> Store:
    return Store("hearthglyph", kind=kind, folder=folder if folder is not None else data_dir("hearthglyph"))


# --------------------------------------------------------------------------------- settings
class GameSettings:
    """Settings every game shares, saved with hearthglyph's options.

    Each change is written at once, read fresh first, so the title screen's Options (which
    share the file) never lose a change made here, or the other way round.

    :param folder: where to keep them (tests); hearthglyph's data folder by default
    """

    def __init__(self, folder: Any = None):
        self.folder = folder
        self.problems: list[str] = []
        self._cache: dict[tuple, Any] = {}
        self._values = self._fresh().as_dict()

    def _fresh(self) -> Settings:
        s = Settings(_store(self.folder), DEFAULTS)
        self.problems = list(s.problems)
        return s

    def __getitem__(self, key: str) -> Any:
        if key not in DEFAULTS:
            raise RegistryError(f"no game setting called {key!r}", hint=f"one of {', '.join(DEFAULTS)}")
        value = self._values.get(key, DEFAULTS[key])
        return value if self._valid(key, value) else DEFAULTS[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self[key] if key in DEFAULTS else default

    @staticmethod
    def _valid(key: str, value: Any) -> bool:
        if key in VOLUMES:
            return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 100
        return value in CHOICES[key]

    def set(self, key: str, value: Any) -> None:
        """Change a setting, save it, and apply it."""
        if key not in DEFAULTS:
            raise RegistryError(f"no game setting called {key!r}", hint=f"one of {', '.join(DEFAULTS)}")
        if not self._valid(key, value):
            allowed = "a whole number from 0 to 100" if key in VOLUMES else ", ".join(CHOICES[key])
            raise HearthValueError(f"{key} must be {allowed}, got {value!r}", value=value)
        s = self._fresh()
        s[key] = value
        self._values = s.as_dict()
        self._cache.clear()
        self.apply()

    def __setitem__(self, key: str, value: Any) -> None:
        self.set(key, value)

    def step(self, key: str, by: int) -> Any:
        """Move a setting on: volumes by ``by`` × 10, choices round by ``by``. Returns the new value."""
        if key in VOLUMES:
            value = max(0, min(100, self[key] + 10 * by))
        else:
            options = CHOICES[key]
            value = options[(options.index(self[key]) + by) % len(options)]
        self.set(key, value)
        return value

    def reset(self) -> None:
        """Every game setting back to its default (the title screen's options stay)."""
        s = self._fresh()
        s.autosave = False
        for k in DEFAULTS:
            s.reset(k)                     # not stored, so new defaults reach players later
        s.save()
        self._values = s.as_dict()
        self._cache.clear()
        self.apply()

    def reload(self) -> None:
        """Read the saved settings again (changed elsewhere)."""
        self._values = self._fresh().as_dict()
        self._cache.clear()

    def apply(self) -> None:
        """Make reduced motion take effect (it's shared with the whole toolkit)."""
        set_reduce_motion(self["reduce_motion"] == "on")

    # ------------------------------------------------------------- reading them
    def volume(self, kind: str = "effects") -> float:
        """How loud, 0 to 1: the volume times the ``"effects"`` or ``"music"`` share (or the
        volume alone with ``"master"``)."""
        master = self["volume"] / 100
        if kind == "master":
            return master
        if kind not in ("effects", "music"):
            raise HearthValueError(f"kind is 'master', 'effects' or 'music', got {kind!r}", value=kind)
        return master * self[f"{kind}_volume"] / 100

    @property
    def sounds(self):
        """A :class:`~hearthglyph.term.sound.Player` at the effects volume (kept, and its volume
        following the setting): ``settings.sounds.play("coin")``."""
        from ..term.sound import Player
        player = self.__dict__.get("_player")
        if player is None:
            player = self.__dict__["_player"] = Player()
        player.volume = self.volume("effects")
        player.mono = self["mono"] == "on"
        player.captions = self.captions if self["captions"] == "on" else None
        return player

    @property
    def captions(self):
        """The :class:`~hearthglyph.term.soundview.Captions` the sounds are written in when the
        Captions setting is on (kept): ``settings.captions.attach(app)`` draws them over every
        scene."""
        from ..term.soundview import Captions
        captions = self.__dict__.get("_captions")
        if captions is None:
            captions = self.__dict__["_captions"] = Captions()
        return captions

    @sounds.setter
    def sounds(self, player) -> None:
        """Use another player (one that only listens, in tests)."""
        self.__dict__["_player"] = player

    @property
    def music(self):
        """A :class:`~hearthglyph.term.music.Music` at the music volume (kept, with a player of
        its own, its volume following the setting, and following the ``"music"`` bus of
        :attr:`sounds`, so a duck there turns it down): ``settings.music.play(song)``."""
        from ..term.music import Music
        music = self.__dict__.get("_music")
        if music is None:
            music = self.__dict__["_music"] = Music(follows=self.sounds)
        music.set_volume(self.volume("music"))
        return music

    @music.setter
    def music(self, music) -> None:
        """Use another :class:`~hearthglyph.term.music.Music` (one that only listens, in tests)."""
        self.__dict__["_music"] = music

    def play(self, sound: Any, **kw: Any) -> bool:
        """Play a sound at the effects volume (``settings.play("jump")``); False if silent."""
        return self.sounds.play(sound, **kw)

    @property
    def shake_scale(self) -> float:
        """How much of a shake to show: 1, 0.5 or 0 (and 0 with reduced motion)."""
        return 0.0 if self["reduce_motion"] == "on" else SHAKES[self["shake"]]

    @property
    def flashes(self) -> bool:
        """Whether full-screen flashes may be shown (off with reduced motion too)."""
        return self["flashes"] == "on" and self["reduce_motion"] == "off"

    @property
    def color_aid(self) -> str:
        return self["color_aid"]

    def color(self, c: str) -> str:
        """A colour on its own as the colour aid shows it (unchanged when it's off). Colours that
        must be told apart are better aided together, with :meth:`palette`."""
        aid = self["color_aid"]
        if aid == "off" or not isinstance(c, str) or not c.startswith("#"):
            return c
        found = self._cache.get((aid, c))
        if found is None:
            found = boost_contrast(c) if aid == "high_contrast" else daltonize(c, aid)
            self._cache[(aid, c)] = found
        return found

    def palette(self, palette: Mapping[Any, str]) -> dict[Any, str]:
        """A palette as the colour aid shows it: the colours that sight would confuse are moved
        apart, without making new pairs confusable (see :func:`~hearthglyph.term.chroma.aid_palette`),
        and the rest are left alone. With high contrast, every colour is strengthened."""
        aid = self["color_aid"]
        if aid == "off" or not palette:
            return dict(palette)
        if aid == "high_contrast":
            return {k: self.color(v) for k, v in palette.items()}
        key = ("palette", aid, tuple(palette.items()))
        found = self._cache.get(key)
        if found is None:
            found = self._cache[key] = aid_palette(dict(palette), aid)
        return dict(found)

    def style(self, style: str | None) -> str | None:
        """A style string (``"bold #c84030 on #101418"``) with its colours aided."""
        if not style:
            return style
        return " ".join(self.color(w) if w.startswith("#") else w for w in style.split())

    def look(self, look: Any) -> Any:
        """A :class:`~hearthglyph.engine.animation.Look` layer with its palette aided."""
        return self.looks([look])[0]

    def looks(self, looks: Sequence[Any]) -> list[Any]:
        """Layers with their palettes aided together, so a sword and a tunic don't end up looking
        alike either."""
        from .animation import Look
        joined = {(i, ch): col for i, l in enumerate(looks) for ch, col in l.palette.items()}
        aided = self.palette(joined)
        return [Look(l.sheet, {ch: aided[(i, ch)] for ch in l.palette}, name=l.name, dx=l.dx, dy=l.dy,
                     visible=l.visible) for i, l in enumerate(looks)]

    def apply_to(self, *, camera: Any = None, animation: Any = None) -> None:
        """Bring a camera's shake and an animation's layers in line with the settings. (Keep the
        original layers yourself if the colour aid may be turned off again.)"""
        if camera is not None:
            camera.shake_scale = self.shake_scale
        if animation is not None:
            animation.layers = self.looks(animation.layers)
            animation.changed()

    def __repr__(self) -> str:
        return f"GameSettings({ {k: self[k] for k in DEFAULTS} })"


# --------------------------------------------------------------------------------- controls
class ActionFrame:
    """A step's keys read as actions: ``down("jump")``, ``tapped``, ``let_go``, ``axis``, ``held_for``."""

    def __init__(self, controls: "Controls", frame: KeyFrame):
        self.controls, self.frame = controls, frame

    def _keys(self, action: str) -> tuple[str, ...]:
        return self.controls.keys(action)

    def down(self, *actions: str) -> bool:
        return any(k in self.frame.held for a in actions for k in self._keys(a))

    def tapped(self, *actions: str) -> bool:
        return any(k in self.frame.pressed for a in actions for k in self._keys(a))

    def let_go(self, *actions: str) -> bool:
        """True if one of the action's keys went up and none of its keys is still down."""
        return any(any(k in self.frame.released for k in self._keys(a)) and not self.down(a) for a in actions)

    def held_for(self, action: str) -> float:
        return max((self.frame.held_for(k) for k in self._keys(action)), default=0.0)

    def axis(self, negative: str, positive: str) -> int:
        """-1, 0 or 1 from two actions; with both held, the one pressed last wins."""
        pos, neg = self.down(positive), self.down(negative)
        if pos and neg:
            tp, tn = self.held_for(positive), self.held_for(negative)
            return 0 if tp == tn else (1 if tp < tn else -1)
        return int(pos) - int(neg)

    def __contains__(self, action: str) -> bool:
        return self.down(action)


class Controls:
    """A game's actions and the keys for each, which players can change.

    :param game: the game's name (bindings are kept per game)
    :param actions: action → its default keys, in the order the menu lists them
    :param labels: how actions are shown (``{"jump": "Jump"}``; default: the name, capitalised)
    :param folder: where to keep bindings (tests); ``save=False`` keeps them in memory only
    :param layouts: whole sets of keys to choose from, by name, such as arrows or WASD: each like
        ``actions``, which is the first of them
    :param reserved: keys the game needs for itself, which can't be chosen
    """

    def __init__(self, game: str, actions: Mapping[str, Sequence[str]], *, labels: Mapping[str, str] | None = None,
                 folder: Any = None, save: bool = True, layouts: Mapping[str, Mapping[str, Sequence[str]]] | None = None,
                 reserved: Sequence[str] = ()):
        self.reserved = tuple(key_name(k) for k in reserved)
        if not actions:
            raise HearthValueError("controls need at least one action")
        self.game = str(game)
        self.defaults = {a: tuple(dict.fromkeys(key_name(k) for k in keys)) for a, keys in actions.items()}
        self.labels = {a: (labels or {}).get(a, a.replace("_", " ").capitalize()) for a in actions}
        self.layouts = {n: {a: tuple(key_name(k) for k in keys.get(a, ())) for a in self.defaults} for n, keys in (layouts or {}).items()}
        self._bound = dict(self.defaults)
        self._store = _store(folder) if save else None
        self.problems: list[str] = []
        if self._store is not None:
            self._load()

    @property
    def _name(self) -> str:
        return f"controls-{self.game}"

    def _load(self) -> None:
        try:
            saved = self._store.load(self._name, default={})
        except HearthglyphException as e:
            self.problems.append(str(e))
            return
        if not isinstance(saved, dict):
            self.problems.append("the saved controls weren't understood")
            return
        for action, keys in saved.items():
            if action in self.defaults and isinstance(keys, list) and all(isinstance(k, str) for k in keys):
                self._bound[action] = tuple(keys)

    def _save(self) -> None:
        if self._store is None:
            return
        changed = {a: list(k) for a, k in self._bound.items() if k != self.defaults[a]}
        self._store.save(self._name, changed)

    @property
    def actions(self) -> list[str]:
        return list(self.defaults)

    def keys(self, action: str) -> tuple[str, ...]:
        try:
            return self._bound[action]
        except KeyError:
            raise RegistryError(f"no action called {action!r}", hint=f"actions: {', '.join(self.defaults)}") from None

    def label(self, action: str) -> str:
        """``"Jump: ↑ / Space / W"``."""
        keys = " / ".join(_show(k) for k in self.keys(action)) or "none"
        return f"{self.labels[action]}: {keys}"

    def action_for(self, key: str) -> str | None:
        """The action a key does, if any."""
        name = key_name(key)
        return next((a for a, ks in self._bound.items() if name in ks), None)

    def bind(self, action: str, *keys: str) -> list[tuple[str, str]]:
        """Set an action's keys. A key another action had is taken from it. Returns
        ``[(key, action it was taken from)]``; saved straight away."""
        self.keys(action)
        names = tuple(dict.fromkeys(key_name(k) for k in keys))
        for k in names:
            if k in self.reserved:
                raise HearthValueError(f"{k} is kept for the game itself: choose another key")
        taken = []
        for other, ks in list(self._bound.items()):
            if other != action and any(k in ks for k in names):
                taken += [(k, other) for k in ks if k in names]
                self._bound[other] = tuple(k for k in ks if k not in names)
        self._bound[action] = names
        self._save()
        return taken

    def add_key(self, action: str, key: str) -> list[tuple[str, str]]:
        """Add a key to an action's keys (taking it from another if needed)."""
        return self.bind(action, *self.keys(action), key)

    @property
    def layout(self) -> str:
        """Which of :attr:`layouts` the keys are now, or ``"my own"``."""
        return next((n for n, keys in self.layouts.items() if keys == self._bound), "my own")

    def use(self, layout: str) -> None:
        """Change every key to one of :attr:`layouts`; saved straight away."""
        if layout not in self.layouts:
            raise RegistryError(f"no layout called {layout!r}", hint=f"layouts: {', '.join(self.layouts)}")
        self._bound = dict(self.layouts[layout])
        self._save()

    def reset(self, action: str | None = None) -> None:
        """Back to the default keys (one action, or all)."""
        if action is None:
            self._bound = dict(self.defaults)
        else:
            self.keys(action)
            self._bound[action] = self.defaults[action]
        self._save()

    def read(self, frame: KeyFrame) -> ActionFrame:
        """A step's keys (``self.keys`` in a game scene) read as actions."""
        return ActionFrame(self, frame)

    def __repr__(self) -> str:
        return f"Controls({self.game!r}, {len(self.defaults)} actions)"


class GameOptions:
    """A game's own settings, such as how fast you turn: kept between plays, and shown in the
    :class:`SettingsScene` with the rest::

        options = GameOptions("maze", {"speed": ("Speed", ("slow", "fast"), "slow", "How fast you walk.")})
        options["speed"]                # "slow"

    :param spec: name → its label, what it can be, what it is at first, and a note about it
    :param folder: where to keep them (tests); ``save=False`` keeps them in memory only
    """

    def __init__(self, game: str, spec: Mapping[str, tuple[str, Sequence[Any], Any, str]], *, folder: Any = None, save: bool = True):
        for key, (_, values, first, _) in spec.items():
            if first not in values:
                raise HearthValueError(f"{key} starts as {first!r}, which isn't one of its values")
        self.game, self.spec = str(game), dict(spec)
        self._values = {k: s[2] for k, s in spec.items()}
        self._store = _store(folder) if save else None
        if self._store is not None:
            try:
                saved = self._store.load(self._name, default={})
            except HearthglyphException:
                saved = {}
            for k, v in saved.items() if isinstance(saved, dict) else ():
                if k in self.spec and v in self.spec[k][1]:
                    self._values[k] = v

    @property
    def _name(self) -> str:
        return f"options-{self.game}"

    def __getitem__(self, key: str) -> Any:
        try:
            return self._values[key]
        except KeyError:
            raise RegistryError(f"no option called {key!r}", hint=f"options: {', '.join(self.spec)}") from None

    def set(self, key: str, value: Any) -> None:
        """Change one; saved straight away."""
        if key not in self.spec or value not in self.spec[key][1]:
            raise HearthValueError(f"{key} can't be {value!r}", hint=", ".join(map(str, self.spec[key][1])) if key in self.spec else None)
        self._values[key] = value
        if self._store is not None:
            self._store.save(self._name, {k: v for k, v in self._values.items() if v != self.spec[k][2]})

    def step(self, key: str, by: int = 1) -> Any:
        """Change one to its next value (words go round, numbers stop at the ends); returns it."""
        values = list(self.spec[key][1])
        i = values.index(self[key]) + by
        self.set(key, values[max(0, min(len(values) - 1, i)) if isinstance(values[0], (int, float)) else i % len(values)])
        return self[key]

    def reset(self) -> None:
        """Everything as it was at first."""
        self._values = {k: s[2] for k, s in self.spec.items()}
        if self._store is not None:
            self._store.save(self._name, {})


# ----------------------------------------------------------------------------- the menu
class SettingsScene(Scene):
    """The settings menu: volume, colour aid, shake, flashes, reduced motion, and the game's
    controls (choose one, then press its new key), with a reset. Changes apply at once and are
    saved. Open it from a pause menu: ``app.push(SettingsScene(settings, controls))``."""

    app_keys = False

    def __init__(self, settings: GameSettings | None = None, controls: Controls | None = None,
                 title: str = "Settings", options: GameOptions | None = None):
        self.options = options
        self.settings = settings if settings is not None else GameSettings()
        self.controls = controls
        self.title = title
        self.binding: str | None = None           # an action waiting for its new key
        self._adding: str | None = None           # an action waiting for one more key
        self.message = ""
        self.menu = Menu(on_select=self._select)
        self._items()

    def _items(self) -> None:
        s = self.settings
        items = []
        if self.options is not None:
            for key, (label, _, _, _) in self.options.spec.items():
                items.append(MenuItem(f"{label:<14}‹ {str(self.options[key]).replace('_', ' ')} ›", ("option", key), hint="←→ change"))
        if self.controls is not None and self.controls.layouts:
            items.append(MenuItem(f"{'Keys':<14}‹ {self.controls.layout} ›", ("layout", None), hint="←→ change"))
        for key in DEFAULTS:
            value = s[key]
            if key in VOLUMES:
                bar = "█" * (value // 10) + "░" * (10 - value // 10)
                shown = f"{bar} {value:3d}"
            else:
                shown = str(value).replace("_", " ")
            items.append(MenuItem(f"{LABELS[key]:<14}‹ {shown} ›", ("setting", key), hint="←→ change"))
        if self.controls is not None:
            for action in self.controls.actions:
                items.append(MenuItem(self.controls.label(action), ("action", action), hint="enter: new key"))
        items.append(MenuItem("Reset to defaults", ("reset", None)))
        items.append(MenuItem("Back", ("back", None)))
        self.menu.set_items(items, keep=True)

    def _select(self, item: MenuItem) -> None:
        kind, key = item.value
        if kind in ("setting", "option", "layout"):
            self._change(key, 1, kind)
        elif kind == "action":
            self.binding = key
            self.message = f"Press the new key for {self.controls.labels[key]} (Esc: keep it, Backspace: add a key)"
        elif kind == "reset":
            self.settings.reset()
            if self.controls is not None:
                self.controls.reset()
            if self.options is not None:
                self.options.reset()
            self.message = "Everything is back to how it started."
            self._items()
        else:
            self.app.pop(self)

    def _change(self, key: str, by: int, kind: str = "setting") -> None:
        try:
            if kind == "option":
                self.options.step(key, by)
            elif kind == "layout":
                names = list(self.controls.layouts)
                now = self.controls.layout
                self.controls.use(names[(names.index(now) + by) % len(names) if now in names else 0])
            else:
                self.settings.step(key, by)
        except HearthglyphException:
            self.app.toast("The settings couldn't be saved.", "warn", 2)
        self._items()

    def _bind(self, ev: Key) -> None:
        action, self.binding = self.binding, None
        if ev == "escape":
            self.message = "Unchanged."
            return
        try:
            taken = self.controls.bind(action, str(ev))
        except HearthValueError:
            self.message = f"{_show(key_name(str(ev)))} is kept for the game itself."
            return
        except HearthglyphException:
            self.app.toast("The controls couldn't be saved.", "warn", 2)
            return
        self.message = f"{self.controls.labels[action]}: {_show(key_name(str(ev)))}" + "".join(
            f" (taken from {self.controls.labels[o]})" for _, o in taken)
        self._items()

    def handle(self, ev: Any) -> bool:
        if not isinstance(ev, Key):
            return self.menu.handle(ev)
        if self.binding is not None:
            if ev == "backspace":
                self.message = f"Press a key to add to {self.controls.labels[self.binding]}"
                self._adding = self.binding
                self.binding = None
                return True
            self._bind(ev)
            return True
        adding = self._adding
        if adding is not None:
            self._adding = None
            if key_name(str(ev)) in self.controls.reserved:
                self.message = f"{_show(key_name(str(ev)))} is kept for the game itself."
            elif ev != "escape":
                taken = self.controls.add_key(adding, str(ev))
                self.message = f"Added {_show(key_name(str(ev)))} to {self.controls.labels[adding]}" + "".join(
                    f" (taken from {self.controls.labels[o]})" for _, o in taken)
                self._items()
            return True
        if ev in ("escape", "q"):
            self.app.pop(self)
            return True
        cur = self.menu.current
        if cur is not None and cur.value[0] in ("setting", "option", "layout") and ev in ("left", "right", "h", "l", "a", "d"):
            self._change(cur.value[1], -1 if ev in ("left", "h", "a") else 1, cur.value[0])
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        n = len(self.menu.items)
        r = Rect(0, 0, s.width, s.height).centered(min(66, s.width), min(n + 9, s.height))
        inner = panel(s, r, self.title, focus=True)
        inner.text(0, 0, "Changes apply at once and are saved.", th.muted)
        self.menu.draw(inner.sub(0, 2, inner.width, max(1, inner.height - 6)))
        cur = self.menu.current
        note = self.message
        if not note and cur is not None and cur.value[0] == "setting":
            note = NOTES[cur.value[1]]
        if not note and cur is not None and cur.value[0] == "option":
            note = self.options.spec[cur.value[1]][3]
        if not note and cur is not None and cur.value[0] == "layout":
            note = "A whole set of keys at once. Change any one of them below."
        if not note and cur is not None and cur.value[0] == "action":
            note = "Enter, then the new key. Keys another action had are moved here."
        if note:
            from ..term.width import wrap
            rows = wrap(note, inner.width)[:3]
            for i, row in enumerate(rows):
                inner.text(0, inner.height - len(rows) + i, row, th.warn if self.binding else th.muted)
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("←→", "change"), ("enter", "select"), ("esc", "back")], 1)


# ------------------------------------------------------------------- stats and achievements
class Stats:
    """A game's counters and records, kept between plays: ``add("coins")``, ``best("lap",
    41.2, lower=True)``, ``most("combo", 12)``. Saved as they change (at most every
    ``save_every`` seconds; :meth:`save` writes now)."""

    def __init__(self, game: str, *, folder: Any = None, save: bool = True, save_every: float = 2.0):
        self.game = str(game)
        self._store = _store(folder, kind="progress") if save else None
        self.values: dict[str, float] = {}
        self.listeners: list[Callable[[str, float], Any]] = []
        self.save_every = save_every
        self._dirty = False
        self._saved_at = 0.0
        self.problems: list[str] = []
        if self._store is not None:
            try:
                data = self._store.load(f"stats-{self.game}", default={})
                if isinstance(data, dict):
                    self.values = {k: v for k, v in data.items()
                                   if isinstance(v, (int, float)) and not isinstance(v, bool)}
            except HearthglyphException as e:
                self.problems.append(str(e))

    def __getitem__(self, name: str) -> float:
        return self.values.get(name, 0)

    def get(self, name: str, default: float | None = None) -> float | None:
        return self.values.get(name, default)

    def _set(self, name: str, value: float) -> None:
        self.values[name] = value
        self._dirty = True
        for fn in list(self.listeners):
            fn(name, value)
        if self._store is not None and time.monotonic() - self._saved_at >= self.save_every:
            self.save()

    def add(self, name: str, amount: float = 1) -> float:
        """Count up (``add("jumps")``). Returns the new total."""
        self._set(name, self.values.get(name, 0) + amount)
        return self.values[name]

    def set(self, name: str, value: float) -> None:
        self._set(name, value)

    def best(self, name: str, value: float, lower: bool = False) -> bool:
        """Keep ``value`` if it beats the record (higher, or ``lower`` for times). True if it did."""
        old = self.values.get(name)
        if old is None or (value < old if lower else value > old):
            self._set(name, value)
            return True
        return False

    def most(self, name: str, value: float) -> bool:
        return self.best(name, value)

    def save(self) -> None:
        if self._store is not None and self._dirty:
            self._store.save(f"stats-{self.game}", self.values)
            self._dirty = False
            self._saved_at = time.monotonic()

    def reset(self) -> None:
        self.values.clear()
        self._dirty = True
        self.save()

    def __repr__(self) -> str:
        return f"Stats({self.game!r}, {len(self.values)} kept)"


@dataclass
class Achievement:
    """Something to earn.

    :param stat: earned when this stat reaches ``goal`` (shown as progress), or without, by
        :meth:`Achievements.unlock` from the game's own code
    :param hidden: its name and description stay secret until it's earned
    """
    id: str
    name: str
    description: str = ""
    stat: str | None = None
    goal: float = 1
    hidden: bool = False
    icon: str = "★"


class Achievements:
    """A game's achievements: unlocked when a stat reaches its goal or by :meth:`unlock`, kept
    between plays, announced with a toast (and ``on_unlock``)."""

    def __init__(self, game: str, stats: Stats | None, achievements: Iterable[Achievement], *, app: Any = None,
                 on_unlock: Callable[[Achievement], Any] | None = None, folder: Any = None, save: bool = True):
        self.game = str(game)
        self.stats = stats
        self.list = list(achievements)
        ids = [a.id for a in self.list]
        if len(set(ids)) != len(ids):
            raise HearthValueError("two achievements have the same id")
        self._by_id = {a.id: a for a in self.list}
        self.app = app
        self.on_unlock = on_unlock
        self._store = _store(folder, kind="progress") if save else None
        self.unlocked: dict[str, float] = {}           # id -> when (seconds since the epoch)
        self.problems: list[str] = []
        if self._store is not None:
            try:
                data = self._store.load(f"achievements-{self.game}", default={})
                if isinstance(data, dict):
                    self.unlocked = {k: float(v) for k, v in data.items() if k in self._by_id}
            except (HearthglyphException, TypeError, ValueError) as e:
                self.problems.append(str(e))
        if stats is not None:
            stats.listeners.append(self._stat_changed)
            for a in self.list:
                if a.stat is not None and stats[a.stat] >= a.goal:
                    self.unlock(a.id, quiet=True)

    def _stat_changed(self, name: str, value: float) -> None:
        for a in self.list:
            if a.stat == name and value >= a.goal and a.id not in self.unlocked:
                self.unlock(a.id)

    def __getitem__(self, id: str) -> Achievement:
        try:
            return self._by_id[id]
        except KeyError:
            raise RegistryError(f"no achievement called {id!r}", hint=f"ids: {', '.join(self._by_id)}") from None

    def has(self, id: str) -> bool:
        self[id]
        return id in self.unlocked

    def unlock(self, id: str, quiet: bool = False) -> bool:
        """Earn an achievement. True if it's new. ``quiet`` skips the toast and ``on_unlock``."""
        a = self[id]
        if id in self.unlocked:
            return False
        self.unlocked[id] = time.time()
        if self._store is not None:
            self._store.save(f"achievements-{self.game}", self.unlocked)
        if not quiet:
            if self.app is not None:
                self.app.toast(f"{a.icon} {a.name}" + (f": {a.description}" if a.description else ""), "success", 4)
            if self.on_unlock is not None:
                self.on_unlock(a)
        return True

    def progress(self, id: str) -> float:
        """0 to 1: done, or how far its stat has got."""
        a = self[id]
        if id in self.unlocked:
            return 1.0
        if a.stat is None or self.stats is None:
            return 0.0
        return max(0.0, min(1.0, self.stats[a.stat] / a.goal)) if a.goal else 0.0

    @property
    def count(self) -> tuple[int, int]:
        """``(earned, total)``."""
        return len(self.unlocked), len(self.list)

    def reset(self) -> None:
        self.unlocked.clear()
        if self._store is not None:
            self._store.save(f"achievements-{self.game}", {})

    def __repr__(self) -> str:
        done, total = self.count
        return f"Achievements({self.game!r}, {done}/{total})"


class AchievementsScene(Scene):
    """The list of a game's achievements: earned ones with when, the rest with their progress,
    hidden ones as ``???`` until earned."""

    def __init__(self, achievements: Achievements, title: str = "Achievements"):
        self.ach = achievements
        self.title = title
        self.top = 0

    def handle(self, ev: Any) -> bool:
        if isinstance(ev, Key):
            if ev in ("escape", "q", "enter"):
                self.app.pop(self)
                return True
            if ev in ("down", "j"):
                self.top = min(self.top + 1, max(0, len(self.ach.list) - 1))
                return True
            if ev in ("up", "k"):
                self.top = max(0, self.top - 1)
                return True
        return False

    def draw(self, s: Surface) -> None:
        th = theme()
        done, total = self.ach.count
        r = Rect(0, 0, s.width, s.height).centered(min(70, s.width), min(total * 2 + 4, s.height))
        inner = panel(s, r, f"{self.title} · {done}/{total}", focus=True)
        y = 0
        for a in self.ach.list[self.top:]:
            if y + 1 >= inner.height:
                break
            got = a.id in self.ach.unlocked
            secret = a.hidden and not got
            name = "???" if secret else a.name
            desc = "Keep playing to find this one." if secret else a.description
            inner.text(0, y, f"{a.icon if got else '☆'} {name}", th.good if got else th.text)
            if got:
                when = time.strftime("%Y-%m-%d", time.localtime(self.ach.unlocked[a.id]))
                inner.text(max(0, inner.width - len(when)), y, when, th.muted)
            elif a.stat is not None and not secret:
                p = self.ach.progress(a.id)
                bar = "█" * round(p * 10) + "░" * (10 - round(p * 10))
                label = f"{bar} {int(self.ach.stats[a.stat]) if self.ach.stats else 0}/{a.goal:g}"
                inner.text(max(0, inner.width - len(label)), y, label, th.accent)
            inner.text(2, y + 1, desc[: max(0, inner.width - 2)], th.muted)
            y += 2
        key_hints(s, s.height - 1, [("↑↓", "scroll"), ("esc", "back")], 1)
