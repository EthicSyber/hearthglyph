"""Log formats of your own: how they're written, how logs are read with them, the editor and the commands."""
import datetime as dt
import gzip
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench.formatedit import FORMAT_STARTS, NEW_FORMAT, FormatEditor
from hearthglyph.bench.logformat import FormatError, forget_format, formats_folder, guess_line, keep_format, kept_formats, parse_format, read_format, try_format
from hearthglyph.bench.logs import LogError, LogFile, read_logs
from hearthglyph.bench.logstore import LogStore
from hearthglyph.errors import StorageError
from hearthglyph.term import App

DAY = dt.date(2026, 12, 30)
LOG = """Oven log, page 1
30.12.2026 10:14:09 [OK] oven 1: 180.5 degrees
30.12.2026 10:15:02 [HOT] oven 2: 251 degrees
30.12.2026 10:16:09 [OK] door opened
  by the baker
"""


def fmt(*lines):
    return parse_format("format x\n" + "\n".join(lines))


def read(pattern, line, *more):
    return fmt("line " + pattern, *more).read(line, dt.timezone.utc, DAY)


def test_a_format_and_its_tries():
    f = parse_format(NEW_FORMAT)
    assert f.name == "oven" and f.files == ["oven*.log"] and f.fields == ["time", "level", "oven", "heat", "message"]
    tried = try_format(f)
    assert [x.right for x in tried] == [True] * 3 and tried[2].event is None
    e = tried[0].event
    assert (e.level, e.what, e.log, e.message, e.more) == ("error", "oven-hot", "oven", "oven 2 is at 251 degrees", {"oven": 2, "heat": 251})
    assert e.raw == tried[0].text and e.when.replace(tzinfo=None) == dt.datetime(2026, 12, 30, 10, 15, 2)


@pytest.mark.parametrize("pattern, line, more", [
    ("{a} - {b}", "one - two - three", {"a": "one", "b": "two - three"}),
    ("{a:longest} - {b}", "one - two - three", {"a": "one - two", "b": "three"}),
    ("{a:word} {b}", "one two three", {"a": "one", "b": "two three"}),
    ("{a} b  {c}", "x \t b\t\t y ", {"a": "x", "c": "y"}),                           # a space is any number of them
    ("{a:number}C {b:number}%", "-12.5C 007%", {"a": -12.5, "b": "007"}),            # 007 isn't a number people would count with
    ('"{a}" {{{b}}} {}', '"it\'s" {x} left out', {"a": "it's", "b": "x"}),
    ("a={a} b={b}", "a= b=-", {}),                                                    # they say that there's nothing
    ("{a}: end", "one: end  ", {"a": "one"}),
    ("{address}:{port} {x}", "192.0.2.1:22 hi", {"x": "hi"}),
    ("[{address}]:{port} {x}", "[2001:db8::1]:22 hi", {"x": "hi"}),
])
def test_a_line(pattern, line, more):
    assert read(pattern, line).more == more


@pytest.mark.parametrize("pattern, line", [("{a} - {b}", "one"), ("x {a}", "y one"), ("{a:number}", "one"), ("{a:number} {b}", "1.2.3 x"), ("{port} {a}", "ssh x"), ("{a}: end", "one: end of it"),
                                           ("{time} {a}", "2026-13-45 10:00:00 x"), ("{time:%d.%m.%Y} {a}", "31.02.2026 x"), ("{a:number}", "5 x"), ("{a:word}", "one two")])
def test_a_line_that_doesnt_fit(pattern, line):
    assert read(pattern, line) is None


