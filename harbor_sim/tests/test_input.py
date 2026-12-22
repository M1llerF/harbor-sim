"""The three ways to act (the player-aid card, board clicks, drags) and the turn's confirmations.

The card's hotspot table is checked headless; the rest drives the real window with synthetic
pointer events (see test_gui.Pointer), on a real Tk root."""

import random
from collections import Counter

from harbor_sim.agents import RandomAgent
from harbor_sim.components import COLORS
from harbor_sim.decisions import ChooseAction
from harbor_sim.gui.aid import AID_HOTSPOTS, TURN_STEPS, availability, hotspot_entries, menu_label
from harbor_sim.gui.scene import Rect
from harbor_sim.interact.catalog import ActionCatalog
from harbor_sim.interact.flows import CardAction
from harbor_sim.interact.pieces import container, factory, ship_token
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.specs import tray
from harbor_sim.state import Location, Side, setup_game
from harbor_sim.view import observe
from harbor_sim.zones import SUPPLY, Piece, ZoneKind, bank_cash, bank_lot, dock, lot, track

from .builders import W, game, stock
from .test_gui import Pointer, seat_session, window  # noqa: F401  (the window fixture)

K = ZoneKind


def overlap(a: Rect, b: Rect) -> bool:
    return a.x0 < b.x1 and b.x0 < a.x1 and a.y0 < b.y1 and b.y0 < a.y1


def human_decisions(players: int, seed: int, every: int = 3, max_turns: int = 40):
    """Sessions at the human's action decisions of a game where everyone plays at random."""
    first = setup_game(players, "standard", seed).first_player
    session = GameSession(GameConfig(players=players, human_seat=first, bots=["random"] * players, seed=seed))
    helper = RandomAgent(seed)
    seen = 0
    while not session.over and session.state.turn < max_turns:
        if session.human_to_move:
            if isinstance(session.state.pending, ChooseAction):
                seen += 1
                if seen % every == 0:
                    yield session
            move = helper.choose(observe(session.state, session.human), session.legal_moves_for_human())
            session.play(move)
        else:
            session.bot_step()


def test_card_hotspots_lie_on_the_card_apart_and_cover_every_action():
    for hotspot in AID_HOTSPOTS:
        r = hotspot.rect
        assert 0 <= r.x0 < r.x1 <= 1 and 0 <= r.y0 < r.y1 <= 1, hotspot.name
    for k, a in enumerate(AID_HOTSPOTS):
        for b in AID_HOTSPOTS[k + 1:]:
            assert not overlap(a.rect, b.rect), (a.name, b.name)
    for step in TURN_STEPS.values():
        assert 0 <= step.x0 < step.x1 <= 1 and 0 <= step.y0 < step.y1 <= 1
        assert not any(overlap(step, h.rect) for h in AID_HOTSPOTS)
    covered = {h.action for h in AID_HOTSPOTS}
    by_action = ActionCatalog(observe(game(3), 0)).by_action()
    assert set(by_action) <= covered
    assert {h.name for h in AID_HOTSPOTS if h.action is CardAction.BUILD} == {"Build A: a factory",
                                                                              "Build B: a warehouse"}


def test_card_dimming_follows_the_catalog():
    checked = Counter()
    for players, seed in ((3, 1), (4, 2), (5, 3)):
        for session in human_decisions(players, seed):
            catalog = session.catalog()
            by_action = catalog.by_action()
            for hotspot in AID_HOTSPOTS:
                found = availability(catalog, by_action, hotspot)
                entries = hotspot_entries(catalog, hotspot)
                if hotspot.pick is None:
                    assert found == by_action[hotspot.action], hotspot.name
                else:  # narrowed: dimmed whenever the action is, and whenever nothing fits
                    assert found.available == (by_action[hotspot.action].available and bool(entries)), hotspot.name
                    assert all(hotspot.pick(entry.prefill[0][1]) for entry in entries)
                if found.available:
                    assert entries and all(entry.action is hotspot.action for entry in entries), hotspot.name
                else:
                    assert found.reason, hotspot.name
                checked[found.available] += 1
    assert checked[True] and checked[False]


def test_the_card_draws_dimmed_panels_and_the_turn_step(window):
    app, pointer = window, Pointer(window)
    seat_session(app, game(4, first=0), human=0)
    catalog = app.session.catalog()
    by_action = catalog.by_action()
    expected = {h.name: availability(catalog, by_action, h) for h in AID_HOTSPOTS}
    assert app.aid.state == expected
    dimmed = [h for h in AID_HOTSPOTS if not expected[h.name].available and h.action is not CardAction.END_TURN]
    images = [item for item in app.canvas.find_withtag("aid") if app.canvas.type(item) == "image"]
    assert dimmed and len(images) == len(dimmed)
    # Hovering a dimmed panel tells why.
    repay = next(h for h in AID_HOTSPOTS if h.action is CardAction.REPAY_LOAN)
    x, y = app.aid.hotspot_rect(repay).center
    app._hover(pointer.event(x, y))
    tip = [app.canvas.itemcget(i, "text") for i in app.canvas.find_withtag("tooltip") if app.canvas.type(i) == "text"]
    assert tip == ["Repay Loan: no loan to repay"]
    # Clicking it does nothing but say so.
    pointer.click((x, y))
    assert app.session.flow is None and "no loan to repay" in app.message_label.cget("text")
    # The current turn step is outlined.
    outlines = [app.canvas.coords(i) for i in app.canvas.find_withtag("aid") if app.canvas.type(i) == "rectangle"]
    step = TURN_STEPS[app.session.state.turn_state.stage].on(app.scene.card)
    corner = app.renderer.to_canvas(step.x0, step.y0)
    assert any(abs(c[0] - corner[0]) < 1 and abs(c[1] - corner[1]) < 1 for c in outlines)
    assert not app.errors


