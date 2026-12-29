"""The firewall workbench: rules read from nftables, pf, macOS's application firewall and Windows, the screens and the command."""
import csv
import io
import json
import re
import shutil
import subprocess
import sys

import pytest

from hearthglyph.bench import firewall
from hearthglyph.bench.firewall import (ACTIONS, FirewallError, parse_alf, parse_nft, parse_pf, parse_reg, parse_windows, read_file,
                                        read_firewalls, read_text)
from hearthglyph.bench.firewall_ui import FirewallScene, RuleScene
from hearthglyph.term import App

# What nft 1.0.9 printed for a real set of rules
NFT = '''table inet filter { # handle 1
	set office { # handle 5
		type ipv4_addr
		flags interval
		elements = { 198.51.100.7, 203.0.113.0/24,
			     192.0.2.1 timeout 1h expires 59m }
	}

	chain input { # handle 1
		type filter hook input priority filter; policy drop;
		ct state vmap { invalid : drop, established : accept, related : accept } # handle 8
		iifname "lo" accept # handle 9
		ip protocol icmp icmp type { destination-unreachable, echo-request } limit rate 10/second burst 5 packets accept # handle 11
		meta l4proto ipv6-icmp accept # handle 12
		ip saddr @office tcp dport { 22, 8000-8010 } counter packets 0 bytes 0 accept comment "office ssh" # handle 14
		udp dport != 53 ip saddr != 10.0.0.0/8 log prefix "odd " drop # handle 16
		meta l4proto { tcp, udp } th dport 53 jump dns # handle 18
		tcp dport < 1024 reject with tcp reset # handle 19
		tcp flags syn / fin,syn,rst,ack add @bad { ip saddr } # handle 20
		ip saddr 10.0.0.5-10.0.0.9 iifname != "eth0" return # handle 22
		tcp dport vmap { 80 : accept, 81 : jump dns } # handle 24
	}

	chain dns { # handle 2
		ip saddr 192.168.0.0/16 accept # handle 25
		ip6 saddr fe80::/10 udp dport 5353 accept # handle 26
	}

	chain output { # handle 4
		type filter hook output priority filter + 10; policy accept;
		oifname "wg*" ip daddr 10.8.0.0/24 drop # handle 27
	}
}
table ip nat { # handle 2
	chain post { # handle 1
		type nat hook postrouting priority srcnat; policy accept;
		oifname "eth0" masquerade # handle 2
	}
}
'''
# What it printed for rules made with iptables, as ufw does
IPTABLES = '''# Warning: table ip filter is managed by iptables-nft, do not touch!
table ip filter {
	chain INPUT {
		type filter hook input priority filter; policy drop;
		ct state related,established counter packets 0 bytes 0 accept
		ip protocol tcp tcp dport { 22, 80 }  counter packets 0 bytes 0 accept
		fib daddr type broadcast counter packets 0 bytes 0 drop
		xt match "string" counter packets 0 bytes 0 drop
		tcp flags != syn / fin,syn,rst,ack ct state new counter packets 0 bytes 0 drop
	}
}
'''
PF = '''scrub-anchor "com.apple/*" all fragment reassemble
anchor "com.apple/*" all
block drop in log all
block return in quick on ! en0 inet proto tcp from <bad:3> to any port = ssh
pass out all flags S/SA keep state
pass in quick on en0 inet proto tcp from 192.168.1.0/24 to any port 8000:8010 flags S/SA keep state (max-src-conn 10) label "dev box"
pass in proto udp from any port = 53 to ! 10.0.0.1 port >= 1024 user = 501 keep state
pass on lo0 all no state
pass in inet proto tcp from 10.0.0.1 - 10.0.0.9 to (en0) port 1 >< 5
pass in proto tcp from any to any port < 1024 flags S/SA keep state
wibble wobble
'''
STEALTH = "block drop in inet proto icmp all icmp-type echoreq\n"
ALF = {"getglobalstate": "Firewall is enabled. (State = 1)", "getblockall": "Firewall has block all state set to disabled.",
       "getstealthmode": "Firewall stealth mode is on",
       "getallowsigned": "Automatically allow built-in signed software ENABLED.\nAutomatically allow downloaded signed software DISABLED.",
       "listapps": "Total number of apps = 3 \n1 : /usr/libexec/remoted \n             (Allow incoming connections) \n"
                   "2 : /Applications/Some Browser.app ( Block incoming connections )\nsmbd (state: 4)\n"}
