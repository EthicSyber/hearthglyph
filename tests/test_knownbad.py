"""Lists of known bad things: read from files of every kind, fetched, looked for in events that come and in those that were there before."""
import datetime as dt
import io
import json
import time
import urllib.error
import zipfile

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import knownbad
from hearthglyph.bench.alerts import Watcher, normal_choices
from hearthglyph.bench.detect import Detector, detect_events
from hearthglyph.bench.detect_ui import DetectScene
from hearthglyph.bench.knownbad import (PUBLISHED_LISTS, BadListError, add_bad_list, bad_lists, bad_rules, fetch_bad_list, keep_service_key, look_up, read_bad_list, remove_bad_list,
                                        service_key, too_soon)
from hearthglyph.bench.knownbad_ui import BadListsScene
from hearthglyph.bench.logs import Event, LogFile
from hearthglyph.bench.logstore import LogStore
from hearthglyph.bench.risk import risk_scores
from hearthglyph.bench.rulesets import load_rules, rules_stamp
from hearthglyph.bench.sigma import SigmaError
from hearthglyph.term import App
from test_alerts import NOW, at
from test_collect import Running

MD5, SHA1, SHA256 = "0123456789abcdef" * 2, "0123456789abcdef0123" * 2, "0123456789abcdef" * 4
KEY = "k3y-for-the-tests-0123456789"


@pytest.fixture
def store(tmp_path):
    with LogStore(tmp_path / "logs.db") as s:
        yield s


@pytest.fixture
def listed(tmp_path):
    """Keeps a list with some lines."""
    def make(*lines, name="mine", level="medium"):
        path = tmp_path / f"{name}.txt"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return add_bad_list(path, level=level)
    return make


def read(tmp_path, text, name="list.txt"):
    path = tmp_path / name
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return [(e.kind, e.value, e.says, e.since) for e in read_bad_list(path)]


def watch(store, rules=None, **kw):
    w = Watcher(store, load_rules(["known"]) if rules is None else rules, **kw)
    new = []
    while True:
        got, many = w.step()
        new += got
        if not many:
            return new


def found(event, at_least=""):
    return [(h.rule.title, h.rule.level, h.text) for h in Detector(bad_rules(), at_least).check(event)]


# --------------------------------------------------------------- reading
def test_a_line_each(tmp_path):
    got = read(tmp_path, f"""# a list
; of everything
203.0.113.0/24 ; SBL1234
198.51.100.7:443
198.51.100.16-198.51.100.19   # four of them
2001:db8::/32, 2026-12-01
[2001:db9::1]:8080
Bad.Example.
*.worse.example
||worst.example^$third-party
0.0.0.0 blocked.example
hxxps://bad[.]example/a/b?c=1
münchen.example
{MD5.upper()}
{SHA1}
{SHA256}
""")
    assert [x[:3] for x in got] == [("address", "203.0.113.0/24", "SBL1234"), ("address", "198.51.100.7", ""), ("address", "198.51.100.16/30", "four of them"), ("address", "2001:db8::/32", ""),
                                    ("address", "2001:db9::1", ""), ("name", "bad.example", ""), ("name", "worse.example", ""), ("name", "worst.example", ""), ("name", "blocked.example", ""),
                                    ("link", "https://bad.example/a/b?c=1", ""), ("name", "xn--mnchen-3ya.example", ""), ("file", MD5, ""), ("file", SHA1, ""), ("file", SHA256, "")]


def test_what_cannot_be_meant_is_left_out(listed):
    x = listed("10.0.0.0/8", "192.168.1.1", "127.0.0.1", "0.0.0.0/0", "::1", "fe80::1", "224.0.0.1", "203.0.113.9")
    assert x.counts["address"] == 1 and x.left_out == 7 and "Left out: 7" in x.text
    with pytest.raises(BadListError, match="nothing on the list.*that can be meant"):
        listed("10.0.0.0/8", name="home")


