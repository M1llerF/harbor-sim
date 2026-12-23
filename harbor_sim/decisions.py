"""What the engine is waiting for. Each decision names the player who must answer it."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Union

from .containers import Bag


@dataclass(frozen=True)
class ChooseAction:
    actor: int


@dataclass(frozen=True)
class ChooseBid:
    actor: int


@dataclass(frozen=True)
class ChooseRunoffBid:
    actor: int


@dataclass(frozen=True)
class ChooseDeliveryOutcome:
    """The deliverer accepts a top bid or buys the cargo. `candidates` hold the top bid."""
    actor: int
    candidates: tuple[int, ...]


@dataclass(frozen=True)
class ChooseReshelving:
    """An outbid player puts the containers of the returned bid back on their lots."""
    actor: int
    factory: Bag
    harbor: Bag

    @property
    def in_hand(self) -> Counter:
        return self.factory.counter() + self.harbor.counter()


@dataclass(frozen=True)
class ChooseBankPlacement:
    """The payer picks which Bank lots get which containers."""
    actor: int
    containers: Bag

    @property
    def in_hand(self) -> Counter:
        return self.containers.counter()


@dataclass(frozen=True)
class ChooseSeizure:
    """The player on the right of `victim` takes containers for unpaid interest."""
    actor: int
    victim: int
    count: int


Decision = Union[ChooseAction, ChooseBid, ChooseRunoffBid, ChooseDeliveryOutcome,
                 ChooseReshelving, ChooseBankPlacement, ChooseSeizure]
