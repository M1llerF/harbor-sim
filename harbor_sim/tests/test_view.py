import random

import pytest

from harbor_sim import components as C
from harbor_sim.agents import RandomAgent
from harbor_sim.decisions import ChooseBid, ChooseDeliveryOutcome, ChooseRunoffBid
from harbor_sim.engine import apply, step
from harbor_sim.movegen import legal_moves
from harbor_sim.moves import Bid
from harbor_sim.play import play_game
from harbor_sim.state import GameState, setup_game
from harbor_sim.view import HIDDEN_CARD, PlayerView, determinize, observe

from .builders import delivering_game

BID_DECISIONS = (ChooseBid, ChooseRunoffBid)


def sampled_states() -> list[GameState]:
    """Every state with a delivery under way, and every fifth other state, from seeded random games."""
    states = []
    for players in (3, 4, 5):
        for seed in range(4):
            state = setup_game(players, seed=seed)
            agents = [RandomAgent(seed * 10 + i) for i in range(players)]
            moves = 0
            while not state.game_over and state.turn <= 300:
                if state.delivery is not None or moves % 5 == 0:
                    states.append(state.clone())
                actor = state.pending.actor
                apply(state, agents[actor].choose(observe(state, actor), legal_moves(state)))
                moves += 1
            states.append(state)
    return states


SAMPLES = sampled_states()
ROUND_STARTS = [s for s in SAMPLES if isinstance(s.pending, BID_DECISIONS) and not s.delivery.sealed]


def with_hidden_cards(state: GameState, viewer: int) -> GameState:
    hidden = state.clone()
    for player in hidden.players:
        if player.index != viewer:
            player.scoring_card = HIDDEN_CARD
    return hidden


def test_samples_cover_sealed_bids():
    sealed = [s.delivery.sealed for s in SAMPLES if s.delivery is not None]
    assert any(len(bids) >= 2 for bids in sealed)
    assert any(bid.loans > 0 for bids in sealed for bid in bids.values())
    assert any(s.delivery.runoff and s.delivery.sealed for s in SAMPLES if s.delivery is not None)


def test_view_hides_every_opponent_card_and_keeps_the_viewers():
    for state in SAMPLES[::3]:
        for viewer in range(state.num_players):
            view = observe(state, viewer)
            assert view.scoring_card == state.players[viewer].scoring_card
            assert all(p.scoring_card == HIDDEN_CARD for p in view.state.players if p.index != viewer)


def test_opponent_cards_do_not_change_the_view():
    rng = random.Random(1)
    for state in SAMPLES[::3]:
        for viewer in range(state.num_players):
            other = state.clone()
            view = observe(state, viewer)
            for seat, card in zip(other.opponents(viewer), rng.sample(view.unseen_cards(), state.num_players - 1)):
                other.players[seat].scoring_card = card
            assert repr(observe(other, viewer)) == repr(view)


def play_round(start: GameState, viewer: int, viewer_bid: Bid, rng: random.Random) -> list[GameState]:
    """Plays one sealed bidding round with random opponent bids and returns the state before each bid."""
    state, before_each_bid = start.clone(), []
    while type(state.pending) is type(start.pending):
        before_each_bid.append(state.clone())
        move = viewer_bid if state.pending.actor == viewer else rng.choice(legal_moves(state))
        apply(state, move)
    return before_each_bid


def test_sealed_bids_do_not_change_the_view():
    """Two rounds that differ only in opponents' bids must look identical until the bids are revealed."""
    rng = random.Random(2)
    compared_hidden_loans = False
    for start in ROUND_STARTS:
        for viewer in range(start.num_players):
            viewer_bid = Bid(rng.randint(0, start.players[viewer].cash))
            first = play_round(start, viewer, viewer_bid, rng)
            second = play_round(start, viewer, viewer_bid, rng)
            for a, b in zip(first, second, strict=True):
                assert repr(observe(a, viewer)) == repr(observe(b, viewer))
                compared_hidden_loans |= any(bid.loans for seat, bid in a.delivery.sealed.items() if seat != viewer)
    assert compared_hidden_loans


def test_without_a_delivery_only_opponent_cards_are_hidden():
    for state in SAMPLES[::3]:
        if state.delivery is None:
            for viewer in range(state.num_players):
                view = observe(state, viewer)
                assert view.state == with_hidden_cards(state, viewer)
                assert view.sealed_bidders == ()


def test_a_sealed_bid_paid_with_a_loan_is_withdrawn():
    s = delivering_game()
    apply(s, Bid(25, loans=1))
    view = observe(s, 2)
    assert view.sealed_bidders == (1,)
    assert view.pending == ChooseBid(2)
    bidder = view.state.players[1]
    assert (bidder.cash, bidder.loans, view.state.supply.loan_cards) == (20, 0, C.LOAN_CARDS)
    assert view.state.delivery.bids == {1: 0, 2: 0}
    assert view.state.delivery.waiting == [2, 1]
    assert observe(s, 1).state == with_hidden_cards(s, 1)
    assert observe(s, 0).state.players[1].cash == 20


def test_a_runoff_shows_the_tie_but_not_the_runoff_bids():
    s = delivering_game()
    for amount in (4, 4, 3):
        apply(s, Bid(amount))
    assert s.pending == ChooseRunoffBid(2)
    view = observe(s, 2)
    assert view.state.delivery.bids == {1: 4, 2: 4}
    assert view.state.players[1].cash == 16
    assert view.sealed_bidders == (1,)
    apply(s, Bid(1))
    assert s.pending == ChooseDeliveryOutcome(0, (1,))
    assert observe(s, 0).state == with_hidden_cards(s, 0)


def test_determinized_states_are_valid_and_offer_the_same_moves():
    rng = random.Random(3)
    for state in SAMPLES:
        if state.game_over:
            continue
        viewer = state.pending.actor
        view = observe(state, viewer)
        world = determinize(view, rng)
        world.check_invariants()
        cards = [p.scoring_card for p in world.players]
        assert cards[viewer] == state.players[viewer].scoring_card
        assert len(set(cards)) == len(cards) and set(cards) <= set(C.SCORING_CARDS)
        moves = legal_moves(state)
        assert legal_moves(world) == moves
        assert legal_moves(view.state) == moves
        step(world, rng.choice(moves)).check_invariants()


def test_determinize_samples_every_unseen_card():
    state = setup_game(3, seed=0)
    view = observe(state, 0)
    rng = random.Random(4)
    seen = {determinize(view, rng).players[1].scoring_card for _ in range(200)}
    assert seen == set(view.unseen_cards())


def test_changing_a_view_leaves_the_game_alone():
    state = next(s for s in SAMPLES if s.delivery is not None and s.delivery.sealed)
    before = repr(state)
    view = observe(state, state.pending.actor)
    view.me.cash += 100
    view.state.delivery.bids.clear()
    determinize(view, random.Random(5)).players[0].cash += 100
    assert repr(state) == before


class SpyAgent(RandomAgent):
    def __init__(self, seed: int, seen: list):
        super().__init__(seed)
        self.seen = seen

    def choose(self, view, moves):
        self.seen.append(view)
        return super().choose(view, moves)


@pytest.mark.parametrize("players", (3, 5))
def test_play_game_gives_agents_only_their_own_view(players):
    seen: list = []
    play_game([SpyAgent(i, seen) for i in range(players)], seed=players, max_turns=60)
    assert seen
    for view in seen:
        assert type(view) is PlayerView
        assert view.pending.actor == view.viewer
        assert all(p.scoring_card == HIDDEN_CARD for p in view.state.players if p.index != view.viewer)
