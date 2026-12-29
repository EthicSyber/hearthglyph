"""Finding devices: targets, the system's tables, what devices answer, whole scans of a pretend network, the
screen and the command line."""
import ipaddress
import json
import socket
import struct
import threading
import time

import pytest
from test_portscan import PretendDialler

from hearthglyph.bench import scan as scanning
from hearthglyph.bench.dns import Message, Record, encode_message
from hearthglyph.bench.portscan import PortScanner
from hearthglyph.bench.scan import (Heard, Host, LocalNetwork, Scanner, ScanError, Wire, discover, netbios_names, outside,
                                    parse_arp, parse_ifconfig, parse_proc_arp, parse_targets, upnp_answer)
from hearthglyph.bench.scan_ui import DeviceScene
from hearthglyph.bench.sockets_ui import SocketScene
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App

HOME = LocalNetwork("en0", "192.168.1.5", ipaddress.IPv4Network("192.168.1.0/24"), "a4:83:e7:01:02:03", True, "192.168.1.1")


class PretendWire:
    """A home network with a router, a silent computer, a Mac, a TV and a phone that left a while ago."""

    def __init__(self, can_ping=True, table=True, networks=(HOME,)):
        self.networks, self.can_ping, self.has_table = list(networks), can_ping, table
        self.table = {"192.168.1.60": "02:00:00:00:00:60"}
        self.pings = {"192.168.1.1": 2.0, "192.168.1.20": 4.5, "192.168.1.40": 12.0}
        self.silent = {"192.168.1.10": "00:11:22:00:00:10"}
        self.open = {}
        self.sent, self.heard, self.closed = [], [], False

    def ping(self, a):
        self.sent.append(("ping", a))
        if a in self.pings:
            if a.startswith("192.168.1."):
                self.table[a] = f"00:11:22:00:00:{int(a.split('.')[-1]):02d}"
            self.heard.append(Heard(a, "ping", self.pings[a]))
        self._arp(a)

    def _arp(self, a):
        if a in self.silent:
            self.table[a] = self.silent[a]

    def nudge(self, a):
        self.sent.append(("nudge", a))
        self._arp(a)

    def knock(self, a, port):
        self.sent.append(("knock", a, port))
        if a in self.open:
            self.heard.append(Heard(a, "port", 9.0, port=port if port in self.open[a] else 0))
        return True

    def call_out(self):
        self.sent.append(("call",))
        self.heard.append(Heard("192.168.1.20", "mdns", names={"Adas-Mac"}, services={"_odd._tcp.local"}))
        self.heard.append(Heard("192.168.1.40", "upnp", kinds={"media player"}, software="Acme/2", location="http://192.168.1.40/d"))
        self.heard.append(Heard("192.168.9.9", "mdns", names={"elsewhere"}))

    def ask_mdns(self, names):
        self.sent.append(("mdns", *names))
        if "_odd._tcp.local" in names:
            self.heard.append(Heard("192.168.1.20", "mdns", names={"Ada's Mac"}, kinds={"SSH"}))

    def listen(self, wait):
        out, self.heard = self.heard, []
        if not out:
            time.sleep(min(wait, 0.002))
        return out

    def neighbours(self):
        return dict(self.table) if self.has_table else None

    def name_of(self, a):
        if a == "192.168.1.60":
            raise scanning.ScanError("no answer")
        return {"192.168.1.1": "gateway.lan", "192.168.1.10": "nas.lan"}.get(a, "")

    def describe(self, a, location):
        return "Lounge TV", "Acme V5"

    def close(self):
        self.closed = True


def scan(target="192.168.1.0/24", wire=None, **kw):
    wire = wire or PretendWire()
    return Scanner(parse_targets([target]), pace=1000, timeout=0.02, wire=wire, **kw).run(), wire


