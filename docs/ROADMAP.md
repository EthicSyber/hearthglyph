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

## 0.13: fighting games (being built)

In the spirit of the classic 3D and 2D fighters.

Done:

- frame data: moves as startup, active and recovery frames, hit and hurt boxes, hitstun,
  blockstun, pushback, chip damage and hit-stop, and a lab to watch them frame by frame
- motion inputs, an input buffer, cancels, combos with damage scaling, juggles and throws
- fighters as files, with pictures posed from joint angles, drawn big on the pixel canvas
- the move editor: frame by frame, with every number, the boxes and the pictures
- the fighter editor: body, colours and build, poses, buttons and costumes
- versus against the computer (eight levels) or a friend: rounds, a timer, meter and supers
- stages with parallax (five built in) and a stage editor
- a sidestep lane for 3D-style fights, and moves that track
- a training mode: a dummy to set up, recordings, frame data and boxes on screen
- character select with portraits and costumes, and a sample roster of three
- an arcade ladder with a boss and endings
- combo trials, and fights saved as replays
- Ember Duel: four fighters and a boss in the Kindle world, made from files
- `hearthglyph new --template fighter`, and `FightGame` for a whole game from a folder of files
- tutorial 22, a fighting game of your own

Still to do:

- the release
- later, online versus with rollback

## After 0.13

**True 3D, its own release:**
- a software polygon renderer on the pixel canvas
- a model format
- a 3D level editor
- a first-person shooter template and showcase

**0.14, worlds and minds:**
- pathfinding (A*, Dijkstra maps, flow fields)
- procedural generation (BSP rooms, caves, wave function collapse, noise)
- behaviour trees and utility AI
- loot tables
- generated names, towns and quests
- a roguelike showcase

**0.15, real-time strategy:**
- selection and commands
- moving large groups
- fog of war and a minimap
- bases and economy
- combat
- a computer opponent
- missions and a skirmish editor
- a skirmish showcase

**0.16, music and tactics:**
- a tracker for chiptune songs
- tactics with height, facing and classes
- a grid tactics showcase

**0.17, arcade:** a shoot-'em-up, an Out Run style racer, falling-block and match-3 puzzles, and their templates.

**0.18, story and cards:** a deckbuilder, a metroidvania, a visual novel, translations, and packing a game into a single file.

## The security track

**0.19, capture 2.0:**
- filters compiled for the kernel
- Windows capture
- stream reassembly
- more decoders (TLS, QUIC, HTTP/2 and more)
- expert analysis and anomaly checks
- a dissector kit

**0.20, scanning and scripts:**
- host discovery
- port scans and service detection
- a scripting engine with a library of safe checks
- scan diffs and exports

**0.21, firewall:**
- reading the rules of pf, nftables and Windows Firewall in one form
- an audit and a "would this be allowed?" simulator
- one rule language
- safe apply with rollback
- blocklists and logs
- a live packet filter on Linux
- per-application rules

**0.22, SIEM core:**
- ingest from files, syslog, journald, the macOS log and Windows event logs
- parsing into common fields
- storage on sqlite with search
- a forwarder

**0.23, SIEM detection and response:**
- detection rules, including Sigma
- correlation and risk scores
- threat intelligence
- alerts and cases
- notifications and response playbooks that propose, never apply, without you
