"""A form for a command-line tool, made from its ``argparse`` parser.

    parser = argparse.ArgumentParser(prog="backup", description="Copy a folder somewhere safe.")
    parser.add_argument("source")
    parser.add_argument("--to", required=True)
    parser.add_argument("--level", type=int, default=6, choices=range(1, 10))
    parser.add_argument("--dry-run", action="store_true")
    args = ask_args(parser)            # arguments given: parsed as usual; none: a form to fill in

Each argument becomes a field: on/off flags become checkboxes, ``choices`` a dropdown, and the
rest text boxes, filled in with their defaults and checked with the argument's own ``type``, so
the form accepts exactly what the command line would. Arguments that take several values are
typed with spaces between them (quote a value that has spaces in it).
"""
from __future__ import annotations

import argparse
import contextlib
import io
import shlex
import sys
from typing import Any, Callable, Sequence

from ..errors import HearthValueError, ValidationError
from .app import App, Scene
from .buffer import Surface
from .keys import Key
from .layout import Rect
from .theme import current as _theme
from .widgets import Checkbox, Field, Form, Select, TextInput, key_hints, panel
from .width import truncate, wrap

__all__ = ["form_for", "ArgForm", "ArgsScene", "ask_args"]

_NONE = object()                     # "leave it out", for dropdowns of optional arguments


def _flag(action: argparse.Action) -> str:
    longs = [o for o in action.option_strings if o.startswith("--")]
    return longs[0] if longs else action.option_strings[0]


def _label(action: argparse.Action) -> str:
    if not action.option_strings:
        return action.metavar if isinstance(action.metavar, str) else action.dest
    if isinstance(action, argparse._StoreFalseAction):     # --no-verify: the box is "verify", ticked
        return action.dest.replace("_", " ")
    return _flag(action).lstrip("-").replace("-", " ").replace("_", " ")


def _help(parser: argparse.ArgumentParser, action: argparse.Action) -> str:
    if not action.help or action.help == argparse.SUPPRESS:
        return ""
    try:
        return parser._get_formatter()._expand_help(action)          # fills in %(default)s and friends
    except (KeyError, TypeError, ValueError):
        return str(action.help)


def _many(action: argparse.Action) -> bool:
    return action.nargs in ("*", "+", argparse.REMAINDER) or isinstance(action.nargs, int) and action.nargs != 1 \
        or isinstance(action, argparse._AppendAction)


def _required(action: argparse.Action) -> bool:
    if action.option_strings:
        return bool(action.required)
    return action.nargs not in ("?", "*")


def _checker(parser: argparse.ArgumentParser, action: argparse.Action) -> Callable[[Any], None]:
    """A validator that converts each word with the argument's own ``type`` (and checks
    ``choices`` and how many values it takes)."""
    def check(value: Any) -> None:
        text = "" if value is None else str(value)
        if not text.strip():
            if _required(action):
                raise ValidationError("this is needed")
            return
        try:
            words = shlex.split(text) if _many(action) else [text]
        except ValueError as e:
            raise ValidationError(f"can't read that: {e}") from e
        if isinstance(action.nargs, int) and action.nargs > 1 and len(words) != action.nargs:
            raise ValidationError(f"needs exactly {action.nargs} values")
        if action.nargs == "+" and not words:
            raise ValidationError("needs at least one value")
        for w in words:
            try:
                v = action.type(w) if action.type else w
            except (argparse.ArgumentTypeError, TypeError, ValueError) as e:
                kind = getattr(action.type, "__name__", "value")
                kind = {"int": "a whole number", "float": "a number"}.get(kind, f"a {kind}")
                raise ValidationError(str(e) if isinstance(e, argparse.ArgumentTypeError) else
                                      f"{w!r} isn't {kind}") from e
            if action.choices is not None and v not in action.choices:
                raise ValidationError(f"{w!r} isn't one of the choices")
    return check


def _count_check(value: Any) -> None:
    text = str(value).strip()
    if text and not text.isdigit():
        raise ValidationError("a whole number, like 2")


