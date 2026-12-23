"""The people, animals and machines of the small company scenes, in the format of FRAMES (frames.py).

Guards, porters, fishers and suits share one body and differ in hat, coat and gear, so a new one costs a few
letters. Everything faces east. The ink line is part of the picture, and rods, lines and ropes stay thin."""
from __future__ import annotations

import math

from .container_island import DINO
from .frames import Grid, mirrored, outlined, turned


def put(g, x, y, rows):
    """Lays text rows on a Grid at (x, y), clipped to it."""
    h, w = g.a.shape
    for j, row in enumerate(rows):
        for i, c in enumerate(row):
            if c != "." and 0 <= y + j < h and 0 <= x + i < w:
                g.a[y + j, x + i] = c
    return g


def standing(rows, w=0, h=0):
    """A Grid of at least w x h with the picture at its bottom left."""
    w, h = max(w, len(rows[0])), max(h, len(rows))
    return put(Grid(w, h), 0, h - len(rows), rows)


def frames(*pictures):
    """The frames of one scene: outlined, and all the size of the largest, standing on the same ground."""
    w, h = max(len(p[0]) for p in pictures), max(len(p) for p in pictures)
    return outlined(*(standing(p, w, h).rows() for p in pictures))


# --- one body for everybody ------------------------------------------------------------------------
STAND, STRIDE, CLOSE = (".uu.", ".u.u"), (".uu.", "u..u"), (".uu.", ".uu.")


def figure(hat, legs=STAND, coat=("uuuu", "uuuu"), gear=(), w=4, dx=0, trousers="u"):
    """A person 4 wide: hat, face, two rows of coat, two of legs. Gear is (x, y, rows), laid on top."""
    rows = [*hat, ".ss.", *coat, *(row.replace("u", trousers) for row in legs)]
    g = put(Grid(max(w, 4 + dx), len(rows)), dx, 0, rows)
    for x, y, piece in gear:
        put(g, x, y, piece)
    return g.rows()


SKIN = {"k": "ink", "s": "sand", "w": "white"}

# Blackreef's guards: a red helmet and a rifle held on a slant in front of the body.
GUARD = {**SKIN, "r": "red", "u": "steel", "g": "grey1", "b": "wood_lt", "t": "asphalt"}
RIFLE = (0, 0, ("......g", ".....g.", "....g..", "...g...", ".bg....", "bb....."))
DOZING = (".......", ".rr....", ".rrr...", "..ss...", ".uuuu..", "bbgguu.", ".tt.gg.", ".t.t..g")
BIG_Z, SMALL_Z = ("wwwww", "...w.", "..w..", ".w...", "wwwww"), ("wwww", "..w.", ".w..", "wwww")


def guard(legs=STAND, gear=()):
    return figure((".rr.", ".rrr"), legs, gear=(RIFLE, *gear), w=7, dx=1, trousers="t")


def dozing(*marks):
    """A guard asleep on his feet. The marks above him stay thin."""
    g = standing(outlined(DOZING)[0], 18, 14)
    for x, y, rows in marks:
        put(g, x, y, rows)
    return g.rows()


GUARDS = {
    "guard_walk": (frames(guard(STRIDE), guard(CLOSE)), GUARD),
    "guard_stand": (frames(guard()), GUARD),
    "guard_salute": (frames(guard(gear=((0, 1, ("s", "u", "u")),))), GUARD),
    "guard_doze": ((dozing((8, 4, BIG_Z)), dozing((8, 4, BIG_Z), (14, 0, SMALL_Z))), GUARD)}

# Its patrol robot: a square head with one red eye, two arms and tracks.
ROBOT = {"k": "ink", "g": "grey1", "a": "grey3", "r": "red", "t": "asphalt", "y": "yellow"}


def robot(eye, track, lamp="r"):
    visor = "".join("r" if i == eye else "k" for i in range(4))
    return (f"...{lamp}....", "...a....", ".gggggg.", f".g{visor}g.", ".gggggg.", "...kk...", "aaggggaa", "a.gyyg.a",
            "." + "".join("ta"[(i + track) % 2] for i in range(6)) + ".")


