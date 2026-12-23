"""The setup dialog (players, length, seat, bots, seed), the turn's confirm dialog, the
end-of-game score table and the list of keyboard shortcuts."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from .. import components as C
from ..interact import describe
from ..interact.bots import BOT_KINDS, house_bot_problem
from ..interact.session import GameConfig

LENGTHS = tuple(C.CONTAINERS_PER_COLOR)
SPECTATE = "None (watch the bots)"
# Who sits at a new table, seat by seat after yours: one house bot, as several of them can stall a game.
TABLE = ("heuristic", "house", "heuristic", "evolved", "heuristic")
SHORTCUTS = (
    ("Space", "Next: on to the rivals' next move"),
    ("Shift+Space", "On to the end of this rival's turn"),
    ("B  P  F  H  S  R  C  L", "Build, Produce, Factory buy, Harbor buy, Sail, Reprice, Call the Bank, Load"),
    ("+  /  -", "Take a loan  /  repay one"),
    ("E", "End the turn"),
    ("Backspace", "Undo (inside an action: back a step)"),
    ("Esc", "Cancel the action; close the log"),
    ("1-9,  Up/Down,  Enter", "Choose an option"),
    ("Digits,  Up/Down,  Enter", "Type an amount"),
    ("1-9 (picking)", "Select the container with that number; Enter takes the selected ones"),
    ("Left/Right,  Tab,  Space", "Move between containers, to the next place; select one"),
    ("Shift+Left/Right,  Ctrl+A", "Select more; all of them here"),
    ("F11", "Full screen on or off"),
    ("?", "This list"),
)


class SetupDialog(tk.Toplevel):
    """Asks for the game settings; `result` is a GameConfig, or None if cancelled."""

    def __init__(self, master: tk.Misc, evolved_available: bool, evolved_note: str,
                 previous: Optional[GameConfig] = None):
        super().__init__(master)
        self.title("Harbor Sim - new game")
        self.resizable(False, False)
        self.result: Optional[GameConfig] = None
        self.house_problem = house_bot_problem()
        self.kinds = [kind for kind in BOT_KINDS if (kind != "evolved" or evolved_available)
                      and (kind != "house" or not self.house_problem)]
        previous = previous or GameConfig()
        self.players = tk.IntVar(value=previous.players)
        self.length = tk.StringVar(value=previous.length)
        self.human = tk.StringVar()
        mine = (previous.colors[previous.human_seat] if previous.colors and previous.human_seat is not None
                and previous.human_seat < len(previous.colors) else C.PLAYER_COLORS[0])
        self.colour = tk.StringVar(value=mine.value.title())
        self.seed = tk.StringVar(value="")
        self.bot_vars: list[tk.StringVar] = []
        self.previous_bots = list(previous.bots)
        self._build(evolved_available, evolved_note, previous)
        self.transient(master)
        self.grab_set()

    def _build(self, evolved_available: bool, evolved_note: str, previous: GameConfig) -> None:
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Players").grid(row=0, column=0, sticky="w")
        ttk.Spinbox(frame, from_=3, to=5, width=5, textvariable=self.players, state="readonly",
                    command=lambda: self._set_human_choices(self._human_seat())).grid(row=0, column=1, sticky="w")
        ttk.Label(frame, text="Game length").grid(row=1, column=0, sticky="w")
        ttk.Combobox(frame, values=LENGTHS, textvariable=self.length, state="readonly", width=12).grid(
            row=1, column=1, sticky="w")
        ttk.Label(frame, text="Your seat").grid(row=2, column=0, sticky="w")
        self.human_box = ttk.Combobox(frame, textvariable=self.human, state="readonly", width=24)
        self.human_box.grid(row=2, column=1, sticky="w")
        self.human_box.bind("<<ComboboxSelected>>", lambda _: self._rebuild_seats())
        ttk.Label(frame, text="Your colour").grid(row=3, column=0, sticky="w")
        colour_box = ttk.Combobox(frame, values=[c.value.title() for c in C.PLAYER_COLORS], textvariable=self.colour,
                                  state="readonly", width=12)
        colour_box.grid(row=3, column=1, sticky="w")
        colour_box.bind("<<ComboboxSelected>>", lambda _: self._set_human_choices(self._human_seat()))
        ttk.Label(frame, text="Seed (blank = random)").grid(row=4, column=0, sticky="w")
        ttk.Entry(frame, textvariable=self.seed, width=12).grid(row=4, column=1, sticky="w")
        self.seats = ttk.LabelFrame(frame, text="Seats (the first player is drawn at random)", padding=6)
        self.seats.grid(row=5, column=0, columnspan=2, sticky="ew", pady=8)
        note = "Evolved bot: " + ("loaded from " + evolved_note.split("harbor_sim")[-1]
                                  if evolved_available else f"unavailable ({evolved_note})")
        if self.house_problem:
            note += f"\nHouse bot: unavailable ({self.house_problem})"
        ttk.Label(frame, text=note, wraplength=360, foreground="#555").grid(row=6, column=0, columnspan=2, sticky="w")
        buttons = ttk.Frame(frame)
        buttons.grid(row=7, column=0, columnspan=2, pady=(10, 0))
        ttk.Button(buttons, text="Start", command=self._ok).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left", padx=4)
        self._set_human_choices(previous.human_seat)

    def _colours(self, human: Optional[int]) -> tuple:
        """Each seat's colour: yours as chosen, the others the remaining colours in order."""
        count = self.players.get()
        if human is None:
            return C.PLAYER_COLORS[:count]
        mine = C.PlayerColor(self.colour.get().lower())
        others = iter(c for c in C.PLAYER_COLORS if c is not mine)
        return tuple(mine if seat == human else next(others) for seat in range(count))

    def _seat_label(self, seat: int, human: Optional[int] = None) -> str:
        return f"Seat {seat + 1} ({self._colours(human)[seat].value.title()})"

    def _set_human_choices(self, seat: Optional[int]) -> None:
        count = self.players.get()
        seat = None if seat is None else min(seat, count - 1)
        choices = [self._seat_label(k, k) for k in range(count)] + [SPECTATE]   # each with your colour
        self.human_box.configure(values=choices)
        self.human.set(SPECTATE if seat is None else choices[seat])
        self._rebuild_seats()

    def _human_seat(self) -> Optional[int]:
        value = self.human.get()
        return None if value == SPECTATE else int(value.split()[1]) - 1

    def _rebuild_seats(self) -> None:
        count = self.players.get()
        for child in self.seats.winfo_children():
            child.destroy()
        old = [var.get() for var in self.bot_vars] or [BOT_KINDS.get(k, "") for k in self.previous_bots]
        self.bot_vars = []
        human = self._human_seat()
        for seat in range(count):
            ttk.Label(self.seats, text=self._seat_label(seat, human), width=18).grid(row=seat, column=0, sticky="w")
            label = old[seat] if seat < len(old) and old[seat] in self._kind_labels() else BOT_KINDS[self._usual(seat, human)]
            var = tk.StringVar(value=label)
            self.bot_vars.append(var)
            if seat == human:
                ttk.Label(self.seats, text="You").grid(row=seat, column=1, sticky="w")
            else:
                ttk.Combobox(self.seats, values=self._kind_labels(), textvariable=var, state="readonly",
                             width=20).grid(row=seat, column=1, sticky="w")

    def _usual(self, seat: int, human: Optional[int]) -> str:
        kind = TABLE[(seat - (human or 0)) % self.players.get()]
        return kind if kind in self.kinds else "heuristic"

    def _kind_labels(self) -> list[str]:
        return [BOT_KINDS[kind] for kind in self.kinds]

    def _ok(self) -> None:
        text = self.seed.get().strip()
        if text and not text.lstrip("-").isdigit():
            self.seed.set("")
            return
        by_label = {BOT_KINDS[kind]: kind for kind in self.kinds}
        human = self._human_seat()
        self.result = GameConfig(players=self.players.get(), length=self.length.get(), human_seat=human,
                                 bots=[by_label.get(var.get(), self.kinds[0]) for var in self.bot_vars],
                                 seed=int(text) if text else None, colors=tuple(self._colours(human)))
        self.destroy()


