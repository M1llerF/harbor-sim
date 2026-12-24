"""The buildings on a board's tracks: factories by product, warehouses by company, and the plots of unbuilt cells."""
import numpy as np
from . import container_island as ci
from . import frames as fr
from . import looks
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


def band(cv, cx, y, r, h, lit, dark):
    """A painted band round a cylinder: it curves with the front and takes the body's light and dark side."""
    for x in range(int(cx - r), int(cx + r) + 1):
        dx = x + 0.5 - cx
        if abs(dx) <= r:
            dip = int(max(1.5, r * 0.7) * (1 - (dx / r) ** 2) ** 0.5)
            cv.paint(rect(cv, x, y + dip, x + 1, y + dip + h), lit if dx < -r * 0.35 else dark)


def gable(cv, x0, x1, y0, ridge, eave, base, lit, dark, wall, light=None):
    """A building with a gabled roof, ridge east-west: lit north slope, darker south slope, south wall."""
    raised(cv, x0, y0, x1, eave, base, lit, wall)
    cv.paint(rect(cv, x0, ridge, x1, eave), dark)
    cv.paint(rect(cv, x0, ridge, x1, ridge + 1), light or lit)
    cv.paint(rect(cv, x0, eave, x1, eave + 1), "ink")


DROP = ("..f..", "..f..", ".fff.", "fffff", "fwfff", ".fff.")
CORN = ("..yy...", ".yoyy..", ".yyoy.g", "gyoyygg", "ggyoygd", ".gdygd.", "..gdd..", "...d...")
CAR_SIGN = ("...wwwww....", "..wccwccw...", ".wcccwcccww.", "wwwwwwwwwwww", ".wkkwwwwkkw.")
SHIRT_SIGN = ("yyy.yyy", "yyyyyyy", "y.yyy.y", "..yyy..", "..yyy..")
DRIVE = 21                                                   # the first of the drive's three rows in a factory cell


def loading_door(cv, x0, y0, w, h, canopy=None):
    """A roller door framed all round, so that it shows on a wall of any colour, with a canopy over it."""
    if canopy:
        cv.paint(rect(cv, x0 - 1, y0 - 2, x0 + w + 1, y0 - 1), canopy)
    cv.paint(rect(cv, x0 - 1, y0 - 1, x0 + w + 1, y0 + h + 1), "ink")
    for y in range(h):
        cv.paint(rect(cv, x0, y0 + y, x0 + w, y0 + y + 1), "steel" if y % 2 == 0 else "steel_dk")


def drive(cv, th, x0, x1, y0):
    """The strip of road between a building's door and the lane."""
    cv.paint(rect(cv, x0, y0, x1, y0 + 3), th["road"][0])


def windows(cv, xs, y0, y1, w=2):
    with cv.tagged(looks.WINDOW):
        for x in xs:
            cv.paint(rect(cv, x, y0, x + w, y1), "asphalt_dk")


# What a factory makes, on a sign beside its door: x in the cell, picture, colors.
SIGNS = {"white": (3, CAR_SIGN, {"k": "ink", "w": "white", "c": "crest"}),
         "yellow": (2, SHIRT_SIGN, {"k": "ink", "y": "yellow"})}


def machine(cv, x0, y0, at, name, frame):
    """A factory's big window on its machine, which stands still in one of its frames."""
    pictures, colours = fr.FRAMES[name]
    x, y, w, h = x0 + at[0], y0 + at[1], len(pictures[0][0]), len(pictures[0])
    cv.paint(rect(cv, x - 1, y - 1, x + w + 1, y + h + 1), "ink")
    cv.blit(x, y, pictures[frame], colours, shadow=())


