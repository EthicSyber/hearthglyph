"""MIDI files in and out: a :class:`~hearthglyph.term.music.Song` written as a Standard MIDI File
any music program opens, and a MIDI file read back as a song for the tracker.

    data = song_to_midi(song)              # bytes, a type 1 MIDI file
    song = midi_to_song(Path("tune.mid").read_bytes())

Writing: a track for each channel, on its own MIDI channel (a channel of only drums goes on the
drum channel, 10), with each instrument as the nearest General MIDI one, and the cells' volumes as
how hard the notes are struck. A chord effect writes its notes too; slides and vibrato don't go.

Reading: the notes are put on the rows they fall nearest (``rows_per_beat`` to a beat), the drum
channel goes to the drums, and the rest of the parts to the lead, the harmony and the bass, by how
high they sit. Where a part plays several notes at once the lowest is written and the rest as a
chord above it. Four bars make a pattern, and a pattern heard again is played
again rather than copied, so the order shows the song's shape.
"""

from __future__ import annotations

import math
import struct

from ..errors import CorruptSaveError, HearthValueError
from .music import CHANNELS, MAX_SECONDS, Song, parse_cell

__all__ = ["song_to_midi", "midi_to_song", "GM_PROGRAMS", "GM_DRUMS"]

#: The nearest General MIDI program (0-127) for each ready-made instrument.
GM_PROGRAMS = {"lead": 80, "square": 80, "soft": 81, "bell": 14, "pluck": 45, "bass": 38, "power": 29, "pad": 89}
#: The General MIDI drum (on channel 10) for each ready-made drum, and back.
GM_DRUMS = {"kick": 36, "snare": 38, "hat": 42, "tom": 45}
_DRUM_BACK = {35: "kick", 36: "kick", 37: "snare", 38: "snare", 39: "snare", 40: "snare", 41: "tom", 43: "tom",
              45: "tom", 47: "tom", 48: "tom", 50: "tom"}
_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
PPQ = 96


def _number(freq: float) -> int:
    return max(0, min(127, round(69 + 12 * math.log2(freq / 440.0))))


def _name(number: int) -> str:
    number = max(12, min(119, number))
    return f"{_NAMES[number % 12]}{number // 12 - 1}"


def _vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def _track(events: list[tuple[int, int, bytes]]) -> bytes:
    """A track chunk from ``(tick, order, data)``: offs (order 0) before ons (1) at a tick."""
    body, last = bytearray(), 0
    for tick, _, data in sorted(events, key=lambda e: (e[0], e[1])):
        body += _vlq(tick - last) + data
        last = tick
    body += _vlq(0) + b"\xff\x2f\x00"
    return b"MTrk" + struct.pack(">I", len(body)) + bytes(body)


def song_to_midi(song: Song) -> bytes:
    """``song`` (its intro, then its order once) as a type 1 Standard MIDI File."""
    order = [*song.intro, *song.order]
    rows = song.rows(order)
    step = PPQ // song.rows_per_beat if PPQ % song.rows_per_beat == 0 else None
    ppq = PPQ if step else song.rows_per_beat * 24
    step = step or 24
    tempo = round(60_000_000 / song.bpm)
    title = (song.title or "song").encode("utf-8")[:120]
    head = [(0, 0, b"\xff\x03" + _vlq(len(title)) + title),
            (0, 0, b"\xff\x51\x03" + tempo.to_bytes(3, "big")),
            (0, 0, b"\xff\x58\x04" + bytes([min(255, song.beats), 2, 24, 8]))]
    tracks = [_track(head)]
    kit = song.kit
    free = [c for c in range(16) if c != 9]
    for ch, channel_name in enumerate(song.channels):
        cells = [parse_cell(song.patterns[p][r][ch], song.defaults[ch], kit) for p, r in rows]
        notes = [c for c in cells if c.kind == "note"]
        if not notes:
            continue
        drums = all(c.freq is None for c in notes)
        mc = 9 if drums else free[ch % len(free)]
        name = channel_name.encode("utf-8")[:60]
        events = [(0, 0, b"\xff\x03" + _vlq(len(name)) + name)]
        if not drums:
            events.append((0, 0, bytes([0xC0 | mc, GM_PROGRAMS.get(song.defaults[ch], 80)])))
        sounding: list[int] = []
        program = song.defaults[ch]

        def off(at: int) -> None:
            for n in sounding:
                events.append((at, 0, bytes([0x80 | mc, n, 0])))
            sounding.clear()
        for i, cell in enumerate(cells):
            at = i * step
            if cell.kind == "empty":
                continue
            off(at)
            if cell.kind == "off":
                continue
            vel = max(1, min(127, round(cell.volume / 9 * 112)))
            if cell.freq is None:                       # a drum on its own pitch
                n = GM_DRUMS.get(cell.instrument, 39)
                events.append((at, 1, bytes([0x90 | mc, n, vel])))
                events.append((at + step, 0, bytes([0x80 | mc, n, 0])))
                continue
            if not drums and cell.instrument != program:
                program = cell.instrument
                events.append((at, 1, bytes([0xC0 | mc, GM_PROGRAMS.get(program, 80)])))
            base = _number(cell.freq)
            chord = next((v for k, v in cell.effects if k == "chord"), ())
            for n in [base, *(base + int(x) for x in chord)]:
                n = max(0, min(127, n))
                events.append((at, 1, bytes([0x90 | mc, n, vel])))
                sounding.append(n)
        off(len(cells) * step)
        tracks.append(_track(events))
    return b"MThd" + struct.pack(">IHHH", 6, 1, len(tracks), ppq) + b"".join(tracks)


