"""Windows' .evtx files, put together here byte by byte from the published description of the format. No real log is used."""
import datetime as dt
import io
import struct
import time

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench.evtx import EvtxError, read_evtx
from hearthglyph.bench.logs import LogError, LogFile, read_logs

UTC = dt.timezone.utc
START = dt.datetime(2026, 12, 30, 9, 0, tzinfo=UTC)
NOTHING, TEXT, U8, U16, U32, BOOL, BYTES, GUID, TIME, SYSTEMTIME, SID, HEX64, XML = 0, 1, 4, 6, 8, 13, 14, 15, 17, 18, 19, 21, 33
SECURITY = "Microsoft-Windows-Security-Auditing"


def ticks(t):
    return int((t - dt.datetime(1601, 1, 1, tzinfo=UTC)).total_seconds()) * 10_000_000


def text(words):
    return struct.pack("<H", len(words)) + words.encode("utf-16-le")


class Chunk:
    """64 KB being written. A name is written out where it's first used, and pointed at after that; so are templates."""

    def __init__(self, first=1):
        self.b = bytearray(512)
        self.names, self.templates, self.number, self.first, self.last_at = {}, {}, first - 1, first, 512

    def name(self, name, at):
        if name in self.names:
            return struct.pack("<I", self.names[name])
        self.names[name] = at + 4
        return struct.pack("<IIH", at + 4, 0, 0) + text(name) + b"\0\0"

    def element(self, at, tag, attributes, inside, extra=b"\xff\xff"):
        """An element as bytes that will be at ``at``. What's in it: text, a (number, kind, optional) place for a value, or more elements."""
        out = bytes([0x41 if attributes else 1]) + extra + b"\0\0\0\0"
        out += self.name(tag, at + len(out))
        if attributes:
            out += b"\0\0\0\0"
            for n, (name, value) in enumerate(attributes):
                out += bytes([0x46 if n < len(attributes) - 1 else 6])
                out += self.name(name, at + len(out)) + self.piece(value)
        if inside is None:
            return out + b"\3"
        out += b"\2"
        for x in inside if isinstance(inside, list) else [inside]:
            out += self.element(at + len(out), *x, extra=extra) if isinstance(x, tuple) and isinstance(x[0], str) else self.piece(x)
        return out + b"\4"

    @staticmethod
    def piece(x):
        return b"\5\1" + text(x) if isinstance(x, str) else struct.pack("<BHB", 0x0e if len(x) > 2 else 0x0d, x[0], x[1])

    def instance(self, at, key, tree, values):
        """A template with its values, as bytes that will be at ``at``."""
        out = b"\x0c\1" + b"\0\0\0\0"
        if key in self.templates:
            out += struct.pack("<I", self.templates[key])
        else:
            where = self.templates[key] = at + len(out) + 4
            body = b"\x0f\1\1\0"
            body += self.element(where + 24 + len(body), *tree) + b"\0"
            out += struct.pack("<I", where) + bytes(20) + struct.pack("<I", len(body)) + body
        blobs = [v if isinstance(v, bytes) else v(at + len(out) + 4 + 4 * len(values)) for _, v in values]
        return out + struct.pack("<I", len(values)) + b"".join(struct.pack("<HBB", len(b), kind, 0) for (kind, _), b in zip(values, blobs)) + b"".join(blobs)

    def record(self, body, when=START, number=None):
        self.number = self.number + 1 if number is None else number
        size = 24 + len(body) + 4
        self.last_at = len(self.b)
        self.b += b"**\0\0" + struct.pack("<IQQ", size, self.number, ticks(when)) + body + struct.pack("<I", size)

    def event(self, data, event=4624, provider=SECURITY, when=START, channel="Security"):
        """An event as Windows writes them: a template, with the values beside it."""
        names = [n for n, _, _ in data]
        tree = ("Event", [("xmlns", "http://schemas.microsoft.com/win/2004/08/events/event")], [
            ("System", [], [("Provider", [("Name", provider), ("Guid", (0, GUID, True))], None), ("EventID", [], (1, U16)), ("Level", [], (2, U8)), ("Keywords", [], (3, HEX64)),
                            ("TimeCreated", [("SystemTime", (4, TIME))], None), ("EventRecordID", [], (5, U32)), ("Channel", [], channel), ("Computer", [], "PC"),
                            ("Security", [("UserID", (6, SID, True))], None)]),
            ("EventData", [], [("Data", [("Name", n)] if n else [], (7 + i, kind, True)) for i, (n, kind, _) in enumerate(data)])])
        values = [(NOTHING, b""), (U16, struct.pack("<H", event)), (U8, b"\0"), (HEX64, struct.pack("<Q", 0x8020 << 48)), (TIME, struct.pack("<Q", ticks(when) + 1234567)),
                  (U32, struct.pack("<I", self.number + 1)), (NOTHING, b""), *((kind, v) for _, kind, v in data)]
        self.record(b"\x0f\1\1\0" + self.instance(len(self.b) + 28, (provider, event, tuple(names)), tree, values), when)

    def bytes(self, free=None, last=None, magic=b"ElfChnk\0"):
        struct.pack_into("<8sQQQQIII", self.b, 0, magic, self.first, self.number, self.first, last or self.number, 128, self.last_at, free or len(self.b))
        return bytes(self.b).ljust(65536, b"\0")


