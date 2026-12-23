"""The photo table's image names, and the list of every image it can need (tools/prepare_assets.py makes them)."""

from __future__ import annotations

from .. import components as C
from ..components import PlayerColor
from ..interact.pieces import PIECE_KINDS, Token
from ..state import GameState
from ..zones import ZONE_KINDS, Piece
from .geometry import Mount, Placement
from .photo_layout import (HEADINGS, ISLAND_SCALE, OPPONENT_SCALE, OVERLAY_SIZES, PIECE_SIZES, SCENE, SEATINGS, SHIP_SCALE,
                           SURFACE_SIZES, TABLE_SCALE, TOKEN_REST, Surface, piece_size, ship_size, size_in)

AID_ASSET = "aid-card"
AID_DIM_ASSET = "aid-card-dim"  # the card darkened, cut into the panels of unavailable actions


def asset_name(token: Token, state: GameState) -> str:
    if token.piece is Piece.SHIP:
        return f"ship-{state.players[token.owner].color.value}"
    if PIECE_KINDS[token.piece].by_color:
        return f"{PIECE_KINDS[token.piece].sprite}-{token.color.value}"
    return PIECE_KINDS[token.piece].sprite


def board_asset(color: PlayerColor) -> str:
    return f"board-{color.value}"


ISLAND_ASSETS = {Surface.OFFSHORE: "offshore-island", Surface.CONTAINER_ISLAND: "container-island"}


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
                size = size_in(piece, scale * region.scale, region, mount.units(region.inner or region.rect))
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
