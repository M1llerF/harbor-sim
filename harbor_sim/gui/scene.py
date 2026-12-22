"""Where everything sits on the table: pure data plus geometry, no tkinter.

The table follows the real one: Container Island and the Off-Shore Bank in the middle, each
player's board in front of them facing the centre, and the ocean around the islands. Each
surface (a board, an island, a ship, the table itself) has a `Placement(x, y, rotation, scale)`
on the table; `SEATINGS` is the layout table, one row per player count. The focus seat (the
human, or seat 0 when spectating) sits at the bottom at rotation 0, and the others follow in
turn order, clockwise, each rotated to face the centre.

SCENE maps a zone kind (and its key: a lot price, a Location, a Bank lot, a bid side, or the
owner's colour for island hexes) to a Region: the surface it lies on, a rectangle in that
surface's own 0..1 coordinates, and a SlotLayout giving the snap positions of its pieces. A new
location is one SCENE row; a dock row also lists its `Berth`s (where a ship's nose rests and
the way it points). One transform per surface (`Mount`) turns local coordinates into table
units for sprites, snaps, hit-tests and outlines; rotated rectangles become `Quad`s.

`layout(state)` turns a state (a PlayerView's state, or a flow's preview) into Sprites;
`zones_at(x, y, state)` is the inverse, for drops. A skin whose boards do not print their numbers
(lot prices, build costs, storage) gets them as upright text sprites from the state (`printed`):
the BOARD_MARKS rows say where they go."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, NamedTuple, Optional, Sequence

from .. import components as C
from ..components import Color, PlayerColor
from ..interact.pieces import PIECE_KINDS, WAREHOUSE, Token, container, count_in, factory, ship_token
from ..interact.specs import BOUGHT, tray
from ..state import GameState, Location, LotKind, Side
from ..zones import (ZONE_KINDS, Piece, ZoneId, ZoneKind, bank_bid, bank_cash, bank_lot, cash_in, containers_in,
                     zones_of)

Point = tuple[float, float]


class Rect(NamedTuple):
    x0: float
    y0: float
    x1: float
    y1: float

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
    """(cos, sin) of a clockwise screen rotation in degrees; exact for quarter turns."""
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
        """Surface units -> table units."""
        return transform(self.placement, self.size, (x / self.w, y / self.h))

    def local(self, x: float, y: float) -> Point:
        """Table units -> surface units (the inverse of `point`)."""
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


class Surface(str, Enum):
    BOARD = "board"                       # the zone owner's player board
    OFFSHORE = "offshore island"
    CONTAINER_ISLAND = "container island"
    SHIP = "ship"                         # the zone owner's ship, wherever it is
    TABLE = "table"                       # the table itself (the ocean)


# Surface sizes at scale 1, in table units: the photos' proportions, with a container 46 long
# on the board and 0.0918 of an island's width (piece_scale_reference.json).
SURFACE_SIZES = {Surface.BOARD: (760, 465), Surface.OFFSHORE: (500, 653), Surface.CONTAINER_ISLAND: (500, 653),
                 Surface.SHIP: (230, 56)}


@dataclass(frozen=True)
class SlotLayout:
    """Snap positions for n pieces in a rect.

    `cols` pieces per row (0: one row of any length). With `fixed`, the rect is cut into that
    many equal cells (a printed track) and piece k sits in cell k. With `cells`, piece k sits
    centred in printed cell k, given in the rect's 0..1 coordinates (a ship's hold sections).
    Otherwise the pieces are packed from the top, centred, and squeezed together (overlapping)
    when they do not fit, so every piece stays inside the rect."""
    cols: int = 0
    fixed: int = 0
    gap: float = 0.12  # spacing between pieces, as a share of the piece size
    cells: tuple[Rect, ...] = ()

    def place(self, n: int, size: tuple[float, float], rect: Rect) -> list[Point]:
        if n <= 0:
            return []
        if self.cells:
            return [self.cells[min(k, len(self.cells) - 1)].on(rect).center for k in range(n)]
        if self.fixed:
            return self._cells(n, rect)
        cols = min(self.cols or n, n)
        rows = math.ceil(n / cols)
        xs = _spread(cols, rect.x0, rect.x1, size[0], self.gap)
        ys = _spread(rows, rect.y0, rect.y1, size[1], self.gap, centred=False)
        return [(xs[k % cols], ys[k // cols]) for k in range(n)]

    def _cells(self, n: int, rect: Rect) -> list[Point]:
        cols = self.cols or self.fixed
        rows = math.ceil(self.fixed / cols)
        cell_w, cell_h = rect.w / cols, rect.h / rows
        cells = [(rect.x0 + (k % cols + 0.5) * cell_w, rect.y0 + (k // cols + 0.5) * cell_h)
                 for k in range(self.fixed)]
        return [cells[min(k, self.fixed - 1)] for k in range(n)]


def _spread(count: int, lo: float, hi: float, item: float, gap: float, centred: bool = True) -> list[float]:
    """Centres of `count` items of length `item` between lo and hi, squeezed to fit."""
    room = hi - lo - item
    if count == 1 or room <= 0:
        return [(lo + hi) / 2] * count if centred or room <= 0 else [lo + item / 2]
    step = min(item * (1 + gap), room / (count - 1))
    used = step * (count - 1)
    start = (lo + hi) / 2 - used / 2 if centred else lo + item / 2
    return [start + k * step for k in range(count)]


GRID2, GRID3, GRID4 = SlotLayout(cols=2), SlotLayout(cols=3), SlotLayout(cols=4)
ROW = SlotLayout()

# The five hold sections of the ship mould, stern (left, behind the bridge) to bow, in the
# trimmed ship photo's 0..1 coordinates (measured on every colour: the same mould). A container
# lies across the hull in one section, filling it, as on the real ship.
HOLD_EDGES = (0.236, 0.341, 0.453, 0.564, 0.674, 0.786)
HOLD_TOP, HOLD_BOTTOM = 0.18, 0.93
HOLD_SECTIONS = tuple(Rect(x0 + 0.004, HOLD_TOP, x1 - 0.004, HOLD_BOTTOM)
                      for x0, x1 in zip(HOLD_EDGES, HOLD_EDGES[1:]))
HOLD = SlotLayout(cells=HOLD_SECTIONS)


class Berth(NamedTuple):
    """A docking pose: where the ship's nose rests (`anchor`, the surface's 0..1 coordinates)
    and the way the nose points (`heading`, degrees clockwise from east, in the surface's
    frame). The ship arrives at its approach point, `slide` ship lengths straight behind the
    berth, then slides in nose-first."""
    anchor: Point
    heading: int
    slide: float = 1.0


def _berth_row(nose: Point, heading: int, step: float, count: int) -> tuple[Berth, ...]:
    """`count` berths side by side, `step` apart across the bay's mouth (0..1 units)."""
    return tuple(Berth((nose[0] + k * step, nose[1]), heading) for k in range(count))


