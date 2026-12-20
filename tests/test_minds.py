import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.minds_ui import GUARD_TREE, PAGES, MindsScene
from hearthglyph.engine.minds import (FAILURE, RUNNING, SUCCESS, Action, Blackboard, Choice, Condition,
                                      Consideration, Cooldown, Curve, Invert, Parallel, Random, Reasoner, Repeat,
                                      Selector, Sequence, Succeed, Timeout, Tree, Wait, build)
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key


def counter(name, log, answers):
    it = iter(answers)

    def act(bb):
        log.append(name)
        return next(it, SUCCESS)
    return Action(act, name)


def test_sequences_and_selectors():
    log = []
    seq = Sequence(counter("a", log, [SUCCESS]), counter("b", log, [RUNNING, SUCCESS]), counter("c", log, [SUCCESS]))
    t, bb = Tree(seq), Blackboard()
    assert t.tick(bb) == RUNNING and log == ["a", "b"]
    assert t.tick(bb) == SUCCESS and log == ["a", "b", "b", "c"]         # a isn't asked again
    log.clear()
    sel = Selector(counter("x", log, [FAILURE]), counter("y", log, [SUCCESS]), counter("z", log, []))
    assert Tree(sel).tick(bb) == SUCCESS and log == ["x", "y"]
    with pytest.raises(HearthValueError):
        Sequence()
    with pytest.raises(HearthValueError):
        Tree(Action(lambda bb: "maybe")).tick(bb)


def test_a_higher_branch_interrupts_and_reactive_sequences():
    bb = Blackboard(alarm=False, ok=True)
    stopped = []
    patrol = Action(lambda bb: RUNNING, "patrol", stop=lambda bb: stopped.append("patrol"))
    t = Tree(Selector(Sequence(Condition(lambda bb: bb["alarm"], "alarm?"), Action(lambda bb: RUNNING, "fight")),
                      patrol))
    t.tick(bb)
    assert t.doing() == "patrol" and [n.name for n in t.running()] == ["selector", "patrol"]
    bb["alarm"] = True
    t.tick(bb)
    assert t.doing() == "fight" and stopped == ["patrol"]
    keep = Sequence(Condition(lambda bb: bb["ok"]), Action(lambda bb: RUNNING, "go"))
    check = Sequence(Condition(lambda bb: bb["ok"]), Action(lambda bb: RUNNING, "go"), memory=False)
    a, b = Tree(keep), Tree(check)
    a.tick(bb), b.tick(bb)
    bb["ok"] = False
    assert a.tick(bb) == RUNNING and b.tick(bb) == FAILURE


def test_decorators_and_waits():
    bb = Blackboard()
    assert Tree(Invert(Condition(lambda bb: True))).tick(bb) == FAILURE
    assert Tree(Succeed(Condition(lambda bb: False))).tick(bb) == SUCCESS
    n = []
    rep = Tree(Repeat(Action(lambda bb: n.append(1) or SUCCESS), times=3))
    assert [rep.tick(bb) for _ in range(3)] == [RUNNING, RUNNING, SUCCESS] and len(n) == 3
    w = Tree(Wait(1.0))
    assert [w.tick(bb, 0.4) for _ in range(3)] == [RUNNING, RUNNING, SUCCESS]
    cd = Tree(Cooldown(Action(lambda bb: SUCCESS), 2.0))
    assert [cd.tick(bb, 0.5) for _ in range(6)] == [SUCCESS, FAILURE, FAILURE, FAILURE, SUCCESS, FAILURE]
    to = Tree(Timeout(Action(lambda bb: RUNNING), 1.0))
    assert [to.tick(bb, 0.5) for _ in range(3)] == [RUNNING, RUNNING, FAILURE]
    par = Tree(Parallel(Wait(1.0), Wait(3.0), need=1))
    assert [par.tick(bb, 0.5) for _ in range(2)] == [RUNNING, SUCCESS]
    order = set()
    for seed in range(20):
        log = []
        Tree(Random(counter("a", log, [FAILURE]), counter("b", log, [FAILURE])), seed=seed).tick(bb)
        order.add(tuple(log))
    assert order == {("a", "b"), ("b", "a")}


