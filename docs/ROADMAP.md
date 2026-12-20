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

## 0.12: pixels and light (being built)

Done:

- A pixel canvas from half blocks, quadrants, sextants and octants
- Field of view and shadows
- Post-processing: scanlines, vignette, fog, palette fades, wipes, day and night
- Text effects: typewriter, wave, shake, pulse, rainbow, highlights
- Weather and animated tiles
- Cyber, retro-future and steampunk backgrounds and effects
- Isometric maps
- Sprite rotation, scaling and palette cycling
- Distortion: shockwaves, ripples, heat haze, underwater
- Mode 7 floors and pseudo-3D roads, with crashes
- Big title text and an announcer
- UI 2.0:
  - actions shared everywhere
  - menu bars and right-click menus
  - toolbars, tooltips and status bars
  - windows inside an app
  - smaller widgets
  - text selection
  - drag and drop
  - the editors given menus
  - a showcase tab
  - a desktop-style app tutorial
- A first-person sector engine, in the style of Doom and Dark Forces:
  - rooms of any shape with floor and ceiling heights, openings, sky, fog and looking up and down
  - walking with steps and ledges
  - textures, things standing about, and flickering lights
  - doors, lifts and triggers
  - dungeons drawn as text, and the dungeon editor (painted from above, with a live view from inside)
  - creatures, fighting and pickups, and Ember Crypt, a first-person crawl through three dungeons
  - a first-person template: `hearthglyph new NAME --template dungeon`

Still to do:

- A first-person tutorial
- The release: GIFs and the PyPI upload

## After 0.12

**0.13, fighting games** (in the spirit of the classic 3D and 2D fighters):
- frame data
- motion inputs, cancels, combos and throws
- fighters as data, with move, fighter and stage editors
- versus against a friend or the computer
- a training mode
- character select, costumes, an arcade ladder and replays
- a showcase game and tutorial
- later, online versus with rollback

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
