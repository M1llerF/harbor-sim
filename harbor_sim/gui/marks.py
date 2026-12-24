"""Marks on the table that show what a turn did: whose board acted, numbered dotted trails from where pieces
left to where they went, and what everyone's money changed by.

One picture on the table's 640 x 360 grid, made from the turn's recap (interact/recap.py). The numbers are the
same as in the strip's recap. Only what is new since the last Next is marked: one move, or a whole turn if
turns are shown whole."""

from __future__ import annotations

from collections import Counter
from typing import Optional

import numpy as np

from ..zones import SUPPLY, Piece, ZoneId, ZoneKind, purse
from . import lettering
from .art_layout import SHIP_H, SHIP_L
from .geometry import Rect
from .outlines import CLEAR, Mark, paint
from .pixels import photo
from .talk import PLATE
from .tools.pixel.art.master import MASTER

DOT, GAP = 2, 5                    # a trail's dots and their spacing
SHORT = 16                         # places nearer than this need no trail
BUILDINGS = {ZoneKind.FACTORY_TRACK: Piece.FACTORY, ZoneKind.WAREHOUSE_TRACK: Piece.WAREHOUSE}


def number_plate(number: int, colour: str) -> np.ndarray:
    a = np.zeros((11, 9, 4), np.uint8)
    a[1:-1, :] = a[:, 1:-1] = (*MASTER["ink"], 255)
    a[1:-1, 1:-1] = (*MASTER[PLATE[colour]], 255)
    digit = str(number)
    lettering.stamp(a, digit, (9 - lettering.width(digit)) // 2, 2, MASTER["white"])
    return a


class TurnMarks:
    def __init__(self, app):
        self.app = app
        self.key = None
        self.image = None
        self.at = (0, 0)

    def place(self) -> None:
        """Draws the marks for the turn being shown, after every redraw of the table."""
        app = self.app
        app.canvas.delete("marks")
        recap, session = app.recap, app.session
        at_controls = session.human if session is not None and session.shared and not session.over else None
        if recap is None and at_controls is None or app.scene is None or app.drawn_state is None:
            return
        if recap is None:                        # several people at one screen: whose board it is about
            first, key = 0, (at_controls, app.renderer.scale)
        else:
            first = app.fresh if app.holding else max(0, len(recap.steps) - 1)     # what has not been seen yet
            key = (id(recap), len(recap.steps), first, app.holding, app.renderer.scale)
        if key != self.key:
            self.key, self.image = key, None
            picture = self._paint(recap, first) if recap is not None else self._framed(at_controls)
            seen = np.argwhere(picture[..., 3])
            if len(seen):
                (y0, x0), (y1, x1) = seen.min(0), seen.max(0) + 1
                self.image, self.at = photo(app.root, picture[y0:y1, x0:x1], int(app.renderer.scale)), (int(x0), int(y0))
        if self.image is not None:
            app.canvas.create_image(*app.renderer.to_canvas(*self.at), image=self.image, anchor="nw", tags=("marks",))

    def _framed(self, seat: int) -> np.ndarray:
        """The frame round a seat's company panel, on an empty picture of the table."""
        app, size = self.app, self.app.scene.size
        a = np.zeros((*size[::-1], 4), np.uint8)
        for panel in app.renderer.shapes.places([purse(seat)], app.drawn_state):
            for _, picture, x, y in paint([Mark("active", panel)], app.renderer.keep, size):
                put(a, picture, x, y)
        return a

    def _paint(self, recap, first: int) -> np.ndarray:
        app, scene = self.app, self.app.scene
        a = self._framed(recap.seat)
        players = app.session.committed.players
        colour = players[recap.seat].color.value
        keep = app.renderer.keep.copy()              # (numbers join it, so none covers another)
        money: Counter = Counter()
        for number, step in list(enumerate(recap.steps, start=1))[first:]:
            for seat, change in step.money.items():
                money[seat] += change
            spots = self._trails(a, step, players[step.seat].color.value, keep)
            if spots:
                plate = number_plate(number, colour)
                (h, w), (H, W) = plate.shape[:2], keep.shape
                spots = [(min(max(0, x), W - w), min(max(0, y), H - h)) for x, y in spots]
                x, y = min(spots, key=lambda at: np.count_nonzero(keep[at[1]:at[1] + h, at[0]:at[0] + w]))
                put(a, plate, x, y)
                keep[y:y + h, x:x + w] = CLEAR
        for seat, change in money.items():
            if change:
                self._money(a, seat, change)
        return a

    def _trails(self, a: np.ndarray, step, colour: str, keep: np.ndarray) -> list[tuple[int, int]]:
        """Draws a step's trails, from the edge of one place to the edge of the other and under what is to
        `keep` in sight. Returns where its number may stand (its top left corner), best first."""
        scene, spots = self.app.scene, []
        pairs = [(self._place(src, step.after if src.kind is ZoneKind.SHIP else step.before) if src != SUPPLY else None,
                  self._place(dst, step.after)) for src, dst in step.trails]     # cargo leaves the ship where it now lies
        if step.sailed:
            berths = [scene.ship_place(state, step.seat)[2:] for state in (step.before, step.after)]
            pairs.append(tuple(Rect(x, y, x + SHIP_L, y + SHIP_H) for x, y in berths))
        for start, end in pairs:
            if end is None:
                continue
            if start is None or start == end:
                spots += beside(end)
                continue
            p, q = leave(start, end.center), leave(end, start.center)
            if np.hypot(q[0] - p[0], q[1] - p[1]) >= SHORT and not start.contains(*q):
                trail(a, p, q, MASTER[PLATE[colour]], keep)
                spots += [(round(p[0] + (q[0] - p[0]) * k / 8) - 4, round(p[1] + (q[1] - p[1]) * k / 8) - 5 + aside)
                          for aside in (0, -10, 10) for k in (4, 3, 5, 2, 6)]        # (on the trail, or close to it)
            else:
                spots += beside(end)
        return spots

    def _place(self, zone: ZoneId, state) -> Optional[Rect]:
        """A zone's place, or that of the newest building on a track."""
        if zone.kind in BUILDINGS:
            built = [s for s in self.app.renderer.sprites if s.zone == zone and s.token is not None
                     and s.token.piece is BUILDINGS[zone.kind]]
            if built:
                return built[-1].rect
        if zone.kind in (ZoneKind.PURSE, ZoneKind.IN_HAND):
            return None
        return self.app.scene.rect_of(zone, state)

    def _money(self, a: np.ndarray, seat: int, change: int) -> None:
        """What a player's money changed by, on a plate left of the amount."""
        scene, state = self.app.scene, self.app.drawn_state
        rect = scene.rect_of(purse(seat), state)
        words = f"{'+' if change > 0 else '-'}${abs(change)}"
        w = lettering.width(words) + 6
        plate = np.zeros((13, w, 4), np.uint8)
        plate[1:-1, :] = plate[:, 1:-1] = (*MASTER["ink"], 255)
        plate[1:-1, 1:-1] = (*MASTER["green_dk" if change > 0 else "red"], 255)
        lettering.stamp(plate, words, 3, 3, MASTER["white"])
        amount = 12 * len(f"${state.players[seat].cash}")
        put(a, plate, round(rect.x1) - 6 - amount - w, round(rect.y0) + 3)


def put(a: np.ndarray, picture: np.ndarray, x: int, y: int) -> None:
    h, w = picture.shape[:2]
    x, y = min(max(0, x), a.shape[1] - w), min(max(0, y), a.shape[0] - h)
    seen = picture[..., 3] > 0
    a[y:y + h, x:x + w][seen] = picture[seen]


def leave(rect: Rect, toward) -> tuple[float, float]:
    """Where the line from a rect's middle toward a point crosses its edge."""
    (cx, cy), (tx, ty) = rect.center, toward
    dx, dy = tx - cx, ty - cy
    reach = [half / abs(d) for half, d in ((rect.w / 2 + 1, dx), (rect.h / 2 + 1, dy)) if d]
    t = min([1.0, *reach])
    return cx + dx * t, cy + dy * t


def beside(rect: Rect) -> list[tuple[int, int]]:
    """Where a number may stand at a place: in its corners, or just outside it."""
    x0, y0, x1, y1 = (round(v) for v in (rect.x0, rect.y0, rect.x1, rect.y1))
    return [(x1 - 10, y0 + 2), (x1 - 10, y1 - 13), (x0 + 2, y1 - 13), (x1 + 1, y0), (x0 - 10, y0), (x1 - 10, y0 - 12), (x1 - 10, y1 + 1)]


def trail(a: np.ndarray, start, end, colour, keep: np.ndarray) -> None:
    """Dots from start to end with an arrow head, in the player's colour on an ink edge."""
    (x0, y0), (x1, y1) = start, end
    length = max(1.0, float(np.hypot(x1 - x0, y1 - y0)))
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    stop = max(0.0, length - 8)
    ink = np.zeros(a.shape[:2], bool)
    for d in np.arange(0, stop, GAP):
        x, y = round(x0 + ux * d), round(y0 + uy * d)
        ink[max(0, y):y + DOT, max(0, x):x + DOT] = True
    yy, xx = np.mgrid[0:a.shape[0], 0:a.shape[1]]
    along, across = (xx - x1) * ux + (yy - y1) * uy, (xx - x1) * -uy + (yy - y1) * ux
    ink |= (along <= 0) & (along > -8) & (np.abs(across) <= -along * 0.7)      # the head
    edge = ink.copy()
    for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0)):
        edge |= np.roll(ink, (dy, dx), (0, 1))
    edge &= keep[:edge.shape[0], :edge.shape[1]] < CLEAR
    ink &= edge
    a[edge] = (*MASTER["ink"], 255)
    a[ink] = (*colour, 255)
