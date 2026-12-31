"""The logs workbench: every kind of log read into the same fields, times, filters, the screens and the command."""
import bz2
import csv
import datetime as dt
import gzip
import io
import json
import lzma
import os
import random
import sys
import time

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench.logs import COLUMNS, LEVELS, WHAT, Event, LogError, LogFile, events_csv, one_line, parse_moment, parse_zone, read_logs
from hearthglyph.bench.logs_ui import EventScene, LogsScene
from hearthglyph.term import App, RecordView, compile_query
from hearthglyph.term.logs import QueryError

UTC = dt.timezone.utc
NEWEST = dt.date(2026, 12, 30)

AUTH = """\
Dec 30 09:14:01 server sshd[812]: Accepted publickey for ana from 198.51.100.7 port 51812 ssh2: ED25519 SHA256:abcdef
Dec 30 09:15:22 server sshd[820]: Invalid user admin from 203.0.113.9 port 40022
Dec 30 09:15:24 server sshd[820]: Failed password for invalid user admin from 203.0.113.9 port 40022 ssh2
Dec 30 09:15:31 server sshd-session[821]: Connection closed by invalid user admin 203.0.113.9 port 40023 [preauth]
Dec 30 09:16:00 server sudo:      ana : TTY=pts/0 ; PWD=/home/ana ; USER=root ; COMMAND=/usr/bin/apt update
Dec 30 09:16:05 server sudo:      bob : user NOT in sudoers ; TTY=pts/1 ; PWD=/home/bob ; USER=root ; COMMAND=/bin/cat /etc/shadow
Dec 30 09:16:30 server su[850]: FAILED SU (to root) bob on pts/1
Dec 30 09:17:00 server useradd[900]: new user: name=eve, UID=1002, GID=1002, home=/home/eve, shell=/bin/bash, from=/dev/pts/0
Dec 30 09:17:01 server CRON[901]: (root) CMD (run-parts /etc/cron.hourly)
Dec 30 09:18:00 server systemd[1]: Started nginx.service - A high performance web server.
Dec 30 09:18:09 server systemd[1]: backup.service: Failed with result 'exit-code'.
Dec 30 09:19:00 server kernel: [ 1234.567890] [UFW BLOCK] IN=eth0 OUT= MAC=01:02 SRC=203.0.113.9 DST=192.0.2.7 LEN=40 TTL=244 ID=1 PROTO=TCP SPT=40000 DPT=23 WINDOW=1024 RES=0x00 SYN URGP=0
Dec 30 09:20:00 server kernel: Out of memory: Killed process 4242 (python3) total-vm:1kB
Dec 30 09:21:00 server gdm-password][77]: pam_unix(gdm-password:session): session opened for user ana(uid=1000) by (uid=0)
"""


def read(text, zone=UTC, newest=NEWEST):
    log = LogFile(io.BytesIO(text if isinstance(text, bytes) else text.encode()), "test.log", zone, newest)
    return log, list(log)


def one(text, **kw):
    _log, events = read(text, **kw)
    assert len(events) == 1, events
    return events[0]


def at(e):
    return e.when.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- system logs
def test_a_linux_system_log():
    log, events = read(AUTH)
    assert (log.format, log.count, log.unread) == ("system log", 14, 0)
    assert [e.what for e in events] == ["sign-in", "unknown-user", "sign-in-failed", "", "admin", "admin-refused", "admin-refused", "account-added", "task-run", "service-started",
                                        "service-failed", "blocked", "out-of-memory", "sign-in"]
    assert {e.host for e in events} == {"server"} and all(e.what in WHAT for e in events if e.what)
    first = events[0]
    assert (at(first), first.program, first.pid, first.user, first.address, first.port, first.more["method"]) == (
        "2026-12-30 09:14:01", "sshd", 812, "ana", "198.51.100.7", 51812, "publickey")
    assert (events[3].user, events[3].address) == ("admin", "203.0.113.9")
    assert (events[4].user, events[4].more["as"], events[4].more["command"]) == ("ana", "root", "/usr/bin/apt update")
    assert (events[5].user, events[5].more["why"]) == ("bob", "user NOT in sudoers")
    assert events[7].user == "eve" and events[10].more["service"] == "backup.service"
    assert (events[11].address, events[11].more["destination_port"], events[11].more["protocol"]) == ("203.0.113.9", 23, "tcp")
    assert "".join(e.raw + "\n" for e in events) == AUTH


