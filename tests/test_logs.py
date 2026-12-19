"""Logs into columns, the filter language, summaries, export, diffs, RecordView, DiffView and app.copy."""
from __future__ import annotations

import csv
import difflib
import gzip
import io
import json
import random
from datetime import datetime, timedelta, timezone

import pytest

from hearthglyph.errors import HearthValueError, StorageError
from hearthglyph.term import App, DiffView, RecordView, Scene, compile_query, diff_json, diff_lines, parse_log, \
    read_log, unified
from hearthglyph.term.logs import (FORMATS, QueryError, detect_format, export, numeric_summary, parse_time,
                                   per_interval, regex_format, row_text, time_column, to_csv, to_json, top_values)

NGINX = '''127.0.0.1 - - [10/Oct/2024:13:55:36 -0700] "GET /index.html HTTP/1.1" 200 2326 "http://ex.com/" "Mozilla/5.0"
10.0.0.5 - bob [10/Oct/2024:13:56:01 -0700] "POST /admin/login HTTP/1.1" 403 12 "-" "curl/8.0"
10.0.0.5 - - [10/Oct/2024:13:57:12 -0700] "GET /admin/users HTTP/1.1" 500 0 "-" "Googlebot/2.1"

this line is not a request
10.0.0.9 - - [10/Oct/2024:13:57:40 -0700] "GET /a%20b HTTP/1.1" 304 - "-" "Mozilla/5.0"
'''


class Show(Scene):
    def __init__(self, widget):
        self.w = widget
        widget.focused = True

    def handle(self, ev):
        return self.w.handle(ev)

    def draw(self, s):
        self.w.draw(s)


def access_log(n=2000, seed=3):
    rng = random.Random(seed)
    t0 = datetime(2024, 10, 10, 13, 0, tzinfo=timezone(timedelta(hours=-7)))
    paths = ["/", "/index.html", "/admin/login", "/admin/users", "/api/v1/items"]
    out = []
    for i in range(n):
        t = t0 + timedelta(seconds=i * 1.5)
        st = rng.choice([200] * 10 + [301, 403, 404, 500])
        out.append(f'10.0.{rng.randint(0, 3)}.{rng.randint(1, 20)} - - [{t.strftime("%d/%b/%Y:%H:%M:%S %z")}] '
                   f'"{rng.choice(["GET", "POST"])} {rng.choice(paths)} HTTP/1.1" {st} {rng.randint(0, 50000)} '
                   f'"-" "{rng.choice(["Mozilla/5.0", "curl/8.0", "Googlebot/2.1"])}"')
    return out


# ------------------------------------------------------------------ formats
def test_web_server_logs_become_columns():
    p = parse_log(NGINX)
    assert p.format is FORMATS["combined"]
    assert p.unparsed == 1
    first, second, third, bad, fifth = p.rows
    assert first["status"] == 200 and first["bytes"] == 2326 and first["method"] == "GET"
    assert first["path"] == "/index.html" and first["agent"] == "Mozilla/5.0" and first["referrer"] == "http://ex.com/"
    assert first["time"] == datetime(2024, 10, 10, 13, 55, 36, tzinfo=timezone(timedelta(hours=-7)))
    assert second["user"] == "bob" and second["referrer"] is None
    assert bad["message"] == "this line is not a request" and bad["status"] is None and bad["line"] == 5
    assert fifth["bytes"] is None and fifth["line"] == 6               # "-" is empty; blank line 4 skipped
    assert set(p.columns) >= {"line", "time", "ip", "status", "message"}
    assert all(set(r) == set(p.columns) for r in p.rows)                # every row has every column
    names, rows = p                                                     # unpacks like read_csv
    assert names == p.columns and rows == p.rows


def test_common_log_format_without_referrer_and_agent():
    p = parse_log('1.2.3.4 - - [01/Jan/2024:00:00:00 +0000] "GET / HTTP/1.0" 200 5\n')
    assert p.format.name == "combined" and p.rows[0]["agent"] is None and p.rows[0]["status"] == 200


