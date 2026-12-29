"""Would this be allowed? Connections held up against each kind of firewall's rules, the screen and the command."""
import ipaddress
import json

import pytest
from test_firewall import ALF, IPTABLES, NFT, PF, REG, STEALTH

from hearthglyph.bench.allowed import Answer, Connection, Here, decide, decide_all, fits, overall, parse_connection
from hearthglyph.bench.firewall import Firewall, parse_alf, parse_nft, parse_pf, parse_reg, parse_windows
from hearthglyph.bench.firewall_ui import AllowedScene, FirewallScene
from hearthglyph.bench.ports import Listening
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App

HOME = Here((ipaddress.ip_network("192.168.1.0/24"),))


def ask(wall, text, here=HOME):
    return decide(wall, parse_connection(text), here)


def nft(rules, policy="drop", more=""):
    body = "\n".join("\t\t" + r for r in rules)
    return parse_nft(f"table inet t {{\n{more}\tchain i {{\n\t\ttype filter hook input priority filter; policy {policy};\n{body}\n\t}}\n}}\n")


def windows(*rules, on=("private",), **settings):
    base = r"system\currentcontrolset\services\sharedaccess\parameters\firewallpolicy"
    keys = {base + r"\firewallrules": {str(i): "v2.31|Active=TRUE|" + r + "|" for i, r in enumerate(rules)}, base + r"\standardprofile": settings}
    return parse_windows(keys, on)


# ----------------------------------------------------------------- the question
def test_reading_the_question():
    assert parse_connection("in tcp 22 from 192.168.1.50") == Connection(dport=22, source="192.168.1.50")
    assert parse_connection("22") == Connection(dport=22) and parse_connection("ssh") == Connection(dport=22)
    assert parse_connection("out udp 53 to 1.1.1.1") == Connection("out", "udp", 53, destination="1.1.1.1")
    assert parse_connection("in udp from 10.0.0.2 port 53 to me port 4000") == Connection("in", "udp", 4000, "10.0.0.2", sport=53)
    assert parse_connection("in tcp 443 on public by en0 for /Applications/Some App.app") == Connection(
        dport=443, network="public", interface="en0", program="/Applications/Some App.app")
    assert parse_connection("in ping from fe80::1%en0").version == 6 and parse_connection("through tcp 80").direction == "forward"
    assert parse_connection("out udp 53 to 1.1.1.1").text == "going out UDP to 1.1.1.1 port 53"
    for bad in ("", "in tcp 99999", "in tcp nonsense", "from", "from example.com", "on holiday", "from 10.0.0.1 to ::1"):
        with pytest.raises(HearthValueError):
            parse_connection(bad)


# -------------------------------------------------------------------- nftables
@pytest.mark.parametrize("text, verdict", [
    ("in tcp 22 from 203.0.113.9", "allow"), ("in tcp 22 from 8.8.8.8", "refuse"), ("in tcp 22", ""), ("in tcp 22 from 127.0.0.1", "allow"),
    ("in udp 53 from 192.168.1.4", "allow"), ("in udp 53 from 8.8.8.8", "block"), ("in tcp 8011 from 203.0.113.9", "block"),
    ("in udp 5353 from fe80::1", "block"), ("in udp 53 from fe80::1", "block"), ("in ping from 8.8.8.8", ""), ("out tcp 1 to 1.1.1.1", "allow"),
    ("out tcp 1 to 10.8.0.9", ""), ("out tcp 1 to 10.8.0.9 by wg0", "block"), ("out tcp 1 to 10.8.0.9 by eth0", "allow")])
def test_the_first_rule_that_fits(text, verdict):
    assert ask(parse_nft(NFT), text).verdict == verdict


