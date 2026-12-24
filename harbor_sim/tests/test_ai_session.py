"""The house bot inside the game window's session: it follows the human's whole turns, and games are recorded."""

import json
import random

from harbor_sim.arena.codec import decode_move
from harbor_sim.interact import bots as sessions
from harbor_sim.interact.review import MoveReview
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.moves import EndTurn
from harbor_sim.tests.builders import needs_house_bot

pytestmark = needs_house_bot


def test_house_bots_follow_a_human_game(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "HOUSE_SECONDS", 0.004)
    session = GameSession(GameConfig(players=4, human_seat=1, bots=["house"] * 4, seed=3, record_dir=tmp_path))
    rng = random.Random(4)
    played = undone = 0
    while not session.over and session.committed.turn < 60:
        if session.pending_commit:
            if rng.random() < 0.2 and session.undo():
                undone += 1
            else:
                assert session.confirm_commit()
        elif session.human_to_move:
            assert session._play_human(rng.choice(session.legal_moves_for_human()))
            played += 1
        else:
            session.bot_step()
    bots = [agent for agent in session.agents if agent is not None]
    assert played > 20 and undone > 0
    assert all(bot.fallbacks == 0 and bot.replay.resyncs == 0 for bot in bots), [bot.last for bot in bots]

    header, *rows = [row for line in next(tmp_path.iterdir()).read_text().splitlines() if "said" not in (row := json.loads(line))]
    assert header["seed"] == 3 and header["human"] == 1
    assert len(rows) == len(session.history.entries)
    assert [decode_move(row["move"]) for row in rows] == [entry.move for entry in session.history.entries]
    assert any("thoughts" in row and row["thoughts"]["top"] for row in rows)
    assert all("thoughts" not in row for row in rows if row["actor"] == 1)


def test_thinking_leaves_the_session_alone(monkeypatch):
    monkeypatch.setattr(sessions, "HOUSE_SECONDS", 0.004)
    session = GameSession(GameConfig(players=3, human_seat=None, bots=["house"] * 3, seed=5))
    assert session.bot_is_slow
    before = repr(session.committed)
    move = session.bot_choice()()
    assert repr(session.committed) == before and session.moves_played == 0
    session.bot_play(move)
    assert session.moves_played == 1 and session.record.path is None


def looked(review):
    review.look()
    while review.busy:
        review._work and review._work.join(5)
    assert not review.problem
    return review


def test_the_review_tells_good_moves_from_bad_and_sees_no_secrets():
    session = GameSession(GameConfig(players=4, human_seat=0, bots=["heuristic"] * 4, seed=11))
    while not session.human_to_move:
        session.bot_step()
    review = looked(MoveReview(session))
    start = review.chance
    assert 0.1 < start < 0.5 and review.change is None

    assert session._play_human(EndTurn())                       # a whole turn thrown away
    wasted = looked(review).change
    assert wasted < -0.01 and abs(review.chance - start - wasted) < 1e-9
    assert session.undo()
    assert looked(review).chance == start and review.change is None

    rivals = session.committed.players[1:]                      # other secret cards and a new judge, the same answer
    rivals[0].scoring_card, rivals[1].scoring_card = rivals[1].scoring_card, rivals[0].scoring_card
    assert looked(MoveReview(session)).chance == start
