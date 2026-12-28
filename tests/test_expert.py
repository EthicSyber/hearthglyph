"""What's worth a look in a capture: each check when it should speak, and when it should keep quiet."""
from __future__ import annotations

import base64
import json
import random
import struct

import pytest

from hearthglyph.bench import expert as expert_module
from hearthglyph.bench.dns import Message, Record, encode_message
from hearthglyph.bench.expert import LEVELS, Expert, Finding, Limits, regular
from hearthglyph.bench.pcap import Packet, Summarizer, build, read, summarize, write_pcap
from hearthglyph.term import App
from test_decoders import MAC, answer, dhcp_message, everything, frame, hello, record
from test_streams import C, S, T0, Talk

NAS = "192.168.1.9"


def tcp(t: float, a: str, b: str, sport: int, dport: int, flags: str, data: bytes = b"", seq: int = 1, ack: int = 0) -> Packet:
    f = build(a, b, "tcp", sport, dport, data, flags, seq=seq, ack=ack)
    return Packet(T0 + t, f, 1, len(f))


def udp(t: float, a: str, b: str, sport: int, dport: int, data: bytes) -> Packet:
    f = build(a, b, "udp", sport, dport, data)
    return Packet(T0 + t, f, 1, len(f))


def arp(t: float, mac: bytes, ip: str, asks: str, op: int = 1) -> Packet:
    def four(x: str) -> bytes:
        return bytes(map(int, x.split(".")))
    data = b"\xff" * 6 + mac + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x800, 6, 4, op) + mac + four(ip) + bytes(6) + four(asks)
    return Packet(T0 + t, data, 1, len(data))


def later(t: float) -> Packet:
    """Something of no interest, so that time has passed."""
    return udp(t, C, S, 7000, 7000, b"x")


def kinds(packets) -> dict[str, Finding]:
    return {f.kind: f for f in summarize(sorted(packets, key=lambda p: p.t)).findings}


def tries(ports, host=NAS, reply="RA", gap=0.01, start=0.0):
    out = []
    for i, port in enumerate(ports):
        t = start + i * gap
        out.append(tcp(t, C, host, 40000 + i, port, "S"))
        flags = reply(port) if callable(reply) else reply
        if flags:
            out.append(tcp(t + 0.001, host, C, port, 40000 + i, flags, ack=2))
    return out


# ------------------------------------------------------------- quiet when all's well
def test_ordinary_traffic_has_nothing_to_say():
    talk = Talk().open()
    for i in range(200):
        talk.send("a", b"ask" * 30).send("b", b"answer" * 200)
    assert summarize(talk.close().out).findings == []
    assert summarize(everything()).findings == []
    assert summarize([]).findings == []


# ------------------------------------------------------------- scans
def test_a_port_scan():
    f = kinds(tries(range(1, 101), reply=lambda p: "SA" if p in (22, 80) else "RA"))
    x = f["port-scan"]
    assert list(f) == ["port-scan"] and x.level == "problem" and x.count == 100 and (x.who, x.where) == (C, NAS) and x.t == T0
    assert x.title == f"{C} tried 100 ports on {NAS}" and "Open: 22, 80." in x.why
    silent = kinds([*tries(range(1, 101), reply=""), *Talk().open().out, later(9)])
    assert "None answered." in silent["port-scan"].why and "no-answer" not in silent
    assert "port-scan" in kinds([*tries(range(1, 101), reply=""), later(9)])               # and nothing else heard at all


def test_every_port_is_counted():
    e = Expert()
    s = Summarizer(keep=10)
    s._expert = s.cap._expert = e
    for p in tries(range(1, 20001), reply=lambda p: "SA" if p == 22 else "RA", gap=0.0001):
        s.add(p)
    assert s.findings()[0].title == f"{C} tried 20,000 ports on {NAS}" and "Open: 22." in s.findings()[0].why


def test_a_sweep():
    out = []
    for i in range(1, 31):
        out += tries([445], f"192.168.1.{i}", "SA" if i == 9 else "", start=i * 0.1)
    f = kinds([*out, later(20)])
    assert list(f) == ["sweep"] and f["sweep"].title == f"{C} tried port 445 on 30 computers" and "(1 had)" in f["sweep"].why


