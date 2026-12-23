"""Guided actions: each action on the player-aid card, and each answer to another decision, is
an ActionFlow declared as data, a list of steps of three kinds:

- `Auto`: the flow does it and shows it in the preview (Produce pays the wage and makes the
  forced containers into a "new containers" tray; bought containers go to the harbor tray).
- `Choose(field)`: one pick. The options come from the moves `legal_moves` offers (each
  offered move carries one value, `value(move, run)`), or from the engine's rule where a
  shortlist would be too narrow (bid amounts). A step with a single option fills itself in.
  Some choices can also be made by dragging a piece (`drag` patterns; `picks` reads the drop).
- `Place`: move containers by hand, only as the step's patterns allow (from the flow's tray
  onto price lots, from a seller's lots into the tray, from your lots onto a Bank bid...).
  "Done" finishes it; `fill` places anything left in the tray at default prices.

`FlowRun` runs one flow for one player's view. When every step is done, `compose()` builds
the Move and `check()` plays it with `step` on a scratch copy; the session then applies it."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any, Callable, Iterable, Optional, Sequence, Union

from .. import components as C
from ..containers import Bag
from ..decisions import ChooseBankPlacement, ChooseReshelving
from ..engine import IllegalMove, ledger, step as play_on_copy
from ..engine.delivery import top_bid
from ..engine.ledger import can_take_loans
from ..movegen import SimplePricing, legal_moves
from ..moves import (AcceptBid, Bid, BuildFactory, BuildWarehouse, BuyOut, CashBid, ContainerBid, FactoryPurchase,
                     HarborPurchase, LoadFromBank, Move, PlaceInBank, Produce, RaiseBankBid, Reprice, Reshelve, Sail,
                     Seize, StartBankAuction)
from ..state import Location, LotKind, Side
from ..view import PlayerView
from ..zones import SUPPLY, Piece, ZoneId, ZoneKind, bank_cash, bank_lot, dock, lot, purse, track
from . import specs as P
from .draft import Draft, Verdict
from .pieces import Token, container, count_in
from .specs import BOUGHT, FlowError, Pattern, bag_from, dealt, layout, lots_from, seized, tray

K = ZoneKind
OK = Verdict(True)
COUNTED = (Piece.SHIP, Piece.FACTORY, Piece.WAREHOUSE)  # pieces whose place on the table is known


class CardAction(str, Enum):
    """The panels of the player-aid card, plus the answers to other players' decisions."""
    BUILD = "Build"
    PRODUCE = "Produce"
    FACTORY_PURCHASE = "Factory Purchase"
    HARBOR_PURCHASE = "Harbor Purchase"
    SAIL = "Sail"
    REPRICE = "Reprice"
    CALL_BANK = "Call Bank"
    LOAD = "Load from holding"
    TAKE_LOAN = "Request loan"
    REPAY_LOAN = "Repay loan"
    END_TURN = "End turn"
    BID = "Delivery bid"
    OUTCOME = "Accept or buy out"
    RESHELVE = "Reshelve"
    PLACE_IN_BANK = "Place in Bank"
    SEIZE = "Seize"


@dataclass(frozen=True)
class Auto:
    label: str
    effect: Callable[[FlowRun], None]
    when: Optional[Callable[[FlowRun], bool]] = None


@dataclass(frozen=True)
class Choose:
    field: str
    label: str
    value: Callable[[Move, FlowRun], Any]                      # the option an offered move carries
    options: Optional[Callable[[FlowRun], Sequence]] = None    # the engine's options, when not read from moves
    text: Callable[[FlowRun, Any], str] = lambda run, value: str(value)
    zones: Callable[[FlowRun, Any], Iterable[ZoneId]] = lambda run, value: ()  # board places of an option
    drag: tuple[Pattern, ...] = ()                             # pieces whose drop picks an option
    picks: Optional[Callable[[FlowRun, Token, ZoneId], Any]] = None
    effect: Optional[Callable[[FlowRun, Any], None]] = None    # shows the choice in the preview
    default: Optional[Callable[[FlowRun], Any]] = None         # what "Done" picks
    when: Optional[Callable[[FlowRun], bool]] = None


