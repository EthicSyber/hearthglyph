"""Tests for __TITLE__. Run them with: pytest"""
import sample
from hearthglyph.bench.dissect import load_protocol
from hearthglyph.bench.pcap import read

STATION = load_protocol(sample.HERE / "protocol.json")


def test_what_a_station_says():
    hello, readings, goodbye = (STATION.read(m)[0] for m in sample.messages())
    assert (hello.info, goodbye.info) == ("hello from porch", "goodbye from porch")
    assert [round(v.value, 1) for v in readings.find("reading.value")] == [-3.5, 12.4, 0]
    assert not hello.problem and not readings.problem


def test_anything_else_isnt_a_station():
    assert STATION.read(b"something else") == []


def test_in_a_capture(tmp_path):
    path = sample.write(tmp_path / "sample.pcap")
    cap = read(path, protocols=[STATION], filter="station.what = wind")
    assert cap.count == 1 and cap.messages[0].message.get("station") == "porch"
