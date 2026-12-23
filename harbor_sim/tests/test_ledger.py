from collections import Counter

import pytest

from harbor_sim import components as C
from harbor_sim.agents import HeuristicAgent, HeuristicParams, RandomAgent
from harbor_sim.containers import Bag, Lots
from harbor_sim.decisions import ChooseDeliveryOutcome
from harbor_sim.engine import IllegalMove, apply, apply_events, ledger
from harbor_sim.events import (AuctionOpened, AuctionOutbid, AuctionWon, BidSealed, BidsRevealed, Built,
                               CashPaid, ContainersMoved, LoanChanged, ShipMoved, StorageReserved)
from harbor_sim.movegen import SimplePricing, legal_moves
from harbor_sim.moves import Bid, Move
from harbor_sim.state import GameState, Side, setup_game
from harbor_sim.tools.trace_games import trace_game
from harbor_sim.view import observe
from harbor_sim.zones import (SUPPLY, ZONE_KINDS, Piece, ZoneKind, bank_cash, bank_lot, delivery_bid, holding,
                              island, lot, purse, ship, zones_of)

from .builders import R, W, delivering_game, game, stock


def own_color(state: GameState, player: int):
    return state.players[player].board.factories[0]


def assert_refused(state: GameState, call, *args) -> None:
    before = repr(state)
    with pytest.raises(IllegalMove):
        call(state, *args)
    assert repr(state) == before


def test_refused_transfers_change_nothing():
    s = game(3)
    color = own_color(s, 0)
    stock(s, s.players[0].ship.cargo, W, 4)
    assert_refused(s, ledger.transfer, lot(Side.FACTORY, 0, 2), ship(0), {color: 2})  # holds only 1
    assert_refused(s, ledger.transfer, lot(Side.FACTORY, 0, 2), purse(1), {color: 1})  # cash only
    assert_refused(s, ledger.transfer, SUPPLY, ship(0), {R: 2})  # ship holds 5
    assert_refused(s, ledger.transfer, lot(Side.FACTORY, 0, 9), ship(0), {color: 1})  # no such lot
    assert_refused(s, ledger.transfer_all, ship(0), purse(0))
    assert_refused(s, ledger.arrange, 0, Side.HARBOR, Lots.of({2: {color: 1}}))  # nothing arrives
    assert_refused(s, ledger.arrange, 0, Side.HARBOR, Lots.of({2: {R: 2}}), [(SUPPLY, {R: 2})])  # room for 1


def test_refused_payments_and_builds_change_nothing():
    s = game(3)
    assert_refused(s, ledger.pay, purse(0), purse(1), 21)
    assert_refused(s, ledger.pay, purse(0), purse(1), -1)
    assert_refused(s, ledger.pay, purse(0), bank_lot(0), 1)  # containers only
    assert_refused(s, ledger.build, 0, Piece.FACTORY, 21, R)
    s.supply.warehouses = 0
    assert_refused(s, ledger.build, 0, Piece.WAREHOUSE, 4)
    s.players[0].loans, s.supply.loan_cards = 2, C.LOAN_CARDS - 2
    assert_refused(s, ledger.borrow, 0, 1)
    s.players[1].cash = 9
    s.players[1].loans, s.supply.loan_cards = 1, C.LOAN_CARDS - 3
    assert_refused(s, ledger.repay, 1)


def test_capacity_counts_reserve_tokens_and_ship_space():
    s = game(3)
    board = s.players[0].board
    assert ledger.has_room(s, lot(Side.FACTORY, 0), board.factory_limit - 1)
    assert not ledger.has_room(s, lot(Side.FACTORY, 0), board.factory_limit)
    board.harbor_district.reserve_tokens = 1
    assert not ledger.has_room(s, lot(Side.HARBOR, 0), 1)
    assert ledger.has_room(s, ship(0), C.SHIP_CAPACITY)
    assert ledger.has_room(s, island(0), 1000)


def test_acceptance_and_funds_predicates():
    s = game(3)
    assert Piece.CONTAINER in ZONE_KINDS[ZoneKind.SHIP].accepts
    assert Piece.CONTAINER not in ZONE_KINDS[ZoneKind.PURSE].accepts
    assert Piece.CASH not in ZONE_KINDS[ZoneKind.BANK_LOT].accepts
    assert ledger.can_afford(s, purse(0), 20) and not ledger.can_afford(s, purse(0), 21)
    assert ledger.can_afford(s, SUPPLY, 10 ** 6)
    assert ledger.holds(s, SUPPLY, {R: 1}) and not ledger.holds(s, holding(0), {R: 1})
    assert ledger.is_opponent(s, 0, 2) and not ledger.is_opponent(s, 0, 0) and not ledger.is_opponent(s, 0, 3)