def test_tables(tmp_path):
    # as ThreatFox and URLhaus write them: the names of the columns are in a remark
    fox = ('################\n# ThreatFox IOCs: full CSV #\n################\n#\n'
           '# "first_seen_utc","ioc_id","ioc_value","ioc_type","threat_type","fk_malware","malware_alias","malware_printable","last_seen_utc","confidence_level","reference","tags","anonymous","reporter"\n'
           '"2026-12-30 05:01:02", "1", "203.0.113.9:4443", "ip:port", "botnet_cc", "win.oven", "None", "Oven, the", "", "100", "", "a,b", "0", "ana"\n'
           f'"2026-12-29 05:01:02", "2", "{SHA256}", "sha256_hash", "payload", "win.oven", "None", "Oven", "", "75", "", "", "0", "ana"\n'
           '"2026-12-28 05:01:02", "3", "unsure.example", "domain", "botnet_cc", "win.oven", "None", "Oven", "", "25", "", "", "0", "ana"\n')
    assert read(tmp_path, fox) == [("address", "203.0.113.9", "Oven, the", "2026-12-30"), ("file", SHA256, "Oven", "2026-12-29")]
    haus = ('# id,dateadded,url,url_status,last_online,threat,tags,urlhaus_link,reporter\n'
            '"9","2026-12-30 01:02:03","http://198.51.100.7:8080/x.sh","online","2026-12-30","malware_download","elf,mirai","https://urlhaus.abuse.ch/url/9/","ana"\n')
    assert read(tmp_path, haus) == [("link", "http://198.51.100.7:8080/x.sh", "malware_download", "2026-12-30")]
    assert read(tmp_path, "domain;comment;added\nbad.example;from Bo;2026-12-01\n") == [("name", "bad.example", "from Bo", "2026-12-01")]
    assert read(tmp_path, f"md5\tsha256\tname\n{MD5}\t{SHA256}\tthe oven\n") == [("file", SHA256, "the oven", ""), ("file", MD5, "the oven", "")]


def test_json(tmp_path):
    drop = '{"cidr":"203.0.113.0/24","sblid":"SBL1","rir":"apnic"}\n{"cidr":"2001:db8::/32","sblid":"SBL2","rir":"ripe"}\n{"type":"metadata","timestamp":1767225600,"size":9,"records":2,"copyright":"(c)","terms":"https://www.spamhaus.org/drop/terms/"}\n'
    assert [x[:2] for x in read(tmp_path, drop)] == [("address", "203.0.113.0/24"), ("address", "2001:db8::/32")]
    assert read(tmp_path, '["bad.example", "203.0.113.9"]') == [("name", "bad.example", "", ""), ("address", "203.0.113.9", "", "")]
    stix = {"type": "bundle", "objects": [
        {"type": "indicator", "pattern": "[domain-name:value = 'bad.example']", "name": "An oven", "valid_from": "2026-12-01T00:00:00Z"},
        {"type": "indicator", "pattern": f"[file:hashes.'SHA-256' = '{SHA256}'] OR [ipv4-addr:value = '203.0.113.9']"},
        {"type": "indicator", "pattern": "[ipv4-addr:value = '203.0.113.8'] AND [domain-name:value = 'x.example']"},
        {"type": "indicator", "pattern": "[domain-name:value = 'over.example']", "valid_until": "2020-01-01T00:00:00Z"},
        {"type": "indicator", "pattern": "[domain-name:value = 'back.example']", "revoked": True}, {"type": "malware", "name": "oven"}]}
    assert read(tmp_path, json.dumps(stix, indent=2)) == [("name", "bad.example", "An oven", "2026-12-01"), ("file", SHA256, "", ""), ("address", "203.0.113.9", "", "")]
    misp = {"Event": {"info": "ovens", "Attribute": [{"type": "ip-dst|port", "value": "203.0.113.9|443", "to_ids": True, "comment": "its home", "timestamp": "1767225600"},
                                                     {"type": "domain", "value": "fine.example", "to_ids": False}],
                      "Object": [{"Attribute": [{"type": "filename|sha1", "value": f"x.exe|{SHA1}", "to_ids": True}]}]}}
    assert read(tmp_path, json.dumps(misp)) == [("address", "203.0.113.9", "its home", "2026-01-01"), ("file", SHA1, "", "")]


