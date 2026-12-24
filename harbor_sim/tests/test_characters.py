"""The rivals as people: who gets which brain, how feelings move, and that the strong one deals through the session."""

from harbor_sim.ai.brain import LOYAL
from harbor_sim.components import PlayerColor
from harbor_sim.gui.dialogs import Setup
from harbor_sim.interact import bots
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.table_talk import LIKES, PERSONAS
from harbor_sim.parley import OPEN, Act, Deed, Message, Term
from harbor_sim.state import Side

from .builders import needs_house_bot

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
    for _ in range(120):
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