# ------------------------------------------------------------------ reading
def _read(data: bytes) -> tuple[int, float, int, list[tuple[int, int, int, int, int, int]], dict[int, str]]:
    """``(ticks a beat, bpm, beats a bar, notes, track names)``, each note ``(track, channel,
    start, end, number, velocity)``."""
    if data[:4] != b"MThd" or len(data) < 14:
        raise CorruptSaveError("that isn't a MIDI file")
    length, fmt, count, division = struct.unpack(">IHHH", data[4:14])
    if fmt > 1:
        raise CorruptSaveError("only type 0 and 1 MIDI files can be read", value=fmt)
    if division & 0x8000:
        raise CorruptSaveError("MIDI files timed in frames (SMPTE) can't be read")
    pos, bpm, beats, notes, names = 8 + length, 120.0, 4, [], {}
    for t in range(count):
        if data[pos:pos + 4] != b"MTrk":
            raise CorruptSaveError(f"track {t + 1} of the MIDI file isn't right")
        size = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        i, end, tick, status = pos + 8, pos + 8 + size, 0, 0
        held: dict[tuple[int, int], tuple[int, int]] = {}
        while i < end:
            delta = 0
            while True:
                b = data[i]
                i += 1
                delta = (delta << 7) | (b & 0x7F)
                if not b & 0x80:
                    break
            tick += delta
            b = data[i]
            if b & 0x80:
                status, i = b, i + 1
            if status == 0xFF:
                kind, i = data[i], i + 1
                n = 0
                while True:
                    b = data[i]
                    i += 1
                    n = (n << 7) | (b & 0x7F)
                    if not b & 0x80:
                        break
                body, i = data[i:i + n], i + n
                if kind == 0x51 and len(body) == 3 and bpm == 120.0:
                    bpm = 60_000_000 / int.from_bytes(body, "big")
                elif kind == 0x58 and body:
                    beats = body[0] or 4
                elif kind == 0x03:
                    names.setdefault(t, body.decode("utf-8", "replace").strip().lower())
            elif status in (0xF0, 0xF7):
                n = 0
                while True:
                    b = data[i]
                    i += 1
                    n = (n << 7) | (b & 0x7F)
                    if not b & 0x80:
                        break
                i += n
            else:
                kind, ch = status & 0xF0, status & 0x0F
                size2 = 1 if kind in (0xC0, 0xD0) else 2
                args, i = data[i:i + size2], i + size2
                if kind == 0x90 and args[1] > 0:
                    held[(ch, args[0])] = (tick, args[1])
                elif kind in (0x80, 0x90):
                    begun = held.pop((ch, args[0]), None)
                    if begun:
                        notes.append((t, ch, begun[0], tick, args[0], begun[1]))
        for (ch, n), (start, vel) in held.items():
            notes.append((t, ch, start, tick, n, vel))
        pos = end
    return division, bpm, beats, notes, names


