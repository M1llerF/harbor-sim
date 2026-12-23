"""The three ways to act (the player-aid card, board clicks, drags) and the turn's confirmations.

All of it drives the real window with synthetic pointer events (see test_gui.Pointer)."""

import random
from collections import Counter

from harbor_sim.agents import RandomAgent
from harbor_sim.components import COLORS
from harbor_sim.decisions import ChooseAction
from harbor_sim.engine import final_scores
from harbor_sim.gui.aid import AID_HOTSPOTS, TURN_STEPS, availability, menu_label
from harbor_sim.gui.geometry import Rect
from harbor_sim.interact.flow_run import CardAction
from harbor_sim.interact.pieces import container, factory, ship_token
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.specs import tray
from harbor_sim.state import Location, Side, setup_game
from harbor_sim.view import observe
from harbor_sim.zones import SUPPLY, Piece, dock, lot, track

from .builders import B, W, game, stock
from .test_gui import Pointer, photo_window, seat_session, strip_point, window  # noqa: F401  (fixtures)
from .test_keys import stocked


def test_the_card_draws_dimmed_panels_and_the_turn_step(photo_window):
    app, pointer = photo_window, Pointer(photo_window)
    seat_session(app, game(4, first=0), human=0)
    catalog = app.session.catalog()
    by_action = catalog.by_action()
    expected = {h.name: availability(catalog, by_action, h) for h in AID_HOTSPOTS}
    assert app.chrome.aid.state == expected
    dimmed = [h for h in AID_HOTSPOTS if not expected[h.name].available and h.action is not CardAction.END_TURN]
    assert dimmed and len(app.canvas.find_withtag("aid")) == len(dimmed) + 1      # and the End turn button
    # Hovering a dimmed panel tells why.
    repay = next(h for h in AID_HOTSPOTS if h.action is CardAction.REPAY_LOAN)
    x, y = app.chrome.aid.hotspot_rect(repay).center
    app._hover(pointer.event(x, y))
    assert app.canvas.find_withtag("tooltip") and app.chrome.tooltip(app.hovered) == "Repay Loan: no loan to repay"
    # Clicking it does nothing but say so.
    pointer.click((x, y))
    assert app.session.flow is None and "no loan to repay" in app.message_text
    # The current turn step is outlined.
    step = TURN_STEPS[app.session.state.turn_state.stage].on(app.scene.card)
    x0, y0, x1, y1 = app.canvas.bbox("aid-step")
    assert Rect(x0, y0, x1, y1).contains(*app.renderer.to_canvas(*step.center))
    assert not app.errors


def test_a_board_menu_starts_the_chosen_entry(window):
    app, pointer = window, Pointer(window)
    menus = []
    app.post_menu = lambda menu, at: menus.append(menu)
    seat_session(app, game(4, first=0), human=0)
    pointer.click(pointer.region(track(Piece.FACTORY, 0)))
    labels = [label for label, _ in app.menu_entries]
    assert menus and labels == [menu_label(e) for e in app.session.catalog().at_zone(track(Piece.FACTORY, 0))]
    assert all(label.startswith("Build: ") and label.endswith("($6)") for label in labels)
    app.menu.invoke(1)
    assert [type(m).__name__ for m in app.session.turn_moves()] == ["BuildFactory"]
    # Your factory lot: Produce or Reprice.
    stored = lot(Side.FACTORY, 0, 2)
    pointer.click(pointer.sprite(stored, container(app.session.state.players[0].board.factories[0])))
    assert [label for label, _ in app.menu_entries] == ["Produce (pay the $1 wage)", "Reprice: factory store"]
    assert not app.errors


def test_a_missed_crate_and_then_your_own_lot_start_nothing(window):
    app, pointer = window, Pointer(window)
    app.paused.set(True)
    app.post_menu = lambda menu, at: None
    empty_lot = lot(Side.HARBOR, 0, 5)
    for clicks in (0, 2):                             # a miss takes no crate, and a double click puts it back
        seat_session(app, stocked(), human=0)
        for _ in range(clicks):
            pointer.click(pointer.sprite(lot(Side.FACTORY, 1, 2), container(B)))
        pointer.click(pointer.region(empty_lot))
        flow = app.session.flow
        assert flow is None or (flow.flow.name, flow.taken) == ("Factory Purchase", 0)
    assert [label for label, _ in app.menu_entries] == ["Reprice: harbor store"]
    app.menu.invoke(0)
    assert app.session.flow.flow.name == "Reprice"
    assert not app.errors


