"""Which offers make sense between two players now, already filled in: the menu's lines, and what the simple bots ask.

`ROWS` is the whole list. A row says which colours and prices it could be about, best first, and what it asks and
gives. It is left out where it has nothing to be about. Everything is read from the open position, never from a scoring
card, so a line of the menu tells the others nothing."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Optional

from .. import components as C
from ..components import COLORS, Color
from ..parley import OPEN, REFRAINS, Act, Deed, Message, Span, Term, filled, held, shows
from ..state import GameState, Side, total

USUAL = {Side.FACTORY: 2, Side.HARBOR: 4}        # what a container goes for
ISLAND_WORTH, AFLOAT_WORTH, STORE_WORTH = 4, 3, 2   # what one is worth to its owner, for who is ahead
POOR = 3                                         # dollars
NEAR_END = 7                                     # containers left of the two scarcest colours
RICH_LOT = (3, 6)                                # a Bank lot worth a fight: containers, dollars
OFFERS, CLAIMS = 5, 3                            # the most lines of each that a menu shows


@dataclass(frozen=True)
class Spot:
    """The open position as `me` sees it who talks to `to`."""
    state: GameState
    me: int
    to: int

    @property
    def mine(self):
        return self.state.players[self.me]

    @property
    def theirs(self):
        return self.state.players[self.to]

    def lowest(self, seat: int, side: Side, color: Color) -> Optional[int]:
        """The lowest price at which a seat has a colour for sale."""
        lots = self.state.players[seat].board.district(side).lots
        return min((price for price, lot in lots.items() if lot.get(color)), default=None)

    def stock(self, seat: int, side: Side) -> list[Color]:
        """The colours a seat has for sale, those it has most of first."""
        held = self.state.players[seat].board.district(side).contents()
        return sorted(held, key=lambda color: (-held[color], COLORS.index(color)))

    def count(self, seat: int, side: Side, color: Color, price: int) -> int:
        """How many of them a deal is about: one or two, as there are, and as the buyer has room and money for."""
        buyer = self.mine if seat == self.to else self.theirs
        room = buyer.board.harbor_space if side is Side.FACTORY else buyer.ship.space
        there = self.state.players[seat].board.district(side).contents()[color]
        return max(1, min(2, there, room, buyer.cash // max(1, price)))

    def leader(self) -> Optional[int]:
        """The rival of both who is well ahead of everybody else."""
        ranks = sorted(range(self.state.num_players), key=lambda seat: -standing(self.state, seat))
        ahead = standing(self.state, ranks[0]) - standing(self.state, ranks[1])
        return ranks[0] if ranks[0] not in (self.me, self.to) and ahead >= 3 else None

    def scarce(self) -> list[Color]:
        """The two colours whose end ends the game, once that is near."""
        left = self.state.supply.containers
        first, second = sorted(COLORS, key=lambda color: left[color])[:2]
        return [color for color in (first, second) if left[color]] if left[first] + left[second] <= NEAR_END else []

    def bank_is_hot(self) -> bool:
        bank = self.state.bank
        return bool(bank.auctions) or max(map(total, bank.container_lots)) >= RICH_LOT[0] or max(bank.cash_lots) >= RICH_LOT[1]


def standing(state: GameState, seat: int) -> int:
    """About what a player has, as far as the table shows it."""
    p = state.players[seat]
    return (p.cash - C.LOAN_END_PENALTY * p.loans + ISLAND_WORTH * total(state.island[seat])
            + AFLOAT_WORTH * (total(p.ship.cargo) + total(state.bank.holding[seat]))
            + STORE_WORTH * p.board.harbor_district.stored())


@dataclass(frozen=True)
class Idea:
    """An offer or a claim that could be made now, with what its colour and its price may be changed to."""
    kind: str
    ask: Optional[Term]
    give: Optional[Term]
    colors: tuple[Color, ...] = ()
    prices: tuple[int, ...] = ()
    rebuild: Callable = None

    @property
    def term(self) -> Term:
        return self.ask or self.give

    @property
    def price(self) -> Optional[int]:
        """The sum of the offer, on whichever side it is named."""
        return next((term.price for term in (self.ask, self.give) if term is not None and term.price is not None), None)

    def turned(self, price: int = 0, color: int = 0) -> "Idea":
        """The same with the price or the colour so many steps on. A price stops at its ends, colours go round."""
        now, shade = self.price, self.term.color
        if self.prices:
            k = self.prices.index(now) + price
            now = self.prices[max(0, min(len(self.prices) - 1, k))]
        if self.colors:
            shade = self.colors[(self.colors.index(shade) + color) % len(self.colors)]
        return self.rebuild(shade, None if color else now)

    def message(self, me: int, to: int) -> Message:
        return Message(me, Act.CLAIM, None, None, self.give) if self.ask is None else Message(me, Act.OFFER, to, self.ask, self.give)


@dataclass(frozen=True)
class Row:
    """`colors` and `prices` are what it can be about, `price` where it starts. `terms` makes (ask, give) of one of each."""
    kind: str
    terms: Callable
    when: Callable = lambda s: True
    colors: Optional[Callable] = None
    prices: Optional[Callable] = None
    price: Callable = lambda s, color, prices: prices[-1]

    def idea(self, s: Spot, color: Optional[Color] = None, price: Optional[int] = None) -> Optional[Idea]:
        if not self.when(s):
            return None
        colors = tuple(self.colors(s)) if self.colors else ()
        if self.colors and not colors:
            return None
        color = color if color in colors else colors[0] if colors else None
        prices = tuple(self.prices(s, color)) if self.prices else ()
        if self.prices and not prices:
            return None
        if prices and price not in prices:
            price = min(prices, key=lambda p: abs(p - self.price(s, color, prices)))
        ask, give = self.terms(s, color, price if prices else None)
        return Idea(self.kind, ask, give, colors, prices, lambda c, p: self.idea(s, c, p))


def _sale(side: Side) -> dict:
    """Buying from the other's store for less than they ask there."""
    def terms(s: Spot, color, price):
        count = s.count(s.to, side, color, price)
        return Term(Deed.SELL, color, side, price, count=count), Term(Deed.BUY, color, None, price, s.to, count)
    prices = C.FACTORY_LOT_PRICES if side is Side.FACTORY else C.HARBOR_LOT_PRICES
    return dict(terms=terms, prices=lambda s, color: [p for p in prices if p < s.lowest(s.to, side, color)],
                colors=lambda s: [c for c in s.stock(s.to, side) if s.lowest(s.to, side, c) > prices[0]])


