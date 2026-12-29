"""Rule files: reading them, asking them, writing them out for each system, and holding them up against what's there now."""
import ipaddress
import json
import random
import shutil
import subprocess
import sys

import pytest

from hearthglyph.bench.allowed import Here, decide, parse_connection
from hearthglyph.bench.audit import audit
from hearthglyph.bench.firewall import FirewallError, parse_alf, parse_nft, parse_pf, parse_windows, read_text
from hearthglyph.bench.rulefile import SYSTEMS, compare, parse_rules, translate

NETS = [ipaddress.ip_network("192.168.1.0/24")]
HERE = Here(tuple(NETS))
TOP = "default in block\ndefault out allow\n"
HOME = '''# a comment
default in block
default out allow
office = 192.168.1.0/24, 10.0.0.5, fe80::/10
web = 80, 443
allow in tcp ssh from office as "sign in # one"   # and another
allow in tcp web, 8000-8010 from local
allow in ping
refuse in udp from 10.0.0.1-10.0.0.9
block out udp 53 to 8.8.8.8, 2001:db8::1
allow in tcp, udp 53 by en0
[windows]
allow in tcp 3389 from local on private
allow in tcp for "C:\\Tools\\kiln's.exe" as "it\u2018s"
[macos]
block in for "/opt/x y"
[linux, mac]
allow in tcp 25 from any on public
'''


def ask(text, question, system="linux"):
    return decide(parse_rules(text).firewall(system), parse_connection(question), HERE).verdict


def out(text, system, networks=NETS):
    return translate(parse_rules(TOP + text), system, networks)


# ----------------------------------------------------------------------- reading
def test_reading_a_file():
    f = parse_rules(HOME)
    assert [r.text for r in f.on("mac")] == [
        "allow in tcp from 192.168.1.0/24,10.0.0.5,fe80::/10 to port 22", "allow in tcp from LocalSubnet to port 80,443,8000-8010", "allow in icmp,icmp6 type echo-request",
        "refuse in udp from 10.0.0.1-10.0.0.9", "block out udp to 8.8.8.8,2001:db8::1 port 53", "allow in tcp,udp to port 53 came by en0", "block in for /opt/x y",
        "allow in tcp to port 25 on public networks"]
    assert f.rules[0].name == "sign in # one" and len(f.on("windows")) == 8 and f.defaults == {"in": "block", "out": "allow"}
    wall = f.firewall("windows")
    assert wall.notes == ["not shown: 2 for other systems"] and wall.summary == "what no rule names is, coming in, blocked; going out, allowed"
    assert parse_rules("later = 22\n" + TOP + "allow in tcp soon\nsoon = later, 23").rules[0].dport == ("22", "23")      # names of names, given anywhere
    assert parse_rules("[mac]\n[all]\n" + TOP).defaults and parse_rules(TOP + "allow in\tTCP 22 From ANY").rules[0].source == ()


@pytest.mark.parametrize("line, says", [
    ("alow in tcp 22", "Did you mean allow?"), ("allow tcp 22", "after allow comes in or out"), ("allow in 22", "a port needs tcp or udp before it: tcp 22"),
    ("allow in tcp sssh", "Did you mean ssh?"), ("allow in tcp 70000", "from 1 to 65535"), ("allow in tcp 9-1", "isn't a port"), ("allow in tcp \u0662\u0662", "isn't a port"),
    ("allow in tcp 22 from 10.0.0.5/24", "write 10.0.0.0/24 for the network, or 10.0.0.5"), ("allow in tcp 22 from offfice", "Did you mean office?"),
    ("allow in tcp 22 from 10.0.0.9-10.0.0.1", "the lower address comes first"), ("allow in tcp 22 from 1.2.3.4 from 1.2.3.5", "from has been given already"),
    ("allow in tcp 22 on wifi", "private, public or domain"), ("allow in tcp 80,, 81", "a comma too many"), ("allow in tcp 80,", "nothing after the last comma"),
    ("allow in tcp 22 from", "nothing after from"), ("allow in for", "nothing after for"), ("allow in tcp 1 udp 2", "write tcp, udp for both"), ("allow in tcp 1 to", "nothing after to"),
    ("allow in \"x\"", "comes after as"), ("allow in for \"x", "a quote isn't closed"), ("[bsd]", "isn't a system"), ("default in", "a default is like"),
    ("default in allow", "has been given already"), ("[mac]\ndefault out block", "a default is"), ("tcp = 1", "can't be used as a name"), ("office = 1", "has been given already"),
    ("mix = 80, 10.0.0.1", "all addresses or all ports"), ("loop = loop", "all addresses or all ports"), ("gap = 1,,2", "is missing something"), ("allow in by a;b", "can't be an interface"),
    ("allow in tcp 22 from web", "isn't an address")])
