"""How each move is made by hand: gesture patterns and controls, as data plus tiny builders.

A gesture moves a piece from one zone to another. A Pattern says which piece may go from
which kind of zone (and whose) to which. A MoveSpec names the patterns that make one kind of
move: `lead` patterns start it, `extra` patterns may join in, and `build(draft)` reads the
finished draft into a Move. Moves that are not spatial (ending the turn, loans, bids typed as
amounts) are made with CONTROLS, offered whenever `legal_moves` offers a matching move.

Nothing here judges legality: the draft checks only what the patterns say, and the engine's
`apply` has the final word."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, Callable, Optional

from .. import components as C
from ..containers import Bag, Lots
from ..engine.ledger import can_take_loans, is_opponent
from ..moves import (AcceptBid, Bid, BuildFactory, BuildWarehouse, BuyOut, CashBid, ContainerBid, EndTurn,
                     FactoryPurchase, HarborPurchase, LoadFromBank, Move, PlaceInBank, Produce, RaiseBankBid,
                     RepayLoan, Reprice, Reshelve, Sail, Seize, StartBankAuction, TakeLoan)
from ..state import GameState, Location, LotKind, Side
from ..view import PlayerView
from ..zones import SUPPLY, Piece, ZoneId, ZoneKind, purse

if TYPE_CHECKING:
    from .draft import Draft


class DraftError(ValueError):
    """The draft does not make a move (yet); the message says why."""


class Owner(str, Enum):
    """Whose zone an end of a gesture may be, seen from the player making the move."""
    ME = "yours"
    OPPONENT = "an opponent's"
    DOCKED = "the harbor where your ship is docked"
    VICTIM = "the player being seized from"
    NONE = "nobody's"
    ANY = "anyone's"


def owner_fits(role: Owner, state: GameState, me: int, decision, owner: Optional[int]) -> bool:
    match role:
        case Owner.ME:
            return owner == me
        case Owner.OPPONENT:
            return is_opponent(state, me, owner)
        case Owner.DOCKED:
            ship = state.players[me].ship
            return ship.location is Location.HARBOR and ship.harbor_owner == owner
        case Owner.VICTIM:
            return getattr(decision, "victim", None) == owner
        case Owner.NONE:
            return owner is None
    return True


@dataclass(frozen=True)
class End:
    """One end of a gesture: a zone kind, whose it is, and (optionally) which keys."""
    kind: ZoneKind
    owner: Owner = Owner.ME
    keys: Optional[frozenset] = None


# (state, me, source zone, count, first use of the pattern in the draft) -> (payee, amount)
Price = Callable[[GameState, int, ZoneId, int, bool], tuple[ZoneId, int]]


@dataclass(frozen=True, eq=False)
class Pattern:
    piece: Piece
    src: End
    dst: End
    price: Optional[Price] = None
    when: Optional[Callable[[GameState, int], bool]] = None  # checked on the draft's preview
    unmet: str = ""                                          # the reason when `when` fails
    once: bool = False                                       # at most one such piece moves per move


def _lot_price(state: GameState, me: int, src: ZoneId, n: int, first: bool) -> tuple[ZoneId, int]:
    return purse(src.owner), src.key * n


def _wage(state: GameState, me: int, src: ZoneId, n: int, first: bool) -> tuple[ZoneId, int]:
    return purse(state.right_of(me)), C.UNION_WAGE if first else 0


def _factory_cost(state: GameState, me: int, src: ZoneId, n: int, first: bool) -> tuple[ZoneId, int]:
    return SUPPLY, state.players[me].board.next_factory_cost or 0


def _warehouse_cost(state: GameState, me: int, src: ZoneId, n: int, first: bool) -> tuple[ZoneId, int]:
    return SUPPLY, state.players[me].board.next_warehouse_cost or 0


def _ship_at(location: Location) -> Callable[[GameState, int], bool]:
    return lambda state, me: state.players[me].ship.location is location


K = ZoneKind
CONTAINER = Piece.CONTAINER

PRODUCE = Pattern(CONTAINER, End(K.SUPPLY, Owner.NONE), End(K.FACTORY_LOT), price=_wage)
FACTORY_SHUFFLE = Pattern(CONTAINER, End(K.FACTORY_LOT), End(K.FACTORY_LOT))
HARBOR_SHUFFLE = Pattern(CONTAINER, End(K.HARBOR_LOT), End(K.HARBOR_LOT))
BUY_FROM_FACTORY = Pattern(CONTAINER, End(K.FACTORY_LOT, Owner.OPPONENT), End(K.HARBOR_LOT), price=_lot_price)
BUY_FROM_HARBOR = Pattern(CONTAINER, End(K.HARBOR_LOT, Owner.DOCKED), End(K.SHIP), price=_lot_price)
LOAD = Pattern(CONTAINER, End(K.BANK_HOLDING), End(K.SHIP), when=_ship_at(Location.BANK),
               unmet="your ship is not at the Off-Shore Bank")
SAIL_OUT = Pattern(Piece.SHIP, End(K.DOCK, Owner.ANY, frozenset({Location.HARBOR, Location.BANK,
                                                                 Location.CONTAINER_ISLAND})),
                   End(K.DOCK, Owner.NONE, frozenset({Location.OCEAN})), once=True)
SAIL_TO_HARBOR = Pattern(Piece.SHIP, End(K.DOCK, Owner.NONE, frozenset({Location.OCEAN})),
                         End(K.DOCK, Owner.OPPONENT, frozenset({Location.HARBOR})), once=True)
SAIL_TO_BANK = Pattern(Piece.SHIP, End(K.DOCK, Owner.NONE, frozenset({Location.OCEAN})),
                       End(K.DOCK, Owner.NONE, frozenset({Location.BANK})), once=True)
SAIL_TO_ISLAND = Pattern(Piece.SHIP, End(K.DOCK, Owner.NONE, frozenset({Location.OCEAN})),
                         End(K.DOCK, Owner.NONE, frozenset({Location.CONTAINER_ISLAND})), once=True,
                         when=lambda state, me: sum(state.players[me].ship.cargo.values()) > 0,
                         unmet="your ship has nothing to deliver")
BUILD_FACTORY = Pattern(Piece.FACTORY, End(K.SUPPLY, Owner.NONE), End(K.FACTORY_TRACK), price=_factory_cost,
                        once=True)
BUILD_WAREHOUSE = Pattern(Piece.WAREHOUSE, End(K.SUPPLY, Owner.NONE), End(K.WAREHOUSE_TRACK),
                          price=_warehouse_cost, once=True)
BID_FROM_FACTORY = Pattern(CONTAINER, End(K.FACTORY_LOT), End(K.BANK_BID, keys=frozenset({Side.FACTORY})))
BID_FROM_HARBOR = Pattern(CONTAINER, End(K.HARBOR_LOT), End(K.BANK_BID, keys=frozenset({Side.HARBOR})))
HAND_TO_FACTORY = Pattern(CONTAINER, End(K.IN_HAND), End(K.FACTORY_LOT))
HAND_TO_HARBOR = Pattern(CONTAINER, End(K.IN_HAND), End(K.HARBOR_LOT))
HAND_TO_BANK = Pattern(CONTAINER, End(K.IN_HAND), End(K.BANK_LOT, Owner.NONE))
SEIZE = tuple(Pattern(CONTAINER, End(kind, Owner.VICTIM), End(K.BANK_LOT, Owner.NONE))
              for kind in (K.ISLAND, K.SHIP, K.BANK_HOLDING, K.HARBOR_LOT, K.FACTORY_LOT))


def layout(draft: Draft, side: Side) -> Lots:
    """The district as the draft leaves it."""
    return Lots.of(draft.preview.players[draft.me].board.district(side).lots)


def lots_from(draft: Draft, kind: ZoneKind) -> Lots:
    """Containers the draft took from priced lots of `kind`, at those lots' prices."""
    taken: dict[int, Counter] = {}
    for g in draft.gestures:
        if g.src.kind is kind and g.token.piece is CONTAINER and g.dst.kind is not kind:
            taken.setdefault(g.src.key, Counter())[g.token.color] += g.count
    return Lots.of(taken)


