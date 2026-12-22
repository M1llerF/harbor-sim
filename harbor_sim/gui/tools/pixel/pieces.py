"""The pieces of the pixel skin, as one table of recipes over the slice renderer.

Each recipe names a model builder (pack slices, edited as data: rows remapped, colours mapped,
voxels added), its recolour map, its lift, and how it is fitted into the box the scene asks for:
- "fit": the visible pixels fill the box (one size for every angle of that box), centred;
- "frame": the model's own frame is the box (the ship: its deck's five bays land on the scene's
  HOLD_SECTIONS at every heading; the hull below the deck shows as height, down the screen).
Every piece gets the pack's 1-pixel near-black outline at screen resolution, so it reads clearly
against the boards at every scale."""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Optional

import numpy as np
from PIL import Image, ImageDraw

from ....components import COLORS, PLAYER_COLORS, Color, PlayerColor
from ...scene import HOLD_EDGES, HOLD_SECTIONS, SHIP_SCALE, SURFACE_SIZES, Surface
from . import palette as pal
from .slices import Model, Pack, Recolor, Rendered, outlined, placed, render, sharp_scale, visible_box

SHIP_W, SHIP_H = SURFACE_SIZES[Surface.SHIP]


def turned_size(w: float, h: float, angle: float) -> tuple[float, float]:
    c, s = abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle)))
    return w * c + h * s, w * s + h * c


def box_px(w: int, h: int, scale: float, angle: int) -> tuple[int, int]:
    """The canvas of a request: its turned box at this display scale, as the photo skin sizes it."""
    bw, bh = max(1, round(w * scale)), max(1, round(h * scale))
    tw, th = turned_size(bw, bh, angle)
    return max(1, math.floor(tw + 1e-6)), max(1, math.floor(th + 1e-6))


def edit(image: Image.Image, fn: Callable[[np.ndarray], None]) -> Image.Image:
    data = np.array(image)
    fn(data)
    return Image.fromarray(data, "RGBA")


def remap_rows(model: Model, rows: list[int]) -> Model:
    """A model whose row k is the source's row rows[k] on every slice (lengthen or shorten a
    hull by repeating or dropping its parallel mid-body)."""
    out = []
    for piece in model.slices:
        data = np.array(piece)
        out.append(Image.fromarray(data[rows], "RGBA"))
    return Model(model.name, out)


def remap_cols(model: Model, cols: list[int]) -> Model:
    out = []
    for piece in model.slices:
        data = np.array(piece)
        out.append(Image.fromarray(data[:, cols], "RGBA"))
    return Model(model.name, out)


# --- containers ----------------------------------------------------------------------------------

CONTAINER_LIFT = 0.5