@dataclass(frozen=True)
class Place:
    field: str
    label: str
    patterns: Union[tuple[Pattern, ...], Callable[[FlowRun], tuple[Pattern, ...]]]
    fill: Optional[Callable[[FlowRun, tuple[Pattern, ...]], None]] = None  # places leftovers on "Done"
    minimum: Union[int, Callable[[FlowRun], int]] = 0           # pieces that must be moved
    limit: Optional[Callable[[FlowRun], int]] = None           # most pieces that may be moved
    when: Optional[Callable[[FlowRun], bool]] = None


Step = Union[Auto, Choose, Place]


@dataclass(frozen=True)
class ActionFlow:
    name: str
    action: CardAction
    offers: Callable[[Move], bool]       # the offered moves this flow can make
    steps: tuple[Step, ...]
    build: Callable[[FlowRun], Move]


class FlowRun:
    """One flow being played from one player's view. Every change goes through `choose`,
    `place`, `done` or `back`; `back` replays the history without its last entry."""

    def __init__(self, flow: ActionFlow, view: PlayerView, prefill: Iterable[tuple[str, Any]] = (),
                 offered: Optional[list[Move]] = None):
        self.flow = flow
        self.view = view
        self.me = view.viewer
        self.prefill = dict(prefill)
        self._all_offered = offered
        self._history: list[tuple] = []
        self._reset()
        missing = [field for field in self.prefill if field not in self.choices]
        if missing and self.error is None:
            self.error = f"{missing[0]} could not be filled in"
        if self.error:
            raise FlowError(self.error)

    def _reset(self) -> None:
        self.choices: dict[str, Any] = {}
        self.auto: set[str] = set()  # choices filled in because they had a single option
        self.draft = Draft(self.view, self.choices)
        self.index = 0
        self.moved = 0  # pieces moved in the current Place step
        self.error: Optional[str] = None
        self._advance()

    @property
    def preview(self):
        return self.draft.preview

    @property
    def staged(self) -> dict:
        return self.draft.staged

    @property
    def complete(self) -> bool:
        return self.index >= len(self.flow.steps)

    @property
    def step(self) -> Optional[Step]:
        return None if self.complete else self.flow.steps[self.index]

    @property
    def offered(self) -> list[Move]:
        """The offered moves this flow can make."""
        if self._all_offered is None:
            self._all_offered = legal_moves(self.view.state) if self.draft.turn_reason() is None else []
        return [move for move in self._all_offered if self.flow.offers(move)]

    def moves(self) -> list[Move]:
        """The offered moves that agree with every choice read from moves so far."""
        chosen = [s for s in self.flow.steps if isinstance(s, Choose) and s.options is None and s.field in self.choices]
        return [m for m in self.offered if all(s.value(m, self) == self.choices[s.field] for s in chosen)]

    def options(self, step: Optional[Step] = None) -> Sequence:
        step = self.step if step is None else step
        if not isinstance(step, Choose):
            return ()
        if step.options is not None:
            return step.options(self)
        return list(dict.fromkeys(v for m in self.moves() if (v := step.value(m, self)) is not None))

    def patterns(self, step: Optional[Step] = None) -> tuple[Pattern, ...]:
        step = self.step if step is None else step
        if isinstance(step, Place):
            return step.patterns(self) if callable(step.patterns) else step.patterns
        if isinstance(step, Choose):
            return step.drag
        return ()

    def _advance(self) -> None:
        """Runs automatic steps, skipped steps, prefilled and single-option choices."""
        while not self.complete:
            step = self.step
            if step.when is not None and not step.when(self):
                self._next()
            elif isinstance(step, Auto):
                step.effect(self)
                self._next()
            elif isinstance(step, Choose):
                options = self.options()
                if step.field in self.prefill:
                    if self.prefill[step.field] not in options:
                        self.error = f"{step.label.lower()} cannot be {self.prefill[step.field]!r} now"
                        return
                    self._set(step, self.prefill[step.field])
                elif len(options) == 1:
                    self.auto.add(step.field)
                    self._set(step, options[0])
                else:
                    return
            else:
                return

    def _next(self) -> None:
        self.index += 1
        self.moved = 0

    def _set(self, step: Choose, value: Any) -> None:
        self.choices[step.field] = value
        if step.effect is not None:
            step.effect(self, value)
        self._next()

    def choose(self, value: Any) -> Verdict:
        return self._do(("choose", value))

    def place(self, token: Token, src: ZoneId, dst: ZoneId, count: int = 1) -> Verdict:
        """A drag: a gesture of the current Place step, or a drop that picks an option of the current Choose."""
        return self._do(("place", token, src, dst, count))

    def group(self, moves: Sequence[tuple[Token, ZoneId, Optional[ZoneId], int]]) -> Verdict:
        """Several pieces moved together as one step (one entry for `back`): each (token, src,
        dst, count) is a gesture of the current Place step, judged as usual; a dst of None is
        the one place the piece may go now (the bought tray, the ship, the next Bank lot). All
        or nothing: if one is refused, the others are taken back and its reason is returned."""
        return self._do(("group", tuple(moves)))

    def done(self) -> Verdict:
        return self._do(("done",))

    def back(self) -> Verdict:
        if not self._history:
            return Verdict(False, "nothing to take back")
        self._replay(self._history[:-1])
        return OK

    def _do(self, op: tuple) -> Verdict:
        reason = self.draft.turn_reason()
        if reason:
            return Verdict(False, reason)
        if self.complete and op[0] != "place":
            return Verdict(False, "this action is complete")
        history = list(self._history)
        verdict = getattr(self, "_" + op[0])(*op[1:])
        if verdict:
            self._history = history + [op]
            self._advance()
        elif op[0] in ("done", "group"):
            self._replay(history)  # a refused "done" may have filled part of a tray; a group, moved some
        return verdict

    def _replay(self, history: list[tuple]) -> None:
        self._history = []
        self._reset()
        for op in history:
            assert self._do(op), f"replaying {op}"

    def _choose(self, value: Any) -> Verdict:
        step = self.step
        if not isinstance(step, Choose):
            return Verdict(False, "there is nothing to choose now")
        if value not in self.options():
            return Verdict(False, "choose one of the options")
        self._set(step, value)
        return OK

    def _place(self, token: Token, src: ZoneId, dst: ZoneId, count: int) -> Verdict:
        if dst in self._confirming(token, src):
            return OK  # the drag confirms a choice that had only one option
        step = self.step
        if self.complete:
            return Verdict(False, "this action is complete")
        if isinstance(step, Choose):
            value = self._picked(step, token, src, dst)
            return self._choose(value) if not isinstance(value, Verdict) else value
        if not isinstance(step, Place):
            return Verdict(False, "there is nothing to place now")
        if step.limit is not None and self.moved + count > step.limit(self) and not self._within_store(src, dst):
            return Verdict(False, "no room for more")
        verdict = self.draft.try_gesture(token, src, dst, count, self.patterns(step))
        if verdict and not self._within_store(src, dst):
            self.moved += count
        return verdict

    def _group(self, moves: tuple) -> Verdict:
        if not isinstance(self.step, Place):
            return Verdict(False, "there is nothing to place now")
        to = None
        for token, src, dst, count in moves:
            for _ in range(count if dst is None else 1):
                if dst is not None:
                    to = dst
                else:
                    found = self.targets(token, src)
                    if len(found) > 1 or not found and to is None:
                        return Verdict(False, "choose where they go" if found else "no room for more")
                    to = found[0] if found else to  # nowhere left: the last place gives the reason
                verdict = self._place(token, src, to, 1 if dst is None else count)
                if not verdict:
                    return verdict
        return OK

    @staticmethod
    def _within_store(src: ZoneId, dst: ZoneId) -> bool:
        return (src.kind, src.owner) == (dst.kind, dst.owner) and src.kind in (K.FACTORY_LOT, K.HARBOR_LOT)

    def _picked(self, step: Choose, token: Token, src: ZoneId, dst: ZoneId) -> Any:
        if not step.drag:
            return Verdict(False, f"{step.label.lower()}: pick one of the options")
        found = self.draft.fit(step.drag, token, src, dst)
        if isinstance(found, str):
            return Verdict(False, found)
        if token.piece in COUNTED and count_in(self.view.state, src, token) < 1:
            return Verdict(False, f"there is no {token.piece.value} there")
        value = step.picks(self, token, dst)
        if value not in self.options(step):
            return Verdict(False, "you cannot do that now")
        return value

    def _confirming(self, token: Token, src: ZoneId) -> list[ZoneId]:
        """Before anything else is done, dragging the piece of a choice that filled itself in confirms it."""
        if self._history:
            return []
        zones = []
        for step in self.flow.steps[:self.index]:
            if isinstance(step, Choose) and step.drag and step.field in self.auto:
                value = self.choices[step.field]
                zones += [z for z in step.zones(self, value) if self._picked(step, token, src, z) == value]
        return zones

    def _done(self) -> Verdict:
        step = self.step
        if isinstance(step, Choose):
            if step.default is None:
                return Verdict(False, f"{step.label.lower()}: pick one of the options")
            return self._choose(step.default(self))
        patterns = self.patterns(step)
        if step.fill is not None:
            step.fill(self, patterns)
        sources = {p.src.keys for p in patterns if p.src.kind is K.IN_HAND}
        if any(self.draft.is_tray(zone) and zone.kind is K.IN_HAND and +pieces
               and any(keys is None or zone.key in keys for keys in sources)
               for zone, pieces in self.draft.trays.items()):
            return Verdict(False, "place the remaining containers first")
        minimum = step.minimum(self) if callable(step.minimum) else step.minimum
        if self.moved < minimum:
            return Verdict(False, f"{step.label.lower()}: move at least {minimum}")
        self._next()
        return OK

    def targets(self, token: Token, src: ZoneId) -> list[ZoneId]:
        """Where this piece may be dropped now: the option zones of a Choose, or a Place step's targets."""
        step = self.step
        confirming = self._confirming(token, src)
        if confirming:
            return confirming
        if isinstance(step, Choose) and step.drag:
            zones = dict.fromkeys(z for v in self.options() for z in step.zones(self, v))
            return [z for z in zones if not isinstance(self._picked(step, token, src, z), Verdict)]
        if isinstance(step, Place):
            if step.limit is not None and self.moved >= step.limit(self):
                return [z for z in self.draft.targets(token, src, self.patterns(step)) if self._within_store(src, z)]
            return self.draft.targets(token, src, self.patterns(step))
        return []

    def compose(self) -> Move:
        if not self.complete:
            raise FlowError(f"not finished: {self.step.label.lower()}")
        return self.flow.build(self)

    def check(self) -> Verdict:
        """Composes the move and plays it on a scratch copy of the view: the engine judges."""
        try:
            play_on_copy(self.view.state, self.compose())
        except (FlowError, IllegalMove) as error:
            return Verdict(False, str(error))
        return OK

    def describe_step(self) -> str:
        return "Done" if self.complete else self.step.label


