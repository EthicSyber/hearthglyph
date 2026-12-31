"""The play page's bridge: runs hearthglyph headless inside Pyodide (Python compiled to
WebAssembly) and hands each frame to the page as HTML.

The page calls ``start(target, cols, rows)`` (any ``hearthglyph`` command the browser can run),
``run_code(source, cols, rows)`` (your own app: ``App(...).run()`` starts it here instead of in a
terminal), then ``step(dt)`` every frame and ``key``/``mouse``/``paste`` as things happen. Nothing
here touches a real terminal, the network or threads.
"""
from __future__ import annotations

import html
import os
import threading

os.environ["HEARTHGLYPH_SOUND"] = "0"        # no audio player in a browser
os.environ["HEARTHGLYPH_PIXELS"] = "half"    # half blocks: every font has them

from hearthglyph.term import App, Key, Mouse, Paste  # noqa: E402
from hearthglyph.term.buffer import CONT  # noqa: E402
from hearthglyph.term.color import BOLD, DIM, ITALIC, REVERSE, STRIKE, UNDERLINE  # noqa: E402
from hearthglyph.term.theme import THEMES, set_theme  # noqa: E402

_app: App | None = None
_last = ""
_ended = False
_menu = None                                 # the opening menu, while it or what was chosen in it is on


class NoThreads(RuntimeError):
    pass


def _no_thread(self, *a, **k):                 # Pyodide can't start threads: say so clearly
    raise NoThreads("this needs a background thread, which the browser version can't start")


threading.Thread.start = _no_thread          # type: ignore[method-assign]


def theme(name: str) -> None:
    """Match the page's theme (the realm keeps its own ember look, as in a terminal)."""
    if name in THEMES:
        set_theme(name)
        if _app is not None:
            _app.dirty = True


def _workbench(target: str):
    """The workbenches the command builds in their own handlers, each with something to look at."""
    if target == "decode":
        from hearthglyph.bench.decode_ui import DecodeScene
        return DecodeScene("SGVsbG8gZnJvbSB0aGUgaGVhcnRoISBLaW5kbGUgc2F5cyBoaS4="), "decode"
    if target == "url":
        from hearthglyph.bench.url_ui import UrlScene
        return UrlScene("hxxps://paypa1[.]com/login?next=account&id=7"), "url"
    if target == "ip":
        from hearthglyph.bench.ip_ui import IpScene
        return IpScene("192.168.10.77/26"), "ip"
    if target == "colors":
        from hearthglyph.bench.colors_ui import ColorsScene
        return ColorsScene("#ff8c42"), "colors"
    return None


def start(target: str, cols: int, rows: int, seed: int | None = None) -> str:
    """Start a built-in: the same names as the ``hearthglyph`` command. Returns the title."""
    global _menu
    title = _open(target, cols, rows, seed)
    _menu = _app.stack[0] if target == "title" else None
    return title


def _open(target: str, cols: int, rows: int, seed: int | None = None) -> str:
    from hearthglyph.__main__ import _scene, build_parser
    argv = [target] + ([] if seed is None else ["--seed", str(seed)])
    found = _workbench(target) or _scene(target, build_parser().parse_args(argv))
    if found is None:
        raise ValueError(f"no such demo: {target}")
    scene, title = found
    _begin(scene, cols, rows)
    return title


def run_code(source: str, cols: int, rows: int) -> str:
    """Run your own program: its ``App(...).run()`` starts here, in the page's terminal."""
    global _menu
    _menu = None
    got: list[App] = []

    def run(self, *a, **k):                    # instead of taking over a terminal
        got.append(self)
    original = App.run
    App.run = run                              # type: ignore[method-assign]
    try:
        space = {"__name__": "__main__"}
        exec(compile(source, "<your code>", "exec"), space)
    finally:
        App.run = original                     # type: ignore[method-assign]
    if not got:
        raise ValueError("nothing to show: end your program with App(YourScene()).run()")
    app = got[-1]
    scene = app.stack[0] if app.stack else None
    if scene is None:
        raise ValueError("the App has no scene")
    _begin(scene, cols, rows)
    return type(scene).__name__


def _begin(scene, cols: int, rows: int) -> None:
    global _app, _last, _ended
    _app = App(scene, headless=(max(20, cols), max(8, rows)))
    _last, _ended = "", False


def stop() -> None:
    global _app, _menu
    _app = _menu = None


def running() -> bool:
    return _app is not None and _app.running and bool(_app.stack)


