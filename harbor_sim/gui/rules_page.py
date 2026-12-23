"""The rules in the window: a panel with a few short pages. The words are in rules_text.py.

The pictures are pieces of the table, painted by the table's own painters and cut out."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable, Optional

import numpy as np

from .. import components as C
from . import lettering
from .panels import LINE, Button, Panel, Row, Words
from .rules_text import PAGES, Page
from .strip_painter import StripPainter
from .tools.pixel.art import board, buildings
from .tools.pixel.art import container_island as ci
from .tools.pixel.art import offshore_bank as bank
from .tools.pixel.art.companies import THEMES
from .tools.pixel.art.master import MASTER

WIDTH = 344
NAMES_W = 60                                      # the column of the lines' short names
GAP = 4                                           # between lines, and round the pictures

STORES = dict(factories=("red", "blue"), warehouses=3, factory={3: ("blue",), 2: ("red", "blue"), 1: ("red",)},
              harbor={5: ("green",), 4: ("white", "yellow")}, cash=14, loans=1)
VISITORS = (("teal", ((0, "white"), (1, "green"))), ("black", ()))
CARGO = (("purple", tuple(enumerate(("red", "white", "green", "blue")))),)
ISLAND = {"orange": ("red", "white", "yellow"), "purple": ("green", "green"), "teal": ("yellow",), "pink": ("blue", "red"),
          "black": ("white", "blue", "red", "yellow")}


def _paint(size: tuple[int, int], steps) -> np.ndarray:
    cv = ci.Canvas(np.full((size[1], size[0], 3), MASTER["deep"], np.uint8))
    for step in steps:
        step.draw(cv)
    return cv.a


@lru_cache(maxsize=None)
def _board() -> np.ndarray:
    return _paint(board.CELL, board.steps("orange", STORES, VISITORS))


@lru_cache(maxsize=None)
def _island() -> np.ndarray:
    return _paint(ci.CELL, [*ci.steps(ISLAND, ctx={}), *ci.dock_steps(CARGO)])


@lru_cache(maxsize=None)
def _bank() -> np.ndarray:
    return _paint(bank.CELL, bank.steps(**bank.SAMPLE))


def _factories() -> np.ndarray:
    """One factory of each colour, side by side."""
    cv = ci.Canvas(np.full((25, 35 * len(C.COLORS) + 1, 3), MASTER["sand"], np.uint8))
    for k, colour in enumerate(C.COLORS):
        buildings.factory(cv, 35 * k + 1, 0, colour.value, THEMES["orange"])
    return cv.a


def _strip() -> np.ndarray:
    strip = StripPainter()
    strip.turn("orange", 1, 3, C.ACTIONS_PER_TURN)
    strip.toolbar({}, {})
    strip.score([colour.value for colour in C.SCORING_CARDS[0]])
    return strip.a


@dataclass(frozen=True)
class Picture:
    """A piece of a painting: its left, top, right and bottom."""
    painting: Callable[[], np.ndarray]
    box: tuple[int, int, int, int]

    @property
    def size(self) -> tuple[int, int]:
        x0, y0, x1, y1 = self.box
        return x1 - x0, y1 - y0


PICTURES = {
    "island": Picture(_island, (62, 26, 210, 96)),
    "quay": Picture(_board, (0, 0, 150, 70)),
    "actions": Picture(_strip, (0, 0, 295, 28)),
    "factories": Picture(_factories, (0, 0, 176, 25)),
    "lots": Picture(_board, (3, 76, 40, 124)),
    "sheds": Picture(_board, (175, 66, 210, 124)),
    "stores": Picture(_board, (38, 26, 178, 124)),
    "moored": Picture(_board, (0, 0, 213, 66)),
    "cargo": Picture(_island, (0, 0, 110, 58)),
    "pads": Picture(_island, (110, 50, 210, 108)),
    "exchange": Picture(_bank, (108, 29, 208, 122)),
    "bays": Picture(_bank, (6, 52, 106, 145)),
    "panel": Picture(_board, (5, 124, 208, 145)),
    "card": Picture(_strip, (486, 0, 554, 28)),
    "pad": Picture(_island, (64, 30, 122, 84)),
}


@lru_cache(maxsize=None)
def picture(name: str) -> np.ndarray:
    x0, y0, x1, y1 = PICTURES[name].box
    return PICTURES[name].painting()[y0:y1, x0:x1].copy()


@dataclass
class Pictures(Row):
    """A page's pictures side by side."""
    names: tuple[str, ...]

    def width(self) -> int:
        return sum(PICTURES[name].size[0] + 2 for name in self.names) + 3 * GAP * (len(self.names) - 1)

    def height(self, width: int) -> int:
        return max(PICTURES[name].size[1] for name in self.names) + 2 + 2 * GAP

    def paint(self, sheet, x, y, width, focus, first) -> None:
        x += (width - self.width()) // 2
        for name in self.names:
            w, h = PICTURES[name].size
            top = y + (self.height(width) - h) // 2
            sheet.box(x, top - 1, x + w + 2, top + h + 1, "ink")
            sheet.a[top:top + h, x + 1:x + 1 + w] = picture(name)
            x += w + 2 + 3 * GAP


