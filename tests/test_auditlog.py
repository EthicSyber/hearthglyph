"""Linux's audit log: its records read, put together, kept, followed, and tried against rules."""
import datetime as dt
import threading
import time

import pytest

from hearthglyph.bench import ownlog
from hearthglyph.bench.auditlog import read_record
from hearthglyph.bench.detect import detect_events, detect_logs
from hearthglyph.bench.logs import Event, LogFile, Reading, read_logs
from hearthglyph.bench.logstore import LogStore
from hearthglyph.bench.sigma import SigmaError, parse_rules

START = 1767085200


def hexed(text):
    return text.encode().hex().upper()


def started(number, *words, exe="/usr/bin/oven", pid=100, ppid=1, uid=1000, second=0, names=""):
    at = f"msg=audit({START + second}.250:{number})"
    given = " ".join(f'a{n}="{x}"' if " " not in x else f"a{n}={hexed(x)}" for n, x in enumerate(words))
    return [f'type=SYSCALL {at}: arch=c000003e syscall=59 success=yes exit=0 a0=55d0 a1=55e0 a2=0 a3=8 items=2 ppid={ppid} pid={pid} auid=1000 uid={uid} gid=0 euid={uid} tty=pts0 ses=3 '
            f'comm="{words[0]}" exe="{exe}" key="programs"{names}',
            f"type=EXECVE {at}: argc={len(words)} {given}", f'type=CWD {at}: cwd="/home/ana"', f'type=PATH {at}: item=0 name="{exe}" inode=1 mode=0100755 nametype=NORMAL',
            f"type=PROCTITLE {at}: proctitle={hexed(chr(0).join(words))}"]


def said(number, kind, words, second=0):
    return f"type={kind} msg=audit({START + second}.001:{number}): pid=9 uid=0 auid=4294967295 ses=4294967295 msg='{words}'"


def read(*lines, name="audit.log"):
    return list(LogFile([x for line in lines for x in ([line] if isinstance(line, str) else line)], name))


def test_a_program_starting():
    e, = read(started(7, "oven", "--name", "rye bread", exe="/usr/bin/oven"))
    assert e.when.timestamp() == START + 0.25 and (e.what, e.program, e.pid, e.user, e.log, e.level) == ("program-started", "oven", 100, "1000", "audit log", "info")
    assert e.message == "/usr/bin/oven was started by 1000: oven --name rye bread" and e.more["records"] == "SYSCALL EXECVE CWD PATH PROCTITLE"
    assert {k: e.more[k] for k in ("type", "audit", "file", "command", "folder", "key", "ppid", "uid", "call")} == {
        "type": "SYSCALL", "audit": 7, "file": "/usr/bin/oven", "command": "oven --name rye bread", "folder": "/home/ana", "key": "programs", "ppid": "1", "uid": "1000", "call": "execve"}
    assert e.raw.count("\n") == 4 and e.raw.startswith("type=SYSCALL")


def test_names_that_are_added_to_a_line():
    e, = read(started(7, "oven", names='\x1dARCH=x86_64 SYSCALL=execve AUID="ana" UID="ana" GID="root"'))
    assert e.user == "ana" and "by ana" in e.message
    first = read_record(started(7, "oven", names='\x1dSYSCALL=execve AUID="ana"')[0])
    assert first.fields["SYSCALL"] == "execve" and first.fields["syscall"] == "59"


def test_who_started_whom():
    events = read(started(1, "server", exe="/usr/sbin/server", pid=50), started(2, "sh", "-c", "id; ls", exe="/bin/sh", pid=51, ppid=50))
    assert events[1].more["parent"] == "/usr/sbin/server" and events[1].more["parent command"] == "server" and "parent" not in events[0].more


