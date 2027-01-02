"""Build hearthglyph's website from the repo: every guide, tutorial and reference in docs/ as a
themed page, topic pages drawn from docs/CAPABILITIES.md, the API reference with a filter, the
security track from docs/ROADMAP.md, and a play page that runs the real package in the browser.

    python scripts/make_site.py                       # into _site/
    python scripts/make_site.py --out _site --wheel dist/hearthglyph-*.whl

The Markdown stays the source: this only reads it (links between docs become links between
pages, and links to code go to GitHub), so GitHub keeps showing the docs as before. Standard
library only. The colours are the toolkit's own themes, read from hearthglyph/term/theme.py.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import posixpath
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

GITHUB = "https://github.com/EthicSyber/hearthglyph"
SITE_URL = "https://ethicsyber.github.io/hearthglyph/"
PYPI = "https://pypi.org/project/hearthglyph/"
PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/"
WHEEL = "wheels/hearthglyph.whl"


# =================================================================================== markdown
def slug(text: str) -> str:
    """A heading's anchor, as GitHub makes it (so links into the docs keep working)."""
    text = re.sub(r"<[^>]+>", "", text).strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def plain(md: str) -> str:
    """Inline Markdown as plain text (for anchors, titles and search)."""
    md = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", md)
    md = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", md)
    md = re.sub(r"`+([^`]*)`+", r"\1", md)
    md = re.sub(r"(\*\*|__|\*|_|~~)(.+?)\1", r"\2", md)
    return md.strip()


#: The kindling flame beside API in the header: an outer flame in the theme's accent with a pale
#: core, drawn here (24 by 24), so it's hearthglyph's own.
KINDLE_MARK = ('<svg class="kindle" viewBox="0 0 24 24" aria-hidden="true">'
               '<path class="kindle-flame" d="M12 1.5c.9 3.6 6.3 6 6.3 12.3a6.3 6.3 0 0 1-12.6 0c0-3 1.9-5.1 '
               '3-6.9.4 1.9 1.4 3 2.6 3.2-.4-3.1-.3-5.6.7-8.6z"/>'
               '<path class="kindle-core" d="M12.2 10.6c.6 2.1 3 3.1 3 5.9a3.2 3.2 0 0 1-6.4 0c0-1.5.9-2.5 '
               '1.5-3.4.3 1 .8 1.5 1.4 1.6-.2-1.5-.1-2.8.5-4.1z"/>'
               '<path class="kindle-log" d="M6.5 21.2l11-1.6M7 19.6l10.5 1.8"/></svg>')

#: The PyPI button in the header: hearthglyph as a crate of kindling with its flame rising out,
#: drawn here (24 by 24) in the header's line style, not PyPI's own logo.
PYPI_MARK = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
             'stroke-linejoin="round"><path d="M3.5 11h17v8.5a1.5 1.5 0 0 1-1.5 1.5H5a1.5 1.5 0 0 1-1.5-1.5z"/>'
             '<path d="M3.5 11l2.5-3h3.2M20.5 11L18 8h-3.2M9 15h6"/>'
             '<path class="pypi-flame" stroke="none" d="M12 .8c.6 2.3 3.7 3.8 3.7 6.9a3.7 3.7 0 0 1-7.4 0c0-1.7 1.1-2.8 '
             '1.7-3.9.3 1.1.9 1.7 1.6 1.8-.3-1.8-.2-3.2.4-4.8z"/></svg>')


@dataclass
class Heading:
    level: int
    text: str        # plain text
    html: str        # rendered inline
    id: str


_BLOCK = re.compile(r"^(#{1,6}\s|```|~~~|>|\s*([-*+]|\d+[.)])\s|\s*\|.*\|\s*$|(\*{3,}|-{3,}|_{3,})\s*$|<!--)")
_LIST = re.compile(r"^(\s*)([-*+]|\d+[.)])(\s+)(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


class Markdown:
    """Enough Markdown for these docs: headings, paragraphs, lists (nested, ordered), fenced
    code, tables, block quotes, rules, links, images, code, emphasis. HTML in the source is
    shown as text, except comments, which are dropped.

    :param link: ``fn(url, is_image) -> url``, to point links at the right place
    """

    def __init__(self, link=None):
        self.link = link or (lambda url, image: url)
        self.headings: list[Heading] = []
        self._ids: dict[str, int] = {}

    def render(self, text: str) -> str:
        return self._blocks(text.replace("\r\n", "\n").replace("\t", "    ").split("\n"))

    # -------------------------------------------------------------------------- blocks
    def _blocks(self, lines: list[str]) -> str:
        out, i, n = [], 0, len(lines)
        while i < n:
            line = lines[i]
            s = line.strip()
            if not s:
                i += 1
                continue
            if s.startswith("<!--"):                               # comments: skipped
                while i < n and "-->" not in lines[i]:
                    i += 1
                i += 1
                continue
            m = re.match(r"^(\s*)(```+|~~~+)\s*([\w+-]*)", line)
            if m:
                fence, ind, lang = m.group(2), len(m.group(1)), m.group(3).lower()
                body, i = [], i + 1
                while i < n and not lines[i].strip().startswith(fence[:3]):
                    body.append(lines[i][ind:] if lines[i][:ind].strip() == "" else lines[i].lstrip())
                    i += 1
                i += 1
                cls = f' class="language-{lang}"' if lang else ""
                out.append(f'<div class="code"><pre><code{cls}>{html.escape(chr(10).join(body))}</code></pre></div>')
                continue
            m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
            if m:
                out.append(self._heading(len(m.group(1)), m.group(2)))
                i += 1
                continue
            if re.match(r"^\s*(\*{3,}|-{3,}|_{3,})\s*$", line):
                out.append("<hr>")
                i += 1
                continue
            if s.startswith(">"):
                quote = []
                while i < n and lines[i].strip().startswith(">"):
                    quote.append(re.sub(r"^\s*>\s?", "", lines[i]))
                    i += 1
                out.append(f"<blockquote>{self._blocks(quote)}</blockquote>")
                continue
            if "|" in s and i + 1 < n and _TABLE_SEP.match(lines[i + 1]):
                rows = [line]
                i += 2
                while i < n and "|" in lines[i] and lines[i].strip():
                    rows.append(lines[i])
                    i += 1
                out.append(self._table(rows))
                continue
            if _LIST.match(line):
                block, i = self._take_list(lines, i)
                out.append(self._list(block))
                continue
            para = [line]
            i += 1
            while i < n and lines[i].strip() and not _BLOCK.match(lines[i]):
                para.append(lines[i])
                i += 1
            text = "\n".join(p.strip() for p in para)
            out.append(f"<p>{self.inline(text)}</p>")
        return "\n".join(out)

    def _heading(self, level: int, text: str) -> str:
        base = slug(plain(text)) or "section"
        k = self._ids.get(base, 0)
        self._ids[base] = k + 1
        hid = base if k == 0 else f"{base}-{k}"
        inner = self.inline(text)
        self.headings.append(Heading(level, plain(text), inner, hid))
        if level == 1:
            return f'<h1 id="{hid}">{inner}</h1>'
        return f'<h{level} id="{hid}">{inner}<a class="anchor" href="#{hid}" aria-label="Link to this section">#</a></h{level}>'

    def _table(self, rows: list[str]) -> str:
        def cells(row: str) -> list[str]:
            row = row.strip()
            row = row[1:] if row.startswith("|") else row
            row = row[:-1] if row.endswith("|") and not row.endswith("\\|") else row
            parts, cur, code = [], "", False
            for ch in row:
                if ch == "`":
                    code = not code
                if ch == "|" and not code and not cur.endswith("\\"):
                    parts.append(cur)
                    cur = ""
                else:
                    cur += ch
            parts.append(cur)
            return [p.strip().replace("\\|", "|") for p in parts]
        head = cells(rows[0])
        body = [cells(r) for r in rows[1:]]
        if not any(h.strip() for h in head):                    # | | | headers: a layout table
            th = ""
        else:
            th = "<thead><tr>" + "".join(f"<th>{self.inline(h)}</th>" for h in head) + "</tr></thead>"
        tb = "".join("<tr>" + "".join(f"<td>{self.inline(c)}</td>" for c in r) + "</tr>" for r in body)
        return f'<div class="table-wrap"><table>{th}<tbody>{tb}</tbody></table></div>'

    def _take_list(self, lines: list[str], i: int) -> tuple[list[str], int]:
        block, n = [], len(lines)
        first = _LIST.match(lines[i])
        base, ordered = len(first.group(1)), first.group(2)[0].isdigit()

        def same(m) -> bool:                                       # an item of this list, not a new one
            return len(m.group(1)) > base or (len(m.group(1)) == base and m.group(2)[0].isdigit() == ordered)
        while i < n:
            line = lines[i]
            if not line.strip():
                j = i + 1                                         # a blank line ends it unless more follows
                nxt = _LIST.match(lines[j]) if j < n else None
                if j < n and ((nxt and same(nxt)) or (not nxt and lines[j].startswith(" " * (base + 2))
                                                       and lines[j].strip())):
                    block.append("")
                    i += 1
                    continue
                break
            m = _LIST.match(line)
            if m and (len(m.group(1)) < base or not same(m)):
                break
            if not m and not line.startswith(" ") and block and not block[-1] == "":
                block.append(line)                                # a lazy continuation line
                i += 1
                continue
            if not m and not line.startswith(" "):
                break
            block.append(line)
            i += 1
        return block, i

    def _list(self, block: list[str]) -> str:
        first = _LIST.match(block[0])
        ordered = first.group(2)[0].isdigit()
        base = len(first.group(1))
        items: list[list[str]] = []
        widths: list[int] = []
        for line in block:
            m = _LIST.match(line)
            if m and len(m.group(1)) == base and (m.group(2)[0].isdigit()) == ordered:
                items.append([m.group(4)])
                widths.append(len(m.group(1)) + len(m.group(2)) + len(m.group(3)))
            elif items:
                w = widths[-1]
                items[-1].append(line[w:] if line[:w].strip() == "" else line.lstrip())
        loose = any("" in it[:-1] for it in items)
        out = []
        for it in items:
            while it and not it[-1].strip():
                it.pop()
            nested = any(_LIST.match(x) or x.startswith("```") for x in it[1:])
            if not loose and not nested:
                out.append(f"<li>{self.inline(chr(10).join(x.strip() for x in it))}</li>")
            elif not loose:
                head = []
                k = 0
                while k < len(it) and not (_LIST.match(it[k]) and k > 0) and not it[k].startswith("```"):
                    head.append(it[k])
                    k += 1
                out.append(f"<li>{self.inline(chr(10).join(x.strip() for x in head))}{self._blocks(it[k:])}</li>")
            else:
                out.append(f"<li>{self._blocks(it)}</li>")
        tag = "ol" if ordered else "ul"
        start = int(re.match(r"\d+", first.group(2)).group()) if ordered else 1
        attr = f' start="{start}"' if ordered and start != 1 else ""
        return f"<{tag}{attr}>" + "".join(out) + f"</{tag}>"

    # -------------------------------------------------------------------------- inline
    def inline(self, text: str) -> str:
        keep: list[str] = []

        def hold(s: str) -> str:
            keep.append(s)
            return f"\x00{len(keep) - 1}\x00"

        def code(m):
            body = m.group(2).strip() if m.group(2).strip() else m.group(2)
            return hold(f"<code>{html.escape(body)}</code>")
        text = re.sub(r"(`+)(.+?)\1", code, text, flags=re.S)
        text = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|<>~])", lambda m: hold(html.escape(m.group(1))), text)
        text = html.escape(text, quote=False)

        def image(m):
            alt, url = m.group(1), m.group(2)
            src = html.escape(self.link(html.unescape(url), True), quote=True)
            return hold(f'<img src="{src}" alt="{html.escape(html.unescape(alt), quote=True)}" loading="lazy">')
        text = re.sub(r'!\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+"[^"]*")?\s*\)', image, text)

        def link(m):
            label, url = m.group(1), html.unescape(m.group(2))
            href = self.link(url, False)
            ext = href.startswith(("http://", "https://")) and not href.startswith(SITE_URL)
            rel = ' rel="noopener"' if ext else ""
            return hold(f'<a href="{html.escape(href, quote=True)}"{rel}>{self._emph(label)}</a>')
        text = re.sub(r'\[((?:[^\[\]]|\x00\d+\x00)+)\]\(\s*([^)\s]+)(?:\s+"[^"]*")?\s*\)', link, text)
        text = re.sub(r"&lt;(https?://[^\s&]+)&gt;", lambda m: hold(f'<a href="{m.group(1)}" rel="noopener">{m.group(1)}</a>'), text)
        text = self._emph(text)
        text = re.sub(r" {2,}\n", "<br>\n", text)
        while "\x00" in text:
            text = re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], text)
        return text

    @staticmethod
    def _emph(text: str) -> str:
        text = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<strong>\1</strong>", text)
        text = re.sub(r"(?<![\w_])__(?=\S)(.+?)(?<=\S)__(?![\w_])", r"<strong>\1</strong>", text)
        text = re.sub(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])", r"<em>\1</em>", text)
        text = re.sub(r"(?<![\w_])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![\w_])", r"<em>\1</em>", text)
        text = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"<del>\1</del>", text)
        return text


