"""Offers and deals at the table: who is asked, what a person sees of them, and that they change nothing by themselves."""

import json

from harbor_sim.components import COLORS, Color
from harbor_sim.containers import Lots
from harbor_sim.engine import apply_events
from harbor_sim.gui.talk import OFFER, WIDTH
from harbor_sim.interact.bargains import ANSWER
from harbor_sim.interact.bots import PERSON
from harbor_sim.interact.history import REPLACED
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.suggest import counter, ideas
from harbor_sim.moves import EndTurn, FactoryPurchase
from harbor_sim.parley import OPEN, Act, Deed, Message, Parley, Span, Term
from harbor_sim.state import Side
from harbor_sim.tests.builders import stock
from harbor_sim.tests.test_gui import Pointer, window     # noqa: F401 (the fixture)
from harbor_sim.zones import purse


def offer(speaker, to, price=2):
    return Message(speaker, Act.OFFER, to, Term(Deed.SELL, Color.RED, Side.FACTORY, price), Term(Deed.BUY, Color.RED, None, price, to))


def test_words_are_kept_but_move_nothing(tmp_path):
    session = GameSession(GameConfig(players=3, human_seat=0, bots=["random"] * 3, seed=2, record_dir=str(tmp_path)))
    before, moves = session.committed.clone(), session.moves_played
    assert not session.bargains.talks(1) and session.talker is None          # the random bot has nothing to say
    assert session.say(offer(0, 1)) and session.talker is None
    assert not session.say(offer(1, 0))                                      # nobody speaks for a rival
    assert session.committed == before and session.moves_played == moves
    said = [row for path in tmp_path.iterdir() for row in map(json.loads, open(path, encoding="utf-8")) if "said" in row]
    assert [row["speaker"] for row in said] == [0]
    session.bargains.on = False
    assert not session.say(offer(0, 2)) and session.offers() == []


def test_every_line_of_the_menu_can_be_turned():
    session, seen = GameSession(GameConfig(players=4, human_seat=None, bots=["heuristic"] * 4, seed=4)), set()
    while not session.over:
        for idea in ideas(session.committed, 0, 1):
            seen.add(idea.kind)
            for price, color in ((1, 0), (-1, 0), (0, 1)):
                turned = idea.turned(price, color)
                assert turned is None or turned.price is None or turned.price in turned.prices
        session.bot_step()
    assert {"make", "sell", "buy factory", "bid"} <= seen


def test_an_offer_waits_for_its_own_person():
    session = GameSession(GameConfig(players=3, human_seat=0, bots=["random", PERSON, "random"], seed=2))
    session.asks = True

    def turn_of(seat):
        while session.human_decides or session.actor != seat:
            if session.human_decides and session.human == seat:
                break
            session.play(EndTurn()) if session.human_decides else session.bot_step()
        assert not session.say(Message(seat, Act.CLAIM, give=Term(Deed.LOVES, Color.RED))), "not before they take the controls"
        session.take()
    turn_of(0)
    assert session.say(offer(0, 1)) and session.offers() == [] and not session.say(Message(1, Act.ACCEPT, 0, about=0))
    turn_of(1)
    assert [message.speaker for message in session.offers()] == [0]
    assert session.say(Message(1, Act.DECLINE, 0, about=0))
    assert not session.bargains.waiting_for(1, session.committed)
    turn_of(0)
    news, = session.bargains.waiting_for(0, session.committed)
    assert news.kind == ANSWER and "You offered Purple: Sell me red at $2" in news.text and news.text.endswith("said no.")
    session.bargains.told(0)
    assert not session.bargains.waiting_for(0, session.committed)

    assert session.say(offer(0, 1, 3))
    for _ in range(3):                                                        # Purple plays on without a word
        turn_of(1)
        turn_of(0)
    news, = session.bargains.waiting_for(0, session.committed)
    assert "never answered" in news.text


def test_an_offer_is_made_and_answered_with_one_click(window):              # noqa: F811
    window.start(GameConfig(players=4, human_seat=0, bots=["heuristic"] * 4, seed=4))
    window._cancel_tick()
    session, pointer = window.session, Pointer(window)
    pointer.click(window.scene.rect_of(purse(1), window.drawn_state).center)
    assert window.bargain_panel.open and window.partner == 1
    window.bargain_panel.key("1")
    words = session.bargains.parley.messages
    assert words[0].speaker == 0 and words[0].to == 1 and not window.bargain_panel.open
    assert any(message.about == 0 for message in words[1:]), "the rival answers at once"
    if window.unanswered:                                                    # with other terms, which wait first
        window.answer("N")

    session.bargains.say(offer(2, 0), session.committed, len(session.log))
    window.bubbles.listen()
    assert window.bubbles.offer.speaker == 2 and window.bubbles.showing[OFFER][2].shape[1] <= WIDTH
    moves = session.moves_played
    pointer.click(next(hot for hot in window.bubbles.hot if hot.command == "Y").rect.center)
    assert words[-1].act is Act.ACCEPT and window.bubbles.offer is None and session.moves_played == moves
    assert [pact.offer.speaker for pact in session.bargains.between(0, 2)] == [2]