def test_sudo_as_macos_writes_it():
    """Without the terminal."""
    e = one("2026-12-30 09:14:01.123456-0800  localhost sudo[62]: ana : PWD=/Users/ana ; USER=root ; COMMAND=/bin/ls -l\n")
    assert (e.what, e.user, e.more) == ("admin", "ana", {"as": "root", "command": "/bin/ls -l", "folder": "/Users/ana"})
    e = one("2026-12-30 09:14:01.123456-0800  localhost sudo[62]: ana : 3 incorrect password attempts ; TTY=ttys001 ; PWD=/Users/ana ; USER=root ; COMMAND=/bin/ls\n")
    assert (e.what, e.more["why"], e.more["terminal"]) == ("admin-refused", "3 incorrect password attempts", "ttys001")
    for program, message, what in (("sudo", "Reading config", "admin-tried"), ("opendirectoryd", "Authentication succeeded for <private> (UUID): ODNoError", "password-accepted"),
                                   ("opendirectoryd", "Authentication failed for <private>", "password-refused"), ("other", "Reading config", ""),
                                   ("sudo", "Too many groups requested (2147483647).", "")):
        row = {"timestamp": "2026-12-30 09:14:01.123456-0800", "eventMessage": message, "messageType": "Default", "processImagePath": f"/usr/bin/{program}"}
        assert one(json.dumps(row) + "\n").what == what and (not what or what in WHAT)
    assert one("Dec 30 09:14:01 h sudo[1]: Reading config\n").what == ""
    assert one("2026-12-30 09:14:01.123456-0800  localhost sessionlogoutd[62]: logout is complete.\n").what == "sign-out"


def test_a_name_that_looks_like_an_address_doesnt_hide_the_real_one():
    e = one("Dec 30 09:15:30 server sshd[821]: Failed password for invalid user root from 192.0.2.1 port 22 ssh2 from 203.0.113.9 port 40023 ssh2\n")
    assert (e.what, e.address, e.port, e.user) == ("sign-in-failed", "203.0.113.9", 40023, "root from 192.0.2.1 port 22 ssh2")
    e = one("Dec 30 09:15:30 server web[821]: Accepted password for root from 192.0.2.1 port 22 ssh2\n")       # not sshd's words
    assert e.what == "" and e.address == ""


def test_a_log_without_years():
    assert at(one("Dec 31 23:59:59 h a: x\n", newest=dt.date(2027, 1, 2))) == "2026-12-31 23:59:59"
    assert at(one("Feb 29 10:00:00 h a: x\n")) == "2024-02-29 10:00:00"
    assert at(one("Jan  2 10:00:00 h a: x\n")) == "2026-01-02 10:00:00"
    assert one("Feb 31 10:00:00 h a: x\n").when is None


def test_newer_syslog_with_a_priority_and_data():
    e = one('<34>1 2026-12-30T09:14:15.003Z mymachine su 77 ID47 [ex@1 eventSource="App\\"lication" n="3"] \ufeffit failed\n')
    assert (e.level, e.host, e.program, e.pid, e.message, e.more) == (
        "crit", "mymachine", "su", 77, "it failed", {"msgid": "ID47", "eventSource": 'App"lication', "n": "3", "facility": 4})
    e = one("<13>Dec 30 09:14:15 router dnsmasq[5]: hello\n")
    assert (e.level, e.host, e.program, e.message) == ("notice", "router", "dnsmasq", "hello")


def test_times_with_zones_and_without():
    line = "2026-12-30T09:00:00.123456+02:00 box sshd[1]: hello\n"
    assert at(one(line)) == "2026-12-30 07:00:00"
    assert at(one("2026-12-30 09:00:00-08 mac installd[3]: PackageKit: done\n")) == "2026-12-30 17:00:00"
    assert at(one("Dec 30 09:00:00 h a: x\n", zone=parse_zone("+01:00"))) == "2026-12-30 08:00:00"
    assert at(one("Wed 2026-12-30 09:00:00 UTC vm sshd[1]: x\n", zone=parse_zone("+01:00"))) == "2026-12-30 09:00:00"
    assert at(one("Wed 2026-12-30 09:00:00 CET vm sshd[1]: x\n", zone=parse_zone("+01:00"))) == "2026-12-30 08:00:00"
    here = one("Dec 30 09:00:00 h a: x\n", zone=None).when
    assert here.strftime("%H:%M") == "09:00" and here.tzinfo is not None


