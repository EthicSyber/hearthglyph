"""Tutorial 5 - inline tools: a project set-up wizard in an ordinary script.

    python examples/t05_wizard.py

Prompts with validation, single and multiple choice, a spinner, a progress bar
and printed tables - no full-screen app. Piped or redirected, it falls back to
plain input() and plain text.
"""
import time

from hearthglyph.errors import CancelledError, ValidationError
from hearthglyph.term.tools import choose, confirm, print_panel, print_table, prompt, rule, spinner, track
from hearthglyph.term.widgets import Column


def valid_port(text: str) -> None:
    if not text.isdigit() or not 1 <= int(text) <= 65535:
        raise ValidationError("enter a port number from 1 to 65535")


def main() -> None:
    rule("project setup")
    try:
        name = prompt("Project name", default="ember-app")
        port = int(prompt("Port", default="8080", validate=valid_port))
        kind = choose("Template", ["cli", "web service", "worker"])
        extras = choose("Extras", ["tests", "docker", "ci", "docs"], multi=True, default=["tests"])
        if not confirm(f"Create {name}?"):
            return
    except CancelledError:
        print("cancelled")
        return
    with spinner("Resolving dependencies…") as sp:
        time.sleep(0.6)
        sp.label = "Fetching templates…"
        time.sleep(0.6)
    for _ in track(range(40), label="Writing files"):
        time.sleep(0.02)
    print_table([dict(setting="name", value=name), dict(setting="port", value=port),
                 dict(setting="template", value=kind), dict(setting="extras", value=", ".join(extras) or "none")],
                [Column("setting"), Column("value")], title="Summary")
    print_panel(f"[bold]{name}[/] is ready. Run [#ffb36b]make dev[/] to start.", title="Done")


if __name__ == "__main__":
    main()
