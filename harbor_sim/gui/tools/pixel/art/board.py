

"""A player board on the 640x360 grid: one 213x148 cell (art approved by the user 2026-12-21; cell trimmed
from 160 to 148 for the strait layout, 2026-12-21: container rows 10 -> 9 apart, apron 9 -> 7, panel 23 -> 19).

Two orientations of one layout (Geo): quay='top' for the bottom row of the table, quay='bottom' for the
top row, both facing the strait between the rows. Only the arrangement mirrors; sprites, light and text
stay upright. A bottom quay shows its harbour wall (fenders hang on it), and the left-corner landmark
stands on a short pier, since factories, not open water, are above it there.

The functional geometry is the same for every company; THEMES gives each its own place.
  water    four berths (ships 43 x 16) with fenders, bollards, mooring lines and gangways
  apron    the quay apron, joined to the yard by a service lane down each side
  harbor   five painted container compounds ($6..$2) with price boards
  road     the trunk road between the districts: factory lane -> compounds -> warehouse lane -> quay
  factory  four painted container compounds ($4..$1)
  tracks   factories down the left (one building type per product, its roof or tanks in the colour
           it makes), warehouses down the right in the company's architecture; unbuilt cells are
           staked dirt plots with a white site board (ink price)
  panel    the company panel: logo, name, loans, storage used/room (red when full), cash
Money is yellow on dark; all text is pixel text. `build` records what every element paints and
`check` reports overlaps (scenery against game pieces, roads, berths, quay fittings; pieces outside
their cells), so a layout change cannot hide one."""
import numpy as np
from PIL import Image
from . import container_island as ci
from . import offshore_bank as ob
from .ground import DEEP, RNG, water
from .logos import logo
from .master import MASTER as M
from .master import snap
from .ship import L as SHIP_L
from .ship import hold_pixels, ship_pixels
from . import layers
from .layers import Step


Canvas, dilate, erode, shift = ci.Canvas, ci.dilate, ci.erode, ci.shift
rect, raised, text, slabs = ob.rect, ob.raised, ob.text, ob.slabs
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

def oval(cv, cx, cy, rx, ry):
    return ((cv.xx - cx) / rx) ** 2 + ((cv.yy - cy) / ry) ** 2 <= 1.0


def cylinder(cv, cx, top, r, h, cap, cap_lt, body, body_lt, ry=None):
    """An upright cylinder (tank, silo, chimney) seen top-down oblique: round cap, visible body."""
    ry = ry or max(1.5, r * 0.7)
    capm = oval(cv, cx, top + ry, r, ry)
    bodym = (np.abs(cv.xx - cx) <= r) & (cv.yy >= top + ry) & (cv.yy <= top + ry + h) | oval(cv, cx, top + ry + h, r, ry)
    whole = capm | bodym
    cv.shade((shift(whole, 2, 2) | shift(whole, 1, 1) | shift(whole, 3, 2)) & ~whole)
    cv.paint(dilate(whole, 1) & ~whole, "ink")
    cv.paint(bodym, body)
    cv.paint(bodym & (cv.xx < cx - r * 0.35), body_lt)
    cv.paint(capm, cap)
    cv.paint(capm & oval(cv, cx - r * 0.3, top + ry * 0.7, r * 0.55, ry * 0.5), cap_lt)
    cv.paint(capm & ~erode(capm, 1) & (cv.yy > top + ry), "ink")


def gable(cv, x0, x1, y0, ridge, eave, base, lit, dark, wall, light=None):
    """A building with a gabled roof, ridge east-west: lit north slope, darker south slope, south wall."""
    raised(cv, x0, y0, x1, eave, base, lit, wall)
    cv.paint(rect(cv, x0, ridge, x1, eave), dark)
    cv.paint(rect(cv, x0, ridge, x1, ridge + 1), light or lit)
    cv.paint(rect(cv, x0, eave, x1, eave + 1), "ink")


# What moves at each factory, from its top-left corner (gui/ambient.py plays it): (what, x, y).
WORKINGS = {"red": (("smoke", 7, 2), ("smoke", 28, 4)), "yellow": (("smoke", 5, 2),),
            "blue": (("pipe", 2, 21), ("lamp", 7, 4)), "green": (("belt", 11, 2),),
            "white": (("fan", 22, 7), ("weld", 6, 9))}


