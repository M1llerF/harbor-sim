"""Where everything sits on the pixel table: 640x360 logical pixels, nothing turned.

ArtLayout answers for places what the window, the drag controller, the selection and the animator
ask of a scene (zone_rects, zones_at, zone_at, quad_of, ship_poses, stacked). It reads the art
modules' own geometry, so the picture and the hit-tests cannot drift apart.

Seats: the focus seat is bottom-left (P2), the others follow in turn order clockwise: top-left
(P1), top-right (P3), bottom-right (P4); with three players the bottom-right cell is open sea.
Top-row boards have their quay at the bottom, facing the strait between the rows. Ships always
point east and slide: off their berth to the strait's passage row, along it, into the new berth.
Trays (containers a flow holds in hand) stand on the owner's trunk road between the districts."""

from __future__ import annotations

from typing import Iterable, Optional

from ..interact.specs import BOUGHT
from ..state import GameState, Location, LotKind, Side
from ..zones import ZoneId, ZoneKind, bank_bid, containers_in, dock, zones_of
from .geometry import Placement, Quad, Rect, box
from .sprites import ShipPose, Sprite
from .tools.pixel.art import board_layout as b3
from .tools.pixel.art import container_island as ci
from .tools.pixel.art import offshore_bank as ob
from .tools.pixel.art import table as at
from .tools.pixel.art.ship import DECK, L as SHIP_L
from .workings import workings

K = ZoneKind
SIZE = (640, 360)
SEAT_CELLS = ("P2", "P1", "P3", "P4")       # by position from the focus seat, clockwise from bottom-left
HOME_PLACE = {"P2": 1, "P1": 3, "P3": 9, "P4": 11}    # each seat's place at anchor, nearest its board
SHIP_H = DECK + 2                            # hull and its south face
SUPPLY_RECT = Rect(333, at.STRIP, 485, 360)  # the control strip's supply block (strip.py draws it)
ROAD_LOTS = (b3.LOTS_X[0], b3.LOTS_X[1])     # the trunk road between the lanes, where trays stand
TRAY_PITCH = 11
ZONE_LAYER = {K.DOCK: 0, K.SHIP: 5, K.IN_HAND: 4, K.BANK_BID: 3, K.DELIVERY_BID: 3}
LIGHTHOUSES = ((411, 9), (413, 213))         # their lamps, on the table


def _r(cell: str, x0, y0, x1, y1) -> Rect:
    ox, oy = at.CELLS[cell]
    return Rect(ox + x0, oy + y0, ox + x1, oy + y1)


def _quad(rect: Rect) -> Quad:
    return box(*rect.center, rect.w, rect.h)


