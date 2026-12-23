"""An agent that plays at random."""

from __future__ import annotations

import random
from typing import Optional, Sequence

from ..moves import Move
from ..view import PlayerView


class RandomAgent:
    """Picks a move type uniformly, then a move of that type, so rare moves still get played."""

    def __init__(self, seed: Optional[int] = None):
        self.rng = random.Random(seed)

    def choose(self, view: PlayerView, moves: Sequence[Move]) -> Move:
        by_type: dict[type, list[Move]] = {}
        for move in moves:
            by_type.setdefault(type(move), []).append(move)
        return self.rng.choice(self.rng.choice(list(by_type.values())))