# ----------------------------------------------------------------- targets
def test_targets():
    assert parse_targets(["192.168.1.0/30", "192.168.1.2-4"]) == [f"192.168.1.{n}" for n in (1, 2, 3, 4)]
    assert parse_targets(["10.0.0.0/31"]) == ["10.0.0.0", "10.0.0.1"] and parse_targets(["10.0.0.7"]) == ["10.0.0.7"]
    assert len(parse_targets(["192.168.1.5/24"])) == 254                       # an address in its network: the network
    assert parse_targets(["localhost"]) == ["127.0.0.1"]
    for bad, problem in (("10.0.0.0/8", "at most 4,096"), ("fe80::1", "only IPv4"), ("224.0.0.251", "one device's"),
                         ("0.0.0.0", "one device's"), ("no-such-host.invalid", "no such host"), ("3232235777", "isn't"),
                         ("192.168.1.0/99", "too long"), ("a b/c", "isn't")):
        with pytest.raises(HearthValueError, match=problem):
            parse_targets([bad])
    with pytest.raises(HearthValueError, match="at most"):
        parse_targets(["10.0.0.0/20", "10.1.0.0/24"])


def test_whats_outside():
    assert outside(["127.0.0.1", "10.0.0.1", "169.254.1.1", "8.8.8.8", "100.64.0.1"]) == ["8.8.8.8", "100.64.0.1"]


def test_a_very_big_network_is_scanned_in_part():
    big = LocalNetwork("en0", "10.3.4.5", ipaddress.IPv4Network("10.0.0.0/8"))
    assert big.target == "10.3.4.0/24" and HOME.target == "192.168.1.0/24"


# ------------------------------------------------------------ the system's tables
IFCONFIG = """lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\tinet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\tether a4:83:e7:1:2:3
\tinet6 fe80::1%en0 prefixlen 64 secured scopeid 0xb
\tinet 192.168.1.5 netmask 0xffffff00 broadcast 192.168.1.255
en5: flags=8822<BROADCAST,SMART,SIMPLEX,MULTICAST> mtu 1500
\tinet 10.9.9.9 netmask 0xffffff00 broadcast 10.9.9.255
utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1380
\tinet 10.8.0.2 --> 10.8.0.1 netmask 0xffffffff
"""


def test_reading_ifconfig():
    got = parse_ifconfig(IFCONFIG)
    assert [(n.name, n.address, str(n.network), n.mac) for n in got] == [
        ("lo0", "127.0.0.1", "127.0.0.0/8", ""), ("en0", "192.168.1.5", "192.168.1.0/24", "a4:83:e7:01:02:03"),
        ("utun4", "10.8.0.2", "10.8.0.2/32", "")]


def test_this_computers_networks(monkeypatch):
    monkeypatch.setattr(scanning.sys, "platform", "darwin")
    monkeypatch.setattr(scanning, "_run", lambda cmd: IFCONFIG if cmd[0] == "ifconfig" else "    gateway: 192.168.1.1\n")
    monkeypatch.setattr(scanning, "_way_out", lambda: "192.168.1.5")
    assert scanning.local_networks() == [HOME]                                  # not loopback, nor a link of one


def test_reading_neighbour_tables():
    assert parse_proc_arp("IP address  HW type  Flags  HW address  Mask  Device\n"
                          "192.168.1.1  0x1  0x2  00:11:22:33:44:55  *  eth0\n"
                          "192.168.1.9  0x1  0x0  00:00:00:00:00:00  *  eth0\n") == {"192.168.1.1": "00:11:22:33:44:55"}
    assert parse_arp("? (192.168.1.1) at 0:11:22:3:44:55 on en0 ifscope [ethernet]\n"
                     "nas (192.168.1.7) at (incomplete) on en0 ifscope [ethernet]\n"
                     "? (192.168.1.255) at ff:ff:ff:ff:ff:ff on en0 ifscope [ethernet]\n"
                     "? (224.0.0.251) at 1:0:5e:0:0:fb on en0 ifscope permanent [ethernet]\n") == {
        "192.168.1.1": "00:11:22:03:44:55"}


