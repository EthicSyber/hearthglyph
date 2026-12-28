"""What packets say in the open: TLS, QUIC and SSH handshakes and their fingerprints, DHCP and mDNS
devices, and HTTP/2; checked against published examples where there are some."""
from __future__ import annotations

import hashlib
import json
import random
import socket
import struct

import pytest

from hearthglyph.bench import quic
from hearthglyph.bench.decoders import Dhcp, SshHello, Watcher, describe, dhcp, mdns_names, one_line, ssh_hello
from hearthglyph.bench.dns import Message, Record, encode_message, parse_message
from hearthglyph.bench.h2 import PREFACE, HeaderReader, Http2Side
from hearthglyph.bench.pcap import Packet, build, decode, summarize, write_pcap
from hearthglyph.bench.quic import Opening, initial_keys, long_headers
from hearthglyph.bench.streams import exchanges, streams
from hearthglyph.bench.tls import ClientHello, client_hello, records, server_hello
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App

from test_streams import C, S, T0, Talk, http


# ------------------------------------------------------------------- made-up hellos
def _ext(kind: int, body: bytes) -> bytes:
    return struct.pack("!HH", kind, len(body)) + body


def _list(size: int, values, each: str = "!H") -> bytes:
    body = b"".join(struct.pack(each, v) for v in values)
    return len(body).to_bytes(size, "big") + body


CIPHERS = [0x1301, 0x1302, 0x1303, 0xC02B, 0xC02F, 0xC02C, 0xC030, 0xCCA9, 0xCCA8, 0xC013, 0xC014, 0x9C, 0x9D, 0x2F, 0x35]
SIGNATURES = [0x0403, 0x0804, 0x0401, 0x0503, 0x0805, 0x0501, 0x0806, 0x0601]
OTHERS = [0x1B, 0x33, 0x4469, 0x17, 0x2D, 5, 0x23, 0x12, 0xFF01, 0x15]


def hello(name="www.example.com", alpn=("h2", "http/1.1"), shuffle=0, big=0) -> bytes:
    """A browser's ClientHello message, with GREASE: the published JA4 example's lists."""
    exts = {k: b"" for k in OTHERS}
    exts[0x33] = b"\x00" * big
    exts[0] = struct.pack("!HBH", len(name) + 3, 0, len(name)) + name.encode()
    exts[0x10] = _list(2, b"".join(bytes([len(a)]) + a.encode() for a in alpn), "!B")
    exts[0x0D], exts[0x2B] = _list(2, SIGNATURES), _list(1, [0x7A7A, 0x304, 0x303])
    exts[0x0A], exts[0x0B] = _list(2, [0x1A1A, 29, 23, 24]), b"\x01\x00"
    if not name:
        del exts[0]
    order = list(exts)
    random.Random(shuffle).shuffle(order)
    body = b"\x03\x03" + b"\x11" * 32 + b"\x00" + _list(2, [0x2A2A, *CIPHERS]) + b"\x01\x00"
    packed = _ext(0x3A3A, b"") + b"".join(_ext(k, exts[k]) for k in order) + _ext(0x5A5A, b"\x00")
    body += struct.pack("!H", len(packed)) + packed
    return b"\x01" + len(body).to_bytes(3, "big") + body


def answer(cipher=0x1301, version=0x304, retry=False) -> bytes:
    rnd = hashlib.sha256(b"HelloRetryRequest").digest() if retry else b"\x22" * 32
    exts = _ext(0x33, b"\x00" * 36) + (_ext(0x2B, struct.pack("!H", version)) if version == 0x304 else b"")
    body = b"\x03\x03" + rnd + b"\x00" + struct.pack("!HBH", cipher, 0, len(exts)) + exts
    return b"\x02" + len(body).to_bytes(3, "big") + body


def record(message: bytes, size: int = 16000) -> bytes:
    return b"".join(b"\x16\x03\x01" + struct.pack("!H", len(message[i:i + size])) + message[i:i + size]
                    for i in range(0, len(message), size))


