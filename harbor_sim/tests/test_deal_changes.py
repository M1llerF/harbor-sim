"""Changing an offer changes what was clicked and nothing else, and what becomes of a deal once somebody else was quicker."""
import copy
import random
from dataclasses import replace

import pytest

from harbor_sim.components import COLORS, Color
from harbor_sim.containers import Lots
from harbor_sim.engine import apply_events
from harbor_sim.interact.bots import load_evolved_params
from harbor_sim.interact.own_offer import ANY_PRICE, CHOICES, PRICES, OwnOffer
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.moves import EndTurn, FactoryPurchase
from harbor_sim.parley import LAPSED, NEEDS, OPEN, Act, Deed, Message, Parley, Term
from harbor_sim.state import Side, setup_game
from harbor_sim.tests.builders import needs_house_bot, stock
from harbor_sim.tests.test_gui import window     # noqa: F401 (the fixture)

SWAP = Message(1, Act.OFFER, 0, Term(Deed.BUY, Color.WHITE, None, 3, 1), Term(Deed.SELL, Color.GREEN, Side.FACTORY, 2), number=0)


def one_sale(ask, give):
    """Told by the terms alone, not by what the builder thinks of them."""
    return {ask.deed, give.deed} == {Deed.SELL, Deed.BUY} and (ask.color, ask.count, ask.price) == (give.color, give.count, give.price)


def test_every_offer_that_can_be_built_can_be_shown_and_sent(window):      # noqa: F811
    """Each thing to ask for with every value of each part, open ones too: the panel paints it and the table takes it."""
    window.start(GameConfig(players=4, human_seat=0, bots=["heuristic"] * 4, seed=3))
    window._cancel_tick()
    state = window.session.committed
    for wish in CHOICES:
        window.bargain(1)
        offer = OwnOffer(state, 0, 1)
        offer.choose(offer.ask, wish.deed)
        window._open_builder(offer, 1, lambda: None, lambda: None)
        for part in offer.ask.parts:
            for value in offer.options(offer.ask, part):
                offer.set(offer.ask, part, value)
                window.panels.refresh()
                assert not offer.problem or not offer.ask.values.get("seat", True), (wish.deed, part, value, offer.problem)


def any_offer(rng, state):
    """Something that a rival could say to seat 0, of any kind."""
    def term(doer, other):
        deed, side = rng.choice([choice.deed for choice in CHOICES if choice.deed is not Deed.OPEN]), rng.choice(list(Side))
        made = {"color": rng.choice([rng.choice(COLORS), tuple(rng.sample(COLORS, 2))]), "side": side, "seat": other,
                "price": rng.choice([*(PRICES[side] if deed is Deed.SELL else ANY_PRICE), OPEN])}
        if deed is Deed.SHUN:
            made["seat"] = rng.choice([2, 3, (2, 3)])
        return Term(deed, count=rng.choice([1, 1, 2, 3]) if "count" in next(c.parts for c in CHOICES if c.deed is deed) else 1,
                    either=rng.random() < 0.5, turns=rng.choice([1, 1, 2]) if deed is not Deed.BID else 1, **{part: made[part] for part in NEEDS[deed]})
    while True:
        offer = Message(1, Act.OFFER, 0, term(0, 1), rng.choice([None, *[term(1, 0)] * 5]), number=0)
        slow = any(term.deed is Deed.MAKE and term.count > term.turns for term in offer.terms)      # (a turn makes only one)
        if not slow and not Parley(4).refusal(offer, state):
            return offer


def test_a_swap_of_two_goods_stays_two_sales():
    """Their white for my green: asking for the green at another price leaves the white alone."""
    offer = OwnOffer.counter(setup_game(4, seed=1), SWAP)
    assert offer.terms == (SWAP.give, SWAP.ask)
    offer.set(offer.ask, "price", 1)
    offer.set(offer.give, "count", 2)
    assert offer.terms == (Term(Deed.SELL, Color.GREEN, Side.FACTORY, 1), Term(Deed.BUY, Color.WHITE, None, 3, 1, 2)) and not offer.problem


