"""hearthglyph's exception hierarchy.

Every error raised by hearthglyph derives from :class:`HearthglyphException`,
using **single inheritance only**. Each standard-library error kind has its own
hearthglyph counterpart (``HearthValueError``, ``HearthKeyError``, ...), and
specific errors refine those::

    HearthglyphException
    ├── HearthValueError
    │   ├── ColorError, StyleError, KeySpecError, LayoutError
    │   └── ValidationError
    ├── HearthTypeError
    ├── HearthAttributeError
    ├── HearthLookupError
    │   ├── HearthKeyError
    │   │   └── RegistryError
    │   └── HearthIndexError
    ├── HearthRuntimeError
    │   ├── StateError
    │   │   └── IllegalActionError
    │   ├── CancelledError
    │   ├── RenderError
    │   └── SceneError
    ├── HearthNotImplementedError
    ├── HearthOSError
    │   ├── TerminalError
    │   │   └── NotATerminalError
    │   └── StorageError
    │       ├── CorruptSaveError
    │       └── SaveVersionError
    ├── HearthTimeoutError
    └── HearthErrorGroup            (composite: holds many errors)

Because nothing multiply-inherits, ``except ValueError`` does *not* catch
hearthglyph errors. Catch ``HearthValueError`` (or ``HearthglyphException`` for
everything).

Composition happens in two ways:

* **wrapping** - every exception can carry the original error that caused it
  (``err.cause``), plus a ``hint`` and a ``context`` dict.
  :func:`translate` and :func:`converting` turn standard exceptions into
  hearthglyph ones at API boundaries, keeping the original inside.
* **grouping** - :class:`HearthErrorGroup` is a composite of other hearthglyph
  errors (which may themselves be groups), used where many problems are
  collected before reporting, such as form validation.
"""
from __future__ import annotations

import difflib
import functools
from contextlib import contextmanager
from typing import Any, Callable, Iterable, Iterator, TypeVar

__all__ = [
    "HearthglyphException", "HearthValueError", "ColorError", "StyleError", "KeySpecError", "LayoutError",
    "ValidationError", "HearthTypeError", "HearthAttributeError", "HearthLookupError", "HearthKeyError",
    "RegistryError", "HearthIndexError", "HearthRuntimeError", "StateError", "IllegalActionError",
    "CancelledError", "RenderError", "SceneError", "HearthNotImplementedError", "HearthOSError", "TerminalError", "NotATerminalError",
    "StorageError", "CorruptSaveError", "SaveVersionError",
    "HearthTimeoutError", "HearthErrorGroup", "translate", "converting", "converts", "Registry",
    "ErrorCollector",
]


class HearthglyphException(Exception):
    """Root of every hearthglyph error.

    :param message: what went wrong
    :param cause: the underlying exception, if this one wraps another
    :param hint: a suggestion for fixing it, shown after the message
    :param context: extra details (offending value, field name, ...)
    """

    default_message = "hearthglyph error"

    def __init__(self, message: str | None = None, *, cause: BaseException | None = None,
                 hint: str | None = None, **context: Any):
        self.message = message or self.default_message
        self.cause = cause
        self.hint = hint
        self.context = context
        super().__init__(self.message)
        if cause is not None:
            self.__cause__ = cause

    def __str__(self) -> str:
        text = self.message
        if self.hint:
            text += f" (hint: {self.hint})"
        return text

    def __repr__(self) -> str:
        extra = "".join(f", {k}={v!r}" for k, v in self.context.items())
        return f"{type(self).__name__}({self.message!r}{extra})"

    @property
    def field(self) -> str | None:
        """Which field or option this error is about (stored in ``context``), if any."""
        return self.context.get("field")

    @field.setter
    def field(self, value: str | None) -> None:
        if value is None:
            self.context.pop("field", None)
        else:
            self.context["field"] = value

    def with_context(self, **context: Any) -> "HearthglyphException":
        """Add context entries and return the error (handy when re-raising)."""
        self.context.update(context)
        return self

    @property
    def root_cause(self) -> BaseException:
        """Follow wrapped causes down to the original error."""
        err: BaseException = self
        while isinstance(err, HearthglyphException) and err.cause is not None:
            err = err.cause
        return err

    def describe(self) -> str:
        """Multi-line report: message, hint, context and the wrapped cause."""
        lines = [f"{type(self).__name__}: {self.message}"]
        if self.hint:
            lines.append(f"  hint: {self.hint}")
        for k, v in self.context.items():
            lines.append(f"  {k}: {v!r}")
        if self.cause is not None:
            lines.append(f"  caused by {type(self.cause).__name__}: {self.cause}")
        return "\n".join(lines)


# ----------------------------------------------------------------- values
class HearthValueError(HearthglyphException):
    """A value has the right type but is unacceptable."""
    default_message = "invalid value"


class ColorError(HearthValueError):
    """A colour spec could not be understood."""
    default_message = "invalid colour"


