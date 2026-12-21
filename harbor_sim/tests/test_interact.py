"""Headless tests of the interaction layer: every move can be made by gestures and controls."""

from collections import Counter
from unittest.mock import patch

import pytest

from harbor_sim import components as C
from harbor_sim import engine
from harbor_sim.agents import HeuristicAgent, RandomAgent
from harbor_sim.containers import Lots
from harbor_sim.engine import apply, step
from harbor_sim.events import BidSealed, Built, ContainersMoved, ShipMoved
from harbor_sim.interact import describe
from harbor_sim.interact.draft import Draft, DraftError
from harbor_sim.interact.pieces import (PIECE_KINDS, WAREHOUSE, Token, container, count_in, factory, ship_token,
                                        sprite_key)
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.specs import CONTROLS, SPECS
from harbor_sim.movegen import SimplePricing, legal_moves
from harbor_sim.moves import (AcceptBid, Bid, BuildWarehouse, BuyOut, CashBid, EndTurn, FactoryPurchase, Move,
                              Produce, RaiseBankBid, RepayLoan, Sail, StartBankAuction, TakeLoan)
from harbor_sim.state import GameState, Location, Side, setup_game
from harbor_sim.view import HIDDEN_CARD, observe
from harbor_sim.zones import SUPPLY, Piece, ZoneKind, bank_bid, dock, lot, ship, track

from .builders import B, R, W, delivering_game, game, stock
from .test_ledger import snapshot

CONTROL_MOVES = (EndTurn, TakeLoan, RepayLoan, Bid, AcceptBid, BuyOut)


def own_events(state: GameState, move: Move) -> list:
    """The events the move itself records, before the turn flow carries on (next turn, interest...)."""
    scratch = state.clone()
    scratch.journal = []
    with patch.object(engine, "advance", lambda s: None):
        apply(scratch, move)
    return scratch.journal


def is_control_move(move: Move) -> bool:
    return isinstance(move, CONTROL_MOVES) or isinstance(move, (StartBankAuction, RaiseBankBid)) and isinstance(
        move.bid, CashBid)


def gestures_of(move: Move, events) -> list[tuple]:
    """Each piece the player moves by hand, as (token, src, dst, count)."""
    if is_control_move(move):
        return []
    gestures = []
    for event in events:
        if isinstance(event, ContainersMoved) and event.dst.kind is not ZoneKind.IN_HAND:
            gestures += [(container(color), event.src, event.dst, n) for color, n in event.bag.items]
        elif isinstance(event, ShipMoved):
            gestures.append((ship_token(event.owner), event.src, event.dst, 1))
        elif isinstance(event, Built):
            gestures.append((Token(event.piece, event.color), SUPPLY, event.dst, 1))
    return gestures


def controls_of(move: Move, view) -> list[tuple]:
    """The controls a player sets for the parts of the move that are not spatial."""
    match move:
        case EndTurn():
            return [("end_turn", None)]
        case TakeLoan():
            return [("take_loan", None)]
        case RepayLoan():
            return [("repay_loan", None)]
        case Bid(amount, loans):
            return [("bid", amount)] + ([("bid_loans", loans)] if loans else [])
        case AcceptBid(winner):
            return [("accept", winner)]
        case BuyOut(loans):
            return [("buy_out", loans)]
        case StartBankAuction(lot, bid):
            return [("bank_lot", (bid.kind, lot))] + ([("bank_cash_bid", bid.amount)] if isinstance(bid, CashBid) else [])
        case RaiseBankBid(CashBid(amount)):
            return [("bank_cash_bid", amount)]
        case Produce(layout) if +layout.counter() == view.me.board.factory_district.contents():
            return [("produce", None)]
    return []


def make_agent(mix: str, seat: int, seed: int):
    if mix == "heuristic" or (mix == "mixed" and seat % 2 == 0):
        return HeuristicAgent(seed=seed * 10 + seat)
    return RandomAgent(seed * 10 + seat)


def round_trip(state: GameState, move: Move, stats: Counter) -> None:
    """Makes the move by hand from the mover's view and checks it plays exactly like the original."""
    actor = state.pending.actor
    view = observe(state, actor)
    draft = Draft(view)
    for token, src, dst, count in gestures_of(move, own_events(state, move)):
        assert dst in draft.targets(token, src, count), f"{move!r}: {dst} not highlighted"
        verdict = draft.try_gesture(token, src, dst, count)
        assert verdict, f"{move!r}: gesture {token} {src} -> {dst} x{count} refused: {verdict.reason}"
        stats["gestures"] += 1
    for name, value in controls_of(move, view):
        verdict = draft.control(name, value)
        assert verdict, f"{move!r}: control {name}={value!r} refused: {verdict.reason}"
        stats["controls"] += 1
    composed = draft.compose()
    expected, played = step(state, move), step(state, composed)
    assert played == expected and snapshot(played) == snapshot(expected), f"{move!r} composed as {composed!r}"


