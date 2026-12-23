"""The harbor's little scenes: each company's own, those of the Bank and Container Island, and those on the water.

Whoever appears comes out of a door, the water or the edge of the table, does one thing and leaves again. Each scene
is a function from a board and dice to its actors (stage.py), and a row of `SCENES`. Pictures are in art/frames.py
and art/cast.py."""

from __future__ import annotations

import random
from typing import Callable, NamedTuple, Optional

from ..components import PLAYER_COLORS, PlayerColor
from .geometry import Point
from .stage import LANE, PICTURES, STILL, Actor, Beat, Board, carried, height, path, role, ticks
from .tools.pixel.art import board_layout as bl
from .tools.pixel.art import container_island as ci
from .tools.pixel.art import landmarks as lm
from .tools.pixel.art import offshore_bank as ob
from .tools.pixel.art import table as at
from .tools.pixel.art.buildings import DRIVE
from .tools.pixel.art.frames import GARAGE_DARK, LEVIATHAN

WALK, RUN, FLY = 1, 1.6, 3                   # pixels a tick
LOADED, DRIVING = 1.8, 2
WAREHOUSE_DRIVE = 18                         # the row of a warehouse cell its drive is on
EMPTY_BERTH = bl.SHIP_X[1]                   # with four players or fewer no ship ever comes here (ArtScene.berth_index)
STOP = 12                                    # ticks a truck stands at a door
MARK_LIES, MOPPING = 18, 50                  # ticks the gull's mark lies on the deck, and those the mop needs
SEA_MONSTER_SPEED = 2
DARK, LIGHT = ("dusk", "night", "dawn"), ("dawn", "day", "dusk")      # the hours some scenes keep to
Way = tuple[Beat, ...]


def from_warehouse(b: Board, picture: str, x: float, speed: float = WALK) -> tuple[Way, Way]:
    """Someone's way out of the first warehouse's door and along the quay to x, and their way back."""
    y = b.g.W_CELLS[0][0] + 19 - height(picture)                               # along its drive
    door, way = (b.spot(178, y), b.spot(171, y)), (b.spot(171, y), b.deck(171, picture), b.deck(x, picture))
    wall = "right", b.ox + bl.W_TRACK[0] + 1
    return ((*path(picture, door, speed, cut=wall), *path(picture, way, speed)),
            (*path(picture, way[::-1], speed), *path(picture, door[::-1], speed, cut=wall)))


def from_stall(b: Board, picture: str, x: float) -> tuple[Way, Way]:
    """Someone's way out from behind the stall at the left corner and along the quay to x, and their way back."""
    if b.g.flip:                                                               # on a pier: up from behind its roof
        way, stall = (b.left(7, 0), b.deck(7, picture)), ("below", b.oy + b.g.AL - 4)
    else:
        way, stall = (b.deck(11, picture), b.deck(19, picture)), ("left", b.ox + 17)
    on = way[-1], b.deck(x, picture)
    return ((*path(picture, way, WALK, cut=stall), *path(picture, on, WALK)),
            (*path(picture, on[::-1], WALK), *path(picture, way[::-1], WALK, cut=stall)))


def from_tower(b: Board, picture: str, x: float) -> tuple[Way, Way]:
    """Someone's way down the ladder of the watch tower and along the quay to x, and their way back."""
    cabin = "above", b.oy + b.g.AL - 7
    ladder = b.left(9, -15), b.left(9, -1), b.left(16, -1), b.deck(16, picture)
    on = ladder[-1], b.deck(x, picture)
    return ((*path(picture, ladder, WALK, cut=cabin), *path(picture, on, WALK)),
            (*path(picture, on[::-1], WALK), *path(picture, ladder[::-1], WALK, cut=cabin)))


