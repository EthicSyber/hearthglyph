"""Tests for __TITLE__: what the rules should find, and what they shouldn't. Run them with: pytest"""
from pathlib import Path

from hearthglyph.bench.detect import detect_logs
from hearthglyph.bench.sigma import read_rules

HERE = Path(__file__).parent


def found(log):
    """How many times each rule goes off in a log."""
    got = detect_logs([HERE / log], read_rules([HERE / "oven.yml"]))
    return {f.rule.title: f.count for f in got.found}


def test_every_rule_can_be_used():
    got = read_rules([HERE / "oven.yml"])
    assert got.not_used == [] and len(got.rules) == 3


def test_what_they_should_find():
    assert found("oven.jsonl") == {"The oven is far too hot": 1, "Somebody is guessing the code of the door": 1}


def test_what_they_should_leave_alone():
    assert found("quiet.jsonl") == {}                           # one wrong code, and an oven that's hot because it's being cleaned
