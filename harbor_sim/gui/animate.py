"""Turns a move's events into tweens: pieces slide from where they were to where they are now.

`plan(events, before, after)` is pure: it matches each event to sprites of the layout drawn
before the move and the one drawn after it. A tween either moves a sprite of the new drawing
(it starts at its old place and goes home) or flies a ghost sprite (a banknote for a payment).

Every move is shown once, when it happens. A guided action shows its steps as they are made, so when its move is
played at last, `unseen` leaves only what the table did not show already.

What happens together plays in order: a ship sails first, and only when it has landed do its gangway and lines
show, its new goods come aboard and its owner pay (each tween's `window`). On the pixel table `places`
(gui/places.py) says where goods and money start and end when the event only says "the supply", such as the door
of the factory that made them, and which doors and building sites show meanwhile.

A ship sails a route of poses instead of a straight line (`ship_route`): it backs out of its
berth to the berth's approach point, turns toward where it is going through the 15-degree
headings, glides to the new berth's approach point, turns to the berth's heading and slides in
nose-first. Its cargo rides in the hold sections, turning with it.

On the pixel table ships never turn (`Sprite.sideways`): a ship slides straight out of its berth to
the strait's passage row, along it, and straight into the new berth, facing east all the way. A
ship anchored across its way slides aside while it passes and back again (`make_way`). There,
pieces move in whole logical pixels, so every frame stays on the pixel grid."""

from __future__ import annotations

import math
import tkinter as tk
from dataclasses import dataclass, replace
from typing import Callable, Collection, NamedTuple, Optional, Sequence

from ..containers import Bag
from ..events import Built, CashPaid, ContainersMoved, Event, ShipMoved
from ..interact.flow_run import CardAction
from ..interact.pieces import Token, container, ship_token
from ..state import Side
from ..zones import SUPPLY, Piece, ZoneId, ZoneKind, dock, purse
from .geometry import Point, heading_to, rotate
from .photo_layout import HEADINGS, OVERLAY_SIZES
from .places import CRATE_OUT, SITE_DONE, Places
from .sprites import Layer, Sprite

FRAME_MS = 16
MAX_ANIMATION_MS = 600
SHIP_ANIMATION_MS = 1600  # a sail turns and docks, so it may take longer, so the next move waits for it
HUMAN_ANIMATION_MS = 350
HUMAN_SHIP_MS = 1100
TURN_COST = 0.6  # table units of travel that one degree of turning takes as long as


class Pose(NamedTuple):
    x: float
    y: float
    heading: float


def snap(heading: float) -> int:
    """The nearest prepared heading."""
    step = HEADINGS[1] - HEADINGS[0]
    return int(round(heading / step) * step) % 360


def _turn_between(a: float, b: float) -> float:
    """The signed shortest turn from heading a to heading b, in degrees."""
    return (b - a + 180) % 360 - 180


def ship_route(start: Pose, start_approach: Point, end: Pose, end_approach: Point,
               sideways: bool = False) -> tuple[Pose, ...]:
    """Keyframes: back out of the old berth, turn toward the new one, glide to its approach
    point, turn to the berth's heading and slide in nose-first. Steps that go nowhere are dropped.
    `sideways`: the heading never changes (out, along, in)."""
    if sideways:
        route = [start]
        for x, y in (start_approach, end_approach, (end.x, end.y)):
            if math.dist((route[-1].x, route[-1].y), (x, y)) > 0.5:
                route.append(Pose(x, y, start.heading))
        return tuple(route)
    route = [start]

    def go(pose: Pose) -> None:
        last = route[-1]
        if math.dist((last.x, last.y), (pose.x, pose.y)) > 0.5 or abs(_turn_between(last.heading, pose.heading)) > 0.5:
            route.append(pose)

    go(Pose(*start_approach, start.heading))
    here = route[-1]
    if math.dist((here.x, here.y), end_approach) > 0.5:
        bearing = heading_to((here.x, here.y), end_approach)
        go(Pose(here.x, here.y, bearing))
        go(Pose(*end_approach, bearing))
    go(Pose(*end_approach, end.heading))
    go(end)
    return tuple(route)


