"""Filters compiled for the kernel: they agree with the filter itself on whole packets, never drop one
it would keep however damaged, and (on Linux) the kernel takes them and does the same."""
from __future__ import annotations

import random
import socket
import struct
import sys

import pytest

from hearthglyph.bench.bpf import _UNSURE, _WHOLE, Program, compile_filter
from hearthglyph.bench.filters import Filter, parse_filter
from hearthglyph.bench.pcap import Packet, build, decode

FILTERS = [
    "tcp", "udp", "icmp", "icmp6", "arp", "ip", "ip6", "igmp", "gre", "esp", "ospf", "sctp", "not tcp", "not (udp or arp)",
    "host 10.0.0.5", "src 10.0.0.5", "dst host 10.0.0.5,192.168.1.9", "host fe80::1", "dst 2001:db8::2",
    "net 10.0.0.0/8", "src net 192.168.1.0/28", "not dst net 172.16.0.0/12", "net 0.0.0.0/0", "net ::/0", "net fe80::/10",
    "src net 2001:db8::/33,10.0.0.0/30", "port 443", "src port 53", "dst port 50-100", "port 80,443,8000-8100", "not port 53",
    "udp port 443 and ip6", "not udp port 53", "syn and not ack", "rst or fin", "psh and urg",
    "len > 500", "len >= 54", "len < 100", "len <= 60", "len = 42", "len != 42", "payload > 30", "payload = 0", "payload != 0",
    "tcp port 80,443 and not (net 10.0.0.0/8 or host fe80::1)", "arp or udp and (port 53 or len > 900)",
]
V4, V6 = ["10.0.0.5", "10.0.0.1", "192.168.1.9", "172.16.4.4"], ["fe80::1", "2001:db8::2", "2001:db8:8000::9"]
LINK = {1: b"", 0: b"\x02\x00\x00\x00", 101: b""}                  # what goes before the IP header


def packets(n: int, linktype: int = 1, seed: int = 1) -> list[bytes]:
    """Made-up packets: every protocol, with IP options, TCP options and fragments among them."""
    r = random.Random(seed)
    out = []
    for _ in range(n):
        a, b = r.sample(r.choice([V4, V6]), 2)
        ports = [r.choice([53, 80, 443, 8050, 40000]) for _ in "ab"]
        flags = r.choice(["S", "SA", "A", "PA", "FA", "R", "PAU"])
        frame = bytearray(build(a, b, r.choice(["tcp", "tcp", "udp", "icmp"]), *ports, b"x" * r.choice([0, 1, 30, 1300]), flags))
        four, kind = frame[14] >> 4 == 4, r.random()
        if kind < 0.1:                                             # another protocol, or an extension header
            frame[23 if four else 20] = r.choice([2, 47, 50, 89, 132, 0, 43, 44, 51, 60, 99])
        elif kind < 0.15 and four:
            frame[20:22] = struct.pack("!H", r.choice([0x2000, 0x2001, 185]))                # split
        elif kind < 0.2 and four:                                  # options after the IP header
            frame[14] = 0x46
            frame[16:18] = struct.pack("!H", len(frame) - 14 + 4)
            frame[34:34] = b"\x01" * 4
        elif kind < 0.25 and four and frame[23] == 6:
            frame[46] = 0x50 + 16 * r.randrange(11)                # a longer TCP header, or says so
        elif kind < 0.3 and linktype == 1:
            frame[12:12] = r.choice([b"\x81\x00\x00\x05", b"\x88\xa8\x00\x05"])               # VLAN
        elif kind < 0.35 and linktype == 1:
            frame = bytearray(b"\xff" * 12 + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) + b"\x02" * 6
                              + socket.inet_aton(r.choice(V4)) + b"\x00" * 6 + socket.inet_aton(r.choice(V4)))
        elif kind < 0.38 and linktype == 1:
            frame[12:14] = b"\x88\xcc"                             # not IP at all
        out.append(bytes(frame) if linktype == 1 else LINK[linktype] + bytes(frame[14:]))
    return out


