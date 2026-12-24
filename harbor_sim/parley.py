"""What players say to each other: offers, answers and claims, as plain data.

Talk is no part of the rules. Nothing said here binds anybody, moves a piece or costs anything, and the engine never
hears of it. Everyone at the table hears every message, as around a real board. A message is only something a player
said: it may be a lie, and it never says more about the game than its speaker chose to.

An offer asks one player for a `Term` and may give one in return ("Sell red for $2 and I buy 2"). The other one takes
it, turns it down, or answers with another offer. A claim is a remark about cards, money or a rival.

`Pact` follows an agreement from the public moves alone, so all who listen can tell who kept their word. A promise is
kept, broken (it could have been done and was not) or lapsed (it could not be done, or it never came to that)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable, Optional

from . import components as C
from .components import Color
from .decisions import ChooseAction
from .moves import (Bid, BuildFactory, EndTurn, FactoryPurchase, HarborPurchase, Produce, RaiseBankBid, Sail,
                    StartBankAuction)
from .events import AuctionOutbid, BidsRevealed
from .state import GameState, Location, Side, total

OFFERS_A_TURN = 2        # offers one player may open in one turn of the game
CLAIMS_A_TURN = 1
COUNTERS = 2             # how often an offer may go back and forth
AWAITED = 3              # turns of a seat in which its delivery may come, before a bid promised for it lapses
LONGEST = 5              # turns that a promise may run
LIFE = 1                 # whole turns of the one asked that an offer without an answer stays open


class Act(str, Enum):
    OFFER = "offer"
    ACCEPT = "accept"
    DECLINE = "decline"
    CLAIM = "claim"


class Deed(str, Enum):
    """What a term is about. All but the last four can be promised or asked for, those are claims."""
    SELL = "sell"        # has `count` of `color` in the `side` store for `price` or less
    MAKE = "make"        # makes `color`, or builds its factory. With a `count` until so many lie in the factory store
    BUY = "buy"          # buys `count` of `color` from `seat`, paying up to `price` each
    SHIP = "ship"        # takes `color` to Container Island
    BID = "bid"          # bids `price` or more on the next delivery of `seat`
    PASS = "pass"        # places no bid at the Bank
    SHUN = "shun"        # buys nothing from `seat`
    RUSH = "rush"        # takes `color` out of the supply, to end the game sooner
    LOWER = "lower"      # asks `price` or less for everything in the `side` store
    VISIT = "visit"      # docks at the harbor of `seat`
    YIELD = "yield"      # never bids more than `seat`, at the Bank or for a cargo
    LOVES = "loves"      # `color` is worth the most to me
    HATES = "hates"      # `color` is worth the least to me
    PURSE = "purse"      # I can spend `price` on this
    LEADS = "leads"      # `seat` is winning


CLAIMS = frozenset({Deed.LOVES, Deed.HATES, Deed.PURSE, Deed.LEADS})
REFRAINS = frozenset({Deed.PASS, Deed.SHUN, Deed.YIELD})         # kept by not doing something
SHOWN = frozenset({Deed.SELL, Deed.LOWER})                       # judged by what is on show once the turn is over
NEEDS = {Deed.SELL: ("color", "side", "price"), Deed.MAKE: ("color",), Deed.BUY: ("color", "seat", "price"),
         Deed.SHIP: ("color",), Deed.BID: ("seat", "price"), Deed.PASS: (), Deed.SHUN: ("seat",), Deed.RUSH: ("color",),
         Deed.LOWER: ("side", "price"), Deed.VISIT: ("seat",), Deed.YIELD: ("seat",),
         Deed.LOVES: ("color",), Deed.HATES: ("color",), Deed.PURSE: ("price",), Deed.LEADS: ("seat",)}
FIELDS = ("color", "side", "price", "seat")
KEPT, BROKEN, LAPSED = "kept", "broken", "lapsed"        # what can become of a promise


@dataclass(frozen=True)
class Term:
    """`turns` is how many whole turns of its doer it may take, or how many it lasts if it is about not doing something."""
    deed: Deed
    color: Optional[Color] = None
    side: Optional[Side] = None
    price: Optional[int] = None
    seat: Optional[int] = None
    count: int = 1
    turns: int = 1

    @property
    def sound(self) -> bool:
        """Whether it says just what its deed needs."""
        return (all((getattr(self, name) is not None) == (name in NEEDS[self.deed]) for name in FIELDS)
                and 1 <= self.count <= 9 and 1 <= self.turns <= LONGEST and (self.price is None or 0 <= self.price <= 99))


@dataclass(frozen=True)
class Message:
    """`to` is None for a remark to everyone. `ask` is what `to` should do, `give` what the speaker promises or claims.
    `about` is the number of the offer that this answers. `number` and `turn` are filled in by the `Parley`."""
    speaker: int
    act: Act
    to: Optional[int] = None
    ask: Optional[Term] = None
    give: Optional[Term] = None
    about: Optional[int] = None
    number: int = -1
    turn: int = 0


@dataclass
class Parley:
    """Everything said in a game. The one place that decides what may be said when, so nobody can flood the table."""
    players: int
    messages: list[Message] = field(default_factory=list)
    _cursors: dict[int, int] = field(default_factory=dict)

    def refusal(self, message: Message, state: GameState) -> str:
        """Why it cannot be said now, or "" if it can."""
        who, to = message.speaker, message.to
        if state.game_over:
            return "the game is over"
        if not 0 <= who < self.players or to is not None and (to == who or not 0 <= to < self.players):
            return "there is nobody to say it to"
        terms = [term for term in (message.ask, message.give) if term is not None]
        if any(not term.sound or term.seat is not None and not 0 <= term.seat < self.players for term in terms):
            return "it makes no sense"
        if message.act is Act.CLAIM:
            if message.ask or not message.give or message.give.deed not in CLAIMS or message.about is not None:
                return "it makes no sense"
            return "" if self._said(who, Act.CLAIM, state.turn) < CLAIMS_A_TURN else "you have made your remark this turn"
        if any(term.deed in CLAIMS for term in terms) or to is None:
            return "it makes no sense"
        if message.act is Act.OFFER and message.ask is None:
            return "an offer asks for something"
        if message.act is not Act.OFFER and terms:
            return "it makes no sense"
        if message.about is None:
            if message.act is not Act.OFFER:
                return "there is nothing to answer"
            if any(offer.speaker == who and offer.to == to for offer in self.open(state)):
                return "they have not answered your last offer"
            return "" if self._said(who, Act.OFFER, state.turn) < OFFERS_A_TURN else f"you have made your {OFFERS_A_TURN} offers for this turn"
        offer = next((offer for offer in self.open(state) if offer.number == message.about), None)
        if offer is None or (offer.to, offer.speaker) != (who, to):
            return "that offer is no longer open"
        if message.act is Act.OFFER and self.depth(offer) >= COUNTERS:
            return "take it or leave it"
        return ""

    def offers_left(self, who: int, state: GameState) -> int:
        return max(0, OFFERS_A_TURN - self._said(who, Act.OFFER, state.turn))

    def say(self, message: Message, state: GameState) -> Message:
        """Takes a message in and returns it with its number. Raises ValueError if it cannot be said now."""
        problem = self.refusal(message, state)
        if problem:
            raise ValueError(problem)
        said = Message(message.speaker, message.act, message.to, message.ask, message.give, message.about,
                       len(self.messages), state.turn)
        self.messages.append(said)
        return said

    def open(self, state: GameState) -> list[Message]:
        """The offers that still wait for an answer."""
        answered = {message.about for message in self.messages}
        return [message for message in self.messages if message.act is Act.OFFER and message.number not in answered
                and state.turn - message.turn <= LIFE * self.players]

    def depth(self, offer: Message) -> int:
        """How many offers this one answers, one after the other."""
        return 0 if offer.about is None else 1 + self.depth(self.messages[offer.about])

    def since(self, seat: int) -> tuple[Message, ...]:
        """What this seat has not heard yet."""
        start, self._cursors[seat] = self._cursors.get(seat, 0), len(self.messages)
        return tuple(self.messages[start:])

    def _said(self, who: int, act: Act, turn: int) -> int:
        return sum(m.speaker == who and m.act is act and m.about is None and m.turn == turn for m in self.messages)


class Pact:
    """An offer that was taken. `asked` and `given` say whether each side did it: None as long as it is open, or for
    good if it lapsed or never came to that. `lapsed` then says why, in words that everybody at the table can check. The
    one asked goes first, except that goods have to be for sale before anybody can buy them. The first has until the end
    of their next whole turn, the second until the end of their next whole turn after that, or for as many `turns` as
    were agreed. Whoever listens calls `follow` after every move."""

    def __init__(self, offer: Message, turn: int):
        self.offer, self.turn = offer, turn
        self.asked: Optional[bool] = None
        self.given: Optional[bool] = None
        self.lapsed = ""
        ask, give = offer.ask, offer.give
        self._due = [("asked", ask, offer.to)] + ([("given", give, offer.speaker)] if give is not None else [])
        self._trade = give is not None and any(goods.deed in (Deed.SELL, Deed.MAKE) and sale.deed is Deed.BUY
                                               and goods.color is sale.color for goods, sale in ((ask, give), (give, ask)))
        if self._trade and ask.deed is Deed.BUY:
            self._due.reverse()
        self._begin(turn)

    def _begin(self, turn: int) -> None:
        """What is due now is due since this turn, for so many whole turns, and nobody has seen yet that it can be done."""
        self._since, self._able = turn, False
        self._left = patience(self._due[0][1]) if self._due else 0

    @property
    def over(self) -> bool:
        return not self._due

    @property
    def since(self) -> int:
        """The turn in which what is due now became due. That turn does not count."""
        return self._since

    @property
    def open(self) -> list[tuple[Term, int, Optional[int]]]:
        """What is still to do: (term, whose it is, how many whole turns are left), None if the other half comes first."""
        return [(term, who, None if k else max(1, self._left)) for k, (_, term, who) in enumerate(self._due)]

    def follow(self, turn: int, actor: int, move, events: Iterable, after: GameState) -> list[tuple[str, str]]:
        """A move that `actor` made in `turn` of the game, as anyone at the table may see it. Returns what it settles:
        ("asked" or "given", KEPT, BROKEN or LAPSED)."""
        if self.over:
            return []
        events = tuple(events)
        if self._trade and len(self._due) > 1 and did(*self._due[1][1:], actor, move, events, after):
            settled = [(side, KEPT) for side, *_ in self._due]             # sold, so both did their part
            self.asked = self.given = True
            self._due = []
            return settled
        side, term, who = self._due[0]
        fate = self._judge(term, who, turn, actor, move, events, after)
        if fate is None:
            return []
        if fate != LAPSED:
            setattr(self, side, fate == KEPT)
        self._due = self._due[1:] if fate == KEPT else []
        self._begin(turn)
        return [(side, fate)]

    def _judge(self, term: Term, who: int, turn: int, actor: int, move, events, after: GameState) -> Optional[str]:
        clock = term.seat if term.deed is Deed.BID else who                # a bid waits for a delivery
        ends = actor == clock and turn > self._since and (isinstance(move, EndTurn) or after.turn > turn or after.game_over)
        self._left -= ends
        last = ends and self._left <= 0
        done = did(term, who, actor, move, events, after)
        if term.deed in SHOWN:
            done = done and (isinstance(move, EndTurn) or after.turn > turn or after.game_over)
        if term.deed in REFRAINS:
            return BROKEN if done else KEPT if last else None
        if done:
            return KEPT
        if term.deed is Deed.BID and done is False:                        # the bids are open
            if after.players[who].cash + after.delivery.bids[who] >= term.price:
                return BROKEN
            self.lapsed = "there was no money for it"
            return LAPSED
        if not self._able and after.current == who and isinstance(after.pending, ChooseAction):
            self._able = possible(term, who, after)
        if not last:
            return None
        if self._able and (term.deed is not Deed.BUY or for_sale(term, after)):
            return BROKEN
        self.lapsed = hindrance(term, who, after)
        return LAPSED


def patience(term: Term) -> int:
    """How many whole turns a promise may take. A turn makes only one container of a colour."""
    return AWAITED if term.deed is Deed.BID else max(term.turns, term.count if term.deed is Deed.MAKE else 1)


def on_offer(state: GameState, seat: int, side: Side, term: Term) -> int:
    """How many of its colour a store has for its price or less."""
    lots = state.players[seat].board.district(side).lots
    return sum(lot[term.color] for price, lot in lots.items() if price <= term.price)


def for_sale(term: Term, state: GameState) -> bool:
    """Whether the goods of a sale can still be bought at the price that was agreed."""
    return any(on_offer(state, term.seat, side, term) >= term.count for side in Side)


def _makes(state: GameState, who: int, color: Color) -> bool:
    board = state.players[who].board
    return (color in board.factories and state.supply.containers[color] > 0 and board.factory_space > 0
            and state.players[who].cash >= C.UNION_WAGE)


def possible(term: Term, who: int, state: GameState) -> bool:
    """Whether a player could do what a term says in a turn that starts here, as far as the open position tells."""
    player, board, color = state.players[who], state.players[who].board, term.color
    match term.deed:
        case Deed.SELL:
            missing = term.count - board.district(term.side).contents()[color]
            if term.side is Side.FACTORY:
                return missing <= _makes(state, who, color)
            there = sum(state.players[seat].board.factory_district.contents()[color] for seat in state.opponents(who))
            return missing <= max(0, min(there, board.harbor_space, player.cash))
        case Deed.MAKE:
            cost = board.next_factory_cost
            return _makes(state, who, color) or (color not in board.factories and state.supply.factories[color] > 0
                                                 and cost is not None and cost <= player.cash)
        case Deed.RUSH:
            return _makes(state, who, color)
        case Deed.BUY:
            room = {Side.FACTORY: board.harbor_space, Side.HARBOR: player.ship.space}
            return player.cash >= term.count * term.price and any(
                room[side] >= term.count and on_offer(state, term.seat, side, term) >= term.count for side in Side)
        case Deed.SHIP:
            return player.ship.cargo[color] > 0
        case Deed.LOWER:
            return board.district(term.side).stored() > 0
    return True


def hindrance(term: Term, who: int, state: GameState) -> str:
    """Why a promise came to nothing, from what lies open on the table."""
    player, board = state.players[who], state.players[who].board
    match term.deed:
        case Deed.BUY if not for_sale(term, state):
            here = max(on_offer(state, term.seat, side, term) for side in Side)
            held = max(state.players[term.seat].board.district(side).contents()[term.color] for side in Side)
            return (f"there was only {here} to buy" if here else "it cost more than that" if held >= term.count
                    else "there was none to buy")
        case Deed.BUY:
            return "there was no money for it" if player.cash < term.count * term.price else "there was no room for it"
        case Deed.MAKE | Deed.RUSH if not state.supply.containers[term.color]:
            return f"there is no {term.color.value} left"
        case Deed.MAKE | Deed.RUSH if term.color in board.factories and board.factory_space <= 0:
            return "there was no room for it"
        case Deed.MAKE:
            return "there was no money for it"
        case Deed.SHIP:
            return f"there was no {term.color.value} on the ship"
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
    if deed is Deed.SELL:
        return on_offer(after, who, term.side, term) >= term.count
    if deed is Deed.LOWER:
        prices = [price for price, lot in after.players[who].board.district(term.side).lots.items() if total(lot)]
        return bool(prices) and max(prices) <= term.price
    if deed is Deed.VISIT:
        return after.players[who].ship.harbor_owner == term.seat
    if deed is Deed.MAKE and term.count > 1:
        return after.players[who].board.factory_district.contents()[term.color] >= term.count
    if deed in (Deed.MAKE, Deed.RUSH):
        made = isinstance(move, Produce) and term.color in after.players[who].board.factories
        return made or deed is Deed.MAKE and isinstance(move, BuildFactory) and move.color is term.color
    if deed is Deed.SHIP:
        return isinstance(move, Sail) and move.to is Location.CONTAINER_ISLAND and after.players[who].ship.cargo[term.color] > 0
    if deed is Deed.PASS:
        return isinstance(move, (StartBankAuction, RaiseBankBid))
    seller, bought = bought_from(move, after, who)
    if seller != term.seat:
        return False
    if deed is Deed.SHUN:
        return bought is not None and len(bought) > 0
    return sum(n for price, color, n in bought.items if color is term.color and price <= term.price) >= term.count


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
    def term(value: Optional[Term]):
        return None if value is None else [value.deed.value, value.color and value.color.value, value.side and value.side.value,
                                           value.price, value.seat, value.count,
                                           *([value.turns] if value.turns > 1 else [])]
    return {"act": message.act.value, "to": message.to, "ask": term(message.ask), "give": term(message.give), "about": message.about}


def from_json(speaker: int, obj) -> Message:
    """Reads what a bot sent. Raises ValueError on anything else. The speaker is never the bot's to choose."""
    def number(value, optional: bool = True) -> Optional[int]:
        if value is None and optional or type(value) is int and -1 < value < 10000:
            return value
        raise ValueError("not a number")

    def term(value) -> Optional[Term]:
        if value is None:
            return None
        deed, color, side, price, seat, count, turns = value if len(value) > 6 else (*value, 1)
        return Term(Deed(deed), None if color is None else Color(color), None if side is None else Side(side), number(price),
                    number(seat), number(count, False), number(turns, False))
    try:
        return Message(speaker, Act(obj["act"]), number(obj["to"]), term(obj["ask"]), term(obj["give"]), number(obj["about"]))
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"not a message: {error}") from error
