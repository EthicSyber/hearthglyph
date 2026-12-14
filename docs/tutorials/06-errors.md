# 6. Errors

**You'll build** a short script that walks through how hearthglyph reports problems, and how to
use the same machinery for your own code.
**Finished code:** [`examples/t06_errors.py`](../../examples/t06_errors.py)

## One family, single inheritance

Every error hearthglyph raises derives from `HearthglyphException`. Each kind of standard error
has a counterpart, and more specific errors refine those:

```
HearthglyphException
├── HearthValueError ── ColorError, StyleError, KeySpecError, LayoutError, ValidationError
├── HearthTypeError
├── HearthAttributeError
├── HearthLookupError ── HearthKeyError ── RegistryError
│                     └─ HearthIndexError
├── HearthRuntimeError ── StateError ── IllegalActionError
│                      ├─ CancelledError, RenderError, SceneError
├── HearthNotImplementedError
├── HearthOSError ── TerminalError ── NotATerminalError
├── HearthTimeoutError
└── HearthErrorGroup        (composite: holds other errors)
```

Every class has exactly one parent, and **none of them inherit from the built-in exceptions**. So
`except ValueError` does *not* catch `HearthValueError`. Catch the hearthglyph class you mean:

```python
from hearthglyph.errors import HearthglyphException, HearthValueError
from hearthglyph.term import Style

try:
    Style.parse("bold sparkly")
except HearthValueError as err:          # catches StyleError, ColorError, ValidationError...
    print(err)

try:
    ...
except HearthglyphException:             # catches anything hearthglyph raises
    ...
```

## What an error carries

Instead of inheriting extra behaviour, errors **carry** information:

| Attribute | What it holds |
|---|---|
| `message` | what went wrong |
| `hint` | how to fix it (printed after the message) |
| `context` | a dict of details: the offending value, the field, a path… |
| `field` | the form field or option it concerns (stored in `context`) |
| `cause` | the exception that caused this one, if it wraps another |
| `root_cause` | follows `cause` all the way down |

`err.describe()` prints all of it:

```python
try:
    Style.parse("on mauvish")
except HearthglyphException as err:
    print(err.describe())
# StyleError: unknown background 'mauvish' in 'on mauvish'
#   value: 'on mauvish'
#   caused by ColorError: unknown color: 'mauvish' (hint: use a name like 'red', ...)
```

Lookups in registries (games, tiles, items, themes…) suggest what you probably meant:

```python
REGISTRY["blakjack"]
# RegistryError: unknown card game 'blakjack' (hint: did you mean 'blackjack'?)
```

## Many errors at once

`HearthErrorGroup` is a **composite**: an error that contains other errors, which may themselves
be groups. `ErrorCollector` fills one while you run several checks, then raises it at the end if
anything failed:

```python
from hearthglyph.errors import ErrorCollector, ValidationError
from hearthglyph.term import Color


def check_settings(settings: dict) -> None:
    with ErrorCollector("settings are invalid") as errors:
        with errors.check("port"):
            if not 1 <= int(settings["port"]) <= 65535:
                raise ValidationError("must be 1-65535")
        with errors.check("colour"):
            Color.parse(settings["colour"])
        with errors.check("name"):
            if not settings["name"]:
                raise ValidationError("can't be empty")
```

Each `check()` catches whatever is raised inside it, translates standard exceptions (the `int("x")`
above becomes a `HearthValueError`), tags it with the field and collects it. Using the group:

```python
try:
    check_settings({"port": "x", "colour": "mauvish", "name": ""})
except HearthErrorGroup as group:
    print(len(group))                        # 3: counts every leaf, at any depth
    for field, errors in group.by_field().items():
        ...
    values = group.subgroup(HearthValueError)
```

Forms use exactly this to report every invalid field together.

## Converting at your boundaries

Your own code calls libraries that raise standard exceptions. Convert them where they enter your
code, so everything above that point deals with one family:

```python
from hearthglyph.errors import converting, converts, translate


def load_config(data: dict) -> int:
    with converting("config is missing 'port'", source="settings.toml"):
        return data["port"]                 # KeyError -> HearthKeyError (cause kept)


@converts                                    # the same, for a whole function
def read_port(path):
    return int(open(path).read())


translate(ValueError("bad"))                 # -> HearthValueError, with .cause set
```

## Your own errors

Subclass the **one** hearthglyph class that fits, and give it a default message:

```python
from hearthglyph.errors import HearthValueError


class SaveFileError(HearthValueError):
    """The save file is damaged."""
    default_message = "the save file is damaged"


raise SaveFileError(hint="delete it to start fresh", path="~/.game/save.json")
```

Keyword arguments other than `cause` and `hint` go into `context`.

## Errors inside apps

If a scene raises, the app's `on_error` policy decides what happens:

| `App(..., on_error=...)` | Behaviour |
|---|---|
| `"raise"` (default) | restore the terminal, then raise `SceneError` (`cause` = your exception; `context` names the scene and phase) |
| `"dialog"` | show the error in a dialog and keep running; a scene that fails while drawing is closed |
| `"log"` | write it to `log_file` and keep running |

`App(debug=True)` adds an F12 overlay that includes the error count and the latest error.

**Next:** [Your own card game](07-card-game.md).
