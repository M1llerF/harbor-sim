"""The game session behind the window, and drags and bot games in the real window."""

import random
import time
from collections import Counter
from types import SimpleNamespace

import pytest

from harbor_sim.agents import RandomAgent
from harbor_sim.components import Color
from harbor_sim.containers import Lots
from harbor_sim.engine import IllegalMove
from harbor_sim.gui.art_layout import SEATS
from harbor_sim.interact import describe
from harbor_sim.interact.pieces import container, ship_token
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.specs import tray
from harbor_sim.interact.bots import PERSON
from harbor_sim.moves import Bid, BuildFactory, EndTurn, HarborPurchase, Sail
from harbor_sim.state import Location, Side, setup_game
from harbor_sim.view import HIDDEN_CARD, observe
from harbor_sim.zones import dock, lot, ship

from .builders import delivering_game, game, needs_house_bot, stock

W, G, R, B, Y = Color.WHITE, Color.GREEN, Color.RED, Color.BLUE, Color.YELLOW


def bot_session(players=3, kind="random", seed=0, max_turns=120):
    return GameSession(GameConfig(players=players, human_seat=None, bots=[kind] * players, seed=seed,
                                  max_turns=max_turns))


def human_session(players=4, seed=0, bots="heuristic"):
    """A session whose human holds the first decision."""
    first = setup_game(players, "standard", seed).first_player
    return GameSession(GameConfig(players=players, human_seat=first, bots=[bots] * players, seed=seed))


def test_heuristic_bot_session_plays_to_the_end():
    session = bot_session(3, kind="heuristic", seed=4, max_turns=400)
    while not session.over:
        session.bot_step()
    assert session.finished and not session.stalled
    assert session.winners()
    assert session.log[-1] == "Game over."
    assert len(session.scores()) == 3
    assert len(session.revealed_cards()) == 3
    assert any(line.startswith("--- Turn") for line in session.log)
    with pytest.raises(RuntimeError):
        session.bot_step()


def test_human_moves_go_through_the_engine():
    session = human_session()
    assert session.human_to_move
    moves = session.legal_moves_for_human()
    assert moves and EndTurn() in moves
    with pytest.raises(RuntimeError):
        session.bot_step()

    owned = session.state.players[session.human].board.factories[0]
    before = repr(session.state)
    reason = refusal(session, BuildFactory(owned))
    assert reason == "you have a factory of that colour already"
    assert repr(session.state) == before
    with pytest.raises(IllegalMove):
        session.play(Bid(3))
    assert repr(session.state) == before

    session.play(EndTurn())
    assert session.log[-2] == f"{session.names[session.human]} ends the turn."
    assert not session.human_to_move
    assert session.legal_moves_for_human() == []
    with pytest.raises(IllegalMove):
        session.play(EndTurn())


def refusal(session, move):
    """The engine's reason for refusing the move."""
    with pytest.raises(IllegalMove) as error:
        session.play(move)
    return str(error.value)


def play_human_randomly(session, rng):
    helper = RandomAgent(rng.randrange(1000))
    return helper.choose(observe(session.state, session.human), session.legal_moves_for_human())


def test_human_view_never_shows_hidden_information():
    rng = random.Random(1)
    session = human_session(players=4, seed=7, bots="random")
    human = session.human
    sealed_seen = False
    while not session.over and session.state.turn < 150:
        shown = session.display_state()
        for player in shown.players:
            if player.index == human:
                assert player.scoring_card == session.state.players[human].scoring_card
            else:
                assert player.scoring_card == HIDDEN_CARD
        delivery = session.state.delivery
        if delivery is not None:
            for bidder in delivery.sealed:
                if bidder != human:
                    sealed_seen = True
                    assert bidder in session.sealed_bidders()
                    assert bidder not in shown.delivery.sealed
        logged = len(session.log)
        if session.human_to_move:
            session.play(play_human_randomly(session, rng))
        else:
            actor, move = session.actor, session.bot_step()
            if isinstance(move, Bid):
                assert session.log[logged] == f"{session.names[actor]} places a sealed bid."
    assert sealed_seen
    if not session.over:
        with pytest.raises(RuntimeError):
            session.revealed_cards()


