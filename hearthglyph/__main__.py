"""Command line: ``hearthglyph [target] [options]`` (or ``python -m hearthglyph``)."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Callable

TARGETS = {
    "title": "the menu: games, editors, net tools and demos, in groups. Type to find one by name (default)",
    "showcase": "widget gallery, live input inspector, colour and Unicode checks",
    "cards": "the card table: pick any registered game",
    "realm": "Ashen Deep: overworld, dark dungeon, active-time battles",
    "chase": "Alien Chase: Kindle against the aliens a UFO beams down",
    "arena": "Ember Arena: hold the hearth with Ashen Deep's spells; a folder keeps their looks: hearthglyph arena [FOLDER]",
    "climb": "Ember Climb: a platformer, from the hearth to the beacon on Ash Peak; or play a level: climb FILE.txt",
    "leveledit": "the platformer level editor, played in Ember Climb: hearthglyph leveledit [FILE.txt]",
    "adventures": "your adventures: play, edit and make them",
    "mapedit": "the map editor, or the adventure editor for a folder: hearthglyph mapedit [FILE.json | FOLDER]",
    "spriteedit": "draw and animate pixel sprites: hearthglyph spriteedit [FILE.json | SPRITE | PICTURE.png]",
    "join": "join a card game someone is hosting: hearthglyph join ADDRESS[:PORT]",
    "watch": "watch a card game someone is hosting, without a seat: hearthglyph watch ADDRESS[:PORT]",
    "play": "play an adventure folder, or a .cast recording: hearthglyph play my-quest | FILE.cast",
    "view": "look at a file in the right viewer, or compare two: hearthglyph view FILE [FILE2]",
    "new": "start a project with a test: hearthglyph new NAME [--template app|tool|adventure|platformer|dungeon|fighter|roguelike|shooter|strategy|tactics|rhythm|blocks|match|racer|shmup|novel|deck|vania]",
    "decode": "decode, encode, decompress and hash, step by step: hearthglyph decode [FILE]",
    "url": "take a URL apart and weigh its warning signs, offline: hearthglyph url [URL | FILE]",
    "http": "write, send and save HTTP requests: hearthglyph http [FILE.http | URL]",
    "ip": "addresses, networks and ranges worked out, offline: hearthglyph ip [ADDRESS | NETWORK | RANGE | FILE]",
    "dns": "look names up, check a domain's mail set-up, compare resolvers: hearthglyph dns [NAME [TYPE ...]]",
    "sockets": "talk to a network service by hand over TCP, UDP or TLS, or listen on a port: hearthglyph sockets HOST:PORT",
    "ports": "what's listening on this computer, or check a host you own: hearthglyph ports [HOST [PORTS]]",
    "scan": "find the devices on your own network: hearthglyph scan [NETWORK | RANGE | HOST ...]",
    "checkedit": "the check editor: write checks of your own for scan, tried on pretend devices as you type: hearthglyph checkedit [FILE.json]",
    "firewall": "read this computer's firewall rules in one form, changing nothing, or write yours once for every system: hearthglyph firewall [FILE]",
    "logs": "read logs of any kind into the same fields, and filter them: system, web server, Windows (.evtx too), macOS, JSON. Without a file, this computer's own: hearthglyph logs [FILE ...]",
    "detect": "try detection rules (Sigma's) on logs of any kind, and say which found something, and why: hearthglyph detect [FILE ...]",
    "formatedit": "the log format editor: say how a log of your own is written, tried on its lines as you type: hearthglyph formatedit [FILE.logformat] [LOG]",
    "detectedit": "the detection rule editor: say what to look for in logs, tried on yours as you type, with a warning if it would go off all the time: hearthglyph detectedit [FILE.yml] [LOG ...]",
    "netwatch": "watch hosts' latency and loss and your network's traffic, live: hearthglyph netwatch [HOST ...]",
    "pcap": "read a packet capture (.pcap, .pcapng), or capture live with --capture: hearthglyph pcap FILE",
    "headers": "read an email's headers: its route, SPF/DKIM/DMARC, who sent it, warning signs: hearthglyph headers [FILE.eml]",
    "ruleedit": "the firewall rule editor: write a rule file for Windows, macOS and Linux, tried on connections as you type: hearthglyph ruleedit [FILE.rules]",
    "colors": "pick, shade, match and check colours, and keep a palette: hearthglyph colors [COLOUR ...]",
    "fx": "try every particle and effect (lightning, lasers, explosions, entrances…) and copy the Python",
    "particles": "the ready-made particles (sparks, flame, snow, runes…) and ability effects (tab), with their Python",
    "cyber": "digital rain, glitches, neon signs, a HUD with radar, holograms and a boot log",
    "retro": "synthwave, a starfield and warp, and the demoscene: tunnel, plasma, fire and a rotozoomer",
    "ui": "UI 2.0: a notepad with menus, a toolbar, windows, a task board to drag cards on, and dropped files",
    "bigtext": "big text from pixel fonts: a title screen, an announcer, the fonts, and your own words",
    "road": "pseudo-3D: an arcade road race, a Mode 7 kart track and a flight over an island",
    "monsteredit": "the monster editor: a roguelike's monsters, with the odds of a fight on each floor and a trial fight",
    "defence": "tower defence: build towers beside a winding road and hold the gate against six waves",
    "mission": "a real-time strategy mission: a briefing, objectives and things happening along the way",
    "rtsmap": "the skirmish map editor: paint a strategy map's ground, put down each side's start, and play it",
    "unitedit": "the unit editor: a strategy game's units, buildings, weapons, armours, ground, resources and tech tree, with who beats whom",
    "lootedit": "the loot editor: things, affixes and rarities, with drops rolled from the tables as you edit",
    "delve": "Ember Delve: a roguelike: a town above, six new floors below, the Ember Heart at the bottom",
    "wing": "Ember Wing: a shoot-'em-up in a sci-fi ember ship with red lasers: waves, gunships and wardens: hearthglyph wing",
    "drive": "Ember Drive: a road racer at night in a black car with ember lights: laps buy time, passing stokes a boost: hearthglyph drive",
    "hearth": "Ember Hearth: a match-three that feeds a fire: lines burn, pieces tumble, brands, firepots and blazes, the hearth flares: hearthglyph hearth",
    "fall": "Ember Fall: a falling-block puzzle that burns: full rows catch fire, cinders detonate, what's left settles and chains: hearthglyph fall",
    "beat": "Ember Beat: a rhythm game to the games' own songs, notes falling down four lanes: hearthglyph beat [SONG] [easy|normal|hard]",
    "banners": "Ember Banners: grid tactics, a campaign of four battles where your units keep their levels and the fallen stay fallen; banners N practises battle N",
    "front": "Ember Front: real-time strategy, a campaign of four missions and skirmishes on any map; front N starts mission N, front FOLDER adds your maps",
    "hold": "Ember Hold: first person in true 3D: the Ash Road, the Cinder Halls and the Warden's forge; hold N starts in level N",
    "crypt": "Ember Crypt: first person, three dungeons down past rats, ghouls and wisps to the Warden; or yours: crypt FILE.txt",
    "dungeon": "first person: find the key and the way out of the Ember Cellar, or your own: hearthglyph dungeon [FILE.txt]",
    "dungeonedit": "the dungeon editor: paint from above, watch it from inside, play it: hearthglyph dungeonedit [FILE.txt]",
    "stageedit": "the stage editor: a fighting stage's sky, floor and layers: stageedit [STAGE.json | NAME]",
    "fighteredit": "the fighter editor: body, colours and build, poses, buttons and costumes: fighteredit [FIGHTER.json]",
    "moveedit": "the move editor: a fighter's moves frame by frame, their numbers, boxes and pictures: moveedit [FIGHTER.json]",
    "duel": "Ember Duel: a fighting game in the Kindle world: arcade, versus, online, training, trials and replays: duel [FIGHTER.json ...], --host or --join ADDRESS --key KEY to play someone on another computer",
    "trials": "combo trials: choose a fighter and land each combo on the dummy",
    "talos": "Hearth Kingdom: Lady Talos, a visual novel: the siege at Helms Gate, the void and its stolen light, four endings: hearthglyph talos",
    "moor": "Lady Talos: Into the Moor, a deckbuilder: march into Envordius Moor, a card after every win, Vlad Wilhelmson at the top: hearthglyph moor",
    "novel": "read a visual novel written as a plain-text story: novel FILE.story",
    "vania": "play a metroidvania whose world is a JSON file: rooms, powers, foes and bosses: vania WORLD.json",
    "deep": "Lady Talos: The Northern Deep, a metroidvania: down through the void's halls, eight powers, the Hollow Crown at the bottom: hearthglyph deep",
    "translate": "start or bring up to date a translation: translate FILE.story LANG (a story), talos LANG, or words LANG (the games' menus and messages); read it with --lang",
    "pack": "pack a program into one file that runs anywhere Python 3.10+ does, nothing to install: pack FOLDER (or FILE.py) [--out NAME.pyz] [--main FILE]",
    "storyedit": "the story editor: write a visual novel with a map of its scenes and branches, and play it from any scene: storyedit [FILE.story | talos]",
    "replay": "watch a saved fight again: replay FILE.json (fights save them with s when they're over)",
    "arcade": "arcade mode: choose a fighter and climb a ladder of opponents to the boss and an ending",
    "fight": "choose fighters, costumes and a stage, then fight (the computer, or a friend with --two): fight [FIGHTER.json ...]",
    "training": "fighting-game training: a dummy you set up, frame data, boxes and recordings: training [FIGHTER.json]",
    "versus": "a fighting match against the computer (or a friend, --two): versus [P1.json [P2.json]]",
    "frames": "fighting-game frame data: attack a dummy and watch every frame, hit boxes and the advantage: frames [FIGHTER.json]",
    "paths": "pathfinding: hunters by A*, flankers, runaways and a crowd on a flow field, and the maps they follow",
    "tactics": "grid tactics up close (v for above): jobs with their own moves and reach, height, facing and ground on the board, against the computer; tactics FILE.json plays a saved battle",
    "jobedit": "the job editor: a tactics battle's jobs, their stats, moves, weapons and growth, with how each fares against the rest; jobedit FILE.json edits a saved battle's jobs",
    "tracker": "the tracker: write chiptune songs for the synth, a row at a time, on a keyboard piano, and play them; tracker FILE.json edits a saved song, tracker FILE.mid reads a MIDI file",
    "tacticsmap": "the battle-map editor: paint a tactics board's ground and heights, put the units down, dress the sides as factions, and play it; tacticsmap FILE.json edits a saved battle",
    "rts": "real-time strategy: choose units with a box or a click, control groups, and orders to move, attack, patrol, guard and hold, with sounds (n turns them off)",
    "atlas": "the atlas: generated names, an overworld of towns and roads, each town's streets, its people's days and its quests",
    "loot": "loot: chests, rats and a boss dropping finds of every rarity, with the odds",
    "minds": "minds: guards on behaviour trees, goblins weighing hunger, greed and fear (utility AI)",
    "genlab": "the generator lab: rooms and corridors, caves, terrain and maps from an example, seed by seed",
    "sectors": "first person: walk round a keep of sectors (steps, sky, a window, a crypt) and a grid dungeon",
    "3d": "true 3D: spinning solids, shading, shapes through shapes, textures, a hall lit by lamps, and hills to fly over",
    "world": "walk about in true 3D: a yard with a tower, a bridge and a pit, the keep, a dungeon, or a level: world [LEVEL.json | DUNGEON.txt | lantern-keep]",
    "shoot": "fight your way through a level in true 3D: skeletons, wisps and a golem, with sword, crossbow and staff: shoot [LEVEL.json]",
    "worldedit": "the 3D level editor: from above, the front, the side and in 3D, and play it: worldedit [LEVEL.json | lantern-keep]",
    "armouryedit": "the weapons and enemies of your 3D levels: how they look and act, the sums of a fight, and an arena: armouryedit [armoury.json]",
    "modeledit": "the 3D model editor: build items and buildings from boxes, bricks, cylinders, roofs and more: modeledit [FILE.obj | cottage | table | lantern | trunk | waterwheel]",
    "models": "the 3D model viewer: samples and props, or an OBJ file of yours read again as you save it: models [FILE.obj | NAME]",
    "distort": "distortion: shockwaves, ripples, heat haze, underwater, a swirl, a lens, and text that wavers",
    "sprites": "sprites turned and scaled (plainly or smoothly), tumbling asteroids, a zoom, colour cycling",
    "iso": "isometric tiles: an island with a castle, pieces to walk about, turning and zooming",
    "steampunk": "brass gears, steam and gauges, a station board with Nixie clock and telegraph, airships, blueprints",
    "weather": "rain, storms, snow, leaves, embers and fog over a landscape of animated tiles, with the time of day",
    "sounds": "the sound maker: sliders, random coins, lasers and explosions, saved as JSON: hearthglyph sounds [FILE.json]",
    "sequencer": "the step sequencer: a beat on a grid of drums, bass, lead, bell and power chords, saved as a song: hearthglyph sequencer [FILE.json]",
    "voices": "the voice lab: blips as text types out, made speech in seven voices, and a recorded voice trimmed, pitched and given effects: hearthglyph voices [FILE.wav]",
    "fxedit": "the FX editor: build an ability's look phase by phase and watch it: hearthglyph fxedit [FILE.json]",
}


#: The targets that are games: their menus make small sounds.
GAMES = {"title", "cards", "realm", "chase", "arena", "climb", "crypt", "hold", "front", "banners", "beat", "fall", "hearth", "drive", "wing", "delve", "versus", "training", "fight", "arcade", "trials", "replay", "novel", "talos", "moor", "vania", "deep", "duel", "dungeon", "adventures", "join", "watch", "play"}


class _Parser(argparse.ArgumentParser):
    """There are so many options that naming them all would hide what's wrong."""

    in_menu = False                                                    # what's opened from the menu goes back to it, also when it can't be opened

    def error(self, message: str) -> Any:
        if self.in_menu:
            from .errors import HearthglyphException
            raise HearthglyphException(message)
        self.exit(2, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    """The argument parser (also used to generate docs/CLI.md)."""
    from .cards.game import REGISTRY
    games_help = ", ".join(REGISTRY)
    ap = _Parser(
        prog="hearthglyph",
        description="hearthglyph: a terminal toolkit, with card games and an RPG built on it.",
        epilog="Card games can be opened directly by key: " + games_help,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("what", nargs="?", default="title", metavar="TARGET",
                    help="what to open: " + ", ".join(TARGETS) + ", a card game key, or a Python file")
    ap.add_argument("args", nargs="*", metavar="ARG",
                    help="a file for play, duel, climb, crypt, models, world, shoot, worldedit, armouryedit, modeledit, frames, moveedit, fighteredit, stageedit, mapedit, leveledit, storyedit, novel, vania, dungeon, dungeonedit, spriteedit, sounds, fxedit or view, a folder for arena or front (or front's mission number), "
                         "a name for new, "
                         "or arguments for a Python file")
    ap.add_argument("--theme", choices=["ember", "frost", "mono", "cyber", "brass"], default=None,
                    help="colour theme for every screen (default: ember)")
    ap.add_argument("--lang", metavar="CODE", default=None,
                    help="the language to show the games and stories in, where there's a translation: es, fr, de...")
    ap.add_argument("--seed", type=int, default=None,
                    help="random seed, for repeatable card deals and worlds")
    ap.add_argument("--no-mouse", action="store_true", help="don't turn on mouse reporting")
    ap.add_argument("--fps", type=int, default=30, help="redraw rate for animated screens (1-240, default 30)")
    ap.add_argument("--debug", action="store_true", help="enable the F12 debug overlay")
    ap.add_argument("--log", metavar="FILE", default=None, help="write a debug log to FILE")
    net = ap.add_argument_group("online games")
    net.add_argument("--host", action="store_true", help="host the game for others to join (with a card game key, or duel)")
    net.add_argument("--players", type=int, default=None, help="seats at a hosted table (default: the game's usual)")
    net.add_argument("--port", type=int, default=7341, help="port to host on (default 7341)")
    net.add_argument("--name", default=None, help="your name in the game")
    net.add_argument("--join", metavar="ADDRESS", default=None,
                     help="duel: join the fight hosted at ADDRESS (for a card game: hearthglyph join ADDRESS)")
    net.add_argument("--key", default=None, help="duel: with --join, the key the host was given. logs: with --forward, the key from the collector (it asks if you leave this out)")
    net.add_argument("--lag", type=float, default=0, metavar="MS",
                     help="duel: hold up what you send by MS milliseconds, to try a slower line")
    tools = ap.add_argument_group("view and new")
    tools.add_argument("--as", dest="view_as", metavar="VIEW", default=None,
                       help="view: start with this viewer (table, tree, records, lines, text, code, markdown, hex)")
    tools.add_argument("--follow", action="store_true",
                       help="view: follow a log file as it grows; "
                            "pcap: print each conversation, put back together; "
                            "firewall --blocked: what's stopped, as it happens; "
                            "logs: events as they happen, this computer's own or those added to files")
    from .scaffold import TEMPLATES
    tools.add_argument("--template", choices=list(TEMPLATES), default="app",
                       help="new: " + "; ".join(f"{k} = {v}" for k, v in TEMPLATES.items()))
    pk = ap.add_argument_group("pack")
    pk.add_argument("--out", metavar="FILE", default=None, help="pack: where to write the packed file (NAME.pyz). firewall --fetch: where to save the list")
    pk.add_argument("--main", metavar="FILE", default=None,
                    help="pack: the file the program starts from (game.py, app.py, tool.py or main.py if left out)")
    dec = ap.add_argument_group("decode", "With --recipe, --magic or --describe the result is printed instead "
                                "of opening the screen. Input: FILE, --text, or what's piped in.")
    dec.add_argument("--recipe", metavar="STEPS", default=None,
                     help='steps to run, e.g. "from_base64 | gunzip" (see --list)')
    dec.add_argument("--magic", action="store_true", help="work out the steps and print the result")
    dec.add_argument("--describe", action="store_true", help="print size, entropy, file type and what it could be")
    dec.add_argument("--text", metavar="TEXT", default=None, help="the input itself, instead of a file")
    dec.add_argument("--list", dest="list_ops", action="store_true", help="list every operation and its settings")
    urls = ap.add_argument_group("url", "Checked offline unless you add --network. A FILE (or piped text) is "
                                 "searched for URLs, defanged ones included.")
    urls.add_argument("--own", metavar="DOMAINS", default=None,
                      help="your domains, comma-separated: lookalikes of these count the most")
    urls.add_argument("--format", choices=["text", "json", "csv", "markdown"], default=None,
                      help="print a report instead of opening the screen")
    urls.add_argument("--defang", action="store_true",
                      help="print it defanged: a URL, or a whole FILE or piped text with every URL, domain, IP "
                           "and email address made safe (hxxps://example[.]com)")
    urls.add_argument("--refang", action="store_true", help="undo defanging, in a URL or a whole text")
    urls.add_argument("--indicators", action="store_true",
                      help="list the URLs, domains, IPs and email addresses in a FILE or piped text")
    urls.add_argument("--network", action="store_true",
                      help="also check over the network: DNS, certificate, redirects and domain age (this "
                           "contacts the site: no cookies, no scripts)")
    urls.add_argument("--allow-private", action="store_true",
                      help="with --network, also visit addresses inside your own network")
    col = ap.add_argument_group("colors", "With any of these (or when the output isn't a terminal) the colours are "
                                          "described instead of opening the workbench.")
    col.add_argument("--ramp", type=int, metavar="N", default=None, help="N shades of each colour, darkest first")
    col.add_argument("--harmony", metavar="KIND", default=None,
                     help="colours that go with it: complementary, analogous, triadic, split, square or tetradic")
    col.add_argument("--contrast", metavar="COLOUR", default=None,
                     help="its contrast ratio as text on COLOUR, and the WCAG levels it passes")
    col.add_argument("--simulate", metavar="VISION", default=None,
                     help="how it looks with protanopia, deuteranopia, tritanopia or achromatopsia")
    col.add_argument("--export", metavar="FORMAT", default=None,
                     help="print the colours as a palette: json, css, python, gpl (GIMP/Aseprite) or hex")
    ipg = ap.add_argument_group("ip", "With any of these (or --format, or when the output isn't a terminal) the "
                                      "answer is printed. A FILE (or piped text) is searched for addresses.")
    ipg.add_argument("--subnets", metavar="PREFIX", default=None,
                     help="split the network into subnets of this size, e.g. 24 or /24")
    ipg.add_argument("--count", type=int, metavar="N", default=None,
                     help="split the network into at least N equal subnets")
    ipg.add_argument("--merge", action="store_true",
                     help="join the addresses, networks and ranges given (or one a line in a FILE or piped in) "
                          "into the fewest networks that cover them")
    ipg.add_argument("--lists", metavar="FILE", action="append", default=None,
                     help="a list to check against: one address, network or range a line (named after the file), "
                          "or JSON of named lists; give it more than once for more lists")
    dg = ap.add_argument_group("dns", "With any of these, record types, --format, or when the output isn't a "
                                      "terminal, the answer is printed.")
    dg.add_argument("--server", metavar="ADDRESS", action="append", default=None,
                    help="the DNS server to ask (address or address:port); more than once with --compare")
    dg.add_argument("--tcp", action="store_true", help="ask over TCP instead of UDP")
    dg.add_argument("--short", action="store_true", help="print only the records' data, like dig +short")
    dg.add_argument("--mail", action="store_true",
                    help="check the domain's mail set-up: MX, SPF, DMARC, DKIM, MTA-STS, TLS reporting, BIMI")
    dg.add_argument("--selector", metavar="NAME", action="append", default=None,
                    help="with --mail, a DKIM selector to look for as well as the usual ones")
    dg.add_argument("--compare", action="store_true",
                    help="ask this computer's resolvers and the public ones (or each --server) and compare")
    sk = ap.add_argument_group("sockets", "With --say, --wait or --format (or when the output isn't a terminal) it "
                                          "connects, says its piece, prints what comes back and hangs up.")
    sk.add_argument("--udp", action="store_true", help="talk (or listen) over UDP")
    sk.add_argument("--tls", action="store_true", help="talk over TLS (add --insecure to skip checking the certificate)")
    sk.add_argument("--listen", metavar="PORT", type=int, default=None,
                    help="listen on PORT instead of connecting (this computer only, unless --everywhere)")
    sk.add_argument("--everywhere", action="store_true", help="with --listen, accept connections from other computers")
    sk.add_argument("--echo", action="store_true", help="with --listen, send back whatever arrives")
    sk.add_argument("--say", metavar="TEXT", action="append", default=None,
                    help="send TEXT (\\r\\n and \\x00 work; the --ending is added); more than once for more")
    sk.add_argument("--ending", choices=list(("none", "LF", "CRLF")), default="LF",
                    help="the line ending sent after what you type (default LF)")
    sk.add_argument("--wait", type=float, metavar="SECONDS", default=None,
                    help="how long a quiet line means it's done (default 2)")
    sk.add_argument("--hex", action="store_true", help="print what comes back as a hexdump")
    pg = ap.add_argument_group("ports and scan", "With --format (or when the output isn't a terminal) the answer is printed.")
    pg.add_argument("--mine", action="store_true",
                    help="checking or scanning something outside this computer and your private network: say it's yours "
                         "(or that you have permission to test it)")
    pg.add_argument("--timeout", type=float, metavar="SECONDS", default=None,
                    help="how long to wait for an answer (default 1 for each port, 1.5 for a scan)")
    pg.add_argument("--pace", type=float, metavar="N", default=100.0,
                    help="scan: questions a second, up to 1000 (default 100)")
    pg.add_argument("--ports", metavar="PORTS", default="",
                    help="scan: try these ports on every device found: common, all, udp, or numbers "
                         "like 22,80,8000-8100 and udp:53,123")
    pg.add_argument("--services", metavar="FILE", action="append", default=None,
                    help="scan: recognise services by the patterns in a JSON file of your own too (more than once for several)")
    pg.add_argument("--check", metavar="WHICH", default="",
                    help="scan: do safe checks on what's open: all, or names with commas between; list says which "
                         "there are, and try tries them on their pretend devices. Those that sign in as a guest are done only if you name them")
    pg.add_argument("--checks", metavar="FILE", action="append", default=None,
                    help="scan: checks of your own too, from a JSON or Python file (more than once for several)")
    pg.add_argument("--weaknesses", action="store_true",
                    help="scan: list every published weakness of what's found, not only how many")
    pg.add_argument("--look-up", metavar="PRODUCT", default="",
                    help="scan: what's published about a program, like \"openssh 9.6p1\", without scanning anything. "
                    "detect: which lists of known bad things an address, a name, a link or a file's hash is on")
    pg.add_argument("--update", action="store_true", help="scan: fetch the latest list of published weaknesses first, then scan if you say what. "
                    "detect: fetch Sigma's published rules, and keep them for whenever you name no rules")
    pg.add_argument("--save", metavar="FILE", default="",
                    help="scan: save it: .json to open or compare later, .html for a report to read or print, .csv for a table. "
                    "detect --case: save it as a report, .html, .md or .json")
    pg.add_argument("--open", metavar="FILE", default="", help="scan: show a scan saved as .json, instead of scanning")
    pg.add_argument("--since", metavar="WHEN", default="", help="scan: say what's new since a scan saved as .json (its file). logs: only from then on "
                    '(30m, 2h, 7d, today, 2026-12-30, "2026-12-30 10:30")')
    pg.add_argument("--repeat", type=float, metavar="MINUTES", default=0.0,
                    help="scan: do it again every so often, and say what's new each time (--rounds N to stop after N)")
    pg.add_argument("--networks", action="store_true", help="scan: list the networks this computer is on, and stop")
    fw = ap.add_argument_group("firewall", "With --format, --allowed or --audit (or when the output isn't a terminal) the answer is printed.")
    fw.add_argument("--allowed", metavar="WORDS", default="",
                    help='would a connection be let through, and which rule decides? "in tcp 22 from 192.168.1.50", "out udp 53 to 1.1.1.1", '
                         '"in ping", "in tcp 8000 for python.exe". Nothing is sent. Exits with 0 if so, 1 if not, 3 if it depends')
    fw.add_argument("--audit", action="store_true",
                    help="look for weak spots in the rules, and say why each matters and how to fix it. Nothing is changed. Exits with 1 if "
                         "there's a high or medium one")
    fw.add_argument("--for", dest="for_system", choices=("windows", "mac", "linux"), default=None,
                    help="write a rule file out for one system. Nothing is changed: it's printed. Exits with 1 if a rule had to be left out")
    fw.add_argument("--tries", action="store_true",
                    help="try the connections a rule file names in its comments (# try in tcp 22 from 192.168.1.50: allow) on its rules, for each system. "
                         "Nothing is sent or changed. Exits with 1 if one comes out differently")
    fw.add_argument("--changes", action="store_true",
                    help="hold a rule file up against the rules this computer has now, and say what would be different. Exits with 1 if anything would")
    fw.add_argument("--apply", action="store_true",
                    help="put a rule file in place on this computer. It shows what it would do and asks first, and then it goes back by itself unless "
                         "you type keep. Only hearthglyph's own rules are changed. It needs an administrator. With --format json it only shows the plan")
    fw.add_argument("--undo-after", type=float, metavar="SECONDS", default=60.0,
                    help="how long --apply waits before it puts things back (default 60 seconds)")
    fw.add_argument("--block", metavar="ADDRESS", default="",
                    help="block an address, or a network such as 203.0.113.0/24, both ways on this computer, and leave all else as it is. It's --apply with that added to a rule FILE, or "
                         "without one to hearthglyph's own list of what's blocked. So it asks first, goes back by itself unless you keep it, and the file only changes once you do")
    fw.add_argument("--unblock", metavar="ADDRESS", default="", help="let an address through again that --block blocked, in the same way")
    fw.add_argument("--yes", action="store_true", help="--apply without being asked first. It still goes back by itself unless it's kept. With logs, --remove and --at-start without being asked")
    fw.add_argument("--keep-it", action="store_true", help="keep the rules that --apply is trying, from another window")
    fw.add_argument("--undo", action="store_true",
                    help="put back what was there before the rules --apply is trying, or take away the ones that were kept")
    fw.add_argument("--fetch", metavar="LIST", default="",
                    help='fetch a published list of addresses to block, and save it for a rule file to use (bad = list "drop.txt"). It\'s drop, by The '
                         "Spamhaus Project, or the https address of any other, with --out FILE. Nothing is blocked until a rule file says so")
    fw.add_argument("--blocked", action="store_true",
                    help="what the firewall stopped, from its log, and by which rule: this computer's log, or a FILE (the Linux kernel's or ufw's log, Windows' "
                         "pfirewall.log, or what tcpdump saved from pflog0). With --follow, as it happens. A rule file says what's logged: default in block log")
    fw.add_argument("--live", action="store_true",
                    help="Linux only: hold each new connection, say which program it is, and ask whether it may go on. Needs sudo. A rule FILE settles what "
                         "it names, rules for programs too, and keeps what you add. With --format text or json nobody is asked: it keeps to the FILE. "
                         "It lasts until it's closed")
    fw.add_argument("--answer-in", type=float, metavar="SECONDS", default=30.0,
                    help="how long --live waits for your answer before the file's default counts (default 30 seconds; without a file it's blocked)")
    lg = ap.add_argument_group("logs", "Reads files, folders of them, or what's piped in (-). Without any, it's this computer's own log: the last hour on macOS and the "
                               "last day elsewhere, unless --since says. With --format (or when the output isn't a terminal) the events are "
                               "printed, in order of time. --filter keeps only some, and --since those from a time on.")
    lg.add_argument("--until", metavar="WHEN", default="", help="only what happened before then (as --since; a day counts whole)")
    lg.add_argument("--zone", metavar="ZONE", default="", help="the time zone of times that don't say theirs: utc, +02:00, Europe/London (default: this computer's)")
    lg.add_argument("--log-format", metavar="FILE", action="append", default=[], help="read the files with a format of your own, from a file that hearthglyph formatedit makes. "
                    "It can be given more than once. With --tries, try it on the lines it has for that")
    lg.add_argument("--keep-format", metavar="FILE", default="", help="keep a format of your own, so that the logs it's for are read with it from now on")
    lg.add_argument("--log-formats", action="store_true", help="list the formats of your own that are kept")
    lg.add_argument("--forget-format", metavar="NAME", default="", help="don't keep a format any more")
    lg.add_argument("--store", action="store_true", help="add the events to the store, a file on this computer that keeps them: each is there once, even if it's read twice")
    lg.add_argument("--collect", action="store_true", help="keep adding events to the store until ctrl+c: this computer's own log, and the files you name as they grow. "
                    "It carries on where it left off the next time")
    lg.add_argument("--syslog", metavar="PORT", nargs="?", const="5514", default="", help="with --collect: take syslog that routers and other devices send, over UDP and TCP "
                    "(default port 5514). 192.168.1.10:5514 takes it on one address only")
    lg.add_argument("--receive", metavar="PORT", nargs="?", const="5515", default="", help="with --collect: take the events that --forward on another computer sends, "
                    "encrypted (default port 5515)")
    lg.add_argument("--new-key", metavar="NAME", default="", help="make the key another computer needs to send its events here, and call that computer NAME")
    lg.add_argument("--list-keys", action="store_true", help="list the computers that have a key, and when they last sent something")
    lg.add_argument("--forget-key", metavar="NAME", default="", help="take a computer's key back: it can't send any more")
    lg.add_argument("--forward", metavar="ADDRESS", default="", help="send this computer's own log, and files you name as they grow, to the collector at ADDRESS until ctrl+c, "
                    "encrypted. It asks for the key the first time. While the collector can't be reached, events wait")
    lg.add_argument("--allow", metavar="NETWORKS", default="", help="with --syslog and --receive: whose to take, with commas between: 192.168.1.1,10.0.0.0/8 (default: private addresses)")
    lg.add_argument("--no-detect", action="store_true", help="with --collect: don't try detection rules on what's gathered. Without this, hearthglyph's own and those that detect --update "
                    "fetched watch it, or those that --rules names, and detect --alerts shows what they found")
    lg.add_argument("--at-start", action="store_true", help="with --collect or --forward: have that start by itself from now on, whenever you sign in, without a window. It shows what it would "
                    "set up, and asks first (not with --yes). By itself, it says what's set up, and how it's doing")
    lg.add_argument("--not-at-start", action="store_true", help="stop that, and don't start it by itself any more. What's been gathered stays")
    lg.add_argument("--in-background", action="store_true", help=argparse.SUPPRESS)
    lg.add_argument("--with-setting", action="append", default=[], help=argparse.SUPPRESS)
    lg.add_argument("--not-own", action="store_true", help="with --collect or --forward: leave out this computer's own log")
    lg.add_argument("--stored", action="store_true", help="show the store's events, with --filter, --since and --until, instead of reading a log")
    lg.add_argument("--remove", action="store_true", help="with --stored and a --filter, --since or --until: delete those events from the store for good. It says how many, and asks first "
                    "(not with --yes)")
    lg.add_argument("--limit", metavar="HOW MUCH", default="", help="how much the store keeps, and for how long: 90d, 2GB, or 90d,2GB (it's 2GB, for ever, until you say). "
                    "What's over that is deleted, the oldest first")
    lg.add_argument("--by", metavar="FIELDS", default="", help="count the events by a field, or by several together, instead of showing them: user, or address,user")
    lg.add_argument("--chart", action="store_true", help="show how many events there were over time, instead of the events. With --by, a small chart for each")
    lg.add_argument("--step", metavar="HOW LONG", default="", help="how long each bar of --chart is: 5m, 1h, 1d, 1w (default: what fits)")
    lg.add_argument("--top", type=int, metavar="N", default=20, help="how many rows --by prints as text (default 20, 0 for all)")
    lg.add_argument("--search", metavar="NAME", default="", help="a search kept by name, on the store, or on the files you name. --filter narrows it")
    lg.add_argument("--searches", action="store_true", help="list the searches there are")
    lg.add_argument("--save-search", metavar="NAME", default="", help="keep --filter, --since, --until, --by, --chart and --step as a search with that name")
    lg.add_argument("--forget-search", metavar="NAME", default="", help="delete a search of yours")
    lg.add_argument("--store-file", metavar="FILE", default="", help="another file for the store (default: logs.db in hearthglyph's data folder)")
    lg.add_argument("--everything", action="store_true", help="this Mac's own log: everything it writes, not only sign-ins, administrator rights and other programs' errors")
    dt = ap.add_argument_group("detect", "Takes logs as logs does: files, folders, - or, without any, this computer's own log, and the store with --stored. --filter, --since, --until, "
                               "--zone, --log-format and --store-file work the same. It exits with 1 if no rule found anything.")
    dt.add_argument("--rules", metavar="FOLDER", action="append", default=[], help="the rules to try (with logs --collect, those that watch), instead of hearthglyph's own, those that --update fetched and those of yours that are kept: Sigma rules, "
                    "a file (.yml), a folder with everything in it, or a .zip. own, fetched and kept stand for those three, and known for the lists that --known-bad shows. It can be given more than once")
    dt.add_argument("--keep-rule", metavar="FILE", default="", help="keep a file of rules of your own, so that they're used from now on, by a collector that's running too. hearthglyph detectedit writes one")
    dt.add_argument("--kept-rules", action="store_true", help="list the rules of your own that are kept (--format json too)")
    dt.add_argument("--forget-rule", metavar="NAME", default="", help="don't keep a rule any more, with the others in its file, by its title or the file's name. The alerts it gave stay")
    dt.add_argument("--rule-set", metavar="SET", choices=["core", "core+", "core++", "all"], default="", help="with --update: which of Sigma's published rules to fetch, core "
                    "(the usual), core+, core++ or all. Each has more rules than the one before, and more false alarms")
    dt.add_argument("--at-least", metavar="LEVEL", choices=["informational", "low", "medium", "high", "critical"], default="",
                    help="leave out rules that are less serious than this: informational, low, medium, high or critical")
    dt.add_argument("--coverage", action="store_true", help="say which rules can work on each computer the logs are from, and what to turn on for the rest (--format json too)")
    dt.add_argument("--alerts", action="store_true", help="show what the rules found while logs --collect gathered: the alerts that are kept in the store. --since, --until and "
                    "--at-least narrow it, and --format prints it, the latest last")
    dt.add_argument("--normal", action="store_true", help="list what's normal here, and so raises no alert")
    dt.add_argument("--normal-here", metavar="ALERT", type=int, default=0, help="say that what the alert with that number found is normal here: the same raises no alert any more. It's what's just like "
                    "it, or what --filter says")
    dt.add_argument("--because", metavar="WHY", default="", help="with --normal-here: why, for when you read it later")
    dt.add_argument("--not-normal", metavar="NUMBER", type=int, default=0, help="take back one that --normal lists")
    dt.add_argument("--risks", action="store_true", help="say which computer, account or address stands out: its alerts add up, and fade with time")
    dt.add_argument("--cases", action="store_true", help="show the cases: alerts, events and notes of yours that belong together")
    dt.add_argument("--new-case", metavar="TITLE", default="", help="begin a case, with the alerts that --put names")
    dt.add_argument("--case", metavar="NUMBER", type=int, default=0, help="print a case, or do something with it: --put, --note, --close, --save FILE")
    dt.add_argument("--put", metavar="ALERT", type=int, action="append", default=[], help="with --case or --new-case: put the alert with that number in it. It can be given more than once")
    dt.add_argument("--note", metavar="TEXT", default="", help="with --case or --new-case: write a note in it")
    dt.add_argument("--close", metavar="OUTCOME", default="", help="with --case: close it, with what came of it")
    dt.add_argument("--known-bad", action="store_true", help="show the lists of known bad addresses, names, links and files that are kept here, and the published ones that can be fetched")
    dt.add_argument("--fetch-list", metavar="NAME", action="append", default=[], help="fetch a published list, and look for what's on it from now on: drop (networks run by criminals), attackers, "
                    "phishing, malware or links. It can be given more than once. malware and links need a free key, which it asks for")
    dt.add_argument("--update-lists", action="store_true", help="fetch every published list that's kept here again, and read those of yours from their files again")
    dt.add_argument("--add-list", metavar="FILE", default="", help="keep a list of your own, and look for what's on it: one address, network, name, link or file's hash on each line, a table (CSV) whose "
                    "columns have names, JSON, STIX 2 or MISP")
    dt.add_argument("--list-level", metavar="LEVEL", choices=["informational", "low", "medium", "high", "critical"], default="", help="with --add-list: how serious it is to find something that's on it (default medium)")
    dt.add_argument("--forget-list", metavar="NAME", default="", help="take a list away. The alerts it gave stay")
    dt.add_argument("--new-list-key", action="store_true", help="with --fetch-list: ask for the key again, and keep the new one")
    dt.add_argument("--respond", metavar="ALERT", type=int, default=0, help="what to check about an alert, and what could be done, by its number (--alerts shows it). Commands are only shown, for the computer "
                    "it's about: you run them, or not. --for says which system, if that isn't known")
    dt.add_argument("--responses", metavar="FILE", nargs="?", const="*", default="", help="list what there is to do about which alerts, and where to put files of your own, or read a FILE to see whether it's right")
    dt.add_argument("--notify", action="store_true", help="show how you're told of new alerts while logs --collect runs, and set it up. It's off until you do")
    dt.add_argument("--notify-here", metavar="HOW", choices=["notification", "window", "no"], default="", help="be told on this computer, with a notification or with a small window that closes by itself, "
                    "or no: not here. It sends a test at once")
    dt.add_argument("--notify-to", metavar="ADDRESS", nargs="?", const="?", default="", help="be told with a message to a web address: an ntfy topic, a Slack or Discord webhook, or one of your own that takes "
                    "JSON, or no: to none. Without an address it asks for it, without showing it. Only the rules' names and how many alerts are sent. It sends a test at once")
    dt.add_argument("--notify-kind", metavar="KIND", choices=["auto", "ntfy", "slack", "discord", "json"], default="", help="what that address takes: auto (going by its name, the usual), ntfy, slack, discord or json")
    dt.add_argument("--notify-more", metavar="YES", choices=["yes", "no"], default="", help="yes: send the computer, the account, the address and what happened there too. no: only the names (the usual)")
    dt.add_argument("--notify-level", metavar="LEVEL", choices=["informational", "low", "medium", "high", "critical"], default="", help="only be told of alerts that are this serious or more (default medium)")
    dt.add_argument("--notify-quiet", metavar="HOURS", default="", help="no messages in these hours, such as 22:00-07:00, or no. What was found then is in one message after them")
    dt.add_argument("--notify-most", metavar="N", type=int, default=0, help="the most messages in an hour (default 6). What's over that waits, and comes together")
    dt.add_argument("--notify-test", action="store_true", help="send a test to everywhere that's set up")
    dt.add_argument("--unused", action="store_true", help="list the rules that can't be used or had nothing to look at, and why")
    nw = ap.add_argument_group("netwatch", "With --rounds or --format (or when the output isn't a terminal) it "
                                           "probes that many rounds and prints them.")
    nw.add_argument("--every", type=float, metavar="SECONDS", default=2.0, help="seconds between rounds (default 2)")
    nw.add_argument("--slow", type=float, metavar="MS", default=200.0,
                    help="answers slower than this count as slow (default 200)")
    nw.add_argument("--rounds", type=int, metavar="N", default=None, help="probe N rounds, print them, and stop")
    pc = ap.add_argument_group("pcap", "Live capture needs administrator rights (sudo) on Linux and macOS, and the Npcap driver on Windows.")
    pc.add_argument("--capture", metavar="IFACE", default=None,
                    help="capture live on an interface (en0, eth0, Wi-Fi), several (en0,lo0), or any for all of them")
    pc.add_argument("--interfaces", action="store_true", help="list the network interfaces to capture on")
    pc.add_argument("--filter", metavar="EXPR", default="",
                    help='keep only some packets, live or from a file: "tcp port 80,443 and net 10.0.0.0/8", '
                         '"not (arp or port dns)", "syn and not ack", "len > 1000". '
                         'logs: keep only some events: "what = sign-in-failed", "level >= warn and host = web*". detect: only try the rules on those events')
    pc.add_argument("--write", metavar="FILE", default=None, help="save the live capture to a file too (.pcap, or .pcapng)")
    pc.add_argument("--rotate", metavar="WHEN", default="", help="with --write, start a new file every so often: 100MB, 1h, or 100MB,1h")
    pc.add_argument("--keep", type=int, metavar="N", default=None, help="with --rotate, keep only the newest N files")
    pc.add_argument("--protocol", metavar="FILE", action="append", default=None,
                    help="decode a protocol described in a JSON file too (more than once for several)")
    pc.add_argument("--protocols", action="store_true", help="list the described protocols it knows")
    pc.add_argument("--messages", action="store_true", help="print the messages of described protocols, field by field")
    pc.add_argument("--extract", metavar="DIR", default=None,
                    help="save the files HTTP carried in a folder, unchecked (nothing there is replaced)")
    pc.add_argument("--packets", type=int, metavar="N", default=None, help="stop after N packets")
    pc.add_argument("--seconds", type=float, metavar="S", default=None, help="stop after S seconds")
    vs = ap.add_argument_group("versus")
    vs.add_argument("--level", type=int, choices=range(1, 9), default=3, metavar="N",
                    help="the computer's level, 1 (easy) to 8 (hard); default 3")
    vs.add_argument("--two", action="store_true",
                    help="two players on one keyboard (best in a terminal that sends key releases)")
    vs.add_argument("--stage", metavar="STAGE", default=None,
                    help="the stage: dusk, shrine, harbour, peak, village, or a stage file")
    vs.add_argument("--lanes", action="store_true",
                    help="3D-style: sidestep with up (into the screen) or down twice (out of it)")
    vs.add_argument("--watch-cpu", action="store_true", help="watch the computer fight itself")
    web = ap.add_argument_group("http")
    web.add_argument("--send", action="store_true",
                     help="send the request and print the response instead of opening the screen (with a .http "
                          "file: the first request, or the one named by --pick)")
    web.add_argument("--pick", metavar="NAME", default=None, help="the request in a .http file to send (its ### name)")
    web.add_argument("--include", action="store_true", help="with --send, print the status line and headers too")
    web.add_argument("--insecure", action="store_true", help="don't check TLS certificates")
    rec = ap.add_argument_group("recording", "Record what happens on screen to a .cast (asciicast) or .gif file.")
    rec.add_argument("--record", metavar="FILE", default=None,
                     help="record to FILE (.cast, or .gif with Pillow installed); saved when the program ends")
    rec.add_argument("--record-fps", type=int, default=15, metavar="N", help="frames per second to keep (default 15)")
    rec.add_argument("--headless", metavar="WxH", default=None,
                     help="record without a terminal at this size (e.g. 100x30), driven by --keys")
    rec.add_argument("--keys", metavar="SCRIPT", default="wait:3",
                     help="with --headless: keys to press, e.g. \"ctrl+p type:reader wait:1 enter wait:2\"")
    rec.add_argument("--speed", type=float, default=1.0, help="playback speed for play (default 1)")
    ap.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    return ap


def _version() -> str:
    from . import __version__
    return __version__


def main(argv: list[str] | None = None) -> int:
    """Entry point for the ``hearthglyph`` command."""
    ap = build_parser()
    given = sys.argv[1:] if argv is None else argv
    if "--in-background" in given:                         # started by the computer, so there's nowhere to print
        from .bench.atstart import go_unseen
        go_unseen([x.partition("=")[2] for x in given if x.startswith("--with-setting=")])
    args, others = ap.parse_known_args(argv)
    if any(x[:1] == "-" and x != "-" for x in others):
        ap.error(f"unrecognized arguments: {' '.join(others)}")
    if others and args.what == "title" and "title" not in (sys.argv[1:] if argv is None else argv):
        args.what = others.pop(0)
    args.args += others                                    # some Pythons don't take what's after an option (logs --follow FILE) for what it is
    from .errors import HearthglyphException
    from .term import set_theme
    if args.theme:
        set_theme(args.theme)
    for stream in (sys.stdout, sys.stderr):          # what's sent to a file on Windows can't have every letter: those it can't have are written as \\u2713
        if hasattr(stream, "reconfigure") and "utf" not in (stream.encoding or "").lower():
            stream.reconfigure(errors="backslashreplace")
    try:
        return _launch(args, ap)
    except HearthglyphException as e:
        print(f"hearthglyph: {e}", file=sys.stderr)
        return 1
    except BrokenPipeError:                      # output piped into something that stopped reading (head)
        import os
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except (OSError, ValueError):
            pass
        return 0


def _replays():
    """Where fights save their replays."""
    from .term.store import data_dir
    return data_dir("hearthglyph", create=False) / "replays"


def _scene(w: str, args: argparse.Namespace):
    """The scene and window title for a built-in target, or None."""
    from .cards.game import REGISTRY
    if w == "title":
        from .games.title import TitleScene
        return TitleScene(), "hearthglyph"
    if w == "realm":
        from .realm.ui import RealmStartScene
        return RealmStartScene(args.seed), "Ashen Deep"
    if w == "cards":
        from .cards.ui import CardsLauncher
        return CardsLauncher(), "Card Table"
    if w in REGISTRY:
        from .cards.ui import TableScene
        return TableScene(REGISTRY[w], seed=args.seed, resume=args.seed is None), REGISTRY[w].name
    if w == "chase":
        from .games.chase import ChaseMenu
        return ChaseMenu(seed=args.seed), "Alien Chase"
    if w == "wing":
        from .games.wing import wing
        return wing(), "Ember Wing"
    if w == "drive":
        from .games.drive import drive
        return drive(), "Ember Drive"
    if w == "hearth":
        from .games.hearth import hearth
        return hearth(), "Ember Hearth"
    if w == "fall":
        from .games.fall import fall
        return fall(), "Ember Fall"
    if w == "beat":
        from .games.beat import DIFFICULTIES, SONGS, beat
        from .errors import HearthValueError
        name = args.args[0] if args.args else None
        if name is not None and name not in dict(SONGS):
            raise HearthValueError(f"there's no song {name!r}", hint=", ".join(dict(SONGS)))
        level = args.args[1] if len(args.args) > 1 else "normal"
        if level not in DIFFICULTIES:
            raise HearthValueError(f"how hard is one of {', '.join(DIFFICULTIES)}", value=level)
        return beat(name, level), "Ember Beat"
    if w == "arena":
        from .games.arena import arena
        return arena(args.args[0] if args.args else None, seed=args.seed), "Ember Arena"
    if w == "climb":
        from .games.climb import Climb, LevelSelect, load_level
        if args.args:
            return Climb(load_level(args.args[0])), "Ember Climb"
        return LevelSelect(), "Ember Climb"
    if w == "leveledit":
        from .games.climb import editor
        return editor(args.args[0] if args.args else None), "level editor"
    if w == "showcase":
        from .games.showcase import ShowcaseScene
        return ShowcaseScene(), "Showcase"
    if w == "adventures":
        from .realm.library import AdventuresScene
        return AdventuresScene(), "adventures"
    if w == "mapedit":
        if args.args and (Path(args.args[0]).is_dir() or Path(args.args[0]).name == "adventure.json"):
            from .realm.adveditor import AdventureEditor
            return AdventureEditor(args.args[0]), "adventure editor"
        from .realm.editor import MapEditor
        return MapEditor(args.args[0] if args.args else None), "map editor"
    if w == "spriteedit":
        from .realm.spriteedit import editor_for
        return editor_for(args.args[0] if args.args else None), "sprite editor"
    if w == "fx":
        from .bench.fx_ui import FXScene
        return FXScene(), "fx"
    if w == "cyber":
        from .bench.cyber_ui import CyberScene
        return CyberScene(), "cyber"
    if w == "retro":
        from .bench.retro_ui import RetroScene
        return RetroScene(), "retro"
    if w == "ui":
        from .bench.ui_ui import NotepadScene
        return NotepadScene(), "ui"
    if w == "bigtext":
        from .bench.bigtext_ui import BigTextScene
        return BigTextScene(), "bigtext"
    if w == "road":
        from .bench.road_ui import RoadScene
        return RoadScene(), "road"
    if w == "versus":
        from .engine.fight import Character
        from .engine.versus import VersusScene
        from .games.options import sounds
        fighters = [Character.load(p) for p in args.args[:2]]
        p1 = fighters[0] if fighters else None
        p2 = fighters[1] if len(fighters) > 1 else None
        kw = {} if p1 is None else {"p1": p1}
        return VersusScene(p2=p2, level=None if args.two else args.level,
                           left_level=args.level if args.watch_cpu else None, sounds=sounds(),
                           seed=args.seed, stage=args.stage, lanes=args.lanes, replays=_replays(), **kw), "versus"
    if w == "duel":
        from .games.duel import DuelMenu
        from .games.options import sounds
        from .engine.fight import Character
        online = None
        if args.host or args.join:
            online = {"host": args.host, "join": args.join, "key": args.key or "", "port": args.port,
                      "name": args.name, "lag": args.lag, "lanes": args.lanes}
        return DuelMenu(sounds=sounds(), replays=_replays(), seed=args.seed, online=online,
                        extra=[Character.load(p) for p in args.args]), "Ember Duel"
    if w == "trials":
        from .engine.settings import Stats
        from .engine.trials import trials
        from .games.options import sounds
        return trials(stats=Stats("trials"), sounds=sounds(), seed=args.seed), "trials"
    if w == "talos":
        from .games.talos import talos
        return talos(lang=args.lang), "Hearth Kingdom: Lady Talos"
    if w == "moor":
        from .games.moor import MoorScene
        return MoorScene(seed=args.seed), "Lady Talos: Into the Moor"
    if w == "novel":
        from .engine.novel import NovelScene, load_story
        from .errors import HearthValueError
        from .games import options
        from .term.store import Store, data_dir
        if not args.args:
            raise HearthValueError("novel needs a story file", hint="hearthglyph novel STORY.story")
        from .engine.translation import load_translated
        load_story(args.args[0])                  # the story's own mistakes first
        story = load_translated(args.args[0], args.lang)
        store = Store("hearthglyph", kind="progress", folder=data_dir("hearthglyph"))
        return NovelScene(story, sounds=options.sounds(), store=store,
                          name="novel-" + Path(args.args[0]).stem), story.title
    if w == "deep":
        from .games.deep import DeepScene
        return DeepScene(seed=args.seed), "Lady Talos: The Northern Deep"
    if w == "vania":
        import json
        from .engine.vania import SOUNDS, VaniaScene, load_world
        from .errors import HearthValueError
        from .games import options
        from .term.store import Store, data_dir
        if not args.args:
            raise HearthValueError("vania needs a world file", hint="hearthglyph vania WORLD.json")
        try:
            world = load_world(json.loads(Path(args.args[0]).read_text("utf-8")))
        except (OSError, ValueError) as e:
            raise HearthValueError(f"can't read {args.args[0]}: {e}") from e
        store = Store("hearthglyph", kind="progress", folder=data_dir("hearthglyph"))
        return VaniaScene(world, sound=lambda e: options.play(SOUNDS[e], volume=0.5) if e in SOUNDS else None,
                          store=store, name="vania-" + Path(args.args[0]).stem), world.title or "metroidvania"
    if w == "storyedit":
        from .engine.storyedit import storyedit
        target = args.args[0] if args.args else None
        if target == "talos":                     # a copy of Lady Talos's script, drawn with its art
            from .games.talos import STORY
            from .games.talos_art import art
            here = Path("talos.story")
            if not here.exists():
                from .term.store import atomic_write
                atomic_write(here, STORY.read_text("utf-8"))
            return storyedit(here, art=art()), "story editor"
        return storyedit(target), "story editor"
    if w == "replay":
        from .engine.versus import FightReplay, VersusScene
        from .games.options import sounds
        if not args.args:
            from .errors import HearthValueError
            raise HearthValueError("replay needs a file", hint="hearthglyph replay FIGHT.json")
        return VersusScene(replay=FightReplay.load(args.args[0]), sounds=sounds()), "replay"
    if w == "arcade":
        from .engine.arcade import arcade
        from .engine.settings import Stats
        from .games.options import sounds
        return arcade(lanes=args.lanes, stats=Stats("arcade"), sounds=sounds(), seed=args.seed), "arcade"
    if w == "fight":
        from .engine.fight import Character
        from .engine.roster import ROSTER
        from .engine.select import SelectScene
        from .games.options import sounds
        roster = [*ROSTER, *(Character.load(p) for p in args.args)]
        return SelectScene(roster, two=args.two, level=args.level, lanes=args.lanes, sounds=sounds(),
                           seed=args.seed, replays=_replays()), "fight"
    if w == "training":
        from .engine.fight import Character
        from .engine.training import TrainingScene
        from .games.options import sounds
        kw = {"p1": Character.load(args.args[0])} if args.args else {}
        return TrainingScene(stage=args.stage, lanes=args.lanes, sounds=sounds(), seed=args.seed, **kw), "training"
    if w == "defence":
        from .bench.rts_ui import RtsScene
        from .engine.mission import sample_defence
        from .games.options import sounds
        return RtsScene(mission=sample_defence(), sounds=sounds()), "defence"
    if w == "mission":
        from .bench.rts_ui import RtsScene
        from .engine.mission import load_mission, sample_mission
        from .games.options import sounds
        a = args.args or []
        return RtsScene(mission=load_mission(a[0]) if a else sample_mission(), sounds=sounds()), "mission"
    if w == "rtsmap":
        from .bench.rtsmapedit import RtsMapEditor
        a = args.args or []
        return RtsMapEditor(a[0] if a else None, a[1] if len(a) > 1 else None), "rtsmap"
    if w == "unitedit":
        from .bench.unitedit import UnitEditor
        return UnitEditor(args.args[0] if args.args else None), "unitedit"
    if w == "monsteredit":
        from .bench.monsteredit import MonsterEditor
        return MonsterEditor(args.args[0] if args.args else None), "monsteredit"
    if w == "lootedit":
        from .bench.lootedit import LootEditor
        return LootEditor(args.args[0] if args.args else None), "lootedit"
    if w == "delve":
        from .games.delve import delve
        from .games.options import sounds
        return delve(args.seed, sounds=sounds()), "Ember Delve"
    if w == "hold":
        from .games.hold import hold, level_files
        from .games.options import sounds
        from .errors import HearthValueError
        first = args.args[0] if args.args else "1"
        if not first.isdigit() or not 1 <= int(first) <= len(level_files()):
            raise HearthValueError(f"there's no level {first}", hint=f"1 to {len(level_files())}")
        return hold(int(first) - 1, sounds=sounds()), "Ember Hold"
    if w == "front":
        from .games.front import front, missions
        from .games.options import sounds
        from .errors import HearthValueError
        given = args.args[0] if args.args else None
        if given is not None and given.isdigit():
            if not 1 <= int(given) <= len(missions()):
                raise HearthValueError(f"there's no mission {given}", hint=f"1 to {len(missions())}")
            return front(int(given) - 1, sounds=sounds()), "Ember Front"
        return front(sounds=sounds(), folder=given), "Ember Front"
    if w == "banners":
        from .games.banners import banners, battles
        from .errors import HearthValueError
        given = args.args[0] if args.args else None
        if given is not None:
            if not given.isdigit() or not 1 <= int(given) <= len(battles()):
                raise HearthValueError(f"there's no battle {given}", hint=f"1 to {len(battles())}")
            return banners(int(given) - 1), "Ember Banners"
        return banners(), "Ember Banners"
    if w == "crypt":
        from .games.crypt import crypt
        from .games.options import sounds
        return crypt(args.args[0] if args.args else None, sounds=sounds()), "Ember Crypt"
    if w == "dungeon":
        from .engine.crawl import Crawl
        from .engine.dungeon import EMBER_CELLAR, load_dungeon
        from .games.options import sounds
        return Crawl(load_dungeon(args.args[0]) if args.args else EMBER_CELLAR, sounds=sounds()), "dungeon"
    if w == "dungeonedit":
        from .games.crypt import editor
        from .games.options import sounds
        return editor(args.args[0] if args.args else None, sounds=sounds()), "dungeon editor"
    if w == "stageedit":
        from .bench.stageedit import StageEditor
        return StageEditor(args.args[0] if args.args else None), "stage editor"
    if w == "fighteredit":
        from .bench.fighteredit import FighterEditor
        return FighterEditor(args.args[0] if args.args else None), "fighter editor"
    if w == "moveedit":
        from .bench.moveedit import MoveEditor
        return MoveEditor(args.args[0] if args.args else None), "move editor"
    if w == "frames":
        from .bench.frames_ui import FramesScene
        if args.args:
            from .engine.fight import Character
            return FramesScene(Character.load(args.args[0])), "frames"
        return FramesScene(), "frames"
    if w == "atlas":
        from .bench.atlas_ui import AtlasScene
        return AtlasScene(seed=args.seed if args.seed is not None else 3), "atlas"
    if w == "loot":
        from .bench.loot_ui import LootScene
        return LootScene(seed=args.seed if args.seed is not None else 1), "loot"
    if w == "minds":
        from .bench.minds_ui import MindsScene
        return MindsScene(seed=args.seed if args.seed is not None else 3), "minds"
    if w == "genlab":
        from .bench.genlab import GenLab
        return GenLab(seed=args.seed if args.seed is not None else 1), "genlab"
    if w == "jobedit":
        from .bench.jobedit import JobEditor
        return JobEditor(args.args[0] if args.args else None), "jobedit"
    if w == "tracker":
        from .bench.tracker import Tracker
        return Tracker(args.args[0] if args.args else None), "tracker"
    if w == "tacticsmap":
        from .bench.tacticsmapedit import TacticsMapEditor
        return TacticsMapEditor(args.args[0] if args.args else None), "tacticsmap"
    if w == "tactics":
        from .bench.tactics_ui import TacticsScene
        from .engine.tactics import load_tactics
        a = args.args or []
        return TacticsScene(load_tactics(a[0]) if a else None, seed=args.seed if args.seed is not None else 1), "tactics"
    if w == "rts":
        from .bench.rts_ui import RtsScene
        from .games.options import sounds
        return RtsScene(seed=args.seed if args.seed is not None else 1, sounds=sounds()), "rts"
    if w == "paths":
        from .bench.paths_ui import PathsScene
        return PathsScene(seed=args.seed if args.seed is not None else 7), "paths"
    if w == "modeledit":
        from .bench.modeledit import ModelEditor
        return ModelEditor(args.args[0] if args.args else None), "3D model editor"
    if w == "checkedit":
        from .bench.checkedit import CheckEditor
        return CheckEditor(args.args[0] if args.args else None), "check editor"
    if w == "ruleedit":
        from .bench.ruleedit import RuleEditor
        return RuleEditor(args.args[0] if args.args else None), "firewall rule editor"
    if w == "formatedit":
        from .bench.formatedit import FormatEditor
        return FormatEditor(args.args[0] if args.args else None, args.args[1] if len(args.args) > 1 else None), "log format editor"
    if w == "detectedit":
        from .bench.detectedit import DetectEditor
        return DetectEditor(args.args[0] if args.args else None, args.args[1:] if args.args else ()), "detection rule editor"
    if w == "armouryedit":
        from .bench.armouryedit import ArmouryEditor
        return ArmouryEditor(args.args[0] if args.args else None), "armoury editor"
    if w == "worldedit":
        from .bench.worldedit import WorldEditor
        return WorldEditor(args.args[0] if args.args else None), "3D level editor"
    if w == "shoot":
        from .engine.level3d import load_level3d
        from .engine.shoot3d import play_level
        from .games.options import sounds
        return play_level(load_level3d(args.args[0] if args.args else "bone-cellar"), sounds=sounds()), "shoot"
    if w == "world":
        from .bench.world_ui import WorldScene
        if args.args:                                       # a level or a dungeon to play
            from .engine.dungeon import load_dungeon
            from .engine.level3d import LEVELS, load_level3d
            from .engine.shoot3d import play_level
            from .games.options import sounds
            what = args.args[0]
            made = load_level3d(what) if what in LEVELS or what.lower().endswith(".json") else load_dungeon(what)
            return play_level(made, sounds=sounds()), "world"
        return WorldScene(), "world"
    if w == "models":
        from .bench.modelview import ModelView
        return ModelView(args.args[0] if args.args else None), "models"
    if w == "3d":
        from .bench.space3d_ui import Space3DScene
        return Space3DScene(), "3d"
    if w == "sectors":
        from .bench.sectors_ui import SectorsScene
        return SectorsScene(), "sectors"
    if w == "distort":
        from .bench.distort_ui import DistortScene
        return DistortScene(), "distort"
    if w == "sprites":
        from .bench.sprites_ui import SpritesScene
        return SpritesScene(), "sprites"
    if w == "iso":
        from .bench.iso_ui import IsoScene
        return IsoScene(), "iso"
    if w == "steampunk":
        from .bench.steampunk_ui import SteampunkScene
        return SteampunkScene(), "steampunk"
    if w == "weather":
        from .bench.weather_ui import WeatherScene
        return WeatherScene(), "weather"
    if w == "particles":
        from .bench.particles_ui import ParticlesScene
        return ParticlesScene(), "particles"
    if w == "fxedit":
        from .bench.fxeditor import FXEditor
        return FXEditor(args.args[0] if args.args else None), "FX editor"
    if w == "sounds":
        from .bench.soundmaker import SoundMaker
        return SoundMaker(args.args[0] if args.args else None), "sound maker"
    if w == "sequencer":
        from .bench.sequencer import Sequencer
        return Sequencer(args.args[0] if args.args else None), "sequencer"
    if w == "voices":
        from .bench.voicelab import VoiceLab
        return VoiceLab(args.args[0] if args.args else None), "voice lab"
    return None


def _size(text: str, ap: argparse.ArgumentParser) -> tuple[int, int]:
    try:
        w, h = (int(v) for v in text.lower().split("x"))
        if w < 10 or h < 4 or w > 500 or h > 200:
            raise ValueError
        return w, h
    except ValueError:
        ap.error(f"--headless needs a size like 100x30 (10x4 to 500x200), not {text!r}")
        raise


def _launch(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    from .term import App
    w = args.what
    adventure = None
    if w == "play":
        if len(args.args) != 1:
            ap.error("play needs an adventure folder or a recording: hearthglyph play my-quest")
        from .realm.adventure import is_adventure
        target = Path(args.args[0])
        if target.is_dir() or is_adventure(target):
            from .realm.ui import RealmStartScene
            start = RealmStartScene(args.seed, str(target))     # a broken adventure is reported by main()
            adventure = (start, start.story["title"])
        else:
            from .term.record import play
            play(args.args[0], speed=args.speed)
            return 0
    if w == "view":
        if len(args.args) > 2:
            ap.error("view takes one file, or two to compare: hearthglyph view old.json new.json")
        from .term.view import view
        view(*args.args, kind=args.view_as, follow=args.follow, mouse=not args.no_mouse, fps=args.fps,
             debug=args.debug, log_file=args.log)
        return 0
    if w == "new":
        if len(args.args) != 1:
            ap.error("new needs a name: hearthglyph new my-app")
        from .scaffold import new_project
        files = new_project(args.args[0], args.template)
        folder = min((f.parent for f in files), key=lambda p: len(p.parts))   # the project's own folder
        print(f"made {folder}:")
        for f in files:
            print(f"  {f.relative_to(folder).as_posix()}")
        if args.template == "adventure":
            print(f"\nnext:\n  hearthglyph play {folder}\n  hearthglyph mapedit {folder}")
            return 0
        if args.template == "platformer":
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  python game.py --dev\n  python game.py --edit\n  pytest")
            return 0
        if args.template == "dungeon":
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  python game.py --edit\n  pytest")
            return 0
        if args.template == "fighter":
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  python game.py --edit fighters/1-ash.json\n"
                  f"  python game.py --host\n  pytest")
            return 0
        if args.template == "roguelike":
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  python game.py --monsters\n  python game.py --loot\n  pytest")
            return 0
        if args.template == "shooter":
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  python game.py --edit\n  python game.py --armoury\n  pytest")
            return 0
        if args.template == "tactics":
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  python game.py --edit\n  python game.py --jobs\n  pytest")
            return 0
        if args.template == "rhythm":
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  python game.py --tracker 1\n  python game.py --beat\n"
                  f"  pytest")
            return 0
        if args.template == "blocks":
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  python game.py --pieces\n  pytest")
            return 0
        if args.template == "novel":
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  python game.py --edit\n  pytest")
            return 0
        if args.template == "deck":
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  python game.py --check\n"
                  f"  hearthglyph spriteedit pictures/wolf.json\n  pytest")
            return 0
        if args.template == "vania":
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  python game.py --check\n"
                  f"  hearthglyph spriteedit pictures/hero-stand.json\n  pytest")
            return 0
        if args.template in ("match", "racer", "shmup"):
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  pytest")
            return 0
        if args.template == "strategy":
            print(f"\nnext:\n  cd {folder}\n  python game.py\n  python game.py --edit maps/1-meadow.json\n"
                  f"  python game.py --units\n  pytest")
            return 0
        if args.template == "check":
            print(f"\nnext:\n  cd {folder}\n  hearthglyph checkedit checks.json\n"
                  "  hearthglyph scan --checks checks.json --checks harder.py --check try\n  pytest")
            return 0
        if args.template == "firewall":
            print(f"\nnext:\n  cd {folder}\n  hearthglyph ruleedit home.rules\n  hearthglyph firewall home.rules --tries\n  pytest")
            return 0
        if args.template == "logs":
            print(f"\nnext:\n  cd {folder}\n  hearthglyph formatedit oven.logformat oven.txt\n  hearthglyph logs --log-format oven.logformat --tries\n"
                  "  hearthglyph logs --log-format oven.logformat oven.txt\n  pytest")
            return 0
        if args.template == "detect":
            print(f"\nnext:\n  cd {folder}\n  hearthglyph detectedit oven.yml oven.jsonl\n  hearthglyph detect --rules oven.yml oven.jsonl\n  pytest")
            return 0
        if args.template == "protocol":
            print(f"\nnext:\n  cd {folder}\n  python sample.py\n  hearthglyph pcap sample.pcap --protocol protocol.json\n  pytest")
            return 0
        main_file = "app.py" if args.template == "app" else "tool.py"
        print(f"\nnext:\n  cd {folder}\n  python {main_file}\n  pytest")
        return 0
    if w == "translate":
        return _translate(args)
    if w == "pack":
        return _pack(args)
    if w == "decode":
        return _decode(args, ap)
    if w == "url":
        return _url(args, ap)
    if w == "http":
        return _http(args, ap)
    if w == "ip":
        return _ip(args, ap)
    if w == "dns":
        return _dns(args, ap)
    if w == "headers":
        return _headers(args, ap)
    if w == "sockets":
        return _sockets(args, ap)
    if w == "ports":
        return _ports(args, ap)
    if w == "scan":
        return _scan(args, ap)
    if w == "firewall":
        return _firewall(args, ap)
    if w == "logs":
        return _logs(args, ap)
    if w == "detect":
        return _detect(args, ap)
    if w == "netwatch":
        return _netwatch(args, ap)
    if w == "pcap":
        return _pcap(args, ap)
    if w == "colors":
        return _colors(args, ap)
    if (args.join or args.key) and w != "duel":
        ap.error("--join and --key are for duel (for a card game: hearthglyph join ADDRESS)")
    if args.join and args.host:
        ap.error("--host or --join, not both")
    if not 0 <= args.lag <= 2000:
        ap.error("--lag is from 0 to 2000 milliseconds")
    if w in ("join", "watch"):
        if len(args.args) != 1:
            ap.error(f"{w} needs the host's address: hearthglyph {w} 192.168.1.20")
        from .cards.online import JoinScene, _prefs
        found = (JoinScene(args.args[0], args.name or _prefs().get("name", "Player"), watch=w == "watch"),
                 "Card Table")
    elif args.host and w != "duel":
        from .cards.game import REGISTRY
        if w not in REGISTRY:
            ap.error("--host needs a card game key or duel, e.g. hearthglyph hearts --host")
        from .cards.online import HostLobby, _prefs
        found = (HostLobby(REGISTRY[w], args.players, args.name or _prefs().get("name", "Host"), args.port,
                           seed=args.seed), REGISTRY[w].name)
    else:
        found = adventure
    if args.headless and not args.record:
        ap.error("--headless only makes sense with --record FILE")
    if w.endswith(".py"):
        return _run_file(Path(w), args, ap)
    if found is None:
        from .errors import HearthglyphException
        _language(args)                           # before the scene is made, so it starts in it
        try:
            found = _scene(w, args)
        except HearthglyphException as e:
            ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if found is None:
        ap.error(f"unknown target {w!r} (try: {', '.join(TARGETS)}, a card game key, or a .py file)")
    scene, title = found
    if args.headless:
        from .term.record import record_script
        path = record_script(scene, args.record, args.keys, size=_size(args.headless, ap), fps=args.record_fps,
                             title=f"hearthglyph {w}" if w != "title" else "hearthglyph")
        print(f"recorded {path}")
        return 0
    app = App(scene, title=title, mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
    from .games.options import apply
    from .cards.game import REGISTRY
    apply(app, sound=w in GAMES or w in REGISTRY)    # the saved theme and speed; menus' sounds in games
    _language(args)
    from .games.options import SONG_FOR, play_music, stop_music
    if w in SONG_FOR and w != "title":                # the title plays its own when it starts
        play_music(app, SONG_FOR[w])
    if args.record:
        app.record(args.record, fps=args.record_fps)
    try:
        app.run()
    finally:
        stop_music()
    _report(app)
    if w == "title" and scene.wanted:
        return _from_menu(scene, args, ap)
    return 0


def _from_menu(menu: Any, args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """Open what was chosen in the menu, as the command with its name does, and then the menu where it was, for as long as something's chosen."""
    import copy
    from .errors import HearthglyphException
    from .games.options import stop_music
    from .term import App
    from .games.options import apply
    while menu.wanted:
        (what, *more), menu.wanted = menu.wanted, []
        chosen = copy.copy(args)
        chosen.what, chosen.args, chosen.record = what, more, None
        ap.in_menu = True                                              # type: ignore[attr-defined]
        try:
            _launch(chosen, ap)
        except HearthglyphException as e:
            menu.sorry = str(e)
        except KeyboardInterrupt:
            pass
        finally:
            ap.in_menu = False                                         # type: ignore[attr-defined]
        app = App(menu, title="hearthglyph", mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
        apply(app, sound=True)
        _language(args)
        try:
            app.run()
        finally:
            stop_music()
        _report(app)
    return 0


def _language(args: argparse.Namespace) -> None:
    """The games' words in the saved language, or in ``--lang`` (where there's a words file)."""
    from .games.options import _load, apply_language
    opts = _load()
    apply_language(args.lang or (opts.get("language", "en") if opts is not None else "en"))


def _pack(args: argparse.Namespace) -> int:
    """``hearthglyph pack FOLDER``: the program, its files and hearthglyph in one runnable file."""
    from .errors import HearthValueError
    from .pack import pack
    if len(args.args) != 1:
        raise HearthValueError("pack needs a program's folder (or a .py file)", hint="hearthglyph pack .")
    done = pack(args.args[0], out=args.out, main=args.main)
    try:
        shown = done.path.relative_to(Path.cwd())
    except ValueError:
        shown = done.path
    print(f"packed {shown}: {len(done.files)} of the program's files and hearthglyph, "
          f"{done.size / 2**20:.1f} MB, starting from {done.main}")
    print(f"\nrun it anywhere with Python 3.10 or newer (nothing to install):\n  python {shown}")
    return 0


def _translate(args: argparse.Namespace) -> int:
    """``hearthglyph translate STORY LANG``: write the translation file, or bring it up to date."""
    from .engine.novel import load_story
    from .engine.translation import (check_translation, load_translation, progress, translation_path,
                                     translation_text)
    from .errors import HearthValueError
    from .term.store import atomic_write
    if len(args.args) != 2:
        raise HearthValueError("translate needs a story and a language", hint="hearthglyph translate my.story es")
    source, lang = args.args
    if source == "words":
        return _translate_words(lang)
    if source == "talos":                         # a copy of Lady Talos's script, beside its translation
        from .games.talos import STORY
        here = Path("talos.story")
        if not here.exists():
            atomic_write(here, STORY.read_text("utf-8"))
        source = str(here)
    story = load_story(source)
    path = translation_path(source, lang)
    old = load_translation(path) if path.exists() else None
    if old is not None and old.language != lang:
        raise HearthValueError(f"{path.name} says it's in {old.language}, not {lang}")
    stale = sum(1 for p in check_translation(story, old) if "no longer has" in p) if old else 0
    atomic_write(path, translation_text(story, lang, old, source=Path(source).name))
    done, total = progress(story, load_translation(path))
    print(f"{'brought up to date' if old else 'wrote'} {path}: {done} of {total} lines translated"
          + (f"; {stale} the story no longer has, kept at the end as comments" if stale else ""))
    print(f"\nnext:\n  hearthglyph storyedit {path}      # translate it, with what's left on the side\n"
          f"  hearthglyph novel {source} --lang {lang}  # read it")
    return 0


def _translate_words(lang: str) -> int:
    """``hearthglyph translate words LANG``: the games' words file, started or brought up to date."""
    from .games.options import words_files
    from .term.store import atomic_write
    from .term.words import collect_words, load_words, words_text
    package = Path(__file__).resolve().parent
    found = collect_words([p for p in sorted(package.iterdir()) if p.is_dir() and p.name not in
                           ("bench", "templates", "__pycache__")], root=package.parent)
    _found_lang, old = load_words(*words_files(lang))
    source = Path.cwd() / "hearthglyph" / "games" / "words"
    path = source / f"{lang}.words" if source.is_dir() else Path.cwd() / f"hearthglyph.{lang}.words"
    known = {text for _f, text in found}
    atomic_write(path, words_text(found, lang, old, title="hearthglyph's games"))
    done = sum(1 for _f, text in found if old.get(text))
    gone = sum(1 for k in old if k not in known)
    print(f"{'brought up to date' if old else 'wrote'} {path}: {done} of {len(found)} translated"
          + (f"; {gone} no longer shown, kept at the end as comments" if gone else ""))
    print(f"\nnext: fill in the = lines, then choose it in Options → Language, or: hearthglyph --lang {lang}")
    return 0


def _decode(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    from .bench.decode import OPS, Recipe, describe, magic
    if args.list_ops:
        group = None
        for o in OPS.values():
            if o.group != group:
                group = o.group
                print(f"\n{group}")
            settings = " ".join(f"{k}={v!r}" if v == "" else f"{k}={v}" for k, v in o.params.items())
            print(f"  {o.id:<22} {o.title}" + (f"  [{settings}]" if settings else "") + (f" - {o.hint}" if o.hint else ""))
        return 0
    if len(args.args) > 1:
        ap.error("decode takes one file (or --text, or piped input)")
    if args.text is not None:
        data = args.text.encode("utf-8")
    elif args.args:
        try:
            data = Path(args.args[0]).expanduser().read_bytes()
        except OSError as e:
            print(f"hearthglyph: couldn't read {args.args[0]}: {e.strerror or e}", file=sys.stderr)
            return 1
    elif not sys.stdin.isatty():
        data = sys.stdin.buffer.read()
    else:
        data = b""
    printing = args.recipe is not None or args.magic or args.describe
    if not printing:
        if not sys.stdin.isatty():
            ap.error("piped input needs --recipe, --magic or --describe (the screen needs the keyboard)")
        from .bench.decode_ui import run_decode
        run_decode(data, mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
        return 0
    if args.describe:
        import json
        print(json.dumps(describe(data), indent=2, ensure_ascii=False))
        return 0
    if args.magic:
        found = magic(data)
        print(f"recipe: {found.recipe.text() or '(nothing to decode)'}", file=sys.stderr)
        out = found.output
    else:
        result = Recipe.parse(args.recipe).run(data)
        if not result.ok:
            bad = next(i for i, s in enumerate(result.steps) if s.error)
            print(f"hearthglyph: step {bad + 1} ({result.steps[bad].step.op}): {result.error}", file=sys.stderr)
            return 1
        out = result.output
    sys.stdout.buffer.write(out)
    if sys.stdout.isatty() and not out.endswith(b"\n"):
        sys.stdout.buffer.write(b"\n")
    sys.stdout.flush()
    return 0


def _url(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    from .bench.url import assess, assess_many, defang, extract_urls, refang, report_csv, report_json, \
        report_markdown
    from .bench.url_ui import own_domains, run_url
    own = [d.strip() for d in args.own.split(",") if d.strip()] if args.own else own_domains()
    if len(args.args) > 1:
        ap.error("url takes one URL or one file (quote a URL with & or ? in it)")
    target = args.args[0] if args.args else ""
    printing = args.format or args.defang or args.refang or args.indicators or args.network or not sys.stdin.isatty()
    if not printing:
        run_url(target, own, mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
        return 0
    is_file = bool(target) and Path(target).is_file()
    if is_file:
        text = Path(target).read_text("utf-8", errors="replace")
    elif target:
        text = target
    else:
        text = sys.stdin.read()
    if args.defang or args.refang:
        from .bench.url import defang_text
        sys.stdout.write(defang_text(refang(text)) if args.defang else refang(text))
        if not text.endswith("\n"):
            sys.stdout.write("\n")
        return 0
    if args.indicators:
        from .bench.url import extract_indicators
        found = extract_indicators(text)
        if args.format == "json":
            import json
            print(json.dumps(found, indent=2))
        else:
            for kind, values in found.items():
                if values:
                    print(f"{kind}:")
                    for v in values:
                        print(f"  {defang(v) if kind == 'urls' else v}")
        return 0
    urls = extract_urls(text) if (is_file or not target) else [target]
    single = bool(target) and not is_file
    if args.network:
        if not single:
            ap.error("--network checks one URL at a time")
        from .bench.netcheck import check
        a = assess(target, own)
        rep = check(a, own=own, allow_private=args.allow_private)
        if args.format == "json":
            import json
            print(json.dumps({**a.to_dict(), "network": rep.to_dict(),
                              "score_with_network": min(100, a.score + sum(s.weight for s in rep.signs))}, indent=2))
        else:
            print(a.text())
            print("\nNetwork checks:")
            for ln in rep.lines():
                print("  " + ln)
            for s_ in rep.signs:
                print(f"  {s_}")
            print(f"\nWith the network checks: {min(100, a.score + sum(x.weight for x in rep.signs))}/100")
        return 0
    if single and (args.format or "text") == "text":
        print(assess(target, own).text())
        return 0
    items = assess_many(urls, own)
    fmt = args.format or "text"
    if fmt == "json":
        print(report_json(items))
    elif fmt == "csv":
        sys.stdout.write(report_csv(items))
    elif fmt == "markdown":
        sys.stdout.write(report_markdown(items))
    else:
        for a in sorted(items, key=lambda a: -a.score):
            top = max(a.signs, key=lambda s: s.weight).detail if a.signs else ""
            print(f"{a.score:>3}  {a.verdict:<19}  {a.defanged}" + (f"\n     {top}" if top else ""))
    return 0


def _colors(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    from .bench.colors import EXPORTS, analyse, export_palette, report
    from .bench.colors_ui import _parse, run_colors
    from .errors import HearthglyphException
    from .term import chroma
    try:
        colors = [_parse(c) for c in args.args]
        background = _parse(args.contrast) if args.contrast else None
    except HearthglyphException as e:
        ap.error(e.message)
    if args.harmony and args.harmony not in chroma.HARMONIES:
        ap.error(f"--harmony is one of {', '.join(chroma.HARMONIES)}")
    if args.simulate and args.simulate not in chroma.VISION:
        ap.error(f"--simulate is one of {', '.join(chroma.VISION)}")
    if args.export and args.export not in EXPORTS:
        ap.error(f"--export is one of {', '.join(EXPORTS)}")
    if args.ramp is not None and not 1 <= args.ramp <= 32:
        ap.error("--ramp is 1 to 32 shades")
    if args.format not in (None, "text", "json"):
        ap.error("colors prints --format text or json")
    printing = (args.ramp or args.harmony or args.contrast or args.simulate or args.export or args.format
                or not sys.stdout.isatty())
    if not printing:
        run_colors(colors[0] if colors else None, mouse=not args.no_mouse, fps=args.fps, debug=args.debug,
                   log_file=args.log)
        return 0
    if not colors:
        ap.error("give one or more colours to describe, e.g. hearthglyph colors '#e04a1a' --ramp 5")
    if args.export:
        shades = [s for c in colors for s in (chroma.ramp(c, args.ramp) if args.ramp else [c])]
        sys.stdout.write(export_palette(shades, args.export))
        return 0
    if args.format == "json":
        import json
        found = [analyse(c, args.ramp, args.harmony, background, args.simulate) for c in colors]
        print(json.dumps(found if len(found) > 1 else found[0], indent=2))
        return 0
    swatches = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    sys.stdout.write(report(colors, args.ramp, args.harmony, background, args.simulate, swatches=swatches))
    return 0


def _ip(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    import json
    from .bench.ip import analyse, find_addresses, kind_of, load_lists, merge, on_lists, report
    from .errors import HearthglyphException
    if args.format not in (None, "text", "json", "csv"):
        ap.error("ip prints --format text, json or csv")
    prefix = None
    if args.subnets is not None:
        try:
            prefix = int(args.subnets.lstrip("/"))
        except ValueError:
            ap.error("--subnets is a prefix length, like 24 or /24")
    lists = load_lists(*args.lists) if args.lists else None
    targets = list(args.args)
    file_text = None
    if len(targets) == 1 and Path(targets[0]).is_file():
        file_text = Path(targets[0]).read_text("utf-8", errors="replace")
    elif not targets and not sys.stdin.isatty():
        file_text = sys.stdin.read()
    printing = (args.format or prefix is not None or args.count is not None or args.merge or not sys.stdout.isatty()
                or len(targets) > 1)
    if args.merge:
        items = targets if file_text is None else [ln.split("#", 1)[0].strip() for ln in file_text.splitlines()]
        nets = merge([i for i in items if i])
        if args.format == "json":
            print(json.dumps([str(n) for n in nets]))
        else:
            print("\n".join(str(n) for n in nets))
        return 0
    if file_text is not None:
        found = find_addresses(file_text)
        from .bench.ip_ui import saved_lists
        lists = lists if lists is not None else saved_lists()
        if not printing:
            from .bench.ip_ui import IpListScene
            from .term import App
            app = App(IpListScene(file_text, Path(targets[0]).name if targets else "piped in", lists), title="ip",
                      mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
            app.keymap.standard()
            app.run()
            return 0
        rows = [{"address": str(a), "count": n, "kind": kind_of(a)[0],
                 "lists": [name for name, _ in on_lists(a, lists)]} for a, n in found]
        if args.format == "json":
            print(json.dumps(rows, indent=2))
        elif args.format == "csv":
            import csv
            w = csv.writer(sys.stdout)
            w.writerow(["address", "count", "kind", "lists"])
            for r in rows:
                w.writerow([r["address"], r["count"], r["kind"], " ".join(r["lists"])])
        else:
            for r in rows:
                on = ("  on " + ", ".join(r["lists"])) if r["lists"] else ""
                print(f"{r['address']:<40} {r['count']:>6}  {r['kind']}{on}")
        return 0
    if not printing:
        from .bench.ip_ui import run_ip
        run_ip(targets[0] if targets else "", lists, mouse=not args.no_mouse, fps=args.fps, debug=args.debug,
               log_file=args.log)
        return 0
    if not targets:
        ap.error("give an address, a network or a range, e.g. hearthglyph ip 10.1.2.3/24")
    out = []
    for t in targets:
        try:
            out.append(analyse(t, lists, prefix, args.count))
        except HearthglyphException as e:
            ap.error(e.message if not e.hint else f"{e.message} ({e.hint})")
    if args.format == "json":
        print(json.dumps(out if len(out) > 1 else out[0], indent=2))
    else:
        sys.stdout.write("\n".join(report(f) for f in out))
    return 0


def _dns(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    import json
    from .bench.dns import (COMMON_TYPES, TYPES, DnsError, agreement, answer_text, compare, query)
    if args.format not in (None, "text", "json"):
        ap.error("dns prints --format text or json")
    name = args.args[0] if args.args else ""
    types = [t.upper() for t in args.args[1:]]
    for t in types:
        if t not in TYPES and not t.startswith("TYPE"):
            ap.error(f"unknown record type {t} (try {', '.join(COMMON_TYPES)})")
    server = args.server[0] if args.server else None
    printing = (args.format or args.mail or args.compare or args.short or args.tcp or types
                or not sys.stdout.isatty())
    if not printing:
        from .bench.dns_ui import run_dns
        run_dns(name, server, mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
        return 0
    if not name:
        ap.error("give a name to look up, e.g. hearthglyph dns example.com MX")
    if args.mail:
        from .bench.mailauth import check_mail
        rep = check_mail(name, server, selectors=args.selector or ())
        print(json.dumps(rep.to_dict(), indent=2) if args.format == "json" else rep.text(), end="" if
              args.format != "json" else "\n")
        return 1 if rep.worst == "bad" else 0
    if args.compare:
        t = types[0] if types else "A"
        results = compare(name, t, args.server)
        if args.format == "json":
            print(json.dumps([{"server": s, **(a.to_dict() if not isinstance(a, DnsError) else {"error": a.message})}
                              for s, a in results], indent=2))
            return 0
        groups = agreement(results)
        print("They all agree." if len(groups) == 1 else f"They give {len(groups)} different answers.")
        for answer, servers in groups.items():
            print(f"\n{answer}")
            for s in servers:
                a = dict(results)[s]
                print(f"  {s}" + (f"  {a.ms:.0f} ms" if not isinstance(a, DnsError) else ""))
        return 0 if len(groups) == 1 else 1
    out = []
    for t in types or (["A", "AAAA"] if not args.short else ["A"]):
        try:
            out.append(query(name, t, server, tcp=args.tcp))
        except DnsError as e:
            print(f"hearthglyph: {e}", file=sys.stderr)
            return 1
    if args.format == "json":
        print(json.dumps([a.to_dict() for a in out] if len(out) > 1 else out[0].to_dict(), indent=2))
    else:
        sys.stdout.write(("" if args.short else "\n").join(answer_text(a, short=args.short) for a in out))
    return 0 if all(a.rcode == "NOERROR" for a in out) else 1


def _headers(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    import json
    from .bench.headers import analyse, network_findings
    if args.format not in (None, "text", "json"):
        ap.error("headers prints --format text or json")
    if len(args.args) > 1:
        ap.error("headers reads one email: a .eml file, or what's piped in")
    data: bytes | str = ""
    if args.args:
        try:
            data = Path(args.args[0]).read_bytes()
        except OSError as e:
            ap.error(f"couldn't read {args.args[0]}: {e.strerror or e}")
    elif not sys.stdin.isatty():
        data = sys.stdin.buffer.read()
    own = [d.strip().lower() for d in (args.own or "").replace(",", " ").split() if "." in d]
    if not args.format and sys.stdout.isatty():
        from .bench.headers_ui import run_headers
        text = data.decode("utf-8", "replace") if isinstance(data, bytes) else data
        run_headers(text, own, mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
        return 0
    if not data:
        ap.error("give an email: hearthglyph headers message.eml (or pipe its headers in)")
    a = analyse(data, own)
    found = network_findings(a, args.server[0] if args.server else None) if args.network else None
    if args.format == "json":
        out = a.to_dict()
        if found is not None:
            out["sender_checks"] = [{"level": f.level, "text": f.text} for f in found]
        print(json.dumps(out, indent=2))
    else:
        sys.stdout.write(a.text())
        if found is not None:
            sys.stdout.write("\nSender checks (DNS)\n" + "".join(f"  {f}\n" for f in found))
    return 0 if a.score < 50 else 1


def _sockets(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    from .bench.sockets import Listener, parse_input, talk
    if args.format not in (None, "text", "json"):
        ap.error("sockets prints --format text or json")
    proto = "udp" if args.udp else "tls" if args.tls else "tcp"
    if args.listen is not None and args.tls:
        ap.error("--listen takes tcp or udp, not --tls")
    host, port = "", 0
    if args.listen is None:
        target = " ".join(args.args)
        import re as _re
        m = (_re.fullmatch(r"\[([^\]]+)\]:(\d+)", target) or _re.fullmatch(r"(\S+?)[: ](\d+)", target.strip()))
        if not m:
            ap.error("give a host and port: hearthglyph sockets example.com:80 (or --listen PORT)")
        host, port = m.group(1), int(m.group(2))
    printing = args.say or args.wait is not None or args.format or not sys.stdout.isatty()
    if not printing:
        from .bench.sockets_ui import run_sockets
        run_sockets(host=host, port=args.listen if args.listen is not None else port, proto=proto,
                    listen=args.listen is not None, bind="0.0.0.0" if args.everywhere else "127.0.0.1",
                    echo=args.echo, verify=not args.insecure, ending=args.ending, mouse=not args.no_mouse,
                    fps=args.fps, debug=args.debug, log_file=args.log)
        return 0
    if args.listen is not None:
        import time as _time
        ear = Listener(args.listen, proto, "0.0.0.0" if args.everywhere else "127.0.0.1", args.echo).start()
        shown = 0
        try:
            while True:
                lines = ear.transcript.lines("hex" if args.hex else "text", times=True)
                for _way, line in lines[shown:]:
                    print(line, flush=True)
                shown = len(lines)
                _time.sleep(0.1)
        except KeyboardInterrupt:
            ear.close()
        return 0
    say = [parse_input(t, ending=args.ending) for t in args.say or []]
    t = talk(host, port, say, proto, 2.0 if args.wait is None else args.wait, verify=not args.insecure)
    if args.format == "json":
        print(t.to_json())
    else:
        sys.stdout.write(t.text("hex" if args.hex else "text"))
    return 0


def _ports(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    import json
    from .bench.ports import check, findings, is_own_network, listening, parse_ports
    from .errors import HearthglyphException
    if args.format not in (None, "text", "json", "csv"):
        ap.error("ports prints --format text, json or csv")
    host = args.args[0] if args.args else ""
    spec = ",".join(args.args[1:]) or "common"
    try:
        ports = parse_ports(spec) if host else []
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if host and not args.mine and not is_own_network(host):
        ap.error(f"{host} isn't this computer or on your private network: check it only if it's yours, or you "
                 "have permission to test it, and say so with --mine")
    printing = args.format or not sys.stdout.isatty()
    if not printing:
        from .bench.ports_ui import run_ports
        run_ports(host, spec if host else "", mouse=not args.no_mouse, fps=args.fps, debug=args.debug,
                  log_file=args.log)
        return 0
    if host:
        try:
            results = check(host, ports, timeout=1.0 if args.timeout is None else args.timeout)
        except HearthglyphException as e:
            ap.error(e.message)
        shown = [r for r in results if r.state == "open"] if args.format != "json" else results
        if args.format == "json":
            print(json.dumps([r.to_dict() for r in shown], indent=2))
        elif args.format == "csv":
            print("port,state,service,ms,banner")
            for r in shown:
                print(f"{r.port},{r.state},{r.service},{'' if r.ms is None else round(r.ms, 1)},\"{r.banner}\"")
        else:
            counts = {k: sum(1 for r in results if r.state == k) for k in ("open", "closed", "filtered")}
            print(f"{host}: {counts['open']} open, {counts['closed']} closed, {counts['filtered']} filtered")
            for r in shown:
                print(f"{r.port:>5}  {r.service:<14} {r.banner}".rstrip())
        return 0
    found = listening()
    if args.format == "json":
        print(json.dumps([p.to_dict() for p in found], indent=2))
    elif args.format == "csv":
        print("port,proto,address,reach,service,process,pid")
        for p in found:
            print(f"{p.port},{p.proto},{p.address},{p.reach},{p.service},{p.process},{p.pid or ''}")
    else:
        for p in found:
            print(f"{p.port:>5}  {p.proto:<5} {p.address:<16} {p.reach:<19} {p.service:<14} {p.process}"
                  + (f" ({p.pid})" if p.pid else ""))
        for level, text in findings(found):
            print(("⚠ " if level == "warn" else "· ") + text)
    return 0


def _firewall(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    import json
    from .bench.firewall import ORDERS, firewalls_csv, read_file, read_firewalls, read_text
    from .errors import HearthglyphException
    if args.format not in (None, "text", "json", "csv"):
        ap.error("firewall prints --format text, json or csv")
    if len(args.args) > 1:
        ap.error("firewall reads one file at a time")
    path = args.args[0] if args.args else ""
    if sum(map(bool, (args.allowed, args.audit, args.for_system, args.changes, args.apply, args.keep_it, args.undo, args.fetch, args.blocked, args.live, args.tries, args.block, args.unblock))) > 1:
        ap.error("--allowed, --audit, --for, --changes, --apply, --block, --unblock, --keep-it, --undo, --fetch, --blocked, --live and --tries are separate: use one at a time")
    if args.live:
        return _live(args, ap, path)
    if args.tries:
        return _tries(args, ap, path)
    if args.blocked:
        return _blocked(args, ap, path)
    if args.fetch:
        return _fetch_list(args, ap, path)
    if args.apply or args.keep_it or args.undo or args.block or args.unblock:
        return _apply(args, ap, path)
    if args.for_system or args.changes:
        return _rule_file(args, ap, path)
    if args.allowed:
        return _allowed(args, ap, path)
    if args.audit:
        return _audit(args, ap, path)
    if not args.format and sys.stdout.isatty() and path != "-":
        from .bench.firewall_ui import run_firewall
        try:
            walls = read_file(path) if path else None
        except HearthglyphException as e:
            ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
        run_firewall(walls, path, mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
        return 0
    try:
        walls = read_text(sys.stdin.buffer.read().decode("utf-8", "replace")) if path == "-" else read_file(path) if path else read_firewalls()
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.format == "json":
        print(json.dumps([w.to_dict() for w in walls], indent=2))
    elif args.format == "csv":
        sys.stdout.write(firewalls_csv(walls))
    else:
        for n, wall in enumerate(walls):
            print(("\n" if n else "") + f"{wall.name}: {wall.summary}")
            for name, value in wall.settings.items():
                print(f"  {name}: {value}")
            on = [r for r in wall.rules if r.enabled]
            if on:
                print(f"  {ORDERS[wall.order]}")
            for chain in wall.chains:
                shown = [r for r in chain.rules if r.enabled]
                if shown:
                    print(f"\n  {chain.name}" + (f" ({chain.table})" if chain.table else ""))
                for r in shown:
                    print(f"    {r.text}" + (f"  # {r.name}" if r.name else ""))
            if len(on) < len(wall.rules):
                print(f"\n· turned off, and not shown: {len(wall.rules) - len(on):,} (--format json has them)")
            for note in wall.notes:
                print("· " + note)
    return 1 if all(w.problem for w in walls) else 0


def _store_limits(args: argparse.Namespace) -> None:
    """Say how much the store keeps."""
    from .bench.logstore import LogStore, parse_limits
    size, age = parse_limits(args.limit)
    with LogStore(args.store_file or None) as store:
        gone = store.set_limits(size, age)
        if gone:
            print(f"deleted {gone:,} event{'s' * (gone != 1)} that {'was' if gone == 1 else 'were'} over that")
        if not (args.store or args.stored or args.collect):
            print("· " + store.summary, file=sys.stderr)


def _store_logs(args: argparse.Namespace, paths: list[Any], since: Any, until: Any, zone: Any, not_read: Callable[[str], None]) -> int:
    """Add what's in logs to the store, and say what came of it."""
    import datetime
    from .bench.logstore import LogStore, age_words
    from .bench.ownlog import own_logs
    notes: list[str] = []
    problems: list[str] = []
    if not paths:
        since = since or (until or datetime.datetime.now().astimezone()) - datetime.timedelta(hours=1 if sys.platform == "darwin" else 24)
        paths, notes, problems = own_logs(since, until, args.everything)
    with LogStore(args.store_file or None) as store:
        got = store.add_logs(paths, args.filter, since, until, zone, formats=args.formats)
        print(f"added {got.added:,} event{'s' * (got.added != 1)} to {store.path}")
        if got.already:
            print(f"· there already: {got.already:,}", file=sys.stderr)
        if got.too_old:
            print(f"· too old to keep, as the store keeps {age_words(store.limits[1])}: {got.too_old:,}", file=sys.stderr)
        if got.removed:
            print(f"· deleted from the store to make room, the oldest first: {got.removed:,}", file=sys.stderr)
        if got.unread:
            print(f"· lines that fit no kind of log it knows, kept as they were written: {got.unread:,}", file=sys.stderr)
        print("· " + store.summary, file=sys.stderr)
    for note in notes:
        print("· " + note, file=sys.stderr)
    for problem in problems + got.problems:
        not_read(problem)
    return 0 if got.read else 1


def _collect_logs(args: argparse.Namespace, zone: Any, enough: Callable[[], bool] = lambda: False, only_check: bool = False) -> Any:
    """Gather events until it's told to stop, or ``enough()`` says so. With ``only_check``, give what would be gathering, if it can."""
    import ipaddress
    import shutil
    import signal
    import threading
    import time
    from .bench.collect import Collector, parse_port
    from .bench.logs import LogError, one_line
    from .bench.logstore import Alert, LogStore
    from .bench.notify import Notifier, load_notify
    from .errors import HearthglyphException
    live = sys.stderr.isatty()
    if live and sys.platform == "win32":                               # a console window shows the codes as letters until it's told, and an old one always does
        from .term.winconsole import enable_vt_output
        live = enable_vt_output(sys.stderr.fileno())
    told = threading.Lock()

    def say(words: str) -> None:
        with told:
            print(("\r\x1b[K" if live else "") + "· " + one_line(words), file=sys.stderr, flush=True)
    def where(option: str, text: str) -> list[tuple[str, int]]:
        try:
            return [parse_port(text)] if text else []
        except LogError:
            if "/" in text or "." in text:
                raise LogError(f"{option} takes a port, not {text!r}", hint=f"with files too: hearthglyph logs --collect FILE {option}") from None
            raise
    ports, doors = where("--syslog", args.syslog), where("--receive", args.receive)
    allow = [x.strip() for x in args.allow.split(",") if x.strip()]
    for x in allow:
        try:
            ipaddress.ip_network(x, strict=False)
        except ValueError as e:
            raise LogError(f"--allow: {e}") from None
    options: dict[str, Any] = dict(files=args.args, own=not args.not_own, syslog=ports, allow=allow, where=args.filter, everything=args.everything, zone=zone, problem=say, formats=args.formats)
    forwarder = None
    if args.forward:
        forwarder = _forwarder(args, options, say)
        collector = forwarder.collector
    else:
        def alerted(a: Alert) -> None:
            with told:
                print(("\r\x1b[K" if live else "") + f"▲ {a.level}: " + one_line(f"{a.rule}: " + (a.text or ": ".join(x for x in (a.host, a.message) if x)), 300), file=sys.stderr, flush=True)
        collector = Collector(args.store_file or None, receive=doors, rules=None if args.no_detect else args.rules, at_least=args.at_least, alert=alerted, notifier=Notifier(), **options)
    if only_check:
        return collector
    over = threading.Event()
    before = {}
    for name in ("SIGTERM", "SIGHUP"):                                 # closing the terminal, or turning the computer off
        if hasattr(signal, name) and threading.current_thread() is threading.main_thread():
            before[name] = signal.signal(getattr(signal, name), lambda *_: over.set())
    for note in collector.notes:
        say(note)
    began, shown = time.monotonic(), 0.0

    def stop() -> bool:
        nonlocal shown
        now = time.monotonic()
        if shown == 0.0:
            to = f"Sending to {args.forward}" if forwarder else f"Gathering into {collector.path}"
            on = [f"syslog on port {n}" for _, n in ports] + [f"other computers on port {n}" for _, n in doors]
            if not forwarder and collector.rules is not None:
                on.append("with detection rules watching")
                try:
                    how = load_notify()
                    on += [f"telling you of new alerts {' and '.join((['on this computer'] if how.here else []) + ([f'at {how.place}'] if how.to else []))}"] if how.on else []
                except HearthglyphException:
                    pass                                               # the collector says so itself
            print(f"{to}{'' if args.in_background else ', until ctrl+c'}: " + ", ".join([one_line(g.name) for g in collector.gathering if g.name not in ("syslog", "other computers")] + on), file=sys.stderr, flush=True)
        if live and now - shown > 1:
            parts = [f"{one_line(g.name, 30)} {'✖' if g.wrong else format(g.added, ',')}"
                     + (f" from {len(collector.senders):,} device{'s' * (len(collector.senders) != 1)}" if g.name == "syslog" else "")
                     + (f" ({len(collector.receiver.connected):,} connected)" if g.name == "other computers" and collector.receiver else "") for g in collector.gathering]
            last = max((g.last for g in collector.gathering if g.last), default=None)
            if forwarder:
                line = f"{'●' if forwarder.connected else '○'} sent {forwarder.sent:,}" + (f", {forwarder.waiting:,} waiting" if forwarder.waiting else "") + (
                    "" if forwarder.connected else " until the collector can be reached") + ": " + ", ".join(parts)
            else:
                line = f"● added {sum(g.added for g in collector.gathering):,}: " + ", ".join(parts) + (f" · the last at {last:%H:%M:%S}" if last else "") + (
                    f" · {collector.alerts:,} new alert{'s' * (collector.alerts != 1)}" if collector.alerts else "")
            from .term.width import truncate
            with told:
                print("\r\x1b[K" + truncate(line, max(20, shutil.get_terminal_size((100, 24)).columns - 1)), end="", file=sys.stderr, flush=True)
        shown = shown if live and now - shown <= 1 else now
        return over.is_set() or enough()
    try:
        (forwarder or collector).run(stop)
    except KeyboardInterrupt:
        pass
    finally:
        if live:
            print("\r\x1b[K", end="", file=sys.stderr, flush=True)
        for name, how in before.items():
            signal.signal(getattr(signal, name), how)
    added = sum(g.added for g in collector.gathering)
    minutes = (time.monotonic() - began) / 60
    done, n = ("sent", forwarder.sent) if forwarder else ("added", added)
    print(f"{done} {n:,} event{'s' * (n != 1)} in " + (f"{minutes:,.0f} minutes" if minutes >= 2 else f"{minutes * 60:.0f} seconds"))
    for g in collector.gathering:
        say(f"{g.name}: {g.added:,} {'gathered' if forwarder else 'added'}" + (f", {g.already:,} there already" if g.already else "") + (f". {g.wrong}" if g.wrong else ""))
    if forwarder:
        with LogStore(forwarder.path) as store:
            left = store.count_after(store.noted("sent") or 0)
        if left:
            say(f"{left:,} event{'s' * (left != 1)} couldn't be sent yet: {'they wait' if left != 1 else 'it waits'} here for the next time")
        return 0
    if collector.rules is not None:
        say(f"{collector.watching:,} rules watched, and there " + (f"{'is' if collector.alerts == 1 else 'are'} {collector.alerts:,} new alert{'s' * (collector.alerts != 1)}: hearthglyph detect --alerts shows "
                                                                   f"{'it' if collector.alerts == 1 else 'them'}" if collector.alerts else "are no new alerts"))
    with LogStore(args.store_file or None) as store:
        say(store.summary)
    return 0


def _at_start(args: argparse.Namespace, zone: Any) -> int:
    """Have the collector or the forwarder start by itself, say how it's doing, or stop that."""
    import time
    from .bench.atstart import AtStart, at_work, settings_of, shown
    from .bench.logs import LogError, one_line
    it = AtStart()
    me = ["hearthglyph"] if os.path.basename(sys.argv[0]) != "__main__.py" else ["py" if sys.platform == "win32" else "python", "-m", "hearthglyph"]      # as it was run just now
    typed = " ".join(me)
    now = it.standing()
    if args.not_at_start:
        if now is None:
            print("nothing of hearthglyph's starts by itself here", file=sys.stderr)
            return 1
        it.take_away()
        print("it has stopped, and doesn't start by itself any more. What's been gathered stays")
        return 0
    if not (args.collect or args.forward):
        if now is None:
            print("nothing of hearthglyph's starts by itself here. To have that: " + f"{typed} logs --collect --at-start", file=sys.stderr)
            return 1
        print(f"this starts by itself: {shown([*me, *now.arguments]) if now.arguments else 'hearthglyph logs, set up by something else'}")
        if now.made:
            print(f"· set up {now.made:%Y-%m-%d %H:%M} with {it.name}" + (f", in {it.plan([], '').file}" if it.system != "win32" else f", where it's called {it.task}"))
        print(f"· the {'forwarder' if any(x.startswith('--forward') for x in now.arguments) else 'collector'} is at work on {now.store}" if now.running else "· it isn't running now")
        if not now.running:
            try:
                it.check()
            except LogError as e:
                print(f"· {e.message} ({e.hint})")
        said = it.said()
        if said:
            print(f"· the last it said, in {it.log}:")
            for words in said:
                print("    " + one_line(words, 300))
        return 0 if now.running else 1
    it.check()
    collector = _collect_logs(args, zone, only_check=True)
    plan = it.plan(settings_of(vars(args)), collector.path, [*collector.files, *(args.rules or ())])
    say = lambda words: print(words, file=sys.stderr, flush=True)     # noqa: E731
    say(f"This would start by itself {plan.when}, and again if it stops:\n\n  {shown(plan.command)}\n")
    say(f"· {it.name} does that" + (f", told by {plan.file}" if plan.file else f", where it's called {it.task}") + ". These set it up:")
    for command in plan.commands:
        say("    " + shown(command))
    say(f"· it adds to {plan.store}, and what it has to say goes into {it.log}")
    for note in [*collector.notes, *plan.notes]:
        say("· " + one_line(note, 600))
    if now is not None:
        say(f"· it takes the place of what starts by itself now: {shown([*me, *now.arguments]) if now.arguments else 'hearthglyph logs'}")
    elif at_work(plan.store):
        say(f"· a {'forwarder' if args.forward else 'collector'} is at work on that already, in another window. This one waits until that's closed")
    if not args.yes:
        if not sys.stdin.isatty():
            raise LogError("--at-start asks first, and there's nobody to ask here", hint="--yes sets it up without asking")
        print("Set it up, and start it now? y/N ", end="", file=sys.stderr, flush=True)
        if sys.stdin.readline().strip().lower() not in ("y", "yes"):
            say("nothing was set up")
            return 1
    busy = now is None and at_work(plan.store)
    it.set_up(plan)
    until = time.monotonic() + 20
    while not busy and not at_work(plan.store) and time.monotonic() < until:
        time.sleep(0.2)
    print("it's set up, and waits for the other one to be closed" if busy else "it's set up, and at work" if at_work(plan.store) else "it's set up, but it hasn't begun yet")
    say(f"· how it's doing: {typed} logs --at-start\n· to stop it, and not have it start any more: {typed} logs --not-at-start")
    return 0


def _forwarder(args: argparse.Namespace, options: dict[str, Any], say: Callable[[str], None]) -> Any:
    """What sends events to a collector, with a key that works, or that may once the collector can be reached."""
    from .bench.forward import Forwarder, _read_key, ask_key, keep_key, kept_key, parse_collector
    from .bench.logs import LogError
    from .bench.logstore import GIGABYTE, parse_limits
    host, port = parse_collector(args.forward)
    most = GIGABYTE // 2
    if args.limit:
        size, age = parse_limits(args.limit)
        if age is not None or size is None:
            raise LogError("with --forward, --limit is how large the file of waiting events can get: 500MB")
        most = size
    key = args.key or kept_key(host, port)
    if not key:
        nobody = LogError(f"there's no key for {host} yet", hint="--key gives it")
        if not sys.stdin.isatty():
            raise nobody
        print("On the computer with the collector, hearthglyph logs --new-key NAME makes a key for this one. It isn't shown while you paste it.", file=sys.stderr)
        for n in range(3):
            try:
                key = ask_key()
                _read_key(key)
                break
            except EOFError:                                           # Windows' nul says it's a terminal, and has nothing to say
                raise nobody from None
            except LogError as e:
                if n == 2:
                    raise
                print(f"{e.message}. Try again, or give it with --key", file=sys.stderr)
    out = Forwarder(host, key, port, most=most, **options)
    try:
        out.check()
    except OSError as e:
        say(f"can't reach the collector at {host}, port {port}, yet: {e.strerror or e or 'no answer'}")
    keep_key(host, port, key)
    return out


def _log_keys(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """The keys of the computers that send their events here."""
    from .bench.forward import FORWARD_PORT, forget_key, keys, new_key
    from .bench.logstore import store_path
    from .errors import HearthglyphException
    from .term.net import local_addresses
    path = args.store_file or store_path()
    try:
        if args.forget_key:
            forget_key(path, args.forget_key)
            print(f"{args.forget_key} can't send any more. What it has sent stays")
        if args.new_key:
            key = new_key(path, args.new_key)
            here = next(iter(local_addresses()), "ADDRESS")
            print(key)
            print(f"· this is {args.new_key}'s key. It isn't shown again, and whoever has it can add events here, so don't send it where others can read it\n"
                  f"· here:  hearthglyph logs --collect --receive\n· on {args.new_key}:  hearthglyph logs --forward {here}\n"
                  f"· it asks for the key the first time. If this computer has a firewall, it has to let port {FORWARD_PORT} in", file=sys.stderr)
        if args.list_keys:
            found = keys(path)
            for name, k in found.items():
                print(f"{name:<24} made {k['made'][:10]}, " + (f"last sent something {k['last'][:16].replace('T', ' ')}" if k["last"] else "has sent nothing yet"))
            if not found:
                print("no computer has a key yet: --new-key NAME makes one", file=sys.stderr)
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    return 0


def _log_formats(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """The log formats of your own."""
    import json
    from .bench.logformat import _in_words, forget_format, keep_format, kept_formats, read_format, try_format
    from .bench.logs import one_line
    from .errors import HearthglyphException
    if args.tries and not args.log_format:
        ap.error("--tries needs a format: hearthglyph logs --log-format oven.logformat --tries")
    try:
        if args.tries:
            wrong, rows = False, []
            for path in args.log_format:
                f = read_format(path)
                got = try_format(f)
                wrong = wrong or any(x.right is False for x in got)
                if args.format == "json":
                    rows += [{"format": f.name, "line": x.line, "text": x.text, "right": x.right, "event": x.event.to_dict() if x.event else None} for x in got]
                    continue
                if not got:
                    print(f"{f.name} has no lines to try. Add one such as:  try 2026-12-30 10:15:02 hello")
                for x in got:
                    print({True: "✔", False: "✖", None: "·"}[x.right] + f" line {x.line}: {'left out: ' if x.right and x.event is None else ''}{one_line(x.text, 120)}")
                    if x.right is False:
                        print(f"    it should see: {x.wants}")
                    if x.right is not True:
                        said = "it doesn't fit" if x.event is None else ", ".join(f"{k} = {v}" for k, v in x.event.row().items() if v is not None and k != "log")
                        print("    " + one_line(said, 400))
            if args.format == "json":
                print(json.dumps(rows, indent=2, ensure_ascii=False))
            return 1 if wrong else 0
        if args.forget_format:
            forget_format(args.forget_format)
            print(f"{args.forget_format} isn't kept any more")
        if args.keep_format:
            f = read_format(args.keep_format)
            assert f.path is not None
            keep_format(f.path.read_text(encoding="utf-8"))
            print(f"{f.name} is kept: from now on it's used for " + (", ".join(f.files) if f.files else "every log that it fits at least half the lines of"))
        if args.log_formats:
            found, problems = kept_formats()
            for f in found:
                print(f"{f.name:<24} {', '.join(f.files) or 'any log that it fits'}  ({f.path})")
            for problem in problems:
                print("· not read: " + one_line(problem), file=sys.stderr)
            if not found:
                print("none are kept yet: hearthglyph formatedit makes one, and --keep-format FILE keeps it", file=sys.stderr)
    except HearthglyphException as e:
        ap.error(_in_words(e))
    return 0


def _log_searches(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """The searches that are kept by name."""
    from .bench.logsearch import SEARCHES, Search, fields_in, forget_search, parse_step, save_search, saved_searches
    from .bench.logs import one_line, parse_moment
    from .errors import HearthglyphException
    try:
        if args.forget_search:
            forget_search(args.forget_search)
            print(f"forgot the search {args.forget_search}")
        if args.save_search:
            if not (args.filter or args.since or args.until or args.by or args.chart):
                ap.error("--save-search keeps what's given with it: --filter, --since, --until, --by, --chart or --step")
            for when in (args.since, args.until):
                if when:
                    parse_moment(when)
            if args.step:
                parse_step(args.step)
            if args.by:
                fields_in(args.by, None)
            save_search(args.save_search, Search(args.filter, args.since, args.until, args.by, args.chart, args.step))
            print(f"kept as {args.save_search}: hearthglyph logs --search {args.save_search}")
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.searches:
        for name, s in saved_searches().items():
            said = " ".join(x for x in (s.filter and f"--filter {_as_typed(s.filter)}", s.since and f"--since {_as_typed(s.since)}", s.until and f"--until {_as_typed(s.until)}",
                                        s.by and f"--by {_as_typed(s.by)}", "--chart" if s.chart else "", s.step and f"--step {_as_typed(s.step)}") if x)
            print(f"{name:<18} {one_line(s.about) if SEARCHES.get(name) == s else 'yours'}\n{'':<18} {one_line(said)}")
    return 0


def _as_typed(text: str) -> str:
    """Words as they'd be typed after an option."""
    return text if text and all(c.isalnum() or c in "_,.:-" for c in text) else "'" + text.replace("'", "'\\''") + "'"


def _count_logs(args: argparse.Namespace, paths: list[Any], since: Any, until: Any, zone: Any, not_read: Callable[[str], None]) -> int:
    """How many events there are, by field or over time."""
    import json
    import shutil
    from collections import Counter, defaultdict
    from .bench.logs import COLUMNS, one_line, read_logs
    from .bench.logsearch import count_by, fields_in, over_time, parse_step
    from .bench.ownlog import read_own_log
    from .term.widgets import sparkline
    step = parse_step(args.step) if args.step else 0
    per: dict[tuple[Any, ...], list[Any]] = defaultdict(list)
    counts: Counter[tuple[Any, ...]] = Counter()
    chart, got = None, None
    if args.stored:
        from .bench.logstore import LogStore
        with LogStore(args.store_file or None, create=False) as store:
            fields = fields_in(args.by, store.names) if args.by else []
            if args.by and args.chart:
                for key, when in store.parts(fields, args.filter, since, until):
                    per[key].append(when)
            elif args.by:
                counts = store.count_by(fields, args.filter, since, until)
            else:
                chart = store.over_time(args.filter, since, until, step)
            whole, notes = len(store), [store.summary]
    else:
        most = 2_000_000
        got = read_logs(paths, args.filter, since, until, zone, most=most, formats=args.formats) if paths else read_own_log(since, until, args.filter, args.everything, most=most)
        fields = fields_in(args.by, [*COLUMNS, *(x for x in got.names if x not in COLUMNS)]) if args.by else []
        if args.by and args.chart:
            for e in got.events:
                per[next(iter(count_by([e], fields)))].append(e.when)
        elif args.by:
            counts = count_by(got.events, fields)
        else:
            chart = over_time((e.when for e in got.events), step)
        whole, notes = got.read, list(got.notes)
        if got.left_out:
            notes.append(f"the earliest {got.left_out:,} events aren't counted, as they're too many: --since or --filter narrows it")
    if per:
        counts = Counter({k: len(v) for k, v in per.items()})
        chart = over_time((t for v in per.values() for t in v), step)
    ranked = sorted(counts.items(), key=lambda x: (-x[1], [str(v) for v in x[0]]))
    if args.format in (None, "text") and args.top > 0:
        ranked, more = ranked[:args.top], len(ranked) - args.top
    else:
        more = 0

    def shape(key: tuple[Any, ...]) -> list[int]:
        """An event count for each bar of the whole chart."""
        assert chart is not None
        have = dict(over_time(per[key], chart.step).bars)
        return [have.get(t, 0) for t, _ in chart.bars]
    total = sum(counts.values()) if args.by else sum(n for _, n in chart.bars) + chart.without if chart is not None else 0
    if args.format == "json":
        def plain(v: Any) -> Any:
            return v.isoformat() if hasattr(v, "isoformat") else v
        if args.by:
            print(json.dumps([{**{f: plain(v) for f, v in zip(fields, key)}, "count": n, **({"over_time": shape(key)} if chart else {})} for key, n in ranked], indent=2))
        else:
            print(json.dumps([{"time": t.isoformat(), "count": n} for t, n in chart.bars], indent=2))
    elif args.format == "csv":
        from .bench.logsearch import counts_csv
        sys.stdout.write(counts_csv([*fields, "count"], [(*key, n) for key, n in ranked]) if args.by else counts_csv(["time", "count"], [(t.isoformat(), n) for t, n in chart.bars]))
    else:
        W = max(60, shutil.get_terminal_size((100, 24)).columns)

        def bar(n: int, top: int, width: int) -> str:
            eighths = max(1, round(n / top * width * 8)) if n else 0
            return "█" * (eighths // 8) + " ▏▎▍▌▋▊▉"[eighths % 8].strip()
        if args.by and ranked:
            cells = [["it doesn't say" if v is None else one_line(f"{v:%Y-%m-%d %H:%M:%S}" if hasattr(v, "strftime") else str(v), 48) for v in key] for key, _ in ranked]
            wide = [max(len(f), *(len(r[i]) for r in cells)) for i, f in enumerate(fields)]
            left = max(8, len(f"{ranked[0][1]:,}"))
            across = len(chart.bars) if chart else 16
            print((f"{'count':>{left}}  {'over time' if chart else '':<{across}}  " + "  ".join(f"{f:<{w}}" for f, w in zip(fields, wide))).rstrip())
            for (key, n), row in zip(ranked, cells):
                drawn = "".join(" " if not c else x for x, c in zip(sparkline(shape(key), lo=0), shape(key))) if chart else bar(n, ranked[0][1], 16)
                print((f"{n:>{left},}  {drawn:<{across}}  " + "  ".join(f"{c:<{w}}" for c, w in zip(row, wide))).rstrip())
        elif chart is not None and chart.bars:
            top = max(n for _, n in chart.bars)
            left = max(5, len(f"{top:,}"))
            how = "%Y-%m-%d" if chart.step % 86_400 == 0 else "%Y-%m-%d %H:%M" if chart.step % 60 == 0 else "%Y-%m-%d %H:%M:%S"
            for t, n in chart.bars:
                label = t.strftime(how)
                print(f"{label}  {n:>{left},}  {bar(n, top, W - len(label) - left - 5)}".rstrip())
        from .bench.logstore import age_words
        print(f"· {total:,} event{'s' * (total != 1)}" + (f" that fit, of {whole:,}" if total != whole else "") + (f". A bar is {age_words(chart.step)}" if chart is not None and chart.bars else ""), file=sys.stderr)
        if more > 0:
            print(f"· {more:,} more: --top 0 shows them all", file=sys.stderr)
        if chart is not None and chart.without:
            print(f"· without a time, so not on the chart: {chart.without:,}", file=sys.stderr)
    for note in notes:
        print("· " + note, file=sys.stderr)
    for problem in got.problems if got is not None else ():
        not_read(problem)
    return 0 if total else 1


def _logs(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    import json
    from .bench.logs import COLUMNS, LEVELS, Event, LogFile, events_csv, one_line, parse_moment, parse_zone, read_logs
    from .bench.ownlog import follow_logs, own_notes, read_own_log
    from .errors import HearthglyphException
    from .term.logs import QueryError, compile_query
    if args.format not in (None, "text", "json", "csv"):
        ap.error("logs prints --format text, json or csv")
    if args.follow and (args.format == "csv" or args.since or args.until or "-" in args.args):
        ap.error("--follow shows events from now on, as --format text or json: it goes without --since, --until, --format csv and -")
    if args.searches or args.save_search or args.forget_search:
        return _log_searches(args, ap)
    if args.search:
        from .bench.logsearch import find_search
        try:
            found = find_search(args.search)
        except HearthglyphException as e:
            ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
        args.filter = f"({found.filter}) and ({args.filter})" if found.filter.strip() and args.filter.strip() else found.filter or args.filter
        for name in ("since", "until", "by", "chart", "step"):
            setattr(args, name, getattr(args, name) or getattr(found, name))
        args.stored = args.stored or not args.args
    if args.by.strip().lower() == "none":
        args.by = ""
    if args.step and not args.chart:
        ap.error("--step is how long a bar of --chart is")
    if (args.by or args.chart) and (args.store or args.follow):
        ap.error("--by and --chart count what's there: they go without --store and --follow")
    if args.by and args.chart and args.format == "csv":
        ap.error("--by with --chart prints --format text or json")
    if args.new_key or args.list_keys or args.forget_key:
        return _log_keys(args, ap)
    if args.keep_format or args.log_formats or args.forget_format or args.tries:
        return _log_formats(args, ap)
    if args.log_format and not args.args:
        ap.error("--log-format is how to read files: hearthglyph logs --log-format FILE oven.log")
    if (args.syslog or args.allow or args.not_own) and not (args.collect or args.forward):
        ap.error("--syslog, --allow and --not-own go with --collect")
    if (args.no_detect or args.rules or args.at_least) and not args.collect:
        ap.error("--rules, --at-least and --no-detect go with --collect, or with hearthglyph detect")
    if args.no_detect and (args.rules or args.at_least):
        ap.error("--no-detect is for no rules at all: it goes without --rules and --at-least")
    if args.receive and not args.collect:
        ap.error("--receive goes with --collect")
    if args.allow and not (args.syslog or args.receive):
        ap.error("--allow says whose syslog and events are taken: it goes with --syslog or --receive")
    if args.forward and (args.collect or args.store_file):
        ap.error("--forward sends events to a collector on another computer, and keeps none here: it goes without --collect and --store-file")
    if (args.collect or args.forward) and (args.store or args.stored or args.follow or args.by or args.chart or args.since or args.until or args.format):
        ap.error(("--forward sends" if args.forward else "--collect adds events to the store") + " as they happen: it goes with files, --syslog, --filter, --limit, --everything and --zone")
    if args.at_start and args.not_at_start:
        ap.error("--at-start sets it up, and --not-at-start takes it away")
    if (args.not_at_start and (args.collect or args.forward)) or ((args.at_start or args.not_at_start) and not (args.collect or args.forward) and (
            args.args or args.store or args.stored or args.follow or args.limit or args.store_file or args.filter or args.by or args.chart or args.since or args.until or args.format)):
        ap.error("--not-at-start goes by itself" if args.not_at_start else "--at-start goes with --collect or --forward, or by itself to say how it's doing")
    keeping = args.store or args.stored or args.limit or args.collect
    if args.store_file and not keeping:
        ap.error("--store-file says where the store is: it goes with --store, --stored, --collect, --search or --limit")
    if keeping and args.follow:
        ap.error("--follow shows events, and doesn't use the store")
    if args.remove and (not args.stored or args.by or args.chart or args.format or not (args.filter.strip() or args.since or args.until)):
        ap.error("--remove deletes some of the store's events: it goes with --stored and a --filter, --since or --until, and without --by, --chart and --format")
    if args.stored and (args.store or args.args or args.everything):
        ap.error("--stored shows what's in the store: it goes without files, --store and --everything")
    if args.store and args.format:
        ap.error("--store adds events and shows none: --stored --format shows them")
    if args.limit and args.args and not (args.store or args.collect or args.forward):
        ap.error("--limit is for the store: with files, it goes with --store")
    if args.everything and args.args and not (args.collect or args.forward):
        ap.error("--everything is for this computer's own log: a file is always read whole")

    def line(e: Event) -> str:
        where = " ".join(x for x in (e.host, e.program) if x)
        return (one_line(f"{e.when:%Y-%m-%d %H:%M:%S}  " if e.when else f"{'':21}") + f"{e.level:<6}  {e.what:<17}  " + one_line((where + ": " if where else "") + e.message)).rstrip()

    def not_read(problem: str) -> None:
        print("· not read: " + one_line(problem), file=sys.stderr, flush=True)
    try:
        from .bench.logformat import kept_formats, read_format
        args.formats = [read_format(x) for x in args.log_format] or None
        for problem in kept_formats()[1] if args.args and not args.formats else ():
            not_read(problem)
        zone = parse_zone(args.zone) if args.zone else None
        since = parse_moment(args.since) if args.since else None
        until = parse_moment(args.until, end=True) if args.until else None
        if args.at_start or args.not_at_start:
            return _at_start(args, zone)
        if args.limit and not args.forward:
            _store_limits(args)
        if args.in_background and (args.collect or args.forward):
            from .bench.atstart import keep_at_it
            return keep_at_it(lambda enough: int(_collect_logs(args, zone, enough)))
        if args.collect or args.forward:
            return int(_collect_logs(args, zone))
        if args.limit and not (args.store or args.stored):
            return 0
        paths = [LogFile(sys.stdin.buffer, "what was piped in", zone, formats=args.formats) if x == "-" else x for x in args.args]
        if args.store:
            return _store_logs(args, paths, since, until, zone, not_read)
        if args.stored:
            from .bench.logstore import LogStore
        if args.remove:
            return _remove_logs(args, since, until)
        if args.by or args.chart:
            return _count_logs(args, paths, since, until, zone, not_read)
        if args.follow:
            print("What happens from now on, until ctrl+c:", file=sys.stderr, flush=True)
            for note in own_notes(args.everything) if not args.args else ():
                print("· " + note, file=sys.stderr, flush=True)
            if args.filter:
                try:
                    compile_query(args.filter, COLUMNS, {"level": LEVELS})
                except QueryError as e:
                    if "column" not in e.message:
                        raise
                    print(f"· {e.message.replace('column', 'field')} that every log has" + (f" ({e.hint})" if e.hint and e.hint.startswith("did") else ""), file=sys.stderr, flush=True)
            for e in follow_logs(args.args, args.filter, args.everything, zone, problem=not_read, formats=args.formats):
                print(json.dumps(e.to_dict()) if args.format == "json" else line(e), flush=True)
            return 0
        if not args.format and sys.stdout.isatty() and "-" not in args.args:
            if args.stored:
                from .bench.logsearch import Search
                from .bench.logsearch_ui import run_search
                LogStore(args.store_file or None, create=False).close()
                run_search(args.store_file or None, Search(args.filter, args.since, args.until), mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
                return 0
            from .bench.logs_ui import run_logs
            run_logs((lambda: read_logs(paths, since=since, until=until, zone=zone, formats=args.formats)) if paths else lambda: read_own_log(since, until, everything=args.everything),
                     args.filter, (lambda stop: follow_logs(args.args, everything=args.everything, zone=zone, stop=stop, formats=args.formats)) if not until else None, mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
            return 0
        if args.stored:
            with LogStore(args.store_file or None, create=False) as store:
                got = store.read(args.filter, since, until)
        else:
            got = read_logs(paths, args.filter, since, until, zone, formats=args.formats) if paths else read_own_log(since, until, args.filter, args.everything)
    except KeyboardInterrupt:
        return 0
    except QueryError as e:
        ap.error(f"--filter: {e.message}" + (f" ({e.hint})" if e.hint else ""))
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.format == "json":
        print(json.dumps([e.to_dict() for e in got.events], indent=2))
    elif args.format == "csv":
        sys.stdout.write(events_csv(got.events))
    else:
        for e in got.events:
            print(line(e))
        print("· " + got.summary, file=sys.stderr)
    if got.unread:
        print(f"· lines that fit no kind of log it knows, kept as they were written: {got.unread:,}", file=sys.stderr)
    if got.left_out:
        print(f"· too many to keep, so the earliest {got.left_out:,} are left out: --since or --filter narrows it", file=sys.stderr)
    for note in got.notes:
        print("· " + note, file=sys.stderr)
    for problem in got.problems:
        not_read(problem)
    return 0 if got.events else 1


def _detect(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    import json
    import platform
    import shutil
    from .bench.correlate import Burst
    from .bench.coverage import coverage_lines
    from .bench.detect import Detections, detect_logs, detections_csv
    from .bench.detect_ui import UnusedScene, notes_on, run_detect
    from .bench.logformat import read_format
    from .bench.logs import Event, LogFile, Reading, one_line, parse_moment, parse_zone
    from .bench.logstore import LogStore
    from .bench.ownlog import read_own_log
    from .bench.rulesets import fetch_rules, load_rules
    from .bench.sigma import Reason
    from .bench.tryrule import log_sample
    from .errors import HearthglyphException
    from .term.logs import QueryError
    from .term.width import wrap
    if args.format not in (None, "text", "json", "csv"):
        ap.error("detect prints --format text, json or csv")
    if args.coverage and args.format == "csv":
        ap.error("--coverage prints --format text or json")
    if args.rule_set and not args.update:
        ap.error("--rule-set says which rules --update fetches: they go together")
    if args.stored and args.args:
        ap.error("--stored tries the rules on the store: it goes without files")
    if (args.put or args.note) and not (args.case or args.new_case) or args.close and not args.case:
        ap.error("--put and --note go with --case or --new-case, and --close with --case")
    notify = [args.notify, args.notify_here, args.notify_to, args.notify_kind, args.notify_more, args.notify_level, args.notify_quiet, args.notify_most, args.notify_test]
    if any(notify):
        if args.alerts or args.args or args.stored or args.rules or args.update or args.unused or args.coverage or args.known_bad or args.fetch_list or args.add_list or args.look_up or (
                args.normal or args.normal_here or args.risks or args.cases or args.case or args.new_case or args.store_file or args.filter or args.at_least) or args.format and any(notify[1:]):
            ap.error("the --notify options go by themselves, and --format only with --notify")
        if args.format == "csv":
            ap.error("--notify prints --format text or json")
        return _notify(args, ap)
    if args.respond or args.responses:
        if args.respond and args.responses or args.alerts or args.args or args.stored or args.rules or args.update or args.unused or args.coverage or args.filter or args.since or args.until or args.at_least or (
                args.normal or args.normal_here or args.not_normal or args.risks or args.cases or args.case or args.new_case or args.known_bad):
            ap.error("--respond and --responses go by themselves, with --format, and --respond with --store-file and --for too")
        if args.format == "csv":
            ap.error("responses are printed as --format text or json")
        return _respond(args, ap)
    if args.keep_rule or args.kept_rules or args.forget_rule:
        if bool(args.keep_rule) + args.kept_rules + bool(args.forget_rule) > 1 or args.alerts or args.args or args.stored or args.rules or args.update or args.unused or args.coverage or args.filter or args.since or (
                args.until or args.at_least or args.normal or args.normal_here or args.not_normal or args.risks or args.cases or args.case or args.new_case or args.known_bad or args.store_file) or args.format and not args.kept_rules:
            ap.error("--keep-rule, --kept-rules and --forget-rule go by themselves, with --format for --kept-rules")
        if args.format == "csv":
            ap.error("--kept-rules prints --format text or json")
        return _kept_rules(args, ap)
    if args.list_level and not args.add_list or args.new_list_key and not args.fetch_list:
        ap.error("--list-level goes with --add-list, and --new-list-key with --fetch-list")
    lists = [bool(x) for x in (args.known_bad, args.fetch_list, args.update_lists, args.add_list, args.forget_list, args.look_up)]
    if any(lists):
        if sum(lists) > 1 or args.alerts or args.args or args.stored or args.rules or args.update or args.unused or args.coverage or args.since or args.until or args.at_least or args.filter or (
                args.normal or args.normal_here or args.not_normal or args.because or args.risks or args.cases or args.case or args.new_case or args.store_file) or args.format and not (args.known_bad or args.look_up):
            ap.error("--known-bad, --fetch-list, --update-lists, --add-list, --forget-list and --look-up go by themselves, with --format for --known-bad and --look-up")
        if args.format == "csv":
            ap.error("lists are printed as --format text or json")
        return _bad_lists(args, ap)
    if args.risks or args.cases or args.case or args.new_case:
        if args.alerts or args.args or args.stored or args.rules or args.update or args.unused or args.coverage or args.since or args.until or args.at_least or args.filter or (
                args.normal or args.normal_here or args.not_normal) or args.because or bool(args.risks) + bool(args.cases) + bool(args.case) + bool(args.new_case) > 1:
            ap.error("--risks, --cases, --case and --new-case go by themselves, with --store-file and --format")
        if args.format == "csv" and not args.risks:
            ap.error("cases are printed as --format text or json")
        if args.save and not args.case:
            ap.error("--save goes with --case: it saves that case as a report")
        return _risks(args, ap) if args.risks else _cases(args, ap)
    if args.because and not args.normal_here:
        ap.error("--because says why something is normal here: it goes with --normal-here")
    if args.normal or args.normal_here or args.not_normal:
        if args.alerts or args.args or args.stored or args.rules or args.update or args.unused or args.coverage or args.since or args.until or args.at_least or args.filter and not args.normal_here or (
                bool(args.normal) + bool(args.normal_here) + bool(args.not_normal) > 1) or args.format and not args.normal:
            ap.error("--normal, --normal-here and --not-normal go by themselves, with --store-file, and with --filter and --because for --normal-here")
        return _normal_here(args, ap)
    if args.alerts:
        if args.args or args.stored or args.rules or args.update or args.unused or args.coverage or args.filter:
            ap.error("--alerts shows what was found already: it goes with --since, --until, --at-least, --format and --store-file")
        return _show_alerts(args, ap)
    if args.store_file and not args.stored:
        ap.error("--store-file says where the store is: it goes with --stored, --alerts, --normal, --risks or --cases")
    try:
        zone = parse_zone(args.zone) if args.zone else None
        since = parse_moment(args.since) if args.since else None
        until = parse_moment(args.until, end=True) if args.until else None
        formats = [read_format(x) for x in args.log_format] or None
        paths = [LogFile(sys.stdin.buffer, "what was piped in", zone, formats=formats) if x == "-" else x for x in args.args]

        def find() -> Detections:
            rules = load_rules(args.rules)
            if args.stored:
                with LogStore(args.store_file or None, create=False) as store:
                    return detect_logs(Reading(events=store.events(since, until)), rules, args.at_least, args.filter)   # type: ignore[arg-type]
            if paths:
                return detect_logs(paths, rules, args.at_least, args.filter, since, until, zone, formats)
            got = detect_logs(read_own_log(since, until, everything=args.everything), rules, args.at_least, args.filter)
            got.here = platform.node().partition(".")[0]
            return got

        def around(event: Event, host: bool) -> "list[Event]":
            with LogStore(args.store_file or None, create=False) as store:
                return store.around(event, host=host)
        if args.update:
            on = bool(args.args or args.stored or args.coverage or args.unused or args.rules or args.format)       # there's something to go on with
            print("fetching Sigma's published rules from github.com/SigmaHQ/sigma", file=sys.stderr)
            print("· " + (fetched := fetch_rules(args.rule_set or "core")).text + ("" if fetched.new else " (you had the latest)"), file=sys.stderr if on else sys.stdout)
            if not on:
                return 0
        usual = not args.rules or "fetched" in args.rules

        def sample() -> Reading:
            return log_sample(args.args, args.store_file or None, formats=formats) if paths or args.stored else read_own_log(since, until, everything=args.everything, most=20_000)
        if not args.format and not args.unused and not args.coverage and sys.stdout.isatty() and "-" not in args.args:
            run_detect(find, around if args.stored else None, fetch_rules if usual else None, args.store_file or None, sample, mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
            return 0
        got = find()
    except KeyboardInterrupt:
        return 0
    except QueryError as e:
        ap.error(f"--filter: {e.message}" + (f" ({e.hint})" if e.hint else ""))
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.coverage:
        computers, wide = got.coverage.computers, min(110, shutil.get_terminal_size((110, 24)).columns)
        if args.format == "json":
            print(json.dumps(got.coverage.to_dict(), indent=2))
            return 0
        for n, computer in enumerate(computers):
            print("\n" * (n > 0), end="")
            for kind, text in coverage_lines(computer):
                text = one_line(text)
                for part in ["    " + text] if kind == "command" else [text] if text[:1] == " " or kind == "link" else wrap(text, wide) or [""]:        # a command or a link is whole, to be copied
                    print(part)
        for note in ([] if computers else ["there were no events to go by"]) + ([f"not read, or not all: {x}" for x in got.problems]):
            print("· " + one_line(note), file=sys.stderr)
        return 0
    if args.unused:
        for text, _ in UnusedScene(got).lines():
            print(one_line(text))
        return 0
    if args.format == "json":
        def why_in(event: Event, why: "list[Reason]") -> dict[str, Any]:
            return {**event.to_dict(), "why": [{"field": r.field, "value": r.value, "test": r.test, "part": r.part} for r in why]}
        print(json.dumps([{"rule": f.rule.title, "id": f.rule.id, "level": f.rule.level, "author": f.rule.author, "file": f.rule.path, "tags": f.rule.tags, "count": f.count,
                           **({"finds": [{"text": h.text, "first": h.first.isoformat(), "last": (h.event.when or h.first).isoformat(), "same": h.group, "count": h.count, "amount": h.amount,
                                          "events": [why_in(e, h.why_of(e)) for e in h.events]} for h in f.hits if isinstance(h, Burst)]} if isinstance(f.hits[0], Burst) else
                              {"events": [why_in(h.event, h.why) for h in f.hits]})}
                          for f in got.found], indent=2, default=str))
    elif args.format == "csv":
        sys.stdout.write(detections_csv(got))
    else:
        for f in got.found:
            several = isinstance(f.hits[0], Burst)
            print(f"{f.rule.level.upper():<14}{one_line(f.rule.title)}: {f.count:,} {'time' if several else 'event'}{'s' * (f.count != 1)}")
            print(f"{'':14}rule by {one_line(f.rule.author) or 'nobody named'}" + (f", {one_line(f.rule.path)}" if f.rule.path else ""))
            for h in list(f.hits)[-3:]:
                e = h.event
                if isinstance(h, Burst):
                    print(f"  {h.first:%Y-%m-%d %H:%M:%S}  " + one_line(h.text, 300))
                    print(f"{'':25}· the last: " + one_line(e.message, 300))
                    continue
                who = " ".join(x for x in (e.host, e.program) if x)
                print(f"  {e.when:%Y-%m-%d %H:%M:%S}  " if e.when else f"{'':23}", end="")
                print(one_line((who + ": " if who else "") + e.message, 300))
                for r in h.why[:8]:
                    print(f"{'':25}· " + one_line(r.shown(), 300))
            if f.count > 3:
                print(f"{'':25}and {f.count - 3:,} earlier: --format json has them all" if f.count <= len(f.hits) else f"{'':25}and {f.count - 3:,} earlier")
            print()
    print("· " + got.summary, file=sys.stderr)
    for note in notes_on(got):
        print("· " + one_line(note), file=sys.stderr)
    if got.without or got.not_used:
        print("· --unused lists them, and why", file=sys.stderr)
    return 0 if got.found else 1


def _kept_rules(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """Keep a rule of your own, list those that are kept, or take one away."""
    import json
    from pathlib import Path
    from .bench.logs import one_line
    from .bench.rulesets import forget_rules, keep_rules, kept_folder, kept_rules
    from .errors import HearthglyphException
    try:
        if args.keep_rule:
            try:
                text = Path(args.keep_rule).expanduser().read_text(encoding="utf-8-sig")
            except (OSError, UnicodeDecodeError) as e:
                ap.error(f"can't read {args.keep_rule}: {getattr(e, 'strerror', '') or 'it is not text in UTF-8'}")
            print(f"kept in {keep_rules(text)}")
            print("· a collector that watches with the usual rules takes it up within a minute. hearthglyph detect --stored tries it now", file=sys.stderr)
            return 0
        if args.forget_rule:
            print(f"{forget_rules(args.forget_rule).name} isn't kept any more. The alerts it gave stay")
            return 0
    except HearthglyphException as e:
        ap.error(one_line(e.message, 1000) + (f" ({e.hint})" if e.hint else ""))
    rules, problems = kept_rules()
    if args.format == "json":
        print(json.dumps([{"rule": r.title, "id": r.id, "level": r.level, "for": r.for_log, "file": r.path} for r in rules], indent=2))
    else:
        for r in rules:
            print(f"{r.level.upper():<14}{one_line(r.title, 200)}\n{'':14}for {r.for_log} · {one_line(r.path, 600)}")
    for p in problems:
        print("✖ " + one_line(p, 1000), file=sys.stderr)
    if not rules and not problems:
        print(f"· none yet: hearthglyph detectedit writes one. They're kept in {kept_folder()}", file=sys.stderr)
    return 1 if problems else 0


def _notify(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """Show how you're told of new alerts, or set it up."""
    import json
    from dataclasses import asdict
    from .bench.forward import ask_key
    from .bench.notify import NotifyError, NotifySettings, load_notify, save_notify, try_notify
    from .bench.notify_ui import if_unseen, settings_lines
    from .errors import HearthglyphException
    try:
        changes = args.notify_here or args.notify_to or args.notify_kind or args.notify_more or args.notify_level or args.notify_quiet or args.notify_most
        if not changes and not args.notify_test and not args.format and sys.stdout.isatty():
            from .bench.notify_ui import run_notify
            run_notify(mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
            return 0
        s = load_notify()
        if changes:
            if args.notify_here:
                s.here = "" if args.notify_here == "no" else args.notify_here
            if args.notify_to == "?":
                print("The web address isn't shown while you paste it: whoever has it may be able to write to you there.", file=sys.stderr)
                args.notify_to = ask_key("Address: ").strip()
            if args.notify_to:
                s.to = "" if args.notify_to == "no" else args.notify_to
            s.kind, s.at_least = args.notify_kind or s.kind, args.notify_level or s.at_least
            s.more = args.notify_more == "yes" if args.notify_more else s.more
            s.quiet = "" if args.notify_quiet == "no" else args.notify_quiet or s.quiet
            s.most = args.notify_most or s.most
            save_notify(s)
        if args.format == "json":
            print(json.dumps({**asdict(s), "to": s.place, "service": s.service if s.to else ""}, indent=2))
            return 0
        for text in settings_lines(s):
            print(text)
        new = NotifySettings(s.here if args.notify_here or args.notify_test else "", s.to if args.notify_to or args.notify_kind or args.notify_test else "", s.kind)
        if args.notify_test and not s.on:
            raise NotifyError("there's nowhere to send a test to", hint="--notify-here notification, or --notify-to ADDRESS")
        failed = False
        for place, wrong in try_notify(new):
            failed |= bool(wrong)
            print(f"✖ {wrong}" if wrong else f"· a test was sent to {place}" + (": if you didn't see it, " + if_unseen(s.here) if place == "this computer" else ""), file=sys.stderr)
        return 1 if failed else 0
    except (KeyboardInterrupt, EOFError):
        return 1
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))


def _respond(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """Say what to check about an alert and what could be done, or list what's known."""
    import json
    from .bench.logs import one_line
    from .bench.logstore import LogStore
    from .bench.respond import load_responses, read_responses, respond, response_lines, responses_folder
    from .errors import HearthglyphException
    from .term.width import wrap
    import shutil
    try:
        if args.responses:
            if args.responses == "*":
                there, problems = load_responses()
            else:
                there, problems = read_responses(args.responses), []
            if args.format == "json":
                print(json.dumps([x.to_dict() for x in there], indent=2))
            else:
                for x in there:
                    print(f"{one_line(x.title, 200)}\n  for {one_line(', '.join(x.fits), 600)}\n  {len(x.check)} to check, {len(x.do)} to do" + (f" · {x.path}" if x.path else "") + "\n")
                print("· " + (f"files of your own go in {responses_folder()}" if args.responses == "*" else "it can be read"), file=sys.stderr)
            for p in problems:
                print("✖ " + p, file=sys.stderr)
            return 1 if problems else 0
        with LogStore(args.store_file or None, create=False) as store:
            a = store.alert(args.respond)
            got = respond(a, store.alert_events(a.number), system=args.for_system or "")
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.format == "json":
        print(json.dumps(got.to_dict(), indent=2))
        return 0
    width = max(40, min(140, shutil.get_terminal_size().columns)) if sys.stdout.isatty() else 140
    for kind, text in response_lines(got):
        if kind == "command":                                          # whole, so that it can be copied
            print("    " + text)
        else:
            print("\n".join("  " * (kind in ("text", "warn")) + x for x in wrap(text, width - 2)) if text else "")
    for p in got.problems:
        print("✖ " + p, file=sys.stderr)
    return 0


def _bad_lists(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """The lists of known bad things: show them, fetch or add one, take one away, or look something up."""
    import json
    from .bench.forward import ask_key
    from .bench.knownbad import KEY_PAGES, PUBLISHED_LISTS, BadListError, add_bad_list, bad_lists, fetch_bad_list, keep_service_key, look_up, remove_bad_list, service_key, too_soon
    from .bench.logs import one_line
    from .errors import HearthglyphException
    after = "· a collector looks for what's on it within a minute, and through the events it has already. hearthglyph detect --stored does it now"
    try:
        if args.add_list:
            print(one_line(add_bad_list(args.add_list, level=args.list_level).text, 1000))
            print(after, file=sys.stderr)
            return 0
        if args.forget_list:
            remove_bad_list(args.forget_list)
            print(f"{args.forget_list} is gone. The alerts it gave stay")
            return 0
        if args.look_up:
            lists = bad_lists()
            got = look_up(args.look_up, lists)
            if args.format == "json":
                print(json.dumps([{"kind": x.kind, "value": x.value, "says": x.says, "since": x.since, "list": x.list.to_dict() if x.list else None} for x in got], indent=2))
            else:
                for x in got:
                    print(one_line(x.text, 1000))
            if not got:
                print(f"· it's on none of the {len(lists):,} list{'s' * (len(lists) != 1)} here. That doesn't mean it's harmless" if lists else "· there are no lists here yet: --fetch-list drop fetches one", file=sys.stderr)
            return 0 if got else 1
        if args.fetch_list or args.update_lists:
            there = bad_lists([])
            names = list(dict.fromkeys(args.fetch_list)) or [x.name for x in there]
            if not names:
                raise BadListError("there are no lists to update", hint=f"--fetch-list fetches one: {', '.join(PUBLISHED_LISTS)}")
            failed = 0
            for name in names:
                it = PUBLISHED_LISTS.get(name)
                if why := too_soon(name):
                    print("· " + why, file=sys.stderr)
                    continue
                key = ""
                if it is not None and it.key and (args.new_list_key or not service_key(it.key)):
                    if not sys.stdin.isatty():
                        raise BadListError(f"{it.title} needs a key from {it.key}, and there's nobody to ask here", hint=f"{KEY_PAGES[it.key]} gives one")
                    print(f"{it.title} needs a key from {it.key}. {KEY_PAGES[it.key]} gives you one for nothing. It isn't shown while you paste it.", file=sys.stderr)
                    try:
                        key = ask_key().strip()
                    except EOFError:
                        return 1
                try:
                    if it is not None:
                        print(f"fetching {it.title} from {it.urls[0].split('/')[2]}", file=sys.stderr)
                    new = fetch_bad_list(name, key=key)
                    if key and it is not None:
                        keep_service_key(it.key, key)
                    print(one_line(new.text, 1000) + (f"\n{'':4}by {it.by}" if it else ""))
                    for note in new.notes:
                        print("· " + note, file=sys.stderr)
                except BadListError as e:                              # the others can still be fetched
                    if len(names) == 1:
                        raise
                    failed += 1
                    print(f"✖ {one_line(e.message, 1000)}" + (f" ({e.hint})" if e.hint else ""), file=sys.stderr)
            if failed < len(names):
                print(after, file=sys.stderr)
            return 1 if failed else 0
        if not args.format and sys.stdout.isatty():
            from .bench.knownbad_ui import run_bad_lists
            run_bad_lists(mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
            return 0
        problems: list[str] = []
        there = bad_lists(problems)
    except KeyboardInterrupt:
        return 1
    except HearthglyphException as e:
        ap.error(one_line(e.message, 1000) + (f" ({e.hint})" if e.hint else ""))
    if args.format == "json":
        print(json.dumps([x.to_dict() for x in there], indent=2))
    else:
        for x in there:
            print(f"{x.name:<12} {x.level:<13} {one_line(x.text, 300)}")
            print(f"{'':26} " + one_line(f"{x.about}, by {x.by}" if x.published else f"{x.about + ', ' if x.about else ''}from {x.source}", 300))
        for name, it in PUBLISHED_LISTS.items():
            if not any(x.name == name for x in there):
                print(f"{name:<12} {'not fetched':<13} {it.title}: {it.about}" + (f". It needs a key from {it.key}" if it.key else ""))
    for words in problems:
        print("✖ " + words, file=sys.stderr)
    print(f"· {len(there):,} list{'s' * (len(there) != 1)} here. --fetch-list NAME fetches one, and --add-list FILE adds one of yours", file=sys.stderr)
    return 0


def _risks(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """Say which computer, account or address stands out."""
    import csv
    import json
    from .bench.firewall import _spreadsheet_safe
    from .bench.logs import one_line
    from .bench.logstore import LogStore
    from .bench.risk import risk_scores
    from .errors import HearthglyphException
    try:
        with LogStore(args.store_file or None, create=False) as store:
            got = risk_scores(store.alerts())
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if not args.format and sys.stdout.isatty():
        from .bench.alerts_ui import run_risks
        run_risks(args.store_file or None, mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
        return 0
    if args.format == "json":
        print(json.dumps([r.to_dict() for r in got], indent=2))
    elif args.format == "csv":
        w = csv.writer(sys.stdout, lineterminator="\n")
        w.writerow(["score", "level", "kind", "name", "rules", "alerts", "last"])
        for r in got:
            w.writerow([round(r.score, 1), r.level, r.kind, _spreadsheet_safe(r.name), len(r.parts), len(r.alerts), r.last.isoformat()])
    else:
        for r in got:
            print(f"{r.score:>5.0f}  {r.level:<13}  {r.kind} {one_line(r.name)}")
            for p in r.parts:
                print(f"{'':7}{p.points:>5.0f}  {one_line(p.rule)}" + (f", {p.times:,} times" if p.times > 1 else "") + f", last {p.last.astimezone():%Y-%m-%d %H:%M}")
    print(f"· {len(got):,} stand{'s' * (len(got) == 1)} out. Half of an alert's points are gone after a day" if got else "· nothing stands out: there are no alerts from the last days", file=sys.stderr)
    return 0 if got else 1


def _cases(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """List the cases, begin one, or do something with one."""
    import json
    from .bench.cases import Cases, _facts, save_case
    from .bench.logs import one_line
    from .bench.logstore import LogStore
    from .errors import HearthglyphException
    try:
        with LogStore(args.store_file or None, create=False) as store:
            cases = Cases(store)
            if args.cases:
                if not args.format and sys.stdout.isatty():
                    from .bench.cases_ui import run_cases
                    store.close()
                    run_cases(args.store_file or None, mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
                    return 0
                got = cases.all()
                if args.format == "json":
                    print(json.dumps([c.to_dict() for c in got], indent=2))
                for c in got if args.format != "json" else ():
                    print(f"{c.number:<5} {'closed' if c.closed else 'open':<7} {one_line(c.title)}  (" + ", ".join(f"{n:,} {kind}{'s' * (n != 1)}" for kind, n in sorted(c.counts.items())) + ("" if c.counts else "empty") + ")")
                    if c.outcome:
                        print(f"{'':14}{one_line(c.outcome)}")
                print(f"· {len(got):,} case{'s' * (len(got) != 1)}" + ("" if got else ": hearthglyph detect --new-case TITLE --put ALERT begins one"), file=sys.stderr)
                return 0 if got else 1
            alerts = [store.alert(n) for n in args.put]
            if args.new_case:
                number = cases.new(args.new_case, alerts).number
                print(f"case {number} begun")
            else:
                number = args.case
                case = cases.get(number)
                if alerts:
                    n = cases.add(number, alerts)
                    print(f"{n:,} alert{'s' * (n != 1)} put in case {number}" + (", and the rest was there already" if n < len(alerts) else ""))
            if args.note:
                cases.note(number, args.note)
                print(f"written in case {number}")
            if args.close:
                cases.close(number, args.close)
                print(f"case {number} closed")
            if args.save:
                print(f"saved as {save_case(cases.get(number), args.save)}")
            if args.new_case or alerts or args.note or args.close or args.save:
                return 0
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.format == "json":
        print(json.dumps(case.to_dict(), indent=2, default=str))
        return 0
    print(f"Case {case.number}: {one_line(case.title)}\n")
    for k, v in _facts(case):
        print(f"{k}: {one_line(v, 2000)}")
    print()
    for t in case.things:
        text = t.text.split("\n") if t.kind == "note" else [f"{t.alert.level}: {t.alert.rule}", *([t.alert.text] if t.alert.text else [])] if t.alert is not None else [f"{t.events[0].host}: {t.events[0].message}"]
        for n, x in enumerate(text):
            print((f"{t.when.astimezone():%Y-%m-%d %H:%M:%S}  {t.kind:<5}  " if n == 0 else " " * 28) + one_line(x, 1000))
    return 0


def _normal_here(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """List what's normal here, add to it, or take something back."""
    import json
    from .bench.alerts import normal_choices
    from .bench.logs import one_line
    from .bench.logstore import LogStore
    from .errors import HearthglyphException
    try:
        with LogStore(args.store_file or None, create=False) as store:
            if args.normal_here:
                alert = store.alert(args.normal_here)
                new, n = store.add_normal(alert, args.filter or normal_choices(alert, store.alert_events(alert.number))[0][1], args.because)
                print(f"normal here from now on: {one_line(new.text, 1000)}")
                print(f"· {n:,} alert{'s' * (n != 1)} put away with it\n· to take it back: hearthglyph detect --not-normal {new.number}", file=sys.stderr)
                return 0
            if args.not_normal:
                n = store.remove_normal(args.not_normal)
                print("taken back" + (f", and {n:,} alert{'s are' if n != 1 else ' is'} there again" if n else ""))
                return 0
            got = store.normals()
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.format == "csv":
        ap.error("--normal prints --format text or json")
    if args.format == "json":
        print(json.dumps([x.to_dict() for x in got], indent=2))
    else:
        for x in got:
            print(f"{x.number:<5} {one_line(x.text, 1000)}")
            print(f"{'':5} " + (f"{one_line(x.because)} · " if x.because else "") + f"since {x.made.astimezone():%Y-%m-%d} · " + (
                f"kept back {x.times:,} time{'s' * (x.times != 1)}, the last {x.last.astimezone():%Y-%m-%d %H:%M}" if x.last else "has kept nothing back yet"))
        print(f"· {len(got):,} thing{'s are' if len(got) != 1 else ' is'} normal here" + ("" if got else ": hearthglyph detect --normal-here ALERT says so of an alert"), file=sys.stderr)
    return 0 if got else 1


def _show_alerts(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """Show the alerts that are kept in the store, or print them."""
    import csv
    import json
    from .bench.firewall import _spreadsheet_safe
    from .bench.logs import one_line, parse_moment
    from .bench.logstore import LogStore
    from .errors import HearthglyphException
    try:
        since, until = parse_moment(args.since) if args.since else None, parse_moment(args.until, end=True) if args.until else None
        if not args.format and sys.stdout.isatty():
            from .bench.alerts_ui import run_alerts
            LogStore(args.store_file or None, create=False).close()
            run_alerts(args.store_file or None, lambda store: store.alerts(since, until, args.at_least, normal=True), mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
            return 0
        with LogStore(args.store_file or None, create=False) as store:
            got = store.alerts(since, until, args.at_least)[::-1]
            away = len(store.alerts(since, until, args.at_least, normal=True)) - len(got)
            if args.format == "json":
                print(json.dumps([{**a.to_dict(), "events": [e.to_dict() for e in store.alert_events(a.number)]} for a in got], indent=2))
            watched = store.noted("rules have seen") is not None
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.format == "csv":
        w = csv.writer(sys.stdout, lineterminator="\n")
        w.writerow(["first", "last", "level", "rule", "rule_id", "rule_author", "host", "user", "address", "events", "message", "alert"])
        for a in got:
            w.writerow([a.first.isoformat(), a.last.isoformat(), *map(_spreadsheet_safe, (a.level, a.rule, a.about.get("id", ""), a.about.get("author", ""), a.host, a.user, a.address)), a.count,
                        _spreadsheet_safe(a.text or a.message), a.number])
    elif args.format != "json":
        for a in got:
            print(f"{a.level.upper():<14}{one_line(a.rule)}: {a.count:,} event{'s' * (a.count != 1)}" + (", looked at" if a.done else ""))
            print(f"{'':14}{a.first:%Y-%m-%d %H:%M:%S}" + (f" to {a.last:%Y-%m-%d %H:%M:%S}" if a.last != a.first else "") + "".join(f" · {one_line(x)}" for x in (a.host, a.user, a.address) if x))
            for x in (a.text, a.message):
                if x:
                    print(f"{'':14}" + one_line(x, 300))
            print(f"{'':14}rule by {one_line(a.about.get('author', '')) or 'nobody named'} · alert {a.number}\n")
    if away:
        print(f"· {away:,} more put away as normal here: hearthglyph detect --normal says why", file=sys.stderr)
    print(f"· {len(got):,} alert{'s' * (len(got) != 1)}" + ("" if watched else ": no rules have watched this store yet. hearthglyph logs --collect gathers events, with rules watching"), file=sys.stderr)
    return 0 if got else 1


def _remove_logs(args: argparse.Namespace, since: Any, until: Any) -> int:
    from .bench.logs import LogError
    from .bench.logstore import LogStore
    with LogStore(args.store_file or None, create=False) as store:
        n = store.count(args.filter, since, until)
        if not n:
            print("no events fit, so nothing was deleted", file=sys.stderr)
            return 1
        if not args.yes:
            if not sys.stdin.isatty():
                raise LogError("--remove asks first, and there's nobody to ask here", hint="--yes deletes them without asking")
            print(f"{n:,} of the store's {len(store):,} events fit. Delete them for good? y/N ", end="", file=sys.stderr, flush=True)
            if sys.stdin.readline().strip().lower() not in ("y", "yes"):
                print("nothing was deleted", file=sys.stderr)
                return 1
        gone = store.remove(args.filter, since, until)
        print(f"deleted {gone:,} event{'' if gone == 1 else 's'}")
        print("· " + store.summary, file=sys.stderr)
    return 0


def _rule_file(args: argparse.Namespace, ap: argparse.ArgumentParser, path: str) -> int:
    import json
    from .bench.allowed import this_computer
    from .bench.firewall import file_text, is_rule_file, read_firewalls
    from .bench.rulefile import SYSTEMS, compare, in_few_lines, parse_rules, this_system, translate
    from .bench.scan import local_networks
    from .errors import HearthglyphException
    flag = "--changes" if args.changes else "--for"
    if args.format == "csv":
        ap.error(f"{flag} prints --format text or json")
    if not path:
        ap.error(f"{flag} needs a rule file: hearthglyph firewall home.rules {flag}" + ("" if args.changes else " linux"))
    try:
        text = sys.stdin.buffer.read().decode("utf-8", "replace") if path == "-" else file_text(path)
        if not is_rule_file(text):
            ap.error(f"{path} isn't a rule file: it has no line such as default in block")
        rules = parse_rules(text, os.path.dirname(path) if path != "-" else ".")
        if args.changes:
            found, same = compare(rules, read_firewalls(), this_computer())
            if args.format == "json":
                print(json.dumps({"same": same, "different": [d.to_dict() for d in found]}, indent=2))
                return 1 if found else 0
            print(f"The file and the rules here now: {len(found):,} different, {same:,} the same. Nothing is changed.")
            for kind, title in (("opens", "The file lets in or out, and it's stopped now"), ("closes", "The file stops, and it's let through now"),
                                ("unsure", "It depends")):
                some = [d for d in found if d.kind == kind]
                if some:
                    print(f"\n{title} ({len(some):,})")
                lines = in_few_lines(some)
                for line in lines[:20]:
                    print("  " + line)
                if len(lines) > 20:
                    print(f"  and {len(lines) - 20:,} more lines (--format json has them all)")
            return 1 if found else 0
        mine = args.for_system == this_system()
        got = translate(rules, args.for_system, [n.network for n in local_networks()] if mine else None)
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.format == "json":
        print(json.dumps(got.to_dict(), indent=2))
    else:
        print(f"# {SYSTEMS[got.system]}, written out from {'the rules given' if path == '-' else path}. Nothing has been changed.")
        for r, why in got.left_out:
            print(f"# LEFT OUT: {r.raw}\n#   {why}.")
        for note in got.notes:
            print("# " + note)
        for title, part in got.parts:
            print(f"\n# {title}\n{part}", end="")
    return 1 if got.left_out else 0


def _blocked(args: argparse.Namespace, ap: argparse.ArgumentParser, path: str) -> int:
    import json
    from .bench.firewall import read_firewalls
    from .bench.fwlog import follow_log, parse_log, read_log, read_this_log, seldom, suggest, together, which_rule
    from .errors import HearthglyphException
    if args.format == "csv":
        ap.error("--blocked prints --format text or json")
    if args.follow and path:
        ap.error("--follow shows this computer's own log, as it happens: it goes without a file")
    try:
        if args.follow:
            print("What the firewall stops from now on, until ctrl+c:", file=sys.stderr, flush=True)
            stopped_now = (x for x in follow_log() if x.verdict != "allow")
            if args.format == "json":
                for x in stopped_now:
                    print(json.dumps(x.to_dict()), flush=True)
                return 0
            told = False
            for x, count in seldom(stopped_now):
                print(f"{x.when}  {x.text}" + (f"  ({x.rule})" if x.rule else "") + (f"  {count:,} times so far" if count > 1 else ""), flush=True)
                if x.part_way and not told:
                    told = True
                    print("    Part way through: most often a connection that was open before the rules went in. The program opens a new one by itself.", file=sys.stderr, flush=True)
            return 0
        if not path and not args.format and sys.stdout.isatty():
            from .bench.firewall_ui import run_log
            run_log(walls=read_firewalls(), mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
            return 0
        entries = parse_log(sys.stdin.buffer.read()) if path == "-" else read_log(path) if path else read_this_log()
        if not args.format and sys.stdout.isatty() and path != "-":
            from .bench.firewall_ui import run_log
            run_log(entries, os.path.basename(path), mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
            return 0
        walls = [] if path else read_firewalls()                       # to work out which rule it was, where the log doesn't say
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    except KeyboardInterrupt:
        return 0
    stopped = [x for x in entries if x.verdict != "allow"]
    rows = together(stopped)
    if args.format == "json":
        print(json.dumps([{**t.to_dict(), **({"rule": rule} if (rule := which_rule(t.last, walls)) else {})} for t in rows], indent=2))
        return 0
    passed = len(entries) - len(stopped)
    print(f"What the firewall stopped: {len(stopped):,} time{'s' * (len(stopped) != 1)}, {len(rows):,} different"
          + (f", from {stopped[0].when} to {stopped[-1].when}" if stopped else "") + (f". It let through {passed:,} that it logged." if passed else "."))
    for t in rows[:40]:
        rule = which_rule(t.last, walls)
        print(f"{t.count:>7,}×  {t.last.text}  (last {t.last.when})" + (f"\n          the rule: {rule}" if rule else ""))
    if len(rows) > 40:
        print(f"and {len(rows) - 40:,} more (--format json has them)")
    line = next((x for t in rows if (x := suggest(t.last))), "")
    if line:
        print(f"\nTo let one of them through, a rule file would say, for example:\n  {line}")
    return 0


def _tries(args: argparse.Namespace, ap: argparse.ArgumentParser, path: str) -> int:
    import json
    from .bench.firewall import file_text, is_rule_file
    from .bench.ruletry import in_few, try_rules
    from .errors import HearthglyphException
    if args.format == "csv":
        ap.error("--tries prints --format text or json")
    if not path or path == "-":
        ap.error("--tries needs a rule file: hearthglyph firewall home.rules --tries")
    try:
        text = file_text(path)
        if not is_rule_file(text):
            ap.error(f"{path} isn't a rule file: it has no line such as default in block")
        got = try_rules(text, os.path.dirname(path))
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.format == "json":
        print(json.dumps([x.to_dict() for x in got], indent=2, ensure_ascii=False))
    elif not got:
        print("It names no connections to try. Add a line such as:  # try in tcp 22 from 192.168.1.50: allow")
    else:
        for mark, said in in_few(got):
            print({True: "✔", False: "✖", None: "·"}[mark] + " " + said)
    return 1 if any(x.right is False for x in got) else 0


def _live(args: argparse.Namespace, ap: argparse.ArgumentParser, path: str) -> int:
    import json
    import signal
    from .bench.firewall import file_text, is_rule_file
    from .bench.livefilter import NO_RULES, LiveFilter
    from .bench.rulefile import parse_rules
    from .errors import HearthglyphException
    if args.format == "csv":
        ap.error("--live prints --format text or json")
    asks = not args.format and sys.stdout.isatty()
    if path == "-" or not path and not asks:
        ap.error("--live without its screen keeps to a rule file, so it needs one: hearthglyph firewall home.rules --live --format text")
    try:
        text = file_text(path) if path else NO_RULES
        if not is_rule_file(text):
            ap.error(f"{path} isn't a rule file: it has no line such as default in block")
        live = LiveFilter(parse_rules(text, os.path.dirname(path)), asks, args.answer_in)
        if asks:
            from .bench.livefilter_ui import run_live
            live.start()
            try:
                run_live(live, path, mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
            finally:
                live.stop()
            if live.added and not path:
                print("The rules you made. In a file, they'd be there next time: hearthglyph firewall home.rules --live\n\n" + NO_RULES + "\n[linux]\n" + "\n".join(live.added))
        else:
            def told(*_: Any) -> None:
                raise KeyboardInterrupt
            before = signal.signal(signal.SIGTERM, told)               # so that a service that's stopped tidies up
            try:
                with live:
                    print(f"Keeping to {path} until ctrl+c. What it stops:", file=sys.stderr, flush=True)
                    for d in live:
                        if d.verdict != "allow":
                            print(json.dumps(d.to_dict()) if args.format == "json" else f"{d.to_dict()['when']}  {d.verdict}  {d.text}  ({d.why})", flush=True)
            except KeyboardInterrupt:
                pass
            finally:
                signal.signal(signal.SIGTERM, before)
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if live.error:
        print(live.error, file=sys.stderr)
        return 1
    return 0


def _fetch_list(args: argparse.Namespace, ap: argparse.ArgumentParser, path: str) -> int:
    import time
    from pathlib import Path
    from .bench.blocklist import KNOWN, fetch_list, own_networks, read_list
    from .errors import HearthglyphException
    if path or args.format not in (None, "text"):
        ap.error("--fetch goes without a file, and prints text: --out says where to save the list")
    if not args.out and args.fetch not in KNOWN and args.fetch.startswith("https://"):
        ap.error("say where to save it: --out FILE")
    out = Path(args.out or f"{args.fetch}.txt")
    try:
        if out.exists():
            with out.open(encoding="utf-8", errors="replace") as f:
                if not any(line.startswith("# fetched ") for line in f.readlines(400)):
                    ap.error(f"{out} is there already, and it isn't a list that was fetched. Choose another name with --out")
            if time.time() - out.stat().st_mtime < 3600:
                print(f"{out} was fetched less than an hour ago, so it's left as it is: those who publish lists ask for that.")
                return 0
        text = fetch_list(args.fetch)
        got = read_list(text, own_networks(), out.name)
        part = out.with_name(out.name + ".part")
        part.write_text(text, encoding="utf-8", newline="\n")
        os.replace(part, out)
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    except OSError as e:
        ap.error(f"{out} can't be written: {e.strerror or e}")
    known = KNOWN.get(args.fetch)
    print(f"{got.text}." + (f"\nIt has {known.about}, by {known.by}." if known else ""))
    print(f'\nTo use it, put these lines in a rule file in the same folder:\n  bad = list "{out.name}"\n  block in from bad\n  block out to bad')
    return 0


def _apply(args: argparse.Namespace, ap: argparse.ArgumentParser, path: str) -> int:
    import json
    import threading
    import time
    from .bench.allowed import this_computer
    from .bench.apply import Applier, _signed_in, block_address, blocked_file, is_administrator, plan_rules, unblock_address
    from .bench.blocklist import _shorter, own_networks
    from .bench.firewall import FirewallError, file_text, is_rule_file, read_firewalls
    from .bench.rulefile import parse_rules
    from .errors import HearthglyphException
    block = args.block or args.unblock
    flag = "--apply" if args.apply else f"--block {args.block}" if args.block else f"--unblock {args.unblock}" if args.unblock else "--keep-it" if args.keep_it else "--undo"
    if args.format not in (None, "text") and not ((args.apply or block) and args.format == "json"):
        ap.error(f"{flag} prints text")
    if bool(path) != args.apply and not block or path == "-":
        ap.error("--apply needs a rule file: hearthglyph firewall home.rules --apply" if args.apply else f"{flag} goes without a file")
    how = "open the terminal with “Run as administrator”" if sys.platform == "win32" else 'use sudo "$(which hearthglyph)" firewall ' + (f"{path} " if path else "") + flag
    try:
        if not args.apply and not block:
            if not is_administrator():
                ap.error(f"{flag} needs an administrator: {how}")
            applier = Applier()
            if args.undo:
                print(applier.undo())
                return 0
            kept = applier.keep()
            print("Kept. hearthglyph firewall --undo takes them away again." if kept else "There's nothing being tried. If there was, it has gone back already.")
            return 0 if kept else 1
        beware = ""
        if block:
            there = Applier().kept_from() if is_administrator() else None
            if there is not None and os.path.abspath(path or blocked_file()) != there:
                raise FirewallError("there are rules in use already, and --block would take their place" + (f": they're from {there}" if there else ""),
                                    hint=f"name their file, and it's added there: hearthglyph firewall {there or 'home.rules'} {flag}")
            named, path = path, os.path.abspath(path or blocked_file())
            text = file_text(path) if named or os.path.exists(path) else ""
            if text and not is_rule_file(text):
                ap.error(f"{path} isn't a rule file: it has no line such as default in block")
            if args.block:
                text, beware = block_address(text, args.block, f"blocked {time.strftime('%Y-%m-%d')}", own_networks())
            else:
                text = unblock_address(text, args.unblock)
        else:
            text = file_text(path)
        if not is_rule_file(text):
            ap.error(f"{path} isn't a rule file: it has no line such as default in block")
        plan = plan_rules(parse_rules(text, os.path.dirname(path)), "", read_firewalls(), this_computer(), _signed_in())
        plan.file, plan.write = os.path.abspath(path), text if block else ""
        if beware:
            plan.warnings.insert(0, beware)
        if args.block:
            plan.notes.append(f"Once it's kept, it's in {path} too. After a restart, apply that again." if plan.system != "windows" else f"Once it's kept, it's in {path} too.")
        if args.format == "json":                                      # only the plan: nothing is changed
            print(json.dumps(plan.to_dict(), indent=2))
            return 0
        print(f"This goes to {plan.tool}, and changes only hearthglyph's own rules"
              + (" and what happens to what no rule names" if plan.system == "windows" and set(plan.defaults.values()) != {"leave"} else "") + ":\n")
        print("\n".join("  " + line for line in _shorter(plan.text).splitlines()))
        if plan.left_out:
            print("\nLeft out:")
            for r, why in plan.left_out:
                print(f"  {r.raw}\n    {why}.")
        if plan.warnings:
            print("\nLook out:")
            for x in plan.warnings:
                print("  ! " + x)
        print("\n" + "\n".join("· " + x for x in plan.notes))
        if not is_administrator():
            print(f"\nNothing has been changed. To apply it, {how}")
            return 3
        applier = Applier()
        asks = sys.stdin.isatty()
        if not args.yes:
            if not asks:
                ap.error("there's no one to ask: add --yes, and then --keep-it within the time")
            if input(f"\nApply it? It goes back by itself after {args.undo_after:g} seconds, unless you say to keep it. Type yes: ").strip().lower() not in ("yes", "y"):
                print("Nothing has been changed.")
                return 3
        name = applier.apply(plan, args.undo_after)
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    except (EOFError, KeyboardInterrupt):
        print("\nNothing has been changed.")
        return 3
    end = time.monotonic() + args.undo_after
    print(f"\nIn place, for {args.undo_after:g} seconds. See whether what you need still works, with a new connection: one that was open already proves nothing.")
    if not asks:
        print("hearthglyph firewall --keep-it keeps it. Otherwise it goes back by itself.")
        return 0
    print("Type keep to keep it, or undo to put it back now. From another window, use --keep-it or --undo.", flush=True)
    said: list[str] = []

    def listen() -> None:
        while True:
            try:
                got = os.read(0, 1000)                                 # not input(), which would hold up leaving
            except OSError:
                return
            if not got:
                return
            said.append(got.decode("utf-8", "replace").strip().lower())
    threading.Thread(target=listen, daemon=True).start()
    told = False
    try:
        while time.monotonic() < end + 90:
            word = said.pop(0) if said else ""
            if word == "keep":
                try:
                    kept = applier.keep()
                except HearthglyphException as e:
                    ap.error(e.message)
                print("Kept. hearthglyph firewall --undo takes them away again." if kept else "It was too late: it has gone back already.")
                return 0 if kept else 1
            if word == "undo":
                break
            if word:
                print("Type keep or undo.", flush=True)
            there = applier.trial()
            if there is None or there["name"] != name:
                done = applier.notes.read("kept")
                if done and done["text"] == plan.text and time.monotonic() < end:
                    print("Kept, from another window.")
                    return 0
                print("Put back as it was before.")
                return 1
            if not told and end - time.monotonic() < 10:
                told = True
                print("10 seconds left.", flush=True)
            time.sleep(0.2)
    except KeyboardInterrupt:
        print()
    try:
        print(applier.undo() if applier.trial() else "Put back as it was before.")
    except HearthglyphException as e:
        ap.error(f"it couldn't be put back: {e.message}. It will be tried again by itself. If not, use --undo")
    return 1


def _audit(args: argparse.Namespace, ap: argparse.ArgumentParser, path: str) -> int:
    import json
    from .bench.audit import audit, audit_csv, audit_this_computer
    from .bench.firewall import read_file, read_text
    from .errors import HearthglyphException
    try:
        report = (audit(read_text(sys.stdin.buffer.read().decode("utf-8", "replace"))) if path == "-" else audit(read_file(path)) if path
                  else audit_this_computer())
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.format == "json":
        print(json.dumps(report.to_dict(), indent=2))
    elif args.format == "csv":
        sys.stdout.write(audit_csv(report))
    else:
        print("The firewall audit: " + report.summary)
        for f in report.findings:
            print(f"\n{f.severity}: {f.title}" + (f" ({f.wall})" if f.wall else ""))
            print("\n".join("  " + x for x in (f.text, f.why, f.fix and "To fix it: " + f.fix) if x))
            for r in f.rules[:5]:
                print(f"    {r.text}" + (f"  # {r.name}" if r.name else ""))
            if len(f.rules) > 5:
                print(f"    and {len(f.rules) - 5:,} more (--format json has them)")
        if report.let_in:
            print("\nListening here, and who can reach it")
            for x in report.let_in:
                print("  " + x.text)
        for n, note in enumerate(report.notes):
            print(("" if n else "\n") + "· " + note)
    return 1 if report.worst in ("high", "medium") else 0


def _allowed(args: argparse.Namespace, ap: argparse.ArgumentParser, path: str) -> int:
    import json
    from .bench.allowed import YES_NO, Here, decide_all, parse_connection, this_computer
    from .bench.firewall import read_file, read_firewalls, read_text
    from .bench.scan import local_networks
    from .errors import HearthglyphException
    if args.format == "csv":
        ap.error("--allowed prints --format text or json")
    try:
        asked = parse_connection(args.allowed)
        walls = read_text(sys.stdin.buffer.read().decode("utf-8", "replace")) if path == "-" else read_file(path) if path else read_firewalls()
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    verdict, answers, notes = decide_all(walls, asked, this_computer() if not path else Here(tuple(n.network for n in local_networks())) if walls[0].kind == "rules" else Here())
    if args.format == "json":
        print(json.dumps({"asked": asked.text, "verdict": verdict, "text": YES_NO[verdict], "answers": [a.to_dict() for a in answers], "notes": notes}, indent=2))
    else:
        print("\n".join([asked.text, YES_NO[verdict], *("· " + n for n in notes)]))
        for a in answers:
            print(f"\n{a.wall}: {a.text}")
            for _verdict, text in a.outline():
                print(f"  - {text}")
            for note in a.notes:
                print("  · " + note)
    return {"allow": 0, "block": 1, "refuse": 1}.get(verdict, 3)


def _scan(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    import json
    import time
    from pathlib import Path
    from .bench import scanfile
    from .bench.portscan import PortScanner, parse_spec
    from .bench import services, weaknesses
    from .bench.checks import Checker, choose, load_checks
    from .bench.scan import Scanner, local_networks, outside, parse_targets
    from .errors import HearthglyphException
    if args.format not in (None, "text", "json", "csv"):
        ap.error("scan prints --format text, json or csv")
    if args.networks:
        nets = local_networks()
        if args.format == "json":
            print(json.dumps([n.to_dict() for n in nets], indent=2))
            return 0
        for n in nets:
            print(f"{str(n.network):<18} {n.name:<10} {n.address}" + (f"  (router {n.router})" if n.router else ""))
        if not nets:
            print("this computer doesn't seem to be on a network")
        return 0
    timeout = 1.5 if args.timeout is None else args.timeout
    if args.repeat < 0 or args.rounds is not None and args.rounds < 1:
        ap.error("--repeat and --rounds are more than 0")
    if args.open and (args.args or args.repeat or args.ports or args.check):
        ap.error("--open shows a saved scan, so there's nothing to scan with it (--since and --save can go with it)")
    try:
        if args.update:
            had = weaknesses.load_weaknesses()
            got = weaknesses.fetch_weaknesses()
            on = bool(args.args or args.ports or args.check or args.look_up or args.open or args.repeat)     # there's something to go on with
            print(f"{len(got):,} published weaknesses, {got.text}" + (" (you had the latest)" if got.day <= had.day else ""),
                  file=sys.stderr if on else sys.stdout)
            if not on:
                return 0
        checks = load_checks(*(args.checks or ()))
        if args.check == "list":
            if args.format == "json":
                print(json.dumps([{"name": c.name, "title": c.title, "severity": c.severity, "service": c.service, "ports": c.ports,
                                   "why": c.why, "fix": c.fix, "guest": c.guest, "from": c.source} for c in checks], indent=2))
                return 0
            for c in checks:
                print(f"{c.name:<18} {c.severity:<7} {c.title}" + (f"  ({c.source})" if c.source else "")
                      + ("  (signs in as a guest: only if you name it)" if c.guest else ""))
            return 0
        if args.check == "try":
            from .bench.checktry import try_all
            tried = try_all(checks)
            if args.format == "json":
                print(json.dumps([{"check": c.name, "about": a.trying.about, "right": a.right, "text": a.text, "asked": [q for q, _ in a.asked]} for c, a in tried], indent=2))
            else:
                for c, a in tried:
                    print({True: "✔", False: "✖", None: "·"}[a.right] + f" {c.name}: {a.trying.about or f'port {a.trying.port}'}: {a.text}")
                if not tried:
                    print("no check has any tries: add them in hearthglyph checkedit FILE.json, and name the file with --checks")
            return 1 if any(a.right is False for _, a in tried) else 0
        left_out = [c.name for c in checks if c.guest]
        checks = choose(checks, args.check)
        left_out = [n for n in left_out if "all" in args.check and n not in [c.name for c in checks]]
        if args.check and not args.ports:
            args.ports = "common"
        known = weaknesses.load_weaknesses()
        if args.look_up:
            report = known.look_up(known.named(args.look_up, services.load_book().products))
            if args.format == "json":
                print(json.dumps(report.to_dict(), indent=2))
            else:
                print("\n".join([*_weak_lines(report, True), "· " + known.text, "· " + weaknesses.NOTICE]))
            return 0
        printing = bool(args.format or args.save or not sys.stdout.isatty())
        before = None
        if args.since and args.since == args.save and not Path(args.since).expanduser().exists():
            print(f"{args.since} isn't there yet: it will be there to compare with next time", file=sys.stderr)
        elif args.since:
            before = scanfile.load_scan(args.since)
        if args.save and Path(args.save).suffix.lower() not in (".json", ".html", ".htm", ".csv"):
            ap.error("--save takes a name that ends in .json, .html or .csv")
        opened = scanfile.load_scan(args.open) if args.open else None
        if opened is not None and not printing:
            from .bench.scan_ui import run_scan
            run_scan((), args.pace, timeout, args.mine, known=known, checks=checks, opened=opened, before=before, mouse=not args.no_mouse,
                     fps=args.fps, debug=args.debug, log_file=args.log)
            return 0
        if opened is not None:
            return _print_scan(args, opened, before, [args.open], bool(opened.checks), [], known.text)
        texts = list(args.args)
        ports = parse_spec(args.ports) if args.ports else None
        book = services.load_book(*(args.services or ()))
        if printing and not texts:
            nets = local_networks()
            if not nets:
                ap.error("this computer doesn't seem to be on a network: say what to scan, like 192.168.1.0/24")
            texts = [nets[0].target]
        addresses = parse_targets(texts)
        away = outside(addresses)
        if away and not args.mine:
            ap.error(f"{away[0]} isn't on a private network: scan it only if it's yours, or you have permission to "
                     "test it, and say so with --mine")
        if addresses:
            Scanner(addresses, args.pace, timeout)                       # to know that it's allowed before anything is asked
        elif not 0 < args.pace <= 1000 or timeout <= 0:
            ap.error("--pace is up to 1000, and --pace and --timeout are more than 0")
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if not printing:
        from .bench.scan_ui import run_scan
        run_scan(texts, args.pace, timeout, args.mine, args.ports, book, known, checks, bool(args.check), before=before, repeat=args.repeat,
                 mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
        return 0

    def look() -> Any:
        found = Scanner(addresses, args.pace, timeout).run()
        # one address asked for by itself is tried even if it seems not to be there: a firewall can hide it
        there = addresses if len(addresses) == 1 else [h.address for h in found.found if not h.quiet]
        if ports is None or not there:
            return found
        prober = PortScanner(there, ports, args.pace, timeout, identify=lambda address, port, turn: services.identify(
            address, port, turn=turn, book=book), look_up=known.check)
        if prober.seconds > 10 and not args.repeat:
            print(f"{prober.total:,} ports to try: {prober.seconds:.0f} s or more at this --pace", file=sys.stderr)
        start = time.monotonic()
        tried = prober.run()
        if args.check:
            checker = Checker(tried.values(), checks, args.pace, max(timeout, 2.0))
            checker.run()
            found.checks = [c.name for c in checks]
            for problem in checker.problems:
                print("a check went wrong: " + problem, file=sys.stderr)
        found.add_ports(tried, ports.text)
        found.seconds += time.monotonic() - start
        return found
    done = 0
    try:
        while True:
            start = time.monotonic()
            done += 1
            try:
                found = look()
            except HearthglyphException as e:
                if done == 1:
                    raise
                print(f"that scan didn't work: {e.message}", file=sys.stderr)       # the network may be back next time
                found = None
            if found is None:
                pass
            elif done == 1:
                code = _print_scan(args, found, before, texts, bool(args.check), left_out, known.text)
            else:
                assert before is not None
                since = scanfile.compare(before, found)
                if args.save:
                    scanfile.save_scan(scanfile.remember(before, found) if args.save.lower().endswith(".json") else found, args.save, since)
                if args.format == "json":
                    print(json.dumps(since.to_dict()), flush=True)
                else:
                    print("\n".join([f"{scanfile.when(found.started)}  " + ("nothing new" if not since.changes else since.text)]
                                    + _since_lines(since)), flush=True)
            if found is not None:
                before = found if before is None else scanfile.remember(before, found)
            if not args.repeat or done == args.rounds:
                return code
            time.sleep(max(0.0, args.repeat * 60 - (time.monotonic() - start)))
    except KeyboardInterrupt:
        if not args.repeat:
            raise
        return 0
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))


def _since_lines(since: Any) -> list[str]:
    """What's new, for printing."""
    return ["  ● " + c.line for c in since.new] + ["  · " + c.line for c in since.other] + ["  · not compared: " + n for n in since.notes]


def _print_scan(args: argparse.Namespace, found: Any, before: Any, texts: list[str], checked: bool, left_out: list[str], known: str) -> int:
    """Print a scan and what's new since ``before``, and save it if asked."""
    import json
    from .bench import scanfile, weaknesses
    from .bench.checks import SEVERITIES
    since = None if before is None else scanfile.compare(before, found)
    if args.save:
        keep = scanfile.remember(before, found) if before is not None and args.save == args.since else found
        saved = scanfile.save_scan(keep, args.save, since)
        print(f"saved {saved}", file=sys.stderr)
    if args.format == "json":
        said = json.loads(scanfile.scan_json(found))
        print(json.dumps({**said, **({} if since is None else {"since": since.to_dict()})}, indent=2))
    elif args.format == "csv":
        print(scanfile.scan_csv(found), end="")
    else:
        n = len(found.hosts)
        print(f"{', '.join(texts)}: {n} device{'s' if n != 1 else ''} among {found.asked:,} "
              f"address{'es' if found.asked != 1 else ''}, in {found.seconds:.1f} s" + (f", on {scanfile.when(found.started)}" if args.open else ""))
        for h in found.found:
            what = h.what + ("" if not h.quiet else " (silent now)" if h.what else "silent now")
            print(f"{h.address:<15}  {h.mac or '-':<17}  {h.name or '-':<28} {what}".rstrip())
            if h.checked is not None:
                quiet: list[str] = []                    # what's said once for the whole device
                for r in h.checked.open:
                    speaks = r.found.service if r.found is not None else ""
                    more = ", ".join([r.found.text] + [p.text for p in r.found.products[1:]]) if r.found is not None else ""
                    print(f"    {r.port:>5}/{r.proto}  {speaks or (r.service + '?' if r.service else '-'):<14} {more}".rstrip())
                    for f in r.checks or ():
                        print(f"              ‼ {f.severity}: {f.title}. {f.text}")
                        for text in (f.why, f.fix and "To fix it: " + f.fix):
                            if text:
                                print("                " + text)
                    for report in r.weak or ():
                        if report.found:
                            print("\n".join("              " + line for line in _weak_lines(report, args.weaknesses, quiet)))
                print(f"    {len(h.checked.open)} open, {h.checked.refused} closed, {h.checked.unanswered} no answer")
                for text in h.checked.remarks:
                    print("    ⚠ " + text)
                for text in quiet:
                    print("    · " + text)
        for note in found.notes:
            print("· " + note)
        if checked:
            seen = [f.severity for h in found.found if h.checked is not None for r in h.checked.open for f in r.checks or ()]
            print("· checks: " + (", ".join(f"{seen.count(s)} {s}" for s in SEVERITIES if s in seen) if seen else
                                  "nothing seen, which isn't proof that it's safe"))
            if left_out:
                print(f"· left out, since they sign in as a guest: {', '.join(left_out)}. To do them too: --check all,{','.join(left_out)}")
        if any(r.weak for h in found.found if h.checked is not None for r in h.checked.open):
            old = max((w.date for h in found.found if h.checked is not None for r in h.checked.open for w in r.weak or ()), default="")
            print(f"· weaknesses: {f'list of {old}' if args.open else known}. A match isn't proof that it can be used, and no match isn't proof that it's safe")
            print("· " + weaknesses.NOTICE)
        if since is not None:
            print("\n".join([since.text[:1].upper() + since.text[1:] + (":" if since.changes else ""), *_since_lines(since)]))
    return 0


def _weak_lines(report: Any, every: bool, quiet: "list[str] | None" = None) -> list[str]:
    """What's published about a program, for printing: how much and what to do, and ``every`` one if asked. What a Linux
    maker's own fixes mean goes in ``quiet`` instead, once, if that's given."""
    out = [("⚠ " if report.found else "") + f"{report.product.text}: {report.text}"]
    if report.exploited:
        out.append("  used by attackers: " + ", ".join(w.cve for w in report.exploited[:6]) + (" and more" if len(report.exploited) > 6 else ""))
    if quiet is None or not report.maker:
        out += ["  " + line for line in report.advice.splitlines()]
    else:
        quiet += [line for line in report.advice.splitlines() if line not in quiet]
    for w in report.found if every else ():
        out.append(f"  {w.cve:<16} {'' if w.score is None else w.score:>4} {w.severity:<10} {w.sure:<7} {w.text}")
        for text in ("" if report.maker else w.why, f"used by attackers since {w.exploited}" if w.exploited else "", f"fixed in {w.fixed}" if w.fixed else ""):
            if text:
                out.append(f"  {'':<16} {text}")
    return out


def _netwatch(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    import json
    import time as _time
    from .bench.netwatch import Watch
    from .errors import HearthglyphException
    if args.format not in (None, "text", "json"):
        ap.error("netwatch prints --format text or json")
    if args.every <= 0 or (args.rounds is not None and args.rounds < 1):
        ap.error("--every and --rounds must be more than 0")
    printing = args.rounds is not None or args.format or not sys.stdout.isatty()
    if not printing:
        from .bench.netwatch_ui import run_netwatch
        run_netwatch(args.args, args.every, args.slow, mouse=not args.no_mouse, fps=args.fps, debug=args.debug,
                     log_file=args.log)
        return 0
    if not args.args:
        ap.error("give hosts to watch, e.g. hearthglyph netwatch github.com 192.168.1.1:80 --rounds 5")
    try:
        w = Watch(args.args, slow_ms=args.slow, timeout=min(3.0, args.every))
    except HearthglyphException as e:
        ap.error(e.message)
    rounds = args.rounds or 5
    for i in range(rounds):
        start = _time.monotonic()
        w.round()
        if args.format != "json":
            cells = [f"{t.name} " + ("–" if t.last is None else f"{t.last:.1f}ms" if t.last < 10 else f"{t.last:.0f}ms")
                     for t in w.targets]
            print(f"{i + 1:>3}  " + "   ".join(cells), flush=True)
        if i < rounds - 1:
            _time.sleep(max(0.0, args.every - (_time.monotonic() - start)))
    if args.format == "json":
        print(json.dumps({"targets": [t.to_dict() for t in w.targets],
                          "alerts": [{"target": a.target, "level": a.level, "text": a.text} for a in w.alerts]},
                         indent=2))
    else:
        print()
        for t in w.targets:
            d = t.to_dict()
            print(f"{t.name:<28} {t.state:<7} avg {d['avg'] if d['avg'] is not None else '–'} ms  "
                  f"loss {d['loss']:.0f}%")
        for a in w.alerts:
            print(("✖ " if a.level == "bad" else "⚠ " if a.level == "warn" else "✔ ") + a.text)
    return 1 if any(t.state == "down" for t in w.targets) else 0


def _interfaces() -> int:
    from .bench.capture import can_capture, interfaces
    if sys.platform != "win32":
        print("\n".join(interfaces()))
        return 0
    ok, why = can_capture()
    if not ok:
        print(f"hearthglyph: {why}", file=sys.stderr)
        return 1
    from .bench.npcap import Npcap
    for d in Npcap.load().devices():
        print(f"{d.label:<28} {'' if d.up else '(off) '}{', '.join(d.addresses[:2])}{'  ' if d.addresses else ''}{d.description}")
    return 0


def _pcap(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    from .errors import HearthglyphException
    from .bench.pcap import read
    if args.format not in (None, "text", "json", "csv"):
        ap.error("pcap prints --format text, json or csv (the flows)")
    if args.interfaces:
        return _interfaces()
    from .bench.dissect import with_built_in
    try:
        known = with_built_in(args.protocol or ())
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.protocols:
        for p in known:
            print(f"{p.name:<10} {p.title}: {p.about}" if p.about else f"{p.name:<10} {p.title}")
            print(f"{'':<10} {p.on}  {p.path}")
        return 0
    from .bench.filters import parse_filter
    try:
        flt = parse_filter(args.filter, protocols=known)
    except HearthglyphException as e:
        ap.error(e.message + (f" ({e.hint})" if e.hint else ""))
    if args.keep is not None and not args.rotate or args.rotate and not (args.write and args.capture):
        ap.error("--keep goes with --rotate, and --rotate with --capture and --write FILE")
    if args.keep is not None and args.keep < 1:
        ap.error("--keep needs a number of files, 1 or more")
    if args.capture:
        return _capture(args, flt)
    if len(args.args) != 1:
        ap.error("give one capture file: hearthglyph pcap capture.pcapng (or --capture IFACE to capture live)")
    if not args.format and sys.stdout.isatty() and not args.follow and not args.extract and not args.messages:
        from .bench.pcap_ui import run_pcap
        run_pcap(args.args[0], flt, args.protocol or (), mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
        return 0
    return _print_capture(args, read(args.args[0], filter=flt, protocols=known))


def _print_capture(args: argparse.Namespace, cap: Any) -> int:
    """Print a capture: its summary, its conversations (--follow), or the files it carried (--extract)."""
    import json
    from .bench.streams import exchanges, save_files, streams
    if (args.follow or args.extract) and cap.count > len(cap.packets):
        print(f"hearthglyph: only the first {len(cap.packets):,} of {cap.count:,} packets were kept to follow "
              "(--filter can narrow it down)", file=sys.stderr)
    if args.extract:
        saved = save_files(exchanges(cap), args.extract)
        if args.format == "json":
            print(json.dumps([{"file": str(path), **x.to_dict()} for path, x in saved], indent=1))
            return 0
        for path, x in saved:
            print(f"{path}  {len(x.response.body):,} B  {x.type or '?'}  {x.url or x.server}"
                  + (f"  ({x.response.note})" if x.response.note else ""))
        print(f"{len(saved)} file{'' if len(saved) == 1 else 's'} saved. They haven't been checked: treat them as you would a stranger's")
    elif args.messages:
        if args.format == "json":
            print(json.dumps([m.to_dict() for m in cap.messages], indent=1))
        for m in cap.messages if args.format != "json" else ():
            print(f"#{m.packet} {m.t - (cap.first or 0):.3f}s  {m.src} → {m.dst}")
            print("\n".join("  " + ln for ln in m.message.lines()))
        if not cap.messages:
            print("no messages of a protocol it knows (--protocols lists them)", file=sys.stderr)
        elif sum(cap.message_counts.values()) > len(cap.messages):
            print(f"hearthglyph: only the first {len(cap.messages):,} messages were kept (--filter can narrow it down)", file=sys.stderr)
    elif args.follow:
        found = streams(cap)
        if args.format == "json":
            print(json.dumps([s.to_dict() for s in found], indent=1))
        else:
            print("\n".join(s.text() for s in found) if found else "no TCP or UDP conversations")
    elif args.format == "json":
        print(json.dumps(cap.to_dict(), indent=1))
    elif args.format == "csv":
        print("proto,a,b,app,packets,bytes,a_bytes,b_bytes,first,duration,flags,names")
        for f in cap.flows:
            d = f.to_dict()
            print(",".join(str(d[k]) for k in ("proto", "a", "b", "app", "packets", "bytes", "a_bytes", "b_bytes",
                                                "first", "duration", "flags")) + ',"' + " ".join(d["names"]) + '"')
    else:
        sys.stdout.write(cap.text())
    return 0


def _capture(args: argparse.Namespace, flt: object) -> int:
    from .bench.capture import Capturer
    if not args.format and sys.stdout.isatty() and not args.follow and not args.extract and not args.messages:
        from .bench.pcap_ui import run_live
        run_live(args.capture, flt, args.write, args.packets, args.seconds, args.rotate, args.keep, args.protocol or (), mouse=not args.no_mouse,
                 fps=args.fps, debug=args.debug, log_file=args.log)
        return 0
    c = Capturer(args.capture, flt, args.write, args.packets, args.seconds, rotate=args.rotate, keep=args.keep,
                 protocols=args.protocol or ())
    c.start()
    try:
        while c.running:
            import time as _time
            _time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    c.stop()
    cap = c.summary.result()
    if c.error:
        print(f"hearthglyph: {c.error}", file=sys.stderr)
    if args.rotate and c.files:
        print(f"hearthglyph: saved {len(c.files):,} file{'' if len(c.files) == 1 else 's'}, the newest {c.files[-1]}", file=sys.stderr)
    return _print_capture(args, cap)


def _http(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    from .bench.http import HttpError, parse_request, parse_requests, pretty_body, send
    if len(args.args) > 1:
        ap.error("http takes one .http file or one URL (quote a URL with & or ? in it)")
    target = args.args[0] if args.args else ""
    if not args.send:
        from .bench.http_ui import run_http
        run_http(target, mouse=not args.no_mouse, fps=args.fps, debug=args.debug, log_file=args.log)
        return 0
    if not target:
        ap.error("--send needs a .http file or a URL")
    try:
        if Path(target).is_file():
            reqs = parse_requests(Path(target).read_text("utf-8"))
            if not reqs:
                ap.error(f"there are no requests in {target}")
            if args.pick:
                found = [r for r in reqs if r.name.lower() == args.pick.lower()]
                if not found:
                    ap.error(f"no request called {args.pick!r} (there are: {', '.join(r.name for r in reqs)})")
                req = found[0]
            else:
                req = reqs[0]
        else:
            req = parse_request(f"GET {target}")
        req.verify = not args.insecure
        resp = send(req)
    except HttpError as e:
        print(f"hearthglyph: {e}", file=sys.stderr)
        return 1
    if args.format == "json":
        import json
        body: object = resp.json() if resp.is_json else resp.text
        print(json.dumps({"status": resp.status, "reason": resp.reason, "url": resp.url, "headers": resp.headers,
                          "timing_ms": resp.timing, "redirects": resp.redirects, "body": body}, indent=2))
        return 0 if resp.ok else 2
    if args.include:
        print(f"{resp.version} {resp.status} {resp.reason}".strip())
        for k, v in resp.headers:
            print(f"{k}: {v}")
        print()
    if sys.stdout.isatty() or resp.is_json:
        print(pretty_body(resp))
    else:
        sys.stdout.buffer.write(resp.body)
        sys.stdout.flush()
    return 0 if resp.ok else 2


def _report(app) -> None:
    saved = getattr(app, "_saved_recording", None)
    if saved is None:
        return
    if isinstance(saved, Exception):
        print(f"hearthglyph: the recording couldn't be saved: {saved}", file=sys.stderr)
    else:
        print(f"recorded {saved}")


def _run_file(path, args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """Run a Python file. Recording a live run uses an environment variable every App reads;
    a headless recording calls the file's ``make_scene()``."""
    import os
    import runpy
    if not path.is_file():
        ap.error(f"no such file: {path}")
    if args.headless:
        mod = runpy.run_path(str(path), run_name="hearthglyph_recording")
        make = mod.get("make_scene")
        if not callable(make):
            ap.error(f"{path.name} needs a make_scene() function to record headless")
        from .term.record import record_script
        out = record_script(make(), args.record, args.keys, size=_size(args.headless, ap), fps=args.record_fps,
                            title=path.name)
        print(f"recorded {out}")
        return 0
    from .term.app import RECORD_ENV
    old_argv = sys.argv
    if args.record:
        os.environ[RECORD_ENV] = str(Path(args.record).expanduser().resolve())
    try:
        sys.argv = [str(path), *args.args]
        runpy.run_path(str(path), run_name="__main__")
    finally:
        sys.argv = old_argv
        os.environ.pop(RECORD_ENV, None)
    if args.record:
        out = Path(args.record).expanduser()
        print(f"recorded {out}" if out.exists() else "hearthglyph: nothing was recorded (did the file start an App?)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
