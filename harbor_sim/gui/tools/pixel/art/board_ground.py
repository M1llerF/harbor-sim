"""The ground of a board: land, apron, roads and harbour wall, its coast and fence, and the container compounds."""
import numpy as np
from . import container_island as ci
from . import frames as fr
from . import looks
from .board_layout import LANE_L, LANE_R, LOTS_X, H, W
from .container_island import erode, shift
from .ground import RNG
from .master import MASTER as M
from .offshore_bank import raised, rect, slabs, text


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


def hatch(cv, x0, y0, x1, colour):
    """A band of slanted stripes two rows high: as many whole ones as fit, in the middle."""
    n = (x1 - x0 + 1) // 4
    x0 += (x1 - x0 - 4 * n + 1) // 2
    for x in range(x0, x0 + 4 * n, 4):
        cv.paint(rect(cv, x + 1, y0, x + 3, y0 + 1) | rect(cv, x, y0 + 1, x + 2, y0 + 2), colour)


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
    for x in ci.dashes(LANE_L[1], LANE_R[0]):
        cv.paint(trunk & (np.abs(cv.yy - mid) < 0.6) & (cv.xx > x) & (cv.xx < x + 3), rm)
    for lx0, lx1 in (LANE_L, LANE_R):                         # stop lines where the lanes meet the road
        for yy in (g.ROAD[0] - 2, g.ROAD[1] + 1):
            cv.paint(rect(cv, lx0 + 1, yy, lx1 - 1, yy + 1), rm)
    rows, colours = fr.FRAMES["garage_top" if g.flip else "garage"]
    for lx in (LANE_L[0], LANE_R[0]):                         # the lanes' far ends: ramps to the garage under the office
        cv.blit(lx, g.GARAGE_Y, rows[0], colours, shadow=())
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


def fences(cv, th, g):
    if th["name"] != "BLACKREEF":
        return
    x0, y0, x1, y1 = g.LAND
    ys = range(y0 + 1, g.APRON[0] - 1) if g.flip else range(g.APRON[1] + 1, y1 - 1)
    for x in (x0, x1 - 1):                    # razor wire on the land's outer edge
        for y in ys:
            cv.a[y, x] = M["ink"] if y % 5 == 0 else M["steel_dk"]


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
    hatch(cv, x0 + 3, head[1] + 1, x0 + w - 3, th["paint"])
    s = f"${price}"
    tw = len(s) * 6 - 1
    bx0 = x0 + (w - tw - 6) // 2 + 1
    with cv.tagged(looks.SIGN):
        raised(cv, bx0, head[0], bx0 + tw + 5, head[1] - 1, head[1], "asphalt_dk", "ink")
        text(cv, s, bx0 + 3, head[0] + 1, "yellow")


def lot_container(cv, x0, yd, slot, colour):
    cv.blit(x0 + slot[0], yd[0] + slot[1], ci.CONTAINER, ci.container(colour), shadow=((1, 1),))
