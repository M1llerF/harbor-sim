from collections import Counter

import pytest

from harbor_sim import components as C
from harbor_sim.state import Location, setup_game


@pytest.mark.parametrize("n", C.SUPPORTED_PLAYER_COUNTS)
@pytest.mark.parametrize("length", tuple(C.CONTAINERS_PER_COLOR))
def test_setup_matches_rulebook(n, length):
    s = setup_game(n, length, seed=1)
    per_color = C.CONTAINERS_PER_COLOR[length][n]

    # Supply: per_color each, minus 3 bank containers and 1 per player.
    assert sum(s.supply.containers.values()) == 5 * per_color - 3 - n
    assert s.supply.warehouses == C.WAREHOUSE_SUPPLY[n] - n
    assert sum(s.supply.factories.values()) == 5 * C.FACTORIES_PER_COLOR[n] - n

    # Bank: 2 + 1 + 0 containers of 3 different colours, $1/$2/$3.
    sizes = [sum(lot.values()) for lot in s.bank.container_lots]
    assert sizes == [2, 1, 0]
    bank_colors = sum(s.bank.container_lots, Counter())
    assert len(bank_colors) == 3 and max(bank_colors.values()) == 1
    assert s.bank.cash_lots == [1, 2, 3]
    assert s.bank.auction_tokens == C.AUCTION_TOKENS[n]

    factory_colors = [p.board.factories[0] for p in s.players]
    assert len(set(factory_colors)) == n
    assert len({p.scoring_card for p in s.players}) == n
    for p in s.players:
        b = p.board
        assert p.cash == 20 and p.bluff_cards == 2 and p.loans == 0
        assert b.warehouses == 1 and b.harbor_limit == 1 and b.factory_limit == 2
        assert b.next_factory_cost == 6 and b.next_warehouse_cost == 4
        assert b.factory_district.lots[2] == Counter({b.factories[0]: 1})
        assert p.ship.location is Location.OCEAN


def test_scoring_cards_are_latin_square():
    # Every colour appears once per card and once per row across the 5 cards.
    for card in C.SCORING_CARDS:
        assert sorted(card) == sorted(C.COLORS)
    for row in range(5):
        assert len({card[row] for card in C.SCORING_CARDS}) == 5


def test_rulebook_example_cards_present():
    W, G, R, B, Y = (C.Color.WHITE, C.Color.GREEN, C.Color.RED, C.Color.BLUE, C.Color.YELLOW)
    for card in [(W, G, R, B, Y), (G, R, B, Y, W), (B, Y, W, G, R)]:
        assert card in C.SCORING_CARDS


def test_invariants_catch_lost_container():
    s = setup_game(4, seed=0)
    s.supply.containers[C.Color.RED] -= 1
    with pytest.raises(AssertionError):
        s.check_invariants()


def test_clone_is_independent():
    s = setup_game(3, seed=0)
    t = s.clone()
    t.players[0].cash = 0
    t.bank.container_lots[0].clear()
    assert s.players[0].cash == 20
    assert sum(s.bank.container_lots[0].values()) == 2


def test_seed_is_deterministic():
    a, b = setup_game(5, seed=42), setup_game(5, seed=42)
    assert [p.scoring_card for p in a.players] == [p.scoring_card for p in b.players]
    assert a.bank.container_lots == b.bank.container_lots


def test_seats_can_take_any_company_colours_without_changing_the_deal():
    from harbor_sim.components import PlayerColor as P
    plain = setup_game(4, seed=11)
    coloured = setup_game(4, seed=11, colors=(P.BLACK, P.ORANGE, P.PURPLE, P.TEAL))
    assert [p.color for p in coloured.players] == [P.BLACK, P.ORANGE, P.PURPLE, P.TEAL]
    for a, b in zip(plain.players, coloured.players):
        assert (a.scoring_card, a.board.factories, a.cash) == (b.scoring_card, b.board.factories, b.cash)
    assert plain.first_player == coloured.first_player
    with pytest.raises(ValueError):
        setup_game(3, seed=1, colors=(P.BLACK, P.BLACK, P.TEAL))