def bag_from(draft: Draft, kind: ZoneKind) -> Bag:
    taken: Counter = Counter()
    for g in draft.gestures:
        if g.src.kind is kind:
            taken[g.token.color] += g.count
    return Bag.of(taken)


def dealt(draft: Draft, item: Callable) -> tuple:
    """The order that deals the dropped containers onto the open Bank lots, one lot after
    another starting with the lowest, as the Bank pays out; `item(gesture)` is one entry."""
    lots = draft.view.state.bank.open_lots(LotKind.CONTAINER)
    per_lot: dict[int, list] = {lot: [] for lot in lots}
    for g in draft.gestures:
        if g.dst.key not in per_lot:
            raise DraftError(f"Bank lot {g.dst.key + 1} is under auction; use the open lots")
        per_lot[g.dst.key].extend([item(g)] * g.count)
    n = sum(len(items) for items in per_lot.values())
    if any(len(per_lot[lot]) != len(range(i, n, len(lots))) for i, lot in enumerate(lots)):
        raise DraftError("deal the containers evenly over the open Bank lots, the lowest lots first")
    return tuple(per_lot[lots[k % len(lots)]][k // len(lots)] for k in range(n))


def _sail(draft: Draft) -> Sail:
    ship = next(g for g in draft.gestures if g.token.piece is Piece.SHIP)
    if draft.gestures[0] is not ship:
        raise DraftError("sail first, then buy or load at the dock")
    bought, loaded = lots_from(draft, K.HARBOR_LOT), bag_from(draft, K.BANK_HOLDING)
    anchor = HarborPurchase(bought) if bought.items else LoadFromBank(loaded) if loaded.items else None
    return Sail(ship.dst.key, ship.dst.owner, anchor)


def _factory_purchase(draft: Draft) -> FactoryPurchase:
    sellers = {g.src.owner for g in draft.gestures if g.src.kind is K.FACTORY_LOT}
    if len(sellers) > 1:
        raise DraftError("buy from one factory at a time")
    return FactoryPurchase(sellers.pop(), lots_from(draft, K.FACTORY_LOT), layout(draft, Side.HARBOR))


def _bank_move(draft: Draft, kind: LotKind, bid) -> Move:
    """Outbids the auction on that kind of lot if there is one, else opens the chosen lot."""
    chosen = draft.values.get("bank_lot")
    if chosen is not None and chosen[0] != kind:
        raise DraftError(f"that bid needs a {kind.value} lot, not a {chosen[0].value} lot")
    if draft.view.state.bank.auction_on(kind) is not None:
        return RaiseBankBid(bid)
    if chosen is None:
        raise DraftError(f"choose which {kind.value} lot to open")
    return StartBankAuction(chosen[1], bid)


def _seized(g) -> tuple:
    priced = g.src.kind in (K.FACTORY_LOT, K.HARBOR_LOT)
    return g.token.color, g.src.key if priced else None


def _is(*types: type, where: Callable[[Any], bool] = lambda move: True) -> Callable[[Move], bool]:
    return lambda move: isinstance(move, types) and where(move)


def _container_bid(move) -> bool:
    return isinstance(move.bid, ContainerBid)


def _cash_bid(move) -> bool:
    return isinstance(move.bid, CashBid)


@dataclass(frozen=True)
class MoveSpec:
    name: str
    move_types: tuple[type, ...]
    build: Callable[[Draft], Move]
    lead: tuple[Pattern, ...] = ()
    extra: tuple[Pattern, ...] = ()
    lead_controls: tuple[str, ...] = ()
    controls: tuple[str, ...] = ()           # every control it reads, lead controls included
    offers: Optional[Callable[[Move], bool]] = None  # which offered moves make it available

    @property
    def patterns(self) -> tuple[Pattern, ...]:
        return self.lead + self.extra

    def available(self, move: Move) -> bool:
        return (self.offers or _is(*self.move_types))(move)


def _control_spec(name: str, label: str, move_type: type, build: Callable[[Draft], Move],
                  controls: tuple[str, ...] = ()) -> MoveSpec:
    return MoveSpec(label, (move_type,), build, lead_controls=(name,), controls=(name, *controls))


SPECS: tuple[MoveSpec, ...] = (
    MoveSpec("Build a factory", (BuildFactory,), lambda d: BuildFactory(d.gestures[0].token.color),
             lead=(BUILD_FACTORY,)),
    MoveSpec("Build a warehouse", (BuildWarehouse,), lambda d: BuildWarehouse(), lead=(BUILD_WAREHOUSE,)),
    MoveSpec("Produce", (Produce,), lambda d: Produce(layout(d, Side.FACTORY)), lead=(PRODUCE,),
             extra=(FACTORY_SHUFFLE,), lead_controls=("produce",), controls=("produce",)),
    MoveSpec("Buy from a factory", (FactoryPurchase,),
             _factory_purchase, lead=(BUY_FROM_FACTORY,), extra=(HARBOR_SHUFFLE,)),
    MoveSpec("Buy from a harbor", (HarborPurchase,), lambda d: HarborPurchase(lots_from(d, K.HARBOR_LOT)),
             lead=(BUY_FROM_HARBOR,)),
    MoveSpec("Load from the Bank", (LoadFromBank,), lambda d: LoadFromBank(bag_from(d, K.BANK_HOLDING)),
             lead=(LOAD,)),
    MoveSpec("Sail", (Sail,), _sail, lead=(SAIL_OUT, SAIL_TO_HARBOR, SAIL_TO_BANK, SAIL_TO_ISLAND),
             extra=(BUY_FROM_HARBOR, LOAD)),
    MoveSpec("Reprice the factory store", (Reprice,), lambda d: Reprice(Side.FACTORY, layout(d, Side.FACTORY)),
             lead=(FACTORY_SHUFFLE,), offers=_is(Reprice, where=lambda m: m.side is Side.FACTORY)),
    MoveSpec("Reprice the harbor store", (Reprice,), lambda d: Reprice(Side.HARBOR, layout(d, Side.HARBOR)),
             lead=(HARBOR_SHUFFLE,), offers=_is(Reprice, where=lambda m: m.side is Side.HARBOR)),
    MoveSpec("Bid containers at the Bank", (StartBankAuction, RaiseBankBid),
             lambda d: _bank_move(d, LotKind.CASH, ContainerBid(lots_from(d, K.FACTORY_LOT),
                                                                lots_from(d, K.HARBOR_LOT))),
             lead=(BID_FROM_FACTORY, BID_FROM_HARBOR), controls=("bank_lot",),
             offers=_is(StartBankAuction, RaiseBankBid, where=_container_bid)),
    MoveSpec("Bid cash at the Bank", (StartBankAuction, RaiseBankBid),
             lambda d: _bank_move(d, LotKind.CONTAINER, CashBid(d.values["bank_cash_bid"])),
             lead_controls=("bank_cash_bid",), controls=("bank_cash_bid", "bank_lot"),
             offers=_is(StartBankAuction, RaiseBankBid, where=_cash_bid)),
    _control_spec("take_loan", "Take a loan", TakeLoan, lambda d: TakeLoan()),
    _control_spec("repay_loan", "Repay a loan", RepayLoan, lambda d: RepayLoan()),
    _control_spec("end_turn", "End the turn", EndTurn, lambda d: EndTurn()),
    _control_spec("bid", "Sealed delivery bid", Bid, lambda d: Bid(d.values["bid"], d.values.get("bid_loans", 0)),
                  controls=("bid_loans",)),
    _control_spec("accept", "Accept a bid", AcceptBid, lambda d: AcceptBid(d.values["accept"])),
    _control_spec("buy_out", "Buy the cargo out", BuyOut, lambda d: BuyOut(d.values["buy_out"])),
    MoveSpec("Reshelve", (Reshelve,), lambda d: Reshelve(layout(d, Side.FACTORY), layout(d, Side.HARBOR)),
             lead=(HAND_TO_FACTORY, HAND_TO_HARBOR), extra=(FACTORY_SHUFFLE, HARBOR_SHUFFLE)),
    MoveSpec("Place in the Bank", (PlaceInBank,), lambda d: PlaceInBank(dealt(d, lambda g: g.token.color)),
             lead=(HAND_TO_BANK,)),
    MoveSpec("Seize", (Seize,), lambda d: Seize(dealt(d, _seized)), lead=SEIZE),
)


class ControlKind(str, Enum):
    BUTTON = "button"   # one press; its value is fixed by the offered move
    CHOICE = "choice"   # pick one of the offered values
    AMOUNT = "amount"   # a whole number within bounds


def _offered(types: tuple[type, ...], value: Callable[[Any], Any],
             where: Callable[[Any], bool] = lambda move: True) -> Callable[[Move, PlayerView], Any]:
    return lambda move, view: value(move) if isinstance(move, types) and where(move) else None


def _produces_nothing(move: Move, view: PlayerView) -> Optional[bool]:
    stored = view.me.board.factory_district.contents()
    return True if isinstance(move, Produce) and +move.layout.counter() == stored else None


def _loans_open(view: PlayerView) -> int:
    return max(k for k in range(C.MAX_LOANS + 1) if can_take_loans(view.state, view.viewer, k))


@dataclass(frozen=True)
class Control:
    label: str
    kind: ControlKind
    offered: Callable[[Move, PlayerView], Any]  # the value an offered move gives, or None
    plays: bool = False                          # setting it plays the move at once
    bounds: Optional[Callable[[PlayerView, list], tuple[int, int]]] = None  # for AMOUNT
    spends: bool = False                         # the amount is cash the player pays


CONTROLS: dict[str, Control] = {
    "end_turn": Control("End turn", ControlKind.BUTTON, _offered((EndTurn,), lambda m: True), plays=True),
    "take_loan": Control(f"Take a ${C.LOAN_AMOUNT} loan", ControlKind.BUTTON, _offered((TakeLoan,), lambda m: True),
                         plays=True),
    "repay_loan": Control(f"Repay a loan (${C.LOAN_AMOUNT})", ControlKind.BUTTON,
                          _offered((RepayLoan,), lambda m: True), plays=True),
    "produce": Control("Produce (no room for new containers)", ControlKind.BUTTON, _produces_nothing, plays=True),
    "bank_lot": Control("Bank lot to open", ControlKind.CHOICE,
                        _offered((StartBankAuction,), lambda m: (m.bid.kind, m.lot))),
    "bank_cash_bid": Control("Cash bid at the Bank", ControlKind.AMOUNT,
                             _offered((StartBankAuction, RaiseBankBid), lambda m: m.bid.amount, where=_cash_bid),
                             bounds=lambda view, offered: (min(offered), view.me.cash), spends=True),
    "bid": Control("Sealed bid", ControlKind.AMOUNT, _offered((Bid,), lambda m: m.amount),
                   bounds=lambda view, offered: (0, view.me.cash + C.LOAN_AMOUNT * _loans_open(view)), spends=True),
    "bid_loans": Control("Loans to take for the bid", ControlKind.AMOUNT, _offered((Bid,), lambda m: m.loans),
                         bounds=lambda view, offered: (0, _loans_open(view))),
    "accept": Control("Accept the bid of", ControlKind.CHOICE, _offered((AcceptBid,), lambda m: m.winner), plays=True),
    "buy_out": Control("Buy the cargo out", ControlKind.BUTTON, _offered((BuyOut,), lambda m: m.loans), plays=True),
}
