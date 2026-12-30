"""The live filter, with a pretend kernel that hands over packets, and programs made up here."""
import ipaddress
import json
import os
import queue
import struct
import time

import pytest

from hearthglyph.bench.dns import Message, Record, encode_message
from hearthglyph.bench.firewall import FirewallError, parse_nft
from hearthglyph.bench.livefilter import _CLEAR, _NFT, NO_RULES, LiveFilter, Program, _Queue, _socket, add_rule, find_program
from hearthglyph.bench.livefilter_ui import LiveScene, run_live
from hearthglyph.bench.pcap import build
from hearthglyph.bench.rulefile import parse_rules
from hearthglyph.term import App

KILN, FORGE = Program("/usr/bin/kiln", 40, "kiln --fire", "ada"), Program("/opt/my forge/forge", 41)
RULES = 'default in block\ndefault out allow\nallow out tcp 443 for "/usr/bin/kiln"\nrefuse out tcp 25 as "no mail"\nblock in tcp 22 from 192.0.2.0/24\n'


class Kernel:
    """Holds what a test sends, and remembers what became of it."""

    def __init__(self):
        self.new, self.went, self.open_ = queue.SimpleQueue(), {}, False
        self.n = 0

    def open(self):
        self.open_ = True

    def close(self):
        self.open_ = False

    def read(self, wait):
        try:
            return [self.new.get(timeout=0.01)]
        except queue.Empty:
            return []

    def let_go(self, number, how):
        assert number not in self.went                                 # each packet once
        self.went[number] = how

    def send(self, way="out", far="192.0.2.8", port=443, proto="tcp", sport=40000, data=None, payload=b""):
        a, b = ("192.168.1.5", far) if way == "out" else (far, "192.168.1.5")
        if ":" in far:
            a, b = ("fd00::5", far) if way == "out" else (far, "fd00::5")
        self.n += 1
        self.new.put((self.n, way, data if data is not None else build(a, b, proto, sport, port, payload, ethernet=False), "eth0"))
        return self.n


def until(what):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        got = what()
        if got:
            return got
        time.sleep(0.005)
    raise AssertionError("it didn't happen")


class Rig:
    def __init__(self, rules=RULES, code=0, **more):
        self.kernel, self.ran = Kernel(), []
        self.who = {443: KILN, 80: KILN, 22: FORGE, 25: FORGE, 53: FORGE, 9: Program(), 1: None}
        self.asked = []

        def run(command, text=""):
            self.ran.append(text)
            return code, "", "Error: no queue here" if code else ""

        def find(proto, own, far, first=()):
            self.asked.append((proto, own, far))
            return KILN if proto == "raw" else None if proto == "icmp" else self.who.get(own[1] if far is None else far[1], KILN)
        self.live = LiveFilter(parse_rules(rules) if rules else None, run=run, held=self.kernel, find=find, networks=lambda: [ipaddress.ip_network("192.168.1.0/24")], **more)

    def __enter__(self):
        self.live.start()
        return self

    def __exit__(self, *_):
        self.live.stop()

    def went(self, number):
        return until(lambda: self.kernel.went.get(number))

    def question(self):
        return until(lambda: self.live.waiting)[0]


def test_rules_settle_what_they_name():
    with Rig() as r:
        assert r.kernel.open_ and r.ran == [_NFT]
        assert r.went(r.kernel.send()) == "allow" and r.went(r.kernel.send(port=25)) == "refuse"
        assert r.went(r.kernel.send("in", port=22)) == "block"
        assert not r.live.waiting
        assert r.went(r.kernel.send("in", port=1)) == "allow"          # nobody's listening: the kernel turns it away
        assert r.went(r.kernel.send(sport=40001)) == "allow"           # the same again, from another port
        done = r.live.decisions
        assert [(d.verdict, d.program, d.again) for d in done] == [("allow", KILN, 1), ("refuse", FORGE, 0), ("block", FORGE, 0)]
        assert done[1].why == "no mail" and done[2].text == "192.0.2.8 wants to reach /opt/my forge/forge, tcp port 22 (ssh)"
        assert done[0].to_dict()["program"]["path"] == "/usr/bin/kiln" and json.dumps(done[0].to_dict())
    assert r.ran == [_NFT, _CLEAR] and not r.kernel.open_ and not r.live.running and r.live.error == ""


