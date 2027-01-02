"""Putting a firewall rule file in place, safely: it goes back by itself unless you say to keep it.

Only hearthglyph's own set of rules is ever changed, so nobody else's is touched and undoing is simple:

- Linux: a table of its own, ``inet hearthglyph``
- macOS: an anchor of its own, ``com.apple/hearthglyph``, which the rules macOS starts with already look in. ``/etc/pf.conf``
  isn't changed, and neither is the application firewall's list
- Windows: a group of rules, ``hearthglyph``. What happens to what no rule names belongs to the whole firewall there, so what it was
  is kept, and put back

::

    plan = plan_rules(parse_rules(text))        # what would be done, what's left out, and what to look out for
    applier = Applier()
    applier.apply(plan, 60)                     # it goes back after 60 seconds
    applier.keep()                              # unless you say so

Before anything is changed, a second program is started that does nothing but wait and put it back. It goes on without the
terminal, so being cut off, closing the window or a crash here doesn't stop it. It needs an administrator.

On Linux and macOS the rules last until the computer restarts. On Windows they last until they're undone.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from .allowed import Connection, Here, decide, overall
from .firewall import Firewall, FirewallError, Rule, _find
from .rulefile import _NETWORKS, RuleFile, this_system, translate

__all__ = ["plan_rules", "Plan", "Applier", "is_administrator", "block_address", "unblock_address", "blocked_file"]

ANCHOR = "com.apple/hearthglyph"
_CLEAR = "table inet hearthglyph\ndelete table inet hearthglyph\n"      # the first line makes it, so that there's always one to delete
_STOPS = ("block", "refuse")
_KNOWN = {"sharingd": "AirDrop", "rapportd": "Handoff", "ControlCenter": "AirPlay", "sshd": "signing in from other computers",
          "screensharingd": "screen sharing", "smbd": "file sharing", "cupsd": "printing"}
Runner = Callable[..., "tuple[int | None, str, str]"]


def _run(command: Sequence[str], text: str = "") -> tuple[int | None, str, str]:
    try:
        done = subprocess.run(list(command), input=text, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return None, "", str(e)
    return done.returncode, done.stdout, done.stderr


# ------------------------------------------------------------------------- the plan
@dataclass
class Plan:
    """What :meth:`Applier.apply` would do: the ``text`` that's handed to ``tool``, the rules ``left_out`` with why, ``warnings`` on what
    could go wrong, and ``notes``. ``defaults`` is what happens to what no rule names. ``file`` is the rule file it's from, and ``write`` what that
    file will say once the rules are kept, if it's to be changed."""
    system: str
    text: str
    tool: str
    defaults: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    left_out: list[tuple[Rule, str]] = field(default_factory=list)
    file: str = ""
    write: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"system": self.system, "tool": self.tool, "text": self.text, "defaults": self.defaults, "warnings": self.warnings, "notes": self.notes,
                "left_out": [{"rule": r.raw, "why": why} for r, why in self.left_out]}


def plan_rules(rules: RuleFile, system: str = "", walls: Sequence[Firewall] = (), here: Here | None = None, signed_in: tuple[str, int] | None = None) -> Plan:
    """Work out what putting a rule file in place would do. Nothing is changed.

    :param system: which system (this one, unless you say)
    :param walls: the rules here now (:func:`~hearthglyph.bench.firewall.read_firewalls`), to say what would stop working
    :param here: what's known about the computer (:func:`~hearthglyph.bench.allowed.this_computer`)
    :param signed_in: the address you're signed in from and the port, if you are from another computer

    :raises FirewallError: it isn't built for this system
    """
    system = system or this_system()
    if not system:
        raise FirewallError(f"changing the firewall isn't built for {sys.platform}", hint="it's for Windows, macOS and Linux")
    here = here or Here()
    got = translate(rules, system, here.networks)
    tool = {"linux": "nft -f -", "mac": f"pfctl -a {ANCHOR} -f -", "windows": "PowerShell"}[system]
    plan = Plan(system, got.parts[0][1], tool, dict(rules.defaults), [], got.notes, got.left_out)
    if system == "mac":                                                # that list is macOS's own, and couldn't be put back for certain
        plan.left_out += [(r, "it needs the list macOS's application firewall keeps, and only hearthglyph's own rules are changed. "
                              "Do that one in System Settings, or see --for mac") for r in rules.on("mac") if r.program and r not in [x for x, _ in got.left_out]]
    if system != "windows" and any("LocalSubnet" in (*r.source, *r.destination) for r in rules.on(system)):
        nets = ", ".join(str(n) for n in here.networks or () if not n.is_loopback) or "no network at all"
        plan.notes.append(f"“local” means the networks you're on now: {nets}. On another network, apply it again.")
    plan.notes.append("They last until they're undone." if system == "windows" else "They last until this computer restarts, or until they're undone.")
    plan.warnings = _warnings(rules, system, [w for w in walls if not w.problem and w.on is not None], here, signed_in)
    if system == "mac":
        plan.warnings.append("Connections that are open now may be cut off, and have to be made again.")
    return plan