def _window():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    from harbor_sim.gui.app import HarborApp
    app = HarborApp(root, delay_ms=0, auto_close=True)  # auto_close: stays a window, not full screen
    root.geometry("1920x1080+0+0")
    root.update()
    return app


@pytest.fixture
def window():
    """The window: the pixel table and its control strip."""
    app = _window()
    yield app
    app.root.destroy()
    assert not app.errors            # (what Tk's callbacks raised: a timer's error stops no test by itself)


def strip_hot(app, **match):
    """The control strip's button whose fields equal `match` (name, action, command, value)."""
    found = [hot for hot in app.chrome.painter.hot if all(getattr(hot, k) == v for k, v in match.items())]
    assert found, (match, [hot.name for hot in app.chrome.painter.hot])
    return found[0]


def strip_point(app, **match):
    return strip_hot(app, **match).rect.center


def seat_session(app, state, human):
    """Puts a crafted state in front of the window, with `human` as the human seat."""
    players = state.num_players
    app.start(GameConfig(players=players, human_seat=human, bots=["random"] * players, seed=0))
    app._cancel_tick()
    app.session.state = state
    app.refresh()
    app.root.update()


class Pointer:
    """Synthetic mouse events, in table units, through the window's DragController handlers."""

    def __init__(self, app):
        self.app = app

    def event(self, x, y):
        canvas = self.app.canvas
        cx, cy = self.app.renderer.to_canvas(x, y)  # the table is centred in the canvas
        return SimpleNamespace(x=cx - canvas.canvasx(0), y=cy - canvas.canvasy(0))

    def click(self, at):
        """A press and release without moving: a click on the strip, a piece or a place."""
        controller = self.app.drag
        controller.press(self.event(*at))
        controller.release(self.event(*at))
        self.app.root.update()

    def drag(self, start, end, steps=4):
        controller = self.app.drag
        controller.press(self.event(*start))
        assert controller.drag is not None, "nothing was picked up"
        targets = controller.drag.targets
        for k in range(1, steps + 1):
            controller.motion(self.event(start[0] + (end[0] - start[0]) * k / steps,
                                         start[1] + (end[1] - start[1]) * k / steps))
        verdict = controller.release(self.event(*end))
        self.app.root.update()
        return verdict, targets

    def sprite(self, zone, token):
        return next((s.x, s.y) for s in self.app.renderer.sprites if s.zone == zone and s.token == token)

    def region(self, zone):
        return next(r.center for z, r, _ in self.app.scene.zone_rects(self.app.drawn_state, (zone,)) if z == zone)


def entry(app, flow):
    return next(e for e in app.session.catalog().entries() if e.flow == flow)


