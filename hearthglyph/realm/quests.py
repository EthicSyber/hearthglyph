"""Quests: what the people of the realm ask of you, and what they give back.

A :class:`Quest` has a goal and a reward, and it lives in :data:`QUESTS`. Progress is kept in
a :class:`QuestLog`, which lives on the adventure. Goals come in three kinds:

* ``("defeat", monster_key, n)``: win battles against ``n`` of a monster
* ``("slay", entity_name)``: defeat one particular named foe on the map
* ``("find", item_key)``: hold a key item

Each quest moves through four states: ``"new"`` (not offered yet), ``"active"``, ``"ready"``
(goal met: go back to the giver) and ``"done"`` (rewarded).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from ..errors import Registry
from .bestiary import BESTIARY
from .rpg import GOLD, ITEMS, Currency, Party, gain_exp


@dataclass(frozen=True)
class Quest:
    """One task, who gives it, and what it pays."""
    key: str
    title: str
    giver: str
    summary: str
    goal: tuple
    offer: str                     # what the giver says when asking
    waiting: str                   # while the quest is active
    thanks: str                    # when you turn it in
    after: str                     # every visit afterwards
    money: int = 0
    exp: int = 0
    items: tuple[tuple[str, int], ...] = ()

    @property
    def gold(self) -> int:
        """The old name for :attr:`money`."""
        return self.money

    def goal_text(self) -> str:
        """The goal in a few words, e.g. "Defeat 4 Ember Slime"."""
        kind = self.goal[0]
        if kind == "defeat":
            name = BESTIARY[self.goal[1]].name
            return f"Defeat {self.goal[2]} {name}{'s' if self.goal[2] > 1 and not name.endswith('s') else ''}"
        if kind == "slay":
            return f"Defeat {self.goal[1]}"
        return f"Find the {ITEMS[self.goal[1]].name}"

    def reward_text(self, currency: Currency = GOLD) -> str:
        """The reward as one line (money in ``currency``)."""
        parts = [f"{n}× {ITEMS[k].name}" if n > 1 else ITEMS[k].name for k, n in self.items]
        if self.money:
            parts.append(currency.amount(self.money))
        if self.exp:
            parts.append(f"{self.exp} EXP")
        return ", ".join(parts)


QUESTS: Registry = Registry("quest")


def quest(key: str, **kw) -> Quest:
    """Register a quest."""
    q = Quest(key=key, **kw)
    QUESTS[key] = q
    return q


@dataclass
class QuestLog:
    """Quest progress for one play-through."""
    state: dict[str, str] = field(default_factory=dict)
    kills: Counter = field(default_factory=Counter)
    slain: set[str] = field(default_factory=set)

    def status(self, key: str) -> str:
        """``"new"``, ``"active"``, ``"ready"`` or ``"done"``."""
        return self.state.get(key, "new")

    def accept(self, key: str) -> None:
        """Start a quest. Kills before accepting don't count."""
        q = QUESTS[key]
        self.state[key] = "active"
        if q.goal[0] == "defeat":
            self.state[f"{key}:base"] = str(self.kills[q.goal[1]])

    def progress(self, key: str, party: Party | None = None) -> tuple[int, int]:
        """``(done, needed)`` for a quest's goal."""
        q = QUESTS[key]
        kind = q.goal[0]
        if kind == "defeat":
            base = int(self.state.get(f"{key}:base", "0"))
            return min(q.goal[2], self.kills[q.goal[1]] - base), q.goal[2]
        if kind == "slay":
            return int(q.goal[1] in self.slain), 1
        return int(bool(party and party.has_key(q.goal[1]))), 1

    def update(self, party: Party | None = None) -> list[str]:
        """Mark quests whose goal is met as ready; returns their titles."""
        newly = []
        for key, st in list(self.state.items()):
            if ":" in key or st != "active":
                continue
            done, need = self.progress(key, party)
            if done >= need:
                self.state[key] = "ready"
                newly.append(QUESTS[key].title)
        return newly

    def record_battle(self, monster_keys: list[str], slain: str | None = None,
                      party: Party | None = None) -> list[str]:
        """Count a won battle; returns progress messages for active quests."""
        self.kills.update(monster_keys)
        if slain:
            self.slain.add(slain)
        msgs = []
        for key, st in self.state.items():
            if ":" in key or st != "active":
                continue
            q = QUESTS[key]
            if q.goal[0] == "defeat" and q.goal[1] in monster_keys:
                done, need = self.progress(key)
                msgs.append(f"{q.title}: {done}/{need}")
        for title in self.update(party):
            msgs.append(f"{title}: done! Return to {next(q.giver for q in QUESTS.values() if q.title == title)}.")
        return msgs

    def turn_in(self, key: str, party: Party) -> list[str]:
        """Give the reward for a ready quest; returns messages."""
        q = QUESTS[key]
        self.state[key] = "done"
        msgs = [f"Quest complete: {q.title}"]
        if q.money:
            msgs.append(party.earn(q.money))
        for k, n in q.items:
            msgs.append(party.add(k, n))
        if q.exp:
            msgs.append(f"+{q.exp} EXP")
            for m in party.alive:
                msgs += gain_exp(m, q.exp)
        return msgs

    def active(self) -> list[str]:
        """Keys of quests in progress or ready to turn in."""
        return [k for k, st in self.state.items() if ":" not in k and st in ("active", "ready")]

    def finished(self) -> list[str]:
        """Keys of completed quests."""
        return [k for k, st in self.state.items() if ":" not in k and st == "done"]


