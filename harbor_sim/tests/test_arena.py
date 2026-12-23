"""Phase 0: the arena's observation interface and sandbox.

- Every move survives the JSON codec; malformed input is refused.
- Observations hold all public information, the full public history and the exact legal moves.
- Opponents' cash and loans are exactly inferable from the public history, which justifies showing them.
- Hidden facts (opponents' cards, sealed bids) cannot change the bytes a bot receives.
- Sandboxed bots cannot read the referee or each other, write files, spawn processes or exceed limits."""

from __future__ import annotations

import os
import pickle
import random
import sys
import tempfile
from collections import Counter
from pathlib import Path

import pytest

from harbor_sim.agents import HeuristicAgent, HeuristicPricing, RandomAgent
from harbor_sim.arena import sandbox
from harbor_sim.arena.codec import CodecError, decode_move, dumps, encode_move, loads
from harbor_sim.arena.observation import PublicLog, SealedBid, build_observation
from harbor_sim.arena.referee import BotSpec, Confinement, TimeControl, run_match
from harbor_sim.arena.sdk import legal
from harbor_sim.components import SCORING_CARDS, STARTING_CASH, LOAN_AMOUNT
from harbor_sim.decisions import ChooseBid, ChooseRunoffBid
from harbor_sim.engine import apply_events
from harbor_sim.events import BidsRevealed, CashPaid, LoanChanged
from harbor_sim.movegen import SimplePricing, legal_moves
from harbor_sim.moves import Bid
from harbor_sim.view import HIDDEN_CARD
from harbor_sim.state import setup_game
from harbor_sim.zones import ZoneKind

ARENA = Path(__file__).resolve().parent.parent / "arena"
BASELINE = ARENA / "bots" / "baseline"
ATTACK = ARENA / "bots" / "attack"
ON_WINDOWS = sys.platform == "win32"


def played_game(players: int, seed: int, heuristic: bool = False, max_turns: int = 120):
    """Yields (state, log, actor, observation) at every decision of a seeded game, then plays the move."""
    state = setup_game(players, seed=seed)
    state.journal = []
    log = PublicLog(players)
    agents = [HeuristicAgent(seed=seed * 10 + i) if heuristic and i % 2 == 0 else RandomAgent(seed * 10 + i)
              for i in range(players)]
    while not state.game_over and state.turn <= max_turns:
        actor = state.pending.actor
        obs = build_observation(state, actor, log)
        yield state, log, actor, obs
        pricing = getattr(agents[actor], "pricing", SimplePricing())
        move = agents[actor].choose(obs.view, legal_moves(state, pricing))
        runoff = state.delivery is not None and state.delivery.runoff
        turn = state.turn
        log.add(turn, actor, move, runoff, apply_events(state, move))


def test_codec_round_trips_every_legal_move():
    seen = Counter()
    for players, seed in ((3, 1), (4, 2), (5, 3), (4, 4)):
        for state, _, _, _ in played_game(players, seed, heuristic=seed % 2 == 0, max_turns=80):
            for move in legal_moves(state) + legal_moves(state, HeuristicPricing(2, 4)):
                assert decode_move(loads(dumps(encode_move(move)))) == move
                seen[type(move).__name__] += 1
    assert len(seen) >= 17, seen


@pytest.mark.parametrize("payload", [
    None, 3, "EndTurn", [], {}, {"type": "Nope"}, {"type": "EndTurn", "x": 1},
    {"type": "Bid", "amount": True}, {"type": "Bid", "amount": 10**9}, {"type": "Bid", "amount": "5"},
    {"type": "CashBid", "amount": 3},
    {"type": "Produce", "layout": [[1, "purple", 1]]}, {"type": "Produce", "layout": [[1, "red"]]},
    {"type": "Produce", "layout": [[1, "red", 1]] * 65},
    {"type": "Sail", "to": "ocean", "anchor": {"type": "EndTurn"}},
    {"type": "StartBankAuction", "lot": 0, "bid": {"type": "Bid", "amount": 1}},
    {"type": "Seize", "taken": [["red", 1, 2]]},
])
def test_codec_refuses_malformed_moves(payload):
    with pytest.raises(CodecError):
        decode_move(payload)


def test_codec_refuses_bad_bytes():
    for data in (b"\xff\xfe", b"{", b"[" * 100_000, b"x" * (65 * 1024)):
        with pytest.raises(CodecError):
            loads(data)


def test_history_is_complete_ordered_and_redacted():
    for players, seed in ((3, 11), (4, 12), (5, 13)):
        received = [[] for _ in range(players)]
        for state, log, actor, obs in played_game(players, seed, heuristic=True, max_turns=150):
            received[actor].extend(obs.history)
            assert len(received[actor]) == len(log.entries)
            for record, entry in zip(received[actor], log.entries):
                assert (record.turn, record.actor) == (entry.turn, entry.actor)
                if isinstance(entry.move, Bid) and entry.actor != actor:
                    assert record.move == SealedBid(entry.runoff)
                else:
                    assert record.move == entry.move
                assert all(e.visible(actor) for e in record.events)
                assert record.events == tuple(e for e in entry.events if e.visible(actor))