def default_produce_layout(state):
    """Where "Done" puts the new containers: (price, colour) -> count added."""
    session = GameSession(GameConfig(players=state.num_players, human_seat=0, bots=["random"] * 4, seed=0))
    session.state = state.clone()
    entry = next(e for e in session.catalog().entries() if e.flow == "Produce")
    before = Counter({(p, c): n for p, stored in state.players[0].board.factory_district.lots.items()
                      for c, n in stored.items()})
    assert session.start_flow(entry) and session.flow_step("done")
    after = Counter({(p, c): n for p, stored in session.state.players[0].board.factory_district.lots.items()
                     for c, n in stored.items()})
    return after - before


def crafted_turn_state():
    """Player 0 to act, holding a loan they could repay: two actions do not end the turn, so End turn is needed."""
    state = game(4, first=0)
    me = state.players[0]
    me.loans, me.cash = 1, me.cash + 10
    state.supply.loan_cards -= 1
    return state


def test_the_same_turn_three_ways(window):
    """Build a factory and Produce, then End turn and confirm: by the control strip's buttons, by
    board-click menus and click-to-place, and by drags. All three commit the same state."""
    app, pointer = window, Pointer(window)
    app.paused.set(True)  # the bots wait, so the committed states can be compared
    app.post_menu = lambda menu, at: None
    start = crafted_turn_state()
    color = next(c for c in COLORS if c not in start.players[0].board.factories)
    build_label = f"Build: {color.value} factory ($6)"
    results = {}

    def button(action):
        return strip_point(app, action=action)

    def invoke(label):
        labels = [text for text, _ in app.menu_entries]
        app.menu.invoke(labels.index(label))
        app.root.update()

    def confirm():
        assert app.confirm_panel is not None and app.session.pending_commit == "you end your turn"
        app.confirm_panel.footer["Confirm"].invoke()
        app.root.update()
        assert app.confirm_panel is None and app.session.turn is None
        results[way] = app.session.committed.clone()

    # (a) The strip: BUILD gives a menu of what can be built. MAKE starts Produce, Done sets the default prices.
    way = "strip"
    seat_session(app, start.clone(), human=0)
    pointer.click(button(CardAction.BUILD))
    invoke(build_label)
    after_build = app.session.state.clone()
    pointer.click(button(CardAction.PRODUCE))
    assert app.session.flow is not None and app.session.flow.flow.name == "Produce"
    assert app.flow_op("done")
    assert not app.session.pending_commit  # a loan can still be repaid: the turn goes on
    pointer.click(button(CardAction.END_TURN))
    confirm()

    placed = default_produce_layout(after_build)
    assert sum(placed.values()) == 2

    def place_new(move):
        """Puts each new container from the tray where "Done" put it in (a)."""
        for (price, c), n in placed.items():
            for _ in range(n):
                src = SUPPLY if way == "drag" else tray(0, Side.FACTORY)
                move(pointer.sprite(src, container(c)), pointer.region(lot(Side.FACTORY, 0, price)))

    # (b) Board clicks: the factory track's menu, your factory lot's menu, then click-to-place.
    way = "board"
    seat_session(app, start.clone(), human=0)
    pointer.click(pointer.region(track(Piece.FACTORY, 0)))
    invoke(build_label)
    stored_color = start.players[0].board.factories[0]
    pointer.click(pointer.sprite(lot(Side.FACTORY, 0, 2), container(stored_color)))
    invoke("Produce (pay the $1 wage)")

    def click_to_place(piece, target):
        pointer.click(piece)
        assert app.drag.selected is not None, app.message_text
        pointer.click(target)
        assert app.drag.selected is None
    place_new(click_to_place)
    assert app.flow_op("done")
    pointer.click(button(CardAction.END_TURN))
    confirm()

    # (c) Drags: the factory from the supply onto the track, then the new containers from the supply onto
    # their lots. The first of them starts Produce.
    way = "drag"
    seat_session(app, start.clone(), human=0)
    verdict, _ = pointer.drag(pointer.sprite(SUPPLY, factory(color)), pointer.region(track(Piece.FACTORY, 0)))
    assert verdict, app.message_text
    def drag(piece, target):
        verdict, _ = pointer.drag(piece, target)
        assert verdict, app.message_text
    place_new(drag)
    assert app.flow_op("done")
    pointer.click(button(CardAction.END_TURN))
    confirm()

    assert results["strip"] == results["board"] == results["drag"]
    me = results["strip"].players[0]
    assert color in me.board.factories and me.loans == 1 and results["strip"].current == 1
    assert not app.errors and not app.renderer.images.missing


