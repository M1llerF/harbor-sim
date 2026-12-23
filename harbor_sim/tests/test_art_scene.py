"""The pixel table in the game (gui/artscene.py): every place the game names is on the table and
answers a click, every piece lies on the table above the control strip, ships keep facing east,
and what is drawn uses only the master palette. States come from bot games of three and four."""

import numpy as np
import pytest

from harbor_sim.gui.artimages import load_table
from harbor_sim.components import PLAYER_COLORS
from harbor_sim.gui.artscene import BACKDROP, ArtScene
from harbor_sim.gui.sprites import Layer
from harbor_sim.gui.tools.pixel.art.looks import LOOKS, SIGN
from harbor_sim.gui.tools.pixel.art.master import MASTER
from harbor_sim.interact.pieces import PIECE_KINDS
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.zones import Piece, ZoneKind

K = ZoneKind
SEATINGS = ((4, 0), (4, 1), (3, 0))
PALETTE = {tuple(rgb) for rgb in MASTER.values()}


def bot_states(players: int, seed: int = 3, every: int = 25, moves: int = 200):
    session = GameSession(GameConfig(players=players, human_seat=None, bots=["heuristic"] * players, seed=seed))
    states = []
    for n in range(moves):
        if session.over or not session.bots_may_act:
            break
        session.bot_step()
        if n % every == 0:
            states.append(session.state.clone())
    return states


@pytest.fixture(scope="module")
def scenes(tmp_path_factory):
    folder = tmp_path_factory.mktemp("art")
    made = {}
    for players, focus in SEATINGS:
        colours = {i: PLAYER_COLORS[i].value for i in range(players)}
        made[players, focus] = ArtScene(players, focus,
                                        load_table(ArtScene.seating(players, colours, focus), folder=folder))
    return made


@pytest.fixture(scope="module")
def states():
    return {3: bot_states(3), 4: bot_states(4)}


@pytest.mark.parametrize("players, focus", SEATINGS)
def test_every_zone_is_on_the_table_and_answers_a_click_at_its_centre(scenes, states, players, focus):
    scene = scenes[players, focus]
    for state in states[players]:
        for zone, quad, _ in scene.zone_rects(state):
            box = quad.bbox
            assert 0 <= box.x0 < box.x1 <= 640 and 0 <= box.y0 < box.y1 <= 360, zone
            assert zone in scene.zones_at(*box.center, state), zone


@pytest.mark.parametrize("players, focus", SEATINGS)
def test_pieces_lie_on_the_table_above_the_strip_and_ships_face_east(scenes, states, players, focus):
    scene = scenes[players, focus]
    strip = scene.controls.y0
    for state in states[players]:
        sprites = scene.layout(state)
        for sprite in sprites:
            box = sprite.quad.bbox
            assert box.x0 >= 0 and box.y0 >= 0 and box.x1 <= 640 and box.y1 <= 360, sprite
            if sprite.asset != BACKDROP:
                assert box.y1 <= strip, sprite                          # the strip is the strip's own
            assert sprite.frame or sprite.asset in scene.assets, sprite  # drawn in memory, nothing missing
        ships = [s for s in sprites if s.token is not None and s.token.piece is Piece.SHIP]
        assert len(ships) == players
        assert all(s.angle == 0 and s.sideways for s in ships)
        places = {(round(s.x), round(s.y)) for s in ships}
        assert len(places) == players                                   # no two ships on one spot


@pytest.mark.parametrize("players, focus", SEATINGS)
def test_a_drawn_table_uses_only_the_master_palette(scenes, states, players, focus):
    scene = scenes[players, focus]
    state = states[players][-1]
    picture = np.zeros((360, 640, 3), np.uint8)
    for sprite in sorted(scene.layout(state), key=lambda s: s.layer):
        if not sprite.asset:
            continue
        rgba = scene.assets[sprite.asset]
        x0, y0 = round(sprite.x - sprite.w / 2), round(sprite.y - sprite.h / 2)
        on = rgba[..., 3] > 0
        picture[y0:y0 + sprite.h, x0:x0 + sprite.w][on] = rgba[..., :3][on]
    colours = {tuple(int(v) for v in rgb) for rgb in np.unique(picture[:scene.controls.y0].reshape(-1, 3), axis=0)}
    assert colours <= PALETTE, colours - PALETTE


def test_crates_and_the_company_panels_keep_their_day_colours_in_every_look(scenes, states):
    scene = scenes[4, 0]
    kept = [s.asset for state in states[4] for s in scene.layout(state)
            if s.token is not None and s.token.piece is Piece.CONTAINER or s.zone is not None and s.zone.kind is K.PURSE]
    assert kept
    for look in LOOKS[1:]:
        assert not np.array_equal(scene.dressed(BACKDROP, look), scene.dressed(BACKDROP, "day"))
        for name in set(kept):
            day, now = scene.dressed(name, "day"), scene.dressed(name, look)
            assert np.array_equal(day[scene.pictures[name][1] == SIGN], now[scene.pictures[name][1] == SIGN])
            assert (scene.pictures[name][1] == SIGN).sum() >= 40


def test_movable_pieces_name_their_zone(scenes, states):
    """Every piece a player can pick up says where it is, so a drag starts from the right place."""
    scene = scenes[4, 0]
    for state in states[4]:
        for sprite in scene.layout(state):
            if sprite.token is not None and PIECE_KINDS[sprite.token.piece].draggable:
                assert sprite.zone is not None, sprite
                if sprite.layer in (Layer.PIECE, Layer.CARGO) and sprite.zone.kind is not K.SHIP:
                    quad = scene.quad_of(sprite.zone, state)
                    assert quad is not None and quad.bbox.contains(sprite.x, sprite.y), (sprite.zone, sprite)


def test_a_sideways_sail_keeps_its_heading_and_a_ship_in_its_way_makes_room():
    """Out of a berth at the bottom, along the passage, up into a berth at the top: an anchored
    ship under that berth slides aside while the hull passes and back after. They never overlap."""
    from harbor_sim.events import ShipMoved
    from harbor_sim.gui.animate import plan
    from harbor_sim.gui.sprites import Sprite
    from harbor_sim.interact.pieces import ship_token
    from harbor_sim.state import Location
    from harbor_sim.zones import dock

    def ship(owner, x, y, approach_y=200):
        return Sprite(x, y, 40, 16, Layer.SHIP, f"ship-{owner}", token=ship_token(owner), approach=(x, approach_y),
                      sideways=True)
    anchored = ship(1, 505, 150)
    before = [ship(0, 100, 300), anchored]
    after = [ship(0, 500, 60), anchored]
    tweens = plan([ShipMoved(0, dock(Location.OCEAN), dock(Location.HARBOR, 2))], before, after)
    sail = next(t for t in tweens if t.sprite == 0)
    assert {pose.heading for pose in sail.route} == {0}
    assert [(p.x, p.y) for p in sail.route] == [(100, 300), (100, 200), (500, 200), (500, 60)]
    room = next(t for t in tweens if t.sprite == 1)
    assert room.at(0)[:2] == room.at(1)[:2] == (505, 150)
    for k in range(101):
        (x0, y0, _), (x1, y1, _) = sail.at(k / 100), room.at(k / 100)
        assert abs(x0 - x1) >= 40 or abs(y0 - y1) >= 16, k
