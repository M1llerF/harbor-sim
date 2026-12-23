"""The container ship (approved by the user 2026-12-21), rebuilt so its five holds carry the game's own container sprite, rotated a
quarter turn (10x6 -> 6x10, light edge to the west, the side the light comes from). 43 x 16, bow east."""
from . import container_island as ci
from . import looks

L, DECK = 43, 14                      # length; deck rows 0..13, hull face rows 14..15
HOLD_X = [8 + 6 * b for b in range(5)]
HOLD_Y = 2
CONTAINER_ROT = ["".join(row[len(row) - 1 - i] for row in ci.CONTAINER) for i in range(len(ci.CONTAINER[0]))]
HOLD = ["kkkkkk"] + ["kaaaak"] * 8 + ["kkkkkk"]


def ship_pixels(x0, y0, player, cargo=()):
    col, dk = ci.PLAYER[player]

    def xe(y):
        return L - 1 - int(round(abs(y - 6.5) * 0.7))
    grid = {}
    hull = {(x, y) for y in range(DECK) for x in range(0, xe(y) + 1)}
    for (x, y) in hull:
        edge = any((x + dx, y + dy) not in hull for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
        grid[(x, y)] = "ink" if edge else "steel"
    for (x, y) in hull:                                   # the rim in the owner's colour
        if grid[(x, y)] == "steel" and any(grid.get((x + dx, y + dy)) == "ink" for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
            grid[(x, y)] = col
    for x in range(1, xe(DECK - 1) + 1):                  # south hull face
        grid[(x, DECK)] = dk
        grid[(x, DECK + 1)] = "ink"
    grid[(0, DECK)] = "ink"
    grid[(xe(DECK - 1) + 1, DECK)] = "ink"
    for x in range(1, 7):                                 # bridge at the stern
        for y in range(1, DECK - 1):
            grid[(x, y)] = "ink" if x in (1, 6) or y in (1, DECK - 2) else "white"
    for y in range(3, DECK - 3):
        grid[(5, y)] = "ink"
    for y in (5, 8):
        grid[(3, y)] = col
    loads = dict(cargo)
    for b, hx in enumerate(HOLD_X):
        if b in loads:
            rows, cmap = CONTAINER_ROT, ci.container(loads[b])
        else:
            rows, cmap = HOLD, {"k": "steel_dk", "a": "asphalt_dk"}
        for j, row in enumerate(rows):
            for i, c in enumerate(row):
                grid[(hx + i, HOLD_Y + j)] = cmap[c]
    return [(x0 + x, y0 + y, c) for (x, y), c in grid.items()]


def draw(cv, x, y, player):
    """An empty ship with its shadow on the water, and its bridge windows, which light up at night."""
    cv.blit_pixels(ship_pixels(x, y, player), shadow=((1, 1), (1, 2)))
    for dy in (5, 8):
        cv.tag[y + dy, x + 3] = looks.WINDOW


def hold_pixels(x0, y0, hold, colour):
    """One container in a hold section: the pixels ship_pixels draws there for it."""
    cmap = ci.container(colour)
    hx = HOLD_X[hold]
    return [(x0 + hx + i, y0 + HOLD_Y + j, cmap[c]) for j, row in enumerate(CONTAINER_ROT) for i, c in enumerate(row)]
