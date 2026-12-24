"""Keyboard play and multi-select through the real window: scripted key presses reach the
same states as the equivalent session moves, refusals change nothing, a group move is one step, and
no single key press makes a sealed bid final."""

from collections import Counter

import pytest

from harbor_sim import components as C
from harbor_sim.containers import Lots
from harbor_sim.engine import apply
from harbor_sim.gui.panels import Table
from harbor_sim.interact import reasons
from harbor_sim.interact.pieces import container
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.flow_run import CardAction
from harbor_sim.interact.specs import tray
from harbor_sim.moves import (Bid, ContainerBid, EndTurn, FactoryPurchase, HarborPurchase, Produce, RaiseBankBid, Reprice,
                              Sail, StartBankAuction)
from harbor_sim.state import Location, Side
from harbor_sim.zones import ZoneId, ZoneKind, bank_bid, bank_cash, lot

from .builders import B, G, R, W, Y, begin_turn, delivering_game, game, stock
from .test_gui import Pointer, seat_session, strip_point, window  # noqa: F401  (a fixture)

CTRL = 0x4
MODIFIERS = {"Shift": 0x1, "Control": CTRL}


def stocked():
    """Player 0 to act with white, green and red factories, $40 and five warehouses, blue at $3 and
    yellow at $4 in harbor, player 1 sells blue at $2 and two yellow at $3, player 2's harbor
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
    # In a picking step a digit is a price: it selects the next container of that lot (all selected: lets go), Enter takes them.
    ("harbor purchase by price", docked, ["h", "3", "5", "5", "4", "Return"], [HarborPurchase(lots((3, G), (4, R)))]),
    ("factory purchase by price", stocked, ["f", "Return", "2", "3", "3", "Return", "5", "5", "6", "Return"],
     [FactoryPurchase(1, lots((2, B), (3, Y, 2)), lots((3, B), (4, Y), (5, B), (5, Y), (6, Y)))]),
    ("reprice", stocked, ["r", "6", "5", "Tab", "2", "Return"], [Reprice(Side.HARBOR, lots((2, Y), (5, B)))]),
    ("bank container bid", stocked, ["c", "3", "space", "Return"],
     [StartBankAuction(0, ContainerBid(Lots.of({}), lots((3, B))))]),
]


def test_key_only_turns_reach_the_states_of_session_moves(window):
    app = window
    for name, make, keys, moves in KEY_TURNS:
        seat(app, make())
        press(app, *keys)
        assert app.session.flow is None and app.session.turn_moves() == moves, (name, app.message_text)
        assert repr(app.session.state) == reference(make(), *moves), name


def outbid():
    """Player 0's blue container from the $3 lot comes back from a Bank bid. A red one stands there by now."""
    state = stocked()
    apply(state, StartBankAuction(0, ContainerBid(Lots.of({}), lots((3, B)))))
    stock(state, state.players[0].board.harbor_district.lots[3], R)
    apply(state, EndTurn())
    stock(state, state.players[1].board.harbor_district.lots[2], R, 2)
    begin_turn(state, 1)
    apply(state, RaiseBankBid(ContainerBid(Lots.of({}), lots((2, R, 2)))))
    return state


@pytest.mark.parametrize("way", ["drag to the road", "drag to a lot", "click", "menu", "keys", "reshelve"])
def test_a_digit_prices_the_container_that_just_came(window, way):
    app, pointer = window, Pointer(window)
    app.post_menu = lambda menu, at: None
    state = stocked()
    stock(state, state.players[2].board.factory_district.lots[2], G)
    seat(app, state)
    press(app, "f", "1", "2", "Return", "3")                    # the marker stays behind on the $3 lot
    shelf, came = lot(Side.FACTORY, 2, 2), G
    goods, road = pointer.sprite(shelf, container(G)), pointer.region(tray(0, Side.HARBOR))
    if way.startswith("drag"):
        pointer.drag(goods, road if way == "drag to the road" else pointer.region(lot(Side.HARBOR, 0, 6)))
    elif way == "click":
        pointer.click(goods)
        app.menu.invoke(0)                        # (another purchase is open)
        pointer.click(road)
    elif way == "menu":
        pointer.click(pointer.region(shelf))
        app.menu.invoke(0)
        press(app, "2", "Return")
    elif way == "keys":
        press(app, "Return", "f", "2", "2", "Return")
    else:
        app.session.state, came = outbid(), B     # (the same game, so the marker is remembered)
        app.refresh()
    old = Counter({(3, B): 2, (4, Y): 1} if came is G else {(3, R): 1, (4, Y): 1})
    press(app, "5")
    shown = app.session.flow.preview if app.session.flow else app.session.state
    harbor = shown.players[0].board.harbor_district.lots
    assert Counter({(p, c): n for p, held in harbor.items() for c, n in (+held).items()}) == old + Counter({(5, came): 1})


