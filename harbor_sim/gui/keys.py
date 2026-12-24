"""Keyboard play: the fourth way to drive the running FlowRun, with one scheme everywhere.

`KEYS` is the binding table. Each row names keys, the modes it works in and a command. The mode comes from
the session and the current flow step alone:
- IDLE: your decision, no action running: letters start actions, or the arrows go along the strip and Enter presses,
- CHOOSE: a Choose step with options (arrows or digits pick, Enter chooses),
- AMOUNT: a Choose step over a range of amounts (type it, Enter sets it),
- PRICE: a Place step whose pieces go onto your price lots (a digit is the price),
- PICK: a Place step whose pieces go to one place each (a digit or Space selects, Enter takes them),
  In both, Shift+arrows select a range as in a spreadsheet, with Ctrl as well to the end of the row (select.py).
- WAIT: nothing to choose: a rival's turn (Space goes on to the next move), or yours awaits its
  confirmation in the panel, which takes the keys.
`KeyboardController.key(event)` finds the row and runs its command on the shared `Selection`
and the app's own entry points (`start_entry`, `flow_op`, `end_turn`, `undo`), the same ones
the buttons, board clicks and drags use. There are no per-action handlers."""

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
ARROWS = (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, -1)), ("Down", (0, 1)))
DIGITS = tuple(str(d) for d in range(10)) + tuple(f"KP_{d}" for d in range(10))


@dataclass(frozen=True)
class Key:
    keys: tuple[str, ...]
    modes: frozenset
    command: str
    arg: Any = None
    shift: bool = False
    ctrl: bool = False


def _letters(action: CardAction, letter: str) -> Key:
    return Key((letter,), STARTING, "action", action)


KEYS: tuple[Key, ...] = (
    Key(("space",), frozenset({M.WAIT}), "next", True, shift=True),
    Key(("space",), frozenset({M.WAIT}), "next", False),
    Key(DIGITS, frozenset({M.CHOOSE}), "digit"),
    Key(("Up", "Left"), frozenset({M.CHOOSE}), "move", -1),
    Key(("Down", "Right", "Tab"), frozenset({M.CHOOSE}), "move", 1),
    Key(("Tab",), frozenset({M.CHOOSE}), "move", -1, shift=True),
    Key(("Return", "KP_Enter"), frozenset({M.CHOOSE}), "enter"),
    Key(DIGITS, frozenset({M.AMOUNT}), "digit"),
    Key(("Up",), frozenset({M.AMOUNT}), "adjust", 1),
    Key(("Down",), frozenset({M.AMOUNT}), "adjust", -1),
    Key(("Right",), frozenset({M.AMOUNT}), "adjust", 5),
    Key(("Left",), frozenset({M.AMOUNT}), "adjust", -5),
    Key(("Return", "KP_Enter"), frozenset({M.AMOUNT}), "enter"),
    Key(DIGITS, frozenset({M.PRICE}), "digit"),
    Key(DIGITS, frozenset({M.PICK}), "digit"),
    *(Key((name,), PLACING, "walk", way) for name, way in ARROWS),
    *(Key((name,), PLACING, "look", way, ctrl=True) for name, way in ARROWS),
    *(Key((name,), PLACING, "extend", way, shift=True) for name, way in ARROWS),
    *(Key((name,), PLACING, "extend", (*way, True), shift=True, ctrl=True) for name, way in ARROWS),
    Key(("Tab",), PLACING, "jump", 1),
    Key(("Tab",), PLACING, "jump", -1, shift=True),
    Key(("space",), PLACING, "toggle"),
    Key(("space",), PLACING, "toggle", ctrl=True),
    Key(("Delete",), PLACING, "take_back"),
    Key(("a",), PLACING, "all", ctrl=True),
    Key(("Return", "KP_Enter"), frozenset({M.PICK}), "enter"),
    Key(("Return", "KP_Enter"), frozenset({M.PRICE}), "enter"),
    Key(("Left", "Up"), frozenset({M.IDLE}), "tool", -1),
    Key(("Right", "Down", "Tab"), frozenset({M.IDLE}), "tool", 1),
    Key(("Tab",), frozenset({M.IDLE}), "tool", -1, shift=True),
    Key(("Return", "KP_Enter"), frozenset({M.IDLE}), "press"),
    Key(("Escape",), frozenset({M.IDLE}), "let_go"),
    Key(("Escape",), frozenset({M.WAIT}), "menu"),
    Key(("BackSpace",), FLOWING, "back"),
    Key(("Escape",), FLOWING, "escape"),
    _letters(A.BUILD, "b"), _letters(A.PRODUCE, "m"), _letters(A.PRODUCE, "p"), _letters(A.FACTORY_PURCHASE, "f"),
    _letters(A.HARBOR_PURCHASE, "h"), _letters(A.SAIL, "s"), _letters(A.REPRICE, "r"), _letters(A.CALL_BANK, "c"),
    _letters(A.LOAD, "l"),
    Key(("b", "m", "p", "f", "h", "s", "r", "c", "l"), frozenset({M.IDLE}), "noop"),
    Key(("plus", "equal", "KP_Add"), STARTING, "action", A.TAKE_LOAN),
    Key(("minus", "KP_Subtract"), STARTING, "action", A.REPAY_LOAN),
    Key(("e",), STARTING, "action", A.END_TURN),
    Key(("BackSpace",), frozenset({M.IDLE}), "undo"),
    Key(("g",), frozenset(M), "log"),
    Key(("v",), frozenset(M), "card"),
    Key(("F10",), frozenset(M), "menu"),
    Key(("t",), frozenset(M), "bargain"),
    Key(("y",), frozenset(M), "answer", "Y"), Key(("n",), frozenset(M), "answer", "N"), Key(("o",), frozenset(M), "answer", "O"),
)
KEY_OF = {row.arg: {"plus": "+", "minus": "-"}.get(row.keys[0], row.keys[0].upper())      # (the first key named for it)
          for row in reversed(KEYS) if row.command == "action"}


