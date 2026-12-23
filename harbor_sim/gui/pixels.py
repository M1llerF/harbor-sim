"""Small pixel pictures: from rows of characters to RGBA at 1x, and from there to canvas images."""

from __future__ import annotations

import tkinter as tk
from typing import Mapping, Sequence

import numpy as np
from PIL import Image, ImageTk

from .tools.pixel.art.master import MASTER


def pixels(rows: Sequence[str], colours: Mapping[str, str]) -> np.ndarray:
    """RGBA of a small hand-drawn picture: one character a pixel, "." clear."""
    rgba = np.zeros((len(rows), len(rows[0]), 4), np.uint8)
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch != ".":
                rgba[j, i] = (*MASTER[colours[ch]], 255)
    return rgba


def photo(master: tk.Misc, rgba: np.ndarray, scale: int) -> ImageTk.PhotoImage:
    """A 1x picture as a canvas image, every pixel `scale` screen pixels wide."""
    big = np.repeat(np.repeat(rgba, scale, axis=0), scale, axis=1)
    return ImageTk.PhotoImage(Image.fromarray(np.ascontiguousarray(big), "RGBA"), master=master)


def hex_colour(name: str) -> str:
    """A master palette colour as Tk writes it."""
    return "#%02x%02x%02x" % MASTER[name]
