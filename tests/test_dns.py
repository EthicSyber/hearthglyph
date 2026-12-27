"""The dns workbench and the mail checks, against a little DNS server of our own."""
from __future__ import annotations

import base64
import json
import socket
import struct
import subprocess
import threading

import pytest

from hearthglyph.bench.dns import (DnsError, Message, Record, agreement, answer_text, build_query, compare,
                                   encode_message, lookup_all, parse_message, query, reverse_name, system_resolvers,
                                   to_ascii)
from hearthglyph.bench.mailauth import (check_mail, dkim_findings, dmarc_findings, expand_spf, parse_dkim,
                                        parse_dmarc, parse_spf, rsa_bits, spf_findings)
from hearthglyph.term import App


def _key(bits: int = 2048) -> str:
    """A public RSA key, Base64, as a DKIM record holds it (made with openssl if there is one)."""
    try:
        der = subprocess.run(f"openssl genrsa {bits} 2>/dev/null | openssl rsa -pubout -outform DER 2>/dev/null",
                             shell=True, capture_output=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        der = b""
    if not der:                                    # a hand-made SubjectPublicKeyInfo with an n of that size
        n = (1 << (bits - 1)) | 1
        rsa = _seq(_int(n) + _int(65537))
        der = _seq(_seq(bytes.fromhex("06092a864886f70d0101010500")) + b"\x03" + _len(len(rsa) + 1) + b"\x00" + rsa)
    return base64.b64encode(der).decode()


def _len(n: int) -> bytes:
    if n < 128:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _int(n: int) -> bytes:
    b = n.to_bytes((n.bit_length() + 8) // 8, "big")
    return b"\x02" + _len(len(b)) + b


def _seq(body: bytes) -> bytes:
    return b"\x30" + _len(len(body)) + body


KEY_2048 = _key(2048)
KEY_1024 = _key(1024)

ZONE = {
    ("example.test.", "A"): ["93.184.216.34"],
    ("example.test.", "AAAA"): ["2001:db8::34"],
    ("example.test.", "MX"): [{"preference": 10, "exchange": "mx1.example.test."},
                              {"preference": 20, "exchange": "mx2.example.test."}],
    ("example.test.", "TXT"): [{"strings": ["v=spf1 include:_spf.mailer.test mx -all"]},
                               {"strings": ["google-site-verification=abc"]}],
    ("example.test.", "NS"): ["ns1.example.test."],
    ("example.test.", "SOA"): [{"mname": "ns1.example.test.", "rname": "hostmaster.example.test.", "serial": 2026121601,
                                "refresh": 7200, "retry": 900, "expire": 1209600, "minimum": 300}],
    ("example.test.", "CAA"): [{"flags": 0, "tag": "issue", "value": "letsencrypt.org"}],
    ("www.example.test.", "CNAME"): ["example.test."],
    ("mx1.example.test.", "A"): ["192.0.2.25"],
    ("mx2.example.test.", "A"): ["192.0.2.26"],
    ("_spf.mailer.test.", "TXT"): [{"strings": ["v=spf1 ip4:198.51.100.0/24 ~all"]}],
    ("_dmarc.example.test.", "TXT"): [{"strings": ["v=DMARC1; p=quarantine; rua=mailto:dmarc@example.test"]}],
    ("selector1._domainkey.example.test.", "TXT"): [{"strings": [f"v=DKIM1; k=rsa; p={KEY_2048}"]}],
    ("old._domainkey.example.test.", "TXT"): [{"strings": [f"v=DKIM1; k=rsa; p={KEY_1024}"]}],
    ("_smtp._tls.example.test.", "TXT"): [{"strings": ["v=TLSRPTv1; rua=mailto:tls@example.test"]}],
    ("big.example.test.", "TXT"): [{"strings": ["x" * 250]} for _ in range(8)],    # too big for 1232 bytes
    ("34.216.184.93.in-addr.arpa.", "PTR"): ["example.test."],
    # a badly set up one
    ("sloppy.test.", "TXT"): [{"strings": ["v=spf1 +all"]}, {"strings": ["v=spf1 -all"]}],
    ("_dmarc.sloppy.test.", "TXT"): [{"strings": ["v=DMARC1; p=none"]}],
    ("sloppy.test.", "MX"): [{"preference": 0, "exchange": "."}],
}


class FakeDns:
    """A DNS server on localhost (UDP and TCP) answering from a zone. UDP answers bigger than the
    asker's EDNS size are cut short, so the asker has to come back over TCP."""

    def __init__(self, zone: dict):
        self.zone = dict(zone)
        self.asked: list[tuple[str, str, str]] = []
        # One free port for both UDP and TCP. TCP picks first: Windows keeps blocks of TCP ports
        # back (often a hundred in a row) and hands out UDP ports one after another, so a UDP
        # port's number could fall in a held-back TCP block try after try. A port TCP was given is
        # one it may use, and UDP is then asked for the same number.
        for tries in range(100):
            self.tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.tcp.bind(("127.0.0.1", 0))
            self.port = self.tcp.getsockname()[1]
            self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                self.udp.bind(("127.0.0.1", self.port))
                break
            except OSError:                        # something else has that port on UDP: try another
                self.udp.close()
                self.tcp.close()
        else:
            pytest.skip("couldn't get one port number for both UDP and TCP on this computer")
        self.tcp.listen()
        self.running = True
        for target in (self._serve_udp, self._serve_tcp):
            threading.Thread(target=target, daemon=True).start()

    @property
    def address(self) -> str:
        return f"127.0.0.1:{self.port}"

    def answer(self, data: bytes, transport: str) -> bytes:
        q = parse_message(data)
        name, t = q.questions[0]
        self.asked.append((name.lower(), t, transport))
        m = Message(id=q.id, qr=True, rd=q.rd, ra=True, aa=True, questions=q.questions, edns={"payload": 1232})
        key = (name.lower(), t)
        cname = self.zone.get((name.lower(), "CNAME"))
        if key in self.zone:
            m.answers = [Record(name, t, 300, d) for d in self.zone[key]]
        elif cname and t != "CNAME":
            m.answers = [Record(name, "CNAME", 300, cname[0])]
            m.answers += [Record(cname[0], t, 300, d) for d in self.zone.get((cname[0], t), [])]
        elif not any(n == name.lower() for n, _ in self.zone):
            m.rcode = 3                                       # NXDOMAIN
        out = encode_message(m)
        if transport == "udp" and len(out) > (q.edns or {}).get("payload", 512):
            m.answers, m.tc = [], True
            out = encode_message(m)
        return out

    def _serve_udp(self) -> None:
        while self.running:
            try:
                data, addr = self.udp.recvfrom(4096)
            except ConnectionResetError:              # Windows: an earlier answer's asker had gone
                continue
            except OSError:
                return
            try:
                self.udp.sendto(self.answer(data, "udp"), addr)
            except OSError:
                continue

    def _serve_tcp(self) -> None:
        while self.running:
            try:
                conn, _ = self.tcp.accept()
            except OSError:
                return
            with conn:
                n = struct.unpack("!H", conn.recv(2))[0]
                data = b""
                while len(data) < n:
                    data += conn.recv(n - len(data))
                out = self.answer(data, "tcp")
                conn.sendall(struct.pack("!H", len(out)) + out)

    def close(self) -> None:
        self.running = False
        self.udp.close()
        self.tcp.close()


@pytest.fixture
def dns():
    srv = FakeDns(ZONE)
    yield srv
    srv.close()


# ------------------------------------------------------------- the wire
def test_names():
    assert to_ascii("münchen.de") == "xn--mnchen-3ya.de." and to_ascii("Example.COM.") == "Example.COM."
    assert reverse_name("1.2.3.4") == "4.3.2.1.in-addr.arpa."
    assert reverse_name("2001:db8::1").endswith(".8.b.d.0.1.0.0.2.ip6.arpa.")
    with pytest.raises(Exception, match="empty label"):
        to_ascii("a..b")
    with pytest.raises(Exception, match="longer than 63"):
        to_ascii("x" * 64 + ".com")


def test_messages_round_trip():
    recs = [Record("example.test.", t, 300, d) for (n, t), ds in ZONE.items() if n == "example.test." for d in ds]
    m = Message(id=99, qr=True, aa=True, ra=True, questions=[("example.test", "ANY")], answers=recs)
    back = parse_message(encode_message(m))
    assert back.id == 99 and back.flags() == ["qr", "aa", "rd", "ra"]
    assert [(r.type, r.data) for r in back.answers] == [(r.type, r.data) for r in recs]
    assert back.answers[2].text == "10 mx1.example.test." and back.answers[-1].text == '0 issue "letsencrypt.org"'
    q = parse_message(build_query("example.test", "MX", qid=5))
    assert q.questions == [("example.test.", "MX")] and q.edns["payload"] == 1232 and q.rd


def test_broken_answers_are_refused():
    with pytest.raises(DnsError, match="too short"):
        parse_message(b"\x00\x01")
    loop = bytes.fromhex("000181800001000000000000") + b"\xc0\x0c" + b"\x00\x01\x00\x01"
    with pytest.raises(DnsError, match="loop"):
        parse_message(loop)
    good = encode_message(Message(id=1, qr=True, questions=[("a.test", "A")], answers=[Record("a.test.", "A", 1, "10.0.0.1")]))
    with pytest.raises(DnsError, match="cut short"):
        parse_message(good[:-3])
    with pytest.raises(Exception, match="unknown record type"):
        build_query("a.test", "BOGUS")


def test_unknown_types_come_through_raw():
    m = Message(id=1, qr=True, questions=[("a.test", "A")],
                answers=[Record("a.test.", "TYPE999", 5, {"length": 2, "hex": "BEEF"})])
    back = parse_message(encode_message(m))
    assert back.answers[0].type == "TYPE999" and back.answers[0].text == "\\# 2 BEEF"


# ------------------------------------------------------------------ asking
def test_asking_a_server(dns):
    a = query("example.test", "MX", dns.address)
    assert a.rcode == "NOERROR" and [r.text for r in a.records()] == ["10 mx1.example.test.", "20 mx2.example.test."]
    assert a.transport == "udp" and a.ms >= 0 and a.server == dns.address
    assert query("nothing.test", "A", dns.address).rcode == "NXDOMAIN"
    www = query("www.example.test", "A", dns.address)
    assert [r.type for r in www.answers] == ["CNAME", "A"] and www.records("A")[0].data == "93.184.216.34"
    ptr = query("93.184.216.34", "A", dns.address)                    # an address asks for its PTR
    assert ptr.type == "PTR" and ptr.records()[0].data == "example.test."


def test_big_answers_come_back_over_tcp(dns):
    a = query("big.example.test", "TXT", dns.address)
    assert a.transport == "tcp" and len(a.records()) == 8
    assert [t for n, t, tr in dns.asked if n == "big.example.test."] == ["TXT", "TXT"]
    assert query("example.test", "A", dns.address, tcp=True).transport == "tcp"


def test_no_answer_in_time():
    silent = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    silent.bind(("127.0.0.1", 0))
    try:
        with pytest.raises(DnsError, match="didn't answer within"):
            query("example.test", "A", f"127.0.0.1:{silent.getsockname()[1]}", timeout=0.3)
    finally:
        silent.close()


def test_all_types_at_once_and_comparing(dns):
    got = lookup_all("example.test", server=dns.address)
    assert set(got) == {"A", "AAAA", "CNAME", "MX", "NS", "TXT", "SOA", "CAA"}
    assert got["CNAME"].records() == [] and got["SOA"].records()[0].data["serial"] == 2026121601
    other = FakeDns({("example.test.", "A"): ["203.0.113.66"]})
    try:
        res = compare("example.test", "A", [dns.address, other.address, dns.address.replace(str(dns.port), "9")],
                      timeout=0.5)
        groups = agreement(res)
        assert groups["93.184.216.34"] == [dns.address] and groups["203.0.113.66"] == [other.address]
        assert any(k.startswith("✖") for k in groups)
    finally:
        other.close()


def test_the_system_resolvers(tmp_path, monkeypatch):
    conf = tmp_path / "resolv.conf"
    conf.write_text("# made up\nnameserver 192.0.2.53\nnameserver fe80::1%eth0\nnameserver nonsense\nsearch x\n",
                    "utf-8")
    monkeypatch.setenv("HEARTHGLYPH_RESOLV_CONF", str(conf))
    if __import__("sys").platform != "win32":
        assert system_resolvers() == ["192.0.2.53", "fe80::1"]


def test_dig_style_text(dns):
    a = query("example.test", "MX", dns.address)
    text = answer_text(a)
    assert ";; ANSWER" in text and "MX     10 mx1.example.test." in text and "NOERROR (fine)" in text
    assert answer_text(a, short=True) == "10 mx1.example.test.\n20 mx2.example.test.\n"


# ------------------------------------------------------------------- SPF
def test_spf():
    s = parse_spf("v=spf1 ip4:10.0.0.0/8 include:_spf.x.test a mx/24 ptr exists:%{i}.x.test redirect=y.test ~all")
    assert [m for _q, m, _v in s.terms] == ["ip4", "include", "a", "mx", "ptr", "exists", "all"]
    assert s.modifiers == {"redirect": "y.test"} and s.lookups == 6 and s.all == "~"
    texts = [str(f) for f in spf_findings(s)]
    assert any("ptr is deprecated" in t for t in texts) and any("soft-fails" in t for t in texts)
    assert spf_findings(parse_spf("v=spf1 +all"))[0].level == "bad"
    assert any("2 SPF records" in f.text for f in spf_findings(parse_spf("v=spf1 -all"), records=2))
    many = parse_spf("v=spf1 " + " ".join(f"include:i{i}.test" for i in range(11)) + " -all")
    assert any("11 lookups" in f.text for f in spf_findings(many))
    bad = parse_spf("v=spf1 ip4:10.0.0.0/33 ip6:10.0.0.1 nonsense -all")
    assert len(bad.problems) == 3
    assert [f.text for f in spf_findings(parse_spf("spf1 -all"))] == ["it doesn't start with v=spf1"]


def test_following_spf_includes():
    records = {"a.test": ["v=spf1 include:b.test include:c.test -all"], "b.test": ["v=spf1 include:c.test ~all"],
               "c.test": ["v=spf1 ip4:10.0.0.1 -all"], "loop.test": ["v=spf1 include:loop.test -all"]}

    def ask(name, rtype):
        return records.get(name, []) if rtype == "TXT" else []
    tree = expand_spf("a.test", ask)
    assert tree["lookups"] == 3 and tree["void"] == 0 and [c["domain"] for c in tree["children"]] == ["b.test", "c.test"]
    assert not any(c["problems"] for c in tree["children"])             # included twice isn't a loop
    assert any("loop" in p for p in expand_spf("loop.test", ask)["children"][0]["problems"])
    assert expand_spf("gone.test", ask)["void"] == 1


# ----------------------------------------------------------- DMARC, DKIM
def test_dmarc():
    d = parse_dmarc("v=DMARC1; p=reject; pct=25; rua=mailto:r@reports.test; adkim=x; zz=1")
    assert d.policy == "reject" and len(d.problems) == 2
    texts = [f.text for f in dmarc_findings(d, "example.test")]
    assert any("p=reject" in t for t in texts) and any("only 25%" in t for t in texts)
    assert any("reports.test, which must publish" in t for t in texts)
    assert dmarc_findings(None)[0].level == "bad"
    assert dmarc_findings(parse_dmarc("v=DMARC1; p=none"))[0].level == "warn"
    assert any("no p=" in p for p in parse_dmarc("v=DMARC1; rua=mailto:a@b.test").problems)


def test_dkim_keys():
    assert rsa_bits(base64.b64decode(KEY_2048)) == 2048 and rsa_bits(b"\x01\x02") is None
    strong = parse_dkim(f"v=DKIM1; k=rsa; p={KEY_2048}", "s1")
    assert strong.bits == 2048 and dkim_findings(strong)[0].level == "good"
    weak = parse_dkim(f"v=DKIM1; p={KEY_1024}; t=y", "old")
    assert [f.level for f in dkim_findings(weak)] == ["warn", "warn"]
    assert parse_dkim("v=DKIM1; p=", "gone").revoked
    assert parse_dkim("v=DKIM1; k=ed25519; p=" + base64.b64encode(b"k" * 32).decode()).bits == 256
    assert "isn't valid Base64" in parse_dkim("v=DKIM1; p=***").problems[0]


# --------------------------------------------------------- the mail check
def _ask(dns):
    return lambda name, rtype: query(name, rtype, dns.address)


def test_checking_a_well_set_up_domain(dns):
    rep = check_mail("example.test", ask=_ask(dns), selectors=["old"])
    assert rep.sections["MX"]["records"] == ["10 mx1.example.test.", "20 mx2.example.test."]
    assert rep.sections["SPF"]["records"] == ["v=spf1 include:_spf.mailer.test mx -all"]
    assert rep.sections["SPF"]["tree"]["lookups"] == 2             # the include and mx
    assert any(f.text == "p=quarantine: mail that fails goes to spam" for f in rep.sections["DMARC"]["findings"])
    dkim = [f.text for f in rep.sections["DKIM"]["findings"]]
    assert "selector1: a 2048-bit RSA key" in dkim and any(t.startswith("old: a 1024-bit") for t in dkim)
    assert rep.sections["TLS-RPT"]["findings"][0].level == "good"
    assert rep.sections["MTA-STS"]["findings"][0].level == "info" and rep.worst == "warn"
    assert "Mail for example.test" in rep.text() and json.dumps(rep.to_dict())


def test_checking_a_sloppy_domain(dns):
    rep = check_mail("sloppy.test", ask=_ask(dns))
    assert rep.worst == "bad"
    texts = [f.text for f in rep.findings]
    assert any("null MX" in t for t in texts) and any("2 SPF records" in t for t in texts)
    assert any("+all lets anyone" in t for t in texts) and any("p=none only watches" in t for t in texts)
    assert any("no keys under" in t for t in texts)


def test_a_subdomain_falls_back_to_its_organisations_dmarc(dns):
    rep = check_mail("shop.example.test", ask=_ask(dns))
    texts = [f.text for f in rep.sections["DMARC"]["findings"]]
    assert "none of its own: example.test's applies" in texts


# ---------------------------------------------------------------- screen
def _scene(dns, text="", **kw):
    from hearthglyph.bench.dns_ui import DnsScene
    sc = DnsScene(text, dns.address, resolvers=kw.pop("resolvers", [dns.address]), **kw)
    app = App(sc, headless=(110, 36))
    app.step()
    return app, sc


def _settle(app, sc):
    assert app.wait_until(lambda: not sc.busy, 5)
    return app.step()


def test_the_screen_looks_names_up(dns):
    app, sc = _scene(dns)
    assert "Type a name" in app.step()
    app.feed(*"example.test", "enter")
    shot = _settle(app, sc)
    assert "10 mx1.example.test." in shot and "93.184.216.34" in shot and "letsencrypt.org" in shot
    app.feed("tab")
    app.step()
    shot = _settle(app, sc)
    assert "SPF" in shot and "p=quarantine" in shot and "2048-bit" in shot
    app.feed("tab")
    app.step()
    assert "They all agree." in _settle(app, sc)
    app.feed("tab")
    app.step()
    assert ";; ANSWER" in _settle(app, sc)


def test_the_screen_asks_for_types_and_says_what_went_wrong(dns):
    app, sc = _scene(dns, "nothing.test MX")
    assert "NXDOMAIN" in _settle(app, sc)
    app.feed(*" BOGUS", "enter")
    assert "unknown record type BOGUS" in app.step()


# ----------------------------------------------------------- command line
def test_the_command_line(dns, capsys):
    from hearthglyph.__main__ import main
    assert main(["dns", "example.test", "MX", "--server", dns.address]) == 0
    assert "10 mx1.example.test." in capsys.readouterr().out
    assert main(["dns", "example.test", "--short", "--server", dns.address]) == 0
    assert capsys.readouterr().out == "93.184.216.34\n"
    assert main(["dns", "example.test", "TXT", "--server", dns.address, "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["answers"][0]["type"] == "TXT"
    assert main(["dns", "nothing.test", "A", "--server", dns.address]) == 1
    capsys.readouterr()
    assert main(["dns", "sloppy.test", "--mail", "--server", dns.address]) == 1
    assert "+all lets anyone" in capsys.readouterr().out
    assert main(["dns", "example.test", "--compare", "--server", dns.address, "--server", dns.address]) == 0
    assert "They all agree." in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["dns", "example.test", "BOGUS"])
