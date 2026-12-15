# Changelog

All notable changes are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[semantic versioning](https://semver.org).

## [Unreleased]

### Added

- **A pixel-art map for Ashen Deep.** Every tile is a little picture: shaded broadleaf trees and
  pines, boulders, cottages with roofs, windows and doors, fences, wells, gravestones, ruins,
  rippling water and lava, swaying wheat, flickering campfires. Kindle, the villagers, chests and
  every monster stand on the map as sprites (skeletons look like skeletons), and nearer things
  overlap farther ones. The camera follows you; tiles are 4 or 6 pixels to fit the window; `v`
  switches back to the classic character map.
- **Alien Chase uses the same pixel world**: textured grass, and obstacles that are boulders, shaded
  trees and pines, all drawn back to front so things overlap properly. The aliens are now tall grey
  aliens like the one on the versus card: a bulb head, big slanted black eyes and long thin limbs,
  standing well above their square.
- `PixelCanvas` in the toolkit: compose overlapping pixel art in memory, then draw it two pixels per
  cell.

- **Quests in Ashen Deep**: eight people with their own quests (find, defeat N, or slay a named
  foe), a conversation box with portraits, a quest log (`j`), and rewards: gold, EXP, items and
  new gear (Dawn Charm, Ranger's Cloak, Guard's Crest, Dragonhide Mail). Sir Aldric, a knight
  from the sprite sheet, now guards Hearthstead's east road.
- **New monsters**: the Shade (resists weapons, weak to holy and fire), the Abomination, and
  **Ashmaw, the Cinder Dragon**, who replaces the Wyrm as the final boss. Named foes (Warchief
  Grub, the Bog Abomination) lead their own groups into battle.
- **Pixel art for every hero and monster** in battle (`realm.art`). The party stands opposite
  the enemies, and the hero choosing an action hops up a row.
- **Tiles that vary and animate** (`Tile.variants`, `Tile.anim`, `Tile.look`): ripple, flicker and
  sway. New tiles: crops, fences, wells, windows, graves, ruins, bog, reeds, dead trees, ash, ember
  vents and an anvil.
- **Sprite-sheet importer** (`scripts/import_sprites.py`): cuts each character out of a dark
  sprite sheet, scales it to terminal pixels in a small and a large size, and reduces its colours.
  It can also recolour them: each sprite's shading is mapped onto its own colour ramp, band by band.
  The dragon, ogre, wisp, skeleton, bat, Spore Cap, slime and shaman, Wren (now a bearded wizard),
  Tobin's portrait and Alien Chase's versus-card alien all use art imported from
  `assets/realm-sheet.jpg`, and battles show the large versions when the window has room.
- **The Wraith**: a hooded spectre that haunts the graves and the Deep. Like the Shade it shrugs
  off weapons, and it slows the whole party with Dread Wail.
- `spawn_group()` to build a fixed group of monsters, and a `"physical"` affinity that resists
  weapon damage.

### Changed

- The party leader is now **Kindle**, a flame-haired warrior (formerly Aldric), and the player on
  the map is a flickering ember `@`.
- The overworld is reworked: Hearthstead is a village with cottages, a well and a garden, plus
  Tobin's farm, the Hollow Graves with a ruined chapel, the Gloam Marsh, and Orla's forge camp.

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