def zone_point(app, zone):
    """A point that clicks this zone: its centre, if nothing else answers there."""
    found = [q for z, q, _ in app.scene.zone_rects(app.drawn_state, (zone,)) if z == zone]
    if not found:
        return None
    x, y = found[0].center
    piece = app.renderer.sprite_at(x, y)
    clicked = app.renderer.sprites[piece].zone if piece is not None else app.scene.zone_at(x, y, app.drawn_state)
    return (x, y) if clicked == zone else None


def test_board_clicks_offer_the_entries_of_the_place(window):
    app, pointer = window, Pointer(window)
    offered = []
    app.offer = lambda rows, at: offered.append([label for label, _ in rows])
    kinds = Counter()
    for players, seed in ((4, 5), (3, 6)):
        first = setup_game(players, "standard", seed).first_player
        app.start(GameConfig(players=players, human_seat=first, bots=["random"] * players, seed=seed))
        app._cancel_tick()
        session = app.session
        for state in [s.state.clone() for s in human_decisions(players, seed, every=2, max_turns=30)]:
            session.state = state
            app.refresh()
            me = session.human
            others = state.opponents(me)
            zones = [track(Piece.FACTORY, me), track(Piece.WAREHOUSE, me), dock(Location.BANK),
                     dock(Location.CONTAINER_ISLAND), *(lot(Side.FACTORY, me, p) for p in (1, 2, 3, 4)),
                     *(lot(Side.HARBOR, me, p) for p in (2, 4, 6)),
                     *(lot(Side.FACTORY, o, p) for o in others for p in (1, 2, 3, 4)),
                     *(dock(Location.HARBOR, o) for o in others), *(bank_lot(i) for i in range(3)),
                     *(bank_cash(i) for i in range(3))]
            for zone in zones:
                at = zone_point(app, zone)
                if at is None:
                    continue
                expected = [menu_label(e) for e in session.catalog().at_zone(zone) if not e.current]
                offered.clear()
                pointer.click(at)
                app.drag.select(None)
                if expected:
                    assert offered == [expected], (zone, offered, expected)
                    kinds[zone.kind] += 1
                else:
                    assert not offered, zone
                assert session.flow is None and session.turn is None
    for kind in (K.FACTORY_TRACK, K.WAREHOUSE_TRACK, K.FACTORY_LOT, K.DOCK, K.BANK_LOT, K.BANK_CASH):
        assert kinds[kind], kind
    assert not app.errors


