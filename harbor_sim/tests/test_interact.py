"""Headless tests of the interaction layer: guided flows, the action catalog and the undoable turn."""

from collections import Counter
from unittest.mock import patch

import pytest

from harbor_sim import components as C
from harbor_sim import engine
from harbor_sim.agents import HeuristicAgent, RandomAgent
from harbor_sim.containers import Bag, Lots
from harbor_sim.decisions import ChooseAction, ChooseReshelving
from harbor_sim.engine import apply, step
from harbor_sim.events import BidSealed
from harbor_sim.interact import describe
from harbor_sim.interact.catalog import ActionCatalog, CardAction, Entry
from harbor_sim.interact.flow_run import Choose, FlowRun, Place
from harbor_sim.interact.flows import FLOW, FLOWS
from harbor_sim.interact.pieces import (PIECE_KINDS, WAREHOUSE, Token, container, count_in, factory, ship_token,
                                        sprite_key)
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.interact.specs import tray
from harbor_sim.movegen import SimplePricing, legal_moves
from harbor_sim.moves import (Bid, CashBid, ContainerBid, EndTurn, FactoryPurchase, Move, Produce, RaiseBankBid,
                              StartBankAuction, TakeLoan)
from harbor_sim.state import GameState, Location, Side, setup_game
from harbor_sim.view import HIDDEN_CARD, observe
from harbor_sim.zones import (SUPPLY, ZONE_KINDS, Piece, ZoneKind, bank_bid, bank_cash, bank_lot, dock, lot, ship,
                              zones_of)

from .builders import B, R, W, delivering_game, game, stock
from .test_ledger import snapshot

TOKEN = Token(Piece.AUCTION_TOKEN)


def own_effects(state: GameState, move: Move) -> GameState:
    """The state right after the move itself, before the turn flow carries on (next turn, interest...)."""
    scratch = state.clone()
    with patch.object(engine, "advance", lambda s: None):
        apply(scratch, move)
    return scratch


def entry_for(catalog: ActionCatalog, move: Move) -> Entry:
    for entry in catalog.entries():
        if entry.move == move or entry.flow is not None and FLOW[entry.flow].offers(move):
            return entry
    raise AssertionError(f"no catalog entry makes {move!r}")


def drag_of(run: FlowRun, step: Choose, value):
    """The piece and source a player would drag to make this choice."""
    piece = step.drag[0].piece
    if piece is Piece.SHIP:
        boat = run.preview.players[run.me].ship
        return ship_token(run.me), dock(boat.location, boat.harbor_owner)
    if piece is Piece.AUCTION_TOKEN:
        return TOKEN, SUPPLY
    return (WAREHOUSE if value is Piece.WAREHOUSE else factory(value)), SUPPLY


def wanted(run: FlowRun, target: GameState, zone) -> Counter | None:
    """How many containers the zone should hold once the move is made, or None for a tray (a pass-through)."""
    if run.draft.is_tray(zone):
        return None
    try:
        return Counter(ZONE_KINDS[zone.kind].containers(target, zone))
    except KeyError:
        return Counter()


def placements(run: FlowRun, target: GameState):
    """Gestures that move containers from where the step's patterns allow toward the target, one at a time."""
    draft, patterns = run.draft, run.patterns()
    zones = draft.drop_zones(patterns)
    for p in patterns:
        ends = [[z for z in zones if z.kind is end.kind and (end.keys is None or z.key in end.keys)]
                for end in (p.src, p.dst)]
        for src in ends[0]:
            for dst in ends[1]:
                for color in C.COLORS:
                    want_src = wanted(run, target, src)
                    surplus = draft.held(src)[color] - (0 if want_src is None else want_src[color])
                    want_dst = wanted(run, target, dst)
                    deficit = surplus if want_dst is None else want_dst[color] - draft.held(dst)[color]
                    n = 1 if dst.kind is ZoneKind.BANK_LOT else min(surplus, deficit)  # dealt one at a time
                    if src != dst and min(surplus, deficit) > 0 and draft.check(container(color), src, dst, n, patterns):
                        yield container(color), src, dst, n


