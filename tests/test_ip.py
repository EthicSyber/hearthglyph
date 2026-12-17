"""The ip workbench: reading addresses, networks and ranges, what they are, cutting and joining
them, lists, the screens and the command line."""
from __future__ import annotations

import ipaddress
import json

import pytest

from hearthglyph.bench.ip import (MAX_LIST, IpError, analyse, describe_address, describe_network, find_addresses,
                                  kind_of, load_lists, merge, on_lists, parse, report, split, summarize)
from hearthglyph.term import App, Store

N = ipaddress.ip_network
A = ipaddress.ip_address


# ------------------------------------------------------------------ parsing
@pytest.mark.parametrize("text, kind, address, network", [
    ("10.1.2.3", "address", "10.1.2.3", None),
    ("10.0.0.0/8", "network", None, "10.0.0.0/8"),
    ("10.1.2.3/24", "network", "10.1.2.3", "10.1.2.0/24"),
    ("10.1.2.3/255.255.255.0", "network", "10.1.2.3", "10.1.2.0/24"),
    ("10.1.2.3 255.255.240.0", "network", "10.1.2.3", "10.1.0.0/20"),
    ("10.0.0.0 0.0.0.255", "network", None, "10.0.0.0/24"),            # a wildcard mask
    ("10.0.0.7/32", "network", "10.0.0.7", "10.0.0.7/32"),
    ("2001:db8::/48", "network", None, "2001:db8::/48"),
    ("[::1]", "address", "::1", None),
    ("fe80::1%en0", "address", "fe80::1", None),
    ("10[.]0[.]0[.]1", "address", "10.0.0.1", None),
])
def test_reading_addresses_and_networks(text, kind, address, network):
    q = parse(text)
    assert q.kind == kind and (str(q.address) if q.address else None) == address
    assert (str(q.network) if q.network else None) == network


def test_ranges_and_disguises():
    q = parse("10.0.0.20 - 5")
    assert (q.kind, str(q.start), str(q.end)) == ("range", "10.0.0.5", "10.0.0.20")
    q = parse("10.0.0.1 to 10.0.1.0")
    assert str(q.end) == "10.0.1.0"
    for disguised in ("3232235777", "0xC0A80101", "0300.0250.1.1", "192.168.257"):
        q = parse(disguised)
        assert q.disguised and str(q.address) in ("192.168.1.1", "192.168.1.1")
    assert not parse("192.168.1.1").disguised


@pytest.mark.parametrize("text, problem", [
    ("", "nothing to look at"),
    ("hello", "isn't an IP address"),
    ("10.0.0.1/33", "too long"),
    ("10.0.0.1/255.0.255.0", "ones must all come first"),
    ("10.0.0.1/ffff::", "the mask ffff:: is IPv6"),
    ("10.0.0.1-::1", "IPv4 to IPv6"),
    ("10.0.0.0/8/9", "isn't an address, a network or a range"),
])
def test_bad_input_is_explained(text, problem):
    with pytest.raises(IpError, match=problem):
        parse(text)


# ------------------------------------------------------------- what it is
@pytest.mark.parametrize("addr, kind", [
    ("8.8.8.8", "public"), ("10.9.8.7", "private"), ("172.31.0.1", "private"), ("172.32.0.1", "public"),
    ("100.64.0.1", "shared"), ("127.0.0.1", "loopback"), ("169.254.1.1", "link-local"),
    ("192.0.2.5", "documentation"), ("198.18.0.1", "benchmarking"), ("224.0.0.251", "multicast"),
    ("255.255.255.255", "broadcast"), ("240.0.0.1", "reserved"), ("0.0.0.0", "unspecified"),
    ("::1", "loopback"), ("fd12::1", "private"), ("fe80::1", "link-local"), ("2001:db8::1", "documentation"),
    ("2002::1", "6to4"), ("2606:4700::1111", "public"),
])
def test_kinds_of_address(addr, kind):
    assert kind_of(A(addr))[0] == kind


def test_the_most_specific_kind_wins_and_mapped_addresses_say_what_they_carry():
    assert "metadata" in kind_of(A("169.254.169.254"))[1]
    k, note = kind_of(A("::ffff:10.0.0.1"))
    assert k == "private" and "10.0.0.1" in note
    assert kind_of(N("10.1.0.0/16"))[0] == "private" and kind_of(N("8.0.0.0/7"))[0] == "public"


def test_describing_an_address():
    d = describe_address("192.168.1.10")
    assert d["integer"] == 3232235786 and d["hex"] == "0xc0a8010a" and d["class"] == "C"
    assert d["binary"] == "11000000.10101000.00000001.00001010" and d["reverse"] == "10.1.168.192.in-addr.arpa"
    v6 = describe_address("2002:c000:0204::1")
    assert v6["ipv4_inside"] == {"how": "6to4", "address": "192.0.2.4"} and v6["full"].startswith("2002:c000:0204")
    assert describe_address("64:ff9b::808:808")["ipv4_inside"]["address"] == "8.8.8.8"