def damaged(frames: list[bytes], seed: int = 2) -> list[bytes]:
    r = random.Random(seed)
    out = []
    for f in frames:
        f = bytearray(f[:r.randrange(1, len(f) + 1)] if r.random() < 0.6 else f)
        for _ in range(r.randrange(4)):
            f[r.randrange(min(len(f), 60))] = r.randrange(256)
        out.append(bytes(f))
    return out


def check(prog: Program, flt: Filter, data: bytes, got: int) -> None:
    keep = flt(decode(Packet(0, data, prog.linktype, len(data))))
    assert got in (0, _WHOLE, _UNSURE)
    if got != _UNSURE:                                             # sure, so it has to be right
        assert bool(got) is keep, (flt.text, data[:80].hex())


@pytest.mark.parametrize("linktype", LINK)
def test_it_agrees_with_the_filter(linktype):
    frames = packets(400, linktype)
    unsure = 0
    for text in FILTERS:
        flt = parse_filter(text)
        prog = compile_filter(flt, linktype)
        for f in frames:
            got = prog.run(f)
            check(prog, flt, f, got)
            unsure += got == _UNSURE
    assert 0 < unsure < 0.25 * len(FILTERS) * len(frames)          # it does nearly all the work


@pytest.mark.parametrize("linktype", LINK)
def test_damaged_packets_are_never_lost(linktype):
    frames = damaged(packets(400, linktype, 3))
    for text in FILTERS:
        flt = parse_filter(text)
        prog = compile_filter(flt, linktype)
        for f in frames:
            check(prog, flt, f, prog.run(f))


def test_long_filters():
    flt = parse_filter("tcp and (" + " or ".join(f"net 10.{n}.0.0/16" for n in range(200)) + ") or udp")
    prog = compile_filter(flt)                                     # jumps too far for one instruction
    assert 1000 < len(prog) <= 4096
    for f in packets(200):
        check(prog, flt, f, prog.run(f))
    assert compile_filter(parse_filter(" or ".join(f"host 10.0.{n >> 8}.{n & 255}" for n in range(3000)))) is None


def test_what_cannot_be_compiled():
    assert compile_filter(parse_filter("")) is None and compile_filter(parse_filter("tcp"), 113) is None


def test_reading_a_program():
    prog = compile_filter(parse_filter("port 53"))
    lines = prog.listing().splitlines()
    assert len(lines) == len(prog) and len(prog.to_bytes()) == 8 * len(prog)
    assert any("jeq #0x35" in ln and "yes" in ln for ln in lines) and lines[-3].split()[1:] == ["ret", f"#{_WHOLE}"]
    dns = build("10.0.0.5", "10.0.0.1", "udp", 5555, 53)
    assert prog.keeps(dns) and not prog.keeps(build("10.0.0.5", "10.0.0.1", "udp", 5555, 54))
    assert compile_filter(parse_filter("len > 1000")).keeps(dns, 1500)                       # cut short: its real length


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="hands programs to the Linux kernel")
@pytest.mark.parametrize("linktype", LINK)
def test_the_linux_kernel_does_the_same(linktype):
    """No rights needed: a filter works on any socket, so each packet goes down a socket pair."""
    from hearthglyph.bench.capture import _attach
    frames = packets(60, linktype, 4) + damaged(packets(60, linktype, 5))
    for text in [*FILTERS, "tcp and (" + " or ".join(f"net 10.{n}.0.0/16" for n in range(200)) + ")"]:
        flt = parse_filter(text)
        prog = compile_filter(flt, linktype)
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        with a, b:
            b.setblocking(False)
            assert _attach(b, flt, linktype), text
            for f in frames:
                a.send(f)
                try:
                    got = b.recv(65535)
                except BlockingIOError:
                    got = b""
                assert (got == f) if prog.run(f) else (got == b""), (text, f[:80].hex())
