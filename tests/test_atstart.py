"""Gathering logs from the moment you sign in."""
import functools
import io
import json
import os
import plistlib
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from xml.etree import ElementTree

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import atstart
from hearthglyph.bench.atstart import LABEL, UNIT, AtStart, Updated, at_work, go_unseen, keep_at_it, settings_of
from hearthglyph.bench.collect import Collector
from hearthglyph.bench.logs import LogError


class System:
    """Something that starts programs, and remembers what it was asked."""

    def __init__(self, fails=()):
        self.asked, self.fails, self.tasks = [], dict(fails), {}

    def __call__(self, command):
        self.asked.append([str(x) for x in command])
        words = " ".join(self.asked[-1])
        for part, code in self.fails.items():
            if part in words:
                return code, "", f"{part} was refused"
        if "/create" in command:
            self.tasks[command[3]] = Path(command[5]).read_bytes()
        if "/delete" in command:
            del self.tasks[command[3]]
        if "/query" in command and command[3] not in self.tasks:
            return 1, "", "there's none"
        return 0, "", ""

    def words(self):
        return [" ".join(x) for x in self.asked]


@pytest.fixture(autouse=True)
def own_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))
    for name in ("XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("USERNAME", "sam")
    monkeypatch.setenv("USERDOMAIN", "ATTIC")


def on(system, tmp_path, run=None, administrator=False):
    run = run or System()
    return AtStart(run, system, tmp_path / "home", administrator), run


def unit_words(text):
    """What systemd reads in ExecStart."""
    line = next(x for x in text.splitlines() if x.startswith("ExecStart="))
    return [json.loads(x).replace("%%", "%").replace("$$", "$") for x in re.findall(r'"(?:\\.|[^"\\])*"', line)]


AWKWARD = ["logs", "--collect", '--filter=message ~ "50% of $HOME" and path = "C:\\x"', "/a folder/x.log"]


def test_launchd(tmp_path):
    it, run = on("darwin", tmp_path)
    plan = it.plan(AWKWARD, tmp_path / "logs.db")
    assert run.asked == [] and not plan.file.exists()                  # a plan changes nothing
    it.set_up(plan)
    got = plistlib.loads(plan.file.read_bytes())
    assert plan.file == tmp_path / "home" / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    assert got["ProgramArguments"][:3] == [sys.executable, "-m", "hearthglyph"] and got["ProgramArguments"][3:7] == AWKWARD and "--in-background" in got["ProgramArguments"]
    assert got["RunAtLoad"] and got["KeepAlive"]
    uid = os.getuid() if hasattr(os, "getuid") else 0
    assert run.words() == [f"launchctl enable gui/{uid}/{LABEL}", f"launchctl bootstrap gui/{uid} {plan.file}"]
    now = it.standing()
    assert now.arguments == AWKWARD and not now.running and now.made
    assert it.take_away() and it.standing() is None and run.words()[-1] == f"launchctl bootout gui/{uid}/{LABEL}"
    assert not it.take_away()


def test_launchd_may_need_a_moment(tmp_path, monkeypatch):
    monkeypatch.setattr(atstart._time, "sleep", lambda s: None)
    left = [3]

    def run(command):
        if "bootstrap" in command and left[0]:
            left[0] -= 1
            return 5, "", "Bootstrap failed: 5: Input/output error"
        return 0, "", ""
    it, _ = on("darwin", tmp_path, run)
    it.set_up(it.plan(["logs", "--collect"], tmp_path / "logs.db"))
    assert left == [0] and it.standing()


def test_macos_notes(tmp_path):
    it, _ = on("darwin", tmp_path)
    assert any("Desktop" in x for x in it.plan([], "x", [tmp_path / "home" / "Documents" / "a" / "x.log"]).notes)
    assert not any("Desktop" in x for x in it.plan([], "x", ["/var/log/x.log"]).notes)
    with pytest.raises(LogError, match="without sudo"):
        on("darwin", tmp_path, administrator=True)[0].plan([], "x")


def test_systemd(tmp_path):
    it, run = on("linux", tmp_path)
    plan = it.plan(AWKWARD, tmp_path / "logs.db")
    it.set_up(plan)
    assert plan.file == tmp_path / "home" / ".config" / "systemd" / "user" / UNIT
    words = unit_words(plan.file.read_text(encoding="utf-8"))
    assert words[:3] == [sys.executable, "-m", "hearthglyph"] and words[3:7] == AWKWARD
    assert "WantedBy=default.target" in plan.text and "Restart=always" in plan.text
    assert run.words()[-3:] == ["systemctl --user daemon-reload", f"systemctl --user enable {UNIT}", f"systemctl --user restart {UNIT}"]
    assert it.take_away() and not plan.file.exists()
    assert run.words()[-3:] == [f"systemctl --user stop {UNIT}", f"systemctl --user disable {UNIT}", "systemctl --user daemon-reload"]


def test_systemd_for_the_whole_computer(tmp_path):
    plan = on("linux", tmp_path, administrator=True)[0].plan(["logs", "--collect"], "x")
    assert str(plan.file).replace("\\", "/").endswith("/etc/systemd/system/" + UNIT) and "WantedBy=multi-user.target" in plan.text
    assert plan.commands[0] == ["systemctl", "daemon-reload"] and "computer starts" in plan.when and f"--with-setting=HOME={tmp_path / 'home'}" in plan.command


def test_no_systemd(tmp_path):
    with pytest.raises(LogError, match="no systemd"):
        on("linux", tmp_path, System({"--version": 1}))[0].plan([], "x")


@pytest.mark.parametrize("administrator", [False, True])
def test_task_scheduler(tmp_path, administrator):
    it, run = on("win32", tmp_path, administrator=administrator)
    assert it.standing() is None
    plan = it.plan([*AWKWARD, "--filter=a < b & c"], tmp_path / "logs.db")
    it.set_up(plan)
    data = run.tasks["hearthglyph logs (sam)"]
    assert data.startswith(b"\xff\xfe")                                # the only Unicode that schtasks takes
    at = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
    task = ElementTree.fromstring(data.decode("utf-16").split("?>", 1)[1])
    assert [x.text for x in task.iter(at + "UserId")] == ["ATTIC\\sam"] * 2
    assert task.find(f".//{at}RunLevel").text == ("HighestAvailable" if administrator else "LeastPrivilege")
    assert any("administrator" in x for x in plan.notes)
    assert task.find(f".//{at}Arguments").text == subprocess.list2cmdline(plan.command[1:]) and "a < b & c" in task.find(f".//{at}Arguments").text
    assert [x.tag[len(at):] for x in task.find(at + "Triggers")] == ["LogonTrigger", "TimeTrigger"]
    assert task.find(f".//{at}MultipleInstancesPolicy").text == "IgnoreNew" and task.find(f".//{at}ExecutionTimeLimit").text == "PT0S"
    assert "/run" in run.asked[-1] and it.standing().arguments[:2] == ["logs", "--collect"]
    assert it.take_away() and not run.tasks and "/end" in run.asked[-2]


def test_refused(tmp_path):
    it, run = on("win32", tmp_path, System({"/create": 1}))
    with pytest.raises(LogError, match="was refused") as e:
        it.set_up(it.plan(["logs", "--collect"], tmp_path / "logs.db"))
    assert "administrator" in e.value.hint and it.standing() is None
    it, run = on("linux", tmp_path, System({"restart": 1}))
    with pytest.raises(LogError, match="couldn't start it"):
        it.set_up(it.plan(["logs", "--collect"], tmp_path / "logs.db"))
    assert it.standing() is None                                       # nothing half done is left


def test_settings_go_along(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "else where"))
    command = on("linux", tmp_path)[0].plan([], "x").command
    assert f"--with-setting=HEARTHGLYPH_DATA_DIR={tmp_path / 'data'}" in command and f"--with-setting=XDG_DATA_HOME={tmp_path / 'else where'}" in command


