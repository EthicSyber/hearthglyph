"""The dissector kit: descriptions read, what's wrong with one said plainly, messages decoded (over TCP too,
however they're cut up), filters on their fields, the built-in protocols, the screens and the command line."""
from __future__ import annotations

import json
import random
import struct
import time

import pytest

from hearthglyph.bench.capture import Capturer, capture
from hearthglyph.bench.dissect import MAX_MESSAGE, PROTOCOLS, Dissector, built_in, load_protocol, read_protocol, with_built_in
from hearthglyph.bench.filters import parse_filter
from hearthglyph.bench.pcap import Packet, build, decode, read, summarize, write_pcap
from hearthglyph.errors import HearthValueError, StorageError
from hearthglyph.term import App
from test_capture import _send_later, live
from test_streams import C, S, T0, Talk, split

LAMP = {"name": "lamp", "title": "Garden lamps", "on": "udp port 4210", "fields": [
    {"name": "magic", "type": "u16", "expect": "0x4C50", "show": "hex"},
    {"name": "kind", "type": "u8", "names": {"1": "hello", "2": "level"}},
    {"name": "level", "type": "u8", "when": "kind == 2", "unit": "%"},
    {"name": "lamp", "type": "text", "length": "u8"}], "info": "{kind} {lamp} {level}"}


def kit(*fields, **more):
    return read_protocol({"name": "x", "on": "udp port 9999", "fields": list(fields), **more})


def values(data: bytes, *fields, **more):
    """One message's fields: names to values, or its problem."""
    found = kit(*fields, **more).read(data)
    if not found:
        return None
    return found[0].problem or {path: v.value for path, v in found[0].walk() if not v.parts}


def udp(data: bytes, port=4210, t=0.0) -> Packet:
    f = build(C, S, "udp", 5000, port, data)
    return Packet(T0 + t, f, 1, len(f))


# ------------------------------------------------------------- fields
def test_a_described_protocol():
    lamp = read_protocol(LAMP)
    m = lamp.read(b"LP\x02\x50\x05porch")[0]
    assert m.info == "level porch 80 %" and m.get("level") == 80 and m.get("nothing", 5) == 5 and m.size == 10
    assert [(v.name, v.at, v.size, v.text) for v in m.values] == [
        ("magic", 0, 2, "0x4c50"), ("kind", 2, 1, "2 (level)"), ("level", 3, 1, "80 %"), ("lamp", 4, 6, "porch")]
    assert m.lines()[0] == "Garden lamps, 10 bytes" and "  level                80 %" in m.lines()
    assert lamp.read(b"LP\x01\x05porch")[0].info == "hello porch"
    assert lamp.read(b"XX\x01\x05porch") == [] and lamp.read(b"") == []
    assert [x.info for x in lamp.read(b"LP\x01\x01a" + b"LP\x01\x01b")] == ["hello a", "hello b"]
    short = lamp.read(b"LP\x01\x09por")[0]
    assert short.problem == "it ends early, in field 4 (lamp)" and short.get("kind") == 1 and short.info.endswith("lamp)]")
    assert "isn't another message" in lamp.read(b"LP\x01\x01aZZ")[1].problem
    json.dumps(m.to_dict())


@pytest.mark.parametrize("kind, data, value", [
    ("u8", b"\xff", 255), ("i8", b"\xff", -1), ("u16", b"\x01\x02", 0x102), ("u16le", b"\x01\x02", 0x201), ("i24", b"\xff\xff\xfe", -2),
    ("u32", b"\0\0\1\0", 256), ("u48le", b"\1\0\0\0\0\0", 1), ("u64", b"\xff" * 8, 2 ** 64 - 1), ("f32", struct.pack(">f", 1.5), 1.5),
    ("f64le", struct.pack("<d", -2.25), -2.25), ("varint", b"\xac\x02", 300), ("varint", b"\x05", 5), ("ipv4", b"\x0a\0\0\1", "10.0.0.1"),
    ("ipv6", b"\xfe\x80" + bytes(13) + b"\1", "fe80::1"), ("mac", b"\x02\0\0\0\0\x07", "02:00:00:00:00:07"),
    ("uuid", bytes(range(16)), "00010203-0405-0607-0809-0a0b0c0d0e0f"), ("text", "né".encode(), "né"), ("bytes", b"ab", b"ab")])
