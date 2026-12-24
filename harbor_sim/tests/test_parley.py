"""What may be said at the table, and who kept their word."""

import pytest

from harbor_sim.components import Color
from harbor_sim.containers import Lots
from harbor_sim.engine import apply_events
from harbor_sim.moves import EndTurn, FactoryPurchase, Reprice
from harbor_sim.parley import Act, Deed, Message, Pact, Parley, Term, from_json, to_json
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
