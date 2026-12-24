"""An offer put together from parts: what the other one should do, what you do for it, and how much time there is.

`CHOICES` is the whole list of things to ask for or to promise, with the parts that each one has. `OwnOffer` keeps what
is chosen, starts every part at something sensible for the open position, and keeps both halves of a sale the same.
The window's panel for it is gui/offer_panel.py."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Optional

from .. import components as C
from ..components import COLORS
from ..parley import NEEDS, Act, Deed, Message, Term
from ..state import GameState, Side, total
from . import wording
from .suggest import USUAL, Spot

COUNTS = (1, 2, 3)
TIMES = ((1, "next turn"), (3, "3 turns"))
MOST_BID = 25
SALE = {Deed.SELL, Deed.BUY}
PRICES = {Side.FACTORY: C.FACTORY_LOT_PRICES, Side.HARBOR: C.HARBOR_LOT_PRICES}
ANY_PRICE = tuple(sorted({*C.FACTORY_LOT_PRICES, *C.HARBOR_LOT_PRICES}))
ANSWERS = {Deed.SELL: Deed.BUY, Deed.BUY: Deed.SELL, Deed.MAKE: Deed.BUY}      # what one gives for it, unless told otherwise


@dataclass(frozen=True)
class Choice:
    """`ask` and `give` are its short names on the two sides, `parts` what else there is to choose."""
    deed: Deed
    ask: str
    give: str
    parts: tuple[str, ...] = ()


CHOICES = (
    Choice(Deed.SELL, "sell me", "sell", ("count", "color", "price", "side")),
    Choice(Deed.MAKE, "make", "make", ("count", "color")),
    Choice(Deed.BUY, "buy mine", "buy", ("count", "color", "price")),
    Choice(Deed.LOWER, "lower prices", "lower prices", ("price", "side")),
    Choice(Deed.VISIT, "visit me", "visit you"),
    Choice(Deed.SHIP, "bring to the island", "bring to the island", ("color",)),
    Choice(Deed.BID, "bid", "bid", ("price",)),
    Choice(Deed.YIELD, "not outbid me", "not outbid you"),
    Choice(Deed.SHUN, "boycott", "boycott", ("seat",)),
    Choice(Deed.PASS, "skip the Bank", "skip the Bank"),
    Choice(Deed.RUSH, "use up the supply", "use up the supply", ("color",)),
)
CHOICE = {choice.deed: choice for choice in CHOICES}


@dataclass
class Half:
    """One side of the offer. `own` names the parts that were chosen by hand."""
    deed: Optional[Deed] = None
    values: dict[str, Any] = field(default_factory=dict)
    own: set[str] = field(default_factory=set)

    @property
    def parts(self) -> tuple[str, ...]:
        return CHOICE[self.deed].parts if self.deed is not None else ()


class OwnOffer:
    def __init__(self, state: GameState, me: int, to: int):
        self.state, self.me, self.to, self.turns = state, me, to, 1
        self.ask, self.give = Half(), Half()
        self.picked = False                       # whether what is given was chosen by hand
        self.choose(self.ask, Deed.SELL if Spot(state, me, to).stock(to, Side.HARBOR) else Deed.MAKE)

    def _others(self) -> list[int]:
        return [seat for seat in range(self.state.num_players) if seat not in (self.me, self.to)]

    def choose(self, half: Half, deed: Optional[Deed]) -> None:
        """Another thing to ask for or to promise. What is given follows what is asked until it is chosen by hand."""
        self._put(half, deed)
        if half is self.give:
            self.picked = True
        elif not self.picked:
            self._put(self.give, ANSWERS.get(deed))
        self._match(self.ask)

    def _put(self, half: Half, deed: Optional[Deed]) -> None:
        half.deed, half.own = deed, set()
        half.values = {part: self._start(half, deed, part) for part in half.parts}

    def set(self, half: Half, part: str, value: Any) -> None:
        half.values[part] = value
        half.own.add(part)
        if part == "side" and "price" in half.values:
            prices = self.options(half, "price")
            half.values["price"] = min(prices, key=lambda price: abs(price - half.values["price"]))
        self._match(half)

    def _match(self, half: Half) -> None:
        """Both halves of a sale are about the same crates at the same price. What is bought is what gets made."""
        other = self.give if half is self.ask else self.ask
        sale = {half.deed, other.deed} == SALE
        for part in ("count", "color", "price"):
            if part in half.values and part in other.values and (
                    sale or part != "price" and half is self.ask and part not in other.own):
                other.values[part] = half.values[part]
        if sale:
            sold = half if half.deed is Deed.SELL else other
            if sold.values["price"] not in PRICES[sold.values["side"]]:
                sold.values["side"] = Side.HARBOR if sold.values["price"] in PRICES[Side.HARBOR] else Side.FACTORY

    def options(self, half: Half, part: str) -> tuple:
        match part:
            case "count":
                return COUNTS
            case "color":
                return COLORS
            case "side":
                return tuple(Side)
            case "seat":
                return tuple(self._others())
        if half.deed is Deed.BID:
            return tuple(range(1, MOST_BID + 1))
        return ANY_PRICE if half.deed is Deed.BUY else PRICES[half.values.get("side", Side.HARBOR)]

    def _start(self, half: Half, deed: Deed, part: str) -> Any:
        """Where a part begins: what the one who does it has, makes or carries, at a dollar less than now or the usual price."""
        doer, other = (self.to, self.me) if half is self.ask else (self.me, self.to)
        spot, owner = Spot(self.state, other, doer), other if deed is Deed.BUY else doer
        side = Side.HARBOR if spot.stock(owner, Side.HARBOR) else Side.FACTORY
        color = next(iter(spot.stock(owner, side)), self.state.players[owner].board.factories[0])
        match part:
            case "count":
                return 1
            case "side":
                return side
            case "seat":
                return self._others()[0]
            case "color":
                cargo = self.state.players[doer].ship.cargo
                if deed is Deed.SHIP and total(cargo):
                    return max(COLORS, key=lambda c: cargo[c])
                return self.state.players[doer].board.factories[0] if deed in (Deed.MAKE, Deed.RUSH) else color
        if deed is Deed.BID:
            return min(MOST_BID, max(3, 3 * total(self.state.players[other].ship.cargo)))
        now = spot.lowest(owner, side, color)
        price = USUAL[side] if now is None else now if deed is Deed.BUY else now - 1
        prices = ANY_PRICE if deed is Deed.BUY else PRICES[side]
        return min(prices, key=lambda p: abs(p - price))

    @property
    def times(self) -> tuple[int, ...]:
        """The times that this offer can have, none if it only waits for a delivery. A turn makes one container of a
        colour, so more of them take longer."""
        halves = [half for half in (self.ask, self.give) if half.deed not in (None, Deed.BID)]
        least = max((half.values["count"] for half in halves if half.deed is Deed.MAKE), default=1)
        return tuple(turns for turns, _ in TIMES if turns >= least) if halves else ()

    @property
    def time(self) -> int:
        """The time that it has: what was chosen, or the shortest one that will do."""
        return max(self.turns, min(self.times, default=1))

    def _term(self, half: Half) -> Optional[Term]:
        if half.deed is None:
            return None
        values = dict(half.values)
        if "seat" in NEEDS[half.deed] and "seat" not in values:         # all but a boycott are about the two who talk
            values["seat"] = self.me if half is self.ask else self.to
        return Term(half.deed, **values, turns=1 if half.deed is Deed.BID else self.time)

    @property
    def terms(self) -> tuple[Term, Optional[Term]]:
        return self._term(self.ask), self._term(self.give)

    @property
    def one_sale(self) -> bool:
        """Whether both halves say the same."""
        return wording.mirrored(*(replace(term, turns=1) if term is not None else None for term in self.terms))

    @property
    def missing(self) -> str:
        """Goods to be sold that are not there yet, in words, or nothing."""
        for half, seat, whose in ((self.ask, self.to, "They have"), (self.give, self.me, "You have")):
            if half.deed is Deed.SELL:
                color, side = half.values["color"], half.values["side"]
                have = self.state.players[seat].board.district(side).contents().get(color, 0)
                if have < half.values["count"]:
                    return f"{whose} {f'only {have}' if have else 'no'} {color.value} in the {side.value} store now."
        return ""

    def message(self) -> Message:
        return Message(self.me, Act.OFFER, self.to, *self.terms)