ROBOTS = {"robot_roll": (frames(robot(3, 0), robot(3, 1)), ROBOT), "robot_scan": (frames(robot(0, 0, "y"), robot(2, 0)), ROBOT)}

# Port N Stuff: people in yellow oilskins.
OILSKIN = {**SKIN, "y": "yellow", "o": "yellow_dk", "C": "teal", "b": "wood_dk", "l": "foam", "r": "red"}
BOOT = ("kkk..", "kok..", "kookk", "koook", "kkkkk")


def fisher(legs=STAND, w=4, gear=(), dx=0):
    return figure((".yy.", "yyyy"), legs, coat=("yyyy", "yyoy"), gear=gear, w=w, dx=dx, trousers="C")


def angler(legs, rod, line, end=()):
    """A fisher with a rod through the points `rod` and a line down from its tip: (x, first row, last row)."""
    g = standing(outlined(fisher(legs, 5, ((4, 3, ("s",)),)))[0], 15, 12)
    for (x0, y0), (x1, y1) in zip(rod, rod[1:]):
        n = max(abs(x1 - x0), abs(y1 - y0))
        for i in range(n + 1):
            g.a[round(y0 + (y1 - y0) * i / n), round(x0 + (x1 - x0) * i / n)] = "b"
    g.rect(line[0], line[1], line[0] + 1, line[2] + 1, "l")
    for x, y, rows in end:
        put(g, x, y, rows)
    return g.rows()


FISHERS = {
    "fisher_walk": (frames(fisher(STRIDE), fisher(CLOSE)), OILSKIN),
    "fisher_mend": (frames(fisher(w=6, gear=((4, 3, ("ys",)),)), fisher(w=6, gear=((4, 2, (".s", "y.")),))), OILSKIN),
    "angler_wait": ((angler(STAND, ((6, 7), (12, 1)), (13, 1, 10), ((13, 11, ("r",)),)),), OILSKIN),
    "angler_pull": ((angler(STRIDE, ((6, 7), (9, 2), (12, 4)), (13, 5, 11)),
                     angler(STRIDE, ((6, 7), (8, 2), (12, 5)), (13, 6, 11))), OILSKIN),
    "angler_boot": ((angler(STAND, ((6, 7), (11, 1)), (12, 1, 3), ((10, 4, BOOT), (12, 10, ("l",)))),), OILSKIN),
    "angler_shrug": (frames(fisher(w=6, dx=1, gear=((0, 2, ("s", "y")), (5, 2, ("s", "y"))))), OILSKIN)}

# United Miscellany: the crab clerk with a green eyeshade, its crate and its barrel.
CRAB = {"k": "ink", "C": "orange", "D": "orange_dk", "w": "white", "g": "green"}
SHELL = (".CCgggCC.", "..CDDDC..")
CRABS = {
    "crab_walk": (frames(("CC.w.w.CC", "C..C.C..C", *SHELL, ".C.C.C.C."), ("...w.w...", "CC.C.C.CC", *SHELL, "..C.C.C..")), CRAB),
    "crab_push": (frames(("...w.w.CC", "...C.C..C", ".CCgggCCC", *SHELL[1:], ".C.C.C.C."),
                         ("...w.w...", "...C.C.CC", ".CCgggCCC", *SHELL[1:], "..C.C.C..")), CRAB),
    "crab_sit": (frames(("...w.w...", "...C.C...", "CCCgggCCC", *SHELL[1:])), CRAB)}
GOODS = {"k": "ink", "l": "sand_lt", "w": "sand_dk", "d": "wood_dk", "p": "green", "q": "green_dk", "e": "white"}
BOX = ("klllwk", "kwwwwk", "kkkkkk")
BARREL_END = (".kkk.", "kdddk", "kdddk", "kdddk", ".kkk.")
THINGS = {
    "crate_open": ((standing(("kkkkkk", *BOX), 6, 9).rows(), standing((".kkkkk", "kwwwwk", "kddddk", *BOX), 6, 9).rows(),
                    ("k.kkk.", "kkpppk", "kpepek", "kpkpkk", "kpqppk", "kdqqdk", *BOX)), GOODS),
    "barrel_roll": (tuple(put(standing(BARREL_END), x, y, ("s",)).rows() for x, y in ((2, 1), (3, 2), (2, 3), (1, 2))),
                    {"k": "ink", "d": "orange_dk", "s": "white"})}

