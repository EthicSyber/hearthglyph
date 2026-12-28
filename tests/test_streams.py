"""Conversations put back together: order, repeats, holes and split packets; the HTTP in them; the files
saved; and the screens and command line that show it."""
from __future__ import annotations

import gzip
import json
import random
import struct
import zlib

import pytest

from hearthglyph.bench import streams as streams_module
from hearthglyph.bench.dns import Message, encode_message
from hearthglyph.bench.pcap import Packet, Reassembler, build, decode, read_bytes, summarize, write_pcap
from hearthglyph.bench.streams import Stream, exchanges, safe_name, save_files, streams
from hearthglyph.term import App

T0 = 1765900000.0
C, S = "192.168.1.20", "93.184.216.34"


class Talk:
    """Packets of one TCP conversation, made as it goes. Sides are ``a`` (the client) and ``b``."""

    def __init__(self, sport=50000, dport=80, isn=(1000, 5000), t=T0):
        self.ends = {"a": (C, S, sport, dport), "b": (S, C, dport, sport)}
        self.seq = {"a": isn[0], "b": isn[1]}
        self.t = t
        self.out: list[Packet] = []

    def send(self, side: str, data: bytes = b"", flags: str = "PA", seq: int | None = None, cut: int | None = None) -> "Talk":
        src, dst, sport, dport = self.ends[side]
        at = self.seq[side] if seq is None else seq
        frame = build(src, dst, "tcp", sport, dport, data, flags, seq=at, ack=self.seq["b" if side == "a" else "a"])
        self.t += 0.01
        self.out.append(Packet(self.t, frame if cut is None else frame[:54 + cut], 1, len(frame)))
        if seq is None:
            self.seq[side] += len(data) + ("S" in flags) + ("F" in flags)
        return self

    def open(self) -> "Talk":
        return self.send("a", flags="S").send("b", flags="SA").send("a", flags="A")

    def close(self) -> "Talk":
        return self.send("b", flags="FA").send("a", flags="FA").send("b", flags="A")


def one(packets) -> Stream:
    found = streams(packets)
    assert len(found) == 1
    return found[0]


# ------------------------------------------------------------- putting it together
def test_a_conversation():
    s = one(Talk().open().send("a", b"hello").send("b", b"hi ").send("b", b"there").send("a", b"bye").close().out)
    assert (s.a, s.b, s.opened, s.ended) == (f"{C}:50000", f"{S}:80", True, "closed")
    assert s.data("a") == b"hellobye" and s.data("b") == b"hi there" and not s.missing("a")
    assert [(side, data) for side, _t, data, _m in s.turns()] == [("a", b"hello"), ("b", b"hi there"), ("a", b"bye")]
    text = s.text()
    assert "8 B sent, 8 B back" in text and "→" in text and "  hi there" in text
    assert bytes.fromhex(s.to_dict()["turns"][1]["hex"]) == b"hi there"


@pytest.mark.parametrize("isn", [1000, 2 ** 32 - 700])              # the numbers wrap round part way
@pytest.mark.parametrize("seed", range(8))
def test_any_order_with_repeats_and_overlaps(isn, seed):
    r = random.Random(seed)
    data = bytes(r.randrange(256) for _ in range(3000))
    talk = Talk(isn=(isn, 5000)).open()
    pieces = [(i, data[i:i + 100]) for i in range(0, 3000, 100)]
    pieces += [(i, data[i:i + r.randrange(1, 300)]) for i in (r.randrange(2990) for _ in range(20))]
    r.shuffle(pieces)
    for i, part in pieces:
        talk.send("a", part, seq=isn + 1 + i)
    s = one(talk.out)
    assert s.data("a") == data and s.missing("a") == 0


def test_long_conversations_wrap_more_than_once():
    talk = Talk().open()
    for step in range(12):                                          # a gigabyte at a time, none of it kept
        talk.send("a", b"x", seq=1001 + step * 2 ** 30)
    side = one(talk.out)._sides["a"]
    assert [seg[0] for seg in side.segments] == [side.start + step * 2 ** 30 for step in range(12)]