def drive(get_run, act, move: Move, target: GameState, stats: Counter) -> None:
    """Makes the move through the flow's steps: choices (by dragging where a piece picks them) and placements."""
    while (run := get_run()) is not None and not run.complete:
        current = run.step
        if isinstance(current, Choose):
            value = current.value(move, run)
            if current.drag:
                token, src = drag_of(run, current, value)
                dst = next(z for z in run.targets(token, src) if current.picks(run, token, z) == value)
                verdict = act("place", token, src, dst)
                stats["drags"] += 1
            else:
                verdict = act("choose", value)
                stats["choices"] += 1
            assert verdict, f"{move!r}: {current.field}={value!r}: {verdict.reason}"
            continue
        while (gesture := next(placements(run, target), None)) is not None:
            token, src, dst, n = gesture
            assert dst in run.targets(token, src), f"{move!r}: {dst} not highlighted"
            verdict = act("place", token, src, dst, n)
            assert verdict, f"{move!r}: {gesture}: {verdict.reason}"
            stats["placements"] += 1
        verdict = act("done")
        assert verdict, f"{move!r}: done at {current.label}: {verdict.reason}"


def round_trip(state: GameState, move: Move, stats: Counter) -> None:
    """Makes the move through the catalog and its flow from the mover's view. It must play exactly like the original."""
    view = observe(state, state.pending.actor)
    catalog = ActionCatalog(view)
    entry = entry_for(catalog, move)
    if entry.move is not None:
        stats["free moves"] += 1
        return
    run = catalog.run(entry)
    ops = {"choose": run.choose, "place": run.place, "done": run.done}
    drive(lambda: run, lambda op, *args: ops[op](*args), move, own_effects(state, move), stats)
    assert run.check(), run.check().reason
    composed = run.compose()
    expected, played = step(state, move), step(state, composed)
    assert played == expected and snapshot(played) == snapshot(expected), f"{move!r} composed as {composed!r}"
    stats[entry.flow] += 1


def make_agent(mix: str, seat: int, seed: int):
    if mix == "heuristic" or (mix == "mixed" and seat % 2 == 0):
        return HeuristicAgent(seed=seed * 10 + seat)
    return RandomAgent(seed * 10 + seat)


def play_round_trips(mix: str, players: int, seed: int, stats: Counter, max_turns: int = 300) -> set[type]:
    state = setup_game(players, seed=seed)
    agents = [make_agent(mix, seat, seed) for seat in range(players)]
    seen: set[type] = set()
    while not state.game_over and state.turn <= max_turns:
        actor = state.pending.actor
        pricing = getattr(agents[actor], "pricing", SimplePricing())
        move = agents[actor].choose(observe(state, actor), legal_moves(state, pricing))
        round_trip(state, move, stats)
        apply(state, move)
        seen.add(type(move))
        stats["moves"] += 1
    stats["games"] += 1
    return seen


ROUND_TRIP_GAMES = [("mixed", 3, 2), ("random", 4, 1), ("random", 5, 2), ("heuristic", 4, 0),
                    ("heuristic", 3, 1), ("heuristic", 5, 3), ("mixed", 4, 5), ("mixed", 5, 4), ("random", 3, 7)]


def test_every_move_round_trips_through_the_catalog_and_flows():
    stats: Counter = Counter()
    seen: set[type] = set()
    for game_args in ROUND_TRIP_GAMES:
        seen |= play_round_trips(*game_args, stats)
    assert seen == set(Move.__args__)
    assert {flow.name for flow in FLOWS} <= set(stats)
    assert stats["games"] == len(ROUND_TRIP_GAMES) and stats["placements"] > 1000 and stats["drags"] > 500


def test_pieces_are_configured_once():
    assert set(PIECE_KINDS) == set(Piece)
    assert {kind for kind, row in PIECE_KINDS.items() if row.draggable} == {
        Piece.CONTAINER, Piece.FACTORY, Piece.WAREHOUSE, Piece.SHIP, Piece.AUCTION_TOKEN}
    assert sprite_key(container(R)) == "container-red" and sprite_key(ship_token(2)) == "ship-2"
    assert sprite_key(WAREHOUSE) == "warehouse"
    s = game(3)
    assert count_in(s, lot(Side.FACTORY, 0, 2), container(R)) == 1
    assert count_in(s, lot(Side.FACTORY, 0, 9), container(R)) == 0
    assert count_in(s, dock(Location.OCEAN), ship_token(1)) == 1
    assert count_in(s, SUPPLY, factory(R)) == s.supply.factories[R]


