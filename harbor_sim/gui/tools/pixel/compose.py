"""The surfaces of the pixel skin (player boards, Container Island, the Off-Shore Bank), composed
from the pack's tiles and props onto the scene's own regions.

A surface is composed once, in its own frame, at DENSITY art pixels per surface unit:
- the ground: pack tiles, painted pads, tracks, numerals and outlines, laid out from the scene's
  normalised regions (scene.py), so every Region lands on the art drawn for it;
- the props: pack models placed on the ground by table rows (`Prop`).
For a seat turned a quarter, `finish` turns the ground (flat paint turns exactly) and renders
every prop again at its turned angle, with its height up the screen; then it gives the land a
quay wall on its screen-bottom edges and the pack's outline. The art fills the surface's aspect,
so it is scaled straight to the box the scene asks for."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable, Optional, Sequence

import numpy as np
from PIL import Image, ImageDraw

from ....components import (BANK_LOT_COUNT, FACTORY_TRACK_COSTS, PLAYER_COLORS, WAREHOUSE_TRACK_COSTS, PlayerColor)
from ...scene import (BANK_BAY, BANK_LOT_SPANS, CASH_CIRCLES, CONTAINER_BAY, FACTORY_LOTS, HARBOR_LOTS,
                      HOLDING_HEXES, ISLAND_HEXES, NOTCHES, SCENE, SURFACE_SIZES, Rect, Surface)
from ....zones import ZoneKind
from . import palette as pal
from .font import draw_text, text_size
from .slices import Pack, Recolor, outlined, paste, render, sharp_scale

DENSITY = 0.52        # art pixels per surface unit: the pack's 24-pixel container is the game's 46
WALL = 3              # the quay wall's height in art pixels, on the land's screen-bottom edges
DIM = 0.42            # decoration is blended this far toward its ground, so pieces stand out
K = ZoneKind


@dataclass(frozen=True)
class Prop:
    """A pack model standing on a surface: at (u, v) of the surface (its ground centre), turned
    `angle` degrees in the surface's frame, with `lift`, a recolour, and `dim` toward the ground."""
    model: str
    at: tuple[float, float]
    angle: float = 0.0
    lift: float = 0.5
    recolor: Recolor = None
    dim: float = DIM
    upto: Optional[int] = None


