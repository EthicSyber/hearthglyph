"""Minds for monsters and townsfolk: behaviour trees and utility AI.

A **behaviour tree** is a plan written as a tree. Each step of the game it is ticked from the
top; every node answers ``SUCCESS``, ``FAILURE`` or ``RUNNING`` (still at it, ask again next
step):

- :class:`Selector` tries its children in turn until one doesn't fail ("flee if hurt, else
  fight if near, else patrol");
- :class:`Sequence` runs its children in turn until one doesn't succeed ("see the player, then
  walk over, then hit");
- :class:`Parallel` runs them all at once;
- :class:`Condition` and :class:`Action` call your functions; :class:`Wait` waits;
- decorators change one child: :class:`Invert`, :class:`Succeed`, :class:`Repeat`,
  :class:`Cooldown`, :class:`Timeout`.

Your functions get a :class:`Blackboard`: a dict for the creature's memory, with ``dt`` and
``time`` kept for you. :func:`build` makes a tree from nested lists, so trees can live in data
files; :meth:`Tree.trace` says which nodes ran and what they answered.

**Utility AI** weighs choices instead: a :class:`Reasoner` scores every :class:`Choice` from
its :class:`Consideration` s (each a number from the world bent through a :class:`Curve` to
0..1, multiplied together) and picks the best, with a little loyalty to what it's already
doing so it doesn't dither. Good for creatures with needs (hungry, scared, greedy) where a fixed
order of priorities would feel wooden.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable
from typing import Sequence as Seq

from ..errors import HearthValueError

SUCCESS, FAILURE, RUNNING = "success", "failure", "running"
STATUSES = (SUCCESS, FAILURE, RUNNING)


class Blackboard(dict):
    """A creature's memory: an ordinary dict, plus ``dt`` (seconds this tick) and ``time``
    (seconds of ticks so far), kept by :meth:`Tree.tick`."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.dt = 0.0
        self.time = 0.0


# ------------------------------------------------------------------------- nodes
class Node:
    """A node of a behaviour tree. Subclasses answer :meth:`run`; :meth:`tick` records what
    they said for the trace."""
    kind = "node"

    def __init__(self, name: str | None = None):
        self.name = name or self.kind
        self.status: str | None = None          # what it answered at its last tick
        self.ticked = -1                         # the tree tick it last ran in

    @property
    def children(self) -> list["Node"]:
        return []

    def tick(self, bb: Blackboard, tree: "Tree") -> str:
        result = self.run(bb, tree)
        if result is True:
            result = SUCCESS
        elif result is False or result is None:
            result = FAILURE
        if result not in STATUSES:
            raise HearthValueError(f"{self.name} answered {result!r}", hint="answer SUCCESS, FAILURE or RUNNING")
        self.status, self.ticked = result, tree.ticks
        if result != RUNNING:
            self.finish(bb)
        return result

    def run(self, bb: Blackboard, tree: "Tree") -> str:
        raise NotImplementedError

    def finish(self, bb: Blackboard) -> None:
        """Called when it stops running (answered, or interrupted): forget work in progress."""

    def halt(self, bb: Blackboard) -> None:
        """Interrupted while running (a higher branch took over)."""
        for c in self.children:
            if c.status == RUNNING:
                c.halt(bb)
                c.status = None
        self.finish(bb)

    def walk(self, depth: int = 0):
        """Every node under this one, with its depth, top to bottom."""
        yield self, depth
        for c in self.children:
            yield from c.walk(depth + 1)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.name!r})"


class Composite(Node):
    def __init__(self, *children: Node, name: str | None = None):
        super().__init__(name)
        if not children:
            raise HearthValueError(f"a {self.kind} needs at least one child")
        self._children = list(children)
        self.at = 0

    @property
    def children(self) -> list[Node]:
        return self._children

    def finish(self, bb: Blackboard) -> None:
        self.at = 0


class Sequence(Composite):
    """Runs its children in turn; fails as soon as one fails, succeeds when all have. A child
    still running is carried on with next tick, and the ones before it aren't asked again;
    with ``memory=False`` they are, every tick, so a check at the front (``sees you?``) stops
    the rest as soon as it fails."""
    kind = "sequence"

    def __init__(self, *children: Node, memory: bool = True, name: str | None = None):
        super().__init__(*children, name=name)
        self.memory = memory

    def run(self, bb, tree):
        if not self.memory:
            self.at = 0
        while self.at < len(self._children):
            got = self._children[self.at].tick(bb, tree)
            if got != SUCCESS:
                if got == FAILURE:
                    for later in self._children[self.at + 1:]:
                        if later.status == RUNNING:
                            later.halt(bb)
                            later.status = None
                return got
            self.at += 1
        return SUCCESS


