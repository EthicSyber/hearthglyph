"""Grid geometry: vectors and directions."""
from __future__ import annotations

from typing import NamedTuple


class Vec(NamedTuple):
    x: int
    y: int

    def __add__(self, o) -> "Vec":  # type: ignore[override]
        return Vec(self.x + o[0], self.y + o[1])

    def __sub__(self, o) -> "Vec":
        return Vec(self.x - o[0], self.y - o[1])

    def __mul__(self, k: int) -> "Vec":  # type: ignore[override]
        return Vec(self.x * k, self.y * k)

    def __neg__(self) -> "Vec":
        return Vec(-self.x, -self.y)

    def manhattan(self, o) -> int:
        """Grid distance moving only in straight lines."""
        return abs(self.x - o[0]) + abs(self.y - o[1])

    def chebyshev(self, o) -> int:
        """Grid distance allowing diagonals."""
        return max(abs(self.x - o[0]), abs(self.y - o[1]))

    def neighbors4(self) -> list["Vec"]:
        """The four orthogonal neighbours."""
        return [self + d for d in CARDINALS]


UP, DOWN, LEFT, RIGHT = Vec(0, -1), Vec(0, 1), Vec(-1, 0), Vec(1, 0)
CARDINALS = (UP, RIGHT, DOWN, LEFT)
DIAGONALS = (Vec(1, -1), Vec(1, 1), Vec(-1, 1), Vec(-1, -1))

#: movement keys: arrows, WASD and vi keys
KEY_DIRS = {
    "up": UP, "w": UP, "k": UP,
    "down": DOWN, "s": DOWN, "j": DOWN,
    "left": LEFT, "a": LEFT, "h": LEFT,
    "right": RIGHT, "d": RIGHT, "l": RIGHT,
}

DIR_NAMES = {UP: "north", DOWN: "south", LEFT: "west", RIGHT: "east"}
