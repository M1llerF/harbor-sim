"""The game's master palette: every pixel of every asset snaps to one of these. Shared entries
across materials (one outline, shared greys, one yellow for paint, containers and the duck)."""
import numpy as np
from PIL import Image

MASTER = {
    # neutrals
    "ink": (20, 18, 16), "white": (246, 242, 232), "grey1": (191, 188, 179), "grey2": (169, 166, 158),
    "grey3": (138, 135, 127), "steel": (110, 116, 124), "steel_dk": (86, 92, 100), "asphalt": (74, 74, 80),
    "asphalt_dk": (56, 57, 64),
    # water
    "deep_dk": (37, 88, 146), "deep": (43, 99, 160), "crest": (58, 125, 184), "shallow": (70, 176, 198),
    "shallow_lt": (98, 198, 214), "foam": (168, 228, 234),
    # land
    "grass_dk": (60, 110, 46), "grass": (79, 138, 60), "grass_lt": (98, 160, 74),
    "sand_lt": (240, 226, 180), "sand": (226, 207, 152), "sand_dk": (205, 184, 126), "sand_wet": (184, 158, 102),
    "wood_lt": (156, 106, 60), "wood": (125, 79, 44), "wood_dk": (74, 46, 24),
    # colour pairs (main, shade): containers, players, signs
    "yellow": (240, 190, 48), "yellow_dk": (176, 128, 30),
    "red": (186, 36, 42), "red_dk": (124, 24, 30),
    "green": (52, 180, 96), "green_dk": (34, 122, 64),
    "blue": (58, 104, 178), "blue_dk": (38, 70, 124),
    "orange": (232, 120, 34), "orange_dk": (168, 80, 20),
    "purple": (130, 78, 182), "purple_dk": (86, 48, 124),
    "teal": (28, 158, 154), "teal_dk": (16, 102, 100),
    "pink": (232, 98, 158), "pink_dk": (164, 58, 106),
}
_P = np.array(list(MASTER.values()), dtype=np.int32)
_W = np.array([3, 4, 2], dtype=np.int32)   # perceptual-ish weights for R, G, B


def snap(img: Image.Image) -> Image.Image:
    """Every visible pixel moved to its nearest master colour (weighted RGB); alpha kept, halftones cut."""
    a = np.array(img.convert("RGBA"))
    rgb = a[..., :3].reshape(-1, 1, 3).astype(np.int32)
    d = (((rgb - _P[None]) ** 2) * _W).sum(-1)
    out = _P[d.argmin(1)].reshape(a.shape[0], a.shape[1], 3).astype(np.uint8)
    a[..., :3] = out
    a[..., 3] = np.where(a[..., 3] >= 128, 255, 0)
    return Image.fromarray(a, "RGBA")


def colours(img: Image.Image) -> int:
    a = np.array(img.convert("RGBA"))
    vis = a[a[..., 3] > 0][:, :3]
    return len(np.unique(vis, axis=0))
