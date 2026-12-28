"""Playing a fighting game with someone on another computer: hosting, joining and choosing.

:class:`OnlineFight` is the whole of it as a scene: one player hosts and gets an address and a key to
pass on, the other types them in, both choose fighters, the host chooses the stage, and the
fight begins. Afterwards there's a rematch, or both go back to choosing, on the same link. Any
:class:`~hearthglyph.engine.fightgame.FightGame` has it on its menu (``hearthglyph duel``, then
**Play online**)::

    app.push(OnlineFight(roster, stages, back=lambda: app.pop()))
    app.push(OnlineFight(roster, stages, host=True))                          # hosting at once
    app.push(OnlineFight(roster, stages, join="192.168.1.20", key="k7mq-2xwd-p4tn-9hvc"))

The players' rosters needn't match. A fighter the other side doesn't have is sent across as data,
and so is a stage: :func:`check_fighter` and :func:`check_stage` go through every value of it before it's
used, and nothing in it is ever run. The pieces can be used by themselves: :class:`OnlineSelect`
is choosing together on an open link, and :class:`Parcels` sends things too big for one message.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import zlib
from dataclasses import fields
from pathlib import Path
from typing import Any, Callable, Sequence

from ..errors import CorruptSaveError, HearthglyphException, HearthValueError
from ..term import Key, Paste, Rect, Scene, Surface, TextInput, key_hints
from ..term.bigtext import FIRE, cells_size, draw_big_cells
from ..term.chroma import rgb
from ..term.link import Link
from ..term.net import DEFAULT_PORT, clean_name, local_addresses, parse_address
from ..term.pixels import pixel_mode
from ..term.words import known, tr
from .fight import Character
from .netversus import OnlineVersus
from .roster import ROSTER
from .select import SelectScene
from .stage import STAGES, Stage
from .versus import ONE

#: The most a fighter or a stage can be, as JSON (a hand-drawn fighter is a few hundred thousand bytes).
MOST_DATA = 1024 * 1024
#: The most pieces one is sent in, and how many are asked for at a time.
MOST_PIECES, AT_ONCE = 400, 8
_PIECE = 900                                              # characters in a piece, so that it fits a message
#: Seconds between saying where we are in the choosing (it's said at once when it changes).
AGAIN = 0.1


# ----------------------------------------------------------------------------- checking
def _bad(why: str) -> CorruptSaveError:
    return CorruptSaveError(why)


def _plain(value: Any, most: float, depth: int = 0) -> None:
    """Every number is finite and no bigger than ``most``, and every string short and printable."""
    if depth > 12:
        raise _bad("it goes too deep")
    if isinstance(value, dict):
        for k, v in value.items():
            _plain(k, most, depth + 1)
            _plain(v, most, depth + 1)
    elif isinstance(value, list):
        for v in value:
            _plain(v, most, depth + 1)
    elif isinstance(value, str):
        if len(value) > 256 or not value.isprintable():
            raise _bad(f"it has strange text in it: {value[:20]!r}")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value) or abs(value) > most:
            raise _bad(f"a number is out of range: {value}")


def _need(ok: bool, what: str) -> None:
    if not ok:
        raise _bad(what)


def _colours(values: Any) -> None:
    for c in values:
        _need(isinstance(c, str), f"not a colour: {c!r}")
        rgb(c)


def _names(values: Any, what: str) -> None:
    for v in values:
        _need(isinstance(v, str), f"{what} must be text, not {v!r}")


def _typed(thing: Any) -> None:
    """A dataclass's whole numbers, numbers, yes-or-nos and texts are what they say they are."""
    for f in fields(thing):
        v = getattr(thing, f.name)
        ok = {"int": type(v) is int, "float": type(v) in (int, float), "bool": type(v) is bool,
              "str": type(v) is str}.get(str(f.type), True)
        _need(ok, f"{f.name} can't be {v!r}")


