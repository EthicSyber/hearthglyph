"""A sample roster of fighters, and their portraits.

:data:`ROSTER` holds three fighters built from the sample one, each with its own build, colours,
costumes and numbers: the Trainee (all-round), Swift (quick, light, a little less health) and
Bulwark (slow and heavy, hits hard). Games make their own rosters from fighter files; these are
for trying things out.

:func:`portrait` crops a fighter's standing picture to the head and shoulders, for menus.
"""
from __future__ import annotations

from dataclasses import replace

from .fight import TRAINEE, Box, Character
from .fightart import Art, Look, sample_art


def _costumes(art: Art, *sets: tuple[str, str]) -> Art:
    from ..term.chroma import darken
    for i, (gi, belt) in enumerate(sets, 1):
        art.costumes[f"costume {i}"] = {"b": gi, "c": darken(gi, 0.12), "d": belt}
    return art


def _swift() -> Character:
    look = Look(gi="#c8443a", gi_shade="#8a2a24", belt="#1a1a1a", hair="#c89a40", thigh=12.5, shin=12.5,
                torso=14.0, upper_arm=8.5, forearm=9.0, head=4.0)
    m = TRAINEE.moves
    moves = {**m,
             "jab": replace(m["jab"], startup=3, damage=26),
             "kick": replace(m["kick"], startup=7, damage=52, advance=0.6),
             "rush": replace(m["rush"], startup=8, damage=80, advance=2.8),
             "heavy": replace(m["heavy"], damage=95),
             "dash": replace(m["dash"], advance=3.6)}
    return replace(TRAINEE, name="Swift", moves=moves, hp=850, walk=2.0, back=1.6,
                   art=_costumes(sample_art(look), ("#3a7ac8", "#f0f0f0"), ("#2a2a2a", "#e0c040")))


def _bulwark() -> Character:
    look = Look(gi="#4a4a52", gi_shade="#2e2e34", belt="#e0a030", skin="#c08868", skin_shade="#8a5a44",
                hair="#1a1414", thigh=13.0, shin=12.5, torso=17.0, upper_arm=10.0, forearm=10.0, head=4.6)
    m = TRAINEE.moves
    moves = {**m,
             "jab": replace(m["jab"], startup=5, damage=40, hitstop=8),
             "kick": replace(m["kick"], damage=75),
             "heavy": replace(m["heavy"], damage=140, startup=16, hitstop=14),
             "charge": replace(m["charge"], damage=120, advance=2.6),
             "throw": replace(m["throw"], damage=150)}
    return replace(TRAINEE, name="Bulwark", moves=moves, hp=1200, walk=1.2, back=0.9,
                   stand_hurt=(Box(-9, 0, 18, 46),), crouch_hurt=(Box(-10, 0, 20, 30),),
                   push=Box(-7, 0, 14, 42),
                   art=_costumes(sample_art(look), ("#e8e0d0", "#c03a2a"), ("#5a3a7a", "#d0d0d0")))


def _trainee() -> Character:
    return replace(TRAINEE, art=_costumes(TRAINEE.art.copy(), ("#34508a", "#c8a040"), ("#2a2a32", "#c03a2a")))


def _warden() -> Character:
    look = Look(gi="#2a1414", gi_shade="#1a0a0a", belt="#ff7a2a", skin="#a8786a", skin_shade="#6a4a40",
                hair="#e8e0d0", thigh=14.0, shin=13.5, torso=18.0, upper_arm=10.5, forearm=10.5, head=4.8)
    m = TRAINEE.moves
    moves = {**m,
             "jab": replace(m["jab"], damage=45),
             "kick": replace(m["kick"], damage=80, advance=0.5),
             "heavy": replace(m["heavy"], damage=150),
             "rush": replace(m["rush"], damage=120, chip=16),
             "charge": replace(m["charge"], damage=130),
             "inferno": replace(m["inferno"], damage=320, meter=50)}
    return replace(TRAINEE, name="Ember Warden", moves=moves, hp=1500, walk=1.4, back=1.1,
                   stand_hurt=(Box(-9, 0, 18, 48),), crouch_hurt=(Box(-10, 0, 20, 31),), push=Box(-7, 0, 14, 44),
                   art=sample_art(look))


#: The sample roster.
ROSTER: list[Character] = [_trainee(), _swift(), _bulwark()]
#: A boss for the sample arcade ladder: big, strong, and its super costs half a meter.
BOSS: Character = _warden()


def portrait(character: Character, size: int = 18) -> list[str] | None:
    """The head and shoulders from the fighter's standing picture: ``size`` pixels square, the
    head near the top (None without pictures)."""
    art = character.art
    if art is None:
        return None
    rows = art.frames.get("idle") or art.pose_for("idle", 0)
    if not rows:
        return None
    top = next((i for i, r in enumerate(rows) if r.strip(".")), 0)
    head = rows[top:top + 6]
    cols = [x for r in head for x, ch in enumerate(r) if ch != "."]
    mid = (min(cols) + max(cols)) // 2 if cols else len(rows[0]) // 2
    left = max(0, min(len(rows[0]) - size, mid - size // 2))
    out = [r[left:left + size] for r in rows[max(0, top - 1):max(0, top - 1) + size]]
    return out + ["." * size] * (size - len(out))


__all__ = ["BOSS", "ROSTER", "portrait"]
