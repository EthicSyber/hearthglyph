"""The firewall audit: weak spots in rules from each system, what's listening and let in, the command and the screen."""
import ipaddress
import json
import random

import pytest

from hearthglyph.bench.allowed import Here, _parse_services, decide, parse_connection
from hearthglyph.bench.audit import WHO, Audit, _never_used, audit, audit_csv, audit_this_computer, program_exists
from hearthglyph.bench.firewall import parse_alf, parse_nft, parse_pf, parse_windows
from hearthglyph.bench.firewall_ui import AuditScene, FirewallScene
from hearthglyph.bench.ports import Listening
from hearthglyph.term import App

NETS = (ipaddress.ip_network("192.168.1.0/24"),)
KEYS = r"system\currentcontrolset\services\sharedaccess\parameters\firewallpolicy"


def nft(*rules, policy="drop", family="inet"):
    return parse_nft(f"table {family} t {{\n\tchain i {{\n\t\ttype filter hook input priority filter; policy {policy};\n" + "".join(f"\t\t{r}\n" for r in rules) + "\t}\n}\n")


def windows(*rules, on=("public",), **profiles):
    keys = {KEYS + r"\firewallrules": {str(i): "v2.33|Active=TRUE|" + r + "|" for i, r in enumerate(rules)}}
    keys.update({f"{KEYS}\\{name}profile": said for name, said in profiles.items()})
    return parse_windows(keys, on)


def alf(*programs, **said):
    apps = "".join(f"{i} : {p} \n             (Allow incoming connections) \n" for i, p in enumerate(programs, 1))
    return parse_alf({"getglobalstate": "Firewall is enabled. (State = 1)", "getblockall": "Firewall has block all state set to disabled.",
                      "listapps": f"Total number of apps = {len(programs)} \n{apps}", **said})


def found(*walls, **how):
    """What's found, as severity and name."""
    return [(f.severity, f.name) for f in audit(walls, **how).findings]


def only(name, *walls, **how):
    got = [f for f in audit(walls, **how).findings if f.name == name]
    assert len(got) == 1, [f.name for f in audit(walls, **how).findings]
    return got[0]


# ------------------------------------------------------------ the firewall itself
def test_a_firewall_thats_off():
    assert found(parse_nft("")) == [("medium", "off")] and found(alf(getglobalstate="Firewall is disabled. (State = 0)")) == [("medium", "off")]
    assert found(windows(publicprofile={}, public={"EnableFirewall": 0})) == [("high", "off")]
    f = only("off", windows(standard={"EnableFirewall": 0}))
    assert f.severity == "medium" and "private networks" in f.title       # not the kind it's on now
    off = parse_pf("", "Status: Disabled")
    assert found(off) == [("medium", "off")] and found(off, alf()) == []  # on a Mac, it usually is
    report = audit([parse_windows({}), alf()])
    assert "wasn't looked at" in report.notes[0] and report.summary == "no weak spots found" and report.worst == ""


def test_letting_everything_in():
    assert found(nft("tcp dport 22 accept", policy="accept")) == [("high", "lets-all-in")]
    assert found(nft("tcp dport 22 accept")) == [] and found(nft("tcp dport 22 accept", "drop", policy="accept")) == []
    f = only("lets-all-in", nft("tcp dport 22 accept", "accept"))
    assert [r.text for r in f.rules] == ["allow in"]
    assert only("one-version", nft("tcp dport 22 accept", family="ip")).title == "IPv6 isn't covered"
    assert only("one-version", parse_pf("block drop in inet6 all\n")).title == "IPv4 isn't covered"
    assert found(parse_pf("pass in all flags S/SA keep state\n")) == [("high", "lets-all-in")] and found(parse_pf("block drop in all\n")) == []
    assert found(parse_pf("pass in all\n"), alf()) == []
    assert found(windows(public={"DefaultInboundAction": 0})) == [("high", "lets-all-in")]
    assert found(windows("Action=Allow|Dir=In|Name=Oh dear")) == [("high", "lets-all-in")]
    assert found(windows("Action=Allow|Dir=In|Protocol=6|PFN=Kiln_ab")) == [] and found(windows("Action=Allow|Dir=In|Protocol=58")) == []


