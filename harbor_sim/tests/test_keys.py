"""Keyboard play and multi-select through the real window: scripted key presses and Ctrl/Shift
clicks reach the same states as the equivalent session moves, refusals change nothing, and a
group move is one step."""

from collections import Counter

import pytest

from harbor_sim.containers import Lots
from harbor_sim.interact.flow_run import FlowRun
from harbor_sim.interact.pieces import container
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.specs import tray
from harbor_sim.moves import (ContainerBid, EndTurn, FactoryPurchase, HarborPurchase, Produce, Reprice, Sail,
                              StartBankAuction)
from harbor_sim.state import Location, Side
from harbor_sim.zones import lot

from .builders import B, G, R, W, Y, game, stock
from .test_gui import Pointer, entry, seat_session, window  # noqa: F401  (window is a fixture)

CTRL = 0x4
MODIFIERS = {"Shift": 0x1, "Control": CTRL}


def stocked():
    """Player 0 to act with white, green and red factories, $40 and five warehouses, blue at $3 and
    yellow at $4 in harbor; player 1 sells blue at $2 and two yellow at $3; player 2's harbor
    holds green at $3, red at $4 and white at $5."""
    state = game(4, first=0)
    me = state.players[0]
    me.cash, me.board.warehouses, me.board.factories = 40, 5, [W, G, R]
    me.board.factory_district.lots = {price: Counter() for price in (1, 2, 3, 4)}
    stock(state, me.board.harbor_district.lots[4], Y)
    stock(state, me.board.harbor_district.lots[3], B)
    seller = state.players[1].board
    seller.factories = [B, Y]
    seller.factory_district.lots = {price: Counter() for price in (1, 2, 3, 4)}
    stock(state, seller.factory_district.lots[2], B)
    stock(state, seller.factory_district.lots[3], Y, 2)
    harbor = state.players[2].board.harbor_district.lots
    for price, color in ((3, G), (4, R), (5, W)):
        stock(state, harbor[price], color)
    return state


def docked():
    state = stocked()
    state.players[0].ship.location, state.players[0].ship.harbor_owner = Location.HARBOR, 2
    return state


def lots(*items):
    """Lots from (price, colour[, count]) triples."""
    layout = {}
    for price, color, *count in items:
        layout.setdefault(price, Counter())[color] += count[0] if count else 1
    return Lots.of(layout)


def seat(app, state):
    seat_session(app, state, human=0)
    app.paused.set(True)
    app.canvas.focus_force()


def press(app, *keys):
    """Synthetic key presses on the table, as named in Tk ('p', 'Return', 'Control-a', 'Shift-Right')."""
    for name in keys:
        *mods, key = name.split("-")
        state = sum(MODIFIERS[mod] for mod in mods)
        app.canvas.focus_force()
        app.canvas.event_generate(f"<KeyPress-{key}>", state=state)
        app.root.update()


def reference(state, *moves):
    """The state the session reaches by playing the moves directly."""
    session = GameSession(GameConfig(players=state.num_players, human_seat=0, bots=["random"] * state.num_players,
                                     seed=0))
    session.state = state
    for move in moves:
        session.play(move)
    return repr(session.state)


