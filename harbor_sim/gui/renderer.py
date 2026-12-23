"""Draws a scene layout on a tk Canvas with the prepared images of a skin, plus target highlights.

Table units become screen pixels at `scale`, one of the prepared asset scales (the largest
that fits the canvas), and the table is centred in the canvas (`origin`); the skin's colour
fills the rest.
Turned sprites use the image prepared at their angle; text stays upright. Every sprite's canvas
items are kept, by sprite index, for the drag controller and the animator. Words are pixel lettering,
and highlights and notes are pictures on the same grid (outlines.py, sheet.note).

The pixel table's images (artimages.ArtImages) come at a whole-number scale and are placed by
their top-left corner, so every logical pixel lands on the same square of screen pixels."""

from __future__ import annotations

import base64
import math
import tkinter as tk
from pathlib import Path
from typing import Iterable, Optional, Sequence

from ..interact.pieces import PIECE_KINDS
from .assets_index import ASSETS_DIR, SCALES, asset_file, best_scale
from .geometry import Quad
from .outlines import lines, outline
from .photo_layout import SEATINGS
from .pixels import photo
from .sheet import note
from .sprites import Sprite
from .skins import PHOTO, Skin

WORDS = {  # by a sprite's style: the ink, and the plate under it
    "plate": ("white", "asphalt_dk"),
    "active": ("ink", "yellow"),
    "caption": ("foam", ""),
    "": ("white", ""),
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
        self.grid = 1                                 # screen pixels to one pixel of the lettering and the panels
        self._stamps: dict[str, list] = {}            # the pictures on the table, by tag
        canvas.configure(background=skin.sea)

    @property
    def scale(self) -> float:
        return self.images.scale

    def fit(self, width: int, height: int) -> bool:
        """Picks the display scale for a canvas of this size and centres the table in it; True
        if the drawing must change."""
        table_w, table_h = self.table_size
        choose = getattr(self.images, "fit_scale", best_scale)
        scale = choose(min(width / table_w, height / table_h))
        origin = (max(0.0, (width - table_w * scale) / 2) // 1, max(0.0, (height - table_h * scale) / 2) // 1)
        changed = scale != self.images.scale or origin != self.origin
        self.grid = int(scale) if getattr(self.images, "pixel_exact", False) else max(1, min(width // 640, height // 360))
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

    def to_grid(self, x: float, y: float) -> tuple[float, float]:
        """A table point in the pixels the panels are painted in."""
        return x * self.scale / self.grid, y * self.scale / self.grid

    def stamp(self, picture, x: float, y: float, tag: str, scale: Optional[int] = None) -> int:
        """Puts a 1x picture on the table with its top left at a canvas point; it goes with its tag."""
        image = photo(self.canvas, picture, scale or self.grid)
        self._stamps.setdefault(tag, []).append(image)      # (Tk forgets a picture nobody keeps)
        return self.canvas.create_image(x, y, image=image, anchor="nw", tags=(tag,) if tag else ())

    def draw(self, sprites: Sequence[Sprite]) -> None:
        self.canvas.delete("all")
        self._stamps = {}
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
        room = sprite.w * self.scale * (1.4 if sprite.style in ("plate", "active") else 1.1)
        return [self._words(sprite.text, sprite.style, sprite.font, *self.to_canvas(sprite.x, sprite.y), room)]

    def _words(self, text: str, style: str, size: float, x: float, y: float, room: float, corner: bool = False) -> int:
        """Lines of lettering centred on a canvas point, at the whole scale next to a size in table units that
        fits in `room` screen pixels."""
        picture = lines(text.split("\n"), *WORDS.get(style, WORDS[""]))
        h, w = picture.shape[:2]
        k = max(1, min(int(size * self.scale / 9 + 0.8), int(room / w)))
        return self.stamp(picture, *((x, y) if corner else (round(x - w * k / 2), round(y - h * k / 2))), "", k)

    def _frame(self, sprite: Sprite) -> list[int]:
        x0, y0 = self.to_canvas(sprite.rect.x0, sprite.rect.y0)
        items = [self._outline(sprite.quad, "active" if sprite.style == "active" else "tray", "")]
        if sprite.text:
            items.append(self._words(sprite.text, sprite.style, sprite.font, x0 + 4, y0 + 3,
                                     sprite.w * self.scale - 8, corner=True))
        return items

    def _outline(self, quad: Quad, style: str, tag: str) -> int:
        points = [(round(x), round(y)) for x, y in (self.to_grid(*point) for point in quad.points)]
        x1, y1 = max(x for x, _ in points), max(y for _, y in points)     # (the far edges end inside the shape)
        x0, y0 = min(x for x, _ in points), min(y for _, y in points)
        picture, dx, dy = outline(tuple((x - x0 - (x == x1), y - y0 - (y == y1)) for x, y in points), style)
        return self.stamp(picture, self.origin[0] + (x0 + dx) * self.grid, self.origin[1] + (y0 + dy) * self.grid, tag)

    def highlight(self, quads: Iterable[Quad], tag: str = "highlight", style: str = "target") -> None:
        """Outlines places or pieces in a style of outlines.STYLES, in place of what had the tag before."""
        self.clear_highlight(tag)
        for quad in quads:
            self._outline(quad, style, tag)

    def clear_highlight(self, tag: str = "highlight") -> None:
        self.canvas.delete(tag)
        self._stamps.pop(tag, None)

    def tooltip(self, x: float, y: float, text: str) -> None:
        """A small note at a table point (hover help on the controls); empty text removes it."""
        self.clear_highlight("tooltip")
        if not text:
            return
        picture = note(text, 170, "sand_lt")
        h, w = (n * self.grid for n in picture.shape[:2])
        cx, cy = self.to_canvas(x, y)
        right, bottom = self.extent
        top = cy + 6 * self.grid if cy < bottom / 2 else cy - 4 * self.grid - h
        self.stamp(picture, min(cx + 5 * self.grid, right - w), top, "tooltip")

    def sprite_at(self, x: float, y: float) -> Optional[int]:
        """Index of the topmost piece under the point that a player can pick up."""
        hits = [k for k, sprite in enumerate(self.sprites)
                if sprite.token is not None and sprite.zone is not None
                and PIECE_KINDS[sprite.token.piece].draggable and sprite.quad.contains(x, y)]
        return max(hits, key=lambda k: (self.sprites[k].layer, k), default=None)
