"""Each turn told in a few short steps, for whoever is watching: who did what, with what, for how much.

`Recaps.add` hears every committed move and writes the running turn's `Recap`, and `last` is the turn that has
just ended. A step is data, not text: its `parts` are words, containers, money and players, which the strip
draws as small pictures, and its `trails` are the zones pieces moved between, which the board draws.
It holds public facts only: a sealed bid adds nothing until the bids are revealed."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Iterable, Mapping, NamedTuple, Optional, Sequence, Union

from .. import components as C
from ..containers import Bag
from ..events import AuctionWon, BidsRevealed, Built, CashPaid, ContainersMoved, Event, LoanChanged, ShipMoved, TurnStarted
from ..moves import (AcceptBid, BuildFactory, BuildWarehouse, BuyOut, CashBid, FactoryPurchase, HarborPurchase,
                     LoadFromBank, Move, Produce, RaiseBankBid, RepayLoan, Reprice, Sail, Seize, StartBankAuction, TakeLoan)
from ..state import GameState, Location, LotKind
from ..zones import SUPPLY, ZoneId, ZoneKind, bank_cash, bank_lot


class Goods(NamedTuple):
    colours: tuple[str, ...]


class Money(NamedTuple):
    change: int


class Who(NamedTuple):
    seat: int


Part = Union[str, Goods, Money, Who]


@dataclass(frozen=True)
class Step:
    number: int                                    # counts up over the game: a later step has a higher one
    seat: int
    parts: tuple[Part, ...]
    trails: tuple[tuple[ZoneId, ZoneId], ...]      # (from, to) of containers and buildings, each pair once
    sailed: bool
    before: GameState = field(repr=False)          # where the pieces stood, for drawing the trails
    after: GameState = field(repr=False)
    money: dict[int, int] = field(default_factory=dict)      # each seat's change with this step (a delivery's when it closes)

    def text(self, names: Sequence[str]) -> str:
        def word(part: Part) -> str:
            if isinstance(part, Goods):
                counts = Counter(part.colours)
                return ", ".join(f"{n} {c}" for c, n in counts.items())
            if isinstance(part, Money):
                return f"{'+' if part.change >= 0 else '-'}${abs(part.change)}"
            return names[part.seat] if isinstance(part, Who) else part
        return " ".join(word(part) for part in self.parts)


@dataclass
class Recap:
    turn: int
    seat: int
    cash: tuple[int, ...]                          # everyone's money as the turn began
    steps: list[Step] = field(default_factory=list)
    money: dict[int, int] = field(default_factory=dict)      # each seat's change over the turn, once it has ended


class Recaps:
    def __init__(self, state: GameState):
        self._count = 0
        self.current = self._begin(state)
        self.last: Optional[Recap] = None          # the turn that ended most recently
        self._cash = self.current.cash             # everyone's money when a step last told of it

    @staticmethod
    def _begin(state: GameState) -> Recap:
        return Recap(state.turn, state.current, tuple(p.cash for p in state.players))

    def add(self, before: GameState, actor: int, move: Move, events: Iterable[Event], after: GameState) -> bool:
        """Hears a move that is final. True if it ended the turn."""
        events = [event for event in events if event.visible_to is None]
        split = next((k for k, event in enumerate(events) if isinstance(event, TurnStarted)), len(events))
        during, opening = events[:split], events[split:]
        revealed = next((event for event in during if isinstance(event, BidsRevealed)), None)
        parts = _parts(before, actor, move)
        if isinstance(move, (AcceptBid, BuyOut)):                        # the sale tells the bids too, in one step
            self.current.steps = [step for step in self.current.steps if step.parts[0] != "bids:"]
        if parts:
            self._step(actor, parts, during, before, after)
            if isinstance(move, (StartBankAuction, RaiseBankBid)):       # the lot it is about, to be marked
                lot = move.lot if isinstance(move, StartBankAuction) else before.bank.auction_on(move.bid.kind).lot
                self._mark(bank_lot(lot) if move.bid.kind is LotKind.CONTAINER else bank_cash(lot))
        if revealed is not None:
            self._bids(revealed, before, after)
        if split == len(events) and not after.game_over:
            self._tell_money(after)
            return False
        ended, later = self.current, Counter()     # interest and winnings that open the next turn are not this turn's
        for event in opening:
            if isinstance(event, CashPaid):
                for zone, sign in ((event.payer, -1), (event.payee, 1)):
                    if zone.kind is ZoneKind.PURSE:
                        later[zone.owner] += sign * event.amount
        changes = {p.index: p.cash - later[p.index] - ended.cash[p.index] for p in after.players}
        self._tell_money(after, later)
        ended.money = {seat: change for seat, change in changes.items() if change}
        self.last, self.current = ended, self._begin(after)
        self.current.cash = tuple(p.cash - later[p.index] for p in after.players)
        self._open(opening, before, after)
        self._tell_money(after)
        return True

    def _tell_money(self, state: GameState, later: Mapping[int, int] = {}) -> None:
        """What changed since money was last told goes with the latest step. Nothing is told while a delivery
        is open: what the bidders have put aside is their secret."""
        if state.delivery is not None or not self.current.steps:
            return
        cash = tuple(p.cash - later.get(p.index, 0) for p in state.players)
        changes = {seat: now - then for seat, (now, then) in enumerate(zip(cash, self._cash)) if now != then}
        self._cash = cash
        if changes:
            step = self.current.steps[-1]
            merged = Counter(step.money)
            for seat, change in changes.items():
                merged[seat] += change
            self.current.steps[-1] = replace(step, money=dict(merged))

    def _step(self, seat: int, parts: Sequence[Part], events: Iterable[Event], before: GameState, after: GameState) -> None:
        trails, sailed = [], False
        for event in events:
            if isinstance(event, ContainersMoved) and event.bag:
                trails.append((event.src, event.dst))
            elif isinstance(event, Built):
                trails.append((SUPPLY, event.dst))
            sailed = sailed or isinstance(event, ShipMoved)
        self._count += 1
        self.current.steps.append(Step(self._count, seat, tuple(parts), tuple(dict.fromkeys(trails)), sailed, before, after))

    def _mark(self, zone: ZoneId) -> None:
        step = self.current.steps[-1]
        self.current.steps[-1] = replace(step, trails=((SUPPLY, zone),))

    def _bids(self, revealed: BidsRevealed, before: GameState, after: GameState) -> None:
        """The opened bids, highest first. A runoff's are added to the first ones ("$6+1")."""
        first = {}
        if revealed.runoff:
            opened = next((k for k in range(len(self.current.steps) - 1, -1, -1) if self.current.steps[k].parts[0] == "bids:"), None)
            if opened is not None:
                parts = self.current.steps.pop(opened).parts[1:]
                first = {who.seat: said for who, said in zip(parts[::2], parts[1::2])}
        bids = {who: f"${bid}" for who, bid, _ in revealed.bids}
        order = {who: bid for who, bid, _ in revealed.bids}
        for who, said in first.items():
            bids[who] = f"{said}+{order[who]}" if who in order else said
        rank = {who: (int(first.get(who, "$0")[1:]) + order.get(who, 0)) for who in bids}
        told = [part for who in sorted(bids, key=lambda w: -rank[w]) for part in (Who(who), bids[who])]
        self._step(before.delivery.deliverer, ("bids:", *told), (), before, after)

    def _open(self, events: Sequence[Event], before: GameState, after: GameState) -> None:
        """What happens to a player as their turn starts: interest paid, a Bank auction won."""
        seat, interest = after.current, 0
        for event in events:
            if isinstance(event, CashPaid) and event.payer == ZoneId(ZoneKind.PURSE, seat) and event.payee.kind is ZoneKind.BANK_CASH:
                interest += event.amount
        if interest:
            self._step(seat, ("pays interest", Money(-interest)), (), before, after)
        for event in events:
            if isinstance(event, LoanChanged) and event.change > 0:
                self._step(event.player, ("must take a loan",), (), before, after)
            elif isinstance(event, AuctionWon):
                prize = (Goods(_colours(before.bank.container_lots[event.lot])) if event.kind is LotKind.CONTAINER
                         else Money(before.bank.cash_lots[event.lot]))
                self._step(event.winner, ("wins at the Bank:", prize), (), before, after)


