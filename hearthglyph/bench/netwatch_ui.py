"""The ``hearthglyph netwatch`` screen: hosts probed every few seconds, with their latency, loss
and a live chart; the network interfaces' traffic; and alerts when something slows, drops or
comes back."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Sequence

from ..errors import HearthglyphException, StorageError
from ..term import App, Keymap, LineChart, Scene, Store, ask_text, key_hints, panel, pick_file, sparkline
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .netwatch import HISTORY, Counters, Watch, human_rate

__all__ = ["NetwatchScene", "run_netwatch", "DEFAULT_TARGETS"]

#: Watched when you haven't chosen any.
DEFAULT_TARGETS = ("1.1.1.1", "dns.google", "github.com")
STORE_KEY = "netwatch"
BADGE = {"up": ("●", "good"), "slow": ("●", "warn"), "down": ("✖", "bad"), "waiting": ("·", "muted")}


def _ms(v: float | None) -> str:
    return "–" if v is None else f"{v:.0f}" if v >= 10 else f"{v:.1f}"


class NetwatchScene(Scene):
    """Watch hosts. ``↑``/``↓`` choose one to chart, ``a`` adds a host (``host`` or ``host:port``),
    ``d`` stops watching it, ``space`` pauses, ``ctrl+s`` saves every sample as CSV, ``ctrl+y``
    copies a summary. The hosts are kept for next time.

    :param prober: what probes (tests pass their own); ``counter_reader``: what reads the
        interfaces' counters
    """

    def __init__(self, targets: Sequence[str] = (), every: float = 2.0, slow_ms: float = 200.0,
                 store: Store | None = None, prober: Callable | None = None,
                 counter_reader: Callable[[], dict] | None = None, keep: bool = True):
        self.store = store or Store("hearthglyph")
        self.keep = keep and not targets
        chosen = list(targets) or self._saved() or list(DEFAULT_TARGETS)
        self.watch = Watch([], slow_ms=slow_ms, timeout=min(3.0, max(0.5, every)), prober=prober)
        for t in chosen:
            try:
                self.watch.add(t)
            except HearthglyphException:
                pass
        self.counters = Counters(counter_reader)
        self.rates: dict[str, tuple[float, float]] = {}
        self.every = every
        self.sel = 0
        self.paused = False
        self.busy = False
        self.chart = LineChart(maxlen=HISTORY, lo=0, unit=" ms")
        self.keymap = Keymap(name="Netwatch")
        self.keymap.add("Add a host", self.add, "a", group="Netwatch", hint="host or host:port")
        self.keymap.add("Stop watching it", self.remove, "d", group="Netwatch")
        self.keymap.add("Pause", self.pause, "space", group="Netwatch")
        self.keymap.add("Save the samples (CSV)", self.save, "ctrl+s", group="Netwatch")
        self.keymap.add("Copy a summary", self.copy, "ctrl+y", group="Netwatch")

    # ------------------------------------------------------------ state
    def _saved(self) -> list[str]:
        try:
            got = self.store.load(STORE_KEY, default={})
        except StorageError:
            return []
        return [str(t) for t in got.get("targets", [])] if isinstance(got, dict) else []

    def _save_targets(self) -> None:
        if not self.keep:
            return
        try:
            self.store.save(STORE_KEY, {"targets": [t.name for t in self.watch.targets]})
        except StorageError:
            pass

    # -------------------------------------------------------------- ticking
    def on_enter(self) -> None:
        self.tick()
        self.app.every(self.every, self.tick)

    def tick(self) -> None:
        if self.paused or self.busy:
            return
        self.busy = True
        watch, counters = self.watch, self.counters

        def work() -> dict:
            watch.round()
            return counters.rates()

        def done(rates: dict) -> None:
            self.busy = False
            self.rates = rates
            self._chart()

        def failed(e: BaseException) -> None:
            self.busy = False
        self.app.run_in_thread(work, on_done=done, on_error=failed, name="netwatch")

    def _chart(self) -> None:
        t = self.selected
        self.chart.clear()
        if t is not None:
            self.chart.title = t.name
            self.chart.set(t.name, [s for s in t.samples if s is not None])

    @property
    def selected(self):
        ts = self.watch.targets
        if not ts:
            return None
        self.sel = max(0, min(self.sel, len(ts) - 1))
        return ts[self.sel]

    # -------------------------------------------------------------- actions
    def add(self) -> None:
        def done(text: str) -> None:
            for part in text.replace(",", " ").split():
                try:
                    self.watch.add(part)
                except HearthglyphException as e:
                    self.app.toast(e.message, "bad")
                    return
            self.sel = len(self.watch.targets) - 1
            self._save_targets()
            self._chart()
        ask_text(self.app, "Watch a host", "A host, or host:port (port 443 unless you say):", on_submit=done)

    def remove(self) -> None:
        t = self.selected
        if t is not None:
            self.watch.remove(t)
            self._save_targets()
            self._chart()

    def pause(self) -> None:
        self.paused = not self.paused

    def save(self) -> None:
        def done(path) -> None:
            lines = ["target,try,ms"]
            for t in self.watch.targets:
                lines += [f"{t.name},{i},{'' if s is None else round(s, 2)}" for i, s in enumerate(t.samples, 1)]
            try:
                Path(path).write_text("\n".join(lines) + "\n", "utf-8")
            except OSError as e:
                self.app.toast(f"couldn't save it: {e.strerror or e}", "bad")
                return
            self.app.toast(f"saved {Path(path).name}")
        pick_file(self.app, mode="save", patterns=["*.csv"], name="netwatch.csv", on_pick=done)

    def copy(self) -> None:
        self.app.copy(self.summary())
        self.app.toast("copied")

    def summary(self) -> str:
        lines = []
        for t in self.watch.targets:
            loss = "–" if t.loss is None else f"{t.loss:.0f}%"
            lines.append(f"{t.name:<28} {t.state:<7} last {_ms(t.last):>5} avg {_ms(t.avg):>5} "
                         f"min {_ms(t.low):>5} max {_ms(t.high):>5} jitter {_ms(t.jitter):>5} loss {loss}")
        return "\n".join(lines) + "\n"

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("up", "down"):
            self.sel += 1 if ev == "down" else -1
            self._chart()
        elif ev in ("escape", "q"):
            self.app.quit()
        else:
            return False
        return True

    # --------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        ts = self.watch.targets
        n_hosts = max(1, len(ts))
        top_h = min(n_hosts + 3, max(5, H // 3))
        side_w = max(30, W // 3)
        state = "paused" if self.paused else f"every {self.every:g}s"
        hosts = panel(s, Rect(0, 0, W, top_h), f"Hosts · {state} · round {self.watch.rounds}")
        hosts.text(2, 0, truncate(f"{'host':<26} {'last':>6} {'avg':>6} {'min':>6} {'max':>6} {'jitter':>6} "
                                  f"{'loss':>5}  recent", hosts.width - 2), th.muted)
        spark_w = max(0, hosts.width - 76)
        for i, t in enumerate(ts[: hosts.height - 1]):
            mark, style = BADGE[t.state]
            y = i + 1
            sel = i == self.sel
            hosts.text(0, y, "▸" if sel else " ", th.accent)
            hosts.text(1, y, mark, getattr(th, style))
            loss = "" if t.loss is None else f"{t.loss:.0f}%"
            row = (f"{t.name[:26]:<26} {_ms(t.last):>6} {_ms(t.avg):>6} {_ms(t.low):>6} {_ms(t.high):>6} "
                   f"{_ms(t.jitter):>6} {loss:>5}")
            hosts.text(3, y, truncate(row, hosts.width - 3), th.accent if sel else th.text)
            if spark_w > 3:
                if t.state == "down" and t.error:
                    hosts.text(76, y, truncate(t.error, spark_w), th.bad)
                else:
                    vals = [v if v is not None else 0 for v in list(t.samples)[-spark_w:]]
                    hosts.text(76, y, sparkline(vals, lo=0) if vals else "", getattr(th, style))
        if not ts:
            hosts.text(2, 1, "no hosts: press a to add one", th.muted)
        chart_box = panel(s, Rect(0, top_h, W - side_w, H - top_h - 1), "Latency" + (
            f" · {self.selected.name}" if self.selected else ""))
        if self.selected is not None and self.selected.answered(HISTORY):
            self.chart.draw(chart_box)
        else:
            msg = "waiting for answers…" if self.selected is not None and self.selected.state == "waiting" else \
                (f"no answers: {self.selected.error or 'nothing came back'}" if self.selected else "")
            chart_box.text(0, 0, truncate(msg, chart_box.width), th.muted)
        side_h = H - top_h - 1
        if_h = max(4, side_h // 2)
        ifs = panel(s, Rect(W - side_w, top_h, side_w, if_h), "Interfaces")
        names = self.counters.busiest(max(1, (if_h - 2) // 2)) or sorted(self.rates)[: max(1, (if_h - 2) // 2)]
        for i, name in enumerate(names):
            rx, tx = self.rates.get(name, (0.0, 0.0))
            y = i * 2
            if y + 1 >= ifs.height:
                break
            ifs.text(0, y, truncate(f"{name}  ↓ {human_rate(rx)}  ↑ {human_rate(tx)}", ifs.width), th.text)
            hist = [a + b for a, b in self.counters.history.get(name, [])][-(ifs.width):]
            ifs.text(0, y + 1, sparkline(hist, lo=0) if hist else "", th.accent)
        if not names:
            ifs.text(0, 0, "no counters from this system", th.muted)
        al = panel(s, Rect(W - side_w, top_h + if_h, side_w, side_h - if_h), "Alerts")
        y = 0
        for a in reversed(self.watch.alerts):
            for j, part in enumerate(wrap(f"{a.when()} {a.text}", al.width)):
                if y >= al.height:
                    break
                al.text(0 if j == 0 else 2, y, truncate(part, al.width), getattr(th, a.level))
                y += 1
        if not self.watch.alerts:
            al.text(0, 0, "none yet", th.muted)
        key_hints(s, H - 1, [("↑↓", "chart"), ("a", "add"), ("d", "remove"), ("space", "pause"),
                             ("ctrl+s", "save CSV"), ("?", "keys"), ("q", "quit")])


def run_netwatch(targets: Sequence[str] = (), every: float = 2.0, slow_ms: float = 200.0, **app_options: Any) -> None:
    """Open the netwatch screen."""
    app = App(NetwatchScene(targets, every, slow_ms), title="netwatch", **app_options)
    app.keymap.standard()
    app.run()
