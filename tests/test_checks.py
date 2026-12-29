"""Safe checks: what they may ask, the ones that come with it, files of your own, running them, and the screens."""
import json
import threading
import time

import pytest
from test_portscan import PretendDialler
from test_services import Server, greets, web

from hearthglyph.bench import checks as checking
from hearthglyph.bench.checks import MAX_ASKS, Checker, CheckError, Finding, Visit, check, choose, harmless, load_checks
from hearthglyph.bench.ports import PortResult
from hearthglyph.bench.portscan import DevicePorts
from hearthglyph.bench.scan import Host
from hearthglyph.bench.scan_ui import DeviceScene
from hearthglyph.bench.services import Certificate, Product, Service
from hearthglyph.errors import StorageError
from hearthglyph.term import App


def on(port, service="", state="open", proto="tcp", **more):
    return PortResult(port, state, proto=proto, found=Service(service, **more))


def device(*results, address="127.0.0.1"):
    d = DevicePorts(address)
    for r in results:
        d.add(r)
    return d


def one(name, where=None, **more):
    """A check of our own, from its JSON."""
    path = where / f"{name}.json"
    path.write_text(json.dumps({"checks": [{"name": name, "title": "A title", **more}]}), encoding="utf-8")
    return next(c for c in load_checks(path) if c.name == name)


def ours(name):
    return next(c for c in load_checks() if c.name == name)


# ---------------------------------------------------------------------- what may be asked
@pytest.mark.parametrize("send", ["PING", "PING\r\n", "INFO server", "stats\r\n", "EHLO hearthglyph\r\nQUIT\r\n", "a1 CAPABILITY", "CAPA"])
def test_harmless_lines(send):
    assert harmless(send=send) == ""


@pytest.mark.parametrize("send", ["", "FLUSHALL", "PING\r\nFLUSHALL", "stats reset", "stats detail on", "PING; rm", "CONFIG SET dir /", "USER root", "PASS x", "a LOGIN x y",
                                  "AUTH x", "PING\rFLUSHALL", "PING\0", "INFO a b", "PING\n\nPING", "PING\n" * 5, "EHLO " + "x" * 2000, " PING", "PİNG"])
def test_lines_that_arent(send):
    assert harmless(send=send)


def test_web_paths():
    for path in ("/", "/server-status", "/api/v1/info", "/.git/config", "/offices", "/onions.html", "/settings"):
        assert harmless(get=path) == "", path
    for path in ("server", "/a?b=1", "/../etc/passwd", "/%2e%2e/", "//x", "/a b", "/reboot", "/cgi-bin/restart.cgi", "/api/power/off", "/a\r\nX: y", "/" + "a" * 300, "/x#y"):
        assert harmless(get=path), path


# ---------------------------------------------------------------------- the ones that come with it
def test_the_ones_that_come_with_it():
    names = [c.name for c in load_checks()]
    assert names[:4] == ["redis-open", "memcached-open", "telnet", "certificate"] and len(names) == 23
    assert all(c.why and c.fix and c.title for c in load_checks())


def test_redis():
    def redis(answer):
        def talk(server, conn):
            assert server.hear(conn) == b"PING\r\n"
            conn.sendall(answer)
        return Server(talk)
    with redis(b"+PONG\r\n") as s:
        r = on(s.port, "redis")
        found = Checker([device(r)], load_checks()).run()
        assert [(p.port, f.name, f.severity) for p, f in found] == [(s.port, "redis-open", "high")] and r.checks[0].fix and len(s.seen) == 1
        assert json.loads(json.dumps(r.to_dict()))["checks"][0]["name"] == "redis-open"
    with redis(b"-NOAUTH Authentication required.\r\n") as s:
        assert Checker([device(on(s.port, "redis"))], load_checks()).run() == []


def test_facts_need_no_asking():
    old, soon, fine = (on(443, "https", certificate=Certificate("nas", days_left=n)) for n in (-3, 5, 90))
    c = ours("certificate")
    asked = []
    see = lambda r: c.visit(Visit("127.0.0.1", r, turn=lambda: asked.append(1)))      # noqa: E731
    assert see(old).text == "Its certificate for nas has expired" and see(old).severity == "medium"
    assert see(soon).text == "Its certificate for nas expires in 5 days" and see(soon).severity == "low"
    assert see(fine) is None and see(on(80, "http")) is None and not asked
    assert ours("telnet").visit(Visit("127.0.0.1", on(23, "telnet"))).name == "telnet"


