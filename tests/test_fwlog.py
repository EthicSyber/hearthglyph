"""The firewall's log: what each system writes, made up here, and the command and screen that show it."""
import datetime
import ipaddress
import json
import struct
import time

import pytest

from hearthglyph.bench.allowed import Here, decide, parse_connection
from hearthglyph.bench.firewall import FirewallError, parse_nft, parse_pf
from hearthglyph.bench.firewall_ui import FirewallScene, LogScene
from hearthglyph.bench.fwlog import LogEntry, _Names, _printed, _tail, follow_log, parse_log, read_log, read_this_log, seldom, suggest, together, which_rule
from hearthglyph.bench.pcap import build, write_pcap
from hearthglyph.bench.rulefile import parse_rules, translate
from hearthglyph.term import App

DAY = datetime.date(2026, 12, 30)
TAIL = "MAC=02:a0 SRC=192.0.2.7 DST=192.168.1.5 LEN=60 TOS=0x00 PREC=0x00 TTL=64 ID=1 DF PROTO=TCP SPT=40000 DPT=23 WINDOW=64240 RES=0x00 SYN URGP=0"
WINDOWS = """#Version: 1.5
#Software: Microsoft Windows Firewall
#Time Format: Local
#Fields: date time action protocol src-ip dst-ip src-port dst-port size tcpflags tcpsyn tcpack tcpwin icmptype icmpcode info path pid

2026-12-30 10:00:00 DROP TCP 192.0.2.7 192.168.1.5 40000 445 60 S 1 0 64240 - - - RECEIVE 4
2026-12-30 10:00:01 DROP UDP fe80::1 ff02::fb 5353 5353 60 - - - - - - - RECEIVE 900
2026-12-30 10:00:02 ALLOW TCP 192.168.1.5 192.0.2.8 50000 443 0 - 0 0 0 - - - SEND 900
2026-12-30 10:00:03 DROP ICMP 192.0.2.7 192.168.1.5 - - 60 - - - - 8 0 - RECEIVE 4
2026-12-30 10:00:04 INFO-EVENTS-LOST - - - - - - - - - - - - 12 - -
2026-12-30 10:00:05 DROP TCP not-an-address
"""


@pytest.mark.parametrize("line, when, verdict, rule", [
    ("2026-12-30T10:00:00+0100 kiln kernel: hearthglyph refuse [no telnet] IN=eth0 OUT= ", "2026-12-30 10:00:00", "refuse", "no telnet"),
    ("Dec 30 10:00:00 kiln kernel: [12345.678901] [UFW BLOCK] IN=eth0 OUT= ", "2026-12-30 10:00:00", "block", "UFW BLOCK"),
    ("Dec 31 10:00:00 kiln kernel: FINAL_REJECT: IN=eth0 OUT= ", "2026-12-31 10:00:00", "", "FINAL_REJECT"),
    ("Mar  1 10:00:00 kiln kernel: nft drop: IN=eth0 OUT= ", "2026-03-01 10:00:00", "block", "nft drop"),
    ("[  221.508301] hearthglyph allow [a [b] c] IN=eth0 OUT= ", "221.508301 s after starting", "allow", "a [b] c"),
    ("2026-12-30T10:00:00,508301+00:00 seen: IN=eth0 OUT= ", "2026-12-30 10:00:00", "", "seen")])
def test_linux(line, when, verdict, rule):
    x, = parse_log("something else\n" + line + TAIL + "\n", today=DAY)
    assert (x.when, x.verdict, x.rule) == (when, verdict, rule)
    assert (x.direction, x.proto, x.source, x.sport, x.destination, x.dport, x.interface) == ("in", "tcp", "192.0.2.7", 40000, "192.168.1.5", 23, "eth0")
    assert x.text == "coming in TCP from 192.0.2.7 to port 23 (telnet)" and suggest(x) == "allow in tcp 23 from 192.0.2.7"