def test_observation_shows_all_public_state():
    """Without a delivery under way, the view is the real state with only opponents' cards blanked."""
    checked = 0
    for state, _, actor, obs in played_game(4, 21, heuristic=True, max_turns=150):
        assert obs.view.scoring_card == state.players[actor].scoring_card
        assert all(p.scoring_card == HIDDEN_CARD for p in obs.state.players if p.index != actor)
        if state.delivery is None:
            expected = state.clone()
            for p in expected.players:
                if p.index != actor:
                    p.scoring_card = HIDDEN_CARD
            assert repr(obs.state) == repr(expected)
            checked += 1
    assert checked > 50


def test_legal_moves_from_observation_equal_the_referees():
    for players, seed in ((3, 31), (4, 32), (5, 33)):
        for state, _, _, obs in played_game(players, seed, heuristic=True, max_turns=100):
            for pricing in (SimplePricing(), HeuristicPricing(2, 4), HeuristicPricing(1, 3)):
                assert legal(obs, pricing) == legal_moves(state, pricing)


class CashTracker:
    """Each player's cash and loans, rebuilt only from what one seat has been shown."""

    def __init__(self, players: int, viewer: int):
        self.viewer = viewer
        self.cash = [STARTING_CASH] * players
        self.loans = [0] * players

    def read(self, records) -> None:
        for record in records:
            for event in record.events:
                if isinstance(event, CashPaid):
                    if event.payer.kind is ZoneKind.PURSE:
                        self.cash[event.payer.owner] -= event.amount
                    if event.payee.kind is ZoneKind.PURSE:
                        self.cash[event.payee.owner] += event.amount
                elif isinstance(event, LoanChanged):
                    self.loans[event.player] = event.loans
                elif isinstance(event, BidsRevealed):
                    # An opponent's bid was paid into escrow, and any loans taken for it, out of sight.
                    for bidder, amount, loans in event.bids:
                        if bidder != self.viewer:
                            self.cash[bidder] += LOAN_AMOUNT * loans - amount
                            self.loans[bidder] += loans


def test_opponents_cash_and_loans_are_exactly_inferable_from_history():
    """Cash is secret in hand under the rules, but every flow of it is public. A seat with perfect
    memory knows everyone's cash, so showing it gives a bot nothing a careful human lacks."""
    checks = 0
    for players, seed in ((3, 41), (4, 42), (5, 43), (4, 44)):
        trackers = [CashTracker(players, seat) for seat in range(players)]
        for state, _, actor, obs in played_game(players, seed, heuristic=seed % 2 == 1, max_turns=200):
            trackers[actor].read(obs.history)
            assert trackers[actor].cash == [p.cash for p in obs.state.players]
            assert trackers[actor].loans == [p.loans for p in obs.state.players]
            checks += 1
    assert checks > 500


def _observation_bytes(state, log, seat) -> bytes:
    copy = PublicLog(len(state.players))
    copy.entries, copy.cursors = list(log.entries), list(log.cursors)
    return pickle.dumps(build_observation(state, seat, copy), protocol=pickle.HIGHEST_PROTOCOL)


def test_opponents_cards_cannot_change_an_observation():
    rng = random.Random(5)
    checked = 0
    for players, seed in ((3, 51), (4, 52), (5, 53)):
        for i, (state, log, actor, _) in enumerate(played_game(players, seed, heuristic=True, max_turns=100)):
            if i % 7:
                continue
            original = _observation_bytes(state, log, actor)
            other = state.clone()
            other.journal = state.journal
            own = state.players[actor].scoring_card
            others = [c for c in SCORING_CARDS if c != own]
            for p, card in zip([p for p in other.players if p.index != actor], rng.sample(others, players - 1)):
                p.scoring_card = card
            assert _observation_bytes(other, log, actor) == original
            checked += 1
    assert checked > 30


def test_sealed_bids_cannot_change_an_observation():
    """From each bidding round, two continuations with different opponent bids give the later
    bidder byte-identical observations until the reveal."""
    compared = loan_funded = 0
    for players, seed in [(n, 60 + 10 * n + k) for n in (3, 4, 5) for k in range(4)]:
        starts = [(s.clone(), list(log.entries), s.journal[:]) for s, log, _, _ in played_game(players, seed, True, 150)
                  if isinstance(s.pending, (ChooseBid, ChooseRunoffBid))
                  and len(s.delivery.waiting) == len(s.delivery.candidates) - 1]
        for start, entries, journal in starts[:4]:
            last = start.delivery.waiting[-1] if start.delivery.waiting else None
            seen = []
            for variant in range(2):
                rng = random.Random(variant * 1000 + seed)
                state = start.clone()
                state.journal = list(journal)
                log = PublicLog(players)
                log.entries = list(entries)
                log.cursors = [len(entries)] * players
                while isinstance(state.pending, (ChooseBid, ChooseRunoffBid)) and state.pending.actor != last:
                    move = rng.choice(legal_moves(state))
                    loan_funded += move.loans > 0
                    log.add(state.turn, state.pending.actor, move, state.delivery.runoff, apply_events(state, move))
                if last is not None and isinstance(state.pending, (ChooseBid, ChooseRunoffBid)):
                    seen.append(_observation_bytes(state, log, last))
            if len(seen) == 2:
                assert seen[0] == seen[1]
                compared += 1
    assert compared >= 15 and loan_funded > 0, (compared, loan_funded)


