"""Sigma rules: read, tried on events, and hearthglyph detect."""
import base64
import csv
import datetime as dt
import io
import json
import os
import random
import subprocess
import sys

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench.detect import Detector, detect_events, detect_logs, detections_csv
from hearthglyph.bench.detect_ui import DetectScene, FoundScene, UnusedScene
from hearthglyph.bench.logs import Event, LogFile
from hearthglyph.bench.logstore import LogStore
from hearthglyph.bench.sigma import SigmaError, parse_rules, read_rules
from hearthglyph.term import App
from hearthglyph.term.logs import QueryError

NOW = dt.datetime(2026, 12, 31, 23, 30, tzinfo=dt.timezone.utc)
SYSMON = "Windows Microsoft-Windows-Sysmon/Operational"
AUTH = """\
Dec 30 09:15:22 server sshd[820]: Invalid user admin from 203.0.113.9 port 40022
Dec 30 09:15:24 server sshd[820]: Failed password for invalid user admin from 203.0.113.9 port 40022 ssh2
Dec 30 09:16:00 server sudo:      ana : TTY=pts/0 ; PWD=/home/ana ; USER=root ; COMMAND=/usr/bin/apt update
"""


def rule(detection, source="product: hearthglyph", more=""):
    body = "\n".join("  " + x for x in detection.strip("\n").split("\n"))
    rules, not_used = parse_rules(f"title: A rule\nlogsource: {{{source}}}\ndetection:\n{body}\n{more}")
    if not_used:
        raise SigmaError(not_used[0][1])
    return rules[0]


def field(key, value, **more):
    """Whether a field that has ``more`` fits a value, written as in a rule."""
    return rule(f"s:\n  {key}: {value}\ncondition: s").fits(Event(when=NOW, more=more))


@pytest.mark.parametrize("key, value, has, fits", [
    ("a", "Oven", "oVEN", True), ("a", "Oven", "ovens", False), ("a", "'ov*n'", "ov x en", True), ("a", "'ov?n'", "oven", True), ("a", "'ov?n'", "ovn", False), ("a", r"'c:\x\*.exe'", r"C:\X*.exe", True),
    ("a", r"'c:\x\\*.exe'", r"C:\X\y.exe", True), ("a", r"'\\host\x'", r"\host\x", True), ("a", "'*b*a*'", "ab", False), ("a", "'ab*ba'", "aba", False), ("a", "12", 12, True), ("a", "'12'", 12, True),
    ("a", "true", True, True), ("a|contains", "ve", "oVen", True), ("a|startswith", "'ov'", "Oven", True), ("a|endswith", r"'\x.exe'", r"C:\X.EXE", True), ("a|endswith", r"'\x.exe'", r"C:\xx.exe", False),
    ("a|contains|all", "[b, c]", "cb", True), ("a|contains|all", "[b, d]", "cb", False), ("a|contains", "[b, d]", "cb", True), ("a|cased", "Oven", "oven", False), ("a|contains|cased", "Ov", "Oven", True),
    ("a|neq", "x", "y", True), ("a|neq", "[x, y]", "y", False), ("a|exists", "true", "x", True), ("a|exists", "false", "x", False), ("b|exists", "false", "x", True), ("b", "null", "x", True), ("a", "null", "x", False),
    ("b", "''", "x", True), ("a", "'*'", "x", True), ("b", "'*'", "x", False), ("b", "'-'", "x", True), ("a|re", r"'^o.{2}n$'", "oven", True), ("a|re", "OVEN", "oven", False), ("a|re|i", "OVEN", "oven", True),
    ("a|cidr", "192.0.2.0/24", "192.0.2.9", True), ("a|cidr", "192.0.2.0/24", "::ffff:192.0.2.9", True), ("a|cidr", "[10.0.0.0/8, 'fe80::/10']", "fe80::1%en0", True), ("a|cidr", "10.0.0.0/8", "oven", False),
    ("a|gt", "5", "6", True), ("a|gte", "6", 6, True), ("a|lt", "5", "x", False), ("a|lte", "5", 5.0, True), ("a|contains|windash", "' -enc '", "x /ENC y", True), ("a|contains|windash", "' /enc '", "x \u2013enc y", True),
    ("a|contains", "' -enc '", "x /enc y", False), ("a|contains|windash", "'a-b'", "a/b", False), ("a|base64", "oven", base64.b64encode(b"oven").decode(), True), ("a|base64", "oven", "x", False),
    ("a|wide|base64", "oven", base64.b64encode("oven".encode("utf-16-le")).decode(), True), ("a|fieldref", "c", "x", False), ("a", "[x, y]", "Y", True)])
