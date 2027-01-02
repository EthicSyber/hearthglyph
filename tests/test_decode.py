"""hearthglyph decode: the operations, recipes, magic, analysis, the screen and the command line."""
from __future__ import annotations

import base64
import bz2
import gzip
import json
import lzma
import os
import random
import uuid
import zlib

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import decode_ui
from hearthglyph.bench.decode import (OPS, DecodeError, Recipe, Step, as_text, describe, entropy, file_type,
                                      jwt_parts, magic, op, readability, strings, timestamps, xor_candidates)
from hearthglyph.bench.decode_ui import DecodeScene, RecipeBook
from hearthglyph.errors import HearthKeyError
from hearthglyph.term import App, Store

MSG = b"The quick brown fox jumps over the lazy dog. Meet me at the old mill at noon."
JWT = ("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM"
       "5MDIyfQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c")


# ------------------------------------------------------------------ round trips
@pytest.mark.parametrize("enc,dec,params", [
    ("to_base64", "from_base64", {}), ("to_base64", "from_base64", {"alphabet": "url", "padding": False}),
    ("to_base32", "from_base32", {}), ("to_base58", "from_base58", {}), ("to_base85", "from_base85", {}),
    ("to_base85", "from_base85", {"variant": "base85"}), ("to_hex", "from_hex", {"separator": ":"}),
    ("to_binary", "from_binary", {}), ("to_decimal", "from_decimal", {}), ("to_octal", "from_octal", {}),
    ("url_encode", "url_decode", {}), ("url_encode", "url_decode", {"all_chars": True}),
    ("to_quoted_printable", "from_quoted_printable", {}), ("to_uuencode", "from_uuencode", {}),
    ("gzip", "gunzip", {}), ("deflate", "inflate", {}), ("bzip2", "bunzip2", {}), ("xz", "unxz", {}),
    ("to_utf16le", "from_utf16le", {}), ("to_utf16be", "from_utf16be", {}), ("escape", "unescape", {}),
    ("html_encode", "html_decode", {}), ("html_encode", "html_decode", {"all_chars": True}),
])
def test_every_encoding_comes_back(enc, dec, params):
    for data in (MSG, "Grüße, 東京 & <tags>".encode("utf-8")):
        encoded = OPS[enc](data, **{k: v for k, v in params.items() if k in OPS[enc].params})
        back = OPS[dec](encoded, **{k: v for k, v in params.items() if k in OPS[dec].params})
        assert back == data, (enc, dec)


def test_binary_data_survives_the_byte_encodings():
    blob = bytes(range(256))
    for enc, dec in [("to_base64", "from_base64"), ("to_base32", "from_base32"), ("to_base58", "from_base58"),
                     ("to_base85", "from_base85"), ("to_hex", "from_hex"), ("to_binary", "from_binary"),
                     ("to_uuencode", "from_uuencode"), ("gzip", "gunzip"), ("escape", "unescape")]:
        params = {"all_bytes": True} if enc == "escape" else {}
        assert OPS[dec](OPS[enc](blob, **params)) == blob, enc
    assert OPS["from_base58"](OPS["to_base58"](b"\x00\x00ab")) == b"\x00\x00ab"     # leading zeros kept


def test_forgiving_inputs():
    assert OPS["from_base64"](b"aGVs\nbG8") == b"hello"                 # missing padding, a newline
    assert OPS["from_base64"](b"_-8") == b"\xff\xef"                     # URL-safe, worked out
    assert OPS["from_hex"](b"0x48 \\x65:6c-6c 6f") == b"Hello"
    assert OPS["from_decimal"](b"72,105, 9731") == "Hi☃".encode()
    assert OPS["from_octal"](b"\\110\\151") == b"Hi"
    assert OPS["url_decode"](b"a+b%20c") == b"a b c" and OPS["url_decode"](b"a+b", plus_as_space=False) == b"a+b"
    assert OPS["from_mime_header"](b"=?UTF-8?Q?Gr=C3=BC=C3=9Fe?= aus =?ISO-8859-1?Q?K=F6ln?=") == \
        "Grüße aus Köln".encode()
    assert OPS["from_punycode"](b"xn--bcher-kva.example") == "bücher.example".encode()
    assert OPS["to_punycode"]("bücher.example".encode()) == b"xn--bcher-kva.example"
    assert OPS["unescape"](b"\\x48\\u00e9\\n\\u{1F600}") == "Hé\n😀".encode()
    assert OPS["from_base85"](b"<~87cURD]i,\"Ebo80~>") == b"Hello World!"
    assert OPS["inflate"](zlib.compress(MSG)[2:-4]) == MSG                # raw deflate


