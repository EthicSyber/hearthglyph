"""The Ashen Deep map editor: ``hearthglyph mapedit [FILE.json]``.

Paint tiles, place chests, monsters, named foes, people and signs, check the map, save it as a
map file (:mod:`hearthglyph.realm.maps`) and play it straight away with F5. It's built from the
toolkit's own pieces: :class:`~hearthglyph.term.GridEditor`, the command palette, the file picker,
text prompts, :class:`~hearthglyph.term.History` and safe saving.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..errors import HearthglyphException, HearthValueError
from ..term import (App, Command, GridEditor, Key, Rect, Scene, Style, Surface, alert, ask_text, confirm,
                    key_hints, open_palette, panel, pick_file, current_theme as theme)
from ..term.chrome import Chrome
from ..term.keys import Mouse
from ..term.widgets.grid import PAINT_KEYS
from ..term.width import truncate
from . import art, maps
from .geometry import Vec
from .rpg import ITEMS
from .tiles import TILES

SIDEBAR = 32
THING_LOOK = {"chest": ("■", "#d8a040"), "npc": ("☺", "#ffd27a"), "sign": ("¶", "#e8d6a8"), "prop": ("◆", "#c8a060")}
BRUSH_ORDER = ["wall", "floor", "door", "locked", "stairs_up", "stairs_down", "water", "shallows", "bridge",
               "lava", "rubble", "brazier", "campfire", "sign", "cracked", "sealed", "grass", "path", "tree", "pine",
               "rock", "sand", "tall_grass", "flowers", "bog", "reeds", "dead_tree", "ash", "graveyard", "grave",
               "chapel_floor", "ruin", "mountain", "cave", "house", "roof", "window", "fence", "crops", "anvil",
               "well", "door_open", "ember_vent", "void"]


def blank_map(width: int = 48, height: int = 17, key: str = "untitled", name: str = "Untitled") -> dict[str, Any]:
    """A walled room with stairs back up in the corner."""
    rows = ["#" * width] + ["#" + "." * (width - 2) + "#" for _ in range(height - 2)] + ["#" * width]
    rows[1] = "#<" + rows[1][2:]
    return {"format": maps.FORMAT, "version": maps.VERSION, "key": key, "name": name, "kind": "dungeon",
            "dark": False, "tier": "deep1", "legend": {"#": "wall", ".": "floor", "<": "stairs_up"},
            "rows": rows, "start": [1, 1], "things": []}


def _size(text: str) -> tuple[int, int]:
    try:
        w, h = (int(v) for v in text.lower().replace(" ", "").split("x"))
    except ValueError:
        raise HearthValueError("type a size like 48x17") from None
    if not (4 <= w <= 400 and 4 <= h <= 200):
        raise HearthValueError("maps are 4×4 to 400×200")
    return w, h


_EXAMPLES: list[tuple[str, str]] = []


def _example_areas() -> list[tuple[str, str]]:
    """The Ashen Deep's areas that can be imported, as ``(key, name)`` (worked out once: making
    the world takes a while, and the menus ask for the commands each time they're drawn)."""
    if not _EXAMPLES:
        from .world import ashen_deep
        _EXAMPLES.extend((key, a.name) for key, a in ashen_deep(7).areas.items() if key not in ("vault", "mine"))
    return list(_EXAMPLES)


