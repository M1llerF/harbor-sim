"""Headless tests of the photo table: assets, placements and transforms, scene regions, berths,
snap slots, hit-testing, ship cargo and tweens."""

import math
import random
import struct
from collections import Counter

import pytest

from harbor_sim import components as C
from harbor_sim.agents import RandomAgent
from harbor_sim.engine import apply_events
from harbor_sim.events import ShipMoved
from harbor_sim.gui.animate import plan, pose_at, snap
from harbor_sim.gui.assets_index import ASSETS_DIR, SCALES, asset_file, best_scale
from harbor_sim.gui.geometry import Mount, Placement, Rect, box, direction, inverse, transform
from harbor_sim.gui.photo_assets import asset_requests
from harbor_sim.gui.photo_layout import (BANK_BAY, CONTAINER_BAY, HEADINGS, HOLD_SECTIONS, NOTCHES, SCENE, SEATINGS,
                                         SHIP_LENGTH, SHIP_SCALE, SURFACE_SIZES, SlotLayout, Surface, region_of, ship_pose)
from harbor_sim.gui.photo_scene import TableScene
from harbor_sim.interact.draft import Draft
from harbor_sim.interact.pieces import PIECE_KINDS, container, ship_token
from harbor_sim.interact.specs import BOUGHT, tray
from harbor_sim.movegen import SimplePricing, legal_moves
from harbor_sim.moves import Bid
from harbor_sim.state import Location, Side, setup_game
from harbor_sim.view import observe
from harbor_sim.zones import SUPPLY, Piece, ZoneId, ZoneKind, bank_bid, dock, island, lot, ship, zones_of

from .builders import W, delivering_game

LENGTH_MAX = "extended"
K = ZoneKind


def png_size(path) -> tuple[int, int]:
    with open(path, "rb") as f:
        header = f.read(24)
    assert header[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", header[16:24])


def turned_size(w: float, h: float, angle: int) -> tuple[float, float]:
    c, s = abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle)))
    return w * c + h * s, w * s + h * c


def test_every_asset_the_scene_draws_is_prepared():
    requests = asset_requests()
    assert len(requests) > 300
    for scale in SCALES:
        for asset, w, h, angle in requests:
            path = asset_file(ASSETS_DIR, scale, asset, w, h, angle)
            assert path.is_file(), f"missing {path.name} at scale {scale}: run gui/tools/prepare_assets.py"
            pw, ph = png_size(path)
            target_w, target_h = turned_size(max(1, round(w * scale)), max(1, round(h * scale)), angle)
            assert pw <= target_w + 3 and ph <= target_h + 3, (path.name, pw, ph, target_w, target_h)
            if angle % 90 == 0:  # fitted inside the box, touching it on one side
                assert pw >= target_w - 1 or ph >= target_h - 1, path.name
    for piece, kind in PIECE_KINDS.items():
        if kind.draggable:
            assert any(asset.startswith(kind.sprite) for asset, *_ in requests), piece
    for color in C.PLAYER_COLORS:
        assert {a for name, *_, a in requests if name == f"ship-{color.value}"} == set(HEADINGS)
        assert {a for name, *_, a in requests if name == f"board-{color.value}"} == {0, 90, 180, 270}
    for color in C.COLORS:  # cargo turns with every heading, across the hull
        assert {a for name, w, h, a in requests if name == f"container-{color.value}" and w < h * 3} >= set(HEADINGS)
    assert any(name == "aid-card" for name, *_ in requests)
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


