"""The pixel table in the game (gui/artscene.py): every place the game names is on the table and
answers a click, every container is drawn, and every piece names its place. States come from bot games of three and four."""

from collections import Counter

import pytest

from harbor_sim.gui.art_layout import SHIP_L
from harbor_sim.gui.artimages import load_table
from harbor_sim.components import PLAYER_COLORS
from harbor_sim.engine import apply_events
from harbor_sim.gui.artscene import ArtScene
from harbor_sim.gui.paper import EMPTY_BERTH, PLAYS, VARIANTS, H, frames
from harbor_sim.gui.sprites import Layer
from harbor_sim.interact.pieces import PIECE_KINDS
from harbor_sim.interact.session import GameConfig, GameSession
from harbor_sim.moves import Bid
from harbor_sim.state import Location
from harbor_sim.view import observe
from harbor_sim.zones import SUPPLY, Piece, ZoneKind, container_zones, delivery_bid, dock

from .builders import delivering_game

K = ZoneKind
SEATINGS = ((4, 1), (3, 0))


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


def test_every_zone_is_on_the_table_and_answers_a_click_at_its_centre(scenes, states):
    for (players, _), scene in scenes.items():
        for state in states[players]:
            for zone, rect, _ in scene.zone_rects(state):
                assert 0 <= rect.x0 < rect.x1 <= 640 and 0 <= rect.y0 < rect.y1 <= 360, zone
                assert zone in scene.zones_at(*rect.center, state), zone


def test_every_container_is_drawn_where_it_is(scenes, states):
    for (players, _), scene in scenes.items():
        for state in states[players]:
            drawn = Counter((sprite.zone, sprite.token.color) for sprite in scene.layout(state)
                            if sprite.token is not None and sprite.token.piece is Piece.CONTAINER)
            for zone, held in container_zones(state):
                assert zone == SUPPLY or {c: drawn[zone, c] for c in held} == held, zone


def test_movable_pieces_name_their_zone(scenes, states):
    """Every piece a player can pick up says where it is, so a drag starts from the right place."""
    scene = scenes[4, 1]
    for state in states[4]:
        for sprite in scene.layout(state):
            if sprite.token is not None and PIECE_KINDS[sprite.token.piece].draggable:
                assert sprite.zone is not None, sprite
                if sprite.layer in (Layer.PIECE, Layer.CARGO) and sprite.zone.kind is not K.SHIP:
                    rect = scene.rect_of(sprite.zone, state)
                    assert rect is not None and rect.contains(sprite.x, sprite.y), (sprite.zone, sprite)


def test_a_sealed_bid_shows_its_amount_only_to_its_bidder(scenes):
    """Player 1 seals a bid. The table looks the same to player 2 whatever it is, and player 1 sees the amount."""
    def seen(seat: int, amount: int) -> list:
        state = delivering_game()
        apply_events(state, Bid(amount))
        view = observe(state, seat)
        return scenes[3, 0].layout(view.state, sealed_bidders=view.sealed_bidders)

    assert any(sprite.zone == delivery_bid(1) for sprite in seen(2, 7))
    assert seen(2, 7) == seen(2, 3)
    assert seen(1, 7) != seen(1, 3)


def test_what_becomes_of_a_deal_shows_where_no_ship_ever_lies(scenes):
    for (players, _), scene in scenes.items():
        for owner in range(players):
            for visitor in set(range(players)) - {owner}:
                assert scene.berth_index(dock(Location.HARBOR, owner), visitor, ()) != EMPTY_BERTH
    for kind in PLAYS:
        for variant in range(VARIANTS):
            shown = frames(kind, "black", "pink", variant)
            assert sum(frame.ms for frame in shown) < 1600
            assert all(frame.picture.shape == (H, SHIP_L, 4) for frame in shown)