def test_it_depends_says_on_what():
    a = ask(parse_nft(NFT), "in tcp 22")
    assert [w.verdict for w in a.ways] == ["allow", "refuse"] and a.ways[0].needs == ("it's from @office",) and not a.ways[1].needs
    assert ask(parse_nft(NFT), "in ping").ways[0].needs == ("“limit rate 10/second burst 5 packets”",)
    # either way it's blocked, so that's the answer
    assert ask(nft(["ip saddr 10.0.0.1 drop", "tcp dport 80 accept"]), "in tcp 22").verdict == "block"
    # one that can't be read could do anything
    assert ask(nft(["tcp dport vmap @ports", "accept"]), "in tcp 22").verdict == ""


def test_jumping_about():
    sub = "\tchain sub {\n\t\ttcp dport 1 accept\n\t\tip saddr 10.0.0.1 return\n\t\ttcp dport 2 drop\n\t}\n"
    wall = nft(["jump sub", "accept"], more=sub)
    assert ask(wall, "in tcp 1").verdict == "allow" and ask(wall, "in tcp 2 from 10.0.0.2").verdict == "block"
    assert ask(wall, "in tcp 2 from 10.0.0.1").verdict == "allow"
    a = ask(wall, "in tcp 2")
    assert a.verdict == "" and [(w.verdict, w.needs) for w in a.ways] == [("block", ("not (it's from 10.0.0.1)",)), ("allow", ())]
    gone = nft(["goto sub", "accept"], more=sub)
    assert ask(gone, "in tcp 3").verdict == "block"                    # the end of what it went to is the end of this
    assert ask(nft(["jump nowhere", "accept"]), "in tcp 1").verdict == ""
    assert ask(nft(["jump i"]), "in tcp 1").verdict == ""


def test_every_chain_has_to_let_it_through():
    early = "\tchain early {\n\t\ttype filter hook prerouting priority raw; policy accept;\n\t\ttcp dport 23 drop\n\t\tip saddr 10.0.0.1 drop\n\t}\n"
    wall = nft(["ip saddr 10.0.0.0/8 accept", "ip saddr 9.9.9.9 iifname \"eth0\" accept"], more=early)
    assert ask(wall, "in tcp 23 from 10.0.0.2").verdict == "block" and ask(wall, "in tcp 22 from 10.0.0.2").verdict == "allow"
    a = ask(wall, "in tcp 22")
    assert a.verdict == "" and {w.step for w in a.ways} == {"early", "i"} and "each of them has to" in a.notes[-1]
    assert ask(parse_nft(""), "in tcp 1").verdict == "allow"
    only6 = parse_nft("table ip6 t {\n\tchain i {\n\t\ttype filter hook input priority filter; policy drop;\n\t}\n}\n")
    assert ask(only6, "in tcp 1").verdict == "allow" and ask(only6, "in tcp 1 from ::2").verdict == "block"


def test_words_that_can_be_weighed():
    wall = parse_nft(IPTABLES)
    assert ask(wall, "in tcp 22 from 1.2.3.4").verdict == "allow" and ask(wall, "in tcp 23 from 1.2.3.4").verdict == "block"
    syn = nft(["tcp flags syn / fin,syn,rst,ack tcp dport 22 accept", "tcp flags != syn / fin,syn,rst,ack accept"])
    assert ask(syn, "in tcp 22").verdict == "allow" and ask(syn, "in tcp 23").verdict == "block"
    assert ask(nft(["fib daddr type local tcp dport vmap { 22 : accept, 80 : drop }"]), "in tcp 22").verdict == "allow"


# -------------------------------------------------------------------------- pf
def pf(text, **more):
    return parse_pf(text, "Status: Enabled", **more)


