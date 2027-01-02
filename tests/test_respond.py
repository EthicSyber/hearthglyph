"""What to check about an alert and what could be done: which files fit, what's put in a command, and that nothing is run."""
import json
import re
import shlex
import shutil
import subprocess

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import respond as rs
from hearthglyph.bench.logs import Event
from hearthglyph.bench.logstore import LogStore
from hearthglyph.bench.respond import ResponseError, load_responses, parse_responses, read_responses, respond, response_lines, responses_folder
from hearthglyph.bench.respond_ui import RespondScene
from hearthglyph.bench.rulesets import load_rules
from hearthglyph.bench.sigma import RULE_LEVELS
from hearthglyph.term import App
from test_alerts import NOW, WORKED, at, watch

WINDOWS = "Windows Security"


@pytest.fixture
def store(tmp_path):
    with LogStore(tmp_path / "logs.db") as s:
        watch(s)
        yield s


def one(store, *events):
    store.add(events)
    a = max(watch(store), key=lambda a: RULE_LEVELS.index(a.level))
    return a, store.alert_events(a.number)


def made(store, user, log=WINDOWS, **more):
    return one(store, Event(NOW, what="account-added", host="omen", user=user, log=log, message="made", more=more))


def commands(got):
    return [c for s in got.check + got.do for c in s.commands.values()]


def test_each_rule_of_its_own_has_something(store):
    there, problems = load_responses()
    assert not problems and len({x.title for x in there}) == len(there)
    named = {x.lower() for r in there for x in r.fits}
    for rule in load_rules(["own"]).rules:
        if rule.level != "informational":
            assert rule.title.lower() in named, rule.title
    titles = {r.title.lower() for r in load_rules(["own"]).rules}
    assert all(x in titles or x in ("any", "known bad") or re.fullmatch(r"attack\.t\d{4}(\.\d{3})?", x) for x in named)
    for r in there:                                                    # every name in braces is one that an alert can have
        for step in r.check + r.do:
            for text in [str(v) for k, v in step.items() if k != "look"] + list(step.get("look", {}).values()):
                assert {m[1] for m in rs._BRACES.finditer(text) if m[1]} <= {"user", "address", "host", "value", "service", "task"}


def test_it_is_filled_in(store):
    got = respond(*one(store, at(0, WORKED)))
    assert got.titles == ["Somebody signed in from the internet"] and got.system == "linux" and not got.here
    assert got.check[0].look == "what = sign-in and user = ana"
    assert "sudo usermod --lock --expiredate 1 ana" in commands(got) and 'sudo "$(which hearthglyph)" firewall --block 203.0.113.9' in commands(got)
    assert next(s for s in got.do if s.block).block == "203.0.113.9"
    text = "\n".join(t for _, t in response_lines(got))
    assert "{" not in text and "on box (Linux)" in text and "Those that begin with hearthglyph are for here" in text


def test_the_alerts_computer_says_which_commands(store, monkeypatch):
    got = respond(*made(store, "bob"))
    assert got.system == "windows" and "Disable-LocalUser -Name bob" in commands(got) and not any("sudo" in c for c in commands(got))
    assert any("PowerShell, run as administrator" in t for _, t in response_lines(got))
    a, events = store.alerts()[0], store.alert_events(store.alerts()[0].number)
    for e in events:
        e.log = "something else"
    got = respond(a, events)                                           # nobody knows: all of them are shown, each with its system
    assert got.system == "" and set(next(s for s in got.do if s.commands).commands) == {"windows", "mac", "linux"}
    assert "   Windows:" in [t for _, t in response_lines(got)]
    monkeypatch.setattr(rs.platform, "node", lambda: "OMEN.local")
    got = respond(a, events)
    assert got.here and got.system == (rs.this_system() or "")
    assert respond(a, events, system="mac").system == "mac"


