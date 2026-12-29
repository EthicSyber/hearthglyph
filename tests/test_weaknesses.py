"""Published weaknesses: comparing versions, careful wording, the list itself, fetching a newer one, and the screens."""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest
from test_portscan import PretendDialler

from hearthglyph.bench import weaknesses
from hearthglyph.bench.ports import PortResult
from hearthglyph.bench.portscan import DevicePorts
from hearthglyph.bench.scan import Host
from hearthglyph.bench.scan_ui import DeviceScene, port_prober
from hearthglyph.bench.services import Product, Service, load_book
from hearthglyph.bench.weaknesses import (WeaknessError, WeaknessList, compare_versions, fetch_weaknesses, fixes_quietly, in_range,
                                          load_weaknesses)
from hearthglyph.bench.weaknesses_ui import LatestList, WeaknessScene
from hearthglyph.errors import StorageError
from hearthglyph.term import App

ROWS = [
    ["CVE-2021-0001", "2.4.49|2.4.50", 7.5, "N", "Reads any file.", "", ""],
    ["CVE-2022-0002", ">=2.4.0 <2.4.53", 9.8, "N", "Runs anything.", "", ""],
    ["CVE-2023-0003", "<=2.4.55", 5.0, "L", "Shows too much.", "", ""],
    ["CVE-2023-0004", "<2.4.60", 9.0, "I", "Windows only.", "microsoft windows", ""],
    ["CVE-2023-0005", "<2.4.60", None, "", "With a module.", "mod thing", ""],
    ["CVE-2023-0006", "<2.4.60", 3.0, "U", "Argued about.", "", "disputed"],
    ["CVE-2003-0007", "*", 5.0, "N", "Old.", "", ""],
    ["CVE-2023-0008", ">=2.2.0 <2.2.9", 5.0, "N", "Another branch.", "", ""],
]


def a_list(date="2026-12-29", rows=ROWS, **more):
    return {"format": 1, "date": date, "products": {"apache:http_server": rows}, "exploited": {"CVE-2021-0001": "2021-11-03!"}, **more}


def web(version="2.4.49", system=""):
    return Product("Apache", version, system, "apache:http_server")


# ---------------------------------------------------------------------- versions
@pytest.mark.parametrize("low, high", [
    ("1.0.1", "1.0.1e"), ("1.0.1e", "1.0.1g"), ("1.0.2zg", "1.1.0"), ("9.6", "9.6p1"), ("9.6p1", "9.6p2"), ("9.6p1", "9.8"), ("2.4.9", "2.4.10"),
    ("2.0rc1", "2.0"), ("2.0-beta2", "2.0-rc1"), ("3.15.0a6", "3.15.0"), ("0.94.14rc21", "0.94.14"), ("1.3.9", "1.3.9b"), ("2.0alpha", "2.0"),
    ("2022.83", "2025.88"), ("9", "10")])
def test_which_is_later(low, high):
    assert compare_versions(low, high) < 0 < compare_versions(high, low) and compare_versions(low, low) == 0


def test_the_same_version():
    assert compare_versions("2.0", "2.0.0") == compare_versions("v1.2", "1.2") == compare_versions("8.0RC1", "8.0-rc1") == 0
    assert compare_versions("", "1") < 0


@pytest.mark.parametrize("version, text, there", [
    ("2.4.49", "2.4.49", True), ("2.4.50", "2.4.49", False), ("2.4.10", ">=2.4.0 <2.4.51", True), ("2.4.51", ">=2.4.0 <2.4.51", False),
    ("9.6p1", "<=9.6", True), ("9.8p1", "<9.8", False), ("4.3p1", "<4.3p2", True), ("4.3p2", "<4.3p2", False), ("1", "*", True),
    ("2.4", "<2.4.51", None), ("2.4", "<=2.4.51", None), ("2.4", "2.4.49", None), ("2.4", ">=2.4.0 <2.4.51", None), ("2.4", "<2.5.1", True),
    ("2.4", ">=2.5.1", False), ("2.4", "<2.4.0", False), ("2.5", ">2.4", True)])
