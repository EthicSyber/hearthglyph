# hearthglyph: notes for Claude

A from-scratch terminal toolkit for Python with zero dependencies, plus workbenches, games and
libraries built on it. Repo: https://github.com/EthicSyber/hearthglyph (MIT, by EthicSyber).
The public plan is [docs/ROADMAP.md](docs/ROADMAP.md). The working log (every patch, push and
lesson) lives in the claude.ai project "hearthglyph" (`claude/hearthglyph-roadmap.md`), with the
rules kept out of the repo in `claude/hearthglyph-private-rules.md`; read both before starting
work, and record each push in the log.

## Rules

- **Zero dependencies.** Standard library only, Python 3.10 and newer, on macOS, Linux and
  Windows. Optional extras (`[gif]` uses Pillow and fontTools) are for tooling, never the package.
  No compiled extensions: pure Python, using ctypes only for system libraries.
- **Games and workbenches use only the public API.** Anything one needs goes into the toolkit
  with docs and tests first.
- **Each genre or tool:** an engine others can build on, a data format, a workshop of editors
  with a playtest key, a `hearthglyph new --template`, and a showcase, plus a tutorial and GIFs
  in its release.
- **Network and security tools are defensive.** Anything aimed outside your own network asks first
  (`--mine` on the command line); scans are rate-limited; no exploits and no password guessing.
  Features that need raw sockets say they need sudo, and fall back where they can.
- **Words:** never name other terminal UI libraries anywhere in the repo (code, docs, tests,
  commit messages). Of the author's other projects, only Brightkiln and Cindertrace may be
  mentioned. EthicSyber in the licence and URLs is fine. The exact list of names to avoid is kept
  outside the repo, in `claude/hearthglyph-private-rules.md`.
- **Writing style** in docs, docstrings and messages: plain, direct British English ("colour"),
  short sentences, no marketing words.

## Layout

```
hearthglyph/term/     the toolkit: rendering, input, widgets, layout, app, motion, images, effects,
                      and the `view` workbench (term/view.py)
hearthglyph/bench/    workbenches: decode, url (+ netcheck), http, colors, fx, ip, dns, mailauth,
                      headers, sockets, ports, scan (+ portscan, services, weaknesses, checks, checks_library, checktry,
                      checkedit, scanfile), firewall (+ allowed, audit, rulefile, apply, blocklist, fwlog, livefilter,
                      ruletry, ruleedit), logs (+ ownlog, evtx, logstore, logsearch + logsearch_ui, collect, forward, atstart, logformat,
                      formatedit), detect (+ sigma: the rules, correlate: those over several events, alerts + alerts_ui: rules that watch the store, and what's normal here, risk: who stands out, cases + cases_ui, knownbad + knownbad_ui: lists of known bad addresses, names and files, notify + notify_ui: being told of new alerts, respond + respond_ui + own_responses.yml: what to check and what could be done, rulesets: where they come from, and yours that are kept, tryrule: a rule tried on a sample, detectedit, coverage),
                      netwatch,
                      pcap, capture (each x.py + x_ui.py)
hearthglyph/cards/    card-game framework, its games (cards/games/) and online play
hearthglyph/realm/    RPG toolkit: maps, dialogue, events, rules, battles, tactics, adventures
hearthglyph/games/    the launcher, Kindle, Alien Chase, the showcase and shared game options
hearthglyph/scaffold.py, testing.py   `hearthglyph new` templates; the pytest plugin
hearthglyph/__main__.py   the `hearthglyph` command: TARGETS, argument groups, one handler each
docs/                 guides; API.md, CLI.md and GAMES.md are generated (don't edit by hand)
examples/             tutorials (tNN_*.py) and examples, tested by tests/test_examples.py
scripts/              make_reference.py, make_screenshots.py, make_gifs.py, make_site.py, make_weaknesses.py
site/                 the website's own files: assets/ (CSS, JS) and play/bridge.py (hearthglyph
                      in the browser, under Pyodide); make_site.py builds the rest from docs/
tests/                pytest; headless App and the `pilot`/`snapshot` fixtures
```

## Commands

```sh
python -m pytest -q                              # everything (~1650 tests)
python -m pyflakes hearthglyph tests scripts examples
PYTHONPATH=. python scripts/make_reference.py    # regenerate docs/API.md, CLI.md, GAMES.md
PYTHONPATH=. python scripts/make_reference.py --check
PYTHONPATH=. python scripts/make_screenshots.py  # docs/images/*.svg
python scripts/make_site.py --out _site          # the website (CI publishes it on GitHub Pages)
python scripts/make_weaknesses.py            # the published weaknesses `scan` knows (downloads 120 MB; .github/workflows/weaknesses.yml does it weekly)
PYTHONPATH=. python scripts/make_gifs.py ip dns  # docs/images/*.gif (needs '.[gif]')
```

Run the suite on Python 3.10 too before a release. If the environment sets
`PYTHONUNBUFFERED`, unset it for the suite (`env -u PYTHONUNBUFFERED`).

## Conventions and lessons

- A workbench is `bench/x.py` (logic, printable, tested without a screen) plus `bench/x_ui.py`
  (Scene). Screens take their sources as arguments (`ask=`, `lister=`, `prober=`...) so tests
  and GIFs run on made-up data. CLI: printing mode when `--format` is given or output isn't a
  terminal; the screen gets `mouse=not args.no_mouse, fps=args.fps, debug=args.debug,
  log_file=args.log`.
- `App` helpers: `run_in_thread(fn, on_done, on_error, name)`, `call_soon`, `every`, `replace`,
  `wait_until`, `copy`, `toast`. Headless: `App(scene, headless=(w, h))`, `feed`, `step`.
- Keymap ctrl keys run before widgets: don't bind TextArea's ctrl+a/e/d/k/z/h or TextInput's
  ctrl+a/b/d/e/f/k/u/w in a scene keymap.
- Python 3.10's argparse doesn't take positionals after flags: docs and tests put them first.
- Windows: use SO_EXCLUSIVEADDRUSE (SO_REUSEADDR shares ports); refusing a closed localhost port
  takes about 2 s; UDP sockets can raise ConnectionResetError.
- `Adventure(seed)` unregisters adventure content: register content after making one.
- GIF clips must be deterministic: seed randomness per thread, fake clocks, and make pretend
  servers answer after a short delay so frames don't race.
- Every change gets a CHANGELOG entry under `## [Unreleased]` (Keep a Changelog), and the README
  when users see it.

## Releasing

1. Version in `pyproject.toml` and `hearthglyph/__init__.py`; CHANGELOG `## [X.Y.Z] - date`
   with a summary, grouped entries and compare links; README and pyproject description and
   keywords up to date. The description is PyPI's summary: one line, 512 characters at most
   (tests/test_docs.py checks).
2. Full suite (3.13 and 3.10), `make_reference.py --check`, screenshots compared,
   `python -m build`, `twine check --strict dist/*`, install the wheel in a fresh venv, run the
   sdist's tests.
3. Tag `vX.Y.Z` and push the tag: `.github/workflows/release.yml` tests, builds, publishes to
   PyPI by trusted publishing (approve the `pypi` environment) and makes the GitHub release.
