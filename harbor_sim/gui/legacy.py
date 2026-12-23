"""The photo table's controls: the player-aid card under the human's board, the move panel right of
it and the log with the game controls at the bottom left (the window before the control strip).

The window keeps this for the photo skin and for five players, which the pixel table does not seat
yet. It has the same face to the window as the strip (strip.StripChrome): sprites to draw, things to
place after drawing, hotspots, messages, the log; the window's entry points do the rest."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText
from typing import Optional

from ..decisions import ChooseAction
from ..interact.flow_run import CardAction, Choose
from .aid import AidCard, Hotspot, availability, hotspot_entries, menu_label


class LegacyChrome:
    def __init__(self, app):
        self.app = app
        self.aid: Optional[AidCard] = None
        self.move_panel = self._build_move(app.canvas)
        self.side_panel = self._build_side(app.canvas)

    def _build_move(self, master: tk.Misc) -> ttk.Frame:
        """The move panel, placed on the table right of the human's board (`scene.panel`)."""
        app = self.app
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
        self.undo_button = ttk.Button(turn, text="Undo", command=app.undo, takefocus=False)
        self.undo_button.pack(side="left", expand=True, fill="x", padx=(0, 2))
        self.end_button = ttk.Button(turn, text="End turn (E)", command=app.end_turn, takefocus=False)
        self.end_button.pack(side="left", expand=True, fill="x", padx=(2, 0))
        self.message_label = ttk.Label(move, text="", foreground="#a00")
        self.message_label.pack(fill="x")
        self.hint = ttk.Label(move, text="", foreground="#555", font=("Segoe UI", 8))
        self.hint.pack(fill="x", side="bottom")
        self.wrapped = [self.status, self.summary, self.picked, self.message_label, self.hint]
        return move

    def _build_side(self, master: tk.Misc) -> ttk.Frame:
        """The log and the game controls, placed at the table's bottom left (`scene.side`)."""
        app = self.app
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
        ttk.Scale(speed, from_=0, to=2000, variable=app.delay, length=app.px(70), takefocus=False).pack(
            side="left", padx=3)
        self.delay_label = ttk.Label(speed, text="", width=6)
        self.delay_label.pack(side="left")
        app.delay.trace_add("write", lambda *_: self._show_delay())
        self._show_delay()
        bottom = ttk.Frame(side)
        bottom.pack(fill="x", pady=(2, 0))
        self.pause_button = ttk.Button(bottom, text="Pause", command=app.toggle_pause, takefocus=False)
        self.pause_button.pack(side="left", expand=True, fill="x", padx=(0, 2))
        ttk.Button(bottom, text="New game...", command=app.new_game, takefocus=False).pack(
            side="left", expand=True, fill="x", padx=(2, 0))
        return side

    def _show_delay(self) -> None:
        self.delay_label.configure(text=f"{self.app.delay.get() / 1000:.2f} s")

    # --- the window's face -----------------------------------------------------------------------
    def start(self, scene) -> None:
        self.aid = AidCard(self.app.renderer, scene.card)

    def sprites(self, state) -> list:
        return self.aid.sprites(state, self.app.session.human)

    def place(self) -> None:
        """Puts the move panel and the log on the table, sized to their places at this scale."""
        app = self.app
        if app.scene is None:
            return
        for widget, rect in ((self.move_panel, app.scene.panel), (self.side_panel, app.scene.side)):
            x0, y0 = app.renderer.to_canvas(rect.x0, rect.y0)
            x1, y1 = app.renderer.to_canvas(rect.x1, rect.y1)
            app.canvas.create_window(x0, y0, window=widget, anchor="nw", width=int(x1 - x0), height=int(y1 - y0),
                                     tags=("panel",))
        width = int(app.scene.panel.w * app.renderer.scale) - 16
        for label in self.wrapped:
            label.configure(wraplength=max(120, width))

    def draw(self, catalog, stage) -> None:
        self.aid.draw(catalog, stage)

    def hotspot_at(self, x: float, y: float) -> Optional[Hotspot]:
        return self.aid.hotspot_at(x, y) if self.aid is not None else None

    def tooltip(self, hotspot: Hotspot) -> str:
        return self.aid.tooltip(hotspot)

    def click(self, hotspot: Hotspot, at) -> None:
        """A click on a card panel: starts its action (a menu when it stands for several entries)."""
        app = self.app
        session = app.session
        if session.spectating:
            app.message("Watching the bots.")
            return
        catalog = session.catalog()
        found = availability(catalog, catalog.by_action(), hotspot)
        if not found.available:
            app.message(f"{hotspot.name}: {found.reason}.")
            return
        if hotspot.action is CardAction.END_TURN:
            app.end_turn()
            return
        entries = hotspot_entries(catalog, hotspot)
        app.offer([(menu_label(entry), lambda e=entry: app.start_entry(e)) for entry in entries], at)

    def message(self, text: str) -> None:
        self.message_label.configure(text=text)

    @property
    def message_text(self) -> str:
        return str(self.message_label.cget("text"))

    def paused_changed(self) -> None:
        self.pause_button.configure(text="Resume" if self.app.paused.get() else "Pause")

    def log_clear(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def log_append(self, lines: list[tuple[str, str]]) -> None:
        self.log.configure(state="normal")
        for line, tag in lines:
            self.log.insert("end", line + "\n", tag)
        self.log.configure(state="disabled")
        self.log.see("end")

    def refresh(self) -> None:
        """The move panel: status, the running action's step (prompt, options, Done, Back, Cancel),
        Undo, End turn and the key hint."""
        app = self.app
        for child in self.controls.winfo_children():
            child.destroy()
        session = app.session
        self.status.configure(text=app.banner())
        open_turn = session.turn is not None or session.flow is not None
        self.undo_button.configure(state="normal" if open_turn and not session.pending_commit else "disabled")
        can_end = (session.human_to_move and not session.pending_commit and session.flow is None
                   and isinstance(session.state.pending, ChooseAction))
        self.end_button.configure(state="normal" if can_end else "disabled")
        self.picked.configure(text=app.picked_text())
        self.hint.configure(text=app.keys.hint())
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
            self._buttons([(entry.label, lambda e=entry: app.start_entry(e)) for entry in entries], columns=1)
            return
        cost = f"   cost ${flow.draft.cost}" if flow.draft.cost else ""
        self.summary.configure(text=f"{flow.flow.name}: {flow.describe_step()}{cost}")
        step = flow.step
        if isinstance(step, Choose):
            options = flow.options()
            if isinstance(options, range):
                self._amount(options)
            else:
                cursor = min(app.keys.option, len(options) - 1)
                self._buttons([(("▶ " if k == cursor else "") + f"{k + 1}. {step.text(flow, value)}",
                                lambda v=value: app.flow_op("choose", v)) for k, value in enumerate(options)],
                              columns=1 if len(options) <= 4 else 2)
        extra = [("Done", app.done)] if not isinstance(step, Choose) or step.default else []
        self._buttons(extra + [("Back", lambda: app.flow_op("back")), ("Cancel", lambda: app.flow_op("cancel"))])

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
        app = self.app
        frame = ttk.Frame(self.controls)
        frame.pack(fill="x", pady=1)
        frame.control = "amount"
        frame.value = tk.StringVar(value=app.keys.amount or str(options[0]))
        spin = ttk.Spinbox(frame, from_=options[0], to=options[-1], textvariable=frame.value, width=5, takefocus=0)
        spin.pack(side="left")
        frame.button = ttk.Button(frame, text="Set", width=4, takefocus=False,
                                  command=lambda: app.flow_op("choose", _as_int(frame.value.get())))
        frame.button.pack(side="left", padx=3)
        ttk.Label(frame, text=f"${options[0]} to ${options[-1]}").pack(side="left", padx=3)


def _as_int(text: str):
    try:
        return int(text)
    except ValueError:
        return text