def _after(walls: Sequence[Firewall], file: Firewall, system: str, c: Connection, here: Here, leaves: Sequence[str] = ()) -> str:
    """What would happen to a connection with the file in place too.

    :param leaves: the ways whose default leaves it to the other rules
    """
    a = decide(file, c, here)
    if system != "windows" and c.direction not in leaves or not a.verdict or a.ways[-1].rule is not None:
        return a.verdict                                               # there, what no rule in the file names is still up to the other rules
    for w in walls:
        now = decide(w, c, here)
        if not now.verdict or now.ways[-1].rule is not None:
            return now.verdict
    return a.verdict


def _warnings(rules: RuleFile, system: str, walls: Sequence[Firewall], here: Here, signed_in: tuple[str, int] | None) -> list[str]:
    out = []
    file = rules.firewall(system)
    leaves = [way for way, does in rules.defaults.items() if does == "leave"]
    active = [p.name for w in walls for p in w.profiles if p.active]
    for p in file.profiles:
        p.active = p.name in active if active else None
    if signed_in is not None:
        source, port = signed_in
        would = _after(walls, file, system, Connection("in", "tcp", port, source), here, leaves)
        if would != "allow":
            out.append(f"You're signed in from {source or 'another computer'}, and the file {'would' if would else 'might'} not let you in on port {port} again. "
                       "You'd be cut off until it goes back.")
    if not rules.defaults.keys() - set(leaves) and (off := [p.name for w in walls for p in w.profiles if not p.on and p.active is not False]):
        out.append(f"Windows Firewall is turned off for {' and '.join(off)} networks, so the rules do nothing there until it's turned on.")
    near = next((str(n[-2]) for n in here.networks or () if n.version == 4 and n.num_addresses > 2 and not n.is_loopback), "192.168.1.254")
    stopped: dict[str, list[str]] = {}
    looked: dict[int, tuple[str, tuple[str, ...] | None]] = {}
    for x in here.listening or ():
        if x.reach == "this computer only" or x.proto.endswith("6") or f"{x.proto} {x.port}" in [q for v in stopped.values() for q in v]:
            continue
        if x.pid and here.look is not None and x.pid not in looked:
            looked[x.pid] = here.look(x.pid)
        path, services = looked.get(x.pid or 0, ("", None))
        c = Connection("in", x.proto[:3], x.port, near, program=path or x.process, services=services)
        if walls and overall([decide(w, c, here) for w in walls]) in _STOPS:
            continue
        if _after(walls, file, system, c, here, leaves) in _STOPS:
            name = re.split(r"[\\/]", path or x.process or "a program that isn't known")[-1]
            stopped.setdefault(name, []).append(f"{x.proto} {x.port}")
    if stopped:
        said = [f"{name} ({_KNOWN[name] + ': ' if name in _KNOWN else ''}{', '.join(ports[:4])}{f' and {len(ports) - 4} more' if len(ports) > 4 else ''})"
                for name, ports in stopped.items()]
        out.append("Other computers could no longer reach what's listening here now: " + ", ".join(said[:12]) + (f" and {len(said) - 12} more" if len(said) > 12 else "") + ".")
    if _after(walls, file, system, Connection("out", "udp", 53, "", "1.1.1.1"), here, leaves) in _STOPS and _after(
            walls, file, system, Connection("out", "udp", 53, "", near), here, leaves) in _STOPS:
        out.append("Nothing here could look up names (udp port 53 out), so most of the internet would seem to be gone.")
    if rules.defaults["in"] == "allow":
        out.append("It lets in whatever no rule names. “default in block” is safer.")
    return out


