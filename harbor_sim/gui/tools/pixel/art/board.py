

"""A player board on the 640x360 grid: one 213x160 cell (approved by the user 2026-12-21).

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
from .ship import ship_pixels


Canvas, dilate, erode, shift = ci.Canvas, ci.dilate, ci.erode, ci.shift
rect, raised, text, slabs = ob.rect, ob.raised, ob.text, ob.slabs
W, H = 213, 160
LAND = (4, 19, 209, 156)
APRON = (19, 28)
SHIP_X = (24, 70, 116, 162)
F_TRACK = (5, 38)
LANE_L = (38, 45)
LOTS_X = (45, 170)
LANE_R = (170, 177)
W_TRACK = (177, 208)
F_CELLS = [(30 + i * 25, 30 + (i + 1) * 25) for i in range(4)]
W_CELLS = [(30 + i * 20, 30 + (i + 1) * 20) for i in range(5)]
H_HEAD, H_YARD = (29, 37), (37, 68)
ROAD = (69, 78)
F_HEAD, F_YARD = (79, 87), (87, 130)
VERGE = (130, 131)
PANEL = (6, 132, 207, 155)
H_LOTS = [45 + i * 25 for i in range(5)]
F_LOTS = [46 + i * 31 for i in range(4)]
H_PRICES, F_PRICES = (6, 5, 4, 3, 2), (4, 3, 2, 1)
W_COSTS, F_COSTS = (0, 4, 5, 6, 7), (0, 6, 9, 12)
H_SLOTS = [(1 + c * 12, 3 + r * 10) for r in range(3) for c in range(2)]
F_SLOTS = [(4 + c * 12, 3 + r * 10) for r in range(4) for c in range(2)]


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
        cv.blit(x0 + 29, y0, [".gg", "gwwg", ".gg"], {"g": "grey1", "w": "white"}, shadow=())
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


def panel(cv, player, th, cash, loans, f_use, h_use):
    x0, y0, x1, y1 = PANEL
    mark, _ = ob.owner(player)
    raised(cv, x0, y0, x1, y1 - 2, y1, "asphalt_dk", "ink")
    cv.paint(rect(cv, x0, y0, x1, y0 + 1), mark if player != "black" else "red")
    cv.blit(x0 + 2, y0 + 2, ["." + "w" * 17 + "."] + ["w" * 19] * 17 + ["." + "w" * 17 + "."], {"w": "white"}, shadow=())
    lg = np.array(logo(player))
    cv.blit_pixels([(x0 + 4 + i, y0 + 4 + j, tuple(int(v) for v in lg[j, i, :3]))
                    for j in range(16) for i in range(16) if lg[j, i, 3] > 0], shadow=())
    tx = x0 + 25
    text(cv, th["name"], tx, y0 + 4, "white")
    # second row: loans (two cards, red when taken), then storage used/room
    cy = y0 + 13
    text(cv, "LOAN", tx, cy, "grey2")
    for i in range(2):
        card = rect(cv, tx + 26 + i * 7, cy - 1, tx + 31 + i * 7, cy + 8)
        cv.paint(card & ~erode(card, 1), "grey3")
        if i < loans:
            cv.paint(card, "red")
            cv.paint(card & ~erode(card, 1), "red_dk")
    sx = tx + 46
    for icon, (used, room) in ((ICON_F, f_use), (ICON_H, h_use)):
        cv.blit(sx, cy + 1, icon, {"k": "grey2"}, shadow=())
        s = f"{used}/{room}"
        text(cv, s, sx + 9, cy, "white" if used < room else "red")
        sx += 9 + len(s) * 6 + 4
    text(cv, f"${cash}", x1 - 4 - (len(f"${cash}") * 12 - 2), y0 + 4, "yellow", scale=2)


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


def ground(cv, th):
    x0, y0, x1, y1 = LAND
    land = rect(cv, x0, y0, x1, y1)
    face = rect(cv, x0, y1, x1, y1 + 3)
    cv.shade(shift(land | face, 2, 2) & ~(land | face))
    cv.paint(face, "grey3" if th["edge"] != "rocks" else "steel_dk")
    cv.paint(rect(cv, x0, y1 + 2, x1, y1 + 3), "steel_dk" if th["edge"] != "rocks" else "asphalt_dk")
    base, joint, alt, sw, sh, p_alt = th["ground"]
    g = slabs(W, H, base, joint, alt, sw, sh, 7, p_alt)
    cv.a[land] = g[land]
    if th["name"] == "BLACKREEF":
        stains(cv, land, 13, 22, "asphalt_dk")
    cv.paint(rect(cv, x0, y0, x0 + 1, y1) | rect(cv, x1 - 1, y0, x1, y1) | rect(cv, x0, y1 - 1, x1, y1), "ink")
    # apron
    ap = rect(cv, x0, APRON[0], x1, APRON[1])
    if th["apron"] == "planks":
        planks(cv, ap, seed=3)
        cv.paint(rect(cv, x0, APRON[1] - 1, x1, APRON[1]), "wood_dk")
    elif th["apron"] == "steel":
        cv.paint(ap, "steel_dk")
        for px in range(x0 + 10, x1, 16):
            cv.paint(rect(cv, px, APRON[0], px + 1, APRON[1]), "asphalt")
        cv.paint(rect(cv, x0, APRON[1] - 1, x1, APRON[1]), "asphalt_dk")
    else:
        cv.paint(ap, "grey1" if th["name"] != "KRAKEN GLOBAL" else "grey2")
        cv.paint(rect(cv, x0, APRON[1] - 1, x1, APRON[1]), "grey3")
    # quay edge
    edge = rect(cv, x0, APRON[0], x1, APRON[0] + 1)
    if th["edge"] == "timber":
        cv.paint(edge, "wood_dk")
        for px in range(x0 + 2, x1 - 1, 7):
            cv.blit(px, APRON[0] - 1, ["kk"], {"k": "wood_dk"}, shadow=())
    elif th["edge"] == "rocks":
        cv.paint(edge, "asphalt_dk")
    else:
        cv.paint(edge, "white")
        if th["accent"] in ("purple", "pink"):
            cv.paint(rect(cv, x0, APRON[0] + 1, x1, APRON[0] + 2), th["accent"] if th["name"] == "KRAKEN GLOBAL" else "grey1")
    # roads
    rb, rm = th["road"]
    lanes = rect(cv, LANE_L[0], APRON[1] - 1, LANE_L[1], F_YARD[1]) | rect(cv, LANE_R[0], APRON[1] - 1, LANE_R[1], F_YARD[1])
    trunk = rect(cv, LANE_L[0], ROAD[0], LANE_R[1], ROAD[1])
    cv.paint(lanes | trunk, rb)
    mid = (ROAD[0] + ROAD[1]) / 2
    cv.paint(trunk & (np.abs(cv.yy - mid) < 0.6) & ((cv.xx.astype(int) // 3) % 2 == 0)
             & (cv.xx > LANE_L[1] + 1) & (cv.xx < LANE_R[0] - 1), rm)
    for lx0, lx1 in (LANE_L, LANE_R):                         # stop lines where the lanes meet the road
        for yy in (ROAD[0] - 2, ROAD[1] + 1):
            cv.paint(rect(cv, lx0 + 1, yy, lx1 - 1, yy + 1), rm)
    kerb = "grey3" if th["name"] not in ("BLACKREEF", "KRAKEN GLOBAL") else "asphalt_dk"
    cv.paint(rect(cv, LOTS_X[0], ROAD[0] - 1, LOTS_X[1], ROAD[0]) | rect(cv, LOTS_X[0], ROAD[1], LOTS_X[1], ROAD[1] + 1), kerb)
    return land


def coast(cv, th, land):
    """What meets the water along the board's sides (the 4 px of open water beside the land)."""
    x0, y0, x1, y1 = LAND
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
    for (sx, sy), c in zip(slots, cargo):
        cv.blit(x0 + sx, yd[0] + sy, ci.CONTAINER, ci.container(c), shadow=((1, 1),))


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