def factory(cv, x0, y0, color, th):
    """A factory in its 33 x 24 cell. The wall meets the ground at row 20, and its one loading door opens on
    a drive that joins the side lane."""
    o, d = ci.CONTAINER_RGB[color]
    lt = ci.LIGHT[color]
    wall = th["wall"]
    foot = y0 + DRIVE - 1
    canopy = d if color != "white" else "grey3"
    if color == "red":            # foundry: a barred furnace vent on the roof, a small stack, a tall one with a flare
        cylinder(cv, x0 + 7.5, y0 + 1, 2, 6, "ink", "ink", "steel_dk", "steel")
        cylinder(cv, x0 + 28.5, y0 + 5, 2, 11, "ink", "ink", "steel_dk", "steel")
        band(cv, x0 + 28.5, y0 + 8, 2, 2, o, d)
        cv.paint(rect(cv, x0 + 24, y0 + 12, x0 + 27, y0 + 16), "ink")            # flue
        cv.paint(rect(cv, x0 + 24, y0 + 13, x0 + 27, y0 + 15), "steel")
        gable(cv, x0 + 2, x0 + 24, y0 + 6, y0 + 9, y0 + 12, foot, o, d, wall, lt)
        vx, vy = fr.VENT
        cv.paint(rect(cv, x0 + vx - 1, y0 + vy - 1, x0 + vx + 12, y0 + vy + 3), "ink")
        with cv.tagged(looks.LAMP):                              # embers, when it rests
            for x in range(x0 + vx, x0 + vx + 11, 2):
                cv.paint(rect(cv, x, y0 + vy, x + 1, y0 + vy + 2), "red_dk")
        cv.paint(rect(cv, x0 + 4, y0 + 15, x0 + 9, foot), "ink")               # the door for people
        cv.paint(rect(cv, x0 + 5, y0 + 16, x0 + 8, foot), "wood_dk")
        cv.paint(rect(cv, x0 + 7, y0 + 18, x0 + 8, y0 + 19), "yellow_dk")
        cv.paint(rect(cv, x0 + 4, y0 + 14, x0 + 9, y0 + 15), canopy)            # its lintel
    elif color == "blue":         # water works: tanks piped into the bottling shed
        cylinder(cv, x0 + 7, y0 + 1, 5, 11, o, lt, d, o)
        cylinder(cv, x0 + 17, y0 + 3, 4, 10, o, lt, d, o)
        gable(cv, x0 + 22, x0 + 32, y0 + 6, y0 + 9, y0 + 12, foot, o, d, wall, lt)
        px, py, length = fr.PIPE
        cv.paint(rect(cv, x0 + px - 1, y0 + py - 1, x0 + px + length, y0 + py + 3), "ink")
        cv.paint(rect(cv, x0 + px, y0 + py, x0 + px + length, y0 + py + 2), "steel")
        cv.blit(x0 + 5, y0 + 9, DROP, {"f": "foam", "w": "white"}, shadow=())
    elif color == "yellow":       # textile mill: the weaving room shows through the roof
        raised(cv, x0 + 2, y0 + 3, x0 + 31, y0 + 13, foot, o, wall)
        cv.paint(rect(cv, x0 + 2, y0 + 3, x0 + 31, y0 + 4), lt)
        machine(cv, x0, y0, fr.MILL_WINDOW, "loom_yellow", 0)
        windows(cv, [x0 + wx for wx in fr.WINDOWS], y0 + 15, y0 + 18)
        cylinder(cv, x0 + 5.5, y0 + 1, 1.5, 3, "ink", "ink", "steel_dk", "steel", ry=1.5)
    elif color == "green":        # food plant: a conveyor takes corn over the silos to the packing shed
        cylinder(cv, x0 + 7, y0 + 2, 5, 10, o, lt, "grey1", "white")
        cylinder(cv, x0 + 17, y0 + 2, 4, 11, o, lt, "grey1", "white")
        gable(cv, x0 + 22, x0 + 32, y0 + 6, y0 + 9, y0 + 12, foot, o, d, wall, lt)
        cv.blit(x0 + 4, y0 + 9, CORN, {"y": "yellow", "o": "yellow_dk", "g": "green", "d": "green_dk"}, shadow=())
        path = np.zeros((cv.h, cv.w), bool)
        for px, py in fr.CONVEYOR:
            path[y0 + py, x0 + px] = True
        cv.paint(path | shift(path, 0, 1) | shift(path, 0, -1), "ink")
        cv.paint(path, "grey1")
    else:                         # white: assembly plant, flat roof with skylights and a fan unit
        raised(cv, x0 + 2, y0 + 2, x0 + 31, y0 + 13, foot, "white", "white")
        machine(cv, x0, y0, fr.PLANT_WINDOW, "weld_white", 3)
        raised(cv, x0 + 22, y0 + 4, x0 + 29, y0 + 11, y0 + 12, "white", "grey1")
        cv.blit(x0 + 23, y0 + 5, *(lambda f, c: (f[0], c))(*fr.FRAMES["fan"]), shadow=())
    if color in SIGNS:
        x, rows, colours = SIGNS[color]
        with cv.tagged(looks.LAMP):
            cv.blit(x0 + x, y0 + 13, fr.outlined(rows)[0], colours, shadow=())
    dx, dy, w, h = fr.DOORS[color]
    loading_door(cv, x0 + dx, y0 + dy, w, h, canopy)
    drive(cv, th, x0 + dx - 1, x0 + 33, foot + 1)
    cv.pool(x0 + dx + w / 2, foot + 2, w / 2 + 5, 4)