def test_types(kind, data, value):
    assert values(data, {"name": "v", "type": kind}) == {"v": value}


def test_the_order_of_bytes():
    assert values(b"\1\0\1\0", {"name": "a", "type": "u16"}, {"name": "b", "type": "u16be"}, order="little") == {"a": 1, "b": 256}


def test_how_long_text_is():
    t = {"name": "t", "type": "text"}
    n = {"name": "n", "type": "u8"}
    assert values(b"\4hi", n, {**t, "length": "n // 2"}) == {"n": 4, "t": "hi"}
    assert values(b"\0\2hi", {**t, "length": "u16"}) == {"t": "hi"} and values(b"\2hi", {**t, "length": "varint"}) == {"t": "hi"}
    assert values(b"GET x\r\n", {**t, "until": " "}, {"name": "rest", "type": "text", "until": "\r\n"}) == {"t": "GET", "rest": "x"}
    assert values(b"hi\0\0\0\1", {**t, "until": "\0"}, {"type": "skip", "length": "(4 - at % 4) % 4"}, n) == {"t": "hi", "n": 0}
    assert values(b"h\0i\0", {**t, "encoding": "utf-16-le"}) == {"t": "hi"}
    assert "came to -1" in values(b"\1hi", n, {**t, "length": "n - 2"})
    assert "ends early" in values(b"hi", {**t, "until": "\0"})


def test_bits_flags_and_how_things_read():
    m = kit({"type": "u16", "bits": [{"name": "version", "size": 4}, {"size": 3, "name": "kind", "names": {"5-7": "odd"}}, {"size": 9, "name": "rest"}]},
            {"name": "marks", "type": "u8", "flags": {"0x01": "new", "0x80": "urgent"}}, {"name": "heat", "type": "i16", "scale": 0.1, "unit": "°C"},
            {"name": "when", "type": "u32", "show": "time"}, {"name": "ntp", "type": "u64", "show": "ntp"},
            info="{kind} {marks} {heat}").read(struct.pack("!HBhIQ", 0x4A01 | 0x0400, 0x81, -35, 1765900000, (2_208_988_800 + 1765900000 << 32) + 2 ** 31))[0]
    assert {v.name: v.text for v in m.values} == {
        "version": "4", "kind": "7 (odd)", "rest": "1", "marks": "129 (new, urgent)", "heat": "-3.5 °C",
        "when": "1765900000 (2025-12-16 15:46:40Z)", "ntp": f"{(2_208_988_800 + 1765900000 << 32) + 2 ** 31} (2025-12-16 15:46:40.5Z)"}
    assert m.info == "odd new, urgent -3.5 °C"
    signed = kit({"type": "i8", "bits": [{"name": "a", "size": 1}, {"name": "b", "size": 7, "expect": [1, 2]}]})
    assert signed.read(b"\x81")[0].get("a") == 1 and signed.read(b"\x83") == []


def test_groups_choices_and_repeats():
    fields = [{"name": "n", "type": "u8"}, {"name": "item", "repeat": "n", "fields": [
        {"name": "kind", "type": "u8"}, {"name": "size", "type": "u8"},
        {"length": "size", "fields": [{"switch": "kind", "cases": {"1": [{"name": "word", "type": "text"}], "2,4-6": [{"name": "num", "type": "u16"}],
                                                                   "else": []}}]},
        {"name": "nth", "type": "u8", "when": "index == 1"}]},
        {"name": "same", "type": "u8", "when": "item.size == 1 and n > 1"}]
    m = kit(*fields).read(b"\3" b"\1\2hi" b"\5\3\0\7\xee" b"\x99" b"\x09\1\xff" b"\x07")[0]
    assert not m.problem and [v.value for v in m.find("item.word")] == ["hi"] and m.get("num") == 7 and m.get("nth") == 0x99 and m.get("same") == 7
    assert [v.value for v in m.find("(left over)")] == [b"\xee", b"\xff"]
    assert "past the end of its group" in kit(*fields).read(b"\1\5\1\0")[0].problem
    everything = [{"repeat": "all", "fields": [{"name": "a", "type": "u8"}]}]
    assert [v.value for v in kit(*everything).read(b"\1\2\3")[0].values] == [1, 2, 3]
    word = [{"name": "w", "type": "text", "until": " "}, {"switch": "w", "cases": {"GET": [{"name": "path", "type": "text"}]}}]
    assert values(b"GET /x", *word) == {"w": "GET", "path": "/x"} and values(b"PUT ", *word) == {"w": "PUT"}