def test_faults_are_explained_with_their_line(line, says):
    with pytest.raises(FirewallError) as e:
        parse_rules(TOP + "office = 10.0.0.0/8\nweb = 80\n" + line)
    assert says in e.value.message and f"line {5 + line.count(chr(10))}: " in e.value.message


def test_the_file_in_the_docs():
    from pathlib import Path
    text = (Path(__file__).parent.parent / "docs" / "CAPABILITIES.md").read_text(encoding="utf-8")
    rules = parse_rules(text.split("```text\n# home.rules\n")[1].split("```")[0])
    assert len(rules.on("windows")) == 6 and not translate(rules, "windows").left_out and not translate(rules, "mac", NETS).left_out


def test_all_the_faults_at_once():
    with pytest.raises(FirewallError, match="line 1: .*line 2: .*default in block.*default out allow"):
        parse_rules("nonsense\nmore nonsense")
    with pytest.raises(FirewallError, match="and 12 more"):
        parse_rules(TOP + "nonsense\n" * 20)


# ------------------------------------------------------------------------ asking
def test_asking_a_file():
    text = TOP + "allow in tcp 22 from local\nblock in tcp 22 from 192.168.1.66\nrefuse in tcp 23\nallow in udp 53 on private\nallow in ping\nblock out for \"C:\\k.exe\"\n[mac]\nallow in tcp 99"
    for question, verdict in (("in tcp 22 from 192.168.1.5", "allow"), ("in tcp 22 from 192.168.1.66", "block"), ("in tcp 22 from 8.8.8.8", "block"), ("in tcp 23 from 8.8.8.8", "refuse"),
                              ("in udp 53 on private", "allow"), ("in udp 53 on public", "block"), ("in udp 53", ""), ("in ping from fe80::1", "allow"), ("out tcp 1", ""),
                              ("in tcp 1 from 127.0.0.1", "allow"), ("in tcp 99", "block")):
        assert ask(text, question) == verdict, question
    assert ask(text, "in tcp 99", "mac") == "allow" and ask("default in refuse\ndefault out allow", "in tcp 1") == "refuse"


def test_it_reads_like_any_other_firewall():
    (wall,) = read_text(TOP + "allow in tcp 6379\nallow in tcp 80\nblock in tcp 70-90")
    assert wall.kind == "rules" and [(f.severity, f.name) for f in audit([wall]).findings] == [("high", "open-port"), ("low", "never-used")]
    assert audit([wall]).findings[0].fix.startswith("Say who may connect: from local")
    assert [f.name for f in audit(read_text("default in allow\ndefault out allow")).findings] == ["lets-all-in"]


# ------------------------------------------------------------------- writing it out
def test_for_windows():
    got = translate(parse_rules(HOME), "windows")
    (title, text), = got.parts
    lines = text.splitlines()
    group = "New-NetFirewallRule -Group 'hearthglyph' -DisplayName "
    assert "PowerShell" in title and not got.left_out and lines[0] == (
        group + "'sign in # one' -Direction Inbound -Action Allow -RemoteAddress '192.168.1.0/24','10.0.0.5','fe80::/10' -Protocol TCP -LocalPort '22'")
    assert lines[1].endswith("-RemoteAddress 'LocalSubnet' -Protocol TCP -LocalPort '80','443','8000-8010'")
    assert [x.split("-Protocol ")[1] for x in lines[2:4]] == ["ICMPv4 -IcmpType 8", "ICMPv6 -IcmpType 128"]
    assert "-Action Block" in lines[4] and any("can't refuse" in n for n in got.notes)
    assert lines[5].endswith("-Direction Outbound -Action Block -RemoteAddress '8.8.8.8','2001:db8::1' -Protocol UDP -RemotePort '53'")
    assert "-InterfaceAlias 'en0' -Protocol TCP" in lines[6] and "-InterfaceAlias 'en0' -Protocol UDP" in lines[7] and "-Profile Private" in lines[8]
    assert lines[9] == group + "'it\u2018\u2018s' -Direction Inbound -Action Allow -Program 'C:\\Tools\\kiln''s.exe' -Protocol TCP"
    assert lines[-1].endswith("-DefaultInboundAction Block -DefaultOutboundAction Allow")
    assert "ICMPv6" not in out("allow in ping from 10.0.0.1", "windows").parts[0][1]
    assert "whole path" in out("allow in for kiln.exe", "windows").left_out[0][1]