# ---------------------------------------------------------------------- the rest
def test_the_systemd_journal():
    rows = [{"__REALTIME_TIMESTAMP": "1798622041000000", "_HOSTNAME": "box", "SYSLOG_IDENTIFIER": "sshd", "_PID": "812", "PRIORITY": "6", "_SYSTEMD_UNIT": "ssh.service",
             "MESSAGE": "Failed password for ana from 203.0.113.9 port 40022 ssh2"},
            {"__REALTIME_TIMESTAMP": "1798622042000000", "PRIORITY": "3", "_COMM": "x", "MESSAGE": [104, 105, 27, 255]}, {"__REALTIME_TIMESTAMP": "1798622043000000", "MESSAGE": None}]
    log, (a, b, c) = read("".join(json.dumps(x) + "\n" for x in rows))
    assert log.format == "systemd journal" and log.unread == 0
    assert (a.what, a.address, a.level, a.more["unit"]) == ("sign-in-failed", "203.0.113.9", "info", "ssh.service")
    assert a.when == dt.datetime.fromtimestamp(1798622041, UTC)
    assert (b.level, b.program, b.message) == ("error", "x", "hi\x1b\ufffd") and c.message == ""


def test_the_macos_log_in_each_style():
    long = """\
Filtering the log data using "process == "sudo""
Timestamp                       Thread     Type        Activity             PID    TTL
2026-12-30 09:14:01.123456-0800 0x1a2b     Error       0x0                  300    0    mDNSResponder: (Network) [com.apple.mDNSResponder:Default] it: went wrong
2026-12-30 09:14:02.123456-0800 0x1a2b     Default     0x0                  301    0    sudo:      ana : TTY=ttys000 ; PWD=/Users/ana ; USER=root ; COMMAND=/bin/ls
"""
    log, (a, b) = read(long)
    assert log.format == "macOS log"
    assert (at(a), a.level, a.program, a.pid, a.message, a.more) == ("2026-12-30 17:14:01", "error", "mDNSResponder", 300, "it: went wrong",
                                                                     {"part": "Network", "subsystem": "com.apple.mDNSResponder", "category": "Default"})
    assert (b.what, b.user, b.more["command"]) == ("admin", "ana", "/bin/ls")
    e = one("2026-12-30 09:14:01.123456-0800  localhost Google Chrome Helper[62]: (CoreFoundation) hello: there\n")
    assert (e.program, e.pid, e.message, e.host) == ("Google Chrome Helper", 62, "hello: there", "")
    e = one("2026-12-30 09:14:01.123 E  kernel[0:1a2b] (AppleACPI) hello\n")
    assert (e.level, e.program, e.message, at(e)) == ("error", "kernel", "hello", "2026-12-30 09:14:01")
    row = {"timestamp": "2026-12-30 09:14:01.123456-0800", "eventMessage": "hello", "messageType": "Fault", "processImagePath": "/usr/libexec/opendirectoryd", "processID": 9,
           "subsystem": "com.apple.x"}
    log, (e,) = read(json.dumps(row) + '\n{"count":1,"finished":1}\n')
    assert (e.level, e.program, e.pid, e.more["subsystem"], log.format) == ("crit", "opendirectoryd", 9, "com.apple.x", "macOS log")
    log, (e,) = read(json.dumps([row], indent=2))
    assert e.program == "opendirectoryd" and json.loads(e.raw) == row


def test_the_old_macos_system_log():
    e = one("Dec 30 09:14:01 Anas-Mac com.apple.xpc.launchd[1] (com.apple.foo[123]): Service exited\n")
    assert (e.host, e.program, e.pid, e.message, e.more["part"]) == ("Anas-Mac", "com.apple.xpc.launchd", 1, "Service exited", "com.apple.foo[123]")


def windows(number, provider="Microsoft-Windows-Security-Auditing", data="", level=0, keywords="0x8020000000000000", channel="Security", more=""):
    return (f"<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System><Provider Name='{provider}' Guid='{{x}}'/><EventID>{number}</EventID>"
            f"<Level>{level}</Level><Keywords>{keywords}</Keywords><TimeCreated SystemTime='2026-12-30T09:14:01.1234567Z'/><EventRecordID>77</EventRecordID>"
            f"<Execution ProcessID='700' ThreadID='1'/><Channel>{channel}</Channel><Computer>OFFICE-PC</Computer><Security/></System><EventData>"
            + "".join(f"<Data Name='{k}'>{v}</Data>" for k, v in (x.split("=", 1) for x in data.split("|") if x)) + f"</EventData>{more}</Event>")


