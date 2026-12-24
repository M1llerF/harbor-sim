"""How much fits where, in words: what a building adds, and what the two counts on a company panel mean."""

from __future__ import annotations

from typing import Iterable

from .. import components as C
from ..events import Built
from ..state import GameState
from ..zones import Piece


def adds(built) -> str:
    """What a building (a factory's colour, or the warehouse) gives."""
    return (f"Harbor store +{C.HARBOR_STORAGE_PER_WAREHOUSE}" if built is Piece.WAREHOUSE else
            f"Factory store +{C.FACTORY_STORAGE_PER_FACTORY}")


def news(events: Iterable, state: GameState, seat: int) -> str:
    """What a seat's own building has just changed, or nothing."""
    board = state.players[seat].board
    for event in events:
        if isinstance(event, Built) and event.owner == seat:
            room = board.harbor_limit if event.piece is Piece.WAREHOUSE else board.factory_limit
            return f"{adds(event.piece)}. Room for {room} containers there now."
    return ""


def counts(state: GameState, seat: int) -> str:
    """The counts on a company panel, such as 1/4, explained."""
    board = state.players[seat].board
    return (f"Factory store: {board.factory_district.used()} of {board.factory_limit} places full, {C.FACTORY_STORAGE_PER_FACTORY} for each "
            f"factory. Harbor store: {board.harbor_district.used()} of {board.harbor_limit}, {C.HARBOR_STORAGE_PER_WAREHOUSE} for each warehouse.")
