"""Frames of everything on the pixel table that moves: trucks, machines, doors, building sites, people, animals.

FRAMES maps a name to (frames, colours). A frame is a tuple of text rows, "." clear, and colours names each
letter in the master palette. The letters C and D stand for a company's main colour and its shade. Things face
east. Pictures drawn here again and again are made by small helpers, so a new size needs no new drawing."""
from __future__ import annotations

import math

import numpy as np

COMPANY = "CD"


class Grid:
    """A small picture of letters that rectangles are painted on."""

    def __init__(self, w, h):
        self.a = np.full((h, w), ".")

    def rect(self, x0, y0, x1, y1, letter):
        self.a[max(y0, 0):y1, max(x0, 0):x1] = letter
        return self

    def rows(self):
        return tuple("".join(row) for row in self.a)


def turned(rows):
    """The picture a quarter turn to the left: what faced east faces north."""
    return tuple("".join(row[len(row) - 1 - i] for row in rows) for i in range(len(rows[0])))


def mirrored(rows):
    return tuple(rows[::-1])


# --- roads ---------------------------------------------------------------------------------------
TRUCK_E = ("kkkkkkkk.",
           "kCCCCDkwk",
           "kCCCCDkwk",
           "kkkkkkkk.")
TRUCK = {"k": "ink", "w": "white", "s": "steel", "a": "steel_dk"}
GARAGE_ROWS = 6                     # rows of a side lane the garage takes, at the end away from the quay
GARAGE_DARK = 3                     # of those, the rows nearest the panel where a truck is out of sight
GARAGE = ("g.....g",                # the ramp of a lane that ends at the bottom, turned over for one at the top
          "gaaaaag",
          "gaaaaag",
          "gkkkkkg",
          "kkkkkkk",
          "ykykyky")

# --- factories -----------------------------------------------------------------------------------
# A factory's loading door in its 33 x 24 cell: x, y, w, h. Its foot opens on the drive to the lane.
DOORS = {"red": (12, 15, 10, 5), "blue": (23, 15, 8, 5), "yellow": (12, 15, 10, 5), "green": (23, 15, 8, 5),
         "white": (19, 15, 10, 5)}
CONVEYOR = [(x, 4) for x in range(8, 21)] + [(21, 5), (22, 6), (23, 7), (24, 8), (25, 8)]    # silos to shed roof
PIPE = (6, 15, 16)                  # x, y, length: tank to tank to bottling shed, 2 high
WINDOWS = (24, 28)                  # the mill's small windows, 2 wide
VENT = (6, 7)                       # the foundry's barred furnace vent, 11 x 2
FLARE = (26, 1)                     # and the flame on its tall stack, 5 x 5
MILL_WINDOW = (10, 4)               # its big one on the weaving room, 18 x 9
PLANT_WINDOW = (4, 3)               # the assembly plant's big one, 16 x 9


def shutter(w, h, shut):
    """A roller door with its lowest `h - shut` rows open on the dark inside."""
    g = Grid(w, h).rect(0, 0, w, h, "k")
    for y in range(shut):
        g.rect(0, y, w, y + 1, "s" if y % 2 == 0 else "d")
    return g.rows()


def along(path, every, letter, size=1):
    """Things `size` long and a few pixels apart moving along a path, one step a frame; the picture starts at (0, 0)."""
    w, h = max(x for x, _ in path) + 1, max(y for _, y in path) + 1
    frames = []
    for k in range(every):
        g = Grid(w, h)
        for i, (x, y) in enumerate(path):
            if (i - k) % every < size:
                g.a[y, x] = letter
        frames.append(g.rows())
    return tuple(frames)


def weaving(period=6):
    """Behind the mill's big window: a spool of yarn turns, its thread runs to a roller, checked cloth comes down."""
    frames = []
    for k in range(period):
        g = Grid(18, 9).rect(0, 0, 18, 9, "n")
        g.rect(0, 0, 8, 1, "e").rect(0, 8, 8, 9, "e")                                     # the spool
        for y in range(1, 8):
            wide = 1 if y in (1, 7) else 0
            g.rect(1 + wide, y, 7 - wide, y + 1, "yo"[y % 2])
            if y % 2 and 1 + wide <= 6 - k % 6 < 7 - wide:
                g.a[y, 6 - k % 6] = "y"
        g.rect(7, 3, 9, 4, "y").rect(8, 2, 10, 3, "y").rect(9, 0, 18, 2, "b").rect(9, 0, 10, 2, "e").rect(17, 0, 18, 2, "e")
        for y in range(2, 9):                                                               # the cloth
            for x in range(10, 17):
                line = (y - k) % 6
                g.a[y, x] = "w" if line in (0, 3) or x in (11, 15) else "y"
        frames.append(g.rows())
    return tuple(frames)