def route_times(route: Sequence[Pose]) -> list[float]:
    """When (0..1) a ship following the route by distance and turning reaches each keyframe."""
    costs = [math.dist((a.x, a.y), (b.x, b.y)) + TURN_COST * abs(_turn_between(a.heading, b.heading))
             for a, b in zip(route, route[1:])]
    total = sum(costs) or 1.0
    times, done = [0.0], 0.0
    for cost in costs:
        done += cost
        times.append(done / total)
    return times


def pose_at(route: Sequence[Pose], t: float, times: Sequence[float] = ()) -> Pose:
    """The pose `t` (0..1) of the way along the route, by distance and turning, or, with `times`,
    reaching keyframe k at times[k]."""
    if times:
        if t <= times[0]:
            return route[0]
        for (a, b), (ta, tb) in zip(zip(route, route[1:]), zip(times, times[1:])):
            if t <= tb:
                f = (t - ta) / (tb - ta) if tb > ta else 1.0
                return Pose(a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f, a.heading)
        return route[-1]
    if len(route) == 1 or t <= 0:
        return route[0]
    costs = [math.dist((a.x, a.y), (b.x, b.y)) + TURN_COST * abs(_turn_between(a.heading, b.heading))
             for a, b in zip(route, route[1:])]
    goal = t * sum(costs)
    for (a, b), cost in zip(zip(route, route[1:]), costs):
        if goal <= cost and cost > 0:
            f = goal / cost
            return Pose(a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f,
                        (a.heading + _turn_between(a.heading, b.heading) * f) % 360)
        goal -= cost
    return route[-1]


@dataclass(frozen=True)
class Tween:
    start: Point                    # table units
    end: Point
    sprite: Optional[int] = None    # index into the new drawing's sprites
    ghost: Optional[Sprite] = None  # or a sprite drawn only for the flight
    route: tuple[Pose, ...] = ()    # a ship's route (start and end are its first and last poses)
    offset: Point = (0.0, 0.0)      # where a rider sits on the ship, in the ship's frame
    spin: int = 0                   # a rider's angle relative to the ship's heading
    times: tuple[float, ...] = ()   # when the route reaches each pose (else by distance)
    window: tuple[float, float] = (0.0, 1.0)    # the part of the animation it moves in, and it waits before and after
    shows: tuple[float, float] = (0.0, 1.0)     # the part it is seen in (a piece of the drawing stays from then on)
    waits: Optional[Sprite] = None              # how it looked before it set off, if not as it looks now

    def progress(self, t: float) -> float:
        """How far along its way it is when `t` of the whole animation has passed."""
        since, until = self.window
        return _ease(min(1.0, max(0.0, (t - since) / (until - since))))

    def at(self, t: float) -> tuple[float, float, Optional[int]]:
        """Position and (for a ship or its cargo) the prepared angle at t."""
        if not self.route:
            return self.start[0] + (self.end[0] - self.start[0]) * t, self.start[1] + (self.end[1] - self.start[1]) * t, None
        pose = pose_at(self.route, t, self.times)
        heading = snap(pose.heading)
        dx, dy = rotate(*self.offset, heading)
        return pose.x + dx, pose.y + dy, (heading + self.spin) % 360


PAYMENT = ("bill-01", *OVERLAY_SIZES["bill-01"])   # what flies with a payment: asset, w, h


LANDED = 0.72         # a ship that has business where it goes is there after this share of the animation
STAGGER = 0.3         # goods moved together set off one after another, over this share of their time


