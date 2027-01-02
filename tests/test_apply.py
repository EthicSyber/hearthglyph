"""Putting a firewall rule file in place, against pretend firewalls: nothing real is ever changed here."""
import io
import ipaddress
import json
import re
import subprocess
import sys
import time

import pytest

from hearthglyph.bench import apply as ap
from hearthglyph.bench.allowed import Here
from hearthglyph.bench.apply import Applier, plan_rules
from hearthglyph.bench.firewall import FirewallError, parse_alf, parse_nft, parse_windows
from hearthglyph.bench.ports import Listening
from hearthglyph.bench.rulefile import compare, in_few_lines, parse_rules

NETS = (ipaddress.ip_network("192.168.1.0/24"),)
HERE = Here(NETS)
FILE = 'default in block\ndefault out allow\nallow in tcp 22 from local as "sign in"\nallow in ping\n'
OTHER = FILE.replace("22", "2222")


class Nft:
    """As much of nft as this needs."""

    def __init__(self):
        self.table, self.fail, self.said = "", "", []

    def __call__(self, command, text=""):
        words = " ".join(command[1:])
        self.said.append(words)
        if self.fail and self.fail == words:
            return 1, "", "Error: no\nmore"
        if words == "list table inet hearthglyph":
            return (0, self.table, "") if self.table else (1, "", "Error: No such file or directory")
        if words == "-f -":
            assert text.startswith(ap._CLEAR)
            self.table = text[len(ap._CLEAR):]
        return 0, "", ""


class Pf:
    """As much of pfctl as this needs: it's on for as long as anyone holds a token."""

    def __init__(self, main='scrub-anchor "com.apple/*" all fragment reassemble\nanchor "com.apple/*" all\n'):
        self.main, self.rules, self.tokens, self.last, self.fail = main, "", {"1"}, 1, ""

    def __call__(self, command, text=""):
        assert command[0] == "/sbin/pfctl"
        words = list(command[1:])
        said = "pfctl: Use of -f option, could result in flushing of rules\npresent in the main ruleset added by the system at startup.\n"
        if self.fail and self.fail in words:
            return 1, "", said + "stdin:3: syntax error\n"
        if words == ["-s", "rules"]:
            return 0, self.main, "No ALTQ support in kernel\n"
        if words == ["-s", "info"]:
            return 0, "Status: Enabled for 0 days" if self.tokens else "Status: Disabled", ""
        if words == ["-E"]:
            self.last += 1
            self.tokens.add(str(self.last))
            return 0, "", f"pf enabled\nToken : {self.last}\n"
        if words[0] == "-X":
            self.tokens.discard(words[1])
            return 0, "", ""
        if words[0] == "-n":
            return 0, "", said
        assert words[:2] == ["-a", "com.apple/hearthglyph"]            # and never anybody else's
        if words[2:] == ["-s", "rules"]:
            return 0, self.rules, ""
        if words[2:] == ["-F", "rules"]:
            self.rules = ""
        elif words[2:] == ["-f", "-"]:
            self.rules = text
        else:
            raise AssertionError(words)
        return 0, "", said


_LOG = ("False", "NotConfigured")