def test_one_change_of_an_answer_changes_one_thing():
    """Every choice of every part, for offers of all kinds. Only the other half of the very same sale may follow."""
    rng, state = random.Random(5), setup_game(4, seed=1)
    for offer in [SWAP, *(any_offer(rng, state) for _ in range(250))]:
        opened = OwnOffer.counter(state, offer)
        if not offer.is_open and not offer.choices and offer.give is not None:
            assert opened.terms == (offer.give, offer.ask)
        for name, other in (("ask", "give"), ("give", "ask")):
            for part in getattr(opened, name).parts:
                for value in opened.options(getattr(opened, name), part):
                    new = copy.deepcopy(opened)
                    half, rest = getattr(new, name), dict(getattr(new, other).values)
                    before = dict(half.values)
                    new.set(half, part, value)
                    follows = {part} | ({"price"} if part == "side" else {"side"} if part == "price" else {"time"} if part == "count" else set())
                    assert {p for p in before if half.values[p] != before[p]} <= follows | ({"time"} if "time" not in half.own else set()), (offer, name, part, value)
                    if offer.give is not None and not offer.is_open and not one_sale(*opened.terms):
                        moved = {p for p in rest if getattr(new, other).values[p] != rest[p]}
                        assert not moved, (offer, name, part, value, moved)


def open_offers():
    """Offers of every kind to seat 1 that leave something open, alone and beside a boycott where one can pick the company."""
    pick = Term(Deed.SHUN, seat=(2, 3), either=True)
    asked = [Term(Deed.SELL, Color.RED, Side.FACTORY, OPEN), Term(Deed.SELL, Color.RED, Side.HARBOR, OPEN, count=OPEN), Term(Deed.MAKE, Color.RED, count=OPEN),
             Term(Deed.BUY, Color.RED, None, OPEN, 0), Term(Deed.BUY, Color.RED, None, 2, 0, count=OPEN), Term(Deed.LOWER, None, Side.HARBOR, OPEN),
             Term(Deed.BID, None, None, OPEN, 0), Term(Deed.OPEN)]
    turned = {term: replace(term, seat=1) if term.seat == 0 else term for term in asked}
    return [Message(0, Act.OFFER, 1, *pair) for term in asked for pair in
            [(term, pick), (pick, turned[term]), (term, Term(Deed.VISIT, seat=1)), (Term(Deed.VISIT, seat=0), turned[term]), *(
                (term, turned[other]) for other in asked if not term.deed is other.deed is Deed.OPEN)]]


@pytest.mark.parametrize("kind", ["heuristic", "evolved", pytest.param("house", marks=needs_house_bot)])
def test_every_rival_has_an_answer_to_whatever_is_left_open(kind):
    """A rival whose words fail falls silent for the rest of the game, and nobody would see why."""
    params, answers = load_evolved_params()[0], set()
    for offer in open_offers():
        session = GameSession(GameConfig(players=4, human_seat=0, bots=[kind] * 4, seed=3), params)
        rival = session.agents[1]
        if kind == "house":
            rival.brain.policy = replace(rival.brain.policy, seconds=0.05)
        assert not session.bargains.refusal(offer, session.committed), offer
        said = session.bargains.say(offer, session.committed, 0)
        words = session.words_choice()()
        assert words and words[0].about == said.number and not getattr(rival, "talk_errors", 0), offer
        assert not words[0].is_open and not session.bargains.refusal(words[0], session.committed), (offer, words)
        session.words_play(1, words)
        answers.add(words[0].act)
    assert Act.DECLINE in answers and (Act.OFFER in answers or kind == "house")


# --- somebody else was quicker ------------------------------------------------------------------------
def spoiled(people=(0,)):
    """Seat 1 sold its red to seat 0, as agreed, but seat 2 has just bought it. Returns the session, the deal and a way to go on."""
    session = GameSession(GameConfig(players=3, human_seat=0, bots=["person" if seat in people and seat else "heuristic" for seat in range(3)], seed=2))
    state, bargains, log = session.committed, session.bargains, []
    for player in state.players:
        for lot in player.board.factory_district.lots.values():
            lot.clear()
    red = state.players[1].board.factory_district.lots[2]
    stock(state, red, Color.RED)
    bargains.say(Message(1, Act.OFFER, 0, Term(Deed.BUY, Color.RED, None, 2, 1), Term(Deed.SELL, Color.RED, Side.FACTORY, 2)), state, 0)
    bargains.say(Message(0, Act.ACCEPT, 1, about=0), state, 0)

    def play(move):
        turn, actor = state.turn, state.pending.actor
        bargains.follow(turn, actor, move, apply_events(state, move), state, log)
    while state.current != 1:
        play(EndTurn())
    play(EndTurn())
    assert not bargains.quicker(0) and bargains.refusal(Message(0, Act.CANCEL, 1, about=0), state)
    play(FactoryPurchase(1, Lots(((2, Color.RED, 1),)), Lots(((3, Color.RED, 1),))))
    return session, bargains.pacts[0], play, red


