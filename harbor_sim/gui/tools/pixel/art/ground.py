"""Calm water, and the noise and scatter helpers the other ground is drawn with (approved 2026-12-21).
Variation is grouped into big shapes (slabs, patches, ripples); detail is sparse and never on a grid."""
import numpy as np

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
