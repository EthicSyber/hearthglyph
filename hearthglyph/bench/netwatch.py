"""Watching the network: how long hosts take to answer, round after round, how much is lost, and
how much traffic each network interface carries, with alerts when a host slows down, goes down
or comes back.

::

    w = Watch(["github.com", "192.168.1.1:80", "1.1.1.1:53"], slow_ms=150)
    w.round()                                   # probe every host once
    for t in w.targets:
        print(t.name, t.state, t.last, t.avg, t.loss)
    w.alerts                                    # "github.com is down (3 tries)", ...

    c = Counters(); time.sleep(1)
    c.rates()                                   # {"en0": (bytes in/s, bytes out/s), ...}

Latency is the time a TCP connection takes to open (to port 443 unless you say otherwise), so it
works without the administrator rights ping needs, and through firewalls that drop ping.
"""
from __future__ import annotations

import re
import socket
import subprocess
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence

from ..errors import HearthValueError

__all__ = ["Target", "Alert", "Watch", "probe", "parse_target", "Counters", "read_counters", "parse_proc_dev",
           "parse_netstat_ib", "parse_netstat_e", "human_rate", "DEFAULT_PORT", "HISTORY"]

DEFAULT_PORT = 443
HISTORY = 600                                     # samples kept per host


def parse_target(text: str) -> tuple[str, int]:
    """``host``, ``host:port`` or ``[v6]:port`` (port 443 unless given).

    :raises HearthValueError: it isn't a host, or the port isn't 1 to 65535
    """
    t = text.strip()
    m = re.fullmatch(r"\[([^\]]+)\](?::(\d+))?", t) or re.fullmatch(r"([^:\s]+)(?::(\d+))?", t)
    if not m:
        if t.count(":") > 1:                     # a bare IPv6 address
            return t, DEFAULT_PORT
        raise HearthValueError(f"{text!r} isn't a host", hint="like github.com, 192.168.1.1:80 or [2606:4700::1]:443")
    port = int(m.group(2)) if m.group(2) else DEFAULT_PORT
    if not 0 < port < 65536:
        raise HearthValueError(f"port {port} isn't 1 to 65535")
    return m.group(1), port


def probe(host: str, port: int = DEFAULT_PORT, timeout: float = 2.0) -> tuple[float | None, str]:
    """How many milliseconds a TCP connection to ``host:port`` takes to open: ``(ms, "")``, or
    ``(None, why)`` when it can't. A refused connection still answered, so it has a time."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        return None, "no such host"
    fam, _t, _p, _c, addr = infos[0]
    start = time.perf_counter()
    with socket.socket(fam, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        try:
            s.connect(addr)
        except ConnectionRefusedError:
            return (time.perf_counter() - start) * 1000, ""
        except (socket.timeout, TimeoutError):
            return None, "timed out"
        except OSError as e:
            return None, e.strerror or str(e)
    return (time.perf_counter() - start) * 1000, ""


@dataclass
class Alert:
    """Something worth knowing: ``level`` ``bad`` (down), ``warn`` (slow) or ``good`` (back)."""
    t: float
    target: str
    level: str
    text: str

    def when(self) -> str:
        return time.strftime("%H:%M:%S", time.localtime(self.t))


@dataclass
class Target:
    """One host being watched: its ``samples`` (milliseconds, None for no answer), newest last."""
    host: str
    port: int = DEFAULT_PORT
    samples: deque = field(default_factory=lambda: deque(maxlen=HISTORY))
    error: str = ""
    state: str = "waiting"                         # waiting, up, slow, down
    failures: int = 0

    @property
    def name(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return host if self.port == DEFAULT_PORT else f"{host}:{self.port}"

    def answered(self, window: int = 60) -> list[float]:
        return [s for s in list(self.samples)[-window:] if s is not None]

    @property
    def last(self) -> float | None:
        return self.samples[-1] if self.samples else None

    @property
    def avg(self) -> float | None:
        a = self.answered()
        return sum(a) / len(a) if a else None

    @property
    def low(self) -> float | None:
        a = self.answered()
        return min(a) if a else None

    @property
    def high(self) -> float | None:
        a = self.answered()
        return max(a) if a else None

    @property
    def jitter(self) -> float | None:
        """How much the time varies from one answer to the next (the mean difference)."""
        a = self.answered()
        if len(a) < 2:
            return None
        return sum(abs(x - y) for x, y in zip(a, a[1:])) / (len(a) - 1)

    @property
    def loss(self) -> float | None:
        """The share of the last 60 tries with no answer, 0 to 100."""
        recent = list(self.samples)[-60:]
        if not recent:
            return None
        return 100 * sum(1 for s in recent if s is None) / len(recent)

    def to_dict(self) -> dict:
        r = lambda v: None if v is None else round(v, 1)   # noqa: E731
        return {"target": self.name, "state": self.state, "last": r(self.last), "avg": r(self.avg),
                "min": r(self.low), "max": r(self.high), "jitter": r(self.jitter), "loss": r(self.loss),
                "tries": len(self.samples), "error": self.error}


class Watch:
    """Hosts probed round after round. ``slow_ms``: answers slower than this make a host
    ``slow``; ``down_after``: that many tries in a row with no answer make it ``down``.

    :param prober: what probes (:func:`probe` by default; tests pass their own)
    """

    def __init__(self, targets: Iterable[str] = (), slow_ms: float = 200.0, down_after: int = 3,
                 timeout: float = 2.0, prober: Callable[[str, int, float], tuple[float | None, str]] | None = None):
        self.targets: list[Target] = []
        self.slow_ms, self.down_after, self.timeout = slow_ms, down_after, timeout
        self.prober = prober or probe
        self.alerts: deque[Alert] = deque(maxlen=200)
        self.rounds = 0
        for t in targets:
            self.add(t)

    def add(self, text: str) -> Target:
        """Watch another host (``host`` or ``host:port``).

        :raises HearthValueError: it isn't a host, or it's watched already
        """
        host, port = parse_target(text)
        if any(t.host == host and t.port == port for t in self.targets):
            raise HearthValueError(f"{text} is watched already")
        t = Target(host, port)
        self.targets.append(t)
        return t

    def remove(self, target: Target) -> None:
        if target in self.targets:
            self.targets.remove(target)

    def _record(self, t: Target, ms: float | None, error: str, now: float) -> None:
        t.samples.append(ms)
        t.error = error
        before = t.state
        if ms is None:
            t.failures += 1
            if t.failures >= self.down_after:
                t.state = "down"
        else:
            t.failures = 0
            t.state = "slow" if ms > self.slow_ms else "up"
        if t.state == before or before == "waiting" and t.state == "up":
            return
        if t.state == "down":
            self.alerts.append(Alert(now, t.name, "bad", f"{t.name} is down ({error or 'no answer'}, "
                                                         f"{t.failures} tries)"))
        elif t.state == "slow":
            self.alerts.append(Alert(now, t.name, "warn", f"{t.name} is slow: {ms:.0f} ms (over {self.slow_ms:.0f})"))
        elif before in ("down", "slow"):
            self.alerts.append(Alert(now, t.name, "good", f"{t.name} is back: {ms:.0f} ms"))

    def round(self) -> list[Target]:
        """Probe every host once (all at the same time)."""
        targets = list(self.targets)
        if not targets:
            return []
        with ThreadPoolExecutor(max_workers=min(16, len(targets))) as pool:
            got = list(pool.map(lambda t: self.prober(t.host, t.port, self.timeout), targets))
        now = time.time()
        for t, (ms, err) in zip(targets, got):
            self._record(t, ms, err, now)
        self.rounds += 1
        return targets


# ----------------------------------------------------------- interfaces
def parse_proc_dev(text: str) -> dict[str, tuple[int, int]]:
    """Linux's ``/proc/net/dev``: bytes received and sent, by interface."""
    out = {}
    for line in text.splitlines()[2:]:
        if ":" not in line:
            continue
        name, rest = line.split(":", 1)
        f = rest.split()
        if len(f) >= 9:
            out[name.strip()] = (int(f[0]), int(f[8]))
    return out