def test_what_is_no_list(tmp_path):
    for text in ("Dear Ana,\nthe oven is hot.\nDon't touch it.\n", '{"this": \n "is cut', b"PK\3\4 but not a zip", "<html>\n<body>\nplease sign in\n</html>"):
        with pytest.raises(BadListError, match="can't read|isn't a list"):
            read(tmp_path, text)
    with pytest.raises(BadListError, match="can't read"):
        read_bad_list(tmp_path / "nowhere.txt")
    for name, why in (("drop", "a published list"), ("../x", "can't be a list's name")):
        with pytest.raises(BadListError, match=why):
            add_bad_list(tmp_path / "list.txt", name=name)


def test_a_very_long_list_is_cut(tmp_path, monkeypatch):
    monkeypatch.setattr(knownbad, "_MOST", 3)
    monkeypatch.setattr(knownbad._Found.__init__, "__defaults__", ("", 3))
    path = tmp_path / "long.txt"
    path.write_text("".join(f"n{n}.example\n" for n in range(9)), encoding="utf-8")
    x = add_bad_list(path)
    assert x.count == 3 and "only the first 3" in x.notes[0]


# --------------------------------------------------------------- what's looked for
def test_where_it_is_found(listed):
    listed("203.0.113.0/24 # ovens for rent", "bad.example", "http://fine.example/bad.zip?x=1", MD5, SHA256)
    what = {"address": "An address on a list: mine", "name": "A name on a list: mine", "link": "A link on a list: mine", "file": "A file on a list: mine"}
    for kind, more in (("address", {"DestinationIp": "203.0.113.9"}), ("address", {"src": "203.0.113.9:443"}), ("address", {"peer": "::ffff:203.0.113.9"}), ("address", {"a": {"b": ["203.0.113.9"]}}),
                       ("address", {"CommandLine": "curl http://203.0.113.9:8080/x"}), ("name", {"QueryName": "www.BAD.example."}), ("name", {"to": "ana@bad.example"}),
                       ("name", {"CommandLine": "curl https://bad.example/x"}), ("link", {"CommandLine": "curl HTTPS://u:p@Fine.Example:443/bad.zip?x=1"}),
                       ("file", {"Hashes": f"SHA1={SHA1},MD5={MD5.upper()},IMPHASH={'0' * 32}"}), ("file", {"sha256": SHA256})):
        (title, level, text), = found(Event(more=more))
        assert title == what[kind] and level == "medium" and "on the list “mine”" in text and "The list is from today" in text, more
    assert found(Event(message="dnsmasq: query[A] www.bad.example from 192.168.1.4"))[0][0] == what["name"]
    for more in ({"Version": "203.0.113.9"}, {"agent": "Oven/203.0.113.9"}, {"q": "notbad.example"}, {"q": "bad.example.org"}, {"q": "http://fine.example/"}, {"n": 5}, {"ip": "203.0.114.9"}, {"x": "12:30"}, {"x": None}):
        assert found(Event(more=more)) == [], more


def test_who_came_in_and_who_was_kept_out(listed):
    listed("203.0.113.9")
    assert [x[:2] for x in found(at(0, "sign-in"))] == [("Signed in from an address on a list: mine", "high")]
    assert [x[:2] for x in found(at(0))] == [("Kept out: an address on a list: mine", "low")]
    assert [x[:2] for x in found(at(0, "request"))] == [("An address on a list: mine", "medium")]
    out = Event(what="blocked", address="203.0.113.9", more={"direction": "out", "destination": "203.0.113.9"})       # this computer wanted to go there
    assert [x[:2] for x in found(out)] == [("An address on a list: mine", "medium")]
    assert [x[1] for x in found(Event(what="blocked", address="203.0.113.9", more={"direction": "in", "source": "203.0.113.9"}))] == ["low"]
    assert found(at(0), "medium") == []
    line, = LogFile(["Dec 30 09:15:22 box sshd[8]: Accepted password for ana from 203.0.113.9 port 40022 ssh2"], name="auth.log")
    assert found(line)[0][2].startswith("203.0.113.9 is on the list “mine”")


