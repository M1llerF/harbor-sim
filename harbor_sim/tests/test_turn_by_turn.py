"""Turn by turn: the recap tells every turn truly, Next holds and releases rivals' turns, the harbor lives."""

from __future__ import annotations

import time
from collections import Counter

import pytest

from harbor_sim.agents import HeuristicAgent, HeuristicParams
from harbor_sim.gui.keys import Mode
from harbor_sim.interact.bots import load_evolved_params
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.moves import Bid, EndTurn, PlaceInBank, Reshelve
from harbor_sim.movegen import legal_moves
from harbor_sim.view import observe


def test_the_recap_tells_every_turn():
    """Each move but the silent ones is a step of the turn it belongs to, and the money adds up."""
    for seed in range(2):
        session = GameSession(GameConfig(players=4, human_seat=None, bots=["heuristic", "heuristic", "evolved", "heuristic"], seed=seed),
                              evolved=load_evolved_params()[0])
        cash = [p.cash for p in session.committed.players]
        told = moves = 0
        while not session.over and session.committed.turn < 60:
            turn, seat = session.committed.turn, session.committed.current
            move = session.bot_step()
            moves += not isinstance(move, (Bid, EndTurn, Reshelve, PlaceInBank))
            if session.turn_ended:
                recap = session.recaps.last
                assert (recap.turn, recap.seat) == (turn, seat)
                names = session.names
                steps = [s for s in recap.steps if s.parts[0] not in ("pays interest", "wins at the Bank:", "must take a loan", "bids:")]
                assert len(steps) == moves, [s.text(names) for s in recap.steps]
                told, moves = told + len(steps), 0
                for player in session.committed.players:
                    cash[player.index] += recap.money.get(player.index, 0)
                if recap.steps:
                    by_step = Counter()
                    for step in recap.steps:
                        by_step.update(step.money)
                    interest = sum(s.parts[1].change for s in recap.steps if s.parts[0] == "pays interest")
                    by_step[seat] -= interest
                    assert {k: v for k, v in by_step.items() if v} == {k: v - (interest if k == seat else 0) for k, v in recap.money.items()
                                                                       if v - (interest if k == seat else 0)} or interest
                later = [session.recaps.current.cash[k] for k in range(4)]
                assert cash == later
        assert told > 40


def test_the_recap_keeps_sealed_bids_sealed():
    session = GameSession(GameConfig(players=4, human_seat=None, bots=["heuristic"] * 4, seed=2))
    sealed = 0
    while not session.over and session.committed.turn < 60:
        move = session.bot_step()
        delivery = session.committed.delivery
        if isinstance(move, Bid) and delivery is not None and delivery.waiting:
            sealed += 1
            assert not any(step.parts[0] == "bids:" for step in session.recaps.current.steps) or delivery.runoff
    assert sealed


@pytest.fixture
def window():
    tk = pytest.importorskip("tkinter")
    from harbor_sim.gui.app import HarborApp
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    app = HarborApp(root, delay_ms=0, auto_close=True, stepping="move", lively=True)
    yield app
    assert not app.errors
    root.destroy()


def until(app, done, seconds=10):
    end = time.monotonic() + seconds
    while not done():
        app.root.update()
        assert time.monotonic() < end, "nothing happened"


def person(session):
    before = session.state
    session.play(HeuristicAgent(HeuristicParams(), 1).choose(observe(before, session.human), legal_moves(before, session.human_pricing)))


def test_every_rivals_move_waits_for_next(window):
    """One stop for each thing a rival does, none twice, none missed. Its marks and money are that move's."""
    app = window
    app.start(GameConfig(players=4, human_seat=0, bots=["heuristic"] * 4, seed=2))
    session, shown, told = app.session, [], 0
    while session.committed.turn < 30:
        until(app, lambda: app.holding or session.human_to_move or app.unanswered)
        if app.unanswered:                                              # an offer to you comes first
            app.answer("N")
            continue
        if not app.holding:
            person(session)
            app._after_human(True, session.moves_played - 1)
            continue
        news = app.recap.steps[app.fresh:]
        assert news or not app.recap.steps                              # something new, or a turn without a move
        assert not {step.number for step in news} & set(shown)
        shown += [step.number for step in news]
        told += len(news) == 1
        assert app.keys.mode() is Mode.WAIT
        played = session.moves_played
        for _ in range(3):
            app.root.update()
        assert session.moves_played == played                           # nothing goes on by itself
        app.next()
    assert shown == sorted(shown) and told > 0.7 * len(shown)
    assert len(shown) > 18


def test_turns_go_on_by_themselves_when_asked(window):
    app = window
    app.stepping.set("off")
    app.delay.set(15)
    app.start(GameConfig(players=3, human_seat=None, bots=["heuristic"] * 3, seed=2))
    until(app, lambda: app.session.committed.turn > 12, seconds=20)
    assert not app.holding


def test_the_harbor_and_the_hours_never_touch_the_game(window):
    """The same seed plays the same game with the harbor's life on and off, by day and by night."""
    app, games = window, []
    for life, hour in ((True, "day"), (True, "night"), (False, "day")):
        app.lively.set(life)
        app.hours.set(hour)
        app.start(GameConfig(players=4, human_seat=None, bots=["heuristic"] * 4, seed=14))
        app._cancel_tick()
        until(app, lambda: app.scene.look == hour, seconds=60)
        while app.session.committed.turn < 20:
            app.session.bot_step()
            app.refresh(app.session.last_events)
            for _ in range(20):
                app.ambience.stop()
                app.ambience._tick()
        assert bool(app.canvas.find_withtag("ambient")) == life
        games.append((app.session.log, app.session.committed))
    assert games[0] == games[1] == games[2]