def test_transfer_moves_and_records():
    s = game(3)
    s.journal = []
    ledger.transfer(s, SUPPLY, ship(1), {R: 2})
    ledger.pay(s, purse(1), bank_cash(2), 3)
    assert s.players[1].ship.cargo == Counter({R: 2})
    assert s.players[1].cash == 17 and s.bank.cash_lots[2] == 6
    assert s.journal == [ContainersMoved(SUPPLY, ship(1), Bag.of({R: 2})), CashPaid(purse(1), bank_cash(2), 3)]


def test_apply_events_leaves_the_journal_off():
    s = game(3)
    events = apply_events(s, legal_moves(s)[0])
    assert events and s.journal is None
    assert s.clone().journal is None


def snapshot(state: GameState) -> dict:
    """Everything the ledger may change, keyed the way events address it."""
    containers, cash = {}, {}
    for zone in zones_of(state):
        rules = ZONE_KINDS[zone.kind]
        if rules.containers is not None:
            containers[zone] = +Counter(rules.containers(state, zone))
        if rules.cash is not None and zone != SUPPLY:
            cash[zone] = rules.cash.balance(state, zone)
    return {
        "containers": {z: c for z, c in containers.items() if c},
        "cash": {z: n for z, n in cash.items() if n},
        "loans": [p.loans for p in state.players],
        "loan_cards": state.supply.loan_cards,
        "reserve": {(p.index, side): p.board.district(side).reserve_tokens for p in state.players for side in Side},
        "factories": [list(p.board.factories) for p in state.players],
        "warehouses": [p.board.warehouses for p in state.players],
        "supply_pieces": (dict(state.supply.factories), state.supply.warehouses),
        "ships": [(p.ship.location, p.ship.harbor_owner) for p in state.players],
        "auctions": {(a.kind, a.lot): a.bidder for a in state.bank.auctions},
        "auction_tokens": state.bank.auction_tokens,
    }


def replay(before: dict, events) -> dict:
    after = {key: value for key, value in before.items()}
    containers = {z: Counter(c) for z, c in before["containers"].items()}
    cash = dict(before["cash"])
    after["loans"] = list(before["loans"])
    after["reserve"] = dict(before["reserve"])
    after["factories"] = [list(f) for f in before["factories"]]
    after["warehouses"] = list(before["warehouses"])
    factories, warehouses = dict(before["supply_pieces"][0]), before["supply_pieces"][1]
    after["ships"] = list(before["ships"])
    after["auctions"] = dict(before["auctions"])
    for event in events:
        if isinstance(event, ContainersMoved):
            moved = event.bag.counter()
            containers.setdefault(event.src, Counter()).subtract(moved)
            containers.setdefault(event.dst, Counter()).update(moved)
        elif isinstance(event, CashPaid):
            for zone, sign in ((event.payer, -1), (event.payee, 1)):
                if zone != SUPPLY:
                    cash[zone] = cash.get(zone, 0) + sign * event.amount
        elif isinstance(event, LoanChanged):
            after["loans"][event.player] = event.loans
            after["loan_cards"] -= event.change
        elif isinstance(event, StorageReserved):
            after["reserve"][event.owner, event.side] = event.tokens
        elif isinstance(event, Built):
            if event.piece is Piece.FACTORY:
                after["factories"][event.owner].append(event.color)
                factories[event.color] -= 1
            else:
                after["warehouses"][event.owner] += 1
                warehouses -= 1
        elif isinstance(event, ShipMoved):
            after["ships"][event.owner] = (event.dst.key, event.dst.owner)
        elif isinstance(event, AuctionOpened):
            after["auctions"][event.kind, event.lot] = event.bidder
            after["auction_tokens"] -= 1
        elif isinstance(event, AuctionOutbid):
            assert after["auctions"][event.kind, event.lot] == event.previous
            after["auctions"][event.kind, event.lot] = event.bidder
        elif isinstance(event, AuctionWon):
            assert after["auctions"].pop((event.kind, event.lot)) == event.winner
            after["auction_tokens"] += 1
    after["containers"] = {z: +c for z, c in containers.items() if +c}
    after["cash"] = {z: n for z, n in cash.items() if n}
    after["supply_pieces"] = (factories, warehouses)
    return after


