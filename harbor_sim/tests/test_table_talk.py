"""The rivals' characters: they say things, everything they say is public, and their words change nothing."""

import re
from collections import Counter
from dataclasses import replace
from types import SimpleNamespace

import pytest

from harbor_sim import components as C
from harbor_sim.engine import apply_events
from harbor_sim.events import BidsRevealed
from harbor_sim.gui.talk import spread
from harbor_sim.interact import voice_lines
from harbor_sim.interact.bots import load_evolved_params
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.rival_reading import read_rival
from harbor_sim.interact.table_talk import PERSONAS, Moment, TableTalk
from harbor_sim.state import setup_game
from harbor_sim.tests.builders import needs_house_bot


def played(players=4, seed=3, human=None):
    session = GameSession(GameConfig(players=players, human_seat=human, bots=["heuristic"] * players, seed=seed))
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
    assert [p.key for p in PERSONAS.values()] == list(voice_lines.CHARACTERS)
    assert [problem for who in voice_lines.CHARACTERS for problem in voice_lines.problems(who)] == []


@pytest.mark.parametrize("players", (3, 4, 5))
def test_a_game_has_talk_without_drowning_in_it(players):
    session = played(players)
    said = [speech for _, speech in session.talk.speeches]
    assert players < len(said) < session.moves_played * 0.6
    assert not any(mark in speech.text for speech in said for mark in "{}")
    assert not re.search(r"\$(None|-)", " ".join(speech.text for speech in said))


def test_talk_never_reads_a_scoring_card():
    """The same public game with other scoring cards sounds the same."""
    for seed in (3, 4):
        session = played(seed=seed)
        entries = session.history.entries
        assert retell(entries, setup_game(4, seed=seed), seed) == [speech for _, speech in session.talk.speeches]
        other = setup_game(4, seed=seed)
        cards = [p.scoring_card for p in other.players]
        for player, card in zip(other.players, cards[1:] + cards[:1]):
            player.scoring_card = card
        assert retell(entries, other, seed) == [speech for _, speech in session.talk.speeches]


def test_characters_bluff_as_often_as_their_nature():
    """Everybody both lies and tells the truth, the honest ones more truthfully; and nobody always names a bid."""
    state = setup_game(5, seed=1)
    state.delivery = SimpleNamespace(deliverer=0, runoff=False)
    state.players[0].ship.cargo[C.Color.RED] = 2
    share = {}
    for seat, player in enumerate(state.players):
        player.cash = 20
        talk = TableTalk([p.color for p in state.players], range(5), 7)
        named = [talk._with_number(Moment(seat, "claim", {"bid": 7, "other": 0, "goods": "2 red crates"}), state).facts["amount"] for _ in range(2000)]
        share[player.color] = named.count(7) / 2000
        assert len(set(named)) > 3
    for color, persona in PERSONAS.items():
        assert persona.honest - 0.05 < share[color] < persona.honest + 0.25
        assert 0 < persona.names_bid < 1 and 0 < persona.honest < 1


def test_named_bids_are_settled_when_the_bids_open():
    kinds = set()
    for seed in range(12):
        session = played(seed=seed)
        kinds |= {speech.kind for _, speech in session.talk.speeches}
    assert {"claim", "honest", "pitch", "threat"} <= kinds and kinds & {"bluffed", "called"}


def test_bluff_and_truth_are_told_apart():
    session = played(seed=1)
    talk = TableTalk([p.color for p in session.state.players], range(4), 0)
    talk.claims = {1: 9}
    assert talk._compare({1: 2, 2: 4}, 0) and talk.speeches[-1][1].kind in ("bluffed", "called")
    for _ in range(20):
        talk.claims = {1: 5}
        talk._compare({1: 5, 2: 4}, 0)
    assert talk.speeches[-1][1].kind == "honest" and talk.kept_word[1] == [1, 20]
    assert not talk.claims and not talk._compare({1: 5}, 0)