def test_windows_events():
    text = "\r\n".join((
        windows(4625, data="TargetUserName=ana|LogonType=10|IpAddress=203.0.113.9|IpPort=50000|Status=0xc000006d|SubStatus=0xc000006a", keywords="0x8010000000000000"),
        windows(4624, data="TargetUserSid=S-1-5-21-1|TargetUserName=ana|LogonType=2|IpAddress=::ffff:198.51.100.7|IpPort=0"),
        windows(4624, data="TargetUserSid=S-1-5-18|TargetUserName=SYSTEM|LogonType=5|IpAddress=-"),
        windows(4732, data="MemberName=-|MemberSid=S-1-5-21-9|TargetUserName=Administrators|SubjectUserName=bob"),
        windows(7045, "Service Control Manager", "ServiceName=Tool|ImagePath=C:\\Temp\\t.exe", 4, "0x8080000000000000", "System"),
        windows(7036, "Service Control Manager", "param1=Print Spooler|param2=stopped", 4, channel="System"),
        windows(1116, "Microsoft-Windows-Windows Defender", "Threat Name=Bad.Thing|Path=C:\\x", 3, channel="Microsoft-Windows-Windows Defender/Operational"),
        windows(1000, "Application Error", "AppName=game.exe", 2, channel="Application"),
        windows(42, "Something Else", "a=1 &lt; 2", 3, channel="Application", more="<RenderingInfo Culture='en-GB'><Message>It is so.\nTruly.</Message></RenderingInfo>"),
        windows(43, "Something Else", "a=1|b=2", 1, channel="Application")))
    log, events = read(text)
    assert (log.format, log.unread) == ("Windows events", 0)
    assert [(e.what, e.level, e.message) for e in events] == [
        ("sign-in-failed", "warn", "ana couldn't sign in (remote desktop): the wrong password"), ("sign-in", "info", "ana signed in (at the computer)"),
        ("", "info", "SYSTEM signed in (a service)"), ("account-changed", "info", "bob added S-1-5-21-9 to the group Administrators"),
        ("service-added", "info", "the service Tool was installed: C:\\Temp\\t.exe"), ("service-stopped", "info", "the service Print Spooler: stopped"),
        ("malware-found", "warn", "Defender found Bad.Thing in C:\\x"),
        ("program-crashed", "error", "game.exe crashed"), ("", "warn", "It is so.\nTruly."), ("", "crit", "event 43: a=1, b=2")]
    e = events[0]
    assert (e.user, e.address, e.port, e.host, e.pid, e.log, e.more["event"], at(e)) == ("ana", "203.0.113.9", 50000, "OFFICE-PC", 700, "Windows Security", 4625, "2026-12-30 09:14:01")
    assert events[1].address == "198.51.100.7" and e.raw.startswith("<Event ") and e.raw.endswith("</Event>")
    # as Event Viewer saves them, in the UTF-16 that PowerShell writes, and cut off part way through
    whole = f'<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n<Events>{text}</Events>'
    assert [x.message for x in read(whole.encode("utf-16"))[1]] == [x.message for x in events]
    assert len(read(text.encode("utf-16-le"))[1]) == 10
    log, some = read(whole[:-300])
    assert len(some) == 10 and log.unread == 1


def test_windows_xml_cant_grow():
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;">]><Events>' + windows(1, "P", "a=&b;") + "</Events>"
    log, (e,) = read(bomb)
    assert log.unread == 1 and "&b;" in e.message


