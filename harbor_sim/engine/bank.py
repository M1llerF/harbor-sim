from __future__ import annotations

from collections import Counter
from typing import Iterable, Optional

from .. import components as C
from ..components import Color
from ..containers import Bag, sub_bags
from ..decisions import ChooseBankPlacement, ChooseReshelving, ChooseSeizure
from ..moves import (BankBid, CashBid, PlaceInBank, RaiseBankBid, RepayLoan, Reshelve,
                     Seize, StartBankAuction, TakeLoan)
from ..state import Auction, District, GameState, LotKind, Player
from .dispatch import handle
from .errors import require


def pay_bank_cash(state: GameState, amount: int) -> None:
    lots = state.bank.open_lots(LotKind.CASH)
    for k in range(amount):
        state.bank.cash_lots[lots[k % len(lots)]] += 1


def pay_bank_containers(state: GameState, order: Iterable[Color]) -> None:
    lots = state.bank.open_lots(LotKind.CONTAINER)
    for k, color in enumerate(order):
        state.bank.container_lots[lots[k % len(lots)]][color] += 1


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
        pay_bank_containers(state, orders[0])


@handle.register
def _place_in_bank(move: PlaceInBank, state: GameState, decision: ChooseBankPlacement) -> None:
    require(Bag.of(move.order) == decision.containers, "order must use exactly the containers being paid")
    pay_bank_containers(state, move.order)


# --- loans ---------------------------------------------------------------------

def can_take_loans(state: GameState, player: Player, count: int = 1) -> bool:
    return count >= 0 and player.loans + count <= C.MAX_LOANS and state.supply.loan_cards >= count


def can_repay(player: Player) -> bool:
    return player.loans > 0 and player.cash >= C.LOAN_AMOUNT


def take_loans(state: GameState, player: Player, count: int) -> None:
    player.loans += count
    player.cash += C.LOAN_AMOUNT * count
    state.supply.loan_cards -= count


@handle.register
def _take_loan(move: TakeLoan, state: GameState, decision) -> None:
    player = state.players[decision.actor]
    require(can_take_loans(state, player), "no loan available")
    take_loans(state, player, 1)


@handle.register
def _repay_loan(move: RepayLoan, state: GameState, decision) -> None:
    player = state.players[decision.actor]
    require(can_repay(player), "no loan to repay or not enough cash")
    player.cash -= C.LOAN_AMOUNT
    player.loans -= 1
    state.supply.loan_cards += 1


def settle_interest(state: GameState) -> None:
    player = state.active_player
    paid = unpaid = 0
    for _ in range(player.loans):
        if player.cash < C.LOAN_INTEREST and can_take_loans(state, player):
            take_loans(state, player, 1)
        if player.cash >= C.LOAN_INTEREST:
            player.cash -= C.LOAN_INTEREST
            paid += C.LOAN_INTEREST
        else:
            unpaid += 1
    pay_bank_cash(state, paid)
    if unpaid:
        start_seizure(state, player.index, unpaid)


# --- default -------------------------------------------------------------------

Seized = tuple[Color, Optional[int]]


def _seizure_pools(state: GameState, victim: int) -> list[Counter]:
    player = state.players[victim]

    def unpriced(counter: Counter) -> Counter:
        return Counter({(color, None): n for color, n in counter.items() if n > 0})

    def priced(district: District) -> Counter:
        return Counter({(color, price): n for price, lot in district.lots.items()
                        for color, n in lot.items() if n > 0})

    return [unpriced(state.island[victim]), unpriced(player.ship.cargo),
            unpriced(state.bank.holding[victim]),
            priced(player.board.harbor_district), priced(player.board.factory_district)]


def seizure_options(state: GameState, victim: int, count: int) -> list[tuple[Seized, ...]]:
    pools = _seizure_pools(state, victim)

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


def _remove_seized(state: GameState, victim: int, taken: tuple[Seized, ...]) -> None:
    player = state.players[victim]
    for color, price in taken:
        pools = _seizure_pools(state, victim)
        source = next(i for i, p in enumerate(pools) if +p)
        if source == 0:
            state.island[victim][color] -= 1
        elif source == 1:
            player.ship.cargo[color] -= 1
        elif source == 2:
            state.bank.holding[victim][color] -= 1
        else:
            district = player.board.harbor_district if source == 3 else player.board.factory_district
            district.lots[price][color] -= 1


