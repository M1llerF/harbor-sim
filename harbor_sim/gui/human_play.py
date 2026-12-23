"""The human's play in the window: what clicks, menus, keys and dialogs start, step, confirm or undo.

`HumanPlay` is a part of the window (app.py), which holds its state. Every way of acting ends in
`_after_human`, which redraws the table and lets the bots carry on."""

from __future__ import annotations

import tkinter as tk
from typing import Optional

from ..decisions import ChooseAction
from ..interact import describe
from ..interact.catalog import Entry
from ..interact.draft import Verdict
from ..interact.flow_run import CardAction, Choose
from .aid import menu_label
from .animate import HUMAN_ANIMATION_MS, HUMAN_SHIP_MS
from .dialogs import ConfirmDialog
from .drag import Selected
from .geometry import Rect
from .keys import Mode
from .select import Item

CTRL, SHIFT = 0x4, 0x1


class HumanPlay:
    def _start_answer(self) -> None:
        """An answer to another player's decision (a bid, reshelving...) opens its flow at once,
        unless it would finish without the human choosing anything."""
        session = self.session
        if (not session.human_to_move or session.pending_commit or session.flow is not None
                or isinstance(session.state.pending, ChooseAction)):
            return
        catalog = session.catalog()
        entries = [entry for entry in catalog.entries() if entry.flow is not None]
        if len(entries) == 1 and not catalog.run(entries[0]).complete:
            session.start_flow(entries[0])

    def start_action(self, action: CardAction) -> Verdict:
        """Starts an action by name (a key; the same entries as the card's panel)."""
        catalog = self.session.catalog()
        found = catalog.by_action().get(action)
        if found is not None and not found.available:
            self.message(f"{action.value}: {found.reason}.")
            return Verdict(False, found.reason)
        if action is CardAction.END_TURN:
            return self.end_turn()
        entries = [entry for entry in catalog.entries() if entry.action is action]
        if not entries:
            self.message(f"{action.value}: not possible now.")
            return Verdict(False, "not possible now")
        return self.start_entry(entries[0])

    def move_selection(self, dst=None, price: Optional[int] = None) -> Verdict:
        """Moves the selected containers (else the highlighted one) to a place, or each onto the
        lot of `price` in its own store, as one step; refused as a whole, with the reason."""
        selection = self.selection
        items = selection.moving()
        if not items:
            self.message("Nothing to move here now.")
            return Verdict(False, "nothing to move")
        if price is not None and price not in set(selection.prices()) | {item.zone.key for item in items}:
            reason = (f"no ${price} lot for {'these containers' if len(items) > 1 else 'this container'}: "
                      f"use {_spans(selection.prices())}")
            self.message(reason[:1].upper() + reason[1:] + ".")
            return Verdict(False, reason)
        return self.flow_op("group", selection.moves(items, dst, price))

    def done(self) -> Verdict:
        """The Done button: in a picking step the selection is the pick, so it is taken first."""
        if self.keys.mode() is Mode.PICK and self.selection.chosen:
            return self.take_selection()
        return self.flow_op("done")

    def drop_group(self, dst) -> Verdict:
        return self.move_selection(dst)

    def take_selection(self) -> Verdict:
        """Enter in a picking step: takes the selected containers (or, if nothing is selected and
        the step still needs one, the highlighted one) to where they go, then finishes the step."""
        flow = self.session.flow
        selection = self.selection
        items = list(selection.chosen)
        minimum = flow.step.minimum(flow) if callable(flow.step.minimum) else flow.step.minimum
        if not items and flow.moved < minimum and selection.cursor is not None:
            items = [selection.cursor]
        if items:
            verdict = self.flow_op("group", selection.moves(items))
            if not verdict or self.session.flow is not flow:
                return verdict
        return self.flow_op("done")

    def band(self, x0: float, y0: float, x1: float, y1: float, state: int = 0) -> None:
        """A box drawn on empty table selects the movable containers whose centres lie in it
        (with Ctrl, adds them to the selection)."""
        box = Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        inside = [item for item, k in self.selection.sprite_of.items()
                  if box.contains(self.renderer.sprites[k].x, self.renderer.sprites[k].y)]
        if not state & CTRL:
            self.selection.clear()
        self.selection.add(inside)
        if inside:
            self.selection.set_cursor(inside[0])
        self.sync_held()

    def sync_held(self) -> None:
        """Keeps click-to-place's held piece in step with the selection, and redraws the marks."""
        chosen = self.selection.chosen
        self.drag.select(Selected(chosen[0].token, chosen[0].zone, tuple(self.selection.all_targets()))
                         if chosen else None)
        self.show_keys()

    def start_entry(self, entry: Entry) -> Verdict:
        """Starts an entry from the card, a board menu or the panel (a free move plays at once)."""
        session = self.session
        played = session.moves_played
        if session.flow is not None and session.flow._history and not entry.current:
            verdict = Verdict(False, "finish or cancel the current action first")
        else:
            verdict = session.start_flow(entry)
        self._after_human(verdict, played)
        return verdict

    def flow_op(self, op: str, *args) -> Verdict:
        played = self.session.moves_played
        verdict = self.session.flow_step(op, *args)
        self._after_human(verdict, played)
        return verdict

    def end_turn(self) -> Verdict:
        """End turn: always confirmed in the dialog that follows."""
        played = self.session.moves_played
        verdict = self.session.request_end_turn()
        self._after_human(verdict, played)
        return verdict

    def confirm(self) -> Verdict:
        """Confirms the turn at a commit point; the bots then carry on."""
        if self.session is None:
            return Verdict(False, "no game")
        verdict = self.session.confirm_commit()
        self._after_human(verdict, self.session.moves_played)
        return verdict

    def back(self) -> Verdict:
        """The confirm dialog's Back: reopens the latest action at its last step."""
        verdict = self.session.back()
        self._after_human(verdict, self.session.moves_played)
        return verdict

    def drop(self, token, src, dst) -> Verdict:
        """A piece placed by click-to-place: the same drop as a drag."""
        played = self.session.moves_played
        verdict = self.session.drop(token, src, dst)
        self._after_human(verdict, played)
        return verdict

    def _after_human(self, verdict: Verdict, played: int) -> None:
        self.holding = False
        if not verdict:
            self.message(verdict.reason[:1].upper() + verdict.reason[1:] + ".")
            self.refresh()
            return
        self.message("")
        self.selection.clear()  # what was selected has moved
        self._hold()                                          # your answer may have moved a rival's turn on
        animate = self.delay.get() > 0
        self.refresh(self.session.last_events if self.session.moves_played > played else (),
                     animation_ms=HUMAN_ANIMATION_MS if animate else 0, ship_ms=HUMAN_SHIP_MS if animate else 0)
        self._go_on()

    def after_drop(self, played: int) -> None:
        self._after_human(Verdict(True), played)

    def undo(self) -> None:
        """Cancels the running action, or takes back the turn's latest move (also the dialog's Undo last)."""
        if self.session and self.session.undo():
            self.message("")
            self.refresh()

    def _refresh_confirm(self) -> None:
        """Opens the confirm dialog at a commit point, and closes it once the turn is confirmed or undone."""
        session = self.session
        if not session.pending_commit:
            self._close_confirm()
            return
        if self.confirm_dialog is not None:
            return
        shown = session.display_state()
        actions = [describe.option_text(move, shown, session.human, session.names) for move in session.turn_moves()]
        self.confirm_dialog = ConfirmDialog(self.root, session.pending_commit, actions, self.confirm,
                                            self.undo, self.back if session.can_back else None)

    def _close_confirm(self) -> None:
        dialog, self.confirm_dialog = self.confirm_dialog, None
        if dialog is not None:
            dialog.destroy()

    def click(self, x: float, y: float, piece: Optional[int], state: int = 0) -> None:
        """A click on the table (no drag): the card, a piece to place, an option's place, or a
        board place's menu of what can be done there. Ctrl+click adds a container to the
        selection or takes it out; Shift+click selects the run from the highlighted one."""
        session = self.session
        if session is None:
            return
        hotspot = self.chrome.hotspot_at(x, y)
        on_piece = piece is not None and self.renderer.sprites[piece].token is not None
        if hotspot is not None and not on_piece:
            self.chrome.click(hotspot, (x, y))
            return
        if getattr(self.scene, "controls", None) is not None and self.scene.controls.contains(x, y) and not on_piece:
            return                                   # the strip, between its buttons
        if self.holding:                             # a click anywhere on the table goes on, like Space
            self.next()
            return
        if not session.human_to_move:
            self.message("Watching the bots." if session.spectating else "Wait for your turn.")
            return
        if session.pending_commit:
            self.message("Confirm or undo your turn first.")
            return
        sprite = self.renderer.sprites[piece] if piece is not None else None
        item = self.selection.item_at(piece)
        if item is not None and state & (CTRL | SHIFT):
            if state & CTRL:
                self.selection.toggle(item)
                self.selection.set_cursor(item)
            else:
                self.selection.range_to(item)
            self.sync_held()
            return
        selected = self.drag.selected
        group = len(self.selection.chosen) > 1
        if selected is not None:
            self.drag.select(None)
            zones = self.scene.zones_at(x, y, self.drawn_state, selected.targets)
            dst = next((zone for zone in zones if zone in selected.targets), None)
            if dst is not None:
                if group:
                    self.move_selection(dst)
                else:
                    self.drop(selected.token, selected.src, dst)
                return
            self.selection.clear()
            if sprite is not None and (sprite.token, sprite.zone) == (selected.token, selected.src):
                self.message("")
                self.show_keys()
                return
        flow = session.flow
        if sprite is not None and flow is not None and flow.targets(sprite.token, sprite.zone):
            self._select(sprite, flow.targets(sprite.token, sprite.zone), item)
            return
        zone = sprite.zone if sprite is not None else self.scene.zone_at(
            x, y, self.drawn_state, list(flow.staged) if flow is not None else ())
        if zone is None:
            return
        if flow is not None and isinstance(flow.step, Choose) and not isinstance(flow.options(), range):
            step = flow.step
            options = [value for value in flow.options() if zone in step.zones(flow, value)]
            if options:
                self.offer([(step.text(flow, v), lambda v=v: self.flow_op("choose", v)) for v in options], (x, y))
                return
        if flow is not None and flow._history:
            self.message("Finish or cancel the current action first, or click a piece to place it.")
            return
        entries = [entry for entry in session.catalog().at_zone(zone) if not entry.current]
        if not entries and sprite is not None:
            targets = session.drag_targets(sprite.token, sprite.zone)
            if targets:
                self._select(sprite, targets)
                return
        if not entries:
            self.message("Nothing to do there now.")
            return
        self.offer([(menu_label(entry), lambda e=entry: self.start_entry(e)) for entry in entries], (x, y))

    def _select(self, sprite, targets, item: Optional[Item] = None) -> None:
        self.selection.only(item)
        self.drag.select(Selected(sprite.token, sprite.zone, tuple(targets)))
        self.message("Now click where it goes.")
        if item is not None:
            self.show_keys()

    def offer(self, rows: list, at: tuple[float, float], force_menu: bool = False) -> None:
        """Runs a single choice at once, or pops up a menu of (label, command) rows at a table point."""
        if len(rows) == 1 and not force_menu:
            rows[0][1]()
            return
        menu = tk.Menu(self.root, tearoff=0)
        for label, command in rows:
            menu.add_command(label=label, command=command)
        self.menu, self.menu_entries = menu, rows
        x, y = self.renderer.to_canvas(*at)
        self.post_menu(menu, self.canvas.winfo_rootx() + int(x - self.canvas.canvasx(0)),
                       self.canvas.winfo_rooty() + int(y - self.canvas.canvasy(0)))

    def post_menu(self, menu: tk.Menu, x: int, y: int) -> None:
        menu.tk_popup(x, y)


def _spans(prices: list[int]) -> str:
    return "/".join(f"${p}" for p in prices) if prices else "another lot"
