"""Every move a player can make, as frozen values the engine checks and plays."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Union

from .components import Color
from .containers import Bag, Lots
from .state import Location, LotKind, Side


@dataclass(frozen=True)
class BuildFactory:
    color: Color


@dataclass(frozen=True)
class BuildWarehouse:
    pass


@dataclass(frozen=True)
class Produce:
    """`layout` is the whole factory district after producing."""
    layout: Lots


@dataclass(frozen=True)
class FactoryPurchase:
    """`harbor` is the whole harbor district after buying."""
    seller: int
    bought: Lots
    harbor: Lots


@dataclass(frozen=True)
class HarborPurchase:
    bought: Lots


@dataclass(frozen=True)
class LoadFromBank:
    containers: Bag


@dataclass(frozen=True)
class Sail:
    to: Location
    owner: Optional[int] = None
    anchor: Union[HarborPurchase, LoadFromBank, None] = None


@dataclass(frozen=True)
class Reprice:
    side: Side
    layout: Lots


@dataclass(frozen=True)
class CashBid:
    amount: int

    kind = LotKind.CONTAINER

    @property
    def size(self) -> int:
        return self.amount


@dataclass(frozen=True)
class ContainerBid:
    factory: Lots
    harbor: Lots

    kind = LotKind.CASH

    @property
    def size(self) -> int:
        return len(self.factory) + len(self.harbor)


BankBid = Union[CashBid, ContainerBid]


@dataclass(frozen=True)
class StartBankAuction:
    lot: int
    bid: BankBid


@dataclass(frozen=True)
class RaiseBankBid:
    bid: BankBid


@dataclass(frozen=True)
class TakeLoan:
    pass


@dataclass(frozen=True)
class RepayLoan:
    pass


@dataclass(frozen=True)
class EndTurn:
    pass


@dataclass(frozen=True)
class Bid:
    amount: int
    loans: int = 0


@dataclass(frozen=True)
class AcceptBid:
    winner: int


@dataclass(frozen=True)
class BuyOut:
    loans: int = 0


@dataclass(frozen=True)
class Reshelve:
    factory: Lots
    harbor: Lots


@dataclass(frozen=True)
class PlaceInBank:
    order: tuple[Color, ...]


@dataclass(frozen=True)
class Seize:
    taken: tuple[tuple[Color, Optional[int]], ...]


ACTIONS = (BuildFactory, BuildWarehouse, Produce, FactoryPurchase, HarborPurchase,
           LoadFromBank, Sail, Reprice, StartBankAuction, RaiseBankBid)
FREE_MOVES = (TakeLoan, RepayLoan, EndTurn)

Move = Union[BuildFactory, BuildWarehouse, Produce, FactoryPurchase, HarborPurchase,
             LoadFromBank, Sail, Reprice, StartBankAuction, RaiseBankBid, TakeLoan,
             RepayLoan, EndTurn, Bid, AcceptBid, BuyOut, Reshelve, PlaceInBank, Seize]
