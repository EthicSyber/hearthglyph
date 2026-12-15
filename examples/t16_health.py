"""Tutorial 16 - a health dashboard: watch a few sites, see their status, response times and
certificates, and spot trouble at a glance.

    python examples/t16_health.py                       # the sites in the list below
    python examples/t16_health.py https://example.com https://api.example.com/health

Every few seconds each site is checked on a worker thread (so the screen never freezes), with
hearthglyph's own HTTP workbench. Certificates are read once a minute.

Keys: ↑↓ choose a site (its response times are charted below), r check now, a add a site,
d remove it, q quit.
"""
import sys
import time

from hearthglyph.bench.http import HttpError, Request, send
from hearthglyph.term import (App, Column, LineChart, Rect, Scene, Surface, Table, ask_text, key_hints, panel,
                              sparkline)

SITES = ["https://example.com", "https://www.python.org", "https://github.com"]
EVERY = 10.0                 # seconds between checks
CERT_EVERY = 60.0            # seconds between certificate checks


class Site:
    """One site and what we know about it."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.status: int | None = None
        self.error = ""
        self.ms: list[float] = []            # recent response times
        self.checks = 0
        self.good = 0
        self.cert_days: int | None = None
        self.checking = False
        self.last = 0.0

    @property
    def uptime(self) -> float | None:
        return None if not self.checks else 100 * self.good / self.checks

    @property
    def state(self) -> str:
        if self.status is None and not self.error:
            return "…"
        if self.error or (self.status or 0) >= 500:
            return "down"
        if (self.status or 0) >= 400 or (self.cert_days is not None and self.cert_days < 14):
            return "warn"
        return "up"


def check_site(url: str, sender=send) -> tuple[int | None, float, str]:
    """``(status, milliseconds, error)`` for one GET. Runs on a worker thread."""
    try:
        r = sender(Request("GET", url, timeout=10))
        return r.status, r.timing.get("total", 0.0), ""
    except HttpError as e:
        return None, 0.0, e.message


def cert_days(url: str) -> int | None:
    """Days until the site's certificate runs out (None for http, or if it can't be read)."""
    from urllib.parse import urlsplit
    from hearthglyph.bench.netcheck import certificate
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        return None
    try:
        return certificate(parts.hostname, parts.port or 443, timeout=8, allow_private=True).days_left
    except OSError:
        return None


class Health(Scene):
    animated = True

    def __init__(self, urls=None, every: float = EVERY, sender=send, certs=cert_days) -> None:
        self.sites = [Site(u) for u in (urls or SITES)]
        self.every = every
        self.sender, self.certs = sender, certs
        self.table = Table([Column("state", "", width=6, fmt=self.badge), Column("url", "Site"),
                            Column("status", "Status", width=7, align="right", fmt=lambda s: "" if s is None else str(s)),
                            Column("ms", "Time", width=9, align="right", fmt=self.time),
                            Column("ms", "Recent", width=22, fmt=lambda m: sparkline(m[-22:]) if m else "",
                                   sort_key=lambda m: m[-1] if m else 0),
                            Column("cert_days", "Cert", width=7, align="right",
                                   fmt=lambda d: "" if d is None else f"{d}d"),
                            Column("uptime", "Up", width=7, align="right",
                                   fmt=lambda u: "" if u is None else f"{u:.0f}%")],
                           self.sites, empty_text="no sites - press a to add one")
        self.table.focused = True
        self.chart = LineChart(maxlen=200, lo=0, unit=" ms")
        self.cert_timer = 0.0

    @staticmethod
    def badge(state: str) -> str:
        colour = {"up": "#7ccf6b", "warn": "#ffcf5a", "down": "#ff5a4a"}.get(state, "#8a8178")
        return f"[{colour}]● {state}[/]"

    @staticmethod
    def time(ms: list) -> str:
        return f"{ms[-1]:.0f} ms" if ms else ""

    def on_enter(self) -> None:
        self.check_all()
        self.app.every(self.every, self.check_all)

    # ------------------------------------------------------------ checking
    def check_all(self, force: bool = False) -> None:
        do_certs = force or self.app.time - self.cert_timer >= CERT_EVERY or self.cert_timer == 0
        if do_certs:
            self.cert_timer = self.app.time or 0.001
        for site in self.sites:
            self.check(site, do_certs)

    def check(self, site: Site, cert: bool = False) -> None:
        if site.checking:
            return
        site.checking = True

        def work():
            result = check_site(site.url, self.sender)
            return result, (self.certs(site.url) if cert else site.cert_days)

        def done(out) -> None:
            (status, ms, error), days = out
            site.checking, site.status, site.error, site.cert_days = False, status, error, days
            site.checks += 1
            site.good += 1 if status is not None and status < 500 else 0
            if status is not None:
                site.ms = (site.ms + [ms])[-200:]
            site.last = time.time()
            self.table.set_rows(self.sites)      # its text changed; the selection stays put
        self.app.run_in_thread(work, on_done=done, name=f"check {site.url}")

    # ------------------------------------------------------------ editing the list
    def add(self) -> None:
        def done(text: str) -> None:
            url = text.strip()
            if not url:
                return
            if "://" not in url:
                url = "https://" + url
            site = Site(url)
            self.sites.append(site)
            self.table.set_rows(self.sites)
            self.check(site, cert=True)
        ask_text(self.app, "Add a site", "URL to watch:", on_submit=done, placeholder="https://example.com/health")

    def remove(self) -> None:
        site = self.table.current
        if site is not None:
            self.sites.remove(site)
            self.table.set_rows(self.sites)

    def handle(self, ev) -> bool:
        if ev in ("q", "escape"):
            self.app.quit()
        elif ev == "r":
            self.check_all(force=True)
        elif ev == "a":
            self.add()
        elif ev in ("d", "delete"):
            self.remove()
        else:
            return self.table.handle(ev)
        return True

    # ------------------------------------------------------------ drawing
    def draw(self, s: Surface) -> None:
        up = sum(1 for x in self.sites if x.state == "up")
        title = f"Health · {up} of {len(self.sites)} up · every {self.every:g}s"
        box = panel(s, Rect(0, 0, s.width, s.height - 1), title, focus=True)
        rows = min(len(self.sites) + 2, max(4, box.height // 2))
        self.table.draw(box.sub(0, 0, box.width, rows))
        site = self.table.current
        if site is not None:
            self.chart.title = site.url + (f"  ✖ {site.error}" if site.error else "")
            self.chart.set("ms", site.ms)
            self.chart.draw(box.sub(0, rows + 1, box.width, box.height - rows - 1))
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("r", "check now"), ("a", "add"), ("d", "remove"),
                                    ("q", "quit")])


def make_scene() -> Scene:
    """For ``hearthglyph examples/t16_health.py --record demo.gif --headless 100x30``."""
    return Health(sys.argv[1:] or None)


if __name__ == "__main__":
    App(make_scene(), title="Health").run()
