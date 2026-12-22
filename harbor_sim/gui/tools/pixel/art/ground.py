"""Calm ground textures (approved 2026-12-21).
Variation is grouped into big shapes (slabs, patches, ripples); detail is sparse and never on a grid."""
import numpy as np
from PIL import Image

RNG = np.random.default_rng


def value_noise(w, h, cell, seed):
    """Smooth noise in [0, 1]: random values on a grid of `cell` px, bicubic-ish blended."""
    rng = RNG(seed)
    gw, gh = w // cell + 3, h // cell + 3
    grid = rng.random((gh, gw))
    ys, xs = np.mgrid[0:h, 0:w] / cell
    x0, y0 = xs.astype(int), ys.astype(int)
    fx, fy = xs - x0, ys - y0
    sx, sy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    a, b = grid[y0, x0], grid[y0, x0 + 1]
    c, d = grid[y0 + 1, x0], grid[y0 + 1, x0 + 1]
    return (a * (1 - sx) + b * sx) * (1 - sy) + (c * (1 - sx) + d * sx) * sy


def fbm(w, h, cell, seed, octaves=3):
    total, amp, norm = np.zeros((h, w)), 1.0, 0.0
    for o in range(octaves):
        total += amp * value_noise(w, h, max(2, cell >> o), seed + o * 101)
        norm += amp
        amp *= 0.5
    return total / norm


def canvas(w, h, rgb):
    a = np.zeros((h, w, 4), np.uint8)
    a[..., :3] = rgb
    a[..., 3] = 255
    return a


def put(a, x, y, rgb):
    h, w = a.shape[:2]
    if 0 <= x < w and 0 <= y < h:
        a[y, x, :3] = rgb


def sparse_points(w, h, spacing, seed, mask=None):
    """Jittered points about `spacing` apart (blue-noise-like), optionally kept where mask > 0.5."""
    rng = RNG(seed)
    pts = []
    for gy in range(0, h, spacing):
        for gx in range(0, w, spacing):
            x, y = gx + int(rng.integers(0, spacing)), gy + int(rng.integers(0, spacing))
            if x < w and y < h and (mask is None or mask[y, x] > 0.5):
                pts.append((x, y))
    return pts


# --- water --------------------------------------------------------------------------------------
DEEP = dict(base=(43, 99, 160), dark=(39, 92, 151), deeper=(36, 86, 143), crest=(58, 125, 184), glint=(127, 184, 224))
SHALLOW = dict(base=(70, 176, 198), dark=(65, 168, 192), deeper=(61, 161, 186), crest=(98, 198, 214), glint=(168, 228, 234))