def test_describing_a_network():
    d = describe_network("192.168.10.64/26", "192.168.10.77")
    assert (d["first"], d["last"], d["usable"], d["broadcast"]) == ("192.168.10.65", "192.168.10.126", 62,
                                                                     "192.168.10.127")
    assert (d["netmask"], d["wildcard"], d["role"]) == ("255.255.255.192", "0.0.0.63", "host 13 of 62")
    assert (d["previous"], d["next"], d["parent"]) == ("192.168.10.0/26", "192.168.10.128/26", "192.168.10.0/25")
    assert describe_network("10.0.0.0/24", "10.0.0.0")["role"].startswith("the network's own")
    assert describe_network("10.0.0.0/24", "10.0.0.255")["role"].startswith("the broadcast")
    assert describe_network("10.0.0.0/31")["usable"] == 2 and describe_network("10.0.0.0/31")["broadcast"] is None
    edge = describe_network("255.255.255.0/24")
    assert edge["next"] is None and describe_network("0.0.0.0/24")["previous"] is None
    with pytest.raises(IpError, match="isn't in"):
        describe_network("10.0.0.0/24", "10.0.1.1")


# ------------------------------------------------------------ cutting up
def test_splitting():
    subs, total = split("10.0.0.0/22", prefix=24)
    assert [str(s) for s in subs] == ["10.0.0.0/24", "10.0.1.0/24", "10.0.2.0/24", "10.0.3.0/24"] and total == 4
    subs, total = split("10.0.0.0/24", count=5)
    assert total == 8 and subs[0].prefixlen == 27
    subs, total = split("10.0.0.0/8", prefix=30)
    assert total == 2 ** 22 and len(subs) == MAX_LIST
    with pytest.raises(IpError, match="bigger than"):
        split("10.0.0.0/24", prefix=16)
    with pytest.raises(IpError, match="too long"):
        split("10.0.0.0/24", prefix=33)


def test_summarizing_and_merging():
    assert [str(n) for n in summarize("10.0.0.5", "10.0.0.20")] == \
        ["10.0.0.5/32", "10.0.0.6/31", "10.0.0.8/29", "10.0.0.16/30", "10.0.0.20/32"]
    assert summarize("10.0.0.255", "10.0.0.0") == [N("10.0.0.0/24")]
    got = merge(["10.0.0.0/25", "10.0.0.128/25", "10.0.1.0-10.0.1.255", "10.9.9.9", "::1", A("10.9.9.8")])
    assert [str(n) for n in got] == ["10.0.0.0/23", "10.9.9.8/31", "::1/128"]


# ------------------------------------------------------------------ lists
def test_lists(tmp_path):
    (tmp_path / "office.txt").write_text("# the office\n10.20.0.0/16\n10.30.0.1 - 10.30.0.9  # printers\n", "utf-8")
    (tmp_path / "more.json").write_text(json.dumps({"vpn": ["10.99.0.0/24"], "bad actors": ["203.0.113.7"]}), "utf-8")
    lists = load_lists(tmp_path / "office.txt", tmp_path / "more.json")
    assert set(lists) == {"office", "vpn", "bad actors"} and len(lists["office"]) == 5      # the range in blocks
    assert on_lists("10.20.5.5", lists) == [("office", "10.20.0.0/16")]
    assert on_lists("10.30.0.8", lists) == [("office", "10.30.0.8/31")]
    assert on_lists("10.20.1.0/24", lists) == [("office", "10.20.0.0/16")]
    assert on_lists("10.0.0.0/8", lists) == [] and on_lists("2001:db8::1", lists) == []
    (tmp_path / "broken.txt").write_text("10.0.0.0/8\nnot an address\n", "utf-8")
    with pytest.raises(IpError, match="broken.txt, line 2"):
        load_lists(tmp_path / "broken.txt")
    (tmp_path / "wrong.json").write_text('["10.0.0.0/8"]', "utf-8")
    with pytest.raises(IpError, match="a JSON file of lists"):
        load_lists(tmp_path / "wrong.json")
    from hearthglyph.errors import StorageError
    with pytest.raises(StorageError):
        load_lists(tmp_path / "missing.txt")


def test_finding_addresses_in_text():
    text = "from 10.0.0.1 to 8.8.8.8, again 10[.]0[.]0[.]1; v6 2001:db8::5; not 1.2.3.4.5, 999.1.1.1 or 10:30:00"
    assert find_addresses(text) == [(A("10.0.0.1"), 2), (A("8.8.8.8"), 1), (A("2001:db8::5"), 1)]


