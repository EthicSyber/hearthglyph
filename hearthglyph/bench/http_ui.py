"""The ``hearthglyph http`` screen: a request file on the left, the response on the right.

``ctrl+r`` sends the request the cursor is in (requests are separated by ``###`` lines), so a
file can hold a whole set of them, sharing ``@name = value`` settings.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..errors import StorageError
from ..term import (App, CodeView, Command, HexView, Keymap, Scene, Store, TextArea, ask_text, key_hints, open_palette,
                    panel, pick_file)
from ..term.buffer import Surface
from ..term.color import Style
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate
from .http import HttpError, Request, Response, from_curl, history_entry, parse_request, pretty_body, send, to_curl, \
    variables

__all__ = ["HttpScene", "run_http", "STARTER"]

STARTER = """@host = https://httpbin.org

### Get something
GET {{host}}/get?hello=world
Accept: application/json

### Send JSON
POST {{host}}/post
Content-Type: application/json

{"name": "kindle", "flame": "little"}
"""
_PHASES = [("dns", "#6fb8ff"), ("connect", "#7ccf6b"), ("tls", "#b98cff"), ("wait", "#ffcf5a"),
           ("download", "#ff8c42")]


def _block_at(text: str, row: int) -> tuple[str, str]:
    """The request block (and its ``###`` name) that line ``row`` is in."""
    lines = text.split("\n")
    start = 0
    name = ""
    for i in range(min(row, len(lines) - 1), -1, -1):
        if lines[i].startswith("###"):
            start, name = i + 1, lines[i][3:].strip()
            break
    end = len(lines)
    for j in range(max(row + 1, start), len(lines)):
        if lines[j].startswith("###"):
            end = j
            break
    if row < len(lines) and lines[row].startswith("###"):
        start, name = row + 1, lines[row][3:].strip()
    block = [ln for ln in lines[start:end] if not ln.lstrip().startswith("@") or ":" in ln.split("=")[0]]
    return "\n".join(block), name


class HttpScene(Scene):
    """Write requests on the left, send with ``ctrl+r``, read the response on the right.

    ``tab`` moves between them; in the response, ``b``/``h`` show the body or the headers.
    ``ctrl+t`` copies the request as curl, ``ctrl+u`` pastes a curl command in as a request,
    ``ctrl+b`` switches certificate checks, ``ctrl+l`` switches following redirects, ``ctrl+g``
    shows the history, ``ctrl+o``/``ctrl+s`` open and save ``.http`` files, ``ctrl+y`` copies
    the response body.
    """

    def __init__(self, text: str = STARTER, path: "str | Path | None" = None, store: Store | None = None,
                 sender: Any = None):
        self.store = store or Store("hearthglyph")
        self.path = Path(path) if path else None
        self.editor = TextArea(text, line_numbers=True)
        self.editor.focused = True
        self.focus = "request"
        self.tab = "body"
        self.request: Request | None = None
        self.response: Response | None = None
        self.error: str | None = None
        self.busy = False
        self.started = 0.0
        self.follow = True
        self.verify = True
        self.sender = sender or send
        self._view: Any = None
        self._view_for: tuple | None = None
        self.dirty = False
        self._saved_text = text
        k = self.keymap = Keymap.for_app("hearthglyph", "http-keys.json", name="HTTP")
        k.add("Send the request", self.send, "ctrl+r", "f5", group="Request", hint="the one the cursor is in")
        k.add("Copy as curl", self.copy_curl, "ctrl+t", group="Request")
        k.add("Paste a curl command", self.paste_curl, "ctrl+u", group="Request", hint="adds it as a request")
        k.add("Follow redirects on or off", self.toggle_follow, "ctrl+l", group="Request")
        k.add("Check certificates on or off", self.toggle_verify, "ctrl+b", group="Request")
        k.add("History", self.show_history, "ctrl+g", group="Request")
        k.add("Copy the response body", self.copy_body, "ctrl+y", group="Response")
        k.add("Open a .http file", self.open_file, "ctrl+o", group="File")
        k.add("Save", self.save_file, "ctrl+s", group="File")
        k.add("Switch side", self.switch, "tab", group="Move")
        k.add("Quit", lambda: self.app.quit(), "ctrl+q", group="Move")

    # ------------------------------------------------------------ requests
    def current_request(self) -> Request:
        """The request the cursor is in, with ``@`` values filled in.

        :raises HttpError: if it can't be read
        """
        text = self.editor.text
        block, name = _block_at(text, self.editor.row)
        req = parse_request(block, variables(text), name)
        req.follow, req.verify = self.follow, self.verify
        return req

    def send(self) -> None:
        """Send the request under the cursor (in the background)."""
        if self.busy:
            return
        try:
            req = self.current_request()
        except HttpError as e:
            self.error, self.response = e.message, None
            return
        self.request, self.error, self.response, self.busy = req, None, None, True
        self.started = self.app.time if self.app else 0.0

        def done(resp: Response) -> None:
            self.busy, self.response = False, resp
            self.tab = "body"
            self._remember(req, resp, None)

        def failed(e: BaseException) -> None:
            self.busy = False
            self.error = getattr(e, "message", None) or str(e)
            self._remember(req, None, self.error)
        self.app.run_in_thread(lambda: self.sender(req), on_done=done, on_error=failed, name="http request")

    def _history(self) -> list[dict]:
        try:
            h = self.store.load("http-history", default=[])
        except StorageError:
            return []
        return h if isinstance(h, list) else []

    def _remember(self, req: Request, resp: Response | None, error: str | None) -> None:
        h = [history_entry(req, resp, error)] + self._history()
        try:
            self.store.save("http-history", h[:50])
        except StorageError:
            pass

    def show_history(self) -> None:
        h = self._history()
        if not h:
            self.app.toast("nothing sent yet")
            return

        def put(text: str) -> None:
            self._append(text)
        cmds = [Command(f"{e['method']} {e['url']}", (lambda t=e["text"]: put(t)),
                        f"{e['status'] or e['error'] or ''} · {e['when']}") for e in h]
        open_palette(self.app, cmds, placeholder="A request you sent before…")

    def _append(self, text: str) -> None:
        body = self.editor.text.rstrip("\n")
        if not text.lstrip().startswith("###"):
            text = "### \n" + text
        self.editor.text = body + "\n\n" + text + "\n"
        row = len(body.split("\n")) + 2
        self.editor.goto(row, 0)
        self.dirty = True

    def copy_curl(self) -> None:
        try:
            cmd = to_curl(self.current_request())
        except HttpError as e:
            self.app.toast(e.message, "bad")
            return
        self.app.copy(cmd)
        self.app.toast("copied as curl")

    def paste_curl(self) -> None:
        def done(text: str) -> None:
            try:
                req = from_curl(text)
            except HttpError as e:
                self.app.toast(e.message, "bad")
                return
            self.follow, self.verify = req.follow or self.follow, req.verify
            self._append(f"### from curl\n{req.text()}")
        ask_text(self.app, "Paste a curl command", "curl …", on_submit=done, width=90)

    def toggle_follow(self) -> None:
        self.follow = not self.follow
        self.app.toast(f"redirects: {'followed' if self.follow else 'shown, not followed'}")

    def toggle_verify(self) -> None:
        self.verify = not self.verify
        self.app.toast("certificates: " + ("checked" if self.verify else "NOT checked"),
                       "info" if self.verify else "warn")

    def copy_body(self) -> None:
        if self.response:
            self.app.copy(pretty_body(self.response))
            self.app.toast(f"copied {len(self.response.body):,} bytes")

    def open_file(self) -> None:
        def done(path) -> None:
            try:
                text = Path(path).read_text("utf-8")
            except OSError as e:
                self.app.toast(f"couldn't open it: {e}", "bad")
                return
            self.editor.text, self.path, self.dirty, self._saved_text = text, Path(path), False, text
        pick_file(self.app, self.path.parent if self.path else None, patterns=["*.http", "*.rest", "*.txt"],
                  on_pick=done)

    def save_file(self) -> None:
        def write(path) -> None:
            try:
                Path(path).write_text(self.editor.text, "utf-8")
            except OSError as e:
                self.app.toast(f"couldn't save it: {e}", "bad")
                return
            self.path, self.dirty, self._saved_text = Path(path), False, self.editor.text
            self.app.toast(f"saved {Path(path).name}")
        if self.path:
            write(self.path)
        else:
            pick_file(self.app, mode="save", name="requests.http", on_pick=write)

    def switch(self) -> None:
        self.focus = "response" if self.focus == "request" else "request"
        self.editor.focused = self.focus == "request"
        if self._view is not None:
            self._view.focused = self.focus == "response"

    # ------------------------------------------------------------ input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev == "tab":
            return False                               # to the keymap (switch side)
        if self.focus == "request":
            if ev == "escape":
                self.switch()
                return True
            used = self.editor.handle(ev)
            if used:
                self.dirty = self.editor.text != self._saved_text
            return used
        if ev == "b":
            self.tab, self._view_for = "body", None
        elif ev == "h":
            self.tab, self._view_for = "headers", None
        elif ev in ("escape", "q"):
            self.app.quit()
        elif self._view is not None:
            return self._view.handle(ev)
        else:
            return False
        return True

    def update(self, dt: float) -> None:
        if self.busy:
            self.app.dirty = True

    # ------------------------------------------------------------ drawing
    def _body_view(self, r: Response, width: int) -> Any:
        key = (id(r), self.tab, width)
        if self._view_for == key:
            return self._view
        if self.tab == "headers":
            lines = [f"{r.version} {r.status} {r.reason}".strip()] + [f"{k}: {v}" for k, v in r.headers]
            if r.redirects:
                lines += ["", "Redirects followed:"] + [f"  {s} → {u}" for s, u in r.redirects]
            view: Any = CodeView("\n".join(lines), line_numbers=False)
        elif r.body and b"\x00" in r.body[:4096] and not r.is_json:
            view = HexView(r.body)
        else:
            text = pretty_body(r)
            room = max(10, width - 1)
            wrapped = []
            for line in text.split("\n"):
                wrapped += [line[i:i + room] for i in range(0, len(line), room)] or [""]
            lang = "json" if r.is_json else None
            view = CodeView("\n".join(wrapped), language=lang, line_numbers=False)
        view.focused = self.focus == "response"
        self._view, self._view_for = view, key
        return view

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        left = max(34, min(W // 2, 80))
        name = (self.path.name if self.path else "requests") + (" *" if self.dirty else "")
        flags = " · ".join(x for x in ("" if self.follow else "no redirects", "" if self.verify else "NO CERT CHECKS")
                           if x)
        lb = panel(s, Rect(0, 0, left, H - 1), f"{name}" + (f" · {flags}" if flags else ""),
                   focus=self.focus == "request")
        self.editor.draw(lb)
        rb = panel(s, Rect(left, 0, W - left, H - 1), "Response", focus=self.focus == "response")
        if self.busy:
            dots = "." * (1 + int(self.app.time * 3) % 3)
            req = self.request
            rb.text(0, 0, truncate(f"sending {req.method} {req.url}{dots}" if req else "sending", rb.width), th.muted)
        elif self.error:
            rb.text(0, 0, truncate("✖ " + self.error, rb.width), th.bad)
        elif self.response is None:
            for i, t in enumerate(["ctrl+r sends the request the cursor is in.", "",
                                   "Requests are separated by ### lines.", "@name = value sets {{name}}.",
                                   "ctrl+u pastes a curl command in."]):
                rb.text(0, i, truncate(t, rb.width), th.muted)
        else:
            r = self.response
            colour = th.good if r.status < 300 else th.info if r.status < 400 else th.warn if r.status < 500 else th.bad
            x = rb.text(0, 0, f"{r.status} {r.reason}", colour + "bold")
            size = f"{len(r.body):,} bytes" + (" (cut short)" if r.truncated else "")
            facts = [f"{r.timing.get('total', 0):g} ms", size, r.content_type or "no type", r.tls or ""]
            rb.text(x + 2, 0, truncate(" · ".join(f for f in facts if f), max(0, rb.width - x - 2)), th.muted)
            total = max(1.0, sum(r.timing.get(p, 0) for p, _ in _PHASES))
            bx = 0
            for phase, col in _PHASES:
                w = round(r.timing.get(phase, 0) / total * rb.width)
                if w:
                    rb.text(bx, 1, "▆" * min(w, rb.width - bx), Style.parse(col))
                    bx += w
            legend = "  ".join(f"{p} {r.timing.get(p, 0):g}" for p, _ in _PHASES if p in r.timing)
            rb.text(0, 2, truncate(legend, rb.width), th.muted)
            tabs = "[body]  headers" if self.tab == "body" else "body  [headers]"
            rb.text(0, 3, tabs + f"   {len(r.headers)} headers" + (f" · {len(r.redirects)} redirects"
                                                                    if r.redirects else ""), th.accent)
            view = self._body_view(r, rb.width)
            view.draw(rb.sub(0, 4, rb.width, max(1, rb.height - 4)))
        key_hints(s, H - 1, [("ctrl+r", "send"), ("tab", "side"), ("ctrl+t", "as curl"), ("ctrl+u", "from curl"),
                             ("ctrl+g", "history"), ("ctrl+s", "save"), ("?", "keys")])


def run_http(target: str = "", **app_options: Any) -> None:
    """Open the screen: with a ``.http`` file, a URL (a GET request to start from), or examples."""
    path = None
    if target and Path(target).is_file():
        path, text = Path(target), Path(target).read_text("utf-8")
    elif target:
        text = f"### \nGET {target}\n"
    else:
        text = STARTER
    app = App(HttpScene(text, path), title="http", **app_options)
    app.keymap.standard()
    app.run()
