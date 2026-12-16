"""Shops: what a shopkeeper sells, what they buy back, and the trading itself.

A shop is data. ``stock`` lists what it sells, each item optionally held back until a quest
is done; ``buys`` lists the kinds of item it will buy back, at ``sell_rate`` of the price.
Prices come from the items themselves, and amounts are written in the party's currency.

Example::

    from hearthglyph.realm.shops import SHOPS, buy, sell

    shop = SHOPS["forge"]
    ok, message = buy(party, shop, "iron_sword")      # "Bought the Iron Sword for 160 cinders."
    ok, message = sell(party, shop, "bronze_sword")   # "Sold the Bronze Sword for 35 cinders."
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from ..errors import HearthValueError, Registry
from .rpg import ITEMS, Item, Party

GEAR = ("weapon", "armor", "accessory")


@dataclass(frozen=True)
class Shop:
    """A shopkeeper's trade."""
    key: str
    name: str                                       # "Orla's Forge"
    keeper: str                                     # the person behind the counter
    greeting: str
    stock: tuple[tuple[str, str | None], ...]       # (item, quest that must be done first, or None)
    buys: tuple[str, ...] = ("consumable", *GEAR)   # item kinds it buys back
    sell_rate: float = 0.5
    locked_note: str = ""                           # said while some stock is still held back

    def available(self, done: Callable[[str], bool] = lambda _q: True) -> list[str]:
        """The items on sale now; ``done(quest_key)`` says whether a quest is finished."""
        return [k for k, need in self.stock if need is None or done(need)]

    def locked(self, done: Callable[[str], bool] = lambda _q: True) -> list[str]:
        """Items held back until a quest is done."""
        return [k for k, need in self.stock if need is not None and not done(need)]

    def price(self, key: str) -> int:
        """What the shop asks for one."""
        return ITEMS[key].price

    def offer(self, key: str) -> int:
        """What the shop pays for one (0: it won't buy it)."""
        it = ITEMS[key]
        if it.kind not in self.buys or it.price <= 0:
            return 0
        return max(1, int(it.price * self.sell_rate))


SHOPS: Registry = Registry("shop")


def shop(key: str, name: str, keeper: str, greeting: str, stock: Iterable, **kw) -> Shop:
    """Register a shop. ``stock`` entries are item keys, or ``(item, quest)`` pairs for things
    sold only once that quest is done."""
    entries = []
    for entry in stock:
        k, need = (entry, None) if isinstance(entry, str) else entry
        if ITEMS[k].price <= 0:                  # (an unknown key raises RegistryError here)
            raise HearthValueError(f"{k!r} has no price, so a shop can't sell it", value=k)
        entries.append((k, need))
    s = Shop(key, name, keeper, greeting, tuple(entries), **kw)
    SHOPS[key] = s
    return s


def _the(it: Item) -> str:
    return it.name if it.kind == "consumable" else f"the {it.name}"


def buy(party: Party, shop: Shop, key: str, done: Callable[[str], bool] = lambda _q: True) -> tuple[bool, str]:
    """Buy one ``key`` into the pack. Returns ``(bought, message)``."""
    if key not in shop.available(done):
        return False, f"{shop.keeper} doesn't have that for sale."
    it, price = ITEMS[key], shop.price(key)
    if not party.spend(price):
        short = price - party.money
        return False, f"You need {party.currency.amount(short)} more for {_the(it)}."
    party.inventory[key] += 1
    return True, f"Bought {_the(it)} for {party.currency.amount(price)}."


def sell(party: Party, shop: Shop, key: str) -> tuple[bool, str]:
    """Sell one ``key`` from the pack (worn gear has to be taken off first)."""
    it = ITEMS[key]
    if party.inventory[key] <= 0:
        return False, f"There's no {it.name} in the pack."
    pay = shop.offer(key)
    if pay <= 0:
        what = "gear" if it.kind in GEAR else ("keepsakes" if it.kind == "key" else "that")
        return False, f"{shop.keeper} doesn't buy {what}."
    party.inventory[key] -= 1
    if party.inventory[key] <= 0:
        del party.inventory[key]
    party.earn(pay)
    return True, f"Sold {_the(it)} for {party.currency.amount(pay)}."


def sellable(party: Party, shop: Shop) -> list[str]:
    """Pack items this shop would buy, in a stable order."""
    return sorted((k for k, n in party.inventory.items() if n > 0 and shop.offer(k) > 0),
                  key=lambda k: (ITEMS[k].kind != "consumable", ITEMS[k].name))


# ------------------------------------------------------------------ Ashen Deep's shops
shop("remedies", "Mara's Remedies", "Mara",
     "Everything here grew in my garden or simmered on my stove. What ails you?",
     ["potion", "antidote", "eye_drops", "ether", "hi_potion", "phoenix_ash", "tonic"],
     buys=("consumable",))

shop("forge", "Orla's Forge", "Orla",
     "Cinders in, steel out. That's the whole trade at a forge. Have a look.",
     ["bronze_sword", "ash_wand", "leather_vest", "iron_sword", "oak_staff", "chain_mail", "ember_robe",
      "swift_boots", "hearth_ring", "fire_flask", "frost_flask",
      ("steel_sword", "forge"), ("ember_rod", "forge")],
     buys=GEAR + ("consumable",),
     locked_note="Bring me those wisp cores and the forge will run hot enough for steel and ember.")

shop("peddler", "Pip's Pack", "Pip",
     "A bit of everything the miners left behind, and most of it still works! Buy, sell, I'm not fussy.",
     ["smelling_salts", "hi_potion", "ether", "phoenix_ash", "tonic", "fire_flask", "frost_flask",
      ("slagplate", "foreman")],
     buys=GEAR + ("consumable",), sell_rate=0.6,
     locked_note="Pip pats a heavy crate. \"Plate from the old smelters. Yours once the Foreman's gone.\"")