class ArtLayout:
    """The places of one game's table."""

    stacked_kinds = frozenset({K.SUPPLY})

    def __init__(self, players: int, focus: Optional[int] = None):
        self.players = players
        self.focus = 0 if focus is None else focus
        self.size = SIZE
        self.controls = Rect(0, SUPPLY_RECT.y0, SIZE[0], SIZE[1])   # the control strip (strip.py)
        self.positions = {(self.focus + k) % players: k for k in range(players)}
        self.cell_of = {seat: SEAT_CELLS[k] for seat, k in self.positions.items()}

    @staticmethod
    def seating(players: int, colours_by_seat: dict[int, str], focus: Optional[int]) -> dict[str, Optional[str]]:
        """The art table's seats for a game: {'P1': player colour or None, ...}."""
        focus = 0 if focus is None else focus
        seats = {cell: None for cell in SEAT_CELLS}
        for k in range(players):
            seats[SEAT_CELLS[k]] = colours_by_seat[(focus + k) % players]
        return seats

    def stacked(self, zone: ZoneId, state: Optional[GameState] = None) -> bool:
        if zone.kind is K.ISLAND and state is not None:         # a full pad shows one stack per colour
            return sum(containers_in(state, zone).values()) > len(ci.PAD_SLOTS)
        return zone.kind in self.stacked_kinds

    speech_lane = (at.PASSAGE_Y, at.BOTTOM)                      # open water beside every dock, for the bubbles

    def speech_spot(self, state: GameState, seat: int) -> tuple[float, float]:
        """Where a seat's speech bubble points: the middle of its ship's side, on the side of the open water."""
        _, _, x, y = self.ship_place(state, seat)
        return x + SHIP_L / 2, y + SHIP_H if y < at.PASSAGE_Y else y

    water = (at.ROW_H + 1, at.BOTTOM - 1)                        # the strait's rows

    def workings(self, state: GameState) -> list[tuple[int, str, int, int, str]]:
        """What moves on the boards and islands (workings.py)."""
        return workings(self, state)

    def road(self, seat: int) -> Rect:
        """A board's trunk road, for its truck."""
        return _r(self.cell_of[seat], ROAD_LOTS[0], self.geo(seat).ROAD[0], ROAD_LOTS[1], self.geo(seat).ROAD[1])

    def geo(self, seat: int) -> b3.Geo:
        return b3.GEO[at.QUAY[self.cell_of[seat]]]

    def berth_rect(self, zone: ZoneId) -> Optional[Rect]:
        if zone.key is Location.HARBOR:
            cell = self.cell_of.get(zone.owner)
            if cell is None:
                return None
            y0, y1 = self.geo(zone.owner).berth()
            return _r(cell, b3.SHIP_X[0] - 1, y0, b3.SHIP_X[-1] + SHIP_L + 2, y1)
        if zone.key is Location.BANK:
            return _r("bank", ob.SHIP_X[0] - 1, ob.SHIP_Y, ob.SHIP_X[-1] + SHIP_L + 2, b3.H)
        if zone.key is Location.CONTAINER_ISLAND:
            return _r("island", ci.SHIP_X[0] - 1, 0, ci.SHIP_X[-1] + SHIP_L + 2, ci.QUAY[1])
        return Rect(0, at.ROW_H, 640, at.PASSAGE_Y - 1)          # the ocean: the strait's anchorage row

    def berth_index(self, zone: ZoneId, seat: int, docked: Iterable[int]) -> int:
        """At a harbor, visitors spread over its four berths by where they sit; at an island in seat order."""
        if zone.key is Location.HARBOR:
            visitors = self.players - 1
            k = (seat - zone.owner - 1) % self.players
            return round(k * (len(b3.SHIP_X) - 1) / max(1, visitors - 1)) if visitors > 1 else 1
        return sorted(docked).index(seat)

    def ship_place(self, state: GameState, seat: int) -> tuple[str, int, int, int]:
        """(cell, berth or anchorage place, hull x, hull y) of a seat's ship, on the table."""
        s = state.players[seat].ship
        zone = dock(s.location, s.harbor_owner)
        if s.location is Location.OCEAN:
            place = HOME_PLACE[self.cell_of[seat]]
            return "sea", place, at.ANCHORAGE[place], at.ANCHOR_Y
        docked = [p.index for p in state.players
                  if dock(p.ship.location, p.ship.harbor_owner) == zone]
        b = self.berth_index(zone, seat, docked)
        if s.location is Location.HARBOR:
            cell = self.cell_of[s.harbor_owner]
            ox, oy = at.CELLS[cell]
            return cell, b, ox + b3.SHIP_X[b], oy + b3.GEO[at.QUAY[cell]].SHIP_Y
        cell, xs, y = ("bank", ob.SHIP_X, ob.SHIP_Y) if s.location is Location.BANK else ("island", ci.SHIP_X, ci.SHIP_Y)
        ox, oy = at.CELLS[cell]
        return cell, b, ox + xs[b], oy + y

    @staticmethod
    def approach(sprite: Sprite) -> tuple[float, float]:
        """Where a ship's sprite lines up in the passage row before sliding in (its top is the hull's)."""
        return sprite.x, at.PASSAGE_Y + sprite.h / 2

    def ship_poses(self, state: GameState) -> dict[int, ShipPose]:
        poses = {}
        for p in state.players:
            _, _, x, y = self.ship_place(state, p.index)
            cx, cy = x + SHIP_L / 2, y + SHIP_H / 2
            poses[p.index] = ShipPose(Placement(cx, cy, 0, 1.0), (cx, at.PASSAGE_Y + SHIP_H / 2))
        return poses

    def _tray_rect(self, zone: ZoneId, count: int = 0) -> Optional[Rect]:
        """A tray stands on its owner's road: factory-bound on the left half, harbor-bound on the right,
        the containers in hand along the whole road."""
        cell = self.cell_of.get(zone.owner)
        if cell is None:
            return None
        g = self.geo(zone.owner)
        x0, x1 = ROAD_LOTS
        mid = (x0 + x1) // 2
        span = {Side.FACTORY: (x0, mid), BOUGHT: (mid, x1), Side.HARBOR: (mid, x1)}.get(zone.key, (x0, x1))
        return _r(cell, span[0], g.ROAD[0] - 1, span[1], g.ROAD[1] + 1)

    def rect_of(self, zone: ZoneId, state: GameState) -> Optional[Rect]:
        kind = zone.kind
        if kind is K.SUPPLY:
            return SUPPLY_RECT
        if kind is K.DOCK:
            return self.berth_rect(zone)
        if kind is K.SHIP:
            _, _, x, y = self.ship_place(state, zone.owner)
            return Rect(x, y, x + SHIP_L, y + SHIP_H)
        if kind in (K.BANK_LOT, K.BANK_CASH):
            x0 = ob.COLS[zone.key]
            top, bottom = (ob.LOT_TOP[0], ob.LOT_FACE[1]) if kind is K.BANK_LOT else (ob.VAULT_TOP[0], ob.VAULT_FACE[1])
            return _r("bank", x0, top, x0 + ob.COL_W, bottom)
        if kind is K.BANK_BID:
            x0, x1 = ob.COLS[0], ob.COLS[-1] + ob.COL_W
            mid = (x0 + x1) // 2
            if zone.key is Side.FACTORY:
                return _r("bank", x0, ob.COUNTER_TOP[0], mid, ob.COUNTER_FACE[1])
            if zone.key is Side.HARBOR:
                return _r("bank", mid, ob.COUNTER_TOP[0], x1, ob.COUNTER_FACE[1])
            auction = state.bank.auction_on(LotKind.CONTAINER) if state.bank.auctions else None
            lx = ob.COLS[auction.lot if auction is not None else 0]
            return _r("bank", lx + 2, ob.LOT_TAG[0], lx + ob.COL_W - 2, ob.LOT_TAG[1])
        if kind is K.BANK_HOLDING:
            colour = state.players[zone.owner].color.value
            x0, y0 = ob.BAY_POS[ob.BAY_ORDER.index(colour)]
            return _r("bank", x0 - 3, y0, x0 + ob.BAY_W, y0 + ob.BAY_H)
        if kind is K.ISLAND:
            tx, ty = ci.pad_top(state.players[zone.owner].color.value)
            return _r("island", tx - ci.R, ty - 21, tx + ci.R, ty + 21 + ci.RAISE)
        if kind is K.IN_HAND:
            return self._tray_rect(zone)
        cell = self.cell_of.get(zone.owner)
        if cell is None:
            return None
        g = self.geo(zone.owner)
        if kind is K.FACTORY_LOT:
            x0 = b3.F_LOTS[b3.F_PRICES.index(zone.key)]
            return _r(cell, x0, g.F_HEAD[0] - 1, x0 + 30, g.F_YARD[1])
        if kind is K.HARBOR_LOT:
            x0 = b3.H_LOTS[b3.H_PRICES.index(zone.key)]
            return _r(cell, x0, g.H_HEAD[0] - 1, x0 + 24, g.H_YARD[1])
        if kind is K.FACTORY_TRACK:
            ys = [y for band in g.F_CELLS for y in band]
            return _r(cell, b3.F_TRACK[0], min(ys), b3.F_TRACK[1], max(ys))
        if kind is K.WAREHOUSE_TRACK:
            ys = [y for band in g.W_CELLS for y in band]
            return _r(cell, b3.W_TRACK[0], min(ys), b3.W_TRACK[1], max(ys))
        if kind is K.PURSE:
            return _r(cell, *g.PANEL)
        if kind is K.DELIVERY_BID:
            mid = (ROAD_LOTS[0] + ROAD_LOTS[1]) // 2
            return _r(cell, mid - 22, g.ROAD[0] - 1, mid + 22, g.ROAD[1] + 1)
        return None

    def _zones(self, state: GameState, extra: Iterable[ZoneId] = ()) -> list[ZoneId]:
        bids = [bank_bid(p, side) for p in range(self.players) for side in (Side.FACTORY, Side.HARBOR)]
        return list(dict.fromkeys([*zones_of(state), *bids, *extra]))

    def zone_rects(self, state: GameState, extra: Iterable[ZoneId] = ()) -> list[tuple[ZoneId, Quad, int]]:
        found = []
        for zone in self._zones(state, extra):
            rect = self.rect_of(zone, state)
            if rect is not None:
                found.append((zone, _quad(rect), ZONE_LAYER.get(zone.kind, 1)))
        return found

    def zones_at(self, x: float, y: float, state: GameState, extra: Iterable[ZoneId] = ()) -> list[ZoneId]:
        """Every zone under the point, topmost first (the focus seat's first among equals)."""
        hits = [(zone, layer) for zone, quad, layer in self.zone_rects(state, extra) if quad.bbox.contains(x, y)]
        hits.sort(key=lambda hit: (-hit[1], hit[0].owner != self.focus))
        return [zone for zone, _ in hits]

    def zone_at(self, x: float, y: float, state: GameState, extra: Iterable[ZoneId] = ()) -> Optional[ZoneId]:
        hits = self.zones_at(x, y, state, extra)
        return hits[0] if hits else None

    def quad_of(self, zone: ZoneId, state: GameState) -> Optional[Quad]:
        rect = self.rect_of(zone, state)
        return None if rect is None else _quad(rect)
