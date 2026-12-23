"""Tests of the game session and text behind the window, plus scripted drag-and-drop through the
real window's DragController when a display exists."""

import json
import random
from collections import Counter
from types import SimpleNamespace

import pytest

from harbor_sim import moves as M
from harbor_sim.agents import HeuristicParams, RandomAgent
from harbor_sim.components import Color
from harbor_sim.containers import Lots
from harbor_sim.engine import IllegalMove
from harbor_sim.interact import describe
from harbor_sim.interact.pieces import container, ship_token
from harbor_sim.interact.bots import load_evolved_params
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.specs import tray
from harbor_sim.moves import Bid, BuildFactory, EndTurn, FactoryPurchase, HarborPurchase, Produce, Reprice, Sail
from harbor_sim.state import Location, Side, setup_game
from harbor_sim.view import HIDDEN_CARD, observe
from harbor_sim.zones import dock, lot, ship

from .builders import delivering_game, game, stock

W, G, R, B, Y = Color.WHITE, Color.GREEN, Color.RED, Color.BLUE, Color.YELLOW
ALL_MOVE_TYPES = {getattr(M, name) for name in ("BuildFactory", "BuildWarehouse", "Produce", "FactoryPurchase",
                                                "HarborPurchase", "LoadFromBank", "Sail", "Reprice",
                                                "StartBankAuction", "RaiseBankBid", "TakeLoan", "RepayLoan",
                                                "EndTurn", "Bid", "AcceptBid", "BuyOut", "Reshelve",
                                                "PlaceInBank", "Seize")}


def bot_session(players=3, kind="random", seed=0, max_turns=120):
    return GameSession(GameConfig(players=players, human_seat=None, bots=[kind] * players, seed=seed,
                                  max_turns=max_turns))


def human_session(players=4, seed=0, bots="heuristic"):
    """A session whose human holds the first decision."""
    first = setup_game(players, "standard", seed).first_player
    return GameSession(GameConfig(players=players, human_seat=first, bots=[bots] * players, seed=seed))


def test_every_move_type_gets_a_description_and_group():
    seen = set()
    for players in (3, 4, 5):
        for seed in range(3):
            session = bot_session(players, seed=seed)
            while not session.over:
                before, actor = session.state, session.actor
                move = session.bot_step()
                seen.add(type(move))
                text = describe.describe_move(move, before, actor, session.names)
                assert text.startswith(session.names[actor]) and text.endswith(".")
                assert "(" not in text.split(" ")[1], text      # not the repr fallback
                assert describe.move_group(move) in describe.GROUP_ORDER
                assert describe.option_text(move, before, actor, session.names)
    assert seen == ALL_MOVE_TYPES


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
    reason = session.try_play(BuildFactory(owned))
    assert reason == "already own a factory of that colour"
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


def test_custom_layouts_are_judged_by_apply():
    session = human_session(seed=2)
    me = session.state.players[session.human]
    color = me.board.factories[0]
    split = Lots.of({1: Counter({color: 1}), 4: Counter({color: 1})})
    assert session.try_play(Produce(split)) is None
    assert me is not session.state.players[session.human]
    assert session.state.players[session.human].board.factory_district.layout() == split

    reason = session.try_play(Reprice(Side.FACTORY, Lots.of({3: Counter({W: 9})})))
    assert reason == "layout must hold exactly the stored containers"
    seller = session.state.opponents(session.human)[0]
    reason = session.try_play(FactoryPurchase(seller, Lots.of({1: Counter({W: 5})}), Lots()))
    assert reason == "those containers are not for sale"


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


def test_evolved_params_loading(tmp_path):
    params, reason = load_evolved_params(tmp_path)
    assert params is None and "no best_params.json" in reason
    (tmp_path / "best_params.json").write_text("{not json")
    params, reason = load_evolved_params(tmp_path)
    assert params is None and "could not be loaded" in reason
    (tmp_path / "best_params.json").write_text(json.dumps({"factory_price": 3.0}))
    params, where = load_evolved_params(tmp_path)
    assert params == HeuristicParams(factory_price=3.0)
    session = GameSession(GameConfig(players=3, human_seat=None, bots=["evolved", "random", "heuristic"], seed=1),
                          evolved=params)
    assert session.agents[0].params.factory_price == 3.0
    with pytest.raises(ValueError):
        GameSession(GameConfig(players=3, human_seat=None, bots=["evolved"] * 3, seed=1))


