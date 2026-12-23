"""Where everything on a player board lies: a 213x148 cell in two mirrored orientations (Geo)."""
from .frames import GARAGE_ROWS
from .ship import L as SHIP_L

W, H = 213, 148
SHIP_X = (24, 70, 116, 162)
F_TRACK = (5, 38)
LANE_L = (38, 45)
LOTS_X = (45, 170)
LANE_R = (170, 177)
W_TRACK = (177, 208)
H_LOTS = [45 + i * 25 for i in range(5)]
F_LOTS = [46 + i * 31 for i in range(4)]
H_PRICES, F_PRICES = (6, 5, 4, 3, 2), (4, 3, 2, 1)
W_COSTS, F_COSTS = (0, 4, 5, 6, 7), (0, 6, 9, 12)
H_SLOTS = [(1 + c * 12, 3 + r * 9) for r in range(3) for c in range(2)]
F_SLOTS = [(4 + c * 12, 3 + r * 9) for r in range(4) for c in range(2)]
BOLLARDS = [sx - 3 for sx in SHIP_X] + [SHIP_X[-1] + SHIP_L + 1]


class Geo:
    """Every y position of a board, laid out for a quay on top and mirrored band by band for quay='bottom'."""

    def __init__(self, quay="top"):
        f = self.flip = quay == "bottom"
        self.quay = quay

        def band(y0, y1):
            return (H - y1, H - y0) if f else (y0, y1)
        self.row = (lambda r: H - 1 - r) if f else (lambda r: r)
        ly0, ly1 = band(19, 145)
        self.LAND = (4, ly0, 209, ly1)
        self.APRON = band(19, 26)
        self.EDGE, self.BACK = self.row(19), self.row(25)       # quay edge; the apron's landward edge
        self.SHIP_Y = 131 if f else 1
        self.FENDER_Y = 129 if f else 17
        self.BOLLARD_Y = self.row(23)
        self.F_CELLS = [band(28 + i * 24, 52 + i * 24) for i in range(4)]
        self.W_CELLS = [band(28 + i * 19, 47 + i * 19) for i in range(5)]
        hb, fb = band(27, 65), band(76, 124)
        self.H_HEAD, self.H_YARD = (hb[0], hb[0] + 8), (hb[0] + 8, hb[1])
        self.F_HEAD, self.F_YARD = (fb[0], fb[0] + 8), (fb[0] + 8, fb[1])
        self.ROAD = band(66, 75)
        self.LANES = band(25, 124)
        self.GARAGE_Y = self.LANES[0] if f else self.LANES[1] - GARAGE_ROWS
        p = band(125, 144)
        self.PANEL = (6, p[0], 207, p[1])
        self.FACE = (129, 131) if f else (145, 148)       # the visible wall: harbour wall, or the board's south face
        self.PIER = (4, 129, 23, 145) if f else None       # its top surface; its face is the 2 rows below
        self.AL, self.AR = (138, 120) if f else (19, 19)   # landmark anchors: left corner, right corner

    def water(self, y):
        return y >= self.LAND[3] if self.flip else y < self.LAND[1]

    def berth(self):
        return (129, H) if self.flip else (0, 19)


GEO = {"top": Geo("top"), "bottom": Geo("bottom")}