# ===================================================================================== themes
def themes_css() -> tuple[str, list[str]]:
    """CSS variables for every theme in hearthglyph/term/theme.py."""
    from hearthglyph.term.theme import THEMES

    def hexof(st, part: str, fallback: str) -> str:
        c = getattr(st, part, None)
        if c is None:
            return fallback
        try:
            r, g, b = c.rgb()
        except Exception:
            return fallback
        return f"#{r:02x}{g:02x}{b:02x}"
    blocks, names = [], []
    for name, th in THEMES.items():
        names.append(name)
        if name == "mono":                                        # no colours of its own: greys
            v = {"bg": "#101011", "bg2": "#18181a", "bg3": "#26262a", "fg": "#ececec", "muted": "#9a9aa0", "accent": "#f2f2f2",
                 "accent2": "#ffffff", "border": "#3a3a40", "sel": "#4a4a52", "good": "#d8d8d8", "warn": "#cfcfcf",
                 "bad": "#bdbdbd", "info": "#e0e0e0", "magic": "#c8c8c8", "on-accent": "#101011"}
        else:
            bg = hexof(th.base, "bg", "#15110f")
            v = {"bg": bg, "bg2": hexof(th.panel, "bg", bg), "bg3": hexof(th.highlight_dim, "bg", "#2a2420"),
                 "fg": hexof(th.text, "fg", "#e8e0d4"), "muted": hexof(th.muted, "fg", "#8a8178"),
                 "accent": hexof(th.accent, "fg", "#ff8c42"), "accent2": hexof(th.title, "fg", "#ffb36b"),
                 "border": hexof(th.border, "fg", "#7a5a44"), "sel": hexof(th.selection, "bg", "#8a4a1e"),
                 "good": hexof(th.good, "fg", "#7ccf6b"), "warn": hexof(th.warn, "fg", "#e8c14c"),
                 "bad": hexof(th.bad, "fg", "#ff5a4a"), "info": hexof(th.info, "fg", "#6fb8ff"),
                 "magic": hexof(th.magic, "fg", "#b98cff"), "on-accent": hexof(th.highlight, "fg", bg)}
        v["code-bg"] = f"color-mix(in srgb, {v['bg']} 70%, #000)"
        v["term-bg"] = v["bg"]
        v["term-fg"] = v["fg"]
        body = "".join(f"--{k}:{val};" for k, val in v.items())
        sel = f':root[data-theme="{name}"]'
        if name == "ember":
            sel = ":root, " + sel
        blocks.append(f"{sel}{{{body}}}")
        blocks.append(f'.swatch[data-swatch="{name}"]{{width:42px;height:18px;background:linear-gradient(90deg,'
                      f'{v["bg"]} 0 33%,{v["accent"]} 33% 66%,{v["fg"]} 66%)}}')
    return "\n".join(blocks) + "\n", names


# ====================================================================================== pages
@dataclass
class Doc:
    src: str               # repo path of the Markdown, e.g. "docs/ENGINE.md"
    url: str               # site path, e.g. "docs/engine.html"
    title: str = ""
    group: str = ""


DOC_GROUPS = [
    ("Start", [("docs/QUICKSTART.md", "Getting started"), ("docs/CAPABILITIES.md", "What it can do"),
               ("docs/tutorials/README.md", "Tutorials")]),
    ("Guides", [("docs/ENGINE.md", "The game engine"), ("docs/ADVENTURES.md", "Making an adventure"),
                ("docs/ONLINE.md", "Playing on two computers"),
                ("docs/COOKBOOK.md", "Cookbook"), ("docs/REFERENCE.md", "Reference"), ("docs/DAMAGE.md", "The damage model"),
                ("docs/KINDLE.md", "The lore of Kindle")]),
    ("References", [("docs/API.md", "API"), ("docs/CLI.md", "Command line"), ("docs/GAMES.md", "Games")]),
    ("Project", [("docs/ROADMAP.md", "Roadmap"), ("CHANGELOG.md", "Changelog"), ("CONTRIBUTING.md", "Contributing"),
                 ("docs/TESTING.md", "Testing"), ("docs/RELEASING.md", "Releasing")]),
]


@dataclass
class Topic:
    id: str
    title: str
    glyph: str
    lead: str
    gif: str
    sections: list[str]
    demos: list[str] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)
    intro: str = ""


