"""Helpers for bot authors. A bot package is a folder with `bot.py` defining

    def make_bot(seed: int, info: GameInfo) -> object with .choose(obs: Observation) -> Move

`obs.view` is the engine's PlayerView for your seat, and `obs.history` holds the public records since your
previous decision. Your own legal moves come from `legal(obs, pricing)`, which equals the
referee's list for your decision. You may also return any other legal move (custom layouts and bids)."""

from __future__ import annotations

import random
from typing import Sequence

from ..agents import Agent
from ..movegen import PricingPolicy, SimplePricing, legal_moves
from ..moves import Move
from ..state import GameState
from ..view import determinize
from .observation import GameInfo, Observation, Record, SealedBid

__all__ = ["GameInfo", "Observation", "Record", "SealedBid", "legal", "sample_world", "AgentBot"]


def legal(obs: Observation, pricing: PricingPolicy = SimplePricing()) -> list[Move]:
    return legal_moves(obs.view.state, pricing)


def sample_world(obs: Observation, rng: random.Random) -> GameState:
    """A full state consistent with what you see: opponents get random cards you don't hold.
    Sealed bids not yet revealed are absent, so a rollout asks those opponents to bid again."""
    return determinize(obs.view, rng)


class AgentBot:
    """Runs an existing `Agent` (choose(view, moves)) as a bot."""

    def __init__(self, agent: Agent, pricing: PricingPolicy | None = None):
        self.agent = agent
        self.pricing = pricing or getattr(agent, "pricing", SimplePricing())

    def choose(self, obs: Observation) -> Move:
        moves: Sequence[Move] = legal(obs, self.pricing)
        return self.agent.choose(obs.view, moves)
