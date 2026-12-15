"""The data viewers: a faster Table, CSV/JSON loading, JsonView, LogViewer, follow_file and HexView."""
from __future__ import annotations

import json
import os
import random
import time

import pytest

from hearthglyph.errors import HearthTypeError, HearthValueError, StorageError
from hearthglyph.term import App, HexView, JsonView, LogViewer, Scene, Table, follow_file, read_csv, read_records, \
    table_for
from hearthglyph.term.widgets.viewers import CHUNK, columns_for, level_of, load_json


class Show(Scene):
    """Draws one widget over the whole screen."""

    def __init__(self, widget):
        self.w = widget
        widget.focused = True

    def handle(self, ev):
        return self.w.handle(ev)

    def draw(self, s):
        self.w.draw(s)


def rows(n=1000, seed=1):
    rng = random.Random(seed)
    return [{"id": i, "host": f"10.0.{i % 7}.{i % 31}", "status": rng.choice([200, 301, 404, 500]),
             "bytes": rng.randint(0, 99999)} for i in range(n)]


# ------------------------------------------------------------------ the table, faster
def test_appending_to_a_sorted_table_keeps_it_sorted():
    t = Table(["id", "bytes"], rows(300))
    t.sort_by("bytes")
    extra = rows(150, seed=9)
    for r in extra:
        r["id"] += 10_000
        t.append(r)
    assert [r["bytes"] for r in t.view] == sorted(r["bytes"] for r in t.view)
    t.sort_by("bytes")                                   # reverse
    t.append({"id": -1, "bytes": 50_000})
    assert [r["bytes"] for r in t.view] == sorted((r["bytes"] for r in t.view), reverse=True)
    # ties keep their arrival order, like a stable sort
    t2 = Table(["k", "n"], [{"k": 1, "n": "a"}, {"k": 2, "n": "b"}])
    t2.sort_by("k")
    t2.append({"k": 1, "n": "c"})
    assert [r["n"] for r in t2.view] == ["a", "c", "b"]
    t2.sort_by("k")
    t2.append({"k": 1, "n": "d"})
    assert [r["n"] for r in t2.view] == ["b", "a", "c", "d"]


def test_appending_keeps_the_selection_and_respects_the_filter():
    t = Table(["id", "host", "status"], rows(200))
    t.sort_by("id")
    t.index = 50
    chosen = t.current
    t.append({"id": -5, "host": "x", "status": 200})     # lands before the selection
    assert t.current is chosen and t.view[0]["id"] == -5
    t.filter("404")
    before = len(t.view)
    t.append({"id": 999, "host": "y", "status": 200})    # filtered out
    t.append({"id": 998, "host": "z", "status": 404})    # kept
    assert len(t.view) == before + 1 and all("404" in str(r["status"]) for r in t.view)
    t.filter("")
    assert len(t.view) == 203


def test_filter_narrows_and_widens_correctly():
    data = rows(2000)
    t = Table(["id", "host", "status", "bytes"], data)

    def expect(needle):
        return [r for r in data if needle in "\x00".join(str(r[k]) for k in ("id", "host", "status", "bytes"))]
    for needle in ("4", "40", "404", "40", "4", ""):
        t.filter(needle)
        assert t.view == expect(needle)
    t.filter("40", fn=lambda r: r["bytes"] > 50_000)
    assert t.view == [r for r in expect("40") if r["bytes"] > 50_000]
    t.filter("404", fn=lambda r: r["bytes"] > 50_000)
    assert t.view == [r for r in expect("404") if r["bytes"] > 50_000]


def test_extend_and_mixed_types_fall_back():
    t = Table(["v"], [{"v": 3}, {"v": 1}])
    t.sort_by("v")
    t.extend([{"v": 2}])
    assert [r["v"] for r in t.view] == [1, 2, 3]
    t.extend([{"v": "x"}])                               # can't compare: a full re-sort by text
    assert len(t.view) == 4
    t.extend([{"v": i} for i in range(100)])             # a big batch: re-sorted at once
    assert len(t.view) == 104
    t.extend([])


def test_selection_follows_the_same_row_not_an_equal_one():
    a, b = {"v": 1}, {"v": 1}
    t = Table(["v"], [a, b])
    t.index = 1
    t.sort_by("v")
    assert t.current is b


