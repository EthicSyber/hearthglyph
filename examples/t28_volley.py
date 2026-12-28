"""Tutorial 28: a game for two computers, Ember Volley.

An ember flies between two paddles, a little faster each time it's hit back. Miss it and the
other player scores; first to five wins. Each player has their own computer, and rollback keeps the
two games the same.

    python examples/t28_volley.py                            # against a robot, on a pretend bad line
    python examples/t28_volley.py --host                     # wait for a friend: shows an address and a key
    python examples/t28_volley.py --join ADDRESS KEY         # on the friend's computer

Keys: ↑ ↓ move · space plays again once it's won · q quits.
"""
from __future__ import annotations

import argparse

from hearthglyph.engine import GameScene
from hearthglyph.engine.rollback import BadLine, Rollback
from hearthglyph.errors import HearthglyphException
from hearthglyph.term import App, Key, Surface, key_hints
from hearthglyph.term.link import Link
from hearthglyph.term.net import DEFAULT_PORT, local_addresses, parse_address
from hearthglyph.term.pixels import PixelCanvas

TITLE = "Ember Volley"
WIDTH, HEIGHT = 160.0, 80.0                 # the court
TALL, EDGE = 16.0, 6.0                      # a paddle's height, and how far in from its side
SPEED, SERVE, QUICKER = 1.4, 1.1, 1.06      # a paddle's speed, the ember's at first, and more with each hit
WIN, PAUSE = 5, 60                          # points to win, and frames before a serve
COLOURS = ("#4ab0ff", "#ff5a5a")
IDLE = (0, False)                           # an input: which way (-1 up, 1 down), and "play again"


# ------------------------------------------------------------------------- the game
class Volley:
    """The whole game, a frame at a time: nothing in it knows about the network."""

    def __init__(self, seed: int = 1):
        self.seed = seed
        self.start()

    def start(self) -> None:
        self.paddles = [HEIGHT / 2, HEIGHT / 2]
        self.score = [0, 0]
        self.again = [False, False]
        self.serve(0)

    def random(self, n: int) -> int:
        """A number from 0 to n - 1, from a seed that's part of the game."""
        self.seed = self.seed * 1103515245 + 12345 & 0x7FFFFFFF
        return (self.seed >> 16) % n

    def serve(self, to: int) -> None:
        self.x, self.y = WIDTH / 2, HEIGHT / 2
        self.vx = SERVE if to else -SERVE
        self.vy = (self.random(9) - 4) * 0.2
        self.wait = PAUSE

    @property
    def winner(self) -> int | None:
        return next((i for i in (0, 1) if self.score[i] >= WIN), None)

    def step(self, first: tuple, second: tuple) -> list[tuple]:
        """One frame, from what each player is pressing. Returns what happened."""
        inputs = (first, second)
        if self.winner is not None:
            self.again = [self.again[i] or inputs[i][1] for i in (0, 1)]
            if all(self.again):
                self.start()
                return [("start",)]
            return []
        for i in (0, 1):
            y = self.paddles[i] + inputs[i][0] * SPEED
            self.paddles[i] = max(TALL / 2, min(HEIGHT - TALL / 2, y))
        if self.wait:
            self.wait -= 1
            return []
        self.x += self.vx
        self.y += self.vy
        events = []
        if not 1 <= self.y <= HEIGHT - 1:
            self.y = max(1.0, min(HEIGHT - 1, self.y))
            self.vy = -self.vy
            events.append(("wall",))
        side = 0 if self.vx < 0 else 1
        line = EDGE if side == 0 else WIDTH - EDGE
        there = self.x <= line if side == 0 else self.x >= line
        off = self.y - self.paddles[side]
        if there and abs(self.x - line) <= abs(self.vx) and abs(off) <= TALL / 2 + 1:
            self.x = line
            self.vx *= -QUICKER
            self.vy += off * 0.08                         # the ends of a paddle send it off steeply
            events.append(("hit", side))
        elif not 0 <= self.x <= WIDTH:
            self.score[1 - side] += 1
            events.append(("won" if self.winner is not None else "point", 1 - side))
            self.serve(side)
        return events

    def snapshot(self) -> tuple:
        """Everything that changes, to go back to."""
        return (self.seed, *self.paddles, *self.score, *self.again, self.x, self.y, self.vx, self.vy, self.wait)

    def restore(self, saved: tuple) -> None:
        self.seed, p0, p1, s0, s1, a0, a1, self.x, self.y, self.vx, self.vy, self.wait = saved
        self.paddles, self.score, self.again = [p0, p1], [s0, s1], [a0, a1]


def read_input(data) -> tuple:
    """An input from the other computer, checked: anything else is an error, and is ignored."""
    way, again = data
    if type(way) is not int or way not in (-1, 0, 1) or type(again) is not bool:
        raise ValueError("not an input")
    return way, again


def side(me: int) -> Rollback:
    """One player's game, able to go back."""
    return Rollback(Volley(), me, idle=IDLE, encode=list, decode=read_input)


