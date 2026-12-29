"""Saved scans: there and back, files that are wrong, what's new since an earlier one, reports, and the screens."""
import csv
import io
import json
import re
from dataclasses import replace

import pytest
from test_scan import PretendWire, screen

from hearthglyph.bench import scanfile
from hearthglyph.bench.checks import Finding
from hearthglyph.bench.ports import PortResult
from hearthglyph.bench.portscan import DevicePorts
from hearthglyph.bench.scan import Host, Scan
from hearthglyph.bench.scan_ui import ChangesScene, ScanScene
from hearthglyph.bench.scanfile import ScanFileError, compare, load_scan, read_scan, remember, save_scan, scan_html, scan_json
from hearthglyph.bench.services import Certificate, Product, Service
from hearthglyph.bench.weaknesses import Report, Weakness
from hearthglyph.errors import StorageError
from hearthglyph.term import App

DAY = 86400.0
BAD = "<script>alert(1)</script>"


def weak(*cves, version="7.4", **more):
    return Report(Product("OpenSSH", version, cpe="openbsd:openssh"), "2026-12-28",
                  [Weakness(c, 7.5, "N", "Does harm.", fixed="9.0", **more) for c in cves])


def on(port, product="", version="", weaknesses=None, checks=None, proto="tcp"):
    found = Service("ssh", [Product(product, version, cpe="openbsd:openssh")]) if product else None
    return PortResult(port, "open", 1.25, proto=proto, found=found, weak=weaknesses, checks=checks)


def host(address, *results, mac="", name="", closed=(), silent=(), ports=True, **more):
    h = Host(address, mac, {"ping"}, {"dns": name} if name else {}, **more)
    if ports:
        h.checked = DevicePorts(address, sorted(results, key=lambda r: (r.proto, r.port)), {("tcp", p) for p in closed}, {("tcp", p) for p in silent})
    return h


def scan(*hosts, day=1, ports="22,80,443", **more):
    return Scan(254, day * DAY, 3.5, {h.address: h for h in hosts}, [], True, ports, "192.168.1.1-192.168.1.254", **more)


def texts(before, now, new=True):
    return [c.text for c in compare(before, now).changes if c.new == new]


FAULT = Finding("telnet", "Logins sent unencrypted", "high", "It takes logins", "It matters.", "Use SSH.")
NAS = "00:11:22:33:44:55"
PHONE = "02:11:22:33:44:55"


# ---------------------------------------------------------------------- there and back
def test_there_and_back(tmp_path):
    r = PortResult(443, "open", 2.0, "hi", found=Service("https", [Product("nginx", "1.2", "Ubuntu", "f5:nginx")], "Títle", "said", "nas", "Linux", Certificate("nas", "me", ["a"], -3, "TLSv1.3"), "x"),
                   weak=[replace(weak("CVE-2024-0001", exploited="2024-05-01", ransomware=True, why="only with x"), maker="Ubuntu", look="apt")], checks=[FAULT])
    s = scan(host("192.168.1.5", r, on(53, proto="udp"), mac=NAS, name="nas", closed=[22, 80], router=True, model="Box", software="Linux", kinds={"printer"}), host("192.168.1.9", ports=False, quiet=True),
             checks=["telnet"])
    s.notes = ["a note"]
    path = save_scan(s, tmp_path / "a.json")
    got = load_scan(path)
    assert got.to_dict() == s.to_dict() and got.hosts["192.168.1.5"].checked.closed == {("tcp", 22), ("tcp", 80)}
    report = got.hosts["192.168.1.5"].checked.open[0].weak[0]
    assert report.advice == r.weak[0].advice and "Ubuntu" in report.advice
    assert compare(s, got).changes == [] and scan_json(got) == scan_json(s)
    assert read_scan(json.dumps(s.to_dict())).to_dict() == s.to_dict()                  # as --format json printed it


def good():
    return json.loads(scan_json(scan(host("192.168.1.5", on(22, "OpenSSH", "7.4", [weak("CVE-2024-0001")], [FAULT]), closed=[80]))))


def put(data, path, value):
    *way, last = path
    for k in way:
        data = data[k]
    data[last] = value


P = ["hosts", 0, "port_scan"]