@pytest.mark.parametrize("name", ["bob; id", "$(id)", "`id`", "bob'", "bob\u2019; id", '"', "-rf", "--help", "a\nb", "a|b", "a&b", "*", "/active:yes", "a\\", "x" * 400, "%PATH%", "a b'", "!!"])
def test_a_name_that_is_more_than_a_name(store, name):
    got = respond(*made(store, name))
    assert not any("bob" in c or "id" in shlex.split(c, posix=False) or name in c for c in commands(got))
    steps = [s for s in got.do if s.why_not]
    assert steps and not steps[0].commands and "could mean more than a name" in steps[0].why_not
    for command in [t for kind, t in response_lines(got) if kind == "command" and "--filter" in t]:
        assert shlex.split(command)[:4] == ["hearthglyph", "logs", "--stored", "--filter"] and shlex.split(command)[4] in [x.look for x in got.check]       # a search is one word


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
@pytest.mark.parametrize("name", ["Zoë Ash", "a$b", "a (b)", "a,b=c#d", "/usr/local/bin/x y", "HOME\\zoe", "ana@box.example"])
def test_a_name_stays_one_word(store, name):
    a, events = made(store, name, log="system log")
    step = parse_responses("title: x\nfor: any\ndo:\n  - text: go\n    linux: printf '<%s>' {user}\n    mac: printf '<%s>' {user}")
    command, = respond(a, events, step).do[0].commands.values()
    assert subprocess.run(["sh", "-c", command], capture_output=True).stdout.decode("utf-8") == f"<{name.rpartition(chr(92))[2]}>"


def test_windows_service(store):
    a, events = one(store, Event(NOW, what="service-added", host="omen", log="Windows System", message="x", more={"event": 7045, "ServiceName": "Npcap Packet Driver (NPCAP)", "ImagePath": r"C:\x.exe"}))
    got = commands(respond(a, events))
    assert any("{ $_.Name -eq 'Npcap Packet Driver (NPCAP)' -or" in c for c in got)


def test_a_search_finds_it(store):
    a, events = made(store, 'a "b" * and')
    store.add([at(0, user="other")])
    got = respond(a, events)
    step = next(s for s in got.check if s.look)
    assert [e.user for e in store.read(step.look).events] == ['a "b" * and']
    a, events = one(store, Event(NOW, what="log-cleared", host="box", message="x"))
    step = next(s for s in respond(a, events).check if s.since)
    assert step.since < f"{a.first.astimezone():%Y-%m-%d %H:%M}" < step.until and "--since '" in rs.look_command(step)


def test_what_cannot_be_blocked_is_not_offered(store):
    a, events = one(store, at(0, WORKED))
    a.address = "127.0.0.1"
    assert not any(s.block for s in respond(a, events).do)
    a.address = ""
    got = respond(a, events)
    assert not any("address" in s.text or s.block for s in got.check + got.do)


def test_which_ones_fit(store):
    mine = parse_responses("title: mine\nfor: attack.t1078\ndo: call Zoe", "mine.yml")
    any_, wide, exact, named = (parse_responses(f"title: {t}\nfor: {f}\ncheck: {t}")[0] for t, f in (("any", "any"), ("wide", "attack.t1136"), ("exact", "attack.t1136.001"), ("named", "An account was made")))
    a, events = made(store, "bob")
    fit = lambda *some: respond(a, events, list(some)).titles          # noqa: E731
    assert fit(any_) == ["any"] and fit(any_, wide) == ["wide"] and fit(any_, wide, exact) == ["exact"] and fit(any_, wide, exact, named) == ["named"]
    assert fit(*mine, any_) == ["any"]
    a, events = one(store, at(0, WORKED))
    assert respond(a, events, [*mine, any_, *parse_responses("title: own\nfor: Signed in from the internet\ncheck: x")]).titles == ["mine", "own"]


