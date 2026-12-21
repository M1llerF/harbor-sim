"""Headless tests for the GUI's model and text helpers, plus a window smoke test when a display exists."""

import json
import random
from collections import Counter

import pytest

from harbor_sim import moves as M
from harbor_sim.agents import HeuristicParams, RandomAgent
from harbor_sim.components import Color
from harbor_sim.containers import Lots
from harbor_sim.decisions import ChooseAction
from harbor_sim.engine import IllegalMove
from harbor_sim.gui import describe
from harbor_sim.gui.layouts import (initial_prices, lot_entries, lots_from_picks, lots_from_prices,
                                    production_choices)
from harbor_sim.gui.session import GameConfig, GameSession, load_evolved_params
from harbor_sim.moves import (Bid, BuildFactory, EndTurn, FactoryPurchase, Produce, Reprice)
from harbor_sim.state import Side, setup_game
from harbor_sim.view import HIDDEN_CARD, observe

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
    stored = me.board.factory_district.contents()
    choices = production_choices(session.legal_moves_for_human(), stored)
    assert choices
    contents = stored + choices[0]
    split = [(color, 1 if k % 2 else 4) for k, (color, _) in enumerate(initial_prices(contents, None, 2))]
    assert session.try_play(Produce(lots_from_prices(split))) is None
    assert me is not session.state.players[session.human]
    district = session.state.players[session.human].board.factory_district
    assert district.layout() == lots_from_prices(split)

    reason = session.try_play(Reprice(Side.FACTORY, lots_from_prices([(W, 3)] * 9)))
    assert reason == "layout must hold exactly the stored containers"
    seller = session.state.opponents(session.human)[0]
    reason = session.try_play(FactoryPurchase(seller, lots_from_picks({(1, W): 5}), Lots()))
    assert reason == "those containers are not for sale"


def test_layout_helpers():
    current = Lots.of({1: Counter({R: 1}), 3: Counter({R: 1, B: 1})})
    contents = Counter({R: 3, B: 1, G: 1})
    assert initial_prices(contents, current, 2) == [(G, 2), (R, 1), (R, 3), (R, 2), (B, 3)]
    assert lots_from_prices([(R, 1), (R, 1), (B, 4)]) == Lots.of({1: Counter({R: 2}), 4: Counter({B: 1})})
    assert lots_from_picks({(2, R): 2, (3, B): 0}) == Lots.of({2: Counter({R: 2})})
    assert lot_entries({1: Counter({B: 2, W: 1}), 2: Counter()}) == [(1, W, 1), (1, B, 2)]
    produce = [Produce(Lots.of({2: Counter({R: 1, B: 1})})), Produce(Lots.of({1: Counter({R: 1}), 2: Counter({B: 1})})),
               EndTurn()]
    assert production_choices(produce, Counter({R: 1})) == [Counter({B: 1})]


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


def test_window_smoke():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    from harbor_sim.gui.app import HarborApp
    from harbor_sim.gui.dialogs import EDITORS
    try:
        app = HarborApp(root, delay_ms=0)
        app.start(human_session(players=3, seed=5).config)
        root.update()
        assert app.session.human_to_move and isinstance(app.session.state.pending, ChooseAction)
        for name in app._editors():
            EDITORS[name](app).destroy()
        for group in describe.group_moves(app.human_moves):
            if group not in ("End turn", "Take loan", "Repay loan"):
                app.show_group(group)
        app.submit_human(EndTurn())
        for _ in range(40):
            if app.session.human_to_move or app.session.over:
                break
            app._tick()
        root.update()
        assert not app.errors
    finally:
        root.destroy()


def test_score_table_text():
    from harbor_sim.engine.scoring import Score
    rows = describe.score_rows([Score(0, cash=3, island=10, leftovers=2, loans=22, factory_containers=1)], ["Teal"])
    assert rows == [("Teal", "$3", "$10", "$2", "-$22", "-$7", "1")]
    card = (W, G, R, B, Y)
    assert describe.card_summary(card) == "white $10, green $10/5, red $6, blue $4, yellow $2"