@pytest.mark.parametrize("path, value, problem", [
    (["hearthglyph"], "game", "isn't a saved scan"), (["hosts"], {}, "isn't a saved scan"), (["format"], 2, "newer hearthglyph"), (["hosts", 0], 5, "should be an object"),
    (["hosts", 0, "address"], "nas", "isn't an address"), (["hosts", 0, "address"], "192.168.1.5\n", None), (["hosts", 0, "mac"], 5, "mac should be text"), (["hosts", 0, "ms"], "x", "ms should be a number"),
    (["hosts", 0, "ms"], float("inf"), "too big"), (["hosts", 0, "ports"], ["x"], "list of port numbers"), (["hosts", 0, "quiet"], 1, "true or false"), (["hosts", 0, "how"], [1], "list of texts"),
    ([*P, "open", 0, "port"], 0, "port is from 1"), ([*P, "open", 0, "port"], True, "port should be a number"), ([*P, "open", 0, "proto"], "sctp", "tcp or udp"), ([*P, "closed_ports"], "1-99999", "closed_ports"),
    ([*P, "open", 0, "checks", 0, "severity"], "awful", "severity 'awful'"), ([*P, "open", 0, "weaknesses", 0, "found", 0, "cve"], 'x" onclick=', "isn't a number like"),
    ([*P, "open", 0, "weaknesses", 0, "found", 0, "score"], 11, "0 to 10"), (["started"], 1e300, "isn't a time"), (["targets"], "everything", "isn't an address"), (["ports"], "x", "ports")])
def test_files_that_are_wrong(path, value, problem):
    data = good()
    put(data, path, value)
    if problem is None:
        problem = "isn't an address"
    with pytest.raises(ScanFileError, match=re.escape(problem)):
        read_scan(json.dumps(data), "a.json")


def test_files_that_cant_be_read(tmp_path):
    with pytest.raises(StorageError):
        load_scan(tmp_path / "gone.json")
    for data in (b"", b"{", b"[]", b"\xff\xfe\0", b"[" * 100_000, b"5"):
        (tmp_path / "a.json").write_bytes(data)
        with pytest.raises(ScanFileError):
            load_scan(tmp_path / "a.json")
    twice = good()
    twice["hosts"] *= 2
    with pytest.raises(ScanFileError, match="there twice"):
        read_scan(json.dumps(twice))
    with pytest.raises(ScanFileError, match=r"should end in \.json"):
        save_scan(scan(), tmp_path / "a.txt")


def test_a_file_cant_style_the_screen():
    data = good()
    data["hosts"][0]["names"] = {"dns": "\x1b[31mred\x07"}
    data["notes"] = ["\x1b]0;x\x07"]
    got = read_scan(json.dumps(data))
    assert "\x1b" not in got.hosts["192.168.1.5"].name + got.notes[0] and "\x07" not in got.notes[0]


# ---------------------------------------------------------------------- what's new
def test_nothing_new():
    s = scan(host("192.168.1.5", on(22, "OpenSSH", "7.4", [weak("CVE-2024-0001")], [FAULT]), mac=NAS))
    found = compare(s, replace(s, started=2 * DAY))
    assert found.changes == [] and found.text.startswith("nothing new since 1970-01-0")


def test_a_new_device():
    old, tv = host("192.168.1.5", mac=NAS), host("192.168.1.7", on(22, "OpenSSH", "7.4", [weak("CVE-2024-0001")], [FAULT]), mac="00:11:22:00:00:01", name="tv", model="TV")
    assert texts(scan(old), scan(old, tv)) == ["a new device: TV", "port 22 is open: OpenSSH 7.4, 1 published weakness, 1 serious, Logins sent unencrypted (high)"]
    assert "may be one you know" in texts(scan(old), scan(old, host("192.168.1.8", mac=PHONE)))[0]
    assert texts(scan(old), scan(old, replace(tv, quiet=True))) == []                     # only remembered
    elsewhere = replace(scan(old), targets="192.168.1.1-192.168.1.6")
    found = compare(elsewhere, scan(old, tv))
    assert not found.changes and found.notes == ["1 device at addresses that weren't scanned last time"]


def test_the_same_device_elsewhere():
    a = scan(host("192.168.1.5", on(22), mac=NAS, name="nas"), host("192.168.1.6", mac=PHONE, name="phone"))
    b = scan(host("192.168.1.50", on(22), mac=NAS, name="nas"), host("192.168.1.60", mac="06:00:00:00:00:01", name="phone"))
    assert texts(a, b) == [] and texts(a, b, new=False) == ["was at 192.168.1.5", "was at 192.168.1.6"]
    swapped = scan(host("192.168.1.6", on(22), mac=NAS), host("192.168.1.5", mac="00:00:00:00:00:09"))
    assert [(c.address, c.new) for c in compare(a, swapped).changes][:2] == [("192.168.1.5", True), ("192.168.1.6", False)]


