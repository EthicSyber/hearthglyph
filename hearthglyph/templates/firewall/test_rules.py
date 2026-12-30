"""Tests for __TITLE__: every connection the rules are tried on. Run them with: pytest"""
from pathlib import Path

import pytest

from hearthglyph.bench.rulefile import SYSTEMS, parse_rules, translate
from hearthglyph.bench.ruletry import read_tries, try_rules

HERE = Path(__file__).parent
TEXT = (HERE / "home.rules").read_text(encoding="utf-8")


@pytest.mark.parametrize("tried", [pytest.param(t, id=f"{t.system}: {t.trying.words}") for t in try_rules(TEXT, HERE)])
def test_a_connection(tried):
    assert tried.right is not False, f"line {tried.trying.line}: {tried.verdict}, because of {tried.why}"


@pytest.mark.parametrize("system", SYSTEMS)
def test_every_rule_can_be_kept(system):
    left_out = translate(parse_rules(TEXT, HERE), system, read_tries(TEXT)[1]).left_out
    assert not left_out, [(rule.raw, why) for rule, why in left_out]