def test_syslog_both_kinds():
    text = ("<34>Oct 11 22:14:15 mymachine su[230]: 'su root' failed on /dev/pts/8\n"
            "Oct 11 22:14:16 mymachine sshd[999]: Accepted publickey\n"
            '<165>1 2003-10-11T22:14:15.003Z mymachine.example.com evntslog - ID47 '
            '[exampleSDID@32473 iut="3"] An application event\n'
            "2024-01-15T10:00:00.123456+00:00 host app[12]: modern rsyslog\n")
    p = parse_log(text)
    assert p.format.name == "syslog" and p.unparsed == 0
    a, b, c, d = p.rows
    assert a["level"] == "crit" and a["facility"] == 4 and a["app"] == "su" and a["pid"] == 230
    assert a["time"].month == 10 and a["time"].day == 11 and a["time"].tzinfo is None
    assert b["level"] is None and b["message"] == "Accepted publickey"
    assert c["level"] == "notice" and c["host"] == "mymachine.example.com" and c["data"].startswith("[exampleSDID")
    assert c["time"] == datetime(2003, 10, 11, 22, 14, 15, 3000, tzinfo=timezone.utc)
    assert d["time"].microsecond == 123456 and d["message"] == "modern rsyslog"


def test_json_lines_and_logfmt():
    js = '{"ts": 1705312800, "level": "warn", "msg": "hi", "ctx": {"a": 1}}\n{"ts": 1705312801123, "level": "info"}\n'
    p = parse_log(js)
    assert p.format.name == "json"
    assert p.rows[0]["ts"] == datetime(2024, 1, 15, 10, 0, tzinfo=timezone.utc)
    assert p.rows[1]["ts"].microsecond == 123000
    assert p.rows[0]["ctx"] == '{"a": 1}' and p.rows[1]["msg"] is None
    lf = ('time=2024-01-15T10:00:00Z level=info msg="request done" status=200 dur=0.12\n'
          'time=2024-01-15T10:00:01Z level=error msg="db \\"x\\" failed" status=500 dur=1.5 zip=007\n')
    p = parse_log(lf)
    assert p.format.name == "logfmt"
    assert p.rows[1]["msg"] == 'db "x" failed' and p.rows[1]["dur"] == 1.5 and p.rows[1]["zip"] == "007"
    assert p.rows[0]["time"].tzinfo == timezone.utc


def test_prose_is_not_mistaken_for_a_format():
    p = parse_log("just some prose with a=b in it\nmore prose here\n")
    assert p.format is None and p.columns == ["line", "message"] and p.unparsed == 0
    assert detect_format([]) is None


def test_your_own_regex():
    p = parse_log("2024-01-15 10:00:00 ERROR boom\n2024-01-15 10:00:05 INFO ok took 12\n",
                  r"(?P<time>\S+ \S+) (?P<level>\w+) (?P<message>.*)")
    assert p.rows[0]["time"] == datetime(2024, 1, 15, 10, 0) and p.rows[0]["level"] == "ERROR"
    fmt = regex_format(r"took (?P<ms>\d+)", "timing")
    assert parse_log(["took 12", "nothing"], fmt).rows[0]["ms"] == 12
    with pytest.raises(HearthValueError):
        regex_format(r"no groups")
    with pytest.raises(HearthValueError):
        regex_format(r"(?P<x>")
    with pytest.raises(HearthValueError):
        parse_log("x", "nonsense")


def test_read_log_plain_and_gzipped(tmp_path):
    (tmp_path / "a.log").write_text(NGINX, "utf-8")
    with gzip.open(tmp_path / "b.log.gz", "wt", encoding="utf-8") as fh:
        fh.write(NGINX)
    assert len(read_log(tmp_path / "a.log").rows) == 5
    assert len(read_log(tmp_path / "b.log.gz").rows) == 5
    assert [r["line"] for r in read_log(tmp_path / "a.log", limit=2).rows] == [1, 2]
    with pytest.raises(StorageError):
        read_log(tmp_path / "missing.log")


