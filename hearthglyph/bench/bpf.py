"""Packet filters compiled for the kernel, as classic BPF programs: Linux and macOS run them on each
packet before it's handed over, so a busy network costs little when only a few packets are wanted.
:func:`~hearthglyph.bench.capture.capture` does this by itself; this module is the compiler.

::

    prog = compile_filter(parse_filter("tcp port 443 and not net 10.0.0.0/8"), linktype=1)
    prog.keeps(frame)            # run here, as the kernel would
    print(prog.listing())        # the program, one instruction a line

The kernel may keep a little too much, but never too little: a packet the program can't be sure
about (IPv6 extension headers, VLAN tags, damaged or cut-off headers) is let through, and the
filter itself decides.
"""
from __future__ import annotations

import ipaddress
import struct
from dataclasses import dataclass

from .filters import Filter, _All, _Any, _Flag, _Nets, _Node, _Not, _Ports, _Proto, _Size

__all__ = ["Program", "compile_filter"]

# the instructions used, by their classic BPF codes
_LD_IMM, _LD_W, _LD_H, _LD_B, _LD_LEN, _LD_MEM = 0x00, 0x20, 0x28, 0x30, 0x80, 0x60
_LD_H_X, _LD_B_X, _LDX_MEM, _ST, _TAX = 0x48, 0x50, 0x61, 0x02, 0x07
_ADD, _SUB, _SUB_X, _AND, _LSH, _RSH = 0x04, 0x14, 0x1C, 0x54, 0x64, 0x74
_JA, _JEQ, _JGT, _JGE, _JSET, _JGE_X, _RET = 0x05, 0x15, 0x25, 0x35, 0x45, 0x3D, 0x06
_BRANCHES = {_JEQ, _JGT, _JGE, _JSET, _JGE_X}
_SHOW = {_LD_IMM: "ld #{k}", _LD_W: "ld [{k}]", _LD_H: "ldh [{k}]", _LD_B: "ldb [{k}]", _LD_LEN: "ld len",
         _LD_MEM: "ld M[{k}]", _LD_H_X: "ldh [x + {k}]", _LD_B_X: "ldb [x + {k}]", _LDX_MEM: "ldx M[{k}]",
         _ST: "st M[{k}]", _TAX: "tax", _ADD: "add #{k}", _SUB: "sub #{k}", _SUB_X: "sub x", _AND: "and #{k:#x}",
         _LSH: "lsh #{k}", _RSH: "rsh #{k}", _JA: "ja", _JEQ: "jeq #{k:#x}", _JGT: "jgt #{k:#x}",
         _JGE: "jge #{k:#x}", _JSET: "jset #{k:#x}", _JGE_X: "jge x", _RET: "ret #{k}"}

# what the start of a program works out about a packet, kept in the kernel's scratch memory
_KIND, _PROTO, _SRC, _DST, _HEAD, _ROOM, _SPORT, _DPORT, _TCP_FLAGS, _SIZE = range(10)
_ARP_KIND = 1                                       # _KIND: 4, 6, this, or 0 for anything else
_NUMBERS = {"tcp": 6, "udp": 17, "icmpv6": 58, "igmp": 2, "gre": 47, "esp": 50, "ospf": 89, "sctp": 132}
_FLAG_BITS = {"F": 1, "S": 2, "R": 4, "P": 8, "A": 16, "U": 32}
_LINK_BYTES = {1: 14, 0: 4, 108: 4, 101: 0, 228: 0, 229: 0}         # the header before the IP one

#: The most bytes of a packet to hand over; one fewer marks a packet let through unsure
_WHOLE = 262144
_UNSURE = _WHOLE - 1
_MAX_PROGRAM = 4096                                  # Linux's limit (macOS takes 512, and refuses more)