class Selector(Composite):
    """Tries its children in turn until one doesn't fail. Asked again every tick from the
    top, so a higher branch takes over as soon as it can (the one running is halted)."""
    kind = "selector"

    def run(self, bb, tree):
        for i, child in enumerate(self._children):
            got = child.tick(bb, tree)
            if got != FAILURE:
                for later in self._children[i + 1:]:          # interrupt what ran before
                    if later.status == RUNNING:
                        later.halt(bb)
                        later.status = None
                return got
        return FAILURE


class Parallel(Composite):
    """Ticks all its children every tick. Succeeds once ``need`` of them have succeeded (all,
    by default), fails once too many have failed for that."""
    kind = "parallel"

    def __init__(self, *children: Node, need: int | None = None, name: str | None = None):
        super().__init__(*children, name=name)
        self.need = len(self._children) if need is None else need
        if not 1 <= self.need <= len(self._children):
            raise HearthValueError("need is from 1 to the number of children", value=need)
        self.done: dict[int, str] = {}

    def run(self, bb, tree):
        for i, child in enumerate(self._children):
            if i not in self.done:
                got = child.tick(bb, tree)
                if got != RUNNING:
                    self.done[i] = got
        ok = sum(v == SUCCESS for v in self.done.values())
        bad = sum(v == FAILURE for v in self.done.values())
        if ok >= self.need:
            self.halt_running(bb)
            return SUCCESS
        if bad > len(self._children) - self.need:
            self.halt_running(bb)
            return FAILURE
        return RUNNING

    def halt_running(self, bb):
        for c in self._children:
            if c.status == RUNNING:
                c.halt(bb)
                c.status = None

    def finish(self, bb):
        self.done = {}


class Random(Composite):
    """Like a :class:`Selector`, but tries its children in a shuffled order (weighted by
    ``weights``), chosen afresh each time it starts."""
    kind = "random"

    def __init__(self, *children: Node, weights: "Seq[float] | None" = None, name: str | None = None):
        super().__init__(*children, name=name)
        self.weights = list(weights) if weights else [1.0] * len(self._children)
        if len(self.weights) != len(self._children) or min(self.weights) <= 0:
            raise HearthValueError("one weight above 0 for each child")
        self.order: list[int] = []

    def run(self, bb, tree):
        if not self.order:
            pool, w, order = list(range(len(self._children))), list(self.weights), []
            while pool:
                i = tree.rng.choices(range(len(pool)), w)[0]
                order.append(pool.pop(i))
                w.pop(i)
            self.order = order
        while self.at < len(self.order):
            got = self._children[self.order[self.at]].tick(bb, tree)
            if got != FAILURE:
                return got
            self.at += 1
        return FAILURE

    def finish(self, bb):
        self.at, self.order = 0, []


class Decorator(Node):
    def __init__(self, child: Node, name: str | None = None):
        super().__init__(name)
        self.child = child

    @property
    def children(self) -> list[Node]:
        return [self.child]


class Invert(Decorator):
    """Success becomes failure and failure success."""
    kind = "not"

    def run(self, bb, tree):
        got = self.child.tick(bb, tree)
        return {SUCCESS: FAILURE, FAILURE: SUCCESS}.get(got, got)


class Succeed(Decorator):
    """Always succeeds once its child is done (for steps that may fail harmlessly)."""
    kind = "succeed"

    def run(self, bb, tree):
        return RUNNING if self.child.tick(bb, tree) == RUNNING else SUCCESS


class Repeat(Decorator):
    """Runs its child ``times`` times (None: for ever), a run each tick; fails if it fails
    (unless ``until_fail``, when a failure ends it with success)."""
    kind = "repeat"

    def __init__(self, child: Node, times: int | None = None, until_fail: bool = False, name: str | None = None):
        super().__init__(child, name)
        self.times, self.until_fail, self.count = times, until_fail, 0

    def run(self, bb, tree):
        got = self.child.tick(bb, tree)
        if got == RUNNING:
            return RUNNING
        if got == FAILURE:
            return SUCCESS if self.until_fail else FAILURE
        self.count += 1
        return SUCCESS if self.times is not None and self.count >= self.times else RUNNING

    def finish(self, bb):
        self.count = 0