def produce_run(s: GameState, me: int = 0) -> FlowRun:
    catalog = ActionCatalog(observe(s, me))
    return catalog.run(next(e for e in catalog.entries() if e.flow == "Produce"))


def test_produce_makes_only_the_forced_containers_and_places_them_only_on_factory_lots():
    s = game(3)
    s.players[0].board.factories.append(B)  # two factories: red and blue, room for 4, one red stored
    s.supply.factories[B] -= 1
    run = produce_run(s)
    new = tray(0, Side.FACTORY)
    assert isinstance(run.step, Place)  # the containers were made automatically: no choice to make
    assert run.staged == {new: Counter({R: 1, B: 1})}
    assert run.preview.players[0].cash == s.players[0].cash - C.UNION_WAGE
    assert run.preview.players[s.right_of(0)].cash == s.players[s.right_of(0)].cash + C.UNION_WAGE
    before = run.preview.clone()
    for dst in (lot(Side.HARBOR, 0, 2), lot(Side.FACTORY, 1, 1), ship(0), bank_lot(0), bank_bid(0, Side.FACTORY)):
        verdict = run.place(container(R), new, dst)
        assert not verdict, dst
        assert dst not in run.targets(container(R), new)
    assert not run.place(container(W), SUPPLY, lot(Side.FACTORY, 0, 1))       # nothing extra from the supply
    assert not run.place(container(W), new, lot(Side.FACTORY, 0, 1))          # only what was made
    assert not run.place(container(R), new, lot(Side.FACTORY, 0, 1), 2)
    assert not run.place(container(R), lot(Side.FACTORY, 0, 2), lot(Side.HARBOR, 0, 2))
    assert run.preview == before and run.draft.gestures == []
    assert set(run.targets(container(R), new)) == {lot(Side.FACTORY, 0, p) for p in C.FACTORY_LOT_PRICES}
    assert run.place(container(B), SUPPLY, lot(Side.FACTORY, 0, 4))           # the supply's piece stands for the new one
    assert run.staged[new] == Counter({R: 1}) and not run.place(container(B), SUPPLY, lot(Side.FACTORY, 0, 4))
    assert run.place(container(R), lot(Side.FACTORY, 0, 2), lot(Side.FACTORY, 0, 3))  # repricing stored ones is allowed
    assert run.done() and run.complete                                         # the red left in the tray is placed
    move = run.compose()
    assert isinstance(move, Produce) and move.layout.counter() == Counter({R: 2, B: 1})
    assert run.check() and step(s, move).players[0].board.factory_district.lots[4][B] == 1


def test_produce_done_without_dragging_is_valid():
    for players in (3, 4, 5):
        for seed in range(4):
            s = setup_game(players, seed=seed)
            run = produce_run(s, s.pending.actor)
            assert run.done() and run.complete and run.check(), run.check().reason
            assert isinstance(run.compose(), Produce) and run.draft.gestures  # the tray was placed for you


def test_produce_with_a_choice_of_colours_offers_only_the_engine_options():
    s = game(3)
    board = s.players[0].board
    board.factories += [B, W]
    s.supply.factories[B] -= 1
    s.supply.factories[W] -= 1
    stock(s, board.factory_district.lots[1], R, 3)  # 4 of 6 used: only 2 of the 3 factories can produce
    run = produce_run(s)
    assert isinstance(run.step, Choose) and run.step.field == "made"
    options = run.options()
    assert sorted(len(bag) for bag in options) == [2, 2, 2] and not run.choose(Bag.of({R: 2}))
    assert run.choose(options[0]) and run.staged[tray(0, Side.FACTORY)] == options[0].counter()


def finish_with_defaults(run: FlowRun) -> bool:
    for _ in range(12):
        if run.complete:
            return True
        current = run.step
        if isinstance(current, Choose) and current.default is None:
            verdict = run.choose(run.options()[0])
        else:
            verdict = run.done()
        if not verdict:
            return False
    return run.complete


