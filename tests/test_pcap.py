"""The pcap workbench: reading both capture formats and their link types, decoding, summing up,
and the screens."""
from __future__ import annotations

import io
import json
import struct

import pytest

from hearthglyph.bench.dns import Message, Record, encode_message
from hearthglyph.bench.pcap import (Packet, PcapError, build, decode, http_request, packets, read, read_bytes,
                                    summarize, tls_server_name, write_pcap)
from hearthglyph.term import App

T0 = 1765900000.0
C, S = "192.168.1.20", "93.184.216.34"


def client_hello(name: str) -> bytes:
    """A small TLS 1.2-style ClientHello asking for ``name``."""
    host = name.encode()
    sni = struct.pack("!HBH", len(host) + 3, 0, len(host)) + host
    ext = struct.pack("!HH", 0, len(sni)) + sni + struct.pack("!HH", 0x10, 5) + b"\x00\x03\x02h2"
    body = b"\x03\x03" + b"\x11" * 32 + b"\x00" + struct.pack("!H", 2) + b"\x13\x01" + b"\x01\x00"
    body += struct.pack("!H", len(ext)) + ext
    hs = b"\x01" + len(body).to_bytes(3, "big") + body
    return b"\x16\x03\x01" + struct.pack("!H", len(hs)) + hs


def dns_query(name: str, answer: str | None = None) -> bytes:
    m = Message(id=7, qr=answer is not None, questions=[(name, "A")])
    if answer:
        m.answers = [Record(name + ".", "A", 60, answer)]
    return encode_message(m)


def sample() -> list[tuple[float, bytes]]:
    pk = [build(C, S, "tcp", 50000, 443, flags="S"), build(S, C, "tcp", 443, 50000, flags="SA"),
          build(C, S, "tcp", 50000, 443, flags="A"),
          build(C, S, "tcp", 50000, 443, client_hello("www.example.com")),
          build(C, "198.51.100.7", "tcp", 50001, 80, b"GET /a.html HTTP/1.1\r\nHost: plain.example\r\n\r\n"),
          build(C, "192.168.1.1", "udp", 5555, 53, dns_query("github.com")),
          build("192.168.1.1", C, "udp", 53, 5555, dns_query("github.com", "140.82.121.3")),
          build("2001:db8::20", "2001:db8::1", "udp", 6000, 123, b"\x23" + b"\x00" * 47),
          build(C, S, "icmp")]
    return [(T0 + i * 0.25, p) for i, p in enumerate(pk)]


def _classic(items, order="<", nano=False, linktype=1) -> bytes:
    magic = 0xA1B23C4D if nano else 0xA1B2C3D4
    out = struct.pack(order + "IHHiIII", magic, 2, 4, 0, 0, 65535, linktype)
    for t, data in items:
        sec = int(t)
        frac = int(round((t - sec) * (1e9 if nano else 1e6)))
        out += struct.pack(order + "IIII", sec, frac, len(data), len(data)) + data
    return out


def _ng(items, tsresol=9) -> bytes:
    def block(btype, body):
        body += b"\x00" * (-len(body) % 4)
        n = len(body) + 12
        return struct.pack("<II", btype, n) + body + struct.pack("<I", n)
    out = block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
    out += block(1, struct.pack("<HHI", 1, 0, 0) + struct.pack("<HHB", 9, 1, tsresol) + b"\x00\x00\x00"
                 + struct.pack("<HH", 0, 0))
    for t, data in items[:-1]:
        ticks = int(round(t * 10 ** tsresol))
        out += block(6, struct.pack("<IIIII", 0, ticks >> 32, ticks & 0xFFFFFFFF, len(data), len(data)) + data)
    out += block(3, struct.pack("<I", len(items[-1][1])) + items[-1][1])           # a simple packet block
    return out


# ------------------------------------------------------------------- formats
@pytest.mark.parametrize("data", [
    _classic(sample()), _classic(sample(), ">"), _classic(sample(), nano=True), _ng(sample()),
])
def test_every_format_reads_the_same(data):
    got = list(packets(io.BytesIO(data)))
    assert len(got) == 9 and [p.data for p in got] == [d for _t, d in sample()]
    assert got[1].t == pytest.approx(T0 + 0.25, abs=1e-6)


def test_files_and_their_problems(tmp_path):
    write_pcap(tmp_path / "a.pcap", sample())
    assert read(tmp_path / "a.pcap").count == 9
    (tmp_path / "bad.pcap").write_bytes(b"GIF89a....")
    with pytest.raises(PcapError, match="isn't a packet capture"):
        read(tmp_path / "bad.pcap")
    cut = _classic(sample())[:-30]                          # stopped mid-packet: keep what came before
    assert read_bytes(cut).count == 8
    damaged = bytearray(_classic(sample()))
    struct.pack_into("<I", damaged, 24 + 8, 0x7FFFFFFF)     # an impossible length
    with pytest.raises(PcapError, match="damaged"):
        read_bytes(bytes(damaged))
    from hearthglyph.errors import StorageError
    with pytest.raises(StorageError):
        read(tmp_path / "missing.pcap")