def seize(state: GameState, victim: int, taken: tuple[Seized, ...]) -> None:
    _remove_seized(state, victim, taken)
    pay_bank_containers(state, [color for color, _ in taken])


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


# --- bank auctions -------------------------------------------------------------

def can_call_bank(state: GameState) -> bool:
    turn = state.turn_state
    return not (turn.called_bank or turn.won_bank_auction or state.end_triggered)


def bid_is_affordable(player: Player, bid: BankBid, minimum: int) -> bool:
    if bid.size < max(minimum, 1):
        return False
    if isinstance(bid, CashBid):
        return bid.amount <= player.cash
    return player.board.factory_district.holds(bid.factory) and player.board.harbor_district.holds(bid.harbor)


def _place_bid(player: Player, auction: Auction, bid: BankBid) -> None:
    if isinstance(bid, CashBid):
        player.cash -= bid.amount
        auction.cash_bid = bid.amount
        return
    for district, lots in ((player.board.factory_district, bid.factory),
                           (player.board.harbor_district, bid.harbor)):
        district.remove(lots)
        district.reserve_tokens += len(lots)
    auction.factory_bid = bid.factory.counter()
    auction.harbor_bid = bid.harbor.counter()


def _clear_reserve_tokens(player: Player) -> None:
    player.board.factory_district.reserve_tokens = 0
    player.board.harbor_district.reserve_tokens = 0


@handle.register
def _start_auction(move: StartBankAuction, state: GameState, decision) -> None:
    bank, player = state.bank, state.players[decision.actor]
    kind = move.bid.kind
    require(can_call_bank(state), "cannot call the Bank this turn")
    require(bank.auction_tokens > 0 and bank.auction_on(kind) is None, f"cannot start a {kind.value} auction")
    require(0 <= move.lot < C.BANK_LOT_COUNT, "no such lot")
    require(bid_is_affordable(player, move.bid, 1), "bid is not available")

    auction = Auction(kind, move.lot, player.index)
    _place_bid(player, auction, move.bid)
    bank.auctions.append(auction)
    bank.auction_tokens -= 1
    state.turn_state.called_bank = True


@handle.register
def _raise_bid(move: RaiseBankBid, state: GameState, decision) -> None:
    player = state.players[decision.actor]
    auction = state.bank.auction_on(move.bid.kind)
    require(can_call_bank(state), "cannot call the Bank this turn")
    require(auction is not None and auction.bidder != player.index, "no opponent's auction to outbid")
    require(bid_is_affordable(player, move.bid, auction.bid_size + 1), "bid is too low or not available")

    outbid = state.players[auction.bidder]
    returning = (Bag.of(auction.factory_bid), Bag.of(auction.harbor_bid))
    outbid.cash += auction.cash_bid
    _clear_reserve_tokens(outbid)
    auction.bidder, auction.cash_bid = player.index, 0
    auction.factory_bid, auction.harbor_bid = Counter(), Counter()
    _place_bid(player, auction, move.bid)
    state.turn_state.called_bank = True
    if any(returning):
        state.pending = ChooseReshelving(outbid.index, *returning)


@handle.register
def _reshelve(move: Reshelve, state: GameState, decision: ChooseReshelving) -> None:
    board = state.players[decision.actor].board
    factory, harbor = board.factory_district, board.harbor_district
    require(factory.is_arrangement(move.factory, factory.contents() + decision.factory.counter()),
            "factory layout must hold its containers plus those returned")
    require(harbor.is_arrangement(move.harbor, harbor.contents() + decision.harbor.counter()),
            "harbor layout must hold its containers plus those returned")
    factory.arrange(move.factory)
    harbor.arrange(move.harbor)


def win_auction(state: GameState, auction: Auction, *, ask: bool = True) -> None:
    bank, player = state.bank, state.players[auction.bidder]
    bank.auctions.remove(auction)
    bank.auction_tokens += 1
    if auction.kind is LotKind.CONTAINER:
        bank.holding[player.index] += bank.container_lots[auction.lot]
        bank.container_lots[auction.lot] = Counter()
        pay_bank_cash(state, auction.cash_bid)
    else:
        player.cash += bank.cash_lots[auction.lot]
        bank.cash_lots[auction.lot] = 0
        _clear_reserve_tokens(player)
        request_placement(state, player.index, Bag.of(auction.factory_bid + auction.harbor_bid), ask=ask)