def test_values(key, value, has, fits):
    assert field(key, value, a=has) is fits


def test_base64_wherever_it_begins():
    for before in ("", "a", "ab", "abc"):
        for after in ("", "x", "xy"):
            coded = base64.b64encode((before + "bake bread" + after).encode("utf-16-le")).decode()
            assert field("a|wide|base64offset|contains", "bake bread", a=f"-e {coded}")
            assert field("a|base64offset|contains", "bake bread", a=base64.b64encode((before + "bake bread" + after).encode()).decode())
    assert not field("a|base64offset|contains", "bake bread", a=base64.b64encode(b"bake breed").decode())


def test_a_field_against_another_and_the_clock():
    assert field("a|fieldref", "c", a="X", c="x") and not field("a|fieldref", "c", a="x", c="y") and not field("a|fieldref", "c")
    assert field("a|endswith|fieldref", "c", a="/bin/oven", c="oven")
    assert field("time|hour", "23") and field("time|hour|gte", "22") and not field("time|hour|lt", "6") and field("t|month", "12", t="2026-12-30 10:00:00")


CONDITIONS = """\
sel_a: {a: 1}
sel_b: {b: 1}
not_c: {c: 1}
_d: {d: 1}
"""


@pytest.mark.parametrize("condition, test", [
    ("sel_a", lambda a, b, c, d: a), ("not sel_a", lambda a, b, c, d: not a), ("sel_a and not not_c", lambda a, b, c, d: a and not c), ("sel_a or sel_b and not_c", lambda a, b, c, d: a or b and c),
    ("(sel_a or sel_b) and not_c", lambda a, b, c, d: (a or b) and c), ("1 of sel_*", lambda a, b, c, d: a or b), ("all of sel_*", lambda a, b, c, d: a and b), ("1 of them", lambda a, b, c, d: a or b or c),
    ("all of them", lambda a, b, c, d: a and b and c), ("sel_a AND NOT 1 of not_*", lambda a, b, c, d: a and not c), ("not (sel_a or _d)", lambda a, b, c, d: not (a or d)), ("any of sel_*", lambda a, b, c, d: a or b),
    ("not not sel_a", lambda a, b, c, d: a), ("[sel_a, sel_b]", lambda a, b, c, d: a or b)])
def test_conditions(condition, test):
    r = rule(CONDITIONS + f"condition: {condition}")
    for n in range(16):
        on = [bool(n >> i & 1) for i in range(4)]
        assert r.fits(Event(more={k: int(v) for k, v in zip("abcd", on)})) == bool(test(*on)), on


def test_lists_and_keywords():
    r = rule("s:\n  - a: 1\n    b: 2\n  - c: 3\ncondition: s")
    assert r.fits(Event(more={"a": 1, "b": 2})) and r.fits(Event(more={"c": 3})) and not r.fits(Event(more={"a": 1}))
    words = rule("k: [too hot, 'smo?e']\ncondition: k")
    assert words.fits(Event(message="oven TOO HOT!")) and words.fits(Event(raw="a smoke")) and words.fits(Event(more={"x": "smoke"})) and not words.fits(Event(message="too"))
    both = rule("k:\n  '|all': [oven, hot]\ncondition: k")
    assert both.fits(Event(message="hot oven")) and not both.fits(Event(message="oven"))


