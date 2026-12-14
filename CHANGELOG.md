# Changelog

All notable changes are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[semantic versioning](https://semver.org).

## [Unreleased]

### Changed

- **Alien Chase** is now drawn in pixel art instead of emoji, with an animated intro: a UFO flies
  in and beams the aliens down one by one, then a "Kindle vs Aliens" card. The hero is Kindle,
  a little flame that flickers, and burns down to ash if an alien catches it. Steps slide
  smoothly, aliens idle-bob, and caught aliens burst into sparkles. Sprites come in two sizes
  to fit the window; any key skips the intro.

## [0.1.0] - 2026-12-14

The first release.

### Added

- **Kindle**, the mascot, animated in pixel art on the title screen, and `draw_pixels` for
  two-pixels-per-cell sprites.

- **Terminal toolkit** (`hearthglyph.term`), written from scratch with no dependencies:
  - raw input with SGR mouse, bracketed paste, focus events and the kitty keyboard protocol
  - grapheme-aware widths, truecolor with downsampling to 256, 16 or no colours
  - diffing renderer with synchronized output; markup; `Rect` layout; themes
  - scene-stack apps with headless mode, error policies, a debug overlay and SVG/HTML screenshots
  - restores the terminal on exit, on exceptions and across suspend/resume
- **Widgets:** text input and editor, buttons, checkboxes, switches, radio groups, dropdowns,
  sliders, tables, trees, tabs, split panes, scroll views, forms with validators, progress bars,
  spinners, charts, dialogs and focus groups.
- **Inline tools** for scripts: `prompt`, `confirm`, `choose`, `track`, `spinner`, `Live`,
  table, tree and panel printers, all falling back to plain text without a terminal.
- **Errors:** one `HearthglyphException` family with single inheritance, carried causes, hints
  and context, composite `HearthErrorGroup`, `ErrorCollector`, and conversion helpers.
- **Card framework** (`hearthglyph.cards`): rules objects, `GameBuilder`, a trick-taking engine
  and a card table with three card sizes. Eleven games: Texas Hold'em, Blackjack, Jacks or
  Better, Hearts, Spades, Crazy Eights, Go Fish, Klondike (draw 1 and 3), FreeCell and War.
- **Realm** (`hearthglyph.realm`): tile maps, field of view, A*, BSP dungeons and caves, AI
  brains, an RPG model and an active-time battle engine, with the short adventure *Ashen Deep*.
- **Docs:** getting started, ten tutorials with runnable examples, a cookbook, a reference, and
  generated API, CLI and game-rules pages.

[Unreleased]: https://github.com/EthicSyber/hearthglyph/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/EthicSyber/hearthglyph/releases/tag/v0.1.0
