"""Being told of new alerts: what's said and where, what isn't, and when."""
import base64
import datetime as dt
import http.server
import json
import sys
import threading
import time
import urllib.error

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import notify
from hearthglyph.bench.logs import Event
from hearthglyph.bench.logstore import LogStore
from hearthglyph.bench.notify import Notifier, NotifyError, NotifySettings, load_notify, notify_message, save_notify, try_notify
from hearthglyph.bench.notify_ui import NotifyScene
from hearthglyph.term import App
from test_alerts import NOW, WORKED, at, watch
from test_collect import Running

NTFY = "https://ntfy.sh/ovens-k3y"


class Places:
    """Everywhere a message can go, without going anywhere."""

    def __init__(self):
        self.now = time.time() + 60
        self.sent, self.shown, self.fails = [], [], None

    def post(self, request):
        if self.fails is not None:
            raise self.fails
        self.sent.append((request.full_url, dict(request.header_items()), request.data.decode("utf-8")))
        return 200

    def run(self, command, settings):
        self.shown.append((list(command), dict(settings)))
        return 0, ""

    def notifier(self, **kw):
        return Notifier(post=self.post, run=self.run, clock=lambda: self.now, **{"system": "darwin", **kw})


@pytest.fixture
def places():
    return Places()


@pytest.fixture
def store(tmp_path):
    with LogStore(tmp_path / "logs.db") as s:
        watch(s)
        yield s


def found(store, *events):
    store.add(events)
    return watch(store)


def test_it_is_off_until_it_is_set_up(store, places):
    assert not load_notify().on
    found(store, at(0, WORKED))
    assert places.notifier().step(store) == [] and not places.sent and not places.shown


def test_only_names_go_away(store, places):
    save_notify(NotifySettings(to=NTFY, here="notification"))
    found(store, at(0, WORKED), at(5, WORKED, user="bo"), Event(NOW, what="log-cleared", host="box", message="the log was cleared by eve"))
    n = places.notifier()
    n.step(store)
    (url, headers, body), = places.sent
    assert url == NTFY and headers["Title"] == "hearthglyph: 3 alerts" and body.split("\n") == ["2 × Signed in from the internet", "A log was cleared"]
    (command, _), = places.shown                                       # this computer's own can say more
    assert command[-2] == "hearthglyph: 3 alerts" and "Signed in from the internet: bo, 203.0.113.9, box" in command[-1]
    for _ in range(3):
        places.now += 100
        assert n.step(store) == places.notifier().step(store) == []    # nothing twice, after a restart either
    assert len(places.sent) == len(places.shown) == 1
    save_notify(NotifySettings(to=NTFY, more=True))
    found(store, at(9, WORKED, user="cy"))
    places.now += 100
    n.step(store)
    assert "Signed in from the internet: cy, 203.0.113.9, box. sign-in cy 9" in places.sent[-1][2]


def test_what_is_not_told(store, places):
    found(store, at(0, WORKED))                                        # from before it was turned on
    time.sleep(0.01)
    save_notify(NotifySettings(to=NTFY, at_least="high"))
    seen, normal = found(store, at(1, WORKED, user="bo")), found(store, at(2, WORKED, user="cy"))
    store.set_done(seen)
    store.add_normal(normal[0], "user = cy")
    found(store, at(3), Event(NOW, what="account-locked", host="box"))  # not serious enough
    n = places.notifier()
    n.step(store)
    assert not places.sent
    found(store, at(4, WORKED, user="di"))
    n.step(store)
    assert places.sent[0][2] == "Signed in from the internet"


def test_it_waits_a_moment_for_more(store, places):
    save_notify(NotifySettings(to=NTFY))
    found(store, at(0, WORKED))
    places.now = time.time() + 1
    n = places.notifier()
    n.step(store)
    assert not places.sent
    places.now += 10
    n.step(store)
    assert len(places.sent) == 1