def test_a_board_menu_starts_the_chosen_entry(window):
    app, pointer = window, Pointer(window)
    menus = []
    app.post_menu = lambda menu, x, y: menus.append(menu)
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
    """Build a factory and Produce, then End turn and confirm: by card clicks, by board-click menus
    and click-to-place, and by drags. All three commit the same state."""
    app, pointer = window, Pointer(window)
    app.paused.set(True)  # the bots wait, so the committed states can be compared
    app.post_menu = lambda menu, x, y: None
    start = crafted_turn_state()
    color = next(c for c in COLORS if c not in start.players[0].board.factories)
    build_label = f"Build: {color.value} factory ($6)"
    results = {}

    def hotspot(name):
        return app.aid.hotspot_rect(next(h for h in AID_HOTSPOTS if h.name == name)).center

    def invoke(label):
        labels = [text for text, _ in app.menu_entries]
        app.menu.invoke(labels.index(label))
        app.root.update()

    def confirm():
        assert app.confirm_dialog is not None and app.session.pending_commit == "you end your turn"
        app.confirm_dialog.buttons["Confirm"].invoke()
        app.root.update()
        assert app.confirm_dialog is None and app.session.turn is None
        results[way] = app.session.committed.clone()

    # (a) The card: Build A gives a menu of colours; Produce starts its flow, Done sets the default prices.
    way = "card"
    seat_session(app, start.clone(), human=0)
    pointer.click(hotspot("Build A: a factory"))
    invoke(build_label)
    after_build = app.session.state.clone()
    pointer.click(hotspot("Produce"))
    assert app.session.flow is not None and app.session.flow.flow.name == "Produce"
    assert app.flow_op("done")
    assert not app.session.pending_commit  # a loan can still be repaid: the turn goes on
    pointer.click(hotspot("End turn"))
    confirm()

    placed = default_produce_layout(after_build)
    assert sum(placed.values()) == 2

    def place_new(move):
        """Puts each new container from the tray where "Done" put it in (a)."""
        for (price, c), n in placed.items():
            for _ in range(n):
                src = tray(0, Side.FACTORY)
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
        assert app.drag.selected is not None, app.message_label.cget("text")
        pointer.click(target)
        assert app.drag.selected is None
    place_new(click_to_place)
    assert app.flow_op("done")
    app.end_button.invoke()
    confirm()

    # (c) Drags: the factory from the supply onto the track; a stored container to $3 and back
    # starts Produce; the new containers from the tray onto their lots.
    way = "drag"
    seat_session(app, start.clone(), human=0)
    verdict, _ = pointer.drag(pointer.sprite(SUPPLY, factory(color)), pointer.region(track(Piece.FACTORY, 0)))
    assert verdict, app.message_label.cget("text")
    verdict, _ = pointer.drag(pointer.sprite(lot(Side.FACTORY, 0, 2), container(stored_color)),
                              pointer.region(lot(Side.FACTORY, 0, 3)))
    assert verdict and app.session.flow.flow.name == "Produce", app.message_label.cget("text")
    verdict, _ = pointer.drag(pointer.sprite(lot(Side.FACTORY, 0, 3), container(stored_color)),
                              pointer.region(lot(Side.FACTORY, 0, 2)))
    assert verdict, app.message_label.cget("text")

    def drag(piece, target):
        verdict, _ = pointer.drag(piece, target)
        assert verdict, app.message_label.cget("text")
    place_new(drag)
    assert app.flow_op("done")
    app.end_button.invoke()
    confirm()

    assert results["card"] == results["board"] == results["drag"]
    me = results["card"].players[0]
    assert color in me.board.factories and me.loans == 1 and results["card"].current == 1
    assert not app.errors and not app.renderer.images.missing


def test_the_confirm_dialog_opens_at_every_commit_point(window):
    app = window
    app.paused.set(True)
    reasons = Counter()
    for players, seed in ((3, 7), (4, 8)):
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
            assert (app.confirm_dialog is not None) == bool(session.pending_commit)
            if session.pending_commit:
                reasons[session.pending_commit] += 1
                if rng.random() < 0.3:  # undo the last move: it is really taken back
                    before = session.turn.applied[-1].before
                    app.confirm_dialog.buttons["Undo last"].invoke()
                    assert session.state == before and app.confirm_dialog is None
                    continue
                app.confirm_dialog.buttons["Confirm"].invoke()
                assert app.confirm_dialog is None and session.turn is None
                continue
            move = helper.choose(observe(session.state, session.human), session.legal_moves_for_human())
            if isinstance(session.state.pending, ChooseAction):
                assert session._play_human(move)  # into the open turn
            else:
                session.play(move)  # an answer: committed at once, no dialog
                app.refresh()
                assert app.confirm_dialog is None
    assert reasons["you end your turn"] and reasons["your actions are used up: the turn ends"]
    assert not app.errors


def test_back_reopens_the_last_action_at_its_last_step(window):
    app, pointer = window, Pointer(window)
    app.paused.set(True)
    seat_session(app, game(3, first=0), human=0)
    me = 0
    entry = next(e for e in app.session.catalog().entries() if e.flow == "Produce")
    assert app.start_entry(entry) and app.flow_op("done")
    # The second action: sail to the Bank. The turn ends; the dialog offers Back for a flow with steps.
    verdict, _ = pointer.drag(pointer.sprite(dock(Location.OCEAN), ship_token(me)), pointer.region(dock(Location.BANK)))
    assert verdict, app.message_label.cget("text")
    if app.session.flow is not None:
        assert app.flow_op("done")
    dialog = app.confirm_dialog
    assert dialog is not None and app.session.pending_commit == "your actions are used up: the turn ends"
    assert "Back" in dialog.buttons
    first_action = app.session.turn.applied[0].after
    dialog.buttons["Back"].invoke()
    assert app.confirm_dialog is None and app.session.flow is not None and app.session.flow.flow.name == "Sail"
    assert app.session.state == first_action and app.session.flow.step.field == "to"  # choose again
    assert app.flow_op("cancel") and app.session.turn.open
    # A delivery is a commit point too.
    s = app.session.state.clone()
    stock(s, s.players[me].ship.cargo, W)
    app.session.state = s
    app.refresh()
    verdict, _ = pointer.drag(pointer.sprite(dock(Location.OCEAN), ship_token(me)),
                              pointer.region(dock(Location.CONTAINER_ISLAND)))
    assert verdict and app.confirm_dialog is not None
    assert app.session.pending_commit == "your delivery starts an auction and ends your turn"
    app.confirm_dialog.buttons["Undo last"].invoke()
    assert app.confirm_dialog is None and app.session.state == s
    assert not app.errors