@pytest.mark.parametrize("text, value", [("1 + 2 * 3", 7), ("(1 + 2) * 3", 9), ("n - 1", 4), ("n % 2 == 1", 1), ("not n", 0), ("n and 7", 7),
                                         ("0 or n", 5), ("-n + 10", 5), ("n << 2 | 1", 21), ("n ^ 1", 4), ("missing + 1", 1), ("0x10 >> 2", 4),
                                         ("left", 3), ("at", 1), ("dport", 9999), ("7 // 2", 3)])
def test_sums(text, value):
    p = kit({"name": "n", "type": "u8"}, {"name": "missing", "type": "u8", "when": 0}, {"name": "group", "length": 3, "fields": [
        {"name": "t", "type": "u8", "when": f"({text}) == {value}"}, {"name": "rest", "type": "bytes"}]})
    m = p.read(b"\5abc", dport=9999)[0]
    assert not m.problem and m.find("t")


@pytest.mark.parametrize("text", ["__import__('os')", "n()", "n[0]", "2 ** 9", "lambda: 1", "1 < 2 < 3", "n.x()", "f'{n}'", "[1]", "1 if n else 2",
                                  "", "1 +", "n == None", "1e400", "x" * 400, "(" * 250 + ")" * 250])
def test_what_a_sum_cant_be(text):
    with pytest.raises(HearthValueError, match="field 2"):
        kit({"name": "n", "type": "u8"}, {"name": "t", "type": "u8", "when": text})


@pytest.mark.parametrize("text", ["1 // n", "1 % n", "1 << 200", "t * 5", "'a' * 1000000000", "t < 1", "(1 << 120) * (1 << 120)", "1 << -1"])
def test_sums_that_cant_be_worked_out(text):
    m = kit({"name": "n", "type": "u8"}, {"name": "t", "type": "text", "length": 1}, {"name": "b", "type": "bytes", "length": text}).read(b"\0abc")[0]
    assert "can't be worked out" in m.problem


# ------------------------------------------------------------- what's wrong with one
def _without(key):
    return {k: v for k, v in LAMP.items() if k != key}


@pytest.mark.parametrize("data, says", [
    ("{", "isn't JSON: line 1"), ("[]", "one thing in braces"), (_without("name"), "needs a name"), (_without("on"), "which packets"),
    (_without("fields"), "needs to be a list"), ({**LAMP, "fields": []}, "needs some fields"), ({**LAMP, "name": "TCP"}, "needs a name"),
    ({**LAMP, "name": "tcp"}, "already means something"), ({**LAMP, "feilds": []}, "did you mean 'fields'"), ({**LAMP, "on": "prot 5"}, "on: 'prot'"),
    ({**LAMP, "on": "host example.com"}, "use an address"), ({**LAMP, "on": "mqtt"}, "isn't something the filter knows"),
    ({**LAMP, "order": "up"}, "big or little"), ({**LAMP, "info": "{knid}"}, "did you mean 'kind'"), ({**LAMP, "title": 5}, "needs to be text")])
def test_a_file_that_isnt_right(data, says):
    with pytest.raises(HearthValueError) as e:
        read_protocol(data if isinstance(data, str) else json.dumps(data))
    assert says in f"{e.value.message} ({e.value.hint})"