# Board photo (1348 x 824 trimmed): the four dock notches along the top edge (transparent in
# the photo), 0.09 wide and 0.152 deep. A visiting ship docks nose-down into one.
NOTCHES = tuple(Rect(x0, 0.0, x1, 0.152) for x0, x1 in ((0.203, 0.293), (0.372, 0.461), (0.539, 0.628),
                                                         (0.707, 0.797)))
NOTCH_BERTHS = tuple(Berth((notch.center[0], notch.y1 - 0.006), 90) for notch in NOTCHES)
# The ship berths of the islands (980 x 1280 photos): Container Island's bay on its left side,
# the Off-Shore Bank's on its right. A ship lies in it bow up, as in ship_scale_reference.jpg;
# more ships moor beside it, overflowing into the open water.
CONTAINER_BAY = Rect(0.0, 0.299, 0.105, 0.699)
BANK_BAY = Rect(0.903, 0.305, 1.0, 0.702)
BAY_STEP = 0.118  # a ship's width and a gap, in island widths
CONTAINER_BERTHS = _berth_row((CONTAINER_BAY.center[0], CONTAINER_BAY.y0 + 0.012), 270, -BAY_STEP, max(C.SUPPORTED_PLAYER_COUNTS))
BANK_BERTHS = _berth_row((BANK_BAY.center[0], BANK_BAY.y0 + 0.012), 270, BAY_STEP, max(C.SUPPORTED_PLAYER_COUNTS))


@dataclass(frozen=True)
class Region:
    surface: Surface
    rect: Rect                     # where drops land, in 0..1 coordinates of the surface
    slots: SlotLayout = GRID2
    scale: float = 1.0             # piece size relative to the surface's pieces
    inner: Optional[Rect] = None   # where the pieces sit, if smaller than `rect`
    rotate: bool = False           # pieces turned a quarter (containers across a ship's hold)
    stacked: bool = False          # one sprite per kind of piece, with a count (the supply)
    label: str = ""                # caption drawn with the region's frame
    layer: int = 1                 # the higher region wins where regions overlap
    berths: tuple[Berth, ...] = () # docking poses, for a dock (the ocean's come from the seating)


K = ZoneKind
P = PlayerColor


def _lots(prices: Sequence[int], spans: Sequence[tuple[float, float]], y0: float, y1: float,
          slots: SlotLayout) -> dict[int, Region]:
    return {price: Region(Surface.BOARD, Rect(x0, y0, x1, y1), slots) for price, (x0, x1) in zip(prices, spans)}


# Measured on the trimmed board photo (1348 x 824): harbor lots $6..$2 left to right across the
# middle, factory lots $4..$1 along the bottom (right of each lot's price label and machine).
HARBOR_LOTS = _lots((6, 5, 4, 3, 2), ((0.146, 0.286), (0.294, 0.428), (0.438, 0.571), (0.582, 0.715),
                                      (0.727, 0.862)), 0.385, 0.6, GRID2)
FACTORY_LOTS = _lots((4, 3, 2, 1), ((0.156, 0.297), (0.375, 0.518), (0.595, 0.737), (0.816, 0.957)),
                     0.725, 0.955, GRID2)

# Hexes by player colour: (centre x, centre y) on each island photo (980 x 1280).
HOLDING_HEXES = {P.TEAL: (0.711, 0.310), P.ORANGE: (0.517, 0.400), P.PURPLE: (0.711, 0.489),
                 P.PINK: (0.517, 0.578), P.BLACK: (0.711, 0.668)}
ISLAND_HEXES = {P.TEAL: (0.722, 0.200), P.ORANGE: (0.372, 0.349), P.PURPLE: (0.722, 0.502),
                P.PINK: (0.372, 0.646), P.BLACK: (0.722, 0.804)}
BANK_LOT_SPANS = ((0.13, 0.34), (0.39, 0.60), (0.665, 0.87))
CASH_CIRCLES = (0.244, 0.500, 0.756)

# Beside each board (its own coordinates, so they turn with it): the flows' trays to the right
# of the lots they feed, and the hand (returned or won containers) to the left, above the supply.
RIGHT_OF_BOARD = (1.03, 1.5)
LEFT_OF_BOARD = (-0.47, -0.03)
SUPPLY_LEFT = LEFT_OF_BOARD[0] - 0.08