def _signed_in(run: Runner = _run) -> tuple[str, int] | None:
    """Where you're signed in from, if it's another computer. sudo hides what ssh says, so it asks who as well."""
    said = os.environ.get("SSH_CONNECTION", "").split()
    if len(said) == 4 and said[3].isdigit():
        return said[0], int(said[3])
    if sys.platform == "win32":
        return ("", 3389) if os.environ.get("SESSIONNAME", "").upper().startswith("RDP") else None
    m = re.search(r"\(([^()]+)\)\s*$", run(["who", "-m"])[1].strip())
    if not m or m[1].startswith(":") or m[1].startswith("tmux"):       # a screen of this computer's own
        return None
    try:
        return str(ipaddress.ip_address(m[1].partition("%")[0])), 22
    except ValueError:
        return "", 22


# --------------------------------------------------- what has to be remembered, where only an administrator can write
class _Files:
    """Notes in a folder that's emptied when the computer restarts, as the rules are."""

    def __init__(self, folder: str = "") -> None:
        self.folder = Path(folder or ("/run/hearthglyph" if sys.platform.startswith("linux") and os.path.isdir("/run") else "/var/run/hearthglyph"))

    def read(self, name: str) -> dict[str, Any] | None:
        try:
            return json.loads((self.folder / name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:
            raise FirewallError(f"{self.folder / name} can't be read: {e}") from None

    def write(self, name: str, value: dict[str, Any] | None) -> None:
        try:
            self.folder.mkdir(mode=0o700, exist_ok=True)
            there = self.folder.lstat()
            if self.folder.is_symlink() or hasattr(os, "geteuid") and (there.st_uid != os.geteuid() or there.st_mode & 0o022):
                raise FirewallError(f"{self.folder} belongs to someone else, so it isn't safe to use", hint="delete it, and try again")
            if value is None:
                (self.folder / name).unlink(missing_ok=True)
                return
            part = self.folder / f"{name}.{os.getpid()}"
            part.write_text(json.dumps(value), encoding="utf-8")
            os.replace(part, self.folder / name)
        except OSError as e:
            raise FirewallError(f"{self.folder} can't be written: {e}") from None

    def take(self, name: str) -> dict[str, Any] | None:
        """Read a note and remove it, for only one of those who ask at the same moment."""
        mine = self.folder / f"{name}.{os.getpid()}.taken"
        try:
            os.rename(self.folder / name, mine)
        except FileNotFoundError:
            return None
        try:
            return self.read(mine.name)
        finally:
            mine.unlink(missing_ok=True)


class _Registry:                                                       # pragma: no cover: only Windows has one
    """Notes in the part of the registry that only an administrator can write."""

    def __init__(self, folder: str = "") -> None:
        self.folder = folder or r"SOFTWARE\hearthglyph\firewall"

    def read(self, name: str) -> dict[str, Any] | None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{self.folder}\{name}") as key:    # type: ignore[attr-defined]
                return json.loads(winreg.QueryValueEx(key, "")[0])     # type: ignore[attr-defined]
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:
            raise FirewallError(f"the note {name} in the registry can't be read: {e}") from None

    def write(self, name: str, value: dict[str, Any] | None) -> None:
        import winreg
        try:
            if value is None:
                self.take(name)
                return
            with winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, rf"{self.folder}\{name}") as key:  # type: ignore[attr-defined]
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, json.dumps(value))                 # type: ignore[attr-defined]
        except OSError as e:
            raise FirewallError(f"the registry can't be written: {e}") from None

    def take(self, name: str) -> dict[str, Any] | None:
        import winreg
        got = self.read(name)
        try:
            winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE, rf"{self.folder}\{name}")               # type: ignore[attr-defined]
        except FileNotFoundError:                                      # someone else was first
            return None
        return got


