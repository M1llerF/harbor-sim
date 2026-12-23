"""The table in the approved pixel art, drawn for a state.

The picture is the seating's backdrop (art.table.Table, drawn once and cached) with one sprite per
live piece of the state: buildings and plots, containers, the panels' numbers, the Bank's bids,
ships with their holds, gangways and lines. A sprite's asset names a piece in `self.assets`
(RGBA at 1x); the window's image source scales it. Where things sit is art_layout.py's."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import Iterable, Optional

import numpy as np

from .. import components as C
from ..interact.flow_run import CardAction
from ..interact.pieces import WAREHOUSE, Token, container, factory, ship_token
from ..state import GameState, Location, LotKind, Side
from ..zones import (Piece, ZoneId, ZoneKind, bank_bid, bank_cash, bank_lot, containers_in, delivery_bid, dock, holding,
                     island, lot, purse, ship, track, zones_of)
from .art_layout import SIZE, TRAY_PITCH, ArtLayout
from .pixels import pixels
from .sprites import Layer, Sprite
from .tools.pixel.art import container_island as ci
from .tools.pixel.art import looks
from .tools.pixel.art import offshore_bank as ob
from .tools.pixel.art import table as at

K = ZoneKind
BACKDROP = "art-backdrop"
COIN = ("..kkk..", ".kyyyk.", "kywyyyk", "kwyyyyk", "kyyyyyk", ".kyyyk.", "..kkk..")   # money in flight


def colours(counter: Counter) -> tuple[str, ...]:
    """A Counter of containers as colour names, one per container, in the game's colour order."""
    return tuple(c.value for c in C.COLORS for _ in range(counter.get(c, 0)))


class ArtScene(ArtLayout):
    """The pixel table for one game: `table` is the seating's backdrop (made by the window, which
    caches it on disk)."""

    payment = ("coin", 7, 7)

    def __init__(self, players: int, focus: Optional[int] = None, table: Optional[at.Table] = None):
        super().__init__(players, focus)
        self.table = table
        self.assets: dict[str, np.ndarray] = {"coin": pixels(COIN, {"k": "yellow_dk", "y": "yellow", "w": "white"})}
        self._names: dict = {}
        self.look = "day"
        self.pictures: dict[str, tuple] = {}          # every piece by day, with its tags, to dress it for another look

    def layout(self, state: GameState, flow=None, sealed_bidders: Iterable[int] = ()) -> list[Sprite]:
        """Everything to draw for this state: the backdrop, then every piece. `flow` (a running flow)
        adds what its trays hold; `sealed_bidders` show a sealed delivery bid."""
        staged = dict(flow.staged) if flow is not None else {}
        existing = set(zones_of(state))

        def held(zone: ZoneId) -> Counter:
            have = Counter(containers_in(state, zone)) if zone in existing else Counter()
            return have + Counter(staged.get(zone, {}))

        sprites = [Sprite(SIZE[0] / 2, SIZE[1] / 2, SIZE[0], SIZE[1], Layer.SURFACE, BACKDROP)]
        if BACKDROP not in self.assets:
            self._show(BACKDROP, np.dstack([self.table.a, np.full(self.table.a.shape[:2], 255, np.uint8)]), self.table.tag)
        ships = self._ship_load(state, held)
        for seat in self.positions:
            sprites += self._board(state, seat, held, ships)
        sprites += self._bank(state, held, ships, flow)
        sprites += self._island(state, held, ships)
        sprites += self._at_sea(state, ships)
        sprites += self._trays(state, staged, existing, held)
        sprites += self._delivery_bids(state, set(sealed_bidders))
        return sprites

    def _name(self, ident, piece) -> str:
        name = self._names.get(ident)
        if name is None:
            name = self._names[ident] = f"art-{len(self._names)}"
            self._show(name, piece.rgba, piece.tag)
        return name

    def _show(self, name: str, rgba: np.ndarray, tag: np.ndarray) -> None:
        self.pictures[name] = rgba, tag
        self.assets[name] = self.dressed(name, self.look)

    def dressed(self, name: str, look: str) -> np.ndarray:
        """A piece's picture in a look (looks.py)."""
        rgba, tag = self.pictures[name]
        return looks.apply(rgba, look, tag)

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
            elif kind == "prop":                                 # named, so the ambience can hide it and play its frames
                sprites.append(replace(self._sprite(ident, piece, Layer.PIECE), style=f"prop {seat} {live[1]}"))
            elif kind == "panel":
                sprites.append(self._sprite(ident, piece, Layer.PIECE, zone=purse(seat)))
            else:
                ship_pieces.append((ident, piece))
        return sprites + self._with_holds(state, ship_pieces, lambda s: dock(Location.HARBOR, seat))

    def _bank(self, state: GameState, held, ships, flow=None) -> list[Sprite]:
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
            cargo = self._staged_bid(state, held, flow)
        bidding = flow is not None and flow.flow.action is CardAction.CALL_BANK
        bank_state = dict(lots_cargo=tuple(colours(held(bank_lot(i))) for i in range(C.BANK_LOT_COUNT)),
                          holding={c: colours(held(holding(i))) for c, i in seated.items()},
                          cash=tuple(bank.cash_lots), money=money, cargo=cargo, bidding=bidding)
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
            elif kind == "prop":
                sprites.append(replace(self._sprite(ident, piece, Layer.PIECE), style=f"prop bank {live[1]}"))
            elif kind == "bid":
                _, side, _, c = live
                sprites.append(self._sprite(ident, piece, Layer.PIECE, container(C.Color(c)),
                                            bank_bid(bidder[LotKind.CASH], Side(side))))
            else:
                ship_pieces.append((ident, piece))
        return sprites + self._with_holds(state, ship_pieces, lambda s: dock(Location.BANK))

    @staticmethod
    def _staged_bid(state: GameState, held, flow):
        """A container bid a running flow has staged before its auction exists: the counter shows it, and
        the line marks the cash lot the flow chose."""
        for p in state.players:
            factory_side = colours(held(bank_bid(p.index, Side.FACTORY)))
            harbor_side = colours(held(bank_bid(p.index, Side.HARBOR)))
            if factory_side or harbor_side:
                chosen = flow.choices.get("lot") if flow is not None else None
                lot_index = chosen.key if isinstance(chosen, ZoneId) and chosen.kind is K.BANK_CASH else 0
                return p.color.value, lot_index, factory_side, harbor_side
        return None

    def _island(self, state: GameState, held, ships) -> list[Sprite]:
        cargo = {p.color.value: colours(held(island(p.index))) for p in state.players}
        owner = {p.color.value: p.index for p in state.players}
        sprites, ship_pieces = [], []
        for ident, piece in self.table.island(cargo, self._docked(ships, "island")):
            live = ident[-1]
            if live[0] in ("pad", "stack"):                      # one container, or all of a colour with its count
                sprites.append(self._sprite(ident, piece, Layer.PIECE, container(C.Color(live[-1 if live[0] == "pad" else 2])),
                                            island(owner[live[1]])))
            elif live[0] == "prop":
                sprites.append(replace(self._sprite(ident, piece, Layer.PIECE), style=f"prop island {live[1]}"))
            else:
                ship_pieces.append((ident, piece))
        sprites += self._with_holds(state, ship_pieces, lambda s: dock(Location.CONTAINER_ISLAND))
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
