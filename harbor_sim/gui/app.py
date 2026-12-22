"""The main window: `python -m harbor_sim.gui [--demo] [--auto-close] [--postscript FILE]`.

The table on the left is drawn from photos (scene.py, renderer.py). The human plays guided
actions: the side panel lists what can be done now (the ActionCatalog) and shows the current
step of the running flow; pieces can also be dragged (drag.py). A turn stays undoable until
it is confirmed at a commit point; the bots wait for that."""

from __future__ import annotations

import argparse
import sys
import tkinter as tk
import traceback
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from typing import Optional, Sequence

from .. import components as C
from ..interact import describe
from ..interact.catalog import Entry
from ..interact.draft import Verdict
from ..interact.flows import Choose
from ..interact.session import GameConfig, GameSession, load_evolved_params
from ..state import GameState
from ..zones import Piece
from .animate import plan
from .dialogs import EndDialog, SetupDialog
from .drag import DragController
from .renderer import Renderer
from .scene import TABLE_SCALE, TableScene, piece_size

DEMO_DELAY_MS = 15
SIDE_WIDTH = 290
MAX_ANIMATION_MS = 600
SHIP_ANIMATION_MS = 1600  # a sail turns and docks, so it may take longer, within the bot delay
HUMAN_ANIMATION_MS = 350
HUMAN_SHIP_MS = 1100


