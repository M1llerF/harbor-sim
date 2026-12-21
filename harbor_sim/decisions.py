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
    actor: int
    candidates: tuple[int, ...]


@dataclass(frozen=True)
class ChooseReshelving:
    actor: int
    factory: Bag
    harbor: Bag

    @property
    def in_hand(self) -> Counter:
        return self.factory.counter() + self.harbor.counter()


@dataclass(frozen=True)
class ChooseBankPlacement:
    actor: int
    containers: Bag

    @property
    def in_hand(self) -> Counter:
        return self.containers.counter()


@dataclass(frozen=True)
class ChooseSeizure:
    actor: int
    victim: int
    count: int


Decision = Union[ChooseAction, ChooseBid, ChooseRunoffBid, ChooseDeliveryOutcome,
                 ChooseReshelving, ChooseBankPlacement, ChooseSeizure]
