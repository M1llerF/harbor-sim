"""What the player can do now: the single source behind the buttons, board clicks, keys and drags.

`ActionCatalog(view, decision, turn)` is built from `legal_moves` and the flows table:
- `by_action()`: every card action, available or with the reason it is not,
- `entries()`: the flows that can start now, plus the free moves (loans, End turn),
- `at_zone(zone)`: the entries that involve a board place, with the choice it implies filled
  in (the factory track gives one entry per colour you can build),
- `for_drag(piece, src)`: the entries a drag of that piece could start or advance,
- `choices(entry)`: an entry split by its flow's first choice (Build gives one entry per
  factory colour and one for a warehouse),
- `flow_zones()`: the board places the running flow's current step involves, to highlight.
An entry starts a FlowRun (`run(entry)`), or is a free move played at once."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, NamedTuple, Optional, Union

from .. import components as C
from ..decisions import ChooseAction, Decision
from ..engine.ledger import can_repay, can_take_loans
from ..movegen import legal_moves
from ..moves import EndTurn, Move, RepayLoan, TakeLoan
from ..state import GameState, Location, Side, total
from ..view import PlayerView
from ..zones import ZoneId, lot, ship
from .draft import full
from .flow_run import ActionFlow, CardAction, Choose, FlowRun, Place
from .flows import FLOWS
from .pieces import Token
from .specs import owner_fits
from .turn import TurnTransaction

A = CardAction
CARD = (A.BUILD, A.PRODUCE, A.FACTORY_PURCHASE, A.HARBOR_PURCHASE, A.SAIL, A.REPRICE, A.CALL_BANK, A.LOAD,
        A.TAKE_LOAN, A.REPAY_LOAN, A.END_TURN)
FREE_MOVES = {A.TAKE_LOAN: TakeLoan(), A.REPAY_LOAN: RepayLoan(), A.END_TURN: EndTurn()}
FREE_LABELS = {A.TAKE_LOAN: f"Take a ${C.LOAN_AMOUNT} loan", A.REPAY_LOAN: f"Repay a loan (${C.LOAN_AMOUNT})",
               A.END_TURN: "End turn"}


class Availability(NamedTuple):
    available: bool
    reason: str = ""


@dataclass(frozen=True)
class Entry:
    action: CardAction
    label: str
    flow: Optional[str] = None                  # the flow to start, None for a free move
    prefill: tuple[tuple[str, Any], ...] = ()   # choices already made (a board place, a dropped piece)
    move: Optional[Move] = None                 # a free move, played at once
    current: bool = False                       # the flow already running


def _ship(state: GameState, me: int):
    return state.players[me].ship


def _cheapest(district) -> Optional[int]:
    prices = [price for price, lot in district.lots.items() if total(lot) > 0]
    return min(prices) if prices else None


# Why an action is not available (words, or what tells them), checked in order once no offered move belongs to it.
Why = Callable[[GameState, int], bool]
REASONS: dict[CardAction, tuple[tuple[Why, Union[str, Callable[[GameState, int], str]]], ...]] = {
    A.BUILD: ((lambda s, me: s.players[me].board.next_factory_cost is None
               and s.players[me].board.next_warehouse_cost is None, "both building tracks are full"),
              (lambda s, me: True, "can't afford")),
    A.PRODUCE: ((lambda s, me: s.turn_state.produced, "once per turn"),
                (lambda s, me: s.players[me].cash < C.UNION_WAGE, "can't afford the $1 wage"),
                (lambda s, me: True, "producing would end the game on a turn you called the Bank")),
    A.FACTORY_PURCHASE: ((lambda s, me: s.players[me].board.harbor_space <= 0, lambda s, me: full(s, me, lot(Side.HARBOR, me))),
                         (lambda s, me: all(_cheapest(s.players[o].board.factory_district) is None
                                            for o in s.opponents(me)), "no factory has containers for sale"),
                         (lambda s, me: True, "can't afford")),
    A.HARBOR_PURCHASE: ((lambda s, me: _ship(s, me).location is not Location.HARBOR,
                         "your ship is not docked at an opponent's harbor"),
                        (lambda s, me: _ship(s, me).space <= 0, lambda s, me: full(s, me, ship(me))),
                        (lambda s, me: _cheapest(s.players[_ship(s, me).harbor_owner].board.harbor_district) is None,
                         "that harbor has nothing for sale"),
                        (lambda s, me: True, "can't afford")),
    A.LOAD: ((lambda s, me: _ship(s, me).location is not Location.BANK, "your ship is not at the Off-Shore Bank"),
             (lambda s, me: total(s.bank.holding[me]) == 0, "your holding area is empty"),
             (lambda s, me: True, lambda s, me: full(s, me, ship(me)) or "not possible now")),
    A.REPRICE: ((lambda s, me: True, "nothing to reprice"),),
    A.CALL_BANK: ((lambda s, me: s.turn_state.called_bank, "once per turn"),
                  (lambda s, me: s.turn_state.won_bank_auction, "not on a turn you won a Bank auction"),
                  (lambda s, me: s.end_triggered, "not once the game is ending"),
                  (lambda s, me: True, "no auction token or bid available")),
    A.TAKE_LOAN: ((lambda s, me: s.players[me].loans >= C.MAX_LOANS, f"at most {C.MAX_LOANS} loans"),
                  (lambda s, me: True, "no loan cards left")),
    A.REPAY_LOAN: ((lambda s, me: s.players[me].loans == 0, "no loan to repay"),
                   (lambda s, me: True, "can't afford")),
}
FREE_AVAILABLE: dict[CardAction, Why] = {
    A.TAKE_LOAN: lambda s, me: can_take_loans(s, me),
    A.REPAY_LOAN: lambda s, me: can_repay(s, me),
    A.END_TURN: lambda s, me: True,
}


class ActionCatalog:
    def __init__(self, view: PlayerView, decision: Optional[Decision] = None,
                 turn: Optional[TurnTransaction] = None, flow: Optional[FlowRun] = None):
        self.view = view
        self.me = view.viewer
        self.decision = view.pending if decision is None else decision
        self.turn = turn
        self.flow = flow
        self._offered: Optional[list[Move]] = None
        self._scratch: dict[str, FlowRun] = {}

    def blocked(self) -> Optional[str]:
        """Why the player can do nothing at all now, or None."""
        state = self.view.state
        if state.game_over or self.decision is None:
            return "the game is over"
        if self.turn is not None and self.turn.pending_commit:
            return "confirm or undo first"
        if self.decision.actor != self.me:
            return "not your turn"
        return None

    @property
    def offered(self) -> list[Move]:
        if self._offered is None:
            self._offered = [] if self.blocked() else legal_moves(self.view.state)
        return self._offered

    def flows(self) -> list[ActionFlow]:
        """The flows that can make some offered move now."""
        return [flow for flow in FLOWS if any(flow.offers(move) for move in self.offered)]

    def by_action(self) -> dict[CardAction, Availability]:
        blocked = self.blocked()
        state, me = self.view.state, self.me
        open_actions = {flow.action for flow in self.flows()}
        result = {}
        for action in CARD:
            if blocked:
                result[action] = Availability(False, blocked)
            elif not isinstance(self.decision, ChooseAction):
                result[action] = Availability(False, "answer the current decision first")
            elif action in FREE_AVAILABLE:
                result[action] = self._free(action)
            elif action in open_actions:
                result[action] = Availability(True)
            elif state.turn_state.actions_used >= C.ACTIONS_PER_TURN:
                result[action] = Availability(False, "no actions left")
            else:
                reason = next((why for test, why in REASONS.get(action, ()) if test(state, me)), "not possible now")
                result[action] = Availability(False, reason(state, me) if callable(reason) else reason)
        return result

    def _free(self, action: CardAction) -> Availability:
        if FREE_AVAILABLE[action](self.view.state, self.me):
            return Availability(True)
        return Availability(False, next(why for test, why in REASONS[action] if test(self.view.state, self.me)))

    def entries(self) -> list[Entry]:
        """Every flow that can start now, then the free moves."""
        entries = [Entry(flow.action, flow.name, flow.name) for flow in self.flows()]
        if not self.blocked() and isinstance(self.decision, ChooseAction):
            entries += [Entry(action, FREE_LABELS[action], move=FREE_MOVES[action])
                        for action in FREE_MOVES if self._free(action).available]
        return entries

    def run(self, entry: Entry) -> FlowRun:
        """Starts the entry's flow on this view (the running flow itself for the current entry)."""
        if entry.current and self.flow is not None:
            return self.flow
        flow = next(f for f in FLOWS if f.name == entry.flow)
        return FlowRun(flow, self.view, entry.prefill, offered=self.offered)

    def _start(self, flow: ActionFlow) -> FlowRun:
        if flow.name not in self._scratch:
            self._scratch[flow.name] = FlowRun(flow, self.view, offered=self.offered)
        return self._scratch[flow.name]

    def at_zone(self, zone: ZoneId) -> list[Entry]:
        """The entries that involve this board place, with the choice it implies filled in."""
        entries = []
        if self.flow is not None and zone in self._current_zones():
            entries.append(self._current())
        for flow in self.flows():
            run = self._start(flow)
            found = len(entries)
            for done in flow.steps[:run.index]:  # choices that filled themselves in
                if isinstance(done, Choose) and done.field in run.auto and zone in done.zones(run, run.choices[done.field]):
                    value = run.choices[done.field]
                    entries.append(Entry(flow.action, f"{flow.name}: {done.text(run, value)}", flow.name,
                                         ((done.field, value),)))
            step = run.step
            if isinstance(step, Choose):
                for value in run.options():
                    if zone in step.zones(run, value):
                        entries.append(Entry(flow.action, f"{flow.name}: {step.text(run, value)}", flow.name,
                                             ((step.field, value),)))
            elif (isinstance(step, Place) and len(entries) == found  # not again after its filled-in choice
                  and any(self._touches(run, end, zone) for p in run.patterns() for end in (p.src, p.dst))):
                entries.append(Entry(flow.action, flow.name, flow.name))
        return list(dict.fromkeys(entries))

    def _touches(self, run: FlowRun, end, zone: ZoneId) -> bool:
        draft = run.draft
        return (end.kind is zone.kind and (end.keys is None or zone.key in end.keys)
                and owner_fits(end.owner, draft.preview, self.me, draft.decision, zone.owner, run.choices))

    def _current(self) -> Entry:
        flow = self.flow.flow
        return Entry(flow.action, flow.name, flow.name, tuple(self.flow.prefill.items()), current=True)

    def choices(self, entry: Entry) -> list[Entry]:
        """The entry split by its flow's first choice: one entry per option, with that option
        filled in (a single one if it filled itself in). A free move, a flow without a choice or
        a choice of an amount stays one entry."""
        if entry.flow is None or entry.prefill or entry.current:
            return [entry]
        run = self.run(entry)
        first = next((step for step in run.flow.steps if isinstance(step, Choose)), None)
        if first is None:
            return [entry]
        if first.field in run.choices:
            values = [run.choices[first.field]]
        elif run.step is first and not isinstance(run.options(), range):
            values = list(run.options())
        else:
            return [entry]
        return [Entry(entry.action, f"{run.flow.name}: {first.text(run, value)}", run.flow.name,
                      ((first.field, value),)) for value in values]

    def flow_zones(self) -> set[ZoneId]:
        """The board places of the running flow's current step: its options' places, or where
        its pieces may come from and go to, and its trays."""
        return self._current_zones() if self.flow is not None else set()

    def _current_zones(self) -> set[ZoneId]:
        run = self.flow
        zones = set(run.staged)
        step = run.step
        if isinstance(step, Choose):
            zones.update(z for v in run.options() for z in step.zones(run, v))
        elif isinstance(step, Place):
            zones.update(z for z in run.draft.drop_zones(run.patterns())
                         if any(self._touches(run, end, z) for p in run.patterns() for end in (p.src, p.dst)))
        return zones

    def for_drag(self, token: Token, src: ZoneId) -> list[Entry]:
        """The entries a drag of this piece from src could start or advance. What the place itself offers comes
        first: a container moved within your store is repriced, though it could move while producing too."""
        entries = []
        if self.flow is not None and self.flow.targets(token, src):
            entries.append(self._current())
        for entry in self.at_zone(src):
            if entry.prefill and not entry.current and self.run(entry).targets(token, src):
                entries.append(entry)
        for flow in self.flows():
            if self._start(flow).targets(token, src):
                entries.append(Entry(flow.action, flow.name, flow.name))
        return list(dict.fromkeys(entries))

    def targets(self, token: Token, src: ZoneId) -> list[ZoneId]:
        """Every zone a drag of this piece may be dropped on, over all the entries it could start."""
        zones: dict[ZoneId, None] = {}
        for entry in self.for_drag(token, src):
            zones.update(dict.fromkeys(self.run(entry).targets(token, src)))
        return list(zones)