def test_quiet_hours(store, places):
    begin = dt.datetime.fromtimestamp(places.now).replace(hour=23, minute=30, second=0, microsecond=0)
    save_notify(NotifySettings(to=NTFY, quiet="22:00-07:00"))
    n = places.notifier()
    for hours, user in ((0, "ana"), (3, "bo")):
        places.now = (begin + dt.timedelta(hours=hours)).timestamp()
        found(store, at(hours, WORKED, user=user))
        n.step(store)
    assert not places.sent
    places.now = (begin + dt.timedelta(hours=7, minutes=31)).timestamp()
    n.step(store)
    assert places.sent[0][2] == "2 × Signed in from the internet"
    s = NotifySettings(quiet="12:00-13:00")
    assert [s.is_quiet(dt.datetime(2027, 1, 1, h, m)) for h, m in ((11, 59), (12, 0), (12, 59), (13, 0))] == [False, True, True, False]
    s = NotifySettings(quiet="22:00-24:00")
    assert [s.is_quiet(dt.datetime(2027, 1, 1, h)) for h in (0, 21, 22, 23)] == [False, False, True, True]


def test_no_more_than_so_many(store, places):
    save_notify(NotifySettings(to=NTFY, most=2))
    n = places.notifier()
    for x in range(5):
        found(store, at(x, WORKED, user=f"u{x}"))
        n.step(store)
        places.now += 60
    assert len(places.sent) == 2
    places.notifier().step(store)                                      # a restart doesn't give it more
    assert len(places.sent) == 2
    places.now += 3600
    n.step(store)
    assert len(places.sent) == 3 and places.sent[-1][2] == "3 × Signed in from the internet"


def test_what_did_not_go_is_tried_again(store, places):
    save_notify(NotifySettings(to=NTFY, here="notification"))
    found(store, at(0, WORKED))
    n = places.notifier()
    places.fails = urllib.error.HTTPError(NTFY, 403, "no", {}, None)
    wrong, = n.step(store)
    assert "ntfy.sh/… didn't take it: it answered 403" in wrong and "k3y" not in wrong and len(places.shown) == 1
    places.now += 30
    assert n.step(store) == []                                         # not at once
    places.now += 60
    places.fails = OSError(f"can't reach {NTFY}")
    assert "k3y" not in n.step(store)[0]
    places.fails = None
    save_notify(NotifySettings(to=NTFY + "2", here="notification"))    # somewhere else needn't wait
    n.step(store)
    assert len(places.sent) == len(places.shown) == 1


def test_what_is_said(store):
    found(store, *(Event(NOW + dt.timedelta(seconds=n), what=what, host="box", user=f"u{n}", address="203.0.113.9") for n, what in enumerate(
        ["account-locked", "log-cleared", "sign-in", "malware-found", "service-added", "task-added", "account-added", "log-cleared"])))
    m = notify_message(store.alerts())
    assert m.count == len(store.alerts()) and len(m.lines) == 7 and m.lines[-1] == f"and {m.count - sum(n for _, n in m.rules[:6]):,} more" and sum(n for _, n in m.rules) == m.count
    assert notify_message(store.alerts()[:1]).title == "hearthglyph: an alert"


# --------------------------------------------------------------- each kind of address
def sent(places, **kw):
    alert = type("A", (), dict(rule="Oven <!channel> & *co* @everyone", level="high", last=NOW, user="", address="", host="", text="", message=""))
    m = notify_message([alert, alert])
    notify._send_away(NotifySettings(**kw), m, places.post)
    return places.sent[-1]


def test_each_service(places):
    url, _, body = sent(places, to="https://hooks.slack.com/services/a/b")
    assert json.loads(body) == {"text": "*hearthglyph: 2 alerts*\n2 × Oven &lt;!channel&gt; &amp; *co* @everyone"}
    url, _, body = sent(places, to="https://discord.com/api/webhooks/1/x")
    assert json.loads(body)["allowed_mentions"] == {"parse": []} and r"\*co\*" in json.loads(body)["content"]
    url, headers, body = sent(places, to="https://ana:p%40ss@box.example:8443/hook?x=1")
    assert json.loads(body) == {"title": "hearthglyph: 2 alerts", "text": "2 × Oven <!channel> & *co* @everyone", "alerts": 2, "rules": [{"rule": "Oven <!channel> & *co* @everyone", "count": 2}]}
    assert url == "https://box.example:8443/hook?x=1" and headers["Authorization"] == "Basic " + base64.b64encode(b"ana:p@ss").decode()
    _, headers, body = sent(places, to="https://push.example/ovens", kind="ntfy")
    assert headers["Title"] == "hearthglyph: 2 alerts" and body.startswith("2 × Oven")
    assert NotifySettings(to="https://ana:secret@box.example/hook/k3y").place == "box.example/…"