# -------------------------------------------------------------------- services
def test_ports_that_shouldnt_be_open_to_everyone():
    assert found(nft("tcp dport 6379 accept")) == [("high", "open-port")] and found(nft("tcp dport { 22, 5000-6000 } accept")) == [
        ("medium", "open-port"), ("medium", "open-port"), ("medium", "open-port")]
    for fine in ("ip saddr 10.0.0.0/8 tcp dport 6379 accept", "udp dport 6379 accept", "tcp dport 1-65535 ip saddr 10.0.0.1 accept", 'iifname "wg0" tcp dport 6379 accept',
                 "tcp dport 6379 limit rate 1/second accept"):
        assert found(nft(fine)) == [], fine
    assert found(nft("tcp dport 6379 drop", "tcp dport 6379 accept")) == [("low", "never-used")]      # another rule stops it
    assert found(parse_pf("block drop in all\npass in proto tcp from any to any port = 3389 flags S/SA keep state\n")) == [("medium", "open-port")]


def test_windows_ports():
    share = "Action=Allow|Dir=In|Protocol=6|LPort=445|App=System"
    assert found(windows(share)) == [("medium", "open-port")] and found(windows(share + "|Profile=Private")) == [("low", "open-port")]
    near = share + "|RA4=LocalSubnet|RA6=LocalSubnet"
    assert "whoever is on the same network on public networks" in only("open-port", windows(near)).text
    assert found(windows(near + "|Profile=Private")) == [] and found(windows(share + "|RA4=10.0.0.1")) == []
    assert found(windows(share, public={"DoNotAllowExceptions": 1}, standard={"DoNotAllowExceptions": 1}, domain={"DoNotAllowExceptions": 1})) == []
    here = Here(NETS, [])
    assert only("open-port", windows(share), here=here).severity == "low"  # nothing's listening
    here = Here(NETS, [Listening("tcp", "0.0.0.0", 445, 4, "System")])
    assert only("open-port", windows(share), here=here).severity == "medium"


def test_whats_listening_and_let_in():
    ports = [Listening("tcp", "0.0.0.0", 6379, 1, "redis"), Listening("tcp6", "::", 6379, 1, "redis"), Listening("tcp", "127.0.0.1", 3306, 2, "mysqld"),
             Listening("tcp", "0.0.0.0", 5900, 3, "vnc"), Listening("tcp", "0.0.0.0", 8000, 4, "kiln"), Listening("udp", "0.0.0.0", 53, None, "")]
    here = Here(NETS, ports, lambda pid: ("/opt/redis" if pid == 1 else "", None))
    wall = nft("tcp dport 6379 meta l4proto tcp accept", "ip saddr 192.168.1.0/24 tcp dport 5900 accept", 'meta mark 7 udp dport 53 accept', policy="drop")
    report = audit([wall], here)
    assert [(x.port.port, x.who, x.program) for x in report.let_in] == [(6379, "anyone", "/opt/redis"), (5900, "network", "vnc"), (53, "depends", ""), (8000, "nobody", "kiln")]
    assert [(f.severity, f.name) for f in report.findings] == [("high", "open-port"), ("low", "open-service")]
    assert report.let_in[0].text == "tcp 6379 (redis), /opt/redis: anyone who can reach this computer"
    assert only("open-service", alf(getglobalstate="Firewall is disabled. (State = 0)"), here=Here(NETS, ports[:1])).severity == "high"
    unknown = audit([parse_windows({})], here).let_in
    assert {x.who for x in unknown} == {""} and set(WHO) >= {x.who for x in report.let_in}


def listed(wall, *programs):
    """What the audit says of programs listening, each a protocol, a port, a program and its services."""
    ports = [Listening(proto, "0.0.0.0", port, i, name) for i, (proto, port, name, _) in enumerate(programs, 1)]
    return audit([wall], Here(NETS, ports, lambda pid: ("", programs[pid - 1][3]))).let_in