def test_reading_windows_tables():
    def address(a, index, mask, state):
        return socket.inet_aton(a) + struct.pack("<I", index) + socket.inet_aton(mask) + struct.pack("<IIHH", 1, 65535, 0, state)
    table = struct.pack("<I", 3) + address("192.168.1.8", 9999, "255.255.255.0", 5) + address(
        "10.0.0.8", 9998, "255.0.0.0", 8) + address("0.0.0.0", 9997, "0.0.0.0", 1)
    got = scanning._windows_networks(table)
    assert [(n.address, str(n.network)) for n in got] == [("192.168.1.8", "192.168.1.0/24")] and got[0].name

    def near(a, mac, kind):
        return struct.pack("<II", 9, len(mac)) + mac.ljust(8, b"\0") + socket.inet_aton(a) + struct.pack("<I", kind)
    table = struct.pack("<I", 4) + near("192.168.1.1", bytes([0, 1, 2, 3, 4, 5]), 3) + near(
        "192.168.1.2", bytes([0, 1, 2, 3, 4, 6]), 2) + near("224.0.0.22", bytes([1, 0, 0x5E, 0, 0, 22]), 4) + near(
        "192.168.1.3", b"", 3)
    assert scanning._windows_neighbours(table) == {"192.168.1.1": "00:01:02:03:04:05"}
    assert scanning._rows(b"") == [] and scanning._rows(struct.pack("<I", 50) + b"x" * 24) == [b"x" * 24]


def test_this_computer_really():
    for net in scanning.local_networks():
        assert ipaddress.IPv4Address(net.address) in net.network and not net.network.is_loopback
    assert scanning.neighbours() is None or isinstance(scanning.neighbours(), dict)
    assert isinstance(scanning.gateway(), str)


# --------------------------------------------------------------- what devices say
def netbios(names, mac=bytes([0, 1, 2, 3, 4, 5])):
    body = bytes([len(names)]) + b"".join(n.ljust(15) + bytes([kind, flags, 0]) for n, kind, flags in names) + mac + bytes(40)
    return (b"HG\x84\0\0\0\0\1\0\0\0\0" + scanning.NETBIOS_ASK[12:46] + b"\0\x21\0\1\0\0\0\0" + struct.pack("!H", len(body)) + body)


def test_windows_names():
    data = netbios([(b"WORKGROUP", 0, 0x80), (b"OMEN", 0, 4), (b"OMEN", 0x20, 4)])
    assert netbios_names(data) == ("OMEN", "00:01:02:03:04:05", True)
    assert netbios_names(netbios([(b"P\x1b[31m", 0, 0)], bytes(6))) == ("P\\x1b[31m", "", False)
    for cut in range(len(data) - 46):
        netbios_names(data[:cut])                                              # cut short anywhere: no crash
    assert netbios_names(data[:70]) is None and netbios_names(b"") is None


def test_upnp_answers():
    got = upnp_answer(b"HTTP/1.1 200 OK\r\nST: urn:schemas-upnp-org:device:MediaRenderer:1\r\nServer: Acme\x1b/2\r\n"
                      b"LOCATION: http://192.168.1.40/d.xml\r\n\r\n")
    assert got == {"server": "Acme\\x1b/2", "location": "http://192.168.1.40/d.xml", "kind": "media player"}
    assert upnp_answer(b"NOTIFY * HTTP/1.1\r\n\r\n") is None and upnp_answer(b"\xff\xfe") is None


def test_a_description_only_comes_from_the_device_itself():
    page = (b"<root><friendlyName>Lounge &amp; TV\x1b[31m</friendlyName><manufacturer>Acme</manufacturer>"
            b"<modelName>Acme V5</modelName></root>")
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()

    def serve():
        conn, _ = srv.accept()
        conn.recv(4096)
        conn.sendall(b"HTTP/1.0 200 OK\r\n\r\n" + page)
        conn.close()
    threading.Thread(target=serve, daemon=True).start()
    port = srv.getsockname()[1]
    try:
        for elsewhere in (f"http://localhost:{port}/", f"https://127.0.0.1:{port}/", "file:///etc/passwd", ""):
            assert scanning._description("127.0.0.1", elsewhere, 5) == ("", "")
        assert scanning._description("127.0.0.1", f"http://127.0.0.1:{port}/d.xml", 5) == ("Lounge & TV\\x1b[31m", "Acme V5")
    finally:
        srv.close()


def mdns(*records):
    m = Message(0x4847, True, 0, True, False, False, False, False, False, 0)
    m.answers = [Record(*r) for r in records]
    return encode_message(m)


