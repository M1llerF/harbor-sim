"""The control strip (gui/strip.py): one button for every action the catalog offers, dimmed with
the reason when not possible; the flow bar's step controls; the supply as it is in the state; the
log panel; and pixels only from the master palette."""

import numpy as np

from harbor_sim.gui.strip_painter import BLOCKS, CONTEXT, TOOLBAR, StripPainter
from harbor_sim.gui.tools.pixel.art.master import MASTER
from harbor_sim.interact.flow_run import CardAction
from harbor_sim.zones import SUPPLY

from .builders import game
from .test_gui import Pointer, seat_session, strip_hot, strip_point, window  # noqa: F401  (the window fixture)

A = CardAction
PALETTE = {tuple(rgb) for rgb in MASTER.values()}


def test_a_painted_strip_uses_the_master_palette_and_fits_its_blocks():
    painter = StripPainter(lambda text, size: len(text) * size * 0.6)
    painter.turn("orange", 12, 3, 1)
    painter.toolbar({A.SAIL: "off"}, {A.SAIL: "no ship"})
    painter.context([(A.TAKE_LOAN, "LOAN", "yellow", None)])
    painter.end()
    painter.menu()
    colours = {tuple(int(v) for v in rgb) for rgb in np.unique(painter.a.reshape(-1, 3), axis=0)}
    assert colours <= PALETTE, colours - PALETTE
    sail = next(hot for hot in painter.hot if hot.action is A.SAIL)
    assert not sail.enabled and "no ship" in sail.tip
    for hot in painter.hot:
        assert 0 <= hot.rect.x0 < hot.rect.x1 <= 640 and 332 <= hot.rect.y0 < hot.rect.y1 <= 360, hot


def test_every_offered_action_has_a_button_dimmed_when_not_possible(window):
    app = window
    seat_session(app, game(4, first=0), human=0)
    by_action = app.session.catalog().by_action()
    hots = {hot.action: hot for hot in app.chrome.painter.hot if hot.action is not None}
    for action, _, _ in TOOLBAR:
        assert hots[action].enabled == by_action[action].available, action
    for action, _, _ in CONTEXT:                       # a chip only while it can be used
        if by_action[action].available:
            assert action in hots or (action is A.REPAY_LOAN and A.TAKE_LOAN in hots), action
        else:
            assert action not in hots, action
    assert A.END_TURN in hots
    # A dimmed button says why on hover and on a click, and starts nothing.
    dimmed = next(action for action, _, _ in TOOLBAR if not by_action[action].available)
    pointer = Pointer(app)
    pointer.click(strip_point(app, action=dimmed))
    assert app.session.flow is None and by_action[dimmed].reason in app.message_text
    assert not app.errors


def test_the_flow_bar_shows_the_steps_controls(window):
    app = window
    pointer = Pointer(app)
    app.post_menu = lambda menu, x, y: None
    seat_session(app, game(4, first=0), human=0)
    pointer.click(strip_point(app, action=A.PRODUCE))
    assert app.session.flow is not None and app.session.flow.flow.name == "Produce"
    commands = {hot.command for hot in app.chrome.painter.hot}
    assert {"done", "back", "cancel"} <= commands
    assert not any(hot.action in {a for a, _, _ in TOOLBAR} for hot in app.chrome.painter.hot)
    pointer.click(strip_point(app, command="cancel"))
    assert app.session.flow is None
    assert any(hot.action is A.PRODUCE for hot in app.chrome.painter.hot)   # the toolbar is back
    assert not app.errors


def test_the_supply_is_drawn_as_it_is_and_its_pieces_drag(window):
    app = window
    seat_session(app, game(4, first=0), human=0)
    supply = app.session.display_state().supply
    pieces = [s for s in app.renderer.sprites if s.zone == SUPPLY and s.asset and s.asset.startswith("strip-")]
    containers = {s.token.color for s in pieces if s.token.piece.name == "CONTAINER"}
    factories = {s.token.color for s in pieces if s.token.piece.name == "FACTORY"}
    assert containers == {c for c, n in supply.containers.items() if n > 0}
    assert factories == {c for c, n in supply.factories.items() if n > 0}
    x0, x1 = BLOCKS["supply"]
    assert all(x0 <= s.x <= x1 and s.y >= 332 for s in pieces if s.token.piece.name != "AUCTION_TOKEN")
    token = [s for s in pieces if s.token.piece.name == "AUCTION_TOKEN"]   # on the BANK button
    assert len(token) == (1 if app.session.display_state().bank.auction_tokens else 0)
    assert all(strip_hot(app, action=A.CALL_BANK).rect.contains(s.x, s.y) for s in token)
    assert not app.errors


def test_log_opens_over_the_table_and_esc_closes_it(window):
    app = window
    pointer = Pointer(app)
    seat_session(app, game(4, first=0), human=0)
    pointer.click(strip_point(app, command="log"))
    assert app.chrome.log_open and app.canvas.find_withtag("log")
    assert strip_hot(app, command="log")
    assert app.chrome.log.get("1.0", "end").strip().startswith("Game start")
    app._key(type("Event", (), {"keysym": "Escape", "state": 0, "char": ""})())
    assert not app.chrome.log_open and not app.canvas.find_withtag("log")
    assert not app.errors


def test_a_delivery_shows_its_bids_once_placed():
    from harbor_sim.gui.strip_view import revealed_bids
    from harbor_sim.state import DeliveryAuction
    state = game(4, first=0)
    state.delivery = DeliveryAuction(0, bids={1: 9, 2: 12, 3: 0}, waiting=[3], candidates=(2,))
    names = [p.color.value.title() for p in state.players]
    assert revealed_bids(state, set()) == f"bids: {names[2]} $12, {names[1]} $9"
    assert revealed_bids(state, {3}) == f"bids: {names[2]} $12, {names[1]} $9, {names[3]} sealed"
    state.delivery = None
    assert revealed_bids(state, set()) == ""