KEY_TURNS = [
    ("produce", stocked, ["p", "1", "2", "3", "Return"], [Produce(lots((1, W), (2, G), (3, R)))]),
    ("factory purchase and harbor pricing", stocked,
     ["f", "Return", "space", "Tab", "space", "Right", "space", "Return", "5", "5", "6", "Return"],
     [FactoryPurchase(1, lots((2, B), (3, Y, 2)), lots((3, B), (4, Y), (5, B), (5, Y), (6, Y)))]),
    ("harbor purchase at a port", docked, ["h", "space", "Tab", "space", "Return"],
     [HarborPurchase(lots((3, G), (4, R)))]),
    ("sail with a harbor purchase", stocked, ["s", "3", "space", "Tab", "space", "Return"],
     [Sail(Location.HARBOR, 2, HarborPurchase(lots((3, G), (4, R))))]),
    # In a picking step each container has a number: its digit selects it (again: unselects), Enter takes them.
    ("harbor purchase by numbers", docked, ["h", "1", "3", "3", "2", "Return"], [HarborPurchase(lots((3, G), (4, R)))]),
    ("factory purchase by numbers", stocked, ["f", "Return", "1", "2", "3", "Return", "5", "5", "6", "Return"],
     [FactoryPurchase(1, lots((2, B), (3, Y, 2)), lots((3, B), (4, Y), (5, B), (5, Y), (6, Y)))]),
    ("reprice", stocked, ["r", "6", "5", "Tab", "2", "Return"], [Reprice(Side.HARBOR, lots((2, Y), (5, B)))]),
    ("bank container bid", stocked, ["c", "3", "space", "Return"],
     [StartBankAuction(0, ContainerBid(Lots.of({}), lots((3, B))))]),
]


@pytest.mark.parametrize("name, make, keys, moves", KEY_TURNS, ids=[turn[0] for turn in KEY_TURNS])
def test_key_only_turns_reach_the_states_of_session_moves(window, name, make, keys, moves):
    app = window
    seat(app, make())
    press(app, *keys)
    assert app.session.flow is None and app.session.turn_moves() == moves, app.message_text
    assert repr(app.session.state) == reference(make(), *moves)
    assert not app.errors


def test_end_turn_by_keys_asks_for_confirmation(window):
    app = window
    seat(app, stocked())
    press(app, "p", "1", "2", "3", "Return", "e")
    assert app.session.pending_commit and app.confirm_dialog is not None
    app.confirm_dialog.buttons["Confirm"].event_generate("<KeyPress-Return>")
    app.root.update()
    assert app.session.turn is None and app.confirm_dialog is None
    assert repr(app.session.committed) == reference(stocked(), Produce(lots((1, W), (2, G), (3, R))), EndTurn())


def test_a_disallowed_price_digit_is_refused_with_a_reason(window):
    app = window
    seat(app, stocked())
    press(app, "p")
    before = (repr(app.session.state), app.session.flow.moved)
    press(app, "7")
    assert "No $7 lot" in app.message_text and "$1/$2/$3/$4" in app.message_text
    assert (repr(app.session.state), app.session.flow.moved) == before
    press(app, "Escape", "Escape")
    assert app.session.flow is None


def test_hint_names_the_keys_of_the_current_step(window):
    app = window
    seat(app, stocked())
    assert "P produce" in app.keys.hint()
    press(app, "p")
    assert "1–4" in app.keys.hint() or "1-4" in app.keys.hint()
    press(app, "Escape", "s")
    assert "Enter" in app.keys.hint()


PRODUCED = [Produce(lots((2, W), (2, G), (2, R)))]


def test_keyboard_group_select_and_a_digit_equal_single_moves(window):
    app = window
    seat(app, stocked())
    press(app, "p", "Control-a")
    assert len(app.selection.chosen) == 3 and "3 selected" in app.picked_text()
    press(app, "2")
    assert app.session.flow.moved == 3 and not app.selection.chosen
    press(app, "BackSpace")  # the group goes back as one step
    assert app.session.flow.moved == 0
    press(app, "Control-a", "2", "Return")
    assert app.session.turn_moves() == PRODUCED
    grouped = repr(app.session.state)
    seat(app, stocked())
    press(app, "p", "2", "2", "2", "Return")
    assert app.session.turn_moves() == PRODUCED and repr(app.session.state) == grouped