@pytest.mark.parametrize("op_id,data,words", [
    ("from_base64", b"ab!c", "'!' isn't a Base64 character"), ("from_base64", b"abcde", "one too many"),
    ("from_hex", b"abc", "pairs"), ("from_hex", b"zz", "'z' isn't a hex digit"),
    ("from_binary", b"0101", "groups of 8"), ("from_binary", b"012", "0s and 1s"),
    ("from_base58", b"0OIl", "isn't a Base58"), ("from_decimal", b"99999999", "too big"),
    ("gunzip", MSG, "isn't gzip"), ("from_mime_header", b"plain", "no =?charset"),
    ("from_punycode", b"example.com", "no xn--"), ("xor", MSG, "needs a key"),
    ("jwt", b"a.b", "three parts"), ("json_pretty", b"{nope", "isn't JSON"), ("uuid", b"nope", "isn't a UUID"),
    ("timestamp", b"-99999999999", "between 1980 and 2100"), ("hmac", MSG, "no hash called"),
    ("from_utf16le", b"\x00\xd8", "From UTF-16LE"), ("bunzip2", b"BZh9nope", "Bunzip2"),
])
def test_failures_say_why(op_id, data, words):
    params = {"algorithm": "nope"} if op_id == "hmac" else {}
    with pytest.raises(DecodeError) as e:
        OPS[op_id](data, **params)
    assert words in str(e.value)


def test_settings_are_checked_and_converted():
    with pytest.raises(DecodeError, match="no setting colour"):
        OPS["xor"](MSG, colour=1)
    assert OPS["rot13"](b"abc", shift="1") == b"bcd"                   # text from a recipe becomes a number
    assert OPS["to_base64"](b"a", padding="false") == b"YQ"
    with pytest.raises(DecodeError, match="whole number"):
        OPS["rot13"](b"abc", shift="lots")
    assert op("From Base64") is OPS["from_base64"] and op("frombase64") is OPS["from_base64"]
    with pytest.raises(HearthKeyError, match="did you mean from_base64"):
        op("frm_base64")


def test_ciphers_hashes_and_structured():
    assert OPS["rot13"](OPS["rot13"](MSG)) == MSG and OPS["rot47"](OPS["rot47"](MSG)) == MSG
    assert OPS["xor"](OPS["xor"](MSG, key="k3y"), key="k3y") == MSG
    assert OPS["xor"](b"\x00\x01", key="ff01", key_format="hex") == b"\xff\x00"
    assert OPS["xor"](b"\x00", key="/w==", key_format="base64") == b"\xff"
    hidden = bytes(b ^ 0x42 for b in MSG)
    assert xor_candidates(hidden)[0][0] == 0x42 and OPS["xor_find"](hidden) == MSG
    assert OPS["md5"](b"abc") == b"900150983cd24fb0d6963f7d28e17f72"
    assert OPS["sha256"](b"abc").startswith(b"ba7816bf") and OPS["crc32"](b"abc") == b"352441c2"
    assert OPS["sha3_256"](b"") .startswith(b"a7ffc6f8") and len(OPS["blake2b"](b"x")) == 128
    assert OPS["hmac"](b"msg", key="key") == b"2d93cbc1be167bcb1637a4a23cbff01a7878f0c50ee833954ea5221bb1b8c628"
    out = json.loads(OPS["jwt"](JWT.encode()))
    assert out["header"]["alg"] == "HS256" and out["claims"]["name"] == "John Doe"
    assert "NOT VERIFIED" in out["signature"] and out["times"]["iat"].startswith("2018-01-18")
    assert jwt_parts(JWT)[1]["sub"] == "1234567890"
    ps = b"powershell -nop -EncodedCommand " + base64.b64encode("Get-Date".encode("utf-16-le"))
    assert OPS["powershell"](ps) == b"Get-Date"
    assert json.loads(OPS["uuid"](b"0190a8e0-2b5c-7c3e-9a7b-3f1e2d4c5b6a"))["made at"].startswith("2024-07-12")
    v1 = json.loads(OPS["uuid"](str(uuid.uuid1(node=0x112233445566)).encode()))
    assert v1["version"] == 1 and v1["node (MAC)"] == "11:22:33:44:55:66"
    assert OPS["json_pretty"](b'{"b":1,"a":[1]}', sort_keys=True).startswith(b'{\n  "a"')
    assert OPS["json_minify"](b'{ "a" : 1 }') == b'{"a":1}'
    assert OPS["reverse"]("añb".encode()) == "bña".encode()


