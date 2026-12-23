"""Highlights as pixel art: the one way to mark a place, a piece or a box, on the table's own grid.

`STYLES` is the whole system. What a mark means decides its form as well as its colour: a line along the foot of
what can be chosen (its sign lights up as well, shapes.py), a thin line round what is chosen, a thick line for the target under the mouse, brackets for what has the
keyboard. `paint` draws all marks together. A line runs on the outermost pixels of its shape, with a dark edge
just outside. It never covers what it is told to keep in sight, nor the line of a stronger mark. What to keep
is a number for each pixel: CLEAR of all marks, or FAINT, where a line may cross but without its dark edge."""

from __future__ import annotations

from functools import lru_cache
from typing import Iterable, NamedTuple, Optional, Sequence

import numpy as np
from PIL import Image, ImageDraw

from . import lettering
from .tools.pixel.art.container_island import dilate, erode
from .tools.pixel.art.master import MASTER

DASH, SPACE, FOOT = 3, 2, 4
FAINT, CLEAR = 1, 2
Points = tuple[tuple[int, int], ...]


class Style(NamedTuple):
    colour: str
    form: str = "line"              # line, foot, dashes or brackets
    weight: int = 1


STYLES = {                                           # the strongest first
    "landing": Style("yellow", weight=2),            # the target the held piece would land on
    "option": Style("white", "brackets", 2),         # the places of the option that has the keyboard
    "cursor": Style("white", "brackets"),            # the piece that has the keyboard
    "chosen": Style("shallow_lt"),                   # the pieces that are selected
    "open": Style("yellow", "foot", 2),              # where the held piece may go, or what the action can use now
    "band": Style("white", "dashes"),                # a box drawn round pieces
    "tray": Style("grey1", "foot"),                  # a tray that stands on a board's road
    "active": Style("yellow", weight=2),             # whose turn it is
    "step": Style("yellow"),                         # the turn's current step on the card
}
RANK = {style: k for k, style in enumerate(STYLES)}


@lru_cache(maxsize=512)
def _drawn(points: Points, style: str) -> tuple[np.ndarray, np.ndarray]:
    """A shape's line and its dark edge, on a picture two pixels larger than the shape all round."""
    s = STYLES[style]
    w, h = max(x for x, _ in points) + 5, max(y for _, y in points) + 5
    im = Image.new("1", (w, h))
    ImageDraw.Draw(im).polygon([(x + 2, y + 2) for x, y in points], fill=1)
    shape = np.array(im, bool)
    inside = shape
    for _ in range(s.weight):
        inside = erode(inside, 1)
    line = shape & ~inside
    if s.form != "line":
        yy, xx = np.mgrid[0:h, 0:w]
        if s.form == "foot":
            line &= yy >= h - 3 - FOOT
        away = [(np.abs(xx - x - 2), np.abs(yy - y - 2)) for x, y in points]
        if s.form == "dashes":
            along = np.minimum.reduce([np.maximum(dx, dy) for dx, dy in away])
            line &= along % (DASH + SPACE) < DASH
        elif s.form == "brackets":                   # a third of each side, but no more than a lot's corner
            across, down = (max(2, min(8, (n - 4) // 3)) for n in (w, h))
            line &= np.logical_or.reduce([(dx < across) & (dy < down) for dx, dy in away])
    return line, dilate(line) & ~shape


class Mark(NamedTuple):
    style: str
    points: Points                  # the corners of the shape (the last pixels are inside it)
    tag: str = ""


def paint(marks: Iterable[Mark], keep: Optional[np.ndarray], size: tuple[int, int]) -> list[tuple[Mark, np.ndarray, int, int]]:
    """Each mark's picture and where its top left goes. `keep` is what no mark may cover, on a table of `size`."""
    w, h = size
    free = np.ones((h + 4, w + 4), bool)             # (two pixels more all round, for what stands at the edge)
    free[2:-2, 2:-2] = True if keep is None else keep < CLEAR
    faint = np.zeros_like(free)
    if keep is not None:
        faint[2:-2, 2:-2] = keep == FAINT
    edges, done = [], []
    for mark in sorted(set(marks), key=lambda m: RANK[m.style]):
        x0, y0 = min(x for x, _ in mark.points), min(y for _, y in mark.points)
        line, edge = _drawn(tuple((x - x0, y - y0) for x, y in mark.points), mark.style)
        left, top = max(0, -x0), max(0, -y0)
        line, edge = line[top:h + 4 - y0, left:w + 4 - x0], edge[top:h + 4 - y0, left:w + 4 - x0]
        here = np.s_[y0 + top:y0 + top + line.shape[0], x0 + left:x0 + left + line.shape[1]]
        room = free[here]
        line = line & room
        room &= ~line
        edges.append((mark, line, edge & ~faint[here], room, x0 + left - 2, y0 + top - 2))
    for mark, line, edge, room, x, y in edges:       # the dark edges last, where no line runs
        edge = edge & room
        room &= ~edge
        a = np.zeros((*line.shape, 4), np.uint8)
        a[edge] = (*MASTER["ink"], 255)
        a[line] = (*MASTER[STYLES[mark.style].colour], 255)
        if line.any():
            done.append((mark, a, x, y))
    return done


def joined(shapes: Iterable[Points]) -> list[Points]:
    """Boxes side by side in one row as one box: a store's lots, when they are one option."""
    row: list[Points] = []
    for shape in sorted(shapes, key=lambda points: (points[0][1], points[0][0])):
        last = row[-1] if row else None
        if (last and len(shape) == len(last) == 4 and (shape[0][1], shape[2][1]) == (last[0][1], last[2][1])
                and 0 < shape[0][0] - last[2][0] <= 4):
            row[-1] = (last[0], shape[1], shape[2], last[3])
        else:
            row.append(shape)
    return row


def rect_points(x0: float, y0: float, x1: float, y1: float, grow: int = 0) -> Points:
    """The corner pixels of a box whose far edges are just outside it."""
    x0, y0, x1, y1 = round(x0) - grow, round(y0) - grow, round(x1) - 1 + grow, round(y1) - 1 + grow
    return (x0, y0), (x1, y0), (x1, y1), (x0, y1)


def lines(texts: Sequence[str], ink: str, ground: str = "") -> np.ndarray:
    """A few centred lines of words, on a plate if there is a ground."""
    w, pad = max(1, *map(lettering.width, texts)), 3 if ground else 0
    a = np.zeros((lettering.LINE * len(texts) + 2 * pad - pad // 2, w + 2 * pad, 4), np.uint8)
    if ground:
        a[:] = (*MASTER[ground], 255)
    for k, words in enumerate(texts):
        lettering.stamp(a, words, pad + (w - lettering.width(words)) // 2, pad + k * lettering.LINE, MASTER[ink])
    return a