def gangway(cv, sx):
    """A boarding ramp from the apron to the ship's bridge deck."""
    g = rect(cv, sx + 2, SHIP_Y + 13, sx + 6, APRON[0] + 4)
    cv.paint(dilate(g, 1) & ~g, "ink")
    cv.paint(g, "grey1")
    for y in range(SHIP_Y + 14, APRON[0] + 4, 2):
        cv.paint(rect(cv, sx + 2, y, sx + 6, y + 1), "grey2")


def moor(cv, sx):
    """Stern and bow lines from a moored ship to the bollards either side of its berth."""
    left = max(b for b in BOLLARDS if b < sx) + 1
    right = min(b for b in BOLLARDS if b > sx) + 1
    yb = APRON[0] + 3
    for (ax, ay), (bx, by) in (((sx - 1, SHIP_Y + 9), (left, yb)), ((sx + SHIP_L, SHIP_Y + 6), (right, yb))):
        n = max(abs(bx - ax), abs(by - ay))
        for i in range(n):
            x = round(ax + (bx - ax) * i / n)
            y = round(ay + (by - ay) * i / n)
            cv.a[y, x] = M["sand_lt"] if y < APRON[0] else M["wood"]


SHIP_Y = 1


def quay(cv, th):
    """Fenders on the quay face and bollards on the apron at every berth."""
    for sx in SHIP_X:
        for fx in (sx + 8, sx + 20, sx + 32):
            fc = {"k": "ink", "s": "asphalt" if th["name"] != "SAINT KRILL" else "pink_dk"}
            cv.blit(fx, APRON[0] - 2, ["kkkk", "kssk"], fc, shadow=())
    for bx in BOLLARDS:
        cv.blit(bx, APRON[0] + 2, [".k.", "ksk", ".k."], {"k": "ink", "s": "steel" if th["name"] != "BLACKREEF" else "red"},
                shadow=((1, 1),))


