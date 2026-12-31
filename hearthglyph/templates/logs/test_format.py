"""Tests for __TITLE__: every line the format is tried on, and a whole log. Run them with: pytest"""
from pathlib import Path

import pytest

from hearthglyph.bench.logformat import read_format, try_format
from hearthglyph.bench.logs import read_logs

HERE = Path(__file__).parent
OVEN = read_format(HERE / "oven.logformat")


@pytest.mark.parametrize("tried", [pytest.param(t, id=f"line {t.line}") for t in try_format(OVEN)])
def test_a_line(tried):
    assert tried.right is not False, f"{tried.text} should see {tried.wants}, and is read as {tried.event}"


def test_a_whole_log():
    got = read_logs([HERE / "oven.txt"], where="level >= warn", formats=[OVEN])
    assert [e.what for e in got.events] == ["oven-hot", "sign-in-failed", "sign-in-failed", ""]
    assert got.unread == 1                                    # its heading
    assert got.events[-1].message == "oven 2 was turned down\n  by hand, by the baker"