# ------------------------------------------------------------------------- a robot to play against
class Robot:
    """Another player on a pretend line, to play without a second computer: it's used like a Link."""

    state, reason, quiet, ping = "open", "", 0.0, None

    def __init__(self, me: int = 1, delay: int = 5, jitter: int = 3, loss: float = 0.1, seed: int = 1):
        self.rollback = side(me)
        self.there = BadLine(delay, jitter, loss, seed=seed)
        self.back = BadLine(delay, jitter, loss, seed=seed + 1)

    def think(self) -> tuple:
        game, me = self.rollback.game, self.rollback.me
        coming = (game.vx > 0) == (me == 1)
        gap = (game.y if coming else HEIGHT / 2) - game.paddles[me]
        return (0 if abs(gap) < 5 else 1 if gap > 0 else -1), True

    def poll(self) -> list[dict]:
        """A frame of the robot's own game, and what's come from it."""
        for msg in self.there.arrived():
            self.rollback.hear(msg)
        self.rollback.advance(self.think)
        self.back.send(self.rollback.message())
        return self.back.arrived()

    def send(self, msg: dict) -> None:
        self.there.send(msg)

    def close(self) -> None:
        pass


# ------------------------------------------------------------------------- on screen
class VolleyScene(GameScene):
    """The game on screen, with the other player at the end of ``link``."""

    key_latch = 0.3                         # for terminals that don't say when a key is let go

    def __init__(self, link, me: int, address: str = ""):
        self.link, self.me, self.address = link, me, address
        self.rollback = side(me)
        self.glow = [0.0, 0.0]
        self.said = ""

    def on_enter(self) -> None:
        self.app.on_close(self.link.close)              # tell the other side, however the game ends

    def fixed_update(self, dt: float) -> None:
        for msg in self.link.poll():
            self.rollback.hear(msg)
        self.glow = [max(0.0, g - dt * 4) for g in self.glow]
        if self.link.state != "open" or self.rollback.desync is not None:
            return
        turn = self.rollback.advance(self.pressed)
        self.link.send(self.rollback.message())
        for event in turn.events:                       # as soon as it seems to happen
            if event[0] == "hit":
                self.glow[event[1]] = 1.0
        for event in turn.sure:                         # only once it certainly has
            if event[0] in ("point", "won"):
                who = "You" if event[1] == self.me else "They"
                self.said = f"{who} win! space plays again" if event[0] == "won" else f"{who} score"
            elif event[0] in ("start", "hit"):
                self.said = ""

    def pressed(self) -> tuple:
        return self.keys.axis("up", "down"), self.keys.tapped("space")

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("q", "escape"):
            self.app.quit()
            return True
        return super().handle(ev)

    def notice(self) -> str:
        if self.link.state == "closed":
            return self.link.reason
        if self.link.state == "waiting":
            return "joining…" if self.me else f"join {self.address} with the key {self.link.key}"
        if self.rollback.desync is not None:
            return "the two games no longer agree"
        if self.rollback.waited > 20:
            return "waiting for the other player…"
        return self.said

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        c = PixelCanvas.for_cells(W, H - 2, fill="#0c0a14")
        kx, ky = c.width / WIDTH, c.height / HEIGHT
        game = self.rollback.game
        for i, colour in enumerate(("#1c1210", "#2c1a14", "#4a2a1a")):       # the hearth between them, glowing dimly
            half = (3 - i) * 5
            c.rect(c.width // 2 - half, 0, 2 * half, c.height, colour, fill=True)
        for i, y in enumerate(game.paddles):
            x = (EDGE - 2 if i == 0 else WIDTH - EDGE) * kx
            colour = "#ffffff" if self.glow[i] > 0.5 else COLOURS[i]
            c.rect(int(x), int((y - TALL / 2) * ky), max(1, int(2 * kx)), max(2, int(TALL * ky)), colour, fill=True)
        if game.winner is None:
            c.rect(int(game.x * kx) - 1, int(game.y * ky) - 1, max(2, int(2 * kx)), max(2, int(2 * ky)), "#ffb040",
                   fill=True)
        c.draw(s, 0, 1)
        score = f"{game.score[0]}  {TITLE}  {game.score[1]}"
        s.text((W - len(score)) // 2, 0, score, "bold #ffd27a")
        you = "◀ you" if self.me == 0 else "you ▶"
        s.text(1 if self.me == 0 else W - 6, 0, you, COLOURS[self.me])
        if self.link.ping is not None:
            s.text(W // 2 - 4, 1, f"{self.link.ping:.0f} ms", "#8a8178 on #0c0a14")
        if text := self.notice():
            s.text(max(0, (W - len(text) - 2) // 2), H // 2, f" {text} ", "bold #10141c on #ffd27a")
        key_hints(s, H - 1, [("↑ ↓", "move"), ("space", "again"), ("q", "quit")], 1)


def play(argv: list[str] | None = None) -> VolleyScene:
    """The scene the command line asks for."""
    ap = argparse.ArgumentParser(description=f"{TITLE}: a game for two computers")
    ap.add_argument("--host", action="store_true", help="wait for a friend to join")
    ap.add_argument("--join", nargs=2, metavar=("ADDRESS", "KEY"), help="join a friend who's hosting")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help="the port to host on")
    args = ap.parse_args(argv)
    try:
        if args.join:
            address, port = parse_address(args.join[0])
            return VolleyScene(Link.join(address, args.join[1], port), me=1)
        if args.host:
            link = Link.host(args.port)
            return VolleyScene(link, me=0, address=f"{local_addresses()[0]}:{link.port}")
    except HearthglyphException as e:
        ap.error(e.describe())
    return VolleyScene(Robot(), me=0)


if __name__ == "__main__":
    App(play(), fps=60).run()