# ------------------------------------------------------------------------------ TLS
def test_the_published_ja4_example():
    for shuffle in range(3):                                         # the order makes no difference
        h = client_hello(hello(shuffle=shuffle))
        assert h.ja4() == "t13d1516h2_8daaf6152771_e5627efa2ab1"
    assert h.ja4(quic=True).startswith("q13d") and client_hello(hello("")).ja4().startswith("t13i1515h2_8daaf6152771_")
    assert (h.server_name, h.version, h.alpn, len(h.ciphers)) == ("www.example.com", "1.3", ["h2", "http/1.1"], 16)


@pytest.mark.parametrize("alpn, ends", [
    (b"h2", "h2"), (b"http/1.1", "h1"), (b"", "00"), (b"x", "xx"), (b"\xab", "ab"), (b"\xab\xcd", "ad"),
    (b"\x20\x61", "21"), (b"\x30\xab", "3b"), (b"\x30\x31\xab\xcd", "3d"), (b"\x30\xab\xcd\x31", "01"),
])
def test_ja4_names_what_is_inside(alpn, ends):
    assert ClientHello(0x303, _alpn=alpn).ja4() == f"t12i0000{ends}_000000000000_000000000000"


def test_ja3():
    h = ClientHello(769, ciphers=[47, 53, 0x0A0A, 5, 10, 49161, 49162, 49171, 49172, 50, 56, 19, 4],
                    extensions=[0, 10, 11], groups=[23, 24, 25], points=[0])
    assert h.ja3() == "ada70206e40642a3e4461f35503241d5"                # from JA3's own description
    assert ClientHello(769, ciphers=[4, 5, 10, 9, 100, 98, 3, 6, 19, 18, 99]).ja3() == "de350869b8c85de67a350c8d186f11e6"
    a = server_hello(answer())
    assert (a.version, a.cipher, a.retry) == ("1.3", 0x1301, False) and len(a.ja3s()) == 32
    assert server_hello(answer(0xC02F, 0x303)).version == "1.2" and server_hello(answer(retry=True)).retry


def test_records():
    m = hello()
    assert records(record(m)) == m == records(record(m, 100)) and records(record(m)[:-1]) is None
    assert records(b"\x16") is None and records(b"GET /") == b"" and records(b"\x16\x03\x01\x00\x00") == b""
    assert records(b"\x16\x03\x01\x40\x00\x01\xff\xff\xff") == b""          # too long to wait for
    for i in range(len(m)):
        client_hello(m[:i])


@pytest.mark.parametrize("shuffle", range(6))                        # the name is in any of the three
def test_a_hello_in_several_packets(shuffle):
    data = record(hello("split.example.org", big=1300, shuffle=shuffle))
    talk = Talk(dport=443).open()
    parts = [(i, data[i:i + 700]) for i in range(0, len(data), 700)]
    assert len(parts) == 3
    first = talk.seq["a"]
    for i in (0, 2, 1, 1):                                          # late and twice, too
        talk.send("a", parts[i][1], seq=first + parts[i][0])
    talk.send("b", record(answer(retry=True))).send("b", record(answer()))
    cap = summarize(talk.out)
    (h,) = cap.handshakes
    assert (h.via, h.name, h.version, h.cipher) == ("tls", "split.example.org", "1.3", "AES-128-GCM")
    assert h.fingerprint.startswith("t13d1516h2_8daaf6152771") and h.answer and h.client == f"{C}:50000"
    assert cap.flows[0].names == {"split.example.org"} and [x[3:] for x in cap.names] == [("tls", "split.example.org")]
    assert h.fingerprint in cap.text() and json.loads(json.dumps(cap.to_dict()))["handshakes"][0]["name"] == h.name


def test_only_the_answer_was_captured():
    cap = summarize(Talk(dport=443).send("b", record(answer(0xC02F, 0x303))).out)
    (h,) = cap.handshakes
    assert h.server == f"{S}:443" and h.version == "1.2" and h.cipher == "ECDHE-RSA AES-128-GCM" and not h.fingerprint