def test_the_last_rule_that_fits():
    assert ask(pf("block drop in all\npass in proto tcp from any to any port = 22\n"), "in tcp 22").verdict == "allow"
    assert ask(pf("pass in proto tcp from any to any port = 22\nblock drop in all\n"), "in tcp 22").verdict == "block"
    assert ask(pf("pass in quick proto tcp from any to any port = 22\nblock drop in all\n"), "in tcp 22").verdict == "allow"
    a = ask(pf("block drop in all\npass in proto tcp from 10.0.0.1 to any\n"), "in tcp 22")
    assert a.verdict == "" and [w.verdict for w in a.ways] == ["allow", "block"]
    assert ask(pf("pass in quick proto tcp from 10.0.0.1 to any\nblock drop in all\n"), "in tcp 22").ways[0].verdict == "allow"
    assert ask(pf("block drop in all\npass on lo0 all no state\n"), "in tcp 22").verdict == "block"
    assert ask(pf(""), "in tcp 22").verdict == "allow"


def test_anchors():
    apple = {"com.apple": 'anchor "250.ApplicationFirewall/*" all\n', "com.apple/250.ApplicationFirewall": STEALTH}
    main = 'anchor "com.apple/*" all\n'
    assert ask(pf(main, anchors=apple), "in ping").verdict == "block" and ask(pf(main, anchors=apple), "in tcp 22").verdict == "allow"
    assert ask(pf(main), "in tcp 22").verdict == ""                     # what's in it wasn't saved
    assert ask(pf(main, anchors={"com.apple": "", "com.apple/x": None}), "in tcp 22").verdict == ""
    inner = {"mine": 'anchor "sub" all\n', "mine/sub": "block drop in proto tcp from any to any port = 22\n"}
    assert ask(pf('anchor "mine" all\n', anchors=inner), "in tcp 22").verdict == "block"
    assert ask(pf(PF.replace("wibble wobble\n", ""), anchors=apple, tables={"bad": "1.2.3.4"}), "in tcp 22 from 1.2.3.4 by en1").verdict == "refuse"


# --------------------------------------------------------------------- Windows
def test_a_block_beats_an_allow():
    wall = windows("Action=Allow|Dir=In|Protocol=6|LPort=445|RA4=LocalSubnet|App=System", "Action=Block|Dir=In|Protocol=6|LPort=445|RA4=192.168.1.66",
                   "Action=Allow|Dir=In|Protocol=6|App=%SystemRoot%\\system32\\svchost.exe|Svc=termservice|LPort=3389")
    assert ask(wall, "in tcp 445 from 192.168.1.5 for System").verdict == "allow"
    assert ask(wall, "in tcp 445 from 192.168.1.66 for System").verdict == "block"
    assert ask(wall, "in tcp 445 from 10.0.0.1 for System").verdict == "block"      # not on this network
    assert ask(wall, "in tcp 445 from 192.168.1.5").ways[0].needs == ("the program is System",)
    c = Connection(dport=3389, program=r"C:\Windows\System32\svchost.exe", services=("TermService",))
    assert decide(wall, c).verdict == "allow"
    c.services = ("Dnscache",)
    assert decide(wall, c).verdict == "block"
    c.services = None
    assert decide(wall, c).ways[0].needs == ("it's for the service termservice",)
    assert ask(wall, "in tcp 1 from 127.0.0.1").verdict == "allow" and ask(wall, "out tcp 1").verdict == "allow"


def test_store_apps():
    wall = windows("Action=Allow|Dir=In|PFN=Kiln.Glaze_ab12|LUOwn=S-1-5-21-7")
    glaze = "in tcp 1 for C:\\Program Files\\WindowsApps\\Kiln.Glaze_1.2.0.0_x64__ab12\\glaze.exe"
    assert ask(wall, glaze).ways[0].needs == ("the user is S-1-5-21-7",)
    assert ask(wall, glaze.replace("__ab12", "__cd34")).verdict == "block" and ask(wall, "in tcp 1 for System").verdict == "block"
    assert ask(wall, "in tcp 1 for C:\\Windows\\SystemApps\\Kiln.Glaze_ab12\\glaze.exe").verdict == ""
    assert ask(wall, "in tcp 1 for C:\\tools\\kiln.exe").ways[0].needs == ("the store app is Kiln.Glaze_ab12", "the user is S-1-5-21-7")
    c = Connection(dport=1, program="C:\\Windows\\System32\\svchost.exe", services=("Dnscache",))
    assert decide(wall, c).verdict == "block"


