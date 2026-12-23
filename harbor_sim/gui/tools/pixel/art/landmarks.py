"""The company's landmarks and goods on the two corners of its quay."""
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
PARCEL = ["kkkk", "kllk", "kwwk", "kkkk"]
DRUM = [".kkk.", "krrrk", "kdddk", "krrrk", ".kkk."]
GULL = ["w...w", ".wkw."]
OCTO = ["..kkkkk..",
        ".koooook.",
        "kowooowok",
        "koooooook",
        ".kdddddk.",
        "kokokokok",
        "k.k.k.k.k"]
FORKLIFT = ["..kkkk",
            "..kppk",
            "kkkppk",
            "k.kkkk",
            "k.k..k"]


def landmarks(cv, th, g):
    """Left quay corner: no berth in front of it (berth 1 starts at x 23), so tall landmarks stand here, rising
    over open water (quay on top) or standing on a pier (quay at the bottom). Right corner: berth 4 is in
    front of it, so only low goods and gear, on the apron. A and R anchor the two corners."""
    n = th["name"]
    A, R = g.AL, g.AR
    if n == "UNITED MISCELLANY":
        cv.blit(5, A - 4, STALL, {"k": "ink", "a": "orange", "b": "white", "d": "orange_dk", "g": "orange",
                                  "y": "yellow", "l": "wood_lt"}, shadow=((1, 1), (2, 1)))
        cv.blit(15, A + 4, CRATE, {"k": "ink", "l": "wood_lt", "w": "wood"})
        for x, y in ((181, R + 3), (187, R + 3), (184, R)):
            cv.blit(x, y, CRATE, {"k": "ink", "l": "wood_lt", "w": "wood"})
        for x in (194, 199):
            cv.blit(x, R + 3, BARREL, {"k": "ink", "d": "wood_lt", "s": "steel"})
    elif n == "KRAKEN GLOBAL":
        raised(cv, 6, A - 17, 21, A - 13, A + 7, "purple_dk", "crest")          # the glass tower: headquarters
        cv.paint(rect(cv, 6, A - 17, 21, A - 16), "purple")
        for y in range(A - 10, A + 7, 3):
            cv.paint(rect(cv, 6, y, 21, y + 1), "deep")
        for x in (9, 13, 17):
            cv.paint(rect(cv, x, A - 13, x + 1, A + 7), "deep")
        for k in range(6):
            cv.paint(rect(cv, 7 + k, A - 11 + k * 2, 8 + k, A - 9 + k * 2), "shallow_lt")
        cv.paint(rect(cv, 6, A - 13, 21, A - 11), "purple")
        cv.paint(rect(cv, 11, A + 3, 16, A + 7), "ink")
        raised(cv, 186, R + 5, 200, R + 7, R + 8, "grey1", "grey3")    # the octopus on its plinth
        cv.blit(189, R, OCTO[:5] + [OCTO[6]], {"k": "ink", "o": "purple", "d": "purple_dk", "w": "white"},
                shadow=((1, 1), (2, 1)))
    elif n == "PORT N STUFF":
        cv.blit(5, A - 4, STALL, {"k": "ink", "a": "teal", "b": "white", "d": "teal_dk", "g": "crest",
                                  "y": "white", "l": "wood"}, shadow=((1, 1), (2, 1)))
        cv.blit(17, A + 4, FISHBOX, {"k": "ink", "c": "crest", "w": "white"})
        cv.paint(rect(cv, 182, R, 183, R + 8) | rect(cv, 197, R, 198, R + 8), "wood_dk")   # net rack
        cv.paint(rect(cv, 182, R, 198, R + 1), "wood_dk")
        net = rect(cv, 183, R + 1, 197, R + 6)
        cv.paint(net & (((cv.xx.astype(int) + cv.yy.astype(int)) % 3) == 0), "green_dk")
        cv.paint(rect(cv, 183, R + 5, 197, R + 6), "green_dk")
        cv.blit(200, R + 4, FISHBOX, {"k": "ink", "c": "crest", "w": "white"})
        for gx, gy in ((6, A - 16), (14, A - 13)):
            cv.blit(gx, gy, GULL, {"w": "white", "k": "ink"}, shadow=())
    elif n == "SAINT KRILL":
        for x, y in ((5, A + 3), (10, A + 3), (7, A)):
            cv.blit(x, y, PARCEL, {"k": "ink", "l": "sand_lt", "w": "sand_dk"})
        cv.blit(15, A + 2, FORKLIFT, {"k": "ink", "p": "pink"})
        belt = rect(cv, 179, R + 4, 194, R + 7)                    # conveyor feeding the quay
        cv.paint(dilate(belt, 1) & ~belt, "ink")
        cv.paint(belt, "steel")
        cv.paint(rect(cv, 179, R + 6, 194, R + 7), "steel_dk")
        for bx in (181, 187):
            cv.blit(bx, R + 3, PARCEL, {"k": "ink", "l": "sand_lt", "w": "sand_dk"}, shadow=())
        raised(cv, 193, R + 1, 202, R + 3, R + 8, "pink", "white")
        cv.paint(rect(cv, 195, R + 4, 200, R + 8), "ink")
    else:
        for lx in (8, 16):                                            # watchtower with its red lamp
            cv.paint(rect(cv, lx, A - 9, lx + 1, A + 7), "steel_dk")
        for y in (A - 4, A + 2):
            cv.paint(rect(cv, 8, y, 17, y + 1), "steel_dk")
        raised(cv, 6, A - 16, 19, A - 13, A - 8, "ink", "asphalt_dk")
        cv.paint(rect(cv, 8, A - 12, 17, A - 10), "red")
        cv.paint(rect(cv, 12, A - 18, 13, A - 16), "red")
        for x in (182, 187, 192):
            cv.blit(x, R + 2, DRUM, {"k": "ink", "r": "red", "d": "red_dk"})
        cv.blit(199, R + 1, ["k", "r", "k", "k", "k", "k"], {"k": "ink", "r": "red"})