def midi_to_song(data: bytes, rows_per_beat: int = 4, title: str = "") -> Song:
    """A MIDI file as a song of four channels (lead, harmony, bass, drums), ``rows_per_beat``
    rows to a beat; cut at the longest a song can be.

    :raises CorruptSaveError: it isn't a MIDI file this can read
    """
    try:
        ppq, bpm, beats, notes, track_names = _read(bytes(data))
    except (IndexError, struct.error) as e:
        raise CorruptSaveError("the MIDI file ends before it should", cause=e) from e
    if not notes:
        raise CorruptSaveError("there are no notes in that MIDI file")
    bpm = max(20.0, min(400.0, bpm))
    per_row = ppq / rows_per_beat
    row_of = lambda tick: int(round(tick / per_row))                         # noqa: E731
    seconds = 60.0 / bpm / rows_per_beat
    limit = int(MAX_SECONDS / seconds)
    total = min(limit, max(max(row_of(n[3]) for n in notes), max(row_of(n[2]) for n in notes) + 1))
    bar = rows_per_beat * beats
    total = max(bar, math.ceil(total / bar) * bar)
    total = min(total, limit // bar * bar or bar)
    parts: dict[tuple[int, int], list] = {}
    for n in notes:
        parts.setdefault((n[0], n[1]), []).append(n)
    drums = [n for key, group in parts.items() if key[1] == 9 for n in group]
    tunes = sorted((g for key, g in parts.items() if key[1] != 9),
                   key=lambda g: -sum(x[4] for x in g) / len(g))              # highest first
    if len(tunes) > 3:                                   # the busiest three, kept high to low
        busiest = sorted(tunes, key=len, reverse=True)[:3]
        tunes = [g for g in tunes if any(g is b for b in busiest)]
    names = [c for c, _ in CHANNELS]
    slots: dict[str, list] = {"lead": [], "harmony": [], "bass": []}
    named = {track_names.get(g[0][0]) for g in tunes}
    if len(tunes) <= 3 and named <= set(slots) and len(named) == len(tunes):    # written by us: by name
        for g in tunes:
            slots[track_names[g[0][0]]] = g
    elif len(tunes) == 1:
        slots["lead"] = tunes[0]
    elif len(tunes) == 2:
        slots["lead"], slots["bass"] = tunes
    elif tunes:
        slots["lead"], slots["harmony"], slots["bass"] = tunes
    grid = [[""] * 4 for _ in range(total)]
    for c, name in enumerate(names[:3]):
        _place(grid, c, slots[name], row_of, total)
    for n in sorted(drums, key=lambda x: (x[2], -x[5])):
        r = row_of(n[2])
        if r < total and not grid[r][3]:
            drum = _DRUM_BACK.get(n[4], "hat")
            vol = max(1, min(9, round(n[5] / 112 * 9)))
            grid[r][3] = drum + ("" if vol >= 9 else f" {vol}")
    size = bar * 4
    patterns: dict[str, list[list[str]]] = {}
    order, seen = [], {}
    for start in range(0, total, size):
        block = grid[start:start + size]
        key = repr(block)
        if key not in seen:
            seen[key] = _pattern_name(len(seen))
            patterns[seen[key]] = block
        order.append(seen[key])
    try:
        return Song(title=title, bpm=round(bpm, 2), rows_per_beat=rows_per_beat, patterns=patterns, order=order,
                    beats=max(1, min(16, beats)))
    except HearthValueError as e:
        raise CorruptSaveError(f"the MIDI file didn't make a song: {e}", cause=e) from e


def _pattern_name(i: int) -> str:
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return letters[i] if i < 26 else letters[i // 26 - 1] + letters[i % 26]


def _place(grid: list[list[str]], c: int, notes: list, row_of, total: int) -> None:
    """Write one part's notes in column ``c``: one note a row (the lowest, with the rest as a
    chord above it), ``off`` where it stops before the next."""
    at: dict[int, list] = {}
    for n in notes:
        r = row_of(n[2])
        if r < total:
            at.setdefault(r, []).append(n)
    starts = sorted(at)
    for k, r in enumerate(starts):
        group = sorted(at[r], key=lambda x: x[4])
        main = group[0]
        others = sorted({x[4] - main[4] for x in group[1:] if 0 < abs(x[4] - main[4]) <= 24})[:4]
        vol = max(1, min(9, round(main[5] / 112 * 9)))
        text = _name(main[4]) + ("" if vol >= 9 else f" {vol}") + (" +" + ",".join(map(str, others)) if others else "")
        grid[r][c] = text
        end = row_of(main[3])
        following = starts[k + 1] if k + 1 < len(starts) else total
        if r < end < following and end < total:
            grid[end][c] = "off"