def test_an_answer_for_now():
    with Rig() as r:
        n = r.kernel.send(port=80)
        q = r.question()
        assert q.text == "/usr/bin/kiln wants to reach 192.0.2.8, tcp port 80 (http)" and n not in r.kernel.went and q.count == 1 and not q.near
        again = r.kernel.send(port=80)
        until(lambda: q.count == 2)
        assert r.live.answer(q, "refuse") is True and r.went(n) == r.went(again) == "refuse"
        assert r.live.answer(q, "allow") is False                      # too late
        assert r.went(r.kernel.send(port=80)) == "refuse" and r.live.decisions[-1].why == "you said so"
        r.kernel.send(far="192.0.2.9", port=80)                        # another address is another question
        assert r.question().far == "192.0.2.9"
        with pytest.raises(FirewallError, match="allow, block or refuse"):
            r.live.answer(r.question(), "maybe")


def test_an_answer_from_now_on_settles_the_rest():
    with Rig() as r:
        some = [r.kernel.send(far=f"192.0.2.{i}", port=80) for i in range(5)]
        until(lambda: len(r.live.waiting) == 5)
        q = r.live.waiting[0]
        lines = q.lines("allow")
        assert lines == ['allow out tcp 80 to 192.0.2.0 for "/usr/bin/kiln"', 'allow out tcp 80 for "/usr/bin/kiln"', 'allow out for "/usr/bin/kiln"']
        with pytest.raises(FirewallError):
            r.live.answer(q, "allow", "allow out nonsense")
        assert len(r.live.waiting) == 5
        r.live.answer(q, "allow", lines[1])
        assert [r.went(n) for n in some] == ["allow"] * 5 and r.live.added == [lines[1]]
        assert r.went(r.kernel.send(far="192.0.2.77", port=80)) == "allow" and r.live.decisions[-1].why == lines[1]


def test_nobody_answers():
    with Rig() as r:
        a, b = r.kernel.send(port=80), r.kernel.send("in", port=80)
        until(lambda: len(r.live.waiting) == 2)
        for q in r.live.waiting:
            q.until = 0
        assert r.went(a) == "allow" and r.went(b) == "block"           # the file's defaults
        assert {d.why for d in r.live.decisions} == {"nobody answered"}
        n = r.kernel.send(far="192.0.2.50", port=80)
        r.question()
    assert r.went(n) == "allow" and r.live.decisions[-1].why == "it was stopped"


def test_nobody_is_asked():
    with Rig(asks=False) as r:
        assert r.went(r.kernel.send(port=80)) == "allow" and r.went(r.kernel.send("in", port=80)) == "block" and r.went(r.kernel.send(port=25)) == "refuse"
        assert r.went(r.kernel.send(port=9)) == "allow" and "can't be told" in r.live.decisions[-1].why
        it = iter(r.live)
        assert [next(it).verdict for _ in range(4)] == ["allow", "block", "refuse", "allow"]
        r.kernel.send(port=25, far="192.0.2.99")
        assert next(it).connection.destination == "192.0.2.99"
        r.live.stop()
        assert list(it) == []


def test_a_program_that_cant_be_told_is_asked_about():
    with Rig('default in block\ndefault out block\nblock out for "/usr/bin/kiln"') as r:
        r.kernel.send(port=9)
        q = r.question()
        assert q.text.startswith("a program that can't be told") and q.lines("allow") == ["allow out tcp 9 to 192.0.2.8", "allow out tcp 9"]