def test_linux_other_ways():
    error = "IN=a OUT= MAC= SRC=10.0.0.1 DST=10.0.0.2 PROTO=ICMP TYPE=3 CODE=1 [SRC=10.0.0.2 DST=9.9.9.9 PROTO=TCP SPT=1 DPT=80 ]\n"
    text = "".join((error, "x: IN= OUT=eth0 SRC=2a0f:0:0::1 DST=2a0f::2 PROTO=ICMPv6 TYPE=128 CODE=0\n", "x: IN=a OUT=b SRC=10.0.0.1 DST=10.0.0.2 PROTO=UDP SPT=1 DPT=53\n",
                    "IN=a OUT= no addresses\n", "IN=a OUT= SRC=x DST=y PROTO=TCP\n"))
    a, b, c = parse_log(text)
    assert a.source == "10.0.0.1" and not a.dport and not a.ping and suggest(a) == ""
    assert b.ping and b.text == "going out a ping to 2a0f::2" and suggest(b, "block") == "block out ping to 2a0f::2"
    assert c.direction == "forward" and "passing through UDP from 10.0.0.1 to 10.0.0.2 port 53" in c.text and suggest(c) == ""


def test_windows():
    got = parse_log(WINDOWS)
    assert [(x.verdict, x.direction, x.proto, x.dport) for x in got] == [("block", "in", "tcp", 445), ("block", "in", "udp", 5353), ("allow", "out", "tcp", 443), ("block", "in", "icmp", 0)]
    assert got[0].when == "2026-12-30 10:00:00" and got[3].ping and suggest(got[3]) == "allow in ping from 192.0.2.7"
    assert suggest(got[2], "block") == "block out tcp 443 to 192.0.2.8" and suggest(got[1], near=True) == "allow in udp 5353 from local"
    assert parse_log(WINDOWS.encode("utf-16")) == got and parse_log(WINDOWS.split("\n\n")[0]) == []
    wall = parse_nft("table inet t {\n chain i {\n type filter hook input priority 0; policy accept;\n tcp dport 445 drop comment \"no sharing\"\n }\n}")
    assert which_rule(got[0], [wall]) == "no sharing" and which_rule(got[1], [wall]) == ""


def pflog(packet, action=1, way=1, anchor=b"hearthglyph", number=1, length=61):
    head = struct.pack("BBBB16s16sIIiiii", length, 2, action, 0, b"en0", anchor, 0, 0, -1, -1, 0, 0)
    head = head[:36] + struct.pack("!II", 7, number) + head[44:] + bytes([way, 0, 0, 0])
    return head + packet


def test_pf(tmp_path):
    tcp = build("192.0.2.7", "192.168.1.5", "tcp", 40000, 5000, flags="S", ethernet=False)
    ping = build("2a0f::1", "2a0f::2", "icmp", ethernet=False)
    ping = ping[:40] + b"\x80" + ping[41:]                              # IPv6 has a number of its own for a ping
    items = [(1.0, pflog(tcp)), (2.0, pflog(ping, 0, 2, b"", 0xFFFFFFFF)), (3.0, pflog(tcp, number=9)), (4.0, pflog(tcp, anchor=b"200.AirDrop")), (5.0, b"short"), (6.0, pflog(b"")),
             (7.0, pflog(tcp, action=9))]
    write_pcap(tmp_path / "pf.pcap", items, 117)
    got = parse_log((tmp_path / "pf.pcap").read_bytes(), ["one", "AirPlay"])
    assert [(x.verdict, x.direction, x.proto, x.dport, x.rule) for x in got] == [("block", "in", "tcp", 5000, "AirPlay"), ("allow", "out", "icmp", 0, "rule 7"), (
        "block", "in", "tcp", 5000, "rule 9 of hearthglyph"), ("block", "in", "tcp", 5000, "rule 1 of 200.AirDrop")]
    assert got[1].ping and got[0].interface == "en0" and got[0].source == "192.0.2.7"
    write_pcap(tmp_path / "other.pcap", [(1.0, tcp)], 101)
    with pytest.raises(FirewallError, match="nothing from pf"):
        read_log(tmp_path / "other.pcap")
    lines = ("2026-12-30 10:00:00.123456 rule 7.hearthglyph.1/0(match): block in on en0: 192.0.2.7.40000 > 192.168.1.5.5000: Flags [S], seq 1, win 65535, length 0\n"
             "2026-12-30 10:00:01.123456 rule 3/0(match): pass out on en0: 2a0f::1.5353 > ff02::fb.5353: UDP, length 40\n"
             "00:00:01 rule 3/0(match): block in on en0: 192.0.2.7 > 192.168.1.5: ICMP echo request, id 1, seq 1, length 64\n")
    a, b, c = parse_log(lines)
    assert (a.when, a.verdict, a.proto, a.dport, a.rule) == ("2026-12-30 10:00:00", "block", "tcp", 5000, "rule 7.hearthglyph.1") and (b.proto, b.destination, b.verdict) == ("udp", "ff02::fb", "allow")
    assert c.ping and c.source == "192.0.2.7"


