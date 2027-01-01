"""Which computer, account or address stands out, going by the alerts about each.

::

    with LogStore() as store:
        for risk in risk_scores(store.alerts()):
            print(f"{risk.score:.0f}", risk.kind, risk.name, risk.level)

Each alert gives points to the computer, the account and the address it's about: 1 if its rule is ``informational``, 5 ``low``, 20 ``medium``, 50 ``high`` and 100 ``critical``. Half of them are
gone after a day, half of the rest after another, and so on. More alerts from the same rule about the same thing count for half as much each time, so that one noisy rule doesn't add up
to much, and several different ones do. A score's own level goes by the same numbers: four different ``low`` ones make a ``medium``.

Alerts that you've looked at count too: small things that were nothing by themselves are what this is for. What's normal here doesn't.
"""
from __future__ import annotations

import datetime as _dt
import ipaddress
from dataclasses import dataclass, field
from typing import Any, Iterable

from .logstore import Alert

__all__ = ["risk_scores", "Risk", "RiskPart", "RISK_POINTS"]

#: What an alert of each level counts for, when it's new.
RISK_POINTS = {"informational": 1, "low": 5, "medium": 20, "high": 50, "critical": 100}
_KINDS = (("computer", "host"), ("account", "user"), ("address", "address"))


@dataclass
class RiskPart:
    """What one rule adds to a score: its ``points``, from ``times`` alerts, the ``last`` of them then."""
    rule: str
    level: str
    points: float
    times: int
    last: _dt.datetime


@dataclass
class Risk:
    """A ``computer``, an ``account`` or an ``address`` (its ``kind``), with its ``score``, the alerts about it, and what each rule adds."""
    kind: str
    name: str
    score: float
    alerts: list[Alert] = field(default_factory=list)
    parts: list[RiskPart] = field(default_factory=list)

    @property
    def level(self) -> str:
        """How serious that is: as an alert of this level that's new, or more."""
        return next((x for x, points in reversed(RISK_POINTS.items()) if round(self.score, 6) >= points), "informational")

    @property
    def last(self) -> _dt.datetime:
        """When the last of it happened."""
        return max(a.last for a in self.alerts)

    def to_dict(self) -> dict[str, Any]:
        """It, ready for JSON."""
        return {"kind": self.kind, "name": self.name, "score": round(self.score, 1), "level": self.level, "last": self.last.isoformat(), "alerts": [a.number for a in self.alerts],
                "parts": [{"rule": p.rule, "level": p.level, "points": round(p.points, 1), "times": p.times, "last": p.last.isoformat()} for p in self.parts]}


def _itself(address: str) -> bool:
    """Whether an address is a computer's own name for itself, which every computer has."""
    try:
        got = ipaddress.ip_address(address.partition("%")[0])
    except ValueError:
        return False
    return got.is_loopback or got.is_unspecified or bool(getattr(got, "ipv4_mapped", None) and got.ipv4_mapped.is_loopback)        # type: ignore[union-attr]


def risk_scores(alerts: Iterable[Alert], now: _dt.datetime | None = None, half_in: float = 86_400) -> list[Risk]:
    """What stands out, the highest score first. What has less than half a point left is left out.

    :param alerts: the alerts to go by: :meth:`~hearthglyph.bench.logstore.LogStore.alerts`
    :param now: when to work it out for (now, unless you say)
    :param half_in: in how many seconds half of an alert's points are gone
    """
    now = now or _dt.datetime.now(_dt.timezone.utc)
    about: dict[tuple[str, str], list[Alert]] = {}
    for a in alerts:
        for kind, where in _KINDS:
            name = getattr(a, where)
            if name and not (kind == "address" and _itself(name)):
                about.setdefault((kind, name.lower()), []).append(a)
    out = []
    for (kind, _), some in about.items():
        rules: dict[str, list[tuple[float, Alert]]] = {}
        for a in some:
            age = max(0.0, (now - a.last).total_seconds())
            rules.setdefault(a.key or a.rule, []).append((RISK_POINTS.get(a.level, 1) * 0.5 ** min(1000.0, age / half_in), a))
        parts = []
        for each in rules.values():
            each.sort(key=lambda x: -x[0])
            latest = max((a for _, a in each), key=lambda a: a.last)
            parts.append(RiskPart(latest.rule, latest.level, sum(p * 0.5 ** min(n, 1000) for n, (p, _) in enumerate(each)), len(each), latest.last))
        parts.sort(key=lambda p: -p.points)
        score = sum(p.points for p in parts)
        if score >= 0.5:
            latest = max(some, key=lambda a: a.last)
            out.append(Risk(kind, getattr(latest, dict(_KINDS)[kind]), score, sorted(some, key=lambda a: a.last, reverse=True), parts))
    return sorted(out, key=lambda r: (-r.score, r.kind, r.name.lower()))