def _me(run: FlowRun):
    return run.preview.players[run.me]


def _name(run: FlowRun, seat: int) -> str:
    return run.view.state.players[seat].color.value.title()


def _built(move: Move, run: FlowRun):
    return move.color if isinstance(move, BuildFactory) else Piece.WAREHOUSE


def _build_text(run: FlowRun, value) -> str:
    board = run.view.me.board
    if value is Piece.WAREHOUSE:
        return f"warehouse (${board.next_warehouse_cost})"
    return f"{value.value} factory (${board.next_factory_cost})"


def _build_zone(run: FlowRun, value) -> tuple[ZoneId, ...]:
    return (track(Piece.WAREHOUSE if value is Piece.WAREHOUSE else Piece.FACTORY, run.me),)


def _build_preview(run: FlowRun, value) -> None:
    board = _me(run).board
    if value is Piece.WAREHOUSE:
        ledger.build(run.preview, run.me, Piece.WAREHOUSE, board.next_warehouse_cost)
    else:
        ledger.build(run.preview, run.me, Piece.FACTORY, board.next_factory_cost, value)


def _produced(move: Produce, run: FlowRun) -> Bag:
    return Bag.of(move.layout.counter() - run.view.me.board.factory_district.contents())


def _produce(run: FlowRun) -> None:
    """Card steps 1 and 2: pay $1 to the player on the right, then one container per factory."""
    ledger.pay(run.preview, purse(run.me), purse(run.preview.right_of(run.me)), C.UNION_WAGE)
    run.draft.fill_tray(SUPPLY, tray(run.me, Side.FACTORY), run.choices["made"].counter())


