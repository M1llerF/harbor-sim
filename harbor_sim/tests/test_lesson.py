"""The tutorial's game: the script can be played to its end, and it says what is so."""

import pytest

from harbor_sim.interact.flow_run import CardAction
from harbor_sim.interact.lesson import COLOURS, FINN, STEPS, YOU, Lesson
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.movegen import legal_moves
from harbor_sim.moves import AcceptBid, Bid, BuildFactory, BuildWarehouse, EndTurn, FactoryPurchase, Produce, Sail

WANTED = {(1, 0): Produce, (1, 1): BuildFactory, (4, 0): FactoryPurchase, (4, 1): BuildWarehouse, (7, 0): Sail, (7, 1): Sail,
          (10, 0): Sail, (13, 0): Produce, (13, 1): EndTurn}          # by turn and actions used


def lesson_game() -> GameSession:
    return GameSession(GameConfig(players=3, length="short", human_seat=YOU, bots=["heuristic"] * 3, seed=1, colors=COLOURS,
                                  lesson=Lesson()))


def words(session, step) -> str:
    return step.words if isinstance(step.words, str) else step.words(session)


@pytest.mark.parametrize("last", (False, True))          # the first or the last move that the lesson takes
def test_the_lesson_can_be_played_to_its_end(last):
    session, seen = lesson_game(), set()
    for _ in range(200):
        if session.over:
            break
        turn = session.committed.turn
        step = session.lesson.step(session, turn)
        seen.add(STEPS.index(step))
        if session.pending_commit:
            assert step.confirms and session.confirm_commit()
        elif session.actor != YOU:
            session.bot_step()
        elif step.reading:
            session.lesson.go_on(step)
        elif "deals" in words(session, step):
            assert session.say(session.ideas(FINN)[0].message(YOU, FINN))
        else:
            wanted = WANTED.get((turn, session.state.turn_state.actions_used))
            kinds = (Bid, AcceptBid) if wanted is None else (Bid, AcceptBid, wanted)
            moves = [move for move in legal_moves(session.state) if isinstance(move, kinds)]
            moves = [Bid(4)] if isinstance(moves[0], Bid) else moves[::-1] if last else moves
            assert any(session._play_human(move) for move in moves), words(session, step)
    assert session.over and session.committed.turn == 13 and len(seen) > 28


def test_the_card_is_the_one_the_lesson_reads_out():
    session = lesson_game()
    card = [color.value for color in session.state.players[YOU].scoring_card]
    text = next(step.words for step in STEPS if step.points == "score").lower()
    assert sorted(card, key=text.index) == card


def test_the_lesson_takes_only_what_it_asks_for():
    session = lesson_game()
    assert session.lesson.refuses(session, CardAction.PRODUCE)          # there is something to read first
    while (step := session.lesson.step(session, 1)).reading:
        session.lesson.go_on(step)
    assert session.lesson.refuses(session, CardAction.CALL_BANK) and not session.lesson.refuses(session, CardAction.PRODUCE)
