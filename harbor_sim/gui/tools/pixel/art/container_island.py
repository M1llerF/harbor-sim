"""Container Island on the 640x360 grid: one 214x160 cell (approved by the user 2026-12-21).
Perspective: top-down oblique -- tops seen from above, south faces visible, light from the top-left,
one shadow cast down-right (made by darkening the ground through the palette, so no new colours)."""
import numpy as np
from PIL import Image

from ..font import draw_text
from .ground import DEEP, RNG, fbm, water
from .logos import logo
from .master import MASTER as M
from .master import snap

SHADE = {"grass_lt": "grass", "grass": "grass_dk", "sand_lt": "sand", "sand": "sand_dk", "sand_dk": "sand_wet",
         "asphalt": "asphalt_dk", "grey1": "grey2", "grey2": "grey3", "grey3": "steel_dk", "steel": "steel_dk",
         "steel_dk": "asphalt", "deep": "deep_dk", "crest": "deep", "shallow": "crest", "shallow_lt": "shallow",
         "foam": "shallow_lt", "wood_lt": "wood", "wood": "wood_dk", "green": "green_dk"}
SHADE_RGB = {M[a]: M[b] for a, b in SHADE.items()}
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
        self.h, self.w = rgb.shape[:2]
        self.yy, self.xx = np.mgrid[0:self.h, 0:self.w] + 0.5

    def paint(self, mask, name):
        self.a[mask] = M[name]

    def shade(self, mask):
        orig = self.a.copy()
        for src, dst in SHADE_RGB.items():
            self.a[mask & np.all(orig == src, axis=-1)] = dst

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
              "..krdk..",
              "..kwgk..",
              ".kkrdkk.",
              ".kwwggk.",
              ".krrddk.",
              ".kwwggk.",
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


def container(color):
    o, d = CONTAINER_RGB[color]
    return {"k": "ink", "o": o, "d": d, "l": LIGHT[color]}