# ------------------------------------------------------------------------------ QUIC
def test_aes_and_the_keys_match_published_ones():
    key = bytes(range(16))
    assert quic._aes(key, bytes.fromhex("00112233445566778899aabbccddeeff")).hex() == "69c4e0d86a7b0430d8cdb78070b4c55a"    # FIPS 197
    key, nonce = bytes.fromhex("feffe9928665731c6d6a8f9467308308"), bytes.fromhex("cafebabefacedbaddecaf888")               # GCM's test 4
    plain = bytes.fromhex("d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a721c3c0c95956809532fcf0e2449a6b525"
                          "b16aedf5aa0de657ba637b39")
    extra = bytes.fromhex("feedfacedeadbeeffeedfacedeadbeefabaddad2")
    sealed = quic._stream(key, nonce, plain)
    assert sealed.hex().startswith("42831ec2217774244b7221b784d0d49c") and quic._tag(key, nonce, extra, sealed).hex() == "5bc94fbc3221a5db94fae95ae7121a47"
    keys = initial_keys(1, bytes.fromhex("8394c8f03e515708"))                                                               # RFC 9001, A.1
    assert [k.hex() for k in keys] == ["1f369613dd76d5467730efcbe3b1a22d", "fa044b2f42a3fd3b46fb255c", "9f50449e04a0e810283a1e9933adedd2"]
    assert quic._aes(keys[2], bytes.fromhex("d1b1c98dd7689fb8ec11d242b123dc9b"))[:5].hex() == "437b9aec36"                   # A.2


def _v(n: int) -> bytes:
    return struct.pack("!H", 0x4000 | n)


def initial(frames: bytes, number=0, dcid=b"\x83\x94\xc8\xf0", keyed=None, version=1, size=1200, token=b"") -> bytes:
    """A client's first packet, sealed the way a client does it."""
    key, iv, hp = initial_keys(version, keyed or dcid)
    kind = 0xC3 if version == 1 else 0xD3
    head = bytes([kind]) + struct.pack("!I", version) + bytes([len(dcid)]) + dcid + b"\x00" + _v(len(token)) + token
    frames = frames.ljust(size - len(head) - 2 - 4 - 16, b"\0")
    head += _v(len(frames) + 20) + struct.pack("!I", number)
    nonce = (int.from_bytes(iv, "big") ^ number).to_bytes(12, "big")
    sealed = quic._stream(key, nonce, frames)
    sealed += quic._tag(key, nonce, head, sealed)
    mask = quic._aes(hp, sealed[:16])
    masked = bytes(a ^ b for a, b in zip(head[-4:], mask[1:]))
    return bytes([head[0] ^ mask[0] & 0x0F]) + head[1:-4] + masked + sealed


def crypto(message: bytes, *cuts: tuple[int, int]) -> bytes:
    return b"\x01".join(b"\x06" + _v(a) + _v(b - a) + message[a:b] for a, b in cuts)


@pytest.mark.parametrize("version", [1, 0x6B3343CF])
def test_a_quic_opening(version):
    m = hello("quic.example.org", ("h3",), big=1300)
    n = len(m)
    first = initial(crypto(m, (900, 1000), (0, 300), (n - 100, n)), 0, version=version)        # shuffled, as browsers do
    second = initial(b"\x02\x00\x00\x00\x00" + crypto(m, (300, 900), (1000, n - 100)), 1, version=version)
    for order in ((first, second), (second, first)):
        o = Opening()
        assert [o.add(d) for d in order] == [False, True] and o.message == m and o.version == version
    ps = [Packet(T0 + i, build(C, S, "udp", 5000, 443, d), 1, 1242) for i, d in enumerate((first, second, second))]
    ps.append(Packet(T0 + 3, build(S, C, "udp", 443, 5000, b"\xc3" + first[1:]), 1, 1242))
    cap = summarize(ps)
    (h,) = cap.handshakes
    assert (h.via, h.name, h.alpn) == ("quic", "quic.example.org", "h3") and h.fingerprint.startswith("q13d1516h3_")
    assert [x[3:] for x in cap.names] == [("quic", "quic.example.org")] and cap.flows[0].app == "quic"
    assert "quic.example.org" in cap.flows[0].names