def test_for_real_and_never_somewhere_else(places):
    got = []

    class Door(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(302 if self.path == "/away" else 200)
            self.send_header("Location", "/hook")
            self.end_headers()
        do_GET = do_POST

        def log_message(self, *_):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Door)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        to = f"http://127.0.0.1:{server.server_port}"
        assert try_notify(NotifySettings(to=to + "/hook")) == [(f"127.0.0.1:{server.server_port}/…", "")] and json.loads(got[0][1])["title"] == "hearthglyph: a test"
        (_, wrong), = try_notify(NotifySettings(to=to + "/away"))
        assert "sends on to another address" in wrong and [path for path, _ in got] == ["/hook", "/away"]
    finally:
        server.shutdown()
        server.server_close()
    assert "couldn't send it" in try_notify(NotifySettings(to=to + "/hook"))[0][1]


# --------------------------------------------------------------- this computer
def test_on_each_system(places):
    evil = "x\" & (do shell script \"id\") '; $(id) <b>"
    m = notify.Message("hearthglyph: an alert", (evil,))
    for how in ("notification", "window"):
        notify._say_here(how, m, places.run, "darwin")
        command, _ = places.shown[-1]
        assert command[0] == "/usr/bin/osascript" and command[-2:] == [m.title, evil] and evil not in " ".join(command[:-2])
        notify._say_here(how, m, places.run, "win32")
        command, settings = places.shown[-1]
        script = base64.b64decode(command[-1]).decode("utf-16-le")
        assert settings["HEARTHGLYPH_TEXT"] == evil and "id" not in command[:-1] and evil not in script and "$env:HEARTHGLYPH_TEXT" in script
    notify._say_here("notification", m, places.run, "linux")
    assert places.shown[-1][0][:3] == ["notify-send", "--app-name=hearthglyph", "--"] and "&lt;b&gt;" in places.shown[-1][0][-1]
    with pytest.raises(NotifyError, match="only the notification"):
        notify._say_here("window", m, places.run, "linux")
    with pytest.raises(NotifyError, match="couldn't show it: no such thing"):
        notify._say_here("notification", m, lambda *_: (1, "no such\nthing"), "darwin")
    assert notify._start([sys.executable, "-c", "import os; raise SystemExit(os.environ['HEARTHGLYPH_TEXT'] != 'x')"], {"HEARTHGLYPH_TEXT": "x"})[0] == 0
    assert notify._start(["no-such-program-here"], {})[0] is None


# --------------------------------------------------------------- the settings
@pytest.mark.parametrize("wrong, why", [({"here": "shout"}, "can't say it"), ({"to": "ntfy.sh/x"}, "isn't a web address"), ({"to": "http://ntfy.sh/x"}, "anybody on the way"), ({"to": "https://a b"}, "isn't a web"),
                                        ({"to": "https://x:99999/"}, "isn't a web"), ({"to": "file:///etc/passwd"}, "isn't a web"), ({"quiet": "late"}, "quiet hours"), ({"quiet": "25:00-07:00"}, "quiet hours"),
                                        ({"quiet": "07:00-07:00"}, "quiet hours"), ({"most": 0}, "1 to 60"), ({"kind": "fax"}, "no kind"), ({"at_least": "dire"}, "no level")])
def test_settings_that_cannot_be(wrong, why):
    with pytest.raises(NotifyError, match=why):
        save_notify(NotifySettings(**wrong))
    assert load_notify() == NotifySettings()


def test_keeping_them(monkeypatch):
    save_notify(NotifySettings(to="http://192.168.1.4/hook", here="window", quiet="22:00-07:00", most=3, more=True))
    s = load_notify()
    assert (s.to, s.here, s.quiet, s.most, s.more) == ("http://192.168.1.4/hook", "window", "22:00-07:00", 3, True) and s.here_since == s.to_since > 0
    path = notify._path()
    assert path.stat().st_mode & 0o077 == 0 or path.drive
    first, s.here = s.to_since, ""
    save_notify(s)
    time.sleep(0.01)
    s.here = "notification"                                            # turned on again: what came in between isn't told
    save_notify(s)
    assert load_notify().to_since == first < load_notify().here_since
    path.write_text("{", encoding="utf-8")
    with pytest.raises(NotifyError, match="damaged"):
        load_notify()