def test_decision_descriptions_name_the_actor():
    session = bot_session(4, seed=3)
    while not session.over:
        text = session.status()
        assert text.startswith(session.names[session.actor]) and text.endswith(".")
        session.bot_step()
    assert session.status() == "Game over." or session.stalled


def test_score_table_text():
    from harbor_sim.engine.scoring import Score
    rows = describe.score_rows([Score(0, cash=3, island=10, leftovers=2, loans=22, factory_containers=1)], ["Teal"])
    assert rows == [("Teal", "$3", "$10", "$2", "-$22", "-$7", "1")]
    card = (W, G, R, B, Y)
    assert describe.card_summary(card) == "white $10, green $10/5, red $6, blue $4, yellow $2"


def _window(skin=None):
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    from harbor_sim.gui.app import HarborApp
    app = HarborApp(root, delay_ms=0, auto_close=True, skin=skin)  # auto_close: stays a window, not full screen
    root.geometry("1920x1080+0+0")
    root.update()
    return app


@pytest.fixture
def window():
    """The window in the default look: the pixel table and its control strip."""
    app = _window()
    yield app
    app.root.destroy()
    assert not app.errors            # (what Tk's callbacks raised: a timer's error stops no test by itself)


@pytest.fixture
def photo_window():
    """The window in the photo look: the player-aid card and the move panel."""
    app = _window("photo")
    yield app
    app.root.destroy()
    assert not app.errors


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
        """A press and release without moving: a click on the card, a piece or a place."""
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

    # Produce from the panel: the new container waits in the tray; drag it onto my $3 factory lot, then Done.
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
    # open for more until something else is done; Done ends it. That is the second action: the turn must be confirmed.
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
    before = app.session.state
    assert app.flow_op("done")
    sail = Sail(Location.HARBOR, 1, HarborPurchase(Lots.of({3: Counter({W: 1})})))
    assert describe.describe_move(sail, before, 0, names()) in app.session.log
    assert app.session.state.players[0].ship.cargo[W] == 1

    # A sealed delivery bid through the amount control; it is committed at once.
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
    for players in (3, 5):                    # the pixel table and the photo table
        app.start(GameConfig(players=players, human_seat=None, bots=["heuristic"] * players, seed=5))
        app._cancel_tick()
        for _ in range(25):
            app._tick()
            app._cancel_tick()
            app.root.update()
        assert app.session.moves_played == 25
        assert not app.errors and not app.renderer.images.missing


def test_auction_token_drags_from_its_rest_onto_a_bank_lot(window):
    from harbor_sim.interact.pieces import Token
    from harbor_sim.zones import SUPPLY, Piece, bank_cash, bank_lot
    app, pointer = window, Pointer(window)
    seat_session(app, game(4, first=0), human=0)
    token = Token(Piece.AUCTION_TOKEN)
    start = pointer.sprite(SUPPLY, token)
    verdict, targets = pointer.drag(start, pointer.region(bank_lot(1)))
    assert verdict, app.message_text
    assert bank_lot(1) in targets and bank_cash(0) in targets
    assert app.session.flow.flow.name == "Call Bank" and app.session.flow.choices["lot"] == bank_lot(1)
    assert not app.errors and not app.renderer.images.missing


def test_the_setup_dialog_lets_you_pick_your_colour_and_deals_the_others(window):
    from harbor_sim.components import PlayerColor as P
    from harbor_sim.gui.dialogs import Setup
    window.new_game()
    panel = window.panels.top
    for key in (*["Tab"] * 4, "Right", "Right", "Tab", *["Right"] * 4, "Return"):     # seat 3, black, Start
        panel.key(key)
    config = window.config
    assert config.human_seat == 2 and config.colors[2] is P.BLACK and len(set(config.colors)) == 4
    window._cancel_tick()
    assert window.session.state.players[2].color is P.BLACK and not window.errors
    setup = Setup(False, "", config)
    setup.set_company(0, P.PINK)                                     # by hand: it stays, the others are dealt again
    deals = {Setup(False, "", setup.config(), setup.kept).config().colors for _ in range(40)}
    assert len(deals) > 1 and all(deal[0] is P.PINK and deal[2] is P.BLACK and len(set(deal)) == 4 for deal in deals)
