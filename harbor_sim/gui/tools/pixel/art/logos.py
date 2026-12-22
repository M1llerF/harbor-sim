"""Hand-drawn 16x16 pixel logos of the five companies, traced by eye from the user's board art.
Keys: . clear, k outline, o main, d main shade, w white, l light, g grey, r red."""
from PIL import Image

LOGOS = {
    "orange": [   # United Miscellany Co.: crab with raised claws under a star
        "......kwk.......",
        ".kk...kwk....kk.",
        "kook........kook",
        "kodk........kdok",
        ".kok..k..k..kok.",
        "..kok.w..w.kok..",
        "...kkkkkkkkkk...",
        "..koooooooooook.",
        ".koooowooowooook",
        ".kooooooooooooook"[:16],
        ".kdooooooooooodk",
        "..kddddddddddk..",
        ".k.k.kk..kk.k.k.",
        "k..k.k....k.k..k",
        "................",
        "................",
    ],
    "purple": [   # Kraken Global Holdings: octopus over a globe
        ".....kkkkkk.....",
        "....kooooook....",
        "...koooooooook..",
        "...kowkooowkok..",
        "...kookoookook..",
        "....koooooook...",
        "..kk.kkwwkk.kk..",
        ".kok.kwgwgwk.kok",
        "kok.kwggwggwk.ko",
        "ko..kwwwwwwwk..k",
        "kok.kwgwgwgwk.ok",
        ".kok.kwgwgwk.kok",
        "..kok.kwwwk.kok.",
        "...kk..kkk..kk..",
        "................",
        "................",
    ],
    "teal": [     # Port'n'Stuff Ltd.: gull in a sailor cap on a teal disc
        ".....kkkkkk.....",
        "...kkookkkkkk...",
        "..koookwwwwwk...",
        ".kooookkkkkkk...",
        ".koooookwwwwk...",
        "kooooookwkwwyyk.",
        "koooookwwwwwkkk.",
        "kooookwwwwwwk...",
        "koookwwwwwwwwk..",
        "kookwwwwwwwwwk..",
        "kokggwwwwwwwk...",
        ".kokgggwwwwk....",
        ".kookkkkkkkok...",
        "..kooookyokok...",
        "...kkoooooook...",
        ".....kkkkkk.....",
    ],
    "pink": [     # Saint Krill Logistics: a shrimp carrying a parcel
        "....kkkkkkkk....",
        "...koooooooook..",
        "..kok.......kk..",
        "..kok...........",
        "...kok..........",
        "....kokkk.......",
        ".....koooookk...",
        "kkkk..kkooooook.",
        "kggk..k.kddooook",
        "kggkkkk..kkdook.",
        "kkkk.......kdok.",
        "..........kdok..",
        "........kkdok...",
        "......kkoook....",
        ".....kok.kok....",
        "......k...k.....",
    ],
    "black": [    # Blackreef Exports: a shark head, jaws open
        ".......kk.......",
        "......kllk......",
        ".....kllllk.....",
        "....kllllllk....",
        "...kllkllkllk...",
        "..kllllllllllk..",
        ".kllkwkwkwkwllk.",
        ".klkwrrrrrrwklk.",
        "klkwrrrrrrrrwklk",
        "klkwrrrrrrrrwklk",
        ".klkwrrrrrrwklk.",
        ".kllkwkwkwkwllk.",
        "..kllllllllllk..",
        "...kkllllllkk...",
        ".....kkkkkk.....",
        "................",
    ],
}

PALETTES = {
    "orange": {"o": (232, 120, 34), "d": (178, 82, 22)},
    "purple": {"o": (110, 66, 140), "d": (80, 46, 104)},
    "teal": {"o": (28, 128, 112), "d": (20, 96, 84)},
    "pink": {"o": (226, 84, 120), "d": (170, 54, 88)},
    "black": {"o": (40, 40, 46), "d": (20, 20, 24), "l": (112, 118, 130)},
}
COMMON = {"k": (20, 18, 16), "w": (246, 242, 232), "l": (214, 210, 200), "g": (150, 150, 158), "r": (170, 40, 44), "y": (240, 170, 40)}


def logo(company: str) -> Image.Image:
    rows = LOGOS[company]
    pal = {**COMMON, **PALETTES[company]}
    im = Image.new("RGBA", (16, len(rows)))
    for y, row in enumerate(rows):
        for x, ch in enumerate(row[:16]):
            if ch != ".":
                im.putpixel((x, y), pal[ch] + (255,))
    return im
