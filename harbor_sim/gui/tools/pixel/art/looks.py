"""The four looks of the table: day, dusk, night and dawn. Each is a fixed table of one tone for every master colour.

A canvas tags every pixel it paints. SCENE pixels take the look's tone. SIGN pixels (crates, prices, money, company
panels) keep their day colour. WINDOW and LAMP pixels light up, and POOL pixels are ground in lamp light."""
from __future__ import annotations

import numpy as np

from .master import MASTER as M

SCENE, SIGN, WINDOW, LAMP, POOL, POOL_IN = range(6)
LOOKS = ("day", "dusk", "night", "dawn")

DUSK = {
    "ink": (22, 14, 24), "white": (239, 184, 177), "grey1": (187, 143, 142), "grey2": (167, 126, 128),
    "grey3": (138, 103, 108), "steel": (112, 88, 106), "steel_dk": (89, 70, 90), "asphalt": (78, 56, 77),
    "asphalt_dk": (61, 43, 66), "deep_dk": (48, 56, 110), "deep": (58, 66, 122), "crest": (104, 88, 140),
    "shallow": (112, 116, 158), "shallow_lt": (164, 134, 162), "foam": (236, 176, 156), "grass_dk": (65, 82, 55),
    "grass": (83, 103, 65), "grass_lt": (101, 120, 74), "sand_lt": (232, 171, 144), "sand": (219, 157, 126),
    "sand_dk": (199, 139, 109), "sand_wet": (179, 120, 93), "wood_lt": (134, 94, 76), "wood": (106, 68, 60),
    "wood_dk": (76, 35, 41), "yellow": (230, 143, 59), "yellow_dk": (170, 97, 46), "red": (178, 29, 53),
    "red_dk": (122, 20, 45), "green": (60, 134, 88), "green_dk": (42, 91, 67), "blue": (65, 79, 139),
    "blue_dk": (46, 53, 104), "orange": (221, 92, 50), "orange_dk": (162, 61, 39), "purple": (130, 61, 142),
    "purple_dk": (89, 38, 105), "teal": (38, 118, 124), "teal_dk": (26, 76, 89), "pink": (223, 77, 128),
    "pink_dk": (160, 46, 94)}
NIGHT = {
    "ink": (10, 11, 22), "white": (124, 134, 172), "grey1": (68, 73, 97), "grey2": (61, 66, 90),
    "grey3": (51, 56, 82), "steel": (52, 60, 92), "steel_dk": (42, 49, 78), "asphalt": (33, 38, 64),
    "asphalt_dk": (25, 29, 51), "deep_dk": (13, 28, 62), "deep": (17, 36, 75), "crest": (33, 62, 106),
    "shallow": (28, 72, 104), "shallow_lt": (42, 94, 124), "foam": (86, 132, 160), "grass_dk": (17, 44, 50),
    "grass": (23, 56, 58), "grass_lt": (31, 68, 66), "sand_lt": (112, 112, 140), "sand": (95, 95, 125),
    "sand_dk": (80, 79, 108), "sand_wet": (62, 62, 92), "wood_lt": (68, 58, 84), "wood": (52, 44, 70),
    "wood_dk": (32, 28, 48), "yellow": (164, 132, 78), "yellow_dk": (112, 86, 66), "red": (118, 32, 58),
    "red_dk": (74, 22, 46), "green": (30, 108, 90), "green_dk": (18, 72, 68), "blue": (38, 66, 134),
    "blue_dk": (26, 44, 92), "orange": (152, 78, 60), "orange_dk": (102, 50, 52), "purple": (88, 60, 150),
    "purple_dk": (56, 38, 98), "teal": (22, 98, 116), "teal_dk": (14, 62, 80), "pink": (150, 68, 130),
    "pink_dk": (100, 42, 88)}
