"""Hand-made pixel art (gui/tools/pixel/art): the table is built on the 640x360 grid from the master palette,
and a cell's cached backdrop with its live pieces is the picture drawn step by step."""

import numpy as np
import pytest

pytest.importorskip("PIL.Image")

from harbor_sim.gui.pixels import pixels
from harbor_sim.gui.tools.pixel.art import board, container_island, deal_marks, layers, master, offshore_bank, table

MASTER = {tuple(v) for v in master.MASTER.values()}


def used(img):
    a = np.array(img.convert("RGBA"))
    return {tuple(int(c) for c in p) for p in a[a[..., 3] > 0][:, :3]}


COMPANIES = ("orange", "purple", "teal", "pink", "black")
FULL = dict(board.MIDGAME, factories=("white", "green", "blue", "red"), warehouses=5)
FOUR_SHIPS = (("teal", ()), ("black", ((0, "red"),)), ("purple", ()), ("pink", ((4, "white"),)))


def test_table_is_640_by_360_deterministic_and_in_the_palette():
    a, b = table.compose(**table.FOUR), table.compose(**table.FOUR)
    assert a.size == (640, 360)
    assert np.array_equal(np.array(a), np.array(b))
    assert used(a) <= MASTER | {(28, 30, 38)}


def _water(w, h):
    """A patterned sea, so a shadow falling on it shows."""
    a = np.zeros((h, w, 3), np.uint8)
    a[:] = master.MASTER["deep"]
    a[::3, ::5] = master.MASTER["crest"]
    return a


def _layered(bg, steps):
    back = layers.Backdrop.draw(bg.copy(), steps)
    a = back.a.copy()
    for _, piece in layers.pieces(back, steps):
        layers.overlay(a, piece)
    return a


@pytest.mark.parametrize("cell", [*[("board", c, "top" if k % 2 else "bottom", k % 3) for k, c in enumerate(COMPANIES)],
                                  ("bank", 0), ("bank", 1), ("island",)])
def test_the_backdrop_and_its_pieces_redraw_the_cell_exactly(cell):
    """The game draws a cell as its cached backdrop with the live pieces on top. That must be the very
    picture drawn step by step, which is what the overlap checks see."""
    if cell[0] == "board":
        _, company, quay, k = cell
        state, ships = [(board.START, ()), (board.MIDGAME, board.SHIPS), (FULL, FOUR_SHIPS)][k]
        steps = board.steps(company, state, ships, quay)
        bg = _water(board.W, board.H)
    elif cell[0] == "bank":
        state = [offshore_bank.SAMPLE, {**offshore_bank.SAMPLE, "money": None, "cargo": None}][cell[1]]
        steps = table.bank_steps(state, (("purple", ((0, "white"),)), ("pink", ())), offshore_bank.BAY_ORDER)
        bg = _water(*offshore_bank.CELL)
    else:
        steps = table.island_steps(container_island.DEMO_CARGO, (("teal", ((1, "red"),)),), tuple(container_island.HEXES))
        bg = _water(*container_island.CELL)
    whole = layers.run(container_island.Canvas(bg.copy()), steps).a
    assert np.array_equal(_layered(bg, steps), whole)


def test_the_signs_of_a_negotiation_are_whole_and_all_differ_in_shape():
    signs = {name: sign for name, sign in vars(deal_marks).items() if name.isupper() and name != "INKS"}
    assert all(len({len(row) for row in rows}) == 1 and len(rows) <= 10 for rows, _ in signs.values())
    shapes = {name: pixels(*sign)[..., 3].tobytes() for name, sign in signs.items()}
    assert len(set(shapes.values())) == len(shapes)
    crate, rows = container_island.CONTAINER, deal_marks.ANY_CRATE[0]
    assert (len(rows[0]), len(rows)) == (len(crate[0]), len(crate))
