"""The shape a mark follows for each place and piece, and what no mark may cover.

On the pixel table the shapes come from the art's own geometry: a lot is its yard without the price sign, a
track is its next free plot, a ship is its hull, a pad on Container Island is a hexagon. The sign of a place
that can be chosen lights up. On the photo table the shapes are the places as the photos show them. Everything is in pixels of the marks' grid, as outlines.py
draws it."""

from __future__ import annotations

from typing import Iterable, Optional

import numpy as np
from PIL import Image, ImageDraw

from ..state import Side
from ..zones import Piece, ZoneId, ZoneKind
from .art_layout import ArtLayout
from .outlines import CLEAR, FAINT, Points, rect_points
from .sprites import Sprite
from .tools.pixel.art import board_layout as bl
from .tools.pixel.art import container_island as ci
from .tools.pixel.art import offshore_bank as ob
from .tools.pixel.art import table as at
from .tools.pixel.art.master import MASTER

K = ZoneKind
CRATE = (len(ci.CONTAINER[0]), len(ci.CONTAINER))
AROUND = (K.BANK_LOT, K.BANK_CASH, K.BANK_HOLDING, K.PURSE)    # their mark runs just outside them
SIGN_W = 16
HULL = ((-1, -1), (38, -1), (43, 6), (43, 7), (39, 16), (-1, 16))