def test_a_big_table_stays_quick():
    t = Table(["id", "host", "status", "bytes"], rows(100_000))
    t0 = time.perf_counter()
    t.filter("4")
    t.filter("40")
    t.filter("404")
    t.sort_by("bytes")
    for r in rows(500, seed=4):
        t.append(r)
    assert time.perf_counter() - t0 < 5.0                # generous: CI machines are slow


# ------------------------------------------------------------------ CSV and JSON
def test_read_csv_types_and_headers(tmp_path):
    names, data = read_csv("name,age,score\nAsh,31,4.5\nBrand,,7\nCinder,40,x\n")
    assert names == ["name", "age", "score"]
    assert data[0] == {"name": "Ash", "age": 31, "score": "4.5"} and data[1]["age"] is None
    p = tmp_path / "t.tsv"
    p.write_text("﻿a\tb\tb\n1\t2\t3\n4\t5\n", encoding="utf-8")    # BOM, tabs, a repeated name, a short row
    names, data = read_csv(p)
    assert names == ["a", "b", "b (2)"] and data[1] == {"a": 4, "b": 5, "b (2)": None}
    names, data = read_csv("1;2;3\n4;5;6\n7;8;9\n", header=False)
    assert names == ["column 1", "column 2", "column 3"] and data[0]["column 1"] == 1
    names, data = read_csv("x,y\n" + "\n".join(f"{i},{i}" for i in range(100)), limit=10)
    assert len(data) == 10
    with pytest.raises(StorageError):
        read_csv(tmp_path / "missing.csv")


@pytest.mark.parametrize("data, names, first", [
    ([{"a": 1}, {"a": 2, "b": {"c": [1]}}], ["a", "b"], {"a": 1, "b": None}),
    ({"a": [1, 2], "b": ["x"]}, ["a", "b"], {"a": 1, "b": "x"}),
    ({"k1": {"v": 1}, "k2": {"v": 2}}, ["key", "v"], {"key": "k1", "v": 1}),
    ([1, "two", None], ["value"], {"value": 1}),
    ([], [], None),
])
def test_read_records_shapes(data, names, first):
    got_names, got = read_records(data)
    assert got_names == names
    assert (got[0] if got else None) == first


def test_read_records_refuses_non_tables_and_nests_as_json():
    with pytest.raises(HearthTypeError):
        read_records(42)
    _, data = read_records([{"a": {"b": [1, 2]}}])
    assert data[0]["a"] == '{"b": [1, 2]}'


def test_columns_and_table_for(tmp_path):
    names, data = read_csv("host,bytes\nalpha,10\nb,2000\n")
    cols = columns_for(names, data)
    assert cols[1].align == "right" and cols[0].align == "left" and cols[-1].width is None
    p = tmp_path / "x.json"
    p.write_text(json.dumps([{"n": i} for i in range(5)]), encoding="utf-8")
    assert len(table_for(p).view) == 5
    q = tmp_path / "x.jsonl"
    q.write_text('{"n": 1}\n{"n": 2}\n\n', encoding="utf-8")
    assert len(table_for(q).view) == 2
    assert len(table_for("a,b\n1,2\n").view) == 1
    assert len(table_for([{"z": 1}]).view) == 1
    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    with pytest.raises(StorageError):
        load_json(bad)


# ------------------------------------------------------------------ JSON explorer
DOC = {"service": "hearth", "flags": {"on": True, "off": None}, "users": [{"id": i, "name": f"u{i}"} for i in range(450)]}


def test_json_view_opens_lazily_and_in_chunks():
    j = JsonView(DOC)
    app = App(Show(j), headless=(60, 20))
    screen = app.step()
    assert '"hearth"' in screen and "{2 keys}" in screen and "[450 items]" in screen
    users = j.root.children[2]
    assert users.loader is not None and not users.children        # not opened yet
    j.index = 3
    app.feed("enter")
    app.step()
    assert len(users.children) == CHUNK + 1 and "more" in users.children[-1].label
    j.index = [n for n, _, _ in j.visible()].index(users.children[-1])
    app.feed("enter")
    app.step()
    assert len(users.children) == min(450, 2 * CHUNK) + (1 if 450 > 2 * CHUNK else 0)


