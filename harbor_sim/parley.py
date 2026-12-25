"""What players say to each other: offers, answers and claims, as plain data.

Talk is no part of the rules. Nothing said here binds anybody, moves a piece or costs anything, and the engine never
hears of it. Everyone at the table hears every message, as around a real board. A message is only something a player
said: it may be a lie, and it never says more about the game than its speaker chose to.

An offer asks one player for a `Term` and may give one in return ("Sell red for $2 and I buy 2"). The other one takes
it, turns it down, or answers with another offer. A term may allow several colours, any of which will do. A boycott may
name several companies and let the one who is asked pick one of them, which their yes says (`pick`, `settled`). A term may
leave its price, its count or the whole return `OPEN` for the other one to name. Then a yes is no answer: they name it in
an offer of their own (`filled`). The same offer to several players is one message for each, with the same `group`.
A claim is a remark about cards, money or a rival, the speaker's own or somebody else's.

`Pact` follows an agreement from the public moves alone, so all who listen can tell who kept their word. A promise is
kept, broken (it could have been done in time and was not), expired (it was possible for a while, or what it waited for
did not come) or lapsed (it never could be done). Only the second is anybody's fault."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Iterable, Optional, Union

from . import components as C
from .components import COLORS, Color
from .decisions import ChooseAction
from .moves import (AcceptBid, Bid, BuildFactory, BuyOut, EndTurn, FactoryPurchase, HarborPurchase, Produce, RaiseBankBid,
                    Sail, StartBankAuction)
from .events import AuctionOutbid, BidsRevealed
from .state import GameState, Location, Side, total

OFFERS_A_TURN = 2        # offers one player may open in one turn of the game. One to several players counts once
CLAIMS_A_TURN = 1
COUNTERS = 2             # how often an offer may go back and forth
AWAITED = 3              # turns of a seat in which its delivery may come, before a bid promised for it expires
LONGEST = 9              # turns that a promise may run
MOST = 9                 # containers in one promise
LIFE = 1                 # whole turns of the one asked that an offer without an answer stays open


class Act(str, Enum):
    OFFER = "offer"
    ACCEPT = "accept"
    DECLINE = "decline"
    CLAIM = "claim"
    EXTEND = "extend"    # once somebody else was quicker and took what a deal was about: it stays, a turn longer
    CANCEL = "cancel"    # or it is off, and nobody broke it


class Deed(str, Enum):
    """What a term is about. Those in CLAIMS are only claimed, all others can be promised or asked for."""
    SELL = "sell"        # has `count` of `color` in the `side` store for `price` or less
    MAKE = "make"        # makes `color`, or builds its factory. With a `count` until so many lie in the factory store
    BUY = "buy"          # buys `count` of `color` from `seat`, paying up to `price` each
    SHIP = "ship"        # takes `color` to Container Island
    BID = "bid"          # bids `price` or more on the next delivery of `seat`
    PASS = "pass"        # places no bid at the Bank
    SHUN = "shun"        # buys nothing from `seat`, or from any of them, or from `either` one of them
    RUSH = "rush"        # takes `color` out of the supply, to end the game sooner
    LOWER = "lower"      # asks `price` or less for everything in the `side` store
    VISIT = "visit"      # docks at the harbor of `seat`
    YIELD = "yield"      # never bids more than `seat`, at the Bank or for a cargo
    OPEN = "open"        # whatever the other one names
    LOVES = "loves"      # `color` is worth the most to me, or to `seat`
    HATES = "hates"      # `color` is worth the least to me, or to `seat`
    COLD = "cold"        # I have no use for `color` now, or `seat` has none
    PURSE = "purse"      # I can spend `price` on this
    POOR = "poor"        # I am low on money, or `seat` is
    ENDS = "ends"        # I want the game to end soon, or `seat` does
    LEADS = "leads"      # `seat` is winning


class Open(str, Enum):
    OPEN = "open"


OPEN = Open.OPEN         # as a price or a count: the one who is spoken to names it


class Span(str, Enum):
    """How the time of a term counts."""
    TURNS = "turns"         # `turns` whole turns of the one who does it, starting with their next one
    THIS = "this"           # before the turn that runs ends
    READY = "ready"         # the turns start to count once it can be done
    DELIVERY = "delivery"   # until the next cargo is sold at the island
    END = "end"             # until the game ends


CLAIMS = frozenset({Deed.LOVES, Deed.HATES, Deed.COLD, Deed.PURSE, Deed.POOR, Deed.ENDS, Deed.LEADS})
REFRAINS = frozenset({Deed.PASS, Deed.SHUN, Deed.YIELD})         # kept by not doing something
SHOWN = frozenset({Deed.SELL, Deed.LOWER})                       # judged by what is on show once the turn is over
COUNTED = frozenset({Deed.SELL, Deed.MAKE, Deed.BUY})            # about a number of containers
NEEDS = {Deed.SELL: ("color", "side", "price"), Deed.MAKE: ("color",), Deed.BUY: ("color", "seat", "price"),
         Deed.SHIP: ("color",), Deed.BID: ("seat", "price"), Deed.PASS: (), Deed.SHUN: ("seat",), Deed.RUSH: ("color",),
         Deed.LOWER: ("side", "price"), Deed.VISIT: ("seat",), Deed.YIELD: ("seat",), Deed.OPEN: (),
         Deed.LOVES: ("color",), Deed.HATES: ("color",), Deed.COLD: ("color",), Deed.PURSE: ("price",), Deed.POOR: (),
         Deed.ENDS: (), Deed.LEADS: ("seat",)}
MAY_NAME = CLAIMS - {Deed.PURSE}         # claims that can be about somebody else, who is then the `seat`
FIELDS = ("color", "side", "price", "seat")
KEPT, BROKEN, EXPIRED, LAPSED = "kept", "broken", "expired", "lapsed"        # what can become of a promise


@dataclass(frozen=True)
class Term:
    """`turns` is how many whole turns of its doer it may take, or how many it lasts if it is about not doing something.
    `span` says how they count, or what else ends it. Several colours are a tuple, and any mix of them will do. Several
    seats are one too, for a boycott of them all, or if it is `either` of just one, which whoever is asked picks. A tuple of
    one is the same as the one itself."""
    deed: Deed
    color: Union[Color, tuple[Color, ...], None] = None
    side: Optional[Side] = None
    price: Union[int, Open, None] = None
    seat: Union[int, tuple[int, ...], None] = None
    count: Union[int, Open] = 1
    turns: int = 1
    span: Span = Span.TURNS
    either: bool = False

    def __post_init__(self):
        for name, order in (("color", COLORS.index), ("seat", int)):
            value = getattr(self, name)
            if isinstance(value, tuple):
                values = tuple(sorted(set(value), key=order))
                object.__setattr__(self, name, values[0] if len(values) == 1 else values)
        if self.either and not isinstance(self.seat, tuple):
            object.__setattr__(self, "either", False)                  # there is nothing to pick

    @property
    def colors(self) -> tuple[Color, ...]:
        return self.color if isinstance(self.color, tuple) else () if self.color is None else (self.color,)

    @property
    def seats(self) -> tuple[int, ...]:
        return self.seat if isinstance(self.seat, tuple) else () if self.seat is None else (self.seat,)

    @property
    def least(self) -> int:
        """The count, one if it is still open."""
        return 1 if self.count is OPEN else self.count

    @property
    def is_open(self) -> bool:
        """Whether something in it is left to the other one to name."""
        return self.deed is Deed.OPEN or self.price is OPEN or self.count is OPEN

    @property
    def simple(self) -> bool:
        """One colour, one seat, nothing open and a time in turns: all that there was at first."""
        return not (self.is_open or isinstance(self.color, tuple) or isinstance(self.seat, tuple) or self.span is not Span.TURNS)

    @property
    def sound(self) -> bool:
        """Whether it says just what its deed needs."""
        claim, needs = self.deed in CLAIMS, NEEDS[self.deed]
        named = (name for name in FIELDS if name != "seat" or name in needs or self.deed not in MAY_NAME)
        return (all((getattr(self, name) is not None) == (name in needs) for name in named)
                and self.color != () and self.seat != () and not (claim and isinstance(self.color, tuple))
                and not (isinstance(self.seat, tuple) and self.deed is not Deed.SHUN)
                and (self.deed in COUNTED if self.count is OPEN else 1 <= self.count <= MOST)
                and (not claim if self.price is OPEN else self.price is None or 0 <= self.price <= 99)
                and 1 <= self.turns <= LONGEST and (self.turns == 1 or self.span in (Span.TURNS, Span.READY))
                and not (self.span is Span.READY and self.deed in REFRAINS)
                and not (self.span is not Span.TURNS and (claim or self.deed is Deed.OPEN)))


@dataclass(frozen=True)
class Message:
    """`to` is None for a remark to everyone. `ask` is what `to` should do, `give` what the speaker promises or claims.
    `about` is the number of the offer that this answers. `pick` is the company that a yes chooses, where the offer lets
    it choose. `number` and `turn` are filled in by the `Parley`. `group` is
    for the same offer to several players: give each of its messages one, and the `Parley` makes it the number of the
    first of them."""
    speaker: int
    act: Act
    to: Optional[int] = None
    ask: Optional[Term] = None
    give: Optional[Term] = None
    about: Optional[int] = None
    number: int = -1
    turn: int = 0
    group: Optional[int] = None
    pick: Optional[int] = None
    after: int = field(default=-1, compare=False)      # how many moves were final when it was said, -1 if nobody counted

    @property
    def terms(self) -> tuple[Term, ...]:
        return tuple(term for term in (self.ask, self.give) if term is not None)

    @property
    def is_open(self) -> bool:
        """Whether an offer leaves something for the other one to name, so that a yes is no answer."""
        return any(term.is_open for term in self.terms)

    @property
    def choices(self) -> tuple[int, ...]:
        """The companies one of which a yes has to pick. None if there is nothing to pick."""
        return next((term.seats for term in self.terms if term.either), ())

    @property
    def simple(self) -> bool:
        return all(term.simple for term in self.terms)

    @property
    def subject(self) -> int:
        """Whom a claim is about."""
        return self.speaker if self.give.seat is None else self.give.seat


def settled(offer: Message, pick: Optional[int]) -> Message:
    """An offer as it was agreed on: a boycott of the company that was picked."""
    if pick is None or not offer.choices:
        return offer
    ask, give = (replace(term, seat=pick, either=False) if term is not None and term.either else term for term in (offer.ask, offer.give))
    return replace(offer, ask=ask, give=give)


def filled(offer: Message, price: Optional[int] = None, count: Optional[int] = None, term: Optional[Term] = None) -> Message:
    """The answer to an offer that leaves something open: the same the other way round, with the price, the count or the
    whole half (`term`) that the one asked wants."""
    def fill(half: Optional[Term]) -> Optional[Term]:
        if half is None or half.deed is Deed.OPEN:
            return term if half is not None else None
        return replace(half, price=price if half.price is OPEN and price is not None else half.price,
                       count=count if half.count is OPEN and count is not None else half.count)
    return Message(offer.to, Act.OFFER, offer.speaker, fill(offer.give), fill(offer.ask), offer.number)


@dataclass
class Parley:
    """Everything said in a game. The one place that decides what may be said when, so nobody can flood the table."""
    players: int
    messages: list[Message] = field(default_factory=list)
    crossed: set[tuple[int, int]] = field(default_factory=set)      # who may say now what becomes of which deal, by the number of its offer
    _cursors: dict[int, int] = field(default_factory=dict)
    moves: int = -1                        # how many are final so far, if whoever runs the game counts them

    def refusal(self, message: Message, state: GameState, instead: bool = False) -> str:
        """Why it cannot be said now, or "" if it can. `instead`: a new offer may take the place of one that still waits."""
        who, to = message.speaker, message.to
        if state.game_over:
            return "the game is over"
        if not 0 <= who < self.players or to is not None and (to == who or not 0 <= to < self.players):
            return "there is nobody to say it to"
        terms = message.terms
        if any(not term.sound or not all(0 <= seat < self.players for seat in term.seats) for term in terms):
            return "it makes no sense"
        if message.act is Act.CLAIM:
            if message.ask or not message.give or message.give.deed not in CLAIMS or message.about is not None or message.group is not None:
                return "it makes no sense"
            return "" if self._said(who, Act.CLAIM, state.turn) < CLAIMS_A_TURN else "you have made your remark this turn"
        if message.act in (Act.EXTEND, Act.CANCEL):
            if terms or message.pick is not None or message.group is not None:
                return "it makes no sense"
            return "" if (message.about, who) in self.crossed else "there is no deal to be changed"
        if any(term.deed in CLAIMS for term in terms) or to is None:
            return "it makes no sense"
        if any(_sealed(term, doer, state) for term, doer in self._said_by(message)):
            return "a bid that is sealed cannot be promised any more"
        if message.act is Act.OFFER and (problem := self._nonsense(message)):
            return problem
        if message.act is not Act.OFFER and terms or message.act is not Act.ACCEPT and message.pick is not None:
            return "it makes no sense"
        if message.about is None:
            if message.act is not Act.OFFER:
                return "there is nothing to answer"
            if not instead and any(offer.speaker == who and offer.to == to for offer in self.open(state)):
                return "they have not answered your last offer"
            if self._said(who, Act.OFFER, state.turn) < OFFERS_A_TURN or self._joins(message, state) is not None:
                return ""
            return f"you have made your {OFFERS_A_TURN} offers for this turn"
        offer = next((offer for offer in self.open(state) if offer.number == message.about), None)
        if offer is None or (offer.to, offer.speaker) != (who, to):
            return "that offer is no longer open"
        if message.act is Act.ACCEPT and offer.is_open:
            return "they want you to name something, so answer with an offer"
        if message.act is Act.ACCEPT and message.pick not in (offer.choices or (None,)):
            return "say which company you pick"
        if message.act is Act.OFFER and self.depth(offer) >= COUNTERS:
            return "take it or leave it"
        if message.is_open and (offer.is_open or self.depth(offer) + 1 >= COUNTERS):
            return "it is up to you now to say what you want"
        return ""

    @staticmethod
    def _nonsense(offer: Message) -> str:
        """What is wrong with the two halves of an offer."""
        ask, give = offer.ask, offer.give
        if ask is None:
            return "an offer asks for something"
        if ask.deed is Deed.OPEN and (give is None or give.deed is Deed.OPEN):
            return "say what you would do for it"
        if give is None and ask.is_open:
            return "say what you would do for it, or ask what they want"
        if any(term is not None and term.deed is Deed.SHUN and doer in term.seats for term, doer in ((ask, offer.to), (give, offer.speaker))):
            return "nobody can boycott themselves"
        if len({term.seats for term in offer.terms if term.either}) > 1:
            return "let them pick from the same companies on both sides"
        return ""

    def _said_by(self, message: Message) -> list[tuple[Term, int]]:
        """What is promised with an offer or a yes, and by whom."""
        offer = message
        if message.act is Act.ACCEPT and message.about is not None and 0 <= message.about < len(self.messages):
            offer = self.messages[message.about]
        return [(term, doer) for term, doer in ((offer.ask, offer.to), (offer.give, offer.speaker)) if term is not None]

    def offers_left(self, who: int, state: GameState) -> int:
        return max(0, OFFERS_A_TURN - self._said(who, Act.OFFER, state.turn))

    def say(self, message: Message, state: GameState, instead: bool = False) -> Message:
        """Takes a message in and returns it with its number. Raises ValueError if it cannot be said now."""
        problem = self.refusal(message, state, instead)
        if problem:
            raise ValueError(problem)
        number, group = len(self.messages), None
        if message.group is not None and message.act is Act.OFFER and message.about is None:
            joined = self._joins(message, state)
            group = number if joined is None else joined
        said = replace(message, number=number, turn=state.turn, group=group, after=self.moves)
        self.messages.append(said)
        return said

    def open(self, state: GameState) -> list[Message]:
        """The offers that still wait for an answer. One for this turn alone is gone with the turn."""
        answered = {message.about for message in self.messages}
        return [message for message in self.messages if message.act is Act.OFFER and message.number not in answered
                and self._lasts(message, state.turn) and self.instead_of(message) is None]

    def _lasts(self, offer: Message, turn: int) -> bool:
        return turn - offer.turn <= (0 if any(term.span is Span.THIS for term in offer.terms) else LIFE * self.players)

    def instead_of(self, offer: Message) -> Optional[Message]:
        """The later offer of the same speaker that took the place of one that nobody had answered yet: a new one that of
        an older new one, never that of an answer. An answer that of whatever was there before the question came."""
        return next((m for m in self.messages[offer.number + 1:] if m.act is Act.OFFER and (m.speaker, m.to) == (offer.speaker, offer.to)
                     and (offer.about is None if m.about is None else m.about > offer.number) and self._lasts(offer, m.turn)), None)

    def depth(self, offer: Message) -> int:
        """How many offers this one answers, one after the other."""
        return 0 if offer.about is None else 1 + self.depth(self.messages[offer.about])

    def group(self, offer: Message) -> list[Message]:
        """An offer with all others of its group, the first one first."""
        return [offer] if offer.group is None else [m for m in self.messages[offer.group:] if m.group == offer.group]

    def since(self, seat: int) -> tuple[Message, ...]:
        """What this seat has not heard yet."""
        start, self._cursors[seat] = self._cursors.get(seat, 0), len(self.messages)
        return tuple(self.messages[start:])

    def _joins(self, message: Message, state: GameState) -> Optional[int]:
        """The group that an offer belongs to: its speaker's latest offer, if that says the same to somebody else."""
        last = next((m for m in reversed(self.messages) if m.speaker == message.speaker and m.act is Act.OFFER and m.about is None), None)
        if message.group is None or last is None or last.group is None or last.turn != state.turn or _said_to(last) != _said_to(message):
            return None
        return last.group if all(m.to != message.to for m in self.group(last)) else None

    def _said(self, who: int, act: Act, turn: int) -> int:
        return sum(m.speaker == who and m.act is act and m.about is None and m.turn == turn and m.group in (None, m.number)
                   for m in self.messages)