def test_analyse_and_report():
    lists = {"office": [N("192.168.10.0/24")]}
    f = analyse("192.168.10.77/26", lists, prefix=28)
    assert f["address"]["kind"] == "private" and f["network"]["usable"] == 62
    assert f["subnets"] == {"total": 4, "prefix": 28, "listed": ["192.168.10.64/28", "192.168.10.80/28",
                                                                  "192.168.10.96/28", "192.168.10.112/28"]}
    assert f["lists"] == [{"list": "office", "entry": "192.168.10.0/24"}]
    text = report(f)
    assert "host 13 of 62" in text and "4 subnets of /28" in text and "On office (in 192.168.10.0/24)" in text
    assert "disguised form" in report(analyse("0xC0A80101"))
    r = analyse("10.0.0.5-20")["range"]
    assert r["addresses"] == 16 and len(r["blocks"]) == 5
    with pytest.raises(IpError, match="only a network can be split"):
        analyse("10.0.0.1", prefix=24)
    assert "On none of your lists." in report(analyse("8.8.8.8", lists))


# ---------------------------------------------------------------- screens
def _ip_scene(query="", lists=None, tmp_path=None):
    from hearthglyph.bench.ip_ui import IpScene
    store = Store("hearthglyph-test", folder=tmp_path) if tmp_path is not None else None
    sc = IpScene(query, lists if lists is not None else {}, store)
    app = App(sc, headless=(110, 32))
    app.step()
    return app, sc


def test_the_screen_works_it_out_as_you_type():
    app, sc = _ip_scene()
    assert "nothing is looked up" in app.step()
    app.feed(*"10.0.0.0/22")
    shot = app.step()
    assert "1,022" in shot and "22 network bits, 10 host bits" in shot and "4 subnets of /24" in shot
    app.feed("backspace", "backspace", "x")
    assert "'x' isn't a prefix length or a netmask" in app.step()


def test_going_into_subnets_and_back():
    app, sc = _ip_scene("10.0.0.0/22")
    app.feed("pagedown")                                   # smaller subnets: /25
    assert "8 subnets of /25" in app.step()
    app.feed("down", "down", "enter")
    app.step()
    assert sc.input.value == "10.0.1.0/25" and "126" in app.step()
    app.feed("ctrl+z")
    app.step()
    assert sc.input.value == "10.0.0.0/22"
    app.feed("pageup", "pageup", "pageup")                 # can't be bigger than the network itself
    app.step()
    assert sc.sub_prefix == 23


def test_lists_on_the_screen(tmp_path):
    lists = {"office": [N("192.168.10.0/24")], "vpn": [N("10.99.0.0/24")]}
    app, sc = _ip_scene("192.168.10.77/26", lists)
    shot = app.step()
    assert "on office" in shot
    app.feed("tab")
    shot = app.step()
    assert "in 192.168.10.0/24" in shot and "vpn" in shot
    (tmp_path / "printers.txt").write_text("192.168.10.70-192.168.10.80\n", "utf-8")
    from hearthglyph.bench.ip_ui import save_lists, saved_lists
    store = Store("hearthglyph-test", folder=tmp_path)
    save_lists(lists | load_lists(tmp_path / "printers.txt"), store)
    again = saved_lists(store)
    assert set(again) == {"office", "vpn", "printers"} and N("192.168.10.70/31") in again["printers"]


def test_the_list_of_addresses_in_a_file():
    from hearthglyph.bench.ip_ui import IpListScene, IpScene
    sc = IpListScene("10.0.0.1 8.8.8.8 10.0.0.1 192.168.10.5", "log", {"office": [N("192.168.10.0/24")]})
    app = App(sc, headless=(100, 20))
    app.step()
    shot = app.step()
    assert "10.0.0.1" in shot and "public" in shot and "office" in shot
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, IpScene) and app.scene.input.value == "10.0.0.1"


# ----------------------------------------------------------- command line
def test_the_command_line(capsys, tmp_path):
    from hearthglyph.__main__ import main
    assert main(["ip", "192.168.10.77/26"]) == 0
    assert "host 13 of 62" in capsys.readouterr().out
    assert main(["ip", "10.0.0.0/22", "--subnets", "/24", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["subnets"]["total"] == 4
    assert main(["ip", "10.0.0.0/24", "--count", "3"]) == 0
    assert "4 subnets of /26" in capsys.readouterr().out
    assert main(["ip", "10.0.0.0/25", "10.0.0.128/25", "--merge"]) == 0
    assert capsys.readouterr().out.strip() == "10.0.0.0/24"
    (tmp_path / "office.txt").write_text("10.20.0.0/16\n", "utf-8")
    assert main(["ip", "10.20.3.4", "--lists", str(tmp_path / "office.txt")]) == 0
    assert "On office" in capsys.readouterr().out
    log = tmp_path / "access.log"
    log.write_text("10.20.3.4 - GET /\n8.8.8.8 - GET /\n10.20.3.4 - POST /login\n", "utf-8")
    assert main(["ip", str(log), "--lists", str(tmp_path / "office.txt"), "--format", "csv"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "address,count,kind,lists" and out[1] == "10.20.3.4,2,private,office"
    with pytest.raises(SystemExit):
        main(["ip", "not-an-address"])
    assert "isn't an IP address" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["ip", "10.0.0.0/8", "--subnets", "big"])