TOPICS = [
    Topic("apps", "Build terminal apps", "▣",
          "No flicker, Unicode that stays aligned, every key and mouse drag, and the terminal always put back. "
          "Forty-odd widgets, menus, windows and drag and drop, and every app testable without a terminal.",
          "tour-apps.gif", ["What it does well", "Widgets", "Colour", "Record and test"], ["showcase", "ui", "code"],
          [("docs/quickstart.html", "Getting started"), ("docs/tutorials/index.html", "Tutorials"), ("api.html", "API")]),
    Topic("pictures", "Pictures, motion and sound", "✦",
          "A pixel canvas up to eight dots a cell, images, motion and easing, light and field of view, particles and "
          "ability effects, weather, text effects, post-processing, cyber, retro and steampunk looks, and a synth.",
          "tour-pictures.gif", ["Motion"], ["retro", "cyber", "steampunk", "weather", "bigtext"],
          [("docs/cookbook.html", "Cookbook"), ("api.html#motion", "Motion in the API")]),
    Topic("games", "Games", "♠",
          "Fourteen card games with online play, an RPG with active-time battles, a platformer, an arena, a "
          "first-person crawl, a fighting game to play online and a roguelike under a town, all made with the toolkit.",
          "tour-games.gif", ["Card games", "Realm: dungeons, quests and battles", "Alien Chase",
                             "Ember Climb", "Ember Arena", "Ember Crypt", "Ember Hold", "Ember Duel", "Ember Delve"],
          ["chase", "delve", "climb", "arena", "realm"], [("docs/games.html", "Every game's rules")]),
    Topic("make", "Make your own", "⚒",
          "A game engine and the workshops to fill it: editors for maps, sprites, levels, dungeons, abilities, "
          "fighters, moves, stages, monsters and loot, each with a key to play what you've made.",
          "tour-workshops.gif", [], ["spriteedit", "monsteredit", "genlab", "minds"],
          [("docs/engine.html", "The game engine"), ("docs/adventures.html", "Making an adventure"),
           ("docs/tutorials/index.html", "Tutorials")]),
    Topic("network", "Networking and workbenches", "⌁",
          "Seventeen workbenches for everyday and security work: logs, encoded data, links and emails, HTTP, "
          "sockets, ports, scanning, the firewall, network health, packet captures, addresses, DNS and mail. Defensive by design.",
          "tour-tools.gif", ["Tools"], ["decode", "url", "ip", "colors"],
          [("security/index.html", "The security track"), ("docs/cli.html", "Command line")]),
]

MAKE_INTRO = """
## The engine

`hearthglyph.engine` is for real-time and turn-based games: a fixed-step loop, entities made of
parts, collision and physics, held keys, cameras, animation, scripted sequences, replays and
ghosts, settings, achievements, pathfinding, generated maps, behaviour trees, loot and quests.
[The engine's guide](ENGINE.md) walks through every part with examples that run.

## Workshops

Every kind of game gets editors that save plain files and a key that plays what you've made:

| | |
|---|---|
| ![The map editor](images/mapedit.gif) | ![The sprite editor](images/spriteedit.gif) |
| ![The level editor: paint, then play from the cursor](images/leveledit.gif) | ![The dungeon editor](images/dungeonedit.gif) |
| ![The FX editor: an ability built phase by phase](images/fxedit.gif) | ![The move editor](images/moveedit.gif) |
| ![The monster editor, with the odds of each fight](images/monsteredit.gif) | ![The adventure editor](images/adventure.gif) |

## Sprites and sound

`hearthglyph spriteedit` draws pixel art with layers of shading, outlines and walking frames;
`hearthglyph sounds` makes sound effects by ear with a synthesiser in pure Python, and tunes are
written as notes. Both save small files your game loads.

## Start a game

```sh
hearthglyph new my-game --template platformer   # or dungeon, fighter, roguelike, shooter, adventure, app, tool
```

Each template is a playable game made of files, with its own tests and a key into its editors.
"""

SECURITY_INTRO = {
    "capture": ("Capture 2.0", "⇄", "0.22",
                "Packet capture that filters in the kernel, follows whole conversations, points out what's worth "
                "a look and decodes protocols you describe, all in `hearthglyph pcap`."),
    "scanning": ("Scanning and scripts", "⌖", "0.23",
                 "Find what's on your own network, what it runs and what needs putting right, with safe checks "
                 "you can add to, all in `hearthglyph scan`: no exploits, no password guessing."),
    "firewall": ("Firewall", "▦", "0.24",
                 "Read, audit and change the firewall your system already has (pf, nftables, Windows Firewall) "
                 "in one rule language, with a simulator and a safe apply that goes back by itself, all in `hearthglyph firewall`."),
    "logs": ("Logs", "≣", "0.25",
             "Read logs of any kind into the same fields, gather them from your computers and devices, and search them "
             "in one place with `hearthglyph logs`: nothing leaves your own computers."),
    "siem": ("SIEM", "◉", "0.26",
             "Detect what matters in those logs with rules (Sigma included), get alerts with what to check and what could be done, "
             "and work them as cases, all in `hearthglyph detect`: it proposes, and you decide."),
}

# What a part of the security track does, once it's out (the rest are read from the roadmap)
SECURITY_DONE = {
    "capture": [
        "Live capture on macOS, Linux and Windows (with Npcap), on several interfaces at once, and into files that rotate",
        "A filter language for live captures and files, run in the kernel on macOS and Linux",
        "Conversations put back together: read as text or hex, with web requests, answers and files saved out of them",
        "The names of sites reached over TLS and QUIC, fingerprints of the programs talking, and the devices on the network",
        "What's worth a look: port scans, open passwords, slow or refused connections, and traffic that keeps to a beat",
        "Protocols described in a JSON file and decoded live, with filters on their fields; MQTT, Modbus, NTP, STUN and "
        "Wake-on-LAN come with it",
    ],
    "scanning": [
        "The devices on your own network, with their names and what they are, found without administrator rights",
        "Open ports, and the program and version on each, asked at a gentle pace and never signed in to",
        "Published weaknesses in those versions, looked up in a list made again every week; nothing is tried on a device",
        "Twenty-three safe checks, each with why it matters and how to fix it, and checks of your own as small files",
        "An editor for checks, `hearthglyph checkedit`, that tries them on pretend devices as you type",
        "Saved scans, what's new since last time, repeated scans, and reports to read or print",
    ],
    "firewall": [
        "The rules of Windows Firewall, macOS's application firewall and pf, and nftables, read in one form",
        "Would this be allowed? A connection in plain words, held up against the rules: the answer, and the rule that decides",
        "An audit for weak spots: services open to everyone, IPv6 forgotten, rules that never decide, and how to fix each",
        "One rule file for Windows, macOS and Linux, and what it would change on this computer",
        "Put in place safely: it goes back by itself unless you type `keep`, and only hearthglyph's own rules are changed",
        "Published lists of addresses to block, never your own network",
        "What was stopped, how often and by which rule, from the firewall's log or as it happens",
        "A live filter on Linux that holds each new connection, says which program it is, and asks",
        "An editor for rule files that tries connections as you type, and a template with tests",
    ],
    "logs": [
        "Logs of any kind read into the same fields: Linux, macOS and Windows, web servers, firewalls, JSON and a program's own",
        "This computer's own log as it happens, and Windows' saved event logs (.evtx) on any computer",
        "A store in one sqlite file that has each event once, keeps to the size and age you set, and only your account can read",
        "Searches over all of it, counted by any field and drawn over time, kept by name, with eight that come with it",
        "What happened around an event, on the same computer or on every one",
        "A collector that takes syslog from routers and other devices, and carries on where it left off",
        "Events sent from your other computers, encrypted, with a key for each that can be taken back",
        "Log formats of your own, and an editor, `hearthglyph formatedit`, that works one out from a line and tries it as you type",
    ],
    "siem": [
        "Sigma's detection rules on logs of any kind: 23 of hearthglyph's own to start with, over a thousand published ones fetched when you ask, and yours",
        "Rules over several events: so many in so long, many different values, or one thing and then another",
        "Which rules can work on each of your computers, and what to turn on for the rest",
        "Rules that watch while logs are gathered, by a collector that can start by itself, with each thing that goes on as one alert",
        "Alerts with the events behind them, who stands out, and what's normal here, which raises none",
        "What to check about an alert and what could be done, with the commands filled in and never run for you, and an address blocked with an undo",
        "Lists of known bad addresses, names and files, tried on what's new and on what was there before",
        "Notifications on your computer or to an address you choose, with only the rule's name unless you ask for more",
        "Cases that keep alerts, events and notes together, and save as a report",
        "An editor for rules, `hearthglyph detectedit`, that tries them on your own logs as you type and says if they'd go off all the time",
    ],
}