ARM_DOWN = ("......ooo.......", ".....ookoo......", "....oo...oo.....", "....ok...ooo....", ".........oko....", ".........ooo....", ".........ooo....", "........ooooo...")
ARM_UP = ("...oooooo.......", "..oo...okoo.....", "..ok.....oo.....", ".........ooo....", ".........oko....", ".........ooo....", ".........ooo....", "........ooooo...")
CAR = ("..wwww..", ".wkkwkw.", "wwwwwwww", ".kk..kk.")
SPARK = (("w.w", ".y.", "w.w"), (".y.", "ywy", ".y."))


def welding():
    """Behind the plant's big window: cars ride on a belt, and a jointed robot arm bends down and welds each."""
    frames = []
    for arm, boxes, spark in ((ARM_DOWN, (1,), 0), (ARM_DOWN, (1,), 1), (ARM_DOWN, (1,), 0), (ARM_UP, (1,), None),
                              (ARM_UP, (4, -8), None), (ARM_UP, (7, -5), None), (ARM_UP, (10, -2), None), (ARM_UP, (13, 1), None)):
        g = Grid(16, 9).rect(0, 0, 16, 9, "c").rect(0, 8, 16, 9, "k")
        shift = boxes[0] % 2
        for x in range(shift, 16, 2):
            g.a[8, x] = "s"
        for x, y, rows in ((0, 0, arm), *((x, 4, CAR) for x in boxes), *([] if spark is None else [(4, 2, SPARK[spark])])):
            for dy, row in enumerate(rows):
                for dx, c in enumerate(row):
                    if c != "." and 0 <= x + dx < 16:
                        g.a[y + dy, x + dx] = c
        frames.append(g.rows())
    return tuple(frames)


FAN = ((".dwd.", "ddwdd", "wwgww", "ddwdd", ".dwd."), (".ddd.", "dwdwd", "ddgdd", "dwdwd", ".ddd."))


def kernels(every=6):
    """Corn on the conveyor, in heaps two pixels high."""
    frames = []
    for k in range(every):
        g = Grid(26, 9)
        for i, (x, y) in enumerate(CONVEYOR):
            if (i - k) % every < 3:
                g.a[y, x] = "g"
                if (i - k) % every == 1:
                    g.a[y - 1, x] = "g"
        frames.append(g.rows())
    return tuple(frames)


FLAME = (("..o..", ".oy..", ".oyo.", ".yyo.", "..y.."), ("...o.", "..oo.", ".oyo.", ".oyy.", "..y.."),
         (".....", ".o...", ".oyo.", ".yyo.", "..y.."), (".....", "..o..", "..yo.", ".oyy.", "..y.."))
EMBERS = (("o.o.o.o.o.o", "o.y.o.o.y.o"), ("o.o.o.o.o.o", "o.y.y.o.o.o"), ("o.o.o.o.o.o", "o.o.y.o.o.y"),
          ("o.o.o.o.o.o", "y.o.o.o.y.o"))


# --- building sites ------------------------------------------------------------------------------
def site(w, h, roof, front):
    """Three stages of a building between `roof` and `front` rows: frame, half walled, under sheets."""
    frames = []
    for stage in range(3):
        g = Grid(w, h).rect(1, 1, w - 1, h - 1, "e").rect(2, 2, w - 2, h - 2, "d")
        x0, x1 = 3, w - 3
        if stage < 2:
            g.rect(x0, roof + 4, x1, front, "g")                                 # the slab
            if stage:                                                            # the lower wall is up
                g.rect(x0, front - 4, x1, front, "b").rect(x0, front - 1, x1, front, "h")
            for x in (x0 + round(i * (x1 - x0 - 2) / 3) for i in range(4)):
                g.rect(x, roof, x + 2, front, "k").rect(x, roof, x + 1, front, "y")
            g.rect(x0, roof, x1, roof + 1, "y").rect(x0, roof + 1, x1, roof + 2, "k")
            if stage:
                g.rect(x0, roof + 5, x1, roof + 6, "y").rect(x0, roof + 6, x1, roof + 7, "k")
        else:                                                                    # sheets in the company's colour
            g.rect(x0 - 1, roof - 1, x1 + 1, front + 1, "k").rect(x0, roof, x1, roof + 5, "w").rect(x0, roof + 5, x1, front, "C")
            for x in range(x0 + 4, x1, 6):
                g.rect(x, roof + 5, x + 1, front, "D")
            g.rect(x0, roof + 5, x1, roof + 6, "D")
        frames.append(g.rows())
    return tuple(frames)