def test_gone_and_back():
    a, nas = scan(host("192.168.1.5", mac=NAS), host("192.168.1.6", on(80), mac=PHONE, name="phone")), host("192.168.1.5", mac=NAS)
    b = scan(nas, day=2)
    assert texts(a, b, new=False) == ["doesn't answer now"] and texts(a, replace(b, finished=False), new=False) == []
    assert texts(a, replace(b, targets="192.168.1.5"), new=False) == []
    kept = remember(a, b)
    assert kept.hosts["192.168.1.6"].quiet and kept.started == 2 * DAY and "192.168.1.6" not in b.hosts
    assert compare(kept, scan(nas, day=3)).changes == []                                   # said once
    assert compare(kept, scan(*a.hosts.values(), day=4)).changes == []                      # and it isn't new when it's back


def test_ports():
    a = scan(host("192.168.1.5", on(22), closed=[80], silent=[443]))
    b = scan(host("192.168.1.5", on(80), on(443), on(8080), closed=[22]))
    assert texts(a, b) == ["port 80 is open now: usually http", "port 443 is open now: usually https"]
    assert texts(a, b, new=False) == ["port 22 isn't open any more"] and compare(a, b).notes == ["open ports that weren't tried last time: 8080"]
    assert compare(scan(host("192.168.1.5", ports=False)), b).notes == ["1 device whose ports weren't tried last time"]
    untried = scan(host("192.168.1.5", closed=[80]))
    assert texts(a, untried, new=False) == []                                              # 22 wasn't tried, so it isn't gone
    udp = scan(host("192.168.1.5", on(53, proto="udp"), closed=[1]))
    udp_quiet = scan(host("192.168.1.5", closed=[1]))
    udp_quiet.hosts["192.168.1.5"].checked.silent = {("udp", 53)}
    assert compare(udp, udp_quiet).changes == []


def test_programs():
    def ssh(name, version):
        return scan(host("192.168.1.5", on(22, name, version)))
    assert texts(ssh("OpenSSH", "7.4"), ssh("OpenSSH", "9.6p1"), new=False) == ["port 22: OpenSSH went from 7.4 to 9.6p1"]
    assert texts(ssh("OpenSSH", "9.6p1"), ssh("OpenSSH", "7.4")) == ["port 22: OpenSSH went back from 9.6p1 to 7.4"]
    assert texts(ssh("OpenSSH", "7.4"), ssh("Dropbear", "2022.83")) == ["port 22 is now Dropbear 2022.83, not OpenSSH 7.4"]
    assert compare(ssh("OpenSSH", "7.4"), ssh("", "")).changes == []


def test_weaknesses():
    def has(*reports):
        return scan(host("192.168.1.5", on(22, "OpenSSH", "7.4", list(reports))))
    one, two = has(weak("CVE-2024-0001")), has(weak("CVE-2024-0001", "CVE-2025-0002"))
    assert texts(one, two) == ["port 22: 1 more published weakness in OpenSSH 7.4: CVE-2025-0002"]
    assert texts(two, one, new=False) == ["port 22: 1 published weakness no longer applies to OpenSSH 7.4"]
    used = has(weak("CVE-2024-0001", exploited="2026-12-01"))
    assert texts(one, used) == ["port 22: attackers are now known to use CVE-2024-0001 in OpenSSH 7.4"]
    maybe = has(weak("CVE-2024-0001", sure="unsure"))
    assert texts(has(weak()), maybe) == [] and "may or may not apply" in texts(has(weak()), maybe, new=False)[0]
    assert texts(scan(host("192.168.1.5", on(22, "OpenSSH", "7.4"))), two) == []            # it wasn't looked up then


def test_checks():
    def seen(checks, *done):
        return scan(host("192.168.1.5", on(23, checks=checks)), checks=list(done))
    assert texts(seen([], "telnet"), seen([FAULT], "telnet")) == ["port 23: Logins sent unencrypted. It takes logins"]
    assert texts(seen([FAULT], "telnet"), seen([], "telnet"), new=False) == ["port 23: no longer seen: Logins sent unencrypted"]
    assert texts(seen([FAULT], "telnet"), seen([], "other"), new=False) == []
    for before in (seen([], "other"), seen(None)):
        assert compare(before, seen([FAULT], "telnet")).notes == ["seen by checks that weren't done last time: telnet"]


