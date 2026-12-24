"""The rivals as people: who gets which brain, how feelings move, and that the strong one deals through the session."""

from types import SimpleNamespace

import numpy as np
import pytest

from harbor_sim.agents import HeuristicAgent
from harbor_sim.ai import bridge
from harbor_sim.ai.brain import LOYAL
from harbor_sim.components import PlayerColor
from harbor_sim.gui.dialogs import Setup
from harbor_sim.interact import bots
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.small_talker import SmallTalker
from harbor_sim.interact.suggest import agreed, shorter
from harbor_sim.interact.table_talk import LIKES, PERSONAS
from harbor_sim.parley import OPEN, Act, Deed, Message, Span, Term
from harbor_sim.state import Side

from .builders import R, Y, game, needs_house_bot, stock

BLACK, PURPLE, TEAL, ORANGE = PlayerColor.BLACK, PlayerColor.PURPLE, PlayerColor.TEAL, PlayerColor.ORANGE


def test_the_most_cunning_character_gets_the_strongest_brain_and_seats_do_not_disturb_each_other(monkeypatch):
    monkeypatch.setattr(Setup, "kinds", ["house", "heuristic", "evolved", "random"])
    for _ in range(20):
        setup = Setup(True, "", GameConfig(players=4, human_seat=0, colors=(ORANGE, TEAL, BLACK, PURPLE)))
        rivals = sorted((1, 2, 3), key=lambda seat: list(PERSONAS).index(setup.companies[seat]))
        assert [setup.bot(seat) for seat in rivals] == ["house", "evolved", "heuristic"]
    before = setup.config()
    for color in PERSONAS:                                   # other companies and other people, but the same brains
        setup.set_company(1, color)
        assert setup.config().bots[1:] == before.bots[1:]
    setup.set_people(2)
    assert setup.people == 2 and setup.config().humans == (0, 1) and setup.config().bots[2:] == before.bots[2:]
    setup.set_people(4)
    assert setup.config().humans == (0, 1, 2, 3)
    setup.set_people(0)
    assert setup.config().human_seat is None and setup.config().bots[1:] == before.bots[1:]
    setup.set_people(1)
    assert setup.config().humans == (0,) and setup.config().bots[1:] == before.bots[1:]
    setup.set_players(3)
    assert sorted(setup.config().bots[1:]) == ["heuristic", "house"]


@needs_house_bot
def test_characters_like_each_other_and_the_strong_one_bargains(monkeypatch):
    monkeypatch.setattr(bots, "HOUSE_SECONDS", 0.02)
    colors = (PURPLE, BLACK, TEAL, ORANGE)
    session = GameSession(GameConfig(players=4, human_seat=None, bots=["house", "house", "heuristic", "heuristic"], seed=5, colors=colors))
    assert session.likes(0) == (["Old Finn"], ["Mr. Crane"]) and set(LIKES) == set(PERSONAS)
    duchess, crane = session.agents[0], session.agents[1]
    assert duchess.brain.policy.trust > LOYAL > crane.brain.policy.trust
    for _ in range(3):
        duchess.feelings.settled(1, True)
    assert "Mr. Crane" in session.likes(0)[0]
    while not session.over and session.moves_played < 120:
        while session.talker is not None:
            session.words_play(session.talker, session.words_choice()())
        session.bot_step()
    assert not (duchess.talk_errors or crane.talk_errors or duchess.fallbacks or crane.fallbacks or session.bargains.mute)
    assert any(m.act is Act.OFFER and m.speaker in (0, 1) for m in session.bargains.parley.messages)