def truck(board: Board, rng: random.Random) -> tuple[Actor, ...]:
    """Out of one garage, past a factory and a warehouse, and down the other garage."""
    g, up = board.g, 1 if board.g.flip else -1
    length = len(PICTURES["truck_n"][0][0])
    out = g.LANES[1] if up < 0 else g.LANES[0] - length                       # wholly inside the garage
    cut = ("below", board.oy + g.LANES[1] - GARAGE_DARK) if up < 0 else ("above", board.oy + g.LANES[0] + GARAGE_DARK)
    mid = (g.ROAD[0] + g.ROAD[1] - length) // 2
    cell = g.F_CELLS[rng.randrange(board.factories)], g.W_CELLS[rng.randrange(max(1, board.warehouses))]
    stops = [y0 + drive - length // 2 for (y0, _), drive in zip(cell, (DRIVE + 1, WAREHOUSE_DRIVE))]
    lanes, east = [bl.LANE_L[0], bl.LANE_R[0]], rng.random() < 0.5
    if not east:
        lanes.reverse(), stops.reverse()

    def lane(x: int, *ys: int) -> list[Beat]:
        beats = []
        for a, b in zip(ys, ys[1:]):
            north = b < a
            beats += path("truck_n" if north else "truck_s", (board.spot(x + 3 * north, a), board.spot(x + 3 * north, b)), DRIVING, cut=cut)
        return beats

    def standing(beats: list[Beat]) -> list[Beat]:
        last = beats[-1]
        return [*beats, Beat(STOP, last.picture, last.end)]
    wide = len(PICTURES["truck_e"][0][0][0])
    x0, x1 = (lanes[0], lanes[1] + 7 - wide) if east else (lanes[0] + 7 - wide, lanes[1])
    y = g.ROAD[0] + (5 if east else 0)
    return (Actor((*standing(lane(lanes[0], out, stops[0])), *lane(lanes[0], stops[0], mid),
                   *path("truck_e", (board.spot(x0, y), board.spot(x1, y)), DRIVING),
                   *standing(lane(lanes[1], mid, stops[1])), *lane(lanes[1], stops[1], out)), under=True),)


def gull(_, rng: random.Random) -> tuple[Actor, ...]:
    """Across the strait from one side of the table to the other."""
    y, west = LANE + rng.randrange(-2, 4), rng.random() < 0.5
    ends = ((-11, y), (640, y))
    return (Actor(path("gull_fly", ends[::-1] if west else ends, FLY)),)


def sea_monster(*_) -> tuple[Actor, ...]:
    w, h = LEVIATHAN
    y = (at.ROW_H + at.BOTTOM - h) // 2
    return (Actor(path("sea_monster", ((-w, y), (640, y)), SEA_MONSTER_SPEED, pace=5), under=True),)


def fish_thief(b: Board, _) -> tuple[Actor, ...]:
    """A gull sits on the stall, steals a fish and leaves its mark on the deck. Someone comes out to mop it up."""
    _, x, dy = lm.PERCHES[0]
    roof, box, away = b.left(x - 3, dy - 5), b.left(16, -6), b.apron(20, -9)
    mark, lane = b.apron(26, 3), b.to_lane(6)
    comes = path("gull_fly", (b.offstage(), *lane[::-1], roof), FLY)
    steals = (Beat(28, "gull_perch", roof, pace=14), *path("gull_fly", (roof, box), 1.5), Beat(14, "gull_perch", box, pace=3),
              *path("gull_fish", (box, away), FLY))
    drops = ticks(comes, steals)
    thief = (*comes, *steals, *path("gull_fish", (away, *lane, b.offstage()), FLY))
    falling = Beat(7, "drop", (away[0] + 3, away[1] + 6), (mark[0] + 2, mark[1]))
    out, back = from_stall(b, "person_walk", 20)
    came = drops + MARK_LIES + ticks(out)
    cleaner = (Beat(drops + MARK_LIES), *out, Beat(MOPPING, "person_mop", out[-1].end, pace=5), *back)
    return (Actor((Beat(drops), falling, Beat(came + MOPPING // 2 - drops - falling.ticks, "splat:0", mark),
                   Beat(MOPPING // 2 - 4, "splat:1", mark))),
            Actor(cleaner), Actor(thief))


def duck_walk(b: Board, _) -> tuple[Actor, ...]:
    """A rubber duck looks out of the crate by the stall, waddles along the quay and climbs back in."""
    box = b.prop("duck_box", -4)
    looks = tuple(Beat(ticks, f"duck_box:{frame}", box) for frame, ticks in ((0, 6), (1, 12), (0, 8), (1, 8), (2, 16), (3, 14)))
    down, far = b.apron(b.prop("duck_box")[0] - b.ox + 5, 0), b.apron(54, 0)
    walk = (*path("duck_walk", (down, far), 0.7, pace=3), Beat(18, "duck_walk:0", far), *path("duck_walk", (far, down), 0.7, pace=3))
    gone = ticks(walk)
    return (Actor((*looks, Beat(gone, "duck_box:0", box), Beat(14, "duck_box:2", box), Beat(6, "duck_box:1", box))),
            Actor((Beat(ticks(looks)), *walk)))


def octopus(b: Board, _) -> tuple[Actor, ...]:
    """Someone comes to look at the octopus on its plinth, which keeps still, and waves behind their back."""
    place, stand = b.prop("octopus", -1), b.apron(178)
    out, back = from_warehouse(b, "person_walk", stand[0] - b.ox)
    came = ticks(out)
    waves = ((0, came + 30), (1, 3), (0, 9), (1, 3), (0, 12), *((2, 5), (3, 5)) * 7, (0, 10), (1, 3), (0, 8))
    return (Actor(tuple(Beat(ticks, f"octo_wave:{frame}", place) for frame, ticks in waves)),
            Actor((*out, Beat(48, "person_stand", stand), *back)))


def parcels(b: Board, _) -> tuple[Actor, ...]:
    """The belt takes the parcels on it into the lift, and a clerk from the warehouse puts on two more."""
    out, back = from_warehouse(b, "person_walk", 173)
    since, run = ticks(out), 64
    lift, speed = ("right", b.ox + 193), 0.25
    _, first, dy, *_ = lm.PROPS["SAINT KRILL"]["parcels"]
    actors = [Actor((Beat(since), Beat(run, "belt_pink", b.right(179, 3), pace=3)))]
    for x in (first, first + 6):                                               # those on it leave
        actors.append(Actor((Beat(since, "parcel", b.right(x, dy)), *path("parcel", (b.right(x, dy), b.right(193, dy)), speed, cut=lift))))
    for x in (first + 6, first):                                               # and two more take their places
        ride = path("parcel", (b.right(177, dy), b.right(x, dy)), speed)
        actors.append(Actor((Beat(since + run - ride[0].ticks), *ride, Beat(since, "parcel", b.right(x, dy)))))
    return (*actors, Actor((*out, Beat(run, "person_stand", out[-1].end), *back)))


def net(b: Board, rng: random.Random) -> tuple[Actor, ...]:
    """A fisher comes to mend the net that dries on the rack."""
    out, back = from_warehouse(b, "fisher_walk", 175)
    return (role(out, Beat(rng.randrange(70, 110), "fisher_mend", b.deck(175, "fisher_mend"), pace=6), back),)


def boot(b: Board, rng: random.Random) -> tuple[Actor, ...]:
    """Someone fishes from the end of the quay, pulls hard and lands a boot."""
    spot = b.deck(1, "angler_wait")
    out, back = from_stall(b, "fisher_walk", 9)
    return (role(out, Beat(rng.randrange(50, 80), "angler_wait", spot, west=True), Beat(36, "angler_pull", spot, pace=5, west=True),
                 Beat(34, "angler_boot", spot, west=True), Beat(24, "angler_shrug", b.deck(9, "angler_shrug")), back),)


def barrel(b: Board, _) -> tuple[Actor, ...]:
    """A barrel rolls off along the quay. The clerk runs after it and pushes it home."""
    home, low = b.prop("barrel"), b.apron(199, 3)
    far = b.apron(104, 3)
    away, slow = path("barrel_roll", (home, low, far), 1.5, pace=3), path("barrel_roll", (far, b.apron(96, 3)), 0.5, pace=6)
    out, _ = from_warehouse(b, "crab_walk", 171, RUN)
    chase = path("crab_walk", (b.deck(171, "crab_walk"), b.deck(84, "crab_walk")), RUN, pace=3)
    late = max(24, ticks(away, slow) - ticks(out, chase))
    wait = late + ticks(out, chase) - ticks(away, slow) + 10
    home_way = path("barrel_roll", (b.apron(96, 3), low, home), 0.9, pace=4)
    push = path("crab_push", (b.deck(84, "crab_push"), b.deck(187, "crab_push")), 0.9)
    _, back = from_warehouse(b, "crab_walk", 187)
    return (role(away, slow, Beat(wait, "barrel_roll:0", b.apron(96, 3)), home_way, Beat(ticks(back), "barrel_roll:0", home)),
            role(Beat(late), out, chase, Beat(10, "crab_walk:0", chase[-1].end), push, back))


def lid(b: Board, rng: random.Random) -> tuple[Actor, ...]:
    """Something looks out of a crate. The clerk shuts the lid, it opens again, so the clerk sits down on it."""
    box = b.prop("crate", len(lm.CRATE) - height("crate_open"))
    by, away = b.deck(172, "crab_walk"), b.deck(156, "crab_walk")
    out, back = from_warehouse(b, "crab_walk", 172, WALK)
    seat = box[0] - 2, b.prop("crate")[1] - height("crab_sit") + 1
    opens = (Beat(10, "crate_open:1", box), Beat(8, "crate_open:0", box), Beat(8, "crate_open:1", box))
    look = 24
    shut = path("crab_walk", (by, away), WALK)
    peeks = Beat(ticks(out) + look, "crate_open:2", box)
    sits = rng.randrange(36, 60)
    again = ticks(shut) + 14 + ticks(shut)
    return (role(opens, peeks, Beat(16 + ticks(shut) - 6, "crate_open:0", box), Beat(6, "crate_open:1", box),
                 Beat(again - ticks(shut) + 10, "crate_open:2", box), Beat(16 + 8, "crate_open:0", box),
                 *(Beat(sits // 6, f"crate_open:{k % 2}", box) for k in range(4)), Beat(sits + ticks(back), "crate_open:0", box)),
            role(Beat(ticks(opens) + look), out, Beat(16, "crab_push", by), shut, Beat(14, "crab_walk:0", away),
                 path("crab_walk", (away, by), RUN), Beat(16, "crab_push", by), path("crab_walk", (by, seat), RUN),
                 Beat(sits + 4 * (sits // 6), "crab_sit", seat), path("crab_walk", (seat, by), RUN), back))


def windows(b: Board, rng: random.Random) -> tuple[Actor, ...]:
    """A cradle comes down the glass tower, somebody wipes two floors, and it goes up again."""
    roof = "above", b.oy + b.g.AL - 13
    top, high, low = b.left(9, -23), b.left(9, -16), b.left(9, -10)
    return (role(path("cradle:0", (top, high), 0.3, cut=roof), Beat(rng.randrange(35, 55), "cradle", high, pace=6, cut=roof),
                 path("cradle:0", (high, low), 0.3, cut=roof), Beat(rng.randrange(40, 60), "cradle", low, pace=6, cut=roof),
                 path("cradle:0", (low, top), 0.35, cut=roof)),)


def limousine(b: Board, _) -> tuple[Actor, ...]:
    """A black car comes up the side lane, a suit walks to the tower, and the car backs away again."""
    g, long = b.g, height("limo_n")
    car = "limo_s" if g.flip else "limo_n"
    x = bl.LANE_L[0] + 1
    if g.flip:
        out, stop, garage = g.LANES[0] - long, g.APRON[0] - long, ("above", b.oy + g.LANES[0] + GARAGE_DARK)
        front, tower = ("above", b.oy + g.APRON[0]), ("left", b.ox + 21)
    else:
        out, stop, garage = g.LANES[1], g.APRON[1], ("below", b.oy + g.LANES[1] - GARAGE_DARK)
        front, tower = ("below", b.oy + g.APRON[1]), ("left", b.ox + 14)
    comes = path(car, (b.spot(x, out), b.spot(x, stop)), DRIVING, cut=garage)
    goes = path(car, (b.spot(x, stop), b.spot(x, out)), DRIVING, cut=garage)
    kerb, step = b.spot(x, stop + (6 if g.flip else 0)), b.deck(x - 1, "suit_walk")
    door = b.deck(4, "suit_walk")
    walks = (*path("suit_walk", (kerb, step), 0.6, cut=front), *path("suit_walk", (step, door), WALK, cut=tower))
    return (role(comes, Beat(20 + ticks(walks), f"{car}:0", b.spot(x, stop)), goes, under=True), role(Beat(ticks(comes) + 12), walks))


def deal(b: Board, rng: random.Random) -> tuple[Actor, ...]:
    """A suit walks to the edge of the quay, an arm of the kraken comes up, and they shake hands on something."""
    x = EMPTY_BERTH + rng.randrange(6, 16)
    door, spot = b.deck(4, "suit_walk"), b.deck(x, "suit_walk")
    tower = "left", b.ox + (21 if b.g.flip else 14)
    out, back = path("suit_walk", (door, spot), WALK, cut=tower), path("suit_walk", (spot, door), WALK, cut=tower)
    shake, nods = rng.randrange(36, 54), Beat(8, "suit_walk:0", spot, west=False)
    if b.g.flip:                                                               # out of the water south of the quay
        low = b.apron(x + 5, -3)
        rises = tuple(Beat(n, f"tentacle:{frame}", low, west=True) for frame, n in ((0, 8), (1, 7), (2, 7)))
        holds = tuple(Beat(5, f"tentacle:{2 + n % 2}", low, west=True) for n in range(shake // 5))
    else:                                                                      # north of it, and over the edge
        low, bent = b.apron(x + 10, -16), b.apron(x + 6, -11)
        rises = tuple(Beat(n, f"tentacle:{frame}", low) for frame, n in ((0, 8), (1, 10)))
        holds = tuple(Beat(5, f"tentacle_over:{n % 2}", bent) for n in range(shake // 5))
    sinks = tuple(beat._replace(ticks=5) for beat in rises[::-1])
    since = ticks(out) + 6
    return (role(Beat(since), rises, holds, sinks, under=True),
            role(out, Beat(6 + ticks(rises), "suit_walk:0", spot, west=False), Beat(ticks(holds), "suit_shake", b.deck(x, "suit_shake"), pace=5),
                 Beat(ticks(sinks), "suit_walk:0", spot, west=False), nods, back))


def runaway(b: Board, rng: random.Random) -> tuple[Actor, ...]:
    """A porter puts a parcel down and looks the other way. It grows legs and tiptoes back into the warehouse."""
    x = rng.randrange(122, 140)
    out, back = from_warehouse(b, "person_walk", x)
    stand, beside = b.deck(x, "person_stand"), x + 9
    brings = carried(out, "parcel_shut", -3, 3)
    lies, awake = b.deck(beside, "parcel_shut"), b.deck(beside, "parcel_walk")
    _, sneaks = from_warehouse(b, "parcel_walk", beside, 0.8)
    turns = ((8, False), (10, False), (26 + ticks(sneaks), True), (12, False), (12, True), (16, False))
    looks = tuple(Beat(n, "person_stand", stand, west=west) for n, west in turns)
    return (role(brings, Beat(18 + 14, "parcel_shut", lies), Beat(12, "parcel_walk:0", awake), sneaks), role(out, looks, back))


def fin(b: Board, _) -> tuple[Actor, ...]:
    """A shark's fin passes along the quay. Two guards stand still for it and salute."""
    here, there = b.deck(78, "guard_walk"), b.deck(92, "guard_walk")
    one, one_back = from_tower(b, "guard_walk", 78)
    two, two_back = from_warehouse(b, "guard_walk", 92)
    met = max(ticks(one), ticks(two))
    y = b.oy + b.g.SHIP_Y + 4
    west, east = b.ox + 34, b.ox + 152
    sea = "below", y + 7
    swims = (*path("fin", ((west, y + 6), (west + 8, y)), 0.8, cut=sea), *path("fin", ((west + 8, y), (east, y)), 1.4),
             *path("fin", ((east, y), (east + 8, y + 6)), 0.8, cut=sea))
    near = 10 + round((here[0] - west - 14) / 1.4)                             # the fin is about to pass the first of them

    def salutes(spot: Point, comes: Way, goes: Way) -> Actor:
        return role(Beat(met - ticks(comes)), comes, Beat(near - 14, "guard_stand", spot, west=True), Beat(24, "guard_salute", spot, west=True),
                    Beat(24, "guard_salute", spot, west=False), Beat(14, "guard_stand", spot, west=False), goes)
    return role(Beat(met), swims, under=True), salutes(here, one, one_back), salutes(there, two, two_back)


def forklift(b: Board, rng: random.Random) -> tuple[Actor, ...]:
    """The forklift takes three parcels to the warehouse. The top one falls off on the way."""
    home = b.prop("forklift", len(lm.PROPS["SAINT KRILL"]["forklift"][3]) - height("forklift_e"))
    truck_, stop = "forklift_e:0", b.deck(rng.randrange(70, 120), "forklift_e")
    y = b.g.W_CELLS[0][0] + 19 - height("forklift_e")
    wall = "right", b.ox + bl.W_TRACK[0] + 1
    quay, corner, drive, inside = b.deck(24, "forklift_e"), b.deck(168, "forklift_e"), b.spot(168, y), b.spot(180, y)
    loads = (Beat(22, truck_, home, west=True), Beat(8, truck_, home))
    to_stop = path(truck_, (home, quay, stop), LOADED)
    stands = Beat(30, truck_, stop)
    to_door = (*path(truck_, (stop, corner, drive), LOADED, west=False), *path(truck_, (drive, inside), LOADED, cut=wall))
    returns = (*path(truck_, (inside, drive), DRIVING, cut=wall, west=True), *path(truck_, (drive, corner, quay, home), 2.6))
    trip = (*to_stop, stands, *to_door)

    def parcel(n: int) -> tuple[float, float]:
        return 8, 9 - 3 * n
    lifts = Beat(22, "parcel", (home[0], home[1] + 9), (home[0], home[1] + 7)), Beat(8, "parcel", (home[0], home[1] + 7), (home[0] + 8, home[1] + 7))
    riders = []
    for n in range(3):
        dx, dy = parcel(n)
        up = tuple(beat._replace(start=(beat.start[0], beat.start[1] - 3 * n), end=(beat.end[0], beat.end[1] - 3 * n)) for beat in lifts)
        if n < 2:
            riders.append(role(up, carried(trip, "parcel", dx, dy)))
            continue
        top, ground = (stop[0] + dx, stop[1] + dy), (stop[0] + dx + 9, stop[1] + 9)
        riders.append(role(up, carried(to_stop, "parcel", dx, dy), path("parcel", (top, (top[0] + 6, top[1]), ground), 1.6),
                           Beat(24, "parcel", ground), path("parcel", (ground, (top[0] + 5, top[1]), top), 1.6),
                           carried(to_door, "parcel", dx, dy)))
    slip = ticks(riders[2].beats) - ticks(riders[1].beats)                      # its fall and rise take this much longer
    stands = stands._replace(ticks=stands.ticks + slip)
    trip = (*to_stop, stands, *to_door)
    riders[:2] = [role(rider.beats[:2], carried(trip, "parcel", *parcel(n))) for n, rider in enumerate(riders[:2])]
    return (role(loads, trip, Beat(18), returns), *riders)


def drone(b: Board, _) -> tuple[Actor, ...]:
    """A drone rises from the parcel lift, picks a parcel from the pile and brings it back."""
    lift = "below", b.oy + b.g.AR + 1
    nest, up, east, west = b.right(192, 2), b.right(192, -6), b.apron(182, -4), b.apron(14, -4)      # low, clear of goods and ships
    over, pile = b.left(3, -13), b.left(3, -7)
    comes = (*path("drone", (nest, up), 0.6, pace=1, cut=lift), Beat(8, "drone", up, pace=1),
             *path("drone", (up, east, west, over), 2.6, pace=1), *path("drone", (over, pile), 0.6, pace=1), Beat(12, "drone", pile, pace=1))
    brings = (*path("drone", (pile, over), 0.6, pace=1), *path("drone", (over, west, east, up), 2.2, pace=1), Beat(8, "drone", up, pace=1),
              *path("drone", (up, nest), 0.6, pace=1, cut=lift))
    return role(Beat(ticks(comes)), carried(brings, "parcel_small", 4, 7)), role(comes, brings)


def zapped_gull(b: Board, _, port: Board) -> tuple[Actor, ...]:
    """A gull from Port N Stuff comes too near to Blackreef. The turret zaps it, and it flutters home, sooty and annoyed."""
    _, x, dy = lm.PERCHES[0]
    roof = port.left(x - 3, dy - 5)
    behind, hides = (roof[0], roof[1] + 7), ("below", roof[1] + 7)
    way = roof, *port.to_lane(6), *b.to_lane(200)[::-1], b.right(200, -19)
    near = way[-1]
    comes = (*path("gull_perch:0", (behind, roof), 0.6, cut=hides), Beat(14, "gull_perch", roof, pace=7), *path("gull_fly", way, 5))
    zap = Beat(12, "gull_zap", near, pace=2)
    hit = ticks(comes) + 6
    low = near[0], near[1] + 3
    home = (*path("gull_soot", (near, low), 0.5), *path("gull_soot", (low, *way[-2::-1]), 4, pace=2),
            *path("gull_soot", (roof, behind), 1, cut=hides))
    gun = b.prop("turret", -10)
    aims = Beat(hit - 22, "turret:0", gun), Beat(8, "turret:1", gun), Beat(14, "turret:2", gun)
    rests = Beat(20, "turret:2", gun), Beat(8, "turret:1", gun), Beat(zap.ticks + ticks(home) - 36, "turret:0", gun)
    high, half, down = ((near[0], near[1] + dy) for dy in (-1, 2, 7))
    puff = Beat(5, "feathers:0", high), Beat(12, "feathers:1", high, half), Beat(20, "feathers:2", half, down)
    return (role(Beat(hit), Beat(8, "bolt", b.right(200, -11), pace=2)), role(aims, Beat(8, "turret:3", gun), rests),
            role(comes, Beat(6, "gull_fly", near), zap, home), role(Beat(hit + zap.ticks), puff))


def delivery(b: Board, _, krill: Board) -> tuple[Actor, ...]:
    """Saint Krill's drone brings Blackreef a parcel. The robot takes a look at it, a guard salutes and carries it in."""
    lift = "below", krill.oy + krill.g.AR + 1
    place, stand = b.deck(151, "parcel_small"), b.deck(139, "guard_walk")
    above = place[0] - 4, b.apron(0, -4)[1]
    land = above[0], place[1] - 7
    nest, up = krill.right(192, 2), krill.right(192, -6)
    way = up, krill.apron(200, -5), *krill.to_lane(200), *b.to_lane(200)[::-1], b.apron(200, -5), above
    brings = (*path("drone", (nest, up), 0.6, pace=1, cut=lift), *path("drone", way, 4.5, pace=1), *path("drone", (above, land), 0.7, pace=1))
    leaves = (*path("drone", (land, above), 0.7, pace=1), *path("drone", way[::-1], 4.5, pace=1),
              *path("drone", (up, nest), 0.6, pace=1, cut=lift))
    rolls, home = from_warehouse(b, "robot_roll", 158, 1.2)
    walks, _ = from_tower(b, "guard_walk", 139)
    _, carries = from_warehouse(b, "guard_walk", 139)
    late = max(0, ticks(walks) - ticks(brings) - 6 - ticks(rolls) - 34)        # from close by the drone starts after the guard
    since = late + ticks(brings) + 6
    looks = since + ticks(rolls)
    signed = looks + 34 + 22
    return (role(Beat(since), rolls, Beat(34, "robot_scan", rolls[-1].end, pace=7, west=True), home),
            role(Beat(max(0, looks + 34 - ticks(walks))), walks, Beat(22, "guard_salute", stand), carries),
            role(Beat(late), carried(brings, "parcel_small", 4, 7), Beat(signed - late - ticks(brings), "parcel_small", place),
                 carried(carries, "parcel_small", 8, 4)),
            role(Beat(late), brings, Beat(6, "drone", land, pace=1), leaves))


def searchlight(b: Board, rng: random.Random) -> tuple[Actor, ...]:
    """The tower's light goes out over the water, stops for a look and comes back."""
    beam, quay = ("beam_s", b.oy + b.g.FACE[1]) if b.g.flip else ("beam_n", b.oy + b.g.EDGE)
    corner, cut = b.left(16, -11 if b.g.flip else -66), ("above" if b.g.flip else "below", quay)
    stop = rng.randrange(1, 4)
    sweep = (*range(5), *range(3, stop - 1, -1)), (*range(stop + 1, 5), *range(3, -1, -1))
    first, then = ([Beat(9, f"{beam}:{angle}", corner, cut=cut) for angle in part] for part in sweep)
    return (role(first, Beat(26, f"{beam}:{stop}", corner, cut=cut), then, under=True),)


def guards(b: Board, _) -> tuple[Actor, ...]:
    """The watch changes: one guard climbs down the tower, the next comes from the warehouse, and they salute."""
    meet, across = b.deck(84, "guard_walk"), b.deck(94, "guard_walk")
    down, _ = from_tower(b, "guard_walk", 84)
    _, up = from_tower(b, "guard_walk", 94)
    out, _ = from_warehouse(b, "guard_walk", 94)
    _, back = from_warehouse(b, "guard_walk", 84)
    first, second = max(0, ticks(out) - ticks(down)), max(0, ticks(down) - ticks(out))
    one = role(Beat(first), down, Beat(8, "guard_stand", meet), Beat(26, "guard_salute", meet), Beat(6, "guard_stand", meet), back)
    two = role(Beat(second), out, Beat(8, "guard_stand", across, west=True), Beat(26, "guard_salute", across, west=True),
               Beat(6, "guard_stand", across, west=True), up)
    return role(Beat(max(one.length, two.length), "lamp_black", b.prop("lamp"), pace=9)), one, two


def robot(b: Board, rng: random.Random) -> tuple[Actor, ...]:
    """The patrol robot rolls out, looks at the quay twice with its red eye and rolls back."""
    half, end = sorted((rng.randrange(110, 140), rng.randrange(56, 90)), reverse=True)
    out, _ = from_warehouse(b, "robot_roll", half, 1.2)
    _, back = from_warehouse(b, "robot_roll", end, 1.4)
    there, then = b.deck(half, "robot_scan"), b.deck(end, "robot_scan")
    return (role(out, Beat(28, "robot_scan", there, pace=7), path("robot_roll", (there, then), 1.2),
                 Beat(42, "robot_scan", then, pace=7), back),)


def doze(b: Board, rng: random.Random) -> tuple[Actor, ...]:
    """A guard at the drums nods off, starts up and salutes nobody."""
    out, back = from_warehouse(b, "guard_walk", 155)
    post, asleep = b.deck(155, "guard_stand"), b.deck(155, "guard_doze")
    return (role(out, Beat(24, "guard_stand", post), Beat(rng.randrange(70, 110), "guard_doze", asleep, pace=12),
                 Beat(5, "guard_stand", (post[0], post[1] - 2)), Beat(34, "guard_salute", post), Beat(12, "guard_stand", post), back),)


def small_customer(*_) -> tuple[Actor, ...]:
    """The Bank's porter opens the gold door and bows for a very small customer."""
    ox, oy = at.CELLS["bank"]
    middle = ox + sum(ob.HQ_X) // 2
    door, floor = (middle - 3, oy + 44), oy + 52
    corner = "left", ox + ob.HQ_X[0]
    post = middle + 6, floor - height("porter_stand")
    sill = middle - 3, floor - height("porter_walk") - 1
    mouse = [(x, floor + 1 - height("mouse_walk")) for x in (ox + ob.HQ_X[0] - 8, middle - 12)]
    enters = mouse[1], (middle - 2, floor - 1 - height("mouse_walk"))
    comes = path("mouse_walk", mouse, 0.6, pace=3, cut=corner)
    steps = path("porter_walk", (sill, post), 0.5)
    goes_in = path("mouse_walk", enters, 0.4, pace=3)
    since = max(0, ticks(comes) - ticks(steps) - 40)
    met = since + 8 + ticks(steps)
    inside = max(met, ticks(comes)) + 26
    back = path("porter_walk", (post, sill), 0.5)
    return (role(Beat(since), Beat(8, "bank_door:0", door), Beat(inside + ticks(goes_in, back) + 14 - since - 8, "bank_door:1", door),
                 Beat(8, "bank_door:0", door)),
            role(comes, Beat(inside - ticks(comes), "mouse_walk:0", mouse[1]), goes_in),
            role(Beat(since + 8), steps, Beat(max(met, ticks(comes)) - met + 6, "porter_stand", post, west=True),
                 Beat(20 + ticks(goes_in) + 8, "porter_bow", (post[0], floor - height("porter_bow")), west=True), back))


def dinosaur(_, rng: random.Random) -> tuple[Actor, ...]:
    """The dinosaur on the south lawn looks up, and down again."""
    x, y = next(quirk[:2] for quirk in ci.QUIRKS if quirk[2] is ci.DINO)
    ox, oy = at.CELLS["island"]
    place = ox + x, oy + y
    return (role(*(Beat(n, f"dino_look:{k}", place) for k, n in ((1, rng.randrange(30, 50)), (0, 14), (1, 10), (0, 10), (1, 36)))),)


def whale(_, rng: random.Random) -> tuple[Actor, ...]:
    """A whale comes up between the ships, blows and sinks."""
    x, y = at.ANCHORAGE[rng.randrange(2, 9)] + 20, at.PASSAGE_Y + rng.randrange(0, 5)
    beats, west = [], rng.random() < 0.5
    for frame, n in ((0, 14), (1, 26), (2, 8), (1, 6), (2, 14), (1, 22), (0, 12), (3, 12)):
        end = x + (-1 if west else 1) * n * 0.2
        beats.append(Beat(n, f"whale:{frame}", (x, y), (end, y), west=west))
        x = end
    return (role(beats, under=True),)


def bottle(_, rng: random.Random) -> tuple[Actor, ...]:
    """A bottle with a note drifts in from the open sea, and a gull carries it off."""
    west = rng.random() < 0.5
    y, reach = at.PASSAGE_Y + rng.randrange(2, 8), rng.randrange(60, 110)
    edge, spot = ((640, y), (631 - reach, y)) if west else ((-9, y), (reach, y))
    drifts = path("bottle", (edge, spot), 0.6, pace=7)
    out, turn = ((642, LANE), (spot[0] - 45, LANE)) if west else ((-12, LANE), (spot[0] + 45, LANE))
    over = spot[0] - 1, spot[1] - 5
    comes = path("gull_fly", (out, turn, over), FLY)
    leaves = path("gull_fly", (over, out), 2.2)
    waits = max(0, ticks(drifts) - ticks(comes) + 12)
    return (role(drifts, Beat(waits + ticks(comes) + 4 - ticks(drifts), "bottle", spot, pace=7), carried(leaves, "bottle_up", 2, 4)),
            role(Beat(waits), comes, Beat(4, "gull_fly", over), leaves))


def crane(*_) -> tuple[Actor, ...]:
    """The trolley of the Bank's crane runs along its beam to one end, to the other and home."""
    trolley = f"{STILL}bank trolley"
    beats: list[Beat] = []
    for a, b in ((0, -12), (-12, 13), (13, 0)):
        beats += [*path(trolley, ((a, 0), (b, 0)), 0.5), Beat(22, trolley, (b, 0))]
    return (Actor(tuple(beats)),)


def swim(*_) -> tuple[Actor, ...]:
    """The rubber duck swims a round in the island's cove."""
    return (Actor(path(f"{STILL}island duck", ((0, 0), (-7, 0), (-6, -1), (5, -1), (6, 0), (0, 0)), 0.15)),)


class Habit(NamedTuple):
    owner: str                               # a company's colour, "" for nobody's, or RARE
    play: Callable[..., tuple[Actor, ...]]   # from the owner's board, the dice and the boards of the guests
    plays: tuple[str, ...] = ()              # the owner's still pieces it plays, by their names in PROPS
    hours: tuple[str, ...] = ()              # the looks of the table it fits. () is any
    guests: tuple[str, ...] = ()             # other companies it needs at the table

    @property
    def needs(self) -> tuple[str, ...]:
        """The companies that have to be at the table."""
        return tuple(colour for colour in (self.owner, *self.guests) if colour in ci.PLAYER)


RARE = "rare"
ANY = "any"                                  # on the board of one company or another
SCENES = {                                   # by the names `Program.only` and `--scene` know
    "fish thief": Habit("teal", fish_thief), "net": Habit("teal", net), "boot": Habit("teal", boot),
    "duck walk": Habit("orange", duck_walk, ("duck_box",)), "barrel": Habit("orange", barrel, ("barrel",)),
    "lid": Habit("orange", lid, ("crate",)),
    "octopus": Habit("purple", octopus, ("octopus",)), "windows": Habit("purple", windows, hours=LIGHT),
    "limousine": Habit("purple", limousine), "deal": Habit("purple", deal),
    "parcels": Habit("pink", parcels, ("parcels",)), "forklift": Habit("pink", forklift, ("forklift",)),
    "drone": Habit("pink", drone), "runaway": Habit("pink", runaway),
    "guards": Habit("black", guards, ("lamp",)), "robot": Habit("black", robot), "doze": Habit("black", doze, hours=DARK),
    "searchlight": Habit("black", searchlight, hours=("night",)), "fin": Habit("black", fin),
    "zapped gull": Habit("black", zapped_gull, ("turret",), guests=("teal",)), "delivery": Habit("black", delivery, guests=("pink",)),
    "truck": Habit(ANY, truck), "gull": Habit("", gull), "whale": Habit("", whale), "bottle": Habit("", bottle),
    "crane": Habit("", crane), "small customer": Habit("", small_customer), "swim": Habit("", swim),
    "dinosaur": Habit("", dinosaur, ("island dino",)),
    "sea monster": Habit(RARE, sea_monster),
}


def seating(name: Optional[str], players: int) -> Optional[tuple[PlayerColor, ...]]:
    """Companies for a game that can show this scene, or None if any will do."""
    needs = SCENES[name].needs if name else ()
    if not needs:
        return None
    others = [colour for colour in PLAYER_COLORS if colour.value not in needs]
    return (*map(PlayerColor, needs), *others)[:players]