def _sealed(term: Term, doer: int, state: GameState) -> bool:
    """Whether a promise about bids comes too late, as the bid lies on the table already."""
    return term.deed in (Deed.BID, Deed.YIELD) and state.delivery is not None and doer in state.delivery.bids and bool(
        state.delivery.waiting) and doer not in state.delivery.waiting


def _said_to(offer: Message) -> list:
    """What an offer says, the same for each of a group: "I visit you" is another seat for each."""
    return [term and replace(term, seat=-1 if term.seat == offer.to else term.seat) for term in (offer.ask, offer.give)]


@dataclass(eq=False)
class Duty:
    """One half of a deal that is still to do. `left` is how many whole turns it may take: 0 where no turns are counted,
    None as long as the other half comes first. `since` is the turn in which it became due, which does not count."""
    side: str                        # "asked" or "given"
    term: Term
    who: int
    since: int = 0
    left: Optional[int] = None
    able: bool = False               # whether it could have been done at some time
    there: bool = False              # whether the goods to buy were for sale at some time
    turned: bool = False             # whether its doer had a turn since

    @property
    def waits(self) -> bool:
        """Whether its turns do not count yet, as it could not be done so far."""
        return self.term.span is Span.READY and not self.able

    @property
    def counts(self) -> bool:
        """Whether it has a number of turns. A bid for whenever the cargo comes has none."""
        return self.term.span is Span.TURNS or self.term.span is Span.READY and self.term.deed is not Deed.BID

    def look(self, state: GameState) -> None:
        """Notes what could be done now."""
        self.there = self.there or self.term.deed is Deed.BUY and for_sale(self.term, state)
        if state.current == self.who and isinstance(state.pending, ChooseAction) and state.turn_state.actions_used < C.ACTIONS_PER_TURN:
            self.turned, self.able = True, self.able or possible(self.term, self.who, state)