# ---------------------------------------------------------------------- each system
class _Linux:
    def __init__(self, run: Runner) -> None:
        self.run = run
        self.nft = _find("nft") or "nft"

    def ask(self, *words: str, text: str = "", what: str) -> str:
        code, out, err = self.run([self.nft, *words], text)
        if code != 0:
            raise FirewallError(f"nft couldn't {what}: {_first(err)}")
        return out

    def before(self, kept: dict[str, Any] | None) -> dict[str, Any]:
        code, out, err = self.run([self.nft, "list", "table", "inet", "hearthglyph"], "")
        if code != 0 and "No such file" not in err:
            raise FirewallError(f"nft couldn't be asked: {_first(err)}", hint="is nftables installed?")
        return {"rules": out if code == 0 else ""}

    def check(self, plan: Plan) -> None:
        self.ask("-c", "-f", "-", text=plan.text, what="read the rules, so nothing was changed")

    def on(self, plan: Plan, note: Callable[[str, Any], None]) -> None:
        self.ask("-f", "-", text=plan.text, what="put the rules in place")
        self.ask("list", "table", "inet", "hearthglyph", what="find the rules afterwards")

    def back(self, before: dict[str, Any], tried: dict[str, Any]) -> list[str]:
        self.ask("-f", "-", text=_CLEAR + before["rules"], what="put the rules back")
        return []

    def kept(self, tried: dict[str, Any], old: dict[str, Any] | None) -> None:
        pass


class _Mac:
    def __init__(self, run: Runner) -> None:
        self.run = run
        self.tool = "/sbin/pfctl"

    def ask(self, *words: str, text: str = "", what: str) -> str:
        code, out, err = self.run([self.tool, *words], text)
        if code != 0:
            wrong = [x for x in err.splitlines() if x.strip() and not re.match(r"pfctl: Use of -f|present in the main|See /etc/pf|No ALTQ|ALTQ ", x)]
            raise FirewallError(f"pfctl couldn't {what}: {_first(wrong[0] if wrong else '')}")
        return out + "\n" + err

    def before(self, kept: dict[str, Any] | None) -> dict[str, Any]:
        main = self.ask("-s", "rules", what="be asked")
        if not re.search(r'^anchor "com\.apple/\*" all', main, re.M):
            raise FirewallError("pf's main rules don't look in com.apple/*, as they do when macOS starts, so hearthglyph's would never be used",
                                hint="someone has loaded other rules. sudo pfctl -f /etc/pf.conf loads macOS's own again")
        code, out, _err = self.run([self.tool, "-a", ANCHOR, "-s", "rules"], "")
        return {"rules": (kept or {}).get("text") or out if code == 0 and out.strip() else ""}

    def check(self, plan: Plan) -> None:
        self.ask("-n", "-a", ANCHOR, "-f", "-", text=plan.text, what="read the rules, so nothing was changed")

    def on(self, plan: Plan, note: Callable[[str, Any], None]) -> None:
        self.ask("-a", ANCHOR, "-f", "-", text=plan.text, what="put the rules in place")
        m = re.search(r"Token\s*:\s*(\d+)", self.ask("-E", what="turn pf on"))     # it stays on for as long as anyone holds one of these
        if m:
            note("token", m[1])
        if "Status: Enabled" not in self.ask("-s", "info", what="be asked"):
            raise FirewallError("pf didn't turn on")

    def back(self, before: dict[str, Any], tried: dict[str, Any]) -> list[str]:
        if before["rules"]:
            self.ask("-a", ANCHOR, "-f", "-", text=before["rules"], what="put the rules back")
        else:
            self.ask("-a", ANCHOR, "-F", "rules", what="take the rules away")
        self.release(tried)
        return []

    def release(self, tried: dict[str, Any] | None) -> None:
        if tried and str(tried.get("token", "")).isdigit():
            self.run([self.tool, "-X", tried["token"]], "")            # pf goes off if nobody else needs it. If it's off already, that's fine

    def kept(self, tried: dict[str, Any], old: dict[str, Any] | None) -> None:
        self.release(old)


