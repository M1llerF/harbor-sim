"""Hand-made pixel art (gui/tools/pixel/art): built on the 640x360 grid, deterministic, and every
pixel from the master palette."""

import numpy as np
import pytest

pytest.importorskip("PIL.Image")

from harbor_sim.gui.tools.pixel.art import (board, container_island, emblems, layers, logos,  # noqa: E402
                                            master, offshore_bank, ship, table)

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
@pytest.mark.parametrize("quay", ("top", "bottom"))
@pytest.mark.parametrize("state,ships", [(board.START, ()), (board.MIDGAME, board.SHIPS), (FULL, FOUR_SHIPS)])
def test_board_has_no_overlaps(company, quay, state, ships):
    """Scenery never touches game pieces, roads, berths, quay fittings or other scenery, and every
    building, plot and yard stays inside its own cell -- for both orientations of the board."""
    bg = np.zeros((board.H, board.W, 3), np.uint8)
    bg[:] = master.MASTER["deep"]
    cv = board.build(bg, company, state, ships, quay)
    assert cv.problems == []


def test_both_board_orientations_hold_the_same_game_in_mirrored_bands():
    top, bottom = board.GEO["top"], board.GEO["bottom"]
    assert top.F_CELLS[0][0] < top.F_CELLS[-1][0] and bottom.F_CELLS[0][0] > bottom.F_CELLS[-1][0]
    for a, b in ((top.F_CELLS, bottom.F_CELLS), (top.W_CELLS, bottom.W_CELLS)):
        assert [y1 - y0 for y0, y1 in a] == [y1 - y0 for y0, y1 in b]
    assert top.PANEL[1] > top.H_HEAD[0] and bottom.PANEL[3] < bottom.F_HEAD[0]   # panel on the landward side
    assert top.SHIP_Y < top.LAND[1] and bottom.SHIP_Y >= bottom.LAND[3]           # ships on the strait side


WATER = {master.MASTER[c] for c in ("deep", "deep_dk", "crest", "shallow", "shallow_lt", "foam")}


def _berths_are_open_water(a, ship_x, ship_y):
    for sx in ship_x:
        under = {tuple(int(v) for v in px) for px in a[ship_y:ship_y + ship.DECK + 2, sx:sx + ship.L].reshape(-1, 3)}
        assert under <= WATER, (sx, ship_y, under - WATER)


def test_every_berth_is_open_water_on_the_strait_side():
    for quay in ("top", "bottom"):
        bg = np.zeros((board.H, board.W, 3), np.uint8)
        bg[:] = master.MASTER["deep"]
        g = board.GEO[quay]
        land = board.ground(container_island.Canvas(bg), board.THEMES["orange"], g)
        del land
        _berths_are_open_water(bg, board.SHIP_X, g.SHIP_Y)
    bg = np.zeros((offshore_bank.H, offshore_bank.W, 3), np.uint8)
    bg[:] = master.MASTER["deep"]
    _berths_are_open_water(offshore_bank.build(bg, **offshore_bank.SAMPLE).a, offshore_bank.SHIP_X, offshore_bank.SHIP_Y)
    bg = np.zeros((container_island.CELL[1], container_island.CELL[0], 3), np.uint8)
    bg[:] = master.MASTER["deep"]
    cv, _ = container_island.build(bg, container_island.DEMO_CARGO)
    _berths_are_open_water(cv.a, container_island.SHIP_X, container_island.SHIP_Y)


def test_the_strait_holds_every_ship_at_sea_clear_of_the_berths():
    assert table.ROW_H == board.H == offshore_bank.H == container_island.CELL[1]
    assert 2 * table.ROW_H + table.STRAIT + 28 == 360
    places = table.ANCHORAGE
    assert len(places) >= 5 and places[0] >= 0 and places[-1] + ship.L <= 640
    assert all(b - a > ship.L for a, b in zip(places, places[1:]))                  # ships at anchor never touch
    rows = [(table.ANCHOR_Y, table.ANCHOR_Y + ship.DECK + 2), (table.PASSAGE_Y, table.PASSAGE_Y + ship.DECK + 2)]
    assert table.ROW_H <= rows[0][0] and rows[0][1] <= rows[1][0] and rows[1][1] <= table.BOTTOM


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


def test_island_pads_show_ten_containers_and_count_the_rest():
    def shown(load):
        return [s.live for s in container_island.steps({"teal": load}) if s.live and s.live[1] == "teal"]
    ten = ("red",) * 4 + ("blue",) * 3 + ("white",) * 3
    assert shown(ten) == [("pad", "teal", i, c) for i, c in enumerate(ten)]
    assert {(live[2], live[3]) for live in shown(ten + ("white",))} == {("red", 4), ("blue", 3), ("white", 4)}
    assert all(live[0] == "stack" for live in shown(ten + ("white",)))


def test_unseated_companies_have_no_island_pad_or_bank_bay():
    seated = ("orange", "purple", "pink", "black")
    bg = np.zeros((container_island.CELL[1], container_island.CELL[0], 3), np.uint8)
    bg[:] = master.MASTER["deep"]
    cv, _ = container_island.build(bg.copy(), {"teal": ("red",)}, seated=seated)
    teal = tuple(int(round(v)) for v in container_island.HEXES["teal"])
    assert tuple(cv.a[teal[1] - container_island.RAISE, teal[0]]) == master.MASTER["steel"]   # bare pad, no cargo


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


@pytest.mark.parametrize("cell", [*[("board", c, q, s) for c in COMPANIES for q in ("top", "bottom") for s in (0, 1, 2)],
                                  ("bank", 0), ("bank", 1), ("island",)])
def test_the_backdrop_and_its_pieces_redraw_the_cell_exactly(cell):
    """The game draws a cell as its cached backdrop with the live pieces on top; that must be the very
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


def test_a_saved_table_gives_the_same_backdrop_and_pieces(tmp_path):
    seats = {"P1": "purple", "P2": "orange", "P3": "pink", "P4": None}
    made = table.Table(seats)
    made.save(tmp_path / "t.npz")
    loaded = table.Table.load(tmp_path / "t.npz", seats)
    assert np.array_equal(made.a, loaded.a)
    for t in (made, loaded):
        t.cache.clear()
    a = made.board("P2", board.MIDGAME, board.SHIPS)
    b = loaded.board("P2", board.MIDGAME, board.SHIPS)
    assert [k for k, _ in a] == [k for k, _ in b]
    assert all(p.x == q.x and p.y == q.y and np.array_equal(p.rgba, q.rgba) for (_, p), (_, q) in zip(a, b))
