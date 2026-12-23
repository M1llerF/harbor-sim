"""Where things come from and go to on the pixel table: factory doors, garages, the Bank's door, building sites.

`Places` answers for one drawn state. The animator asks it where goods and money start and end when the event
itself only says "the supply", and which doors open and which sites are fenced meanwhile. The offsets of doors
and chimneys are in art/frames.py, beside their pictures."""

from __future__ import annotations

from typing import NamedTuple, Optional, Sequence

from ..events import Built, CashPaid, ContainersMoved, Event
from ..zones import SUPPLY, Piece, ZoneId, ZoneKind
from .geometry import Point
from .pixels import pixels
from .tools.pixel.art import board_layout as b3
from .tools.pixel.art import container_island as ci
from .tools.pixel.art import looks
from .tools.pixel.art import table as at
from .tools.pixel.art.buildings import DRIVE
from .tools.pixel.art.frames import DOORS, FRAMES

K = ZoneKind
CRATE = (10, 6)
LANE_X = (b3.LANE_L[0] + b3.LANE_L[1]) / 2           # the lane past the factories, which new goods take
BANK_DOOR = (at.CELLS["bank"][0] + 56, at.CELLS["bank"][1] + 47)
BILLBOARD = (at.CELLS["island"][0] + ci.BILLBOARD[0] + ci.BILLBOARD[2] / 2, at.CELLS["island"][1] + ci.BILLBOARD[1] + 10)
DOOR_SHOWS = ((0, 0.0, 0.06), (1, 0.06, 0.12), (2, 0.12, 0.5), (1, 0.5, 0.58), (0, 0.58, 0.65))   # frame, from, until
SITE_SHOWS = ((0, 0.0, 0.3), (1, 0.3, 0.6), (2, 0.6, 0.85))
CRATE_OUT = 0.12                                     # when a new crate shows in its factory's door
SITE_DONE = 0.72                                     # when the finished building stands behind the sheets


class Prop(NamedTuple):
    """A picture that shows for part of an animation: its asset, size, middle, and from when until when."""
    asset: str
    w: int
    h: int
    at: Point
    shows: tuple[float, float]


def tinted(colours: dict, main: str = "ink", shade: str = "asphalt_dk") -> dict:
    """A picture's colours with the company's for C and D."""
    return {**colours, "C": main, "D": shade}


class Places:
    def __init__(self, scene, state):
        self.scene, self.state = scene, state

    def on_board(self, seat: int, x: float, y: float) -> Point:
        ox, oy = at.CELLS[self.scene.cell_of[seat]]
        return ox + x, oy + y

    def factory_corner(self, seat: int, colour: str) -> Optional[Point]:
        """The top left corner of a player's factory of that colour."""
        cells = self.scene.geo(seat).F_CELLS
        for (y0, _), built in zip(cells, self.state.players[seat].board.factories):
            if built.value == colour:
                return self.on_board(seat, b3.F_TRACK[0], y0)
        return None

    # --- goods -----------------------------------------------------------------------------------
    def way(self, src: ZoneId, dst: ZoneId, colour: str, end: Point) -> Optional[tuple[Point, ...]]:
        """The way of goods the event brings from the supply: out of the door of the factory that made them,
        along its drive to the lane, and across to their place."""
        if src != SUPPLY or dst.owner not in self.scene.cell_of:
            return None
        corner = self.factory_corner(dst.owner, colour)
        if corner is None:
            return None
        door_x, _, door_w, _ = DOORS[colour]
        x, y = corner[0] + door_x + door_w / 2, corner[1] + DRIVE
        lane = self.on_board(dst.owner, LANE_X, 0)[0]
        return (x, y), (lane, y), (lane, end[1]), end

    def stacked(self, zone: ZoneId) -> bool:
        """Whether a place shows one numbered pile per colour, which stays where it is as goods join it."""
        return zone != SUPPLY and self.scene.stacked(zone, self.state)

    def middle(self, zone: ZoneId) -> Optional[Point]:
        """A place's middle, for what is not drawn there piece by piece."""
        rect = None if zone == SUPPLY else self.scene.rect_of(zone, self.state)
        return None if rect is None else rect.center

    # --- money -----------------------------------------------------------------------------------
    def till(self, other: ZoneId, events: Sequence[Event]) -> Point:
        """Where the supply takes or gives money: a building is paid for on its site, the bonus for a delivery
        comes from Container Island, and loans are the Bank's business."""
        for event in events:
            if isinstance(event, Built) and event.owner == other.owner:
                return self.site(event)
            if isinstance(event, ContainersMoved) and event.dst.kind is K.ISLAND:
                return BILLBOARD
        return BANK_DOOR

    def site(self, event: Built) -> Point:
        """The middle of the cell a building has just been put in."""
        board, g = self.state.players[event.owner].board, self.scene.geo(event.owner)
        if event.piece is Piece.FACTORY:
            cells, (x0, x1), count = g.F_CELLS, b3.F_TRACK, len(board.factories)
        else:
            cells, (x0, x1), count = g.W_CELLS, b3.W_TRACK, board.warehouses
        y0, y1 = cells[count - 1]
        return self.on_board(event.owner, (x0 + x1) / 2, (y0 + y1) / 2)

    # --- doors and sites -------------------------------------------------------------------------
    def doors(self, made: Sequence[tuple[int, str]]) -> list[Prop]:
        """The doors that open for new goods: `made` names the factories by seat and colour."""
        found = []
        for seat, colour in made:
            corner = self.factory_corner(seat, colour)
            if corner is not None:
                dx, dy = DOORS[colour][:2]
                found += self._shown(f"door_{colour}", DOOR_SHOWS, corner=(corner[0] + dx, corner[1] + dy))
        return found

    def sites(self, events: Sequence[Event]) -> list[Prop]:
        """The sheets around what is being built."""
        found = []
        for event in events:
            if isinstance(event, Built):
                name = "site_factory" if event.piece is Piece.FACTORY else "site_warehouse"
                company = ci.PLAYER[self.state.players[event.owner].color.value]
                found += self._shown(name, SITE_SHOWS, middle=self.site(event), company=company)
        return found

    def _shown(self, name: str, shows, corner: Optional[Point] = None, middle: Optional[Point] = None,
               company: tuple[str, str] = ("ink", "asphalt_dk")) -> list[Prop]:
        frames, colours = FRAMES[name]
        props = []
        for frame, since, until in shows:
            asset, rows = f"{name}-{frame}-{company[0]}", frames[frame]
            if asset not in self.scene.assets:
                self.scene.pictures[asset] = pixels(rows, tinted(colours, *company)), looks.SCENE
                self.scene.assets[asset] = self.scene.dressed(asset, self.scene.look)
            w, h = len(rows[0]), len(rows)
            at_ = middle if corner is None else (corner[0] + w / 2, corner[1] + h / 2)
            props.append(Prop(asset, w, h, at_, (since, until)))
        return props