class Pact:
    """An offer that was taken. `asked` and `given` say whether each side did it: None as long as it is open, or for
    good if nobody is to blame or it never came to that. `fates` holds what became of each half, and `lapsed` why it came to
    nothing, in words that everybody at the table can check.

    The one asked goes first, except that goods have to be for sale before anybody can buy them. The time of the second
    half begins once the first is done. Both run from the start if there is no first and second: for this turn, where
    somebody stays away from something until the next delivery or the end, or where both only have to stay away from something (`at_once`). Whoever listens calls `follow` after
    every move. `state` is the position in which it was agreed: without it a promise for this turn is never seen as broken."""

    def __init__(self, offer: Message, turn: int, state: Optional[GameState] = None):
        self.offer, self.turn = offer, turn
        self.asked: Optional[bool] = None
        self.given: Optional[bool] = None
        self.lapsed = ""
        self.fates: dict[str, str] = {}
        self.ended: dict[str, int] = {}          # and in which turn
        ask, give = offer.ask, offer.give
        self._due = [Duty("asked", ask, offer.to)] + ([Duty("given", give, offer.speaker)] if give is not None else [])
        self._trade = give is not None and any(goods.deed in (Deed.SELL, Deed.MAKE) and sale.deed is Deed.BUY
                                               and set(goods.colors) & set(sale.colors) for goods, sale in ((ask, give), (give, ask)))
        if self._trade and ask.deed is Deed.BUY:
            self._due.reverse()
        for duty in self._due if at_once(*(duty.term for duty in self._due)) else self._due[:1]:
            self._begin(duty, turn)
        if state is not None:
            self.look(state)

    def look(self, state: GameState) -> None:
        """Notes what could be done in this position."""
        for duty in self._due:
            if duty.left is not None:
                duty.look(state)

    def __copy__(self) -> "Pact":
        """One to try moves on: what it notes stays its own."""
        new = object.__new__(Pact)
        new.__dict__.update(self.__dict__, fates=dict(self.fates), ended=dict(self.ended), _due=[replace(duty) for duty in self._due])
        return new

    @staticmethod
    def _begin(duty: Duty, turn: int) -> None:
        duty.since, duty.left = turn, patience(duty.term) if duty.counts else 0

    @property
    def over(self) -> bool:
        return not self._due

    @property
    def open(self) -> list[Duty]:
        """What is still to do, first what comes first."""
        return list(self._due)

    def follow(self, turn: int, actor: int, move, events: Iterable, after: GameState) -> list[tuple[str, str]]:
        """A move that `actor` made in `turn` of the game, as anyone at the table may see it. Returns what it settles:
        ("asked" or "given", KEPT, BROKEN, EXPIRED or LAPSED)."""
        if self.over:
            return []
        events, settled = tuple(events), []
        if self._trade and len(self._due) > 1 and did(self._due[1].term, self._due[1].who, actor, move, events, after):
            settled = [(duty.side, KEPT) for duty in self._due]           # sold, so both did their part
        else:
            for duty in [duty for duty in self._due if duty.left is not None]:
                fate = self._judge(duty, turn, actor, move, events, after)
                if fate is not None:
                    settled.append((duty.side, fate))
                    if fate != KEPT:
                        break
        for side, fate in settled:
            self._settle(side, fate, turn)
        for duty in self._due:
            if duty.left is None and settled:
                self._begin(duty, turn)
                if after.game_over:                                       # it never came to that
                    self.lapsed = "the game ended first"
                    settled.append((duty.side, EXPIRED))
                    self._settle(duty.side, EXPIRED, turn)
                    break
            self._buys_some(duty, actor, move, after)
        return settled

    def extend(self) -> None:
        """Whoever still has to buy gets one more turn for it."""
        for duty in self._due:
            if duty.term.deed is Deed.BUY and duty.left is not None:
                duty.left += 1

    def cancel(self, turn: int, why: str) -> str:
        """It is off, and nobody broke it. Returns the side that was due."""
        side, self.lapsed = self._due[0].side, why
        self._settle(side, LAPSED, turn)
        return side

    def _settle(self, side: str, fate: str, turn: int) -> None:
        self.fates[side], self.ended[side] = fate, turn
        if fate in (KEPT, BROKEN):
            setattr(self, side, fate == KEPT)
        self._due = [duty for duty in self._due if duty.side != side] if fate == KEPT else []

    @staticmethod
    def _buys_some(duty: Duty, actor: int, move, after: GameState) -> None:
        """What was agreed on may be bought bit by bit. The rest is still to do."""
        if duty.term.deed is Deed.BUY and actor == duty.who and 0 < (n := bought(duty.term, move, after, actor)) < duty.term.count:
            duty.term = replace(duty.term, count=duty.term.count - n)

    def _judge(self, duty: Duty, turn: int, actor: int, move, events, after: GameState) -> Optional[str]:
        term, who, span, over = duty.term, duty.who, duty.term.span, after.game_over
        ends = isinstance(move, EndTurn) or after.turn > turn or over
        ender = (after.current - 1) % len(after.players) if after.turn > turn else actor  # (an answer of others may end a turn)
        mine = ends and ender == (term.seat if term.deed is Deed.BID else who)            # a bid waits for a delivery
        out = {Span.THIS: ends, Span.END: over, Span.DELIVERY: isinstance(move, (AcceptBid, BuyOut))}.get(span, False)   # its time is up
        if mine and duty.counts and turn > duty.since and not duty.waits:
            duty.left -= 1
            out = duty.left <= 0
        last = out or over
        done = did(term, who, actor, move, events, after)
        if term.deed in SHOWN:
            done = (mine or last) and shows(term, who, after)
        if term.deed in REFRAINS:
            return BROKEN if done else KEPT if last else None
        if done:
            return KEPT
        if term.deed is Deed.BID and done is False:                        # the bids are open
            if after.players[who].cash + after.delivery.bids[who] >= term.price:
                return BROKEN
            self.lapsed = "there was no money for it"
            return LAPSED
        if not last:
            duty.look(after)                                               # (what comes after the last moment is too late)
            return None
        gone = term.deed is Deed.BUY and not for_sale(term, after)
        if duty.able and out and not gone:
            return BROKEN
        if not out and not duty.waits:
            self.lapsed = "the game ended first"
            return EXPIRED
        self.lapsed = hindrance(term, who, after) if duty.turned or gone or term.deed is Deed.BID else "their turn did not come in time"
        return EXPIRED if duty.able or term.deed is Deed.BID or gone and duty.there else LAPSED


