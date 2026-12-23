"""Hand-drawn 16x16 pixel logos of the five companies, traced by eye from the user's board art
(crab, octopus and shrimp redrawn and approved by the user 2026-12-22).
Keys: . clear, k outline, o main, d main shade, w white, l light, g grey, r red."""
from PIL import Image

LOGOS = {
    "orange": [   # United Miscellany Co.: a crab, claws up
        "................",
        ".kk..........kk.",
        "kook.kk..kk.kook",
        "kok.kwwkkwwk.kok",
        "kookkwkkkkwkkook",
        ".koookkookkoook.",
        "...kooooooook...",
        "..kooooooooook..",
        ".kooooooooooook.",
        ".kooooooooooook.",
        ".kdoookkkkooodk.",
        "..kddddddddddk..",
        ".kokkkkkkkkkkok.",
        "kok.kok..kok.kok",
        ".k...k....k...k.",
        "................",
    ],
    "purple": [   # Kraken Global Holdings: an octopus
        "................",
        ".....kkkkkk.....",
        "...kkooooookk...",
        "..kooooooooook..",
        "..kooooooooook..",
        "..kowwkoowwkok..",
        "..kowkkoowkkok..",
        "..kooooooooook..",
        "...kooooooook...",
        "..kooooooooook..",
        ".kookookkookook.",
        "kookkok..kokkook",
        "kdk.kdk..kdk.kdk",
        ".kk.kok..kok.kk.",
        "....kk....kk....",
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
    "pink": [     # Saint Krill Logistics: a curled shrimp
        ".........k....k.",
        ".....kkkk.k..k..",
        "...kkooookkkk...",
        "..koodooowkook..",
        "..kodooookkoook.",
        ".koodoooooookk..",
        ".kodoookkkkk....",
        ".koooodk.k.k....",
        ".kddoook........",
        ".kooodok...kkk..",
        "..koooddkkkooook",
        "..kddooooooddok.",
        "...kooddoooookk.",
        "....kkoooddoook.",
        "......kkkkkkook.",
        "............kk..",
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
    "orange": {"o": (232, 120, 34), "d": (168, 80, 20)},
    "purple": {"o": (130, 78, 182), "d": (86, 48, 124)},
    "teal": {"o": (28, 128, 112), "d": (20, 96, 84)},
    "pink": {"o": (232, 98, 158), "d": (164, 58, 106)},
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