def test_mdns_answers():
    got = scanning._mdns_answer(mdns(("_services._dns-sd._udp.local.", "PTR", 9, "_ipp._tcp.local.")), "192.168.1.9")
    assert [(h.address, h.services, h.kinds) for h in got] == [("192.168.1.9", {"_ipp._tcp.local"}, {"printer"})]
    got = scanning._mdns_answer(mdns(("20.1.168.192.in-addr.arpa.", "PTR", 9, "Adas-Mac.local.")), "192.168.1.20")
    assert [(h.address, h.names) for h in got] == [("192.168.1.20", {"Adas-Mac"})]
    asleep = mdns(("nas.local.", "A", 9, "192.168.1.30"))                       # one speaking for another
    assert [h.address for h in scanning._mdns_answer(asleep, "192.168.1.2")] == ["192.168.1.30"]
    crowd = mdns(("a.local.", "A", 9, "192.168.1.30"), ("b.local.", "A", 9, "192.168.1.31"))
    assert scanning._mdns_answer(crowd, "192.168.1.2") == []


def test_pings():
    token = bytes(range(16))
    ask = scanning._ping_packet(7, token)
    assert ask[0] == 8 and scanning._checksum(ask) == 0
    pong = b"\0" + ask[1:]
    assert scanning._is_pong(pong, token) and scanning._is_pong(b"\x45" + bytes(19) + pong, token)
    assert not scanning._is_pong(ask, token) and not scanning._is_pong(pong[:-1] + b"x", token) and not scanning._is_pong(b"", token)


# ------------------------------------------------------------------ whole scans
def test_a_home_network():
    seen = []
    found, wire = scan(on_change=lambda: seen.append(1))
    assert found.finished and found.asked == 254 and found.notes == [] and wire.closed and seen
    assert [h.address for h in found.found] == ["192.168.1.1", "192.168.1.5", "192.168.1.10", "192.168.1.20", "192.168.1.40",
                                                "192.168.1.60"]
    router, me, nas, mac, tv, phone = found.found
    assert router.router and router.what == "router" and router.name == "gateway.lan" and router.ms == 2.0
    assert me.here and me.mac == HOME.mac and me.what == "this computer"
    assert nas.name == "nas.lan" and nas.how == {"neighbour"} and not nas.quiet      # ignores pings, still found
    assert mac.name == "Ada's Mac" and mac.kinds == {"SSH"} and mac.how == {"ping", "neighbour", "mdns"}
    assert tv.name == "Lounge TV" and tv.what == "Acme V5, media player" and tv.software == "Acme/2"
    assert phone.quiet and phone.made_up and not phone.how                            # remembered, but not answering
    assert ("ping", "192.168.1.5") not in wire.sent                                   # no need to ask this computer
    knocked = {s[1] for s in wire.sent if s[0] == "knock"}
    assert knocked == {"192.168.1.60"}                                                # only the doubtful one
    assert sum(s == ("ping", "192.168.1.99") for s in wire.sent) == 2 and sum(s == ("ping", "192.168.1.1") for s in wire.sent) == 1
    d = json.loads(json.dumps(found.to_dict()))
    assert d["hosts"][3]["names"] == {"mdns": "Ada's Mac"} and d["hosts"][5]["quiet"]


def test_a_remembered_device_that_answers_isnt_quiet():
    wire = PretendWire()
    wire.open["192.168.1.60"] = {443}
    host = scan(wire=wire)[0].hosts["192.168.1.60"]
    assert not host.quiet and host.how == {"port", "neighbour"} and host.ports == {443}


def test_a_remembered_device_the_system_gives_up_on_is_left_out():
    wire = PretendWire()
    real = wire.knock
    wire.knock = lambda a, port: (wire.table.pop(a, None), real(a, port))[1]
    assert "192.168.1.60" not in scan(wire=wire)[0].hosts


def test_beyond_this_segment():
    wire = PretendWire()
    wire.pings["10.2.0.1"] = 8.0
    wire.open["10.2.0.5"] = {443}
    wire.open["10.2.0.6"] = set()                                                     # it refuses, so it's there
    found, _ = scan("10.2.0.1-9", wire)
    assert [(h.address, h.how, h.ports) for h in found.found] == [
        ("10.2.0.1", {"ping"}, set()), ("10.2.0.5", {"port"}, {443}), ("10.2.0.6", {"port"}, set())]
    kinds = {s[0] for s in wire.sent}
    assert "nudge" not in kinds and "call" not in kinds                               # those are for this network only


