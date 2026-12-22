"""The main window: `python -m harbor_sim.gui [--demo] [--auto-close] [--skin pixel|photo] [--postscript FILE]`.

The table is drawn in a skin (skins.py: the pixel art by default, or the component photos;
scene.py, renderer.py), centred in the window at the largest
prepared scale that fits. The human acts in three equivalent ways, which all select and fill
in one guided flow through the session's ActionCatalog:
- the player-aid card under their board (aid.py): click a panel;
- the board: click a place for a menu of what can be done there (`at_zone`), or, inside an
  action, click a piece and then where it goes;
- drags (drag.py);
- the keyboard (keys.py): one key table over the same flow steps.
Mouse and keyboard share one selection of containers (select.py), so several move together.
The move panel sits on the table right of the human's board: the status, the current step of
the running action (its prompt, options, Done, Back, Cancel), Undo, End turn and the key hint.
The log, the bot speed and New game sit at the table's bottom left. A turn stays undoable until
it is confirmed in a dialog at a commit point; the bots wait for that."""

from __future__ import annotations

import argparse
import sys
import tkinter as tk
import traceback
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from typing import Optional, Sequence

from ..decisions import ChooseAction
from ..interact import describe
from ..interact.catalog import Entry
from ..interact.draft import Verdict
from ..interact.flows import CardAction, Choose
from ..interact.session import GameConfig, GameSession, load_evolved_params
from ..state import GameState
from .aid import AidCard, Hotspot, availability, hotspot_entries, menu_label
from .animate import plan
from .dialogs import ConfirmDialog, EndDialog, SetupDialog
from .drag import DragController, Selected
from .keys import KeyboardController, Mode
from .renderer import HIGHLIGHT, Renderer
from .scene import Rect, TableScene
from .select import Item, Selection
from .skins import DEFAULT_SKIN, SKINS, resolve

DEMO_DELAY_MS = 15
MAX_ANIMATION_MS = 600
SHIP_ANIMATION_MS = 1600  # a sail turns and docks, so it may take longer, within the bot delay
HUMAN_ANIMATION_MS = 350
HUMAN_SHIP_MS = 1100
FLOW_DASH = (6, 4)
CURSOR = "#ffffff"
CHOSEN = "#3fd0ff"
CTRL, SHIFT = 0x4, 0x1