DEMOS = [
    # id, target, label, glyph, group, blurb, keys
    ("title", "title", "The launcher", "◆", "Start here", "Every game and tool, in groups, with Kindle", [("↑↓", "choose"), ("enter", "open"), ("a-z", "find"), ("esc", "back")]),
    ("showcase", "showcase", "The showcase", "▣", "Start here", "Every widget, tab by tab", [("tab", "next tab"), ("alt+1…9", "tabs")]),
    ("ui", "ui", "The notepad", "☰", "Start here", "Menus, toolbars, windows, drag and drop", [("f10", "menus"), ("right-click", "menu")]),
    ("code", "", "Your own code", "λ", "Start here", "Write an app and run it here", []),
    ("chase", "chase", "Alien Chase", "👾", "Games", "Dodge the aliens, grab the coins", [("arrows", "move"), ("enter", "start")]),
    ("delve", "delve", "Ember Delve", "⚔", "Games", "A roguelike under a town", [("arrows", "move, fight"), ("g", "get"), ("> <", "stairs")]),
    ("climb", "climb", "Ember Climb", "▲", "Games", "A platformer in three levels", [("←→", "run"), ("space", "jump"), ("x", "strike")]),
    ("arena", "arena", "Ember Arena", "✶", "Games", "Hold the hearth with spells", [("↑↓", "lane"), ("1–6", "spells")]),
    ("realm", "realm", "Ashen Deep", "♜", "Games", "The RPG: a village, a deep, a dragon", [("arrows", "walk"), ("enter", "talk")]),
    ("cards", "cards", "The card table", "♠", "Games", "Fourteen card games", [("↑↓", "choose"), ("enter", "play")]),
    ("retro", "retro", "Retro", "◐", "Pictures", "Synthwave, plasma, fire, a tunnel", [("1–7", "pages"), ("m", "pixel mode")]),
    ("cyber", "cyber", "Cyber", "⌬", "Pictures", "Digital rain, glitches, neon", [("1–6", "pages")]),
    ("steampunk", "steampunk", "Steampunk", "⚙", "Pictures", "Gears, gauges and airships", [("1–5", "pages")]),
    ("weather", "weather", "Weather", "☂", "Pictures", "Rain, snow, storms and embers", [("1–0", "kinds"), ("←→", "wind")]),
    ("bigtext", "bigtext", "Big text", "Aa", "Pictures", "Title screens and announcers", [("1–4", "pages")]),
    ("spriteedit", "spriteedit", "Sprite editor", "✎", "Workshops", "Paint pixel art, frame by frame", [("arrows", "move"), ("space", "paint")]),
    ("monsteredit", "monsteredit", "Monster editor", "☠", "Workshops", "Monsters and the odds of each fight", [("↑↓", "choose"), ("←→", "change"), ("g", "try it")]),
    ("genlab", "genlab", "Generator lab", "▦", "Workshops", "Rooms, caves, terrain, seed by seed", [("1–4", "kind"), ("space", "new seed")]),
    ("minds", "minds", "Minds", "◎", "Workshops", "Guards and goblins that think", [("arrows", "move"), ("t", "real time")]),
    ("decode", "decode", "Decode", "⌗", "Tools", "Peel layers off encoded data", [("ctrl+v", "paste"), ("tab", "next")]),
    ("url", "url", "URL", "⛓", "Tools", "Take a suspicious link apart", [("type", "a link")]),
    ("ip", "ip", "IP", "⌖", "Tools", "Addresses, networks and subnets", [("type", "an address")]),
    ("colors", "colors", "Colours", "◑", "Tools", "Shades, harmonies, contrast", [("arrows", "adjust")]),
]

EXAMPLES = [
    ("A counter", '''from hearthglyph.term import App, Key, Scene, panel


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


App(Counter()).run()      # press + and - in the terminal
'''),
    ("Something that moves", '''import math

from hearthglyph.term import App, Scene


class Embers(Scene):
    animated = True                   # draw every frame, not only after a key

    def __init__(self):
        self.t = 0.0

    def update(self, dt):
        self.t += dt

    def draw(self, s):
        for i in range(40):
            x = int(s.width / 2 + math.sin(self.t * 1.3 + i) * (8 + i))
            y = int(s.height - 1 - (self.t * 6 + i * 3) % s.height)
            s.text(x, y, "✦", f"#{255:02x}{80 + i * 4:02x}{40:02x}")
        s.text(2, 1, "Embers rising · this redraws itself every frame", "bold #ffb36b")


App(Embers()).run()
'''),
    ("A menu and a toast", '''from hearthglyph.term import App, Menu, MenuItem, Scene, panel


class Pick(Scene):
    def __init__(self):
        self.menu = Menu([MenuItem("Light the lamps", "lamps"), MenuItem("Bank the fire", "fire"),
                          MenuItem("Wake Kindle", "kindle")], on_select=self.chosen)

    def chosen(self, item):
        self.app.toast(f"You chose: {item.label}", "good")

    def handle(self, ev):
        return self.menu.handle(ev)

    def draw(self, s):
        self.menu.draw(panel(s, s.bounds.centered(36, 7), "What next?", focus=True))


App(Pick()).run()          # arrows to choose, enter to pick
'''),
]