def test_timestamps_every_way():
    assert timestamps("1700000000")["Unix seconds"] == "2023-11-14T22:13:20Z"
    assert timestamps(1700000000123)["Unix milliseconds"].startswith("2023-11-14T22:13:20.123")
    assert timestamps("133497864000000000") == {"Windows FILETIME": "2024-01-15T10:00:00Z"}
    assert timestamps("13349786400000000")["WebKit / Chrome"] == "2024-01-15T10:00:00Z"
    assert timestamps("727005600")["Apple (Cocoa)"] == "2024-01-15T10:00:00Z"
    back = timestamps("2024-01-15T10:00:00Z")
    assert back["Unix seconds"] == "1705312800" and back["Windows FILETIME"] == "133497864000000000"
    assert timestamps("0x65543a00")["Unix seconds"].startswith("2023-11-15")
    with pytest.raises(DecodeError):
        timestamps("soon")


# ------------------------------------------------------------------ analysis
def test_analysis():
    assert entropy(b"") == 0 and entropy(b"aaaa") == 0 and entropy(bytes(range(256))) == 8
    assert file_type(gzip.compress(b"x")) == "gzip" and file_type(b"\x89PNG\r\n\x1a\nxx") == "PNG image"
    assert file_type(b"....ftypisom") == "MP4 / QuickTime media" and file_type(MSG) is None
    assert strings(b"\x00\x01hello\x00ab\x00world!!\x02", 4) == ["hello", "world!!"]
    assert readability(MSG) > 1 > readability(random.Random(4).randbytes(200)) and readability(b"") == 0
    assert readability(base64.b64encode(MSG)) < readability(MSG)
    d = describe(gzip.compress(MSG))
    assert d["file type"] == "gzip" and d["text"] is None and "Gunzip" in d["could be"]
    d = describe(base64.b64encode(MSG))
    assert d["text"] == "ASCII" and "From Base64" in d["could be"] and d["lines"] == 1
    assert describe(random.Random(4).randbytes(2000))["note"].startswith("looks random")
    assert as_text(b"ok\xff") == "ok\\xff"


# ------------------------------------------------------------------ recipes
def test_recipes_parse_run_and_round_trip():
    r = Recipe.parse("from_base64 | xor key=5a key_format=hex\n# gunzip | rot13 shift=3")
    assert [s.op for s in r.steps] == ["from_base64", "xor", "gunzip", "rot13"] and not r.steps[2].enabled
    assert Recipe.parse(r.text()).text() == r.text()
    assert Recipe.parse('xor key="two words"').steps[0].params == {"key": "two words"}
    assert Recipe.parse(Recipe([Step("xor", {"key": "a b"})]).text()).steps[0].params["key"] == "a b"
    hidden = base64.b64encode(bytes(b ^ 0x5A for b in MSG))
    res = Recipe.parse("from_base64 | xor key=5a key_format=hex | # gunzip").run(hidden)
    assert res.ok and res.output == MSG and len(res.steps) == 3
    res = Recipe.parse("from_base64 | gunzip | to_hex").run(b"!!")
    assert not res.ok and res.error == "'!' isn't a Base64 character" and res.output == b"!!"
    assert [s.error for s in res.steps][1:] == ["an earlier step failed"] * 2
    assert Recipe.from_json(r.to_json()).text() == r.text()
    assert Recipe().add("to_base64").add("to_hex").run("hi").output == b"61476b3d"
    with pytest.raises(DecodeError, match="name=value"):
        Recipe.parse("xor secret")
    with pytest.raises(DecodeError, match="no setting"):
        Recipe.parse("xor colour=red")
    with pytest.raises(DecodeError):
        Recipe().add("xor", colour="red")


