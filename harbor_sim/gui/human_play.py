"""The human's play in the window: what clicks, menus, keys and panels start, step, confirm or undo.

`HumanPlay` is a part of the window (app.py), which holds its state. Every way of acting ends in
`_after_human`, which redraws the table and lets the bots carry on."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Optional

from ..decisions import ChooseAction
from ..interact.catalog import Entry
from ..interact.draft import Verdict
from ..interact import reasons, wording
from ..interact.bargains import RISKED
from ..interact.flow_run import CardAction, Choose, Place
from ..interact.reasons import sentence
from ..moves import EndTurn, Sail
from ..state import Location
from ..zones import SUPPLY, Piece, ZoneId, ZoneKind
from .animate import HUMAN_ANIMATION_MS, HUMAN_SHIP_MS
from .dialogs import confirm_turn, question
from .drag import Selected
from .geometry import Rect
from .keys import Mode
from .offers import menu_label
from .panels import Item as MenuItem, Panel, beside
from .room import news
from .select import Item

CTRL, SHIFT = 0x4, 0x1
TAKES = {CardAction.FACTORY_PURCHASE: "Buy", CardAction.HARBOR_PURCHASE: "Buy", CardAction.SAIL: "Take", CardAction.LOAD: "Load",
         CardAction.CALL_BANK: "Bid"}                      # what Done does with a selection, in a word


class HumanPlay:
    warned = None                                          # the action that was told that nothing is chosen in it

    def turn_card(self) -> None:
        """Shows the scoring card of the one at the controls, or covers it (only on a shared screen)."""
        session = self.session
        if session is not None and session.shared and not session.over and session.handing is None:
            session.card_open = not session.card_open
            self.hints.did("card")
            self.chrome.refresh()
            self.gauge.look()
            self.gauge.place()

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
        self.message("This needs your answer first. There is nothing to go back to.")
        return Verdict(False, "This needs your answer first.")

    def start_action(self, action: CardAction) -> Verdict:
        """Starts an action by name (a key, the same entries as the strip's button)."""
        if action is CardAction.END_TURN:
            return self.end_turn()
        catalog = self.session.catalog_ahead()
        found = catalog.by_action().get(action)
        if found is not None and not found.available:
            self.message(sentence(found.reason))
            return Verdict(False, found.reason)
        entries = [entry for entry in catalog.entries() if entry.action is action]
        if not entries:
            self.message("You cannot do that now.")
            return Verdict(False, "You cannot do that now.")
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
            reason = f"There is no ${price} lot in this store. Its prices are {_spans(selection.prices())}."
            self.message(reason)
            return Verdict(False, reason)
        return self.flow_op("group", selection.moves(items, dst, price), skip=skip)

    def done(self) -> Verdict:
        """The Done button: in a picking step the selection is the pick, so it is taken first."""
        if self.keys.mode() is Mode.PICK and self.selection.chosen:
            return self.take_selection()
        return self.flow_op("done")

    def tick(self, item: Optional[Item]) -> None:
        """A container is selected, or let go. One that already lies in the bid, or came aboard just now, is taken back."""
        if item is None:
            return
        if self.selection.returnable(item):
            self.selection.dropped(item.token, item.zone)
            if self.flow_op("place", item.token, item.zone, self.session.flow.draft.origins(item.token, item.zone)[0]):
                self.message(f"Taken back: 1 {item.token.color.value}.")
            return
        self.selection.toggle(item)
        self.selection.set_cursor(item)
        self.sync_held()

    def step_back(self) -> None:
        """The right mouse button, like Esc: one step back."""
        if self.panels.stack:
            self._key(SimpleNamespace(keysym="Escape", state=0))
        elif self.session is not None and self.session.flow is not None:
            self.keys._escape()
        else:
            self.drag.select(None)

    @property
    def done_words(self) -> str:
        """What Done does with the selection."""
        chosen, flow = len(self.selection.chosen), self.session.flow
        if self.takes_nothing:
            return "Buy nothing" if any(item.zone.kind is ZoneKind.HARBOR_LOT for item in self.selection.pickable) else "Load nothing"
        if not chosen or self.keys.mode() is not Mode.PICK:
            return "Done"
        if self.bidding_containers:                        # what is selected joins what lies there already
            return f"Add {chosen}" if self._bid_lacks else f"Bid {flow.taken + chosen}"
        return f"{TAKES.get(flow.flow.action, 'Take')} {chosen}"

    @property
    def _bid_lacks(self) -> int:
        """How many containers the bid still needs, with the selected ones."""
        flow = self.session.flow
        return max(0, flow.step.minimum(flow) - flow.taken - len(self.selection.chosen)) if self.bidding_containers else 0

    @property
    def takes_nothing(self) -> bool:
        """Whether Done would leave without any of what lies there for the ship, in the action that brought it."""
        flow = self.session.flow
        return (flow is not None and isinstance(flow.step, Place) and flow.step.goes_on and flow.step.minimum == 0 and not flow.taken
                and not self.selection.chosen and bool(self.selection.pickable))

    def drop_group(self, dst) -> Verdict:
        """The selection was dragged there, so it does not fly there again."""
        return self.move_selection(dst, skip={(item.zone, dst) for item in self.selection.moving()})

    def take_selection(self) -> Verdict:
        """Enter in a picking step: takes the selected containers (or, if nothing is selected and
        the step still needs one, or some are in your hand yet, the highlighted one) to where they go, then finishes the step."""
        flow = self.session.flow
        selection = self.selection
        items = list(selection.chosen)
        minimum = flow.step.minimum(flow) if callable(flow.step.minimum) else flow.step.minimum
        dealing = bool(flow.draft.gestures) and any(z.kind is ZoneKind.IN_HAND and +held for z, held in flow.staged.items())
        if not items and (flow.taken < minimum or dealing) and selection.cursor is not None and not selection.returnable(selection.cursor):
            items = [selection.cursor]
        if items:
            verdict = self.flow_op("group", selection.moves(items))
            if not verdict or self.session.flow is not flow or any(z.kind is ZoneKind.IN_HAND for z in flow.staged):
                return verdict                       # (what stands in the tray now waits for its prices)
        elif self.takes_nothing and self.warned is not flow:
            self.warned = flow
            self.message("You have not chosen a container. Space chooses the one in the frame. Enter again goes on without any.")
            return Verdict(False, "")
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
        elif verdict and flow.complete and flow.followed is not None and not self.session.pending_commit:
            self.message(f"The rest went to ${flow.followed} too.")
        return verdict

    def end_turn(self) -> Verdict:
        """End turn: always confirmed in the panel that follows."""
        if self.must_answer:
            return self._answer_first()
        if self.beginning is not None:
            self.message("Your turn has just begun. Press END TURN again to end it.")
            return Verdict(False, "your turn has just begun")
        played = self.session.moves_played
        self.hints.did("end")
        verdict = self.session.request_end_turn()
        self._after_human(verdict, played)
        return verdict

    def confirm(self) -> Verdict:
        """Confirms the turn at a commit point. The bots then carry on."""
        if self.session is None:
            return Verdict(False, "no game")
        broken = self.session.breaking() if self.session.pending_commit else []
        if broken:
            self._ask_twice(broken, self._confirm)
            return Verdict(False, "this breaks a promise")
        return self._confirm()

    def _confirm(self) -> Verdict:
        verdict = self.session.confirm_commit()
        self._after_human(verdict, self.session.moves_played)
        return verdict

    def _ask_twice(self, fates: list, then) -> None:
        """Whether the person means to break their word. Enter goes back."""
        session = self.session
        companies = session.companies
        lines = [f"You promised {companies[fate.other]} that you would {wording.will(fate.term, companies)}. "
                 + (f"If your bid is higher than {companies[fate.term.seat]}'s, you break your word." if fate.kind == RISKED
                    else "This breaks your word.") for fate in fates]
        let_down = list(dict.fromkeys(companies[fate.other] for fate in fates if fate.other not in session.humans))
        after = f" {' and '.join(let_down)} will trust you less." if let_down else ""
        self.panels.open(question(" ".join(lines) + f" Everyone will see it.{after}", "Break it", then, "Go back"))

    def _break_word(self, move) -> None:
        played = self.session.moves_played
        self._after_human(self.session.break_word(move), played)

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
            self.message(sentence(verdict.reason))
            self.refresh()
            held, self.session.tempted = self.session.tempted, None
            if held is not None:
                self._ask_twice(held[0], lambda: self._break_word(held[1]))
            return
        self.message(self._outcome() if self.session.moves_played > played and self.session.turn is not None else "")
        self.selection.clear()  # what was selected has moved
        self._hold()                                          # your answer may have moved a rival's turn on
        animate = self.delay.get() > 0
        self.refresh(self.session.last_events if self.session.moves_played > played else (), skip,
                     animation_ms=HUMAN_ANIMATION_MS if animate else 0, ship_ms=HUMAN_SHIP_MS if animate else 0)
        self._go_on()

    def _outcome(self) -> str:
        """What the move just made has changed, where the table alone does not say it."""
        session = self.session
        moves = session.turn_moves()
        before = session.breaking(but=1) if session.pending_commit is None else []
        broken = [fate for fate in session.breaking() if fate not in before] if session.pending_commit is None else []
        if broken:
            said = " and ".join(f"{session.companies[fate.other]}: {wording.will(fate.term, session.companies)}" for fate in broken)
            return f"That breaks your promise to {said}. UNDO takes it back."
        if moves and moves[-1] == Sail(Location.OCEAN) and session.pending_commit is None:
            return "Your ship is at sea now. To go on to a harbor, the Bank or the island, sail again. That is another action."
        if (moves and isinstance(moves[-1], Sail) and moves[-1].to is Location.HARBOR and moves[-1].anchor is None
                and session.state.players[moves[-1].owner].board.harbor_district.used()):
            return "Your ship is in the harbor. You have bought nothing here yet. BUY-H is another action."
        return news(session.last_events, session.state, session.human)

    def after_drop(self, played: int, token, src, dst) -> None:
        self.selection.dropped(token, dst)
        building = token.piece in (Piece.FACTORY, Piece.WAREHOUSE)
        flow = self.session.flow
        lies = {g.dst for g in flow.draft.gestures[-1:]} if flow is not None else set()   # (dropped anywhere on the Bank's counter)
        self._after_human(Verdict(True), played, {(SUPPLY if building else src, zone) for zone in (dst, *lies)})

    def undo(self) -> None:
        """Takes back the running action's latest step, or the turn's latest move."""
        if self.must_answer:
            self._answer_first()
        elif self.session:
            undone = self.session.undo()
            self.message(undone.reason)
            if undone:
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
        if self.tutorial is not None and self.tutorial.click(x, y):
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
        if self.own_at(x, y):
            self.own_deals()
            return
        if self.answer_first():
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
            if state & SHIFT:
                self.selection.range_to(item)
                self.sync_held()
            else:
                self.tick(item)
            self.message(self.next_click())
            return
        selected = self.drag.selected
        group = len(self.selection.chosen) > 1
        flow = session.flow
        if selected is not None:
            dst = None
            if item is not None:                     # another piece: its place, if that is meant, or it joins the selection
                dst = sprite.zone if sprite.zone in selected.targets else None
            elif sprite is None or sprite.zone != selected.src:
                dst = self.drag._landing(x, y, selected.targets)
            if dst is not None:
                self.drag.select(None)
                if group:
                    self.move_selection(dst)
                else:
                    self.drop(selected.token, selected.src, dst)
                return
        if item is not None:
            self.tick(item)
            self.message(self.next_click())
            return
        if (sprite is None or sprite.token is None) and self._click_lit(x, y):
            return
        chosen = tuple(self.selection.chosen)
        if selected is not None:
            self.drag.select(None)
            self.selection.clear()
            if sprite is not None and (sprite.token, sprite.zone) == (selected.token, selected.src):
                self.message("")
                self.show_keys()
                return
        if sprite is not None and flow is not None and flow.targets(sprite.token, sprite.zone):
            self._select(sprite, flow.targets(sprite.token, sprite.zone))
            return
        zone = sprite.zone if sprite is not None else self.scene.zone_at(
            x, y, self.drawn_state, list(flow.staged) if flow is not None else ())
        if zone is None:
            return
        if flow is not None and flow.can_switch(zone):
            self.flow_op("switch", zone)
            return
        if flow is not None and isinstance(flow.step, Choose) and not isinstance(flow.options(), range):
            step = flow.step
            options = [value for value in flow.options() if zone in step.zones(flow, value)]
            if options:
                self.offer([(step.text(flow, v), lambda v=v: self.flow_op("choose", v)) for v in options], (x, y))
                return
        why = (reasons.beside(flow.preview, session.human, flow.flow.action.value, flow.choices.get("seller"), sprite.token, sprite.zone)
               if flow is not None and sprite is not None and sprite.token is not None else "")
        if flow is not None and (why or flow._history) and session.ahead() is None:
            self.message(why or "Finish what you have begun first (Done), or press Cancel.")
            return
        if flow is not None and isinstance(flow.step, Place) and not why and self._in_hand(chosen):
            return
        entries = [entry for entry in session.catalog_ahead().at_zone(zone) if not entry.current]
        if not entries and sprite is not None:
            targets = session.drag_targets(sprite.token, sprite.zone)
            if targets:
                self._select(sprite, targets)
                return
        if not entries:
            self.message(why or self.why_not(zone, sprite))
            return
        replaces_an_action = flow is not None
        missed_a_piece = sprite is None and entries[0].action is CardAction.REPRICE
        self.offer([(menu_label(entry), lambda e=entry: self._start_with(e, sprite)) for entry in entries], (x, y),
                   force_menu=replaces_an_action or missed_a_piece)

    def _in_hand(self, chosen) -> bool:
        """A click on a place that is not lit, with containers chosen or new goods to price: what is missing is said, and
        no other action comes up. What was chosen stays chosen."""
        if chosen:
            self.selection.add(chosen)
            self.sync_held()
            self.message(self.next_click())
        elif any(z.kind is ZoneKind.IN_HAND and +held for z, held in self.session.flow.staged.items()):
            self.message("Give your goods a price first: click one of the lit lots.")
        else:
            return False
        return True

    def _click_lit(self, x: float, y: float) -> bool:
        """A click on a lit lot, beside its containers: it means the nearest one. New goods get the price of the lot."""
        flow = self.session.flow
        if flow is None or not isinstance(flow.step, Place):
            return False
        zone, cursor = self.scene.zone_at(x, y, self.drawn_state, list(flow.staged)), self.selection.cursor
        if (cursor is not None and cursor.zone.kind is ZoneKind.IN_HAND and not self.selection.chosen
                and self.keys.mode() is Mode.PRICE and zone in self.selection.targets(cursor)):
            self.move_selection(zone)
            return True
        item = self.selection.nearest(zone, x, y) if zone is not None else None
        if item is not None:
            self.tick(item)
            self.message(self.next_click())
        return item is not None

    def next_click(self) -> str:
        """What to do with what is selected now, for somebody who plays with the mouse."""
        if not self.selection.chosen:
            return self.message_text
        if self._bid_lacks:
            return f"The bid needs {self._bid_lacks} more. Click another container in your stores."
        goes = "it goes" if len(self.selection.chosen) == 1 else "they go"
        return f"Click where {goes}, or press {self.done_words}." if self.keys.mode() is Mode.PICK else f"Now click where {goes}."

    def why_not(self, zone, sprite=None) -> str:
        """Why nothing can be done at a place, or with a piece there."""
        session = self.session
        state = session.state if session.flow is None else session.flow.preview
        if sprite is not None and sprite.zone == SUPPLY and sprite.token is not None:
            home = {Piece.FACTORY: ZoneKind.FACTORY_TRACK, Piece.WAREHOUSE: ZoneKind.WAREHOUSE_TRACK,
                    Piece.CONTAINER: ZoneKind.FACTORY_LOT}.get(sprite.token.piece)
            return reasons.drop(state, session.human, sprite.token, SUPPLY, ZoneId(home, session.human)) if home else ""
        return reasons.place(state, session.human, zone)

    def why_here(self, x: float, y: float) -> str:
        """What the pointer rests on, if it is a place or a piece that refuses: the reason."""
        session = self.session
        if (session is None or not session.human_to_move or session.pending_commit or self.scene is None or self.panels.stack
                or self.scene.controls.contains(x, y) and self.renderer.sprite_at(x, y) is None):
            return ""
        flow = session.flow
        if flow is not None and session.ahead() is None or not isinstance(session.state.pending, ChooseAction):
            return ""                                    # (in the middle of an action its own places are lit)
        index = self.renderer.sprite_at(x, y)
        sprite = self.renderer.sprites[index] if index is not None else None
        zone = sprite.zone if sprite is not None else self.scene.zone_at(x, y, self.drawn_state)
        if flow is not None and (self.selection.item_at(index) is not None or zone is not None and self.selection.nearest(zone, x, y) is not None):
            return ""                                    # (it can be chosen)
        if zone is None or zone.kind in (ZoneKind.DOCK, ZoneKind.PURSE):
            return ""                                    # (open water says nothing until it is clicked)
        if sprite is not None and session.drag_targets(sprite.token, sprite.zone) or session.catalog_ahead().at_zone(zone):
            return ""
        return self.why_not(zone, sprite)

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
        self.message(self.next_click() if item is not None else "Now click the Bank lot that you want to bid for."
                     if sprite.token.piece is Piece.AUCTION_TOKEN else "Now click where it goes.")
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
        self.menu = self.move_menu = menu
        self.menu_entries = rows
        self.post_menu(menu, at)

    def post_menu(self, menu: Panel, at: tuple[float, float]) -> None:
        self.panels.open(menu)


def _spans(prices: list[int]) -> str:
    return "/".join(f"${p}" for p in prices) if prices else "another lot"
