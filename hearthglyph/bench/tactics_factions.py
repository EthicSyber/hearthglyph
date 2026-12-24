"""Two knight factions for tactics, drawn as pixel sprites: the white knights (bright steel, blue
plumes, gold trim, cream robes) and the black knights (dark iron, red plumes, hooded cloaks lined
in red). Each has a front and a back for every job in :data:`hearthglyph.engine.tactics.JOBS`,
and special looks a unit can wear with ``look``: each faction's ``"hero"`` (the white knight in
gold with a blue cape, and the black knight in gilded dark iron whose visor glows), and the white
knights' winged riders, ``"pegasus"``, ``"griffon"`` and ``"sentinel"`` (an archer on a hawk),
twelve pixels across and eighteen down (sixteen across on horseback), built from parts (a helmet or hood, a body, a cloak, a
weapon, a shield, a horse) so a faction of your own is a palette and a list of parts.

:data:`FACTIONS` holds them: ``FACTIONS["white"].sprites["knight"]`` is ``(front, back)``, and
``FACTIONS["white"].palette`` says what each letter is."""
from __future__ import annotations

from dataclasses import dataclass, field

FW, FH = 12, 18                  # a faction sprite's size in pixels

# The letters: A a d armour (light, mid, dark), O the slit of a visor, P p the plume, Y trim,
# C cloth, B a second cloth, K k a cloak and its lining, L leather, W steel, w a shaft, R r a robe,
# H h a horse, M its mane, F f wings, G g fire, S skin, E bright gold, V a glowing visor,
# N n a griffon's lion half, Q a beak and talons.
WHITE = {"A": "#e8ecf2", "a": "#a9b2c2", "d": "#6a7386", "O": "#1c1e26", "P": "#3a5cdc", "p": "#22389e",
         "Y": "#e2b640", "C": "#ece4cc", "B": "#3450c0", "K": "#2c48a6", "k": "#e2b640", "L": "#7a5230",
         "W": "#f2f5fa", "w": "#8a5a2a", "R": "#f0e8d2", "r": "#c6ba98", "H": "#f4f4f2", "h": "#c8c8cc",
         "M": "#e8dcc0", "F": "#ffffff", "f": "#c8d0dc", "G": "#9ad8ff", "g": "#4a90e0", "S": "#e8bc94",
         "E": "#f4cc50", "V": "#1c1e26", "N": "#d8b478", "n": "#a88850", "Q": "#e8b830"}
BLACK = {"A": "#5e626c", "a": "#3c3f48", "d": "#24262c", "O": "#0a0a0e", "P": "#dc4028", "p": "#8c2416",
         "Y": "#8c7c5a", "C": "#2e2a2c", "B": "#7a1e1e", "K": "#1c1c22", "k": "#a42a1e", "L": "#4a3220",
         "W": "#c8ccd4", "w": "#4a3424", "R": "#2a2a32", "r": "#18181e", "H": "#2c2c34", "h": "#1a1a1e",
         "M": "#5a5a64", "F": "#34343e", "f": "#a42a1e", "G": "#ff7a3a", "g": "#c8301e", "S": "#c89a74",
         "E": "#c8a040", "V": "#b46cff", "N": "#5a4a3a", "n": "#3a2e24", "Q": "#c8a040"}


class _Grid:
    def __init__(self, w: int = FW, h: int = FH) -> None:
        self.g = [["."] * w for _ in range(h)]
        self.w, self.h = w, h

    def put(self, x: int, y: int, c: str) -> None:
        if 0 <= x < self.w and 0 <= y < self.h and c != " ":
            self.g[y][x] = c

    def row(self, y: int, x0: int, text: str) -> None:
        for i, c in enumerate(text):
            self.put(x0 + i, y, c)

    def col(self, x: int, y0: int, y1: int, c: str) -> None:
        for y in range(y0, y1 + 1):
            self.put(x, y, c)

    def rows(self) -> tuple[str, ...]:
        return tuple("".join(r) for r in self.g)


# ------------------------------------------------------------------------------ parts
def _cloak(g: _Grid, back: bool, top: int = 7) -> None:
    """A cloak behind the body (front: its lining shows at the edges; back: it covers the back)."""
    if back:
        for y in range(top, 16):
            g.row(y, 2, "KKKKKKKK")
        g.row(16, 2, "K KK KK ")
    else:
        for y in range(top, 16):
            g.put(1, y, "k")
            g.put(10, y, "k")
        g.row(16, 1, "k        k")


