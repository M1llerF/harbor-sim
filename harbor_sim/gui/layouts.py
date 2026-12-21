"""Pure helpers behind the lot editors: turn per-container prices and per-lot picks into Lots.

They build candidate moves only; whether a move is legal is left to the engine's `apply`."""

from __future__ import annotations

from collections import Counter
from typing import Iterable, Mapping, Optional, Sequence

from .. import components as C
from ..components import Color
from ..containers import Lots
from ..moves import Move, Produce

DEFAULT_FACTORY_PRICE = 2
DEFAULT_HARBOR_PRICE = 4


def unit_colors(counts: Counter) -> list[Color]:
    return [color for color in C.COLORS for _ in range(counts[color])]


def initial_prices(contents: Counter, current: Optional[Lots], default: int) -> list[tuple[Color, int]]:
    """One (colour, price) per container: containers already on a lot keep its price, cheapest
    first; any extra container of a colour gets `default`."""
    known: dict[Color, list[int]] = {}
    if current is not None:
        for price, color, n in current.items:
            known.setdefault(color, []).extend([price] * n)
    rows = []
    for color in C.COLORS:
        prices = sorted(known.get(color, []))
        for k in range(contents[color]):
            rows.append((color, prices[k] if k < len(prices) else default))
    return rows


def lots_from_prices(assignments: Iterable[tuple[Color, int]]) -> Lots:
    by_price: dict[int, Counter] = {}
    for color, price in assignments:
        by_price.setdefault(price, Counter())[color] += 1
    return Lots.of(by_price)


def lot_entries(lots: Mapping[int, Counter]) -> list[tuple[int, Color, int]]:
    """(price, colour, count) for every non-empty lot cell, cheapest first."""
    return [(price, color, lots[price][color]) for price in sorted(lots)
            for color in C.COLORS if lots[price][color] > 0]


def lots_from_picks(picks: Mapping[tuple[int, Color], int]) -> Lots:
    by_price: dict[int, Counter] = {}
    for (price, color), n in picks.items():
        if n > 0:
            by_price.setdefault(price, Counter())[color] += n
    return Lots.of(by_price)


def production_choices(moves: Sequence[Move], stored: Counter) -> list[Counter]:
    """The distinct sets of new containers that the offered Produce moves would make."""
    choices: list[Counter] = []
    for move in moves:
        if isinstance(move, Produce):
            produced = +(move.layout.counter() - stored)
            if produced not in choices:
                choices.append(produced)
    return choices


def clamp_price(price: int, prices: Sequence[int]) -> int:
    return min(prices, key=lambda p: (abs(p - price), p))
