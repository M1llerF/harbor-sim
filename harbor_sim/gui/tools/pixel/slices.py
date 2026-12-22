"""The pack's voxel-slice models, read straight from its zips, and the one renderer for them.

A model is a stack of same-size RGBA slices, bottom first, and an anchor (the ground centre, in
slice pixels). `render(model, angle, lift, recolor)` turns every slice by any angle about the
anchor (nearest neighbour, so pixels stay pixels), then stacks them, each slice `lift` pixels
higher up the screen than the one below. The lift always points up the screen whatever the angle,
so fake height and light agree on every rotated seat. Ships at the 24 headings, props on the
boards at each quarter turn, and the pieces all come from this one function.

Images are sized for the screen by `sharp_scale`: enlarged with nearest neighbour to the next
whole multiple at or above the target, then reduced to the exact size by area averaging, so
fractional display scales stay crisp and whole-number ones are pixel-perfect."""

from __future__ import annotations

import io
import json
import math
import zipfile
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence, Union

import numpy as np
from PIL import Image

RGB = tuple[int, int, int]
Recolor = Union[Mapping[RGB, RGB], Callable[[Image.Image], Image.Image], None]


class Pack:
    """The pack's zips: every member by its path inside the zip ("props/bollard_slices.png")."""

    def __init__(self, folder: Path):
        zips = sorted(Path(folder).glob("*.zip"))
        if not zips:
            raise SystemExit(f"no zips in {folder}: pass --pack <folder with the PixelHarbor zips>")
        self.archives = [zipfile.ZipFile(path) for path in zips]
        self.members: dict[str, zipfile.ZipFile] = {}
        for archive in self.archives:
            for name in archive.namelist():
                if not name.endswith("/") and "__MACOSX" not in name:
                    self.members[name] = archive
        self._images: dict[str, Image.Image] = {}

    @cached_property
    def manifest(self) -> dict:
        return json.loads(self.read("manifest.json"))

    def read(self, path: str) -> bytes:
        if path not in self.members:
            raise KeyError(f"{path} is not in the pack")
        return self.members[path].read(path)

    def image(self, path: str) -> Image.Image:
        if path not in self._images:
            self._images[path] = Image.open(io.BytesIO(self.read(path))).convert("RGBA")
        return self._images[path]

    def tile(self, name: str, frame: int = 0, row: int = 0) -> Image.Image:
        """One 32x32 tile: `frame` along the sheet, `row` down it (the shore autotile's mask)."""
        size = self.manifest["tile_size"]
        sheet = self.image(f"tiles/{name}.png")
        return sheet.crop((frame * size, row * size, frame * size + size, row * size + size))

    def fx(self, name: str, frame: int = 0) -> Image.Image:
        w, h = self.manifest["fx"][name]["cell"]
        return self.image(f"fx/{name}.png").crop((frame * w, 0, frame * w + w, h))

    def prop(self, name: str) -> "Model":
        """A prop's slices: one row, slice width = sheet width / count."""
        count = self.manifest["props"][name]["slices"]
        sheet = self.image(f"props/{name}_slices.png")
        width = sheet.width // count
        slices = [sheet.crop((k * width, 0, k * width + width, sheet.height)) for k in range(count)]
        return Model(name, slices)

    def ship(self, name: str, color: str) -> "Model":
        """A ship's slices in one hull colour (possibly split over several sheets)."""
        entry = self.manifest["ships"][name]["files"][color]
        slices: list[Image.Image] = []
        for part in entry["slices"]:
            sheet = self.image(f"ships/{name}/{color}/{part['file']}")
            w, h = part["slice_size"]
            per_row = sheet.width // w
            for k in range(part["count"]):
                x, y = (k % per_row) * w, (k // per_row) * h
                slices.append(sheet.crop((x, y, x + w, y + h)))
        return Model(f"{name}-{color}", slices)


@dataclass
class Model:
    """A voxel model: slices bottom first, all one size, and its anchor (ground centre)."""
    name: str
    slices: list[Image.Image]
    anchor: Optional[tuple[float, float]] = None

    def __post_init__(self) -> None:
        if self.anchor is None:
            w, h = self.size
            self.anchor = (w / 2, h / 2)

    @property
    def size(self) -> tuple[int, int]:
        return self.slices[0].size

    def footprint(self) -> tuple[int, int, int, int]:
        """The bbox of all slices together, in slice pixels."""
        boxes = [s.getchannel("A").getbbox() for s in self.slices]
        boxes = [b for b in boxes if b]
        return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                max(b[3] for b in boxes))

    def cropped(self, box: tuple[int, int, int, int]) -> "Model":
        x0, y0 = box[0], box[1]
        ax, ay = self.anchor
        return Model(self.name, [s.crop(box) for s in self.slices], (ax - x0, ay - y0))

    def transposed(self, method: Image.Transpose) -> "Model":
        """Every slice turned by an exact quarter turn or mirror; the anchor goes to the centre."""
        return Model(self.name, [s.transpose(method) for s in self.slices])