def _colours(held) -> tuple[str, ...]:
    counts = held.counter() if isinstance(held, Bag) else held
    return tuple(c.value for c in C.COLORS for _ in range(counts[c]))


def _goods(lots) -> Goods:
    counts: Counter = Counter()
    for _, colour, n in lots.items:
        counts[colour] += n
    return Goods(_colours(counts))


def _parts(state: GameState, actor: int, move: Move) -> tuple[Part, ...]:
    """The move in words and pictures, or () for one that needs no telling (`state` is the one before it)."""
    player = state.players[actor]
    board = player.board
    match move:
        case BuildFactory(color):
            return f"builds a {color.value} factory", Money(-board.next_factory_cost)
        case BuildWarehouse():
            return "builds a warehouse", Money(-board.next_warehouse_cost)
        case Produce(layout):
            return "makes", Goods(_colours(layout.counter() - board.factory_district.contents())), Money(-1)
        case FactoryPurchase(seller, bought, _):
            return "buys", _goods(bought), "from", Who(seller), "factory", Money(-bought.cost())
        case HarborPurchase(bought):
            return "buys", _goods(bought), "from", Who(player.ship.harbor_owner), "harbor", Money(-bought.cost())
        case LoadFromBank(containers):
            return "loads", Goods(_colours(containers)), "at the Bank"
        case Reprice(side, _):
            return (f"changes {side.value} prices",)
        case StartBankAuction(lot, bid):
            return "bids", *_offer(bid), "for", _lot(state, bid.kind, lot)
        case RaiseBankBid(bid):
            auction = state.bank.auction_on(bid.kind)
            return "outbids", Who(auction.bidder), *_offer(bid), "for", _lot(state, bid.kind, auction.lot)
        case TakeLoan():
            return "takes a loan", Money(C.LOAN_AMOUNT)
        case RepayLoan():
            return "repays a loan", Money(-C.LOAN_AMOUNT)
        case AcceptBid(winner):
            bid = state.delivery.bids[winner]
            return "sells to", Who(winner), f"for ${bid}", *_others(state, winner), Money(2 * bid)
        case BuyOut():
            return "keeps the cargo", *_others(state, None), Money(-max(state.delivery.bids.values()))
        case Seize(taken):
            return "seizes", Goods(tuple(colour.value for colour, _ in taken)), "for unpaid interest"
        case Sail():
            return _sail(state, actor, move)
    return ()