@dataclass
class Art:
    """One surface being composed: the ground image (art pixels) and the props on it."""
    size: tuple[int, int]
    ground: Image.Image = None
    props: list[Prop] = field(default_factory=list)
    labels: list["Label"] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.ground is None:
            self.ground = Image.new("RGBA", self.size)

    @property
    def w(self) -> int:
        return self.size[0]

    @property
    def h(self) -> int:
        return self.size[1]

    def box(self, rect: Rect) -> tuple[int, int, int, int]:
        """A 0..1 rect in art pixels (x0, y0, x1, y1), exclusive ends."""
        return (round(rect.x0 * self.w), round(rect.y0 * self.h), round(rect.x1 * self.w), round(rect.y1 * self.h))

    def px(self, u: float, v: float) -> tuple[float, float]:
        return u * self.w, v * self.h

    def tile(self, pack: Pack, name: str, box, mask: Optional[np.ndarray] = None, row: int = 0) -> None:
        """Fills a box with a pack tile, repeated on the surface's own 32-pixel grid."""
        tile = pack.tile(name, 0, row)
        x0, y0, x1, y1 = box
        layer = Image.new("RGBA", self.size)
        ts = tile.width
        for ty in range(y0 // ts * ts, y1, ts):
            for tx in range(x0 // ts * ts, x1, ts):
                layer.paste(tile, (tx, ty))
        clip = np.zeros((self.h, self.w), bool)
        clip[max(0, y0):y1, max(0, x0):x1] = True
        if mask is not None:
            clip &= mask
        self._apply(layer, clip)

    def fill(self, color, box=None, mask: Optional[np.ndarray] = None) -> None:
        layer = Image.new("RGBA", self.size, (*color, 255) if len(color) == 3 else color)
        clip = np.ones((self.h, self.w), bool) if box is None else self._mask(box)
        if mask is not None:
            clip &= mask
        self._apply(layer, clip)

    def _mask(self, box) -> np.ndarray:
        x0, y0, x1, y1 = box
        clip = np.zeros((self.h, self.w), bool)
        clip[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = True
        return clip

    def _apply(self, layer: Image.Image, clip: np.ndarray) -> None:
        ground = np.array(self.ground)
        top = np.array(layer)
        ground[clip] = top[clip]
        self.ground = Image.fromarray(ground, "RGBA")

    def clear(self, box=None, mask: Optional[np.ndarray] = None) -> None:
        ground = np.array(self.ground)
        clip = self._mask(box) if box is not None else mask
        ground[clip] = 0
        self.ground = Image.fromarray(ground, "RGBA")

    def frame(self, box, color, width: int = 1) -> None:
        draw = ImageDraw.Draw(self.ground)
        x0, y0, x1, y1 = box
        for k in range(width):
            draw.rectangle((x0 + k, y0 + k, x1 - 1 - k, y1 - 1 - k), outline=(*color, 255))

    def surface(self, mask: np.ndarray, fill=pal.PAD, pack: Optional[Pack] = None) -> None:
        """Paved lot ground over a mask: the pack's asphalt, toned to `fill`."""
        self.fill(fill, mask=mask)
        if pack is not None:
            texture = dimmed(pack.tile("asphalt"), fill, 0.72)
            layer = Image.new("RGBA", self.size)
            for ty in range(0, self.h, texture.height):
                for tx in range(0, self.w, texture.width):
                    layer.paste(texture, (tx, ty))
            self._apply(layer, mask)

    def pad(self, box, edge, fill=pal.PAD, pack: Optional[Pack] = None) -> None:
        """A painted lot pad: paved, a painted border and corner ticks."""
        self.surface(self._mask(box), fill, pack)
        self.frame(box, pal.PAINT_DARK)
        x0, y0, x1, y1 = box
        self.frame((x0 + 1, y0 + 1, x1 - 1, y1 - 1), edge)
        draw = ImageDraw.Draw(self.ground)
        tick = (*pal.shaded(fill, 1.5), 255)
        for x, dx in ((x0 + 3, 1), (x1 - 4, -1)):
            for y, dy in ((y0 + 3, 1), (y1 - 4, -1)):
                draw.line([(x, y), (x + 2 * dx, y)], fill=tick)
                draw.line([(x, y), (x, y + 2 * dy)], fill=tick)

    def plate(self, centre, text: str, fill, ink=pal.PAINT, scale: int = 1, pad: tuple[int, int] = (2, 2),
              narrow: bool = False) -> None:
        """A painted sign with text, centred on `centre` (stamped at screen resolution)."""
        self.labels.append(Label(text, centre, ink, fill, scale, pad, narrow))

    def text(self, centre, text: str, ink, scale: int = 1, shadow=None, narrow: bool = False) -> None:
        self.labels.append(Label(text, centre, ink, None, scale, (0, 0), narrow, shadow))


@dataclass(frozen=True)
class Label:
    """Text painted on a surface, kept apart from the art so it is stamped crisply at the final
    size: `at` is its centre in art pixels, `scale` its glyph size at art resolution (7 * scale
    pixels high), `fill` the plate behind it (None: bare paint), `pad` the plate's margin in glyph
    pixels."""
    text: str
    at: tuple[float, float]
    ink: tuple
    fill: Optional[tuple] = None
    scale: int = 1
    pad: tuple[int, int] = (2, 2)
    narrow: bool = False
    shadow: Optional[tuple] = None


def label_image(label: Label, s: int) -> Image.Image:
    tw, th = text_size(label.text, s, label.narrow)
    if label.fill is None:
        image = Image.new("RGBA", (tw + s, th + s))
        draw_text(image, label.text, (0, 0), label.ink, scale=s, shadow=label.shadow, narrow=label.narrow)
        return image
    px, py = label.pad[0] * max(1, s // 2 + s % 2), label.pad[1] * max(1, s // 2 + s % 2)
    image = Image.new("RGBA", (tw + 2 * px + 2 + s, th + 2 * py + 2 + s))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, image.width - 1, image.height - 1), fill=(*label.fill, 255), outline=(*pal.OUTLINE, 255))
    draw_text(image, label.text, (1 + px, 1 + py), label.ink, scale=s, shadow=pal.shaded(label.fill, 0.55),
              narrow=label.narrow)
    return image


def stamp(image: Image.Image, labels: Sequence[Label], art_size: tuple[int, int], rotation: int) -> Image.Image:
    """Labels drawn on the scaled, turned surface: glyphs at a whole-pixel size near their
    designed size, turned with the surface."""
    w, h = art_size
    turned_w = h if rotation in (90, 270) else w
    ratio = image.width / turned_w
    out = image.copy()
    for label in labels:
        s = max(1, int(label.scale * ratio + 0.3))
        piece = label_image(label, s)
        if rotation:
            piece = piece.transpose(QUARTER[rotation])
        x, y = turn_point(*label.at, w, h, rotation)
        paste(out, piece, (round(x * ratio - piece.width / 2), round(y * ratio - piece.height / 2)))
    return out


# --- finishing: turn, props, walls, outline ----------------------------------------------------------

QUARTER = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}


def turn_point(x: float, y: float, w: int, h: int, rotation: int) -> tuple[float, float]:
    """A point of a w x h image, after the image is turned clockwise by `rotation`."""
    if rotation == 90:
        return h - y, x
    if rotation == 180:
        return w - x, h - y
    if rotation == 270:
        return y, w - x
    return x, y


def dimmed(image: Image.Image, toward, amount: float) -> Image.Image:
    if amount <= 0:
        return image
    data = np.array(image).astype(np.float32)
    data[..., :3] = data[..., :3] * (1 - amount) + np.array(toward, np.float32) * amount
    return Image.fromarray(data.astype(np.uint8), "RGBA")


def finish(pack: Pack, art: Art, rotation: int) -> Image.Image:
    ground = art.ground.transpose(QUARTER[rotation]) if rotation else art.ground.copy()
    land = np.array(ground)[..., 3] > 0
    ground = _walls(ground, land)
    for prop in sorted(art.props, key=lambda p: turn_point(*art.px(*p.at), art.w, art.h, rotation)[1]):
        shot = render(pack.prop(prop.model), prop.angle + rotation, prop.lift, prop.recolor, upto=prop.upto)
        image = outlined(shot.image, pal.OUTLINE, threshold=128)
        x, y = turn_point(*art.px(*prop.at), art.w, art.h, rotation)
        base = ground.getpixel((min(max(0, int(x)), ground.width - 1), min(max(0, int(y)), ground.height - 1)))
        image = dimmed(image, base[:3], prop.dim)
        paste(ground, image, (round(x - shot.pivot[0] - 1), round(y - shot.pivot[1] - 1)))
    return _edge(ground, land)


def _walls(image: Image.Image, land: np.ndarray) -> Image.Image:
    """The land's screen-bottom edges become a quay wall, WALL pixels high, darker below."""
    data = np.array(image)
    below = np.zeros_like(land)
    for k in range(1, WALL + 1):
        shifted = np.zeros_like(land)
        shifted[:-k] = land[k:]
        below |= land & ~shifted
    if below.any():
        rgb = data[..., :3].astype(np.float32)
        rgb[below] = rgb[below] * 0.45 + np.array((40, 36, 34), np.float32) * 0.2
        data[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    return Image.fromarray(data, "RGBA")


def _edge(image: Image.Image, land: np.ndarray) -> Image.Image:
    """The pack's 1-pixel outline on the land's edge, inside the surface."""
    data = np.array(image)
    inner = land.copy()
    inner[1:, :] &= land[:-1, :]
    inner[:-1, :] &= land[1:, :]
    inner[:, 1:] &= land[:, :-1]
    inner[:, :-1] &= land[:, 1:]
    edge = land & ~inner
    data[edge, :3] = pal.OUTLINE
    data[edge, 3] = 255
    return Image.fromarray(data, "RGBA")


# --- the player board -------------------------------------------------------------------------------

def art_size(surface: Surface) -> tuple[int, int]:
    w, h = SURFACE_SIZES[surface]
    return round(w * DENSITY), round(h * DENSITY)


MACHINES = ("crate_stack", "barrels", "fish_crates", "fuel_pump")  # beside the factory lots, dimmed
OFFICE_ROOF = {(158, 45, 40), (192, 70, 62)}
BANK_ROOF = pal.family_map(OFFICE_ROOF, (158, 45, 40), (206, 150, 48))  # the Bank's gilded roof


def compose_board(pack: Pack, player: PlayerColor) -> Art:
    art = Art(art_size(Surface.BOARD))
    w, h = art.size
    sign = pal.PLAYER_RGB[player]
    # The yard: concrete everywhere; the dock band's notches are open water.
    art.tile(pack, "concrete_a", (0, 0, w, h))
    top = round(NOTCHES[0].y1 * h)
    for notch in NOTCHES:
        art.clear(art.box(Rect(notch.x0, -0.1, notch.x1, notch.y1)))
    # Plank piers between the notches, and quay strips on either end.
    edges = [0.0] + [x for n in NOTCHES for x in (n.x0, n.x1)] + [1.0]
    for x0, x1 in zip(edges[::2], edges[1::2]):
        if 0 < x0 and x1 < 1:
            art.tile(pack, "planks_v", art.box(Rect(x0, 0, x1, NOTCHES[0].y1)))
    # Roads: along the dock band and between the harbor and the factory lots.
    road_top = (top, round(0.268 * h))
    art.tile(pack, "asphalt", (round(0.16 * w), road_top[0], w, road_top[1]))
    road_mid = (round(0.603 * h), round(0.708 * h))
    art.tile(pack, "asphalt", (round(0.086 * w), road_mid[0], w, road_mid[1]))
    for y0, y1 in (road_top, road_mid):
        y = (y0 + y1) // 2
        for x in range(round(0.18 * w), w - 4, 10):
            art.fill((222, 190, 60), (x, y, x + 5, y + 1))
        art.fill(pal.shaded((74, 74, 80), 0.8), (round(0.086 * w), y0, w, y0 + 1))
        art.fill((150, 148, 140), (round(0.086 * w), y1 - 1, w, y1))
    # The quay edge along the notches: fenders on the pier sides.
    for notch in NOTCHES:
        x0, _, x1, y1 = art.box(notch)
        for x in (x0 - 1, x1):
            for y in range(3, y1 - 2, 6):
                art.fill((30, 30, 34), (x, y, x + 1, y + 3))
        art.fill((30, 30, 34), (x0, y1, x1, y1 + 1))
    # Lots: paved pads. Their prices, like every number on a board, are drawn by the scene
    # (upright on every seat), on the clear concrete above a harbor lot and left of a factory lot.
    for region in HARBOR_LOTS.values():
        art.pad(art.box(region.rect), pal.PAD_EDGE, pack=pack)
    # Factory lots: a machine to the left of each pad, below the price's spot.
    for price, region in FACTORY_LOTS.items():
        box = art.box(region.rect)
        art.pad(box, pal.PAD_EDGE_FACTORY, pack=pack)
        left = box[0] - round(0.074 * w)
        machine = MACHINES[price % len(MACHINES)]
        art.props.append(Prop(machine, ((left + box[0]) / 2 / w, (box[3] - 13) / h), 0, 0.3, upto=14, dim=0.3))
    # The factory track (left) and warehouse track (right): one cell per building.
    _track(art, SCENE[(K.FACTORY_TRACK, None)].rect, len(FACTORY_TRACK_COSTS))
    _track(art, SCENE[(K.WAREHOUSE_TRACK, None)].rect, len(WAREHOUSE_TRACK_COSTS))
    # The company sign, in the player's colour: the scene's name-and-cash plate sits on its face.
    purse = art.box(SCENE[(K.PURSE, None)].rect)
    art.tile(pack, "cobblestone", purse)
    _sign(art, (purse[0] + 3, purse[1] + 3, purse[2] - 3, purse[3] - 3), sign)
    bid = art.box(SCENE[(K.DELIVERY_BID, None)].rect)
    art.tile(pack, "cobblestone", bid)
    art.frame((bid[0] + 3, bid[1] + 3, bid[2] - 3, bid[3] - 3), pal.shaded(sign, 0.9))
    # Decoration, dimmed: crates, barrels and bollards on the quay (no vehicles: seen from above
    # at an opponent's scale they do not read).
    art.props += [
        Prop("crate_stack", (0.84, 0.07), 0, 0.3, upto=12),
        Prop("barrels", (0.33, 0.06), 0, 0.3, upto=10),
        Prop("bollard", (0.36, 0.13), 0, 0.3), Prop("bollard", (0.475, 0.13), 0, 0.3),
        Prop("bollard", (0.53, 0.13), 0, 0.3), Prop("bollard", (0.645, 0.13), 0, 0.3),
    ]
    return art


def _track(art: Art, rect: Rect, cells: int) -> None:
    """A build track: one plain cell per building (its cost and storage are the scene's)."""
    x0, y0, x1, y1 = art.box(rect)
    art.fill(pal.OUTLINE, (x0 - 2, y0 - 2, x1 + 2, y1 + 2))
    for k in range(cells):
        ca, cb = y0 + round(k * (y1 - y0) / cells), y0 + round((k + 1) * (y1 - y0) / cells)
        box = (x0, ca + 1, x1, cb - 1)
        art.fill(pal.TRACK, box)
        art.frame(box, pal.TRACK_EDGE)
        art.fill(pal.shaded(pal.TRACK, 1.12), (box[0] + 1, box[1] + 1, box[2] - 1, box[1] + 3))


SIGN_FACE = (29, 42, 56)  # the plate's own colour (renderer STYLES["plate"]), so the plate sits flush


def _sign(art: Art, box, color) -> None:
    """The company sign: a frame in the player's colour, lit from above, round a dark face, with
    bolts in its corners, in the pack's outline."""
    x0, y0, x1, y1 = box
    art.fill(pal.OUTLINE, box)
    art.fill(color, (x0 + 1, y0 + 1, x1 - 1, y1 - 1))
    art.fill(pal.shaded(color, 1.25), (x0 + 1, y0 + 1, x1 - 1, y0 + 2))
    art.fill(pal.shaded(color, 0.7), (x0 + 1, y1 - 3, x1 - 1, y1 - 1))
    art.fill(pal.OUTLINE, (x0 + 4, y0 + 4, x1 - 4, y1 - 5))
    art.fill(SIGN_FACE, (x0 + 5, y0 + 5, x1 - 5, y1 - 6))
    for bx, by in ((x0 + 2, y0 + 2), (x1 - 3, y0 + 2), (x0 + 2, y1 - 4), (x1 - 3, y1 - 4)):
        art.fill(pal.shaded(color, 0.5), (bx, by, bx + 1, by + 1))


# --- the islands --------------------------------------------------------------------------------------

SAND = (226, 207, 152)
WET_SAND = (184, 158, 102)
FOAM = (250, 252, 252)
FOAM_BLUE = (127, 184, 224)


def hexagon(cx: float, cy: float, r: float) -> list[tuple[float, float]]:
    """A flat-topped hexagon's corners (art pixels), y squashed to the surface's aspect."""
    return [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in range(0, 360, 60)]


def _shore(art: Art, land: np.ndarray) -> None:
    """Sand, wet sand and a foam line along the land's edge, in the pack's shore colours."""
    rings = []
    current = land.copy()
    for _ in range(4):
        inner = current.copy()
        inner[1:, :] &= current[:-1, :]
        inner[:-1, :] &= current[1:, :]
        inner[:, 1:] &= current[:, :-1]
        inner[:, :-1] &= current[:, 1:]
        rings.append(current & ~inner)
        current = inner
    art.fill(FOAM_BLUE, mask=rings[0])
    art.fill(FOAM, mask=rings[1])
    art.fill(WET_SAND, mask=rings[2])


def _mask_polygon(size, points) -> np.ndarray:
    image = Image.new("L", size)
    ImageDraw.Draw(image).polygon(points, fill=255)
    return np.array(image) > 0


def _mask_rect(size, box) -> np.ndarray:
    m = np.zeros((size[1], size[0]), bool)
    x0, y0, x1, y1 = box
    m[max(0, y0):y1, max(0, x0):x1] = True
    return m


def _rounded(size, box, radius: int) -> np.ndarray:
    image = Image.new("L", size)
    ImageDraw.Draw(image).rounded_rectangle(box, radius=radius, fill=255)
    return np.array(image) > 0


def _hex_cell(art: Art, centre, r: float, color, pack: Pack) -> None:
    """A holding: the whole hexagon is its pad, paved, with a thick border in the owner's colour."""
    art.fill(pal.OUTLINE, mask=_mask_polygon(art.size, hexagon(*centre, r)))
    art.fill(color, mask=_mask_polygon(art.size, hexagon(*centre, r - 1)))
    art.fill(pal.shaded(color, 1.2), mask=_mask_polygon(art.size, hexagon(*centre, r - 2)) &
             ~_mask_polygon(art.size, hexagon(*centre, r - 3)))
    art.fill(pal.PAINT_DARK, mask=_mask_polygon(art.size, hexagon(*centre, r - 4)))
    art.surface(_mask_polygon(art.size, hexagon(*centre, r - 5)), pal.PAD, pack)


def compose_container_island(pack: Pack) -> Art:
    art = Art(art_size(Surface.CONTAINER_ISLAND))
    w, h = art.size
    # The island: rounded land, its bay on the left open to the sea, with a wooden wharf.
    land = _rounded(art.size, (3, 3, w - 4, h - 4), 26)
    bay = art.box(CONTAINER_BAY)
    land &= ~_mask_rect(art.size, (-1, bay[1], bay[2], bay[3]))
    art.tile(pack, "sand_a", (0, 0, w, h), mask=land)
    grass = _rounded(art.size, (14, 12, w - 14, h - 14), 30) & land
    grass &= ~_mask_rect(art.size, (0, bay[1] - 10, bay[2] + 10, bay[3] + 10))
    art.tile(pack, "grass_a", (0, 0, w, h), mask=grass)
    # The wharf along the bay: planks on the bay's three sides.
    wharf = _mask_rect(art.size, (bay[2], bay[1] - 8, bay[2] + 9, bay[3] + 8))
    wharf |= _mask_rect(art.size, (0, bay[1] - 8, bay[2], bay[1]))
    wharf |= _mask_rect(art.size, (0, bay[3], bay[2], bay[3] + 8))
    art.tile(pack, "planks_h", (0, 0, w, h), mask=wharf & land)
    _shore(art, land & ~wharf)
    # Paths from the wharf to the holdings.
    art.tile(pack, "dirt", (bay[2] + 9, round(0.47 * h), round(0.6 * w), round(0.53 * h)), mask=grass)
    # The five holdings, outlined in their players' colours.
    r = 0.227 * w
    for player, (cx, cy) in ISLAND_HEXES.items():
        _hex_cell(art, art.px(cx, cy), r, pal.PLAYER_RGB[player], pack)
    art.plate((0.29 * w, 14), "CONTAINER ISLAND", (54, 60, 74), scale=1, pad=(2, 1))  # clear of the hexes
    art.props += [
        Prop("lighthouse", (0.1, 0.9), 0, 0.3, upto=60, dim=0.15),
        Prop("fish_crates", (0.16, CONTAINER_BAY.y0 - 0.05), 0, 0.3, upto=10),
        Prop("bollard", (0.13, CONTAINER_BAY.y0 - 0.02), 0, 0.3), Prop("bollard", (0.13, CONTAINER_BAY.y1 + 0.02), 0, 0.3),
        Prop("crate_stack", (0.2, 0.2), 0, 0.3, upto=12), Prop("barrels", (0.2, 0.83), 0, 0.3, upto=10),
    ]
    return art


def compose_offshore(pack: Pack) -> Art:
    art = Art(art_size(Surface.OFFSHORE))
    w, h = art.size
    # A man-made island: a concrete platform with its bay on the right.
    land = _rounded(art.size, (2, 2, w - 3, h - 3), 8)
    bay = art.box(BANK_BAY)
    land &= ~_mask_rect(art.size, (bay[0], bay[1], w + 1, bay[3]))
    art.tile(pack, "concrete_b", (0, 0, w, h), mask=land)
    # A park on the left, roads between.
    park = _rounded(art.size, (8, round(0.24 * h), round(0.36 * w), round(0.8 * h)), 10)
    art.tile(pack, "grass_a", (0, 0, w, h), mask=park)
    art.tile(pack, "asphalt", (0, round(0.205 * h), bay[0], round(0.235 * h)), mask=land)
    art.tile(pack, "asphalt", (round(0.37 * w), round(0.205 * h), round(0.405 * w), round(0.82 * h)), mask=land)
    art.tile(pack, "asphalt", (0, round(0.8 * h), w, round(0.83 * h)), mask=land)
    # The quay along the bay: planks.
    quay = _mask_rect(art.size, (bay[0] - 8, bay[1] - 6, bay[0], bay[3] + 6))
    quay |= _mask_rect(art.size, (bay[0], bay[1] - 6, w, bay[1]))
    quay |= _mask_rect(art.size, (bay[0], bay[3], w, bay[3] + 6))
    art.tile(pack, "planks_v", (0, 0, w, h), mask=quay & land)
    # The Bank's three container lots (I, II, III) on a vault floor.
    vault = (round(0.1 * w), 4, round(0.9 * w), round(0.198 * h))
    art.tile(pack, "cobblestone", vault)
    art.frame(vault, pal.OUTLINE)
    for k, (x0, x1) in enumerate(BANK_LOT_SPANS):
        box = art.box(SCENE[(K.BANK_LOT, k)].rect)
        art.pad(box, pal.PAD_EDGE, pack=pack)
        art.plate(((box[0] + box[2]) / 2, box[3] + 4), "I" * (k + 1), (54, 60, 74), scale=1, pad=(2, 1),
                  narrow=True)
    # The holdings: hexes paved and outlined in their players' colours.
    r = 0.135 * w
    for player, (cx, cy) in HOLDING_HEXES.items():
        _hex_cell(art, art.px(cx, cy), r, pal.PLAYER_RGB[player], pack)
    # The cash spaces I, II, III: coin rings at the foot.
    for k, cx in enumerate(CASH_CIRCLES):
        x, y = art.px(cx, 0.876)
        rad = 0.05 * w
        draw = ImageDraw.Draw(art.ground)
        draw.ellipse((x - rad - 1, y - rad - 1, x + rad + 1, y + rad + 1), fill=(*pal.OUTLINE, 255))
        draw.ellipse((x - rad, y - rad, x + rad, y + rad), fill=(214, 152, 52, 255))
        draw.ellipse((x - rad + 2, y - rad + 2, x + rad - 2, y + rad - 2), fill=(*pal.PAD, 255))
        art.plate((x, y + rad + 6), "I" * (k + 1), (54, 60, 74), scale=1, pad=(2, 1), narrow=True)
    art.plate((0.2 * w, 0.255 * h), "BANK", (54, 60, 74), scale=1, pad=(2, 1))
    art.props += [
        Prop("harbor_office", (0.19, 0.43), 0, 0.25, BANK_ROOF, dim=0.1),
        Prop("oil_storage_tank", (0.19, 0.68), 0, 0.2, dim=0.3),
        Prop("bollard", (BANK_BAY.x0 - 0.03, BANK_BAY.y0 + 0.04), 0, 0.3),
        Prop("bollard", (BANK_BAY.x0 - 0.03, BANK_BAY.y1 - 0.04), 0, 0.3),
    ]
    return art


# --- the table of surfaces ---------------------------------------------------------------------------

def surface_art(pack: Pack, asset: str) -> Art:
    if asset.startswith("board-"):
        return compose_board(pack, PlayerColor(asset.split("-", 1)[1]))
    if asset == "container-island":
        return compose_container_island(pack)
    if asset == "offshore-island":
        return compose_offshore(pack)
    raise KeyError(asset)


SURFACE_ASSETS = {f"board-{p.value}" for p in PLAYER_COLORS} | {"container-island", "offshore-island"}

_finished: dict[tuple, tuple[Image.Image, Art]] = {}


def finished(pack: Pack, asset: str, rotation: int) -> tuple[Image.Image, Art]:
    """The surface's art turned and finished (props, walls, outline), labels not yet stamped."""
    key = (id(pack), asset, rotation)
    if key not in _finished:
        art = surface_art(pack, asset)
        _finished[key] = finish(pack, art, rotation), art
    return _finished[key]


def surface_image(pack: Pack, asset: str, w: int, h: int, angle: int, scale: float) -> Image.Image:
    """A surface for request (w, h, angle) at a display scale: the turned art scaled to the box,
    then its labels stamped at that size."""
    from .pieces import box_px
    image, art = finished(pack, asset, angle)
    return stamp(sharp_scale(image, box_px(w, h, scale, angle)), art.labels, art.size, angle)


# --- the sea ------------------------------------------------------------------------------------------

SEA_ASSET = "sea"
SEA_UNITS = 48  # table units per sea tile
SEA_CALM = 0.6  # how far the tile's highlights are blended toward its base colour


def sea_image(pack: Pack, scale: float, frame: int = 0) -> Image.Image:
    """The deep-water tile, calmed (its sparkles blended toward the base colour) so the table's
    pieces and boards stay the busiest thing on screen."""
    tile = pack.tile("water_deep_8f", frame)
    base = pal.colors_of([tile]).most_common(1)[0][0]
    calm = dimmed(tile, base, SEA_CALM)
    side = max(1, round(SEA_UNITS * scale))
    return sharp_scale(calm, (side, side))


def sea_color(pack: Pack) -> str:
    counts = pal.colors_of([pack.tile("water_deep_8f", 0)])
    r, g, b = counts.most_common(1)[0][0]
    return f"#{r:02x}{g:02x}{b:02x}"