def test_an_old_list_says_so(listed, monkeypatch):
    fetch_bad_list("drop", get=lambda url: b'{"cidr":"203.0.113.0/24"}')
    assert found(at(0, "request"))[0][1] == "medium"
    stamp = rules_stamp()
    now = time.time()
    monkeypatch.setattr(knownbad._time, "time", lambda: now + 40 * 86400)
    (title, level, text), = found(at(0, "request"))
    assert level == "low" and "40 days old, which is too old to go by much" in text and "203.0.113.9 is in 203.0.113.0/24, which is on the list “Spamhaus DROP”" in text
    assert found(at(0, "sign-in"))[0][1] == "medium" and rules_stamp() != stamp


def test_looking_something_up(listed):
    listed("203.0.113.0/24", "bad.example", "http://x.example/a", MD5)
    for value, entry in (("203.0.113.9", "203.0.113.0/24"), ("www.bad.example", "bad.example"), ("https://x.example/a", "http://x.example/a"), ("hxxp://203.0.113.9/b", "203.0.113.0/24"), (MD5.upper(), MD5),
                         ("https://bad.example", "bad.example")):
        assert [e.value for e in look_up(value)] == [entry], value
    assert look_up("192.168.1.1") == look_up("good.example") == []
    with pytest.raises(BadListError, match="isn't an address"):
        look_up("the oven")


# --------------------------------------------------------------- fetching
def test_fetching(monkeypatch):
    asked = []

    def get(url):
        asked.append(url)
        return b'{"cidr":"203.0.113.0/24"}' if "v4" in url else b'{"cidr":"2001:db8::/32"}'
    x = fetch_bad_list("drop", get=get)
    assert asked == list(PUBLISHED_LISTS["drop"].urls) and x.count == 2 and x.published and "a day" in too_soon("drop") and not too_soon("phishing")
    before = {e.value: e.added for e in bad_lists()[0].entries()}
    now = time.time()
    monkeypatch.setattr(knownbad._time, "time", lambda: now + 100_000)
    assert not too_soon("drop")
    fetch_bad_list("drop", get=lambda url: b'{"cidr":"203.0.113.0/24"}\n{"cidr":"198.51.100.0/24"}')
    after = {e.value: e.added for e in bad_lists()[0].entries()}
    assert after["203.0.113.0/24"] == before["203.0.113.0/24"] < after["198.51.100.0/24"] and "2001:db8::/32" not in after
    for bad in (b"<html>sorry</html>", b""):                           # what was there stays
        with pytest.raises(BadListError):
            fetch_bad_list("drop", get=lambda url: bad)
    assert bad_lists()[0].count == 2
    with pytest.raises(BadListError, match="no list called oven"):
        fetch_bad_list("oven")


def test_a_list_that_needs_a_key():
    zipped = io.BytesIO()
    with zipfile.ZipFile(zipped, "w") as z:
        recent = f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%d}"
        z.writestr("full.csv", f'# "first_seen_utc","ioc_value","malware_printable","confidence_level"\n"{recent} 01:00:00", "bad.example", "Oven", "100"\n"2020-01-01 01:00:00", "old.example", "Oven", "100"\n')
    with pytest.raises(BadListError, match="needs a key from abuse.ch"):
        fetch_bad_list("malware", get=None)
    asked = []
    x = fetch_bad_list("malware", get=lambda url: asked.append(url) or zipped.getvalue(), key=KEY)
    assert KEY in asked[0] and [e.value for e in x.entries()] == ["bad.example"] and KEY not in json.dumps(x.to_dict())       # one from years ago is somebody else's now

    def refused(url):
        raise urllib.error.HTTPError(url, 403, f"no {KEY}", {}, None)

    def broken(url):
        raise OSError(f"can't reach {url}")
    for get in (refused, broken):
        with pytest.raises(BadListError) as e:
            fetch_bad_list("malware", get=get, key=KEY)
        assert KEY not in str(e.value) + str(e.value.hint) + repr(e.value.__cause__)
    keep_service_key("abuse.ch", KEY)
    assert service_key("abuse.ch") == KEY and fetch_bad_list("malware", get=lambda url: zipped.getvalue()).count == 1
    keep_service_key("abuse.ch", "")
    assert not service_key("abuse.ch")


