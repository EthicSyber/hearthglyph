"""The ports workbench: what's listening here (read three ways), and checking a host's ports."""
from __future__ import annotations

import json
import socket
import sys

import pytest

from hearthglyph.bench.ports import (MAX_PORTS, Listening, PortResult, check, findings, is_own_network, listening,
                                     parse_lsof, parse_netstat, parse_ports, parse_proc, service_name)
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App

PROC_TCP = """\
  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode
   0: 0100007F:1F40 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 5001 1 0 100 0 0 10 0
   1: 00000000:18EB 00000000:0000 0A 00000000:00000000 00:00000000 00000000   999        0 5002 1 0 100 0 0 10 0
   2: 0100007F:1F40 0100007F:C350 01 00000000:00000000 00:00000000 00000000  1000        0 5003 1 0 20 4 30 10 -1
"""
PROC_TCP6 = """\
  sl  local_address                         remote_address                        st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode
   0: 00000000000000000000000000000000:0016 00000000000000000000000000000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 6001 1 0 100 0 0 10 0
   1: 00000000000000000000000001000000:0050 00000000000000000000000000000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 6002 1 0 100 0 0 10 0
"""
PROC_UDP = """\
  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode ref pointer drops
  1: 00000000:14E9 00000000:0000 07 00000000:00000000 00:00000000 00000000   107        0 7001 2 0 0
  2: 0A00000F:A1B2 08080808:0035 01 00000000:00000000 00:00000000 00000000  1000        0 7002 2 0 0
"""

LSOF = """\
p512
crapportd
f4
tIPv4
PTCP
n*:49152
f5
tIPv6
PTCP
n*:49152
p900
cPython
f3
tIPv4
PTCP
n127.0.0.1:8000
f9
tIPv4
PTCP
n10.0.0.2:5000->10.0.0.3:6000
"""

NETSTAT = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1016
  TCP    [::]:445               [::]:0                 LISTENING       4
  TCP    10.0.0.2:51234         93.184.216.34:443      ESTABLISHED     5000
  UDP    0.0.0.0:5353           *:*                                    2468