# ----------------------------------------------------------------------- quests
quest("lantern", title="The Old Lantern", giver="Old Bram",
      summary="Bram lost his lantern fishing at Mirror Lake, north-west of Hearthstead.",
      goal=("find", "lantern"),
      offer=("Embers again, rising from the Deep. Haven't seen that in forty winters. Something down "
             "there is waking.\n\nYou'll want light before you go anywhere near it. My old lantern's out by "
             "Mirror Lake, north-west. Lost it fishing. Find it and it's yours, and come tell me."),
      waiting="Mirror Lake is north-west. Look along the shore.",
      thanks="That's the one! Keep it lit. And take these; you'll need them more than I do.",
      after="Rest by the fire whenever you pass through. And mind the dark.",
      money=40, exp=30, items=(("phoenix_ash", 1), ("potion", 2)))

quest("spores", title="Spores for Salves", giver="Mara",
      summary="Mara the herbalist needs spores from the Spore Caps in the forests to the east.",
      goal=("defeat", "fungus", 3),
      offer=("I make the salves this village runs on, and I'm out of spores. The Spore Caps in the east "
             "woods are thick with them, but they bite back.\n\nBring down three for me?"),
      waiting="Three Spore Caps. The east woods: Pinewood and Deepwood.",
      thanks="Oh, these are fat ones. Here: ethers for your mage, antidotes for everyone.",
      after="Stay out of the bogs if you can. Nothing I make cures what's in there.",
      exp=40, items=(("ether", 2), ("antidote", 3)))

quest("slimes", title="Slimes in the Wheat", giver="Tobin",
      summary="Tobin's fields in the North Fields are overrun with Ember Slimes.",
      goal=("defeat", "slime", 4),
      offer=("Slimes! In the wheat! They melt the stalks and leave the field smelling like a forge.\n\n"
             "Clear out four of the blighters and I'll make it worth your while."),
      waiting="Four Ember Slimes. They like the open fields.",
      thanks="The wheat's safe! Here, it's not much, but it's honest coin. And my wife's tonic.",
      after="Best harvest in years, if the embers stay away.",
      money=60, exp=25, items=(("tonic", 2),))

quest("shades", title="Rest for the Restless", giver="Sister Elwen",
      summary="Shades walk among the graves west of Hearthstead. Sister Elwen asks you to lay them to rest.",
      goal=("defeat", "shade", 3),
      offer=("The dead here were at peace until the embers came. Now Shades walk between the stones.\n\n"
             "Steel passes through them. Fire and holy light do not. Lay three to rest, and I'll give you "
             "the chapel's last blessing."),
      waiting="Three Shades. Use magic: Wren's fire, or Sera's Smite.",
      thanks="The graves are quiet again. Take the Dawn Charm. It's kept this chapel through worse nights.",
      after="I'll keep the candles lit for you.",
      exp=60, items=(("dawn_charm", 1),))