class Cooldown(Decorator):
    """After its child finishes (or only after it succeeds, ``after_success``), fails for
    ``seconds`` without asking it."""
    kind = "cooldown"

    def __init__(self, child: Node, seconds: float, after_success: bool = True, name: str | None = None):
        super().__init__(child, name)
        self.seconds, self.after_success, self.ready = seconds, after_success, -math.inf

    def run(self, bb, tree):
        if bb.time < self.ready:
            return FAILURE
        got = self.child.tick(bb, tree)
        if got == SUCCESS or (got == FAILURE and not self.after_success):
            self.ready = bb.time + self.seconds
        return got


class Timeout(Decorator):
    """Fails (halting its child) on the first tick after ``seconds`` have gone by with the
    child still running."""
    kind = "timeout"

    def __init__(self, child: Node, seconds: float, name: str | None = None):
        super().__init__(child, name)
        self.seconds, self.started = seconds, None

    def run(self, bb, tree):
        if self.started is None:
            self.started = bb.time - bb.dt
        if bb.time - self.started > self.seconds + 1e-9:     # its whole time used up before this tick
            self.child.halt(bb)
            self.child.status = None
            return FAILURE
        return self.child.tick(bb, tree)

    def finish(self, bb):
        self.started = None


class Condition(Node):
    """Asks ``test(bb)``: true is success, false failure."""
    kind = "if"

    def __init__(self, test: Callable[[Blackboard], Any], name: str | None = None):
        super().__init__(name or getattr(test, "__name__", "if"))
        self.test = test

    def run(self, bb, tree):
        return SUCCESS if self.test(bb) else FAILURE


class Action(Node):
    """Calls ``act(bb)``, which answers SUCCESS, FAILURE or RUNNING (True/False/None do too).
    ``stop(bb)``, if given, is called when it is interrupted while running."""
    kind = "do"

    def __init__(self, act: Callable[[Blackboard], Any], name: str | None = None,
                 stop: Callable[[Blackboard], Any] | None = None):
        super().__init__(name or getattr(act, "__name__", "do"))
        self.act, self.stop = act, stop

    def run(self, bb, tree):
        return self.act(bb)

    def halt(self, bb):
        if self.stop is not None:
            self.stop(bb)


class Wait(Node):
    """Runs for ``seconds`` (a number, or a ``(low, high)`` range picked each time), then
    succeeds. The tick it starts in counts: waiting 1 s ticked every 0.5 s takes two ticks."""
    kind = "wait"

    def __init__(self, seconds: "float | tuple[float, float]", name: str | None = None):
        super().__init__(name or "wait")
        self.seconds, self.until = seconds, None

    def run(self, bb, tree):
        if self.until is None:
            s = self.seconds
            start = bb.time - bb.dt                          # this tick's time counts
            self.until = start + (tree.rng.uniform(*s) if isinstance(s, tuple) else s)
        return SUCCESS if bb.time >= self.until else RUNNING

    def finish(self, bb):
        self.until = None


# -------------------------------------------------------------------------- tree
class Tree:
    """A behaviour tree: ``root`` ticked with a creature's :class:`Blackboard`.

    One tree belongs to one creature (nodes remember where they are); make a tree per creature
    from the same function or data (:func:`build`)."""

    def __init__(self, root: Node, seed: int | None = None):
        self.root = root
        self.ticks = 0
        self.rng = random.Random(seed)
        self.status: str | None = None

    def tick(self, bb: Blackboard, dt: float = 0.0) -> str:
        """Run the tree once; ``dt`` moves the blackboard's clock first."""
        bb.dt = dt
        bb.time += dt
        self.ticks += 1
        self.status = self.root.tick(bb, self)
        return self.status

    def reset(self, bb: Blackboard | None = None) -> None:
        """Stop whatever is running and forget the statuses."""
        for node, _ in self.root.walk():
            if node.status == RUNNING and bb is not None:
                node.halt(bb)
            node.status, node.ticked = None, -1
            node.finish(bb if bb is not None else Blackboard())

    def running(self) -> list[Node]:
        """The nodes still running after the last tick, top to bottom (the leaf last)."""
        return [n for n, _ in self.root.walk() if n.status == RUNNING and n.ticked == self.ticks]

    def doing(self) -> str:
        """The name of the leaf running now, or of the last leaf that answered."""
        run = [n for n in self.running() if not n.children]
        if run:
            return run[-1].name
        last = [n for n, _ in self.root.walk() if not n.children and n.ticked == self.ticks]
        return last[-1].name if last else ""

    def trace(self) -> list[tuple[int, Node, str | None]]:
        """``(depth, node, status)`` for every node; status is None for nodes that didn't run
        in the last tick."""
        return [(d, n, n.status if n.ticked == self.ticks else None) for n, d in self.root.walk()]

    def text(self) -> str:
        """The tree as indented lines with last tick's answers (✓ ✗ ▶)."""
        mark = {SUCCESS: "✓", FAILURE: "✗", RUNNING: "▶", None: " "}
        return "\n".join(f"{'  ' * d}{mark[s]} {n.kind if n.kind == n.name else f'{n.kind} {n.name}'}"
                         for d, n, s in self.trace())