def test_transform_and_inverse_round_trip_at_every_rotation():
    rng = random.Random(5)
    for rotation in sorted({0, 90, 180, 270, *HEADINGS}):
        for size in ((760, 465), (500, 653), (230, 56)):
            placement = Placement(rng.uniform(0, 1500), rng.uniform(0, 1000), rotation, rng.choice((0.45, 0.8, 1)))
            for _ in range(20):
                local = (rng.uniform(-0.5, 1.5), rng.uniform(-0.5, 1.5))
                back = inverse(placement, size, transform(placement, size, local))
                assert math.isclose(back[0], local[0], abs_tol=1e-9) and math.isclose(back[1], local[1], abs_tol=1e-9)
            # The local frame turns clockwise with the placement: local "right" points at the rotation.
            a, b = transform(placement, size, (0.5, 0.5)), transform(placement, size, (1.0, 0.5))
            assert math.isclose(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 360, rotation % 360, abs_tol=1e-6) \
                or rotation % 360 == 0 and math.isclose(b[1], a[1])
            assert (round(a[0], 6), round(a[1], 6)) == (round(placement.x, 6), round(placement.y, 6))


def test_seatings_face_the_centre_without_overlaps():
    for players, seating in SEATINGS.items():
        assert len(seating.seats) == players and seating.seats[0].rotation == 0
        for focus in range(players):
            scene = TableScene(players, focus)
            assert scene.boards[focus].placement == seating.seats[0]
            scales = {seat: mount.placement.scale for seat, mount in scene.boards.items()}
            assert max(scales, key=scales.get) == focus
            width, height = scene.size
            centre = ((seating.container_island.x + seating.offshore.x) / 2, seating.offshore.y)
            outlines = [m.outline().bbox for m in (*scene.boards.values(), *scene.islands.values())] + [scene.card]
            for k, a in enumerate(outlines):
                assert 0 <= a.x0 and a.x1 <= width and 0 <= a.y0 and a.y1 <= height
                assert all(a.x1 <= b.x0 or b.x1 <= a.x0 or a.y1 <= b.y0 or b.y1 <= a.y0 for b in outlines[k + 1:])
            for mount in scene.boards.values():
                # The dock edge (local top) faces the islands.
                edge = mount.point(mount.w / 2, 0)
                back = mount.point(mount.w / 2, mount.h)
                assert math.dist(edge, centre) < math.dist(back, centre)
            card, board = scene.card, scene.boards[focus].outline().bbox
            assert card.y0 >= board.y1 and math.isclose(card.center[0], board.center[0])


def apart(a: Rect, b: Rect) -> bool:
    return a.x1 <= b.x0 or b.x1 <= a.x0 or a.y1 <= b.y0 or b.y1 <= a.y0


# Canvas sizes of the maximised window: 1920x1080 at 100% and 150% display scaling, and 1366x768.
WINDOWS = {(1900, 1000): {3: 0.875, 4: 0.875, 5: 0.7}, (1900, 960): {3: 0.8, 4: 0.8, 5: 0.7},
           (1346, 688): {3: 0.6, 4: 0.6, 5: 0.5}}


def test_tables_fit_the_windows_with_the_move_panel_right_of_the_human_board():
    for (width, height), scales in WINDOWS.items():
        for players, scale in scales.items():
            table_w, table_h = SEATINGS[players].size
            assert best_scale(min(width / table_w, height / table_h)) == scale
    for players in C.SUPPORTED_PLAYER_COUNTS:
        for state in sampled_states(players, seed=20 + players, every=12):
            for focus in range(players):
                scene = TableScene(players, focus)
                view = observe(state, focus)
                width, height = scene.size
                panel, side, board = scene.panel, scene.side, scene.boards[focus].outline().bbox
                assert panel.x0 >= board.x1 and panel.y0 <= board.y1 and side.x1 <= board.x0
                assert panel.w >= 320 and panel.h >= 380 and side.w >= 240 and side.h >= 380
                taken = [m.outline().bbox for m in (*scene.boards.values(), *scene.islands.values())]
                taken += [scene.card, *(quad.bbox for zone, quad, _ in scene.zone_rects(view.state)
                                           if zone != dock(Location.OCEAN))]  # the ocean is the whole table
                taken += [sprite.quad.bbox for sprite in scene.layout(view.state, sealed_bidders=view.sealed_bidders)]
                for rect in (panel, side):
                    assert 0 <= rect.x0 and rect.x1 <= width and 0 <= rect.y0 and rect.y1 <= height
                    assert all(apart(rect, other) for other in taken), (players, focus, rect)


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
                quads = {zone: quad for zone, quad, _ in scene.zone_rects(view.state)}
                for zone in Draft(view).drop_zones():
                    kinds.add(zone.kind)
                    assert region_of(zone, view.state) is not None, zone
                    assert zone in quads, zone
                    box_ = quads[zone].bbox
                    assert box_.w > 0 and box_.h > 0
    assert kinds >= set(ZoneKind) - {ZoneKind.DELIVERY_BID}


