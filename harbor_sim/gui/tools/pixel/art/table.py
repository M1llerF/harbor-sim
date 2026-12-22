"""The full table at 640x360 for a seating, with table-level water depth and an overlap check.

The strait layout (user, 2026-12-21): two rows of 148-row cells with a 36-row strait between them, every quay
facing it -- top-row boards and the Bank have their quay at the bottom, bottom-row boards and the Island on
top. The strait's upper row is the anchorage (13 places; ships at sea), its lower row the passage (the one
ship under way). The 28-row control strip is below.
Water: one calm base with sparse crests; it darkens only with distance from land (deep channels between
cells, lighter near every coast and quay), so the dark areas have a reason to be where they are."""
import numpy as np
from PIL import Image

from . import board as b3
from . import container_island as ci
from . import offshore_bank as ob
from .ground import DEEP, RNG, fbm, water
from .master import MASTER as M
from .master import colours, snap
from .ship import ship_pixels

ROW_H, STRAIT = 148, 36
BOTTOM = ROW_H + STRAIT                                   # 184
STRIP = BOTTOM + ROW_H                                    # 332: the control strip
CELLS = {"P1": (0, 0), "bank": (213, 0), "P3": (427, 0), "P2": (0, BOTTOM), "island": (213, BOTTOM), "P4": (427, BOTTOM)}
QUAY = {"P1": "bottom", "P3": "bottom", "P2": "top", "P4": "top"}
ANCHOR_Y, PASSAGE_Y = ROW_H + 1, ROW_H + 19              # ship rows in the strait
ANCHORAGE = [8 + 48 * k for k in range(13)]              # x of the 13 places at anchor
NATURAL = {M[c] for c in ("sand", "sand_lt", "sand_dk", "sand_wet", "shallow", "shallow_lt", "foam", "grass", "grass_lt",
                          "grass_dk", "deep", "crest", "deep_dk")}


def calm_water(seed=1):
    pal = dict(DEEP, dark=DEEP["base"], deeper=DEEP["base"])
    a = water(640, 360, seed=seed, pal=pal, density=22)[..., :3].copy()
    return np.array(snap(Image.fromarray(a, "RGB")).convert("RGB"))


def coast_variety(cv, land, seed, keep_clear):
    """Natural variation along a shore: rocky stretches and wet sand where low-frequency noise says so;
    a rock goes only where every pixel under it is natural shore or water, never on built ground."""
    h, w = land.shape
    ring = land & ~ci.erode(land, 3)
    n = fbm(w, h, 34, seed)
    natural = np.zeros((h, w), bool)
    for c in NATURAL:
        natural |= np.all(cv.a == c, axis=-1)
    natural &= ~ci.dilate(keep_clear, 3)
    beach = ring & natural
    cv.paint(beach & (n < 0.36) & ~ci.erode(land, 1), "sand_wet")             # wet sand on low stretches
    rng = RNG(seed)
    pts = np.argwhere(beach & (n > 0.6))
    rng.shuffle(pts)
    placed = np.zeros((h, w), bool)
    for py, px in pts[:60]:
        spr = ci.ROCK_BIG if rng.random() < 0.55 else ci.ROCK_SMALL
        sh, sw = len(spr), len(spr[0])
        y0, x0 = py - sh // 2, px - sw // 2
        if y0 < 1 or x0 < 1 or y0 + sh + 2 >= h or x0 + sw + 2 >= w:
            continue
        box = (slice(y0, y0 + sh + 2), slice(x0, x0 + sw + 2))
        if natural[box].all() and not placed[box].any():
            cv.blit(x0, y0, spr, ci.ROCK_C)
            placed[box] = True


def box_blur(m, r):
    """Mean of a float mask over a (2r+1)^2 box, by integral image."""
    h, w = m.shape
    pad = np.pad(m, r + 1, mode="edge").cumsum(0).cumsum(1)
    k = 2 * r + 1
    return (pad[k:k + h, k:k + w] - pad[0:h, k:k + w] - pad[k:k + h, 0:w] + pad[0:h, 0:w]) / (k * k)


def depth(table, seed=1):
    """Open water darkens away from anything that is not open water: the land mask blurred twice gives a
    smooth 'nearness', and water with little land near it turns deep."""
    deep = np.array(M["deep"])
    open_water = np.zeros(table.shape[:2], bool)
    for c in ("deep", "crest", "deep_dk"):
        open_water |= np.all(table == np.array(M[c]), axis=-1)
    near = box_blur(box_blur((~open_water).astype(float), 9), 9)
    wob = fbm(640, 360, 40, seed + 5)
    dark = np.all(table == deep, axis=-1) & (near + 0.05 * (wob - 0.5) < 0.12)
    table[dark] = M["deep_dk"]
    return table