def evtx(*chunks, dirty=False, count=None):
    head = struct.pack("<8sQQQIHHHH", b"ElfFile\0", 0, max(0, len(chunks) - 1), 99, 128, 1, 3, 4096, len(chunks) if count is None else count)
    return head.ljust(120, b"\0") + struct.pack("<II", dirty, 0) + bytes(4096 - 128) + b"".join(x if isinstance(x, bytes) else x.bytes() for x in chunks)


def sign_in(user, address="203.0.113.9"):
    return [("TargetUserName", TEXT, user.encode("utf-16-le")), ("LogonType", U32, struct.pack("<I", 10)), ("IpAddress", TEXT, address.encode("utf-16-le")),
            ("IpPort", TEXT, "50123".encode("utf-16-le"))]


def read(data):
    return list(read_evtx(io.BytesIO(data)))


def three():
    c = Chunk()
    c.event(sign_in("ana"))
    c.event(sign_in("zoé <b>&\""), when=START + dt.timedelta(minutes=1))
    c.event(sign_in("eve"), event=4625, when=START + dt.timedelta(minutes=2))
    return c


# ------------------------------------------------------------------- what's read
def test_events_become_the_same_fields_as_windows_xml(tmp_path, capsys):
    path = tmp_path / "Security.evtx"
    path.write_bytes(evtx(three()))
    log = LogFile(path)
    a, b, c = log
    assert log.format == "Windows events" and (log.count, log.unread, log.damaged) == (3, 0, 0)
    assert (a.what, a.user, a.address, a.port, a.host, a.log) == ("sign-in", "ana", "203.0.113.9", 50123, "PC", "Windows Security")
    assert a.when == START + dt.timedelta(microseconds=123456) and a.more["event"] == 4624 and a.more["record"] == 1
    assert a.message == "ana signed in (remote desktop)" and a.raw.startswith("<Event xmlns=")
    assert b.user == 'zoé <b>&"' and c.what == "sign-in-failed"
    assert read_logs([tmp_path], 'user = "eve"').events[0].more["event"] == 4625
    assert main(["logs", str(path), "--filter", "what = sign-in", "--format", "text"]) == 0
    assert "ana signed in" in capsys.readouterr().out


