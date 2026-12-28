"""The packet filter language: what each test keeps, how they join, and what's said when a filter
can't be read."""
from __future__ import annotations

import json
import struct

import pytest

from hearthglyph.bench.capture import Capturer
from hearthglyph.bench.filters import PORT_NAMES, Filter, parse_filter
from hearthglyph.bench.pcap import Packet, build, decode, read, read_bytes, summarize, write_pcap
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App

T0 = 1765900000.0


def pk(src="10.0.0.5", dst="93.184.216.34", proto="tcp", sport=40000, dport=443, payload=b"", flags="A", **kw):
    data = build(src, dst, proto, sport, dport, payload, flags, **kw)
    return Packet(T0, data, 1, len(data))


ARP = Packet(T0, b"\xff" * 6 + b"\x02\x00\x00\x00\x00\x01" + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1)
             + b"\x02\x00\x00\x00\x00\x01" + bytes([192, 168, 1, 9]) + b"\x00" * 6 + bytes([192, 168, 1, 1]), 1, 42)
#: One of each, by name, so a filter can be checked by what it leaves
KINDS = {
    "web": pk(),
    "syn": pk(flags="S"),
    "synack": pk("93.184.216.34", "10.0.0.5", sport=443, dport=40000, flags="SA"),
    "data": pk(payload=b"x" * 1200, flags="PA"),
    "alt": pk("192.168.1.9", "10.0.0.5", dport=8080),
    "dns": pk("10.0.0.5", "10.0.0.1", "udp", 5555, 53, b"q" * 30),
    "ntp": pk("10.0.0.5", "10.0.0.1", "udp", 5555, 123, b"q" * 48),
    "ping": pk("10.0.0.5", "10.0.0.1", "icmp"),
    "ping6": pk("fe80::1", "fe80::2", "icmp"),
    "web6": pk("2001:db8::1", "2001:db8::2"),
    "arp": ARP,
}
DECODED = {k: decode(p) for k, p in KINDS.items()}


def kept(text: str, **kw) -> set[str]:
    f = parse_filter(text, **kw)
    return {k for k, d in DECODED.items() if f(d)}


ALL = set(KINDS)
TCP = {"web", "syn", "synack", "data", "alt", "web6"}


@pytest.mark.parametrize("text, names", [
    ("", ALL),
    ("tcp", TCP), ("udp", {"dns", "ntp"}), ("arp", {"arp"}), ("ip6", {"ping6", "web6"}),
    ("icmp", {"ping", "ping6"}), ("icmp6", {"ping6"}), ("ip and icmp", {"ping"}),
    # addresses and networks
    ("host 93.184.216.34", {"web", "syn", "synack", "data"}), ("src 93.184.216.34", {"synack"}),
    ("dst host 93.184.216.34", {"web", "syn", "data"}), ("host 10.0.0.1,192.168.1.1", {"dns", "ntp", "ping", "arp"}),
    ("net 192.168.0.0/16", {"alt", "arp"}), ("src net 192.168.1.77/24", {"alt", "arp"}),
    ("dst net 192.168.0.0/16", {"arp"}), ("net fe80::/10", {"ping6"}), ("net 0.0.0.0/0", ALL - {"ping6", "web6"}),
    ("host 2001:DB8:0::1", {"web6"}), ("host fe80::1%en0", {"ping6"}),
    # ports
    ("port 443", {"web", "syn", "synack", "data", "web6"}), ("src port 443", {"synack"}), ("port 53,123", {"dns", "ntp"}),
    ("port 53 , 123", {"dns", "ntp"}), ("dst port 8000-9000", {"alt"}), ("port http", {"alt"}), ("port dns,8080", {"dns", "alt"}),
    # sizes
    ("len > 1000", {"data"}), ("len>=42 and arp", {"arp"}), ("len != 42 and arp", set()), ("payload = 0 and tcp", TCP - {"data"}),
    ("payload > 40", {"data", "ntp"}), ("payload <= 30 and udp", {"dns"}), ("payload == 0", TCP - {"data"}),
    # flags
    ("syn", {"syn", "synack"}), ("syn and not ack", {"syn"}), ("psh", {"data"}), ("rst or fin or urg", set()),
    # joining
    ("not tcp", ALL - TCP), ("not not arp", {"arp"}), ("!tcp && !udp", {"ping", "ping6", "arp"}),
    ("arp or udp and port 53", {"arp", "dns"}), ("(arp or udp) and not port 53", {"arp", "ntp"}),
    ("not (tcp or udp or icmp)", {"arp"}), ("((arp))||(port 8080)", {"arp", "alt"}),
    ("udp port 53", {"dns"}), ("not udp port 53", ALL - {"dns"}), ("ip6 host fe80::1", {"ping6"}),
    ("tcp dst net 10.0.0.0/8", {"synack", "alt"}), ("udp src 10.0.0.5 port 53", {"dns"}), ("TCP PORT 8080", {"alt"}),
])
def test_what_a_filter_keeps(text, names):
    assert kept(text) == names


