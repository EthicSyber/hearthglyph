"""Held keys: the kitty keyboard protocol's repeats and releases, Windows key-up records, timing out
where neither exists, the App's held keys, and a game scene's keys each step."""
from __future__ import annotations

import io

import pytest

from hearthglyph.engine import GameScene
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Scene, ansi
from hearthglyph.term import winconsole as wc
from hearthglyph.term.held import HeldKeys, KeyFrame, key_name, names
from hearthglyph.term.keys import ALT, CTRL, SHIFT, Focus, InputParser, Key, KeyboardMode, KeyRelease
from hearthglyph.term.terminal import Terminal


def parse(s: str) -> list:
    return InputParser().feed(s)


# ------------------------------------------------------------------------------- parsing
@pytest.mark.parametrize("seq, event", [
    ("\x1b[97u", Key("a", 0, "a")),
    ("\x1b[97;1:1;97u", Key("a", 0, "a")),
    ("\x1b[97;2;65u", Key("A", 0, "A")),                       # shift+a types A
    ("\x1b[49;2;33u", Key("!", 0, "!")),                       # shift+1 types !
    ("\x1b[99;5u", Key("c", CTRL)),
    ("\x1b[120;3u", Key("x", ALT)),
    ("\x1b[13u", Key("enter", 0, "\n")), ("\x1b[9u", Key("tab", 0, "\t")), ("\x1b[27u", Key("escape")),
    ("\x1b[32;1;32u", Key("space", 0, " ")), ("\x1b[127u", Key("backspace")),
    ("\x1b[1;5:1D", Key("left", CTRL)), ("\x1b[A", Key("up")), ("\x1b[5;1:1~", Key("pageup")),
    ("\x1b[57441;2u", Key("left_shift", SHIFT)), ("\x1b[57376u", Key("f13")),
])
def test_kitty_presses(seq, event):
    (ev,) = parse(seq)
    assert isinstance(ev, Key) and ev == event and ev.text == event.text and not ev.repeat


def test_kitty_repeats_and_releases():
    rep, up = parse("\x1b[97;1:2;97u\x1b[97;1:3u")
    assert rep == "a" and rep.repeat and rep.base == "a"
    assert up == KeyRelease("a") and str(up) == "release a" and up != "a"
    assert parse("\x1b[49;2:3u") == [KeyRelease("1", SHIFT)]          # the key, not the character
    assert parse("\x1b[1;1:3A\x1b[1;5:2D\x1b[3;1:3~") == [KeyRelease("up"), Key("left", CTRL, repeat=True),
                                                          KeyRelease("delete")]
    assert parse("\x1b[1;1:2A")[0].repeat
    assert parse("\x1b[57447;1:3u") == [KeyRelease("right_shift")]
    assert parse("\x1b[65;1:3u") == [KeyRelease("a")]                  # letters held as lower case
    assert parse("\x1b[97;65u") == [Key("a")]                          # caps lock isn't a modifier


def test_kitty_mode_answer_and_bad_sequences():
    (mode,) = parse("\x1b[?27u")
    assert mode == KeyboardMode(27) and mode.releases and not KeyboardMode(1).releases
    assert parse("\x1b[?;u") == [] and parse("\x1b[;u") == [] and parse("\x1b[1114112u") == []
    assert parse("\x1b[97;1:9;99999999999u") == [Key("a", 0, "a")]    # odd fields: a plain press


def test_session_asks_for_releases_and_undoes_it():
    out = io.StringIO()
    t = Terminal(stream=out, infile=io.StringIO(), size=(20, 5))
    t._require_tty = lambda: False
    with t.session(key_releases=True):
        assert t.key_releases and t.in_session
    s = out.getvalue()
    assert ansi.KEYS_PUSH + ansi.KEYS_QUERY in s and s.index(ansi.KEYS_POP) > s.index(ansi.KEYS_PUSH)

    out = io.StringIO()
    t = Terminal(stream=out, infile=io.StringIO(), size=(20, 5))
    t._require_tty = lambda: False
    with t.session():
        assert ansi.KEYS_PUSH not in out.getvalue() and not t.key_releases
        t.enable_key_releases()
        t.enable_key_releases()                                         # once is enough
    assert out.getvalue().count(ansi.KEYS_PUSH) == 1 and ansi.KEYS_POP in out.getvalue()


