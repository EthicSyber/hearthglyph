"""Tests for __TITLE__: every pretend device in the files is tried. Run them with: pytest"""
from pathlib import Path

import pytest

from hearthglyph.bench.checks import CheckError, load_checks
from hearthglyph.bench.checktry import PretendVisit, try_all

HERE = Path(__file__).parent
OURS = [c for c in load_checks(HERE / "checks.json", HERE / "harder.py") if c.source]


@pytest.mark.parametrize("check, attempt", [pytest.param(c, a, id=f"{c.name}: {a.trying.about}") for c, a in try_all(OURS)])
def test_a_pretend_device(check, attempt):
    assert attempt.right is not False, attempt.text


def test_each_says_what_to_do():
    assert OURS and all(c.why and c.fix and c.tries for c in OURS)


def test_only_harmless_questions():
    with pytest.raises(CheckError):
        PretendVisit(6379, {"service": "redis"}).send("FLUSHALL")
