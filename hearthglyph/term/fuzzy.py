"""Fuzzy matching, the kind command palettes and file finders use.

``"svgm"`` matches ``"Save game"`` because its letters appear in order. Matches score higher
when the letters start words, follow each other, or match case, so the best ones sort first::

    fuzzy_match("sg", "Save game")      # (score, [0, 5]): the matched positions
    fuzzy_match("xyz", "Save game")     # None
    fuzzy_filter("sg", ["Save game", "Settings", "Load game"])   # best first
"""
from __future__ import annotations

from typing import Callable, Iterable, Sequence, TypeVar

T = TypeVar("T")

_SEPARATORS = " _-./\\:·"


def fuzzy_match(query: str, text: str) -> tuple[float, list[int]] | None:
    """Score how well ``query`` matches ``text`` (higher is better), with the matched positions.

    Returns ``None`` when the letters of ``query`` don't all appear in order. An empty query
    matches everything with score 0. Spaces in the query are ignored.
    """
    q = [c for c in query if not c.isspace()]
    if not q:
        return 0.0, []
    lower = text.lower()
    n = len(text)
    # quick reject: every letter must appear in order
    i = 0
    for ch in lower:
        if i < len(q) and ch == q[i].lower():
            i += 1
    if i < len(q):
        return None

    # dynamic programming over (query index, text index) for the best-scoring alignment
    NEG = float("-inf")
    best = [[NEG] * n for _ in q]
    came: list[list[int]] = [[-1] * n for _ in q]
    starts = [j == 0 or text[j - 1] in _SEPARATORS or (text[j].isupper() and text[j - 1].islower())
              for j in range(n)]
    for qi, qc in enumerate(q):
        ql = qc.lower()
        run_best, run_from = NEG, -1            # best score at qi-1 for any j' < j (non-adjacent)
        for j in range(n):
            if qi > 0 and j > 0 and best[qi - 1][j - 1] > run_best:
                run_best, run_from = best[qi - 1][j - 1], j - 1
            if lower[j] != ql:
                continue
            bonus = 1.0
            if starts[j]:
                bonus += 2.0
            if text[j] == qc and qc.isupper():
                bonus += 0.5
            if qi == 0:
                score = bonus - j * 0.05        # earlier is better
                frm = -1
            else:
                adj = best[qi - 1][j - 1] + 2.5 if j > 0 and best[qi - 1][j - 1] > NEG else NEG
                gap = run_best - 0.6 if run_from >= 0 and run_from < j - 1 else NEG
                if j > 0 and best[qi - 1][j - 1] > NEG and adj >= gap:
                    score, frm = adj + bonus, j - 1
                elif gap > NEG:
                    score, frm = gap + bonus, run_from
                else:
                    continue
            best[qi][j] = score
            came[qi][j] = frm
    last = len(q) - 1
    end = max(range(n), key=lambda j: best[last][j])
    if best[last][end] == NEG:
        return None
    score = best[last][end] - (n - len(q)) * 0.01    # shorter texts win ties
    pos = []
    j = end
    for qi in range(last, -1, -1):
        pos.append(j)
        j = came[qi][j]
    return score, pos[::-1]


def fuzzy_filter(query: str, items: Iterable[T], key: Callable[[T], str] = str,
                 limit: int | None = None) -> list[tuple[T, float, list[int]]]:
    """The items that match, best first, as ``(item, score, positions)``.

    With an empty query every item is returned in its original order.
    """
    out = []
    for order, it in enumerate(items):
        m = fuzzy_match(query, key(it))
        if m is not None:
            out.append((-m[0], order, it, m[1], m[0]))
    out.sort(key=lambda r: (r[0], r[1]))
    res = [(it, score, pos) for _, _, it, pos, score in out]
    return res[:limit] if limit is not None else res


def highlight_spans(text: str, positions: Sequence[int]) -> list[tuple[str, bool]]:
    """Split ``text`` into ``(chunk, matched)`` runs, for drawing matched letters differently."""
    marks = set(positions)
    out: list[tuple[str, bool]] = []
    for i, ch in enumerate(text):
        m = i in marks
        if out and out[-1][1] == m:
            out[-1] = (out[-1][0] + ch, m)
        else:
            out.append((ch, m))
    return out


__all__ = ["fuzzy_match", "fuzzy_filter", "highlight_spans"]