class StyleError(HearthValueError):
    """A style spec (e.g. ``"bold red on blue"``) could not be understood."""
    default_message = "invalid style"


class KeySpecError(HearthValueError):
    """A key spec (e.g. ``"ctrl+s"``) could not be understood."""
    default_message = "invalid key specification"


class LayoutError(HearthValueError):
    """A layout size or split is invalid."""
    default_message = "invalid layout"


class ValidationError(HearthValueError):
    """A single failed validation. ``field`` names what failed (form fields, options)."""
    default_message = "validation failed"

    def __init__(self, message: str | None = None, *, field: str | None = None, value: Any = None, **kw: Any):
        super().__init__(message, **kw)
        if field is not None:
            self.field = field
        self.value = value

    def __str__(self) -> str:
        text = super().__str__()
        return f"{self.field}: {text}" if self.field else text


# ------------------------------------------------------------------ types
class HearthTypeError(HearthglyphException):
    """A value has the wrong type."""
    default_message = "wrong type"


class HearthAttributeError(HearthglyphException):
    """A public attribute does not exist."""
    default_message = "no such attribute"


# ---------------------------------------------------------------- lookups
class HearthLookupError(HearthglyphException):
    """Base for failed lookups by key or position."""
    default_message = "lookup failed"


class HearthKeyError(HearthLookupError):
    """Something looked up by key or name does not exist."""
    default_message = "no such key"

    def __init__(self, message: str | None = None, *, key: Any = None, **kw: Any):
        super().__init__(message, **kw)
        self.key = key
        if key is not None:
            self.context.setdefault("key", key)


class RegistryError(HearthKeyError):
    """Unknown name in a registry (games, tiles, items, themes, ...)."""
    default_message = "not registered"


class HearthIndexError(HearthLookupError):
    """A position is out of range (or a pile is empty)."""
    default_message = "index out of range"


# ---------------------------------------------------------------- runtime
class HearthRuntimeError(HearthglyphException):
    """An operation failed while running."""
    default_message = "runtime error"


class StateError(HearthRuntimeError):
    """An operation that isn't valid in the current state (game over, app not running...)."""
    default_message = "invalid state"


class IllegalActionError(StateError):
    """A card-game action that isn't legal right now."""
    default_message = "illegal action"


class CancelledError(HearthRuntimeError):
    """The user cancelled an interactive prompt (escape)."""
    default_message = "cancelled"


class RenderError(HearthRuntimeError):
    """Writing a frame to the terminal failed."""
    default_message = "rendering failed"


class SceneError(HearthRuntimeError):
    """An exception escaped a scene callback. The original is ``.cause``;
    ``context`` says which scene and which phase (handle / update / draw)."""
    default_message = "a scene raised an error"


class HearthNotImplementedError(HearthglyphException):
    """A feature is not implemented."""
    default_message = "not implemented"


# --------------------------------------------------------------------- OS
class HearthOSError(HearthglyphException):
    """An operating-system level failure."""
    default_message = "operating system error"


class TerminalError(HearthOSError):
    """The terminal could not be configured or read."""
    default_message = "terminal error"


class NotATerminalError(TerminalError):
    """Interactive use was requested but stdin/stdout is not a terminal."""
    default_message = "this needs an interactive terminal"


class StorageError(HearthOSError):
    """Saved data could not be read or written."""
    default_message = "storage error"


class CorruptSaveError(StorageError):
    """A saved file is damaged (and no good backup was found)."""
    default_message = "the saved data is damaged"


class SaveVersionError(StorageError):
    """A saved file is from a newer version, or no migration leads from its version."""
    default_message = "the saved data is from an unsupported version"


class HearthTimeoutError(HearthglyphException):
    """An operation took too long."""
    default_message = "timed out"


# -------------------------------------------------------------- composite
class HearthErrorGroup(HearthglyphException):
    """A composite error holding other hearthglyph errors (possibly nested groups).

    Iterating yields the direct children; :meth:`leaves` yields every non-group
    error at any depth. ``len(group)`` counts leaves.
    """
    default_message = "multiple errors"

    def __init__(self, message: str | None = None, errors: Iterable[HearthglyphException] = (), **kw: Any):
        self.errors: list[HearthglyphException] = []
        for e in errors:
            self.add(e)
        super().__init__(message, **kw)

    def add(self, error: BaseException) -> "HearthErrorGroup":
        """Add an error (standard exceptions are translated first). Returns the group."""
        self.errors.append(error if isinstance(error, HearthglyphException) else translate(error))
        return self

    def __iter__(self) -> Iterator[HearthglyphException]:
        return iter(self.errors)

    def __len__(self) -> int:
        return sum(1 for _ in self.leaves())

    def __bool__(self) -> bool:
        return bool(self.errors)

    def leaves(self) -> Iterator[HearthglyphException]:
        """Yield every non-group error, at any depth."""
        for e in self.errors:
            if isinstance(e, HearthErrorGroup):
                yield from e.leaves()
            else:
                yield e

    def by_field(self) -> dict[str, list[HearthglyphException]]:
        """Leaf errors grouped by their ``field`` (``""`` when unset)."""
        out: dict[str, list[HearthglyphException]] = {}
        for e in self.leaves():
            out.setdefault(e.field or "", []).append(e)
        return out

    def subgroup(self, kind: type) -> "HearthErrorGroup":
        """A new group with only the leaves of the given exception type."""
        return HearthErrorGroup(self.message, [e for e in self.leaves() if isinstance(e, kind)])

    def __str__(self) -> str:
        n = len(self)
        head = f"{self.message} ({n} error{'s' if n != 1 else ''})"
        return head + "".join(f"\n  - {e}" for e in self.leaves())

    def raise_if_any(self) -> None:
        """Raise this group if it holds at least one error."""
        if self.errors:
            raise self