def landmarks(cv, th):
    """Left quay corner: open water above it (berth 1 starts at x 23), so tall landmarks stand here.
    Right corner: berth 4 is overhead, so only low goods and gear on the apron (y 19..27)."""
    n = th["name"]
    A = APRON[0]
    if n == "UNITED MISCELLANY":
        cv.blit(5, A - 4, STALL, {"k": "ink", "a": "orange", "b": "white", "d": "orange_dk", "g": "orange",
                                  "y": "yellow", "l": "wood_lt"}, shadow=((1, 1), (2, 1)))
        cv.blit(17, A + 4, CRATE, {"k": "ink", "l": "wood_lt", "w": "wood"})
        for x, y in ((181, A + 3), (187, A + 3), (184, A)):
            cv.blit(x, y, CRATE, {"k": "ink", "l": "wood_lt", "w": "wood"})
        for x in (194, 199):
            cv.blit(x, A + 3, BARREL, {"k": "ink", "d": "wood_lt", "s": "steel"})
    elif n == "KRAKEN GLOBAL":
        raised(cv, 6, 2, 21, 6, A + 7, "purple_dk", "crest")          # the glass tower: headquarters
        cv.paint(rect(cv, 6, 2, 21, 3), "purple")
        for y in range(9, A + 7, 3):
            cv.paint(rect(cv, 6, y, 21, y + 1), "deep")
        for x in (9, 13, 17):
            cv.paint(rect(cv, x, 6, x + 1, A + 7), "deep")
        for k in range(6):
            cv.paint(rect(cv, 7 + k, 8 + k * 2, 8 + k, 10 + k * 2), "shallow_lt")
        cv.paint(rect(cv, 6, 6, 21, 8), "purple")
        cv.paint(rect(cv, 11, A + 3, 16, A + 7), "ink")
        raised(cv, 186, A + 5, 200, A + 7, A + 8, "grey1", "grey3")    # the octopus on its plinth
        cv.blit(189, A, OCTO[:5] + [OCTO[6]], {"k": "ink", "o": "purple", "d": "purple_dk", "w": "white"},
                shadow=((1, 1), (2, 1)))
    elif n == "PORT N STUFF":
        cv.blit(5, A - 4, STALL, {"k": "ink", "a": "teal", "b": "white", "d": "teal_dk", "g": "crest",
                                  "y": "white", "l": "wood"}, shadow=((1, 1), (2, 1)))
        cv.blit(17, A + 4, FISHBOX, {"k": "ink", "c": "crest", "w": "white"})
        cv.paint(rect(cv, 182, A, 183, A + 8) | rect(cv, 197, A, 198, A + 8), "wood_dk")   # net rack
        cv.paint(rect(cv, 182, A, 198, A + 1), "wood_dk")
        net = rect(cv, 183, A + 1, 197, A + 6)
        cv.paint(net & (((cv.xx.astype(int) + cv.yy.astype(int)) % 3) == 0), "green_dk")
        cv.paint(rect(cv, 183, A + 5, 197, A + 6), "green_dk")
        cv.blit(200, A + 4, FISHBOX, {"k": "ink", "c": "crest", "w": "white"})
        for gx, gy in ((6, 3), (14, 6)):
            cv.blit(gx, gy, GULL, {"w": "white", "k": "ink"}, shadow=())
    elif n == "SAINT KRILL":
        for x, y in ((5, A + 3), (10, A + 3), (7, A)):
            cv.blit(x, y, PARCEL, {"k": "ink", "l": "sand_lt", "w": "sand_dk"})
        cv.blit(15, A + 2, FORKLIFT, {"k": "ink", "p": "pink"})
        belt = rect(cv, 179, A + 4, 194, A + 7)                    # conveyor feeding the quay
        cv.paint(dilate(belt, 1) & ~belt, "ink")
        cv.paint(belt, "steel")
        cv.paint(rect(cv, 179, A + 6, 194, A + 7), "steel_dk")
        for bx in (181, 187):
            cv.blit(bx, A + 3, PARCEL, {"k": "ink", "l": "sand_lt", "w": "sand_dk"}, shadow=())
        raised(cv, 193, A + 1, 202, A + 3, A + 8, "pink", "white")
        cv.paint(rect(cv, 195, A + 4, 200, A + 8), "ink")
    else:
        for lx in (8, 16):                                            # watchtower with its red lamp
            cv.paint(rect(cv, lx, 10, lx + 1, A + 7), "steel_dk")
        for y in (15, 21):
            cv.paint(rect(cv, 8, y, 17, y + 1), "steel_dk")
        raised(cv, 6, 3, 19, 6, 11, "ink", "asphalt_dk")
        cv.paint(rect(cv, 8, 7, 17, 9), "red")
        cv.paint(rect(cv, 12, 1, 13, 3), "red")
        for x in (182, 187, 192):
            cv.blit(x, A + 2, DRUM, {"k": "ink", "r": "red", "d": "red_dk"})
        cv.blit(199, A + 1, ["k", "r", "k", "k", "k", "k"], {"k": "ink", "r": "red"})