def _others(state: GameState, winner: Optional[int]) -> tuple[Part, ...]:
    """The bids that did not get the cargo, highest first."""
    rest = sorted(((bid, who) for who, bid in state.delivery.bids.items() if who != winner), key=lambda b: (-b[0], b[1]))
    return ("over", *(part for bid, who in rest for part in (Who(who), f"${bid}"))) if rest else ()


def _offer(bid) -> tuple[Part, ...]:
    if isinstance(bid, CashBid):
        return (f"${bid.amount}",)
    return (Goods(_goods(bid.factory).colours + _goods(bid.harbor).colours),)


def _lot(state: GameState, kind: LotKind, lot: int) -> Part:
    return Goods(_colours(state.bank.container_lots[lot])) if kind is LotKind.CONTAINER else f"the ${state.bank.cash_lots[lot]} lot"


def _sail(state: GameState, actor: int, move: Sail) -> tuple[Part, ...]:
    match move.to:
        case Location.OCEAN:
            return ("sails out to sea",)
        case Location.CONTAINER_ISLAND:
            return "delivers", Goods(_colours(state.players[actor].ship.cargo))
        case Location.BANK:
            loaded = move.anchor.containers if isinstance(move.anchor, LoadFromBank) else None
            return ("sails to the Bank", *(("and loads", Goods(_colours(loaded))) if loaded else ()))
    where = ("sails to", Who(move.owner), "harbor")
    if isinstance(move.anchor, HarborPurchase):
        return (*where, "and buys", _goods(move.anchor.bought), Money(-move.anchor.bought.cost()))
    return where