@pytest.mark.parametrize("make,expect", [
    (lambda m: base64.b64encode(m), "from_base64"),
    (lambda m: base64.urlsafe_b64encode(m).rstrip(b"="), "from_base64"),
    (lambda m: base64.b64encode(m).hex().encode(), "from_hex | from_base64"),
    (lambda m: base64.b64encode(gzip.compress(m)), "from_base64 | gunzip"),
    (lambda m: base64.b64encode(zlib.compress(m.hex().encode())), "from_base64 | inflate | from_hex"),
    (lambda m: base64.b32encode(m), "from_base32"),
    (lambda m: OPS["to_base58"](m), "from_base58"),
    (lambda m: base64.a85encode(m, adobe=True), "from_base85"),
    (lambda m: OPS["url_encode"](m, all_chars=True), "url_decode"),
    (lambda m: " ".join(str(b) for b in m).encode(), "from_decimal"),
    (lambda m: OPS["to_binary"](m), "from_binary"),
    (lambda m: base64.b64encode(bytes(b ^ 0x5A for b in m)), "from_base64 | xor_find"),
    (lambda m: bz2.compress(m), "bunzip2"),
    (lambda m: lzma.compress(m), "unxz"),
    (lambda m: m.decode().encode("utf-16-le"), "from_utf16le"),
    (lambda m: m, ""),
])
def test_magic_finds_the_layers(make, expect):
    found = magic(make(MSG))
    assert found.recipe.text() == expect and found.output == MSG


def test_magic_on_special_shapes_and_noise():
    assert magic(b"xn--bcher-kva.example").output == "bücher.example".encode()
    assert magic(b"&lt;b&gt;hi&lt;/b&gt;").output == b"<b>hi</b>"
    assert magic(JWT).recipe.text() == "jwt"
    ps = b"powershell.exe -enc " + base64.b64encode("Write-Host hi there friend".encode("utf-16-le"))
    assert magic(ps).output == b"Write-Host hi there friend"
    assert magic(os.urandom(300)).recipe.text() == ""                   # noise stays noise
    assert magic(base64.b64encode(os.urandom(20000))).recipe.text() in ("", "from_base64")
    assert magic(b"").recipe.text() == ""


# ------------------------------------------------------------------ the screen
@pytest.fixture
def book():
    return RecipeBook(Store("hg-decode-test"))


def screen(data=b"", recipe=None, book=None, size=(110, 30)):
    scene = DecodeScene(data, recipe, book=book)
    app = App(scene, headless=size)
    app.keymap.standard()
    app.step()
    return app, scene


def test_the_screen_runs_magic_and_shows_each_step(book):
    app, sc = screen(base64.b64encode(gzip.compress(MSG)), book=book)
    assert "no steps yet" in app.snapshot()
    app.feed("ctrl+g")
    app.step()
    shot = app.snapshot()
    assert sc.recipe.text() == "from_base64 | gunzip" and "✓ Gunzip" in shot and "Meet me at the old mill" in shot
    app.feed("up")
    app.step()
    assert sc.selected == 0 and "00000000  1f 8b" in app.snapshot()   # the gzip bytes, as hex
    app.feed("tab", "h")
    app.step()
    assert sc.show_hex is True and sc.focus == "output"


def test_building_a_recipe_by_hand(book):
    secret = base64.b64encode(bytes(b ^ ord("k") for b in MSG))
    app, sc = screen(secret, book=book)
    app.feed("a", *"from base64", "enter")
    app.step()
    assert [s.op for s in sc.recipe.steps] == ["from_base64"]
    app.feed("a", *"xor", "enter")                     # XOR needs a key: asked straight away
    app.step()
    assert type(app.scene).__name__ == "TextPrompt" and "XOR needs a key" in app.snapshot()
    app.feed("ctrl+u", *"key=k colour=red", "enter")   # a mistake keeps the prompt open
    app.step()
    assert type(app.scene).__name__ == "TextPrompt" and "no setting" in app.snapshot()
    app.feed("ctrl+u", *"key=k", "enter")
    app.step()
    assert sc.recipe.steps[1].params == {"key": "k"} and sc.shown == MSG
    app.feed("space")                                  # switch XOR off
    app.step()
    assert not sc.recipe.steps[1].enabled and sc.shown != MSG
    app.feed("space", "alt+up")
    app.step()
    assert [s.op for s in sc.recipe.steps] == ["xor", "from_base64"] and sc.selected == 0
    app.feed("alt+down", "up", "delete")
    app.step()
    assert [s.op for s in sc.recipe.steps] == ["xor"]
    app.feed("enter", "ctrl+u", "enter")               # settings back to the usual
    app.step()
    assert sc.recipe.steps[0].params == {}
    app.feed("ctrl+x")
    app.step()
    assert not sc.recipe.steps