@pytest.mark.parametrize("linktype, wrap", [
    (101, lambda ip: ip),                                                  # raw IP
    (113, lambda ip: b"\x00" * 14 + b"\x08\x00" + ip),                       # Linux cooked
    (276, lambda ip: b"\x08\x00" + b"\x00" * 18 + ip),                       # Linux cooked v2
    (0, lambda ip: struct.pack("<I", 2) + ip),                               # BSD loopback
])
def test_link_types(linktype, wrap):
    ip = build(C, S, "tcp", 1234, 80, b"GET / HTTP/1.1\r\nHost: x.test\r\n\r\n", ethernet=False)
    d = decode(Packet(T0, wrap(ip), linktype, 0))
    assert (d.proto, d.src, d.dst, d.sport, d.dport) == ("tcp", C, S, 1234, 80)


# ------------------------------------------------------------------- decoding
def test_decoding():
    d = decode(Packet(T0, build(C, S, "tcp", 50000, 443, b"hi", flags="PA"), 1, 0))
    assert (d.proto, d.flags, d.payload, d.ip) == ("tcp", "AP", b"hi", 4)
    v6 = decode(Packet(T0, build("2001:db8::1", "2001:db8::2", "udp", 1, 2, b"x"), 1, 0))
    assert (v6.ip, v6.src, v6.proto, v6.payload) == (6, "2001:db8::1", "udp", b"x")
    assert decode(Packet(T0, build(C, S, "icmp"), 1, 0)).info == "echo request"
    tagged = bytearray(build("10.0.0.5", "10.0.0.6", "tcp", 1, 22, flags="S"))
    tagged[12:12] = b"\x81\x00\x00\x0a"                         # a VLAN tag
    assert decode(Packet(T0, bytes(tagged), 1, 0)).dport == 22
    arp = bytes(6) + bytes(6) + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) + bytes(6) + \
        bytes([192, 168, 1, 20]) + bytes(6) + bytes([192, 168, 1, 1])
    a = decode(Packet(T0, arp, 1, 0))
    assert (a.proto, a.info) == ("arp", "who has 192.168.1.1")
    frag = bytearray(build(C, S, "udp", 1, 2, b"x" * 20))
    frag[14 + 6:14 + 8] = struct.pack("!H", 100)                   # a later fragment
    f = decode(Packet(T0, bytes(frag), 1, 0))
    assert f.info == "fragment" and f.sport == 0
    assert decode(Packet(T0, b"\x00" * 5, 1, 0)).proto == ""


def test_what_it_carries():
    assert tls_server_name(client_hello("login.example.org")) == "login.example.org"
    assert tls_server_name(b"\x16\x03\x01\x00\x05garbage") == "" and tls_server_name(b"") == ""
    assert http_request(b"POST /api HTTP/1.1\r\nHost: api.test\r\nX: y\r\n\r\nbody") == ("POST", "/api", "api.test")
    assert http_request(b"HTTP/1.1 200 OK\r\n\r\n") is None and http_request(b"GET nothing") is None


# --------------------------------------------------------------- summing up
def test_summing_up():
    cap = read_bytes(_classic(sample()))
    assert cap.count == 9 and cap.duration == pytest.approx(2.0)
    big = cap.flows[0]
    assert (big.proto, big.a, big.b, big.app, big.packets) == ("tcp", f"{C}:50000", f"{S}:443", "https", 4)
    assert big.names == {"www.example.com"} and big.flags == {"S"}
    assert [n for *_x, n in cap.names] == ["www.example.com", "plain.example/a.html"]
    assert [(c, n, ty, a) for _t, c, n, ty, a in cap.dns] == [(C, "github.com", "A", None),
                                                               (C, "github.com", "A", ["140.82.121.3"])]
    assert cap.protocols["tcp"] == 5 and cap.protocols["dns"] == 2 and cap.protocols["ipv6"] == 1
    assert cap.talkers.most_common(1)[0][0] == C
    sm = cap.summary()
    assert sm["flows"] == 5 and sm["dns_questions"] == 1 and sm["dns_answers"] == 1 and sm["start"].endswith("Z")
    text = cap.text()
    assert "Biggest flows (of 5)" in text and "www.example.com" in text and "github.com A  ×1" in text
    assert json.loads(json.dumps(cap.to_dict()))["flows"][0]["names"] == ["www.example.com"]