@dataclass
class Named(Row):
    """A short name, and beside it what there is to say about it."""
    name: str
    text: str

    def width(self) -> int:
        return NAMES_W + lettering.width(self.text)

    def height(self, width: int) -> int:
        return GAP + LINE * len(lettering.fill(self.text, width - NAMES_W))

    def paint(self, sheet, x, y, width, focus, first) -> None:
        sheet.words(self.name, x, y + GAP, "yellow")
        Words(self.text, "white", NAMES_W, GAP).paint(sheet, x, y, width, focus, first)


def page_rows(page: Page) -> list[Row]:
    return [Pictures(page.pictures), *(Named(*line) if isinstance(line, tuple) else Words(line, "white", gap=GAP)
                                       for line in page.lines)]


@dataclass
class Leaf(Row):
    """A whole page, as tall as the tallest, so that the buttons stay where they are."""
    page: Page

    def width(self) -> int:
        return WIDTH

    def height(self, width: int) -> int:
        return max(sum(row.height(width) for row in page_rows(page)) for page in PAGES)

    def paint(self, sheet, x, y, width, focus, first) -> None:
        for row in page_rows(self.page):
            row.paint(sheet, x, y, width, None, first)
            y += row.height(width)


@dataclass
class Tabs(Row):
    """The names of all pages. A click opens one."""
    current: int
    turn_to: Callable[[int], None]

    def height(self, width: int) -> int:
        return LINE + 5

    def paint(self, sheet, x, y, width, focus, first) -> None:
        room = width - sum(lettering.width(page.tab) for page in PAGES)
        for k, page in enumerate(PAGES):
            left = x + room * k // len(PAGES)
            right = left + lettering.width(page.tab) + room // len(PAGES) - 1
            here = k == self.current
            sheet.box(left, y, right, y + LINE + 2, "yellow" if here else "asphalt")
            sheet.words(page.tab, (left + right - lettering.width(page.tab)) // 2 + 1, y + 2, "ink" if here else "grey1")
            sheet.spot(left, y, right, y + LINE + 2, page.tab, command=lambda k=k: self.turn_to(k))
            x += lettering.width(page.tab)


@dataclass(eq=False)
class RulesPanel(Panel):
    page: int = field(default=0, init=False)

    def turn_to(self, page: int) -> None:
        """Opens a page. After the last comes the first."""
        self.page, self.scroll, self.focus = page % len(PAGES), 0, None
        self.title = f"The rules: {PAGES[self.page].title}"
        self.refresh()


def rules(page: int = 0) -> RulesPanel:
    panel: Optional[RulesPanel] = None

    def buttons() -> list[Button]:
        last = panel.page == len(PAGES) - 1
        return [Button("Next", lambda: panel.turn_to(panel.page + 1), "Right", go=not last),
                Button("Back", lambda: panel.turn_to(panel.page - 1), "Left"),
                Button("Close", panel.close, "Esc", go=last)]
    panel = RulesPanel("", lambda: [Tabs(panel.page, panel.turn_to), Leaf(PAGES[panel.page])], buttons, room=WIDTH)
    panel.turn_to(page)
    return panel
