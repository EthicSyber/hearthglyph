"""The workshop for detection rules: a rule tried on a sample, the editor, rules of your own that are kept, and the template."""
import datetime as dt
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench.alerts import Watcher
from hearthglyph.bench.alerts_ui import AlertScene
from hearthglyph.bench.detect import detect_events
from hearthglyph.bench.detect_ui import DetectScene, FoundScene
from hearthglyph.bench.detectedit import DETECT_STARTS, DetectEditor, new_rule
from hearthglyph.bench.logs import Event, Reading
from hearthglyph.bench.logs_ui import EventScene
from hearthglyph.bench.logstore import LogStore
from hearthglyph.bench.respond import load_responses, responses_folder
from hearthglyph.bench.rulesets import OWN_RULES, forget_rules, keep_rules, kept_folder, kept_rules, load_rules, rule_text, rules_stamp
from hearthglyph.bench.sigma import SigmaError, parse_rules, read_rules
from hearthglyph.bench.tryrule import exceptions, leave_out, log_sample, rule_from_event, try_rules
from hearthglyph.errors import StorageError
from hearthglyph.term import App

START = dt.datetime(2026, 12, 20, 8, tzinfo=dt.timezone.utc)
RULE = """title: Wrong
logsource:
  product: hearthglyph
detection:
  wrong:
    what: sign-in-failed
  condition: wrong
"""


def ev(n, seconds=60.0, **more):
    return Event(**{"when": START + dt.timedelta(seconds=n * seconds), "host": "ash", "program": "sshd", "what": "sign-in-failed", "user": "ana", "message": f"wrong {n}", "log": "system log",
                    "raw": f"raw {n}", **more})


def one(text, events):
    return try_rules(parse_rules(text)[0], events).tried[0]


# ------------------------------------------------------------------ trying a rule
def test_what_a_trial_says():
    got = one(RULE, [ev(n, what="sign-in-failed" if n == 5 else "sign-in") for n in range(61)])
    assert (got.looked, got.found.count, got.alerts, got.seconds) == (61, 1, 1, 3600) and got.warnings == []
    assert got.said == "It goes off 1 time in 1 h, for 1 of 61 events of its kind"
    assert one(RULE, [ev(0, what=""), ev(9, what="")]).said == "Nothing found in 9 min, in 2 events of the kind it's for"
    none = one(RULE.replace("  product: hearthglyph", "  product: windows\n  service: security"), [ev(0)])
    assert none.looked == 0 and none.said.startswith("Not tried: it's for the Security log on Windows")
    assert one(RULE, []).said.startswith("Not tried") and try_rules([], [ev(0)]).tried == []


def test_the_same_thing_again_is_one_alert_as_in_the_store(tmp_path):
    some = [ev(n, 3600, user=("ana", "ben")[n % 2]) for n in range(30)] + [ev(n, 3600) for n in range(80, 83)]
    got = one(RULE, some)
    with LogStore(tmp_path / "x.db") as store:
        watcher = Watcher(store, parse_rules(RULE)[0])
        store.add(some)
        while watcher.step()[1]:
            pass
        assert got.alerts == len(store.alerts()) == 3
    assert "3 alerts, as the same thing again within a day is one" in got.said


def test_it_warns_of_a_rule_that_goes_off_all_the_time():
    assert one(RULE, [ev(n) for n in range(100)]).warnings == ["It finds every event of its kind, so it says nothing about any of them"]
    some = [ev(n, what="sign-in-failed" if n % 2 else "") for n in range(100)]
    assert one(RULE, some).warnings == ["It finds 50% of the events of its kind: that's what usually happens here, not what stands out"]
    many = [ev(n, 30, what="sign-in-failed" if n % 20 == 0 else "", user=f"u{n}") for n in range(2880)]
    assert one(RULE, many).warnings == ["It would raise about 144 alerts a day, and nobody looks at that many"]
    same = [ev(n, 10, what="sign-in-failed" if n % 20 == 0 else "") for n in range(8640)]
    assert one(RULE, same).warnings == ["It would go off about 432 times a day, so its alerts would never be quiet"]
    assert one(RULE, [ev(n, 1, what="sign-in-failed" if n % 20 == 0 else "", user=f"u{n}") for n in range(600)]).warnings == []          # ten minutes are too few to say