class Shell:
    """As much of PowerShell as this needs."""

    def __init__(self):
        self.profiles = {"Domain": ["True", "NotConfigured", "NotConfigured", *_LOG], "Private": ["True", "Block", "Allow", *_LOG], "Public": ["False", "Block", "Allow", *_LOG]}
        self.rules, self.fail, self.longest = [], "", 0

    def __call__(self, command, text=""):
        assert command[0].endswith("powershell.exe") and command[1:4] == ["-NoProfile", "-NonInteractive", "-Command"]
        self.longest = max(self.longest, len(command[4]))
        out = ""
        for line in command[4].split("; ")[1:]:
            if self.fail and self.fail in line:
                return 1, out, "New-NetFirewallRule : no\nAt line:1"
            if line.startswith("@(Get-NetFirewallRule"):
                out += f"{len(self.rules)}\n"
            elif line.startswith("Get-NetFirewallProfile"):
                out += "".join(f"{k} {' '.join(v)}\n" for k, v in self.profiles.items())
            elif line.startswith("Get-NetFirewallRule") and line.endswith("Remove-NetFirewallRule"):
                self.rules = []
            elif line.startswith("New-NetFirewallRule -Group 'hearthglyph'"):
                self.rules.append(line)
            else:
                m = re.fullmatch(r"Set-NetFirewallProfile -Profile (\S+) -Enabled (\w+) -DefaultInboundAction (\w+) -DefaultOutboundAction (\w+)(?: -LogBlocked (\w+))?(?: -LogAllowed (\w+))?", line)
                for name in m[1].split(","):
                    self.profiles[name] = [new or old for new, old in zip(m.groups()[1:], self.profiles[name])]
        return 0, out, ""


class Notes:
    """What's remembered, without a disk."""
    folder = ""

    def __init__(self):
        self.has = {}

    def read(self, name):
        return json.loads(self.has[name]) if name in self.has else None

    def write(self, name, value):
        if value is None:
            self.has.pop(name, None)
        else:
            self.has[name] = json.dumps(value)

    def take(self, name):
        return json.loads(self.has.pop(name)) if name in self.has else None


def make(system, tool, notes=None, watch=None):
    return Applier(system, tool, notes or Notes(), watch or (lambda name, seconds: lambda: None))


def plan(text, system, **more):
    return plan_rules(parse_rules(text), system, here=more.pop("here", HERE), **more)


def state(tool):
    return {k: json.dumps(v, default=sorted) for k, v in vars(tool).items() if k in ("table", "rules", "profiles", "tokens")}


@pytest.mark.parametrize("system, tool", [("linux", Nft), ("mac", Pf), ("windows", Shell)])
def test_trying_keeping_and_undoing(system, tool):
    tool = tool()
    a = make(system, tool)
    first = state(tool)
    name = a.apply(plan(FILE, system))
    tried = state(tool)
    assert tried != first and a.trial()["name"] == name
    with pytest.raises(FirewallError, match="being tried already"):
        a.apply(plan(FILE, system))
    assert not a._undo_trial("another") and state(tool) == tried
    assert a._undo_trial(name) and state(tool) == first and a.trial() is None
    assert not a._undo_trial(name) and not a.keep()                        # too late
    a.apply(plan(FILE, system))
    assert a.keep() and not a.keep() and not a._undo_trial(name)
    kept = state(tool)
    a.apply(plan(OTHER, system))                                       # over the ones that were kept, which is where it goes back to
    assert "2222" in str(state(tool)) and "2222" not in str(kept)
    assert a.undo() == "Put back as it was before." and state(tool) == kept
    a.apply(plan(OTHER, system))
    assert a.keep() and "2222" in str(state(tool))
    assert "nobody else's" in a.undo() and state(tool) == first
    a.undo()                                                           # with nothing there it does no harm
    assert state(tool) == first and a.notes.has == {}


@pytest.mark.parametrize("system, tool, fail, before", [
    ("linux", Nft, "-c -f -", True), ("linux", Nft, "-f -", False), ("mac", Pf, "-n", True), ("mac", Pf, "-E", False), ("windows", Shell, "sign in", False),
    ("windows", Shell, "Get-NetFirewallProfile", True)])
def test_a_fault_on_the_way_changes_nothing(system, tool, fail, before):
    tool = tool()
    first = state(tool)
    tool.fail = fail
    started = []

    def watch(name, seconds):
        started.append("watching")
        return lambda: started.append("told")
    a = make(system, tool, watch=watch)
    with pytest.raises(FirewallError) as e:
        a.apply(plan(FILE, system))
    assert started == ([] if before else ["watching", "told"])         # nothing is changed until it's being watched
    if fail == "-f -":                                                 # it can't be put back either: that's said, and it's left to the one that watches
        assert "couldn't be put back" in e.value.message and a.trial()
        tool.fail = ""
        assert a.undo().startswith("Put back")
    assert state(tool) == first and a.trial() is None
    assert "Use of -f" not in e.value.message