def water(w, h, seed=1, pal=DEEP, density=26):
    a = canvas(w, h, pal["base"])
    depth = fbm(w, h, 96, seed, octaves=2)
    a[depth < 0.40, :3] = pal["dark"]
    a[depth < 0.30, :3] = pal["deeper"]
    rng = RNG(seed + 7)
    # Wave crests: short arcs, longer where the swell is high, a glint on a few.
    swell = fbm(w, h, 40, seed + 3)
    for x, y in sparse_points(w, h, density, seed + 11):
        n = 3 + int(swell[y, x] * 6)
        for k in range(n):
            put(a, x + k, y - (1 if 0 < k < n - 1 else 0), pal["crest"])
        if rng.random() < 0.3:
            put(a, x + n // 2, y - 1, pal["glint"])
    return a


# --- concrete quay ------------------------------------------------------------------------------
CONCRETE = dict(base=(169, 166, 158), alt=((172, 169, 161), (165, 162, 154), (169, 166, 158)),
                joint=(138, 135, 127), lip=(191, 188, 179), stain=(149, 146, 138), crack=(138, 135, 127))


def concrete(w, h, seed=2, slab=(48, 32), pal=CONCRETE):
    a = canvas(w, h, pal["base"])
    rng = RNG(seed)
    sw, sh = slab
    for r, y0 in enumerate(range(0, h, sh)):
        off = (sw // 2) * (r % 2)
        for x0 in range(-off, w, sw):
            tone = pal["alt"][int(rng.integers(0, len(pal["alt"])))]
            x1, y1 = min(w, x0 + sw), min(h, y0 + sh)
            xs = max(0, x0)
            a[y0:y1, xs:x1, :3] = tone
            a[y0:y1, xs:x1][0, :, :3] = pal["lip"]          # lit top edge
            a[y0:y1, xs:xs + 1, :3] = pal["lip"]            # lit left edge
            if x1 - 1 >= 0:
                a[y0:y1, x1 - 1:x1, :3] = pal["joint"]      # shadowed right edge
            a[y1 - 1:y1, xs:x1, :3] = pal["joint"]          # shadowed bottom edge
            roll = rng.random()
            if roll < 0.10:                                  # a hairline crack
                cx, cy = int(rng.integers(xs + 6, max(xs + 7, x1 - 6))), y0 + 3
                for _ in range(int(rng.integers(6, 14))):
                    put(a, cx, cy, pal["crack"])
                    cx += int(rng.integers(-1, 2)); cy += 1
                    if cy >= y1 - 2:
                        break
            elif roll < 0.15:                                # an oil stain
                cx, cy = int(rng.integers(xs + 8, max(xs + 9, x1 - 8))), int(rng.integers(y0 + 8, max(y0 + 9, y1 - 8)))
                rx, ry = int(rng.integers(3, 7)), int(rng.integers(2, 4))
                for yy in range(-ry, ry + 1):
                    for xx in range(-rx, rx + 1):
                        if (xx / rx) ** 2 + (yy / ry) ** 2 <= 1:
                            put(a, cx + xx, cy + yy, pal["stain"])
    return a


# --- asphalt and road paint ---------------------------------------------------------------------
ASPHALT = dict(base=(74, 74, 80), patch=(70, 70, 76), grit=(90, 90, 98), seam=(58, 58, 64),
               paint=(232, 200, 64), paint_shade=(190, 160, 50))


def asphalt(w, h, seed=3, pal=ASPHALT, lane=True):
    a = canvas(w, h, pal["base"])
    patches = fbm(w, h, 56, seed)
    a[patches < 0.36, :3] = pal["patch"]
    rng = RNG(seed + 5)
    for x, y in sparse_points(w, h, 14, seed + 9):          # grit in tiny clusters, sparse
        put(a, x, y, pal["grit"])
        if rng.random() < 0.4:
            put(a, x + 1, y, pal["grit"])
    if lane:
        y = h // 2 - 1
        for x0 in range(6, w, 28):
            a[y:y + 2, x0:min(w, x0 + 14), :3] = pal["paint"]
            a[y + 2:y + 3, x0:min(w, x0 + 14), :3] = pal["paint_shade"]
    return a


# --- grass --------------------------------------------------------------------------------------
GRASS = dict(base=(79, 138, 60), mid=(90, 151, 68), light=(98, 160, 74), dark=(60, 110, 46), flower=((244, 240, 232), (240, 216, 74)))


def grass(w, h, seed=4, pal=GRASS):
    a = canvas(w, h, pal["base"])
    n = fbm(w, h, 48, seed)
    a[n > 0.60, :3] = pal["mid"]
    a[n > 0.70, :3] = pal["light"]
    rng = RNG(seed + 3)
    for x, y in sparse_points(w, h, 14, seed + 8):           # tufts: a small dark "v"
        put(a, x, y, pal["dark"]); put(a, x - 1, y - 1, pal["dark"]); put(a, x + 1, y - 1, pal["dark"])
        put(a, x, y - 1, pal["light"])
    for x, y in sparse_points(w, h, 46, seed + 13):          # a few flowers, in little groups
        c = pal["flower"][int(rng.integers(0, 2))]
        for _ in range(int(rng.integers(2, 4))):
            put(a, x + int(rng.integers(-3, 4)), y + int(rng.integers(-2, 3)), c)
    return a


# --- sand ---------------------------------------------------------------------------------------
SAND = dict(base=(226, 207, 152), ripple=(240, 226, 180), shadow=(205, 184, 126), shell=(154, 138, 106),
            wet=(184, 158, 102), wet_dark=(156, 134, 86))


def sand(w, h, seed=5, pal=SAND):
    a = canvas(w, h, pal["base"])
    warp = fbm(w, h, 48, seed) * 16
    keep = fbm(w, h, 20, seed + 4)
    for y in range(h):
        for x in range(w):
            if keep[y, x] < 0.5:
                continue
            phase = (y + warp[y, x]) % 15
            if phase < 1:
                a[y, x, :3] = pal["ripple"]
            elif phase < 2:
                a[y, x, :3] = pal["shadow"]
    rng = RNG(seed + 2)
    for x, y in sparse_points(w, h, 40, seed + 6):
        put(a, x, y, pal["shell"]); put(a, x + 1, y, pal["shell"])
    return a


# --- planks -------------------------------------------------------------------------------------
PLANKS = dict(tones=((150, 101, 57), (156, 106, 60), (144, 96, 54)), gap=(74, 46, 24),
              nail=(90, 58, 34), grain=(110, 69, 36))


def planks(w, h, seed=6, pal=PLANKS, board=6):
    a = canvas(w, h, pal["gap"])
    rng = RNG(seed)
    for y0 in range(0, h, board):
        x = -int(rng.integers(0, 40))
        while x < w:
            length = int(rng.integers(56, 112))
            tone = pal["tones"][int(rng.integers(0, len(pal["tones"])))]
            xs, xe = max(0, x), min(w, x + length - 1)
            a[y0:y0 + board - 1, xs:xe, :3] = tone
            if xs < xe and rng.random() < 0.35:
                gy = y0 + int(rng.integers(1, board - 2))
                gx = int(rng.integers(xs, xe))
                a[gy, gx:min(xe, gx + int(rng.integers(4, 12))), :3] = pal["grain"]
            put(a, x + 2, y0 + 2, pal["nail"])
            x += length
    return a


SURFACES = {
    "water (deep)": lambda w, h: water(w, h),
    "water (shallow)": lambda w, h: water(w, h, 9, SHALLOW, 22),
    "concrete quay": lambda w, h: concrete(w, h),
    "asphalt road": lambda w, h: asphalt(w, h),
    "grass": lambda w, h: grass(w, h),
    "sand": lambda w, h: sand(w, h),
    "planks": lambda w, h: planks(w, h),
}


def img(a):
    return Image.fromarray(a, "RGBA")
