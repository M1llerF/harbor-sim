"""Every place a piece or cash can be, declared once.

A ZoneId addresses a place on the typed GameState. The ZONE_KINDS table says, per kind,
what it holds, where that lives in the state, how much room it has, who owns it, what it
is worth at the end and who may see it. The ledger moves pieces and cash between zones.
Scoring, invariants and rendering read them through zones_of()."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Iterator, NamedTuple, Optional

from . import components as C
from .decisions import ChooseBankPlacement, ChooseReshelving
from .state import District, GameState, Location, LotKind, Side, total


class ZoneKind(str, Enum):
    SUPPLY = "supply"
    FACTORY_LOT = "factory lot"
    HARBOR_LOT = "harbor lot"
    SHIP = "ship"
    ISLAND = "island"
    BANK_LOT = "bank container lot"
    BANK_CASH = "bank cash lot"
    BANK_HOLDING = "bank holding"
    BANK_BID = "bank bid"
    DELIVERY_BID = "delivery bid"
    IN_HAND = "in hand"
    PURSE = "purse"
    FACTORY_TRACK = "factory track"
    WAREHOUSE_TRACK = "warehouse track"
    DOCK = "dock"


class Piece(str, Enum):
    CONTAINER = "container"
    CASH = "cash"
    FACTORY = "factory"
    WAREHOUSE = "warehouse"
    SHIP = "ship"
    LOAN = "loan card"
    # Markers that no zone stores. They show who leads a Bank auction or has bid on a delivery.
    AUCTION_TOKEN = "auction token"
    BID_MARKER = "bid marker"


class Role(str, Enum):
    """Who a zone belongs to. A PLAYER zone names its owner in ZoneId.owner."""
    PLAYER = "player"
    BANK = "bank"
    SUPPLY = "supply"
    TABLE = "table"


class Visibility(str, Enum):
    PUBLIC = "public"
    OWNER = "owner"


class ZoneId(NamedTuple):
    """`key` is the lot price (FACTORY_LOT, HARBOR_LOT), the lot index (BANK_LOT, BANK_CASH),
    the Side of a container bid or None for a cash bid (BANK_BID), or the Location (DOCK)."""
    kind: ZoneKind
    owner: Optional[int] = None
    key: Any = None


@dataclass(frozen=True)
class CashAccount:
    balance: Callable[[GameState, ZoneId], int]
    credit: Callable[[GameState, ZoneId, int], None]


@dataclass(frozen=True)
class ZoneRules:
    """What holds for one kind of zone."""
    accepts: frozenset[Piece]
    role: Role
    containers: Optional[Callable[[GameState, ZoneId], Counter]] = None
    cash: Optional[CashAccount] = None
    # Free room in the zone's capacity group (one player's factory lots share one limit,
    # reserve tokens included). None means unlimited.
    room: Optional[Callable[[GameState, ZoneId], int]] = None
    # Dollars per container left here at the end of the game.
    leftover_value: Optional[int] = None
    visibility: Visibility = Visibility.PUBLIC
    # False for pieces carried by the pending decision rather than stored on the board.
    stored: bool = True


def _district(state: GameState, zone: ZoneId) -> District:
    board = state.players[zone.owner].board
    return board.factory_district if zone.kind is ZoneKind.FACTORY_LOT else board.harbor_district


def _lot(state: GameState, zone: ZoneId) -> Counter:
    return _district(state, zone).lots[zone.key]


def _district_room(state: GameState, zone: ZoneId) -> int:
    board = state.players[zone.owner].board
    return board.factory_space if zone.kind is ZoneKind.FACTORY_LOT else board.harbor_space


def _bid_containers(state: GameState, zone: ZoneId) -> Counter:
    if zone.key is None:
        return Counter()
    auction = state.bank.auction_on(LotKind.CASH)
    return auction.factory_bid if zone.key is Side.FACTORY else auction.harbor_bid


def _bid_cash(state: GameState, zone: ZoneId) -> int:
    return 0 if zone.key is not None else state.bank.auction_on(LotKind.CONTAINER).cash_bid


def _in_hand(state: GameState, zone: ZoneId) -> Counter:
    decision = state.pending
    if isinstance(decision, (ChooseReshelving, ChooseBankPlacement)) and decision.actor == zone.owner:
        return decision.in_hand
    return Counter()


def _credit_purse(state: GameState, zone: ZoneId, delta: int) -> None:
    state.players[zone.owner].cash += delta


def _credit_bank_cash(state: GameState, zone: ZoneId, delta: int) -> None:
    state.bank.cash_lots[zone.key] += delta


def _credit_bank_bid(state: GameState, zone: ZoneId, delta: int) -> None:
    state.bank.auction_on(LotKind.CONTAINER).cash_bid += delta


def _credit_delivery_bid(state: GameState, zone: ZoneId, delta: int) -> None:
    state.delivery.bids[zone.owner] += delta


def _unlimited(state: GameState, zone: ZoneId) -> int:
    return 10 ** 9


def _no_change(state: GameState, zone: ZoneId, delta: int) -> None:
    pass


_CONTAINER = frozenset({Piece.CONTAINER})
_CASH = frozenset({Piece.CASH})

ZONE_KINDS: dict[ZoneKind, ZoneRules] = {
    ZoneKind.SUPPLY: ZoneRules(
        frozenset({Piece.CONTAINER, Piece.CASH, Piece.FACTORY, Piece.WAREHOUSE, Piece.LOAN}), Role.SUPPLY,
        containers=lambda s, z: s.supply.containers, cash=CashAccount(_unlimited, _no_change)),
    ZoneKind.FACTORY_LOT: ZoneRules(_CONTAINER, Role.PLAYER, containers=_lot, room=_district_room,
                                    leftover_value=0),
    ZoneKind.HARBOR_LOT: ZoneRules(_CONTAINER, Role.PLAYER, containers=_lot, room=_district_room,
                                   leftover_value=2),
    ZoneKind.SHIP: ZoneRules(_CONTAINER, Role.PLAYER, containers=lambda s, z: s.players[z.owner].ship.cargo,
                             room=lambda s, z: s.players[z.owner].ship.space,
                             leftover_value=3),
    ZoneKind.ISLAND: ZoneRules(_CONTAINER, Role.PLAYER, containers=lambda s, z: s.island[z.owner]),
    ZoneKind.BANK_LOT: ZoneRules(_CONTAINER, Role.BANK, containers=lambda s, z: s.bank.container_lots[z.key]),
    ZoneKind.BANK_CASH: ZoneRules(_CASH, Role.BANK, cash=CashAccount(
        lambda s, z: s.bank.cash_lots[z.key], _credit_bank_cash)),
    ZoneKind.BANK_HOLDING: ZoneRules(_CONTAINER, Role.PLAYER, containers=lambda s, z: s.bank.holding[z.owner],
                                     leftover_value=3),
    # The current leader's bid on a Bank auction: containers on a cash lot, cash on a container lot.
    ZoneKind.BANK_BID: ZoneRules(
        frozenset({Piece.CONTAINER, Piece.CASH}), Role.PLAYER, containers=_bid_containers,
        cash=CashAccount(_bid_cash, _credit_bank_bid)),
    # Hidden until the bidding round closes. observe() withdraws sealed bids from views.
    ZoneKind.DELIVERY_BID: ZoneRules(_CASH, Role.PLAYER, cash=CashAccount(
        lambda s, z: s.delivery.bids[z.owner], _credit_delivery_bid), visibility=Visibility.OWNER),
    ZoneKind.IN_HAND: ZoneRules(_CONTAINER, Role.PLAYER, containers=_in_hand, stored=False),
    ZoneKind.PURSE: ZoneRules(_CASH, Role.PLAYER, cash=CashAccount(
        lambda s, z: s.players[z.owner].cash, _credit_purse)),
    ZoneKind.FACTORY_TRACK: ZoneRules(frozenset({Piece.FACTORY}), Role.PLAYER,
                                      room=lambda s, z: C.MAX_FACTORIES - len(s.players[z.owner].board.factories)),
    ZoneKind.WAREHOUSE_TRACK: ZoneRules(frozenset({Piece.WAREHOUSE}), Role.PLAYER,
                                        room=lambda s, z: C.MAX_WAREHOUSES - s.players[z.owner].board.warehouses),
    # A harbor dock names its owner. The ocean, Container Island and the Bank have none.
    ZoneKind.DOCK: ZoneRules(frozenset({Piece.SHIP}), Role.TABLE),
}

SUPPLY = ZoneId(ZoneKind.SUPPLY)
LOT_KINDS = {Side.FACTORY: ZoneKind.FACTORY_LOT, Side.HARBOR: ZoneKind.HARBOR_LOT}


def purse(player: int) -> ZoneId:
    return ZoneId(ZoneKind.PURSE, player)


def ship(player: int) -> ZoneId:
    return ZoneId(ZoneKind.SHIP, player)


def island(player: int) -> ZoneId:
    return ZoneId(ZoneKind.ISLAND, player)


def lot(side: Side, player: int, price: Optional[int] = None) -> ZoneId:
    """price None addresses the district as a whole, for capacity checks."""
    return ZoneId(LOT_KINDS[side], player, price)


def holding(player: int) -> ZoneId:
    return ZoneId(ZoneKind.BANK_HOLDING, player)


def bank_lot(index: int) -> ZoneId:
    return ZoneId(ZoneKind.BANK_LOT, None, index)


def bank_cash(index: int) -> ZoneId:
    return ZoneId(ZoneKind.BANK_CASH, None, index)


def bank_bid(bidder: int, side: Optional[Side] = None) -> ZoneId:
    return ZoneId(ZoneKind.BANK_BID, bidder, side)


def delivery_bid(bidder: int) -> ZoneId:
    return ZoneId(ZoneKind.DELIVERY_BID, bidder)


def in_hand(player: int) -> ZoneId:
    return ZoneId(ZoneKind.IN_HAND, player)


def dock(location: Location, harbor_owner: Optional[int] = None) -> ZoneId:
    return ZoneId(ZoneKind.DOCK, harbor_owner, location)


def track(piece: Piece, player: int) -> ZoneId:
    return ZoneId(ZoneKind.FACTORY_TRACK if piece is Piece.FACTORY else ZoneKind.WAREHOUSE_TRACK, player)


def containers_in(state: GameState, zone: ZoneId) -> Counter:
    """The zone's live Counter (a computed one for IN_HAND). Don't mutate it outside the ledger."""
    return ZONE_KINDS[zone.kind].containers(state, zone)


def cash_in(state: GameState, zone: ZoneId) -> int:
    return ZONE_KINDS[zone.kind].cash.balance(state, zone)


def room_in(state: GameState, zone: ZoneId) -> Optional[int]:
    room = ZONE_KINDS[zone.kind].room
    return None if room is None else room(state, zone)


def leftover_value(kind: ZoneKind) -> Optional[int]:
    return ZONE_KINDS[kind].leftover_value


def zones_of(state: GameState) -> Iterator[ZoneId]:
    """Every zone that exists in this state, the supply first, then each player's, then the Bank's."""
    yield SUPPLY
    for player in state.players:
        yield from _player_zones(state, player.index)
    for index in range(C.BANK_LOT_COUNT):
        yield bank_lot(index)
        yield bank_cash(index)
    for auction in state.bank.auctions:
        if auction.kind is LotKind.CASH:
            yield bank_bid(auction.bidder, Side.FACTORY)
            yield bank_bid(auction.bidder, Side.HARBOR)
        else:
            yield bank_bid(auction.bidder)
    if state.delivery is not None:
        yield from (delivery_bid(bidder) for bidder in state.delivery.bids)
    if isinstance(state.pending, (ChooseReshelving, ChooseBankPlacement)):
        yield in_hand(state.pending.actor)
    for location in (Location.OCEAN, Location.CONTAINER_ISLAND, Location.BANK):
        yield dock(location)


def _player_zones(state: GameState, player: int) -> Iterator[ZoneId]:
    board = state.players[player].board
    yield purse(player)
    yield from (lot(Side.FACTORY, player, price) for price in board.factory_district.lots)
    yield from (lot(Side.HARBOR, player, price) for price in board.harbor_district.lots)
    yield ship(player)
    yield island(player)
    yield holding(player)
    yield track(Piece.FACTORY, player)
    yield track(Piece.WAREHOUSE, player)
    yield dock(Location.HARBOR, player)


def container_zones(state: GameState, owner: Optional[int] = None) -> Iterator[tuple[ZoneId, Counter]]:
    """(zone, contents) for every zone holding containers, optionally only one player's."""
    for zone in zones_of(state):
        rules = ZONE_KINDS[zone.kind]
        if rules.containers is not None and (owner is None or zone.owner == owner and rules.role is Role.PLAYER):
            yield zone, rules.containers(state, zone)


def count_containers(state: GameState, owner: int, kind: ZoneKind) -> int:
    return sum(total(contents) for zone, contents in container_zones(state, owner) if zone.kind is kind)