SCENE: dict[tuple[ZoneKind, Any], Region] = {
    **{(K.HARBOR_LOT, price): region for price, region in HARBOR_LOTS.items()},
    **{(K.FACTORY_LOT, price): region for price, region in FACTORY_LOTS.items()},
    (K.FACTORY_TRACK, None): Region(Surface.BOARD, Rect(0.03, 0.409, 0.084, 0.969), SlotLayout(cols=1, fixed=4)),
    (K.WAREHOUSE_TRACK, None): Region(Surface.BOARD, Rect(0.886, 0.025, 0.962, 0.652),
                                      SlotLayout(cols=1, fixed=5)),
    (K.DOCK, Location.HARBOR): Region(Surface.BOARD, Rect(0.19, -0.15, 0.81, 0.155), berths=NOTCH_BERTHS),
    (K.PURSE, None): Region(Surface.BOARD, Rect(0.0, 0.0, 0.16, 0.27), layer=0),
    (K.DELIVERY_BID, None): Region(Surface.BOARD, Rect(0.0, 0.27, 0.16, 0.42), layer=0),
    (K.SHIP, None): Region(Surface.SHIP, Rect(0, 0, 1, 1), HOLD, rotate=True, layer=3),
    **{(K.BANK_HOLDING, color): Region(Surface.OFFSHORE, Rect(cx - 0.09, cy + 0.008, cx + 0.09, cy + 0.078), GRID3)
       for color, (cx, cy) in HOLDING_HEXES.items()},
    **{(K.BANK_LOT, lot): Region(Surface.OFFSHORE, Rect(x0, 0.035, x1, 0.175), GRID3)
       for lot, (x0, x1) in enumerate(BANK_LOT_SPANS)},
    **{(K.BANK_CASH, lot): Region(Surface.OFFSHORE, around(cx, 0.876, 0.06, 0.042))
       for lot, cx in enumerate(CASH_CIRCLES)},
    **{(K.ISLAND, color): Region(Surface.CONTAINER_ISLAND, Rect(cx - 0.15, cy + 0.03, cx + 0.15, cy + 0.12), GRID3)
       for color, (cx, cy) in ISLAND_HEXES.items()},
    (K.DOCK, Location.OCEAN): Region(Surface.TABLE, Rect(0, 0, 1, 1), layer=-1),
    (K.DOCK, Location.BANK): Region(Surface.OFFSHORE, Rect(BANK_BAY.x0, BANK_BAY.y0, 1.53, BANK_BAY.y1),
                                    berths=BANK_BERTHS),
    (K.DOCK, Location.CONTAINER_ISLAND): Region(Surface.CONTAINER_ISLAND,
                                                Rect(-0.53, CONTAINER_BAY.y0, CONTAINER_BAY.x1, CONTAINER_BAY.y1),
                                                berths=CONTAINER_BERTHS),
    (K.SUPPLY, None): Region(Surface.BOARD, Rect(SUPPLY_LEFT, 0.5, LEFT_OF_BOARD[1], 1.0),
                             SlotLayout(cols=6, fixed=12), stacked=True, label="Supply"),
    (K.IN_HAND, None): Region(Surface.BOARD, Rect(LEFT_OF_BOARD[0], 0.02, LEFT_OF_BOARD[1], 0.45),
                              SlotLayout(cols=6), label="In hand"),
    (K.IN_HAND, BOUGHT): Region(Surface.BOARD, Rect(RIGHT_OF_BOARD[0], 0.02, RIGHT_OF_BOARD[1], 0.33), GRID4,
                                label="Bought"),
    (K.IN_HAND, Side.HARBOR): Region(Surface.BOARD, Rect(RIGHT_OF_BOARD[0], 0.36, RIGHT_OF_BOARD[1], 0.65), GRID4,
                                     label="For your harbor"),
    (K.IN_HAND, Side.FACTORY): Region(Surface.BOARD, Rect(RIGHT_OF_BOARD[0], 0.68, RIGHT_OF_BOARD[1], 0.99), GRID4,
                                      label="New: for your factory"),
    # The leader's containers bid on a Bank cash lot, right beside the Bank's lower right corner,
    # next to its cash lots and below the ships moored in its bay (one auction at a time).
    (K.BANK_BID, Side.FACTORY): Region(Surface.OFFSHORE, Rect(1.03, 0.745, 1.33, 1.0), GRID3, scale=0.9,
                                       label="Bid: factory"),
    (K.BANK_BID, Side.HARBOR): Region(Surface.OFFSHORE, Rect(1.36, 0.745, 1.66, 1.0), GRID3, scale=0.9,
                                      label="Bid: harbor"),
    # A cash bid on a container lot is shown as text by its lot; this is only its place.
    (K.BANK_BID, None): Region(Surface.OFFSHORE, Rect(1.03, 0.745, 1.66, 1.0), layer=0),
}

# Board numbers, for a skin whose boards do not print them, in the board's 0..1 coordinates:
# each lot's price on the clear ground beside it (above a harbor lot, left of a factory lot's
# top); each build track's cost in its cells not yet built; the storage a built cell gives,
# beside the track (outside it: -1 left, +1 right).
HARBOR_PRICE_V = 0.3275                 # between the dock road and the harbor lots
FACTORY_PRICE_AT = (-0.037, 0.037)      # from a factory lot's top-left corner
STORAGE_BESIDE = 0.018


class TrackMarks(NamedTuple):
    kind: ZoneKind
    costs: tuple[int, ...]
    storage: int        # storage each built cell adds
    side: int


BOARD_MARKS = (TrackMarks(K.FACTORY_TRACK, C.FACTORY_TRACK_COSTS, C.FACTORY_STORAGE_PER_FACTORY, -1),
               TrackMarks(K.WAREHOUSE_TRACK, C.WAREHOUSE_TRACK_COSTS, C.HARBOR_STORAGE_PER_WAREHOUSE, +1))

# The unused auction tokens rest right beside the Bank's container lots (their zone is the supply).
TOKEN_REST = Region(Surface.OFFSHORE, Rect(1.03, 0.02, 1.45, 0.2), ROW, label="Auction tokens")
# A cash lot's leading bid is captioned above the bid trays, clear of the "$" plates on the lots.
CASH_BID_CAPTION = (1.345, 0.716)

# Trays are framed only while they exist or a flow holds something in them.
TRAY_KINDS = frozenset({K.IN_HAND, K.BANK_BID})

# Zones whose scene row is chosen by the owner's colour rather than by the zone's key.
KEYED_BY_OWNER_COLOR = frozenset({K.ISLAND, K.BANK_HOLDING})

# Piece sizes in table units at piece scale 1, matching the photos' proportions.
PIECE_SIZES = {Piece.CONTAINER: (46, 22), Piece.FACTORY: (40, 34), Piece.WAREHOUSE: (40, 44),
               Piece.SHIP: (230, 56)}
OVERLAY_SIZES = {"bill-10": (22, 33), "bill-01": (22, 33), "auction-token": (30, 30), "bid-marker": (28, 28)}

HUMAN_SCALE = 0.8      # the focus seat's board
OPPONENT_SCALE = 0.55  # the other boards
ISLAND_SCALE = 0.6
# Ships keep one size everywhere; it fits the island bays (a hull fills the bay's width).
SHIP_SCALE = 0.55
SHIP_LENGTH = PIECE_SIZES[Piece.SHIP][0] * SHIP_SCALE
HEADINGS = tuple(range(0, 360, 15))
TABLE_SCALE = 0.75     # pieces drawn off the table (the side panel's scoring card)
FONT = 15  # caption height in table units

