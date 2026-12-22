"""Hand-made pixel art (gui/tools/pixel/art): built on the 640x360 grid, deterministic, and every
pixel from the master palette."""

import numpy as np
import pytest

pytest.importorskip("PIL.Image")

from harbor_sim.gui.tools.pixel.art import container_island, logos, master, offshore_bank  # noqa: E402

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