def test_web_servers():
    log, (a, b, c) = read("""\
203.0.113.9 - - [30/Dec/2026:09:15:36 +0100] "GET /admin HTTP/1.1" 403 12 "-" "curl/8.0"
198.51.100.7 - ana [30/Dec/2026:09:16:36 +0100] "GET / HTTP/1.1" 200 2326 "-" "Mozilla/5.0"
shop.example - - [30/Dec/2026:09:16:37 +0100] "POST /x HTTP/1.1" 502 0 "-" "Mozilla/5.0"
""")
    assert log.format == "web server"
    assert (a.what, a.address, a.message, a.more["status"], at(a)) == ("request-refused", "203.0.113.9", "GET /admin 403", 403, "2026-12-30 08:15:36")
    assert (b.what, b.user) == ("request", "ana") and (c.what, c.level, c.address, c.more["from"]) == ("request-failed", "error", "", "shop.example")
    e = one('2026/12/30 09:15:36 [error] 77#77: *5 open() "/srv/x" failed (2: No such file or directory), client: 203.0.113.9, server: _, request: "GET /x HTTP/1.1"\n')
    assert (e.program, e.level, e.address, e.pid, e.more["request"]) == ("nginx", "error", "203.0.113.9", 77, "GET /x HTTP/1.1")
    e = one("[Wed Dec 30 09:15:36.123456 2026] [authz_core:error] [pid 12:tid 99] [client 203.0.113.9:5000] AH01630: client denied\n")
    assert (e.program, e.level, e.address, e.port, e.pid, e.message, at(e)) == ("apache", "error", "203.0.113.9", 5000, 12, "AH01630: client denied", "2026-12-30 09:15:36")
    log, (e,) = read("""\
#Software: Microsoft Internet Information Services 10.0
#Fields: date time s-ip cs-method cs-uri-stem cs-uri-query s-port cs-username c-ip cs(User-Agent) sc-status
2026-12-30 09:15:36 192.0.2.7 GET /login a=1 443 - 203.0.113.9 Mozilla/5.0 401
""".replace("\n", "\r\n"), zone=parse_zone("+05:00"))
    assert (e.what, e.address, e.message, at(e), log.format, log.unread) == ("request-refused", "203.0.113.9", "GET /login?a=1 401", "2026-12-30 09:15:36", "IIS", 0)


def test_firewall_logs():
    log, (a, b) = read("""\
#Version: 1.5
#Software: Microsoft Windows Firewall
#Time Format: Local
#Fields: date time action protocol src-ip dst-ip src-port dst-port size tcpflags tcpsyn tcpack tcpwin icmptype icmpcode info path

2026-12-30 09:15:36 DROP TCP 203.0.113.9 192.0.2.7 40000 3389 52 S 1 0 64240 - - - RECEIVE
2026-12-30 09:15:37 ALLOW UDP 192.0.2.7 198.51.100.7 40001 53 0 - - - - - - - SEND
""")
    assert (log.format, log.unread) == ("Windows Firewall", 0)
    assert (a.what, a.address, a.port, a.more["destination_port"], b.what, b.address, b.port) == ("blocked", "203.0.113.9", 40000, 3389, "allowed", "198.51.100.7", 53)


def test_json_and_pairs():
    log, (a, b, c, d) = read("\n".join(json.dumps(x) for x in (
        {"ts": 1798622041.5, "level": "warning", "msg": "slow", "logger": "db", "took_ms": 812, "tags": ["a"]},
        {"@timestamp": "2026-12-30T09:14:01Z", "log.level": "error", "message": "no", "host": {"name": "web1"}, "source": {"ip": "203.0.113.9", "port": 5}, "user": {"name": "ana"}},
        {"time": 1798622041000, "level": 50, "msg": "it broke", "pid": 7, "hostname": "h"},
        {"ts": "2026-12-30T09:14:01Z", "request": {"remote_ip": "203.0.113.9", "method": "GET", "uri": "/x"}, "status": 500})))
    assert log.format == "JSON" and log.unread == 0
    assert (a.level, a.message, a.program, a.more) == ("warn", "slow", "db", {"took_ms": 812, "tags": '["a"]'}) and a.when.timestamp() == 1798622041.5
    assert (b.level, b.host, b.address, b.port, b.user, b.more) == ("error", "web1", "203.0.113.9", 5, "ana", {})
    assert (c.level, c.pid, c.host) == ("error", 7, "h") and c.when.timestamp() == 1798622041
    assert (d.what, d.level, d.message, d.address) == ("request-failed", "error", "GET /x 500", "203.0.113.9")
    log, (e,) = read('time=2026-12-30T09:14:01Z level=info msg="it is up" user=ana port=80\n')
    assert (log.format, e.message, e.user, e.port, e.level) == ("key=value", "it is up", "ana", 80, "info")


def test_a_programs_own_log_keeps_its_traces_together():
    log, events = read("""\
2026-12-30 09:15:40,123 - shop.pay - ERROR - it went wrong
Traceback (most recent call last):
  File "x.py", line 1
ValueError: no
2026-12-30T09:15:41Z INFO server: ready
[2026-12-30 09:15:42.5] warn: disk nearly full
2026-12-30T09:15:43Z Starting worker: 3
2026-12-30 09:15:44.001 UTC [77] LOG:  checkpoint complete
""")
    assert (log.format, log.unread) == ("program's log", 0)
    assert [(e.level, e.program, e.message.split("\n")[0]) for e in events] == [
        ("error", "shop.pay", "it went wrong"), ("info", "server", "ready"), ("warn", "", "disk nearly full"), ("", "", "Starting worker: 3"), ("info", "", "checkpoint complete")]
    assert events[0].message.endswith("ValueError: no") and events[0].raw.count("\n") == 3
    assert at(events[4]) == "2026-12-30 09:15:44"


