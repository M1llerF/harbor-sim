import pytest

from harbor_sim.moves import Move
from harbor_sim.tests.golden import (HEURISTIC_GAMES, golden_games, load_golden, load_golden_heuristic,
                                     play_heuristic_traced, play_traced)

GOLDEN = {(g["players"], g["length"], g["seed"]): g for g in load_golden()}
HEURISTIC_GOLDEN = {(g["agents"], g["players"], g["seed"]): g for g in load_golden_heuristic()}


def test_golden_covers_every_game():
    assert sorted(GOLDEN) == sorted(golden_games())


@pytest.mark.parametrize("use_step", (False, True), ids=("apply", "step"))
@pytest.mark.parametrize("players,length,seed", golden_games())
def test_seeded_game_replays_identically(players, length, seed, use_step):
    expected = GOLDEN[(players, length, seed)]
    actual = play_traced(players, length, seed, use_step=use_step)
    assert actual["moves"] == expected["moves"]
    assert actual["legal_moves_sha256"] == expected["legal_moves_sha256"]
    assert actual["scores"] == expected["scores"]
    assert actual["finished"] == expected["finished"]
    assert actual["final_state_sha256"] == expected["final_state_sha256"]


def test_heuristic_golden_covers_every_move_type():
    assert sorted(HEURISTIC_GOLDEN) == sorted(HEURISTIC_GAMES)
    played = {move.split("(")[0] for game in HEURISTIC_GOLDEN.values() for move in game["moves"]}
    assert played == {t.__name__ for t in Move.__args__}


@pytest.mark.parametrize("agents,players,seed", HEURISTIC_GAMES)
def test_heuristic_game_replays_identically(agents, players, seed):
    assert play_heuristic_traced(agents, players, seed) == HEURISTIC_GOLDEN[(agents, players, seed)]
