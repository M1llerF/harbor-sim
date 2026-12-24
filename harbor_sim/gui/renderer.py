"""Draws a scene's layout on a tk Canvas at the largest whole-number scale that fits, plus target highlights.

A logical pixel of the table is a square of `scale` screen pixels, and the table is centred in the canvas
(`origin`). Every sprite is placed by its top-left corner, and its canvas items are kept, by sprite index, for the
drag controller and the animator. Highlights and notes are pictures on the same grid (outlines.py, sheet.note)."""

from __future__ import annotations

import tkinter as tk
from typing import Iterable, Mapping, Optional, Sequence

import numpy as np

from ..interact.pieces import PIECE_KINDS
from .art_layout import SIZE
from .artimages import ArtImages
from .outlines import Mark, paint
from .pixels import photo
from .shapes import Shapes
from .sheet import note
from .sprites import Sprite
from .tools.pixel.art.table import CELLS, STRIP

SEA = "#1d2030"                             # round the table
# Whose places are open to choose: only the first of these that has any is shown. What is dragged or held
# comes before what the step could use.
OPEN = ("highlight", "selected", "keys", "flow")
LIT = ("open", "option", "landing")         # the marks of places that can be chosen: their signs light up


class Renderer:
    def __init__(self, canvas: tk.Canvas):
        self.canvas = canvas
        self.images = ArtImages(canvas)
        self.sprites: list[Sprite] = []
        self.items: list[list[int]] = []
        self.origin: tuple[int, int] = (0, 0)         # canvas pixels of the table's top-left corner
        self.extent: tuple[int, int] = SIZE           # the canvas, or the table where that is larger
        self._stamps: dict[str, list] = {}            # the pictures on the table, by tag
        self.shapes: Optional[Shapes] = None          # the shapes of the scene's places and pieces
        self.marks: dict[str, tuple[str, list]] = {}  # the highlights on the table by tag: (style, shapes)
        self._marked: set[str] = set()                # the tags with pictures on the table
        self.keep: Optional[np.ndarray] = None        # what no highlight may cover
        canvas.configure(background=SEA)

    @property
    def scale(self) -> int:
        return self.images.scale

    def fit(self, width: int, height: int) -> bool:
        """Picks the scale for a canvas of this size and centres the table in it. True if the drawing must change."""
        scale = self.images.fit_scale(min(width / SIZE[0], height / SIZE[1]))
        self.extent = max(width, SIZE[0] * scale), max(height, SIZE[1] * scale)
        origin = (self.extent[0] - SIZE[0] * scale) // 2, (self.extent[1] - SIZE[1] * scale) // 2
        changed = scale != self.scale or origin != self.origin
        self.images.set_scale(scale)
        self.origin = origin
        return changed

    def use(self, *sources: Mapping[str, np.ndarray]) -> None:
        """Draws from now on with the pictures in these tables (a new game's)."""
        self.images = ArtImages(self.canvas, sources)

    def to_table(self, canvas_x: float, canvas_y: float) -> tuple[float, float]:
        return (canvas_x - self.origin[0]) / self.scale, (canvas_y - self.origin[1]) / self.scale

    def to_canvas(self, x: float, y: float) -> tuple[float, float]:
        return x * self.scale + self.origin[0], y * self.scale + self.origin[1]

    def stamp(self, picture: np.ndarray, x: float, y: float, tag: str) -> int:
        """Puts a 1x picture on the table with its top left at a canvas point. It goes with its tag."""
        image = photo(self.canvas, picture, self.scale)
        self._stamps.setdefault(tag, []).append(image)      # (Tk forgets a picture nobody keeps)
        return self.canvas.create_image(x, y, image=image, anchor="nw", tags=(tag,))

    def draw(self, sprites: Sequence[Sprite], scene) -> None:
        self.canvas.delete("all")
        self._stamps, self.marks = {}, {}
        self.shapes = Shapes(self, scene)
        self.sprites = list(sprites)
        self.items = [[] for _ in self.sprites]
        for index in sorted(range(len(self.sprites)), key=lambda k: self.sprites[k].layer):
            self.items[index] = self.draw_sprite(self.sprites[index])
        self.keep = self.shapes.keep(self.sprites)

    def draw_sprite(self, sprite: Sprite) -> list[int]:
        if sprite.asset is None:                  # a tray's frame: painted with the other marks
            self.marks.setdefault("trays", ("tray", []))[1].extend(self.shapes.places([sprite.zone], None))
            return []
        image = self.images.get(sprite.asset)
        x, y = self.to_canvas(round(sprite.x - sprite.w / 2), round(sprite.y - sprite.h / 2))
        if image is None:                         # a missing picture still shows where the piece is
            far = x + sprite.w * self.scale, y + sprite.h * self.scale
            return [self.canvas.create_rectangle(x, y, *far, fill="#999", outline="#333")]
        return [self.canvas.create_image(x, y, image=image, anchor="nw")]

    def _put(self, mark: Mark, picture: np.ndarray, x: int, y: int) -> int:
        return self.stamp(picture, *self.to_canvas(x, y), mark.tag)

    def highlight(self, shapes: Iterable, tag: str = "highlight", style: str = "open", now: bool = True) -> None:
        """Marks places or pieces (their shapes.py shapes) in a style of outlines.STYLES, in place of what had
        the tag before. All marks are painted together, so none covers another. `now` paints them at once."""
        before = self.marks.pop(tag, None)
        shapes = list(shapes)
        if shapes:
            self.marks[tag] = (style, shapes)
        if now and self.marks.get(tag) != before:
            self.show_marks()

    def show_marks(self) -> None:
        for tag in self._marked | set(self.marks):
            self.clear(tag)
        self._marked = set(self.marks)
        targets = next((tag for tag in OPEN if self.marks.get(tag, ("",))[0] == "open"), None)
        marks = [Mark(style, shape, tag) for tag, (style, shapes) in self.marks.items()
                 if style != "open" or tag == targets for shape in shapes]
        for mark in marks:
            if mark.style in LIT:                 # the signs of its places light up
                for lit in self.shapes.lit(mark.points):
                    self._put(mark, *lit)
        for drawn in paint(marks, self.keep, SIZE):
            self._put(*drawn)

    def clear_highlight(self, tag: str = "highlight", now: bool = True) -> None:
        self.highlight((), tag, now=now)

    def clear(self, tag: str) -> None:
        """Takes the pictures with a tag off the table."""
        self.canvas.delete(tag)
        self._stamps.pop(tag, None)

    def tooltip(self, x: float, y: float, text: str) -> None:
        """A small note at a table point (hover help). One about the controls stands over them, so it hides none.
        Empty text removes it."""
        self.clear("tooltip")
        if not text:
            return
        picture = note(text, 170, "sand_lt")
        h, w = (n * self.scale for n in picture.shape[:2])
        cx, cy = self.to_canvas(x, y)
        right, bottom = self.extent
        left, top = cx + 5 * self.scale, cy + 6 * self.scale if cy < bottom / 2 else cy - 4 * self.scale - h
        if y >= STRIP:
            beside, over = self.to_canvas(CELLS["island"][0] + 3, STRIP - 2)      # clear of your own money
            left, top = max(left, beside), over - h
        self.stamp(picture, min(left, right - w), top, "tooltip")

    def sprite_at(self, x: float, y: float) -> Optional[int]:
        """Index of the topmost piece under the point that a player can pick up."""
        hits = [k for k, sprite in enumerate(self.sprites)
                if sprite.token is not None and sprite.zone is not None
                and PIECE_KINDS[sprite.token.piece].draggable and sprite.rect.contains(x, y)]
        return max(hits, key=lambda k: (self.sprites[k].layer, k), default=None)
