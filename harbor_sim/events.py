"""What happened, as the ledger and turn flow record it in `state.journal`.

An event with `visible_to` set is seen only by that player. The cash and loans behind a
sealed delivery bid stay private until BidsRevealed. observe() hands each seat only the
events it may see."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .components import Color
from .containers import Bag
from .state import LotKind, Side
from .zones import Piece, ZoneId


@dataclass(frozen=True)
class Event:
    visible_to: Optional[int] = field(default=None, kw_only=True)

    def visible(self, viewer: int) -> bool:
        return self.visible_to is None or self.visible_to == viewer


@dataclass(frozen=True)
class ContainersMoved(Event):
    src: ZoneId
    dst: ZoneId
    bag: Bag


@dataclass(frozen=True)
class CashPaid(Event):
    payer: ZoneId
    payee: ZoneId
    amount: int


@dataclass(frozen=True)
class Built(Event):
    owner: int
    piece: Piece
    color: Optional[Color]
    dst: ZoneId


@dataclass(frozen=True)
class ShipMoved(Event):
    owner: int
    src: ZoneId
    dst: ZoneId


@dataclass(frozen=True)
class LoanChanged(Event):
    player: int
    change: int
    loans: int


@dataclass(frozen=True)
class StorageReserved(Event):
    """`tokens` is the new number of reserve tokens in that district."""
    owner: int
    side: Side
    tokens: int


@dataclass(frozen=True)
class AuctionOpened(Event):
    bidder: int
    kind: LotKind
    lot: int


@dataclass(frozen=True)
class AuctionOutbid(Event):
    kind: LotKind
    lot: int
    previous: int
    bidder: int


@dataclass(frozen=True)
class AuctionWon(Event):
    winner: int
    kind: LotKind
    lot: int


@dataclass(frozen=True)
class BidSealed(Event):
    """Public: who bid. The amount travels in events visible only to the bidder."""
    bidder: int
    runoff: bool


@dataclass(frozen=True)
class BidsRevealed(Event):
    """The bids of the round that just closed, as (bidder, amount, loans)."""
    bids: tuple[tuple[int, int, int], ...]
    runoff: bool


@dataclass(frozen=True)
class TurnStarted(Event):
    player: int
    turn: int


@dataclass(frozen=True)
class GameOver(Event):
    pass
