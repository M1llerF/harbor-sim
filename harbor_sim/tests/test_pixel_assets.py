"""The pixel skin's prepared images (gui/assets/pixel/, built locally from the licensed pack):
every request exists at every scale and fits its box, the ship's bays sit on the scene's hold
sections, and the container colours stay apart, also for deuteranopes. Skipped when the images
are not built (they are git-ignored: the pack's art may not be shared)."""

import itertools
import math

import numpy as np
import pytest

from harbor_sim import components as C
from harbor_sim.gui.assets_index import SCALES
from harbor_sim.gui.scene import HOLD_SECTIONS, SHIP_SCALE, SURFACE_SIZES, Surface, asset_requests
from harbor_sim.gui.skins import PHOTO, PIXEL, SKINS, Skin, resolve

pytestmark = pytest.mark.skipif(not PIXEL.available(), reason="pixel assets not built: " + PIXEL.built_by)

SURFACES = {f"board-{p.value}" for p in C.PLAYER_COLORS} | {"container-island", "offshore-island"}


def load(path):
    Image = pytest.importorskip("PIL.Image")
    return np.array(Image.open(path).convert("RGBA"))


def tall(asset: str) -> float:
    """How much longer than its box a piece's image may be (a factory's stack, in its track cell)."""
    pieces = pytest.importorskip("harbor_sim.gui.tools.pixel.pieces")
    recipe = pieces.RECIPES.get(asset)
    return recipe.tall if recipe else 1.0


def turned_size(w: float, h: float, angle: int) -> tuple[float, float]:
    c, s = abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle)))
    return w * c + h * s, w * s + h * c


def visible(data, threshold=24):
    ys, xs = np.nonzero(data[..., 3] >= threshold)
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def _png_size(path) -> tuple[int, int]:
    import struct
    with open(path, "rb") as f:
        header = f.read(24)
    assert header[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", header[16:24])


def test_every_request_and_the_sea_are_prepared_at_every_scale():
    requests = asset_requests()
    for scale in SCALES:
        for asset, w, h, angle in requests:
            path = PIXEL.asset_file(scale, asset, w, h, angle)
            assert path.is_file(), f"missing {path.name} at scale {scale}: {PIXEL.built_by}"
            pw, ph = _png_size(path)
            tw, th = turned_size(max(1, round(w * scale)), max(1, round(round(h * tall(asset)) * scale)), angle)
            assert pw <= tw + 1 and ph <= th + 1, (path.name, pw, ph, tw, th)
        name, side = PIXEL.sea_tile
        assert PIXEL.asset_file(scale, name, side, side).is_file()
    # The shared player-aid card and bills come from the photo skin's images.
    assert all(PIXEL.root(name) == PHOTO.folder for name in PIXEL.shared)
    total = sum(p.stat().st_size for p in PIXEL.folder.rglob("*.png"))
    assert total < 40 * 2 ** 20


def test_visible_pixels_fit_their_boxes():
    """Surfaces fill their box exactly; pieces lie inside theirs, centred (the ship is centred on
    its deck, so its hull may sit off-centre); nothing is cut off at the canvas edge."""
    for scale in (SCALES[0], 0.8, SCALES[-1]):
        for asset, w, h, angle in sorted(asset_requests()):
            if asset in PIXEL.shared:
                continue
            path = PIXEL.asset_file(scale, asset, w, h, angle)
            data = load(path)
            ph, pw = data.shape[:2]
            tw, th = turned_size(max(1, round(w * scale)), max(1, round(round(h * tall(asset)) * scale)), angle)
            x0, y0, x1, y1 = visible(data)
            assert x1 - x0 <= tw + 1 and y1 - y0 <= th + 1, (path.name, (x0, y0, x1, y1), tw, th)
            if asset in SURFACES:
                assert (pw, ph) == (math.floor(tw + 1e-6), math.floor(th + 1e-6)), path.name
                assert (data[..., 3] > 0).mean() > 0.8, path.name  # land fills the board, water cut out
            elif not asset.startswith("ship-"):
                assert abs((x0 + x1) / 2 - pw / 2) <= 1.5 and abs((y0 + y1) / 2 - ph / 2) <= 1.5, path.name
            if asset in SURFACES:
                continue
            # Nothing is cut off: whatever touches the canvas edge is the dark outline.
            for edge in (data[0], data[-1], data[:, 0], data[:, -1]):
                solid = edge[edge[..., 3] >= 128]
                assert (solid[:, :3].max(axis=1) <= 80).all() if len(solid) else True, path.name


def _luminance(data, x, y):
    """Bilinear luminance of an RGBA image at a sub-pixel point (pixel centres at +0.5)."""
    h, w = data.shape[:2]
    x, y = min(max(x - 0.5, 0), w - 1.001), min(max(y - 0.5, 0), h - 1.001)
    x0, y0 = int(x), int(y)
    fx, fy = x - x0, y - y0
    lum = data[y0:y0 + 2, x0:x0 + 2, :3].astype(float) @ np.array([0.299, 0.587, 0.114])
    return (lum[0, 0] * (1 - fx) * (1 - fy) + lum[0, 1] * fx * (1 - fy) + lum[1, 0] * (1 - fx) * fy
            + lum[1, 1] * fx * fy)


@pytest.mark.parametrize("player", list(C.PLAYER_COLORS))
def test_ship_bays_line_up_with_the_hold_sections(player):
    """At the largest scale and every quarter heading, walking along the line through the hold
    sections' centres, the dark steel hatch bays form five runs between lighter deck, each centred
    within 1 px of its HOLD_SECTIONS section (edges found to a fraction of a pixel)."""
    scale = SCALES[-1]
    w, h = SURFACE_SIZES[Surface.SHIP]
    length, beam = w * SHIP_SCALE * scale, h * SHIP_SCALE * scale
    request = next(r for r in asset_requests() if r[0] == f"ship-{player.value}" and r[3] == 0)
    for heading in (0, 90, 180, 270):
        data = load(PIXEL.asset_file(scale, request[0], request[1], request[2], heading))
        ph, pw = data.shape[:2]
        c, s = math.cos(math.radians(heading)), math.sin(math.radians(heading))
        v = HOLD_SECTIONS[0].center[1]

        def at(u):
            dx, dy = (u - 0.5) * length, (v - 0.5) * beam
            return pw / 2 + dx * c - dy * s, ph / 2 + dx * s + dy * c

        hatch = _luminance(data, *at(HOLD_SECTIONS[2].center[0]))
        deck = _luminance(data, *at((HOLD_SECTIONS[1].x1 + HOLD_SECTIONS[2].x0) / 2))
        assert deck - hatch >= 20, (player, heading, hatch, deck)  # bays read darker than the deck
        cut = (hatch + deck) / 2
        us = np.arange(HOLD_SECTIONS[0].x0 - 0.01, HOLD_SECTIONS[-1].x1 + 0.01, 0.1 / length)
        lums = np.array([_luminance(data, *at(u)) for u in us])
        dark = lums < cut
        runs, start = [], None
        for k in range(1, len(us)):
            if dark[k] and not dark[k - 1]:
                start = us[k - 1] + (us[k] - us[k - 1]) * (lums[k - 1] - cut) / (lums[k - 1] - lums[k])
            elif not dark[k] and dark[k - 1] and start is not None:
                end = us[k - 1] + (us[k] - us[k - 1]) * (cut - lums[k - 1]) / (lums[k] - lums[k - 1])
                runs.append((start, end))
                start = None
        runs = [r for r in runs if (r[1] - r[0]) * length >= 3]
        assert len(runs) == 5, (player, heading, [(round(a, 3), round(b, 3)) for a, b in runs])
        for (a, b), section in zip(runs, HOLD_SECTIONS):
            assert abs((a + b) / 2 - section.center[0]) * length <= 1.0, (player, heading, a, b, section)


# --- colour distinctness ----------------------------------------------------------------------------

def _linear(rgb):
    c = np.asarray(rgb, float) / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _srgb(linear):
    c = np.clip(linear, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055) * 255


def _lab(rgb):
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = m @ _linear(rgb) / np.array([0.9505, 1.0, 1.089])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])


