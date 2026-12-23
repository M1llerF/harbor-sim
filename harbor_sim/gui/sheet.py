"""A pixel picture with words, buttons and small game pictures on it, painted at 1x, and its hotspots.

The control strip, the panels and the notes over the table are all painted on a `Sheet`, so they share
one look. `Hot` is a place on it that answers a click: data that says what the click does."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

import numpy as np

from ..interact.flow_run import CardAction
from ..interact.recap import Goods, Money, Part, Who
from . import lettering
from .geometry import Rect
from .tools.pixel.art import container_island as ci
from .tools.pixel.art.emblems import badge
from .tools.pixel.art.master import MASTER as M
from .tools.pixel.art.offshore_bank import raised, rect, text

PLAYER_PLATE = {"black": "steel_dk"}         # the company colour behind white words (Blackreef's own is the strip's)
GOODS_SHOWN = 6                              # more containers than this are one picture and a count
BUTTON_H = 13


@dataclass(frozen=True)
class Hot:
    """A place that answers a click. `action` starts a card action (through the catalog). `command` is a
    window command by name, or a function to call, and `value` goes with it."""
    name: str
    rect: Rect
    action: Optional[CardAction] = None
    command: str | Callable[[], object] = ""
    value: Any = None
    tip: str = ""
    enabled: bool = True


class Sheet:
    def __init__(self, w: int, h: int, ground: str = "asphalt_dk"):
        self.w, self.h = w, h
        self.rgba = np.full((h, w, 4), 255, np.uint8)
        self.a = self.rgba[..., :3]
        self.a[:] = M[ground]
        self.cv = ci.Canvas(self.a)
        self.hot: list[Hot] = []

    def box(self, x0: int, y0: int, x1: int, y1: int, colour: str) -> None:
        self.a[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = M[colour]

    def words(self, label: str, x: int, y: int, colour: str = "white") -> int:
        """Writes a line with its top left at (x, y) and returns where it ends."""
        return lettering.stamp(self.a, label, x, y, M[colour])

    def caps(self, label: str, cx: int, y: int, colour: str) -> None:
        text(self.cv, label, cx, y, colour, anchor="mt")

    def raised(self, x0: int, y0: int, x1: int, y1: int, top: str, face: str) -> None:
        raised(self.cv, x0, y0, x1, y1 - 2, y1, top, face)

    def spot(self, x0: int, y0: int, x1: int, y1: int, name: str, **kw) -> None:
        self.hot.append(Hot(name, Rect(x0, y0, x1, y1), **kw))

    def plate(self, x0: int, y0: int, x1: int, y1: int, state: str = "on") -> str:
        """A button's body: "on", "off", "hot" (chosen) or "go" (the one to press). Returns its ink."""
        top, face = {"go": ("yellow", "yellow_dk"), "off": ("asphalt_dk", "ink")}.get(state, ("asphalt", "ink"))
        self.raised(x0, y0, x1, y1, top, face)
        if state in ("on", "hot"):
            self.box(x0, y0, x1, y0 + 1, "steel" if state == "on" else "yellow")
        return {"on": "white", "off": "steel", "hot": "yellow", "go": "ink"}[state]

    @staticmethod
    def button_width(label: str, key: str = "") -> int:
        return lettering.width(label) + 9 + (lettering.width(key) + 5 if key else 0)

    def button(self, x: int, y: int, label: str, state: str = "on", key: str = "", focused: bool = False, **kw) -> int:
        """A button in words, with the key that presses it. Returns where it ends."""
        x1 = x + self.button_width(label, key)
        ink = self.plate(x, y, x1, y + BUTTON_H, state)
        if focused:
            self.frame(x - 2, y - 2, x1 + 2, y + BUTTON_H + 2, "white")
        end = self.words(label, x + 5, y + 2, ink)
        if key:
            self.words(key, end + 5, y + 2, {"go": "wood_dk", "off": "steel"}.get(state, "grey2"))
        self.spot(x, y, x1, y + BUTTON_H, label, enabled=state != "off", **kw)
        return x1

    def frame(self, x0: int, y0: int, x1: int, y1: int, colour: str) -> None:
        for box in ((x0, y0, x1, y0 + 1), (x0, y1 - 1, x1, y1), (x0, y0, x0 + 1, y1), (x1 - 1, y0, x1, y1)):
            self.box(*box, colour)

    # --- a recap's parts: words, containers, money and companies --------------------------------------
    @staticmethod
    def part_width(part: Part) -> int:
        if isinstance(part, Goods):
            count = len(part.colours)
            return 11 * count - 1 if count <= GOODS_SHOWN else 11 + lettering.width(f"x{count}")
        if isinstance(part, Who):
            return 10
        return lettering.width(money_text(part) if isinstance(part, Money) else part)

    def part(self, part: Part, x: int, y: int, colour_of: Callable[[int], str], ink: str = "white",
             coin: str = "yellow") -> int:
        """Draws one part on a line whose words start at y, and returns where it ends."""
        if isinstance(part, Goods):
            count = len(part.colours)
            for i, colour in enumerate(part.colours if count <= GOODS_SHOWN else part.colours[:1]):
                self.cv.blit(x + 11 * i, y + 1, ci.CONTAINER, ci.container(colour), shadow=())
            if count > GOODS_SHOWN:
                self.words(f"x{count}", x + 11, y, ink)
        elif isinstance(part, Who):
            badge(self.cv, x, y - 1, colour_of(part.seat))
        else:
            self.words(money_text(part) if isinstance(part, Money) else part, x, y,
                       coin if isinstance(part, Money) else ink)
        return x + self.part_width(part)

    def number(self, number: int, x: int, y: int, colour: str) -> None:
        """A step's number on its plate, 7 x 10."""
        self.box(x, y, x + 7, y + 10, PLAYER_PLATE.get(colour, colour))
        self.words(str(number), x + (7 - lettering.width(str(number))) // 2, y + 1)


def money_text(part: Money) -> str:
    return f"{'+' if part.change >= 0 else '-'}${abs(part.change)}"


def note(label: str, room: int, ground: str = "yellow", ink: str = "ink") -> np.ndarray:
    """A small plate with a few lines of words: a hint, or why something was refused."""
    lines = lettering.wrap(label, room)
    sheet = Sheet(max(map(lettering.width, lines)) + 8, lettering.LINE * len(lines) + 5, "ink")
    sheet.box(1, 1, sheet.w - 1, sheet.h - 1, ground)
    for k, words in enumerate(lines):
        sheet.words(words, 4, 3 + k * lettering.LINE, ink)
    return sheet.rgba
