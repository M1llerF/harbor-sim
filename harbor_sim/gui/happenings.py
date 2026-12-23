"""The harbor's little scenes, one at a time: each company's own habits, a truck on its round, a gull over the
strait, the Bank's crane, the duck by Container Island, and very rarely something big under the water.

A scene is data: actors, each a list of `Beat`s that say which picture shows for how many ticks and where it goes
meanwhile. `Actor.at` is a pure function of time, so a redraw never disturbs a scene. `Program` decides when the
next one starts. To add a scene, add a row to `SCENES`. Odds and pauses are the constants below."""

from __future__ import annotations

import math
import random
from typing import Callable, NamedTuple, Optional, Sequence

from .geometry import Point
from .tools.pixel.art import board_layout as b3
from .tools.pixel.art import landmarks as lm
from .tools.pixel.art import table as at
from .tools.pixel.art.buildings import DRIVE
from .tools.pixel.art.frames import FRAMES, GARAGE_DARK, LEVIATHAN

FIRST = (45, 120)                            # ticks before a game's first scene (9 ticks are a second)
EVERY = (130, 210)                           # ticks from the start of one scene to the start of the next
REST = 10                                    # and at least this long after the end of a long one
SIGHTS_A_ROUND = 2                           # a round shows every company once and this many sights of nobody's
SEA_MONSTER_ODDS = 0.25                      # the chance that a game has one: about once in four games
SEA_MONSTER_TURNS = (12, 45)                 # it comes at the start of one of these turns
MARK_LIES, MOPPING = 30, 70                  # ticks the gull's mark lies on the deck, and those the mop needs
SEA_MONSTER_SPEED = 2                        # pixels a tick
WALK, FLY, DRIVE = 1, 3, 2                 # pixels a tick
WAREHOUSE_DRIVE = 18                         # the row of a warehouse cell its drive is on
STOP = 12                                    # ticks a truck stands at a door
Cut = tuple[str, float]                      # what is past this line is out of sight: "below" or "above" a y, "left" or "right" of an x
STILL = "prop "                              # a picture that starts so is a still piece's own, by its sprite's style


class Beat(NamedTuple):
    ticks: int
    picture: str = ""                        # a name in FRAMES, or "name:2" for one of its frames; "" is nobody
    start: Point = (0, 0)                    # for a STILL picture: how far from its own place
    end: Optional[Point] = None              # where it is by the end, if it moves
    pace: int = 4                            # ticks a frame shows
    cut: Optional[Cut] = None


class Seen(NamedTuple):
    picture: str
    frame: int
    x: int
    y: int
    west: bool                               # mirrored
    cut: Optional[Cut]


class Actor(NamedTuple):
    beats: tuple[Beat, ...]
    under: bool = False                      # below every piece

    @property
    def length(self) -> int:
        return sum(beat.ticks for beat in self.beats)

    def at(self, tick: int) -> Optional[Seen]:
        for beat in self.beats:
            if tick < beat.ticks:
                if not beat.picture:
                    return None
                name, _, frame = beat.picture.partition(":")
                (x0, y0), (x1, y1) = beat.start, beat.end or beat.start
                f = tick / beat.ticks
                count = len(FRAMES[name][0]) if name in FRAMES else 1000
                return Seen(name, int(frame) if frame else tick // beat.pace % count,
                            round(x0 + (x1 - x0) * f), round(y0 + (y1 - y0) * f), x1 < x0, beat.cut)
            tick -= beat.ticks
        return None


class Scene(NamedTuple):
    name: str
    seat: Optional[int]                      # whose colours it wears
    actors: tuple[Actor, ...]
    plays: tuple[str, ...] = ()              # still pieces, by the style of their sprites, hidden while they are played

    @property
    def length(self) -> int:
        return max(actor.length for actor in self.actors)


def path(picture: str, points: Sequence[Point], speed: float, pace: int = 4, cut: Optional[Cut] = None) -> tuple[Beat, ...]:
    """Beats along the points at an even speed."""
    return tuple(Beat(max(1, math.ceil(math.dist(a, b) / speed)), picture, a, b, pace, cut)
                 for a, b in zip(points, points[1:]) if a != b)


