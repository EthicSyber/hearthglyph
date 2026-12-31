"""Linux's audit log, ``/var/log/audit/audit.log``: the records the kernel and the sign-in programs write, put together into events.

One thing that happens is several records with the same number: the call to the kernel, the words a program was started with, the folder it was in, the files.
:mod:`hearthglyph.bench.logs` reads the log with this, and makes one event of them. Values that the log has as numbers of letters (hexadecimal) are read back as
text, and what it adds at the end of a line, such as names for its numbers, is used if it's there.
"""
from __future__ import annotations

import ipaddress
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Iterator

__all__ = ["AuditRecord", "AuditEvent", "read_record", "read_records"]

_LINE = re.compile(r"(?:node=(\S+) )?type=(\w+(?:\[\d+\])?) msg=audit\((\d{1,11})(?:\.(\d{1,3}))?:(\d+)\):? ?(.*)$", re.S)
_VALUE = re.compile(r"""([A-Za-z_][\w-]*(?:\[\d+\])?)=("[^"]*"|'[^']*'|[^\s,]*)""")
_WORDS = {"comm", "exe", "name", "cwd", "proctitle", "acct", "cmd", "data", "path", "dir", "key", "vm", "grp", "new_group", "watch", "ocomm", "file"}
_X86 = {59: "execve", 322: "execveat", 42: "connect", 2: "open", 257: "openat", 437: "openat2", 85: "creat", 135: "personality", 319: "memfd_create", 99: "sysinfo", 103: "syslog",
        133: "mknod", 259: "mknodat", 87: "unlink", 263: "unlinkat", 84: "rmdir", 82: "rename", 264: "renameat", 316: "renameat2", 90: "chmod", 91: "fchmod", 268: "fchmodat",
        92: "chown", 93: "fchown", 260: "fchownat", 94: "lchown", 101: "ptrace", 175: "init_module", 313: "finit_module", 176: "delete_module", 41: "socket", 49: "bind",
        43: "accept", 288: "accept4", 62: "kill", 105: "setuid", 106: "setgid", 117: "setresuid", 113: "setreuid", 188: "setxattr", 165: "mount", 166: "umount2",
        170: "sethostname", 164: "settimeofday", 227: "clock_settime", 159: "adjtimex", 86: "link", 265: "linkat", 88: "symlink", 266: "symlinkat", 76: "truncate",
        77: "ftruncate", 83: "mkdir", 258: "mkdirat", 321: "bpf", 298: "perf_event_open", 310: "process_vm_readv", 311: "process_vm_writev", 161: "chroot",
        155: "pivot_root", 272: "unshare", 308: "setns", 167: "swapon", 169: "reboot", 246: "kexec_load", 320: "kexec_file_load"}
_ARM = {221: "execve", 281: "execveat", 203: "connect", 56: "openat", 437: "openat2", 92: "personality", 279: "memfd_create", 179: "sysinfo", 116: "syslog", 33: "mknodat",
        35: "unlinkat", 38: "renameat", 276: "renameat2", 52: "fchmod", 53: "fchmodat", 55: "fchown", 54: "fchownat", 117: "ptrace", 105: "init_module", 273: "finit_module",
        106: "delete_module", 198: "socket", 200: "bind", 202: "accept", 242: "accept4", 129: "kill", 146: "setuid", 144: "setgid", 147: "setresuid", 145: "setreuid",
        5: "setxattr", 40: "mount", 39: "umount2", 161: "sethostname", 170: "settimeofday", 112: "clock_settime", 171: "adjtimex", 37: "linkat", 36: "symlinkat",
        45: "truncate", 46: "ftruncate", 34: "mkdirat", 280: "bpf", 241: "perf_event_open", 270: "process_vm_readv", 271: "process_vm_writev", 51: "chroot",
        41: "pivot_root", 97: "unshare", 268: "setns", 224: "swapon", 142: "reboot", 104: "kexec_load", 294: "kexec_file_load"}
_CALLS = {"c000003e": _X86, "c00000b7": _ARM, "40000003": {11: "execve", 358: "execveat", 5: "open", 295: "openat", 362: "connect"}}
_UNSET = ("", "4294967295", "-1", "unset")
_NOTHING = ("", "?", "(null)", "(none)")


