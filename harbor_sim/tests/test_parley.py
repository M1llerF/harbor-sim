"""What may be said at the table, and who kept their word."""

import json
from copy import copy

import pytest

from harbor_sim.components import COLORS, Color
from harbor_sim.containers import Lots
from harbor_sim.engine import apply_events
from harbor_sim.interact import wording
from harbor_sim.interact.own_offer import OwnOffer
from harbor_sim.moves import AcceptBid, Bid, EndTurn, FactoryPurchase, Reprice
from harbor_sim.parley import (BROKEN, EXPIRED, KEPT, LAPSED, OPEN, Act, Deed, Message, Pact, Parley, Span, Term, filled, from_json, settled,
                               to_json)
from harbor_sim.state import Side

from .builders import delivering_game, game, stock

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
    assert not offer.problem
    message = Parley(3).say(offer.messages()[0], state)
    assert (message.ask.deed, message.give and message.give.deed) == (ask[0], give and give[0])
    assert from_json(0, to_json(message)).give == message.give
    if give and give[0] is Deed.BUY:                  # what gets made is what is bought
        assert (message.give.color, message.give.count, message.give.price) == (Color.RED, 2, 2)


def test_the_time_of_an_offer_fits_what_it_is_for():
    state = game(3)
    offer = OwnOffer(state, 0, 1)
    offer.choose(offer.ask, Deed.MAKE)
    assert offer.ask.values["time"] == (Span.TURNS, 1) and (Span.THIS, 1) not in offer.options(offer.ask, "time")
    offer.set(offer.ask, "count", 3)                    # a turn makes only one
    assert offer.options(offer.ask, "time")[0] == offer.ask.values["time"] == (Span.TURNS, 3)
    offer.choose(offer.ask, Deed.BID)
    assert offer.options(offer.ask, "time") == () and offer.terms[0].turns == 1
    offer.choose(offer.ask, Deed.SELL)                  # a colour that is nowhere: the turns count once it is there
    empty(state, 1)
    state.players[1].board.factories[:] = [Color.RED]
    offer.set(offer.ask, "color", Color.BLUE)
    assert {term.span for term in offer.terms} == {Span.READY} and offer.missing == "They have no blue in the factory store now."
    offer.choose(offer.ask, Deed.YIELD)
    offer.choose(offer.give, Deed.PASS)
    offer.set(offer.ask, "time", (Span.END, 1))
    assert offer.terms[1].span is Span.END              # the other half goes along
    offer.set(offer.give, "time", (Span.TURNS, 2))
    assert [term.span for term in offer.terms] == [Span.END, Span.TURNS]


def test_a_common_offer_to_several_takes_few_choices():
    state = game(4)
    offer = OwnOffer(state, 0, 1)
    offer.address_all()
    offer.choose(offer.ask, Deed.YIELD)
    assert offer.give.deed is Deed.OPEN and [message.to for message in offer.messages()] == [1, 2, 3] and not offer.problem
    assert Deed.SHUN in offer.closed(offer.ask) and Deed.OPEN not in offer.closed(offer.ask)

    offer = OwnOffer(state, 0, 1)
    offer.choose(offer.ask, Deed.OPEN)
    offer.choose(offer.give, Deed.SHUN)
    assert offer.give.values["seat"] == () and "Tick" in offer.problem      # nobody is boycotted before you say so
    offer.toggle(offer.give, "seat", 3)
    offer.toggle(offer.give, "seat", 2)
    assert offer.give.values["seat"] == (2, 3)
    offer.toggle(offer.give, "seat", 3)
    offer.address_all()
    assert offer.to == (1, 3) and offer.give.values["seat"] == (2,) and not offer.problem

    offer = OwnOffer(state, 0, 1)
    offer.choose(offer.ask, Deed.SELL)
    offer.set(offer.ask, "count", 3)
    offer.set(offer.ask, "color", COLORS)
    offer.set(offer.ask, "price", OPEN)
    assert offer.one_sale and offer.messages()[0].is_open and not offer.problem
    answer = OwnOffer.counter(state, offer.messages()[0])
    assert answer.one_sale and answer.about is not None and not answer.messages()[0].is_open and answer.to == (0,)
    assert (answer.ask.deed, answer.ask.values["count"], answer.ask.values["color"]) == (Deed.BUY, 3, COLORS)
    offer.choose(offer.ask, Deed.YIELD)
    answer = OwnOffer.counter(state, offer.messages()[0])
    assert answer.give.deed is Deed.YIELD and answer.ask.deed is not Deed.OPEN and not answer.problem