class MapEditor(Scene):
    """Edit one map. ``path`` is opened if given (a new map otherwise)."""
    mouse_moves = True                         # the toolbar's tooltips follow the mouse

    def __init__(self, path: "str | Path | None" = None, data: dict[str, Any] | None = None):
        self.path: Path | None = None
        self._dirty_check = False
        self.open_error: str | None = None
        self.mode = "tiles"
        self.problems: list[str] = []
        self.grid = GridEditor(1, 1, "floor", render=self._render, on_change=self._changed,
                               on_cursor=lambda x, y: None)
        self.grid.focused = True
        self.grid.overlay = self._overlay
        self.grid.brush = "wall"
        self.chrome = Chrome(self.commands, order=["File", "Edit", "Tiles", "Things", "People", "Map", "Test"],
                             tools=[("Open", "⌂"), ("Save", "↓"), "|", ("Undo", "↶"), ("Redo", "↷"), "|",
                                    ("Choose a tile", "▦"), ("Switch tiles", "⇄"), "|", ("Play it", "▶"),
                                    ("Check for problems", "✓")],
                             context=self._context)
        self.meta: dict[str, Any] = {}
        self.things: list[dict[str, Any]] = []
        self.sprites: dict[str, Any] = {}          # the map's own sprites: name → file path or sprite data
        self.tiles: dict[str, Any] = {}            # the map's own tiles: name → what they are
        self.dialogues: dict[str, Any] = {}        # the map's named conversations
        self.events: list[Any] = []                # what happens where (realm.events)
        self.tile_keys: dict[str, str] = {}        # their names → their keys in TILES (what the grid holds)
        self.clock = 0.0
        if path is not None:
            self.open(Path(path), quiet=True)
        else:
            self._use(data or blank_map())

    # ------------------------------------------------------------ data
    def _use(self, data: dict[str, Any], path: Path | None = None) -> None:
        legend, rows = data["legend"], data["rows"]
        self.tiles = dict(data.get("tiles") or {})
        self.dialogues = dict(data.get("dialogues") or {})
        self.events = list(data.get("events") or [])
        self.sprites = dict(data.get("sprites") or {})
        self.path = path
        self.meta = {k: data.get(k) for k in ("key", "name", "kind", "dark", "tier")}
        self._register_tiles()
        keys = self.tile_keys
        self.grid.load([[keys.get(legend[ch], legend[ch]) for ch in r] for r in rows])
        self.start = Vec(*data.get("start", [1, 1]))
        self.things = [dict(t) for t in data.get("things", [])]
        self.grid.move_to(self.start.x, self.start.y)
        self.grid.history.mark_saved()
        self._check()

    def data(self) -> dict[str, Any]:
        """The map as map-file data."""
        names = {k: name for name, k in self.tile_keys.items()}
        rows_keys = [[names.get(k, k) for k in r] for r in self.grid.rows()]
        legend = maps.legend_for({k for r in rows_keys for k in r})
        char = {k: ch for ch, k in legend.items()}
        out = {"format": maps.FORMAT, "version": maps.VERSION, **self.meta, "legend": legend,
               "rows": ["".join(char[k] for k in r) for r in rows_keys], "start": [self.start.x, self.start.y],
               "things": [dict(t) for t in self.things]}
        if self.sprites:
            out["sprites"] = dict(self.sprites)
        if self.tiles:
            out["tiles"] = dict(self.tiles)
        if self.dialogues:
            out["dialogues"] = dict(self.dialogues)
        if self.events:
            out["events"] = list(self.events)
        if self.path is not None:
            out["_dir"] = str(self.path.parent)     # sprite files are found from here (never saved)
        return out

    def _changed(self, cells) -> None:
        self._dirty_check = True

    def _check(self) -> None:
        self.problems = maps.check(self.data())
        self._dirty_check = False

    @property
    def dirty(self) -> bool:
        return self.grid.history.dirty

    # --------------------------------------------------------- drawing
    def _render(self, key: str, x: int, y: int):
        t = TILES.get(key)
        if t is None:
            return "?", "bold #ff5a4a"
        ch, st = t.look(x, y, 0.0)
        return ch, st

    def _overlay(self, x: int, y: int):
        if (x, y) == (self.start.x, self.start.y):
            return "@", Style.parse("bold #ffffff on #3a2a20")
        for t in self.things:
            if (t.get("x"), t.get("y")) == (x, y) and t.get("type") != "sign":
                kind = t["type"]
                if kind in ("monster", "elite"):
                    name, glyph, color = maps.LOOKS.get(t.get("look", "slime"), ("?", "?", "#ff5a4a"))
                    return t.get("glyph", glyph), Style.parse(("bold underline " if kind == "elite" else "bold ")
                                                              + t.get("color", color))
                ch, col = THING_LOOK[kind]
                return t.get("glyph", ch), Style.parse("bold " + t.get("color", col))
        return None

    def thing_at(self, x: int, y: int, kinds: tuple[str, ...] = maps.THING_TYPES) -> dict[str, Any] | None:
        """The thing at a cell (a sign last, so creatures and chests come first)."""
        found = [t for t in self.things if (t.get("x"), t.get("y")) == (x, y) and t.get("type") in kinds]
        found.sort(key=lambda t: t.get("type") == "sign")
        return found[0] if found else None

    # ---------------------------------------------------------- things
    def add_thing(self, thing: dict[str, Any], label: str | None = None) -> None:
        """Place a thing at the cursor (replacing any non-sign thing already there); undoable."""
        x, y = self.grid.x, self.grid.y
        thing = {**thing, "x": x, "y": y}
        old = [t for t in self.things if (t.get("x"), t.get("y")) == (x, y)
               and (t.get("type") == "sign") == (thing["type"] == "sign")]
        before = list(self.things)
        after = [t for t in self.things if t not in old] + [thing]

        def put(lst):
            self.things = list(lst)
            self._dirty_check = True
        self.grid.history.do(label or f"add {thing['type']}", lambda: put(after), lambda: put(before))

    def remove_thing(self) -> bool:
        t = self.thing_at(self.grid.x, self.grid.y)
        if t is None:
            return False
        before = list(self.things)
        after = [x for x in self.things if x is not t]

        def put(lst):
            self.things = list(lst)
            self._dirty_check = True
        self.grid.history.do(f"remove {t['type']}", lambda: put(after), lambda: put(before))
        return True

    def set_start(self) -> None:
        old, new = self.start, Vec(self.grid.x, self.grid.y)

        def put(v):
            self.start = v
            self._dirty_check = True
        self.grid.history.do("move start", lambda: put(new), lambda: put(old))

    def set_meta(self, **changes: Any) -> None:
        old = dict(self.meta)
        new = {**self.meta, **changes}

        def put(v):
            self.meta = dict(v)
            self._dirty_check = True
        self.grid.history.do("map properties", lambda: put(new), lambda: put(old))

    # ---------------------------------------------------------- sprites
    def _set_sprites(self, new: dict[str, Any], label: str) -> None:
        old = dict(self.sprites)

        def put(v):
            self.sprites = dict(v)
            self._dirty_check = True
        self.grid.history.do(label, lambda: put(new), lambda: put(old))

    def add_sprite_file(self, path: "str | Path") -> str:
        """List a sprite file in the map's sprites (by its path from the map's folder, when it's
        under it); returns the name things use for it."""
        from .spriteedit import load_sprite
        path = Path(path)
        sprite = load_sprite(path)                  # raises if it isn't a good sprite file
        name = base = sprite["key"]
        n = 2
        while name in self.sprites and self.sprites[name] != self._sprite_ref(path):
            name, n = f"{base}_{n}", n + 1
        self._set_sprites({**self.sprites, name: self._sprite_ref(path)}, f"add sprite {name}")
        return name

    def _sprite_ref(self, path: Path) -> str:
        path = Path(path).resolve()
        if self.path is not None:
            try:
                return path.relative_to(self.path.parent.resolve()).as_posix()
            except ValueError:
                pass
        return str(path)

    # ------------------------------------------------------------ tiles
    def _register_tiles(self) -> None:
        """Make the map's own tiles paintable (each one whose sprite can be found)."""
        self.tile_keys = {}
        base = {"key": self.meta.get("key") or "untitled", "sprites": self.known_sprites(),
                "_dir": str(self.path.parent) if self.path is not None else None}
        for name, spec in self.tiles.items():
            try:
                self.tile_keys.update(maps.register_map_tiles({**base, "tiles": {name: spec}}))
            except (HearthglyphException, KeyError, TypeError):
                continue                          # a missing or broken sprite: check() says so

    def known_sprites(self) -> dict[str, Any]:
        """Every sprite the map can use by name (an adventure's area can use its shared ones too)."""
        return dict(self.sprites)

    def _set_tiles(self, new: dict[str, Any], label: str) -> None:
        old = dict(self.tiles)

        def put(v):
            self.tiles = dict(v)
            self._register_tiles()
            self._dirty_check = True
        self.grid.history.do(label, lambda: put(new), lambda: put(old))

    def add_tile(self, name: str, sprite: str, walkable: bool = True, joins: bool = False) -> str:
        """Add a tile of the map's own, drawn with ``sprite`` (a name in the map's sprites), and
        paint with it; returns its key."""
        name = re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_") or "tile"
        if not name[0].isalpha():
            name = "t_" + name
        base, n = name, 2
        while name in self.tiles or name in TILES:
            name, n = f"{base}_{n}", n + 1
        spec: dict[str, Any] = {"sprite": sprite, "walkable": walkable}
        if joins:
            spec["joins"] = True
        self._set_tiles({**self.tiles, name: spec}, f"add tile {name}")
        key = self.tile_keys.get(name)
        if key is not None:
            self.grid.brush = key
        return key or name

    def new_tile(self) -> None:
        """Ask for a sprite, a name and whether it can be walked on, then paint with the new tile."""
        def with_sprite(sprite: str) -> None:
            def named(name: str) -> None:
                def walk(ok: bool) -> None:
                    key = self.add_tile(name or sprite, sprite, ok)
                    self.app.toast(f"Painting with {TILES[key].name}" if key in TILES else "Added", "good", 2)
                open_palette(self.app, [Command("You can walk on it", lambda: walk(True), group="Tile"),
                                        Command("It blocks the way (a wall)", lambda: walk(False), group="Tile")],
                             placeholder="Can you walk on it?")
            ask_text(self.app, "New tile", "Its name (enter for the sprite's)", named, placeholder=sprite)

        def from_file() -> None:
            def picked(p):
                try:
                    with_sprite(self.add_sprite_file(p))
                except HearthglyphException as e:
                    alert(self.app, "Not a sprite", e.message)
            pick_file(self.app, self.path.parent if self.path else Path.cwd(), patterns=["*.json"], on_pick=picked)
        if not self.sprites:
            from_file()
            return
        self._choose_from_sprites(with_sprite, [Command("A sprite file…", from_file, group="Sprite")],
                                  placeholder="Draw the tile with which sprite?")

    def tile_joins(self) -> None:
        """Turn the edge on or off for the map's own tile being painted with."""
        names = {k: n for n, k in self.tile_keys.items()}
        name = names.get(self.grid.brush)
        if name is None:
            self.app.toast("Choose one of the map's own tiles first (b)", "warn", 2)
            return
        spec = dict(self.tiles[name])
        if spec.get("joins"):
            spec.pop("joins")
        else:
            spec["joins"] = True
        self._set_tiles({**self.tiles, name: spec}, f"{name} edges")
        self.app.toast(f"{TILES[self.grid.brush].name}: edges {'on' if spec.get('joins') else 'off'}", "info", 1.5)

    def choose_sprite_file(self) -> None:
        def picked(p):
            try:
                name = self.add_sprite_file(p)
            except HearthglyphException as e:
                alert(self.app, "Not a sprite", e.describe() if not hasattr(e, "leaves")
                      else e.message + ":\n\n" + "\n".join(f"• {x.message}" for x in e.leaves()))
                return
            self.app.toast(f"Sprite {name} added: p places it, g gives it to a creature", "good", 3)
        pick_file(self.app, self.path.parent if self.path else Path.cwd(), patterns=["*.json"], on_pick=picked)

    def _choose_from_sprites(self, then, extra: list[Command] | None = None, placeholder: str = "Which sprite?") -> None:
        if not self.sprites:
            self.app.toast("The map has no sprites yet: Add a sprite file… (ctrl+p)", "warn", 3)
            return
        open_palette(self.app, [Command(name, (lambda n=name: then(n)), group="Sprite",
                                        hint=src if isinstance(src, str) else "in the map")
                                for name, src in self.sprites.items()] + (extra or []), placeholder=placeholder)

    def place_prop(self) -> None:
        def chosen(name):
            ask_text(self.app, "Prop", "What it says when bumped (enter for nothing)",
                     lambda text: self.add_thing({"type": "prop", "sprite": name,
                                                  "name": name.replace("_", " ").capitalize(),
                                                  **({"text": text.strip()} if text.strip() else {})}))
        self._choose_from_sprites(chosen, placeholder="Which sprite stands here?")

    def give_sprite(self) -> None:
        """Draw the creature or prop under the cursor with one of the map's sprites (or its usual look)."""
        t = self.thing_at(self.grid.x, self.grid.y, ("monster", "elite", "npc", "prop"))
        if t is None:
            self.app.toast("Put the cursor on a monster, foe, person or prop", "warn", 2)
            return

        def give(name):
            new = {k: v for k, v in t.items() if k not in ("x", "y", "sprite")}
            if name:
                new["sprite"] = name
            self.add_thing(new, "sprite")
        usual = [] if t["type"] == "prop" else [Command("(its usual look)", lambda: give(None), group="Sprite")]
        self._choose_from_sprites(give, usual, placeholder=f"What should the {t['type']} look like?")

    def _person(self) -> dict[str, Any] | None:
        t = self.thing_at(self.grid.x, self.grid.y, ("npc",))
        if t is None:
            self.app.toast("Put the cursor on a person (n places one)", "warn", 2)
        return t

    def _change_person(self, t: dict[str, Any], label: str, **changes: Any) -> None:
        new = {k: v for k, v in t.items() if k not in ("x", "y")}
        for k, v in changes.items():
            if v is None:
                new.pop(k, None)
            else:
                new[k] = v
        self.add_thing(new, label)

    def person_talk(self) -> None:
        """Write the conversation of the person under the cursor (one is started from what they
        say if they have none)."""
        from .talkedit import ConversationEditor, starter
        t = self._person()
        if t is None:
            return
        ref = t.get("dialogue")
        named = ref if isinstance(ref, str) else None
        tree = self.dialogues.get(named) if named else ref
        if not isinstance(tree, dict):
            tree = starter(t.get("name", "them"), list(t.get("lines") or []))

        def keep(new: dict) -> None:
            if named:
                old = dict(self.dialogues)

                def put(v):
                    self.dialogues = dict(v)
                self.grid.history.do(f"{named} conversation", lambda: put({**old, named: new}), lambda: put(old))
            else:
                self._change_person(t, "conversation", dialogue=new)
            self.app.toast(f"{t.get('name')}'s conversation kept", "good", 1.5)
        self.app.push(ConversationEditor(t.get("name", "Them"), tree, keep, maps._check_talk, t.get("portrait")))

    def write_events(self) -> None:
        """Write the map's events (what happens when you step somewhere, arrive, open a chest…),
        with problems listed as you type."""
        from .events import check_events
        from .talkedit import ConversationEditor
        start = self.events or [{"when": {"step": [self.grid.x, self.grid.y]}, "do": {"say": "Something happens here."}}]

        def keep(new: list) -> None:
            old = list(self.events)

            def put(v):
                self.events = list(v)
            self.grid.history.do("events", lambda: put(new), lambda: put(old))
            self.app.toast(f"{len(new)} event{'s' * (len(new) != 1)} kept", "good", 1.5)
        self.app.push(ConversationEditor(self.meta.get("name") or "This map", start, keep,
                                         lambda evs: check_events(evs, self.data()), title="events", tryable=False))

    def person_untalk(self) -> None:
        """The person under the cursor goes back to just saying their lines."""
        t = self._person()
        if t is not None and t.get("dialogue"):
            self._change_person(t, "no conversation", dialogue=None)

    def person_look(self) -> None:
        """Dress the person under the cursor as one of the townsfolk (their portrait too, if there is one)."""
        from .mapart import PEOPLE
        t = self._person()
        if t is None:
            return

        def dress(look):
            self._change_person(t, "look", look=look, portrait=look if look in art.SPRITES else None)
        open_palette(self.app, [Command(k.capitalize(), (lambda k=k: dress(k)), group="Looks like")
                                for k in PEOPLE] + [Command("(a plain person)", lambda: dress(None),
                                                            group="Looks like")],
                     placeholder=f"What does {t.get('name')} look like?")

    def person_shop(self) -> None:
        """Give the person under the cursor a shop to keep (or take it away)."""
        from .shops import SHOPS
        t = self._person()
        if t is None:
            return
        open_palette(self.app, [Command(sh.name, (lambda k=k: self._change_person(t, "shop", shop=k)),
                                        hint=f"{len(sh.stock)} things", group="Shop")
                                for k, sh in SHOPS.items()]
                     + [Command("(doesn't trade)", lambda: self._change_person(t, "shop", shop=None), group="Shop")],
                     placeholder=f"What does {t.get('name')} sell?")

    def person_inn(self) -> None:
        """Make the person under the cursor an innkeeper: the price of a night (empty: not an inn)."""
        t = self._person()
        if t is None:
            return

        def price(text):
            self._change_person(t, "inn", inn=int(text) if text.strip() else None)
        ask_text(self.app, "Inn", f"What does a night at {t.get('name')}'s cost? (empty: no inn)", price,
                 value=str(t["inn"]) if t.get("inn") is not None else "", validate=_price)

    def thing_light(self) -> None:
        """Give the thing under the cursor a light (``5 #ffcc66``: radius and colour), or take
        it away (empty)."""
        t = self.thing_at(self.grid.x, self.grid.y)
        if t is None or t.get("type") == "sign":
            self.app.toast("Put the cursor on a thing (a prop, a person, a chest…)", "warn", 2)
            return
        cur = t.get("light")
        value = "" if not cur else f"{(cur if isinstance(cur, dict) else {}).get('radius', 4)} " \
            f"{(cur if isinstance(cur, dict) else {}).get('color', '#ffd08a')}"

        def set_light(text: str) -> None:
            spec = _light(text)
            self._change_person(t, "light", light=spec)
        ask_text(self.app, "Light", "Radius and colour, like 5 #ffcc66 (empty: no light)", set_light,
                 value=value, validate=_light)

    # ----------------------------------------------------------- dialogs
    def choose_brush(self) -> None:
        def make(key):
            t = TILES[key]
            return Command(f"{t.glyph} {t.name}", lambda: setattr(self.grid, "brush", key),
                           hint=("walkable" if t.walkable else "solid") + (f" · {', '.join(sorted(t.tags))}"
                                                                            if t.tags else ""), group="Tile")
        own = [k for k in self.tile_keys.values() if k in TILES]
        order = own + BRUSH_ORDER + [k for k in TILES if k not in BRUSH_ORDER and not TILES[k].has("custom")]
        open_palette(self.app, [make(k) for k in order if k in TILES] +
                     [Command("A new tile from a sprite…", self.new_tile, group="Tile")],
                     placeholder="Tile to paint with…")

    def place_chest(self) -> None:
        def put(item):
            def ask_n(text):
                self.add_thing({"type": "chest", "item": item, **({"n": int(text)} if text.strip() not in ("", "1")
                                                                   else {})})
            if ITEMS[item].kind == "consumable":
                ask_text(self.app, "Chest", f"How many {ITEMS[item].name}? (enter for 1)", ask_n, placeholder="1",
                         validate=lambda v: _count(v))
            else:
                ask_n("1")
        open_palette(self.app, [Command(it.name, (lambda k=k: put(k)), hint=it.kind, group="Item")
                                for k, it in ITEMS.items() if k != "ember_crown"],
                     placeholder="What's in the chest?")

    def place_monster(self) -> None:
        open_palette(self.app, [Command(f"{g} {name}", (lambda k=k: self.add_thing({"type": "monster", "look": k})),
                                        hint=k, group="Monster") for k, (name, g, _c) in maps.LOOKS.items()]
                     + [Command(f"{g} {name} (wanders)", (lambda k=k: self.add_thing({"type": "monster", "look": k,
                                                                                    "moves": "wander"})),
                                hint=k, group="Monster") for k, (name, g, _c) in maps.LOOKS.items()],
                     placeholder="Which monster?")

    def place_elite(self) -> None:
        def named(name):
            def looked(look):
                def enc(text):
                    self.add_thing({"type": "elite", "name": name.strip(), "look": look,
                                    "encounter": text.split(), "tier": self.meta.get("tier", "deep1"), "scale": 1.0})
                ask_text(self.app, "Named foe", f"Monsters in the fight, space-separated (enter for: {look} {look})",
                         lambda t: enc(t if t.strip() else f"{look} {look}"), placeholder=f"{look} {look}",
                         validate=lambda t: _encounter(t) if t.strip() else None)
            open_palette(self.app, [Command(f"{g} looks like a {n}", (lambda k=k: looked(k)), group="Look")
                                    for k, (n, g, _c) in maps.LOOKS.items()], placeholder="What does it look like?")
        ask_text(self.app, "Named foe", "Its name", named, validate=_required)

    def place_npc(self) -> None:
        def named(name):
            ask_text(self.app, "Person", f"What does {name.strip()} say? (| starts a new paragraph)",
                     lambda text: self.add_thing({"type": "npc", "name": name.strip(),
                                                  "lines": [p.strip() for p in text.split("|") if p.strip()]}))
        ask_text(self.app, "Person", "Their name", named, validate=_required)

    def place_sign(self) -> None:
        old = self.thing_at(self.grid.x, self.grid.y, ("sign",))

        def write(text):
            with self.grid.history.group("sign"):
                self.grid.set(self.grid.x, self.grid.y, "sign")
                self.add_thing({"type": "sign", "text": text.replace("|", "\n")})
        ask_text(self.app, "Sign", "What it says (| starts a new line)", write,
                 value=(old or {}).get("text", "").replace("\n", "|"))

    def edit_properties(self) -> None:
        m = self.meta

        def name(text):
            key = "".join(ch if ch.isalnum() else "_" for ch in text.lower()).strip("_") or "untitled"
            self.set_meta(name=text.strip(), key=m.get("key") if m.get("key") not in (None, "untitled") else key)
        ask_text(self.app, "Map name", "The name shown when you arrive", name, value=m.get("name", ""),
                 validate=_required)

    def choose_tier(self) -> None:
        open_palette(self.app, [Command(t, (lambda t=t: self.set_meta(tier=t)), group="Monsters",
                                        hint="current" if t == self.meta.get("tier") else "")
                                for t in maps.TIERS], placeholder="Which encounter table do monsters use?")

    def resize(self) -> None:
        def go(text):
            w, h = _size(text)
            self.grid.resize(w, h)
            self.things = [t for t in self.things if t["x"] < w and t["y"] < h]
            if self.start.x >= w or self.start.y >= h:
                self.start = Vec(min(self.start.x, w - 1), min(self.start.y, h - 1))
            self._dirty_check = True
        ask_text(self.app, "Resize", "New size (width x height)", go, value=f"{self.grid.width}x{self.grid.height}",
                 validate=_size)

    # -------------------------------------------------------------- files
    def open(self, path: Path, quiet: bool = False) -> None:
        try:
            data = maps.load_map(path)
        except HearthglyphException as e:
            if quiet or not getattr(self, "app", None):
                self._use(blank_map())
                self.open_error = e.describe()
                return
            alert(self.app, "Couldn't open", e.describe())
            return
        self._use(data, path)

    def choose_file(self) -> None:
        def go():
            pick_file(self.app, self.path.parent if self.path else Path.cwd(), patterns=["*.json"],
                      on_pick=lambda p: self.open(p))
        self._unless_dirty(go)

    def save(self, then=None) -> None:
        if self.path is None:
            pick_file(self.app, Path.cwd(), mode="save", name=f"{self.meta.get('key') or 'map'}.json",
                      on_pick=lambda p: (setattr(self, "path", p), self.save(then)))
            return
        self._check()
        try:
            maps.save_map(self.path, self.data())
        except HearthglyphException as e:
            alert(self.app, "Not saved", e.describe() if not hasattr(e, "leaves")
                  else "Fix these first:\n\n" + "\n".join(f"• {x.message}" for x in e.leaves()))
            return
        self.grid.history.mark_saved()
        warns = sum(p.startswith("warning:") for p in self.problems)
        self.app.toast(f"Saved {self.path.name}" + (f" · {warns} warning{'s' * (warns > 1)}" if warns else ""),
                       "warn" if warns else "good", 2)
        if then:
            then()

    def new(self) -> None:
        def ask():
            ask_text(self.app, "New map", "Size (width x height)", lambda t: self._use(blank_map(*_size(t))),
                     value="48x17", validate=_size)
        self._unless_dirty(ask)

    def import_area(self, key: str) -> None:
        from .world import ashen_deep
        w = ashen_deep(7)
        a = w.areas[key]
        start = next((dst for (src_area, _p), (dst_area, dst) in w.links.items() if dst_area == key), None)
        data = maps.area_to_map(a, start)
        self._unless_dirty(lambda: self._use(data))

    def _unless_dirty(self, action) -> None:
        if self.dirty:
            confirm(self.app, "Unsaved changes", "Discard the changes to this map?", action, yes="Discard",
                    no="Keep editing")
        else:
            action()

    def quit(self) -> None:
        self._unless_dirty(lambda: self.app.pop(self))

    # ----------------------------------------------------------- playtest
    def playtest(self) -> None:
        """Play the map now, with a fresh party (and a lantern if it's dark). Saves are off."""
        try:
            data = maps.parse(self.data())
        except HearthglyphException as e:
            alert(self.app, "Can't play yet", "Fix these first:\n\n" + "\n".join(
                f"• {x.message}" for x in (e.leaves() if hasattr(e, "leaves") else [e])))
            return
        from .ui import Adventure, ExploreScene
        area, start = maps.map_to_area(data)
        adv = Adventure(7)
        adv.world.areas[area.key] = area
        adv.original_entities[area.key] = list(area.entities)
        adv.area_key, adv.pos = area.key, start
        adv.respawn = (area.key, start)
        if area.dark:
            adv.party.add("lantern")
        self.app.push(ExploreScene(adv, prefs={"pixel_map": True, "autosave": False}), transition="fade",
                      duration=0.3)
        self.app.toast("Playtest: esc → Quit to title comes back here", "info", 3)

    # ------------------------------------------------------------ input
    def commands(self) -> list[Command]:
        c = [
            Command("Save", self.save, key="ctrl+s", group="File"),
            Command("Open…", self.choose_file, key="ctrl+o", group="File"),
            Command("New map…", self.new, key="ctrl+n", group="File"),
            Command("Play it", self.playtest, key="f5", group="Test"),
            Command("Check for problems", self._show_problems, group="Test"),
            Command("Choose a tile", self.choose_brush, key="b", group="Tiles"),
            Command("Switch tiles / things", self.toggle_mode, key="tab", group="Edit"),
            Command("Place a chest", self.place_chest, key="c", group="Things"),
            Command("Place a monster", self.place_monster, key="m", group="Things"),
            Command("Place a named foe", self.place_elite, key="e", group="Things"),
            Command("Place a person", self.place_npc, key="n", group="Things"),
            Command("Write a sign", self.place_sign, key="t", group="Things"),
            Command("Set the start here", self.set_start, key="s", group="Things"),
            Command("Place a prop", self.place_prop, key="p", group="Things", hint="one of the map's sprites"),
            Command("Give this a sprite…", self.give_sprite, key="g", group="Things"),
            Command("This person looks like…", self.person_look, group="People", hint="one of the townsfolk"),
            Command("Write this map's events…", self.write_events, group="Map",
                    hint="step here, open that, then…"),
            Command("Write this person's conversation…", self.person_talk, group="People",
                    hint="answers that branch"),
            Command("This person just says their lines", self.person_untalk, group="People",
                    hint="no conversation"),
            Command("This person sells…", self.person_shop, group="People", hint="a shop"),
            Command("This person keeps an inn…", self.person_inn, group="People", hint="a bed for the night"),
            Command("This gives off light…", self.thing_light, group="Things", hint="radius and colour"),
            Command("Add a sprite file…", self.choose_sprite_file, group="Map", hint="made with spriteedit"),
            Command("A new tile from a sprite…", self.new_tile, group="Tiles", hint="the map's own"),
            Command("This tile joins its neighbours", self.tile_joins, group="Tiles",
                    hint="an edge where it meets other tiles"),
            Command("Rename the map", self.edit_properties, group="Map"),
            Command("Monster tier…", self.choose_tier, group="Map"),
            Command("Dark: " + ("on → off" if self.meta.get("dark") else "off → on"),
                    lambda: self.set_meta(dark=not self.meta.get("dark")), group="Map"),
            Command("Kind: " + str(self.meta.get("kind")), lambda: self.set_meta(
                kind="overworld" if self.meta.get("kind") == "dungeon" else "dungeon"), group="Map"),
            Command("Resize…", self.resize, group="Map"),
            Command("Undo " + (self.grid.history.undo_label or ""), self.grid.history.undo, key="ctrl+z",
                    group="Edit", enabled=self.grid.history.can_undo),
            Command("Redo " + (self.grid.history.redo_label or ""), self.grid.history.redo, key="ctrl+y",
                    group="Edit", enabled=self.grid.history.can_redo),
            *self.grid.paint_commands("Paint tiles"),
            Command("Open the Drowned Vault", lambda: self._unless_dirty(
                lambda: self._use(maps.builtin("vault"))), group="Examples"),
            Command("Open the Ember Mine", lambda: self._unless_dirty(
                lambda: self._use(maps.builtin("mine"))), group="Examples"),
            Command("Quit", self.quit, key="q", group="File"),
        ]
        for key, name in _example_areas():
            c.append(Command(f"Import {name}", (lambda k=key: self.import_area(k)), group="Examples"))
        return c

    def toggle_mode(self) -> None:
        self.mode = "things" if self.mode == "tiles" else "tiles"

    def _show_problems(self) -> None:
        self._check()
        if not self.problems:
            alert(self.app, "Check", "No problems found.")
        else:
            alert(self.app, "Check", "\n".join("• " + p.replace("error: ", "✖ ").replace("warning: ", "⚠ ")
                                               for p in self.problems[:14])
                  + (f"\n… and {len(self.problems) - 14} more" if len(self.problems) > 14 else ""))

    def _context(self, x: int, y: int):
        """Right-click: among things, what to put or change on the cell clicked; elsewhere the
        usual few. Among tiles a right-click on the map still picks up that tile."""
        cell = self.grid._cell_at(Mouse(x, y, "right", "press"))
        if cell is not None:
            if self.mode == "tiles":
                return None
            self.grid.move_to(*cell)
            return self.chrome.entries("Things", "People")
        return self.chrome.entries(where=lambda c: c.label.split(" ")[0] in ("Undo", "Redo", "Save", "Play")
                                   or c.label.startswith("Switch tiles"))

    def handle(self, ev) -> bool:
        if self.chrome.handle(ev, self.app):
            return True
        if isinstance(ev, Key):
            k = str(ev)
            glob = {"ctrl+p": lambda: open_palette(self.app, self.commands), "ctrl+s": self.save,
                    "ctrl+o": self.choose_file, "ctrl+n": self.new, "f5": self.playtest, "tab": self.toggle_mode,
                    "q": self.quit}
            if k in glob and not (k == "q" and self.grid.anchor):
                glob[k]()
                return True
            if self.mode == "things":
                acts = {"c": self.place_chest, "m": self.place_monster, "e": self.place_elite, "n": self.place_npc,
                        "t": self.place_sign, "s": self.set_start, "x": self.remove_thing, "p": self.place_prop,
                        "g": self.give_sprite,
                        "delete": self.remove_thing, "backspace": self.remove_thing}
                if k in acts:
                    acts[k]()
                    return True
                if k in PAINT_KEYS:
                    return True                    # painting keys do nothing among things
            elif k == "b":
                self.choose_brush()
                return True
        return self.grid.handle(ev)

    def update(self, dt: float) -> None:
        if self.chrome.update(dt) and self.app:
            self.app.dirty = True
        self.clock += dt
        if self._dirty_check:
            self._check()
        if self.open_error and self.app:
            msg, self.open_error = self.open_error, None
            alert(self.app, "Couldn't open", msg)

    def draw(self, s: Surface) -> None:
        full = s
        s = self.chrome.draw(s)
        W, H = s.width, s.height
        side = min(SIDEBAR, max(0, W - 24))
        title = (self.path.name if self.path else "new map") + (" *" if self.dirty else "")
        mapbox = panel(s, Rect(0, 0, W - side, H - 1), f"{title} · {self.meta.get('name')}",
                       focus=True, footer=f"{self.grid.width}×{self.grid.height}"
                       + (f" · {self.grid.status()}" if self.mode == "tiles" else ""))
        self.grid.draw(mapbox)
        if side >= 12:
            self._sidebar(panel(s, Rect(W - side, 0, side, H - 1), "Tiles" if self.mode == "tiles" else "Things",
                                focus=False))
        hints = ([("tab", "things"), ("b", "tile"), ("space", "paint"), ("r", "rect"), ("l", "line"), ("f", "fill"),
                  ("m", "mirror")]
                 if self.mode == "tiles" else
                 [("tab", "tiles"), ("c", "chest"), ("m", "monster"), ("e", "foe"), ("n", "person"), ("t", "sign"),
                  ("p", "prop"), ("g", "sprite"), ("s", "start"), ("x", "remove")])
        key_hints(s, H - 1, hints + [("f5", "play"), ("f10", "menus"), ("ctrl+p", "all")], 1)
        self.chrome.draw_tips(full)

    def _sidebar(self, b: Surface) -> None:
        th = theme()
        y = 0
        if self.mode == "tiles":
            t = TILES.get(self.grid.brush)
            if t:
                b.text(0, y, "brush ", th.muted)
                b.text(6, y, t.glyph, t.style)
                b.text(8, y, truncate(t.name, b.width - 8), th.title)
                y += 1
                b.text(0, y, truncate(("walkable" if t.walkable else "solid") + " · b to change", b.width), th.muted)
                y += 2
        else:
            b.text(0, y, truncate("c chest · m monster · e foe", b.width), th.muted)
            b.text(0, y + 1, truncate("n person · t sign · s start", b.width), th.muted)
            b.text(0, y + 2, truncate("p prop · g give a sprite", b.width), th.muted)
            y += 4
        x, yy = self.grid.x, self.grid.y
        here = self.grid.cells[yy][x]
        b.text(0, y, f"at {x},{yy}", th.text)
        b.text(10, y, truncate(TILES[here].name if here in TILES else here, b.width - 10), th.muted)
        y += 1
        t = self.thing_at(x, yy)
        if t is not None:
            b.text(0, y, truncate(_describe(t), b.width), th.accent)
            y += 1
        sign = self.thing_at(x, yy, ("sign",))
        if sign is not None and sign is not t:
            b.text(0, y, truncate("sign: " + sign.get("text", "").replace("\n", " "), b.width), th.accent)
            y += 1
        if (x, yy) == (self.start.x, self.start.y):
            b.text(0, y, "the start", th.accent)
            y += 1
        y += 1
        m = self.meta
        for label, value in (("tier", m.get("tier")), ("kind", m.get("kind")), ("dark", "yes" if m.get("dark") else "no"),
                             ("things", str(len(self.things))), ("sprites", ", ".join(self.sprites) or "none")):
            b.text(0, y, f"{label:<7}", th.muted)
            b.text(7, y, truncate(str(value), b.width - 7), th.text)
            y += 1
        y += 1
        errors = [p[7:] for p in self.problems if p.startswith("error:")]
        warns = [p[9:] for p in self.problems if p.startswith("warning:")]
        if not self.problems:
            b.text(0, y, "✓ no problems", th.good)
        for msg, st, mark in [(e, th.bad, "✖ ") for e in errors] + [(w, th.warn, "⚠ ") for w in warns]:
            if y >= b.height:
                break
            b.text(0, y, truncate(mark + msg, b.width), st)
            y += 1