class _Windows:
    _SAY = "Get-NetFirewallProfile -Profile Domain,Private,Public | ForEach-Object { \"$($_.Name) $($_.Enabled) $($_.DefaultInboundAction) $($_.DefaultOutboundAction) $($_.LogBlocked) $($_.LogAllowed)\" }"
    _GROUP = "Get-NetFirewallRule -Group 'hearthglyph' -ErrorAction SilentlyContinue"

    def __init__(self, run: Runner) -> None:
        self.run = run
        self.tool = os.environ.get("SystemRoot", r"C:\Windows") + r"\System32\WindowsPowerShell\v1.0\powershell.exe"

    def ask(self, *lines: str, what: str) -> str:
        """Run some lines, a few at a time, since there's a limit to how long a command can be."""
        out = ""
        batch: list[str] = []
        for i, line in enumerate(lines):
            batch.append(line)
            if i + 1 < len(lines) and sum(map(len, batch)) + len(lines[i + 1]) < 12000:
                continue
            code, said, err = self.run([self.tool, "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference = 'Stop'; " + "; ".join(batch)], "")
            if code != 0:
                raise FirewallError(f"PowerShell couldn't {what}: {_first(err)}")
            out += said
            batch = []
        return out

    def profiles(self) -> list[list[str]]:
        got = [x.split() for x in self.ask(self._SAY, what="read the firewall's settings").splitlines() if x.strip()]
        if sorted(x[0].lower() for x in got) != list(_NETWORKS) or any(len(x) != 6 or not all(re.fullmatch(r"\w+", w) for w in x) for x in got):
            raise FirewallError("the firewall's settings couldn't be read, so they couldn't be put back either. Nothing was changed")
        return got

    def before(self, kept: dict[str, Any] | None) -> dict[str, Any]:
        many = self.ask(f"@({self._GROUP}).Count", what="count hearthglyph's rules").strip()
        if many != "0" and kept is None:
            raise FirewallError("there are rules in the group hearthglyph that weren't put there by --apply", hint="--undo removes them")
        return {"rules": kept["text"] if many != "0" and kept else "", "profiles": self.profiles()}

    def check(self, plan: Plan) -> None:
        pass                                                           # it can't be asked to only read them. A fault undoes it all

    def lines(self, text: str) -> list[str]:
        return [x + (" | Out-Null" if x.startswith("New-") else "") for x in text.splitlines() if x.strip()]

    def on(self, plan: Plan, note: Callable[[str, Any], None]) -> None:
        self.ask(f"{self._GROUP} | Remove-NetFirewallRule", *self.lines(plan.text), what="put the rules in place")
        note("set", self.profiles())

    def settings(self, profiles: list[list[str]]) -> list[str]:
        return [f"Set-NetFirewallProfile -Profile {name} -Enabled {on} -DefaultInboundAction {way_in} -DefaultOutboundAction {way_out} "
                f"-LogBlocked {blocked} -LogAllowed {allowed}" for name, on, way_in, way_out, blocked, allowed in profiles]

    def back(self, before: dict[str, Any], tried: dict[str, Any]) -> list[str]:
        said = []
        want = [[*x, "NotConfigured", "NotConfigured"][:6] for x in before.get("profiles") or []]       # noted before there was a log to turn on
        if want and tried.get("set") and tried.get("by_hand"):         # undone later: what somebody has set since is theirs
            now = {x[0]: x for x in self.profiles()}
            mine = {x[0]: x for x in tried["set"]}
            theirs = [x for x in want if now[x[0]][:len(mine.get(x[0], ()))] != mine.get(x[0])]
            want = [x for x in want if x not in theirs]
            said = [f"The settings for {x[0].lower()} networks have been changed since, so they were left alone." for x in theirs]
        # the settings first: they're what could be keeping you out
        self.ask(*self.settings(want), f"{self._GROUP} | Remove-NetFirewallRule", *[x for x in self.lines(before["rules"]) if x.startswith("New-")], what="put the rules back")
        return said

    def kept(self, tried: dict[str, Any], old: dict[str, Any] | None) -> None:
        pass


def is_administrator() -> bool:
    """Whether this is running as an administrator (root, with sudo)."""
    if sys.platform == "win32":
        import ctypes
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())         # type: ignore[attr-defined]
        except (AttributeError, OSError):
            return False
    return os.geteuid() == 0


