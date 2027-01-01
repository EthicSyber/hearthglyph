"""The rules there are without naming any: hearthglyph's own, tried on events each is for and on ones it mustn't mind, and the published ones, fetched."""
import datetime as dt
import io
import os
import time
import zipfile

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import rulesets
from hearthglyph.bench.detect import Detector, detect_events
from hearthglyph.bench.detect_ui import DetectScene
from hearthglyph.bench.logs import Event, LogFile
from hearthglyph.bench.rulesets import OWN_RULES, fetch_rules, fetched_rules, load_rules
from hearthglyph.bench.sigma import SigmaCorrelation, SigmaError, read_rules
from hearthglyph.term import App

NOW = dt.datetime(2026, 12, 31, 12, 0, tzinfo=dt.timezone.utc)
DEFENDER, POWERSHELL = "Windows Microsoft-Windows-Windows Defender/Operational", "Windows Microsoft-Windows-PowerShell/Operational"


def syslog(text):
    e, = LogFile([f"Dec 30 09:15:22 box {text}"], name="auth.log")
    return e


def windows(number, log="Windows Security", what="", message="", **more):
    level = more.pop("level", "info")
    return Event(NOW, level, what, host="omen", log=log, message=message, more={"event": number, **more})


#: Each rule, with events it has to find and others it mustn't.
TRIED = {
    "A log was cleared": ([Event(what="log-cleared")], [Event(what="service-added")]),
    "Harmful software was found": ([Event(what="malware-found")], [Event()]),
    "Somebody was made an administrator": (
        [windows(4732, TargetSid="S-1-5-32-544"), windows(4728, TargetSid="S-1-5-21-1-2-3-512"), syslog("usermod[82]: add 'ana' to group 'sudo'"), syslog("usermod[82]: add 'ana' to shadow group 'wheel'")],
        [windows(4732, TargetSid="S-1-5-32-545"), syslog("usermod[82]: delete 'ana' from group 'sudo'"), syslog("usermod[82]: add 'ana' to group 'bakers'")]),
    "An account was made": ([syslog("useradd[82]: new user: name=ana, UID=1001, GID=1001, home=/home/ana, shell=/bin/sh")], [syslog("userdel[82]: delete user 'ana'")]),
    "An account was removed": ([syslog("userdel[82]: delete user 'ana'")], [Event()]),
    "An account was locked": ([Event(what="account-locked")], [Event()]),
    "Signed in from the internet": (
        [syslog("sshd[8]: Accepted password for ana from 203.0.113.9 port 40022 ssh2"), Event(what="sign-in", address="2001:db8::9")],
        [syslog("sshd[8]: Accepted password for ana from 192.168.1.4 port 40022 ssh2"), Event(what="sign-in"), Event(what="sign-in", address="fe80::1"), Event(what="sign-in", address="127.0.0.1"),
         Event(what="sign-in", address="100.100.1.2"), Event(what="sign-in-failed", address="203.0.113.9")]),
    "Tried to sign in from the internet": ([syslog("sshd[8]: Failed password for ana from 203.0.113.9 port 40022 ssh2"), syslog("sshd[8]: Invalid user oven from 203.0.113.9 port 40022")],
                                           [Event(what="sign-in-failed", address="10.0.0.9"), Event(what="sign-in-failed")]),
    "Root signed in over the network": ([syslog("sshd[8]: Accepted publickey for root from 192.168.1.4 port 40022 ssh2: ED25519 SHA256:x")], [syslog("sshd[8]: Accepted password for ana from 192.168.1.4 port 40022 ssh2")]),
    "Refused administrator rights": ([syslog("sudo:      ana : user NOT in sudoers ; TTY=pts/0 ; PWD=/home/ana ; USER=root ; COMMAND=/usr/bin/id")], [syslog("sudo:      ana : TTY=pts/0 ; PWD=/home/ana ; USER=root ; COMMAND=/usr/bin/id")]),
    "A service was installed from an odd place": (
        [windows(7045, what="service-added", message=r"the service Oven was installed: C:\Users\ana\x.exe"), windows(4697, what="service-added", message="the service a was installed: %COMSPEC% /C start x")],
        [windows(7045, what="service-added", message=r"the service Oven was installed: C:\Program Files\Oven\oven.exe")]),
    "A service was installed": ([Event(what="service-added")], [Event(what="service-started")]),
    "A scheduled task was made": ([Event(what="task-added")], [Event(what="task-run")]),
    "Defender was turned off": ([windows(5001, DEFENDER)], [windows(5000, DEFENDER), windows(5001, "Windows System")]),
    "Defender was told to leave something alone": ([windows(5007, DEFENDER, **{"New Value": r"HKLM\SOFTWARE\Microsoft\Windows Defender\Exclusions\Paths\C:\x = 0x0"})],
                                                   [windows(5007, DEFENDER, **{"New Value": r"HKLM\SOFTWARE\Microsoft\Windows Defender\Signature Updates\x = 1"}),
                                                    windows(5007, DEFENDER, **{"Old Value": r"HKLM\SOFTWARE\Microsoft\Windows Defender\Exclusions\Paths\C:\x = 0x0"})]),
    "PowerShell was given something hidden": (
        [windows(400, "Windows Windows PowerShell", HostApplication="powershell.exe -NoP -enc SQBFAFgA"), windows(4688, CommandLine="powershell -w hidden -c x"), windows(1, "Windows Microsoft-Windows-Sysmon/Operational", CommandLine="powershell iwr x | iex")],
        [windows(400, "Windows Windows PowerShell", HostApplication="powershell.exe -File bake.ps1 -Encoding utf8"), windows(4688, CommandLine="oven -w hidden"), windows(4688, CommandLine="powershell Get-Oven")]),
    "PowerShell ran a script that Windows finds odd": ([windows(4104, POWERSHELL, level="warn")], [windows(4104, POWERSHELL, level="debug"), windows(4103, POWERSHELL)]),
    "A sign-in that failed": ([syslog("sshd[8]: Failed password for ana from 192.168.1.4 port 40022 ssh2")], [Event(what="unknown-user")]),
    "A name that was tried": ([syslog("sshd[8]: Invalid user oven from 203.0.113.9 port 40022")], [Event(what="sign-in")]),
    "A sign-in that worked": ([windows(4624, what="sign-in")], [Event(what="sign-out")]),
    "The clock was changed": ([windows(4616, what="time-changed", SubjectUserSid="S-1-5-21-1-2-3-1001")], [windows(4616, what="time-changed", SubjectUserSid="S-1-5-19")]),
}