def _to_harbor_tray(run: FlowRun) -> None:
    bought = Counter(run.draft.trays.get(tray(run.me, BOUGHT), ()))
    run.draft.fill_tray(tray(run.me, BOUGHT), tray(run.me, Side.HARBOR), bought)


def _take_in_hand(run: FlowRun) -> None:
    """The containers of the decision go into trays: returned ones beside their own store."""
    decision = run.preview.pending
    if isinstance(decision, ChooseReshelving):
        run.draft.trays[tray(run.me, Side.FACTORY)] = decision.factory.counter()
        run.draft.trays[tray(run.me, Side.HARBOR)] = decision.harbor.counter()
        run.preview.pending = ChooseReshelving(decision.actor, Bag(), Bag())
    elif isinstance(decision, ChooseBankPlacement):
        run.draft.trays[tray(run.me)] = decision.containers.counter()
        run.preview.pending = ChooseBankPlacement(decision.actor, Bag())


def _fill_prices(*sides: Side) -> Callable[[FlowRun, tuple], None]:
    """Puts what is left in a side's tray at the price SimplePricing would give its colour,
    choosing the suggestion that moves the fewest stored containers."""
    def fill(run: FlowRun, patterns: tuple) -> None:
        for side in sides:
            source = tray(run.me, side)
            left = +run.draft.trays.get(source, Counter())
            if not left:
                continue
            district = _me(run).board.district(side)
            current = district.lots

            def moved(layout) -> int:
                kept = layout.by_price()
                return sum(max(0, n - kept.get(price, Counter())[color])
                           for price, lot in current.items() for color, n in lot.items())

            best = min(SimplePricing().layouts(district.contents() + left, district.prices), key=moved)
            price_of = {}
            for price, color, _ in best.items:
                price_of.setdefault(color, price)
            for color, n in left.items():
                run.draft.try_gesture(container(color), source, lot(side, run.me, price_of[color]), n, patterns)
    return fill