def _default_text(action: argparse.Action) -> str:
    d = action.default
    if d is None or d is argparse.SUPPRESS:
        return ""
    if isinstance(d, (list, tuple)):
        return " ".join(shlex.quote(str(x)) for x in d)
    return str(d)


class ArgForm(Form):
    """A :class:`Form` made by :func:`form_for`; :meth:`argv` and :meth:`parse` turn what's
    filled in back into command-line arguments."""

    def __init__(self, parser: argparse.ArgumentParser, fields: list[Field], actions: list[argparse.Action],
                 on_submit: Callable[[argparse.Namespace], Any] | None, submit_label: str):
        self.parser = parser
        self.actions = {a.dest: a for a in actions}
        self.problem: str | None = None
        self._user_submit = on_submit
        super().__init__(fields, on_submit=self._done, submit_label=submit_label)
        self.namespace: argparse.Namespace | None = None

    def argv(self) -> list[str]:
        """The command-line arguments for what's filled in."""
        options: list[str] = []
        positionals: list[str] = []
        for f in self.fields:
            a = self.actions[f.name]
            v = f.value
            if isinstance(a, argparse._StoreFalseAction):       # checked means "leave the flag off"
                if not v:
                    options.append(_flag(a))
            elif isinstance(a, (argparse._StoreConstAction, argparse._AppendConstAction)):   # store_true too
                if v:
                    options.append(_flag(a))
            elif isinstance(a, argparse.BooleanOptionalAction):
                if bool(v) != bool(a.default):
                    plain = next(o for o in a.option_strings if not o.startswith("--no-"))
                    no = next((o for o in a.option_strings if o.startswith("--no-")), plain)
                    options.append(plain if v else no)
            elif isinstance(a, argparse._CountAction):
                n = int(v) if str(v).strip().isdigit() else 0
                options += [_flag(a)] * n
            else:
                if v is _NONE or v is None:
                    continue
                text = str(v)
                if not text.strip():
                    if a.option_strings and a.nargs == "*" and a.default:
                        options.append(_flag(a))           # emptied on purpose: no values, not the default
                    continue
                if isinstance(f.widget, Select):
                    words = [text]
                else:
                    words = shlex.split(text) if _many(a) else [text]
                if not a.option_strings:
                    positionals += words
                elif isinstance(a, argparse._AppendAction):
                    for w in words:
                        options += [_flag(a), w]
                else:
                    options += [_flag(a), *words]
        # after "--", so an option that takes any number of values can't swallow them
        return options + (["--"] + positionals if positionals else [])

    def parse(self) -> argparse.Namespace:
        """Parse :meth:`argv` with the parser.

        :raises HearthValueError: with argparse's own message if it refuses them
        """
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                return self.parser.parse_args(self.argv())
        except SystemExit as e:
            text = err.getvalue().strip().splitlines()
            msg = text[-1].split(": error: ", 1)[-1] if text else "those arguments weren't accepted"
            raise HearthValueError(msg, hint="check the fields") from e

    def _done(self, _values: dict[str, Any]) -> None:
        try:
            self.namespace = self.parse()
        except HearthValueError as e:
            self.problem = e.message
            return
        self.problem = None
        if self._user_submit:
            self._user_submit(self.namespace)