class Site:
    def __init__(self, out: Path, wheel: Path | None = None, base_version: str | None = None):
        self.out = out
        self.wheel = wheel
        self.version = base_version or _version()
        self.docs: dict[str, Doc] = {}
        self.search: list[dict] = []
        self.theme_names: list[str] = []
        self.missing: list[tuple[str, str]] = []
        self.stamps: dict[str, str] = {}
        # A little kindling flame beside API, hearthglyph's own, in the theme's colours.
        self.kindle_mark = KINDLE_MARK
        for group, items in DOC_GROUPS:
            for src, title in items:
                self.docs[src] = Doc(src, self._url_for(src), title, group)
        for p in sorted((ROOT / "docs" / "tutorials").glob("[0-9]*.md")):
            src = p.relative_to(ROOT).as_posix()
            self.docs[src] = Doc(src, self._url_for(src), _title(p), "Tutorials")

    # --------------------------------------------------------------------------- paths
    @staticmethod
    def _url_for(src: str) -> str:
        if src == "docs/API.md":
            return "api.html"
        if src == "docs/tutorials/README.md":
            return "docs/tutorials/index.html"
        if src == "README.md":
            return "index.html"
        if src == "docs/README.md":
            return "docs/index.html"
        name = Path(src).stem
        if src.startswith("docs/tutorials/"):
            return f"docs/tutorials/{name}.html"
        return f"docs/{name.lower()}.html"

    def page_url(self, src: str) -> str | None:
        if src in self.docs:
            return self.docs[src].url
        if src in ("README.md", "docs/README.md"):
            return self._url_for(src)
        return None

    @staticmethod
    def rel(page: str, target: str) -> str:
        """``target`` (a site path) as seen from ``page``."""
        if target.startswith(("http://", "https://", "mailto:", "#")):
            return target
        base = posixpath.dirname(page)
        return posixpath.relpath(target, base or ".") if base else target

    def linker(self, src: str, page: str):
        """Turn a link in ``src`` (a repo path) into one that works on ``page``."""
        def fix(url: str, image: bool) -> str:
            if url.startswith(("http://", "https://", "mailto:", "#", "data:")):
                return url
            path, _, anchor = url.partition("#")
            target = posixpath.normpath(posixpath.join(posixpath.dirname(src), path)) if path else src
            frag = f"#{anchor}" if anchor else ""
            if target.startswith("docs/images/"):
                return self.rel(page, "assets/images/" + target[len("docs/images/"):]) + frag
            mapped = self.page_url(target)
            if mapped:
                return self.rel(page, mapped) + frag
            if (ROOT / target).exists():
                kind = "tree" if (ROOT / target).is_dir() else "blob"
                return f"{GITHUB}/{kind}/main/{target}{frag}"
            self.missing.append((src, url))
            return url
        return fix

    # ----------------------------------------------------------------------------- build
    def build(self) -> None:
        if self.out.exists():
            shutil.rmtree(self.out)
        self.out.mkdir(parents=True)
        css, self.theme_names = themes_css()
        assets = self.out / "assets"
        shutil.copytree(ROOT / "site" / "assets", assets)
        (assets / "themes.css").write_text(css, encoding="utf-8")
        shutil.copytree(ROOT / "docs" / "images", assets / "images",
                        ignore=shutil.ignore_patterns("*.md"))
        shutil.copytree(ROOT / "site" / "play", self.out / "play", ignore=shutil.ignore_patterns("__pycache__"))
        if self.wheel:
            (self.out / "wheels").mkdir()
            shutil.copy(self.wheel, self.out / WHEEL)
        (self.out / ".nojekyll").write_text("", encoding="utf-8")
        self.home()
        for t in TOPICS:
            self.topic(t)
        self.security()
        for doc in self.docs.values():
            if doc.src == "docs/API.md":
                self.api(doc)
            else:
                self.doc_page(doc)
        self.docs_index()
        self.play()
        self.not_found()
        (assets / "search.json").write_text(json.dumps(self.search, ensure_ascii=False, separators=(",", ":")),
                                            encoding="utf-8")

    def write(self, url: str, text: str) -> None:
        path = self.out / url
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def stamped(self, target: str) -> str:
        """``target`` with ``?v=`` and a short hash of the built file, so a browser fetches it
        afresh after a deploy that changed it and keeps it cached otherwise."""
        path = self.out / target
        if not path.is_file():
            return target
        if target not in self.stamps:
            self.stamps[target] = hashlib.sha1(path.read_bytes()).hexdigest()[:10]
        return f"{target}?v={self.stamps[target]}"

    def index(self, url: str, title: str, headings: list[Heading] | None = None, where: str = "") -> None:
        self.search.append({"h": title, "p": where or "page", "u": url, "k": "page"})
        for h in headings or []:
            if h.level in (2, 3):
                self.search.append({"h": h.text, "p": title, "u": f"{url}#{h.id}", "k": "h"})

    # ---------------------------------------------------------------------------- layout
    def layout(self, url: str, title: str, body: str, *, current: str = "", description: str = "",
               scripts: tuple[str, ...] = (), head: str = "") -> str:
        root = "../" * url.count("/")
        def a(target: str) -> str:
            return html.escape(root + target, quote=True)

        def v(target: str) -> str:      # an asset, stamped with its hash
            return html.escape(root + self.stamped(target), quote=True)
        on = lambda k: ' class="on" aria-current="page"' if k == current else ""   # noqa: E731
        topics = "".join(
            f'<a href="{a(t.id + ".html")}"><span class="g">{t.glyph}</span><span>{t.title}<small>{html.escape(t.lead[:84].rsplit(" ", 1)[0])}…</small></span></a>'
            for t in TOPICS)
        topics += (f'<a href="{a("security/index.html")}"><span class="g">⛨</span><span>The security track'
                   '<small>Capture, scanning, the firewall, logs and detection</small></span></a>')
        swatches = "".join(
            f'<button type="button" role="menuitemradio" data-theme-choice="{n}" aria-checked="false">'
            f'<span class="swatch" data-swatch="{n}"></span>{n}</button>' for n in self.theme_names)
        desc = html.escape(description or "A from-scratch terminal toolkit for Python with zero dependencies.", quote=True)
        page_title = html.escape(title + (" · hearthglyph" if title != "hearthglyph" else ""))
        extra = "".join(f'<script src="{v(s)}" defer></script>' for s in scripts)
        return f"""<!DOCTYPE html>
<html lang="en" data-root="{root}" data-theme="ember">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{page_title}</title>
<meta name="description" content="{desc}">
<meta property="og:title" content="{page_title}">
<meta property="og:description" content="{desc}">
<meta property="og:image" content="{SITE_URL}assets/images/brand/social-preview.jpg">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#15110f">
<link rel="icon" href="{a('assets/images/brand/icon-128.png')}" data-brand="icon-128.png">
<link rel="stylesheet" href="{v('assets/themes.css')}">
<link rel="stylesheet" href="{v('assets/site.css')}">
<script>window.HG_THEMES={json.dumps(self.theme_names)};try{{var t=localStorage.getItem("hg-theme");if(t&&window.HG_THEMES.indexOf(t)>=0)document.documentElement.setAttribute("data-theme",t)}}catch(e){{}}</script>
{head}
</head>
<body>
<a class="skip" href="#main">Skip to the content</a>
<header class="nav">
  <a class="brand" href="{a('index.html')}" aria-label="hearthglyph home"><img src="{a('assets/images/brand/icon-128.png')}" data-brand="icon-128.png" alt="" width="34" height="34"><span>hearth<b>glyph</b></span></a>
  <nav class="links" aria-label="Main">
    <a href="{a('index.html')}"{on('home')}>Home</a>
    <div class="drop"><button class="menu-btn" type="button" aria-expanded="false" aria-haspopup="true">Features ▾</button>
      <div class="drop-menu" role="menu">{topics}</div></div>
    <a href="{a('docs/index.html')}"{on('docs')}>Docs</a>
    <a href="{a('api.html')}"{on('api')}>{self.kindle_mark}API</a>
    <a href="{a('play.html')}"{on('play')}>Play</a>
  </nav>
  <span class="spacer"></span>
  <div class="search" role="search"><input type="search" placeholder="Search the docs" aria-label="Search the docs" autocomplete="off"><kbd>/</kbd><div class="results" role="listbox"></div></div>
  <div class="drop theme-pick"><button class="icon-btn" type="button" aria-label="Theme" aria-expanded="false" title="Theme"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 3c-1 4-6 6-6 11a6 6 0 0 0 12 0c0-3-2-5-3-7-1 2-2 3-3 3 0-3 1-5 0-7z"/></svg></button>
    <div class="drop-menu theme-menu" role="menu">{swatches}</div></div>
  <a class="icon-btn pypi" href="{PYPI}" aria-label="hearthglyph on PyPI" title="PyPI" rel="noopener">{PYPI_MARK}</a>
  <a class="icon-btn" href="{GITHUB}" aria-label="hearthglyph on GitHub" title="GitHub" rel="noopener"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 .5a11.5 11.5 0 0 0-3.64 22.41c.58.1.79-.25.79-.56v-2c-3.2.7-3.88-1.37-3.88-1.37-.53-1.34-1.3-1.7-1.3-1.7-1.05-.72.08-.7.08-.7 1.16.08 1.77 1.2 1.77 1.2 1.03 1.77 2.7 1.26 3.37.96.1-.75.4-1.26.73-1.55-2.56-.29-5.25-1.28-5.25-5.7 0-1.26.45-2.29 1.2-3.1-.13-.29-.52-1.46.11-3.05 0 0 .97-.31 3.17 1.18a11 11 0 0 1 5.77 0c2.2-1.49 3.17-1.18 3.17-1.18.63 1.59.24 2.76.12 3.05.74.81 1.19 1.84 1.19 3.1 0 4.43-2.7 5.4-5.27 5.69.41.36.78 1.06.78 2.14v3.17c0 .31.21.67.8.56A11.5 11.5 0 0 0 12 .5z"/></svg></a>
  <button class="icon-btn burger" type="button" aria-label="Menu" aria-expanded="false"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h16"/></svg></button>
</header>
<main id="main">
{body}
</main>
<footer>
  <div class="wrap">
    <div class="cols">
      <div><a class="brand" href="{a('index.html')}"><img src="{a('assets/images/brand/icon-128.png')}" data-brand="icon-128.png" alt="" width="28" height="28"><span>hearth<b>glyph</b></span></a>
        <p>A terminal toolkit for Python, written from scratch with zero dependencies. Version {html.escape(self.version)}.</p></div>
      <div><h5>Explore</h5>{"".join(f'<a href="{a(t.id + ".html")}">{t.title}</a>' for t in TOPICS)}<a href="{a('security/index.html')}">The security track</a></div>
      <div><h5>Learn</h5><a href="{a('docs/quickstart.html')}">Getting started</a><a href="{a('docs/tutorials/index.html')}">Tutorials</a><a href="{a('docs/cookbook.html')}">Cookbook</a><a href="{a('api.html')}">API</a><a href="{a('docs/engine.html')}">The game engine</a></div>
      <div><h5>Project</h5><a href="{GITHUB}" rel="noopener">GitHub</a><a href="{PYPI}" rel="noopener">PyPI</a><a href="{a('docs/changelog.html')}">Changelog</a><a href="{a('docs/roadmap.html')}">Roadmap</a><a href="{a('play.html')}">Play in your browser</a></div>
    </div>
    <div class="fine"><span>MIT licence · made by EthicSyber · <span class="glyphs">&lt; ✦ &gt;</span></span><span>Built from the repository's own docs.</span></div>
  </div>
</footer>
<script src="{v('assets/site.js')}" defer></script>
{extra}
</body>
</html>
"""

    # ------------------------------------------------------------------------------ home
    def home(self) -> None:
        tutorials = len([d for d in self.docs.values() if d.group == "Tutorials"])
        api_md = (ROOT / "docs" / "API.md").read_text(encoding="utf-8")
        entries = len(re.findall(r"^### ", api_md, re.M))
        gifs = len(list((ROOT / "docs" / "images").glob("*.gif")))
        cards = "".join(f"""
      <a class="card reveal" href="{t.id}.html">
        <div class="shot"><img src="assets/images/{t.gif}" alt="{html.escape(t.title)}" loading="lazy"></div>
        <div class="body"><h3><span class="g">{t.glyph}</span>{html.escape(t.title)}</h3><p>{html.escape(t.lead)}</p>
          <span class="more">Explore <span class="arrow">→</span></span></div>
      </a>""" for t in TOPICS)
        security = "".join(f"""
        <div class="step{"" if k in SECURITY_DONE else " soon"} reveal"><a class="card lift" href="security/{k}.html" style="padding:16px 20px">
          <div style="display:flex;gap:12px;align-items:center;justify-content:space-between"><h3 style="margin:0"><span class="g">{g}</span>{html.escape(n)}</h3><span class="chip{"" if k in SECURITY_DONE else " soon"}">{v}</span></div>
          <p style="margin-top:6px">{Markdown().inline(lead)}</p></a></div>""" for k, (n, g, v, lead) in SECURITY_INTRO.items())
        app_code, script_code, game_code = (html.escape(x) for x in _taste())
        body = f"""
<section class="hero">
  <canvas class="embers" data-density="1.2" aria-hidden="true"></canvas>
  <div class="wrap">
    <img class="logo" src="assets/images/brand/banner-wide.jpg" data-brand="banner-wide.jpg" alt="hearthglyph: Kindle the ember inside the angle brackets of a prompt" width="1600" height="504">
    <h1>Make the terminal a place you <em>want to stay</em>.</h1>
    <p class="lead">A terminal toolkit for Python, written from scratch with zero dependencies: flicker-free rendering, modern input, widgets and an app framework, with workbenches, editors, a game engine and games built on top.</p>
    <div class="cta">
      <a class="btn primary" href="play.html"><span class="flame">🔥</span> Play it in your browser</a>
      <a class="btn" href="docs/quickstart.html">Get started <span class="arrow">→</span></a>
      <a class="btn ghost" href="{GITHUB}" rel="noopener">GitHub</a>
    </div>
    <div class="copy-line"><span class="dollar">$</span><code>pip install hearthglyph</code><button class="btn small" type="button" data-copy="pip install hearthglyph">copy</button></div>
    <div class="badges"><span class="chip hot">v{html.escape(self.version)}</span><span class="chip">Python 3.10+</span><span class="chip">0 dependencies</span><span class="chip">macOS · Linux · Windows</span><span class="chip">MIT</span></div>
  </div>
</section>
<section class="band">
  <div class="wrap">
    <div class="stats">
      <div class="stat reveal"><b>0</b><span>dependencies</span></div>
      <div class="stat reveal"><b>{entries}</b><span>documented classes and functions</span></div>
      <div class="stat reveal"><b>{tutorials}</b><span>tutorials, each a whole program</span></div>
      <div class="stat reveal"><b>{len(self.theme_names)}</b><span>themes: try them from the flame above</span></div>
      <div class="stat reveal"><b>{gifs}</b><span>recordings of the real thing</span></div>
    </div>
  </div>
</section>
<section class="band alt">
  <div class="wrap">
    <div class="band-head"><span class="eyebrow">What it does</span><h2 class="brk">Everything, from one toolkit</h2>
      <p class="lead">Apps, pictures, games, workshops and tools, all on the same few pieces, and every GIF here recorded from the real package.</p></div>
    <div class="grid">{cards}
      <a class="card reveal" href="security/index.html">
        <div class="shot"><img src="assets/images/scan.gif" alt="A home network, scanned" loading="lazy"></div>
        <div class="body"><h3><span class="g">⛨</span>The security track</h3><p>Packet capture, network scanning, a firewall you can read and trust, logs in one place, and rules that watch them.</p>
          <span class="more">See what's there <span class="arrow">→</span></span></div>
      </a>
    </div>
  </div>
</section>
<section class="band">
  <div class="wrap">
    <div class="band-head"><span class="eyebrow">A taste</span><h2 class="brk">Small programs, real results</h2></div>
    <div class="tabs" role="tablist">
      <button role="tab" aria-selected="true" aria-controls="t-app" id="tab-app">An app</button>
      <button role="tab" aria-selected="false" aria-controls="t-script" id="tab-script">A script</button>
      <button role="tab" aria-selected="false" aria-controls="t-game" id="tab-game">A game</button>
    </div>
    <div id="t-app" class="tab-panel prose" role="tabpanel"><div class="code"><pre><code class="language-python">{app_code}</code></pre></div>
      <p>A full-screen app is a stack of scenes that handle events and draw. <a href="play.html#code">Run this one in your browser →</a></p></div>
    <div id="t-script" class="tab-panel prose" role="tabpanel" hidden><div class="code"><pre><code class="language-python">{script_code}</code></pre></div>
      <p>Scripts that only ask a few questions use the inline tools, no app needed.</p></div>
    <div id="t-game" class="tab-panel prose" role="tabpanel" hidden><div class="code"><pre><code class="language-sh">{game_code}</code></pre></div>
      <p>Every template is a playable game made of files, with tests and its editors. <a href="make.html">Make your own →</a></p></div>
  </div>
</section>
<section class="band alt">
  <div class="wrap" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:40px;align-items:start">
    <div>
      <span class="eyebrow">Next</span><h2 class="brk" style="font:800 clamp(24px,3vw,34px)/1.2 var(--mono);margin:10px 0">The security track</h2>
      <p class="lead">After the game releases come tools for watching and defending your own networks. Packet capture, network scanning, the firewall, logs and detection are all out. Defensive by design: anything aimed beyond your own network asks first.</p>
      <p><a class="btn" href="docs/roadmap.html">The whole roadmap <span class="arrow">→</span></a></p>
    </div>
    <div class="timeline">{security}</div>
  </div>
</section>
<section class="band">
  <div class="wrap" style="text-align:center">
    <span class="eyebrow">No install needed</span>
    <h2 class="brk" style="font:800 clamp(26px,3.4vw,38px)/1.15 var(--mono);margin:10px 0 12px">Try it right here</h2>
    <p class="lead" style="margin:0 auto 24px">The play page runs the real package in your browser: the games, the workshops, the tools, and code you write yourself.</p>
    <a class="btn primary" href="play.html"><span class="flame">🔥</span> Open the play area</a>
  </div>
</section>"""
        self.index("index.html", "hearthglyph", where="home")
        self.write("index.html", self.layout("index.html", "hearthglyph", body, current="home"))

    # ---------------------------------------------------------------------------- topics
    def capabilities(self) -> dict[str, str]:
        text = (ROOT / "docs" / "CAPABILITIES.md").read_text(encoding="utf-8")
        out, name, buf = {}, None, []
        for line in text.split("\n"):
            m = re.match(r"^## (.+)$", line)
            if m:
                if name:
                    out[name] = "\n".join(buf)
                name, buf = m.group(1).strip(), [line]
            elif name:
                buf.append(line)
        if name:
            out[name] = "\n".join(buf)
        return out

    def topic(self, t: Topic) -> None:
        url = f"{t.id}.html"
        caps = self.capabilities()
        md = MAKE_INTRO if t.id == "make" else "\n\n".join(caps[s] for s in t.sections)
        src = "docs/CAPABILITIES.md"
        r = Markdown(self.linker(src, url))
        prose = r.render(md)
        demo_btns = "".join(
            f'<a class="btn small" href="play.html#{d}">{_demo(d)[3]} {html.escape(_demo(d)[2])}</a>' for d in t.demos if _demo(d))
        links = "".join(f'<a class="btn small ghost" href="{u}">{html.escape(n)} <span class="arrow">→</span></a>' for u, n in t.links)
        toc = self._toc(r.headings)
        body = f"""
<section class="page-hero">
  <canvas class="embers" data-density=".5" aria-hidden="true"></canvas>
  <div class="wrap split">
    <div><span class="eyebrow">Features</span><h1><span class="glyphs">{t.glyph}</span> {html.escape(t.title)}</h1><p class="lead">{html.escape(t.lead)}</p>
      <div class="cta" style="justify-content:flex-start">{demo_btns}</div>
      <div class="cta" style="justify-content:flex-start;margin-top:10px">{links}</div></div>
    <div class="shot reveal"><img src="assets/images/{t.gif}" alt="{html.escape(t.title)}" data-zoom></div>
  </div>
</section>
<div class="wrap doc wide">
  <aside class="side toc" aria-label="On this page"><h4>On this page</h4>{toc}</aside>
  <article class="prose">{prose}</article>
</div>"""
        self.index(url, t.title, r.headings, "features")
        self.write(url, self.layout(url, t.title, body, current="", description=t.lead))

    # -------------------------------------------------------------------------- security
    def security(self) -> None:
        road = (ROOT / "docs" / "ROADMAP.md").read_text(encoding="utf-8")
        part = road[road.index("## The security track"):]
        plans: dict[str, list[str]] = {}
        for m in re.finditer(r"\*\*(0\.\d+), ([^*]+):\*\*\n((?:- .*\n?)+)", part):
            plans[m.group(2).strip().lower()] = [x[2:].strip() for x in m.group(3).strip().split("\n")]
        keys = {"capture": ["capture 2.0"], "scanning": ["scanning and scripts"], "firewall": ["firewall"],
                "logs": ["log collection"], "siem": ["siem detection and response"]}
        cards = []
        for k, (name, glyph, ver, lead) in SECURITY_INTRO.items():
            url = f"security/{k}.html"
            items = []
            done = SECURITY_DONE.get(k)
            for p in keys[k]:
                bullets = done or plans.get(p, [])
                title = p[0].upper() + p[1:]
                if p == "siem detection and response":
                    title = "SIEM detection and response"
                items.append(f"<h2 id='{slug(title)}'>{html.escape(title)}</h2><ul>" +
                             "".join(f"<li>{Markdown().inline(b)}</li>" for b in bullets) + "</ul>")
            now = {"capture": ("pcap", "A capture read: flows, a web page put back together, messages decoded, and a port scan pointed out."),
                   "scanning": ("scan", "A network scanned: its devices, one's open ports, the safe checks and the published weaknesses."),
                   "firewall": ("firewall", "A server's rules: one in full, two connections held up against them, then the weak spots."),
                   "logs": ("logs", "A week of logs searched: failed sign-ins counted, then what one address did after them."),
                   "siem": ("alerts", "Alerts from a night of logs: one with the events behind it, then what to check about it and what could be done.")}[k]
            soon = "" if done else ("<div class=\"soon-box\"><b>Planned, not built yet.</b> This page fills in as "
                                    f"{ver} is built; until then it lists what's planned. {html.escape(now[1])}</div>")
            tutorial = {"capture": "29-greenhouse", "scanning": "30-pottery", "firewall": "31-bakery", "logs": "32-library", "siem": "33-museum"}
            if done:
                items.append('<p>Start with <a href="../docs/tutorials/' + tutorial[k] + '.html">the tutorial</a>, or see every '
                             'option on the <a href="../docs/cli.html">command line</a> page.</p>')
            body = f"""
<section class="page-hero"><canvas class="embers" data-density=".45" aria-hidden="true"></canvas>
  <div class="wrap split">
    <div><span class="eyebrow">The security track · {"out in" if done else "coming in"} {ver}</span><h1><span class="glyphs">{glyph}</span> {html.escape(name)}</h1>
      <p class="lead">{Markdown().inline(lead)}</p><div class="cta" style="justify-content:flex-start"><a class="btn" href="index.html">The whole track <span class="arrow">→</span></a><a class="btn ghost" href="../network.html">Today's workbenches</a></div></div>
    <div class="shot reveal"><img src="../assets/images/{now[0]}.gif" alt="{html.escape(now[1], quote=True)}" data-zoom></div>
  </div></section>
<div class="wrap doc wide"><aside class="side"><h4>The security track</h4>{"".join(f'<a href="{kk}.html"{" class=on" if kk == k else ""}>{html.escape(v[0])}</a>' for kk, v in SECURITY_INTRO.items())}<h4>Today</h4><a href="../network.html">Workbenches</a><a href="../docs/roadmap.html">Roadmap</a></aside>
<article class="prose">{soon}
{"".join(items)}
<h2 id="rules">Rules this track keeps</h2><ul><li>Defensive, for your own networks: anything aimed outside asks first (<code>--mine</code>), and scans are rate-limited.</li><li>Safe checks only: no exploits and no password guessing.</li><li>Zero dependencies: the standard library and sqlite3; raw-socket features say they need sudo and fall back where they can.</li></ul>
</article></div>"""
            self.index(url, name, [Heading(2, x, x, slug(x)) for x in keys[k]], "the security track")
            self.write(url, self.layout(url, name, body, description=lead))
            cards.append(f"""<a class="card reveal" href="{k}.html"><div class="body"><div style="display:flex;justify-content:space-between;align-items:center"><h3><span class="g">{glyph}</span>{html.escape(name)}</h3><span class="chip{"" if done else " soon"}">{ver}</span></div><p>{Markdown().inline(lead)}</p><span class="more">{"What it does" if done else "What's planned"} <span class="arrow">→</span></span></div></a>""")
        body = f"""
<section class="page-hero"><canvas class="embers" data-density=".5" aria-hidden="true"></canvas>
  <div class="wrap"><span class="eyebrow">Capture, scanning, the firewall, logs and detection</span><h1><span class="glyphs">⛨</span> The security track</h1>
  <p class="lead">Tools for watching and defending your own networks, built on today's packet capture, ports, DNS and log workbenches. Each has a page here.</p></div></section>
<section class="band" style="padding-top:20px"><div class="wrap"><div class="grid">{"".join(cards)}</div>
<div class="prose" style="margin-top:40px"><h2 id="today">Already here</h2><p>The seventeen workbenches are on the <a href="../network.html">networking page</a>: IP, DNS and mail, email headers, sockets, ports, scanning, the firewall, logs, detection, network health and packet capture, all defensive and all with a command line that prints.</p></div></div></section>"""
        self.index("security/index.html", "The security track", where="features")
        self.write("security/index.html", self.layout("security/index.html", "The security track", body))

    # ------------------------------------------------------------------------------ docs
    def sidebar(self, url: str) -> str:
        parts = []
        for group, items in DOC_GROUPS:
            parts.append(f"<h4>{group}</h4>")
            for src, title in items:
                d = self.docs[src]
                cls = ' class="on"' if d.url == url else ""
                parts.append(f'<a href="{self.rel(url, d.url)}"{cls}>{html.escape(title)}</a>')
        tut = [d for d in self.docs.values() if d.group == "Tutorials"]
        if url.startswith("docs/tutorials/"):
            parts.append("<h4>Tutorials</h4>")
            for d in tut:
                cls = ' class="on"' if d.url == url else ""
                parts.append(f'<a href="{self.rel(url, d.url)}"{cls}>{html.escape(d.title)}</a>')
        return "".join(parts)

    @staticmethod
    def _toc(headings: list[Heading]) -> str:
        return "".join(f'<a class="lvl{h.level}" href="#{h.id}">{html.escape(h.text)}</a>'
                       for h in headings if h.level in (2, 3))

    def doc_page(self, doc: Doc) -> None:
        text = (ROOT / doc.src).read_text(encoding="utf-8")
        r = Markdown(self.linker(doc.src, doc.url))
        prose = r.render(text)
        if not doc.title:
            doc.title = _title(ROOT / doc.src)
        pager = ""
        if doc.group == "Tutorials":
            tut = [d for d in self.docs.values() if d.group == "Tutorials"]
            i = tut.index(doc)
            prev = f'<a href="{self.rel(doc.url, tut[i - 1].url)}"><small>← Previous</small>{html.escape(tut[i - 1].title)}</a>' if i else ""
            nxt = f'<a class="next" href="{self.rel(doc.url, tut[i + 1].url)}"><small>Next →</small>{html.escape(tut[i + 1].title)}</a>' if i + 1 < len(tut) else ""
            pager = f'<nav class="pager">{prev}{nxt}</nav>'
        toc = self._toc(r.headings)
        body = f"""
<div class="wrap doc">
  <aside class="side" aria-label="Documentation">{self.sidebar(doc.url)}</aside>
  <article class="prose">{prose}{pager}
    <p class="edit">This page is built from <a href="{GITHUB}/blob/main/{doc.src}" rel="noopener"><code>{doc.src}</code></a>. Improvements welcome.</p></article>
  <aside class="side toc" aria-label="On this page">{"<h4>On this page</h4>" + toc if toc else ""}</aside>
</div>"""
        self.index(doc.url, doc.title, r.headings, doc.group.lower() if doc.group != "Tutorials" else "tutorial")
        self.write(doc.url, self.layout(doc.url, doc.title, body, current="docs"))

    def docs_index(self) -> None:
        url = "docs/index.html"
        groups = []
        for group, items in DOC_GROUPS:
            cards = []
            for src, title in items:
                d = self.docs[src]
                first = _first_paragraph(ROOT / src)
                cards.append(f'<a class="card reveal" href="{self.rel(url, d.url)}"><div class="body"><h3>{html.escape(title)}</h3>'
                             f'<p>{html.escape(first)}</p><span class="more">Read <span class="arrow">→</span></span></div></a>')
            groups.append(f'<h2 class="brk" style="font:800 24px/1.2 var(--mono);margin:44px 0 18px">{group}</h2><div class="grid tight">{"".join(cards)}</div>')
        tut = [d for d in self.docs.values() if d.group == "Tutorials"]
        tcards = "".join(f'<a class="card reveal" href="{self.rel(url, d.url)}"><div class="body"><span class="chip">{d.src.split("/")[-1][:2]}</span>'
                         f'<h3>{html.escape(d.title)}</h3><p>{html.escape(_first_paragraph(ROOT / d.src, 150))}</p></div></a>' for d in tut)
        body = f"""
<section class="page-hero"><canvas class="embers" data-density=".45" aria-hidden="true"></canvas>
  <div class="wrap"><span class="eyebrow">Documentation</span><h1><span class="glyphs">&lt;</span> Learn hearthglyph <span class="glyphs">&gt;</span></h1>
  <p class="lead">Start with the ten-minute guide, build whole programs in the tutorials, and look things up in the cookbook, the reference and the API.</p>
  <div class="cta" style="justify-content:flex-start"><a class="btn primary" href="quickstart.html">Getting started <span class="arrow">→</span></a><a class="btn" href="../api.html">API reference</a></div></div></section>
<div class="wrap" style="padding-bottom:70px">{"".join(groups)}
<h2 class="brk" style="font:800 24px/1.2 var(--mono);margin:44px 0 18px">Tutorials</h2><div class="grid tight">{tcards}</div></div>"""
        self.index(url, "Documentation", where="docs")
        self.write(url, self.layout(url, "Documentation", body, current="docs"))

    # ------------------------------------------------------------------------------- API
    def api(self, doc: Doc) -> None:
        url = doc.url
        text = (ROOT / doc.src).read_text(encoding="utf-8")
        link = self.linker(doc.src, url)
        intro, *chunks = re.split(r"^(?=## )", text, flags=re.M)
        chunks = [c for c in chunks if not c.startswith("## Contents")]
        md = Markdown(link)
        sections, side = [], []
        head_html = md.render(intro)
        for chunk in chunks:
            first, _, rest = chunk.partition("\n")
            name = first[3:].strip()
            items = re.split(r"^(?=### )", rest, flags=re.M)
            lead, items = items[0], items[1:]
            sid = slug(name)
            md._ids[sid] = md._ids.get(sid, 0) + 1
            md.headings.append(Heading(2, name, html.escape(name), sid))
            module = re.search(r"`([\w.]+)`", lead)
            arts = []
            for it in items:
                iname = plain(it.split("\n", 1)[0][4:])
                arts.append(f'<article data-name="{html.escape(iname.lower(), quote=True)}">{md.render(it)}</article>')
            data = html.escape((name + " " + (module.group(1) if module else "")).lower(), quote=True)
            sections.append(f'<section data-name="{data}"><h2 id="{sid}">{html.escape(name)}<a class="anchor" href="#{sid}">#</a></h2>'
                            f'{md.render(lead)}{"".join(arts)}</section>')
            side.append(f'<a href="#{sid}" data-section="{sid}">{html.escape(name)}</a>')
        body = f"""
<div class="wrap doc wide api">
  <aside class="side" aria-label="API sections"><input class="filter" data-api-filter type="search" placeholder="Filter: a class, a function…" aria-label="Filter the API"><div data-api-count style="color:var(--muted);font-size:13px;margin:-4px 0 8px 2px"></div>{"".join(side)}</aside>
  <article class="prose">{head_html}{"".join(sections)}
    <p class="edit">Generated from the code's docstrings by <code>scripts/make_reference.py</code> (<a href="{GITHUB}/blob/main/docs/API.md" rel="noopener">docs/API.md</a>).</p></article>
</div>"""
        self.index(url, "API reference", [h for h in md.headings if h.level == 2] +
                   [h for h in md.headings if h.level == 3], "api")
        self.write(url, self.layout(url, "API reference", body, current="api",
                                    description="Every public class and function in hearthglyph."))

    # ------------------------------------------------------------------------------ play
    def play(self) -> None:
        url = "play.html"
        groups: dict[str, list[str]] = {}
        for d in DEMOS:
            groups.setdefault(d[4], []).append(
                f'<button class="demo" type="button" data-demo="{d[0]}" aria-pressed="false"><span class="g">{d[3]}</span>'
                f'<span>{html.escape(d[2])}<small>{html.escape(d[5])}</small></span></button>')
        side = "".join(f"<h4>{g}</h4>{''.join(b)}" for g, b in groups.items())
        cfg = {"demos": [{"id": d[0], "target": d[1], "label": d[2], "keys": d[6]} for d in DEMOS],
               "pyodide": PYODIDE, "wheel": self.stamped(WHEEL) if self.wheel else None, "version": self.version,
               "bridge": self.stamped("play/bridge.py"),
               "examples": [{"label": n, "code": c} for n, c in EXAMPLES], "cols": 100, "rows": 30}
        cfg_json = json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/")
        body = f"""
<section class="page-hero" style="padding-bottom:6px"><canvas class="embers" data-density=".4" aria-hidden="true"></canvas>
  <div class="wrap"><span class="eyebrow">No install needed</span><h1><span class="glyphs">▶</span> Play</h1>
  <p class="lead">The real hearthglyph, running in Python compiled to WebAssembly and drawn into this page. Pick something, click the terminal, and use the keys. The first start loads Python (about 10&nbsp;MB, kept by your browser after that).</p></div></section>
<div class="wrap play">
  <aside class="demos" aria-label="Demos">{side}</aside>
  <div>
    <div class="term-shell">
      <div class="term-bar"><i></i><i></i><i></i><span class="title" id="term-title">hearthglyph</span>
        <span class="tools"><button class="btn small ghost" type="button" id="restart" title="Start it again">↻ Restart</button><button class="btn small ghost" type="button" id="fullscreen" title="Full screen">⛶</button></span></div>
      <div class="loadbar"><i></i></div>
      <pre class="term" id="term" tabindex="0" aria-label="Terminal: click here, then type" aria-live="off"></pre>
      <div class="term-status"><span id="term-status">ready</span><span id="term-info"></span></div>
    </div>
    <pre class="err" id="term-error" hidden></pre>
    <div class="help-keys"></div>
    <div class="coder" aria-label="Your code">
      <div class="row" style="margin:0 0 10px"><label for="examples" style="color:var(--muted)">Start from</label><select id="examples"></select></div>
      <textarea id="code" spellcheck="false" aria-label="Your Python code"></textarea>
      <div class="row"><button class="btn primary" type="button" id="run-code">▶ Run</button><span style="color:var(--muted);font-size:14px">or <kbd>ctrl</kbd>+<kbd>enter</kbd> · end with <code>App(YourScene()).run()</code> · the <a href="docs/tutorials/index.html">tutorials</a> have more to try</span></div>
    </div>
    <div class="prose" style="margin-top:26px"><h2 id="how">How this works</h2>
      <p>This page loads <a href="https://pyodide.org" rel="noopener">Pyodide</a>, then installs the same hearthglyph wheel you'd get from <code>pip</code>. Each app runs headless (<code>App(scene, headless=(100, 30))</code>, as in the tests); every frame, the screen's cells are turned into HTML, and your keys and clicks go back in as events. A few things a browser can't do: no sound, no network tools, no background threads, and the pixel art uses half blocks (the browser's fonts have no octants).</p></div>
  </div>
</div>
<script>window.HG_PLAY = {cfg_json};</script>"""
        self.index(url, "Play in your browser", where="play")
        self.write(url, self.layout(url, "Play in your browser", body, current="play", scripts=("assets/play.js",),
                                    description="Run hearthglyph's games, workshops and tools in your browser."))

    def not_found(self) -> None:
        body = """<section class="notfound wrap"><canvas class="embers" style="position:fixed;inset:0;width:100%;height:100%;pointer-events:none" aria-hidden="true"></canvas>
<h1 class="glyphs">&lt; 404 &gt;</h1><p class="lead" style="margin:16px auto 26px">This page went out like an ember. Try the search above, or start again.</p>
<div class="cta"><a class="btn primary" href="index.html">Home</a><a class="btn" href="docs/index.html">Docs</a></div></section>"""
        # 404.html is served from any path, so it links from the site's root.
        page = self.layout("404.html", "Not found", body).replace('data-root=""', f'data-root="{SITE_URL}"')
        page = re.sub(r'(href|src)="(?!https?:|#|data:)([^"]+)"', lambda m: f'{m.group(1)}="{SITE_URL}{m.group(2)}"', page)
        self.write("404.html", page)


