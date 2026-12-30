"""The firewall rule editor, the connections a rule file is tried on, and the project made from them. Networks and rules are made up."""
import ipaddress
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from hearthglyph.bench.firewall import FirewallError
from hearthglyph.bench.ruleedit import NEW_RULES, RULE_STARTS, RuleEditor
from hearthglyph.bench.rulefile import SYSTEMS, parse_rules
from hearthglyph.bench.ruletry import in_few, read_tries, try_rules
from hearthglyph.errors import StorageError
from hearthglyph.term import App

NEAR = [ipaddress.ip_network("10.0.0.0/24")]
BASE = "default in block\ndefault out allow\n"


def tries(text, **more):
    return try_rules(BASE + text, networks=NEAR, **more)


# --------------------------------------------------------------------------- the tries
def test_reading_tries():
    got, near = read_tries("# try in tcp 22 from 2001:db8::1: allow\n  #TRY out ping to 10.0.0.1\n# try this later\n[mac]   # only there\n# try in ping: Refuse\n[windows, linux]\n"
                           "# try in tcp 445 from 10.0.0.7 on public: block\n[all]\n# try on 10.0.0.0/24, fd00::/64\nallow in ping # try in ping\n# try in tcp 80")
    assert [(t.words, t.expected, t.line, t.systems) for t in got] == [
        ("in tcp 22 from 2001:db8::1", "allow", 1, tuple(SYSTEMS)), ("out ping to 10.0.0.1", "", 2, tuple(SYSTEMS)), ("in ping", "refuse", 5, ("mac",)),
        ("in tcp 445 from 10.0.0.7 on public", "block", 7, ("windows", "linux")), ("in tcp 80", "", 11, tuple(SYSTEMS))]
    assert got[0].connection.source == "2001:db8::1" and [str(n) for n in near] == ["10.0.0.0/24", "fd00::/64"]
    for wrong, why in (("# try in tcp nonsense: allow", "line 1: this can't be tried"), ("\n# try in ping: perhaps", "line 2: a try comes to allow, block"), ("# try on 10.0.0.5/24", "line 1: a try is on")):
        with pytest.raises(FirewallError, match=why):
            read_tries(wrong)


def test_trying():
    got = tries("allow in tcp 22 from local as \"sign in\"\n# try in tcp 22 from 10.0.0.9: allow\n# try in tcp 22 from 10.0.1.9: allow\n# try out ping")
    assert [(x.verdict, x.right, x.why) for x in got[::3]] == [("allow", True, "sign in"), ("block", False, "no rule names it"), ("allow", None, "no rule names it")]
    assert in_few(got) == [(True, "in tcp 22 from 10.0.0.9: let through (sign in)"), (False, "in tcp 22 from 10.0.1.9: blocked (no rule names it), not let through"),
                           (None, "out ping: let through (no rule names it)")]
    assert len(tries("# try in ping", systems=["mac"])) == 1 and tries("") == [] and json.dumps([x.to_dict() for x in got])
    said = tries("# try on 192.168.7.0/24\nallow in ping from local\n# try in ping from 192.168.7.1: allow\n# try in ping from 10.0.0.1: block")
    assert all(x.right for x in said)                                  # the file's own network, not this computer's


def test_a_rule_thats_left_out_isnt_there():
    got = tries('allow in tcp 22 from local on private\n# try in tcp 22 from 10.0.0.9 on private: allow')
    assert {x.system: x.verdict for x in got} == {"windows": "allow", "mac": "block", "linux": "block"}
    assert [len(x.left_out) for x in got] == [0, 1, 1] and "only Windows" in got[1].left_out[0][1]
    assert in_few(got)[1] == (False, "in tcp 22 from 10.0.0.9 on private: blocked on macOS and Linux (no rule names it), not let through")
    got = tries("[mac, windows]\nblock in tcp 9 on public\n[all]\nallow in tcp 9\n# try in tcp 9: depends")
    assert {x.system: x.verdict for x in got} == {"windows": "depends", "mac": "allow", "linux": "allow"}


def test_the_command(tmp_path, capsys, monkeypatch):
    from hearthglyph.__main__ import main
    monkeypatch.setattr("hearthglyph.bench.ruletry.own_networks", lambda: NEAR)
    f = tmp_path / "home.rules"
    f.write_text(BASE + "# try in ping from 10.0.0.1: block\n", encoding="utf-8")
    assert main(["firewall", str(f), "--tries"]) == 0 and capsys.readouterr().out == "✔ in ping from 10.0.0.1: blocked (no rule names it)\n"
    f.write_text(BASE + "# try in ping from 10.0.0.1: allow\n", encoding="utf-8")
    assert main(["firewall", str(f), "--tries", "--format", "json"]) == 1 and [x["right"] for x in json.loads(capsys.readouterr().out)] == [False] * 3
    f.write_text(BASE, encoding="utf-8")
    assert main(["firewall", str(f), "--tries"]) == 0 and "no connections to try" in capsys.readouterr().out
    (tmp_path / "other").write_text("hello", encoding="utf-8")
    for wrong in (["--tries"], [str(f), "--tries", "--audit"], [str(f), "--tries", "--format", "csv"], [str(tmp_path / "other"), "--tries"], [str(tmp_path / "none"), "--tries"]):
        with pytest.raises(SystemExit):
            main(["firewall", *wrong])


# -------------------------------------------------------------------------- the editor
def editor(tmp_path=None, text=None, size=(130, 36)):
    path = None
    if text is not None:
        path = tmp_path / "home.rules"
        path.write_text(text, encoding="utf-8")
    e = RuleEditor(path, networks=NEAR)
    app = App(e, headless=size)
    app.step()
    return e, app


