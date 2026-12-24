"""The rivals' characters: they say things, everything they say is public, and their words change nothing."""

from dataclasses import replace

import pytest

from harbor_sim import components as C
from harbor_sim.components import Color
from harbor_sim.engine import apply_events
from harbor_sim.interact import voice_lines
from harbor_sim.interact.bots import load_evolved_params
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.table_talk import PERSONAS, TableTalk
from harbor_sim.parley import Act, Deed, Message, Term
from harbor_sim.state import Side, setup_game
from harbor_sim.tests.builders import needs_house_bot, stock


def played(players=4, seed=3, human=None, bargaining=False):
    session = GameSession(GameConfig(players=players, human_seat=human, bots=["heuristic"] * players, seed=seed, bargaining=bargaining))
    while not session.over:
        session.bot_step()
    return session


def retell(entries, state, seed):
    """The talk over the same moves from another start."""
    talk = TableTalk([p.color for p in state.players], range(state.num_players), seed)
    for entry in entries:
        before = state.clone()
        events = apply_events(state, entry.move)
        talk.hear(before, entry.actor, entry.move, events, 0)
    return [speech for _, speech in talk.speeches]


def test_every_character_can_say_everything():
    assert set(PERSONAS) == set(C.PLAYER_COLORS)
    assert sorted(p.key for p in PERSONAS.values()) == sorted(voice_lines.CHARACTERS)
    assert [problem for who in voice_lines.CHARACTERS for problem in voice_lines.problems(who)] == []


def test_talk_never_reads_a_scoring_card():
    """The same public game with other scoring cards sounds the same."""
    seed = 3
    session = played(seed=seed)
    entries = session.history.entries
    assert retell(entries, setup_game(4, seed=seed), seed) == [speech for _, speech in session.talk.speeches]
    other = setup_game(4, seed=seed)
    cards = [p.scoring_card for p in other.players]
    for player, card in zip(other.players, cards[1:] + cards[:1]):
        player.scoring_card = card
    assert retell(entries, other, seed) == [speech for _, speech in session.talk.speeches]


def test_bluff_and_truth_are_told_apart():
    session = played(seed=1)
    talk = TableTalk([p.color for p in session.state.players], range(4), 0)
    talk.claims = {1: 9}
    assert talk._compare({1: 2, 2: 4}, 0) and talk.speeches[-1][1].kind in ("bluffed", "called")
    for _ in range(20):
        talk.claims = {1: 5}
        talk._compare({1: 5, 2: 4}, 0)
    assert talk.speeches[-1][1].kind == "honest"
    assert not talk.claims and not talk._compare({1: 5}, 0)


def test_talk_changes_nothing_in_the_game(monkeypatch):
    talked = played(seed=5)
    monkeypatch.setattr(TableTalk, "hear", lambda *args: None)
    assert [entry.move for entry in played(seed=5).history.entries] == [entry.move for entry in talked.history.entries]


@needs_house_bot
def test_the_house_bot_says_what_it_really_suspects():
    session = GameSession(GameConfig(players=4, human_seat=None, bots=["house", "heuristic", "evolved", "heuristic"], seed=6),
                          evolved=load_evolved_params()[0])
    house = session.agents[0]
    house.settings = replace(house.settings, seconds=1e6, sims=50)
    while not session.over:
        session.bot_step()
    for about in (1, 2, 3):
        color, sure = house.suspicion(about)
        assert color in C.COLORS and 0.2 < sure <= 1 and session.talk._hunch(0, about) == (color, sure)
    assert session.talk.suspicion(1, 0) is None


@pytest.mark.parametrize("there, reason", ((0, "I have none."), (1, "I have only 1."), (2, "")))
def test_a_refused_sale_says_that_the_goods_are_not_there(there, reason):
    session = GameSession(GameConfig(players=3, human_seat=0, bots=["heuristic"] * 3, seed=2))
    state, board = session.committed, session.committed.players[1].board
    for lot in board.factory_district.lots.values():
        lot.clear()
    stock(state, board.factory_district.lots[2], Color.RED, there)
    session.bargains.say(Message(0, Act.OFFER, 1, Term(Deed.SELL, Color.RED, Side.FACTORY, 2, count=2)), state, 0)
    said = session.bargains.say(Message(1, Act.DECLINE, 0, about=0), state, 0)
    text = session.talk.speech_of(said.number).text
    assert text.endswith(reason) if reason else "I have" not in text