def play_round_trips(mix: str, players: int, seed: int, stats: Counter, max_turns: int = 300) -> set[type]:
    state = setup_game(players, seed=seed)
    state.journal = []
    agents = [make_agent(mix, seat, seed) for seat in range(players)]
    seen: set[type] = set()
    while not state.game_over and state.turn <= max_turns:
        actor = state.pending.actor
        pricing = getattr(agents[actor], "pricing", SimplePricing())
        move = agents[actor].choose(observe(state, actor), legal_moves(state, pricing))
        round_trip(state, move, stats)
        mark = len(state.journal)
        own = own_events(state, move)
        apply(state, move)
        assert state.journal[mark:mark + len(own)] == own
        seen.add(type(move))
        stats["moves"] += 1
    stats["games"] += 1
    return seen


ROUND_TRIP_GAMES = [("mixed", 3, 2), ("random", 4, 1), ("random", 5, 2), ("heuristic", 4, 0),
                    ("heuristic", 3, 1), ("heuristic", 5, 3), ("mixed", 4, 5), ("mixed", 5, 4), ("random", 3, 7)]


def test_every_move_round_trips_through_gestures_and_controls():
    stats: Counter = Counter()
    seen: set[type] = set()
    for game in ROUND_TRIP_GAMES:
        seen |= play_round_trips(*game, stats)
    assert seen == set(Move.__args__)
    assert stats["games"] == len(ROUND_TRIP_GAMES) and stats["gestures"] > 1000 and stats["controls"] > 500


def test_pieces_are_configured_once():
    assert set(PIECE_KINDS) == set(Piece)
    assert {kind for kind, row in PIECE_KINDS.items() if row.draggable} == {
        Piece.CONTAINER, Piece.FACTORY, Piece.WAREHOUSE, Piece.SHIP}
    assert sprite_key(container(R)) == "container-red" and sprite_key(ship_token(2)) == "ship-2"
    assert sprite_key(WAREHOUSE) == "warehouse"
    s = game(3)
    assert count_in(s, lot(Side.FACTORY, 0, 2), container(R)) == 1
    assert count_in(s, lot(Side.FACTORY, 0, 9), container(R)) == 0
    assert count_in(s, dock(Location.OCEAN), ship_token(1)) == 1
    assert count_in(s, SUPPLY, factory(R)) == s.supply.factories[R]


def test_every_move_type_has_a_spec_or_a_control():
    made = {t for spec in SPECS for t in spec.move_types}
    assert made == set(Move.__args__)
    for spec in SPECS:
        assert spec.lead or spec.lead_controls, spec.name
        assert set(spec.lead_controls) <= set(spec.controls) <= set(CONTROLS), spec.name


def refused(draft: Draft, *gesture, reason: str) -> None:
    """The gesture is refused with that reason and the draft is left as it was."""
    before, gestures, staged = draft.preview.clone(), list(draft.gestures), dict(draft.staged)
    verdict = draft.try_gesture(*gesture)
    assert not verdict and reason in verdict.reason, verdict
    assert draft.preview == before and draft.gestures == gestures and draft.staged == staged
    token, src, dst, *count = gesture
    assert dst not in draft.targets(token, src, *count)


def test_wrong_piece_for_the_zone_is_refused():
    draft = Draft(observe(game(3), 0))
    refused(draft, factory(R), SUPPLY, lot(Side.FACTORY, 0, 1), reason="a factory lot cannot take a factory")
    refused(draft, container(R), lot(Side.FACTORY, 0, 2), track(Piece.FACTORY, 0),
            reason="a factory track cannot take a container")
    refused(draft, container(R), lot(Side.FACTORY, 0, 2), dock(Location.OCEAN), reason="a dock cannot take a container")


def test_over_capacity_is_refused():
    draft = Draft(observe(game(3), 0))  # one factory: room for 2, one red already stored
    assert draft.try_gesture(container(R), SUPPLY, lot(Side.FACTORY, 0, 3))
    assert draft.cost == C.UNION_WAGE
    refused(draft, container(R), SUPPLY, lot(Side.FACTORY, 0, 1), reason="no room in the factory lot")
    assert draft.try_gesture(container(R), lot(Side.FACTORY, 0, 3), lot(Side.FACTORY, 0, 1))  # within a full store
    s = game(3)
    stock(s, s.players[0].ship.cargo, W, 5)
    s.players[0].ship.location, s.players[0].ship.harbor_owner = Location.HARBOR, 1
    stock(s, s.players[1].board.harbor_district.lots[3], B)
    draft = Draft(observe(s, 0))
    refused(draft, container(B), lot(Side.HARBOR, 1, 3), ship(0), reason="no room in the ship")


