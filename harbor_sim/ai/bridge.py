"""Builds and loads the native library, and converts states and moves between it and the Python engine."""

from __future__ import annotations

import ctypes as ct
import hashlib
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

from .. import components as C
from ..containers import Bag, Lots
from ..decisions import (ChooseAction, ChooseBankPlacement, ChooseBid, ChooseDeliveryOutcome,
                         ChooseReshelving, ChooseRunoffBid, ChooseSeizure)
from ..moves import (AcceptBid, Bid, BuildFactory, BuildWarehouse, BuyOut, CashBid, ContainerBid, EndTurn,
                     FactoryPurchase, HarborPurchase, LoadFromBank, Move, PlaceInBank, Produce, RaiseBankBid,
                     RepayLoan, Reprice, Reshelve, Sail, Seize, StartBankAuction, TakeLoan)
from ..state import GameState, Location, LotKind, Side, Stage, setup_game

NATIVE = Path(__file__).resolve().parent / "native"
COLORS = C.COLORS
INDEX = {color: i for i, color in enumerate(COLORS)}
FP, HP = C.FACTORY_LOT_PRICES, C.HARBOR_LOT_PRICES
u8, i8, i16, u16 = ct.c_uint8, ct.c_int8, ct.c_int16, ct.c_uint16
Five = u8 * 5


class _Packed(ct.Structure):
    """A C struct without padding."""
    _pack_ = 1
    _layout_ = "ms"


class PlayerS(_Packed):
    """PlayerS in native/engine.hpp, field by field."""
    _fields_ = [("cash", i16), *((n, u8) for n in ("loans", "card", "fac", "nfac", "wh", "fres", "hres", "loc")),
                ("harb", i8), ("fd", Five * 4), ("hd", Five * 5), ("cargo", Five), ("island", Five), ("hold", Five)]


class NState(_Packed):
    """State in native/engine.hpp, field by field."""
    _fields_ = [("p", PlayerS * 5), ("cashLot", i16 * 3), ("bids", i16 * 5), ("sealedAmt", i16 * 5), ("turn", u16),
                *((n, u8) for n in ("n", "cur", "over", "stage", "used", "produced", "called", "wonAuction", "ended")),
                ("supply", Five), ("supFac", Five), ("supWh", u8), ("loanCards", u8), ("total", u8),
                ("conLot", Five * 3), ("tokens", u8), ("aOn", u8 * 2), ("aLot", u8 * 2), ("aWho", u8 * 2),
                ("aCash", i16), ("aF", Five), ("aH", Five),
                *((n, u8) for n in ("dOn", "deliverer", "runoff", "cands", "nWait")), ("wait", Five), ("sealed", u8),
                ("sealedLoans", Five), *((n, u8) for n in ("pend", "actor", "victim", "count")),
                ("bagF", Five), ("bagH", Five)]


class NMove(_Packed):
    """Move in native/engine.hpp, field by field."""
    _fields_ = [("type", u8), ("a", i8), ("b", i8), ("c", i8), ("amt", i16), ("loans", u8), ("bag", Five),
                ("g1", Five * 5), ("g2", Five * 5)]


PEND = {type(None): 0, ChooseAction: 1, ChooseBid: 2, ChooseRunoffBid: 3, ChooseDeliveryOutcome: 4,
        ChooseReshelving: 5, ChooseBankPlacement: 6, ChooseSeizure: 7}
LOC = {Location.OCEAN: 0, Location.CONTAINER_ISLAND: 1, Location.BANK: 2, Location.HARBOR: 3}
LOC_BACK = {v: k for k, v in LOC.items()}
STAGE = {Stage.INTEREST: 0, Stage.AUCTION: 1, Stage.ACTIONS: 2}
(BUILD_F, BUILD_W, PRODUCE, FBUY, HBUY, LOAD, SAIL, REPRICE, START, RAISE, LOAN, REPAY, END, BID, ACCEPT, BUYOUT,
 RESHELVE, PLACE, SEIZE) = range(19)


def _fill(target, counter) -> None:
    for color, n in counter.items():
        target[INDEX[color]] = n


