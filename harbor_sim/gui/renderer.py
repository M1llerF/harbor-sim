"""Draws a scene layout on a tk Canvas with the prepared images of a skin, plus target highlights.

Table units become screen pixels at `scale`, one of the prepared asset scales (the largest
that fits the canvas), and the table is centred in the canvas (`origin`); the sea fills the
rest: the skin's flat colour, or its sea tile repeated over the whole canvas as one image item.
Turned sprites use the image prepared at their angle; text stays upright. Every sprite's canvas
items are kept, by sprite index, for the drag controller and the animator."""

from __future__ import annotations

import base64
import math
import tkinter as tk
from pathlib import Path
from typing import Iterable, Optional, Sequence

from ..interact.pieces import PIECE_KINDS
from .assets_index import ASSETS_DIR, SCALES, asset_file, best_scale
from .scene import SEATINGS, Point, Quad, Sprite
from .skins import PHOTO, Skin

SEA = PHOTO.sea
SEA_DARK = "#214d74"
HIGHLIGHT = "#ffd23f"
FAMILY = "Segoe UI"
STYLES = {  # text colour, plate fill, frame outline
    "plate": ("#ffffff", "#1d2a38", ""),
    "active": ("#1d2a38", HIGHLIGHT, HIGHLIGHT),
    "caption": ("#d9e8f5", "", "#8fb3d6"),
    "price": ("#ffffff", "#c8641e", ""),   # a board's lot price (skins that do not print them)
    "cost": ("#f6f0de", "#565e6e", ""),    # a build track's cost, on its cell's own slate
    "ink": ("#1d2030", "", ""),            # storage numbers, painted beside a track
    "": ("#ffffff", "", ""),
}


class ImageBank:
    """PhotoImages of the prepared assets at one display scale, loaded once each. `shared` names
    assets read from another folder (a skin's shared images)."""

    def __init__(self, master: tk.Misc, root: Path = ASSETS_DIR, scale: float = SCALES[-1],
                 shared: Optional[dict[str, Path]] = None):
        self.master = master
        self.root = root
        self.shared = shared or {}
        self.scale = scale
        self.cache: dict[tuple, Optional[tk.PhotoImage]] = {}
        self.missing: set[tuple] = set()

    def set_scale(self, scale: float) -> None:
        if scale != self.scale:
            self.scale = scale
            self.cache.clear()

    def get(self, asset: str, w: int, h: int, angle: int = 0) -> Optional[tk.PhotoImage]:
        key = (asset, w, h, angle)
        if key not in self.cache:
            path = asset_file(self.shared.get(asset, self.root), self.scale, asset, w, h, angle)
            if path.is_file():
                # Read in Python rather than through Tcl's file channels, which can fail without
                # a message when the process's standard streams are redirected (pytest, pythonw).
                data = base64.b64encode(path.read_bytes())
                self.cache[key] = tk.PhotoImage(master=self.master, data=data, format="png")
            else:
                self.cache[key] = None
                self.missing.add(key)
        return self.cache[key]


