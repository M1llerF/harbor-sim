"""The state of a game: boards, ships, the Bank, the supply and the running turn."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Mapping, Optional, Sequence

from . import components as C
from .components import Color
from .containers import Lots
from .decisions import ChooseAction, Decision

if TYPE_CHECKING:
    from .events import Event
    from .moves import Bid


def total(counter: Counter) -> int:
    return sum(counter.values())


def copy_counter(counter: Mapping[Color, int]) -> Counter:
    """Counter(counter) without the slow Counter.update path. Keeps order and zero counts."""
    copied = Counter.__new__(Counter)
    dict.update(copied, counter)
    return copied


class Side(str, Enum):
    FACTORY = "factory"
    HARBOR = "harbor"


@dataclass
class District:
    """One player's price lots on one side. Reserve tokens hold room for containers bid at the Bank."""
    lots: dict[int, Counter]
    reserve_tokens: int = 0

    @classmethod
    def empty(cls, prices: tuple[int, ...]) -> District:
        return cls(lots={price: Counter() for price in prices})

    @property
    def prices(self) -> tuple[int, ...]:
        return tuple(self.lots)

    def contents(self) -> Counter:
        counts: dict[Color, int] = {}
        for lot in self.lots.values():
            for color, n in lot.items():
                counts[color] = counts.get(color, 0) + n
        return copy_counter({color: n for color, n in counts.items() if n > 0})

    def stored(self) -> int:
        return total(self.contents())

    def used(self) -> int:
        return self.stored() + self.reserve_tokens

    def layout(self) -> Lots:
        return Lots.of(self.lots)

    def holds(self, lots: Lots) -> bool:
        return all(price in self.lots and self.lots[price][color] >= n
                   for price, color, n in lots.items)

    def is_arrangement(self, layout: Lots, contents: Counter) -> bool:
        return layout.prices() <= set(self.lots) and +layout.counter() == +contents

    def arrange(self, layout: Lots) -> None:
        """Only the ledger calls this, after checking the layout holds the right containers."""
        self.lots = {price: Counter() for price in self.lots}
        for price, color, n in layout.items:
            self.lots[price][color] += n

    def clone(self) -> District:
        return District({price: copy_counter(lot) for price, lot in self.lots.items()}, self.reserve_tokens)


@dataclass
class PlayerBoard:
    factories: list[Color] = field(default_factory=list)
    warehouses: int = 0
    factory_district: District = field(
        default_factory=lambda: District.empty(C.FACTORY_LOT_PRICES))
    harbor_district: District = field(
        default_factory=lambda: District.empty(C.HARBOR_LOT_PRICES))

    def district(self, side: Side) -> District:
        return self.factory_district if side is Side.FACTORY else self.harbor_district

    def limit(self, side: Side) -> int:
        return self.factory_limit if side is Side.FACTORY else self.harbor_limit

    @property
    def factory_limit(self) -> int:
        return C.FACTORY_STORAGE_PER_FACTORY * len(self.factories)

    @property
    def harbor_limit(self) -> int:
        return C.HARBOR_STORAGE_PER_WAREHOUSE * self.warehouses

    @property
    def factory_space(self) -> int:
        return self.factory_limit - self.factory_district.used()

    @property
    def harbor_space(self) -> int:
        return self.harbor_limit - self.harbor_district.used()

    @property
    def next_factory_cost(self) -> Optional[int]:
        built = len(self.factories)
        return C.FACTORY_TRACK_COSTS[built] if built < C.MAX_FACTORIES else None

    @property
    def next_warehouse_cost(self) -> Optional[int]:
        built = self.warehouses
        return C.WAREHOUSE_TRACK_COSTS[built] if built < C.MAX_WAREHOUSES else None

    def clone(self) -> PlayerBoard:
        return PlayerBoard(list(self.factories), self.warehouses,
                           self.factory_district.clone(), self.harbor_district.clone())


class Location(str, Enum):
    OCEAN = "ocean"
    CONTAINER_ISLAND = "container island"
    BANK = "off-shore bank"
    HARBOR = "harbor"


@dataclass
class Ship:
    location: Location = Location.OCEAN
    harbor_owner: Optional[int] = None
    cargo: Counter = field(default_factory=Counter)

    @property
    def space(self) -> int:
        return C.SHIP_CAPACITY - total(self.cargo)

    def clone(self) -> Ship:
        return Ship(self.location, self.harbor_owner, copy_counter(self.cargo))


@dataclass
class Player:
    index: int
    color: C.PlayerColor
    cash: int = C.STARTING_CASH
    bluff_cards: int = C.STARTING_BLUFF_CARDS
    loans: int = 0
    scoring_card: tuple[Color, ...] = ()
    board: PlayerBoard = field(default_factory=PlayerBoard)
    ship: Ship = field(default_factory=Ship)

    def clone(self) -> Player:
        return Player(self.index, self.color, self.cash, self.bluff_cards, self.loans,
                      self.scoring_card, self.board.clone(), self.ship.clone())