DAWN = {
    "ink": (22, 20, 28), "white": (230, 211, 231), "grey1": (181, 166, 182), "grey2": (162, 147, 162),
    "grey3": (135, 121, 134), "steel": (112, 106, 129), "steel_dk": (91, 85, 107), "asphalt": (79, 70, 89),
    "asphalt_dk": (64, 56, 74), "deep_dk": (58, 88, 140), "deep": (66, 98, 152), "crest": (108, 128, 176),
    "shallow": (112, 164, 192), "shallow_lt": (158, 188, 206), "foam": (240, 206, 204), "grass_dk": (69, 95, 63),
    "grass": (86, 117, 77), "grass_lt": (102, 135, 90), "sand_lt": (221, 196, 187), "sand": (208, 180, 163),
    "sand_dk": (189, 161, 139), "sand_wet": (170, 139, 117), "wood_lt": (144, 97, 79), "wood": (117, 75, 63),
    "wood_dk": (75, 47, 42), "yellow": (212, 163, 79), "yellow_dk": (159, 113, 57), "red": (162, 46, 62),
    "red_dk": (113, 34, 48), "green": (69, 149, 107), "green_dk": (50, 103, 76), "blue": (74, 97, 169),
    "blue_dk": (54, 68, 122), "orange": (202, 110, 63), "orange_dk": (149, 77, 46), "purple": (128, 81, 175),
    "purple_dk": (90, 54, 124), "teal": (52, 134, 151), "teal_dk": (37, 89, 103), "pink": (207, 100, 162),
    "pink_dk": (150, 64, 114)}
TONES = {"day": M, "dusk": DUSK, "night": NIGHT, "dawn": DAWN}

# What shines: windows in one tone, lamps by their own colour. By dawn both are out.
WINDOW_LIT = {"dusk": (250, 190, 92), "night": (255, 214, 116)}
LAMP_LIT = {"red": (255, 78, 66), "red_dk": (255, 138, 52), "yellow": (255, 230, 138), "yellow_dk": (236, 170, 70), "orange": (255, 168, 70),
            "sand_lt": (255, 232, 190),
            "white": (255, 246, 214)}
# The eight tones lamp light gives the ground: road, stone, sand, wood, grass and water.
GLOW = {"dusk": ((74, 56, 50), (124, 96, 76), (176, 134, 92), (222, 174, 112), (252, 214, 150), (150, 88, 44), (112, 112, 52),
                 (84, 84, 116)),
        "night": ((52, 44, 46), (84, 68, 58), (128, 102, 70), (178, 140, 88), (226, 186, 122), (112, 66, 40), (62, 74, 42),
                  (30, 56, 74))}
LAMPLIGHT = (1.0, .80, .52)

_NAMES = list(M)
_KEY = np.array([(r << 16) | (g << 8) | b for r, g, b in M.values()])
_ORDER = np.argsort(_KEY)
_TABLES: dict[str, np.ndarray] = {}


def _nearest(tones, wanted):
    tones = np.array(tones, float)
    return tones[((wanted[:, None] - tones[None]) ** 2 @ np.array([3, 4, 2])).argmin(1)]


def table(look: str) -> np.ndarray:
    """The tone of every master colour under every tag."""
    if look not in _TABLES:
        day, base = (np.array([t[n] for n in _NAMES], float) for t in (M, TONES[look]))
        t = np.stack([base, day, base, day if look not in GLOW else base, base, base])
        if look in GLOW:
            ink = _NAMES.index("ink")
            t[WINDOW] = WINDOW_LIT[look]
            for name, tone in LAMP_LIT.items():
                t[LAMP, _NAMES.index(name)] = tone
            for tag, k in ((POOL, .45), (POOL_IN, .75)):
                t[tag] = _nearest(GLOW[look], base * (1 - k) + day * LAMPLIGHT * k)
                t[tag, ink] = base[ink]
        _TABLES[look] = np.round(t).astype(np.uint8)
    return _TABLES[look]


def apply(picture: np.ndarray, look: str, tag=SCENE) -> np.ndarray:
    """An RGB or RGBA picture of master colours in a look. `tag` is one tag for all of it or one for each pixel.
    Colours outside the palette stay as they are."""
    if look == "day":
        return picture
    p = picture.astype(np.int32)
    key = (p[..., 0] << 16) | (p[..., 1] << 8) | p[..., 2]
    at = np.minimum(np.searchsorted(_KEY[_ORDER], key), len(_KEY) - 1)
    known = _KEY[_ORDER][at] == key
    out = picture.copy()
    out[..., :3] = np.where(known[..., None], table(look)[tag, _ORDER[at]], picture[..., :3])
    return out


def tone(name: str, look: str, tag: int = SCENE) -> tuple[int, int, int]:
    """One master colour in a look."""
    return tuple(int(v) for v in table(look)[tag, _NAMES.index(name)])
