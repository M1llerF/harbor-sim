"""What may be said at the table, and who kept their word."""

import pytest

from harbor_sim.components import Color
from harbor_sim.containers import Lots
from harbor_sim.engine import apply_events
from harbor_sim.interact.own_offer import OwnOffer
from harbor_sim.moves import EndTurn, FactoryPurchase, Reprice
from harbor_sim.parley import BROKEN, KEPT, LAPSED, Act, Deed, Message, Pact, Parley, Term, from_json, to_json
from harbor_sim.state import Side

from .builders import game, stock

OFFER = Message(0, Act.OFFER, 1, ask=Term(Deed.SELL, Color.RED, Side.FACTORY, 2), give=Term(Deed.BUY, Color.RED, price=2, seat=1))


def test_the_table_is_never_flooded_and_an_offer_is_answered_once():
    state, talk = game(3), Parley(3)
    offer = talk.say(OFFER, state)
    assert talk.refusal(OFFER, state) and talk.open(state) == [offer]
    assert talk.refusal(Message(2, Act.ACCEPT, 0, about=offer.number), state)           # not theirs to answer
    assert talk.refusal(Message(1, Act.ACCEPT, 0, ask=OFFER.ask, about=offer.number), state)    # a yes adds nothing
    counter = talk.say(Message(1, Act.OFFER, 0, ask=Term(Deed.BUY, Color.RED, price=3, seat=1), about=offer.number), state)
    talk.say(Message(0, Act.DECLINE, 1, about=counter.number), state)
    assert not talk.open(state) and len(talk.since(2)) == 3 and not talk.since(2)
    with pytest.raises(ValueError):
        talk.say(Message(0, Act.CLAIM, give=Term(Deed.LOVES)), state)                   # loves what?
    assert from_json(0, to_json(OFFER)) == OFFER
    for junk in ("", [], {}, False, 0):
        with pytest.raises(ValueError):
            from_json(0, {**to_json(OFFER), "ask": ["make", junk, None, None, None, 1]})
        with pytest.raises(ValueError):
            from_json(0, {**to_json(OFFER), "ask": ["sell", "red", junk, 2, None, 1]})


@pytest.mark.parametrize("kept", [True, False])
def test_a_pact_is_judged_by_the_moves_alone(kept):
    state = game(3, first=1)
    for lot in state.players[1].board.factory_district.lots.values():
        lot.clear()
    stock(state, state.players[1].board.factory_district.lots[4], Color.RED)
    pact = Pact(OFFER, 0)

    def play(move):
        turn, actor = state.turn, state.pending.actor
        pact.follow(turn, actor, move, apply_events(state, move), state)
    play(Reprice(Side.FACTORY, Lots(((2 if kept else 3, Color.RED, 1),))))
    play(EndTurn())
    assert pact.asked is kept and pact.over is not kept
    if kept:
        play(EndTurn())
        state.players[0].board.warehouses = max(1, state.players[0].board.warehouses)
        play(FactoryPurchase(1, Lots(((2, Color.RED, 1),)), Lots(((3, Color.RED, 1),))))
        assert pact.given and pact.over


@pytest.mark.parametrize("at_once", [True, False])
def test_goods_are_for_sale_before_anybody_has_to_buy_them(at_once):
    """Seat 1 asks seat 2 to buy the red that already lies there for $2, who does so before or after seat 1's turn."""
    state = game(3, first=2)
    lots = state.players[1].board.factory_district.lots
    for lot in lots.values():
        lot.clear()
    stock(state, lots[2], Color.RED)
    pact = Pact(Message(1, Act.OFFER, 2, ask=Term(Deed.BUY, Color.RED, price=2, seat=1),
                        give=Term(Deed.SELL, Color.RED, Side.FACTORY, 2)), 0)
    state.players[2].board.warehouses = max(1, state.players[2].board.warehouses)

    def play(move):
        turn, actor = state.turn, state.pending.actor
        pact.follow(turn, actor, move, apply_events(state, move), state)
    for _ in range(0 if at_once else 3):
        assert pact.asked is pact.given is None
        play(EndTurn())
    assert pact.given is (None if at_once else True) and not pact.over
    play(FactoryPurchase(1, Lots(((2, Color.RED, 1),)), Lots(((3, Color.RED, 1),))))
    assert pact.asked and pact.given and pact.over