# Kraken Global: suits, a car and somebody for the windows.
SUIT = {**SKIN, "u": "asphalt", "C": "purple", "D": "purple_dk", "b": "wood_lt", "h": "wood_dk", "y": "yellow", "c": "shallow_lt",
        "g": "grey1"}
LIMO = (".kkkkkkkkkkkkk.",
        "kDDDDDDDDDDDDyk",
        "kDkcckcckcckDDk",
        "kCCCCCCCCCCCCyk",
        ".kkkkkkkkkkkkk.")


def suit(legs):
    return figure((".hh.",), legs, coat=("uuuw", "uuuC"), gear=((0, 4, ("bb", "bb")),), dx=1)


def cradle(wiper):
    """A window cleaner in a hanging cradle, the wiper at a row of the glass."""
    g = standing(("yyyyyyyyy", "ykykykyky", "kkkkkkkkk"), 9, 9).rect(0, 0, 1, 6, "k").rect(8, 0, 9, 6, "k")
    put(g, 1, 1, outlined((".CC.", ".ss.", "CCCC", "CCCC"))[0][:5])
    return put(g, 6, wiper, ("wg", ".s")).rows()


KRAKENS = {"suit_walk": (frames(suit(STRIDE), suit(CLOSE)), SUIT), "limo_e": ((LIMO,), SUIT), "limo_n": ((turned(LIMO),), SUIT),
           "limo_s": ((mirrored(turned(LIMO)),), SUIT), "cradle": ((cradle(1), cradle(3)), SUIT)}

# Saint Krill: parcels by fork and by air.
KRILL = {**SKIN, "p": "pink", "l": "sand_lt", "d": "sand_dk", "a": "steel", "g": "grey1"}
FORKLIFT = ("kkkkkk....", "kg.wwk.k..", "kg.ssk.k..", "kppppkkk..", "kpppppkk..", "kppppppkkkk", ".kgk.kgk...")
FORKLIFT = tuple(row.ljust(12, ".") for row in FORKLIFT)
PARCEL = ("kkkk", "kllk", "kddk", "kkkk")


def forklift(parcels):
    g = standing(FORKLIFT, 12, 13)
    for i in range(parcels):
        put(g, 8, 8 - 3 * i, PARCEL)
    return g.rows()


def drone(rotor):
    """Two turning rotors on arms, a round body and a claw below."""
    g = standing(outlined((".a.....a.", ".apppppa.", "..pwwwp..", "...a.a..."))[0], 11, 8)
    return put(g, 0, 1, (rotor + "..." + rotor,)).rows()


KRILLS = {"forklift_e": ((forklift(0), forklift(3)), KRILL), "parcel_small": ((("kkk", "klk", "kkk"),), KRILL),
          "drone": ((drone("kkkk"), drone(".kk.")), KRILL)}

# The Bank: its porter, a very small customer, and the gold door ajar and open (7 x 6, laid on the shut one).
PORTER = {**SKIN, "u": "blue", "y": "yellow", "h": "blue_dk", "g": "grey1", "p": "pink", "t": "pink_dk", "o": "yellow_dk",
          "d": "asphalt_dk", "l": "sand_lt"}


def porter(legs=STAND):
    return figure((".hh.", ".hh.", "hhhh"), legs, coat=("uuuy", "uuuy"), trousers="h")


BANKERS = {
    "porter_walk": (frames(porter(STRIDE), porter(CLOSE)), PORTER), "porter_stand": (frames(porter()), PORTER),
    "porter_bow": (frames((".....hh", "..uusss", ".uuuu..", ".uuy...", ".hh....", ".h.h...")), PORTER),
    "mouse_walk": (frames((".yygp.", "tggggk", "tg..g."), (".yygp.", "tggggk", "t.gg..")), PORTER),
    "bank_door": ((("yyddyyy",) * 6, ("ydllldy",) * 6), PORTER)}

