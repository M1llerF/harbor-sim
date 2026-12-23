"""The table in the approved pixel art: 640x360 logical pixels, nothing turned.

ArtScene gives the window, the drag controller, the selection and the animator the interface
TableScene gives them (layout, zone_rects, zones_at, zone_at, quad_of, ship_poses, stacked), built
from the art modules' own geometry, so the picture and the hit-tests cannot drift apart. The
picture is the seating's backdrop (art.table.Table, drawn once and cached) with one sprite per
live piece of the state: buildings and plots, containers, the panels' numbers, the Bank's bids,
ships with their holds, gangways and lines. A sprite's asset names a piece in `self.assets`
(RGBA at 1x); the window's image source scales it.

Seats: the focus seat is bottom-left (P2), the others follow in turn order clockwise: top-left
(P1), top-right (P3), bottom-right (P4); with three players the bottom-right cell is open sea.
Top-row boards have their quay at the bottom, facing the strait between the rows. Ships always
point east and slide: off their berth to the strait's passage row, along it, into the new berth.
Trays (containers a flow holds in hand) stand on the owner's trunk road between the districts."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import Iterable, Optional

import numpy as np

from .. import components as C
from ..interact.pieces import WAREHOUSE, Token, container, factory, ship_token
from ..interact.specs import BOUGHT
from ..state import GameState, Location, LotKind, Side
from ..zones import (Piece, ZoneId, ZoneKind, bank_bid, bank_cash, bank_lot, containers_in, delivery_bid, dock, holding,
                     island, lot, purse, ship, track, zones_of)
from .scene import Layer, Placement, Quad, Rect, ShipPose, Sprite, box
from .tools.pixel.art import board as b3
from .tools.pixel.art import container_island as ci
from .tools.pixel.art import offshore_bank as ob
from .tools.pixel.art import table as at
from .tools.pixel.art.master import MASTER
from .tools.pixel.art.ship import DECK, L as SHIP_L

K = ZoneKind
SIZE = (640, 360)
SEAT_CELLS = ("P2", "P1", "P3", "P4")       # by position from the focus seat, clockwise from bottom-left
HOME_PLACE = {"P2": 1, "P1": 3, "P3": 9, "P4": 11}    # each seat's place at anchor, nearest its board
SHIP_H = DECK + 2                            # hull and its south face
STRIP_RECT = Rect(0, at.STRIP, 640, 360)
SUPPLY_RECT = Rect(333, at.STRIP, 485, 360)  # the control strip's supply block (strip.py draws it)
ROAD_LOTS = (b3.LOTS_X[0], b3.LOTS_X[1])     # the trunk road between the lanes, where trays stand
TRAY_PITCH = 11
TRAY_ORDER = (Side.FACTORY, BOUGHT, Side.HARBOR, None)
ZONE_LAYER = {K.DOCK: 0, K.SHIP: 5, K.IN_HAND: 4, K.BANK_BID: 3, K.DELIVERY_BID: 3}
BACKDROP = "art-backdrop"
LIGHTHOUSES = ((411, 9), (413, 213))         # their lamps, on the table


def colours(counter: Counter) -> tuple[str, ...]:
    """A Counter of containers as colour names, one per container, in the game's colour order."""
    return tuple(c.value for c in C.COLORS for _ in range(counter.get(c, 0)))


def _r(cell: str, x0, y0, x1, y1) -> Rect:
    ox, oy = at.CELLS[cell]
    return Rect(ox + x0, oy + y0, ox + x1, oy + y1)


COIN = ("..kkk..", ".kyyyk.", "kywyyyk", "kwyyyyk", "kyyyyyk", ".kyyyk.", "..kkk..")   # money in flight


def _pixels(rows, cmap) -> np.ndarray:
    """RGBA of a small hand-drawn picture: one character a pixel, "." clear."""
    rgba = np.zeros((len(rows), len(rows[0]), 4), np.uint8)
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch != ".":
                rgba[j, i] = (*MASTER[cmap[ch]], 255)
    return rgba


def _quad(rect: Rect) -> Quad:
    return box(*rect.center, rect.w, rect.h)


