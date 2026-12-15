"""Built-in games. Importing this package registers them with the card table."""
from ..game import register
from .blackjack import Blackjack, BlackjackOptions
from .crazy_eights import CrazyEights
from .cribbage import Cribbage
from .euchre import Euchre
from .freecell import FreeCell
from .gin_rummy import GinRummy
from .go_fish import GoFish
from .hearts import Hearts
from .holdem import TexasHoldem
from .klondike import Klondike
from .spades import Spades
from .video_poker import JacksOrBetter
from .war import War

for _game in (TexasHoldem(), Blackjack(), JacksOrBetter(), Hearts(), Spades(), Euchre(), GinRummy(), Cribbage(), CrazyEights, GoFish,
              Klondike(draw=1), Klondike(draw=3), FreeCell(), War):
    register(_game)

__all__ = ["Blackjack", "BlackjackOptions", "CrazyEights", "Cribbage", "Euchre", "FreeCell", "GinRummy", "GoFish", "Hearts", "TexasHoldem",
           "Klondike", "Spades", "JacksOrBetter", "War"]