def test_files_of_your_own(store, capsys):
    folder = responses_folder()
    assert not folder.exists()
    folder.mkdir(parents=True)
    (folder / "house.yml").write_text("title: Any alert\nfor: any\ncheck: Ask Zoë\n---\ntitle: The backup\nfor: [Signed in from the internet]\ndo:\n  - text: Ring {user}\n  - text: See {nothing}\n", encoding="utf-8")
    (folder / "bad.yml").write_text("title: x\nfor: any\n", encoding="utf-8")
    there, problems = load_responses()
    assert [x.title for x in there[:2]] == ["Any alert", "The backup"] and sum(x.title == "Any alert" for x in there) == 1
    assert len(problems) == 1 and "bad.yml: x: there's nothing to check or to do" in problems[0]
    got = respond(*one(store, at(0, WORKED)))
    assert got.titles == ["The backup", "Somebody signed in from the internet"] and [s.text for s in got.do][0] == "Ring ana" and "nothing" not in str(got.do)
    assert main(["detect", "--responses"]) == 1
    out = capsys.readouterr()
    assert "The backup" in out.out and str(folder) in out.err and "✖" in out.err
    assert main(["detect", "--responses", str(folder / "house.yml")]) == 0 and "it can be read" in capsys.readouterr().err


@pytest.mark.parametrize("text, why", [("- a", "isn't a response"), ("title: x\ndo: y", "which alerts"), ("for: any\ndo: y", "no title"), ("title: x\nfor: any\nrun: y", "run, which isn't known"),
                                       ("title: x\nfor: any\ndo:\n  - linux: y", "has no text"), ("title: x\nfor: any\ndo:\n  - text: a {user", "a brace by itself"), ("", "nothing in it"),
                                       ("title: x\nfor: any\ndo:\n  - text: a\n    bsd: b", "bsd, which isn't known"), ("title: x\nfor: any\ndo:\n  - text: a\n    look: b", "fields and their values"),
                                       ("title: x\nfor: any\ndo:\n  - text: a\n    around: 5", "goes with look"), ("title: [", "line")])
def test_files_that_are_wrong(tmp_path, text, why):
    path = tmp_path / "r.yml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ResponseError) as e:
        read_responses(path)
    assert why in e.value.message and str(path) in e.value.message


def test_the_command(store, tmp_path, capsys):
    a, _ = one(store, at(0, WORKED))
    where = ["--store-file", str(tmp_path / "logs.db")]
    assert main(["detect", "--respond", str(a.number), *where]) == 0
    out = capsys.readouterr().out
    assert "What to check" in out and '    sudo "$(which hearthglyph)" firewall --block 203.0.113.9' in out.splitlines()
    assert main(["detect", "--respond", str(a.number), "--for", "windows", "--format", "json", *where]) == 0
    assert json.loads(capsys.readouterr().out)["system"] == "windows"
    for args, why in ((["--respond", "99", *where], "99"), (["--respond", "1", "--alerts"], "go by themselves"), (["--responses", "--format", "csv"], "text or json")):
        with pytest.raises(SystemExit):
            main(["detect", *args])
        assert why in capsys.readouterr().err


def test_the_screen(store, tmp_path):
    from hearthglyph.bench.alerts_ui import AlertsScene
    one(store, at(0, WORKED))
    app = App(AlertsScene(tmp_path / "logs.db"), headless=(120, 34))
    assert app.wait_until(lambda: app.scene.view is not None)
    app.feed("w")
    app.step()
    scene = app.scene
    assert isinstance(scene, RespondScene) and app.wait_until(lambda: scene.steps)
    assert "enter looks for it in the store: what = sign-in and user = ana" in app.step()
    while not scene.step.block:
        app.feed("down")
        app.step()
    assert "firewall --unblock" in app.step()
    app.feed("enter")
    assert "copied. Run it on box, in a terminal" in app.step() and app.clipboard == 'sudo "$(which hearthglyph)" firewall --block 203.0.113.9'
    app.feed("home", "enter")
    app.step()
    assert type(app.scene).__name__ == "SearchScene"
    app.pop(app.scene)
    app.feed("end", "escape")
    app.step()
    assert isinstance(app.scene, AlertsScene)
