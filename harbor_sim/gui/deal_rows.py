"""Rows for the panels about talk and deals: a line with a sign that opens to show what was said, and an offer with the
buttons that answer it. A sign says what became of something (tools/pixel/art/deal_marks.py)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from ..interact.recap import Who
from . import lettering
from .choices import draw
from .panels import LINE, Row, Words
from .pixels import pixels
from .sheet import BUTTON_H, Sheet

SIGN_W = 14
BADGE_W = 12
SAID = 54                                         # where the words start after a turn and a company


def sign(sheet: Sheet, art: tuple, x: int, y: int) -> None:
    """A sign in its column, on a line whose words start at y."""
    picture = pixels(*art)
    draw(sheet, picture, x + (SIGN_W - 3 - picture.shape[1]) // 2, max(0, y + 4 - picture.shape[0] // 2))


@dataclass
class Marked(Words):
    """Words with a sign in front of them."""
    art: tuple = ()

    def __post_init__(self) -> None:
        self.indent = SIGN_W

    def height(self, width: int) -> int:
        return super().height(width) + 1

    def paint(self, sheet: Sheet, x, y, width, focus, first) -> None:
        super().paint(sheet, x, y, width, focus, first)
        sign(sheet, self.art, x, y + self.gap)


@dataclass
class Line(Row):
    """Something that was said: the turn, the company and the words."""
    number: int
    seat: int
    words: str
    colour: str = "white"
    colour_of: Callable[[int], str] = str
    art: tuple = ()                                # a sign before the words, for what is no part of a deal

    @property
    def _start(self) -> int:
        return SAID + SIGN_W * bool(self.art)

    def width(self) -> int:
        return self._start + min(206, lettering.width(self.words))

    def height(self, width: int) -> int:
        return (LINE + 1) * len(lettering.fill(self.words, width - self._start)) + 1

    def paint(self, sheet: Sheet, x, y, width, focus, first) -> None:
        sheet.words(f"Turn {self.number}", x, y + 1, "grey2")
        sheet.part(Who(self.seat), x + 40, y + 1, self.colour_of)
        if self.art:
            sign(sheet, self.art, x + SAID, y + 1)
        for k, words in enumerate(lettering.fill(self.words, width - self._start)):
            sheet.words(words, x + self._start, y + 1 + (LINE + 1) * k, self.colour)


@dataclass
class Entry(Row):
    """One negotiation: its sign, who said the latest offer to whom, what it says and when. A click or Space opens it: then `lines` are
    below, each (when, the seat that said it or None, words, colour)."""
    art: tuple
    seats: Sequence[int]
    text: str
    when: str
    opened: bool
    toggle: Callable[[], object]
    lines: Sequence[tuple[str, Optional[int], str, str]] = ()
    colour_of: Callable[[int], str] = str
    ink: str = "white"
    notes: Sequence[tuple[str, str]] = ()          # (words, colour) below its first line, open or not
    stops = 1
    ROOM = 250

    def _start(self) -> int:
        return SIGN_W + (BADGE_W + 6) * len(self.seats) - 3

    def _head(self, width: int) -> list[str]:
        return lettering.fill(self.text, width - self._start() - lettering.width(self.when) - 16)

    def _below(self, width: int) -> list[tuple]:
        """The lines below the first: (when, seat, words, colour). Only the first line of a longer text has the first two."""
        found = [("", None, part, colour) for words, colour in self.notes for part in lettering.fill(words, width - SIGN_W - 6)]
        return found + self._said(width)

    def _said(self, width: int) -> list[tuple]:
        found = []
        for when, seat, words, colour in self.lines if self.opened else ():
            for k, part in enumerate(lettering.fill(words, width - SAID)):
                found.append((when, seat, part, colour) if k == 0 else ("", None, part, colour))
        return found

    def width(self) -> int:
        return self.ROOM

    def height(self, width: int) -> int:
        below = self._below(width)
        return LINE * len(self._head(width)) + 4 + ((LINE + 1) * len(below) + 3 if below else 0)

    def paint(self, sheet: Sheet, x, y, width, focus, first) -> None:
        head = self._head(width)
        lit, h = focus is not None, LINE * len(head) + 3
        sheet.box(x - 4, y, x + width + 4, y + h, "yellow" if lit else "asphalt")
        sheet.box(x - 3, y + 1, x + width + 3, y + h - 1, "asphalt")
        sign(sheet, self.art, x, y + 2)
        for k, seat in enumerate(self.seats):
            at = x + SIGN_W + (BADGE_W + 6) * k
            sheet.part(Who(seat), at, y + 2, self.colour_of)
            if k:
                sheet.words(">", at - 6, y + 2, "grey2")
        for k, words in enumerate(head):
            sheet.words(words, x + self._start(), y + 2 + LINE * k, self.ink)
        sheet.words(self.when, x + width - 11 - lettering.width(self.when), y + 2, "grey2")
        for k in range(4):                         # an arrow: down where it can be opened, up where it is open
            row = y + 4 + (3 - k if self.opened else k)
            sheet.box(x + width - 7 + k, row, x + width - k, row + 1, "white")
        sheet.spot(x - 4, y, x + width + 4, y + h, "entry", command=self.toggle, value=first)
        below = self._below(width)
        notes = len(below) - sum(1 for _ in self._said(width))
        for k, (when, seat, words, colour) in enumerate(below):
            at = y + h + 2 + (LINE + 1) * k
            sheet.words(when, x + 2, at, "grey2")
            if seat is not None:
                sheet.part(Who(seat), x + 40, at, self.colour_of)
            sheet.words(words, x + (SIGN_W if k < notes else SAID), at, colour)

    def press(self):
        return self.toggle

    def type(self, name: str) -> bool:
        if name == "space":
            self.toggle()
        return name == "space"


@dataclass
class Reply(Row):
    """What somebody said to an offer of yours, or their offer to you, and the buttons for it: (words, key, command)."""
    seat: int
    text: str
    answers: Sequence[tuple[str, str, Callable[[], object]]] = ()
    colour_of: Callable[[int], str] = str
    art: Optional[tuple] = None
    ink: str = "white"
    ROOM = 250

    @property
    def stops(self) -> int:
        return int(bool(self.answers))

    def _start(self) -> int:
        return BADGE_W + 3 + SIGN_W * (self.art is not None)

    def _buttons(self) -> int:
        return sum(Sheet.button_width(words, key) + 4 for words, key, _ in self.answers)

    def width(self) -> int:
        return max(self._buttons() + self._start(), min(self.ROOM, self._start() + lettering.width(self.text)))

    def height(self, width: int) -> int:
        return LINE * len(lettering.fill(self.text, width - self._start())) + 6 + (BUTTON_H + 4) * bool(self.answers)

    def paint(self, sheet: Sheet, x, y, width, focus, first) -> None:
        lit = focus is not None
        if self.answers:
            h = self.height(width) - 1
            sheet.box(x - 4, y, x + width + 4, y + h, "yellow" if lit else "asphalt")
            sheet.box(x - 3, y + 1, x + width + 3, y + h - 1, "asphalt_dk")
        sheet.part(Who(self.seat), x, y + 3, self.colour_of)
        if self.art is not None:
            sign(sheet, self.art, x + BADGE_W, y + 3)
        lines = lettering.fill(self.text, width - self._start())
        for k, words in enumerate(lines):
            sheet.words(words, x + self._start(), y + 3 + LINE * k, self.ink)
        at = x + self._start()
        for words, key, command in self.answers:
            at = sheet.button(at, y + LINE * len(lines) + 5, words, "on", key if lit else "", command=command, value=first) + 4

    def press(self):
        """Enter answers nothing here: the letters do."""
        return lambda: None

    def type(self, name: str) -> bool:
        command = next((command for _, key, command in self.answers if key.lower() == name.lower()), None)
        if command is not None:
            command()
        return command is not None