def test_what_isnt_read_is_kept():
    log, events = read("Dec 30 09:00:00 h a[1]: x\n\nsomething with a=1 b=2 in it\nDec 30 09:00:01 h a[1]: y\n")
    assert log.unread == 1 and [e.message for e in events] == ["x", "something with a=1 b=2 in it", "y"]
    log, events = read("only words\nand more\n")
    assert (log.format, log.unread, len(events)) == ("", 2, 2)
    assert read("")[1] == [] and read("[]")[1] == []


def test_packed_files_and_files_that_arent_logs(tmp_path):
    for name, pack in (("a.gz", gzip.compress), ("a.bz2", bz2.compress), ("a.xz", lzma.compress)):
        (tmp_path / name).write_bytes(pack(AUTH.encode()))
        assert len(list(LogFile(tmp_path / name))) == 14
    for data, words in ((b"ElfFile\0" + b"\0" * 90, "only the beginning"), (b"LPKSHHRH" + b"\0" * 90, "journalctl --file"), (b"\x7fELF\0\0", "isn't a log"), (gzip.compress(AUTH.encode())[:-90], "not all of it"),
                        (b'[{"a": 1}, {', "can't be read")):
        with pytest.raises(LogError) as e:
            read(data)
        assert words in f"{e.value.message} {e.value.hint}"
    with pytest.raises(LogError, match="there's no file"):
        read_logs([tmp_path / "gone.log"])


def test_nothing_a_log_can_say_stops_it():
    rng = random.Random(25)
    lines = [x for x in AUTH.splitlines()] + ['{"a": {"b": [1]}, "level": true, "time": 1e300, "port": "x", "ip": 7}', '{"__REALTIME_TIMESTAMP": "x", "MESSAGE": [], "PRIORITY": "9"}',
        '{"__REALTIME_TIMESTAMP": "99999999999999999999", "MESSAGE": ["a", "b"]}', "2026-13-45 99:99:99 INFO x", "<999>Dec 30 09:00:00 h a: x", "#Fields: date time src-ip", "#Fields:",
        '{"eventMessage": null, "processImagePath": null}', "2026-12-30 09:14:01.123456-0800 0x1 Error 0x0 1 0 a: b", windows(4625, data="IpPort=x|LogonType=2"), "[" * 5000, '{"a":' * 5000,
        '1.2.3.4 - - [30/Dec/2026:09:15:36 +0100] "GET /admin HTTP/1.1" 403 12', "[Wed Dec 30 09:15:36 2026] [error] [client x] no", "a=1 b=2 time=0", "\0\0", "\ud800".encode("utf-8", "surrogatepass").decode("latin-1")]
    for _ in range(1500):
        picked = [rng.choice(lines) for _ in range(rng.randint(1, 4))]
        line = "\n".join(picked)
        for _ in range(rng.randint(0, 4)):
            at_ = rng.randrange(len(line) + 1)
            line = line[:at_] + rng.choice(["", " ", '"', "\x1b", "é", "[", "9", "\n", "=", ":"]) + line[at_ + rng.randint(0, 3):]
        try:
            events = list(LogFile(line.split("\n"), newest=NEWEST))
        except LogError:
            continue
        for e in events:
            assert set(e.row()) >= set(COLUMNS) and json.dumps(e.to_dict()) is not None


@pytest.mark.parametrize("line", [
    "sshd[1]: Failed password for {from 1.1.1.1 port 1 }x", "sudo: a : TTY=a ; PWD={ ; USER=a}", "sudo: a : TTY=a ; PWD=a ; USER=a{ ; ENV=a}", "x: pam_a(a:a): authentication failure {a}",
    "kernel: {Out of memory}", "kernel: {a[1]}", "kernel: IN= OUT= {a}", "fail2ban.x: {NOTICE [}", "useradd: {add '}", "{(a}", "CRON: (a) CMD ({(}"])