def test_what_isnt_a_log(tmp_path):
    for data in ("", "hello\n", b"\xd4\xc3\xb2\xa1 broken", b"\x00\xff" * 50):
        with pytest.raises(FirewallError):
            parse_log(data)
    with pytest.raises(FirewallError, match="can't read"):
        read_log(tmp_path / "none")


def test_together():
    entries = [LogEntry(str(i), "block", "in", "tcp", "192.0.2.7", 40000 + i, "10.0.0.1", 23 if i % 3 else 80) for i in range(9)]
    got = together(entries)
    assert [(t.count, t.last.dport, t.first.when, t.last.when) for t in got] == [(6, 23, "1", "8"), (3, 80, "0", "6")]
    assert got[0].to_dict()["to_allow_it"] == "allow in tcp 23 from 192.0.2.7" and "sport" not in got[0].to_dict()


def test_part_way_through_a_connection(tmp_path):
    line = "2026-12-30T10:00:00+0100 kiln kernel: x: IN=eth0 OUT= " + TAIL
    late = [parse_log(line.replace(" SYN ", f" {flags} "))[0] for flags in ("ACK PSH", "ACK SYN", "RST")]
    assert all(x.part_way and suggest(x) == "" for x in late) and not parse_log(line)[0].part_way
    assert late[0].text == "coming in TCP from 192.0.2.7 to port 23 (telnet), part way through a connection"
    assert [x.part_way for x in parse_log(WINDOWS.replace("60 S 1 0", "60 AP 1 0"))] == [True, False, False, False]
    tcpdump = "2026-12-30 10:00:00.1 rule 7/0(match): block in on en0: 192.0.2.7.443 > 192.168.1.5.5000: Flags [{}], length 0\n"
    assert [parse_log(tcpdump.format(f))[0].part_way for f in ("S", "S.", ".", "P.", "F.")] == [False, True, True, True, True]
    write_pcap(tmp_path / "p", [(1.0, pflog(build("192.0.2.7", "192.168.1.5", "tcp", 443, 5000, ethernet=False)))], 117)
    assert read_log(tmp_path / "p")[0].part_way
    got = together([late[0]] * 5 + [parse_log(line)[0]])
    assert [(t.count, t.last.part_way) for t in got] == [(1, False), (5, True)]


def test_seldom():
    a, b = LogEntry(source="192.0.2.7"), LogEntry(source="192.0.2.8")
    times = iter([*range(100), 100, 200])
    got = list(seldom([a] * 100 + [b, a], clock=lambda: next(times)))
    assert [(x is a, n) for x, n in got] == [(True, 1), (True, 10), (True, 100), (False, 1), (True, 1)]


def test_names_are_read_again_when_rules_go_in(monkeypatch):
    now, rules = [100.0], [""]
    monkeypatch.setattr("hearthglyph.bench.fwlog._time.monotonic", lambda: now[0])
    names = _Names(lambda c: (0, rules[0], ""))
    assert names.now() == []
    rules[0] = 'pass in quick all\nblock drop in log quick all label "no rule names it"\n'
    assert names.now() == []
    now[0] += 3
    assert names.now() == ["pass in quick all", "no rule names it"]


# ------------------------------------------------------------------ this computer's
def test_reading_this_computers(tmp_path, monkeypatch):
    line = "2026-12-30T10:00:00+0100 kiln kernel: hearthglyph block [x] IN=eth0 OUT= " + TAIL
    monkeypatch.setattr("hearthglyph.bench.fwlog._LINUX", (str(tmp_path / "kern.log"),))
    assert len(read_this_log(lambda c: (0, line, ""), "linux")) == 1
    empty = (lambda c: (0, "-- No entries --", ""))
    with pytest.raises(FirewallError, match="nothing from the firewall") as e:
        read_this_log(empty, "linux")
    assert "default in block log" in e.value.hint
    (tmp_path / "kern.log").write_text(line, encoding="utf-8")
    assert len(read_this_log(empty, "linux")) == 1
    with pytest.raises(FirewallError, match="macOS keeps no log"):
        read_this_log(empty, "darwin")
    path = tmp_path / "pfirewall.log"
    asked = (lambda c: (0, f"False|x\nTrue|{path}\n", ""))
    with pytest.raises(FirewallError, match="hasn't written"):
        read_this_log(asked, "win32")
    with pytest.raises(FirewallError, match="isn't writing"):
        read_this_log(lambda c: (0, f"False|{path}\n", ""), "win32")
    with pytest.raises(FirewallError, match="isn't writing"):
        next(follow_log(run=lambda c: (0, f"False|{path}\n", ""), system="win32"))
    path.write_text(WINDOWS, encoding="utf-8")
    assert len(read_this_log(asked, "win32")) == 4