def test_which_ports_a_check_is_for(tmp_path):
    say = [{"from": "service", "match": ".", "say": "x"}]
    by_name, by_port, any_of = one("a", tmp_path, service=["http"], ports=[8080], finds=say), one("b", tmp_path, ports=[8080], finds=say), one("c", tmp_path, finds=say)
    assert by_name.fits(on(80, "http")) and by_name.fits(on(8080)) and not by_name.fits(on(8080, "ssh")) and not by_name.fits(on(81))
    assert by_port.fits(on(8080, "ssh")) and not by_port.fits(on(80, "http"))
    assert any_of.fits(on(1, "x")) and not any_of.fits(on(1)) and not any_of.fits(on(9100, "x")) and not any_of.fits(on(1, "x", proto="udp"))
    assert not any_of.fits(on(1, "x", state="closed"))


# ---------------------------------------------------------------------- files of your own
def test_a_web_check(tmp_path):
    c = one("listing", tmp_path, service=["http"], severity="low", asks=[{"name": "top", "get": "/files"}], finds=[
        {"from": "top.status", "missing": "^200", "say": "Not there"},
        {"from": "top", "match": "Index of (\\S+)", "say": "It lists $1 on $product \u001b[31m", "severity": "note"}])
    with web(b"Server: x", b"<title>Index of /files</title>", needs=b"GET /files HTTP/1.1") as s:
        found = c.visit(Visit("127.0.0.1", on(s.port, "http", products=[Product("Apache")])))
        assert found.severity == "note" and found.text.startswith("It lists /files</title> on Apache") and "\x1b" not in found.text


def test_waiting_for_a_greeting(tmp_path):
    def talk(server, conn):
        conn.sendall(b"220 hello\r\n")
        server.hear(conn)
        conn.sendall(b"250-hello\r\n250 SIZE\r\n")
    c = one("no-tls", tmp_path, service=["smtp"], asks=[{"name": "hello", "send": "EHLO hearthglyph", "wait": True}],
            finds=[{"from": "hello", "missing": "STARTTLS", "say": "It can't encrypt"}])
    with Server(talk) as s:
        assert c.visit(Visit("127.0.0.1", on(s.port, "smtp"))).text == "It can't encrypt" and s.seen == [b"EHLO hearthglyph\r\n"]
    with Server(lambda server, conn: None) as s:                                  # it said nothing: nothing was seen
        assert c.visit(Visit("127.0.0.1", on(s.port, "smtp"), timeout=0.3)) is None


FIND = {"from": "said", "match": "x", "say": "x"}


@pytest.mark.parametrize("part, problem", [
    ({"name": "Bad Name"}, "isn't a name"), ({"title": ""}, "needs a title"), ({"severity": "awful"}, "severity 'awful'"), ({"service": [1]}, "service is a list"),
    ({"ports": ["80"]}, "ports is a list"), ({"ports": [9100]}, "nothing is sent to port 9100"), ({"why": 1}, "why is text"), ({"run": "x"}, "'run' isn't one of"),
    ({"asks": [{"name": "a", "send": "FLUSHALL"}]}, "'FLUSHALL' isn't one of the harmless lines"), ({"asks": [{"name": "a", "get": "/reboot"}]}, "'reboot' could do something"),
    ({"asks": [{"name": "a", "hex": "00"}]}, "ask 1 has a name"), ({"asks": [{"name": "said", "send": "PING"}]}, "a name of its own"), ({"asks": [{"name": "a", "send": ""}]}, "harmless"),
    ({"asks": [{"name": "a", "get": ""}]}, "ask 1"), ({"asks": [{"name": f"a{n}", "send": "PING"} for n in range(5)]}, "up to 4"), ({"finds": []}, "finds is a list"),
    ({"finds": [{**FIND, "from": "nowhere"}]}, "isn't an ask or a fact"), ({"finds": [{**FIND, "match": "("}]}, "isn't a regular expression"),
    ({"finds": [{**FIND, "say": "$1"}]}, r"says \$1"), ({"finds": [{**FIND, "say": "$nothing"}]}, r"says \$nothing"), ({"finds": [{**FIND, "below": 3}]}, "has match, or missing"),
    ({"finds": [{"from": "days_left", "below": "3", "say": "x"}]}, "is a number"), ({"finds": [{**FIND, "say": ""}]}, "something to say"), ({"finds": [{**FIND, "colour": 1}]}, "'colour'")])
