"""Which piece may go from which zone to which, as data: the gesture patterns that flow steps use.

A Pattern says which piece may move from which kind of zone (and whose) to which. Flow steps
(flows.py) list the patterns they allow, so a drag can only ever do what the current step of
the current action allows. The builders below read a finished preview into a move's fields.

Trays are the flows' own holding places beside a board: `tray(player, key)` is an IN_HAND
zone with a key (Side.FACTORY for new or returned containers waiting for factory prices,
Side.HARBOR for bought or returned containers waiting for harbor prices, None for
containers in hand to place in the Bank).
A container Bank bid (BANK_BID(me, side)) is a tray too until the move is played.

Nothing here judges legality: the engine's `apply` has the final word."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Callable, Optional

from ..containers import Bag, Lots
from ..engine.ledger import is_opponent
from ..state import GameState, Location, LotKind, Side
from ..zones import Piece, ZoneId, ZoneKind, bank_bid, purse

if TYPE_CHECKING:
    from .draft import Draft


def tray(player: int, key=None) -> ZoneId:
    return ZoneId(ZoneKind.IN_HAND, player, key)


class FlowError(ValueError):
    """The flow does not make a move (yet). The message says why."""


class Owner(str, Enum):
    """Whose zone an end of a gesture may be, seen from the player making the move."""
    ME = "yours"
    OPPONENT = "an opponent's"
    SELLER = "the chosen seller's"
    DOCKED = "the harbor where your ship is docked"
    VICTIM = "the player being seized from"
    NONE = "nobody's"
    ANY = "anyone's"


def owner_fits(role: Owner, state: GameState, me: int, decision, owner: Optional[int],
               chosen: Optional[dict] = None) -> bool:
    match role:
        case Owner.ME:
            return owner == me
        case Owner.OPPONENT:
            return is_opponent(state, me, owner)
        case Owner.SELLER:
            return owner is not None and (chosen or {}).get("seller") == owner
        case Owner.DOCKED:
            ship = state.players[me].ship
            return ship.location is Location.HARBOR and ship.harbor_owner == owner
        case Owner.VICTIM:
            return getattr(decision, "victim", None) == owner
        case Owner.NONE:
            return owner is None
    return True


@dataclass(frozen=True)
class End:
    """One end of a gesture: a zone kind, whose it is, and (optionally) which keys."""
    kind: ZoneKind
    owner: Owner = Owner.ME
    keys: Optional[frozenset] = None


# from (state, me, source zone, count) to (payee, amount)
Price = Callable[[GameState, int, ZoneId, int], tuple[ZoneId, int]]


@dataclass(frozen=True, eq=False)
class Pattern:
    piece: Piece
    src: End
    dst: End
    price: Optional[Price] = None
    when: Optional[Callable[[GameState, int], bool]] = None  # checked on the flow's preview
    unmet: str = ""                                          # the reason when `when` fails


def _lot_price(state: GameState, me: int, src: ZoneId, n: int) -> tuple[ZoneId, int]:
    return purse(src.owner), src.key * n


def _ship_at(location: Location) -> Callable[[GameState, int], bool]:
    return lambda state, me: state.players[me].ship.location is location


K = ZoneKind
CONTAINER = Piece.CONTAINER


def _keys(*keys) -> frozenset:
    return frozenset(keys)


FACTORY_SHUFFLE = Pattern(CONTAINER, End(K.FACTORY_LOT), End(K.FACTORY_LOT))
HARBOR_SHUFFLE = Pattern(CONTAINER, End(K.HARBOR_LOT), End(K.HARBOR_LOT))
SHUFFLE = {Side.FACTORY: FACTORY_SHUFFLE, Side.HARBOR: HARBOR_SHUFFLE}
TRAY_TO_FACTORY = Pattern(CONTAINER, End(K.IN_HAND, keys=_keys(Side.FACTORY)), End(K.FACTORY_LOT))
TRAY_TO_HARBOR = Pattern(CONTAINER, End(K.IN_HAND, keys=_keys(Side.HARBOR)), End(K.HARBOR_LOT))
BUY_TO_LOT = Pattern(CONTAINER, End(K.FACTORY_LOT, Owner.SELLER), End(K.HARBOR_LOT), price=_lot_price)
BUY_TO_TRAY = Pattern(CONTAINER, End(K.FACTORY_LOT, Owner.SELLER), End(K.IN_HAND, keys=_keys(Side.HARBOR)),
                      price=_lot_price)
BUY_FROM_HARBOR = Pattern(CONTAINER, End(K.HARBOR_LOT, Owner.DOCKED), End(K.SHIP), price=_lot_price)
LOAD = Pattern(CONTAINER, End(K.BANK_HOLDING), End(K.SHIP), when=_ship_at(Location.BANK),
               unmet="your ship is not at the Off-Shore Bank")
BID_FROM_FACTORY = Pattern(CONTAINER, End(K.FACTORY_LOT), End(K.BANK_BID, keys=_keys(Side.FACTORY)))
BID_FROM_HARBOR = Pattern(CONTAINER, End(K.HARBOR_LOT), End(K.BANK_BID, keys=_keys(Side.HARBOR)))
# A container from your own stores bids on a cash lot: dropped on the lot, or anywhere on the Bank's counter.
BID_TO_LOT = tuple(Pattern(CONTAINER, End(src), End(dst, role))
                   for src in (K.FACTORY_LOT, K.HARBOR_LOT) for dst, role in ((K.BANK_CASH, Owner.NONE), (K.BANK_BID, Owner.ME)))
HAND_TO_BANK = Pattern(CONTAINER, End(K.IN_HAND, keys=_keys(None)), End(K.BANK_LOT, Owner.NONE))
# The rules seize from the island first, then the ship, the holding area, the harbor and the factory.
SEIZE = tuple(Pattern(CONTAINER, End(kind, Owner.VICTIM), End(K.BANK_LOT, Owner.NONE))
              for kind in (K.ISLAND, K.SHIP, K.BANK_HOLDING, K.HARBOR_LOT, K.FACTORY_LOT))

_OCEAN = _keys(Location.OCEAN)
SAIL = (
    Pattern(Piece.SHIP, End(K.DOCK, Owner.ANY, _keys(Location.HARBOR, Location.BANK, Location.CONTAINER_ISLAND)),
            End(K.DOCK, Owner.NONE, _OCEAN)),
    Pattern(Piece.SHIP, End(K.DOCK, Owner.NONE, _OCEAN), End(K.DOCK, Owner.OPPONENT, _keys(Location.HARBOR))),
    Pattern(Piece.SHIP, End(K.DOCK, Owner.NONE, _OCEAN), End(K.DOCK, Owner.NONE, _keys(Location.BANK))),
    Pattern(Piece.SHIP, End(K.DOCK, Owner.NONE, _OCEAN), End(K.DOCK, Owner.NONE, _keys(Location.CONTAINER_ISLAND)),
            when=lambda state, me: sum(state.players[me].ship.cargo.values()) > 0,
            unmet="your ship has nothing to deliver"),
)
BUILD = (Pattern(Piece.FACTORY, End(K.SUPPLY, Owner.NONE), End(K.FACTORY_TRACK)),
         Pattern(Piece.WAREHOUSE, End(K.SUPPLY, Owner.NONE), End(K.WAREHOUSE_TRACK)))
# The auction token goes from the supply onto a container lot (to bid cash) or a cash lot (to bid containers).
TOKEN_TO_LOT = (Pattern(Piece.AUCTION_TOKEN, End(K.SUPPLY, Owner.NONE), End(K.BANK_LOT, Owner.NONE)),
                Pattern(Piece.AUCTION_TOKEN, End(K.SUPPLY, Owner.NONE), End(K.BANK_CASH, Owner.NONE)))

LOT_KIND_OF_ZONE = {K.BANK_LOT: LotKind.CONTAINER, K.BANK_CASH: LotKind.CASH}


def layout(draft: Draft, side: Side) -> Lots:
    """The district as the flow's preview leaves it."""
    return Lots.of(draft.preview.players[draft.me].board.district(side).lots)


