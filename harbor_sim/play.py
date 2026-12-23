"""Plays one whole game between agents."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from .agents import Agent
from .engine import Score, apply, final_scores
from .movegen import PricingPolicy, SimplePricing, legal_moves
from .moves import Move
from .state import GameState, setup_game
from .view import observe


@dataclass
class GameRecord:
    final: GameState
    scores: list[Score]
    moves: int

    @property
    def finished(self) -> bool:
        return self.final.game_over


def play_game(agents: Sequence[Agent], *, length: str = "standard", seed: Optional[int] = None,
              max_turns: int = 1_000, pricing: PricingPolicy = SimplePricing(),
              on_move: Optional[Callable[[GameState, Move], None]] = None) -> GameRecord:
    """An agent with its own `pricing` attribute is offered moves from that policy instead."""
    state = setup_game(len(agents), length, seed)
    policies = [getattr(agent, "pricing", pricing) for agent in agents]
    played = 0
    while not state.game_over and state.turn <= max_turns:
        actor = state.pending.actor
        move = agents[actor].choose(observe(state, actor), legal_moves(state, policies[actor]))
        apply(state, move)
        played += 1
        if on_move:
            on_move(state, move)
    return GameRecord(state, final_scores(state), played)