AID_ASSET = "aid-card"
AID_DIM_ASSET = "aid-card-dim"  # the card darkened, cut into the panels of unavailable actions
AID_ASPECT = 887 / 1774  # instruction_graphic.png


class Seating(NamedTuple):
    """One player count's table. `seats` are by position around the table: 0 is the focus seat
    at the bottom, then the others in turn order (clockwise: left, top, right). `ocean` is each
    position's berth in the open sea, as (nose x, nose y, heading) in table units; `hands` the
    place of each other position's "In hand" tray (table units; None for the focus seat, whose
    tray lies left of its board). `card` is the focus player's aid card, under their board;
    `panel` the move panel right of their board and its trays; `side` the log and game
    controls, bottom left."""
    size: tuple[int, int]
    seats: tuple[Placement, ...]
    container_island: Placement
    offshore: Placement
    ocean: tuple[tuple[float, float, int], ...]
    hands: tuple[Optional[Rect], ...]
    card: Rect
    panel: Rect
    side: Rect


MARGIN = 4    # table units kept clear along the table's edge
PANEL_GAP = 14


def _card_under(seat: Placement) -> Rect:
    w, h = SURFACE_SIZES[Surface.BOARD][0] * seat.scale, SURFACE_SIZES[Surface.BOARD][1] * seat.scale
    top = seat.y + h / 2 + 6
    return Rect(seat.x - w / 2, top, seat.x + w / 2, top + w * AID_ASPECT)


def _seating(size, seats, islands, ocean, hands) -> Seating:
    """`islands` is (centre x, centre y, gap): the two islands side by side with a channel of
    `gap` between them, where the ships docked at the boards above and below them lie."""
    seats = tuple(Placement(x, y, rot, HUMAN_SCALE if k == 0 else OPPONENT_SCALE)
                  for k, (x, y, rot) in enumerate(seats))
    cx, cy, gap = islands
    half = SURFACE_SIZES[Surface.OFFSHORE][0] * ISLAND_SCALE / 2 + gap / 2
    you = seats[0]
    board_w, board_h = SURFACE_SIZES[Surface.BOARD][0] * you.scale, SURFACE_SIZES[Surface.BOARD][1] * you.scale
    top, bottom = you.y - board_h / 2, size[1] - MARGIN
    panel = Rect(you.x - board_w / 2 + RIGHT_OF_BOARD[1] * board_w + PANEL_GAP, top, size[0] - MARGIN, bottom)
    side = Rect(MARGIN, top, you.x - board_w / 2 + (SUPPLY_LEFT * board_w) - PANEL_GAP, bottom)
    return Seating(size, seats, Placement(cx - half, cy, 0, ISLAND_SCALE), Placement(cx + half, cy, 0, ISLAND_SCALE),
                   tuple(ocean), tuple(None if r is None else Rect(*r) for r in hands), _card_under(seats[0]),
                   panel, side)


# The layout table: the table's size; (x, y, rotation) of each position; the islands' centre and
# the channel between them; the ocean berths; the opponents' "In hand" trays. Opponents' boards
# sit high, beside the islands, so that the bottom corners hold the move panel and the log.
SEATINGS: dict[int, Seating] = {
    3: _seating((2120, 1141), ((1040, 641, 0), (132, 240, 90), (1988, 240, 270)), (1040, 253, 440),
                ((990, 366, 0), (500, 405, 0), (1745, 210, 270)),
                (None, (266, 35, 356, 105), (1764, 35, 1854, 105))),
    4: _seating((2120, 1141), ((1040, 641, 0), (132, 240, 90), (1040, 132, 180), (1988, 240, 270)), (1040, 253, 440),
                ((990, 366, 0), (500, 405, 0), (1090, 366, 180), (1745, 210, 270)),
                (None, (266, 35, 356, 105), (1177, 262, 1255, 337), (1764, 35, 1854, 105))),
    5: _seating((2380, 1350), ((1170, 850, 0), (132, 440, 90), (951, 132, 180), (1389, 132, 180),
                               (2248, 440, 270)), (1170, 462, 700),
                ((1110, 520, 0), (500, 150, 0), (970, 400, 180), (1370, 400, 0), (1880, 150, 180)),
                (None, (20, 140, 110, 210), (648, 20, 734, 100), (1606, 20, 1692, 100), (2270, 140, 2360, 210))),
}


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

    @property
    def quad(self) -> Quad:
        return box(self.x, self.y, self.w, self.h, self.angle)

    @property
    def rect(self) -> Rect:
        return self.quad.bbox

    @property
    def image_key(self) -> tuple[str, int, int, int]:
        return self.asset, self.w, self.h, self.angle


def piece_size(piece: Piece, scale: float, rotate: bool = False) -> tuple[int, int]:
    w, h = PIECE_SIZES[piece]
    w, h = max(1, round(w * scale)), max(1, round(h * scale))
    return (h, w) if rotate else (w, h)


def ship_size() -> tuple[int, int]:
    return piece_size(Piece.SHIP, SHIP_SCALE)


def fit_in(piece: Piece, cell: tuple[float, float], scale: float, rotate: bool) -> tuple[int, int]:
    """A piece's size at `scale`, shrunk to fit a printed cell (a hold section) if needed."""
    w, h = PIECE_SIZES[piece]
    if rotate:
        w, h = h, w
    ratio = min(scale, cell[0] / w, cell[1] / h)
    return max(1, math.floor(w * ratio)), max(1, math.floor(h * ratio))


def asset_name(token: Token, state: GameState) -> str:
    if token.piece is Piece.SHIP:
        return f"ship-{state.players[token.owner].color.value}"
    if PIECE_KINDS[token.piece].by_color:
        return f"{PIECE_KINDS[token.piece].sprite}-{token.color.value}"
    return PIECE_KINDS[token.piece].sprite


def board_asset(color: PlayerColor) -> str:
    return f"board-{color.value}"


ISLAND_ASSETS = {Surface.OFFSHORE: "offshore-island", Surface.CONTAINER_ISLAND: "container-island"}


def scene_key(zone: ZoneId, state: GameState) -> Any:
    if zone.kind in KEYED_BY_OWNER_COLOR:
        return state.players[zone.owner].color
    return zone.key