class LotKind(str, Enum):
    CONTAINER = "container"
    CASH = "cash"


@dataclass
class Auction:
    """A running auction on a Bank lot. A container lot takes cash bids, a cash lot takes containers."""
    kind: LotKind
    lot: int
    bidder: int
    cash_bid: int = 0
    factory_bid: Counter = field(default_factory=Counter)
    harbor_bid: Counter = field(default_factory=Counter)

    @property
    def bid_size(self) -> int:
        if self.kind is LotKind.CONTAINER:
            return self.cash_bid
        return total(self.factory_bid) + total(self.harbor_bid)

    def clone(self) -> Auction:
        return Auction(self.kind, self.lot, self.bidder, self.cash_bid,
                       copy_counter(self.factory_bid), copy_counter(self.harbor_bid))


@dataclass
class OffshoreBank:
    """`holding` has the containers each player has won and not loaded yet."""
    container_lots: list[Counter]
    cash_lots: list[int]
    holding: list[Counter]
    auction_tokens: int
    auctions: list[Auction] = field(default_factory=list)

    def auction_on(self, kind: LotKind) -> Optional[Auction]:
        return next((a for a in self.auctions if a.kind is kind), None)

    def open_lots(self, kind: LotKind) -> list[int]:
        taken = {a.lot for a in self.auctions if a.kind is kind}
        return [lot for lot in range(C.BANK_LOT_COUNT) if lot not in taken]

    def clone(self) -> OffshoreBank:
        return OffshoreBank([copy_counter(lot) for lot in self.container_lots], list(self.cash_lots),
                            [copy_counter(held) for held in self.holding], self.auction_tokens,
                            [auction.clone() for auction in self.auctions])


@dataclass
class Supply:
    containers: Counter
    factories: Counter
    warehouses: int
    loan_cards: int = C.LOAN_CARDS

    def exhausted_colors(self) -> list[Color]:
        return [c for c in C.COLORS if self.containers[c] == 0]

    def clone(self) -> Supply:
        return Supply(copy_counter(self.containers), copy_counter(self.factories), self.warehouses, self.loan_cards)


class Stage(str, Enum):
    INTEREST = "interest"
    AUCTION = "auction"
    ACTIONS = "actions"


@dataclass
class TurnState:
    stage: Stage = Stage.INTEREST
    actions_used: int = 0
    produced: bool = False
    called_bank: bool = False
    won_bank_auction: bool = False
    ended: bool = False

    def clone(self) -> TurnState:
        return TurnState(self.stage, self.actions_used, self.produced, self.called_bank,
                         self.won_bank_auction, self.ended)


@dataclass
class DeliveryAuction:
    """The sealed bids on a cargo at Container Island. `waiting` has yet to bid."""
    deliverer: int
    bids: dict[int, int]
    waiting: list[int]
    candidates: tuple[int, ...]
    runoff: bool = False
    # This round's bids, not yet revealed. `bids`, cash and loans already include them.
    sealed: dict[int, Bid] = field(default_factory=dict)

    def clone(self) -> DeliveryAuction:
        return DeliveryAuction(self.deliverer, dict(self.bids), list(self.waiting), self.candidates,
                               self.runoff, dict(self.sealed))


