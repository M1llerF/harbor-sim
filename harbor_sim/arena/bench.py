"""Cost of the arena over plain play_game: `python -m harbor_sim.arena.bench [--games N]`."""

from __future__ import annotations

import argparse
import pickle
import statistics
import time
from pathlib import Path

from ..agents import HeuristicAgent
from ..play import play_game
from . import sandbox
from .observation import PublicLog, build_observation
from .referee import ARENA_DIR, BotSpec, Confinement, run_match

BASELINE = ARENA_DIR / "bots" / "baseline"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--games", type=int, default=6)
    parser.add_argument("--players", type=int, default=4)
    args = parser.parse_args()
    seeds = range(1000, 1000 + args.games)
    specs = [BotSpec(f"h{i}", BASELINE, {"style": "default"}) for i in range(args.players)]

    plain = []
    for seed in seeds:
        start = time.perf_counter()
        play_game([HeuristicAgent(seed=seed * 10 + i) for i in range(args.players)], seed=seed, max_turns=400)
        plain.append(time.perf_counter() - start)

    observe_cost, decisions = [], 0
    for seed in seeds:
        result = run_match(specs, seed, confinement=Confinement(local=True), record=True)
        decisions += result.moves
    from ..state import setup_game
    from ..engine import apply_events
    from ..arena.codec import decode_move
    for seed in seeds[:2]:
        state = setup_game(args.players, seed=seed)
        state.journal = []
        log = PublicLog(args.players)
        for turn, actor, encoded in run_match(specs, seed, confinement=Confinement(local=True), record=True).record:
            start = time.perf_counter()
            pickle.dumps(build_observation(state, actor, log), protocol=pickle.HIGHEST_PROTOCOL)
            observe_cost.append(time.perf_counter() - start)
            move = decode_move(encoded)
            log.add(turn, actor, move, state.delivery is not None and state.delivery.runoff, apply_events(state, move))

    def timed(confinement):
        times = []
        for seed in seeds:
            start = time.perf_counter()
            run_match(specs, seed, confinement=confinement)
            times.append(time.perf_counter() - start)
        return times

    local = timed(Confinement(local=True))
    python = sandbox.low_python(ARENA_DIR.parent / "runs" / "arena_python") if sandbox.WINDOWS else None
    boxed = timed(Confinement(python=python))
    print(f"{args.players} players, {args.games} games, {decisions / args.games:.0f} decisions/game")
    print(f"  observation build + pickle: {statistics.mean(observe_cost) * 1e6:.0f} us mean, "
          f"{sorted(observe_cost)[int(0.95 * len(observe_cost))] * 1e6:.0f} us p95")
    for name, times in (("play_game (in process, no isolation)", plain), ("arena, local", local),
                        ("arena, sandboxed", boxed)):
        print(f"  {name:<40} {statistics.mean(times):.2f} s/game")


if __name__ == "__main__":
    main()
