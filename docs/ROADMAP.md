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
| 0.14 | worlds and minds: pathfinding, procedural generation, behaviour trees and utility AI, loot with rarities and affixes, generated names, overworlds and towns, quests and townsfolk's days; a turn-based roguelike engine, Ember Delve, a roguelike template, the monster and loot editors; Ashen Deep on the new field of view, generation and pathfinding |
| 0.15 | true 3D: a software renderer with textures, lamps and fog; models with moving parts as OBJ files, the model viewer and model editor; worlds to walk, climb and jump in, with props, skies, doors and lifts; 3D levels as files and the 3D level editor; first-person fighting with kinds of damage, summoners and keys carried; weapons and enemies as an armoury with its editor and arena; Ember Hold, a shooter template and tutorial 24; the website, with the toolkit playing in the browser |

## Being built: 0.16, real-time strategy

Done:
- choosing units (a click, a box, every one of a kind, control groups) and their orders: move,
  attack, attack-move, patrol, guard, hold and stop, waypoints and rally points, `hearthglyph rts`
- moving as a crowd: formations, a shared flow field, steering round each other, keeping together
- fog of war and a minimap you can click
- money, harvesters and bases: buildings on the grid, power, production and a tech tree, as data
- fighting: kinds of unit and armour, ranges, shots and turrets
- weapons and armours of your own, kept with the kinds of unit in one rules file
- the computer's side: build orders, scouting, attack waves, how hard it is
- veterans, watching the computer play both sides, and words for units, weapons and armour
- the unit editor: units, buildings, weapons, armours and the tech tree, with who beats whom and a
  trial fight, `hearthglyph unitedit`
- maps of your own as data, made fair by mirroring, and the skirmish map editor, `hearthglyph rtsmap`
- kinds of ground as data: swamp, lava and volcanic rock, ash, snow and ice, desert sand, shallows
  and cliffs, with your own in the rules file
- resources: ore, gold and crystal, stores beside money, and kinds that cost more than money
- ships and a shipyard, and hovercraft that cross land and water alike
- missions: a briefing, objectives and triggers, as data, `hearthglyph mission`
- superweapons: the storm spire, which charges and then strikes anywhere
- tower defence: towers beside a winding road, waves, lives and bounties, `hearthglyph defence`
- specialists: medic, sniper, rocketeer, hacker, APC that carries soldiers, buggy, and the armory
- up close: zoom in to pixel sprites for every unit (standing, moving, firing, dying), shot looks,
  muzzle flashes, hits, smoke and blasts
- a drawing for each building, burning when hurt; a siege tank and a glass-tanked harvester
- sounds made by the synth: shots, hits, deaths, clicks, things made and warnings
- Ember Front, the showcase: a campaign of four missions and skirmishes, `hearthglyph front`
- a strategy template (`hearthglyph new --template strategy`) and tutorial 25

To do:
- a 3D view of the same game, on the true-3D renderer: units as real models with moving parts,
  or as pictures drawn from several sides standing in the 3D scene (cheaper to draw and to make),
  chosen for each kind

## After 0.16

**Fighting, later:** online versus with rollback netcode, tag-team and finishing moves.

**Phones and tablets, alongside the releases:**
- on-screen keys for the play page: tap buttons for the keys a program asks for (enter, esc,
  the arrows, its own letters), drawn from its key hints, and a d-pad for games
- touch gestures: swipe for the arrows, long-press for a right-click, two fingers to scroll
- a phone layout for the play page: full screen in landscape, bigger cells, a smaller screen
  for programs that fit one
- the toolkit on phone terminals (Termux on Android, Blink and a-Shell on iOS): bigger targets
  to tap, layouts that fit a narrow screen, and the same touch gestures
- a play page you can install and use offline, with Python and hearthglyph kept on the device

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
