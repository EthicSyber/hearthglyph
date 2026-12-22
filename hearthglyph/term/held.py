"""Held keys: which keys are down right now, for how long, and which went down or up.

Terminals were made for typing, not for games: most send a key when it is pressed and again as it
repeats, and never say when it is let go. :class:`HeldKeys` works with what the terminal gives:

* **Real releases.** Terminals that speak the kitty keyboard protocol (kitty, Ghostty, WezTerm,
  Alacritty, iTerm2, foot and others) send a :class:`~.keys.KeyRelease` when a key is let go, and Windows
  has key-up records; hearthglyph asks for them when a scene sets ``key_releases = True``. Then
  held keys are exact, and several at once (up and right for a diagonal) just work.
* **Timing out.** Elsewhere (Apple Terminal, the Linux console, most others) a key counts as held
  from its press until its repeats stop: ``hold`` seconds (0.5) after a press with no repeat
  yet, which is longer than the usual delay before keys start repeating, or ``gap`` seconds
  (0.15) after the last repeat. A tap therefore looks like a half-second hold.

  Only the last key pressed repeats, so pressing jump while running silences the run key though
  it's still held. A key that was repeating when another key interrupted it is therefore
  *latched*: it stays held while other keys keep coming, and for ``latch`` seconds (0.75) after
  the last of them, or until it's pressed again. Running and jumping works; the cost is that
  letting go of the run key during the jump isn't noticed until the latch runs out. A scene where
  that would carry you on too long (walking in first person while you turn) sets ``key_latch``
  to the most seconds a key may stay latched (``latch_max`` here): past that, it's let go even
  while other keys keep coming. Games that need exact control are best played in a terminal with
  releases; the rest work everywhere.

The first real release switches timing out off for good. Each app has one, as ``app.held``::

    if app.held.is_held("right"):
        hero.x += speed * dt
    dx = app.held.axis("left", "right")            # -1, 0 or 1 (the last pressed wins)
    if app.held.held_for("space") > 0.5: charge()

and a :class:`~hearthglyph.engine.loop.GameScene` gets a :class:`KeyFrame` every step, with what
went down and up since the step before, so a quick tap between two steps is never lost.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from ..errors import HearthValueError
from .keys import ALT, CTRL, SHIFT, Focus, Key, KeyboardMode, KeyRelease

#: One name for either of a pair: ``"shift"`` is held while either Shift key is.
ALIASES = {"left_shift": "shift", "right_shift": "shift", "left_ctrl": "ctrl", "right_ctrl": "ctrl",
           "left_alt": "alt", "right_alt": "alt", "left_super": "super", "right_super": "super",
           "left_meta": "meta", "right_meta": "meta", "left_hyper": "hyper", "right_hyper": "hyper"}
_MOD_NAMES = ((SHIFT, "shift"), (CTRL, "ctrl"), (ALT, "alt"))


def key_name(event: "Key | KeyRelease | str") -> str:
    """The name a key is held under: the key itself, without Shift (``"a"`` for A, ``"1"`` for !
    when the terminal says so), and without modifiers (``"left"`` for ctrl+left)."""
    if isinstance(event, str):
        event = Key.parse(event)
    if isinstance(event, Key) and event.base:
        name = event.base
    else:
        name = event.name
    if len(name) == 1 and name.isalpha():
        name = name.lower()
    return name


@dataclass(frozen=True)
class KeyFrame:
    """The keys at one moment (one step of a game): ``held``, and what was ``pressed`` and
    ``released`` since the frame before. A key tapped between two frames is in both
    ``pressed`` and ``released`` but not ``held``. Names include ``"shift"``-style aliases."""
    held: frozenset[str] = frozenset()
    pressed: frozenset[str] = frozenset()
    released: frozenset[str] = frozenset()
    times: tuple[tuple[str, float], ...] = ()
    counts: tuple[tuple[str, int, int], ...] = field(default=(), repr=False)

    def __contains__(self, name: str) -> bool:
        return name in self.held

    def down(self, *names: str) -> bool:
        """True if any of these keys is held."""
        return any(n in self.held for n in names)

    def tapped(self, *names: str) -> bool:
        """True if any of these went down since the frame before."""
        return any(n in self.pressed for n in names)

    def let_go(self, *names: str) -> bool:
        """True if any of these went up since the frame before."""
        return any(n in self.released for n in names)

    def axis(self, negative: str, positive: str) -> int:
        """-1, 0 or 1 from two keys (``axis("left", "right")``). With both held, the one pressed
        last wins (turning round never leaves you standing still)."""
        pos, neg = positive in self.held, negative in self.held
        if pos and neg:
            tp, tn = self.held_for(positive), self.held_for(negative)
            return 0 if tp == tn else (1 if tp < tn else -1)
        return int(pos) - int(neg)

    def held_for(self, name: str) -> float:
        """Seconds the key had been held at this frame (0 if it wasn't)."""
        return dict(self.times).get(name, 0.0)


class HeldKeys:
    """What's held, worked out from key presses, repeats and releases.

    :param hold: seconds a press counts as held before its first repeat (timing out only)
    :param gap: seconds after a repeat that a key still counts as held (timing out only)
    :param latch: seconds an interrupted key stays held after the last key event (timing out only)
    :param latch_max: the most seconds a key stays latched at all, or None for as long as other
        keys keep coming (timing out only)
    """

    def __init__(self, hold: float = 0.5, gap: float = 0.15, latch: float = 0.75,
                 latch_max: float | None = None):
        for value, label in ((hold, "hold"), (gap, "gap"), (latch, "latch")):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 5:
                raise HearthValueError(f"{label} must be seconds from 0 to 5, got {value!r}", value=value)
        self.hold = float(hold)
        self.gap = float(gap)
        self.latch = float(latch)
        if latch_max is not None and (isinstance(latch_max, bool) or not isinstance(latch_max, (int, float))
                                      or latch_max < 0):
            raise HearthValueError(f"latch_max must be seconds (or None), got {latch_max!r}", value=latch_max)
        self.latch_max = latch_max
        self.releases = False           # True once the terminal has sent a real release
        self.now = 0.0
        self._since: dict[str, float] = {}       # held name -> when it went down
        self._last: dict[str, float] = {}        # held name -> last press or repeat
        self._repeated: set[str] = set()
        self._latched: set[str] = set()              # held, but silenced by another key (timing out)
        self._latched_at: dict[str, float] = {}
        self._presses: dict[str, int] = {}
        self._ups: dict[str, int] = {}

    # ---------------------------------------------------------------- events
    def feed(self, event: object, now: float | None = None) -> bool:
        """Take in an event; True if it was about keys."""
        if now is not None:
            self.now = now
        if isinstance(event, KeyRelease):
            self.releases = True
            self.release(key_name(event))
            return True
        if isinstance(event, KeyboardMode):
            if event.releases:
                self.releases = True
            return True
        if isinstance(event, Focus) and not event.gained:
            self.clear()                 # releases while away from the window never arrive
            return False
        if isinstance(event, Key):
            name = key_name(event)
            self.press(name, repeat=event.repeat)
            if not self.releases:        # modifiers come as keys of their own with releases
                for bit, mod in _MOD_NAMES:
                    if event.mods & bit:
                        self.press(mod, repeat=event.repeat)
            return True
        return False

    def press(self, name: str, repeat: bool = False) -> None:
        """A key went down (or repeated: a press of a key already held is a repeat)."""
        if not self.releases:
            if name not in self._since:
                # keys that were repeating go quiet now, though they're still held: latch them
                for k in self._repeated:
                    if k != name and k in self._since and k not in self._latched:
                        self._latched.add(k)
                        self._latched_at[k] = self.now
            self._latched.discard(name)                  # its own repeats are back
            for k in self._latched:
                self._last[k] = self.now                 # other keys keep coming: still held
        if name in self._since:
            self._repeated.add(name)
        else:
            self._since[name] = self.now
            self._presses[name] = self._presses.get(name, 0) + 1
            if repeat:
                self._repeated.add(name)
        self._last[name] = self.now

    def release(self, name: str) -> None:
        """A key went up."""
        if self._since.pop(name, None) is not None:
            self._ups[name] = self._ups.get(name, 0) + 1
        self._last.pop(name, None)
        self._repeated.discard(name)
        self._latched.discard(name)
        self._latched_at.pop(name, None)

    def update(self, now: float) -> None:
        """Move the clock on, letting go of keys that stopped repeating (when timing out)."""
        self.now = now
        if self.releases:
            return
        for name, last in list(self._last.items()):
            if name in self._latched:
                limit = self.latch
                if self.latch_max is not None and now - self._latched_at.get(name, now) > self.latch_max + 1e-9:
                    self.release(name)
                    continue
            else:
                limit = self.gap if name in self._repeated else self.hold
            if now - last > limit + 1e-9:
                self.release(name)

    def clear(self) -> None:
        """Let go of everything (the window lost focus, a menu opened)."""
        for name in list(self._since):
            self.release(name)

    # -------------------------------------------------------------- questions
    @property
    def held(self) -> frozenset[str]:
        """Every key held now, with aliases (``"shift"`` while either Shift key is)."""
        names = set(self._since)
        names.update(ALIASES[n] for n in self._since if n in ALIASES)
        return frozenset(names)

    def __contains__(self, name: str) -> bool:
        return self.is_held(name)

    def is_held(self, *names: str) -> bool:
        """True if any of these keys is held (``is_held("left", "a")``)."""
        held = self.held
        return any(key_name(n) in held if n not in ALIASES.values() else n in held for n in names)

    def settled(self, name: str) -> bool:
        """Is it really held, not only maybe? True once it has repeated, or always where the terminal
        sends releases; a key pressed once, with no repeat yet, may already be up."""
        return self.releases or key_name(name) in self._repeated

    def all_held(self, *names: str) -> bool:
        """True if every one of these is held at once (chords: ``all_held("ctrl", "s")``)."""
        held = self.held
        return bool(names) and all((n if n in ALIASES.values() else key_name(n)) in held for n in names)

    def held_for(self, name: str) -> float:
        """Seconds the key has been held (0 if it isn't). For an alias, the longest of its keys."""
        if name in ALIASES.values():
            times = [self.now - t for n, t in self._since.items() if ALIASES.get(n) == name or n == name]
            return max(times, default=0.0)
        t = self._since.get(key_name(name))
        return 0.0 if t is None else self.now - t

    def axis(self, negative: str, positive: str) -> int:
        """-1, 0 or 1 from two keys; with both held, the one pressed last wins."""
        pos, neg = self.is_held(positive), self.is_held(negative)
        if pos and neg:
            tp, tn = self.held_for(positive), self.held_for(negative)
            return 0 if tp == tn else (1 if tp < tn else -1)
        return int(pos) - int(neg)

    def frame(self, previous: KeyFrame | None = None) -> KeyFrame:
        """The keys now, with what went down and up since ``previous`` (from this same HeldKeys)."""
        before = {n: (p, u) for n, p, u in (previous.counts if previous else ())}
        names = set(self._presses) | set(self._ups)
        pressed, released, counts = set(), set(), []
        for n in sorted(names):
            p, u = self._presses.get(n, 0), self._ups.get(n, 0)
            bp, bu = before.get(n, (0, 0))
            if p > bp:
                pressed.add(n)
                if n in ALIASES:
                    pressed.add(ALIASES[n])
            if u > bu:
                released.add(n)
                if n in ALIASES:
                    released.add(ALIASES[n])
            counts.append((n, p, u))
        held = self.held
        times = tuple(sorted((n, self.held_for(n)) for n in held))
        return KeyFrame(held, frozenset(pressed), frozenset(released), times, tuple(counts))

    def __repr__(self) -> str:
        mode = "releases" if self.releases else "timing out"
        return f"HeldKeys({', '.join(sorted(self.held)) or 'nothing'}; {mode})"


def names(keys: Iterable[str]) -> frozenset[str]:
    """Key specs as the names they are held under (``["A", "ctrl+left"]`` → ``{"a", "left"}``)."""
    return frozenset(key_name(k) for k in keys)