def test_nothing_is_changed_if_its_not_being_watched():
    def broken(name, seconds):
        raise FirewallError("it didn't start")
    for system, tool in (("linux", Nft()), ("mac", Pf()), ("windows", Shell())):
        first = state(tool)
        a = make(system, tool, watch=broken)
        with pytest.raises(FirewallError, match="didn't start"):
            a.apply(plan(FILE, system))
        assert state(tool) == first and a.trial() is None


def test_what_it_wont_do():
    a = make("linux", Nft())
    for seconds in (1, 4000, float("nan")):
        with pytest.raises(FirewallError, match="10 seconds"):
            a.apply(plan(FILE, "linux"), seconds)
    with pytest.raises(FirewallError, match="written out for mac"):
        a.apply(plan(FILE, "mac"))
    with pytest.raises(FirewallError, match="never be used"):          # someone's own rules, which don't look in the anchor
        make("mac", Pf(main="pass all\n")).apply(plan(FILE, "mac"))
    shell = Shell()
    shell.rules = ["by hand"]
    with pytest.raises(FirewallError, match="weren't put there by"):
        make("windows", shell).apply(plan(FILE, "windows"))
    assert shell.rules == ["by hand"]


def test_a_trial_that_was_never_put_back():
    shell, notes = Shell(), Notes()
    first = state(shell)
    a = make("windows", shell, notes)
    a.apply(plan(FILE, "windows"))
    old = notes.read("trial")
    notes.write("trial", {**old, "until": time.time() - 5})            # Windows restarted, and nothing put it back
    a.apply(plan(OTHER, "windows"))
    assert a.trial()["before"] == old["before"]
    a.undo()
    assert state(shell) == first


def test_windows_settings_somebody_changed_since():
    shell = Shell()
    a = make("windows", shell)
    a.apply(plan(FILE, "windows"))
    a.keep()
    shell.profiles["Public"] = ["True", "Block", "Block", *_LOG]
    said = a.undo()
    assert "public networks have been changed since" in said
    assert shell.profiles == {"Domain": ["True", "NotConfigured", "NotConfigured", *_LOG], "Private": ["True", "Block", "Allow", *_LOG], "Public": ["True", "Block", "Block", *_LOG]}


def test_windows_log_is_put_back_too():
    shell = Shell()
    first = state(shell)
    a = make("windows", shell)
    a.apply(plan(FILE.replace("default in block", "default in block log"), "windows"))
    assert shell.profiles["Domain"][3:] == ["True", "NotConfigured"]
    a.keep()
    a.undo()
    assert state(shell) == first
    a.apply(plan(FILE, "windows"))
    a.keep()
    kept = a.notes.read("kept")                                        # as it was noted before there was a log to turn on
    a.notes.write("kept", {**kept, "first": [x[:4] for x in kept["first"]], "set": [x[:4] for x in kept["set"]]})
    a.undo()
    assert [v[:3] for v in shell.profiles.values()] == [v[:3] for v in json.loads(first["profiles"]).values()]


def test_many_rules_on_windows_go_a_few_at_a_time():
    shell = Shell()
    text = FILE + "".join(f'allow in tcp {n} from 10.0.0.0/8 as "number {n}"\n' for n in range(1000, 1400))
    make("windows", shell).apply(plan(text, "windows"))
    assert len(shell.rules) == 403 and shell.longest < 13000           # a command can't be longer than 32,767