"""


# ------------------------------------------------------------ listening
def test_reading_linux_tables():
    got = parse_proc({"tcp": PROC_TCP, "tcp6": PROC_TCP6, "udp": PROC_UDP}, {5001: (321, "python3")})
    assert [(p.proto, p.address, p.port, p.pid, p.process) for p in got] == [
        ("tcp", "127.0.0.1", 8000, 321, "python3"), ("tcp", "0.0.0.0", 6379, None, ""),
        ("tcp6", "::", 22, None, ""), ("tcp6", "::1", 80, None, ""), ("udp", "0.0.0.0", 5353, None, "")]
    assert [p.reach for p in got] == ["this computer only", "every network", "every network", "this computer only",
                                      "every network"]


def test_reading_lsof():
    got = parse_lsof(LSOF, "tcp")
    assert [(p.proto, p.address, p.port, p.pid, p.process) for p in got] == [
        ("tcp", "0.0.0.0", 49152, 512, "rapportd"), ("tcp6", "::", 49152, 512, "rapportd"),
        ("tcp", "127.0.0.1", 8000, 900, "Python")]


def test_reading_netstat():
    got = parse_netstat(NETSTAT, {1016: "svchost.exe"})
    assert [(p.proto, p.address, p.port, p.pid, p.process) for p in got] == [
        ("tcp", "0.0.0.0", 135, 1016, "svchost.exe"), ("tcp6", "::", 445, 4, ""), ("udp", "0.0.0.0", 5353, 2468, "")]


def test_services_and_findings():
    assert service_name(5432) == "postgres" and service_name(443) == "https"
    ports = [Listening("tcp", "0.0.0.0", 6379, 1, "redis-server"), Listening("tcp", "127.0.0.1", 5432),
             Listening("tcp", "192.168.1.5", 27017), Listening("udp", "0.0.0.0", 5353)]
    assert ports[2].reach == "one address"
    found = findings(ports)
    assert found[0][0] == "warn" and "port 6379 (redis-server) is open to every network" in found[0][1]
    assert found[-1] == ("info", "4 ports open, 2 of them to every network (a firewall may still block them)")
    assert len([f for f in found if f[0] == "warn"]) == 1


def test_this_computers_ports():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    try:
        port = srv.getsockname()[1]
        found = listening()
        if sys.platform.startswith("linux"):
            mine = [p for p in found if p.port == port]
            assert mine and mine[0].reach == "this computer only"
        else:
            assert isinstance(found, list)
    finally:
        srv.close()


# --------------------------------------------------------------- checking
def test_port_lists():
    assert parse_ports("22, 80,8000-8002") == [22, 80, 8000, 8001, 8002]
    assert parse_ports("22,common")[0] == 22 and 3306 in parse_ports("common")
    assert len(parse_ports("1-1024")) == MAX_PORTS
    for bad, problem in (("ssh", "isn't a port"), ("0", "1 to 65535"), ("90-80", "1 to 65535"),
                         ("1-2000", "at most 1024"), ("", "no ports")):
        with pytest.raises(HearthValueError, match=problem):
            parse_ports(bad)


def test_checking_ports():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    talker = socket.socket()
    talker.bind(("127.0.0.1", 0))
    talker.listen()
    import threading

    def greet():
        conn, _ = talker.accept()
        conn.sendall(b"220 hello there\r\nmore\r\n")
        conn.close()
    threading.Thread(target=greet, daemon=True).start()
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    free = closed.getsockname()[1]
    closed.close()
    seen = []
    try:
        res = check("127.0.0.1", [srv.getsockname()[1], talker.getsockname()[1], free], timeout=5,
                    progress=lambda n, total: seen.append((n, total)))   # Windows takes ~2s to refuse
    finally:
        srv.close()
        talker.close()
    assert [r.state for r in res] == ["open", "open", "closed"]
    assert res[1].banner == "220 hello there" and res[0].banner == ""
    assert seen[-1] == (3, 3)
    with pytest.raises(HearthValueError, match="no such host"):
        check("no-such-host.invalid", [80])
    with pytest.raises(HearthValueError, match="at most"):
        check("127.0.0.1", range(1, 2000))


def test_own_networks():
    assert is_own_network("127.0.0.1") and is_own_network("192.168.1.10") and is_own_network("10.0.0.1")
    assert not is_own_network("8.8.8.8") and not is_own_network("no-such-host.invalid")


# ---------------------------------------------------------------- screens
FAKE = [Listening("tcp", "0.0.0.0", 6379, 812, "redis-server"), Listening("tcp", "127.0.0.1", 5432, 640, "postgres")]


def test_the_ports_here_screen():
    from hearthglyph.bench.ports_ui import CheckScene, PortsScene
    sc = PortsScene(lister=lambda: FAKE, checker=lambda *a, **k: [])
    app = App(sc, headless=(110, 20))
    app.step()
    assert app.wait_until(lambda: sc.view is not None, 3)
    shot = app.step()
    assert "redis-server" in shot and "every network" in shot and "Redis trusts whoever connects" in shot
    app.feed("c")
    app.step()
    assert isinstance(app.scene, CheckScene)


def test_the_ports_here_screen_talks_to_a_port():
    from hearthglyph.bench.ports_ui import PortsScene
    from hearthglyph.bench.sockets_ui import SocketScene
    sc = PortsScene(lister=lambda: FAKE)
    app = App(sc, headless=(110, 20))
    app.step()
    assert app.wait_until(lambda: sc.view is not None, 3)
    app.feed("down", "enter")
    app.step()
    assert isinstance(app.scene, SocketScene) and (app.scene.host, app.scene.port) == ("127.0.0.1", 5432)
    app.scene.close()


def test_the_check_screen():
    from hearthglyph.bench.ports_ui import CheckScene
    asked = []

    def fake(host, ports, timeout, progress):
        asked.append((host, ports))
        progress(len(ports), len(ports))
        return [PortResult(22, "open", 3.0, "SSH-2.0-OpenSSH_9.6"), PortResult(80, "closed", 1.0)]
    sc = CheckScene(checker=fake)
    app = App(sc, headless=(100, 16))
    app.step()
    app.feed(*"127.0.0.1 22,80", "enter")
    app.step()
    assert app.wait_until(lambda: sc.results is not None, 3)
    shot = app.step()
    assert asked == [("127.0.0.1", [22, 80])] and "1 open, 1 closed" in shot and "SSH-2.0-OpenSSH_9.6" in shot
    assert "   80  closed" not in shot                                   # open ones only, at first
    app.feed("ctrl+t")
    assert "   80  closed" in app.step()
    app.feed("ctrl+u", *"8.8.8.8 22", "enter")                        # not ours: asks first
    app.step()
    assert app.scene is not sc and len(asked) == 1
    app.feed("escape")                                                 # no
    app.step()
    assert app.scene is sc and len(asked) == 1
    app.feed("ctrl+u", *"127.0.0.1 nonsense", "enter")
    assert "isn't a port" in app.step()


# ----------------------------------------------------------- command line
def test_the_command_line(capsys):
    from hearthglyph.__main__ import main
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    port = srv.getsockname()[1]
    try:
        assert main(["ports", "127.0.0.1", str(port), "--format", "text"]) == 0
        out = capsys.readouterr().out
        assert out.startswith("127.0.0.1: 1 open, 0 closed") and str(port) in out
        assert main(["ports", "127.0.0.1", f"{port}", "--format", "json"]) == 0
        assert json.loads(capsys.readouterr().out)[0]["state"] == "open"
        assert main(["ports", "--format", "json"]) == 0
        assert isinstance(json.loads(capsys.readouterr().out), list)
    finally:
        srv.close()
    with pytest.raises(SystemExit):
        main(["ports", "8.8.8.8", "22"])
    assert "--mine" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["ports", "127.0.0.1", "lots"])
