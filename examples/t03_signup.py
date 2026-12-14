"""Tutorial 3 - forms and validation: a sign-up form that reports every problem at once.

    python examples/t03_signup.py

Keys: tab / shift+tab move between fields · ctrl+s or the button submits · esc quits.
"""
from hearthglyph.errors import HearthErrorGroup, ValidationError
from hearthglyph.term import (App, Checkbox, Field, Form, Key, LogView, Rect, Scene, Select, Slider, Surface,
                              TextInput, alert, key_hints, panel)
from hearthglyph.term.widgets import length, matches, required

TAKEN = {"admin", "root", "ash"}


def username_free(value: str) -> None:
    """A custom validator: raise ValidationError to reject a value."""
    if value.lower() in TAKEN:
        raise ValidationError(f"'{value}' is taken")


def must_accept(value: bool) -> None:
    if not value:
        raise ValidationError("please accept the terms")


class Signup(Scene):
    def __init__(self) -> None:
        self.log = LogView()
        self.form = Form([
            Field("user", "Username", TextInput(placeholder="letters and digits"),
                  [required, length(3, 16), matches(r"[A-Za-z0-9]+", "letters and digits only"), username_free]),
            Field("email", "Email", TextInput(placeholder="you@example.com"),
                  [required, matches(r"[^@\s]+@[^@\s]+\.\w+", "that isn't an email address")]),
            Field("password", "Password", TextInput(mask="•"), [length(8)], help="at least 8 characters"),
            Field("plan", "Plan", Select(["Free", "Pro", "Team"])),
            Field("volume", "Volume", Slider(0, 10, 7)),
            Field("terms", "Terms", Checkbox("I accept the terms"), [must_accept]),
        ], on_submit=self.created, submit_label="Create account")

    def created(self, values: dict) -> None:
        self.log.add(f"[green]✔ welcome, {values['user']}![/]")
        alert(self.app, "Account created", f"Signed up {values['user']} on the {values['plan']} plan.")

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev == "escape" and not any(
                getattr(f.widget, "open", False) for f in self.form.fields):
            self.app.quit()
            return True
        before = self.form.errors
        used = self.form.handle(ev)
        if self.form.errors is not before and self.form.errors:
            self.report(self.form.errors)
        return used

    def report(self, group: HearthErrorGroup) -> None:
        """Every invalid field arrives together, as one composite error."""
        self.log.add(f"[red]✖ {len(group)} problem(s)[/]")
        for err in group.leaves():
            self.log.add(f"  [dim]{err.field}[/] {err.message}")

    def draw(self, s: Surface) -> None:
        body, footer = Rect(0, 0, s.width, s.height).split_rows(None, 1)
        left, right = body.split_cols("3*", "2*", gap=1)
        self.form.draw(panel(s, left, "Sign up", focus=True).sub(1, 0))
        self.log.draw(panel(s, right, "What happened").sub(1, 0))
        key_hints(s, footer.y, [("tab", "next"), ("ctrl+s", "submit"), ("esc", "quit")])
        self.form.draw_overlays(s)


def make_scene() -> Scene:
    return Signup()


if __name__ == "__main__":
    App(make_scene(), title="Sign up").run()