class Board:
    """Spots on one player's board, at table coordinates."""

    def __init__(self, cell: str, factories: int = 1, warehouses: int = 1):
        self.cell, self.g = cell, b3.GEO[at.QUAY[cell]]
        self.ox, self.oy = at.CELLS[cell]
        self.factories, self.warehouses = factories, warehouses

    def spot(self, x: float, y: float) -> Point:
        return self.ox + x, self.oy + y

    def left(self, x: float, dy: float) -> Point:
        """By the left corner's landmark."""
        return self.spot(x, self.g.AL + dy)

    def right(self, x: float, dy: float) -> Point:
        return self.spot(x, self.g.AR + dy)

    def apron(self, x: float, dy: float = -2) -> Point:
        """On the quay; a person at dy -2 has their feet on it."""
        return self.spot(x, self.g.APRON[0] + dy)

    def prop(self, name: str, dy: int = 0) -> Point:
        """Where a still piece stands that comes to life."""
        props = next(found for found in lm.PROPS.values() if name in found)
        corner, x, down, *_ = props[name]
        return self.spot(*lm.spot(self.g, corner, x, down + dy))

    def offstage(self, y: float) -> Point:
        """Just past the nearest side of the table."""
        return (-10 if self.ox < 320 else at.ANCHORAGE[-1] + 70), self.oy + y


