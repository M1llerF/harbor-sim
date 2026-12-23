"""Container Island on the 640x360 grid: one 214x148 cell, bottom row of the table, its quay along the north
shore facing the strait (art approved by the user 2026-12-21; quay moved from the west for the strait the same day).
Perspective: top-down oblique -- tops seen from above, south faces visible, light from the top-left,
one shadow cast down-right (made by darkening the ground through the palette, so no new colours)."""
import numpy as np
from contextlib import contextmanager
from PIL import Image

from ..font import GLYPHS, draw_text
from . import layers, looks
from .ground import DEEP, RNG, fbm, water
from .layers import Step
from .master import MASTER as M
from .master import snap

SHADE = {"grass_lt": "grass", "grass": "grass_dk", "sand_lt": "sand", "sand": "sand_dk", "sand_dk": "sand_wet",
         "asphalt": "asphalt_dk", "grey1": "grey2", "grey2": "grey3", "grey3": "steel_dk", "steel": "steel_dk",
         "steel_dk": "asphalt", "deep": "deep_dk", "crest": "deep", "shallow": "crest", "shallow_lt": "shallow",
         "foam": "shallow_lt", "wood_lt": "wood", "wood": "wood_dk", "green": "green_dk"}
SHADE_RGB = {M[a]: M[b] for a, b in SHADE.items()}
_SHADE_KEYS = [((r << 16) | (g << 8) | b, dst) for (r, g, b), dst in SHADE_RGB.items()]
SQ3 = np.sqrt(3)


# --- small raster helpers ----------------------------------------------------------------------
def dilate(m, r=1):
    for i in range(r):
        n = m.copy()
        n[1:] |= m[:-1]; n[:-1] |= m[1:]; n[:, 1:] |= m[:, :-1]; n[:, :-1] |= m[:, 1:]
        if i % 2:   # alternate 4- and 8-neighbourhood: rounder growth
            n[1:, 1:] |= m[:-1, :-1]; n[:-1, :-1] |= m[1:, 1:]; n[1:, :-1] |= m[:-1, 1:]; n[:-1, 1:] |= m[1:, :-1]
        m = n
    return m


def erode(m, r=1):
    return ~dilate(~m, r)


def shift(m, dx, dy):
    out = np.zeros_like(m)
    h, w = m.shape
    out[max(dy, 0):h + min(dy, 0), max(dx, 0):w + min(dx, 0)] = m[max(-dy, 0):h - max(dy, 0), max(-dx, 0):w - max(dx, 0)]
    return out


class Canvas:
    def __init__(self, rgb):
        self.a = rgb
        self.tag = np.zeros(rgb.shape[:2], np.uint8)       # what each pixel is to the time of day (looks.py)
        self.brush = 0
        self.h, self.w = rgb.shape[:2]
        self.yy, self.xx = np.mgrid[0:self.h, 0:self.w] + 0.5

    def paint(self, mask, name):
        self.a[mask] = M[name]
        self.tag[mask] = self.brush

    @contextmanager
    def tagged(self, tag):
        """What is painted inside is a sign, a window or a lamp (looks.py)."""
        old, self.brush = self.brush, tag
        yield
        self.brush = old

    def pool(self, cx, cy, rx, ry):
        """Lamp light on the ground, brighter in the middle."""
        d = ((self.xx - cx) / rx) ** 2 + ((self.yy - cy) / ry) ** 2
        ground = np.isin(self.tag, (looks.SCENE, looks.POOL))
        self.tag[(d <= 1) & ground] = looks.POOL
        self.tag[(d <= .3) & ground] = looks.POOL_IN

    def shade(self, mask):
        """Darken the shade-able colours under the mask one step (SHADE), each pixel once."""
        ys, xs = np.nonzero(mask)
        if not len(ys):
            return
        px = self.a[ys, xs].astype(np.int32)
        key = (px[:, 0] << 16) | (px[:, 1] << 8) | px[:, 2]
        for src, dst in _SHADE_KEYS:
            hit = key == src
            if hit.any():
                self.a[ys[hit], xs[hit]] = dst

    def blit(self, x, y, rows, cmap, shadow=((1, 1),)):
        """Stamp a sprite given as text rows; '.' is clear. Casts its shadow first."""
        pix = [(x + i, y + j, cmap[c]) for j, row in enumerate(rows) for i, c in enumerate(row) if c != "."]
        self.blit_pixels(pix, shadow)

    def blit_pixels(self, pix, shadow=((1, 1),)):
        own = np.zeros((self.h, self.w), bool)
        for px, py, _ in pix:
            if 0 <= px < self.w and 0 <= py < self.h:
                own[py, px] = True
        sm = np.zeros_like(own)
        for dx, dy in shadow:
            sm |= shift(own, dx, dy)
        self.shade(sm & ~own)
        for px, py, c in pix:
            if 0 <= px < self.w and 0 <= py < self.h:
                self.a[py, px] = M[c] if isinstance(c, str) else c
                self.tag[py, px] = self.brush

    def hexd(self, cx, cy):
        """Flat-top hexagon 'radius': equals R on the edge of a hexagon of circumradius R."""
        dx, dy = np.abs(self.xx - cx), np.abs(self.yy - cy)
        return np.maximum(dy / (SQ3 / 2), dx + dy / SQ3)