def test_keeping_and_forgetting(listed, tmp_path):
    x = listed("bad.example", level="critical")
    assert x.path.stat().st_mode & 0o077 == 0 or x.path.drive
    (tmp_path / "mine.txt").write_text("worse.example\n", encoding="utf-8")
    assert [e.value for e in fetch_bad_list("mine").entries()] == ["worse.example"] and bad_lists()[0].level == "critical"         # read from its file again
    remove_bad_list("mine")
    assert bad_lists() == [] and bad_rules() == []
    with pytest.raises(BadListError, match="no list called"):
        remove_bad_list("../mine")


def test_a_damaged_list_does_not_stop_the_rest(listed):
    good, bad = listed("bad.example"), listed("x.example", name="cut")
    for text in ("{", bad.path.read_text(encoding="utf-8")[:-16]):
        bad.path.write_text(text, encoding="utf-8")
        rules = load_rules()
        assert any("cut is damaged" in x for x in rules.problems) and any(r.title.endswith(good.title) for r in rules.rules) and rules.rules[0].author == "hearthglyph"


def test_with_other_rules(listed):
    with pytest.raises(SigmaError, match="no lists of known bad"):
        load_rules(["known"])
    before = rules_stamp()
    listed("bad.example")
    assert rules_stamp() != before and len(load_rules(["known"]).rules) == 1 and len(load_rules(["own"]).rules) == len(load_rules().rules) - 1
    got = detect_events([Event(more={"q": "bad.example"}, host="box")], load_rules())
    assert [f.rule.title for f in got.found] == ["A name on a list: mine"] and got.coverage.computers


# --------------------------------------------------------------- alerts
def test_an_alert_for_each_thing(store, listed):
    listed("bad.example", "worse.example", "203.0.113.0/24")
    watch(store)
    store.add([Event(NOW + dt.timedelta(seconds=n), host="box", user=user, message=f"{n}", more={"QueryName": name}) for n, (user, name) in enumerate(
        [("ana", "bad.example"), ("bo", "bad.example"), ("ana", "worse.example")])])
    a, b = watch(store)
    assert (a.count, a.user, b.count, b.user) == (2, "", 1, "ana") and a.text.startswith("bad.example is on the list “mine”")
    store.add([at(n, address=f"203.0.113.{n}") for n in range(9)])     # kept out: one for the computer
    c, = watch(store)
    assert (c.count, c.level) == (9, "low") and risk_scores(store.alerts())[0].name == "box"
    choices = normal_choices(b, store.alert_events(b.number))
    assert ("with worse.example", "QueryName = worse.example") in choices
    store.add_normal(b, "QueryName = worse.example")
    store.add([Event(NOW + dt.timedelta(seconds=50), host="box", message="again", more={"QueryName": "worse.example"})])
    assert watch(store) == []


def test_looking_back(store, listed, monkeypatch):
    """What's new on a list is looked for in the events that were there before, once, and what was on it already isn't counted again."""
    clock = [time.time()]
    monkeypatch.setattr(knownbad._time, "time", lambda: clock[0])
    store.add([Event(NOW + dt.timedelta(seconds=n), host="box", message=f"{n}", more={"q": ("bad.example", "worse.example", "fine.example")[n % 3]}) for n in range(30)])
    assert watch(store, load_rules()) == []
    listed("bad.example")
    a, = watch(store)
    assert a.count == 10 and len(store.alert_events(a.number)) == 10 and a.first == NOW and watch(store) == []
    clock[0] += 10
    listed("bad.example", "worse.example")
    store.add([Event(NOW + dt.timedelta(seconds=40), host="box", message="new", more={"q": "bad.example"})])
    b, = watch(store)
    assert b.count == 10 and "worse.example" in b.text and store.alert(a.number).count == 11
    clock[0] += 10
    listed("bad.example", "worse.example")                             # the same again
    assert watch(store) == [] and [x.count for x in store.alerts()] == [11, 10]