def form_for(parser: argparse.ArgumentParser, on_submit: Callable[[argparse.Namespace], Any] | None = None, *,
             submit_label: str = "Run", skip: Sequence[str] = ()) -> ArgForm:
    """A form with a field for each of ``parser``'s arguments (``on_submit`` gets the parsed
    ``Namespace``).

    :param skip: ``dest`` names to leave out (they get their defaults)
    :raises HearthValueError: for a parser with subcommands, which a single form can't show
    """
    fields: list[Field] = []
    actions: list[argparse.Action] = []
    for a in parser._actions:
        if isinstance(a, (argparse._HelpAction, argparse._VersionAction)) or a.dest in skip:
            continue
        if a.help == argparse.SUPPRESS:
            continue
        if isinstance(a, argparse._SubParsersAction):
            raise HearthValueError("a parser with subcommands can't be one form",
                                   hint="make a form for each subcommand's parser")
        label = _label(a)
        help_text = _help(parser, a)
        if isinstance(a, argparse.BooleanOptionalAction):
            widget: Any = Checkbox(help_text or label, bool(a.default))
            help_text = ""
            checks: list = []
        elif isinstance(a, (argparse._StoreTrueAction, argparse._StoreFalseAction, argparse._StoreConstAction,
                            argparse._AppendConstAction)):
            on = bool(a.default) if isinstance(a, (argparse._StoreTrueAction, argparse._StoreFalseAction)) else False
            widget = Checkbox(help_text or label, on)
            help_text = ""
            checks = []
        elif isinstance(a, argparse._CountAction):
            widget = TextInput(str(a.default or 0))
            checks = [_count_check]
        elif a.choices is not None and not _many(a):
            opts: list[tuple[str, Any]] = [(str(c), c) for c in a.choices]
            if not _required(a) and a.default is None:
                opts.insert(0, ("(none)", _NONE))
            value = a.default if a.default in a.choices else opts[0][1]
            widget = Select(opts, value)
            checks = []
        else:
            placeholder = a.metavar if isinstance(a.metavar, str) else ("values" if _many(a) else "")
            widget = TextInput(_default_text(a), placeholder=placeholder or "")
            checks = [_checker(parser, a)]
        if _required(a) and not isinstance(widget, Checkbox):
            label += " *"
        fields.append(Field(a.dest, label, widget, checks, help=help_text))
        actions.append(a)
    if not fields:
        raise HearthValueError("this parser has no arguments to fill in")
    return ArgForm(parser, fields, actions, on_submit, submit_label)


class ArgsScene(Scene):
    """A screen with a parser's form: the tool's name and description on top, the form below.
    Esc leaves without running (``result`` stays None)."""

    def __init__(self, parser: argparse.ArgumentParser, on_done: Callable[["argparse.Namespace | None"], Any] | None
                 = None, submit_label: str = "Run"):
        self.parser = parser
        self.on_done = on_done
        self.result: argparse.Namespace | None = None
        self.form = form_for(parser, self._submitted, submit_label=submit_label)
        self.form.group.focus(self.form.fields[0].widget)

    def _submitted(self, ns: argparse.Namespace) -> None:
        self.result = ns
        self._finish()

    def _finish(self) -> None:
        if self.on_done:
            self.on_done(self.result)
        else:
            self.app.quit()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev == "escape" and not any(getattr(f.widget, "open", False)
                                                             for f in self.form.fields):
            self.result = None
            self._finish()
            return True
        return self.form.handle(ev)

    def draw(self, s: Surface) -> None:
        th = _theme()
        w = min(s.width - 2, 84)
        r = Rect((s.width - w) // 2, 0, w, s.height)
        box = panel(s, r, self.parser.prog, focus=True)
        y = 0
        if self.parser.description:
            for line in wrap(self.parser.description, box.width)[:3]:
                box.text(0, y, line, th.muted)
                y += 1
            y += 1
        body = box.sub(0, y, box.width, max(1, box.height - y - 2))
        self.form.draw(body)
        if self.form.problem:
            box.text(0, box.height - 2, truncate("✖ " + self.form.problem, box.width), th.bad)
        key_hints(box, box.height - 1, [("tab", "next"), ("ctrl+s", "run"), ("esc", "cancel")])
        self.form.draw_overlays(s)


def ask_args(parser: argparse.ArgumentParser, argv: Sequence[str] | None = None, *,
             submit_label: str = "Run", force: bool = False) -> argparse.Namespace | None:
    """Parse the command line, or, when there are no arguments and this is a terminal, show a
    form to fill in instead. Returns the ``Namespace``, or None if the form was cancelled.

    :param argv: the arguments (``sys.argv[1:]`` by default)
    :param force: show the form even when arguments were given (they aren't used)
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if (args and not force) or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return parser.parse_args(args)
    scene = ArgsScene(parser, submit_label=submit_label)
    App(scene, title=parser.prog).run()
    return scene.result