def test_what_isnt_a_scan():
    busy = []
    for i in range(40):                              # forty sites opened at once, and all of them answer
        busy += tries([443], f"93.184.1.{i}", "SA", start=i * 0.01)
    assert not kinds(busy)
    assert not kinds(tries([443] * 40, reply="SA"))
    slow = kinds([*tries(range(1, 21), gap=60)])     # over twenty minutes
    assert set(slow) == {"refused"} and slow["refused"].count == 20 and "20 places" in slow["refused"].title
    # only the first packets were kept, by a filter: nobody can say what was answered
    assert not kinds([*(p for i in range(40) for p in tries([443], f"93.184.1.{i}", "", start=i * 0.01)), later(60)])
    # only what this side sent: it carried on, so it was answered
    ours = [p for i in range(20) for p in (tcp(i, C, S, 50000 + i, 443, "S"), tcp(i + 0.1, C, S, 50000 + i, 443, "A", seq=2))]
    assert "no-answer" not in kinds([*ours, later(60)])


def test_a_live_capture_doesnt_judge_too_soon():
    asking = [tcp(i * 0.001, C, f"93.184.1.{i}", 50000 + i, 443, "S") for i in range(30)]
    assert not kinds([*Talk().open().out, *asking])


@pytest.mark.parametrize("flags, says", [("", "no flags"), ("F", "only FIN"), ("FPU", "FIN, PSH and URG"), ("SF", "SYN and FIN")])
def test_flags_no_program_sends(flags, says):
    x = kinds([tcp(0, C, NAS, 5000, p, flags) for p in range(3)])["odd-flags"]
    assert says in x.title and x.count == 3 and x.level == "problem"


def test_asking_for_every_address():
    asks = [arp(i * 0.1, MAC, C, f"192.168.1.{i}") for i in range(1, 60) if i != 20]
    x = kinds(asks)["arp-sweep"]
    assert x.count == 58 and x.who == C
    assert not kinds([arp(i * 30, MAC, C, f"192.168.1.{i}") for i in range(1, 60)])        # over half an hour


# ------------------------------------------------------------- connections
def test_refused_and_never_answered():
    f = kinds([*tries([8080]), tcp(1, C, NAS, 6000, 22, "S", seq=9), tcp(2, C, NAS, 6000, 22, "S", seq=9), later(30)])
    assert f["refused"].title == f"{NAS}:8080 refused {C}" and f["refused"].level == "note"
    assert f["no-answer"].title == f"{NAS}:22 never answered {C}" and f["no-answer"].count == 2
    six = kinds([tcp(1, "fe80::1", "fe80::2", 6000, 22, "S"), tcp(1.1, "fe80::2", "fe80::1", 22, 6000, "RA")])
    assert six["refused"].where == "[fe80::2]:22"


def test_slow_to_connect():
    x = kinds([tcp(0, C, S, 5000, 80, "S", seq=9), tcp(1, C, S, 5000, 80, "S", seq=9), tcp(1.2, S, C, 80, 5000, "SA")])["slow-connect"]
    assert x.title == f"{S}:80 took 1.2 seconds to answer {C}"


def _data(order, isn=1000, size=100, gap=0.01):
    out = Talk(isn=(isn, 5000)).open().out
    return out + [tcp(1 + i * gap, C, S, 50000, 80, "PA", bytes([n % 256]) * size, seq=isn + 1 + n * size & 0xFFFFFFFF) for i, n in enumerate(order)]


@pytest.mark.parametrize("isn", [1000, 2 ** 32 - 1500])
def test_sent_again(isn):
    x = kinds(_data([*range(20), *range(5, 15), *range(20, 40)], isn))["resent"]
    assert x.title == f"10 of 50 packets from {C} to {S} were sent again" and x.count == 10
    lost = kinds(_data([n for n in range(60) if n % 6] + [n for n in range(60) if not n % 6 and n], isn, gap=0.05))
    assert lost["resent"].count == 9                 # the holes are filled much later
    assert not kinds(_data(range(60), isn))
    assert not kinds(_data([*range(500), 3, 4, 5, 499, 400, *range(500, 1000)], isn))      # a few in a lot


def test_overtaken_isnt_sent_again():
    order = [n + (1 if n % 2 == 0 else -1) for n in range(100)]                       # every pair swapped on the way
    assert not kinds(_data(order, gap=0.001))


def test_captured_twice():
    out = []
    for p in _data(range(60)):
        out += [p, Packet(p.t + 0.00001, p.data, 1, p.length)]
    f = kinds(out)
    assert list(f) == ["twice"] and f["twice"].count == 60