# Container Island and the open water.
SEA = {"b": "blue_dk", "l": "crest", "f": "foam", "k": "ink", "g": "green", "c": "wood_lt", "w": "white"}


def whale(rise, spout):
    """A whale's back `rise` rows out of the water, foam along it, and a spout `spout` rows high."""
    g, top = Grid(28, 13), 11 - rise
    for y in range(rise):
        half = 5 + 2 * y - (y == 0)
        g.rect(13 - half, top + y, 14 + half, top + y + 1, "b")
    g.rect(10, top, 16, top + 1, "l")
    g.rect(6 - rise, 11, 21 + rise, 12, "f").rect(9, 12, 18, 13, "f")
    if rise > 2:
        put(g, 22, 7, ("bb.bb", ".bbb.", "..b..", "..b.."))                 # its tail
    g.rect(16, top - spout, 17, top, "f")
    if spout > 2:
        put(g, 13, top - 1 - spout, ("ff...ff", "f.fff.f"))
    return g.rows()


def bottle(down):
    """A bottle with a note in it, bobbing: `down` rows deeper in the water."""
    g = put(Grid(9, 7), 0, down, outlined((".ggg...", "gwwgggc", ".ggg..."))[0])
    return g.rect(0, 5, 9, 7, ".").rect(down, 5, 8 + down, 6, "f").rect(2, 6, 6, 7, "f").rows()


WATER = {"whale": ((whale(2, 0), whale(4, 2), whale(4, 5), whale(1, 0)), SEA),
         "bottle": ((bottle(0), bottle(1)), SEA),
         "dino_look": ((tuple(DINO), (".....kk.", "....kgkk", "....kggk", *DINO[3:])), SEA)}

# A gull comes too near to Blackreef: the little turret, its bolt, and what is left of the gull's dignity.
TURRET = {"k": "ink", "g": "grey1", "a": "grey3", "r": "red", "y": "yellow", "w": "white", "s": "steel"}
MOUNT = ("..kkkk..", ".kggaak.", ".kgrrak.", "kkkkkkkk", ".kssssk.", "kkkkkkkk")
LEVEL, RAISED, UPRIGHT = ("kkkkk", "ggggk", "kkkkk"), ("...kk", "..kgk", ".kgk.", "kgk..", "gk..."), ("kkk", "kgk", "kgk", "kgk", "kgk")
FLASH = ("y..w..y", ".y.w.y.", "..www..", "ywwwwwy", "..www..")


def turret(x, y, barrel, flash=()):
    """The gun and its barrel, with room above for the flash."""
    g = put(standing(MOUNT, 13, 16), x, y, barrel)
    return put(g, 0, 0, flash).rows()


BOLT = ("...wy", "..wy.", ".wy..", "wwwwy", "..wy.", ".wy..", "wy...", "wwwy.", ".wy..", "wy...", ".wwwy", "..wy.", ".wy..", "wy...")
TURRETS = {
    "turret": ((turret(6, 10, LEVEL), turret(6, 7, RAISED), turret(2, 6, UPRIGHT), turret(2, 6, UPRIGHT, FLASH)), TURRET),
    "bolt": ((BOLT, tuple(row[::-1] for row in BOLT)), TURRET)}
SOOT = {"k": "ink", "w": "white", "g": "grey3", "y": "yellow", "s": "asphalt", "f": "white"}
GULLS = {
    "gull_zap": (outlined(("yy.......yy", ".yyy...yyy.", "..yywwwyy..", "...ywwwyy..", "....yy....."),
                          ("wk.......kw", ".wwk...kww.", "..kwwwwwk..", "...kwkwky..", "....wk.....")), SOOT),
    "gull_soot": (outlined(("sg.....g.s", ".gs...sgg.", "..gsggs...", "...gsgwwy."),
                           ("....f.....", "...gsg....", ".gsggsgg..", "sg.gsgwwys")), SOOT),
    "feathers": ((("...........", "...w.ww....", "..wwfww.w..", ".w.fwwfww..", "..wwwfwf...", "...w.ww.w..", ".....w.....", "...........", "..........."),
                  (".ww.....w..", "...f....wf.", "..w........", "w....ww....", "wf.....f...", "....w....w.", ".ww.w...wf.", "...f.......", "..........."),
                  ("...........", ".w.......w.", "ww......ww.", "....w......", "...ww......", "........w..", ".w.....ww..", "ww.........", ".....ww....")), SOOT)}