def journaled_games():
    """(agents, players, seed): mixed heuristic/random games, which between them play every move type."""
    return [("mixed", 3, 2), ("random", 4, 1), ("random", 5, 2), ("heuristic", 4, 0)]


def make_agent(mix: str, seat: int, seed: int):
    if mix == "heuristic" or (mix == "mixed" and seat % 2 == 0):
        return HeuristicAgent(seed=seed * 10 + seat)
    return RandomAgent(seed * 10 + seat)


def play_journaled(mix: str, players: int, seed: int, on_move, max_turns: int = 300) -> None:
    state = setup_game(players, seed=seed)
    state.journal = []
    agents = [make_agent(mix, seat, seed) for seat in range(players)]
    while not state.game_over and state.turn <= max_turns:
        actor = state.pending.actor
        pricing = getattr(agents[actor], "pricing", SimplePricing())
        move = agents[actor].choose(observe(state, actor), legal_moves(state, pricing))
        on_move(state, move)


def test_events_of_every_move_type_match_the_state_diff():
    played: set[type] = set()

    def check(state: GameState, move: Move) -> None:
        before = snapshot(state)
        events = apply_events(state, move)
        assert replay(before, events) == snapshot(state), f"{move!r}: events {events}"
        played.add(type(move))

    for game_args in journaled_games():
        play_journaled(*game_args, check)
    assert played == set(Move.__args__)


def test_journal_does_not_change_play():
    moves = []
    play_journaled("mixed", 3, 2, lambda state, move: (moves.append(repr(move)), apply(state, move)),
                   max_turns=400)
    assert moves == trace_game("mixed", 3, 2, HeuristicParams(), "standard", 400)["moves"]


def visible_amounts(view_events, bidder: int) -> list:
    """Every event a view holds that would show how much `bidder` sealed."""
    return [e for e in view_events
            if isinstance(e, CashPaid) and delivery_bid(bidder) in (e.payer, e.payee)
            or isinstance(e, LoanChanged) and e.player == bidder]


def test_views_never_see_sealed_bid_amounts():
    streams = []
    for bid in (Bid(3), Bid(25, loans=1)):
        s = delivering_game()
        s.journal = []
        apply(s, bid)  # player 1, sealed
        streams.append((observe(s, 2).events, observe(s, 0).events, observe(s, 1).events))
        assert visible_amounts(observe(s, 2).events, 1) == []
        assert BidSealed(1, False) in observe(s, 2).events
        assert visible_amounts(observe(s, 1).events, 1)
        apply(s, Bid(1))  # player 2 closes the round
        assert isinstance(s.pending, ChooseDeliveryOutcome)
        revealed = [e for e in observe(s, 0).events if isinstance(e, BidsRevealed)]
        assert revealed == [BidsRevealed(((1, bid.amount, bid.loans), (2, 1, 0)), False)]
    (other_a, deliverer_a, own_a), (other_b, deliverer_b, own_b) = streams
    assert repr(other_a) == repr(other_b) and repr(deliverer_a) == repr(deliverer_b)
    assert own_a != own_b


def test_every_count_a_bid_changes_is_private_to_the_bidder():
    bids = []

    def check(state: GameState, move: Move) -> None:
        actor = state.pending.actor
        runoff = state.delivery is not None and state.delivery.runoff
        events = apply_events(state, move)
        if isinstance(move, Bid):
            bids.append(move)
            assert all(e.visible_to == actor for e in events if not isinstance(e, (BidSealed, BidsRevealed)))
            assert BidSealed(actor, runoff) in events
        for viewer in range(state.num_players):
            assert all(e.visible_to in (None, viewer) for e in observe(state, viewer).events)

    play_journaled("random", 4, 1, check)
    assert any(bid.loans for bid in bids) and any(bid.amount for bid in bids)


def test_invariants_check_every_zone():
    s = game(3)
    s.check_invariants()
    stock(s, s.players[0].board.factory_district.lots[1], R, 2)  # 1 factory stores 2, and one is already there
    with pytest.raises(AssertionError, match="over capacity"):
        s.check_invariants()
    s = game(3)
    s.bank.cash_lots[0] = -1
    with pytest.raises(AssertionError, match="negative cash"):
        s.check_invariants()
    s = game(3)
    s.island[1][R] += 1
    with pytest.raises(AssertionError, match="red"):
        s.check_invariants()
