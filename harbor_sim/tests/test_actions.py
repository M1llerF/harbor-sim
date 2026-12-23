"""The actions of a turn, legal and illegal, and how turns and the game end."""

from collections import Counter

import pytest

from harbor_sim.containers import Lots
from harbor_sim.engine import IllegalMove, apply
from harbor_sim.engine.actions import production_size
from harbor_sim.moves import (BuildFactory, BuildWarehouse, EndTurn, FactoryPurchase, HarborPurchase,
                              Produce, Reprice, Sail)
from harbor_sim.state import Location, Side

from .builders import B, G, R, W, Y, game, stock


def own_color(state, player):
    return state.players[player].board.factories[0]


def test_build_factory_and_warehouse_pay_the_track_cost():
    s = game()
    p = s.players[0]
    new_color = next(c for c in (W, G, R, B, Y) if c not in p.board.factories)
    apply(s, BuildFactory(new_color))
    apply(s, BuildWarehouse())
    assert p.cash == 20 - 6 - 4
    assert p.board.factory_limit == 4 and p.board.harbor_limit == 2
    assert p.board.next_factory_cost == 9 and p.board.next_warehouse_cost == 5


def test_cannot_build_a_second_factory_of_the_same_colour():
    s = game()
    with pytest.raises(IllegalMove):
        apply(s, BuildFactory(own_color(s, 0)))


def test_produce_pays_the_player_on_the_right_and_fills_storage():
    s = game()
    color = own_color(s, 0)
    apply(s, Produce(Lots.of({2: {color: 1}, 4: {color: 1}})))
    assert s.players[0].cash == 19
    assert s.players[2].cash == 21
    assert s.players[0].board.factory_district.contents() == Counter({color: 2})
    s.check_invariants()


def test_produce_is_once_per_turn():
    s = game()
    color = own_color(s, 0)
    apply(s, Produce(Lots.of({2: {color: 2}})))
    with pytest.raises(IllegalMove):
        apply(s, Produce(Lots.of({2: {color: 2}})))


def test_must_produce_as_many_as_possible():
    s = game()
    with pytest.raises(IllegalMove):
        apply(s, Produce(Lots.of({2: {own_color(s, 0): 1}})))


def test_reserve_tokens_count_toward_storage():
    s = game()
    board = s.players[0].board
    board.factories += [c for c in (W, G, R, B, Y) if c not in board.factories][:2]
    district = board.factory_district
    for color in board.factories[1:]:
        stock(s, district.lots[1], color)
    stock(s, district.lots[3], board.factories[0])
    district.reserve_tokens = 1
    assert district.stored() == 4 and board.factory_limit == 6
    assert production_size(s, s.players[0]) == 1


def test_factory_purchase_moves_containers_to_the_harbor():
    s = game()
    seller_color = own_color(s, 1)
    apply(s, FactoryPurchase(1, Lots.of({2: {seller_color: 1}}), Lots.of({5: {seller_color: 1}})))
    assert s.players[0].cash == 18 and s.players[1].cash == 22
    assert s.players[0].board.harbor_district.lots[5] == Counter({seller_color: 1})
    s.check_invariants()


def test_factory_purchase_respects_harbor_limit():
    s = game()
    stock(s, s.players[1].board.factory_district.lots[2], own_color(s, 1))
    with pytest.raises(IllegalMove):
        apply(s, FactoryPurchase(1, Lots.of({2: {own_color(s, 1): 2}}), Lots.of({5: {own_color(s, 1): 2}})))


def test_sail_to_harbor_with_free_purchase():
    s = game()
    stock(s, s.players[1].board.harbor_district.lots[4], R)
    apply(s, Sail(Location.HARBOR, 1, HarborPurchase(Lots.of({4: {R: 1}}))))
    p = s.players[0]
    assert p.ship.location is Location.HARBOR and p.ship.harbor_owner == 1
    assert p.ship.cargo == Counter({R: 1}) and p.cash == 16
    assert s.turn_state.actions_used == 1


def test_cannot_sail_into_own_harbor():
    s = game()
    with pytest.raises(IllegalMove):
        apply(s, Sail(Location.HARBOR, 0))


def test_docked_ship_can_only_return_to_the_ocean():
    s = game()
    apply(s, Sail(Location.BANK))
    with pytest.raises(IllegalMove):
        apply(s, Sail(Location.HARBOR, 1))
    apply(s, Sail(Location.OCEAN))
    assert s.current == 1


def test_reprice_must_keep_the_same_containers():
    s = game()
    color = own_color(s, 0)
    apply(s, Reprice(Side.FACTORY, Lots.of({4: {color: 1}})))
    assert s.players[0].board.factory_district.lots[4] == Counter({color: 1})
    with pytest.raises(IllegalMove):
        apply(s, Reprice(Side.FACTORY, Lots.of({4: {color: 2}})))


def test_illegal_move_leaves_state_untouched():
    s = game()
    before = s.clone()
    with pytest.raises(IllegalMove):
        apply(s, FactoryPurchase(1, Lots.of({2: {own_color(s, 1): 1}}), Lots.of({9: {own_color(s, 1): 1}})))
    assert s == before


def test_turn_passes_after_two_actions_or_end_turn():
    s = game()
    apply(s, BuildWarehouse())
    apply(s, EndTurn())
    assert s.current == 1
    apply(s, Sail(Location.BANK))
    apply(s, Sail(Location.OCEAN))
    assert s.current == 2


def end_game_setup():
    s = game()
    board = s.players[0].board
    second = next(c for c in (W, G, R, B, Y) if c not in board.factories)
    board.factories.append(second)
    for color in board.factories:
        s.container_total[color] -= s.supply.containers[color] - 1
        s.supply.containers[color] = 1
    first = board.factories[0]
    return s, Produce(Lots.of({2: {first: 2}, 3: {second: 1}}))


def test_game_ends_after_the_turn_that_empties_two_colours():
    from harbor_sim.moves import CashBid, StartBankAuction
    s, produce = end_game_setup()
    apply(s, produce)
    assert s.end_triggered and not s.game_over
    with pytest.raises(IllegalMove):
        apply(s, StartBankAuction(0, CashBid(1)))
    apply(s, EndTurn())
    assert s.game_over and s.pending is None
    s.check_invariants()


def test_cannot_trigger_the_end_after_calling_the_bank():
    from harbor_sim.moves import CashBid, StartBankAuction
    s, produce = end_game_setup()
    apply(s, StartBankAuction(0, CashBid(1)))
    with pytest.raises(IllegalMove):
        apply(s, produce)