@dataclass(frozen=True)
class Program:
    """A filter as a classic BPF program: ``steps`` are ``(code, jump if true, jump if false, value)``."""
    steps: tuple[tuple[int, int, int, int], ...]
    linktype: int

    def __len__(self) -> int:
        return len(self.steps)

    def to_bytes(self) -> bytes:
        """The program as the kernel takes it: eight bytes an instruction."""
        return b"".join(struct.pack("=HBBI", *s) for s in self.steps)

    def listing(self) -> str:
        """One instruction a line, with where each jump goes."""
        out = []
        for i, (code, yes, no, k) in enumerate(self.steps):
            line = f"{i:>4}  {_SHOW[code].format(k=k)}"
            if code == _JA:
                line += f" {i + 1 + k}"
            elif code in _BRANCHES:
                line = f"{line:<28} yes {i + 1 + yes}, no {i + 1 + no}"
            out.append(line)
        return "\n".join(out) + "\n"

    def keeps(self, data: bytes, length: int | None = None) -> bool:
        """Whether the kernel would hand this packet over (``length`` is its size on the wire, when
        ``data`` was cut short)."""
        return self.run(data, length) > 0

    def run(self, data: bytes, length: int | None = None) -> int:
        """Run it on a packet, as the kernel does: how many bytes to hand over, 0 for none."""
        a = x = pc = 0
        mem = [0] * 16
        wire = len(data) if length is None else length
        while True:
            code, yes, no, k = self.steps[pc]
            pc += 1
            if code in (_LD_W, _LD_H, _LD_B, _LD_H_X, _LD_B_X):
                at = k + (x if code in (_LD_H_X, _LD_B_X) else 0)
                size = {_LD_W: 4, _LD_H: 2, _LD_H_X: 2}.get(code, 1)
                if at + size > len(data):
                    return 0                         # as the kernel does
                a = int.from_bytes(data[at:at + size], "big")
            elif code == _LD_IMM:
                a = k
            elif code == _LD_LEN:
                a = wire
            elif code == _LD_MEM:
                a = mem[k]
            elif code == _LDX_MEM:
                x = mem[k]
            elif code == _ST:
                mem[k] = a
            elif code == _TAX:
                x = a
            elif code == _ADD:
                a = (a + k) & 0xFFFFFFFF
            elif code == _SUB:
                a = (a - k) & 0xFFFFFFFF
            elif code == _SUB_X:
                a = (a - x) & 0xFFFFFFFF
            elif code == _AND:
                a &= k
            elif code == _LSH:
                a = (a << k) & 0xFFFFFFFF
            elif code == _RSH:
                a >>= k
            elif code == _JA:
                pc += k
            elif code == _RET:
                return k
            else:
                hit = {_JEQ: a == k, _JGT: a > k, _JGE: a >= k, _JSET: bool(a & k), _JGE_X: a >= x}[code]
                pc += yes if hit else no


class _Writer:
    """Instructions with named places to jump to, worked out into distances at the end."""

    def __init__(self) -> None:
        self.lines: list[tuple[int, int, str, str] | str] = []       # a string marks a place
        self.places = 0

    def place(self) -> str:
        self.places += 1
        return f"p{self.places}"

    def mark(self, place: str) -> None:
        self.lines.append(place)

    def do(self, code: int, k: int = 0) -> None:
        self.lines.append((code, k, "", ""))

    def go(self, place: str) -> None:
        self.lines.append((_JA, 0, place, ""))

    def when(self, code: int, k: int, yes: str = "", no: str = "") -> None:
        """Jump if the test holds, or doesn't; "" carries on to the next instruction."""
        self.lines.append((code, k, yes, no))

    def finish(self) -> tuple[tuple[int, int, int, int], ...]:
        far: set[int] = set()                        # a test jumps 255 at most: these need help
        while True:
            where: dict[str, int] = {}
            at = 0
            starts = []
            for i, ln in enumerate(self.lines):
                starts.append(at)
                if isinstance(ln, str):
                    where[ln] = at
                else:
                    at += 3 if i in far else 1
            out: list[tuple[int, int, int, int]] = []
            more = set()
            for i, ln in enumerate(self.lines):
                if isinstance(ln, str):
                    continue
                code, k, yes, no = ln
                end = starts[i] + (3 if i in far else 1)
                if code == _JA:
                    out.append((code, 0, 0, where[yes] - end))
                elif code not in _BRANCHES:
                    out.append((code, 0, 0, k))
                else:
                    t, f = (where[p] if p else end for p in (yes, no))
                    if i in far:
                        out += [(code, 0, 1, k), (_JA, 0, 0, t - end + 1), (_JA, 0, 0, f - end)]
                    elif max(t, f) - end > 255:
                        more.add(i)
                    else:
                        out.append((code, t - end, f - end, k))
            if not more:
                return tuple(out)
            far |= more