def test_a_long_line_made_to_be_slow_isnt(line):
    before, _, rest = line.partition("{")
    again, _, after = rest.partition("}")
    whole = before + again * (100_000 // len(again)) + after
    start = time.perf_counter()
    for text in (f"Dec 30 09:14:01 h {whole}", f"2026-12-30 09:14:01.123456-0800  h {whole}", whole, "a=1 b=2 " + whole):
        assert len(list(LogFile([text], newest=NEWEST))) == 1
    assert time.perf_counter() - start < 5


# --------------------------------------------------------------- times and filters
def test_moments_as_people_write_them():
    now = dt.datetime(2026, 12, 30, 15, 0).astimezone()
    for text, want in (("30m", "2026-12-30 14:30"), ("1.5h", "2026-12-30 13:30"), ("today", "2026-12-30 00:00"), ("yesterday", "2026-12-29 00:00"), ("10:30", "2026-12-30 10:30"),
                       ("2026-12-01", "2026-12-01 00:00"), ("2026-12-01 10:30", "2026-12-01 10:30"), ("now", "2026-12-30 15:00")):
        assert parse_moment(text, now).strftime("%Y-%m-%d %H:%M") == want
    assert parse_moment("2026-12-01", now, end=True).strftime("%Y-%m-%d %H:%M") == "2026-12-02 00:00"
    for bad in ("soon", "2026-02-31", "99:99", "999999999999w", ""):
        with pytest.raises(LogError):
            parse_moment(bad, now)
    assert parse_zone("utc") is UTC and parse_zone("-0330").utcoffset(None) == dt.timedelta(hours=-3, minutes=-30)
    with pytest.raises(LogError):
        parse_zone("Nowhere/Atall")


def test_words_with_an_order():
    orders = {"level": LEVELS}
    rows = [{"level": x} for x in ("debug", "info", "warn", "error", "emerg", None, "odd")]

    def kept(q):
        fits = compile_query(q, ["level"], orders)
        return [r["level"] for r in rows if fits(r)]
    assert kept("level >= warning") == ["warn", "error", "emerg"] and kept("level < notice") == ["debug", "info"]
    assert kept("level = err") == ["error"] and kept("level != error") == ["debug", "info", "warn", "emerg", "odd"]
    assert kept("level = e*") == ["error", "emerg"] and kept("level = -") == [None] and kept("not level >= info") == ["debug", None, "odd"]
    with pytest.raises(QueryError) as e:
        compile_query("level > bad", ["level"], orders)
    assert e.value.hint == "debug, info, notice, warn, error, crit, alert, emerg"
    view = RecordView(["level"], rows, orders=orders, query="LEVEL >= error")
    assert [r["level"] for r in view.shown] == ["error", "emerg"]


def test_several_logs_in_order(tmp_path):
    (tmp_path / "auth.log").write_text(AUTH, encoding="utf-8")
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "app.log").write_text("2026-12-30 09:15:23 ERROR no\nwords\n2026-12-30 09:30:00 INFO yes\n", encoding="utf-8")
    (tmp_path / "web" / "picture").write_bytes(b"\x89PNG\0\0")
    os.utime(tmp_path / "auth.log", (1798700000, 1798700000))
    got = read_logs([tmp_path, tmp_path / "auth.log"], zone=UTC)
    assert got.read == 16 and [f.format for f in got.files] == ["system log", "program's log"]
    assert len(got.problems) == 1 and "picture" in got.problems[0]
    assert [e.when for e in got.events] == sorted(e.when for e in got.events) and got.events[2].message == "no\nwords"
    assert "16 events from 2 files (system log, program's log)" == got.summary
    tried = read_logs([tmp_path], "address = 203.0.113.* and what = sign-in-failed", zone=UTC)
    assert [e.user for e in tried.events] == ["admin"] and tried.summary.endswith(", 1 shown")
    start, stop = (dt.datetime(2026, 12, 30, 9, m, tzinfo=UTC) for m in (18, 20))
    assert [e.what for e in read_logs([tmp_path / "auth.log"], since=start, until=stop, zone=UTC).events] == ["service-started", "service-failed", "blocked"]
    few = read_logs([tmp_path], most=3, zone=UTC)
    assert (len(few.events), few.left_out, few.events[-1].message) == (3, 13, "yes")
    with pytest.raises(QueryError, match="usr"):
        read_logs([tmp_path], "usr = ana")


