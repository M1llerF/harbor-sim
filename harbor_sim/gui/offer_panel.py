"""The panel for an offer of your own (interact/own_offer.py): what you want, what you give for it and the time.

Every choice lies open and takes one click. By keyboard Up and Down go from one to the next, Left and Right change it, a
digit sets a number or a price, and Enter makes the offer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence

from ..components import Color
from ..interact import wording
from ..interact.own_offer import CHOICES, Half, OwnOffer
from ..parley import OPEN
from ..interact.recap import Goods, Who
from ..state import Side
from . import lettering
from .panels import Button, Panel, Row, Words
from .sheet import Sheet

H = 13
GAP = 3
DIAL = 9
WIDTH = 244
SIDES = {Side.FACTORY: "factory", Side.HARBOR: "harbor"}


@dataclass
class Choose(Row):
    """One choice: its faces side by side, or a dial if they are sums of money. A face is words, a colour or a company."""
    name: str
    options: Sequence[tuple[Any, Any]]             # (value, its face)
    value: Any
    change: Callable[[Any], object]
    dial: bool = False
    closed: Sequence[Any] = ()                     # values that cannot be chosen now
    stops = 1

    def _w(self, face) -> int:
        return 14 if isinstance(face, (Color, Who)) else lettering.width(face) + 7

    def width(self) -> int:
        return 2 * DIAL + 21 if self.dial else min(WIDTH, sum(self._w(face) + 1 for _, face in self.options) - 1)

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

    def paint(self, sheet: Sheet, x, y, width, focus, first, colour_of=str) -> None:
        lit = focus is not None
        if self.dial:
            self._paint_dial(sheet, x, y, lit, first)
            return
        for at, line, w, (value, face) in self.places(width):
            left, top, chosen = x + at, y + line * (H + 1), value == self.value
            sheet.box(left, top, left + w, top + H, "yellow" if chosen and lit else "white" if chosen else "ink")
            sheet.box(left + 1, top + 1, left + w - 1, top + H - 1, "wood_dk" if chosen else "asphalt")
            ink = "yellow" if chosen and lit else "steel" if value in self.closed else "white"
            sheet.part(Goods((face.value,)) if isinstance(face, Color) else face, left + (2 if isinstance(face, (Color, Who)) else 4),
                       top + 2, colour_of, ink=ink)
            if value not in self.closed:
                sheet.spot(left, top, left + w + 1, top + H + 1, self.name, command=lambda v=value: self.change(v), value=first)

    def _paint_dial(self, sheet: Sheet, x: int, y: int, lit: bool, first: int) -> None:
        values = [value for value, _ in self.options]
        for at, sign, end in ((x, -1, values[0]), (x + self.width() - DIAL, 1, values[-1])):
            sheet.box(at, y, at + DIAL, y + H, "yellow" if lit else "ink")
            sheet.box(at + 1, y + 1, at + DIAL - 1, y + H - 1, "asphalt")
            sheet.words("-" if sign < 0 else "+", at + 3, y + 2, "steel" if self.value == end else "white")
            sheet.spot(at - 1, y, at + DIAL + 1, y + H + 1, self.name, command=lambda s=sign: self.turn(s), value=first)
        words = f"${self.value}"
        sheet.words(words, x + (self.width() - lettering.width(words)) // 2, y + 2, "yellow" if lit else "white")

    def turn(self, delta: int) -> bool:
        values = [value for value, _ in self.options if value not in self.closed]
        k = values.index(self.value) + delta
        self.change(values[max(0, min(len(values) - 1, k)) if self.dial else k % len(values)])
        return True

    def type(self, name: str) -> bool:
        """A digit is the number itself. A second one after it makes a larger sum."""
        digit, values = name.removeprefix("KP_"), [value for value, _ in self.options]
        if not digit.isdigit() or type(self.value) is not int or self.name in ("time", "seat"):
            return False
        found = next((n for n in (int(f"{self.value}{digit}"), int(digit)) if n in values), None)
        if found is not None:
            self.change(found)
        return True


@dataclass
class InLine(Row):
    """Some choices in one line, each with its own place for the keyboard."""
    choices: list[Choose]
    colour_of: Callable[[int], str] = str
    label: str = ""

    @property
    def stops(self) -> int:
        return len(self.choices)

    def stop(self, k: int) -> Row:
        return self.choices[k]

    def width(self) -> int:
        return self._start() + sum(choice.width() + 2 * GAP for choice in self.choices)

    def _start(self) -> int:
        return lettering.width(self.label) + 2 * GAP if self.label else 0

    def height(self, width: int) -> int:
        return H + 4

    def paint(self, sheet, x, y, width, focus, first) -> None:
        sheet.words(self.label, x, y + 3, "grey2")
        x += self._start()
        for k, choice in enumerate(self.choices):
            choice.paint(sheet, x, y + 1, choice.width(), 0 if focus == k else None, first + k, self.colour_of)
            x += choice.width() + 2 * GAP


def offer_panel(offer: OwnOffer, session, send: Callable[[], object], back: Callable[[], object], place) -> Panel:
    """The panel that puts an offer together. It is painted anew from `offer` after every choice."""
    def deeds(half: Half, name: str, nothing: bool) -> Choose:
        faces = [(choice.deed, getattr(choice, name)) for choice in CHOICES]
        return Choose(name, [(None, "nothing")] * nothing + faces, half.deed, lambda deed: offer.choose(half, deed))

    def details(half: Half) -> list[Row]:
        def face(part: str, value) -> Any:
            return (SIDES[value] if part == "side" else Who(value) if part == "seat" else value if part == "color" else
                    wording.time_name(*value) if part == "time" else str(value))

        def choose(part: str) -> Choose:
            now, dial = half.values[part], part == "price"
            return Choose(part, [(value, face(part, value)) for value in offer.options(half, part) if value is not OPEN],
                          now[0] if offer.several(half, part) else now, lambda value: offer.set(half, part, value), dial=dial)
        lines = [[part for part in half.parts if (part == "time") == late] for late in (False, True)]
        return [InLine([choose(part) for part in line], lambda seat: session.committed.players[seat].color.value) for line in lines if line]

    def rows() -> list[Row]:
        said = wording.sentence(*offer.terms, session.companies)
        return [Words("I want you to", "grey2"), deeds(offer.ask, "ask", False), *details(offer.ask),
                Words("In return I", "grey2", gap=1), deeds(offer.give, "give", True), *(() if offer.one_sale else details(offer.give)),
                Words(f"\"{said}\"", "yellow", gap=2), *([Words(offer.missing, "grey2")] if offer.missing else [])]
    panel = Panel(f"Your offer to {session.companies[offer.first]}", rows, [
        Button("Offer", send, "Enter", go=True), Button("Back", back, "Esc")], modal=False, popup=True, escape=back, place=place, room=WIDTH)
    panel.focus = 0
    return panel