def test_keep_alives_arent_sent_again():
    talk = Talk().open().send("a", b"hello")
    for _ in range(30):
        talk.send("a", b"\0", seq=talk.seq["a"] - 1).send("b", flags="A")
    assert "resent" not in kinds(talk.out)


def test_no_room_for_more():
    talk = Talk().open().send("b", b"x" * 1000)
    for _ in range(3):
        p = talk.send("a", flags="A").out[-1]
        talk.out[-1] = Packet(p.t, p.data[:48] + b"\0\0" + p.data[50:], 1, p.length)
    x = kinds(talk.out)["full"]
    assert x.title == f"{C} told {S} to wait 3 times" and x.t > T0


# ------------------------------------------------------------- lookups
def ask(t, name, ident, reply=None, rcode=0, address="", server=S):
    out = [udp(t, C, server, 999, 53, encode_message(Message(id=ident, questions=[(name, "A")])))]
    if reply is not None:
        answers = [Record(name, "A", 60, address)] if address else []
        out.append(udp(t + reply, server, C, 53, 999, encode_message(Message(id=ident, qr=True, rcode=rcode, questions=[(name, "A")], answers=answers))))
    return out


def test_lookups_in_trouble():
    fine = [p for i in range(30) for p in ask(i, f"a{i}.test.", i, 0.02, address="10.1.1.1")]
    assert not kinds(fine)
    lost = [p for i in range(5) for p in ask(40 + i, f"b{i}.test.", 100 + i)]
    slow = [p for i in range(4) for p in ask(50 + i, f"c{i}.test.", 200 + i, 0.8)]
    failed = [p for i in range(6) for p in ask(60 + i, f"d{i}.test.", 300 + i, 0.02, rcode=2)]
    f = kinds([*fine, *lost, *slow, *failed, later(90)])
    assert set(f) == {"lookups-lost", "lookups-slow", "lookups-failed"}
    assert f["lookups-lost"].title == f"{S} didn't answer 5 of 45 lookups"
    assert "800 ms" in f["lookups-slow"].why and f["lookups-failed"].count == 6


def test_names_that_dont_exist():
    x = kinds([p for i in range(25) for p in ask(i, f"xq{i}z.test.", i, 0.02, rcode=3)])["missing-names"]
    assert x.count == 25 and x.who == C and "xq0z.test" in x.why
    assert not kinds([p for i in range(60) for p in ask(i, "same.test.", i, 0.02, rcode=3)])


def test_data_in_names():
    r = random.Random(3)
    def smuggled(i):
        return "".join(r.choice("abcdef0123456789") for _ in range(45)) + ".t.example.co.uk."
    x = kinds([p for i in range(60) for p in ask(i, smuggled(i), i, 0.02, address="10.1.1.1")])["long-names"]
    assert x.where == "example.co.uk" and x.count == 60
    assert not kinds([p for i in range(60) for p in ask(i, f"img{i}.cdn.example.com.", i, 0.02, address="10.1.1.1")])


def test_addresses_get_the_names_they_were_looked_up_by():
    x = kinds([*ask(0, "nas.home.test.", 1, 0.01, address=NAS), *tries([8080], start=1)])["refused"]
    assert x.title == f"{NAS}:8080 (nas.home.test) refused {C}"


# ------------------------------------------------------------- on the clock
def test_regular():
    r = random.Random(5)
    beat, spread = regular([i * 60 + r.uniform(-3, 3) for i in range(20)])
    assert 55 < beat < 65 and spread <= 9
    assert regular([i * 60.0 for i in range(20) if i not in (4, 11)])[0] == 60             # a couple missed
    assert regular([i * 60.0 for i in range(5)]) is None                                  # too few to say
    assert regular([i * 1.0 for i in range(50)]) is None                                  # too fast to be calling home
    assert regular(sorted(r.uniform(0, 3600) for _ in range(60))) is None
    assert regular([i * 1.0 for i in range(50)], Limits(beat_least=0.5))[0] == 1
    assert regular([]) is None


def test_calling_home():
    out = []
    for i in range(12):
        out += [tcp(i * 60 + j * 0.02, C, S, 50000 + i, 8443, "PA", b"x", seq=j + 1) for j in range(4)]    # a burst is one contact
    x = kinds(out)["on-the-clock"]
    assert x.count == 12 and "every 60 seconds" in x.title and x.level == "note" and x.where == f"{S}:8443"
    clock = [udp(i * 64, C, S, 123, 123, b"x" * 48) for i in range(20)]
    assert not kinds(clock)                          # telling the time is meant to keep time
    assert not kinds([udp(i * 30, C, "239.1.2.3", 5000, 5000, b"x") for i in range(20)])


