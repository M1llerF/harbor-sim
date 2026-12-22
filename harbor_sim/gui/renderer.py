"""Draws a scene layout on a tk Canvas with the prepared photos, plus target highlights.

Table units become screen pixels at `scale`, one of the prepared asset scales (the largest
that fits the canvas). Turned sprites use the image prepared at their angle; text stays
upright. Every sprite's canvas items are kept, by sprite index, for the drag controller and
the animator."""

from __future__ import annotations

import base64
import tkinter as tk
from pathlib import Path
from typing import Iterable, Optional, Sequence

from ..interact.pieces import PIECE_KINDS
from .assets_index import ASSETS_DIR, SCALES, asset_file, best_scale
from .scene import SEATINGS, Point, Quad, Sprite

SEA = "#2b5f8c"
SEA_DARK = "#214d74"
HIGHLIGHT = "#ffd23f"
FAMILY = "Segoe UI"
STYLES = {  # text colour, plate fill, frame outline
    "plate": ("#ffffff", "#1d2a38", ""),
    "active": ("#1d2a38", HIGHLIGHT, HIGHLIGHT),
    "caption": ("#d9e8f5", "", "#8fb3d6"),
    "": ("#ffffff", "", ""),
}


class ImageBank:
    """PhotoImages of the prepared assets at one display scale, loaded once each."""

    def __init__(self, master: tk.Misc, root: Path = ASSETS_DIR, scale: float = SCALES[-1]):
        self.master = master
        self.root = root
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
            path = asset_file(self.root, self.scale, asset, w, h, angle)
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
    def __init__(self, canvas: tk.Canvas, images: Optional[ImageBank] = None):
        self.canvas = canvas
        self.images = images or ImageBank(canvas)
        self.sprites: list[Sprite] = []
        self.items: list[list[int]] = []
        self.table_size: tuple[int, int] = SEATINGS[4].size
        self.banner_at: Point = (12, 10)

    @property
    def scale(self) -> float:
        return self.images.scale

    def fit(self, width: int, height: int) -> bool:
        """Picks the display scale for a canvas of this size; True if it changed."""
        table_w, table_h = self.table_size
        scale = best_scale(min(width / table_w, height / table_h))
        changed = scale != self.images.scale
        self.images.set_scale(scale)
        self.canvas.configure(scrollregion=(0, 0, table_w * scale, table_h * scale))
        return changed

    def set_table(self, size: tuple[int, int], banner_at: Point) -> None:
        self.table_size, self.banner_at = size, banner_at

    def to_table(self, canvas_x: float, canvas_y: float) -> tuple[float, float]:
        return canvas_x / self.scale, canvas_y / self.scale

    def to_canvas(self, x: float, y: float) -> tuple[float, float]:
        return x * self.scale, y * self.scale

    def font(self, size: float, bold: bool = True) -> tuple:
        pixels = -max(8, round(size * self.scale))
        return (FAMILY, pixels, "bold") if bold else (FAMILY, pixels)

    def draw(self, sprites: Sequence[Sprite], banner: str = "") -> None:
        canvas = self.canvas
        canvas.delete("all")
        s = self.scale
        canvas.create_rectangle(0, 0, self.table_size[0] * s, self.table_size[1] * s, fill=SEA, outline="")
        self.sprites = list(sprites)
        self.items = [[] for _ in self.sprites]
        for index in sorted(range(len(self.sprites)), key=lambda k: self.sprites[k].layer):
            self.items[index] = self.draw_sprite(self.sprites[index])
        if banner:
            self._banner(banner)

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

    def _banner(self, text: str) -> None:
        s = self.scale
        x, y = self.banner_at
        item = self.canvas.create_text(x * s, y * s, text=text, anchor="nw", fill="#ffffff",
                                       font=self.font(17), width=430 * s)
        x0, y0, x1, y1 = self.canvas.bbox(item)
        plate = self.canvas.create_rectangle(x0 - 4, y0 - 2, x1 + 4, y1 + 2, fill=SEA_DARK, outline="")
        self.canvas.tag_lower(plate, item)

    def highlight(self, quads: Iterable[Quad]) -> None:
        self.clear_highlight()
        width = max(2, round(4 * self.scale))
        for quad in quads:
            self.canvas.create_polygon(*self._points(quad), fill="", outline=HIGHLIGHT, width=width,
                                       tags=("highlight",))

    def clear_highlight(self) -> None:
        self.canvas.delete("highlight")

    def sprite_at(self, x: float, y: float) -> Optional[int]:
        """Index of the topmost piece under the point that a player can pick up."""
        hits = [k for k, sprite in enumerate(self.sprites)
                if sprite.token is not None and sprite.zone is not None
                and PIECE_KINDS[sprite.token.piece].draggable and sprite.quad.contains(x, y)]
        return max(hits, key=lambda k: (self.sprites[k].layer, k), default=None)