def test_pings_names_and_odd_packets():
    with Rig(None) as r:
        r.kernel.send("in", "192.168.1.9", 0, "icmp")
        q = r.question()
        assert q.text == "192.168.1.9 wants to reach this computer, a ping" and q.near
        assert q.lines("block") == ["block in ping from 192.168.1.9", "block in ping from local", "block in ping"]
        r.live.answer(q, "allow")
        r.kernel.send("out", "192.168.1.9", 0, "icmp")
        assert r.question().program is KILN and r.asked[-1] == ("raw", ("192.168.1.5", 1), ("192.168.1.9", 0))
        r.live.answer(r.question(), "allow")
        m = Message(7, questions=[("hearth.example", "A")], answers=[Record("cdn.example", "A", 60, "192.0.2.8"), Record("cdn.example", "AAAA", 60, "2001:db8::8")])
        assert r.went(r.kernel.send("in", "192.168.1.1", 40000, "udp", 53, payload=encode_message(m))) == "allow"
        assert r.went(r.kernel.send("in", "192.168.1.1", 40000, "udp", 53, payload=b"nothing")) == "allow"
        r.kernel.send(far="2001:db8::8", port=80)
        assert r.question().text == "/usr/bin/kiln wants to reach hearth.example (2001:db8::8), tcp port 80 (http)"
        for odd in (b"", b"\x45", os.urandom(40), build("192.168.1.5", "192.0.2.8", "tcp", 1, 2, ethernet=False)[:22]):
            assert r.went(r.kernel.send(data=odd)) == "block"          # the default without a file
        assert r.live.running


def test_too_many(monkeypatch):
    monkeypatch.setattr("hearthglyph.bench.livefilter._MOST_WAITING", 3)
    with Rig() as r:
        sent = [r.kernel.send(far=f"192.0.2.{i}", port=80) for i in range(1, 6)]
        assert r.went(sent[-1]) == r.went(sent[-2]) == "allow" and len(r.live.waiting) == 3 and r.live.decisions[-1].why == "too many were waiting"


def test_starting_and_stopping(monkeypatch):
    r = Rig(code=1)
    with pytest.raises(FirewallError, match="nothing was changed: Error: no queue here"):
        r.live.start()
    assert not r.kernel.open_ and not r.live.running
    for seconds in (1, 1000):
        with pytest.raises(FirewallError, match="two minutes"):
            LiveFilter(seconds=seconds, networks=list)
    monkeypatch.setattr("hearthglyph.bench.livefilter.sys.platform", "darwin")
    with pytest.raises(FirewallError, match="only for Linux"):
        LiveFilter(networks=list).start()
    r = Rig()

    def broken(wait):
        raise RuntimeError("gone")
    r.kernel.read = broken
    r.live.start()
    until(lambda: not r.live.running)
    assert "gone" in r.live.error and r.ran == [_NFT, _CLEAR] and not r.kernel.open_


def test_its_table():
    wall = parse_nft(_NFT)
    queued = [x for x in wall.rules if x.action == "queue"]
    assert len(queued) == 7 and _NFT.count(" bypass") == 7             # so that nothing gets stuck without it
    assert _NFT.startswith(_CLEAR) and "policy drop" not in _NFT


def test_what_it_says_to_the_kernel():
    q, sent = _Queue(5), []

    class Pretend:
        def send(self, data):
            sent.append(data)

        def close(self):
            pass
    q.socket = Pretend()
    q.let_go(9, "allow")
    q.let_go(9, "refuse")
    q.close()
    q.let_go(9, "allow")
    assert len(sent) == 2 and struct.unpack("=IHH", sent[0][:8]) == (32, 0x0301, 1) and sent[0][16:] == bytes.fromhex("00000005") + struct.pack("=HH", 12, 2) + bytes.fromhex("0000000100000009")
    assert struct.unpack("!II", sent[1][24:32]) == (4, 9) and len(sent[1]) == 40


# ------------------------------------------------------------------ which program it is
HEAD = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"


def row(own, port, far="0.0.0.0", fport=0, inode=1, uid=1000):
    def one(a):
        raw = ipaddress.ip_address(a).packed
        return b"".join(raw[i:i + 4][::-1] for i in range(0, len(raw), 4)).hex().upper()
    return f"   0: {one(own)}:{port:04X} {one(far)}:{fport:04X} 02 00000000:00000000 00:00000000 00000000  {uid}        0 {inode} 1\n"


