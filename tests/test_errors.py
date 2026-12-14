import pytest

from hearthglyph import errors as E
from hearthglyph.cards import REGISTRY, Card, cards
from hearthglyph.cards.card import Pile
from hearthglyph.term import App, Color, Key, Scene, Style, Terminal
from hearthglyph.term.layout import _solve


def all_exception_classes():
    out, todo = [], [E.HearthglyphException]
    while todo:
        c = todo.pop()
        out.append(c)
        todo.extend(c.__subclasses__())
    return out


def test_single_inheritance_only():
    std = (ValueError, TypeError, KeyError, IndexError, LookupError, AttributeError, RuntimeError, OSError)
    for cls in all_exception_classes():
        assert len(cls.__bases__) == 1, cls
        assert not issubclass(cls, std), f"{cls.__name__} must not inherit a standard error"
        assert issubclass(cls, E.HearthglyphException)


def test_every_standard_kind_has_a_counterpart():
    for std, hearth in [(ValueError, E.HearthValueError), (TypeError, E.HearthTypeError),
                        (KeyError, E.HearthKeyError), (IndexError, E.HearthIndexError),
                        (AttributeError, E.HearthAttributeError), (RuntimeError, E.HearthRuntimeError),
                        (OSError, E.HearthOSError), (NotImplementedError, E.HearthNotImplementedError),
                        (TimeoutError, E.HearthTimeoutError), (LookupError, E.HearthLookupError)]:
        err = E.translate(std("boom"))
        assert type(err) is hearth and isinstance(err.cause, std)


def test_converting_wraps_and_keeps_cause():
    with pytest.raises(E.HearthKeyError) as info:
        with E.converting("lookup failed", where="test"):
            {}["missing"]
    assert isinstance(info.value.cause, KeyError) and info.value.context["where"] == "test"
    assert isinstance(info.value.root_cause, KeyError)


def test_group_is_composite():
    inner = E.HearthErrorGroup("inner", [E.ColorError("a"), E.ValidationError("b", field="x")])
    outer = E.HearthErrorGroup("outer", [inner, E.HearthIndexError("c")])
    assert len(outer) == 3 and [type(e).__name__ for e in outer.leaves()] == ["ColorError", "ValidationError",
                                                                             "HearthIndexError"]
    assert list(outer.by_field()) == ["", "x"]
    assert len(outer.subgroup(E.HearthValueError)) == 2


def test_collector_raises_all_at_once():
    with pytest.raises(E.HearthErrorGroup) as info:
        with E.ErrorCollector("bad") as c:
            for name in ("a", "b"):
                with c.check(name):
                    raise E.ValidationError(f"{name} is wrong")
            with c.check("c"):
                int("x")  # a standard error is translated and collected too
    errs = list(info.value.leaves())
    assert [e.field for e in errs[:2]] == ["a", "b"] and isinstance(errs[2], E.HearthValueError)


def test_library_raises_hearth_errors():
    with pytest.raises(E.ColorError):
        Color.parse("not-a-colour")
    with pytest.raises(E.StyleError):
        Style.parse("bold sparkly")
    with pytest.raises(E.KeySpecError):
        Key.parse("hyper+x")
    with pytest.raises(E.LayoutError):
        _solve(10, (-1,), 0)
    with pytest.raises(E.HearthValueError):
        Card.parse("Zz")
    with pytest.raises(E.HearthIndexError):
        Pile("empty").pop()
    with pytest.raises(E.HearthKeyError):
        Pile("p", cards("As")).remove(cards("Kd")[0])
    with pytest.raises(E.RegistryError) as info:
        REGISTRY["blakjack"]
    assert "blackjack" in str(info.value)          # did-you-mean suggestion
    with pytest.raises(E.HearthAttributeError):
        Terminal(force_styling=True).bold_sparkly
    assert not hasattr(Terminal(), "_private_thing")  # Python's protocol still works


def test_illegal_card_action():
    from hearthglyph.cards.game import Action
    g = REGISTRY["blackjack"]
    st = g.new_game(seed=1)
    with pytest.raises(E.IllegalActionError):
        g.play(st, Action("hit", "Hit"))  # can't hit before betting
    g.play(st, g.actions(st)[0])
    with pytest.raises(E.HearthTypeError):
        g.play(st, "hit")


def test_app_validation_and_policies():
    with pytest.raises(E.HearthValueError):
        App(fps=0, headless=(10, 5))
    with pytest.raises(E.HearthTypeError):
        App(headless=(10, 5)).push("not a scene")

    class Boom(Scene):
        def handle(self, ev):
            raise ZeroDivisionError("nope")

    app = App(Boom(), headless=(40, 10))
    app.feed("x")
    with pytest.raises(E.SceneError) as info:
        app.step()
    assert isinstance(info.value.cause, ZeroDivisionError) and info.value.context["phase"] == "handle"

    app = App(Boom(), headless=(40, 10), on_error="dialog")
    app.feed("x")
    out = app.step()
    assert "Something went wrong" in out and len(app.errors) == 1

    with pytest.raises(E.StateError):
        App(Boom(), headless=(10, 5)).run()


def test_run_without_terminal():
    import io
    app = App(Scene(), term=Terminal(stream=io.StringIO(), infile=io.StringIO()))
    with pytest.raises(E.NotATerminalError):
        app.run()
