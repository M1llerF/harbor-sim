"""The Who's who panel: every rival's character and what they seem to be up to."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .pixels import hex_colour
from .talk import PLATE


class WhosWho(tk.Toplevel):
    """Each rival's character and what they seem to be up to; it follows the game while it is open."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("Who's who")
        self.resizable(False, False)
        self.transient(app.root)
        self.frame = ttk.Frame(self, padding=12)
        self.frame.pack(fill="both", expand=True)
        self.rows: dict[int, dict[str, tk.StringVar]] = {}
        self.session = None
        self.bind("<Escape>", lambda _: self.destroy())
        self.update_rows()

    def _build(self) -> None:
        for child in self.frame.winfo_children():
            child.destroy()
        self.session, self.rows = self.app.session, {}
        talk = self.session.talk
        for k, seat in enumerate(sorted(talk.speakers)):
            box = ttk.Frame(self.frame, padding=(0, 0, 0, 10))
            box.grid(row=k, column=0, sticky="w")
            colour = self.session.committed.players[seat].color.value
            tk.Frame(box, width=8, background=hex_colour(PLATE[colour])).pack(side="left", fill="y", padx=(0, 8))
            words = ttk.Frame(box)
            words.pack(side="left")
            ttk.Label(words, text=talk.names[seat], font=("Segoe UI", 11, "bold")).pack(anchor="w")
            ttk.Label(words, text=talk.personas[seat].manner, foreground="#555").pack(anchor="w")
            self.rows[seat] = {key: tk.StringVar(self) for key in ("now", "habits")}
            ttk.Label(words, textvariable=self.rows[seat]["now"], font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(4, 0))
            ttk.Label(words, textvariable=self.rows[seat]["habits"]).pack(anchor="w")
        ttk.Label(self.frame, foreground="#555", wraplength=420,
                  text="Based on what everyone at the table can see. When a rival names a number for a sealed bid, "
                       "it may be true or a bluff: some keep their word more than others.").grid(row=9, column=0, sticky="w")
        ttk.Button(self.frame, text="Close", command=self.destroy).grid(row=10, column=0, sticky="e", pady=(8, 0))

    def update_rows(self) -> None:
        if self.app.session is None:
            return
        if self.session is not self.app.session:
            self._build()
        for seat, row in self.rows.items():
            reading = self.session.reading(seat)
            row["now"].set(f"{reading.now}: {reading.why}")
            bluffs, true = self.session.talk.kept_word[seat]
            told = f" Named {bluffs + true} bid{'s' if bluffs + true > 1 else ''}: {true} true." if bluffs + true else ""
            row["habits"].set(reading.habits + told)
