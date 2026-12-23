"""The company's landmarks and goods on the two corners of its quay, and the props among them that come to life."""
from . import frames as fr
from . import looks
from .cast import FORKLIFT, KRILL, TURRET, TURRETS
from .container_island import dilate
from .offshore_bank import raised, rect

STALL = ["kkkkkkkkkkkk",
         "kaabbaabbaak",
         "kaabbaabbaak",
         "kddbbddbbddk",
         ".k........k.",
         ".kkkkkkkkkk.",
         ".kgygygygyk.",
         ".kllllllllk.",
         ".kkkkkkkkkk."]
CRATE = ["kkkkkk", "klllwk", "kwwwwk", "kkkkkk"]
BARREL = [".kkk.", "kdsdk", "kdddk", ".kkk."]
FISHBOX = ["kkkkk", "kcwck", "kwwwk", "kkkkk"]
PARCEL = fr.FRAMES["parcel"][0][0]
DRUM = [".kkk.", "krrrk", "kdddk", "kdddk", ".kkk."]

GOODS = {"k": "ink", "l": "sand_lt", "w": "sand_dk"}           # pale wood, to show on decks of any colour
FISH = {"k": "ink", "c": "crest", "w": "white"}
BARRELS = {"k": "ink", "d": "orange_dk", "s": "steel"}

# What comes to life on a board, by company and name: (corner, x, rows below the corner's anchor, picture, colours).
# Each is a live piece of its own ("prop", name), so the ambience can hide it and play the frames of
# frames.py in its place.
PROPS = {
    "UNITED MISCELLANY": {"duck_box": ("left", 16, 0, CRATE, GOODS), "crate": ("right", 184, 0, CRATE, GOODS),
                          "barrel": ("right", 199, 3, BARREL, BARRELS)},
    "KRAKEN GLOBAL": {"octopus": ("right", 189, 0, fr.FRAMES["octo_wave"][0][0][1:], fr.OCTO)},
    "PORT N STUFF": {"fish_box": ("left", 17, 0, FISHBOX, FISH)},
    "SAINT KRILL": {"parcels": ("right", 181, 1, [row + ".." + row for row in PARCEL], GOODS), "forklift": ("left", 11, -2, FORKLIFT, KRILL)},
    "BLACKREEF": {"lamp": ("left", 11, -19, *(lambda f, c: (f[1], c))(*fr.FRAMES["lamp_black"])),
                  "turret": ("right", 197, 1, TURRETS["turret"][0][0][10:], TURRET)},
}
# Where a gull can stand on Port N Stuff's board: (corner, x, rows below the anchor) of its feet.
PERCHES = (("left", 9, -5), ("right", 186, -1), ("right", 201, 2))


def spot(g, corner, x, dy):
    return x, (g.AL if corner == "left" else g.AR) + dy


def prop(cv, th, g, name):
    corner, x, dy, rows, colours = PROPS[th["name"]][name]
    cv.blit(*spot(g, corner, x, dy), rows, colours, shadow=((1, 1),))


