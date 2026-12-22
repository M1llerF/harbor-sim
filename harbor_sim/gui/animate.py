"""Turns a move's events into tweens: pieces slide from where they were to where they are now.

`plan(events, before, after)` is pure: it matches each event to sprites of the layout drawn
before the move and the one drawn after it. A tween either moves a sprite of the new drawing
(it starts at its old place and goes home) or flies a ghost sprite (a banknote for a payment).

A ship sails a route of poses instead of a straight line (`ship_route`): it backs out of its
berth to the berth's approach point, turns toward where it is going through the 15-degree
headings, glides to the new berth's approach point, turns to the berth's heading and slides in
nose-first. Its cargo rides in the hold sections, turning with it."""

from __future__ import annotations

import math
import tkinter as tk
from dataclasses import dataclass, replace
from typing import Callable, Collection, NamedTuple, Optional, Sequence

from ..events import Built, CashPaid, ContainersMoved, Event, ShipMoved
from ..interact.pieces import Token, container, ship_token
from ..zones import SUPPLY, ZoneId
from .scene import HEADINGS, OVERLAY_SIZES, Layer, Sprite, heading_to, rotate

FRAME_MS = 16
TURN_COST = 0.6  # table units of travel that one degree of turning takes as long as
Point = tuple[float, float]


class Pose(NamedTuple):
    x: float
    y: float
    heading: float


def snap(heading: float) -> int:
    """The nearest prepared heading."""
    step = HEADINGS[1] - HEADINGS[0]
    return int(round(heading / step) * step) % 360


def _turn_between(a: float, b: float) -> float:
    """The signed shortest turn from heading a to heading b, in degrees."""
    return (b - a + 180) % 360 - 180


def ship_route(start: Pose, start_approach: Point, end: Pose, end_approach: Point) -> tuple[Pose, ...]:
    """Keyframes: back out of the old berth, turn toward the new one, glide to its approach
    point, turn to the berth's heading and slide in nose-first. Steps that go nowhere are dropped."""
    route = [start]

    def go(pose: Pose) -> None:
        last = route[-1]
        if math.dist((last.x, last.y), (pose.x, pose.y)) > 0.5 or abs(_turn_between(last.heading, pose.heading)) > 0.5:
            route.append(pose)

    go(Pose(*start_approach, start.heading))
    here = route[-1]
    if math.dist((here.x, here.y), end_approach) > 0.5:
        bearing = heading_to((here.x, here.y), end_approach)
        go(Pose(here.x, here.y, bearing))
        go(Pose(*end_approach, bearing))
    go(Pose(*end_approach, end.heading))
    go(end)
    return tuple(route)


def pose_at(route: Sequence[Pose], t: float) -> Pose:
    """The pose `t` (0..1) of the way along the route, by distance and turning."""
    if len(route) == 1 or t <= 0:
        return route[0]
    costs = [math.dist((a.x, a.y), (b.x, b.y)) + TURN_COST * abs(_turn_between(a.heading, b.heading))
             for a, b in zip(route, route[1:])]
    goal = t * sum(costs)
    for (a, b), cost in zip(zip(route, route[1:]), costs):
        if goal <= cost and cost > 0:
            f = goal / cost
            return Pose(a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f,
                        (a.heading + _turn_between(a.heading, b.heading) * f) % 360)
        goal -= cost
    return route[-1]


@dataclass(frozen=True)
class Tween:
    start: Point                    # table units
    end: Point
    sprite: Optional[int] = None    # index into the new drawing's sprites
    ghost: Optional[Sprite] = None  # or a sprite drawn only for the flight
    route: tuple[Pose, ...] = ()    # a ship's route (start and end are its first and last poses)
    offset: Point = (0.0, 0.0)      # where a rider sits on the ship, in the ship's frame
    spin: int = 0                   # a rider's angle relative to the ship's heading

    def at(self, t: float) -> tuple[float, float, Optional[int]]:
        """Position and (for a ship or its cargo) the prepared angle at t."""
        if not self.route:
            return self.start[0] + (self.end[0] - self.start[0]) * t, self.start[1] + (self.end[1] - self.start[1]) * t, None
        pose = pose_at(self.route, t)
        heading = snap(pose.heading)
        dx, dy = rotate(*self.offset, heading)
        return pose.x + dx, pose.y + dy, (heading + self.spin) % 360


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
                tweens += _sail(owner, before, after, claimed)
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