def test_holes_are_said_and_bounded(monkeypatch):
    talk = Talk().open().send("a", b"one ")
    talk.seq["a"] += 6                                              # six bytes never captured
    s = one(talk.send("a", b"three").out)
    assert s.missing("a") == 6 and s.data("a") == b"one " + bytes(6) + b"three"
    assert "6 bytes weren't captured" in s.text() and "6 B not captured" in s.title()
    monkeypatch.setattr(streams_module, "MAX_HOLE", 1000)
    talk.send("a", b"far away", seq=2 ** 31)
    assert one(talk.out).data("a") == b"one " + bytes(6) + b"three"
    cut = one(Talk().open().send("a", b"x" * 500, cut=20).out)      # captured cut short
    assert cut.data("a") == b"x" * 20 + bytes(480) and cut.missing("a") == 480


def test_starting_part_way_through():
    talk = Talk().send("b", b"middle ").send("a", flags="A").send("b", b"end").send("a", b"\0", flags="A", seq=999)
    s = one(talk.out)
    assert not s.opened and s.a == f"{S}:80" and s.data("a") == b"middle end"


def test_ports_used_again():
    first = Talk().open().send("a", b"first").close()
    again = Talk(isn=(90000, 70000), t=first.t).open().send("a", b"second").send("a", b"oops", "R")
    found = streams(first.out + again.out)
    assert [s.data("a") for s in found] == [b"first", b"second"] and [s.ended for s in found] == ["closed", "reset"]
    twice = Talk().open()                                           # a SYN sent twice is still one
    twice.out.insert(1, twice.out[0])
    assert one(twice.send("a", b"hi").out).data("a") == b"hi"


def test_the_answer_seen_first():
    s = one(Talk().open().send("a", b"hi").out[1:])
    assert s.a == f"{C}:50000" and s.data("a") == b"hi"


def test_udp_and_one_flow():
    ps = [Packet(T0 + i, build(C, S, "udp", 5000 + i % 2, 443, b"m%d" % i), 1, 60) for i in range(6)]
    cap = summarize(ps)
    assert len(streams(cap)) == 2
    flow = next(f for f in cap.flows if f.a.endswith(":5001"))
    (s,) = streams(cap, flow)
    assert [t[2] for t in s.turns()] == [b"m1", b"m3", b"m5"] and s.title().startswith("udp ")


