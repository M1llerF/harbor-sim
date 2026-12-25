"""Rows for panels (panels.py) in which something is chosen: one of a few faces, several of them, or a sum of money.

One value: plain faces, the chosen one has a white frame. Several values: a small box with a tick in front of each face,
and a click adds one or takes it out. A grey tick is only a suggestion, and the first click takes its place.
A line is one place for the keyboard, marked with a yellow bar and a yellow label. Left and Right go through everything
in it from one end to the other, with a dial as one of its faces, or along its boxes, where the one that Space ticks has a yellow frame. A letter
goes to the next face that begins with it, a digit is the number itself, and + and - turn the dial."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence

import numpy as np

from ..components import Color
from ..interact.recap import Goods, Who
from . import lettering
from .panels import Row
from .pixels import pixels
from .sheet import Sheet
from .tools.pixel.art.deal_marks import TICK_OFF, TICK_ON, TICK_PALE

H = 13
GAP = 3
DIAL = 9
WIDTH = 262
TICKS = {True: pixels(*TICK_ON), False: pixels(*TICK_OFF), None: pixels(*TICK_PALE)}      # None: suggested
PLUS, MINUS = ("plus", "equal", "KP_Add"), ("minus", "KP_Subtract")


@dataclass(frozen=True)
class Picture:
    """A small picture as a face, or a part of one: its rows and colours (pixels.py)."""
    rows: tuple
    colours: tuple

    @staticmethod
    def of(art: tuple) -> "Picture":
        return Picture(tuple(art[0]), tuple(art[1].items()))

    @property
    def rgba(self) -> np.ndarray:
        return pixels(self.rows, dict(self.colours))


def draw(sheet: Sheet, picture: np.ndarray, x: int, y: int) -> None:
    """A small picture at (x, y) of a sheet."""
    h, w = picture.shape[:2]
    seen = picture[..., 3] > 0
    sheet.a[y:y + h, x:x + w][seen] = picture[..., :3][seen]


def _pieces(face) -> tuple:
    return face if isinstance(face, tuple) else (face,)


def _piece_width(piece) -> int:
    return len(piece.rows[0]) if isinstance(piece, Picture) else 10 if isinstance(piece, (Color, Who)) else lettering.width(piece)


def face_width(face) -> int:
    pieces = _pieces(face)
    return sum(map(_piece_width, pieces)) + 3 * (len(pieces) - 1)


def paint_face(sheet: Sheet, face, x: int, y: int, ink: str, colour_of: Callable[[int], str]) -> int:
    """Words, a colour, a company or a picture, or some of them, on a line whose words start at y."""
    for piece in _pieces(face):
        if isinstance(piece, Picture):
            draw(sheet, piece.rgba, x, y + 4 - len(piece.rows) // 2)
        else:
            sheet.part(Goods((piece.value,)) if isinstance(piece, Color) else piece, x, y, colour_of, ink=ink)
        x += _piece_width(piece) + 3
    return x - 3


def _named(face) -> str:
    """The word that a face goes by at the keyboard."""
    return next((piece.value if isinstance(piece, Color) else piece for piece in _pieces(face) if isinstance(piece, (str, Color))), "")


@dataclass
class Choose(Row):
    """One choice: its faces side by side, or a dial if they are sums of money. `several`: any number of them can be
    chosen, and `value` is a tuple. `all_of` is then what the last face stands for, all of them. `cursor` keeps the place
    of the keyboard among the boxes from one painting to the next."""
    name: str
    options: Sequence[tuple[Any, Any]]             # (value, its face)
    value: Any
    change: Callable[[Any], object]                # with the new value, or with the one that is added or taken out
    dial: bool = False
    closed: Any = ()                               # values that cannot be chosen now, or {value: why}
    refuse: Callable[[str], object] = None         # is told why
    several: bool = False
    cursor: dict = field(default_factory=dict)     # (and where a dial was before another face was chosen)
    lit: Callable[[Any], bool] = None              # whether a value is chosen, if that is not plain from `value`
    say: Callable[[Any], str] = "${}".format       # the words for a value on a dial
    fresh: bool = False                            # what is chosen is only a suggestion so far
    stops = 1

    def _w(self, face) -> int:
        return face_width(face) + (4 if isinstance(face, (Color, Who)) else 7) + (9 if self.several else 0)

    def width(self) -> int:
        return 2 * DIAL + 8 + max(21 - 8, *(lettering.width(self.say(value)) for value, _ in self.options)) if self.dial else min(WIDTH, sum(self._w(face) + 1 for _, face in self.options) - 1)

    def places(self, width: int) -> list[tuple[int, int, int, tuple]]:
        """(x, line, width, option) for every face, on as many lines as it takes."""
        found, x, line = [], 0, 0
        for option in self.options:
            w = self._w(option[1])
            if x and x + w > width:
                x, line = 0, line + 1
            found.append((x, line, w, option))
            x += w + 1
        return found

    def height(self, width: int) -> int:
        return (1 if self.dial else self.places(width)[-1][1] + 1) * (H + 1) + 1

    def chosen(self, value) -> bool:
        return self.lit(value) if self.lit is not None else value in self.value if self.several else value == self.value

    @property
    def kept(self) -> Any:
        """Where the dial stands, or where it stood last while something else is chosen."""
        values = [value for value, _ in self.options]
        if self.value in values:
            self.cursor[self.name] = self.value
        last = self.cursor.get(self.name)
        return last if last in values else values[0]

    def paint(self, sheet: Sheet, x, y, width, focus, first, colour_of=str) -> None:
        lit = focus is not None
        if self.dial:
            self._paint_dial(sheet, x, y, lit, first)
            return
        at_key = self._at() if lit and self.several else None
        for k, (at, line, w, (value, face)) in enumerate(self.places(width)):
            left, top, chosen, closed = x + at, y + line * (H + 1), self.chosen(value), value in self.closed
            pale = chosen and self.several and self.fresh
            sheet.box(left, top, left + w, top + H, "yellow" if k == at_key else "white" if chosen and not pale else "ink")
            sheet.box(left + 1, top + 1, left + w - 1, top + H - 1, "wood_dk" if chosen and not pale else "asphalt_dk" if closed else "asphalt")
            ink = "steel" if closed else "white"
            start = left + (2 if isinstance(face, (Color, Who)) else 4)
            if self.several:
                draw(sheet, TICKS[None if pale else chosen], left + 3, top + 4)
                start += 9
            paint_face(sheet, face, start, top + 2, ink, colour_of)
            if not closed or self.refuse is not None:
                sheet.spot(left, top, left + w + 1, top + H + 1, self.name, command=lambda v=value: self.pick(v), value=first)

    def _paint_dial(self, sheet: Sheet, x: int, y: int, lit: bool, first: int) -> None:
        values = [value for value, _ in self.options]
        known = self.value in values
        for at, sign, end in ((x, -1, values[0]), (x + self.width() - DIAL, 1, values[-1])):
            sheet.box(at, y, at + DIAL, y + H, "ink")
            sheet.box(at + 1, y + 1, at + DIAL - 1, y + H - 1, "asphalt")
            sheet.words("-" if sign < 0 else "+", at + 3, y + 2, "steel" if self.value == end else "white")
            sheet.spot(at - 1, y, at + DIAL + 1, y + H + 1, self.name, command=lambda s=sign: self.turn(s), value=first)
        words = self.say(self.kept)
        sheet.words(words, x + (self.width() - lettering.width(words)) // 2, y + 2, "white" if known else "steel")
        if known:
            for a, b in ((y, y + 1), (y + H - 1, y + H)):
                sheet.box(x + DIAL, a, x + self.width() - DIAL, b, "white")

    def pick(self, value) -> None:
        """A click on a face."""
        if value in self.closed:
            if self.refuse is not None:
                self.refuse(self.closed[value] if isinstance(self.closed, dict) else "")
            return
        if self.several:
            self.cursor[self.name] = value
        self.change(value)

    def _at(self) -> int:
        """Where the keyboard stands among the boxes: where it last was, or at the first that is ticked."""
        values = [value for value, _ in self.options]
        if self.name in self.cursor and self.cursor[self.name] in values:
            return values.index(self.cursor[self.name])
        return next((k for k, value in enumerate(values) if self.chosen(value)), 0)

    def turn(self, delta: int, around: bool = False) -> bool:
        stop = lambda k, n: k % n if around and not self.dial else max(0, min(n - 1, k))  # noqa: E731
        if self.several:
            self.cursor[self.name] = self.options[stop(self._at() + delta, len(self.options))][0]
            return True
        values = [value for value, _ in self.options if value not in self.closed]
        if self.dial and self.value not in values:
            self.change(self.kept)
            return True
        k = values.index(self.value) + delta if self.value in values else 0
        self.change(values[stop(k, len(values))])
        return True

    def type(self, name: str) -> bool:
        """A digit is the number itself, and a second one after it makes a larger sum. A letter goes to the next face that
        begins with it. Space ticks, or goes on to the next one."""
        if name == "space":
            self.pick(self.options[self._at()][0]) if self.several else self.turn(1, True)
            return True
        digit, values = name.removeprefix("KP_"), [value for value, _ in self.options]
        if digit.isdigit():
            return self._digit(digit, values)
        if self.dial or len(name) != 1 or not name.isalpha():
            return False
        k = next((k for k, value in enumerate(values) if self.chosen(value)), -1) if not self.several else self._at() if self.name in self.cursor else -1
        if self.fresh and not self.several:
            k = -1                                 # (what is only suggested may well be what the letter means)
        found = [j % len(values) for j in range(k + 1, k + 1 + len(values))
                 if _named(self.options[j % len(values)][1]).lower().startswith(name.lower()) and values[j % len(values)] not in self.closed]
        if found:
            self.pick(values[found[0]])
        return True

    def _digit(self, digit: str, values: list) -> bool:
        faces = {(self.say(value) if self.dial else _named(face)).split(" ")[0]: value for value, face in self.options}
        if self.dial and type(values[0]) is int:
            typed = f"{self.value}{digit}" if type(self.value) is int else digit
            found = next((n for n in (int(typed), int(digit)) if n in values), None)
        elif digit in faces and faces[digit] not in self.closed:
            found = faces[digit]
        else:
            return any(face.isdigit() for face in faces)
        if found is not None:
            self.pick(found)
        return True


@dataclass
class InLine(Row):
    """One value to choose, after its label or below it (`over`): a list of faces, and a dial between them if there are
    many. All of it is one place for the keyboard."""
    choices: list[Choose]
    colour_of: Callable[[int], str] = str
    label: str = ""
    label_w: int = 0
    over: bool = False
    stops = 1

    def _start(self) -> int:
        return 0 if self.over else max(self.label_w, lettering.width(self.label) + 2 * GAP if self.label else 0)

    def _dialled(self) -> Optional[Choose]:
        return next((choice for choice in self.choices if choice.dial), None)

    def turn(self, delta: int) -> bool:
        """To the next face of the line. It stops at both ends, so that whoever goes on arrives at the last one. The dial is one
        of the faces, if there are others."""
        return self._go(delta, False)

    def _go(self, delta: int, around: bool) -> bool:
        if self.choices[0].several or len(self.choices) == 1:
            return self.choices[0].turn(delta, around)
        found = [(choice, value) for choice in self.choices for value in (
            [choice.kept] if choice.dial else [value for value, _ in choice.options if value not in choice.closed])]
        k = next((k for k, (choice, value) in enumerate(found) if choice.chosen(value)), -1 if delta > 0 else 0) + delta
        choice, value = found[k % len(found) if around else max(0, min(len(found) - 1, k))]
        choice.pick(value)
        return True

    def type(self, name: str) -> bool:
        if name in PLUS or name in MINUS:
            dial = self._dialled()
            return dial.turn(1 if name in PLUS else -1) if dial is not None else True
        if name == "space" and not self.choices[0].several:
            return self._go(1, True)
        if name.removeprefix("KP_").isdigit():
            return (self._dialled() or self.choices[0]).type(name)
        faces = [choice for choice in self.choices if not choice.dial]
        named = [choice for choice in faces if any(_named(face).lower().startswith(name.lower()) for _, face in choice.options)]
        return bool(faces) and (named or faces)[0].type(name)

    def _places(self, width: int) -> list[tuple[int, int, int]]:
        """(x, y, width) of each choice."""
        start = self._start()
        found, x, y, room = [], start, 1 + (lettering.LINE + 1) * self.over, width - start
        for choice in self.choices:
            w = min(choice.width(), room)
            if x > start and x + w > width:
                x, y = start, y + H + 1
            found.append((x, y, w))
            x, y = x + w + GAP, y + choice.height(w) - H - 2
        return found

    def width(self) -> int:
        return min(WIDTH, self._start() + sum(choice.width() + GAP for choice in self.choices) - GAP)

    def height(self, width: int) -> int:
        _, y, w = self._places(width)[-1]
        return y + self.choices[-1].height(w)

    def paint(self, sheet, x, y, width, focus, first) -> None:
        if focus is not None:
            sheet.box(x - 5, y + 1, x - 3, y + self.height(width) - 1, "yellow")
        sheet.words(self.label, x, y + (1 if self.over else 3), "yellow" if focus is not None else "white" if self.over else "grey2")
        for choice, (at, top, w) in zip(self.choices, self._places(width)):
            choice.paint(sheet, x + at, y + top, w, focus, first, self.colour_of)


@dataclass
class Fold(Row):
    """A part of a form that is folded up: its label, and what is chosen there. A click opens it, and so does the
    keyboard when it comes there."""
    label: str
    face: tuple
    open_up: Callable[[], object]
    colour_of: Callable[[int], str] = str
    label_w: int = 0
    stops = 1

    def width(self) -> int:
        return self.label_w + face_width(self.face) + 30

    def height(self, width: int) -> int:
        return H + 5

    def paint(self, sheet, x, y, width, focus, first) -> None:
        sheet.box(x - 3, y + 1, x + width + 3, y + H + 3, "yellow" if focus is not None else "ink")
        sheet.box(x - 2, y + 2, x + width + 2, y + H + 2, "asphalt")
        sheet.words(self.label, x + 1, y + 4, "grey1")
        paint_face(sheet, self.face, x + max(self.label_w, lettering.width(self.label) + 8), y + 4, "white", self.colour_of)
        for k in range(4):
            sheet.box(x + width - 9 + k, y + 6 + k, x + width - 2 - k, y + 7 + k, "white")
        sheet.spot(x - 3, y + 1, x + width + 3, y + H + 3, self.label, command=self.open_up, value=first)

    def arrive(self) -> None:
        self.open_up()
