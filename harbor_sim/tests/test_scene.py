"""The photo table, which five players use: every place answers a click, and nothing hidden is drawn."""

from harbor_sim import components as C
from harbor_sim.agents import RandomAgent
from harbor_sim.engine import apply_events
from harbor_sim.gui.photo_layout import Surface, region_of, ship_pose
from harbor_sim.gui.photo_scene import TableScene
from harbor_sim.interact.specs import tray
from harbor_sim.movegen import SimplePricing, legal_moves
from harbor_sim.moves import Bid
from harbor_sim.state import Location, Side, setup_game
from harbor_sim.view import observe
from harbor_sim.zones import ZoneKind, bank_bid, dock, island, lot

from .builders import delivering_game

K = ZoneKind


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


def all_trays(players: int, focus: int):
    return [tray(focus, key) for key in (Side.FACTORY, Side.HARBOR, None)] + [
        bank_bid(p, side) for p in range(players) for side in (Side.FACTORY, Side.HARBOR)]


def test_every_zone_tray_and_berth_hit_tests_to_itself():
    for players in C.SUPPORTED_PLAYER_COUNTS:
        states = list(sampled_states(players, seed=20 + players, every=60))
        for focus in range(players):
            scene = TableScene(players, focus)
            for state in states:
                trays = all_trays(players, focus)
                placed = scene.zone_rects(state, trays)
                for zone, quad, layer in placed:
                    if zone.kind is K.DOCK and zone.key is Location.OCEAN:
                        continue  # the whole table, probed at its berths below
                    hit = scene.zone_at(*quad.center, state, trays)
                    if hit != zone:
                        # Everyone's Bank bid trays share one place. A ship lying on a dock is above it.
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
                        continue  # every ship lies there in this state, checked in the next state
                    assert hits[0] == zone, (players, focus, zone, berth, hits)
            for p in empty.players:
                p.ship.location = Location.OCEAN
            for berth in scene.berths(dock(Location.CONTAINER_ISLAND), region_of(dock(Location.CONTAINER_ISLAND), empty)):
                pose = ship_pose(scene.islands[Surface.CONTAINER_ISLAND], berth).placement
                assert scene.zones_at(pose.x, pose.y, empty)[0] == dock(Location.CONTAINER_ISLAND)
            for owner in range(players):
                for zone in (lot(Side.FACTORY, owner, 1), lot(Side.HARBOR, owner, 6), island(owner)):
                    assert scene.zone_at(*scene.quad_of(zone, empty).center, empty) == zone


def test_layout_shows_no_hidden_information():
    s = delivering_game()
    apply_events(s, Bid(7))       # player 1 seals a bid, player 2 looks at the table
    view = observe(s, 2)
    sprites = TableScene(3, 2).layout(view.state, sealed_bidders=view.sealed_bidders)
    assert not any(sprite.text.startswith("bid $") for sprite in sprites)
    assert any(sprite.asset == "bid-marker" and sprite.zone.owner == 1 for sprite in sprites)
    assert not any(sprite.asset and "card" in sprite.asset and sprite.asset != "aid-card" for sprite in sprites)
    after_reveal = observe(s, 1)
    own = TableScene(3, 1).layout(after_reveal.state, sealed_bidders=after_reveal.sealed_bidders)
    assert any(sprite.text == "bid $7" for sprite in own)