def _first(text: str) -> str:
    got = [x.strip() for x in text.splitlines() if x.strip()]
    return got[0][:300] if got else "it didn't say why"


# ------------------------------------------------------------------- blocking an address
_NEW_FILE = """# What hearthglyph firewall --block has blocked. It only blocks: everything else is as the other rules have it.
default in leave
default out leave
"""


def blocked_file() -> Path:
    """Where :func:`block_address` keeps what's blocked, unless a file is named."""
    from ..term.store import data_dir
    return data_dir("hearthglyph", create=False) / "blocked.rules"


def block_address(text: str, address: str, why: str = "", networks: Sequence[Any] = ()) -> tuple[str, str]:
    """A rule file with an address, or a network, blocked both ways, and what to look out for. Nothing is changed.

    :param text: the rule file, or empty for a new one
    :param why: the rules' name
    :param networks: this computer's own networks and name servers (:func:`~hearthglyph.bench.blocklist.own_networks`)
    :raises FirewallError: it isn't an address, or is one that shouldn't be blocked
    """
    net = _blockable(address)
    beware = ""
    if any(net.version == n.version and net.overlaps(n) for n in networks):
        if net.num_addresses > 1 or any(n.num_addresses == 1 and n == net for n in networks):
            raise FirewallError(f"{net.with_prefixlen if net.num_addresses > 1 else net[0]} is one of your own networks, or the server this computer asks for names", hint="blocking it would cut this computer off")
        beware = f"{net[0]} is on your own network. If it's your router, this computer would be cut off. Somebody else can have that address tomorrow, too."
    name = re.sub(r'["\x00-\x1f\x7f]', "", why)[:60].strip() or "blocked"
    shown = str(net[0]) if net.num_addresses == 1 else str(net)
    have = {_rule_address(line) for line in text.splitlines()}
    lines = [line for line in (f'block in from {shown} as "{name}"', f'block out to {shown} as "{name}"') if _rule_address(line) not in have]
    return _with_lines(text or _NEW_FILE, lines), beware


def unblock_address(text: str, address: str) -> str:
    """A rule file without the lines that block an address, or a network, both ways.

    :raises FirewallError: it isn't an address, or the file has no such line
    """
    net = _blockable(address)
    left = [line for line in text.splitlines() if (_rule_address(line) or ("", None))[1] != net]
    if len(left) == len(text.splitlines()):
        raise FirewallError(f"the file has no line that blocks {address} and nothing else")
    return "\n".join(left) + "\n"


def _with_lines(text: str, lines: Sequence[str]) -> str:
    """Rules for every system, put before the first section if there is one."""
    old = text.splitlines()
    at = next((n for n, x in enumerate(old) if re.match(r"\s*\[", x)), len(old))
    return "\n".join([*old[:at], *lines, *([""] if lines and at < len(old) else []), *old[at:]]) + "\n"


def _rule_address(line: str) -> "tuple[str, Any] | None":
    """Which way a line blocks an address, and the address, if that's all it does."""
    m = re.fullmatch(r'\s*(block in from|block out to) ([^\s,]+)(?: as "[^"]*")?\s*(?:#.*)?', line, re.I)
    try:
        return (m[1].lower(), ipaddress.ip_network(m[2], strict=False)) if m else None
    except ValueError:
        return None


def _blockable(address: str) -> Any:
    try:
        net = ipaddress.ip_network(address.strip().strip("[]"), strict=False)
    except ValueError:
        raise FirewallError(f"{address!r} isn't an address, such as 203.0.113.9, or a network, such as 203.0.113.0/24") from None
    if net.version == 6 and (mapped := net[0].ipv4_mapped) is not None and net.prefixlen >= 96:
        net = ipaddress.ip_network(f"{mapped}/{net.prefixlen - 96}", strict=False)
    if net.is_loopback or net.is_multicast or net.is_unspecified or net[0].is_link_local and net.version == 6 or net.broadcast_address == ipaddress.ip_address("255.255.255.255") and net.version == 4:
        raise FirewallError(f"{address} isn't another computer's address, so blocking it does no good")
    if net.prefixlen < (8 if net.version == 4 else 19):
        raise FirewallError(f"{address} is too much of the internet to block")
    return net