def test_without_pings_or_a_neighbour_table():
    wire = PretendWire(can_ping=False)
    found, _ = scan(wire=wire)
    assert "192.168.1.10" in found.hosts and not any(s[0] == "ping" for s in wire.sent)
    assert "no pings" in found.notes[0]
    wire = PretendWire(can_ping=False, table=False)
    wire.open["192.168.1.10"] = {443}
    found, _ = scan("192.168.1.9-11", wire)
    assert list(found.hosts) == ["192.168.1.10"] and found.hosts["192.168.1.10"].ports == {443}


def test_one_device_answering_for_everything():
    wire = PretendWire()
    wire.silent = {f"192.168.1.{n}": "00:11:22:00:00:01" for n in range(100, 200)}
    found, _ = scan(wire=wire)
    assert "192.168.1.150" not in found.hosts and "192.168.1.1" in found.hosts
    assert "answers for 100 addresses" in found.notes[0]


def test_the_pace_is_kept():
    start = time.monotonic()
    Scanner(parse_targets(["10.2.0.1-20"]), pace=100, timeout=0.01, wire=PretendWire(can_ping=True, networks=())).run()
    assert time.monotonic() - start > 0.8                                             # 120 questions, 100 a second
    for bad in ({"pace": 0}, {"pace": 1001}, {"pace": -1}, {"timeout": 0}):
        with pytest.raises(HearthValueError):
            Scanner(["10.0.0.1"], **bad)
    with pytest.raises(HearthValueError, match="nothing"):
        Scanner([])


def test_stopping_early_and_watching():
    s = Scanner(parse_targets(["192.168.1.0/24"]), pace=50, timeout=0.02, wire=PretendWire()).start()
    end = time.monotonic() + 5
    while "192.168.1.1" not in s.so_far().hosts and time.monotonic() < end:
        time.sleep(0.01)
    assert s.running and 0 <= s.progress < 1 and "asking" in s.doing
    s.stop()
    while s.running and time.monotonic() < end:
        time.sleep(0.01)
    found = s.so_far()
    assert not found.finished and s.doing == "stopped" and "stopped before the end" in found.notes[-1]


def test_a_scan_that_breaks_says_so():
    wire = PretendWire()
    wire.listen = lambda wait: 1 / 0
    s = Scanner(["192.168.1.1"], pace=1000, timeout=0.02, wire=wire).start()
    end = time.monotonic() + 5
    while s.running and time.monotonic() < end:
        time.sleep(0.01)
    assert isinstance(s.error, ZeroDivisionError) and wire.closed


def test_no_network_at_all():
    with pytest.raises(ScanError, match="on a network"):
        discover(wire=PretendWire(networks=()))


def listening():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    return srv, srv.getsockname()[1]


def test_the_real_wire_on_this_computer(monkeypatch):
    srv, port = listening()
    monkeypatch.setattr(scanning, "KNOCKS", (port,))
    wire = Wire(timeout=1.0, networks=[])
    try:
        assert wire.knock("127.0.0.1", port)
        end, heard = time.monotonic() + 5, []
        while not heard and time.monotonic() < end:
            heard = wire.listen(0.1)
        assert [(h.address, h.how, h.port) for h in heard] == [("127.0.0.1", "port", port)]
        wire.close()
        found = Scanner(["127.0.0.1"], pace=1000, timeout=0.5, wire=Wire(0.5, networks=[])).run()
        assert found.hosts["127.0.0.1"].how <= {"ping", "port"} and found.finished
    finally:
        srv.close()


# ---------------------------------------------------------------------- the screen
def screen(targets=(), wire=None, size=(120, 24), identify=None, **kw):
    from hearthglyph.bench.scan_ui import ScanScene
    made = []

    def scanner(addresses, pace, timeout, on_change):
        made.append(addresses)
        return Scanner(addresses, 1000, 0.02, wire or PretendWire(), on_change)

    def prober(addresses, ports, pace, timeout, on_change):
        return PortScanner(addresses, ports, 1000, 0.02, PretendDialler(), on_change, identify=identify)
    sc = ScanScene(targets, networks=lambda: [HOME], scanner=scanner, prober=prober, **kw)
    app = App(sc, headless=size)
    app.step()
    return sc, app, made


