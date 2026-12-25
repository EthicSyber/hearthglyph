"""Sound in the world: distance, walls, muffling, rooms and ambience."""
import pytest

from hearthglyph.errors import HearthValueError
from hearthglyph.term.ambience import BEDS, Ambience, Bed, Extra, seamless
from hearthglyph.term.sound import (RATE, ROOMS, Player, Sound, hear, muffled, read_wav, render, reverb, room_shape,
                                    walls_between)


def crossings(samples) -> int:
    return sum(1 for a, b in zip(samples, samples[1:]) if (a < 0) != (b < 0))


def peak(samples) -> float:
    return max(abs(v) for v in samples)


def test_hearing_falls_with_distance_and_leans_to_its_side():
    assert hear((0, 0), (0, 0)) == (1.0, 0.0)
    near, far = hear((5, 0), (0, 0), 30), hear((20, 0), (0, 0), 30)
    assert near[0] > far[0] > 0 and near[1] > 0 and far[1] == 1
    assert hear((-30, 0), (0, 0), 30) == (0.0, 0.0) and hear((0, -10), (0, 0))[1] == 0      # above: the middle
    assert hear((-6, 8), (0, 0), 20)[0] == pytest.approx(0.25)                              # halfway: a quarter


def test_walls_between_count_what_the_line_crosses():
    wall = {(3, y) for y in range(-5, 6)} | {(6, 0)}
    solid = lambda x, y: (x, y) in wall                                                     # noqa: E731
    assert walls_between((0, 0), (8, 0), solid) == 2 and walls_between((0, 0), (2, 0), solid) == 0
    assert walls_between((3, 0), (6, 0), solid) == 0                                        # not the ends
    assert walls_between((0, 2), (5, -2), solid) == 1


def test_muffling_cuts_the_highs_and_rooms_ring():
    hiss = render(Sound(wave="noise", freq=11000, sustain=0.5, release=0))
    behind = muffled(hiss, 500)
    assert crossings(behind) * 4 < crossings(hiss) and len(behind) == len(hiss)
    clap = render(Sound(wave="noise", freq=8000, sustain=0.02, release=0.02, volume=0.8))
    small, big = reverb(clap, 0.15, 0.3), reverb(clap, 0.95, 0.4)
    assert len(clap) < len(small) < len(big)
    after = int(0.3 * RATE)
    assert peak(big[after:after + 2000]) > peak(small[after:after + 2000])                  # the cave rings on
    assert peak(big[-500:]) < 0.02 and list(reverb(clap, 0.5, 0)) == list(clap)
    assert room_shape("cave") == ROOMS["cave"] and room_shape(None) == (0, 0) and room_shape((0.2, 0.1)) == (0.2, 0.1)
    for bad in ("ballroom", (2, 0.5)):
        with pytest.raises(HearthValueError):
            room_shape(bad)


def test_playing_from_a_place(tmp_path):
    heard = []
    p = Player(command=heard.append, enabled=True, folder=tmp_path)
    beep = Sound(wave="square", freq=600, sustain=0.1, release=0, volume=1)
    assert p.play_at(beep, (0, 0), (0, 0))
    assert p.play_at(beep, (10, 0), (0, 0), reach=20)
    near, far = (read_wav(h)[0] for h in heard)
    assert peak(far) == pytest.approx(0.25, abs=0.02) and peak(near) == pytest.approx(0.707, abs=0.02)   # centred
    assert read_wav(heard[1])[2] == 2                                                       # panned: stereo
    assert not p.play_at(beep, (40, 0), (0, 0), reach=30) and len(heard) == 2              # too far
    wall = lambda x, y: x == 2                                                              # noqa: E731
    assert p.play_at(beep, (4, 0), (0, 0), reach=1000, solid=wall)
    through = read_wav(heard[2])[0]
    left = through[0::2]
    assert peak(left) < 0.5 and crossings(left) < crossings(near) * 1.2                     # half as loud, softer edged
    p.place = "hall"
    p.play(beep)
    p.play(beep, room=None)
    assert len(read_wav(heard[3])[0]) > len(read_wav(heard[4])[0]) == len(render(beep))


def test_beds_loop_without_a_seam():
    ramp = [i / 1000 for i in range(1500)]
    loop = seamless(ramp, 1000 / RATE, 500 / RATE)
    assert len(loop) == 1000 and loop[0] == pytest.approx(1.0) and loop[-1] == pytest.approx(0.999)
    with pytest.raises(HearthValueError):
        seamless(ramp, 1, 1)
    for name, bed in BEDS.items():
        out = bed.render()
        assert len(out) == int(bed.seconds * RATE) and 0.05 < peak(out) <= 1, name
        biggest = max(abs(out[i + 1] - out[i]) for i in range(0, len(out) - 1, 7))
        assert abs(out[0] - out[-1]) <= biggest + 1e-6, name                               # no click going round
    with pytest.raises(HearthValueError):
        Bed("long", Sound(), seconds=12)


def test_ambience_loops_its_bed_and_plays_the_extras(tmp_path):
    now = [0.0]
    heard = []
    effects = Player(command=lambda p: None, enabled=True, folder=tmp_path / "fx", clock=lambda: now[0])
    amb = Ambience(Player(command=heard.append, enabled=True, folder=tmp_path, clock=lambda: now[0]),
                   clock=lambda: now[0], follows=effects, seed=1)
    tick = Sound(wave="square", freq=2000, sustain=0.01, release=0.01, name="tick")
    bed = Bed("hum", Sound(wave="sine", freq=110, volume=0.5), seconds=2, extras=(Extra(tick, (0.2, 0.4), 1, 1, 0),))
    assert amb.play(bed) and amb.playing and len(heard) == 1
    assert amb.play(bed) and len(heard) == 1                                                # carries on
    for t in range(1, 21):
        now[0] = t * 0.1
        amb.update()
    loops = [h for h in heard if h.name.startswith("bed-")]
    ticks = len(heard) - len(loops)
    assert len(loops) == 2 and 4 <= ticks <= 10                                             # round again at 2 s
    effects.set_bus("ambience", 0.5)
    amb.update()
    assert heard[-1].name.startswith("bed-") and peak(read_wav(heard[-1])[0]) == pytest.approx(0.25, abs=0.01)
    amb.play("wind", fade_in=1)
    first = read_wav(heard[-1])[0]
    assert abs(first[0]) < 0.01 and amb.bed.name == "wind"
    amb.stop()
    assert not amb.playing
    with pytest.raises(HearthValueError):
        amb.play("thunderdome")
