"""The Off-Shore Bank: auctions, loans, interest and seizures."""

from __future__ import annotations

from collections import Counter
from typing import Callable, Iterable, Optional

from .. import components as C
from ..components import Color
from ..containers import Bag, sub_bags
from ..decisions import ChooseBankPlacement, ChooseReshelving, ChooseSeizure
from ..moves import (BankBid, CashBid, PlaceInBank, RaiseBankBid, RepayLoan, Reshelve,
                     Seize, StartBankAuction, TakeLoan)
from ..state import Auction, District, GameState, LotKind, Player, Side
from ..zones import ZoneId, bank_bid, bank_cash, bank_lot, holding, in_hand, island, lot, purse, ship
from . import ledger
from .dispatch import handle
from .errors import require
from .ledger import can_repay, can_take_loans


def pay_bank_cash(state: GameState, payer: ZoneId, amount: int) -> None:
    """Deals the dollars one at a time over the open cash lots, lowest lot first."""
    if amount == 0:
        return
    lots = state.bank.open_lots(LotKind.CASH)
    for i, lot_index in enumerate(lots):
        share = amount // len(lots) + (1 if i < amount % len(lots) else 0)
        ledger.pay(state, payer, bank_cash(lot_index), share)


def pay_bank_containers(state: GameState, source: ZoneId, order: Iterable[Color]) -> None:
    """Deals the containers in `order` over the open container lots, lowest lot first."""
    lots = state.bank.open_lots(LotKind.CONTAINER)
    for k, color in enumerate(order):
        ledger.transfer(state, source, bank_lot(lots[k % len(lots)]), {color: 1})


