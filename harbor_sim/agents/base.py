"""What every agent can do: pick one of the offered moves."""

from __future__ import annotations

from typing import Protocol, Sequence

from ..moves import Move
from ..view import PlayerView


class Agent(Protocol):
    def choose(self, view: PlayerView, moves: Sequence[Move]) -> Move: ...
