"""The steampunk gallery: every piece of :mod:`hearthglyph.term.steampunk` on its own page.

    hearthglyph steampunk

1 workshop · 2 station · 3 sky · 4 blueprint · 5 parlour · g: the gears' metal ·
↑↓ the boiler's pressure · space pauses · q quits.
"""
from __future__ import annotations

from ..term import Key, Rect, Scene, Surface, key_hints
from ..term.particles import ParticleSystem
from ..term.pixels import PixelCanvas, pixel_mode
from ..term.post import Vignette, apply
from ..term.steampunk import (METALS, Airship, Gauge, Gaslight, Gear, Pendulum, Sepia, SplitFlap, Ticker, blueprint,
                              draw_nixie, mesh_on, ornate_frame, parchment, riveted_panel, steam)

PAGES = ("workshop", "station", "sky", "blueprint", "parlour")

DEPARTURES = [("10:15", "HEARTHSTEAD", "ON TIME"), ("10:42", "ASH PEAK", "DELAYED"), ("11:05", "EMBER MINE", "PLAT 4"),
              ("11:30", "DROWNED VAULT", "CANCELLED"), ("12:00", "CINDER BAY", "ON TIME"),
              ("12:20", "LANTERN HILL", "BOARDING")]


class SteampunkScene(Scene):
    """The gallery."""
    animated = True

    def __init__(self, seed: int = 1, mode: str | None = None):
        self.page = 0
        self.t = 0.0
        self.paused = False
        self.mode = mode or pixel_mode()
        self.metals = list(METALS)
        self.metal = 0
        self.pressure = 55.0
        self.gauges = [Gauge(40, label="PSI", seed=1), Gauge(20, low=0, high=12, red=10, label="RPM", metal="copper",
                                                                   seed=2)]
        self.steam = ParticleSystem(seed=seed)
        self.vents: list = []
        self.boards = [SplitFlap(f"{a}  {b:<14}{c:<10}", seed=i) for i, (a, b, c) in enumerate(DEPARTURES[:4])]
        self.board_turn = 0
        self.ticker = Ticker("ARRIVING FROM HEARTHSTEAD STOP ALL WELL STOP", speed=7)
        self.ships = [Airship(-30, 8, speed=4), Airship(120, 26, speed=2.5, scale=2, flip=True)]
        self.size = (80, 22)

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if len(k) == 1 and k.isdigit() and 1 <= int(k) <= len(PAGES):
            self.page = int(k) - 1
        elif k == "g":
            self.metal = (self.metal + 1) % len(self.metals)
        elif k in ("up", "down"):
            self.pressure = max(0.0, min(100.0, self.pressure + (8 if k == "up" else -8)))
        elif k == "space":
            self.paused = not self.paused
        elif k in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    def update(self, dt: float) -> None:
        if self.paused:
            return
        self.t += dt
        g = self.gauges[0]
        g.value = self.pressure + (8 if int(self.t / 3) % 2 else 0)
        self.gauges[1].value = 4 + self.pressure / 12
        for gauge in self.gauges:
            gauge.update(dt)
        if g.redlined and not self.vents:                           # the safety valve lets go
            self.vents = [self.steam.add(steam((self.size[0] * 0.62, 3), rate=40, duration=1.2))]
        self.vents = [v for v in self.vents if not v.done]
        self.steam.update(dt)
        for b in self.boards:
            b.update(dt)
        if int(self.t / 4) != self.board_turn:                     # the board flips to the next train
            self.board_turn = int(self.t / 4)
            for i, b in enumerate(self.boards):
                a, dest, note = DEPARTURES[(i + self.board_turn) % len(DEPARTURES)]
                b.set(f"{a}  {dest:<14}{note:<10}")
        self.ticker.update(dt)
        for ship in self.ships:
            ship.update(dt, self.size[0] * 2)

    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        self.size = (W, H)
        s.fill(" ", "on #1c140c")
        view = s.sub(0, 1, W, H - 1)
        getattr(self, "_" + PAGES[self.page])(view)
        s.text(0, 0, " " * W, "on #2a1d10")
        x = 1
        for i, name in enumerate(PAGES):
            label = f" {i + 1} {name} "
            s.text(x, 0, label, "bold #1c140c on #e8c060" if i == self.page else "#c8a870 on #2a1d10")
            x += len(label) + 1
        key_hints(s, s.height - 1, [("1–5", "page"), ("g", "metal"), ("↑↓", "pressure"), ("space", "pause"),
                                    ("q", "quit")], 1)

    # ---------------------------------------------------------------- pages
    def _gears(self, c: PixelCanvas, metal: str) -> None:
        W, H = c.width, c.height
        big = Gear(18, min(W, H * c.aspect) * 0.3, W * 0.28, H * 0.55, speed=0.12, metal=metal)
        small = mesh_on(c, big, Gear(9, metal="copper" if metal != "copper" else "brass"), angle=-15)
        third = mesh_on(c, small, Gear(12, metal="iron"), angle=55)
        for gear in (big, small, third):
            gear.draw(c, self.t)

    def _workshop(self, s: Surface) -> None:
        c = PixelCanvas.for_cells(s.width, s.height, self.mode)
        c.fill("#1c140c")
        self._gears(c, self.metals[self.metal])
        W, H = c.width, c.height
        pipe_y = int(H * 0.12)                                      # a pipe along the top to the valve
        c.fill("#8a6420", int(W * 0.45), pipe_y, int(W * 0.2), max(2, H // 24))
        c.fill("#c89a3a", int(W * 0.6), pipe_y - 2, max(3, W // 60), max(5, H // 12))
        r = min(W * 0.065, H * c.aspect * 0.16)
        for i, gauge in enumerate(self.gauges):
            gauge.draw(c, W * (0.71 + i * 0.17), H * 0.36, r)
        Pendulum(W * 0.8, H * 0.62, length=H * 0.3 / c.aspect * c.aspect, period=1.6).draw(c, self.t)
        c.draw(s)
        self.steam.draw(s)
        p = self.gauges[0]
        s.text(1, s.height - 1, f" boiler {p.shown:5.1f} PSI {'· VENTING' if p.redlined else ''} ",
               "bold #ffd0a0 on #3a1c0a" if p.redlined else "#c8a870")

    def _station(self, s: Surface) -> None:
        inner = riveted_panel(s, Rect(1, 0, min(s.width - 2, 60), 6), title="HEARTHSTEAD CENTRAL")
        secs = int(self.t) + 10 * 3600 + 14 * 60
        clock = f"{secs // 3600 % 24:02d}:{secs // 60 % 60:02d}:{secs % 60:02d}"
        draw_nixie(s, inner.x + 6, inner.y, clock, self.t, mode="half")
        y = 7
        s.text(2, y, "DEPARTURES", "bold #e8c060")
        for i, b in enumerate(self.boards):
            if y + 2 + i * 2 < s.height - 3:
                b.draw(s, 2, y + 2 + i * 2)
        self.ticker.draw(s, 0, s.height - 3, s.width)

    def _sky(self, s: Surface) -> None:
        c = PixelCanvas.for_cells(s.width, s.height, self.mode)
        W, H = c.width, c.height
        from ..term.retro import ramp
        sky = ramp(("#f0d8a0", "#e0a868", "#a8684a", "#5a3a3a"), max(2, H))
        for y in range(H):
            c.fill(sky[y], 0, y, W, 1)
        for ship in self.ships:
            ship.draw(c, self.t)
        c.draw(s)
        apply(s, [Sepia(0.5), Vignette(0.5)], self.t)

    def _blueprint(self, s: Surface) -> None:
        c = PixelCanvas.for_cells(s.width, s.height, self.mode)
        blueprint(c, cell=max(3, c.width // 30))
        self._gears(c, "iron")
        c.draw(s)
        s.text(2, s.height - 2, "FIG. 7 — REDUCTION GEAR TRAIN, 18:9:12", "bold #e0f0ff on #1a4a8a")

    def _parlour(self, s: Surface) -> None:
        c = PixelCanvas.for_cells(s.width, s.height, "half")
        parchment(c, seed=2)
        c.draw(s)
        inner = ornate_frame(s, Rect(2, 1, min(s.width - 4, 44), 8), "#4a2a0a", title="THE EMBER EMPORIUM")
        for i, line in enumerate(["Purveyors of fine clockwork,", "gas mantles and aether valves.",
                                  "Est. 1886 · No. 12 Brass Row"]):
            s.text(inner.x + 1, inner.y + 1 + i, line, "#3a2410")
        if s.width > 50 and s.height > 12:
            panel = riveted_panel(s, Rect(48, 1, min(s.width - 50, 28), 8), metal="copper", title="TODAY")
            s.text(panel.x, panel.y + 1, "Tea  ·  4d", "bold #2a1a0a")
            s.text(panel.x, panel.y + 3, "Cogs ·  2s 6d", "bold #2a1a0a")
        apply(s, [Gaslight(0.4)], self.t)


__all__ = ["SteampunkScene", "PAGES"]
