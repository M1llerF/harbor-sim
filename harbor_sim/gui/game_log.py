"""The game log over the pixel table's right column, opened from the control strip."""

from __future__ import annotations

import tkinter as tk
from tkinter.scrolledtext import ScrolledText

from .pixels import hex_colour
from .strip_painter import TOP

FAMILY = "Segoe UI"


class LogPanel:
    def __init__(self, app):
        self.app = app
        self.open = False
        self.frame = tk.Frame(app.canvas, background=hex_colour("ink"), bd=0)
        self.text = ScrolledText(self.frame, wrap="word", state="disabled", takefocus=0, relief="flat",
                                 background=hex_colour("asphalt_dk"), foreground=hex_colour("grey1"), font=(FAMILY, 9),
                                 padx=6, pady=4, insertbackground=hex_colour("white"))
        self.text.pack(fill="both", expand=True, padx=1, pady=1)
        self.text.tag_configure("turn", foreground=hex_colour("yellow"), font=(FAMILY, 9, "bold"))
        self.text.tag_configure("you", foreground=hex_colour("orange"))
        self.text.tag_configure("talk", foreground=hex_colour("white"), lmargin1=12, lmargin2=12)

    def place(self) -> None:
        canvas, renderer = self.app.canvas, self.app.renderer
        canvas.delete("log")
        if not self.open:
            return
        x0, y0 = renderer.to_canvas(427, 150)
        x1, y1 = renderer.to_canvas(638, TOP - 2)
        canvas.create_window(x0, y0, window=self.frame, anchor="nw", width=int(x1 - x0), height=int(y1 - y0),
                             tags=("log",))
        size = max(11, round(renderer.scale * 4.4))
        self.text.configure(font=(FAMILY, -size))
        self.text.tag_configure("turn", font=(FAMILY, -size, "bold"))
        self.text.see("end")

    def clear(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def append(self, lines: list[tuple[str, str]]) -> None:
        self.text.configure(state="normal")
        for line, tag in lines:
            self.text.insert("end", line + "\n", tag)
        self.text.configure(state="disabled")
        self.text.see("end")