@pytest.mark.parametrize("field, says", [
    ({"name": "a"}, "it needs a type"), ({"name": "a", "type": "u9"}, "isn't a type"), ({"name": "a", "type": "txet"}, "did you mean 'text'"),
    ({"type": "u8"}, "it needs a name"), ({"name": "A", "type": "u8"}, "can't be a name"), ({"name": "left", "type": "u8"}, "already means"),
    ({"name": "a", "type": "u8", "lenght": 1}, "did you mean 'length'"), ({"name": "a", "type": "u8", "length": 1}, "are for text"),
    ({"name": "a", "type": "text", "length": 1, "until": "x"}, "not both"), ({"name": "a", "type": "text", "until": ""}, "the text that ends it"),
    ({"name": "a", "type": "text", "length": "b"}, "no field called 'b'"), ({"name": "a", "type": "text", "length": [1]}, "isn't a sum"),
    ({"name": "a", "type": "u8", "names": {"x": "y"}}, "isn't a number or a range"), ({"name": "a", "type": "u8", "names": {"1": 2}}, "needs to be text"),
    ({"name": "a", "type": "u8", "names": 5}, "what goes with each value"), ({"name": "a", "type": "u8", "flags": ["x"]}, "what each bit means"),
    ({"name": "a", "type": "u8", "show": "octal"}, "hex, time or ntp"), ({"name": "a", "type": "u8", "scale": "2"}, "needs to be a number"),
    ({"name": "a", "type": "text", "show": "hex"}, "are for numbers"), ({"name": "a", "type": "bytes", "expect": "zz"}, "bytes in hex"),
    ({"name": "a", "type": "ipv4", "expect": "1.1.1.1"}, "expect is for"), ({"name": "a", "type": "u8", "expect": "one"}, "isn't a whole number"),
    ({"type": "u8", "bits": [{"name": "a", "size": 3}]}, "its bits come to 3"), ({"type": "u8", "bits": [5]}, "bits 1: it needs a name and a size"),
    ({"type": "text", "bits": []}, "whole number's type"), ({"type": "skip"}, "skip needs a length"), ("u8", "in braces"),
    ({"name": "a", "type": "text", "encoding": "ebcdic"}, "encoding can be"), ({"switch": "1"}, "what goes with each value"),
    ({"switch": "1", "cases": {"1": {}}}, "case 1: fields needs to be a list"), ({"fields": [{"name": "a", "type": "u8"}], "type": "u8"}, "it can have")])
def test_a_field_that_isnt_right(field, says):
    with pytest.raises(HearthValueError) as e:
        kit(field)
    assert says in f"{e.value.message} ({e.value.hint})" and e.value.message.startswith("field 1")


def test_files(tmp_path):
    (tmp_path / "lamp.json").write_text(json.dumps(LAMP), "utf-8")
    assert load_protocol(tmp_path / "lamp.json").path.endswith("lamp.json")
    (tmp_path / "bad.json").write_text('{"name": 5}', "utf-8")
    with pytest.raises(HearthValueError, match="^bad.json: "):
        load_protocol(tmp_path / "bad.json")
    with pytest.raises(StorageError):
        load_protocol(tmp_path / "none.json")
    (tmp_path / "latin.json").write_bytes(b'{"name": "\xe9"}')
    with pytest.raises(HearthValueError, match="UTF-8"):
        load_protocol(tmp_path / "latin.json")
    deep: dict = {"name": "a", "type": "u8"}
    for _ in range(20):
        deep = {"fields": [deep]}
    with pytest.raises(HearthValueError, match="deep"):
        kit(deep)
    with pytest.raises(HearthValueError):
        read_protocol("[" * 100_000)


def test_nothing_runs_away():
    a = {"name": "a", "type": "u8", "when": 0}
    started = time.monotonic()
    assert "more than 2,000" in kit({"repeat": 1_000_000, "fields": [a]}).read(b"abc")[0].problem
    assert "without reading" in kit({"repeat": "all", "fields": [a]}).read(b"abc")[0].problem
    assert "more than it can be" in kit({"name": "b", "type": "bytes", "length": "u32"}).read(b"\xff" * 9)[0].problem
    assert "nothing in it" in kit(a).read(b"abc")[0].problem and "never ends" in kit({"name": "v", "type": "varint"}).read(b"\xff" * 20)[0].problem
    inner: dict = {"repeat": 1000, "fields": [a]}
    for _ in range(6):
        inner = {"repeat": 1000, "fields": [inner]}
    assert "more than 2,000" in kit(inner).read(b"abc")[0].problem
    assert time.monotonic() - started < 5