@dataclass
class AuditRecord:
    """One line: its ``type``, when it was written in seconds since 1970, the ``number`` of the event it's a part of, the computer (``node``, if it says) and
    its ``fields``. ``alone`` is whether nothing else belongs to the event."""
    type: str
    when: float
    number: int
    node: str = ""
    fields: dict[str, str] = field(default_factory=dict)
    alone: bool = False


def _letters(v: str) -> str:
    """Text that's written as the numbers of its letters."""
    if len(v) < 2 or len(v) % 2 or not re.fullmatch(r"[0-9A-Fa-f]+", v):
        return v
    return bytes.fromhex(v).decode("utf-8", "replace").rstrip("\0").replace("\0", " ").replace("\x01", " ")


def read_record(line: str) -> AuditRecord | None:
    """One line of the log, or None if it isn't one."""
    m = _LINE.match(line)
    if m is None:
        return None
    out = AuditRecord(m[2], int(m[3]) + int((m[4] or "0").ljust(3, "0")) / 1000, int(m[5]), m[1] or "")
    said, _, names = m[6].partition("\x1d")
    given = out.type == "EXECVE"
    parts: dict[str, dict[int, str]] = {}

    def read(text: str) -> None:
        for x in _VALUE.finditer(text):
            name, v = x[1], x[2]
            if name == "msg" and v[:1] == "'":
                out.alone = True
                read(v[1:-1])
                continue
            argument = given and re.match(r"a(\d+)(?:\[(\d+)\])?$", name)
            if v[:1] == '"' and len(v) > 1:
                v = v[1:-1]
            elif argument or name in _WORDS or name.startswith("new-") and v.isalnum() and len(v) > 9:
                v = _letters(v)
            if argument and argument[2]:                               # a long one comes in pieces
                parts.setdefault("a" + argument[1], {})[int(argument[2])] = v
            elif v not in _NOTHING:
                out.fields.setdefault(name, v)
    read(said)
    for name, pieces in parts.items():
        out.fields[name] = "".join(pieces[k] for k in sorted(pieces))
    if names:
        for x in _VALUE.finditer(names):
            out.fields.setdefault(x[1], x[2].strip('"'))
    if " avc: " in f" {said}" and (x := re.search(r"avc: +(\w+) +\{ ([^}]*) \}", said)):
        out.fields.update(avc=x[1], permission=x[2])
    return out


def read_records(raw: str) -> list[AuditRecord]:
    """The records in the lines of one event."""
    return [x for line in raw.split("\n") if (x := read_record(line)) is not None]


@dataclass
class AuditEvent:
    """The records of one thing that happened."""
    records: list[AuditRecord] = field(default_factory=list)
    raw: list[str] = field(default_factory=list)

    @property
    def done(self) -> bool:
        """Whether the last of its records is there."""
        return self.records[0].alone or self.records[-1].type in ("PROCTITLE", "EOE")

    def first(self, name: str, kind: str = "") -> str:
        """A field, from the first record that has it."""
        return next((x.fields[name] for x in self.records if name in x.fields and (not kind or x.type == kind)), "")

    @property
    def call(self) -> str:
        """What the kernel was asked for, such as ``execve``."""
        n = self.first("syscall", "SYSCALL")
        return self.first("SYSCALL", "SYSCALL") or (_CALLS.get(self.first("arch", "SYSCALL").lower(), {}).get(int(n), f"call {n}") if n.isdigit() and len(n) < 9 else n)

    @property
    def command(self) -> str:
        """The words a program was started with."""
        given = next((x.fields for x in self.records if x.type == "EXECVE"), None)
        if given:
            words = sorted(((int(k[1:]), v) for k, v in given.items() if re.fullmatch(r"a\d{1,7}", k)))
            if words:
                return " ".join(v for _, v in words)
        return self.first("proctitle")

    def user(self, *names: str) -> str:
        """Who: a name if the log has one, or a number, from the first of the fields that says."""
        for name in names:
            number = self.first(name)
            if number not in _UNSET:
                return self.first(name.upper()) or ("root" if number == "0" else number)
        return ""

    @property
    def paths(self) -> list[tuple[str, str]]:
        """The files it was about, and what became of each: ``CREATE``, ``DELETE``, ``NORMAL``... The folders they're in are left out."""
        cwd = self.first("cwd").rstrip("/")
        out = []
        for x in self.records:
            name, kind = x.fields.get("name", ""), x.fields.get("nametype", "")
            if x.type == "PATH" and name and kind != "PARENT":
                out.append((name if name[:1] == "/" or not cwd or not re.match(r"[\w.~]", name) else f"{cwd}/{name.removeprefix('./')}", kind))
        return out

    @property
    def other_end(self) -> tuple[str, int]:
        """The address and port of a connection."""
        try:
            data = bytes.fromhex(self.first("saddr", "SOCKADDR"))
        except ValueError:
            return "", 0
        family = data[0] if data else 0                                # both kinds of processor that are read here begin with the lower half
        if family == 2 and len(data) >= 8:
            return str(ipaddress.IPv4Address(data[4:8])), int.from_bytes(data[2:4], "big")
        if family == 10 and len(data) >= 24:
            ip = ipaddress.IPv6Address(data[8:24])
            return str(ip.ipv4_mapped or ip), int.from_bytes(data[2:4], "big")
        return "", 0