# ------------------------------------------------------------- security
@pytest.mark.parametrize("port, data, how", [
    (21, b"PASS hunter2\r\n", "FTP"), (110, b"PASS hunter2\r\n", "POP3 mail"), (143, b"a1 LOGIN anna hunter2\r\n", "IMAP mail"),
    (587, b"AUTH PLAIN " + base64.b64encode(b"\0anna\0hunter2"), "SMTP mail"), (23, b"hunter2", "Telnet"),
    (80, b"GET / HTTP/1.1\r\nAuthorization: Basic " + base64.b64encode(b"anna:hunter2") + b"\r\n\r\n", "HTTP"),
    (8080, b"POST /in HTTP/1.1\r\nContent-Type: application/x-www-form-urlencoded\r\n\r\nuser=anna&password=hunter2", "a web form")])
def test_passwords_in_the_open(port, data, how):
    cap = summarize(Talk(dport=port).open().send("a", data).out)
    x = cap.findings[0]
    assert x.kind == "open-password" and x.level == "problem" and f"over {how}," in x.why
    shown = json.dumps([f.to_dict() for f in cap.findings]) + str(cap.findings)
    assert "hunter2" not in shown and base64.b64encode(b"anna:hunter2").decode() not in shown


def test_no_password_no_finding():
    for port, data in [(80, b"GET /password=1 HTTP/1.1\r\n\r\n"), (21, b"USER anna\r\n"), (443, b"PASS x"),
                       (80, b"POST / HTTP/1.1\r\nContent-Type: application/x-www-form-urlencoded\r\n\r\npassword=&a=1")]:
        assert not kinds(Talk(dport=port).open().send("a", data).out)
    assert not kinds([tcp(0, "127.0.0.1", "127.0.0.1", 5000, 21, "PA", b"PASS x\r\n")])     # it never leaves the computer


def test_two_devices_with_one_address():
    router = "192.168.1.1"
    x = kinds([arp(0, MAC, router, C, 2), arp(5, b"\x02\0\0\0\0\x07", router, C, 2), arp(6, MAC, router, C, 2)])["two-owners"]
    assert x.level == "problem" and x.where == router and x.t == T0 + 5 and "02:00:00:00:00:07" in x.why
    assert not kinds([arp(i, MAC, router, C, 2) for i in range(5)] + [arp(9, b"\x02\0\0\0\0\x07", "0.0.0.0", router)])


def test_two_dhcp_servers():
    def offer(server):
        return frame(MAC, server, "255.255.255.255", "udp", 67, 68, dhcp_message(2, {54: bytes(map(int, server.split(".")))}, "192.168.1.50", reply=True))
    assert "two-dhcp" in kinds([offer("192.168.1.1"), offer("192.168.1.77")])
    assert not kinds([offer("192.168.1.1")] * 3)


def test_old_encryption():
    x = kinds(Talk(dport=443).open().send("a", record(hello("old.test"))).send("b", record(answer(0x002F, 0x303).replace(b"\x03\x03", b"\x03\x01", 1))).out)["weak-tls"]
    assert x.title == f"{S}:443 (old.test) chose TLS 1.0"
    assert not kinds(Talk(dport=443).open().send("a", record(hello("new.test"))).send("b", record(answer())).out)


# ------------------------------------------------------------- all together
def test_the_most_serious_come_first_and_print():
    cap = summarize([*tries([8080], "10.0.0.7"), *tries(range(1, 40), start=1), tcp(3, C, S, 6000, 22, "S"), later(30)])
    assert [f.level for f in cap.findings] == ["problem", "warning", "note"] == list(LEVELS)
    text = cap.text()
    assert "Worth a look (3)" in text and "problem  " in text and "tried 39 ports" in text
    assert [f["kind"] for f in json.loads(json.dumps(cap.to_dict()))["findings"]] == ["port-scan", "no-answer", "refused"]
    assert "Worth a look" not in summarize(everything()).text()


def test_packets_missed_are_said():
    cap = summarize(everything())
    cap.dropped = 1200
    assert cap.findings[0].title == "The capture missed 1,200 packets"


def test_your_own_limits():
    e = Expert(Limits(scan=3))
    s = Summarizer()
    s._expert = s.cap._expert = e
    for p in tries([1, 2, 3]):
        s.add(p)
    assert s.findings()[0].kind == "port-scan"


