"""Interest, loans, seizures and the Bank's auctions, with the rulebook's examples."""

from collections import Counter

import pytest

from harbor_sim.containers import Lots
from harbor_sim.decisions import ChooseAction, ChooseReshelving, ChooseSeizure
from harbor_sim.engine import IllegalMove, apply
from harbor_sim.engine.bank import pay_bank_cash
from harbor_sim.moves import (CashBid, ContainerBid, EndTurn, RaiseBankBid, RepayLoan, Reshelve,
                              Seize, StartBankAuction, TakeLoan)
from harbor_sim.state import Auction, LotKind
from harbor_sim.zones import purse

from .builders import G, R, W, Y, begin_turn, game, stock


def borrow(state, player, loans):
    state.players[player].loans = loans
    state.supply.loan_cards -= loans


def test_payments_start_at_lot_one_and_skip_auctioned_lots():
    s = game(4)
    s.bank.auctions.append(Auction(LotKind.CASH, 1, bidder=2))
    pay_bank_cash(s, purse(0), 3)
    assert s.bank.cash_lots == [1 + 2, 2, 3 + 1]
    assert s.players[0].cash == 20 - 3


def test_interest_example_page_17():
    s = game(4)
    s.bank.auctions.append(Auction(LotKind.CASH, 1, bidder=2, factory_bid=Counter({W: 1})))
    s.bank.auction_tokens = 0
    borrow(s, 1, 2)
    begin_turn(s, 1)
    assert s.players[1].cash == 18
    assert s.bank.cash_lots == [2, 2, 4]


def test_broke_player_takes_a_loan_to_pay_interest():
    s = game()
    borrow(s, 1, 1)
    s.players[1].cash = 0
    begin_turn(s, 1)
    assert s.players[1].loans == 2 and s.players[1].cash == 9


def test_default_seizes_island_first_then_ship():
    s = game()
    borrow(s, 1, 2)
    p = s.players[1]
    p.cash = 0
    stock(s, s.island[1], W)
    stock(s, p.ship.cargo, Y)
    bank_before = sum(s.bank.container_lots, Counter())
    begin_turn(s, 1)
    assert s.island[1].total() == 0 and p.ship.cargo.total() == 0
    assert sum(s.bank.container_lots, Counter()) - bank_before == Counter({W: 1, Y: 1})
    assert s.pending == ChooseAction(1)
    s.check_invariants()


def test_player_on_the_right_chooses_what_is_seized():
    s = game()
    borrow(s, 1, 2)
    s.players[1].cash = 0
    stock(s, s.island[1], W)
    stock(s, s.island[1], G)
    stock(s, s.island[1], R)
    begin_turn(s, 1)
    assert s.pending == ChooseSeizure(actor=0, victim=1, count=2)
    apply(s, Seize(((R, None), (G, None))))
    assert s.island[1] == Counter({W: 1})
    s.check_invariants()


def test_loan_limits():
    s = game()
    apply(s, TakeLoan())
    apply(s, TakeLoan())
    with pytest.raises(IllegalMove):
        apply(s, TakeLoan())
    apply(s, RepayLoan())
    assert s.players[0].loans == 1 and s.players[0].cash == 30


def test_container_bid_example_page_13():
    s = game(4, first=1)
    blue, purple = 1, 2
    district = s.players[blue].board.factory_district
    color = s.players[blue].board.factories[0]
    stock(s, district.lots[2], color)
    apply(s, StartBankAuction(2, ContainerBid(Lots.of({2: {color: 2}}), Lots())))
    assert district.reserve_tokens == 2
    apply(s, EndTurn())

    purple_board = s.players[purple].board
    purple_color = purple_board.factories[0]
    purple_board.factories.append(next(c for c in (W, G, R, Y) if c not in purple_board.factories))
    stock(s, purple_board.factory_district.lots[2], purple_color, 2)
    apply(s, RaiseBankBid(ContainerBid(Lots.of({2: {purple_color: 3}}), Lots())))
    assert isinstance(s.pending, ChooseReshelving) and s.pending.actor == blue
    assert district.reserve_tokens == 0
    apply(s, Reshelve(Lots.of({1: {color: 2}}), Lots()))
    assert district.lots[1] == Counter({color: 2})
    assert s.pending == ChooseAction(purple)
    s.check_invariants()


def test_outbid_must_exceed_the_current_bid():
    s = game(4)
    apply(s, StartBankAuction(0, CashBid(3)))
    apply(s, EndTurn())
    with pytest.raises(IllegalMove):
        apply(s, RaiseBankBid(CashBid(3)))
    apply(s, RaiseBankBid(CashBid(4)))
    assert s.players[0].cash == 20 and s.players[1].cash == 16


def test_only_one_auction_at_a_time_with_four_players():
    s = game(4)
    apply(s, StartBankAuction(0, CashBid(1)))
    apply(s, EndTurn())
    color = s.players[1].board.factories[0]
    with pytest.raises(IllegalMove):
        apply(s, StartBankAuction(0, ContainerBid(Lots.of({2: {color: 1}}), Lots())))


def test_winning_a_container_auction_at_the_start_of_the_turn():
    s = game(3)
    won = s.bank.container_lots[0].copy()
    apply(s, StartBankAuction(0, CashBid(4)))
    apply(s, EndTurn())
    apply(s, EndTurn())
    apply(s, EndTurn())
    assert s.current == 0
    assert s.bank.holding[0] == won
    assert s.bank.container_lots[0].total() == 0
    assert s.bank.cash_lots == [1 + 2, 2 + 1, 3 + 1]
    assert s.players[0].cash == 16 and s.turn_state.won_bank_auction
    with pytest.raises(IllegalMove):
        apply(s, StartBankAuction(1, CashBid(1)))
    s.check_invariants()