@needs_house_bot
def test_every_bot_answers_what_is_left_open_and_nobody_nags(monkeypatch):
    monkeypatch.setattr(bots, "HOUSE_SECONDS", 0.01)
    colors, kinds = (PURPLE, BLACK, TEAL, ORANGE), ["house", "heuristic", "heuristic", "heuristic"]
    session = GameSession(GameConfig(players=4, human_seat=None, bots=kinds, seed=8, colors=colors))
    talks, answers = session.bargains, {}
    while not session.over and session.moves_played < 260:
        while session.talker is not None:
            session.words_play(session.talker, session.words_choice()())
        state = session.committed
        if session.moves_played % 9 == 0 and state.turn > 8:
            me, to = state.current, (state.current + 1 + session.moves_played // 9 % 3) % 4
            goods = tuple(state.players[to].board.factories)
            for offer in (Message(me, Act.OFFER, to, Term(Deed.YIELD, seat=me), Term(Deed.OPEN)),
                          Message(me, Act.OFFER, to, Term(Deed.SELL, goods, Side.FACTORY, OPEN), Term(Deed.BUY, goods, None, OPEN, to))):
                if not talks.refusal(offer, state):
                    said = talks.say(offer, state, 0)
                    while session.talker is not None:
                        session.words_play(session.talker, session.words_choice()())
                    answer = next(m for m in talks.parley.messages if m.about == said.number)
                    assert answer.act is Act.DECLINE or answer.act is Act.OFFER and not answer.is_open
                    answers.setdefault(kinds[to], set()).add(answer.act)
        session.bot_step()
    assert not (session.agents[0].talk_errors or session.agents[0].fallbacks or talks.mute)
    assert Act.OFFER in answers["heuristic"] and "house" in answers
    asked = [m for m in talks.parley.messages if m.act is Act.OFFER and m.about is None and m.speaker == 0 and not m.is_open]
    again = [(a, b) for a in asked for b in asked if a.number < b.number and (a.to, a.ask.deed, a.ask.color) == (b.to, b.ask.deed, b.ask.color)
             and b.turn - a.turn < 8 and any(m.about == a.number and m.act is Act.DECLINE for m in talks.parley.messages)]
    assert not again


def test_a_simple_bot_names_a_price_for_the_one_it_has_and_shortens_a_long_boycott():
    state = game(4)
    state.players[1].board.harbor_district.lots.clear()
    stock(state, state.players[1].board.harbor_district.lots.setdefault(4, type(state.supply.containers)()), R)
    bot = SmallTalker(HeuristicAgent(seed=1), 1, PERSONAS[TEAL], 3)
    two = Message(0, Act.OFFER, 1, Term(Deed.SELL, R, Side.HARBOR, OPEN, None, 2), Term(Deed.BUY, R, None, OPEN, 1, 2), number=0)
    answer, = bot.talk(SimpleNamespace(state=state, talk=(two,)))
    assert answer.act is Act.OFFER and answer.about == 0 and answer.ask.count == answer.give.count == 1 and not answer.is_open
    long = Message(0, Act.OFFER, 1, Term(Deed.SHUN, seat=(2, 3), span=Span.END), Term(Deed.SHUN, seat=(2, 3), span=Span.END))
    assert [(one.ask.turns, one.give.turns, one.ask.span) for one in shorter(long)] == [(3, 3, Span.TURNS), (1, 1, Span.TURNS)]
    assert not shorter(shorter(long)[1]) and not shorter(two)


def test_what_is_agreed_and_still_to_do_is_not_offered_again():
    sale = Message(0, Act.OFFER, 1, Term(Deed.SELL, (R, Y), Side.HARBOR, 3), Term(Deed.BUY, (R, Y), None, 3, 1))
    again = Term(Deed.SELL, R, Side.HARBOR, 2)
    assert agreed(sale, again, None, 0) and not agreed(sale, again, None, 1)
    assert agreed(sale, None, again, 1) and not agreed(sale, Term(Deed.MAKE, R), None, 0)


@pytest.mark.parametrize("give", [Term(Deed.LOWER, side=Side.FACTORY, price=1), Term(Deed.OPEN)])
def test_a_simple_bot_that_may_pick_whom_to_boycott_says_whom(give):
    for leader in (2, 3):
        session = GameSession(GameConfig(players=4, human_seat=0, bots=["heuristic"] * 4, seed=1))
        session.committed.players[leader].cash += 25
        assert session.say(Message(0, Act.OFFER, 1, Term(Deed.SHUN, seat=(2, 3), either=True), give))
        said = session.words_play(1, session.words_choice()())[0]
        assert said.pick == leader if said.act is Act.ACCEPT else said.give == Term(Deed.SHUN, seat=leader)


@needs_house_bot
def test_the_strong_bot_picks_the_company_it_gains_most_from(monkeypatch):
    monkeypatch.setattr(bots, "HOUSE_SECONDS", 0.02)
    session = GameSession(GameConfig(players=4, human_seat=0, bots=["house"] * 4, seed=1))
    brain, state = session.agents[1].brain, bridge.to_native(session.committed)
    brain.begin(state)
    monkeypatch.setattr(type(brain), "judge", lambda self, state, pairs, others, seconds: np.array(
        [[9.0 if row[0].t.seat == 1 << 3 else 1.0, 0.0, 0.3, 0.3] for row in pairs]))
    one = Message(0, Act.OFFER, 1, Term(Deed.SHUN, seat=(2, 3), either=True), number=0)
    said = brain.answer(state, one, 0.0)
    assert (said.act, said.pick) == (Act.ACCEPT, 3)