def sampled_states(players: int, seed: int, every: int):
    state = setup_game(players, seed=seed)
    agents = [make_agent("mixed", seat, seed) for seat in range(players)]
    count = 0
    while not state.game_over and state.turn < 120:
        if count % every == 0:
            yield state
        actor = state.pending.actor
        move = agents[actor].choose(observe(state, actor), legal_moves(state, SimplePricing()))
        apply(state, move)
        count += 1


def pieces_on(view_state: GameState, zone, me: int):
    if zone == SUPPLY:
        return [container(c) for c in C.COLORS] + [factory(c) for c in C.COLORS] + [WAREHOUSE, TOKEN]
    return [t for t in [container(c) for c in C.COLORS] + [ship_token(me)] if count_in(view_state, zone, t)]


def test_catalog_entries_only_make_moves_the_engine_accepts():
    checked = Counter()
    for players in (3, 4, 5):
        for state in sampled_states(players, seed=players + 20, every=7):
            me = state.pending.actor
            view = observe(state, me)
            catalog = ActionCatalog(view)
            for zone in zones_of(view.state):
                for entry in catalog.at_zone(zone):
                    run = catalog.run(entry)
                    if finish_with_defaults(run):
                        step(state, run.compose())
                        checked["at_zone"] += 1
                for token in pieces_on(view.state, zone, me):
                    for entry in catalog.for_drag(token, zone):
                        for dst in catalog.run(entry).targets(token, zone):
                            run = catalog.run(entry)
                            assert run.place(token, zone, dst), (entry, token, zone, dst)
                            if finish_with_defaults(run):
                                step(state, run.compose())  # raises if the engine refuses
                                checked["for_drag"] += 1
    assert checked["at_zone"] > 100 and checked["for_drag"] > 100, checked


def test_the_auction_token_chooses_the_bank_lot():
    s = game(3)
    catalog = ActionCatalog(observe(s, 0))
    entries = catalog.for_drag(TOKEN, SUPPLY)
    assert [e.flow for e in entries] == ["Call Bank"]
    run = catalog.run(entries[0])
    targets = run.targets(TOKEN, SUPPLY)
    assert bank_lot(0) in targets and bank_cash(0) in targets
    assert not run.place(TOKEN, SUPPLY, lot(Side.FACTORY, 0, 1))
    assert run.place(TOKEN, SUPPLY, bank_lot(0)) and run.step.field == "amount"
    assert run.choose(3) and run.compose() == StartBankAuction(0, CashBid(3))
    run = catalog.run(entries[0])
    assert run.place(TOKEN, SUPPLY, bank_cash(1)) and isinstance(run.step, Place)
    assert not run.done()  # a container bid needs at least one container
    color = s.players[0].board.factories[0]
    assert run.place(container(color), lot(Side.FACTORY, 0, 2), bank_bid(0, Side.FACTORY))
    assert run.staged == {bank_bid(0, Side.FACTORY): Counter({color: 1})}
    assert run.done() and run.check()
    assert run.compose() == StartBankAuction(1, ContainerBid(Lots.of({2: {color: 1}}), Lots()))
    labels = [e.label for e in catalog.at_zone(bank_cash(2))]
    assert labels == ["Call Bank: open cash lot III"]


def test_by_action_reasons():
    s = game(3)
    assert all(not a.available and a.reason == "not your turn"
               for a in ActionCatalog(observe(s, 1)).by_action().values())
    s.players[0].cash = 0
    actions = ActionCatalog(observe(s, 0)).by_action()
    assert actions[CardAction.BUILD].reason == "can't afford"
    assert actions[CardAction.PRODUCE].reason == "can't afford the $1 wage"
    assert actions[CardAction.HARBOR_PURCHASE].reason == "your ship is not docked at an opponent's harbor"
    assert actions[CardAction.SAIL].available and actions[CardAction.TAKE_LOAN].available
    assert actions[CardAction.REPAY_LOAN].reason == "no loan to repay"
    s = game(3)
    s.turn_state.produced = s.turn_state.called_bank = True
    actions = ActionCatalog(observe(s, 0)).by_action()
    assert actions[CardAction.PRODUCE].reason == "once per turn"
    assert actions[CardAction.CALL_BANK].reason == "once per turn"
    s = game(3)
    s.turn_state.actions_used = 2
    s.players[0].loans, s.supply.loan_cards = 1, C.LOAN_CARDS - 1  # can still repay, so the turn goes on
    actions = ActionCatalog(observe(s, 0)).by_action()
    assert actions[CardAction.SAIL].reason == "no actions left" and actions[CardAction.BUILD].reason == "no actions left"
    assert actions[CardAction.REPAY_LOAN].available and actions[CardAction.END_TURN].available
    s = delivering_game()
    actions = ActionCatalog(observe(s, 1)).by_action()
    assert actions[CardAction.BUILD].reason == "answer the current decision first"
    assert [e.flow for e in ActionCatalog(observe(s, 1)).entries()] == ["Delivery bid"]