def test_what_it_depends_on():
    allow = "v2.31|Action=Allow|Active=TRUE|Dir=In|"
    dock = allow + "Protocol=6|App=System|TTK2_22=WFDKmDriver|Name=Dock"
    tunnel = allow + "Protocol=6|LPort2_10=IPTLSIn|LPort2_10=IPHTTPSIn|App=System|Name=Tunnel"
    cast = allow + "Protocol=17|LPort2_20=Ply2Disc|App=%SystemRoot%\\system32\\svchost.exe|Svc=ssdpsrv|Name=Cast"
    teredo = allow + "Protocol=17|LPort=Teredo|App=%SystemRoot%\\system32\\svchost.exe|Svc=iphlpsvc|Name=Teredo"
    app = allow + "AppPkgId=S-1-15-2-1-2-3|Name=Kiln"
    wall = windows(dock, tunnel, cast, teredo, app)
    got = {(x.port.proto, x.port.port, x.program): x for x in listed(
        wall, ("tcp", 445, "System", ()), ("tcp", 443, "System", ()), ("udp", 50001, "svchost.exe", ("SSDPSRV",)), ("udp", 500, "svchost.exe", ("IKEEXT", "iphlpsvc")),
        ("udp", 50002, "svchost.exe", ("iphlpsvc",)), ("tcp", 49665, "wininit.exe", ()), ("tcp", 9000, "kiln.exe", ()))}
    smb = got["tcp", 445, "System"]
    assert (smb.who, smb.otherwise, len(smb.on)) == ("depends", "block", 1)
    assert smb.text == "tcp 445 (smb), System: nobody, unless it's traffic for a Wi-Fi Direct dock"     # and not the tunnel, which can't be on 445
    assert smb.to_dict()["on"] == list(smb.on)
    assert got["tcp", 443, "System"].reach == "nobody, unless it's traffic for a Wi-Fi Direct dock, or it's to IPv6 carried inside HTTPS"
    assert got["udp", 50001, "svchost.exe"].reach == "nobody, unless it's to the port used to look for devices to cast to"
    assert got["udp", 50002, "svchost.exe"].reach == "nobody, unless it's to whichever port Teredo uses, a tunnel for IPv6"
    assert got["udp", 500, "svchost.exe"].who == got["tcp", 49665, "wininit.exe"].who == "nobody"        # Windows' own aren't store apps
    assert got["tcp", 9000, "kiln.exe"].reach == "nobody, unless it belongs to a store app with a rule of its own"


def test_what_it_depends_on_when_its_not_so_simple():
    allow = "v2.31|Action=Allow|Active=TRUE|Dir=In|Protocol=6|App=System|"
    near = windows(allow + "TTK2_22=WFDKmDriver|Name=Dock", allow + "RA4=LocalSubnet|TTK2_28=WFDPrint|Name=Print")
    assert len(listed(near, ("tcp", 445, "System", ()))[0].on) == 2        # one of them only from near
    both = listed(near, ("tcp", 445, "System", ()), ("tcp6", 445, "System", ()))
    assert len(both) == 1 and len(both[0].on) == 2
    let_in = listed(nft("tcp dport 22 meta mark 7 drop", "tcp dport 22 meta mark 8 accept"), ("tcp", 22, "sshd", ()))[0]
    assert (let_in.who, let_in.on, let_in.reach) == ("depends", (), "it depends")           # a rule that stops some of it too
    many = listed(windows(*(allow + f"TTK2_22={x}|Name={x}" for x in ("WFDKmDriver", "WFDPrint", "WFDDevices", "ProximitySharing"))), ("tcp", 445, "System", ()))[0]
    assert many.reach.endswith((", or 2 other ways in", ", or 1 other way in"))


def test_the_services_in_each_program():
    text = '"System Idle Process","0","Nicht zutreffend"\n"svchost.exe","900","RpcEptMapper,RpcSs"\n"x.exe","7","Nicht zutreffend"\n"kiln.exe","8","Kiln Heat Service"\nodd\n'
    assert _parse_services(text) == {0: (), 900: ("RpcEptMapper", "RpcSs"), 7: (), 8: ("Kiln Heat Service",)}


# ------------------------------------------------------------ rules that do nothing
@pytest.mark.parametrize("rules, got", [
    (["tcp dport 80-90 accept", "tcp dport 80 drop"], [("medium", "never-used")]), (["tcp dport 80 drop", "tcp dport 80-90 accept"], []),
    (["ip saddr 10.0.0.0/8 accept", "ip saddr 10.1.0.0-10.1.0.9 tcp dport 1 accept"], [("note", "never-used")]),
    (["ip saddr != 10.0.0.0/8 drop", "ip saddr 10.0.0.1 drop"], []), (["tcp dport 80 limit rate 5/second drop", "tcp dport 80 accept"], []),
    (['iifname "a" drop', 'iifname "b" tcp dport 1 accept'], []), (["ct state established accept", "tcp dport 80 accept"], []),
    (["ip saddr 10.0.0.1 drop", "ip6 saddr fe80::1 accept"], []), (["tcp dport 1 return", "tcp dport 1 accept"], [("note", "never-used")])])
def test_rules_that_never_decide(rules, got):
    assert found(nft(*rules)) == got