@pytest.mark.parametrize("detection, says", [
    ("s: {a|soft: 1}\ncondition: s", "soft isn't known"), ("s: {a|expand: '%Admins%'}\ncondition: s", "%Admins%"), ("s: {a: 1}\ncondition: t", "called t"), ("s: {a: 1}\ncondition: 1 of t*", r"called t\*"),
    ("s: {a: 1}\ncondition: s and", "missing"), ("s: {a: 1}\ncondition: (s", "never closed"), ("s: {a: 1}\ncondition: s s", "wasn't expected"), ("s: {a: 1}\ncondition: s | count() > 5", "given up"),
    ("s: {a: 1}\ntimeframe: 5m\ncondition: s", "given up"), ("s: {a: 1}", "no condition"), ("s: {}\ncondition: s", "empty"), ("s: {a: []}\ncondition: s", "empty"), ("s: {a|cidr: oven}\ncondition: s", "network"),
    ("s: {a|re: '(?=x)'}\ncondition: s", "ahead"), ("s: {a|gt: x}\ncondition: s", "number"), ("s: {a|wide: x}\ncondition: s", "base64"), ("s: {a|base64: 'x*'}\ncondition: s", r"\* or \?"),
    ("s: {a: {b: 1}}\ncondition: s", "maps"), ("s: {a|i: x}\ncondition: s", "goes with re"), ("s: {a: 1}\ncondition: " + "(" * 90 + "s" + ")" * 90, "brackets")])
def test_what_it_refuses(detection, says):
    with pytest.raises(SigmaError, match=says):
        rule(detection)


def test_what_kind_of_log_it_is_for():
    for source, says in (("product: aws, service: cloudtrail", "aws cloudtrail"), ("product: windows, service: oven", "windows oven"), ("category: ''", "doesn't say"), ("product: hearthglyph, category: x", "only service")):
        with pytest.raises(SigmaError, match=says):
            rule("s: {a: 1}\ncondition: s", source)
    only = rule("s: {heat|gt: 200}\ncondition: s", "product: hearthglyph, service: oven")
    assert only.fits(Event(log="oven", more={"heat": 250})) and not only.fits(Event(log="kiln", more={"heat": 250}))


def test_a_program_starting_on_windows():
    r = rule("s:\n  Image|endswith: '\\cmd.exe'\n  ParentImage|endswith: '\\oven.exe'\n  IntegrityLevel: High\n  User|contains: ana\ncondition: s", "category: process_creation, product: windows")
    sysmon = Event(log=SYSMON, more={"event": 1, "Image": r"C:\cmd.exe", "ParentImage": r"C:\oven.exe", "IntegrityLevel": "High", "User": r"PC\Ana"})
    security = Event(log="Windows Security", more={"event": 4688, "NewProcessName": r"C:\cmd.exe", "ParentProcessName": r"C:\oven.exe", "MandatoryLabel": "S-1-16-12288", "SubjectUserName": "ana"})
    assert r.fits(sysmon) and r.fits(security) and r.for_log == "programs starting on Windows"
    assert not r.fits(Event(log=SYSMON, more={**sysmon.more, "event": 5})) and not r.fits(Event(log="system log", more=sysmon.more))


def test_windows_own_fields():
    raw = "<Event><System><Provider Name='Microsoft-Windows-Oven' Guid='x'/><Level>2</Level><Keywords>0x8010000000000000</Keywords></System></Event>"
    e = Event(log="Windows System", host="PC", program="Oven", raw=raw, more={"event": 7, "data1": "too hot", "Threat Name": "Soot"})
    r = rule("s:\n  Provider_Name: Microsoft-Windows-Oven\n  EventID: 7\n  Channel: System\n  Computer: pc\n  Level: 2\n  Keywords: '0x8010000000000000'\n  Data|contains: hot\n  ThreatName: soot\ncondition: s",
             "product: windows, service: system")
    assert r.fits(e)
    assert rule("s: {Provider_Name: Microsoft-Windows-Oven}\ncondition: s", "product: windows").fits(Event(log="Windows System", program="Oven"))
    gone = rule("s: {EventType: x}\ncondition: not s", "product: windows, category: registry_delete")
    assert gone.fits(Event(log=SYSMON, more={"event": 12, "EventType": "DeleteKey"})) and not gone.fits(Event(log=SYSMON, more={"event": 12, "EventType": "CreateKey"}))