def _makes(s: Spot) -> list[Color]:
    """What the other could make, first what they have none of."""
    stock = s.theirs.board.factory_district.contents()
    made = [c for c in s.theirs.board.factories if s.state.supply.containers[c]]
    return sorted(made, key=lambda c: (stock[c], s.mine.board.factory_district.contents()[c]))


def _my_goods(s: Spot) -> list[tuple[Side, Color]]:
    """What I have for sale that the other has room for."""
    sides = [side for side, room in ((Side.HARBOR, s.theirs.ship.space), (Side.FACTORY, s.theirs.board.harbor_space)) if room > 0]
    return [(side, color) for side in sides for color in s.stock(s.me, side)]


def _my_side(s: Spot, color: Color) -> Side:
    return next(side for side, c in _my_goods(s) if c is color)


def _sell(s: Spot, side: Side, color: Color, price: int) -> tuple[Term, Term]:
    count = s.count(s.me, side, color, price)
    return Term(Deed.BUY, color, None, price, s.me, count), Term(Deed.SELL, color, side, price, count=count)


def _bid(s: Spot, color, price):
    back = Term(Deed.BID, price=price, seat=s.to) if total(s.theirs.ship.cargo) else None
    return Term(Deed.BID, price=price, seat=s.me), back


def _bids(s: Spot, color) -> range:
    return range(1, max(2, min(25, s.theirs.cash + C.LOAN_AMOUNT * (s.theirs.loans < C.MAX_LOANS))) + 1)