def test_looking_back_goes_on_after_a_restart(store, listed, monkeypatch):
    clock = [time.time()]
    monkeypatch.setattr(knownbad._time, "time", lambda: clock[0])
    store.add([Event(NOW + dt.timedelta(seconds=n), host="box", message=f"{n}", more={"q": "bad.example"}) for n in range(50)])
    Watcher(store, load_rules())
    listed("bad.example")
    Watcher(store, load_rules(["known"])).step(most=20)
    assert [a.count for a in store.alerts()] == [20]
    clock[0] += 10
    listed("bad.example", "other.example")
    w = Watcher(store, load_rules(["known"]))
    store.add([Event(NOW + dt.timedelta(seconds=99), host="box", message="new", more={"q": "bad.example"})])
    while w.step(most=7)[1]:
        pass
    assert [a.count for a in store.alerts()] == [51]


def test_the_collector_notices_a_new_list(tmp_path, listed, monkeypatch):
    monkeypatch.setattr("hearthglyph.bench.collect._LOOK_AGAIN", 0.1)
    (tmp_path / "box.log").write_text("", encoding="utf-8")
    with LogStore(tmp_path / "logs.db") as store:
        store.add([at(0, "request")])
        running = Running(tmp_path, files=[tmp_path / "box.log"], rules=())
        running.until(lambda: running.collector.watching)
        listed("203.0.113.9")
        running.until(store.alerts)
        running.stop()
        assert [a.rule for a in store.alerts()] == ["An address on a list: mine"]


# --------------------------------------------------------------- the command and the screen
def test_from_the_command_line(tmp_path, capsys, monkeypatch):
    path = tmp_path / "friends.txt"
    path.write_text("203.0.113.9 # Bo's old oven\n", encoding="utf-8")
    assert main(["detect", "--add-list", str(path), "--list-level", "high"]) == 0
    assert "friends: 1 address, from today" in capsys.readouterr().out
    assert main(["detect", "--known-bad"]) == 0
    out = capsys.readouterr().out
    assert "friends      high" in out and "drop         not fetched" in out and "needs a key from abuse.ch" in out
    assert main(["detect", "--known-bad", "--format", "json"]) == 0 and json.loads(capsys.readouterr().out)[0]["counts"]["address"] == 1
    assert main(["detect", "--look-up", "203.0.113.9"]) == 0 and "Bo's old oven" in capsys.readouterr().out
    assert main(["detect", "--look-up", "203.0.113.8", "--format", "json"]) == 1 and json.loads(capsys.readouterr().out) == []
    log = tmp_path / "auth.log"
    log.write_text("Dec 30 09:15:22 box sshd[8]: Failed password for ana from 203.0.113.9 port 40022 ssh2\n", encoding="utf-8")
    assert main(["detect", str(log), "--rules", "known"]) == 0
    assert "Kept out: an address on a list: friends" in (out := capsys.readouterr().out) and "address is on the list “friends”: Bo's old oven" in out
    monkeypatch.setattr(knownbad, "_download", lambda url: b"203.0.113.77\n")
    assert main(["detect", "--fetch-list", "attackers", "--fetch-list", "nowhere"]) == 1
    said = capsys.readouterr()
    assert "blocklist.de: 1 address" in said.out and "no list called nowhere" in said.err
    assert main(["detect", "--update-lists"]) == 0
    said = capsys.readouterr()
    assert "less than an hour ago" in said.err and "friends" in said.out
    assert main(["detect", "--forget-list", "friends"]) == 0 and [x.name for x in bad_lists()] == ["attackers"]


@pytest.mark.parametrize("args, why", [(["--known-bad", "--alerts"], "go by themselves"), (["--list-level", "high"], "goes with --add-list"), (["--new-list-key"], "--fetch-list"),
                                       (["--forget-list", "x"], "no list called"), (["--update-lists"], "no lists to update"), (["--look-up", "oven"], "isn't an address"),
                                       (["--known-bad", "--format", "csv"], "text or json"), (["--fetch-list", "malware"], "needs a key")])