def _dealing(patterns: Callable[[FlowRun], tuple[Pattern, ...]]) -> Callable[[FlowRun], tuple[Pattern, ...]]:
    """The Bank deals containers onto its open lots in turn, lowest first: each one may go only onto the next lot."""
    def narrowed(run: FlowRun) -> tuple[Pattern, ...]:
        lots = run.view.state.bank.open_lots(LotKind.CONTAINER)
        dealt_so_far = sum(g.count for g in run.draft.gestures if g.dst.kind is K.BANK_LOT)
        following = frozenset({lots[dealt_so_far % len(lots)]})
        return tuple(replace(p, dst=replace(p.dst, keys=following)) for p in patterns(run))
    return narrowed


def _seized_from(run: FlowRun) -> tuple[Pattern, ...]:
    """The rules seize from the first of the victim's places that still holds containers."""
    victim = run.view.pending.victim
    zones = run.draft.drop_zones()
    for pattern in P.SEIZE:
        if any(+run.draft.held(z) for z in zones if z.kind is pattern.src.kind and z.owner == victim):
            return (pattern,)
    return ()


def _fill_bank(run: FlowRun, patterns: tuple) -> None:
    """With nothing placed yet, "Done" deals the first offered order onto the open lots."""
    if run.draft.gestures or not run.moves():
        return
    move = run.moves()[0]
    lots = run.view.state.bank.open_lots(LotKind.CONTAINER)
    for k, item in enumerate(move.order if isinstance(move, PlaceInBank) else move.taken):
        color, price = item if isinstance(move, Seize) else (item, None)
        dst, allowed = bank_lot(lots[k % len(lots)]), run.patterns()
        if isinstance(move, PlaceInBank):
            run.draft.try_gesture(container(color), tray(run.me), dst, 1, allowed)
            continue
        kind = allowed[0].src.kind
        src = ZoneId(kind, run.view.pending.victim, price if kind in (K.HARBOR_LOT, K.FACTORY_LOT) else None)
        run.draft.try_gesture(container(color), src, dst, 1, allowed)


