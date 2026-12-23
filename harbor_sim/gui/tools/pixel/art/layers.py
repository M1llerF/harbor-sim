"""One ordered list of drawing steps gives both a cell's backdrop and its live pieces.

Every cell (a board, the Bank, the Island) is drawn as `Step`s in order. A static step belongs to the
backdrop, drawn once per seating and cached. A live step is something the game changes or moves -- a
building, a container, a number, a ship -- and becomes a `Piece`: the pixels it paints and the shadow it
casts on the backdrop, minus whatever a later static step paints over it. Drawing the backdrop and then
the pieces in step order gives the same picture as drawing every step in order (`run`), which is what
the overlap checks look at; `tests/test_pixel_art.py` holds the two equal.

A live step's `group` names the live steps drawn under it (the cells of one track, a ship and its
dressing): a later piece's shadow falls on an earlier one of its group, so the earlier ones are drawn
first when the later is lifted."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Hashable, Optional

import numpy as np

SENTINEL = np.array((1, 2, 3), np.uint8)       # no palette colour and no shade source: a blank to draw on


def _ci():
    from . import container_island                # the Canvas lives there, and it builds from steps too
    return container_island


@dataclass(frozen=True)
class Step:
    name: str
    draw: Callable                       # draw(canvas)
    live: Optional[Hashable] = None      # the piece's key; None for a step of the backdrop
    group: Optional[str] = None
    sign: bool = False                   # keeps its day colours at any time of day
    log: Optional[str] = None            # the overlap check's kind ("game", "decor", "infra"), if it checks it


@dataclass(frozen=True)
class Piece:
    """A live step's pixels: top-left (x, y) in its cell, and an RGBA image (alpha 0 or 255)."""
    x: int
    y: int
    rgba: np.ndarray
    tag: Optional[np.ndarray] = None

    @property
    def w(self) -> int:
        return self.rgba.shape[1]

    @property
    def h(self) -> int:
        return self.rgba.shape[0]

    def moved(self, dx: int, dy: int) -> "Piece":
        return Piece(self.x + dx, self.y + dy, self.rgba, self.tag)


def record(cv, name, kind, fn):
    """Draw one element and log what it painted: its own pixels, and the shadow it cast."""
    before = cv.a.copy()
    fn()
    changed = np.any(before != cv.a, axis=-1)
    shadow = np.zeros_like(changed)
    for src, dst in _ci().SHADE_RGB.items():
        src, dst = np.array(src), np.array(dst)
        shadow |= np.all(before == src, axis=-1) & np.all(cv.a == dst, axis=-1)
    cv.log.append((name, kind, changed & ~shadow, changed & shadow))


def run(cv, steps):
    """Every step in order, static and live: the whole picture, logged for the overlap check."""
    cv.log = getattr(cv, "log", [])
    for s in steps:
        if s.log:
            record(cv, s.name, s.log, lambda s=s: s.draw(cv))
        else:
            s.draw(cv)
    return cv


class Backdrop:
    """The static steps drawn alone, with what each paints and what it only shades, so a live piece knows
    what covers it (a later step's paint hides it, a later step's shadow darkens it)."""

    def __init__(self, a: np.ndarray, painted: list[np.ndarray], shaded: list[np.ndarray], tag=None):
        self.a = a
        self.tag = np.zeros(a.shape[:2], np.uint8) if tag is None else tag
        self.painted = painted                 # per static step, in drawing order: the pixels it paints
        self.shaded = shaded                   # and how many times it darkens each pixel it does not paint
        self._covers: dict[int, tuple[np.ndarray, np.ndarray]] = {}

    @classmethod
    def draw(cls, bg: np.ndarray, steps) -> "Backdrop":
        ci = _ci()
        cv = ci.Canvas(bg)
        painted, shaded = [], []
        shade = cv.shade
        for s in steps:
            if s.live is None:
                own = _own(s, cv.a.shape)                  # first, so a step that stores what it found keeps the real finding
                dark = np.zeros(cv.a.shape[:2], np.uint8)

                def counted(mask, dark=dark):          # a shadow counts where it falls, even on a colour it leaves alone
                    dark[mask] += 1
                    shade(mask)
                cv.shade = counted
                with cv.tagged(int(s.sign)):
                    s.draw(cv)
                dark[own] = 0
                painted.append(own)
                shaded.append(dark)
        cv.shade = shade
        return cls(cv.a, painted, shaded, cv.tag)

    def covers(self, n: int) -> tuple[np.ndarray, np.ndarray]:
        """What the static steps from the n-th on do to a piece drawn after n static steps: the pixels they
        paint over it, and how many times they shade each pixel. Counting static steps, not all steps,
        keeps this the same for every state of one seating."""
        if n not in self._covers:
            over = np.zeros(self.a.shape[:2], bool)
            dark = np.zeros(self.a.shape[:2], np.uint8)
            for p, d in zip(self.painted[n:], self.shaded[n:]):
                dark += np.where(over, 0, d).astype(np.uint8)
                over |= p
            self._covers[n] = (over, dark)
        return self._covers[n]