def test_what_the_mac_leaves_out():
    p = plan(FILE + '[mac]\nblock in for "/Applications/Kiln.app"\n', "mac")
    assert len(p.left_out) == 1 and "application firewall keeps" in p.left_out[0][1] and "Kiln" not in p.text
    assert any("cut off" in w for w in p.warnings) and p.to_dict()["left_out"][0]["rule"].startswith("block in for")


# --------------------------------------------------------------------- what to look out for
def test_warnings():
    ports = [Listening("tcp", "0.0.0.0", 5000, 1, "ControlCe"), Listening("tcp", "0.0.0.0", 22, 2, "sshd"), Listening("tcp", "127.0.0.1", 631, 3, "cupsd"),
             Listening("tcp6", "::", 5000, 1, "ControlCe"), Listening("udp", "0.0.0.0", 5353, 4, "kiln")]
    here = Here(NETS, ports, lambda pid: ("/System/ControlCenter" if pid == 1 else "", None))
    said = plan(FILE, "linux", here=here).warnings
    assert said == ["Other computers could no longer reach what's listening here now: ControlCenter (AirPlay: tcp 5000), kiln (udp 5353)."]
    wall = parse_nft("table inet f {\n chain i {\n type filter hook input priority 0; policy drop;\n tcp dport 5000 accept\n }\n}")
    assert "kiln" not in plan(FILE, "linux", here=here, walls=[wall]).warnings[0]       # it can't be reached now either
    assert plan(FILE, "linux", signed_in=("192.168.1.7", 22)).warnings == []
    assert "You're signed in from 10.0.0.7" in plan(FILE, "linux", signed_in=("10.0.0.7", 22)).warnings[0]
    assert "might not let you in" in plan(FILE, "linux", signed_in=("", 22)).warnings[0]
    out = "default in block\ndefault out block\n"
    assert "look up names" in plan(out, "linux").warnings[0]
    assert not plan(out + "allow out udp 53 to local", "linux").warnings
    assert "safer" in plan("default in allow\ndefault out allow", "linux").warnings[0]


def test_on_windows_the_other_rules_still_count():
    keys = r"system\currentcontrolset\services\sharedaccess\parameters\firewallpolicy"
    rules = {"a": "v2.31|Action=Allow|Active=TRUE|Dir=In|Protocol=6|LPort=3389|Name=Desktop"}
    public = {"EnableFirewall": 1, "DefaultInboundAction": 1, "DefaultOutboundAction": 0}
    wall = parse_windows({keys + r"\firewallrules": rules, keys + r"\publicprofile": public, keys + r"\standardprofile": public, keys + r"\domainprofile": public}, ["public"])
    here = Here(NETS, [Listening("tcp", "0.0.0.0", 3389, 1, "svchost.exe"), Listening("tcp", "0.0.0.0", 9000, 2, "kiln.exe")])
    assert plan(FILE, "windows", here=here, walls=[wall], signed_in=("192.168.1.7", 3389)).warnings == []
    said = plan(FILE + "block in tcp 3389", "windows", here=here, walls=[wall], signed_in=("192.168.1.7", 3389)).warnings
    assert len(said) == 2 and "would not let you in on port 3389" in said[0] and "svchost.exe (tcp 3389)" in said[1] and "kiln" not in said[1]


def test_where_you_are_signed_in_from(monkeypatch):
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.delenv("SESSIONNAME", raising=False)
    if sys.platform != "win32":
        for line, got in (("me ttys000 Dec 30 10:00", None), ("me pts/0 2026-12-30 10:00 (192.168.1.7)", ("192.168.1.7", 22)), ("me tty1 10:00 (:0)", None),
                          ("me pts/1 10:00 (fe80::1%en0)", ("fe80::1", 22)), ("me pts/1 10:00 (kiln.example)", ("", 22)), ("", None)):
            assert ap._signed_in(lambda c, line=line: (0, line + "\n", "")) == got
    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.7 50000 10.0.0.2 2200")
    assert ap._signed_in(lambda c: (0, "", "")) == ("10.0.0.7", 2200)