@dataclass
class Rendered:
    """A rendered model and how to find its points: `point(p, k)` is where the model point p
    (slice pixels) on slice k lands in `image`."""
    image: Image.Image
    angle: float
    lift: float
    pivot: tuple[float, float]       # the anchor on the ground (slice 0), in image pixels
    anchor: tuple[float, float] = field(default=(0.0, 0.0))
    scale: int = 1

    def point(self, p: tuple[float, float], k: int = 0) -> tuple[float, float]:
        dx, dy = (p[0] - self.anchor[0]) * self.scale, (p[1] - self.anchor[1]) * self.scale
        c, s = math.cos(math.radians(self.angle)), math.sin(math.radians(self.angle))
        x, y = dx * c - dy * s, dx * s + dy * c
        return self.pivot[0] + x, self.pivot[1] + y - int(k * self.lift) * self.scale


def recolored(image: Image.Image, recolor: Recolor) -> Image.Image:
    if recolor is None:
        return image
    if callable(recolor):
        return recolor(image)
    data = np.array(image)
    out = data.copy()
    rgb = data[..., :3]
    for src, dst in recolor.items():
        hit = np.all(rgb == np.array(src, dtype=np.uint8), axis=-1)
        out[hit, :3] = dst
    return Image.fromarray(out, "RGBA")


def render(model: Model, angle_deg: float = 0.0, lift: float = 0.5, recolor: Recolor = None,
           upto: Optional[int] = None, scale: int = 1, shade: Optional[Callable[[int, int], float]] = None) -> Rendered:
    """The model turned `angle_deg` clockwise about its anchor, its slices (up to `upto`) stacked
    `lift` pixels apart up the screen, and cropped. `scale` enlarges every slice first (nearest),
    for smoother turns of models that are reduced afterwards. `shade(k, n)` darkens slice k of n
    (walls), 1.0 leaves it."""
    slices = model.slices[:upto] if upto is not None else model.slices
    n = len(slices)
    w, h = model.size
    ax, ay = model.anchor
    reach = max(math.hypot(x - ax, y - ay) for x in (0, w) for y in (0, h)) * scale
    side = 2 * math.ceil(reach) + 4
    centre = side / 2
    rise = int((n - 1) * lift) * scale
    canvas = Image.new("RGBA", (side, side + rise))
    for k, piece in enumerate(slices):
        if piece.getchannel("A").getbbox() is None:
            continue
        piece = recolored(piece, recolor)
        if shade is not None:
            factor = shade(k, n)
            if factor != 1.0:
                arr = np.array(piece).astype(np.float32)
                arr[..., :3] = np.clip(arr[..., :3] * factor, 0, 255)
                piece = Image.fromarray(arr.astype(np.uint8), "RGBA")
        if scale != 1:
            piece = piece.resize((w * scale, h * scale), Image.Resampling.NEAREST)
        square = Image.new("RGBA", (side, side))
        square.paste(piece, (round(centre - ax * scale), round(centre - ay * scale)))
        if angle_deg % 360:
            square = square.rotate(-angle_deg, resample=Image.Resampling.NEAREST, center=(centre, centre))
        canvas.alpha_composite(square, (0, rise - int(k * lift) * scale))
    box = canvas.getchannel("A").getbbox() or (0, 0, 1, 1)
    image = canvas.crop(box)
    pivot = (centre - box[0] + (ax * scale - round(ax * scale)), rise + centre - box[1] + (ay * scale - round(ay * scale)))
    return Rendered(image, angle_deg, lift, pivot, (ax, ay), scale)


