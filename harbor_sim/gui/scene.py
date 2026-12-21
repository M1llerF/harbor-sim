"""Where everything sits on the table: pure data plus geometry, no tkinter.

SCENE maps a zone kind (and its key: a lot price, a Location, a Bank lot, a bid side, or the
owner's colour for island hexes) to a Region: the photo it lies on (a player board, one of the
two islands, a ship, or the table itself), a rectangle on that photo in 0..1 coordinates, and a
SlotLayout giving the snap positions of the pieces in it. A new location is one SCENE row.

`TableScene(players, focus)` arranges the photos on a TABLE_W x TABLE_H table in "table units",
with the focus seat's board largest. `layout(state)` turns a state (a PlayerView's state, or a
draft's preview) into Sprites; `zones_at(x, y, state)` is the inverse, for drops."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, NamedTuple, Optional, Sequence

from .. import components as C
from ..components import Color, PlayerColor
from ..interact.pieces import PIECE_KINDS, WAREHOUSE, Token, container, count_in, factory, ship_token
from ..state import GameState, Location, LotKind, Side
from ..zones import (ZONE_KINDS, Piece, ZoneId, ZoneKind, bank_bid, bank_cash, bank_lot, cash_in, containers_in,
                     zones_of)

TABLE_W, TABLE_H = 1600, 1000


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
    def center(self) -> tuple[float, float]:
        return (self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2

    def contains(self, x: float, y: float) -> bool:
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1

    def on(self, outer: Rect) -> Rect:
        """This rect, given in 0..1 coordinates of `outer`, in outer's units."""
        return Rect(outer.x0 + self.x0 * outer.w, outer.y0 + self.y0 * outer.h,
                    outer.x0 + self.x1 * outer.w, outer.y0 + self.y1 * outer.h)


def around(cx: float, cy: float, half_w: float, half_h: float) -> Rect:
    return Rect(cx - half_w, cy - half_h, cx + half_w, cy + half_h)


def table(x0: float, y0: float, x1: float, y1: float) -> Rect:
    """A rect in table units, as 0..1 coordinates of the table."""
    return Rect(x0 / TABLE_W, y0 / TABLE_H, x1 / TABLE_W, y1 / TABLE_H)


class Surface(str, Enum):
    BOARD = "board"                       # the zone owner's player board
    OFFSHORE = "offshore island"
    CONTAINER_ISLAND = "container island"
    SHIP = "ship"                         # the zone owner's ship, wherever it is docked
    TABLE = "table"