def _sail(owner: int, before: Sequence[Sprite], after: Sequence[Sprite], claimed: set[int]) -> list[Tween]:
    """The ship's route from its old berth to its new one; the cargo rides along in its sections."""
    ship = ship_token(owner)
    old = next((s for s in before if s.token == ship), None)
    new = next((k for k, s in enumerate(after) if s.token == ship), None)
    if old is None or new is None:
        return []
    end = after[new]
    route = ship_route(Pose(old.x, old.y, old.angle), old.approach or (old.x, old.y),
                       Pose(end.x, end.y, end.angle), end.approach or (end.x, end.y))
    tweens = [Tween((old.x, old.y), (end.x, end.y), sprite=new, route=route)]
    claimed.add(new)
    for k, rider in enumerate(after):
        if rider.carrier == ship and k not in claimed:
            claimed.add(k)
            offset = rotate(rider.x - end.x, rider.y - end.y, -end.angle)
            tweens.append(Tween(tweens[0].at(0)[:2], (rider.x, rider.y), sprite=k, route=route, offset=offset,
                                spin=(rider.angle - end.angle) % 360))
    return tweens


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


@dataclass
class _Motion:
    items: list[int]
    where: Callable[[float], tuple[float, float, Optional[int]]]
    sprite: Optional[Sprite]   # re-imaged when its angle changes
    at: Point                  # where the items are now, table units
    angle: Optional[int]


class Animator:
    """Plays tweens on the canvas a renderer drew; a new drawing or a new play cancels the last."""

    def __init__(self, renderer):
        self.renderer = renderer
        self.after_id: Optional[str] = None
        self.running: list[_Motion] = []
        self.ghosts: list[int] = []
        self.done: Optional[Callable[[], None]] = None
        self.images: list = []  # PhotoImages in use, kept alive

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
                motion = _Motion(items, tween.at, None, tween.start, None)
            else:
                sprite = self.renderer.sprites[tween.sprite]
                items = self.renderer.items[tween.sprite]
                motion = _Motion(items, tween.at, sprite if sprite.asset else None, (sprite.x, sprite.y), sprite.angle)
                self._set(motion, tween.at(0))
            self.running.append(motion)
            for item in items:
                self.canvas.tag_raise(item)
        self._step(0, max(1, duration_ms // FRAME_MS))

    def glide(self, items: list[int], start: Point, end: Point, duration_ms: int,
              done: Optional[Callable[[], None]] = None) -> None:
        """Moves canvas items that are at `start` to `end`."""
        self.finish()
        self.done = done
        tween = Tween(start, end)
        self.running.append(_Motion(items, tween.at, None, start, None))
        self._step(0, max(1, duration_ms // FRAME_MS))

    def _set(self, motion: _Motion, where: tuple[float, float, Optional[int]]) -> None:
        x, y, angle = where
        s = self.renderer.scale
        for item in motion.items:
            self.canvas.move(item, (x - motion.at[0]) * s, (y - motion.at[1]) * s)
        motion.at = (x, y)
        if angle is not None and angle != motion.angle and motion.sprite is not None:
            image = self.renderer.image_for(motion.sprite, angle)
            if image is not None:
                self.images.append(image)
                self.canvas.itemconfigure(motion.items[0], image=image)
            motion.angle = angle

    def _step(self, frame: int, frames: int) -> None:
        t = _ease(min(frames, frame + 1) / frames)
        for motion in self.running:
            self._set(motion, motion.where(t))
        if frame + 1 >= frames:
            self.after_id = None
            self.finish()
            return
        self.after_id = self.canvas.after(FRAME_MS, self._step, frame + 1, frames)

    def finish(self) -> None:
        """Ends the current animation at once, with every piece in its final place."""
        if self.after_id is not None:
            self.canvas.after_cancel(self.after_id)
            self.after_id = None
        for motion in self.running:
            self._set(motion, motion.where(1.0))
        for item in self.ghosts:
            self.canvas.delete(item)
        self.ghosts, self.running, self.images = [], [], []
        done, self.done = self.done, None
        if done:
            done()

    def forget(self) -> None:
        """The canvas was redrawn: drop the running animation without touching it."""
        if self.after_id is not None:
            self.canvas.after_cancel(self.after_id)
        self.after_id, self.running, self.ghosts, self.done, self.images = None, [], [], None, []


def _ease(t: float) -> float:
    return t * t * (3 - 2 * t)