def test_a_new_file(tmp_path):
    e, app = editor()
    shot = app.step()
    assert "new rules" in shot and "✔ in tcp 22 from 192.168.1.50: let through (sign in)" in shot and "✖" not in shot
    app.feed("ctrl+s")
    app.step()
    app.feed("end", "ctrl+u", *str(tmp_path / "mine.rules"), "enter")
    app.step()
    assert (tmp_path / "mine.rules").read_text(encoding="utf-8") == NEW_RULES and not e.changed and "mine.rules" in app.step()


def test_what_a_rule_becomes(tmp_path):
    e, app = editor(tmp_path, BASE + "allow in tcp 22 from local on private\nallow in tcp 80\n")
    e.area.goto(3)
    shot = app.step()
    assert "Windows New-NetFirewallRule" in shot and "macOS   pass in quick proto tcp" in shot and "Linux   tcp dport 80 accept" in shot
    assert "lo0" not in shot and "established" not in shot and "Set-NetFirewallProfile" not in shot       # only this rule
    e.area.goto(2)
    assert "left out: only Windows has private" in app.step()
    e.area.goto(0)
    assert "New-NetFirewallRule" not in app.step()


def test_mistakes_as_you_type(tmp_path):
    e, app = editor(tmp_path, BASE + "allow in ping\n# try in ping: allow\n")
    e.area.goto(2, len("allow in ping"))
    app.feed("x")
    shot = app.step()
    assert "✖ line 3: 'pingx' isn't known here. Did you mean ping?" in shot and "Without what's wrong:" in shot
    assert "✖ in ping: blocked" in shot                                    # a rule half written lets nothing in
    e.area.goto(0)
    app.feed("ctrl+g")
    app.step()
    assert e.area.row == 2
    app.feed("end", "backspace")
    app.step()
    assert not e.problems
    e.area.goto(3, 0)
    app.feed("end", "x")
    assert "a try comes to allow, block" in " ".join(app.step().split())
    app.feed("ctrl+t")
    assert "put the mistake right first" in app.step()
    app.feed(*["backspace"] * 6, *"block")
    shot = app.step()
    assert "1 not as expected" in shot and in_few(e.tried) == [(False, "in ping: let through (allow in ping), not blocked")] and "✖ in ping" in shot
    e.area.goto(0)
    app.feed("ctrl+g")
    app.step()
    assert e.area.row == 3


def test_trying_a_connection(tmp_path):
    e, app = editor(tmp_path, BASE + "allow in tcp 22 from local\n[windows]\nallow in tcp 23\n[all]\n# try in ping: block")
    e.area.goto(2)
    app.feed("ctrl+t")
    assert "Nothing is sent" in app.step()
    app.feed(*"22 from", "space", *"10.0.0.8", "enter")
    app.step()
    assert e.area.text.endswith("# try in ping: block\n# try in tcp 22 from 10.0.0.8: allow") and e.area.row == 2 and "let through: kept as a try" in app.step()
    app.feed("ctrl+t")
    app.step()
    app.feed("2", "3", "enter")
    app.step()
    assert e.area.text.endswith("allow\n# try in tcp 23") and "it differs between systems" in app.step()
    app.feed("ctrl+z")
    app.step()
    assert e.area.text.endswith("10.0.0.8: allow")
    app.feed("ctrl+t")
    app.step()
    app.feed("end", "ctrl+u", *"nonsense", "enter")
    assert "isn't a port" in app.step()


def test_adding_a_rule(tmp_path):
    for name, text in RULE_STARTS.items():
        if "drop.txt" not in text:
            assert parse_rules(BASE + text, own=()).rules, name
    e, app = editor(tmp_path, BASE)
    e.area.goto(1)
    app.feed("ctrl+n")
    app.step()
    app.feed(*"Answer", "enter")
    app.step()
    assert e.area.text.startswith(BASE + "allow in ping") and e.changed
    app.feed("escape")
    assert "Leave without saving?" in app.step()


def test_weak_spots_and_files(tmp_path):
    e, app = editor(tmp_path, "default in allow\ndefault out allow\n")
    assert e.weak and "! " in app.step()
    (tmp_path / "bad.txt").write_text("203.0.113.0/24\n10.0.0.0/25\n", encoding="utf-8")
    e, app = editor(tmp_path, BASE + 'bad = list "bad.txt"\nblock in from bad\nallow in ping\n# try in ping from 203.0.113.4: block\n# try in ping from 10.0.0.3: allow\n')
    assert not e.problems and all(x.right for x in e.tried)            # its own network is never blocked
    (tmp_path / "x.rules").write_bytes(b"\xff\x00\xd8")
    (tmp_path / "folder").mkdir()
    with pytest.raises(StorageError):
        RuleEditor(tmp_path / "folder", networks=NEAR)


@pytest.mark.parametrize("size", [(20, 5), (40, 12), (80, 24), (200, 60)])
def test_the_editor_fits(size):
    e, app = editor(size=size)
    for row in range(len(e.area.lines)):
        e.area.goto(row)
        app.step()


def test_a_project_of_your_own(tmp_path, capsys):
    from hearthglyph.__main__ import main
    folder = tmp_path / "my-rules"
    assert main(["new", str(folder), "--template", "firewall"]) == 0 and "ruleedit home.rules" in capsys.readouterr().out
    assert "__" not in (folder / "home.rules").read_text(encoding="utf-8") and main(["firewall", str(folder / "home.rules"), "--tries"]) == 0
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and "27 passed" in r.stdout, r.stdout + r.stderr
    e = RuleEditor(folder / "home.rules", networks=NEAR)
    assert not e.problems and len(e.tried) == 24
