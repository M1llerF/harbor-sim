"""Where everything sits on the photo table, as data.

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
the way it points)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Any, NamedTuple, Optional, Sequence

from .. import components as C
from ..components import PlayerColor
from ..interact.specs import BOUGHT
from ..state import GameState, Location, Side
from ..zones import Piece, ZoneId, ZoneKind
from .geometry import Mount, Placement, Point, Rect, around, direction
from .sprites import ShipPose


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


def size_in(piece: Piece, scale: float, region: Region, inner: Rect) -> tuple[int, int]:
    """The piece's size in the surface's frame (turned a quarter in a rotated region)."""
    if region.slots.cells:
        cell = region.slots.cells[0].on(inner)
        return fit_in(piece, (cell.w, cell.h), scale, region.rotate)
    return piece_size(piece, scale, region.rotate)


def scene_key(zone: ZoneId, state: GameState) -> Any:
    if zone.kind in KEYED_BY_OWNER_COLOR:
        return state.players[zone.owner].color
    return zone.key


def region_of(zone: ZoneId, state: GameState) -> Optional[Region]:
    found = SCENE.get((zone.kind, scene_key(zone, state)))
    if found is None and zone.kind is not K.IN_HAND:
        found = SCENE.get((zone.kind, None))
    return found


def ship_pose(mount: Mount, berth: Berth) -> ShipPose:
    nose = mount.point(berth.anchor[0] * mount.w, berth.anchor[1] * mount.h)
    heading = (mount.rotation + berth.heading) % 360
    dx, dy = direction(heading)
    cx, cy = nose[0] - dx * SHIP_LENGTH / 2, nose[1] - dy * SHIP_LENGTH / 2
    back = berth.slide * SHIP_LENGTH
    return ShipPose(Placement(cx, cy, heading, SHIP_SCALE), (cx - dx * back, cy - dy * back))