SITE = {"d": "sand_dk", "e": "sand_wet", "g": "grey2", "k": "ink", "y": "yellow", "b": "red_dk", "h": "red", "w": "white"}

# --- people and animals --------------------------------------------------------------------------
PERSON = {"k": "ink", "s": "sand", "w": "wood_lt", "m": "white"}
GULL = {"w": "white", "g": "grey2", "k": "ink", "y": "yellow", "o": "orange", "f": "shallow", "b": "blue_dk"}
DUCK = {"k": "ink", "l": "sand_lt", "w": "sand_dk", "y": "yellow", "o": "orange", "d": "wood_dk"}
OCTO = {"k": "ink", "o": "purple", "d": "purple_dk", "w": "white"}

LEVIATHAN = (180, 44)


def leviathan(k, frames=6):
    """A long necked sea monster from above, swimming east: b its body, e a soft edge around it."""
    w, h = LEVIATHAN
    turn = 2 * math.pi * k / frames
    yy, xx = np.mgrid[0:h, 0:w] + 0.5
    depth = np.full((h, w), -9.0)                     # how far inside the body a pixel is

    def add(d):
        np.maximum(depth, d, out=depth)

    def spine(x):
        """The body sways little, the tail a lot."""
        loose = max(0.0, (92 - x) / 92)
        return h / 2 + (1.0 + 9.0 * loose) * math.sin(x / 19 + turn)
    for x in range(4, 176):
        if x < 70:                                    # the tail, from a thin tip
            r = 0.8 + 6.4 * (x / 70) ** 1.5
        elif x < 122:                                 # the trunk
            r = 7.2 + 4.6 * math.sin(math.pi * (x - 70) / 52)
        elif x < 160:                                 # the neck
            r = 7.2 - 4.2 * min(1.0, (x - 122) / 16)
        else:                                         # the head
            r = 3.0 + 2.6 * math.sin(math.pi * min(1.0, (x - 158) / 17))
        add(r - np.hypot(xx - x, yy - spine(x)))
    for root, length, phase in ((112, 15, 0.0), (80, 12, 1.6)):         # two pairs of flippers, rowing
        sweep = 0.95 + 0.38 * math.sin(turn + phase)
        for side in (-1, 1):
            for i in range(length + 1):
                t = i / length
                x = root - math.sin(sweep) * i * 0.9
                y = spine(root) + side * (7 + math.cos(sweep) * i * 1.05)
                add(4.2 * (1 - t) ** 0.6 + 0.7 - np.hypot(xx - x, yy - y))
    for side in (-1, 1):                                                # the tail's fluke
        for i in range(9):
            add(1.8 - 0.15 * i - np.hypot(xx - (8 - i * 0.7), yy - (spine(6) + side * i)))
    g = Grid(w, h)
    g.a[depth > 0] = "e"
    g.a[depth > 1.6] = "b"
    return g.rows()


def outlined(*frames):
    """The pictures with an ink line around them, a pixel larger on every side, to stand out on any ground."""
    out = []
    for rows in frames:
        g = Grid(len(rows[0]) + 2, len(rows) + 2)
        inside = np.pad(np.array([list(row) for row in rows]), 1, constant_values=".")
        body = inside != "."
        edge = np.zeros_like(body)
        edge[1:] |= body[:-1]
        edge[:-1] |= body[1:]
        edge[:, 1:] |= body[:, :-1]
        edge[:, :-1] |= body[:, 1:]
        g.a[:] = np.where(body, inside, np.where(edge, "k", "."))
        out.append(g.rows())
    return tuple(out)