def test_the_screen_waits_for_you_then_finds_them():
    sc, app, made = screen()
    assert app.wait_until(lambda: sc.input.value == "192.168.1.0/24", 3)
    shot = app.step()
    assert "192.168.1.0/24" in shot and "harmless questions" in shot and made == []      # nothing sent until enter
    app.feed("enter")
    assert app.wait_until(lambda: sc.scan is not None and sc.scan.finished and not sc.busy, 10)
    shot = app.step()
    assert "6 devices among 254 addresses" in shot and "Ada's Mac" in shot and "Lounge TV" in shot and "silent now" in shot
    app.feed("end")
    assert "asleep, or gone" in app.step()
    app.feed("home", "ctrl+y")
    app.feed("enter")
    app.step()
    device = app.scene
    assert isinstance(device, DeviceScene)
    assert app.wait_until(lambda: not device.busy and device.device is not None, 10)
    shot = app.step()
    assert "gateway.lan" in shot and "2 open" in shot and "telnet" in shot and "unencrypted" in shot
    assert "closed too" in shot
    app.feed("a")
    assert "ftp" in app.step()
    app.feed("a")
    app.step()
    app.feed("end", "enter")                                              # port 80: talk to it
    app.step()
    assert isinstance(app.scene, SocketScene) and app.scene.port == 80
    app.scene.close()
    app.pop(app.scene)
    app.feed("escape")
    app.step()
    assert app.scene is sc and sc.table.current["address"] == "192.168.1.1"
    assert "23,80" in app.step()                                               # and the list knows now
    app.feed("enter")
    app.step()
    assert app.scene is not sc and not app.scene.busy                          # known already: not tried again


def test_the_screen_tries_ports_on_everything():
    sc, app, _ = screen(["192.168.1.0/24"], ports="23,80,445,udp:53")
    assert app.wait_until(lambda: sc.probe is not None and sc.probe.finished and not sc.busy and "ports tried" in app.step(), 10)
    shot = app.step()
    assert "23,80,udp:53" in shot and "445" in shot
    assert "192.168.1.60" not in sc.probe.addresses                            # it's silent now
    app.feed("p")
    app.step()
    app.feed("ctrl+u", *"nonsense", "enter")
    assert "isn't a port" in app.step() and app.scene is sc
    app.feed("p", "ctrl+u", *"80", "enter")
    assert app.wait_until(lambda: sc.tried == "80" and not sc.busy, 10)
    app.step()
    app.feed("ctrl+y")
    app.step()


def test_the_screen_says_whats_running():
    from test_services import pretend
    sc, app, _ = screen(["192.168.1.1-9"], ports="23,80", identify=pretend)
    assert app.wait_until(lambda: sc.probe is not None and sc.probe.finished and not sc.busy, 10)
    assert "23 OpenSSH 9.6" in app.step()
    app.feed("enter")
    shot = app.step()
    assert "OpenSSH 9.6 (Ubuntu-3)" in shot and "its name as OMEN" in shot
    app.feed("end")
    shot = app.step()
    assert "Lounge" in shot and "signed by itself, expired (TLSv1.2)" in shot


def test_the_screen_asks_about_other_peoples_addresses():
    sc, app, made = screen(["8.8.8.8"])
    assert app.wait_until(lambda: app.scene is not sc, 5)
    assert "Is it yours?" in app.step() and made == []
    app.feed("escape")
    app.step()
    assert app.scene is sc and made == []
    sc, app, made = screen(["8.8.8.8"], mine=True)
    assert app.wait_until(lambda: made == [["8.8.8.8"]], 5)
    sc, app, made = screen(["10.0.0.0/8"])
    assert app.wait_until(lambda: sc.error, 5)
    assert "at most 4,096" in app.step() and made == []


def test_a_devices_name_cant_style_the_screen():
    wire = PretendWire()
    wire.name_of = lambda a: "[red]x[/]"
    sc, app, _ = screen(["192.168.1.1-12"], wire)
    assert app.wait_until(lambda: sc.scan is not None and sc.scan.finished and not sc.busy, 10)
    assert "[red]x[/]" in app.step()


@pytest.mark.parametrize("size", [(60, 12), (30, 8), (100, 24)])
def test_the_screen_fits(size):
    sc, app, _ = screen(["192.168.1.1-60"], size=size)
    assert app.wait_until(lambda: sc.scan is not None and sc.scan.finished and not sc.busy, 10)
    app.step()


