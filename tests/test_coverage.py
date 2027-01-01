"""Which rules can work on each computer, what to turn on for the rest, and the Windows logs they want."""
import datetime as dt
import json
import os
import subprocess

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import ownlog
from hearthglyph.bench.coverage import coverage_lines
from hearthglyph.bench.detect import detect_events
from hearthglyph.bench.detect_ui import CoverageScene, DetectScene, rule_lines
from hearthglyph.bench.logs import Event, LogFile
from hearthglyph.bench.sigma import parse_rules
from hearthglyph.term import App

NOW = dt.datetime(2026, 12, 31, 12, 0, tzinfo=dt.timezone.utc)
POWERSHELL, SYSMON = "Microsoft-Windows-PowerShell/Operational", "Microsoft-Windows-Sysmon/Operational"


def rules(*some):
    text = "\n---\n".join(f"title: {title}\nlogsource: {{{source}}}\ndetection:\n  s: {{{fields}}}\n  condition: {condition}" for title, source, fields, condition in some)
    got, not_used = parse_rules(text)
    assert not not_used
    return got


START = "product: windows, category: process_creation"
RULES = rules(
    ("Command", START, r"Image|endswith: '\x.exe', CommandLine|contains: hot", "s"), ("Name", START, r"Image|endswith: '\y.exe'", "s"), ("Hash", START, "Hashes|contains: ABCD", "s"),
    ("Not the parent's words", START, r"Image|endswith: '\z.exe', ParentCommandLine: null", "s"), ("Registry", "product: windows, category: registry_set", "TargetObject|contains: Run", "s"),
    ("Script", "product: windows, category: ps_script", "ScriptBlockText|contains: hot", "s"), ("Command let", "product: windows, category: ps_module", "Payload|contains: hot", "s"),
    ("Sign-in", "product: windows, service: security", "EventID: 4625", "s"), ("Share", "product: windows, service: security", "EventID: [5140, 5145]", "s"),
    ("Names", "product: windows, service: dns-client", "QueryName|contains: hot", "s"), ("Tasks", "product: windows, service: taskscheduler", "EventID: 106", "s"),
    ("Linux", "product: linux, category: process_creation", "Image|endswith: /x", "s"), ("Audited", "product: linux, service: auditd", "type: EXECVE", "s"), ("Web", "category: webserver", "sc-status: 404", "s"),
    ("Mine", "product: hearthglyph", "what: sign-in", "s"))


def windows(channel, number, level="info", host="omen", **more):
    return Event(NOW, level, host=host, log=f"Windows {channel}", more={"event": number, **more})


def computers(*events):
    got = detect_events(events, RULES)
    return {c.name: c for c in got.coverage.computers}


def counts(c, name):
    return next((k.works, k.waiting, k.cannot) for k in c.kinds if name in k.name)


def test_a_windows_computer_as_it_comes():
    c = computers(windows("System", 1), windows("Security", 4624), windows(POWERSHELL, 4104, "warn"))["omen"]
    assert (c.system, c.rules, c.events) == ("windows", 12, 3) and counts(c, "programs starting") == (0, 0, 4) and counts(c, "PowerShell's scripts") == (0, 1, 0)
    assert counts(c, "PowerShell's commands") == (0, 0, 1) and counts(c, "Security log") == (0, 2, 0) and counts(c, "events of any kind") == (1, 0, 0)
    steps = {s.title.partition(",")[0]: s for s in c.steps}
    assert steps["Sysmon"].gains == 5 and steps["Programs starting"].gains == 3 and steps["PowerShell's scripts"].gains == 1 and steps["PowerShell's commands"].gains == 1
    assert "passwords" in steps["Sysmon"].about and steps["Programs starting"].commands[0].startswith("auditpol") and len(steps["Programs starting"].undo) == 2
    assert [s.gains for s in c.steps] == sorted((s.gains for s in c.steps), reverse=True) and "Read its Security log" not in steps
    assert "wevtutil" in steps["Names being looked up"].commands[0] and all(s.undo for s in c.steps if s.commands)


def test_what_windows_own_record_of_programs_is_enough_for():
    without = computers(windows("Security", 4688, NewProcessName="x"))["omen"]
    assert counts(without, "programs starting") == (2, 0, 2)           # by name alone, and one that wants something not to be there
    step = next(s for s in without.steps if s.title.startswith("Programs"))
    assert step.gains == 1 and step.commands[0].startswith("reg add") and len(step.commands) == 1
    whole = computers(windows("Security", 4688, NewProcessName="x", CommandLine="x y"), windows(POWERSHELL, 4104, "debug"))["omen"]
    assert counts(whole, "programs starting") == (3, 0, 1) and counts(whole, "scripts") == (1, 0, 0)
    assert not [s for s in whole.steps if s.title.startswith(("Programs", "PowerShell's scripts"))]