def test_ranges(version, text, there):
    assert in_range(version, text) is there


def test_who_fixes_quietly():
    assert [fixes_quietly(s) for s in ("Ubuntu-3ubuntu13.5", "1+deb12u1", "Raspbian-10+deb10u2", "Red Hat Enterprise Linux", "CentOS")] == [
        "Ubuntu", "Debian", "Raspberry Pi OS", "Red Hat", "CentOS, Rocky or Alma Linux"]
    assert [fixes_quietly(s) for s in ("", "Windows", "FreeBSD", "maria~deb12", "1+0~20240101.1+debian12~1.sury")] == [""] * 5


# ---------------------------------------------------------------------- looking up
def test_likely_and_unsure():
    r = WeaknessList(a_list()).look_up(web())
    assert [(w.cve[-4:], w.sure) for w in r.found] == [("0001", "likely"), ("0002", "likely"), ("0003", "likely"), ("0004", "unsure"),
                                                       ("0007", "unsure"), ("0006", "unsure"), ("0005", "unsure")]
    first = r.found[0]
    assert (first.exploited, first.ransomware, first.severity, first.last, first.fixed) == ("2021-11-03", True, "high", "2.4.50", "")
    assert {w.cve[-1]: w.why for w in r.found if w.why} == {
        "4": "only together with microsoft windows", "5": "only together with mod thing", "6": "its maker disputes that it's a weakness",
        "7": "the list doesn't say which versions have it"}
    assert r.text == "3 published weaknesses, 2 serious, 1 used by attackers, and 4 that may not apply" and r.update_to == "something later than 2.4.55"
    assert r.advice.startswith("Update to something later than 2.4.55.") and json.loads(json.dumps(r.to_dict()))["found"][0]["ransomware"]
    assert r.found[-1].severity == "not scored"


def test_a_linux_maker_may_have_fixed_it():
    known = WeaknessList(a_list())
    r = known.look_up(web(system="Ubuntu"))
    assert r.found and not r.likely and "CVE-2023-0004" not in [w.cve for w in r.found]      # that one is only on Windows
    assert r.text == "6 possible weaknesses, 2 serious, 1 used by attackers" and "apt list --upgradable" in r.advice and "ubuntu.com" in r.page
    r = known.look_up(web(), "Debian")
    assert r.maker == "Debian" and "that computer seems to run Debian" in r.found[0].why
    r = known.look_up(web(system="Windows"))
    assert "CVE-2023-0004" in [w.cve for w in r.likely] and r.update_to == "2.4.60 or later"


def test_nothing_is_ever_called_safe():
    known = WeaknessList(a_list(rows=ROWS[:3]))
    r = known.look_up(web("2.4.99"))
    assert not r.found and r.text == "nothing in the list of 2026-12-29" and r.advice == "That isn't proof that it's safe."
    assert "doesn't give its version" in known.look_up(web("")).text and "not in the list" in known.look_up(Product("X", "1", cpe="a:b")).text
    r = known.look_up(web("2.4"))
    assert r.found and not r.likely and "It can't be told from here" in r.advice


def test_the_tools_that_come_with_it():
    known = load_weaknesses()
    r = known.look_up(Product("OpenSSH", "7.4", cpe="openbsd:openssh"))
    sure = {w.cve: w.sure for w in r.found}
    assert sure["CVE-2018-15473"] == "likely" and sure["CVE-2023-38408"] == sure["CVE-2018-20685"] == "unsure"      # sshd; ssh-agent, scp
    assert "in a tool that comes with it" in next(w.why for w in r.found if w.cve == "CVE-2023-38408")
    r = known.look_up(Product("Dropbear", "2022.83", cpe="dropbear_ssh_project:dropbear_ssh"))
    assert {w.cve: w.sure for w in r.found}["CVE-2025-47203"] == "unsure"