def at_once(first: Term, second: Optional[Term] = None) -> bool:
    """Whether both halves of a deal run from the start, instead of the second one after the first."""
    if second is None:
        return False
    return (Span.THIS in (first.span, second.span) or first.deed in REFRAINS and first.span in (Span.DELIVERY, Span.END)
            or second.deed in REFRAINS and second.span is Span.DELIVERY or first.deed in REFRAINS and second.deed in REFRAINS)


def shades(colors: Iterable[Color]) -> str:
    """Colours in words, any of which will do."""
    names = [color.value for color in colors]
    if len(names) == len(COLORS):
        return "any color"
    return " or ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def patience(term: Term) -> int:
    """How many whole turns a promise may take. A turn makes only one container of a colour."""
    return AWAITED if term.deed is Deed.BID else max(term.turns, term.least if term.deed is Deed.MAKE else 1)


def held(term: Term, store) -> int:
    """How many of its colours lie in a store."""
    contents = store.contents()
    return sum(contents[color] for color in term.colors)


def on_offer(state: GameState, seat: int, side: Side, term: Term) -> int:
    """How many of its colours a store has for its price or less."""
    lots = state.players[seat].board.district(side).lots
    return sum(lot[color] for price, lot in lots.items() if term.price is OPEN or price <= term.price for color in term.colors)