class KeyboardController:
    """Reads the current step, keeps the option highlight and the typed amount, and runs the
    commands of `KEYS` on the app's selection and entry points."""

    def __init__(self, app):
        self.app = app
        self.option = 0      # the highlighted option of a Choose step
        self.tool = None     # the strip's button that has the keyboard, by its name (none until an arrow is pressed)
        self.amount = ""     # digits typed for an amount
        self.mouse = False   # whether the mouse was used last: the hints then speak of clicks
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

    def digits_text(self) -> str:
        """What the digits do in a placing step, or which option Enter takes, for the flow bar. The same for
        the mouse, if that was used last."""
        mode, selection = self.mode(), self.app.selection
        options = self._options()
        if self.mouse:
            return ("Click a container, then a price" if mode is M.PRICE and selection.prices() else
                    "Click the ones you want" if mode is M.PICK and selection.pickable else "")
        if options and self.missed is None:
            return f"Enter: {self.app.session.flow.short(options[min(self.option, len(options) - 1)])}"
        if mode is M.PRICE and selection.prices():
            return f"{_span(selection.prices())} set the price"
        if mode is M.PICK and selection.pickable:
            return f"{_span(sorted(selection.by_digit()))} pick" + (" by price" if selection.by_price else "")
        return ""

    def key(self, event) -> Optional[str]:
        """The window's key handler: runs the matching row, and returns "break" when one matched."""
        self.mouse = False
        mode = self.mode()
        name = event.keysym if len(event.keysym) > 1 else event.keysym.lower()
        state = getattr(event, "state", 0)
        shift, ctrl = bool(state & SHIFT), bool(state & CONTROL)
        if mode is not M.IDLE:
            self.tool = None
        for row in self.rows(mode):
            if name in row.keys and row.ctrl == ctrl and (row.shift == shift or not row.shift and len(name) == 1):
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

    @property
    def missed(self) -> Optional[tuple[str, str]]:
        """What the highlight stands on, if the choice does not offer it now: its word and the reason."""
        flow = self.app.session.flow if self.app.session else None
        k = self.option - len(self._options())
        return flow.missing()[k] if flow is not None and 0 <= k < len(flow.missing()) else None

    def _next(self, arg, name) -> None:
        self.app.next(whole_turn=arg)

    def _noop(self, arg, name) -> None:
        pass

    def _log(self, arg, name) -> None:
        self.app.chrome.open_log(self.mode() is M.WAIT and not self.app.chrome.log_open)

    def _card(self, arg, name) -> None:
        self.app.turn_card()

    def _bargain(self, arg, name) -> None:
        self.app.next_partner()

    def _answer(self, key: str, name) -> None:
        self.app.answer(key)

    def _menu(self, arg, name) -> None:
        self.app.chrome.open_menu()

    def _move(self, delta: int, name) -> None:
        count = len(self._options())
        self.option = (self.option + delta) % (count + len(self.app.session.flow.missing())) if count else 0
        self.app.message(self.missed[1] if self.missed is not None else "")

    def _tool(self, delta: int, name) -> None:
        """Along the strip's buttons. One that is grey says why."""
        tools = self.app.chrome.tools()
        names = [hot.name for hot in tools]
        if not tools:
            return
        k = names.index(self.tool) + delta if self.tool in names else 0 if delta > 0 else -1
        hot = tools[k % len(tools)]
        self.tool = hot.name
        self.app.message("" if hot.enabled else hot.tip)

    def _let_go(self, arg, name) -> None:
        """Lets go of the button, or of a piece in the hand. With nothing left to let go it opens the menu."""
        if self.tool is None and self.app.drag.selected is None:
            self._menu(arg, name)
            return
        self.tool = None
        self.app.drag.select(None)
        self.app.message("")

    def _press(self, arg, name) -> None:
        hot = next((hot for hot in self.app.chrome.tools() if hot.name == self.tool), None)
        if hot is None:
            self.app.message("Choose an action first: its letter, or the arrows along the buttons below.")
        else:
            self.app.chrome.click(hot, ((hot.rect.x0 + hot.rect.x1) / 2, hot.rect.y0))

    def _look(self, way: tuple, name) -> None:
        self.app.selection.step(*way)

    def _walk(self, way: tuple, name) -> None:
        self.app.selection.step(*way)
        self._carry()

    def _jump(self, delta: int, name) -> None:
        self.app.selection.jump(delta)
        self._carry()

    def _carry(self) -> None:
        if self.app.selection.loose:
            self.app.selection.carry()
            self.app.sync_held()

    def _extend(self, way: tuple, name) -> None:
        self.app.selection.extend(*way)
        self.app.sync_held()

    def _toggle(self, arg, name) -> None:
        self.app.tick(self.app.selection.cursor)

    def _take_back(self, arg, name) -> None:
        item = self.app.selection.cursor
        if item is not None and self.app.selection.returnable(item):
            self.app.tick(item)
        else:
            self.app.message("Only what you have just put into a bid or onto your ship can be taken back like this.")

    def _all(self, arg, name) -> None:
        self.app.selection.select_all()
        self.app.sync_held()

    def _adjust(self, delta: int, name) -> None:
        options = self.app.session.flow.options()
        value = int(self.amount) if self.amount else options[0]
        self.amount = str(max(options[0], min(options[-1], value + delta)))

    def _digit(self, arg, name) -> None:
        digit = int(name[-1])
        mode = self.mode()
        if mode is M.CHOOSE:
            options, missing = self._options(), self.app.session.flow.missing()
            if len(options) < digit <= len(options) + len(missing):
                self.app.message(missing[digit - len(options) - 1][1])
                return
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
            self.app.message((f"There is nothing for ${digit} here. " if found and selection.by_price else "")
                             + (f"Press {_span(sorted(found))}." if found else "Nothing to take here now."))
            return
        item = next((item for item in items if item not in selection.chosen), None)
        for changed in [item] if item is not None else items:
            selection.toggle(changed)
        selection.set_cursor(item or items[0])
        selection.loose = item is not None and selection.chosen == [item]
        self.app.sync_held()

    def _enter(self, arg, name) -> None:
        mode = self.mode()
        flow = self.app.session.flow
        if mode is M.CHOOSE:
            options = self._options()
            if self.missed is not None:
                self.app.message(self.missed[1])
            elif options:
                self.app.flow_op("choose", options[min(self.option, len(options) - 1)])
        elif mode is M.AMOUNT:
            options = flow.options()
            amount = int(self.amount) if self.amount else options[0]
            if amount in options:
                self.app.flow_op("choose", amount)
            else:
                self.amount = ""
                self.app.message(f"You can bid ${options[0]} to ${options[-1]}.")
        elif mode is M.PICK:
            self.app.take_selection()
        else:
            self.app.flow_op("done")

    def _back(self, arg, name) -> None:
        if self.mode() is M.AMOUNT and self.amount:
            self.amount = self.amount[:-1]
            return
        self._step_back()

    def _step_back(self) -> None:
        flow = self.app.session.flow
        self.app.flow_op("back" if flow is not None and flow._history else "cancel")

    def _escape(self, arg=None, name="") -> None:
        """One step back and never more: what is selected, then a typed amount, then the action's last step."""
        if self.app.selection.chosen or self.app.drag.selected is not None:
            self.app.selection.clear()
            self.app.sync_held()
        elif self.amount:
            self.amount = ""
        else:
            self._step_back()

    def _undo(self, arg, name) -> None:
        self.app.undo()

    def _action(self, action: CardAction, name) -> None:
        flow, selection = self.app.session.flow, self.app.selection
        if (flow is not None and isinstance(flow.step, Place) and flow.step.goes_on
                and action in (flow.flow.action, MORE.get(flow.flow.action))):
            if selection.pickable:                    # the same purchase again: on to what is still for sale
                selection.set_cursor(selection.pickable[0])
            else:
                self.app.message("There is nothing more to take here. Enter finishes.")
            return
        self.app.start_action(action)


def _span(prices: list[int]) -> str:
    if not prices:
        return "digit"
    if prices == list(range(prices[0], prices[-1] + 1)) and len(prices) > 1:
        return f"{prices[0]}-{prices[-1]}"
    return "/".join(map(str, prices))