def opening_state(state: GameState, first_player: int) -> NState:
    """The position before the first move, rebuilt from what every seat can see during the first round
    (no container lot can have been taken yet)."""
    now, start = to_native(state), to_native(setup_game(state.num_players, state.length, 0, first_player))
    start.conLot = now.conLot
    for c, color in enumerate(COLORS):
        owners = [i for i, p in enumerate(state.players) if p.board.factories[0] is color]
        start.supFac[c] = C.FACTORIES_PER_COLOR[state.num_players] - len(owners)
        start.supply[c] = start.total - len(owners) - sum(lot[c] for lot in now.conLot)
        for i in range(state.num_players):
            start.p[i].fd[FP.index(C.STARTING_CONTAINER_LOT)][c] = i in owners
            start.p[i].fac = start.p[i].fac & ~(1 << c) | (i in owners) << c
    for q, seen in zip(start.p, now.p):
        q.card = seen.card
    return start


def to_native(state: GameState) -> NState:
    s = NState()
    s.n, s.cur, s.over, s.turn = state.num_players, state.current, state.game_over, state.turn
    t = state.turn_state
    s.stage, s.used, s.produced, s.called = STAGE[t.stage], t.actions_used, t.produced, t.called_bank
    s.wonAuction, s.ended = t.won_bank_auction, t.ended
    for q, player in zip(s.p, state.players):
        q.cash, q.loans = player.cash, player.loans
        q.card = C.SCORING_CARDS.index(player.scoring_card) if player.scoring_card else 0
        board = player.board
        q.fac, q.nfac, q.wh = sum(1 << INDEX[c] for c in board.factories), len(board.factories), board.warehouses
        for i, lot in enumerate(board.factory_district.lots.values()):
            _fill(q.fd[i], lot)
        for i, lot in enumerate(board.harbor_district.lots.values()):
            _fill(q.hd[i], lot)
        q.fres, q.hres = board.factory_district.reserve_tokens, board.harbor_district.reserve_tokens
        q.loc = LOC[player.ship.location]
        q.harb = -1 if player.ship.harbor_owner is None else player.ship.harbor_owner
        _fill(q.cargo, player.ship.cargo)
        _fill(q.island, state.island[player.index])
        _fill(q.hold, state.bank.holding[player.index])
    supply, bank = state.supply, state.bank
    _fill(s.supply, supply.containers)
    _fill(s.supFac, supply.factories)
    s.supWh, s.loanCards, s.total = supply.warehouses, supply.loan_cards, state.container_total[COLORS[0]]
    for i in range(C.BANK_LOT_COUNT):
        s.cashLot[i] = bank.cash_lots[i]
        _fill(s.conLot[i], bank.container_lots[i])
    s.tokens = bank.auction_tokens
    for auction in bank.auctions:
        k = 0 if auction.kind is LotKind.CONTAINER else 1
        s.aOn[k], s.aLot[k], s.aWho[k] = 1, auction.lot, auction.bidder
        if k == 0:
            s.aCash = auction.cash_bid
        else:
            _fill(s.aF, auction.factory_bid)
            _fill(s.aH, auction.harbor_bid)
    d = state.delivery
    if d is not None:
        s.dOn, s.deliverer, s.runoff = 1, d.deliverer, d.runoff
        s.cands, s.nWait = sum(1 << i for i in d.candidates), len(d.waiting)
        for i, seat in enumerate(d.waiting):
            s.wait[i] = seat
        for seat, amount in d.bids.items():
            s.bids[seat] = amount
        for seat, bid in d.sealed.items():
            s.sealed |= 1 << seat
            s.sealedAmt[seat], s.sealedLoans[seat] = bid.amount, bid.loans
    ask = state.pending
    s.pend = PEND[type(ask)]
    if ask is not None:
        s.actor = ask.actor
    if isinstance(ask, ChooseReshelving):
        _fill(s.bagF, dict(ask.factory.items))
        _fill(s.bagH, dict(ask.harbor.items))
    elif isinstance(ask, ChooseBankPlacement):
        _fill(s.bagF, dict(ask.containers.items))
    elif isinstance(ask, ChooseSeizure):
        s.victim, s.count = ask.victim, ask.count
    return s


def _grid(target, lots: Lots, prices) -> None:
    for price, color, n in lots.items:
        target[prices.index(price)][INDEX[color]] = n


def _lots(grid, prices) -> Lots:
    return Lots(tuple(sorted((price, COLORS[c], grid[i][c]) for i, price in enumerate(prices)
                             for c in range(5) if grid[i][c])))


def _bag(row) -> Bag:
    return Bag.of({COLORS[c]: row[c] for c in range(5) if row[c]})