def test_many_programs_share_a_line():
    rules = [f"Action=Allow|Dir=In|App=C:\\Kilns\\kiln{i}.exe" for i in range(20)]
    wall = windows(*rules, "Action=Allow|Dir=In|App=C:\\s.exe|Svc=one", "Action=Allow|Dir=In|App=C:\\s.exe|Svc=two",
                   "Action=Allow|Dir=In|PFN=Kiln.A_x", "Action=Allow|Dir=In|PFN=Kiln.B_x|LUOwn=S-1", "Action=Allow|Dir=In|App=C:\\s.exe|TTK=Proximity|Name=Near",
                   "Action=Block|Dir=In|App=C:\\bad.exe")
    a = ask(wall, "in tcp 1")
    assert len(a.ways) == 27 and [v for v, _ in a.outline()] == ["block", "allow", "allow", "allow", "allow", "block"]
    text = [t for _, t in a.outline()]
    assert text[0] == "blocked if the program is C:\\bad.exe"
    assert text[1].startswith("let through if the program is one with a rule of its own: kiln0.exe, kiln1.exe") and text[1].endswith("kiln11.exe and 8 more")
    assert text[2].endswith("the Windows service is one with a rule of its own: one, two") and text[3].endswith(": Kiln.A, Kiln.B")
    assert text[4] == "let through if the program is C:\\s.exe, and it's traffic for nearby devices found by a tap (Near)" and "No rule decides" in text[5]
    assert [t for _, t in a.outline(4)][2:] == ["and 3 more ways, which --format json has", text[5]]
    assert ask(wall, "in tcp 1 for C:\\bad.exe").outline() == []
    a = ask(windows(*rules[:2], on=None), "in tcp 1")                    # the kind of network isn't known
    assert a.outline()[0][1] == "let through if it's on a domain network, and the program is one with a rule of its own: kiln0.exe, kiln1.exe"
    assert ask(parse_alf(ALF), "in tcp 1").outline()[0][1] == "let through if the program is /usr/libexec/remoted"


def test_kinds_of_network():
    rule = "Action=Allow|Dir=In|Protocol=6|LPort=22|Profile=Private"
    assert ask(windows(rule), "in tcp 22").verdict == "allow" and ask(windows(rule), "in tcp 22 on public").verdict == "block"
    a = ask(windows(rule, on=None), "in tcp 22")
    assert a.verdict == "" and any("it's on a private network" in w.needs for w in a.ways)
    assert ask(windows(rule, on=None), "in tcp 23").verdict == "block"
    assert ask(windows(rule, DoNotAllowExceptions=1), "in tcp 22").verdict == "block"
    assert ask(windows(EnableFirewall=0), "in tcp 22").verdict == "allow"
    assert ask(windows(rule, AllowLocalPolicyMerge=0), "in tcp 22").verdict == "block"
    assert ask(windows(rule.replace("Private", "Private|New9=x")), "in tcp 22").ways[0].needs == ("“New9=x”",)
    assert ask(parse_windows(parse_reg(REG), ["private"]), "in tcp 3389").verdict == "block"      # that rule is turned off


# ------------------------------------------------------- macOS's application firewall
def test_by_program():
    wall = parse_alf(ALF)
    for text, verdict in (("in tcp 1 for smbd", "block"), ("in tcp 1 for /usr/libexec/remoted", "allow"), ("in tcp 1 for /opt/x/tool", "ask"),
                          ("in tcp 1 for /usr/libexec/other", "allow"), ("in tcp 1 for /Applications/Some Browser.app/Contents/MacOS/Some Browser", "block"),
                          ("in tcp 1", ""), ("out tcp 1", "allow"), ("in ping", "block"), ("in tcp 1 from ::1", "allow")):
        assert ask(wall, text).verdict == verdict, text
    shut = parse_alf({**ALF, "getblockall": "Block all ENABLED!"})
    assert ask(shut, "in tcp 1 for /usr/libexec/remoted").verdict == "block"
    off = parse_alf({**ALF, "getglobalstate": "Firewall is disabled. (State = 0)"})
    assert ask(off, "in tcp 1 for smbd").verdict == "allow"