FRAMES = {
    # roads
    "truck_e": ((TRUCK_E,), TRUCK), "truck_n": ((turned(TRUCK_E),), TRUCK), "truck_s": ((mirrored(turned(TRUCK_E)),), TRUCK),
    "garage": ((GARAGE,), {"g": "grey3", "a": "asphalt_dk", "k": "ink", "y": "yellow"}),
    "garage_top": ((mirrored(GARAGE),), {"g": "grey3", "a": "asphalt_dk", "k": "ink", "y": "yellow"}),
    # factories at work
    "flare_red": (FLAME, {"o": "orange", "y": "yellow"}), "embers_red": (EMBERS, {"o": "orange", "y": "yellow"}),
    "flow_blue": (tuple((row, row) for row, in along([(x, 0) for x in range(PIPE[2])], 6, "s", 3)), {"s": "foam"}),
    "loom_yellow": (weaving(), {"n": "asphalt_dk", "b": "wood_dk", "e": "sand_lt", "y": "yellow", "o": "yellow_dk", "w": "white"}),
    "grain_green": (kernels(), {"g": "yellow"}),
    "fan": (FAN, {"d": "asphalt_dk", "w": "white", "g": "grey3"}),
    "weld_white": (welding(), {"c": "grey2", "o": "orange", "k": "ink", "w": "white", "s": "steel", "y": "yellow"}),
    **{f"door_{colour}": (tuple(shutter(w, h, shut) for shut in (h - 1, h // 2, 1)), {"k": "ink", "s": "steel", "d": "steel_dk"})
       for colour, (_, _, w, h) in DOORS.items()},
    # building sites
    "site_factory": (site(33, 24, 4, 20), SITE), "site_warehouse": (site(31, 19, 3, 16), SITE),
    # company life
    "person_stand": (outlined((".kk.", ".ss.", "CCCC", "CCCC", "sCCs", ".DD.", ".DD.")), PERSON),
    "person_walk": (outlined((".kk.", ".ss.", "CCCC", "CCCC", ".CC.", ".DD.", "D..D"),
                             (".kk.", ".ss.", "CCCC", "CCCC", ".CC.", ".DD.", ".DD.")), PERSON),
    "person_mop": (outlined((".kk....", ".ss....", "CCCCw..", "CCCC.w.", ".CC..w.", ".DD...w", ".DD..mm"),
                            (".kk....", ".ss..w.", "CCCCsw.", "CCCC.w.", ".CC..w.", ".DD..w.", ".DD.mm.")), PERSON),
    "gull_perch": (outlined(("...ww.", "...wky", "gwwww.", ".gww..", "..o.o."),
                            ("......", "..wwww", "gwwwky", ".gww..", "..o.o.")), GULL),
    "gull_fly": (outlined(("ww.....ww", ".ww...ww.", "..wwwww..", "...gwky.."),
                          (".........", "...www...", ".wwwwwww.", "ww.gwkyww")), GULL),
    "gull_fish": (outlined(("ww.....ww", ".ww...ww.", "..wwwww..", "...gwky..", "...fffb..", "....f.b.."),
                           (".........", "...www...", ".wwwwwww.", "ww.gwkyww", "...fffb..", "....f.b..")), GULL),
    "drop": ((("w", "w", "g"),), GULL),
    "splat": (((".ww..", "wwwwg", ".gwww", "..g.."), (".....", ".wwg.", "..gw.", ".....")), GULL),
    "duck_walk": (outlined((".yy..", ".yko.", "yyyy.", "yyyy.", ".o.o."), (".yy..", ".yko.", "yyyy.", "yyyy.", "..oo.")), DUCK),
    "duck_box": ((("......", "......", "......", "kkkkkk", "kdddkk", "klllwk", "kwwwwk", "kkkkkk"),
                  ("......", "......", "kkkkk.", "..yy.k", "kykyok", "klllwk", "kwwwwk", "kkkkkk"),
                  (".yy..k", "yykyok", "yyyy.k", ".yyy.k", "kyyykk", "klllwk", "kwwwwk", "kkkkkk"),
                  ("..yy.k", "oykyyk", ".yyyyk", ".yyy.k", "kyyykk", "klllwk", "kwwwwk", "kkkkkk")), DUCK),
    "octo_wave": (((".........", "..kkkkk..", ".koooook.", "kowooowok", "koooooook", ".kdddddk.", "k.k.k.k.k"),
                   (".........", "..kkkkk..", ".koooook.", "kodooodok", "koooooook", ".kdddddk.", "k.k.k.k.k"),
                   (".......kk", "..kkkkkok", ".koooookk", "kowooowok", "koooooook", ".kdddddk.", "k.k.k.k.."),
                   ("......kk.", "..kkkkok.", ".koooook.", "kowooowok", "koooooook", ".kdddddk.", "k.k.k.k..")), OCTO),
    "parcel": ((("kkkk", "kllk", "kwwk", "kkkk"),), {"k": "ink", "l": "sand_lt", "w": "sand_dk"}),
    "belt_pink": ((("sssssssssssssss", "ssassassassassa", "aaaaaaaaaaaaaaa"), ("sssssssssssssss", "assassassassass", "aaaaaaaaaaaaaaa"),
                   ("sssssssssssssss", "sassassassassas", "aaaaaaaaaaaaaaa")), {"s": "steel", "a": "steel_dk"}),
    "lamp_black": (((".r.", "rwr", ".r."), ("...", ".d.", ".d.")), {"r": "red", "w": "white", "d": "red_dk"}),
    "sea_monster": (tuple(leviathan(k) for k in range(6)), {"b": "blue_dk", "e": "deep_dk"}),
}
