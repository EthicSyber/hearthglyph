"""The sounds of a strategy game, made by the synth (:mod:`hearthglyph.term.sound`): each weapon
firing, hits on each kind of armour, soldiers, machines, ships and buildings dying, the clicks
of choosing and giving orders, units and buildings ready, and warnings.

A :class:`Soundboard` hears a :class:`~hearthglyph.engine.rts.Field`'s events, works out which
sound each makes, how loud (by how far it is from what you're looking at; nothing from what
your side can't see) and from which side, and plays the few that matter most each frame, so a
battle of a hundred guns doesn't become a hundred sounds at once::

    board = Soundboard(player, field, team=1)
    field.on_event = board.hear            # or call board.hear from your own handler
    ...
    board.flush(view)                      # once a frame: (x0, y0, x1, y1), the tiles on screen

Every sound is plain data in :data:`RTS_SOUNDS` (a :class:`~hearthglyph.term.sound.Sound` or a
:class:`~hearthglyph.term.sound.Tune`); change one, or add ``fire.<weapon>`` for a weapon of
your own.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..term.sound import TUNES, Sound, Tune, pan_for

__all__ = ["RTS_SOUNDS", "PRIORITY", "WARNING_GAP", "ON_SCREEN", "STAND_IN", "Soundboard", "Heard", "sound_for"]

_BELL = Sound(wave="triangle", attack=0.005, release=0.2, volume=0.42)
_ALARM = Sound(wave="square", attack=0.005, release=0.05, volume=0.32, lowpass=2600, duty=0.5)
_LOW = Sound(wave="triangle", attack=0.01, release=0.3, volume=0.45, lowpass=1800)


def _s(**kw: Any) -> Sound:
    return Sound(**kw)


#: The strategy game's sounds, by name: ``fire.<weapon>``, ``hit.<armour>``, ``die.<what>``,
#: the clicks of choosing and ordering, things made, and ``warn.<what>``.
RTS_SOUNDS: dict[str, "Sound | Tune"] = {
    # weapons firing
    "fire.arrow": _s(wave="pulse", freq=1500, slide=-7000, sustain=0.03, release=0.06, duty=0.25, volume=0.28,
                     lowpass=4000),                                   # an energy rifle's crack
    "fire.shell": _s(wave="noise", freq=420, slide=-600, sustain=0.06, release=0.35, punch=0.9, volume=0.62,
                     lowpass=900),                                    # a tank gun's boom
    "fire.bolt": _s(wave="square", freq=900, slide=-3000, vibrato=(0.3, 50), sustain=0.05, release=0.12,
                    crush=0.3, volume=0.32),                          # a zap
    "fire.blade": _s(wave="noise", freq=6000, slide=-12000, sustain=0.03, release=0.08, volume=0.28,
                     highpass=1500),                                  # a swish
    "fire.rail": _s(wave="saw", freq=2400, slide=-14000, sustain=0.02, release=0.22, punch=0.7, volume=0.36,
                    highpass=400),                                    # a rail rifle's ringing crack
    "fire.rocket": _s(wave="noise", freq=1500, slide=2500, attack=0.02, sustain=0.12, release=0.2, volume=0.42,
                      lowpass=3000, highpass=300),                    # a rocket's whoosh
    # hits, by the armour hit
    "hit.none": _s(wave="noise", freq=1200, slide=-4000, sustain=0.02, release=0.06, punch=0.5, volume=0.3,
                   lowpass=1500),
    "hit.light": _s(wave="square", freq=700, slide=-1500, sustain=0.02, release=0.06, crush=0.3, volume=0.26,
                    lowpass=3000),
    "hit.heavy": _s(wave="square", freq=320, vibrato=(0.2, 70), sustain=0.03, release=0.12, crush=0.5,
                    volume=0.3, lowpass=2500),                        # a clang on plate
    "hit.building": _s(wave="noise", freq=300, slide=-200, sustain=0.05, release=0.15, punch=0.8, volume=0.4,
                       lowpass=700),
    # dying
    "die.soldier": _s(wave="saw", freq=500, slide=-1800, sustain=0.06, release=0.14, punch=0.3, volume=0.36,
                      lowpass=2200),
    "die.vehicle": _s(wave="noise", freq=700, slide=-800, sustain=0.15, release=0.5, punch=0.8, volume=0.66,
                      lowpass=2000),
    "die.ship": _s(wave="noise", freq=3000, slide=-5000, sustain=0.1, release=0.6, punch=0.6, volume=0.56,
                   lowpass=3000, highpass=200),                       # a blast and a splash
    "die.building": _s(wave="noise", freq=400, slide=-350, sustain=0.3, release=1.2, punch=1.0, volume=0.8,
                       lowpass=1200),
    # choosing and ordering
    "choose": _s(wave="square", freq=880, jump=(0.035, 1.25), sustain=0.05, release=0.04, volume=0.22,
                 lowpass=3000),
    "ack.move": _s(wave="pulse", freq=660, jump=(0.04, 1.5), sustain=0.07, release=0.05, duty=0.35, volume=0.22,
                   lowpass=2800),
    "ack.attack": _s(wave="square", freq=440, jump=(0.04, 0.75), sustain=0.07, release=0.06, volume=0.26,
                     lowpass=2400),
    "cant": _s(wave="square", freq=140, vibrato=(0.1, 30), sustain=0.12, release=0.06, volume=0.28,
               lowpass=1200),
    "place": _s(wave="noise", freq=250, slide=-200, sustain=0.04, release=0.18, punch=0.9, volume=0.5,
                lowpass=500),                                         # a building set down
    # made and done
    "made": Tune("E5:0.5 A5:1", _BELL, tempo=240),
    "built": Tune("C5:0.5 G5:0.5 C6:1", _BELL, tempo=220),
    "deliver": _s(wave="square", freq=1320, jump=(0.05, 1.335), sustain=0.06, release=0.12, volume=0.18,
                  lowpass=3000),
    "promote": Tune("G5:0.25 C6:0.25 E6:0.75", _BELL, tempo=240),
    "heal": _s(wave="sine", freq=880, slide=600, vibrato=(0.03, 10), attack=0.02, sustain=0.1, release=0.2,
               volume=0.22),
    "hack": _s(wave="square", freq=1200, slide=-2000, vibrato=(0.5, 40), sustain=0.15, release=0.15, crush=0.7,
               volume=0.28),
    "board": _s(wave="triangle", freq=160, slide=-100, sustain=0.04, release=0.08, punch=0.6, volume=0.38,
                lowpass=800),
    "strike": _s(wave="noise", freq=200, slide=-150, attack=0.01, sustain=0.5, release=1.6, punch=1.0,
                 volume=0.9, lowpass=900),                            # thunder
    "charged": _s(wave="triangle", freq=220, slide=700, vibrato=(0.04, 18), attack=0.1, sustain=0.25,
                  release=0.1, volume=0.35),
    # warnings
    "warn.attack": Tune("A5:0.5 E5:0.5 A5:0.5 E5:0.5", _ALARM, tempo=240),        # under attack
    "warn.power": Tune("C4:1 G3:1.5", _LOW, tempo=140),                           # power going down
    "warn.charged": Tune("E5:0.25 R:0.25 E5:0.25 R:0.25 E5:1", _ALARM, tempo=200),  # theirs is ready
    "warn.wave": Tune("D4:0.5 D4:0.5 A4:1", _ALARM, tempo=180),                   # a wave coming
    "warn.through": Tune("D5:0.5 A4:1", _ALARM, tempo=200),                       # one got past
    "won": TUNES["victory"],
    "lost": TUNES["defeat"],
}
for _name, _sound in RTS_SOUNDS.items():
    if not _name.startswith(("won", "lost")):
        _sound.name = _name

#: Which sounds win when there are too many at once: higher first.
PRIORITY = {"warn": 9, "won": 9, "lost": 9, "strike": 8, "die": 6, "cant": 5, "choose": 5, "ack": 5,
            "place": 5, "built": 5, "made": 4, "charged": 4, "promote": 4, "hack": 4, "board": 3, "hit": 2,
            "heal": 2, "deliver": 2, "fire": 1}
#: Small sounds only heard from what's on the screen.
ON_SCREEN = ("deliver", "heal", "board")
#: What a weapon or armour of your own sounds like until it has a sound of its own.
STAND_IN = {"fire": "fire.arrow", "hit": "hit.light"}
#: Seconds (of the game) between two of the same warning.
WARNING_GAP = 15.0


def sound_for(name: str, data: dict, team: int) -> str | None:
    """The sound a field's event makes for ``team`` (None for none): ``"shot"`` fires the
    shooter's weapon, ``"hit"`` sounds on the armour hit, ``"died"`` by what died, and so on;
    things only the team should hear (its units made, its money in) are only heard by it."""
    u = data.get("unit")
    if name == "shot":
        return f"fire.{u.kind.weapon}"
    if name == "hit":
        t = data["target"]
        return "hit.building" if t.kind.building else f"hit.{t.kind.armour}"
    if name == "died":
        k = u.kind
        return "die.building" if k.building else "die.ship" if k.moves == "water" else \
            "die.soldier" if k.armour == "none" or k.role == "infantry" else "die.vehicle"
    if name in ("made", "delivered", "promoted", "healing"):
        if u is None or u.team != team:
            return None
        return {"made": "made", "delivered": "deliver", "promoted": "promote", "healing": "heal"}[name]
    if name == "ready":
        return "built" if data.get("team") == team else None
    if name == "placed":
        return "place" if u is not None and u.team == team else None
    if name == "hacked":
        return "hack"
    if name in ("boarded", "unloaded"):
        return "board"
    if name == "strike":
        return "strike"
    if name == "charged":
        return "charged" if data.get("team") == team else "warn.charged"
    if name == "low power":
        return "warn.power" if data.get("team") == team else None
    if name == "through":
        return "warn.through"
    return None


@dataclass
class Heard:
    """A sound waiting to be played: where it came from (None: everywhere, as a warning)."""
    name: str
    at: tuple[float, float] | None = None
    priority: int = 0


class Soundboard:
    """Plays a strategy game's sounds through a :class:`~hearthglyph.term.sound.Player`.

    :param player: what plays them (None: silence, but what would have played is still kept in
        :attr:`played`, for tests)
    :param field: the battle, to know what ``team`` can see (it can be changed later)
    :param team: whose ears
    :param per_frame: the most sounds started in one :meth:`flush`
    :param per_second: the most started in a second (warnings, wins and losses always play)
    :param gap: seconds before the same sound plays again
    """

    def __init__(self, player=None, field=None, team: int = 1, per_frame: int = 3, per_second: int = 12,
                 gap: float = 0.1):
        self.player, self.field, self.team = player, field, team
        self.per_frame, self.per_second, self.gap = per_frame, per_second, gap
        self.sounds: dict[str, "Sound | Tune"] = dict(RTS_SOUNDS)
        self.waiting: list[Heard] = []
        self.played: list[tuple[str, float, float]] = []      # (name, volume, pan), newest last
        self.last: dict[str, float] = {}                       # when each sound last started
        self.started: list[float] = []                         # when sounds started, this last second
        self.on = True
        self._attacked: tuple[float, float] | None = None

    # ----------------------------------------------------------------- hearing
    def hear(self, name: str, data: dict) -> None:
        """A field's event (``field.on_event`` can be this)."""
        sound = sound_for(name, data, self.team)
        if sound is None:
            return
        u = data.get("unit")
        at: tuple[float, float] | None = None
        if name == "strike":
            at = None                                          # heard all over the field
        elif name == "hit":
            t = data["target"]
            at = (t.x, t.y)
            if t.team == self.team:
                self._attacked = at                            # to warn of, if it's off the screen
        elif u is not None and not sound.startswith("warn"):
            at = (u.x, u.y)
        if at is not None and self.field is not None and not self.field.visible(self.team, *at):
            return                                             # nothing from the fog
        self.waiting.append(Heard(sound, at, PRIORITY.get(sound.split(".")[0], 0)))

    def ui(self, name: str) -> None:
        """A sound of the screen's own (a click, an order taken, a ``cant``), heard in the middle."""
        self.waiting.append(Heard(name, None, PRIORITY.get(name.split(".")[0], 0)))

    def warn(self, name: str) -> bool:
        """A warning (``"warn.attack"``...), unless the same one sounded in the last
        :data:`WARNING_GAP` seconds."""
        now = self._now()
        if now - self.last.get(name, -WARNING_GAP - 1) < WARNING_GAP:
            return False
        self.last[name] = now
        self.waiting.append(Heard(name, None, PRIORITY["warn"]))
        return True

    # ----------------------------------------------------------------- playing
    def _now(self) -> float:
        return self.field.time if self.field is not None else 0.0

    def level(self, at: tuple[float, float] | None, view: tuple[float, float, float, float]) -> tuple[float, float]:
        """How loud (0 for not at all) and from which side (-1 left to 1 right) a sound at ``at``
        is, looking at ``view``: full on screen, quieter off it, gone far away."""
        if at is None:
            return 1.0, 0.0
        x0, y0, x1, y1 = view
        x, y = at
        dx = max(x0 - x, 0.0, x - x1)
        dy = max(y0 - y, 0.0, y - y1)
        far = max(dx, dy)
        volume = 1.0 if far == 0 else 0.6 if far < 6 else 0.3 if far < 14 else 0.0
        pan = round(round(pan_for(x - x0, x1 - x0) * 2.5) / 2.5 * 0.8, 2)   # five places, off the very edge
        return volume, pan

    def flush(self, view: tuple[float, float, float, float]) -> list[tuple[str, float, float]]:
        """Play what's been heard since last time (call once a frame): the most important first,
        no more than :attr:`per_frame` now or :attr:`per_second` in a second, and not the same
        sound twice inside :attr:`gap`. Warnings of attacks off the screen are given here too.
        Returns what it played."""
        now = self._now()
        attacked, self._attacked = self._attacked, None
        if attacked is not None and self.level(attacked, view)[0] < 1:
            self.warn("warn.attack")
        heard = sorted(self.waiting, key=lambda h: -h.priority)
        self.waiting = []
        self.started = [t for t in self.started if now - t < 1.0]
        out: list[tuple[str, float, float]] = []
        for h in heard:
            big = h.priority >= PRIORITY["warn"]
            if not big and (len(out) >= self.per_frame or len(self.started) >= self.per_second):
                continue
            if not big and now - self.last.get(h.name, -9.0) < self.gap:
                continue
            sound = self.sounds.get(h.name) or self.sounds.get(STAND_IN.get(h.name.split(".")[0], ""))
            if sound is None:
                continue
            volume, pan = self.level(h.at, view)
            if volume <= 0 or volume < 1 and h.name in ON_SCREEN:
                continue
            self.last[h.name] = now
            self.started.append(now)
            out.append((h.name, volume, pan))
            if self.on and self.player is not None:
                self.player.play(sound, volume, None if h.at is None else pan)
        self.played.extend(out)
        del self.played[:-200]
        return out