class Shapes:
    def __init__(self, renderer, scene):
        self.renderer, self.scene = renderer, scene
        self.sign_of: dict[Points, tuple] = {}       # the box of a place's sign, by the place's shape

    @property
    def art(self) -> bool:
        return isinstance(self.scene, ArtLayout)

    # --- places --------------------------------------------------------------------------------------
    def places(self, zones: Iterable[ZoneId], state) -> list[Points]:
        """The shapes of places. One that is not on the table has none."""
        zones = list(zones)
        if self.art:
            shapes = {zone: shape for zone in zones if (shape := self._place(zone, state)) is not None}
            self.sign_of.update({shape: box for zone, shape in shapes.items() if (box := self._sign(zone, state))})
            return list(shapes.values())
        return [self.quad(quad, 3 * (zone.kind is K.BANK_CASH)) for zone, quad, _ in self.scene.zone_rects(state, zones)
                if zone in zones]                 # (a cash lot's plate fills it: the mark runs outside)

    def _place(self, zone: ZoneId, state) -> Optional[Points]:
        rect, kind = self.scene.rect_of(zone, state), zone.kind
        if rect is None:
            return None
        if kind in (K.FACTORY_LOT, K.HARBOR_LOT, K.FACTORY_TRACK, K.WAREHOUSE_TRACK):
            geo, top = self.scene.geo(zone.owner), at.CELLS[self.scene.cell_of[zone.owner]][1]
            if kind in (K.FACTORY_LOT, K.HARBOR_LOT):
                y0 = top + (geo.F_HEAD if kind is K.FACTORY_LOT else geo.H_HEAD)[1] - 2
                return rect_points(rect.x0, y0, rect.x1, rect.y1)
            board = state.players[zone.owner].board
            cells, built = ((geo.F_CELLS, len(board.factories)) if kind is K.FACTORY_TRACK
                            else (geo.W_CELLS, board.warehouses))
            if built < len(cells):
                return rect_points(rect.x0, top + cells[built][0], rect.x1, top + cells[built][1])
        if kind is K.SHIP:
            return tuple((round(rect.x0) + x, round(rect.y0) + y) for x, y in HULL)
        if kind is K.ISLAND:
            (cx, _), cy = rect.center, rect.y0 + 21
            tall = round(ci.R * 3 ** 0.5 / 2)
            return tuple((round(cx + x), round(cy + y)) for x, y in (
                (-ci.R, 0), (-ci.R // 2, -tall), (ci.R // 2, -tall), (ci.R, 0), (ci.R // 2, tall), (-ci.R // 2, tall)))
        if kind is K.IN_HAND:                # on the road: clear of the lots on both its sides, and of its containers
            return rect_points(rect.x0 - 2 + (zone.key is Side.HARBOR), rect.y0 + 1,
                               rect.x1 + 2 - 4 * (zone.key is Side.FACTORY), rect.y1 - 1)
        if kind is K.DELIVERY_BID:
            return rect_points(rect.x0, rect.y0 + 1, rect.x1, rect.y1 - 1)
        return rect_points(rect.x0, rect.y0, rect.x1, rect.y1, grow=kind in AROUND)

    def _sign(self, zone: ZoneId, state) -> Optional[tuple[int, int, int, int]]:
        """The plate that names a place: its price, amount, numeral or picture. Its far edges are just outside it."""
        rect, kind = self.scene.rect_of(zone, state), zone.kind
        x0, y0, x1, y1 = (round(v) for v in (rect.x0, rect.y0, rect.x1, rect.y1))
        if kind in (K.FACTORY_LOT, K.HARBOR_LOT):
            left = x0 + (x1 - x0 - SIGN_W - 1) // 2 + 1
            return left, y0 + 1, left + SIGN_W, y0 + 9
        if kind in (K.BANK_LOT, K.BANK_CASH):
            return x0 + 12 * (kind is K.BANK_CASH), y1 - 8 - (kind is K.BANK_CASH), x1 - (kind is K.BANK_CASH), y1
        if kind is K.BANK_BID and isinstance(zone.key, Side):
            return x0, y1 - 9, x1, y1
        if kind in (K.FACTORY_TRACK, K.WAREHOUSE_TRACK):
            (_, y0), (_, y1) = (shape := self._place(zone, state))[0], shape[2]
            board = state.players[zone.owner].board
            costs, built = (bl.F_COSTS, len(board.factories)) if kind is K.FACTORY_TRACK else (bl.W_COSTS, board.warehouses)
            if built < len(costs):
                wide = 6 * len(f"${costs[built]}") - 1
                left, top = (x0 + x1) // 2 - wide // 2 - 3, (y0 + y1 + 1) // 2 - 7
                return left, top, left + wide + 5, top + 10
        return None

    def lit(self, shape: Points) -> Iterable[tuple[np.ndarray, int, int]]:
        """The signs of the places in a shape, lit up: a yellow plate with dark words. And where each goes."""
        def ends(points: Points) -> tuple[int, int, int, int]:
            xs, ys = zip(*points)
            return min(xs), min(ys), -max(xs), -max(ys)
        for place, (x0, y0, x1, y1) in self.sign_of.items():
            if all(a >= b for a, b in zip(ends(place), ends(shape))):
                sign = self._seen(x0, y0, x1, y1)
                colours, count = np.unique(sign.reshape(-1, 3), axis=0, return_counts=True)
                words = (sign == colours[count.argsort()[-2:][0]]).all(-1)      # (after the plate, most of it is words)
                lit = np.full((*words.shape, 4), (*MASTER["yellow"], 255), np.uint8)
                lit[words] = (*MASTER["ink"], 255)
                if words[-1].any():                 # dark words need a row between them and the plate's dark edge
                    lit = np.concatenate([lit, np.zeros((2, *lit.shape[1:]), np.uint8)])
                    lit[-2], lit[-1] = (*MASTER["yellow"], 255), (*MASTER["ink"], 255)
                yield lit, x0, y0

    def _seen(self, x0: int, y0: int, x1: int, y1: int) -> np.ndarray:
        """What the table shows in a box, in the colours of the day."""
        out = np.zeros((y1 - y0, x1 - x0, 3), np.uint8)
        for sprite in sorted(self.renderer.sprites, key=lambda sprite: sprite.layer):
            left, top = round(sprite.x - sprite.w / 2), round(sprite.y - sprite.h / 2)
            if sprite.asset in self.scene.pictures and left < x1 and top < y1 and left + sprite.w > x0 and top + sprite.h > y0:
                a = self.scene.pictures[sprite.asset][0][max(0, y0 - top):y1 - top, max(0, x0 - left):x1 - left]
                part = out[max(0, top - y0):, max(0, left - x0):][:a.shape[0], :a.shape[1]]
                part[a[..., 3] > 0] = a[..., :3][a[..., 3] > 0]
        return out

    # --- pieces --------------------------------------------------------------------------------------
    def piece(self, sprite: Sprite, grow: int = 0) -> Points:
        """A piece without its shadow. `grow` pixels farther out for the mark round it."""
        if not self.art:
            return self.quad(sprite.quad, grow)
        x, y, w, h = round(sprite.x - sprite.w / 2), round(sprite.y - sprite.h / 2), sprite.w, sprite.h
        if sprite.token is not None and sprite.token.piece is Piece.CONTAINER and max(w, h) <= max(CRATE) + 2:
            w, h = CRATE if w > h else CRATE[::-1]
        return rect_points(x, y, x + w, y + h, grow)

    def quad(self, quad, grow: int = 0) -> Points:
        """A four-cornered shape of the table on the marks' grid."""
        if grow:
            quad = quad.grown(grow * self.renderer.grid / self.renderer.scale)
        points = [self.renderer.to_grid(*point) for point in quad.points]
        x1, y1 = (max(round(p[k]) for p in points) for k in (0, 1))
        return tuple((round(x) - (round(x) == x1), round(y) - (round(y) == y1)) for x, y in points)

    # --- what stays in sight -------------------------------------------------------------------------
    def keep(self, sprites: Iterable[Sprite], state, words: Iterable[tuple]) -> np.ndarray:
        """Containers, ships, buildings, price signs, bids and numbers, on the marks' grid."""
        im = Image.new("L", self.renderer.grid_size())
        draw = ImageDraw.Draw(im)
        for sprite in sprites:
            token = sprite.token
            if token is not None and token.piece is Piece.SHIP and self.art:
                x, y = round(sprite.x - sprite.w / 2), round(sprite.y - sprite.h / 2)
                draw.polygon([(x + a + (a < 0) - (a > 38), y + b + (b < 0) - (b > 15)) for a, b in HULL], fill=CLEAR)
            elif token is not None and token.piece is not Piece.AUCTION_TOKEN:
                draw.polygon(self.piece(sprite), fill=CLEAR)
            elif self.art and token is None and sprite.zone is not None and sprite.zone.kind in (K.BANK_BID, K.DELIVERY_BID):
                draw.polygon(self.piece(sprite), fill=CLEAR)
        for box in words:
            draw.rectangle(box, fill=CLEAR)
        if self.art:
            for seat, cell in self.scene.cell_of.items():
                geo, (left, top) = bl.GEO[at.QUAY[cell]], at.CELLS[cell]
                for lots, wide, head in ((bl.F_LOTS, 30, geo.F_HEAD), (bl.H_LOTS, 24, geo.H_HEAD)):
                    for x in lots:
                        x0 = left + x + (wide - SIGN_W - 1) // 2 + 1
                        draw.rectangle((x0, top + head[0], x0 + SIGN_W - 1, top + head[1] - 1), fill=CLEAR)
                        draw.rectangle((left + x + 3, top + head[1] + 1, left + x + wide - 4, top + head[1] + 2), fill=FAINT)
            for name, x0, y0, x1, y1 in self._signs():
                left, top = at.CELLS[name]
                draw.rectangle((left + x0, top + y0, left + x1 - 1, top + y1 - 1), fill=CLEAR)
        return np.array(im)

    @staticmethod
    def _signs() -> Iterable[tuple[str, int, int, int, int]]:
        """The Bank's numerals, amounts and pictures, and the companies' badges on Container Island."""
        for x in ob.COLS:
            middle = x + ob.COL_W // 2
            yield "bank", middle - 8, ob.LOT_FACE[0] + 1, middle + 9, ob.LOT_FACE[1]
            yield "bank", middle - 8, ob.VAULT_TOP[0] + 1, middle + 9, ob.VAULT_TOP[1] - 1
            yield "bank", x + 3, ob.VAULT_FACE[0] + 1, x + ob.COL_W - 1, ob.VAULT_FACE[1] - 1
        left, right = ob.COLS[0], ob.COLS[-1] + ob.COL_W
        for x in ((3 * left + right) // 4, (left + 3 * right) // 4):       # the pictures on the counter's halves
            yield "bank", x - 4, ob.COUNTER_FACE[0] + 1, x + 5, ob.COUNTER_FACE[0] + 8
        for company in ci.HEXES:
            x, y = ci.pad_top(company)
            x, y = x + ci.PAD_BADGE[0], y + ci.PAD_BADGE[1]
            yield "island", x, y, x + 10, y + 10