# ---------------------------------------------------------------- what's printed
def test_what_a_log_holds_cant_reach_the_terminal():
    assert one_line("a\x1b[2J\x07b\tc\nd\x9b\u202e") == "a\\x1b[2J\\x07b c⏎ d\\x9b\\u202e"
    assert one_line("abcdef", 4) == "abc…"
    rows = list(csv.reader(io.StringIO(events_csv([Event(message="=1+1", program="a", more={"k": 1})]))))
    assert rows[0] == [*COLUMNS, "more"] and rows[1][COLUMNS.index("message")] == "'=1+1" and json.loads(rows[1][-1]) == {"k": 1}


def test_the_command(tmp_path, capsys, monkeypatch):
    path = tmp_path / "auth.log"
    path.write_text(AUTH + "Dec 30 09:22:00 server a[1]: \x1b[31mred\n", encoding="utf-8")
    assert main(["logs", str(path), "--filter", "what = sign-in-failed", "--format", "json"]) == 0
    (got,) = json.loads(capsys.readouterr().out)
    assert (got["user"], got["address"], got["program"]) == ("admin", "203.0.113.9", "sshd") and got["raw"] in AUTH
    assert main(["logs", str(path)]) == 0
    out = capsys.readouterr()
    assert "sign-in-failed" in out.out and "\x1b" not in out.out and "15 events from auth.log" in out.err
    assert main(["logs", str(path), "--format", "csv", "--filter", "user = bob"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 3
    assert main(["logs", str(path), "--filter", "user = nobody"]) == 1
    capsys.readouterr()

    class Piped:
        buffer = io.BytesIO(b"2026-12-30 09:00:00 ERROR no\n")

        def isatty(self):
            return False
    monkeypatch.setattr(sys, "stdin", Piped())
    assert main(["logs", "-", "--zone", "utc", "--since", "2026-12-30 08:59"]) in (0, 1)
    assert "from what was piped in" in capsys.readouterr().err
    for bad, words in ((["logs", str(path), "--everything"], "always read whole"), (["logs", "--follow", "--since", "1h"], "from now on"), (["logs", str(path), "--filter", "usr = x"], "did you mean user"), (["logs", str(path), "--since", "soon"], "can't read 'soon'"),
                       (["logs", str(tmp_path / "gone")], "there's no file"), (["logs", str(path), "--format", "markdown"], "text, json or csv")):
        with pytest.raises(SystemExit):
            main(bad)
        assert words in " ".join(capsys.readouterr().err.split())


# --------------------------------------------------------------------- the screens
def test_the_screens(tmp_path):
    path = tmp_path / "auth.log"
    path.write_text(AUTH + "Dec 30 09:22:00 server a[1]: \x1b[31mred\nwhat is this\n", encoding="utf-8")
    app = App(LogsScene(lambda: read_logs([path], zone=UTC)), headless=(150, 32))
    app.step()
    app.wait_until(lambda: app.scene.view is not None)
    shot = app.step()
    assert "16 events from auth.log (system log)" in shot and "kept as they were written: 1" in shot
    assert "Somebody signed in" in shot and "publickey" in shot and "sign-in-failed" in shot
    app.feed("/", *"what = blocked", "enter", "enter")
    app.step()
    assert isinstance(app.scene, EventScene)
    shot = app.step()
    assert "blocked: something was stopped" in shot and "destination_port" in shot and "What happened around it on" in shot
    app.feed("end")
    assert "As the log had it" in app.step()
    app.feed("ctrl+y", "end", "home", "escape")
    app.step()
    assert isinstance(app.scene, LogsScene) and len(app.scene.view.shown) == 1
    app.feed("backspace", "p")
    app.step()
    assert app.scene.view.query == "level >= warn" and app.scene.view.shown == [] and "no events fit" in app.step()
    app.feed("p")
    app.step()
    assert len(app.scene.view.shown) == 16
    app.scene.view.set_query("user = bob or user = ana")
    app.scene.worries()
    assert app.scene.view.query == "level >= warn and (user = bob or user = ana)"
    app.scene.worries()
    assert app.scene.view.query == "user = bob or user = ana"
    app.scene.refresh()
    app.wait_until(lambda: not app.scene.busy)
    assert app.scene.view.query == "user = bob or user = ana"


def test_the_screen_when_it_cant():
    def no():
        raise LogError("no such luck", hint="try later")
    app = App(LogsScene(no), headless=(100, 20))
    app.step()
    app.wait_until(lambda: not app.scene.busy)
    assert "no such luck (try later)" in app.step()
    e = Event(message="a\x1bb\nlong " + "word " * 80, raw="x", more={"k": "v\nw"})
    assert all("\x1b" not in text and len(text) <= 60 for text, _style in EventScene(e).lines(60))