def test_which_socket():
    text = HEAD + row("192.168.1.5", 4000, "192.0.2.8", 443, 11) + row("192.168.1.5", 4000, "192.0.2.9", 443, 12) + row("0.0.0.0", 4000, inode=13) + row("127.0.0.1", 4000, inode=14)
    six = HEAD + row("::ffff:192.168.1.5", 4001, "::ffff:192.0.2.8", 443, 21) + row("::", 4002, inode=22) + row("fd00::5", 4003, "fd00::9", 80, 23)
    own = "192.168.1.5"
    assert _socket([text], (own, 4000), ("192.0.2.9", 443)) == (12, 1000) and _socket([text], (own, 4000), ("192.0.2.77", 443)) == (13, 1000)
    assert _socket([text], (own, 4000), None) == (13, 1000) and _socket([text, six], (own, 4001), ("192.0.2.8", 443)) == (21, 1000)
    assert _socket([six], (own, 4002), None) == (22, 1000) and _socket([six], ("fd00::5", 4003), ("fd00::9", 80)) == (23, 1000)
    assert _socket([text, six], (own, 4009), None) is None and _socket([text], ("fd00::5", 4000), None) is None


def test_which_program(tmp_path, monkeypatch):
    links = {}
    (tmp_path / "net").mkdir()
    (tmp_path / "net" / "tcp").write_text(HEAD + row("192.168.1.5", 4000, "192.0.2.8", 443, 77) + row("0.0.0.0", 22, inode=78) + row("0.0.0.0", 51820, inode=0), encoding="ascii")
    for pid, inode, exe in ((1, 78, "/sbin/init"), (50, 78, "/usr/sbin/sshd"), (60, 77, "/usr/bin/kiln (deleted)")):
        (tmp_path / str(pid) / "fd").mkdir(parents=True)
        (tmp_path / str(pid) / "fd" / "3").write_bytes(b"")
        (tmp_path / str(pid) / "cmdline").write_bytes(b"kiln\0--say\0\x1b[2J\0")
        links[str(tmp_path / str(pid) / "fd" / "3")] = f"socket:[{inode}]"
        links[str(tmp_path / str(pid) / "exe")] = exe
    monkeypatch.setattr("hearthglyph.bench.livefilter.os.readlink", lambda p: links[str(p)])
    got = find_program("tcp", ("192.168.1.5", 4000), ("192.0.2.8", 443), tmp_path, first=(50,))
    assert (got.path, got.pid, got.command) == ("/usr/bin/kiln", 60, "kiln --say  [2J") and got.user
    assert find_program("tcp", ("192.168.1.5", 22), None, tmp_path).path == "/usr/sbin/sshd"       # not the one that only holds it
    assert find_program("tcp", ("192.168.1.5", 51820), None, tmp_path).path == "" and find_program("tcp", ("192.168.1.5", 5), None, tmp_path) is None


# ---------------------------------------------------------------------- the rule file
def test_adding_a_rule(tmp_path):
    f = tmp_path / "home.rules"
    line = 'allow out tcp 443 for "/usr/bin/kiln"'
    f.write_bytes(b"default in block\r\ndefault out block\r\n[windows]\r\nallow in tcp 3389")
    add_rule(f, line)
    add_rule(f, "block out ping")
    assert f.read_bytes() == b"default in block\r\ndefault out block\r\n[windows]\r\nallow in tcp 3389\r\n\r\n[linux]\r\n" + line.encode() + b"\r\nblock out ping\r\n"
    got = parse_rules(f.read_text(encoding="utf-8"))
    assert [r.raw for r in got.on("linux")] == [line, "block out ping"] and len(got.on("windows")) == 1
    before = f.read_bytes()
    with pytest.raises(FirewallError):
        add_rule(f, "allow out nonsense")
    assert f.read_bytes() == before
    f.write_bytes(b"\xff\xfe")
    for path in (f, tmp_path / "none"):
        with pytest.raises(FirewallError):
            add_rule(path, line)