def beam(degrees, length=64, w=66, h=56):
    """The searchlight's beam from the bottom left corner, in ever thinner dots."""
    g, a = Grid(w, h), math.radians(degrees)
    for y in range(h):
        for x in range(w):
            along, across = x * math.cos(a) + (h - 1 - y) * math.sin(a), abs((h - 1 - y) * math.cos(a) - x * math.sin(a))
            if 3 < along < length and across < 1 + along * .11 and (x + y) % 2 == 0 and (along < length * .5 or x % 2 == 0):
                g.a[y, x] = "y"
    return g.rows()


SWEEP = (12, 22, 32, 42, 52)
LIGHTS = {"beam_n": (tuple(beam(d) for d in SWEEP), {"y": "yellow"}),
          "beam_s": (tuple(mirrored(beam(d)) for d in SWEEP), {"y": "yellow"})}

# A deal with the deep, a parcel that leaves by itself, and a fin that is saluted.
FIN = {"k": "ink", "s": "steel", "a": "grey3", "f": "foam"}


def tentacle(*rows):
    """An arm of the kraken out of the water, with foam where it leaves it."""
    g = standing(outlined(rows)[0], 13, 14)
    return g.rect(0, 13, 13, 14, ".").rect(1, 12, 9, 13, "f").rect(3, 13, 7, 14, "f").rows()


def over(tip):
    """The same arm bent over the edge of a quay south of it: foam at its foot, and the tip hanging down to `tip`."""
    rows = ("...CCCC...", "..CCpCCC..", ".CC...pCC.", ".Cp....CC.", ".CC....CCp", ".CC....CC.", ".Cp....CC.", *(".CC.......",) * (tip - 7))
    g = put(Grid(13, 15), 0, 0, outlined(rows)[0])
    return g.rect(6, 8, 13, 9, ".").rect(6, 7, 13, 8, "f").rect(7, 8, 11, 9, "f").rows()


def dealing(y):
    """A suit with a hand held out at row y."""
    return figure((".hh.",), STAND, coat=("uuuw", "uuuC"), gear=((5, y, ("s",)), (0, 4, ("bb", "bb"))), w=6, dx=1)


SECOND = {
    "tentacle": ((tentacle("..CC.", ".CCp.", ".CC.."), tentacle("...CC.", "..CpC.", ".CC...", ".CCp..", ".CC...", "..CC.."),
                  tentacle(".....CCC", "....CCpC", "..CCC...", ".CCp....", ".CC.....", ".CCp....", "..CC....", "..CC...."),
                  tentacle("......CC", ".....CCC", "..CCCCp.", ".CCp....", ".CC.....", ".CCp....", "..CC....", "..CC....")), {**SUIT, "p": "pink", "f": "foam"}),
    "tentacle_over": ((over(12), over(11)), {**SUIT, "p": "pink", "f": "foam"}),
    "suit_shake": (frames(dealing(3), dealing(2)), SUIT),
    "parcel_walk": ((("kkkkkk", "kllllk", "kelelk", "kddddk", "kkkkkk", ".s..s.", ".kk.kk"), ("kkkkkk", "kllllk", "kelelk", "kddddk", "kkkkkk", "..ss..", "..kkk.")),
                    {**KRILL, "e": "ink", "s": "pink"}),
    "fin": ((("....kk...", "...ksk...", "..kssk...", ".kssak...", "kssaak...", "ffffffff.", ".ff..fff."),
             ("....kk...", "...ksk...", "..kssk...", ".kssak...", "kssaak...", ".ffffffff", "fff..ff..")), FIN)}

CAST = {**SECOND, **TURRETS, **GULLS, **LIGHTS, **GUARDS, **ROBOTS, **FISHERS, **CRABS, **THINGS, **KRAKENS, **KRILLS, **BANKERS, **WATER}