def test_records_of_two_that_are_mixed():
    a, b = started(1, "one", pid=1), started(2, "two", pid=2)
    mixed = [a[0], b[0], a[1], b[1], a[2], b[2], b[3], b[4], a[3], a[4]]
    got = read(mixed)
    assert [(e.pid, e.more["command"], e.raw.count("\n")) for e in got] == [(1, "one", 4), (2, "two", 4)]
    # one that's never finished doesn't hold up the rest for ever
    got = read(a[:2], started(3, "three", second=60), started(4, "four", second=61))
    assert [e.more["command"] for e in got] == ["one", "three", "four"]


@pytest.mark.parametrize("line, what, user, address, message", [
    (said(1, "USER_LOGIN", 'op=login id=1000 exe="/usr/sbin/sshd" hostname=203.0.113.9 addr=203.0.113.9 terminal=ssh res=success'), "sign-in", "1000", "203.0.113.9", "1000 signed in from 203.0.113.9"),
    (said(1, "USER_LOGIN", 'op=login acct="ana" exe="/usr/sbin/sshd" addr=203.0.113.9 res=failed'), "sign-in-failed", "ana", "203.0.113.9", "ana couldn't sign in from 203.0.113.9"),
    (said(1, "USER_LOGIN", f'op=login acct={hexed("(unknown user)")} exe="/usr/sbin/sshd" addr=203.0.113.9 res=failed'), "unknown-user", "", "203.0.113.9", "somebody tried a name that isn't there from 203.0.113.9"),
    (said(1, "ADD_USER", 'op=adding user acct="baker" exe="/usr/sbin/useradd" hostname=? addr=? res=success'), "account-added", "baker", "", "the account baker was made"),
    (said(1, "SERVICE_STOP", 'unit=oven comm="systemd" exe="/usr/lib/systemd/systemd" hostname=? addr=? terminal=? res=success'), "service-stopped", "root", "", "the service oven stopped"),
    (said(1, "USER_CMD", f'cwd="/home/ana" cmd={hexed("apt update")} terminal=pts/0 res=success').replace("auid=4294967295", "auid=1000"), "admin", "1000", "", "1000 ran as administrator: apt update"),
])
def test_what_programs_say(line, what, user, address, message):
    e, = read(line)
    assert (e.what, e.user, e.address, e.message) == (what, user, address, message)


def call(number, name, *rest, success="yes", leave=0):
    at = f"msg=audit({START}.250:{number})"
    return [f'type=SYSCALL {at}: arch=c00000b7 syscall={name} success={success} exit={leave} ppid=1 pid=9 auid=4294967295 uid=0 comm="vi" exe="/usr/bin/vi" key=(null)', *(x.replace("@", at) for x in rest)]


def test_files_and_connections():
    e, = read(call(1, 56, 'type=CWD @: cwd="/etc/oven"', 'type=PATH @: item=0 name="/etc/oven/" nametype=PARENT', 'type=PATH @: item=1 name="hot.conf" nametype=CREATE'))
    assert e.message == "/usr/bin/vi made /etc/oven/hot.conf" and e.more["made"] == ["/etc/oven/hot.conf"] and e.user == "root" and e.more["call"] == "openat"
    e, = read(call(1, 35, 'type=PATH @: item=1 name="/etc/hot.conf" nametype=DELETE'))
    assert e.message == "/usr/bin/vi removed /etc/hot.conf"
    e, = read(call(1, 56, 'type=PATH @: item=0 name="/etc/shadow" nametype=NORMAL', success="no", leave=-13))
    assert e.message == "/usr/bin/vi asked for openat: /etc/shadow (it was refused)" and e.level == "warn"
    e, = read(call(1, 203, "type=SOCKADDR @: saddr=020001BBCB0071090000000000000000"))
    assert (e.address, e.port, e.more["connected"]) == ("203.0.113.9", 443, True) and "connected to 203.0.113.9 port 443" in e.message
    e, = read(call(1, 203, "type=SOCKADDR @: saddr=0A0001BB0000000020010DB800000000000000000000000100000000", success="no", leave=-115))
    assert (e.address, e.port) == ("2001:db8::1", 443) and "failed" not in e.message
    e, = read('type=AVC msg=audit(1767085200.250:3): avc:  denied  { read } for  pid=9 comm="vi" name="shadow" dev="sda1" ino=5 scontext=a tcontext=b tclass=file permissive=0')
    assert e.message == "vi was refused: read shadow" and e.level == "warn"