def test_opponents_zones_are_not_destinations():
    draft = Draft(observe(game(3), 0))
    refused(draft, container(R), lot(Side.FACTORY, 0, 2), lot(Side.FACTORY, 1, 1), reason="not yours")
    refused(draft, container(B), lot(Side.FACTORY, 1, 2), lot(Side.HARBOR, 2, 2), reason="not yours")
    refused(draft, ship_token(0), dock(Location.OCEAN), dock(Location.HARBOR, 0), reason="not an opponent's")
    refused(draft, ship_token(1), dock(Location.OCEAN), dock(Location.HARBOR, 2), reason="not yours")


def test_out_of_turn_is_refused():
    draft = Draft(observe(game(3), 1))
    refused(draft, container(B), SUPPLY, lot(Side.FACTORY, 1, 1), reason="not your decision")
    assert draft.control("end_turn").reason == "it is not your decision"
    assert draft.pending_controls() == [] and draft.targets(container(B), SUPPLY) == []
    with pytest.raises(DraftError, match="not your decision"):
        draft.compose()


def test_gestures_must_answer_the_decision_and_fit_together():
    s = delivering_game()  # player 1 must bid
    draft = Draft(observe(s, 1))
    refused(draft, container(B), SUPPLY, lot(Side.FACTORY, 1, 1), reason="you cannot produce now")
    assert draft.control("end_turn").reason == "End turn is not available now"
    assert not draft.control("bid", 10 ** 6)
    draft = Draft(observe(game(3), 0))
    assert draft.try_gesture(container(B), lot(Side.FACTORY, 1, 2), lot(Side.HARBOR, 0, 4))
    assert draft.cost == 2
    refused(draft, container(R), SUPPLY, lot(Side.FACTORY, 0, 1), reason="does not fit with the rest")
    assert draft.control("end_turn").reason.startswith("that does not fit")
    assert draft.compose() == FactoryPurchase(1, Lots.of({2: {B: 1}}), Lots.of({4: {B: 1}}))


def test_not_enough_cash_and_one_ship_move():
    s = game(3)
    s.players[0].cash, s.players[0].board.warehouses = 3, 2
    stock(s, s.players[1].board.factory_district.lots[2], B)
    draft = Draft(observe(s, 0))
    refused(draft, container(B), lot(Side.FACTORY, 1, 2), lot(Side.HARBOR, 0, 4), 2, reason="not enough cash")
    assert draft.try_gesture(ship_token(0), dock(Location.OCEAN), dock(Location.BANK))
    refused(draft, ship_token(0), dock(Location.BANK), dock(Location.OCEAN), reason="only one ship")
    assert draft.compose() == Sail(Location.BANK)


def test_compose_explains_what_is_missing_and_undo_restores_the_preview():
    s = game(3)
    draft = Draft(observe(s, 0))
    with pytest.raises(DraftError, match="nothing to play yet"):
        draft.compose()
    assert draft.control("bank_lot", ("nowhere", 9)).reason == "choose one of the options"
    lots = next(c for c in draft.pending_controls() if c.name == "bank_lot")
    assert draft.control("bank_lot", lots.options[0])
    with pytest.raises(DraftError, match="not make a whole move"):
        draft.compose()
    draft.undo()
    assert draft.values == {}
    start = draft.preview.clone()
    assert draft.try_gesture(Token(Piece.WAREHOUSE), SUPPLY, track(Piece.WAREHOUSE, 0))
    assert draft.cost == C.WAREHOUSE_TRACK_COSTS[1] and draft.compose() == BuildWarehouse()
    draft.undo()
    assert draft.preview == start and draft.gestures == [] and draft.cost == 0
    assert draft.try_gesture(container(R), SUPPLY, lot(Side.FACTORY, 0, 1))
    draft.clear()
    assert draft.preview == start


def test_a_container_bank_bid_is_staged_and_needs_a_lot():
    draft = Draft(observe(game(3), 0))
    assert draft.try_gesture(container(R), lot(Side.FACTORY, 0, 2), bank_bid(0, Side.FACTORY))
    assert draft.staged == {bank_bid(0, Side.FACTORY): Counter({R: 1})}
    assert draft.preview.players[0].board.factory_district.stored() == 0
    with pytest.raises(DraftError, match="choose which cash lot"):
        draft.compose()
    lots = next(c for c in draft.pending_controls() if c.name == "bank_lot").options
    cash_lot = next(option for option in lots if option[0].value == "cash")
    assert draft.control("bank_lot", cash_lot)
    move = draft.compose()
    assert isinstance(move, StartBankAuction) and move.lot == cash_lot[1]
    assert step(game(3), move).bank.auctions


