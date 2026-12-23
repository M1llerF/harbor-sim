"""The quay's fittings and what ties a ship to it: fenders, bollards, gangways and mooring lines."""
from .board_layout import BOLLARDS, SHIP_X
from .container_island import dilate
from .master import MASTER as M
from .offshore_bank import rect
from .ship import L as SHIP_L


def quay_fittings(cv, th, g):
    """Fenders on the quay face and bollards on the apron at every berth."""
    for sx in SHIP_X:
        for fx in (sx + 8, sx + 20, sx + 32):
            fc = {"k": "ink", "s": "asphalt" if th["name"] != "SAINT KRILL" else "pink_dk"}
            cv.blit(fx, g.FENDER_Y, ["kkkk", "kssk"], fc, shadow=())
    for bx in BOLLARDS:
        cv.blit(bx, g.BOLLARD_Y, [".k.", "ksk", ".k."], {"k": "ink", "s": "steel" if th["name"] != "BLACKREEF" else "red"},
                shadow=((1, 1),))


def gangway(cv, sx, g):
    """A boarding ramp from the apron to the ship's bridge deck."""
    if g.flip:
        y0, y1 = g.row(22), g.SHIP_Y + 3
    else:
        y0, y1 = g.SHIP_Y + 13, g.APRON[0] + 4
    gw = rect(cv, sx + 2, y0, sx + 6, y1)
    cv.paint(dilate(gw, 1) & ~gw, "ink")
    cv.paint(gw, "grey1")
    for y in range(y0 + 1, y1, 2):
        cv.paint(rect(cv, sx + 2, y, sx + 6, y + 1), "grey2")


def gangway_top(cv, sx, g):
    """The ramp's top end rests on the ship's deck beside the bridge."""
    y = g.SHIP_Y + (1 if g.flip else 11)
    cv.paint(rect(cv, sx + 2, y, sx + 6, y + 2), "grey1")
    cv.paint(rect(cv, sx + 1, y, sx + 2, y + 2) | rect(cv, sx + 6, y, sx + 7, y + 2), "ink")


def moor(cv, sx, g):
    """Stern and bow lines from a moored ship to the bollards either side of its berth."""
    left = max(b for b in BOLLARDS if b < sx) + 1
    right = min(b for b in BOLLARDS if b > sx) + 1
    yb = g.BOLLARD_Y + 1
    sy = (g.SHIP_Y + 4, g.SHIP_Y + 7) if g.flip else (g.SHIP_Y + 9, g.SHIP_Y + 6)
    for (ax, ay), (bx, by) in (((sx - 1, sy[0]), (left, yb)), ((sx + SHIP_L, sy[1]), (right, yb))):
        n = max(abs(bx - ax), abs(by - ay))
        for i in range(n):
            x = round(ax + (bx - ax) * i / n)
            y = round(ay + (by - ay) * i / n)
            cv.a[y, x] = M["sand_lt"] if g.water(y) else M["wood"]
