"""Deliveries to Container Island: sealed bids, the runoff, the sale and the buy out."""

from collections import Counter

import pytest

from harbor_sim.decisions import ChooseBid, ChooseDeliveryOutcome, ChooseRunoffBid
from harbor_sim.engine import IllegalMove, apply
from harbor_sim.moves import AcceptBid, Bid, BuyOut, Sail
from harbor_sim.state import Location

from .builders import R, W, delivering_game, game


def test_bids_are_asked_clockwise_from_the_deliverer():
    s = delivering_game()
    assert s.pending == ChooseBid(1)
    apply(s, Bid(3))
    assert s.pending == ChooseBid(2)


def test_accepting_pays_double_and_delivers_to_the_winner():
    s = delivering_game()
    apply(s, Bid(3))
    apply(s, Bid(5))
    assert s.pending == ChooseDeliveryOutcome(0, (2,))
    apply(s, AcceptBid(2))
    assert s.players[0].cash == 30
    assert s.players[1].cash == 20 and s.players[2].cash == 15
    assert s.island[2] == Counter({W: 2, R: 1})
    assert s.current == 1
    s.check_invariants()


def test_tie_goes_to_a_runoff():
    s = delivering_game()
    apply(s, Bid(4))
    apply(s, Bid(4))
    assert s.pending == ChooseRunoffBid(1)
    apply(s, Bid(1))
    apply(s, Bid(2))
    assert s.pending == ChooseDeliveryOutcome(0, (2,))
    with pytest.raises(IllegalMove):
        apply(s, AcceptBid(1))


def test_tie_after_runoff_lets_the_deliverer_choose():
    s = delivering_game()
    for amount in (4, 4, 1, 1):
        apply(s, Bid(amount))
    assert s.pending == ChooseDeliveryOutcome(0, (1, 2))
    apply(s, AcceptBid(1))
    assert s.island[1].total() == 3
    assert s.players[0].cash == 30 and s.players[2].cash == 20


def test_buy_out_pays_the_bank_and_keeps_the_containers():
    s = delivering_game()
    apply(s, Bid(2))
    apply(s, Bid(5))
    apply(s, BuyOut())
    assert s.players[0].cash == 15
    assert s.players[1].cash == 20 and s.players[2].cash == 20
    assert s.bank.cash_lots == [1 + 2, 2 + 2, 3 + 1]
    assert s.island[0].total() == 3


def test_bidder_may_borrow_to_bid():
    s = delivering_game()
    apply(s, Bid(25, loans=1))
    assert s.players[1].loans == 1 and s.players[1].cash == 5
    with pytest.raises(IllegalMove):
        apply(s, Bid(21))


def test_cannot_deliver_an_empty_ship():
    s = game(3)
    with pytest.raises(IllegalMove):
        apply(s, Sail(Location.CONTAINER_ISLAND))