def test_words_for_hearthglyph(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    here = os.getcwd()
    got = settings_of({"args": ["a.log"], "syslog": "5514", "receive": "", "allow": "10.0.0.0/8", "filter": "-x", "rules": ["own", "known", "mine"], "log_format": ["f.json"], "store_file": "s.db",
                       "not_own": True, "no_detect": False, "limit": "90d", "key": "secret"})
    assert got == ["logs", "--collect", "--syslog=5514", "--allow=10.0.0.0/8", "--filter=-x", "--limit=90d", f"--store-file={os.path.join(here, 's.db')}",
                   f"--log-format={os.path.join(here, 'f.json')}", "--rules=own", "--rules=known", f"--rules={os.path.join(here, 'mine')}", "--not-own", os.path.join(here, "a.log")]
    got = settings_of({"forward": "192.168.1.10", "key": "secret"})
    assert got == ["logs", "--forward=192.168.1.10"]                   # the key is never written down where others may read it


def test_hearthglyph_starts_from_elsewhere(tmp_path):
    (tmp_path / "home").mkdir()
    it, _ = on(sys.platform, tmp_path, lambda command: (1, "", "Traceback\nModuleNotFoundError: No module named 'hearthglyph'\n"))
    with pytest.raises(LogError, match="ModuleNotFoundError") as e:
        it.check()
    assert "pip install" in e.value.hint


# ------------------------------------------------------------ unseen
def test_own_log(tmp_path, monkeypatch):
    for name in ("stdout", "stderr", "stdin"):
        monkeypatch.setattr(sys, name, None)                           # as on Windows, without a window
    monkeypatch.setenv("HOME", os.environ.get("HOME", "x"))
    go_unseen([f"HEARTHGLYPH_DATA_DIR={tmp_path / 'there'}", "PATH=nowhere"])
    log = tmp_path / "there" / "hearthglyph" / "collector.log"
    print("one · ✓")
    print("two", "three", file=sys.stderr)
    sys.stdin.close()
    lines = log.read_text(encoding="utf-8").splitlines()
    assert [x[21:] for x in lines] == ["one · ✓", "two three"] and re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d  ", lines[0])
    assert os.environ["PATH"] != "nowhere"
    if sys.platform != "win32":
        assert log.stat().st_mode & 0o077 == 0
    sys.stdout.most = 100
    for n in range(10):
        print("a longer line, number", n)
    assert log.stat().st_size < 200 and log.with_name("collector.log.1").exists()


def test_keeps_at_it(capsys):
    waits, tries = [], []

    def do(enough):
        tries.append(1)
        if len(tries) < 5:
            raise LogError("another one is at it")
        return 0
    clock = [0.0]
    old = atstart._time.monotonic

    def wait(s):
        waits.append(s)
        clock[0] += s
    atstart._time.monotonic = lambda: clock[0]
    try:
        assert keep_at_it(do, pause=5, most=10, wait=wait, updated=lambda: False) == 0
    finally:
        atstart._time.monotonic = old
    assert sum(waits) == 5 + 10 + 10 + 10 and capsys.readouterr().out.count("another one is at it") == 1


def test_ends_when_updated(capsys):
    files = [("hearthglyph/__main__.py", 1, 1)]
    updated = Updated(0.0, lambda: tuple(files))
    assert not updated()
    files[:] = []                                                      # taken out, before the new one is put in
    assert not updated() and not updated()
    files[:] = [("hearthglyph/__main__.py", 2, 2)]
    assert not updated() and updated() and updated()                   # not while it's being written

    def do(enough):
        raise LogError("no")
    assert keep_at_it(do, updated=updated, wait=lambda s: None) == 0
    assert "updated" in capsys.readouterr().out


def test_at_work(tmp_path):
    log = tmp_path / "x.log"
    log.write_text("", encoding="utf-8")
    store = tmp_path / "logs.db"
    assert not at_work(store)
    over = threading.Event()
    collector = Collector(store, [log], own=False)
    t = threading.Thread(target=lambda: collector.run(over.is_set))
    t.start()
    try:
        until = time.monotonic() + 20
        while not at_work(store) and time.monotonic() < until:
            time.sleep(0.05)
        assert at_work(store)
    finally:
        over.set()
        t.join()
    assert not at_work(store)


# ------------------------------------------------------------ the command
class Starts(System):
    """A systemd that does start what it's told to."""
    child = None

    def __init__(self, home):
        super().__init__()
        self.home = home

    def stop(self):
        if self.child is not None:
            self.child.terminate()
            self.child.wait(20)
            self.child = None

    def __call__(self, command):
        if "restart" in command:
            words = unit_words((self.home / ".config" / "systemd" / "user" / UNIT).read_text(encoding="utf-8"))
            plain = {k: v for k, v in os.environ.items() if k != "HEARTHGLYPH_DATA_DIR"}         # nobody tells it but what's written down
            self.child = subprocess.Popen(words, cwd=str(Path(__file__).resolve().parents[1]), env=plain)
        if "stop" in command:
            self.stop()
        return super().__call__(command)


def test_from_beginning_to_end(tmp_path, monkeypatch, capsys):
    run = Starts(tmp_path / "home")
    monkeypatch.setattr(atstart, "AtStart", functools.partial(AtStart, run, "linux", tmp_path / "home", False))
    log = tmp_path / "x.log"
    log.write_text("Jan  1 10:00:00 attic sshd[1]: Failed password for root from 10.0.0.9 port 4 ssh2\n", encoding="utf-8")
    asks = ["logs", "--collect", "--not-own", str(log), "--at-start"]
    try:
        assert main(["logs", "--at-start"]) == 1
        assert main(["logs", "--not-at-start"]) == 1
        monkeypatch.setattr(sys, "stdin", io.StringIO(""))
        with pytest.raises(SystemExit):
            main(asks)
        assert "nobody to ask" in capsys.readouterr().err and run.child is None
        answer = io.StringIO("n\n")
        answer.isatty = lambda: True
        monkeypatch.setattr(sys, "stdin", answer)
        assert main(asks) == 1
        said = capsys.readouterr().err
        assert "systemctl --user enable" in said and "in-background" in said and "nothing was set up" in said and run.child is None
        assert main([*asks, "--yes"]) == 0
        assert "at work" in capsys.readouterr().out
        for _ in range(100):                                           # it's at work a moment before it says so
            assert main(["logs", "--at-start"]) == 0
            said = capsys.readouterr().out
            if "Gathering into" in said:
                break
            time.sleep(0.1)
        assert "the collector is at work on" in said and "Gathering into" in said and "ctrl+c" not in said
        monkeypatch.setattr(sys, "argv", [str(Path("somewhere") / "__main__.py")])
        main(["logs", "--at-start"])
        assert "-m hearthglyph logs --collect" in capsys.readouterr().out        # as it was run
        first = run.child
        assert main([*asks, "--yes", "--no-detect"]) == 0              # another in its place
        said = capsys.readouterr()
        assert "takes the place" in said.err and "at work" in said.out and first.poll() is not None
        assert main(["logs", "--not-at-start"]) == 0
        assert main(["logs", "--at-start"]) == 1 and run.child is None
    finally:
        run.stop()


@pytest.mark.parametrize("words", [["--at-start", "--not-at-start"], ["--collect", "--not-at-start"], ["--at-start", "x.log"], ["--at-start", "--stored"]])
def test_what_goes_with_what(words, capsys):
    with pytest.raises(SystemExit):
        main(["logs", *words])
    assert "-at-start" in capsys.readouterr().err