def fences(cv, th):
    if th["name"] != "BLACKREEF":
        return
    x0, y0, x1, y1 = LAND
    for x in (x0, x1 - 1):                    # razor wire on the land's outer edge
        for y in range(APRON[1] + 1, y1 - 1):
            cv.a[y, x] = M["ink"] if y % 5 == 0 else M["steel_dk"]


SHADE_PAIRS = [(np.array(k), np.array(v)) for k, v in ci.SHADE_RGB.items()]


def step(cv, name, kind, fn):
    """Draw one element and record what it painted: its own pixels, and the shadow it cast."""
    before = cv.a.copy()
    fn()
    changed = np.any(before != cv.a, axis=-1)
    shadow = np.zeros_like(changed)
    for src, dst in SHADE_PAIRS:
        shadow |= np.all(before == src, axis=-1) & np.all(cv.a == dst, axis=-1)
    cv.log.append((name, kind, changed & ~shadow, changed & shadow))


def reserved(cv, state, ships):
    """Footprints that belong to the game, whether drawn yet or not."""
    zones = [("panel", rect(cv, *PANEL))]
    zones += [(f"factory cell {i}", rect(cv, F_TRACK[0], y0, F_TRACK[1], y1)) for i, (y0, y1) in enumerate(F_CELLS)]
    zones += [(f"warehouse cell {i}", rect(cv, W_TRACK[0], y0, W_TRACK[1], y1)) for i, (y0, y1) in enumerate(W_CELLS)]
    zones += [(f"harbor ${p}", rect(cv, x0, H_HEAD[0] - 1, x0 + 24, H_YARD[1])) for x0, p in zip(H_LOTS, H_PRICES)]
    zones += [(f"factory ${p}", rect(cv, x0, F_HEAD[0] - 1, x0 + 30, F_YARD[1])) for x0, p in zip(F_LOTS, F_PRICES)]
    zones += [(f"berth {i + 1}", rect(cv, sx - 1, 0, sx + SHIP_L + 2, APRON[0])) for i, sx in enumerate(SHIP_X)]
    zones += [("roads", rect(cv, LANE_L[0], APRON[1] - 1, LANE_L[1], F_YARD[1]) | rect(cv, LANE_R[0], APRON[1] - 1, LANE_R[1], F_YARD[1])
               | rect(cv, LANE_L[0], ROAD[0], LANE_R[1], ROAD[1]))]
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