def test_you_keep_a_spoiled_deal_for_one_more_turn():
    session, pact, play, red = spoiled()
    state, bargains = session.committed, session.bargains
    assert bargains.quicker(0) == [pact] and not bargains.quicker(1)
    left = pact.open[0].left
    session.say(Message(0, Act.EXTEND, 1, about=0))
    assert not bargains.quicker(0) and pact.open[0].left == left + 1 and not session.say(Message(0, Act.EXTEND, 1, about=0))
    play(EndTurn())
    play(EndTurn())
    assert not pact.over and state.current == 1              # without the extra turn it would have been over by now
    stock(state, red, Color.RED)
    play(EndTurn())
    play(EndTurn())
    play(FactoryPurchase(1, Lots(((2, Color.RED, 1),)), Lots(((3, Color.RED, 1),))))
    assert pact.over and pact.asked is True and bargains.word(0) == (1, 0)


def test_you_cancel_a_spoiled_deal_and_nobody_broke_it():
    session, pact, _, _ = spoiled()
    session.say(Message(0, Act.CANCEL, 1, about=0))
    assert pact.over and pact.fates["asked"] == LAPSED and session.bargains.running == [] and session.bargains.word(0) == (0, 0)
    thread, = session.past.threads
    assert thread.status == LAPSED and "called it off" in thread.lines[-1].words
    assert [m.act for m in session.bargains.parley.messages] == [Act.OFFER, Act.ACCEPT, Act.CANCEL]


@needs_house_bot
def test_the_strongest_rival_follows_what_you_say_about_a_deal():
    from harbor_sim.ai import bridge
    from harbor_sim.ai.bot import load_model
    from harbor_sim.ai.brain import Brain
    for act, over in ((Act.EXTEND, False), (Act.CANCEL, True)):
        state = bridge.to_native(setup_game(4, seed=4))
        mind = Brain(1, 4, load_model(4), 1)
        mind.begin(state)
        deal = [Message(1, Act.OFFER, 0, SWAP.ask, SWAP.give, number=0), Message(0, Act.ACCEPT, 1, about=0, number=1)]
        mind.hear(deal, state)
        mind.hear([Message(0, act, 1, about=0, number=2)], state)
        assert bool(mind.deals) is not over
        if not over:
            assert [d.left for d in mind.deals[0].duties if d.t.deed == list(Deed).index(Deed.BUY)] == [2]


def test_the_rival_who_lost_the_goods_tells_you_that_it_noticed():
    session = GameSession(GameConfig(players=3, human_seat=0, bots=["heuristic"] * 3, seed=2))
    session.talk.sold_first(2, 1, 0, "red", 0, [0], False)
    speech = session.talk.speeches[-1][1]
    assert speech.loud and (speech.seat, speech.to) == (1, 0) and session.companies[2] in speech.text and "red" in speech.text


def test_a_sealed_bid_cannot_be_promised_any_more():
    from harbor_sim.state import DeliveryAuction
    state = setup_game(3, seed=1)
    state.delivery = DeliveryAuction(0, bids={1: 0, 2: 0}, waiting=[2], candidates=(1, 2))
    too_late = Message(0, Act.OFFER, 1, Term(Deed.BID, price=3, seat=0))
    assert "sealed" in Parley(3).refusal(too_late, state)
    assert not Parley(3).refusal(Message(0, Act.OFFER, 2, Term(Deed.BID, price=3, seat=0)), state)


@pytest.mark.parametrize("name, act", [("Keep it, one more turn", Act.EXTEND), ("Cancel the deal", Act.CANCEL)])
def test_the_window_asks_what_becomes_of_the_deal(window, name, act):      # noqa: F811
    session, pact, _, _ = spoiled()
    window.start(session.config)
    window._cancel_tick()
    window.session = session
    window.refresh()
    window.bubbles.listen()
    assert window.panels.modal and "Your deal with" in window.panels.top.title
    window.panels.top.click(*next(hot for hot in window.panels.top.hot if hot.name == name).rect.center)
    assert session.bargains.parley.messages[-1].act is act and pact.over is (act is Act.CANCEL) and not window.panels.modal