def _dear(s: Spot) -> list[int]:
    """The prices below the highest one in the other's harbor store."""
    asked = [price for price, lot in s.theirs.board.harbor_district.lots.items() if total(lot)]
    return [price for price in C.HARBOR_LOT_PRICES if asked and price < max(asked)]


def _makes_enough(s: Spot, color: Color) -> int:
    """How many there can be once they have made one."""
    return min(2, s.theirs.board.factory_district.contents()[color] + 1)


def _bidding(s: Spot) -> bool:
    return s.state.delivery is not None and s.me in s.state.delivery.waiting


ROWS: tuple[Row, ...] = (
    Row("bid", _bid, when=lambda s: total(s.mine.ship.cargo) > 0 and s.state.delivery is None, prices=_bids,
        price=lambda s, color, prices: min(3 * total(s.mine.ship.cargo), max(2, s.theirs.cash))),
    Row("buy harbor", when=lambda s: s.mine.ship.space > 0 and s.mine.cash > 2, **_sale(Side.HARBOR)),
    Row("buy factory", when=lambda s: s.mine.board.harbor_space > 0 and s.mine.cash > 0, **_sale(Side.FACTORY)),
    Row("make", lambda s, color, price: (Term(Deed.MAKE, color), Term(Deed.BUY, color, None, price, s.to, _makes_enough(s, color))),
        when=lambda s: s.theirs.board.factory_space > 0, colors=_makes, prices=lambda s, color: C.FACTORY_LOT_PRICES,
        price=lambda s, color, prices: USUAL[Side.FACTORY]),
    Row("sell", lambda s, color, price: _sell(s, _my_side(s, color), color, price),
        colors=lambda s: dict.fromkeys(color for _, color in _my_goods(s)),
        prices=lambda s, color: [p for p in s.mine.board.district(_my_side(s, color)).lots if p <= s.lowest(s.me, _my_side(s, color), color)]),
    Row("shun", lambda s, color, price: (Term(Deed.SHUN, seat=s.leader()),) * 2, when=lambda s: s.leader() is not None),
    Row("pass", lambda s, color, price: (Term(Deed.PASS), None if any(a.bidder == s.me for a in s.state.bank.auctions) else Term(Deed.PASS)),
        when=lambda s: s.bank_is_hot() and all(a.bidder != s.to for a in s.state.bank.auctions)),
    Row("rush", lambda s, color, price: (Term(Deed.RUSH, color), Term(Deed.RUSH, color) if color in s.mine.board.factories else None),
        colors=lambda s: [c for c in s.scarce() if c in s.theirs.board.factories]),
    Row("lower", lambda s, color, price: (Term(Deed.LOWER, side=Side.HARBOR, price=price), Term(Deed.VISIT, seat=s.to)),
        when=lambda s: s.mine.ship.space > 0 and s.mine.cash > 2 and s.mine.ship.harbor_owner != s.to, prices=lambda s, color: _dear(s)),
    Row("yield", lambda s, color, price: (Term(Deed.YIELD, seat=s.me), Term(Deed.OPEN)),
        when=lambda s: s.bank_is_hot() and any(a.bidder == s.me for a in s.state.bank.auctions)),
    # Said to everyone. The prices of the first are what I might bid.
    Row("purse", lambda s, color, price: (None, Term(Deed.PURSE, price=price)), when=_bidding,
        prices=lambda s, color: range(0, min(25, s.mine.cash + C.LOAN_AMOUNT) + 1),
        price=lambda s, color, prices: 3 * total(s.state.players[s.state.delivery.deliverer].ship.cargo)),
    Row("loves", lambda s, color, price: (None, Term(Deed.LOVES, color)), colors=lambda s: COLORS),
    Row("leads", lambda s, color, price: (None, Term(Deed.LEADS, seat=s.leader() if s.leader() is not None else s.to)),
        when=lambda s: s.leader() is not None or standing(s.state, s.to) == max(standing(s.state, p.index) for p in s.state.players)),
    Row("poor", lambda s, color, price: (None, Term(Deed.POOR, seat=s.to)), when=lambda s: s.theirs.cash <= POOR),
)