def test_pf_and_windows_rules_that_never_decide():
    assert found(parse_pf("block drop in all\nblock drop in proto tcp from any to any port = 81\npass in proto tcp from any to any port = 81\n")) == [("medium", "never-used")]
    assert found(parse_pf("pass in quick proto tcp from any to any port = 81\nblock drop in all\n")) == []
    allow = "Action=Allow|Dir=In|Protocol=6|LPort=81|App=C:\\k.exe"
    f = only("never-used", windows(allow + "|Profile=Public", "Action=Block|Dir=In|App=c:\\K.exe"))
    assert f.severity == "low" and "block in for" in f.text
    assert found(windows(allow, "Action=Block|Dir=In|App=C:\\k.exe|Profile=Public")) == []
    assert found(windows(allow + "|Name=one", allow + "|Name=two", allow + "|Active=FALSE")) == [("note", "twice")]


def test_leaving_out_what_never_decides_changes_nothing():
    rnd = random.Random(24)
    dropped = 0
    asks = [parse_connection(f"in {proto} {port} from {source}") for proto in ("tcp", "udp") for port in (1, 2, 3) for source in ("10.0.0.1", "10.0.9.9", "8.8.8.8")]
    for turn in range(120):
        rules = []
        for _ in range(8):
            where = rnd.choice(["", "10.0.0.0/24", "10.0.0.0/16", "8.8.8.8", "!10.0.0.0/24"])
            ports = rnd.choice(["", "1", "2", "1-2", "1-3"])
            rules.append((rnd.choice(["pass", "block"]), rnd.random() < 0.3, rnd.choice(["tcp", "udp"]), where, ports))
        if turn % 2:
            wall = nft(*[" ".join(x for x in (f"ip saddr {w.replace('!', '!= ')}" if w else "", f"{p} dport {d}" if d else f"meta l4proto {p}",
                                              "accept" if a == "pass" else "drop") if x) for a, _q, p, w, d in rules])
        else:
            wall = parse_pf("".join(f"{a} in {'quick ' * q}proto {p} from {w.replace('!', '! ') or 'any'} to any{' port ' + d.replace('-', ':') if d else ''}\n" for a, q, p, w, d in rules))
        before = [decide(wall, c).verdict for c in asks]
        for r, _by in list(_never_used(wall)):
            chain = next(c for c in wall.chains if any(x is r for x in c.rules))
            kept, chain.rules = chain.rules, [x for x in chain.rules if x is not r]
            assert [decide(wall, c).verdict for c in asks] == before, (r.text, [x.text for x in kept])
            chain.rules = kept
            dropped += 1
    assert dropped > 40


# -------------------------------------------------------------------- programs
def test_programs_on_windows():
    def rule(app, more=""):
        return f"Action=Allow|Dir=In|Protocol=6|App={app}{more}"
    f = only("runs-scripts", windows(rule("C:\\Python313\\python.exe")))
    assert f.severity == "medium" and "python.exe may take connections on any port on public networks" in f.text
    assert only("runs-scripts", windows(rule("C:\\Python313\\python.exe", "|Profile=Private"))).severity == "low"
    assert found(windows(rule("C:\\Python313\\python.exe", "|LPort=8000"))) == []
    assert found(windows(rule("C:\\Users\\me\\AppData\\Local\\Temp\\x1\\exam.exe", "|LPort=1"))) == [("low", "temporary")]
    old = [rule(f"C:\\Kiln\\{v}.0.1.2\\kiln.exe", "|LPort=5353") for v in (1, 2, 3)]
    assert found(windows(*old)) == [("note", "old-versions")] and found(windows(*old[:2])) == []
    assert found(windows(*old), exists=lambda p: "3.0" in p) == [("low", "gone")]
    f = only("any-port", windows(rule("C:\\Games\\a.exe"), rule("C:\\Games\\b.exe"), rule("%SystemRoot%\\system32\\svchost.exe", "|Svc=x"), rule("System")))
    assert f.severity == "note" and "2 programs" in f.text and f.text.endswith("a.exe, b.exe.")
    assert found(windows(rule("%SystemRoot%\\system32\\gone.exe", "|LPort=1")), exists=lambda p: False) == []      # Windows' own


def test_programs_on_a_mac():
    wall = alf("/opt/x/bin/python3.13", "/private/var/folders/2w/x/T/AppTranslocation/A/d/Exam.app", "/Applications/Old.app", "/usr/libexec/remoted",
               getallowsigned="Automatically allow built-in signed software ENABLED.\nAutomatically allow downloaded signed software ENABLED.")
    assert found(wall, exists=lambda p: "Old" not in p) == [("medium", "runs-scripts"), ("low", "temporary"), ("low", "gone"), ("note", "signed")]