class ConfirmDialog(tk.Toplevel):
    """Asks the human to confirm their turn at a commit point: it lists the turn's actions and
    why the turn must be confirmed now. "Confirm" makes it final; "Undo last" takes back the
    latest move; "Back" (when the latest move came from a flow) reopens that action at its last
    step. Closing the dialog is "Undo last"."""

    def __init__(self, master: tk.Misc, reason: str, actions: list[str], on_confirm: Callable[[], object],
                 on_undo: Callable[[], object], on_back: Optional[Callable[[], object]] = None):
        super().__init__(master)
        self.title("Harbor Sim - confirm your turn")
        self.resizable(False, False)
        frame = ttk.Frame(self, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=f"Confirm your turn: {reason}.", font=("Segoe UI", 11, "bold"),
                  wraplength=420).pack(anchor="w")
        ttk.Label(frame, text="This turn:", foreground="#555").pack(anchor="w", pady=(8, 2))
        for number, text in enumerate(actions, start=1):
            ttk.Label(frame, text=f"{number}. {text}", wraplength=420).pack(anchor="w", padx=(8, 0))
        buttons = ttk.Frame(frame)
        buttons.pack(pady=(14, 0))
        self.buttons: dict[str, ttk.Button] = {}
        rows = [("Confirm", on_confirm), ("Undo last", on_undo)] + ([("Back", on_back)] if on_back else [])
        for text, command in rows:
            self.buttons[text] = ttk.Button(buttons, text=text, command=command)
            self.buttons[text].pack(side="left", padx=4)
        self.protocol("WM_DELETE_WINDOW", on_undo)
        self.bind("<Return>", lambda _: on_confirm())
        self.transient(master)
        self.update_idletasks()
        x = master.winfo_rootx() + (master.winfo_width() - self.winfo_reqwidth()) // 3
        y = master.winfo_rooty() + (master.winfo_height() - self.winfo_reqheight()) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.after_idle(self._grab)

    def _grab(self) -> None:
        try:
            self.grab_set()
            self.buttons["Confirm"].focus_set()
        except tk.TclError:  # not viewable yet, or already closed
            pass


