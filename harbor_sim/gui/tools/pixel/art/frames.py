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
PIPE = (5, 13, 17)                  # x, y, length: tank to tank to filling shed
WINDOWS = (4, 8, 24, 28)            # the mill's windows, 2 wide
VENT = (6, 7)                       # the foundry's barred furnace vent, 11 x 2
FLARE = (26, 1)                     # and the flame on its tall stack, 5 x 5
SKYLIGHTS = ((5, 4), (12, 4))       # the assembly plant's, 5 x 7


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


def shuttles(w=26, period=8):
    """White shuttles crossing behind the mill's windows, seen only through the glass."""
    glass = [wx - WINDOWS[0] + i for wx in WINDOWS for i in (0, 1)]
    frames = []
    for k in range(period):
        g = Grid(w, 3)
        for x in glass:
            g.rect(x, 0, x + 1, 3, "y")
            if (x - k) % period in (0, 1):
                g.a[1, x] = "w"
        frames.append(g.rows())
    return tuple(frames)


def welding():
    """An orange arm crossing one skylight, sparks under the other."""
    spark = ((), ("w.w", ".y.", "w.w"), (".y.", "ywy", ".y."), (), ("w.w", ".y.", "w.w"), ())
    frames = []
    for k, burst in enumerate(spark):
        g = Grid(12, 6)
        arm = (0, 1, 2, 3, 2, 1)[k]
        g.rect(arm, 0, arm + 2, 4, "o").rect(arm, 4, arm + 2, 5, "k")
        for j, row in enumerate(burst):
            for i, c in enumerate(row):
                if c != ".":
                    g.a[2 + j, 8 + i] = c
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
    "flow_blue": (along([(x, 0) for x in range(PIPE[2])], 6, "s", 3), {"s": "foam"}),
    "loom_yellow": (shuttles(), {"y": "yellow", "w": "white"}),
    "grain_green": (along(CONVEYOR, 5, "g", 2), {"g": "yellow"}),
    "fan": ((("b...b", "..k..", "b...b"), ("..b..", "b.k.b", "..b..")), {"b": "asphalt", "k": "ink"}),
    "weld_white": (welding(), {"o": "orange", "k": "ink", "w": "white", "y": "yellow"}),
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