def test_web_and_linux():
    line = '203.0.113.9 - - [30/Dec/2026:10:00:00 +0000] "GET /../etc/passwd?x=1 HTTP/1.1" 404 12 "-" "curl/8"'
    web, = LogFile([line], name="access.log")
    r = rule("s:\n  cs-method: GET\n  cs-uri-query|contains: etc/passwd\n  cs-uri-stem|endswith: passwd\n  sc-status: 404\n  cs-user-agent|startswith: curl\n  c-ip: 203.0.113.9\ncondition: s", "category: webserver")
    assert r.fits(web) and not r.fits(Event(log="system log", more=web.more))
    said = list(LogFile(AUTH.splitlines(), name="auth.log"))
    ssh = rule("k: ['Failed password']\ncondition: k", "product: linux, service: sshd")
    assert [ssh.fits(e) for e in said] == [False, True, False]


RULES = """\
title: Names tried
id: 11111111-1111-4111-8111-111111111111
status: test
description: Somebody tried a name that isn't there.
author: Ana Baker
references: [https://example.com/names]
logsource: {product: hearthglyph}
detection:
  tried: {what: [unknown-user, sign-in-failed]}
  usual: {user|startswith: test}
  condition: tried and not usual
falsepositives: [Typing mistakes]
level: high
---
title: Administrator rights
logsource: {product: linux, service: sudo}
detection:
  s: {program: sudo}
  condition: s
level: low
---
title: From the cloud
logsource: {product: aws}
detection: {s: {a: 1}, condition: s}
---
title: For Windows
logsource: {product: windows, service: security}
detection: {s: {EventID: 1}, condition: s}
---
title: Many of them
correlation: {type: event_count}
"""


@pytest.fixture
def place(tmp_path, monkeypatch):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "rules" / "more").mkdir(parents=True)
    (tmp_path / "rules" / "all.yml").write_text(RULES, encoding="utf-8")
    (tmp_path / "auth.log").write_text(AUTH, encoding="utf-8")
    return tmp_path


def test_reading_a_folder(place):
    more = place / "rules" / "more"
    (more / "same.yaml").write_text(RULES.split("---")[0], encoding="utf-8")                      # there twice, and used once
    (more / "other.yml").write_text(RULES.split("---")[0].replace("tried and", "tried or"), encoding="utf-8")
    (more / "broken.yml").write_text("title: [", encoding="utf-8")
    (more / "bytes.yml").write_bytes(b"title: \xff")
    (more / "settings.yml").write_text("a: 1", encoding="utf-8")
    got = read_rules([place / "rules"])
    assert [r.title for r in got.rules] == ["Names tried", "Administrator rights", "For Windows"] and got.others == 1
    why = dict((name, why) for name, why, _ in got.not_used)
    assert "aws" in why["From the cloud"] and "rules: the names" in why["Many of them"] and "same id" in why["Names tried"] and "never closed" in why["broken.yml"] and "UTF-8" in why["bytes.yml"]
    assert sum(n for _, n in got.reasons) == 5
    for name, says in (("nothing", "No such file|cannot find"), ("auth.log", "auth.log: ")):
        with pytest.raises(SigmaError, match=says):
            read_rules([place / name])
    (place / "empty").mkdir()
    with pytest.raises(SigmaError, match="no rules there"):
        read_rules([place / "empty"])


