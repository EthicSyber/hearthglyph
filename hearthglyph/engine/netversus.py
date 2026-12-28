"""Versus between two computers: a fight on screen with the other player at the end of a link.

:class:`OnlineVersus` is a :class:`~hearthglyph.engine.versus.VersusScene` whose other side is
played somewhere else. It sends what this player presses down a :class:`~hearthglyph.term.link.Link`
and lets :class:`~hearthglyph.engine.rollback.Rollback` guess the rest, so your own keys always answer
at once. Both sides make the scene with the same fighters, stage and rules, and an open link::

    scene = OnlineVersus(link, me=0, p1=kindle, p2=hollis, names=("Ada", "Sam"))     # the host
    scene = OnlineVersus(link, me=1, p1=kindle, p2=hollis, names=("Ada", "Sam"))     # who joined

Blows sound and spark as soon as they seem to land. The calls (the round, K.O., who won) wait until
they're certain, a few frames later, as they can't be taken back.
"""
from __future__ import annotations

import json
import zlib
from pathlib import Path
from typing import Any, Callable

from ..errors import HearthValueError
from ..term import Key, Surface
from ..term.link import Link
from ..term.words import tr
from .fight import FPS, TRAINEE, Character, Contact, Intent
from .rollback import DELAY, Rollback
from .stage import Stage
from .versus import ONE, FightReplay, Match, VersusScene

#: Events that can't be taken back once shown, so they wait until they're certain.
CALLS = ("round", "fight", "ko", "time", "perfect", "round_won", "match")
#: Frames of waiting for the other side before a sign says so.
PATIENCE = 20


def _alike(event: tuple) -> tuple:
    """What makes two events the same blow, though a second look may change its details."""
    who = event[1] if len(event) > 1 else None
    return event[0], who.attacker if isinstance(who, Contact) else who


def _setup(match: Match) -> int:
    """A number for everything both sides must have alike before the first frame."""
    fighters = [{k: v for k, v in c.to_data(compact=True).items() if k != "art"} for c in match.characters]
    rules = [match.rounds, match.seconds, match.width, match.lanes]
    return zlib.crc32(json.dumps([fighters, rules], sort_keys=True).encode("utf-8"))


