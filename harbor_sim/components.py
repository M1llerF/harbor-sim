"""Game data transcribed from the rulebook and the component photos."""

from __future__ import annotations

from enum import Enum


class Color(str, Enum):
    WHITE = "white"
    GREEN = "green"
    RED = "red"
    BLUE = "blue"
    YELLOW = "yellow"

    # Enum hashes in Python, and every Counter keyed by colour paid for it on each lookup.
    __hash__ = str.__hash__

    @property
    def short(self) -> str:
        return self.value[0].upper()


COLORS: tuple[Color, ...] = tuple(Color)


class PlayerColor(str, Enum):
    ORANGE = "orange"
    PURPLE = "purple"
    TEAL = "teal"
    PINK = "pink"
    BLACK = "black"


PLAYER_COLORS: tuple[PlayerColor, ...] = tuple(PlayerColor)

FACTORY_TRACK_COSTS: tuple[int, ...] = (0, 6, 9, 12)
FACTORY_STORAGE_PER_FACTORY = 2
FACTORY_LOT_PRICES: tuple[int, ...] = (1, 2, 3, 4)

WAREHOUSE_TRACK_COSTS: tuple[int, ...] = (0, 4, 5, 6, 7)
HARBOR_STORAGE_PER_WAREHOUSE = 1
HARBOR_LOT_PRICES: tuple[int, ...] = (2, 3, 4, 5, 6)

MAX_FACTORIES = len(FACTORY_TRACK_COSTS)
MAX_WAREHOUSES = len(WAREHOUSE_TRACK_COSTS)
STARTING_CONTAINER_LOT = 2

SHIP_CAPACITY = 5

BANK_LOT_COUNT = 3
BANK_START_CASH: tuple[int, ...] = (1, 2, 3)
BANK_START_CONTAINERS: tuple[int, ...] = (2, 1, 0)

LOAN_AMOUNT = 10
LOAN_INTEREST = 1
MAX_LOANS = 2
LOAN_CARDS = 10
LOAN_END_PENALTY = LOAN_AMOUNT + LOAN_INTEREST

STARTING_CASH = 20
STARTING_BLUFF_CARDS = 2
UNION_WAGE = 1
ACTIONS_PER_TURN = 2

SUPPORTED_PLAYER_COUNTS = (3, 4, 5)
AUCTION_TOKENS = {3: 1, 4: 1, 5: 2}
WAREHOUSE_SUPPLY = {3: 12, 4: 16, 5: 20}
FACTORIES_PER_COLOR = {3: 2, 4: 3, 5: 4}
CONTAINERS_PER_COLOR = {
    "short":    {3: 9,  4: 11, 5: 13},
    "standard": {3: 11, 4: 14, 5: 17},
    "extended": {3: 12, 4: 16, 5: 20},
}

# Card rows are worth $10, two-value ($10 or $5), $6, $4, $2.
SCORING_ROW_VALUES = (10, None, 6, 4, 2)
TWO_VALUE_FULL = 10
TWO_VALUE_PARTIAL = 5

# The five cards are the five rotations of one colour cycle. All five were checked
# against the physical cards (2026-12-22). The physical cards are numbered by
# shift 0, 1, 2, 3, 4; this tuple keeps its historical order (0, 1, 3, 2, 4)
# because cards are dealt with rng.sample, and reordering would change every
# seeded deal.
_CYCLE = (Color.WHITE, Color.GREEN, Color.RED, Color.BLUE, Color.YELLOW)
SCORING_CARDS: tuple[tuple[Color, ...], ...] = tuple(
    _CYCLE[shift:] + _CYCLE[:shift] for shift in (0, 1, 3, 2, 4))
SCORING_CARDS_VERIFIED = (True, True, True, True, True)
