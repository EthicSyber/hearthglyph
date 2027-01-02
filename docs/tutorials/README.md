# Tutorials

Each tutorial builds one complete program that you'll find, finished, in
[`examples/`](../../examples). They run in order, but any of them can be read on its own. Every
example is exercised by the test suite, so the code you see here works.

| # | Tutorial | You'll build | You'll learn |
|---|---|---|---|
| 1 | [Your first app](01-first-app.md) | a counter | scenes, the app loop, keys, drawing, markup, toasts |
| 2 | [Layout and widgets](02-layout-and-widgets.md) | a task list | `Rect` splits, panels, `Menu`, `TextInput`, `LogView`, focus |
| 3 | [Forms and validation](03-forms.md) | a sign-up form | `Form`, `Field`, validators, error groups, dialogs |
| 4 | [Data widgets](04-data-widgets.md) | a file explorer | `Tree` with lazy loading, `Table`, `SplitPane`, charts, OS errors |
| 5 | [Inline script tools](05-inline-tools.md) | a set-up wizard | `prompt`, `choose`, `confirm`, `track`, `spinner`, printers |
| 6 | [Errors](06-errors.md) | a walk-through script | the exception hierarchy, causes, groups, converting, your own errors |
| 7 | [Your own card game](07-card-game.md) | "Higher!" | `GameBuilder`, moves and effects, rulebooks, AI, simulation |
| 8 | [A trick-taking game](08-trick-taking.md) | Whist | `TrickGame` hooks, trumps, scoring, partnerships |
| 9 | [A tiny roguelike](09-roguelike.md) | a dungeon crawler | `bsp_dungeon`, field of view, AI brains, the battle engine |
| 10 | [Testing your app](10-testing.md) | tests for all of the above | headless apps, snapshots, screenshots, simulations |
| 11 | [Motion](11-motion.md) | a motion playground | easing, tweens, timelines, text effects, particles, transitions |
| 12 | [Saving and undo](12-saving.md) | a sketchpad | `Store`, migrations, damaged files, `Settings`, `History`, unsaved changes |
| 13 | [A notes app](13-notes.md) | a Markdown notes app | `Markdown`, `CodeView`, `pick_file`, the command palette, `DatePicker` |
| 14 | [Making maps](14-maps.md) | a dungeon for Ashen Deep | the map editor, the map file format, `GridEditor`, `ask_text` |
| 15 | [Background work and networking](15-network.md) | a LAN chat room | `spawn`, `run_in_thread`, timers, `listen`/`connect`, online card games |
| 16 | [A health dashboard](16-health.md) | a site monitor | `Table` columns, `LineChart`, `sparkline`, worker threads, `bench.http`, testing with fakes |
| 17 | [Your own battles](17-battles.md) | a pit fight | the battle engine with your own fighters, abilities, statuses, rules, foe tactics and screen; battle modes; balancing by simulation |
| 18 | [A platformer of your own](18-platformer.md) | Lantern Run | `GameScene`, entities and physics, `Controls`, brains, a scripted gate, the camera and parallax, a ghost of your best run, the level editor, testing a game |
| 19 | [An ability of your own](19-spells.md) | Ember Lance | a sound made by ear, ready-made particles changed and given behaviours, an ability as phases of cues, `Cast` with shake, hit-stop, flashes and sound, changing a ready-made ability, the FX editor |
| 20 | [A desktop-style app](20-desk.md) | the Lamp Office | menus, a toolbar, tooltips and right-click menus from one list of commands (`Chrome`), windows on a `Desktop`, `SortableList` and `DragDrop`, selection and the clipboard, files dropped on the terminal, a status bar, testing drags |
| 21 | [A first-person crawl of your own](21-crawl.md) | the Lamplit Cellar | a dungeon drawn as text, characters and pictures of your own in a legend, a creature (`Kind`), `Crawl`, things that change, sector light, a door only the game opens, a best time, the dungeon editor playing your game, testing it |
| 22 | [A fighting game of your own](22-fighter.md) | the Lantern Yard | a fighter as data (`Look`, poses, costumes), a move of your own (frame data, a hit box, a picture, a command), a stage of layers, `VersusScene`, training, combo trials, an arcade ladder with a boss and an ending, a fighter saved as a file for the editors, testing it |
| 23 | [A roguelike of your own](23-roguelike.md) | the Candle Warrens | monsters (`Kind`), things (`Base`, `Affix`) and loot tables as data, a `RogueGame`, rules of your own by subclassing `Run` and `Hero`, `RogueScene` with a side panel and key of its own, `fight_odds`, the game saved as files for the monster and loot editors, a bot that wins, testing it |
| 24 | [A fight in true 3D](24-smithy.md) | the Cold Smithy | models built from pieces (`Kit3D`) with joints and movements, a weapon (`Weapon3D`) and an enemy (`FoeKind3D`) of your own, kinds of damage, a boss that summons and carries a key, a `Level3D` in code, `Shooter3D` with a best time, an `Armoury3D` and models saved as files for the editors, a bot that wins, testing it |
| 25 | [Real-time strategy of your own](25-emberford.md) | the bridge at Emberford | a map as text (`BattleMap`, `Placed`), a unit of your own (`UnitKind`) and a factory that makes it, a `Mission` with survive, protect and destroy objectives and triggers that send waves, `RtsScene` with a best time, a skirmish against the computer, the map, rules and mission saved as files for the editors, testing it with `MissionRun` |
| 26 | [Grid tactics of your own](26-causeway.md) | the Greyfen causeway | a board as text with heights (`TacticsMap`), a job of your own (`Job`) that reaches over a friend, units with their facing, names, leaders and looks, factions, the forecast of a strike, `TacticsScene` with a best number of turns and a harder setting through `prepare`, the battle and jobs saved as files for the editors, testing it with `play_ai` |
| 27 | [Sound of your own](27-bonfire.md) | the bonfire | sounds of your own from the synth's settings, a song in code with an intro and layers, `Music` changing layer on the bar and playing a stinger, keeping time (`beat`, `pulse`, `new_beats`), an ambience bed, captions, the song saved for the tracker, testing with a clock of your own |
| 28 | [A game for two computers](28-volley.md) | Ember Volley | a game that can go back a few frames (`snapshot`, `restore`), `Rollback` guessing the other player's keys, `Link` with a key to join, what to show at once and what to be sure of first, a robot on a pretend bad line (`BadLine`), testing that two sides agree |
| 29 | [Reading your own network](29-greenhouse.md) | a watch over a greenhouse | a protocol described as data (`read_protocol`), packets made to try it on (`build`, `write_pcap`), `Summarizer` and what's worth a look, `Capturer` for your own network, filters that look inside messages, testing on a pretend night |
| 30 | [A health check for your network](30-pottery.md) | a pottery's weekly round | finding devices and what's open (`discover`, `scan_ports`), looking versions up (`load_weaknesses`), a check of your own as data with pretend devices to try it on (`Checker`, `try_all`), what's new since last time (`compare`, `save_scan`), one list of jobs, testing on a pretend network |
| 31 | [Firewall rules for a small shop](31-bakery.md) | a bakery's firewall | one rule file for Windows, macOS and Linux (`parse_rules`), what must be so kept beside the rules (`try_rules`), who can reach what (`decide`), learning from a firewall's log (`parse_log`, `together`, `suggest`), letting something in only if nothing breaks, testing on a made-up night |
| 32 | [What happened last night](32-library.md) | a library's morning report | a log format of your own with lines to try (`parse_format`), logs of every kind in one place (`LogStore`), filters and counts (`count_by`, `over_time`), a question that needs two logs at once, following one address through every log (`narrowed`), testing on a made-up night |
| 33 | [Somebody is up](33-museum.md) | a museum's night watch | detection rules of your own, about one event and about two in a row (`parse_rules`), tried on an ordinary week first (`try_rules`), rules that watch a store (`Watcher`), what's normal here (`add_normal`), who stands out (`risk_scores`), advice written beforehand (`respond`), a case for the morning (`Cases`, `save_case`), testing what should be quiet |

Run any finished example with `python examples/<file>.py`. The ones that open a full screen
quit with `q` (or `ctrl+c`).