def test_following_a_file(tmp_path):
    path = tmp_path / "pfirewall.log"
    path.write_text(WINDOWS, encoding="utf-8")
    end = time.monotonic() + 10
    live = _tail(path, lambda: time.monotonic() > end)
    row = "2026-12-30 11:00:00 DROP TCP 192.0.2.9 192.168.1.5 40000 {} 60 S 1 0 64240 - - - RECEIVE 4\n"

    def add(text):
        with path.open("a", encoding="utf-8") as f:
            f.write(text)
    import threading
    threading.Timer(0.3, add, [row.format(81)[:40]]).start()           # half a line, and then the rest
    threading.Timer(0.8, add, [row.format(81)[40:] + row.format(82)]).start()
    assert [next(live).dport, next(live).dport] == [81, 82]
    live.close()


def test_following_a_program():
    import sys
    line = "x: IN=eth0 OUT= " + TAIL
    got = list(_printed([sys.executable, "-c", f"print({line!r}); print('other')"], lambda: False))
    assert [x.dport for x in got] == [23]
    with pytest.raises(FirewallError, match="couldn't be started"):
        next(_printed(["no-such-program-here"], lambda: False))


# --------------------------------------------------------------------- the rule file
def test_log_in_a_rule_file():
    f = parse_rules('default in refuse log\ndefault out allow\nallow in tcp 22 log as "sign in"\nblock in tcp 23 log\nblock in ping')
    assert f.logs == ("in",) and [r.log for r in f.rules] == [True, True, False]
    nft = translate(f, "linux", []).parts[0][1]
    assert 'tcp dport 22 limit rate 10/second burst 50 packets log prefix "hearthglyph allow [sign in] "\n\t\ttcp dport 22 accept' in nft
    assert "hearthglyph refuse [no rule names it] " in nft and nft.count("log prefix") == 3
    pf = translate(f, "mac", []).parts[0][1]
    assert "pass in log quick proto tcp" in pf and 'block return in log quick all label "no rule names it"' in pf and pf.count(" log ") == 3
    windows = translate(f, "windows")
    assert "-LogBlocked True -LogAllowed True" in windows.parts[0][1] and any("can't log for one rule" in n for n in windows.notes)
    walls = [f.firewall("linux"), parse_nft(nft.split("\n", 2)[2]), parse_pf(pf, "Status: Enabled")]
    for question in ("in tcp 22 from 1.1.1.1", "in tcp 23 from 1.1.1.1", "in tcp 24 from 1.1.1.1", "in ping from 1.1.1.1", "out tcp 23 to 1.1.1.1"):
        said = {decide(w, parse_connection(question), Here(())).verdict for w in walls}
        assert len(said) == 1 and "" not in said                       # writing it down changes nothing about what happens
    assert any(r.log for r in walls[1].rules) and any(r.log for r in walls[2].rules)
    long = parse_rules("default in block\ndefault out allow\nblock in tcp 23 log as \"" + "n" * 300 + '"')
    assert 100 < max(len(x) for x in translate(long, "linux", []).parts[0][1].split('"') if x.startswith("hearthglyph ")) <= 127       # as long as the kernel takes
    for wrong in ("default in block logs", "default in log", "block in tcp 23 log log"):
        with pytest.raises(FirewallError):
            parse_rules("default out allow\ndefault in block\n" + wrong)