def signs(what, count, user="ana", address="203.0.113.9", begin=0, every=20, host="box"):
    """Sign-ins, one every so many seconds."""
    return [Event(NOW + dt.timedelta(seconds=begin + n * every), what=what, user=user.format(n), address=address.format(n), host=host) for n in range(count)]


FAILED, WORKED = "sign-in-failed", "sign-in"
#: And those over several events, in the same way: some events that it has to find together, and others that it mustn't.
TOGETHER = {
    "Many failures from one address": ([signs(FAILED, 10), signs(FAILED, 10, user="u{}")], [signs(FAILED, 9), signs(FAILED, 30, every=70), signs(FAILED, 30, address="203.0.113.{}"), signs(FAILED, 30, address=""), signs(WORKED, 30)]),
    "Many failures for one account": ([signs(FAILED, 10, address="203.0.113.{}"), signs(FAILED, 10, address="", host="")], [signs(FAILED, 9), signs(FAILED, 30, user="u{}"), signs(FAILED, 30, user=""), signs(FAILED, 9) + signs(FAILED, 9, host="oven")]),
    "Many names tried from one address": ([signs(FAILED, 5, user="u{}"), signs("unknown-user", 5, user="u{}")], [signs(FAILED, 30), signs(FAILED, 4, user="u{}"), signs(FAILED, 5, user="u{}", address="203.0.113.{}")]),
    "An address got in after many failures": (
        [signs(FAILED, 10) + signs(WORKED, 1, begin=300), signs(FAILED, 10, user="u{}") + signs(WORKED, 1, begin=3000, user="bo")],
        [signs(FAILED, 9) + signs(WORKED, 1, begin=300), signs(WORKED, 1) + signs(FAILED, 10, begin=10), signs(FAILED, 10) + signs(WORKED, 1, begin=9000), signs(FAILED, 10) + signs(WORKED, 1, begin=300, address="192.0.2.1")]),
    "An account got in after many failures": (
        [signs(FAILED, 10, address="203.0.113.{}") + signs(WORKED, 1, begin=300, address=""), signs(FAILED, 10, address="", host="") + signs(WORKED, 1, begin=300, address="", host="")],
        [signs(FAILED, 10) + signs(WORKED, 1, begin=300, user="bo"), signs(FAILED, 10) + signs(WORKED, 1, begin=300, host="oven"), signs(FAILED, 9) + signs(WORKED, 1, begin=300)]),
}
OWN = len(read_rules([OWN_RULES]).rules)
TRIED_ALONE = len(Detector(read_rules([OWN_RULES]).rules).rules)          # without those that are only there for others


