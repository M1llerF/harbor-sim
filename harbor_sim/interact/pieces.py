"""What can be picked up and drawn, declared once per piece kind (zones.Piece).

A Token is one piece on the table: its kind, its colour for containers and factories, and
its owner for a ship. PIECE_KINDS says how each kind is drawn, whether pieces of the kind
are interchangeable, whether a player may drag them, and how many sit in a zone."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, NamedTuple, Optional

from ..components import Color
from ..state import GameState
from ..zones import SUPPLY, ZONE_KINDS, Piece, ZoneId, ZoneKind, dock


class Token(NamedTuple):
    piece: Piece
    color: Optional[Color] = None
    owner: Optional[int] = None  # whose ship


def container(color: Color) -> Token:
    return Token(Piece.CONTAINER, color)


def factory(color: Color) -> Token:
    return Token(Piece.FACTORY, color)


WAREHOUSE = Token(Piece.WAREHOUSE)


def ship_token(owner: int) -> Token:
    return Token(Piece.SHIP, owner=owner)


def _containers(state: GameState, zone: ZoneId, token: Token) -> int:
    resolve = ZONE_KINDS[zone.kind].containers
    if resolve is None:
        return 0
    try:
        return resolve(state, zone)[token.color]
    except KeyError:  # a lot price that district does not have
        return 0


def _ships(state: GameState, zone: ZoneId, token: Token) -> int:
    ship = state.players[token.owner].ship
    return int(dock(ship.location, ship.harbor_owner) == zone)


def _factories(state: GameState, zone: ZoneId, token: Token) -> int:
    if zone == SUPPLY:
        return state.supply.factories[token.color]
    if zone.kind is ZoneKind.FACTORY_TRACK:
        return int(token.color in state.players[zone.owner].board.factories)
    return 0


def _warehouses(state: GameState, zone: ZoneId, token: Token) -> int:
    if zone == SUPPLY:
        return state.supply.warehouses
    if zone.kind is ZoneKind.WAREHOUSE_TRACK:
        return state.players[zone.owner].board.warehouses
    return 0


def _not_counted(state: GameState, zone: ZoneId, token: Token) -> int:
    return 0


@dataclass(frozen=True)
class PieceKind:
    sprite: str
    by_color: bool       # one sprite per colour
    draggable: bool      # players move it by hand, the rest move by controls or by the engine
    count: Callable[[GameState, ZoneId, Token], int] = _not_counted


PIECE_KINDS: dict[Piece, PieceKind] = {
    Piece.CONTAINER: PieceKind("container", by_color=True, draggable=True, count=_containers),
    Piece.FACTORY: PieceKind("factory", by_color=True, draggable=True, count=_factories),
    Piece.WAREHOUSE: PieceKind("warehouse", by_color=False, draggable=True, count=_warehouses),
    Piece.SHIP: PieceKind("ship", by_color=False, draggable=True, count=_ships),
    Piece.CASH: PieceKind("cash", by_color=False, draggable=False),
    Piece.LOAN: PieceKind("loan card", by_color=False, draggable=False),
    Piece.AUCTION_TOKEN: PieceKind("auction-token", by_color=False, draggable=True),
    Piece.BID_MARKER: PieceKind("bid marker", by_color=False, draggable=False),
}


def count_in(state: GameState, zone: ZoneId, token: Token) -> int:
    """How many pieces like `token` the zone holds in this state."""
    return PIECE_KINDS[token.piece].count(state, zone, token)