def region_of(zone: ZoneId, state: GameState) -> Optional[Region]:
    found = SCENE.get((zone.kind, scene_key(zone, state)))
    if found is None and zone.kind is not K.IN_HAND:
        found = SCENE.get((zone.kind, None))
    return found


def direction(heading: float) -> Point:
    return turn(heading)


def heading_to(start: Point, end: Point) -> float:
    return math.degrees(math.atan2(end[1] - start[1], end[0] - start[0])) % 360


class ShipPose(NamedTuple):
    placement: Placement  # the ship's centre and heading on the table
    approach: Point       # where it lines up before sliding into its berth


def ship_pose(mount: Mount, berth: Berth) -> ShipPose:
    nose = mount.point(berth.anchor[0] * mount.w, berth.anchor[1] * mount.h)
    heading = (mount.rotation + berth.heading) % 360
    dx, dy = direction(heading)
    cx, cy = nose[0] - dx * SHIP_LENGTH / 2, nose[1] - dy * SHIP_LENGTH / 2
    back = berth.slide * SHIP_LENGTH
    return ShipPose(Placement(cx, cy, heading, SHIP_SCALE), (cx - dx * back, cy - dy * back))


@dataclass
class _Frame:
    """One layout pass: the state, and each ship's pose (its cargo hold is a region on it)."""
    state: GameState
    ships: dict[int, ShipPose] = field(default_factory=dict)