def test_the_confirm_panel_opens_at_every_commit_point(window):
    app = window
    app.paused.set(True)
    reasons = Counter()
    players, seed = 4, 8
    rng = random.Random(seed)
    first = setup_game(players, "standard", seed).first_player
    app.start(GameConfig(players=players, human_seat=first, bots=["random"] * players, seed=seed))
    app._cancel_tick()
    session = app.session
    helper = RandomAgent(seed)
    while not session.over and session.state.turn < 45:
        if not session.human_to_move:
            session.bot_step()
            app.refresh()
            continue
        app.refresh()
        assert (app.confirm_panel is not None) == bool(session.pending_commit)
        if session.pending_commit:
            reasons[session.pending_commit] += 1
            if rng.random() < 0.3:  # undo the last move (and an End turn after it): it is really taken back
                applied = session.turn.applied
                before = applied[-2 if app._ended_by_hand and len(applied) > 1 else -1].before
                app.confirm_panel.footer["Undo last"].invoke()
                assert session.state == before and app.confirm_panel is None
                continue
            app.confirm_panel.footer["Confirm"].invoke()
            assert app.confirm_panel is None and session.turn is None
            continue
        move = helper.choose(observe(session.state, session.human), session.legal_moves_for_human())
        if isinstance(session.state.pending, ChooseAction):
            assert session._play_human(move)  # into the open turn
        else:
            session.play(move)  # an answer: committed at once, no dialog
            app.refresh()
            assert app.confirm_panel is None
    assert reasons["you end your turn"] and reasons["your actions are used up: the turn ends"]
    assert not app.errors


def test_the_totals_stay_hidden_until_the_last_turn_is_confirmed(window, monkeypatch):
    app, asked = window, []
    app.paused.set(True)
    monkeypatch.setattr(GameSession, "scores", lambda self: asked.append(self.turn is None) or final_scores(self.state))
    ending, stalling = game(4, first=0), game(4, first=0)
    for color in (B, W):
        ending.supply.containers[color] = 0
    stalling.turn = 400
    for state in (stalling, ending):                  # stopped at the longest game, and played to its end
        seat_session(app, state, human=0)
        assert app.end_turn() and app.session.pending_commit
        app.show_scores()
        assert not app.session.over and not asked
    app.confirm_panel.footer["Confirm"].invoke()
    assert app.session.over and asked and all(asked)


def test_back_reopens_the_last_action_at_its_last_step(window):
    app, pointer = window, Pointer(window)
    app.paused.set(True)
    seat_session(app, game(3, first=0), human=0)
    me = 0
    entry = next(e for e in app.session.catalog().entries() if e.flow == "Produce")
    assert app.start_entry(entry) and app.flow_op("done")
    # The second action: sail to the Bank. The turn ends. The dialog offers Back for a flow with steps.
    verdict, _ = pointer.drag(pointer.sprite(dock(Location.OCEAN), ship_token(me)), pointer.region(dock(Location.BANK)))
    assert verdict, app.message_text
    if app.session.flow is not None:
        assert app.flow_op("done")
    dialog = app.confirm_panel
    assert dialog is not None and app.session.pending_commit == "your actions are used up: the turn ends"
    assert "Back" in dialog.footer
    first_action = app.session.turn.applied[0].after
    dialog.footer["Back"].invoke()
    assert app.confirm_panel is None and app.session.flow is not None and app.session.flow.flow.name == "Sail"
    assert app.session.state == first_action and app.session.flow.step.field == "to"  # choose again
    assert app.flow_op("cancel") and app.session.turn.open
    # A delivery is a commit point too.
    s = app.session.state.clone()
    stock(s, s.players[me].ship.cargo, W)
    app.session.state = s
    app.refresh()
    verdict, _ = pointer.drag(pointer.sprite(dock(Location.OCEAN), ship_token(me)),
                              pointer.region(dock(Location.CONTAINER_ISLAND)))
    assert verdict and app.confirm_panel is not None
    assert app.session.pending_commit == "your delivery starts an auction and ends your turn"
    app.confirm_panel.footer["Undo last"].invoke()
    assert app.confirm_panel is None and app.session.state == s
    assert not app.errors