def move_to_native(move: Move) -> NMove:
    m = NMove()
    if isinstance(move, BuildFactory):
        m.type, m.a = BUILD_F, INDEX[move.color]
    elif isinstance(move, BuildWarehouse):
        m.type = BUILD_W
    elif isinstance(move, Produce):
        m.type = PRODUCE
        _grid(m.g1, move.layout, FP)
    elif isinstance(move, FactoryPurchase):
        m.type, m.a = FBUY, move.seller
        _grid(m.g1, move.bought, FP)
        _grid(m.g2, move.harbor, HP)
    elif isinstance(move, HarborPurchase):
        m.type = HBUY
        _grid(m.g1, move.bought, HP)
    elif isinstance(move, LoadFromBank):
        m.type = LOAD
        _fill(m.bag, dict(move.containers.items))
    elif isinstance(move, Sail):
        m.type, m.a, m.b = SAIL, LOC[move.to], -1 if move.owner is None else move.owner
        if isinstance(move.anchor, HarborPurchase):
            m.c = 1
            _grid(m.g1, move.anchor.bought, HP)
        elif isinstance(move.anchor, LoadFromBank):
            m.c = 2
            _fill(m.bag, dict(move.anchor.containers.items))
    elif isinstance(move, Reprice):
        m.type, m.a = REPRICE, 0 if move.side is Side.FACTORY else 1
        _grid(m.g1, move.layout, HP if m.a else FP)
    elif isinstance(move, (StartBankAuction, RaiseBankBid)):
        m.type = START if isinstance(move, StartBankAuction) else RAISE
        m.a = move.lot if m.type == START else 0
        if isinstance(move.bid, CashBid):
            m.amt = move.bid.amount
        else:
            m.c = 1
            _grid(m.g1, move.bid.factory, FP)
            _grid(m.g2, move.bid.harbor, HP)
    elif isinstance(move, TakeLoan):
        m.type = LOAN
    elif isinstance(move, RepayLoan):
        m.type = REPAY
    elif isinstance(move, EndTurn):
        m.type = END
    elif isinstance(move, Bid):
        m.type, m.amt, m.loans = BID, move.amount, move.loans
    elif isinstance(move, AcceptBid):
        m.type, m.a = ACCEPT, move.winner
    elif isinstance(move, BuyOut):
        m.type, m.loans = BUYOUT, move.loans
    elif isinstance(move, Reshelve):
        m.type = RESHELVE
        _grid(m.g1, move.factory, FP)
        _grid(m.g2, move.harbor, HP)
    elif isinstance(move, PlaceInBank):
        m.type, m.amt = PLACE, len(move.order)
        for k, color in enumerate(move.order):
            m.g1[k // 5][k % 5] = INDEX[color]
    elif isinstance(move, Seize):
        m.type, m.amt = SEIZE, len(move.taken)
        for k, (color, price) in enumerate(move.taken):
            m.g1[2 * k // 5][2 * k % 5] = INDEX[color]
            m.g1[(2 * k + 1) // 5][(2 * k + 1) % 5] = price or 0
    else:
        raise TypeError(f"no native form for {move!r}")
    return m


def move_from_native(m: NMove) -> Move:
    t = m.type
    if t == BUILD_F:
        return BuildFactory(COLORS[m.a])
    if t == PRODUCE:
        return Produce(_lots(m.g1, FP))
    if t == FBUY:
        return FactoryPurchase(m.a, _lots(m.g1, FP), _lots(m.g2, HP))
    if t == HBUY:
        return HarborPurchase(_lots(m.g1, HP))
    if t == LOAD:
        return LoadFromBank(_bag(m.bag))
    if t == SAIL:
        anchor = {0: None, 1: HarborPurchase(_lots(m.g1, HP)), 2: LoadFromBank(_bag(m.bag))}[m.c]
        return Sail(LOC_BACK[m.a], m.b if m.a == LOC[Location.HARBOR] else None, anchor)
    if t == REPRICE:
        return Reprice(Side.HARBOR if m.a else Side.FACTORY, _lots(m.g1, HP if m.a else FP))
    if t in (START, RAISE):
        bid = ContainerBid(_lots(m.g1, FP), _lots(m.g2, HP)) if m.c else CashBid(m.amt)
        return StartBankAuction(m.a, bid) if t == START else RaiseBankBid(bid)
    if t == BID:
        return Bid(m.amt, m.loans)
    if t == ACCEPT:
        return AcceptBid(m.a)
    if t == BUYOUT:
        return BuyOut(m.loans)
    if t == RESHELVE:
        return Reshelve(_lots(m.g1, FP), _lots(m.g2, HP))
    flat = [m.g1[k // 5][k % 5] for k in range(25)]
    if t == PLACE:
        return PlaceInBank(tuple(COLORS[c] for c in flat[:m.amt]))
    if t == SEIZE:
        return Seize(tuple((COLORS[flat[2 * k]], flat[2 * k + 1] or None) for k in range(m.amt)))
    return {BUILD_W: BuildWarehouse, LOAN: TakeLoan, REPAY: RepayLoan, END: EndTurn}[t]()


# GCC on Windows may not align the stack for AVX (GCC bug 54412), so ask for unaligned vector moves.
FLAGS = ["-std=c++17", "-O3", "-march=haswell", "-fno-math-errno", "-Wa,-muse-unaligned-vector-move", "-shared", "-static", "-s"]


def library() -> Path:
    """Where the library for the current sources belongs, whether it is there or not. Its name carries a
    digest of the sources, since Windows cannot replace a library that some process has loaded."""
    sources = sorted([*NATIVE.glob("*.hpp"), *NATIVE.glob("*.cpp")])
    text = b"".join(p.read_bytes().replace(b"\r\n", b"\n") for p in sources)
    return NATIVE / f"house-{hashlib.sha256(text + ' '.join(FLAGS).encode()).hexdigest()[:12]}.dll"


def build() -> Path:
    """The library for the current sources, compiled if it isn't there yet."""
    target = library()
    if not target.exists():
        if shutil.which("g++") is None:
            raise FileNotFoundError("it needs the C++ compiler g++")
        fresh = NATIVE / f"building-{os.getpid()}.tmp"
        compiled = subprocess.run(["g++", *FLAGS, "-o", str(fresh), str(NATIVE / "api.cpp")],
                                  capture_output=True, text=True, errors="replace")
        if compiled.returncode:
            fresh.unlink(missing_ok=True)
            print(compiled.stderr, file=sys.stderr)
            raise RuntimeError("g++ could not compile it")
        try:
            os.replace(fresh, target)
        except OSError:  # if another process was faster and has loaded its library, that one will do
            if not target.exists():
                raise
        _remove_leftovers(target, fresh)
    return target


def _remove_leftovers(current: Path, own: Path) -> None:
    """Older libraries, our own file if it was not needed, and halves left behind when a window closed while compiling."""
    for old in [*NATIVE.glob("house-*.dll"), *NATIVE.glob("building-*.tmp")]:
        try:
            compiling = old.suffix == ".tmp" and old != own and time.time() - old.stat().st_mtime < 600
            if old != current and not compiling:
                old.unlink()
        except OSError:  # still in use, or already gone
            pass


_library = None
_loading = threading.Lock()


def load():
    """The native library, built first if need be (the arena's sandbox cannot build, so build beforehand)."""
    global _library
    with _loading:
        if _library is None:
            lib = ct.CDLL(str(build()))
            assert lib.house_state_size() == ct.sizeof(NState) and lib.house_move_size() == ct.sizeof(NMove)
            table = (u8 * 25)(*(INDEX[c] for card in C.SCORING_CARDS for c in card))
            lib.house_init(table)
            lib.house_judge.restype = ct.c_double
            _library = lib
    return _library


def net_path(players: int) -> Path:
    return NATIVE.parent / f"value_{players}.npz"


_installed: dict = {}


def install(players: int, path: Path | str | None = None, slot: int = 0) -> bool:
    """Loads a trained network into the native library, unless it is there already: someone may be using it."""
    path = Path(path or net_path(players))
    if not path.exists():
        return False
    version = path, path.stat().st_mtime_ns
    if _installed.get((slot, players)) == version:
        return True
    z = np.load(path)
    # house_net_set reads weights input by input, torch stores them output by output.
    parts = [z["w1"].T, z["b1"], z["w2"].T, z["b2"], z["w3"].T, z["b3"]]
    flat = np.concatenate([np.ascontiguousarray(p, dtype=np.float32).ravel() for p in parts])
    load().house_net_set(slot, players, len(z["b1"]), len(z["b2"]), flat.ctypes.data_as(ct.c_void_p))
    _installed[slot, players] = version
    return True