# ------------------------------------------------------------------------------- windows
def rec(ch="", vk=0, state=0, down=True, repeat=1):
    return wc.KeyRecord(down, repeat, vk, ch, state)


def test_windows_key_records_become_presses_repeats_and_releases():
    d = wc.RecordDecoder(vt=False, keyboard=True)
    S, C = wc.SHIFT_PRESSED, wc.LEFT_CTRL_PRESSED
    altgr = wc.RIGHT_ALT_PRESSED | wc.LEFT_CTRL_PRESSED
    text, _ = d.decode([rec("a", 0x41), rec("a", 0x41), rec("a", 0x41, down=False),
                        rec("!", 0x31, S), rec("", 0x31, S, down=False),
                        rec(vk=0x26), rec(vk=0x26, down=False), rec(vk=0x10, state=S), rec(vk=0x10, down=False),
                        rec("\x03", 0x43, C), rec("\r", wc.VK_RETURN), rec(" ", wc.VK_SPACE, repeat=3),
                        rec("@", 0x51, altgr), rec(",", 0xBC), rec(vk=0x74, down=False), rec(vk=0xFF)])
    evs = parse(text)
    assert [str(e) for e in evs] == ["a", "a", "release a", "!", "release 1", "up", "release up",
                                     "shift+left_shift", "release left_shift", "ctrl+c", "enter",
                                     "space", "space", "space", "@", ",", "release f5"]
    assert [e.repeat for e in evs[:2]] == [False, True] and [e.repeat for e in evs[11:14]] == [False, True, True]


def test_windows_keyboard_mode_reads_records_not_sequences():
    import sys
    sys.path.insert(0, "tests")
    from test_windows import FakeKernel32, console, key
    k = FakeKernel32()
    c = console(k)
    c.set_raw(keyboard=True)
    assert not c.vt_input and c.decoder.keyboard
    assert not k.modes[101] & wc.ENABLE_VIRTUAL_TERMINAL_INPUT
    k.push(key("a", vk=0x41))
    k.push(key("a", vk=0x41, down=False))
    assert parse(c.read_text()[0]) == [Key("a", 0, "a"), KeyRelease("a")]
    c.set_raw()
    assert c.vt_input and not c.decoder.keyboard


# ------------------------------------------------------------------------------- held keys
def test_timing_out_where_there_are_no_releases():
    h = HeldKeys(hold=0.5, gap=0.15)
    h.feed(Key.parse("right"), 0.0)
    assert h.is_held("right") and "right" in h and h.axis("left", "right") == 1
    h.update(0.4)
    assert h.is_held("right")                                           # waiting for the first repeat
    h.feed(Key.parse("right"), 0.45)                                    # repeats start
    h.feed(Key.parse("right"), 0.54)
    h.update(0.65)
    assert h.is_held("right") and h.held_for("right") == pytest.approx(0.65)
    h.update(0.70)                                                      # 0.16 since the last repeat
    assert not h.is_held("right") and h.held_for("right") == 0
    h.feed(Key.parse("space"), 1.0)                                     # a tap
    h.update(1.51)
    assert not h.is_held("space") and not h.releases
    assert "timing out" in repr(h)


def test_a_key_silenced_by_another_is_latched():
    h = HeldKeys(latch=0.75)
    t = 0.0
    h.feed(Key.parse("right"), t)
    for _ in range(8):                                                 # running: right repeats
        t += 0.09
        h.feed(Key.parse("right"), t)
    t += 0.05
    h.feed(Key.parse("up"), t)                                         # jump: right goes quiet
    jump = t
    h.update(jump + 0.4)
    assert h.all_held("right", "up") and h.axis("left", "right") == 1
    h.update(jump + 0.74)
    assert h.is_held("right") and not h.is_held("up")                  # the tap has timed out
    h.update(jump + 0.76)
    assert not h.is_held("right")                                      # the latch has run out
    h.feed(Key.parse("right"), jump + 1.0)                             # pressing it again: as new
    assert h.is_held("right")