def for_sale(term: Term, state: GameState) -> bool:
    """Whether the goods of a sale can still be bought at the price that was agreed."""
    return any(on_offer(state, term.seat, side, term) >= term.least for side in Side)


def _makes(state: GameState, who: int, color: Color) -> bool:
    board = state.players[who].board
    return (color in board.factories and state.supply.containers[color] > 0 and board.factory_space > 0
            and state.players[who].cash >= C.UNION_WAGE)


def possible(term: Term, who: int, state: GameState) -> bool:
    """Whether a player could do what a term says in a turn that starts here, as far as the open position tells."""
    player, board, colors = state.players[who], state.players[who].board, term.colors
    match term.deed:
        case Deed.SELL:
            missing = term.least - held(term, board.district(term.side))
            if term.side is Side.FACTORY:                                 # a turn makes one of each colour
                return missing <= min(sum(_makes(state, who, color) for color in colors), board.factory_space)
            there = sum(held(term, state.players[seat].board.factory_district) for seat in state.opponents(who))
            return missing <= max(0, min(there, board.harbor_space, player.cash))
        case Deed.MAKE:
            cost = board.next_factory_cost
            return any(_makes(state, who, color) or (color not in board.factories and state.supply.factories[color] > 0
                                                     and cost is not None and cost <= player.cash) for color in colors)
        case Deed.RUSH:
            return any(_makes(state, who, color) for color in colors)
        case Deed.BUY:
            room = {Side.FACTORY: board.harbor_space, Side.HARBOR: player.ship.space}
            return player.cash >= term.least * (0 if term.price is OPEN else term.price) and any(
                room[side] >= term.least and on_offer(state, term.seat, side, term) >= term.least for side in Side)
        case Deed.SHIP:
            return any(player.ship.cargo[color] > 0 for color in colors)
        case Deed.LOWER:
            return board.district(term.side).stored() > 0
        case Deed.BID:
            return False                                                  # not before the cargo is there
    return True