# ------------------------------------------------------------- over TCP
NOTE = {"name": "note", "on": "tcp port 80", "fields": [{"name": "mark", "type": "u8", "expect": 78}, {"name": "text", "type": "text", "length": "u16"}],
        "info": "{text}"}


def note(text: bytes) -> bytes:
    return b"N" + struct.pack("!H", len(text)) + text


def heard(packets, **kw) -> list[str]:
    return [m.message.info for m in summarize(packets, protocols=[read_protocol(NOTE)], **kw).messages]


@pytest.mark.parametrize("isn", [1000, 2 ** 32 - 60])
@pytest.mark.parametrize("seed", range(6))
def test_messages_over_tcp_however_theyre_cut(isn, seed):
    r = random.Random(seed)
    words = [bytes(r.choice(b"abcdefgh") for _ in range(r.randrange(1, 90))) for _ in range(12)]
    data = b"".join(map(note, words))
    talk = Talk(isn=(isn, 5000)).open()
    cuts = sorted(r.sample(range(1, len(data)), 15))
    pieces = [(a, data[a:b]) for a, b in zip([0, *cuts], [*cuts, len(data)])]
    pieces += [r.choice(pieces) for _ in range(4)] + [(3, data[3:40])]                 # some again, and one overlapping
    if seed:
        r.shuffle(pieces)
    for at, part in pieces:
        talk.send("a", part, seq=isn + 1 + at & 0xFFFFFFFF)
    assert heard(talk.out) == [w.decode() for w in words]


def test_several_in_one_packet_and_both_ways():
    talk = Talk().open().send("a", note(b"one") + note(b"two") + note(b"three")[:4]).send("b", note(b"back")).send("a", note(b"three")[4:])
    cap = summarize(talk.out, protocols=[read_protocol(NOTE)])
    assert [(m.message.info, m.packet) for m in cap.messages] == [("one", 4), ("two", 4), ("back", 5), ("three", 6)]
    assert cap.message_counts == {"note": 4} and cap.flows[0].app == "note" and cap.protocols["note"] == 3


def test_something_missing():
    talk = Talk().open().send("a", note(b"one")).send("a", note(b"a" * 300)[:100])
    talk.seq["a"] += 203                             # the rest of it never seen
    for i in range(40):
        talk.send("a", note(b"later %d" % i))
    got = heard(talk.out)
    assert got[0] == "one" and got[1:] == [f"later {i}" for i in range(40)]
    cut = Talk().open().send("a", note(b"b" * 100), cut=50).send("a", note(b"after"))
    assert heard(cut.out) == ["after"]


def test_what_isnt_it():
    assert heard(Talk().open().send("a", b"GET / HTTP/1.1\r\n\r\n").send("a", note(b"yes")).out) == ["yes"]
    joined = Talk().send("a", b"xxxx").send("a", note(b"part way"))
    assert heard(joined.out) == ["part way"]
    big = {**NOTE, "fields": [{"name": "more", "type": "u8"}, {"name": "text", "type": "text", "length": MAX_MESSAGE}], "info": ""}
    assert "too big" in summarize(Talk().open().send("a", b"abc").out, protocols=[read_protocol(big)]).messages[0].message.problem


def test_a_lot_of_a_big_message():
    talk = Talk().open()
    data = b"".join(note(b"z" * 60_000) for _ in range(5))
    for i in range(0, len(data), 100):
        talk.send("a", data[i:i + 100])
    started = time.monotonic()
    assert len(heard(talk.out)) == 5 and time.monotonic() - started < 10


def test_split_packets_are_whole_first():
    f = build(C, S, "udp", 5000, 4210, b"LP\x01\x78" + b"p" * 120)
    ps = [Packet(T0 + i, x, 1, len(x)) for i, x in enumerate(split(f, 40))]
    cap = summarize(ps, protocols=[read_protocol(LAMP)])
    assert [m.message.get("lamp") for m in cap.messages] == ["p" * 120] and cap.messages[0].packet == len(ps)