class ErrorCollector:
    """Collect errors from many checks, then raise them together::

        with ErrorCollector("form is invalid") as errors:
            for field in fields:
                with errors.check(field.name):
                    field.validate()
        # raises HearthErrorGroup if anything failed
    """

    def __init__(self, message: str = "multiple errors"):
        self.group = HearthErrorGroup(message)

    @contextmanager
    def check(self, field: str | None = None) -> Iterator[None]:
        """Context manager: collect any error raised inside, tagged with ``field``."""
        try:
            yield
        except HearthglyphException as e:
            if field is not None and e.field is None:
                e.field = field
            self.group.add(e)
        except Exception as e:  # noqa: BLE001 - translated and collected
            self.group.add(translate(e).with_context(field=field) if field else translate(e))

    def add(self, error: BaseException) -> None:
        """Collect an error directly."""
        self.group.add(error)

    def __enter__(self) -> "ErrorCollector":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc is not None and not isinstance(exc, HearthglyphException):
            return False
        self.group.raise_if_any()
        return False


# ----------------------------------------------------------- translation
_STANDARD: list[tuple[type[BaseException], type[HearthglyphException]]] = [
    (KeyError, HearthKeyError),
    (IndexError, HearthIndexError),
    (LookupError, HearthLookupError),
    (NotImplementedError, HearthNotImplementedError),
    (TimeoutError, HearthTimeoutError),
    (OSError, HearthOSError),
    (ValueError, HearthValueError),
    (TypeError, HearthTypeError),
    (AttributeError, HearthAttributeError),
    (RuntimeError, HearthRuntimeError),
]


def translate(exc: BaseException, message: str | None = None) -> HearthglyphException:
    """Wrap a standard exception in the matching hearthglyph exception.

    hearthglyph exceptions pass through unchanged. The original is kept as
    ``.cause`` (composition, not inheritance)."""
    if isinstance(exc, HearthglyphException):
        return exc
    for std, hearth in _STANDARD:
        if isinstance(exc, std):
            text = message or (str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)) \
                   or type(exc).__name__
            return hearth(text, cause=exc)
    return HearthglyphException(message or f"{type(exc).__name__}: {exc}", cause=exc)


@contextmanager
def converting(message: str | None = None, **context: Any) -> Iterator[None]:
    """Translate standard exceptions raised inside the block into hearthglyph ones."""
    try:
        yield
    except HearthglyphException:
        raise
    except (KeyboardInterrupt, SystemExit, GeneratorExit):
        raise
    except Exception as exc:  # noqa: BLE001
        raise translate(exc, message).with_context(**context) from exc


F = TypeVar("F", bound=Callable[..., Any])


def converts(fn: F) -> F:
    """Decorator form of :func:`converting` for public entry points."""
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with converting():
            return fn(*args, **kwargs)
    return wrapper  # type: ignore[return-value]


# --------------------------------------------------------------- registry
V = TypeVar("V")


class Registry(dict):
    """A dict for named things (games, tiles, themes...). Unknown names raise
    :class:`RegistryError` with "did you mean" suggestions."""

    def __init__(self, kind: str, *args: Any, **kw: Any):
        super().__init__(*args, **kw)
        self.kind = kind

    def __missing__(self, key: Any):
        close = difflib.get_close_matches(str(key), [str(k) for k in self.keys()], n=3, cutoff=0.5)
        hint = f"did you mean {', '.join(repr(c) for c in close)}?" if close else \
            (f"known: {', '.join(map(str, list(self.keys())[:8]))}{'…' if len(self) > 8 else ''}" if self
             else f"no {self.kind}s are registered yet")
        raise RegistryError(f"unknown {self.kind} {key!r}", key=key, hint=hint)

    def register(self, key: Any, value: V, replace: bool = True) -> V:
        """Add ``value`` under ``key`` (``replace=False`` refuses duplicates). Returns the value."""
        if not replace and key in self:
            raise RegistryError(f"{self.kind} {key!r} is already registered", key=key)
        self[key] = value
        return value