def test_quic_after_a_retry_and_nonsense():
    m = hello("retry.example.org", ("h3",))
    o = Opening()
    o.add(initial(crypto(m, (0, 50)), keyed=b"other-id"))                 # a key from an id we didn't see
    assert not o.version and o.tried == 1
    assert not o.add(initial(crypto(m, (0, 50))))
    assert o.add(initial(crypto(m, (0, len(m))), 1, dcid=b"new-id", token=b"token"))
    assert client_hello(o.message).server_name == "retry.example.org"
    good = initial(crypto(m, (0, len(m))))
    assert [x.kind for x in long_headers(good)] == ["initial"] and long_headers(good + good)[1].start == len(good)
    assert long_headers(b"\xc0\0\0\0\0\x04abcd\x00\0\0\0\x01")[0].kind == "version"
    r = random.Random(4)
    for _ in range(150):
        bad = bytearray(good[:r.randrange(1, len(good))] if r.random() < 0.5 else good)
        bad[r.randrange(min(len(bad), 30))] = r.randrange(256)
        if bytes(bad) != good[:len(bad)]:
            assert not Opening().add(bytes(bad))
    for text in (b"\x06", b"\x06\x40", b"\x06\x00\x7f\xff", b"\x02\xff", b"\x1c"):
        assert not Opening().add(initial(text))


def test_a_flood_of_quic_costs_only_so_much(monkeypatch):
    opened = []
    monkeypatch.setattr(quic, "open_initial", lambda *a: opened.append(1))
    d = initial(b"")
    summarize(Packet(T0, build(C, S, "udp", 1000 + i, 443, d), 1, 1242) for i in range(1000))
    assert len(opened) <= 202


# ------------------------------------------------------------------------------- SSH
def ssh_start(software: str, exchange: str, ciphers: str, macs: str) -> bytes:
    lists = [exchange, "ssh-ed25519", ciphers, ciphers + ",extra", macs, macs, "none", "none,zlib", "", ""]
    body = b"\x14" + b"\x33" * 16 + b"".join(struct.pack("!I", len(x)) + x.encode() for x in lists) + bytes(5)
    pad = 8 - (len(body) + 5) % 8 + 4
    return software.encode() + b"\r\n" + struct.pack("!IB", len(body) + pad + 1, pad) + body + bytes(pad)


def test_ssh():
    mine = ssh_start("SSH-2.0-OpenSSH_9.6", "curve25519-sha256,x", "aes128-ctr", "hmac-sha2-256")
    theirs = ssh_start("SSH-2.0-dropbear_2022.83", "curve25519-sha256", "aes256-ctr", "hmac-sha1")
    h = ssh_hello(mine)
    assert h.hassh() == hashlib.md5(b"curve25519-sha256,x;aes128-ctr;hmac-sha2-256;none").hexdigest()
    assert h.hassh(server=True) == hashlib.md5(b"curve25519-sha256,x;aes128-ctr,extra;hmac-sha2-256;none,zlib").hexdigest()
    talk = Talk(dport=2222).open().send("b", theirs[:26]).send("a", mine[:21]).send("a", mine[21:100]).send("b", theirs[26:]).send("a", mine[100:])
    cap = summarize(talk.out)
    (x,) = cap.handshakes
    assert (x.client, x.server, x.via, x.version) == (f"{C}:50000", f"{S}:2222", "ssh", "2.0")
    assert (x.client_software, x.server_software) == ("SSH-2.0-OpenSSH_9.6", "SSH-2.0-dropbear_2022.83")
    assert x.fingerprint == h.hassh() and x.answer == ssh_hello(theirs).hassh(server=True) and cap.flows[0].app == "ssh"
    assert ssh_hello(b"HTTP") is False and ssh_hello(b"SS") is True and ssh_hello(b"SSH-" + b"x" * 300) is False
    for i in range(len(mine)):
        assert not isinstance(ssh_hello(mine[:i]), SshHello)


# --------------------------------------------------------------------- DHCP and mDNS
MAC = b"\x3c\x22\xfb\x01\x02\x03"


