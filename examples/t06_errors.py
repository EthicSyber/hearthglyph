"""Tutorial 6 - working with hearthglyph errors.

    python examples/t06_errors.py

Prints a walk-through: catching by family, reading wrapped causes, collecting
many errors into one group, converting standard errors, and defining your own.
"""
from hearthglyph.errors import (ErrorCollector, HearthErrorGroup, HearthglyphException, HearthKeyError,
                                HearthValueError, RegistryError, ValidationError, converting, translate)
from hearthglyph.term import Color, Style


# 1. catch by family -----------------------------------------------------------
def demo_families() -> None:
    try:
        Style.parse("bold sparkly")
    except HearthValueError as err:          # StyleError is a HearthValueError
        print(f"1. {type(err).__name__}: {err}")


# 2. wrapped causes, hints and context ------------------------------------------
def demo_causes() -> None:
    try:
        Style.parse("on mauvish")
    except HearthglyphException as err:
        print("2. " + err.describe().replace("\n", "\n   "))


# 3. registries suggest what you meant -------------------------------------------
def demo_registry() -> None:
    from hearthglyph.cards import REGISTRY
    try:
        REGISTRY["blakjack"]
    except RegistryError as err:
        print(f"3. {err}")


# 4. collect many problems, raise them together -----------------------------------
def check_settings(settings: dict) -> None:
    with ErrorCollector("settings are invalid") as errors:
        with errors.check("port"):
            if not 1 <= int(settings["port"]) <= 65535:   # int("x") is translated too
                raise ValidationError("must be 1-65535")
        with errors.check("colour"):
            Color.parse(settings["colour"])
        with errors.check("name"):
            if not settings["name"]:
                raise ValidationError("can't be empty")


def demo_group() -> None:
    try:
        check_settings({"port": "x", "colour": "mauvish", "name": ""})
    except HearthErrorGroup as group:
        print(f"4. {len(group)} problems:")
        for field, errs in group.by_field().items():
            for e in errs:
                print(f"     {field:<7} {type(e).__name__}: {e.message}")


# 5. convert standard errors at your own boundaries --------------------------------
def load_config(data: dict) -> int:
    with converting("config is missing 'port'", source="settings.toml"):
        return data["port"]


def demo_convert() -> None:
    try:
        load_config({})
    except HearthKeyError as err:
        print(f"5. {err!r} — original: {type(err.cause).__name__}")
    print(f"   translate(ValueError('bad')) -> {type(translate(ValueError('bad'))).__name__}")


# 6. your own errors: subclass one hearthglyph class (single inheritance) ------------
class SaveFileError(HearthValueError):
    """The save file is damaged."""
    default_message = "the save file is damaged"


def demo_custom() -> None:
    try:
        raise SaveFileError(hint="delete it to start fresh", path="~/.game/save.json")
    except HearthglyphException as err:
        print(f"6. {err} · context={err.context}")


def main() -> None:
    for demo in (demo_families, demo_causes, demo_registry, demo_group, demo_convert, demo_custom):
        demo()


if __name__ == "__main__":
    main()
