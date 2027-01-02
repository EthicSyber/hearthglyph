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
| 0.16 | real-time strategy: choosing units and their orders, moving as a crowd, fog of war and a minimap, harvesters and bases with power and a tech tree, weapons against armour, veterans and specialists, ships, kinds of ground and resources, a computer opponent at five levels, missions, superweapons and tower defence; every unit a pixel sprite up close, every building its own drawing, sounds from the synth; the unit and map editors; Ember Front, a strategy template and tutorial 25 |
| 0.17 | tactics and music: grid tactics with ten jobs, height, facing, ground and the weapon triangle in every strike, a forecast and a computer opponent; an isometric board up close with a pixel sprite for every unit, the white and black knights with their heroes and winged riders; the battle-map and job editors; Ember Banners, a tactics template and tutorial 26; songs for the synth, the tracker, and music under the games |
| 0.18 | sound: a fuller synth (FM, pitch drops, decay, tremolo, resonant filters that sweep) that stacks (a second oscillator, unison, power chords, drive, ring modulation, echo) and new sounds made with it; buses, ducking, limits and variation; sound from a place in the world, muffled through walls and ringing in rooms; ambience beds; music with intros, layers, changes on the bar and stingers; the tracker with effects, blocks, transposing, an instrument editor and MIDI; voices (blips, a made voice, the voice lab); waveforms, spectra, captions and mono; Ember Beat, the step sequencer, a rhythm template and tutorial 27 |
| 0.19 | arcade: Ember Fall, falling blocks whose full rows burn and whose cinders blast; Ember Hearth, a match-three that feeds a fire, with brands, firepots and blazes; Ember Drive, a road racer at night in a black car with ember lights; Ember Wing, a shoot-'em-up in a sci-fi ember ship with red lasers and wardens; templates for each (blocks, match, racer and shmup), a game made of one file |
| 0.20 | story and cards: visual novels written as plain text, the story editor and Hearth Kingdom: Lady Talos; stories and the games' menus in other languages, Spanish for everything; a deckbuilding engine and Lady Talos: Into the Moor, with arms and a forge; a metroidvania engine and Lady Talos: The Northern Deep; templates for a visual novel, a deckbuilder and a metroidvania; `hearthglyph pack`, a game in one file |
| 0.21 | online fighting: Ember Duel between two computers, hosting and joining from the menu or the command line, choosing together, rematches and replays; rollback for any game of two players, a quick signed link over UDP and a pretend bad line to try it on; your own fighters and stages sent across and checked; the fighter template online, tutorial 28 and a guide to playing across the internet |
| 0.22 | capture 2.0, the first of the security track: a fuller filter language, compiled for the kernel on macOS and Linux; capture on Windows through Npcap, on several interfaces at once and into files that rotate; conversations put back together, with web requests and files read out of them; TLS, QUIC and SSH handshakes with their fingerprints, and the devices on a network; what's worth a look, such as port scans, slow connections and call-home traffic; protocols described in a file and decoded live; tutorial 29 |
| 0.23 | network scanning: the devices on your own network and what they are, their open ports, what's running there and its version, without administrator rights; published weaknesses in those versions looked up, never tried, from a list made again every week; twenty-three safe checks with how to fix what they see, checks of your own as small files, and an editor that tries them on pretend devices; saved scans, what's new since last time, repeated scans and reports; tutorial 30 |
| 0.24 | firewall: the rules of Windows Firewall, macOS's application firewall and pf, and nftables read in one form; whether a connection would be let through, and by which rule; an audit for weak spots, with how to fix them; one rule file for every system, put in place so that it goes back by itself unless it's kept; published blocklists; what was stopped, from the firewall's log; a live filter on Linux that asks about each program; an editor for rule files that tries connections as you type, and a project template; tutorial 31 |
| 0.25 | logs, the core of a SIEM: logs of every kind read into the same fields, this computer's own as it happens, and Windows event logs on any computer; a store in one sqlite file, with searches, counts and charts over all of it, and a screen that shows what happened around an event; a collector that takes syslog from routers and other devices, and events from your other computers, encrypted; log formats of your own, with an editor and a project template; the opening menu in groups, with everything found by name; tutorial 32 |

## After 0.25

**Strategy, later:** a 3D view of the same game on the true-3D renderer: units as real models with
moving parts, or as pictures drawn from several sides standing in the 3D scene, chosen for each kind.

**Fighting, later:** tag-team and finishing moves.

**Sound on Windows, next:** several sounds at once, as on macOS and Linux. Today each new one cuts off
the last.

**Phones and tablets, alongside the releases:**
- on-screen keys for the play page: tap buttons for the keys a program asks for (enter, esc,
  the arrows, its own letters), drawn from its key hints, and a d-pad for games
- touch gestures: swipe for the arrows, long-press for a right-click, two fingers to scroll
- a phone layout for the play page: full screen in landscape, bigger cells, a smaller screen
  for programs that fit one
- the toolkit on phone terminals (Termux on Android, Blink and a-Shell on iOS): bigger targets
  to tap, layouts that fit a narrow screen, and the same touch gestures
- a play page you can install and use offline, with Python and hearthglyph kept on the device

## The security track

**0.26, SIEM detection and response:**
- Sigma detection rules tried on logs of any kind (built: `hearthglyph detect`)
- which rules can work on each computer, and what to turn on for the rest (built: `hearthglyph detect --coverage`)
- rules to start with, and the published ones fetched when you ask (built: `hearthglyph detect --update`)
- rules over several events: so many in so long, many different values, one thing and then another (built: part of `hearthglyph detect`)
- rules that watch as events are collected, with alerts kept beside the events (built: `hearthglyph logs --collect`, `hearthglyph detect --alerts`)
- a collector or forwarder that starts by itself when you sign in (built: `hearthglyph logs --collect --at-start`)
- a screen for alerts, with the events behind each, and exceptions for what's normal (built: `hearthglyph detect --alerts`)
- risk scores for each computer, account and address (built: `hearthglyph detect --risks`)
- threat intelligence: lists of known bad addresses, names, links and files (built: `hearthglyph detect --known-bad`)
- cases that gather alerts, events and notes, and save as a report (built: `hearthglyph detect --cases`)
- notifications of new alerts, on this computer or to a web address you choose (built: `hearthglyph detect --notify`)
- response playbooks that propose, never apply, without you (built: `hearthglyph detect --respond`, `hearthglyph firewall --block`)
- a workshop for rules of your own, tried on your own logs as you type (built: `hearthglyph detectedit`, `hearthglyph new --template detect`)