def landmarks(cv, th, g):
    """Left quay corner: no berth in front of it (berth 1 starts at x 23), so tall landmarks stand here, rising
    over open water (quay on top) or standing on a pier (quay at the bottom). Right corner: berth 4 is in
    front of it, so only low goods and gear, on the apron. A and R anchor the two corners. Everything with a
    door or a counter keeps free deck in front of it."""
    n = th["name"]
    A, R = g.AL, g.AR
    if n == "UNITED MISCELLANY":
        cv.blit(4, A - 4, STALL, {"k": "ink", "a": "orange", "b": "white", "d": "orange_dk", "g": "orange",
                                  "y": "yellow", "l": "wood_lt"}, shadow=((1, 1), (2, 1)))
        for x in (181, 187):
            cv.blit(x, R + 3, CRATE, GOODS)
        cv.blit(194, R + 3, BARREL, BARRELS)
    elif n == "KRAKEN GLOBAL":
        raised(cv, 6, A - 17, 21, A - 13, A + 4, "purple_dk", "crest")          # the glass tower: headquarters
        cv.paint(rect(cv, 6, A - 17, 21, A - 16), "purple")
        for y in range(A - 10, A + 4, 3):
            cv.paint(rect(cv, 6, y, 21, y + 1), "deep")
        for x in (9, 13, 17):
            cv.paint(rect(cv, x, A - 13, x + 1, A + 4), "deep")
        for j, y in enumerate(range(A - 9, A + 3, 3)):              # who works late
            for i, x in enumerate((6, 10, 14, 18)):
                if (3 * i + 5 * j) % 4 != 1:
                    cv.tag[y:y + 2, x:x + 3] = looks.WINDOW
        for k in range(5):
            cv.paint(rect(cv, 7 + k, A - 11 + k * 2, 8 + k, A - 9 + k * 2), "shallow_lt")
        cv.paint(rect(cv, 6, A - 13, 21, A - 11), "purple")
        cv.paint(rect(cv, 10, A - 1, 17, A + 5), "ink")
        with cv.tagged(looks.LAMP):
            cv.paint(rect(cv, 11, A, 16, A + 5), "yellow")
            cv.paint(rect(cv, 13, A, 14, A + 5), "yellow_dk")
        raised(cv, 186, R + 5, 200, R + 6, R + 7, "grey1", "grey3")             # the octopus's plinth
    elif n == "PORT N STUFF":
        cv.blit(4, A - 4, STALL, {"k": "ink", "a": "teal", "b": "white", "d": "teal_dk", "g": "crest",
                                  "y": "white", "l": "wood"}, shadow=((1, 1), (2, 1)))
        cv.paint(rect(cv, 182, R, 183, R + 7) | rect(cv, 197, R, 198, R + 7), "ink")   # nets drying on a rack
        cv.paint(rect(cv, 182, R, 198, R + 1), "ink")
        net = rect(cv, 183, R + 1, 197, R + 5)
        cv.paint(net & (((cv.xx.astype(int) + cv.yy.astype(int)) % 3) == 0), "sand_lt")
        cv.paint(rect(cv, 183, R + 5, 197, R + 6) & (cv.xx.astype(int) % 3 == 0), "orange")
        cv.blit(200, R + 3, FISHBOX, FISH)
    elif n == "SAINT KRILL":
        for y in (A + 2, A - 1):
            cv.blit(5, y, PARCEL, GOODS)
        belt = rect(cv, 179, R + 3, 194, R + 6)                    # conveyor from the quay into the parcel lift
        cv.paint(dilate(belt, 1) & ~belt, "ink")
        cv.paint(belt, "steel")
        cv.paint(rect(cv, 179, R + 5, 194, R + 6), "steel_dk")
        raised(cv, 193, R + 1, 202, R + 3, R + 6, "pink", "white")
        cv.paint(rect(cv, 193, R + 3, 195, R + 6), "ink")          # the belt's opening
    else:
        for lx in (7, 17):                                            # watchtower: legs, a ladder up to the hatch
            cv.paint(rect(cv, lx, A - 8, lx + 1, A + 4), "grey2")
        cv.paint(rect(cv, 11, A - 8, 12, A + 4) | rect(cv, 14, A - 8, 15, A + 4), "ink")
        for y in range(A - 7, A + 4, 2):
            cv.paint(rect(cv, 12, y, 14, y + 1), "grey2")
        raised(cv, 6, A - 16, 19, A - 13, A - 8, "ink", "asphalt_dk")
        with cv.tagged(looks.LAMP):
            cv.paint(rect(cv, 8, A - 12, 17, A - 10), "red")
        for x in (182, 187, 192):
            cv.blit(x, R + 2, DRUM, {"k": "ink", "r": "red", "d": "red_dk"})