def test_local_in_a_rule_file_is_this_computers_network(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    from hearthglyph.__main__ import main
    near = (SimpleNamespace(network=ipaddress.ip_network("192.168.1.0/24")),)
    monkeypatch.setattr("hearthglyph.bench.scan.local_networks", lambda: near)
    path = tmp_path / "home.rules"
    path.write_text("default in block\ndefault out allow\nallow in tcp 22 from local\n", encoding="utf-8")
    assert main(["firewall", str(path), "--allowed", "in tcp 22 from 192.168.1.50"]) == 0
    assert main(["firewall", str(path), "--allowed", "in tcp 22 from 192.168.2.50"]) == 1
    monkeypatch.setattr("hearthglyph.bench.firewall_ui.local_networks", lambda: near)
    sc = FirewallScene([parse_rules(path.read_text(encoding="utf-8")).firewall()])
    app = App(sc, headless=(100, 30))
    app.step()
    app.feed("t")
    app.step()
    for c in "in tcp 22 from 192.168.1.50":
        app.feed("space" if c == " " else c)
    assert app.wait_until(lambda: app.scene.verdict == "allow", 3)


# ------------------------------------------------------------- the command and the screen
def test_the_command(tmp_path, capsys, monkeypatch):
    from hearthglyph.__main__ import main
    path = tmp_path / "pfirewall.log"
    path.write_text(WINDOWS + WINDOWS.splitlines()[5].replace("40000", "40001") + "\n", encoding="utf-8")
    assert main(["firewall", str(path), "--blocked"]) == 0
    said = capsys.readouterr().out
    assert "What the firewall stopped: 4 times, 3 different, from 2026-12-30 10:00:00" in said and "It let through 1" in said
    assert "      2×  coming in TCP from 192.0.2.7 to port 445" in said and "  allow in tcp 445 from 192.0.2.7" in said
    assert main(["firewall", str(path), "--blocked", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["count"] == 2
    for wrong in (["--blocked", "--audit"], [str(path), "--blocked", "--follow"], [str(path), "--blocked", "--format", "csv"], [str(tmp_path / "no"), "--blocked"]):
        with pytest.raises(SystemExit):
            main(["firewall", *wrong])
    capsys.readouterr()
    monkeypatch.setattr("hearthglyph.bench.fwlog.follow_log", lambda: iter(parse_log(WINDOWS)))
    assert main(["firewall", "--blocked", "--follow"]) == 0
    said = capsys.readouterr().out
    assert said.count("\n") == 3 and "2026-12-30 10:00:00  coming in TCP" in said
    late = WINDOWS.replace("60 S 1 0", "60 A 1 0").split("10:00:01")[0]
    monkeypatch.setattr("hearthglyph.bench.fwlog.follow_log", lambda: iter(parse_log(late) * 12))
    assert main(["firewall", "--blocked", "--follow"]) == 0
    said = capsys.readouterr()
    assert said.out.count("\n") == 2 and "10 times so far" in said.out and said.err.count("Part way through: most often") == 1
    assert main(["firewall", "--blocked", "--follow", "--format", "json"]) == 0
    assert capsys.readouterr().out.count("\n") == 12


def test_the_screen():
    entries = parse_log(WINDOWS)
    more = [LogEntry("2026-12-30 11:00:00", "block", "in", "tcp", "192.0.2.9", 1, "192.168.1.5", 8080, "en0", "no web")] * 3
    stopped = []

    def follow(stop):
        yield from more
        while not stop():
            time.sleep(0.01)
        stopped.append(True)
    main = FirewallScene(reader=lambda: [parse_nft("")])
    app = App(main, headless=(110, 30))
    app.step()
    assert app.wait_until(lambda: main.view is not None, 3)
    sc = LogScene(read=lambda: entries, follow=follow)
    app.push(sc)
    assert app.wait_until(lambda: len(sc.entries) == 7, 5)
    shot = app.step()
    assert "What was blocked: 6 times, 4 different" in shot and "3×" in shot
    while sc.chosen.last.dport != 8080:
        app.feed("up" if sc.at else "down")
        app.step()
    shot = app.step()
    assert "The rule: no web" in shot and "To let it in, in a rule file:" in shot and "allow in tcp 8080 from 192.0.2.9" in shot
    app.feed("n", "ctrl+y")
    assert "allow in tcp 8080 from local" in app.step() and sc.line == "allow in tcp 8080 from local"
    app.feed("a")
    assert "7 times, 5 different" in app.step()
    app.feed("escape")
    app.step()
    assert app.scene is main and app.wait_until(lambda: stopped == [True], 3)


def test_the_screen_from_a_file_and_with_faults():
    app = App(LogScene([], source="x.log"), headless=(80, 20))
    assert "nothing was blocked" in app.step()

    def fails(*_):
        raise FirewallError("there's no log", hint="try sudo")
    sc = LogScene(read=fails, follow=fails)
    app = App(sc, headless=(80, 20))
    app.step()
    assert app.wait_until(lambda: sc.error and sc.live, 3)
    assert "there's no log (try sudo)" in app.step()
    for size in ((20, 5), (40, 8), (10, 3)):
        App(LogScene(parse_log(WINDOWS)), headless=size).step()