def test_a_rule_over_several_events():
    text = RULE.replace("title: Wrong", "title: Wrong\nname: wrong") + "---\ntitle: Many\ncorrelation:\n  type: event_count\n  rules: wrong\n  group-by: [host]\n  timespan: 10m\n  condition:\n    gte: 5\n"
    got = one(text, [ev(n) for n in range(8)])
    assert got.rule.title == "Many" and got.found.count == 1 and got.looked == 8 and "1 time in 7 min" in got.said
    fields = {x.field: x for x in exceptions(got.found)}
    assert fields["user"].value == "ana"
    out = leave_out(text, parse_rules(text)[0][0], fields["user"])
    assert one(out, [ev(n) for n in range(8)]).found.count == 0


@pytest.mark.parametrize("value", ["backup", "C:\\Program Files\\x\\", "\\\\host\\share", "a*b?c", "it's", "x\\*y", "a: b # c", "yes", "12"])
def test_an_exception(value):
    some = [ev(n, user=value if n % 3 else "ana") for n in range(9)]
    got = one(RULE, some)
    most = exceptions(got.found, got.found.hits[1])[0]
    assert (most.field, most.value, most.count, most.of) == ("user", value, 6, 9) and most.text.endswith(": 6 of 9")
    out = leave_out(RULE, got.rule, most)
    assert one(out, some).found.count == 3 and "condition: wrong and not usual" in out
    last = exceptions(one(out, some).found)[0]
    twice = leave_out(out, parse_rules(out)[0][0], last)
    assert "wrong and not usual and not usual2" in twice and one(twice, some).found.count == 0


def test_an_exception_in_other_ways_of_writing():
    some = [ev(0)]
    what = exceptions(one(RULE, some).found)[0]
    either = RULE.replace("  condition: wrong", "  other:\n    user: ben\n  condition: wrong or other")
    assert "condition: (wrong or other) and not usual" in leave_out(either, parse_rules(either)[0][0], what)
    for bad in (RULE.replace("condition: wrong", "condition:\n    - wrong"), RULE.replace("condition: wrong", "condition: >-\n    wrong")):
        with pytest.raises(SigmaError, match="can't be added to"):
            leave_out(bad, parse_rules(bad)[0][0], what)
    quoted = RULE.replace("condition: wrong", "condition: 'wrong'")
    assert "condition: wrong and not usual" in leave_out(quoted, parse_rules(quoted)[0][0], what)
    with pytest.raises(SigmaError):
        leave_out("title: Another\n", parse_rules(RULE)[0][0], what)


@pytest.mark.parametrize("event", [ev(0), ev(0, what=""), ev(0, what="", program="", message="12"), ev(0, what="", program="", message=""), ev(0, what="", program="a'b: *", message="it's * \\? 'so'"),
                                   Event(log="Windows Microsoft-Windows-Sysmon/Operational", program="Sysmon", more={"event": 1, "Image": "C:\\x\\*.exe"}, message="Process Create:\nx"),
                                   Event(log="audit log", what="program-started", program="bash", more={"exe": "/bin/bash"}, message="ran bash"), ev(0, what="", message="a\x1b[2Jb", program="x\ny")])
def test_a_rule_from_an_event_finds_it(event):
    text = rule_from_event(event)
    rules, bad = parse_rules(text)
    assert not bad and rules[0].fits(event) and "\x1b" not in text
    plain = text.replace("    # ", "    ").replace("    Take the # away from what matters too:\n", "")
    assert parse_rules(plain)[0][0].fits(event)                        # and with what's in the comments


def test_the_sample(tmp_path):
    log = tmp_path / "a.jsonl"
    log.write_text("".join(json.dumps({"time": f"2026-12-30T10:00:{n:02}Z", "message": f"m{n}"}) + "\n" for n in range(20)), encoding="utf-8")
    got = log_sample([log], most=5)
    assert [e.message for e in got.events] == [f"m{n}" for n in range(15, 20)] and got.notes[0] == "a.jsonl"
    path = tmp_path / "s.db"
    with LogStore(path) as store:
        store.add([ev(n) for n in range(9)])
    got = log_sample(store=path, most=4)
    assert [e.message for e in got.events] == ["wrong 5", "wrong 6", "wrong 7", "wrong 8"] and got.notes[0] == "the store"