def follow(pact, state, move):
    """Plays a move and lets the deal see it, as everybody at the table does."""
    turn, actor = state.turn, state.pending.actor
    return pact.follow(turn, actor, move, apply_events(state, move), state)


def empty(state, seat):
    for lot in state.players[seat].board.factory_district.lots.values():
        lot.clear()
    return state.players[seat].board.factory_district.lots


NEW = (Term(Deed.SELL, (Color.RED, Color.BLUE), Side.HARBOR, OPEN, count=OPEN), Term(Deed.SHUN, seat=(2, 1)),
       Term(Deed.MAKE, COLORS, count=3, turns=4, span=Span.READY), Term(Deed.YIELD, seat=0, span=Span.END), Term(Deed.OPEN))


def test_new_terms_come_back_from_json_and_old_ones_look_as_before():
    for term in NEW:
        message = Message(0, Act.OFFER, 1, term, Term(Deed.PASS, span=Span.DELIVERY), group=0)
        assert term.sound and not term.simple and from_json(0, json.loads(json.dumps(to_json(message)))) == message
    assert to_json(OFFER) == {"act": "offer", "to": 1, "ask": ["sell", "red", "factory", 2, None, 1],
                              "give": ["buy", "red", None, 2, 1, 1], "about": None}
    assert Term(Deed.MAKE, (Color.RED,)) == Term(Deed.MAKE, Color.RED) and OFFER.simple
    for bad in (Term(Deed.VISIT, seat=(1, 2)), Term(Deed.SHUN, seat=1, span=Span.READY), Term(Deed.LOVES, (Color.RED, Color.BLUE)),
                Term(Deed.PURSE, price=3, seat=1), Term(Deed.SHIP, Color.RED, count=OPEN), Term(Deed.OPEN, Color.RED)):
        assert not bad.sound, bad
    for junk in (["make", [], None, None, None, 1], ["shun", None, None, None, [], 1], ["shun", None, None, None, [None], 1],
                 ["make", ["red", ""], None, None, None, 1], ["make", "red", None, None, None, 1, 1, "soon"], ["make", "red"]):
        with pytest.raises(ValueError):
            from_json(0, {**to_json(OFFER), "ask": junk})


def test_an_open_offer_is_answered_by_filling_it_in():
    state, talk = game(3), Parley(3)
    sale = Term(Deed.SELL, Color.RED, Side.FACTORY, OPEN, count=2), Term(Deed.BUY, Color.RED, None, OPEN, 1, 2)
    offer = talk.say(Message(0, Act.OFFER, 1, *sale), state)
    assert "name something" in talk.refusal(Message(1, Act.ACCEPT, 0, about=offer.number), state)
    assert talk.refusal(filled(offer), state)                                             # still open
    price = talk.say(filled(offer, price=3), state)
    assert (price.ask.price, price.give.price, price.ask.deed) == (3, 3, Deed.BUY)
    talk.say(Message(0, Act.ACCEPT, 1, about=price.number), state)
    offer = talk.say(Message(2, Act.OFFER, 1, Term(Deed.YIELD, seat=2), Term(Deed.OPEN)), state)
    wish = talk.say(filled(offer, term=Term(Deed.MAKE, Color.BLUE)), state)
    assert (wish.ask, wish.give) == (Term(Deed.MAKE, Color.BLUE), offer.ask)
    for ask, give in ((Term(Deed.OPEN), None), (Term(Deed.OPEN), Term(Deed.OPEN)), (Term(Deed.BID, seat=0, price=OPEN), None),
                      (Term(Deed.SHUN, seat=(1, 2)), None)):                             # nobody boycotts themselves
        assert talk.refusal(Message(0, Act.OFFER, 1, ask, give), state)


def test_an_offer_to_several_is_one_offer_that_each_answers_alone():
    state, talk = game(4), Parley(4)
    first, *rest = [talk.say(Message(0, Act.OFFER, to, Term(Deed.YIELD, seat=0), Term(Deed.VISIT, seat=to), group=7), state) for to in (1, 2, 3)]
    assert {offer.group for offer in rest} == {first.number} and talk.group(rest[0]) == [first, *rest]
    assert talk.offers_left(0, state) == 1
    talk.say(Message(1, Act.DECLINE, 0, about=first.number), state)
    assert talk.open(state) == rest
    assert talk.refusal(Message(0, Act.OFFER, 2, Term(Deed.PASS), group=7), state) == "they have not answered your last offer"
    talk.say(Message(0, Act.OFFER, 1, Term(Deed.PASS), group=7), state)                  # another one, so another group
    assert talk.offers_left(0, state) == 0