# ------------------------------------------------------------- filters
@pytest.mark.parametrize("text, keeps", [
    ("lamp", [0, 1, 2]), ("not lamp", [3]), ("lamp.level", [1, 2]), ("lamp.level > 50", [1]), ("lamp.level <= 50", [2]), ("lamp.level = 80", [1]),
    ("lamp.level != 80", [2]), ("lamp.kind = level", [1, 2]), ("lamp.kind = 1", [0]), ("lamp.kind == HELLO", [0]), ("lamp.magic = 0x4c50", [0, 1, 2]),
    ("lamp.lamp contains ORC", [0, 1]), ("lamp.lamp = Porch", [0, 1]), ("lamp.lamp != porch", [2]), ("lamp.level > 50 or port 53", [1, 3]),
    ("udp and lamp.kind = level and not lamp.lamp = porch", [2]), ("lamp.level contains 8", [1])])
def test_filters_on_fields(text, keeps):
    ps = [udp(b"LP\x01\x05porch"), udp(b"LP\x02\x50\x05porch"), udp(b"LP\x02\x14\x04gate"), udp(b"??", 53)]
    lamp = read_protocol(LAMP)
    f = parse_filter(text, protocols=[lamp])
    for flt in (f, text):
        cap = summarize(ps, filter=flt, protocols=[lamp] if flt is text else ())
        assert [p for p, _d in cap.packets] == [ps[i] for i in keeps]
    loose = f.loose()
    assert not loose.protocols and all(loose(decode(ps[i])) for i in keeps) and str(loose) == text


@pytest.mark.parametrize("text, says", [("lamp.colour", "no field called 'colour'"), ("lamp = 5", "is a protocol"), ("lamp.level >", "needs a value"),
                                        ("lamp.level > high", "needs a number"), ("lantern", "isn't something the filter knows"),
                                        ("lamp.level = and tcp", "needs a value")])
def test_filters_that_arent_right(text, says):
    with pytest.raises(HearthValueError, match=says):
        parse_filter(text, protocols=[read_protocol(LAMP)])


def test_a_filter_sees_the_whole_conversation():
    talk = Talk().open().send("a", note(b"one long note")[:7]).send("a", note(b"one long note")[7:]).send("a", note(b"no"))
    cap = summarize(talk.out, filter="note.text contains long", protocols=[read_protocol(NOTE)])
    assert cap.count == 1 and cap.left_out == 5 and [m.message.info for m in cap.messages] == ["one long note"]


# ------------------------------------------------------------- the built-in ones
def test_the_built_in_ones():
    assert [p.name for p in built_in()] == ["modbus", "mqtt", "ntp", "stun", "wol"] == [p.stem for p in sorted(PROTOCOLS.glob("*.json"))]
    assert all(p.about and p.info and p.by_port for p in built_in())
    mine = read_protocol({**LAMP, "name": "mqtt"})
    assert [p.name for p in with_built_in([mine])] == ["mqtt", "modbus", "ntp", "stun", "wol"] and with_built_in([mine])[0] is mine


def _built_in(name):
    return next(p for p in built_in() if p.name == name)


def test_mqtt():
    def text(s: bytes) -> bytes:
        return struct.pack("!H", len(s)) + s
    connect = b"\x00\x04MQTT\x04\xc2\x00\x3c" + text(b"kitchen") + text(b"anna") + text(b"hunter2")
    publish = text(b"home/porch") + b"\x00\x07" + b"19.5"
    ms = _built_in("mqtt").read(b"\x10" + bytes([len(connect)]) + connect + b"\x32" + bytes([len(publish)]) + publish + b"\xc0\x00"
                                + b"\x82\x0b\x00\x09" + text(b"home/#") + b"\x01" b"\x90\x03\x00\x09\x80")
    assert [m.info for m in ms] == ["CONNECT kitchen", "PUBLISH home/porch 19.5", "PINGREQ", "SUBSCRIBE home/#", "SUBACK"]
    assert ms[0].get("user") == "anna" and "hunter2" not in "\n".join(ms[0].lines()) + json.dumps(ms[0].to_dict())
    assert ms[1].find("qos")[0].label == "at least once" and ms[1].get("id") == 7