def ring_distance(mask, n):
    """Distance in px (approx.) from `mask`, out to n; 0 inside."""
    d = np.full(mask.shape, n + 1)
    d[mask] = 0
    cur = mask
    for k in range(1, n + 1):
        nxt = dilate(cur, 1) if k % 2 else dilate(cur, 2) & dilate(cur, 1)
        d[nxt & ~cur] = k
        cur = nxt
    return d


# --- sprites -----------------------------------------------------------------------------------
TREE = ["..kkkkk..",
        ".kGGgggk.",
        "kGGgggggk",
        "kGgggggdk",
        "kggggggdk",
        ".kgggddk.",
        "..kkwkk..",
        "....w...."]
TREE_C = {"k": "ink", "G": "green", "g": "green_dk", "d": "teal_dk", "w": "wood_dk"}
BUSH = [".kkk.",
        "kGggk",
        "kggdk",
        ".kkk."]
ROCK_BIG = [".kkkk.",
            "kllggk",
            "klgggk",
            "kgggsk",
            ".kkkk."]
ROCK_SMALL = [".kk.",
              "klgk",
              "kgsk",
              ".kk."]
ROCK_C = {"k": "ink", "l": "grey1", "g": "grey3", "s": "steel_dk"}
LIGHTHOUSE = ["...kk...",
              "..kyyk..",
              ".kkkkkk.",
              "..kwgk..",
              "..kwgk..",
              "..krdk..",
              ".kkrdkk.",
              ".kwrdgk.",
              ".kwwggk.",
              ".krwgdk.",
              "kkrrddkk",
              "kssssssk",
              "kkkkkkkk"]
LIGHTHOUSE_C = {"k": "ink", "y": "yellow", "w": "white", "g": "grey1", "r": "red", "d": "red_dk", "s": "steel_dk"}
CONTAINER = ["kkkkkkkkkk",
             "kllllllllk",
             "kooooooook",
             "kdodododdk",
             "kddddddddk",
             "kkkkkkkkkk"]
CONTAINER_RGB = {"red": ("red", "red_dk"), "yellow": ("yellow", "yellow_dk"), "green": ("green", "green_dk"),
                 "blue": ("blue", "blue_dk"), "white": ("white", "grey2")}
LIGHT = {"red": "pink", "yellow": "sand_lt", "green": "grass_lt", "blue": "crest", "white": "white"}
DUCK = [".kk..",
        "kyyko",
        ".kyyyk",
        "..kkk."]
TENT = ["...k...",
        "..kpk..",
        ".kpPpk.",
        "kpPkPpk",
        "kkkkkkk"]
DINO = ["....kkk.",
        "...kgggk",
        "...kgkkk",
        "k..kggk.",
        "kkkggggk",
        ".kgggggk",
        "..kkgkgk",
        "...kk.kk"]


QUIRKS = ((36, 118, TENT, {"k": "ink", "p": "pink", "P": "pink_dk"}),       # the real board's small jokes: a camper,
          (122, 129, DINO, {"k": "ink", "g": "green"}),                      # a dinosaur on the south lawn
          (98, 143, DUCK, {"k": "ink", "y": "yellow", "o": "orange"}))       # and a rubber duck in the cove


def container(color):
    o, d = CONTAINER_RGB[color]
    return {"k": "ink", "o": o, "d": d, "l": LIGHT[color]}