def test_layouts_draw_only_prepared_assets_inside_the_table():
    requests = asset_requests()
    for players in C.SUPPORTED_PLAYER_COUNTS:
        for state in sampled_states(players, seed=10 + players, every=5):
            for focus in (0, players - 1):
                view = observe(state, focus)
                scene = TableScene(players, focus)
                width, height = scene.size
                for sprite in scene.layout(view.state, sealed_bidders=view.sealed_bidders):
                    if sprite.asset:
                        assert sprite.image_key in requests, sprite
                    assert 0 <= sprite.x <= width and 0 <= sprite.y <= height, sprite


def inside(point, quad, slack=0.75):
    """The point is in the quad, allowing `slack` table units for rounding."""
    if quad.contains(*point):
        return True
    cx, cy = quad.center
    d = math.dist(point, (cx, cy))
    pulled = (point[0] + (cx - point[0]) * slack / d, point[1] + (cy - point[1]) * slack / d) if d else point
    return quad.contains(*pulled)


def test_slot_layouts_keep_pieces_inside_the_rect():
    rect = Rect(10, 20, 110, 80)
    quad = box(*rect.center, rect.w, rect.h)
    for layout in (SlotLayout(), SlotLayout(cols=2), SlotLayout(cols=3), SlotLayout(cols=1, fixed=4)):
        for n in range(1, 60 if not layout.fixed else 5):
            for size in ((20, 10), (46, 22), (5, 5)):
                points = layout.place(n, size, rect)
                assert len(points) == n
                # A printed track's cells may be smaller than the piece; then only its centre is in the cell.
                cell = (rect.w, rect.h / layout.fixed) if layout.fixed else (rect.w, rect.h)
                fits = size[0] <= cell[0] and size[1] <= cell[1]
                for x, y in points:
                    assert inside((x, y), quad)
                    if fits:
                        assert all(inside(p, quad) for p in box(x, y, *size).points)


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


def test_snap_positions_stay_inside_their_rotated_regions_at_maximum_counts():
    for players in C.SUPPORTED_PLAYER_COUNTS:
        state = maxed_state(players)
        for focus in range(players):
            scene = TableScene(players, focus)
            quads = {zone: quad for zone, quad, _ in scene.zone_rects(state)}
            pieces = [s for s in scene.layout(state) if s.token is not None and s.zone in quads]
            assert sum(s.token.piece is Piece.CONTAINER and s.zone.kind is ZoneKind.ISLAND for s in pieces) == (
                players * 5 * C.CONTAINERS_PER_COLOR[LENGTH_MAX][players])
            for sprite in pieces:
                if sprite.zone.kind is K.DOCK or sprite.token.piece is Piece.AUCTION_TOKEN:
                    continue  # ships lie at berths, partly outside the drop area; tokens rest by the Bank
                quad = quads[sprite.zone]
                assert inside((sprite.x, sprite.y), quad), (sprite.zone, sprite.token)
                region = quad.bbox
                fits = min(sprite.w, sprite.h) <= min(region.w, region.h) and max(sprite.w, sprite.h) <= max(
                    region.w, region.h)
                if fits:
                    assert all(inside(p, quad) for p in sprite.quad.points), (sprite.zone, sprite.token)


def all_trays(players: int, focus: int):
    return [tray(focus, key) for key in (Side.FACTORY, Side.HARBOR, BOUGHT, None)] + [
        bank_bid(p, side) for p in range(players) for side in (Side.FACTORY, Side.HARBOR)]


def ship_centres(scene: TableScene, state):
    return {seat: (pose.placement.x, pose.placement.y) for seat, pose in scene.ship_poses(state).items()}