def wake(cv, x, y, heading):
    """Foam trailing a ship under way: heading +1 east (bow east), -1 west."""
    tail = x - 1 if heading > 0 else x + 43
    for k, (dx, dy) in enumerate(((0, 5), (-2, 4), (-3, 9), (-5, 3), (-6, 10), (-9, 6), (-12, 8))):
        px = tail + dx * heading
        if 0 <= px < cv.w:
            cv.a[y + dy, px] = M["foam" if k < 4 else "crest"]


def compose(seats, bank_state, island_cargo, island_ships, bank_ships, at_anchor=(), under_way=None, seed=1):
    """seats: {'P1': (player, state, ships), ...}; empty seats are open sea. at_anchor: (place, player, cargo)
    for ships at sea; under_way: (x, player, cargo) for the one ship moving along the passage, bow east."""
    table = calm_water(seed)
    seated = tuple(p for p, _, _ in seats.values())
    for key, (player, state, ships) in seats.items():
        x, y = CELLS[key]
        cv = b3.build(table[y:y + ROW_H, x:x + 213].copy(), player, state, ships, QUAY[key])
        assert not cv.problems, (key, cv.problems)
        table[y:y + ROW_H, x:x + 213] = np.array(snap(Image.fromarray(cv.a, "RGB")).convert("RGB"))
    x, y = CELLS["bank"]
    cv = ob.build(table[y:y + ROW_H, x:x + 214].copy(), seated=seated, **bank_state)
    land = _land(cv.a)
    coast_variety(cv, land, 61, _built(cv.a))
    ob.dock_ships(cv, bank_ships)
    table[y:y + ROW_H, x:x + 214] = np.array(snap(Image.fromarray(cv.a, "RGB")).convert("RGB"))
    x, y = CELLS["island"]
    cv, land = ci.build(table[y:y + ROW_H, x:x + 214].copy(), island_cargo, seated=seated)
    coast_variety(cv, land, 62, _built(cv.a))
    ci.dock_ships(cv, island_ships)
    table[y:y + ROW_H, x:x + 214] = np.array(snap(Image.fromarray(cv.a, "RGB")).convert("RGB"))
    table = depth(table, seed)
    cv = ci.Canvas(table)
    for place, player, cargo in at_anchor:
        cv.blit_pixels(ship_pixels(ANCHORAGE[place], ANCHOR_Y, player, cargo), shadow=((1, 1), (1, 2)))
    if under_way:
        ux, player, cargo = under_way
        wake(cv, ux, PASSAGE_Y, +1)
        cv.blit_pixels(ship_pixels(ux, PASSAGE_Y, player, cargo), shadow=((1, 1), (1, 2)))
    table[STRIP:360] = (28, 30, 38)
    return Image.fromarray(table, "RGB")

def _land(a):
    water_c = [M[c] for c in ("deep", "crest", "deep_dk", "shallow", "shallow_lt", "foam")]
    w = np.zeros(a.shape[:2], bool)
    for c in water_c:
        w |= np.all(a == c, axis=-1)
    return ~w


def _built(a):
    """Anything man-made: every colour that is not shore, grass or water."""
    nat = np.zeros(a.shape[:2], bool)
    for c in NATURAL:
        nat |= np.all(a == c, axis=-1)
    return ~nat


# a consistent 4-player game: P1 Kraken, P2 United Miscellany (you), P3 Saint Krill, P4 Blackreef.
# Four companies, so four ships in all: Blackreef's visits your quay, yours is at Kraken's,
# Kraken's is at the island, Saint Krill's is at anchor in the strait (it has just left the bank).
FOUR = dict(
    seats={"P1": ("purple", dict(factories=("blue", "white"), warehouses=2, factory={3: ("blue",), 1: ("white", "white")},
                                 harbor={5: ("red",)}, cash=11, loans=0), (("orange", ()),)),
           "P2": ("orange", b3.MIDGAME, (("black", ((0, "red"), (1, "white"))),)),
           "P3": ("pink", dict(factories=("green",), warehouses=2, factory={2: ("green", "green")},
                               harbor={6: ("yellow",)}, cash=23, loans=0), ()),
           "P4": ("black", dict(factories=("yellow", "red"), warehouses=1, factory={4: ("yellow",), 2: ("red",)},
                                harbor={}, cash=6, loans=2), ())},
    bank_state=dict(lots_cargo=(("red", "blue"), ("yellow",), ()),
                    holding={"orange": ("red", "red"), "black": ("yellow", "white", "green", "red", "blue")},
                    money=("purple", 5, 1)),
    island_cargo={"orange": ("red", "white", "yellow"), "purple": ("green", "green", "blue", "white", "red", "yellow",
                                                                    "green"), "black": ("white", "blue", "red", "yellow")},
    island_ships=(("purple", ((0, "blue"), (1, "red"), (2, "green"))),),
    bank_ships=(),
    at_anchor=((6, "pink", ((0, "white"),)),),
)