def test_the_collector_tells(tmp_path, places):
    places.now = time.time() + 30
    save_notify(NotifySettings(to=NTFY))
    log = tmp_path / "auth.log"
    log.write_text("", encoding="utf-8")
    with Running(tmp_path, files=[log], rules=(), notifier=places.notifier()) as r:
        r.until(lambda: r.collector.watching)
        now = dt.datetime.now(dt.timezone.utc)
        log.write_text(f"{now.isoformat()} box sshd[8]: Accepted password for ana from 203.0.113.9 port 40022 ssh2\n", encoding="utf-8")
        r.until(lambda: places.sent)
    assert places.sent[0][2] == "Signed in from the internet"


# --------------------------------------------------------------- the command and the screen
def test_the_collector_says_that_it_will(tmp_path, monkeypatch, capsys):
    from hearthglyph.bench.collect import Collector
    save_notify(NotifySettings(to=NTFY, here="window"))
    log = tmp_path / "auth.log"
    log.write_text("", encoding="utf-8")
    monkeypatch.setattr(Collector, "run", lambda self, stop: stop())
    assert main(["logs", "--collect", "--not-own", str(log)]) == 0
    assert "telling you of new alerts on this computer and at ntfy.sh/…" in capsys.readouterr().err


def test_from_the_command_line(capsys, monkeypatch, places):
    monkeypatch.setattr(notify, "_post", places.post)
    monkeypatch.setattr(notify, "_start", places.run)
    monkeypatch.setattr(try_notify, "__defaults__", (places.post, places.run, "darwin"))
    assert main(["detect", "--notify"]) == 0 and "it's off until you say how" in capsys.readouterr().out
    assert main(["detect", "--notify-to", NTFY, "--notify-quiet", "22:00-07:00", "--notify-most", "3", "--notify-level", "high"]) == 0
    out = capsys.readouterr()
    assert "ntfy.sh/…" in out.out and "k3y" not in out.out + out.err and "a test was sent to ntfy.sh/…" in out.err and len(places.sent) == 1
    assert main(["detect", "--notify-here", "window", "--notify-more", "yes"]) == 0 and len(places.sent) == 1 and len(places.shown) == 1        # only what's new is tried
    said = capsys.readouterr().err
    assert "closes by itself" in said and "choose window" not in said
    assert main(["detect", "--notify", "--format", "json"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert (got["here"], got["to"], got["service"], got["quiet"], got["most"], got["at_least"], got["more"]) == ("window", "ntfy.sh/…", "ntfy", "22:00-07:00", 3, "high", True)
    places.fails = OSError("no")
    assert main(["detect", "--notify-test"]) == 1 and "✖ couldn't send it" in capsys.readouterr().err
    assert main(["detect", "--notify-to", "no", "--notify-here", "no", "--notify-quiet", "no"]) == 0 and load_notify().on is False and load_notify().quiet == ""
    for args, why in ((["--notify-test"], "nowhere to send"), (["--notify", "--alerts"], "go by themselves"), (["--notify-quiet", "late"], "quiet hours"), (["--notify", "--format", "csv"], "text or json")):
        with pytest.raises(SystemExit):
            main(["detect", *args])
        assert why in capsys.readouterr().err


def test_the_screen():
    tried = []
    app = App(NotifyScene(lambda s: tried.append(s) or [("this computer", ""), ("ntfy.sh/…", "it answered 403")]), headless=(120, 30))
    assert "Being told of new alerts: off" in app.step()
    app.feed("t")
    assert "nowhere to send" in app.step()
    app.feed("enter", "down", "enter")
    app.step()
    app.feed(*"oven", "enter")
    assert "isn't a web address" in app.step()
    for _ in range(4):
        app.feed("backspace")
    app.feed(*NTFY, "enter")
    app.step()
    assert load_notify().to == NTFY and load_notify().here == "notification"
    app.feed("down", "down", "enter", "down", "enter")
    app.step()
    assert load_notify().more and load_notify().at_least == "high"
    app.feed("t")
    assert app.wait_until(lambda: len(app.scene.said) == 2)
    text = app.step()
    assert "a test was sent to this computer" in text and "✖ it answered 403" in text and tried[0].to == NTFY
