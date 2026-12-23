"""8x8 company emblems (approved by the user 2026-12-21; crab, octopus and shrimp redrawn 2026-12-22), hand-drawn from the 16x16 logos, for small places (island pads, bid tags).
Keys: . clear, k ink, o company colour, d its shade, w white, l light grey, r red, y yellow."""
EMBLEMS = {     # white silhouettes on the company-colour chip
    "orange": ["ww....ww",      # crab, claws up
               "w......w",
               "ww.ww.ww",
               ".wwwwww.",
               ".wkwwkw.",
               ".wwwwww.",
               "w.w..w.w",
               "........"],
    "purple": ["..wwww..",      # octopus
               ".wwwwww.",
               ".wkwwkw.",
               ".wwwwww.",
               "wwwwwwww",
               "w.w..w.w",
               "w.w..w.w",
               "........"],
    "teal": ["..kkkk..",        # gull in a sailor cap
             ".kkkkkk.",
             ".wwwwww.",
             ".wkwwwyy",
             ".wwwwww.",
             "..wwww..",
             ".wwwwww.",
             "........"],
    "pink": ["..www.w.",      # shrimp, curled
               ".wwwww.w",
               "wwwwkww.",
               "www.....",
               "www...ww",
               ".wwwwwww",
               "..www..w",
               "........"],
    "black": ["...ll...",       # shark, jaws open
              "..llll..",
              ".llllll.",
              "llwwwwll",
              "lwrrrrwl",
              ".wrrrrw.",
              "..wwww..",
              "........"],
}
COLOURS = {"orange": ("orange", "orange_dk"), "purple": ("purple", "purple_dk"), "teal": ("teal", "teal_dk"),
           "pink": ("pink", "pink_dk"), "black": ("ink", "asphalt")}


def emblem_map(player):
    o, d = COLOURS[player]
    return {"k": "ink", "o": o, "d": d, "w": "white", "l": "steel", "r": "red", "y": "yellow"}


def badge(cv, x, y, player):
    """The emblem on a 10x10 rounded chip in the company colour (Blackreef: ink with a red rim)."""
    o, _ = COLOURS[player]
    rim = "red" if player == "black" else "ink"
    plate = ["." + "k" * 8 + "."] + ["k" + "o" * 8 + "k"] * 8 + ["." + "k" * 8 + "."]
    cv.blit(x, y, plate, {"k": rim, "o": o}, shadow=((1, 1),))
    cv.blit(x + 1, y + 2, EMBLEMS[player], emblem_map(player), shadow=())
