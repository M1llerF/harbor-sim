"""Colours of the pixel skin: the game's container and player colours, the recolour maps that put
them on the pack's models, and the pack's outline and shade rules, measured from its sprites.

Recolouring keeps the pack's shading: every source colour of a family (the red container's
ramp, the blue hull's ramp) keeps its brightness relative to the family's base colour, on the
target's hue and saturation. The container colours are chosen to stay apart in hue and in
lightness, so they also differ for deuteranopes (checked in tests/test_pixel_assets.py)."""

from __future__ import annotations

import colorsys
from collections import Counter
from typing import Iterable

import numpy as np

from ....components import Color, PlayerColor
from .slices import RGB, Pack

# The pack's sprites have a 1-pixel outline of one near-black (measured: every edge pixel of the
# 49 props' 8-direction sheets); `measure_outline` re-reads it from the pack at build time.
OUTLINE: RGB = (20, 18, 16)

# The game's five container colours: bold and far apart, white made by recolouring.
CONTAINER_RGB: dict[Color, RGB] = {
    Color.WHITE: (236, 234, 226),
    Color.GREEN: (52, 180, 96),
    Color.RED: (186, 36, 42),
    Color.BLUE: (58, 104, 178),
    Color.YELLOW: (246, 196, 46),
}
# The player colours, for hulls, company signs and island outlines.
PLAYER_RGB: dict[PlayerColor, RGB] = {
    PlayerColor.ORANGE: (232, 120, 34),
    PlayerColor.PURPLE: (130, 78, 182),
    PlayerColor.TEAL: (28, 158, 154),
    PlayerColor.PINK: (232, 98, 158),
    PlayerColor.BLACK: (54, 56, 66),
}

# The pack's red container (props/container_red): roof (top slice), walls, base, ribs and doors.
PACK_CONTAINER = {"top": (215, 63, 48), "wall": (192, 57, 43), "base": (144, 42, 32)}
# The container ship's hull ramp (blue sheets), the family recoloured to the player colour.
PACK_HULL_BASE: RGB = (47, 95, 156)

# Ground and paint of the composed surfaces (the pack's concrete, asphalt and planks are tiles).
PAD = (102, 108, 118)         # a lot's paved pad: mid asphalt, light enough not to weigh the board down
PAD_EDGE = (236, 196, 60)     # its painted border, the harbor's safety yellow
PAD_EDGE_FACTORY = (226, 226, 218)
PAINT = (246, 240, 222)       # numerals and markings
PAINT_DARK = (28, 30, 38)
TRACK = (86, 94, 110)         # the build tracks' cells: mid slate, so dark-outlined buildings stand out
TRACK_EDGE = (186, 192, 200)
GRASS_DARK = (54, 112, 52)


def hsv(color: RGB) -> tuple[float, float, float]:
    return colorsys.rgb_to_hsv(*(c / 255 for c in color))


def from_hsv(h: float, s: float, v: float) -> RGB:
    return tuple(max(0, min(255, round(c * 255))) for c in colorsys.hsv_to_rgb(h, max(0.0, min(1.0, s)),
                                                                               max(0.0, min(1.0, v))))


def shaded(color: RGB, factor: float) -> RGB:
    """The colour's brightness times `factor`, hue kept."""
    return tuple(max(0, min(255, round(c * factor))) for c in color)


def family_map(colors: Iterable[RGB], base: RGB, target: RGB) -> dict[RGB, RGB]:
    """Each colour of a ramp mapped onto `target`'s hue: its value and saturation stay in the
    same proportion to `base`'s as they were."""
    _, bs, bv = hsv(base)
    th, ts, tv = hsv(target)
    out = {}
    for color in colors:
        _, s, v = hsv(color)
        out[tuple(color)] = from_hsv(th, ts * (s / bs if bs else 1), tv * (v / bv if bv else 1))
    return out


def container_map(color: Color) -> dict[RGB, RGB]:
    """The pack's red container ramp onto a game colour (white and yellow stay light)."""
    target = CONTAINER_RGB[color]
    ratios = {name: hsv(rgb)[2] / hsv(PACK_CONTAINER["wall"])[2] for name, rgb in PACK_CONTAINER.items()}
    out = {}
    for name, rgb in PACK_CONTAINER.items():
        factor = ratios[name]
        if color is Color.WHITE:  # white has no hue to keep: step its grey ramp
            out[rgb] = shaded(target, min(factor, 1.04))
        else:
            h, s, v = hsv(target)
            out[rgb] = from_hsv(h, s * (1.05 if factor < 1 else 0.92 if factor > 1 else 1), v * factor)
    return out


def hull_family(colors: Iterable[RGB]) -> list[RGB]:
    """The hull's blue colours among a ship's colours (hue 190-235 degrees, saturated)."""
    found = []
    for color in colors:
        h, s, v = hsv(color)
        if 0.52 <= h <= 0.66 and s >= 0.25:
            found.append(tuple(color))
    return found


def hull_map(colors: Iterable[RGB], player: PlayerColor) -> dict[RGB, RGB]:
    target = PLAYER_RGB[player]
    if player is PlayerColor.BLACK:  # a dark hull: keep the ramp's steps visible
        target = (62, 64, 76)
    return family_map(hull_family(colors), PACK_HULL_BASE, target)


def colors_of(images) -> Counter:
    """Opaque colours of some images, with counts."""
    found: Counter = Counter()
    for image in images:
        data = np.array(image)
        opaque = data[data[..., 3] > 0][:, :3]
        values, counts = np.unique(opaque.reshape(-1, 3), axis=0, return_counts=True)
        for value, count in zip(values, counts):
            found[tuple(int(c) for c in value)] += int(count)
    return found


def measure_outline(pack: Pack) -> RGB:
    """The most common colour on the edge of the props' 8-direction sprites."""
    edges: Counter = Counter()
    for name in list(pack.manifest["props"])[:12]:
        data = np.array(pack.image(f"props/{name}_8dir.png"))
        solid = data[..., 3] > 0
        inner = solid.copy()
        inner[1:, :] &= solid[:-1, :]
        inner[:-1, :] &= solid[1:, :]
        inner[:, 1:] &= solid[:, :-1]
        inner[:, :-1] &= solid[:, 1:]
        edge = solid & ~inner
        values, counts = np.unique(data[edge][:, :3], axis=0, return_counts=True)
        for value, count in zip(values, counts):
            edges[tuple(int(c) for c in value)] += int(count)
    return edges.most_common(1)[0][0] if edges else OUTLINE


def measure_shade(pack: Pack) -> dict[str, float]:
    """Brightness of the container's walls and base against its roof: how the pack shades the
    faces of a stacked model (the roof is lit, the walls and base step down)."""
    model = pack.prop("container_red")
    top = colors_of([model.slices[-3]]).most_common(1)[0][0]
    wall = colors_of(model.slices[1:-3]).most_common(1)[0][0]
    base = colors_of([model.slices[0]]).most_common(1)[0][0]
    v = lambda c: hsv(c)[2]
    return {"wall": round(v(wall) / v(top), 3), "base": round(v(base) / v(top), 3)}