def dhcp_message(kind: int, options: dict[int, bytes], given="0.0.0.0", mac=MAC, reply=False) -> bytes:
    body = struct.pack("!BBBBIHH", 2 if reply else 1, 1, 6, 0, 7, 0, 0) + bytes(4) + socket.inet_aton(given) + bytes(8)
    body += mac.ljust(16, b"\0") + bytes(192) + b"\x63\x82\x53\x63" + bytes([53, 1, kind])
    return body + b"".join(bytes([k, len(v)]) + v for k, v in options.items()) + b"\xff" + bytes(20)


def frame(src_mac: bytes, *args) -> Packet:
    f = build(*args)
    return Packet(T0, f[:6] + src_mac + f[12:], 1, len(f))


def test_dhcp():
    ask = dhcp_message(3, {12: b"annas-phone", 60: b"android-dhcp-14", 50: socket.inet_aton("192.168.1.50"), 55: b"\x01\x03\x06"})
    give = dhcp_message(5, {54: socket.inet_aton("192.168.1.1"), 3: socket.inet_aton("192.168.1.1"), 51: struct.pack("!I", 86400),
                            6: socket.inet_aton("1.1.1.1") + socket.inet_aton("9.9.9.9")}, "192.168.1.50", reply=True)
    assert dhcp(ask) == Dhcp("request", "3c:22:fb:01:02:03", "192.168.1.50", "annas-phone", "android-dhcp-14", asks=[1, 3, 6])
    m = dhcp(give)
    assert (m.kind, m.address, m.router, m.dns, m.lease) == ("ack", "192.168.1.50", "192.168.1.1", ["1.1.1.1", "9.9.9.9"], 86400)
    assert dhcp(dhcp_message(3, {81: b"\x04\0\0\x05annas\x04home\0"})).name == "annas.home"
    asking = frame(MAC, "0.0.0.0", "255.255.255.255", "udp", 68, 67, ask)
    cap = summarize([asking, frame(b"\x02" * 6, "192.168.1.1", "192.168.1.50", "udp", 67, 68, give)])
    (d,) = cap.devices
    assert (d.mac, d.addresses, d.names, d.vendor) == ("3c:22:fb:01:02:03", {"192.168.1.50"}, {"annas-phone"}, "android-dhcp-14")
    assert not d.made_up and "annas-phone" in cap.text() and "name: annas-phone" in describe(decode(asking))
    for i in range(236, len(ask)):
        dhcp(ask[:i])
    assert dhcp(dhcp_message(3, {81: b""})) and dhcp(b"x" * 300) is None


def test_mdns():
    said = Message(qr=True, answers=[
        Record("_airplay._tcp.local.", "PTR", 120, "Living Room._airplay._tcp.local."),
        Record("_services._dns-sd._udp.local.", "PTR", 120, "_ipp._tcp.local."),
        Record("den-tv.local.", "A", 120, "192.168.1.60")], additional=[
        Record("Living Room._airplay._tcp.local.", "SRV", 120, {"priority": 0, "weight": 0, "port": 7000, "target": "den-tv.local."})])
    names, kinds, addresses = mdns_names(parse_message(encode_message(said)))
    assert names == {"Living Room", "den-tv"} and kinds == {"AirPlay", "printer"} and addresses == {"192.168.1.60"}
    wire = encode_message(said)
    tv = b"\xda\x01\x02\x03\x04\x05"
    cap = summarize([frame(tv, "192.168.1.60", "224.0.0.251", "udp", 5353, 5353, wire)])
    (d,) = cap.devices
    assert d.made_up and d.addresses == {"192.168.1.60"} and "den-tv" in d.names and d.seen == {"mdns"}
    said.qr = False                                                  # a question can repeat what others said
    assert mdns_names(said) == (set(), set(), set())
    accents = Message(qr=True, answers=[Record("caf\\xc3\\xa9.local.", "A", 1, "10.0.0.1")])
    assert mdns_names(accents)[0] == {"café"}


