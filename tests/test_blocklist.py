"""Lists of addresses to block. Nothing is fetched here: the lists are made up."""
import datetime
import ipaddress
import os
import re

import pytest

from hearthglyph.bench.allowed import Here, decide, parse_connection
from hearthglyph.bench.blocklist import KNOWN, _shorter, fetch_list, own_networks, read_list
from hearthglyph.bench.firewall import FirewallError, parse_nft, parse_pf, read_file
from hearthglyph.bench.rulefile import compare, parse_rules, translate

TOP = "default in block\ndefault out allow\n"
JSON = '{"cidr":"5.6.0.0/16","sblid":"SBL1","rir":"x"}\n{"cidr":"5.7.0.0/16","sblid":"SBL2"}\n{"type":"metadata","timestamp":1,"copyright":"theirs"}\n'
SIX = '{"cidr":"2a0f:1::/32","sblid":"SBL3"}\n{"type":"metadata"}\n'


def rules(folder, text, lines, own=()):
    (folder / "bad.txt").write_text(lines, encoding="utf-8")
    return parse_rules(TOP + 'bad = list "bad.txt"\n' + text, folder, own)


@pytest.mark.parametrize("text, got", [
    ("# a comment\n5.6.7.8\n\n; another\n5.6.8.0/24 ; SBL1\n", ("5.6.7.8", "5.6.8.0/24")),
    (JSON, ("5.6.0.0/15",)),                                           # joined where they meet
    ("first_seen,ip,port\n2026-12-30 10:00:00,5.6.7.8,443\n\"2026-12-30\",\"5.6.7.10\",443\n", ("5.6.7.8", "5.6.7.10")),
    ("5.6.7.0-5.6.7.255\n5.6.9.1 - 5.6.9.2\n", ("5.6.7.0/24", "5.6.9.1", "5.6.9.2")),
    ("\ufeff5.6.7.9/24\r\n2a0f:1::1\r\n5.6.7.1", ("5.6.7.0/24", "2a0f:1::1"))])
def test_reading_a_list(text, got):
    assert read_list(text).addresses == got


@pytest.mark.parametrize("text", ["", "# nothing\n", "<html>\n<body>\nno\n5.6.7.8\n", "kiln.example\n", "{\n}\n"])
def test_what_isnt_a_list(text):
    with pytest.raises(FirewallError, match="isn't a list of addresses"):
        read_list(text)


def test_it_never_blocks_your_own_network():
    own = [ipaddress.ip_network("203.0.112.0/22"), ipaddress.ip_network("9.9.9.9/32"), ipaddress.ip_network("2a0f:2::/64")]
    unsafe = ["192.168.1.7", "10.0.0.0/8", "172.16.5.0/24", "127.0.0.1", "0.0.0.0/0", "::/0", "fe80::/10", "224.0.0.251", "100.64.1.0/24", "192.0.0.0/8", "128.0.0.0/2",
              "203.0.113.5", "9.9.9.0/24", "2a0f:2::5", "2000::/3", "192.167.255.0-192.168.0.5"]
    got = read_list("\n".join([*unsafe, "5.6.7.8"]), own, "bad.txt")
    assert got.addresses == ("5.6.7.8",) and [a for a, _ in got.left_out] == unsafe
    assert "Left out, since it isn't safe to block: 192.168.1.7, a private network;" in got.text and "and 13 more" in got.text
    assert all(hasattr(n, "overlaps") for n in own_networks())


def test_fetching(monkeypatch):
    asked = []

    def get(url):
        asked.append(url)
        return (SIX if "v6" in url else JSON).encode()
    text = fetch_list("drop", get, datetime.date(2026, 12, 20))
    assert asked == list(KNOWN["drop"].urls) and "The Spamhaus Project" in text and text.count('"copyright":"theirs"') == 1
    got = read_list(text, name="drop.txt")
    assert got.addresses == ("5.6.0.0/15", "2a0f:1::/32") and got.fetched == "2026-12-20" and got.age(datetime.date(2026, 12, 30)) == 10
    assert read_list("5.6.7.8").age() is None
    assert "from https://kiln.example/list" in fetch_list("https://kiln.example/list", lambda url: b"5.6.7.8\n")

    def broken(url):
        raise OSError("no route")
    for what, how in (("nothing", get), ("http://kiln.example/x", get), ("https://kiln.example/x\n# fetched", get), ("drop", broken), ("drop", lambda url: b"<html>"),
                      ("drop", lambda url: b"5.6.7.8\n" * 3_000_000)):
        with pytest.raises(FirewallError):
            fetch_list(what, how)