REG = r'''Windows Registry Editor Version 5.00

[HKEY_LOCAL_MACHINE\SYSTEM\ControlSet001\Services\SharedAccess\Parameters\FirewallPolicy\StandardProfile]
"EnableFirewall"=dword:00000001
"DisableNotifications"=dword:00000000

[HKEY_LOCAL_MACHINE\SYSTEM\ControlSet001\Services\SharedAccess\Parameters\FirewallPolicy\PublicProfile]
"EnableFirewall"=dword:00000000

[HKEY_LOCAL_MACHINE\SYSTEM\ControlSet001\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules]
"RemoteDesktop-UserMode-In-TCP"="v2.31|Action=Allow|Active=FALSE|Dir=In|Protocol=6|LPort=3389|App=%SystemRoot%\\system32\\svchost.exe|Svc=termservice|Name=@FirewallAPI.dll,-28775|EmbedCtxt=@FirewallAPI.dll,-28752|"
"{A}"="v2.31|Action=Block|Active=TRUE|Dir=Out|Protocol=17|Profile=Private|Profile=Public|RPort2_10=100-200|RPort=53|RA4=192.168.0.0/255.255.0.0|RA4=LocalSubnet|RA6=fe80::/64|App=C:\\x\\y.exe|Name=No DNS|LUOwn=S-1-5|New9=x|"
"{B}"="v2.31|Action=Allow|Active=TRUE|Dir=In|Protocol=1|ICMP4=8:*|LA4=10.0.0.5-10.0.0.5|Name=Ping|Edge=TRUE|"

[HKEY_LOCAL_MACHINE\SYSTEM\ControlSet001\Services\SharedAccess\Parameters\FirewallPolicy\RestrictedServices\AppIso\FirewallRules]
"{C}"="v2.31|Action=Allow|Active=TRUE|Dir=In|Name=hidden|"
'''


def said(wall, **what):
    """The rules' plain words."""
    return [r.text for r in wall.rules if all(getattr(r, k) == v for k, v in what.items())]


# -------------------------------------------------------------------- nftables
def test_nftables():
    wall = parse_nft(NFT)
    assert said(wall) == [
        "block in when invalid", "allow in when established", "allow in when related", "allow in came by lo",
        "allow in icmp type destination-unreachable,echo-request only if: limit rate 10/second burst 5 packets", "allow in icmp6",
        "allow in IPv4 tcp from @office to port 22,8000-8010", "block in IPv4 udp from not 10.0.0.0/8 to port not 53",
        "jump dns in tcp,udp to port 53", "refuse in tcp to port 0-1023", "note in only if: tcp flags syn / fin, syn, rst, ack",
        "return in IPv4 from 10.0.0.5-10.0.0.9 came by not eth0", "allow in tcp to port 80", "jump dns in tcp to port 81",
        "allow IPv4 from 192.168.0.0/16", "allow IPv6 udp from fe80::/10 to port 5353", "block out IPv4 to 10.8.0.0/24 leaves by wg*"]
    assert wall.on and [wall.default(w) for w in ("in", "out", "forward")] == ["block", "allow", "allow"]
    office = wall.rules[6]
    assert office.name == "office ssh" and office.raw.endswith('comment "office ssh"') and "handle" not in office.raw
    assert wall.members("@office", "inet filter") == ("198.51.100.7", "203.0.113.0/24", "192.0.2.1") and wall.members("@no", "inet filter") is None
    assert [(c.name, c.direction, c.default, c.priority) for c in wall.chains] == [("input", "in", "block", 0), ("dns", "", "", 0), ("output", "out", "allow", 10)]
    assert wall.notes == ["1 rule that changes addresses (NAT) isn't listed"]