def _describe(t: dict[str, Any]) -> str:
    text = _describe_kind(t)
    text += f" · sprite {t['sprite']}" if t.get("sprite") and t["type"] != "prop" else ""
    return text + (" · lit" if t.get("light") else "")


def _describe_kind(t: dict[str, Any]) -> str:
    kind = t["type"]
    if kind == "prop":
        return f"prop: {t.get('sprite')}" + ("" if t.get("solid", True) else " (walk-through)")
    if kind == "chest":
        it = ITEMS.get(t.get("item"))
        return f"chest: {it.name if it else t.get('item')}" + (f" ×{t['n']}" if t.get("n", 1) != 1 else "")
    if kind == "monster":
        return f"monster: {t.get('look')}" + (" (wanders)" if t.get("moves") == "wander" else "")
    if kind == "elite":
        return f"foe: {t.get('name')} ({' '.join(t.get('encounter', []))})"
    if kind == "npc":
        extra = [f"sells at {t['shop']}" if t.get("shop") else "", f"inn {t['inn']}" if t.get("inn") is not None
                 else "", f"quest {t['quest']}" if t.get("quest") else "", "talks" if t.get("dialogue") else ""]
        return f"person: {t.get('name')}" + "".join(f" · {x}" for x in extra if x)
    return f"sign: {t.get('text', '')}"