def test_times_in_every_shape():
    assert parse_time("2024-01-15T10:00:00Z").tzinfo == timezone.utc
    assert parse_time("2024-01-15 10:00:00.5+0100").utcoffset() == timedelta(hours=1)
    assert parse_time("2024-01-15T10:00:00.123456789Z").microsecond == 123456
    assert parse_time("2024-01-15T10:00:00.12Z").microsecond == 120000
    assert parse_time("10/Oct/2024:13:55:36 -0700").utcoffset() == timedelta(hours=-7)
    assert parse_time("Oct  3 01:02:03", year=2020) == datetime(2020, 10, 3, 1, 2, 3)
    assert parse_time(1705312800) == datetime(2024, 1, 15, 10, 0, tzinfo=timezone.utc)
    assert parse_time("Feb 29 10:00:00", year=2023) is None
    assert parse_time(42) is None and parse_time("soon") is None and parse_time(None) is None


# ------------------------------------------------------------------ filters
def rows_for(q, rows, columns=None):
    fn = compile_query(q, columns)
    return [r["line"] for r in rows if fn(r)]


def test_filters_compare_numbers_text_times_and_patterns():
    p = parse_log(NGINX)
    rows, cols = p.rows, p.columns
    assert rows_for('status >= 400 and path ~ "/admin"', rows, cols) == [2, 3]
    assert rows_for("status >= 400 path ~ admin", rows, cols) == [2, 3]          # side by side means and
    assert rows_for("status = 200 or status = 304", rows, cols) == [1, 6]
    assert rows_for("not status = 200 and status != -", rows, cols) == [2, 3, 6]
    assert rows_for("status = -", rows, cols) == [5]
    assert rows_for("path = /admin*", rows, cols) == [2, 3]
    assert rows_for("path != /admin*", rows, cols) == [1, 5, 6]
    assert rows_for("METHOD = post", rows, cols) == [2]                           # names and text ignore case
    assert rows_for("agent !~ bot", rows, cols) == [1, 2, 5, 6]
    assert rows_for('time >= "2024-10-10 13:56"', rows, cols) == [2, 3, 6]
    assert rows_for('time < "2024-10-10T20:56:30Z"', rows, cols) == [1, 2]       # other zones convert
    assert rows_for("googlebot", rows, cols) == [3]                               # bare words search the row
    assert rows_for('"not a request"', rows, cols) == [5]
    assert rows_for("(status = 403 or status = 500) and not agent ~ curl", rows, cols) == [3]
    assert rows_for("bytes > 10 and bytes < 3000", rows, cols) == [1, 2]
    assert rows_for("", rows, cols) == [1, 2, 3, 5, 6]
    assert rows_for("ip = 10.0.0.5", rows, cols) == [2, 3]


@pytest.mark.parametrize("bad,where,words", [
    ("stauts > 1", 0, "did you mean status"),
    ("status >", 7, "needs a value"),
    ("(status = 1", 11, "isn't closed"),
    ("status = 1 )", 11, "without a ("),
    ('path = "abc', 7, "quote"),
    ('agent ~ "("', 8, "pattern"),
    ("> 3", 0, "column name"),
    ("status = 1 and", 14, "too soon"),
    ("not", 0, "after it"),
])
def test_bad_filters_say_what_and_where(bad, where, words):
    with pytest.raises(QueryError) as e:
        compile_query(bad, parse_log(NGINX).columns)
    assert words in str(e.value) and e.value.position == where


def test_unknown_columns_are_fine_without_a_column_list():
    fn = compile_query("anything > 3")
    assert fn({"anything": 5}) and not fn({"other": 5})