class OnlineVersus(VersusScene):
    """A match on screen against someone on another computer.

    :param link: an open :class:`~hearthglyph.term.link.Link` to them. The scene closes it on leaving
    :param me: which fighter this player is: 0 the left one (``p1``), 1 the right one
    :param p1: the left fighter; ``p2`` the right. The same on both sides, as are ``rounds``,
        ``seconds``, ``stage`` and ``lanes`` (it stops with a message if they aren't)
    :param names: the players' names, the left one first
    :param delay: frames between a key and its effect (see :class:`~hearthglyph.engine.rollback.Rollback`)
    :param back: called with the winner (0, 1 or None) when leaving, instead of quitting

    :param choose: called when either player goes back to choosing fighters (``f``, once it's over),
        with the link still open for the next scene to use

    ``trouble`` says in words why the match can't go on (the other player left, say), or is empty.
    The other options are :class:`~hearthglyph.engine.versus.VersusScene`'s."""
    key_releases = True

    def __init__(self, link: Link, me: int, p1: Character = TRAINEE, p2: Character | None = None,
                 names: tuple[str, str] = ("P1", "P2"), rounds: int = 2, seconds: int | None = 99,
                 stage: "Stage | str | None" = None, lanes: bool = False, mode: str | None = None,
                 back: Callable[[int | None], Any] | None = None, sounds=None, delay: int = DELAY,
                 replays: "str | Path | None" = None, seed: int | None = None, choose: Callable[[], Any] | None = None):
        if me not in (0, 1):
            raise HearthValueError("me is 0 or 1: which fighter is played here", value=me)
        super().__init__(p1, p2, level=None, rounds=rounds, seconds=seconds, mode=mode, back=back, sounds=sounds,
                         seed=seed, stage=stage, lanes=lanes, replays=replays)
        self.link, self.me, self.names, self.delay, self.choose = link, me, names, delay, choose
        self.keys = (ONE, None) if me == 0 else (None, ONE)
        self.trouble = ""
        self.asking = False                               # "leave the fight?"
        self.game = 0                                     # rematches count up from here
        self.again = [False, False]                       # who wants a rematch
        self._setup = _setup(self.match)
        self._gone = False                                # back to choosing, the link handed on
        self._fps = 0                                     # the app's own rate, while ours is quicker
        self._undrawn = 0.0
        self._begin()

    def _begin(self) -> None:
        moves = {name for c in self.match.characters for name in c.moves}

        def decode(data: Any) -> Intent:
            i = Intent.from_data(data)
            if i.attack is not None and i.attack not in moves:
                raise HearthValueError("there's no such move", value=i.attack)
            return i
        self.rollback = Rollback(self.match, self.me, idle=Intent(), guess=Intent.held, delay=self.delay,
                                 encode=Intent.to_data, decode=decode, same=_alike)
        self._length = 0                                  # frames in the match, once it's over for certain
        self.again = [False, False]
        self.choosing = False                             # we've asked to go back to choosing

    @property
    def finished(self) -> bool:
        return self._length > 0

    # -------------------------------------------------------------- the link
    def _listen(self) -> None:
        for msg in self.link.poll():
            game, setup, inner = msg.get("g"), msg.get("f"), msg.get("r")
            if type(game) is not int or type(setup) is not int:
                if "s" in msg and self.finished and self.choose is not None:
                    self._choose()                        # they're choosing already
                    return
                continue
            if setup != self._setup:
                self._stop("the two sides set up different fights")
                return
            if game == self.game + 1 and self.again[self.me] and self.finished:
                self._next_game()                         # they've heard that we both want one, and begun
            if game != self.game:
                continue
            if msg.get("c") is True and self.finished and self.choose is not None:
                self._choose()
                return
            self.again[1 - self.me] |= msg.get("a") is True
            self.rollback.hear(inner)
        if self.again == [True, True] and self.finished:
            self._next_game()
        if self.rollback.desync is not None:
            self._stop("the two computers no longer agree about the fight")
        elif self.link.state == "closed" and not self.trouble:
            self.trouble = self.link.reason.replace("the other side", self.names[1 - self.me])

    def _tell(self) -> None:
        if self.link.state == "open":
            self.link.send({"g": self.game, "f": self._setup, "a": self.again[self.me], "c": self.choosing,
                            "r": self.rollback.message()})

    def _stop(self, why: str) -> None:
        if not self.trouble:
            self.trouble = why
            self._tell()                                  # the same news brings them to the same end
            self.link.close()

    def _choose(self) -> None:
        self._gone = True
        self.choose()

    def _next_game(self) -> None:
        self.game += 1
        super().rematch()
        self._begin()

    # -------------------------------------------------------------- playing
    def update(self, dt: float) -> None:
        self._undrawn += dt
        if not self.trouble:
            self._listen()
        if self._gone:
            return
        super().update(dt)
        if not self.trouble:
            self._tell()

    def step(self) -> list[tuple]:
        """One frame of the match (or of waiting for the other side)."""
        if self.trouble or self.link.state != "open":
            return []
        turn = self.rollback.advance(self._mine)
        if not turn.stepped:
            self.pressed[self.me] = self.pressed[self.me][-1:]     # of keys pressed in a wait, the last counts
        self.fade()
        now = [e for e in turn.events if e[0] not in CALLS]
        self.show(now)
        for event in turn.sure:
            if event[0] in CALLS:
                self.show([event])
                now.append(event)
            if event[0] == "match":
                self._length = self.rollback.known
                self.asking = False
        return now

    def _mine(self) -> Intent:
        if self.match.phase != "fight":
            self.pressed[self.me].clear()
            self.sidestep[self.me] = 0
            return Intent()
        return self.intent(self.me)

    def yours(self) -> list[int]:
        return [self.me]

    def rematch(self) -> None:
        """Say you'd like another: it begins when both players have."""
        self.again[self.me] = not self.choosing

    def leave(self) -> None:
        self.link.close()
        if self.back is not None:
            self.back(self.match.winner if self.finished else None)
        else:
            self.app.quit()

    def on_enter(self) -> None:
        super().on_enter()
        self.app.on_close(lambda: self._gone or self.link.close())      # quitting tells them too
        if self.app.fps < FPS:                            # news every frame, however often it's drawn
            self._fps, self.app.fps = self.app.fps, FPS

    def on_exit(self) -> None:
        if self._fps:
            self.app.fps, self._fps = self._fps, 0
        if not self._gone:
            self.link.close()

    @property
    def animated(self) -> bool:
        """Drawn as often as the app was drawing before."""
        return not self._fps or self._undrawn >= 1 / self._fps - 0.002

    def to_replay(self) -> FightReplay:
        """The match so far (what's certain of it), to watch again."""
        self.frames = self.rollback.inputs()[:self._length or None]
        replay = super().to_replay()
        if not self.finished:
            replay.winner = None
        return replay

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("escape", "p"):
            if k == "escape" and (self.trouble or self.finished):
                self.leave()
            else:
                self.asking = not self.asking and not self.trouble and not self.finished
            return True
        if k == "q" and self.asking or self.trouble and k in ("q", "enter"):
            self.leave()
            return True
        if k == "f" and self.finished and not self.trouble and self.choose is not None:
            self.choosing, self.again[self.me] = True, False       # they go first, then we follow
            return True
        if k == "s" and self.trouble:
            self.save_replay()
            return True
        held = getattr(self.app, "held", None)
        if k in ("left", "right") and held is not None and not held.releases:
            held.release("right" if k == "left" else "left")      # turn round at once without key releases
        return super().handle(ev)

    # -------------------------------------------------------------- on screen
    def _name(self, i: int) -> str:
        return self.names[i].upper()

    def label(self, i: int) -> str:
        return f"{super().label(i)} · {self.names[i]}"

    def notice(self) -> str:
        """The sign over the fight, if there's something to say."""
        other = self.names[1 - self.me]
        if self.trouble:
            return tr("{trouble} · q leaves", trouble=self.trouble)
        if self.asking:
            return tr("leave the fight? · q leaves · esc carries on")
        if self.link.state == "waiting" or self.rollback.waited > PATIENCE:
            left = round(max(0, self.link.timeout - self.link.quiet))
            return tr("waiting for {other}… {n} s", other=other, n=left) if self.link.quiet > 3 else \
                tr("waiting for {other}…", other=other)
        if self.choosing:
            return tr("back to choosing…")
        if self.finished and self.again[1 - self.me]:
            return tr("{other} wants a rematch · enter", other=other)
        if self.finished and self.again[self.me]:
            return tr("waiting for {other} to say yes to a rematch…", other=other)
        return ""

    def hints(self) -> list[tuple[str, str]]:
        if self.trouble:
            return [("s", "saved" if self.saved else "save the replay")] * (self.replays is not None) + [("q", "leave")]
        hints = super().hints()
        if self.finished and self.choose is not None:
            hints.insert(1, ("f", tr("other fighters")))
        return hints if self.finished else hints[:-1] + [("esc", "leave")]

    def draw_marks(self, s: Surface, at: Callable[[float, float], tuple[float, float]]) -> None:
        if self.match.phase == "intro" and not self.trouble:      # which one is you?
            x, y = at(self.match.fighters[self.me].x, 0)          # by their feet, clear of the calls
            s.text(max(0, round(x) - 3), min(s.height - 2, round(y) + 1), " ▲ you ", "bold #10141c on #ffd27a")

    def draw(self, s: Surface) -> None:
        self._undrawn = 0.0
        super().draw(s)
        ping = self.link.ping
        if self.link.state == "open" and ping is not None:
            colour = "#5ad06a" if ping < 100 else "#e0c040" if ping < 200 else "#e04a3a"
            text = f"● {ping:.0f} ms" + (f" · {self.link.loss:.0%} lost" if self.link.loss >= 0.03 and s.width >= 76 else "")
            s.text((s.width - len(text)) // 2, 2, text, f"{colour} on #0c0e14")
        if msg := self.notice():
            msg = f" {msg} "[:s.width]
            row = s.height // 2 if self.trouble or self.asking else 4        # what can wait keeps clear of the fight
            s.text((s.width - len(msg)) // 2, row, msg, "bold #10141c on #ffd27a")


__all__ = ["CALLS", "OnlineVersus", "PATIENCE"]