# ------------------------------------------------------------- the screen and the command
def test_the_screen(tmp_path, monkeypatch):
    monkeypatch.setattr("hearthglyph.bench.livefilter_ui._PAUSE", 0.0)
    folder = tmp_path / ("a-long-name" * 9)                             # as a Mac's folder for passing files is
    folder.mkdir()
    f = folder / "home.rules"
    f.write_text(RULES, encoding="utf-8")
    with Rig() as r:
        sc = LiveScene(r.live, str(f))
        app = App(sc, headless=(110, 24))
        assert "Watching for new connections" in app.step() and "Nothing yet" in app.step()
        first, other = r.kernel.send(port=80), r.kernel.send(far="192.0.2.9", port=80)
        until(lambda: len(r.live.waiting) == 2)
        assert app.wait_until(lambda: sc.asking is not None, 3)
        shot = app.step()
        assert "2 waiting for an answer, with home.rules" in shot and "/usr/bin/kiln wants to reach 192.0.2.8, tcp port 80 (http)?" in shot and "started as: kiln --fire · by ada · process 40" in shot
        assert 'The rule for a and b:  out tcp 80 for "/usr/bin/kiln"' in shot and "s it's let through, unless you answer. ↓ for the other 1." in shot
        app.feed("y")
        app.step()
        assert r.went(first) == "allow" and sc.asking.far == "192.0.2.9"
        app.feed("tab")
        assert 'The rule for a and b:  out for "/usr/bin/kiln"' in app.step()
        app.feed("b")
        shot = app.step()
        assert r.went(other) == "refuse" and "refused" in shot and "allowed" in shot and sc.asking is None and "added to home.rules" in shot
        assert f.read_text(encoding="utf-8") == RULES + '\n[linux]\nrefuse out for "/usr/bin/kiln"\n'
        n = r.kernel.send("in", port=80)
        assert app.wait_until(lambda: sc.asking is not None, 3)
        app.feed("n")
        app.step()
        assert r.went(n) == "block"
        for size in ((30, 6), (12, 3), (60, 10)):
            r.kernel.send(far="192.0.2.70", port=9)
            App(LiveScene(r.live), headless=size).step()
    assert "It has stopped" in app.step()
    with pytest.raises(FirewallError, match="start the filter"):
        run_live(r.live)


def test_a_key_for_the_one_before_settles_nothing():
    with Rig() as r:
        sc = LiveScene(r.live)
        app = App(sc, headless=(90, 20))
        app.step()
        r.kernel.send(port=80)
        assert app.wait_until(lambda: sc.asking is not None, 3)
        sc.since = time.monotonic() + 60
        app.feed("y")
        app.step()
        assert len(r.live.waiting) == 1


def test_the_command(tmp_path, capsys, monkeypatch):
    from hearthglyph.__main__ import main
    f = tmp_path / "home.rules"
    f.write_text(RULES, encoding="utf-8")
    monkeypatch.setattr("hearthglyph.bench.livefilter.sys.platform", "darwin")
    for wrong, why in ((["--live"], "needs one"), ([str(f), "--live", "--audit"], "one at a time"), ([str(f), "--live", "--format", "csv"], "text or json"), ([str(f), "--live"], "only for Linux"),
                       ([str(f), "--live", "--answer-in", "1"], "two minutes"), ([str(tmp_path / "no"), "--live"], "")):
        with pytest.raises(SystemExit):
            main(["firewall", *wrong])
        assert why in " ".join(capsys.readouterr().err.split())
    rig = Rig(asks=False)
    monkeypatch.setattr("hearthglyph.bench.livefilter.LiveFilter", lambda rules, asks, seconds: rig.live)
    for port in (443, 25, 80):
        rig.kernel.send(port=port)

    def broken(wait):
        if rig.kernel.new.empty():
            raise RuntimeError("gone")
        return [rig.kernel.new.get()]
    rig.kernel.read = broken
    assert main(["firewall", str(f), "--live", "--format", "json"]) == 1
    out = capsys.readouterr()
    row_, = out.out.splitlines()
    assert json.loads(row_)["verdict"] == "refuse" and json.loads(row_)["why"] == "no mail" and "gone" in out.err


def test_no_rules_blocks_what_isnt_answered():
    assert parse_rules(NO_RULES).defaults == {"in": "block", "out": "block"}
