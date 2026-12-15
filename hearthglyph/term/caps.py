"""Terminal capability detection from the environment (no terminfo needed)."""
from __future__ import annotations

import os
import sys
from typing import Mapping

from .color import BASIC, EXTENDED, NO_COLOR, TRUECOLOR

_TRUECOLOR_PROGRAMS = {"iTerm.app", "WezTerm", "vscode", "ghostty", "Hyper", "Tabby", "rio"}


def detect_depth(env: Mapping[str, str] | None = None, is_tty: bool = True,
                 platform: str | None = None) -> int:
    """Best-guess color depth.

    On Windows, Windows Terminal and the Windows 10+ console both show 24-bit colour.

    Honors ``NO_COLOR`` (https://no-color.org) and ``FORCE_COLOR`` /
    ``HEARTHGLYPH_COLOR`` (values: 0, 16, 256, truecolor).
    """
    env = os.environ if env is None else env
    forced = env.get("HEARTHGLYPH_COLOR") or env.get("FORCE_COLOR")
    if forced:
        f = forced.lower()
        if f in ("0", "false", "none"):
            return NO_COLOR
        if f in ("16", "1", "basic"):
            return BASIC
        if f in ("256", "2"):
            return EXTENDED
        return TRUECOLOR
    if "NO_COLOR" in env:
        return NO_COLOR
    if not is_tty:
        return NO_COLOR
    term = env.get("TERM", "")
    if term == "dumb":
        return NO_COLOR
    if env.get("COLORTERM", "").lower() in ("truecolor", "24bit"):
        return TRUECOLOR
    if env.get("TERM_PROGRAM") in _TRUECOLOR_PROGRAMS or "kitty" in term or "direct" in term:
        return TRUECOLOR
    if env.get("WT_SESSION") or ((platform or sys.platform) == "win32" and not term):
        return TRUECOLOR
    if "256" in term or env.get("TERM_PROGRAM") == "Apple_Terminal":
        return EXTENDED
    return BASIC


def supports_sync_output(env: Mapping[str, str] | None = None) -> bool:
    """Synchronized output is harmless where unsupported (unknown private modes
    are ignored), so it is on by default; set HEARTHGLYPH_NOSYNC=1 to disable."""
    env = os.environ if env is None else env
    return "HEARTHGLYPH_NOSYNC" not in env