# ------------------------------------------------------------------ all together
def test_every_firewall_has_to_let_it_through():
    locked = Firewall("pf", "pf", problem="needs sudo")
    alf = parse_alf(ALF)
    assert decide_all([alf, locked], parse_connection("in tcp 1 for smbd"))[0] == "block"
    verdict, answers, _ = decide_all([alf, locked], parse_connection("in tcp 1 for /usr/libexec/remoted"))
    assert verdict == "" and "needs sudo" in answers[1].text
    assert overall([Answer("a", "allow"), Answer("b", "ask")]) == "ask" and overall([Answer("a", "allow")]) == "allow"


def test_filling_in_the_program():
    ports = [Listening("tcp", "0.0.0.0", 8000, 7, "smbd"), Listening("tcp", "127.0.0.1", 9000, 8, "remoted")]
    here = Here((), ports, lambda pid: {7: ("/usr/sbin/smbd", None), 8: ("", None)}[pid])
    verdict, _, notes = decide_all([parse_alf(ALF)], parse_connection("in tcp 8000 from 10.0.0.1"), here)
    assert verdict == "block" and "/usr/sbin/smbd is listening there" in notes[0]
    verdict, _, notes = decide_all([parse_alf(ALF)], parse_connection("in tcp 9000 from 10.0.0.1"), here)
    assert verdict == "allow" and "only listens to this computer" in notes[0]
    assert "No program was seen listening" in decide_all([parse_alf(ALF)], parse_connection("in tcp 7 from 10.0.0.1"), here)[2][0]


def test_one_rule():
    wall = parse_nft(NFT)
    assert fits(wall, wall.rules[6], parse_connection("in tcp 22 from 203.0.113.9"))[0] is True
    assert fits(wall, wall.rules[6], parse_connection("in tcp 22")) == (None, ("it's from @office",))


def test_the_command(tmp_path, capsys):
    from hearthglyph.__main__ import main
    path = tmp_path / "rules.nft"
    path.write_text(NFT, encoding="utf-8")
    for text, code in (("in tcp 22 from 203.0.113.9", 0), ("in tcp 22 from 8.8.8.8", 1), ("in tcp 22", 3)):
        assert main(["firewall", str(path), "--allowed", text]) == code
    out = capsys.readouterr().out
    assert "Yes, it would be let through. allow in IPv4 tcp from @office" in out and "  - let through if it's from @office" in out
    main(["firewall", str(path), "--allowed", "in tcp 22", "--format", "json"])
    assert json.loads(capsys.readouterr().out)["answers"][0]["ways"][1]["verdict"] == "refuse"
    with pytest.raises(SystemExit):
        main(["firewall", str(path), "--allowed", "in tcp nonsense"])


def test_the_screen():
    sc = FirewallScene(reader=lambda: [parse_nft(NFT)], about=lambda: HOME)
    app = App(sc, headless=(110, 24))
    app.step()
    assert app.wait_until(lambda: sc.view is not None, 3)
    app.feed("t")
    app.step()
    ask = app.scene
    assert isinstance(ask, AllowedScene) and app.wait_until(lambda: ask.here is not None, 3)
    assert "someone connecting to this computer" in app.step()
    app.feed(*"in tcp 22 from 203.0.113.9")
    assert "Yes, it would be let through." in app.step()
    app.feed("ctrl+u", *"in tcp 22")
    shot = app.step()
    assert "It depends." in shot and "if it's from @office" in shot
    app.feed("ctrl+u", *"in tcp 2x")
    assert "isn't a port" in app.step()
    app.feed("escape")
    app.step()
    assert app.scene is sc