def factory(cv, x0, y0, color, th):
    x1, y1 = x0 + 33, y0 + 25
    o, d = ci.CONTAINER_RGB[color]
    lt = ci.LIGHT[color]
    wall = th["wall"]
    if color == "red":            # foundry: long hall, two tall stacks
        cylinder(cv, x0 + 7.5, y0 + 1, 2, 9, "ink", "ink", "steel_dk", "steel")
        gable(cv, x0 + 2, x0 + 24, y0 + 9, y0 + 13, y0 + 17, y0 + 23, o, d, wall, lt)
        for wx in range(x0 + 4, x0 + 23, 4):
            cv.paint(rect(cv, wx, y0 + 18, wx + 2, y0 + 21), "asphalt_dk")
        cv.paint(rect(cv, x0 + 10, y0 + 19, x0 + 16, y0 + 23), "ink")
        cv.paint(rect(cv, x0 + 11, y0 + 19, x0 + 15, y0 + 23), "red_dk")        # furnace glow
        cylinder(cv, x0 + 28.5, y0 + 3, 2, 17, "ink", "ink", "steel_dk", "steel")
        cv.paint(rect(cv, x0 + 26, y0 + 8, x0 + 31, y0 + 10), o)                 # stack band
    elif color == "blue":         # chemical works: two tanks, pipe rack, control house
        cylinder(cv, x0 + 8, y0 + 3, 6, 9, o, lt, d, o)
        cylinder(cv, x0 + 21, y0 + 5, 5, 8, o, lt, d, o)
        cv.paint(rect(cv, x0 + 2, y0 + 21, x0 + 30, y0 + 22), "steel")              # pipe rack
        cv.paint(rect(cv, x0 + 2, y0 + 22, x0 + 30, y0 + 23), "ink")
        raised(cv, x0 + 27, y0 + 9, x0 + 32, y0 + 14, y0 + 20, "grey1", wall)
        cv.paint(rect(cv, x0 + 28, y0 + 15, x0 + 30, y0 + 17), "asphalt_dk")
    elif color == "yellow":       # textile mill: sawtooth roof with north-light glazing
        raised(cv, x0 + 2, y0 + 5, x0 + 31, y0 + 17, y0 + 23, o, wall)
        for x in range(x0 + 2, x0 + 31):
            k = (x - x0 - 2) % 6
            if k in (4, 5):
                cv.paint(rect(cv, x, y0 + 5, x + 1, y0 + 17), d)
            if k == 5:
                cv.paint(rect(cv, x, y0 + 5, x + 1, y0 + 17), "crest")
        cv.paint(rect(cv, x0 + 2, y0 + 5, x0 + 31, y0 + 6), lt)
        for wx in range(x0 + 4, x0 + 30, 4):
            cv.paint(rect(cv, wx, y0 + 18, wx + 2, y0 + 21), "asphalt_dk")
        cv.paint(rect(cv, x0 + 13, y0 + 18, x0 + 20, y0 + 23), "steel_dk")
        cylinder(cv, x0 + 5.5, y0 + 1, 1.5, 3, "ink", "ink", "steel_dk", "steel", ry=1.5)
    elif color == "green":        # food plant: two silos and a packing shed
        cylinder(cv, x0 + 7, y0 + 1, 5, 14, o, lt, "grey1", "white")
        cylinder(cv, x0 + 17, y0 + 2, 4, 13, o, lt, "grey1", "white")
        gable(cv, x0 + 22, x0 + 32, y0 + 9, y0 + 12, y0 + 16, y0 + 23, o, d, wall, lt)
        cv.paint(rect(cv, x0 + 24, y0 + 18, x0 + 30, y0 + 23), "steel_dk")
        cv.paint(rect(cv, x0 + 11, y0 + 4, x0 + 22, y0 + 5), "steel")               # conveyor
    else:                         # white: assembly plant, flat roof with skylights and plant units
        raised(cv, x0 + 2, y0 + 5, x0 + 31, y0 + 16, y0 + 23, "white", wall)
        for sx in (x0 + 5, x0 + 12):
            cv.paint(rect(cv, sx, y0 + 7, sx + 5, y0 + 14), "crest")
            cv.paint(rect(cv, sx, y0 + 7, sx + 5, y0 + 8), "shallow_lt")
        raised(cv, x0 + 21, y0 + 7, x0 + 28, y0 + 10, y0 + 13, "grey1", "steel")
        for dx in (x0 + 5, x0 + 14, x0 + 23):
            cv.paint(rect(cv, dx, y0 + 18, dx + 6, y0 + 23), "steel_dk")
            cv.paint(rect(cv, dx, y0 + 18, dx + 6, y0 + 19), "steel")
    del x1, y1


def doors(cv, xs, y0, w, y1):
    for dx in xs:
        cv.paint(rect(cv, dx, y0, dx + w, y1), "steel_dk")
        for yy in range(y0 + 1, y1, 2):
            cv.paint(rect(cv, dx, yy, dx + w, yy + 1), "steel")


def loading_dock(cv, x0, y0, x1, bumpers):
    dock = rect(cv, x0, y0, x1, y0 + 2)
    cv.paint(dock, "grey3")
    cv.paint(dock & (cv.yy >= y0 + 1), "steel_dk")
    for bx in bumpers:
        cv.paint(rect(cv, bx, y0, bx + 1, y0 + 2), "yellow")


def plot(cv, x0, y0, x1, y1, cost):
    """An unbuilt track cell: a staked dirt plot with its price board."""
    p = rect(cv, x0 + 2, y0 + 2, x1 - 2, y1 - 2)
    cv.paint(p, "sand_dk")
    cv.paint(p & ~erode(p, 1), "sand_wet")
    for sx, sy in ((x0 + 2, y0 + 2), (x1 - 3, y0 + 2), (x0 + 2, y1 - 4), (x1 - 3, y1 - 4)):
        cv.blit(sx, sy, ["r", "w", "w"], {"r": "red", "w": "wood_dk"})
    s = f"${cost}"
    tw = len(s) * 6 - 1
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    bx0, by0 = cx - tw // 2 - 3, cy - 7
    raised(cv, bx0, by0, bx0 + tw + 5, by0 + 10, by0 + 11, "white", "grey3")
    text(cv, s, bx0 + 3, by0 + 2, "ink")
    for px in (bx0 + 2, bx0 + tw + 2):
        cv.blit(px, by0 + 12, ["w", "w"], {"w": "wood_dk"})


ICON_F = ["k......", "kk..k..", "kkk.kk.", "kkkkkkk", "kkkkkkk"]
ICON_H = ["...k...", "..kkk..", "...k...", "k..k..k", ".kkkkk."]


def panel(cv, player, th, cash, loans, f_use, h_use, g):
    panel_base(cv, player, th, g)
    panel_values(cv, cash, loans, f_use, h_use, g)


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

START = dict(factories=("red",), warehouses=1, factory={2: ("red",)}, harbor={}, cash=20, loans=0)
MIDGAME = dict(factories=("red", "blue", "yellow", "green"), warehouses=3,
               factory={4: ("red",), 3: ("blue", "blue", "green"), 2: ("yellow",), 1: ("red", "yellow", "green")},
               harbor={6: ("green",), 4: ("white", "red")}, cash=14, loans=1)
