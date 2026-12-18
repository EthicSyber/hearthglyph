"""Ashen Deep's abilities as ability effects (:mod:`hearthglyph.term.abilityfx`): what each one
looks and sounds like when it's cast, as data you can change, save and edit in
``hearthglyph fxedit``.

:func:`look_for` works a look out from what an ability is, the way the battle stage
(:mod:`.battlefx`) picks its effects: fire flies and bursts, bolt comes down as a beam of lightning,
holy strikes as light, blows strike in steel, healing glows green, buffs glow in their status's
colour, hexes fly in theirs. :data:`LOOKS` holds looks made by hand for particular abilities, and
a folder of ``<key>.json`` files made in the FX editor comes before both::

    look = look_for("ember")                          # or look_for(ABILITIES["ember"])
    Cast(look, caster, target, particles=fx, on_event=landed)
    save_looks(["ember", "frost"], "my-looks")        # then: hearthglyph fxedit my-looks/ember.json
    look_for("ember", folder="my-looks")              # your edited one

Every look sends a ``"hit"`` event when it lands, so a game knows when to take the damage off or
put the healing on. A look is between one caster and one target: for an ability with many
targets, play one :class:`~hearthglyph.term.abilityfx.Cast` for each.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from ..errors import Registry
from ..term.abilityfx import ELEMENT_FX, AbilityFX
from .rpg import ABILITIES, STATUSES, Ability

#: The effects core's element for each of Ashen Deep's (``"none"`` has none).
ELEMENT_OF: dict[str, str] = {"fire": "fire", "ice": "ice", "bolt": "lightning", "holy": "light",
                              "poison": "poison"}

#: The element a status ability looks like when it's cast at a foe.
STATUS_ELEMENT: dict[str, str] = {"poison": "poison", "sleep": "shadow", "blind": "shadow", "slow": "ice"}

#: Statuses that help, which glow on whoever gets them.
BUFFS = ("protect", "shell", "haste", "regen", "defend")

#: Colours (bright to dark) for blows with no element, and for healing.
STEEL = ["#ffffff", "#e0e4ea", "#9aa4b0", "#4a5060"]
HEALING = ["#f0fff0", "#a8f0a0", "#5ac86a", "#1a5a2a"]

#: Looks made by hand for particular abilities, by key; they come before the worked-out ones.
LOOKS: Registry = Registry("ability look")


def look_kind(ability: Ability | str) -> tuple[str, str]:
    """``(element, kind)`` for an ability: an element of
    :data:`~hearthglyph.term.abilityfx.ELEMENTS` (or ``"steel"``, ``"healing"``, ``"drain"``) and
    a kind of :data:`~hearthglyph.term.abilityfx.KINDS`."""
    ab = ABILITIES[ability] if isinstance(ability, str) else ability
    element = ELEMENT_OF.get(ab.element, "")
    many = ab.target in ("enemies", "allies")
    if ab.kind == "magic":
        if many:
            return element or "light", "burst"
        if element == "lightning":
            return element, "beam"
        if element == "light":
            return element, "strike"
        return element or "light", "bolt"
    if ab.kind == "drain":
        return "drain", "beam"
    if ab.kind == "physical":
        if ab.status in ELEMENT_OF:
            return ELEMENT_OF[ab.status], "strike"
        return element or "steel", "strike"
    if ab.kind in ("heal", "revive"):
        return ("light" if ab.kind == "revive" else "healing"), "aura"
    if ab.kind == "steal":
        return "wind", "strike"
    if ab.kind == "status":
        if ab.status in BUFFS or ab.target in ("ally", "allies", "self"):
            return "light", "aura"
        return STATUS_ELEMENT.get(ab.status or "", "shadow"), "burst" if many else "bolt"
    return element or "light", "bolt"


def _on_target(look: AbilityFX) -> AbilityFX:
    """An aura made to glow on the target (an ally being healed) rather than the caster."""
    for ph in look.phases:
        for c in ph.cues:
            if c.get("at") == "caster":
                c["at"] = "target"
            for key in ("flash", "tint"):
                if isinstance(c.get(key), dict) and c[key].get("who") == "caster":
                    c[key]["who"] = "target"
    return look


def worked_out(ability: Ability | str) -> AbilityFX:
    """The look :func:`look_for` works out for an ability (ignoring :data:`LOOKS` and folders)."""
    ab = ABILITIES[ability] if isinstance(ability, str) else ability
    element, kind = look_kind(ab)
    if element == "steel":
        look = ELEMENT_FX["earth"]["strike"].recolor(STEEL)
    elif element == "healing":
        look = ELEMENT_FX["light"]["aura"].recolor(HEALING)
    elif element == "drain":
        look = ELEMENT_FX["shadow"]["beam"].copy()
        for cue in look.phase("linger").cues:        # what's drained drifts back to the caster
            if cue.get("particles"):
                cue["at"] = "target"
                cue["changes"]["add_behaviours"] = [{"Attract": {"target": "caster", "strength": 70}}]
    else:
        look = ELEMENT_FX[element][kind].copy()
    if kind == "aura":
        if ab.kind == "status" and ab.status in STATUSES:
            color = STATUSES[ab.status][1]
            look = look.recolor(["#ffffff", color, color, "#3a3028"], tint=color)
        for ph in look.phases:                        # an aura lands as it glows
            for c in ph.cues:
                if c.get("event") == "buff":
                    c["event"] = "hit"
        if ab.target != "self":
            look = _on_target(look)
    look.name = ab.name
    return look


def look_for(ability: Ability | str, folder: Any = None) -> AbilityFX:
    """The look of an ability (a key or an :class:`~hearthglyph.realm.rpg.Ability`): ``folder``'s
    ``<key>.json`` when there is one, then :data:`LOOKS`, then :func:`worked_out`. Always a copy,
    to change as you like.

    :raises CorruptSaveError: the folder's file isn't an ability effect
    """
    ab = ABILITIES[ability] if isinstance(ability, str) else ability
    if folder is not None:
        path = Path(folder) / f"{ab.key}.json"
        if path.is_file():
            return AbilityFX.load(path)
    if ab.key in LOOKS:
        return LOOKS[ab.key].copy()
    return worked_out(ab)


def save_looks(abilities: Iterable[Ability | str], folder: Any, replace: bool = False) -> list[Path]:
    """Write each ability's look to ``folder/<key>.json`` (leaving ones already there, unless
    ``replace``), to edit in ``hearthglyph fxedit``. Returns the files written."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for a in abilities:
        ab = ABILITIES[a] if isinstance(a, str) else a
        path = folder / f"{ab.key}.json"
        if replace or not path.exists():
            out.append((LOOKS[ab.key].copy() if ab.key in LOOKS else worked_out(ab)).save(path))
    return out