def plan(events: Sequence[Event], before: Sequence[Sprite], after: Sequence[Sprite],
         skip: Collection[tuple[ZoneId, ZoneId]] = (), payment: tuple[str, int, int] = PAYMENT, places=None) -> list[Tween]:
    """Tweens for the events. Moves in `skip` (src, dst) were already made by hand on screen.
    `payment` is the scene's picture of money in flight, and `places` knows the pixel table's doors and sites."""
    claimed: set[int] = set()
    sails = [e for e in events if isinstance(e, ShipMoved) and (e.src, e.dst) not in skip]
    business = any(isinstance(e, ContainersMoved) or isinstance(e, CashPaid) and e.amount > 0 for e in events)
    landed = LANDED if sails and business else 1.0
    then = (landed, 1.0) if sails and business else (0.0, 1.0)
    goods: list[Tween] = []
    made: list[tuple[int, str]] = []
    for event in events:
        match event:
            case ContainersMoved(src=src, dst=dst, bag=bag) if (src, dst) not in skip:
                tweens = []
                for color, n in bag.items:
                    found = _slides(container(color), src, dst, n, before, after, claimed, places)
                    if src == SUPPLY and any(t.route for t in found):
                        made.append((dst.owner, color.value))
                    tweens += found
                goods += _in_turn(tweens, (CRATE_OUT, 1.0) if made else then)
            case Built(piece=piece, color=color, dst=dst) if (SUPPLY, dst) not in skip:
                token = Token(piece, color)
                goods += _slides(token, SUPPLY, dst, 1, before, after, claimed) if places is None else \
                    _rises(token, dst, places.site(event), before, after, claimed)
            case CashPaid(payer=payer, payee=payee, amount=amount) if amount > 0:
                goods += [replace(t, window=then, shows=then) for t in _payment(payer, payee, before, after, payment, places, events)]
    ships: list[Tween] = []
    for event in sails:
        ships += [replace(t, window=(0.0, landed)) for t in _sail(event.owner, before, after, claimed)]
        ships += _fittings(event.owner, before, after, claimed, landed)
    doors = [] if places is None else [_picture(p) for p in places.doors(made)]
    sites = [] if places is None or skip else [_picture(p) for p in places.sites(events)]
    return ships + doors + goods + sites


def made_in_flow(flow, before: Sequence[Sprite]) -> tuple[Event, ...]:
    """What the latest step of a running flow did: new goods to price, a sail, containers moved, and the money for it.
    `unseen` drops what the last drawing showed."""
    if flow is None:
        return ()
    found: list[Event] = []
    me, was, now = flow.me, flow.view.state.players, flow.preview.players
    for zone, bag in flow.draft.staged.items():
        if zone.kind is ZoneKind.IN_HAND and zone.key is Side.FACTORY and flow.flow.action is CardAction.PRODUCE \
                and not any(s.zone == zone and s.token is not None for s in before):
            found.append(ContainersMoved(SUPPLY, zone, Bag.of(bag)))
    berths = [dock(p.ship.location, p.ship.harbor_owner) for p in (was[me], now[me])]
    if berths[0] != berths[1]:
        found.append(ShipMoved(me, *berths))
    step = flow._history[-1] if flow._history else ("",)
    count = sum(n if dst is None else 1 for *_, dst, n in step[1]) if step[0] == "group" else step[0] == "place"
    moved = [g for g in flow.draft.gestures[-count:] if g.token.piece is Piece.CONTAINER] if count else []
    found += [ContainersMoved(g.src, g.dst, Bag.of({g.token.color: g.count})) for g in moved]
    if any(isinstance(e, ContainersMoved) and e.src == SUPPLY for e in found) or any(
            sum(s.zone == g.src and s.token == g.token for s in before) > flow.draft.held(g.src)[g.token.color] for g in moved):
        found += [CashPaid(purse(me), purse(p.index), p.cash - was[p.index].cash) for p in now
                  if p.index != me and p.cash > was[p.index].cash]
    return tuple(found)


