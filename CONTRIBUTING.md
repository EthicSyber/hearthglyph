# Contributing to hearthglyph

Thank you for wanting to help. Bug reports, fixes, new widgets, new card games and better docs are
all welcome. Bring your cinders.

## Reporting a bug or asking for something

Open an [issue](https://github.com/EthicSyber/hearthglyph/issues/new/choose) and pick the bug or
idea form. For a bug, the most useful things are:

- what you ran (a command, or a few lines of code),
- what you expected and what happened instead (paste the traceback, if there is one),
- `hearthglyph --version`, your Python version, your operating system and your terminal.

If you think you've found a security problem, please don't open a public issue. Report it
privately through the repository's **Security** tab ("Report a vulnerability").

## Setting up

```sh
git clone https://github.com/EthicSyber/hearthglyph.git
cd hearthglyph
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[gif]" pytest pyflakes
pytest -q
```

The `gif` extra (Pillow and fontTools) is only needed for recording GIFs and for the two tests
that cover it; without it those tests are skipped.

## Before you open a pull request

Run what CI runs:

```sh
pyflakes hearthglyph scripts examples tests
pytest -q
python -X warn_default_encoding -m pytest -q -W error::EncodingWarning
python scripts/make_reference.py --check
```

If the last one fails, run `python scripts/make_reference.py` to regenerate the API, command-line
and card-rules pages, and commit them. If you changed how something looks, regenerate the
pictures too: `python scripts/make_screenshots.py` for the stills and `python scripts/make_gifs.py`
for the animations (or `python scripts/make_gifs.py cards shop` for just some). After changing
Kindle's pictures in `docs/images/brand`, `python scripts/make_brand.py` makes the website's
version for each theme.

Then add a line to the **Unreleased** section of [CHANGELOG.md](CHANGELOG.md) saying what changed,
in words a user would understand.

## How the code is written

- **No dependencies.** hearthglyph runs on the Python standard library alone. Optional extras
  (like `gif`) are fine for optional features, but nothing at import time may need them.
- **Python 3.10 and later**, on macOS, Linux and Windows.
- **Games use only the public toolkit API.** If a game needs something the toolkit doesn't have,
  add it to the toolkit, with docs and tests, then use it from the game.
- **Errors** come from `HearthglyphException` (see `hearthglyph/errors.py`). Raise the most
  specific one that fits, with a `hint` when there's something the user can do about it.
- **Text files** are always opened with `encoding="utf-8"`; Windows otherwise uses the locale's
  encoding. The `-W error::EncodingWarning` run above catches a missing one.
- **Card games** must take all their randomness from `state.rng`, so a saved game can be replayed
  exactly. [Tutorial 7](docs/tutorials/07-card-game.md) shows how a game is put together.
- **Docstrings** on everything public: the API page is generated from them.

## Tests

Every change in behaviour comes with a test. Most tests run apps headlessly: `App(scene,
headless=(80, 24))`, then `app.feed(...)` keys and `app.step()` to get the screen as text. The
`pilot` and `snapshot` fixtures (from `hearthglyph.testing`) make that shorter. See
[TESTING.md](docs/TESTING.md) for what the suite covers and the checks worth doing by hand,
especially in a real terminal.

## Pull requests

Keep a pull request to one change, describe what it does and why, and say how you tested it. Small
ones are reviewed fastest. By contributing you agree that your work is released under the
project's [MIT licence](LICENSE).

Be kind in issues and reviews. Everyone here is building something, and even a little flame can
make a great fire.