class HarborApp:
    def __init__(self, root: tk.Tk, *, delay_ms: int = 600, auto_close: bool = False,
                 postscript: Optional[str] = None):
        self.root = root
        self.auto_close = auto_close
        self.postscript = postscript
        self.errors: list[str] = []
        self.session: Optional[GameSession] = None
        self.config: Optional[GameConfig] = None
        self.scene: Optional[TableScene] = None
        self.drawn_state: Optional[GameState] = None
        self.after_id: Optional[str] = None
        self.end_shown = False
        self.log_shown = 0
        self.evolved, self.evolved_note = load_evolved_params()
        self.delay = tk.IntVar(value=delay_ms)
        self.paused = tk.BooleanVar(value=False)
        # Tk scales fonts with the screen DPI but not pixel sizes; `ui_zoom` scales the rest to match.
        self.ui_zoom = max(1.0, root.winfo_fpixels("1i") / 96)
        root.title("Harbor Sim")
        width = min(int(1500 * self.ui_zoom), root.winfo_screenwidth() - 20)
        height = min(int(950 * self.ui_zoom), root.winfo_screenheight() - int(80 * self.ui_zoom))
        root.geometry(f"{width}x{height}+5+0")
        root.minsize(int(900 * self.ui_zoom), int(600 * self.ui_zoom))
        root.report_callback_exception = self.on_error
        self._build()

    def px(self, pixels: float) -> int:
        return int(pixels * self.ui_zoom)

    def _build(self) -> None:
        self._build_table(self.root).grid(row=0, column=0, sticky="nsew")
        side = self._build_side(self.root)
        side.grid(row=0, column=1, sticky="ns")
        side.pack_propagate(False)
        self.root.rowconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)

    def _build_table(self, master: tk.Misc) -> ttk.Frame:
        frame = ttk.Frame(master)
        self.canvas = tk.Canvas(frame, background="#1c4268", highlightthickness=0)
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
        self.renderer = Renderer(self.canvas)
        self.drag = DragController(self.renderer, self)
        self.animator = self.drag.animator
        return frame

    def _build_side(self, master: tk.Misc) -> ttk.Frame:
        side = ttk.Frame(master, padding=6, width=self.px(SIDE_WIDTH))
        wrap = self.px(SIDE_WIDTH - 20)
        self.status = ttk.Label(side, text="", font=("Segoe UI", 11, "bold"), wraplength=wrap)
        self.status.pack(fill="x")
        self.info = ttk.Label(side, text="", foreground="#555", wraplength=wrap)
        self.info.pack(fill="x")

        speed = ttk.Frame(side)
        speed.pack(fill="x", pady=4)
        ttk.Label(speed, text="Bot delay").pack(side="left")
        ttk.Scale(speed, from_=0, to=2000, variable=self.delay, length=self.px(90)).pack(side="left", padx=4)
        self.delay_label = ttk.Label(speed, text="", width=6)
        self.delay_label.pack(side="left")
        self.delay.trace_add("write", lambda *_: self._show_delay())
        self._show_delay()
        self.pause_button = ttk.Button(speed, text="Pause", command=self.toggle_pause, width=7)
        self.pause_button.pack(side="left", padx=2)
        ttk.Button(side, text="New game...", command=self.new_game).pack(anchor="w")

        card = ttk.LabelFrame(side, text="Your scoring card (island values)", padding=4)
        card.pack(fill="x", pady=4)
        self.card_canvas = tk.Canvas(card, height=self.px(62), highlightthickness=0)
        self.card_canvas.pack(fill="x")

        move = ttk.LabelFrame(side, text="Your move", padding=4)
        move.pack(fill="x", pady=4)
        self.summary = ttk.Label(move, text="", wraplength=wrap)
        self.summary.pack(fill="x")
        self.controls = ttk.Frame(move)
        self.controls.pack(fill="x")
        self.message_label = ttk.Label(move, text="", foreground="#a00", wraplength=wrap)
        self.message_label.pack(fill="x")

        log_frame = ttk.LabelFrame(side, text="Game log", padding=4)
        log_frame.pack(fill="both", expand=True, pady=4)
        self.log = ScrolledText(log_frame, height=4, wrap="word", font=("Segoe UI", 9), state="disabled")
        self.log.pack(fill="both", expand=True)
        self.log.tag_configure("turn", foreground="#555", font=("Segoe UI", 9, "bold"))
        self.log.tag_configure("you", foreground="#7a3e00")
        return side

    def _fit_table(self, event) -> None:
        if self.renderer.fit(event.width, event.height):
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
        self.config = config
        self.session = GameSession(config, evolved=self.evolved)
        self.scene = TableScene(config.players, self.session.human)
        self.renderer.set_table(self.scene.size, self.scene.banner)
        self.renderer.fit(self.canvas.winfo_width(), self.canvas.winfo_height())
        self.end_shown = False
        self.log_shown = 0
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.message("")
        self.refresh()
        self._schedule_tick()

    def redraw(self, events=(), skip=(), animation_ms: int = 0, ship_ms: int = 0) -> None:
        """Draws the table: the running flow's preview, else what the human may see. Pieces
        move in `animation_ms`; a sailing ship (and everything with it) in `ship_ms`."""
        session = self.session
        if session is None:
            return
        before = self.renderer.sprites
        flow = session.flow
        self.drawn_state = flow.preview if flow is not None else session.display_state()
        sprites = self.scene.layout(self.drawn_state, flow, session.sealed_bidders())
        self.animator.forget()
        self.renderer.draw(sprites, banner=self._banner())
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
        self.redraw(events, skip, animation_ms, ship_ms)
        self.status.configure(text=self._banner())
        supply = session.state.supply
        self.info.configure(text=f"Seed {session.config.seed}   turn {session.state.turn}   "
                                 f"{session.moves_played} moves   loan cards left {supply.loan_cards}   "
                                 f"auction tokens left {session.state.bank.auction_tokens}"
                                 + ("   (spectating: every card is shown)" if session.spectating else ""))
        self._refresh_card()
        self._refresh_move_panel()
        self._append_log()

    def _refresh_card(self) -> None:
        canvas = self.card_canvas
        canvas.delete("all")
        session = self.session
        if session.spectating:
            canvas.create_text(6, 10, anchor="nw", text="Spectating: no seat of your own.")
            return
        card = session.display_state().players[session.human].scoring_card
        size = piece_size(Piece.CONTAINER, TABLE_SCALE)
        step = self.px(SIDE_WIDTH - 24) // 5
        for k, (color, value) in enumerate(describe.scoring_card_rows(card)):
            x = step * k + step // 2
            image = self.renderer.images.get(f"container-{color.value}", *size)
            if image is not None:
                canvas.create_image(x, self.px(12), image=image)
            short = f"${C.TWO_VALUE_FULL}/{C.TWO_VALUE_PARTIAL}*" if len(value) > 3 else value
            canvas.create_text(x, self.px(30), text=short, font=("Segoe UI", 9, "bold"))
        canvas.create_text(4, self.px(40), anchor="nw", width=self.px(SIDE_WIDTH - 30), font=("Segoe UI", 7),
                           text=f"* ${C.TWO_VALUE_FULL} with all 5 colours on your island, else "
                                f"${C.TWO_VALUE_PARTIAL}. Your most common island colour scores nothing.")

    def _refresh_move_panel(self) -> None:
        for child in self.controls.winfo_children():
            child.destroy()
        session = self.session
        if session.pending_commit:
            moves = [describe.option_text(m, session.display_state(), session.human, session.names)
                     for m in session.turn_moves()]
            self.summary.configure(text=f"Confirm your turn: {session.pending_commit}.\n" + "\n".join(moves))
            self._buttons([("Confirm", self.confirm), ("Undo", self.undo)])
            return
        if not session.human_to_move:
            waiting = "Game over." if session.over else ("Watching the bots." if session.spectating
                                                         else "Waiting for the bots...")
            self.summary.configure(text=waiting)
            return
        flow = session.flow
        if flow is None:
            self.summary.configure(text="Choose an action, or drag a piece on the table.")
            entries = session.catalog().entries()
            self._buttons([(entry.label, lambda e=entry: self.start_entry(e)) for entry in entries], columns=2)
            if session.turn is not None:
                self._buttons([("Undo", self.undo)])
            return
        self.summary.configure(text=f"{flow.flow.name}: {flow.describe_step()}   cost ${flow.draft.cost}")
        step = flow.step
        if isinstance(step, Choose):
            options = flow.options()
            if isinstance(options, range):
                self._amount(options)
            else:
                self._buttons([(step.text(flow, value), lambda v=value: self.flow_op("choose", v))
                               for value in options], columns=2)
        extra = [("Done", lambda: self.flow_op("done"))] if not isinstance(step, Choose) or step.default else []
        self._buttons(extra + [("Back", lambda: self.flow_op("back")), ("Cancel", lambda: self.flow_op("cancel"))])

    def _buttons(self, rows: list, columns: int = 3) -> ttk.Frame:
        frame = ttk.Frame(self.controls)
        frame.pack(fill="x", pady=1)
        for k, (text, command) in enumerate(rows):
            ttk.Button(frame, text=text, command=command).grid(row=k // columns, column=k % columns, sticky="ew",
                                                                padx=1)
        return frame

    def _amount(self, options: range) -> None:
        frame = ttk.Frame(self.controls)
        frame.pack(fill="x", pady=1)
        frame.control = "amount"
        frame.value = tk.StringVar(value=str(options[0]))
        ttk.Spinbox(frame, from_=options[0], to=options[-1], textvariable=frame.value, width=5).pack(side="left")
        frame.button = ttk.Button(frame, text="Set", width=4,
                                  command=lambda: self.flow_op("choose", _as_int(frame.value.get())))
        frame.button.pack(side="left", padx=3)

    def start_entry(self, entry: Entry) -> Verdict:
        played = self.session.moves_played
        verdict = self.session.start_flow(entry)
        self._after_human(verdict, played)
        return verdict

    def flow_op(self, op: str, *args) -> Verdict:
        played = self.session.moves_played
        verdict = self.session.flow_step(op, *args)
        self._after_human(verdict, played)
        return verdict

    def end_turn(self) -> Verdict:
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

    def _after_human(self, verdict: Verdict, played: int) -> None:
        if not verdict:
            self.message(verdict.reason[:1].upper() + verdict.reason[1:])
            self.refresh()
            return
        self.message("")
        animate = self.delay.get() > 0
        self.refresh(self.session.last_events if self.session.moves_played > played else (),
                     animation_ms=HUMAN_ANIMATION_MS if animate else 0, ship_ms=HUMAN_SHIP_MS if animate else 0)
        if self.session.bots_may_act:
            self._schedule_tick()

    def after_drop(self, played: int) -> None:
        self._after_human(Verdict(True), played)

    def undo(self) -> None:
        if self.session and self.session.undo():
            self.message("")
            self.refresh()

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
    app = HarborApp(root, delay_ms=delay, auto_close=args.auto_close, postscript=args.postscript)
    if args.demo:
        config = GameConfig(players=args.players, human_seat=None, bots=["heuristic"] * args.players, seed=args.seed)
        root.after(50, lambda: app.start(config))
    else:
        root.after(50, app.new_game)
    root.mainloop()
    return 1 if app.errors else 0
