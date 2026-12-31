"""Regular expressions that can't take for ever."""
import random
import re
import time

import pytest

from hearthglyph.term.patterns import Pattern, PatternError


@pytest.mark.parametrize("pattern, fits, doesnt", [
    (r"a{2,3}b", ["xaab", "aaaab"], ["ab"]), (r"^a$", ["a", "a\n"], ["ba", "a\n\n"]), (r"\Aa\Z", ["a"], ["a\n"]), (r"\bcat\b", ["a cat."], ["cats"]), (r"[^\d\s]x", ["ax"], ["1x", " x"]),
    (r"(?i)NET\s+user", ["net  USER"], ["netuser"]), (r"(?i:a)b", ["Ab"], ["AB"]), (r"\\x{1,2}", ["\\x"], ["x"]), (r"a|b|", [""], []), (r"[]a-]", ["]", "-"], ["b"]), (r"a{,2}$", [""], []),
    (r"\x41\u00e9", ["Aé"], ["A"]), (r"(?P<n>a)(?:b)?", ["a"], ["b"]), (r"a{b", ["a{b"], ["ab"]), (r"[[:digit:]]+z", ["12z"], ["z"]), (r"a.c", ["abc"], ["a\nc"])])
def test_what_it_finds(pattern, fits, doesnt):
    p = Pattern(pattern)
    assert all(p.search(x) for x in fits) and not any(p.search(x) for x in doesnt)


def test_the_flags():
    assert Pattern("ab", ignore_case=True).search("xAB") and not Pattern("ab").search("AB")
    assert Pattern("^b$", lines=True).search("a\nb\nc") and not Pattern("^b$").search("a\nb\nc")
    assert Pattern("a.b", dot_all=True).search("a\nb")


@pytest.mark.parametrize("pattern, says", [("(?=a)", "ahead"), ("(?<!a)b", "ahead or behind"), (r"(a)\1", "earlier group"), ("(a", "never closed"), ("a)", "too many"), ("[a", "never closed"), ("*a", "nothing to repeat"),
                                           ("a**", "twice"), ("a++", "isn't done"), ("(?>a)", "isn't done"), ("a{3,2}", "wrong way"), ("[z-a]", "wrong way"), ("a\\", "backslash"), (r"\q", "isn't known"),
                                           ("((a{99}){99}){99}", "too big"), ("(" * 500, "inside each other"), ("a{99999}", "too many times")])
def test_what_it_refuses(pattern, says):
    with pytest.raises(PatternError, match=re.escape(says)):
        Pattern(pattern)


def test_it_finds_what_pythons_own_does():
    r = random.Random(4)
    letters = "ab1_ \nA"

    def one(deep):
        k = r.random()
        if k < .5:
            return re.escape(r.choice(letters)) + r.choice(["", "", "*", "+", "?", "{2}", "{1,3}", "*?"])
        if k < .7:
            return r.choice([".", r"\d", r"\w", r"\S", "[ab]", "[^a]", "[a-z1]"]) + r.choice(["", "*", "+"])
        if k < .8 or deep > 2:
            return r.choice(["^", "$", r"\b", r"\B"])
        return r.choice(["(", "(?:", "(?i:"]) + many(deep + 1) + ")" + r.choice(["", "*", "?"])

    def many(deep=0):
        return "|".join("".join(one(deep) for _ in range(r.randrange(1, 4))) for _ in range(r.choice([1, 1, 2])))
    for _ in range(1500):
        text, flags = many(), r.choice([0, re.I, re.M, re.S])
        theirs, ours = re.compile(text, flags), Pattern(text, flags == re.I, flags == re.M, flags == re.S)
        for _ in range(8):
            s = "".join(r.choice(letters) for _ in range(r.randrange(1, 9)))
            assert ours.search(s) == (theirs.search(s) is not None), (text, s, flags)


def test_no_pattern_takes_long():
    began = time.perf_counter()
    assert not Pattern("(a+)+b").search("a" * 100_000)
    assert not Pattern("(a|a)*b").search("a" * 100_000)
    assert not Pattern(".*.*.*.*x").search(" y" * 50_000)
    r = random.Random(1)
    with pytest.raises(PatternError, match="too long"):                # one made to be as slow as can be is given up
        Pattern("(a|b)*a(a|b){300}c").search("".join(r.choice("ab") for _ in range(100_000)))
    assert time.perf_counter() - began < 20
