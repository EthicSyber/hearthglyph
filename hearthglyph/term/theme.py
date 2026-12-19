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
    selection: Style = Style.parse("#fff6ea on #8a4a1e")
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
    selection=Style.parse("#ffffff on #2f6a96"),
)

MONO = Theme(
    name="mono",
    base=Style(), panel=Style(), border=Style(), border_focus=Style.parse("bold"), title=Style.parse("bold"),
    text=Style(), muted=Style.parse("dim"), accent=Style.parse("bold"), highlight=Style.parse("reverse"),
    highlight_dim=Style.parse("underline"), selection=Style.parse("reverse"), good=Style(), warn=Style(), bad=Style.parse("bold"), info=Style(),
    magic=Style(), gauge_bg=Style.parse("dim"), hp=Style(), mp=Style(), atb=Style(),
)

CYBER = Theme(
    name="cyber",
    base=Style.parse("#c8f0ff on #07080f"), panel=Style.parse("#c8f0ff on #0c0e1a"),
    border=Style.parse("#2a4a7a"), border_focus=Style.parse("#3ae8ff"), title=Style.parse("bold #ff3aa0"),
    text=Style.parse("#c8f0ff"), muted=Style.parse("#5a6a8a"), accent=Style.parse("bold #3ae8ff"),
    highlight=Style.parse("bold #07080f on #3ae8ff"), highlight_dim=Style.parse("#c8f0ff on #1a2a4a"),
    selection=Style.parse("#ffffff on #8a1a5e"), good=Style.parse("#3aff8a"), warn=Style.parse("#ffe83a"), bad=Style.parse("#ff3a5a"), info=Style.parse("#3ae8ff"),
    magic=Style.parse("#ff3aa0"), gauge_bg=Style.parse("#1a2034"), hp=Style.parse("#3aff8a"), mp=Style.parse("#3ae8ff"),
    atb=Style.parse("#ff3aa0"),
)

BRASS = Theme(
    name="brass",
    base=Style.parse("#f0e2c0 on #1c140c"), panel=Style.parse("#f0e2c0 on #261b10"),
    border=Style.parse("#8a6420"), border_focus=Style.parse("#e8c060"), title=Style.parse("bold #e8c060"),
    text=Style.parse("#f0e2c0"), muted=Style.parse("#9a8462"), accent=Style.parse("bold #e0904a"),
    highlight=Style.parse("bold #1c140c on #e8c060"), highlight_dim=Style.parse("#f0e2c0 on #4a3418"),
    selection=Style.parse("#fff8e4 on #7a5a1a"), good=Style.parse("#8ac86a"), warn=Style.parse("#e8c060"), bad=Style.parse("#d04a2a"), info=Style.parse("#6ac8a0"),
    magic=Style.parse("#c88ad0"), gauge_bg=Style.parse("#3a2a14"), hp=Style.parse("#8ac86a"), mp=Style.parse("#6ac8a0"),
    atb=Style.parse("#e8c060"),
)

THEMES = Registry("theme", {t.name: t for t in (EMBER, FROST, MONO, CYBER, BRASS)})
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
