"""An offer put together from parts: to whom, what they should do, what you do for it, and how much time there is.

`CHOICES` is the whole list of things to ask for or to promise, with the parts that each one has. `OwnOffer` keeps what
is chosen, starts every part at something sensible for the open position, and keeps both halves of a sale the same.
Colours and boycotted companies are tuples, any number of them can be chosen (`toggle`). No company is boycotted before
one is chosen. A price or a count may be OPEN
for the others to name, and a whole half may be `Deed.OPEN`. The time is a part like the others, as (Span, turns).
An answer to somebody's offer is put together in the same way (`counter`), and leaves nothing open.
The window's panel for it is gui/offer_panel.py."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Mapping, Optional, Union

from .. import components as C
from ..components import COLORS
from ..parley import COUNTED, LONGEST, NEEDS, OPEN, REFRAINS, Act, Deed, Message, Parley, Span, Term, held
from ..state import GameState, Side, total
from . import wording
from .suggest import USUAL, Spot

COUNTS = (1, 2, 3, 4, 5)
MOST_BID = 25
NEXT = (Span.TURNS, 1)
READY = (Span.READY, 1)
SALE = {Deed.SELL, Deed.BUY}
PRICES = {Side.FACTORY: C.FACTORY_LOT_PRICES, Side.HARBOR: C.HARBOR_LOT_PRICES}
ANY_PRICE = tuple(sorted({*C.FACTORY_LOT_PRICES, *C.HARBOR_LOT_PRICES}))
ANSWERS = {Deed.SELL: Deed.BUY, Deed.BUY: Deed.SELL, Deed.MAKE: Deed.BUY, Deed.OPEN: Deed.YIELD}      # what one gives for it at first
SEVERAL = ("color", "seat")            # parts that can have more than one value
ALL_OF, ONE_OF = False, True           # whether several companies are all boycotted, or one that the others pick


@dataclass(frozen=True)
class Choice:
    """`ask` and `give` are its short names on the two sides, `parts` what else there is to choose."""
    deed: Deed
    ask: str
    give: str
    parts: tuple[str, ...] = ()


CHOICES = (
    Choice(Deed.OPEN, "make me an offer", "let you choose"),
    Choice(Deed.SELL, "sell me", "sell", ("count", "color", "price", "side", "time")),
    Choice(Deed.MAKE, "make", "make", ("count", "color", "time")),
    Choice(Deed.BUY, "buy mine", "buy", ("count", "color", "price", "time")),
    Choice(Deed.LOWER, "lower prices", "lower prices", ("price", "side", "time")),
    Choice(Deed.VISIT, "visit me", "visit you", ("time",)),
    Choice(Deed.SHIP, "bring to the island", "bring to the island", ("color", "time")),
    Choice(Deed.BID, "bid", "bid", ("price",)),
    Choice(Deed.YIELD, "not outbid me", "not outbid you", ("time",)),
    Choice(Deed.SHUN, "boycott", "boycott", ("seat", "either", "time")),
    Choice(Deed.PASS, "skip the Bank", "skip the Bank", ("time",)),
    Choice(Deed.RUSH, "use up the supply", "use up the supply", ("color", "time")),
)
CHOICE = {choice.deed: choice for choice in CHOICES}


@dataclass(eq=False)
class Half:
    """One side of the offer. `own` names the parts that were chosen by hand."""
    deed: Optional[Deed] = None
    values: dict[str, Any] = field(default_factory=dict)
    own: set[str] = field(default_factory=set)

    @property
    def parts(self) -> tuple[str, ...]:
        return CHOICE[self.deed].parts if self.deed is not None else ()


class OwnOffer:
    def __init__(self, state: GameState, me: int, to: Union[int, Iterable[int]], later: Iterable[int] = (), busy: Mapping[int, str] = {}):
        """`later`: who hears it only in a turn of their own, so that nothing can be asked of them for this turn. `busy`:
        who cannot be asked now, and why."""
        self.busy = dict(busy)
        self.state, self.me, self.to = state, me, (to,) if isinstance(to, int) else tuple(to)
        self.first, self.later = self.to[0], frozenset(later)
        self.about: Optional[Message] = None     # the offer that this answers
        self.ask, self.give = Half(), Half()
        self.picked = False                      # whether what is given was chosen by hand
        self.swap = False                        # two sales of different goods, one each way, that have nothing to do with each other
        self.choose(self.ask, self._first_wish())

    @classmethod
    def counter(cls, state: GameState, offer: Message, later: Iterable[int] = ()) -> "OwnOffer":
        """The answer to an offer: its two halves the other way round, just as they were said. Only what they left open, or
        did not offer at all, starts at something sensible."""
        new, ask, give = cls(state, offer.to, offer.speaker, later), offer.give, offer.ask
        new.about, new.picked = offer, True
        named = lambda term: term is not None and term.deed is not Deed.OPEN  # noqa: E731
        wish = ANSWERS[give.deed] if ask is None and give.deed in SALE else new._first_wish()
        new._take(new.ask, ask) if named(ask) else new._put(new.ask, wish)                   # they want to hear what I want
        new._take(new.give, give) if named(give) else new._put(new.give, ANSWERS.get(new.ask.deed, Deed.YIELD))
        new.swap = named(ask) and named(give) and {ask.deed, give.deed} == SALE and not wording.mirrored(ask, give)
        if offer.is_open or ask is None:
            new._match(new.ask)
        return new

    @property
    def unchanged(self) -> bool:
        """Whether an answer still says just what they offered."""
        return self.about is not None and self.terms == (self.about.give, self.about.ask)

    def _first_wish(self) -> Deed:
        return Deed.SELL if Spot(self.state, self.me, self.first).stock(self.first, Side.HARBOR) else Deed.MAKE

    def _take(self, half: Half, term: Term) -> None:
        """The values of a term. What it leaves open starts at something sensible."""
        self._put(half, term.deed)
        for part in half.parts:
            value = (term.span, term.turns) if part == "time" else getattr(term, part)
            if value is not OPEN:
                half.values[part] = (value if isinstance(value, tuple) else (value,)) if part in SEVERAL else value
                half.own.add(part)
        if term.either:                          # they let me pick, so I say which one
            half.values.update(seat=(), either=ALL_OF)

    # --- to whom -------------------------------------------------------------------------------------
    @property
    def rivals(self) -> tuple[int, ...]:
        return tuple(seat for seat in range(self.state.num_players) if seat != self.me)

    def only(self, seat: int) -> None:
        self._send_to((seat,))

    def address(self, seat: int) -> None:
        """One more to hear it, or one less. The last one stays."""
        self._send_to(tuple(s for s in self.rivals if (s in self.to) != (s == seat)) or self.to)

    def address_all(self) -> None:
        """Everybody but those who are to be boycotted, and those who cannot be asked now."""
        shunned = {seat for half in (self.ask, self.give) if half.deed is Deed.SHUN for seat in half.values["seat"]}
        self._send_to(tuple(seat for seat in self.rivals if seat not in shunned and seat not in self.busy) or self.to)

    def _send_to(self, seats: tuple[int, ...]) -> None:
        if self.about is not None:
            return                               # an answer goes to whoever asked
        self.to = seats
        for half in (self.ask, self.give):
            if half.deed is Deed.SHUN:
                left = self.options(half, "seat")
                if left:
                    half.values["seat"] = left if len(left) == 1 else tuple(seat for seat in half.values["seat"] if seat in left)
                else:
                    self._put(half, Deed.YIELD)
        self._fit_times()

    # --- what ----------------------------------------------------------------------------------------
    def closed(self, half: Half) -> dict[Optional[Deed], str]:
        """What cannot be chosen for a half now, and why. None is for giving nothing."""
        found: dict[Optional[Deed], str] = {}
        if self.about is not None:
            found[Deed.OPEN] = "They want to hear from you what it should be."
        elif half is self.give and self.ask.deed is Deed.OPEN:
            found[Deed.OPEN] = found[None] = "Say what you would do, if they are to make you an offer."
        elif half is self.ask and self.give.deed is Deed.OPEN and self.picked:
            found[Deed.OPEN] = "You already let them say what they want. One of the two has to come from you."
        elif half is self.give and OPEN in self.ask.values.values():
            found[None] = "Say what you would do for it, or let them make an offer."
        if half is self.give and self._priced:
            found[Deed.OPEN] = "You already let them name the price."
        if len(self.to) == len(self.rivals):
            found[Deed.SHUN] = "You talk to everybody. Leave out whoever is to be boycotted."
        return found

    def choose(self, half: Half, deed: Optional[Deed]) -> None:
        """Another thing to ask for or to promise. What is given follows what is asked until it is chosen by hand."""
        if deed in self.closed(half):
            return
        self._put(half, deed)
        self.swap = False
        if half is self.give:
            self.picked = True
        elif not self.picked or deed is Deed.OPEN and self.give.deed is None:
            self._put(self.give, ANSWERS.get(deed, Deed.OPEN if self.about is None else None))
        self._match(self.ask)

    def _put(self, half: Half, deed: Optional[Deed]) -> None:
        half.deed, half.own, half.values = deed, set(), {}
        for part in half.parts:
            half.values[part] = NEXT if part == "time" else self._start(half, deed, part)

    def several(self, half: Half, part: str) -> bool:
        """Whether more than one value can be chosen."""
        return part in SEVERAL

    @property
    def _priced(self) -> bool:
        """Whether they are to name the terms of a sale, which says already what one gets for it."""
        return self.ask.deed in SALE and OPEN in self.ask.values.values()

    def set(self, half: Half, part: str, value: Any) -> None:
        half.values[part] = value if part not in SEVERAL or isinstance(value, tuple) else (value,)
        half.own.add(part)
        if part == "side" and half.values.get("price", OPEN) is not OPEN:
            half.values["price"] = min(PRICES[value], key=lambda price: abs(price - half.values["price"]))
        if value is OPEN and half is self.ask and self.give.deed is None:
            self._put(self.give, Deed.OPEN)
        if self._priced and self.give.deed is Deed.OPEN:
            self._put(self.give, ANSWERS[self.ask.deed])
        if part == "either" or part == "seat":
            self._same_pick(half)
        self._match(half)

    def _same_pick(self, half: Half) -> None:
        """They pick one company, not two: where both sides leave it to them, it is from the same ones."""
        other = self.give if half is self.ask else self.ask
        if half.deed is other.deed is Deed.SHUN and half.values["either"] and other.values["either"]:
            other.values["seat"] = half.values["seat"]

    def toggle(self, half: Half, part: str, value: Any) -> None:
        """One value more or less. A colour that was only a suggestion gives way to the first choice, and so do all colours."""
        now = half.values[part]
        if part == "color" and (part not in half.own or len(now) == len(COLORS)):
            now = ()
        left = tuple(one for one in self.options(half, part) if (one in now) != (one == value))
        self.set(half, part, left if left or part == "seat" else half.values[part])

    def _match(self, half: Half) -> None:
        """Both halves of a sale are about the same crates at the same price. What is bought is what gets made."""
        other = self.give if half is self.ask else self.ask
        sale = {half.deed, other.deed} == SALE and not self.swap
        for part in ("count", "color", "price"):
            if part in half.values and part in other.values and (
                    sale or part != "price" and half is self.ask and part not in other.own):
                other.values[part] = half.values[part]
        if sale:
            sold = half if half.deed is Deed.SELL else other
            if sold.values["price"] is not OPEN and sold.values["price"] not in PRICES[sold.values["side"]]:
                sold.values["side"] = Side.HARBOR if sold.values["price"] in PRICES[Side.HARBOR] else Side.FACTORY
            if "time" in half.own:
                other.own.discard("time")
        self._fit_times()

    def options(self, half: Half, part: str) -> tuple:
        """What can be chosen for a part. Several values are given one by one."""
        free = (OPEN,) if self.about is None else ()
        match part:
            case "count":
                return COUNTS + free
            case "color":
                return COLORS
            case "side":
                return tuple(Side)
            case "seat":
                return tuple(seat for seat in self.rivals if seat not in self.to)
            case "either":
                return (ALL_OF, ONE_OF) if len(half.values["seat"]) > 1 else ()
            case "time":
                return self._times(half)
        if half.deed is Deed.BID:
            return (*range(1, MOST_BID + 1), *free)
        return (ANY_PRICE if half.deed is Deed.BUY else PRICES[half.values.get("side", Side.HARBOR)]) + free

    def _start(self, half: Half, deed: Deed, part: str) -> Any:
        """Where a part begins: what the one who does it has, makes or carries, at a dollar less than now or the usual price."""
        them = self.first if self.first in self.to else self.to[0]
        doer, other = (them, self.me) if half is self.ask else (self.me, them)
        spot, owner = Spot(self.state, other, doer), other if deed is Deed.BUY else doer
        side = Side.HARBOR if spot.stock(owner, Side.HARBOR) else Side.FACTORY
        color = next(iter(spot.stock(owner, side)), self.state.players[owner].board.factories[0])
        match part:
            case "count":
                return 1
            case "side":
                return side
            case "seat":
                left = self.options(half, "seat")
                return left if len(left) == 1 else ()
            case "either":
                return ALL_OF
            case "color":
                cargo = self.state.players[doer].ship.cargo
                if deed is Deed.SHIP and total(cargo):
                    return (max(COLORS, key=lambda c: cargo[c]),)
                return (self.state.players[doer].board.factories[0] if deed in (Deed.MAKE, Deed.RUSH) else color,)
        if deed is Deed.BID:
            return min(MOST_BID, max(3, 3 * total(self.state.players[other].ship.cargo)))
        now = spot.lowest(owner, side, color)
        price = USUAL[side] if now is None else now if deed is Deed.BUY else now - 1
        prices = ANY_PRICE if deed is Deed.BUY else PRICES[side]
        return min(prices, key=lambda p: abs(p - price))

    # --- when ----------------------------------------------------------------------------------------
    def _times(self, half: Half) -> tuple[tuple[Span, int], ...]:
        """The times that make sense for a half. A turn makes one container of a colour, so more of them take longer."""
        if "time" not in half.parts:
            return ()
        deed, count = half.deed, half.values.get("count", 1)
        least = count if deed is Deed.MAKE and count is not OPEN else 1
        found = [(Span.TURNS, turns) for turns in range(least, LONGEST + 1)]
        if least == 1 and self._now(half):
            found.insert(0, (Span.THIS, 1))
        if deed in REFRAINS:
            found += [(Span.DELIVERY, 1), (Span.END, 1)]
        elif deed in COUNTED or deed is Deed.SHIP:
            found.append(READY)
        return tuple(found)

    def _now(self, half: Half) -> bool:
        """Whether it can matter in the turn that runs, for all who are asked: mostly that is for the one who plays it."""
        now = self.state.current
        for seat in self.to:
            doer, other = (seat, self.me) if half is self.ask else (self.me, seat)
            if seat in self.later or (now == other if half.deed is Deed.YIELD else now != doer):
                return False
        return True

    def _fit_times(self) -> None:
        """A time that was not chosen by hand is the one of the other half, or the usual one."""
        for half, other in ((self.ask, self.give), (self.give, self.ask)):
            times = self._times(half)
            if times and ("time" not in half.own or half.values["time"] not in times):
                theirs = other.values.get("time") if "time" in other.own else None
                half.values["time"] = theirs if theirs in times else self._usual(half, times)

    def _usual(self, half: Half, times: tuple) -> tuple[Span, int]:
        """The next turn, or once the goods are there if somebody has to come by them first."""
        if half.deed in SALE and not any(self._there(half, seat) for seat in self.to):
            return READY
        return next(time for time in times if time[0] is Span.TURNS)

    def _there(self, half: Half, seat: int) -> bool:
        """Whether the goods of a sale are there now or can be made at once. What is made for it is there by then."""
        if self.ask.deed is Deed.MAKE:
            return True
        buys = half.deed is Deed.BUY
        board = self.state.players[seat if (half is self.ask) != buys else self.me].board
        sold = next((h for h in (self.ask, self.give) if h.deed is Deed.SELL), None)
        sides, wanted = tuple(Side) if sold is None else (sold.values["side"],), self._term(half, seat)
        return any(held(wanted, board.district(side)) >= wanted.least for side in sides) or (
            Side.FACTORY in sides and wanted.least == 1 and bool(set(wanted.colors) & set(board.factories)))

    # --- the offer -----------------------------------------------------------------------------------
    def _term(self, half: Half, to: int) -> Optional[Term]:
        if half.deed is None:
            return None
        values = dict(half.values)
        span, turns = values.pop("time", NEXT)
        if "seat" in NEEDS[half.deed] and "seat" not in values:         # all but a boycott are about the two who talk
            values["seat"] = self.me if half is self.ask else to
        return Term(half.deed, **values, span=span, turns=turns)

    @property
    def terms(self) -> tuple[Term, Optional[Term]]:
        """What it says to the first of those who hear it."""
        return self._term(self.ask, self.to[0]), self._term(self.give, self.to[0])

    @property
    def one_sale(self) -> bool:
        """Whether both halves say the same."""
        return wording.mirrored(*self.terms)

    @property
    def missing(self) -> str:
        """Goods to be sold that are not there yet, in words, or nothing."""
        for half, seats, whose in ((self.ask, self.to, "They have"), (self.give, (self.me,), "You have")):
            if half.deed is Deed.SELL:
                term = self._term(half, self.to[0])
                have = max(held(term, self.state.players[seat].board.district(term.side)) for seat in seats)
                if have < term.least:
                    whose = "The most any of them has is" if have and len(seats) > 1 else whose
                    goods = wording.shades(term.colors).replace("any color", "crates")
                    return f"{whose} {have if len(seats) > 1 and have else f'only {have}' if have else 'no'} {goods} in the {term.side.value} store now."
        return ""

    def messages(self) -> list[Message]:
        """The same for each of those who hear it."""
        return [Message(self.me, Act.OFFER, seat, self._term(self.ask, seat), self._term(self.give, seat),
                        self.about.number if self.about is not None else None, group=0 if len(self.to) > 1 else None) for seat in self.to]

    @property
    def problem(self) -> str:
        """What is wrong with it by itself, or "". Whether it may be said now is for the table to say."""
        if any(half.values.get("seat", True) == () for half in (self.ask, self.give)):
            return "Tick one company or more for the boycott."
        found = (Parley(self.state.num_players).refusal(replace(message, about=None), self.state) for message in self.messages())
        return next(filter(None, found), "")