def hindrance(term: Term, who: int, state: GameState) -> str:
    """Why a promise came to nothing, from what lies open on the table."""
    player, board = state.players[who], state.players[who].board
    match term.deed:
        case Deed.BUY if not for_sale(term, state):
            here = max(on_offer(state, term.seat, side, term) for side in Side)
            most = max(held(term, state.players[term.seat].board.district(side)) for side in Side)
            return (f"there was only {here} to buy" if here else "it cost more than that" if most >= term.count
                    else "there was none to buy")
        case Deed.BUY:
            return "there was no money for it" if player.cash < term.count * term.price else "there was no room for it"
        case Deed.MAKE | Deed.RUSH if not any(state.supply.containers[color] for color in term.colors):
            return f"there is no {shades(term.colors)} left"
        case Deed.MAKE | Deed.RUSH if set(term.colors) & set(board.factories) and board.factory_space <= 0:
            return "there was no room for it"
        case Deed.MAKE:
            return "there was no money for it"
        case Deed.SHIP:
            return f"there was no {shades(term.colors)} on the ship"
        case Deed.LOWER:
            return "the store was empty"
        case Deed.BID:
            return "no cargo came"
    return "it could not be done"


def breaks(term: Term, who: int, move, before: GameState) -> bool:
    """Whether a move of `who` goes against a promise not to do something. A sealed bid does if it might be the higher one."""
    if term.deed is not Deed.YIELD:
        return term.deed in REFRAINS and bool(did(term, who, who, move, (), before))
    if isinstance(move, RaiseBankBid):
        return any(auction.kind is move.bid.kind and auction.bidder == term.seat for auction in before.bank.auctions)
    return isinstance(move, Bid) and move.amount > 0 and before.delivery.deliverer != term.seat