def test_checks_that_are_wrong(tmp_path, part, problem):
    path = tmp_path / "mine.json"
    path.write_text(json.dumps({"checks": [{"name": "mine", "title": "Mine", "finds": [FIND], **part}]}), encoding="utf-8")
    with pytest.raises(CheckError, match=problem) as e:
        load_checks(path)
    assert "mine.json, check " in str(e.value)


def test_files_that_are_wrong(tmp_path):
    with pytest.raises(StorageError):
        load_checks(tmp_path / "gone.json")
    with pytest.raises(StorageError):
        load_checks(tmp_path / "gone.py")
    for name, text, problem in (("a.json", "{", "valid JSON"), ("b.json", "[]", "should look like"), ("c.json", '{"checks": [1]}', "isn't a check"), ("d.py", "x = ", "doesn't run: SyntaxError"),
                                ("e.py", "1 / 0", "doesn't run: ZeroDivisionError"), ("f.py", "x = 1", "has no checks"),
                                ("g.py", "from hearthglyph.bench.checks import check\n@check('A', 'x')\ndef f(v): pass", "isn't a name")):
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        with pytest.raises(CheckError, match=problem):
            load_checks(path)
    twice = {"name": "a", "title": "A", "finds": [FIND]}
    (tmp_path / "h.json").write_text(json.dumps({"checks": [twice, twice]}), encoding="utf-8")
    with pytest.raises(CheckError, match="two checks called a"):
        load_checks(tmp_path / "h.json")


PYTHON = '''
from hearthglyph.bench.checks import check

@check("telnet", "My telnet", service="telnet")
def mine(visit):
    return "high", "seen by mine"

@check("banner", "Greets", severity="note", ports=[7777])
def banner(visit):
    said = visit.greeting()
    return said.decode() if said else None
'''


def test_checks_in_python(tmp_path):
    path = tmp_path / "harder.py"
    path.write_text(PYTHON, encoding="utf-8")
    all_of = load_checks(path)
    assert [c.name for c in all_of] == [c.name for c in load_checks()] + ["banner"]         # telnet took the other's place
    assert [c.name for c in choose(all_of, "banner, telnet")] == ["banner", "telnet"] and choose(all_of, "all")[-1] is all_of[-1]
    with pytest.raises(CheckError, match="no check called 'nope'"):
        choose(all_of, "nope")
    assert all_of[2].visit(Visit("127.0.0.1", on(23, "telnet"))) == Finding("telnet", "My telnet", "high", "seen by mine")
    with greets(b"hello there") as s:
        assert all_of[-1].visit(Visit("127.0.0.1", on(s.port))).text == "hello there"


def test_a_visit_has_limits():
    with Server(lambda server, conn: conn.sendall(server.hear(conn))) as s:
        v = Visit("127.0.0.1", on(s.port, "x"), timeout=1)
        assert v.binary(b"\0\1") == b"\0\1" and v.send("PING") == b"PING\r\n" and v.get("/x") is None
        for bad in (lambda: v.send("FLUSHALL"), lambda: v.get("/?x"), lambda: v.binary(bytes(2000))):
            with pytest.raises(CheckError):
                bad()
        assert v.asked == 3
        v.binary(b"x")
        with pytest.raises(CheckError, match=f"{MAX_ASKS} times"):
            v.binary(b"x")
    with pytest.raises(CheckError, match="nothing is sent to port 9100"):
        Visit("127.0.0.1", on(9100)).binary(b"x")


# ---------------------------------------------------------------------- running them
def test_one_that_goes_wrong_doesnt_stop_the_rest():
    @check("broken", "Broken")
    def broken(visit):
        raise RuntimeError("oh")

    @check("odd", "Odd")
    def odd(visit):
        return 5

    @check("gone", "Gone")
    def gone(visit):
        raise ConnectionResetError

    @check("fine", "Fine", severity="low")
    def fine(visit):
        return "yes"

    @check("worse", "Worse", severity="high")
    def worse(visit):
        return "yes"
    c = Checker([device(on(80, "http"), on(22, "ssh"), address=a) for a in ("10.0.0.1", "10.0.0.2")], [broken, odd, gone, fine, worse], 1000)
    assert c.total == 20 and [f.name for _, f in c.run()] == ["worse", "fine"] * 4 and c.finished and c.progress == 1
    assert len(c.problems) == 8 and "broken on 10.0.0.1 port 22: RuntimeError: oh" in c.problems
    nothing = Checker([device()], [fine])
    assert nothing.run() == [] and nothing.finished


