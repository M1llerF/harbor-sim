"""Seeded random games recorded before the engine was optimised.

Regenerate with `python -m harbor_sim.tests.golden` only after a deliberate rules change."""

from __future__ import annotations

import hashlib
import json
from dataclasses import astuple
from pathlib import Path

from harbor_sim.agents import RandomAgent
from harbor_sim.engine import apply, final_scores, step
from harbor_sim.movegen import legal_moves
from harbor_sim.state import setup_game
from harbor_sim.view import observe

GOLDEN_PATH = Path(__file__).parent / "data" / "golden_trace.json"
PLAYER_COUNTS = (3, 4, 5)
LENGTHS = ("short", "standard", "extended")
SEEDS = (0, 1, 2)
MAX_TURNS = 300


def play_traced(players: int, length: str, seed: int, *, use_step: bool = False) -> dict:
    """Plays a seeded random game. With use_step, every move goes through step(), so on a clone."""
    state = setup_game(players, length, seed)
    agents = [RandomAgent(seed * 10 + i) for i in range(players)]
    moves = []
    offered = hashlib.sha256()
    while not state.game_over and state.turn <= MAX_TURNS:
        candidates = legal_moves(state)
        offered.update(repr(candidates).encode())
        actor = state.pending.actor
        move = agents[actor].choose(observe(state, actor), candidates)
        state = step(state, move) if use_step else apply(state, move)
        moves.append(repr(move))
    return {
        "players": players,
        "length": length,
        "seed": seed,
        "moves": moves,
        "legal_moves_sha256": offered.hexdigest(),
        "finished": state.game_over,
        "scores": [list(astuple(score)) for score in final_scores(state)],
        "final_state_sha256": hashlib.sha256(repr(state).encode()).hexdigest(),
    }


def golden_games() -> list[tuple[int, str, int]]:
    return [(players, length, seed) for players in PLAYER_COUNTS for length in LENGTHS for seed in SEEDS]


def load_golden() -> list[dict]:
    return json.loads(GOLDEN_PATH.read_text())


def write_golden() -> None:
    games = [play_traced(*game) for game in golden_games()]
    GOLDEN_PATH.write_text(json.dumps(games, indent=1))


if __name__ == "__main__":
    write_golden()