def test_what_rules_find_and_why(place):
    got = detect_logs([place / "auth.log"], read_rules([place / "rules"]))
    assert [(f.rule.title, f.count) for f in got.found] == [("Names tried", 2), ("Administrator rights", 1)] and got.read == 3 and got.tried == 3
    hit = got.found[0].hits[0]
    assert [(r.part, r.field, r.value, r.test) for r in hit.why] == [("tried", "what", "unknown-user", "is unknown-user")] and got.found[0].hosts == {"server": 2}
    assert got.found[0].first < got.found[0].last and [r.title for r in got.without] == ["For Windows"] and "2 rules found something" in got.summary
    assert [f.rule.title for f in detect_logs([place / "auth.log"], read_rules([place / "rules"]), "medium").found] == ["Names tried"]
    assert detect_logs([place / "auth.log"], read_rules([place / "rules"]), where="user = ana").count == 1
    with pytest.raises(QueryError, match="usr"):
        detect_logs([place / "auth.log"], read_rules([place / "rules"]), where="usr = ana")


def test_a_long_value_is_shown_where_it_matters():
    r = rule("s: {a|contains: needle}\ncondition: s")
    shown = r.why(Event(more={"a": "x" * 5000 + " needle " + "y" * 5000}))[0].shown(60)
    assert "needle" in shown.partition(": ")[2] and len(shown) < 100


def test_only_the_last_of_many_are_kept():
    r = rule("s: {a: 1}\ncondition: s")
    got = detect_events((Event(when=NOW + dt.timedelta(seconds=n), more={"a": 1}) for n in range(1500)), [r])
    assert got.found[0].count == 1500 and len(got.found[0].hits) == 1000 and got.found[0].hits[-1].event.when == NOW + dt.timedelta(seconds=1499)


def test_a_rule_that_takes_too_long_is_given_up():
    slow, fine = rule("s: {a|re: '(a|b)*a(a|b){300}c'}\ncondition: s"), rule("s: {a|startswith: a}\ncondition: s", more="id: fine")
    r = random.Random(1)
    events = [Event(more={"a": "a" + "".join(r.choice("ab") for _ in range(60_000))}) for _ in range(2)]
    got = detect_events(events, [slow, fine])
    assert [f.rule.id for f in got.found] == ["fine"] and got.found[0].count == 2 and "too long" in got.problems[0] and len(got.problems) == 1


def test_looking_up_by_a_programs_name_loses_nothing():
    """Most rules are only tried on programs with the right name: what's found is the same as without that."""
    r = random.Random(3)
    names, tests = ["cmd.exe", "oven.exe", "x.exe"], ["Image|endswith: '\\cmd.exe'", "Image|endswith: ['\\oven.exe', '\\x.exe']", "Image|contains: oven", "Image: 'C:\\cmd.exe'", "Image|endswith: exe", "Image|neq: 'C:\\x.exe'",
                                                      "Image|endswith|cased: '\\cmd.exe'", "Image: ['C:\\x.exe', null]", "Image|contains|all: [c, d]", "P|endswith: '\\cmd.exe'", "Image: 'C:\\*\\cmd.exe'", "Image|endswith: '\\'"]
    rules = []
    for n in range(300):
        parts = "".join(f"s{i}:\n  {r.choice(tests)}\n  {r.choice(tests).replace('Image', 'Q')}\n" if r.random() < .3 else f"s{i}:\n  - {r.choice(tests)}\n  - {r.choice(tests)}\n" for i in range(3))
        condition = r.choice(["s0 and s1", "s0 or s1", "s0 and not s1", "1 of s*", "all of s*", "not s0", "s0 and (s1 or s2)"])
        rules.append(rule(parts + f"condition: {condition}", "product: windows, category: process_creation"))
    whole = Detector(rules)
    some = [Event(log=SYSMON, more={"event": 1, **{k: r.choice(["C:\\", "", "C:\\a\\", "D:\\"]) + r.choice(names + ["CMD.EXE", ""]) for k in ("Image", "P", "Q") if r.random() < .8}}) for _ in range(200)]
    for e in some:
        assert [h.rule for h in whole.check(e)] == [x for x in rules if x.fits(e)]