quest("marsh", title="What Stirs in the Marsh", giver="Wynn",
      summary="Something huge lives in the Gloam Marsh, south-west. Wynn wants it gone.",
      goal=("slay", "Bog Abomination"),
      offer=("I fish this lake for a living, but the fish have gone south to the marsh, and something "
             "down there's been eating them. And a few of my nets. And my cousin's goat.\n\n"
             "It's big, it's ugly, and it's got too many eyes. Deal with it?"),
      waiting="The Gloam Marsh is south-west, past the graves. Bring fire.",
      thanks="You actually did it! Here, frost flasks from my ice-house, and every coin I've saved.",
      after="The fish are back. My cousin wants a new goat.",
      money=100, exp=90, items=(("hi_potion", 3), ("frost_flask", 3)))

quest("warband", title="Warchief Grub", giver="Ranger Hask",
      summary="A goblin warband camps in Pinewood, north-east. Ranger Hask wants their warchief beaten.",
      goal=("slay", "Warchief Grub"),
      offer=("A goblin warband's dug in up here, led by a brute called Grub with a shaman at his ear. "
             "They've been raiding the farms.\n\nI can track them but I can't fight all of them. You can."),
      waiting="Grub's camp is in a clearing in Pinewood. He won't be alone.",
      thanks="Grub's done? Then the farms can breathe. Take my spare cloak; it's lighter than it looks.",
      after="The woods are quieter. I don't trust it.",
      money=80, exp=70, items=(("ranger_cloak", 1),))

quest("bones", title="Bones on the Road", giver="Sir Aldric",
      summary="Ash Skeletons climb out of the graves west of Hearthstead. Sir Aldric wants them put down.",
      goal=("defeat", "skeleton", 3),
      offer=("Halt, traveller. Sir Aldric, sworn to the Hearthstead watch, and these days the whole of "
             "it.\n\nSkeletons have been climbing out of the Hollow Graves and walking the west road at "
             "night. Holy light and fire break them best. Put three back in the ground and the watch "
             "will owe you."),
      waiting="Three Ash Skeletons. The Hollow Graves, west of the village, and deeper places.",
      thanks="Three fewer on the road. Take my crest; you guard this village now as much as I do.",
      after="The road is quiet. Mind the Deep, and come home.",
      money=50, exp=50, items=(("guards_crest", 1),))

quest("forge", title="Embers for the Forge", giver="Orla",
      summary="Orla the smith needs the cores of two Will-o'-Wisps from the Ashen Deep to forge dragon armour.",
      goal=("defeat", "wisp", 2),
      offer=("You're going into the Deep? Then you'll meet what lives in it. I can forge something that "
             "will stand dragon-fire, but I need wisp cores to temper it.\n\nBring down two Will-o'-Wisps "
             "and come back up."),
      waiting="Two Will-o'-Wisps. They drift in the Deep's first floor.",
      thanks="Perfect cores. Give me a moment... There. Dragonhide mail. It won't stop everything. It'll "
             "stop enough.",
      after="Go on. Bring back that crown.",
      exp=80, items=(("dragonhide", 1),))

quest("foreman", title="The Foreman", giver="Hollis",
      summary="Something the miners called the Foreman walks the deep end of the Ember Mine. Hollis wants it stopped.",
      goal=("slay", "The Foreman"),
      offer=("I kept this waystation for the miners, back when there were miners. They dug too deep, hit "
             "a seam of slag that was still warm, and the slag got up and walked.\n\nThe big one, the one "
             "they called the Foreman, keeps the rest of them working. Stop it and the mine goes quiet. "
             "Ice cracks them, if you've got any."),
      waiting="The Foreman's past the lava, at the far end of the mine. The bridge holds. Mostly.",
      thanks="It's quiet down there. First time in a year. Here, my savings, and a room's always yours.",
      after="Pip's already talking about opening the smelters again. Rest a while first.",
      money=120, exp=90, items=(("hi_potion", 2), ("frost_flask", 2)))


__all__ = ["Quest", "QuestLog", "QUESTS", "quest"]
