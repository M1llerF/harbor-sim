"""What a scene hands to the renderer: sprites in layers. Nothing here knows how they are drawn."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..interact.pieces import Token
from ..zones import ZoneId
from .geometry import Point, Rect


class Layer:
    SURFACE, FRAME, PIECE, SHIP, CARGO, OVERLAY, LABEL = range(7)


@dataclass(frozen=True)
class Sprite:
    """One thing to draw: the picture `asset`, or without one the frame of the tray `zone`. x, y is the centre,
    w and h the size, in the table's logical pixels."""
    x: float
    y: float
    w: int
    h: int
    layer: int
    asset: Optional[str] = None
    token: Optional[Token] = None
    zone: Optional[ZoneId] = None
    style: str = ""   # "prop ...": what the ambience can hide and play frames of
    carrier: Optional[Token] = None  # the piece this one rides on (cargo on a ship) and moves with
    approach: Optional[Point] = None  # a docked ship's approach point, outside its berth

    @property
    def rect(self) -> Rect:
        return Rect(self.x - self.w / 2, self.y - self.h / 2, self.x + self.w / 2, self.y + self.h / 2)