def human_session(players: int, seed: int, bots: str = "random") -> GameSession:
    first = setup_game(players, "standard", seed).first_player
    return GameSession(GameConfig(players=players, human_seat=first, bots=[bots] * players, seed=seed))


def act_on(session: GameSession):
    return lambda op, *args: session.flow_step(op, *args)


def play_by_flow(session: GameSession, move: Move, stats: Counter) -> None:
    """The human makes `move` through session.catalog / start_flow / flow_step."""
    target = own_effects(session.state, move)
    entry = entry_for(session.catalog(), move)
    verdict = session.start_flow(entry)
    assert verdict, (move, verdict.reason)
    drive(lambda: session.flow, act_on(session), move, target, stats)
    assert session.flow is None


def session_seat(players: int, seed: int) -> GameSession:
    session = human_session(players, seed)
    assert session.human_to_move and isinstance(session.state.pending, ChooseAction)
    return session


def start_and_finish(session: GameSession, flow: str, *ops) -> None:
    entry = next(e for e in session.catalog().entries() if e.flow == flow)
    assert session.start_flow(entry)
    for op in ops:
        assert session.flow_step(*op), op


def buy_one(session: GameSession) -> None:
    """A Factory Purchase of one container, by dragging it from a seller's lot into the harbor tray."""
    me, state = session.human, session.state
    seller, price, color = next((o, p, c) for o in state.opponents(me)
                                for p, stored in state.players[o].board.factory_district.lots.items()
                                for c, n in stored.items() if n)
    assert session.drop(container(color), lot(Side.FACTORY, seller, price), tray(me, Side.HARBOR))
    assert session.flow.choices["seller"] == seller
    assert session.flow_step("done") and session.flow is None


def test_undo_restores_the_exact_checkpoint():
    session = session_seat(4, seed=3)
    checkpoint = session.state.clone()
    start_and_finish(session, "Produce", ("done",))
    middle, log_middle, played = session.state.clone(), list(session.log), session.moves_played
    assert session.turn.open and session.state != checkpoint and session.committed == checkpoint
    assert session.start_flow(next(e for e in session.catalog().entries() if e.move == TakeLoan()))
    buy_one(session)
    assert [type(m) for m in session.turn_moves()] == [Produce, TakeLoan, FactoryPurchase]
    assert not session.pending_commit  # two actions, but a loan can still be repaid: the turn goes on
    assert session.display_state().players[session.human].loans == 1
    assert session.undo() and session.undo()
    assert session.state == middle and snapshot(session.state) == snapshot(middle)
    assert session.log == log_middle and session.moves_played == played
    assert session.undo() and session.turn is None
    assert session.state == checkpoint and snapshot(session.state) == snapshot(checkpoint)
    assert not session.undo()