def test_a_device_as_a_whole():
    def on(port, *products):
        return PortResult(port, "open", found=Service("http", list(products)))
    ssh, bare, none, odd = on(22, Product("OpenSSH", "9.6p1", "Ubuntu-3", "openbsd:openssh")), on(80, web()), on(81), on(82, Product("Odd", "1"))
    unasked = PortResult(53, "open", proto="udp")
    WeaknessList(a_list()).check([ssh, bare, none, odd, unasked])
    assert bare.weak[0].maker == "Ubuntu"                                        # what SSH said counts for the web server too
    assert none.weak is None and odd.weak == [] and unasked.weak is None and "weaknesses" in bare.to_dict() and "weaknesses" not in none.to_dict()


def test_named():
    known, names = load_weaknesses(), load_book().products
    for text, want in [("apache 2.4.49", ("Apache", "2.4.49", "")), ("OpenSSH_9.6p1".replace("_", " ") + " Ubuntu-3", ("OpenSSH", "9.6p1", "Ubuntu-3")),
                       ("nginx/1.24.0 (Ubuntu)", ("nginx", "1.24.0", "Ubuntu")), ("Home Assistant 2024.1", ("Home Assistant", "2024.1", "")), ("php", ("PHP", "", ""))]:
        p = known.named(text, names)
        assert (p.name, p.version, p.system) == want
    with pytest.raises(WeaknessError, match="no product called 'kettle'"):
        known.named("kettle 1", names)


# ---------------------------------------------------------------------- the list that comes with it
def test_the_list_that_comes_with_it():
    known = load_weaknesses()
    assert len(known) > 5000 and set(known.products) == {cpe for _, cpe in load_book().products}
    data = json.loads(Path(weaknesses.__file__).with_name("weaknesses.json").read_text(encoding="utf-8"))
    said = " ".join(data["notice"])
    assert weaknesses.NOTICE in said and "MITRE hereby grants" in said and "Copyright" in said
    path = known.look_up(web("2.4.49"))
    assert {"CVE-2021-41773", "CVE-2021-42013"} <= {w.cve for w in path.exploited} and not known.look_up(web("2.4.48")).found[0].cve == "CVE-2021-41773"
    heart = known.look_up(Product("OpenSSL", "1.0.1e", cpe="openssl:openssl"))
    assert next(w for w in heart.found if w.cve == "CVE-2014-0160").fixed == "1.0.1g"
    assert "CVE-2014-0160" not in [w.cve for w in known.look_up(Product("OpenSSL", "1.0.1g", cpe="openssl:openssl")).found]
    for rows in known.products.values():                                        # every range can be read
        for row in rows:
            assert row[1] == "*" or all(limits and all(v[0].isdigit() for _, v in limits) for limits in map(weaknesses._limits, row[1].split("|"))), row


@pytest.mark.parametrize("data", [[], {}, a_list(date="soon"), a_list(date="2026-13-40"), a_list(rows=[["CVE-1", "*", 1, "N", "", "", ""]]), a_list(rows=[ROWS[0][:5]]),
                                  a_list(rows=5), a_list(rows=[["CVE-2021-0001", "*", True, "N", "", "", ""]]), {**a_list(), "exploited": {"x": 1}}])
def test_lists_that_are_wrong(data):
    with pytest.raises(WeaknessError, match="isn't a list of weaknesses"):
        WeaknessList(data)


def test_its_age():
    known = WeaknessList(a_list(date="2026-12-01"))
    assert known.age(dt.date(2026, 12, 29)) == 28 and known.age(dt.date(2026, 1, 1)) == 0
    today = dt.date.today()
    assert "today's" in WeaknessList(a_list(date=today.isoformat())).text
    assert "31 days old: hearthglyph scan --update" in WeaknessList(a_list(date=(today - dt.timedelta(31)).isoformat())).text