def unseen(events: Sequence[Event], before: Sequence[Sprite], after: Sequence[Sprite]) -> list[Event]:
    """The events, less what the drawing before them showed already: goods that lie where they went, a ship at its
    new berth, money both sides have counted, a building that stands."""
    def look(zone: ZoneId, sprites: Sequence[Sprite], token: Optional[Token] = None) -> list[tuple]:
        return sorted((s.x, s.y, s.asset or "", s.text) for s in sprites if s.zone == zone and (token is None or s.token in (token, None)))

    def changed(zone: ZoneId, token: Optional[Token] = None) -> bool:
        return look(zone, before, token) != look(zone, after, token)

    def berth(owner: int, sprites: Sequence[Sprite]) -> Optional[tuple]:
        return next(((s.x, s.y, s.angle) for s in sprites if s.token == ship_token(owner)), None)

    def fresh(src: ZoneId, dst: ZoneId, token: Token, n: int) -> int:
        """How many of n containers were not seen moving: as many as left the one place or came to the other."""
        if not changed(dst, token) and (src == SUPPLY or not changed(src, token)):
            return 0
        there = [sum(s.zone == zone and s.token == token for s in sprites) for zone in (src, dst) for sprites in (before, after)]
        moved = max(there[3] - there[2], there[0] - there[1] if src != SUPPLY else 0)
        return min(n, moved) if moved > 0 else 0

    found: list[Event] = []
    for event in events:
        match event:
            case ContainersMoved(src=src, dst=dst, bag=bag):
                trays = {s.zone for s in before if s.token is not None and s.zone is not None and s.zone.owner == dst.owner
                         and s.zone.kind is ZoneKind.IN_HAND} - {dst} if src == SUPPLY else ()
                for start in trays or (src,):               # new goods in the tray have left their factory already
                    left = {color: n for color, count in bag.items if (n := fresh(start, dst, container(color), count))}
                    if left:
                        found.append(ContainersMoved(start, dst, Bag.of(left)))
            case ShipMoved(owner=owner):
                if berth(owner, before) != berth(owner, after):
                    found.append(event)
            case CashPaid(payer=payer, payee=payee):
                drawn = [zone for zone in (payer, payee) if zone != SUPPLY and (look(zone, before) or look(zone, after))]
                if all(changed(zone) for zone in drawn):
                    found.append(event)
            case Built(piece=piece, color=color, dst=dst):
                if changed(dst, Token(piece, color)):
                    found.append(event)
            case _:
                found.append(event)
    return found


def play_events(app, events: Sequence[Event], before: Sequence[Sprite], after: Sequence[Sprite],
                skip: Collection[tuple[ZoneId, ZoneId]], duration_ms: int, ship_ms: int) -> None:
    """Shows what happened on the table the window has just drawn. A running flow's steps come with no duration of
    their own."""
    laid_out = app.session.flow is not None and not duration_ms
    if laid_out and app.delay.get() > 0:
        duration_ms = HUMAN_ANIMATION_MS
    places = Places(app.scene, app.drawn_state) if app.skin.art else None
    steps = [e for e in made_in_flow(app.session.flow, before) if e not in events]     # of an action begun as another ended
    events = [e for e in unseen([*events, *steps], before, after) if not (isinstance(e, ShipMoved) and (e.src, e.dst) in skip)]
    tweens = plan(events, before, after, skip, getattr(app.scene, "payment", PAYMENT), places)
    sails = any(isinstance(event, ShipMoved) for event in events)
    app.animator.play(tweens, ship_ms if sails else duration_ms)


def _picture(prop) -> Tween:
    return _still(Sprite(*prop.at, prop.w, prop.h, Layer.LABEL, prop.asset), prop.shows)


def _still(sprite: Sprite, shows: tuple[float, float]) -> Tween:
    """A picture that only shows for a while."""
    return Tween((sprite.x, sprite.y), (sprite.x, sprite.y), ghost=sprite, shows=shows)


def _in_turn(tweens: list[Tween], window: tuple[float, float]) -> list[Tween]:
    """The tweens setting off one after another within the window."""
    since, until = window
    step = STAGGER * (until - since) / max(1, len(tweens) - 1)
    last = step * (len(tweens) - 1)
    found = []
    for k, t in enumerate(tweens):
        leaves = since + k * step
        if t.waits is not None and leaves > 0:
            found.append(_still(t.waits, (0.0, leaves)))
        waiting = t.waits is None and not t.route
        found.append(replace(t, window=(leaves, until - last + k * step), shows=(0.0 if waiting else leaves, 1.0)))
    return found