def test_using_a_list_in_a_rule_file(tmp_path):
    f = rules(tmp_path, 'allow in tcp 80\nblock in from bad, 7.7.7.7 as "bad ones"\nrefuse out tcp to bad\n', "5.6.7.0/24\n2a0f:1::/32\n10.0.0.1\n")
    here = Here((ipaddress.ip_network("192.168.1.0/24"),))
    asked = {"in tcp 80 from 5.6.7.8": False, "in tcp 80 from 7.7.7.7": False, "in tcp 80 from 5.6.8.1": True, "in tcp 80 from 2a0f:1::5": False, "in tcp 80 from 10.0.0.1": True,
             "out tcp 443 to 5.6.7.8": False, "out tcp 443 to 2a0f:1::5": False, "out udp 443 to 5.6.7.8": True, "out tcp 443 to 1.1.1.1": True}
    walls = {s: f.firewall(s) for s in ("windows", "mac", "linux")}
    linux, mac = translate(f, "linux", []), translate(f, "mac", [])
    walls["nft"] = parse_nft(linux.parts[0][1].split("\n", 2)[2])
    pf = mac.parts[0][1].replace("\\\n", "")
    table = re.search(r"table <list_bad> \{ (.*?) \}\n", pf)
    walls["pf"] = parse_pf(pf.replace(table[0], ""), "Status: Enabled")
    walls["pf"].sets["list_bad"] = tuple(table[1].split(", "))
    for name, wall in walls.items():
        for question, passes in asked.items():
            assert (decide(wall, parse_connection(question), here).verdict == "allow") == passes, (name, question)
    assert any("Left out" in n and "10.0.0.1" in n for n in linux.notes)
    found, _ = compare(f, [parse_nft("")], here, "linux")
    assert "coming in TCP from 5.6.7.1 to port" in " ".join(d.text for d in found)


def test_a_long_list_on_windows(tmp_path):
    f = rules(tmp_path, "block in from bad\nblock in from bad to bad", "\n".join(f"5.{n // 256}.{n % 256}.1" for n in range(1000)))
    got = translate(f, "windows")
    lines = [x for x in got.parts[0][1].splitlines() if x.startswith("New-")]
    assert len(lines) == 3 and "(3 of 3)" in lines[2] and sum(x.count("'5.") for x in lines) == 1000 and max(map(len, lines)) < 12000
    assert len(got.left_out) == 1 and "one list in a rule" in got.left_out[0][1]
    f = rules(tmp_path, "block in from bad", "\n".join(f"5.{n // 256}.{n % 256}.1" for n in range(10_001)))
    assert "gets slow" in translate(f, "windows").left_out[0][1] and not translate(f, "linux", []).left_out


def test_lists_that_have_only_some(tmp_path):
    f = rules(tmp_path, "block in from bad to 10.0.0.1\nblock in from bad to 2a0f:9::1", "5.6.7.8")
    assert [why for _, why in translate(f, "linux", []).left_out] == ["its addresses are IPv4 on one side and IPv6 on the other, so it never fits"]
    f = rules(tmp_path, "block in from bad", "10.0.0.1")
    for system in ("windows", "mac", "linux"):
        assert "nothing in the list bad" in translate(f, system, []).left_out[0][1]
    f = rules(tmp_path, "block in from bad", "# fetched 2020-01-01 from https://kiln.example/\n5.6.7.8")
    assert any("lists like it change every day" in n for n in translate(f, "linux", []).notes)


@pytest.mark.parametrize("line, fault", [('other = list "none.txt"', "can't read"), ('bad = list "bad.txt"', "given already"), ('a-b = list "bad.txt"', "can't be a list's name"),
                                         ('other = list "bad.txt", 1.2.3.4', "a list is one file"), ("allow in tcp bad", "isn't a port"), ("other = bad, 80", "all addresses or all ports")])
def test_faults(tmp_path, line, fault):
    with pytest.raises(FirewallError, match=fault):
        rules(tmp_path, line + "\n", "5.6.7.8")


def test_long_lists_are_cut_to_read():
    many = ", ".join(f"5.6.{n}.0/24" for n in range(40))
    assert _shorter(f"a {{ {many} }} b") == "a { 5.6.0.0/24, 5.6.1.0/24, 5.6.2.0/24, … and 37 more } b"
    ports = "{ " + ", ".join(map(str, range(40))) + " }"
    assert _shorter(ports) == ports


def test_the_command(tmp_path, capsys, monkeypatch):
    from hearthglyph.__main__ import main
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("hearthglyph.bench.blocklist._download", lambda url: (SIX if "v6" in url else JSON).encode())
    assert main(["firewall", "--fetch", "drop"]) == 0
    said = capsys.readouterr().out
    assert "2 networks from drop.txt" in said and "Spamhaus" in said and 'bad = list "drop.txt"' in said
    assert main(["firewall", "--fetch", "drop"]) == 0 and "less than an hour ago" in capsys.readouterr().out
    os.utime("drop.txt", (1, 1))
    assert main(["firewall", "--fetch", "drop"]) == 0 and "To use it" in capsys.readouterr().out
    (tmp_path / "mine.txt").write_text("my own notes\n", encoding="utf-8")
    for wrong in (["--fetch", "https://kiln.example/x"], ["--fetch", "nothing"], ["--fetch", "drop", "--out", "mine.txt"], ["--fetch", "drop", "--audit"]):
        with pytest.raises(SystemExit):
            main(["firewall", *wrong])
    assert (tmp_path / "mine.txt").read_text(encoding="utf-8") == "my own notes\n"
    (tmp_path / "sub").mkdir()                                         # the list is found next to the rule file, wherever you are
    (tmp_path / "home.rules").write_text(TOP + 'bad = list "drop.txt"\nblock in from bad\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path / "sub")
    path = os.path.join("..", "home.rules")
    assert main(["firewall", path, "--allowed", "in tcp 80 from 5.6.7.8"]) == 1
    assert read_file(path)[0].sets["bad"] == ("5.6.0.0/15", "2a0f:1::/32")
    assert main(["firewall", path, "--for", "windows"]) == 0 and "'5.6.0.0/15','2a0f:1::/32'" in capsys.readouterr().out