def test_what_the_command_refuses(args, why, capsys):
    with pytest.raises(SystemExit):
        main(["detect", *args])
    assert why in capsys.readouterr().err


def test_a_list_that_goes_while_others_are_read(listed, monkeypatch):
    """Another window takes a list away just after this one saw that it's there, or opened it."""
    listed("worse.example", name="aa")
    listed("bad.example", name="bb")
    whole = bad_lists()
    real = knownbad._open

    def late(path):
        if path.stem == "aa":
            path.unlink(missing_ok=True)
        return real(path)
    monkeypatch.setattr(knownbad, "_open", late)
    problems = []
    assert [x.name for x in bad_lists()] == ["bb"] == [x.name for x in bad_lists(problems)] and not problems
    assert [x.name for x in {r.bad.name: r.bad for r in bad_rules(whole, problems=problems)}.values()] == ["bb"] and not problems
    assert look_up("worse.example", whole) == [] and len(look_up("bad.example", whole)) == 1
    listed("worse.example", name="aa")
    with pytest.raises(BadListError, match="no list called aa"):
        knownbad._the("aa")


def test_a_list_that_is_being_read_can_be_replaced(listed, monkeypatch):
    """Windows refuses that for the moment that another program has it open."""
    listed("worse.example", name="aa")
    from hearthglyph.term import store
    real, tries = store.os.replace, []

    def busy(src, dst):
        tries.append(dst)
        if len(tries) < 3:
            raise PermissionError(13, "Access is denied")
        real(src, dst)
    monkeypatch.setattr(store, "RETRY_REPLACE", True)
    monkeypatch.setattr(store.os, "replace", busy)
    listed("bad.example", name="aa")
    assert len(tries) == 3 and len(look_up("bad.example")) == 1
    gone, tries[:] = type(knownbad._folder()).unlink, []

    def held(path, missing_ok=False):
        if path.suffix == ".list":
            tries.append(path)
            if len(tries) < 3:
                raise PermissionError(13, "Access is denied")
        gone(path, missing_ok)
    monkeypatch.setattr(type(knownbad._folder()), "unlink", held)
    remove_bad_list("aa")
    assert len(tries) == 3 and bad_lists() == []


def settled(app, ready):
    assert app.wait_until(ready)
    return app.step()


def test_the_screen(tmp_path, listed):
    asked = []

    def fetch(name, key):
        asked.append((name, key))
        return fetch_bad_list(name, get=lambda url: b"bad.example\n" if name != "malware" else b"ioc_value,confidence_level\n203.0.113.9,100\n", key=key)
    listed("worse.example", name="aa")
    app = App(BadListsScene(fetch), headless=(150, 40))
    text = settled(app, lambda: app.scene.lists)
    assert "1 list here" in text and "not fetched" in text and "1 name, from today" in text
    app.feed("end", "up", "up", "enter")                               # phishing
    text = settled(app, lambda: len(app.scene.lists) == 2 and not app.scene.busy)
    assert asked == [("phishing", "")] and "CERT Polska's warning list: 1 name" in text
    app.scene.at = app.scene.names.index("malware")
    app.feed("enter")
    assert "needs a key" in app.step()
    app.feed(*KEY, "enter")
    settled(app, lambda: isinstance(app.scene, BadListsScene) and len(app.scene.lists) == 3)
    assert asked[-1] == ("malware", KEY) and service_key("abuse.ch") == KEY and KEY not in app.step()
    app.feed("l")
    app.step()
    app.feed(*"www.bad.example", "enter")
    settled(app, lambda: "bad.example is on the list" in app.step())
    app.feed("enter")
    app.step()
    app.scene.at = 0
    app.feed("D", "enter")
    settled(app, lambda: [x.name for x in bad_lists()] == ["malware", "phishing"])
    app = App(DetectScene(detect_events([], [])), headless=(150, 30))
    app.step()
    app.feed("L")
    assert "Known bad: 2 lists here" in app.step()