def _required(text: str) -> None:
    if not text.strip():
        raise HearthValueError("this can't be empty")


def _light(text: str) -> dict[str, Any] | None:
    parts = text.split()
    if not parts:
        return None
    try:
        radius = float(parts[0])
    except ValueError:
        raise HearthValueError("start with the radius, like 5") from None
    if not 0.5 <= radius <= 24:
        raise HearthValueError("a radius from 0.5 to 24")
    spec: dict[str, Any] = {"radius": radius if radius % 1 else int(radius)}
    if len(parts) > 1:
        c = parts[1] if parts[1].startswith("#") else "#" + parts[1]
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", c):
            raise HearthValueError("the colour is #rrggbb, like #ffcc66")
        spec["color"] = c.lower()
    return spec


def _price(text: str) -> int | None:
    if not text.strip():
        return None
    try:
        n = int(text.strip())
    except ValueError:
        raise HearthValueError("type a whole number") from None
    if n < 0:
        raise HearthValueError("0 or more")
    return n


def _count(text: str) -> int:
    try:
        n = int(text.strip() or "1")
    except ValueError:
        raise HearthValueError("type a number") from None
    if not 1 <= n <= 99:
        raise HearthValueError("1 to 99")
    return n


def _encounter(text: str) -> None:
    from .bestiary import BESTIARY
    keys = text.split()
    if not keys:
        raise HearthValueError("name at least one monster")
    bad = [k for k in keys if k not in BESTIARY]
    if bad:
        raise HearthValueError(f"unknown: {', '.join(bad)} (try: {', '.join(list(BESTIARY)[:6])}…)")
    if len(keys) > 4:
        raise HearthValueError("at most 4 monsters in a fight")


def run(path: "str | None" = None, **kw) -> None:
    """Open the editor in the terminal."""
    App(MapEditor(path), title="hearthglyph map editor", **kw).run()


__all__ = ["MapEditor", "blank_map", "run"]