# ------------------------------------------------------------------- what's remembered, and who puts it back
def test_notes_in_files(tmp_path):
    notes = ap._Files(str(tmp_path / "x"))
    assert notes.read("a") is None and notes.take("a") is None
    notes.write("a", {"b": "ä"})
    assert notes.read("a") == {"b": "ä"} and notes.take("a") == {"b": "ä"} and notes.take("a") is None
    assert list(notes.folder.iterdir()) == []
    notes.write("a", {})
    notes.write("a", None)
    notes.write("a", None)
    assert notes.read("a") is None
    (notes.folder / "a").write_text("{", encoding="utf-8")
    with pytest.raises(FirewallError):
        notes.read("a")
    if sys.platform != "win32":
        notes.folder.chmod(0o777)
        with pytest.raises(FirewallError, match="someone else"):       # anybody could have written there
            notes.write("a", {})


def test_the_program_that_puts_it_back(tmp_path):
    """It starts, says so, and stops when there's nothing to put back."""
    folder = r"SOFTWARE\hearthglyph\nothing here" if sys.platform == "win32" else str(tmp_path)
    done = subprocess.run([sys.executable, "-m", "hearthglyph.bench.apply", "abc", "30", folder], input=b"", capture_output=True, timeout=60)
    assert (done.returncode, done.stdout.strip(), done.stderr) == (0, b"ready", b"")


def test_waiting_and_putting_it_back(monkeypatch, capsys):
    monkeypatch.setattr(ap.signal, "signal", lambda *a: None)
    monkeypatch.setattr(ap.os, "read", lambda fd, n: b"")
    tool = Nft()
    a = make("linux", tool)
    name = a.apply(plan(FILE, "linux"))
    tool.fail = "-f -"                                                 # it goes on trying
    waits = []

    def sleep(n):
        waits.append(n)
        tool.fail = ""
    monkeypatch.setattr(ap.time, "sleep", sleep)
    assert ap._watch(name, 0.01, "", a) == 0 and not tool.table and waits == [1]
    a.apply(plan(FILE, "linux"))
    a.keep()
    assert ap._watch(name, 5, "", a) == 0 and tool.table               # kept, so it's left alone


# --------------------------------------------------------------------------- the command
def test_the_command(tmp_path, capsys, monkeypatch):
    from hearthglyph.__main__ import main
    path = tmp_path / "home.rules"
    path.write_text(FILE, encoding="utf-8")
    tool, notes = Nft(), Notes()
    monkeypatch.setattr("hearthglyph.bench.apply.this_system", lambda: "linux")
    monkeypatch.setattr("hearthglyph.bench.firewall.read_firewalls", lambda: [parse_nft("")])
    monkeypatch.setattr("hearthglyph.bench.allowed.this_computer", lambda: HERE)
    monkeypatch.setattr("hearthglyph.bench.apply._signed_in", lambda: None)
    monkeypatch.setattr("hearthglyph.bench.apply.Applier", lambda: make("linux", tool, notes))
    monkeypatch.setattr("hearthglyph.bench.apply.is_administrator", lambda: False)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert main(["firewall", str(path), "--apply"]) == 3
    assert "Nothing has been changed" in capsys.readouterr().out
    assert main(["firewall", str(path), "--apply", "--format", "json"]) == 0
    assert "table inet hearthglyph" in json.loads(capsys.readouterr().out)["text"]
    monkeypatch.setattr("hearthglyph.bench.apply.is_administrator", lambda: True)
    for wrong in (["--apply"], [str(path), "--undo"], [str(path), "--keep-it"], [str(path), "--apply"], [str(path), "--apply", "--audit"]):
        with pytest.raises(SystemExit):
            main(["firewall", *wrong])
    assert not tool.table
    assert main(["firewall", str(path), "--apply", "--yes", "--undo-after", "20"]) == 0 and tool.table
    assert "Otherwise it goes back by itself" in capsys.readouterr().out
    assert main(["firewall", "--keep-it"]) == 0 and main(["firewall", "--keep-it"]) == 1 and tool.table
    assert main(["firewall", "--undo"]) == 0 and not tool.table

    class Terminal(io.StringIO):
        def isatty(self):
            return True
    for typed, code, there in (([b"keep\n"], 0, True), ([b"what\n", b"undo\n"], 1, False), ([b""], 1, False)):
        monkeypatch.setattr("sys.stdin", Terminal("yes\n"))
        monkeypatch.setattr("os.read", lambda fd, n, typed=typed: typed.pop(0) if typed else b"")
        if typed == [b""]:                                             # nobody answers, and it's put back elsewhere
            monkeypatch.setattr("time.sleep", lambda n: make("linux", tool, notes).undo())
        assert main(["firewall", str(path), "--apply"]) == code and bool(tool.table) == there
        main(["firewall", "--undo"])
    monkeypatch.setattr("sys.stdin", Terminal("no\n"))
    assert main(["firewall", str(path), "--apply"]) == 3 and not tool.table