# ---------------------------------------------------------------------- reports
def test_the_report(tmp_path):
    r = on(22, "OpenSSH", "7.4", [weak("CVE-2024-0001", exploited="2024-05-01")], [FAULT])
    s = scan(host("192.168.1.5", r, mac=NAS, name="nas"), host("192.168.1.9", on(80), name=BAD, model=BAD), checks=["telnet"])
    s.notes = [BAD]
    page = scan_html(s, compare(scan(host("192.168.1.5", mac=NAS, closed=[22])), s))
    assert "<script" not in page and "&lt;script&gt;" in page and "default-src 'none'" in page
    for text in ("Look at these first", "What's new", "Logins sent unencrypted", "Use SSH.", "https://nvd.nist.gov/vuln/detail/CVE-2024-0001", "Used by attackers since 2024-05-01",
                 "not endorsed or certified by the NVD", "1 check of what's open", 'href="#d192.168.1.5"', 'id="d192.168.1.5"', "2 devices among 254 addresses"):
        assert text in page, text
    assert page.index("Logins sent unencrypted") < page.index("<h2>Devices")
    for tag in ("section", "table", "ul", "details", "div", "h2", "p", "strong", "span", "a"):
        assert len(re.findall(rf"<{tag}[ >]", page)) == page.count(f"</{tag}>"), tag
    assert "isn't proof that everything is safe" in scan_html(scan(host("192.168.1.5", on(80))))
    assert "Look at these first" not in scan_html(scan(host("192.168.1.5", ports=False), ports=""))
    assert save_scan(s, tmp_path / "r.HTML").read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_the_table(tmp_path):
    s = scan(host("192.168.1.5", on(22, "=1+1", "7.4", [weak("CVE-2024-0001")], [FAULT]), name="@nas"))
    rows = list(csv.DictReader(io.StringIO(save_scan(s, tmp_path / "a.csv").read_text(encoding="utf-8"))))
    assert rows[0]["name"] == "'@nas" and rows[0]["product"] == "'=1+1" and rows[0]["weaknesses"] == "1" and rows[0]["checks"] == "telnet"
    assert next(csv.DictReader(io.StringIO(scanfile.scan_csv(replace(s, ports="")))))["how"] == "ping"


# ---------------------------------------------------------------------- on screen
def saved(tmp_path, name, *hosts, **more):
    return save_scan(scan(*hosts, **more), tmp_path / name)


def test_a_saved_scan_on_screen(tmp_path):
    a = scan(host("192.168.1.5", closed=[22], mac=NAS, name="nas"))
    b = scan(host("192.168.1.5", on(22, "OpenSSH", "7.4", [weak("CVE-2024-0001")], [FAULT]), mac=NAS, name="nas"), day=2, checks=["telnet"])
    sc = ScanScene(networks=lambda: [], opened=b, before=a)
    app = App(sc, headless=(140, 30))
    app.step()
    shot = app.step()
    assert "1 device among 254 addresses" in shot and "nas" in shot and "; 1 new (n)" in shot and "● New: port 22" in shot
    app.feed("n")
    shot = app.step()
    assert isinstance(app.scene, ChangesScene) and "1 new thing to look at since 1970-01-0" in shot and "is open now" in shot
    app.feed("ctrl+y", "escape")
    app.step()
    app.feed("enter")
    assert "OpenSSH 7.4" in app.step()
    app.feed("escape", "ctrl+s")
    assert "scan-1970-01-0" in app.step()
    app.feed("escape")
    path = tmp_path / "mine.html"
    app.feed("ctrl+s", "end", "ctrl+u", *str(path), "enter")
    app.step()
    assert "saved mine.html" in app.step() and "What's new" in path.read_text(encoding="utf-8")
    app.feed("ctrl+s", "end", "ctrl+u", *str(path), "enter")
    assert "is there already" in app.step()


