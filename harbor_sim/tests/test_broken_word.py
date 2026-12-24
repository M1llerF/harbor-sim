"""A person who is about to break a promise is told so before it counts, and what became of promises is counted."""

import pytest

from harbor_sim.components import Color
from harbor_sim.containers import Lots
from harbor_sim.interact.bargains import RISKED
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.moves import Bid, EndTurn, FactoryPurchase
from harbor_sim.parley import BROKEN, Act, Deed, Message, Span, Term
from harbor_sim.state import Side
from harbor_sim.tests.builders import delivering_game, stock
from harbor_sim.tests.test_gui import window     # noqa: F401 (the fixture)


def promise(session, term, to=1):
    """The person at the controls promises something to a rival, who has to make nothing of it first."""
    me, talk = session.human, session.bargains
    offer = talk.say(Message(to, Act.OFFER, me, term), session.committed, 0)
    talk.say(Message(me, Act.ACCEPT, to, about=offer.number), session.committed, 0)


def own_turn(session):
    """On to the person's next own turn, so that a promise from now counts in the one after it."""
    turn = session.committed.turn
    while session.committed.turn == turn or not session.human_decides:
        session.play(EndTurn()) if session.human_decides else session.bot_step()


def promised_boycott(session):
    while not session.human_decides:
        session.bot_step()
    promise(session, Term(Deed.SHUN, seat=2))
    own_turn(session)
    state = session.committed
    stock(state, state.players[2].board.factory_district.lots[2], Color.RED)
    state.players[0].cash = 20
    return FactoryPurchase(2, Lots(((2, Color.RED, 1),)), Lots(((3, Color.RED, 1),)))


def test_a_boycott_is_broken_by_a_purchase_until_it_is_undone():
    session = GameSession(GameConfig(players=3, human_seat=0, bots=["random"] * 3, seed=2))
    buy = promised_boycott(session)
    assert not session.breaking() and session._play_human(buy)
    fate, = session.breaking()
    assert (fate.other, fate.term.deed) == (1, Deed.SHUN) and session.breaking(but=1) == []
    assert session.bargains.word(0) == (0, 0) and session.bargains.running        # nothing is settled yet
    session.undo()
    assert not session.breaking()
    session.play(EndTurn())
    assert session.bargains.word(0) == (1, 0)


def test_doing_nothing_breaks_a_promise_only_if_it_could_have_been_kept():
    for deed, broken in ((Deed.MAKE, 1), (Deed.SHIP, 0)):                    # there is nothing on the ship to bring
        session = GameSession(GameConfig(players=3, human_seat=0, bots=["random"] * 3, seed=2))
        while not session.human_decides:
            session.bot_step()
        promise(session, Term(deed, session.committed.players[0].board.factories[0]))
        own_turn(session)
        assert session.request_end_turn() and len(session.breaking()) == broken
        session.confirm_commit()
        assert session.bargains.word(0) == (0, broken)


@pytest.mark.parametrize("ask, give, now, broken", (
    (Term(Deed.SHUN, seat=(1, 2), span=Span.END), None, False, True),
    (Term(Deed.SHUN, seat=(1, 2), span=Span.THIS), None, True, True),
    (Term(Deed.PASS, span=Span.END), Term(Deed.SHUN, seat=2, span=Span.DELIVERY), True, True),       # the second half runs beside the first
    (Term(Deed.LOWER, None, Side.FACTORY, 1), Term(Deed.SHUN, seat=2, span=Span.END), True, False),    # not due before the other did its part
    (Term(Deed.BUY, (Color.RED, Color.BLUE), None, 2, 2, 1, 2, Span.READY), None, False, False)))       # this keeps it
def test_every_new_kind_of_promise_is_watched_too(ask, give, now, broken):
    """The person buys red from seat 2, in the turn of the deal or in the next one. What `give` says is theirs if there is one."""
    session = GameSession(GameConfig(players=3, human_seat=0, bots=["random"] * 3, seed=2))
    buy = promised_boycott(session)
    session.bargains.running.clear()
    if not now:
        promise(session, ask)
        own_turn(session)
        lots = session.committed.players[2].board.factory_district.lots
        lots[2][Color.RED] = max(1, lots[2][Color.RED])
    elif give is None:
        promise(session, ask)
    else:
        offer = session.bargains.say(Message(0, Act.OFFER, 1, ask, give), session.committed, 0)
        session.bargains.say(Message(1, Act.ACCEPT, 0, about=offer.number), session.committed, 0)
    session.committed.players[0].cash = 20
    assert session._play_human(buy)
    assert [fate.kind for fate in session.breaking()] == [BROKEN] * broken


@pytest.mark.parametrize("term, amount, kind", (
    (Term(Deed.YIELD, seat=2, span=Span.END), 2, RISKED), (Term(Deed.BID, seat=0, price=5, span=Span.READY), 2, BROKEN),
    (Term(Deed.BID, seat=0, price=5), 2, BROKEN), (Term(Deed.BID, seat=0, price=5), 5, None), (Term(Deed.BID, seat=0, price=90), 2, None),
    (Term(Deed.YIELD, seat=2), 2, RISKED), (Term(Deed.YIELD, seat=2), 0, None)))
def test_a_sealed_bid_against_a_promise_is_held_back_first(term, amount, kind):
    session = GameSession(GameConfig(players=3, human_seat=1, bots=["random"] * 3, seed=0))
    session.state = delivering_game()
    session.asks = True
    promise(session, term, to=2)
    verdict = session._play_human(Bid(amount))
    assert bool(verdict) == (kind is None)
    if kind is not None:
        (fate,), move = session.tempted
        assert fate.kind == kind and session.human_decides
        assert session.break_word(move) and not session.human_decides


def test_the_window_asks_twice_and_enter_goes_back(window):              # noqa: F811
    window.start(GameConfig(players=3, human_seat=0, bots=["random"] * 3, seed=2))
    window._cancel_tick()
    session = window.session
    buy = promised_boycott(session)
    window.refresh()
    played = session.moves_played
    window._after_human(session._play_human(buy), played)
    assert "breaks your promise" in window.chrome.message_text
    window._begin_over()
    window.end_turn()
    assert any("You break your promise" in getattr(row, "text", "") for row in window.confirm_panel.shown)
    window.panels.key("Return")
    asked = window.panels.top
    assert asked is not window.confirm_panel and "buy nothing from" in asked.shown[0].text
    window.panels.key("Return")
    assert window.panels.top is window.confirm_panel and session.pending_commit
    window.panels.key("Return")
    window.panels.key("b")
    assert not session.pending_commit and session.bargains.word(0) == (0, 1)
    window._cancel_tick()