# ------------------------------------------------------------------ rules of your own, kept
def test_rules_that_are_kept():
    assert kept_rules() == ([], []) and not any(r.title == "Wrong" for r in load_rules().rules)
    before = rules_stamp()
    path = keep_rules(RULE)
    assert path == kept_folder() / "wrong.yml" and rules_stamp() != before
    assert [r.title for r in kept_rules()[0]] == ["Wrong"] and any(r.title == "Wrong" for r in load_rules().rules)
    assert [r.title for r in load_rules(["kept"]).rules] == ["Wrong"]
    was = rules_stamp(["kept"])
    keep_rules(RULE + "level: high\n")                                # the same title again takes its place
    assert [r.level for r in kept_rules()[0]] == ["high"] and rules_stamp(["kept"]) != was
    with pytest.raises(SigmaError, match="can't be used"):
        keep_rules(RULE.replace("condition: wrong", "condition: none"))
    with pytest.raises(SigmaError, match="no rule called"):
        forget_rules("none")
    (kept_folder() / "bad.yml").write_text("title: [", encoding="utf-8")
    assert len(kept_rules()[1]) == 1
    assert forget_rules("bad.yml").name == "bad.yml" and forget_rules("WRONG") == path and kept_rules() == ([], [])
    with pytest.raises(SigmaError, match="no rules of yours"):
        load_rules(["kept"])


def test_a_changed_copy_takes_the_place_of_the_rule_its_from():
    own = next(r for r in read_rules([OWN_RULES]).rules if r.title == "A log was cleared")
    keep_rules(rule_text(own).replace("level: high", "level: low"))
    got = [r for r in load_rules().rules if r.id == own.id]
    assert [r.level for r in got] == ["low"]


def test_the_text_of_a_rule(tmp_path):
    for r in read_rules([OWN_RULES]).rules:
        rules, bad = parse_rules(rule_text(r))
        assert not bad and r.title in [x.title for x in rules]
    with zipfile.ZipFile(tmp_path / "x.zip", "w") as z:
        z.writestr("rules/a.yml", "# mine\n" + RULE)
    packed = read_rules([tmp_path / "x.zip"]).rules[0]
    assert rule_text(packed) == "# mine\n" + RULE
    os.remove(tmp_path / "x.zip")
    for r in (packed, parse_rules(RULE)[0][0]):
        with pytest.raises(SigmaError):
            rule_text(r)


def test_a_collector_that_runs_takes_it_up(tmp_path):
    from hearthglyph.bench.collect import Collector
    log = tmp_path / "a.jsonl"
    log.write_text("", encoding="utf-8")
    assert rules_stamp(()) != (keep_rules(RULE), rules_stamp(()))[1]
    with LogStore(tmp_path / "x.db"):
        pass
    c = Collector(tmp_path / "x.db", [log], own=False, rules=())
    assert any(r.title == "Wrong" for r in c._read.rules)


# ------------------------------------------------------------------ the editor
def editor(size=(150, 40), wait=True, events=None, **more):
    some = [ev(n, 600, what="sign-in-failed" if n % 10 == 0 else "", user="backup" if n % 20 else "ana") for n in range(200)] if events is None else events
    e = DetectEditor(sample=lambda: Reading(events=some, notes=["a test"]), **more)
    app = App(e, headless=size)
    if wait:
        ready(app, e)
    return e, app


def ready(app, e):
    assert app.wait_until(lambda: e.trial is not None and not e._due and e._next is None, 10)
    return app.step()


def typed(app, e, text):
    e.area.select_all()
    e.area.insert(text)
    e._due = e._due and 1e-9                                           # without waiting for the keys to stop
    return ready(app, e) if not e.problems else app.step()


def test_the_editor():
    e, app = editor()
    screen = app.step()
    assert "Tried on a test: the latest 200 events" in screen and "It goes off 20 times" in screen and "what is sign-in-failed" in screen
    screen = typed(app, e, e.area.text.replace("what: sign-in-failed", "program: sshd"))
    assert "Too often" in screen and "It finds every event of its kind" in screen
    app.feed("f2")
    app.step()
    assert isinstance(app.scene, FoundScene) and "change the rule" not in app.step()
    app.feed("escape")
    app.feed("ctrl+t")
    assert "user is ana" in app.step() or "user is backup" in app.step()
    app.feed("enter")
    e._due = e._due and 1e-9
    ready(app, e)
    assert "and not usual" in e.area.text and not e.problems
    app.feed("ctrl+z")
    app.step()
    assert "and not usual" not in e.area.text


