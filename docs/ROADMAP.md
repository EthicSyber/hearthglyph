# Roadmap

Where hearthglyph has been and where it's going. Each release is built a step at a time, each
step with its docs and tests, and ends with a tutorial, GIFs and a release on PyPI. The order
of steps inside a release can change as it's built. [CHANGELOG.md](../CHANGELOG.md) says what each
release actually holds.

## Rules every release keeps

- **Zero dependencies:** the standard library only, Python 3.10 and newer, on macOS, Linux and
  Windows, pure Python.
- **Games and tools use only the public API.** Anything a game needs goes into the toolkit first,
  with docs and tests.
- **Every genre gets the full set:** an engine others can build on, a folder format so a game is
  mostly data, a workshop of editors with a playtest key, a `hearthglyph new --template`, and a
  showcase game built only on the public API, plus a tutorial.
- **Security tools are defensive:** anything aimed outside your own network asks first, scans
  are rate-limited, and there are no exploits and no password guessing.

## Released

| Version | What it brought |
|---|---|
| 0.3 | storage and history, saves and a pause menu, the command palette and widgets, recording and a pytest plugin, tile and map editors, the Drowned Vault, async and networking, online card games (Euchre, Gin Rummy, Cribbage and more), Windows input |
| 0.4 | data viewers, a process panel and jobs, logs and diffs, keymaps, charts, layouts and forms; workbenches for decoding, URLs, HTTP and a health dashboard |
| 0.5 | map zoom, outlined heroes, townsfolk, the sprite editor, the colour library and painting tools |
| 0.6 | adventures as folders, the adventure editor, the Ember Mine, inns, spectators and rematches |
| 0.7 | images (PNG and GIF, real pixels where the terminal has them), motion, light, particles and effects, battle effects, walking frames, custom tiles |
| 0.8 | the RPG: branching dialogue, a damage model, adventure content and events, shops, tactics and phases, rows, limits and combos, turns and statuses |
| 0.9 | network tools: ip, dns, headers, sockets, ports, netwatch and pcap with live capture |
| 0.10 | engine foundations: a fixed-step loop, entities, physics, held keys, cameras, animation, developer tools, scripts, replays, settings and achievements; the platformer template, level editor and Ember Climb |
| 0.11 | effects and sound: particles 2.0, ready-made particles, abilities as data, a synth and sound maker, sound in the games, the FX editor and Ember Arena |
| 0.12 | pixels and light: a pixel canvas to eight dots a cell, field of view, post-processing, text effects, weather, cyber, retro and steampunk looks, isometric maps, sprites that turn, distortion, Mode 7 and pseudo-3D roads, big text; UI 2.0 (menus, toolbars, windows, drag and drop, selection); a first-person sector engine, dungeons drawn as text, the dungeon editor, Ember Crypt and a first-person template |
| 0.13 | fighting games: frame data, motions, cancels, combos, juggles, throws and supers; versus against the computer or a friend, stages with parallax, a sidestep lane, training, character select, an arcade ladder, combo trials and replays; the frame-data lab and the move, fighter and stage editors; Ember Duel and a fighter template |

## 0.14: worlds and minds (being built)

Done:

- pathfinding: A*, Dijkstra maps and flow fields, for chasing, fleeing and flanking
- procedural generation: rooms and corridors, caves, noise terrain and wave function collapse,
  all seeded, with a generator lab
- behaviour trees and utility AI, with a gallery of guards and goblins
- loot tables with rarities and random affixes, with a gallery of the odds
- generated names, overworlds with towns and roads, and towns laid out street by street
- quests made from templates, and townsfolk with daily schedules
- Ember Delve, a roguelike under a town, on a turn-based roguelike engine
- a roguelike template made of files, and the monster and loot editors
- tutorial 23, a roguelike of your own
- Ashen Deep taking up the new field of view, generation and pathfinding

Still to do:

- the 0.14 release

## After 0.14

**Fighting, later:** online versus with rollback netcode, tag-team and finishing moves.

**0.15, true 3D:**
- a software polygon renderer on the pixel canvas
- a model format
- a 3D level editor
- a first-person shooter template and showcase

**0.16, real-time strategy:**
- selection and commands
- moving large groups
- fog of war and a minimap
- bases and economy
- combat
- a computer opponent
- missions and a skirmish editor
- a skirmish showcase

**0.17, music and tactics:**
- a tracker for chiptune songs
- tactics with height, facing and classes
- a grid tactics showcase

**0.18, arcade:** a shoot-'em-up, an Out Run style racer, falling-block and match-3 puzzles, and their templates.

**0.19, story and cards:** a deckbuilder, a metroidvania, a visual novel, translations, and packing a game into a single file.

## The security track

**0.20, capture 2.0:**
- filters compiled for the kernel
- Windows capture
- stream reassembly
- more decoders (TLS, QUIC, HTTP/2 and more)
- expert analysis and anomaly checks
- a dissector kit

**0.21, scanning and scripts:**
- host discovery
- port scans and service detection
- a scripting engine with a library of safe checks
- scan diffs and exports

**0.22, firewall:**
- reading the rules of pf, nftables and Windows Firewall in one form
- an audit and a "would this be allowed?" simulator
- one rule language
- safe apply with rollback
- blocklists and logs
- a live packet filter on Linux
- per-application rules

**0.23, SIEM core:**
- ingest from files, syslog, journald, the macOS log and Windows event logs
- parsing into common fields
- storage on sqlite with search
- a forwarder

**0.24, SIEM detection and response:**
- detection rules, including Sigma
- correlation and risk scores
- threat intelligence
- alerts and cases
- notifications and response playbooks that propose, never apply, without you