def _write_file(path: Path, text: str) -> None:
    """Change a rule file all at once. It stays its owner's, also when an administrator does this for them."""
    part = path.with_name(f"{path.name}.{secrets.token_hex(4)}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        like = path.stat() if path.exists() else path.parent.stat()
        with open(part, "x", encoding="utf-8") as f:
            f.write(text)
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            os.chown(part, like.st_uid, like.st_gid)
        if path.exists():
            os.chmod(part, like.st_mode & 0o777)
        os.replace(part, path)
    except OSError as e:
        raise FirewallError(f"the rules are kept, but {path} couldn't be written: {e.strerror or e}") from None
    finally:
        part.unlink(missing_ok=True)


# ----------------------------------------------------------------- applying, and going back
class Applier:
    """Puts a :class:`Plan` in place, and takes it back. It needs an administrator.

    :param system: which system (this one, unless you say)
    :param run: runs a command, given its words and what to hand it (tests pass a pretend one)
    :param notes: where to remember what was there before
    :param watch: starts what puts it back, given the trial's name and its seconds, and gives a function to call once the rules are in place
    """

    def __init__(self, system: str = "", run: Runner = _run, notes: Any = None, watch: Callable[[str, float], Callable[[], None]] | None = None) -> None:
        self.system = system or this_system()
        if self.system not in ("linux", "mac", "windows"):
            raise FirewallError(f"changing the firewall isn't built for {sys.platform}", hint="it's for Windows, macOS and Linux")
        self.notes = notes if notes is not None else _Registry() if self.system == "windows" else _Files()
        self.at: Any = {"linux": _Linux, "mac": _Mac, "windows": _Windows}[self.system](run)
        self.watch = watch or (lambda name, seconds: _start_watching(name, seconds, str(self.notes.folder)))

    def trial(self) -> dict[str, Any] | None:
        """What's waiting to be kept, if anything."""
        return self.notes.read("trial")

    def apply(self, plan: Plan, seconds: float = 60) -> str:
        """Put the rules in place, to go back by itself after some ``seconds`` unless :meth:`keep` is called. If something goes wrong on the
        way, it goes back at once. Gives the trial's name.

        :raises FirewallError: it couldn't be done. Nothing is left changed, or it says so
        """
        if not 10 <= seconds <= 3600:
            raise FirewallError("the time before it goes back is from 10 seconds to an hour")
        if plan.system != self.system:
            raise FirewallError(f"these rules are written out for {plan.system}, not {self.system}")
        old = self.trial()
        if old is not None:
            if time.time() < old["until"]:
                raise FirewallError("there are rules being tried already", hint="--keep-it keeps them, and --undo puts back what was there")
            self._undo_trial()                                         # what should have put it back never could: the computer restarted, say
        kept = self.notes.read("kept")
        before = self.at.before(kept)
        self.at.check(plan)
        name = secrets.token_hex(8)
        trial: dict[str, Any] = {"name": name, "until": time.time() + seconds + 600, "before": before, "text": plan.text, "file": plan.file, "write": plan.write}

        def note(key: str, value: Any) -> None:
            trial[key] = value
            self.notes.write("trial", trial)
        self.notes.write("trial", trial)
        try:
            ready = self.watch(name, seconds)
        except BaseException:
            self.notes.write("trial", None)                            # nothing has been changed yet
            raise
        try:
            self.at.on(plan, note)
        except BaseException as e:
            try:
                self._undo_trial()
            except FirewallError as worse:
                raise FirewallError(f"{e}. Then it couldn't be put back: {worse.message}", hint="it will be tried again in a moment. If not, use --undo") from None
            raise
        finally:
            ready()
        return name

    def keep(self) -> bool:
        """Keep the rules that are being tried, and change their file if it's to be. False if there are none: they may have gone back already.

        :raises FirewallError: they're kept, but their file couldn't be written
        """
        trial = self.notes.take("trial")
        if trial is None:
            return False
        old = self.notes.read("kept")
        self.notes.write("kept", {"text": trial["text"], "token": trial.get("token", ""), "set": trial.get("set"), "file": trial.get("file", ""),
                                  "first": (old or {}).get("first") or trial["before"].get("profiles")})
        self.at.kept(trial, old)
        if trial.get("write"):
            _write_file(Path(trial["file"]), trial["write"])
        return True

    def kept_from(self) -> "str | None":
        """The file that the rules which were kept are from, empty if that isn't known, or None if none are kept."""
        kept = self.notes.read("kept")
        return None if kept is None else str(kept.get("file") or "")

    def _undo_trial(self, name: str = "") -> bool:
        """Put back what was there before a trial. False if it's been kept or put back already."""
        there = self.notes.read("trial")
        if there is None or name and there["name"] != name:
            return False
        trial = self.notes.take("trial")
        if trial is None:
            return False
        try:
            self.at.back(trial["before"], trial)
        except BaseException:
            self.notes.write("trial", trial)                           # so that it can be tried again
            raise
        return True

    def undo(self) -> str:
        """If rules are being tried, put back what was there before. Otherwise, take away the rules that were kept. It says what it did.

        :raises FirewallError: it couldn't be done
        """
        if self._undo_trial():
            return "Put back as it was before."
        kept = self.notes.read("kept") or {}
        said = self.at.back({"rules": "", "profiles": kept.get("first")}, {**kept, "by_hand": True})
        self.notes.write("kept", None)
        return " ".join(["hearthglyph's rules are gone, and nobody else's were touched.", *said])


# ------------------------------------------------------------ the program that puts it back
def _start_watching(name: str, seconds: float, folder: str) -> Callable[[], None]:
    """Start it, and wait until it says it's there. What's given back tells it the rules are in place, so that its time begins."""
    command = [sys.executable, "-m", "hearthglyph.bench.apply", name, str(seconds), folder]
    how: dict[str, Any] = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL, "cwd": str(Path(__file__).resolve().parents[2])}
    try:
        if sys.platform == "win32":
            quiet = 0x08000000 | 0x00000200                            # no window, and not part of this one's group
            try:
                child = subprocess.Popen(command, creationflags=quiet | 0x01000000, **how)      # nor of the job it's in, if that's allowed
            except OSError:
                child = subprocess.Popen(command, creationflags=quiet, **how)
        else:
            child = subprocess.Popen(command, start_new_session=True, **how)
    except OSError as e:
        raise FirewallError(f"the program that puts it back couldn't be started, so nothing was changed: {e}") from None
    assert child.stdin is not None and child.stdout is not None
    said: list[bytes] = []
    listener = threading.Thread(target=lambda: said.append(child.stdout.readline()), daemon=True)      # type: ignore[union-attr]
    listener.start()
    listener.join(20)
    if not said or said[0].strip() != b"ready":
        child.kill()
        raise FirewallError("the program that puts it back didn't start, so nothing was changed")

    def ready() -> None:
        try:
            child.stdin.close()                                        # type: ignore[union-attr]
        except OSError:
            pass
        child.returncode = child.returncode if child.returncode is not None else 0    # it's meant to go on without this one
    return ready


def _watch(name: str, seconds: float, folder: str, applier: Applier | None = None) -> int:
    """Wait, and put it back unless it's been kept."""
    now = threading.Event()
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, lambda *_: now.set())                # being told to stop is no reason to leave it as it is
    if applier is None:
        applier = Applier(notes=_Registry(folder) if this_system() == "windows" else _Files(folder))
    placed = threading.Event()

    def listen() -> None:
        while os.read(0, 100):
            pass
        placed.set()                                                   # closed: it's in place, or whoever was doing it is gone
    print("ready", flush=True)
    threading.Thread(target=listen, daemon=True).start()
    placed.wait(600)
    end = time.monotonic() + seconds
    while time.monotonic() < end and not now.wait(0.5):
        there = applier.trial()
        if there is None or there["name"] != name:
            return 0                                                   # it's been kept, or put back
    for wait in (1, 2, 5, 10, 30, 60, 0):
        try:
            applier._undo_trial(name)
            return 0
        except Exception:                                              # it has to go on trying, whatever went wrong
            time.sleep(wait)
    return 1


if __name__ == "__main__":
    sys.exit(_watch(sys.argv[1], float(sys.argv[2]), sys.argv[3]))
