import random

import numpy as np
import pytest

from harbor_sim.agents import PARAM_GROUPS, HeuristicAgent, HeuristicParams, RandomAgent
from harbor_sim.agents.heuristic import BOUNDS
from harbor_sim.engine import apply, winners
from harbor_sim.movegen import SimplePricing, legal_moves
from harbor_sim.play import play_game
from harbor_sim.state import setup_game
from harbor_sim.view import observe


def test_params_round_trip_through_a_vector():
    params = HeuristicParams()
    vector = params.to_vector()
    assert vector.shape == (len(HeuristicParams.names()),)
    assert HeuristicParams.from_vector(vector) == params


def test_defaults_lie_within_bounds_and_out_of_bounds_values_are_clipped():
    low, high = HeuristicParams.bounds()
    assert np.all(low <= HeuristicParams().to_vector()) and np.all(HeuristicParams().to_vector() <= high)
    clipped = HeuristicParams.from_vector(high + 100)
    assert np.allclose(clipped.to_vector(), high)


def test_groups_cover_every_parameter_once():
    grouped = [name for names in PARAM_GROUPS.values() for name in names]
    assert sorted(grouped) == sorted(HeuristicParams.names()) == sorted(BOUNDS)


def test_with_group_resets_only_that_group():
    low, _ = HeuristicParams.bounds()
    changed = HeuristicParams.from_vector(low)
    reset = changed.with_group("bidding", HeuristicParams())
    for group, names in PARAM_GROUPS.items():
        for name in names:
            expected = HeuristicParams() if group == "bidding" else changed
            assert getattr(reset, name) == getattr(expected, name)


class Checked:
    """Wraps an agent and checks every choice is one of the moves offered."""

    def __init__(self, agent, offer_own_pricing=True):
        self.agent = agent
        if offer_own_pricing:
            self.pricing = agent.pricing
        self.choices = 0

    def choose(self, view, moves):
        before = repr(view)
        move = self.agent.choose(view, moves)
        assert move in moves
        assert repr(view) == before, "the agent changed its view"
        self.choices += 1
        return move


@pytest.mark.parametrize("players", [3, 4, 5])
@pytest.mark.parametrize("own_pricing", [True, False])
def test_agent_only_plays_offered_legal_moves(players, own_pricing):
    agents = [Checked(HeuristicAgent(seed=i), own_pricing) if i % 2 == 0 else RandomAgent(i)
              for i in range(players)]
    record = play_game(agents, seed=players, max_turns=60)
    assert sum(a.choices for a in agents if isinstance(a, Checked)) > 50
    assert record.moves > 0


def test_agent_decides_the_same_whatever_the_hidden_cards():
    """Opponents' cards are hidden, so giving them different cards must not change any choice."""
    state = setup_game(4, seed=3)
    agents = [HeuristicAgent(seed=i) for i in range(4)]
    checked = 0
    while not state.game_over and state.turn <= 80:
        actor = state.pending.actor
        moves = legal_moves(state, agents[actor].pricing)
        if state.turn % 3 == 0 and len(moves) > 1:
            swapped = state.clone()
            others = swapped.opponents(actor)
            cards = [swapped.players[o].scoring_card for o in others]
            for seat, card in zip(others, cards[1:] + cards[:1]):
                swapped.players[seat].scoring_card = card
            seed = random.Random(state.turn).random()
            first = HeuristicAgent(seed=seed).choose(observe(state, actor), moves)
            second = HeuristicAgent(seed=seed).choose(observe(swapped, actor), moves)
            assert first == second
            checked += 1
        apply(state, agents[actor].choose(observe(state, actor), moves))
    assert checked > 20


def test_heuristic_games_finish_and_beat_random_play():
    for seed in range(3):
        agents = [HeuristicAgent(seed=seed)] + [RandomAgent(seed * 10 + i) for i in range(1, 3)]
        record = play_game(agents, seed=seed, max_turns=400)
        assert record.finished
        assert winners(record.scores) == [0]


def test_heuristic_self_play_finishes():
    record = play_game([HeuristicAgent(seed=i) for i in range(4)], seed=11, max_turns=400)
    assert record.finished


def test_heuristic_answers_simple_pricing_offers_too():
    state = setup_game(3, seed=5)
    agent = HeuristicAgent(seed=0)
    moves = legal_moves(state, SimplePricing())
    assert agent.choose(observe(state, state.pending.actor), moves) in moves