# --- the island --------------------------------------------------------------------------------
PLAYER = {"orange": ("orange", "orange_dk"), "purple": ("purple", "purple_dk"), "teal": ("teal", "teal_dk"),
          "pink": ("pink", "pink_dk"), "black": ("ink", "red")}
R, RS, RAISE = 24, 28, 3                    # hex circumradius, spacing radius (7 px roads), pad height
CX, CY = 136, 84
DX, DY = 1.5 * RS, SQ3 * RS / 2
HEXES = {"orange": (CX - DX, CY - DY), "pink": (CX - DX, CY + DY), "purple": (CX, CY),
         "teal": (CX + DX, CY - DY), "black": (CX + DX, CY + DY)}
QUAY = (4, 19, 210, 26)                     # apron x0, y0, x1, y1 (edge row 19); fenders hang above it
SHIP_X, SHIP_Y = (24, 70, 116, 162), 1      # the berths, in line with every board's
BOLLARDS = [sx - 3 for sx in SHIP_X] + [SHIP_X[-1] + 43]
BILLBOARD = (6, 34, 61, 20)                 # x, y, w, h


PAD_BADGE = (-12, -17)                       # the emblem chip, 10 x 10, at the pad's upper left


def _pad_slots():
    """Every 10x6 container place (11 x 7 pitch) wholly inside the pad's border, clear of the emblem
    chip and its shadow; rows centred, filled top to bottom."""
    bx, by = PAD_BADGE
    def inside(x, y):
        return max(abs(y) / (SQ3 / 2), abs(x) + abs(y) / SQ3) <= R - 1.5
    def fits(x, y):
        clear = not (y <= by + 10 and x <= bx + 10 and x + 9 >= bx)
        return clear and all(inside(cx + 0.5, cy + 0.5) for cx in (x, x + 9) for cy in (y, y + 5))
    out = []
    for y in range(-18, 16, 7):
        best = []
        for start in range(-23, -10):
            row = [x for x in range(start, 24, 11) if fits(x, y)]
            if len(row) > len(best) or (len(row) == len(best) and row and abs(row[0] + row[-1] + 9) < abs(best[0] + best[-1] + 9)):
                best = row
        out += [(x, y) for x in best]
    return out


PAD_SLOTS = _pad_slots()
# More than the pad can hold one by one: a stack for each colour with its count on it, every colour always in the
# same place. The stacks are 13 x 11 and share their outlines, so all five fit beside the badge.
STACK_AT = {"white": (0, -17), "green": (-12, -7), "red": (0, -7), "blue": (-12, 3), "yellow": (0, 3)}
STACK_W, STACK_H = 13, 11
STACK_INK = {"red": "white", "blue": "white"}            # the count's colour, ink on the light ones
NARROW = {"1": (".#.", "##.", ".#.", ".#.", ".#.", ".#.", "###"),      # so that two digits keep clear of the outline
          "0": (".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###.")}


def dashes(a, b):
    """Where the dashes of a road line start between a and b: 3 long, 3 apart, whole ones only and centred."""
    n = (b - a - 1) // 6
    first = a + (b - a - 6 * n + 3) // 2
    return range(first, first + 6 * n, 6)