@pytest.mark.parametrize("term, plays, fate", [
    (Term(Deed.MAKE, (Color.RED, Color.BLUE), span=Span.THIS), 1, LAPSED),              # it is not their turn
    (Term(Deed.YIELD, seat=0, span=Span.THIS), 1, KEPT),
    (Term(Deed.VISIT, seat=0, span=Span.DELIVERY), 9, None),
    (Term(Deed.SHUN, seat=(0, 2), span=Span.END), 9, None),
    (Term(Deed.BUY, Color.RED, None, 2, 0, 1, 2, Span.READY), 9, None)])                # nothing there, so no turn counts
def test_the_time_of_a_promise_counts_as_it_says(term, plays, fate):
    """Seat 1 promises, and then nobody does anything."""
    state = game(3, first=0)
    empty(state, 0)
    pact, seen = Pact(Message(0, Act.OFFER, 1, term), state.turn, state), []
    for _ in range(plays):
        seen += follow(pact, state, EndTurn())
    assert seen == ([("asked", fate)] if fate else []) and pact.over is bool(fate)
    if fate is None and term.deed is Deed.BUY:
        stock(state, state.players[0].board.factory_district.lots[2], Color.RED)
        while not pact.over:
            plays += 1
            seen += follow(pact, state, EndTurn())
        assert seen == [("asked", BROKEN)] and plays >= 9 + 4                           # two whole turns of seat 1 from then


def test_what_both_keep_away_from_starts_for_both_at_once():
    """Seat 0 asks seat 1 for a boycott that both keep. Seat 0 is the first to have its turn."""
    state = game(3, first=2)
    term = Term(Deed.SHUN, seat=2)
    pact = Pact(Message(0, Act.OFFER, 1, term, term), state.turn, state)
    assert [duty.left for duty in pact.open] == [1, 1]
    seen = [follow(pact, state, EndTurn()) for _ in range(3)]
    assert seen == [[], [("given", KEPT)], [("asked", KEPT)]] and pact.over
    pact = Pact(Message(0, Act.OFFER, 1, Term(Deed.LOWER, side=Side.FACTORY, price=2), term), state.turn, state)
    assert [duty.left for duty in pact.open] == [1, None]                                 # if you do this, then I do not do that


def test_a_cargo_ends_what_runs_until_the_next_one():
    state = delivering_game()
    keep, late = (Pact(Message(2, Act.OFFER, 1, term), state.turn, state) for term in (
        Term(Deed.YIELD, seat=2, span=Span.DELIVERY), Term(Deed.VISIT, seat=2, span=Span.DELIVERY)))
    for move in (Bid(1), Bid(2), AcceptBid(2)):
        turn, actor, events = state.turn, state.pending.actor, apply_events(state, move)
        for pact in (keep, late):
            pact.follow(turn, actor, move, events, state)
    assert keep.fates == {"asked": KEPT} and late.fates == {"asked": LAPSED} and "in time" in late.lapsed


def test_any_mix_of_the_colours_will_do_and_may_come_bit_by_bit():
    state = game(3, first=1)
    lots = empty(state, 0)
    for color in (Color.RED, Color.BLUE, Color.BLUE):
        stock(state, lots[2], color)
    state.players[1].board.warehouses = 4
    pact = Pact(Message(0, Act.OFFER, 1, Term(Deed.BUY, (Color.RED, Color.BLUE), None, 2, 0, 3)), state.turn - 1, state)
    trial = copy(pact)
    for color, n in ((Color.RED, 1), (Color.BLUE, 2)):
        assert not pact.over
        follow(pact, state, FactoryPurchase(0, Lots(((2, color, n),)), Lots(((4, color, n),)) if color is Color.RED else
                                            Lots(((4, Color.BLUE, 2), (4, Color.RED, 1)))))
    assert pact.asked and trial.open[0].term.count == 3


