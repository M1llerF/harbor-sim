"""The control strip (gui/strip.py): one button for every action the catalog offers, dimmed with
the reason when not possible."""

from harbor_sim.gui.strip_painter import CONTEXT, TOOLBAR
from harbor_sim.interact.flow_run import CardAction

from .builders import game
from .test_gui import Pointer, seat_session, strip_point, window  # noqa: F401  (the window fixture)

A = CardAction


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
    app._hover(pointer.event(*strip_point(app, action=dimmed)))
    assert by_action[dimmed].reason in app.chrome.tooltip(app.hovered) and app.canvas.find_withtag("tooltip")
    pointer.click(strip_point(app, action=dimmed))
    assert app.session.flow is None and by_action[dimmed].reason in app.message_text
    assert not app.errors