class TableScene:
    """The table for one game, from the SEATINGS row for its player count."""

    def __init__(self, players: int, focus: Optional[int] = None, printed: bool = True):
        self.players = players
        self.printed = printed  # the boards' art carries their numbers; else they are drawn
        self.focus = 0 if focus is None else focus
        self.seating = SEATINGS[players]
        self.size = self.seating.size
        self.positions = {(self.focus + k) % players: k for k in range(players)}
        board = SURFACE_SIZES[Surface.BOARD]
        self.boards = {seat: Mount(self.seating.seats[k], board) for seat, k in self.positions.items()}
        self.islands = {Surface.CONTAINER_ISLAND: Mount(self.seating.container_island,
                                                        SURFACE_SIZES[Surface.CONTAINER_ISLAND]),
                        Surface.OFFSHORE: Mount(self.seating.offshore, SURFACE_SIZES[Surface.OFFSHORE])}
        w, h = self.size
        self.table = Mount(Placement(w / 2, h / 2), (w, h))
        self.ocean = tuple(Berth((x / w, y / h), heading, slide=0) for x, y, heading in self.seating.ocean)

    @property
    def card(self) -> Rect:
        return self.seating.card

    @property
    def panel(self) -> Rect:
        return self.seating.panel

    @property
    def side(self) -> Rect:
        return self.seating.side

    def mount(self, surface: Surface, owner: Optional[int], frame: Optional[_Frame] = None) -> Optional[Mount]:
        if surface is Surface.BOARD:  # an owner-less place on a board (the supply) is at the focus seat's
            return self.boards.get(self.focus if owner is None else owner)
        if surface is Surface.SHIP:
            pose = frame.ships.get(owner) if frame is not None else None
            return Mount(pose.placement, SURFACE_SIZES[Surface.SHIP]) if pose else None
        if surface is Surface.TABLE:
            return self.table
        return self.islands[surface]

    def berths(self, zone: ZoneId, region: Region) -> tuple[Berth, ...]:
        return self.ocean if zone.key is Location.OCEAN else region.berths

    def berth_index(self, zone: ZoneId, seat: int, docked: Sequence[int]) -> int:
        """Which berth a ship takes: in the ocean its own seat's spot; at a harbor the notch
        that matches where the visitor sits (spread over the four); at an island the next free
        slot of the bay, in seat order."""
        if zone.key is Location.OCEAN:
            return self.positions[seat]
        if zone.key is Location.HARBOR:
            visitors = self.players - 1
            k = (seat - zone.owner - 1) % self.players
            return round(k * (len(NOTCHES) - 1) / max(1, visitors - 1)) if visitors > 1 else 1
        return sorted(docked).index(seat)

    def place(self, zone: ZoneId, frame: _Frame) -> Optional[tuple[Region, Mount, Rect]]:
        """The zone's region, the mount it is on, and its rect in surface units."""
        region = self._opponent_hand(zone) or region_of(zone, frame.state)
        if region is None:
            return None
        mount = self.mount(region.surface, zone.owner, frame)
        if mount is None:
            return None
        return region, mount, mount.units(region.rect)

    def _opponent_hand(self, zone: ZoneId) -> Optional[Region]:
        """An opponent's "In hand" tray (containers to reshelve or place in the Bank) has its own
        place by their board, from the seating; the focus seat's lies left of its board."""
        if zone.kind is not K.IN_HAND or zone.key is not None or zone.owner in (None, self.focus):
            return None
        rect = self.seating.hands[self.positions[zone.owner]]
        w, h = self.size
        return Region(Surface.TABLE, Rect(rect.x0 / w, rect.y0 / h, rect.x1 / w, rect.y1 / h), GRID3,
                      scale=OPPONENT_SCALE, label="In hand")

    def quad_of(self, zone: ZoneId, state: GameState) -> Optional[Quad]:
        placed = self.place(zone, self._frame(state))
        return None if placed is None else placed[1].quad(placed[2])

    def _frame(self, state: GameState) -> _Frame:
        frame = _Frame(state)
        for zone in _dock_zones(state):
            region = region_of(zone, state)
            mount = self.mount(region.surface, zone.owner)
            if mount is None:
                continue
            docked = [p.index for p in state.players if count_in(state, zone, ship_token(p.index))]
            berths = self.berths(zone, region)
            for seat in docked:
                index = self.berth_index(zone, seat, docked)
                frame.ships[seat] = ship_pose(mount, berths[min(index, len(berths) - 1)])
        return frame

    def ship_poses(self, state: GameState) -> dict[int, ShipPose]:
        return self._frame(state).ships

    def zone_rects(self, state: GameState, extra: Iterable[ZoneId] = ()) -> list[tuple[ZoneId, Quad, int]]:
        """(zone, outline on the table, layer) for every zone with a place on the table; `extra`
        adds zones that are not in the state (a flow's trays)."""
        frame = self._frame(state)
        found = []
        for zone in self._zones(state, extra):
            placed = self.place(zone, frame)
            if placed is not None:
                region, mount, rect = placed
                found.append((zone, mount.quad(rect), region.layer))
        return found

    def _zones(self, state: GameState, extra: Iterable[ZoneId] = ()) -> list[ZoneId]:
        bids = [bank_bid(p, side) for p in range(self.players) for side in (Side.FACTORY, Side.HARBOR)]
        return list(dict.fromkeys([*zones_of(state), *bids, *extra]))

    def zones_at(self, x: float, y: float, state: GameState, extra: Iterable[ZoneId] = ()) -> list[ZoneId]:
        """Every zone under the point, topmost first (the focus seat's first among equals). The
        point is taken into each surface's own frame, where regions are plain rectangles."""
        frame = self._frame(state)
        hits = []
        for zone in self._zones(state, extra):
            placed = self.place(zone, frame)
            if placed is not None:
                region, mount, rect = placed
                if Rect(rect.x0 - 1e-6, rect.y0 - 1e-6, rect.x1 + 1e-6, rect.y1 + 1e-6).contains(*mount.local(x, y)):
                    hits.append((zone, region.layer))
        hits.sort(key=lambda hit: (-hit[1], hit[0].owner != self.focus))
        return [zone for zone, _ in hits]

    def zone_at(self, x: float, y: float, state: GameState, extra: Iterable[ZoneId] = ()) -> Optional[ZoneId]:
        hits = self.zones_at(x, y, state, extra)
        return hits[0] if hits else None

    def layout(self, state: GameState, draft=None, sealed_bidders: Iterable[int] = ()) -> list[Sprite]:
        """Everything to draw for this state. `draft` (a running flow) adds the pieces in its trays
        (new, bought or returned containers, a container Bank bid not yet played); `sealed_bidders`
        get a bid marker."""
        frame = self._frame(state)
        staged = draft.staged if draft is not None else {}
        sprites = self._surfaces(state)
        shared: dict[tuple, list[tuple[ZoneId, Token]]] = {}
        places: dict[tuple, tuple[Region, Mount, Rect]] = {}
        existing = set(zones_of(state))
        for zone in self._zones(state, staged):
            placed = self.place(zone, frame)
            if placed is None:
                continue
            region, mount, rect = placed
            if region.label and (zone.kind not in TRAY_KINDS or zone in existing or zone in staged):
                sprites.append(_frame_sprite(mount, rect, region.label))
            if region.stacked:
                sprites += self._stacks(state, zone, region, mount, rect)
                continue
            if zone.kind is K.DOCK:
                sprites += self._ships(state, zone, frame)
                continue
            # Zones that share one rect (everyone's Bank bid trays) share its slots.
            key = (mount, rect)
            places[key] = placed
            pieces = _pieces(state, zone, staged, zone in existing)
            shared.setdefault(key, []).extend((zone, token) for token in pieces)
        for key, items in shared.items():
            sprites += self._place(state, *places[key], items)
        sprites += self._tokens(state)
        sprites += self._overlays(state, frame, sealed_bidders)
        if not self.printed:
            sprites += self._marks(state)
        return sprites

    def _marks(self, state: GameState) -> list[Sprite]:
        """The boards' numbers, upright on every seat: lot prices, the costs of track cells not
        yet built (a built cell shows its building), and the storage each cell gives."""
        sprites = []
        for seat, board in self.boards.items():
            scale = board.placement.scale
            player = state.players[seat].board

            def mark(u: float, v: float, text: str, style: str, size: float) -> None:
                font = FONT * size * scale
                sprites.append(Sprite(*board.point(u * board.w, v * board.h), round(font * 0.6 * max(2, len(text))),
                                      round(font), Layer.FRAME, text=text, font=font, style=style))

            for price, region in HARBOR_LOTS.items():
                mark(region.rect.center[0], HARBOR_PRICE_V, f"${price}", "price", 1.15)
            for price, region in FACTORY_LOTS.items():
                mark(region.rect.x0 + FACTORY_PRICE_AT[0], region.rect.y0 + FACTORY_PRICE_AT[1], f"${price}",
                     "price", 1.15)
            built = {K.FACTORY_TRACK: len(player.factories), K.WAREHOUSE_TRACK: player.warehouses}
            for track in BOARD_MARKS:
                region = SCENE[(track.kind, None)]
                rect = region.rect
                cells = region.slots.place(region.slots.fixed, (0, 0), rect)
                for k, ((u, v), cost) in enumerate(zip(cells, track.costs)):
                    if k >= built[track.kind]:
                        mark(u, v, f"${cost}" if cost else "FREE", "cost", 0.8 if cost else 0.62)
                    side = rect.x0 - STORAGE_BESIDE if track.side < 0 else rect.x1 + STORAGE_BESIDE
                    mark(side, v, str(track.storage * (k + 1)), "ink", 0.85)
        return sprites

    def _surfaces(self, state: GameState) -> list[Sprite]:
        sprites = []
        for seat, mount in self.boards.items():
            sprites.append(_image(mount, board_asset(state.players[seat].color), Layer.SURFACE))
        for surface, mount in self.islands.items():
            sprites.append(_image(mount, ISLAND_ASSETS[surface], Layer.SURFACE))
        card = self.card
        sprites.append(Sprite(*card.center, round(card.w), round(card.h), Layer.SURFACE, AID_ASSET))
        return sprites

    def _ships(self, state: GameState, zone: ZoneId, frame: _Frame) -> list[Sprite]:
        sprites = []
        w, h = ship_size()
        for p in state.players:
            token = ship_token(p.index)
            if count_in(state, zone, token):
                pose = frame.ships[p.index]
                sprites.append(Sprite(pose.placement.x, pose.placement.y, w, h, Layer.SHIP, asset_name(token, state),
                                      pose.placement.rotation, token, zone, approach=pose.approach))
        return sprites

    def _place(self, state: GameState, region: Region, mount: Mount, rect: Rect,
               items: list[tuple[ZoneId, Token]]) -> list[Sprite]:
        if not items:
            return []
        scale = mount.placement.scale * region.scale
        inner = mount.units(region.inner) if region.inner else _below_caption(rect, region)
        on_ship = region.surface is Surface.SHIP
        layer = Layer.CARGO if on_ship else Layer.PIECE
        angle = (mount.rotation + (90 if region.rotate else 0)) % 360
        size = self._piece_size(items[0][1].piece, scale, region, inner)
        sprites = []
        for (zone, token), (x, y) in zip(items, region.slots.place(len(items), size, inner)):
            w, h = self._piece_size(token.piece, scale, region, inner)
            if region.rotate:
                w, h = h, w  # the sprite's own (unturned) size; `angle` carries the quarter turn
            sprites.append(Sprite(*mount.point(x, y), w, h, layer, asset_name(token, state), angle, token, zone,
                                  carrier=ship_token(zone.owner) if on_ship else None))
        return sprites

    @staticmethod
    def _piece_size(piece: Piece, scale: float, region: Region, inner: Rect) -> tuple[int, int]:
        """The piece's size in the surface's frame (turned a quarter in a rotated region)."""
        if region.slots.cells:
            cell = region.slots.cells[0].on(inner)
            return fit_in(piece, (cell.w, cell.h), scale, region.rotate)
        return piece_size(piece, scale, region.rotate)

    def _stacks(self, state: GameState, zone: ZoneId, region: Region, mount: Mount, rect: Rect) -> list[Sprite]:
        """The supply: one sprite per kind of piece with its count underneath."""
        tokens = supply_tokens()
        scale = mount.placement.scale * region.scale
        inner = Rect(rect.x0, rect.y0 + FONT * 1.2, rect.x1, rect.y1)
        rows = math.ceil(region.slots.fixed / region.slots.cols)
        sprites = []
        for token, (x, y) in zip(tokens, region.slots.place(len(tokens), (1, 1), inner)):
            n = count_in(state, zone, token)
            w, h = piece_size(token.piece, scale)
            if n:
                sprites.append(Sprite(*mount.point(x, y - FONT * 0.35), w, h, Layer.PIECE, asset_name(token, state),
                                      mount.rotation, token, zone))
            label = mount.point(x, y + inner.h / rows / 2 - FONT * 0.55)
            sprites.append(Sprite(*label, w, FONT, Layer.LABEL, text=f"x{n}", zone=zone, font=FONT * 0.9))
        return sprites

    def _tokens(self, state: GameState) -> list[Sprite]:
        """The auction tokens nobody has played, resting beside the Bank, ready to drag."""
        region = TOKEN_REST
        mount = self.islands[region.surface]
        rect = mount.units(region.rect)
        sprites = [_frame_sprite(mount, rect, region.label)]
        w, h = OVERLAY_SIZES["auction-token"]
        token = Token(Piece.AUCTION_TOKEN)
        for x, y in region.slots.place(state.bank.auction_tokens, (w, h), _below_caption(rect, region)):
            sprites.append(Sprite(*mount.point(x, y), w, h, Layer.PIECE, "auction-token", token=token,
                                  zone=ZoneId(K.SUPPLY)))
        return sprites

    def _overlays(self, state: GameState, frame: _Frame, sealed_bidders: Iterable[int]) -> list[Sprite]:
        sprites = []
        sealed = set(sealed_bidders)
        for player in state.players:
            board = self.boards[player.index]
            plate = self.quad_in(ZoneId(K.PURSE, player.index), frame)
            sprites.append(_plate(player, board, plate, state.pending is not None
                                  and state.pending.actor == player.index and not state.game_over))
            bid = self.quad_in(ZoneId(K.DELIVERY_BID, player.index), frame)
            sprites += _delivery_bid(state, player.index, bid, player.index in sealed, board.placement.scale)
        for lot in range(C.BANK_LOT_COUNT):
            rect = self.quad_in(bank_cash(lot), frame).bbox
            sprites.append(Sprite(*rect.center, int(rect.w), int(rect.h * 0.7), Layer.LABEL,
                                  text=f"${state.bank.cash_lots[lot]}", zone=bank_cash(lot), font=FONT * 1.1,
                                  style="plate"))
        for auction in state.bank.auctions:
            lot_zone = bank_lot(auction.lot) if auction.kind is LotKind.CONTAINER else bank_cash(auction.lot)
            bank = self.islands[Surface.OFFSHORE]
            caption_at = bank.point(CASH_BID_CAPTION[0] * bank.w, CASH_BID_CAPTION[1] * bank.h)
            sprites += _auction_marker(state, auction, self.quad_in(lot_zone, frame).bbox, caption_at)
        return sprites

    def quad_in(self, zone: ZoneId, frame: _Frame) -> Quad:
        _, mount, rect = self.place(zone, frame)
        return mount.quad(rect)


