"""Trying checks on pretend devices, the check editor, and the check template."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_checks import on
from test_services import Server, web

from hearthglyph.bench.checkedit import STARTS, CheckEditor, start_from
from hearthglyph.bench.checks import MAX_ASKS, CheckError, check, load_checks, read_checks
from hearthglyph.bench.checktry import PretendVisit, Try, record, try_all, try_check
from hearthglyph.bench.services import Certificate, Product
from hearthglyph.errors import StorageError
from hearthglyph.term import App


def ours(name):
    return next(c for c in load_checks() if c.name == name)


def file_of(*checks):
    return json.dumps({"checks": [json.loads(json.dumps(c)) for c in checks]}, indent=2)


PAGE = STARTS["A web page"]


# ---------------------------------------------------------------------- pretend devices
def test_the_ones_to_start_from():
    for kind, start in STARTS.items():
        attempts = try_all(read_checks(file_of(start)))
        assert len(attempts) == 2 and all(a.right for _, a in attempts), kind


def test_a_pretend_visit():
    v = PretendVisit(80, {"service": "http", "product": "nginx", "version": "1.2", "days_left": 3, "tls": "TLSv1"},
                     {"/": "hé", "/gone": "HTTP/1.0 404 Gone\nX: y\n\nno", "PING\r\n": "+PONG", "greeting": "220 hi", "00ff": b"\1\2"})
    assert v.facts["product"] == "nginx" and v.facts["days_left"] == 3
    assert v.get("/") == {"status": "200", "head": "HTTP/1.1 200 OK", "page": "hé"}
    gone = v.get("/gone")
    assert gone["status"] == "404" and "X: y" in gone["head"] and gone["page"] == "no"
    assert v.send("PING", wait=True) == b"+PONG" and v.get("/nowhere") is None
    assert [q for q, _ in v.asked_for] == ["/", "/gone", "greeting", "PING", "/nowhere"] and v.asked_for[-1][1] is None
    with pytest.raises(CheckError, match=f"{MAX_ASKS} times"):
        v.greeting()
    v = PretendVisit(5000, answers={"greeting": "220 hi", "00ff": b"\1\2"})
    assert v.greeting() == b"220 hi" and v.binary(b"\0\xff") == b"\1\2"
    with v.open() as line:
        assert line.hear() == b"220 hi" and line.hear() == b"" and line.send(b"what?") == b""
    for bad in (lambda: v.send("FLUSHALL"), lambda: v.get("/?a"), lambda: PretendVisit(9100).greeting()):
        with pytest.raises(CheckError):
            bad()


def test_the_checks_that_come_with_it():
    """The same pretend devices do for the harder ones."""
    vnc = try_check(ours("vnc-open"), Try(port=5900, facts={"service": "vnc"}, answers={"greeting": "RFB 003.008\n", "RFB 003.008": "\1\1"}, sees="see and use the screen"))
    assert vnc.right and [q for q, _ in vnc.asked] == ["greeting", "RFB 003.008"]
    assert try_check(ours("redis-open"), Try(port=6379, facts={"service": "redis"}, sees="")).right
    assert try_check(ours("certificate"), Try(port=443, facts={"service": "https", "subject": "nas", "days_left": -1}, sees="nas has expired")).right


def test_how_a_try_went():
    c = read_checks(file_of(PAGE))[0]
    yes = {"/server-status": "Apache Server Status for nas"}
    for t, right, says in ((Try(facts={"service": "http"}, answers=yes, sees="visiting tv"), False, "it should say 'visiting tv'"), (Try(facts={"service": "http"}, answers=yes, sees=""), False, "it should see nothing"),
                           (Try(facts={"service": "http"}, answers=yes), None, "low: It shows"), (Try(facts={"service": "http"}, sees="x"), False, "shouldn't be so quiet"),
                           (Try(port=22, facts={"service": "ssh"}, sees="x"), False, "isn't a check for port 22 with ssh on it"), (Try(port=22, facts={"service": "ssh"}, sees=""), True, "sees nothing")):
        a = try_check(c, t)
        assert a.right is right and says in a.text, a.text

    @check("breaks", "Breaks", tries=[{"facts": {"service": "x"}, "sees": ""}])
    def breaks(visit):
        return 1 / 0
    assert try_all([breaks])[0][1].text == "it went wrong: ZeroDivisionError: division by zero" and try_all([breaks])[0][1].right is False


@pytest.mark.parametrize("tries, problem", [({}, "tries is a list"), ([1], "try 1 isn't"), ([{"colour": 1}], "'colour'"), ([{"port": 0}], "port is a number"), ([{"facts": {"x": "y"}}], "facts are text"),
                                            ([{"facts": {"days_left": "3"}}], "days_left is a number"), ([{"facts": {"service": 1}}], "facts are text"), ([{"answers": {"/": 1}}], "answers are text"), ([{"sees": 1}], "sees are text")])
def test_tries_that_are_wrong(tries, problem):
    with pytest.raises(CheckError, match=problem):
        read_checks(file_of({**PAGE, "tries": tries}))


def test_names_that_mean_something_else():
    for name in ("all", "list", "try"):
        with pytest.raises(CheckError, match="means something else"):
            read_checks(file_of({**PAGE, "name": name}))


def test_keeping_a_real_answer():
    c = read_checks(file_of(PAGE))[0]
    with web(b"Server: x", b"Apache Server Status for nas " + b"x" * 9000, needs=b"GET /server-status") as s:
        attempt, made = record(c, "127.0.0.1", on(s.port, "http", products=[Product("Apache", "2.4")]))
    assert attempt.found.text == "It shows who is visiting nas" and made.sees == attempt.found.text and made.facts["product"] == "Apache"
    assert len(made.answers["/server-status"]) == 4000 and try_check(c, made).right
    assert read_checks(file_of({**PAGE, "tries": [made.to_dict()]}))[0].tries[0] == made
    ping = read_checks(file_of({**STARTS["Lines of text"], "asks": [{"name": "ping", "send": "PING", "wait": True}]}))[0]
    with Server(lambda server, conn: (conn.sendall(b"hi\r\n"), server.hear(conn), conn.sendall(b"+PONG\r\n"))) as s:
        attempt, made = record(ping, "127.0.0.1", on(s.port, "redis"))
    assert made.answers == {"PING": "+PONG\n"} and try_check(ping, made).right
    assert "hung up" in record(ping, "127.0.0.1", on(1, "redis"), 0.2)[0].problem and "isn't a check" in record(ping, "127.0.0.1", on(1, "ssh"))[0].problem


# ---------------------------------------------------------------------- the editor
def editor(path=None, size=(120, 40), **kw):
    e = CheckEditor(path, **kw)
    app = App(e, headless=size)
    app.step()
    return e, app


def test_the_editor_tries_as_you_type():
    e, app = editor()
    shot = app.step()
    assert "✔ anyone can see it" in shot and "low: It shows who is visiting nas.local" in shot and "→ /server-status" in shot and "✔ it isn't there" in shot
    app.feed("ctrl+t")
    assert "← HTTP/1.1 404 Not Found Not found" in app.step()
    row = next(i for i, line in enumerate(e.area.lines) if '"match"' in line)
    e.area.goto(row, e.area.lines[row].index("Apache"))
    app.feed("X")
    assert "✖ anyone can see it" in app.step() and e.attempts["status-page"][0].right is False
    app.feed("ctrl+z")
    assert "✔ anyone can see it" in app.step()


def test_mistakes():
    e, app = editor()
    row = next(i for i, line in enumerate(e.area.lines) if '"severity"' in line)
    e.area.goto(row, len(e.area.lines[row]))
    app.feed("x")
    shot = app.step()
    assert "A mistake" in shot and "✖ it isn't valid JSON" in shot and "✔ anyone can see it" in shot
    e.area.goto(0)
    app.feed("ctrl+g")
    app.step()
    assert e.area.row == row and e.problem_line == row
    app.feed("ctrl+n")
    app.step()
    app.feed("enter")
    assert "put the mistake right first" in app.step()
    e.area.text = file_of({**PAGE, "asks": [{"name": "page", "send": "FLUSHALL"}]})
    e._read()
    assert "isn't one of the harmless lines" in e.problem and '"name": "status-page"' in e.area.lines[e.problem_line]
    e.area.text = file_of(PAGE, PAGE)
    e._read()
    assert "two checks called" in e.problem


def test_adding_and_saving(tmp_path):
    e, app = editor(tmp_path / "mine.json")
    app.feed("ctrl+n")
    app.step()
    app.feed("enter")
    app.step()
    assert [c.name for c in e.checks] == ["status-page", "status-page-2"] and e.check.name == "status-page-2" and "status-page-2" in app.step()
    app.feed("ctrl+home")
    app.step()
    assert e.check.name == "status-page" and e.changed
    app.feed("ctrl+s")
    assert "saved mine.json" in app.step() and not e.changed
    assert [c.name for c in load_checks(tmp_path / "mine.json") if c.source] == ["status-page", "status-page-2"]
    again, _ = editor(tmp_path / "mine.json")
    assert len(again.checks) == 2 and not again.changed
    app.feed("ctrl+home", "x", "ctrl+s")
    assert "with a mistake in it" in app.step()
    app.feed("x", "escape")
    assert "Leave without saving?" in app.step()


def test_saving_under_a_name(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    e, app = editor()
    app.feed("ctrl+s")
    app.step()
    app.feed("end", "ctrl+u", *"a.txt", "enter")
    assert "ends in .json" in app.step()
    app.feed("end", "ctrl+u", *"a.json", "enter")
    app.step()
    assert (tmp_path / "a.json").exists() and e.path == Path("a.json")


def test_files_it_cant_edit(tmp_path):
    with pytest.raises(CheckError, match="for .json files"):
        CheckEditor(tmp_path / "a.py")
    (tmp_path / "a.json").write_bytes(b"\xff\xff")
    with pytest.raises(StorageError):
        CheckEditor(tmp_path / "a.json")
    (tmp_path / "b.json").write_text('{"checks": []}', encoding="utf-8")
    e, app = editor(tmp_path / "b.json")
    assert "ctrl+n adds one" in app.step() and e.check is None
    app.feed("ctrl+t", "f6")
    app.step()


def test_a_real_port(monkeypatch):
    from hearthglyph.bench import services
    monkeypatch.setattr(services, "identify", lambda address, port: on(port, "http").found)
    e, app = editor()
    with web(b"Server: x", b"Apache Server Status for tv", needs=b"GET /server-status") as s:
        app.feed("f6")
        assert "Only on what's yours" in app.step()
        app.feed(*"nonsense", "enter")
        assert "an address and a port" in app.step()
        app.feed("end", "ctrl+u", *f"127.0.0.1:{s.port}", "enter")
        assert app.wait_until(lambda: "Keep it as a try?" in app.step(), 10)
    app.feed("enter")
    app.step()
    made = e.checks[0].tries[-1]
    assert made.sees == "It shows who is visiting tv" and made.port == s.port and e.trying == 2 and "✔ a real one" in app.step()
    monkeypatch.setattr("hearthglyph.bench.checkedit.parse_targets", lambda texts: ["8.8.8.8"])
    asked = []
    monkeypatch.setattr(services, "identify", lambda *a: asked.append(a))
    app.feed("f6")
    app.step()
    app.feed("end", "ctrl+u", *"far.example:80", "enter")
    assert app.wait_until(lambda: "Is it yours?" in app.step(), 10) and not asked
    app.feed("escape")
    app.step()
    assert not asked


def test_starting_from_a_port_in_a_scan():
    from hearthglyph.bench.portscan import DevicePorts
    from hearthglyph.bench.scan import Host
    from hearthglyph.bench.scan_ui import DeviceScene
    ssh, page = on(22, "ssh", said="SSH-2.0-Old (x)"), on(443, "https", certificate=Certificate("nas", days_left=4))
    for r in (ssh, page, on(4000), on(5000, "ssh")):
        c = read_checks(json.dumps({"checks": [start_from(r)]}))[0]
        assert c.fits(r) and c.tries[0].port == r.port
    assert try_all(read_checks(json.dumps({"checks": [start_from(ssh)]})))[0][1].found is not None
    d = DevicePorts("192.168.1.5")
    d.add(ssh)
    app = App(DeviceScene(Host("192.168.1.5"), known=lambda: d), headless=(120, 40))
    app.step()
    app.feed("k")
    shot = app.step()
    assert isinstance(app.scene, CheckEditor) and "my-ssh-check" in shot and app.scene.real == "192.168.1.5:22"
    app.feed("escape")
    app.step()
    assert isinstance(app.scene, DeviceScene)


@pytest.mark.parametrize("size", [(20, 5), (40, 12), (80, 24), (200, 60)])
def test_the_editor_fits(size):
    e, app = editor(size=size)
    app.feed("ctrl+end", "x", "ctrl+t")
    app.step()


# ---------------------------------------------------------------------- from the command line, and a project
def test_trying_from_the_command_line(capsys, tmp_path):
    from hearthglyph.__main__ import main
    path = tmp_path / "mine.json"
    path.write_text(file_of(PAGE), encoding="utf-8")
    assert main(["scan", "--checks", str(path), "--check", "try"]) == 0
    assert "✔ status-page: anyone can see it: low: It shows" in capsys.readouterr().out
    path.write_text(file_of({**PAGE, "tries": [{**PAGE["tries"][0], "sees": "the moon"}]}), encoding="utf-8")
    assert main(["scan", "--checks", str(path), "--check", "try", "--format", "json"]) == 1
    assert json.loads(capsys.readouterr().out)[0]["right"] is False
    assert main(["scan", "--check", "try"]) == 0 and "no check has any tries" in capsys.readouterr().out


def test_a_project_of_your_own(tmp_path, capsys):
    from hearthglyph.__main__ import main
    folder = tmp_path / "my-checks"
    assert main(["new", str(folder), "--template", "check"]) == 0 and "checkedit checks.json" in capsys.readouterr().out
    assert main(["scan", "--checks", str(folder / "checks.json"), "--checks", str(folder / "harder.py"), "--check", "try"]) == 0
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and "7 passed" in r.stdout, r.stdout + r.stderr
    e, app = editor(folder / "checks.json")
    assert all(a.right for a in e.attempts["status-page"])