class Renderer:
    def __init__(self, canvas: tk.Canvas, images: Optional[ImageBank] = None, skin: Skin = PHOTO):
        self.canvas = canvas
        self.skin = skin
        self.images = images or ImageBank(canvas, skin.folder,
                                          shared={name: skin.root(name) for name in skin.shared})
        self.sprites: list[Sprite] = []
        self.items: list[list[int]] = []
        self.table_size: tuple[int, int] = SEATINGS[4].size
        self.origin: tuple[float, float] = (0.0, 0.0)  # canvas pixels of the table's top-left corner
        self.extent: tuple[int, int] = (1, 1)         # the scroll region (canvas pixels) the sea covers
        self._sea: Optional[tk.PhotoImage] = None
        self._sea_key: Optional[tuple] = None
        canvas.configure(background=skin.sea)

    @property
    def scale(self) -> float:
        return self.images.scale

    def fit(self, width: int, height: int) -> bool:
        """Picks the display scale for a canvas of this size and centres the table in it; True
        if the drawing must change."""
        table_w, table_h = self.table_size
        scale = best_scale(min(width / table_w, height / table_h))
        origin = (max(0.0, (width - table_w * scale) / 2) // 1, max(0.0, (height - table_h * scale) / 2) // 1)
        changed = scale != self.images.scale or origin != self.origin
        self.images.set_scale(scale)
        self.origin = origin
        self.extent = (math.ceil(max(width, table_w * scale)), math.ceil(max(height, table_h * scale)))
        self.canvas.configure(scrollregion=(0, 0, *self.extent))
        return changed

    def overflows(self, width: int, height: int) -> bool:
        """Whether the table is larger than a canvas of this size (scrollbars are needed)."""
        return self.table_size[0] * self.scale > width + 1 or self.table_size[1] * self.scale > height + 1

    def set_table(self, size: tuple[int, int]) -> None:
        self.table_size = size

    def to_table(self, canvas_x: float, canvas_y: float) -> tuple[float, float]:
        return (canvas_x - self.origin[0]) / self.scale, (canvas_y - self.origin[1]) / self.scale

    def to_canvas(self, x: float, y: float) -> tuple[float, float]:
        return x * self.scale + self.origin[0], y * self.scale + self.origin[1]

    def font(self, size: float, bold: bool = True) -> tuple:
        pixels = -max(8, round(size * self.scale))
        return (FAMILY, pixels, "bold") if bold else (FAMILY, pixels)

    def draw(self, sprites: Sequence[Sprite]) -> None:
        self.canvas.delete("all")
        self._draw_sea()
        self.sprites = list(sprites)
        self.items = [[] for _ in self.sprites]
        for index in sorted(range(len(self.sprites)), key=lambda k: self.sprites[k].layer):
            self.items[index] = self.draw_sprite(self.sprites[index])

    def _draw_sea(self) -> None:
        """The skin's sea tile repeated over the canvas: one image, rebuilt only when the scale or
        the canvas size changes (Tk's photo copy tiles it)."""
        if self.skin.sea_tile is None:
            return
        name, side = self.skin.sea_tile
        key = (self.scale, self.extent)
        if key != self._sea_key:
            tile = self.images.get(name, side, side)
            if tile is None:
                self._sea, self._sea_key = None, key
                return
            sea = tk.PhotoImage(master=self.canvas, width=self.extent[0], height=self.extent[1])
            sea.tk.call(sea, "copy", tile, "-to", 0, 0, *self.extent)
            self._sea, self._sea_key = sea, key
        if self._sea is not None:
            self.canvas.create_image(0, 0, image=self._sea, anchor="nw", tags=("sea",))

    def draw_sprite(self, sprite: Sprite) -> list[int]:
        if sprite.frame:
            return self._frame(sprite)
        if sprite.asset:
            return self._image(sprite)
        return self._text(sprite)

    def _image(self, sprite: Sprite) -> list[int]:
        x, y = self.to_canvas(sprite.x, sprite.y)
        image = self.images.get(*sprite.image_key)
        if image is None:  # a missing asset still shows where the piece is
            return [self.canvas.create_polygon(*self._points(sprite.quad), fill="#999", outline="#333")]
        return [self.canvas.create_image(x, y, image=image)]

    def image_for(self, sprite: Sprite, angle: int) -> Optional[tk.PhotoImage]:
        return self.images.get(sprite.asset, sprite.w, sprite.h, angle)

    def _points(self, quad: Quad) -> list[float]:
        return [v for x, y in quad.points for v in self.to_canvas(x, y)]

    def _text(self, sprite: Sprite) -> list[int]:
        fg, fill, _ = STYLES.get(sprite.style, STYLES[""])
        x, y = self.to_canvas(sprite.x, sprite.y)
        text = self.canvas.create_text(x, y, text=sprite.text, fill=fg, font=self.font(sprite.font),
                                       justify="center")
        if not fill:
            return [text]
        x0, y0, x1, y1 = self.canvas.bbox(text)
        pad = max(2, round(3 * self.scale))
        plate = self.canvas.create_rectangle(x0 - pad, y0 - pad, x1 + pad, y1 + pad, fill=fill, outline="")
        self.canvas.tag_lower(plate, text)
        return [plate, text]

    def _frame(self, sprite: Sprite) -> list[int]:
        fg, _, outline = STYLES.get(sprite.style, STYLES["caption"])
        r = sprite.rect
        x0, y0 = self.to_canvas(r.x0, r.y0)
        width = max(2, round(4 * self.scale)) if sprite.style == "active" else 1
        items = [self.canvas.create_polygon(*self._points(sprite.quad), fill="", outline=outline, width=width,
                                            dash=() if sprite.style == "active" else (4, 3))]
        if sprite.text:
            items.append(self.canvas.create_text(x0 + 4, y0 + 2, text=sprite.text, anchor="nw", fill=fg,
                                                 font=self.font(sprite.font * 0.85, bold=False)))
        return items

    def highlight(self, quads: Iterable[Quad], tag: str = "highlight", dash: tuple = ()) -> None:
        """Outlines places in yellow: a drag's targets ("highlight"), or the running flow's places
        ("flow", dashed, kept until the next drawing)."""
        self.clear_highlight(tag)
        width = max(2, round((4 if not dash else 3) * self.scale))
        for quad in quads:
            self.canvas.create_polygon(*self._points(quad), fill="", outline=HIGHLIGHT, width=width, dash=dash,
                                       tags=(tag,))

    def clear_highlight(self, tag: str = "highlight") -> None:
        self.canvas.delete(tag)

    def tooltip(self, x: float, y: float, text: str) -> None:
        """A small note at a table point (hover help on the card); empty text removes it."""
        self.canvas.delete("tooltip")
        if not text:
            return
        cx, cy = self.to_canvas(x, y)
        item = self.canvas.create_text(cx + 14, cy + 16, text=text, anchor="nw", fill="#1d2a38",
                                       font=self.font(15, bold=False), width=max(160, 330 * self.scale),
                                       tags=("tooltip",))
        x0, y0, x1, y1 = self.canvas.bbox(item)
        right = float(self.canvas.cget("scrollregion").split()[2] or 0) if self.canvas.cget("scrollregion") else 0
        if right and x1 + 6 > right:  # keep it inside the window
            self.canvas.move(item, right - x1 - 6, 0)
            x0, y0, x1, y1 = self.canvas.bbox(item)
        plate = self.canvas.create_rectangle(x0 - 5, y0 - 3, x1 + 5, y1 + 3, fill="#fff8d6", outline="#1d2a38",
                                             tags=("tooltip",))
        self.canvas.tag_lower(plate, item)

    def sprite_at(self, x: float, y: float) -> Optional[int]:
        """Index of the topmost piece under the point that a player can pick up."""
        hits = [k for k, sprite in enumerate(self.sprites)
                if sprite.token is not None and sprite.zone is not None
                and PIECE_KINDS[sprite.token.piece].draggable and sprite.quad.contains(x, y)]
        return max(hits, key=lambda k: (self.sprites[k].layer, k), default=None)