# --- scenes --------------------------------------------------------------------------------------
def truck(board: Board, rng: random.Random) -> tuple[Actor, ...]:
    """Out of one garage, past a factory and a warehouse, and down the other garage."""
    g, up = board.g, 1 if board.g.flip else -1
    length = len(FRAMES["truck_n"][0][0])
    out = g.LANES[1] if up < 0 else g.LANES[0] - length                       # wholly inside the garage
    cut = ("below", board.oy + g.LANES[1] - GARAGE_DARK) if up < 0 else ("above", board.oy + g.LANES[0] + GARAGE_DARK)
    mid = (g.ROAD[0] + g.ROAD[1] - length) // 2
    cell = g.F_CELLS[rng.randrange(board.factories)], g.W_CELLS[rng.randrange(max(1, board.warehouses))]
    stops = [y0 + drive - length // 2 for (y0, _), drive in zip(cell, (DRIVE + 1, WAREHOUSE_DRIVE))]
    lanes, east = [b3.LANE_L[0], b3.LANE_R[0]], rng.random() < 0.5
    if not east:
        lanes.reverse(), stops.reverse()

    def lane(x: int, *ys: int) -> list[Beat]:
        beats = []
        for a, b in zip(ys, ys[1:]):
            north = b < a
            beats += path("truck_n" if north else "truck_s", (board.spot(x + 3 * north, a), board.spot(x + 3 * north, b)), DRIVE, cut=cut)
        return beats

    def standing(beats: list[Beat]) -> list[Beat]:
        last = beats[-1]
        return [*beats, Beat(STOP, last.picture, last.end)]
    wide = len(FRAMES["truck_e"][0][0][0])
    x0, x1 = (lanes[0], lanes[1] + 7 - wide) if east else (lanes[0] + 7 - wide, lanes[1])
    y = g.ROAD[0] + (5 if east else 0)
    return (Actor((*standing(lane(lanes[0], out, stops[0])), *lane(lanes[0], stops[0], mid),
                   *path("truck_e", (board.spot(x0, y), board.spot(x1, y)), DRIVE),
                   *standing(lane(lanes[1], mid, stops[1])), *lane(lanes[1], stops[1], out)), under=True),)


def gull(_, rng: random.Random) -> tuple[Actor, ...]:
    """Across the strait from one side of the table to the other."""
    y, west = rng.randrange(at.ROW_H + 2, at.BOTTOM - 10), rng.random() < 0.5
    ends = ((-11, y), (640, y))
    return (Actor(path("gull_fly", ends[::-1] if west else ends, FLY)),)


def sea_monster(*_) -> tuple[Actor, ...]:
    w, h = LEVIATHAN
    y = (at.ROW_H + at.BOTTOM - h) // 2
    return (Actor(path("sea_monster", ((-w, y), (640, y)), SEA_MONSTER_SPEED, pace=5), under=True),)


def port_n_stuff(b: Board, _) -> tuple[Actor, ...]:
    """A gull sits on the stall, steals a fish and leaves its mark on the deck; someone comes out to mop it up."""
    _, x, dy = lm.PERCHES[0]
    roof, box, away = b.left(x - 3, dy - 5), b.left(16, -6), b.apron(38, -16)
    mark = b.apron(33, 3)
    thief = (*path("gull_fly", (b.offstage(b.g.AL - 24), roof), FLY), Beat(36, "gull_perch", roof, pace=14),
             *path("gull_fly", (roof, box), 1.5), Beat(14, "gull_perch", box, pace=3),
             *path("gull_fish", (box, away, b.offstage(b.g.AL - 40)), FLY))
    drops = sum(beat.ticks for beat in thief[:5])
    falling = Beat(7, "drop", (away[0] + 3, away[1] + 6), (mark[0] + 2, mark[1]))
    # Out from behind the stall: down behind its roof on a pier, else past its side.
    behind, stall = (((b.left(7, 0), b.apron(7)), ("below", b.oy + b.g.AL - 4)) if b.g.flip else
                     ((b.apron(11), b.apron(13)), ("left", b.ox + 17)))
    way = *behind, b.apron(27)
    out = path("person_walk", way, WALK, cut=stall)
    came = drops + MARK_LIES + sum(beat.ticks for beat in out)
    cleaner = (Beat(drops + MARK_LIES), *out, Beat(MOPPING, "person_mop", way[-1], pace=5),
               *path("person_walk", way[::-1], WALK, cut=stall))
    return (Actor((Beat(drops), falling, Beat(came + MOPPING // 2 - drops - falling.ticks, "splat:0", mark),
                   Beat(MOPPING // 2 - 4, "splat:1", mark))),
            Actor(cleaner), Actor(thief))


def united_miscellany(b: Board, _) -> tuple[Actor, ...]:
    """A rubber duck looks out of the crate by the stall, waddles along the quay and climbs back in."""
    box = b.prop("duck_box", -4)
    looks = tuple(Beat(ticks, f"duck_box:{frame}", box) for frame, ticks in ((0, 6), (1, 12), (0, 8), (1, 8), (2, 16), (3, 14)))
    down, far = b.apron(b.prop("duck_box")[0] - b.ox + 5, 0), b.apron(54, 0)
    walk = (*path("duck_walk", (down, far), 0.7, pace=3), Beat(18, "duck_walk:0", far), *path("duck_walk", (far, down), 0.7, pace=3))
    gone = sum(beat.ticks for beat in walk)
    return (Actor((*looks, Beat(gone, "duck_box:0", box), Beat(14, "duck_box:2", box), Beat(6, "duck_box:1", box))),
            Actor((Beat(sum(beat.ticks for beat in looks)), *walk)))


def from_warehouse(b: Board, *stops: Point) -> tuple[tuple[Beat, ...], tuple[Beat, ...]]:
    """Someone's way out of the first warehouse's door and down to the quay, and their way back."""
    y = b.g.W_CELLS[0][0] + 10                                                 # along its drive
    door, way = (b.spot(178, y), b.spot(171, y)), (b.spot(171, y), b.apron(171), *stops)
    wall = "right", b.ox + b3.W_TRACK[0] + 1
    return ((*path("person_walk", door, WALK, cut=wall), *path("person_walk", way, WALK)),
            (*path("person_walk", way[::-1], WALK), *path("person_walk", door[::-1], WALK, cut=wall)))


def kraken_global(b: Board, _) -> tuple[Actor, ...]:
    """Someone comes to look at the octopus on its plinth, which keeps still, and waves behind their back."""
    place, stand = b.prop("octopus", -1), b.apron(178)
    out, back = from_warehouse(b, stand)
    came = sum(beat.ticks for beat in out)
    waves = ((0, came + 30), (1, 3), (0, 9), (1, 3), (0, 12), *((2, 5), (3, 5)) * 7, (0, 10), (1, 3), (0, 8))
    return (Actor(tuple(Beat(ticks, f"octo_wave:{frame}", place) for frame, ticks in waves)),
            Actor((*out, Beat(48, "person_stand", stand), *back)))


def saint_krill(b: Board, _) -> tuple[Actor, ...]:
    """The belt takes the parcels on it into the lift, and a clerk from the warehouse puts on two more."""
    out, back = from_warehouse(b, b.apron(173))
    since, run = sum(beat.ticks for beat in out), 64
    lift, speed = ("right", b.ox + 193), 0.25
    _, first, dy, *_ = lm.PROPS["SAINT KRILL"]["parcels"]
    actors = [Actor((Beat(since), Beat(run, "belt_pink", b.right(179, 3), pace=3)))]
    for x in (first, first + 6):                                               # those on it leave
        actors.append(Actor((Beat(since, "parcel", b.right(x, dy)), *path("parcel", (b.right(x, dy), b.right(193, dy)), speed, cut=lift))))
    for x in (first + 6, first):                                               # and two more take their places
        ride = path("parcel", (b.right(177, dy), b.right(x, dy)), speed)
        actors.append(Actor((Beat(since + run - ride[0].ticks), *ride, Beat(since, "parcel", b.right(x, dy)))))
    return (*actors, Actor((*out, Beat(run, "person_stand", out[-1].end), *back)))


def blackreef(b: Board, _) -> tuple[Actor, ...]:
    """The watchtower's lamp blinks while a guard climbs down and walks the quay."""
    cabin = ("above", b.oy + b.g.AL - 7)
    way = b.left(10, -15), b.left(10, -1), b.left(17, -1), b.apron(17), b.apron(80)
    guard = (*path("person_walk", way, WALK, cut=cabin), Beat(30, "person_stand", way[-1]),
             *path("person_walk", way[::-1], WALK, cut=cabin))
    return (Actor((Beat(sum(beat.ticks for beat in guard), "lamp_black", b.prop("lamp"), pace=9),)), Actor(guard))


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
    play: Callable[[Optional[Board], random.Random], tuple[Actor, ...]]
    plays: tuple[str, ...] = ()              # the owner's still pieces it plays, by their names in PROPS


RARE = "rare"
ANY = "any"                                  # on the board of one company or another
SCENES = {                                   # by the names `Program.only` and `--scene` know
    "fish thief": Habit("teal", port_n_stuff), "duck walk": Habit("orange", united_miscellany, ("duck_box",)),
    "octopus": Habit("purple", kraken_global, ("octopus",)), "parcels": Habit("pink", saint_krill, ("parcels",)),
    "watch": Habit("black", blackreef, ("lamp",)),
    "truck": Habit(ANY, truck), "gull": Habit("", gull), "crane": Habit("", crane), "swim": Habit("", swim),
    "sea monster": Habit(RARE, sea_monster),
}


class Program:
    """Which scene is on. One at a time, in rounds that show every company, so none is left out, and no scene comes
    again before the others of its owner. `only` names one to show again and again, for checking it. Its dice are
    its own, never the game's."""

    def __init__(self, seed: int, colours: dict[int, str], only: Optional[str] = None):
        self.rng = random.Random(f"harbor life {seed}")
        self.colours, self.only = colours, only
        self.scene: Optional[Scene] = None
        self.began = 0
        self.next = 5 if only else self.rng.randrange(*FIRST)
        self.round: list[str] = []                       # whose turn is still to come: colours, or "" for a sight
        self.to_come: dict[str, list[str]] = {}          # each owner's scenes not seen yet
        self.last = ""
        self.monster_turn = self.rng.randrange(*SEA_MONSTER_TURNS) if self.rng.random() < SEA_MONSTER_ODDS else None

    def tick(self, clock: int, turn: int, board: Callable[[int], Board]) -> None:
        """Ends the scene that is over and starts the next when its time has come."""
        if self.scene is not None:
            if clock - self.began < self.scene.length:
                return
            self.scene = None
            self.next = max(self.next, clock + REST)
        monster = self.monster_turn is not None and turn >= self.monster_turn
        if clock >= self.next or monster:
            if monster:
                self.monster_turn = None
            self.scene, self.began = self._scene("sea monster" if monster else self.only or self._draw(), board), clock
            self.next = clock + (REST if self.only else self.rng.randrange(*EVERY))

    def _draw(self) -> str:
        """The next scene: the round says whose it is."""
        if not self.round:
            self.round = [*self.colours.values(), *[""] * SIGHTS_A_ROUND]
            self.rng.shuffle(self.round)
        owner = self.round.pop()
        if not self.to_come.get(owner):
            own = [name for name, habit in SCENES.items() if (habit.owner if habit.owner != ANY else "") == owner]
            self.to_come[owner] = self.rng.sample(own, len(own))
            if len(own) > 1 and self.to_come[owner][-1] == self.last:
                self.to_come[owner].reverse()
        self.last = self.to_come[owner].pop()
        return self.last

    def _scene(self, name: str, board: Callable[[int], Board]) -> Scene:
        habit = SCENES[name]
        seats = [seat for seat, colour in self.colours.items() if habit.owner in (colour, ANY)]
        seat = self.rng.choice(seats) if seats else None
        actors = habit.play(None if seat is None else board(seat), self.rng)
        moved = {beat.picture for actor in actors for beat in actor.beats if beat.picture.startswith(STILL)}
        return Scene(name, seat, actors, (*moved, *(f"{STILL}{seat} {prop}" for prop in habit.plays)))

    def cast(self, clock: int) -> list[tuple[int, Seen, bool]]:
        """Who is on stage now: their number, how they look, and whether they are below the pieces."""
        if self.scene is None:
            return []
        return [(n, seen, actor.under) for n, actor in enumerate(self.scene.actors)
                if (seen := actor.at(clock - self.began)) is not None]