def _helm(g: _Grid, back: bool, kind: str) -> None:
    """The head, rows 1 to 6: a great helm with a plume, horned, winged, or a hood."""
    if kind == "hood":
        g.row(3, 4, "KKKK")
        g.row(4, 3, "KKKKKK")
        g.row(5, 3, "KKKKKK" if back else "KOOOOK")
        g.row(6, 3, "kKKKKk" if back else "KOddOK")
        g.row(2, 5, "KK")
        return
    if kind == "robe":                                           # a cleric's or mage's cowl
        g.row(3, 4, "RRRR")
        g.row(4, 3, "RRRRRR")
        g.row(5, 3, "RRRRRR" if back else "RSSSSR")
        g.row(6, 3, "rRRRRr" if back else "RSOOSR")
        g.row(2, 5, "RR")
        return
    g.row(3, 4, "AAAa")
    g.row(4, 3, "aAAAad")
    g.row(5, 3, "aAAAad" if back else "aOOOOd")
    g.row(6, 4, "Aaad")
    if kind == "horned":
        g.row(2, 2, "Y")
        g.row(3, 2, "YY")
        g.row(2, 9, "Y")
        g.row(3, 8, "YY")
    elif kind == "winged":
        g.row(3, 2, "AA")
        g.row(4, 2, "A")
        g.row(3, 8, "AA")
        g.row(4, 9, "A")
    if kind != "horned":
        g.row(1, 7, "PPp")
        g.row(2, 5, "PPPpp")
        g.row(3, 8, "pp")


def _body(g: _Grid, back: bool, trim: bool = True, cloth: str = "C", legs: bool = True) -> None:
    """Shoulders to feet, rows 7 to 17, in armour."""
    g.row(7, 2, "aAAAAAad")
    g.row(8, 2, "aAAAAAad" if not back else "aAAaaAad")
    g.row(9, 2, ("aAaYYaad" if trim else "aAAAAaad") if not back else "aAAdaAad")
    g.row(10, 2, "aAAAAaad" if not back else "aAAdaAad")
    g.row(11, 2, "d AAAa d")
    g.row(12, 3, "LLYYLL" if trim and not back else "LLLLLL")
    g.row(13, 3, cloth + "a" + cloth * 2 + "a" + cloth)
    if legs:
        g.row(14, 3, "aA" + cloth * 2 + "Aa")
        g.row(15, 3, "aA  Aa")
        g.row(16, 3, "aA  Aa")
        g.row(17, 2, "ddd  ddd")


def _robe(g: _Grid, back: bool) -> None:
    """A long robe from the shoulders to the ground, with a gold sash."""
    g.row(7, 2, "rRRRRRRr")
    for y in range(8, 12):
        g.row(y, 2, "rRRRRRRr")
    g.row(9, 2, "rRRYYRRr" if not back else "rRRRRRRr")
    g.row(11, 1, "S" if not back else "r")
    g.row(11, 10, "S" if not back else "r")
    g.row(12, 3, "YYYYYY" if not back else "rRRRRr")
    for y in range(13, 17):
        g.row(y, 2, "rRRRRRRr")
    g.row(16, 2, "rRrRRrRr")
    g.row(17, 2, "rr    rr")


def _light(g: _Grid, back: bool) -> None:
    """A leather body for scouts and thieves: belts, a tunic, boots."""
    g.row(7, 3, "KKKKKK")
    for y in range(8, 12):
        g.row(y, 3, "CCCCCC")
    if not back:
        g.row(8, 3, "CLCCCC")
        g.row(9, 3, "CCLCCC")
        g.row(10, 3, "CCCLCC")
    g.put(2, 9, "C")
    g.put(9, 9, "C")
    g.put(2, 11, "S")
    g.put(9, 11, "S")
    g.row(12, 3, "LLLLLL")
    g.row(13, 3, "CCCCCC")
    g.row(14, 3, "LL  LL")
    g.row(15, 3, "LL  LL")
    g.row(16, 3, "LL  LL")
    g.row(17, 2, "ddd  ddd")


