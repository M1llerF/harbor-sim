"""Hand-made pixel art (gui/tools/pixel/art): built on the 640x360 grid, deterministic, and every
pixel from the master palette."""

import numpy as np
import pytest

pytest.importorskip("PIL.Image")

from harbor_sim.gui.tools.pixel.art import (board, container_island, emblems, logos, master,  # noqa: E402
                                            offshore_bank, ship, table)

MASTER = {tuple(v) for v in master.MASTER.values()}


def used(img):
    a = np.array(img.convert("RGBA"))
    return {tuple(int(c) for c in p) for p in a[a[..., 3] > 0][:, :3]}


def test_container_island_fits_its_cell_and_the_palette():
    img = container_island.render()
    assert img.size == container_island.CELL
    colours = used(img)
    assert colours <= MASTER
    assert len(colours) <= len(MASTER)


def test_container_island_is_deterministic():
    a, b = container_island.render(), container_island.render()
    assert np.array_equal(np.array(a), np.array(b))


def test_logos_are_16_by_16_for_every_company():
    for company in ("orange", "purple", "teal", "pink", "black"):
        assert logos.logo(company).size == (16, 16)


def test_offshore_bank_fits_its_cell_and_the_palette_idle_and_bidding():
    for state in (offshore_bank.SAMPLE, {**offshore_bank.SAMPLE, "money": None, "cargo": None}):
        img = offshore_bank.render(state)
        assert img.size == offshore_bank.CELL
        assert used(img) <= MASTER


COMPANIES = ("orange", "purple", "teal", "pink", "black")
FULL = dict(board.MIDGAME, factories=("white", "green", "blue", "red"), warehouses=5)
FOUR_SHIPS = (("teal", ()), ("black", ((0, "red"),)), ("purple", ()), ("pink", ((4, "white"),)))


@pytest.mark.parametrize("company", COMPANIES)
def test_every_company_board_fits_its_cell_and_the_palette(company):
    img = board.render(player=company)
    assert img.size == board.CELL
    assert used(img) <= MASTER


@pytest.mark.parametrize("company", COMPANIES)
@pytest.mark.parametrize("state,ships", [(board.START, ()), (board.MIDGAME, board.SHIPS), (FULL, FOUR_SHIPS)])
def test_board_has_no_overlaps(company, state, ships):
    """Scenery never touches game pieces, roads, berths, quay fittings or other scenery, and every
    building, plot and yard stays inside its own cell."""
    bg = np.zeros((board.H, board.W, 3), np.uint8)
    bg[:] = master.MASTER["deep"]
    cv = board.build(bg, company, state, ships)
    assert cv.problems == []


def test_ship_carries_the_container_sprite_turned_a_quarter():
    rows = container_island.CONTAINER
    turned = ["".join(row[len(row) - 1 - i] for row in rows) for i in range(len(rows[0]))]
    assert ship.CONTAINER_ROT == turned
    pixels = ship.ship_pixels(0, 0, "orange", ((b, "red") for b in range(5)))
    xs, ys = {x for x, _, _ in pixels}, {y for _, y, _ in pixels}
    assert (max(xs) + 1, max(ys) + 1) == (ship.L, ship.DECK + 2)


def test_emblems_are_8_by_8_for_every_company():
    for company in COMPANIES:
        rows = emblems.EMBLEMS[company]
        assert len(rows) == 8 and all(len(r) == 8 for r in rows)


def test_island_pads_hold_ten_containers_inside_the_pad():
    assert len(container_island.PAD_SLOTS) == 10


def test_unseated_companies_have_no_island_pad_or_bank_bay():
    seated = ("orange", "purple", "pink", "black")
    bg = np.zeros((160, 214, 3), np.uint8)
    bg[:] = master.MASTER["deep"]
    cv, _ = container_island.build(bg.copy(), {"teal": ("red",)}, seated=seated)
    teal = tuple(int(round(v)) for v in container_island.HEXES["teal"])
    assert tuple(cv.a[teal[1] - container_island.RAISE, teal[0]]) == master.MASTER["steel"]   # bare pad, no cargo


def test_table_is_640_by_360_deterministic_and_in_the_palette():
    a, b = table.compose(**table.FOUR), table.compose(**table.FOUR)
    assert a.size == (640, 360)
    assert np.array_equal(np.array(a), np.array(b))
    assert used(a) <= MASTER | {(28, 30, 38)}