def test_every_zone_tray_and_berth_hit_tests_to_itself():
    for players in C.SUPPORTED_PLAYER_COUNTS:
        states = list(sampled_states(players, seed=20 + players, every=25))
        for focus in range(players):
            scene = TableScene(players, focus)
            for state in states:
                trays = all_trays(players, focus)
                placed = scene.zone_rects(state, trays)
                for zone, quad, layer in placed:
                    if zone.kind is K.DOCK and zone.key is Location.OCEAN:
                        continue  # the whole table; probed at its berths below
                    hit = scene.zone_at(*quad.center, state, trays)
                    if hit != zone:
                        # Everyone's Bank bid trays share one place; a ship lying on a dock is above it.
                        hit_quad = next(q for z, q, _ in placed if z == hit)
                        assert (hit.kind, hit.key) == (zone.kind, zone.key) and hit_quad == quad \
                            or zone.kind is K.DOCK and hit.kind is K.SHIP, (players, focus, zone, hit)
                    assert zone in scene.zones_at(*quad.center, state, trays)
                assert scene.zone_at(-50, -50, state) is None
            # Every berth of every dock: an empty one hit-tests to its dock.
            empty = setup_game(players, seed=0)
            for p in empty.players:
                p.ship.location = Location.CONTAINER_ISLAND
            for zone in [dock(Location.HARBOR, p) for p in range(players)] + [
                    dock(Location.BANK), dock(Location.OCEAN), dock(Location.CONTAINER_ISLAND)]:
                region = region_of(zone, empty)
                mount = scene.mount(region.surface, zone.owner)
                for berth in scene.berths(zone, region):
                    pose = ship_pose(mount, berth).placement
                    hits = [z for z in scene.zones_at(pose.x, pose.y, empty) if z.kind is not K.SHIP]
                    if zone.key is Location.CONTAINER_ISLAND:
                        continue  # every ship lies there in this state; checked in the next state
                    assert hits[0] == zone, (players, focus, zone, berth, hits)
            for p in empty.players:
                p.ship.location = Location.OCEAN
            for berth in scene.berths(dock(Location.CONTAINER_ISLAND), region_of(dock(Location.CONTAINER_ISLAND), empty)):
                pose = ship_pose(scene.islands[Surface.CONTAINER_ISLAND], berth).placement
                assert scene.zones_at(pose.x, pose.y, empty)[0] == dock(Location.CONTAINER_ISLAND)
            for owner in range(players):
                for zone in (lot(Side.FACTORY, owner, 1), lot(Side.HARBOR, owner, 6), island(owner)):
                    assert scene.zone_at(*scene.quad_of(zone, empty).center, empty) == zone


def test_docked_ships_lie_nose_in():
    for players in C.SUPPORTED_PLAYER_COUNTS:
        for focus in range(players):
            scene = TableScene(players, focus)
            state = setup_game(players, seed=0)
            for owner, mount in scene.boards.items():
                region = region_of(dock(Location.HARBOR, owner), state)
                inward = direction(mount.rotation + 90)  # the board's local "down", into the board
                for berth, notch in zip(region.berths, NOTCHES):
                    pose = ship_pose(mount, berth)
                    nose = _nose(pose.placement)
                    stern = _nose(pose.placement, -1)
                    assert mount.quad(mount.units(notch)).contains(*nose), (players, owner, berth)
                    assert not mount.outline().contains(*stern)
                    d = direction(pose.placement.rotation)
                    assert d[0] * inward[0] + d[1] * inward[1] > 0.999
                    assert _approach_is_behind(pose)
            for surface, bay, zone in ((Surface.CONTAINER_ISLAND, CONTAINER_BAY, dock(Location.CONTAINER_ISLAND)),
                                       (Surface.OFFSHORE, BANK_BAY, dock(Location.BANK))):
                mount = scene.islands[surface]
                berths = region_of(zone, state).berths
                assert len(berths) == max(C.SUPPORTED_PLAYER_COUNTS)
                bay_quad = mount.quad(mount.units(bay))
                first = ship_pose(mount, berths[0]).placement
                # The first ship lies in the bay, bow to its closed end; the rest moor beside it.
                assert all(bay_quad.contains(*p) for p in box(first.x, first.y, SHIP_LENGTH - 2, 20, first.rotation).points)
                for k, berth in enumerate(berths):
                    pose = ship_pose(mount, berth)
                    assert pose.placement.rotation == 270 and _approach_is_behind(pose)
                    nose = _nose(pose.placement)
                    assert math.isclose(nose[1], _nose(first)[1]) and (k == 0 or not mount.outline().contains(*nose))
            # Ocean berths: every seat has one, apart from the others and inside the table.
            ocean = [ship_pose(scene.table, b).placement for b in scene.ocean]
            assert len(ocean) == players
            for k, a in enumerate(ocean):
                assert 0 < a.x < scene.size[0] and 0 < a.y < scene.size[1]
                assert all(math.dist((a.x, a.y), (b.x, b.y)) > 60 for b in ocean[k + 1:])