def test_other_keys_keep_a_latched_key_held_and_its_own_repeats_unlatch_it():
    h = HeldKeys()
    h.feed(Key.parse("right"), 0.0)
    h.feed(Key.parse("right"), 0.4)
    h.feed(Key.parse("space"), 0.5)                                    # right latched
    for t in (0.9, 1.3, 1.7):                                          # space repeats on and on
        h.feed(Key.parse("space"), t)
    h.update(2.3)
    assert h.is_held("right")                                          # 0.6 after the last event
    h.feed(Key.parse("right"), 2.35)                                   # its own repeats are back...
    h.update(2.6)
    assert not h.is_held("right")                                      # ...so the usual gap applies
    tap = HeldKeys()
    tap.feed(Key.parse("right"), 0.0)                                  # a tap, not a hold
    tap.feed(Key.parse("up"), 0.1)
    tap.update(0.55)
    assert not tap.is_held("right")                                    # never repeated: not latched


def test_turning_round_goes_the_way_of_the_last_key():
    h = HeldKeys()
    h.releases = True
    h.feed(Key.parse("right"), 0.0)
    h.feed(Key.parse("left"), 0.5)
    assert h.axis("left", "right") == -1 and h.frame().axis("left", "right") == -1
    h.feed(KeyRelease("left"), 0.6)
    assert h.axis("left", "right") == 1
    both = HeldKeys()
    both.releases = True
    both.feed(Key.parse("left"), 1.0)
    both.feed(Key.parse("right"), 1.0)                                 # the very same moment
    assert both.axis("left", "right") == 0
    with pytest.raises(HearthValueError):
        HeldKeys(latch=0)


def test_modifiers_and_letters_without_releases():
    h = HeldKeys()
    h.feed(Key.parse("ctrl+left"), 0)
    assert h.all_held("ctrl", "left") and h.is_held("ctrl+left") and not h.is_held("alt")
    h.feed(Key.parse("A"), 0)                                           # shift+a in an old terminal
    assert h.is_held("a") and h.is_held("A")
    assert key_name("ctrl+left") == "left" and key_name(Key("!", 0, "!", base="1")) == "1"
    assert names(["A", "ctrl+left", "up"]) == {"a", "left", "up"}
    assert not h.all_held()


def test_real_releases_turn_timing_out_off():
    h = HeldKeys()
    h.feed(KeyboardMode(27), 0)
    assert h.releases and "releases" in repr(h)
    h.feed(Key.parse("left"), 0)
    h.feed(Key.parse("up"), 0.1)
    h.update(5.0)
    assert h.all_held("left", "up") and h.held_for("left") == 5.0       # a diagonal, held as long as wanted
    h.feed(KeyRelease("left"), 5.1)
    assert h.held == {"up"} and h.axis("left", "right") == 0
    h.feed(Key("left_shift", SHIFT), 5.2)
    h.feed(Key("A", 0, "A", base="a"), 5.2)
    assert h.all_held("shift", "a", "left_shift") and h.held_for("shift") == 0
    h.feed(KeyRelease("a", SHIFT), 5.3)
    h.feed(KeyRelease("left_shift"), 5.3)
    assert h.held == {"up"}
    h.feed(Focus(False))                                                # the window lost focus
    assert h.held == frozenset()
    assert not h.feed("not a key") and h.feed(Focus(True)) is False


def test_frames_catch_taps_between_steps():
    h = HeldKeys()
    h.releases = True
    f0 = h.frame()
    h.feed(Key.parse("space"), 0)
    h.feed(KeyRelease("space"), 0.01)                                   # down and up between two steps
    h.feed(Key.parse("right"), 0.01)
    f1 = h.frame(f0)
    assert f1.tapped("space") and f1.let_go("space") and "space" not in f1
    assert f1.down("right") and f1.tapped("right") and f1.axis("left", "right") == 1
    h.update(0.5)
    f2 = h.frame(f1)
    assert not f2.pressed and not f2.released and f2.held_for("right") == pytest.approx(0.49)
    h.feed(Key("left_shift", SHIFT), 0.6)
    f3 = h.frame(f2)
    assert f3.tapped("shift") and "shift" in f3
    assert KeyFrame().axis("a", "b") == 0 and KeyFrame().held_for("x") == 0


def test_held_keys_settings():
    for bad in ({"hold": 0}, {"gap": 10}, {"hold": True}):
        with pytest.raises(HearthValueError):
            HeldKeys(**bad)