class EndDialog(tk.Toplevel):
    def __init__(self, master: tk.Misc, session, on_new_game: Callable[[], None]):
        super().__init__(master)
        self.title("Harbor Sim - final scores")
        self.resizable(False, False)
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        winners = session.winners()
        if session.stalled:
            headline = f"The game stalled and was stopped after {session.config.max_turns} turns. No winner."
        else:
            headline = "Winner: " + " and ".join(session.names[w] for w in winners)
        ttk.Label(frame, text=headline, font=("Segoe UI", 12, "bold")).grid(row=0, column=0, columnspan=9, sticky="w")
        columns = describe.SCORE_COLUMNS + ("Scoring card",)
        for col, title in enumerate(columns):
            ttk.Label(frame, text=title, font=("Segoe UI", 9, "bold")).grid(row=1, column=col, padx=6, sticky="w")
        cards = session.revealed_cards()
        for row, values in enumerate(describe.score_rows(session.scores(), session.names), start=2):
            seat = row - 2
            font = ("Segoe UI", 9, "bold") if seat in winners else ("Segoe UI", 9)
            for col, value in enumerate(values):
                ttk.Label(frame, text=value, font=font).grid(row=row, column=col, padx=6, sticky="w")
            card = describe.card_summary(cards[seat])
            ttk.Label(frame, text=card, font=("Segoe UI", 8)).grid(row=row, column=len(columns) - 1, padx=6, sticky="w")
        ttk.Label(frame, text="Total = cash + island + leftovers - $11 per loan. Ties go to the most factory stock.",
                  foreground="#555").grid(row=20, column=0, columnspan=9, sticky="w", pady=(8, 0))
        buttons = ttk.Frame(frame)
        buttons.grid(row=21, column=0, columnspan=9, pady=(10, 0))
        ttk.Button(buttons, text="New game", command=lambda: (self.destroy(), on_new_game())).pack(side="left", padx=4)
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side="left", padx=4)
        self.transient(master)
        self.update_idletasks()
        x = master.winfo_rootx() + (master.winfo_width() - self.winfo_reqwidth()) // 3
        y = master.winfo_rooty() + (master.winfo_height() - self.winfo_reqheight()) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")


def show_shortcuts(root: tk.Misc) -> None:
    """The keyboard shortcuts, in a small window (Esc or any click on Close shuts it)."""
    window = tk.Toplevel(root)
    window.title("Keyboard shortcuts")
    window.transient(root)
    frame = ttk.Frame(window, padding=12)
    frame.pack(fill="both", expand=True)
    for row, (keys, what) in enumerate(SHORTCUTS):
        ttk.Label(frame, text=keys, font=("Segoe UI", 10, "bold")).grid(row=row, column=0, sticky="w", padx=(0, 16))
        ttk.Label(frame, text=what).grid(row=row, column=1, sticky="w")
    ttk.Button(frame, text="Close", command=window.destroy).grid(row=len(SHORTCUTS), column=1, sticky="e",
                                                                   pady=(10, 0))
    window.bind("<Escape>", lambda _: window.destroy())
    window.focus_set()
