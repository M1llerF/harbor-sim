"""How a guided action runs: the three kinds of step, and `FlowRun`, which plays one flow for one
player's view. The flows themselves are data, in flows.py.

- `Auto`: the flow does it and shows it in the preview (Produce pays the wage and makes the
  forced containers into a "new containers" tray, and bought containers go to the harbor tray).
- `Choose(field)`: one pick. The options come from the moves `legal_moves` offers (each
  offered move carries one value, `value(move, run)`), or from the engine's rule where a
  shortlist would be too narrow (bid amounts). A step with a single option fills itself in.
  Some choices can also be made by dragging a piece (`drag` patterns, with `picks` to read the drop).
- `Place`: move containers by hand, only as the step's patterns allow (from the flow's tray
  onto price lots, from a seller's lots into the tray, from your lots onto a Bank bid...).
  "Done" finishes it, and `fill` places anything left in the tray at default prices.

When every step is done, `compose()` builds the Move and `check()` plays it with `step` on a
scratch copy. The session then applies it."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Iterable, Optional, Sequence, Union

from ..engine import IllegalMove, step as play_on_copy
from ..movegen import legal_moves
from ..moves import Move
from ..view import PlayerView
from ..zones import Piece, ZoneId, ZoneKind
from .describe import count_text
from .draft import Draft, Gesture, Verdict, full
from .pieces import Token, count_in
from .reasons import crates, dear
from .specs import FlowError, Pattern

K = ZoneKind
OK = Verdict(True)
COUNTED = (Piece.SHIP, Piece.FACTORY, Piece.WAREHOUSE)  # pieces whose place on the table is known


class CardAction(str, Enum):
    """The actions of a turn, plus the answers to other players' decisions."""
    BUILD = "Build"
    PRODUCE = "Produce"
    FACTORY_PURCHASE = "Factory Purchase"
    HARBOR_PURCHASE = "Harbor Purchase"
    SAIL = "Sail"
    REPRICE = "Reprice"
    CALL_BANK = "Call Bank"
    LOAD = "Load"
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
    short: Optional[Callable[[FlowRun, Any], str]] = None      # the same in a word or two, for a small button
    zones: Callable[[FlowRun, Any], Iterable[ZoneId]] = lambda run, value: ()  # board places of an option
    drag: tuple[Pattern, ...] = ()                             # pieces whose drop picks an option
    picks: Optional[Callable[[FlowRun, Token, ZoneId], Any]] = None
    effect: Optional[Callable[[FlowRun, Any], None]] = None    # shows the choice in the preview
    default: Optional[Callable[[FlowRun], Any]] = None         # what "Done" picks
    cargo: bool = False                                        # its label ends in the cargo that is bid on
    asks: Optional[Callable[[FlowRun], str]] = None            # the label, where it depends on the position
    also: Callable[[FlowRun], Iterable[ZoneId]] = lambda run: ()    # places of no single option that a drop may land on
    carries: Optional[Callable[[FlowRun, ZoneId], ZoneId]] = None   # where a dropped container goes in the next step
    asked: bool = False                                        # asked even with one option: a last word before it counts
    missing: Callable[[FlowRun], Sequence[tuple[str, str]]] = lambda run: ()    # options that are not open now, each with the reason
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
    from_supply: bool = False        # new goods: the supply's containers stand for those in the tray
    goes_on: bool = False                                      # open until something else is started (a purchase)
    asks: Optional[Callable[[FlowRun], str]] = None            # the label, where it depends on the position
    also: Callable[[FlowRun], Iterable[ZoneId]] = lambda run: ()    # places that mean the same as the step's own
    onto: Optional[Callable[[FlowRun, ZoneId, ZoneId], ZoneId]] = None   # (from, dropped on) to the place it goes to
    lacks: Callable[[FlowRun, int], str] = lambda run, need: "You have not chosen a container. Choose one first, or press Cancel."  # "Done" came too early
    idle: Callable[[FlowRun], str] = lambda run: ""            # why "Done" would be an action for nothing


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
    `place`, `done` or `back`, and `back` replays the history without its last entry."""

    def __init__(self, flow: ActionFlow, view: PlayerView, prefill: Iterable[tuple[str, Any]] = (),
                 offered: Optional[list[Move]] = None):
        self.flow = flow
        self.view = view
        self.me = view.viewer
        self.prefill = dict(prefill)
        self._all_offered = offered
        self._history: list[tuple] = []
        self.dragged = False  # begun by a drag: taking its first piece back ends it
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
        self.taken = 0  # of these, the ones that did not come out of a tray: what the step's limits count
        self.filled: list[Gesture] = []  # what "Done" put on price lots by itself
        self.followed: Optional[int] = None  # or the player's last price, if "Done" gave it to the others too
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

    def missing(self) -> Sequence[tuple[str, str]]:
        """What the current choice does not offer now, though a player would look for it: (a word, the reason)."""
        return self.step.missing(self) if isinstance(self.step, Choose) else ()

    def short(self, value: Any) -> str:
        """An option of the current choice in a word or two."""
        return (self.step.short or self.step.text)(self, value)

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
                elif len(options) == 1 and not step.asked:
                    self.auto.add(step.field)
                    self._set(step, options[0])
                else:
                    return
            else:
                return

    def _next(self) -> None:
        self.index += 1
        self.moved = self.taken = 0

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
        dst, count) is a gesture of the current Place step, judged as usual, and a dst of None is
        the tray, or else the one place the piece may go now (the ship, the next Bank lot). All
        or nothing: if one is refused, the others are taken back and its reason is returned."""
        return self._do(("group", tuple(moves)))

    def done(self) -> Verdict:
        return self._do(("done",))

    def switch(self, zone: ZoneId) -> Verdict:
        """Chooses another place in the first choice, and keeps what was done since: another cash lot for the same bid."""
        first = self.flow.steps[0]
        if not self.can_switch(zone):
            return Verdict(False, "That cannot be changed now.")
        if first.field in self.prefill:
            self.prefill[first.field] = zone
            self._replay(self._history)
        else:
            kind, *rest = self._history[0]
            self._replay([(kind, zone) if kind == "choose" else (kind, *rest[:2], zone, *rest[3:]), *self._history[1:]])
        assert self.choices[first.field] == zone
        return OK

    def can_switch(self, zone: ZoneId) -> bool:
        first = self.flow.steps[0]
        return (isinstance(self.step, Place) and isinstance(first, Choose) and first.carries is not None
                and first.field in self.choices and first.field not in self.auto and self.choices[first.field] != zone
                and self.choices[first.field].kind is zone.kind and zone in {first.value(move, self) for move in self.offered})

    def back(self) -> Verdict:
        if not self._history:
            return Verdict(False, "There is nothing to take back.")
        self._replay(self._history[:-1])
        return OK

    def _do(self, op: tuple) -> Verdict:
        reason = self.draft.turn_reason()
        if reason:
            return Verdict(False, reason)
        if self.complete and op[0] != "place":
            return Verdict(False, "This action is complete.")
        history, index = list(self._history), self.index
        verdict = getattr(self, "_" + op[0])(*op[1:])
        if verdict:
            self._history = history + [op]
            self._advance()
        elif op[0] in ("done", "group") or self.index != index:
            self._replay(history)  # a refused "done" may have filled part of a tray, or a group moved some
        return verdict

    def _replay(self, history: list[tuple]) -> None:
        self._history = []
        self._reset()
        for op in history:
            assert self._do(op), f"replaying {op}"

    def _choose(self, value: Any) -> Verdict:
        step = self.step
        if not isinstance(step, Choose):
            return Verdict(False, "There is nothing to choose now.")
        if value not in self.options():
            return Verdict(False, "That cannot be chosen now.")
        self._set(step, value)
        return OK

    def _place(self, token: Token, src: ZoneId, dst: ZoneId, count: int) -> Verdict:
        if dst in self._confirming(token, src):
            return OK  # the drag confirms a choice that had only one option
        step = self.step
        if self.complete:
            return Verdict(False, "This action is complete.")
        if isinstance(step, Choose):
            value = self._picked(step, token, src, dst)
            if isinstance(value, Verdict):
                return value
            verdict = self._choose(value)
            if verdict and step.carries is not None and token.piece is Piece.CONTAINER:
                self._advance()                       # the choice is made: now the container itself
                return self._place(token, src, step.carries(self, src), count)
            return verdict
        if not isinstance(step, Place):
            return Verdict(False, "There is nothing to place now.")
        if dst in self.draft.origins(token, src):
            self.draft.take_back(token, src, dst, self.patterns(step))
            self.taken, self.moved = self.taken - 1, self.moved - 1
            return OK
        src = self._source(step, token, src)
        dst = self._onto(step, src, dst)
        counted = 0 if self.draft.is_tray(src) or self._within_store(src, dst) else count
        if step.limit is not None and counted and self.taken + counted > step.limit(self):
            return Verdict(False, self._full(dst, count))
        verdict = self.draft.try_gesture(token, src, dst, count, self.patterns(step))
        if verdict:
            self.taken += counted
            self.moved += 0 if self._within_store(src, dst) else count
        return verdict

    def _group(self, moves: tuple) -> Verdict:
        if not isinstance(self.step, Place):
            return Verdict(False, "There is nothing to place now.")
        to, before = None, self.draft.preview
        trays = self.draft.trays
        for token, src, dst, count in moves:
            for _ in range(count if dst is None else 1):
                if dst is not None:
                    to = dst
                else:
                    found = list(dict.fromkeys(self._onto(self.step, src, zone) for zone in self.targets(token, src)))
                    found = [zone for zone in found if zone.kind is K.IN_HAND] or found
                    if len(found) > 1 or not found and to is None:
                        return Verdict(False, "Choose where they go." if found else self._enough())
                    to = found[0] if found else to  # nowhere left: the last place gives the reason
                verdict = self._place(token, src, to, 1 if dst is None else count)
                if not verdict:
                    whole = sum(n for t, s, d, n in moves if not self._within_store(s, to))
                    cost = sum(s.key * n for t, s, d, n in moves if s.kind in (K.FACTORY_LOT, K.HARBOR_LOT) and s.owner != self.me)
                    if whole > 1 and cost > before.players[self.me].cash:
                        return Verdict(False, dear(cost, before.players[self.me].cash, f"all {whole}"))
                    return Verdict(False, full(before, self.me, to, trays, whole) or verdict.reason)
        return OK

    def last_price(self, tray: ZoneId) -> Optional[int]:
        """The price that the player gave last to a container out of this tray."""
        return next((g.dst.key for g in reversed(self.draft.gestures) if g.src == tray and tray.kind is K.IN_HAND
                     and g.dst.kind in (K.FACTORY_LOT, K.HARBOR_LOT)), None)

    def _enough(self) -> str:
        limit = self.step.limit(self) if isinstance(self.step, Place) and self.step.limit is not None else 0
        return f"You take {crates(limit)} here, not more." if limit else "There is no room for more."

    def _full(self, dst: ZoneId, count: int = 1) -> str:
        return full(self.draft.preview, self.me, dst, self.draft.trays, count) or self._enough()

    def _onto(self, step: Place, src: ZoneId, dst: ZoneId) -> ZoneId:
        """The place of the step that a drop there means."""
        return step.onto(self, src, dst) if step.onto is not None and dst in step.also(self) else dst

    def _source(self, step: Place, token: Token, src: ZoneId) -> ZoneId:
        """The tray that holds the piece, where the supply's pieces stand for the new ones there."""
        if step.from_supply and src.kind is K.SUPPLY:
            return next((tray for tray, held in self.staged.items() if held[token.color] > 0), src)
        return src

    @staticmethod
    def _within_store(src: ZoneId, dst: ZoneId) -> bool:
        return (src.kind, src.owner) == (dst.kind, dst.owner) and src.kind in (K.FACTORY_LOT, K.HARBOR_LOT)

    def _picked(self, step: Choose, token: Token, src: ZoneId, dst: ZoneId) -> Any:
        if not step.drag:
            return Verdict(False, f"{step.label}: choose one of the options first.")
        found = self.draft.fit(step.drag, token, src, dst)
        if isinstance(found, str):
            return Verdict(False, found)
        if token.piece in COUNTED and count_in(self.view.state, src, token) < 1:
            return Verdict(False, f"There is no {token.piece.value} there.")
        value = step.picks(self, token, dst)
        if value not in self.options(step):
            return Verdict(False, "You cannot do that now.")
        return value

    def _confirming(self, token: Token, src: ZoneId) -> list[ZoneId]:
        """Before anything else is done, dragging the piece of a choice that filled itself in confirms it."""
        if self._history:
            return []
        zones = []
        for step in self.flow.steps[:self.index]:
            if (isinstance(step, Choose) and step.drag and step.field in self.auto
                    and not (step.carries is not None and token.piece is Piece.CONTAINER)):
                value = self.choices[step.field]
                zones += [z for z in step.zones(self, value) if self._picked(step, token, src, z) == value]
        return zones

    def _done(self) -> Verdict:
        step = self.step
        if isinstance(step, Choose):
            if step.default is None:
                return Verdict(False, f"{step.label}: choose one of the options.")
            return self._choose(step.default(self))
        patterns = self.patterns(step)
        if step.fill is not None:
            placed, priced = len(self.draft.gestures), {g.src for g in self.draft.gestures if self.last_price(g.src) is not None}
            step.fill(self, patterns)
            new = [g for g in self.draft.gestures[placed:] if g.dst.kind in (K.FACTORY_LOT, K.HARBOR_LOT)]
            self.filled += [g for g in new if g.src not in priced]
            self.followed = next((g.dst.key for g in new if g.src in priced), None)
        sources = {p.src.keys for p in patterns if p.src.kind is K.IN_HAND}
        if any(self.draft.is_tray(zone) and zone.kind is K.IN_HAND and +pieces
               and any(keys is None or zone.key in keys for keys in sources)
               for zone, pieces in self.draft.trays.items()):
            return Verdict(False, "Place the remaining containers first.")
        minimum = step.minimum(self) if callable(step.minimum) else step.minimum
        if self.taken < minimum:
            return Verdict(False, step.lacks(self, minimum))
        if step.idle(self):
            return Verdict(False, step.idle(self))
        self._next()
        return OK

    def targets(self, token: Token, src: ZoneId) -> list[ZoneId]:
        """Where this piece may be dropped now: the option zones of a Choose, or a Place step's targets."""
        step = self.step
        confirming = self._confirming(token, src)
        if confirming:
            return confirming
        if isinstance(step, Choose) and step.drag:
            zones = dict.fromkeys([*(z for v in self.options() for z in step.zones(self, v)), *step.also(self)])
            return [z for z in zones if not isinstance(self._picked(step, token, src, z), Verdict)]
        if isinstance(step, Place):
            back = self.draft.origins(token, src)
            if back:
                return back
            src = self._source(step, token, src)
            found = self.draft.targets(token, src, self.patterns(step))
            found += [zone for zone in step.also(self) if zone not in found and self._onto(step, src, zone) in found]
            if step.limit is not None and self.taken >= step.limit(self) and not self.draft.is_tray(src):
                return [zone for zone in found if self._within_store(src, zone)]
            return found
        return []

    def ended(self) -> Optional[FlowRun]:
        """A finished copy of a flow that goes on until something else is started, or None if it cannot end here."""
        if not (isinstance(self.step, Place) and self.step.goes_on):
            return None
        copy = FlowRun(self.flow, self.view, self.prefill.items(), self._all_offered)
        copy._replay(self._history)
        return copy if copy.done() and copy.complete else None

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
        if self.complete:
            return "Done"
        return f"{self.prompt} {count_text(self.bid_on)}" if self.bid_on else self.prompt

    @property
    def prompt(self) -> str:
        """The step's label, or what it asks in this position."""
        asks = getattr(self.step, "asks", None)
        return asks(self) if asks is not None else self.step.label

    @property
    def tied_at(self) -> Optional[int]:
        """In a runoff, the bid at which the player tied. It stays in, and what is bid now is added to it."""
        delivery = self.view.state.delivery
        tied = self.flow.action is CardAction.BID and delivery is not None and delivery.runoff
        return delivery.bids[self.me] if tied else None

    def amount_text(self, value: int) -> str:
        """What setting this amount does, for its button."""
        text = self.step.text(self, value)
        return f"Set {text}" if self.tied_at is None else f"Add {text} (${self.tied_at + value} in all)"

    @property
    def bid_on(self) -> Counter:
        """The containers that the current step bids on, if it is a bid: a cargo, or a lot of the Bank."""
        named = self.step is not None and getattr(self.step, "cargo", False)
        if named and self.flow.action is CardAction.CALL_BANK:
            return +self.view.state.bank.container_lots[self.choices["lot"].key]
        return +self.view.state.players[self.view.state.delivery.deliverer].ship.cargo if named else Counter()