def ideas(state: GameState, me: int, to: int, most: int = OFFERS) -> list[Idea]:
    """What `me` could say to `to` now, offers first: the `most` useful ones."""
    found = [idea for row in ROWS if (idea := row.idea(Spot(state, me, to))) is not None]
    offers = [idea for idea in found if idea.ask is not None]
    return offers[:most] + [idea for idea in found if idea.ask is None][:CLAIMS]


def counter(offer: Message, state: GameState) -> Optional[Message]:
    """The offer again, a dollar better for the one who was asked, or None if there is no such thing. What an offer leaves
    open is named."""
    if offer.is_open:
        return _named(offer, state)
    ask, give = offer.ask, offer.give
    if ask.deed in (Deed.SELL, Deed.BUY):                    # the seller wants more, the buyer wants to pay less
        up = ask.deed is Deed.SELL
        side = ask.side if up else give.side if give is not None and give.side else _side_of(state, offer.speaker, ask)
        price = ask.price + (1 if up else -1)
        if price not in (C.FACTORY_LOT_PRICES if side is Side.FACTORY else C.HARBOR_LOT_PRICES):
            return None
        count = min(ask.count, state.players[offer.speaker if up else offer.to].cash // price)      # what the buyer can pay
        if not count:
            return None
        sale = Term(Deed.SELL, ask.color, side, price, None, count, ask.turns, ask.span)
        buy = Term(Deed.BUY, ask.color, None, price, offer.to if up else offer.speaker, count, ask.turns, ask.span)
        ask, give = (buy, sale) if up else (sale, buy)
    elif ask.deed is Deed.BID and ask.price > 1 and total(state.players[offer.speaker].ship.cargo):
        ask, give = Term(Deed.YIELD, seat=offer.to), replace(ask, price=ask.price - 1)      # I bid less, and not for nothing
    elif ask.deed is Deed.MAKE and give is not None and give.deed is Deed.BUY and give.price + 1 in C.FACTORY_LOT_PRICES:
        ask, give = replace(give, price=give.price + 1), ask
    elif give is None and ask.deed in (Deed.PASS, Deed.SHUN) and offer.speaker not in ask.seats:
        give = ask                                            # only if you do the same
    elif give is None and ask.deed is Deed.YIELD and ask.seat == offer.speaker:
        ask, give = replace(ask, seat=offer.to), ask
    elif ask.deed is Deed.LOWER and give is not None and ask.price + 1 in (
            C.FACTORY_LOT_PRICES if ask.side is Side.FACTORY else C.HARBOR_LOT_PRICES):
        ask, give = give, replace(ask, price=ask.price + 1)
    else:
        return None
    return Message(offer.to, Act.OFFER, offer.speaker, ask, give, offer.number)


def _named(offer: Message, state: GameState) -> Optional[Message]:
    """What the one asked may well name: as many as make sense at a price that is usual, or for a whole half what they
    would ask for first."""
    ask, give, me, them = offer.ask, offer.give, offer.to, offer.speaker
    spot, wish, price, count = Spot(state, me, them), None, None, None
    if Deed.OPEN in (ask.deed, give and give.deed):
        wanted, mine = give.deed is Deed.OPEN, give if ask.deed is Deed.OPEN else ask      # (to want what is given is no answer)
        for idea in ideas(state, me, them, 99):
            if None not in (idea.ask, idea.give) and mine.deed not in (idea.ask.deed, idea.give.deed):
                wish = idea.ask if wanted else idea.give
                if not wish.is_open:
                    break
        else:
            wish = Term(Deed.YIELD, seat=me if wanted else them)
    term = next((term for term in (ask, give) if term is not None and OPEN in (term.price, term.count)), None)
    if term is None:
        return filled(offer, term=wish)
    owner = me if ask.deed is Deed.SELL or give is not None and give.deed is Deed.BUY else them
    if term.deed in (Deed.SELL, Deed.BUY, Deed.MAKE):
        side = next((half.side for half in (ask, give) if half.side is not None), None) or _side_of(state, owner, term)
        asked = min((p for color in term.colors if (p := spot.lowest(owner, side, color)) is not None), default=USUAL[side])
        price = max(1 if side is Side.FACTORY else 2, asked - (owner == them))         # a buyer wants it for a little less
        there = held(term, state.players[owner].board.district(side))
        buyer = state.players[them if owner == me else me]
        count = max(1, min(3, there, buyer.cash // (price if term.price is OPEN or term.price is None else max(1, term.price))))
    elif term.deed is Deed.BID:
        carrier = state.players[term.seat]
        price = max(1, min(3 * total(carrier.ship.cargo), state.players[me if term is ask else them].cash))
    elif term.deed is Deed.LOWER:
        prices = C.FACTORY_LOT_PRICES if term.side is Side.FACTORY else C.HARBOR_LOT_PRICES
        price = max(prices[0], max((p for p, lot in state.players[me if term is ask else them].board.district(term.side).lots.items() if total(lot)),
                                   default=USUAL[term.side]) - 1)
    return filled(offer, price, count, wish)


def in_stock(offer: Message, state: GameState) -> Message:
    """An offer that leaves something open, about no more goods than the seller has or can make at once. So whoever has one of
    the two can name a price for that one."""
    goods = next((term for term in offer.terms if term.deed is Deed.SELL), None) or next((t for t in offer.terms if t.deed is Deed.BUY), None)
    if not offer.is_open or goods is None or goods.count is OPEN:
        return offer
    seller = goods.seat if goods.deed is Deed.BUY else offer.to if goods is offer.ask else offer.speaker
    side, board = goods.side or _side_of(state, seller, goods), state.players[seller].board
    there = held(goods, board.district(side))
    if side is Side.FACTORY:
        there += min(board.factory_space, sum(color in board.factories and state.supply.containers[color] > 0 for color in goods.colors))
    if not 0 < there < goods.count:
        return offer
    fewer = lambda term: replace(term, count=there) if term is not None and term.deed in (Deed.SELL, Deed.BUY) else term
    return replace(offer, ask=fewer(offer.ask), give=fewer(offer.give))


def shorter(offer: Message) -> list[Message]:
    """The same offer with less time to stay away from something, for whoever finds the end of the game or three turns too long."""
    long = lambda term: term is not None and term.deed in REFRAINS and (term.span is Span.END or term.span is Span.TURNS and term.turns > 1)
    if not long(offer.ask):
        return []
    cut = lambda term, turns: replace(term, turns=turns, span=Span.TURNS) if long(term) else term
    return [replace(offer, ask=cut(offer.ask, turns), give=cut(offer.give, turns)) for turns in ((3, 1) if offer.ask.span is Span.END else (1,))]


def idle(term: Optional[Term], doer: int, state: GameState) -> bool:
    """Whether nobody has to do anything for a term, as things are so already: the goods are on the ship and go to the island
    anyway, the ship lies at that harbor, or nothing in the store costs more."""
    if term is None or term.is_open:
        return False
    player = state.players[doer]
    match term.deed:
        case Deed.SHIP:
            return any(player.ship.cargo[color] > 0 for color in term.colors)
        case Deed.VISIT:
            return player.ship.harbor_owner == term.seat
        case Deed.LOWER:
            return shows(term, doer, state)
    return False


def agreed(running: Message, ask: Optional[Term], give: Optional[Term], me: int) -> bool:
    """Whether a deal that still runs already holds one of these halves of an offer that `me` could make to the other side of it."""
    mine, theirs = (running.give, running.ask) if running.speaker == me else (running.ask, running.give)
    return any(None not in (old, new) and old.deed is new.deed and (not old.colors or bool(set(old.colors) & set(new.colors)))
               and (not old.seats or bool(set(old.seats) & set(new.seats))) for old, new in ((theirs, ask), (mine, give)))


def _side_of(state: GameState, seat: int, term: Term) -> Side:
    """In which store a seat has what a sale is about."""
    return Side.HARBOR if held(term, state.players[seat].board.harbor_district) else Side.FACTORY