def test_the_pace_and_stopping():
    times, lock = [], threading.Lock()

    @check("asks", "Asks")
    def asks(visit):
        for _ in range(3):
            visit._talk.turn()
            with lock:
                times.append(time.monotonic())
    start = time.monotonic()
    Checker([device(on(80, "http"), address=f"10.0.0.{n}") for n in range(10)], [asks], pace=50).run()
    assert len(times) == 30 and time.monotonic() - start > 0.5
    c = Checker([device(on(80, "http"))], [check("stops", "Stops")(lambda visit: (c.stop(), visit._talk.turn(), visit._talk.turn(), "seen")[-1])], pace=5)
    assert c.run() == [] and not c.finished and c.doing == "stopped"


# ---------------------------------------------------------------------- on screen, and from the command line
def test_on_a_device():
    @check("seen", "Something seen", severity="high", service="http", why="It matters.", fix="Turn it off.")
    def seen(visit):
        return "Here it is"
    d = device(on(80, "http"), on(22, "ssh"), address="192.168.1.5")
    scene = DeviceScene(Host("192.168.1.5"), known=lambda: d, checks=[seen])
    app = App(scene, headless=(100, 30))
    app.step()
    app.feed("c")
    assert app.wait_until(lambda: scene.checking is not None and scene.checking.finished and not scene.busy, 10)
    shot = app.step()
    assert "1 thing to look at" in shot and "‼ port 80: Something seen" in shot
    app.feed("end")
    shot = app.step()
    assert "‼ Something seen: Here it is. It matters." in shot and "To fix it: Turn it off." in shot
    d.open.clear()
    app.feed("c")
    assert "no checks fit" in app.step()


def test_on_every_device(monkeypatch):
    from test_scan import screen
    from test_services import pretend

    @check("seen", "Something seen", severity="high", service="ssh")
    def seen(visit):
        return "Here it is"
    sc, app, _ = screen(["192.168.1.1-9"], ports="23,80", identify=pretend)
    sc.checks, sc._then_checks = [seen], True
    assert app.wait_until(lambda: sc.checking is not None and sc.checking.finished and not sc.busy, 10)
    app.step()
    shot = app.step()
    assert "2 things to look at" in shot and "‼ port 23" in shot


def test_the_command_line(capsys, monkeypatch, tmp_path):
    from test_scan import PretendWire
    from test_services import pretend

    from hearthglyph.__main__ import main
    from hearthglyph.bench import portscan, scan, services
    main(["scan", "--check", "list"])
    assert "redis-open         high    Redis without a password" in capsys.readouterr().out
    main(["scan", "--check", "list", "--format", "json"])
    assert json.loads(capsys.readouterr().out)[0]["from"] == ""
    monkeypatch.setattr(scan, "Wire", lambda *a, **kw: PretendWire())
    monkeypatch.setattr(portscan, "Dialler", lambda timeout: PretendDialler())
    monkeypatch.setattr(services, "identify", pretend)
    args = ["scan", "192.168.1.1", "--pace", "1000", "--ports", "23,80", "--check"]
    main([*args, "certificate", "--format", "text"])
    out = capsys.readouterr().out
    assert "‼ medium: Certificate out of date. Its certificate for tv has expired" in out and "To fix it: Renew" in out and "· checks: 1 medium" in out
    mine = tmp_path / "mine.py"
    mine.write_text("from hearthglyph.bench.checks import check\n@check('oops', 'Oops')\ndef f(v): return 1 / 0\n", encoding="utf-8")
    main([*args, "oops", "--checks", str(mine), "--format", "csv"])
    got = capsys.readouterr()
    assert got.err.count("a check went wrong: oops on 192.168.1.1") == 2 and got.out.splitlines()[0].endswith(",checks")

    def nobody(self):
        raise ConnectionRefusedError
    monkeypatch.setattr(services._Talk, "open", nobody)                            # so that nothing real is asked
    main([*args, "all", "--format", "text"])
    assert "left out, since they sign in as a guest: ftp-anonymous, mqtt-open, files-guest. To do them too: --check all,ftp-anonymous" in capsys.readouterr().out
    main([*args, "telnet", "--format", "text"])
    assert "· checks: nothing seen, which isn't proof that it's safe" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main([*args, "nope"])
    assert "no check called 'nope'" in capsys.readouterr().err


def test_the_docs_example():
    assert "@check(" in checking.check.__doc__ and "return None" not in checking.check.__doc__
