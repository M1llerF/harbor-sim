"""What a scene hands to the renderer: sprites in layers. Nothing here knows how they are drawn."""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple, Optional

from ..interact.pieces import Token
from ..zones import ZoneId
from .geometry import Placement, Point, Quad, Rect, box

FONT = 15  # caption height in table units


class Layer:
    SURFACE, FRAME, PIECE, SHIP, CARGO, OVERLAY, LABEL = range(7)


@dataclass(frozen=True)
class Sprite:
    """One thing to draw. An image when `asset` is set, else a text label or a frame (with
    `frame`). x, y is the centre in table units; w, h the unturned size in table units; `angle`
    the clockwise turn in degrees (images are prepared per angle). Text is always upright."""
    x: float
    y: float
    w: int
    h: int
    layer: int
    asset: Optional[str] = None
    angle: int = 0
    token: Optional[Token] = None
    zone: Optional[ZoneId] = None
    text: str = ""
    font: float = FONT
    frame: bool = False
    style: str = ""   # "plate", "caption", "active": how the renderer colours text and frames
    carrier: Optional[Token] = None  # the piece this one rides on (cargo on a ship) and moves with
    approach: Optional[Point] = None  # a docked ship's approach point, outside its berth
    sideways: bool = False  # a ship that keeps its heading and slides between berths (the pixel table)

    @property
    def quad(self) -> Quad:
        return box(self.x, self.y, self.w, self.h, self.angle)

    @property
    def rect(self) -> Rect:
        return self.quad.bbox

    @property
    def image_key(self) -> tuple[str, int, int, int]:
        return self.asset, self.w, self.h, self.angle


class ShipPose(NamedTuple):
    placement: Placement  # the ship's centre and heading on the table
    approach: Point       # where it lines up before sliding into its berth
