"""The human's play in the window: what clicks, menus, keys and panels start, step, confirm or undo.

`HumanPlay` is a part of the window (app.py), which holds its state. Every way of acting ends in
`_after_human`, which redraws the table and lets the bots carry on."""

from __future__ import annotations

from typing import Optional

from ..decisions import ChooseAction, ChooseBid, ChooseRunoffBid
from ..interact.catalog import Entry
from ..interact.draft import Verdict
from ..interact.flow_run import CardAction, Choose
from ..moves import EndTurn
from ..zones import SUPPLY, Piece, ZoneKind
from .animate import HUMAN_ANIMATION_MS, HUMAN_SHIP_MS
from .dialogs import confirm_turn
from .drag import Selected
from .geometry import Rect
from .keys import Mode
from .offers import menu_label
from .panels import Item as MenuItem, Panel, beside
from .select import Item

CTRL, SHIFT = 0x4, 0x1


class HumanPlay:
    def turn_card(self) -> None:
        """Shows the scoring card of the one at the controls, or covers it (only on a shared screen)."""
        session = self.session
        if session is not None and session.shared and not session.over:
            session.card_open = not session.card_open
            self.chrome.refresh()
            self.gauge.look()
            self.gauge.place()

    def _call(self) -> None:
        """On a shared screen: says whose decision it is, once the controls have changed hands."""
        session = self.session
        if not session.human_to_move:
            self.called = None
        elif session.shared and session.human != self.called:
            self.called = session.human
            bid = isinstance(session.state.pending, (ChooseBid, ChooseRunoffBid))
            self.message(f"{session.names[session.human]}, " + ("make your secret bid. Everyone else, look away." if bid else
                                                                "it is your turn." if isinstance(session.state.pending, ChooseAction)
                                                                else "this is for you to decide."))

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

    @property
    def must_answer(self) -> bool:
        """Whether an answer to another player is due and nothing is entered yet: there is nothing to cancel or undo."""
        session = self.session
        return (session is not None and session.flow is not None and not session.flow._history and session.human_to_move
                and not isinstance(session.state.pending, ChooseAction)
                and sum(entry.flow is not None for entry in session.catalog().entries()) == 1)

    def _answer_first(self) -> Verdict:
        self.message("This needs your answer first.")
        return Verdict(False, "this needs your answer first")

    def start_action(self, action: CardAction) -> Verdict:
        """Starts an action by name (a key, the same entries as the strip's button)."""
        if action is CardAction.END_TURN:
            return self.end_turn()
        catalog = self.session.catalog_ahead()
        found = catalog.by_action().get(action)
        if found is not None and not found.available:
            self.message(f"{action.value}: {found.reason}.")
            return Verdict(False, found.reason)
        entries = [entry for entry in catalog.entries() if entry.action is action]
        if not entries:
            self.message(f"{action.value}: not possible now.")
            return Verdict(False, "not possible now")
        return self.start_entry(entries[0])

    def move_selection(self, dst=None, price: Optional[int] = None, skip=()) -> Verdict:
        """Moves the selected containers (else the highlighted one) to a place, or each onto the
        lot of `price` in its own store, as one step. It is refused as a whole, with the reason."""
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
        return self.flow_op("group", selection.moves(items, dst, price), skip=skip)

    def done(self) -> Verdict:
        """The Done button: in a picking step the selection is the pick, so it is taken first."""
        if self.keys.mode() is Mode.PICK and self.selection.chosen:
            return self.take_selection()
        return self.flow_op("done")

    def drop_group(self, dst) -> Verdict:
        """The selection was dragged there, so it does not fly there again."""
        return self.move_selection(dst, skip={(item.zone, dst) for item in self.selection.moving()})

    def take_selection(self) -> Verdict:
        """Enter in a picking step: takes the selected containers (or, if nothing is selected and
        the step still needs one, the highlighted one) to where they go, then finishes the step."""
        flow = self.session.flow
        selection = self.selection
        items = list(selection.chosen)
        minimum = flow.step.minimum(flow) if callable(flow.step.minimum) else flow.step.minimum
        if not items and flow.taken < minimum and selection.cursor is not None:
            items = [selection.cursor]
        if items:
            verdict = self.flow_op("group", selection.moves(items))
            if not verdict or self.session.flow is not flow or any(z.kind is ZoneKind.IN_HAND for z in flow.staged):
                return verdict                       # (what stands in the tray now waits for its prices)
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
        """Starts an entry from the strip or a menu (a free move plays at once)."""
        played = self.session.moves_played
        verdict = self.session.start_flow(entry)
        self._after_human(verdict, played)
        return verdict

    def flow_op(self, op: str, *args, skip=()) -> Verdict:
        if op in ("back", "cancel") and self.must_answer:
            return self._answer_first()
        played, flow = self.session.moves_played, self.session.flow
        verdict = self.session.flow_step(op, *args)
        self._after_human(verdict, played, skip)
        if verdict and flow.complete and flow.filled and not self.session.pending_commit:
            self.message("You left it to the game: " + ", ".join(
                f"{g.token.color.value} at ${g.dst.key}" for g in flow.filled) + ".")
        return verdict

    def end_turn(self) -> Verdict:
        """End turn: always confirmed in the panel that follows."""
        if self.must_answer:
            return self._answer_first()
        played = self.session.moves_played
        verdict = self.session.request_end_turn()
        self._after_human(verdict, played)
        return verdict

    def confirm(self) -> Verdict:
        """Confirms the turn at a commit point. The bots then carry on."""
        if self.session is None:
            return Verdict(False, "no game")
        verdict = self.session.confirm_commit()
        self._after_human(verdict, self.session.moves_played)
        return verdict

    def back(self) -> Verdict:
        """The confirm panel's Back: on with the turn, or into the latest action again at its last step."""
        session = self.session
        verdict = session.undo() if self._ended_by_hand else session.back()
        self._after_human(verdict, session.moves_played)
        return verdict

    def set_prices(self) -> Verdict:
        """The confirm panel's Set prices: back to the goods that the game priced."""
        verdict = self.session.back_to_prices()
        self._after_human(verdict, self.session.moves_played)
        return verdict

    def undo_last(self) -> None:
        """The confirm panel's Undo last: takes back the latest action, and the End turn that followed it."""
        if self._ended_by_hand and len(self.session.turn.applied) > 1:
            self.session.undo()
        self.undo()

    @property
    def _ended_by_hand(self) -> bool:
        turn = self.session.turn
        return turn is not None and turn.open and isinstance(turn.applied[-1].move, EndTurn)

    def drop(self, token, src, dst) -> Verdict:
        """A piece placed by click-to-place: the same drop as a drag."""
        played = self.session.moves_played
        verdict = self.session.drop(token, src, dst)
        if verdict:
            self.selection.dropped(token, dst)
        self._after_human(verdict, played)
        return verdict

    def _after_human(self, verdict: Verdict, played: int, skip=()) -> None:
        """`skip`: the (from, to) places of pieces that the player's own drag has already moved."""
        self.holding = False
        if not verdict:
            self.message(verdict.reason[:1].upper() + verdict.reason[1:] + ".")
            self.refresh()
            return
        self.message("")
        self.selection.clear()  # what was selected has moved
        self._hold()                                          # your answer may have moved a rival's turn on
        animate = self.delay.get() > 0
        self.refresh(self.session.last_events if self.session.moves_played > played else (), skip,
                     animation_ms=HUMAN_ANIMATION_MS if animate else 0, ship_ms=HUMAN_SHIP_MS if animate else 0)
        self._go_on()

    def after_drop(self, played: int, token, src, dst) -> None:
        self.selection.dropped(token, dst)
        building = token.piece in (Piece.FACTORY, Piece.WAREHOUSE)
        self._after_human(Verdict(True), played, {(SUPPLY if building else src, dst)})

    def undo(self) -> None:
        """Takes back the running action's latest step, or the turn's latest move."""
        if self.must_answer:
            self._answer_first()
        elif self.session and self.session.undo():
            self.message("")
            self.refresh()

    def _refresh_confirm(self) -> None:
        """Opens the confirm panel at a commit point, and closes it once the turn is confirmed or undone."""
        session = self.session
        if not session.pending_commit:
            if self.confirm_panel is not None:
                self.confirm_panel.close()
            self.confirm_panel = None
        elif self.confirm_panel is None:
            back = self.back if session.can_back or self._ended_by_hand else None
            self.confirm_panel = self.panels.open(confirm_turn(session, self.confirm, self.undo_last, back,
                                                                self.set_prices, self._confirm_place))

    def _confirm_place(self, size, edges) -> tuple[int, int]:
        """Beside the human's own board, which stays in sight, and above the controls."""
        return edges[0] + (edges[2] - edges[0]) // 2 - 96, int(self.scene.controls.y0) - size[1] - 8

    def click(self, x: float, y: float, piece: Optional[int], state: int = 0) -> None:
        """A click on the table (no drag): the strip, a piece to place, an option's place, or a
        board place's menu of what can be done there. Ctrl+click adds a container to the
        selection or takes it out. Shift+click selects the run from the highlighted one."""
        session = self.session
        if session is None:
            return
        hotspot = self.chrome.hotspot_at(x, y)
        on_piece = piece is not None and self.renderer.sprites[piece].token is not None
        if hotspot is not None and not on_piece:
            self.chrome.click(hotspot, (x, y))
            return
        if self.scene.controls.contains(x, y) and not on_piece:
            return                                   # the strip, between its buttons
        if self.bubbles.click(x, y):
            return
        rival = self.partner_at(x, y)
        if rival is not None:
            self.bargain(rival)
            return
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
            dst = None
            if item is not None:                     # another piece: its place, if that is meant, or it is taken instead
                dst = sprite.zone if sprite.zone in selected.targets else None
            elif sprite is None or sprite.zone != selected.src:
                dst = self.drag._landing(x, y, selected.targets)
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
        if flow is not None and flow._history and session.ahead() is None:
            self.message("Finish or cancel the current action first, or click a piece to place it.")
            return
        entries = [entry for entry in session.catalog_ahead().at_zone(zone) if not entry.current]
        if not entries and sprite is not None:
            targets = session.drag_targets(sprite.token, sprite.zone)
            if targets:
                self._select(sprite, targets)
                return
        if not entries:
            self.message("Nothing to do there now.")
            return
        replaces_an_action = flow is not None
        missed_a_piece = sprite is None and entries[0].action is CardAction.REPRICE
        self.offer([(menu_label(entry), lambda e=entry: self._start_with(e, sprite)) for entry in entries], (x, y),
                   force_menu=replaces_an_action or missed_a_piece)

    def _start_with(self, entry: Entry, sprite) -> None:
        """Starts an action from the board. The piece that was clicked is in hand if the action can move it."""
        flow = self.session.flow if self.start_entry(entry) else None
        if flow is None or sprite is None or any(zone.kind is ZoneKind.IN_HAND for zone in flow.staged):
            return                                       # (new goods in the tray come first)
        item = next((i for i in self.selection.items if (i.token, i.zone) == (sprite.token, sprite.zone)), None)
        if item is not None:
            self._select(sprite, self.selection.targets(item), item)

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
        def choose(command):
            def go() -> None:
                menu.close()
                command()
            return go
        menu = Panel("", [MenuItem(label, choose(command), str(k) if k < 10 else "")
                          for k, (label, command) in enumerate(rows, start=1)],
                     modal=False, popup=True, place=beside(*at))
        menu.build()
        self.menu, self.menu_entries = menu, rows
        self.post_menu(menu, at)

    def post_menu(self, menu: Panel, at: tuple[float, float]) -> None:
        self.panels.open(menu)


def _spans(prices: list[int]) -> str:
    return "/".join(f"${p}" for p in prices) if prices else "another lot"