@lru_cache(maxsize=None)
def container_model(pack: Pack) -> Model:
    """The pack's container, lying along x (doors to the right), lengthened to the game's
    proportions, with roof ribs and a dark door end so its direction reads from above."""
    model = pack.prop("container_red")
    model = model.cropped(model.footprint())                       # 10 x 24, doors at the bottom
    model = model.transposed(Image.Transpose.ROTATE_90)           # 24 x 10, doors on the right
    w, h = model.size
    cols = list(range(0, w // 2)) + [w // 2 - 1, w // 2] + list(range(w // 2, w))  # 26 long
    model = remap_cols(model, cols)
    keep = [0, 1, 3, 5, 7, 9]                                      # base, four walls, roof
    slices = [model.slices[k] for k in keep]
    roof = pal.PACK_CONTAINER["top"]
    rib = pal.shaded(roof, 0.9)
    door = pal.shaded(roof, 0.72)

    def ribs(data: np.ndarray) -> None:
        solid = data[..., 3] > 0
        xs = np.nonzero(solid.any(axis=0))[0]
        x0, x1 = int(xs.min()), int(xs.max())
        for x in range(x0 + 2, x1 - 2, 2):
            data[solid[:, x], x, :3] = rib
        data[solid[:, x1], x1, :3] = door
        data[solid[:, x1 - 1], x1 - 1, :3] = door
        ys = np.nonzero(solid.any(axis=1))[0]
        mid = (int(ys.min()) + int(ys.max())) // 2
        data[mid:mid + 1, x1 - 1, :3] = pal.OUTLINE

    slices[-1] = edit(slices[-1], ribs)
    return Model("container", slices)


def container_recolor(color: Color) -> dict:
    mapping = pal.container_map(color)
    roof = pal.PACK_CONTAINER["top"]
    mapping[pal.shaded(roof, 0.9)] = pal.shaded(mapping[roof], 0.9)
    mapping[pal.shaded(roof, 0.72)] = pal.shaded(mapping[roof], 0.72)
    return mapping


# --- factories and warehouses -------------------------------------------------------------------

BUILDING_LIFT = 0.5
WALL_BRICK = {(138, 74, 50), (168, 96, 62), (103, 55, 37), (138, 106, 69), (103, 79, 51)}
ROOF_RED = {(158, 45, 40), (192, 70, 62)}


@lru_cache(maxsize=None)
def warehouse_model(pack: Pack) -> Model:
    """The pack's small warehouse, as it is (recoloured grey)."""
    model = pack.prop("warehouse_small")
    return model.cropped(model.footprint())


# The factory: a sawtooth-roofed hall in the container's colour with a tall brick stack and a
# puff of smoke, built voxel by voxel (the pack has no factory). It is drawn upright on every
# seat, like a sign, so its stack always rises behind the hall; one slice per pixel of height.
FACTORY_LIFT = 1.0
FACTORY_TALL = 1.6      # its image may use this much of its track cell's length (the box's height)
HALL = (1, 10, 23, 24)  # x0, y0, x1, y1 of the hall (model pixels), seen from its front (y1)
HALL_WALL = 4           # wall slices
TOOTH = 5               # sawtooth period (rows): each tooth climbs to a glazed front facing the viewer
STACK = (16, 3, 22, 9)  # the chimney's footprint, behind the hall's right end
STACK_TOP = 16
BRICK = (124, 62, 48)
BRICK_DARK = (92, 44, 36)
STACK_BAND = (226, 224, 216)
GLASS = (92, 122, 146)
GLASS_DARK = (40, 58, 74)
SMOKE = ((238, 238, 242), (200, 202, 210))
SMOKE_PUFFS = ((-0.5, 0, 2.6), (-2.5, 2, 2.2))  # (dx, slices above the stack, radius)


@lru_cache(maxsize=None)
def factory_model(color: Color) -> Model:
    body = pal.CONTAINER_RGB[color]
    wall = pal.shaded(body, 0.72)
    roof = pal.shaded(body, 0.92)
    ridge = tuple(min(255, round(c * 1.06 + 14)) for c in roof)
    w, h = HALL[2] + 2, HALL[3] + 1
    n = STACK_TOP + 6
    data = np.zeros((n, h, w, 4), np.uint8)
    x0, y0, x1, y1 = HALL
    data[:HALL_WALL, y0:y1, x0:x1] = (*wall, 255)
    for k in (1, 2):  # windows along the front wall
        for x in range(x0 + 2, x1 - 2, 4):
            data[k, y1 - 1, x:x + 2] = (*GLASS_DARK, 255)
    data[0, y1 - 1, (x0 + x1) // 2 - 2:(x0 + x1) // 2 + 2] = (*GLASS_DARK, 255)
    for ty in range(y0, y1, TOOTH):
        for r in range(min(TOOTH, y1 - ty)):
            y = ty + r
            top = HALL_WALL + min(r, TOOTH - 2)            # climbs, then the glazed front
            data[HALL_WALL:top + 1, y, x0:x1] = (*wall, 255)
            data[top, y, x0:x1] = (*(ridge if r >= TOOTH - 2 else roof), 255)
            if r == TOOTH - 1:                               # the glazing faces the viewer
                data[HALL_WALL:top, y, x0 + 1:x1 - 1] = (*GLASS, 255)
                data[HALL_WALL, y, x0 + 1:x1 - 1] = (*GLASS_DARK, 255)
    sx0, sy0, sx1, sy1 = STACK
    data[:STACK_TOP, sy0:sy1, sx0:sx1] = (*BRICK, 255)
    data[:STACK_TOP, sy1 - 1, sx0 + 1:sx1:2] = (*BRICK_DARK, 255)
    data[STACK_TOP - 5:STACK_TOP - 3, sy0:sy1, sx0:sx1] = (*STACK_BAND, 255)
    data[STACK_TOP - 1, sy0 + 1:sy1 - 1, sx0 + 1:sx1 - 1] = (*pal.OUTLINE, 255)
    cx, cy = (sx0 + sx1 - 1) / 2, (sy0 + sy1 - 1) / 2
    yy, xx = np.mgrid[0:h, 0:w]
    for dx, up, radius in SMOKE_PUFFS:
        k = STACK_TOP + up
        data[k][(xx - cx - dx) ** 2 + (yy - cy) ** 2 <= radius ** 2] = (*SMOKE[1], 255)
        data[k + 1][(xx - cx - dx + 0.5) ** 2 + (yy - cy + 0.5) ** 2 <= (radius - 0.7) ** 2] = (*SMOKE[0], 255)
    slices = [Image.fromarray(data[k], "RGBA") for k in range(n)]
    return Model(f"factory-{color.value}", slices)


def warehouse_recolor() -> dict:
    grey = (198, 204, 212)
    mapping = {c: pal.shaded(grey, min(1.1, pal.hsv(c)[2] / pal.hsv((158, 45, 40))[2])) for c in ROOF_RED}
    mapping.update({c: pal.shaded((132, 138, 148), pal.hsv(c)[2] / pal.hsv((138, 74, 50))[2]) for c in WALL_BRICK})
    return mapping


# --- the ship -------------------------------------------------------------------------------------

SHIP_LIFT = 0.25
SHIP_DECK = 13          # the deck slice (above the 13 hull slices)
SHIP_TOP = 41           # the bridge and funnel end here (every other slice above the deck: a lower bridge)
SHIP_PX = 1.5           # ship units (SURFACE_SIZES) per model pixel
SHIP_STERN = 0.035      # where the hull begins along the ship's frame (u)
DECK_GREY = (99, 113, 120)
DECK_DARK = (78, 88, 96)
HATCH = (66, 76, 86)          # hatch covers: dark steel, the same on every ship
HATCH_RIB = (60, 69, 79)
HATCH_DARK = (38, 43, 50)
FOAM = {(255, 255, 255), (178, 183, 184)}


@dataclass(frozen=True)
class ShipFrame:
    """Where the ship's frame (the scene's 0..1 u along the hull, v across) lies in the model."""
    x_mid: float     # the model column of v = 0.5
    y_stern: float   # the model row of u = 0

    def model(self, u: float, v: float) -> tuple[float, float]:
        return self.x_mid - (v - 0.5) * SHIP_H / SHIP_PX, self.y_stern + u * SHIP_W / SHIP_PX


@lru_cache(maxsize=None)
def ship_model(pack: Pack) -> tuple[Model, ShipFrame]:
    """The container ship emptied: its hull up to the deck, a flat deck with five hatch bays on
    the scene's HOLD_SECTIONS, and its bridge and funnel moved aft of the first bay."""
    source = pack.ship("container_ship", "blue")
    hull_rows = (12, 203)       # the hull's rows in the pack's slices (stern at the top)
    bridge = (28, 53)           # the bridge block
    holds_px = (HOLD_EDGES[-1] - HOLD_EDGES[0]) * SHIP_W / SHIP_PX
    stern_px = HOLD_EDGES[0] * SHIP_W / SHIP_PX - SHIP_STERN * SHIP_W / SHIP_PX
    # Rows: the stern up to the bridge's end, squeezed to fit before the first bay; the mid-body
    # repeated to the holds' length; the bow as it is.
    aft = list(range(hull_rows[0], bridge[1]))
    drop = len(aft) - round(stern_px)
    if drop > 0:  # drop rows from the plain stern before the bridge
        cut = set(range(bridge[0] - drop, bridge[0]))
        aft = [r for r in aft if r not in cut]
    mid = [100] * round(holds_px)
    bow = list(range(178, hull_rows[1]))
    rows = aft + mid + bow
    top = 6
    rows = [0] * top + rows + [0] * 4  # row 0 is empty: margins
    layers = source.slices[:SHIP_DECK + 1] + source.slices[SHIP_DECK + 1:SHIP_TOP:2]
    model = remap_rows(Model("ship", layers), rows)
    w, h = model.size
    frame = ShipFrame(x_mid=w / 2, y_stern=top - SHIP_STERN * SHIP_W / SHIP_PX)
    slices = list(model.slices)
    bridge_rows = [k for k, r in enumerate(rows) if k < top + len(aft) and bridge[0] <= r < bridge[1]]

    def no_foam(data: np.ndarray) -> None:
        for color in FOAM:
            data[np.all(data[..., :3] == color, axis=-1)] = 0

    slices[0] = edit(slices[0], no_foam)
    # Above the hull keep only the bridge block: the pack's deck cargo goes.
    keep = np.zeros((h, w), bool)
    keep[list(bridge_rows)] = True
    for k in range(SHIP_DECK, len(slices)):
        slices[k] = edit(slices[k], lambda d: d.__setitem__(~keep, 0))
    # The deck: the hull's top outline, rimmed, plated grey, with five hatch bays.
    hull = np.array(slices[SHIP_DECK - 1])[..., 3] > 0
    def eroded(mask: np.ndarray) -> np.ndarray:
        out = mask.copy()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            out &= np.roll(mask, (dy, dx), axis=(0, 1))
        return out

    rim = eroded(hull)
    rail = eroded(rim)
    inner = eroded(rail)
    deck = np.zeros((h, w, 4), np.uint8)
    # The bulwark: three pixels of hull colour round the deck (the owner's colour once recoloured).
    deck[hull] = (*pal.shaded(pal.PACK_HULL_BASE, 1.45), 255)
    deck[rim] = (*pal.shaded(pal.PACK_HULL_BASE, 1.15), 255)
    deck[rail] = (*pal.PACK_HULL_BASE, 255)
    deck[inner] = (*DECK_GREY, 255)
    for y in range(h):
        if y % 6 == 0:
            deck[y][inner[y]] = (*DECK_DARK, 255)
    # Five hatch bays on HOLD_SECTIONS, in neutral dark steel (never the owner's colour, so any
    # container colour stands out on them), with a strip of deck between neighbours.
    last = 0
    for rect in HOLD_SECTIONS:
        x0, y0 = frame.model(rect.x0, rect.y1)
        x1, y1 = frame.model(rect.x1, rect.y0)
        xa, xb = max(int(round(x0)), 0), min(int(round(x1)), w)
        ya, yb = int(round(y0)) + 1, int(round(y1)) - 1
        last = yb
        region = np.zeros((h, w), bool)
        region[ya:yb, xa:xb] = True
        region &= inner
        deck[region] = (*HATCH_DARK, 255)
        cover = np.zeros((h, w), bool)
        cover[ya + 1:yb - 1, :] = True
        cover &= eroded(region)
        deck[cover] = (*HATCH, 255)
        for x in range(xa + 2, xb - 1, 3):
            rib = cover[:, x]
            deck[rib, x] = (*HATCH_RIB, 255)
    # The forecastle, ahead of the bays, is plated in the hull colour.
    bow = np.zeros((h, w), bool)
    bow[last + 3:, :] = True
    deck[bow & inner] = (*pal.shaded(pal.PACK_HULL_BASE, 0.9), 255)
    deck_image = Image.fromarray(deck, "RGBA")
    # The bridge stands on the deck: the deck goes under it.
    above = slices[SHIP_DECK]
    slices[SHIP_DECK] = Image.alpha_composite(deck_image, above)
    return Model("ship", slices, (frame.x_mid, frame.y_stern + 0.5 * SHIP_W / SHIP_PX)), frame


def ship_recolor(pack: Pack, player: PlayerColor) -> dict:
    model, _ = ship_model(pack)
    colors = pal.colors_of(model.slices)
    return pal.hull_map(colors, player)


# --- fitting into the scene's boxes -----------------------------------------------------------------

@dataclass(frozen=True)
class Recipe:
    """How one asset is made: the model and its colours, the lift, and the fitting."""
    build: Callable[[Pack], Model]
    recolor: Callable[[Pack], Recolor]
    lift: float
    fit: str = "fit"           # "fit" (one size at every angle), "each" (each angle fills its box), "frame"
    angle: float = 0.0          # the model's own turn before the request's angle
    supersample: int = 1
    tall: float = 1.0           # the image may be this much longer than the box (along the box's height)
    upright: bool = False       # drawn the same on every seat (fitted to the turned box), like a sign


@lru_cache(maxsize=None)
def _shot(pack: Pack, name: str, angle: float, colored: bool = True) -> Rendered:
    """A recipe's model rendered at an angle (cached: every display scale reuses it)."""
    recipe = RECIPES[name]
    model = recipe.build(pack)
    turn = angle - 90 if recipe.fit == "frame" else recipe.angle + (0 if recipe.upright else angle)
    return render(model, turn, recipe.lift, recipe.recolor(pack) if colored else None, scale=recipe.supersample)


@lru_cache(maxsize=None)
def _extent(pack: Pack, name: str, extra: int) -> tuple[int, int]:
    """The visible width and height of a recipe's model lying along its box (0) or across (90)."""
    shot = _shot(pack, name, extra, colored=False)
    vb = visible_box(shot.image) or (0, 0, *shot.image.size)
    k = RECIPES[name].supersample
    return (vb[2] - vb[0]) / k, (vb[3] - vb[1]) / k


def _fit_factor(pack: Pack, name: str, w_px: int, h_px: int, angle: int) -> float:
    """Output pixels per model pixel for a w x h box (unturned): with "fit", the same at every
    angle where the model fits its four quarter turns, smaller only where a turn needs it; with
    "each", the most that fits this angle's box (a factory's stack rises up the screen, which is
    the box's short side on a seat turned a quarter)."""
    factors = []
    for extra in ((0, 90, 180, 270) if RECIPES[name].fit == "fit" else (angle,) if angle % 90 == 0 else ()):
        bw, bh = (w_px, h_px) if extra % 180 == 0 else (h_px, w_px)
        vw, vh = _extent(pack, name, extra % 360)
        factors.append(min((bw - 2) / vw, (bh - 2) / vh))
    if angle % 90:
        tw, th = turned_size(w_px, h_px, angle)
        vw, vh = _extent(pack, name, angle)
        factors.append(min((math.floor(tw) - 2) / vw, (math.floor(th) - 2) / vh))
    return max(0.05, min(factors))


def piece_image(pack: Pack, name: str, w: int, h: int, angle: int, scale: float) -> Image.Image:
    """The asset for request (w, h, angle) at a display scale: on a canvas of the turned box,
    centred where the scene centres the sprite."""
    recipe = RECIPES[name]
    h = round(h * recipe.tall)
    canvas = box_px(w, h, scale, angle)
    bw, bh = max(1, round(w * scale)), max(1, round(h * scale))
    shot = _shot(pack, name, angle)
    if recipe.fit == "frame":
        return _framed(shot, recipe, scale, canvas)
    factor = _fit_factor(pack, name, bw, bh, angle)
    vb = visible_box(shot.image) or (0, 0, *shot.image.size)
    crop = shot.image.crop(vb)
    size = (max(1, round(crop.width * factor / recipe.supersample)),
            max(1, round(crop.height * factor / recipe.supersample)))
    small = outlined(sharp_scale(crop, size), pal.OUTLINE)
    return placed(small, canvas, (small.width / 2, small.height / 2))


def _framed(shot: Rendered, recipe: Recipe, scale: float, canvas: tuple[int, int]) -> Image.Image:
    """The ship: its frame's centre (the deck's centre, u = v = 0.5) on the canvas centre."""
    k = recipe.supersample
    centre = shot.point(shot.anchor, SHIP_DECK)
    factor = scale * SHIP_SCALE * SHIP_PX / k          # output pixels per rendered pixel
    size = (max(1, round(shot.image.width * factor)), max(1, round(shot.image.height * factor)))
    small = sharp_scale(shot.image, size)
    at = (centre[0] * size[0] / shot.image.width, centre[1] * size[1] / shot.image.height)
    small = outlined(small, pal.OUTLINE)
    return placed(small, canvas, (at[0] + 1, at[1] + 1))


# --- flat tokens (drawn, in the pack's palette and outline) ------------------------------------------

def auction_token(size: tuple[int, int]) -> Image.Image:
    """A brass auction token with a gavel, drawn at its final size."""
    w, h = size
    image = Image.new("RGBA", size)
    draw = ImageDraw.Draw(image)
    d = min(w, h) - 1
    draw.ellipse((0, 0, d, d), fill=(*pal.OUTLINE, 255))
    draw.ellipse((1, 1, d - 1, d - 1), fill=(138, 86, 30, 255))
    draw.ellipse((2, 2, d - 2, d - 3), fill=(214, 152, 52, 255))
    draw.arc((4, 3, d - 4, d - 5), 200, 290, fill=(250, 214, 120, 255), width=max(1, d // 14))
    k = d / 20
    dark = (*pal.OUTLINE, 255)
    draw.line([(10 * k, 9 * k), (15.5 * k, 14.5 * k)], fill=dark, width=max(2, round(2 * k)))           # handle
    draw.polygon([(5 * k, 7 * k), (10 * k, 3.5 * k), (13 * k, 7.5 * k), (8 * k, 11 * k)], fill=(96, 56, 26, 255),
                 outline=dark)                                                                            # head
    return image


def bid_marker(size: tuple[int, int]) -> Image.Image:
    """A sealed bid: a folded slip with a red wax seal."""
    w, h = size
    image = Image.new("RGBA", size)
    draw = ImageDraw.Draw(image)
    top, bottom = round(h * 0.18), round(h * 0.82)
    draw.rectangle((0, top, w - 1, bottom), fill=(238, 228, 200, 255), outline=(*pal.OUTLINE, 255))
    draw.line([(1, top + 1), (w / 2, (top + bottom) / 2), (w - 2, top + 1)], fill=(150, 132, 100, 255),
              width=max(1, w // 14))
    r = max(2, w // 6)
    cx, cy = w / 2, (top + bottom) / 2 + 1
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(190, 40, 40, 255), outline=(110, 20, 24, 255))
    return image


FLAT_TOKENS: dict[str, Callable[[tuple[int, int]], Image.Image]] = {
    "auction-token": auction_token,
    "bid-marker": bid_marker,
}


def flat_image(pack: Pack, name: str, w: int, h: int, scale: float) -> Image.Image:
    """Tokens are drawn straight at their final size, in the pack's palette and outline."""
    return FLAT_TOKENS[name](box_px(w, h, scale, 0))


# --- the recipe table -----------------------------------------------------------------------------

RECIPES: dict[str, Recipe] = {}
for _color in COLORS:
    RECIPES[f"container-{_color.value}"] = Recipe(container_model, lambda pack, c=_color: container_recolor(c),
                                                 CONTAINER_LIFT)
    RECIPES[f"factory-{_color.value}"] = Recipe(lambda pack, c=_color: factory_model(c), lambda pack: None,
                                               FACTORY_LIFT, "each", tall=FACTORY_TALL, upright=True)
RECIPES["warehouse"] = Recipe(warehouse_model, lambda pack: warehouse_recolor(), BUILDING_LIFT)
for _player in PLAYER_COLORS:
    RECIPES[f"ship-{_player.value}"] = Recipe(lambda pack: ship_model(pack)[0],
                                              lambda pack, p=_player: ship_recolor(pack, p), SHIP_LIFT, "frame",
                                              supersample=2)


def asset_image(pack: Pack, name: str, w: int, h: int, angle: int, scale: float) -> Image.Image:
    if name in FLAT_TOKENS:
        return flat_image(pack, name, w, h, scale)
    return piece_image(pack, name, w, h, angle, scale)