def _dock_of(move: Sail, run: FlowRun) -> ZoneId:
    return dock(move.to, move.owner)


def _dock_text(run: FlowRun, zone: ZoneId) -> str:
    if zone.key is Location.HARBOR:
        return f"{_name(run, zone.owner)}'s harbor"
    return {Location.OCEAN: "the ocean", Location.BANK: "the Off-Shore Bank",
            Location.CONTAINER_ISLAND: "Container Island"}[zone.key]


def _sailing_to(location: Location, anchor: type) -> Callable[[FlowRun], bool]:
    """The anchor step is offered when the destination is `location` and an anchor of that kind is offered."""
    def when(run: FlowRun) -> bool:
        to = run.choices["to"]
        return to.key is location and any(isinstance(m.anchor, anchor) for m in run.moves())
    return when


def _sail(run: FlowRun) -> Sail:
    to = run.choices["to"]
    bought, loaded = lots_from(run.draft, K.HARBOR_LOT), bag_from(run.draft, K.BANK_HOLDING)
    anchor = HarborPurchase(bought) if bought.items else LoadFromBank(loaded) if loaded.items else None
    return Sail(to.key, to.owner, anchor)


def _lot_zone(kind: LotKind, index: int) -> ZoneId:
    return bank_lot(index) if kind is LotKind.CONTAINER else bank_cash(index)


def _bank_lot_of(move: Move, run: FlowRun) -> ZoneId:
    if isinstance(move, StartBankAuction):
        return _lot_zone(move.bid.kind, move.lot)
    return _lot_zone(move.bid.kind, run.view.state.bank.auction_on(move.bid.kind).lot)


def _lot_text(run: FlowRun, zone: ZoneId) -> str:
    roman = ("I", "II", "III")[zone.key]
    auction = run.view.state.bank.auction_on(P.LOT_KIND_OF_ZONE[zone.kind])
    verb = "outbid on" if auction is not None else "open"
    return f"{verb} {'container' if zone.kind is K.BANK_LOT else 'cash'} lot {roman}"


def _bidding(kind: ZoneKind) -> Callable[[FlowRun], bool]:
    return lambda run: run.choices["lot"].kind is kind


def _cash_bid_range(run: FlowRun) -> range:
    auction = run.view.state.bank.auction_on(LotKind.CONTAINER)
    return range(auction.bid_size + 1 if auction else 1, run.view.me.cash + 1)


def _container_bid_size(run: FlowRun) -> int:
    auction = run.view.state.bank.auction_on(LotKind.CASH)
    return auction.bid_size + 1 if auction else 1


def _bank_call(run: FlowRun) -> Move:
    zone = run.choices["lot"]
    kind = P.LOT_KIND_OF_ZONE[zone.kind]
    if kind is LotKind.CONTAINER:
        bid = CashBid(run.choices["amount"])
    else:
        bid = ContainerBid(lots_from(run.draft, K.FACTORY_LOT), lots_from(run.draft, K.HARBOR_LOT))
    if run.view.state.bank.auction_on(kind) is not None:
        return RaiseBankBid(bid)
    return StartBankAuction(zone.key, bid)


def _loans_open(run: FlowRun) -> int:
    return max(k for k in range(C.MAX_LOANS + 1) if can_take_loans(run.view.state, run.me, k))


