"""The main window: `python -m harbor_sim.gui [--demo] [--auto-close] [--postscript FILE]`.

The table on the left is drawn from photos (scene.py, renderer.py); the human plays by
dragging pieces (drag.py) and with the controls in the side panel, all through one Draft."""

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
from ..interact.draft import ControlState, DraftError, Verdict
from ..interact.session import GameConfig, GameSession, load_evolved_params
from ..interact.specs import ControlKind
from ..state import GameState, LotKind
from ..zones import Piece
from .animate import plan
from .dialogs import EndDialog, SetupDialog
from .drag import DragController
from .renderer import Renderer
from .scene import TABLE_SCALE, TableScene, piece_size

DEMO_DELAY_MS = 15
SIDE_WIDTH = 290
MAX_ANIMATION_MS = 600
HUMAN_ANIMATION_MS = 350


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
        buttons = ttk.Frame(move)
        buttons.pack(fill="x", pady=2)
        self.draft_buttons = [ttk.Button(buttons, text=text, command=command)
                              for text, command in (("Confirm", self.confirm), ("Undo", self.undo),
                                                    ("Clear", self.clear))]
        for button in self.draft_buttons:
            button.pack(side="left", padx=1)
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
        self.end_shown = False
        self.log_shown = 0
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.message("")
        self.refresh()
        self._schedule_tick()

    def redraw(self, events=(), skip=(), animation_ms: int = 0) -> None:
        """Draws the table: the draft's preview while the human is moving pieces, else what the human may see."""
        session = self.session
        if session is None:
            return
        before = self.renderer.sprites
        draft = session.draft
        drawing_draft = draft is not None and bool(draft.gestures or draft.staged)
        self.drawn_state = draft.preview if drawing_draft else session.display_state()
        sprites = self.scene.layout(self.drawn_state, draft if drawing_draft else None, session.sealed_bidders())
        self.animator.forget()
        self.renderer.draw(sprites, banner=self._banner())
        if events:
            self.animator.play(plan(events, before, sprites, skip), animation_ms)

    def _banner(self) -> str:
        session = self.session
        prefix = "Your turn: " if session.human_to_move else ""
        return prefix + session.status()

    def refresh(self, events=(), skip=(), animation_ms: int = 0) -> None:
        session = self.session
        if session is None:
            return
        self.redraw(events, skip, animation_ms)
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
        if not session.human_to_move:
            waiting = "Game over." if session.over else ("Watching the bots." if session.spectating
                                                         else "Waiting for the bots...")
            self.summary.configure(text=waiting)
            for button in self.draft_buttons:
                button.state(["disabled"])
            return
        for button in self.draft_buttons:
            button.state(["!disabled"])
        draft = session.draft or session.begin_draft()
        self.summary.configure(text=self._draft_summary(draft))
        for row, control in enumerate(draft.pending_controls()):
            self._control_widget(control).grid(row=row, column=0, sticky="w", pady=1)

    def _draft_summary(self, draft) -> str:
        if not draft.gestures and not draft.values:
            return "Drag a piece on the table, or use a control below."
        spec = draft.matching_spec()
        lines = [f"{spec.name if spec else 'Not a whole move yet'}   cost ${draft.cost}"]
        try:
            lines.append(describe.option_text(draft.compose(), self.session.display_state(),
                                              self.session.human, self.session.names))
        except DraftError as error:
            lines.append(str(error))
        return "\n".join(lines)

    def _control_widget(self, control: ControlState) -> ttk.Frame:
        frame = ttk.Frame(self.controls)
        frame.control = control.name
        if control.kind is ControlKind.AMOUNT:
            low, high = control.bounds
            ttk.Label(frame, text=control.label).pack(side="left")
            frame.value = tk.StringVar(value=str(control.value if control.value is not None else low))
            ttk.Spinbox(frame, from_=low, to=high, textvariable=frame.value, width=5).pack(side="left", padx=3)
            frame.button = ttk.Button(frame, text="Set", width=4,
                                      command=lambda: self.use_control(control.name, _as_int(frame.value.get())))
            frame.button.pack(side="left")
        elif control.kind is ControlKind.BUTTON and len(control.options) == 1:
            frame.button = ttk.Button(frame, text=control.label, command=lambda: self.use_control(control.name))
            frame.button.pack(side="left")
        else:
            ttk.Label(frame, text=control.label).grid(row=0, column=0, columnspan=3, sticky="w")
            for k, option in enumerate(control.options):
                ttk.Button(frame, text=self._option_text(control.name, option),
                           command=lambda o=option: self.use_control(control.name, o)).grid(
                    row=1 + k // 3, column=k % 3, sticky="ew", padx=1)
        return frame

    def _option_text(self, name: str, value) -> str:
        if name == "accept":
            return self.session.names[value]
        if name == "bank_lot":
            kind, lot = value
            return f"{'cash' if kind is LotKind.CASH else 'container'} lot {describe.ROMAN[lot]}"
        if name == "buy_out":
            return f"with {value} loan{'s' if value != 1 else ''}"
        return str(value)

    def use_control(self, name: str, value=None) -> Verdict:
        played = self.session.moves_played
        verdict = self.session.control(name, value)
        self._after_human(verdict, played)
        return verdict

    def confirm(self) -> Verdict:
        if self.session is None:
            return Verdict(False, "no game")
        draft = self.session.draft
        skip = {(g.src, g.dst) for g in draft.gestures} if draft else set()
        played = self.session.moves_played
        verdict = self.session.confirm()
        self._after_human(verdict, played, skip)
        return verdict

    def _after_human(self, verdict: Verdict, played: int, skip=frozenset()) -> None:
        if not verdict:
            self.message(verdict.reason[:1].upper() + verdict.reason[1:])
            self._refresh_move_panel()
            return
        self.message("")
        if self.session.moves_played > played:
            ms = HUMAN_ANIMATION_MS if self.delay.get() > 0 else 0
            self.refresh(self.session.last_events, skip, ms)
            self._schedule_tick()
        else:
            self.refresh()

    def undo(self) -> None:
        if self.session and self.session.draft:
            self.session.draft.undo()
            self.message("")
            self.refresh()

    def clear(self) -> None:
        if self.session and self.session.draft:
            self.session.draft.clear()
            self.message("")
            self.refresh()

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
        delay = self.delay.get()
        self.refresh(session.last_events, animation_ms=min(MAX_ANIMATION_MS, int(delay * 0.8)))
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