def test_you_are_told_what_to_do_and_when_somebody_else_is_quicker():
    """Seat 1 sells its red to seat 0, as agreed, but seat 2 buys it before."""
    session = GameSession(GameConfig(players=3, human_seat=0, bots=["random"] * 3, seed=2))
    state, bargains, log = session.committed, session.bargains, []
    for player in state.players:
        for lot in player.board.factory_district.lots.values():
            lot.clear()
    stock(state, state.players[1].board.factory_district.lots[2], Color.RED)
    state.players[2].board.warehouses = max(1, state.players[2].board.warehouses)
    bargains.say(Message(1, Act.OFFER, 0, Term(Deed.BUY, Color.RED, None, 2, 1), Term(Deed.SELL, Color.RED, Side.FACTORY, 2)), state, 0)
    assert "From my factory store" in session.talk.speeches[-1][1].text
    bargains.say(Message(0, Act.ACCEPT, 1, about=0), state, 0)
    pact = bargains.running[0]
    assert "from " + session.companies[1] + "'s factory store" in bargains.part(pact, 0, state)

    def play(move):
        turn, actor = state.turn, state.pending.actor
        bargains.follow(turn, actor, move, apply_events(state, move), state, log)
    while state.current != 1:
        play(EndTurn())
    play(EndTurn())                                          # the red is on show, as promised
    play(FactoryPurchase(1, Lots(((2, Color.RED, 1),)), Lots(((3, Color.RED, 1),))))
    assert session.companies[2] in bargains.part(pact, 0, state) and any("Nobody broke a promise" in line for line in log)
    play(EndTurn())
    assert state.current == 0 and bargains.due_now(0, state) == []
    play(EndTurn())
    assert pact.over and pact.given and pact.asked is None and "bought it first" in log[-1]


def test_goods_that_are_not_there_are_not_offered_and_too_few_is_the_reason_given():
    session = GameSession(GameConfig(players=3, human_seat=0, bots=["heuristic"] * 3, seed=2))
    state, bargains, log = session.committed, session.bargains, []
    seller = state.players[1].board
    for lot in seller.factory_district.lots.values():
        lot.clear()
    other = next(color for color in Color if color not in seller.factories)
    assert bargains.hear(1, [Message(1, Act.OFFER, 0, Term(Deed.BUY, other, None, 3, 1))], state, 0) == []
    bargains.hear(1, [Message(1, Act.OFFER, 0, Term(Deed.BUY, seller.factories[0], None, 3, 1))], state, 0)
    assert "I do not have it yet" in session.talk.speeches[-1][1].text
    color = seller.factories[0]
    bargains.say(Message(0, Act.DECLINE, 1, about=0), state, 0)
    bargains.say(Message(0, Act.OFFER, 1, Term(Deed.SHUN, seat=2), Term(Deed.BUY, color, None, 3, 1, 2)), state, 0)
    bargains.say(Message(1, Act.ACCEPT, 0, about=2), state, 0)
    state.players[0].board.warehouses = 2

    def play(move):
        turn, actor = state.turn, state.pending.actor
        bargains.follow(turn, actor, move, apply_events(state, move), state, log)
    while not any("Orange" in line or "kept" in line for line in log):
        play(EndTurn())
    while state.current != 0:
        play(EndTurn())
    stock(state, seller.factory_district.lots[2], color)
    assert "2 are there" in bargains.part(bargains.running[0], 0, state)
    play(FactoryPurchase(1, Lots(((2, color, 1),)), Lots(((3, color, 1),))))
    play(EndTurn())
    assert "there was only 1 to buy" in log[-1]


def test_an_offer_to_several_is_one_line_and_their_answers_are_told_together():
    session = GameSession(GameConfig(players=4, human_seat=0, bots=["random", PERSON, PERSON, "random"], seed=2))
    state, bargains = session.committed, session.bargains
    while session.human != 0 or not session.human_to_move:
        session.play(EndTurn()) if session.human_to_move else session.bot_step()
    builder = session.own_offer((1, 2))
    builder.choose(builder.ask, Deed.YIELD)
    assert session.say_all(builder.messages()) and bargains.parley.offers_left(0, session.committed) == 1
    offers = bargains.parley.messages[-2:]
    speech = session.talk.speech_of(offers[1].number)
    assert speech is session.talk.speech_of(offers[0].number) and speech.whom == " and ".join(session.companies[seat] for seat in (1, 2))
    session.play(EndTurn())
    for seat in (1, 2):                                                       # each answers in a turn of their own
        assert session.human == seat and [offer.speaker for offer in session.offers()] == [0]
        assert not session.say(Message(seat, Act.ACCEPT, 0, about=session.offers()[0].number))
        answer = session.counter(session.offers()[0])
        answer.choose(answer.ask, Deed.MAKE)
        assert session.say_all(answer.messages()) if seat == 1 else session.say(Message(seat, Act.DECLINE, 0, about=session.offers()[0].number))
        session.play(EndTurn())
    while session.human != 0 or not session.human_to_move:
        session.bot_step()
    told = [news.text for news in bargains.waiting_for(0, session.committed) if news.kind == ANSWER]
    assert len(told) == 1 and "wants something else" in told[0] and told[0].endswith("said no.")
    assert session.say(Message(0, Act.ACCEPT, 1, about=session.offers()[0].number)) and bargains.between(0, 1) and not bargains.between(0, 2)


