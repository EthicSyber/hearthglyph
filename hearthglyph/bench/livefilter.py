'''A live filter for Linux: each new connection is held until a rule, or you, say whether it may go on. It knows which program it is.

::

    with LiveFilter(parse_rules(text)) as live:        # needs root
        for q in live.waiting:                         # what no rule names
            print(q.text)                              # /usr/bin/curl wants to reach example.org (192.0.2.8), tcp port 443
            live.answer(q, "allow", q.lines("allow")[1])      # and from now on: allow out tcp 443 for "/usr/bin/curl"

nftables can't tell which program a connection is for, so its rules can't say. This can: the kernel hands over the first packet of each new
connection (nftables calls that a queue), ``/proc`` says which program is behind it, and it's held up against a rule file
(:mod:`hearthglyph.bench.rulefile`), rules for programs too. What no rule names is asked about, and if nobody answers in time the file's default counts.

It only lasts as long as the program does. Its rules are in a table of their own, ``inet hearthglyph_live``, which goes when it stops. If it
stops without a chance to tidy up, the kernel lets everything through that table from then on, so nothing gets stuck.
It comes after the other rules on the computer: what they stop is never asked about.

What it doesn't hold up: connections that were open already, what stays on the computer, asking a router for an address, what passes
through for containers, and anything other than TCP, UDP and pings.
'''
from __future__ import annotations

import ipaddress
import os
import re
import select
import socket
import struct
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Protocol, Sequence

from .allowed import Connection, Here, decide
from .apply import Runner, _first, _run
from .dns import DnsError, parse_message
from .firewall import FirewallError, _find
from .pcap import Decoded, Packet, decode
from .ports import _proc_addr, service_name
from .rulefile import RuleFile, _uncomment, parse_rules
from .scan import local_networks

__all__ = ["LiveFilter", "Question", "Decision", "Program", "find_program", "add_rule", "NO_RULES"]

#: The rules it starts with if you give none: everything is asked about, and what isn't answered is blocked.
NO_RULES = "default in block\ndefault out block\n"
_TABLE = "hearthglyph_live"
_QUEUE = 17483
_MARK = 0x68676C79                                                     # put on what's to be turned away, for the table's first rule to find
_MOST_WAITING = 200                                                    # questions
_MOST_HELD = 1000                                                      # packets
_AGAIN = 60.0                                                          # an answer for now lasts until it's been quiet for this long
_CLEAR = f"table inet {_TABLE}\ndelete table inet {_TABLE}\n"
_NFT = _CLEAR + f"""table inet {_TABLE} {{
	chain output {{
		type filter hook output priority 10; policy accept;
		meta mark {_MARK:#x} meta l4proto tcp reject with tcp reset
		meta mark {_MARK:#x} reject
		oifname "lo" accept
		ct state established,related accept
		tcp flags & (fin | syn | rst | ack) != syn accept comment "open before this began"
		udp sport 68 udp dport 67 accept
		udp sport 546 udp dport 547 accept
		meta l4proto {{ tcp, udp }} queue num {_QUEUE} bypass
		icmp type echo-request queue num {_QUEUE} bypass
		icmpv6 type echo-request queue num {_QUEUE} bypass
	}}
	chain input {{
		type filter hook input priority 10; policy accept;
		meta mark {_MARK:#x} meta l4proto tcp reject with tcp reset
		meta mark {_MARK:#x} reject
		ct state established udp sport 53 queue num {_QUEUE} bypass comment "only read, for the names"
		iifname "lo" accept
		ct state established,related accept
		tcp flags & (fin | syn | rst | ack) != syn accept
		udp sport 67 udp dport 68 accept
		udp sport 547 udp dport 546 accept
		meta l4proto {{ tcp, udp }} queue num {_QUEUE} bypass
		icmp type echo-request queue num {_QUEUE} bypass
		icmpv6 type echo-request queue num {_QUEUE} bypass
	}}
}}
"""


def _plain(text: str, most: int = 200) -> str:
    """Text from somewhere else, with nothing in it that could move the cursor."""
    text = "".join(c if c.isprintable() else " " for c in text)
    return text if len(text) <= most else text[:most - 1] + "…"