def _slides(token: Token, src: ZoneId, dst: ZoneId, n: int, before: Sequence[Sprite],
            after: Sequence[Sprite], claimed: set[int], places=None) -> list[Tween]:
    starts = [s for s in before if s.zone == src and s.token == token]
    ends = [k for k, s in enumerate(after) if s.zone == dst and s.token == token and k not in claimed]
    pile = None
    if ends and places is not None and places.stacked(dst):
        pile, ends = (after[ends[0]].x, after[ends[0]].y), []
    from_supply = places is not None and src == SUPPLY
    middle = places.middle(src) if places is not None and not starts else None
    if not starts and middle is None and not from_supply:
        return []
    tweens = []
    for k in range(min(n, len(ends))):
        index = ends[-1 - k]
        claimed.add(index)
        end = after[index].x, after[index].y
        way = places.way(src, dst, token.color.value, end) if from_supply else None
        if way is not None:
            tweens.append(Tween(way[0], end, sprite=index, route=tuple(Pose(x, y, 0) for x, y in way)))
        elif starts or middle is not None:
            start = starts[max(0, len(starts) - 1 - k)] if starts else None
            tweens.append(Tween((start.x, start.y) if start else middle, end, sprite=index,
                                waits=start if start and start.asset != after[index].asset else None))
    goal = pile or (places.middle(dst) if places is not None else None)
    if goal is not None and starts and starts[0].asset:  # a place too full to draw them all: they are seen going in
        for k in range(len(tweens), min(n, len(starts))):
            start = starts[len(starts) - 1 - k]
            tweens.append(Tween((start.x, start.y), goal, ghost=start))
    return tweens


def _rises(token: Token, dst: ZoneId, site: Point, before: Sequence[Sprite], after: Sequence[Sprite],
           claimed: set[int]) -> list[Tween]:
    """A new building stands on its plot once the sheets around the site are up."""
    def here(s: Sprite) -> bool:
        return math.dist((s.x, s.y), site) < 6 and s.w < 60 and bool(s.asset)
    new = next((k for k, s in enumerate(after) if s.zone == dst and s.token == token and here(s)), None)
    if new is None:
        return []
    claimed.add(new)
    spot = after[new].x, after[new].y
    plot = [_still(s, (0.0, SITE_DONE)) for s in before if here(s) and s.token is None]
    return [*plot, Tween(spot, spot, sprite=new, shows=(SITE_DONE, 1.0))]


def _fittings(owner: int, before: Sequence[Sprite], after: Sequence[Sprite], claimed: set[int], landed: float) -> list[Tween]:
    """The gangway and lines at a ship's new berth show once it is there."""
    end = next((s for s in after if s.token == ship_token(owner)), None)
    known = {s.asset for s in before}
    if end is None or not end.sideways:
        return []
    found = []
    for k, s in enumerate(after):
        if s.asset and s.asset not in known and k not in claimed and s.token is None and s.zone is None and s.carrier is None \
                and abs(s.x - end.x) < end.w / 2 + 8 and abs(s.y - end.y) < end.h / 2 + 12:
            found.append(Tween((s.x, s.y), (s.x, s.y), sprite=k, shows=(landed, 1.0)))
    return found


def _sail(owner: int, before: Sequence[Sprite], after: Sequence[Sprite], claimed: set[int]) -> list[Tween]:
    """The ship's route from its old berth to its new one. The cargo rides along in its sections."""
    ship = ship_token(owner)
    old = next((s for s in before if s.token == ship), None)
    new = next((k for k, s in enumerate(after) if s.token == ship), None)
    if old is None or new is None:
        return []
    end = after[new]
    route = ship_route(Pose(old.x, old.y, old.angle), old.approach or (old.x, old.y),
                       Pose(end.x, end.y, end.angle), end.approach or (end.x, end.y), sideways=end.sideways)
    tweens = [Tween((old.x, old.y), (end.x, end.y), sprite=new, route=route)]
    claimed.add(new)
    tweens += _riders(ship, end, route, (), after, claimed)
    if end.sideways:
        tweens += make_way(new, route, after, claimed)
    return tweens