def _bid_amounts(run: FlowRun) -> range:
    return range(0, run.view.me.cash + C.LOAN_AMOUNT * _loans_open(run) + 1)


def _bid_loans(run: FlowRun) -> list[int]:
    return [k for k in range(_loans_open(run) + 1) if run.choices["amount"] <= run.view.me.cash + C.LOAN_AMOUNT * k]


def _outcome_text(run: FlowRun, move: Move) -> str:
    """An outcome with its money: an accepted bid pays the deliverer twice over (the Bank matches
    it); a buy-out costs the top bid, paid to the Bank."""
    auction = run.view.state.delivery
    if isinstance(move, AcceptBid):
        bid = auction.bids[move.winner]
        return f"accept {_name(run, move.winner)}'s ${bid} (+${2 * bid})"
    loans = f" ({move.loans} loan{'s' if move.loans != 1 else ''})" if move.loans else ""
    return f"buy out for ${top_bid(auction)}{loans}"


def _seize(run: FlowRun) -> Seize:
    return Seize(dealt(run.draft, seized))


def _is(*types: type, where: Callable[[Any], bool] = lambda move: True) -> Callable[[Move], bool]:
    return lambda move: isinstance(move, types) and where(move)


def _dst(run: FlowRun, token: Token, dst: ZoneId) -> ZoneId:
    return dst


