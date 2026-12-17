"""The adventure editor: ``hearthglyph mapedit FOLDER`` on an adventure folder.

It's the map editor, editing one area of the adventure at a time, with the adventure around it:

* the areas, listed in the sidebar: ``[`` and ``]`` (or ``ctrl+o``) switch area, offering to
  save first; ``ctrl+n`` makes a new area (a map file in the folder);
* exits, marked on the map (``»``, or ``›`` for one way): among things, ``o`` makes one on the
  square under the cursor (offering to turn it into stairs first), going to a stairs or cave in
  any area, and ``x`` removes it;
* the adventure's title, intro, start, money, currency and goal, from the command palette;
* the whole adventure's problems in the sidebar, as ``hearthglyph play`` would report them;
* ``ctrl+s`` saves the area's map and ``adventure.json`` together, and ``F5`` plays the whole
  adventure from the cursor, unsaved changes included.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

from ..errors import CorruptSaveError, HearthglyphException, HearthValueError, StorageError
from ..term import App, Command, Key, Style, Surface, alert, ask_text, confirm, open_palette
from ..term.store import atomic_write
from ..term.theme import current as theme
from ..term.width import truncate
from . import maps
from .adventure import EXIT_TILES, FILE, _area_data, build_world, check_adventure, find, setup_party
from .editor import MapEditor, _required, _size, blank_map

__all__ = ["AdventureEditor", "run"]

EXIT_LOOK = {False: ("»", "bold #7ad8ff on #1c2a36"), True: ("›", "bold #7ad8ff on #1c2a36")}


def _area_name(text: str) -> str:
    name = text.strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise HearthValueError("lower-case letters, digits and _, starting with a letter (like crypt or crypt_2)")
    return name


def _square(text: str) -> tuple[int, int]:
    try:
        x, y = (int(v) for v in text.replace(",", " ").split())
    except ValueError:
        raise HearthValueError("type a square as x,y (like 4,7)") from None
    return x, y


class AdventureEditor(MapEditor):
    """Edit an adventure folder, one area at a time (``area`` picks the first; else its start)."""

    def __init__(self, folder: "str | Path", area: str | None = None):
        self.folder = find(folder).parent.resolve()
        self.story: dict[str, Any] = {}
        self.story_dirty = False
        self.area = ""
        self.adventure_problems: list[str] = []
        super().__init__(data=blank_map())
        try:
            self.story = self._read_story()
        except HearthglyphException as e:
            self.open_error = e.describe()
            self.story = {}
            return
        from .library import remember
        remember(self.folder)
        self._use_content()
        areas = list(self.story.get("areas") or {})
        first = area if area in areas else self.story.get("start") if self.story.get("start") in areas else \
            (areas[0] if areas else None)
        if first is not None:
            self._load_area(first, quiet=True)
        self._check()

    # ------------------------------------------------------------ the adventure
    def _use_content(self) -> None:
        """The adventure's own items, monsters, quests and encounters, so its maps can use them
        (left out while they have problems: F6 lists those)."""
        from .content import content_problems, register_content
        data = {**self.story, "_dir": str(self.folder)}
        if not [p for p in content_problems(data) if p.startswith("error")]:
            try:
                register_content(data)
            except HearthglyphException:
                pass

    def edit_content(self, section: str) -> None:
        """Write the adventure's own ``section`` (items, monsters, quests, shops or encounters)
        as JSON, with problems listed as you type; kept in adventure.json when saved."""
        from .content import content_problems
        from .talkedit import ConversationEditor
        start = self.story.get(section) or {}

        def check(v: Any) -> list[str]:
            return content_problems({**self.story, "_dir": str(self.folder), section: v})

        def keep(v: Any) -> None:
            def put(story: dict) -> None:
                if v:
                    story[section] = v
                else:
                    story.pop(section, None)
            self._change_story(section, put)
            self._use_content()
            self._check()
            self.app.toast(f"{section.capitalize()} kept", "good", 1.5)
        title = self.story.get("title") or "The adventure"
        self.app.push(ConversationEditor(title, start, keep, check, title=section, tryable=False))

    def _read_story(self) -> dict[str, Any]:
        path = self.folder / FILE
        try:
            data = json.loads(path.read_text("utf-8"))
        except OSError as e:
            raise StorageError(f"couldn't read {path}", cause=e, path=str(path)) from e
        except ValueError as e:
            raise CorruptSaveError(f"{FILE} isn't valid JSON", cause=e, path=str(path)) from e
        if not isinstance(data, dict) or data.get("format") != "hearthglyph-adventure":
            raise CorruptSaveError(f"{self.folder.name} isn't a hearthglyph adventure",
                                   hint='its adventure.json needs "format": "hearthglyph-adventure"')
        data.setdefault("areas", {})
        data.setdefault("exits", [])
        return data

    def _story_with(self, current: bool = True) -> dict[str, Any]:
        """The adventure as data, with this area's map as it is in the editor (unsaved changes too)."""
        story = copy.deepcopy(self.story)
        story["_dir"] = str(self.folder)
        if current and self.area in story.get("areas", {}):
            m = self.data()
            src = story["areas"][self.area]
            m["_dir"] = str((self.folder / src).parent) if isinstance(src, str) else str(self.folder)
            story["areas"][self.area] = m
        return story

    def _set_story(self, new: dict[str, Any], label: str) -> None:
        old = copy.deepcopy(self.story)
        new = copy.deepcopy(new)

        def put(v):
            self.story = copy.deepcopy(v)
            self.story_dirty = True
            self._dirty_check = True
        self.grid.history.do(label, lambda: put(new), lambda: put(old))

    def _change_story(self, label: str, fn) -> None:
        new = copy.deepcopy(self.story)
        fn(new)
        if new != self.story:
            self._set_story(new, label)

    @property
    def dirty(self) -> bool:
        return self.grid.history.dirty or self.story_dirty

    def known_sprites(self) -> dict[str, Any]:
        story = getattr(self, "story", None) or {}
        shared = {k: (str(self.folder / v) if isinstance(v, str) else v) for k, v in (story.get("sprites") or {}).items()}
        return {**shared, **self.sprites}

    def _check(self) -> None:
        story = self._story_with()
        own = self.data()
        own["sprites"] = {**{k: (str(self.folder / v) if isinstance(v, str) else v)
                             for k, v in (self.story.get("sprites") or {}).items()}, **(own.get("sprites") or {})}
        here = (story.get("areas") or {}).get(self.area)
        own["_dir"] = here.get("_dir") if isinstance(here, dict) else str(self.folder)
        self.problems = maps.check(own)
        self.adventure_problems = [p for p in check_adventure(story) if not p.startswith(f"error: area {self.area!r}")]
        self._dirty_check = False

    # ------------------------------------------------------------ areas
    def _load_area(self, name: str, quiet: bool = False) -> None:
        src = self.story["areas"][name]
        try:
            data = _area_data({**self.story, "_dir": str(self.folder)}, name)
        except HearthglyphException as e:
            if quiet or not getattr(self, "app", None):
                self.open_error = f"{name}: {e.describe()}"
            else:
                alert(self.app, "Couldn't open", f"{name}: {e.describe()}")
            return
        raw = (self._raw_map(src) or {}) if isinstance(src, str) else src
        data["sprites"] = dict(raw.get("sprites") or {})     # only its own: the shared ones stay in adventure.json
        data["key"] = raw.get("key", name)
        data.pop("_dir", None)
        self.area = name
        self._use(data, self.folder / src if isinstance(src, str) else None)

    def _raw_map(self, src: str) -> dict | None:
        try:
            got = json.loads((self.folder / src).read_text("utf-8"))
        except (OSError, ValueError):
            return None
        return got if isinstance(got, dict) else None

    def areas(self) -> list[str]:
        return list(self.story.get("areas") or {})

    def switch_area(self, name: str) -> None:
        """Edit another area (offering to save this one first)."""
        if name == self.area or name not in self.areas():
            return
        if self.grid.history.dirty:
            confirm(self.app, "Unsaved changes", f"Save your changes before going to {name}?",
                    lambda: self.save(then=lambda: self._load_area(name)), yes="Save and go", no="Stay here")
        else:
            self._load_area(name)

    def step_area(self, d: int) -> None:
        names = self.areas()
        if self.area in names and len(names) > 1:
            self.switch_area(names[(names.index(self.area) + d) % len(names)])

    def choose_area(self) -> None:
        open_palette(self.app, [Command(n, (lambda n=n: self.switch_area(n)), group="Area",
                                        hint=("here · " if n == self.area else "") +
                                        (self.story["areas"][n] if isinstance(self.story["areas"][n], str)
                                         else "written in"))
                                for n in self.areas()]
                     + [Command("New area…", self.new_area, group="Area")], placeholder="Go to an area…")

    def new_area(self) -> None:
        """Make a new area: a blank map file in the folder, added to the adventure."""
        def named(text):
            name = _area_name(text)
            if name in self.areas():
                raise HearthValueError(f"there's already an area called {name}")
            if (self.folder / f"{name}.json").exists():
                raise HearthValueError(f"{name}.json is already in the folder")
            return name

        def make(text):
            name = named(text)

            def sized(size_text):
                w, h = _size(size_text)
                data = blank_map(w, h, name, name.replace("_", " ").title())
                try:
                    maps.save_map(self.folder / f"{name}.json", data)
                except HearthglyphException as e:
                    alert(self.app, "Couldn't make it", e.describe())
                    return
                self.story["areas"][name] = f"{name}.json"
                self._save_story()
                self.app.toast(f"Added {name} ({name}.json): o makes an exit to it", "good", 3)
                self.switch_area(name)
            ask_text(self.app, f"New area: {name}", "Size (width x height)", sized, value="48x17", validate=_size)
        ask_text(self.app, "New area", "Its name (lower-case, like crypt)", make, validate=named)

    # ------------------------------------------------------------ exits
    def exits_here(self, x: int | None = None, y: int | None = None) -> list[tuple[int, dict, str]]:
        """Exits with an end on this square: (index, exit, "from" or "to")."""
        x = self.grid.x if x is None else x
        y = self.grid.y if y is None else y
        out = []
        for i, ex in enumerate(self.story.get("exits") or []):
            for end in ("from", "to"):
                e = ex.get(end) if isinstance(ex, dict) else None
                if isinstance(e, list) and len(e) == 3 and e[0] == self.area and (e[1], e[2]) == (x, y):
                    if end == "to" and ex.get("one_way"):
                        continue                      # you only arrive here; it doesn't lead anywhere
                    out.append((i, ex, end))
        return out

    def _exit_squares(self, area: str) -> list[tuple[int, int, str]]:
        """The stairs and caves in an area: where an exit there can arrive."""
        if area == self.area:
            rows = self.grid.rows()
            return [(x, y, k) for y, r in enumerate(rows) for x, k in enumerate(r) if k in EXIT_TILES]
        try:
            m = _area_data({**self.story, "_dir": str(self.folder)}, area)
        except HearthglyphException:
            return []
        legend = m["legend"]
        return [(x, y, legend[ch]) for y, r in enumerate(m["rows"]) for x, ch in enumerate(r)
                if legend.get(ch) in EXIT_TILES]

    def place_exit(self) -> None:
        """Make an exit on the square under the cursor."""
        x, y = self.grid.x, self.grid.y
        if self.exits_here():
            self.app.toast("There's an exit here already (x removes it)", "warn", 2)
            return
        if self.grid.cells[y][x] not in EXIT_TILES:
            confirm(self.app, "Exits go on stairs or a cave", "Put stairs down here, and make it an exit?",
                    lambda: (self.grid.set(x, y, "stairs_down"), self._choose_target(x, y)), yes="Stairs it is",
                    no="Not here")
            return
        self._choose_target(x, y)

    def _choose_target(self, x: int, y: int) -> None:
        def arrive(area: str) -> None:
            used = {(e[0], e[1], e[2]) for ex in self.story.get("exits") or [] for e in (ex.get("from"), ex.get("to"))
                    if isinstance(e, list) and len(e) == 3}
            spots = [(sx, sy, k) for sx, sy, k in self._exit_squares(area) if (area, sx, sy) != (self.area, x, y)]
            cmds = [Command(f"{k.replace('_', ' ')} at {sx},{sy}", (lambda sx=sx, sy=sy: self.add_exit(
                (x, y), area, (sx, sy))), group="Arrive at", hint="has an exit" if (area, sx, sy) in used else "")
                    for sx, sy, k in spots]
            cmds.append(Command("Somewhere else (one way)…", lambda: ask_text(
                self.app, f"Arrive in {area}", "The square, x,y (you can't come back this way)",
                lambda t: self.add_exit((x, y), area, _square(t), one_way=True), validate=_square), group="Arrive at"))
            open_palette(self.app, cmds, placeholder=f"Where in {area}?")
        open_palette(self.app, [Command(n, (lambda n=n: arrive(n)), group="Leads to",
                                        hint="this area" if n == self.area else "") for n in self.areas()],
                     placeholder="Where does it lead?")

    def add_exit(self, here: tuple[int, int], area: str, there: tuple[int, int], one_way: bool = False) -> None:
        """Join this area's square ``here`` to ``area``'s square ``there``."""
        ex = {"from": [self.area, *here], "to": [area, *there]}
        if one_way:
            ex["one_way"] = True
        self._change_story(f"exit to {area}", lambda s: s.setdefault("exits", []).append(ex))
        self.app.toast(f"Exit: {self.area} {here[0]},{here[1]} → {area} {there[0]},{there[1]}"
                       + (" (one way)" if one_way else ""), "good", 2.5)

    def remove_exit(self) -> bool:
        found = self.exits_here()
        if not found:
            return False
        i = found[0][0]
        self._change_story("remove exit", lambda s: s["exits"].pop(i))
        return True

    def toggle_one_way(self) -> None:
        found = [f for f in self.exits_here() if f[2] == "from"]
        if not found:
            self.app.toast("No exit starts here", "warn", 2)
            return
        i = found[0][0]

        def flip(s):
            ex = s["exits"][i]
            if ex.get("one_way"):
                ex.pop("one_way")
            else:
                ex["one_way"] = True
        self._change_story("one way" if not found[0][1].get("one_way") else "both ways", flip)

    def remove_thing(self) -> bool:
        return self.remove_exit() or super().remove_thing()

    # ------------------------------------------------------------ the adventure's details
    def ask_title(self) -> None:
        ask_text(self.app, "Title", "The adventure's name", lambda t: self._change_story(
            "title", lambda s: s.update(title=t.strip())), value=self.story.get("title", ""), validate=_required)

    def ask_intro(self) -> None:
        ask_text(self.app, "Intro", "Shown when a new game starts (empty for none)", lambda t: self._change_story(
            "intro", lambda s: s.update(intro=t.strip())), value=self.story.get("intro", ""))

    def start_here(self) -> None:
        self._change_story("start", lambda s: s.update(start=self.area))
        self.app.toast(f"New games start in {self.area}, at its start (@)", "good", 2)

    def ask_money(self) -> None:
        def money(text):
            try:
                n = int(text.strip())
            except ValueError:
                raise HearthValueError("a whole number") from None
            if n < 0:
                raise HearthValueError("0 or more")
            return n
        ask_text(self.app, "Money", "What the party starts with", lambda t: self._change_story(
            "money", lambda s: s.update(money=money(t))), value=str(self.story.get("money", 60)), validate=money)

    def ask_currency(self) -> None:
        def parse(text):
            parts = [p.strip() for p in text.split(",")]
            if not parts[0]:
                raise HearthValueError("name it, like: pennies, penny, ¢")
            cur = {"name": parts[0]}
            if len(parts) > 1 and parts[1]:
                cur["one"] = parts[1]
            if len(parts) > 2 and parts[2]:
                cur["symbol"] = parts[2][:2]
            return cur
        c = self.story.get("currency") or {}
        ask_text(self.app, "Currency", "name, the word for one, a symbol (like: pennies, penny, ¢)",
                 lambda t: self._change_story("currency", lambda s: s.update(currency=parse(t))),
                 value=", ".join(x for x in (c.get("name", ""), c.get("one", ""), c.get("symbol", "")) if x),
                 validate=parse)

    def choose_goal(self) -> None:
        foes = []
        for name in self.areas():
            things = self.things if name == self.area else self._things_of(name)
            foes += [(t["name"], name) for t in things if t.get("type") == "elite" and t.get("name")]

        def set_goal(foe):
            self._change_story("goal", lambda s: s.update(goal={"defeat": foe}) if foe else s.pop("goal", None))
        cmds = [Command(foe, (lambda f=foe: set_goal(f)), group="Defeat", hint=f"in {area}") for foe, area in foes]
        cmds.append(Command("No goal (play for its own sake)", lambda: set_goal(None), group="Defeat"))
        if not foes:
            self.app.toast("Place a named foe (e, among things) to make a goal", "info", 3)
        open_palette(self.app, cmds, placeholder="Defeating whom wins?")

    def _things_of(self, area: str) -> list[dict]:
        try:
            return _area_data({**self.story, "_dir": str(self.folder)}, area)["things"]
        except HearthglyphException:
            return []

    def show_adventure_problems(self) -> None:
        self._check()
        probs = self.adventure_problems + [f"error: {self.area}: " + p[7:] if p.startswith("error:")
                                           else f"warning: {self.area}: " + p[9:] for p in self.problems]
        if not probs:
            alert(self.app, "Check", "No problems: it's ready to play.")
            return
        alert(self.app, "Check", "\n".join("• " + p.replace("error: ", "✖ ").replace("warning: ", "⚠ ")
                                           for p in probs[:14]) + (f"\n… and {len(probs) - 14} more"
                                                                   if len(probs) > 14 else ""))

    # ------------------------------------------------------------ saving and playing
    def _save_story(self) -> None:
        story = {k: v for k, v in self.story.items() if not k.startswith("_")}
        atomic_write(self.folder / FILE, json.dumps(story, indent=1, ensure_ascii=False) + "\n")
        self.story_dirty = False

    def save(self, then=None) -> None:
        """Save the area's map and adventure.json."""
        def after_map():
            try:
                self._save_story()
            except HearthglyphException as e:
                alert(self.app, "adventure.json not saved", e.describe())
                return
            if then:
                then()
        src = (self.story.get("areas") or {}).get(self.area)
        if isinstance(src, dict):                     # a map written into adventure.json
            self._check()
            data = {k: v for k, v in self.data().items() if not k.startswith("_")}
            self.story["areas"][self.area] = data
            self.grid.history.mark_saved()
            after_map()
            self.app.toast(f"Saved {FILE}", "good", 2)
            return
        super().save(after_map)

    def playtest(self) -> None:
        """Play the whole adventure from the cursor (or this area's start), unsaved changes too. Saves are off."""
        story = self._story_with()
        errors = [p[7:] for p in check_adventure(story) if p.startswith("error:")]
        if errors:
            alert(self.app, "Can't play yet", "Fix these first:\n\n" + "\n".join(f"• {e}" for e in errors[:12]))
            return
        from .ui import Adventure, ExploreScene
        from .geometry import Vec
        adv = Adventure(7)
        adv.world = build_world(story)
        adv.story, adv.source = story, None
        adv.original_entities = {k: list(a.entities) for k, a in adv.world.areas.items()}
        setup_party(adv.party, story)
        here = Vec(self.grid.x, self.grid.y)
        area = adv.world.areas[self.area]
        ok = area.map.in_bounds(*here) and area.map[here].walkable and area.entity_at(here, True) is None
        adv.area_key, adv.pos = self.area, here if ok else Vec(*self.start)
        adv.respawn = (adv.area_key, adv.pos)
        if area.dark:
            adv.party.add("lantern")
        self.app.push(ExploreScene(adv, prefs={"pixel_map": True, "autosave": False}), transition="fade",
                      duration=0.3)
        self.app.toast("Playtest: esc → Quit to title comes back here", "info", 3)

    def quit(self) -> None:
        self._unless_dirty(lambda: self.app.pop(self))

    def _unless_dirty(self, action) -> None:
        if self.dirty:
            confirm(self.app, "Unsaved changes", "Discard the changes to this adventure?", action, yes="Discard",
                    no="Keep editing")
        else:
            action()

    # ------------------------------------------------------------ input
    def commands(self) -> list[Command]:
        base = [c for c in super().commands() if c.group not in ("Examples",) and c.label not in ("Open…", "New map…")]
        here = self.exits_here()
        own = [
            Command("Go to an area…", self.choose_area, key="ctrl+o", group="Areas"),
            Command("Next area", lambda: self.step_area(1), key="]", group="Areas"),
            Command("Previous area", lambda: self.step_area(-1), key="[", group="Areas"),
            Command("New area…", self.new_area, key="ctrl+n", group="Areas"),
            Command("Make an exit here", self.place_exit, key="o", group="Exits", hint="among things"),
            Command("Remove the exit here", self.remove_exit, group="Exits", enabled=bool(here)),
            Command("One way / both ways", self.toggle_one_way, group="Exits", enabled=bool(here)),
            Command("Title…", self.ask_title, group="Adventure", hint=self.story.get("title", "")),
            Command("Intro…", self.ask_intro, group="Adventure"),
            Command("Start in this area", self.start_here, group="Adventure", hint=f"now: {self.story.get('start')}"),
            Command("Starting money…", self.ask_money, group="Adventure"),
            Command("Currency…", self.ask_currency, group="Adventure"),
            Command("Goal…", self.choose_goal, group="Adventure",
                    hint=((self.story.get("goal") or {}).get("defeat") or "none")),
            Command("Check the adventure", self.show_adventure_problems, key="f6", group="Test"),
        ] + [Command(f"The adventure's {label}…", (lambda sec=sec: self.edit_content(sec)), group="Adventure",
                     hint=f"{len(self.story.get(sec) or {})} so far")
             for sec, label in (("statuses", "statuses"), ("abilities", "abilities"), ("items", "items"),
                                ("monsters", "monsters"), ("quests", "quests"),
                                ("shops", "shops"), ("encounters", "encounter tables"))]
        return own + base

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            k = str(ev)
            acts = {"ctrl+o": self.choose_area, "ctrl+n": self.new_area, "]": lambda: self.step_area(1),
                    "[": lambda: self.step_area(-1), "f6": self.show_adventure_problems}
            if k in acts:
                acts[k]()
                return True
            if self.mode == "things" and k == "o":
                self.place_exit()
                return True
        return super().handle(ev)

    # ------------------------------------------------------------ drawing
    def _overlay(self, x: int, y: int):
        if (x, y) != (self.start.x, self.start.y):
            for _, ex, end in self.exits_here(x, y):
                ch, st = EXIT_LOOK[bool(ex.get("one_way"))]
                return ch, Style.parse(st)
        return super()._overlay(x, y)

    def _sidebar(self, b: Surface) -> None:
        th = theme()
        y = 0
        b.text(0, y, truncate(self.story.get("title") or "(untitled)", b.width), th.title)
        y += 1
        x = 0
        for n in self.areas():
            label = f"[{n}]" if n == self.area else n
            if x + len(label) > b.width:
                y += 1
                x = 0
            b.text(x, y, label, th.accent if n == self.area else th.muted)
            x += len(label) + 1
        y += 1
        b.text(0, y, truncate("[ ] area · o exit · F6 check", b.width), th.muted)
        y += 1
        for _, ex, end in self.exits_here():
            other = ex["to"] if end == "from" else ex["from"]
            arrow = "→" if end == "from" else "←"
            b.text(0, y, truncate(f"exit {arrow} {other[0]} {other[1]},{other[2]}"
                                  + (" (one way)" if ex.get("one_way") else ""), b.width), th.accent)
            y += 1
        errors = [p[7:] for p in self.adventure_problems if p.startswith("error:")]
        warns = [p[9:] for p in self.adventure_problems if p.startswith("warning:")]
        for msg, st, mark in [(e, th.bad, "✖ ") for e in errors[:3]] + [(w, th.warn, "⚠ ") for w in warns[:2]]:
            b.text(0, y, truncate(mark + msg, b.width), st)
            y += 1
        y += 1
        if y < b.height - 4:
            super()._sidebar(b.sub(0, y, b.width, b.height - y))


def run(folder: "str | Path", **kw) -> None:
    """Open the adventure editor in the terminal."""
    App(AdventureEditor(folder), title="hearthglyph adventure editor", **kw).run()