def test_ntp():
    ask = struct.pack("!BBbbII4s4Q", 0x23, 0, 6, -20, 0, 0, b"\0\0\0\0", 0, 0, 0, (2_208_988_800 + 1765900000) << 32)
    m = _built_in("ntp").read(ask)[0]
    assert m.info == "version 4 question" and m.find("sent_at")[0].label == "2025-12-16 15:46:40Z" and m.find("set_at")[0].label == "not set"
    assert not m.problem and m.get("precision") == -20


def test_the_published_stun_example():
    """RFC 5769, 2.1."""
    m = _built_in("stun").read(bytes.fromhex(
        "000100582112a442b7e7a701bc34d686fa87dfae802200105354554e207465737420636c69656e74002400046e0001ff80290008932ff9b151263b36"
        "000600096576746a3a68367659202020000800149aeaa70cbfd8cb56781ef2b5b2d3f249c1b571a280280004e57a3bcf"))[0]
    assert m.info == "question" and not m.problem and [v.value for v in m.find("words")] == ["STUN test client", "evtj:h6vY"]
    assert m.find("part.what")[-1].label == "fingerprint"


def test_modbus():
    p = _built_in("modbus")
    ask = p.read(bytes.fromhex("000100000006110300 6b0003".replace(" ", "")), 5000, 502)[0]
    assert ask.info == "unit 17 read registers 107" and ask.get("count") == 3
    reply = p.read(bytes.fromhex("000100000009110306022b00000064"), 502, 5000)[0]
    assert [v.value for v in reply.find("register")] == [555, 0, 100] and not reply.problem
    assert p.read(bytes.fromhex("000100000003118302"), 502, 5000)[0].info == "unit 17 read registers no such address"
    assert p.read(b"\0\1\0\1\0\6", 5000, 502) == []


def test_wake_on_lan():
    m = _built_in("wol").read(b"\xff" * 6 + b"\x02\0\0\0\0\7" * 16 + b"secret")[0]
    assert m.info == "wake 02:00:00:00:00:07" and not m.problem and "secret" not in str(m.to_dict())


def test_damaged_messages_are_never_a_crash():
    r = random.Random(4)
    samples = {"mqtt": b"\x10\x13\0\4MQTT\4\2\0\x3c\0\7kitchen\x30\x07\0\4home1", "ntp": b"\x23" + bytes(47), "wol": b"\xff" * 6 + bytes(96),
               "stun": bytes.fromhex("000100082112a442") + bytes(12) + b"\x80\x22\0\4abcd", "modbus": bytes.fromhex("000100000006110300006b03")}
    for name, data in samples.items():
        p = _built_in(name)
        for _ in range(400):
            bad = bytearray(data)
            for _ in range(r.randrange(1, 5)):
                bad[r.randrange(len(bad))] = r.randrange(256)
            for m in p.read(bytes(bad[:r.randrange(1, len(bad) + 1)]), r.choice((502, 1)), r.choice((502, 1))):
                json.dumps(m.to_dict())
                assert m.lines() and m.info is not None
    d = Dissector()
    for _ in range(300):
        d.add(decode(Packet(0, build(C, S, "tcp", 5000, 1883, r.randbytes(30), "PA", seq=r.randrange(2 ** 32)), 1, 84)))


def test_nothing_in_it_steers_the_terminal():
    cap = summarize([udp(b"LP\x01\x05\x1b[31m")], protocols=[read_protocol({**LAMP, "title": "Lamps\x1b[2J"})])
    assert cap.messages and "\x1b" not in cap.text() + "\n".join(cap.messages[0].message.lines()) + cap.messages[0].message.info


# ------------------------------------------------------------- screens and the command line
@pytest.fixture
def files(tmp_path):
    (tmp_path / "lamp.json").write_text(json.dumps(LAMP), "utf-8")
    ps = [udp(b"LP\x02\x50\x05porch"), udp(b"LP\x01\x04gate", t=1), udp(b"??", 53, t=2)]
    write_pcap(tmp_path / "x.pcap", [(p.t, p.data) for p in ps])
    return tmp_path


