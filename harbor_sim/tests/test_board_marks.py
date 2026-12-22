"""The boards' numbers drawn by the scene for a skin whose board art does not print them (the
pixel skin): lot prices, the costs of the track cells not yet built, and the storage beside each
track, upright on every seat and inside each board."""

from harbor_sim import components as C
from harbor_sim.gui.scene import FACTORY_LOTS, HARBOR_LOTS, SCENE, Layer, TableScene
from harbor_sim.state import setup_game
from harbor_sim.zones import ZoneKind

K = ZoneKind
MARK_STYLES = {"price", "cost", "ink"}


def marks(scene, state):
    return [s for s in scene.layout(state) if s.style in MARK_STYLES]


def test_a_printed_skin_gets_no_marks():
    state = setup_game(4, seed=3)
    assert marks(TableScene(4, 0), state) == []


def test_every_board_gets_its_prices_storage_and_the_costs_of_unbuilt_cells():
    for players in C.SUPPORTED_PLAYER_COUNTS:
        state = setup_game(players, seed=players)
        board = state.players[1].board
        board.factories = list(C.COLORS[:3])
        board.warehouses = C.MAX_WAREHOUSES
        scene = TableScene(players, 0, printed=False)
        drawn = marks(scene, state)
        for seat, mount in scene.boards.items():
            mine = [s for s in drawn if mount.outline().contains(s.x, s.y)]
            texts = [s.text for s in mine]
            player = state.players[seat].board
            assert sorted(s.text for s in mine if s.style == "price") == sorted(
                f"${p}" for p in [*HARBOR_LOTS, *FACTORY_LOTS])
            costs = [*(c for k, c in enumerate(C.FACTORY_TRACK_COSTS) if k >= len(player.factories)),
                     *(c for k, c in enumerate(C.WAREHOUSE_TRACK_COSTS) if k >= player.warehouses)]
            assert sorted(s.text for s in mine if s.style == "cost") == sorted(f"${c}" if c else "FREE" for c in costs)
            storage = [str(C.FACTORY_STORAGE_PER_FACTORY * (k + 1)) for k in range(C.MAX_FACTORIES)] + \
                      [str(C.HARBOR_STORAGE_PER_WAREHOUSE * (k + 1)) for k in range(C.MAX_WAREHOUSES)]
            assert sorted(s.text for s in mine if s.style == "ink") == sorted(storage)
            assert len(texts) == len(mine)
        assert len(drawn) == sum(1 for s in drawn for m in scene.boards.values() if m.outline().contains(s.x, s.y))
        assert all(s.angle == 0 and s.layer == Layer.FRAME and s.asset is None for s in drawn)


def test_a_cost_sits_in_its_empty_track_cell():
    state = setup_game(3, seed=1)
    scene = TableScene(3, 0, printed=False)
    for seat, mount in scene.boards.items():
        player = state.players[seat].board
        for kind, built in ((K.FACTORY_TRACK, len(player.factories)), (K.WAREHOUSE_TRACK, player.warehouses)):
            region = SCENE[(kind, None)]
            rect = mount.units(region.rect)
            cell_h = rect.h / region.slots.fixed
            cells = [mount.quad(rect._replace(y0=rect.y0 + k * cell_h, y1=rect.y0 + (k + 1) * cell_h))
                     for k in range(region.slots.fixed)]
            costs = [s for s in marks(scene, state) if s.style == "cost"]
            for k, cell in enumerate(cells):
                inside = [s for s in costs if cell.contains(s.x, s.y)]
                assert len(inside) == (0 if k < built else 1), (seat, kind, k)