@dataclass
class GameState:
    players: list[Player]
    supply: Supply
    bank: OffshoreBank
    island: list[Counter]
    length: str
    current: int
    first_player: int
    container_total: dict[Color, int]
    turn: int = 1
    turn_state: TurnState = field(default_factory=lambda: TurnState(stage=Stage.ACTIONS))
    pending: Optional[Decision] = None
    delivery: Optional[DeliveryAuction] = None
    game_over: bool = False
    # Events of every move while it is a list (see events.py). None, the default, records nothing.
    # clone() never copies it, so searches on copies pay nothing.
    journal: Optional[list[Event]] = field(default=None, repr=False, compare=False)

    @property
    def num_players(self) -> int:
        return len(self.players)

    @property
    def end_triggered(self) -> bool:
        return len(self.supply.exhausted_colors()) >= 2

    @property
    def active_player(self) -> Player:
        return self.players[self.current]

    def right_of(self, player: int) -> int:
        return (player - 1) % self.num_players

    def opponents(self, player: int) -> list[int]:
        return [(player + k) % self.num_players for k in range(1, self.num_players)]

    def clone(self) -> GameState:
        """A copy sharing no mutable object with this state. Frozen values (decisions, cards) are shared."""
        return GameState(
            players=[player.clone() for player in self.players],
            supply=self.supply.clone(),
            bank=self.bank.clone(),
            island=[copy_counter(delivered) for delivered in self.island],
            length=self.length,
            current=self.current,
            first_player=self.first_player,
            container_total=dict(self.container_total),
            turn=self.turn,
            turn_state=self.turn_state.clone(),
            pending=self.pending,
            delivery=None if self.delivery is None else self.delivery.clone(),
            game_over=self.game_over,
        )

    def containers_everywhere(self) -> Counter:
        from .zones import container_zones  # zones.py builds on this module
        result: Counter = Counter()
        for _, contents in container_zones(self):
            result.update(contents)
        return result

    def check_invariants(self) -> None:
        from .zones import ZONE_KINDS, cash_in, containers_in, room_in, zones_of
        everywhere = self.containers_everywhere()
        for color in C.COLORS:
            assert everywhere[color] == self.container_total[color], (
                f"{color.value}: {everywhere[color]} on the table, expected {self.container_total[color]}")
        for zone in zones_of(self):
            rules = ZONE_KINDS[zone.kind]
            if rules.containers is not None:
                assert all(n >= 0 for n in containers_in(self, zone).values()), f"{zone} holds a negative count"
            if rules.cash is not None:
                assert cash_in(self, zone) >= 0, f"{zone} has negative cash"
            if rules.room is not None:
                assert room_in(self, zone) >= 0, f"{zone} is over capacity"
        container_bid = self.bank.auction_on(LotKind.CASH)
        for p in self.players:
            b = p.board
            holds_tile = container_bid is not None and container_bid.bidder == p.index
            expected_reserve = (total(container_bid.factory_bid), total(container_bid.harbor_bid)) if holds_tile else (0, 0)
            assert (b.factory_district.reserve_tokens, b.harbor_district.reserve_tokens) == expected_reserve
            assert len(set(b.factories)) == len(b.factories)
            assert 1 <= len(b.factories) <= C.MAX_FACTORIES
            assert 1 <= b.warehouses <= C.MAX_WAREHOUSES
            assert 0 <= p.loans <= C.MAX_LOANS
            if p.ship.location is Location.HARBOR:
                assert p.ship.harbor_owner not in (None, p.index)
            else:
                assert p.ship.harbor_owner is None
        assert all(n >= 0 for n in self.supply.factories.values())
        assert self.supply.warehouses >= 0
        assert self.supply.loan_cards + sum(p.loans for p in self.players) == C.LOAN_CARDS
        assert len(self.bank.auctions) + self.bank.auction_tokens == C.AUCTION_TOKENS[self.num_players]
        assert len({a.kind for a in self.bank.auctions}) == len(self.bank.auctions)


def setup_game(num_players: int, length: str = "standard",
               seed: Optional[int] = None, first_player: Optional[int] = None,
               colors: Optional[Sequence[C.PlayerColor]] = None) -> GameState:
    """A new game. `colors` gives each seat its company colour (default: the first ones in
    PLAYER_COLORS order) and changes nothing else in the deal."""
    if num_players not in C.SUPPORTED_PLAYER_COUNTS:
        raise ValueError(f"player count must be one of {C.SUPPORTED_PLAYER_COUNTS}")
    colors = tuple(colors) if colors is not None else C.PLAYER_COLORS[:num_players]
    if len(colors) != num_players or len(set(colors)) != num_players:
        raise ValueError("colors must give each seat a different colour")
    if length not in C.CONTAINERS_PER_COLOR:
        raise ValueError(f"length must be one of {tuple(C.CONTAINERS_PER_COLOR)}")
    rng = random.Random(seed)

    per_color = C.CONTAINERS_PER_COLOR[length][num_players]
    supply = Supply(
        containers=Counter({c: per_color for c in C.COLORS}),
        factories=Counter({c: C.FACTORIES_PER_COLOR[num_players] for c in C.COLORS}),
        warehouses=C.WAREHOUSE_SUPPLY[num_players],
    )

    bank_colors = rng.sample(C.COLORS, sum(C.BANK_START_CONTAINERS))
    container_lots: list[Counter] = []
    for count in C.BANK_START_CONTAINERS:
        lot = Counter(bank_colors[:count])
        bank_colors = bank_colors[count:]
        supply.containers.subtract(lot)
        container_lots.append(lot)

    bank = OffshoreBank(
        container_lots=container_lots,
        cash_lots=list(C.BANK_START_CASH),
        holding=[Counter() for _ in range(num_players)],
        auction_tokens=C.AUCTION_TOKENS[num_players],
    )

    factory_colors = rng.sample(C.COLORS, num_players)
    cards = rng.sample(C.SCORING_CARDS, num_players)
    players: list[Player] = []
    for i, color in enumerate(factory_colors):
        board = PlayerBoard(factories=[color], warehouses=1)
        board.factory_district.lots[C.STARTING_CONTAINER_LOT][color] += 1
        supply.warehouses -= 1
        supply.factories[color] -= 1
        supply.containers[color] -= 1
        players.append(Player(index=i, color=colors[i], scoring_card=cards[i], board=board))

    if first_player is None:
        first_player = rng.randrange(num_players)
    state = GameState(
        players=players, supply=supply, bank=bank,
        island=[Counter() for _ in range(num_players)],
        length=length, current=first_player, first_player=first_player,
        container_total={c: per_color for c in C.COLORS},
        pending=ChooseAction(first_player),
    )
    state.check_invariants()
    return state