def supply_tokens() -> list[Token]:
    return [*(container(c) for c in C.COLORS), *(factory(c) for c in C.COLORS), WAREHOUSE]


def _dock_zones(state: GameState) -> list[ZoneId]:
    return [zone for zone in zones_of(state) if zone.kind is K.DOCK]


def _pieces(state: GameState, zone: ZoneId, staged: dict, exists: bool) -> list[Token]:
    """The pieces drawn in a zone, one token per piece, in a steady colour order. A zone that
    does not exist yet (a Bank bid before the auction) shows only what the draft staged there."""
    if not exists:
        return [container(c) for c in C.COLORS for _ in range(staged.get(zone, {}).get(c, 0))]
    accepts = ZONE_KINDS[zone.kind].accepts
    tokens: list[Token] = []
    if Piece.FACTORY in accepts:
        tokens += [factory(c) for c in state.players[zone.owner].board.factories]
    if Piece.WAREHOUSE in accepts:
        tokens += [WAREHOUSE] * count_in(state, zone, WAREHOUSE)
    if Piece.CONTAINER in accepts and ZONE_KINDS[zone.kind].containers is not None:
        held = Counter(containers_in(state, zone)) + Counter(staged.get(zone, {}))
        tokens += [container(c) for c in C.COLORS for _ in range(held[c])]
    return tokens


def _below_caption(rect: Rect, region: Region) -> Rect:
    return Rect(rect.x0, rect.y0 + FONT * 1.2, rect.x1, rect.y1) if region.label else rect


def _image(mount: Mount, asset: str, layer: int) -> Sprite:
    x, y = mount.placement.x, mount.placement.y
    return Sprite(x, y, round(mount.w), round(mount.h), layer, asset, mount.rotation)