SHIPS = (("teal", ()), ("black", ((0, "red"), (1, "white"))))
BOLLARDS = [sx - 3 for sx in SHIP_X] + [SHIP_X[-1] + SHIP_L + 1]
THEMES = {
    "orange": dict(name="UNITED MISCELLANY", warehouse="gable", roof=("orange", "orange_dk", "sand_lt"), wall="sand",
                   ground=("sand", "sand_dk", "sand_lt", 18, 10, 0.18), apron="planks", edge="timber",
                   road=("asphalt", "white"), floor="grey1", paint="orange", accent="white", court="grey1",
                   smoke="grey1"),
    "purple": dict(name="KRAKEN GLOBAL", warehouse="glass", roof=("purple", "purple_dk", "grey1"), wall="grey1",
                   ground=("steel", "steel_dk", "steel", 44, 26, 0.0), apron="concrete", edge="cope",
                   road=("asphalt_dk", "white"), floor="asphalt", paint="white", accent="purple", court="steel_dk",
                   smoke="grey1"),
    "teal": dict(name="PORT N STUFF", warehouse="vault", roof=("teal", "teal_dk", "shallow_lt"), wall="wood_lt",
                 ground=("grey2", "grey3", "grey1", 12, 8, 0.22), apron="planks", edge="timber",
                 road=("asphalt", "sand_lt"), floor="planks", paint="teal", accent="white", court="grey2",
                 smoke="grey1"),
    "pink": dict(name="SAINT KRILL", warehouse="hub", roof=("pink", "pink_dk", "white"), wall="white",
                 ground=("white", "grey1", "white", 52, 40, 0.0), apron="concrete", edge="cope",
                 road=("asphalt", "pink"), floor="grey1", paint="pink", accent="white", court="grey2",
                 smoke="white"),
    "black": dict(name="BLACKREEF", warehouse="bunker", roof=("asphalt", "asphalt_dk", "red"), wall="steel_dk",
                  ground=("asphalt", "asphalt_dk", "steel_dk", 30, 20, 0.12), apron="steel", edge="rocks",
                  road=("asphalt_dk", "red"), floor="steel_dk", paint="red", accent="yellow", court="asphalt_dk",
                  smoke="asphalt"),
}


def planks(cv, mask, base="wood_lt", seam="wood", ph=4, seed=5):
    """Timber decking: boards running east-west, a seam every `ph` rows, butt joints staggered."""
    cv.paint(mask, base)
    rng = RNG(seed)
    ys = np.where(mask.any(1))[0]
    if not len(ys):
        return
    for y in range(ys[0], ys[-1] + 1):
        if (y - ys[0]) % ph == ph - 1:
            cv.a[y][mask[y]] = M[seam]
        elif (y - ys[0]) % ph == 0:
            x = int(rng.integers(0, 22))
            while x < W:
                if mask[y, x]:
                    for k in range(ph - 1):
                        if y + k < H and mask[y + k, x]:
                            cv.a[y + k, x] = M[seam]
                x += int(rng.integers(22, 40))


def stains(cv, mask, seed, n, colour):
    rng = RNG(seed)
    ys, xs = np.where(mask)
    for _ in range(n):
        i = int(rng.integers(0, len(xs)))
        x, y = xs[i], ys[i]
        blob = rect(cv, x - 1, y, x + 2 + int(rng.integers(0, 2)), y + 2) & mask
        cv.paint(blob, colour)


def hatch(cv, mask, colour, period=4):
    cv.paint(mask & (((cv.xx + cv.yy).astype(int) % period) < 2), colour)