def lots_from(draft: Draft, kind: ZoneKind) -> Lots:
    """Containers the flow took from priced lots of `kind`, at those lots' prices."""
    taken: dict[int, Counter] = {}
    for g in draft.gestures:
        if g.src.kind is kind and g.dst.kind is not kind:
            taken.setdefault(g.src.key, Counter())[g.token.color] += g.count
    return Lots.of(taken)


def bag_from(draft: Draft, kind: ZoneKind) -> Bag:
    taken: Counter = Counter()
    for g in draft.gestures:
        if g.src.kind is kind:
            taken[g.token.color] += g.count
    return Bag.of(taken)


def dealt(draft: Draft, item: Callable) -> tuple:
    """The order that deals the dropped containers onto the open Bank lots, one lot after
    another starting with the lowest, as the Bank pays out. `item(gesture)` is one entry."""
    lots = draft.view.state.bank.open_lots(LotKind.CONTAINER)
    per_lot: dict[int, list] = {lot: [] for lot in lots}
    for g in draft.gestures:
        if g.dst.key not in per_lot:
            raise FlowError(f"Bank lot {g.dst.key + 1} is under auction, use the open lots")
        per_lot[g.dst.key].extend([item(g)] * g.count)
    n = sum(len(items) for items in per_lot.values())
    if any(len(per_lot[lot]) != len(range(i, n, len(lots))) for i, lot in enumerate(lots)):
        raise FlowError("deal the containers evenly over the open Bank lots, the lowest lots first")
    return tuple(per_lot[lots[k % len(lots)]][k // len(lots)] for k in range(n))


def bid_half(me: int, src: ZoneId) -> ZoneId:
    """The half of the Bank's counter for containers from a store."""
    return bank_bid(me, Side.FACTORY if src.kind is K.FACTORY_LOT else Side.HARBOR)


def seized(g) -> tuple:
    priced = g.src.kind in (K.FACTORY_LOT, K.HARBOR_LOT)
    return g.token.color, g.src.key if priced else None