# ------------------------------------------------------------------ which program it is
@dataclass(frozen=True)
class Program:
    """The program behind a connection: its ``path``, its process id, the ``command`` it was started with, and the user it runs as.
    What can't be told is empty."""
    path: str = ""
    pid: int = 0
    command: str = ""
    user: str = ""

    @property
    def name(self) -> str:
        """Its path, or what's known instead."""
        return self.path or "a program that can't be told"

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "pid": self.pid, "command": self.command, "user": self.user}


def _socket(tables: Iterable[str], own: tuple[str, int], far: tuple[str, int] | None) -> tuple[int, int] | None:
    """The inode and user of the socket that fits best, from the text of files such as ``/proc/net/tcp``. ``far`` is None for one that listens."""
    best: tuple[int, int, int] | None = None
    here = ipaddress.ip_address(own[0])
    for text in tables:
        for line in text.splitlines()[1:]:
            f = line.split()
            if len(f) < 10 or not f[1].endswith(f":{own[1]:04X}"):
                continue
            address, _ = _proc_addr(f[1])
            other = _proc_addr(f[2])
            a: Any = ipaddress.ip_address(address)
            a = getattr(a, "ipv4_mapped", None) or a
            b: Any = ipaddress.ip_address(other[0])
            b = getattr(b, "ipv4_mapped", None) or b
            wild = a.is_unspecified and (a.version == here.version or a.version == 6)
            if a != here and not wild:
                continue
            if far is not None and (str(b), other[1]) == far:
                score = 3
            elif other[1] == 0:
                score = 2 if a == here else 1
            else:
                continue                                               # it's talking to somebody else
            if best is None or score > best[0]:
                best = (score, int(f[9]), int(f[7]))
    return None if best is None else best[1:]


def _users(proc: Path) -> dict[int, str]:
    try:                                                               # not pwd, which may ask a server, and that would be held up here
        rows = [x.split(":") for x in Path("/etc/passwd").read_text(encoding="utf-8", errors="replace").splitlines()]
    except OSError:
        return {}
    return {int(r[2]): r[0] for r in rows if len(r) > 2 and r[2].isdigit()}


def _holder(inode: int, proc: Path, first: Iterable[int] = ()) -> int:
    """The process that has a socket open. ``first`` says where to look first."""
    want = f"socket:[{inode}]"

    def has(pid: int) -> bool:
        try:
            with os.scandir(proc / str(pid) / "fd") as fds:
                for fd in fds:
                    try:
                        if os.readlink(fd.path) == want:
                            return True
                    except OSError:
                        pass
        except OSError:
            pass
        return False
    for pid in first:
        if has(pid):
            return pid
    try:
        pids = sorted((int(x) for x in os.listdir(proc) if x.isdigit()), key=lambda p: (p == 1, p))      # init last: it may only hold it for another
    except OSError:
        return 0
    return next((p for p in pids if has(p)), 0)


def find_program(proto: str, own: tuple[str, int], far: tuple[str, int] | None = None, proc: "str | os.PathLike[str]" = "/proc", first: Iterable[int] = ()) -> Program | None:
    """The program behind a connection on this Linux computer. None if there's no socket for it at all.

    :param proto: ``tcp``, ``udp``, ``icmp`` for a ping (whose number then stands for the port), or ``raw`` (and then the protocol's number)
    :param own: this computer's address and port
    :param far: the other end's, or None for a program that's listening
    :param first: process ids to look at first, which saves time
    """
    root = Path(proc)
    tables = []
    for name in (proto, proto + "6"):
        try:
            tables.append((root / "net" / name).read_text(encoding="ascii", errors="replace"))
        except OSError:
            pass
    got = _socket(tables, own, far)
    if got is None:
        return None
    inode, uid = got
    user = _users(root).get(uid, str(uid))
    pid = _holder(inode, root, first) if inode else 0
    if not pid:
        return Program(user=user)
    try:
        path = os.readlink(root / str(pid) / "exe")
    except OSError:
        path = ""
    try:
        command = (root / str(pid) / "cmdline").read_bytes().rstrip(b"\0").replace(b"\0", b" ").decode("utf-8", "replace")
    except OSError:
        command = ""
    if path.endswith(" (deleted)"):                                    # it was updated while it ran
        path = path[:-len(" (deleted)")]
    return Program(path if path.startswith("/") else "", pid, _plain(command), user)