#: The node kinds :func:`build` knows, by name.
KINDS = {"sequence": Sequence, "seq": Sequence, "selector": Selector, "select": Selector, "parallel": Parallel,
         "random": Random, "not": Invert, "succeed": Succeed, "repeat": Repeat, "cooldown": Cooldown,
         "timeout": Timeout, "wait": Wait}


def build(spec: Any, leaves: dict[str, Any], seed: int | None = None) -> Tree:
    """A tree from data: a string is a leaf named in ``leaves`` (a function named ``…?`` is a
    :class:`Condition`, anything else an :class:`Action`; a Node is used as it is); a list is
    ``[kind, options?, child, child, ...]`` with kind from :data:`KINDS` and options a dict
    (``{"need": 1}``, ``{"seconds": 2}``, ``{"times": 3}``, ``{"memory": false}``,
    ``{"name": "fight"}``)::

        build(["selector",
                 ["sequence", "hurt?", "flee"],
                 ["sequence", "sees you?", ["timeout", {"seconds": 6}, "chase"], "attack"],
                 ["sequence", "patrol", ["wait", {"seconds": 1}]]], leaves)
    """
    return Tree(_node(spec, leaves, "tree"), seed)


def _node(spec: Any, leaves: dict, where: str) -> Node:
    if isinstance(spec, Node):
        return spec
    if isinstance(spec, str):
        if spec not in leaves:
            raise HearthValueError(f"no leaf called {spec!r} (at {where})", hint="known: " + ", ".join(sorted(leaves)))
        fn = leaves[spec]
        if isinstance(fn, Node):
            return fn
        return Condition(fn, spec) if spec.endswith("?") else Action(fn, spec)
    if not isinstance(spec, (list, tuple)) or not spec or not isinstance(spec[0], str):
        raise HearthValueError(f"a node is a leaf name or [kind, ...] (at {where})", value=spec)
    kind, rest = spec[0], list(spec[1:])
    if kind not in KINDS:
        raise HearthValueError(f"no node kind {kind!r} (at {where})", hint="kinds: " + ", ".join(sorted(KINDS)))
    opts = rest.pop(0) if rest and isinstance(rest[0], dict) else {}
    cls = KINDS[kind]
    here = f"{where} › {opts.get('name', kind)}"
    try:
        if cls is Wait:
            s = opts.get("seconds", 1.0)
            return Wait(tuple(s) if isinstance(s, list) else s, opts.get("name"))
        kids = [_node(c, leaves, here) for c in rest]
        if issubclass(cls, Decorator):
            if len(kids) != 1:
                raise HearthValueError(f"a {kind} takes one child (at {where})")
            return cls(kids[0], **opts)
        return cls(*kids, **opts)
    except TypeError as e:
        raise HearthValueError(f"bad options for {kind} (at {where}): {e}") from None


# --------------------------------------------------------------------- utility AI
#: Curve shapes for :class:`Curve`.
CURVES = ("linear", "power", "logistic", "step", "bell")


