"""Images for the pixel table: drawn in memory by the art library, shown at a whole-number scale.

Nothing is prepared on disk but the seating's backdrop, which takes a few seconds to draw and is
cached in gui/assets/art/ (git-ignored) under a key of the art code and the seating, so a later
game of the same seating starts at once. `ArtImages` has ImageBank's interface for the renderer:
`get(asset, w, h, angle)` gives a PhotoImage of a sprite's pixels (from the scene's and the strip's
asset tables) at the current scale, every logical pixel a square of scale x scale screen pixels."""

from __future__ import annotations

import hashlib
import tkinter as tk
from pathlib import Path
from typing import Iterable, Mapping, Optional

import numpy as np
from PIL import Image, ImageTk

from .assets_index import ASSETS_DIR
from .tools.pixel.art import table as at

CACHE_DIR = ASSETS_DIR / "art"
ART_DIR = Path(at.__file__).resolve().parent
MAX_SCALE = 8


def art_key(seats: Mapping[str, Optional[str]], seed: int = 1) -> str:
    """A key that changes when the art code or the seating does."""
    h = hashlib.sha1()
    for path in sorted(ART_DIR.glob("*.py")) + [ART_DIR.parent / "font.py"]:
        h.update(path.read_bytes())
    h.update(repr(sorted(seats.items())).encode())
    h.update(str(seed).encode())
    return h.hexdigest()[:16]


def load_table(seats: Mapping[str, Optional[str]], seed: int = 1, folder: Path = CACHE_DIR) -> at.Table:
    """The seating's table: from the cache, or drawn and cached."""
    path = folder / f"table-{art_key(seats, seed)}.npz"
    if path.is_file():
        try:
            return at.Table.load(path, dict(seats), seed)
        except (OSError, ValueError, KeyError):
            path.unlink(missing_ok=True)
    table = at.Table(dict(seats), seed)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        table.save(path)
    except OSError:
        pass                                     # a read-only install draws it each time
    return table


class ArtImages:
    """PhotoImages of in-memory sprites at a whole-number scale. `sources` are asset tables
    (from a name to RGBA at 1x) looked up in order: the scene's, then the strip's."""

    pixel_exact = True      # sprites are placed by their top-left corner on the scale's grid
    ui = 0.3                # lines and native text relative to the photo table's sizes

    def __init__(self, master: tk.Misc, sources: Iterable[Mapping[str, np.ndarray]] = (), scale: int = 3):
        self.master = master
        self.sources = list(sources)
        self.scale = scale
        self.cache: dict[str, Optional[tk.PhotoImage]] = {}
        self.missing: set = set()

    @staticmethod
    def fit_scale(ratio: float) -> int:
        """The largest whole scale that fits, at least 1."""
        return max(1, min(MAX_SCALE, int(ratio + 1e-6)))

    def set_scale(self, scale: float) -> None:
        if scale != self.scale:
            self.scale = int(scale)
            self.cache.clear()

    def forget(self, asset: str) -> None:
        self.cache.pop(asset, None)

    def rgba(self, asset: str) -> Optional[np.ndarray]:
        for source in self.sources:
            found = source.get(asset)
            if found is not None:
                return found
        return None

    def get(self, asset: str, w: int = 0, h: int = 0, angle: int = 0) -> Optional[tk.PhotoImage]:
        if asset not in self.cache:
            rgba = self.rgba(asset)
            if rgba is None:
                self.cache[asset] = None
                self.missing.add(asset)
            else:
                self.cache[asset] = self.photo(rgba)
        return self.cache[asset]

    def photo(self, rgba: np.ndarray) -> tk.PhotoImage:
        """A 1x picture at the current scale."""
        h, w = rgba.shape[:2]
        solid = bool(rgba[..., 3].all())                 # (without its alpha the backdrop is ready sooner)
        image = Image.fromarray(rgba[..., :3].copy() if solid else rgba, "RGB" if solid else "RGBA")
        return ImageTk.PhotoImage(image.resize((w * self.scale, h * self.scale), Image.Resampling.NEAREST), master=self.master)