# ------------------------------------------------------------------ summaries
def test_summaries():
    p = parse_log(access_log(600))
    top = top_values(p.rows, "path", 3)
    assert len(top) == 3 and top[0][1] >= top[1][1] >= top[2][1]
    assert sum(n for _, n in top_values(p.rows, "path", 99)) == 600
    st = numeric_summary(p.rows, "bytes")
    vals = sorted(r["bytes"] for r in p.rows)
    assert st["count"] == 600 and st["min"] == vals[0] and st["max"] == vals[-1]
    assert st["median"] == pytest.approx((vals[299] + vals[300]) / 2)
    assert numeric_summary(p.rows, "path") is None
    assert time_column(p.columns, p.rows) == "time"
    per = per_interval(p.rows, "time", 60)
    assert sum(n for _, n in per) == 600 and len(per) == 15 and per[0][1] == 40
    assert per[0][0].utcoffset() == timedelta(hours=-7) and per[1][0] - per[0][0] == timedelta(minutes=1)
    gappy = [{"t": datetime(2024, 1, 1, 0, 0)}, {"t": datetime(2024, 1, 1, 0, 5)}]
    assert [n for _, n in per_interval(gappy, "t")] == [1, 0, 0, 0, 0, 1]          # empty minutes included
    wide = [{"t": datetime(2024, 1, 1)}, {"t": datetime(2025, 1, 1)}]
    assert len(per_interval(wide, "t", 1, max_buckets=100)) <= 100
    with pytest.raises(HearthValueError):
        per_interval(gappy, "t", 0)


# ------------------------------------------------------------------ export
def test_export_csv_json_and_lines(tmp_path):
    p = parse_log(NGINX)
    cols = ["time", "status", "path"]
    text = to_csv(p.rows[:2], cols)
    back = list(csv.DictReader(io.StringIO(text)))
    assert back[0] == {"time": "2024-10-10T13:55:36-07:00", "status": "200", "path": "/index.html"}
    assert json.loads(to_json(p.rows[:2], cols))[1]["status"] == 403
    assert [json.loads(x)["status"] for x in to_json(p.rows, cols, lines=True).splitlines()] == \
        [200, 403, 500, None, 304]
    for name in ("out.csv", "out.json", "out.jsonl"):
        assert export(p.rows, cols, tmp_path / name).exists()
    assert json.loads((tmp_path / "out.json").read_text("utf-8"))[0]["path"] == "/index.html"
    assert row_text(p.rows[0], cols) == "2024-10-10 13:55:36-07:00\t200\t/index.html"
    with pytest.raises(StorageError):
        export(p.rows, cols, tmp_path / "no" / "such" / "dir.csv")


# ------------------------------------------------------------------ diffs
def test_unified_matches_diff_u():
    rng = random.Random(1)
    for _ in range(300):
        a = [rng.choice("abcde") for _ in range(rng.randint(0, 15))]
        b = [rng.choice("abcde") for _ in range(rng.randint(0, 15))]
        n = rng.randint(0, 3)
        ref = "".join(x + "\n" for x in difflib.unified_diff(a, b, "old", "new", n=n, lineterm=""))
        assert unified(a, b, context=n) == ref


def test_diff_lines_numbers_and_changed_characters():
    hunks = diff_lines("one\ntwo\nthree\nfour\n", "one\ntwo\nthree point five\nfour\nfive\n", context=1)
    lines = [ln for h in hunks for ln in h.lines]
    assert [(ln.kind, ln.old, ln.new) for ln in lines] == [
        (" ", 2, 2), ("-", 3, None), ("+", None, 3), (" ", 4, 4), ("+", None, 5)]
    assert lines[2].spans == [(5, 16)]
    assert diff_lines("same", "same") == []
    assert diff_lines("a  b", "a b") and diff_lines("a  b", "a b", ignore_space=True) == []
    everything = diff_lines("a\nb\nc\nd\ne\nf\ng\nh\n", "a\nb\nc\nd\nE\nf\ng\nh\n", context=-1)
    assert len(everything) == 1 and len(everything[0].lines) == 9