def parse_netstat_ib(text: str) -> dict[str, tuple[int, int]]:
    """macOS's ``netstat -ibn``: bytes in and out, by interface (from its ``<Link#n>`` rows)."""
    out = {}
    for line in text.splitlines():
        f = line.split()
        if len(f) < 10 or "<Link#" not in line:
            continue
        try:
            out[f[0]] = (int(f[-5]), int(f[-2]))
        except ValueError:
            continue
    return out


def parse_netstat_e(text: str) -> dict[str, tuple[int, int]]:
    """Windows' ``netstat -e``: bytes received and sent, all interfaces together."""
    for line in text.splitlines():
        f = line.split()
        if len(f) == 3 and f[0] == "Bytes" and f[1].isdigit() and f[2].isdigit():
            return {"all": (int(f[1]), int(f[2]))}
    return {}


def read_counters() -> dict[str, tuple[int, int]]:
    """Bytes received and sent so far, by network interface (empty if the system won't say)."""
    def run(cmd: list[str]) -> str:
        try:
            return subprocess.run(cmd, capture_output=True, text=True, encoding="locale", errors="replace", timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return ""
    if sys.platform.startswith("linux"):
        try:
            return parse_proc_dev(Path("/proc/net/dev").read_text("utf-8"))
        except OSError:
            return {}
    if sys.platform == "win32":
        return parse_netstat_e(run(["netstat", "-e"]))
    return parse_netstat_ib(run(["netstat", "-ibn"]))


def human_rate(bytes_per_s: float) -> str:
    """``1.2 MB/s`` and the like."""
    for unit in ("B", "kB", "MB", "GB"):
        if bytes_per_s < 1000 or unit == "GB":
            return f"{bytes_per_s:.0f} {unit}/s" if unit == "B" else f"{bytes_per_s:.1f} {unit}/s"
        bytes_per_s /= 1000
    return ""


class Counters:
    """Interface traffic over time: each :meth:`rates` gives bytes per second in and out since the
    one before, by interface, and keeps a history of them.

    :param reader: what reads the counters (:func:`read_counters`; tests pass their own)
    :param skip: interfaces left out (the loopback ones, by default)
    """

    def __init__(self, reader: Callable[[], dict[str, tuple[int, int]]] | None = None,
                 skip: Sequence[str] = ("lo", "lo0")):
        self.reader = reader or read_counters
        self.skip = set(skip)
        self.history: dict[str, deque] = {}
        self._last = self.reader()
        self._t = time.monotonic()

    def rates(self) -> dict[str, tuple[float, float]]:
        now_counts = self.reader()
        now = time.monotonic()
        dt = max(1e-3, now - self._t)
        out = {}
        for name, (rx, tx) in now_counts.items():
            if name in self.skip or name not in self._last:
                continue
            prx, ptx = self._last[name]
            r = (max(0, rx - prx) / dt, max(0, tx - ptx) / dt)        # counters can wrap or reset
            out[name] = r
            self.history.setdefault(name, deque(maxlen=HISTORY)).append(r)
        self._last, self._t = now_counts, now
        return out

    def busiest(self, n: int = 4) -> list[str]:
        """The interfaces that carried the most lately."""
        totals = {k: sum(a + b for a, b in list(v)[-30:]) for k, v in self.history.items()}
        return [k for k, _ in sorted(totals.items(), key=lambda kv: -kv[1])][:n]
