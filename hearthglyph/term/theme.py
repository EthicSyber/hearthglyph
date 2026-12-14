"""Named UI styles so every scene shares one look. Swap ``THEME`` to restyle everything."""
from __future__ import annotations

from dataclasses import dataclass, replace

from ..errors import HearthTypeError, Registry
from .color import Style


@dataclass(frozen=True)
class Theme:
    name: str = "ember"
    base: Style = Style.parse("#e8e0d4 on #15110f")
    panel: Style = Style.parse("#e8e0d4 on #1d1815")
    border: Style = Style.parse("#7a5a44")
    border_focus: Style = Style.parse("#ff8c42")
    title: Style = Style.parse("bold #ffb36b")
    text: Style = Style.parse("#e8e0d4")
    muted: Style = Style.parse("#8a8178")
    accent: Style = Style.parse("bold #ff8c42")
    highlight: Style = Style.parse("bold #15110f on #ff8c42")
    highlight_dim: Style = Style.parse("#e8e0d4 on #4a3426")
    good: Style = Style.parse("#7ccf6b")
    warn: Style = Style.parse("#e8c14c")
    bad: Style = Style.parse("#ff5a4a")
    info: Style = Style.parse("#6fb8ff")
    magic: Style = Style.parse("#b98cff")
    gauge_bg: Style = Style.parse("#3a2f29")
    hp: Style = Style.parse("#7ccf6b")
    mp: Style = Style.parse("#6fb8ff")
    atb: Style = Style.parse("#ffcf5a")

    def variant(self, **kw) -> "Theme":
        """A copy with some styles replaced."""
        return replace(self, **kw)


EMBER = Theme()

FROST = Theme(
    name="frost",
    base=Style.parse("#dde6ee on #0e1418"), panel=Style.parse("#dde6ee on #141c22"),
    border=Style.parse("#46617a"), border_focus=Style.parse("#7fd3ff"), title=Style.parse("bold #a8e1ff"),
    text=Style.parse("#dde6ee"), muted=Style.parse("#7d8d99"), accent=Style.parse("bold #7fd3ff"),
    highlight=Style.parse("bold #0e1418 on #7fd3ff"), highlight_dim=Style.parse("#dde6ee on #23384a"),
)

MONO = Theme(
    name="mono",
    base=Style(), panel=Style(), border=Style(), border_focus=Style.parse("bold"), title=Style.parse("bold"),
    text=Style(), muted=Style.parse("dim"), accent=Style.parse("bold"), highlight=Style.parse("reverse"),
    highlight_dim=Style.parse("underline"), good=Style(), warn=Style(), bad=Style.parse("bold"), info=Style(),
    magic=Style(), gauge_bg=Style.parse("dim"), hp=Style(), mp=Style(), atb=Style(),
)

THEMES = Registry("theme", {t.name: t for t in (EMBER, FROST, MONO)})
THEME = EMBER


def set_theme(theme: "Theme | str") -> Theme:
    """Make a theme current (by name or Theme) and return it."""
    global THEME
    if not isinstance(theme, (str, Theme)):
        raise HearthTypeError(f"set_theme() needs a theme name or Theme, got {type(theme).__name__}")
    THEME = THEMES[theme] if isinstance(theme, str) else theme
    return THEME


def current() -> Theme:
    """The current Theme."""
    return THEME