@dataclass(frozen=True)
class Curve:
    """Bends a number in 0..1 into a score in 0..1.

    - ``linear``: ``slope · x + shift``;
    - ``power``: ``x ** exponent`` (above 1 cares only near the top, below 1 cares early);
    - ``logistic``: an S around ``middle`` (``steep`` how sharply);
    - ``step``: 0 below ``middle``, 1 from it;
    - ``bell``: highest at ``middle``, ``steep`` how narrow.

    ``invert`` turns it upside down (1 − score)."""
    shape: str = "linear"
    slope: float = 1.0
    shift: float = 0.0
    exponent: float = 2.0
    middle: float = 0.5
    steep: float = 10.0
    invert: bool = False

    def __post_init__(self):
        if self.shape not in CURVES:
            raise HearthValueError(f"no curve {self.shape!r}", hint="curves: " + ", ".join(CURVES))

    def __call__(self, x: float) -> float:
        x = min(1.0, max(0.0, x))
        if self.shape == "linear":
            y = self.slope * x + self.shift
        elif self.shape == "power":
            y = x ** self.exponent
        elif self.shape == "logistic":
            y = 1 / (1 + math.exp(-self.steep * (x - self.middle)))
        elif self.shape == "step":
            y = 1.0 if x >= self.middle else 0.0
        else:
            y = math.exp(-((x - self.middle) * self.steep) ** 2 / 2)
        y = min(1.0, max(0.0, y))
        return 1.0 - y if self.invert else y


@dataclass
class Consideration:
    """One thing a choice cares about: ``value(context)`` gives a number, read between ``low``
    and ``high`` as 0..1 and bent by ``curve``."""
    name: str
    value: Callable[[Any], float]
    curve: Curve = field(default_factory=Curve)
    low: float = 0.0
    high: float = 1.0

    def score(self, context: Any) -> float:
        v = self.value(context)
        span = self.high - self.low
        return self.curve((v - self.low) / span if span else 0.0)


@dataclass
class Choice:
    """Something a creature could do: scored by multiplying its considerations (any 0 rules it
    out) and its ``weight``; ``act(context)`` does it."""
    name: str
    considerations: list[Consideration] = field(default_factory=list)
    act: Callable[[Any], Any] | None = None
    weight: float = 1.0

    def score(self, context: Any) -> tuple[float, list[tuple[str, float]]]:
        """The score and each consideration's part. With more considerations the product would
        sink, so each part is made up for (Dave Mark's compensation)."""
        parts = [(c.name, c.score(context)) for c in self.considerations]
        total = self.weight
        n = len(parts)
        for _, s in parts:
            make_up = (1 - s) * (1 - 1 / n) if n else 0.0
            total *= s + make_up * s
            if total <= 0:
                return 0.0, parts
        return total, parts


class Reasoner:
    """Picks the best :class:`Choice` for a context.

    :param stick: added to the score of what it's doing now, so a near tie doesn't flip back and
        forth every tick
    :param pick: ``"best"`` always takes the top score; ``"top"`` picks at random among those
        within ``margin`` of the best, weighted by score (less predictable)
    """

    def __init__(self, choices: Iterable[Choice], stick: float = 0.1, pick: str = "best", margin: float = 0.15,
                 seed: int | None = None):
        self.choices = list(choices)
        if not self.choices:
            raise HearthValueError("a reasoner needs at least one choice")
        if pick not in ("best", "top"):
            raise HearthValueError("pick is best or top", value=pick)
        self.stick, self.pick, self.margin = stick, pick, margin
        self.rng = random.Random(seed)
        self.current: Choice | None = None
        self.scores: list[tuple[Choice, float, list[tuple[str, float]]]] = []

    def decide(self, context: Any) -> Choice:
        """Score everything (kept in ``scores``, best first) and choose."""
        scored = []
        for c in self.choices:
            s, parts = c.score(context)
            if c is self.current and s > 0:
                s += self.stick
            scored.append((c, s, parts))
        scored.sort(key=lambda t: -t[1])
        self.scores = scored
        best = scored[0]
        if self.pick == "top" and best[1] > 0:
            near = [t for t in scored if t[1] > 0 and t[1] >= best[1] - self.margin]
            best = self.rng.choices(near, [t[1] for t in near])[0]
        self.current = best[0]
        return best[0]

    def act(self, context: Any) -> Any:
        """Decide and do it (the choice's ``act``)."""
        c = self.decide(context)
        return c.act(context) if c.act is not None else None


__all__ = ["Action", "Blackboard", "CURVES", "Choice", "Composite", "Condition", "Consideration", "Cooldown",
           "Curve", "Decorator", "FAILURE", "Invert", "KINDS", "Node", "Parallel", "RUNNING", "Random", "Reasoner",
           "Repeat", "SUCCESS", "STATUSES", "Selector", "Sequence", "Succeed", "Timeout", "Tree", "Wait", "build"]
