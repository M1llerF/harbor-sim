"""The rivals as people: who gets which brain, how feelings move, and that the strong one deals through the session."""

from harbor_sim.ai.brain import LOYAL
from harbor_sim.components import PlayerColor
from harbor_sim.gui.dialogs import Setup
from harbor_sim.interact import bots
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.table_talk import LIKES, PERSONAS
from harbor_sim.parley import Act

from .builders import needs_house_bot

BLACK, PURPLE, TEAL, ORANGE = PlayerColor.BLACK, PlayerColor.PURPLE, PlayerColor.TEAL, PlayerColor.ORANGE


def test_the_most_cunning_character_gets_the_strongest_brain(monkeypatch):
    monkeypatch.setattr(Setup, "kinds", ["house", "heuristic", "evolved", "random"])
    setup = Setup(True, "", GameConfig(players=4, human_seat=0, colors=(ORANGE, TEAL, BLACK, PURPLE)))
    for seat, color in enumerate((ORANGE, TEAL, BLACK, PURPLE)):
        setup.set_company(seat, color)
    assert setup.config().bots[1:] == ["heuristic", "house", "evolved"]
    setup.set_players(3)
    assert setup.config().bots[1:] == ["heuristic", "house"]
    setup.set_players(4)
    setup.set_company(0, BLACK)                    # the person is Mr. Crane now
    assert setup.config().bots[1:] == ["evolved", "heuristic", "house"]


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