def test_buying_on_from_one_seller_is_one_purchase_with_every_step_undoable():
    session = session_seat(4, seed=3)
    me, state = session.human, session.state.clone()
    seller, other = state.opponents(me)[:2]
    state.players[me].board.warehouses = 5
    for owner in (seller, other):
        state.players[owner].board.factory_district.lots[2] = Counter({W: 3})
    session.state = state
    actions = lambda: session.state.turn_state.actions_used  # noqa: E731
    start, cash = snapshot(session.state), state.players[me].cash

    def buy(owner, price):
        return session.drop(container(W), lot(Side.FACTORY, owner, 2), lot(Side.HARBOR, me, price))
    assert buy(seller, 4) and buy(seller, 5)
    assert session.flow.preview.players[me].cash == cash - 4 and snapshot(session.state) == start
    assert session.undo() and session.flow.preview.players[me].cash == cash - 2      # the second container only
    assert buy(seller, 6) and session.flow_step("done") and actions() == 1
    assert buy(seller, 3) and actions() == 0                    # the same seller again: the same purchase, open again
    assert buy(other, 2) and actions() == 1                     # another seller: the first purchase ends, a second begins
    first = FactoryPurchase(seller, Lots.of({2: Counter({W: 3})}),
                            session.turn.applied[0].after.players[me].board.harbor_district.layout())
    assert session.turn_moves() == [first]
    assert session.request_end_turn() and [type(m) for m in session.turn_moves()][:2] == [FactoryPurchase] * 2
    while session.undo():
        pass
    assert snapshot(session.state) == start and session.turn is None and session.flow is None


def test_bots_never_act_on_an_open_turn():
    session = session_seat(3, seed=1)
    start_and_finish(session, "Produce", ("done",))
    assert session.turn.open and not session.pending_commit and not session.bots_may_act
    with pytest.raises(RuntimeError, match="not committed"):
        session.bot_step()
    assert session.request_end_turn() and session.pending_commit == "you end your turn"
    assert not session.bots_may_act and session.state.pending.actor != session.human
    with pytest.raises(RuntimeError, match="not committed"):
        session.bot_step()
    assert all(a.reason == "confirm or undo first" for a in session.catalog().by_action().values())
    assert not session.start_flow(Entry(CardAction.PRODUCE, "Produce", "Produce"))
    assert session.committed.turn == 1 and session.state.turn == 2
    assert session.confirm_commit() and session.turn is None and session.bots_may_act
    played = session.moves_played
    session.bot_step()
    assert session.moves_played == played + 1


def test_commit_points():
    # End turn. Undo takes it back.
    session = session_seat(3, seed=1)
    me = session.human
    assert session.request_end_turn() and session.pending_commit == "you end your turn"
    assert session.undo() and session.turn is None and session.human_to_move
    # The engine ends the turn after two actions.
    start_and_finish(session, "Produce", ("done",))
    assert not session.pending_commit
    assert session.drop(ship_token(me), dock(Location.OCEAN), dock(Location.BANK))
    if session.flow is not None:
        assert session.flow_step("done")
    assert session.pending_commit == "your actions are used up: the turn ends"
    assert session.confirm_commit() and session.bots_may_act
    # A delivery starts an auction for the other players.
    session = session_seat(3, seed=1)
    s = session.state.clone()
    stock(s, s.players[me].ship.cargo, W)
    session.state = s
    assert session.drop(ship_token(me), dock(Location.OCEAN), dock(Location.CONTAINER_ISLAND))
    assert session.pending_commit == "your delivery starts an auction and ends your turn"
    assert session.confirm_commit() and session.bots_may_act
    session.bot_step()
    # Outbidding a container bid at the Bank sends the containers back: the other player must reshelve.
    s = game(3)
    apply(s, StartBankAuction(0, ContainerBid(Lots.of({2: {s.players[0].board.factories[0]: 1}}), Lots())))
    apply(s, EndTurn())
    color = s.players[1].board.factories[0]
    stock(s, s.players[1].board.factory_district.lots[3], color)
    session = GameSession(GameConfig(players=3, human_seat=1, bots=["random"] * 3, seed=0))
    session.state = s
    [entry] = session.catalog().at_zone(bank_cash(0))
    assert entry.label == "Call Bank: outbid on cash lot I"
    assert session.start_flow(entry)
    assert session.flow_step("place", container(color), lot(Side.FACTORY, 1, 2), bank_bid(1, Side.FACTORY))
    verdict = session.flow_step("done")
    assert not verdict and verdict.reason == "put containers from your lots onto the bid: move at least 2"
    assert session.flow is not None and isinstance(session.flow.step, Place) and session.turn is None
    assert session.flow_step("place", container(color), lot(Side.FACTORY, 1, 3), bank_bid(1, Side.FACTORY))
    assert session.flow_step("done") and session.flow is None
    assert isinstance(session.turn_moves()[-1], RaiseBankBid)
    assert isinstance(session.state.pending, ChooseReshelving) and session.state.pending.actor == 0
    assert session.pending_commit == "your outbid sends the other player's containers back to reshelve"
    assert session.confirm_commit() and session.bots_may_act
    session.bot_step()  # player 0 reshelves
    assert session.committed.pending.actor == 1


