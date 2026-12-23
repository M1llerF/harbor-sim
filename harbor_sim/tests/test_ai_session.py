"""The house bot inside the game window's session: it follows the human's whole turns, and games are recorded."""

import json
import random

import pytest

from harbor_sim.arena.codec import decode_move
from harbor_sim.interact import bots as sessions
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.tests.builders import needs_house_bot

pytestmark = needs_house_bot


@pytest.mark.parametrize("players", [3, 4, 5])
def test_house_bots_follow_a_human_game(players, tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "HOUSE_SECONDS", 0.004)
    session = GameSession(GameConfig(players=players, human_seat=1, bots=["house"] * players, seed=3, record_dir=tmp_path))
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

    header, *rows = [json.loads(line) for line in next(tmp_path.iterdir()).read_text().splitlines()]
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