def test_opening_and_comparing_on_screen(tmp_path, monkeypatch):
    saved(tmp_path, "monday.json", host("192.168.1.5", closed=[22]))
    (tmp_path / "bad.json").write_text("{}", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    sc = ScanScene(networks=lambda: [])
    app = App(sc, headless=(120, 30))
    app.step()
    app.feed("ctrl+o")
    assert "Open a saved scan" in app.step()
    app.feed(*"bad", "enter")
    app.step()
    assert "isn't a saved scan" in app.step() and sc.scan is None
    app.feed("ctrl+o", *"monday", "enter")
    app.step()
    assert "1 device among 254" in app.step() and sc.scan is not None
    sc.show(scan(host("192.168.1.5", on(22)), day=3))
    app.feed("n")
    assert "since which scan" in app.step()
    app.feed(*"monday", "enter")
    app.step()
    assert "1 new thing to look at" in app.step() and isinstance(app.scene, ChangesScene)
    app.feed("e")
    app.step()


def test_a_repeated_scan_points_out_whats_new():
    wire = PretendWire()
    sc, app, made = screen(["192.168.1.1-60"], wire=wire, before=None, repeat=5)
    assert app.wait_until(lambda: sc._timer is not None and not sc.busy, 10)
    assert "again at" in app.step() and sc.news == [] and len(made) == 1
    gone = next(iter(a for a in sc.before.hosts if not sc.before.hosts[a].quiet and not sc.before.hosts[a].router))
    sc.before = replace(sc.before, hosts={a: h for a, h in sc.before.hosts.items() if a != gone})
    sc._wait_no_more()
    sc._repeat()
    assert app.wait_until(lambda: len(made) == 2 and sc._timer is not None and not sc.busy, 10)
    assert [c.address for _, c in sc.news if c.kind == "device"] == [gone] and "1 new thing: n shows it" in app.step()
    app.feed("n")
    assert "1 new thing so far" in app.step()
    app.feed("escape", "e")
    assert "Minutes between scans" in app.step()
    app.feed("end", "ctrl+u", "x", "enter")
    assert "a number of minutes" in app.step()
    app.feed("end", "ctrl+u", "0", "enter")
    app.step()
    assert sc.repeat == 0 and sc._timer is None and "again at" not in app.step()


@pytest.mark.parametrize("size", [(30, 8), (60, 12), (200, 50)])
def test_whats_new_fits(size):
    a, b = scan(host("192.168.1.5", closed=[22])), scan(host("192.168.1.5", on(22), on(99)), day=2)
    for news in ((), [(DAY, c) for c in compare(a, b).new]):
        app = App(ChangesScene(compare(a, b), news), headless=size)
        app.step()
        app.feed("ctrl+y", "end")
        app.step()


# ---------------------------------------------------------------------- from the command line
def test_the_command_line(capsys, monkeypatch, tmp_path):
    from test_portscan import PretendDialler
    from test_services import pretend

    from hearthglyph.__main__ import main
    from hearthglyph.bench import portscan, services
    from hearthglyph.bench import scan as scanning
    monkeypatch.setattr(scanning, "Wire", lambda *a, **kw: PretendWire())
    monkeypatch.setattr(portscan, "Dialler", lambda timeout: PretendDialler())
    monkeypatch.setattr(services, "identify", pretend)
    path = tmp_path / "last.json"
    args = ["scan", "192.168.1.1", "--pace", "1000", "--ports", "23,80", "--format", "text"]
    main([*args, "--since", str(path), "--save", str(path)])
    got = capsys.readouterr()
    assert "it will be there to compare with next time" in got.err and "saved " in got.err and path.exists() and "since" not in got.out
    data = json.loads(path.read_text(encoding="utf-8"))
    was = data["hosts"][0]["port_scan"]
    was["open"], was["closed_ports"] = [p for p in was["open"] if p["port"] != 80], "80"
    path.write_text(json.dumps(data), encoding="utf-8")
    main([*args, "--since", str(path), "--save", str(tmp_path / "r.html")])
    out = capsys.readouterr().out
    assert "1 new thing to look at since " in out and "  ● 192.168.1.1" in out and "What's new" in (tmp_path / "r.html").read_text(encoding="utf-8")
    main([*args[:-1], "json", "--save", str(tmp_path / "b.json")])
    assert read_scan(capsys.readouterr().out).ports == "23,80"
    main(["scan", "--open", str(tmp_path / "b.json"), "--since", str(path), "--format", "text"])
    out = capsys.readouterr().out
    assert "b.json: 1 device" in out and "1 new thing to look at" in out
    main([*args, "--repeat", "0.0001", "--rounds", "3"])
    out = capsys.readouterr().out
    assert out.count("  nothing new") == 2
    main([*args[:-1], "json", "--repeat", "0.0001", "--rounds", "2"])
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["changes"] == []
    for wrong, problem in ((["--open", str(tmp_path / "gone.json")], "couldn't read"), (["192.168.1.1", "--open", str(path)], "nothing to scan"), ([*args[1:], "--save", "a.txt"], "ends in .json"),
                           ([*args[1:], "--repeat", "-1"], "more than 0"), ([*args[1:], "--since", str(tmp_path / "gone.json")], "couldn't read")):
        with pytest.raises(SystemExit):
            main(["scan", *wrong])
        assert problem in capsys.readouterr().err
