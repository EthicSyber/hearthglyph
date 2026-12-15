"""The ``hearthglyph url`` screens: one URL taken apart, or many in a table, worst first."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Sequence

from ..errors import StorageError
from ..term import (App, Keymap, RecordView, Scene, Store, TextInput, ask_text, confirm, gauge, key_hints, panel,
                    pick_file)
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .url import (Assessment, UrlError, assess, defang, extract_urls, report_csv, report_json, report_markdown)

__all__ = ["UrlScene", "UrlListScene", "own_domains", "save_own_domains", "run_url"]


def own_domains(store: Store | None = None) -> list[str]:
    """Your own domains, as saved from the screen (``ctrl+o``)."""
    try:
        got = (store or Store("hearthglyph")).load("url-own-domains", default=[])
    except StorageError:
        return []
    return [str(d) for d in got] if isinstance(got, list) else []


def save_own_domains(domains: Sequence[str], store: Store | None = None) -> None:
    (store or Store("hearthglyph")).save("url-own-domains", sorted({d.strip().lower() for d in domains if d.strip()}))


def _parse_domains(text: str) -> list[str]:
    return [d.strip().lower().lstrip("*.") for d in text.replace(",", " ").split() if "." in d]


def _set_own(scene: Any, then: Any) -> None:
    def done(text: str) -> None:
        scene.own = _parse_domains(text)
        save_own_domains(scene.own, scene.store)
        scene.app.toast(f"{len(scene.own)} domain{'s' if len(scene.own) != 1 else ''} of yours to protect")
        then()
    ask_text(scene.app, "Your domains", "Lookalikes of these count the most (spaces or commas between):",
             on_submit=done, value=" ".join(scene.own))


class UrlScene(Scene):
    """One URL: its parts on the left, the warning signs on the right.

    Type or paste a URL and press enter. ``ctrl+n`` runs the network checks (after asking),
    ``ctrl+d`` copies it defanged, ``ctrl+y`` copies the report, ``ctrl+o`` sets your own domains,
    esc goes back (or quits).

    :param checker: what runs the network checks (``check`` from :mod:`hearthglyph.bench.netcheck`
        by default; tests pass their own)
    """

    def __init__(self, url: str = "", own: Sequence[str] | None = None, store: Store | None = None,
                 checker: Any = None):
        self.store = store or Store("hearthglyph")
        self.own = list(own) if own is not None else own_domains(self.store)
        self.input = TextInput(url, placeholder="paste a URL (defanged is fine) and press enter")
        self.input.focused = True
        self.assessment: Assessment | None = None
        self.error: str | None = None
        self.top = 0
        self.net: Any = None
        self.net_busy = False
        self.net_error: str | None = None
        self.checker = checker
        self.keymap = Keymap(name="URL")
        self.keymap.add("Copy it defanged", self.copy_defanged, "ctrl+d", group="URL", hint="hxxps://example[.]com")
        self.keymap.add("Copy the report", self.copy_report, "ctrl+y", group="URL")
        self.keymap.add("Your own domains", lambda: _set_own(self, self.run), "ctrl+o", group="URL",
                        hint="lookalikes of these count the most")
        self.keymap.add("Network checks", self.ask_network, "ctrl+n", group="URL",
                        hint="DNS, certificate, redirects, domain age (contacts the site)")
        if url:
            self.run()

    def run(self) -> None:
        """Assess what's in the box."""
        text = self.input.value.strip()
        if not text:
            self.assessment, self.error = None, None
            return
        try:
            self.assessment, self.error = assess(text, self.own), None
        except UrlError as e:
            self.assessment, self.error = None, e.message
        self.top = 0
        self.net, self.net_error = None, None

    def ask_network(self) -> None:
        """Ask, then run the network checks in the background."""
        a = self.assessment
        if a is None or self.net_busy:
            return
        if not a.host or a.scheme not in ("http", "https"):
            self.app.toast("only http and https addresses can be checked over the network", "warn")
            return
        confirm(self.app, "Network checks",
                f"This contacts {a.host} (no cookies, no scripts, small reads only) and asks a domain registry "
                f"how old {a.domain or a.host} is. Addresses inside your own network are not visited.",
                self.run_network, yes="Check it", no="Cancel")

    def run_network(self) -> None:
        if self.assessment is None:
            return
        from .netcheck import check
        fn = self.checker or check
        a, own = self.assessment, list(self.own)
        self.net_busy, self.net_error = True, None

        def done(rep) -> None:
            if a is self.assessment:
                self.net, self.net_busy = rep, False

        def failed(e) -> None:
            self.net_busy, self.net_error = False, str(e)
        self.app.run_in_thread(lambda: fn(a, own=own), on_done=done, on_error=failed, name="url checks")

    @property
    def signs(self) -> list:
        """The warning signs, with the network ones (if checked) added."""
        base = list(self.assessment.signs) if self.assessment else []
        return base + (list(self.net.signs) if self.net is not None else [])

    @property
    def score(self) -> int:
        return min(100, sum(s.weight for s in self.signs))

    def copy_defanged(self) -> None:
        if self.assessment:
            self.app.copy(self.assessment.defanged)
            self.app.toast("copied, defanged")

    def copy_report(self) -> None:
        if self.assessment:
            text = self.assessment.text()
            if self.net is not None:
                text += "\n\nNetwork checks:\n" + "\n".join("  " + ln for ln in self.net.lines())
                if self.net.signs:
                    text += "\n" + "\n".join(f"  {s}" for s in self.net.signs)
                text += f"\n\nWith the network checks: {self.score}/100"
            self.app.copy(text)
            self.app.toast("report copied")

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev == "enter":
            self.run()
            return True
        if ev == "escape":
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
            return True
        if ev in ("pageup", "pagedown"):
            self.top = max(0, self.top + (-5 if ev == "pageup" else 5))
            return True
        return self.input.handle(ev)

    def _parts(self, a: Assessment) -> list[tuple[str, str]]:
        rows = [("scheme", a.scheme), ("host", a.host)]
        if a.host_ascii != a.host:
            rows.append(("really", a.host_ascii))
        rows += [("domain", a.domain), ("subdomain", a.subdomain), ("ending", a.suffix), ("IP", a.ip or ""),
                 ("port", str(a.port or "")), ("before @", a.userinfo), ("path", a.path)]
        rows += [(f"? {k}", defang(v) if re.match(r"(?:https?|ftp)://", v, re.I) else v) for k, v in a.query]
        rows += [("#", a.fragment)]
        rows += [("hidden URL", defang(n)) for n in a.nested]
        return [(k, v) for k, v in rows if v]

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        box = panel(s, Rect(0, 0, W, 3), "URL", focus=True)
        self.input.draw(box)
        if self.error:
            s.text(1, 3, truncate("✖ " + self.error, W - 2), th.bad)
            return
        a = self.assessment
        if a is None:
            tips = ["Everything here is worked out from the address itself: nothing is visited or looked up.",
                    "", "It takes the URL apart, undoes disguises (encoded names, IP addresses written as one",
                    "big number, look-alike letters, user@host tricks), compares the name with well-known",
                    "sites and with your own domains (ctrl+o), and weighs the warning signs."]
            for i, t in enumerate(tips):
                s.text(2, 4 + i, truncate(t, W - 4), th.muted)
            key_hints(s, H - 1, [("enter", "check"), ("ctrl+o", "your domains"), ("?", "keys"), ("esc", "quit")])
            return
        score = self.score
        verdict = "suspicious" if score >= 50 else "worth a closer look" if score >= 20 else "looks ordinary"
        colour = th.bad if score >= 50 else th.warn if score >= 20 else th.good
        s.text(1, 3, f"{verdict.upper()}  {score}/100", colour + "bold")
        state = "checking…" if self.net_busy else "+ network" if self.net is not None else "offline"
        s.text(max(1, W - len(state) - 2), 3, state, th.muted)
        gauge(s, 30, 3, max(4, W - 32 - len(state) - 2), score, 100, fill=colour)
        left_w = max(30, min(60, W // 2))
        lb = panel(s, Rect(0, 4, left_w, H - 5), "Parts")
        y = 0
        for k, v in self._parts(a):
            for i, line in enumerate(wrap(v, max(1, lb.width - 12)) or [""]):
                if y >= lb.height:
                    break
                if i == 0:
                    lb.text(0, y, truncate(k, 11), th.muted)
                lb.text(12, y, truncate(line, lb.width - 12), th.text)
                y += 1
        signs = self.signs
        rb = panel(s, Rect(left_w, 4, W - left_w, H - 5), f"Warning signs · {len(signs)}")
        lines: list[tuple[str, Any]] = []
        for sign in sorted(signs, key=lambda x: -x.weight):
            c = th.bad if sign.weight >= 25 else th.warn if sign.weight >= 10 else th.text
            text = wrap(sign.detail, max(1, rb.width - 6))
            lines.append((f"+{sign.weight:<3} " + (text[0] if text else ""), c))
            lines += [("     " + t, c) for t in text[1:]]
        if not signs:
            lines.append(("nothing stands out", th.good))
        if self.net is not None or self.net_busy or self.net_error:
            lines.append(("", th.text))
            lines.append(("Network", th.title))
            if self.net_busy:
                lines.append(("checking… (DNS, certificate, redirects, domain age)", th.muted))
            elif self.net_error:
                lines.append(("✖ " + self.net_error, th.bad))
            else:
                for ln in self.net.lines():
                    for i, t in enumerate(wrap(ln, max(1, rb.width - 2))):
                        lines.append((("" if i == 0 else "  ") + t, th.text))
        if a.notes:
            lines.append(("", th.text))
            for n in a.notes:
                text = wrap(n, max(1, rb.width - 2))
                lines += [(("· " if i == 0 else "  ") + t, th.muted) for i, t in enumerate(text)]
        self.top = min(self.top, max(0, len(lines) - rb.height))
        for i, (t, c) in enumerate(lines[self.top:self.top + rb.height]):
            rb.text(0, i, truncate(t, rb.width), c)
        key_hints(s, H - 1, [("enter", "check"), ("ctrl+n", "network"), ("ctrl+d", "copy defanged"),
                             ("ctrl+y", "copy report"), ("ctrl+o", "your domains"), ("?", "keys"), ("esc", "back")])


class UrlListScene(Scene):
    """Many URLs in a table, worst first. Enter opens one; ``ctrl+e`` saves a report (CSV, JSON or
    Markdown, by the file's ending); ``/`` filters (``score >= 50``, ``verdict ~ suspicious``)."""

    def __init__(self, urls: Sequence[str], own: Sequence[str] | None = None, store: Store | None = None,
                 title: str = "URLs"):
        self.store = store or Store("hearthglyph")
        self.own = list(own) if own is not None else own_domains(self.store)
        self.urls = list(urls)
        self.title = title
        self.items: list[Assessment] = []
        self.view: RecordView | None = None
        self.keymap = Keymap(name="URLs")
        self.keymap.add("Save a report", self.save_report, "ctrl+e", group="URLs", hint=".csv, .json or .md")
        self.keymap.add("Your own domains", lambda: _set_own(self, self.rebuild), "ctrl+o", group="URLs")

    def on_enter(self) -> None:
        self.rebuild()

    def rebuild(self) -> None:
        from .url import assess_many
        self.items = assess_many(self.urls, self.own)
        rows = []
        for a in sorted(self.items, key=lambda a: -a.score):
            top = max(a.signs, key=lambda s: s.weight).detail if a.signs else ""
            rows.append({"score": a.score, "verdict": a.verdict, "url": a.defanged, "domain": a.domain or a.ip or "",
                         "reason": top, "_a": a})
        self.view = RecordView(["score", "verdict", "url", "domain", "reason"], rows, app=self.app, title=self.title)
        self.view.table.on_select = lambda row: self.app.push(UrlScene(row["_a"].url, self.own, self.store))
        self.view.focused = True

    def save_report(self) -> None:
        shown = [r["_a"] for r in self.view.shown] if self.view else self.items

        def done(path) -> None:
            p = Path(path)
            ext = p.suffix.lower()
            text = report_json(shown) if ext == ".json" else report_markdown(shown, self.title) \
                if ext in (".md", ".markdown") else report_csv(shown)
            try:
                p.write_text(text, "utf-8")
            except OSError as e:
                self.app.toast(f"couldn't save it: {e}", "bad")
                return
            self.app.toast(f"saved {len(shown)} URLs to {p.name}")
        pick_file(self.app, mode="save", patterns=["*.md", "*.csv", "*.json"], name="url-report.md", on_pick=done)

    def handle(self, ev) -> bool:
        if self.view is not None and self.view.handle(ev):
            return True
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.quit()
            return True
        return False

    def draw(self, s: Surface) -> None:
        if self.view is None:
            return
        if not self.items:
            s.text(1, 1, "no URLs found in that", _theme().muted)
            return
        self.view.draw(s.sub(0, 0, s.width, s.height - 1))
        key_hints(s, s.height - 1, [("enter", "open"), ("/", "filter"), ("ctrl+e", "save report"),
                                    ("ctrl+o", "your domains"), ("?", "keys"), ("q", "quit")])


def run_url(target: str = "", own: Sequence[str] | None = None, **app_options: Any) -> None:
    """Open the URL screen: one URL, or a file (or text) full of them as a table."""
    scene: Scene
    if target and os.path.isfile(target):
        text = Path(target).read_text("utf-8", errors="replace")
        scene = UrlListScene(extract_urls(text), own, title=os.path.basename(target))
    else:
        scene = UrlScene(target, own)
    app = App(scene, title="url", **app_options)
    app.keymap.standard()
    app.run()
