"""MIDI files in and out, and the tracker opening and writing them."""
import struct
from pathlib import Path

import pytest

from hearthglyph.bench.tracker import Tracker
from hearthglyph.errors import CorruptSaveError
from hearthglyph.term import App, Key
from hearthglyph.term.midi import GM_DRUMS, midi_to_song, song_to_midi
from hearthglyph.term.music import Song, load_song
from hearthglyph.term.sound import Player

SONGS = Path(__file__).resolve().parent.parent / "hearthglyph" / "games" / "songs"


def tiny():
    return Song(title="tiny", bpm=100, patterns={"A": [["C5", "", "C3 7", "kick"], ["", "", "", "hat"],
                                                      ["E5 +3,7", "", "", "snare"], ["off", "", "off", ""]]},
                order=["A"], intro=["A"])


def chunks(data: bytes):
    pos, out = 14, []
    while pos < len(data):
        size = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        out.append(data[pos + 8:pos + 8 + size])
        pos += 8 + size
    return out


def test_a_song_written_as_midi():
    data = song_to_midi(tiny())
    assert data[:4] == b"MThd" and struct.unpack(">HHH", data[8:14]) == (1, 4, 96)
    tempo, lead, bass, drums = chunks(data)
    assert b"\xff\x51\x03" + (600000).to_bytes(3, "big") in tempo and b"tiny" in tempo
    assert lead.count(b"\x90") >= 2 and bytes([0x90, 72, 112]) in lead                     # C5, full volume
    assert bytes([0x90, 79, 112]) in lead and bytes([0x90, 83, 112]) in lead                # the chord: +3, +7 on E5
    assert bytes([0x91 + 1, 48, 87]) in bass                                                # C3 at volume 7, channel 3
    assert bytes([0x99, GM_DRUMS["kick"], 112]) in drums and b"drums" in drums             # drums on channel 10
    assert lead.endswith(b"\xff\x2f\x00")


def test_reading_back_our_own_songs_keeps_every_note():
    for path in sorted(SONGS.glob("*.json")):
        s = load_song(path)
        back = midi_to_song(song_to_midi(s), s.rows_per_beat, s.title)
        assert back.bpm == s.bpm and back.length == pytest.approx(s.length) and back.title == s.title
        assert back.channels == s.channels
        mine = [c for p in s.order for row in s.patterns[p] for c in row]
        theirs = [c for p in back.order for row in back.patterns[p] for c in row]
        notes = lambda cells: [c.split()[0] for c in cells if c and c != "off"]               # noqa: E731
        assert notes(theirs) == notes(mine), path.name                                      # instruments aside
        assert len(back.patterns) < len(back.order) or len(back.order) == 1                 # repeats reused


def test_a_foreign_file_is_shared_out_by_pitch():
    def track(events):
        body = b"".join(events) + b"\x00\xff\x2f\x00"
        return b"MTrk" + struct.pack(">I", len(body)) + body
    beat = 480
    head = b"MThd" + struct.pack(">IHHH", 6, 1, 4, beat)
    tempo = track([b"\x00\xff\x51\x03" + (500000).to_bytes(3, "big"), b"\x00\xff\x58\x04\x03\x02\x18\x08"])
    high = track([b"\x00\x90\x48\x64", b"\x83\x60\x80\x48\x00", b"\x00\x90\x4c\x64", b"\x83\x60\x80\x4c\x00"])
    low = track([b"\x00\x91\x24\x50", bytes([0x8f, 0x00]) + b"\x81\x24\x00"])            # running status off, 2 beats
    drum = track([b"\x00\x99\x24\x7f", b"\x10\x89\x24\x00", b"\x83\x50\x99\x26\x7f", b"\x10\x89\x26\x00"])
    s = midi_to_song(head + tempo + high + low + drum, rows_per_beat=2, title="found")
    rows = s.patterns[s.order[0]]
    assert s.bpm == 120 and s.beats == 3 and s.title == "found"
    assert rows[0][0] == "C5 8" and rows[2][0] == "E5 8" and rows[0][2] == "C2 6"
    assert rows[0][3] == "kick" and rows[2][3] == "snare" and rows[0][1] == ""
    for bad in (b"RIFF", head[:10], b"MThd" + struct.pack(">IHHH", 6, 2, 1, 96)):
        with pytest.raises(CorruptSaveError):
            midi_to_song(bad)
    with pytest.raises(CorruptSaveError):
        midi_to_song(head + tempo)                                                          # ends early


def test_the_tracker_opens_writes_and_brings_in_midi(tmp_path, monkeypatch):
    mid = tmp_path / "little-tune.mid"
    mid.write_bytes(song_to_midi(tiny()))
    t = Tracker(mid, player=Player(command=lambda p: None, enabled=True))
    assert t.path == tmp_path / "little-tune.json" and t.song.title == "little tune"
    assert t.rows[0][0] == "C5" and t.rows[2][0] == "E5 +3,7"
    app = App(t, headless=(110, 30))
    app.step(dt=0)
    asked = {}
    monkeypatch.setattr("hearthglyph.bench.tracker.ask_text",
                        lambda app, title, hint, then, value="": asked.update(then=then, value=value))
    app.feed(Key("W"))
    app.step(dt=0)
    assert asked["value"] == "little-tune.mid"
    out = tmp_path / "again.mid"
    asked["then"](str(out))
    assert out.read_bytes()[:4] == b"MThd"
    t.song.title = "changed"
    app.feed(Key("F"))
    app.step(dt=0)
    asked["then"](str(mid))
    assert t.song.title == "little tune" and t.dirty
    asked["then"](str(tmp_path / "nothing.mid"))
    assert t.song.title == "little tune"
    app.feed(Key("ctrl+z"))
    app.step(dt=0)
    assert t.song.title == "changed"