def test_a_long_argument_comes_in_pieces():
    at = f"msg=audit({START}.250:1)"
    e, = read(f'type=SYSCALL {at}: arch=c000003e syscall=59 success=yes pid=9 uid=0 exe="/bin/sh"', f'type=EXECVE {at}: argc=3 a0="sh" a1="-c" a2_len=9 a2[0]="echo " a2[1]={hexed("a b")}', f"type=EXECVE {at}:  a3=\"end\"")
    assert e.more["command"].startswith("sh -c echo a b")


@pytest.mark.parametrize("line", ["type=", "type=X msg=audit(1.2:3)", "type=X msg=audit(99999999999.999:3): ", "type=EXECVE msg=audit(1.2:3): a0=4 a1[x]=\"", "type=SYSCALL msg=audit(1.2:3): pid=x ppid=99999999999999999999 syscall=99999999999999 saddr=zz",
                                  "type=SOCKADDR msg=audit(1.2:3): saddr=02", "type=X msg=audit(1.2:3): msg='", "type=PATH msg=audit(1.2:3): name=" + "41" * 100_000, "type=X msg=audit(1.2:3): " + "a='" * 100_000])
def test_odd_lines(line):
    began = time.monotonic()
    e, = read(line, started(1, "x")[0:0])
    assert e.raw == line and time.monotonic() - began < 5


def rule(detection, source):
    rules, not_used = parse_rules(f"title: A rule\nlogsource: {{{source}}}\ndetection:\n" + "\n".join("  " + x for x in detection.split("\n")))
    if not_used:
        raise SigmaError(not_used[0][1])
    return rules[0]


STARTS = "product: linux, category: process_creation"


def test_rules_on_it(tmp_path):
    lines = [*started(1, "server", exe="/usr/sbin/server", pid=50, uid=33), *started(2, "sh", "-c", "cat /etc/shadow", exe="/bin/sh", pid=51, ppid=50, uid=33), said(3, "SERVICE_STOP", "unit=auditd res=success"),
             *call(4, 56, 'type=PATH @: item=1 name="/etc/profile.d/x.sh" nametype=CREATE'), *call(5, 203, "type=SOCKADDR @: saddr=020001BBCB0071090000000000000000")]
    want = {
        "web": rule("s:\n  Image|endswith: /sh\n  ParentImage|endswith: /server\n  CommandLine|contains: /etc/shadow\n  User: '33'\n  CurrentDirectory: /home/ana\ncondition: s", STARTS),
        "given": rule("s:\n  type: EXECVE\n  a0: sh\n  a1: -c\ncondition: s", "product: linux, service: auditd"),
        "call": rule("s:\n  type: SYSCALL\n  SYSCALL: [execve, execveat]\n  euid: 33\n  exe|startswith: /bin/\ncondition: s", "product: linux, service: auditd"),
        "stop": rule("s:\n  type: SERVICE_STOP\n  unit: auditd\ncondition: s", "product: linux, service: auditd"),
        "file": rule("s:\n  TargetFilename|startswith: /etc/profile.d/\n  Image|endswith: /vi\ncondition: s", "product: linux, category: file_event"),
        "net": rule("s:\n  DestinationIp|cidr: 203.0.113.0/24\n  DestinationPort: 443\n  Initiated: 'true'\ncondition: s", "product: linux, category: network_connection"),
    }
    path = tmp_path / "audit.log"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for r in want.values():
        assert detect_logs([path], [r]).count == 1, r.for_log
    with LogStore(tmp_path / "store.db") as store:                     # and the same once it's been kept, once however often it's added
        assert store.add_logs([path]).added == 5 and store.add_logs([path]).added == 0
        for r in want.values():
            assert detect_logs(Reading(events=store.events()), [r]).count == 1, r.for_log
    with pytest.raises(SigmaError, match="linux registry_set"):
        rule("s: {a: 1}\ncondition: s", "product: linux, category: registry_set")