@pytest.mark.parametrize("text, problem", [
    ("net 10.0.0.0", "how big the network is"), ("net 10.0.0.0/33", "isn't a network"), ("net office/8", "isn't a network"),
    ("host 10.0.0.0/8", "is a network"), ("host 1.2.3", "isn't an IP address"), ("host fe80:::1", "isn't an IP address"),
    ("host", "'host' needs a value"), ("src and tcp", "'src' needs a value"), ("dst port", "'dst port' needs a value"),
    ("port 80,", "after the comma"), ("port 80, or arp", "after the comma"), ("port = 80", "'port' needs a value"),
    ("port 90-80", "run backwards"), ("port 1-70000", "1 to 65535"), ("port 80-", "1 to 65535"), ("port 80x", "1 to 65535"),
    ("port gopher", "no port called 'gopher'"), ("port ²", "needs a value|1 to 65535|no port called"),
    ("len", "comparison"), ("len 100", "comparison"), ("len > big", "comparison"), ("len > -1", "comparison"),
    ("(tcp", "no '\\)' after it"), ("tcp)", "no '\\(' before it"), ("()", "nothing between"), (")", "needs something before"),
    ("tcp and", "'and' needs something after"), ("or tcp", "'or' needs something before"), ("not", "'not' needs something after"),
    ("tcp & udp", "'&' isn't something"), ("port 80 443", "'443' isn't something"), ("(" * 5000 + "tcp", "deep"),
])
def test_what_it_says_when_it_cannot_be_read(text, problem):
    with pytest.raises(HearthValueError, match=problem):
        parse_filter(text)


def test_a_very_long_filter():
    f = parse_filter(" or ".join(f"port {n}" for n in range(1, 5000)))
    assert f(DECODED["web"]) and not f(DECODED["arp"])
    assert parse_filter("not " * 5001 + "arp")(DECODED["web"])


def test_hosts_by_name():
    asked = []

    def lookup(name):
        asked.append(name)
        if name == "gone.example":
            raise OSError("no such name")
        return ["93.184.216.34", "2001:db8::2", "fe80::2%en0"]
    assert kept("host example.com", lookup=lookup) == {"web", "syn", "synack", "data", "web6", "ping6"}
    assert kept("src example.com", lookup=lookup) == {"synack"} and asked == ["example.com"] * 2
    assert kept("host 10.0.0.1 and udp", lookup=lookup) == {"dns", "ntp"} and len(asked) == 2      # addresses don't ask
    with pytest.raises(HearthValueError, match="couldn't look up 'gone.example'"):
        parse_filter("host gone.example", lookup=lookup)
    with pytest.raises(HearthValueError, match="couldn't look up"):
        parse_filter("host nothing.example", lookup=lambda name: [])


def test_the_filter_itself():
    f = parse_filter("  tcp or arp ")
    assert str(f) == "tcp or arp" and f and not parse_filter("") and not Filter()
    assert parse_filter("tcp && !port 80").tree == parse_filter("TCP and not port 80").tree
    assert PORT_NAMES["http"] == (80, 8080) and PORT_NAMES["dhcp"] == (67, 68)
    assert Capturer("en0", f).filter is f


# ------------------------------------------------------- sizes and split packets
def test_sizes_are_those_on_the_wire():
    whole = KINDS["data"]
    d = decode(Packet(T0, whole.data[:60], 1, whole.length))         # captured cut short
    assert d.length == whole.length and d.size == 1200 and len(d.payload) == 6
    assert parse_filter("len > 1000 and payload = 1200")(d)
    padded = build("10.0.0.5", "10.0.0.1", "udp", 1, 2, b"hi") + b"\x00" * 20
    assert decode(Packet(T0, padded, 1, len(padded))).size == 2


@pytest.mark.parametrize("offset, port", [(0, 53), (185, 0)])
def test_split_ipv6_packets_have_ports_only_in_the_first_piece(offset, port):
    frame = build("2001:db8::1", "2001:db8::2", "udp", 5555, 53, b"q" * 20)
    eth, ip, body = frame[:14], frame[14:54], frame[54:]
    frag = struct.pack("!BBHI", 17, 0, offset << 3 | 1, 7)
    data = eth + ip[:4] + struct.pack("!HB", len(body) + 8, 44) + ip[7:] + frag + body
    d = decode(Packet(T0, data, 1, len(data)))
    assert d.proto == "udp" and d.dport == port and parse_filter("port 53")(d) is bool(port)
    assert d.size == (20 if port else 0) and d.info == ("" if port else "fragment")


# ------------------------------------------------------------------ on files
@pytest.fixture
def path(tmp_path):
    p = tmp_path / "all.pcap"
    write_pcap(p, [(T0 + i, k.data) for i, k in enumerate(KINDS.values())])
    return p


def test_reading_part_of_a_file(path):
    cap = read(path, filter="udp")
    assert cap.count == 2 and cap.left_out == len(KINDS) - 2 and set(cap.protocols) == {"udp", "ipv4"}
    assert cap.summary()["filter"] == "udp" and "Filter: udp (left out 9 other packets)" in cap.text()
    assert read_bytes(path.read_bytes(), filter=parse_filter("arp")).count == 1
    whole = read(path)
    assert whole.count == len(KINDS) and "filter" not in whole.summary() and "Filter" not in whole.text()
    assert summarize(KINDS.values(), filter="syn").count == 2


def test_from_the_command_line(path, capsys):
    from hearthglyph.__main__ import main
    assert main(["pcap", str(path), "--filter", "udp or arp", "--format", "json"]) == 0
    out = json.loads(capsys.readouterr().out)["summary"]
    assert out["packets"] == 3 and out["left_out"] == 8
    with pytest.raises(SystemExit):
        main(["pcap", str(path), "--filter", "(udp", "--format", "text"])
    assert "no ')' after it" in capsys.readouterr().err


def test_on_the_screen(path):
    from hearthglyph.bench.pcap_ui import PcapScene
    sc = PcapScene(str(path), "udp")
    app = App(sc, headless=(110, 30))
    assert app.wait_until(lambda: sc.cap is not None, 5)
    shot = app.step()
    assert "2 packets" in shot and "filter: udp (left out 9 other packets)" in shot