@pytest.mark.parametrize("old, new, line, says", [("condition: failed", "condition: fail", "condition", "fail"), ("level: low", "level: lowest", "level", "lowest"),
                                                  ("product: hearthglyph ", "product: toaster ", "logsource", "toaster"), ("what: sign", "what|nope: sign", "what|nope", "nope"),
                                                  ("detection:", "detection: [", "detection", "")])
def test_the_line_with_the_mistake(old, new, line, says):
    e, app = editor()
    assert old in e.area.text
    screen = typed(app, e, e.area.text.replace(old, new))
    assert "A mistake" in screen and e.problems and says in " ".join(e.problems)
    e.area.goto(0)
    app.feed("ctrl+g")
    app.step()
    assert e.area.row == e.problem_line and (line in e.area.lines[e.area.row] or not says)
    app.feed("f6")
    assert "put the mistake right" in app.step()


@pytest.mark.parametrize("name", DETECT_STARTS)
def test_what_can_be_added(name):
    e, app = editor()
    e.area.goto(next(n for n, x in enumerate(e.area.lines) if "what: sign" in x))
    app.feed("ctrl+n")
    app.step()
    app.feed(*name[:20])
    app.step()
    app.feed("enter")
    app.step()
    text = DETECT_STARTS[name]
    assert e.area.text != new_rule() and text.split("\n")[0] in e.area.text
    if name not in ("How serious it is", "What else could set it off"):    # which are there already, to be changed
        assert not e.problems


def test_saving_and_keeping(tmp_path):
    e, app = editor(path=tmp_path / "mine.yml")
    app.feed("ctrl+s")
    app.step()
    assert (tmp_path / "mine.yml").read_text(encoding="utf-8") == e.area.text and not e.changed
    app.feed("f6")
    assert "Keep Somebody failed to sign in" in app.step()
    app.feed("enter")
    app.step()
    assert [r.title for r in kept_rules()[0]] == ["Somebody failed to sign in"]
    app.feed("f6")
    assert "replaces the one" in " ".join(app.step().split())
    (tmp_path / "bad.yml").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(StorageError):
        DetectEditor(tmp_path / "bad.yml")


