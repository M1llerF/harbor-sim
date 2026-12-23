"""Random games keep the invariants, and every offered move is legal."""

import random

import pytest

from harbor_sim.agents import RandomAgent
from harbor_sim.engine import apply, step
from harbor_sim.movegen import legal_moves
from harbor_sim.state import setup_game
from harbor_sim.view import observe


@pytest.mark.parametrize("players,length", ((3, "short"), (4, "standard"), (5, "extended")))
def test_random_games_keep_the_invariants_and_every_offered_move_is_legal(players, length):
    rng, finished = random.Random(players), 0
    for seed in range(3):
        state = setup_game(players, length, seed)
        agents = [RandomAgent(seed * 10 + i) for i in range(players)]
        while not state.game_over and state.turn <= 600:
            moves = legal_moves(state)
            assert moves
            if rng.random() < 0.1:
                for move in rng.sample(moves, min(len(moves), 15)):
                    step(state, move).check_invariants()
            actor = state.pending.actor
            apply(state, agents[actor].choose(observe(state, actor), moves))
            state.check_invariants()
        finished += state.game_over
        assert state.end_triggered or not state.game_over
    assert finished