# --------------------------------------------------------------------------- in an App
class Menu(Scene):
    def __init__(self):
        self.seen = []

    def handle(self, ev):
        self.seen.append(ev)
        return True


class Releases(Menu):
    key_releases = True


def test_app_keeps_held_keys_and_passes_releases_only_to_scenes_that_ask():
    menu = Menu()
    app = App(menu, headless=(20, 5))
    app.term.feed("\x1b[?27u\x1b[1;1:1C\x1b[1;1:2C")
    app.step(dt=0.1)
    assert app.held.releases and app.held.is_held("right")
    assert menu.seen == [Key("right"), Key("right")]                      # repeats are keys as before
    app.term.feed("\x1b[1;1:3C")
    app.step(dt=0.1)
    assert not app.held.is_held("right") and len(menu.seen) == 2          # no release for a menu
    keen = app.push(Releases())
    app.term.feed("\x1b[97u\x1b[97;1:3u")
    app.step()
    assert keen.seen == [Key("a"), KeyRelease("a")]


def test_app_times_out_held_keys_on_its_own_clock():
    app = App(Menu(), headless=(20, 5))
    app.feed("left")
    app.step(dt=0.1)
    assert app.held.is_held("left")
    app.step(dt=0.5)
    assert not app.held.is_held("left")


# ---------------------------------------------------------------------- in a game scene
class Runner(GameScene):
    rate = 20

    def __init__(self):
        self.x = 0
        self.jumps = 0
        self.log = []

    def fixed_update(self, dt):
        self.x += self.keys.axis("left", "right")
        self.jumps += self.keys.tapped("space")
        self.log.append((self.tick, sorted(self.keys.held)))


def test_a_game_reads_keys_each_step_and_never_misses_a_tap():
    scene = Runner()
    assert scene.key_releases and scene.keys == KeyFrame()
    app = App(scene, headless=(20, 5), fps=20)
    app.term.feed("\x1b[?27u\x1b[1;1:1C")
    app.step(frames=5)
    assert scene.x == 5
    app.term.feed("\x1b[32;1:1;32u\x1b[32;1:3u")                         # a tap within one frame
    app.step()
    assert scene.jumps == 1 and scene.x == 6
    app.term.feed("\x1b[1;1:3C")
    app.step(frames=3)
    assert scene.x == 6 and scene.log[-1] == (8, [])


def test_mouse_sessions_report_drags_by_default():
    """Dividers, sliders and painting need the moves while a button is held (mode 1002)."""
    for asked, mode in ((True, "drag"), ("click", "click"), ("all", "all")):
        out = io.StringIO()
        t = Terminal(stream=out, infile=io.StringIO(), size=(20, 5))
        t._require_tty = lambda: False
        with t.session(mouse=asked):
            pass
        s = out.getvalue()
        assert ansi.mouse_on(mode) in s and s.index(ansi.mouse_off(mode)) > s.index(ansi.mouse_on(mode))


def test_a_latch_can_be_cut_short_for_first_person_walking():
    """Apple Terminal: walk (up repeating), then turn (left) after letting go of up. Latched, up
    would walk on as long as left repeats; with latch_max it's let go soon after."""
    def turn_after_walking(latch_max):
        h = HeldKeys(latch_max=latch_max)
        t = 0.0
        h.feed(Key("up"), t)
        while t < 1.0:                                   # up repeats for a second
            t += 0.05
            h.feed(Key("up", repeat=True), t)
            h.update(t)
        h.feed(Key("left"), t)                           # up let go, left held
        walked = 0.0
        while t < 3.0:
            t += 0.05
            h.feed(Key("left", repeat=True), t)
            h.update(t)
            if h.is_held("up"):
                walked = t - 1.0
        return walked

    assert turn_after_walking(None) >= 2.0                 # on and on
    assert turn_after_walking(0.4) == pytest.approx(0.4, abs=0.06)
    with pytest.raises(HearthValueError):
        HeldKeys(latch_max=-1)


def test_first_person_scenes_cut_the_latch_short():
    from hearthglyph.engine.dungeon import EMBER_CELLAR, DungeonWalk
    sc = DungeonWalk(EMBER_CELLAR, mode="quadrant")
    app = App(sc, headless=(60, 20))
    app.step(dt=0)
    assert app.held.latch_max == 0.4