def shows(term: Term, who: int, state: GameState) -> bool:
    """Whether a store has on show what a promise in SHOWN says."""
    if term.deed is Deed.SELL:
        return on_offer(state, who, term.side, term) >= term.count
    prices = [price for price, lot in state.players[who].board.district(term.side).lots.items() if total(lot)]
    return bool(prices) and max(prices) <= term.price


def did(term: Term, who: int, actor: int, move, events: Iterable, after: GameState) -> Optional[bool]:
    """Whether this move does what the term says. For REFRAINS: whether it breaks it. For BID None until the bids on that
    delivery are open."""
    deed = term.deed
    if deed is Deed.YIELD:
        return any(isinstance(event, AuctionOutbid) and (event.bidder, event.previous) == (who, term.seat)
                   or isinstance(event, BidsRevealed) and 0 < after.delivery.bids.get(term.seat, 0) < after.delivery.bids.get(who, 0)
                   for event in events)
    if deed is Deed.BID:
        opened = next((event for event in events if isinstance(event, BidsRevealed) and not event.runoff), None)
        if opened is None or after.delivery is None or after.delivery.deliverer != term.seat:
            return None
        return next((amount >= term.price for bidder, amount, _ in opened.bids if bidder == who), None)
    if actor != who:
        return False
    if deed in SHOWN:
        return shows(term, who, after)
    if deed is Deed.VISIT:
        return after.players[who].ship.harbor_owner == term.seat
    if deed is Deed.MAKE and term.count > 1:
        return held(term, after.players[who].board.factory_district) >= term.count
    if deed in (Deed.MAKE, Deed.RUSH):
        made = isinstance(move, Produce) and any(color in after.players[who].board.factories for color in term.colors)
        return made or deed is Deed.MAKE and isinstance(move, BuildFactory) and move.color in term.colors
    if deed is Deed.SHIP:
        return (isinstance(move, Sail) and move.to is Location.CONTAINER_ISLAND
                and any(after.players[who].ship.cargo[color] > 0 for color in term.colors))
    if deed is Deed.PASS:
        return isinstance(move, (StartBankAuction, RaiseBankBid))
    if deed is Deed.SHUN:
        seller, goods = bought_from(move, after, who)
        return seller in term.seats and goods is not None and len(goods) > 0
    return bought(term, move, after, who) >= term.count