def test_scripted_drags_play_moves_through_the_engine(window):
    app, pointer = window, Pointer(window)
    names = lambda: app.session.names  # noqa: E731

    # Produce from the panel: the new container waits in the tray. Drag it onto my $3 factory lot, then Done.
    seat_session(app, game(3, first=0), human=0)
    color = app.session.state.players[0].board.factories[0]
    assert app.start_entry(entry(app, "Produce"))
    new = tray(0, Side.FACTORY)
    verdict, targets = pointer.drag(pointer.sprite(new, container(color)), pointer.region(lot(Side.FACTORY, 0, 3)))
    assert verdict and lot(Side.FACTORY, 0, 3) in targets and lot(Side.HARBOR, 0, 3) not in targets
    assert any(s.zone == lot(Side.FACTORY, 0, 3) for s in app.renderer.sprites)  # drawn from the preview
    assert app.flow_op("done")
    assert app.session.log[-1].startswith(f"{names()[0]} produces") and app.session.turn.open

    # A refused drop slides back with the reason: nothing goes onto another player's lot.
    seller = 1
    seller_lot = lot(Side.FACTORY, seller, 2)
    seller_color = app.session.state.players[seller].board.factories[0]
    verdict, _ = pointer.drag(pointer.sprite(seller_lot, container(seller_color)),
                              pointer.region(lot(Side.FACTORY, 2, 1)))
    assert not verdict and app.message_text and app.session.flow is None

    # Factory purchase in one drag: the seller's container straight onto my $4 harbor lot. The purchase stays
    # open for more until something else is done. Done ends it. That is the second action: the turn must be confirmed.
    verdict, targets = pointer.drag(pointer.sprite(seller_lot, container(seller_color)),
                                    pointer.region(lot(Side.HARBOR, 0, 4)))
    assert verdict and tray(0, Side.HARBOR) in targets, app.message_text
    assert app.buying_on and app.session.flow.taken == 1
    assert app.flow_op("done")
    assert any(line.startswith(f"{names()[0]} buys") for line in app.session.log[-4:])
    assert app.session.state.players[0].board.harbor_district.lots[4][seller_color] == 1
    assert app.session.pending_commit and app.confirm() and app.session.turn is None

    # Sail with an anchor: my ship to player 1's harbor, then buy from it straight onto my ship, then Done.
    state = game(3, first=0)
    stock(state, state.players[1].board.harbor_district.lots[3], W)
    seat_session(app, state, human=0)
    verdict, targets = pointer.drag(pointer.sprite(dock(Location.OCEAN), ship_token(0)),
                                    pointer.region(dock(Location.HARBOR, 1)))
    assert verdict and dock(Location.HARBOR, 1) in targets
    verdict, _ = pointer.drag(pointer.sprite(lot(Side.HARBOR, 1, 3), container(W)), pointer.region(ship(0)))
    assert verdict, app.message_text
    before, flights = app.session.state, []
    app.animator.play = lambda tweens, *_: flights.extend(tweens)
    assert app.flow_op("done")
    assert not flights                         # the table has shown all of it already, step by step
    del app.animator.play
    sail = Sail(Location.HARBOR, 1, HarborPurchase(Lots.of({3: Counter({W: 1})})))
    assert describe.describe_move(sail, before, 0, names()) in app.session.log
    assert app.session.state.players[0].ship.cargo[W] == 1

    # A sealed delivery bid through the amount control. It is committed at once.
    seat_session(app, delivering_game(), human=1)
    assert app.start_entry(entry(app, "Delivery bid"))
    while strip_hot(app, command="choose").value < 3:      # the flow bar's + until $3, then $3 sets it
        pointer.click(strip_point(app, command="amount", value=1))
    pointer.click(strip_point(app, command="choose"))
    assert app.session.flow.choices == {"amount": 3}
    assert app.flow_op("done") and app.session.turn is None
    assert describe.describe_move(Bid(3), delivering_game(), 1, names()) in app.session.log
    assert not app.errors and not app.renderer.images.missing


def test_window_plays_bots_with_animation(window):
    app = window
    app.delay.set(30)
    app.lively.set(True)
    for players in SEATS:
        app.start(GameConfig(players=players, human_seat=None, bots=["heuristic"] * players, seed=5))
        app._cancel_tick()
        for _ in range(25):
            app._tick()
            app._cancel_tick()
            app.root.update()
        assert app.session.moves_played == 25
        assert not app.errors and not app.renderer.images.missing


def test_five_players_are_refused_before_the_running_game_ends(window, capsys):
    window.start(GameConfig(players=3, human_seat=None, bots=["random"] * 3, seed=1))
    window._cancel_tick()
    session = window.session
    with pytest.raises(ValueError, match="3 or 4 players"):
        window.start(GameConfig(players=5, human_seat=None, bots=["random"] * 5, seed=1))
    assert window.session is session and window.scene.players == 3
    from harbor_sim.gui.launch import parse_args
    with pytest.raises(SystemExit):
        parse_args(["--demo", "--players", "5"])
    assert "3 or 4 players" in capsys.readouterr().err


