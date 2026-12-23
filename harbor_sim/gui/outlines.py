"""Highlights as pixel art: one way to outline a place, a piece or a box, on the table's own grid.

`STYLES` is the whole system: what an outline means decides its colour, its weight and whether it runs all
the way round or only marks the corners. `outline` paints any four-cornered shape in a style, turned or not."""

from __future__ import annotations

from functools import lru_cache
from typing import NamedTuple, Sequence

import numpy as np

from . import lettering
from .tools.pixel.art.container_island import dilate
from .tools.pixel.art.master import MASTER


class Style(NamedTuple):
    colour: str
    weight: int = 1
    corner: int = 0                 # only this many pixels from each corner; 0: all the way round
    dash: tuple[int, int] = (1, 0)  # pixels drawn and left out along the line


STYLES = {
    "place": Style("yellow", 1, corner=5),            # what the running action can use now
    "target": Style("yellow", 2),                     # where the held piece may go
    "landing": Style("white", 2),                     # the target it would land on
    "option": Style("white", 2, corner=9),            # the places of the highlighted option
    "cursor": Style("white", 1),                      # the piece that has the keyboard
    "chosen": Style("shallow_lt", 1),                 # the pieces that are selected
    "band": Style("white", 1, dash=(3, 2)),           # a box drawn round pieces
    "tray": Style("foam", 1, dash=(2, 2)),            # a tray that floats beside a board
    "active": Style("yellow", 2),                     # whose turn it is
    "step": Style("yellow", 1),                       # the turn's current step on the card
}


@lru_cache(maxsize=256)
def outline(points: tuple[tuple[int, int], ...], style: str) -> tuple[np.ndarray, int, int]:
    """The picture of a shape's outline, and where its top left goes; the last pixels are inside the shape."""
    s = STYLES[style]
    xs, ys = [x for x, _ in points], [y for _, y in points]
    x0, y0 = min(xs) - 2, min(ys) - 2
    line = np.zeros((max(ys) - y0 + 4, max(xs) - x0 + 4), bool)
    for (ax, ay), (bx, by) in zip(points, points[1:] + points[:1]):
        length = max(abs(bx - ax), abs(by - ay))
        for k in range(length + 1):
            near = min(k, length - k)
            if s.corner and near >= s.corner or k % sum(s.dash) >= s.dash[0]:
                continue
            x, y = round(ax + (bx - ax) * k / max(1, length)) - x0, round(ay + (by - ay) * k / max(1, length)) - y0
            line[y, x] = True
    ink = dilate(line)
    if s.weight > 1:
        line = ink
        ink = dilate(line)
    a = np.zeros((*line.shape, 4), np.uint8)
    a[ink] = (*MASTER["ink"], 255)
    a[line] = (*MASTER[s.colour], 255)
    return a, x0, y0


DIGITS = ("### .#. ### ### #.# ### ### ### ### ###", "#.# ##. ..# ..# #.# #.. #.. ..# #.# #.#",
          "#.# .#. ### .## ### ### ### .#. ### ###", "#.# .#. #.. ..# ..# ..# #.# .#. #.# ..#",
          "### ### ### ### ..# ### ### .#. ### ###")          # 3 x 5, small enough to leave the piece in sight


def plate(digit: int) -> np.ndarray:
    """A piece's number on a small plate: the key that selects it."""
    a = np.zeros((9, 7, 4), np.uint8)
    a[:] = (*MASTER["ink"], 255)
    a[1:-1, 1:-1] = (*MASTER["yellow"], 255)
    for y, row in enumerate(DIGITS):
        for x, dot in enumerate(row.split()[digit]):
            if dot == "#":
                a[2 + y, 2 + x] = (*MASTER["ink"], 255)
    return a


def lines(texts: Sequence[str], ink: str, ground: str = "") -> np.ndarray:
    """A few centred lines of words, on a plate if there is a ground."""
    w, pad = max(1, *map(lettering.width, texts)), 3 if ground else 0
    a = np.zeros((lettering.LINE * len(texts) + 2 * pad - pad // 2, w + 2 * pad, 4), np.uint8)
    if ground:
        a[:] = (*MASTER[ground], 255)
    for k, words in enumerate(texts):
        lettering.stamp(a, words, pad + (w - lettering.width(words)) // 2, pad + k * lettering.LINE, MASTER[ink])
    return a
