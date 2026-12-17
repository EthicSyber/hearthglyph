"""Conversations that branch: what someone says, the answers you can give, and what those
answers do.

A conversation is plain data (JSON in a map file), a set of named nodes::

    {"start": "hello",
     "nodes": {
       "hello": {"say": "Lost, are you? The mine's no place for a little flame.",
                 "choices": [
                   {"text": "What happened down there?", "go": "story"},
                   {"text": "I could use a hand. (✦ 20)", "if": {"money": 20},
                    "do": [{"pay": 20}, {"give": "potion", "count": 2}], "go": "thanks"},
                   {"text": "Goodbye."}]},
       "story": {"say": ["The Foreman woke.", "Nobody's come up since."],
                 "do": {"set": "heard_story"}, "next": "hello"},
       "thanks": {"say": "Take these. And mind the lava."}}}

A node ``say``\\s a line (or several, shown as paragraphs), then offers its ``choices``; a node
without choices goes on to ``next``, or ends. A choice with no ``go`` ends the conversation.
``branch`` sends you elsewhere as soon as you arrive: the first entry whose ``if`` holds wins
(``[{"if": {"flag": "met"}, "go": "again"}]``). ``do`` runs effects, on a node when you reach it
and on a choice when you pick it.

Conditions (``if``) — a dict, every key of which must hold, or a list of such dicts (all):
``{"flag": "name"}`` (set and true), ``{"flag": "name", "is": value}``, ``{"not": cond}``,
``{"any": [conds]}``, ``{"all": [conds]}``, ``{"item": "potion", "count": 2}``, ``{"money": 50}``,
``{"quest": "key", "is": "new" | "active" | "ready" | "done"}``, ``{"level": 3}`` (the party's
best), ``{"seen": "node"}`` (seen this node of this person's before), ``{"met": true}`` (talked
to them before), ``{"defeated": "The Rat King"}`` (the party has beaten that named foe).

Effects (``do``) — one dict or a list: ``{"set": "flag"}`` or ``{"set": {"flag": value}}``,
``{"clear": "flag"}``, ``{"give": "item", "count": 1}``, ``{"take": "item", "count": 1}``,
``{"pay": 20}`` (a choice with ``pay`` is only offered when you can afford it), ``{"earn": 20}``,
``{"heal": true}``, ``{"quest": "key"}`` (accept) or ``{"quest": "key", "do": "turn_in"}``,
``{"learn": "ability"}`` (every hero learns it; ``"who"`` names one hero, or a job), and
three that close the conversation and open something: ``{"shop": true}`` (theirs, or a shop's key),
``{"inn": 25}``, ``{"fight": ["goblin", "goblin"], "won": "flag"}``.

In any text, ``{name}`` is who you're talking to, ``{hero}`` the party's leader, ``{money}`` what
the party holds and ``{currency}`` its name.

:class:`Conversation` walks a conversation against a :class:`Context` (what the party has and
can do); :func:`check_dialogue` explains anything wrong with one.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

__all__ = ["Conversation", "Context", "PartyContext", "Choice", "check_dialogue", "CONDITIONS", "EFFECTS", "OPENERS",
           "flag_store", "from_lines"]

#: Every condition key, and every effect.
CONDITIONS = ("flag", "is", "not", "any", "all", "item", "count", "money", "quest", "level", "seen", "met",
              "defeated")
EFFECTS = ("set", "clear", "give", "take", "count", "pay", "earn", "heal", "quest", "do", "learn", "who", "shop",
           "inn", "fight", "won")
#: Effects that end the conversation and open something else.
OPENERS = ("shop", "inn", "fight")
QUEST_STATES = ("new", "active", "ready", "done")
LIMIT = 200                                      # steps through nodes without a choice before giving up


class Context(Protocol):
    """What a conversation needs to know and change (the realm's :class:`Adventure` gives one)."""

    def flag(self, name: str) -> Any: ...
    def set_flag(self, name: str, value: Any) -> None: ...
    def count(self, item: str) -> int: ...
    def money(self) -> int: ...
    def quest_status(self, key: str) -> str: ...
    def level(self) -> int: ...
    def give(self, item: str, n: int) -> str: ...
    def take(self, item: str, n: int) -> bool: ...
    def pay(self, n: int) -> bool: ...
    def earn(self, n: int) -> str: ...
    def heal(self) -> str: ...
    def quest(self, key: str, action: str) -> list[str]: ...
    def words(self) -> dict[str, str]: ...


def flag_store(flags: dict[str, Any]) -> dict[str, Any]:
    """The part of a world's flags conversations keep theirs in."""
    return flags.setdefault("story", {})


def from_lines(lines: list[str]) -> dict[str, Any]:
    """A conversation that just says ``lines`` (how people without one speak)."""
    return {"start": "hello", "nodes": {"hello": {"say": list(lines) or ["..."]}}}


@dataclass
class Choice:
    """An answer on offer: its text, and the raw choice it came from."""
    text: str
    raw: dict[str, Any]
    index: int


@dataclass
class Conversation:
    """Walks one person's conversation. ``node`` is where it is; :attr:`text` what they say
    there and :attr:`choices` what you can answer; :meth:`choose` answers. ``messages`` gathers
    what happened (items got, money paid), and ``opened`` what to open when it ends
    (``("shop", key)``, ``("inn", price)``, ``("fight", monsters, flag)``)."""
    tree: dict[str, Any]
    ctx: Any
    person: str = ""
    node: str | None = None
    messages: list[str] = field(default_factory=list)
    opened: tuple | None = None
    on_effect: Callable[[dict], None] | None = None

    def __post_init__(self) -> None:
        if self.person and self.met_key() not in self._store:
            self._first = True
        else:
            self._first = False
        self.goto(self.tree.get("start") or next(iter(self.tree.get("nodes") or {}), None))
        if self.person:
            self._store[self.met_key()] = True

    # ------------------------------------------------------------------ state
    @property
    def _store(self) -> dict[str, Any]:
        return getattr(self.ctx, "story", {})

    def met_key(self) -> str:
        return f"met:{self.person}"

    def seen_key(self, node: str) -> str:
        return f"seen:{self.person}:{node}"

    @property
    def done(self) -> bool:
        return self.node is None or self.opened is not None

    def _node(self) -> dict[str, Any]:
        return (self.tree.get("nodes") or {}).get(self.node or "", {}) if self.node else {}

    # ------------------------------------------------------------ conditions
    def holds(self, cond: Any) -> bool:
        """Whether a condition holds now."""
        if cond is None:
            return True
        if isinstance(cond, list):
            return all(self.holds(c) for c in cond)
        if not isinstance(cond, dict):
            return bool(cond)
        c = self.ctx
        for k, v in cond.items():
            if k in ("is", "count"):
                continue
            if k == "flag":
                have = c.flag(v)
                ok = (have == cond["is"]) if "is" in cond else bool(have)
            elif k == "not":
                ok = not self.holds(v)
            elif k == "any":
                ok = any(self.holds(x) for x in v)
            elif k == "all":
                ok = all(self.holds(x) for x in v)
            elif k == "item":
                ok = c.count(v) >= int(cond.get("count", 1))
            elif k == "money":
                ok = c.money() >= int(v)
            elif k == "quest":
                ok = c.quest_status(v) == cond.get("is", "done")
            elif k == "level":
                ok = c.level() >= int(v)
            elif k == "seen":
                ok = bool(self._store.get(self.seen_key(v)))
            elif k == "met":
                ok = (not self._first) == bool(v)
            elif k == "defeated":
                ok = bool(self._store.get(f"defeated:{v}"))
            else:
                ok = False
            if not ok:
                return False
        return True

    def _affordable(self, raw: dict[str, Any]) -> bool:
        effects = raw.get("do") or []
        effects = effects if isinstance(effects, list) else [effects]
        need = sum(int(e.get("pay", 0)) for e in effects if isinstance(e, dict))
        take = [(e["take"], int(e.get("count", 1))) for e in effects if isinstance(e, dict) and "take" in e]
        return self.ctx.money() >= need and all(self.ctx.count(k) >= n for k, n in take)

    # --------------------------------------------------------------- walking
    def say(self, text: str) -> str:
        """``text`` with ``{name}`` and the rest filled in."""
        words = {"name": self.person, **self.ctx.words()}
        out = text
        for k, v in words.items():
            out = out.replace("{" + k + "}", str(v))
        return out

    @property
    def text(self) -> str:
        said = self._node().get("say") or ""
        lines = said if isinstance(said, list) else [said]
        return "\n\n".join(self.say(str(x)) for x in lines)

    @property
    def choices(self) -> list[Choice]:
        """The answers on offer here (those whose conditions hold and that you can afford)."""
        node = self._node()
        out = []
        for i, raw in enumerate(node.get("choices") or []):
            if isinstance(raw, dict) and self.holds(raw.get("if")) and self._affordable(raw):
                out.append(Choice(self.say(str(raw.get("text", "…"))), raw, i))
        return out

    @property
    def ends_here(self) -> bool:
        """True when this node has no answers: it's the last thing they say (or goes on to
        ``next`` when you continue)."""
        return not self._node().get("choices")

    def goto(self, name: str | None) -> None:
        """Arrive at node ``name`` (None ends): follow its branches, run its effects."""
        steps = 0
        while name is not None and steps < LIMIT:
            steps += 1
            node = (self.tree.get("nodes") or {}).get(name)
            if node is None:
                name = None
                break
            for b in node.get("branch") or []:
                if isinstance(b, dict) and self.holds(b.get("if")) and b.get("go") != name:
                    name = b.get("go")
                    break
            else:
                break
        self.node = name
        if name is None:
            return
        self._store[self.seen_key(name)] = True
        self.run(self._node().get("do"))

    def go_on(self) -> None:
        """Continue from a node without answers: on to ``next``, or the end."""
        if self.opened is not None:
            return
        self.goto(self._node().get("next"))

    def choose(self, choice: "Choice | int") -> None:
        """Answer: run the choice's effects and go where it leads."""
        if isinstance(choice, int):
            choice = self.choices[choice]
        self.run(choice.raw.get("do"))
        if self.opened is None:
            self.goto(choice.raw.get("go"))

    # --------------------------------------------------------------- effects
    def run(self, effects: Any) -> None:
        """Run one effect or a list of them."""
        if effects is None:
            return
        for e in effects if isinstance(effects, list) else [effects]:
            if not isinstance(e, dict):
                continue
            if self.on_effect is not None:
                self.on_effect(e)
            self._one(e)

    def _one(self, e: dict[str, Any]) -> None:
        c, say = self.ctx, self.messages.append
        if "set" in e:
            values = e["set"] if isinstance(e["set"], dict) else {e["set"]: True}
            for k, v in values.items():
                c.set_flag(k, v)
        if "clear" in e:
            c.set_flag(e["clear"], None)
        if "give" in e:
            say(c.give(e["give"], int(e.get("count", 1))))
        if "take" in e and c.take(e["take"], int(e.get("count", 1))):
            say(f"Gave {int(e.get('count', 1))} {e['take']}.")
        if "pay" in e and c.pay(int(e["pay"])):
            say(f"Paid {int(e['pay'])}.")
        if "earn" in e:
            say(c.earn(int(e["earn"])))
        if e.get("heal"):
            say(c.heal())
        if "quest" in e:
            self.messages += c.quest(e["quest"], e.get("do", "accept"))
        if "learn" in e and hasattr(c, "learn"):
            self.messages += c.learn(e["learn"], e.get("who"))
        if "shop" in e:
            self.opened = ("shop", e["shop"])
        elif "inn" in e:
            self.opened = ("inn", int(e["inn"]))
        elif "fight" in e:
            self.opened = ("fight", list(e["fight"]), e.get("won"))


# ------------------------------------------------------------------- checking
def check_dialogue(tree: Any, items: "set[str] | None" = None, quests: "set[str] | None" = None,
                   shops: "set[str] | None" = None, monsters: "set[str] | None" = None) -> list[str]:
    """Everything wrong with a conversation, as ``"error: ..."``/``"warning: ..."`` lines:
    unknown nodes, effects and conditions, items, quests, shops and monsters it names (when the
    known ones are given), nodes nothing leads to, and answers that lead nowhere."""
    out: list[str] = []
    err = lambda m: out.append("error: " + m)      # noqa: E731
    warn = lambda m: out.append("warning: " + m)   # noqa: E731
    if not isinstance(tree, dict):
        return ["error: a conversation is {\"start\": ..., \"nodes\": {...}}"]
    nodes = tree.get("nodes")
    if not isinstance(nodes, dict) or not nodes:
        return ['error: a conversation needs "nodes"']
    start = tree.get("start", next(iter(nodes)))
    if start not in nodes:
        err(f"it starts at {start!r}, which isn't one of its nodes")
    for k in sorted(set(tree) - {"start", "nodes"}):
        err(f"unknown field {k!r} (a conversation has \"start\" and \"nodes\")")

    def target(where: str, go: Any) -> None:
        if go is not None and go not in nodes:
            err(f"{where} goes to {go!r}, which isn't a node")

    def cond(where: str, c: Any) -> None:
        if c is None:
            return
        if isinstance(c, list):
            for x in c:
                cond(where, x)
            return
        if not isinstance(c, dict):
            err(f"{where}: a condition is like {{\"flag\": \"met_hollis\"}}")
            return
        for k in c:
            if k not in CONDITIONS:
                err(f"{where}: unknown condition {k!r} (one of {', '.join(CONDITIONS)})")
        if "not" in c:
            cond(where, c["not"])
        for k in ("any", "all"):
            if k in c:
                if not isinstance(c[k], list):
                    err(f"{where}: {k!r} takes a list of conditions")
                else:
                    for x in c[k]:
                        cond(where, x)
        if "item" in c and items is not None and c["item"] not in items:
            err(f"{where}: unknown item {c['item']!r}")
        if "quest" in c:
            if quests is not None and c["quest"] not in quests:
                err(f"{where}: unknown quest {c['quest']!r}")
            if c.get("is", "done") not in QUEST_STATES:
                err(f"{where}: a quest is one of {', '.join(QUEST_STATES)}")
        if "seen" in c and c["seen"] not in nodes:
            err(f"{where}: 'seen' names {c['seen']!r}, which isn't a node")
        for k in ("money", "level", "count"):
            if k in c and not (isinstance(c[k], int) and c[k] >= 0):
                err(f"{where}: {k!r} must be a whole number")

    def effects(where: str, es: Any) -> None:
        if es is None:
            return
        for e in es if isinstance(es, list) else [es]:
            if not isinstance(e, dict) or not e:
                err(f"{where}: an effect is like {{\"give\": \"potion\"}}")
                continue
            for k in e:
                if k not in EFFECTS:
                    err(f"{where}: unknown effect {k!r} (one of {', '.join(x for x in EFFECTS if x not in ('count', 'do', 'won', 'who'))})")
            for k in ("give", "take"):
                if k in e and items is not None and e[k] not in items:
                    err(f"{where}: unknown item {e[k]!r}")
            for k in ("pay", "earn", "inn", "count"):
                if k in e and not (isinstance(e[k], int) and not isinstance(e[k], bool) and e[k] >= 0):
                    err(f"{where}: {k!r} must be a whole number")
            if "quest" in e:
                if quests is not None and e["quest"] not in quests:
                    err(f"{where}: unknown quest {e['quest']!r}")
                if e.get("do", "accept") not in ("accept", "turn_in"):
                    err(f"{where}: a quest effect does \"accept\" or \"turn_in\"")
            if "learn" in e:
                from .rpg import ABILITIES
                if e["learn"] not in ABILITIES:
                    err(f"{where}: unknown ability {e['learn']!r}")
                elif ABILITIES[e["learn"]].limit:
                    err(f"{where}: {e['learn']!r} is a limit move, which comes with a hero's job")
                if "who" in e and not (isinstance(e["who"], str) and e["who"]):
                    err(f"{where}: \"who\" names a hero or a job")
            if isinstance(e.get("shop"), str) and shops is not None and e["shop"] not in shops:
                err(f"{where}: unknown shop {e['shop']!r}")
            if "fight" in e:
                f = e["fight"]
                if not isinstance(f, list) or not f or not all(isinstance(m, str) for m in f):
                    err(f"{where}: \"fight\" takes a list of monsters")
                elif monsters is not None:
                    for m in f:
                        if m not in monsters:
                            err(f"{where}: unknown monster {m!r}")
            if sum(k in e for k in OPENERS) > 1:
                err(f"{where}: one effect can open only one of shop, inn or fight")

    reached: set[str] = set()
    for name, node in nodes.items():
        where = f"node {name!r}"
        if not isinstance(node, dict):
            err(f"{where} should be {{\"say\": ...}}")
            continue
        for k in sorted(set(node) - {"say", "choices", "next", "branch", "do"}):
            err(f"{where}: unknown field {k!r}")
        say = node.get("say")
        if say is not None and not isinstance(say, str) and not (isinstance(say, list) and
                                                                 all(isinstance(x, str) for x in say)):
            err(f"{where}: \"say\" is some text or a list of lines")
        if "choices" in node and "next" in node:
            warn(f"{where} has both choices and \"next\"; \"next\" is never used")
        target(where, node.get("next"))
        if node.get("next") is not None:
            reached.add(node["next"])
        effects(where, node.get("do"))
        for b in node.get("branch") or []:
            if not isinstance(b, dict) or "go" not in b:
                err(f"{where}: a branch is {{\"if\": ..., \"go\": \"node\"}}")
                continue
            cond(f"{where}'s branch", b.get("if"))
            target(f"{where}'s branch", b.get("go"))
            reached.add(b["go"])
        choices = node.get("choices")
        if choices is not None and not isinstance(choices, list):
            err(f"{where}: \"choices\" is a list")
            continue
        for i, ch in enumerate(choices or [], 1):
            cw = f"{where}, answer {i}"
            if not isinstance(ch, dict) or not isinstance(ch.get("text"), str) or not ch["text"]:
                err(f"{cw} needs some \"text\"")
                continue
            for k in sorted(set(ch) - {"text", "if", "do", "go"}):
                err(f"{cw}: unknown field {k!r}")
            cond(cw, ch.get("if"))
            effects(cw, ch.get("do"))
            target(cw, ch.get("go"))
            if ch.get("go") is not None:
                reached.add(ch["go"])
        if choices is not None and choices and all(isinstance(c, dict) and c.get("if") is not None
                                                   for c in choices):
            warn(f"{where}: every answer has a condition, so there may be none to give")
    for name in nodes:
        if name != start and name not in reached:
            warn(f"node {name!r} is never reached")
    return out


class PartyContext:
    """A :class:`Context` over the realm: the party's items and money, the world's flags and
    the quest log of an :class:`~hearthglyph.realm.ui.Adventure` (anything with ``party``,
    ``world.flags`` and ``quests``)."""

    def __init__(self, adv: Any):
        self.adv = adv
        self.story = flag_store(adv.world.flags)

    def flag(self, name: str) -> Any:
        return self.story.get(name)

    def set_flag(self, name: str, value: Any) -> None:
        if value is None:
            self.story.pop(name, None)
        else:
            self.story[name] = value

    def count(self, item: str) -> int:
        p = self.adv.party
        return p.inventory[item] + p.key_items[item]

    def money(self) -> int:
        return self.adv.party.money

    def quest_status(self, key: str) -> str:
        log = self.adv.quests
        log.update(self.adv.party)
        return log.status(key)

    def level(self) -> int:
        return max((m.level for m in self.adv.party.members), default=1)

    def give(self, item: str, n: int) -> str:
        return self.adv.party.add(item, n)

    def take(self, item: str, n: int) -> bool:
        p = self.adv.party
        bag = p.key_items if p.key_items[item] >= n else p.inventory
        if bag[item] < n:
            return False
        bag[item] -= n
        if bag[item] <= 0:
            del bag[item]
        return True

    def pay(self, n: int) -> bool:
        return self.adv.party.spend(n)

    def earn(self, n: int) -> str:
        return self.adv.party.earn(n)

    def heal(self) -> str:
        self.adv.party.rest()
        return "The party is restored."

    def learn(self, key: str, who: str | None = None) -> list[str]:
        """Heroes (all, or the one or the job named) learn an ability."""
        from .rpg import ABILITIES
        ab = ABILITIES.get(key)
        if ab is None:
            return []
        out = []
        for h in self.adv.party.members:
            if who and who.lower() not in (h.name.lower(), (h.job or "").lower()):
                continue
            if key not in h.abilities:
                h.abilities.append(key)
                out.append(f"{h.name} learns {ab.name}!")
        return out

    def quest(self, key: str, action: str) -> list[str]:
        from .quests import QUESTS
        log, party = self.adv.quests, self.adv.party
        log.update(party)
        status = log.status(key)
        if action == "turn_in":
            return log.turn_in(key, party) if status == "ready" else []
        if status != "new":
            return []
        log.accept(key)
        out = [f"New quest: {QUESTS[key].title}" if key in QUESTS else "New quest"]
        return out + [f"{t}: done already!" for t in log.update(party)]

    def words(self) -> dict[str, str]:
        p = self.adv.party
        lead = p.members[0].name if p.members else "you"
        return {"hero": lead, "money": str(p.money), "currency": p.currency.name}