def test_the_command(place, capsys):
    where = [str(place / "auth.log"), "--rules", str(place / "rules")]
    assert main(["detect", *where, "--format", "text"]) == 0
    out, err = capsys.readouterr()
    assert "HIGH          Names tried: 2 events" in out and "rule by Ana Baker" in out and "· what is unknown-user" in out and "3 rules tried on 3 events" in err and "2 rules can't be used" in err
    assert main(["detect", *where, "--format", "json", "--at-least", "high"]) == 0
    got, = json.loads(capsys.readouterr().out)
    assert got["count"] == 2 and got["events"][0]["why"][0]["field"] == "what" and got["events"][0]["user"] == "admin"
    assert main(["detect", *where, "--format", "csv"]) == 0
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert len(rows) == 3 and rows[0]["rule_author"] == "Ana Baker"
    assert main(["detect", *where, "--unused"]) == 0
    assert "aws" in capsys.readouterr().out
    assert main(["detect", *where, "--format", "text", "--at-least", "critical"]) == 1
    capsys.readouterr()
    with LogStore() as store:
        store.add_logs([place / "auth.log"])
    assert main(["detect", "--stored", "--rules", str(place / "rules"), "--format", "text"]) == 0
    assert "Names tried: 2 events" in capsys.readouterr().out


def test_what_is_printed_to_a_file_on_windows(place):
    """There it's in an old encoding, unless Python is told otherwise."""
    log = place / "odd.log"
    log.write_text(AUTH.replace("Invalid user admin", "Invalid user \u732b"), encoding="utf-8")
    done = subprocess.run([sys.executable, "-m", "hearthglyph", "detect", str(log), "--rules", str(place / "rules"), "--format", "text"], capture_output=True, timeout=60,
                          env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
    assert done.returncode == 0 and b"Invalid user \\u732b" in done.stdout and b"Names tried" in done.stdout


@pytest.mark.parametrize("args, says", [(["x.log", "--rule-set", "core"], "go together"), (["x.log", "--rules", "nowhere"], "nowhere"), (["x.log", "--stored", "--rules", "x"], "without files"), (["--store-file", "x", "--rules", "x"], "--stored"),
                                        (["x.log", "--rules", "x", "--format", "markdown"], "text, json or csv")])
def test_what_the_command_refuses(args, says, capsys, place):
    with pytest.raises(SystemExit):
        main(["detect", *args])
    assert says in capsys.readouterr().err


def test_a_spreadsheet_doesnt_run_it():
    r = rule("s: {a: 1}\ncondition: s")
    assert "'=1+1" in detections_csv(detect_events([Event(message="=1+1", more={"a": 1})], [r]))


def test_the_screens(place):
    rules = read_rules([place / "rules"])
    app = App(DetectScene(lambda: detect_logs([place / "auth.log"], rules)), headless=(110, 30))
    app.step()
    assert app.wait_until(lambda: app.scene.view is not None)
    shown = app.step()
    assert "2 rules found something" in shown and "Names tried" in shown and "by Ana Baker" in shown and "1 rule had nothing to look at" in shown
    app.feed("enter")
    shown = app.step()
    assert isinstance(app.scene, FoundScene) and "tried and not usual" in shown and "Failed password" in shown and "✓ what is sign-in-failed" in shown and "Typing mistakes" in shown
    app.feed("up")
    assert "✓ what is unknown-user" in app.step()
    app.feed("enter")
    assert "As the log had it" in app.step()
    app.feed("escape", "escape", "n")
    shown = app.step()
    assert isinstance(app.scene, UnusedScene) and "the Security log on Windows: For Windows" in shown and "aws" in shown
    app.feed("escape")
    app.step()
    assert isinstance(app.scene, DetectScene)


def test_a_screen_with_nothing_and_with_trouble():
    app = App(DetectScene(detect_events([], [])), headless=(80, 20))
    assert "nothing found" in app.step()
    app.feed("enter", "n")
    assert "Every rule was used" in app.step()

    def no():
        raise SigmaError("no such rules")
    app = App(DetectScene(no), headless=(80, 20))
    app.step()
    assert app.wait_until(lambda: app.scene.error)
    assert "✖ no such rules" in app.step()