def test_the_messages_tab(files):
    from hearthglyph.bench.pcap_ui import TABS, PacketScene, PcapScene
    sc = PcapScene(str(files / "x.pcap"), protocols=[str(files / "lamp.json")])
    app = App(sc, headless=(120, 34))
    app.step()
    assert app.wait_until(lambda: "Packets" in sc.views, 5)
    app.feed(*["tab"] * TABS.index("Messages"))
    shot = app.step()
    assert "Messages · 2" in shot and "level porch 80 %" in shot and "hello gate" in shot
    app.feed("enter")
    app.step()
    shot = app.step()
    assert isinstance(app.scene, PacketScene) and "Garden lamps, 10 bytes" in shot and "2 (level)" in shot
    app.feed("escape")
    app.step()
    sc.tab = TABS.index("Packets")
    assert "Garden lamps level porch 80 %" in app.step()
    # a change to the file, read again
    (files / "lamp.json").write_text(json.dumps({**LAMP, "title": "Lanterns"}), "utf-8")
    app.feed("ctrl+r")
    assert app.wait_until(lambda: "Lanterns level porch" in app.step(), 5)
    (files / "lamp.json").write_text("{", "utf-8")
    app.feed("ctrl+r")
    assert app.wait_until(lambda: "isn't JSON" in app.step(), 5)
    app.feed("enter")
    app.step()
    assert "Lanterns level porch" in app.step()


def test_the_command_line(files, capsys):
    from hearthglyph.__main__ import main
    base = ["pcap", str(files / "x.pcap"), "--protocol", str(files / "lamp.json")]
    assert main([*base, "--format", "text"]) == 0
    assert "Messages (lamp 2)" in capsys.readouterr().out
    assert main([*base, "--messages", "--filter", "lamp.kind = level"]) == 0
    out = capsys.readouterr().out
    assert out.startswith(f"#1 0.000s  {C}:5000 → {S}:4210") and "    level                80 %" in out and "gate" not in out
    assert main([*base, "--messages", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["fields"][3]["value"] == "porch"
    assert main(["pcap", str(files / "x.pcap"), "--messages"]) == 0 and "no messages" in capsys.readouterr().err
    assert main(["pcap", "--protocols", "--protocol", str(files / "lamp.json")]) == 0
    out = capsys.readouterr().out
    assert out.startswith("lamp ") and "mqtt.json" in out
    for bad in (["--protocol", str(files / "none.json")], ["--filter", "lamp"]):
        with pytest.raises(SystemExit):
            main(["pcap", str(files / "x.pcap"), *bad])


@live
def test_live(files):
    word = {"name": "word", "on": "udp port 39971-39972", "fields": [{"name": "text", "type": "text", "length": 5}, {"name": "n", "type": "u8"}]}
    c = Capturer("lo", "word.n = 0x32", count=1, seconds=5, protocols=[read_protocol(word)], write=str(files / "live.pcap")).start()
    _send_later(39971, 4, 0.1)
    c._thread.join(8)
    assert not c.error and c.in_kernel and c.summary.cap.count == 1 and c.summary.cap.messages[0].message.get("text") == "ping "
    assert read(files / "live.pcap").count == 3      # what it had to look at
    _send_later(39972, 3, 0.2)
    got = list(capture("lo", parse_filter("word.n > 0x30", protocols=[read_protocol(word)]), count=2, seconds=5))
    assert [p.data[-1:] for p in got] == [b"1", b"2"]


def test_a_project_of_your_own(tmp_path, capsys):
    import subprocess
    import sys
    from pathlib import Path

    from hearthglyph.__main__ import main
    assert main(["new", str(tmp_path / "my-station"), "--template", "protocol"]) == 0
    assert "--protocol protocol.json" in capsys.readouterr().out
    import os
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=tmp_path / "my-station", env=env,
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and "3 passed" in r.stdout, r.stdout + r.stderr