def check_fighter(data: Any) -> Character:
    """A fighter from someone else's data (:meth:`Character.to_data`), with every value checked: it can be
    fought and drawn without surprises. (Whether it's a *fair* fighter is for the players to say.)

    :raises CorruptSaveError: something in it isn't right
    """
    try:
        _plain(data, 100_000)
        art = data.get("art") or {}
        look = art.get("look") or {}
        _need(all(0 <= v <= 64 for v in look.values() if not isinstance(v, str)), "its limbs are too long")
        _need(len(art.get("poses", {})) <= 400 and len(art.get("frames", {})) <= 400, "it has too many pictures")
        ch = Character.from_data(data)
        _need(0 < ch.hp and 0 < len(ch.moves) <= 200, "it needs health, and up to 200 moves")
        _need(len(ch.name.strip()) > 0 and len(ch.name) <= 40, "it needs a name of up to 40 letters")
        for move in ch.moves.values():
            _typed(move)
            _need(move.total <= 3600 and max(move.hitstop, move.hitstun, move.blockstun) <= 600 and
                  min(move.damage, move.chip, move.hitstop, move.hitstun, move.blockstun, move.invuln) >= 0,
                  f"{move.name}'s numbers can't be right")
        for buttons in (ch.normals, ch.crouch_normals):
            _names([*buttons, *buttons.values()], "buttons")
        _names([c.button for c in ch.commands if c.button is not None], "buttons")
        _need(ch.throw_button is None or isinstance(ch.throw_button, str), "its throw button isn't one")
        if ch.art is not None:
            _check_art(ch.art)
        return ch
    except HearthglyphException as e:
        raise _bad(e.message) from e
    except Exception as e:                                # whatever shape it was, it wasn't a fighter's
        raise CorruptSaveError(f"not a fighter: {e}", cause=e) from e


def _check_art(art: Any) -> None:
    for name, rows in art.frames.items():
        _need(0 < len(rows) <= 200 and 0 < len(rows[0]) <= 200 and len({len(r) for r in rows}) == 1,
              f"the picture {name!r} isn't a rectangle of up to 200 × 200")
    _colours(art.palette.values())
    for costume in art.costumes.values():
        _colours(costume.values())
    if art.look is not None:
        _colours(v for v in vars(art.look).values() if not isinstance(v, (int, float)))
    for poses in [*art.states.values(), *(p for m in art.moves.values() for p in m.values())]:
        _names(poses, "pictures")
    _need(0 < art.fps <= 60, "its pictures change too often")


def check_stage(data: Any) -> Stage:
    """A stage from someone else's data (:meth:`Stage.to_data`), with every value checked.

    :raises CorruptSaveError: something in it isn't right
    """
    try:
        _plain(data, 100_000)
        st = Stage.from_data(data)
        _typed(st)
        _need(st.width <= 4000 and len(st.sky) <= 32 and len(st.layers) <= 40, "it's too big")
        _colours([*st.sky, st.floor, st.edge, st.lines])
        for layer in st.layers:
            _typed(layer)
            _colours([layer.color])
            _need(layer.size <= 500 and layer.count <= 1000 and (layer.gap == 0 or layer.gap >= 4),
                  "a layer has too much in it")
        return st
    except HearthglyphException as e:
        raise _bad(e.message) from e
    except Exception as e:
        raise CorruptSaveError(f"not a stage: {e}", cause=e) from e


# ------------------------------------------------------------------------------ parcels
class Parcels:
    """Sends things too big for one message over a :class:`~hearthglyph.term.link.Link`, in pieces.

    Things are plain data, known by a digest of what's in them, so both sides know the same thing by
    the same name. :meth:`offer` what you have. The side that wants one asks for the pieces it's missing
    (:meth:`ask`, sent every so often), the other answers (:meth:`answer`), and :meth:`take` keeps what
    comes, so a lost piece is simply asked for again. Nothing comes that wasn't asked for."""

    def __init__(self):
        self.mine: dict[str, list[str]] = {}
        self.got: dict[str, Any] = {}                     # what's arrived whole, by digest
        self.broken: dict[str, str] = {}                  # what came and couldn't be read, and why
        self.wanted = ""
        self._pieces: dict[int, str] = {}
        self._of = 0

    @staticmethod
    def _text(data: Any) -> bytes:
        return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                          allow_nan=False).encode("utf-8")

    @staticmethod
    def digest(text: bytes) -> str:
        return hashlib.sha256(text).hexdigest()[:32]

    def offer(self, data: Any) -> str:
        """Have ``data`` ready to send, and return its digest.

        :raises HearthValueError: it's too big to send
        """
        text = self._text(data)
        packed = base64.b64encode(zlib.compress(text, 9)).decode("ascii")
        pieces = [packed[i:i + _PIECE] for i in range(0, len(packed), _PIECE)]
        if len(text) > MOST_DATA or len(pieces) > MOST_PIECES:
            raise HearthValueError(f"it's too big to send ({len(text) // 1024} KB)")
        digest = self.digest(text)
        self.mine[digest] = pieces
        return digest

    def want(self, digest: str) -> None:
        """Ask for this one from now on, unless it's here or on its way."""
        if digest != self.wanted and digest not in self.got and digest not in self.broken:
            self.wanted, self._pieces, self._of = digest, {}, 0

    @property
    def progress(self) -> float:
        """How much of what's wanted has come, 0 to 1."""
        return len(self._pieces) / self._of if self._of else 0.0

    def ask(self) -> list | None:
        """What to ask the other side for: a digest and the next few pieces missing (None: nothing)."""
        if not self.wanted:
            return None
        missing = [i for i in range(self._of or 1) if i not in self._pieces]
        return [self.wanted, missing[:AT_ONCE]]

    def answer(self, asked: Any) -> list[list]:
        """The pieces for what the other side :meth:`ask`\\ s."""
        if not (isinstance(asked, list) and len(asked) == 2 and isinstance(asked[0], str) and isinstance(asked[1], list)):
            return []
        pieces = self.mine.get(asked[0], [])
        return [[asked[0], i, len(pieces), pieces[i]] for i in asked[1][:AT_ONCE]
                if type(i) is int and 0 <= i < len(pieces)]

    def take(self, piece: Any) -> bool:
        """Keep a piece that's come. True when it was news."""
        if not (isinstance(piece, list) and len(piece) == 4 and self.wanted and piece[0] == self.wanted):
            return False
        _, i, of, text = piece
        if not (type(i) is type(of) is int and 0 <= i < of <= MOST_PIECES and isinstance(text, str)
                and len(text) <= _PIECE and self._of in (0, of)) or i in self._pieces:
            return False
        self._pieces[i], self._of = text, of
        if len(self._pieces) == of:
            digest, self.wanted = self.wanted, ""
            try:
                self.got[digest] = self._open("".join(self._pieces[i] for i in range(of)), digest)
            except Exception as e:                        # bad base64, bad zip, bad JSON, or not what it said
                self.broken[digest] = str(e)
            self._pieces, self._of = {}, 0
        return True

    def _open(self, packed: str, digest: str) -> Any:
        unzip = zlib.decompressobj()
        text = unzip.decompress(base64.b64decode(packed, validate=True), MOST_DATA)    # never more than that
        if not unzip.eof or self.digest(text) != digest:
            raise ValueError("it isn't what it said it was")
        return json.loads(text)