# ----------------------------------------------------------------- the command line
def test_the_command_line(capsys, monkeypatch):
    from hearthglyph.__main__ import main
    monkeypatch.setattr(scanning, "Wire", lambda timeout: PretendWire())
    monkeypatch.setattr(scanning, "local_networks", lambda: [HOME])
    fast = ["--pace", "1000", "--timeout", "0.02"]
    assert main(["scan", "--format", "text", *fast]) == 0
    out = capsys.readouterr().out
    assert out.startswith("192.168.1.0/24: 6 devices among 254 addresses") and "Lounge TV" in out and "silent now" in out
    assert main(["scan", "192.168.1.1-40", "--format", "json", *fast]) == 0
    assert len(json.loads(capsys.readouterr().out)["hosts"]) == 5
    monkeypatch.setattr(PretendWire, "name_of", lambda self, a: "=1+1")
    assert main(["scan", "192.168.1.1", "--format", "csv", *fast]) == 0
    assert capsys.readouterr().out.splitlines()[1].startswith("192.168.1.1,'=1+1,router,00:11:22:00:00:01,2.0,")
    assert main(["scan", "--networks"]) == 0
    assert "router 192.168.1.1" in capsys.readouterr().out
    assert main(["scan", "--networks", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["interface"] == "en0"


@pytest.mark.parametrize("args, problem", [(["8.8.8.8"], "--mine"), (["nonsense/3"], "isn't an IP"), (["10.0.0.1", "--pace", "5000"], "pace"),
                                           (["10.0.0.0/8"], "at most"), (["10.0.0.1", "--format", "markdown"], "prints")])
def test_the_command_line_says_whats_wrong(capsys, args, problem):
    from hearthglyph.__main__ import main
    with pytest.raises(SystemExit):
        main(["scan", *args])
    assert problem in capsys.readouterr().err


def test_a_hosts_name_goes_by_what_it_says_first():
    h = Host("10.0.0.1", named={"dns": "a.lan", "windows": "PC", "upnp": "TV"})
    assert h.name == "TV" and Host("10.0.0.2").name == ""


def test_the_command_line_tries_ports(capsys, monkeypatch):
    from hearthglyph.__main__ import main
    from hearthglyph.bench import portscan
    monkeypatch.setattr(scanning, "Wire", lambda timeout: PretendWire())
    monkeypatch.setattr(portscan, "Dialler", lambda timeout: PretendDialler())
    from test_services import pretend

    from hearthglyph.bench import services
    monkeypatch.setattr(services, "identify", pretend)
    fast = ["--pace", "1000", "--timeout", "0.02", "--ports", "23,80,81,udp:53"]
    assert main(["scan", "192.168.1.0/24", "--format", "text", *fast]) == 0
    out = capsys.readouterr().out
    assert "   23/tcp  ssh            OpenSSH 9.6 (Ubuntu-3)" in out and "   53/udp  dns?" in out and "3 open, 1 closed, 0 no answer" in out
    assert main(["scan", "192.168.1.1-9", "--format", "json", *fast]) == 0
    got = json.loads(capsys.readouterr().out)
    assert got["ports"] == "23,80-81,udp:53" and [p["port"] for p in got["hosts"][0]["port_scan"]["open"]] == [23, 80, 53]
    assert main(["scan", "192.168.1.1", "--format", "csv", *fast]) == 0
    rows = capsys.readouterr().out.splitlines()
    assert rows[0] == "address,name,proto,port,usually,service,product,version,system,ms,weaknesses,maybe,used by attackers,update to,checks"
    assert rows[1].startswith("192.168.1.1,OMEN,tcp,23,telnet,ssh,OpenSSH,9.6,Ubuntu-3,")
    assert main(["scan", "10.2.0.77", "--format", "json", *fast]) == 0             # asked for by itself: tried anyway
    assert [h["address"] for h in json.loads(capsys.readouterr().out)["hosts"]] == ["10.2.0.77"]
    with pytest.raises(SystemExit):
        main(["scan", "10.0.0.1", "--ports", "udp:9999"])
    assert "no harmless question" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["scan", "10.0.0.1", "--ports", "80", "--services", "no-such-file.json"])
    assert "couldn't read no-such-file.json" in capsys.readouterr().err
