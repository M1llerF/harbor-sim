"""Turns a move's events into tweens: pieces slide from where they were to where they are now.

`plan(events, before, after)` is pure: it matches each event to sprites of the layout drawn
before the move and the one drawn after it. A tween either moves a sprite of the new drawing
(it starts at its old place and glides home) or flies a ghost sprite (a banknote for a payment)."""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass, replace
from typing import Callable, Collection, Optional, Sequence

from ..events import Built, CashPaid, ContainersMoved, Event, ShipMoved
from ..interact.pieces import Token, container, ship_token
from ..zones import SUPPLY, ZoneId
from .scene import OVERLAY_SIZES, Layer, Sprite

FRAME_MS = 16
Point = tuple[float, float]


@dataclass(frozen=True)
class Tween:
    start: Point                    # table units
    end: Point
    sprite: Optional[int] = None    # index into the new drawing's sprites
    ghost: Optional[Sprite] = None  # or a sprite drawn only for the flight


def plan(events: Sequence[Event], before: Sequence[Sprite], after: Sequence[Sprite],
         skip: Collection[tuple[ZoneId, ZoneId]] = ()) -> list[Tween]:
    """Tweens for the events. Moves in `skip` (src, dst) were already made by hand on screen."""
    tweens: list[Tween] = []
    claimed: set[int] = set()
    for event in events:
        match event:
            case ContainersMoved(src=src, dst=dst, bag=bag) if (src, dst) not in skip:
                for color, n in bag.items:
                    tweens += _slides(container(color), src, dst, n, before, after, claimed)
            case Built(piece=piece, color=color, dst=dst) if (SUPPLY, dst) not in skip:
                tweens += _slides(Token(piece, color), SUPPLY, dst, 1, before, after, claimed)
            case ShipMoved(owner=owner, src=src, dst=dst) if (src, dst) not in skip:
                tweens += _sail(owner, before, after)
            case CashPaid(payer=payer, payee=payee, amount=amount) if amount > 0:
                tweens += _payment(payer, payee, before, after)
    return tweens


def _slides(token: Token, src: ZoneId, dst: ZoneId, n: int, before: Sequence[Sprite],
            after: Sequence[Sprite], claimed: set[int]) -> list[Tween]:
    starts = [s for s in before if s.zone == src and s.token == token]
    ends = [k for k, s in enumerate(after) if s.zone == dst and s.token == token and k not in claimed]
    if not starts:
        return []
    tweens = []
    for k in range(min(n, len(ends))):
        index = ends[-1 - k]
        claimed.add(index)
        start = starts[max(0, len(starts) - 1 - k)]
        tweens.append(Tween((start.x, start.y), (after[index].x, after[index].y), sprite=index))
    return tweens


def _sail(owner: int, before: Sequence[Sprite], after: Sequence[Sprite]) -> list[Tween]:
    ship = ship_token(owner)
    old = next((s for s in before if s.token == ship), None)
    new = next((k for k, s in enumerate(after) if s.token == ship), None)
    if old is None or new is None:
        return []
    dx, dy = old.x - after[new].x, old.y - after[new].y
    cargo = [k for k, s in enumerate(after) if s.carrier == ship]
    return [Tween((after[k].x + dx, after[k].y + dy), (after[k].x, after[k].y), sprite=k) for k in (new, *cargo)]


def _payment(payer: ZoneId, payee: ZoneId, before: Sequence[Sprite], after: Sequence[Sprite]) -> list[Tween]:
    start = _anchor(payer, before) or _anchor(payer, after)
    end = _anchor(payee, after) or _anchor(payee, before)
    if start is None or end is None or start == end:
        return []
    w, h = OVERLAY_SIZES["bill-01"]
    return [Tween(start, end, ghost=Sprite(*start, w, h, Layer.LABEL, "bill-01"))]


def _anchor(zone: ZoneId, sprites: Sequence[Sprite]) -> Optional[Point]:
    found = next((s for s in sprites if s.zone == zone), None)
    return None if found is None else (found.x, found.y)


class Animator:
    """Plays tweens on the canvas a renderer drew; a new drawing or a new play cancels the last."""

    def __init__(self, renderer):
        self.renderer = renderer
        self.after_id: Optional[str] = None
        self.running: list[tuple[list[int], Point, Point]] = []
        self.ghosts: list[int] = []
        self.done: Optional[Callable[[], None]] = None
        self.t = 0.0  # how far the running tweens have got, 0..1

    @property
    def canvas(self) -> tk.Canvas:
        return self.renderer.canvas

    def play(self, tweens: Sequence[Tween], duration_ms: int, done: Optional[Callable[[], None]] = None) -> None:
        self.finish()
        if duration_ms <= 0 or not tweens:
            if done:
                done()
            return
        self.done = done
        for tween in tweens:
            if tween.ghost is not None:
                items = self.renderer.draw_sprite(replace(tween.ghost, x=tween.start[0], y=tween.start[1]))
                self.ghosts += items
                self.running.append((items, tween.start, tween.end))
            else:
                items = self.renderer.items[tween.sprite]
                self._shift(items, tween.end, tween.start)
                self.running.append((items, tween.start, tween.end))
            for item in items:
                self.canvas.tag_raise(item)
        self._step(0, max(1, duration_ms // FRAME_MS))

    def glide(self, items: list[int], start: Point, end: Point, duration_ms: int,
              done: Optional[Callable[[], None]] = None) -> None:
        """Moves canvas items that are at `start` to `end`."""
        self.finish()
        self.done = done
        self.running.append((items, start, end))
        self._step(0, max(1, duration_ms // FRAME_MS))

    def _step(self, frame: int, frames: int) -> None:
        t = _ease(min(frames, frame + 1) / frames)
        for items, start, end in self.running:
            self._shift(items, _lerp(start, end, self.t), _lerp(start, end, t))
        self.t = t
        if frame + 1 >= frames:
            self.after_id = None
            self.finish()
            return
        self.after_id = self.canvas.after(FRAME_MS, self._step, frame + 1, frames)

    def _shift(self, items: list[int], at: Point, to: Point) -> None:
        s = self.renderer.scale
        for item in items:
            self.canvas.move(item, (to[0] - at[0]) * s, (to[1] - at[1]) * s)

    def finish(self) -> None:
        """Ends the current animation at once, with every piece in its final place."""
        if self.after_id is not None:
            self.canvas.after_cancel(self.after_id)
            self.after_id = None
        for items, start, end in self.running:
            self._shift(items, _lerp(start, end, self.t), end)
        for item in self.ghosts:
            self.canvas.delete(item)
        self.ghosts, self.running, self.t = [], [], 0.0
        done, self.done = self.done, None
        if done:
            done()

    def forget(self) -> None:
        """The canvas was redrawn: drop the running animation without touching it."""
        if self.after_id is not None:
            self.canvas.after_cancel(self.after_id)
        self.after_id, self.running, self.ghosts, self.done, self.t = None, [], [], None, 0.0


def _ease(t: float) -> float:
    return t * t * (3 - 2 * t)


def _lerp(a: Point, b: Point, t: float) -> Point:
    return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