def test_every_page_of_the_rules_shows_all_its_words(window, monkeypatch):
    from harbor_sim.gui.lettering import GLYPHS, ROWS, width
    from harbor_sim.gui.rules_text import PAGES
    from harbor_sim.gui.sheet import Sheet
    write, cut = Sheet.words, []

    def words(sheet, label, x, y, colour="white"):
        if x + width(label) > sheet.w - 2 or y + ROWS > sheet.h or not set(label) <= set(GLYPHS):
            cut.append(label)
        return write(sheet, label, x, y, colour)
    press = lambda name: window._key(SimpleNamespace(keysym=name, state=0))  # noqa: E731
    window.root.geometry("1280x720")
    window.new_game()
    window.root.update()
    setup = window.panels.top
    monkeypatch.setattr(Sheet, "words", words)
    press("F1")
    for page in PAGES:
        panel = window.panels.top
        assert page.title in panel.title and not panel.span and not cut
        press("Right")
    assert PAGES[0].title in panel.title                                # after the last comes the first
    press("Escape")
    assert window.panels.top is setup


def test_the_setup_dialog_lets_you_pick_your_colour_and_deals_the_others(window):
    from harbor_sim.components import PlayerColor as P
    from harbor_sim.gui.dialogs import Setup
    window.new_game()
    panel = window.panels.top
    panel.focus = 2                                                  # your company: black
    for _ in range(4):
        panel.key("Right")
    more = next(row for row in panel.shown if getattr(row, "label", "") == "More settings")
    more.command()
    panel.refresh()
    seat = next(row for row in panel.shown if getattr(row, "label", "") == "Your seat")
    seat.turn(1)
    seat.turn(1)
    _press_start(panel)
    config = window.config
    assert config.human_seat == 2 and config.colors[2] is P.BLACK and len(set(config.colors)) == 4
    window._cancel_tick()
    assert window.session.state.players[2].color is P.BLACK and not window.errors
    setup = Setup(False, "", config)
    setup.set_company(0, P.PINK)                                     # by hand: it stays, the others are dealt again
    deals = {Setup(False, "", setup.config(), setup).config().colors for _ in range(40)}
    assert len(deals) > 1 and all(deal[0] is P.PINK and deal[2] is P.BLACK and len(set(deal)) == 4 for deal in deals)


@needs_house_bot
def test_the_win_bar_judges_an_action_and_can_be_turned_off(window):
    seed = 11
    window.start(GameConfig(players=4, human_seat=setup_game(4, "standard", seed).first_player, bots=["heuristic"] * 4, seed=seed))

    def judged():
        deadline = time.monotonic() + 20
        while (window.gauge._after is not None or window.gauge.review.busy) and time.monotonic() < deadline:
            window.root.update()
        return window.gauge.review
    assert judged().chance is not None and window.canvas.find_withtag("gauge")
    assert "Your last action" not in window.gauge.tip(210, 300)
    window.session._play_human(EndTurn())
    window.refresh()
    assert judged().change < 0 and "Your last action changed that by -" in window.gauge.tip(210, 300)
    window.judging.set(False)
    window.gauge.switched()
    assert not window.canvas.find_withtag("gauge") and window.gauge.tip(210, 300) == ""


@pytest.mark.parametrize("players", (3, 4))
def test_the_win_bar_stands_at_the_board_of_whom_it_is_about(players):
    from harbor_sim.gui.art_layout import ArtLayout
    from harbor_sim.gui.gauge import place_of
    from harbor_sim.zones import purse
    state = setup_game(players, "standard", 1)
    for focus in range(players):
        layout = ArtLayout(players, focus)
        boards = {seat: layout.rect_of(purse(seat), state) for seat in range(players)}
        for seat in range(players):
            spot, _ = place_of(layout, seat)
            x, y = spot.center
            nearest = min(boards, key=lambda other: abs(boards[other].center[0] - x) + abs(boards[other].center[1] - y))
            assert nearest == seat and boards[seat].x0 - 12 < x < boards[seat].x1 + 12