def test_who_started_a_flow():
    late = [(T0, build(S, C, "tcp", 443, 50000, flags="SA")), (T0 + 0.1, build(C, S, "tcp", 50000, 443, flags="A"))]
    f = read_bytes(_classic(late)).flows[0]
    assert f.a == f"{C}:50000"                                  # the SYN-ACK came from the server


def test_keeping_only_so_many_packets_but_counting_all():
    items = [(T0 + i, build(C, S, "udp", 1000 + i, 53, b"x")) for i in range(50)]
    cap = summarize(packets(io.BytesIO(_classic(items))), keep=10)
    assert cap.count == 50 and len(cap.packets) == 10 and len(cap.flows) == 50


def test_cut_short_packets_are_counted():
    data = bytearray(_classic(sample()[:1]))
    struct.pack_into("<I", data, 24 + 12, 1500)               # it was 1500 bytes on the wire
    assert read_bytes(bytes(data)).truncated == 1


# ----------------------------------------------------------------- screens
def test_the_screen(tmp_path):
    from hearthglyph.bench.pcap_ui import PacketScene, PcapScene
    path = tmp_path / "t.pcapng"
    path.write_bytes(_ng(sample()))
    sc = PcapScene(str(path))
    app = App(sc, headless=(110, 30))
    app.step()
    assert app.wait_until(lambda: sc.cap is not None, 5)
    shot = app.step()
    assert "9 packets" in shot and "Biggest flows" in shot and "www.example.com" in shot
    app.feed("tab")
    assert "Flows · 5" in app.step()
    app.feed("enter")                                        # the biggest flow's packets
    shot = app.step()
    assert "Packets · 4 in 192.168.1.20:50000" in shot
    app.feed("down", "down", "down", "enter")
    app.step()
    assert isinstance(app.scene, PacketScene)
    shot = app.step()
    assert "TLS hello for www.example.com" in shot and "00000000" in shot
    app.feed("h")
    app.step()
    app.feed("escape")
    app.step()
    app.feed("escape")                                       # back to every packet, and to the flows
    app.step()
    assert sc.flow_filter is None and app.scene is sc and sc.tab == 1          # back on the flows
    app.feed("tab")
    assert "plain.example/a.html" in app.step()
    app.feed("tab")
    assert "140.82.121.3" in app.step()


def test_the_screen_says_when_its_not_a_capture(tmp_path):
    from hearthglyph.bench.pcap_ui import PcapScene
    (tmp_path / "x.pcap").write_bytes(b"nope")
    sc = PcapScene(str(tmp_path / "x.pcap"))
    app = App(sc, headless=(100, 20))
    app.step()
    assert app.wait_until(lambda: sc.error is not None, 5)
    assert "isn't a packet capture" in app.step()


# ------------------------------------------------------------ command line
def test_the_command_line(tmp_path, capsys):
    from hearthglyph.__main__ import main
    path = tmp_path / "t.pcap"
    write_pcap(path, sample())
    assert main(["pcap", str(path), "--format", "text"]) == 0
    assert "Biggest flows (of 5)" in capsys.readouterr().out
    assert main(["pcap", str(path), "--format", "csv"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("proto,a,b,app") and lines[1].endswith('"www.example.com"')
    assert main(["pcap", str(path), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["summary"]["packets"] == 9
    with pytest.raises(SystemExit):
        main(["pcap"])


# ------------------------------------------------------------ names and times
def test_icmp_messages_are_named():
    from hearthglyph.bench.pcap import ICMP6_TYPES
    v6 = (struct.pack("!IHBB", 6 << 28, 8, 58, 1) + bytes(15) + b"\x01" + bytes(14) + b"\x00\x16"
          + bytes([131, 0, 0, 0, 0, 0, 0, 0]))
    d = decode(Packet(0.0, v6, 101, len(v6)))
    assert d.proto == "icmpv6" and d.info == "multicast listener report"
    assert ICMP6_TYPES[143] == "multicast listener report v2"
    v4 = decode(Packet(0.0, build("10.0.0.1", "10.0.0.2", "icmp", ethernet=False), 101, 28))
    assert v4.info == "echo request"


def test_tables_never_show_e_notation():
    from hearthglyph.term.widgets.viewers import _fmt
    assert _fmt(1e-05) == "0.00001" and _fmt(0.000123) == "0.000123" and _fmt(0.0) == "0" and _fmt(2.5) == "2.5"


def test_a_finished_live_capture_is_named_by_its_interface():
    from hearthglyph.bench.pcap_ui import PcapScene
    cap = read_bytes(_ng(sample()))
    cap.path = "live on en0"
    sc = PcapScene(cap)
    app = App(sc, headless=(110, 30))
    shot = app.step()
    assert "live on en0" in shot and "capture ·" not in shot
    for _ in range(4):
        app.feed("tab")
    shot = app.step()
    assert "0.000000" in shot and "e-0" not in shot