def test_build_from_data():
    leaves = {"hungry?": lambda bb: bb["hunger"] > 5, "eat": lambda bb: bb.update(hunger=0) or SUCCESS,
              "roam": lambda bb: RUNNING}
    t = build(["selector", ["sequence", {"name": "meal"}, "hungry?", "eat"], ["timeout", {"seconds": 2}, "roam"]],
              leaves)
    bb = Blackboard(hunger=9)
    assert t.tick(bb) == SUCCESS and bb["hunger"] == 0
    assert t.tick(bb, 1) == RUNNING and t.doing() == "roam"
    assert "meal" in t.text() and "✗ if hungry?" in t.text()
    with pytest.raises(HearthValueError):
        build(["sequence", "fly"], leaves)
    with pytest.raises(HearthValueError):
        build(["dance", "eat"], leaves)
    with pytest.raises(HearthValueError):
        build(["not", "eat", "roam"], leaves)
    names = set()

    def gather(spec):
        if isinstance(spec, str):
            names.add(spec)
        elif isinstance(spec, list):
            for part in spec[1:]:
                gather(part)
    gather(GUARD_TREE)
    assert names <= set(MindsScene().guard_leaves(MindsScene().creatures[0]))


def test_curves_and_reasoners():
    assert Curve()(0.3) == pytest.approx(0.3) and Curve(invert=True)(0.3) == pytest.approx(0.7)
    assert Curve("power", exponent=2)(0.5) == pytest.approx(0.25)
    assert Curve("step", middle=0.5)(0.49) == 0 and Curve("step")(0.5) == 1
    assert Curve("logistic")(0.5) == pytest.approx(0.5) and Curve("bell")(0.5) == 1
    assert Curve()(7) == 1 and Curve()(-2) == 0
    with pytest.raises(HearthValueError):
        Curve("wobbly")
    world = {"hunger": 0.9, "fear": 0.1}
    eat = Choice("eat", [Consideration("hunger", lambda w: w["hunger"])])
    run = Choice("run", [Consideration("fear", lambda w: w["fear"])])
    never = Choice("sing", [Consideration("zero", lambda w: 0), Consideration("one", lambda w: 1)])
    r = Reasoner([eat, run, never], stick=0.1)
    assert r.decide(world) is eat and r.scores[-1][1] == 0
    world["fear"] = 0.95                                  # a near tie keeps what it's doing
    assert r.decide(world) is eat
    world["fear"] = 1.0
    world["hunger"] = 0.5
    assert r.decide(world) is run
    two = Choice("two", [Consideration("a", lambda w: 0.8), Consideration("b", lambda w: 0.8)])
    assert two.score(world)[0] > 0.64                     # made up for having two parts
    picked = {Reasoner([eat, Choice("eat2", eat.considerations)], pick="top", seed=s).decide(world).name
              for s in range(30)}
    assert picked == {"eat", "eat2"}


def test_the_gallery():
    scene = MindsScene()
    app = App(scene, headless=(110, 26))
    app.step(dt=0)
    assert "Minds" in app.screen.front.text() and "patrol" in app.screen.front.text()
    for _ in range(30):
        app.feed(Key("."))
    app.step(dt=0)
    assert scene.turns == 30
    app.feed(Key("tab"))
    app.step(dt=0)
    assert scene.chosen == 1
    app.feed(Key("2"))
    app.step(dt=0)
    assert PAGES[scene.page] == "utility" and all(c.mind for c in scene.creatures)
    for _ in range(40):
        app.feed(Key("."))
    app.step(dt=0)
    assert "hunger" in app.screen.front.text() and scene.creatures[0].mind.current is not None
    got, _ = _scene("minds", build_parser().parse_args(["minds"]))
    assert isinstance(got, MindsScene)


def test_guards_chase_search_and_give_up():
    sc = MindsScene()
    g = sc.creatures[0]
    for o in sc.creatures[1:]:
        o.hp = 0
    seen = []
    for t in range(40):
        if t == 2:
            for c in sc.g.cells():
                if 3 <= abs(c[0] - g.at[0]) + abs(c[1] - g.at[1]) <= 5:
                    sc.you = c
                    if sc.sees(g):
                        break
        if t == 5:
            sc.you = max(sc.g.cells(), key=lambda c: abs(c[0] - g.at[0]) + abs(c[1] - g.at[1]))
        sc.turn()
        seen.append(g.said)
    assert "chase" in seen and "go where seen" in seen and "look round" in seen
    assert seen.index("chase") < seen.index("go where seen") < seen.index("look round")
    assert seen[-1] in ("walk to next room", "stand")