def _riders(ship: Token, end: Sprite, route: tuple[Pose, ...], times: tuple[float, ...], after: Sequence[Sprite],
            claimed: set[int]) -> list[Tween]:
    """The ship's cargo, riding in its holds along the route."""
    tweens = []
    for k, rider in enumerate(after):
        if rider.carrier == ship and k not in claimed:
            claimed.add(k)
            offset = rotate(rider.x - end.x, rider.y - end.y, -end.angle)
            tweens.append(Tween((route[0].x + offset[0], route[0].y + offset[1]), (rider.x, rider.y), sprite=k,
                                route=route, offset=offset, spin=(rider.angle - end.angle) % 360, times=times))
    return tweens


MAKE_WAY_GAP = 3        # logical pixels between a ship that made way and the one passing
MAKE_WAY_LEAD = 0.08    # how much sooner it starts moving aside (and later back), as a share of the sail


def make_way(mover: int, route: tuple[Pose, ...], after: Sequence[Sprite], claimed: set[int],
             width: float = 640) -> list[Tween]:
    """Ships whose place a sailing ship slides across (out of a berth or into one, across the
    anchorage) slide aside sideways for that while, then back to their places."""
    sailing = after[mover]
    times = route_times(route)
    tweens = []
    for k, other in enumerate(after):
        if k == mover or k in claimed or not other.sideways or other.token is None:
            continue
        reach_x, reach_y = (other.w + sailing.w) / 2, (other.h + sailing.h) / 2
        crossing = []           # (t, x) where the sailing hull overlaps this one
        for (a, b), (ta, tb) in zip(zip(route, route[1:]), zip(times, times[1:])):
            for f in (i / 40 for i in range(41)):
                x, y = a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f
                if abs(x - other.x) < reach_x and abs(y - other.y) < reach_y:
                    crossing.append((ta + (tb - ta) * f, x))
        if not crossing:
            continue
        side = 1 if other.x >= crossing[0][1] else -1
        aside = other.x + side * (reach_x + MAKE_WAY_GAP)
        if not other.w / 2 <= aside <= width - other.w / 2:      # no room that way: the other way
            aside = other.x - side * (reach_x + MAKE_WAY_GAP)
        t0 = max(0.0, min(t for t, _ in crossing) - MAKE_WAY_LEAD)
        t1 = min(1.0, max(t for t, _ in crossing) + MAKE_WAY_LEAD)
        here, away = Pose(other.x, other.y, 0), Pose(aside, other.y, 0)
        path = (here, here, away, away, here, here)
        when = (0.0, max(0.0, t0 - MAKE_WAY_LEAD), t0, t1, min(1.0, t1 + MAKE_WAY_LEAD), 1.0)
        claimed.add(k)
        tweens.append(Tween((other.x, other.y), (other.x, other.y), sprite=k, route=path, times=when))
        tweens += _riders(other.token, other, path, when, after, claimed)
    return tweens


def _payment(payer: ZoneId, payee: ZoneId, before: Sequence[Sprite], after: Sequence[Sprite],
             payment: tuple[str, int, int] = PAYMENT, places=None, events: Sequence[Event] = ()) -> list[Tween]:
    if places is not None and SUPPLY in (payer, payee):
        till = places.till(payee if payer == SUPPLY else payer, events)
        start = till if payer == SUPPLY else _anchor(payer, before)
        end = till if payee == SUPPLY else _anchor(payee, after)
    else:
        start = _anchor(payer, before) or _anchor(payer, after) or (places and places.middle(payer))
        end = _anchor(payee, after) or _anchor(payee, before) or (places and places.middle(payee))
    if start is None or end is None or start == end:
        return []
    asset, w, h = payment
    return [Tween(start, end, ghost=Sprite(*start, w, h, Layer.LABEL, asset))]


def _anchor(zone: ZoneId, sprites: Sequence[Sprite]) -> Optional[Point]:
    found = next((s for s in sprites if s.zone == zone), None)
    return None if found is None else (found.x, found.y)


@dataclass
class _Motion:
    items: list[int]
    tween: Tween
    sprite: Optional[Sprite]   # re-imaged when its angle changes
    at: Point                  # where the items are now, table units
    angle: Optional[int]
    hidden: bool = False


