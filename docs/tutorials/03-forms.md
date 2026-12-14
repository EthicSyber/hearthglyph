# 3. Forms and validation: a sign-up form

**You'll build** a sign-up form with text fields, a password, a dropdown, a slider and a checkbox.
Validation reports **every** problem at once, next to each field and in a log.
**Finished code:** [`examples/t03_signup.py`](../../examples/t03_signup.py)

![The sign-up form](../images/t03-signup.svg)

## Fields and widgets

A `Form` is a list of `Field`s. Each field has a name (the key in the result), a label, a widget
that holds the value, and any number of validators:

```python
from hearthglyph.term import Checkbox, Field, Form, Select, Slider, TextInput
from hearthglyph.term.widgets import length, matches, required

form = Form([
    Field("user", "Username", TextInput(placeholder="letters and digits"),
          [required, length(3, 16), matches(r"[A-Za-z0-9]+", "letters and digits only")]),
    Field("email", "Email", TextInput(), [required, matches(r"[^@\s]+@[^@\s]+\.\w+", "not an email")]),
    Field("password", "Password", TextInput(mask="•"), [length(8)], help="at least 8 characters"),
    Field("plan", "Plan", Select(["Free", "Pro", "Team"])),
    Field("volume", "Volume", Slider(0, 10, 7)),
    Field("terms", "Terms", Checkbox("I accept the terms")),
], on_submit=lambda values: print(values), submit_label="Create account")
```

Any widget with a `.value` works as a field: `TextInput`, `TextArea`, `Checkbox`, `Switch`,
`RadioGroup`, `Select` and `Slider`. `mask="•"` hides what you type.

The form handles focus itself: `tab` moves between fields, `enter` in a text field moves to the
next one, and `ctrl+s` or the button submits.

## Validators

A validator is any function that takes the value and raises `ValidationError` to reject it.
These are built in:

| Validator | Rejects |
|---|---|
| `required` | `None`, `""`, an empty list |
| `length(lo, hi)` | text shorter than `lo` or longer than `hi` |
| `number(lo, hi, integer=False)` | non-numbers and values out of range |
| `matches(regex, message)` | text that doesn't match the whole pattern |

Writing your own takes two lines:

```python
from hearthglyph.errors import ValidationError

TAKEN = {"admin", "root"}


def username_free(value: str) -> None:
    if value.lower() in TAKEN:
        raise ValidationError(f"'{value}' is taken")
```

A validator that raises something else (a `ValueError` from `int()`, say) is translated into a
`ValidationError` automatically, with the original kept as its `.cause`.

## Every problem at once

When you submit, every field is checked, not just the first bad one. Failures are gathered into a
single `HearthErrorGroup`, a composite error that holds one `ValidationError` per problem, each
tagged with its `field`. The form shows each message under its field, and `form.errors` holds the
group:

```python
def report(self, group):
    self.log.add(f"[red]✖ {len(group)} problem(s)[/]")
    for err in group.leaves():
        self.log.add(f"  [dim]{err.field}[/] {err.message}")
```

If you'd rather have the group raised to your code, set `form.raise_errors = True` and catch it:

```python
from hearthglyph.errors import HearthErrorGroup

try:
    form.submit()
except HearthErrorGroup as problems:
    for field, errors in problems.by_field().items():
        ...
```

## Dropdowns and dialogs

A `Select` opens a list over whatever is below it, so it has to be drawn after everything else.
Call `form.draw_overlays(s)` as the last line of your `draw`:

```python
def draw(self, s):
    body, footer = Rect(0, 0, s.width, s.height).split_rows(None, 1)
    left, right = body.split_cols("3*", "2*", gap=1)
    self.form.draw(panel(s, left, "Sign up", focus=True).sub(1, 0))
    self.log.draw(panel(s, right, "What happened").sub(1, 0))
    self.form.draw_overlays(s)
```

On success, `alert()` shows a message dialog over the current scene:

```python
from hearthglyph.term import alert

alert(self.app, "Account created", f"Signed up {values['user']}.")
```

`confirm(app, title, body, on_yes)` asks a yes/no question the same way.

## Things to try

- Add an "Age" field with `number(13, 120, integer=True)` that's optional: wrap it so an empty value passes.
- Validate across fields (for example, password ≠ username) in `on_submit`, and show the result with `alert`.
- Use `ErrorCollector` (see [tutorial 6](06-errors.md)) to validate something that isn't a form, such as a settings file.

**Next:** [Data widgets](04-data-widgets.md).
