"""The rivals' side of the window: speech bubbles from their ships and the Who's who panel.

`TalkBubbles` shows what `session.talk` has said since it last looked, in pixel lettering on the table's own
640 x 360 grid. One conversation at a time: its lines follow one another, each stays only as long as it takes
to read, and all of it goes when the turn (or the delivery) it was about is over. A remark made meanwhile is
left to the log unless it is big news. It only draws: who speaks, and when, is decided in
interact/table_talk.py. `WhosWho` lists every rival's character and what they seem to be up to."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Optional

import numpy as np
from PIL import Image, ImageTk

from ..interact.table_talk import BIG
from . import lettering
from .strip import _hex
from .tools.pixel.art.master import MASTER

SHOW_MS, SHOW_LETTER_MS = 1300, 42      # how long a line stays: a moment, and more for each letter
BEAT_SHARE = 0.6                        # the answer comes after this share of the line before it
ABOUT_BIDS = {"claim", "out", "pitch"}  # said about a delivery's bids: stale once they are open
WIDTH = 170                             # logical pixels a line of words may take
TAIL = 4                                # the least water between a ship and its bubble
PLATE = {"orange": "orange", "purple": "purple", "teal": "teal", "pink": "pink", "black": "asphalt"}
NAME = {**{colour: f"{colour}_dk" for colour in PLATE}, "black": "red_dk"}


def reading_ms(text: str) -> int:
    return SHOW_MS + SHOW_LETTER_MS * len(text)


def photo(master: tk.Misc, rgba: np.ndarray, scale: int) -> ImageTk.PhotoImage:
    """A 1x picture as a canvas image, every pixel `scale` screen pixels wide."""
    big = np.repeat(np.repeat(rgba, scale, axis=0), scale, axis=1)
    return ImageTk.PhotoImage(Image.fromarray(np.ascontiguousarray(big), "RGBA"), master=master)


def bubble(name: str, text: str, colour: str) -> np.ndarray:
    """A bubble's plate with its words, at 1x: "Name: text", the name in the company's colour."""
    lines = lettering.wrap(f"{name}: {text}", WIDTH)
    w = max(map(lettering.width, lines)) + 10
    h = lettering.LINE * len(lines) + 6
    a = np.zeros((h, w, 4), np.uint8)
    a[1:-1, :] = a[:, 1:-1] = (*MASTER[PLATE[colour]], 255)
    a[2:-2, 1:-1] = a[1:-1, 2:-2] = (*MASTER["white"], 255)
    for k, words in enumerate(lines):
        x, y = (w - lettering.width(words)) // 2, 4 + k * lettering.LINE
        lettering.stamp(a, words, x, y, MASTER["ink"])
        if k == 0:
            lettering.stamp(a, words[:len(name) + 1], x, y, MASTER[NAME[colour]])
    return a


class TalkBubbles:
    def __init__(self, app):
        self.app = app
        self.heard = 0
        self.waiting: list = []                  # the running conversation's lines still to come
        self.showing: dict[int, tuple] = {}      # seat -> (speech, after id, its plate)
        self.next_line: Optional[str] = None
        self.images: list = []

    def start(self) -> None:
        """A new game: forget the old table's words (the greetings are heard at the first refresh)."""
        self.silence()
        self.heard = 0

    def listen(self) -> None:
        """Starts the newest conversation, unless one is running that matters as much."""
        session = self.app.session
        speeches = [speech for _, speech in session.talk.speeches]
        new, self.heard = speeches[self.heard:], len(speeches)
        if session.committed.delivery is None or not session.committed.delivery.waiting:
            if any(speech.kind in ABOUT_BIDS for speech, *_ in self.showing.values()):
                self.silence()
        if not new or not self.app.talking.get():
            return
        openers = [k for k, speech in enumerate(new) if speech.beat == 0]
        first = next((k for k in reversed(openers) if new[k].kind in BIG), openers[-1] if openers else 0)
        after = next((k for k in openers if k > first), len(new))
        if (self.showing or self.waiting) and new[first].kind not in BIG:
            return
        self.silence()
        self.waiting = new[first:after]
        self._speak()

    def _speak(self) -> None:
        """The conversation's next line."""
        self.next_line = None
        if not self.waiting:
            return
        speech = self.waiting.pop(0)
        root, session = self.app.root, self.app.session
        self._drop(speech.seat)
        colour = session.committed.players[speech.seat].color.value
        time = reading_ms(speech.text)
        self.showing[speech.seat] = (speech, root.after(time, lambda: self._end(speech.seat)),
                                     bubble(speech.name.split(" (")[0], speech.text, colour), colour)
        if self.waiting:
            self.next_line = root.after(int(time * BEAT_SHARE), self._speak)
        self.place()

    def silence(self) -> None:
        """Takes the conversation away: its turn is over, or the menu's switch is off."""
        if self.next_line is not None:
            self.app.root.after_cancel(self.next_line)
        self.next_line, self.waiting = None, []
        for seat in list(self.showing):
            self._drop(seat)
        self.app.canvas.delete("talk")

    def time_left(self) -> int:
        """Milliseconds until the running conversation has been read."""
        lines = [speech.text for speech, *_ in self.showing.values()] + [speech.text for speech in self.waiting]
        times = [reading_ms(text) for text in lines]
        return int(sum(times[:-1]) * BEAT_SHARE + times[-1]) if times else 0

    def _drop(self, seat: int) -> None:
        if seat in self.showing:
            self.app.root.after_cancel(self.showing.pop(seat)[1])

    def _end(self, seat: int) -> None:
        self.showing.pop(seat, None)
        self.place()

    def place(self) -> None:
        """Draws the bubbles on the open water, each pointing at its speaker's ship (after every redraw, as
        the renderer clears the table)."""
        app = self.app
        canvas, renderer, scene = app.canvas, app.renderer, app.scene
        canvas.delete("talk")
        self.images = []
        if not hasattr(scene, "speech_spot") or app.drawn_state is None:   # the photo table: its log has the words
            return
        scale, middle = int(renderer.scale), sum(scene.speech_lane) // 2
        made = sorted(((scene.speech_spot(app.drawn_state, seat), plate, colour)
                       for seat, (_, _, plate, colour) in self.showing.items()), key=lambda m: m[0][0])
        centres = spread([(ship[0], plate.shape[1] / 2) for ship, plate, _ in made], 2, 638, 3)
        for (ship, plate, colour), x in zip(made, centres):
            h, w = plate.shape[:2]
            sx, sy = round(ship[0]), round(ship[1])
            below = sy < middle
            left = round(x - w / 2)
            top = max(middle - h // 2, sy + TAIL) if below else min(middle - h // 2, sy - TAIL - h)
            picture, x0, y0 = _with_tail(plate, left, top, sx, sy, colour)
            self.images.append(photo(app.root, picture, scale))
            canvas.create_image(*renderer.to_canvas(x0, y0), image=self.images[-1], anchor="nw", tags=("talk",))


def _with_tail(plate: np.ndarray, left: int, top: int, sx: int, sy: int, colour: str) -> tuple[np.ndarray, int, int]:
    """The plate and a stepped tail from its edge to (sx, sy), as one picture and where it goes."""
    h, w = plate.shape[:2]
    x0, x1, y0, y1 = min(left, sx - 1), max(left + w, sx + 2), min(top, sy), max(top + h, sy + 1)
    a = np.zeros((y1 - y0, x1 - x0, 4), np.uint8)
    a[top - y0:top - y0 + h, left - x0:left - x0 + w] = plate
    root = min(max(sx, left + 6), left + w - 7)
    edge = top if sy < top else top + h - 1                  # the plate's side the tail leaves by
    rows = range(edge, sy, -1 if sy < edge else 1)
    for k, y in enumerate(rows):
        t = k / max(1, len(rows))
        middle, half = round(root + (sx - root) * t), round(3 * (1 - t))
        step = abs(sx - root) // max(1, len(rows))           # a slanting tail stays joined from row to row
        a[y - y0, max(0, middle - half - 1 - step - x0):middle + half + 2 + step - x0] = (*MASTER[PLATE[colour]], 255)
        if half or k == 0:
            a[y - y0, max(0, middle - half - step - x0):middle + half + 1 + step - x0] = (*MASTER["white"], 255)
    return a, x0, y0


def spread(wanted: list[tuple[float, float]], left: float, right: float, gap: float) -> list[float]:
    """Centres for bubbles (wanted centre, half width), sorted by centre: as near as they can be to where they
    want to be without touching each other or leaving [left, right]."""
    centres, edge = [], left
    for x, half in wanted:
        centres.append(max(x, edge + half))
        edge = centres[-1] + half + gap
    edge = right
    for k in range(len(wanted) - 1, -1, -1):
        centres[k] = min(centres[k], edge - wanted[k][1])
        edge = centres[k] - wanted[k][1] - gap
    return centres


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
            tk.Frame(box, width=8, background=_hex(PLATE[colour])).pack(side="left", fill="y", padx=(0, 8))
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