# Machado, Oliveira and Fernandes (2009), full-severity deuteranopia, on linear RGB.
DEUTERANOPIA = np.array([[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413],
                         [-0.011820, 0.042940, 0.968881]])


def _deuteranope(rgb):
    return _srgb(DEUTERANOPIA @ _linear(rgb))


def test_the_five_container_colours_stay_apart():
    """The roof colour of each container sprite (its most common colour) differs from every other
    by a clear CIE76 distance, with normal vision and under a deuteranopia simulation."""
    scale = SCALES[-1]
    request = max((r for r in asset_requests() if r[0] == "container-red" and r[3] == 0), key=lambda r: r[1])
    roofs = {}
    for color in C.COLORS:
        data = load(PIXEL.asset_file(scale, f"container-{color.value}", request[1], request[2], 0))
        opaque = data[data[..., 3] == 255][:, :3]
        values, counts = np.unique(opaque, axis=0, return_counts=True)
        roofs[color] = values[counts.argmax()]
    for a, b in itertools.combinations(C.COLORS, 2):
        normal = np.linalg.norm(_lab(roofs[a]) - _lab(roofs[b]))
        deutan = np.linalg.norm(_lab(_deuteranope(roofs[a])) - _lab(_deuteranope(roofs[b])))
        assert normal >= 30, (a, b, normal)
        assert deutan >= 15, (a, b, deutan)


# --- skins --------------------------------------------------------------------------------------------

def test_a_skin_without_its_images_falls_back_to_photo(tmp_path, monkeypatch):
    missing = Skin("pixel", tmp_path / "pixel", sea="#000000", built_by="build it")
    monkeypatch.setitem(SKINS, "pixel", missing)
    skin, note = resolve("pixel")
    assert skin is PHOTO and "build it" in note
    assert resolve("photo") == (PHOTO, "")
    monkeypatch.undo()
    assert resolve(None) == (PIXEL, "")