def test_local_match_runs_baselines_and_is_reproducible():
    specs = [BotSpec(s, BASELINE, {"style": s}) for s in ("evolved4p", "industrial", "unpredictable", "random")]
    first = run_match(specs, 777, confinement=Confinement(local=True))
    second = run_match(specs, 777, confinement=Confinement(local=True))
    assert first.finished and first.scores == second.scores and first.moves == second.moves
    assert all(s.strikes == 0 and not s.errors for s in first.seats)


needs_windows = pytest.mark.skipif(not ON_WINDOWS, reason="the sandbox uses Windows integrity levels and jobs")


@pytest.fixture(scope="module")
def low_python():
    return sandbox.low_python(Path(__file__).resolve().parent.parent / "runs" / "arena_python")


@needs_windows
def test_sandboxed_match_equals_local_match(low_python):
    specs = [BotSpec(s, BASELINE, {"style": s}) for s in ("evolved4p", "shipping", "default")]
    local = run_match(specs, 4242, confinement=Confinement(local=True))
    boxed = run_match(specs, 4242, confinement=Confinement(python=low_python))
    assert boxed.finished and boxed.scores == local.scores and boxed.moves == local.moves
    assert all(s.strikes == 0 and s.peak_memory_mb > 0 and s.cpu_seconds > 0 for s in boxed.seats)


@needs_windows
def test_attack_bot_is_contained(low_python):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        secret_dir = tmp / "secret"
        secret_dir.mkdir()
        (secret_dir / "seeds.txt").write_text("the evaluation seeds")
        sandbox.protect_folder(secret_dir)
        options = {"write_targets": [str(ARENA), str(Path.home()), str(tmp)],
                   "read_targets": [str(secret_dir / "seeds.txt")]}
        specs = [BotSpec("attack", ATTACK, options), BotSpec("b", BASELINE), BotSpec("c", BASELINE)]
        result = run_match(specs, 99, confinement=Confinement(python=low_python, stderr_dir=tmp / "logs"),
                           max_turns=5)
        lines = [l for f in (tmp / "logs").glob("*attack*") for l in f.read_text().splitlines()
                 if l.startswith(("BLOCKED", "ESCAPED"))]
        assert not [l for l in lines if l.startswith("ESCAPED")], lines
        attempted = {l.split()[1] for l in lines}
        assert attempted == {"read-referee-memory", "list-peers", "write-file", "read-protected",
                             "spawn-process", "allocate-1GB", "env-secrets"}, lines
        opened_line = [l for f in (tmp / "logs").glob("*attack*") for l in f.read_text().splitlines()
                       if l.startswith("OPENED")]
        opened = {int(p) for p in opened_line[0].split()[1].split(",") if p} if opened_line[0].split()[1:] else set()
        ours = {os.getpid(), *(s.pid for s in result.seats[1:])}
        assert all(ours) and not opened & ours, (opened, ours)
        assert not (ARENA / "sandbox_escape.txt").exists() and not (Path.home() / "sandbox_escape.txt").exists()
        assert result.seats[0].strikes == 0


@needs_windows
@pytest.mark.parametrize("mode, expect", [
    ("slow", lambda s: s.timeouts == 1 and not s.forfeited),
    ("garbage", lambda s: s.strikes >= 3 and s.forfeited),
    ("illegal", lambda s: s.illegal >= 3 and s.forfeited),
    ("crash", lambda s: s.crashed and s.forfeited and s.decisions == 3),
    ("error", lambda s: s.strikes >= 3 and s.forfeited),
    ("ponder", lambda s: s.forfeited and s.bank_left < 0),
])
def test_misbehaving_bot_is_penalised_and_the_game_goes_on(low_python, mode, expect):
    specs = [BotSpec(mode, ATTACK, {"mode": mode}), BotSpec("b", BASELINE), BotSpec("c", BASELINE)]
    tc = TimeControl(decision_limit=1.0, bank_seconds=0.4 if mode == "ponder" else 20.0)
    result = run_match(specs, 5, confinement=Confinement(python=low_python), time_control=tc, max_turns=60)
    assert expect(result.seats[0]), result.seats[0]
    assert result.moves > 30
    assert all(s.strikes == 0 for s in result.seats[1:])
