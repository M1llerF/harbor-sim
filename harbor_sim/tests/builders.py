"""Small positions and helpers that the tests share."""

import shutil
from collections import Counter

import pytest

from harbor_sim.components import Color
from harbor_sim.engine import apply
from harbor_sim.engine.flow import advance
from harbor_sim.interact.bots import house_bot_problem
from harbor_sim.moves import Sail
from harbor_sim.state import GameState, Location, TurnState, setup_game

W, G, R, B, Y = Color.WHITE, Color.GREEN, Color.RED, Color.BLUE, Color.YELLOW

_problem = house_bot_problem()
# With a compiler at hand a problem is a fault, so the tests run and fail.
needs_house_bot = pytest.mark.skipif(bool(_problem) and shutil.which("g++") is None,
                                     reason=f"the house bot is not available: {_problem}")


def game(players: int = 3, first: int = 0) -> GameState:
    return setup_game(players, seed=0, first_player=first)


def stock(state: GameState, target: Counter, color: Color, n: int = 1) -> None:
    state.supply.containers[color] -= n
    target[color] += n


def begin_turn(state: GameState, player: int) -> None:
    state.current = player
    state.turn_state = TurnState()
    state.pending = None
    advance(state)


def delivering_game() -> GameState:
    """Player 0 has sailed to Container Island with 2 white and 1 red, and player 1 is asked to bid."""
    s = game(3)
    stock(s, s.players[0].ship.cargo, W, 2)
    stock(s, s.players[0].ship.cargo, R)
    apply(s, Sail(Location.CONTAINER_ISLAND))
    return s