def placement_orders(state: GameState, containers: Bag) -> list[tuple[Color, ...]]:
    lots = len(state.bank.open_lots(LotKind.CONTAINER))
    sizes = [len(range(i, len(containers), lots)) for i in range(lots)]

    def splits(remaining: Counter, index: int) -> Iterable[list[list[Color]]]:
        if index == len(sizes):
            yield []
            return
        for group in sub_bags(remaining, sizes[index]):
            for rest in splits(remaining - group, index + 1):
                yield [sorted(group.elements())] + rest

    return [tuple(groups[k % lots][k // lots] for k in range(len(containers)))
            for groups in splits(containers.counter(), 0)]


def request_placement(state: GameState, actor: int, containers: Bag, *, ask: bool = True) -> None:
    orders = placement_orders(state, containers)
    if ask and len(orders) > 1:
        state.pending = ChooseBankPlacement(actor, containers)
    else:
        pay_bank_containers(state, in_hand(actor), orders[0])


@handle.register
def _place_in_bank(move: PlaceInBank, state: GameState, decision: ChooseBankPlacement) -> None:
    require(Bag.of(move.order) == decision.containers, "order must use exactly the containers being paid")
    pay_bank_containers(state, in_hand(decision.actor), move.order)


@handle.register
def _take_loan(move: TakeLoan, state: GameState, decision) -> None:
    require(can_take_loans(state, decision.actor), "you cannot take another loan")
    ledger.borrow(state, decision.actor, 1)


@handle.register
def _repay_loan(move: RepayLoan, state: GameState, decision) -> None:
    require(can_repay(state, decision.actor), "you have no loan to repay, or not enough money for it")
    ledger.repay(state, decision.actor)


def settle_interest(state: GameState) -> None:
    player = state.active_player
    paid = unpaid = 0
    for _ in range(player.loans):
        # The interest is collected after the loop, so the Bank's lots fill in one pass.
        if player.cash - paid < C.LOAN_INTEREST and can_take_loans(state, player.index):
            ledger.borrow(state, player.index, 1)
        if player.cash - paid >= C.LOAN_INTEREST:
            paid += C.LOAN_INTEREST
        else:
            unpaid += 1
    pay_bank_cash(state, purse(player.index), paid)
    if unpaid:
        start_seizure(state, player.index, unpaid)


Seized = tuple[Color, Optional[int]]


def _seizure_pools(state: GameState, victim: int) -> list[tuple[Callable[[Optional[int]], ZoneId], Counter]]:
    """(zone for a seized price, pool of (colour, price)) in the order the rules seize from."""
    player = state.players[victim]

    def unpriced(counter: Counter) -> Counter:
        return Counter({(color, None): n for color, n in counter.items() if n > 0})

    def priced(district: District) -> Counter:
        return Counter({(color, price): n for price, lot in district.lots.items()
                        for color, n in lot.items() if n > 0})

    return [(lambda price: island(victim), unpriced(state.island[victim])),
            (lambda price: ship(victim), unpriced(player.ship.cargo)),
            (lambda price: holding(victim), unpriced(state.bank.holding[victim])),
            (lambda price: lot(Side.HARBOR, victim, price), priced(player.board.harbor_district)),
            (lambda price: lot(Side.FACTORY, victim, price), priced(player.board.factory_district))]


def seizure_options(state: GameState, victim: int, count: int) -> list[tuple[Seized, ...]]:
    pools = [pool for _, pool in _seizure_pools(state, victim)]

    def options(remaining: int) -> Iterable[tuple[Seized, ...]]:
        pool = next((p for p in pools if +p), None)
        if remaining == 0 or pool is None:
            yield ()
            return
        for item in [key for key, n in pool.items() if n > 0]:
            pool[item] -= 1
            for rest in options(remaining - 1):
                yield (item, *rest)
            pool[item] += 1

    return list(dict.fromkeys(options(count)))


def seize(state: GameState, victim: int, taken: tuple[Seized, ...]) -> None:
    lots = state.bank.open_lots(LotKind.CONTAINER)
    for k, (color, price) in enumerate(taken):
        source = next(zone_for for zone_for, pool in _seizure_pools(state, victim) if +pool)
        ledger.transfer(state, source(price), bank_lot(lots[k % len(lots)]), {color: 1})


def start_seizure(state: GameState, victim: int, count: int) -> None:
    options = seizure_options(state, victim, count)
    if len(options) == 1:
        seize(state, victim, options[0])
    else:
        state.pending = ChooseSeizure(state.right_of(victim), victim, count)


@handle.register
def _seize(move: Seize, state: GameState, decision: ChooseSeizure) -> None:
    require(move.taken in seizure_options(state, decision.victim, decision.count),
            "seizure must follow the default order")
    seize(state, decision.victim, move.taken)


def can_call_bank(state: GameState) -> bool:
    turn = state.turn_state
    return not (turn.called_bank or turn.won_bank_auction or state.end_triggered)


def bid_is_affordable(player: Player, bid: BankBid, minimum: int) -> bool:
    if bid.size < max(minimum, 1):
        return False
    if isinstance(bid, CashBid):
        return bid.amount <= player.cash
    return player.board.factory_district.holds(bid.factory) and player.board.harbor_district.holds(bid.harbor)


def _place_bid(state: GameState, bidder: int, bid: BankBid) -> None:
    if isinstance(bid, CashBid):
        ledger.pay(state, purse(bidder), bank_bid(bidder), bid.amount)
        return
    for side, lots in ((Side.FACTORY, bid.factory), (Side.HARBOR, bid.harbor)):
        for price, colors in lots.by_price().items():
            ledger.transfer(state, lot(side, bidder, price), bank_bid(bidder, side), colors)
        ledger.reserve_storage(state, bidder, side, len(lots))


def _return_bid(state: GameState, auction: Auction) -> None:
    """Gives an outbid leader back their cash, or their containers in hand to reshelve."""
    bidder = auction.bidder
    ledger.pay(state, bank_bid(bidder), purse(bidder), auction.cash_bid)
    if auction.kind is LotKind.CASH:
        ledger.release_storage(state, bidder)
        for side in Side:
            ledger.transfer_all(state, bank_bid(bidder, side), in_hand(bidder))


@handle.register
def _start_auction(move: StartBankAuction, state: GameState, decision) -> None:
    bank, player = state.bank, state.players[decision.actor]
    kind = move.bid.kind
    require(can_call_bank(state), "you cannot call the Bank this turn")
    require(bank.auction_tokens > 0 and bank.auction_on(kind) is None, "no auction can start there now")
    require(0 <= move.lot < C.BANK_LOT_COUNT, "the Bank has no such lot")
    require(bid_is_affordable(player, move.bid, 1), "you do not have what you bid")

    ledger.open_auction(state, kind, move.lot, player.index)
    _place_bid(state, player.index, move.bid)
    state.turn_state.called_bank = True


@handle.register
def _raise_bid(move: RaiseBankBid, state: GameState, decision) -> None:
    player = state.players[decision.actor]
    auction = state.bank.auction_on(move.bid.kind)
    require(can_call_bank(state), "you cannot call the Bank this turn")
    require(auction is not None and auction.bidder != player.index, "there is no rival's bid to beat")
    require(bid_is_affordable(player, move.bid, auction.bid_size + 1), "the bid is too low, or you do not have what you bid")

    outbid = auction.bidder
    returning = (Bag.of(auction.factory_bid), Bag.of(auction.harbor_bid))
    _return_bid(state, auction)
    ledger.take_lead(state, auction, player.index)
    _place_bid(state, player.index, move.bid)
    state.turn_state.called_bank = True
    if any(returning):
        state.pending = ChooseReshelving(outbid, *returning)


@handle.register
def _reshelve(move: Reshelve, state: GameState, decision: ChooseReshelving) -> None:
    board = state.players[decision.actor].board
    factory, harbor = board.factory_district, board.harbor_district
    require(factory.is_arrangement(move.factory, factory.contents() + decision.factory.counter()),
            "factory layout must hold its containers plus those returned")
    require(harbor.is_arrangement(move.harbor, harbor.contents() + decision.harbor.counter()),
            "harbor layout must hold its containers plus those returned")
    returned = in_hand(decision.actor)
    ledger.arrange(state, decision.actor, Side.FACTORY, move.factory, [(returned, decision.factory.counter())])
    ledger.arrange(state, decision.actor, Side.HARBOR, move.harbor, [(returned, decision.harbor.counter())])


def win_auction(state: GameState, auction: Auction, *, ask: bool = True) -> None:
    winner = auction.bidder
    if auction.kind is LotKind.CONTAINER:
        ledger.transfer_all(state, bank_lot(auction.lot), holding(winner))
        pay_bank_cash(state, bank_bid(winner), auction.cash_bid)
        ledger.close_auction(state, auction)
        return
    won = Bag.of(auction.factory_bid + auction.harbor_bid)
    ledger.pay(state, bank_cash(auction.lot), purse(winner), state.bank.cash_lots[auction.lot])
    ledger.release_storage(state, winner)
    for side in Side:
        ledger.transfer_all(state, bank_bid(winner, side), in_hand(winner))
    ledger.close_auction(state, auction)
    request_placement(state, winner, won, ask=ask)