def test_what_cant_be_placed_is_kept_as_words():
    wall = parse_nft(IPTABLES)
    assert said(wall) == ["allow in IPv4 when related,established", "allow in IPv4 tcp to port 22,80", "block in IPv4 only if: fib daddr type broadcast",
                          'block in IPv4 only if: xt match "string"', "block in IPv4 when new only if: tcp flags != syn / fin, syn, rst, ack"]
    assert any("couldn't show in full" in n for n in wall.notes)

    def one(rule):
        return parse_nft("table inet t {\n\tchain c {\n\t\ttype filter hook input priority 0; policy accept;\n\t\t" + rule + "\n\t}\n}\n").rules
    for rule in ("ip saddr . tcp dport { 10.0.0.1 . 22 } accept", "ip saddr 10.0.0.0/8 ip saddr != 10.0.0.1 accept", "meta mark 0x1 accept",
                 "ct state & (established | related) != 0x0 accept", "udp dport 53 tcp dport 22 accept", "tcp dport @th,16,16 22 accept",
                 "ether saddr 00:11:22:33:44:55 ip saddr 10.0.0.1 accept"):
        (r,) = one(rule)
        assert r.action == "allow" and r.also, rule                    # never looks wider than it is
    # what follows a part like that is still read
    assert [r.text for r in one("fib daddr type local tcp dport vmap { 22 : accept, 80 : drop }")] == [
        "allow in tcp to port 22 only if: fib daddr type local", "block in tcp to port 80 only if: fib daddr type local"]
    assert one("limit rate over 10 mbytes/second burst 5 kbytes tcp dport 22 drop")[0].dport == ("22",)
    assert one("ether saddr 00:11:22:33:44:55 tcp dport 22 drop")[0].dport == ("22",)
    (r,) = one("ip saddr . tcp dport vmap { 10.0.0.1 . 22 : accept }")
    assert r.action == "unread"                                        # not taken for one that only counts
    (r,) = one("tcp dport vmap @ports")
    assert r.action == "unread" and r.also
    assert not parse_nft("").on and parse_nft("").default("in") == "allow"


@pytest.mark.parametrize("text", ["table inet f { chain x { accept; } }\n", "table ip x {\n chain y { tcp dport 1 accept; }\n}\n",
                                  "table ip x {\n chain y {\n tcp dport 1 accept; tcp dport 2 drop\n }\n}\n"])