def loading_dock(cv, th, x0, y0, bumpers, doors, w):
    """The platform along a warehouse's wall, its doors standing on it, and a drive in front that joins the side lane."""
    cv.paint(rect(cv, x0 + 3, y0, x0 + 29, y0 + 1), "grey1")
    for dx in doors:
        cv.paint(rect(cv, dx - 1, y0, dx + w + 1, y0 + 1), "ink")
    for bx in bumpers:
        cv.paint(rect(cv, bx, y0, bx + 1, y0 + 1), "yellow")
    cv.paint(rect(cv, x0, y0 + 1, x0 + 29, y0 + 3), th["road"][0])
    for dx in doors:
        cv.pool(dx + w / 2, y0 + 1, w / 2 + 3, 3)


def price_board(x0, y0, x1, y1, cost):
    """The box of an unbuilt cell's price board."""
    tw = len(f"${cost}") * 6 - 1
    bx0, by0 = (x0 + x1) // 2 - tw // 2 - 3, (y0 + y1) // 2 - 7
    return bx0, by0, bx0 + tw + 5, by0 + 11


def plot(cv, x0, y0, x1, y1, cost):
    """An unbuilt track cell: a staked dirt plot with its price board."""
    p = rect(cv, x0 + 2, y0 + 2, x1 - 2, y1 - 2)
    cv.paint(p, "sand_dk")
    cv.paint(p & ~erode(p, 1), "sand_wet")
    for sx, sy in ((x0 + 2, y0 + 2), (x1 - 3, y0 + 2), (x0 + 2, y1 - 4), (x1 - 3, y1 - 4)):
        cv.blit(sx, sy, ["r", "w", "w"], {"r": "red", "w": "wood_dk"})
    bx0, by0, bx1, by1 = price_board(x0, y0, x1, y1, cost)
    with cv.tagged(looks.SIGN):
        raised(cv, bx0, by0, bx1, by1 - 1, by1, "white", "grey3")
        text(cv, f"${cost}", bx0 + 3, by0 + 2, "ink")
    for px in (bx0 + 2, bx1 - 3):
        cv.blit(px, by0 + 12, ["w", "w"], {"w": "wood_dk"})


def forecourt(cv, th, x0, y0, x1, y1):
    f = rect(cv, x0 + 1, y0 + 1, x1 - 1, y1 - 1)
    cv.paint(f, th["court"])
    cv.paint(f & ~erode(f, 1), "ink" if th["court"] in ("asphalt_dk", "steel_dk") else "grey3")