class _Joined:
    """Puts the records of an event together. The records of two that happen at once can be mixed, so a few are kept open."""

    def __init__(self, most: int = 32) -> None:
        self.open: "OrderedDict[tuple[str, int, float], AuditEvent]" = OrderedDict()
        self.most = most

    def add(self, record: AuditRecord, line: str) -> Iterator[AuditEvent]:
        """One more, and the events that are whole by now, in order."""
        key = (record.node, record.number, record.when)
        event = self.open.get(key)
        if event is None:
            event = self.open[key] = AuditEvent()
        event.records.append(record)
        event.raw.append(line)
        while self.open:
            first = next(iter(self.open.values()))
            if not (first.done or len(self.open) > self.most or len(first.records) > 5000 or first.records[0].when < record.when - 2):
                return
            yield self.open.popitem(last=False)[1]

    def rest(self) -> Iterator[AuditEvent]:
        """Those that are left: there's nothing more for now."""
        while self.open:
            yield self.open.popitem(last=False)[1]


_USER_SAID = {"USER_LOGIN": ("sign-in", "sign-in-failed"), "USER_LOGOUT": ("sign-out", ""), "ADD_USER": ("account-added", ""), "DEL_USER": ("account-removed", ""),
              "USER_CHAUTHTOK": ("password-changed", ""), "USER_CMD": ("admin", "admin-refused"), "SERVICE_START": ("service-started", "service-failed"),
              "SERVICE_STOP": ("service-stopped", "service-failed"), "SYSTEM_BOOT": ("computer-started", ""), "SYSTEM_SHUTDOWN": ("computer-stopped", "")}
_USER_WORDS = {"sign-in": "{who} signed in{where}", "sign-in-failed": "{who} couldn't sign in{where}", "unknown-user": "somebody tried a name that isn't there{where}",
               "sign-out": "{who} signed out", "account-added": "the account {who} was made",
               "account-removed": "the account {who} was removed", "password-changed": "the password of {who} was changed", "admin": "{who} ran as administrator: {cmd}",
               "admin-refused": "{who} was refused administrator rights: {cmd}", "service-started": "the service {unit} started", "service-stopped": "the service {unit} stopped",
               "service-failed": "the service {unit} failed", "computer-started": "the computer started", "computer-stopped": "the computer was shut down"}