def test_people_at_one_screen_never_see_each_others_cards_or_sealed_bids():
    session = GameSession(GameConfig(players=3, human_seat=0, bots=[PERSON] * 3, seed=0))
    session.state = delivering_game()
    first = session.human
    assert first == 1 and session.card_covered
    session.card_open = True
    session.play(Bid(3))
    assert session.human == 2 and session.card_covered and session.sealed_bidders() == (first,)
    shown = session.display_state()
    assert not shown.delivery.sealed and all(player.scoring_card == HIDDEN_CARD for player in shown.players)
    assert shown.players[first].cash == session.committed.players[first].cash + 3
    assert "$3" not in session.log[-1] and all(event.visible_to is None for event in session.last_events)


def test_the_next_person_has_to_take_the_controls(window):
    window.start(GameConfig(players=3, human_seat=0, bots=[PERSON] * 3, seed=0))
    window._cancel_tick()
    session = window.session

    def take():
        window.asked_at = None                   # (a key pressed a moment ago would count for nothing)
        window._key(SimpleNamespace(keysym="Return", state=0))
    first = session.human
    for key in ("space", "v", "e", "p"):
        window._key(SimpleNamespace(keysym=key, state=0))
    assert session.handing == first and session.card_covered and session.turn is None and session.flow is None
    window._key(SimpleNamespace(keysym="Return", state=0))
    assert session.handing == first              # too soon
    take()
    assert session.handing is None and session.human_to_move
    session.state = delivering_game()            # one sails to the island, and the next one bids in secret
    window.refresh()
    bidder = session.human
    if session.handing is not None:
        assert "SECRET BID" in window.hand_panel.shown[0].words and session.flow is None
        take()
    assert session.flow is not None
    window._key(SimpleNamespace(keysym="3", state=0))
    window._key(SimpleNamespace(keysym="Return", state=0))
    window._key(SimpleNamespace(keysym="Return", state=0))
    assert session.human != bidder and session.handing == session.human and session.offers() == []
    window.start(GameConfig(players=3, human_seat=0, bots=["heuristic"] * 3, seed=0))
    window._cancel_tick()
    assert window.hand_panel is None and session is not window.session


def test_nobody_sees_the_card_of_the_one_who_has_not_taken_the_controls(window):
    from harbor_sim.gui.keys import KEYS
    window.start(GameConfig(players=3, human_seat=0, bots=[PERSON] * 3, seed=0))
    window._cancel_tick()
    window.take_over()
    window.asked_at = None
    window.take_over()
    session, first = window.session, window.session.human
    window.turn_card()
    assert session.card_open
    session.play(EndTurn())
    window.refresh()
    assert session.handing not in (None, first) and session.card_covered           # it closed with the hand over
    window.asked_at = "now"                                                       # (even Enter is too early here)
    for name in {key for row in KEYS for key in row.keys} | {"x", "question", "F1", "F11", "Return"}:
        if name != "F11":
            window._key(SimpleNamespace(keysym=name, state=0))
        assert session.card_covered and session.handing is not None, name
        for panel in [p for p in window.panels.stack if p is not window.hand_panel]:
            panel.close()
    for x in range(4, 640, 24):
        window.click(x, 345, None)
        assert session.card_covered and session.handing is not None, x
    window.turn_card()
    assert session.card_covered and window.gauge.review is None