# ----------------------------------------------------------------- the kernel's queue
class Held(Protocol):
    """What gives held packets, and lets them go: the kernel's queue, or a pretend one in a test."""

    def open(self) -> None: ...
    def read(self, wait: float) -> "list[tuple[int, str, bytes, str]]": ...
    def let_go(self, number: int, how: str) -> None: ...
    def close(self) -> None: ...


class _Queue:                                                          # pragma: no cover: only root can, so it's tried by hand
    """nfnetlink_queue, spoken to directly. Each packet has a number, a way (in or out), its bytes from the IP header on, and an interface."""

    def __init__(self, number: int = _QUEUE) -> None:
        self.number = number
        self.socket: socket.socket | None = None
        self.names: dict[int, str] = {}

    @staticmethod
    def _attr(kind: int, data: bytes) -> bytes:
        return struct.pack("=HH", 4 + len(data), kind) + data + b"\0" * (-len(data) % 4)

    def _message(self, kind: int, body: bytes, ack: bool = False) -> bytes:
        body = struct.pack("!BBH", 0, 0, self.number) + body
        return struct.pack("=IHHII", 16 + len(body), 0x0300 | kind, 5 if ack else 1, 1, 0) + body

    def _tell(self, body: bytes, what: str) -> None:
        assert self.socket is not None
        self.socket.send(self._message(2, body, ack=True))
        while True:
            data = self.socket.recv(65536)
            if struct.unpack_from("=H", data, 4)[0] == 2:              # an answer, not a packet
                fault = -struct.unpack_from("=i", data, 16)[0]
                if fault:
                    if fault in (1, 16):                               # not allowed, or taken
                        raise FirewallError("the live filter is running already, in another window")
                    raise FirewallError(f"the kernel couldn't {what}: {os.strerror(fault)}")
                return

    def open(self) -> None:
        try:
            s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 12)
        except OSError as e:
            raise FirewallError(f"the kernel's queue can't be opened: {e.strerror or e}", hint="the kernel may be without nfnetlink_queue") from None
        self.socket = s
        try:
            s.settimeout(5)
            s.bind((0, 0))
            for option in (33, socket.SO_RCVBUF):                      # 33: SO_RCVBUFFORCE, which only root may use
                try:
                    s.setsockopt(socket.SOL_SOCKET, option, 4 << 20)
                    break
                except OSError:
                    pass
            self._tell(self._attr(1, struct.pack("!BBH", 1, 0, 0)), "start a queue")
            self._tell(self._attr(2, struct.pack("!IB", 0xFFFF, 2)), "hand over whole packets")
            self._tell(self._attr(3, struct.pack("!I", 4096)), "make the queue long enough")
        except OSError as e:
            self.close()
            raise FirewallError(f"the kernel's queue can't be used: {e.strerror or e}") from None
        except BaseException:
            self.close()
            raise

    def _interface(self, n: int) -> str:
        if n and n not in self.names:
            try:
                self.names[n] = socket.if_indextoname(n)
            except OSError:
                return ""
        return self.names.get(n, "")

    def read(self, wait: float) -> list[tuple[int, str, bytes, str]]:
        assert self.socket is not None
        if not select.select([self.socket], [], [], wait)[0]:
            return []
        try:
            data = self.socket.recv(1 << 18)
        except OSError:                                                # it was too much at once, and some were lost: they'll be sent again
            return []
        out = []
        at = 0
        while at + 16 <= len(data):
            size, kind = struct.unpack_from("=IH", data, at)
            if size < 16:
                break
            if kind == 0x0300:
                got: dict[int, bytes] = {}
                i, end = at + 20, min(at + size, len(data))
                while i + 4 <= end:
                    n, what = struct.unpack_from("=HH", data, i)
                    if n < 4:
                        break
                    got[what & 0x3FFF] = data[i + 4:i + n]
                    i += n + 3 & ~3
                if 1 in got:
                    number, _, hook = struct.unpack("!IHB", got[1][:7])
                    way = "in" if hook == 1 else "out"
                    out.append((number, way, got.get(10, b""), self._interface(int.from_bytes(got.get(5 if way == "in" else 6, b""), "big"))))
            at += size + 3 & ~3
        return out

    def let_go(self, number: int, how: str) -> None:
        """``allow``, ``block``, or ``refuse``, which sends it round again with a mark on it for the table to turn it away by."""
        body = self._attr(2, struct.pack("!II", {"allow": 1, "block": 0, "refuse": 4}[how], number))
        if how == "refuse":
            body += self._attr(3, struct.pack("!I", _MARK))
        try:
            if self.socket is not None:
                self.socket.send(self._message(1, body))
        except OSError:
            pass                                                       # it's gone already

    def close(self) -> None:
        if self.socket is not None:
            self.socket.close()
            self.socket = None


