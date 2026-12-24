"""What players say to each other: offers, answers and claims, as plain data.

Talk is no part of the rules. Nothing said here binds anybody, moves a piece or costs anything, and the engine never
hears of it. Everyone at the table hears every message, as around a real board. A message is only something a player
said: it may be a lie, and it never says more about the game than its speaker chose to.

An offer asks one player for a `Term` and may give one in return ("Sell red for $2 and I buy 2"). The other one takes
it, turns it down, or answers with another offer. A claim is a remark about cards, money or a rival.

`Pact` follows an agreement from the public moves alone, so all who listen can tell who kept their word."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable, Optional

from .components import Color
from .moves import (Bid, BuildFactory, EndTurn, FactoryPurchase, HarborPurchase, Produce, RaiseBankBid, Sail,
                    StartBankAuction)
from .events import BidsRevealed
from .state import GameState, Location, Side

OFFERS_A_TURN = 2        # offers one player may open in one turn of the game
CLAIMS_A_TURN = 1
COUNTERS = 2             # how often an offer may go back and forth
LIFE = 1                 # whole turns of the one asked that an offer without an answer stays open


class Act(str, Enum):
    OFFER = "offer"
    ACCEPT = "accept"
    DECLINE = "decline"
    CLAIM = "claim"


class Deed(str, Enum):
    """What a term is about. The first eight can be promised or asked for, the rest are claims."""
    SELL = "sell"        # has `count` of `color` in the `side` store for `price` or less
    MAKE = "make"        # makes `color`, or builds its factory
    BUY = "buy"          # buys `count` of `color` from `seat`, paying up to `price` each
    SHIP = "ship"        # takes `color` to Container Island
    BID = "bid"          # bids `price` or more on the next delivery of `seat`
    PASS = "pass"        # places no bid at the Bank
    SHUN = "shun"        # buys nothing from `seat`
    RUSH = "rush"        # takes `color` out of the supply, to end the game sooner
    LOVES = "loves"      # `color` is worth the most to me
    HATES = "hates"      # `color` is worth the least to me
    PURSE = "purse"      # I can spend `price` on this
    LEADS = "leads"      # `seat` is winning


CLAIMS = frozenset({Deed.LOVES, Deed.HATES, Deed.PURSE, Deed.LEADS})
NEEDS = {Deed.SELL: ("color", "side", "price"), Deed.MAKE: ("color",), Deed.BUY: ("color", "seat", "price"),
         Deed.SHIP: ("color",), Deed.BID: ("seat", "price"), Deed.PASS: (), Deed.SHUN: ("seat",), Deed.RUSH: ("color",),
         Deed.LOVES: ("color",), Deed.HATES: ("color",), Deed.PURSE: ("price",), Deed.LEADS: ("seat",)}
FIELDS = ("color", "side", "price", "seat")


@dataclass(frozen=True)
class Term:
    deed: Deed
    color: Optional[Color] = None
    side: Optional[Side] = None
    price: Optional[int] = None
    seat: Optional[int] = None
    count: int = 1

    @property
    def sound(self) -> bool:
        """Whether it says just what its deed needs."""
        return (all((getattr(self, name) is not None) == (name in NEEDS[self.deed]) for name in FIELDS)
                and 1 <= self.count <= 9 and (self.price is None or 0 <= self.price <= 99))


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
            return "" if self._said(who, Act.OFFER, state.turn) < OFFERS_A_TURN else "you have made enough offers this turn"
        offer = next((offer for offer in self.open(state) if offer.number == message.about), None)
        if offer is None or (offer.to, offer.speaker) != (who, to):
            return "that offer is no longer open"
        if message.act is Act.OFFER and self.depth(offer) >= COUNTERS:
            return "take it or leave it"
        return ""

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
    good if it never came to that. The one asked goes first, except that goods have to be for sale before anybody can buy
    them. The first has until the end of their next whole turn, the second until the end of their next whole turn after
    that. If what somebody was to buy is not there any more, the deal lapses and nobody broke it. Whoever listens calls
    `follow` after every move."""

    def __init__(self, offer: Message, turn: int):
        self.offer, self.turn = offer, turn
        self.asked: Optional[bool] = None
        self.given: Optional[bool] = None
        self._since = turn                       # what is due now is due since then
        ask, give = offer.ask, offer.give
        self._due = [("asked", ask, offer.to)] + ([("given", give, offer.speaker)] if give is not None else [])
        self._trade = give is not None and any(goods.deed in (Deed.SELL, Deed.MAKE) and sale.deed is Deed.BUY
                                               and goods.color is sale.color for goods, sale in ((ask, give), (give, ask)))
        if self._trade and ask.deed is Deed.BUY:
            self._due.reverse()

    @property
    def over(self) -> bool:
        return not self._due

    def follow(self, turn: int, actor: int, move, events: Iterable, after: GameState) -> None:
        """A move that `actor` made in `turn` of the game, as anyone at the table may see it."""
        if self.over:
            return
        events = tuple(events)
        if self._trade and did(*self._due[-1][1:], actor, move, events, after):       # sold, so both did their part
            for side, *_ in self._due:
                setattr(self, side, True)
            self._due = []
            return
        side, term, who = self._due[0]
        kept = self._judge(term, who, self._since, turn, actor, move, events, after)
        if kept is False and term.deed is Deed.BUY and not self._there(term, after):
            self._due = []
        elif kept is not None:
            setattr(self, side, kept)
            self._due, self._since = self._due[1:] if kept else [], turn

    @staticmethod
    def _there(term: Term, after: GameState) -> bool:
        """Whether the goods of a sale can still be bought at the price that was agreed."""
        board = after.players[term.seat].board
        return any(sum(lot[term.color] for price, lot in board.district(side).lots.items() if price <= term.price) >= term.count
                   for side in Side)

    @staticmethod
    def _judge(term: Term, who: int, since: int, turn: int, actor: int, move, events, after: GameState) -> Optional[bool]:
        ends = actor == who and (isinstance(move, EndTurn) or after.turn > turn or after.game_over)
        last = ends and turn > since
        done = did(term, who, actor, move, events, after)
        if term.deed is Deed.SELL:                       # what is on show once the seller is done
            done = done and ends
        if term.deed in (Deed.PASS, Deed.SHUN):          # kept by not doing it
            return False if done else True if last else None
        if term.deed is Deed.BID:                        # settled by the auction, not by a turn
            return done
        return True if done else False if last else None


