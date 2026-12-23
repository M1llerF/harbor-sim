"""The company panel under a board: logo, name, loans, storage used and cash."""
import numpy as np
from . import offshore_bank as ob
from .container_island import erode
from .logos import logo
from .offshore_bank import raised, rect, text

ICON_F = ["k......", "kk..k..", "kkk.kk.", "kkkkkkk", "kkkkkkk"]
ICON_H = ["...k...", "..kkk..", "...k...", "k..k..k", ".kkkkk."]


def panel_base(cv, player, th, g):
    """The company panel without its numbers: plate, logo, name, the LOAN label and the two card outlines."""
    x0, y0, x1, y1 = g.PANEL
    mark, _ = ob.owner(player)
    raised(cv, x0, y0, x1, y1 - 2, y1, "asphalt_dk", "ink")
    cv.paint(rect(cv, x0, y0, x1, y0 + 1), mark if player != "black" else "red")
    cv.blit(x0 + 2, y0 + 1, ["." + "w" * 16 + "."] + ["w" * 18] * 16 + ["." + "w" * 16 + "."], {"w": "white"}, shadow=())
    lg = np.array(logo(player))
    cv.blit_pixels([(x0 + 3 + i, y0 + 2 + j, tuple(int(v) for v in lg[j, i, :3]))
                    for j in range(16) for i in range(16) if lg[j, i, 3] > 0], shadow=())
    tx = x0 + 24
    text(cv, th["name"], tx, y0 + 2, "white")
    cy = y0 + 10
    text(cv, "LOAN", tx, cy, "grey2")
    for i in range(2):
        card = rect(cv, tx + 26 + i * 7, cy, tx + 31 + i * 7, cy + 7)
        cv.paint(card & ~erode(card, 1), "grey3")


def panel_values(cv, cash, loans, f_use, h_use, g):
    """The panel's numbers: loans taken (red cards), storage used/room (red when full), cash."""
    x0, y0, x1, y1 = g.PANEL
    tx, cy = x0 + 24, y0 + 10
    for i in range(min(loans, 2)):
        card = rect(cv, tx + 26 + i * 7, cy, tx + 31 + i * 7, cy + 7)
        cv.paint(card, "red")
        cv.paint(card & ~erode(card, 1), "red_dk")
    sx = tx + 46
    for icon, (used, room) in ((ICON_F, f_use), (ICON_H, h_use)):
        cv.blit(sx, cy + 1, icon, {"k": "grey2"}, shadow=())
        s = f"{used}/{room}"
        text(cv, s, sx + 9, cy, "white" if used < room else "red")
        sx += 9 + len(s) * 6 + 4
    text(cv, f"${cash}", x1 - 4 - (len(f"${cash}") * 12 - 2), y0 + 2, "yellow", scale=2)
