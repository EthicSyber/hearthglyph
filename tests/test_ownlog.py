"""This computer's own log on each system, and logs as they grow. The systems' programs are played by Python."""
import datetime as dt
import json
import os
import sys
import threading
import time

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import ownlog
from hearthglyph.bench.logs import Event, LogError, LogFile, Reading
from hearthglyph.bench.logs_ui import LogsScene
from hearthglyph.bench.ownlog import CommandLog, follow_logs, own_logs, own_notes, read_own_log
from hearthglyph.term import App

UTC = dt.timezone.utc
START = dt.datetime(2026, 12, 30, 9, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _no_audit_log(tmp_path, monkeypatch):
    """The computer the tests are on may have one."""
    monkeypatch.setattr(ownlog, "_AUDIT", str(tmp_path / "no" / "audit.log"))


def play(text, code=0, said="", wait=False, times=1):
    """A command that prints text."""
    return [sys.executable, "-c", f"import sys,time; sys.stdout.buffer.write({text!r}.encode() * {times}); sys.stdout.flush(); sys.stderr.write({said!r}); sys.stderr.flush()"
            + ("; time.sleep(60)" if wait else "") + f"; sys.exit({code})"]


def journal(message, second=0, **more):
    return json.dumps({"__REALTIME_TIMESTAMP": str(int((START.timestamp() + second) * 1e6)), "SYSLOG_IDENTIFIER": "sshd", "MESSAGE": message, **more}) + "\n"


FAILED = "Failed password for ana from 203.0.113.9 port 40022 ssh2"


def windows(record, number=4625):
    return (f"<Event xmlns='http://x'><System><Provider Name='Microsoft-Windows-Security-Auditing'/><EventID>{number}</EventID><Level>0</Level><Keywords>0x8010000000000000</Keywords>"
            f"<TimeCreated SystemTime='2026-12-30T09:00:{record:02}Z'/><EventRecordID>{record}</EventRecordID><Channel>Security</Channel><Computer>PC</Computer></System>"
            "<EventData><Data Name='TargetUserName'>zoé</Data></EventData></Event>")


# -------------------------------------------------------------------- what's asked
def test_what_each_system_is_asked():
    def run(command):
        return 0, '{"MESSAGE": "x"}\n', ""
    until = START + dt.timedelta(hours=1)
    (mac,), (note, *_more), _ = own_logs(START, until, system="darwin", run=run)
    assert mac.command[:4] == ["/usr/bin/log", "show", "--style", "ndjson"] and "--everything" in note
    assert mac.command[mac.command.index("--start") + 1] == START.astimezone().strftime("%Y-%m-%d %H:%M:%S%z") and "--end" in mac.command
    assert '(process == "sudo" AND (sender == "sudo" OR' in mac.command[-1] and 'NOT (processImagePath BEGINSWITH "/System/"' in mac.command[-1]
    assert mac.command[-1].count("(") == mac.command[-1].count(")")
    assert len(own_notes(system="darwin", version="14.7")) == 1 and "log_allowed" in own_notes(system="darwin", version="15.1")[1]
    assert own_notes(system="linux") == []
    (mac,), _, _ = own_logs(START, everything=True, system="darwin", run=run)
    assert "--predicate" not in mac.command
    logs, _, _ = own_logs(START, until, system="win32", run=run, most=9)
    assert [x.command[2] for x in logs] == ["System", "Application", "Security", "Microsoft-Windows-Windows Defender/Operational"] and all(x.optional for x in logs)
    assert logs[0].command[-3:] == ["/q:*[System[TimeCreated[@SystemTime>='2026-12-30T09:00:00.000Z' and @SystemTime<'2026-12-30T10:00:00.000Z']]]", "/rd:true", "/c:9"]
    (linux,), _, problems = own_logs(START, system="linux", run=run)
    assert linux.command == ["journalctl", "-o", "json", "--no-pager", "-n", "200000", "--since", f"@{START.timestamp():.0f}"] and problems == []
    _, _, problems = own_logs(START, system="linux", run=lambda c: (0, "{}", "Hint: You are currently not seeing messages from other users and the system."))
    assert "sudo shows them" in problems[0]


def test_linux_without_a_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(ownlog, "_UNIX", (str(tmp_path / "gone"), str(tmp_path / "syslog")))
    with pytest.raises(LogError, match="no log here"):
        own_logs(START, system="linux", run=lambda c: (None, "", "no such program"))
    (tmp_path / "syslog").write_text("2026-12-30T09:00:01+00:00 box sshd[1]: " + FAILED + "\n", encoding="utf-8")
    got = read_own_log(START, where="user = ana", system="linux", run=lambda c: (1, "", ""))
    assert [e.what for e in got.events] == ["sign-in-failed"]


def test_a_log_thats_printed(monkeypatch):
    def logs(*found):
        monkeypatch.setattr(ownlog, "own_logs", lambda *a: (list(found), ["a note"], []))
        return read_own_log(START)
    got = logs(CommandLog(play(journal("hello") + journal(FAILED, 1)), "this computer"))
    assert [e.what for e in got.events] == ["", "sign-in-failed"] and got.notes == ["a note"] and got.summary == "2 events from this computer (systemd journal)"
    # one that can't be read doesn't stop the others, and says why
    got = logs(CommandLog(play(windows(1)), "one", optional=True), CommandLog(play("", 5, "Access is denied."), "Security", optional=True, refused="run it as administrator"),
               CommandLog(["no-such-program-here"], "third", optional=True), CommandLog(play("", 3, "it's  not\nhere"), "fourth", optional=True))
    assert len(got.events) == 1 and got.events[0].user == "zoé"
    assert got.problems[0] == "Security: run it as administrator" and "couldn't be started" in got.problems[1] and got.problems[2] == "fourth: it's not here"
    with pytest.raises(LogError, match="nothing doing"):
        logs(CommandLog(play("", 1, "nothing doing"), "this Mac"))


def test_a_program_is_stopped_when_no_more_is_wanted():
    events = iter(CommandLog(play(journal("x"), wait=True, times=3000), "x"))
    start = time.monotonic()
    assert next(events).message == "x"
    events.close()
    assert time.monotonic() - start < 20


# ------------------------------------------------------------------- as it happens
class Listening:
    """Follows in the background, as a screen does."""

    def __init__(self, *args, **kw):
        self.events, self.problems, self.error, self.over = [], [], None, False
        self.thread = threading.Thread(target=self.go, args=args, kwargs=kw, daemon=True)
        self.thread.start()

    def go(self, *args, **kw):
        try:
            for e in follow_logs(*args, stop=lambda: self.over, problem=self.problems.append, **kw):
                self.events.append(e)
        except Exception as e:                                         # noqa: BLE001
            self.error = e

    def until(self, what):
        end = time.monotonic() + 20
        while not what() and time.monotonic() < end:
            time.sleep(0.02)
        assert what(), (self.events, self.error)

    def stop(self):
        self.over = True
        self.thread.join(20)
        assert not self.thread.is_alive()


def test_files_as_they_grow(tmp_path):
    path = tmp_path / "auth.log"
    path.write_text("Dec 30 09:00:00 h a[1]: old\n", encoding="utf-8")
    other = tmp_path / "app.log"
    other.write_text("2026-12-30 09:00:00 INFO old\n", encoding="utf-8")
    seen = Listening([path, other], zone=UTC)

    def add(where, text, mode="a"):
        with where.open(mode, encoding="utf-8") as f:
            f.write(text)
    time.sleep(1)                                                      # it's listening from the end
    add(path, "Dec 30 09:00:01 h sshd[1]: " + FAILED + "\nDec 30 09:00:02 h a[1]: half ")
    seen.until(lambda: len(seen.events) == 1)                          # the last one isn't held back, and half a line isn't taken for one
    assert (seen.events[0].what, seen.events[0].address) == ("sign-in-failed", "203.0.113.9")
    add(path, "a line\n")
    seen.until(lambda: len(seen.events) == 2)
    assert seen.events[1].message == "half a line"
    add(other, "2026-12-30 09:00:03 ERROR no\nTraceback\n  more\n")
    seen.until(lambda: len(seen.events) == 3)
    assert seen.events[2].message == "no\nTraceback\n  more"
    add(path, "Dec 30 09:00:04 h a[1]: x\n", "w")                      # started afresh
    seen.until(lambda: len(seen.events) == 4)
    assert seen.events[3].message == "x"
    seen.stop()
    assert seen.error is None


def test_a_file_with_headings_as_it_grows(tmp_path):
    path = tmp_path / "pfirewall.log"
    row = "2026-12-30 09:15:36 DROP TCP 203.0.113.9 192.0.2.7 40000 3389 52 S 1 0 64240 - - - RECEIVE\n"
    path.write_text("#Version: 1.5\n#Fields: date time action protocol src-ip dst-ip src-port dst-port size tcpflags tcpsyn tcpack tcpwin icmptype icmpcode info path\n" + row * 900, encoding="utf-8")
    seen = Listening([path], "what = blocked")
    time.sleep(1)
    with path.open("a", encoding="utf-8") as f:
        f.write(row)
    seen.until(lambda: seen.events)
    assert seen.events[0].more["destination_port"] == 3389 and len(seen.events) == 1
    seen.stop()


def test_what_cant_be_followed(tmp_path):
    (tmp_path / "x.gz").write_bytes(b"\x1f\x8b\0\0")
    for path, words in ((tmp_path, "is a folder"), (tmp_path / "gone", "no file called"), (tmp_path / "x.gz", "can't be followed")):
        with pytest.raises(LogError, match=words):
            next(follow_logs([path]))


def test_a_program_as_it_prints(monkeypatch):
    def printing(command):
        monkeypatch.setattr(ownlog, "_sources", lambda paths, everything, zone, stop, run, system, formats: [(LogFile(ownlog._printed(command, stop)), False)])
    printing(play(journal("hello") + journal(FAILED), wait=True))
    seen = Listening(where="what = sign-in-failed")
    seen.until(lambda: seen.events)
    assert seen.events[0].user == "ana"
    seen.stop()
    assert seen.error is None
    printing(play(journal("hello"), 1, "went wrong"))
    seen = Listening()
    seen.until(lambda: seen.error)
    assert "stopped: went wrong" in seen.error.message and len(seen.events) == 1


def test_windows_as_it_happens(tmp_path, monkeypatch):
    """wevtutil is asked for what's newer than the last number, and one log that says no doesn't stop the others."""
    script = tmp_path / "wevtutil.py"
    script.write_text('''
import re, sys
log, query = sys.argv[1], sys.argv[2]
if log == "Security":
    sys.exit(5)
events = open(sys.argv[4], encoding="utf-8").read().splitlines()
newest = re.search(r">(\\d+)", query)
if newest:
    events = [x for x in events if int(re.search(r"<EventRecordID>(\\d+)", x)[1]) > int(newest[1])]
if int(sys.argv[3]):
    events = events[-int(sys.argv[3]):]
sys.stdout.buffer.write("\\r\\n".join(events).encode("utf-16"))
''', encoding="utf-8")
    log = tmp_path / "events"
    log.write_text(windows(7) + "\n", encoding="utf-8")
    monkeypatch.setattr(ownlog, "_windows_command", lambda name, query, most=0: [sys.executable, str(script), name, query, str(most), str(log)])
    monkeypatch.setattr(ownlog, "_sources", lambda paths, everything, zone, stop, run, system, formats: [(ownlog._windows_new(x, stop, 0.1), True) for x in ("System", "Security")])
    seen = Listening()
    seen.until(lambda: seen.problems)
    assert "administrator" in seen.problems[0]
    time.sleep(1)
    with log.open("a", encoding="utf-8") as f:
        f.write(windows(8) + "\n" + windows(9) + "\n")
    seen.until(lambda: len(seen.events) == 2)
    assert [e.more["record"] for e in seen.events] == [8, 9] and seen.events[0].user == "zoé"
    seen.stop()
    assert seen.error is None


@pytest.mark.parametrize("first", [1, 2, 3, 5, 40, 4095, 4097])
def test_windows_events_that_come_in_pieces(tmp_path, first):
    """wevtutil prints the two bytes that say UTF-16 by themselves, puts nothing between its events, and an event has ends of lines within it."""
    script = tmp_path / "wevtutil.py"
    script.write_text('''
import sys, time
data, first, out = open(sys.argv[1], "rb").read(), int(sys.argv[2]), sys.stdout.buffer
out.write(data[:first])
out.flush()
time.sleep(0.2)
out.write(data[first:])
''', encoding="utf-8")
    events = [windows(n).replace("</Event>", "<RenderingInfo Culture='en-GB'><Message>An event.\r\n\r\nSubject:\r\n\tann</Message></RenderingInfo></Event>") for n in range(1, 41)]
    for coding in ("utf-16", "utf-16-le", "utf-8"):
        (tmp_path / "said").write_bytes("".join(events).encode(coding))
        got = list(ownlog.CommandLog([sys.executable, str(script), str(tmp_path / "said"), str(first)], "the Security log"))
        assert [e.more["record"] for e in got] == list(range(1, 41)) and all(e.when and e.user == "zoé" for e in got)


# ---------------------------------------------------------------- the screen and the command
def test_the_screen_as_it_happens():
    waiting = [Event(START, "error", program="web", message=f"new {n}", more={"odd": n}) for n in range(3)]
    asked = []

    def follow(stop):
        asked.append(stop)
        yield from waiting
        while not stop():
            time.sleep(0.01)
    old = Reading([Event(START, "info", program="a", message="old")], read=1, names=[], notes=["a note about it"])
    app = App(LogsScene(old, follow=follow), headless=(130, 30))
    shot = app.step()
    assert "a note about it" in shot and "as it happens" in shot
    app.feed("f")
    app.wait_until(lambda: len(app.scene.view.rows) == 4)
    shot = app.step()
    assert "3 new" in shot and "stop following" in shot and app.scene.current.message == "new 2"
    app.scene.view.set_query("odd = 1")
    assert [r["message"] for r in app.scene.view.shown] == ["new 1"]
    app.feed("f")
    app.step()
    assert not app.scene.following and asked[0]()

    app.feed("f")                                                      # quitting while it follows stops it
    app.wait_until(lambda: len(asked) == 2)
    app.close()
    assert asked[1]()

    def broken(stop):
        raise LogError("no more", hint="try sudo")
        yield
    app = App(LogsScene(old, follow=broken), headless=(130, 30))
    app.step()
    app.feed("f")
    app.wait_until(lambda: bool(app.scene.live))
    assert "✖ no more (try sudo)" in app.step()


def test_the_command(capsys, monkeypatch):
    def fake(paths, where, everything, zone, problem, formats=None):
        assert (paths, where, everything) == ([], "odd = 1", True)
        problem("the Security log: no")
        yield Event(START, "error", "sign-in-failed", "box", "sshd", message="a\x1bb", raw="r")
    monkeypatch.setattr(ownlog, "follow_logs", fake)
    assert main(["logs", "--follow", "--everything", "--filter", "odd = 1"]) == 0
    out = capsys.readouterr()
    assert "sign-in-failed     box sshd: a\\x1bb" in out.out and "not read: the Security log: no" in out.err and "there's no field called 'odd'" in out.err
    monkeypatch.setattr(ownlog, "read_own_log", lambda since, until, where, everything: Reading([Event(START, message="x", raw="x")], read=1, notes=["a note"]))
    assert main(["logs", "--format", "json"]) == 0
    out = capsys.readouterr()
    assert json.loads(out.out)[0]["raw"] == "x" and "· a note" in out.err


@pytest.mark.skipif(sys.platform == "win32" and not os.environ.get("SystemRoot"), reason="there's no Windows here")
def test_this_computers_own_log():
    """Whatever this computer has: it's read, or it says why not."""
    try:
        got = read_own_log(dt.datetime.now().astimezone() - dt.timedelta(seconds=20), most=500)
    except LogError as e:
        assert e.message
        return
    assert all(e.raw and e.when for e in got.events)


def test_a_mac_says_each_use_of_sudo_once(monkeypatch):
    def said(message, second, pid, program="sudo"):
        return json.dumps({"timestamp": f"2026-12-30 09:00:{second:02}.000000+0000", "messageType": "Default", "processID": pid,
                           "processImagePath": f"/usr/bin/{program}", "eventMessage": message}) + "\n"
    lines = [said("Reading config", 1, 50), said("Reading config", 1, 50), said("Authentication succeeded for <private>", 3, 9, "opendirectoryd"),
             said("Reading config", 20, 51), said("Reading config", 21, 51)]
    got = [e.what for e in ownlog._once(LogFile(lines))]
    assert got == ["admin-tried", "password-accepted", "admin-tried"]
    log = ownlog._MacLog(play("".join(lines)), "this Mac")
    assert len(list(log)) == 3 and log.count == 3
    monkeypatch.setattr(ownlog, "_printed", lambda command, stop: iter([*lines, None]))
    assert [e.what for e in follow_logs(system="darwin")] == got
    assert len(list(follow_logs(system="darwin", everything=True))) == 5
