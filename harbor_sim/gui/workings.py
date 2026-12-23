"""What moves on the pixel table's boards and islands, and where: ambient.py plays it."""

from __future__ import annotations

from ..state import GameState
from .tools.pixel.art.board_layout import F_TRACK
from .tools.pixel.art.companies import THEMES
from .tools.pixel.art import table as at

# At each factory, from its top-left corner: (what, x, y).
WORKINGS = {"red": (("smoke", 7, 2), ("smoke", 28, 4)), "yellow": (("smoke", 5, 2),),
            "blue": (("pipe", 2, 21), ("lamp", 7, 4)), "green": (("belt", 11, 2),),
            "white": (("fan", 22, 7), ("weld", 6, 9))}
LIGHTHOUSES = ((411, 9), (413, 213))         # their lamps, on the table


def workings(layout, state: GameState) -> list[tuple[int, str, int, int, str]]:
    """(seat or -1, what, x, y, the company's smoke colour) for everything that moves."""
    found = [(-1, "beacon", *spot, "") for spot in LIGHTHOUSES]
    for seat, cell in layout.cell_of.items():
        player, g, (ox, oy) = state.players[seat], layout.geo(seat), at.CELLS[cell]
        look = THEMES[player.color.value]["smoke"]
        for (y0, _), colour in zip(g.F_CELLS, player.board.factories):
            found += [(seat, what, ox + F_TRACK[0] + dx, oy + y0 + dy, look) for what, dx, dy in WORKINGS[colour.value]]
    return found