def test_fetching(tmp_path):
    asked = []

    def get(url, data=json.dumps(a_list(date="2999-01-01")).encode()):
        asked.append(url)
        return data
    new = fetch_weaknesses(get=get)
    assert new.date == "2999-01-01" == load_weaknesses().date and asked == [weaknesses.LIST_URL]
    assert fetch_weaknesses(get=lambda url: json.dumps(a_list(date="2020-01-01")).encode()).date == "2999-01-01"     # never an older one
    for bad in (b"<html>", b"{}", b"\xff\xfe", b"[" * 100_000):
        with pytest.raises(WeaknessError):
            fetch_weaknesses(get=lambda url, bad=bad: bad)

    def broken(url):
        raise OSError("no network")
    with pytest.raises(WeaknessError, match="no network"):
        fetch_weaknesses(get=broken)
    with pytest.raises(WeaknessError, match="https"):
        fetch_weaknesses("http://example.com/list.json", get=get)
    weaknesses._fetched().write_text("{", encoding="utf-8")                       # damaged: the one that came with it is used
    assert load_weaknesses().date < "2999"
    with pytest.raises(StorageError):
        load_weaknesses(tmp_path / "gone.json")
    with pytest.raises(WeaknessError, match="valid JSON"):
        load_weaknesses(weaknesses._fetched())


# ---------------------------------------------------------------------- the script that makes it
def the_script():
    sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
    try:
        import make_weaknesses
    finally:
        sys.path.pop(0)
    return make_weaknesses