def warehouse(cv, x0, y0, th):
    lit, dark, ridge = th["roof"]
    style = th["warehouse"]
    if style == "gable":          # terracotta gables over stucco, striped awnings over the doors
        gable(cv, x0 + 2, x0 + 30, y0 + 2, y0 + 6, y0 + 10, y0 + 17, lit, dark, th["wall"], ridge)
        for rx in range(x0 + 5, x0 + 30, 7):                    # ridge tiles
            cv.a[y0 + 6, rx] = M["orange_dk"]
        for dx in (x0 + 5, x0 + 19):
            loading_door(cv, dx, y0 + 13, 8, 4)
        for ax in (x0 + 4, x0 + 18):
            for i in range(10):
                cv.paint(rect(cv, ax + i, y0 + 11, ax + i + 1, y0 + 13), "white" if (i // 2) % 2 else "orange")
            cv.paint(rect(cv, ax, y0 + 13, ax + 10, y0 + 14), "ink")
        loading_dock(cv, th, x0, y0 + 17, (x0 + 3, x0 + 14, x0 + 17, x0 + 28), (x0 + 5, x0 + 19), 8)
    elif style == "glass":        # dark parapet roof, skylight ribbon, full glass curtain front, purple fin
        raised(cv, x0 + 2, y0 + 2, x0 + 30, y0 + 9, y0 + 17, dark, "crest")
        cv.paint(rect(cv, x0 + 2, y0 + 2, x0 + 30, y0 + 3), ridge)
        with cv.tagged(looks.WINDOW):
            cv.paint(rect(cv, x0 + 5, y0 + 5, x0 + 27, y0 + 7), "shallow")
        for gx in range(x0 + 4, x0 + 30, 4):
            cv.paint(rect(cv, gx, y0 + 9, gx + 1, y0 + 17), "deep")
        cv.paint(rect(cv, x0 + 2, y0 + 12, x0 + 30, y0 + 13), "deep")
        for k in range(3):                                      # sky reflection
            cv.paint(rect(cv, x0 + 6 + k, y0 + 10 + k, x0 + 7 + k, y0 + 11 + k), "shallow_lt")
        cv.paint(rect(cv, x0 + 2, y0 + 9, x0 + 4, y0 + 17), lit)
        loading_door(cv, x0 + 13, y0 + 12, 9, 5)
        loading_dock(cv, th, x0, y0 + 17, (x0 + 11, x0 + 23), (x0 + 13,), 9)
    elif style == "vault":        # weathered barrel-vault on a plank shed, rust streaks
        raised(cv, x0 + 2, y0 + 2, x0 + 30, y0 + 11, y0 + 17, lit, th["wall"])
        cv.paint(rect(cv, x0 + 2, y0 + 2, x0 + 30, y0 + 4), ridge)
        cv.paint(rect(cv, x0 + 2, y0 + 8, x0 + 30, y0 + 11), dark)
        for rx in range(x0 + 5, x0 + 30, 7):
            cv.paint(rect(cv, rx, y0 + 2, rx + 1, y0 + 11), dark)
        for rx in (x0 + 9, x0 + 24):
            cv.paint(rect(cv, rx, y0 + 8, rx + 1, y0 + 11), "wood")
        for px in range(x0 + 3, x0 + 30, 5):
            cv.paint(rect(cv, px, y0 + 11, px + 1, y0 + 17), "wood")
        cv.paint(rect(cv, x0 + 10, y0 + 12, x0 + 22, y0 + 17), "ink")          # two leaves in a frame
        cv.paint(rect(cv, x0 + 11, y0 + 13, x0 + 15, y0 + 17) | rect(cv, x0 + 17, y0 + 13, x0 + 21, y0 + 17), "wood_dk")
        loading_dock(cv, th, x0, y0 + 17, (), (x0 + 11,), 10)
    elif style == "hub":          # clean parcel hub: striped flat roof, roof conveyor, four dock doors
        raised(cv, x0 + 2, y0 + 2, x0 + 30, y0 + 10, y0 + 17, "white", th["wall"])
        cv.paint(rect(cv, x0 + 2, y0 + 4, x0 + 30, y0 + 5), lit)
        cv.paint(rect(cv, x0 + 6, y0 + 6, x0 + 26, y0 + 8), "steel")
        for bx in (x0 + 9, x0 + 15, x0 + 21):
            cv.paint(rect(cv, bx, y0 + 6, bx + 2, y0 + 8), "sand_dk")
        cv.paint(rect(cv, x0 + 2, y0 + 10, x0 + 30, y0 + 11), lit)
        bays = (x0 + 4, x0 + 11, x0 + 18, x0 + 25)
        for dx in bays:
            loading_door(cv, dx, y0 + 12, 4, 5)
        loading_dock(cv, th, x0, y0 + 17, (x0 + 9, x0 + 16, x0 + 23), bays, 4)
    else:                         # dark sawtooth bunker, razor wire, red lamps, one armoured door
        raised(cv, x0 + 2, y0 + 3, x0 + 30, y0 + 11, y0 + 17, lit, th["wall"])
        for tx in range(x0 + 2, x0 + 30, 5):
            cv.paint(rect(cv, tx + 3, y0 + 3, tx + 5, y0 + 11), dark)
            cv.paint(rect(cv, tx + 4, y0 + 3, tx + 5, y0 + 11), "ink")
        for wx in range(x0 + 2, x0 + 30):
            cv.a[y0 + 1 + (wx % 2), wx] = M["steel"]
        for lx in (x0 + 2, x0 + 29):
            with cv.tagged(looks.LAMP):
                cv.paint(rect(cv, lx, y0 + 3, lx + 1, y0 + 4), ridge)
        loading_door(cv, x0 + 11, y0 + 13, 10, 4)
        cv.paint(rect(cv, x0 + 11, y0 + 12, x0 + 21, y0 + 13), "red")
        loading_dock(cv, th, x0, y0 + 17, (), (x0 + 11,), 10)