def test_ctrl_click_group_drag_equals_single_moves(window):
    app, pointer = window, Pointer(window)
    seat(app, stocked())
    assert app.start_entry(entry(app, "Produce"))
    hand = tray(0, Side.FACTORY)
    for color in (W, G, R):
        event = pointer.event(*pointer.sprite(hand, container(color)))
        event.state = CTRL
        app.drag.press(event)
        app.drag.release(event)
        app.root.update()
    assert len(app.selection.chosen) == 3
    verdict, targets = pointer.drag(pointer.sprite(hand, container(G)), pointer.region(lot(Side.FACTORY, 0, 2)))
    assert verdict and lot(Side.FACTORY, 0, 2) in targets and app.session.flow.moved == 3
    assert app.done() and app.session.turn_moves() == PRODUCED
    assert repr(app.session.state) == reference(stocked(), *PRODUCED)


def test_band_and_group_picks_in_a_purchase_equal_single_picks(window):
    app, pointer = window, Pointer(window)
    bought = [FactoryPurchase(1, lots((2, B), (3, Y, 2)), lots((3, B), (4, B), (4, Y, 3)))]
    seat(app, stocked())
    press(app, "f", "Return", "Control-a", "Control-a")
    assert len(app.selection.chosen) == 3 and "3 selected ($8)" in app.picked_text()
    press(app, "Return", "Control-a", "4", "Return")
    assert app.session.turn_moves() == bought
    by_keys = repr(app.session.state)

    # The mouse: a box drawn around the seller's stock, Done, then a box round the tray and a click on $4.
    seat(app, stocked())
    press(app, "f", "Return")
    corners = [pointer.sprite(lot(Side.FACTORY, 1, price), container(color)) for price, color in ((2, B), (3, Y))]
    pointer_band(app, pointer, corners)
    assert len(app.selection.chosen) == 3
    assert app.done() and app.session.flow.step.__class__.__name__ == "Place"
    pointer_band(app, pointer, sprites(app, tray(0, Side.HARBOR)))
    pointer.click(pointer.region(lot(Side.HARBOR, 0, 4)))
    assert app.done() and app.session.turn_moves() == bought and repr(app.session.state) == by_keys
    assert by_keys == reference(stocked(), *bought)


def sprites(app, zone):
    return [(s.x, s.y) for s in app.renderer.sprites if s.zone == zone]


def pointer_band(app, pointer, points, margin=25):
    xs, ys = [x for x, _ in points], [y for _, y in points]
    start, end = (min(xs) - margin, min(ys) - margin), (max(xs) + margin, max(ys) + margin)
    controller = app.drag
    controller.press(pointer.event(*start))
    for k in range(1, 5):
        controller.motion(pointer.event(start[0] + (end[0] - start[0]) * k / 4, start[1] + (end[1] - start[1]) * k / 4))
    controller.release(pointer.event(*end))
    app.root.update()


def test_a_refused_group_move_changes_nothing(window):
    app = window
    state = stocked()
    state.players[0].cash = 7  # enough for blue at $2 and one yellow at $3, not both yellows
    seat(app, state)
    press(app, "f", "Return", "Control-a", "Control-a")
    before = (repr(app.session.state), app.session.flow.moved, app.session.flow.choices)
    press(app, "Return")
    assert app.message_text == "Not enough cash." and app.session.flow is not None
    assert (repr(app.session.state), app.session.flow.moved, app.session.flow.choices) == before


def test_flow_group_is_atomic_and_one_step_back():
    session = GameSession(GameConfig(players=4, human_seat=0, bots=["random"] * 4, seed=0))
    session.state = stocked()
    assert session.start_flow(next(e for e in session.catalog().entries() if e.flow == "Produce"))
    flow: FlowRun = session.flow
    hand = tray(0, Side.FACTORY)
    good = [(container(c), hand, lot(Side.FACTORY, 0, 2), 1) for c in (W, G)]
    bad = good + [(container(R), hand, lot(Side.HARBOR, 0, 2), 1)]
    assert not session.flow_step("group", bad) and flow.moved == 0
    assert session.flow_step("group", good) and flow.moved == 2
    assert session.flow_step("back") and flow.moved == 0
