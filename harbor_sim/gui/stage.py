"""What a scene is made of: beats, actors and the spots on a board.

A scene is data: actors, each a list of `Beat`s that say which picture shows for how many ticks and where it goes
meanwhile. `Actor.at` is a pure function of time, so a redraw never disturbs a scene."""

from __future__ import annotations

import math
from typing import Iterable, NamedTuple, Optional, Sequence, Union

from .geometry import Point
from .tools.pixel.art import board_layout as bl
from .tools.pixel.art import landmarks as lm
from .tools.pixel.art import table as at
from .tools.pixel.art.cast import CAST
from .tools.pixel.art.frames import FRAMES

PICTURES = {**FRAMES, **CAST}                # by name: (frames, colours)
PICTURES["bottle_up"] = (tuple(rows[:5] for rows in CAST["bottle"][0][:1]), CAST["bottle"][1])       # out of the water
PICTURES["parcel_shut"] = (tuple(tuple(row.replace("e", "l") for row in rows[:5]) for rows in CAST["parcel_walk"][0][:1]),
                           CAST["parcel_walk"][1])                             # still asleep
LANE = at.PASSAGE_Y + 3                      # the row where whoever flies over the strait meets no ship at anchor
Cut = tuple[str, float]                      # what is past this line is out of sight: "below" or "above" a y, "left" or "right" of an x
STILL = "prop "                              # a picture that starts so is a still piece's own, by its sprite's style


def height(picture: str) -> int:
    return len(PICTURES[picture][0][0])


class Beat(NamedTuple):
    ticks: int
    picture: str = ""                        # a name in PICTURES, or "name:2" for one of its frames. "" is nobody
    start: Point = (0, 0)                    # for a STILL picture: how far from its own place
    end: Optional[Point] = None              # where it is by the end, if it moves
    pace: int = 4                            # ticks a frame shows
    cut: Optional[Cut] = None
    west: Optional[bool] = None              # mirrored. If not said, whoever moves looks where they go


class Seen(NamedTuple):
    picture: str
    frame: int
    x: int
    y: int
    west: bool                               # mirrored
    cut: Optional[Cut]


class Actor(NamedTuple):
    beats: tuple[Beat, ...]
    under: bool = False                      # below every piece

    @property
    def length(self) -> int:
        return sum(beat.ticks for beat in self.beats)

    def at(self, tick: int) -> Optional[Seen]:
        for beat in self.beats:
            if tick < beat.ticks:
                if not beat.picture:
                    return None
                name, _, frame = beat.picture.partition(":")
                (x0, y0), (x1, y1) = beat.start, beat.end or beat.start
                f = tick / beat.ticks
                count = len(PICTURES[name][0]) if name in PICTURES else 1000
                return Seen(name, int(frame) if frame else tick // beat.pace % count,
                            round(x0 + (x1 - x0) * f), round(y0 + (y1 - y0) * f),
                            x1 < x0 if beat.west is None else beat.west, beat.cut)
            tick -= beat.ticks
        return None


class Scene(NamedTuple):
    name: str
    seat: Optional[int]                      # whose colours it wears
    actors: tuple[Actor, ...]
    plays: tuple[str, ...] = ()              # still pieces, by the style of their sprites, hidden while they are played

    @property
    def length(self) -> int:
        return max(actor.length for actor in self.actors)


def path(picture: str, points: Sequence[Point], speed: float, pace: int = 4, cut: Optional[Cut] = None,
         west: Optional[bool] = None) -> tuple[Beat, ...]:
    """Beats along the points at an even speed."""
    return tuple(Beat(max(1, math.ceil(math.dist(a, b) / speed)), picture, a, b, pace, cut, west)
                 for a, b in zip(points, points[1:]) if a != b)


def ticks(*parts: Union[Beat, Iterable[Beat]]) -> int:
    return sum(part.ticks if isinstance(part, Beat) else ticks(*part) for part in parts)


def role(*parts: Union[Beat, Iterable[Beat]], under: bool = False) -> Actor:
    """An actor from beats and paths in their order."""
    return Actor(tuple(beat for part in parts for beat in ([part] if isinstance(part, Beat) else part)), under)


def carried(beats: Iterable[Beat], picture: str, dx: float, dy: float) -> tuple[Beat, ...]:
    """The same way for something that rides along, so far from its carrier's corner."""
    def beside(point: Point) -> Point:
        return point[0] + dx, point[1] + dy
    return tuple(beat._replace(picture=picture and beat.picture and picture, start=beside(beat.start),
                               end=beat.end and beside(beat.end)) for beat in beats)


class Board:
    """Spots on one player's board, at table coordinates."""

    def __init__(self, cell: str, factories: int = 1, warehouses: int = 1):
        self.cell, self.g = cell, bl.GEO[at.QUAY[cell]]
        self.ox, self.oy = at.CELLS[cell]
        self.factories, self.warehouses = factories, warehouses

    def spot(self, x: float, y: float) -> Point:
        return self.ox + x, self.oy + y

    def left(self, x: float, dy: float) -> Point:
        """By the left corner's landmark."""
        return self.spot(x, self.g.AL + dy)

    def right(self, x: float, dy: float) -> Point:
        return self.spot(x, self.g.AR + dy)

    def apron(self, x: float, dy: float = -2) -> Point:
        """On the quay. A person at dy -2 has their feet on it."""
        return self.spot(x, self.g.APRON[0] + dy)

    def deck(self, x: float, picture: str) -> Point:
        """Where a picture's corner is when it stands on the quay."""
        return self.apron(x, 7 - height(picture))

    def prop(self, name: str, dy: int = 0) -> Point:
        """Where a still piece stands that comes to life."""
        props = next(found for found in lm.PROPS.values() if name in found)
        corner, x, down, *_ = props[name]
        return self.spot(*lm.spot(self.g, corner, x, down + dy))

    def offstage(self) -> Point:
        """Just past the nearest side of the table, in the free lane of the strait."""
        return (-12 if self.ox < 320 else 641), LANE

    def to_lane(self, x: float) -> tuple[Point, ...]:
        """From the quay at x out to the free lane of the strait, for wings. They pass the ships at anchor over the
        bow of one and the stern of the next, so x is left or right of the board's own ships."""
        if not self.g.flip:
            return (self.ox + x, LANE),
        gaps = [min(max(self.ox + x, place - 10), place - 4) for place in (*at.ANCHORAGE, at.ANCHORAGE[-1] + 48)]
        gap = min(gaps, key=lambda gap: abs(gap - self.ox - x))
        return (self.ox + x, at.ROW_H - 5), (gap, at.ROW_H - 3), (gap, LANE)