def test_a_new_offer_to_somebody_who_has_not_answered_replaces_the_old_one():
    session = GameSession(GameConfig(players=3, human_seat=0, bots=["random", PERSON, "random"], seed=2))
    while session.human != 0 or not session.human_to_move:
        session.play(EndTurn()) if session.human_to_move else session.bot_step()
    to_all = session.own_offer((1, 2))
    to_all.choose(to_all.ask, Deed.YIELD)
    assert session.say_all(to_all.messages())
    single = session.own_offer(1)
    single.choose(single.ask, Deed.MAKE)
    single.choose(single.give, Deed.YIELD)
    assert 1 not in session.busy and session.say(single.messages()[0])
    old = next(thread for thread in session.past.between(0, 1) if thread.group is not None)
    assert old.status == REPLACED and old.waits_for is None
    session.play(EndTurn())
    offer, = session.offers()                                                 # the person hears the new one alone
    assert session.human == 1 and offer.ask.deed is Deed.MAKE
    answer = session.counter(offer)                                           # and turns it round just as it was said
    assert answer.unchanged and answer.terms == (offer.give, offer.ask)
    answer.set(answer.give, "time", (Span.READY, 1))
    assert not answer.unchanged and session.say(answer.messages()[0])
    while session.human != 0 or not session.human_to_move:
        session.play(EndTurn()) if session.human_to_move else session.bot_step()
    assert not any("never answered" in news.text for news in session.bargains.waiting_for(0, session.committed))


def test_offers_of_one_rival_do_not_pile_up_and_an_answer_waits_beside_a_new_offer():
    session = GameSession(GameConfig(players=3, human_seat=0, bots=["random"] * 3, seed=2))
    state, talk, bid = session.committed, session.bargains, Term(Deed.YIELD, seat=0)
    question = Message(0, Act.OFFER, 1, bid, Term(Deed.OPEN))
    sell, make = Term(Deed.SELL, Color.RED, Side.FACTORY, 2), Term(Deed.MAKE, Color.BLUE)
    for term in (sell, make):                                                 # asked twice, and answered twice
        asked = talk.say(question, state, 0)
        answer = talk.say(Message(1, Act.OFFER, 0, term, Term(Deed.YIELD, seat=0), asked.number), state, 0)
        assert talk.open_to(0, state) == [answer]
    new = talk.parley.say(Message(1, Act.OFFER, 0, Term(Deed.PASS)), state, True)
    assert talk.open_to(0, state) == [answer, new]
    newer = talk.parley.say(Message(1, Act.OFFER, 0, Term(Deed.VISIT, seat=1)), state, True)
    assert talk.open_to(0, state) == [answer, newer]
    talk.say(Message(0, Act.ACCEPT, 1, about=answer.number), state, 0)
    talk.say(Message(0, Act.DECLINE, 1, about=newer.number), state, 0)
    state.turn += 1
    asked = talk.say(question, state, 0)                                      # what is agreed is not offered again
    said, = talk.hear(1, [Message(1, Act.OFFER, 0, make, Term(Deed.OPEN), asked.number)], state, 0)
    assert said.act is Act.DECLINE


def test_whatever_is_left_open_can_be_named_in_an_answer():
    session = GameSession(GameConfig(players=4, human_seat=None, bots=["heuristic"] * 4, seed=4))
    halves = [Term(Deed.OPEN), Term(Deed.YIELD, seat=0), Term(Deed.BID, seat=0, price=OPEN), Term(Deed.LOWER, None, Side.HARBOR, OPEN),
              Term(Deed.SELL, (Color.RED, Color.BLUE), Side.HARBOR, OPEN, count=OPEN), Term(Deed.MAKE, Color.RED, count=OPEN),
              Term(Deed.SHUN, seat=(2, 3)), Term(Deed.BUY, COLORS, None, OPEN, 0, 2)]
    while not session.over:
        if session.moves_played % 9 == 0:
            for ask in halves:
                for give in (Term(Deed.OPEN), Term(Deed.VISIT, seat=1), Term(Deed.BUY, Color.RED, None, OPEN, 1)):
                    talk = Parley(4)
                    if not talk.refusal(Message(0, Act.OFFER, 1, ask, give), session.committed):
                        asked = talk.say(Message(0, Act.OFFER, 1, ask, give), session.committed)
                        if asked.is_open:
                            assert not talk.refusal(counter(asked, session.committed), session.committed), asked
        session.bot_step()