def test_json_diffs_by_key_and_by_id():
    old = {"name": "api", "port": 80, "tags": ["a", "b"], "users": [{"id": 1, "n": "x"}, {"id": 2, "n": "y"}]}
    new = {"name": "api", "port": 8080, "tags": ["a"], "debug": True,
           "users": [{"id": 0, "n": "z"}, {"id": 1, "n": "x"}, {"id": 2, "n": "Y"}]}
    by_position = [str(c) for c in diff_json(old, new)]
    assert "~ $.port: 80 → 8080" in by_position and '- $.tags[1]: "b"' in by_position
    assert "+ $.debug: true" in by_position and len(by_position) == 8
    by_id = [str(c) for c in diff_json(old, new, key="id")]
    assert by_id == ["~ $.port: 80 → 8080", '- $.tags[1]: "b"', '~ $.users[id=2].n: "y" → "Y"',
                     '+ $.users[id=0]: {"id": 0, "n": "z"}', "+ $.debug: true"]
    assert diff_json(1, 1.0) == [] and diff_json(True, 1)[0].kind == "changed"
    assert diff_json({"a b": 1}, {})[0].path == '$["a b"]'
    assert diff_json([{"id": 1}, {"id": 1}], [{"id": 1}], key="id")[0].path == "$[1]"   # ids not unique: by position


# ------------------------------------------------------------------ RecordView
def test_record_view_filters_drills_down_hides_copies_and_exports(tmp_path):
    (tmp_path / "access.log").write_text("\n".join(access_log()) + "\n", "utf-8")
    view = RecordView.from_log(tmp_path / "access.log")
    app = App(Show(view), headless=(120, 30))
    view.app = app
    app.step()
    assert view.format.name == "combined" and len(view.rows) == 2000
    assert "referrer" not in [c.key for c in view.table.columns]         # empty columns start hidden
    app.feed("/", *"status >= 400 and path ~ admin", "enter")
    app.step()
    assert view.query == "status >= 400 and path ~ admin" and not view.editing
    assert view.shown and all(r["status"] >= 400 and "admin" in r["path"] for r in view.shown)
    assert "of 2,000 rows" in app.snapshot()
    before = len(view.shown)
    app.feed("/", *" and stat ==", "enter")                             # bad: stays open, says why
    app.step()
    assert view.editing and "needs a value" in view.error and "⚠" in app.snapshot()
    app.feed("escape")                                                  # back to the filter from before
    app.step()
    assert view.query == "status >= 400 and path ~ admin" and len(view.shown) == before and not view.error
    while view.column != "method":
        app.feed("right")
        app.step()
    app.feed("=")
    app.step()
    method = view.shown[0]["method"]
    assert view.query.endswith(f"method = {method}") and all(r["method"] == method for r in view.shown)
    app.feed("-")                                                       # now nothing is left
    app.step()
    assert view.shown == []
    app.feed("backspace")
    app.step()
    assert view.query == "" and len(view.shown) == 2000
    app.feed("i")
    app.step()
    shot = app.snapshot()
    assert "most common" in shot and "per minute" in shot and "POST" in shot
    app.feed("x")
    app.step()
    assert "method" not in [c.key for c in view.table.columns]
    app.feed("X")
    app.step()
    assert "referrer" in [c.key for c in view.table.columns]
    app.feed("y")
    app.step()
    assert app.clipboard == view.copy_row() and "\t" in app.clipboard
    view.set_query("status = 500")
    view.export(tmp_path / "errors.csv")
    back = list(csv.DictReader(open(tmp_path / "errors.csv", encoding="utf-8", newline="")))
    assert len(back) == len(view.shown) and {r["status"] for r in back} == {"500"}
    with pytest.raises(QueryError):
        view.set_query("nope >")
    assert view.query == "status = 500"


def test_record_view_takes_new_rows_while_filtered():
    view = RecordView.from_log(NGINX, query="status >= 400")
    assert [r["line"] for r in view.shown] == [2, 3]
    view.add_rows(parse_log('9.9.9.9 - - [10/Oct/2024:14:00:00 -0700] "GET /x HTTP/1.1" 502 1 "-" "x"').rows)
    view.add_rows([{"message": "partial row"}])
    assert [r["status"] for r in view.shown] == [403, 500, 502]
    assert view.rows[-1]["status"] is None