def base(cv):
    """Land, shallows, ground, the hex yard and roads, the quay: everything under the pads."""
    h, w = cv.h, cv.w
    xx, yy = cv.xx, cv.yy
    # land: one noisy blob under the straight north quay, a lighthouse headland, a cove in the south
    n = fbm(w, h, 22, 21)
    e1 = (np.abs(xx - 107) / 104) ** 4 + (np.abs(yy - 80) / 64) ** 4
    e3 = ((xx - 202) / 10) ** 2 + ((yy - 36) / 12) ** 2
    cove = ((xx - 100) / 13) ** 2 + ((yy - 152) / 12) ** 2 < 1
    qx0, qy0, qx1, qy1 = QUAY
    quay = (xx >= qx0) & (xx < qx1) & (yy >= qy0) & (yy < qy1)
    land = (np.minimum(e1, e3) + 0.30 * (n - 0.5)) < 1
    land |= (xx >= 180) & (xx < 206) & (yy >= qy1) & (yy < 34)     # no pool between the quay and the headland
    land = (land & ~cove & (yy >= qy1)) | quay
    # shallows and foam
    dist = ring_distance(land, 12)
    wob = fbm(w, h, 14, 33)
    open_sea = ~land & (yy >= qy0 + 2)                  # no shallows along the quay: the berths are dredged
    cv.paint(open_sea & (dist <= 3 + 6 * wob), "shallow")
    cv.paint(open_sea & (dist <= 1 + 3 * wob), "shallow_lt")
    cv.paint(open_sea & (dist == 1) & (fbm(w, h, 4, 34) > 0.45), "foam")
    # ground: grass inside, beach ring, lip shading
    cv.paint(land, "grass")
    gn = fbm(w, h, 26, 41)
    cv.paint(land & (gn > 0.62), "grass_lt")
    beach = land & ~erode(land, 4)
    cv.paint(beach, "sand")
    cv.paint(beach & (fbm(w, h, 9, 44) > 0.66), "sand_lt")
    cv.paint(land & ~erode(land, 1), "sand_dk")
    grass = land & ~beach
    cv.paint(grass & shift(beach, 0, -1), "grass_dk")     # south-facing slope: dark lip
    cv.paint(grass & shift(beach, 0, 1) & ~shift(beach, 0, -1), "grass_lt")
    # hex yard and roads
    hexd = {k: cv.hexd(cx, cy) for k, (cx, cy) in HEXES.items()}
    dpx = np.sort(np.stack([(d - R) * SQ3 / 2 for d in hexd.values()]), axis=0)
    d1 = dpx[0]
    yard = d1 <= 4.5
    road = (np.abs(xx - CX) <= 3.5) & (yy >= qy1 - 1) & (yy < CY - DY)
    paved = yard | road
    cv.paint(paved, "asphalt")
    cv.paint(paved & ~erode(paved, 1), "grey2")
    rows = np.flatnonzero((road & ~yard & ~quay)[:, CX])
    for y in dashes(rows[0], rows[-1] + 1):
        cv.a[y:y + 3, CX - 1:CX + 1] = M["yellow"]
    # quay: the north apron, a hazard-striped edge at every berth, bollards between them
    cv.paint(quay, "grey1")
    cv.paint(quay & ((xx.astype(int) - qx0) % 12 == 0) & (xx < qx1 - 2), "grey2")
    cv.paint(quay & (yy >= qy1 - 1), "grey3")
    cv.paint(quay & (yy < qy0 + 1), "white")
    cv.paint(quay & ((xx < qx0 + 1) | (xx >= qx1 - 1)), "ink")
    for sx in SHIP_X:
        for x in range(sx + 3, sx + 41):
            cv.a[qy0 + 1, x] = M["ink"] if ((x - sx - 3) // 2) % 2 else M["yellow"]
        for fx in (sx + 8, sx + 20, sx + 32):
            cv.blit(fx, qy0 - 2, ["kkkk", "kssk"], {"k": "ink", "s": "asphalt"}, shadow=())
    for bx in BOLLARDS:
        cv.blit(bx, qy0 + 2, [".k.", "ksk", ".k."], {"k": "ink", "s": "yellow"}, shadow=((1, 1),))
    return dict(land=land, grass=grass, paved=paved, quay=quay)


def pad(cv, k, open_=True):
    """A hex pad: raised, outlined, the owner's border and badge; a company not in this game gets a closed,
    neutral pad."""
    cx, cy = HEXES[k]
    top = cv.hexd(cx, cy - RAISE) <= R
    body = top.copy()
    for r in range(RAISE + 1):
        body |= cv.hexd(cx, cy - r) <= R
    cv.shade(shift(body, 2, 2) & ~body)
    cv.paint(dilate(body, 1) & ~body, "ink")
    cv.paint(body, "steel_dk")
    cv.paint(top, "steel")
    if not open_:
        cv.paint(top & ~(cv.hexd(cx, cy - RAISE) <= R - 2.3), "grey3")
        return
    col, inner = PLAYER[k]
    cv.paint(top & ~(cv.hexd(cx, cy - RAISE) <= R - 2.3), col)
    cv.paint((cv.hexd(cx, cy - RAISE) <= R - 2.3) & ~(cv.hexd(cx, cy - RAISE) <= R - 3.5), inner if k == "black" else PLAYER[k][1])
    tx, ty = pad_top(k)
    from .emblems import badge
    with cv.tagged(looks.SIGN):
        badge(cv, tx + PAD_BADGE[0], ty + PAD_BADGE[1], k)


def pad_top(k):
    """The centre of a pad's top face, which the container slots are offsets from."""
    cx, cy = HEXES[k]
    return int(round(cx)), int(round(cy - RAISE))


def pad_container(cv, k, i, colour):
    tx, ty = pad_top(k)
    sx, sy = PAD_SLOTS[i]
    cv.blit(tx + sx, ty + sy, CONTAINER, container(colour), shadow=((1, 1),))


def pad_stack(cv, k, colour, count):
    """All of a pad's containers of one colour as one stack with their number on it."""
    tx, ty = pad_top(k)
    x, y = tx + STACK_AT[colour][0], ty + STACK_AT[colour][1]
    inner = STACK_W - 2
    rows = ["k" * STACK_W, "k" + "l" * inner + "k", *["k" + "o" * inner + "k"] * 7, "k" + "do" * (inner // 2) + "dk", "k" * STACK_W]
    cv.blit(x, y, rows, container(colour))
    ink = STACK_INK.get(colour, "ink")
    digits = [NARROW.get(d, GLYPHS[d]) for d in str(count)]
    dx = x + (STACK_W - sum(len(d[0]) + 1 for d in digits) + 1) // 2
    for d in digits:
        cv.blit(dx, y + 2, d, {"#": ink}, shadow=())
        dx += len(d[0]) + 1


def scenery(cv, land, grass, paved, quay):
    """The billboard, the lighthouse and its rocks, trees, bushes and the photo's quirks."""
    xx, yy = cv.xx, cv.yy
    # billboard on the west lawn, facing the strait
    bx, by, bw, bh = BILLBOARD
    for px in (bx + 12, bx + bw - 13):
        cv.blit(px, by + bh, ["ss", "ss", "ss", "ss", "ss", "ss", "kk"], {"s": "steel_dk", "k": "ink"}, shadow=((1, 1), (2, 1)))
    panel = []
    for j in range(bh + 1):
        for i in range(bw):
            edge = i in (0, bw - 1) or j in (0, bh - 1, bh)
            frame = i in (1, bw - 2) or j in (1, bh - 2)
            panel.append((bx + i, by + j, "ink" if edge else "red_dk" if frame or j == bh - 1 else "red"))
    cv.blit_pixels(panel, shadow=((1, 1), (2, 2)))
    txt = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    draw_text(txt, "CONTAINER", (bw / 2, 3), M["yellow"] + (255,), anchor="mt")
    draw_text(txt, "ISLAND", (bw / 2, 11), M["yellow"] + (255,), anchor="mt")
    t = np.array(txt)
    cv.blit_pixels([(bx + i, by + j, "yellow") for j in range(bh) for i in range(bw) if t[j, i, 3] > 0], shadow=())
    for i in (4, 5, 6, 7, bw - 8, bw - 7, bw - 6, bw - 5):
        cv.a[by + 13, bx + i] = M["yellow"]; cv.a[by + 15, bx + i] = M["yellow"]
    for lx in (bx + 8, bx + bw // 2, bx + bw - 9):        # lamps on top
        cv.blit(lx - 1, by - 2, ["kyk", ".k."], {"k": "ink", "y": "yellow"}, shadow=())
        cv.tag[by - 2, lx] = looks.LAMP
    cv.tag[by:by + bh, bx:bx + bw] = looks.SIGN                # floodlit from above
    # lighthouse on its headland, rocks along the east and north-east shore
    rng = RNG(7)
    coast = land & ~erode(land, 2)
    pts = np.argwhere(coast & ~dilate(paved, 3) & (xx > 190) & (xx < 210) & (yy > 44) & (yy < 140))
    for py, px in pts[rng.choice(len(pts), min(6, len(pts)), replace=False)]:
        cv.blit(px - 2, py - 2, ROCK_BIG if rng.random() < 0.6 else ROCK_SMALL, ROCK_C)
    cv.blit(204, 42, ROCK_SMALL, ROCK_C)
    cv.pool(202, 40, 13, 8)
    cv.blit(198, 28, LIGHTHOUSE, LIGHTHOUSE_C, shadow=((1, 1), (2, 1), (3, 1)))
    cv.tag[29, 201:203] = looks.LAMP
    # trees, bushes and the photo's quirks, on free grass only
    free = grass & ~dilate(paved, 2) & ~dilate(quay, 2)
    free &= ~((xx >= bx - 2) & (xx < bx + bw + 4) & (yy < by + bh + 10)) & ~((xx > 190) & (yy < 46))
    for x, y, rows, _ in QUIRKS:                              # nothing grows on them
        free[y - 2:y + len(rows) + 5, x - 5:x + len(rows[0]) + 5] = False
    trees = 0
    for (tx, ty) in sorted(((int(x), int(y)) for y, x in np.argwhere(free)), key=lambda p: RNG(p[0] * 999 + p[1]).random()):
        box = free[max(ty - 6, 0):ty + 2, max(tx - 4, 0):tx + 5]
        if box.size == 72 and box.all():
            cv.blit(tx - 4, ty - 6, TREE, TREE_C, shadow=((1, 1), (2, 1)))
            free[ty - 10:ty + 6, tx - 8:tx + 9] = False
            trees += 1
        if trees >= 14:
            break
    for (tx, ty) in ((30, 76), (60, 70), (24, 124), (150, 138), (204, 116), (120, 140)):
        if free[ty, tx]:
            cv.blit(tx - 2, ty - 2, BUSH, TREE_C)
    cv.blit(*QUIRKS[0])


def steps(cargo, seated=tuple(HEXES), ctx=None):
    """The island in drawing order; the containers on the pads are its live steps."""
    ctx = {} if ctx is None else ctx
    out = [Step("ground", lambda cv: ctx.update(base(cv)))]
    for k in sorted(HEXES, key=lambda k: HEXES[k][1]):
        out.append(Step(f"pad {k}", lambda cv, k=k: pad(cv, k, k in seated)))
        if k in seated:
            load = cargo.get(k, ())
            if len(load) > len(PAD_SLOTS):
                for c in STACK_AT:
                    if c in load:
                        out.append(Step(f"pad {k} {c}", lambda cv, k=k, c=c, n=load.count(c): pad_stack(cv, k, c, n),
                                        live=("stack", k, c, load.count(c)), sign=True))
                continue
            for i, c in enumerate(load):
                out.append(Step(f"pad {k} {i}", lambda cv, k=k, i=i, c=c: pad_container(cv, k, i, c), live=("pad", k, i, c), sign=True))
    out.append(Step("scenery", lambda cv: scenery(cv, **ctx)))
    for name, quirk in zip(("dino", "duck"), QUIRKS[1:]):                   # these two come to life
        out.append(Step(name, lambda cv, quirk=quirk: cv.blit(*quirk), live=("prop", name)))
    return out


def build(bg, cargo, seated=tuple(HEXES)):
    ctx = {}
    cv = layers.run(Canvas(bg), steps(cargo, seated, ctx))
    return cv, ctx["land"]




CELL = (214, 148)
DEMO_CARGO = {"orange": ("red", "white", "yellow"), "purple": ("green", "green"), "teal": ("yellow",),
              "black": ("white", "blue", "red", "yellow")}


def dock_steps(ships):
    """Ships moored at the berths, west to east: (player, cargo) each; the ship and each hold are pieces."""
    from .board import berths, hold_steps
    from .ship import draw as draw_ship
    out = []
    for b, (player, load) in berths(ships):
        sx = SHIP_X[b]
        out.append(Step(f"ship {b}", lambda cv, sx=sx, p=player: draw_ship(cv, sx, SHIP_Y, p),
                        live=("ship", b, player), group=f"berth {b}"))
        out += hold_steps(sx, SHIP_Y, load, ("hold", b), f"berth {b}")
    return out


def dock_ships(cv, ships):
    """Ships moored at the berths, west to east: (player, cargo) each."""
    layers.run(cv, dock_steps(ships))


def render(cargo=DEMO_CARGO, ships=(("orange", ()), ("teal", ((0, "blue"), (1, "red"))), ("black", ())), seed=1):
    """The island cell at 1x on its own water, with sample cargo and docked ships; snapped to the palette."""
    w, h = CELL
    bg = np.array(snap(Image.fromarray(water(w, h, seed=seed, pal=DEEP, density=22)[..., :3].copy(), "RGB")).convert("RGB"))
    cv, _ = build(bg, dict(cargo))
    dock_ships(cv, ships)
    return snap(Image.fromarray(cv.a, "RGB"))