def test_saving_opening_copying_and_typing(book):
    app, sc = screen(b"", "to_base64 | to_hex", book=book)
    assert sc.focus == "input"
    app.feed(*"hi")
    app.step()
    assert sc.shown == b"61476b3d"
    app.feed("ctrl+s", *"b64hex", "enter")
    app.step()
    assert book.names() == ["b64hex"] and RecipeBook(Store("hg-decode-test")).get("b64hex").text() == \
        "to_base64 | to_hex"
    app.feed("ctrl+x", "ctrl+o", *"b64", "enter")
    app.step()
    assert sc.recipe.text() == "to_base64 | to_hex" and sc.name == "b64hex"
    app.feed("ctrl+y")
    app.step()
    assert app.clipboard == "61476b3d"
    app.feed("ctrl+t")
    app.step()
    assert app.clipboard == "to_base64 | to_hex"
    book.delete("b64hex")
    assert book.names() == []


def test_binary_and_large_inputs(book, monkeypatch):
    app, sc = screen(gzip.compress(MSG), book=book)
    assert sc.binary_input is not None and "binary input (gzip" in app.snapshot()
    app.feed("ctrl+g")
    app.step()
    assert sc.shown == MSG
    sc.set_input("aGk=")
    sc.recipe = Recipe.parse("from_base64")
    app.step()
    assert sc.binary_input is None and sc.shown == b"hi"
    monkeypatch.setattr(decode_ui, "LIVE_LIMIT", 3)
    sc.set_input("aGVsbG8=")
    app.step()
    assert sc.shown == b"hi"                           # too big to run on every key: waits for ctrl+r
    app.feed("ctrl+r")
    app.step()
    assert sc.shown == b"hello"


def test_the_help_lists_the_decode_keys(book):
    app, sc = screen(b"x", book=book)
    app.feed("tab", "?")
    app.step()
    assert "Magic: work out the recipe" in app.snapshot()


# ------------------------------------------------------------------ the command line
def test_cli_prints_results(capsysbinary, tmp_path):
    f = tmp_path / "in.txt"
    f.write_bytes(base64.b64encode(gzip.compress(MSG)))
    assert main(["decode", str(f), "--magic"]) == 0
    out = capsysbinary.readouterr()
    assert out.out == MSG and b"recipe: from_base64 | gunzip" in out.err
    assert main(["decode", "--text", "hi", "--recipe", "to_base64 | to_hex separator=:"]) == 0
    assert capsysbinary.readouterr().out == b"61:47:6b:3d"
    assert main(["decode", "--text", "!!", "--recipe", "from_base64"]) == 1
    assert b"step 1 (from_base64): '!' isn't" in capsysbinary.readouterr().err
    assert main(["decode", "--text", "x", "--recipe", "frm_base64"]) == 1
    assert b"did you mean from_base64" in capsysbinary.readouterr().err
    assert main(["decode", str(f), "--describe"]) == 0
    assert json.loads(capsysbinary.readouterr().out)["text"] == "ASCII"
    assert main(["decode", "--list"]) == 0
    listing = capsysbinary.readouterr().out
    assert b"from_base64" in listing and b"Compression" in listing and b"key=''" in listing
    assert main(["decode", str(tmp_path / "missing")]) == 1
    with pytest.raises(SystemExit):
        main(["decode", "a", "b"])


def test_extracting_encoded_text_from_inside_something_else():
    assert OPS["extract"](b"a=1 b=22", pattern=r"b=(\d+)") == b"22"
    assert OPS["extract"](b"x1 x2", pattern=r"x\d", all_matches=True) == b"x1\nx2"
    with pytest.raises(DecodeError, match="matches nothing"):
        OPS["extract"](b"abc", pattern="z")
    with pytest.raises(DecodeError, match="doesn't work"):
        OPS["extract"](b"abc", pattern="(")
    with pytest.raises(DecodeError, match="needs a pattern"):
        OPS["extract"](b"abc")
    inner = base64.b64encode(gzip.compress(MSG)).decode()
    ps = b"powershell.exe -NoP -W Hidden -enc " + base64.b64encode(f"$d='{inner}'".encode("utf-16-le"))
    found = magic(ps)
    assert found.recipe.text() == "powershell | extract_base64 | from_base64 | gunzip" and found.output == MSG
    line = b"GET /x?q=" + base64.b64encode(b"cat /etc/passwd; echo done here") + b" HTTP/1.1"
    assert magic(line).output == b"cat /etc/passwd; echo done here"
    assert OPS["extract_hex"](b"key: 00112233445566778899aabbccddeeff!") == b"00112233445566778899aabbccddeeff"
    with pytest.raises(DecodeError, match="no long base64"):
        OPS["extract_base64"](b"short")
