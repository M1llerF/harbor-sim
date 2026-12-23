"""The house bot: legal play in the arena, faithful tracking of public history, no use of hidden cards."""

import ctypes as ct
import random
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from harbor_sim import components as C
from harbor_sim.agents import HeuristicAgent, HeuristicParams
from harbor_sim.ai import bot as house, bridge
from harbor_sim.ai.lab import pointer
from harbor_sim.arena.referee import BotSpec, Confinement, TimeControl, run_match
from harbor_sim.engine import step
from harbor_sim.engine.scoring import island_value
from harbor_sim.movegen import legal_moves
from harbor_sim.state import setup_game
from harbor_sim.view import observe

BOTS = Path(house.__file__).resolve().parents[1] / "arena" / "bots"
QUICK = {"sims": 60}


@pytest.mark.parametrize("players", [3, 4, 5])
def test_plays_whole_games_legally_and_tracks_history(players, monkeypatch):
    made = []
    start = house.HouseBot.__init__
    monkeypatch.setattr(house.HouseBot, "__init__", lambda self, *a: (start(self, *a), made.append(self))[0])
    specs = [BotSpec("house", BOTS / "house", QUICK)] * 2 + \
            [BotSpec("x", BOTS / "baseline", {"style": s}) for s in ("evolved4p", "unpredictable", "random")]
    for seed in (5, 6):
        result = run_match(specs[:players], seed, confinement=Confinement(local=True),
                           time_control=TimeControl(decision_limit=5, bank_seconds=500), max_turns=150)
        assert [s.strikes for s in result.seats[:2]] == [0, 0], result.seats[0].errors
    assert len(made) == 4
    assert all(b.fallbacks == 0 and b.replay.resyncs == 0 for b in made), [b.last for b in made]


def test_hidden_cards_cannot_change_the_move():
    lib = bridge.load()
    population = house.load_model(4)
    config = np.array([0.0, 200, *list(vars(house.SearchSettings()).values())[2:], 0, 0, 0], dtype=np.float64)
    for seed in range(6):
        state = bridge.to_native(setup_game(4, seed=seed))
        me = state.actor
        moves = set()
        rng = random.Random(seed)
        others = [c for c in range(5) if c != state.p[me].card]
        for _ in range(3):
            for i, card in zip([i for i in range(4) if i != me], rng.sample(others, 3)):
                state.p[i].card = card
            rivals = ct.create_string_buffer(lib.house_rivals_size())
            memory = ct.create_string_buffer(lib.house_memory_size())
            lib.house_rivals_init(ct.byref(state), me, len(population), rivals)
            lib.house_memory_init(memory)
            best, report = bridge.NMove(), np.zeros(4)
            lib.house_search(ct.byref(state), rivals, memory, pointer(population), len(population), pointer(config),
                             ct.c_uint64(seed), ct.byref(best), pointer(report), 0, None, None)
            moves.add((bytes(best), report[1]))
        assert len(moves) == 1


def test_belief_deals_every_hidden_card_evenly_at_the_start():
    lib = bridge.load()
    state = bridge.to_native(setup_game(5, seed=2))
    rivals = ct.create_string_buffer(lib.house_rivals_size())
    lib.house_rivals_init(ct.byref(state), 1, 4, rivals)
    out = np.zeros((5, 5), dtype=np.float32)
    lib.house_rivals_read(rivals, pointer(out), None)
    mine = state.p[1].card
    assert np.isclose(out[1, mine], 1)
    assert np.allclose(np.delete(np.delete(out, 1, 0), mine, 1), 0.25) and np.allclose(out[[0, 2, 3, 4], mine], 0)


def test_island_values_match_the_engine():
    lib = bridge.load()
    rng = random.Random(1)
    state = bridge.to_native(setup_game(3, seed=1))
    out = (ct.c_int * 10)()
    for _ in range(3000):
        counts = [rng.choice((0, 0, 1, 1, 2, 3, 4, 9, 11)) for _ in range(5)]
        card = rng.randrange(5)
        player = state.p[0]
        player.card, player.cash, player.cargo, player.hold = card, 0, (0,) * 5, (0,) * 5
        for i, n in enumerate(counts):
            player.island[i] = n
        lib.house_scores(ct.byref(state), out)
        expected = island_value(C.SCORING_CARDS[card], Counter(dict(zip(C.COLORS, counts))))
        assert out[0] == expected, (card, counts)


@pytest.mark.parametrize("players", (3, 4, 5))
def test_opening_position_is_rebuilt_exactly(players):
    for seed in range(12):
        state = setup_game(players, seed=seed)
        start = bridge.to_native(state)
        first, agent = state.current, HeuristicAgent(HeuristicParams(), seed)
        me = (first + players - 1) % players
        while state.pending.actor != me:
            state = step(state, agent.choose(observe(state, state.pending.actor), legal_moves(state)))
        rebuilt = bridge.opening_state(observe(state, me).state, first)
        for i in range(players):
            if i != me:
                start.p[i].card = 0
        assert bytes(rebuilt) == bytes(start)
