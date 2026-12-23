"""Rectangles, turned rectangles and surfaces placed on the table: plain geometry, shared by both looks of the table."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import NamedTuple

Point = tuple[float, float]


class Rect(NamedTuple):
    x0: float
    y0: float
    x1: float
    y1: float

    def moved(self, dx: float, dy: float) -> Rect:
        return Rect(self.x0 + dx, self.y0 + dy, self.x1 + dx, self.y1 + dy)

    @property
    def w(self) -> float:
        return self.x1 - self.x0

    @property
    def h(self) -> float:
        return self.y1 - self.y0

    @property
    def center(self) -> Point:
        return (self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2

    def contains(self, x: float, y: float) -> bool:
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1

    def on(self, outer: Rect) -> Rect:
        """This rect, given in 0..1 coordinates of `outer`, in outer's units."""
        return Rect(outer.x0 + self.x0 * outer.w, outer.y0 + self.y0 * outer.h,
                    outer.x0 + self.x1 * outer.w, outer.y0 + self.y1 * outer.h)


def around(cx: float, cy: float, half_w: float, half_h: float) -> Rect:
    return Rect(cx - half_w, cy - half_h, cx + half_w, cy + half_h)


def turn(rotation: float) -> tuple[float, float]:
    """(cos, sin) of a clockwise screen rotation in degrees, exact for quarter turns."""
    quarter = {0: (1.0, 0.0), 90: (0.0, 1.0), 180: (-1.0, 0.0), 270: (0.0, -1.0)}
    if rotation % 90 == 0:
        return quarter[int(rotation) % 360]
    r = math.radians(rotation)
    return math.cos(r), math.sin(r)


def rotate(dx: float, dy: float, rotation: float) -> Point:
    """A vector turned clockwise on screen (y points down)."""
    c, s = turn(rotation)
    return dx * c - dy * s, dx * s + dy * c


class Quad(NamedTuple):
    """A rectangle on the table, possibly turned: its four corners in order."""
    points: tuple[Point, Point, Point, Point]

    @property
    def center(self) -> Point:
        return sum(p[0] for p in self.points) / 4, sum(p[1] for p in self.points) / 4

    @property
    def bbox(self) -> Rect:
        xs, ys = [p[0] for p in self.points], [p[1] for p in self.points]
        return Rect(min(xs), min(ys), max(xs), max(ys))

    def grown(self, pad: float) -> Quad:
        """The same shape with every side `pad` farther out."""
        def unit(a: Point, b: Point) -> Point:
            length = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
            return (b[0] - a[0]) / length, (b[1] - a[1]) / length
        a, b, _, d = self.points
        (ux, uy), (vx, vy) = unit(a, b), unit(a, d)
        return Quad(tuple((x + pad * (i * ux + j * vx), y + pad * (i * uy + j * vy))
                          for (x, y), (i, j) in zip(self.points, ((-1, -1), (1, -1), (1, 1), (-1, 1)))))

    def contains(self, x: float, y: float, slack: float = 1e-6) -> bool:
        sign = 0
        for (ax, ay), (bx, by) in zip(self.points, self.points[1:] + self.points[:1]):
            cross = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
            if abs(cross) <= slack * max(1.0, math.hypot(bx - ax, by - ay)):
                continue
            if sign and (cross > 0) != (sign > 0):
                return False
            sign = 1 if cross > 0 else -1
        return True


def box(cx: float, cy: float, w: float, h: float, angle: float = 0) -> Quad:
    """The w x h rectangle centred on (cx, cy), turned `angle` degrees clockwise."""
    corners = ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))
    return Quad(tuple((cx + dx, cy + dy) for dx, dy in (rotate(x, y, angle) for x, y in corners)))


class Placement(NamedTuple):
    """Where a surface sits on the table: its centre (table units), its clockwise rotation in
    degrees, and its scale (1 is the size of SURFACE_SIZES, the physical proportions)."""
    x: float
    y: float
    rotation: int = 0
    scale: float = 1.0


def transform(placement: Placement, size: tuple[float, float], local: Point) -> Point:
    """A point in a surface's 0..1 coordinates, in table units."""
    w, h = size[0] * placement.scale, size[1] * placement.scale
    dx, dy = rotate((local[0] - 0.5) * w, (local[1] - 0.5) * h, placement.rotation)
    return placement.x + dx, placement.y + dy


def inverse(placement: Placement, size: tuple[float, float], point: Point) -> Point:
    """The table point in the surface's 0..1 coordinates."""
    w, h = size[0] * placement.scale, size[1] * placement.scale
    dx, dy = rotate(point[0] - placement.x, point[1] - placement.y, -placement.rotation)
    return dx / w + 0.5, dy / h + 0.5


@dataclass(frozen=True)
class Mount:
    """A surface placed on the table. "Surface units" are its own frame: table units at its
    scale, unturned, with the origin at its top-left corner."""
    placement: Placement
    size: tuple[float, float]

    @property
    def w(self) -> float:
        return self.size[0] * self.placement.scale

    @property
    def h(self) -> float:
        return self.size[1] * self.placement.scale

    @property
    def rotation(self) -> int:
        return self.placement.rotation

    def point(self, x: float, y: float) -> Point:
        """From surface units to table units."""
        return transform(self.placement, self.size, (x / self.w, y / self.h))

    def local(self, x: float, y: float) -> Point:
        """From table units to surface units (the inverse of `point`)."""
        u, v = inverse(self.placement, self.size, (x, y))
        return u * self.w, v * self.h

    def units(self, rect: Rect) -> Rect:
        """A 0..1 rect in surface units."""
        return Rect(rect.x0 * self.w, rect.y0 * self.h, rect.x1 * self.w, rect.y1 * self.h)

    def quad(self, rect: Rect) -> Quad:
        """A rect in surface units, on the table."""
        return Quad((self.point(rect.x0, rect.y0), self.point(rect.x1, rect.y0),
                     self.point(rect.x1, rect.y1), self.point(rect.x0, rect.y1)))

    def outline(self) -> Quad:
        return self.quad(Rect(0, 0, self.w, self.h))


def direction(heading: float) -> Point:
    return turn(heading)


def heading_to(start: Point, end: Point) -> float:
    return math.degrees(math.atan2(end[1] - start[1], end[0] - start[0])) % 360
