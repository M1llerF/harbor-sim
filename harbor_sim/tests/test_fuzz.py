import random

import pytest

from harbor_sim.agents import RandomAgent
from harbor_sim.engine import apply, step
from harbor_sim.movegen import legal_moves
from harbor_sim.play import play_game
from harbor_sim.state import setup_game
from harbor_sim.view import observe


@pytest.mark.parametrize("players", (3, 4, 5))
@pytest.mark.parametrize("length", ("short", "standard", "extended"))
def test_random_games_keep_invariants(players, length):
    for seed in range(4):
        agents = [RandomAgent(seed * 10 + i) for i in range(players)]
        record = play_game(agents, length=length, seed=seed, max_turns=600,
                           on_move=lambda state, move: state.check_invariants())
        if record.finished:
            assert record.final.end_triggered


@pytest.mark.parametrize("players", (3, 4, 5))
def test_every_generated_move_is_accepted(players):
    rng = random.Random(players)
    state = setup_game(players, seed=players)
    agents = [RandomAgent(players * 10 + i) for i in range(players)]
    for turn in range(400):
        if state.game_over:
            break
        moves = legal_moves(state)
        assert moves
        if turn % 5 == 0:
            for move in rng.sample(moves, min(len(moves), 30)):
                step(state, move).check_invariants()
        actor = state.pending.actor
        apply(state, agents[actor].choose(observe(state, actor), moves))