class HarborApp:
    def __init__(self, root: tk.Tk, *, delay_ms: int = 600, auto_close: bool = False,
                 postscript: Optional[str] = None, skin: Optional[str] = None):
        self.root = root
        # The look: the one asked for (the default skin if none), or the photos if its images
        # are not built (the note says how to build them).
        self.skin, self.skin_note = resolve(skin)
        if self.skin_note:
            print(self.skin_note, file=sys.stderr)
        self.auto_close = auto_close
        self.postscript = postscript
        self.errors: list[str] = []
        self.session: Optional[GameSession] = None
        self.config: Optional[GameConfig] = None
        self.scene: Optional[TableScene] = None
        self.aid: Optional[AidCard] = None
        self.drawn_state: Optional[GameState] = None
        self.after_id: Optional[str] = None
        self.end_shown = False
        self.log_shown = 0
        self.menu: Optional[tk.Menu] = None                 # the last popup menu
        self.menu_entries: list = []                        # its (label, command) rows, in order
        self.confirm_dialog: Optional[ConfirmDialog] = None
        self.hovered: Optional[Hotspot] = None
        self.selection = Selection()
        self.keys = KeyboardController(self)
        self.evolved, self.evolved_note = load_evolved_params()
        self.delay = tk.IntVar(value=delay_ms)
        self.paused = tk.BooleanVar(value=False)
        # Tk scales fonts with the screen DPI but not pixel sizes; `ui_zoom` scales the rest to match.
        self.ui_zoom = max(1.0, root.winfo_fpixels("1i") / 96)
        root.title("Harbor Sim")
        width = root.winfo_screenwidth() - 20
        height = root.winfo_screenheight() - int(80 * self.ui_zoom)
        root.geometry(f"{width}x{height}+5+0")
        root.minsize(int(900 * self.ui_zoom), int(600 * self.ui_zoom))
        root.report_callback_exception = self.on_error
        self._build()
        root.bind("<Key>", self.keys.key)

    def px(self, pixels: float) -> int:
        return int(pixels * self.ui_zoom)

    def _build(self) -> None:
        self._build_table(self.root).grid(row=0, column=0, sticky="nsew")
        self.move_panel = self._build_move(self.canvas)
        self.side_panel = self._build_side(self.canvas)
        self.root.rowconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)

    def _build_table(self, master: tk.Misc) -> ttk.Frame:
        frame = ttk.Frame(master)
        self.canvas = tk.Canvas(frame, highlightthickness=0, takefocus=1)
        self.vertical = ttk.Scrollbar(frame, orient="vertical", command=self.canvas.yview)
        self.horizontal = ttk.Scrollbar(frame, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self.vertical.set, xscrollcommand=self.horizontal.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.canvas.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-e.delta // 120, "units"))
        self.canvas.bind("<Configure>", self._fit_table)
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Leave>", lambda _: self._show_tip(None))
        self.renderer = Renderer(self.canvas, skin=self.skin)
        self.drag = DragController(self.renderer, self)
        self.animator = self.drag.animator
        return frame

    def _build_move(self, master: tk.Misc) -> ttk.Frame:
        """The move panel, placed on the table right of the human's board (`scene.panel`)."""
        move = ttk.LabelFrame(master, text="Your move", padding=4)
        self.status = ttk.Label(move, text="", font=("Segoe UI", 9, "bold"))
        self.status.pack(fill="x")
        self.summary = ttk.Label(move, text="")
        self.summary.pack(fill="x", pady=(2, 0))
        self.picked = ttk.Label(move, text="", foreground="#0a5e8a")
        self.picked.pack(fill="x")
        self.controls = ttk.Frame(move)
        self.controls.pack(fill="x")
        turn = ttk.Frame(move)
        turn.pack(fill="x", pady=2)
        self.undo_button = ttk.Button(turn, text="Undo", command=self.undo, takefocus=False)
        self.undo_button.pack(side="left", expand=True, fill="x", padx=(0, 2))
        self.end_button = ttk.Button(turn, text="End turn (E)", command=self.end_turn, takefocus=False)
        self.end_button.pack(side="left", expand=True, fill="x", padx=(2, 0))
        self.message_label = ttk.Label(move, text="", foreground="#a00")
        self.message_label.pack(fill="x")
        self.hint = ttk.Label(move, text="", foreground="#555", font=("Segoe UI", 8))
        self.hint.pack(fill="x", side="bottom")
        self.wrapped = [self.status, self.summary, self.picked, self.message_label, self.hint]
        return move

    def _build_side(self, master: tk.Misc) -> ttk.Frame:
        """The log and the game controls, placed at the table's bottom left (`scene.side`)."""
        side = ttk.Frame(master, padding=4)
        log_frame = ttk.LabelFrame(side, text="Game log", padding=4)
        log_frame.pack(fill="both", expand=True)
        self.log = ScrolledText(log_frame, height=4, wrap="word", font=("Segoe UI", 9), state="disabled",
                                takefocus=0)
        self.log.pack(fill="both", expand=True)
        self.log.tag_configure("turn", foreground="#555", font=("Segoe UI", 9, "bold"))
        self.log.tag_configure("you", foreground="#7a3e00")
        speed = ttk.Frame(side)
        speed.pack(fill="x", pady=(2, 0))
        ttk.Label(speed, text="Bot delay").pack(side="left")
        ttk.Scale(speed, from_=0, to=2000, variable=self.delay, length=self.px(70), takefocus=False).pack(
            side="left", padx=3)
        self.delay_label = ttk.Label(speed, text="", width=6)
        self.delay_label.pack(side="left")
        self.delay.trace_add("write", lambda *_: self._show_delay())
        self._show_delay()
        bottom = ttk.Frame(side)
        bottom.pack(fill="x", pady=(2, 0))
        self.pause_button = ttk.Button(bottom, text="Pause", command=self.toggle_pause, takefocus=False)
        self.pause_button.pack(side="left", expand=True, fill="x", padx=(0, 2))
        ttk.Button(bottom, text="New game...", command=self.new_game, takefocus=False).pack(
            side="left", expand=True, fill="x", padx=(2, 0))
        return side

    def _place_panels(self) -> None:
        """Puts the move panel and the log on the table, sized to their places at this scale."""
        if self.scene is None:
            return
        for widget, rect in ((self.move_panel, self.scene.panel), (self.side_panel, self.scene.side)):
            x0, y0 = self.renderer.to_canvas(rect.x0, rect.y0)
            x1, y1 = self.renderer.to_canvas(rect.x1, rect.y1)
            self.canvas.create_window(x0, y0, window=widget, anchor="nw", width=int(x1 - x0), height=int(y1 - y0),
                                      tags=("panel",))
        width = int(self.scene.panel.w * self.renderer.scale) - 16
        for label in self.wrapped:
            label.configure(wraplength=max(120, width))

    def _fit_table(self, event) -> None:
        changed = self.renderer.fit(event.width, event.height)
        overflow = self.renderer.overflows(event.width, event.height)
        for bar, place in ((self.vertical, dict(row=0, column=1, sticky="ns")),
                           (self.horizontal, dict(row=1, column=0, sticky="ew"))):
            if overflow:
                bar.grid(**place)
            else:
                bar.grid_remove()
        if changed:
            self.redraw()

    def _show_delay(self) -> None:
        self.delay_label.configure(text=f"{self.delay.get() / 1000:.2f} s")

    def message(self, text: str) -> None:
        self.message_label.configure(text=text)

    def new_game(self) -> None:
        if self.session and not self.session.over:
            if not messagebox.askyesno("Harbor Sim", "Abandon the current game?", parent=self.root):
                return
        dialog = SetupDialog(self.root, self.evolved is not None, self.evolved_note, self.config)
        self.root.wait_window(dialog)
        if dialog.result is not None:
            self.start(dialog.result)

    def start(self, config: GameConfig) -> None:
        self._cancel_tick()
        self._close_confirm()
        self.config = config
        self.session = GameSession(config, evolved=self.evolved)
        self.scene = TableScene(config.players, self.session.human, printed=self.skin.printed)
        self.aid = AidCard(self.renderer, self.scene.card)
        self.selection = Selection()
        self.renderer.set_table(self.scene.size)
        self.renderer.fit(self.canvas.winfo_width(), self.canvas.winfo_height())
        self.end_shown = False
        self.log_shown = 0
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.message("")
        self.refresh()
        self.canvas.focus_set()
        self._schedule_tick()

    def redraw(self, events=(), skip=(), animation_ms: int = 0, ship_ms: int = 0) -> None:
        """Draws the table: the running flow's preview, else what the human may see, then the
        card's live parts and the running flow's places. Pieces move in `animation_ms`; a sailing
        ship (and everything with it) in `ship_ms`."""
        session = self.session
        if session is None:
            return
        before = self.renderer.sprites
        flow = session.flow
        self.drawn_state = flow.preview if flow is not None else session.display_state()
        sprites = self.scene.layout(self.drawn_state, flow, session.sealed_bidders())
        sprites += self.aid.sprites(self.drawn_state, session.human)
        self.animator.forget()
        self.drag.selected = None
        self.renderer.draw(sprites)
        self._place_panels()
        catalog = None if session.spectating else session.catalog()
        state = self.drawn_state
        self.aid.draw(catalog, None if state.game_over or state.pending is None else state.turn_state.stage)
        if catalog is not None and flow is not None:
            zones = catalog.flow_zones()
            self.renderer.highlight([quad for zone, quad, _ in self.scene.zone_rects(self.drawn_state, zones)
                                     if zone in zones], tag="flow", dash=FLOW_DASH)
        self.selection.refresh(self.renderer.sprites, flow if catalog is not None else None)
        chosen = self.selection.chosen
        if chosen:
            self.drag.selected = Selected(chosen[0].token, chosen[0].zone, tuple(self.selection.all_targets()))
        self.show_keys(panel=False)
        if events:
            tweens = plan(events, before, sprites, skip)
            self.animator.play(tweens, ship_ms if any(t.route for t in tweens) else animation_ms)

    def _banner(self) -> str:
        session = self.session
        prefix = "Your turn: " if session.human_to_move else ""
        return prefix + session.status()

    def refresh(self, events=(), skip=(), animation_ms: int = 0, ship_ms: int = 0) -> None:
        session = self.session
        if session is None:
            return
        self._start_answer()
        self.redraw(events, skip, animation_ms, ship_ms)
        state = session.state
        self.root.title(f"Harbor Sim - seed {session.config.seed}, turn {state.turn}, {session.moves_played} moves, "
                        f"loan cards left {state.supply.loan_cards}, auction tokens left {state.bank.auction_tokens}"
                        + (" (spectating: every card is shown)" if session.spectating else ""))
        self._refresh_move_panel()
        self._append_log()
        self._refresh_confirm()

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

    def _refresh_move_panel(self) -> None:
        for child in self.controls.winfo_children():
            child.destroy()
        session = self.session
        self.status.configure(text=self._banner())
        open_turn = session.turn is not None or session.flow is not None
        self.undo_button.configure(state="normal" if open_turn and not session.pending_commit else "disabled")
        can_end = (session.human_to_move and not session.pending_commit and session.flow is None
                   and isinstance(session.state.pending, ChooseAction))
        self.end_button.configure(state="normal" if can_end else "disabled")
        self.picked.configure(text=self._picked_text())
        self.hint.configure(text=self.keys.hint())
        if session.pending_commit:
            self.summary.configure(text="Confirm your turn in the dialog (Enter confirms, Esc undoes the last action).")
            return
        if not session.human_to_move:
            waiting = "Game over." if session.over else ("Watching the bots." if session.spectating
                                                         else "Waiting for the bots...")
            self.summary.configure(text=waiting)
            return
        flow = session.flow
        if flow is None:
            if isinstance(session.state.pending, ChooseAction):
                self.summary.configure(text="Choose an action: a key below, the card under your board, a place on "
                                            "the table, or drag a piece.")
                return
            self.summary.configure(text="")
            entries = session.catalog().entries()
            self._buttons([(entry.label, lambda e=entry: self.start_entry(e)) for entry in entries], columns=1)
            return
        cost = f"   cost ${flow.draft.cost}" if flow.draft.cost else ""
        self.summary.configure(text=f"{flow.flow.name}: {flow.describe_step()}{cost}")
        step = flow.step
        if isinstance(step, Choose):
            options = flow.options()
            if isinstance(options, range):
                self._amount(options)
            else:
                cursor = min(self.keys.option, len(options) - 1)
                self._buttons([(("▶ " if k == cursor else "") + f"{k + 1}. {step.text(flow, value)}",
                                lambda v=value: self.flow_op("choose", v)) for k, value in enumerate(options)],
                              columns=1 if len(options) <= 4 else 2)
        extra = [("Done", self.done)] if not isinstance(step, Choose) or step.default else []
        self._buttons(extra + [("Back", lambda: self.flow_op("back")), ("Cancel", lambda: self.flow_op("cancel"))])

    def _picked_text(self) -> str:
        chosen = self.selection.chosen
        if not chosen:
            return ""
        flow = self.session.flow if self.session else None
        cost = 0
        if flow is not None and not self.selection.pricing():
            cost = sum(item.zone.key for item in chosen if isinstance(item.zone.key, int)
                       and item.zone.owner != self.session.human)
        return f"{len(chosen)} selected" + (f" (${cost})" if cost else "")

    def _buttons(self, rows: list, columns: int = 3) -> ttk.Frame:
        frame = ttk.Frame(self.controls)
        frame.pack(fill="x", pady=1)
        for k, (text, command) in enumerate(rows):
            ttk.Button(frame, text=text, command=command, takefocus=False).grid(
                row=k // columns, column=k % columns, sticky="ew", padx=1)
        for column in range(min(columns, len(rows))):
            frame.columnconfigure(column, weight=1)
        return frame

    def _amount(self, options: range) -> None:
        frame = ttk.Frame(self.controls)
        frame.pack(fill="x", pady=1)
        frame.control = "amount"
        frame.value = tk.StringVar(value=self.keys.amount or str(options[0]))
        spin = ttk.Spinbox(frame, from_=options[0], to=options[-1], textvariable=frame.value, width=5, takefocus=0)
        spin.pack(side="left")
        frame.button = ttk.Button(frame, text="Set", width=4, takefocus=False,
                                  command=lambda: self.flow_op("choose", _as_int(frame.value.get())))
        frame.button.pack(side="left", padx=3)
        ttk.Label(frame, text=f"${options[0]} to ${options[-1]}").pack(side="left", padx=3)

    def show_keys(self, panel: bool = True) -> None:
        """Draws the keyboard's and the selection's marks: the highlighted container (white), the
        selected ones (blue), where they may go (yellow, each price lot with its key), or the
        highlighted option's places; then the panel's prompt, options and key hint."""
        canvas = self.canvas
        canvas.delete("keys")
        mode = self.keys.mode()
        selection = self.selection
        scale = self.renderer.scale
        if mode in (Mode.PRICE, Mode.PICK):
            for item in selection.chosen:
                self._mark(item, CHOSEN, 3, 3)
            if selection.cursor is not None:
                self._mark(selection.cursor, CURSOR, 6, 3)
            targets = selection.all_targets()
            me = self.session.human
            badge = 20 * max(scale, 0.7)
            for zone, quad, _ in self.scene.zone_rects(self.drawn_state, targets):
                if zone not in targets:
                    continue
                canvas.create_polygon(*self.renderer._points(quad), fill="", outline=HIGHLIGHT,
                                      width=max(2, round(3 * scale)), tags=("keys",))
                if mode is Mode.PRICE and zone.owner == me and isinstance(zone.key, int):
                    x, y = self.renderer.to_canvas(quad.bbox.x0, quad.bbox.y0)
                    canvas.create_rectangle(x, y, x + badge, y + badge, fill=HIGHLIGHT, outline="", tags=("keys",))
                    canvas.create_text(x + badge / 2, y + badge / 2, text=str(zone.key), font=self.renderer.font(17),
                                       fill="#1d2a38", tags=("keys",))
        elif mode is Mode.CHOOSE:
            flow = self.session.flow
            options = list(flow.options())
            if options:
                value = options[min(self.keys.option, len(options) - 1)]
                zones = set(flow.step.zones(flow, value))
                for zone, quad, _ in self.scene.zone_rects(self.drawn_state, zones):
                    if zone in zones:
                        canvas.create_polygon(*self.renderer._points(quad), fill="", outline=CURSOR,
                                              width=max(2, round(4 * scale)), tags=("keys",))
        if panel and self.session is not None:
            self._refresh_move_panel()

    def _mark(self, item: Item, colour: str, pad: float, width: int) -> None:
        index = self.selection.sprite_of.get(item)
        if index is None:
            return
        box = self.renderer.sprites[index].quad.bbox
        x0, y0 = self.renderer.to_canvas(box.x0, box.y0)
        x1, y1 = self.renderer.to_canvas(box.x1, box.y1)
        self.canvas.create_rectangle(x0 - pad, y0 - pad, x1 + pad, y1 + pad, outline=colour, width=width,
                                     tags=("keys",))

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
        if not verdict:
            self.message(verdict.reason[:1].upper() + verdict.reason[1:] + ".")
            self.refresh()
            return
        self.message("")
        self.selection.clear()  # what was selected has moved
        animate = self.delay.get() > 0
        self.refresh(self.session.last_events if self.session.moves_played > played else (),
                     animation_ms=HUMAN_ANIMATION_MS if animate else 0, ship_ms=HUMAN_SHIP_MS if animate else 0)
        if self.session.bots_may_act:
            self._schedule_tick()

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
        hotspot = self.aid.hotspot_at(x, y)
        if hotspot is not None:
            self.card_click(hotspot, (x, y))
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

    def card_click(self, hotspot: Hotspot, at: tuple[float, float]) -> None:
        """A click on a card panel: starts its action (a menu when it stands for several entries)."""
        session = self.session
        if session.spectating:
            self.message("Watching the bots.")
            return
        catalog = session.catalog()
        found = availability(catalog, catalog.by_action(), hotspot)
        if not found.available:
            self.message(f"{hotspot.name}: {found.reason}.")
            return
        if hotspot.action is CardAction.END_TURN:
            self.end_turn()
            return
        entries = hotspot_entries(catalog, hotspot)
        self.offer([(menu_label(entry), lambda e=entry: self.start_entry(e)) for entry in entries], at)

    def offer(self, rows: list, at: tuple[float, float]) -> None:
        """Runs a single choice at once, or pops up a menu of (label, command) rows at a table point."""
        if len(rows) == 1:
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

    def _hover(self, event) -> None:
        if self.aid is None or self.drag.drag is not None:
            return
        x, y = self.renderer.to_table(self.canvas.canvasx(event.x), self.canvas.canvasy(event.y))
        self._show_tip(self.aid.hotspot_at(x, y), (x, y))

    def _show_tip(self, hotspot: Optional[Hotspot], at: tuple[float, float] = (0, 0)) -> None:
        if hotspot is None:
            if self.hovered is not None:
                self.renderer.tooltip(0, 0, "")
            self.hovered = None
            return
        self.hovered = hotspot
        self.renderer.tooltip(*at, self.aid.tooltip(hotspot))

    def _append_log(self) -> None:
        if len(self.session.log) < self.log_shown:  # undone moves leave the log
            self.log.configure(state="normal")
            self.log.delete("1.0", "end")
            self.log.configure(state="disabled")
            self.log_shown = 0
        lines = self.session.log[self.log_shown:]
        if not lines:
            return
        self.log.configure(state="normal")
        for line in lines:
            tag = "turn" if line.startswith("---") else ("you" if line.startswith(self._human_name()) else "")
            self.log.insert("end", line + "\n", tag)
        self.log.configure(state="disabled")
        self.log.see("end")
        self.log_shown = len(self.session.log)

    def _human_name(self) -> str:
        session = self.session
        return session.names[session.human] if session.human is not None else "\0"

    def toggle_pause(self) -> None:
        self.paused.set(not self.paused.get())
        self.pause_button.configure(text="Resume" if self.paused.get() else "Pause")
        if not self.paused.get():
            self._schedule_tick(0)

    def _schedule_tick(self, delay: Optional[int] = None) -> None:
        self._cancel_tick()
        self.after_id = self.root.after(self.delay.get() if delay is None else delay, self._tick)

    def _cancel_tick(self) -> None:
        if self.after_id is not None:
            self.root.after_cancel(self.after_id)
            self.after_id = None

    def _tick(self) -> None:
        self.after_id = None
        session = self.session
        if session is None:
            return
        if session.over:
            self._finish()
            return
        if self.paused.get() or not session.bots_may_act:
            return
        session.bot_step()
        delay = self.delay.get()
        self.refresh(session.last_events, animation_ms=min(MAX_ANIMATION_MS, int(delay * 0.8)),
                     ship_ms=min(SHIP_ANIMATION_MS, int(delay * 0.8)))
        self._schedule_tick()

    def _finish(self) -> None:
        if self.end_shown:
            return
        self.end_shown = True
        self.refresh()
        EndDialog(self.root, self.session, self.new_game)
        if self.postscript:
            _, _, right, bottom = (float(v) for v in self.canvas.cget("scrollregion").split())
            self.canvas.postscript(file=self.postscript, colormode="color", x=0, y=0, width=right, height=bottom)
        if self.auto_close:
            print(self._summary())
            self.root.after(800, self.root.destroy)

    def _summary(self) -> str:
        session = self.session
        rows = describe.score_rows(session.scores(), session.names)
        lines = [f"game {'finished' if session.finished else 'stalled'} after {session.state.turn} turns, "
                 f"{session.moves_played} moves; winners: {[session.names[w] for w in session.winners()]}"]
        lines += ["  " + "  ".join(row) for row in rows]
        if self.renderer.images.missing:
            lines.append(f"missing images: {sorted(self.renderer.images.missing)}")
        return "\n".join(lines)

    def on_error(self, kind, value, trace) -> None:
        text = "".join(traceback.format_exception(kind, value, trace))
        self.errors.append(text)
        print(text, file=sys.stderr)
        if self.auto_close:
            self.root.destroy()
        else:
            messagebox.showerror("Harbor Sim error", str(value), parent=self.root)


def _spans(prices: list[int]) -> str:
    return "/".join(f"${p}" for p in prices) if prices else "another lot"


def _as_int(text: str):
    try:
        return int(text)
    except ValueError:
        return text


def parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m harbor_sim.gui", description="Play Harbor Sim against bots.")
    parser.add_argument("--demo", action="store_true", help="all seats are bots; play to the end automatically")
    parser.add_argument("--auto-close", action="store_true", help="close the window when the game ends")
    parser.add_argument("--players", type=int, default=4, choices=(3, 4, 5), help="players in a --demo game")
    parser.add_argument("--seed", type=int, default=None, help="seed for a --demo game")
    parser.add_argument("--delay", type=int, default=None, help="bot delay in ms (default 600, or 15 with --demo)")
    parser.add_argument("--postscript", help="save the table as PostScript at the end of the game")
    parser.add_argument("--skin", choices=tuple(SKINS), default=DEFAULT_SKIN,
                        help=f"the table's look (default {DEFAULT_SKIN}; photo if its images are not built)")
    return parser.parse_args(argv)


def use_screen_pixels() -> None:
    """On Windows, draw at the screen's real resolution instead of being scaled up and blurred."""
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    use_screen_pixels()
    root = tk.Tk()
    delay = args.delay if args.delay is not None else (DEMO_DELAY_MS if args.demo else 600)
    app = HarborApp(root, delay_ms=delay, auto_close=args.auto_close, postscript=args.postscript, skin=args.skin)
    if args.demo:
        config = GameConfig(players=args.players, human_seat=None, bots=["heuristic"] * args.players, seed=args.seed)
        root.after(50, lambda: app.start(config))
    else:
        root.after(50, app.new_game)
    root.mainloop()
    return 1 if app.errors else 0