@pytest.mark.parametrize("how, text, when", [
    ("", "2026-12-30 10:15:02,250", "2026-12-30T10:15:02.250000+00:00"), ("", "2026-12-30T10:15:02+02:00", "2026-12-30T08:15:02+00:00"),
    ("", "Dec 30 10:15:02", "2026-12-30T10:15:02+00:00"), (":%d.%m.%Y %H:%M:%S", "30.12.2026  10:15:02", "2026-12-30T10:15:02+00:00"),
    (":%d/%b/%Y:%T %z", "30/Dec/2026:10:15:02 -0530", "2026-12-30T15:45:02+00:00"), (":%m/%d/%y, %I:%M %p", "1/5/26, 12:07 am", "2026-01-05T00:07:00+00:00"),
    (":%a %e %B %H.%M", "Wed  5 march 9.30", "2026-03-05T09:30:00+00:00"), (":%b %d %H:%M", "Dec 31 09:00", "2026-12-31T09:00:00+00:00"),
    (":%d.%m. %H:%M", "02.01. 09:00", "2026-01-02T09:00:00+00:00"), (":%d.%m. %H:%M", "29.02. 09:00", "2024-02-29T09:00:00+00:00"),
    (":%s", "1798625702.5", "2026-12-30T10:15:02.500000+00:00"), (":%s", "1798625702500", "2026-12-30T10:15:02.500000+00:00"), (":%H:%M:%S.%f", "10:15:02.123456789", "2026-12-30T10:15:02.123456+00:00"),
    (":%F %R %Z", "2026-12-30 10:15 UTC", "2026-12-30T10:15:00+00:00"), (":%Y%m%d%H%M%S", "20261230101502", "2026-12-30T10:15:02+00:00"),
])
def test_times(how, text, when):
    e = read(f"{{time{how}}} {{message}}", text + " hello")
    assert e.when.astimezone(dt.timezone.utc).isoformat() == when and e.message == "hello"


def test_a_date_somewhere_else_and_a_zone():
    e = read("{time:%H:%M} {x} {date:%d.%m.%Y}", "10:15 a 30.12.2026", "zone +01:00")
    assert e.when.astimezone(dt.timezone.utc).isoformat() == "2026-12-30T09:15:00+00:00" and e.more == {"x": "a"}


def test_what_else_it_says():
    more = ["level HOT is error, \"NOT SO HOT\" is warn", "level crit when heat > 300", "what oven-hot when heat > 240", "what sign-in-failed when \"wrong code\"", "program oven", "host kitchen"]
    line = "[{level}] {heat:number} {message}"
    e = read(line, "[hot] 250 x", *more)
    assert (e.level, e.what, e.program, e.host) == ("error", "oven-hot", "oven", "kitchen")
    assert read(line, "[Not so hot] 301 x", *more).level == "crit" and read(line, "[INFO] 1 a wrong code", *more).what == "sign-in-failed"
    e = read(line, "[GRIM] 1 x", *more)
    assert e.level == "" and e.more["severity"] == "GRIM"
    e = read("{address} {user} {pid}", "kitchen.local ann 77")
    assert e.address == "" and e.more == {"from": "kitchen.local"} and (e.user, e.pid) == ("ann", 77) and e.message == "kitchen.local ann 77"


@pytest.mark.parametrize("text, line, says", [
    ("line {a}", 0, "it has no name"), ("format x", 0, "it has no line that says how"), ("format x\nline hello", 2, "it has no fields"), ("format x\nline {a}{b}", 2, "nothing says where {a} ends"),
    ("format x\nline {a} {a}", 2, "{a} is there twice"), ("format x\nline {a", 2, "a { without its }"), ("format x\nline a} {b}", 2, "a } without its {"), ("format x\nline {a b}", 2, "can't be a field's name"),
    ("format x\nline {a:%H}", 2, "only {time} and {date}"), ("format x\nline {time:%q}", 2, "%q isn't a part"), ("format x\nline {time:%d %H}", 2, "a day needs its month"),
    ("format x\nline {time:%I:%M}", 2, "needs %p"), ("format x\nline {time:%M}", 2, "a day or an hour"), ("format x\nline {date:%d.%m} {a}", 2, "{date} needs a {time}"),
    ("format x\nline {date} {time:%H}", 2, "told how it's written"), ("format x\nline {date:%d.%m.%H} {time:%H}", 2, "in both"), ("format pf\nline {a}", 1, "knows already"),
    ("format x\nformat y\nline {a}", 2, "already a line with format"), ("format x\nline {a}\nlevel HOT is boiling", 3, "isn't a level"), ("format x\nline {a}\nlevel HOT", 3, "it's: level"),
    ("format x\nline {a}\nwhat Hot when a = 1", 3, "can't be a word"), ("format x\nline {a}\nwhat hot when b = 1", 3, "field"), ("format x\nline {a}\nwhat hot when a ~ \"(x+)+y\"", 3, "takes any pattern"),
    ("format x\nline {a}\nsees a = 1", 3, "under the try"), ("format x\nline {a}\nmessage {b}", 0, "no line has a field {b}"), ("format x\nline {a}\nfor logs/x.log", 3, "has a folder"),
    ("format x\nline {a}\nfor *", 3, "any file at all"), ("format x\nline {a}\nothers go", 3, "others join"), ("format x\nline {a}\nzone nowhere", 3, "no time zone"), ("format x\nline {a}\nbake it", 3, "'bake' isn't"),
    ("format x\nline {a}\nprogram", 3, "nothing comes after"), ("format ../../x\nline {a}", 1, "can't be a format's name"),
])
def test_mistakes(text, line, says):
    with pytest.raises(FormatError) as e:
        parse_format(text)
    assert says in e.value.message and e.value.line == line


