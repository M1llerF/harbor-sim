"""Whose turn it is, said loudly: a band when your own turn begins, and the hand over between several people.

A band in the colour of their company says whose turn it is. Until they press Enter or click, nothing of theirs is
shown and nothing can be done for them (`session.handing`). For one person the band only passes by, and END TURN
rests for that moment, as NEXT was just in its place. `HandOver` is a part of the window (app.py)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from ..decisions import ChooseAction, ChooseBid, ChooseRunoffBid
from . import lettering
from .panels import Button, Panel, Row, Told, Words
from .sheet import PLAYER_PLATE, Sheet
from .tools.pixel.art.companies import THEMES
from .tools.pixel.art.logos import logo
from .tools.pixel.art.offshore_bank import text
from .tools.pixel.font import text_size

BAND_H = 34
BEGIN_MS = 1200                                   # how long the band of your own turn stays, and END TURN rests
QUIET_MS = 500                                    # a key pressed for the one before counts for nothing


@dataclass
class Band(Row):
    """A company's logo and a line in the big letters of the boards' cash, on its colour."""
    colour: str
    words: str

    def width(self) -> int:
        return 40 + text_size(self.words, 2)[0]

    def height(self, width: int) -> int:
        return BAND_H + 5

    def paint(self, sheet, x, y, width, focus, first) -> None:
        plate = PLAYER_PLATE.get(self.colour, self.colour)
        sheet.box(x - 6, y, x + width + 6, y + BAND_H, "white")
        sheet.box(x - 6, y + 1, x + width + 6, y + BAND_H - 1, plate)
        picture = logo(self.colour)
        sheet.box(x, y + 6, x + picture.width + 4, y + 10 + picture.height, "ink")
        for j in range(picture.height):
            for i in range(picture.width):
                pixel = picture.getpixel((i, j))
                if len(pixel) < 4 or pixel[3]:
                    sheet.a[y + 8 + j, x + 2 + i] = pixel[:3]
        text(sheet.cv, self.words, x + 32, y + BAND_H // 2 - 7, "white", scale=2)


def hand_over(session, take: Callable[[], object]) -> Panel:
    """The panel that asks for the next person: who, for what, and what the one before did."""
    seat = session.human
    name, colour = session.names[seat], session.committed.players[seat].color.value
    pending = session.state.pending
    turn, bid = isinstance(pending, ChooseAction), isinstance(pending, (ChooseBid, ChooseRunoffBid))
    title = f"{name}'S " + ("TURN" if turn else "SECRET BID" if bid else "ANSWER")
    company = THEMES[colour]["name"].title()
    rows: list[Row] = [Band(colour, title.upper()), Words(
        f"{company}, " + ("bid for a cargo. Everyone else, look away now." if bid else "take the controls." if turn else
                          "this is for you to decide."), "white", gap=2)]
    last = session.recaps.last
    if turn and last is not None and last.seat in session.humans and last.steps:
        rows.append(Words(f"What {session.names[last.seat]} did:", "grey2", gap=4))
        rows += [Told(k, step.parts, lambda s: session.committed.players[s].color.value, step.seat)
                 for k, step in enumerate(last.steps, start=1)]
    return Panel("", rows, [Button(f"I am {name}, go on", take, "Enter", go=True)], room=300, escape=lambda: None)


class HandOver:
    # --- one person's own turn ---
    def _begin_turn(self) -> None:
        """Announces the turn of the one at the controls, once, after the rivals' turns."""
        session = self.session
        if (session.turn is not None or session.over or self.watching or not session.human_to_move
                or not isinstance(session.state.pending, ChooseAction) or self.begun == session.committed.turn):
            return
        self.begun = session.committed.turn
        if session.moves_played:
            self._begin_over()
            self.beginning = self.root.after(BEGIN_MS, self._begin_over)

    def _begin_over(self) -> None:
        if self.beginning is not None:
            self.root.after_cancel(self.beginning)
            self.beginning = None
            self.renderer.clear("begin")
            self.chrome.refresh()

    def _place_begin(self) -> None:
        """Draws the band low on the table, after every redraw."""
        self.renderer.clear("begin")
        if self.beginning is None or self.session.shared or self.tutorial is not None:
            return
        band = Band(self.session.committed.players[self.session.human].color.value, "YOUR TURN")
        sheet = Sheet(band.width() + 12, BAND_H, "ink")
        band.paint(sheet, 6, 0, band.width(), None, 0)
        self.renderer.stamp(sheet.rgba, *self.renderer.to_canvas(320 - sheet.w // 2, 288 - BAND_H // 2), "begin")

    # --- several people ---
    def _call(self) -> None:
        """Asks for the next person, once what came before has been seen."""
        session = self.session
        if session.handing is None or session.over:
            self._close_hand_over()
        elif self.hand_panel is None or not self.hand_panel.open:
            self.message("")
            self.asked_at = self.root.after(QUIET_MS, self._ask_now)
            self.hand_panel = self.panels.open(hand_over(session, self.take_over))

    def _ask_now(self) -> None:
        self.asked_at = None

    def _close_hand_over(self) -> None:
        if self.hand_panel is not None:
            self.hand_panel.close()
        self.hand_panel = None

    def take_over(self) -> None:
        """The next person is at the controls: from here on they see what is theirs."""
        if self.asked_at is not None:
            return
        self.session.take()
        self._close_hand_over()
        self.refresh()
        self._go_on()