def test_answers_outside_your_turn_commit_at_once():
    s = delivering_game()
    session = GameSession(GameConfig(players=3, human_seat=1, bots=["random"] * 3, seed=0))
    session.state = s
    start_and_finish(session, "Delivery bid", ("choose", 4), ("done",))
    assert session.turn is None and session.flow is None and session.bots_may_act
    assert session.committed.delivery.sealed[1] == Bid(4)


def test_flow_previews_never_show_hidden_information():
    seen = []
    for bid in (Bid(3), Bid(25, loans=1)):
        s = delivering_game()
        s.journal = []
        apply(s, bid)  # player 1 seals a bid, player 2 bids next
        view = observe(s, 2)
        catalog = ActionCatalog(view)
        run = catalog.run(catalog.entries()[0])
        assert all(p.scoring_card == HIDDEN_CARD for p in run.preview.players if p.index != 2)
        assert 1 not in run.preview.delivery.sealed
        lines = describe.event_lines(view.events, ["A", "B", "C"], view.state)
        seen.append((run.preview, list(run.options()), catalog.by_action(), lines))
        assert run.choose(4)
        seen.append((run.preview, list(run.options())))
    assert seen[0] == seen[2] and seen[1] == seen[3]


def test_a_human_plays_whole_games_through_flows():
    """Every human move is made with session.start_flow / flow_step and confirmed at commit points.
    Bots' sealed bids stay out of the log until revealed, and the human only ever sees their view."""
    stats = Counter()
    for players, seed in ((4, 7), (3, 2), (5, 5)):
        session = human_session(players, seed=seed)
        human, helper = session.human, RandomAgent(seed + 11)
        while not session.over and session.state.turn < 150:
            if session.pending_commit:
                assert session.confirm_commit()
                continue
            logged = len(session.log)
            if not session.human_to_move:
                actor, move = session.actor, session.bot_step()
                if isinstance(move, Bid):
                    assert session.log[logged] == f"{session.names[actor]} places a sealed bid."
                    assert any(isinstance(e, BidSealed) for e in session.last_events)
                assert all(e.visible_to in (None, human) for e in session.last_events)
                continue
            state = session.state
            assert all(p.scoring_card == HIDDEN_CARD for p in session.display_state().players if p.index != human)
            move = helper.choose(observe(state, human), session.legal_moves_for_human())
            played = session.moves_played
            play_by_flow(session, move, stats)
            assert session.moves_played == played + 1, move
            assert session.log[logged] == describe.describe_move(move, state, human, session.names)
            stats[type(move).__name__] += 1
    assert stats["EndTurn"] > 20 and len([k for k in stats if k[0].isupper()]) >= 10, stats


def test_the_engine_judges_what_a_flow_composes():
    session = session_seat(4, seed=0)
    me = session.human
    s = session.state.clone()
    s.players[me].cash = 2
    session.state = s
    entry = next(e for e in session.catalog().entries() if e.flow == "Factory Purchase")
    assert session.start_flow(entry)
    run = session.flow
    if run.step.field == "seller":
        assert session.flow_step("choose", run.options()[0])
    seller = run.choices["seller"]
    expensive = [(p, c) for p, lot_ in s.players[seller].board.factory_district.lots.items() for c, n in lot_.items()
                 if n and p > 2]
    if expensive:
        price, color = expensive[0]
        verdict = session.flow_step("place", container(color), lot(Side.FACTORY, seller, price), tray(me, Side.HARBOR))
        assert not verdict and verdict.reason == "not enough cash"
    before = repr(session.state)
    assert not session.flow_step("done")  # nothing picked
    assert repr(session.state) == before and session.flow is not None


def test_log_lines_come_from_events():
    session = human_session(3, seed=4, bots="heuristic")
    assert session.request_end_turn() and session.confirm_commit()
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