def test_no_line_takes_long():
    """Nothing is gone back over, whatever the pattern and the line."""
    for pattern in ("{a} {b} {c} {d}x", "{a:longest} {b:longest}:{c}", "{a}  end", "{time} {x:number} z", "{a} {b:number}", "{a}, {b}, {c}, zz"):
        f = fmt("line " + pattern, 'what y when message = "*a*b*c*"')
        for junk in (" ", "a ", "1", "1.", ", ", "end ", ": ", "\t x"):
            began = time.perf_counter()
            f.read(junk * (300_000 // len(junk)))
            assert time.perf_counter() - began < 2, (pattern, junk)


def test_reading_logs(tmp_path):
    keep_format(NEW_FORMAT)
    log = tmp_path / "oven.log"
    log.write_text(LOG, encoding="utf-8")
    got = read_logs([log])
    assert [e.message for e in got.events] == ["Oven log, page 1", "oven 1 is at 180.5 degrees", "oven 2 is at 251 degrees", "door opened\n  by the baker"]
    assert got.unread == 1 and got.files[0].format == "oven" and [e.log for e in got.events][1:] == ["oven"] * 3
    (tmp_path / "Oven.log.2.gz").write_bytes(gzip.compress(LOG.encode()))
    assert read_logs([tmp_path / "Oven.log.2.gz"]).files[0].format == "oven"
    other = tmp_path / "other.log"                             # not one it's for, whatever is in it
    other.write_text(LOG, encoding="utf-8")
    assert read_logs([other]).files[0].format != "oven"
    assert read_logs([other], formats=[parse_format(NEW_FORMAT)]).files[0].format == "oven"
    with LogStore(tmp_path / "s.db") as store:
        assert store.add_logs([log]).added == 4 and store.count("heat > 200") == 1
    forget_format("OVEN")
    assert read_logs([log]).files[0].format != "oven"


def test_one_that_names_no_files_is_for_what_it_fits(tmp_path):
    keep_format("format kiln\nline {time:%H:%M:%S} {heat:number} C")
    a, b = tmp_path / "a.log", tmp_path / "b.log"
    a.write_text("10:15:02 900 C\n10:15:03 901 C\nnothing\n", encoding="utf-8")
    b.write_text("10:15:02 900 C\n2026-12-30 10:00:00 INFO one\n2026-12-30 10:00:00 INFO two\n", encoding="utf-8")
    assert read_logs([a]).files[0].format == "kiln" and read_logs([b]).files[0].format == "program's log"


def test_a_message_if_nothing_says():
    assert read("[{time}] {a}: {b}", "[2026-12-30 10:15:02] oven: hot").message == "oven: hot"
    assert read("{a} at {time}", "hot at 2026-12-30 10:15:02").message == "hot at 2026-12-30 10:15:02"


def test_others_join():
    f = fmt("line {time:%H:%M} {message}", "others join")
    got = list(LogFile(["10:15 broke\n", "Traceback\n", "  File x\n", "Error: y\n", "10:16 again\n"], formats=[f]))
    assert [e.message for e in got] == ["broke\nTraceback\n  File x\nError: y", "again"]


def test_a_program_that_starts_its_lines_with_spaces():
    got = list(LogFile(["10:15 one", "   10:16 two"], formats=[fmt("line {time:%H:%M} {message}", "line  {time:%H:%M} {message}")]))
    assert [e.message for e in got] == ["one", "two"]


def test_kept(tmp_path):
    assert kept_formats() == ([], [])
    path = keep_format(NEW_FORMAT)
    assert path.parent == formats_folder() and [f.name for f in kept_formats()[0]] == ["oven"]
    keep_format(NEW_FORMAT.replace("240", "260"))              # the same name: it takes its place
    assert len(kept_formats()[0]) == 1
    (formats_folder() / "bad.logformat").write_text("format x\nline {", encoding="utf-8")
    (formats_folder() / "worse.logformat").write_bytes(b"\xff\xfe\x00")
    good, problems = kept_formats()
    assert len(good) == 1 and len(problems) == 2 and "bad.logformat, line 2" in problems[0]
    with pytest.raises(FormatError):
        keep_format("format x")
    with pytest.raises(FormatError):
        forget_format("../oven")
    forget_format("oven")
    assert kept_formats()[0] == []
    with pytest.raises(FormatError):
        read_format(tmp_path / "none.logformat")


@pytest.mark.parametrize("line, pattern", [
    ("30.12.2026 10:15:02 [HOT] oven 2: 251 degrees", "{time:%d.%m.%Y %H:%M:%S} [{level}] oven {oven:number}: {number:number} degrees"),
    ("2026-12-30 10:15:02,123 WARN user=ann ip=192.0.2.4 took 35ms", "{time} {level} user={user} ip={address} took {took:number}ms"),
    ("Dec 30 10:15:02 INFO door {back} opened", "{time} {level} {message}"),
    ('12/30/2026, 10:15:02 PM - from 192.0.2.9 port 22, said="so {x}"', '{time:%m/%d/%Y, %I:%M:%S %p} - from {address} port {port}, said="{said}"'),
    ("hello there", "{message}"), ("", "{message}"), ("{x} 10%", "{{x}} {number:number}%"),
])
def test_a_pattern_from_a_line(line, pattern):
    assert guess_line(line) == pattern
    if line:
        assert fmt("line " + guess_line(line)).read(line) is not None


# ------------------------------------------------------------------- the editor
def editor(path=None, log=None, size=(120, 34)):
    e = FormatEditor(path, log)
    app = App(e, headless=size)
    app.step()
    return e, app


def test_the_editor(tmp_path):
    e, app = editor()
    screen = app.step()
    assert "✔ 30.12.2026" in screen and "oven-hot" in screen and not e.problems
    e.area.goto(0, 0)
    e.area.insert("bake it\n")
    assert "'bake' isn't something" in app.step() and e.problem_line == 0
    app.feed("ctrl+g")
    app.feed("ctrl+z")
    app.step()
    assert not e.problems
    e.area.select_all()
    e.area.insert(NEW_FORMAT.replace("heat = 251", "heat = 9"))
    screen = app.step()
    assert "1 not as expected" in screen and "it should see" in screen
    e.to_problem()
    assert e.area.lines[e.area.row].startswith("try ") and e.attempt.right is False
    for text in FORMAT_STARTS.values():
        parse_format("format x\nline {time} {heat} {oven} {message}\n" + (text if not text.startswith("sees") else ""))


def test_from_a_log(tmp_path):
    log = tmp_path / "oven.log"
    log.write_text(LOG, encoding="utf-8")
    e, app = editor(tmp_path / "oven.logformat", log)
    assert not e.problems and e.format.name == "oven" and e.format.files == ["oven*.log"] and e.fitting == 2 and e.joined == 0
    assert "oven.log: 2 of 5 lines fit" in app.step()
    e.take("30.12.2026 10:16:09 [OK] door opened")
    assert e.fitting == 3 and e.joined == 1 and e.misfits == ["Oven log, page 1"]
    assert "1 doesn't:" in app.step()
    app.feed("ctrl+t")
    app.step()
    assert e.tried[-1].text == "Oven log, page 1" and e.tried[-1].event is None
    app.feed("ctrl+t")
    assert "is being tried" in app.step()
    app.feed("ctrl+s")
    app.step()
    assert read_format(tmp_path / "oven.logformat").name == "oven" and not e.changed
    app.feed("f6")
    assert "Keep oven?" in app.step()
    app.feed("enter")
    app.step()
    assert [f.name for f in kept_formats()[0]] == ["oven"]
    assert log.read_text(encoding="utf-8") == LOG
    with pytest.raises(LogError):
        FormatEditor(None, tmp_path / "none.log")
    (tmp_path / "x.gz").write_bytes(gzip.compress(b"x"))
    with pytest.raises(LogError, match="plain text"):
        FormatEditor(None, tmp_path / "x.gz")
    (tmp_path / "bad.logformat").write_bytes(b"\xff\x00\xd8")
    with pytest.raises(StorageError):
        FormatEditor(tmp_path / "bad.logformat")


def test_a_line_that_would_move_the_cursor(tmp_path):
    log = tmp_path / "x.log"
    log.write_text("10:15 \x1b[2Jhello\n\x1b]0;x\x07 what\n", encoding="utf-8")
    e, app = editor(None, log)
    assert "\x1b[2J" not in app.step()


@pytest.mark.parametrize("size", [(20, 5), (40, 12), (80, 24), (200, 60)])
def test_the_editor_fits(size):
    e, app = editor(size=size)
    for row in range(len(e.area.lines)):
        e.area.goto(row)
        app.step()


# ------------------------------------------------------------------ the commands
def test_the_commands(tmp_path, capsys):
    path, log = tmp_path / "oven.logformat", tmp_path / "oven.log"
    path.write_text(NEW_FORMAT, encoding="utf-8")
    log.write_text(LOG, encoding="utf-8")
    assert main(["logs", "--log-format", str(path), "--tries"]) == 0 and capsys.readouterr().out.count("✔") == 3
    assert main(["logs", "--log-format", str(path), "--format", "json", str(log), "--filter", "heat > 200"]) == 0
    assert [e["what"] for e in json.loads(capsys.readouterr().out)] == ["oven-hot"]
    assert main(["logs", "--keep-format", str(path)]) == 0 and "oven*.log" in capsys.readouterr().out
    assert main(["logs", "--log-formats"]) == 0 and "oven" in capsys.readouterr().out
    assert main(["logs", str(log), "--by", "oven", "--format", "csv"]) == 0 and "2,1" in capsys.readouterr().out
    assert main(["logs", "--forget-format", "oven"]) == 0
    capsys.readouterr()
    assert main(["logs", "--log-formats"]) == 0 and "none are kept" in capsys.readouterr().err
    path.write_text(NEW_FORMAT.replace("heat = 251", "heat = 9"), encoding="utf-8")
    assert main(["logs", "--log-format", str(path), "--tries"]) == 1 and "it should see" in capsys.readouterr().out
    (tmp_path / "bad.logformat").write_text("format x\nline {", encoding="utf-8")
    for args, says in ((["--log-format", str(path)], "is how to read files"), (["--tries"], "--tries needs a format"), (["--log-format", str(tmp_path / "bad.logformat"), str(log)], "line 2"),
                       (["--forget-format", "x"], "no log format called x")):
        with pytest.raises(SystemExit):
            main(["logs", *args])
        assert says in capsys.readouterr().err


def test_a_project_of_your_own(tmp_path, capsys):
    folder = tmp_path / "my-logs"
    assert main(["new", str(folder), "--template", "logs"]) == 0 and "formatedit oven.logformat oven.txt" in capsys.readouterr().out
    assert "__" not in (folder / "oven.logformat").read_text(encoding="utf-8")
    assert main(["logs", "--log-format", str(folder / "oven.logformat"), "--tries"]) == 0
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and "6 passed" in r.stdout, r.stdout + r.stderr
    e = FormatEditor(folder / "oven.logformat", folder / "oven.txt")
    assert not e.problems and len(e.misfits) == 1


def test_a_line_that_isnt_meant_to_fit_says_so(tmp_path, capsys):
    path = tmp_path / "a.logformat"
    path.write_text("format a\nline {time} {message}\n\ntry 2026-12-30 10:15:02 hello\nsees message = hello\ntry page 1\nsees nothing\n", encoding="utf-8")
    _, app = editor(path)
    shown = app.step()
    assert "✔ left out: page 1" in shown and "left out: 2026" not in shown
    assert main(["logs", "--log-format", str(path), "--tries"]) == 0
    out = capsys.readouterr().out
    assert "✔ line 6: left out: page 1" in out and "✔ line 4: 2026" in out