def test_every_kind_of_value():
    c = Chunk()
    when = struct.pack("<8H", 2026, 12, 3, 30, 9, 5, 7, 89)
    values = [("a", TEXT, "x\0".encode("utf-16-le")), ("b", 2, "caf\xe9".encode("cp1252")), ("c", 3, b"\xff"), ("d", U8, b"\xff"), ("e", 5, b"\xfe\xff"), ("f", U16, b"\xfe\xff"),
              ("g", 7, b"\xfd\xff\xff\xff"), ("h", U32, b"\xfd\xff\xff\xff"), ("i", 9, b"\xff" * 8), ("j", 10, b"\xff" * 8), ("k", 11, struct.pack("<f", 1.5)),
              ("l", 12, struct.pack("<d", 0.1)), ("m", BOOL, b"\1\0\0\0"), ("n", BOOL, bytes(4)), ("o", BYTES, b"\xde\xad"), ("p", GUID, bytes(range(16))), ("q", 16, b"\x10\0\0\0"),
              ("r", TIME, struct.pack("<Q", ticks(START))), ("s", SYSTEMTIME, when), ("t", SID, b"\1\2\0\0\0\0\0\5" + struct.pack("<II", 32, 544)), ("u", 20, b"\xff\0\0\0"),
              ("v", HEX64, b"\0\1\0\0\0\0\0\0"), ("w", 0x88, struct.pack("<3I", 1, 2, 3)), ("x", 99, b"\1\2"), ("y", U32, b"\1"), ("z", TIME, b"\xff" * 8)]
    c.event(values, event=9, provider="Test")
    (e,) = LogFile(io.BytesIO(evtx(c)))
    got = [str(e.more.get(n, "")) for n, _, _ in values]
    assert got == ["x", "café", "-1", "255", "-2", "65534", "-3", "4294967293", "-1", "18446744073709551615", "1.5", "0.1", "true", "false", "DEAD",
                   "{03020100-0504-0706-0809-0a0b0c0d0e0f}", "0x10", "2026-12-30T09:00:00.0000000Z", "2026-12-30T09:05:07.0890000Z", "S-1-5-32-544", "0xff", "0x100", "1, 2, 3",
                   "0102", "01", ""]


def test_lists_and_what_isnt_there():
    c = Chunk()
    c.event([("", 0x81, "one\0two\0".encode("utf-16-le")), ("", NOTHING, b""), ("", TEXT, "last".encode("utf-16-le"))], event=9, provider="Test")
    (r,) = read(evtx(c))
    assert "<EventData><Data>one</Data><Data>two</Data><Data>last</Data></EventData>" in r.xml and "<Security/>" in r.xml and "Guid" not in r.xml


def test_an_element_with_one_thing_in_it():
    c = Chunk()
    tree = ("Event", [], [("Programs", [], [("Program", [], (0, 0x81))])])
    c.record(b"\x0f\1\1\0" + c.instance(len(c.b) + 28, "t", tree, [(0x81, "a\0b\0".encode("utf-16-le"))]))
    assert read(evtx(c))[0].xml == "<Event><Programs><Program>a</Program><Program>b</Program></Programs></Event>"


def test_events_without_a_template_and_xml_as_a_value():
    c = Chunk()
    # Forwarded events are written out whole, and then an element is two bytes shorter
    c.record(b"\x0f\1\1\0" + c.element(len(c.b) + 28, "Event", [("a", "1")], [("System", [], "x < y")], extra=b"") + b"\0")
    at = len(c.b) + 28
    c.record(b"\x0f\1\1\0" + c.instance(at, "outer", ("Event", [], [("UserData", [], (0, XML))]), [(XML, lambda a: b"\x0f\1\1\0" + c.element(a + 4, "Inner", [], "in", extra=b"") + b"\0")]))
    assert [r.xml for r in read(evtx(c))] == ['<Event a="1"><System>x &lt; y</System></Event>', "<Event><UserData><Inner>in</Inner></UserData></Event>"]


# ------------------------------------------------------------- damaged, or in use
def test_damage_in_the_middle_loses_only_that():
    c = three()
    whole = bytearray(evtx(c))
    second = whole.index(b"**\0\0", whole.index(b"**\0\0") + 4)
    whole[second:second + 4] = b"oops"
    assert [r.number for r in read(bytes(whole))] == [1, 0, 3]
    log = LogFile(io.BytesIO(bytes(whole)), "s.evtx")
    a, lost, b = log
    assert log.damaged == 1 and lost.when is None and "damaged" in lost.message and b.user == "eve"
    got = read_logs([LogFile(io.BytesIO(bytes(whole)), "s.evtx")])
    assert len(got.events) == 3 and "s.evtx: it's damaged in 1 place" in got.problems[0]