def test_programs_that_differ_alike_share_a_line():
    wall = parse_alf({"getglobalstate": "Firewall is enabled. (State = 1)", "listapps": "".join(
        f"{n} :  /Applications/Kiln{n}.app \n     ( Allow incoming connections ) \n\n" for n in range(1, 13))})
    found, _ = compare(parse_rules(FILE), [wall], HERE, "mac")
    lines = in_few_lines([d for d in found if d.kind == "closes"])
    assert "for 12 programs: let through now, blocked by the file" in lines[0] and lines[1].endswith("Kiln10.app and 2 more")
    assert len(lines) == 2


# --------------------------------------------------------------- blocking an address
def test_blocking_an_address():
    text, beware = ap.block_address("", "203.0.113.9", "x\"y", NETS)
    assert text.endswith('default in leave\ndefault out leave\nblock in from 203.0.113.9 as "xy"\nblock out to 203.0.113.9 as "xy"\n') and not beware
    assert ap.block_address(text, "::ffff:203.0.113.9")[0] == text and ap.block_address(text, "203.0.113.9")[0] == text        # once is enough
    more, _ = ap.block_address(text, "2001:db8::/48")
    assert ap.unblock_address(more, "2001:db8::/48") == text
    got, beware = ap.block_address(FILE + "[mac]\nallow in tcp 5900 from local\n", "192.168.1.9", networks=NETS)
    assert got.index("block out to 192.168.1.9") < got.index("[mac]") and "your router" in beware
    assert len(parse_rules(got).on("linux")) == 4
    for wrong, why in (("box", "isn't an address"), ("127.0.0.1", "another computer's"), ("224.0.0.1", "another computer's"), ("0.0.0.0/0", "internet|another"), ("203.0.0.0/7", "internet"), ("::/8", "internet|another"),
                       ("192.168.1.0/24", "one of your own"), ("192.168.0.0/16", "one of your own"), ("9.9.9.9", "one of your own")):
        with pytest.raises(FirewallError, match=why):
            ap.block_address("", wrong, networks=(*NETS, ipaddress.ip_network("9.9.9.9")))
    with pytest.raises(FirewallError, match="no line"):
        ap.unblock_address(text, "203.0.113.8")


def test_what_is_left_to_others_is_left():
    text, _ = ap.block_address("", "203.0.113.9")
    mac, windows, linux = (plan(text, system) for system in ("mac", "windows", "linux"))
    assert mac.text.splitlines()[-1].startswith("block drop out quick") and "pass in quick all" not in mac.text and "pass out" not in mac.text
    assert "Set-NetFirewallProfile" not in windows.text and windows.text.count("New-NetFirewallRule") == 2
    assert linux.text.count("policy accept") == 2
    assert not any("whatever no rule names" in w for p in (mac, windows, linux) for w in p.warnings)
    with pytest.raises(FirewallError, match="can't be logged"):
        parse_rules("default in leave log\ndefault out leave")
    found, _ = compare(parse_rules(text), [parse_nft("table inet x {\n chain i {\n type filter hook input priority 0; policy drop;\n }\n}")], HERE, "linux")
    assert not [d for d in found if d.rule is None]                    # what isn't named stays as it was
    one = plan("default in leave\ndefault out block\n", "windows")
    assert "-DefaultOutboundAction Block" in one.text and "Inbound" not in one.text


