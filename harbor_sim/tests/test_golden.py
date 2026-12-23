"""Games recorded before an engine refactor replay move by move (see golden.py)."""

import pytest

from harbor_sim.moves import Move
from harbor_sim.tests.golden import (HEURISTIC_GAMES, golden_games, load_golden, load_golden_heuristic,
                                     play_heuristic_traced, play_traced)

GOLDEN = {(g["players"], g["length"], g["seed"]): g for g in load_golden()}


@pytest.mark.parametrize("players,length,seed", golden_games())
def test_seeded_game_replays_identically(players, length, seed):
    assert play_traced(players, length, seed) == GOLDEN[(players, length, seed)]


def test_heuristic_games_replay_identically_and_play_every_move_type():
    recorded = {(g["agents"], g["players"], g["seed"]): g for g in load_golden_heuristic()}
    for agents, players, seed in HEURISTIC_GAMES:
        assert play_heuristic_traced(agents, players, seed) == recorded[(agents, players, seed)]
    played = {move.split("(")[0] for game in recorded.values() for move in game["moves"]}
    assert played == {t.__name__ for t in Move.__args__}
