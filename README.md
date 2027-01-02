![hearthglyph](docs/images/brand/banner-wide.jpg)

[![PyPI](https://img.shields.io/pypi/v/hearthglyph?color=ff8c42)](https://pypi.org/project/hearthglyph/)
[![Python](https://img.shields.io/pypi/pyversions/hearthglyph)](https://pypi.org/project/hearthglyph/)
[![CI](https://github.com/EthicSyber/hearthglyph/actions/workflows/ci.yml/badge.svg)](https://github.com/EthicSyber/hearthglyph/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-orange)](LICENSE)

**A terminal toolkit for Python, written from scratch with zero dependencies.** Flicker-free
rendering, modern input, widgets and an app framework, with workbenches, editors, a game engine
and games built on top. Python 3.10 or newer, on macOS, Linux and Windows.

> A hearth is where people gather and tell stories; a glyph is a mark that carries meaning.
> hearthglyph is about making the terminal a place you want to stay a while.
> ([The lore of Kindle](docs/KINDLE.md))

## Install

```sh
pip install hearthglyph
hearthglyph              # the menu: games, editors, net tools and demos. Type to find one by name
hearthglyph showcase     # every widget, and a live input inspector: start here on a new terminal
```

![The launcher, with Kindle](docs/images/title.gif)

**The website**, [ethicsyber.github.io/hearthglyph](https://ethicsyber.github.io/hearthglyph/), has every
doc, the API, and a [play area](https://ethicsyber.github.io/hearthglyph/play.html) that runs the
real package in your browser.

**New here?** [Getting started](docs/QUICKSTART.md) takes ten minutes, and the
[tutorials](docs/tutorials/README.md) build thirty-three complete programs. Everything it can do, with
a GIF of each, is in **[What hearthglyph can do](docs/CAPABILITIES.md)**.

## A taste

A full-screen app is a stack of scenes that handle events and draw:

```python
from hearthglyph.term import App, Key, Scene, panel


class Counter(Scene):
    def __init__(self):
        self.count = 0

    def handle(self, ev):
        if isinstance(ev, Key) and ev in ("+", "-"):
            self.count += 1 if ev == "+" else -1
            return True
        return False

    def draw(self, s):
        panel(s, s.bounds.centered(30, 5), "Counter", focus=True).aligned(1, str(self.count))


App(Counter()).run()
```

Scripts that only ask a few questions use `prompt`, `choose`, `confirm`, `track` and
`print_table` from `hearthglyph.term.tools`, no app needed.

## Build terminal apps

No flicker, Unicode that stays aligned, pastes, mouse drags and every key combination, and the
terminal always put back. Forty-odd widgets, from text editors and tables to forms, charts and
a command palette, plus UI 2.0: menu bars, toolbars, windows, drag and drop and text selection.
Every app can be run headless in tests. [More](docs/CAPABILITIES.md#widgets)

![The showcase, the command palette, then the notepad's menus and a card dragged across its task board](docs/images/tour-apps.gif)

## Pictures, motion and sound

A pixel canvas up to eight dots a cell, images, motion and easing, particles and ability effects,
light and field of view, weather, post-processing, text effects, cyber, retro and steampunk
looks, true 3D with textures, lamps and fog, and a synth with no dependencies. [More](docs/CAPABILITIES.md#motion)

![Particles, synthwave, digital rain, steampunk gears, a storm, the announcer, and true 3D](docs/images/tour-pictures.gif)

## Games

Fourteen card games with online play, an RPG with active-time battles, Alien Chase, the
platformer Ember Climb, Ember Arena, Ember Hold in true 3D, Ember Front, real-time strategy, Ember Banners, grid tactics with the white and black knights, Ember Crypt, a
first-person crawl through dungeons you can draw yourself, Ember Duel, a fighting game,
online too, between two computers, Ember Delve, a
roguelike under a town, Ember Beat, a rhythm game to the games' own songs, Ember Fall, falling blocks
whose full rows catch fire, Ember Hearth, a match-three that feeds a fire, Ember Drive, a road
racer at night, Ember Wing, a shoot-'em-up with red lasers, Hearth Kingdom: Lady Talos, a visual
novel of a last stand at Helms Gate, Lady Talos: Into the Moor, a deckbuilder that follows it, and
Lady Talos: The Northern Deep, a metroidvania down into the void.
[More](docs/CAPABILITIES.md#card-games)

![Cards, a realm battle, Ember Climb, Ember Arena, Ember Crypt in first person, Ember Duel, the same fight on two computers' screens, Ember Delve, Ember Hold in true 3D, an Ember Front battle up close, Ember Banners' white knights at the ford, Ember Beat's notes falling in time, and Ember Fall's rows burning, Ember Hearth's lines catching fire, Ember Drive's black car at night, Ember Wing's red lasers against a warden, Lady Talos at Helms Gate, a fight in Into the Moor with its cards drawn large, and Talos running down into the Northern Deep](docs/images/tour-games.gif)

## Make your own

A game engine (fixed-step loop, entities, physics, cameras, animation, scripts, replays,
pathfinding, generated maps, behaviour trees, loot and quests), the RPG toolkit, fighting,
roguelike, first-person 3D, real-time strategy and grid tactics engines, a synth with music, voices and
captions, and editors for maps, sprites, levels, dungeons, 3D levels and models, weapons and enemies, abilities,
fighters, moves, stages, monsters, loot, strategy maps and units, tactics battles and jobs, songs (a tracker and a
step sequencer), sounds, voices, and whole adventures,
each with a key to play what you've made. `hearthglyph new` starts a project, among them arcade
games made of one file: falling blocks, match-three, a road racer and a shoot-'em-up, and `hearthglyph pack`
puts a finished game in one file that runs anywhere Python does. [More](docs/ENGINE.md)

![The map, sprite, level, dungeon, FX, move, monster, 3D level, armoury, strategy map, unit, battle-map and job editors, the tracker, the step sequencer, the sound maker, the voice lab, the adventure editor, and the story editor](docs/images/tour-workshops.gif)

## Workbenches

Seventeen tools for everyday and security work: files and logs, encoded data, suspicious links
and emails, HTTP, sockets, ports, the devices on your network, your firewall's rules, network health, packet captures, IP addresses, DNS and mail,
colour, and effects. They're defensive: anything outside your own network asks first.
`pcap` captures live on macOS, Linux and Windows, follows conversations, points out what's worth a look, and
decodes protocols you describe in a file. `scan` finds the devices on your own network and what's open on them, looks
their versions up in a list of published weaknesses, does safe checks (your own too), and says what's new since last time.
`firewall` reads the rules your computer already has, on macOS, Linux and Windows, says what they'd let through and where they're weak, and
puts one rule file in place on any of the three, going back by itself unless you keep it.
`logs` reads logs of any kind into the same fields, Windows' own too, keeps them in one place to search and chart, gathers them from
several computers, encrypted on the way, and reads formats you describe in a file.
`detect` tries detection rules on those logs, its own, Sigma's published ones and yours, and says what each one found, and why. It watches as logs
are gathered, and keeps alerts with what to check, what could be done and who stands out. It proposes, and you decide.
[More](docs/CAPABILITIES.md#tools)

![A log filtered, layers decoded, a link taken apart, DNS looked up, a capture read, with a port scan pointed out, a home network scanned and its weaknesses looked up, a connection held up against a firewall's rules, a sign-in found in a week of logs with what happened around it, an alert with what to do about it, and hosts watched](docs/images/tour-tools.gif)

## Documentation

| | |
|---|---|
| [The website](https://ethicsyber.github.io/hearthglyph/) | all of these as themed pages, the API with a filter, and a play area in your browser |
| [What it can do](docs/CAPABILITIES.md) | everything, with a GIF of each: the long version of this page |
| [Getting started](docs/QUICKSTART.md) | install, explore, first app, first script |
| [Tutorials](docs/tutorials/README.md) | thirty-three complete programs, step by step |
| [Making an adventure](docs/ADVENTURES.md) | your own game for the realm: maps, sprites, exits and a goal |
| [Playing on two computers](docs/ONLINE.md) | hosting and joining a fight, at home and across the internet |
| [The game engine](docs/ENGINE.md) | real-time games: the loop, entities, physics, cameras, animation, scripts, replays, the level editor |
| [Cookbook](docs/COOKBOOK.md) | short answers to "how do I…?" |
| [Reference](docs/REFERENCE.md) | how it works: rendering, input, scenes, focus, errors, compatibility |
| [API](docs/API.md) · [CLI](docs/CLI.md) · [Games](docs/GAMES.md) | generated references |
| [Roadmap](docs/ROADMAP.md) | what's done and what's coming |
| [Testing](docs/TESTING.md) · [Releasing](docs/RELEASING.md) · [Changelog](CHANGELOG.md) | for contributors |

## Development

```sh
git clone https://github.com/EthicSyber/hearthglyph.git
cd hearthglyph
pip install -e . pytest pyflakes
pytest -q
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to set up, what CI checks and how the code is
written, and [TESTING.md](docs/TESTING.md) for what the tests cover and what to check by hand.

## Licence and credit

MIT. See [LICENSE](LICENSE). Made by [EthicSyber](https://github.com/EthicSyber).

The list of published weaknesses (`hearthglyph/bench/weaknesses.json`) is made from CVE records, copyright © The MITRE
Corporation, and CISA's Known Exploited Vulnerabilities; their terms are at the top of the file. This product uses the
NVD API but is not endorsed or certified by the NVD.
