"""Line charts and histograms, remembered layouts, and forms made from argparse parsers."""
from __future__ import annotations

import argparse
import json
import math

import pytest

from hearthglyph.errors import HearthTypeError, HearthValueError
from hearthglyph.term import (App, ArgsScene, DiffView, Histogram, Layouts, LineChart, LogViewer, RecordView,
                              Scene, SplitPane, Table, Tabs, ask_args, form_for, histogram, parse_log)
from hearthglyph.term.widgets.charts import BrailleCanvas, nice_number


class Draw(Scene):
    def __init__(self, *widgets):
        self.widgets = widgets

    def draw(self, s):
        h = s.height // len(self.widgets)
        for i, w in enumerate(self.widgets):
            w.draw(s.sub(0, i * h, s.width, h))


# ------------------------------------------------------------------ charts
def test_braille_dots_and_lines():
    c = BrailleCanvas(2, 1)
    c.dot(0, 0)
    c.dot(1, 3)
    assert c.bits[0][0] == 0x01 | 0x80
    c.line(0, 0, 3, 3, "#ff0000")
    assert c.bits[0][1] and c.colour[0][1] == "#ff0000"
    c.dot(99, 99)                                       # off the canvas: ignored


def test_nice_numbers():
    assert [nice_number(v) for v in (0, 12, 0.25, 1500, 3_200_000, -4500, 250)] == \
        ["0", "12", "0.25", "1.5k", "3.2M", "-4.5k", "250"]


def test_line_chart_draws_series_scale_and_legend():
    chart = LineChart({"in": [math.sin(i / 5) * 50 + 50 for i in range(300)], "out": [20] * 300},
                      title="Network", unit=" kB/s")
    app = App(Draw(chart), headless=(60, 10))
    shot = app.step()
    assert "Network" in shot and "● in" in shot and "● out 20 kB/s" in shot
    assert "┤" in shot and any(0x2800 < ord(ch) <= 0x28FF for ch in shot)
    lo, hi = chart.scale()
    assert lo == pytest.approx(0, abs=0.1) and hi == pytest.approx(100, abs=0.1)
    one = LineChart(maxlen=5, lo=0, hi=10)
    for v in range(8):
        one.push(v)
    assert list(one.series["value"]) == [3, 4, 5, 6, 7] and one.scale() == (0, 10)
    one.push({"other": 2})
    assert set(one.series) == {"value", "other"}
    one.clear()
    assert "no values yet" in App(Draw(one), headless=(40, 6)).step()
    flat = LineChart([5, 5, 5])
    assert flat.scale() == (4, 6)                       # a flat line still gets a scale
    with pytest.raises(HearthValueError):
        LineChart(lo=5, hi=5)
    with pytest.raises(HearthValueError):
        LineChart(maxlen=1)


def test_line_chart_skips_gaps_and_clamps():
    chart = LineChart([1, float("nan"), 3, 100], lo=0, hi=5)
    App(Draw(chart), headless=(30, 5)).step()           # no crash on nan or values off the scale


def test_histogram_counts_and_bars():
    assert histogram([1, 2, 2, 3, 10], bins=3) == [(1.0, 4.0, 4), (4.0, 7.0, 0), (7.0, 10.0, 1)]
    assert histogram([5, 5], bins=2) == [(5.0, 5.5, 2), (5.5, 6.0, 0)]
    assert histogram([], bins=3) == [] and len(histogram([], 2, lo=0, hi=1)) == 2
    assert sum(n for *_, n in histogram([1, 2, 50], 4, lo=0, hi=10)) == 2         # 50 is outside
    with pytest.raises(HearthValueError):
        histogram([1], bins=0)
    h = Histogram([float(v % 20) for v in range(1000)], title="spread", unit="ms", maxlen=500)
    assert len(h.values) == 500
    h.add(3)
    h.add([None, float("inf"), 4])
    assert len(h.values) == 500 and h.values[-1] == 4
    shot = App(Draw(h), headless=(60, 10)).step()
    assert "spread" in shot and "█" in shot and "0ms" in shot and "19ms" in shot
    assert "no values yet" in App(Draw(Histogram()), headless=(30, 5)).step()