def test_record_view_summary_lines():
    view = RecordView.from_log(access_log(300))
    while view.column != "status":
        view.table.col += 1
    lines = view.summary(30)
    assert lines[0].startswith("[bold]status") and any(ln.startswith("[dim]median") for ln in lines)
    assert any("different values" in ln for ln in lines)
    assert view.summary(30) is lines                                    # cached until something changes


# ------------------------------------------------------------------ DiffView
def test_diff_view_side_by_side_unified_and_moving():
    old = "\n".join(f"line {i}" for i in range(1, 60))
    new = old.replace("line 10", "line ten").replace("line 50", "line fifty") + "\nline 60"
    view = DiffView(old, new, old_name="a.txt", new_name="b.txt")
    app = App(Show(view), headless=(120, 12))
    app.step()
    shot = app.snapshot()
    assert "a.txt → b.txt" in shot and "-2 +3" in shot and "│" in shot and "line ten" in shot
    app.feed("n")
    app.step()
    assert "line fifty" in app.snapshot()
    app.feed("N")
    app.step()
    assert "line ten" in app.snapshot()
    app.feed("s")
    app.step()
    shot = app.snapshot()
    assert any(row.lstrip().startswith("10 -line 10") for row in shot.splitlines())
    app.feed("a")
    app.step()
    assert view.show_all and len(view.hunks) == 1
    assert view.counts == (2, 3)


def test_diff_view_of_json_and_of_equal_texts():
    view = DiffView({"port": 80, "name": "x"}, {"port": 8080, "name": "x"}, mode="unified")
    app = App(Show(view), headless=(60, 10))
    app.step()
    assert '"port": 8080' in app.snapshot()
    view.set_texts("same", "same")
    app.step()
    assert "no differences" in app.snapshot()
    with pytest.raises(HearthValueError):
        DiffView("a", "b", mode="sideways")


def test_app_copy_sends_osc_52(monkeypatch):
    app = App(Show(DiffView("a", "b")), headless=(40, 5))
    assert app.copy("hi") is False and app.clipboard == "hi"           # headless: kept, not sent
    app.headless = False
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setattr("hearthglyph.term.app.system_copy", lambda text: False)   # leave a Mac's clipboard be
    assert app.copy("hello") is True
    assert "\x1b]52;c;aGVsbG8=\x07" in app.term.stream.getvalue()
    monkeypatch.setenv("TMUX", "/tmp/tmux-1/default,1,0")
    app.copy("x")
    assert "\x1bPtmux;\x1b\x1b]52;c;eA==\x07\x1b\\" in app.term.stream.getvalue()
    assert app.copy("x" * 80_000) is False
    monkeypatch.setattr("hearthglyph.term.app.system_copy", lambda text: True)
    assert app.copy("x" * 80_000) is True                                 # too big for OSC 52, but pbcopy took it


def test_system_copy_only_on_a_local_mac(monkeypatch):
    import subprocess
    from hearthglyph.term import app as app_mod
    seen = []
    monkeypatch.setattr(app_mod.shutil, "which", lambda name: "/usr/bin/pbcopy")
    monkeypatch.setattr(app_mod.subprocess, "run",
                        lambda cmd, **kw: seen.append((cmd, kw["input"], kw["env"]["LANG"]))
                        or subprocess.CompletedProcess(cmd, 0))
    monkeypatch.delenv("SSH_TTY", raising=False)
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.setattr(app_mod.sys, "platform", "linux")
    assert app_mod.system_copy("hi") is False and seen == []
    monkeypatch.setattr(app_mod.sys, "platform", "darwin")
    assert app_mod.system_copy("héllo") is True
    assert seen == [(["/usr/bin/pbcopy"], "héllo".encode("utf-8"), "en_US.UTF-8")]
    monkeypatch.setenv("SSH_TTY", "/dev/ttys001")
    assert app_mod.system_copy("hi") is False and len(seen) == 1
