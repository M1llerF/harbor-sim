"""A move being made by hand: gestures and control values, checked one at a time and previewed.

`Draft(view)` belongs to the player whose PlayerView it is. Each gesture is judged by one
generic check (`check`): the piece can be moved by hand, the destination accepts it and has
room in the preview, the source holds it, and some MoveSpec offered for the pending decision
allows that pattern alongside the draft's other gestures. An accepted gesture is applied to
`preview`, a clone of the view's state, through the same ledger functions the engine uses.
`compose()` turns the draft into a Move; the engine's `apply` still has the final word."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from typing import Any, NamedTuple, Optional

from ..containers import Bag, Lots
from ..decisions import ChooseBankPlacement, ChooseReshelving, Decision
from ..engine import ANSWERS, IllegalMove, ledger
from ..movegen import legal_moves
from ..moves import Move
from ..state import GameState, Side
from ..view import PlayerView
from ..zones import ZONE_KINDS, Piece, ZoneId, ZoneKind, bank_bid, in_hand, purse, zones_of
from .pieces import PIECE_KINDS, Token, count_in
from .specs import CONTROLS, SPECS, ControlKind, DraftError, MoveSpec, Pattern, owner_fits

__all__ = ["ControlState", "Draft", "DraftError", "Gesture", "Verdict"]

LOT_SIDES = {ZoneKind.FACTORY_LOT: Side.FACTORY, ZoneKind.HARBOR_LOT: Side.HARBOR}


class Verdict(NamedTuple):
    ok: bool
    reason: str = ""

    def __bool__(self) -> bool:
        return self.ok


OK = Verdict(True)


class Gesture(NamedTuple):
    token: Token
    src: ZoneId
    dst: ZoneId
    count: int
    patterns: frozenset[Pattern]  # the patterns it matched
    fits: frozenset[str]          # names of the specs it can be part of


@dataclass(frozen=True)
class ControlState:
    """A control offered now. `options` for buttons and choices, `bounds` for amounts."""
    name: str
    label: str
    kind: ControlKind
    plays: bool
    options: tuple = ()
    bounds: Optional[tuple[int, int]] = None
    value: Any = None


class _Judgement(NamedTuple):
    verdict: Verdict
    patterns: frozenset[Pattern] = frozenset()
    fits: frozenset[str] = frozenset()
    payment: Optional[tuple[ZoneId, int]] = None


def _refuse(reason: str) -> _Judgement:
    return _Judgement(Verdict(False, reason))


class Draft:
    def __init__(self, view: PlayerView, decision: Optional[Decision] = None):
        self.view = view
        self.me = view.viewer
        self.decision = view.pending if decision is None else decision
        self._offered: Optional[list[Move]] = None
        self._specs: Optional[list[MoveSpec]] = None
        self._history: list[tuple] = []
        self._reset()

    def _reset(self) -> None:
        self.preview: GameState = self.view.state.clone()
        self.gestures: list[Gesture] = []
        self.values: dict[str, Any] = {}
        # Pieces dropped on a zone that exists only once the move is played (a Bank bid).
        self.staged: dict[ZoneId, Counter] = {}
        self._zones: Optional[set[ZoneId]] = None

    @property
    def offered(self) -> list[Move]:
        """The moves movegen offers this player now; they decide which specs and controls are available."""
        if self._offered is None:
            self._offered = [] if self._turn_reason() else legal_moves(self.view.state)
        return self._offered

    @property
    def specs(self) -> list[MoveSpec]:
        """The specs that answer the pending decision and match some offered move."""
        if self._specs is None:
            answers = ANSWERS[type(self.decision)] if self.decision is not None else ()
            self._specs = [spec for spec in SPECS
                           if any(t in answers for t in spec.move_types)
                           and any(spec.available(move) for move in self.offered)]
        return self._specs

    @property
    def cost(self) -> int:
        """Cash the move would cost: payments in the preview plus amounts typed into controls."""
        spent = self.view.me.cash - self.preview.players[self.me].cash
        return spent + sum(value for name, value in self.values.items() if CONTROLS[name].spends)

    def _turn_reason(self) -> Optional[str]:
        if self.view.state.game_over or self.decision is None:
            return "the game is over"
        if self.decision.actor != self.me:
            return "it is not your decision"
        return None

    def check(self, token: Token, src: ZoneId, dst: ZoneId, count: int = 1) -> Verdict:
        """Would this gesture be accepted? Changes nothing."""
        return self._judge(token, src, dst, count).verdict

    def try_gesture(self, token: Token, src: ZoneId, dst: ZoneId, count: int = 1) -> Verdict:
        """Moves `count` pieces like `token` from src to dst in the preview, or says why not."""
        judgement = self._judge(token, src, dst, count)
        if not judgement.verdict:
            return judgement.verdict
        trial = self.preview.clone()
        staged = {zone: Counter(pieces) for zone, pieces in self.staged.items()}
        try:
            self._move(trial, staged, token, src, dst, count)
            if judgement.payment and judgement.payment[1]:
                ledger.pay(trial, purse(self.me), *judgement.payment)
        except IllegalMove as error:
            return Verdict(False, str(error))
        self.preview, self.staged, self._zones = trial, staged, None
        self.gestures.append(Gesture(token, src, dst, count, judgement.patterns, judgement.fits))
        self._history.append(("gesture", token, src, dst, count))
        return OK

    def targets(self, token: Token, src: ZoneId, count: int = 1) -> list[ZoneId]:
        """Every zone that would accept this piece from src now, for highlighting."""
        return [zone for zone in self.drop_zones() if self.check(token, src, zone, count)]

    def drop_zones(self) -> list[ZoneId]:
        """Every zone a piece could be dropped on: the preview's zones plus this player's Bank bid."""
        own_bids = [bank_bid(self.me, side) for side in Side]
        return list(dict.fromkeys([*zones_of(self.preview), *own_bids]))

    def _judge(self, token: Token, src: ZoneId, dst: ZoneId, count: int) -> _Judgement:
        reason = self._turn_reason()
        if reason:
            return _refuse(reason)
        piece = token.piece
        if not PIECE_KINDS[piece].draggable:
            return _refuse(f"a {piece.value} is not moved by hand")
        if count < 1:
            return _refuse("move at least one piece")
        if token.owner is not None and token.owner != self.me:
            return _refuse(f"that {piece.value} is not yours")
        if src == dst:
            return _refuse("the piece is already there")
        if piece not in ZONE_KINDS[dst.kind].accepts:
            return _refuse(f"a {dst.kind.value} cannot take a {piece.value}")
        if not self._exists(dst):
            return _refuse(f"there is no such {dst.kind.value}")
        if self._held(token, src, dst) < count:
            return _refuse(f"the {src.kind.value} does not hold {'that' if count == 1 else 'those'}")
        found = self._patterns(token, src, dst)
        if isinstance(found, str):
            return _refuse(found)
        specs, patterns = found
        same_group = dst.kind in LOT_SIDES and (src.kind, src.owner) == (dst.kind, dst.owner)
        if not same_group and not ledger.has_room(self.preview, dst, count):
            return _refuse(f"no room in the {dst.kind.value}")
        payment = None
        pattern = next(iter(patterns))
        if pattern.price is not None:
            first = not any(pattern in g.patterns for g in self.gestures)
            payment = pattern.price(self.preview, self.me, src, count, first)
            if not ledger.can_afford(self.preview, purse(self.me), payment[1]):
                return _refuse("not enough cash")
        return _Judgement(OK, frozenset(patterns), frozenset(spec.name for spec in specs), payment)

    def _patterns(self, token: Token, src: ZoneId, dst: ZoneId) -> tuple[list[MoveSpec], set[Pattern]] | str:
        """The specs and patterns this gesture fits, or the reason it fits none."""
        state, me, decision = self.preview, self.me, self.decision
        pairs = [(spec, p) for spec in self.specs for p in spec.patterns if p.piece is token.piece]
        pairs = [(spec, p) for spec, p in pairs if p.src.kind is src.kind and p.dst.kind is dst.kind]
        if not pairs:
            return self._unavailable(token, src, dst)
        pairs = [(spec, p) for spec, p in pairs if (p.src.keys is None or src.key in p.src.keys)
                 and (p.dst.keys is None or dst.key in p.dst.keys)]
        if not pairs:
            return f"it cannot go from that {src.kind.value} to that {dst.kind.value}"
        if not any(owner_fits(p.dst.owner, state, me, decision, dst.owner) for _, p in pairs):
            return f"that {dst.kind.value} is not {pairs[0][1].dst.owner.value}"
        pairs = [(spec, p) for spec, p in pairs if owner_fits(p.dst.owner, state, me, decision, dst.owner)]
        if not any(owner_fits(p.src.owner, state, me, decision, src.owner) for _, p in pairs):
            return f"you cannot take from that {src.kind.value}"
        pairs = [(spec, p) for spec, p in pairs if owner_fits(p.src.owner, state, me, decision, src.owner)]
        unmet = [p.unmet for _, p in pairs if p.when is not None and not p.when(state, me)]
        pairs = [(spec, p) for spec, p in pairs if p.when is None or p.when(state, me)]
        if not pairs:
            return unmet[0]
        pairs = [(spec, p) for spec, p in pairs if self._covers(spec, self.gestures, self.values)]
        if not pairs:
            return "that does not fit with the rest of this move: confirm it or undo first"
        moved_before = any(g.token.piece is token.piece for g in self.gestures)
        pairs = [(spec, p) for spec, p in pairs if not (p.once and moved_before)]
        if not pairs:
            return f"only one {token.piece.value} moves in a move"
        return list(dict.fromkeys(spec for spec, _ in pairs)), {p for _, p in pairs}

    def _unavailable(self, token: Token, src: ZoneId, dst: ZoneId) -> str:
        for spec in SPECS:
            if any(p.piece is token.piece and p.src.kind is src.kind and p.dst.kind is dst.kind
                   for p in spec.patterns):
                return f"you cannot {spec.name[0].lower()}{spec.name[1:]} now"
        return f"no move takes a {token.piece.value} from a {src.kind.value} to a {dst.kind.value}"

    def _exists(self, zone: ZoneId) -> bool:
        if self._zones is None:
            self._zones = set(zones_of(self.preview))
        return zone in self._zones or zone.kind is ZoneKind.BANK_BID

    def _held(self, token: Token, src: ZoneId, dst: ZoneId) -> int:
        if src.kind is ZoneKind.IN_HAND:
            return self._hand(dst)[token.color] if src.owner == self.me else 0
        return count_in(self.preview, src, token)

    def _hand(self, dst: ZoneId) -> Counter:
        """Containers still in hand that may go to dst: returned containers go back to their own store."""
        pending = self.preview.pending
        if isinstance(pending, ChooseReshelving):
            return (pending.factory if LOT_SIDES.get(dst.kind) is Side.FACTORY else pending.harbor).counter()
        if isinstance(pending, ChooseBankPlacement):
            return pending.containers.counter()
        return Counter()

    def _move(self, state: GameState, staged: dict[ZoneId, Counter], token: Token,
              src: ZoneId, dst: ZoneId, count: int) -> None:
        if token.piece is Piece.SHIP:
            ledger.move_ship(state, self.me, dst.key, dst.owner)
            return
        if token.piece in (Piece.FACTORY, Piece.WAREHOUSE):
            ledger.build(state, self.me, token.piece, 0, token.color)
            return
        bag = {token.color: count}
        if dst.kind in LOT_SIDES and (src.kind, src.owner) == (dst.kind, dst.owner):
            _shift(state, src, dst, bag)
        elif dst.kind is ZoneKind.BANK_BID:
            # The bid zone exists once the move is played; until then the draft holds the pieces.
            ledger.transfer(state, src, in_hand(self.me), bag)
            staged.setdefault(dst, Counter())[token.color] += count
        else:
            ledger.transfer(state, src, dst, bag)
        if src.kind is ZoneKind.IN_HAND:
            state.pending = _without(state.pending, bag, dst)

    def control(self, name: str, value: Any = None) -> Verdict:
        """Sets a control's value; a button or a lone choice needs no value."""
        reason = self._turn_reason()
        if reason:
            return Verdict(False, reason)
        offered = {c.name: c for c in self.pending_controls()}
        if name not in CONTROLS:
            return Verdict(False, f"no control named {name!r}")
        if name not in offered:
            return Verdict(False, f"{CONTROLS[name].label} is not available now")
        state = offered[name]
        if state.kind is ControlKind.AMOUNT:
            low, high = state.bounds
            if not isinstance(value, int) or not low <= value <= high:
                return Verdict(False, f"enter a whole number from {low} to {high}")
        else:
            if value is None and len(state.options) == 1:
                value = state.options[0]
            if value not in state.options:
                return Verdict(False, "choose one of the options")
        values = {**self.values, name: value}
        if not any(self._covers(spec, self.gestures, values) for spec in self.specs):
            return Verdict(False, "that does not fit with the rest of this move: confirm it or undo first")
        self.values = values
        self._history.append(("control", name, value))
        return OK

    def pending_controls(self) -> list[ControlState]:
        """The controls offered now, generated from the offered moves and the CONTROLS table."""
        states = []
        for name, control in CONTROLS.items():
            values = list(dict.fromkeys(v for move in self.offered
                                        if (v := control.offered(move, self.view)) is not None))
            if not values:
                continue
            amount = control.kind is ControlKind.AMOUNT
            states.append(ControlState(name, control.label, control.kind, control.plays,
                                       options=() if amount else tuple(values),
                                       bounds=control.bounds(self.view, values) if amount else None,
                                       value=self.values.get(name)))
        return states

    def compose(self) -> Move:
        """The move this draft makes; raises DraftError saying why when there is none, or more than one."""
        reason = self._turn_reason()
        if reason:
            raise DraftError(reason)
        if not self.gestures and not self.values:
            raise DraftError("nothing to play yet: move a piece or use a control")
        matches = self._matches()
        if not matches:
            raise DraftError("this does not make a whole move yet")
        if len(matches) > 1:
            raise DraftError("ambiguous: " + " or ".join(spec.name for spec in matches))
        return matches[0].build(self)

    def matching_spec(self) -> Optional[MoveSpec]:
        """The one spec the draft makes now, if any."""
        matches = self._matches()
        return matches[0] if len(matches) == 1 else None

    def _matches(self) -> list[MoveSpec]:
        return [spec for spec in self.specs if self._covers(spec, self.gestures, self.values) and self._led(spec)]

    @staticmethod
    def _covers(spec: MoveSpec, gestures: list[Gesture], values: dict[str, Any]) -> bool:
        return all(spec.name in g.fits for g in gestures) and set(values) <= set(spec.controls)

    def _led(self, spec: MoveSpec) -> bool:
        return (any(p in spec.lead for g in self.gestures for p in g.patterns)
                or any(name in self.values for name in spec.lead_controls))

    def undo(self) -> None:
        """Takes back the last gesture or control."""
        self._replay(self._history[:-1])

    def clear(self) -> None:
        self._replay([])

    def _replay(self, history: list[tuple]) -> None:
        self._history = []
        self._reset()
        for op, *args in history:
            done = self.try_gesture(*args) if op == "gesture" else self.control(*args)
            assert done, f"replaying {op} {args}: {done.reason}"


def _shift(state: GameState, src: ZoneId, dst: ZoneId, bag: dict) -> None:
    """Moves containers between two lots of one district, which needs no free room."""
    district = state.players[src.owner].board.district(LOT_SIDES[src.kind])
    lots = {price: Counter(lot) for price, lot in district.lots.items()}
    for color, n in bag.items():
        lots[src.key][color] -= n
        lots[dst.key][color] += n
    ledger.arrange(state, src.owner, LOT_SIDES[src.kind], Lots.of(lots))


def _without(decision: Decision, bag: dict, dst: ZoneId) -> Decision:
    """The pending decision with `bag` no longer in hand."""
    taken = Counter(bag)
    if isinstance(decision, ChooseReshelving):
        side = "factory" if LOT_SIDES.get(dst.kind) is Side.FACTORY else "harbor"
        return replace(decision, **{side: Bag.of(getattr(decision, side).counter() - taken)})
    if isinstance(decision, ChooseBankPlacement):
        return replace(decision, containers=Bag.of(decision.containers.counter() - taken))
    return decision