# ------------------------------------------------------------------ layouts
def test_layouts_remember_widgets_and_values(tmp_path):
    path = tmp_path / "layout.json"
    split, tabs = SplitPane(ratio=0.5), Tabs(["Logs", "Charts", "Jobs"])
    table = Table(["id", "name"], [{"id": 2, "name": "b"}, {"id": 1, "name": "a"}])
    log = LogViewer()
    rv = RecordView.from_log('1.2.3.4 - - [01/Jan/2024:00:00:00 +0000] "GET / HTTP/1.0" 200 5 "-" "x"\n')
    diff = DiffView("a", "b")
    app = App(Draw(split), headless=(40, 10))
    layouts = Layouts(path).attach(app)
    for name, w in [("split", split), ("tabs", tabs), ("table", table), ("log", log), ("records", rv),
                    ("diff", diff)]:
        layouts.remember(name, w)
    split.ratio, tabs.index = 0.3, 2
    table.sort_by("id")
    table.filter("a")
    log.wrap = True
    log.set_filter("boom", "warn")
    rv.set_query("status >= 200")
    rv.hide_column()
    rv.show_summary = True
    diff.mode = "unified"
    layouts["last folder"] = "/tmp/x"
    app.close()                                         # saved on close
    data = json.loads(path.read_text("utf-8"))
    assert data["widgets"]["tabs"] == {"tab": "Jobs"} and data["values"] == {"last folder": "/tmp/x"}

    split2, tabs2 = SplitPane(), Tabs(["Logs", "Charts", "Jobs"])
    table2 = Table(["id", "name"], [{"id": 2, "name": "b"}, {"id": 1, "name": "a"}])
    log2, diff2 = LogViewer(), DiffView("a", "b")
    rv2 = RecordView.from_log('1.2.3.4 - - [01/Jan/2024:00:00:00 +0000] "GET / HTTP/1.0" 200 5 "-" "x"\n')
    again = Layouts(path)
    for name, w in [("split", split2), ("tabs", tabs2), ("table", table2), ("log", log2), ("records", rv2),
                    ("diff", diff2)]:
        again.remember(name, w)
    assert split2.ratio == 0.3 and tabs2.index == 2
    assert table2.sort_col == 0 and table2.filter_text == "a" and [r["id"] for r in table2.view] == [1]
    assert log2.wrap and log2.filter_text == "boom" and log2.min_level == "warn"
    assert rv2.query == "status >= 200" and rv2.show_summary
    assert [c.key for c in rv2.table.columns] == [c.key for c in rv.table.columns]
    assert diff2.mode == "unified"
    assert again.get("last folder") == "/tmp/x" and "last folder" in again and again.get("nope", 1) == 1
    assert list(again) == ["last folder"]


def test_layouts_cope_with_bad_files_and_stale_entries(tmp_path):
    path = tmp_path / "layout.json"
    path.write_text("{oops", "utf-8")
    lay = Layouts(path)
    assert lay.problems and lay.data == {}
    path.write_text(json.dumps({"widgets": {"tabs": {"tab": "Gone"}, "split": {"ratio": 7},
                                            "table": {"sort": "missing", "filter": 5}}}), "utf-8")
    lay = Layouts(path)
    tabs, split, table = Tabs(["A", "B"]), SplitPane(ratio=0.4), Table(["id"], [{"id": 1}])
    lay.remember("tabs", tabs)
    lay.remember("split", split)
    lay.remember("table", table)
    assert tabs.index == 0 and split.ratio == 0.4 and table.sort_col is None and table.filter_text == ""

    class Broken:
        def layout_state(self):
            return {"x": object()}

        def restore_layout(self, state):
            raise RuntimeError("nope")
    lay.data.setdefault("widgets", {})["broken"] = {"x": 1}
    lay.remember("broken", Broken())
    assert any("couldn't restore broken" in p for p in lay.problems)
    lay.save()
    assert any("couldn't save broken" in p for p in lay.problems)
    assert "tabs" in json.loads(path.read_text("utf-8"))["widgets"]
    with pytest.raises(HearthTypeError):
        lay.remember("plain", object())
    with pytest.raises(HearthValueError):
        lay["bad"] = object()
    lay.forget("tabs")
    assert "tabs" not in lay.collect()["widgets"]
    mem = Layouts()
    assert mem.save_quietly() is False
    with pytest.raises(HearthValueError):
        mem.save()


def test_layouts_for_app_go_in_the_config_folder():
    assert Layouts.for_app("hg-layout-test").path.name == "layout.json"


