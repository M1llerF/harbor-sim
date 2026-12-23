"""Draws a scene layout on a tk Canvas with the prepared images of a skin, plus target highlights.

Table units become screen pixels at `scale`, one of the prepared asset scales (the largest
that fits the canvas), and the table is centred in the canvas (`origin`); the skin's colour
fills the rest.
Turned sprites use the image prepared at their angle; text stays upright. Every sprite's canvas
items are kept, by sprite index, for the drag controller and the animator.

The pixel table's images (artimages.ArtImages) come at a whole-number scale and are placed by
their top-left corner, so every logical pixel lands on the same square of screen pixels; lines and
text are sized by the image source's `ui` factor."""

from __future__ import annotations

import base64
import math
import tkinter as tk
from pathlib import Path
from typing import Iterable, Optional, Sequence

from ..interact.pieces import PIECE_KINDS
from .assets_index import ASSETS_DIR, SCALES, asset_file, best_scale
from .geometry import Quad
from .photo_layout import SEATINGS
from .sprites import Sprite
from .skins import PHOTO, Skin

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
    def __init__(self, canvas: tk.Canvas, images: Optional[ImageBank] = None, skin: Skin = PHOTO):
        self.canvas = canvas
        self.skin = skin
        self.images = images or ImageBank(canvas, skin.folder)
        self.sprites: list[Sprite] = []
        self.items: list[list[int]] = []
        self.table_size: tuple[int, int] = SEATINGS[4].size
        self.origin: tuple[float, float] = (0.0, 0.0)  # canvas pixels of the table's top-left corner
        self.extent: tuple[int, int] = (1, 1)         # the scroll region (canvas pixels)
        canvas.configure(background=skin.sea)

    @property
    def scale(self) -> float:
        return self.images.scale

    def ui(self, size: float) -> float:
        """A line's or a font's size, given in photo-table units, in screen pixels."""
        return size * self.scale * getattr(self.images, "ui", 1.0)

    def fit(self, width: int, height: int) -> bool:
        """Picks the display scale for a canvas of this size and centres the table in it; True
        if the drawing must change."""
        table_w, table_h = self.table_size
        choose = getattr(self.images, "fit_scale", best_scale)
        scale = choose(min(width / table_w, height / table_h))
        origin = (max(0.0, (width - table_w * scale) / 2) // 1, max(0.0, (height - table_h * scale) / 2) // 1)
        changed = scale != self.images.scale or origin != self.origin
        self.images.set_scale(scale)
        self.origin = origin
        self.extent = (math.ceil(max(width, table_w * scale)), math.ceil(max(height, table_h * scale)))
        self.canvas.configure(scrollregion=(0, 0, *self.extent))
        return changed

    def use(self, skin: Skin, images=None) -> None:
        """Draws with another skin from now on (a game in the other look): its images and sea."""
        self.skin = skin
        self.images = images or ImageBank(self.canvas, skin.folder)
        self.canvas.configure(background=skin.sea)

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
        pixels = -max(8, round(self.ui(size)))
        return (FAMILY, pixels, "bold") if bold else (FAMILY, pixels)

    def draw(self, sprites: Sequence[Sprite]) -> None:
        self.canvas.delete("all")
        self.sprites = list(sprites)
        self.items = [[] for _ in self.sprites]
        for index in sorted(range(len(self.sprites)), key=lambda k: self.sprites[k].layer):
            self.items[index] = self.draw_sprite(self.sprites[index])

    def draw_sprite(self, sprite: Sprite) -> list[int]:
        if sprite.frame:
            return self._frame(sprite)
        if sprite.asset:
            return self._image(sprite)
        return self._text(sprite)

    def _image(self, sprite: Sprite) -> list[int]:
        image = self.images.get(*sprite.image_key)
        if image is None:  # a missing asset still shows where the piece is
            return [self.canvas.create_polygon(*self._points(sprite.quad), fill="#999", outline="#333")]
        if getattr(self.images, "pixel_exact", False):
            x, y = self.to_canvas(round(sprite.x - sprite.w / 2), round(sprite.y - sprite.h / 2))
            return [self.canvas.create_image(x, y, image=image, anchor="nw")]
        x, y = self.to_canvas(sprite.x, sprite.y)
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
        pad = max(2, round(self.ui(3)))
        plate = self.canvas.create_rectangle(x0 - pad, y0 - pad, x1 + pad, y1 + pad, fill=fill, outline="")
        self.canvas.tag_lower(plate, text)
        return [plate, text]

    def _frame(self, sprite: Sprite) -> list[int]:
        fg, _, outline = STYLES.get(sprite.style, STYLES["caption"])
        r = sprite.rect
        x0, y0 = self.to_canvas(r.x0, r.y0)
        width = max(2, round(self.ui(4))) if sprite.style == "active" else 1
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
        width = max(2, round(self.ui(4 if not dash else 3)))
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
                                       font=self.font(15, bold=False), width=max(160, self.ui(330)),
                                       tags=("tooltip",))
        x0, y0, x1, y1 = self.canvas.bbox(item)
        right, bottom = self.extent
        if x1 + 6 > right:  # keep it inside the window
            self.canvas.move(item, right - x1 - 6, 0)
        if y1 + 4 > bottom:  # near the bottom (the control strip): above the pointer
            self.canvas.move(item, 0, cy - 10 - y1)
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
