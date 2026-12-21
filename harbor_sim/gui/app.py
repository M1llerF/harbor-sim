"""The main window: `python -m harbor_sim.gui [--demo] [--auto-close]`."""

from __future__ import annotations

import argparse
import sys
import tkinter as tk
import traceback
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from typing import Optional, Sequence

from ..moves import ACTIONS, EndTurn, Move, RepayLoan, TakeLoan
from ..decisions import ChooseAction, ChooseBid, ChooseReshelving, ChooseRunoffBid
from . import describe
from .board import BOARD_WIDTH, TablePainter, draw_card
from .dialogs import EDITORS, EndDialog, SetupDialog
from .session import GameConfig, GameSession, load_evolved_params

ONE_CLICK_MOVES = (EndTurn, TakeLoan, RepayLoan)
DEMO_DELAY_MS = 15
SIDE_WIDTH = 440


class HarborApp:
    def __init__(self, root: tk.Tk, *, delay_ms: int = 600, auto_close: bool = False,
                 postscript: Optional[str] = None):
        self.root = root
        self.auto_close = auto_close
        self.postscript = postscript
        self.errors: list[str] = []
        self.session: Optional[GameSession] = None
        self.config: Optional[GameConfig] = None
        self.human_moves: list[Move] = []
        self.listed: list[Move] = []
        self.after_id: Optional[str] = None
        self.end_shown = False
        self.log_shown = 0
        self.evolved, self.evolved_note = load_evolved_params()
        self.delay = tk.IntVar(value=delay_ms)
        self.paused = tk.BooleanVar(value=False)
        # Tk scales fonts with the screen DPI but not pixel sizes; `ui_zoom` scales the rest to match.
        self.ui_zoom = max(1.0, root.winfo_fpixels("1i") / 96)
        self.table_zoom = self.ui_zoom
        root.title("Harbor Sim")
        width = min(int(1400 * self.ui_zoom), root.winfo_screenwidth() - 40)
        height = min(int(900 * self.ui_zoom), root.winfo_screenheight() - 130)
        root.geometry(f"{width}x{height}+10+0")
        root.minsize(int(900 * self.ui_zoom), int(600 * self.ui_zoom))
        root.report_callback_exception = self.on_error
        self._build(width)

    def px(self, pixels: float) -> int:
        return int(pixels * self.ui_zoom)

    def _build(self, width: int) -> None:
        self._build_table(self.root).grid(row=0, column=0, sticky="nsew")
        side = self._build_side(self.root)
        side.grid(row=0, column=1, sticky="ns")
        side.pack_propagate(False)
        self.root.rowconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)

    def _build_table(self, master: tk.Misc) -> ttk.Frame:
        frame = ttk.Frame(master)
        self.canvas = tk.Canvas(frame, background="#e9edf0", highlightthickness=0)
        vertical = ttk.Scrollbar(frame, orient="vertical", command=self.canvas.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.canvas.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-e.delta // 120, "units"))
        self.canvas.bind("<Configure>", self._fit_table)
        self.painter = TablePainter(self.canvas)
        return frame

    def _build_side(self, master: tk.Misc) -> ttk.Frame:
        side = ttk.Frame(master, padding=6, width=self.px(SIDE_WIDTH))
        self.status = ttk.Label(side, text="", font=("Segoe UI", 11, "bold"), wraplength=self.px(SIDE_WIDTH - 20))
        self.status.pack(fill="x")
        self.info = ttk.Label(side, text="", foreground="#555")
        self.info.pack(fill="x")

        controls = ttk.Frame(side)
        controls.pack(fill="x", pady=4)
        ttk.Label(controls, text="Bot delay").pack(side="left")
        ttk.Scale(controls, from_=0, to=2000, variable=self.delay, length=self.px(140)).pack(side="left", padx=4)
        self.delay_label = ttk.Label(controls, text="", width=7)
        self.delay_label.pack(side="left")
        self.delay.trace_add("write", lambda *_: self._show_delay())
        self._show_delay()
        self.pause_button = ttk.Button(controls, text="Pause", command=self.toggle_pause)
        self.pause_button.pack(side="left", padx=2)
        ttk.Button(controls, text="New game", command=self.new_game).pack(side="left", padx=2)

        self.card_frame = ttk.LabelFrame(side, text="Your scoring card (island values)", padding=4)
        self.card_frame.pack(fill="x", pady=4)
        self.card_canvas = tk.Canvas(self.card_frame, height=self.px(56), width=self.px(SIDE_WIDTH - 30), highlightthickness=0)
        self.card_canvas.pack(fill="x")

        move_frame = ttk.LabelFrame(side, text="Your move", padding=4)
        move_frame.pack(fill="x", pady=4)
        self.group_frame = ttk.Frame(move_frame)
        self.group_frame.pack(fill="x")
        self.editor_frame = ttk.Frame(move_frame)
        self.editor_frame.pack(fill="x", pady=(4, 0))
        list_frame = ttk.Frame(move_frame)
        list_frame.pack(fill="x", pady=4)
        self.move_list = tk.Listbox(list_frame, height=5, activestyle="dotbox", font=("Segoe UI", 9))
        list_scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.move_list.yview)
        self.move_list.configure(yscrollcommand=list_scroll.set)
        self.move_list.pack(side="left", fill="both", expand=True)
        list_scroll.pack(side="right", fill="y")
        self.move_list.bind("<Double-Button-1>", lambda _: self.play_selected())
        ttk.Button(move_frame, text="Play selected move", command=self.play_selected).pack(anchor="w")
        self.message = ttk.Label(move_frame, text="", foreground="#a00", wraplength=self.px(SIDE_WIDTH - 20))
        self.message.pack(fill="x")

        log_frame = ttk.LabelFrame(side, text="Game log", padding=4)
        log_frame.pack(fill="both", expand=True, pady=4)
        self.log = ScrolledText(log_frame, height=4, wrap="word", font=("Segoe UI", 9), state="disabled")
        self.log.pack(fill="both", expand=True)
        self.log.tag_configure("turn", foreground="#555", font=("Segoe UI", 9, "bold"))
        self.log.tag_configure("you", foreground="#7a3e00")
        return side

    def _fit_table(self, event) -> None:
        zoom = max(0.6, min(event.width / (BOARD_WIDTH + 24), 2 * self.ui_zoom))
        if abs(zoom - self.table_zoom) > 0.02:
            self.table_zoom = zoom
            self._paint_table()

    def _paint_table(self) -> None:
        if self.session is not None:
            session = self.session
            self.painter.paint(session.display_state(), session.names, session.human, session.sealed_bidders(),
                               zoom=self.table_zoom)

    def _show_delay(self) -> None:
        self.delay_label.configure(text=f"{self.delay.get() / 1000:.2f} s")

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
        self.config = config
        self.session = GameSession(config, evolved=self.evolved)
        self.end_shown = False
        self.log_shown = 0
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.refresh()
        self._schedule_tick()

    def refresh(self) -> None:
        session = self.session
        if session is None:
            return
        self._paint_table()
        prefix = "Your turn: " if session.human_to_move else ""
        self.status.configure(text=prefix + session.status())
        self.info.configure(text=f"Seed {session.config.seed}   turn {session.state.turn}   "
                                 f"{session.moves_played} moves played"
                                 + ("   (spectating: every card is shown)" if session.spectating else ""))
        self._refresh_card()
        self._refresh_moves()
        self._append_log()

    def _refresh_card(self) -> None:
        session = self.session
        if session.spectating:
            self.card_canvas.delete("all")
            self.card_canvas.create_text(6, 10, anchor="nw", text="Spectating: each card is drawn on its board.")
        else:
            draw_card(self.card_canvas, session.display_state().players[session.human].scoring_card, self.ui_zoom)

    def _refresh_moves(self) -> None:
        for frame in (self.group_frame, self.editor_frame):
            for child in frame.winfo_children():
                child.destroy()
        self.move_list.delete(0, "end")
        self.listed = []
        session = self.session
        self.human_moves = session.legal_moves_for_human()
        if not self.human_moves:
            waiting = "Game over." if session.over else ("Watching the bots." if session.spectating else "Waiting for the bots...")
            ttk.Label(self.group_frame, text=waiting).grid(row=0, column=0, sticky="w")
            return
        for k, (group, moves) in enumerate(describe.group_moves(self.human_moves).items()):
            label = f"{group} ({len(moves)})" if len(moves) > 1 else group
            ttk.Button(self.group_frame, text=label, command=lambda g=group: self.show_group(g)).grid(
                row=k // 3, column=k % 3, sticky="ew", padx=1, pady=1)
        for k, name in enumerate(self._editors()):
            ttk.Button(self.editor_frame, text=name, command=lambda n=name: EDITORS[n](self)).grid(
                row=k // 4, column=k % 4, sticky="ew", padx=1, pady=1)
        groups = describe.group_moves(self.human_moves)
        if len(groups) == 1:
            self.show_group(next(iter(groups)))

    def _editors(self) -> list[str]:
        """Which lot editors fit the human's pending decision."""
        pending = self.session.state.pending
        if isinstance(pending, (ChooseBid, ChooseRunoffBid)):
            return ["Delivery bid..."]
        if isinstance(pending, ChooseReshelving):
            return ["Reshelve..."]
        if isinstance(pending, ChooseAction) and any(isinstance(m, ACTIONS) for m in self.human_moves):
            names = ["Reprice...", "Buy from factory...", "Buy from harbor...", "Bank bid..."]
            if any(describe.move_group(m) == "Produce" for m in self.human_moves):
                names.insert(0, "Produce...")
            return names
        return []

    def show_group(self, group: str) -> None:
        moves = describe.group_moves(self.human_moves).get(group, [])
        if len(moves) == 1 and isinstance(moves[0], ONE_CLICK_MOVES):
            self.submit_human(moves[0])
            return
        self.listed = moves
        self.move_list.delete(0, "end")
        for move in moves:
            self.move_list.insert("end", self.session.option_text(move))
        if moves:
            self.move_list.selection_set(0)

    def play_selected(self) -> None:
        chosen = self.move_list.curselection()
        if not chosen or chosen[0] >= len(self.listed):
            self.message.configure(text="Pick a move from the list first.")
            return
        self.submit_human(self.listed[chosen[0]])

    def submit_human(self, move: Move) -> Optional[str]:
        """Plays the human's move through the engine; returns the reason if it is illegal."""
        reason = self.session.try_play(move)
        if reason:
            self.message.configure(text=f"Not legal: {reason}")
            return reason
        self.message.configure(text="")
        self.refresh()
        self._schedule_tick()
        return None

    def _append_log(self) -> None:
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
        if self.paused.get() or session.human_to_move:
            return
        session.bot_step()
        self.refresh()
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
        return "\n".join(lines)

    def on_error(self, kind, value, trace) -> None:
        text = "".join(traceback.format_exception(kind, value, trace))
        self.errors.append(text)
        print(text, file=sys.stderr)
        if self.auto_close:
            self.root.destroy()
        else:
            messagebox.showerror("Harbor Sim error", str(value), parent=self.root)


def parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m harbor_sim.gui", description="Play Harbor Sim against bots.")
    parser.add_argument("--demo", action="store_true", help="all seats are bots; play to the end automatically")
    parser.add_argument("--auto-close", action="store_true", help="close the window when the game ends")
    parser.add_argument("--players", type=int, default=4, choices=(3, 4, 5), help="players in a --demo game")
    parser.add_argument("--seed", type=int, default=None, help="seed for a --demo game")
    parser.add_argument("--delay", type=int, default=None, help="bot delay in ms (default 600, or 15 with --demo)")
    parser.add_argument("--postscript", help="save the table as PostScript at the end of the game")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    root = tk.Tk()
    delay = args.delay if args.delay is not None else (DEMO_DELAY_MS if args.demo else 600)
    app = HarborApp(root, delay_ms=delay, auto_close=args.auto_close, postscript=args.postscript)
    if args.demo:
        config = GameConfig(players=args.players, human_seat=None, bots=["heuristic"] * args.players, seed=args.seed)
        root.after(50, lambda: app.start(config))
    else:
        root.after(50, app.new_game)
    root.mainloop()
    return 1 if app.errors else 0