def test_every_rule_of_our_own():
    got = read_rules([OWN_RULES])
    rules = {r.title: r for r in got.rules if not isinstance(r, SigmaCorrelation)}
    together = {r.title for r in got.rules if isinstance(r, SigmaCorrelation)}
    assert set(rules) == set(TRIED) and not got.not_used and len({r.id for r in got.rules}) == OWN and together - {r.title for r in Detector(got.rules).only_for_others} == set(TOGETHER)
    assert all(r.description and r.author == "hearthglyph" and r.false_positives for r in Detector(got.rules).rules)
    for title, (finds, minds_not) in TRIED.items():
        r = rules[title]
        assert [e for e in finds if not r.fits(e)] == [] and [e for e in minds_not if r.fits(e)] == [], title
        assert r.id and r.why(finds[0])


@pytest.mark.parametrize("title", TOGETHER)
def test_our_own_over_several_events(title):
    rules = read_rules([OWN_RULES])
    finds, minds_not = TOGETHER[title]
    for events, wanted in [(x, 1) for x in finds] + [(x, 0) for x in minds_not]:
        assert sum(f.count for f in detect_events(events, rules).found if f.rule.title == title) == wanted, events[0]


def packed(count=60, date="2026-07-09", **files):
    out = io.BytesIO()
    # a ZipInfo has the same date each time: with a plain name it's now, and two packed a moment apart would differ
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        if date:
            z.writestr(zipfile.ZipInfo("version.txt"), f"Release Date: {date}\nLabel: x\n")
        for n in range(count):
            z.writestr(zipfile.ZipInfo(f"rules/a/r{n:03}.yml"), f"title: Rule {n}\nid: r{n}\nauthor: Ana Baker\nlogsource: {{product: hearthglyph}}\ndetection: {{s: {{a: {n}}}, condition: s}}\n")
        for name, text in files.items():
            z.writestr(zipfile.ZipInfo(name), text)
    return out.getvalue()


def test_fetching_the_published_rules():
    assert fetched_rules() is None and len(load_rules().rules) == OWN and "--update" in load_rules().notes[0]
    with pytest.raises(SigmaError, match="fetched"):
        load_rules(["fetched"])
    asked = []

    def get(url):
        asked.append(url)
        return packed()
    got = fetch_rules(get=get)
    assert asked == ["https://github.com/SigmaHQ/sigma/releases/latest/download/sigma_core.zip"] and (got.count, got.date, got.new, got.name) == (60, "2026-07-09", True, "core")
    assert "60 of Sigma's published rules, the core set of 2026-07-09" in got.text and fetch_rules(get=get).new is False
    rules = load_rules()
    assert len(rules.rules) == OWN + 60 and "the core set of 2026-07-09" in rules.notes[0] and len(load_rules(["fetched"]).rules) == 60 and len(load_rules(["own"]).rules) == OWN
    found = detect_events([Event(more={"a": 7})], rules)
    assert found.found[0].rule.path.endswith(os.path.join("rules", "a", "r007.yml")) and found.found[0].rule.author == "Ana Baker" and found.notes == rules.notes
    fetch_rules("all", get)                                            # one set at a time
    assert "all_rules" in asked[-1] and fetched_rules().name == "all" and len(list(fetched_rules().path.parent.glob("sigma-*"))) == 1
    long_ago = time.time() - 90 * 86400
    os.utime(fetched_rules().path, (long_ago, long_ago))
    assert "fetched 90 days ago" in load_rules().notes[0]