def did(term: Term, who: int, actor: int, move, events: Iterable, after: GameState) -> Optional[bool]:
    """Whether this move does what the term says. For PASS and SHUN: whether it breaks it. For BID None until the bids
    on that delivery are open."""
    deed = term.deed
    if deed is Deed.BID:
        opened = next((event for event in events if isinstance(event, BidsRevealed) and not event.runoff), None)
        if opened is None or after.delivery is None or after.delivery.deliverer != term.seat:
            return None
        return next((amount >= term.price for bidder, amount, _ in opened.bids if bidder == who), None)
    if actor != who:
        return False
    if deed is Deed.SELL:
        lots = after.players[who].board.district(term.side).lots
        return sum(lot[term.color] for price, lot in lots.items() if price <= term.price) >= term.count
    if deed in (Deed.MAKE, Deed.RUSH):
        made = isinstance(move, Produce) and term.color in after.players[who].board.factories
        return made or deed is Deed.MAKE and isinstance(move, BuildFactory) and move.color is term.color
    if deed is Deed.SHIP:
        return isinstance(move, Sail) and move.to is Location.CONTAINER_ISLAND and after.players[who].ship.cargo[term.color] > 0
    if deed is Deed.PASS:
        return isinstance(move, (StartBankAuction, RaiseBankBid))
    seller, bought = _bought(move, after, who)
    if seller != term.seat:
        return False
    if deed is Deed.SHUN:
        return bought is not None and len(bought) > 0
    return sum(n for price, color, n in bought.items if color is term.color and price <= term.price) >= term.count


def _bought(move, after: GameState, who: int):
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
                                           value.price, value.seat, value.count]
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
        deed, color, side, price, seat, count = value
        return Term(Deed(deed), None if color is None else Color(color), None if side is None else Side(side), number(price),
                    number(seat), number(count, False))
    try:
        return Message(speaker, Act(obj["act"]), number(obj["to"]), term(obj["ask"]), term(obj["give"]), number(obj["about"]))
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"not a message: {error}") from error
