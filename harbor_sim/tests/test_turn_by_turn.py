"""Turn by turn: the recap tells every turn truly, Next holds and releases rivals' turns, the harbor lives."""

from __future__ import annotations

import time
from collections import Counter

import pytest

from harbor_sim.agents import HeuristicAgent, HeuristicParams
from harbor_sim.gui import lettering
from harbor_sim.gui.keys import Mode
from harbor_sim.interact.bots import load_evolved_params
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.table_talk import PERSONAS
from harbor_sim.moves import Bid, EndTurn, PlaceInBank, Reshelve
from harbor_sim.movegen import legal_moves
from harbor_sim.view import observe


def test_the_recap_tells_every_turn():
    """Each move but the silent ones is a step of the turn it belongs to, and the money adds up."""
    for seed in range(4):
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


def test_lettering_has_every_letter_and_fits_every_line():
    for persona in PERSONAS.values():
        for lines in persona.lines.values():
            for line in lines:
                assert set(line) - set("{}") <= set(lettering.GLYPHS), line
                rows = lettering.wrap(line.replace("{", "").replace("}", ""), 170)
                assert len(rows) <= 4 and all(lettering.width(row) <= 170 for row in rows)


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
    """One stop for each thing a rival does, none twice, none missed; its marks and money are that move's."""
    app = window
    app.start(GameConfig(players=4, human_seat=0, bots=["heuristic"] * 4, seed=2))
    session, shown, told = app.session, [], 0
    while session.committed.turn < 58:
        until(app, lambda: app.holding or session.human_to_move)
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
    assert len(shown) > 40


def test_shift_next_goes_to_the_end_of_the_turn(window):
    app = window
    app.start(GameConfig(players=4, human_seat=None, bots=["heuristic"] * 4, seed=2))
    session = app.session
    while session.committed.turn < 30:
        until(app, lambda: app.holding)
        if app.held is session.recaps.current:                          # in the middle of a turn
            turn = app.held.turn
            app.next(whole_turn=True)
            until(app, lambda: app.holding)
            assert app.held.turn > turn or app.held is session.recaps.last
        else:
            app.next()


def test_every_rivals_turn_waits_for_next(window):
    app = window
    app.stepping.set("turn")
    app.start(GameConfig(players=4, human_seat=0, bots=["heuristic"] * 4, seed=2))
    session, seen = app.session, []
    while len(seen) < 24:
        until(app, lambda: app.holding or session.human_to_move)
        if app.holding:
            recap = app.recap
            assert recap is session.recaps.last and recap.seat != 0 and app.watching and app.keys.mode() is Mode.WAIT
            assert next(h for h in app.chrome.painter.hot if h.name == "Next").command == "next"
            assert app.canvas.find_withtag("marks")
            seen.append(recap.turn)
            played = session.moves_played
            for _ in range(5):
                app.root.update()
            assert session.moves_played == played                     # nothing goes on by itself
            app.root.event_generate("<Key-space>") if app.root.focus_get() else app.next()
            if app.holding:
                app.next()
        else:
            person(session)
            app._after_human(True, session.moves_played - 1)
    assert seen == sorted(set(seen)) and len({turn % 4 for turn in seen}) == 3      # every rival, each turn once


def test_turns_go_on_by_themselves_when_asked(window):
    app = window
    app.stepping.set("off")
    app.delay.set(15)
    app.start(GameConfig(players=3, human_seat=None, bots=["heuristic"] * 3, seed=2))
    until(app, lambda: app.session.committed.turn > 12, seconds=20)
    assert not app.holding


def test_automatic_play_leaves_time_to_read(window):
    """Without Next every move still stops, for longer the more there is to read, and then goes on alone."""
    app = window
    app.stepping.set("off")
    app.delay.set(300)
    app.pace.set(0.05)                                                  # the test reads fast
    times, numbers, show = [], [], app._show_until_next

    def noting(recap):
        show(recap)
        news = app.held.steps[app.fresh:]
        app.pace.set(1.0)
        times.append((sum(len(step.text(app.session.names)) for step in news), app._reading_ms()))
        app.pace.set(0.05)
        numbers.extend(step.number for step in news)

    app._show_until_next = noting
    app.start(GameConfig(players=4, human_seat=None, bots=["heuristic"] * 4, seed=2))
    until(app, lambda: len(times) >= 14, 30)
    assert numbers == list(range(1, len(numbers) + 1))                  # every step had its stop
    assert all(1500 + 50 * letters <= ms or ms == 9000 for letters, ms in times)
    assert max(ms for _, ms in times) > 2500

    until(app, lambda: app.holding)                                     # pausing holds what is on show ...
    app.toggle_pause()
    stops, end = len(times), time.monotonic() + 1.5
    while time.monotonic() < end:
        app.root.update()
    assert app.paused.get() and app.holding and len(times) == stops
    app.toggle_pause()                                                  # ... and it goes on from there
    until(app, lambda: len(times) > stops)


def test_one_conversation_at_a_time_and_gone_with_its_turn(window):
    app = window
    app.start(GameConfig(players=4, human_seat=None, bots=["heuristic"] * 4, seed=3))
    app._cancel_tick()
    while not app.session.over and app.session.committed.turn < 40:
        if app.holding:
            app.next()
            app._cancel_tick()
            assert not app.bubbles.showing and not app.bubbles.waiting
        before = app.bubbles.heard
        app.session.bot_step()
        app._after_bot()
        app._cancel_tick()
        assert len(app.bubbles.showing) <= 1                        # one line opens; its answers follow in time
        assert app.bubbles.heard >= before


def test_the_harbor_lives_without_moving_the_game(window):
    app = window
    app.start(GameConfig(players=4, human_seat=None, bots=["heuristic"] * 4, seed=14))
    app._cancel_tick()
    app.ambience.stop()
    while app.session.committed.turn < 26:
        app.session.bot_step()
    app.holding = False
    app.refresh()
    pieces = [item for items in app.renderer.items for item in items]
    places = [app.canvas.coords(item) for item in pieces]

    def shown(seat=None):
        return sum(app.canvas.itemcget(part[0], "state") == "normal" for part in app.ambience.loops if part[1] == seat)
    maker = next(part[1] for part in app.ambience.loops if part[1] >= 0)
    for working in (None, maker):
        app.ambience._working = lambda: working
        most = 0
        for _ in range(200):
            app.ambience.clock += 1
            app.ambience._show()
            most = max(most, shown(maker))
        assert bool(most) == (working is not None)                  # machines run only where goods were just made
    assert places == [app.canvas.coords(item) for item in pieces]   # ships and pieces lie still
    kinds = {what for _, what, *_ in app.scene.workings(app.drawn_state)}
    assert {"smoke", "fan", "beacon"} <= kinds
    app.lively.set(False)
    app.ambience.switched()
    assert not app.canvas.find_withtag("ambient")


def test_a_new_table_has_one_house_bot(window):
    from harbor_sim.gui.dialogs import SetupDialog
    for players in (3, 4, 5):
        dialog = SetupDialog(window.root, True, "", GameConfig(players=players))
        house = not dialog.house_problem
        dialog._ok()
        config = dialog.result
        rivals = [kind for seat, kind in enumerate(config.bots) if seat != config.human_seat]
        assert len(rivals) == players - 1 and rivals.count("house") == house and "random" not in rivals
        assert "evolved" in rivals or players == 3
