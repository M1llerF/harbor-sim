"""How good a position is for one player: the chance of winning, from many quick playouts of the house bot's engine.

It knows only what that player may know. The rivals' cards are guessed from their moves, as the house bot does."""

from __future__ import annotations

import ctypes as ct

from ..arena.observation import Observation
from . import bridge
from .bot import PublicReplay, load_model

PLAYOUTS = 1200          # about a tenth of a second, and right to about a fifth of a percent point
SEED = 7                 # always the same, so two positions are compared in the same imagined games


class Judge:
    def __init__(self, seat: int, players: int):
        self.lib = bridge.load()
        bridge.install(players)
        self.seat, self.population = seat, load_model(players)
        self.replay = PublicReplay(seat, self.population)
        self.memory = ct.create_string_buffer(self.lib.house_memory_size())
        self.lib.house_memory_init(self.memory)

    def learn(self, observation: Observation) -> None:
        """Follows the game, to know the rivals better."""
        self.replay.update(observation)

    def chance(self, position: bridge.NState, until: int) -> float:
        """The chance of winning from here. Playouts are cut short at turn `until`, where the value network takes over."""
        return self.lib.house_judge(ct.byref(position), self.replay.rivals, self.memory,
                                    self.population.ctypes.data_as(ct.c_void_p), len(self.population), self.seat, until,
                                    PLAYOUTS, ct.c_uint64(SEED))