# --------------------------------------------------------------------- the questions
@dataclass(eq=False)
class Question:
    """A connection that's being held. ``name`` is what its address was looked up as, if that was seen, ``until`` when it's too late to answer
    (by :func:`time.monotonic`), and ``count`` how many packets are held for it."""
    connection: Connection
    program: Program
    name: str = ""
    until: float = 0.0
    near: bool = False                                                 # whether the other end is on this computer's own network
    held: list[int] = field(default_factory=list, repr=False)

    @property
    def count(self) -> int:
        return len(self.held)

    @property
    def far(self) -> str:
        """The other end's address."""
        c = self.connection
        return c.source if c.direction == "in" else c.destination

    @property
    def text(self) -> str:
        """The question in plain words."""
        return _asked(self.connection, self.program, self.name)

    def lines(self, action: str) -> list[str]:
        """Lines for a rule file that would settle it from now on, from the narrowest to the widest: this address, everyone on your own network
        (if it's there), anywhere, and for one going out, whatever this program sends. Empty if a rule file can't say it."""
        c = self.connection
        what = "ping" if c.proto == "icmp" else f"{c.proto} {c.dport}"
        way, word = (c.direction, "from" if c.direction == "in" else "to")
        who = f' for "{self.program.path}"' if self.program.path else ""
        got = [f"{action} {way} {what} {word} {self.far}{who}"]
        got += [f"{action} {way} {what} {word} local{who}"] if self.near else []
        got.append(f"{action} {way} {what}{who}")
        got += [f"{action} {way}{who}"] if way == "out" and who else []
        return [x for x in got if _good(x)]

    def to_dict(self) -> dict[str, Any]:
        return {**_dict(self.connection), "name": self.name, "program": self.program.to_dict()}


@dataclass
class Decision:
    """What was done with a connection: ``when``, the ``verdict`` (allow, block or refuse), and ``why``: the rule, or who said so.
    ``again`` counts the times since that the same thing was settled in the same way."""
    when: float
    connection: Connection
    program: Program
    name: str
    verdict: str
    why: str
    again: int = 0

    @property
    def text(self) -> str:
        """The connection in plain words."""
        return _asked(self.connection, self.program, self.name)

    def to_dict(self) -> dict[str, Any]:
        return {"when": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.when)), "verdict": self.verdict, "why": self.why, **_dict(self.connection), "name": self.name,
                "program": self.program.to_dict()}


def _dict(c: Connection) -> dict[str, Any]:
    return {"direction": c.direction, "proto": c.proto, "source": c.source, "destination": c.destination, "dport": c.dport, "interface": c.interface}


def _asked(c: Connection, p: Program, name: str) -> str:
    far = c.source if c.direction == "in" else c.destination
    where = f"{name} ({far})" if name else far
    service = service_name(c.dport or 0, c.proto) if c.proto != "icmp" else ""
    how = "a ping" if c.proto == "icmp" else f"{c.proto} port {c.dport}" + (f" ({service})" if service else "")
    if c.direction == "in":
        return f"{where} wants to reach {p.name if p.path or c.proto != 'icmp' else 'this computer'}, {how}"
    return f"{p.name} wants to reach {where}, {how}"


def _good(line: str) -> bool:
    try:
        return len(parse_rules(NO_RULES + line, own=()).rules) == 1
    except FirewallError:
        return False                                                   # a path with a quotation mark in it, say