# ==================================================================================== helpers
def _demo(i: str):
    return next((d for d in DEMOS if d[0] == i), None)


def _version() -> str:
    m = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else "?"


def _title(path: Path) -> str:
    for line in path.read_text(encoding="utf-8").split("\n"):
        if line.startswith("# "):
            return plain(line[2:]).strip()
    return path.stem


def _first_paragraph(path: Path, limit: int = 170) -> str:
    text = path.read_text(encoding="utf-8")
    for block in re.split(r"\n\s*\n", text):
        b = block.strip()
        if not b or b[0] in "#!<|-*>[" or b.startswith(("```", "**You'll build", "|")):
            continue
        t = re.sub(r"\s+", " ", plain(b))
        return t if len(t) <= limit else t[:limit].rsplit(" ", 1)[0] + "…"
    return ""


def _taste() -> tuple[str, str, str]:
    app = EXAMPLES[0][1].rstrip().replace("      # press + and - in the terminal", "")
    script = '''from hearthglyph.term.tools import choose, confirm, print_table, prompt, track

name = prompt("Name your fire")
wood = choose("Wood", ["oak", "ash", "birch"])
if confirm(f"Light {name} with {wood}?"):
    for _ in track(range(30), label="kindling"):
        ...
print_table([{"fire": name, "wood": wood, "lit": True}])'''
    game = '''pip install hearthglyph
hearthglyph new my-delve --template roguelike   # a roguelike made of three files
cd my-delve
python game.py               # play it
python game.py --monsters    # the monster editor, with the odds of each fight
pytest                       # its tests: every floor can be crossed'''
    return app, script, game


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build hearthglyph's website from the repo")
    ap.add_argument("--out", default=str(ROOT / "_site"), help="where to write it (replaced)")
    ap.add_argument("--wheel", help="a built wheel for the play page to load (else it loads from PyPI)")
    args = ap.parse_args(argv)
    wheel = None
    if args.wheel:
        found = sorted(Path().glob(args.wheel)) if any(ch in args.wheel for ch in "*?[") else [Path(args.wheel)]
        if not found or not found[-1].exists():
            ap.error(f"no wheel at {args.wheel}")
        wheel = found[-1]
    site = Site(Path(args.out), wheel)
    site.build()
    for src, url in sorted(set(site.missing)):
        print(f"warning: {src}: link to {url} goes nowhere", file=sys.stderr)
    pages = len(list(Path(args.out).rglob("*.html")))
    print(f"built {pages} pages into {args.out}" + (f" (play page loads {wheel.name})" if wheel else " (play page loads from PyPI)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