# ------------------------------------------------------------------- split packets
def split(frame: bytes, size: int = 24, ident: int = 7) -> list[bytes]:
    """An Ethernet frame's IP packet in pieces of ``size`` bytes."""
    eth, ip = frame[:14], frame[14:]
    out = []
    if ip[0] >> 4 == 4:
        head, body = ip[:20], ip[20:]
        for i in range(0, len(body), size):
            part, more = body[i:i + size], i + size < len(body)
            out.append(eth + head[:2] + struct.pack("!HHH", 20 + len(part), ident, more << 13 | i // 8) + head[8:] + part)
    else:
        head, body = ip[:40], ip[40:]
        for i in range(0, len(body), size):
            part, more = body[i:i + size], i + size < len(body)
            out.append(eth + head[:4] + struct.pack("!HB", 8 + len(part), 44) + head[7:]
                       + struct.pack("!BBHI", head[6], 0, i | more, ident) + part)
    return out


@pytest.mark.parametrize("ends", [(C, S), ("2001:db8::1", "2001:db8::2")])
@pytest.mark.parametrize("seed", range(4))
def test_split_packets(ends, seed):
    payload = encode_message(Message(id=1, rd=True, questions=[("a-long-name.for-splitting.example.com", "A")]))
    parts = split(build(*ends, "udp", 5555, 53, payload))
    assert len(parts) >= 3
    random.Random(seed).shuffle(parts)
    ps = [Packet(T0 + i / 100, f, 1, len(f)) for i, f in enumerate(parts)]
    r = Reassembler()
    whole = [r.add(p) for p in ps]
    assert whole[:-1] == [None] * (len(ps) - 1)
    d = decode(whole[-1])
    assert (d.src, d.dst, d.sport, d.dport, d.payload) == (*ends, 5555, 53, payload)
    cap = summarize(ps)
    assert cap.count == len(ps) and [q[2] for q in cap.dns] == ["a-long-name.for-splitting.example.com"]
    assert one(ps).data("a") == payload


def test_split_packets_that_never_finish():
    parts = split(build(C, S, "udp", 5555, 53, b"x" * 100))
    r = Reassembler(limit=3)
    assert r.add(Packet(T0, parts[0], 1, 0)) is None and r.ports(decode(Packet(T0, parts[1], 1, 0))) == (5555, 53)
    for f in parts[1:]:                                             # the rest a minute later: not the same one
        assert r.add(Packet(T0 + 60, f, 1, 0)) is None
    for ident in range(10):
        r.add(Packet(T0, split(build(C, S, "udp", 1, 2, b"y" * 100), ident=ident)[0], 1, 0))
    assert len(r._waiting) <= 3 and len(r._ports) <= 3
    assert summarize(Packet(T0, f, 1, len(f)) for f in split(build(C, S, "udp", 5555, 53, b"x" * 100))).flows[0].packets == 5


# -------------------------------------------------------------------------- HTTP
def http(*turns: tuple[str, bytes], close=True, **kw) -> list[Packet]:
    talk = Talk(**kw).open()
    for side, data in turns:
        for i in range(0, len(data), 400):
            talk.send(side, data[i:i + 400])
    return (talk.close() if close else talk).out


def ask(path="/", method="GET", more="", body=b"") -> tuple[str, bytes]:
    return "a", f"{method} {path} HTTP/1.1\r\nHost: files.test\r\n{more}\r\n".encode() + body


def answer(body=b"", more="", status="200 OK", length=True) -> tuple[str, bytes]:
    size = f"Content-Length: {len(body)}\r\n" if length else ""
    return "b", f"HTTP/1.1 {status}\r\n{size}{more}\r\n".encode() + body


def chunked(body: bytes, size=300) -> bytes:
    parts = [body[i:i + size] for i in range(0, len(body), size)]
    return b"".join(b"%x;x=y\r\n%s\r\n" % (len(p), p) for p in parts) + b"0\r\nTrailer: yes\r\n\r\n"


PAGE = b"<p>caf\xc3\xa9</p>\n" * 200


def test_requests_and_answers_on_one_connection():
    raw = zlib.compressobj(wbits=-15)
    turns = [ask("/a.html"), answer(PAGE, "Content-Type: text/html; charset=utf-8\r\n"),
             ask("/b"), answer(chunked(PAGE), "Transfer-Encoding: chunked\r\nContent-Type: text/html\r\n", length=False),
             ask("/c"), answer(gzip.compress(PAGE), "Content-Encoding: gzip\r\n"),
             ask("/d"), answer(chunked(gzip.compress(PAGE)), "Transfer-Encoding: chunked\r\nContent-Encoding: gzip\r\n", length=False),
             ask("/e"), answer(raw.compress(PAGE) + raw.flush(), "Content-Encoding: deflate\r\n"),
             ask("/f", "HEAD"), ("b", b"HTTP/1.1 200 OK\r\nContent-Length: 999\r\n\r\n"),
             ask("/g", "POST", "Content-Length: 5\r\nExpect: 100-continue\r\n", b"a=b&c"),
             ("b", b"HTTP/1.1 100 Continue\r\n\r\n"), answer(b"", status="304 Not Modified", more="Content-Length: 50\r\n", length=False),
             ask("/h"), answer(b"br?", "Content-Encoding: br\r\n"),
             ask("/i"), answer(PAGE, length=False)]
    xs = exchanges(streams(http(*turns)))
    assert [x.path for x in xs] == ["/" + c for c in ("a.html", *"bcdefghi")]
    for x in xs:
        if x.path[1] in "abcdei":
            assert x.response.body == PAGE and x.response.complete and not x.response.note, x.path
    assert xs[0].url == "http://files.test/a.html" and xs[0].type == "text/html" and xs[0].status == 200
    assert xs[5].response.body == b"" and xs[6].request.body == b"a=b&c" and xs[6].status == 304
    assert xs[7].response.body == b"br?" and "still compressed (br)" in xs[7].response.note


def test_several_asked_at_once():
    xs = exchanges(streams(http(ask("/1"), ask("/2"), answer(b"one"), answer(b"two"))))
    assert [(x.path, x.response.body) for x in xs] == [("/1", b"one"), ("/2", b"two")]


def test_bodies_with_something_missing():
    ps = http(ask("/x.bin"), answer(b"z" * 2000), ask("/next"), answer(b"ok"))
    big = [i for i, p in enumerate(ps) if p.data[54:].startswith(b"zzz")]
    xs = exchanges(streams(ps[:big[1]] + ps[big[1] + 1:]))
    assert not xs[0].response.complete and "wasn't captured" in xs[0].response.note and len(xs[0].response.body) == 2000
    assert xs[1].response.body == b"ok" and xs[1].response.complete                # and it carries on after it
    stopped = exchanges(streams(http(ask(), answer(PAGE, length=False), close=False)))[0]
    assert not stopped.response.complete
    unanswered = exchanges(streams(http(ask("/slow"))))[0]
    assert unanswered.response is None and unanswered.status == 0 and unanswered.to_dict()["status"] is None


def test_joining_part_way_through():
    ps = http(answer(b"to nobody"), ask("/x"), answer(b"to x"))[3:]
    xs = exchanges(streams(ps))
    assert [(x.path, x.response.body) for x in xs] == [("", b"to nobody"), ("/x", b"to x")]
    assert all(x.client == f"{C}:50000" for x in xs)


def test_after_an_upgrade_its_no_longer_http():
    xs = exchanges(streams(http(ask("/ws"), ("b", b"HTTP/1.1 101 Switching Protocols\r\n\r\n"), ("a", b"\x81\x02hi"), ("b", b"\x81\x02yo"))))
    assert len(xs) == 1 and xs[0].status == 101 and xs[0].response.body == b""


def test_unpacking_stops_somewhere(monkeypatch):
    monkeypatch.setattr(streams_module, "MAX_BODY", 2 * 1024 * 1024)
    bomb = gzip.compress(bytes(20 * 1024 * 1024))
    r = exchanges(streams(http(ask("/bomb"), answer(bomb, "Content-Encoding: gzip\r\n"))))[0].response
    assert len(r.body) == 2 * 1024 * 1024 and "only its first 2 MB" in r.note
    r = exchanges(streams(http(ask(), answer(b"not gzip", "Content-Encoding: gzip\r\n"))))[0].response
    assert r.body == b"not gzip" and "couldn't be uncompressed" in r.note


def test_nothing_in_it_steers_the_terminal():
    evil = "/\x1b[2J\x9b31m"
    ps = http(("a", f"GET {evil} HTTP/1.1\r\nHost: a\x1b]0;x\x07\r\n\r\n".encode("latin-1")), answer(b"\x1b[31mred"))
    cap = summarize(ps)
    for text in (cap.text(), streams(cap)[0].text(), exchanges(cap)[0].url, json.dumps(cap.to_dict(), ensure_ascii=False)):
        assert "\x1b" not in text and "\x9b" not in text and "\x07" not in text


def test_damaged_conversations_are_never_a_crash():
    r = random.Random(9)
    whole = http(ask("/a"), answer(chunked(gzip.compress(PAGE)), "Transfer-Encoding: chunked\r\nContent-Encoding: gzip\r\n", length=False),
                 ask("/b", "POST", "Content-Length: 5\r\n", b"a=b&c"), answer(PAGE))
    for _ in range(150):
        ps = [p for p in whole if r.random() > 0.05]
        for _ in range(4):
            i = r.randrange(len(ps))
            data = bytearray(ps[i].data)
            data[r.randrange(14, len(data))] = r.randrange(256)
            ps[i] = Packet(ps[i].t, bytes(data), 1, len(data))
        for s in streams(ps):
            s.text()
        exchanges(streams(ps))


# ------------------------------------------------------------------------- files
@pytest.mark.parametrize("name, safe", [
    ("report.pdf", "report.pdf"), ("../../etc/passwd", "passwd"), ("..\\..\\win.ini", "win.ini"), (".bashrc", "bashrc"),
    ("a\x00b\x1b[0m.txt", "a_b_0m.txt"), ("CON.txt", "_CON.txt"), ("nul", "_nul"), ("", "file"), ("...", "file"),
    ("x" * 200 + ".html", "x" * 75 + ".html"), ("C:evil.exe", "C_evil.exe"),
])
def test_safe_names(name, safe):
    assert safe_name(name) == safe


def test_saving_files(tmp_path):
    ps = http(ask("/pics/cat.png?size=2"), answer(b"cat", "Content-Type: image/png\r\n"), ask("/pics/cat.png"), answer(b"cat2"),
              ask("/"), answer(b"<p>", "Content-Type: text/html\r\n"), ask("/get"), answer(b"%PDF", "Content-Type: application/pdf\r\n"),
              ask("/dl"), answer(b"x", 'Content-Disposition: attachment; filename="..%2f../up.exe"\r\n'),
              ask("/%2e%2e%2fescape"), answer(b"y"), ask("/empty"), answer(b""))
    folder = tmp_path / "new" / "found"
    folder.mkdir(parents=True)
    (folder / "index.html").write_bytes(b"mine")
    saved = save_files(exchanges(streams(ps)), folder)
    names = [p.name for p, _x in saved]
    assert names == ["cat.png", "cat-2.png", "index-2.html", "get.pdf", "up.exe", "escape"]
    assert (folder / "index.html").read_bytes() == b"mine" and (folder / "cat-2.png").read_bytes() == b"cat2"
    assert sorted(p.name for p in folder.iterdir()) == sorted([*names, "index.html"]) and len(list(tmp_path.iterdir())) == 1
    from hearthglyph.errors import StorageError
    with pytest.raises(StorageError):
        save_files(exchanges(streams(ps)), folder / "cat.png")


# ------------------------------------------------------------ screens, command line
@pytest.fixture
def path(tmp_path):
    first = http(ask("/a.html"), answer(PAGE, "Content-Type: text/html\r\n"))
    again = http(ask("/b.txt"), answer(b"second time", "Content-Type: text/plain\r\n"), isn=(90000, 80000), t=first[-1].t)
    ping = Packet(T0, build(C, S, "icmp"), 1, 42)
    write_pcap(tmp_path / "web.pcap", [(p.t, p.data) for p in [ping, *first, *again]])
    return tmp_path / "web.pcap"


def test_following_on_the_screen(path, tmp_path):
    from hearthglyph.bench.pcap_ui import ExchangeScene, FollowScene, PcapScene
    sc = PcapScene(str(path))
    app = App(sc, headless=(120, 30))
    app.step()
    assert app.wait_until(lambda: sc.cap is not None, 5)
    app.feed("tab")
    assert "follow" in app.step()
    app.feed("f")
    assert app.wait_until(lambda: isinstance(app.scene, FollowScene), 5)
    shot = app.step()
    assert "GET /a.html HTTP/1.1" in shot and "conversation 1 of 2" in shot and "café" in shot
    app.feed("right", "w", "w")
    shot = app.step()
    assert "second time" in shot and "GET /b.txt" not in shot
    app.feed("h")
    assert "73 65 63 6f 6e 64" in app.step()
    app.feed("s")
    app.step()
    assert app.scene.name == "answered.bin" or "answered.bin" in app.step()
    app.feed("escape")
    app.step()
    app.feed("escape")
    app.step()
    assert app.scene is sc
    app.feed("down", "f")                                           # the ping has nothing to follow
    assert app.wait_until(lambda: "nothing to follow" in app.step(), 5)
    for _ in range(4):
        app.feed("tab")
    app.step()
    assert app.wait_until(lambda: "HTTP" in sc.views, 5)
    shot = app.step()
    assert "HTTP · 2" in shot and "http://files.test/a.html" in shot and "text/plain" in shot
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, ExchangeScene)
    shot = app.step()
    assert "Host: files.test" in shot and "HTTP/1.1 200 OK" in shot and "café" in shot


def test_from_the_command_line(path, tmp_path, capsys):
    from hearthglyph.__main__ import main
    assert main(["pcap", str(path), "--follow"]) == 0
    out = capsys.readouterr().out
    assert out.count("tcp 192.168.1.20:50000 → ") == 2 and "second time" in out
    assert main(["pcap", str(path), "--filter", "icmp", "--follow"]) == 0
    assert "no TCP or UDP conversations" in capsys.readouterr().out
    assert main(["pcap", str(path), "--follow", "--format", "json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 2
    assert main(["pcap", str(path), "--extract", str(tmp_path / "out")]) == 0
    assert "2 files saved" in capsys.readouterr().out and (tmp_path / "out" / "a.html").read_bytes() == PAGE
    assert main(["pcap", str(path), "--extract", str(tmp_path / "out"), "--format", "json"]) == 0
    assert [x["bytes"] for x in json.loads(capsys.readouterr().out)] == [len(PAGE), 11]


def test_a_flows_packets_include_its_split_ones():
    from hearthglyph.bench.pcap_ui import PcapScene
    parts = split(build(C, S, "udp", 5555, 9999, b"x" * 100))
    data = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
    for f in parts:
        data += struct.pack("<IIII", int(T0), 0, len(f), len(f)) + f
    sc = PcapScene(read_bytes(data))
    app = App(sc, headless=(110, 30))
    app.step()
    app.feed("tab", "enter")
    assert "Packets · 5 in" in app.step()