def _summed(x: AuditEvent, programs: "OrderedDict[int, tuple[str, str]]") -> dict[str, Any]:
    """An event in the words that :class:`~hearthglyph.bench.logs.Event` has: its fields, by name.

    :param programs: what the programs that were started before are, by number: it's added to
    """
    head = x.records[0]
    got: dict[str, Any] = {"host": head.node, "level": "info", "what": "", "user": x.user("auid", "uid"), "address": "", "port": 0}
    exe, comm, pid, ppid = x.first("exe"), x.first("comm"), x.first("pid"), x.first("ppid")
    got["program"] = exe.removesuffix(" (deleted)").rpartition("/")[2] or comm
    got["pid"] = int(pid) if pid.isdigit() and len(pid) < 12 else 0
    more: dict[str, Any] = {"type": head.type, "audit": head.number}
    kinds = list(dict.fromkeys(r.type for r in x.records))
    if len(kinds) > 1:
        more["type"] = "SYSCALL" if "SYSCALL" in kinds else head.type
        more["records"] = " ".join(kinds)
    fine = {"yes": True, "success": True, "1": True, "no": False, "failed": False, "0": False}.get(x.first("success") or x.first("res"), None)
    if x.first("exit") in ("-115", "EINPROGRESS"):                     # a connection that's still being made
        fine = None
    if head.alone:
        acct = x.first("acct") or x.first("ID") or (x.user("id") if x.first("id") else "")
        if acct and head.type != "USER_CMD":
            got["user"] = acct
        try:
            got["address"] = str(ipaddress.ip_address(x.first("addr")))
        except ValueError:
            pass
        good, bad = _USER_SAID.get(head.type, ("", ""))
        if head.type == "USER_LOGIN" and got["user"].strip("()") in ("invalid user", "unknown", "unknown user"):
            got["user"], bad = "", "unknown-user"
        got["what"] = good if fine is not False else bad
        more.update({k: v for k, v in head.fields.items() if k not in ("pid", "addr", "acct", "msg") and k not in more})
        words = _USER_WORDS.get(got["what"], "")
        got["message"] = words.format(who=got["user"] or "somebody", where=f" from {got['address']}" if got["address"] else "", unit=x.first("unit") or "of no name",
                                      cmd=x.first("cmd") or "something") if words else f"{head.type}: " + " ".join(f"{k}={v}" for k, v in head.fields.items() if k in (
                                          "op", "acct", "exe", "addr", "unit", "cmd", "terminal", "res"))
    else:
        call, command, paths, (address, port) = x.call, x.command, x.paths, x.other_end
        got["address"], got["port"] = address, port
        started = "EXECVE" in kinds or call in ("execve", "execveat") and fine is not False
        for name, v in (("file", exe), ("comm", comm), ("call", call), ("command", command), ("folder", x.first("cwd")), ("key", x.first("key")), ("ppid", ppid), ("uid", x.first("uid")),
                        ("auid", "" if x.first("auid") in _UNSET else x.first("auid")), ("terminal", x.first("tty"))):
            if v and v != "(none)":
                more[name] = v
        made, gone = ([p for p, kind in paths if kind == k] for k in ("CREATE", "DELETE"))
        if paths and not started:
            more["path"] = paths[-1][0]
        parent = programs.get(int(ppid)) if ppid.isdigit() and len(ppid) < 12 else None
        if parent:
            more["parent"], more["parent command"] = parent
        who = exe or comm or (command.split() or ["something"])[0]
        if started:
            got["what"] = "program-started"
            got["message"] = f"{who} was started" + (f" by {got['user']}" if got["user"] else "") + (f": {command}" if command else "")
            if got["pid"] and fine is not False:
                programs[got["pid"]] = (exe, command)
                programs.move_to_end(got["pid"])
                if len(programs) > 20_000:
                    programs.popitem(last=False)
        elif head.type == "AVC" or "AVC" in kinds:
            refused = x.first("avc") == "denied" or x.first("apparmor").strip('"') == "DENIED"
            what = x.first("permission") or x.first("operation").strip('"')
            on = x.first("name") or x.first("path")
            got["message"] = f"{who} was {'refused' if refused else 'let do'}: {what}" + (f" {on}" if on else "")
            got["level"] = "warn" if refused else "info"
        elif address and call == "connect":
            more["connected"] = True
            got["message"] = f"{who} connected to {address} port {port}"
        elif made and fine is not False:
            more["made"] = made
            got["message"] = f"{who} made {', '.join(made[:4])}"
        elif gone and fine is not False:
            got["message"] = f"{who} removed {', '.join(gone[:4])}"
        elif call:
            about = more.get("path") or address
            got["message"] = f"{who} asked for {call}" + (f": {about}" if about else "")
        else:
            got["message"] = f"{head.type}: " + " ".join(f"{k}={v}" for k, v in list(head.fields.items())[:10])
            for k, v in head.fields.items():
                more.setdefault(k, v)
        if fine is False and call:
            got["message"] += " (it was refused)" if x.first("exit") in ("-1", "-13", "EPERM", "EACCES") else " (it failed)"
    if fine is False:
        got["level"] = "warn"
    got["more"] = more
    return got


def _values(records: list[AuditRecord], name: str) -> tuple[Any, ...]:
    """A field as rules for this log have it: from any record of the event. What a program was given comes before what the kernel was."""
    if name == "type":
        return tuple(dict.fromkeys(r.type for r in records))
    if re.fullmatch(r"a\d+", name) and any(r.type == "EXECVE" for r in records):
        records = [r for r in records if r.type == "EXECVE"]
    out = tuple(dict.fromkeys(r.fields[name] for r in records if name in r.fields))
    if not out and name == "SYSCALL":
        call = AuditEvent(records).call
        return (call,) if call else ()
    return out
