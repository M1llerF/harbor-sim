"""Keyboard play: the fourth way to drive the running FlowRun, with one scheme everywhere.

`KEYS` is the binding table. Each row names keys, the modes it works in, a command and the hint
shown in the move panel. The mode comes from the session and the current flow step alone:
- IDLE: your decision, no action running: the card's letters start actions,
- CHOOSE: a Choose step with options (arrows or digits pick, Enter chooses),
- AMOUNT: a Choose step over a range of amounts (type it, Enter sets it),
- PRICE: a Place step whose pieces go onto your price lots (a digit is the price),
- PICK: a Place step whose pieces go to one place each (a digit or Space selects, Enter takes them),
- WAIT: nothing to choose: a rival's turn (Space goes on to the next move), or yours awaits its
  confirmation in the panel, which takes the keys.
`KeyboardController.key(event)` finds the row and runs its command on the shared `Selection`
and the app's own entry points (`start_entry`, `flow_op`, `end_turn`, `undo`), the same ones
the card, board clicks and drags use. There are no per-action handlers."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

from ..decisions import ChooseAction
from ..interact.flow_run import CardAction, Choose, Place

A = CardAction
MORE = {A.SAIL: A.HARBOR_PURCHASE}      # a ship that has just docked buys as part of its trip


class Mode(str, Enum):
    WAIT = "wait"
    IDLE = "idle"
    CHOOSE = "choose"
    AMOUNT = "amount"
    PRICE = "price"
    PICK = "pick"


M = Mode
FLOWING = frozenset({M.CHOOSE, M.AMOUNT, M.PRICE, M.PICK})
PLACING = frozenset({M.PRICE, M.PICK})
STARTING = frozenset({M.IDLE, M.CHOOSE}) | PLACING      # an open purchase ends when something else is started
SHIFT, CONTROL = 0x1, 0x4
DIGITS = tuple(str(d) for d in range(10)) + tuple(f"KP_{d}" for d in range(10))


@dataclass(frozen=True)
class Key:
    keys: tuple[str, ...]
    modes: frozenset
    command: str
    arg: Any = None
    shift: bool = False
    ctrl: bool = False
    hint: str = ""      # shown in the move panel while the row applies ({prices} and {options} are filled in)


def _letters(action: CardAction, letter: str) -> Key:
    return Key((letter,), STARTING, "action", action)


KEYS: tuple[Key, ...] = (
    Key(("space",), frozenset({M.WAIT}), "next", True, shift=True),
    Key(("space",), frozenset({M.WAIT}), "next", False),
    Key(DIGITS, frozenset({M.CHOOSE}), "digit", hint="1-{options} choose"),
    Key(("Up", "Left"), frozenset({M.CHOOSE}), "move", -1, hint="Up/Down highlight"),
    Key(("Down", "Right", "Tab"), frozenset({M.CHOOSE}), "move", 1),
    Key(("Tab",), frozenset({M.CHOOSE}), "move", -1, shift=True),
    Key(("Return", "KP_Enter"), frozenset({M.CHOOSE}), "enter", hint="Enter choose"),
    Key(DIGITS, frozenset({M.AMOUNT}), "digit", hint="type the amount"),
    Key(("Up",), frozenset({M.AMOUNT}), "adjust", 1, hint="Up/Down one more or less"),
    Key(("Down",), frozenset({M.AMOUNT}), "adjust", -1),
    Key(("Return", "KP_Enter"), frozenset({M.AMOUNT}), "enter", hint="Enter set"),
    Key(DIGITS, frozenset({M.PRICE}), "digit", hint="{prices} price"),
    Key(DIGITS, frozenset({M.PICK}), "digit", hint="{picks} select"),
    Key(("Left",), PLACING, "move", -1, hint="Left/Right container"),
    Key(("Right",), PLACING, "move", 1),
    Key(("Tab", "Down"), PLACING, "jump", 1, hint="Tab next place"),
    Key(("Tab",), PLACING, "jump", -1, shift=True),
    Key(("Up",), PLACING, "jump", -1),
    Key(("space",), PLACING, "toggle", hint="Space select"),
    Key(("Left",), PLACING, "extend", -1, shift=True, hint="Shift+arrow more"),
    Key(("Right",), PLACING, "extend", 1, shift=True),
    Key(("a",), PLACING, "all", ctrl=True, hint="Ctrl+A all here"),
    Key(("Return", "KP_Enter"), frozenset({M.PICK}), "enter", hint="Enter take them"),
    Key(("Return", "KP_Enter"), frozenset({M.PRICE}), "enter", hint="Enter done"),
    Key(("BackSpace",), FLOWING, "back", hint="Backspace undo"),
    Key(("Escape",), FLOWING, "escape", hint="Esc cancel"),
    _letters(A.BUILD, "b"), _letters(A.PRODUCE, "p"), _letters(A.FACTORY_PURCHASE, "f"),
    _letters(A.HARBOR_PURCHASE, "h"), _letters(A.SAIL, "s"), _letters(A.REPRICE, "r"), _letters(A.CALL_BANK, "c"),
    _letters(A.LOAD, "l"),
    Key(("b", "p", "f", "h", "s", "r", "c", "l"), frozenset({M.IDLE}), "noop",
        hint="B build, P produce, F factory buy, H harbor buy, S sail, R reprice, C call Bank, L load"),
    Key(("plus", "equal", "KP_Add"), STARTING, "action", A.TAKE_LOAN, hint="+/- loan"),
    Key(("minus", "KP_Subtract"), STARTING, "action", A.REPAY_LOAN),
    Key(("e",), STARTING, "action", A.END_TURN, hint="E end turn"),
    Key(("BackSpace",), frozenset({M.IDLE}), "undo", hint="Backspace undo"),
    Key(("g",), frozenset(M), "log"),
    Key(("m",), frozenset(M), "menu"),
)


class KeyboardController:
    """Reads the current step, keeps the option highlight and the typed amount, and runs the
    commands of `KEYS` on the app's selection and entry points."""

    def __init__(self, app):
        self.app = app
        self.option = 0      # the highlighted option of a Choose step
        self.amount = ""     # digits typed for an amount
        self._step: Optional[tuple] = None

    def mode(self) -> Mode:
        session = self.app.session
        if session is None or not session.human_to_move or session.pending_commit or self.app.holding:
            return M.WAIT
        flow = session.flow
        if flow is None:
            return M.IDLE if isinstance(session.state.pending, ChooseAction) else M.WAIT
        self._follow(flow)
        if isinstance(flow.step, Choose):
            return M.AMOUNT if isinstance(flow.options(), range) else M.CHOOSE
        if isinstance(flow.step, Place) and self.app.selection.cursor is not None and self.app.selection.pricing():
            return M.PRICE
        return M.PICK

    def _follow(self, flow) -> None:
        """A new step starts with its first option highlighted and no amount typed."""
        step = (flow, flow.index, len(flow._history))      # (the flow itself: a number could come back with the next one)
        if step != self._step:
            self._step, self.option, self.amount = step, 0, ""

    def rows(self, mode: Mode) -> list[Key]:
        return [row for row in KEYS if mode in row.modes]

    def hint(self) -> str:
        mode = self.mode()
        if mode is M.WAIT:
            return ""
        fill = {"prices": _span(self.app.selection.prices()), "picks": _span(sorted(self.app.selection.by_digit())), "options": len(self._options())}
        dead = ("back", "escape") if self.app.must_answer else ()
        hints = [row.hint.format(**fill) for row in self.rows(mode) if row.hint and row.command not in dead]
        return ", ".join(dict.fromkeys(hints))

    def digits_text(self) -> str:
        """What the digits do in a placing step, or which option Enter takes, for the flow bar."""
        mode, selection = self.mode(), self.app.selection
        options = self._options()
        if options:
            return f"Enter: {self.app.session.flow.short(options[min(self.option, len(options) - 1)])}"
        if mode is M.PRICE and selection.prices():
            return f"{_span(selection.prices())} set the price"
        if mode is M.PICK and selection.pickable:
            return f"{_span(sorted(selection.by_digit()))} pick" + (" by price" if selection.by_price else "")
        return ""

    def key(self, event) -> Optional[str]:
        """The window's key handler: runs the matching row, and returns "break" when one matched."""
        mode = self.mode()
        name = event.keysym if len(event.keysym) > 1 else event.keysym.lower()
        state = getattr(event, "state", 0)
        shift, ctrl = bool(state & SHIFT), bool(state & CONTROL)
        for row in self.rows(mode):
            if name in row.keys and row.ctrl == ctrl and (row.shift == shift or not row.shift and name.isalnum()):
                getattr(self, "_" + row.command)(row.arg, name)
                self.app.show_keys()
                return "break"
        return None

    def _options(self) -> list:
        flow = self.app.session.flow if self.app.session else None
        if flow is None or not isinstance(flow.step, Choose):
            return []
        options = flow.options()
        return [] if isinstance(options, range) else list(options)

    def _next(self, arg, name) -> None:
        self.app.next(whole_turn=arg)

    def _noop(self, arg, name) -> None:
        pass

    def _log(self, arg, name) -> None:
        self.app.chrome.open_log(self.mode() is M.WAIT and not self.app.chrome.log_open)

    def _menu(self, arg, name) -> None:
        self.app.chrome.open_menu()

    def _move(self, delta: int, name) -> None:
        if self.mode() is M.CHOOSE:
            count = len(self._options())
            self.option = (self.option + delta) % count if count else 0
        else:
            self.app.selection.step(delta)

    def _jump(self, delta: int, name) -> None:
        self.app.selection.jump(delta)

    def _extend(self, delta: int, name) -> None:
        self.app.selection.extend(delta)

    def _toggle(self, arg, name) -> None:
        selection = self.app.selection
        selection.toggle(selection.cursor)

    def _all(self, arg, name) -> None:
        self.app.selection.select_all()

    def _adjust(self, delta: int, name) -> None:
        options = self.app.session.flow.options()
        value = int(self.amount) if self.amount else options[0]
        self.amount = str(max(options[0], min(options[-1], value + delta)))

    def _digit(self, arg, name) -> None:
        digit = int(name[-1])
        mode = self.mode()
        if mode is M.CHOOSE:
            options = self._options()
            if not 1 <= digit <= len(options):
                self.app.message(f"Choose 1 to {len(options)}.")
                return
            self.option = digit - 1
            self.app.flow_op("choose", options[digit - 1])
        elif mode is M.AMOUNT:
            self.amount = (self.amount + str(digit)).lstrip("0") or "0"
        elif mode is M.PRICE:
            self.app.move_selection(price=digit)
        else:
            self._pick(digit)

    def _pick(self, digit: int) -> None:
        """A picking step: the next container on the lot of this price joins the selection. Once all of them
        are in it, they leave it. (Enter then takes the selection, as one step.)"""
        selection = self.app.selection
        found = selection.by_digit()
        items = found.get(digit)
        if not items:
            self.app.message(f"Press {_span(sorted(found))}." if found else "Nothing to take here now.")
            return
        item = next((item for item in items if item not in selection.chosen), None)
        for changed in [item] if item is not None else items:
            selection.toggle(changed)
        selection.set_cursor(item or items[0])
        self.app.sync_held()

    def _enter(self, arg, name) -> None:
        mode = self.mode()
        flow = self.app.session.flow
        if mode is M.CHOOSE:
            options = self._options()
            if options:
                self.app.flow_op("choose", options[min(self.option, len(options) - 1)])
        elif mode is M.AMOUNT:
            options = flow.options()
            amount = int(self.amount) if self.amount else options[0]
            if amount in options:
                self.app.flow_op("choose", amount)
            else:
                self.amount = ""
                self.app.message(f"Choose ${options[0]} to ${options[-1]}.")
        elif mode is M.PICK:
            self.app.take_selection()
        else:
            self.app.flow_op("done")

    def _back(self, arg, name) -> None:
        if self.mode() is M.AMOUNT and self.amount:
            self.amount = self.amount[:-1]
            return
        flow = self.app.session.flow
        self.app.flow_op("back" if flow is not None and flow._history else "cancel")

    def _escape(self, arg, name) -> None:
        if self.app.selection.chosen:
            self.app.selection.clear()
            self.app.sync_held()
            return
        if self.amount and self.app.must_answer:
            self.amount = ""
            return
        self.app.flow_op("cancel")

    def _undo(self, arg, name) -> None:
        self.app.undo()

    def _action(self, action: CardAction, name) -> None:
        flow, selection = self.app.session.flow, self.app.selection
        if (flow is not None and isinstance(flow.step, Place) and flow.step.goes_on
                and action in (flow.flow.action, MORE.get(flow.flow.action))):
            if selection.pickable:                    # the same purchase again: on to what is still for sale
                selection.set_cursor(selection.pickable[0])
            else:
                self.app.message("Nothing more to take here. Enter finishes.")
            return
        self.app.start_action(action)


def _span(prices: list[int]) -> str:
    if not prices:
        return "digit"
    if prices == list(range(prices[0], prices[-1] + 1)) and len(prices) > 1:
        return f"{prices[0]}-{prices[-1]}"
    return "/".join(map(str, prices))