# ----------------------------------------------------------------------------- choosing
def _version() -> str:
    from .. import __version__
    return __version__


class OnlineSelect(SelectScene):
    """Two players choosing fighters together over an open link, then fighting.

    Each chooses from their own ``roster``; the host (``me`` 0, on the left) chooses the stage too, and their
    ``lanes``, ``rounds`` and ``seconds`` count. Then an :class:`~hearthglyph.engine.netversus.OnlineVersus`
    takes its place, and comes back here when either player wants other fighters.

    :param link: an open :class:`~hearthglyph.term.link.Link`; it's closed on leaving
    :param me: 0 for the host, 1 for who joined
    :param name: this player's name
    :param back: called on leaving, instead of quitting

    ``trouble`` says in words why it can't go on, or is empty."""

    def __init__(self, link: Link, me: int, name: str = "Player", roster: Sequence[Character] | None = None,
                 stages: Sequence[Stage] | None = None, lanes: bool = False, rounds: int = 2, seconds: int | None = 99,
                 mode: str | None = None, sounds=None, replays: "str | Path | None" = None,
                 back: Callable[[], Any] | None = None, seed: int | None = None):
        if me not in (0, 1):
            raise HearthValueError("me is 0 for the host, or 1", value=me)
        self.link, self.me, self.name, self.other = link, me, clean_name(name), ""
        self.parcels = Parcels()
        self.left_out: list[str] = []                     # fighters that can't be sent, and why
        roster, self._ids = self._ready(roster or ROSTER, lambda c: c.to_data(compact=True), check_fighter)
        if not roster:
            raise HearthValueError(f"none of these fighters can play online: {self.left_out[0]}")
        stages, self._stage_ids = self._ready(stages or STAGES.values(), Stage.to_data, check_stage)
        super().__init__(roster, two=True, stages=stages or [Stage()], lanes=lanes, mode=mode, sounds=sounds,
                         back=back, seed=seed, replays=replays)
        if not stages:
            self._stage_ids = [self.parcels.offer(Stage().to_data())]
        self.rules = (rounds, seconds, lanes)
        self.turn = 0                                     # times we've chosen, so old news isn't mistaken for new
        self.trouble = ""
        self.asking = False                               # "leave?"
        self._fighters: dict[str, Character] = {}         # sent by them, once checked
        self._fresh()

    def _ready(self, things: Any, to_data: Callable, check: Callable) -> tuple[list, list[str]]:
        """What can be sent of ours, just as the other side will read it, and the digests."""
        ready, ids = [], []
        for thing in things:
            try:
                data = json.loads(Parcels._text(to_data(thing)))
                ready.append(check(data))
                ids.append(self.parcels.offer(data))
            except (HearthglyphException, ValueError, TypeError) as e:
                self.left_out.append(f"{thing.name}: {e}")
        return ready, ids

    def _fresh(self) -> None:
        self.picking = self.me
        self.chosen, self.on_stage = [False, False], False
        self.cursor[1 - self.me] = -1                     # theirs, when it's one of ours too
        self._change = 0                                  # counts our changes
        self._going: int | None = None                    # the host: starting, given their change of this number
        self._told = float("-inf")
        self._theirs: dict[str, Any] = {"r": -1, "d": "", "w": "", "c": 0, "go": None, "st": ""}
        self._their_stage: Stage | None = None
        self._left = False                                # gone on to the fight, the link handed on

    # -------------------------------------------------------------- the link
    @property
    def names(self) -> tuple[str, str]:
        other = self.other or tr("the other player")
        return (self.name, other) if self.me == 0 else (other, self.name)

    def message(self) -> dict[str, Any]:
        """Where we are in the choosing, for the other side."""
        i = self.cursor[self.me]
        msg = {"s": self.turn, "v": _version(), "n": self.name, "r": self._change, "d": self._ids[i],
               "w": self.roster[i].name, "c": self.costume[self.me], "ok": self.chosen[self.me],
               "ask": self.parcels.ask()}
        if self.me == 0:
            msg |= {"st": self._stage_ids[self.stage_i], "sw": self.stages[self.stage_i].name, "go": self._going,
                    "rules": list(self.rules)}
        return msg

    def _tell(self) -> None:
        self._told = self.clock
        self.link.send(self.message())

    def _changed(self) -> None:
        self._change += 1
        self._told = float("-inf")

    def _hear(self, msg: dict) -> None:
        if self.me == 0 and self._going is not None and "g" in msg:
            self._start()                                 # they've begun
            return
        if msg.get("s") != self.turn or type(msg["s"]) is not int:
            return
        if "p" in msg:
            if self.parcels.take(msg["p"]):
                self._arrived()
                if not self.parcels._pieces or len(self.parcels._pieces) % AT_ONCE == 0:
                    self._told = float("-inf")            # ask for the next few at once
            return
        if msg.get("v") != _version():
            self._stop(f"{clean_name(msg.get('n', ''))} has hearthglyph {str(msg.get('v'))[:12]} and you have "
                       f"{_version()}: update both")
            return
        for piece in self.parcels.answer(msg.get("ask")):
            self.link.send({"s": self.turn, "p": piece})
        new, was = self._read(msg), self._theirs
        if new is None or new["r"] < was["r"]:
            return
        self._theirs = new
        them = 1 - self.me
        self.other = clean_name(msg.get("n", ""))
        if new["ok"] and not self.chosen[them]:
            self._play("select")
        self.chosen[them], self.costume[them] = new["ok"], new["c"]
        self.cursor[them] = self._ids.index(new["d"]) if new["d"] in self._ids else -1
        if self._going is not None and new["r"] != self._going:
            self._going = None                            # they changed their mind first
        if self.me == 1:
            self.rules = new["rules"]
        self._arrived()

    def _read(self, msg: dict) -> dict[str, Any] | None:
        """Their message, if it makes sense."""
        def digest(v: Any) -> bool:
            return isinstance(v, str) and len(v) == 32

        def count(v: Any, most: int = 1 << 31) -> bool:
            return type(v) is int and 0 <= v <= most

        def words(v: Any) -> bool:
            return isinstance(v, str) and len(v) <= 40 and v.isprintable()
        new = {k: msg.get(k) for k in ("r", "d", "w", "c", "ok", "st", "sw", "go", "rules")}
        good = count(new["r"]) and digest(new["d"]) and words(new["w"]) and count(new["c"], 400) and type(new["ok"]) is bool
        if good and self.me == 1:                         # from the host
            rules = new["rules"]
            good = digest(new["st"]) and words(new["sw"]) and (new["go"] is None or count(new["go"])) and \
                isinstance(rules, list) and len(rules) == 3 and count(rules[0], 9) and rules[0] > 0 and \
                (rules[1] is None or count(rules[1], 999) and rules[1] > 0) and type(rules[2]) is bool
            new["rules"] = tuple(rules) if good else None
        return new if good else None

    def _arrived(self) -> None:
        """Make what's come usable, and ask for what's still missing."""
        new, parcels = self._theirs, self.parcels
        self.on_stage = all(self.chosen)
        wanted = []
        if new["d"] not in self._ids and new["d"] not in self._fighters:
            if new["d"] in parcels.got:
                try:
                    self._fighters[new["d"]] = check_fighter(parcels.got[new["d"]])
                except CorruptSaveError as e:
                    parcels.broken[new["d"]] = e.message
            elif self.chosen[1 - self.me]:
                wanted.append(new["d"])
        if self.me == 1:
            self._their_stage = None
            if new["st"] in self._stage_ids:
                self._their_stage = self.stages[self._stage_ids.index(new["st"])]
            elif new["st"] in parcels.got:
                try:
                    self._their_stage = check_stage(parcels.got[new["st"]])
                except CorruptSaveError as e:
                    parcels.broken[new["st"]] = e.message
            elif self.on_stage:
                wanted.append(new["st"])
        for digest, what in ((new["d"], "fighter"), (new["st"], "stage")):
            if digest in parcels.broken:
                self._stop(f"{self.names[1 - self.me]}'s {what} can't be used: {parcels.broken[digest]}")
                return
        if not wanted:
            parcels.wanted = ""
        elif parcels.wanted not in wanted:
            parcels.want(wanted[0])
        if self.me == 1 and new["go"] == self._change and self.on_stage and not wanted:
            self._start()

    def _stop(self, why: str) -> None:
        self.trouble = self.trouble or why

    def _start(self) -> None:
        """Both sides know everything: fight."""
        rounds, seconds, lanes = self.rules
        scene = OnlineVersus(self.link, self.me, self.dressed(0), self.dressed(1), self.names, rounds=rounds,
                             seconds=seconds, stage=self._stage(), lanes=lanes, mode=self.mode, sounds=self.sounds,
                             replays=self.replays, back=lambda _winner: self.leave(), choose=self._choose_again)
        self._left = True
        self.app.replace(scene)

    def _choose_again(self) -> None:
        self.turn += 1
        self._fresh()
        self.app.replace(self)

    def _stage(self) -> Stage | None:
        return self.stages[self.stage_i] if self.me == 0 else self._their_stage

    # -------------------------------------------------------------- choosing
    def fighter(self, side: int) -> Character | None:
        if self.cursor[side] >= 0:
            return self.roster[self.cursor[side]]
        return self._fighters.get(self._theirs["d"])

    def dressed(self, side: int) -> Character | None:
        if side == 1 and self._same():                    # both the same: the right one in its next costume
            kept = self.costume[1]
            self.costume[1] = (kept + 1) % (1 + len(self.costumes(1)))
            try:
                return super().dressed(1)
            finally:
                self.costume[1] = kept
        return super().dressed(side)

    def _same(self) -> bool:
        return all(self.chosen) and self._ids[self.cursor[self.me]] == self._theirs["d"] \
            and self.costume[0] == self.costume[1]

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k, me = str(ev), self.me
        keys = self.keys_for(me)
        if self.trouble or self.asking:
            if k in ("q", "enter") if self.trouble else k == "q":
                self.leave()
            elif k == "escape":
                if self.trouble:
                    self.leave()
                self.asking = False
            return True
        if self._going is not None and k != "escape":
            return True                                   # it's about to begin
        before = (self.cursor[me], self.costume[me], self.chosen[me], self.stage_i)
        action = "choose" if k == "enter" else ACTIONS_BY_KEY.get(k, "")
        if k in ("escape", "q"):
            if self.chosen[me] and self._going is None and k == "escape":
                self.act(me, "back")
            else:
                self.asking = True
        elif self.on_stage and action != "back":
            if me == 0 and k in (keys["left"], keys["right"]):
                self.stage_i = (self.stage_i + (1 if k == keys["right"] else -1)) % len(self.stages)
                self._play("blip")
            elif me == 0 and action == "choose" and self.fighter(1) is not None:
                self._going = self._theirs["r"]           # from here only they can change their mind
                self._changed()
                self._play("select")
        elif k in (keys["left"], keys["right"], keys["up"], keys["down"]):
            self.move(me, k, keys)
        elif action:
            self.act(me, action)
        else:
            return False
        if before != (self.cursor[me], self.costume[me], self.chosen[me], self.stage_i):
            self._changed()
            self._arrived()
        return True

    def act(self, side: int, action: str) -> None:
        if action == "back":
            self.chosen[side] = False
        elif action == "choose":
            if not self.chosen[side]:
                self.chosen[side] = True
                self._play("select")
        else:
            super().act(side, action)

    def keys_for(self, side: int) -> dict:
        return ONE

    def leave(self) -> None:
        self.link.close()
        super().leave()

    def on_enter(self) -> None:
        self.app.on_close(lambda: self.link.close())
        for problem in self.left_out if self.turn == 0 else ():
            self.app.toast(f"Can't play online with {problem}", "warn", 5)

    def on_exit(self) -> None:
        if not self._left:
            self.link.close()

    def update(self, dt: float) -> None:
        super().update(dt)
        for msg in self.link.poll():
            if not self._left:
                self._hear(msg)
        if self._left:
            return
        if self.link.state == "closed" and not self.trouble:
            self._stop(self.link.reason.replace("the other side", self.names[1 - self.me]))
        if self.clock - self._told >= AGAIN:
            self._tell()

    # ----------------------------------------------------------------- draw
    def heading(self) -> str:
        if self.on_stage:
            return tr("CHOOSE THE STAGE") if self.me == 0 else tr("{host} CHOOSES THE STAGE", host=self.names[0].upper())
        return super().heading()

    def label(self, side: int) -> str:
        ch = self.fighter(side)
        return f"{self.names[side]} · {ch.name if ch is not None else self._theirs['w'] or '…'}"

    def notice(self) -> str:
        """The sign along the bottom, if there's something to say."""
        other = self.names[1 - self.me]
        if self.trouble:
            return tr("{trouble} · q leaves", trouble=self.trouble)
        if self.asking:
            return tr("leave? · q leaves · esc carries on")
        if self.link.quiet > 2:
            return tr("waiting for {other}… {n} s", other=other, n=round(max(0, self.link.timeout - self.link.quiet)))
        if self.parcels.wanted:
            done = f"{self.parcels.progress:.0%}"
            if self.parcels.wanted == self._theirs["d"]:
                return tr("fetching {other}'s fighter… {done}", other=other, done=done)
            return tr("fetching {other}'s stage… {done}", other=other, done=done)
        if self._going is not None:
            return tr("here it comes…")
        if self.chosen[self.me] and not self.chosen[1 - self.me]:
            return tr("{other} is still choosing", other=other)
        return ""

    def hints(self) -> list[tuple[str, str]]:
        if self.trouble:
            return [("q", "leave")]
        if self.on_stage:
            return [("← →", "stage"), ("z", "fight"), ("x", "back")] if self.me == 0 else [("x", "back"), ("esc", "leave")]
        return [("arrows", "move"), ("z", "choose"), ("x", "back"), ("c", "costume"), ("v", "random"), ("esc", "leave")]

    def draw(self, s: Surface) -> None:
        if self.me == 1 and self._their_stage is not None:
            mine, self.stages = self.stages, [self._their_stage]      # show the one the host is on
            at, self.stage_i = self.stage_i, 0
            try:
                super().draw(s)
            finally:
                self.stages, self.stage_i = mine, at
        else:
            on, self.on_stage = self.on_stage, self.on_stage and self.me == 0
            super().draw(s)
            self.on_stage = on
        if msg := self.notice():
            msg = f" {msg} "[:s.width]
            s.text((s.width - len(msg)) // 2, s.height - 2, msg, "bold #10141c on #ffd27a")


ACTIONS_BY_KEY = {"z": "choose", "x": "back", "c": "costume", "v": "random"}


# -------------------------------------------------------------------- hosting and joining
def _saved() -> Any:
    """The player's name and the address they last joined, kept between plays."""
    from ..term.store import Settings, Store, data_dir
    start = {"name": "Player", "address": ""}
    try:
        return Settings(Store("hearthglyph", kind="online", folder=data_dir("hearthglyph") / "online"), start)
    except HearthglyphException:
        return start


class OnlineFight(Scene):
    """Host a fight or join one, then choose fighters and fight.

    :param roster: this player's fighters, and ``stages`` to host on; ``lanes`` to host with sidesteps
    :param name: this player's name (the one they used last if not given)
    :param host: start hosting at once, on ``port``
    :param join: start joining this address at once (``host`` or ``host:port``) with the ``key``; without a key,
        it waits for one to be typed
    :param command: how a player starts this game, to show beside the address (``"hearthglyph duel"``: with
        ``--join`` and ``--key`` after it)
    :param lag: milliseconds to hold up everything we send, to try the game on a slower line
    :param saved: where the name and address are kept (any mapping; the player's own file if not given)
    :param back: called on leaving, instead of quitting
    """
    animated = True
    app_keys = True
    ROWS = ("name", "host", "address", "key", "join")

    def __init__(self, roster: Sequence[Character] | None = None, stages: Sequence[Stage] | None = None,
                 lanes: bool = False, name: str | None = None, host: bool = False, join: str | None = None,
                 key: str = "", port: int = DEFAULT_PORT, command: str = "", lag: float = 0, mode: str | None = None,
                 sounds=None, replays: "str | Path | None" = None, back: Callable[[], Any] | None = None,
                 saved: Any = None, seed: int | None = None):
        self.roster, self.stages, self.lanes = roster, stages, lanes
        self.port, self.command, self.lag, self.mode = port, command, lag, mode or pixel_mode()
        self.sounds, self.replays, self.back, self.seed = sounds, replays, back, seed
        self.saved = _saved() if saved is None else saved
        self.name = TextInput(name or self.saved.get("name", "") or "Player", max_length=16)
        self.address = TextInput(join or self.saved.get("address", ""), placeholder="192.168.1.20")
        self.key = TextInput(key, placeholder="xxxx-xxxx-xxxx-xxxx")
        self.link: Link | None = None
        self.stage = "form"                               # or "hosting", "joining"
        self.status = ""                                  # what went wrong, or what's happening
        self.addresses: list[str] = []
        self.copied = False
        self.t = 0.0
        self._try = 0                                     # which attempt to join this is
        self._at_once = "host" if host else "join" if join else ""
        self.row = "key" if join and not key else "host"

    # ------------------------------------------------------------------ flow
    def on_enter(self) -> None:
        self.app.on_close(self._hang_up)
        self.app.run_in_thread(local_addresses, on_done=lambda found: setattr(self, "addresses", found),
                               on_error=lambda _e: None)
        now, self._at_once = self._at_once, ""
        if now == "host":
            self.host()
        elif now == "join" and self.key.value:
            self.join()

    def on_exit(self) -> None:
        self._hang_up()

    def _hang_up(self) -> None:
        if self.link is not None:
            self.link.close()
            self.link = None

    def _keep(self, **values: str) -> None:
        for k, v in values.items():
            try:
                self.saved[k] = v
            except HearthglyphException:                  # nowhere to keep it: never mind
                pass

    def host(self) -> None:
        """Wait for someone to join."""
        self.status = ""
        try:
            try:
                link = Link.host(self.port)
            except HearthglyphException:                  # taken: any other will do, as we show which
                link = Link.host(0)
                self.status = tr("Port {port} is busy, so it's on {other}.", port=self.port, other=link.port)
        except HearthglyphException as e:
            self.status = e.describe()
            return
        self.name.value = clean_name(self.name.value)
        self._keep(name=self.name.value)
        self._begin(link, "hosting")

    def join(self) -> None:
        """Join the fight at the address typed, with the key typed."""
        self._split()
        self.status = ""
        try:
            address, port = parse_address(self.address.value)
            if not self.key.value.strip():
                self.row = "key"
                raise HearthValueError(tr("type the key the host gave you"))
        except HearthglyphException as e:
            self.status = e.message
            return
        self.name.value = clean_name(self.name.value)
        self._keep(name=self.name.value, address=self.address.value.strip())
        self.stage = "joining"
        self._try += 1
        attempt = self._try

        def ready(link: Link) -> None:
            if self.stage == "joining" and self._try == attempt:
                self._begin(link, "joining")
            else:                                         # they gave up meanwhile
                link.close()

        def failed(e: BaseException) -> None:
            if self._try == attempt:
                self._stop(getattr(e, "message", str(e)))
        self.app.run_in_thread(Link.join, address, self.key.value, port, on_done=ready, on_error=failed)

    def _begin(self, link: Link, stage: str) -> None:
        if self.lag:
            link.spoil(self.lag, self.lag / 5)
        self.link, self.stage, self.copied = link, stage, False

    def _stop(self, why: str = "") -> None:
        """Back to the form."""
        self._hang_up()
        self._try += 1
        self.stage, self.status = "form", why

    def _opened(self) -> None:
        link, self.link = self.link, None
        self.app.replace(OnlineSelect(link, 0 if self.stage == "hosting" else 1, self.name.value, self.roster,
                                      self.stages, self.lanes, mode=self.mode, sounds=self.sounds,
                                      replays=self.replays, back=self.back, seed=self.seed))

    def leave(self) -> None:
        self._hang_up()
        if self.back is not None:
            self.back()
        else:
            self.app.quit()

    def update(self, dt: float) -> None:
        self.t += min(dt, 0.1)
        if self.link is not None:
            self.link.poll()
            if self.link.state == "open":
                self._opened()
            elif self.link.state == "closed":
                self._stop(self.link.reason)

    def invite(self) -> str:
        """What the other player needs: the address and the key."""
        return f"{self.where()} {self.link.key}" if self.link is not None else ""

    def where(self) -> str:
        """The address to join, with the port if it isn't the usual one."""
        at = next((a for a in self.addresses if not a.startswith("127.")), "127.0.0.1")
        port = self.link.port if self.link is not None else self.port
        return at if port == DEFAULT_PORT else f"{at}:{port}"

    # ----------------------------------------------------------------- input
    def _split(self) -> None:
        """An address and key pasted together go in both boxes."""
        words = self.address.value.split()
        if len(words) == 2:
            self.address.value, self.key.value = words
            self.address.cursor, self.key.cursor = len(words[0]), len(words[1])
            self.row = "join"

    def handle(self, ev) -> bool:
        k = str(ev) if isinstance(ev, Key) else ""
        if self.stage != "form":
            if k in ("escape", "q"):
                self._stop()
            elif k == "c" and self.stage == "hosting":
                self.app.copy(self.invite())
                self.copied = True
            return bool(k)
        if k == "escape":
            self.leave()
            return True
        if k in ("up", "down", "tab", "shift+tab"):
            step = 1 if k in ("down", "tab") else -1
            self.row = self.ROWS[(self.ROWS.index(self.row) + step) % len(self.ROWS)]
            return True
        if k == "enter":
            if self.row in ("name", "host"):
                self.host() if self.row == "host" else self._to("host")
            elif self.row == "address" and not self.key.value:
                self._split()
                self._to("key" if self.row == "address" else self.row)
            else:
                self.join()
            return True
        box = getattr(self, self.row) if self.row in ("name", "address", "key") else None
        if box is None or not isinstance(ev, (Key, Paste)):
            return False
        used = box.handle(ev)
        if isinstance(ev, Paste):
            self._split()
        return used

    def _to(self, row: str) -> None:
        self.row = row

    # ------------------------------------------------------------------ draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        s.fill(" ", "on #0f0b09")
        w, h = cells_size("ONLINE", mode=self.mode)
        if w <= W - 2 and h + 20 <= H:
            draw_big_cells(s, (W - w) // 2, 1, "ONLINE", colors=FIRE, mode=self.mode, wave=1.0, t=self.t)
        else:
            h = 1
            s.text((W - 6) // 2, 1, "ONLINE", "bold #ff8c42 on #0f0b09")
        width = min(76, W - 2)              # (room for the whole command: half a key is no use)
        x, y = (W - width) // 2, h + 3
        if self.stage == "form":
            self._draw_form(s, x, y, width)
            key_hints(s, H - 1, [("↑↓", "choose"), ("enter", "open"), ("esc", "back")], 1)
            return
        dots = "." * (1 + int(self.t * 2) % 3)
        if self.stage == "joining":
            s.text(x, y, (tr("Joining {address}", address=self.address.value.strip()) + dots)[:width], "bold #ffd27a on #0f0b09")
            key_hints(s, H - 1, [("esc", "stop")], 1)
            return
        s.text(x, y, tr("Waiting for someone to join") + dots, "bold #ffd27a on #0f0b09")
        lines = [(tr("address"), self.where()), (tr("key"), self.link.key if self.link is not None else "")]
        for i, (what, value) in enumerate(lines):
            s.text(x, y + 2 + i, what, "#8a8178 on #0f0b09")
            s.text(x + 10, y + 2 + i, value, "bold #f0e0c0 on #0f0b09")
        notes = [tr("Tell them both: they choose Play online on their computer, and type them in.")]
        if self.command:
            notes += [tr("Or they can run:"), f"  {self.command} --join {self.where()} --key {lines[1][1]}"]
        notes += ["", tr("That address works on your own network. From further away they need your"),
                  tr("public address, and your router has to pass on UDP port {port}.",
                     port=self.link.port if self.link is not None else self.port)]
        if self.status:
            notes += ["", self.status]
        for i, line in enumerate(notes):
            s.text(x, y + 5 + i, line[:W - x], "#a8a090 on #0f0b09")
        key_hints(s, H - 1, [("c", "copied" if self.copied else "copy both"), ("esc", "stop")], 1)

    def _draw_form(self, s: Surface, x: int, y: int, width: int) -> None:
        known("Your name", "Host a fight", "you get an address and a key to pass on", "Address", "Key", "Join a fight",
              "with what the host gave you")

        def box(row: str, at: int, what: str) -> None:
            on = self.row == row
            s.text(x, y + at, what, "bold #ffd27a on #0f0b09" if on else "#a8a090 on #0f0b09")
            widget = getattr(self, row)
            widget.focused = on
            widget.draw(s.sub(Rect(x + 12, y + at, min(width - 12, 34), 1)))

        def button(row: str, at: int, what: str, hint: str) -> None:
            on = self.row == row
            s.text(x, y + at, f" {tr(what)} ", "bold #10141c on #ffd27a" if on else "#f0e0c0 on #2a2030")
            s.text(x + 18, y + at, hint, "#8a8178 on #0f0b09")
        box("name", 0, "Your name")
        button("host", 2, "Host a fight", "you get an address and a key to pass on")
        box("address", 5, "Address")
        box("key", 6, "Key")
        button("join", 8, "Join a fight", "with what the host gave you")
        if self.status:
            s.text(x, y + 10, self.status[:s.width - x], "bold #ff8c42 on #0f0b09")


__all__ = ["AGAIN", "AT_ONCE", "MOST_DATA", "MOST_PIECES", "OnlineFight", "OnlineSelect", "Parcels", "check_fighter",
           "check_stage"]