class ArtScene:
    """The pixel table for one game: `table` is the seating's backdrop (made by the window, which
    caches it on disk)."""

    stacked_kinds = frozenset({K.SUPPLY})
    payment = ("coin", 7, 7)

    def __init__(self, players: int, focus: Optional[int] = None, table: Optional[at.Table] = None):
        self.players = players
        self.focus = 0 if focus is None else focus
        self.size = SIZE
        self.controls = Rect(0, SUPPLY_RECT.y0, SIZE[0], SIZE[1])   # the control strip (strip.py)
        self.positions = {(self.focus + k) % players: k for k in range(players)}
        self.cell_of = {seat: SEAT_CELLS[k] for seat, k in self.positions.items()}
        self.table = table
        self.assets: dict[str, np.ndarray] = {"coin": _pixels(COIN, {"k": "yellow_dk", "y": "yellow", "w": "white"})}
        self._names: dict = {}

    @staticmethod
    def seating(players: int, colours_by_seat: dict[int, str], focus: Optional[int]) -> dict[str, Optional[str]]:
        """The art table's seats for a game: {'P1': player colour or None, ...}."""
        focus = 0 if focus is None else focus
        seats = {cell: None for cell in SEAT_CELLS}
        for k in range(players):
            seats[SEAT_CELLS[k]] = colours_by_seat[(focus + k) % players]
        return seats

    # --- geometry --------------------------------------------------------------------------------
    def stacked(self, zone: ZoneId, state: Optional[GameState] = None) -> bool:
        return zone.kind in self.stacked_kinds

    speech_lane = (at.PASSAGE_Y, at.BOTTOM)                      # open water beside every dock, for the bubbles

    def speech_spot(self, state: GameState, seat: int) -> tuple[float, float]:
        """Where a seat's speech bubble points: the middle of its ship's side, on the side of the open water."""
        _, _, x, y = self.ship_place(state, seat)
        return x + SHIP_L / 2, y + SHIP_H if y < at.PASSAGE_Y else y

    water = (at.ROW_H + 1, at.BOTTOM - 1)                        # the strait's rows

    def workings(self, state: GameState) -> list[tuple[int, str, int, int, str]]:
        """What moves on the boards and islands: (seat or -1, what, x, y, the company's smoke colour)."""
        found = [(-1, "beacon", *spot, "") for spot in LIGHTHOUSES]
        for seat, cell in self.cell_of.items():
            player, g, (ox, oy) = state.players[seat], self._geo(seat), at.CELLS[cell]
            look = b3.THEMES[player.color.value]["smoke"]
            for (y0, _), colour in zip(g.F_CELLS, player.board.factories):
                found += [(seat, what, ox + b3.F_TRACK[0] + dx, oy + y0 + dy, look) for what, dx, dy in b3.WORKINGS[colour.value]]
        return found

    def road(self, seat: int) -> Rect:
        """A board's trunk road, for its truck."""
        return _r(self.cell_of[seat], ROAD_LOTS[0], self._geo(seat).ROAD[0], ROAD_LOTS[1], self._geo(seat).ROAD[1])

    def _geo(self, seat: int) -> b3.Geo:
        return b3.GEO[at.QUAY[self.cell_of[seat]]]

    def berth_rect(self, zone: ZoneId) -> Optional[Rect]:
        if zone.key is Location.HARBOR:
            cell = self.cell_of.get(zone.owner)
            if cell is None:
                return None
            y0, y1 = self._geo(zone.owner).berth()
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
        g = self._geo(zone.owner)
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
        g = self._geo(zone.owner)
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

    # --- drawing ---------------------------------------------------------------------------------
    def layout(self, state: GameState, draft=None, sealed_bidders: Iterable[int] = ()) -> list[Sprite]:
        """Everything to draw for this state: the backdrop, then every piece. `draft` (a running flow)
        adds what its trays hold; `sealed_bidders` show a sealed delivery bid."""
        staged = dict(draft.staged) if draft is not None else {}
        existing = set(zones_of(state))

        def held(zone: ZoneId) -> Counter:
            have = Counter(containers_in(state, zone)) if zone in existing else Counter()
            return have + Counter(staged.get(zone, {}))

        sprites = [Sprite(SIZE[0] / 2, SIZE[1] / 2, SIZE[0], SIZE[1], Layer.SURFACE, BACKDROP)]
        if BACKDROP not in self.assets:
            self.assets[BACKDROP] = np.dstack([self.table.a, np.full(self.table.a.shape[:2], 255, np.uint8)])
        ships = self._ship_load(state, held)
        for seat in self.positions:
            sprites += self._board(state, seat, held, ships)
        sprites += self._bank(state, held, ships, draft)
        sprites += self._island(state, held, ships)
        sprites += self._at_sea(state, ships)
        sprites += self._trays(state, staged, existing, held)
        sprites += self._delivery_bids(state, set(sealed_bidders))
        return sprites

    def _name(self, ident, piece) -> str:
        name = self._names.get(ident)
        if name is None:
            name = self._names[ident] = f"art-{len(self._names)}"
            self.assets[name] = piece.rgba
        return name

    def _sprite(self, ident, piece, layer: int, token: Optional[Token] = None, zone: Optional[ZoneId] = None,
                carrier: Optional[Token] = None, approach=None) -> Sprite:
        return Sprite(piece.x + piece.w / 2, piece.y + piece.h / 2, piece.w, piece.h, layer, self._name(ident, piece),
                      0, token, zone, carrier=carrier, approach=approach,
                      sideways=token is not None and token.piece is Piece.SHIP)

    def _ship_load(self, state: GameState, held) -> dict:
        """Per seat: (cell, berth or place, (colour, ((hold, cargo colour), ...)))."""
        out = {}
        for p in state.players:
            cell, b, _, _ = self.ship_place(state, p.index)
            out[p.index] = (cell, b, (p.color.value, tuple(enumerate(colours(held(ship(p.index)))))))
        return out

    def _docked(self, ships: dict, cell: str) -> dict:
        return {b: load for seat, (c, b, load) in ships.items() if c == cell}

    def _owner_of_colour(self, state: GameState, colour: str) -> int:
        return next(p.index for p in state.players if p.color.value == colour)

    def _ship_sprites(self, state, ident, piece, live, zone_of_dock) -> Optional[Sprite]:
        """A ship-related piece: the ship (with its approach), a hold's container, or a gangway or lines."""
        kind = live[0]
        if kind == "ship":
            seat = self._owner_of_colour(state, live[-1])
            sprite = self._sprite(ident, piece, Layer.SHIP, ship_token(seat), zone_of_dock(seat))
            return replace(sprite, approach=self.approach(sprite))
        if kind == "hold":
            return None   # placed by the caller, which knows whose ship it rides
        return self._sprite(ident, piece, Layer.CARGO if kind == "moorings" else Layer.PIECE)

    def _with_holds(self, state, pieces, zone_of_dock) -> list[Sprite]:
        """Sprites for a cell's or the sea's ship pieces: each hold rides the ship drawn before it."""
        sprites, rider = [], None
        for ident, piece in pieces:
            live = ident[-1]
            if live[0] == "hold":
                colour = live[-1]
                sprites.append(self._sprite(ident, piece, Layer.CARGO, container(C.Color(colour)), ship(rider),
                                            carrier=ship_token(rider)))
                continue
            sprite = self._ship_sprites(state, ident, piece, live, zone_of_dock)
            if live[0] == "ship":
                rider = sprite.token.owner
            sprites.append(sprite)
        return sprites

    def _board(self, state: GameState, seat: int, held, ships) -> list[Sprite]:
        cell = self.cell_of[seat]
        player = state.players[seat]
        b = player.board
        art_state = dict(factories=tuple(c.value for c in b.factories), warehouses=b.warehouses,
                         factory={p: colours(held(lot(Side.FACTORY, seat, p))) for p in b.factory_district.lots},
                         harbor={p: colours(held(lot(Side.HARBOR, seat, p))) for p in b.harbor_district.lots},
                         cash=player.cash, loans=player.loans)
        docked = self._docked(ships, cell)
        pieces = self.table.board(cell, art_state, docked)
        sprites, ship_pieces = [], []
        for ident, piece in pieces:
            live = ident[-1]
            kind = live[0]
            if kind == "factory":
                colour = live[2]
                sprites.append(self._sprite(ident, piece, Layer.PIECE,
                                            factory(C.Color(colour)) if colour else None,
                                            track(Piece.FACTORY, seat) if colour else None))
            elif kind == "warehouse":
                sprites.append(self._sprite(ident, piece, Layer.PIECE, WAREHOUSE if live[2] else None,
                                            track(Piece.WAREHOUSE, seat) if live[2] else None))
            elif kind == "lot":
                _, side, price, _, colour = live
                sprites.append(self._sprite(ident, piece, Layer.PIECE, container(C.Color(colour)),
                                            lot(Side(side), seat, price)))
            elif kind == "panel":
                sprites.append(self._sprite(ident, piece, Layer.PIECE, zone=purse(seat)))
            else:
                ship_pieces.append((ident, piece))
        return sprites + self._with_holds(state, ship_pieces, lambda s: dock(Location.HARBOR, seat))

    def _bank(self, state: GameState, held, ships, draft=None) -> list[Sprite]:
        bank = state.bank
        seated = {p.color.value: p.index for p in state.players}
        money = cargo = None
        for auction in bank.auctions:
            bidder = state.players[auction.bidder].color.value
            if auction.kind is LotKind.CONTAINER:
                money = (bidder, auction.cash_bid, auction.lot)
            else:
                cargo = (bidder, auction.lot, colours(held(bank_bid(auction.bidder, Side.FACTORY))),
                         colours(held(bank_bid(auction.bidder, Side.HARBOR))))
        if cargo is None:
            cargo = self._staged_bid(state, held, draft)
        bank_state = dict(lots_cargo=tuple(colours(held(bank_lot(i))) for i in range(C.BANK_LOT_COUNT)),
                          holding={c: colours(held(holding(i))) for c, i in seated.items()},
                          cash=tuple(bank.cash_lots), money=money, cargo=cargo)
        bidder = {LotKind.CONTAINER: None, LotKind.CASH: None}
        for auction in bank.auctions:
            bidder[auction.kind] = auction.bidder
        if cargo and bidder[LotKind.CASH] is None:
            bidder[LotKind.CASH] = seated[cargo[0]]
        sprites, ship_pieces = [], []
        for ident, piece in self.table.bank(bank_state, self._docked(ships, "bank")):
            live = ident[-1]
            kind = live[0]
            if kind == "bay":
                _, colour, _, c = live
                sprites.append(self._sprite(ident, piece, Layer.PIECE, container(C.Color(c)), holding(seated[colour])))
            elif kind == "lot":
                sprites.append(self._sprite(ident, piece, Layer.PIECE, container(C.Color(live[-1])), bank_lot(live[1])))
            elif kind == "tag":
                sprites.append(self._sprite(ident, piece, Layer.PIECE, zone=bank_bid(bidder[LotKind.CONTAINER])))
            elif kind == "cash":
                sprites.append(self._sprite(ident, piece, Layer.PIECE, zone=bank_cash(live[1])))
            elif kind == "counter":
                sprites.append(self._sprite(ident, piece, Layer.PIECE))
            elif kind == "bid":
                _, side, _, c = live
                sprites.append(self._sprite(ident, piece, Layer.PIECE, container(C.Color(c)),
                                            bank_bid(bidder[LotKind.CASH], Side(side))))
            else:
                ship_pieces.append((ident, piece))
        return sprites + self._with_holds(state, ship_pieces, lambda s: dock(Location.BANK))

    @staticmethod
    def _staged_bid(state: GameState, held, draft):
        """A container bid a running flow has staged before its auction exists: the counter shows it, and
        the line marks the cash lot the flow chose."""
        for p in state.players:
            factory_side = colours(held(bank_bid(p.index, Side.FACTORY)))
            harbor_side = colours(held(bank_bid(p.index, Side.HARBOR)))
            if factory_side or harbor_side:
                chosen = getattr(draft, "choices", {}).get("lot") if draft is not None else None
                lot_index = chosen.key if isinstance(chosen, ZoneId) and chosen.kind is K.BANK_CASH else 0
                return p.color.value, lot_index, factory_side, harbor_side
        return None

    def _island(self, state: GameState, held, ships) -> list[Sprite]:
        cargo = {p.color.value: colours(held(island(p.index))) for p in state.players}
        shown = len(ci.PAD_SLOTS) - 2         # a full pad gives its bottom row to the count of the rest
        cargo = {k: c if len(c) <= len(ci.PAD_SLOTS) else c[:shown] for k, c in cargo.items()}
        owner = {p.color.value: p.index for p in state.players}
        sprites, ship_pieces = [], []
        for ident, piece in self.table.island(cargo, self._docked(ships, "island")):
            live = ident[-1]
            if live[0] == "pad":
                sprites.append(self._sprite(ident, piece, Layer.PIECE, container(C.Color(live[-1])), island(owner[live[1]])))
            else:
                ship_pieces.append((ident, piece))
        sprites += self._with_holds(state, ship_pieces, lambda s: dock(Location.CONTAINER_ISLAND))
        for p in state.players:                                  # more than a pad holds: the rest as a count
            total = sum(held(island(p.index)).values())
            if total > len(ci.PAD_SLOTS):
                tx, ty = ci.pad_top(p.color.value)
                row = ci.PAD_SLOTS[-1][1]
                sprites.append(self._chip("island", ("pad more", p.color.value, total - shown), tx, ty + row,
                                          f"+{total - shown}", centred=True))
        return sprites

    def _at_sea(self, state: GameState, ships) -> list[Sprite]:
        sprites = []
        for seat, (cell, place, (colour, load)) in ships.items():
            if cell != "sea":
                continue
            pieces = self.table.at_sea(at.ANCHORAGE[place], at.ANCHOR_Y, colour, load)
            sprites += self._with_holds(state, pieces, lambda s: dock(Location.OCEAN))
        return sprites

    def _trays(self, state: GameState, staged: dict, existing: set, held) -> list[Sprite]:
        """Containers a flow holds in hand, on the owner's road; the tray shows while it exists or is staged."""
        sprites = []
        trays = [z for z in [*existing, *staged] if z.kind is K.IN_HAND]
        for zone in dict.fromkeys(trays):
            rect = self._tray_rect(zone)
            if rect is None:
                continue
            cell = self.cell_of[zone.owner]
            ox, oy = at.CELLS[cell]
            sprites.append(Sprite(*rect.center, round(rect.w), round(rect.h), Layer.FRAME, text="", frame=True,
                                  style="caption", zone=zone))
            for k, colour in enumerate(colours(held(zone))):
                per_row = max(1, int(rect.w - 2) // TRAY_PITCH)
                x = int(rect.x0 - ox) + 2 + (k % per_row) * TRAY_PITCH
                y = int(rect.y0 - oy) + 2 - 8 * (k // per_row)
                key = ("tray", x, y, colour)
                ident, piece = self.table.on_top(cell, key, lambda cv, x=x, y=y, c=colour:
                                                 cv.blit(x, y, ci.CONTAINER, ci.container(c), shadow=((1, 1),)))
                sprites.append(self._sprite(ident, piece, Layer.OVERLAY, container(C.Color(colour)), zone))
        return sprites

    def _delivery_bids(self, state: GameState, sealed: set[int]) -> list[Sprite]:
        """A delivery auction's bids, on each bidder's road: BID while sealed, the amount once shown."""
        if state.delivery is None:
            return []
        sprites = []
        delivery = state.delivery
        for bidder in range(self.players):
            rect = self.rect_of(delivery_bid(bidder), state)
            # A bidder still waiting has not bid, or (in a PlayerView) bid in secret and was withdrawn.
            if bidder in delivery.bids and bidder not in delivery.waiting:
                label = f"BID ${delivery.bids[bidder]}"
            elif bidder in sealed:
                label = "BID"
            else:
                continue
            if rect is None:
                continue
            cell = self.cell_of[bidder]
            ox, oy = at.CELLS[cell]
            sprites.append(self._chip(cell, ("delivery", bidder, label), int(rect.center[0] - ox), int(rect.y0 - oy) + 1,
                                      label, zone=delivery_bid(bidder), centred=True))
        return sprites

    def _chip(self, cell: str, key, x: int, y: int, label: str, zone: Optional[ZoneId] = None,
              centred: bool = False) -> Sprite:
        """A small dark plate with a yellow number, like a lot's price board."""
        tw = len(label) * 6 - 1
        x0 = x - (tw + 5) // 2 if centred else x

        def draw(cv):
            ob.raised(cv, x0, y, x0 + tw + 5, y + 8, y + 9, "asphalt_dk", "ink")
            ob.text(cv, label, x0 + 3, y + 1, "yellow")
        ident, piece = self.table.on_top(cell, (key, x0, y), draw)
        return self._sprite(ident, piece, Layer.LABEL, zone=zone)

