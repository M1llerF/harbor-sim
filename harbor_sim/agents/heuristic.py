"""A rule-based agent. It prunes the offered moves, steps each survivor on a determinized
copy of its view, and keeps the move whose resulting state it values most."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, fields, replace
from functools import lru_cache
from typing import Iterable, Optional, Sequence

import numpy as np

from .. import components as C
from ..components import COLORS, Color
from ..containers import Bag, Lots
from ..decisions import (ChooseAction, ChooseBankPlacement, ChooseBid, ChooseReshelving,
                         ChooseRunoffBid, ChooseSeizure)
from ..engine import step
from ..engine.scoring import island_value
from ..movegen import SimplePricing
from ..moves import (Bid, BuildFactory, CashBid, ContainerBid, EndTurn, FactoryPurchase,
                     HarborPurchase, LoadFromBank, Move, Produce, RaiseBankBid, RepayLoan, Reprice,
                     Sail, StartBankAuction, TakeLoan)
from ..state import District, GameState, Location, LotKind, Player, Side, total
from ..view import PlayerView, determinize
from ..zones import ZoneKind, leftover_value

Counts = tuple[int, ...]


@dataclass(frozen=True)
class HeuristicParams:
    """Every tunable number of the agent, in dollars or as a fraction.

    pricing:    lot price for every container put in the factory or harbor district.
    bidding:    sealed delivery bid as a share of what the cargo adds to our island, the total
                we go to in a runoff, and how far a bid must exceed our cash before we borrow.
    building:   worth of the first extra factory or warehouse at the start. Each further one
                is worth half the one before, and all shrink as the game runs down.
    bank_loans: cost of a loan beyond its $11 at the start (interest still to pay), the cash we
                like to keep and the bonus per dollar of it, the chance our Bank bid wins, and
                the worth of a container waiting in our Bank holding area.
    delivery:   share of their island gain we expect opponents to bid, discount on cargo not
                yet delivered, cost of the action to deliver, and cost of a ship left docked.
    valuation:  share of the asking price unsold factory and harbor stock is worth, share of the
                game left when stock starts sliding to its end-of-game value, weight on the
                opponents' mean score, reward for moving the game to its end, its growth per
                turn of no production, and weight on our lead in that reward.
    """

    factory_price: float = 2.0
    harbor_price: float = 4.0
    bid_fraction: float = 0.6
    runoff_fraction: float = 0.75
    bid_loan_margin: float = 6.0
    factory_value: float = 30.0
    warehouse_value: float = 8.0
    loan_cost: float = 6.0
    cash_reserve: float = 2.0
    reserve_bonus: float = 0.5
    bank_win_chance: float = 0.75
    bank_container_value: float = 4.5
    expected_bid_fraction: float = 0.75
    ship_discount: float = 0.9
    delivery_cost: float = 1.0
    dock_cost: float = 0.5
    factory_stock_share: float = 0.75
    harbor_stock_share: float = 0.7
    endgame_horizon: float = 0.2
    opponent_weight: float = 0.1
    progress_value: float = 20.0
    stall_urgency: float = 8.0
    lead_weight: float = 1.0

    @classmethod
    def names(cls) -> list[str]:
        return [f.name for f in fields(cls)]

    @classmethod
    def bounds(cls) -> tuple[np.ndarray, np.ndarray]:
        low, high = zip(*(BOUNDS[name] for name in cls.names()))
        return np.array(low, dtype=float), np.array(high, dtype=float)

    def to_vector(self) -> np.ndarray:
        return np.array([getattr(self, name) for name in self.names()], dtype=float)

    @classmethod
    def from_vector(cls, vector: Sequence[float]) -> HeuristicParams:
        """Values outside BOUNDS are clipped into them."""
        low, high = cls.bounds()
        clipped = np.clip(np.asarray(vector, dtype=float), low, high)
        return cls(**{name: float(x) for name, x in zip(cls.names(), clipped)})

    def with_group(self, group: str, source: HeuristicParams) -> HeuristicParams:
        """A copy with one PARAM_GROUPS group taken from `source`, e.g. to reset it to the default."""
        return replace(self, **{name: getattr(source, name) for name in PARAM_GROUPS[group]})


PARAM_GROUPS: dict[str, tuple[str, ...]] = {
    "pricing": ("factory_price", "harbor_price"),
    "bidding": ("bid_fraction", "runoff_fraction", "bid_loan_margin"),
    "building": ("factory_value", "warehouse_value"),
    "bank_loans": ("loan_cost", "cash_reserve", "reserve_bonus", "bank_win_chance", "bank_container_value"),
    "delivery": ("expected_bid_fraction", "ship_discount", "delivery_cost", "dock_cost"),
    "valuation": ("factory_stock_share", "harbor_stock_share", "endgame_horizon", "opponent_weight",
                  "progress_value", "stall_urgency", "lead_weight"),
}

BOUNDS: dict[str, tuple[float, float]] = {
    "factory_price": (1.0, 4.0),
    "harbor_price": (2.0, 6.0),
    "bid_fraction": (0.1, 1.0),
    "runoff_fraction": (0.1, 1.0),
    "bid_loan_margin": (0.0, 20.0),
    "factory_value": (0.0, 50.0),
    "warehouse_value": (0.0, 30.0),
    "loan_cost": (0.0, 20.0),
    "cash_reserve": (0.0, 12.0),
    "reserve_bonus": (0.0, 2.0),
    "bank_win_chance": (0.0, 1.0),
    "bank_container_value": (0.0, 8.0),
    "expected_bid_fraction": (0.1, 1.0),
    "ship_discount": (0.3, 1.0),
    "delivery_cost": (0.0, 15.0),
    "dock_cost": (0.0, 5.0),
    "factory_stock_share": (0.0, 1.2),
    "harbor_stock_share": (0.0, 1.2),
    "endgame_horizon": (0.02, 0.6),
    "opponent_weight": (0.0, 1.0),
    "progress_value": (0.0, 60.0),
    "stall_urgency": (0.0, 40.0),
    "lead_weight": (0.0, 3.0),
}

assert set(BOUNDS) == set(HeuristicParams.names()) == {n for g in PARAM_GROUPS.values() for n in g}


LEFTOVER_FACTORY = leftover_value(ZoneKind.FACTORY_LOT)
LEFTOVER_HARBOR = leftover_value(ZoneKind.HARBOR_LOT)
LEFTOVER_SHIP = leftover_value(ZoneKind.SHIP)

# Taking a loan and repaying one in the same turn would only loop.
_OPPOSITE_LOAN_MOVE = {TakeLoan: RepayLoan, RepayLoan: TakeLoan}


def _price(target: float, prices: tuple[int, ...]) -> int:
    return min(prices, key=lambda price: abs(price - target))


class HeuristicPricing(SimplePricing):
    """Puts every container of a district at one target price, and offers every whole-dollar
    delivery bid and a spread of Bank cash bids, so the agent can pick exact amounts."""

    def __init__(self, factory_price: float, harbor_price: float):
        self.targets = {C.FACTORY_LOT_PRICES: factory_price, C.HARBOR_LOT_PRICES: harbor_price}

    def layouts(self, contents: Counter, prices: tuple[int, ...]) -> Iterable[Lots]:
        price = _price(self.targets.get(prices, prices[0]), prices)
        yield Lots(tuple(sorted((price, color, n) for color, n in contents.items() if n > 0)))

    def cash_bids(self, minimum: int, cash: int) -> Iterable[int]:
        return (amount for amount in (minimum + step for step in (0, 1, 2, 3, 5, 8)) if amount <= cash)

    def delivery_bids(self, cash: int) -> Iterable[int]:
        return range(cash + 1)


_ZEROS = (0,) * len(COLORS)


def counts(counter: Counter) -> Counts:
    return tuple(map(counter.get, COLORS, _ZEROS))


def _plus(a: Counts, b: Counts) -> Counts:
    return tuple(x + y for x, y in zip(a, b))


@lru_cache(maxsize=1 << 16)
def island_points(card: tuple[Color, ...], island: Counts) -> int:
    return island_value(card, Counter(dict(zip(COLORS, island))))


@lru_cache(maxsize=1 << 16)
def marginal_points(cards: tuple[tuple[Color, ...], ...], island: Counts, cargo: Counts) -> float:
    """What the cargo adds to an island, averaged over the cards its owner might hold."""
    after = _plus(island, cargo)
    return sum(island_points(card, after) - island_points(card, island) for card in cards) / len(cards)


@lru_cache(maxsize=1 << 12)
def filled(cargo: Counts, space: int) -> Counts:
    """The cargo topped up to a full ship, adding whichever colour it has least of."""
    result = list(cargo)
    for _ in range(space):
        result[result.index(min(result))] += 1
    return tuple(result)


def remaining(state: GameState) -> float:
    """Share of the game left: the game ends when two colours run out of supply."""
    first, second = sorted(state.supply.containers[color] for color in COLORS)[:2]
    return max(0, first + second) / (2 * state.container_total[COLORS[0]])


def _diminishing(extra: int) -> float:
    """Each extra building is worth half the one before: 1, 1.5, 1.75, ..."""
    return 2 * (1 - 0.5 ** extra)


def _district_items(district: District) -> list[tuple[int, Color, int]]:
    return [(price, color, n) for price, lot in district.lots.items() for color, n in lot.items() if n > 0]


def _bid_funds(state: GameState, player: int) -> int:
    bidder = state.players[player]
    can_borrow = bidder.loans < C.MAX_LOANS and state.supply.loan_cards > 0
    return bidder.cash + C.LOAN_AMOUNT * can_borrow


def _produced_share(state: GameState) -> float:
    return 1 - total(state.supply.containers) / sum(state.container_total.values())


class HeuristicAgent:
    """Plays the move that leads to the position it values most."""

    def __init__(self, params: HeuristicParams = HeuristicParams(), seed: Optional[int] = None):
        self.params = params
        self.rng = random.Random(seed)
        self.pricing = HeuristicPricing(params.factory_price, params.harbor_price)
        self.seat = 0
        self.card: tuple[Color, ...] = ()
        self.rival_cards: tuple[tuple[Color, ...], ...] = ()
        self.root_left = 1.0
        self.root_lead = 0.0
        self.loan_turn: tuple[int, type] = (0, EndTurn)
        self.stagnant_turns = 0
        self.seen = (0, -1)

    def choose(self, view: PlayerView, moves: Sequence[Move]) -> Move:
        if len(moves) == 1:
            return moves[0]
        self.seat, self.card = view.viewer, view.scoring_card
        self.rival_cards = tuple(view.unseen_cards())
        # Stock, capacity and loans are valued with the clock as it stands before the move, so
        # that producing (which advances the clock) is not penalised for shrinking their worth.
        self.root_left = remaining(view.state)
        self.root_lead = self.lead(view.state)
        decision = view.pending
        self._watch_supply(view.state)
        if isinstance(decision, (ChooseBid, ChooseRunoffBid)):
            return self._bid(view.state, moves)
        if isinstance(decision, ChooseReshelving):
            return min(moves, key=lambda m: self._mispricing(m.factory, Side.FACTORY)
                       + self._mispricing(m.harbor, Side.HARBOR))
        if isinstance(decision, ChooseBankPlacement):
            return moves[0]
        if isinstance(decision, ChooseSeizure):
            return max(moves, key=lambda m: sum(price or 0 for _, price in m.taken))
        world = determinize(view, self.rng)
        candidates = self._shortlist(world, moves) if isinstance(decision, ChooseAction) else list(moves)
        choice = self._best(world, candidates)
        if isinstance(choice, (TakeLoan, RepayLoan)):
            self.loan_turn = (world.turn, type(choice))
        return choice

    def _watch_supply(self, state: GameState) -> None:
        """Counts our turns in a row in which no container left the supply."""
        if state.current != self.seat or state.turn == self.seen[0]:
            return
        supply = total(state.supply.containers)
        self.stagnant_turns = self.stagnant_turns + 1 if supply == self.seen[1] else 0
        self.seen = (state.turn, supply)

    def _best(self, world: GameState, candidates: list[Move]) -> Move:
        """A move that ends the turn is stepped into the next player's turn start (interest, Bank
        auction wins), which would happen whatever we do. Those effects are taken out, using
        EndTurn to measure them, so that ending the turn and acting are compared fairly."""
        here = self.value(world)
        turn_start_effect = 0.0
        if EndTurn() in candidates:
            turn_start_effect = self.value(step(world, EndTurn())) - here
        best, best_value = None, float("-inf")
        for move in candidates:
            if isinstance(move, EndTurn):
                value = here
            else:
                after = step(world, move)
                value = self.value(after)
                if after.current != self.seat or after.game_over:
                    value -= turn_start_effect
            if value > best_value + 1e-9:
                best, best_value = move, value
        return best

    def _bid(self, state: GameState, moves: Sequence[Move]) -> Move:
        p = self.params
        auction = state.delivery
        cargo = counts(state.players[auction.deliverer].ship.cargo)
        worth = marginal_points((self.card,), counts(state.island[self.seat]), cargo)
        if auction.runoff:
            budget = int(p.runoff_fraction * worth) - auction.bids[self.seat]
        else:
            budget = int(p.bid_fraction * worth)
        cash = state.players[self.seat].cash
        allowed = [m for m in moves if isinstance(m, Bid) and m.amount <= budget
                   and (m.loans == 0 or budget - cash >= p.bid_loan_margin)]
        if not allowed:
            return min(moves, key=lambda m: (m.amount, m.loans))
        return max(allowed, key=lambda m: (m.amount, -m.loans))

    def _mispricing(self, lots: Lots, side: Side) -> float:
        target = self.params.factory_price if side is Side.FACTORY else self.params.harbor_price
        return sum(abs(price - target) * n for price, _, n in lots.items)

    def _shortlist(self, world: GameState, moves: Sequence[Move]) -> list[Move]:
        me = world.players[self.seat]
        late = self._late(world)
        keep: list[Move] = [EndTurn()] if EndTurn() in moves else []
        best_layout: dict[tuple, tuple[float, Move]] = {}
        purchases, cargo_buys, bank_calls, factories = [], [], [], []
        for move in moves:
            if isinstance(move, EndTurn):
                continue
            if isinstance(move, Produce):
                self._keep_best_layout(best_layout, ("produce", Bag.of(move.layout.counter())), move,
                                       self._mispricing(move.layout, Side.FACTORY))
            elif isinstance(move, Reprice):
                current = me.board.district(move.side).layout()
                if self._mispricing(move.layout, move.side) < self._mispricing(current, move.side):
                    self._keep_best_layout(best_layout, ("reprice", move.side), move,
                                           self._mispricing(move.layout, move.side))
            elif isinstance(move, FactoryPurchase):
                self._keep_best_layout(best_layout, ("buy", move.seller, move.bought), move,
                                       self._mispricing(move.harbor, Side.HARBOR))
            elif isinstance(move, (HarborPurchase, LoadFromBank)) or (isinstance(move, Sail) and move.anchor):
                cargo_buys.append(move)
            elif isinstance(move, Sail):
                if move.to in (Location.OCEAN, Location.CONTAINER_ISLAND):
                    keep.append(move)
            elif isinstance(move, (StartBankAuction, RaiseBankBid)):
                bank_calls.append(move)
            elif isinstance(move, BuildFactory):
                factories.append(move)
            elif isinstance(move, (TakeLoan, RepayLoan)):
                if self.loan_turn != (world.turn, _OPPOSITE_LOAN_MOVE[type(move)]):
                    keep.append(move)
            else:
                keep.append(move)
        for _, move in best_layout.values():
            (purchases if isinstance(move, FactoryPurchase) else keep).append(move)
        if factories:
            keep.append(min(factories, key=lambda m: self._factory_crowding(world, m.color)))
            left = world.supply.containers
            scarcest = min(factories, key=lambda m: (left[m.color] == 0, left[m.color]))
            if scarcest not in keep:
                keep.append(scarcest)
        keep += self._top(purchases, lambda m: self._purchase_gain(late, m), 3)
        keep += self._top(cargo_buys, lambda m: self._cargo_gain(world, late, m), 3)
        keep += self._top(bank_calls, lambda m: self._bank_gain(world, late, m), 2)
        return keep

    @staticmethod
    def _keep_best_layout(best: dict, key: tuple, move: Move, mispricing: float) -> None:
        if key not in best or mispricing < best[key][0]:
            best[key] = (mispricing, move)

    @staticmethod
    def _top(moves: list[Move], gain, count: int) -> list[Move]:
        scored = sorted(((gain(m), i) for i, m in enumerate(moves)), reverse=True)
        return [moves[i] for g, i in scored[:count] if g > 0]

    def _factory_crowding(self, world: GameState, color: Color) -> tuple[int, int]:
        rivals = sum(color in world.players[o].board.factories for o in world.opponents(self.seat))
        return rivals, -world.supply.containers[color]

    def _purchase_gain(self, late: float, move: FactoryPurchase) -> float:
        n = len(move.bought)
        return n * self._stock_unit(self.params.harbor_price, self.params.harbor_stock_share,
                                    LEFTOVER_HARBOR, late) - move.bought.cost()

    def _cargo_gain(self, world: GameState, late: float, move: Move) -> float:
        anchor = move.anchor if isinstance(move, Sail) else move
        cargo = counts(world.players[self.seat].ship.cargo)
        if isinstance(anchor, HarborPurchase):
            added, cost = counts(anchor.bought.counter()), anchor.bought.cost()
        else:
            added = counts(anchor.containers.counter())
            cost = len(anchor.containers) * self._holding_unit(late)
        return self._cargo_worth(world, _plus(cargo, added), late) - self._cargo_worth(world, cargo, late) - cost

    def _bank_gain(self, world: GameState, late: float, move: Move) -> float:
        bid = move.bid
        if isinstance(bid, CashBid):
            auction = world.bank.auction_on(LotKind.CONTAINER)
            lot = move.lot if isinstance(move, StartBankAuction) else auction.lot
            prize = total(world.bank.container_lots[lot]) * self._holding_unit(late)
            return self.params.bank_win_chance * (prize - bid.amount)
        auction = world.bank.auction_on(LotKind.CASH)
        lot = move.lot if isinstance(move, StartBankAuction) else auction.lot
        return self.params.bank_win_chance * (world.bank.cash_lots[lot] - self._bid_stock_value(bid, late))

    def _late(self, state: GameState) -> float:
        """1 until the last stretch of the game, then falling to 0 on the final turn. It is read
        from the clock before the move unless the move ends the game."""
        if state.end_triggered or state.game_over:
            return 0.0
        return min(1.0, self.root_left / self.params.endgame_horizon)

    def _stock_unit(self, price: float, share: float, leftover: int, late: float) -> float:
        return late * share * price + (1 - late) * leftover

    def _holding_unit(self, late: float) -> float:
        return late * self.params.bank_container_value + (1 - late) * LEFTOVER_SHIP

    def _stock_value(self, items: Iterable[tuple[int, Color, int]], side: Side, late: float) -> float:
        p = self.params
        if side is Side.FACTORY:
            share, leftover = p.factory_stock_share, LEFTOVER_FACTORY
        else:
            share, leftover = p.harbor_stock_share, LEFTOVER_HARBOR
        return sum(n * self._stock_unit(price, share, leftover, late) for price, _, n in items)

    def _bid_stock_value(self, bid: ContainerBid, late: float) -> float:
        return (self._stock_value(bid.factory.items, Side.FACTORY, late)
                + self._stock_value(bid.harbor.items, Side.HARBOR, late))

    def proceeds(self, state: GameState, cargo: Counts) -> float:
        """Expected cash, or island value bought out, from delivering this cargo now."""
        own = marginal_points((self.card,), counts(state.island[self.seat]), cargo)
        top = 0.0
        for rival in state.opponents(self.seat):
            worth = marginal_points(self.rival_cards, counts(state.island[rival]), cargo)
            top = max(top, min(self.params.expected_bid_fraction * worth, _bid_funds(state, rival)))
        return max(2 * top, own - top)

    def _cargo_worth(self, state: GameState, cargo: Counts, late: float) -> float:
        """A ship's cargo at sea. A part-full ship is credited its share of a full, varied
        delivery, since the island discard makes a lone container worth nothing yet."""
        n = sum(cargo)
        if n == 0:
            return 0.0
        worth = self.proceeds(state, cargo)
        space = C.SHIP_CAPACITY - n
        if space > 0:
            worth = max(worth, self.proceeds(state, filled(cargo, space)) * n / C.SHIP_CAPACITY)
        p = self.params
        return (late * (p.ship_discount * worth - p.delivery_cost)
                + (1 - late) * LEFTOVER_SHIP * n)

    def _ship_value(self, state: GameState, me: Player, late: float) -> float:
        p = self.params
        ship = me.ship
        value = -late * p.dock_cost if ship.location is not Location.OCEAN else 0.0
        cargo = counts(ship.cargo)
        if state.delivery is not None and state.delivery.deliverer == self.seat:
            return value + self.proceeds(state, cargo)
        return value + self._cargo_worth(state, cargo, late)

    def _auction_value(self, state: GameState, late: float) -> float:
        p = self.params
        win = 1.0 if state.end_triggered else p.bank_win_chance
        value = 0.0
        for auction in state.bank.auctions:
            if auction.bidder != self.seat:
                continue
            if auction.kind is LotKind.CONTAINER:
                prize = total(state.bank.container_lots[auction.lot]) * self._holding_unit(late)
                refund = auction.cash_bid
            else:
                prize = state.bank.cash_lots[auction.lot]
                refund = (sum(n * self._stock_unit(p.factory_price, p.factory_stock_share, 0, late)
                              for n in auction.factory_bid.values())
                          + sum(n * self._stock_unit(p.harbor_price, p.harbor_stock_share, 2, late)
                                for n in auction.harbor_bid.values()))
            value += win * prize + (1 - win) * refund
        return value

    def own_value(self, state: GameState) -> float:
        p = self.params
        me = state.players[self.seat]
        late = self._late(state)
        board = me.board
        return (me.cash + late * p.reserve_bonus * min(me.cash, p.cash_reserve)
                - me.loans * (C.LOAN_END_PENALTY + p.loan_cost * self.root_left)
                + island_points(self.card, counts(state.island[self.seat]))
                + self._ship_value(state, me, late)
                + total(state.bank.holding[self.seat]) * self._holding_unit(late)
                + self._stock_value(_district_items(board.harbor_district), Side.HARBOR, late)
                + self._stock_value(_district_items(board.factory_district), Side.FACTORY, late)
                + self.root_left * (p.factory_value * _diminishing(len(board.factories) - 1)
                                    + p.warehouse_value * _diminishing(board.warehouses - 1))
                + self._auction_value(state, late))

    def rough_score(self, state: GameState, seat: int) -> float:
        """Roughly what a player would score if the game ended now. An opponent's card is unknown,
        so its island is valued over every card it might hold."""
        player = state.players[seat]
        board = player.board
        island = counts(state.island[seat])
        cards = (self.card,) if seat == self.seat else self.rival_cards
        expected_island = sum(island_points(card, island) for card in cards) / len(cards)
        return (player.cash - C.LOAN_END_PENALTY * player.loans + expected_island
                + LEFTOVER_SHIP * (total(player.ship.cargo) + total(state.bank.holding[seat]))
                + LEFTOVER_HARBOR * board.harbor_district.stored() + board.factory_district.stored())

    def value(self, state: GameState) -> float:
        """Own worth, less a share of the opponents' average, plus a reward for moving the game
        towards its end: some for everyone and more for the leader, who also gains its lead for
        ending the game. The lead is measured before the move, so cash is not counted twice.
        While no one produces, any production gains a growing reward, so the game cannot stall."""
        p = self.params
        rivals = [self.rough_score(state, r) for r in state.opponents(self.seat)]
        ending = p.lead_weight * self.root_lead if state.end_triggered or state.game_over else 0.0
        return (self.own_value(state) - p.opponent_weight * sum(rivals) / len(rivals)
                + (p.progress_value + p.lead_weight * self.root_lead) * self.progress(state) + ending
                + p.stall_urgency * self.stagnant_turns * _produced_share(state))

    def lead(self, state: GameState) -> float:
        rivals = max(self.rough_score(state, r) for r in state.opponents(self.seat))
        return max(0.0, self.rough_score(state, self.seat) - rivals)

    def progress(self, state: GameState) -> float:
        """How far the game is towards its end, 1 once the end is triggered. A container we
        could produce next turn in one of the two scarcest colours counts as half gone."""
        if state.end_triggered or state.game_over:
            return 1.0
        board = state.players[self.seat].board
        scarce = sorted(COLORS, key=lambda color: state.supply.containers[color])[:2]
        reach = min(board.factory_space,
                    sum(color in board.factories and state.supply.containers[color] > 0 for color in scarce))
        needed = sum(state.supply.containers[color] for color in scarce) - reach / 2
        return 1 - max(0.0, needed) / (2 * state.container_total[COLORS[0]])