def test_sysmon_for_linux():
    xml = ('<Event><System><Provider Name="Linux-Sysmon" Guid="{ff032593-a8d3-4f13-b0d6-01fc615a0f97}"/><EventID>1</EventID><Level>4</Level><TimeCreated SystemTime="2026-12-30T09:00:00.500000000Z"/>'
           '<EventRecordID>5</EventRecordID><Channel>Linux-Sysmon/Operational</Channel><Computer>box</Computer></System><EventData><Data Name="Image">/usr/bin/oven</Data>'
           '<Data Name="CommandLine">oven --hot</Data><Data Name="User">ana</Data></EventData></Event>')
    e, = read(f"Dec 30 09:00:00 box sysmon[12]: {xml}", name="syslog")
    assert (e.log, e.what, e.host, e.user, e.message) == ("Sysmon for Linux", "program-started", "box", "ana", "/usr/bin/oven was started by ana: oven --hot")
    assert rule("s:\n  Image|endswith: /oven\n  CommandLine|contains: hot\ncondition: s", STARTS).fits(e)
    broken, = read("Dec 30 09:00:00 box sysmon[12]: <Event><oops", name="syslog")
    assert broken.log == "system log"


def test_in_this_computers_own_log(tmp_path, monkeypatch):
    """The journal has the sign-ins already, so only the rest of the audit log is added to it."""
    path = tmp_path / "audit.log"
    path.write_text("\n".join([*started(1, "old", second=-90_000), said(2, "USER_LOGIN", 'acct="ana" res=failed'), *started(3, "oven")]) + "\n", encoding="utf-8")
    monkeypatch.setattr(ownlog, "_AUDIT", str(path))
    monkeypatch.setattr(ownlog, "_UNIX", ())
    since = dt.datetime.fromtimestamp(START - 60, dt.timezone.utc)
    logs, _, problems = ownlog.own_logs(since, system="linux", run=lambda c: (0, '{"MESSAGE": "x"}\n', ""))
    assert len(logs) == 2 and logs[1].optional and problems == [] and [e.more["command"] for e in read_logs(logs[1:]).events] == ["oven"]

    events, over = [], threading.Event()
    sources = ownlog._sources
    monkeypatch.setattr(ownlog, "_printed", lambda command, stop: iter(()))
    source, optional = sources([], False, None, over.is_set, lambda c: (0, '{"MESSAGE": "x"}\n', ""), "linux")[1]
    thread = threading.Thread(target=lambda: events.extend(source), daemon=True)
    thread.start()
    time.sleep(1)
    with path.open("a", encoding="utf-8") as f:
        f.write("\n".join([said(4, "USER_LOGIN", 'acct="ana" res=failed'), *started(5, "new", "one", second=5)]) + "\n")
    time.sleep(3)
    over.set()
    thread.join(5)
    assert optional and [e.more["command"] for e in events] == ["new one"]


def test_one_that_needs_sudo(tmp_path, monkeypatch):
    monkeypatch.setattr(ownlog, "_AUDIT", str(tmp_path / "audit.log"))
    assert ownlog._audited() == (False, "")
    (tmp_path / "audit.log").write_text("", encoding="utf-8")
    assert ownlog._audited() == (True, "")
    monkeypatch.setattr(ownlog.os, "access", lambda *a: False)
    assert "sudo" in ownlog._audited()[1]


def test_nothing_is_lost_that_isnt_an_audit_line():
    got = read("type=SYSCALL msg=audit(1767085200.250:1): syscall=1 pid=9", "what's this", started(2, "x"))
    assert [e.message for e in got][1] == "what's this" and len(got) == 3
    assert detect_events([Event(log="audit log", raw="")], [rule("s: {type: X}\ncondition: s", "product: linux, service: auditd")]).count == 0