def _shield(g: _Grid, back: bool, kind: str = "kite") -> None:
    """A shield on the left arm: a kite with a cross, a round gold one, or a tall dark one."""
    if back:
        g.col(1, 8, 13, "L")
        g.col(0, 9, 12, "a")
        return
    if kind == "round":
        g.row(9, 0, " YY")
        g.row(10, 0, "YAYY")
        g.row(11, 0, "YYAY")
        g.row(12, 0, " YY")
    elif kind == "tower":
        for y in range(7, 15):
            g.row(y, 0, "aAa")
        g.row(10, 0, "aYa")
    else:
        g.row(8, 0, "aAa")
        g.row(9, 0, "AYA")
        g.row(10, 0, "YYY")
        g.row(11, 0, "AYA")
        g.row(12, 0, "aAa")
        g.row(13, 1, "a")


def _weapon(g: _Grid, back: bool, kind: str) -> None:
    """What the right hand holds, at the right edge."""
    if kind == "sword":
        g.col(10, 4, 10, "W")
        g.row(11, 9, "YYY")
        g.put(10, 12, "L")
    elif kind == "greatsword":
        g.col(10, 0, 10, "W")
        g.col(11, 1, 9, "a")
        g.row(11, 9, "YYY")
        g.col(10, 12, 13, "L")
    elif kind == "spear":
        g.col(10, 2, 17, "w")
        g.row(0, 10, "W")
        g.row(1, 9, "WWW")
    elif kind == "halberd":
        g.col(10, 1, 17, "w")
        g.row(0, 10, "W")
        g.row(2, 11, "W")
        g.row(3, 11, "W")
        g.row(2, 8, "WW")
        g.row(3, 8, "WW")
        g.row(4, 9, "W")
    elif kind == "axe":
        g.col(10, 3, 15, "w")
        g.row(3, 8, "WW WW")
        g.row(4, 8, "WWWWW")
        g.row(5, 8, "WW WW")
    elif kind == "bow":
        for y, x in ((5, 10), (6, 11), (7, 11), (8, 11), (9, 11), (10, 11), (11, 11), (12, 10)):
            g.put(x, y, "w")
        g.col(10, 6, 11, "a")
        if back:
            g.col(2, 6, 11, "L")
            g.row(5, 2, "W")
    elif kind == "staff":
        g.col(10, 3, 17, "w")
        g.row(0, 9, " Y ")
        g.row(1, 9, "Y Y")
        g.row(2, 9, " Y ")
    elif kind == "fire":
        if not back:
            g.row(9, 10, "gG")
            g.row(10, 10, "GG")
            g.row(11, 10, "g")
        else:
            g.col(1, 8, 12, "Y")
    elif kind == "daggers":
        g.put(1, 12, "W")
        g.put(0, 13, "W")
        g.put(10, 12, "W")
        g.put(11, 13, "W")


def _knight(back: bool, helm: str, weapon: str, shield: str | None = None, cloak: bool = False,
            trim: bool = True) -> tuple[str, ...]:
    g = _Grid()
    if cloak:
        _cloak(g, back)
    _body(g, back, trim)
    if cloak and back:
        _cloak(g, back)
    _helm(g, back, helm)
    _weapon(g, back, weapon)
    if shield:
        _shield(g, back, shield)
    return g.rows()


def _robed(back: bool, weapon: str, hood: str = "robe") -> tuple[str, ...]:
    g = _Grid()
    _robe(g, back)
    _helm(g, back, hood)
    _weapon(g, back, weapon)
    return g.rows()


def _scout(back: bool, weapon: str, cloak: bool = True) -> tuple[str, ...]:
    g = _Grid()
    if cloak:
        _cloak(g, back)
    _light(g, back)
    if cloak and back:
        _cloak(g, back)
    _helm(g, back, "hood")
    _weapon(g, back, weapon)
    return g.rows()


MW = 16                          # mounted sprites are wider, so the horse shows past its rider

HORSE_FRONT = ("............h...",       # rows 5 to 17: its head up to the right, a cloth over its back
               "...........MHHh.",
               "...........MHHHH",
               "...........MHHOh",
               "..........MHH...",
               "..hHHHHHHHHHH...",
               ".MHHHBBBBBBHH...",
               "MMhHHBBBBBBHh...",
               "M..hHBYBBYBHh...",
               "....H.h...H.h...",
               "....H.h...H.h...",
               "....H.h...H.h...",
               "...dd.d..dd.d...")
HORSE_BACK = ("............hh..",        # going away: its head beyond, its tail towards us
              "............HH..",
              "...........MHH..",
              "...........MH...",
              "..........MH....",
              "..hHHHHHHHHHh...",
              "MMHHHBBBBBBHH...",
              "MMMHHBBBBBBHh...",
              ".MMhHBBBBBBHh...",
              "..M.H.h...H.h...",
              "....H.h...H.h...",
              "....H.h...H.h...",
              "...dd.d..dd.d...")