def test_json_view_paths_find_and_reveal():
    j = JsonView(DOC)
    assert j.path == "$" and j.value is DOC
    assert j.reveal("$.users[420].name") and j.path == "$.users[420].name" and j.value == "u420"
    j.index = 0
    assert j.find("u3") and j.path == "$.users[3].name"
    assert j.find("u3") and j.path == "$.users[30].name"   # the next one
    assert not j.find("nowhere") and not j.find("")
    weird = JsonView({"a b": {"x-y": 1}})
    assert weird.reveal('$["a b"]["x-y"]') and weird.value == 1


# ------------------------------------------------------------------ logs
LINES = ["10:00 INFO started", "10:01 DEBUG cache warm", "10:02 WARN slow disk", "10:03 ERROR it broke",
         "Traceback (most recent call last):", "10:04 plain line", "10:05 info lower case"]


def test_levels():
    assert [level_of(x) for x in LINES] == ["info", "debug", "warn", "error", "error", None, "info"]


def test_log_viewer_filters_and_levels():
    log = LogViewer()
    log.add_lines(LINES)
    assert log.counts() == {"error": 2, "warn": 1, "info": 2, "debug": 1}
    log.set_filter(min_level="warn")
    assert [log.lines[i][0] for i in log.shown()] == LINES[2:5]
    log.set_filter("disk")
    assert len(log.shown()) == 1
    log.set_filter("", None)
    assert len(log.shown()) == 7
    with pytest.raises(HearthValueError):
        log.set_filter(min_level="loud")
    with pytest.raises(HearthValueError):
        LogViewer(0)


def test_log_viewer_follows_until_you_scroll_up():
    log = LogViewer()
    app = App(Show(log), headless=(50, 5))
    log.add_lines(f"line {i}" for i in range(20))
    assert "line 19" in app.step()
    app.feed("up")
    screen = app.step()
    assert not log.following and "line 19" not in screen
    log.add("line 20")
    assert "line 20" not in app.step()                   # stays where you scrolled to
    app.feed("end")
    screen = app.step()
    assert log.following and "line 20" in screen
    log.add("line 21")
    assert "line 21" in app.step()
    app.feed("pageup", "pageup", "home")
    app.step()
    assert log.top == 0
    for _ in range(40):
        app.feed("down")
    app.step()
    assert log.following                                 # scrolled back to the bottom


def test_log_viewer_keeps_a_bounded_number_and_searches():
    log = LogViewer(max_lines=5)
    log.add_lines(f"n{i}" for i in range(12))
    assert [x for x, *_ in log.lines] == ["n7", "n8", "n9", "n10", "n11"]
    app = App(Show(log), headless=(30, 2))
    app.step()
    assert log.find("n8") and log.top == 1 and not log.following      # wraps round from the bottom
    assert log.find("n10") and log.top == 3
    assert log.find("n8", backwards=True) and log.top == 1
    assert not log.find("n99")
    assert not log.find("")
    log.clear()
    assert "no lines" in app.step()


def test_log_viewer_wraps_and_draws_at_any_size():
    log = LogViewer()
    log.add("x" * 200 + " ERROR end")
    log.search = "end"
    for size in ((10, 3), (40, 10), (200, 50)):
        app = App(Show(log), headless=size)
        app.step()
        app.feed("w")
        app.step()


