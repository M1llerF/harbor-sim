"""The heuristic bot plays legally, without hidden cards, and beats random play."""

import random

import pytest

from harbor_sim.agents import HeuristicAgent, RandomAgent
from harbor_sim.engine import apply, winners
from harbor_sim.movegen import legal_moves
from harbor_sim.play import play_game
from harbor_sim.state import setup_game
from harbor_sim.view import observe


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


@pytest.mark.parametrize("players,own_pricing", [(3, True), (4, False), (5, True)])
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
