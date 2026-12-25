"""The house bot with a voice. It weighs deals by playing them out, learns how each rival deals and keeps their word, and
searches its moves with the running deals in mind. Where nobody talks it plays as the silent house bot, and if anything
about the talk fails it plays on without it.

Bot B of the talking contest, chosen for keeping its word more often than its rival at the same strength."""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Optional

from ..arena.observation import GameInfo, Observation
from ..decisions import ChooseAction
from ..engine import IllegalMove, step
from ..feelings import Feelings
from ..moves import Move
from ..parley import Act, Message
from ..view import determinize
from ..interact.suggest import in_stock
from . import bridge
from .bot import HouseBot, PublicReplay
from .brain import Brain, Policy

SLOWEST = 0.17     # the arena cuts a call of talk() off at 0.3 s, and other programs may slow us down


class Replay(PublicReplay):
    """Follows the public game and lets the brain see every move, before and after."""

    def __init__(self, brain: Brain):
        super().__init__(brain.seat, brain.population)
        self.brain, self.rivals = brain, brain.rivals
        self.words: list[Message] = []                    # not heard yet
        self.error: Optional[Exception] = None

    def _play(self, actor: int, move: Move) -> None:
        self.listen(self.state.turn, self.state)
        turn, before = self.state.turn, self.brain.moment(self.state)
        super()._play(actor, move)
        self.brain.follow(turn, before, actor, bridge.move_to_native(move), self.state)

    def listen(self, turn: int, state, rest: bool = False) -> None:
        """Words belong between the moves where they were said, or to their turn if nobody counted, so that a deal is followed
        from its first move on and not before. `rest`: all that are left."""
        until = next((k for k, m in enumerate(self.words) if not rest and (m.after > self.played if m.after >= 0 else m.turn > turn)), len(self.words))
        heard = self.words[:until]
        if heard:
            self.words = self.words[len(heard):]
            try:
                self.brain.hear(heard, state)
            except Exception as error:   # talk must never cost a move
                self.error = error
                self.brain.deals.clear()


class TalkingBot(HouseBot):
    def __init__(self, seed: int, info: GameInfo, policy: Optional[Policy] = None, feelings: Optional[Feelings] = None):
        super().__init__(seed, info)
        self.brain = Brain(info.seat, info.players, self.population, seed, policy, feelings)
        self.replay = Replay(self.brain)
        self.talk_errors = self.slow_calls = 0

    @property
    def feelings(self) -> Feelings:
        return self.brain.feelings

    def _listen(self, obs: Observation):
        """Moves and words in the order in which they came."""
        state = bridge.to_native(obs.view.state)
        self.replay.words += obs.talk
        self.replay.update(obs)
        self.replay.listen(obs.view.state.turn, state, True)
        if self.replay.error is not None:
            self._failed(self.replay.error)
            self.replay.error = None
        return state

    def _failed(self, error: Exception) -> None:
        self.talk_errors += 1
        self.last = {"talk error": repr(error)}

    def talk(self, obs: Observation) -> list[Message]:
        started, brain, me = time.perf_counter(), self.brain, self.info.seat
        brain.deadline = started + SLOWEST
        try:
            state = self._listen(obs)
            asked = [in_stock(m, obs.view.state) for m in obs.talk if m.act is Act.OFFER and m.to == me and m.number not in brain.answered]
            mine = isinstance(obs.view.pending, ChooseAction) and obs.view.pending.actor == me and not asked
            bank = obs.clock.bank_seconds if obs.clock else 20.0
            seconds = min(brain.policy.seconds, SLOWEST - (time.perf_counter() - started), (bank - 2) / 100) / (1 + self.slow_calls)
            said = brain.speak(state, asked, mine, max(0.0, seconds))      # with no time left its network alone decides
            self.slow_calls += time.perf_counter() - started > 0.2
            return said
        except Exception as error:
            self._failed(error)
            return []

    def choose(self, obs: Observation) -> Move:
        started = time.perf_counter()
        self.brain.deadline = None
        try:
            state = self._listen(obs)
            if not self.brain.deals:
                return super().choose(Observation(obs.view, (), obs.clock, obs.decision))
            seconds = max(0.005, self._budget(obs) - (time.perf_counter() - started))
            move = bridge.move_from_native(self.brain.choose(state, replace(self.settings, seconds=seconds)))
            report, moves, stats = self.brain.report
            self.last = {"playouts": int(report[0]), "win": round(float(report[1]), 3), "arms": int(report[2]),
                         "top": [(bridge.move_from_native(m), round(float(v), 3), int(n)) for m, (v, n) in zip(moves, stats) if n],
                         "seconds": round(time.perf_counter() - started, 2), "deals": len(self.brain.deals)}
            step(determinize(obs.view, self.rng), move)
            return move
        except (IllegalMove, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
            self.fallbacks += 1
            self.last = {"error": repr(error)}
            return super().choose(Observation(obs.view, (), obs.clock, obs.decision))