def test_what_was_possible_for_a_while_has_expired():
    """The red was there, and is gone before seat 1 has its turn."""
    state = game(3, first=0)
    lots = empty(state, 0)
    stock(state, lots[2], Color.RED)
    pact = Pact(Message(0, Act.OFFER, 1, Term(Deed.BUY, Color.RED, None, 2, 0)), state.turn, state)
    lots[2].clear()
    while not pact.over:
        follow(pact, state, EndTurn())
    assert pact.fates == {"asked": EXPIRED} and pact.asked is None and pact.lapsed == "there was none to buy"


@pytest.mark.parametrize("ask, give, said", [
    (Term(Deed.YIELD, seat=0), Term(Deed.OPEN), "Do not outbid me. What do you want for it?"),
    (Term(Deed.OPEN), Term(Deed.SHUN, seat=(1, 2), turns=3), "I buy nothing from B and C for my next 3 turns. What do you give me for it?"),
    (Term(Deed.SELL, COLORS, Side.FACTORY, 2, count=3), Term(Deed.BUY, COLORS, None, 2, 3, 3), "Sell me 3 of any color at $2 from your factory."),
    (Term(Deed.SELL, Color.RED, Side.HARBOR, OPEN, count=2), Term(Deed.BUY, Color.RED, None, OPEN, 3, 2),
     "Sell me 2 red from your harbor, name your price."),
    (Term(Deed.BUY, (Color.RED, Color.BLUE), None, 2, 0, OPEN), None, "Buy red or blue from me at $2, you say how many."),
    (Term(Deed.LOWER, None, Side.HARBOR, 3), Term(Deed.YIELD, seat=3, span=Span.END),
     "Ask $3 or less in your harbor, then I do not outbid you until the game ends."),
    (Term(Deed.BUY, Color.RED, None, 2, 0, 1, 2, Span.READY), Term(Deed.PASS, span=Span.DELIVERY),
     "Buy red from me at $2 once it is there, within your next 2 turns from then, and I stay out of the Bank until the next cargo is sold."),
    (Term(Deed.PASS, turns=2), Term(Deed.PASS, turns=2), "Let's both stay out of the Bank for 2 turns each."),
    (None, Term(Deed.COLD, Color.RED, seat=1), "B has no use for red."), (None, Term(Deed.ENDS), "I want to end the game soon.")])
def test_every_new_term_has_plain_words(ask, give, said):
    assert wording.sentence(ask, give, "ABCD") == said


def test_the_house_bot_and_the_simple_ones_say_no_to_what_they_cannot_weigh():
    from harbor_sim.interact.session import GameConfig, GameSession
    for kind in ("heuristic", "house"):
        session = GameSession(GameConfig(players=3, human_seat=0, bots=[kind] * 3, seed=2))
        while not session.human_to_move:
            session.bot_step()
        offer = Message(0, Act.OFFER, 1, Term(Deed.MAKE, (Color.RED, Color.BLUE), count=2, span=Span.END), Term(Deed.OPEN))
        assert session.say(offer)
        for _ in range(3):
            session.play(EndTurn()) if session.human_to_move else session.bot_step()
        answer = next(m for m in session.bargains.parley.messages if m.about is not None)
        assert answer.act is Act.DECLINE and not session.bargains.mute and not getattr(session.agents[1], "talk_errors", 0)


def test_a_boycott_may_let_the_one_who_is_asked_pick_the_company():
    state, talk = game(5), Parley(5)
    one = Term(Deed.SHUN, seat=(2, 3), either=True)
    offer = talk.say(Message(0, Act.OFFER, 1, one, one), state)
    assert from_json(0, json.loads(json.dumps(to_json(offer)))) == Message(0, Act.OFFER, 1, one, one) and offer.choices == (2, 3)
    assert wording.sentence(one, one, "ABCDE") == "Let's both buy nothing from C or D, you pick which one."
    assert talk.refusal(Message(0, Act.OFFER, 2, one), state) == "nobody can boycott themselves"
    assert "same companies" in talk.refusal(Message(1, Act.OFFER, 0, one, Term(Deed.SHUN, seat=(2, 4), either=True), about=0), state)
    for pick in (None, 1):
        assert talk.refusal(Message(1, Act.ACCEPT, 0, about=0, pick=pick), state) == "say which company you pick"
    yes = from_json(1, to_json(talk.say(Message(1, Act.ACCEPT, 0, about=0, pick=3), state)))
    pact = Pact(settled(offer, yes.pick), state.turn, state)
    assert pact.offer.ask == pact.offer.give == Term(Deed.SHUN, seat=3) and Term(Deed.SHUN, seat=(2,), either=True) == Term(Deed.SHUN, seat=2)