def test_a_sealed_bid_is_never_final_on_one_enter(window):
    app = window
    app.paused.set(True)
    for loans in (0, C.MAX_LOANS):
        state = delivering_game()
        state.players[1].loans = loans
        seat_session(app, state, human=1)
        press(app, "3", "Return")
        assert app.session.flow is not None and not app.session.committed.delivery.sealed
        press(app, "Return")
        assert app.session.flow is None and app.session.committed.delivery.sealed == {1: Bid(3)}
    apply(app.session.committed, Bid(3))              # the other bidder ties: the panel says what stays in and what is asked
    app.refresh()
    assert app.session.flow.tied_at == 3 and app.session.flow.amount_text(2) == "Add $2 ($5 in all)"
    assert "tied with Teal" in app.going_on_text() and "Your $3 stays in" in app.going_on_text()


def test_end_turn_by_keys_asks_for_confirmation(window):
    app = window
    seat(app, stocked())
    press(app, "p", "e")                              # unpriced goods: END TURN is grey, and E says why
    assert app.session.flow is not None and not app.session.pending_commit and "Price your new" in app.message_text
    press(app, "1", "2", "3", "Return", "e")
    assert app.session.pending_commit and app.confirm_panel is not None
    press(app, "Return")
    assert app.session.turn is None and app.confirm_panel is None
    assert repr(app.session.committed) == reference(stocked(), Produce(lots((1, W), (2, G), (3, R))), EndTurn())


def test_the_confirm_panel_names_what_the_game_priced_and_leads_back_to_it(window):
    app = window
    seat(app, stocked())
    press(app, "f", "1", "3", "Return", "e")                     # yellow stays in the tray
    assert [(g.token.color, g.dst.key) for g in app.session.filled()] == [(Y, 4)]
    assert any(isinstance(row, Table) and "$4 in your harbor store" in str(row.rows) for row in app.confirm_panel.rows)
    press(app, "p")
    assert app.confirm_panel is None and +app.session.flow.staged[tray(0, Side.HARBOR)] == Counter({Y: 1})
    press(app, "5", "e")
    assert not app.session.filled() and "Set prices" not in app.confirm_panel.footer
    assert app.session.turn_moves()[0] == FactoryPurchase(1, lots((3, Y)), lots((3, B), (4, Y), (5, Y)))


def test_the_last_price_holds_for_the_others(window):
    app = window
    seat(app, stocked())
    press(app, "p", "3")
    assert "Enter gives them $3 too" in app.going_on_text()
    press(app, "Return")
    assert app.session.turn_moves() == [Produce(lots((3, W), (3, G), (3, R)))] and not app.session.filled()


def test_what_the_arrows_lead_to_is_bought(window):
    app = window
    state = stocked()
    stock(state, state.players[1].board.factory_district.lots[3], R)
    seat(app, state)
    press(app, "f", "Return", "3")
    assert app.picked_text() == "red selected ($3)"
    press(app, "Right")
    assert app.picked_text() == "yellow selected ($3)"       # chosen by its price alone: the choice goes along
    press(app, "space", "space", "Left")
    assert app.picked_text() == "yellow selected ($3)"       # chosen on purpose: only the frame moves
    press(app, "Return")
    assert +app.session.flow.staged[tray(0, Side.HARBOR)] == Counter({Y: 1})


def test_a_click_anywhere_in_a_lit_lot_works(window):
    app, pointer = window, Pointer(window)
    seat(app, stocked())
    press(app, "f", "Return")
    shelf = app.scene.rect_of(lot(Side.FACTORY, 1, 2), app.drawn_state)
    pointer.click((shelf.x0 + 4, shelf.y1 - 4))
    assert app.picked_text() == "blue selected ($2)"
    press(app, "Return")
    pointer.click(pointer.region(lot(Side.HARBOR, 0, 5)))    # and the lit lots price what waits
    assert app.session.flow.preview.players[0].board.harbor_district.lots[5] == Counter({B: 1})


def test_a_trip_without_buying_is_asked_twice(window):
    app = window
    seat(app, stocked())
    press(app, "s", "3", "Return")
    assert app.session.flow is not None and "not chosen a container" in app.message_text and app.done_words == "Buy nothing"
    press(app, "Return")
    assert app.session.turn_moves() == [Sail(Location.HARBOR, 2)]


def test_the_seal_is_not_under_the_pointer_that_set_the_amount(window):
    app, pointer = window, Pointer(window)
    state = delivering_game()
    state.players[1].cash = 3
    app.paused.set(True)
    seat_session(app, state, human=1)
    press(app, "8")
    at = strip_point(app, command="choose")
    pointer.click(at)
    pointer.click(at)                                        # a second click at the same place seals nothing
    assert app.session.flow.prompt == "Seal $8 with 1 loan?" and not app.session.committed.delivery.sealed
    pointer.click(strip_point(app, command="choose"))
    assert app.session.committed.delivery.sealed == {1: Bid(8, 1)}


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


