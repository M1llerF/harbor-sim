import pytest

from harbor_sim.tests.golden import golden_games, load_golden, play_traced

GOLDEN = {(g["players"], g["length"], g["seed"]): g for g in load_golden()}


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