def _nose(placement, sign=1):
    d = direction(placement.rotation)
    return placement.x + sign * d[0] * SHIP_LENGTH / 2, placement.y + sign * d[1] * SHIP_LENGTH / 2


def _approach_is_behind(pose) -> bool:
    d = direction(pose.placement.rotation)
    back = (pose.approach[0] - pose.placement.x, pose.approach[1] - pose.placement.y)
    return back[0] * d[0] + back[1] * d[1] < -SHIP_LENGTH * 0.5


def test_cargo_sits_one_container_per_hold_section_at_every_heading():
    state = setup_game(5, seed=0)
    for p in state.players:
        p.ship.cargo = Counter({W: 2, C.COLORS[1]: 1, C.COLORS[2]: 2})
    scene = TableScene(5, 0)
    region = SCENE[(K.SHIP, None)]
    for p in state.players:
        for heading in HEADINGS:
            mount = Mount(Placement(700, 500, heading, SHIP_SCALE), SURFACE_SIZES[Surface.SHIP])
            rect = mount.units(region.rect)
            items = [(ship(p.index), container(c)) for c in C.COLORS for _ in range(p.ship.cargo[c])]
            sprites = scene._place(state, region, mount, rect, items)
            assert len(sprites) == C.SHIP_CAPACITY
            for k, sprite in enumerate(sprites):
                section = mount.quad(HOLD_SECTIONS[k].on(rect))
                assert all(inside(point, section, slack=0.3) for point in sprite.quad.points), (heading, k)
                assert sprite.angle == (heading + 90) % 360 and sprite.carrier == ship_token(p.index)
                # Across the hull: the container's long side runs across the ship.
                assert sprite.w > sprite.h
            sections = [HOLD_SECTIONS[k].on(rect) for k in range(C.SHIP_CAPACITY)]
            assert all(a.x1 <= b.x0 for a, b in zip(sections, sections[1:]))  # stern first, never shared


def test_ship_route_turns_glides_and_slides_in_nose_first():
    for players in C.SUPPORTED_PLAYER_COUNTS:
        state = setup_game(players, seed=3)
        state.players[0].ship.cargo = Counter({W: 3})
        scene = TableScene(players, 0)
        before = scene.layout(state)
        after_state = state.clone()
        after_state.players[0].ship.location = Location.HARBOR
        after_state.players[0].ship.harbor_owner = 1
        after = scene.layout(after_state)
        tweens = plan([ShipMoved(0, dock(Location.OCEAN), dock(Location.HARBOR, 1))], before, after)
        ship_tween = next(t for t in tweens if after[t.sprite].token == ship_token(0))
        riders = [t for t in tweens if t is not ship_tween]
        assert len(riders) == 3
        new = after[ship_tween.sprite]
        assert ship_tween.route[-1][:2] == (new.x, new.y) and ship_tween.route[-2][:2] == new.approach
        # The last leg is a straight slide along the berth heading, nose first.
        last, end = ship_tween.route[-2], ship_tween.route[-1]
        assert last.heading == end.heading == new.angle
        for t in (0.0, 0.2, 0.5, 0.8, 1.0):
            x, y, angle = ship_tween.at(t)
            assert angle in HEADINGS
            mount = Mount(Placement(x, y, angle, SHIP_SCALE), SURFACE_SIZES[Surface.SHIP])
            rect = mount.units(Rect(0, 0, 1, 1))
            for k, rider in enumerate(riders):
                rx, ry, rangle = rider.at(t)
                sprite = after[rider.sprite]
                section = mount.quad(HOLD_SECTIONS[k].on(rect))
                assert rangle == (angle + 90) % 360
                assert all(inside(p, section, slack=0.5) for p in box(rx, ry, sprite.w, sprite.h, rangle).points)
        assert ship_tween.at(1.0)[:2] == pytest.approx((new.x, new.y))
        assert snap(pose_at(ship_tween.route, 0).heading) == before[[s.token for s in before].index(ship_token(0))].angle