def test_a_refused_group_move_changes_nothing(window):
    app = window
    state = stocked()
    state.players[0].cash = 7  # enough for blue at $2 and one yellow at $3, not both yellows
    seat(app, state)
    press(app, "f", "Return", "Control-a", "Control-a")
    before = (repr(app.session.state), app.session.flow.moved, app.session.flow.choices)
    press(app, "Return")
    assert app.message_text == "You cannot afford all 3: $8, you have $7." and app.session.flow is not None
    assert (repr(app.session.state), app.session.flow.moved, app.session.flow.choices) == before


def test_selecting_works_like_a_spreadsheet_and_esc_goes_back_one_step(window):
    app = window
    seat(app, docked())
    press(app, "h", "Control-Shift-Left")
    assert len(app.selection.chosen) == 3                    # to the end of the row
    press(app, "Shift-Right")
    assert len(app.selection.chosen) == 2                    # and back again by one
    press(app, "Escape")
    assert not app.selection.chosen and app.session.flow is not None
    press(app, "Control-space", "Return")
    assert len(app.session.turn_moves()) == 1
    press(app, "BackSpace", "Escape")
    assert app.menu is not None and app.menu.open            # nothing left to let go: the menu


def raising():
    """Player 1 leads for $3 with two red. Player 0 has five containers, which are three more than it takes."""
    state = stocked()
    stock(state, state.players[0].board.factory_district.lots[2], R, 2)
    state.players[1].board.warehouses = 4
    stock(state, state.players[1].board.harbor_district.lots[2], R, 2)
    begin_turn(state, 1)
    apply(state, StartBankAuction(2, ContainerBid(Lots.of({}), lots((2, R, 2)))))
    begin_turn(state, 0)
    return state


def test_a_bid_is_raised_by_dropping_containers_on_the_counter(window):
    app, pointer = window, Pointer(window)
    seat(app, raising())
    pointer.drag(pointer.sprite(lot(Side.HARBOR, 0, 3), container(B)), pointer.region(bank_bid(0, Side.HARBOR)))
    assert app.session.flow.taken == 1
    press(app, "Return")                                     # refused: two more are needed
    assert app.session.flow.taken == 1 and "Add 2 more" in app.message_text
    pointer.click(pointer.sprite(bank_bid(0, Side.HARBOR), container(B)))
    assert app.session.flow is None                          # a click takes it back, and with it the bid that the drag began
    press(app, "c", "Control-a", "Control-a", "Return")      # one store, then both
    assert app.session.pending_commit


def test_a_first_bid_can_change_its_lot(window):
    app, pointer = window, Pointer(window)
    seat(app, stocked())
    pointer.drag(pointer.sprite(lot(Side.HARBOR, 0, 3), container(B)), pointer.region(bank_bid(0, Side.HARBOR)))
    assert app.session.flow.choices["lot"] == bank_cash(2)   # dropped on the counter: the richest lot
    pointer.click(pointer.region(bank_cash(0)))
    press(app, "Return")
    assert app.session.turn_moves() == [StartBankAuction(0, ContainerBid(Lots.of({}), lots((3, B))))]


def test_what_cannot_be_done_says_why(window):
    app, pointer = window, Pointer(window)
    state = raising()
    seat(app, state)
    press(app, "h")
    assert app.message_text == "Your ship must be in a rival's harbor to buy there. Sail to one first."
    press(app, "s", "Up")
    assert "Your ship is empty" in app.message_text          # Container Island is on the list, grey
    press(app, "Escape", "f", "Return")
    pointer.click(pointer.sprite(lot(Side.HARBOR, 2, 3), container(G)))
    assert "Only a ship docked there can buy it" in app.message_text
    press(app, "Escape", "Escape", "r", "2", "3")
    press(app, "Escape", "Escape", "Escape")
    pointer.click(strip_point(app, action=CardAction.BUILD))
    pointer.click(strip_point(app, action=CardAction.END_TURN))      # with the menu open: closes it, and ends the turn
    assert app.session.pending_commit == "you end your turn"


def test_a_click_beside_the_lit_places_says_what_is_missing(window):
    app, pointer = window, Pointer(window)
    seat(app, stocked())
    press(app, "m")
    pointer.click(pointer.region(ZoneId(ZoneKind.FACTORY_TRACK, 0, 2)))              # a building's price is no price for goods
    assert app.menu is None and "price first" in app.message_text and app.session.flow is not None
    app.flow_op("cancel")
    assert "cannot afford" not in reasons.action(app.session.state, 0, "Factory Purchase")