def test_with_sysmon():
    c = computers(windows(SYSMON, 1), windows("Security", 4625))["omen"]
    assert counts(c, "programs starting") == (4, 0, 0) and counts(c, "registry values") == (0, 1, 0) and counts(c, "Security log") == (1, 1, 0)
    assert [s.gains for s in c.steps if s.title == "More from Sysmon"] == [1] and not [s for s in c.steps if s.title.startswith(("Sysmon", "Programs"))]
    c = computers(windows(SYSMON, 1), windows(SYSMON, 13))["omen"]
    assert counts(c, "registry values") == (1, 0, 0) and "More from Sysmon" not in [s.title for s in c.steps]
    assert next(s for s in c.steps if s.title == "Read its Security log").gains == 2


def test_computers_of_each_kind():
    got = detect_events([windows("System", 1), windows("System", 1, host="OMEN"), Event(NOW, host="box", log="systemd journal", program="sshd"), Event(NOW, log="macOS log"),
                         Event(NOW, host="shop", log="web server", more={"status": 404}), *LogFile(["type=SYSCALL msg=audit(1767085200.250:1): syscall=59 arch=c000003e pid=9 exe=\"/x\""])], RULES)
    got.here = "mac"
    c = {x.name: x for x in got.coverage.computers}
    assert sorted(c) == ["box", "mac", "omen", "shop"] and c["omen"].events == 2 and c["shop"].system == "" and (c["shop"].works, c["shop"].rules) == (2, 2)
    assert c["box"].system == "linux" and counts(c["box"], "programs starting") == (0, 0, 1) and c["box"].steps[0].gains == 2 and "augenrules" in c["box"].steps[0].commands[-1]
    got.not_used = [("A Mac's", "it's for a kind of log that isn't read here: macos process_creation", "x.yml")]
    assert "macOS doesn't write" in next(x for x in got.coverage.computers if x.name == "mac").note
    assert json.dumps(got.coverage.to_dict()) and {x["computer"] for x in got.coverage.to_dict()} == set(c)
    linux = computers(*LogFile(['type=SYSCALL msg=audit(1767085200.250:1): syscall=59 arch=c000003e success=yes pid=9 exe="/x"']))[""]
    assert linux.works == 3 and not linux.steps and "its log doesn't name" in linux.summary


def test_a_mac_and_something_that_sends_syslog():
    """macOS's log doesn't name the Mac, and an address alone may be a router: neither is a computer of its own that needs suggestions."""
    c = computers(Event(NOW, host="ax", log="macOS log"), Event(NOW, log="macOS log"), Event(NOW, host="192.168.1.1", log="system log"))
    assert sorted(c) == ["192.168.1.1", "ax"] and c["ax"].events == 2
    router = c["192.168.1.1"]
    assert router.system == "" and not router.steps and "sends syslog" in router.note and router.rules == 1
    two = computers(Event(NOW, host="ax", log="macOS log"), Event(NOW, host="by", log="macOS log"), Event(NOW, log="macOS log"))
    assert sorted(two) == ["", "ax", "by"]                             # it could be either's


def test_names_that_somebody_makes_up():
    got = detect_events((Event(NOW, host=f"h{n}", log="system log") for n in range(1500)), RULES)
    assert len(got.coverage.computers) == 1001


def test_what_an_author_says_is_needed():
    r = parse_rules("title: A\nlogsource: {product: windows, category: ps_script, definition: 'Requirements: Script Block Logging must be on'}\ndetection: {s: {a: 1}, condition: s}")[0][0]
    assert r.needs == "Script Block Logging must be on" and ("text", r.needs) in rule_lines(r)


