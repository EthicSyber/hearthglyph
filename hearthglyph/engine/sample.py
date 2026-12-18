"""A ready-made character for trying the engine: Kindle as a runner, with a sword and a helmet as
layers, clips for idle, running, jumping, falling, attacking and getting hurt, and the rules that
choose between them. Templates, tutorials and tests start from it::

    from hearthglyph.engine.sample import kindle

    hero = world.spawn(Position(2, 4), Box(4, 3), Body(), Velocity(), kindle(), Health(10))
    hero[Animation].trigger("attack")         # a swing, with a "hit" event on the second frame
    hero[Animation].unequip("helmet")

Kindle is 4 cells wide and 3 tall (4 × 6 pixels): give the entity a ``Box(4, 3)``.
"""
from __future__ import annotations

from typing import Any, Callable

from ..term.motion import Clip
from .animation import Animation, Look, Transition, recolor

PALETTE = {"H": "#ffcf5a", "h": "#ff8c42", "F": "#f0c090", "e": "#3a1a10", "B": "#d8501c", "b": "#a83a14",
           "A": "#f0c090", "L": "#6a4a3a"}

# Frames: 0-1 idle, 2-5 run, 6 jump, 7 fall, 8-10 attack, 11 hurt.
BODY = [
    [".HH.", ".Fe.", "ABBA", ".bB.", ".LL.", ".LL."],
    [".Hh.", ".Fe.", "ABBA", ".bB.", ".LL.", ".LL."],
    [".HH.", ".Fe.", "ABB.", ".bBA", ".L.L", "L..."],
    [".hH.", ".Fe.", ".BBA", "AbB.", ".LL.", ".LL."],
    [".HH.", ".Fe.", "ABB.", ".bBA", "L.L.", "...L"],
    [".Hh.", ".Fe.", ".BBA", "AbB.", ".LL.", ".LL."],
    ["AHhA", ".Fe.", ".BB.", ".bB.", "L..L", "...."],
    ["....", ".hH.", "AFeA", ".BB.", ".bB.", "L..L"],
    [".HH.", ".Fe.", "ABB.", ".bBA", ".LL.", "L..L"],
    ["..HH", "..Fe", ".BBA", ".bB.", ".LL.", "L..L"],
    [".HH.", ".Fe.", "ABBA", ".bB.", ".LL.", "L..L"],
    ["HH..", "eF..", "BBA.", "bB..", "L.L.", "...."],
]

SWORD_PALETTE = {"S": "#d8e0f0", "G": "#a07020"}
SWORD = [["....", "....", "....", "...G", "...S", "...S"]] * 8 + [
    ["...S", "...S", "...G", "....", "....", "...."],      # raised
    ["....", "....", "...G", "SSSS", "....", "...."],      # the swing: the hit lands here
    ["....", "....", "....", "...G", "...S", "...S"],
    ["....", "....", "....", "....", "...G", "...S"],      # knocked aside when hurt
]

HELMET_PALETTE = {"M": "#9aa4b0", "m": "#6a7480"}
HELMET = [["MMmM", "....", "....", "....", "....", "...."]] * 7 + [
    ["....", "MMmM", "....", "....", "....", "...."],      # falling: the head is lower
    ["MMmM", "....", "....", "....", "....", "...."],
    ["..MM", "....", "....", "....", "....", "...."],
    ["MMmM", "....", "....", "....", "....", "...."],
    ["MM..", "....", "....", "....", "....", "...."],
]


def clips() -> dict[str, Clip]:
    """The clips: frame numbers into the sheets above, with ``step`` and ``hit`` events."""
    return {
        "idle": Clip([0, 1], fps=2),
        "run": Clip([2, 3, 4, 5], fps=10, events={0: "step", 2: "step"}),
        "jump": Clip([6]),
        "fall": Clip([7]),
        "attack": Clip([8, 9, 10], fps=12, loop=False, events={1: "hit"}, next="idle", priority=1),
        "hurt": Clip([11, 11, 11], fps=8, loop=False, next="idle", priority=2),
    }


def rules() -> list[Transition]:
    """Getting hurt beats everything; an attack on request; then jumping, falling, running and
    standing by what the body is doing."""
    return [
        Transition("hurt", trigger="hurt", force=True),
        Transition("attack", trigger="attack"),
        Transition("jump", {"ground": False, "vy<": 0}),
        Transition("fall", {"ground": False, "vy>=": 0}),
        Transition("run", {"ground": True, "speed>": 0.5}),
        Transition("idle", {"ground": True, "speed<=": 0.5}),
    ]


def kindle(tunic: str | None = None, sword: bool = True, helmet: bool = True,
           on_event: Callable[[Any, str], Any] | None = None) -> Animation:
    """Kindle's animation: body, then sword and helmet layers. ``tunic`` recolours the tunic
    (``"#3050c0"`` for a blue second player)."""
    palette = PALETTE if tunic is None else recolor(PALETTE, {"#d8501c": tunic, "#a83a14": tunic})
    layers = [Look(BODY, palette, name="body")]
    if sword:
        layers.append(sword_look())
    if helmet:
        layers.append(helmet_look())
    return Animation(clips(), layers=layers, transitions=rules(), on_event=on_event)


def sword_look() -> Look:
    return Look(SWORD, SWORD_PALETTE, name="sword", dx=1)


def helmet_look() -> Look:
    return Look(HELMET, HELMET_PALETTE, name="helmet")