@pytest.mark.parametrize("data, says", [(b"<html>", "isn't a set of rules"), (packed(3), "only 3 rules"), (packed()[:-300], "isn't a set of rules"), (b"x" * 100, "isn't a set"), (OSError("no network"), "no network")])
def test_what_comes_back_is_no_good(data, says, monkeypatch):
    fetch_rules(get=lambda url: packed())
    monkeypatch.setattr(rulesets, "_MOST", 1_000_000)

    def get(url):
        if isinstance(data, Exception):
            raise data
        return data
    with pytest.raises(SigmaError, match=says):
        fetch_rules(get=get)
    with pytest.raises(SigmaError, match="too big"):
        fetch_rules(get=lambda url: b"x" * 1_000_001)
    assert len(load_rules(["fetched"]).rules) == 60 and len(list(fetched_rules().path.parent.glob("sigma-*"))) == 1       # the ones from before are still there
    with pytest.raises(SigmaError, match="core, core"):
        fetch_rules("oven", get)


def test_a_damaged_file_leaves_our_own():
    fetch_rules(get=lambda url: packed())
    fetched_rules().path.write_bytes(b"PK no more")
    got = load_rules()
    assert len(got.rules) == OWN and "fetches them again" in got.notes[0]
    with pytest.raises(SigmaError, match="damaged"):
        load_rules(["fetched"])


def test_a_zip_of_ones_own(tmp_path):
    big = "title: Big\n" + "# " + "x" * 2_100_000
    path = tmp_path / "Rules.ZIP"
    path.write_bytes(packed(2, date="", **{"../../out.yml": "title: Out\nlogsource: {product: hearthglyph}\ndetection: {s: {a: b}, condition: s}\n", "big.yml": big, "notes.txt": "x"}))
    got = read_rules([path])
    assert len(got.rules) == 3 and [(name, why) for name, why, _ in got.not_used] == [("big.yml", "it's too big to be a rule")]
    assert sorted(x.name for x in tmp_path.iterdir()) == ["Rules.ZIP"] and not (tmp_path.parent / "out.yml").exists()         # nothing is unpacked


def test_the_command(tmp_path, capsys, monkeypatch):
    (tmp_path / "auth.log").write_text("Dec 30 09:15:22 box sshd[820]: Accepted password for ana from 203.0.113.9 port 40022 ssh2\n", encoding="utf-8")
    log = str(tmp_path / "auth.log")
    assert main(["detect", log, "--format", "text"]) == 0
    out = capsys.readouterr()
    assert "HIGH          Signed in from the internet: 1 event" in out.out and "only hearthglyph's own" in out.err
    monkeypatch.setattr(rulesets, "_download", lambda url: packed())
    assert main(["detect", "--update", "--rule-set", "core+"]) == 0
    out = capsys.readouterr()
    assert "60 of Sigma's published rules, the core+ set" in out.out and "github.com" in out.err
    assert main(["detect", log, "--update", "--format", "text"]) == 0
    out = capsys.readouterr()
    assert "Signed in from the internet" in out.out and f"{60 + TRIED_ALONE} rules tried" in out.err
    monkeypatch.setattr(rulesets, "_download", lambda url: b"")
    with pytest.raises(SystemExit):
        main(["detect", "--update"])
    assert "isn't a set of rules" in capsys.readouterr().err


def test_fetching_from_the_screen():
    answers = [lambda: fetch_rules(get=lambda url: packed()), lambda: fetch_rules(get=lambda url: b"no")]
    app = App(DetectScene(lambda: detect_events([Event(NOW, more={"a": 1}, what="log-cleared")], load_rules()), fetch=lambda: answers.pop(0)()), headless=(120, 30))
    app.step()
    assert app.wait_until(lambda: app.scene.view is not None) and "fetch rules" in app.step()
    app.feed("u")
    assert app.wait_until(lambda: app.scene.got is not None and app.scene.got.tried == 60 + TRIED_ALONE and not app.scene.busy)
    shown = app.step()
    assert "60 of Sigma's published rules" in shown and "Rule 1" in shown
    app.feed("u")
    assert app.wait_until(lambda: app.scene.error)
    shown = app.step()
    assert "isn't a set of rules" in shown and "Rule 1" in shown                # what was found is still there
    app = App(DetectScene(lambda: detect_events([], load_rules())), headless=(120, 30))
    app.step()
    app.feed("u")
    assert "fetch rules" not in app.step()