FLOWS: tuple[ActionFlow, ...] = (
    ActionFlow("Build", CardAction.BUILD, _is(BuildFactory, BuildWarehouse), (
        Choose("build", "What to build", _built, text=_build_text, zones=_build_zone, drag=P.BUILD,
               picks=lambda run, token, dst: token.color if token.piece is Piece.FACTORY else Piece.WAREHOUSE,
               effect=_build_preview),
    ), lambda run: (BuildFactory(run.choices["build"]) if run.choices["build"] is not Piece.WAREHOUSE
                    else BuildWarehouse())),
    ActionFlow("Produce", CardAction.PRODUCE, _is(Produce), (
        Choose("made", "Which factories produce", _produced,
               text=lambda run, bag: ", ".join(c.value for c in bag.colors()) or "nothing (no room)"),
        Auto("Pay $1 to the player on your right and produce one container per factory", _produce),
        Place("prices", "Set factory prices", (P.TRAY_TO_FACTORY, P.FACTORY_SHUFFLE), fill=_fill_prices(Side.FACTORY)),
    ), lambda run: Produce(layout(run.draft, Side.FACTORY))),
    ActionFlow("Factory Purchase", CardAction.FACTORY_PURCHASE, _is(FactoryPurchase), (
        Choose("seller", "Buy from", lambda m, run: m.seller, text=_name,
               zones=lambda run, seller: [lot(Side.FACTORY, seller, p) for p in C.FACTORY_LOT_PRICES]),
        Place("bought", "Pick containers from their factory", (P.PICK_FROM_FACTORY,), minimum=1,
              limit=lambda run: _me(run).board.harbor_space),
        Auto("Move them to your harbor", _to_harbor_tray),
        Place("prices", "Set harbor prices", (P.TRAY_TO_HARBOR, P.HARBOR_SHUFFLE), fill=_fill_prices(Side.HARBOR)),
    ), lambda run: FactoryPurchase(run.choices["seller"], lots_from(run.draft, K.FACTORY_LOT),
                                   layout(run.draft, Side.HARBOR))),
    ActionFlow("Harbor Purchase", CardAction.HARBOR_PURCHASE, _is(HarborPurchase), (
        Place("bought", "Buy containers onto your ship", (P.BUY_FROM_HARBOR,), minimum=1),
    ), lambda run: HarborPurchase(lots_from(run.draft, K.HARBOR_LOT))),
    ActionFlow("Load from holding", CardAction.LOAD, _is(LoadFromBank), (
        Place("loaded", "Load containers from your holding area", (P.LOAD,), minimum=1),
    ), lambda run: LoadFromBank(bag_from(run.draft, K.BANK_HOLDING))),
    ActionFlow("Sail", CardAction.SAIL, _is(Sail), (
        Choose("to", "Sail to", _dock_of, text=_dock_text, zones=lambda run, zone: (zone,), drag=P.SAIL, picks=_dst,
               effect=lambda run, zone: ledger.move_ship(run.preview, run.me, zone.key, zone.owner)),
        Place("bought", "Harbor Purchase (free): buy containers onto your ship, or Done",
              (P.BUY_FROM_HARBOR,), when=_sailing_to(Location.HARBOR, HarborPurchase)),
        Place("loaded", "Load containers from your holding area, or Done",
              (P.LOAD,), when=_sailing_to(Location.BANK, LoadFromBank)),
    ), _sail),
    ActionFlow("Reprice", CardAction.REPRICE, _is(Reprice), (
        Choose("side", "Reprice which store", lambda m, run: m.side, text=lambda run, side: f"{side.value} store",
               zones=lambda run, side: [lot(side, run.me, p) for p in _me(run).board.district(side).prices]),
        Place("prices", "Move containers to their new prices", lambda run: (P.SHUFFLE[run.choices["side"]],)),
    ), lambda run: Reprice(run.choices["side"], layout(run.draft, run.choices["side"]))),
    ActionFlow("Call Bank", CardAction.CALL_BANK, _is(StartBankAuction, RaiseBankBid), (
        Choose("lot", "Place the auction token on a Bank lot", _bank_lot_of, text=_lot_text,
               zones=lambda run, zone: (zone,), drag=P.TOKEN_TO_LOT, picks=_dst),
        Choose("amount", "Cash bid", lambda m, run: m.bid.amount, options=_cash_bid_range,
               when=_bidding(K.BANK_LOT)),
        Place("bid", "Put containers from your lots onto the bid", (P.BID_FROM_FACTORY, P.BID_FROM_HARBOR),
              minimum=_container_bid_size, when=_bidding(K.BANK_CASH)),
    ), _bank_call),
    ActionFlow("Delivery bid", CardAction.BID, _is(Bid), (
        Choose("amount", "Sealed bid", lambda m, run: m.amount, options=_bid_amounts),
        Choose("loans", "Loans to take for the bid", lambda m, run: m.loans, options=_bid_loans,
               default=lambda run: _bid_loans(run)[0]),
    ), lambda run: Bid(run.choices["amount"], run.choices["loans"])),
    ActionFlow("Accept or buy out", CardAction.OUTCOME, _is(AcceptBid, BuyOut), (
        Choose("outcome", "Accept a bid or buy the cargo out", lambda m, run: m, text=_outcome_text),
    ), lambda run: run.choices["outcome"]),
    ActionFlow("Reshelve", CardAction.RESHELVE, _is(Reshelve), (
        Auto("Your outbid containers come back", _take_in_hand),
        Place("prices", "Put the returned containers back on your lots",
              (P.TRAY_TO_FACTORY, P.TRAY_TO_HARBOR, P.FACTORY_SHUFFLE, P.HARBOR_SHUFFLE),
              fill=_fill_prices(Side.FACTORY, Side.HARBOR)),
    ), lambda run: Reshelve(layout(run.draft, Side.FACTORY), layout(run.draft, Side.HARBOR))),
    ActionFlow("Place in Bank", CardAction.PLACE_IN_BANK, _is(PlaceInBank), (
        Auto("The containers you won come into your hand", _take_in_hand),
        Place("placed", "Deal them onto the open Bank lots", _dealing(lambda run: (P.HAND_TO_BANK,)),
              fill=_fill_bank),
    ), lambda run: PlaceInBank(dealt(run.draft, lambda g: g.token.color))),
    ActionFlow("Seize", CardAction.SEIZE, _is(Seize), (
        Place("seized", "Seize containers for the Bank", _dealing(_seized_from), fill=_fill_bank,
              minimum=lambda run: run.view.pending.count, limit=lambda run: run.view.pending.count),
    ), _seize),
)

FLOW = {flow.name: flow for flow in FLOWS}
