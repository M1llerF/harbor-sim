"""What moves on the pixel table's boards and islands, and where: ambient.py plays it."""

from __future__ import annotations

from .tools.pixel.art import frames as fr

# At each factory while it makes goods, from its cell's top left corner: (what, x, y). Smoke rises from the
# chimney tops.
WORKINGS = {"red": (("smoke", 7, 2), ("smoke", 29, 1), ("flare_red", *fr.FLARE),
                    ("embers_red", *fr.VENT)), "yellow": (("smoke", 5, 2), ("loom_yellow", *fr.MILL_WINDOW)),
            "blue": (("flow_blue", *fr.PIPE[:2]),), "green": (("grain_green", 0, 0),), "white": (("weld_white", *fr.PLANT_WINDOW), ("fan", 23, 5))}
LIGHTHOUSES = ((411, 9), (413, 213))         # their lamps, on the table
