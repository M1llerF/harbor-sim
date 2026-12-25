"""The house bot: turns observations into native searches.

`PublicReplay` follows the game from the public history on the native engine, so card inference sees
the exact position of every opponent decision. The engine checks each chosen move before it is
returned. If the native side ever fails, the heuristic agent answers instead."""

from __future__ import annotations

import ctypes as ct
import json
import random
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from .. import components as C
from ..agents import HeuristicAgent
from ..arena.observation import GameInfo, Observation, Record, SealedBid
from ..arena.presets import EVOLVED_4P
from ..arena.sdk import legal
from ..decisions import ChooseAction
from ..engine import IllegalMove, step
from ..events import BidsRevealed
from ..moves import Bid, Move
from ..view import determinize
from . import bridge

MODEL = Path(__file__).resolve().parent / "model.json"
HORIZON = {3: 12, 4: 8, 5: 10}  # turns a playout looks ahead before the value network judges it
TOP = 5  # candidates kept in `HouseBot.last`, for reviewing its play


@dataclass(frozen=True)
class SearchSettings:
    """Mirrors SearchConfig in native/search.hpp, in the same order."""
    seconds: float = 0.2
    sims: int = 0
    arms: int = 16
    max_extra_turns: int = 200
    margin_weight: float = 0.002
    prior_weight: float = 16.0
    prior_slope: float = 0.006
    horizon: int = 0
    net: int = 0
    plans: int = 1
    explore: float = 0.25
    idle_cost: float = 0.015
    bid_room: int = 1
    bid_boost: float = 0.0


class PublicReplay:
    """The public game so far. Records wait in a queue while they hold a bid nobody has revealed yet."""

    def __init__(self, seat: int, population: np.ndarray):
        self.lib = bridge.load()
        self.seat = seat
        self.population = population
        self.state: Optional[bridge.NState] = None
        self.queue: list[Record] = []
        self.rivals = ct.create_string_buffer(self.lib.house_rivals_size())  # cards and styles, learnt from the moves
        self.resyncs = 0
        self.played = 0                                   # how many moves of the game it has followed
        self._auction: Optional[bridge.NState] = None

    def update(self, obs: Observation) -> None:
        now = bridge.to_native(obs.view.state)
        if self.state is None:
            first = obs.history[0].actor if obs.history else obs.view.state.current
            opening = obs.history[0].turn == 1 if obs.history else obs.ahead and obs.view.state.turn == 1
            self.state = bridge.opening_state(obs.view.state, first) if opening else now
            self.lib.house_rivals_init(ct.byref(self.state), self.seat, len(self.population), self.rivals)
            if not opening:
                self.played += len(obs.history)
                return
        self.queue += obs.history
        self._drain()
        if not self.queue and not obs.ahead and bytes(self.state) != bytes(now):
            self.resyncs += 1
            self.state, self._auction = now, None

    def _drain(self) -> None:
        while self.queue:
            record = self.queue[0]
            move = record.move
            if isinstance(move, SealedBid):
                move = self._revealed(record.actor, move.runoff)
                if move is None:
                    return
            elif isinstance(move, Bid) and self._revealed(record.actor, self.state.runoff) is None:
                return  # our own bid: wait for the others, so the position stays whole
            self.queue.pop(0)
            self._play(record.actor, move)
            self.played += 1

    def _revealed(self, actor: int, runoff: bool) -> Optional[Bid]:
        for record in self.queue:
            for event in record.events:
                if isinstance(event, BidsRevealed) and bool(event.runoff) == bool(runoff):
                    return next((Bid(amount, loans) for who, amount, loans in event.bids if who == actor), None)
        return None

    def _play(self, actor: int, move: Move) -> None:
        state, native = self.state, bridge.move_to_native(move)
        if isinstance(move, Bid) and not state.runoff:
            if self._auction is None:
                self._auction = bridge.NState.from_buffer_copy(state)
            seen = self._auction
        else:
            self._auction, seen = None, state
        self.lib.house_rivals_observe(ct.byref(seen), actor, ct.byref(native), self.population.ctypes.data_as(ct.c_void_p),
                                      len(self.population), self.rivals)
        self.lib.house_apply(ct.byref(state), ct.byref(native))