def _facts(w: _Writer, link: int, base: int) -> None:
    """The start of every program: what the packet is, into scratch memory, the way
    :func:`~hearthglyph.bench.pcap.decode` reads it. Jumps to ``unsure`` when it can't tell."""
    def at_least(n: int) -> None:
        w.do(_LD_LEN)
        w.when(_JGE, n, no="unsure")

    def transport(n: int) -> None:                   # its header is all there
        w.do(_LD_MEM, _ROOM)
        w.when(_JGE, n, no="unsure")
        w.do(_LD_MEM, _HEAD)
        w.do(_ADD, base + n)
        w.do(_TAX)
        w.do(_LD_LEN)
        w.when(_JGE_X, 0, no="unsure")
        w.do(_LDX_MEM, _HEAD)
        for offset, cell in ((0, _SPORT), (2, _DPORT)):
            w.do(_LD_H_X, base + offset)
            w.do(_ST, cell)

    def keep(cell: int, code: int, k: int) -> None:
        w.do(code, k)
        w.do(_ST, cell)

    w.do(_LD_IMM, 0)
    for cell in range(10):
        w.do(_ST, cell)
    at_least(base + 1)
    if link == 1:
        w.do(_LD_H, 12)
        for tag in (0x8100, 0x88A8):
            w.when(_JEQ, tag, yes="unsure")
        w.when(_JEQ, 0x0800, yes="ip")
        w.when(_JEQ, 0x86DD, yes="ip")
        w.when(_JEQ, 0x0806, no="tests")
        at_least(base + 28)
        keep(_KIND, _LD_IMM, _ARP_KIND)
        keep(_SRC, _LD_W, base + 14)
        keep(_DST, _LD_W, base + 24)
        w.go("tests")
    w.mark("ip")
    w.do(_LD_B, base)
    w.do(_RSH, 4)
    w.when(_JEQ, 6, yes="v6")
    w.when(_JEQ, 4, no="unsure")

    at_least(base + 20)
    keep(_KIND, _LD_IMM, 4)
    keep(_PROTO, _LD_B, base + 9)
    keep(_SRC, _LD_W, base + 12)
    keep(_DST, _LD_W, base + 16)
    w.do(_LD_B, base)
    w.do(_AND, 0x0F)
    w.do(_LSH, 2)
    w.do(_ST, _HEAD)
    w.do(_LDX_MEM, _HEAD)
    w.do(_LD_H, base + 2)
    w.when(_JEQ, 0, yes="unsure")                    # too big for the field to say
    w.when(_JGE_X, 0, no="unsure")
    w.do(_SUB_X)
    w.do(_ST, _ROOM)
    w.do(_LD_H, base + 6)
    w.when(_JSET, 0x1FFF, yes="tests", no="transport")      # a later fragment has no ports

    w.mark("v6")
    at_least(base + 40)
    keep(_KIND, _LD_IMM, 6)
    keep(_HEAD, _LD_IMM, 40)
    keep(_ROOM, _LD_H, base + 4)
    keep(_PROTO, _LD_B, base + 6)
    for extension in (0, 43, 44, 51, 60):
        w.when(_JEQ, extension, yes="unsure")

    w.mark("transport")
    w.do(_LD_MEM, _PROTO)
    w.when(_JEQ, 17, yes="udp")
    w.when(_JEQ, 6, no="tests")
    transport(20)
    keep(_TCP_FLAGS, _LD_B_X, base + 13)
    w.do(_LD_B_X, base + 12)
    w.do(_RSH, 4)
    w.do(_LSH, 2)
    w.do(_TAX)
    w.do(_LD_MEM, _ROOM)
    w.when(_JGE_X, 0, no="tests")
    w.do(_SUB_X)
    w.do(_ST, _SIZE)
    w.go("tests")
    w.mark("udp")
    transport(8)
    w.do(_LD_MEM, _ROOM)
    w.do(_SUB, 8)
    w.do(_ST, _SIZE)
    w.mark("tests")