def test_a_file_written_by_hand_is_refused(text):
    with pytest.raises(FirewallError, match="parts could be missed"):
        read_text(text)


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("nft") or not shutil.which("unshare"), reason="needs nft on Linux")
def test_real_nftables():
    done = subprocess.run(["unshare", "-n", "sh", "-c", "nft add table inet t && nft 'add chain inet t c { type filter hook input priority 0; policy drop; }' "
                           "&& nft add rule inet t c tcp dport 22 accept && nft -a list ruleset"], capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        pytest.skip("not allowed to make a network of its own")
    wall = parse_nft(done.stdout)
    assert said(wall) == ["allow in tcp to port 22"] and wall.default("in") == "block"


# -------------------------------------------------------------------------- pf
def test_pf():
    wall = parse_pf(PF, "Status: Enabled for 0 days 00:01:02", {"com.apple/250.ApplicationFirewall": STEALTH}, {"bad": "  1.2.3.4\n  5.6.7.0/24\n"})
    assert said(wall) == [
        "jump com.apple/* in or out", "block in", "refuse in IPv4 tcp from @bad to port 22 came by not en0", "allow out",
        "allow in IPv4 tcp from 192.168.1.0/24 to port 8000-8010 came by en0 only if: (max-src-conn 10)",
        "allow in udp from port 53 to not 10.0.0.1 port 1024-65535 only if: user = 501", "allow in or out only if: on lo0",
        "allow in IPv4 tcp from 10.0.0.1-10.0.0.9 to (en0) port 2-4", "allow in tcp to port 0-1023", "couldn't read: wibble wobble",
        "block in IPv4 icmp type echoreq"]
    assert [r.quick for r in wall.rules[:4]] == [False, False, True, False] and wall.rules[4].name == "dev box"
    assert wall.on and wall.default("in") == "allow" and wall.order == "last" and wall.members("@bad") == ("1.2.3.4", "5.6.7.0/24")
    assert parse_pf("", "Status: Disabled").on is False


# ------------------------------------------------------- macOS's application firewall
def test_the_application_firewall():
    wall = parse_alf(ALF)
    assert said(wall) == ["allow in for /usr/libexec/remoted", "block in for /Applications/Some Browser.app", "block in for smbd"]
    assert wall.on and wall.default("in") == "ask" and wall.default("out") == "allow"
    assert list(wall.settings.values()) == ["off", "on", "on", "off"]
    off = parse_alf({**ALF, "getglobalstate": "Firewall is disabled. (State = 0)"})
    assert off.on is False and off.default("in") == "allow" and "off" in off.summary
    shut = parse_alf({**ALF, "getblockall": "Block all ENABLED!"})
    assert shut.default("in") == "block" and any("whatever the list allows" in n for n in shut.notes)
    odd = parse_alf({"getglobalstate": "what?", "listapps": "x (state: 9)"})
    assert odd.on is None and odd.problem and odd.rules[0].action == "unread"


# --------------------------------------------------------------------- Windows
def test_windows():
    words = {"@FirewallAPI.dll,-28775": "Remote Desktop", "@FirewallAPI.dll,-28752": "Remote \x1b[31mthings"}
    wall = parse_windows(parse_reg(REG), ["private"], lambda t: words.get(t, t))
    assert said(wall) == [
        r"allow in tcp to port 3389 for %SystemRoot%\system32\svchost.exe service termservice",
        "block out udp to 192.168.0.0/16,LocalSubnet,fe80::/64 port 100-200,53 on private,public networks for C:\\x\\y.exe "
        "only if: the user is S-1-5; New9=x", "allow in icmp to 10.0.0.5 type 8"]
    assert [r.enabled for r in wall.rules] == [False, True, True] and wall.rules[0].name == "Remote Desktop" and "\x1b" not in wall.rules[0].group
    assert [(p.name, p.on, p.active) for p in wall.profiles] == [("domain", True, False), ("private", True, True), ("public", False, False)]
    assert wall.default("in") == "block" and wall.default("out") == "allow" and "1 more that Windows" in wall.notes[0]
    anywhere = read_text(REG)[0]
    assert anywhere.default("in") == ""                                # one kind of network is off, and it isn't known which it's on
    public = parse_windows(parse_reg(REG), ["public"])
    assert public.on is False and public.default("in") == "allow"


def windows_rule(text, say=str):
    key = r"system\currentcontrolset\services\sharedaccess\parameters\firewallpolicy\firewallrules"
    return parse_windows({key: {"x": "v2.33|Action=Allow|Active=TRUE|Dir=In|" + text + "|"}}, ["public"], say).rules[0]


@pytest.mark.parametrize("text, also", [
    ("PFN=Kiln.Glaze_ab12|LUOwn=S-1-5-18", ("the store app is Kiln.Glaze_ab12", "the user is Windows itself (S-1-5-18)")),
    ("AppPkgId=S-1-15-2-1", ("the store app is S-1-15-2-1",)),
    ("TTK2_22=WFDPrint|TTK2_22=WFDDisplay", ("it's traffic for printing over Wi-Fi Direct or a wireless display",)), ("TTK2_99=New", ("it's traffic for TTK2_99=New",)),
    ("LUAuth=O:LSD:(A;;CC;;;S-1-5-19)(A;;CC;;;S-1-5-84-0)", ("the program runs as Windows' local service account (S-1-5-19) or S-1-5-84-0",)),
    ("RMAuth=O:LSD:(D;;CC;;;S-1-5-9)(A;;CC;;;S-1-1-0)", ("RMAuth=O:LSD:(D;;CC;;;S-1-5-9)(A;;CC;;;S-1-1-0)",)),
    ("Platform=2:6:2|Platform2=GTEQ", ()), ("Platform=2:10:0|Platform2=GTEQ", ("Platform=2:10:0", "Platform2=GTEQ")), ("Platform=2:6:1", ("Platform=2:6:1",))])
def test_what_else_a_windows_rule_asks_for(text, also):
    assert windows_rule(text).also == also


def test_windows_rules_are_explained():
    r = windows_rule("Protocol=17|LPort2_20=Ply2Disc|LPort2_29=Next|Edge=TRUE|Defer=User|Desc=Looks for kilns.")
    assert r.dport == ("Ply2Disc", "Next") and not r.also and r.about == "Looks for kilns."
    assert len(r.more) == 2 and "Teredo" in r.more[0] and r.more[1].startswith("you, when Windows asks")
    # names Windows can't look up any more
    r = windows_rule("App=C:\\Kilns\\glaze.exe|Name=ms-resource:Title|Desc=@{Gone_1.0_x64__ab12?ms-resource://Gone/About}|EmbedCtxt={78E1CD88-0000-0000-0000-580E596AD309}")
    assert (r.name, r.about, r.group) == ("glaze.exe", "", "")
    r = windows_rule("Name=@{Kiln.Glaze_1.0_x64__ab12?ms-resource://Kiln.Glaze/Title}|EmbedCtxt=@{Kiln.Glaze_1.0_x64__ab12?ms-resource://Kiln.Glaze/Title}")
    assert r.name == r.group == "Kiln.Glaze"
    assert parse_windows(parse_reg(REG), ["private"]).default("forward") == ""      # it has no setting for that


def test_an_organisations_settings_win():
    keys = parse_reg(REG)
    group = r"software\policies\microsoft\windowsfirewall"
    keys[group + r"\privateprofile"] = {"EnableFirewall": 1, "DefaultInboundAction": 0, "AllowLocalPolicyMerge": 0, "DoNotAllowExceptions": 1}
    keys[group + r"\firewallrules"] = {"x": "v2.10|Action=Allow|Active=TRUE|Dir=In|Name=Theirs|"}
    wall = parse_windows(keys, ["private"])
    private = wall.profiles[1]
    assert private.incoming == "allow" and private.shut and "shut to everything" in wall.summary
    assert wall.chains[-1].name == "group policy" and any("only the organisation's rules count" in n for n in wall.notes)
    assert parse_windows({}).problem


# ----------------------------------------------------------- this computer's
def test_asking_each_system(monkeypatch):
    monkeypatch.setattr(firewall, "_find", lambda name: "/sbin/" + name)
    asked = []

    def run(command):
        asked.append(command)
        assert not {"-f", "-e", "-d", "-F", "add", "delete", "flush"} & set(command)      # it only ever reads
        assert not any(re.match("--(set|add|remove|block|unblock)", c) for c in command)
        if "socketfilterfw" in command[0]:
            return 0, ALF[command[1][2:]], ""
        if command[0] == "/sbin/nft":
            return 0, NFT, ""
        return {("-s", "info"): (0, "Status: Enabled", ""), ("-s", "rules"): (0, PF, ""), ("-v", "-s", "Anchors"): (0, "  com.apple/a\n  com.apple/b\n", ""),
                ("-a", "com.apple/a", "-s", "rules"): (0, STEALTH, ""), ("-a", "com.apple/b", "-s", "rules"): (1, "", "no"),
                ("-t", "bad", "-T", "show"): (0, "  1.2.3.4\n", ""), ("-s", "nat"): (0, "rdr pass on lo0 all -> 1.1.1.1\n", "")}[tuple(command[1:])]
    (linux,) = read_firewalls(run, "linux")
    assert len(linux.rules) == 17
    alf, pf = read_firewalls(run, "darwin")
    assert alf.on and len(alf.rules) == 3 and pf.on and pf.sets == {"bad": ("1.2.3.4",)}
    assert [(c.name, [r.action for r in c.rules]) for c in pf.chains[1:]] == [("com.apple/a", ["block"]), ("com.apple/b", ["unread"])] and any("com.apple/b" in n for n in pf.notes) and any("NAT" in n for n in pf.notes)
    with pytest.raises(FirewallError, match="isn't built"):
        read_firewalls(run, "sunos5")


def test_without_administrator_rights(monkeypatch):
    monkeypatch.setattr(firewall, "_find", lambda name: "/sbin/" + name)
    (wall,) = read_firewalls(lambda c: (1, "", "Operation not permitted (you must be root)"), "linux")
    assert "sudo" in wall.problem and wall.on is None and wall.default("in") == "" and "sudo" in wall.summary
    alf, pf = read_firewalls(lambda c: (0, ALF[c[1][2:]], "") if "socketfilterfw" in c[0] else (1, "", "pfctl: /dev/pf: Permission denied"), "darwin")
    assert alf.on and not alf.problem and "sudo" in pf.problem
    monkeypatch.setattr(firewall, "_find", lambda name: "")
    assert "isn't installed" in read_firewalls(lambda c: (0, "", ""), "linux")[0].problem


def test_reading_this_computers_changes_nothing_and_never_fails():
    if sys.platform.startswith("linux") or sys.platform in ("darwin", "win32"):
        walls = read_firewalls()
        assert walls and all(w.summary for w in walls)
        assert all(r.action in ACTIONS and r.text for w in walls for r in w.rules)
        if sys.platform == "win32":
            assert walls[0].rules and not walls[0].problem


# ------------------------------------------------------------- files and printing
def test_files(tmp_path):
    for name, text, kind in (("a.nft", NFT, "nftables"), ("b.txt", PF, "pf"), ("c.reg", REG, "windows")):
        (tmp_path / name).write_text(text, encoding="utf-16" if name == "c.reg" else "utf-8")
        assert read_file(tmp_path / name)[0].kind == kind
    for text, why in (("hello", "doesn't look like"), ('{"nftables": []}', "JSON"), ("REGEDIT4\n\n[HKEY_LOCAL_MACHINE\\x]\n", "doesn't have")):
        with pytest.raises(FirewallError, match=why):
            read_text(text)
    with pytest.raises(FirewallError, match="can't read"):
        read_file(tmp_path / "none")


def test_the_command(tmp_path, capsys):
    from hearthglyph.__main__ import main
    path = tmp_path / "rules.reg"
    path.write_text(REG.replace("Name=Ping", "Name==1+1"), encoding="utf-16")
    assert main(["firewall", str(path), "--format", "text"]) == 0
    out = capsys.readouterr().out
    assert "allow in icmp to 10.0.0.5 type 8  # =1+1" in out and "3389" not in out and "turned off, and not shown: 1" in out
    assert main(["firewall", str(path), "--format", "csv"]) == 0
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert len(rows) == 3 and rows[2]["name"] == "'=1+1" and rows[0]["enabled"] == "false"
    assert main(["firewall", str(path), "--format", "json"]) == 0
    (wall,) = json.loads(capsys.readouterr().out)
    assert wall["chains"][0]["rules"][0]["dport"] == ["3389"] and wall["profiles"][2]["on"] is False
    with pytest.raises(SystemExit):
        main(["firewall", str(tmp_path / "none"), "--format", "text"])
    assert "can't read" in capsys.readouterr().err


# --------------------------------------------------------------------- screens
def test_the_screens():
    walls = [parse_alf(ALF), parse_nft(NFT)]
    sc = FirewallScene(reader=lambda: walls)
    app = App(sc, headless=(120, 30))
    app.step()
    assert app.wait_until(lambda: sc.view is not None, 3)
    shot = app.step()
    assert "macOS application firewall" in shot and "/usr/libexec/remoted" in shot and "1 of 2" in shot
    app.feed("tab")
    shot = app.step()
    assert "nftables" in shot and "port 22,8000-8010" in shot and "The first rule that fits decides." in shot
    app.feed("/", *"name ~ office", "enter", "enter")
    app.step()
    assert isinstance(app.scene, RuleScene)
    shot = app.step()
    assert "@office: 198.51.100.7" in shot and "counter packets 0" in shot
    app.feed("escape")
    app.step()
    assert app.scene is sc


def test_a_windows_rule_in_full():
    r = windows_rule("Protocol=17|LPort2_20=Ply2Disc|RA4=LocalSubnet|Edge=TRUE|PFN=Kiln_ab12|Desc=Looks for kilns.")
    wall = parse_windows({}, ["public"])
    text = "\n".join(x for x, _style in RuleScene(wall, r).lines(100))
    for said_ in ("  the store app is Kiln_ab12", "It also lets in what comes through a tunnel", "Looks for kilns.", "Ply2Disc: the port used to look",
                  "LocalSubnet: the networks this computer is on"):
        assert said_ in text


def test_the_screen_with_rules_turned_off_and_one_that_cant_be_read():
    sc = FirewallScene(read_text(REG), source="pc.reg")
    app = App(sc, headless=(120, 30))
    app.step()
    assert "3389" not in app.step() and "in pc.reg" in app.step()
    app.feed("a")
    shot = app.step()
    assert "(allow)" in shot and "3389" in shot

    def fails():
        raise FirewallError("no such luck", hint="try later")
    sc = FirewallScene(reader=fails)
    app = App(sc, headless=(80, 20))
    app.step()
    assert app.wait_until(lambda: bool(sc.error), 3)
    assert "no such luck (try later)" in app.step()
