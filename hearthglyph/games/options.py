"""Options shared by every game: the colour theme, how fast things move, whether to keep
movement to a minimum, and how loud the sound is.

They're saved in hearthglyph's data folder and applied to every app the ``hearthglyph`` command
opens, and they can be changed from the title screen's Options.
"""
from __future__ import annotations

from pathlib import Path

from ..errors import HearthglyphException
from ..term import Key, Menu, MenuItem, Rect, Scene, Surface, key_hints, panel, current_theme as theme
from ..term.store import Settings, Store, data_dir
from ..term.motion import set_reduce_motion
from ..term.theme import THEMES, set_theme

#: Speed names and how fast scene time runs for each.
SPEEDS = {"slow": 0.6, "normal": 1.0, "fast": 1.5, "fastest": 2.5}
DEFAULTS = {"theme": "ember", "speed": "normal", "reduce_motion": "off", "volume": 80, "music_volume": 70,
            "captions": "off", "mono": "off"}
VOLUMES = list(range(0, 101, 10))
ON_OFF = ["off", "on"]


def settings(folder=None) -> Settings:
    """The saved shared options (``folder`` overrides where, e.g. in tests)."""
    store = Store("hearthglyph", kind="options", folder=folder if folder is not None else data_dir("hearthglyph"))
    return Settings(store, {**DEFAULTS, "chase_difficulty": "normal"})


def _load(folder=None) -> Settings | None:
    try:
        return settings(folder)
    except HearthglyphException:
        return None


_shared = None


def game_settings():
    """The games' shared :class:`~hearthglyph.engine.GameSettings` (made once)."""
    global _shared
    if _shared is None:
        from ..engine.settings import GameSettings
        _shared = GameSettings()
    return _shared


def sounds():
    """The games' sound player, at the saved volume."""
    return game_settings().sounds


def play(sound, **kw) -> bool:
    """Play a sound for a game (quietly does nothing where there's no sound)."""
    try:
        return game_settings().play(sound, **kw)
    except HearthglyphException:
        return False


SONGS = Path(__file__).resolve().parent / "songs"
#: Which song plays under each game (and the title screen), by the ``hearthglyph`` command's name.
SONG_FOR = {"title": "title", "banners": "march", "front": "front", "hold": "front", "climb": "climb",
            "crypt": "crypt", "delve": "crypt", "cards": "cards"}
_songs: dict = {}
_stopping = False


def song(name: str):
    """One of the games' songs (``title``, ``march``, ``front``, ``climb``, ``crypt``, ``cards``),
    read once; they're tracker files in ``hearthglyph/games/songs``."""
    if name not in _songs:
        from ..term.music import load_song
        _songs[name] = load_song(SONGS / f"{name}.json")
    return _songs[name]


def music():
    """The games' music, at the saved volume."""
    return game_settings().music


def play_music(app, name: str) -> bool:
    """Play a song under the games, round and round (its sound is made off the app's thread the
    first time). The same song already playing carries on. False where there's no sound."""
    global _stopping
    try:
        m, s = music(), song(name)
    except HearthglyphException:
        return False
    if not m.player.available or m.volume <= 0:
        return False
    if app is not None and getattr(app, "_music_timer", None) is None:
        app._music_timer = app.every(0.5, m.update)          # round again when it ends
    if not _stopping:
        import atexit
        atexit.register(stop_music)                          # never left playing after the game
        _stopping = True
    if m.song is not None and m.song.key() == s.key():
        return True
    if app is None:
        return m.play(s)
    app.run_in_thread(lambda: m.player.file(s, m.volume, None), on_done=lambda _path: m.play(s),
                      on_error=lambda _e: None)
    return True


def stop_music() -> None:
    """Stop the games' music."""
    m = game_settings().__dict__.get("_music") if _shared is not None else None
    if m is not None:
        m.stop()


def apply(app=None, opts: Settings | None = None, sound: bool = False) -> None:
    """Make the saved theme and reduced motion current, and set ``app``'s speed from the saved
    options; with ``sound``, menus make their little sounds (games, not tools). Unknown or
    damaged values fall back to the defaults."""
    from ..term.sound import set_ui_sounds
    set_ui_sounds(sounds if sound else None)
    opts = opts if opts is not None else _load()
    name = opts.get("theme", "ember") if opts is not None else "ember"
    set_theme(name if name in THEMES else "ember")
    if opts is not None and opts.get("reduce_motion", "off") == "on":
        set_reduce_motion(True)
    if app is not None:
        sp = opts.get("speed", "normal") if opts is not None else "normal"
        app.speed = SPEEDS.get(sp, 1.0)


def _wrap(text: str, width: int) -> list[str]:
    out, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    return out + ([line] if line else [])


def _cycle(values: list[str], current: str, step: int) -> str:
    i = values.index(current) if current in values else 0
    return values[(i + step) % len(values)]