# --- screen-size helpers -------------------------------------------------------------------------

def premultiplied_resize(image: Image.Image, size: tuple[int, int], resample) -> Image.Image:
    return image.convert("RGBa").resize(size, resample).convert("RGBA")


def sharp_scale(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Nearest-neighbour up to the next whole multiple at or above `size`, then area-average
    down to exactly `size`. A whole-number ratio is pixel-perfect."""
    tw, th = max(1, size[0]), max(1, size[1])
    w, h = image.size
    if (tw, th) == (w, h):
        return image.copy()
    k = max(1, math.ceil(max(tw / w, th / h) - 1e-9))
    big = image.resize((w * k, h * k), Image.Resampling.NEAREST) if k > 1 else image
    if big.size == (tw, th):
        return big
    return premultiplied_resize(big, (tw, th), Image.Resampling.BOX)


def outlined(image: Image.Image, color: RGB, threshold: int = 96, diagonal: bool = False) -> Image.Image:
    """A 1-pixel outline of `color` around the visible pixels (alpha >= threshold), on a canvas
    one pixel larger on every side."""
    w, h = image.size
    canvas = Image.new("RGBA", (w + 2, h + 2))
    canvas.alpha_composite(image, (1, 1))
    data = np.array(canvas)
    solid = data[..., 3] >= threshold
    grown = solid.copy()
    grown[1:, :] |= solid[:-1, :]
    grown[:-1, :] |= solid[1:, :]
    grown[:, 1:] |= solid[:, :-1]
    grown[:, :-1] |= solid[:, 1:]
    if diagonal:
        grown[1:, 1:] |= solid[:-1, :-1]
        grown[:-1, :-1] |= solid[1:, 1:]
        grown[1:, :-1] |= solid[:-1, 1:]
        grown[:-1, 1:] |= solid[1:, :-1]
    ring = grown & (data[..., 3] < 255)
    # The outline goes under any soft edge: blend the edge over it.
    edge_alpha = data[..., 3:4].astype(np.float32) / 255
    blended = data[..., :3].astype(np.float32) * edge_alpha + np.array(color, np.float32) * (1 - edge_alpha)
    out = data.copy()
    out[ring, :3] = blended[ring].astype(np.uint8)
    out[ring, 3] = 255
    return Image.fromarray(out, "RGBA")


def visible_box(image: Image.Image, threshold: int = 24) -> Optional[tuple[int, int, int, int]]:
    alpha = np.array(image.getchannel("A"))
    ys, xs = np.nonzero(alpha >= threshold)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def paste(canvas: Image.Image, image: Image.Image, at: tuple[int, int]) -> None:
    """Alpha-composites `image` with its top-left corner at `at`, clipped to the canvas."""
    x, y = at
    x0, y0 = max(0, -x), max(0, -y)
    x1, y1 = min(image.width, canvas.width - x), min(image.height, canvas.height - y)
    if x1 > x0 and y1 > y0:
        canvas.alpha_composite(image.crop((x0, y0, x1, y1)), (x + x0, y + y0))


def placed(image: Image.Image, size: tuple[int, int], at: tuple[float, float]) -> Image.Image:
    """`image` on a transparent canvas of `size`, with its point `at` on the canvas centre."""
    canvas = Image.new("RGBA", size)
    paste(canvas, image, (round(size[0] / 2 - at[0]), round(size[1] / 2 - at[1])))
    return canvas


def stack_slices(slices: Sequence[Image.Image]) -> Image.Image:
    """The slices flattened straight down (no lift), as a plan view."""
    out = Image.new("RGBA", slices[0].size)
    for piece in slices:
        out.alpha_composite(piece)
    return out
