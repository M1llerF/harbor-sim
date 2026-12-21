"""Headless tests of the photo table: assets, scene regions, snap slots, hit-testing and tweens."""

import random
import struct
from collections import Counter

import pytest

from harbor_sim import components as C
from harbor_sim.agents import RandomAgent
from harbor_sim.engine import apply_events
from harbor_sim.gui.animate import plan
from harbor_sim.gui.assets_index import ASSETS_DIR, SCALES, asset_file
from harbor_sim.gui.scene import (SCENE, TABLE_H, TABLE_W, Rect, SlotLayout, TableScene, asset_requests,
                                  region_of)
from harbor_sim.interact.draft import Draft
from harbor_sim.interact.pieces import PIECE_KINDS
from harbor_sim.movegen import SimplePricing, legal_moves
from harbor_sim.moves import Bid
from harbor_sim.state import Location, Side, setup_game
from harbor_sim.view import observe
from harbor_sim.zones import SUPPLY, Piece, ZoneKind, island, lot

from .builders import W, delivering_game

LENGTH_MAX = "extended"


def png_size(path) -> tuple[int, int]:
    with open(path, "rb") as f:
        header = f.read(24)
    assert header[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", header[16:24])


def test_every_asset_the_scene_draws_is_prepared():
    requests = asset_requests()
    assert len(requests) > 50
    for scale in SCALES:
        for asset, w, h, rotate in requests:
            path = asset_file(ASSETS_DIR, scale, asset, w, h, rotate)
            assert path.is_file(), f"missing {path.name} at scale {scale}: run gui/tools/prepare_assets.py"
            pw, ph = png_size(path)
            target_w, target_h = max(1, round(w * scale)), max(1, round(h * scale))
            assert pw <= target_w + 1 and ph <= target_h + 1 and (pw >= target_w - 1 or ph >= target_h - 1)
    for piece, kind in PIECE_KINDS.items():
        if kind.draggable:
            assert any(asset.startswith(kind.sprite) for asset, *_ in requests), piece
    total = sum(p.stat().st_size for p in ASSETS_DIR.rglob("*.png"))
    assert total < 40 * 2 ** 20


def test_assets_load_as_photo_images():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    from harbor_sim.gui.renderer import ImageBank
    try:
        for scale in (SCALES[0], SCALES[-1]):
            images = ImageBank(root, scale=scale)
            for request in sorted(asset_requests()):
                image = images.get(*request)
                assert image is not None and image.width() > 0 and image.height() > 0, request
    finally:
        root.destroy()


def sampled_states(players: int, seed: int, every: int = 6, max_turns: int = 120):
    state = setup_game(players, seed=seed)
    agents = [RandomAgent(seed * 10 + seat) for seat in range(players)]
    count = 0
    while not state.game_over and state.turn <= max_turns:
        if count % every == 0:
            yield state
        actor = state.pending.actor
        move = agents[actor].choose(observe(state, actor), legal_moves(state, SimplePricing()))
        apply_events(state, move)
        count += 1
    yield state


def test_every_drop_zone_has_a_region_for_every_seat_count_and_seat():
    kinds = set()
    for players in C.SUPPORTED_PLAYER_COUNTS:
        for state in sampled_states(players, seed=players, every=9):
            for seat in range(players):
                scene = TableScene(players, seat)
                view = observe(state, seat)
                rects = {zone: rect for zone, rect, _ in scene.zone_rects(view.state)}
                for zone in Draft(view).drop_zones():
                    kinds.add(zone.kind)
                    assert region_of(zone, view.state) is not None, zone
                    assert zone in rects, zone
                    assert rects[zone].w > 0 and rects[zone].h > 0
    assert kinds >= set(ZoneKind) - {ZoneKind.DELIVERY_BID}


def test_layouts_draw_only_prepared_assets_inside_the_table():
    requests = asset_requests()
    for players in C.SUPPORTED_PLAYER_COUNTS:
        for state in sampled_states(players, seed=10 + players, every=5):
            for focus in (0, players - 1):
                view = observe(state, focus)
                for sprite in TableScene(players, focus).layout(view.state, sealed_bidders=view.sealed_bidders):
                    if sprite.asset:
                        assert sprite.image_key in requests, sprite
                    assert -40 <= sprite.x <= TABLE_W + 40 and -40 <= sprite.y <= TABLE_H + 40, sprite


def test_focus_board_is_largest_and_boards_do_not_overlap():
    for players in C.SUPPORTED_PLAYER_COUNTS:
        for focus in range(players):
            scene = TableScene(players, focus)
            sizes = {seat: placed.rect.w for seat, placed in scene.boards.items()}
            assert max(sizes, key=sizes.get) == focus and len(set(sizes.values())) == 2
            rects = [placed.rect for placed in scene.boards.values()]
            for a in rects:
                assert 0 <= a.x0 and a.x1 <= TABLE_W and 0 <= a.y0 and a.y1 <= TABLE_H
                assert all(a == b or a.x1 <= b.x0 or b.x1 <= a.x0 or a.y1 <= b.y0 or b.y1 <= a.y0 for b in rects)


def inside(point, rect, slack=0.5):
    return rect.x0 - slack <= point[0] <= rect.x1 + slack and rect.y0 - slack <= point[1] <= rect.y1 + slack


def test_slot_layouts_keep_pieces_inside_the_rect():
    rect = Rect(10, 20, 110, 80)
    for layout in (SlotLayout(), SlotLayout(cols=2), SlotLayout(cols=3), SlotLayout(cols=1, fixed=4)):
        for n in range(1, 60 if not layout.fixed else 5):
            for size in ((20, 10), (46, 22), (5, 5)):
                points = layout.place(n, size, rect)
                assert len(points) == n
                # A printed track's cells may be smaller than the piece; then only its centre is in the cell.
                cell = (rect.w, rect.h / layout.fixed) if layout.fixed else (rect.w, rect.h)
                fits = size[0] <= cell[0] and size[1] <= cell[1]
                for x, y in points:
                    assert inside((x, y), rect)
                    if fits:
                        assert inside((x - size[0] / 2, y - size[1] / 2), rect)
                        assert inside((x + size[0] / 2, y + size[1] / 2), rect)


def maxed_state(players: int):
    """Every store at the largest count the setup allows (not a reachable game, just a stress test)."""
    state = setup_game(players, LENGTH_MAX, seed=1)
    total = C.CONTAINERS_PER_COLOR[LENGTH_MAX][players]
    for p in state.players:
        board = p.board
        board.factories = list(C.COLORS[:C.MAX_FACTORIES])
        board.warehouses = C.MAX_WAREHOUSES
        board.factory_district.lots[1] = Counter({W: C.MAX_FACTORIES * C.FACTORY_STORAGE_PER_FACTORY})
        board.harbor_district.lots[6] = Counter({W: C.MAX_WAREHOUSES})
        p.ship.cargo = Counter({W: C.SHIP_CAPACITY})
        p.ship.location = Location.BANK
        state.island[p.index] = Counter({c: total for c in C.COLORS})
        state.bank.holding[p.index] = Counter({c: total for c in C.COLORS})
    state.bank.container_lots = [Counter({c: total for c in C.COLORS}) for _ in range(C.BANK_LOT_COUNT)]
    return state


def test_snap_positions_stay_inside_their_regions_at_maximum_counts():
    for players in C.SUPPORTED_PLAYER_COUNTS:
        state = maxed_state(players)
        for focus in (0, players - 1):
            scene = TableScene(players, focus)
            rects = {zone: rect for zone, rect, _ in scene.zone_rects(state)}
            sprites = scene.layout(state)
            pieces = [s for s in sprites if s.token is not None]
            assert sum(s.token.piece is Piece.CONTAINER and s.zone.kind is ZoneKind.ISLAND for s in pieces) == (
                players * 5 * C.CONTAINERS_PER_COLOR[LENGTH_MAX][players])
            for sprite in pieces:
                rect = rects[sprite.zone]
                assert inside((sprite.x, sprite.y), rect), (sprite.zone, sprite.token)
                fits = sprite.w <= rect.w and sprite.h <= rect.h
                if fits and sprite.zone.kind is not ZoneKind.DOCK:
                    assert inside((sprite.rect.x0, sprite.rect.y0), rect) and inside((sprite.rect.x1, sprite.rect.y1), rect)


def test_zone_at_inverts_the_region_layout():
    for players in C.SUPPORTED_PLAYER_COUNTS:
        for state in sampled_states(players, seed=20 + players, every=15):
            scene = TableScene(players, players - 1)
            placed = scene.zone_rects(state)
            for zone, rect, layer in placed:
                hit = scene.zone_at(*rect.center, state)
                if hit == zone:
                    continue
                hit_rect, hit_layer = next((r, l) for z, r, l in placed if z == hit)
                # Only a region drawn on top, or one sharing the rect (everyone's Bank bid tray), may win.
                assert hit_layer > layer or (hit_rect == rect and hit.kind is zone.kind), (zone, hit)
                assert zone in scene.zones_at(*rect.center, state)
            for owner in range(players):
                for zone in (lot(Side.FACTORY, owner, 1), lot(Side.HARBOR, owner, 6), island(owner)):
                    rect = next(r for z, r, _ in placed if z == zone)
                    assert scene.zone_at(*rect.center, state) == zone
    assert scene.zone_at(-50, -50, state) is None


def test_scene_rows_are_one_per_location():
    keys = list(SCENE)
    assert len(keys) == len(set(keys))
    for (kind, _), region in SCENE.items():
        assert isinstance(kind, ZoneKind) and region.rect.w > 0 and region.rect.h > 0


def test_layout_shows_no_hidden_information():
    s = delivering_game()
    apply_events(s, Bid(7))       # player 1 seals a bid; player 2 looks at the table
    view = observe(s, 2)
    sprites = TableScene(3, 2).layout(view.state, sealed_bidders=view.sealed_bidders)
    assert not any(sprite.text.startswith("bid $") for sprite in sprites)
    assert any(sprite.asset == "bid-marker" and sprite.zone.owner == 1 for sprite in sprites)
    assert not any(sprite.asset and "card" in sprite.asset for sprite in sprites)
    after_reveal = observe(s, 1)
    own = TableScene(3, 1).layout(after_reveal.state, sealed_bidders=after_reveal.sealed_bidders)
    assert any(sprite.text == "bid $7" for sprite in own)


def test_tweens_follow_the_events_to_the_new_drawing():
    rng = random.Random(3)
    moved = Counter()
    for state in sampled_states(4, seed=31, every=1, max_turns=60):
        if state.game_over:
            break
        scene = TableScene(4, 0)
        before = scene.layout(state)
        moves = legal_moves(state, SimplePricing())
        events = apply_events(after := state.clone(), rng.choice(moves))
        events = [e for e in events if e.visible(0)]
        drawn = scene.layout(after)
        for tween in plan(events, before, drawn):
            if tween.sprite is not None:
                assert (drawn[tween.sprite].x, drawn[tween.sprite].y) == tween.end
                moved[drawn[tween.sprite].token.piece] += 1
            else:
                assert tween.ghost.asset == "bill-01"
                moved["cash"] += 1
        made_by_hand = {(getattr(e, "src", SUPPLY), e.dst) for e in events if hasattr(e, "dst")}
        assert not [t for t in plan(events, before, drawn, skip=made_by_hand) if t.sprite is not None]
    assert moved[Piece.CONTAINER] and moved[Piece.SHIP] and moved["cash"]