def _steady(dt: float) -> float:
    """``dt`` as a safe step: 0 for anything negative or not a number, at most a quarter
    of a second. The page's clock is the browser's, and browsers (and test rigs) can jump."""
    try:
        dt = float(dt)
    except (TypeError, ValueError):
        return 0.0
    if not dt > 0.0:  # negative, zero or NaN
        return 0.0
    return min(dt, 0.25)


def _from_menu() -> bool:
    """Open what was chosen in the menu, or the menu again after that, as the command does. False if it's over."""
    if _menu is None:
        return False
    cols, rows = size()
    if _menu.wanted:
        what = _menu.wanted
        try:
            if len(what) > 1:
                raise ValueError("it needs a network")
            _open(what[0], cols, rows)
            _menu.wanted = []
            return True
        except Exception:                      # noqa: BLE001 - the network and this computer's own files aren't here
            _menu.wanted = []
            _menu.sorry = "It needs more than a web page has. Install hearthglyph to use it: pip install hearthglyph"
    elif _app.stack and _app.stack[0] is _menu:                     # quit from the menu itself
        return False
    _begin(_menu, cols, rows)
    return True


def step(dt: float) -> str | None:
    """Move on ``dt`` seconds and draw. Returns the frame as HTML, or None if nothing changed
    (or "" once the program has ended)."""
    global _last, _ended
    if _app is None:
        return None
    if not running():
        if _from_menu():
            return step(0)
        if _ended:
            return None
        _ended = True
        return ""
    _app.step(dt=_steady(dt))
    out = render()
    if out == _last:
        return None
    _last = out
    return out


def key(spec: str) -> None:
    if _app is not None:
        try:
            _app.feed(Key.parse(spec))
        except Exception:                      # a key hearthglyph has no name for
            pass


def mouse(x: int, y: int, button: str, action: str) -> None:
    """A mouse event. Plain moves (no button held) only reach scenes that ask for them
    (``Scene.mouse_moves``), as in a terminal: else resting the pointer over a menu would choose."""
    if _app is None:
        return
    if action == "move" and not getattr(_app.scene, "mouse_moves", False):
        return
    _app.feed(Mouse(int(x), int(y), button, action))


def paste(text: str) -> None:
    if _app is not None:
        _app.feed(Paste(text))


def size() -> tuple[int, int]:
    if _app is None or _app.screen is None:
        return 0, 0
    return _app.screen.front.width, _app.screen.front.height


# ------------------------------------------------------------------------------- drawing
_css: dict = {}


def _hex(c) -> str | None:
    if c is None:
        return None
    try:
        r, g, b = c.rgb()
    except Exception:
        return None
    return f"#{r:02x}{g:02x}{b:02x}"


def _style(st) -> str:
    key_ = id(st)
    got = _css.get(key_)
    if got is not None and got[0] is st:
        return got[1]
    fg, bg = _hex(st.fg), _hex(st.bg)
    if st.attrs & REVERSE:
        fg, bg = (bg or "var(--term-bg)"), (fg or "var(--term-fg)")
    parts = []
    if fg:
        parts.append(f"color:{fg}")
    if bg:
        parts.append(f"background:{bg}")
    if st.attrs & BOLD:
        parts.append("font-weight:700")
    if st.attrs & DIM:
        parts.append("opacity:.6")
    if st.attrs & ITALIC:
        parts.append("font-style:italic")
    deco = [d for bit, d in ((UNDERLINE, "underline"), (STRIKE, "line-through")) if st.attrs & bit]
    if deco:
        parts.append("text-decoration:" + " ".join(deco))
    css = ";".join(parts)
    if len(_css) > 4000:
        _css.clear()
    _css[key_] = (st, css)
    return css


def render() -> str:
    """The screen as rows of styled spans (runs of cells that share a style)."""
    if _app is None or _app.screen is None:
        return ""
    buf = _app.screen.front
    W, H = buf.width, buf.height
    chars, styles = buf.chars, buf.styles
    rows = []
    for y in range(H):
        i0 = y * W
        out, run, run_css = [], [], None
        for x in range(W):
            ch = chars[i0 + x]
            if ch == CONT:
                continue
            css = _style(styles[i0 + x])
            wide = x + 1 < W and chars[i0 + x + 1] == CONT
            text = html.escape(ch or " ")
            if wide:
                text = f'<i class="w">{text}</i>'
            if css != run_css and run:
                out.append(f'<span style="{run_css}">{"".join(run)}</span>' if run_css else "".join(run))
                run = []
            run_css = css
            run.append(text)
        if run:
            out.append(f'<span style="{run_css}">{"".join(run)}</span>' if run_css else "".join(run))
        rows.append("".join(out))
    return "\n".join(rows)