def _horse(g: _Grid, back: bool) -> None:
    """A horse under a rider, rows 5 to 17."""
    for i, line in enumerate(HORSE_BACK if back else HORSE_FRONT):
        g.row(5 + i, 0, line.replace(".", " "))


def _rider(g: _Grid, back: bool, helm: str = "great", dx: int = 1) -> None:
    """A rider on the horse's back, ``dx`` to the right of a figure on foot and a row higher."""
    head = _Grid()
    _helm(head, back, helm)
    for y in range(0, 7):
        for x in range(FW):
            if head.g[y][x] != ".":
                g.put(x + dx, y - 1, head.g[y][x])
    g.row(6, 3 + dx, "aAAAad")
    g.row(7, 3 + dx, "aAYYad" if not back else "aAAaad")
    g.row(8, 3 + dx, "aAAAad")
    g.row(9, 3 + dx, "LaLLaL")
    g.put(2 + dx, 8, "a")
    g.put(9 + dx, 8, "d")


def _cavalier(back: bool) -> tuple[str, ...]:
    g = _Grid(MW)
    _horse(g, back)
    _rider(g, back)
    g.col(2, 0, 12, "w")                                 # a lance held up on the left
    g.row(0, 2, "W")
    g.row(1, 1, "WWW")
    return g.rows()


def _flier(back: bool) -> tuple[str, ...]:
    g = _Grid(MW)
    _horse(g, back)
    for y, text in ((2, "Ff"), (3, "FFf"), (4, "FFFf"), (5, "fFFFf"), (6, " fFFFf"), (7, "  fFf"), (8, "   f")):
        g.row(y, 0, text)                                # the near wing, raised
    for y, text in ((0, "   F"), (1, "  FF"), (2, " FFf"), (3, "FFf")):
        g.row(y, 10, text)                               # the far wing, beyond the head
    _rider(g, back)
    g.col(3, 0, 11, "w")                                 # a lance
    g.row(0, 3, "W")
    return g.rows()


def _hero(back: bool) -> tuple[str, ...]:
    """A hero: gilded plate, a cape, a kite shield with a gold cross, a sword, and a visor that
    glows (``V``)."""
    g = _Grid()
    _cloak(g, back)
    _body(g, back, True)
    if back:
        _cloak(g, back)
        g.row(7, 2, "EKKKKKKE")
    else:
        g.row(7, 2, "EAAAAAAE")
        g.row(9, 2, "aAaEEaad")
        g.row(12, 3, "LLEELL")
        g.row(13, 3, "BaBBaB")
    _helm(g, back, "great")
    if not back:
        g.row(5, 3, "aVVVVd")
        g.row(3, 4, "AEEa")
    else:
        g.row(3, 4, "AEEa")
    _weapon(g, back, "sword")
    _shield(g, back, "kite")
    if not back:
        g.row(9, 0, "AEA")
        g.row(10, 0, "EEE")
        g.row(11, 0, "AEA")
    return g.rows()


GRIFFON_FRONT = ("............HH..",     # rows 5 to 17: an eagle's head and talons, a lion's back and tail
                 "...........HHHQ.",
                 "...........HOHQQ",
                 "..........hHHH..",
                 "..........HHH...",
                 "..NNNNNNHHHHh...",
                 "nnNNNNNHHHHHH...",
                 "n.nNNNNhHHHHh...",
                 "n..NnNNhHhHh....",
                 "...N.n...Q.Q....",
                 "...N.n...Q.Q....",
                 "..nn.n..QQ.QQ...",
                 "................")
GRIFFON_BACK = ("............hh..",
                "............HH..",
                "...........HHH..",
                "..........hHH...",
                "..........HH....",
                "..NNNNNNHHHHh...",
                "nnNNNNNNHHHHH...",
                "nnnNNNNNhHHHh...",
                "n.nNnNNNhHhh....",
                "...N.n...Q.Q....",
                "...N.n...Q.Q....",
                "..nn.n..QQ.QQ...",
                "................")
HAWK_FRONT = (".........AAA....",        # rows 5 to 17: a great hawk with an armoured head
              "........AAOAQ...",
              "........AAAQQ...",
              "........hHH.....",
              ".......hHHH.....",
              "...hHHHHHHHh....",
              "..hHHEHHHHh.....",
              ".hhHHHHHHh......",
              "hh..hHHHh.......",
              "fh...Q.Q........",
              ".....Q.Q........",
              "....QQ.QQ.......",
              "................")
