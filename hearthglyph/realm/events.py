"""Events in a map: when something happens there (you step on a square, arrive, open a chest, a
flag is set, a named foe falls), something else does: a few lines are said, a wall opens,
someone leaves, a fight starts.

A map file lists them in ``"events"``::

    "events": [
      {"when": {"enter": true}, "do": {"say": "Something skitters in the dark."}},
      {"when": {"step": [14, 4, 3, 2]}, "if": {"not": {"defeated": "The Rat King"}},
       "do": [{"say": ["MINE! The lamp is MINE!"], "who": "The Rat King"}, {"shake": 0.4}]},
      {"when": {"open": [3, 6]}, "do": [{"say": "A click, somewhere."}, {"tile": "floor", "at": [9, 7]}]},
      {"when": {"flag": "lever_pulled"}, "do": {"tile": "door_open", "at": [12, 2]}}
    ]

``when`` is one of ``{"step": [x, y]}`` (or ``[x, y, width, height]`` for an area),
``{"enter": true}``, ``{"open": [x, y]}`` (a chest), ``{"flag": "name"}`` (it becomes set) and
``{"defeated": "a named foe"}``. ``if`` is a condition, as in conversations. An event happens
once unless it says ``"once": false``.

``do`` runs actions in order. Every effect a conversation has works (``set``, ``give``,
``pay``, ``quest``, ``fight`` and the rest; see :mod:`.dialogue`), and events have these too:

* ``{"say": "text"}`` or a list of lines, shown one box at a time; ``"who"`` names the speaker
  (their portrait shows if they're someone in the map)
* ``{"tile": "floor", "at": [x, y]}`` changes a square: a wall opens, a bridge appears
* ``{"remove": "name"}`` takes someone or something off the map
* ``{"teleport": [x, y]}`` moves the party within the map, ``["area", x, y]`` to another of the
  adventure's areas
* ``{"shake": 0.5}`` shakes the screen

:func:`check_events` explains anything wrong; :class:`Script` evaluates conditions and effects
outside a conversation.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .dialogue import Conversation

__all__ = ["Script", "check_events", "TRIGGERS", "ACTIONS", "event_key", "matches"]

TRIGGERS = ("step", "enter", "open", "flag", "defeated")
#: Actions only events have (the rest are conversation effects).
ACTIONS = ("say", "who", "tile", "at", "remove", "teleport", "shake")


@dataclass
class Script(Conversation):
    """A conversation with no nodes: just its conditions and effects, for events."""

    def __post_init__(self) -> None:
        self._first = False
        self.node = None


def event_key(area: str, index: int) -> str:
    """The flag that remembers an event has happened."""
    return f"event:{area}:{index}"


def matches(when: dict[str, Any], trigger: str, pos: "tuple[int, int] | None" = None) -> bool:
    """Whether an event's ``when`` is this ``trigger`` (at ``pos``, for steps and chests)."""
    if trigger not in when:
        return False
    if trigger == "step" and pos is not None:
        x, y, *size = when["step"]
        w, h = (size + [1, 1])[:2]
        return x <= pos[0] < x + w and y <= pos[1] < y + h
    if trigger == "open" and pos is not None:
        return tuple(when["open"]) == tuple(pos)
    return True


