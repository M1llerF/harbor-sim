"""Speed benchmark for random self-play: `python -m harbor_sim.bench`."""

from __future__ import annotations

import argparse
import random
import time
from typing import Callable

from .agents import RandomAgent
from .engine import apply
from .movegen import legal_moves
from .state import GameState, setup_game
from .view import determinize, observe

PLAYER_COUNTS = (3, 4, 5)
MAX_TURNS = 300


def sample_states(count: int) -> list[GameState]:
    """Mid-game states from seeded random games, cloned as they were reached."""
    states = []
    seed = 0
    while len(states) < count:
        players = PLAYER_COUNTS[seed % len(PLAYER_COUNTS)]
        state = setup_game(players, seed=seed)
        agents = [RandomAgent(seed * 10 + i) for i in range(players)]
        moves = 0
        while not state.game_over and state.turn <= MAX_TURNS and len(states) < count:
            actor = state.pending.actor
            apply(state, agents[actor].choose(observe(state, actor), legal_moves(state)))
            moves += 1
            if moves % 25 == 0:
                states.append(state.clone())
        seed += 1
    return states


def time_per_item(work: Callable, items: list, repeats: int) -> float:
    """Best of several rounds, so a busy machine skews the figure less."""
    rounds = []
    for _ in range(repeats):
        start = time.perf_counter()
        for item in items:
            work(item)
        rounds.append((time.perf_counter() - start) / len(items))
    return min(rounds)


def time_games(games: int) -> tuple[int, float]:
    moves = 0
    start = time.perf_counter()
    for seed in range(games):
        players = PLAYER_COUNTS[seed % len(PLAYER_COUNTS)]
        state = setup_game(players, seed=seed)
        agents = [RandomAgent(seed * 10 + i) for i in range(players)]
        while not state.game_over and state.turn <= MAX_TURNS:
            actor = state.pending.actor
            apply(state, agents[actor].choose(observe(state, actor), legal_moves(state)))
            moves += 1
    return moves, time.perf_counter() - start


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--games", type=int, default=40, help="random games per round")
    parser.add_argument("--rounds", type=int, default=3, help="rounds of games, of which the fastest is reported")
    parser.add_argument("--states", type=int, default=200, help="mid-game states to clone, observe and determinize")
    parser.add_argument("--clone-repeats", type=int, default=20)
    args = parser.parse_args()

    states = [s for s in sample_states(args.states) if not s.game_over]
    views = [observe(s, s.pending.actor) for s in states]
    rng = random.Random(0)
    clone_seconds = time_per_item(GameState.clone, states, args.clone_repeats)
    observe_seconds = time_per_item(lambda s: observe(s, s.pending.actor), states, args.clone_repeats)
    determinize_seconds = time_per_item(lambda v: determinize(v, rng), views, args.clone_repeats)
    moves, elapsed = min((time_games(args.games) for _ in range(args.rounds)), key=lambda r: r[1])
    print(f"clone:          {clone_seconds * 1e6:8.1f} us per state")
    print(f"observe:        {observe_seconds * 1e6:8.1f} us per view")
    print(f"determinize:    {determinize_seconds * 1e6:8.1f} us per view")
    print(f"moves/second:   {moves / elapsed:8.0f}  ({moves} moves, movegen + observe + choice + apply)")
    print(f"games/minute:   {args.games / elapsed * 60:8.0f}  ({args.games} random games, 3-5 players, "
          f"standard length, max {MAX_TURNS} turns, fastest of {args.rounds} rounds)")


if __name__ == "__main__":
    main()