# ------------------------------------------------------------------ following a file
def test_follow_file_tails_truncation_rotation_and_deletion(tmp_path):
    app = App(Scene(), headless=(20, 5))
    path = tmp_path / "app.log"
    path.write_text("old line\n", encoding="utf-8")
    got, resets = [], []
    f = follow_file(app, path, got.extend, interval=0.1, on_reset=resets.append)
    app.step(dt=0.2)
    assert got == []                                     # from the end by default

    def write(text, mode="a"):
        with path.open(mode, encoding="utf-8") as fh:
            fh.write(text)
    write("one\ntw")
    app.step(dt=0.2)
    assert got == ["one"]                                # "tw" waits for its newline
    write("o\nthree\r\n")
    app.step(dt=0.2)
    assert got == ["one", "two", "three"]
    write("", "w")                                       # truncated
    write("fresh\n")
    app.step(dt=0.2)
    assert got[-1] == "fresh" and "truncated" in resets[-1]
    os.replace(path, tmp_path / "app.log.1")             # rotated
    path.write_text("new file\n", encoding="utf-8")
    app.step(dt=0.2)
    assert got[-1] == "new file" and "replaced" in resets[-1]
    path.unlink()
    app.step(dt=0.2)
    assert "gone" in resets[-1]
    path.write_text("back\n", encoding="utf-8")
    app.step(dt=0.2)
    assert got[-1] == "back" and "back" in resets[-1]
    f.stop()
    write("after stop\n")
    app.step(dt=0.3)
    assert got[-1] == "back" and f.poll() == 0


def test_follow_from_the_start_and_a_missing_file(tmp_path):
    app = App(Scene(), headless=(20, 5))
    path = tmp_path / "x.log"
    path.write_text("a\nb\n", encoding="utf-8")
    got = []
    follow_file(app, path, got.extend, interval=0.1, from_end=False)
    app.step(dt=0.2)
    assert got == ["a", "b"]
    later = tmp_path / "later.log"
    log = LogViewer()
    log.follow(app, later, interval=0.1)
    app.step(dt=0.2)
    later.write_text("hello\n", encoding="utf-8")
    app.step(dt=0.2)
    assert [x for x, *_ in log.lines][-1] == "hello"
    log.follow(app, path, interval=0.1)                  # switching stops the first
    assert log.follower.path == path


# ------------------------------------------------------------------ hex
def test_hex_view_bytes_and_keys():
    data = bytes(range(256)) * 3
    h = HexView(data)
    app = App(Show(h), headless=(80, 10))
    screen = app.step()
    assert "00000000" in screen and "00 01 02" in screen and h.per_row == 16
    app.feed("down", "right", "right")
    app.step()
    assert h.cursor == 18 and h.describe().startswith("0x12  12")
    app.feed("end")
    app.step()
    assert h.cursor == len(data) - 1 and h.top_row > 0
    app.feed("home", "pagedown")
    app.step()
    assert h.cursor > 16
    assert h.find("de ad") is None
    assert h.find(b"\x10\x11") == 256 + 16 and h.find(b"\x10\x11") == 512 + 16
    assert h.find(b"\x10\x11") == 16                     # wraps round
    with pytest.raises(HearthValueError):
        HexView(b"x", width=12)


def test_hex_view_reads_files_a_page_at_a_time(tmp_path):
    p = tmp_path / "big.bin"
    blob = os.urandom(HexView.PAGE * 3 + 100)
    marker = HexView.PAGE * 2 - 3                        # straddles a page edge
    blob = blob[:marker] + b"KINDLE" + blob[marker + 6:]
    p.write_bytes(blob)
    h = HexView(p)
    assert h.size == len(blob) and h.read(marker, 6) == b"KINDLE"
    assert h.read(len(blob) - 2, 10) == blob[-2:]
    assert h.find("KINDLE", start=0) == marker
    h.goto(10 ** 12)
    assert h.cursor == len(blob) - 1
    app = App(Show(h), headless=(40, 8))
    app.step()
    assert h.per_row == 4
    app = App(Show(h), headless=(60, 8))
    app.step()
    assert h.per_row == 8
    empty = tmp_path / "empty"
    empty.write_bytes(b"")
    assert "empty" in App(Show(HexView(empty)), headless=(30, 4)).step()
    with pytest.raises(StorageError):
        HexView(tmp_path / "nope")


@pytest.mark.parametrize("size", [(12, 3), (30, 6), (61, 10), (200, 40)])
def test_viewers_draw_at_any_size(size, tmp_path):
    rng = random.Random(size[0])
    keys = ["up", "down", "left", "right", "pageup", "pagedown", "home", "end", "enter", "s", "f", "w", "n"]
    for w in (table_for(rows(300)), JsonView(DOC), HexView(os.urandom(5000))):
        app = App(Show(w), headless=size)
        for _ in range(60):
            app.feed(rng.choice(keys))
            app.step()
