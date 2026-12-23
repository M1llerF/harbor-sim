"""Tunes the native policy by self-play: `python -m harbor_sim.ai.tune PLAYERS... --seconds 150`.

CMA-ES over the policy's parameters. Half of the opponents come from the population (style presets, the
reference, random sets), half from a league of this run's earlier champions, so the policy has to beat strong
play too. Results go to ai/policy.json."""

from __future__ import annotations

import argparse
import ctypes as ct
import json
import multiprocessing
import random
import time
from pathlib import Path

import numpy as np

from ..agents import HeuristicParams
from ..search.evolve import CMAES
from ..state import setup_game
from . import bridge
from .lab import WORKERS, draw_opponent, pointer, reference_vector

POLICY = Path(__file__).resolve().parent / "policy.json"
LOW, HIGH = (np.append(b, e) for b, e in zip(HeuristicParams.bounds(), (0.1, 12.0)))  # the bounds of end_check
SPAN = HIGH - LOW


def to_vector(unit: np.ndarray) -> np.ndarray:
    return np.concatenate([LOW + unit * SPAN, [0, 0]]).astype(np.float32)


def _fitness(task) -> float:
    players, vector, league, seed, games = task
    lib = bridge.load()
    rng = random.Random(seed)
    starts = (bridge.NState * games)(*[bridge.to_native(setup_game(players, seed=rng.getrandbits(48))) for _ in range(games)])
    params = np.zeros((games, 5, lib.house_nparams()), dtype=np.float32)
    seats = [rng.randrange(players) for _ in range(games)]
    for g in range(games):
        for i in range(players):
            params[g, i] = (vector if i == seats[g] else rng.choice(league) if rng.random() < 0.5
                            else draw_opponent(rng, players))
    out = np.zeros((games, 12))
    lib.house_play(starts, games, pointer(params), ct.c_uint64(seed), 400, pointer(out))
    win = out[np.arange(games), seats]
    margin = out[np.arange(games), 5 + np.array(seats)]
    return float(np.mean(win + 0.003 * np.clip(margin, -40, 40)))


def tune(players: int, seconds: float, pool, games: int = 300, popsize: int = 18, seed: int = 0) -> np.ndarray:
    start = (reference_vector(players)[:len(LOW)] - LOW) / SPAN
    cma, rng = CMAES(np.clip(start, 0, 1), 0.1, popsize), np.random.default_rng(seed)
    league, stop, generation = [reference_vector(players)], time.monotonic() + seconds, 0

    def score(vectors, key, chunks):  # every vector plays the same deals and opponents
        tasks = [(players, v, league, key * 1009 + c, games) for v in vectors for c in range(chunks)]
        return np.array(pool.map(_fitness, tasks, chunksize=2)).reshape(len(vectors), chunks).mean(1)
    while time.monotonic() < stop:
        samples = cma.ask(rng)
        cma.tell(samples, score([to_vector(u) for u in samples], seed + generation, 5))
        generation += 1
        if generation % 8 == 0:
            league.append(to_vector(cma.mean))
    finals = [reference_vector(players), to_vector(cma.mean)]
    a, b = score(finals, seed + 10**6, 60)
    print(f"{players}p: {generation} generations, fitness {a:.3f} to {b:.3f}, sigma {cma.sigma:.3f}", flush=True)
    return finals[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("players", type=int, nargs="+")
    parser.add_argument("--seconds", type=float, default=150)
    args = parser.parse_args()
    bridge.load()
    table = json.loads(POLICY.read_text()) if POLICY.exists() else {}
    with multiprocessing.Pool(WORKERS) as pool:
        for players in args.players:
            table[str(players)] = [round(float(x), 5) for x in tune(players, args.seconds, pool)]
            POLICY.write_text(json.dumps(table, indent=1))


if __name__ == "__main__":
    main()