def test_for_linux_and_the_mac():
    linux = translate(parse_rules(HOME), "linux", NETS)
    text = linux.parts[0][1]
    assert text.startswith("table inet hearthglyph\ndelete table inet hearthglyph\n") and "policy drop;" in text and "ct state established,related accept" in text
    assert 'ip saddr { 10.0.0.5, 192.168.1.0/24 } tcp dport 22 accept comment "sign in # one"' in text and "tcp dport { 80, 443, 8000-8010 } accept" in text
    assert 'iifname "en0" meta l4proto { tcp, udp } th dport 53 accept' in text and [why for _, why in linux.left_out] == [
        "only Windows has private and public networks. Say from local, or by and the interface, for nftables"]
    assert "reject with tcp reset" in out("refuse in", "linux").parts[0][1]
    mac = translate(parse_rules(HOME), "mac", NETS)
    pf, programs = (text for _, text in mac.parts)
    assert 'pass in quick inet proto tcp from { 10.0.0.5, 192.168.1.0/24 } to any port 22 keep state label "sign in # one"' in pf and "port { 80, 443, 8000:8010 }" in pf
    assert pf.index("block return in quick inet proto udp") < pf.index("pass in quick inet proto tcp") < pf.index("block drop in quick all\n")
    assert programs == "/usr/libexec/ApplicationFirewall/socketfilterfw --add '/opt/x y'\n/usr/libexec/ApplicationFirewall/socketfilterfw --blockapp '/opt/x y'\n"


@pytest.mark.parametrize("line, system, why", [
    ("allow in tcp 1 from local", "linux", "which networks are local"), ("allow in tcp 1 from fe80::1 to 10.0.0.1", "mac", "never fits"), ("allow in for /x", "linux", "which program"),
    ("allow in for /x", "mac", "default in block"), ("block out for /x", "mac", "what a program sends"), ("block in tcp 1 for /x", "mac", "without ports or addresses"),
    ("block in for x", "mac", "whole path"), ("allow in by \"Wi-Fi 2\"", "mac", "can't be an interface"), ("allow in by averyverylongname", "linux", "can't be an interface")])
def test_what_a_system_cant_keep_to_is_left_out_and_said(line, system, why):
    got = out(line, system, None)
    assert len(got.left_out) == 1 and why in got.left_out[0][1]
    with pytest.raises(FirewallError):
        translate(parse_rules(TOP), "amiga")


def test_a_program_on_a_mac_that_lets_things_in():
    got = translate(parse_rules("default in allow\ndefault out allow\nallow in for \"/opt/it's\""), "mac", NETS)
    assert "--unblockapp '/opt/it'\\''s'" in got.parts[1][1] and "pass in quick all keep state" in got.parts[0][1]


def test_what_is_written_means_the_same():
    """Files made at random: the file, and what it's written out as for Linux and the Mac, give the same answers. nft reads them too, where there is one."""
    rnd = random.Random(24)
    nets = [*NETS, ipaddress.ip_network("fd00::/64")]
    here = Here(tuple(nets))
    pool = ["10.0.0.2", "10.0.0.0/27", "10.0.0.5-10.0.0.45", "fd00::2", "fd00::/64", "local", "office", "any", "fd00::3-fd00::a"]
    asks = [parse_connection(f"in {p} {n} from {a} to {'fd00::1' if ':' in a else '10.0.0.1'}") for p in ("tcp", "udp") for n in (22, 80, 450)
            for a in ("10.0.0.2", "10.0.0.40", "192.168.1.9", "8.8.8.8", "fd00::2", "fd00::9")]
    asks += [parse_connection("in ping from 10.0.0.2 to 10.0.0.1"), parse_connection("in ping from fd00::2 to fd00::1")]
    for turn in range(60):
        lines = [f"default in {rnd.choice(['block', 'allow', 'refuse'])}", "default out allow", "web = 80, 443", "office = 10.0.0.9, fd00::9"]
        for _ in range(rnd.randint(1, 6)):
            words = [rnd.choice(["allow", "allow", "block", "refuse"]), "in", rnd.choice(["tcp", "udp", "tcp, udp", "ping", ""])]
            if words[2] not in ("", "ping"):
                words.append(rnd.choice(["", "22", "web", "1-100, 50-90", "443-9000, 80"]))
            words += ["from " + ", ".join(rnd.sample(pool, rnd.randint(1, 3)))] if rnd.random() < 0.6 else []
            words += ["to " + rnd.choice(["10.0.0.1", "fd00::1"])] if rnd.random() < 0.15 else []
            lines.append(" ".join(words) + ' as "caf\u00e9"')
        rules = parse_rules("\n".join(lines))
        written = [translate(rules, s, nets).parts[0][1] for s in ("linux", "mac")]
        walls = [rules.firewall("linux"), parse_nft(written[0].split("\n", 2)[2]), parse_pf(written[1])]
        if turn < 3 and sys.platform.startswith("linux") and shutil.which("nft"):
            done = subprocess.run(["nft", "-c", "-f", "-"], input=written[0], capture_output=True, text=True, encoding="utf-8")
            assert done.returncode == 0 or "permitted" in done.stderr or "supported" in done.stderr, done.stderr + written[0]
        for c in asks:
            said = [decide(w, c, here).verdict for w in walls]
            assert len(set(said)) == 1 and said[0], (said, c.text, lines, written)


