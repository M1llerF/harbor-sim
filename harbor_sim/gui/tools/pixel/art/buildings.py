"""The buildings on a board's tracks: factories by product, warehouses by company, and the plots of unbuilt cells."""
import numpy as np
from . import container_island as ci
from .container_island import dilate, erode, shift
from .master import MASTER as M
from .offshore_bank import raised, rect, text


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