def bought(term: Term, move, after: GameState, who: int) -> int:
    """How many containers a move buys as a BUY says."""
    seller, goods = bought_from(move, after, who)
    if seller is None or seller != term.seat:
        return 0
    return sum(n for price, color, n in goods.items if color in term.colors and price <= term.price)


def bought_from(move, after: GameState, who: int):
    """From whom this move buys, and what."""
    if isinstance(move, FactoryPurchase):
        return move.seller, move.bought
    if isinstance(move, HarborPurchase):
        return after.players[who].ship.harbor_owner, move.bought
    if isinstance(move, Sail) and isinstance(move.anchor, HarborPurchase):
        return move.owner, move.anchor.bought
    return None, None


def to_json(message: Message) -> dict:
    """A term is a list, without the turns and the span at its end where they say nothing new. Several values are a list too."""
    def plain(value):
        return [plain(one) for one in value] if isinstance(value, tuple) else value.value if isinstance(value, Enum) else value

    def term(value: Optional[Term]):
        if value is None:
            return None
        said = [value.deed, value.color, value.side, value.price, value.seat, value.count, value.turns, value.span, value.either]
        return [plain(part) for part in said[:9 if value.either else 8 if value.span is not Span.TURNS else 7 if value.turns > 1 else 6]]
    return {"act": message.act.value, "to": message.to, "ask": term(message.ask), "give": term(message.give), "about": message.about,
            **{name: value for name in ("group", "pick") if (value := getattr(message, name)) is not None}}


def from_json(speaker: int, obj) -> Message:
    """Reads what a bot sent. Raises ValueError on anything else. The speaker is never the bot's to choose."""
    def number(value, optional: bool = True) -> Optional[int]:
        if value is None and optional or type(value) is int and -1 < value < 10000:
            return value
        raise ValueError("not a number")

    def amount(value, optional: bool = True):
        return OPEN if value == OPEN.value else number(value, optional)

    def several(value, one):
        """One value, or a list of them."""
        if isinstance(value, (list, tuple)):
            if not 0 < len(value) <= 9:
                raise ValueError("no such list")
            return tuple(one(part) for part in value)
        return None if value is None else one(value)

    def term(value) -> Optional[Term]:
        if value is None:
            return None
        deed, color, side, price, seat, count, turns, span, either = (*value, *(1, Span.TURNS, False)[len(value) - 6:]) if len(value) < 9 else value
        if type(either) is not bool:
            raise ValueError("not yes or no")
        return Term(Deed(deed), several(color, Color), None if side is None else Side(side), amount(price),
                    several(seat, lambda one: number(one, False)), amount(count, False), number(turns, False), Span(span), either)
    try:
        return Message(speaker, Act(obj["act"]), number(obj["to"]), term(obj["ask"]), term(obj["give"]), number(obj["about"]),
                       group=number(obj.get("group")), pick=number(obj.get("pick")))
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise ValueError(f"not a message: {error}") from error