def ground(cv, th, g):
    x0, y0, x1, y1 = g.LAND
    land = rect(cv, x0, y0, x1, y1)
    face = rect(cv, x0, g.FACE[0], x1, g.FACE[1])
    pier = rect(cv, *g.PIER) if g.flip else np.zeros_like(land)
    pier_face = rect(cv, g.PIER[0], g.PIER[3], g.PIER[2], g.PIER[3] + 2) if g.flip else pier
    whole = land | face | pier | pier_face
    cv.shade(shift(whole, 2, 2) & ~whole)
    if g.flip:                                                # harbour wall in the quay's own material
        top_c, low_c = {"timber": ("wood", "wood_dk"), "rocks": ("steel_dk", "asphalt_dk")}.get(th["edge"], ("grey3", "steel_dk"))
        for m in (face, pier_face):
            cv.paint(m, top_c)
            cv.paint(m & ~shift(m, 0, -1), low_c)
    else:
        cv.paint(face, "grey3" if th["edge"] != "rocks" else "steel_dk")
        cv.paint(rect(cv, x0, g.FACE[1] - 1, x1, g.FACE[1]), "steel_dk" if th["edge"] != "rocks" else "asphalt_dk")
    base, joint, alt, sw, sh, p_alt = th["ground"]
    gnd = slabs(W, H, base, joint, alt, sw, sh, 7, p_alt)
    cv.a[land] = gnd[land]
    if th["name"] == "BLACKREEF":
        stains(cv, land, 13, 22, "asphalt_dk")
    far = rect(cv, x0, y0, x1, y0 + 1) if g.flip else rect(cv, x0, y1 - 1, x1, y1)
    cv.paint(rect(cv, x0, y0, x0 + 1, y1) | rect(cv, x1 - 1, y0, x1, y1) | far, "ink")
    # apron (and the pier, when the quay is at the bottom)
    a0, a1 = g.APRON
    ap = rect(cv, x0, a0, x1, a1) | pier
    if th["apron"] == "planks":
        planks(cv, ap, seed=3)
        cv.paint(rect(cv, x0, g.BACK, x1, g.BACK + 1), "wood_dk")
    elif th["apron"] == "steel":
        cv.paint(ap, "steel_dk")
        for px in range(x0 + 10, x1, 16):
            cv.paint(rect(cv, px, a0, px + 1, a1), "asphalt")
        cv.paint(rect(cv, x0, g.BACK, x1, g.BACK + 1), "asphalt_dk")
    else:
        cv.paint(ap, "grey1" if th["name"] != "KRAKEN GLOBAL" else "grey2")
        cv.paint(rect(cv, x0, g.BACK, x1, g.BACK + 1), "grey3")
    if g.flip:                                                # the pier's sides
        cv.paint(rect(cv, g.PIER[0], a1, g.PIER[0] + 1, g.PIER[3]) | rect(cv, g.PIER[2] - 1, a1, g.PIER[2], g.PIER[3]), "ink")
    # quay edge
    if g.flip:
        edge = rect(cv, g.PIER[2], g.EDGE, x1, g.EDGE + 1) | rect(cv, x0, g.PIER[3] - 1, g.PIER[2], g.PIER[3])
    else:
        edge = rect(cv, x0, g.EDGE, x1, g.EDGE + 1)
    if th["edge"] == "timber":
        cv.paint(edge, "wood_dk")
        for px in range(x0 + 2, x1 - 1, 7):                   # pile heads
            if g.flip:
                py = g.FACE[0] if px >= g.PIER[2] else g.PIER[3]
                cv.blit(px, py, ["kk", "kk"], {"k": "wood_dk"}, shadow=())
            else:
                cv.blit(px, g.EDGE - 1, ["kk"], {"k": "wood_dk"}, shadow=())
    elif th["edge"] == "rocks":
        cv.paint(edge, "asphalt_dk")
    else:
        cv.paint(edge, "white")
        if th["accent"] in ("purple", "pink"):
            inner = shift(edge, 0, -1) if g.flip else shift(edge, 0, 1)
            cv.paint(inner, th["accent"] if th["name"] == "KRAKEN GLOBAL" else "grey1")
    # roads
    rb, rm = th["road"]
    ly0, ly1 = g.LANES
    lanes = rect(cv, LANE_L[0], ly0, LANE_L[1], ly1) | rect(cv, LANE_R[0], ly0, LANE_R[1], ly1)
    trunk = rect(cv, LANE_L[0], g.ROAD[0], LANE_R[1], g.ROAD[1])
    cv.paint(lanes | trunk, rb)
    mid = (g.ROAD[0] + g.ROAD[1]) / 2
    cv.paint(trunk & (np.abs(cv.yy - mid) < 0.6) & ((cv.xx.astype(int) // 3) % 2 == 0)
             & (cv.xx > LANE_L[1] + 1) & (cv.xx < LANE_R[0] - 1), rm)
    for lx0, lx1 in (LANE_L, LANE_R):                         # stop lines where the lanes meet the road
        for yy in (g.ROAD[0] - 2, g.ROAD[1] + 1):
            cv.paint(rect(cv, lx0 + 1, yy, lx1 - 1, yy + 1), rm)
    kerb = "grey3" if th["name"] not in ("BLACKREEF", "KRAKEN GLOBAL") else "asphalt_dk"
    cv.paint(rect(cv, LOTS_X[0], g.ROAD[0] - 1, LOTS_X[1], g.ROAD[0]) | rect(cv, LOTS_X[0], g.ROAD[1], LOTS_X[1], g.ROAD[1] + 1), kerb)
    return land

def coast(cv, th, land, g):
    """What meets the water along the board's sides (the 4 px of open water beside the land)."""
    x0, y0, x1, y1 = g.LAND
    if th["edge"] == "rocks":                                 # Blackreef: jagged reef rocks
        rng = RNG(41)
        for x, ys in ((x0 - 4, range(y0 + 3, y1 - 2, 7)), (x1, range(y0 + 6, y1 - 2, 7))):
            for y in ys:
                cv.blit(x, y + int(rng.integers(-1, 2)), ci.ROCK_SMALL,
                        {"k": "ink", "l": "steel", "g": "steel_dk", "s": "asphalt_dk"}, shadow=())
    elif th["edge"] == "timber":                               # timber piles along the sides
        for y in range(y0 + 4, y1, 8):
            for x in (x0 - 1, x1):
                cv.blit(x, y, ["k", "w"], {"k": "wood_dk", "w": "wood"}, shadow=())


def compound(cv, th, x0, w, head, yd, price, slots, cargo):
    """A painted cargo compound: its own floor, a painted boundary with corner brackets, a hatched
    loading strip under the price board; containers stand in rows on it."""
    compound_floor(cv, th, x0, w, head, yd, price)
    for slot, c in zip(slots, cargo):
        lot_container(cv, x0, yd, slot, c)


def lot_container(cv, x0, yd, slot, colour):
    cv.blit(x0 + slot[0], yd[0] + slot[1], ci.CONTAINER, ci.container(colour), shadow=((1, 1),))


def compound_floor(cv, th, x0, w, head, yd, price):
    """The compound without its containers."""
    pad = rect(cv, x0, head[1] - 2, x0 + w, yd[1])
    cv.shade(shift(pad, 1, 1) & ~pad)
    if th["floor"] == "planks":
        planks(cv, pad, seed=x0)
    else:
        cv.paint(pad, th["floor"])
    inner = erode(pad, 1)
    cv.paint(pad & ~inner, "ink" if th["floor"] in ("asphalt", "steel_dk") else "grey3")
    line = inner & ~erode(inner, 1)
    cv.paint(line, th["paint"])
    px0, py0, px1, py1 = x0 + 1, head[1] - 1, x0 + w - 1, yd[1] - 1
    for cx, cy, dx, dy in ((px0, py0, 1, 1), (px1 - 1, py0, -1, 1), (px0, py1 - 1, 1, -1), (px1 - 1, py1 - 1, -1, -1)):
        for k in range(4):
            cv.a[cy, cx + dx * k] = M[th["accent"]]
            cv.a[cy + dy * k, cx] = M[th["accent"]]
    hatch(cv, rect(cv, x0 + 3, head[1] + 1, x0 + w - 3, head[1] + 3), th["paint"])
    s = f"${price}"
    tw = len(s) * 6 - 1
    bx0 = x0 + (w - tw - 6) // 2 + 1
    raised(cv, bx0, head[0], bx0 + tw + 5, head[1] - 1, head[1], "asphalt_dk", "ink")
    text(cv, s, bx0 + 3, head[0] + 1, "yellow")


def forecourt(cv, th, x0, y0, x1, y1):
    f = rect(cv, x0 + 1, y0 + 1, x1 - 1, y1 - 1)
    cv.paint(f, th["court"])
    cv.paint(f & ~erode(f, 1), "ink" if th["court"] in ("asphalt_dk", "steel_dk") else "grey3")


def warehouse(cv, x0, y0, th):
    lit, dark, ridge = th["roof"]
    style = th["warehouse"]
    if style == "gable":          # terracotta gables over stucco; striped awnings over the doors
        gable(cv, x0 + 2, x0 + 30, y0 + 2, y0 + 6, y0 + 10, y0 + 17, lit, dark, th["wall"], ridge)
        for rx in range(x0 + 5, x0 + 30, 6):                    # ridge tiles
            cv.a[y0 + 6, rx] = M["orange_dk"]
        doors(cv, (x0 + 5, x0 + 19), y0 + 13, 8, y0 + 17)
        for ax in (x0 + 4, x0 + 18):
            for i in range(10):
                cv.paint(rect(cv, ax + i, y0 + 11, ax + i + 1, y0 + 13), "white" if (i // 2) % 2 else "orange")
            cv.paint(rect(cv, ax, y0 + 13, ax + 10, y0 + 14), "ink")
        loading_dock(cv, x0 + 3, y0 + 17, x0 + 29, (x0 + 4, x0 + 13, x0 + 18, x0 + 27))
    elif style == "glass":        # dark parapet roof, skylight ribbon, full glass curtain front, purple fin
        raised(cv, x0 + 2, y0 + 2, x0 + 30, y0 + 9, y0 + 17, dark, "crest")
        cv.paint(rect(cv, x0 + 2, y0 + 2, x0 + 30, y0 + 3), ridge)
        cv.paint(rect(cv, x0 + 5, y0 + 5, x0 + 27, y0 + 7), "shallow")
        for gx in range(x0 + 4, x0 + 30, 4):
            cv.paint(rect(cv, gx, y0 + 9, gx + 1, y0 + 17), "deep")
        cv.paint(rect(cv, x0 + 2, y0 + 12, x0 + 30, y0 + 13), "deep")
        for k in range(3):                                      # sky reflection
            cv.paint(rect(cv, x0 + 6 + k, y0 + 10 + k, x0 + 7 + k, y0 + 11 + k), "shallow_lt")
        cv.paint(rect(cv, x0 + 2, y0 + 9, x0 + 4, y0 + 17), lit)
        doors(cv, (x0 + 13,), y0 + 13, 9, y0 + 17)
        loading_dock(cv, x0 + 3, y0 + 17, x0 + 29, (x0 + 12, x0 + 22))
    elif style == "vault":        # weathered barrel-vault on a plank shed, rust streaks, a gull
        raised(cv, x0 + 2, y0 + 2, x0 + 30, y0 + 11, y0 + 17, lit, th["wall"])
        cv.paint(rect(cv, x0 + 2, y0 + 2, x0 + 30, y0 + 4), ridge)
        cv.paint(rect(cv, x0 + 2, y0 + 8, x0 + 30, y0 + 11), dark)
        for rx in range(x0 + 6, x0 + 30, 7):
            cv.paint(rect(cv, rx, y0 + 2, rx + 1, y0 + 11), dark)
        for rx in (x0 + 9, x0 + 24):
            cv.paint(rect(cv, rx, y0 + 8, rx + 1, y0 + 11), "wood")
        for px in range(x0 + 4, x0 + 30, 5):
            cv.paint(rect(cv, px, y0 + 11, px + 1, y0 + 17), "wood")
        cv.paint(rect(cv, x0 + 11, y0 + 12, x0 + 21, y0 + 17), "wood_dk")
        cv.paint(rect(cv, x0 + 16, y0 + 12, x0 + 17, y0 + 17), "ink")
        loading_dock(cv, x0 + 3, y0 + 17, x0 + 29, ())
        cv.blit(x0 + 20, y0 + 1, ["ww", "kw"], {"w": "white", "k": "ink"}, shadow=())
    elif style == "hub":          # clean parcel hub: striped flat roof, roof conveyor, four dock doors
        raised(cv, x0 + 2, y0 + 2, x0 + 30, y0 + 10, y0 + 17, "white", th["wall"])
        cv.paint(rect(cv, x0 + 2, y0 + 4, x0 + 30, y0 + 5), lit)
        cv.paint(rect(cv, x0 + 6, y0 + 6, x0 + 26, y0 + 8), "steel")
        for bx in (x0 + 9, x0 + 16, x0 + 22):
            cv.paint(rect(cv, bx, y0 + 6, bx + 2, y0 + 8), "sand_dk")
        cv.paint(rect(cv, x0 + 2, y0 + 10, x0 + 30, y0 + 11), lit)
        doors(cv, (x0 + 4, x0 + 11, x0 + 18, x0 + 25), y0 + 12, 4, y0 + 17)
        loading_dock(cv, x0 + 3, y0 + 17, x0 + 29, (x0 + 9, x0 + 16, x0 + 23))
    else:                         # dark sawtooth bunker, razor wire, red lamps, one armoured door
        raised(cv, x0 + 2, y0 + 3, x0 + 30, y0 + 11, y0 + 17, lit, th["wall"])
        for tx in range(x0 + 2, x0 + 30, 5):
            cv.paint(rect(cv, tx + 3, y0 + 3, tx + 5, y0 + 11), dark)
            cv.paint(rect(cv, tx + 4, y0 + 3, tx + 5, y0 + 11), "ink")
        for wx in range(x0 + 2, x0 + 30):
            cv.a[y0 + 1 + (wx % 2), wx] = M["steel"]
        for lx in (x0 + 2, x0 + 29):
            cv.paint(rect(cv, lx, y0 + 3, lx + 1, y0 + 4), ridge)
        doors(cv, (x0 + 11,), y0 + 12, 10, y0 + 17)
        cv.paint(rect(cv, x0 + 11, y0 + 12, x0 + 21, y0 + 13), "red")
        loading_dock(cv, x0 + 3, y0 + 17, x0 + 29, ())


STALL = ["kkkkkkkkkkkk",
         "kaabbaabbaak",
         "kaabbaabbaak",
         "kddbbddbbddk",
         ".k........k.",
         ".kkkkkkkkkk.",
         ".kgygygygyk.",
         ".kllllllllk.",
         ".kkkkkkkkkk."]
CRATE = ["kkkkkk", "klllwk", "kwwwwk", "kkkkkk"]
BARREL = [".kkk.", "kdsdk", "kdddk", ".kkk."]
FISHBOX = ["kkkkk", "kcwck", "kwwwk", "kkkkk"]
PARCEL = ["kkkk", "kllk", "kwwk", "kkkk"]
DRUM = [".kkk.", "krrrk", "kdddk", "krrrk", ".kkk."]
GULL = ["w...w", ".wkw."]
OCTO = ["..kkkkk..",
        ".koooook.",
        "kowooowok",
        "koooooook",
        ".kdddddk.",
        "kokokokok",
        "k.k.k.k.k"]
FORKLIFT = ["..kkkk",
            "..kppk",
            "kkkppk",
            "k.kkkk",
            "k.k..k"]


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


def quay_fittings(cv, th, g):
    """Fenders on the quay face and bollards on the apron at every berth."""
    for sx in SHIP_X:
        for fx in (sx + 8, sx + 20, sx + 32):
            fc = {"k": "ink", "s": "asphalt" if th["name"] != "SAINT KRILL" else "pink_dk"}
            cv.blit(fx, g.FENDER_Y, ["kkkk", "kssk"], fc, shadow=())
    for bx in BOLLARDS:
        cv.blit(bx, g.BOLLARD_Y, [".k.", "ksk", ".k."], {"k": "ink", "s": "steel" if th["name"] != "BLACKREEF" else "red"},
                shadow=((1, 1),))

def landmarks(cv, th, g):
    """Left quay corner: no berth in front of it (berth 1 starts at x 23), so tall landmarks stand here, rising
    over open water (quay on top) or standing on a pier (quay at the bottom). Right corner: berth 4 is in
    front of it, so only low goods and gear, on the apron. A and R anchor the two corners."""
    n = th["name"]
    A, R = g.AL, g.AR
    if n == "UNITED MISCELLANY":
        cv.blit(5, A - 4, STALL, {"k": "ink", "a": "orange", "b": "white", "d": "orange_dk", "g": "orange",
                                  "y": "yellow", "l": "wood_lt"}, shadow=((1, 1), (2, 1)))
        cv.blit(15, A + 4, CRATE, {"k": "ink", "l": "wood_lt", "w": "wood"})
        for x, y in ((181, R + 3), (187, R + 3), (184, R)):
            cv.blit(x, y, CRATE, {"k": "ink", "l": "wood_lt", "w": "wood"})
        for x in (194, 199):
            cv.blit(x, R + 3, BARREL, {"k": "ink", "d": "wood_lt", "s": "steel"})
    elif n == "KRAKEN GLOBAL":
        raised(cv, 6, A - 17, 21, A - 13, A + 7, "purple_dk", "crest")          # the glass tower: headquarters
        cv.paint(rect(cv, 6, A - 17, 21, A - 16), "purple")
        for y in range(A - 10, A + 7, 3):
            cv.paint(rect(cv, 6, y, 21, y + 1), "deep")
        for x in (9, 13, 17):
            cv.paint(rect(cv, x, A - 13, x + 1, A + 7), "deep")
        for k in range(6):
            cv.paint(rect(cv, 7 + k, A - 11 + k * 2, 8 + k, A - 9 + k * 2), "shallow_lt")
        cv.paint(rect(cv, 6, A - 13, 21, A - 11), "purple")
        cv.paint(rect(cv, 11, A + 3, 16, A + 7), "ink")
        raised(cv, 186, R + 5, 200, R + 7, R + 8, "grey1", "grey3")    # the octopus on its plinth
        cv.blit(189, R, OCTO[:5] + [OCTO[6]], {"k": "ink", "o": "purple", "d": "purple_dk", "w": "white"},
                shadow=((1, 1), (2, 1)))
    elif n == "PORT N STUFF":
        cv.blit(5, A - 4, STALL, {"k": "ink", "a": "teal", "b": "white", "d": "teal_dk", "g": "crest",
                                  "y": "white", "l": "wood"}, shadow=((1, 1), (2, 1)))
        cv.blit(17, A + 4, FISHBOX, {"k": "ink", "c": "crest", "w": "white"})
        cv.paint(rect(cv, 182, R, 183, R + 8) | rect(cv, 197, R, 198, R + 8), "wood_dk")   # net rack
        cv.paint(rect(cv, 182, R, 198, R + 1), "wood_dk")
        net = rect(cv, 183, R + 1, 197, R + 6)
        cv.paint(net & (((cv.xx.astype(int) + cv.yy.astype(int)) % 3) == 0), "green_dk")
        cv.paint(rect(cv, 183, R + 5, 197, R + 6), "green_dk")
        cv.blit(200, R + 4, FISHBOX, {"k": "ink", "c": "crest", "w": "white"})
        for gx, gy in ((6, A - 16), (14, A - 13)):
            cv.blit(gx, gy, GULL, {"w": "white", "k": "ink"}, shadow=())
    elif n == "SAINT KRILL":
        for x, y in ((5, A + 3), (10, A + 3), (7, A)):
            cv.blit(x, y, PARCEL, {"k": "ink", "l": "sand_lt", "w": "sand_dk"})
        cv.blit(15, A + 2, FORKLIFT, {"k": "ink", "p": "pink"})
        belt = rect(cv, 179, R + 4, 194, R + 7)                    # conveyor feeding the quay
        cv.paint(dilate(belt, 1) & ~belt, "ink")
        cv.paint(belt, "steel")
        cv.paint(rect(cv, 179, R + 6, 194, R + 7), "steel_dk")
        for bx in (181, 187):
            cv.blit(bx, R + 3, PARCEL, {"k": "ink", "l": "sand_lt", "w": "sand_dk"}, shadow=())
        raised(cv, 193, R + 1, 202, R + 3, R + 8, "pink", "white")
        cv.paint(rect(cv, 195, R + 4, 200, R + 8), "ink")
    else:
        for lx in (8, 16):                                            # watchtower with its red lamp
            cv.paint(rect(cv, lx, A - 9, lx + 1, A + 7), "steel_dk")
        for y in (A - 4, A + 2):
            cv.paint(rect(cv, 8, y, 17, y + 1), "steel_dk")
        raised(cv, 6, A - 16, 19, A - 13, A - 8, "ink", "asphalt_dk")
        cv.paint(rect(cv, 8, A - 12, 17, A - 10), "red")
        cv.paint(rect(cv, 12, A - 18, 13, A - 16), "red")
        for x in (182, 187, 192):
            cv.blit(x, R + 2, DRUM, {"k": "ink", "r": "red", "d": "red_dk"})
        cv.blit(199, R + 1, ["k", "r", "k", "k", "k", "k"], {"k": "ink", "r": "red"})


def fences(cv, th, g):
    if th["name"] != "BLACKREEF":
        return
    x0, y0, x1, y1 = g.LAND
    ys = range(y0 + 1, g.APRON[0] - 1) if g.flip else range(g.APRON[1] + 1, y1 - 1)
    for x in (x0, x1 - 1):                    # razor wire on the land's outer edge
        for y in ys:
            cv.a[y, x] = M["ink"] if y % 5 == 0 else M["steel_dk"]


def step(cv, name, kind, fn):
    """Draw one element and record what it painted: its own pixels, and the shadow it cast."""
    layers.record(cv, name, kind, fn)


def reserved(cv, state, ships, g):
    """Footprints that belong to the game, whether drawn yet or not."""
    zones = [("panel", rect(cv, *g.PANEL))]
    zones += [(f"factory cell {i}", rect(cv, F_TRACK[0], y0, F_TRACK[1], y1)) for i, (y0, y1) in enumerate(g.F_CELLS)]
    zones += [(f"warehouse cell {i}", rect(cv, W_TRACK[0], y0, W_TRACK[1], y1)) for i, (y0, y1) in enumerate(g.W_CELLS)]
    zones += [(f"harbor ${p}", rect(cv, x0, g.H_HEAD[0] - 1, x0 + 24, g.H_YARD[1])) for x0, p in zip(H_LOTS, H_PRICES)]
    zones += [(f"factory ${p}", rect(cv, x0, g.F_HEAD[0] - 1, x0 + 30, g.F_YARD[1])) for x0, p in zip(F_LOTS, F_PRICES)]
    b0, b1 = g.berth()
    zones += [(f"berth {i + 1}", rect(cv, sx - 1, b0, sx + SHIP_L + 2, b1)) for i, sx in enumerate(SHIP_X)]
    ly0, ly1 = g.LANES
    zones += [("roads", rect(cv, LANE_L[0], ly0, LANE_L[1], ly1) | rect(cv, LANE_R[0], ly0, LANE_R[1], ly1)
               | rect(cv, LANE_L[0], g.ROAD[0], LANE_R[1], g.ROAD[1]))]
    return zones

def check(cv, zones):
    """Overlaps: scenery may not touch the game, the roads, the quay fittings or other scenery (its shadow
    may fall on ground and roads, not on game pieces); quay fittings may not touch the game."""
    problems = []
    decor = [(n, own, sh) for n, k, own, sh in cv.log if k == "decor"]
    infra = [(n, own, sh) for n, k, own, sh in cv.log if k == "infra"]
    for n, own, sh in decor:
        for zn, z in zones:
            if (own & z).any():
                problems.append(f"{n} overlaps {zn} ({int((own & z).sum())} px)")
            elif (sh & z).any() and zn not in ("roads",) and not zn.startswith("berth"):
                problems.append(f"{n} casts shadow on {zn}")
        for m, own2, _ in infra:
            if (own & own2).any():
                problems.append(f"{n} overlaps {m}")
        for m, own2, _ in decor:
            if m != n and (own & own2).any() and n < m:
                problems.append(f"{n} overlaps {m}")
    zd = dict(zones)
    for n, k, own, _ in cv.log:                               # every game piece stays inside its own cell
        if k == "game" and (own & ~zd[n]).any():
            problems.append(f"{n} spills out of its cell ({int((own & ~zd[n]).sum())} px)")
    for n, own, _ in infra:
        for zn, z in zones:
            if zn.startswith("berth") or zn == "roads":
                continue
            if (own & z).any():
                problems.append(f"{n} overlaps {zn}")
    return problems


def steps(player, state, ships=(), quay="top"):
    """The board in drawing order. Live steps are the game's: track cells (a building or a staked plot),
    containers on the lots, the panel's numbers, and each docked ship with its gangway, holds and lines."""
    th, g = THEMES[player], GEO[quay]
    out = [Step("ground", lambda cv: ground(cv, th, g)),
           Step("coast", lambda cv: coast(cv, th, None, g), log="decor"),
           Step("quay fittings", lambda cv: quay_fittings(cv, th, g), log="infra")]
    built = state["factories"]
    for i in range(4):
        colour = built[i] if i < len(built) else None
        out.append(Step(f"factory cell {i}", lambda cv, i=i, c=colour: factory_cell(cv, th, g, i, c),
                        live=("factory", i, colour), group="factory", log="game"))
    for i in range(5):
        up = i < state["warehouses"]
        out.append(Step(f"warehouse cell {i}", lambda cv, i=i, up=up: warehouse_cell(cv, th, g, i, up),
                        live=("warehouse", i, up), group="warehouse", log="game"))
    for side, xs, prices, w, head, yard, slots in (("harbor", H_LOTS, H_PRICES, 24, g.H_HEAD, g.H_YARD, H_SLOTS),
                                                    ("factory", F_LOTS, F_PRICES, 30, g.F_HEAD, g.F_YARD, F_SLOTS)):
        for x0, price in zip(xs, prices):
            name = f"{side} ${price}"
            out.append(Step(name, lambda cv, x0=x0, w=w, head=head, yard=yard, price=price:
                            compound_floor(cv, th, x0, w, head, yard, price), log="game"))
            for k, c in enumerate(state[side].get(price, ())):
                out.append(Step(name, lambda cv, x0=x0, yard=yard, slot=slots[k], c=c: lot_container(cv, x0, yard, slot, c),
                                live=("lot", side, price, k, c), log="game"))
    out += [Step("fence", lambda cv: fences(cv, th, g), log="decor"),
            Step("landmarks", lambda cv: landmarks(cv, th, g), log="decor"),
            Step("panel", lambda cv: panel_base(cv, player, th, g))]
    f_use = (sum(len(v) for v in state["factory"].values()), 2 * len(built))
    h_use = (sum(len(v) for v in state["harbor"].values()), state["warehouses"])
    out.append(Step("panel values", lambda cv: panel_values(cv, state["cash"], state["loans"], f_use, h_use, g),
                    live=("panel", state["cash"], state["loans"], f_use, h_use)))
    for b, (p, load) in berths(ships):
        out += berth_steps(b, SHIP_X[b], p, load, g)
    return out


def berths(ships):
    """(berth, (player, cargo)) for docked ships: a list fills the berths from the west, a dict names them."""
    return sorted(ships.items()) if isinstance(ships, dict) else list(enumerate(ships))


def berth_steps(b, sx, player, load, g):
    """A docked ship: the gangway under it, the ship, its holds, then the mooring lines and the ramp's top."""
    group = f"berth {b}"
    out = [Step(f"gangway {sx}", lambda cv: gangway(cv, sx, g), live=("gangway", b), group=group, log="infra"),
           Step(f"ship {b}", lambda cv: cv.blit_pixels(ship_pixels(sx, g.SHIP_Y, player), shadow=((1, 1), (1, 2))),
                live=("ship", b, player), group=group)]
    out += hold_steps(sx, g.SHIP_Y, load, ("hold", b), group)
    out.append(Step(f"mooring lines {sx}", lambda cv: (moor(cv, sx, g), gangway_top(cv, sx, g)),
                    live=("moorings", b), group=group, log="infra"))
    return out


def hold_steps(x, y, load, key, group=None):
    """A ship's cargo, one container per hold section, each its own piece."""
    return [Step(f"{key} hold {h}", lambda cv, h=h, c=c: cv.blit_pixels(hold_pixels(x, y, h, c), shadow=()),
                 live=(*key, h, c), group=group) for h, c in load]


def factory_cell(cv, th, g, i, colour):
    """Factories fill their 24-row cells to the forecourt's edge; an unbuilt cell is a staked plot."""
    y0, y1 = g.F_CELLS[i]
    if colour is None:
        plot(cv, F_TRACK[0], y0, F_TRACK[1], y1, F_COSTS[i])
    else:
        forecourt(cv, th, F_TRACK[0], y0, F_TRACK[1], y1)
        factory(cv, F_TRACK[0], y0, colour, th)


def warehouse_cell(cv, th, g, i, built):
    y0, y1 = g.W_CELLS[i]
    if built:
        forecourt(cv, th, W_TRACK[0], y0, W_TRACK[1], y1)
        warehouse(cv, W_TRACK[0], y0 - 1, th)
    else:
        plot(cv, W_TRACK[0], y0, W_TRACK[1], y1, W_COSTS[i])


def build(bg, player, state, ships=(), quay="top"):
    """Every step in order on one canvas, with the overlap check's findings in `cv.problems`."""
    cv = Canvas(bg)
    cv.log = []
    layers.run(cv, steps(player, state, ships, quay))
    cv.problems = check(cv, reserved(cv, state, ships, GEO[quay]))
    return cv


def gangway_top(cv, sx, g):
    """The ramp's top end rests on the ship's deck beside the bridge."""
    y = g.SHIP_Y + (1 if g.flip else 11)
    cv.paint(rect(cv, sx + 2, y, sx + 6, y + 2), "grey1")
    cv.paint(rect(cv, sx + 1, y, sx + 2, y + 2) | rect(cv, sx + 6, y, sx + 7, y + 2), "ink")


def render(player="orange", state=MIDGAME, ships=SHIPS, seed=1, quay="top"):
    """The board cell at 1x on its own water, snapped to the palette."""
    bg = water(640, 360, seed=seed, pal=dict(DEEP, dark=DEEP["base"], deeper=DEEP["base"]), density=22)[..., :3].copy()
    bg = np.array(snap(Image.fromarray(bg, "RGB")).convert("RGB"))[184:184 + H, 0:W].copy()
    return snap(Image.fromarray(build(bg, player, state, ships, quay).a, "RGB"))


CELL = (W, H)