HAWK_BACK = (".........hh.....",
             ".........HH.....",
             "........AAA.....",
             "........hHH.....",
             ".......hHHH.....",
             "...hHHHHHHHh....",
             "..hHHHHHHHh.....",
             "hhhHHHHHHh......",
             "hhh.hHHHh.......",
             "fh...Q.Q........",
             ".....Q.Q........",
             "....QQ.QQ.......",
             "................")


def _mount(g: _Grid, art: tuple[str, ...]) -> None:
    for i, line in enumerate(art):
        g.row(5 + i, 0, line.replace(".", " "))


def _wings(g: _Grid, barred: bool = False) -> None:
    """Great wings spread wide: the near one up to the left, the far one beyond the rider."""
    near = ((0, "F"), (1, "FF"), (2, "FFf"), (3, "FFFf"), (4, "fFFFf"), (5, " fFFFf"), (6, "  fFFf"),
            (7, "   fFf"), (8, "    f"))
    for y, text in near:
        g.row(y, 0, text.replace("F", "f") if barred and y % 2 else text)
    for y, text in ((0, "    F"), (1, "   FF"), (2, "  FFf"), (3, " FFf"), (4, "FFf")):
        g.row(y, 10, text.replace("F", "f") if barred and y % 2 else text)


def _griffon(back: bool) -> tuple[str, ...]:
    g = _Grid(MW)
    _mount(g, GRIFFON_BACK if back else GRIFFON_FRONT)
    _wings(g)
    _rider(g, back, "winged")
    g.col(3, 1, 5, "W")                                  # a sword raised high
    g.row(0, 3, "W")
    g.row(6, 2, "EEE")
    return g.rows()


def _sentinel(back: bool) -> tuple[str, ...]:
    g = _Grid(MW)
    _mount(g, HAWK_BACK if back else HAWK_FRONT)
    _wings(g, barred=True)
    _rider(g, back, "great")
    for y, x in ((2, 11), (3, 12), (4, 12), (5, 12), (6, 12), (7, 11)):
        g.put(x, y, "E")                                 # a gilded bow drawn
    g.col(11, 3, 6, "a")
    return g.rows()


@dataclass
class Faction:
    """A look for one side: ``sprites`` maps each job to ``(front, back)`` and ``palette`` says
    what each letter in them is. Sprites can be any size (mounted ones are wider)."""
    name: str
    title: str
    palette: dict[str, str]
    sprites: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = field(default_factory=dict)


def _build(parts: dict) -> dict:
    return {job: (fn(False), fn(True)) for job, fn in parts.items()}


#: The factions: ``"white"`` and ``"black"``.
FACTIONS: dict[str, Faction] = {
    "white": Faction("white", "The white knights", WHITE, _build({
        "knight": lambda b: _knight(b, "great", "sword", "kite"),
        "soldier": lambda b: _knight(b, "winged", "spear", "round"),
        "fighter": lambda b: _knight(b, "great", "axe", trim=False),
        "swordsman": lambda b: _knight(b, "great", "greatsword"),
        "archer": lambda b: _scout(b, "bow", cloak=False),
        "mage": lambda b: _robed(b, "fire"),
        "cleric": lambda b: _robed(b, "staff"),
        "thief": lambda b: _scout(b, "daggers"),
        "cavalier": _cavalier,
        "flier": _flier,
        "hero": _hero,
        "pegasus": _flier,
        "griffon": _griffon,
        "sentinel": _sentinel,
    })),
    "black": Faction("black", "The black knights", BLACK, _build({
        "knight": lambda b: _knight(b, "great", "spear", "tower", cloak=True, trim=False),
        "soldier": lambda b: _knight(b, "great", "halberd", cloak=True, trim=False),
        "fighter": lambda b: _knight(b, "horned", "axe", trim=False),
        "swordsman": lambda b: _knight(b, "horned", "greatsword", cloak=True, trim=False),
        "archer": lambda b: _scout(b, "bow"),
        "mage": lambda b: _robed(b, "fire", "hood"),
        "cleric": lambda b: _robed(b, "staff", "hood"),
        "thief": lambda b: _scout(b, "daggers"),
        "cavalier": _cavalier,
        "flier": _flier,
        "hero": _hero,
    })),
}

__all__ = ["FACTIONS", "Faction", "FW", "FH", "MW", "WHITE", "BLACK"]