def add_rule(path: "str | os.PathLike[str]", line: str) -> None:
    """Add a rule at the end of a rule file, for Linux only. Nothing else in the file is touched.

    :raises FirewallError: the file or the line can't be read, or the file can't be written. The file is as it was
    """
    file = Path(path)
    try:
        data = file.read_bytes()
        text = data.decode("utf-8")
        parse_rules(text, file.parent)
        last = ""
        for x in text.splitlines():
            m = re.fullmatch(r"\[\s*(\w+)\s*\]", _uncomment(x).strip())
            last = m[1].lower() if m else last
        end = "\r\n" if b"\r\n" in data else "\n"
        more = ("" if text.endswith("\n") or not text else end) + ("" if last == "linux" else f"{end}[linux]{end}") + line + end
        parse_rules(text + more, file.parent)
        with file.open("ab") as f:
            f.write(more.encode())
    except UnicodeDecodeError:
        raise FirewallError(f"{file} isn't UTF-8, so nothing is added to it") from None
    except OSError as e:
        raise FirewallError(f"{file} can't be written: {e.strerror or e}") from None


# ------------------------------------------------------------------------ the filter
class LiveFilter:
    """Holds each new connection until the rules, or :meth:`answer`, say what happens to it. Use it in a ``with``, or call :meth:`start` and
    :meth:`stop`. It needs root, on Linux.

    :param rules: the rules (:data:`NO_RULES` unless you give some). Rules for a program work here
    :param asks: False asks nobody: what no rule names gets the default at once
    :param seconds: how long a question waits for its answer before the default counts
    :param on_change: called, from another thread, when there's a new question or decision
    :param run: runs a command (tests pass a pretend one)
    :param held: where held packets come from (tests pass a pretend one)
    :param find: finds the program behind a connection, as :func:`find_program` does
    """

    def __init__(self, rules: RuleFile | None = None, asks: bool = True, seconds: float = 30.0, on_change: Callable[[], None] | None = None,
                 run: Runner = _run, held: Held | None = None, find: Callable[..., Program | None] = find_program,
                 networks: Callable[[], Sequence[Any]] = lambda: [n.network for n in local_networks()]) -> None:
        if not 5 <= seconds <= 120:
            raise FirewallError("the time to answer in is from 5 seconds to two minutes", hint="programs give up by themselves after about two minutes")
        self.rules = rules or parse_rules(NO_RULES)
        if "leave" in self.rules.defaults.values():                    # what's let go on here is still up to the other rules
            self.rules = replace(self.rules, defaults={way: "allow" if does == "leave" else does for way, does in self.rules.defaults.items()})
        self.asks, self.seconds = asks, seconds
        self.on_change = on_change
        self.run, self.held, self.find, self.networks = run, held if held is not None else _Queue(), find, networks
        self.added: list[str] = []                                     # the lines given with answers, in order
        self.error = ""
        self._waiting: dict[tuple[Any, ...], Question] = {}
        self._done: deque[Decision] = deque(maxlen=2000)
        self._known: dict[tuple[Any, ...], tuple[str, float, float, Decision]] = {}      # what was decided, until when, and how much longer each use makes it
        self._names: dict[str, str] = {}
        self._pids: deque[int] = deque(maxlen=8)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._looked = 0.0
        self._look()

    # -- starting and stopping
    def start(self) -> "LiveFilter":
        """Begin to hold new connections.

        :raises FirewallError: it can't: not Linux, not root, no nft, or it's running already. Nothing is left changed
        """
        if isinstance(self.held, _Queue):
            if not sys.platform.startswith("linux"):
                raise FirewallError("the live filter is only for Linux", hint="macOS and Windows have rules for programs of their own: --apply, or macOS's settings")
            if os.geteuid() != 0:
                raise FirewallError("the live filter needs root", hint='use sudo "$(which hearthglyph)" firewall --live')
        self.held.open()                                               # first, so that there's someone to answer once the table is there
        code, _, err = self.run([_find("nft") or "nft", "-f", "-"], _NFT)
        if code != 0:
            self.held.close()
            raise FirewallError(f"nft couldn't put the live filter's table in place, so nothing was changed: {_first(err)}",
                                hint="is nftables installed, and does the kernel have nft_queue?")
        self._thread = threading.Thread(target=self._work, name="live filter", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        """Take its table away. What's still waiting gets the default."""
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(10)
            self._thread = None

    def __enter__(self) -> "LiveFilter":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    @property
    def running(self) -> bool:
        """Whether it's holding connections."""
        return self._thread is not None and self._thread.is_alive()

    def _work(self) -> None:
        try:
            while not self._stop.is_set():
                for number, way, data, interface in self.held.read(0.2):
                    try:
                        self._take(number, way, data, interface)
                    except Exception:                                  # one packet it can't make out mustn't stop the rest
                        self.held.let_go(number, self.rules.defaults[way])
                self._late()
        except Exception as e:
            self.error = f"the live filter has stopped: {e}"
        finally:
            code, _, err = self.run([_find("nft") or "nft", "-f", "-"], _CLEAR)
            if code != 0:
                self.error = f"its table couldn't be taken away, but it lets everything through now: {_first(err)}"
            with self._lock:
                for q in list(self._waiting.values()):
                    self._settle(q, self.rules.defaults[q.connection.direction], "it was stopped")
            self.held.close()
            self._changed()

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

    # -- what's known
    @property
    def waiting(self) -> list[Question]:
        """The questions, the one that has waited longest first."""
        with self._lock:
            return list(self._waiting.values())

    @property
    def decisions(self) -> list[Decision]:
        """What was done lately, oldest first."""
        with self._lock:
            return list(self._done)

    def _look(self) -> None:
        """Which networks are local, now and then: a laptop moves about."""
        if self._looked and time.monotonic() - self._looked < 30:
            return
        self._looked = time.monotonic()
        near = tuple(self.networks())
        if near != getattr(self, "_near", None):
            self._near = near
            with self._lock:
                self._known.clear()
        self._wall = self.rules.firewall("linux")

    # -- one packet
    def _take(self, number: int, way: str, data: bytes, interface: str) -> None:
        d = decode(Packet(0.0, data, 101, len(data)))
        ping = d.proto in ("icmp", "icmpv6")
        if way == "in" and d.proto == "udp" and d.sport == 53:
            self.held.let_go(number, "allow")                          # an answer to what was let out already: it's only read
            self._name(d)
            return
        if not ping and d.proto not in ("tcp", "udp"):
            self.held.let_go(number, self.rules.defaults[way])         # a piece of one, or something odd
            return
        self._look()
        own, far = ((d.dst, d.dport), (d.src, d.sport)) if way == "in" else ((d.src, d.sport), (d.dst, d.dport))
        if ping:
            at = 40 if d.ip == 6 else (data[0] & 15) * 4
            own = (own[0], int.from_bytes(data[at + 4:at + 6], "big"))
        first = tuple(self._pids)
        program = None if ping and way == "in" else self.find("icmp" if ping else d.proto, own, None if way == "in" else (far[0], 0 if ping else far[1]), first=first)
        if program is None and ping and way == "out":                  # root's pings can go out through a raw socket, whose number is the protocol's
            program = self.find("raw", (own[0], 58 if d.ip == 6 else 1), (far[0], 0), first=first)
        if program is None and way == "in" and not ping:
            self.held.let_go(number, "allow")                          # nobody's listening, so the kernel turns it away by itself
            return
        program = program or Program()
        if program.pid and program.pid not in self._pids:
            self._pids.appendleft(program.pid)
        c = Connection(way, "icmp" if ping else d.proto, None if ping else d.dport, d.src, d.dst, program=program.path, interface=interface)
        key = (c.direction, c.proto, c.dport, c.source, c.destination, c.program, c.interface)
        with self._lock:
            now = time.monotonic()
            known = self._known.get(key)
            if known is not None and known[1] > now:
                verdict, until, longer, before = known
                self._known[key] = (verdict, max(until, now + longer), longer, before)
                before.again += 1
                self.held.let_go(number, verdict)
                return
            q = self._waiting.get(key)
            if q is not None:
                q.held.append(number)
                return
            q = Question(c, program, self._names.get(far[0], ""), now + self.seconds, self._is_near(far[0]), [number])
            self._waiting[key] = q
            verdict, why = self._by_rules(q)
            if not verdict and not self.asks:
                verdict, why = self.rules.defaults[way], "no rule names it" if program.path or ping and way == "in" else "no rule names it, and its program can't be told"
            if not verdict and (len(self._waiting) > _MOST_WAITING or sum(x.count for x in self._waiting.values()) > _MOST_HELD):
                verdict, why = self.rules.defaults[way], "too many were waiting"
            if verdict:
                self._settle(q, verdict, why)
        self._changed()

    def _is_near(self, address: str) -> bool:
        a = ipaddress.ip_address(address)
        return any(a in n for n in self._near if n.version == a.version)

    def _name(self, d: Decoded) -> None:
        """Remember which names an answer from a name server gives to which addresses."""
        try:
            m = parse_message(d.payload)
        except (DnsError, ValueError, IndexError, struct.error):
            return
        if not m.questions:
            return
        asked = _plain(str(m.questions[0][0]).rstrip("."), 100)
        with self._lock:
            for r in m.answers:
                if r.type in ("A", "AAAA"):
                    self._names.pop(str(r.data), None)
                    self._names[str(r.data)] = asked
            while len(self._names) > 5000:
                self._names.pop(next(iter(self._names)))

    def _by_rules(self, q: Question) -> tuple[str, str]:
        """What the rules say, and which one. Empty if none names it, or if it depends on something that can't be told."""
        a = decide(self._wall, q.connection, Here(self._near))
        if not a.verdict or any(w.rule is None for w in a.ways):
            return "", ""
        r = a.ways[0].rule
        return a.verdict, "" if r is None else r.name or r.raw or r.text

    def _settle(self, q: Question, verdict: str, why: str, lasts: float = float("inf"), longer: float = 0.0) -> None:
        for number in q.held:
            self.held.let_go(number, verdict)
        done = Decision(time.time(), q.connection, q.program, q.name, verdict, why)
        self._done.append(done)
        c = q.connection
        key = (c.direction, c.proto, c.dport, c.source, c.destination, c.program, c.interface)
        self._waiting.pop(key, None)
        if len(self._known) >= 10_000:
            self._known.clear()
        self._known[key] = (verdict, time.monotonic() + lasts, longer, done)

    def _late(self) -> None:
        """Give what nobody answered in time the default."""
        with self._lock:
            late = [q for q in self._waiting.values() if q.until <= time.monotonic()]
            for q in late:
                self._settle(q, self.rules.defaults[q.connection.direction], "nobody answered", _AGAIN)
        if late:
            self._changed()

    # -- your answer
    def answer(self, question: Question, action: str, line: str = "") -> bool:
        """Let a connection go on (``allow``), drop it (``block``) or turn it away (``refuse``). False if it was too late.

        Without a ``line`` it's for now: the same again gets the same answer, until there's been none for a minute. With one, such as one of
        :meth:`Question.lines`, that rule counts from now on, and settles what else is waiting that it fits. It isn't written to a file: :func:`add_rule` does that.

        :raises FirewallError: the line can't be read
        """
        if action not in ("allow", "block", "refuse"):
            raise FirewallError(f"an answer is allow, block or refuse, not {action!r}")
        with self._lock:
            there = question in self._waiting.values()
            if line:
                got = parse_rules(NO_RULES + line, own=())
                if len(got.rules) != 1:
                    raise FirewallError("that isn't one rule")
                self.rules.rules += got.rules
                self.rules.systems += [("linux",)]
                self.added.append(line)
                self._known.clear()
                self._wall = self.rules.firewall("linux")
            if there:
                self._settle(question, action, "you said so" + (f": {line}" if line else ""), _AGAIN, _AGAIN)
            if line:
                for q in list(self._waiting.values()):
                    verdict, why = self._by_rules(q)
                    if verdict:
                        self._settle(q, verdict, why)
        self._changed()
        return there

    def __iter__(self) -> Iterator[Decision]:
        """The decisions as they come, until it stops."""
        last: Decision | None = None
        while True:
            running = self.running
            for d in self.decisions if last is None else _after(self.decisions, last):
                last = d
                yield d
            if not running:
                return
            time.sleep(0.1)


def _after(some: list[Decision], last: Decision) -> list[Decision]:
    at = next((i for i in range(len(some) - 1, -1, -1) if some[i] is last), -1)
    return some[at + 1:]