def build(bg, player, state, ships=()):
    th = THEMES[player]
    cv = Canvas(bg)
    cv.log = []
    land = ground(cv, th)
    step(cv, "coast", "decor", lambda: coast(cv, th, land))
    step(cv, "quay fittings", "infra", lambda: quay(cv, th))
    for (y0, _), i in zip(F_CELLS, range(4)):
        if i < len(state["factories"]):
            step(cv, f"factory cell {i}", "game", lambda: (forecourt(cv, th, F_TRACK[0], y0, F_TRACK[1], y0 + 25),
                                                            factory(cv, F_TRACK[0], y0, state["factories"][i], th)))
        else:
            step(cv, f"factory cell {i}", "game", lambda: plot(cv, F_TRACK[0], y0, F_TRACK[1], y0 + 25, F_COSTS[i]))
    for (y0, _), i in zip(W_CELLS, range(5)):
        if i < state["warehouses"]:
            step(cv, f"warehouse cell {i}", "game", lambda: (forecourt(cv, th, W_TRACK[0], y0, W_TRACK[1], y0 + 20),
                                                              warehouse(cv, W_TRACK[0], y0, th)))
        else:
            step(cv, f"warehouse cell {i}", "game", lambda: plot(cv, W_TRACK[0], y0, W_TRACK[1], y0 + 20, W_COSTS[i]))
    for x0, price in zip(H_LOTS, H_PRICES):
        step(cv, f"harbor ${price}", "game", lambda: compound(cv, th, x0, 24, H_HEAD, H_YARD, price, H_SLOTS,
                                                               state["harbor"].get(price, ())))
    for x0, price in zip(F_LOTS, F_PRICES):
        step(cv, f"factory ${price}", "game", lambda: compound(cv, th, x0, 30, F_HEAD, F_YARD, price, F_SLOTS,
                                                                state["factory"].get(price, ())))
    step(cv, "fence", "decor", lambda: fences(cv, th))
    step(cv, "landmarks", "decor", lambda: landmarks(cv, th))
    f_used = sum(len(v) for v in state["factory"].values())
    h_used = sum(len(v) for v in state["harbor"].values())
    panel(cv, player, th, state["cash"], state["loans"], (f_used, 2 * len(state["factories"])),
             (h_used, state["warehouses"]))
    for sx, (p, load) in zip(SHIP_X, ships):
        step(cv, f"gangway {sx}", "infra", lambda: gangway(cv, sx))
        cv.blit_pixels(ship_pixels(sx, SHIP_Y, p, load), shadow=((1, 1), (1, 2)))
        step(cv, f"mooring lines {sx}", "infra", lambda: moor(cv, sx))
        gangway_top(cv, sx)
    cv.problems = check(cv, reserved(cv, state, ships))
    return cv


def gangway_top(cv, sx):
    """The ramp's top end rests on the ship's deck beside the bridge."""
    g = rect(cv, sx + 2, SHIP_Y + 11, sx + 6, SHIP_Y + 13)
    cv.paint(g, "grey1")
    cv.paint(rect(cv, sx + 1, SHIP_Y + 11, sx + 2, SHIP_Y + 13) | rect(cv, sx + 6, SHIP_Y + 11, sx + 7, SHIP_Y + 13), "ink")


def render(player="orange", state=MIDGAME, ships=SHIPS, seed=1):
    """The board cell at 1x on its own water (the table's bottom-left cell), snapped to the palette."""
    bg = water(640, 360, seed=seed, pal=dict(DEEP, dark=DEEP["base"], deeper=DEEP["base"]), density=22)[..., :3].copy()
    bg = np.array(snap(Image.fromarray(bg, "RGB")).convert("RGB"))[160:320, 0:W].copy()
    return snap(Image.fromarray(build(bg, player, state, ships).a, "RGB"))


CELL = (W, H)
