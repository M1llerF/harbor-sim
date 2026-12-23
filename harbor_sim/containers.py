"""Frozen groups of containers, used in moves, decisions and events."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Mapping

from .components import Color


@dataclass(frozen=True)
class Bag:
    """Containers counted by colour."""
    items: tuple[tuple[Color, int], ...] = ()

    @classmethod
    def of(cls, source: Mapping[Color, int] | Iterable[Color] = ()) -> Bag:
        counts = Counter(source)
        return cls(tuple(sorted((color, n) for color, n in counts.items() if n > 0)))

    def counter(self) -> Counter:
        return Counter(dict(self.items))

    def colors(self) -> list[Color]:
        return [color for color, n in self.items for _ in range(n)]

    def __len__(self) -> int:
        return sum(n for _, n in self.items)


@dataclass(frozen=True)
class Lots:
    """Containers for sale, as (price, colour, count)."""
    items: tuple[tuple[int, Color, int], ...] = ()

    @classmethod
    def of(cls, source: Mapping[int, Mapping[Color, int]]) -> Lots:
        return cls(tuple(sorted(
            (price, color, n)
            for price, colors in source.items()
            for color, n in colors.items() if n > 0)))

    def by_price(self) -> dict[int, Counter]:
        lots: dict[int, Counter] = {}
        for price, color, n in self.items:
            lots.setdefault(price, Counter())[color] += n
        return lots

    def counter(self) -> Counter:
        total: Counter = Counter()
        for _, color, n in self.items:
            total[color] += n
        return total

    def prices(self) -> set[int]:
        return {price for price, _, _ in self.items}

    def cost(self) -> int:
        return sum(price * n for price, _, n in self.items)

    def __len__(self) -> int:
        return sum(n for _, _, n in self.items)


def sub_bags(counts: Counter, size: int) -> Iterable[Counter]:
    """Every way to take `size` containers out of `counts`."""
    colors = [c for c in sorted(counts) if counts[c] > 0]

    def build(index: int, remaining: int) -> Iterable[Counter]:
        if remaining == 0:
            yield Counter()
            return
        if index == len(colors):
            return
        color = colors[index]
        for take in range(min(counts[color], remaining), -1, -1):
            for rest in build(index + 1, remaining - take):
                if take:
                    rest[color] += take
                yield rest

    return build(0, size)
