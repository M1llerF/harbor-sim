"""What the containers on the island are worth, and the final score."""

from collections import Counter

from harbor_sim.engine.scoring import final_scores, island_value, winners

from .builders import B, G, R, W, Y, game, stock

ORANGE_CARD = (W, G, R, B, Y)
PURPLE_CARD = (G, R, B, Y, W)
BLUE_CARD = (B, Y, W, G, R)


def test_tie_discards_the_cheaper_colour():
    assert island_value(ORANGE_CARD, Counter({W: 4, B: 4, R: 1})) == 46


def test_two_value_colour_needs_every_colour_for_ten():
    assert island_value(PURPLE_CARD, Counter({G: 2, R: 1})) == 5
    assert island_value(BLUE_CARD, Counter({W: 2, B: 1, Y: 1, G: 1, R: 1})) == 26


def test_tied_two_value_colour_must_be_discarded():
    assert island_value(BLUE_CARD, Counter({W: 1, B: 1, Y: 1, G: 1, R: 1})) == 10 + 6 + 4 + 2


def test_final_scoring_example_page_19():
    s = game(3)
    orange, purple, blue = s.players
    orange.scoring_card, purple.scoring_card, blue.scoring_card = ORANGE_CARD, PURPLE_CARD, BLUE_CARD
    orange.cash, orange.loans = 8, 1
    for color, n in {W: 4, B: 4, R: 1}.items():
        stock(s, s.island[0], color, n)
    stock(s, orange.ship.cargo, Y, 4)

    purple.cash = 51
    stock(s, s.island[1], G, 2)
    stock(s, s.island[1], R)
    stock(s, purple.board.harbor_district.lots[3], Y, 3)

    blue.cash = 36
    for color, n in {W: 2, B: 1, Y: 1, G: 1, R: 1}.items():
        stock(s, s.island[2], color, n)
    stock(s, s.bank.holding[2], G, 3)

    scores = final_scores(s)
    assert [(sc.cash, sc.island, sc.leftovers, sc.loans) for sc in scores] == [
        (8, 46, 12, 11), (51, 5, 6, 0), (36, 26, 9, 0)]
    assert [sc.total for sc in scores] == [55, 62, 71]
    assert winners(scores) == [2]


def test_a_tie_goes_to_more_containers_in_the_factory_stores_and_then_is_shared():
    s = game(3)
    for player, goods in zip(s.players, (1, 2, 2)):
        player.board.factory_district.lots = {price: Counter() for price in (1, 2, 3, 4)}
        stock(s, player.board.factory_district.lots[2], B, goods)
    scores = final_scores(s)
    assert len({score.total for score in scores}) == 1 and winners(scores) == [1, 2]