def _frame_sprite(mount: Mount, rect: Rect, label: str) -> Sprite:
    x, y = mount.point(*rect.center)
    return Sprite(x, y, round(rect.w), round(rect.h), Layer.FRAME, angle=mount.rotation, text=label, frame=True,
                  style="caption")


def _plate(player, board: Mount, quad: Quad, active: bool) -> Sprite:
    loans = f"\n{player.loans} loan{'s' if player.loans != 1 else ''}" if player.loans else ""
    text = f"{player.color.value.title()}\n${player.cash}{loans}"
    font = max(14.0, FONT * 1.2 * board.placement.scale)
    rect = quad.bbox
    return Sprite(*rect.center, round(rect.w), round(rect.h), Layer.OVERLAY, text=text,
                  zone=ZoneId(K.PURSE, player.index), font=font, style="active" if active else "plate")


def _delivery_bid(state: GameState, seat: int, quad: Quad, sealed: bool, scale: float) -> list[Sprite]:
    zone = ZoneId(K.DELIVERY_BID, seat)
    font = max(13.0, FONT * scale)
    rect = quad.bbox
    # A bidder still waiting has not bid, or (in a PlayerView) bid in secret and was withdrawn.
    delivery = state.delivery
    if delivery is not None and seat in delivery.bids and seat not in delivery.waiting:
        return [Sprite(*rect.center, round(rect.w), round(rect.h * 0.6), Layer.OVERLAY,
                       text=f"bid ${cash_in(state, zone)}", zone=zone, font=font, style="plate")]
    if sealed:
        w, h = OVERLAY_SIZES["bid-marker"]
        return [Sprite(*rect.center, w, h, Layer.OVERLAY, "bid-marker", zone=zone)]
    return []


def _auction_marker(state: GameState, auction, rect: Rect, caption_at: Point) -> list[Sprite]:
    """The played token sits on the lot it bid on, with the leading bid beside it: under a
    container lot, or at `caption_at` (above the bid trays) for a cash lot."""
    w, h = OVERLAY_SIZES["auction-token"]
    leader = state.players[auction.bidder].color.value.title()
    if auction.kind is LotKind.CONTAINER:
        offer = f"${auction.cash_bid}"
    else:
        offer = f"{auction.bid_size} container{'s' if auction.bid_size != 1 else ''}"
    # On a container lot the token sits in the lot's corner; a cash lot's circle carries its
    # amount, so the token sits just beside it.
    x, y = (rect.x1 - w / 2, rect.y0 + h / 2) if auction.kind is LotKind.CONTAINER else (rect.x1 + w / 3, rect.center[1])
    label = (rect.center[0], rect.y1 + FONT * 0.7) if auction.kind is LotKind.CONTAINER else caption_at
    # A cash bid is money in the bidder's BANK_BID zone; a container bid is drawn in the bid trays.
    zone = bank_bid(auction.bidder) if auction.kind is LotKind.CONTAINER else None
    return [Sprite(x, y, w, h, Layer.OVERLAY, "auction-token", zone=zone),
            Sprite(*label, round(rect.w * 1.4), FONT, Layer.LABEL,
                   text=f"{leader} bids {offer}", zone=zone, style="plate")]


def _mounts_of(surface: Surface) -> set[tuple[float, int]]:
    """Every (scale, rotation) a surface is drawn at, over all seatings."""
    if surface is Surface.BOARD:
        return {(seat.scale, seat.rotation) for seating in SEATINGS.values() for seat in seating.seats}
    if surface is Surface.SHIP:
        return {(SHIP_SCALE, heading) for heading in HEADINGS}
    if surface is Surface.TABLE:
        return set()
    return {(ISLAND_SCALE, 0)}


def asset_requests() -> set[tuple[str, int, int, int]]:
    """Every (asset, width, height, angle) the scene can draw, for prepare_assets.py."""
    requests: set[tuple[str, int, int, int]] = set()
    board_w, board_h = SURFACE_SIZES[Surface.BOARD]
    for scale, rotation in _mounts_of(Surface.BOARD):
        for color in C.PLAYER_COLORS:
            requests.add((board_asset(color), round(board_w * scale), round(board_h * scale), rotation))
    for surface, asset in ISLAND_ASSETS.items():
        w, h = SURFACE_SIZES[surface]
        requests.add((asset, round(w * ISLAND_SCALE), round(h * ISLAND_SCALE), 0))
    card = SEATINGS[3].card
    for asset in (AID_ASSET, AID_DIM_ASSET):
        requests.add((asset, round(card.w), round(card.h), 0))
    for heading in HEADINGS:
        for name in _piece_assets(Piece.SHIP):
            requests.add((name, *ship_size(), heading))
    for (kind, _), region in [*SCENE.items(), ((None, None), TOKEN_REST)]:
        for scale, rotation in _mounts_of(region.surface):
            mount = Mount(Placement(0, 0, rotation, scale), SURFACE_SIZES[region.surface])
            for piece in (ZONE_KINDS[kind].accepts if kind else set()) & PIECE_SIZES.keys() - {Piece.SHIP}:
                size = TableScene._piece_size(piece, scale * region.scale, region, mount.units(region.inner or
                                                                                              region.rect))
                if region.rotate:
                    size = size[1], size[0]
                angle = (rotation + (90 if region.rotate else 0)) % 360
                for name in _piece_assets(piece):
                    requests.add((name, *size, angle))
    for name, (w, h) in OVERLAY_SIZES.items():
        requests.add((name, w, h, 0))
    for name in _piece_assets(Piece.CONTAINER):
        requests.add((name, *piece_size(Piece.CONTAINER, TABLE_SCALE), 0))
        requests.add((name, *piece_size(Piece.CONTAINER, OPPONENT_SCALE), 0))  # opponents' "In hand" trays
    return requests


def _piece_assets(piece: Piece) -> list[str]:
    if piece is Piece.SHIP:
        return [f"ship-{color.value}" for color in C.PLAYER_COLORS]
    if PIECE_KINDS[piece].by_color:
        return [f"{PIECE_KINDS[piece].sprite}-{color.value}" for color in C.COLORS]
    return [PIECE_KINDS[piece].sprite]