@dataclass(frozen=True)
class SlotLayout:
    """Snap positions for n pieces in a rect.

    `cols` pieces per row (0: one row of any length). With `fixed`, the rect is cut into that
    many equal cells (a printed track) and piece k sits in cell k. Otherwise the pieces are
    packed from the top, centred, and squeezed together (overlapping) when they do not fit,
    so every piece stays inside the rect."""
    cols: int = 0
    fixed: int = 0
    gap: float = 0.12  # spacing between pieces, as a share of the piece size

    def place(self, n: int, size: tuple[float, float], rect: Rect) -> list[tuple[float, float]]:
        if n <= 0:
            return []
        if self.fixed:
            return self._cells(n, rect)
        cols = min(self.cols or n, n)
        rows = math.ceil(n / cols)
        xs = _spread(cols, rect.x0, rect.x1, size[0], self.gap)
        ys = _spread(rows, rect.y0, rect.y1, size[1], self.gap, centred=False)
        return [(xs[k % cols], ys[k // cols]) for k in range(n)]

    def _cells(self, n: int, rect: Rect) -> list[tuple[float, float]]:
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


@dataclass(frozen=True)
class Region:
    surface: Surface
    rect: Rect                     # where drops land, in 0..1 coordinates of the surface photo
    slots: SlotLayout = GRID2
    scale: float = 1.0             # piece size relative to the surface's pieces
    inner: Optional[Rect] = None   # where the pieces sit, if smaller than `rect` (a ship's hold)
    rotate: bool = False           # pieces turned a quarter (containers across a ship's hold)
    stacked: bool = False          # one sprite per kind of piece, with a count (the supply)
    label: str = ""                # caption drawn with the region's frame
    layer: int = 1                 # the higher region wins where regions overlap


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

SCENE: dict[tuple[ZoneKind, Any], Region] = {
    **{(K.HARBOR_LOT, price): region for price, region in HARBOR_LOTS.items()},
    **{(K.FACTORY_LOT, price): region for price, region in FACTORY_LOTS.items()},
    (K.FACTORY_TRACK, None): Region(Surface.BOARD, Rect(0.03, 0.409, 0.084, 0.969), SlotLayout(cols=1, fixed=4)),
    (K.WAREHOUSE_TRACK, None): Region(Surface.BOARD, Rect(0.886, 0.025, 0.962, 0.652),
                                      SlotLayout(cols=1, fixed=5)),
    (K.DOCK, Location.HARBOR): Region(Surface.BOARD, Rect(0.17, -0.01, 0.875, 0.27), GRID2),
    (K.PURSE, None): Region(Surface.BOARD, Rect(0.0, 0.0, 0.16, 0.27), layer=0),
    (K.DELIVERY_BID, None): Region(Surface.BOARD, Rect(0.0, 0.27, 0.16, 0.42), layer=0),
    (K.SHIP, None): Region(Surface.SHIP, Rect(0, 0, 1, 1), SlotLayout(cols=5, fixed=5), scale=0.75,
                           inner=Rect(0.255, 0.2, 0.835, 0.82), rotate=True, layer=3),
    **{(K.BANK_HOLDING, color): Region(Surface.OFFSHORE, Rect(cx - 0.09, cy + 0.008, cx + 0.09, cy + 0.078), GRID3)
       for color, (cx, cy) in HOLDING_HEXES.items()},
    **{(K.BANK_LOT, lot): Region(Surface.OFFSHORE, Rect(x0, 0.035, x1, 0.175), GRID3)
       for lot, (x0, x1) in enumerate(BANK_LOT_SPANS)},
    **{(K.BANK_CASH, lot): Region(Surface.OFFSHORE, around(cx, 0.876, 0.06, 0.042))
       for lot, cx in enumerate(CASH_CIRCLES)},
    **{(K.ISLAND, color): Region(Surface.CONTAINER_ISLAND, Rect(cx - 0.15, cy + 0.03, cx + 0.15, cy + 0.12), GRID3)
       for color, (cx, cy) in ISLAND_HEXES.items()},
    (K.DOCK, Location.OCEAN): Region(Surface.TABLE, table(8, 243, 930, 333), ROW, label="Open sea", layer=0),
    (K.DOCK, Location.BANK): Region(Surface.TABLE, table(776, 879, 1186, 996), GRID2,
                                    label="Off-Shore Bank docks", layer=0),
    (K.DOCK, Location.CONTAINER_ISLAND): Region(Surface.TABLE, table(1194, 866, 1592, 996), GRID2,
                                                label="Container Island docks", layer=0),
    (K.SUPPLY, None): Region(Surface.TABLE, table(940, 243, 1592, 333), SlotLayout(cols=11, fixed=11),
                             stacked=True, label="Supply"),
    (K.IN_HAND, None): Region(Surface.TABLE, table(8, 814, 380, 992), SlotLayout(cols=6), label="In hand"),
    (K.BANK_BID, Side.FACTORY): Region(Surface.TABLE, table(388, 814, 576, 992), GRID4,
                                       label="Bank bid: factory stock"),
    (K.BANK_BID, Side.HARBOR): Region(Surface.TABLE, table(580, 814, 768, 992), GRID4,
                                      label="Bank bid: harbor stock"),
    # A cash bid on a container lot is shown as text by its lot; this is only its place on the table.
    (K.BANK_BID, None): Region(Surface.TABLE, table(388, 814, 768, 992), layer=0),
}

# Zones whose scene row is chosen by the owner's colour rather than by the zone's key.
KEYED_BY_OWNER_COLOR = frozenset({K.ISLAND, K.BANK_HOLDING})

# Piece sizes in table units at piece scale 1 (the focus board), matching the photos' proportions.
PIECE_SIZES = {Piece.CONTAINER: (46, 22), Piece.FACTORY: (40, 34), Piece.WAREHOUSE: (40, 44),
               Piece.SHIP: (230, 56)}
OVERLAY_SIZES = {"bill-10": (22, 33), "bill-01": (22, 33), "auction-token": (30, 30), "bid-marker": (28, 28)}

LARGE_BOARD = Rect(8, 341, 768, 806)
SMALL_BOARD_SIZE = (372, 227)
TOP_ROW = (8, 8, 394)  # first x, y, step
ISLANDS = {Surface.OFFSHORE: Rect(776, 341, 1186, 877), Surface.CONTAINER_ISLAND: Rect(1194, 341, 1592, 861)}
ISLAND_ASSETS = {Surface.OFFSHORE: "offshore-island", Surface.CONTAINER_ISLAND: "container-island"}
LARGE_SCALE = 1.0
SMALL_SCALE = SMALL_BOARD_SIZE[0] / LARGE_BOARD.w
# A container on an island is about 0.092 of the island's width (piece_scale_reference.json).
ISLAND_SCALES = {s: 0.0918 * rect.w / PIECE_SIZES[Piece.CONTAINER][0] for s, rect in ISLANDS.items()}
TABLE_SCALE = 0.75
FONT = 15  # caption height in table units

PHOTO_COLORS = {Color.WHITE: "white", Color.GREEN: "green", Color.RED: "red", Color.BLUE: "blue_gray",
                Color.YELLOW: "yellow"}


class Layer:
    SURFACE, FRAME, PIECE, SHIP, CARGO, OVERLAY, LABEL = range(7)


@dataclass(frozen=True)
class Sprite:
    """One thing to draw. An image when `asset` is set, else a text label or a frame (with
    `frame`). x, y is the centre in table units; w, h the size in table units."""
    x: float
    y: float
    w: int
    h: int
    layer: int
    asset: Optional[str] = None
    rotate: bool = False
    token: Optional[Token] = None
    zone: Optional[ZoneId] = None
    text: str = ""
    font: float = FONT
    frame: bool = False
    style: str = ""   # "plate", "caption", "active": how the renderer colours text and frames
    carrier: Optional[Token] = None  # the piece this one rides on (cargo on a ship) and moves with

    @property
    def rect(self) -> Rect:
        return around(self.x, self.y, self.w / 2, self.h / 2)

    @property
    def image_key(self) -> tuple[str, int, int, bool]:
        return self.asset, self.w, self.h, self.rotate


def piece_size(piece: Piece, scale: float, rotate: bool = False) -> tuple[int, int]:
    w, h = PIECE_SIZES[piece]
    w, h = max(1, round(w * scale)), max(1, round(h * scale))
    return (h, w) if rotate else (w, h)


def asset_name(token: Token, state: GameState) -> str:
    if token.piece is Piece.SHIP:
        return f"ship-{state.players[token.owner].color.value}"
    if PIECE_KINDS[token.piece].by_color:
        return f"{PIECE_KINDS[token.piece].sprite}-{token.color.value}"
    return PIECE_KINDS[token.piece].sprite


def board_asset(color: PlayerColor) -> str:
    return f"board-{color.value}"


def scene_key(zone: ZoneId, state: GameState) -> Any:
    if zone.kind in KEYED_BY_OWNER_COLOR:
        return state.players[zone.owner].color
    return zone.key


def region_of(zone: ZoneId, state: GameState) -> Optional[Region]:
    return SCENE.get((zone.kind, scene_key(zone, state))) or SCENE.get((zone.kind, None))


class Placement(NamedTuple):
    rect: Rect     # table units
    scale: float   # piece scale on it


@dataclass
class _Frame:
    """One layout pass: the state, and where each ship is (its cargo hold is a region on it)."""
    state: GameState
    ships: dict[int, Placement] = field(default_factory=dict)


class TableScene:
    """The table for one game: `focus` (the human's seat, or seat 0 when spectating) gets the large board."""

    def __init__(self, players: int, focus: Optional[int] = None):
        self.players = players
        self.focus = 0 if focus is None else focus
        self.boards: dict[int, Placement] = {self.focus: Placement(LARGE_BOARD, LARGE_SCALE)}
        x, y, step = TOP_ROW
        for k in range(1, players):
            seat = (self.focus + k) % players
            rect = Rect(x + (k - 1) * step, y, x + (k - 1) * step + SMALL_BOARD_SIZE[0], y + SMALL_BOARD_SIZE[1])
            self.boards[seat] = Placement(rect, SMALL_SCALE)

    def surface(self, surface: Surface, owner: Optional[int], frame: _Frame) -> Optional[Placement]:
        if surface is Surface.BOARD:
            return self.boards[owner]
        if surface is Surface.SHIP:
            return frame.ships.get(owner)
        if surface is Surface.TABLE:
            return Placement(Rect(0, 0, TABLE_W, TABLE_H), TABLE_SCALE)
        return Placement(ISLANDS[surface], ISLAND_SCALES[surface])

    def region_rect(self, zone: ZoneId, frame: _Frame) -> Optional[tuple[Region, Rect, float]]:
        """The zone's region, its rect in table units, and the piece scale in it."""
        region = region_of(zone, frame.state)
        if region is None:
            return None
        placed = self.surface(region.surface, zone.owner, frame)
        if placed is None:
            return None
        return region, region.rect.on(placed.rect), placed.scale * region.scale

    def _frame(self, state: GameState) -> _Frame:
        frame = _Frame(state)
        for zone in _dock_zones(state):
            found = self.region_rect(zone, frame)
            if found is None:
                continue
            region, rect, scale = found
            ships = [p.index for p in state.players if count_in(state, zone, ship_token(p.index))]
            size = piece_size(Piece.SHIP, scale)
            for seat, (x, y) in zip(ships, region.slots.place(len(ships), size, _below_caption(rect, region))):
                frame.ships[seat] = Placement(around(x, y, size[0] / 2, size[1] / 2), scale)
        return frame

    def zone_rects(self, state: GameState, extra: Iterable[ZoneId] = ()) -> list[tuple[ZoneId, Rect, int]]:
        """(zone, rect in table units, layer) for every zone with a place on the table; `extra` adds
        zones that are not in the state (a flow's trays)."""
        frame = self._frame(state)
        found = []
        for zone in self._zones(state, extra):
            placed = self.region_rect(zone, frame)
            if placed is not None:
                region, rect, _ = placed
                found.append((zone, rect, region.layer))
        return found

    def _zones(self, state: GameState, extra: Iterable[ZoneId] = ()) -> list[ZoneId]:
        bids = [bank_bid(p, side) for p in range(self.players) for side in (Side.FACTORY, Side.HARBOR)]
        return list(dict.fromkeys([*zones_of(state), *bids, *extra]))

    def zones_at(self, x: float, y: float, state: GameState, extra: Iterable[ZoneId] = ()) -> list[ZoneId]:
        """Every zone under the point, topmost first (the focus seat's first among equals)."""
        hits = [(zone, layer) for zone, rect, layer in self.zone_rects(state, extra) if rect.contains(x, y)]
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
        shared: dict[Rect, list[tuple[ZoneId, Token]]] = {}
        regions: dict[Rect, tuple[Region, float]] = {}
        existing = set(zones_of(state))
        for zone in self._zones(state, staged):
            placed = self.region_rect(zone, frame)
            if placed is None:
                continue
            region, rect, scale = placed
            if region.label and (zone.kind is not K.IN_HAND or zone in existing):
                sprites.append(_frame_sprite(rect, region.label))
            if region.stacked:
                sprites += self._stacks(state, zone, region, rect, scale)
                continue
            # Zones that share one rect (everyone's Bank bid trays) share its slots.
            regions[rect] = region, scale
            pieces = _pieces(state, zone, staged, zone in existing)
            shared.setdefault(rect, []).extend((zone, token) for token in pieces)
        for rect, items in shared.items():
            region, scale = regions[rect]
            sprites += self._place(state, region, rect, scale, items, frame)
        sprites += self._overlays(state, frame, sealed_bidders)
        return sprites

    def _surfaces(self, state: GameState) -> list[Sprite]:
        sprites = []
        for seat, placed in self.boards.items():
            sprites.append(_image(placed.rect, board_asset(state.players[seat].color), Layer.SURFACE))
        for surface, rect in ISLANDS.items():
            sprites.append(_image(rect, ISLAND_ASSETS[surface], Layer.SURFACE))
        return sprites

    def _place(self, state: GameState, region: Region, rect: Rect, scale: float,
               items: list[tuple[ZoneId, Token]], frame: _Frame) -> list[Sprite]:
        sprites = []
        inner = region.inner.on(rect) if region.inner else _below_caption(rect, region)
        ships = [(zone, token) for zone, token in items if token.piece is Piece.SHIP]
        pieces = [(zone, token) for zone, token in items if token.piece is not Piece.SHIP]
        for zone, token in ships:
            placed = frame.ships[token.owner]
            w, h = piece_size(Piece.SHIP, placed.scale)
            x, y = placed.rect.center
            sprites.append(Sprite(x, y, w, h, Layer.SHIP, asset_name(token, state), token=token, zone=zone))
        if pieces:
            size = piece_size(pieces[0][1].piece, scale, region.rotate)
            on_ship = region.surface is Surface.SHIP
            layer = Layer.CARGO if on_ship else Layer.PIECE
            for (zone, token), (x, y) in zip(pieces, region.slots.place(len(pieces), size, inner)):
                w, h = piece_size(token.piece, scale, region.rotate)
                sprites.append(Sprite(x, y, w, h, layer, asset_name(token, state), region.rotate, token, zone,
                                      carrier=ship_token(zone.owner) if on_ship else None))
        return sprites

    def _stacks(self, state: GameState, zone: ZoneId, region: Region, rect: Rect, scale: float) -> list[Sprite]:
        """The supply: one sprite per kind of piece with its count underneath."""
        tokens = supply_tokens()
        sprites = []
        inner = Rect(rect.x0, rect.y0 + FONT * 1.2, rect.x1, rect.y1 - FONT * 1.1)
        for token, (x, y) in zip(tokens, region.slots.place(len(tokens), (1, 1), inner)):
            n = count_in(state, zone, token)
            w, h = piece_size(token.piece, scale)
            if n:
                sprites.append(Sprite(x, y, w, h, Layer.PIECE, asset_name(token, state), token=token, zone=zone))
            sprites.append(Sprite(x, rect.y1 - FONT * 0.6, w, FONT, Layer.LABEL, text=f"x{n}", zone=zone,
                                  font=FONT * 0.9))
        return sprites

    def _overlays(self, state: GameState, frame: _Frame, sealed_bidders: Iterable[int]) -> list[Sprite]:
        sprites = []
        sealed = set(sealed_bidders)
        for player in state.players:
            board = self.boards[player.index]
            sprites.append(_plate(player, board, self.region_rect(ZoneId(K.PURSE, player.index), frame)[1],
                                  state.pending is not None and state.pending.actor == player.index
                                  and not state.game_over))
            bid_rect = self.region_rect(ZoneId(K.DELIVERY_BID, player.index), frame)[1]
            sprites += _delivery_bid(state, player.index, bid_rect, player.index in sealed, board.scale)
        for lot in range(C.BANK_LOT_COUNT):
            rect = self.region_rect(bank_cash(lot), frame)[1]
            sprites.append(Sprite(*rect.center, int(rect.w), int(rect.h * 0.7), Layer.LABEL,
                                  text=f"${state.bank.cash_lots[lot]}", zone=bank_cash(lot), font=FONT * 1.1,
                                  style="plate"))
        for auction in state.bank.auctions:
            lot_zone = bank_lot(auction.lot) if auction.kind is LotKind.CONTAINER else bank_cash(auction.lot)
            rect = self.region_rect(lot_zone, frame)[1]
            sprites += _auction_marker(state, auction, rect, frame)
        return sprites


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
    if Piece.SHIP in accepts:
        tokens += [ship_token(p.index) for p in state.players if count_in(state, zone, ship_token(p.index))]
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


def _image(rect: Rect, asset: str, layer: int) -> Sprite:
    return Sprite(*rect.center, round(rect.w), round(rect.h), layer, asset)


def _frame_sprite(rect: Rect, label: str) -> Sprite:
    return Sprite(*rect.center, round(rect.w), round(rect.h), Layer.FRAME, text=label, frame=True, style="caption")


def _plate(player, board: Placement, rect: Rect, active: bool) -> Sprite:
    loans = f"\n{player.loans} loan{'s' if player.loans != 1 else ''}" if player.loans else ""
    text = f"{player.color.value.title()}\n${player.cash}{loans}"
    font = max(14.0, FONT * 1.2 * board.scale)
    return Sprite(*rect.center, round(rect.w), round(rect.h), Layer.OVERLAY, text=text, zone=ZoneId(K.PURSE, player.index),
                  font=font, style="active" if active else "plate")


def _delivery_bid(state: GameState, seat: int, rect: Rect, sealed: bool, scale: float) -> list[Sprite]:
    zone = ZoneId(K.DELIVERY_BID, seat)
    font = max(13.0, FONT * scale)
    # A bidder still waiting has not bid, or (in a PlayerView) bid in secret and was withdrawn.
    delivery = state.delivery
    if delivery is not None and seat in delivery.bids and seat not in delivery.waiting:
        return [Sprite(*rect.center, round(rect.w), round(rect.h * 0.6), Layer.OVERLAY,
                       text=f"bid ${cash_in(state, zone)}", zone=zone, font=font, style="plate")]
    if sealed:
        w, h = OVERLAY_SIZES["bid-marker"]
        return [Sprite(*rect.center, w, h, Layer.OVERLAY, "bid-marker", zone=zone)]
    return []


def _auction_marker(state: GameState, auction, rect: Rect, frame: _Frame) -> list[Sprite]:
    w, h = OVERLAY_SIZES["auction-token"]
    leader = state.players[auction.bidder].color.value.title()
    if auction.kind is LotKind.CONTAINER:
        offer = f"${auction.cash_bid}"
    else:
        offer = f"{auction.bid_size} container{'s' if auction.bid_size != 1 else ''}"
    x, y = rect.x1 - w / 2, rect.y0 + h / 2
    # The cash lots sit at the island's foot, so their caption goes above them.
    label_y = rect.y1 + FONT * 0.7 if auction.kind is LotKind.CONTAINER else rect.y0 - FONT * 0.8
    # A cash bid is money in the bidder's BANK_BID zone; a container bid is drawn in the bid trays.
    zone = bank_bid(auction.bidder) if auction.kind is LotKind.CONTAINER else None
    return [Sprite(x, y, w, h, Layer.OVERLAY, "auction-token", zone=zone),
            Sprite(rect.center[0], label_y, round(rect.w * 1.4), FONT, Layer.LABEL,
                   text=f"{leader} bids {offer}", zone=zone, style="plate")]


def surface_scales(surface: Surface) -> set[float]:
    """Every piece scale a surface can have."""
    if surface is Surface.BOARD:
        return {LARGE_SCALE, SMALL_SCALE}
    if surface is Surface.TABLE:
        return {TABLE_SCALE}
    if surface is Surface.SHIP:
        return {scale * SCENE[(K.DOCK, loc)].scale for loc in Location
                for scale in surface_scales(SCENE[(K.DOCK, loc)].surface)}
    return {ISLAND_SCALES[surface]}


def asset_requests() -> set[tuple[str, int, int, bool]]:
    """Every (asset, width, height, rotated) the scene can draw, for prepare_assets.py."""
    requests: set[tuple[str, int, int, bool]] = set()
    for color in C.PLAYER_COLORS:
        requests.add((board_asset(color), round(LARGE_BOARD.w), round(LARGE_BOARD.h), False))
        requests.add((board_asset(color), *SMALL_BOARD_SIZE, False))
    for surface, rect in ISLANDS.items():
        requests.add((ISLAND_ASSETS[surface], round(rect.w), round(rect.h), False))
    for (kind, _), region in SCENE.items():
        for surface_scale in surface_scales(region.surface):
            scale = surface_scale * region.scale
            for piece in ZONE_KINDS[kind].accepts & PIECE_SIZES.keys():
                size = piece_size(piece, scale, region.rotate and piece is Piece.CONTAINER)
                for name in _piece_assets(piece):
                    requests.add((name, *size, region.rotate and piece is Piece.CONTAINER))
    for name, (w, h) in OVERLAY_SIZES.items():
        requests.add((name, w, h, False))
    return requests


def _piece_assets(piece: Piece) -> list[str]:
    if piece is Piece.SHIP:
        return [f"ship-{color.value}" for color in C.PLAYER_COLORS]
    if PIECE_KINDS[piece].by_color:
        return [f"{PIECE_KINDS[piece].sprite}-{color.value}" for color in C.COLORS]
    return [PIECE_KINDS[piece].sprite]