def test_one_that_says_nothing_sensible_keeps_its_number_and_time():
    c = Chunk()
    c.record(b"\x0f\1\1\0\x33\x33")
    (e,) = LogFile(io.BytesIO(evtx(c)))
    assert e.when == START and e.more == {"record": 1} and e.message == "event 1 is damaged, and can't be read"


def test_a_file_copied_while_windows_wrote_to_it():
    c = three()
    c.event(sign_in("new"))
    free = c.last_at                                                   # the last one isn't counted yet
    assert [r.number for r in read(evtx(c.bytes(free=free, last=3)))] == [1, 2, 3]
    assert [r.number for r in read(evtx(c.bytes(free=free, last=3), dirty=True))] == [1, 2, 3, 4]
    data = bytearray(evtx(c, dirty=True))
    data[4096 + len(c.b) - 4:4096 + len(c.b)] = bytes(4)               # nor is it all there, but for its last bytes
    assert [r.number for r in read(bytes(data))] == [1, 2, 3, 4]
    assert [r.number for r in read(evtx(three(), dirty=True, count=0))] == [1, 2, 3]


def test_older_events_left_behind_arent_shown_again():
    c = three()
    free = len(c.b)
    c.number = 0
    c.event(sign_in("old"))
    c.number = 3
    assert [r.number for r in read(evtx(c.bytes(free=free), dirty=True))] == [1, 2, 3]


def test_parts_that_are_empty_cut_short_or_not_a_log():
    late = Chunk(first=4)
    late.event(sign_in("late"))
    assert [r.number for r in read(evtx(three(), bytes(65536), late))] == [1, 2, 3, 4]
    assert [r.number for r in read(evtx(three(), late)[:4096 + 65536 + len(late.b)])] == [1, 2, 3, 4]
    assert [r.number for r in read(evtx(three(), b"\1\2\3\4" * 16384, count=1))] == [1, 2, 3]                  # what was on the disk, after the log's end
    assert [r.number for r in read(evtx(three(), b"\1\2\3\4" * 16384))] == [1, 2, 3, 0]
    assert [r.number for r in read(evtx(three().bytes(magic=b"\0" * 8)))][:3] == [1, 2, 3]


def test_what_isnt_one(tmp_path):
    with pytest.raises(EvtxError, match="isn't an .evtx"):
        read(b"hello")
    short = tmp_path / "short.evtx"
    short.write_bytes(b"ElfFile\0" + bytes(90))
    with pytest.raises(LogError, match="only the beginning"):
        read_logs([short])
    assert read(evtx()) == [] and read(evtx(bytes(65536))) == []


# ---------------------------------------------------------------- made to do harm
def test_a_file_that_unfolds_without_end():
    # A template of thousands of places, each for the same long value, over and over
    c = Chunk()
    many = 6000
    tree = ("Event", [], [(0, TEXT)] * many)
    c.record(b"\x0f\1\1\0" + c.instance(len(c.b) + 28, "t", tree, [(TEXT, b"x\0" * 8000)]))
    for _ in range(300):
        c.record(b"\x0f\1\1\0" + c.instance(len(c.b) + 28, "t", tree, [(TEXT, b"x\0" * 8)]))
    start = time.monotonic()
    got = read(evtx(c))
    assert time.monotonic() - start < 20 and got[0].xml == "" and sum(len(r.xml) for r in got) <= 40_000_000


def test_a_template_inside_itself():
    c = Chunk()
    at = len(c.b) + 24 + 4
    body = b"\x0c\1\0\0\0\0" + struct.pack("<I", at + 10)
    inner = b"\x0f\1\1\0" + body + struct.pack("<I", 0) + b"\0"
    c.record(b"\x0f\1\1\0" + body + bytes(20) + struct.pack("<I", len(inner)) + inner + struct.pack("<I", 0))
    assert read(evtx(c))[0].xml == ""


def test_names_and_values_cant_add_tags():
    c = Chunk()
    c.record(b"\x0f\1\1\0" + c.element(len(c.b) + 28, "Event", [("a b='1'><x", '"/><Fake>')], "</Event><Event>", extra=b"") + b"\0")
    assert read(evtx(c))[0].xml == '<Event a_b__1___x="&quot;/&gt;&lt;Fake&gt;">&lt;/Event&gt;&lt;Event&gt;</Event>'
