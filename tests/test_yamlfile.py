"""Reading YAML."""
import random
import time

import pytest

from hearthglyph.term.yamlfile import YamlError, parse_yaml, parse_yaml_all


def test_what_a_rule_file_has():
    got = parse_yaml("""\
# a comment
title: Oven too hot      # another
id: 0123
when: 2026-12-31
detection:
    selection:
        - Image|endswith: '\\oven.exe'
          Level: [1, 'two', "th\\tree", {a: b, c: }]
        - Say: "it's \\"hot\\""
    same_indent:
    - 1
    - -2.5
    - - deeper
      - still
    nothing:
    condition: selection or
        same_indent
text: |
    first
      second

    third
folded: >-
    one
    line

    two
""")
    assert got == {"title": "Oven too hot", "id": "0123", "when": "2026-12-31", "detection": {
        "selection": [{"Image|endswith": "\\oven.exe", "Level": [1, "two", "th\tree", {"a": "b", "c": None}]}, {"Say": 'it\'s "hot"'}],
        "same_indent": [1, -2.5, ["deeper", "still"]], "nothing": None, "condition": "selection or same_indent"},
        "text": "first\n  second\n\nthird\n", "folded": "one line\ntwo"}


@pytest.mark.parametrize("text, want", [
    ("yes", "yes"), ("true", True), ("False", False), ("~", None), ("null", None), ("'null'", "null"), ("0x10", "0x10"), ("007", "007"), ("1.10", "1.10"), ("1.5", 1.5), ("-0", "-0"),
    ("12", 12), ("a#b", "a#b"), ("a #b", "a"), ("a:b", "a:b"), ("http://x/#y", "http://x/#y"), ("''", ""), ("'it''s'", "it's"), (r'"\x41\u00e9\\ \/"', "Aé\\ /"), ("[]", []), ("{}", {}),
    ("[a, [b], 'c, d', ]", ["a", ["b"], "c, d"]), ("{a: 1, 'b': [2]}", {"a": 1, "b": [2]}), ("[a,\n  b, # not this\n  c]", ["a", "b", "c"]), ("", None), ("# only this", None),
    ('"a\n  b\n\n  c"', "a b\nc"), ('"a\\\n   b"', "ab"), ("|+\n a\n\n", "a\n\n"), (">\n a\n b\n", "a b\n"), ("|2\n   a\n", " a\n"), ("\ufeffa: 1", {"a": 1}), ("a: 1\r\nb: 2\r\n", {"a": 1, "b": 2})])
def test_values(text, want):
    got = parse_yaml(text)
    assert got == want and type(got) is type(want)


def test_several_documents():
    assert parse_yaml_all("---\na: 1\n---\n---\nb: 2\n...\n") == [{"a": 1}, {"b": 2}]
    with pytest.raises(YamlError, match="2 documents"):
        parse_yaml("a: 1\n---\nb: 2")


@pytest.mark.parametrize("text, line, says", [
    ("a: 1\na: 2", 2, "twice"), ("{a: 1, a: 2}", 1, "twice"), ("a: &x 1", 1, "&"), ("a: *x", 1, "quotes"), ("a: !!python/object:os.system x", 1, "tags"), ("? a\n: b", 1, r"\?"),
    ("a: 1\n\tb: 2", 2, "tab"), ("a: 'x", 1, "never closed"), ("a: [1, 2", 1, "never closed"), ("a: b: c", 1, "quotes"), ("a:\n    b: 1\n  c: 2", 3, "spaces"), ("a: 1\nb", 2, "key"),
    ("a: 'x' y", 1, "left over"), ('a: "\\q"', 1, "double quotes"), ("a: [1 2, {]", 1, "never closed"), ("a: [1, }", 1, "expected"), ("a: [,]", 1, "comma"), ("- a\nb: 1", 2, "spaces"), ("{?}", 1, r"\?")])
def test_what_it_refuses(text, line, says):
    with pytest.raises(YamlError, match=says) as e:
        parse_yaml(text)
    assert e.value.line == line


def test_nothing_takes_long_or_breaks_it():
    began = time.perf_counter()
    for text in ('a: "' + "x\n" * 50_000, "[" * 50_000, "- " * 50_000, "a: " + "''" * 50_000, "a: [" + "x, " * 50_000 + "]", 'a: "' + "x\\\n" * 50_000 + '"', "a: x\n" + " x\n" * 50_000,
                 "a: >\n" + " x\n\n" * 50_000):
        try:
            parse_yaml(text)
        except YamlError:
            pass
    r = random.Random(7)
    whole = "a: [1, {b: 'c'}]\nd:\n  - \"e\\n\"\n  - f: |\n      g\n    h: >-\n      i\n# j\nk: l # m\n"
    for _ in range(4000):
        text = list(whole)
        for _ in range(r.randrange(1, 6)):
            at = r.randrange(len(text))
            text[at:at + r.randrange(3)] = r.choice(["[", "]", "{", "}", "'", '"', ":", ": ", "- ", " #", "\n", "  ", "\t", "|", ">", "\\", ",", "&", "?"])
        try:
            parse_yaml_all("".join(text))
        except YamlError:
            pass
    assert time.perf_counter() - began < 30