def test_a_new_rule_asks_for_a_name_and_before_leaving(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    e, app = editor()
    app.feed("ctrl+s")
    assert "A name for the file" in app.step()
    app.feed("enter")
    app.step()
    assert e.path == Path("somebody-failed-to-sign-in.yml") and e.path.exists()
    app.feed("x", "escape")
    assert "Leave without saving" in app.step()


def test_logs_that_cant_be_read():
    e = DetectEditor(logs=["/nowhere/at/all.log"])
    app = App(e, headless=(120, 34))
    assert app.wait_until(lambda: bool(e.error), 10) and "all.log" in e.error and "✖" in app.step()


@pytest.mark.parametrize("size", [(20, 5), (40, 12), (80, 24), (200, 60)])
def test_the_editor_fits(size):
    e, app = editor(size)
    for row in range(0, len(e.area.lines), 3):
        e.area.goto(row)
        app.step()
    typed(app, e, "title: [")


def test_an_event_that_would_move_the_cursor():
    e, app = editor(events=[ev(n, message="a\x1b[2Jb", user="\x1b]0;x\x07") for n in range(9)])
    app.feed("ctrl+t")
    assert "\x1b[2J" not in app.step() and "\x1b]0" not in app.step()


# ------------------------------------------------------------------ from other screens
def test_from_an_event():
    app = App(EventScene(ev(3, user="ben")), headless=(150, 40))
    app.step()
    app.feed("w")
    app.step()
    e = app.scene
    assert isinstance(e, DetectEditor) and "It finds the event it's for" in app.step()
    app.feed("escape")
    app.step()
    assert isinstance(app.scene, EventScene)                           # nothing was written, so it doesn't ask


def test_from_what_was_found():
    rules = [r for r in read_rules([OWN_RULES]).rules if r.title == "A log was cleared"]
    some = [ev(0, what="log-cleared")]
    app = App(DetectScene(detect_events(some, rules), sample=lambda: Reading(events=some, notes=["a test"])), headless=(150, 40))
    app.step()
    app.feed("w")
    app.step()
    assert isinstance(app.scene, DetectEditor) and "Somebody failed to sign in" in app.scene.area.text
    app.feed("escape")
    app.step()
    app.feed("enter")
    app.step()
    app.feed("e")
    app.step()
    e = app.scene
    assert isinstance(e, DetectEditor) and "title: A log was cleared" in e.area.text and "administrator" not in e.area.text and e.path is None
    ready(app, e)
    app.feed("f6")
    assert "It takes the place" in " ".join(app.step().replace("│", " ").split())


def test_from_an_alert(tmp_path):
    path = tmp_path / "x.db"
    keep_rules(RULE)
    with LogStore(path) as store:
        watcher = Watcher(store, load_rules(["kept"]))
        store.add([ev(0)])
        watcher.step()
        alert = store.alerts()[0]
    app = App(AlertScene(path, alert), headless=(150, 40))
    app.step()
    app.feed("e")
    app.step()
    e = app.scene
    assert isinstance(e, DetectEditor) and e.path == kept_folder() / "wrong.yml"
    assert "Tried on the store" in ready(app, e)
    app.feed("escape")
    app.step()
    forget_rules("wrong")
    app.feed("e")
    assert isinstance(app.scene, AlertScene) and "can't read" in app.step()


# ------------------------------------------------------------------ the commands, and the template
def test_the_commands(tmp_path, capsys):
    path = tmp_path / "mine.yml"
    path.write_text(RULE, encoding="utf-8")
    assert main(["detect", "--kept-rules"]) == 0 and "none yet" in capsys.readouterr().err
    assert main(["detect", "--keep-rule", str(path)]) == 0 and "wrong.yml" in capsys.readouterr().out
    assert main(["detect", "--kept-rules"]) == 0 and "MEDIUM        Wrong" in capsys.readouterr().out
    assert main(["detect", "--kept-rules", "--format", "json"]) == 0 and json.loads(capsys.readouterr().out)[0]["rule"] == "Wrong"
    log = tmp_path / "a.jsonl"
    log.write_text('{"time": "2026-12-30T10:00:00Z", "what": "sign-in-failed", "message": "no"}\n', encoding="utf-8")
    main(["detect", "--rules", "kept", str(log), "--format", "text"])
    assert "1 rule tried" in capsys.readouterr().err
    assert main(["detect", "--forget-rule", "wrong"]) == 0 and kept_rules() == ([], [])
    for bad in (["--keep-rule", str(tmp_path / "none.yml")], ["--keep-rule", str(log)], ["--forget-rule", "none"], ["--kept-rules", "--stored"], ["--kept-rules", "--format", "csv"], ["--rules", "kept", "x"]):
        with pytest.raises(SystemExit):
            main(["detect", *bad])


def test_the_template(tmp_path, capsys):
    folder = tmp_path / "bakery"
    assert main(["new", str(folder), "--template", "detect"]) == 0 and "detectedit oven.yml oven.jsonl" in capsys.readouterr().out
    assert "__TITLE__" not in "".join(p.read_text(encoding="utf-8") for p in folder.iterdir() if p.is_file())
    got = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(folder)], cwd=folder, capture_output=True, text=True, encoding="utf-8",
                         env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])})
    assert got.returncode == 0 and "3 passed" in got.stdout, got.stdout + got.stderr
    assert main(["detect", "--keep-rule", str(folder / "oven.yml")]) == 0 and len(kept_rules()[0]) == 3


def test_responses_that_vanish_are_left_out(monkeypatch):
    from hearthglyph.bench import respond
    folder = responses_folder()
    folder.mkdir(parents=True)
    (folder / "x.yml").write_text("title: x", encoding="utf-8")
    there = respond.read_responses

    def gone(path):
        if Path(path).name == "x.yml":
            Path(path).unlink()
        return there(path)
    monkeypatch.setattr(respond, "read_responses", gone)
    assert load_responses()[1] == []