def ship_pixels(x0, y0, player, cargo=()):
    """A 38x12 container ship pointing east (bow to the quay): steel deck and holds, player-colour rim,
    south hull face in the player's shade, white bridge at the stern."""
    L, T = 38, 10
    col, dk = PLAYER[player]
    grid = {}
    def xe(y):
        return 37 - int(round(abs(y - 4.5) * 1.15))
    hull = {(x, y) for y in range(T) for x in range(0, xe(y) + 1)}
    for (x, y) in hull:
        edge = any((x + dx, y + dy) not in hull for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
        grid[(x, y)] = "ink" if edge else "steel"
    for (x, y) in hull:
        if grid[(x, y)] == "steel" and any(grid.get((x + dx, y + dy)) == "ink" for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
            grid[(x, y)] = col
    for x in range(1, xe(T - 1) + 1):                     # south hull face
        grid[(x, T)] = dk
        grid[(x, T + 1)] = "ink"
    grid[(0, T)] = "ink"
    grid[(xe(T - 1) + 1, T)] = "ink"
    for b in range(5):                                    # five holds
        bx = 9 + b * 5
        for x in range(bx, bx + 4):
            for y in range(2, 8):
                grid[(x, y)] = "asphalt_dk"
    for x in range(2, 8):                                 # bridge
        for y in range(1, 9):
            grid[(x, y)] = "ink" if x in (2, 7) or y in (1, 8) else "white"
    for y in range(3, 7):
        grid[(6, y)] = "ink"
    grid[(4, 4)] = grid[(4, 5)] = col
    for b, c in cargo:                                    # crosswise containers in holds
        o, d = CONTAINER_RGB[c]
        bx = 9 + b * 5
        for x in range(bx, bx + 4):
            for y in range(2, 8):
                grid[(x, y)] = "ink" if x in (bx, bx + 3) and False else (d if y == 7 or x == bx + 3 else o)
        grid[(bx, 2)] = LIGHT[c]
    return [(x0 + x, y0 + y, c) for (x, y), c in grid.items()]


# --- the island --------------------------------------------------------------------------------
PLAYER = {"orange": ("orange", "orange_dk"), "purple": ("purple", "purple_dk"), "teal": ("teal", "teal_dk"),
          "pink": ("pink", "pink_dk"), "black": ("ink", "red")}
R, RS, RAISE = 24, 28, 3                    # hex circumradius, spacing radius (7 px roads), pad height
CX, CY = 132, 90
DX, DY = 1.5 * RS, SQ3 * RS / 2
HEXES = {"orange": (CX - DX, CY - DY), "pink": (CX - DX, CY + DY), "purple": (CX, CY),
         "teal": (CX + DX, CY - DY), "black": (CX + DX, CY + DY)}
# Container slots on a pad, in fill order (offsets from the pad's top-face centre): the rows above and
# below the logo first, then rows across it -- the logo stays visible longest, then is covered (user, 2026-12-21).
ROW_A, ROW_B = (-11, 1), (-16, -5, 6)
SLOTS = ([(x, -18) for x in ROW_A] + [(x, 10) for x in ROW_A] + [(x, -11) for x in ROW_B]
         + [(x, 3) for x in ROW_B] + [(x, -4) for x in ROW_B])
QUAY_X = (38, 50)
BERTHS = (48, 68, 88, 108)                  # ship centre lines


def build(bg, cargo):
    cv = Canvas(bg)
    h, w = cv.h, cv.w
    xx, yy = cv.xx, cv.yy
    # land: one noisy blob, a root for the quay, a lighthouse headland, a cove in the south
    n = fbm(w, h, 22, 21)
    e1 = ((xx - 132) / 76) ** 2 + ((yy - 88) / 70) ** 2
    e2 = ((xx - 62) / 14) ** 2 + ((yy - 80) / 46) ** 2
    e3 = ((xx - 192) / 14) ** 2 + ((yy - 33) / 12) ** 2
    cove = ((xx - 104) / 13) ** 2 + ((yy - 162) / 14) ** 2 < 1
    land = (np.minimum(np.minimum(e1, e2), e3) + 0.30 * (n - 0.5)) < 1
    land &= ~cove
    # shallows and foam
    dist = ring_distance(land, 12)
    wob = fbm(w, h, 14, 33)
    cv.paint(~land & (dist <= 3 + 6 * wob), "shallow")
    cv.paint(~land & (dist <= 1 + 3 * wob), "shallow_lt")
    cv.paint(~land & (dist == 1) & (fbm(w, h, 4, 34) > 0.45), "foam")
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
    d1, d2 = dpx[0], dpx[1]
    yard = d1 <= 4.5
    road = (xx >= QUAY_X[1]) & (xx < 100) & (np.abs(yy - CY) <= 3.5)
    paved = yard | road
    cv.paint(paved, "asphalt")
    cv.paint(paved & ~erode(paved, 1), "grey2")
    dash = ((xx.astype(int) // 3 + yy.astype(int) // 3) % 2 == 0)
    cv.paint(road & ~yard & (np.abs(yy - CY) < 0.6) & ((xx.astype(int) // 3) % 2 == 0), "yellow")
    # quay: a concrete pier standing in the water, south face visible
    qx0, qx1 = QUAY_X
    qy0, qy1 = BERTHS[0] - 12, BERTHS[-1] + 12
    quay = (xx >= qx0) & (xx < qx1 + 6) & (yy >= qy0) & (yy < qy1)
    face = (xx >= qx0) & (xx < qx1 + 6) & (yy >= qy1) & (yy < qy1 + 3) & ~land
    cv.shade(shift(quay | face, 2, 2) & ~quay & ~face & ~land)
    cv.paint(quay, "grey1")
    slab = ((yy.astype(int) - qy0) % 10 == 0) & quay
    cv.paint(slab, "grey2")
    cv.paint(face, "grey3")
    cv.paint(dilate(quay | face, 1) & ~(quay | face) & ~land, "ink")
    cv.paint(quay & (xx < qx0 + 1), "ink")
    for by in BERTHS:                                     # hazard edge and bollards at each berth
        for y in range(by - 6, by + 6):
            cv.a[y, qx0 + 1] = M["yellow"] if (y // 2) % 2 else M["ink"]
        cv.blit(qx0 + 3, by - 7, ["kk", "kk"], {"k": "ink"}, shadow=((1, 1),))
        cv.blit(qx0 + 3, by + 5, ["kk", "kk"], {"k": "ink"}, shadow=((1, 1),))
    for ly in (BERTHS[0] + 10, BERTHS[2] + 10):           # lamp posts
        cv.blit(qx1 - 2, ly - 5, [".k.", "kyk", ".k.", ".s.", ".s.", ".s."], {"k": "ink", "y": "yellow", "s": "steel_dk"},
                shadow=((1, 1), (2, 1), (3, 1)))
    # hex pads: raised, outlined, player border, logo plate, containers
    for k in sorted(HEXES, key=lambda k: HEXES[k][1]):
        cx, cy = HEXES[k]
        top = cv.hexd(cx, cy - RAISE) <= R
        body = top.copy()
        for r in range(RAISE + 1):
            body |= cv.hexd(cx, cy - r) <= R
        cv.shade(shift(body, 2, 2) & ~body)
        cv.paint(dilate(body, 1) & ~body, "ink")
        cv.paint(body, "steel_dk")
        cv.paint(top, "steel")
        col, inner = PLAYER[k]
        cv.paint(top & ~(cv.hexd(cx, cy - RAISE) <= R - 2.3), col)
        cv.paint((cv.hexd(cx, cy - RAISE) <= R - 2.3) & ~(cv.hexd(cx, cy - RAISE) <= R - 3.5), inner if k == "black" else PLAYER[k][1])
        tx, ty = int(round(cx)), int(round(cy - RAISE))
        plate = ["." + "k" * 18 + "."] + ["k" + "w" * 18 + "k"] * 18 + ["." + "k" * 18 + "."]
        cv.blit(tx - 10, ty - 10, plate, {"k": "ink", "w": "white"}, shadow=((1, 1),))
        lg = np.array(logo(k))
        cv.blit_pixels([(tx - 8 + i, ty - 8 + j, tuple(int(v) for v in lg[j, i, :3]))
                        for j in range(16) for i in range(16) if lg[j, i, 3] > 0], shadow=())
        for (sx, sy), c in zip(SLOTS, cargo.get(k, ())):
            sx, sy = tx + sx, ty + sy
            cv.blit(sx, sy, CONTAINER, container(c), shadow=((1, 1),))
    # billboard over the north shore
    bx, by, bw, bh = CX - 30, 10, 61, 20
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
    # lighthouse on its headland, rocks along the east and north-east shore
    rng = RNG(7)
    coast = land & ~erode(land, 2)
    pts = np.argwhere(coast & (xx > 182) & (yy > 18) & (yy < 140))
    for py, px in pts[rng.choice(len(pts), 9, replace=False)]:
        cv.blit(px - 2, py - 2, ROCK_BIG if rng.random() < 0.6 else ROCK_SMALL, ROCK_C)
    cv.blit(198, 30, ROCK_BIG, ROCK_C)
    cv.blit(186, 27, ROCK_SMALL, ROCK_C)
    cv.blit(190, 14, LIGHTHOUSE, LIGHTHOUSE_C, shadow=((1, 1), (2, 1), (3, 1)))
    # trees, bushes and the photo's quirks, on free grass only
    free = grass & ~dilate(paved, 2) & ~dilate(quay, 2)
    trees = 0
    for (tx, ty) in sorted(((int(x), int(y)) for y, x in np.argwhere(free)), key=lambda p: RNG(p[0] * 999 + p[1]).random()):
        box = free[max(ty - 6, 0):ty + 2, max(tx - 4, 0):tx + 5]
        if box.size == 72 and box.all() and not (170 < tx and ty < 40) and not (95 < tx < 170 and ty < 36):
            cv.blit(tx - 4, ty - 6, TREE, TREE_C, shadow=((1, 1), (2, 1)))
            free[ty - 10:ty + 6, tx - 8:tx + 9] = False
            trees += 1
        if trees >= 14:
            break
    for (tx, ty) in ((168, 24), (58, 60), (58, 118), (152, 140), (200, 70), (200, 110), (140, 146)):
        if free[ty, tx]:
            cv.blit(tx - 2, ty - 2, BUSH, TREE_C)
    cv.blit(84, 142, TENT, {"k": "ink", "p": "pink", "P": "pink_dk"})
    cv.blit(196, 92, DINO, {"k": "ink", "g": "green_dk"})
    cv.blit(108, 150, DUCK, {"k": "ink", "y": "yellow", "o": "orange"})
    return cv, land


CELL = (214, 160)
DEMO_CARGO = {"orange": ("red", "white", "yellow"), "purple": ("green", "green"), "teal": ("yellow",),
              "black": ("white", "blue", "red", "yellow")}


def render(cargo=DEMO_CARGO, ships=(("orange", ()), ("teal", ((0, "blue"), (1, "red"))), ("black", ())), seed=1):
    """The island cell at 1x on its own water, with sample cargo and docked ships; snapped to the palette."""
    w, h = CELL
    bg = np.array(snap(Image.fromarray(water(w, h, seed=seed, pal=DEEP, density=22)[..., :3].copy(), "RGB")).convert("RGB"))
    cv, _ = build(bg, dict(cargo))
    for berth, (player, load) in zip(BERTHS, ships):
        cv.blit_pixels(ship_pixels(0, berth - 6, player, load), shadow=((1, 1), (1, 2)))
    return snap(Image.fromarray(cv.a, "RGB"))