def test_the_screen_and_the_command(tmp_path, capsys):
    got = detect_events([windows("System", 1), Event(NOW, host="box", log="systemd journal", program="sshd")], RULES)
    app = App(DetectScene(got), headless=(120, 40))
    app.step()
    app.feed("c")
    shown = app.step()
    assert isinstance(app.scene, CoverageScene) and "computer 1 of 2" in shown and "can work" in shown and "programs starting" in shown
    first = app.scene.at
    app.feed("right")
    app.step()
    assert app.scene.at != first
    app.feed("end", "pageup", "home", "left", "end")
    assert "To undo it" in app.step() or app.scene.top
    app.feed("escape")
    app.step()
    assert isinstance(app.scene, DetectScene)
    app = App(CoverageScene(detect_events([], RULES)), headless=(60, 10))
    app.feed("right", "down")
    assert "no events" in app.step()

    (tmp_path / "r.yml").write_text("title: A\nlogsource: {product: linux, category: process_creation}\ndetection: {s: {Image: /x}, condition: s}\n", encoding="utf-8")
    (tmp_path / "auth.log").write_text("Dec 30 09:15:22 box sshd[820]: Invalid user admin from 203.0.113.9 port 40022\n", encoding="utf-8")
    ask = ["detect", str(tmp_path / "auth.log"), "--rules", str(tmp_path / "r.yml"), "--coverage"]
    assert main(ask) == 0
    out = capsys.readouterr().out
    assert "box (Linux): 0 of 1 rules can work" in out and "    sudo augenrules --load" in out
    assert any(x.startswith("Explained at https://") for x in out.splitlines())                        # links are whole
    assert main([*ask, "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["steps"][0]["gains"] == 1
    with pytest.raises(SystemExit):
        main([*ask, "--format", "csv"])
    assert "text or json" in capsys.readouterr().err


def test_lines_say_it_all():
    c = computers(windows("System", 1), windows(POWERSHELL, 4104, "warn"))["omen"]
    lines = coverage_lines(c)
    assert lines[0][0] == "title" and sum(kind == "command" for kind, _ in lines) == sum(len(s.commands) + len(s.undo) for s in c.steps)


# --------------------------------------------------------------- the logs of Windows
def test_the_windows_logs_that_are_there():
    def run(command):
        assert command == ["wevtutil", "el"]
        return 0, "Application\r\nSystem\r\nmicrosoft-windows-sysmon/operational\r\nWindows PowerShell\r\nSomething Else\r\n", ""
    logs, _, _ = ownlog.own_logs(NOW, system="win32", run=run)
    names = [x.command[2] for x in logs]
    assert names[:4] == list(ownlog._ALWAYS) and names[4:] == [SYSMON, "Windows PowerShell"]
    assert len(ownlog._sources([], False, None, lambda: True, run, "win32")) == 6
    assert ownlog._windows_logs(lambda c: (1, "", "no")) == list(ownlog._ALWAYS)


def test_asking_windows_isnt_an_event(monkeypatch):
    """Windows can write down each program that starts, and reading its log starts one."""
    monkeypatch.setattr(ownlog, "_asked", ownlog._asked.__class__([4321]))
    ours, theirs = str(os.getpid()), "77"
    wevtutil = r"C:\Windows\System32\wevtutil.exe"
    assert ownlog._by_us(windows(SYSMON, 1, Image=wevtutil, ProcessId="4321", ParentProcessId=ours))
    assert ownlog._by_us(windows(SYSMON, 5, Image=wevtutil, ProcessId="4321")) and ownlog._by_us(windows("Security", 4688, NewProcessName=wevtutil, NewProcessId="0x10e1", ProcessId="0x4d"))
    assert ownlog._by_us(windows(SYSMON, 1, Image=r"C:\Windows\System32\conhost.exe", ProcessId="5", ParentProcessId="4321"))
    # and another hearthglyph's, asked just as this one asks
    asked = subprocess.list2cmdline(ownlog._windows_command(SYSMON, "*[System[EventRecordID>5]]"))
    python = r"C:\Program Files\Python\python.exe"
    assert ownlog._by_us(windows(SYSMON, 1, Image=wevtutil, ProcessId="5", CommandLine=asked, ParentImage=python))
    for words, parent in ((asked, r"C:\x.exe"), (asked.replace("Sysmon", "Oven"), python), ("wevtutil cl Security", python), (asked.replace("/uni:true", ""), python)):
        assert not ownlog._by_us(windows(SYSMON, 1, Image=wevtutil, ProcessId="5", CommandLine=words, ParentImage=parent))
    for other in (windows(SYSMON, 1, Image=wevtutil, ProcessId="5", ParentProcessId=theirs), windows(SYSMON, 1, Image=r"C:\x.exe", ProcessId="4321"), windows("System", 1), windows(SYSMON, 1, Image=wevtutil, ProcessId="?")):
        assert not ownlog._by_us(other)


@pytest.mark.parametrize("provider, number, data, message", [
    ("Microsoft-Windows-Sysmon", 13, {"Image": r"C:\x.exe", "TargetObject": r"HKLM\Run\Hot", "Details": "y"}, r"C:\x.exe set HKLM\Run\Hot to y"),
    ("Microsoft-Windows-Sysmon", 10, {"SourceImage": "a.exe", "TargetImage": "b.exe"}, "a.exe opened b.exe"),
    ("Microsoft-Windows-PowerShell", 4103, {"Payload": "Get-Oven"}, "PowerShell ran: Get-Oven"),
    ("PowerShell", 400, {"": "Available", "x": "\tNewEngineState=Available\n\tHostApplication=powershell.exe -File bake.ps1\n\tEngineVersion=5"}, "PowerShell started: powershell.exe -File bake.ps1"),
    ("Microsoft-Windows-Security-Auditing", 4688, {"NewProcessName": "x.exe", "SubjectUserName": "ana", "CommandLine": "x.exe --hot"}, "x.exe was started by ana: x.exe --hot"),
    ("Microsoft-Windows-Security-Auditing", 4688, {"NewProcessName": "x.exe", "SubjectUserName": "ana"}, "x.exe was started by ana"),
])
def test_what_windows_events_say(tmp_path, provider, number, data, message):
    inner = "".join(f"<Data Name='{k}'>{v}</Data>" if k else f"<Data>{v}</Data>" for k, v in data.items())
    (tmp_path / "e.xml").write_text(f"<Event><System><Provider Name='{provider}'/><EventID>{number}</EventID><Channel>C</Channel></System><EventData>{inner}</EventData></Event>", encoding="utf-8")
    e, = LogFile(tmp_path / "e.xml")
    assert e.message == message
