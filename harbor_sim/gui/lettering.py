"""Pixel lettering for every word the window writes, one logical pixel a dot.

The capitals, digits and signs of the boards' 5x7 font (tools/pixel/font.py) with small letters and
punctuation to match, each only as wide as it needs. A line is 9 rows: 7 above the base line, 2 below it."""

from __future__ import annotations

from functools import lru_cache

import numpy as np

from .tools.pixel.font import GLYPHS as CAPITALS

ROWS, LINE = 9, 10          # a line's rows, and the step to the next line
SPACE = 3
_DRAWN = """
a|.....|.....|.###.|....#|.####|#...#|.####
b|#...|#...|###.|#..#|#..#|#..#|###.
c|....|....|.###|#...|#...|#...|.###
d|...#|...#|.###|#..#|#..#|#..#|.###
e|....|....|.##.|#..#|####|#...|.###
f|.##|#..|###|#..|#..|#..|#..
g|....|....|.###|#..#|#..#|#..#|.###|...#|###.
h|#...|#...|###.|#..#|#..#|#..#|#..#
i|#|.|#|#|#|#|#
j|.#|..|.#|.#|.#|.#|.#|.#|#.
k|#...|#...|#..#|#.#.|##..|#.#.|#..#
l|#.|#.|#.|#.|#.|#.|.#
m|.....|.....|##.#.|#.#.#|#.#.#|#.#.#|#.#.#
n|....|....|###.|#..#|#..#|#..#|#..#
o|....|....|.##.|#..#|#..#|#..#|.##.
p|....|....|###.|#..#|#..#|#..#|###.|#...|#...
q|....|....|.###|#..#|#..#|#..#|.###|...#|...#
r|...|...|#.#|##.|#..|#..|#..
s|....|....|.###|#...|.##.|...#|###.
t|.#.|.#.|###|.#.|.#.|.#.|..#
u|....|....|#..#|#..#|#..#|#..#|.###
v|.....|.....|#...#|#...#|#...#|.#.#.|..#..
w|.....|.....|#.#.#|#.#.#|#.#.#|#.#.#|.#.#.
x|....|....|#..#|#..#|.##.|#..#|#..#
y|....|....|#..#|#..#|#..#|#..#|.###|...#|###.
z|....|....|####|...#|.##.|#...|####
I|###|.#.|.#.|.#.|.#.|.#.|###
J|..##|...#|...#|...#|...#|#..#|.##.
Q|.###.|#...#|#...#|#...#|#.#.#|#..#.|.##.#
Z|#####|....#|...#.|..#..|.#...|#....|#####
1|.#.|##.|.#.|.#.|.#.|.#.|###
.|.|.|.|.|.|.|#
,|..|..|..|..|..|..|.#|#.
!|#|#|#|#|#|.|#
?|.##.|#..#|...#|..#.|.#..|....|.#..
'|#|#|.|.|.|.|.
"|#.#|#.#|...|...|...|...|...
:|.|.|#|.|.|.|#
;|..|..|.#|..|..|..|.#|#.
-|...|...|...|###|...|...|...
+|...|...|.#.|###|.#.|...|...
(|.#|#.|#.|#.|#.|#.|.#
)|#.|.#|.#|.#|.#|.#|#.
*|...|#.#|.#.|#.#|...|...|...
&|.#..|#.#.|.#..|#.#.|#..#|#..#|.##.
%|#...#|#..#.|...#.|..#..|.#...|.#..#|#...#
/|..#|..#|.#.|.#.|.#.|#..|#..
<|...|..#|.#.|#..|.#.|..#|...
>|...|#..|.#.|..#|.#.|#..|...
=|...|...|###|...|###|...|...
[|##|#.|#.|#.|#.|#.|##
]|##|.#|.#|.#|.#|.#|##
_|....|....|....|....|....|....|####
#|.#.#.|#####|.#.#.|.#.#.|#####|.#.#.|.....
"""


def _bits(rows) -> np.ndarray:
    bits = np.zeros((ROWS, len(rows[0])), bool)
    for y, row in enumerate(rows):
        bits[y, :len(row)] = [ch == "#" for ch in row]
    return bits


GLYPHS = {ch: _bits(rows) for ch, rows in CAPITALS.items() if ch != " "}
for _line in _DRAWN.strip().splitlines():
    GLYPHS[_line[0]] = _bits(_line[2:].split("|"))
GLYPHS[" "] = np.zeros((ROWS, SPACE - 1), bool)


def width(text: str) -> int:
    return sum(GLYPHS.get(ch, GLYPHS["?"]).shape[1] + 1 for ch in text) - 1 if text else 0


@lru_cache(maxsize=512)
def line(text: str) -> np.ndarray:
    """One line as a mask, 9 rows high."""
    mask = np.zeros((ROWS, max(1, width(text))), bool)
    x = 0
    for ch in text:
        bits = GLYPHS.get(ch, GLYPHS["?"])
        mask[:, x:x + bits.shape[1]] |= bits
        x += bits.shape[1] + 1
    return mask


def fill(text: str, room: int) -> list[str]:
    """The words in lines of at most `room` pixels, each as full as it can be. A line break in the text stays one."""
    if "\n" in text:
        return [line for part in text.split("\n") for line in fill(part, room)]
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if lines[-1] and width(longer) > room:
            lines.append(word)
        else:
            lines[-1] = longer
    return lines


def clip(text: str, room: int) -> str:
    """The words cut short with dots where they do not fit in `room` pixels."""
    if width(text) <= room:
        return text
    while text and width(text + "...") > room:
        text = text[:-1]
    return text.rstrip() + "..."


def wrap(text: str, room: int) -> list[str]:
    """The words in as few lines of at most `room` pixels as they need, the lines about equally long."""
    best = fill(text, room)
    for limit in range(room, 20, -4):
        tighter = fill(text, limit)
        if len(tighter) > len(best) or max(map(width, tighter)) > room:
            break
        best = tighter
    return best


def stamp(pixels: np.ndarray, text: str, x: int, y: int, colour) -> int:
    """Writes a line into an RGB or RGBA picture with its top left at (x, y) and returns where it ends."""
    mask = line(text)
    h, w = min(ROWS, pixels.shape[0] - y), min(mask.shape[1], pixels.shape[1] - x)
    if h > 0 and w > 0:
        spot = pixels[y:y + h, x:x + w]
        spot[mask[:h, :w]] = (*colour, 255)[:pixels.shape[2]]
    return x + mask.shape[1]