def check_events(events: Any, data: dict[str, Any]) -> list[str]:
    """Everything wrong with a map's ``events`` (``"error: ..."``/``"warning: ..."`` lines),
    against the map ``data`` they're in."""
    from .bestiary import BESTIARY
    from .dialogue import check_dialogue
    from .quests import QUESTS
    from .rpg import ITEMS
    from .shops import SHOPS
    from .tiles import TILES
    out: list[str] = []
    err = lambda m: out.append("error: " + m)       # noqa: E731
    if not isinstance(events, list):
        return ['error: "events" is a list, like [{"when": {"enter": true}, "do": {"say": "Hello."}}]']
    rows = data.get("rows") or []
    w, h = (len(rows[0]) if rows else 0), len(rows)
    tiles = set(TILES) | set(data.get("tiles") or {})
    names = {t.get("name") for t in data.get("things") or [] if isinstance(t, dict)}
    chests = {(t.get("x"), t.get("y")) for t in data.get("things") or [] if isinstance(t, dict) and t.get("type") == "chest"}

    def place(where: str, p: Any, size: bool = False) -> bool:
        n = (2, 4) if size else (2,)
        if not (isinstance(p, list) and len(p) in n and all(isinstance(v, int) and not isinstance(v, bool) for v in p)):
            err(f"{where} is [x, y]" + (" or [x, y, width, height]" if size else ""))
            return False
        if not (0 <= p[0] < w and 0 <= p[1] < h) or (len(p) == 4 and (p[2] < 1 or p[3] < 1 or p[0] + p[2] > w
                                                                         or p[1] + p[3] > h)):
            err(f"{where} {p} is off the map ({w}×{h})")
            return False
        return True

    for i, ev in enumerate(events, 1):
        where = f"event {i}"
        if not isinstance(ev, dict):
            err(f"{where} is {{\"when\": ..., \"do\": ...}}")
            continue
        for k in sorted(set(ev) - {"when", "if", "do", "once"}):
            err(f"{where}: unknown field {k!r}")
        when = ev.get("when")
        if not isinstance(when, dict) or len(when) != 1 or next(iter(when)) not in TRIGGERS:
            err(f'{where}: "when" is one of {", ".join(f"{{{t!r}: ...}}" for t in TRIGGERS)}')
        else:
            kind, v = next(iter(when.items()))
            if kind == "step":
                place(f"{where}'s step", v, size=True)
            elif kind == "open" and place(f"{where}'s chest", v) and tuple(v) not in chests:
                out.append(f"warning: {where} waits for a chest at {v[0]},{v[1]}, and there's none there")
            elif kind in ("flag", "defeated") and (not isinstance(v, str) or not v):
                err(f"{where}: {kind!r} names a flag" if kind == "flag" else f"{where}: 'defeated' names a foe")
        if "once" in ev and not isinstance(ev["once"], bool):
            err(f'{where}: "once" is true or false')
        actions = ev.get("do")
        actions = actions if isinstance(actions, list) else [actions] if actions is not None else []
        if not actions:
            err(f'{where} needs something to "do"')
        plain = []
        for a in actions:
            if not isinstance(a, dict) or not a:
                err(f"{where}: an action is like {{\"say\": \"Hello.\"}}")
                continue
            if "say" in a:
                said = a["say"]
                if not (isinstance(said, str) or (isinstance(said, list) and said and all(isinstance(x, str) for x in said))):
                    err(f"{where}: \"say\" is some text or a list of lines")
            if "who" in a and (not isinstance(a["who"], str) or ("say" not in a and "learn" not in a)):
                err(f'{where}: "who" names who says it, beside a "say" (or who learns, beside a "learn")')
            if "tile" in a:
                if a["tile"] not in tiles:
                    err(f"{where}: unknown tile {a['tile']!r}")
                if "at" not in a:
                    err(f'{where}: "tile" needs "at": [x, y]')
                else:
                    place(f"{where}'s tile", a["at"])
            elif "at" in a:
                err(f'{where}: "at" goes with "tile"')
            if "remove" in a and a["remove"] not in names:
                out.append(f"warning: {where} removes {a['remove']!r}, and nothing on the map is called that")
            if "teleport" in a:
                t = a["teleport"]
                if isinstance(t, list) and len(t) == 3 and isinstance(t[0], str):
                    if not all(isinstance(v, int) for v in t[1:]):
                        err(f'{where}: "teleport" is [x, y] or ["area", x, y]')
                elif place(f"{where}'s teleport", t) and rows and tiles and rows[t[1]][t[0]] in (data.get("legend") or {}):
                    key = data["legend"][rows[t[1]][t[0]]]
                    if key in TILES and not TILES[key].walkable:
                        err(f"{where} teleports into {key} at {t[0]},{t[1]}")
            if "shake" in a and (isinstance(a["shake"], bool) or not isinstance(a["shake"], (int, float))
                                 or not 0 <= a["shake"] <= 1):
                err(f'{where}: "shake" is from 0 to 1')
            rest = {k: v for k, v in a.items() if k not in ACTIONS or (k == "who" and "learn" in a)}
            if rest:
                plain.append(rest)
        # conditions and conversation effects: checked as a conversation would be
        tree = {"nodes": {"e": {"choices": [{"text": "x", "if": ev.get("if"), "do": plain or None}]}}}
        tree["nodes"]["e"]["choices"][0] = {k: v for k, v in tree["nodes"]["e"]["choices"][0].items() if v is not None}
        for p in check_dialogue(tree, set(ITEMS), set(QUESTS), set(SHOPS), set(BESTIARY)):
            if p.startswith("error"):
                err(f"{where}: " + p.split(": ", 2)[-1])
    return out