def test_scene_rows_are_one_per_location():
    keys = list(SCENE)
    assert len(keys) == len(set(keys))
    for (kind, _), region in SCENE.items():
        assert isinstance(kind, ZoneKind) and region.rect.w > 0 and region.rect.h > 0
        if kind is K.DOCK and _ is not Location.OCEAN:
            assert region.berths


def test_layout_shows_no_hidden_information():
    s = delivering_game()
    apply_events(s, Bid(7))       # player 1 seals a bid; player 2 looks at the table
    view = observe(s, 2)
    sprites = TableScene(3, 2).layout(view.state, sealed_bidders=view.sealed_bidders)
    assert not any(sprite.text.startswith("bid $") for sprite in sprites)
    assert any(sprite.asset == "bid-marker" and sprite.zone.owner == 1 for sprite in sprites)
    assert not any(sprite.asset and "card" in sprite.asset and sprite.asset != "aid-card" for sprite in sprites)
    after_reveal = observe(s, 1)
    own = TableScene(3, 1).layout(after_reveal.state, sealed_bidders=after_reveal.sealed_bidders)
    assert any(sprite.text == "bid $7" for sprite in own)


def test_unused_auction_tokens_rest_by_the_bank_and_can_be_dragged():
    for players in C.SUPPORTED_PLAYER_COUNTS:
        state = setup_game(players, seed=0)
        scene = TableScene(players, 0)
        tokens = [s for s in scene.layout(state) if s.token is not None and s.token.piece is Piece.AUCTION_TOKEN]
        assert len(tokens) == state.bank.auction_tokens and all(s.zone == SUPPLY for s in tokens)
        bank = scene.islands[Surface.OFFSHORE].outline().bbox
        for sprite in tokens:
            assert bank.x1 < sprite.x < bank.x1 + 300 and bank.y0 <= sprite.y <= bank.y1
        for lot_index in range(C.BANK_LOT_COUNT):
            for zone in (ZoneKind.BANK_LOT, ZoneKind.BANK_CASH):
                target = ZoneId(zone, None, lot_index)
                assert scene.zone_at(*scene.quad_of(target, state).center, state) == target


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
                assert tween.at(1.0)[:2] == pytest.approx(tween.end, abs=1e-6)
                moved[drawn[tween.sprite].token.piece] += 1
            else:
                assert tween.ghost.asset == "bill-01"
                moved["cash"] += 1
        made_by_hand = {(getattr(e, "src", SUPPLY), e.dst) for e in events if hasattr(e, "dst")}
        assert not [t for t in plan(events, before, drawn, skip=made_by_hand) if t.sprite is not None]
    assert moved[Piece.CONTAINER] and moved[Piece.SHIP] and moved["cash"]


def test_every_zone_kind_of_a_state_is_placed_for_every_seat():
    for players in C.SUPPORTED_PLAYER_COUNTS:
        state = maxed_state(players)
        for focus in range(players):
            scene = TableScene(players, focus)
            placed = {zone for zone, _, _ in scene.zone_rects(state, all_trays(players, focus))}
            assert set(zones_of(state)) <= placed