def test_the_human_never_speaks():
    first = setup_game(4, "standard", 0).first_player
    session = GameSession(GameConfig(players=4, human_seat=first, bots=["heuristic"] * 4, seed=0))
    assert first not in session.talk.speakers and {s.seat for _, s in session.talk.speeches} == set(range(4)) - {first}


def test_readings_follow_the_public_game():
    session = GameSession(GameConfig(players=4, human_seat=None, bots=["heuristic"] * 4, seed=5))
    assert session.reading(0).now in ("Not started yet",)
    seen = set()
    while not session.over:
        session.bot_step()
        for seat in range(4):
            seen.add(session.reading(seat).now)
    assert len(seen) >= 5
    highest = [max(a for e in session.history.entries for v in e.events if isinstance(v, BidsRevealed) and not v.runoff
                   for who, a, _ in v.bids if who == seat) for seat in range(4)]
    for seat in range(4):
        assert f"highest ${highest[seat]};" in read_rival(session.state, session.history.entries, seat).habits


def test_exchanges_go_back_and_forth():
    """A suspicion or a bluff called out is answered at once by whoever it was meant for."""
    kinds = Counter()
    for seed in range(20):
        speeches = [speech for _, speech in played(seed=seed).talk.speeches]
        for before, speech in zip(speeches, speeches[1:]):
            if speech.beat and speech.kind != "hello":
                assert speech.beat == before.beat + 1 and speech.seat != before.seat
                kinds[before.kind, speech.kind] += 1
    assert kinds["suspect", "suspected"] and kinds["called", "bluffed"]


def test_a_human_is_suspected_but_never_answers():
    """Only once per speaker and color, and only when the human has just got crates of that color."""
    colors, said = [p.color for p in setup_game(4, seed=2).players], []
    for seed in range(8):
        game = played(seed=seed)
        talk = TableTalk(colors, (1, 2, 3), seed, lambda seat, about: (C.Color.RED, 0.9 if about == 0 else 0.1))
        state = setup_game(4, seed=seed)
        for entry in game.history.entries:
            before = state.clone()
            talk.hear(before, entry.actor, entry.move, apply_events(state, entry.move), 0)
        said.append([speech for _, speech in talk.speeches])
        assert 0 not in {speech.seat for speech in said[-1]}
        accusers = [speech.seat for speech in said[-1] if speech.kind == "suspect"]
        assert len(accusers) == len(set(accusers))
    assert any(speech.kind == "suspect" for game in said for speech in game)
    assert not any(speech.kind == "suspected" for game in said for speech in game)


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


def test_bubbles_keep_apart_and_on_the_water():
    for wanted in ([(100, 60), (110, 50), (120, 40)], [(5, 60), (630, 60)], [(600, 70), (610, 70), (620, 70), (630, 70)], []):
        centres = spread(wanted, 2, 638, 3)
        edges = [(x - half, x + half) for x, (_, half) in zip(centres, wanted)]
        assert all(left >= 2 and right <= 638 for left, right in edges)
        assert all(b[0] - a[1] >= 3 for a, b in zip(edges, edges[1:]))
    assert spread([(100, 20), (300, 20)], 2, 638, 3) == [100, 300]


def test_the_window_shows_and_hides_the_talk():
    tk = pytest.importorskip("tkinter")
    from harbor_sim.gui.app import HarborApp
    from harbor_sim.gui.whos_who import readings
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        app = HarborApp(root, delay_ms=0)
        app.start(GameConfig(players=4, human_seat=None, bots=["heuristic"] * 4, seed=3))
        app._cancel_tick()
        assert app.canvas.find_withtag("talk")            # the greetings, one after another
        assert len(app.bubbles.showing) == 1 and len(app.bubbles.waiting) == 3
        app.show_who()
        for _ in range(30):
            app.session.bot_step()
            app.refresh()
        log = app.chrome.log.text()
        assert all(speech.text in log for _, speech in app.session.talk.speeches)
        assert readings(app.session)[0][2]
        app.toggle_talk()
        assert not app.canvas.find_withtag("talk")
        assert not app.errors
    finally:
        root.destroy()