def _own(step, shape):
    """The pixels a step paints, whatever is under them: it is drawn on a blank no colour of it can match.
    (Shading leaves the blank alone, so a shadow is not counted.)"""
    blank = _ci().Canvas(np.empty(shape, np.uint8))
    blank.a[:] = SENTINEL
    step.draw(blank)
    return np.any(blank.a != SENTINEL, axis=-1)


def lift(back: Backdrop, steps, index: int, after: Optional[int] = None) -> Optional[Piece]:
    """Live step `index` as a piece: what it paints (found by drawing it on a blank too, so pixels it paints
    in the colour already there count) and the shadow it casts, on the backdrop with its group under it.
    `after` overrides how many static steps it is drawn after (all of them, for a piece on top)."""
    s = steps[index]
    cv = _ci().Canvas(back.a.copy())
    cv.tag = back.tag.copy()
    for t in steps[:index]:
        if t.live is not None and s.group is not None and t.group == s.group:
            t.draw(cv)
    own = _own(s, back.a.shape)
    before = cv.a.copy()
    with cv.tagged(int(s.sign)):
        s.draw(cv)
    over, dark = back.covers(sum(t.live is None for t in steps[:index]) if after is None else after)
    mask = (own | np.any(before != cv.a, axis=-1)) & ~over
    for k in range(1, int(dark[mask].max(initial=0)) + 1):    # later shadows fall on the piece too
        cv.shade(mask & (dark >= k))
    if not mask.any():
        return None
    ys, xs = np.where(mask)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    rgba = np.zeros((y1 - y0, x1 - x0, 4), np.uint8)
    rgba[..., :3] = cv.a[y0:y1, x0:x1]
    rgba[..., 3] = np.where(mask[y0:y1, x0:x1], 255, 0)
    return Piece(int(x0), int(y0), rgba, cv.tag[y0:y1, x0:x1].copy())


def under(steps, index: int) -> tuple:
    """The live keys of the steps drawn under live step `index` when it is lifted: its piece depends on them."""
    s = steps[index]
    return tuple(t.live for t in steps[:index] if t.live is not None and s.group is not None and t.group == s.group)


def pieces(back: Backdrop, steps) -> list[tuple[Hashable, Piece]]:
    """Every live step's piece, in drawing order."""
    out = []
    for i, s in enumerate(steps):
        if s.live is not None:
            p = lift(back, steps, i)
            if p is not None:
                out.append((s.live, p))
    return out


def overlay(a: np.ndarray, piece: Piece, dx: int = 0, dy: int = 0) -> None:
    """Paint a piece onto an RGB array in place, clipped to it."""
    h, w = a.shape[:2]
    x0, y0 = piece.x + dx, piece.y + dy
    sx0, sy0 = max(0, -x0), max(0, -y0)
    x1, y1 = min(w, x0 + piece.w), min(h, y0 + piece.h)
    if x1 <= max(x0, 0) or y1 <= max(y0, 0):
        return
    src = piece.rgba[sy0:sy0 + y1 - max(y0, 0), sx0:sx0 + x1 - max(x0, 0)]
    dst = a[max(y0, 0):y1, max(x0, 0):x1]
    on = src[..., 3] > 0
    dst[on] = src[..., :3][on]