def load_model(players: int) -> np.ndarray:
    """Playout parameter sets for a player count: row 0 plays our seat, the rest are opponents."""
    return np.array(json.loads(MODEL.read_text())[str(players)], dtype=np.float32)


class HouseBot:
    """Searches with the native engine, within the time the clock allows."""

    wants_observation = True  # choose() takes an Observation, not a view and a move list
    slow = True               # thinks for a noticeable time, so the window runs it off its own thread

    def __init__(self, seed: int, info: GameInfo):
        self.info = info
        self.rng = random.Random(seed)
        options = dict(info.options or {})
        self.time_share = options.pop("time_share", 1.0)
        self.settings = SearchSettings(**{"horizon": HORIZON[info.players], **options})
        self.population = load_model(info.players)
        bridge.install(info.players)
        self.replay = PublicReplay(info.seat, self.population)
        self.memory = ct.create_string_buffer(bridge.load().house_memory_size())
        self.lib = bridge.load()
        self.lib.house_memory_init(self.memory)
        self.fallback = HeuristicAgent(EVOLVED_4P, seed)
        self.fallbacks = 0
        self.last: dict = {}

    def choose(self, obs: Observation) -> Move:
        started = time.perf_counter()
        try:
            self.replay.update(obs)
            move = self._search(obs, started)
            step(determinize(obs.view, self.rng), move)  # the engine has the last word on legality
            return move
        except (IllegalMove, OSError, ValueError, TypeError, KeyError, IndexError) as error:
            self.fallbacks += 1
            self.last = {"error": repr(error)}
            moves = legal(obs, self.fallback.pricing)
            return self.fallback.choose(obs.view, moves)

    def suspicion(self, about: int):
        """(colour, probability): what it believes is worth the most to another seat, as of its last decision."""
        if self.replay.state is None:
            return None
        cards = np.zeros((5, 5), dtype=np.float32)
        self.lib.house_rivals_read(self.replay.rivals, cards.ctypes.data_as(ct.c_void_p), None)
        best = int(cards[about].argmax())
        return C.SCORING_CARDS[best][0], float(cards[about][best])

    def _budget(self, obs: Observation) -> float:
        """Spends the bank evenly over the decisions still expected, within the decision limit."""
        if obs.clock is None:
            return self.settings.seconds * self.time_share
        state = obs.view.state
        left = sum(sorted(state.supply.containers.values())[:2]) / (2 * next(iter(state.container_total.values())))
        expected = 6 + 60 * left
        bank = max(0.0, obs.clock.bank_seconds - 0.5)
        weight = 1.0 if isinstance(obs.view.pending, ChooseAction) else 0.8
        return self.time_share * min(0.6 * obs.clock.decision_limit, weight * bank / expected)

    def _search(self, obs: Observation, started: float) -> Move:
        state = bridge.to_native(obs.view.state)
        settings = {**asdict(self.settings), "seconds": max(0.005, self._budget(obs) - (time.perf_counter() - started))}
        cfg = np.array([*settings.values(), 0, 0, 0], dtype=np.float64)
        best, report, top, stats = bridge.NMove(), np.zeros(4), (bridge.NMove * TOP)(), np.zeros((TOP, 2))
        self.lib.house_search(ct.byref(state), self.replay.rivals, self.memory, self.population.ctypes.data_as(ct.c_void_p),
                              len(self.population), cfg.ctypes.data_as(ct.c_void_p), ct.c_uint64(self.rng.getrandbits(63)),
                              ct.byref(best), report.ctypes.data_as(ct.c_void_p), TOP, top, stats.ctypes.data_as(ct.c_void_p),
                              None, 0, None, None)
        self.last = {"playouts": int(report[0]), "win": round(float(report[1]), 3), "arms": int(report[2]),
                     "top": [(bridge.move_from_native(m), round(float(v), 3), int(n)) for m, (v, n) in zip(top, stats) if n],
                     "seconds": round(time.perf_counter() - started, 2)}
        return bridge.move_from_native(best)