def test_targets_agree_with_try_gesture():
    state = setup_game(4, seed=3)
    agents = [make_agent("mixed", seat, 3) for seat in range(4)]
    checked = 0
    while checked < 60 and not state.game_over:
        actor = state.pending.actor
        pricing = getattr(agents[actor], "pricing", SimplePricing())
        move = agents[actor].choose(observe(state, actor), legal_moves(state, pricing))
        gestures = gestures_of(move, own_events(state, move))
        if gestures:
            draft = Draft(observe(state, actor))
            token, src, _, count = gestures[0]
            targets = draft.targets(token, src, count)
            for zone in draft.drop_zones():
                accepted = draft.try_gesture(token, src, zone, count)
                assert bool(accepted) == (zone in targets), (move, zone, accepted)
                if accepted:
                    draft.undo()
            checked += 1
        apply(state, move)
    assert checked == 60


def test_drafts_and_controls_never_show_hidden_information():
    drafts = []
    for bid in (Bid(3), Bid(25, loans=1)):
        s = delivering_game()
        s.journal = []
        apply(s, bid)  # player 1 seals a bid; player 2 drafts next
        draft = Draft(observe(s, 2))
        assert all(p.scoring_card == HIDDEN_CARD for p in draft.preview.players if p.index != 2)
        assert 1 not in draft.preview.delivery.sealed
        assert draft.control("bid", 4)
        lines = describe.event_lines(observe(s, 2).events, ["A", "B", "C"], observe(s, 2).state)
        drafts.append((draft.preview, draft.pending_controls(), draft.cost, lines))
    assert drafts[0] == drafts[1]


def human_session(players: int, seed: int, bots: str = "random") -> GameSession:
    first = setup_game(players, "standard", seed).first_player
    return GameSession(GameConfig(players=players, human_seat=first, bots=[bots] * players, seed=seed))


def test_a_human_plays_a_whole_game_by_hand():
    """Every human move is made through session.gesture / control / confirm; bots' sealed bids
    stay out of the log until revealed, and the drafts never see opponents' cards."""
    session = human_session(4, seed=7)
    human, helper = session.human, RandomAgent(11)
    made = Counter()
    while not session.over and session.state.turn < 200:
        logged = len(session.log)
        if not session.human_to_move:
            actor, move = session.actor, session.bot_step()
            if isinstance(move, Bid):
                assert session.log[logged] == f"{session.names[actor]} places a sealed bid."
                assert BidSealed(actor, False) in session.last_events or BidSealed(actor, True) in session.last_events
            assert all(e.visible_to in (None, human) for e in session.last_events)
            continue
        state = session.state
        move = helper.choose(observe(state, human), session.legal_moves_for_human())
        played = session.moves_played
        draft = session.begin_draft()
        assert all(p.scoring_card == HIDDEN_CARD for p in draft.preview.players if p.index != human)
        for token, src, dst, count in gestures_of(move, own_events(state, move)):
            assert session.gesture(token, src, dst, count), (move, token, src, dst)
        for name, value in controls_of(move, draft.view):
            assert session.control(name, value), (move, name, value)
        if session.moves_played == played:
            assert session.confirm(), move
        assert session.moves_played == played + 1 and session.draft is None
        assert session.log[logged] == describe.describe_move(move, state, human, session.names)
        made[type(move)] += 1
    assert sum(made.values()) > 50 and len(made) >= 10


def test_the_engine_judges_what_a_draft_composes():
    session = human_session(4, seed=0, bots="heuristic")
    supply_color = next(c for c in C.COLORS if c != session.state.players[session.human].board.factories[0])
    assert session.gesture(container(supply_color), SUPPLY, lot(Side.FACTORY, session.human, 1))
    before = repr(session.state)
    verdict = session.confirm()
    assert not verdict.ok and verdict.reason == "each factory produces one container of its colour"
    assert repr(session.state) == before and session.draft.gestures


def test_log_lines_come_from_events():
    session = human_session(3, seed=4, bots="heuristic")
    assert session.control("end_turn")
    assert session.log[-2].endswith("ends the turn.") and session.log[-1].startswith("--- Turn 2:")
    names = ["A", "B", "C"]
    s = game(3)
    s.players[1].loans, s.supply.loan_cards, s.players[1].cash = 1, C.LOAN_CARDS - 1, 0
    lines = describe.event_lines(engine.apply_events(s, EndTurn()), names, s)
    assert lines == ["--- Turn 2: B ---", "B takes a $10 loan to pay interest.", "B pays $1 interest to the Bank."]
    s = game(3)
    s.players[1].loans, s.supply.loan_cards, s.players[1].cash = 2, C.LOAN_CARDS - 2, 0
    lines = describe.event_lines(engine.apply_events(s, EndTurn()), names, s)
    assert lines == ["--- Turn 2: B ---", "B loses 1 blue (factory lot) to the Bank for unpaid interest."]
