# Testing hearthglyph

This page is about testing hearthglyph itself. To test your own apps, see
[tutorial 10](tutorials/10-testing.md).

## Running the tests

```sh
pip install -e . pytest pyflakes
pytest -q
pyflakes hearthglyph scripts examples tests
```

The suite runs in seconds and needs no terminal: every app runs headless.

| File | Covers |
|---|---|
| `tests/test_term.py` | widths and graphemes, colours and downsampling, styles, markup, the input parser, buffers and diffing, layout, the app loop |
| `tests/test_widgets.py` | every widget's keys, mouse handling and drawing; focus groups; forms; inline tools without a TTY; SVG/HTML export |
| `tests/test_errors.py` | the exception hierarchy (single inheritance, no standard bases), translation, groups, collectors, registries, app error policies |
| `tests/test_cards.py` | cards and evaluators; every built-in game played to the end over many seeds; legality checks; drawing at each card size |
| `tests/test_realm.py` | geometry, field of view, pathfinding, connected dungeons and the battle engine |
| `tests/test_examples.py` | every tutorial example runs headless and does what its tutorial says |
| `tests/test_docs.py` | the generated docs are current, every relative link and `#anchor` resolves, and the version numbers agree |

## Generated docs

[API.md](API.md), [CLI.md](CLI.md) and [GAMES.md](GAMES.md) are generated from docstrings, the
command-line parser and the rulebooks. After changing any of those:

```sh
python scripts/make_reference.py            # rewrite them
python scripts/make_reference.py --check    # what CI runs; fails if they're out of date
```

The screenshots in `docs/images/` are made by driving each program headlessly and exporting SVG:

```sh
python scripts/make_screenshots.py
```

The animated GIFs come from the same headless runs, painted frame by frame (this one needs
Pillow, and fontTools for glyph fallback):

```sh
pip install pillow fonttools
python scripts/make_gifs.py                 # all of them
python scripts/make_gifs.py motion chase    # just these
```

They aren't checked in CI because fonts and timing would make them flaky. Regenerate them when
something visible changes.

## The pytest plugin

`hearthglyph/testing.py` is a pytest plugin, registered through the `pytest11` entry point, so
any project with hearthglyph installed gets the `pilot` and `snapshot` fixtures. This repo's
`tests/conftest.py` also loads it by name, so the tests work without installing. Its own tests
(`tests/test_testing.py`) run it from the outside with `pytester`: a missing snapshot fails,
`--snapshot-update` writes it, and a changed screen fails with a diff.

If you installed hearthglyph in editable mode before the plugin existed, run
`pip install -e .` again so pytest sees the entry point.

## Imported pixel art

Some realm sprites come from `assets/realm-sheet.jpg`. To change them, edit the sheet (or point
at a new one) and the `SHEET` table at the top of the script, then:

```sh
pip install pillow numpy scipy
python scripts/import_sprites.py assets/realm-sheet.jpg     # rewrites hearthglyph/realm/art_sheet.py
```

## Testing in a real terminal

Headless tests cover drawing and logic. A real TTY is needed to check the terminal handling
itself: raw mode, resizing, suspend and the bytes really sent. Before a release, check by hand:

1. `hearthglyph showcase` → **Inspector**: arrows with ctrl/alt/shift, function keys, a paste, a click, a drag, the wheel.
2. Resize the window while a card game is open; the table should re-layout and change card size.
3. Press ctrl+Z, run `fg`, and check the screen comes back intact.
4. Quit with ctrl+c from every target and check the shell prompt is normal (cursor shown, echo on).
5. `NO_COLOR=1 hearthglyph cards` and `HEARTHGLYPH_COLOR=16 hearthglyph realm`.
6. `hearthglyph view` a PNG and an animated GIF in a terminal with real pixels (iTerm2, kitty or
   WezTerm): the picture should be sharp, `ctrl+p` over it should show the palette readably, and
   the picture should come back when it closes. Then `HEARTHGLYPH_GRAPHICS=off` (half blocks) and
   `HEARTHGLYPH_COLOR=256` (dithered).
7. Run `python examples/t05_wizard.py | cat` to check the plain-text fallback.
8. On Windows, in Windows Terminal and in the old console window (run `conhost.exe` from Windows
   Terminal to get one): steps 1, 2, 4 and 5, then step 1 again with `HEARTHGLYPH_WINDOWS_INPUT=legacy`.

`tests/test_windows.py` runs the Windows console code on every platform against a simulated
`kernel32`, and CI runs the whole suite on Windows too. Text files are always opened with an explicit
`encoding="utf-8"` (Windows otherwise uses the locale's encoding); to check, run
`python -X warn_default_encoding -m pytest -q -W error::EncodingWarning`.
