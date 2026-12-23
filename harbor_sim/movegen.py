"""Candidate moves for the pending decision.

The engine alone decides legality. This module only proposes moves. Choices
with too many variants to list (prices, purchases, bid sizes) are narrowed by
a PricingPolicy, so agents can swap in their own shortlist."""

from __future__ import annotations

from collections import Counter
from functools import lru_cache, singledispatch
from itertools import combinations, product
from typing import Iterable, Iterator, Protocol

from . import components as C
from .containers import Bag, Lots, sub_bags
from .decisions import (ChooseAction, ChooseBankPlacement, ChooseBid, ChooseDeliveryOutcome,
                        ChooseReshelving, ChooseRunoffBid, ChooseSeizure)
from .engine.actions import production_size, producible_colors, would_end_game
from .engine.bank import can_call_bank, placement_orders, seizure_options
from .engine.delivery import top_bid
from .engine.ledger import can_repay, can_take_loans
from .moves import (AcceptBid, Bid, BuildFactory, BuildWarehouse, BuyOut, CashBid, ContainerBid,
                    EndTurn, FactoryPurchase, HarborPurchase, LoadFromBank, Move, PlaceInBank,
                    Produce, RaiseBankBid, Reprice, Reshelve, Sail, Seize, StartBankAuction,
                    TakeLoan, RepayLoan)
from .state import District, GameState, Location, LotKind, Player, Side, total


class PricingPolicy(Protocol):
    """Narrows the choices with too many variants to a shortlist."""
    def layouts(self, contents: Counter, prices: tuple[int, ...]) -> Iterable[Lots]: ...
    def purchases(self, district: District, budget: int, room: int) -> Iterable[Lots]: ...
    def cash_bids(self, minimum: int, cash: int) -> Iterable[int]: ...
    def container_bids(self, player: Player, size: int) -> Iterable[ContainerBid]: ...
    def delivery_bids(self, cash: int) -> Iterable[int]: ...


def _cheapest_first(district: District) -> list[tuple[int, C.Color]]:
    return [(price, color) for price in sorted(district.lots)
            for color in sorted(district.lots[price]) for _ in range(district.lots[price][color])]


def _as_lots(units: Iterable[tuple[int, C.Color]]) -> Lots:
    return Lots(tuple(sorted((price, color, n) for (price, color), n in Counter(units).items())))


def _prefix_lots(units: list[tuple[int, C.Color]]) -> Iterator[tuple[int, Lots]]:
    """Yields (cost, lots) for each prefix of units, which must be sorted by price then colour."""
    items: list[tuple[int, C.Color, int]] = []
    cost = 0
    for price, color in units:
        cost += price
        if items and items[-1][:2] == (price, color):
            items[-1] = (price, color, items[-1][2] + 1)
        else:
            items.append((price, color, 1))
        yield cost, Lots(tuple(items))


@lru_cache(maxsize=4096)
def _one_price_per_color(stock: tuple[tuple[C.Color, int], ...],
                         prices: tuple[int, ...]) -> tuple[Lots, ...]:
    colors = [color for color, _ in stock]
    counts = [n for _, n in stock]
    if len(colors) <= 2:
        choices = product(prices, repeat=len(colors))
    else:
        choices = ((price,) * len(colors) for price in prices)
    return tuple(Lots(tuple(sorted(zip(chosen, colors, counts)))) for chosen in choices)


class SimplePricing:
    """Every container of a colour shares one price. Purchases take the cheapest first."""

    delivery_bid_steps = (1, 2, 3, 4, 6, 8, 10, 13, 16, 20, 25, 30)

    def layouts(self, contents: Counter, prices: tuple[int, ...]) -> Iterator[Lots]:
        stock = tuple((color, contents[color]) for color in sorted(contents) if contents[color] > 0)
        return iter(_one_price_per_color(stock, prices))

    def purchases(self, district: District, budget: int, room: int) -> Iterator[Lots]:
        if room <= 0:
            return
        units = _cheapest_first(district)
        runs = [units] + [[u for u in units if u[1] is color] for color in C.COLORS]
        offered: set[Lots] = set()
        for run in runs:
            for cost, bought in _prefix_lots(run[:room]):
                if cost > budget:
                    break
                if bought not in offered:
                    offered.add(bought)
                    yield bought

    def cash_bids(self, minimum: int, cash: int) -> Iterator[int]:
        return (amount for amount in (minimum, minimum + 1, minimum + 3, minimum + 6) if amount <= cash)

    def container_bids(self, player: Player, size: int) -> Iterator[ContainerBid]:
        factory = _cheapest_first(player.board.factory_district)
        harbor = _cheapest_first(player.board.harbor_district)
        if len(factory) + len(harbor) < size:
            return
        from_factory = min(size, len(factory))
        yield ContainerBid(_as_lots(factory[:from_factory]), _as_lots(harbor[:size - from_factory]))
        from_harbor = min(size, len(harbor))
        yield ContainerBid(_as_lots(factory[:size - from_harbor]), _as_lots(harbor[:from_harbor]))

    def delivery_bids(self, cash: int) -> Iterator[int]:
        yield 0
        yield from (amount for amount in self.delivery_bid_steps if amount <= cash)