def test_your_turn_is_announced_and_a_click_too_many_on_next_does_not_end_it(window):
    window.start(GameConfig(players=3, human_seat=0, bots=["heuristic"] * 3, seed=0))
    window.stepping.set("move")
    session = window.session
    for _ in range(60):
        window._cancel_tick()
        if window.watching:
            window.next() if window.holding else window._tick()
        elif session.moves_played and window.beginning is not None:
            break
        else:
            session.play(EndTurn())
            window._hold()
            window.refresh()
    window._cancel_tick()
    assert window.canvas.find_withtag("begin")
    window.end_turn()
    assert not session.pending_commit and "just begun" in window.chrome.message_text
    window._begin_over()
    assert not window.canvas.find_withtag("begin")
    turn = session.committed.turn
    window.end_turn()
    assert session.pending_commit and session.state.turn == turn + 1
    header = f"--- Turn {turn + 1}"
    assert any(line.startswith(header) for line in session.log)                    # the next turn is worked out already
    assert not any(line.startswith(header) for line in session.settled_log)        # but not told before you confirm
    shown = [line for line, _ in window.chrome.log_panel.lines]
    assert not any(line.startswith(header) for line in shown)


def _press_start(panel):
    while getattr(panel.standing(), "label", "") != "Start":
        panel.key("Down")
    panel.key("Return")


def test_enter_on_a_setting_changes_it_and_only_start_starts(window):
    window.start(GameConfig(players=3, human_seat=0, bots=["heuristic"] * 3, seed=0))
    window._cancel_tick()
    window._set_up()
    panel, session = window.panels.top, window.session
    assert panel.standing().label == "Start"
    panel.focus = 0
    panel.key("Return")
    assert panel.open and window.session is session and next(row.value for row in panel.shown if row.label == "Players") == 4
    labels = lambda: [getattr(row, "label", "") for row in panel.shown]  # noqa: E731
    assert "Game length" in labels() and "Seed" not in labels()
    while getattr(panel.standing(), "label", "") != "More settings":
        panel.key("Down")
    panel.key("Return")                                       # the panel shows it at once
    assert "Seed" in labels() and panel.standing().label == "Fewer settings"
    while panel.standing().label != "Seed":
        panel.key("Down")
    for key in ("7", "Return"):
        panel.key(key)
    assert panel.standing().label == "Start" and window.session is session
    panel.key("Return")
    assert window.config.seed == 7 and len(window.session.state.players) == 4
    window._cancel_tick()


def test_leaving_a_game_asks_first_and_enter_stays(window, monkeypatch):
    window.start(GameConfig(players=3, human_seat=0, bots=["heuristic"] * 3, seed=0))
    window._cancel_tick()
    left, session = [], window.session
    monkeypatch.setattr(window.root, "destroy", lambda: left.append(True))
    window.chrome.open_menu()
    menu = window.menu
    strip = strip_hot(window, command="menu").rect
    scale = window.renderer.scale
    assert (menu.widget.winfo_reqheight() + int(menu.widget.place_info()["y"]) - window.renderer.origin[1]) / scale <= strip.y0
    window.chrome.open_menu()
    assert not menu.open
    close = window.root.protocol("WM_DELETE_WINDOW")
    for ask in (window.quit, lambda: window.root.tk.call(close), window.new_game, window.start_lesson):
        for key in ("Return", "Escape"):
            ask()
            ask()                                             # (asked once)
            assert len(window.panels.stack) == 1 and window.panels.top.standing().label == "Stay"
            window._key(SimpleNamespace(keysym=key, state=0))
            assert not window.panels.stack and window.session is session and not left
    window.quit()
    window._key(SimpleNamespace(keysym="q", state=0))
    assert left == [True]
    monkeypatch.undo()


def test_another_player_can_be_picked_and_a_click_turns_the_card_over(window, monkeypatch):
    monkeypatch.setattr("harbor_sim.gui.dialogs.BRAINS", {4: ("house",) * 4})     # whoever sits there
    window.new_game()
    panel = window.panels.top
    panel.focus = 1                                           # people at this screen: 2, Start
    panel.key("Right")
    _press_start(panel)
    session = window.session
    window._cancel_tick()
    assert session.humans == (0, 1) and session.card_covered

    session.take()
    window.refresh()

    def spot():
        return next(hot for hot in window.chrome.painter.hot if hot.name == "Scoring card")
    for covered in (False, True):
        window.chrome.click(spot(), (0, 0))
        assert session.card_covered is covered and ("face down" in spot().tip) is covered