def test_reading_records():
    make = the_script()
    made = make.from_maker
    assert made({"versions": [{"version": "0", "lessThan": "10.7", "status": "affected"}]}) == ["<10.7"]
    assert made({"versions": [{"version": ">= 6.0, < 6.7", "status": "affected"}, {"version": "8.4.0-8.4.13", "status": "affected"},
                              {"version": "26.10", "status": "affected"}, {"version": "n/a", "status": "affected"}, {"version": "1", "status": "unaffected"}]}) == [
        ">=6.0 <6.7", ">=8.4.0 <=8.4.13", "26.10"]
    assert made({"versions": [{"version": "8.2.0", "lessThan": "8.2.*", "status": "affected"}, {"version": "7.x", "status": "affected"}]}) == [">=8.2.0 <8.3", ">=7 <8"]
    assert made({"defaultStatus": "affected", "versions": [{"version": "8.4.6", "status": "unaffected"}, {"version": "8.2.9", "status": "unaffected"}]}) == [
        "<8.2.9", ">=8.4 <8.4.6"]

    def match(criteria, **limits):
        return {"vulnerable": True, "criteria": "cpe:2.3:a:" + criteria, **limits}
    windows = {"vulnerable": False, "criteria": "cpe:2.3:o:microsoft:windows:-:*:*:*:*:*:*:*"}
    record = {"id": "CVE-2024-1234", "vulnStatus": "Analyzed", "cveTags": [{"tags": ["disputed"]}],
              "descriptions": [{"lang": "es", "value": "No"}, {"lang": "en", "value": "Issue summary: A long one. " + "word " * 60}],
              "metrics": {"cvssMetricV31": [{"type": "Primary", "cvssData": {"baseScore": 8.1, "vectorString": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H"}}]},
              "configurations": [{"operator": "AND", "nodes": [{"cpeMatch": [match("openbsd:openssh:*:*:*:*:*:*:*:*", versionEndExcluding="9.8")]}, {"cpeMatch": [windows]}]},
                                 {"nodes": [{"cpeMatch": [match("openbsd:openssh:9.8:p1:*:*:*:*:*:*"), match("someone:else:1:*:*:*:*:*:*:*")]}]}]}
    rows = make.rows_of(record, {"openbsd:openssh"})["openbsd:openssh"]
    assert [(r[1], r[2], r[3], r[5], r[6]) for r in rows] == [("<9.8", 8.1, "L", "windows", "disputed"), ("9.8p1", 8.1, "L", "", "disputed")]
    assert rows[0][4].endswith("…") and len(rows[0][4]) <= make.LONGEST + 1
    assert make.rows_of({**record, "vulnStatus": "Rejected"}, {"openbsd:openssh"}) == {}


def test_a_new_list_that_lost_much_is_kept_out():
    make = the_script()
    before = json.dumps(a_list(rows=ROWS * 20))
    assert make.shrunk(before, before) == "" and make.shrunk(before, json.dumps(a_list(rows=ROWS * 21))) == ""
    assert "far fewer for apache:http_server" in make.shrunk(before, json.dumps(a_list(rows=ROWS)))


# ---------------------------------------------------------------------- on screen
def pretend(address, port, turn, book=None):
    turn()
    return Service("http", [web(), Product("OpenSSL", "1.0.1e", cpe="openssl:openssl")] if port == 80 else [Product("Thing", "1")])


def test_on_a_device(monkeypatch):
    from hearthglyph.bench import services
    monkeypatch.setattr(services, "identify", pretend)
    known = WeaknessList({**a_list(), "products": {"apache:http_server": ROWS, "openssl:openssl": ROWS[:1]}})
    prober = port_prober(None, known)
    scene = DeviceScene(Host("192.168.1.5"), "23,80", prober=lambda *a, **kw: prober(*a, dialler=PretendDialler(), **{**kw, "pace": 1000}))
    app = App(scene, headless=(120, 30))
    assert app.wait_until(lambda: scene.probe is not None and scene.probe.finished, 10)
    app.step()
    app.feed("w")
    assert "nothing to look up" in app.step()
    app.feed("end")
    shot = app.step()
    assert "3, 1 used" in shot and "Apache: 3 published weaknesses, 2 serious, 1 used by attackers" in shot and "w lists them" in shot
    app.feed("w")
    shot = app.step()
    assert isinstance(app.scene, WeaknessScene)
    assert "Apache 2.4.49" in shot and "since 2021" in shot and "for ransomware too" in shot and "Update to something later than 2.4.55" in shot
    assert "not endorsed or certified by the NVD" in shot
    app.feed("end")
    assert "It can't be told from here: only together with mod thing" in app.step()
    app.feed("l")
    shot = app.step()
    assert "Likely ones" in shot and "CVE-2023-0005" not in shot
    app.feed("escape")
    assert "Open ports" in app.step()


@pytest.mark.parametrize("size", [(40, 12), (60, 16), (80, 24), (200, 50)])
def test_the_list_fits(size):
    known = WeaknessList(a_list())
    app = App(WeaknessScene([known.look_up(web()), known.look_up(web(system="Ubuntu"))]), headless=size)
    assert "Apache" in app.step()
    app.feed("tab")
    assert "(2 of 2)" in app.step()
    app.feed("ctrl+y")
    app.step()


def test_fetching_the_latest_on_screen(monkeypatch):
    from hearthglyph.bench import services
    monkeypatch.setattr(services, "identify", pretend)
    today = dt.date.today()
    lists = [WeaknessList(a_list(date=str(today), rows=ROWS[:1])), WeaknessError("couldn't fetch the list: no network")]

    def fetch():
        got = lists.pop(0) if len(lists) > 1 else lists[0]
        if isinstance(got, Exception):
            raise got
        return got
    latest = LatestList(WeaknessList(a_list(date=str(today - dt.timedelta(45)))), fetch)
    prober = port_prober(None, latest)
    scene = DeviceScene(Host("192.168.1.5"), "80", latest=latest, prober=lambda *a, **kw: prober(*a, dialler=PretendDialler(), **{**kw, "pace": 1000}))
    app = App(scene, headless=(130, 30))
    assert app.wait_until(lambda: scene.probe is not None and scene.probe.finished, 10)
    app.step()
    shot = app.step()
    assert "45 days old: u gets the latest" in shot and "3, 1 used" in shot
    app.feed("w")
    assert "3 published weaknesses" in app.step() and "u gets the latest" in app.step()
    app.feed("u")
    assert app.wait_until(lambda: latest.updates == 1, 5)
    shot = app.step()
    assert "1 published weakness" in shot and "today's" in shot and "CVE-2023-0003" not in shot and "get the latest list" in shot
    app.feed("escape")
    app.step()
    assert "1, 1 used" in app.step()
    app.feed("u")
    assert app.wait_until(lambda: "no network" in app.step(), 5) and not latest.busy and latest.updates == 1
    lists[:] = [latest.known]
    app.feed("f5")
    assert app.wait_until(lambda: "you have the latest" in app.step(), 5)


def test_the_first_screen_says_how_old_it_is():
    from test_scan import screen
    scene, app, _ = screen([])
    assert app.wait_until(lambda: "F5 gets the latest" in app.step(), 10)
    scene.latest._known = WeaknessList(a_list(date="2020-01-01"))
    assert "list of 2020-01-01" in app.step()


# ---------------------------------------------------------------------- from the command line
def test_the_command_line(capsys, monkeypatch):
    from hearthglyph.__main__ import main
    assert main(["scan", "--look-up", "apache 2.4.49"]) in (0, None)
    out = capsys.readouterr().out
    assert "used by attackers: " in out and "CVE-2021-41773" in out and weaknesses.NOTICE in out
    main(["scan", "--look-up", "apache 2.4.49 Ubuntu", "--format", "json"])
    assert json.loads(capsys.readouterr().out)["maker"] == "Ubuntu"
    with pytest.raises(SystemExit):
        main(["scan", "--look-up", "kettle 1"])
    assert "no product called 'kettle'" in capsys.readouterr().err
    monkeypatch.setattr(weaknesses, "_download", lambda url: json.dumps(a_list(date="2999-01-01")).encode())
    main(["scan", "--update"])
    assert "8 published weaknesses, list of 2999-01-01" in capsys.readouterr().out
    main(["scan", "--update"])
    assert "you had the latest" in capsys.readouterr().out
    main(["scan", "--update", "--look-up", "apache 2.4.49", "--format", "json"])
    got = capsys.readouterr()
    assert "you had the latest" in got.err and json.loads(got.out)["product"]


def test_a_scan_from_the_command_line(capsys, monkeypatch):
    from test_scan import PretendWire

    from hearthglyph.__main__ import main
    from hearthglyph.bench import portscan, scan, services
    monkeypatch.setattr(scan, "Wire", lambda *a, **kw: PretendWire())
    monkeypatch.setattr(portscan, "Dialler", lambda timeout: PretendDialler())
    monkeypatch.setattr(services, "identify", pretend)
    main(["scan", "192.168.1.1", "--ports", "80", "--pace", "1000", "--format", "text"])
    out = capsys.readouterr().out
    assert "⚠ Apache 2.4.49: " in out and "⚠ OpenSSL 1.0.1e: " in out and "no match isn't proof that it's safe" in out and out.count("Update to ") == 2 and "  CVE-2014-0160 " not in out
    main(["scan", "192.168.1.1", "--ports", "80", "--pace", "1000", "--format", "text", "--weaknesses"])
    assert "  CVE-2014-0160 " in capsys.readouterr().out
    main(["scan", "192.168.1.1", "--ports", "80", "--pace", "1000", "--format", "csv"])
    head, row = capsys.readouterr().out.splitlines()[:2]
    assert head.endswith("ms,weaknesses,maybe,used by attackers,update to,checks") and "CVE-2021-41773" in row


def test_devices_without_any():
    assert DevicePorts("10.0.0.1").to_dict()["open"] == []
