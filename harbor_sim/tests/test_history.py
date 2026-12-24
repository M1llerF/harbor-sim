"""What everybody could remember of a game: every negotiation with its end, the counts, the trades and the claims."""

from copy import deepcopy

import pytest

from harbor_sim.arena.observation import build_observation
from harbor_sim.arena.sdk import Follower
from harbor_sim.components import Color
from harbor_sim.containers import Lots
from harbor_sim.engine import apply_events
from harbor_sim.interact.history import LET_DOWN, REFUSED, RUNNING, UNANSWERED, WAITING, history
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.moves import EndTurn, FactoryPurchase
from harbor_sim.parley import BROKEN, KEPT, LAPSED, Act, Deed, Message, Span, Term
from harbor_sim.state import Side
from harbor_sim.tests.builders import stock


def talking_game(seed=4):
    return GameSession(GameConfig(players=4, human_seat=None, bots=["heuristic"] * 4, seed=seed))


class Closed:
    """A scoring card or a sealed bid that nobody may look at."""
    def _no(self, *_):
        raise AssertionError("this is hidden")
    __getattr__ = __getitem__ = __iter__ = __len__ = __eq__ = _no
    __hash__ = None

    def __deepcopy__(self, memo):
        return self


def blind(state):
    """The position with everything hidden that somebody might not see."""
    state = state.clone()
    for player in state.players:
        player.scoring_card = Closed()
        if state.delivery is not None:
            player.cash = player.loans = Closed()
    if state.delivery is not None:
        state.delivery.bids = state.delivery.sealed = Closed()
    return state


def test_it_reads_nothing_hidden_and_is_the_same_for_everyone():
    session = talking_game()
    bots, checked = [Follower() for _ in range(4)], 0
    cursors = deepcopy(session.bargains.parley), deepcopy(session.history)
    while not session.over:
        session.bot_step()
        parley, log = session.bargains.parley, session.history
        cursors[0].messages, cursors[1].entries = parley.messages, log.entries
        for seat, bot in enumerate(bots):                       # what an arena bot can follow from its own seat
            bot.update(build_observation(session.committed, seat, cursors[1], parley=cursors[0]))
        if session.moves_played % 7 == 0 or session.committed.delivery is not None:
            past = session.past
            assert history(parley.messages, session.bargains.pacts, log.entries, blind(session.committed)) == past
            checked += 1
            for seat, bot in enumerate(bots):
                if not bot.queue:
                    assert [(t.seats, t.status, t.fates) for t in bot.past.threads] == [(t.seats, t.status, t.fates) for t in past.threads], seat
                    assert bot.past.claims == past.claims and [bot.past.trades(k) for k in range(4)] == [past.trades(k) for k in range(4)]
    assert checked > 20 and {thread.status for thread in session.past.threads} >= {KEPT, REFUSED}
    for seat in range(4):
        counts = session.past.counts(seat)
        assert counts.made == counts.kept + counts.broken + counts.let_down + counts.expired + counts.lapsed + counts.outstanding
        for other, trade in session.past.trades(seat).items():
            back = session.past.trades(other)[seat]
            assert (trade.bought, trade.paid, trade.sold, trade.earned) == (back.sold, back.earned, back.bought, back.paid)


def test_a_negotiation_is_one_thread_from_the_first_offer_to_the_last_promise():
    session = GameSession(GameConfig(players=4, human_seat=0, bots=["random"] * 4, seed=2))
    state, talk, log = session.committed, session.bargains, []
    state.players[1].board.factory_district.lots[2].clear()
    say = lambda *said, **more: talk.say(Message(*said, **more), state, 0)  # noqa: E731

    def play(move):
        turn, actor, events = state.turn, state.pending.actor, apply_events(state, move)
        session.history.add(turn, actor, move, False, events)
        talk.follow(turn, actor, move, events, state, log)
    while state.current != 0:
        play(EndTurn())
    asked = [say(0, Act.OFFER, to, Term(Deed.SHUN, seat=3, span=Span.END), Term(Deed.OPEN), group=0) for to in (1, 2)]
    counter = say(1, Act.OFFER, 0, Term(Deed.PASS, span=Span.END), asked[0].ask, about=asked[0].number)
    say(2, Act.DECLINE, 0, about=asked[1].number)
    assert [t.status for t in session.past.threads] == [WAITING, REFUSED] and session.past.threads[0].waits_for == 0
    say(0, Act.ACCEPT, 1, about=counter.number)
    first, second = session.past.threads
    assert [line.act for line in first.lines] == ["offer", "counter", "accept"] and first.status == RUNNING
    assert dict(first.parts).keys() == {0, 1} and "until the game ends" in dict(first.parts)[1] and first.group == second.group
    counts = session.past.counts(0)
    assert (counts.proposed, counts.accepted, counts.made, counts.outstanding) == (1, 1, 1, 1) and session.past.counts(2).refused == 1

    play(EndTurn())
    stock(state, state.players[3].board.factory_district.lots[2], Color.RED)
    state.players[1].board.warehouses = 2
    play(FactoryPurchase(3, Lots(((2, Color.RED, 1),)), Lots(((3, Color.RED, 1),))))
    first = session.past.threads[0]
    assert first.status == BROKEN and first.lines[-1].seat == 1 and first.lines[-1].turn == state.turn
    assert (first.of(1), first.of(0)) == (BROKEN, LET_DOWN)
    assert session.past.trades(1)[3].bought == 1 and session.past.trades(3)[1].earned == 2

    say(0, Act.OFFER, 2, Term(Deed.SHIP, Color.RED))
    say(2, Act.ACCEPT, 0, about=talk.parley.messages[-1].number)
    say(3, Act.OFFER, 0, Term(Deed.PASS))
    for _ in range(8):
        play(EndTurn())
    assert [t.status for t in session.past.threads[2:]] == [LAPSED, UNANSWERED] and "no red on the ship" in session.past.threads[2].why
    assert session.past.counts(2).lapsed == 1 and session.past.counts(2).broken == 0


@pytest.mark.parametrize("cash, speaks_for, against", [(2, 1, 0), (6, 0, 0), (14, 0, 1)])
def test_claims_stay_side_by_side_with_what_can_be_seen(cash, speaks_for, against):
    session = GameSession(GameConfig(players=3, human_seat=0, bots=["random"] * 3, seed=2))
    state, talk = session.committed, session.bargains
    talk.say(Message(0, Act.CLAIM, give=Term(Deed.POOR, seat=1)), state, 0)
    talk.say(Message(1, Act.CLAIM, give=Term(Deed.LOVES, Color.RED)), state, 0)
    talk.say(Message(2, Act.CLAIM, give=Term(Deed.HATES, Color.RED, seat=1)), state, 0)
    state.players[1].cash = cash
    poor, loves, hates = session.past.claims_about(1)
    assert (len(poor.speaks_for), len(poor.against), poor.own, loves.own, hates.own) == (speaks_for, against, False, True, False)
    assert hates.words == f"{session.companies[1]} hates red." and not session.past.claims_about(0)