def test_whether_a_program_is_there(tmp_path):
    here = tmp_path / "kiln"
    here.write_text("", encoding="utf-8")
    assert program_exists(str(here)) is True and program_exists(str(here) + "x") is False and program_exists(str(here / "deeper")) in (False, None)
    for unknown in ("System", "smbd", "%NOT_SET_ANYWHERE%\\x.exe", "\\\\server\\share\\x.exe", "//server/x", ""):
        assert program_exists(unknown) is None


# ----------------------------------------------------- this computer, the command and the screen
def test_auditing_this_computer_never_fails():
    assert isinstance(audit_this_computer(), Audit)


def test_the_command(tmp_path, capsys):
    from hearthglyph.__main__ import main
    path = tmp_path / "rules.nft"
    path.write_text("table inet t {\n\tchain i {\n\t\ttype filter hook input priority filter; policy drop;\n\t\ttcp dport 6379 accept comment \"=cmd\"\n\t}\n}\n", encoding="utf-8")
    assert main(["firewall", str(path), "--audit"]) == 1
    out = capsys.readouterr().out
    assert "The firewall audit: 1 high" in out and "high: Port 6379 (redis) is let in (nftables)" in out and "To fix it: Say who" in out
    main(["firewall", str(path), "--audit", "--format", "json"])
    assert json.loads(capsys.readouterr().out)["findings"][0]["rules"][0]["dport"] == ["6379"]
    main(["firewall", str(path), "--audit", "--format", "csv"])
    assert capsys.readouterr().out.splitlines()[1].endswith("'=cmd")
    path.write_text(path.read_text(encoding="utf-8").replace("6379", "22"), encoding="utf-8")
    assert main(["firewall", str(path), "--audit"]) == 0
    with pytest.raises(SystemExit):
        main(["firewall", str(path), "--audit", "--allowed", "in tcp 1"])
    assert audit_csv(Audit()).count("\n") == 1


def test_the_screen():
    walls = [nft("tcp dport 6379 accept", "tcp dport 6379 drop")]
    here = Here(NETS, [Listening("tcp", "0.0.0.0", 6379, None, "redis")])
    sc = FirewallScene(reader=lambda: walls, auditor=lambda w: audit(w, here))
    app = App(sc, headless=(110, 30))
    app.step()
    assert app.wait_until(lambda: sc.view is not None, 3)
    app.feed("w")
    app.step()
    weak = app.scene
    assert isinstance(weak, AuditScene) and app.wait_until(lambda: weak.report is not None, 3)
    shot = app.step()
    assert "Weak spots: 1 high, 1 medium" in shot and "Port 6379 (redis) is open to anyone." in shot and "To fix it: Say who" in shot
    app.feed("down")
    assert "never decides" in app.step() and weak.finding.name == "never-used"
    app.feed("down", "pagedown", "tab")
    shot = app.step()
    assert "who can reach it" in shot and "anyone who can reach this computer" in shot and "tcp 6379 (redis), redis" in shot
    app.feed("tab", "escape")
    app.step()
    assert app.scene is sc


def test_the_screen_with_nothing_and_with_a_fault():
    app = App(AuditScene(Audit), headless=(60, 12))
    app.step()
    assert app.wait_until(lambda: app.scene.report is not None, 3) and "Nothing stood out" in app.step()

    def fails():
        raise OSError("no such luck")
    app = App(AuditScene(fails), headless=(60, 12))
    app.step()
    assert app.wait_until(lambda: app.scene.error, 3) and "no such luck" in app.step()


def test_a_macs_own_programs():
    center = "/System/Library/CoreServices/ControlCenter.app/Contents/MacOS/ControlCenter"
    ports = [Listening("tcp", "*", 5000, 1, "ControlCe"), Listening("tcp", "*", 5001, 2, "kiln"), Listening("udp", "*", 137, 3, "launchd"), Listening("udp", "*", 137, 4, "netbiosd"),
             Listening("tcp", "*", 22, 3, "launchd")]
    paths = {1: center, 2: "/opt/kiln", 3: "/sbin/launchd", 4: "/usr/sbin/netbiosd"}
    got = audit([alf()], Here(NETS, ports, lambda pid: (paths[pid], None))).let_in
    assert sorted((x.port.port, x.program) for x in got) == [(22, "/sbin/launchd"), (137, "/usr/sbin/netbiosd"), (5000, center), (5001, "/opt/kiln")]      # launchd holds 137 for netbiosd
    assert next(x for x in got if x.port.port == 5000).text.startswith("tcp 5000 (airplay), ")