# ------------------------------------------------------------- against what's there now
def test_what_would_change():
    key = r"system\currentcontrolset\services\sharedaccess\parameters\firewallpolicy\firewallrules"
    now = parse_windows({key: {str(i): "v2.33|Active=TRUE|" + r + "|" for i, r in enumerate([
        "Action=Allow|Dir=In|Protocol=6|LPort=445|App=System|Name=Sharing", "Action=Allow|Dir=In|Protocol=6|LPort=80|App=C:\\web.exe", "Action=Allow|Dir=In|Protocol=58|ICMP6=134:*",
        "Action=Allow|Dir=In|Protocol=6|LPort=7|Profile=Domain", "Action=Allow|Dir=In|Protocol=6|LPort=8|TTK=UPnP"])}}, ["private"])
    found, same = compare(parse_rules(TOP + "allow in tcp 80\nallow in tcp 22 from local\nblock out udp 53 to 8.8.8.8\n[mac]\nallow in tcp 9"), [now], HERE, "windows")
    kinds = {k: [d.text for d in found if d.kind == k] for k in ("opens", "closes", "unsure")}
    assert kinds["opens"] == ["coming in TCP from 192.168.1.254 to port 22: blocked now, let through by the file  (the file: allow in tcp 22 from local)"]
    assert kinds["closes"][1] == "coming in TCP from 1.2.3.4 to port 445 for System: let through now, blocked by the file  (now: Sharing)" and len(kinds["closes"]) == 2
    assert len(kinds["unsure"]) == 1 and "port 80: it depends now" in kinds["unsure"][0] and same >= 3
    assert found[0].to_dict()["in_the_file"] is True
    with pytest.raises(FirewallError, match="couldn't be read"):
        compare(parse_rules(TOP), [parse_windows({})])


def test_nothing_changes_if_its_there_already():
    rules = parse_rules(TOP + "allow in tcp 22, 80 from local\nblock in tcp 23\nallow in ping\nblock out tcp 25")
    there = parse_nft(translate(rules, "linux", NETS).parts[0][1].split("\n", 2)[2])
    found, same = compare(rules, [there], HERE, "linux")
    assert not found and same >= 6
    assert compare(rules, [parse_alf({"getglobalstate": "Firewall is disabled. (State = 0)"})], HERE, "mac")[0]


# ------------------------------------------------------------------------ the command
def test_the_command(tmp_path, capsys, monkeypatch):
    from hearthglyph.__main__ import main
    path = tmp_path / "home.rules"
    path.write_text(HOME, encoding="utf-8")
    assert main(["firewall", str(path), "--for", "windows"]) == 0
    assert "Nothing has been changed." in capsys.readouterr().out
    assert main(["firewall", str(path), "--for", "linux"]) == 1
    assert "# LEFT OUT: allow in tcp 25 from any on public\n#   only Windows has" in capsys.readouterr().out
    main(["firewall", str(path), "--for", "mac", "--format", "json"])
    assert json.loads(capsys.readouterr().out)["system"] == "mac" and set(SYSTEMS) == {"windows", "mac", "linux"}
    assert main(["firewall", str(path), "--format", "text"]) == 0
    for system, code in (("linux", 0), ("windows", 0), ("mac", 3)):        # the file stops one program on a Mac, so there it depends on which
        monkeypatch.setattr("hearthglyph.bench.rulefile.this_system", lambda system=system: system)
        capsys.readouterr()
        assert main(["firewall", str(path), "--allowed", "in tcp 22 from 10.0.0.5"]) == code
        text = capsys.readouterr().out
        assert text.count("/opt/x y") == (1 if system == "mac" else 0) and "on a private network" not in text        # said once, not for each kind of network
    monkeypatch.setattr("hearthglyph.bench.rulefile.this_system", lambda: "linux")
    monkeypatch.setattr("hearthglyph.bench.firewall.read_firewalls", lambda: [parse_nft("")])
    capsys.readouterr()
    assert main(["firewall", str(path), "--changes"]) == 1
    text = capsys.readouterr().out
    assert "Nothing is changed." in text and "The file stops, and it's let through now" in text
    main(["firewall", str(path), "--changes", "--format", "json"])
    assert json.loads(capsys.readouterr().out)["different"]
    other = tmp_path / "pf.txt"
    other.write_text("block drop in all\n", encoding="utf-8")
    for args in ([str(other), "--for", "mac"], ["--for", "mac"], ["--changes"], [str(path), "--for", "mac", "--audit"], [str(path), "--for", "mac", "--format", "csv"]):
        with pytest.raises(SystemExit):
            main(["firewall", *args])