def test_the_block_command(tmp_path, capsys, monkeypatch):
    from hearthglyph.__main__ import main
    tool, notes = Nft(), Notes()
    monkeypatch.setattr("hearthglyph.bench.apply.this_system", lambda: "linux")
    monkeypatch.setattr("hearthglyph.bench.firewall.read_firewalls", lambda: [parse_nft("")])
    monkeypatch.setattr("hearthglyph.bench.allowed.this_computer", lambda: HERE)
    monkeypatch.setattr("hearthglyph.bench.blocklist.own_networks", lambda: list(NETS))
    monkeypatch.setattr("hearthglyph.bench.apply._signed_in", lambda: None)
    monkeypatch.setattr("hearthglyph.bench.apply.Applier", lambda: make("linux", tool, notes))
    monkeypatch.setattr("hearthglyph.bench.apply.is_administrator", lambda: False)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    mine = ap.blocked_file()
    assert main(["firewall", "--block", "203.0.113.9"]) == 3 and "firewall --block 203.0.113.9" in capsys.readouterr().out.replace(" \n", " ") or sys.platform == "win32"
    capsys.readouterr()
    monkeypatch.setattr("hearthglyph.bench.apply.is_administrator", lambda: True)
    go = ["--yes", "--undo-after", "20"]
    assert main(["firewall", "--block", "203.0.113.9", *go]) == 0 and "203.0.113.9" in tool.table and not mine.exists()
    assert main(["firewall", "--undo"]) == 0 and not tool.table and not mine.exists()          # not kept, so it isn't in the file either
    assert main(["firewall", "--block", "203.0.113.9", *go]) == 0 == main(["firewall", "--keep-it"])
    assert "block in from 203.0.113.9" in mine.read_text(encoding="utf-8")
    assert main(["firewall", "--block", "203.0.113.10", *go]) == 0 == main(["firewall", "--keep-it"])
    assert tool.table.count("203.0.113.9 ") == 2 and tool.table.count("203.0.113.10 ") == 2
    assert main(["firewall", "--unblock", "203.0.113.9", *go]) == 0 == main(["firewall", "--keep-it"])
    assert "203.0.113.9 " not in tool.table and "203.0.113.10 " in tool.table and "203.0.113.9 " not in mine.read_text(encoding="utf-8")
    main(["firewall", "--undo"])
    home = tmp_path / "home.rules"                                     # rules from another file aren't thrown away
    home.write_text(FILE, encoding="utf-8")
    assert main(["firewall", str(home), "--apply", *go]) == 0 == main(["firewall", "--keep-it"])
    before = tool.table
    with pytest.raises(SystemExit):
        main(["firewall", "--block", "203.0.113.9", *go])
    assert str(home) in capsys.readouterr().err and tool.table == before
    assert main(["firewall", str(home), "--block", "203.0.113.9", *go]) == 0 == main(["firewall", "--keep-it"])
    assert "dport 22" in tool.table and "203.0.113.9" in tool.table and home.read_text(encoding="utf-8").startswith(FILE)
    for wrong in (["--block", "127.0.0.1"], ["--block", "203.0.113.9", "--undo"], [str(tmp_path / "none.rules"), "--block", "203.0.113.9"], [str(home), "--unblock", "203.0.113.77"]):
        with pytest.raises(SystemExit):
            main(["firewall", *wrong])
