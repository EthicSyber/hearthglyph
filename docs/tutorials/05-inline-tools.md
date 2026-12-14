# 5. Inline script tools: a set-up wizard

**You'll build** an ordinary script that asks questions, shows a spinner and a progress bar, and
prints a summary table. There's no full-screen app; output appears in place under whatever was
printed before.
**Finished code:** [`examples/t05_wizard.py`](../../examples/t05_wizard.py)

![The wizard's output](../images/inline-tools.svg)

## Asking questions

```python
from hearthglyph.term.tools import choose, confirm, prompt

name = prompt("Project name", default="ember-app")
kind = choose("Template", ["cli", "web service", "worker"])
extras = choose("Extras", ["tests", "docker", "ci", "docs"], multi=True, default=["tests"])
ok = confirm(f"Create {name}?")
```

| Function | Returns | Keys |
|---|---|---|
| `prompt(message, default=None, validate=None, password=False)` | the text | full line editing, paste, enter |
| `confirm(message, default=True)` | `True` / `False` | `y`, `n`, enter for the default |
| `choose(message, options)` | the chosen value | arrows and enter, or type its number |
| `choose(message, options, multi=True)` | a list of values | space toggles, enter confirms |

Options can be strings, or `(label, value)` pairs when what you show differs from what you want
back. Pressing escape raises `CancelledError`, so catch it if cancelling should be graceful.

## Validating answers

`validate` works like a form validator: raise `ValidationError` and the user sees the message and
tries again:

```python
from hearthglyph.errors import ValidationError


def valid_port(text: str) -> None:
    if not text.isdigit() or not 1 <= int(text) <= 65535:
        raise ValidationError("enter a port number from 1 to 65535")


port = int(prompt("Port", default="8080", validate=valid_port))
```

## Spinners and progress

```python
from hearthglyph.term.tools import spinner, track

with spinner("Resolving dependencies…") as sp:
    resolve()
    sp.label = "Fetching templates…"     # change the text while it spins
    fetch()

for f in track(files, label="Writing files"):
    write(f)
```

The spinner animates on a background thread and finishes with a ✔ (or ✖ if the block raised).
`track` wraps any iterable. It works out the total from `len()` when it can, and shows the
percentage, rate and time remaining.

## Printing

```python
from hearthglyph.term.tools import print_panel, print_table, print_tree, rule
from hearthglyph.term.widgets import Column

rule("project setup")
print_table(rows, [Column("setting"), Column("value")], title="Summary")
print_panel("[bold]my-app[/] is ready.", title="Done")
```

`print_table` sizes columns to their content and shrinks the widest ones to fit the terminal.
Cells can use markup. `print_tree` prints a `TreeNode` hierarchy with guide lines.

## When there's no terminal

Run the script with its output piped (`python t05_wizard.py | cat`) or in CI and:

- questions fall back to plain `input()` prompts (choices become a numbered list)
- spinners and progress bars stay silent
- printers produce plain text without escape sequences

So the same script works interactively and in automation without any changes.

## Things to try

- Add `prompt("Password", password=True, validate=length(8))`.
- Use `choose` with `(label, value)` pairs to map friendly names to internal ids.
- Write the answers out as a config file and `print_tree` the folder you created.

**Next:** [Errors](06-errors.md).