def test_arp_devices_and_a_limit():
    def arp(mac: bytes, ip: str) -> Packet:
        data = b"\xff" * 6 + mac + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 2) + mac + socket.inet_aton(ip) + bytes(10)
        return Packet(T0, data, 1, len(data))
    cap = summarize([arp(MAC, "192.168.1.9"), arp(MAC, "192.168.1.10"), arp(b"\x00" + MAC[1:], "0.0.0.0"), arp(bytes(6), "192.168.1.3"),
                     arp(b"\x00" + MAC[1:], "192.168.1.2")])
    assert [sorted(d.addresses) for d in cap.devices] == [["192.168.1.2"], ["192.168.1.10", "192.168.1.9"]]
    w = Watcher()
    for i in range(5000):
        p = arp(struct.pack("!HI", 0, i + 1), "10.0.0.1")
        w.add(p, decode(p), "", "")
    assert len(w.devices) == 4096


# ---------------------------------------------------------------------------- HTTP/2
def h2(kind: int, flags: int, stream: int, body: bytes = b"") -> bytes:
    return len(body).to_bytes(3, "big") + bytes([kind, flags]) + struct.pack("!I", stream) + body


def lit(name: str, value: str) -> bytes:
    return b"\x40" + bytes([len(name)]) + name.encode() + bytes([len(value)]) + value.encode()


def test_packed_headers_match_the_published_examples():
    r = HeaderReader()                                               # RFC 7541, C.4: packed, one after another
    host = (":authority", "www.example.com")
    assert r.read(bytes.fromhex("828684418cf1e3c2e5f23a6ba0ab90f4ff")) == [(":method", "GET"), (":scheme", "http"), (":path", "/"), host]
    assert r.read(bytes.fromhex("828684be5886a8eb10649cbf"))[3:] == [host, ("cache-control", "no-cache")]
    assert r.read(bytes.fromhex("828785bf408825a849e95ba97d7f8925a849e95bb8e8b4bf"))[1:] == [
        (":scheme", "https"), (":path", "/index.html"), host, ("custom-key", "custom-value")]
    r = HeaderReader()                                               # C.6.1, with little room to remember
    r.limit = 256
    got = r.read(bytes.fromhex("488264025885aec3771a4b6196d07abe941054d444a8200595040b8166e082a62d1bff6e919d29ad171863c78f0b97c8e9ae82ae43d3"))
    assert got[0] == (":status", "302") and got[3] == ("location", "https://www.example.com") and r._size == 222


@pytest.mark.parametrize("block", ["80", "ff", "be", "41", "4185", "418cf1", "3fffffffffff7f", "4181ff00", "4184ffffffff"])
def test_damaged_packed_headers(block):
    with pytest.raises(HearthValueError):
        HeaderReader().read(bytes.fromhex(block))


def test_packed_headers_cannot_unpack_without_end():
    with pytest.raises(HearthValueError, match="too much"):
        HeaderReader().read(lit("x", "y" * 100) + b"\xbe" * 5000)


def test_http2():
    asks = PREFACE + h2(4, 0, 0) + h2(1, 0x25, 1, bytes(5) + b"\x82\x86\x84" + lit(":authority", "api.test"))
    asks += h2(1, 0, 3, b"\x83\x86") + h2(9, 4, 3, lit(":path", "/say") + b"\xbf") + h2(0, 9, 3, b"\x02hi" + bytes(2))
    back = h2(4, 0, 0) + h2(1, 4, 3, b"\x48\x03100") + h2(1, 4, 1, b"\x88" + lit("content-type", "text/plain")) + h2(0, 0, 1, b"one ")
    back += h2(1, 4, 3, b"\x8d") + h2(0, 1, 3, b"no") + h2(0, 0, 1, b"two") + h2(1, 5, 1, lit("grpc-status", "0"))
    ps = http(("a", asks), ("b", back))
    first, second = exchanges(streams(ps))
    assert (first.method, first.url, first.status, first.type) == ("GET", "http://api.test/", 200, "text/plain")
    assert first.response.body == b"one two" and first.response.header("grpc-status") == "0" and first.response.complete
    assert (second.method, second.path, second.status, second.request.body) == ("POST", "/say", 404, b"hi")
    assert summarize(ps).flows[0].app == "http2"
    r = random.Random(7)
    for _ in range(200):
        bad = bytearray(asks)
        bad[r.randrange(len(PREFACE), len(bad))] = r.randrange(256)
        Http2Side(bytes(bad), len(PREFACE))
        exchanges(streams(http(("a", bytes(bad)), ("b", back[r.randrange(9):]))))