def legal_moves(state: GameState, pricing: PricingPolicy = SimplePricing()) -> list[Move]:
    if state.pending is None or state.game_over:
        return []
    return list(dict.fromkeys(_candidates(state.pending, state, pricing)))


@singledispatch
def _candidates(decision, state: GameState, pricing: PricingPolicy) -> Iterable[Move]:
    raise TypeError(f"no move generator for {decision!r}")


@_candidates.register
def _(decision: ChooseAction, state: GameState, pricing: PricingPolicy) -> Iterator[Move]:
    player = state.players[decision.actor]
    if state.turn_state.actions_used < C.ACTIONS_PER_TURN:
        yield from _builds(state, player)
        yield from _production(state, player, pricing)
        yield from _factory_purchases(state, player, pricing)
        yield from _ship_moves(state, player, pricing)
        yield from _reprices(player, pricing)
        yield from _bank_calls(state, player, pricing)
        if can_take_loans(state, player.index):
            yield TakeLoan()
    if can_repay(state, player.index):
        yield RepayLoan()
    yield EndTurn()


def _builds(state: GameState, player: Player) -> Iterator[Move]:
    board = player.board
    cost = board.next_factory_cost
    if cost is not None and cost <= player.cash:
        for color in C.COLORS:
            if color not in board.factories and state.supply.factories[color] > 0:
                yield BuildFactory(color)
    cost = board.next_warehouse_cost
    if cost is not None and cost <= player.cash and state.supply.warehouses > 0:
        yield BuildWarehouse()


def _production(state: GameState, player: Player, pricing: PricingPolicy) -> Iterator[Move]:
    turn = state.turn_state
    if turn.produced or player.cash < C.UNION_WAGE:
        return
    district = player.board.factory_district
    stored = district.contents()
    for chosen in combinations(producible_colors(state, player), production_size(state, player)):
        produced = Counter(chosen)
        if turn.called_bank and would_end_game(state, produced):
            continue
        for layout in pricing.layouts(stored + produced, district.prices):
            yield Produce(layout)


def _factory_purchases(state: GameState, player: Player, pricing: PricingPolicy) -> Iterator[Move]:
    harbor = player.board.harbor_district
    stored, room = harbor.contents(), player.board.harbor_space
    for seller in state.opponents(player.index):
        source = state.players[seller].board.factory_district
        for bought in pricing.purchases(source, player.cash, room):
            for layout in pricing.layouts(stored + bought.counter(), harbor.prices):
                yield FactoryPurchase(seller, bought, layout)


def _harbor_purchases(state: GameState, player: Player, owner: int, pricing: PricingPolicy) -> Iterator[HarborPurchase]:
    source = state.players[owner].board.harbor_district
    for bought in pricing.purchases(source, player.cash, player.ship.space):
        yield HarborPurchase(bought)


def _loads(state: GameState, player: Player) -> Iterator[LoadFromBank]:
    holding = state.bank.holding[player.index]
    for size in range(min(player.ship.space, total(holding)), 0, -1):
        for containers in sub_bags(holding, size):
            yield LoadFromBank(Bag.of(containers))