def test_a_sale_lapses_when_the_goods_are_gone():
    """Seat 1 is to buy the red of seat 0, and somebody else was faster."""
    state = game(3, first=1)
    for lot in state.players[0].board.factory_district.lots.values():
        lot.clear()
    pact = Pact(Message(0, Act.OFFER, 1, ask=Term(Deed.BUY, Color.RED, price=2, seat=0)), state.turn - 1)
    turn = state.turn
    pact.follow(turn, 1, EndTurn(), apply_events(state, EndTurn()), state)
    assert pact.over and pact.asked is None


@pytest.mark.parametrize("ask, there, turns, fate", [
    (Term(Deed.LOWER, side=Side.FACTORY, price=2), True, 1, BROKEN),       # it has goods and could have
    (Term(Deed.LOWER, side=Side.FACTORY, price=4), True, 1, KEPT),
    (Term(Deed.LOWER, side=Side.FACTORY, price=2), False, 1, LAPSED),      # nothing there to lower
    (Term(Deed.LOWER, side=Side.FACTORY, price=2, turns=2), True, 2, BROKEN),
    (Term(Deed.VISIT, seat=0), True, 1, BROKEN),
    (Term(Deed.YIELD, seat=0, turns=2), True, 2, KEPT)])
def test_a_promise_is_broken_only_if_it_could_have_been_kept(ask, there, turns, fate):
    """Seat 1 promises, and then does nothing in its turns."""
    state = game(3, first=0)
    for lot in state.players[1].board.factory_district.lots.values():
        lot.clear()
    if there:
        stock(state, state.players[1].board.factory_district.lots[4], Color.RED)
    pact, seen = Pact(Message(0, Act.OFFER, 1, ask=ask), state.turn), []
    while not pact.over:
        turn, actor, move = state.turn, state.pending.actor, EndTurn()
        seen += pact.follow(turn, actor, move, apply_events(state, move), state)
        turns -= actor == 1
        assert pact.over is (turns == 0)
    assert seen == [("asked", fate)] and bool(pact.lapsed) is (fate == LAPSED)


@pytest.mark.parametrize("ask, give", [
    ((Deed.SELL, {"color": Color.BLUE, "price": 1, "side": Side.FACTORY}), None),
    ((Deed.MAKE, {"count": 2, "color": Color.RED}), (Deed.BUY, {"price": 2})),
    ((Deed.LOWER, {}), (Deed.VISIT, {})),
    ((Deed.BUY, {}), (Deed.YIELD, {})),
    ((Deed.SHUN, {"seat": 2}), (Deed.SHUN, {"seat": 2})),
    ((Deed.MAKE, {"color": Color.YELLOW}), (Deed.BID, {}))])
def test_an_offer_of_your_own_can_say_what_people_say(ask, give):
    state = game(3)
    offer = OwnOffer(state, 0, 1)
    for half, chosen in ((offer.ask, ask), (offer.give, give)):
        offer.choose(half, chosen and chosen[0])
        for part, value in (chosen[1].items() if chosen else ()):
            offer.set(half, part, value)
    message = Parley(3).say(offer.message(), state)
    assert (message.ask.deed, message.give and message.give.deed) == (ask[0], give and give[0])
    assert from_json(0, to_json(message)).give == message.give
    if give and give[0] is Deed.BUY:                  # what gets made is what is bought
        assert (message.give.color, message.give.count, message.give.price) == (Color.RED, 2, 2)


def test_the_time_of_an_offer_is_the_one_it_says():
    offer = OwnOffer(game(3), 0, 1)
    offer.choose(offer.ask, Deed.MAKE)
    assert offer.time == 1 and offer.times == (1, 3)
    offer.set(offer.ask, "count", 3)                    # a turn makes only one
    assert offer.times == (3,) and {offer.time} == {term.turns for term in offer.terms}
    offer.choose(offer.ask, Deed.BID)
    offer.choose(offer.give, None)
    assert offer.times == () and offer.terms[0].turns == 1