def test_nothing_in_it_steers_the_terminal():
    nasty = "\x1b[31mred.test."
    out = [*ask(0, nasty, 1, 0.01, address=NAS), *tries([8080], start=1)]
    out += [p for i in range(25) for p in ask(2 + i, f"\x1b]0;{i}\x07.test.", 10 + i, 0.02, rcode=3)]
    cap = summarize(out)
    assert len(cap.findings) == 2 and "\x1b" not in cap.text() + "".join(f.title + f.why for f in cap.findings)


def test_it_keeps_to_its_memory(monkeypatch):
    for name in ("_TALKS", "_SOURCES", "_PER_SOURCE", "_PAIRS", "_TRIES"):
        monkeypatch.setattr(expert_module, name, 50)
    r = random.Random(1)
    e, s = Expert(), Summarizer(keep=10)
    s._expert = s.cap._expert = e
    for i in range(3000):
        a, b = f"10.0.{r.randrange(8)}.{r.randrange(250)}", f"10.1.0.{r.randrange(250)}"
        s.add(tcp(i, a, b, r.randrange(1, 60000), r.randrange(1, 60000), "S"))
        s.add(udp(i, a, b, r.randrange(1, 60000), 53, encode_message(Message(id=i, questions=[(f"n{i}.t{i}.test.", "A")]))))
        s.add(arp(i, r.randbytes(6), a, b))
    s.findings()
    for x in (e._talks, e._tries, e._beats, e._asks, e._servers, e._missing, e._long, e._claims, e._arps):
        assert len(x) <= 50
    assert e._trying == sum(map(len, e._tries.values())) <= 50


def test_damaged_packets_are_never_a_crash():
    r = random.Random(12)
    whole = [*everything(), *tries(range(20)), *_data([0, 2, 1, 1, 5]), *ask(1, "a.test.", 1, 0.1), arp(1, MAC, C, S), arp(2, MAC, S, C, 2)]
    for _ in range(150):
        ps = []
        for p in whole:
            data = bytearray(p.data)
            for _ in range(3):
                data[r.randrange(12, len(data))] = r.randrange(256)
            ps.append(Packet(p.t + r.uniform(-9, 9), bytes(data[:r.randrange(14, len(data) + 1)] if r.random() < 0.3 else data), 1, len(data)))
        cap = summarize(ps)
        json.dumps(cap.to_dict())
        cap.text()


# ------------------------------------------------------------- on the screen
@pytest.fixture
def path(tmp_path):
    ps = [*tries(range(1, 101), reply=lambda p: "SA" if p == 22 else "RA"), *tries([8080], "10.0.0.7", start=2)]
    write_pcap(tmp_path / "scan.pcap", [(p.t, p.data) for p in ps])
    return tmp_path / "scan.pcap"


def test_the_findings_tab(path):
    from hearthglyph.bench.pcap_ui import TABS, FindingScene, PcapScene
    sc = PcapScene(str(path))
    app = App(sc, headless=(110, 24))
    app.step()
    assert app.wait_until(lambda: sc.cap is not None, 5)
    assert "2 worth a look, 1 serious: see Findings" in app.step()
    app.feed("shift+tab")
    shot = app.step()
    assert TABS[sc.tab] == "Findings" and "Findings · 2" in shot and "tried 100 ports" in shot
    app.feed("enter")
    app.step()
    shot = app.step()
    assert isinstance(app.scene, FindingScene) and "port scan" in shot and "Open: 22." in shot and "problem" in shot
    narrow = App(FindingScene(sc.cap.findings[0]), headless=(44, 30)).step()
    assert "running." in narrow and "…" not in narrow              # wrapped, not cut off


def test_the_live_screen_says_so():
    from hearthglyph.bench.capture import Capturer
    from hearthglyph.bench.pcap_ui import LiveScene
    c = Capturer("lo")
    for p in tries(range(1, 101)):
        c.summary.add(p)
    c.summary.cap.dropped = 7
    sc = LiveScene(c)
    c.start = lambda *a, **k: c                      # nothing is really captured
    app = App(sc, headless=(110, 24))
    app.step()
    shot = app.step()
    assert "missed 7" in shot and "tried 100 ports" in shot and "1 more worth a look" in shot


def test_the_command_line(path, capsys):
    from hearthglyph.__main__ import main
    assert main(["pcap", str(path), "--format", "text"]) == 0
    assert "Worth a look (2)" in capsys.readouterr().out
    assert read(path).findings[0].kind == "port-scan"
