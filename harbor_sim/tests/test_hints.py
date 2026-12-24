"""What the window remembers between two starts, and the hints for a new player."""
import json

import pytest

from harbor_sim.gui.settings import Settings
from harbor_sim.interact.session import GameConfig
from harbor_sim.moves import EndTurn

from .test_gui import _window


@pytest.fixture
def window(tmp_path):
    app = _window()
    app.settings = Settings(tmp_path / "settings.json")
    app.start(GameConfig(players=3, human_seat=0, bots=["heuristic"] * 3, seed=2))
    app._cancel_tick()
    yield app
    app.root.destroy()
    assert not app.errors


def test_a_hint_goes_once_the_player_knows_the_control(window):
    hints = window.hints
    window.stepping.set("move")
    while not window.holding:
        if window.session.human_to_move:
            window.session.play(EndTurn())
            window._hold()
            window.refresh()
        else:
            window._tick()
        window._cancel_tick()
    assert hints.now.name == "next" and not hints.words            # it waits a moment first
    hints._blink()
    assert "Space" in hints.words and window.canvas.find_withtag("hint")
    for _ in range(6):
        hints.did("next")
    assert hints.learnt("next") and not hints.words and not window.canvas.find_withtag("hint")
    hints.look()
    assert hints.now is None or hints.now.name != "next"
    assert Settings(window.settings.path).learnt["next"] >= 6
    hints.switch(False)
    assert not hints.on
    hints.switch(True)
    assert hints.on and not hints.learnt("next")


def test_a_new_player_soon_hears_about_deals(window):
    session, hints = window.session, window.hints
    for _ in range(60):
        if session.human_to_move and session.committed.turn > 1:
            break
        session.play(EndTurn()) if session.human_to_move else window._tick()
        window._cancel_tick()
        window.refresh()
    hints.look()
    assert hints.now.name == "talk" and session.turn is None
    for _ in range(4):
        hints._blink()
    assert "rival's name" in hints.words
    hints._stop()
    assert hints.learnt("talk")


def test_settings_are_kept_and_a_broken_file_does_no_harm(tmp_path):
    path = tmp_path / "deeper" / "settings.json"
    kept = Settings(path)
    kept.choose("pace", 1.6)
    assert Settings(path).chosen == {"pace": 1.6}
    for broken in ("", "[]", json.dumps({"learnt": 3})):
        path.write_text(broken)
        assert Settings(path).learnt == {}
    Settings().choose("pace", 1.0)                                 # without a path nothing is written
