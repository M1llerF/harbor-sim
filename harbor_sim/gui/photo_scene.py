"""The photo table for one game: a state laid out as sprites, and the inverse, a point's zones.

One transform per surface (`Mount`) turns the regions of photo_layout.py into table units for
sprites, snaps, hit-tests and outlines, and rotated rectangles become `Quad`s. `layout(state)` turns
a state (a PlayerView's state, or a flow's preview) into Sprites. `zones_at(x, y, state)` is the
inverse, for drops."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence

from .. import components as C
from ..interact.pieces import WAREHOUSE, Token, container, count_in, factory, ship_token
from ..state import GameState, Location, LotKind, Side
from ..zones import (ZONE_KINDS, Piece, ZoneId, ZoneKind, bank_bid, bank_cash, bank_lot, cash_in, containers_in,
                     zones_of)
from .geometry import Mount, Placement, Point, Quad, Rect
from .photo_assets import AID_ASSET, ISLAND_ASSETS, asset_name, board_asset
from .photo_layout import (CASH_BID_CAPTION, GRID3, NOTCHES, OPPONENT_SCALE, OVERLAY_SIZES, SEATINGS, SURFACE_SIZES,
                           TOKEN_REST, TRAY_KINDS, Berth, Region, Surface, piece_size, region_of, ship_pose, ship_size,
                           size_in)
from .sprites import FONT, Layer, ShipPose, Sprite

K = ZoneKind


@dataclass
class _Frame:
    """One layout pass: the state, and each ship's pose (its cargo hold is a region on it)."""
    state: GameState
    ships: dict[int, ShipPose] = field(default_factory=dict)


class TableScene:
    """The table for one game, from the SEATINGS row for its player count."""

    def __init__(self, players: int, focus: Optional[int] = None):
        self.players = players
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
        """Which berth a ship takes: in the ocean its own seat's spot, at a harbor the notch
        that matches where the visitor sits (spread over the four), at an island the next free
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
        place by their board, from the seating. The focus seat's lies left of its board."""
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
        """(zone, outline on the table, layer) for every zone with a place on the table. `extra`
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

    def stacked(self, zone: ZoneId, state: GameState) -> bool:
        """Whether the zone shows one piece for a stack (a drag takes one off and leaves the rest)."""
        region = region_of(zone, state)
        return region is not None and region.stacked

    def layout(self, state: GameState, draft=None, sealed_bidders: Iterable[int] = ()) -> list[Sprite]:
        """Everything to draw for this state. `draft` (a running flow) adds the pieces in its trays
        (new, bought or returned containers, a container Bank bid not yet played). `sealed_bidders`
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
        size = size_in(items[0][1].piece, scale, region, inner)
        sprites = []
        for (zone, token), (x, y) in zip(items, region.slots.place(len(items), size, inner)):
            w, h = size_in(token.piece, scale, region, inner)
            if region.rotate:
                w, h = h, w  # the sprite's own (unturned) size (`angle` carries the quarter turn)
            sprites.append(Sprite(*mount.point(x, y), w, h, layer, asset_name(token, state), angle, token, zone,
                                  carrier=ship_token(zone.owner) if on_ship else None))
        return sprites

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
            label = mount.point(x, y + inner.h / rows / 2 - FONT * 0.9)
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
    # On a container lot the token sits in the lot's corner. A cash lot's circle carries its
    # amount, so the token sits just beside it.
    x, y = (rect.x1 - w / 2, rect.y0 + h / 2) if auction.kind is LotKind.CONTAINER else (rect.x1 + w / 3, rect.center[1])
    label = (rect.center[0], rect.y1 + FONT * 0.7) if auction.kind is LotKind.CONTAINER else caption_at
    # A cash bid is money in the bidder's BANK_BID zone. A container bid is drawn in the bid trays.
    zone = bank_bid(auction.bidder) if auction.kind is LotKind.CONTAINER else None
    return [Sprite(x, y, w, h, Layer.OVERLAY, "auction-token", zone=zone),
            Sprite(*label, round(rect.w * 1.4), FONT, Layer.LABEL,
                   text=f"{leader} bids {offer}", zone=zone, style="plate")]