# ------------------------------------------------------------------ argparse forms
def backup_parser():
    p = argparse.ArgumentParser(prog="backup", description="Copy a folder somewhere safe.")
    p.add_argument("source", help="the folder to copy")
    p.add_argument("--to", required=True, help="where the copies go")
    p.add_argument("--level", type=int, default=6, choices=range(1, 10), help="compression (default %(default)s)")
    p.add_argument("--keep", type=int, default=5)
    p.add_argument("--ratio", type=float)
    p.add_argument("--exclude", nargs="*", default=[".git"])
    p.add_argument("--tag", action="append")
    p.add_argument("--dry-run", action="store_true", help="only say what would happen")
    p.add_argument("--no-verify", dest="verify", action="store_false", help="check copies afterwards")
    p.add_argument("--color", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("-v", "--verbose", action="count", default=0)
    p.add_argument("--mode", choices=["fast", "safe"])
    p.add_argument("--secret", help=argparse.SUPPRESS)
    p.add_argument("extra", nargs="?", default="x")
    return p


def test_a_form_for_every_kind_of_argument():
    form = form_for(backup_parser())
    names = [f.name for f in form.fields]
    assert names == ["source", "to", "level", "keep", "ratio", "exclude", "tag", "dry_run", "verify", "color",
                     "verbose", "mode", "extra"]
    assert form["source"].label == "source *" and form["to"].label == "to *" and form["keep"].label == "keep"
    assert form["level"].help == "compression (default 6)" and form["level"].widget.value == 6
    assert form["exclude"].widget.value == ".git" and form["verify"].label == "verify"
    assert form["verify"].widget.value is True and form["color"].widget.value is True
    form["source"].widget.value = "/home/me/notes"
    form["to"].widget.value = "/mnt/backup"
    form["keep"].widget.value = "7"
    form["exclude"].widget.value = ".git 'My Stuff'"
    form["tag"].widget.value = "a b"
    form["dry_run"].widget.checked = True
    form["verify"].widget.checked = False
    form["color"].widget.checked = False
    form["verbose"].widget.value = "2"
    form["extra"].widget.value = "-odd"
    ns = form.parse()
    assert ns == argparse.Namespace(source="/home/me/notes", to="/mnt/backup", level=6, keep=7, ratio=None,
                                    exclude=[".git", "My Stuff"], tag=["a", "b"], dry_run=True, verify=False,
                                    color=False, verbose=2, mode=None, secret=None, extra="-odd")
    assert form.argv()[-3:] == ["--", "/home/me/notes", "-odd"]


def test_the_form_checks_like_the_command_line():
    form = form_for(backup_parser())
    assert not form.submit()
    errors = {f.name: f.error for f in form.fields if f.error}
    assert errors == {"source": "this is needed", "to": "this is needed"}
    form["source"].widget.value = "a"
    form["to"].widget.value = "b"
    form["keep"].widget.value = "lots"
    form["ratio"].widget.value = "1.5"
    form["verbose"].widget.value = "two"
    form["exclude"].widget.value = "'unclosed"
    assert not form.submit()
    errors = {f.name: f.error for f in form.fields if f.error}
    assert errors == {"keep": "'lots' isn't a whole number", "verbose": "a whole number, like 2",
                      "exclude": "can't read that: No closing quotation"}
    form["keep"].widget.value = "3"
    form["verbose"].widget.value = ""
    form["exclude"].widget.value = ""
    got = []
    form._user_submit = got.append
    assert form.submit() and got[0].ratio == 1.5 and got[0].keep == 3 and got[0].exclude == []


def test_argparse_still_has_the_last_word():
    p = argparse.ArgumentParser(prog="pair")
    p.add_argument("--point", nargs=2, type=int)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--a", action="store_true")
    g.add_argument("--b", action="store_true")
    form = form_for(p)
    form["point"].widget.value = "1"
    assert not form.submit() and form["point"].error == "needs exactly 2 values"
    form["point"].widget.value = "1 2"
    form["a"].widget.checked = form["b"].widget.checked = True
    assert form.submit() is True and form.problem and "not allowed with" in form.problem
    form["b"].widget.checked = False
    assert form.submit() and form.problem is None and form.namespace.point == [1, 2]


def test_parsers_a_form_cant_show():
    p = argparse.ArgumentParser()
    p.add_subparsers().add_parser("go")
    with pytest.raises(HearthValueError):
        form_for(p)
    with pytest.raises(HearthValueError):
        form_for(argparse.ArgumentParser())


def test_args_scene_runs_and_cancels():
    got = []
    app = App(ArgsScene(backup_parser(), on_done=got.append), headless=(90, 40))
    shot = app.step()
    assert "backup" in shot and "Copy a folder somewhere safe." in shot and "source *" in shot
    app.feed(*"/src", "tab", *"/dst", "ctrl+s")
    app.step()
    assert got and got[0].source == "/src" and got[0].to == "/dst"
    got.clear()
    app = App(ArgsScene(backup_parser(), on_done=got.append), headless=(90, 40))
    app.feed("escape")
    app.step()
    assert got == [None]


def test_ask_args_parses_when_given_arguments_or_not_a_terminal():
    ns = ask_args(backup_parser(), ["/src", "--to", "/dst", "-vv"])
    assert ns.source == "/src" and ns.verbose == 2
    with pytest.raises(SystemExit):                     # no terminal under pytest: argparse decides
        ask_args(backup_parser(), [])


def test_parse_log_rows_feed_charts():
    p = parse_log([f'1.2.3.4 - - [01/Jan/2024:00:00:{s:02d} +0000] "GET / HTTP/1.0" 200 {s * 10} "-" "x"'
                   for s in range(30)])
    h = Histogram([r["bytes"] for r in p.rows])
    assert sum(n for *_, n in h.counts(5)) == 30
