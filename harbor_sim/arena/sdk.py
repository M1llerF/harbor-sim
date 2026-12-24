"""Helpers for bot authors. A bot package is a folder with `bot.py` defining

    def make_bot(seed: int, info: GameInfo) -> object with .choose(obs: Observation) -> Move

`obs.view` is the engine's PlayerView for your seat, and `obs.history` holds the public records since your
previous decision. Your own legal moves come from `legal(obs, pricing)`, which equals the
referee's list for your decision. You may also return any other legal move (custom layouts and bids).

A bot that talks also has `.talk(obs: Observation) -> list[Message]` (see `harbor_sim/parley.py`). It is called at the
start of its turn, before its delivery bid, and at once when somebody makes it an offer, which is mostly in the turn of
another player. `obs.history` and `obs.talk` hold what is new since the previous call of either method, so take both in
each time."""

from __future__ import annotations

import random
from typing import Sequence

from ..agents import Agent
from ..engine import IllegalMove, apply_events
from ..events import BidsRevealed
from ..movegen import PricingPolicy, SimplePricing, legal_moves
from ..moves import Bid, Move
from ..interact.history import History, history
from ..parley import Act, Message, Pact, settled
from ..state import GameState
from ..view import determinize
from .observation import GameInfo, Observation, Record, SealedBid

__all__ = ["GameInfo", "Observation", "Record", "SealedBid", "legal", "sample_world", "AgentBot", "Follower"]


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


class Follower:
    """Plays the public history on the engine and follows every deal, so a bot can tell who kept their word. `past` is what
    interact/history.py makes of it: every negotiation, promise, trade and claim, the same as a person can look up.
    Call `update` with every observation. A sealed bid waits until all bids are open, and the moves after it too."""

    def __init__(self):
        self.state: GameState | None = None
        self.queue: list[Record] = []
        self.offers: dict[int, Message] = {}
        self.said: list[Message] = []
        self.records: list[Record] = []
        self.pacts: list[Pact] = []

    def update(self, obs: Observation) -> None:
        self.said += obs.talk
        self.records += obs.history
        for message in obs.talk:
            if message.act is Act.OFFER:
                self.offers[message.number] = message
            elif message.act is Act.ACCEPT:
                self.pacts.append(Pact(settled(self.offers[message.about], message.pick), message.turn))
        if self.state is None:
            self.state = obs.view.state.clone()
            self.queue = [r for r in obs.history if r.turn == self.state.turn and isinstance(r.move, SealedBid)
                          and r.actor in obs.view.sealed_bidders]
            return
        self.queue += obs.history
        try:
            while self.queue and (move := self._opened(self.queue[0])) is not None:
                record = self.queue.pop(0)
                events = apply_events(self.state, move)
                for pact in self.pacts:
                    if not pact.over and record.turn >= pact.turn:
                        pact.follow(record.turn, record.actor, move, events, self.state)
        except IllegalMove:
            self.queue.clear()
        if not self.queue:
            self.state = obs.view.state.clone()
            for pact in self.pacts:
                if pact.turn == self.state.turn:              # agreed in the turn that runs, perhaps for this turn
                    pact.look(self.state)

    @property
    def past(self) -> History:
        return history(self.said, self.pacts, self.records, self.state)

    def _opened(self, record: Record) -> Move | None:
        if not isinstance(record.move, SealedBid):
            return record.move
        for later in self.queue:
            for event in later.events:
                if isinstance(event, BidsRevealed) and event.runoff == record.move.runoff:
                    return next(Bid(amount, loans) for who, amount, loans in event.bids if who == record.actor)
        return None

    def trust(self, seat: int) -> int:
        """Deals this seat kept less those it broke, on either side of them."""
        words = [pact.asked for pact in self.pacts if pact.offer.to == seat]
        words += [pact.given for pact in self.pacts if pact.offer.speaker == seat]
        return words.count(True) - words.count(False)