class Animator:
    """Plays tweens on the canvas a renderer drew. A new drawing or a new play cancels the last."""

    def __init__(self, renderer):
        self.renderer = renderer
        self.after_id: Optional[str] = None
        self.running: list[_Motion] = []
        self.ghosts: list[int] = []
        self.done: Optional[Callable[[], None]] = None
        self.images: list = []  # PhotoImages in use, kept alive

    @property
    def canvas(self) -> tk.Canvas:
        return self.renderer.canvas

    def play(self, tweens: Sequence[Tween], duration_ms: int, done: Optional[Callable[[], None]] = None) -> None:
        self.finish()
        if duration_ms <= 0 or not tweens:
            if done:
                done()
            return
        self.done = done
        for tween in tweens:
            if tween.ghost is not None:
                items = self.renderer.draw_sprite(replace(tween.ghost, x=tween.start[0], y=tween.start[1]))
                self.ghosts += items
                motion = _Motion(items, tween, None, tween.start, None)
            else:
                sprite = self.renderer.sprites[tween.sprite]
                items = self.renderer.items[tween.sprite]
                motion = _Motion(items, tween, sprite if sprite.asset else None, (sprite.x, sprite.y), sprite.angle)
            self.running.append(motion)
            for item in items:
                self.canvas.tag_raise(item)
            self._set(motion, 0.0)
        self._step(0, max(1, duration_ms // FRAME_MS))

    def glide(self, items: list[int], start: Point, end: Point, duration_ms: int,
              done: Optional[Callable[[], None]] = None) -> None:
        """Moves canvas items that are at `start` to `end`."""
        self.finish()
        self.done = done
        tween = Tween(start, end)
        self.running.append(_Motion(items, tween, None, start, None))
        self._step(0, max(1, duration_ms // FRAME_MS))

    def _set(self, motion: _Motion, t: float) -> None:
        """Puts a motion's items where they are when `t` of the animation has passed."""
        since, until = motion.tween.shows
        hidden = t < since or t > until
        if hidden != motion.hidden:
            motion.hidden = hidden
            for item in motion.items:
                self.canvas.itemconfigure(item, state="hidden" if hidden else "normal")
        x, y, angle = motion.tween.at(motion.tween.progress(t))
        s = self.renderer.scale
        if getattr(self.renderer.images, "pixel_exact", False):     # whole logical pixels only
            x, y = motion.at[0] + round(x - motion.at[0]), motion.at[1] + round(y - motion.at[1])
        for item in motion.items:
            self.canvas.move(item, (x - motion.at[0]) * s, (y - motion.at[1]) * s)
        motion.at = (x, y)
        if angle is not None and angle != motion.angle and motion.sprite is not None:
            image = self.renderer.image_for(motion.sprite, angle)
            if image is not None:
                self.images.append(image)
                self.canvas.itemconfigure(motion.items[0], image=image)
            motion.angle = angle

    def _step(self, frame: int, frames: int) -> None:
        t = min(frames, frame + 1) / frames
        for motion in self.running:
            self._set(motion, t)
        if frame + 1 >= frames:
            self.after_id = None
            self.finish()
            return
        self.after_id = self.canvas.after(FRAME_MS, self._step, frame + 1, frames)

    def finish(self) -> None:
        """Ends the current animation at once, with every piece in its final place."""
        if self.after_id is not None:
            self.canvas.after_cancel(self.after_id)
            self.after_id = None
        for motion in self.running:
            self._set(motion, 1.0)
        for item in self.ghosts:
            self.canvas.delete(item)
        self.ghosts, self.running, self.images = [], [], []
        done, self.done = self.done, None
        if done:
            done()

    def forget(self) -> None:
        """The canvas was redrawn: drop the running animation without touching it."""
        if self.after_id is not None:
            self.canvas.after_cancel(self.after_id)
        self.after_id, self.running, self.ghosts, self.done, self.images = None, [], [], None, []


def _ease(t: float) -> float:
    return t * t * (3 - 2 * t)
