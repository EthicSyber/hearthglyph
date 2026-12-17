"""Walking on the map: when someone steps to the next tile they glide there instead of jumping,
and their feet move (:func:`hearthglyph.realm.art.walk_cycle`).

A :class:`Walker` watches positions: call :meth:`Walker.track` with each mover's place every
frame, :meth:`Walker.update` with the time, and :meth:`Walker.state` gives the pixel offset to
draw them at and the walk frame to show. A move of more than one tile (stairs, a new screen,
loading a save) is a jump, not a step. With reduced motion they still step their feet, but
arrive at once.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Hashable

from ..term.motion import reduce_motion
from .geometry import Vec

#: Seconds a step takes.
STEP = 0.13


@dataclass
class Step:
    start: Vec
    end: Vec
    t: float = 0.0


class Walker:
    """Steps in progress, by whatever key names each mover (see the module docs)."""

    def __init__(self, step: float = STEP):
        self.step = step
        self.places: dict[Hashable, tuple[Hashable, Vec]] = {}
        self.steps: dict[Hashable, int] = {}
        self.moving: dict[Hashable, Step] = {}

    def track(self, key: Hashable, pos: Vec, where: Hashable = None) -> None:
        """``key`` is at ``pos`` (in place ``where``, an area). A move to a next-door tile in
        the same place starts a step; anything else just puts them there."""
        before = self.places.get(key)
        self.places[key] = (where, pos)
        if before is None or before == (where, pos):
            return
        old_where, old = before
        if old_where == where and max(abs(pos.x - old.x), abs(pos.y - old.y)) == 1:
            self.moving[key] = Step(old, pos)
            self.steps[key] = self.steps.get(key, 0) + 1
        else:
            self.moving.pop(key, None)

    def forget(self, keep: "set[Hashable] | None" = None) -> None:
        """Drop everyone (or everyone not in ``keep``)."""
        for d in (self.places, self.steps, self.moving):
            for k in [k for k in d if keep is None or k not in keep]:
                del d[k]

    def update(self, dt: float) -> None:
        for k in list(self.moving):
            st = self.moving[k]
            st.t += dt
            if st.t >= self.step:
                del self.moving[k]

    def walking(self, key: Hashable) -> bool:
        return key in self.moving

    def state(self, key: Hashable, N: int) -> tuple[int, int, int]:
        """``(dx, dy, frame)``: how many pixels from their tile to draw ``key`` (a tile is ``N``
        across), and which walk frame (0 to 3, or -1 standing still)."""
        st = self.moving.get(key)
        if st is None:
            return 0, 0, -1
        k = min(1.0, st.t / self.step)
        frame = (self.steps.get(key, 0) % 2) * 2 + (0 if k < 0.6 else 1)
        if reduce_motion():
            return 0, 0, frame
        back = 1.0 - k
        return round((st.start.x - st.end.x) * N * back), round((st.start.y - st.end.y) * N * back), frame


__all__ = ["Walker", "Step", "STEP"]