def _test(w: _Writer, node: _Node, yes: str, no: str, base: int) -> None:
    """Write a test that jumps to ``yes`` or ``no``."""
    if isinstance(node, _Not):
        _test(w, node.part, no, yes, base)
    elif isinstance(node, (_All, _Any)):
        for part in node.parts[:-1]:
            after = w.place()
            if isinstance(node, _All):
                _test(w, part, after, no, base)
            else:
                _test(w, part, yes, after, base)
            w.mark(after)
        _test(w, node.parts[-1], yes, no, base)
    elif isinstance(node, _Proto):
        if node.name in ("ip", "ip6", "arp"):
            w.do(_LD_MEM, _KIND)
            w.when(_JEQ, {"ip": 4, "ip6": 6, "arp": _ARP_KIND}[node.name], yes, no)
        else:
            w.do(_LD_MEM, _PROTO)
            if node.name == "icmp":                  # both kinds
                w.when(_JEQ, 1, yes)
                w.when(_JEQ, 58, yes, no)
            else:
                w.when(_JEQ, _NUMBERS[node.name], yes, no)
    elif isinstance(node, _Flag):
        w.do(_LD_MEM, _TCP_FLAGS)
        w.when(_JSET, _FLAG_BITS[node.letter], yes, no)
    elif isinstance(node, _Size):
        if node.what == "len":
            w.do(_LD_LEN)
        else:
            carries = w.place()
            w.do(_LD_MEM, _PROTO)
            w.when(_JEQ, 6, yes=carries)
            w.when(_JEQ, 17, no=no)
            w.mark(carries)
            w.do(_LD_MEM, _SIZE)
        code, a, b = {">": (_JGT, yes, no), "<=": (_JGT, no, yes), ">=": (_JGE, yes, no), "<": (_JGE, no, yes),
                      "=": (_JEQ, yes, no), "!=": (_JEQ, no, yes)}[node.op]
        w.when(code, node.value, a, b)
    elif isinstance(node, _Ports):
        for side, cell in (("src", _SPORT), ("dst", _DPORT)):
            if node.side not in ("", side):
                continue
            w.do(_LD_MEM, cell)
            for lo, hi in node.ranges:
                if lo == hi:
                    w.when(_JEQ, lo, yes)
                else:
                    after = w.place()
                    w.when(_JGE, lo, no=after)
                    w.when(_JGT, hi, no=yes)
                    w.mark(after)
        w.go(no)
    else:
        _addresses(w, node, yes, no, base)


def _addresses(w: _Writer, node: _Nets, yes: str, no: str, base: int) -> None:
    sides = [i for i, side in enumerate(("src", "dst")) if node.side in ("", side)]
    v4 = [n for n in node.nets if isinstance(n, ipaddress.IPv4Network)]
    v6 = [n for n in node.nets if isinstance(n, ipaddress.IPv6Network)]
    six = w.place()
    w.do(_LD_MEM, _KIND)
    w.when(_JEQ, 6, yes=six)
    w.when(_JEQ, 0, yes=no)
    for i in sides:
        for n in v4:
            w.do(_LD_MEM, (_SRC, _DST)[i])
            if n.prefixlen < 32:
                w.do(_AND, int(n.netmask))
            w.when(_JEQ, int(n.network_address), yes)
    w.go(no)
    w.mark(six)
    for i in sides:
        for n in v6:
            after = w.place()
            for j in range(0, 16, 4):
                mask = int.from_bytes(n.netmask.packed[j:j + 4], "big")
                if mask:
                    w.do(_LD_W, base + 8 + 16 * i + j)
                    if mask != 0xFFFFFFFF:
                        w.do(_AND, mask)
                    w.when(_JEQ, int.from_bytes(n.network_address.packed[j:j + 4], "big"), no=after)
            w.go(yes)
            w.mark(after)
    w.go(no)


def compile_filter(flt: Filter, linktype: int = 1) -> Program | None:
    """A filter as a program for the kernel, for packets of a link type (1 is Ethernet). None if there's
    nothing to compile: an empty filter, a link type it doesn't know, or a filter too long for any kernel."""
    if flt.tree is None or linktype not in _LINK_BYTES:
        return None
    base = _LINK_BYTES[linktype]
    w = _Writer()
    _facts(w, linktype, base)
    _test(w, flt.tree, "yes", "no", base)
    w.mark("yes")
    w.do(_RET, _WHOLE)
    w.mark("no")
    w.do(_RET, 0)
    w.mark("unsure")
    w.do(_RET, _UNSURE)
    if len(w.lines) > 3 * _MAX_PROGRAM:
        return None
    steps = w.finish()
    return Program(steps, linktype) if len(steps) <= _MAX_PROGRAM else None