class OptionsScene(Scene):
    """Change the theme, the speed and reduced motion; they apply straight away and are saved."""

    def __init__(self, opts: Settings | None = None):
        self.opts = opts if opts is not None else _load()
        self.menu = Menu(on_select=self._select)
        self._load()

    def _get(self, key: str) -> str:
        return self.opts.get(key, DEFAULTS[key]) if self.opts is not None else DEFAULTS[key]

    def _load(self) -> None:
        self.menu.set_items([
            MenuItem(f"Theme   ‹ {self._get('theme')} ›", "theme", hint="←→ change"),
            MenuItem(f"Speed   ‹ {self._get('speed')} ›", "speed", hint="←→ change"),
            MenuItem(f"Reduce motion ‹ {self._get('reduce_motion')} ›", "reduce_motion", hint="←→ change"),
            MenuItem(f"Volume  ‹ {self._get('volume')} ›", "volume", hint="←→ change"),
            MenuItem(f"Music   ‹ {self._get('music_volume')} ›", "music_volume", hint="←→ change"),
            MenuItem(f"Captions ‹ {self._get('captions')} ›", "captions", hint="←→ change"),
            MenuItem(f"Mono sound ‹ {self._get('mono')} ›", "mono", hint="←→ change"),
            MenuItem("Back", "back"),
        ], keep=True)

    def _change(self, key: str, step: int) -> None:
        if key in ("volume", "music_volume"):
            cur = self._get(key)
            cur = cur if isinstance(cur, int) and 0 <= cur <= 100 else DEFAULTS[key]
            value = max(0, min(100, cur + 10 * step))
        else:
            values = list(THEMES) if key == "theme" else ON_OFF if key in ("reduce_motion", "captions", "mono") \
                else list(SPEEDS)
            value = _cycle(values, self._get(key), step)
        if self.opts is not None:
            try:
                self.opts[key] = value
            except HearthglyphException:
                self.app.toast("The options couldn't be saved.", "warn", 2)
        if key == "theme":
            set_theme(value)
        elif key == "reduce_motion":
            set_reduce_motion(value == "on")
        elif key == "volume":
            game_settings().reload()
            play("coin")                       # hear how loud
            music()
        elif key == "music_volume":
            game_settings().reload()
            if music().volume > 0 and not music().playing:
                play_music(self.app, "title")
        elif key in ("captions", "mono"):
            game_settings().reload()
            game_settings().captions.attach(self.app)
            play("coin", pan=-0.8 if key == "mono" else None)    # hear (or read) the change
        else:
            self.app.speed = SPEEDS[value]
        self._load()

    def _select(self, item: MenuItem) -> None:
        if item.value == "back":
            self.app.pop(self)
        else:
            self._change(item.value, 1)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev in ("escape", "q"):
                self.app.pop(self)
                return True
            cur = self.menu.current
            if ev in ("left", "right", "h", "l", "a", "d") and cur and cur.value in (
                    "theme", "speed", "reduce_motion", "volume", "music_volume", "captions", "mono"):
                self._change(cur.value, -1 if ev in ("left", "h", "a") else 1)
                return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        r = Rect(0, 0, s.width, s.height).centered(min(60, s.width), min(20, s.height))
        inner = panel(s, r, "Options", focus=True)
        inner.text(0, 0, "For every game. Changes apply at once and are saved.", th.muted)
        self.menu.draw(inner.sub(0, 2, inner.width, 8))
        y = 11
        if y + 4 <= inner.height:
            inner.text(0, y, "Theme preview", th.title)
            inner.text(0, y + 1, "Text", th.text)
            x = inner.text(6, y + 1, "Muted", th.muted) + 2
            x = inner.text(x, y + 1, "Accent", th.accent) + 2
            x = inner.text(x, y + 1, " Selected ", th.highlight) + 2
            for style, word in ((th.good, "good"), (th.warn, "warn"), (th.bad, "bad")):
                if x + len(word) < inner.width:
                    x = inner.text(x, y + 1, word, style) + 1
            speed = self._get("speed")
            text = f"Speed ×{SPEEDS[speed]:g}: intros, slides, battles and the computer's moves."
            cur = self.menu.current
            if cur is not None and cur.value == "reduce_motion":
                text = ("Reduce motion: no screen shake or freezes, no flickering flashes, numbers that "
                        "don't fly, and fades instead of slides.")
            elif cur is not None and cur.value == "captions":
                text = "Captions: each sound written on screen as it plays, with an arrow for its side."
            elif cur is not None and cur.value == "mono":
                text = "Mono sound: every sound in the middle, for one ear or one speaker."
            for i, line in enumerate(_wrap(text, inner.width)[: max(0, inner.height - y - 3)]):
                inner.text(0, y + 3 + i, line, th.muted)
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("←→", "change"), ("esc", "back")], 1)