def test_http2_with_a_hole():
    back = h2(1, 4, 1, b"\x88") + h2(0, 1, 1, b"z" * 1500)
    ps = http(("a", PREFACE + h2(1, 5, 1, b"\x82\x86\x84")), ("b", back))
    big = [i for i, p in enumerate(ps) if p.data[54:].startswith(b"zzz")]
    (x,) = exchanges(streams(ps[:big[0]] + ps[big[0] + 1:]))
    assert len(x.response.body) == 1500 and not x.response.complete


# --------------------------------------------------------------------------- showing it
def everything() -> list[Packet]:
    tls = Talk(dport=443).open().send("a", record(hello("site.test"))).send("b", record(answer())).send("a", b"\x17\x03\x03\x00\x05abcde")
    q = Message(qr=True, questions=[("site.test.", "A")], answers=[Record("site.test.", "A", 60, "10.9.8.7")])
    ask = dhcp_message(1, {12: b"kitchen-\x1b[31mradio"})
    m = hello("quic.test", ("h3",))
    return tls.out + [frame(MAC, "0.0.0.0", "255.255.255.255", "udp", 68, 67, ask), frame(MAC, S, C, "udp", 53, 999, encode_message(q)),
                      frame(MAC, C, S, "udp", 6000, 443, initial(crypto(m, (0, len(m)))))]


def test_what_each_packet_is():
    ds = [decode(p) for p in everything()]
    assert [one_line(d) for d in ds[3:]] == ["TLS hello site.test", "TLS server hello", "TLS data", "DHCP discover kitchen-\\x1b[31mradio",
                                             "DNS answer site.test A", "QUIC v1 initial"]
    text = "\n".join(ln for d in ds for ln in describe(d))
    for part in ("TLS hello for site.test", "TLS server hello: 1.3, AES-128-GCM", "site.test. A 10.9.8.7", "QUIC hello for quic.test",
                 "JA4 q13d1516h3_8daaf6152771_"):
        assert part in text
    assert "\x1b" not in text


def test_on_the_screen(tmp_path):
    from hearthglyph.bench.pcap_ui import TABS, HandshakeScene, PcapScene
    write_pcap(tmp_path / "all.pcap", [(p.t, p.data) for p in everything()])
    sc = PcapScene(str(tmp_path / "all.pcap"))
    app = App(sc, headless=(130, 30))
    app.step()
    assert app.wait_until(lambda: sc.cap is not None, 5)
    app.feed("shift+tab", "shift+tab")
    shot = app.step()
    assert TABS[sc.tab] == "Devices" and "Devices · 1" in shot and "3c:22:fb:01:02:03" in shot and "kitchen" in shot
    app.feed("shift+tab")
    shot = app.step()
    assert "Handshakes · 2" in shot and "site.test" in shot and "quic.test" in shot
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, HandshakeScene)
    shot = app.step()
    assert "t13d1516h2_8daaf6152771_e5627efa2ab1" in shot and "AES-128-GCM" in shot and "client, JA3" in shot


def test_damaged_packets_are_never_a_crash():
    r = random.Random(11)
    whole = everything()
    for _ in range(300):
        ps = []
        for p in whole:
            data = bytearray(p.data)
            for _ in range(3):
                data[r.randrange(34, len(data))] = r.randrange(256)
            ps.append(Packet(p.t, bytes(data[:r.randrange(34, len(data) + 1)] if r.random() < 0.3 else data), 1, len(data)))
        cap = summarize(ps)
        cap.text()
        json.dumps(cap.to_dict())
        for _p, d in cap.packets:
            one_line(d)
            describe(d)