def _ship_moves(state: GameState, player: Player, pricing: PricingPolicy) -> Iterator[Move]:
    ship = player.ship
    if ship.location is Location.HARBOR:
        yield from _harbor_purchases(state, player, ship.harbor_owner, pricing)
    elif ship.location is Location.BANK:
        yield from _loads(state, player)
    if ship.location is not Location.OCEAN:
        yield Sail(Location.OCEAN)
        return
    if total(ship.cargo) > 0:
        yield Sail(Location.CONTAINER_ISLAND)
    yield Sail(Location.BANK)
    for load in _loads(state, player):
        yield Sail(Location.BANK, anchor=load)
    for owner in state.opponents(player.index):
        yield Sail(Location.HARBOR, owner)
        for purchase in _harbor_purchases(state, player, owner, pricing):
            yield Sail(Location.HARBOR, owner, purchase)


def _reprices(player: Player, pricing: PricingPolicy) -> Iterator[Move]:
    for side in Side:
        district = player.board.district(side)
        current = district.layout()
        for layout in pricing.layouts(district.contents(), district.prices):
            if layout != current:
                yield Reprice(side, layout)


def _bank_calls(state: GameState, player: Player, pricing: PricingPolicy) -> Iterator[Move]:
    if not can_call_bank(state):
        return
    bank = state.bank
    if bank.auction_tokens > 0:
        if bank.auction_on(LotKind.CONTAINER) is None:
            for lot, containers in enumerate(bank.container_lots):
                if total(containers) > 0:
                    for amount in pricing.cash_bids(1, player.cash):
                        yield StartBankAuction(lot, CashBid(amount))
        if bank.auction_on(LotKind.CASH) is None:
            opening_bids = [bid for size in (1, 2, 3) for bid in pricing.container_bids(player, size)]
            for lot, cash in enumerate(bank.cash_lots):
                if cash > 0:
                    for bid in opening_bids:
                        yield StartBankAuction(lot, bid)
    for auction in bank.auctions:
        if auction.bidder == player.index:
            continue
        if auction.kind is LotKind.CONTAINER:
            for amount in pricing.cash_bids(auction.bid_size + 1, player.cash):
                yield RaiseBankBid(CashBid(amount))
        else:
            for bid in pricing.container_bids(player, auction.bid_size + 1):
                yield RaiseBankBid(bid)


def _delivery_bids(state: GameState, player: Player, pricing: PricingPolicy) -> Iterator[Move]:
    for amount in pricing.delivery_bids(player.cash):
        yield Bid(amount)
    if can_take_loans(state, player.index):
        for amount in pricing.delivery_bids(player.cash + C.LOAN_AMOUNT):
            if amount > player.cash:
                yield Bid(amount, loans=1)


@_candidates.register
def _(decision: ChooseBid, state: GameState, pricing: PricingPolicy) -> Iterator[Move]:
    return _delivery_bids(state, state.players[decision.actor], pricing)


@_candidates.register
def _(decision: ChooseRunoffBid, state: GameState, pricing: PricingPolicy) -> Iterator[Move]:
    return _delivery_bids(state, state.players[decision.actor], pricing)


@_candidates.register
def _(decision: ChooseDeliveryOutcome, state: GameState, pricing: PricingPolicy) -> Iterator[Move]:
    for winner in decision.candidates:
        yield AcceptBid(winner)
    deliverer = state.players[decision.actor]
    shortfall = top_bid(state.delivery) - deliverer.cash
    loans = max(0, -(-shortfall // C.LOAN_AMOUNT))
    if can_take_loans(state, deliverer.index, loans):
        yield BuyOut(loans)


@_candidates.register
def _(decision: ChooseReshelving, state: GameState, pricing: PricingPolicy) -> Iterator[Move]:
    board = state.players[decision.actor].board
    factory, harbor = board.factory_district, board.harbor_district
    factory_layouts = list(pricing.layouts(factory.contents() + decision.factory.counter(), factory.prices))
    harbor_layouts = list(pricing.layouts(harbor.contents() + decision.harbor.counter(), harbor.prices))
    for f, h in product(factory_layouts, harbor_layouts):
        yield Reshelve(f, h)


@_candidates.register
def _(decision: ChooseBankPlacement, state: GameState, pricing: PricingPolicy) -> Iterator[Move]:
    return (PlaceInBank(order) for order in placement_orders(state, decision.containers))


@_candidates.register
def _(decision: ChooseSeizure, state: GameState, pricing: PricingPolicy) -> Iterator[Move]:
    return (Seize(taken) for taken in seizure_options(state, decision.victim, decision.count))
