"""What became of a deal, as a small contract in the water at a company's quay: stamped when it was kept, torn in two
when it was broken, yellowed and faded when its time ran out.

`Paper.show(speaker, other, kind)` plays one, about a second long, at the harbor of the company that kept or broke its
word. It lies in the berth where no ship ever comes, so it covers no crate, price or number, and it takes no clicks.
One plays at a time, and a few more wait. While the game waits for Next its last picture stays, and with the small life
switched off that picture is all there is. Two rivals only get it for a broken word.

A paper bears the seals of both companies, and the tear runs between them. `frames` is pure: the pictures of one kind at 1x."""

from __future__ import annotations

import random
from functools import lru_cache
from typing import NamedTuple, Optional

import numpy as np

from .pixels import photo, pixels
from .tools.pixel.art import board_layout as bl
from .tools.pixel.art import table as at
from .tools.pixel.art.container_island import dilate
from .tools.pixel.art.emblems import COLOURS, EMBLEMS, emblem_map
from .tools.pixel.art.master import MASTER
from .tools.pixel.art.ship import L as SHIP_L

KEPT, BROKEN, EXPIRED, LAPSED = "kept", "broken", "expired", "lapsed"
W, H = SHIP_L, 27                      # a picture: as wide as a berth, and from above the quay's edge to its far side
RISE = 8                               # how many rows of it are above the berth
PAPER_W, PAPER_H = 21, 17
LEFT, TOP = (W - PAPER_W) // 2, RISE + 1
WATERLINE = RISE + 17                  # what sinks below this row is out of sight
VARIANTS = 6
STILL_MS = 1400                        # how long a picture stays that does not move
EMPTY_BERTH = 1                        # with four players or fewer no ship ever comes here (art_layout.berth_index)
QUEUE = 2                              # how many may wait for their turn

TEARS = ((0, 1, 1, 0, -1, -1, 0, 1, 2, 1, 0, 0, -1, -2, -1, 0, 0), (0, -1, 0, 1, 2, 1, 0, 0, -1, 0, 1, 1, 0, -1, -1, 0, 1),
         (1, 1, 0, -1, 0, 0, 1, 0, -1, -2, -1, 0, 1, 1, 0, 0, -1))
STAMP = ("...kkk...", "..kwuuk..", "..kuuuk..", "...kuk...", "...kuk...", ".kkkukkk.", "kwuuuuudk", "kddddddDk", "kkkkkkkkk")
TICK = ("........g", ".......gg", "......ggg", "g....ggg.", "gg..ggg..", "ggggg....", ".ggg.....", "..g......")
SPLASH = (("..f...f..", "f..f.f..f"), ("f...f...f", ".f.....f."), ("f.......f", "........."))
FADED = ({"white": "sand_lt"}, {"white": "sand", "grey2": "sand_dk", "ink": "wood_dk"},
         {"white": "sand_dk", "grey2": "sand_wet", "ink": "wood"})


class Frame(NamedTuple):
    ms: int
    picture: np.ndarray


def _put(a: np.ndarray, part: np.ndarray, x: int, y: int) -> None:
    """Lays one picture on another, cut at its edges."""
    h, w = part.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(a.shape[1], x + w), min(a.shape[0], y + h)
    if x0 < x1 and y0 < y1:
        part = part[y0 - y:y1 - y, x0 - x:x1 - x]
        seen = part[..., 3] > 0
        a[y0:y1, x0:x1][seen] = part[seen]


def _stage() -> np.ndarray:
    return np.zeros((H, W, 4), np.uint8)


def _seal(colour: str) -> np.ndarray:
    """A company's emblem on its colour, 8 x 8 with round corners."""
    main = COLOURS[colour][0] if colour != "black" else "asphalt"
    chip = pixels((".oooooo.", *["oooooooo"] * 6, ".oooooo."), {"o": main})
    _put(chip, pixels(EMBLEMS[colour], emblem_map(colour)), 0, 1)
    return chip


@lru_cache(maxsize=32)
def contract(speaker: str, other: str) -> np.ndarray:
    """The sheet without its outline: two lines of writing over both seals."""
    a = np.zeros((PAPER_H - 2, PAPER_W - 2, 4), np.uint8)
    a[:] = (*MASTER["white"], 255)
    a[2, 5:14] = a[4, 2:17] = (*MASTER["grey2"], 255)
    _put(a, _seal(speaker), 1, 6)
    _put(a, _seal(other), 10, 6)
    return a


def _outlined(a: np.ndarray) -> np.ndarray:
    solid = a[..., 3] > 0
    a[dilate(solid) & ~solid] = (*MASTER["ink"], 255)
    return a


def _whole(sheet: np.ndarray, dx: int = 0, dy: int = 0) -> np.ndarray:
    a = _stage()
    _put(a, sheet, LEFT + 1 + dx, TOP + 1 + dy)
    return _outlined(a)


def _turned(part: np.ndarray, angle: float, pivot: tuple[float, float], place: tuple[float, float]) -> np.ndarray:
    """A part turned about its pivot, which comes to lie at a place on the stage."""
    yy, xx = np.mgrid[0:H, 0:W]
    c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    dx, dy = xx - place[0], yy - place[1]
    x, y = np.rint(c * dx + s * dy + pivot[0]).astype(int), np.rint(-s * dx + c * dy + pivot[1]).astype(int)
    inside = (x >= 0) & (y >= 0) & (x < part.shape[1]) & (y < part.shape[0])
    a = _stage()
    a[inside] = part[y[inside], x[inside]]
    return a


def _halves(sheet: np.ndarray, tear: tuple[int, ...]) -> tuple[np.ndarray, np.ndarray]:
    h, w = sheet.shape[:2]
    edge = np.array(tear[:h])[:, None] + w // 2
    left, right, xx = sheet.copy(), sheet.copy(), np.arange(w)[None]
    left[np.broadcast_to(xx >= edge, (h, w))] = 0
    right[np.broadcast_to(xx < edge, (h, w))] = 0
    return left, right


def _sunk(whole: np.ndarray, rows: int) -> np.ndarray:
    """A picture so many rows deep in the water."""
    a = _stage()
    a[rows:WATERLINE] = whole[:WATERLINE - rows]
    a[WATERLINE, a[WATERLINE - 1, :, 3] > 0] = (*MASTER["foam"], 255)
    return a


def _rising(sheet: np.ndarray) -> list[Frame]:
    return [Frame(50, _sunk(_whole(sheet), rows)) for rows in (10, 4)]


def _torn(sheet: np.ndarray, tear: tuple[int, ...], angle: float, apart: float, fall: tuple[float, float], splash: int = -1) -> np.ndarray:
    """The two halves, each turned away from the other by an angle, so far apart and fallen so far."""
    a, foot = _stage(), sheet.shape[0] - 1
    middle, ground = LEFT + 1 + sheet.shape[1] / 2 - 0.5, TOP + 1 + foot
    for side, half, down in zip((-1, 1), _halves(sheet, tear), fall):
        part = _turned(half, side * angle, (sheet.shape[1] / 2 - 0.5, foot), (middle + side * apart, ground + down))
        part[WATERLINE:] = 0
        _put(a, _outlined(part), 0, 0)
        a[WATERLINE + 1:] = 0
        seen = np.flatnonzero(part[WATERLINE - 1, :, 3])
        if down > 0 and len(seen):                             # the water where the half goes in
            a[WATERLINE, max(0, seen[0] - 1):seen[-1] + 2] = (*MASTER["foam"], 255)
            if splash >= 0:
                _put(a, pixels(SPLASH[splash], {"f": "foam"}), int(seen.mean()) - 4, WATERLINE - 3 + splash)
    return a


def _broken(sheet: np.ndarray, variant: int) -> list[Frame]:
    tear, first = TEARS[variant % len(TEARS)], variant // len(TEARS) % 2
    if variant % 4 > 1:
        tear = tuple(-step for step in tear)

    def torn(ms, angle, apart, fall, late, splash=-1) -> Frame:
        return Frame(ms, _torn(sheet, tear, angle, apart, (late, fall) if first else (fall, late), splash))
    return [*_rising(sheet), Frame(240, _whole(sheet)), Frame(50, _whole(sheet, -1)), Frame(50, _whole(sheet, 1)),
            Frame(50, _whole(sheet, -1)), torn(70, 5, 0, 0, 0), torn(70, 10, 2, 0, 0), torn(60, 14, 4, 1, 0), torn(60, 17, 6, 3, 1),
            torn(70, 19, 7, 5, 4, 0), torn(80, 19, 7, 3, 4, 1), torn(80, 18, 7, 1, 3, 2), torn(500, 18, 7, 2, 1)]


def _stamped(sheet: np.ndarray, dx: int, dy: int) -> np.ndarray:
    a = sheet.copy()
    tick = pixels(TICK, {"g": "green"})
    room = np.zeros((*sheet.shape[:2], 4), np.uint8)
    _put(room, tick, 5 + dx, 3 + dy)
    solid = room[..., 3] > 0
    a[dilate(solid) & ~solid] = (*MASTER["white"], 255)
    a[solid] = room[solid]
    return a


def _kept(sheet: np.ndarray, variant: int) -> list[Frame]:
    dx, dy = variant % 3 - 1, variant // 3 % 2
    done = _stamped(sheet, dx, dy)

    def under(ms, page, up, down=0) -> Frame:
        a = _whole(page, 0, down)
        _put(a, pixels(STAMP, {"k": "ink", "w": "wood_lt", "u": "wood", "d": "green_dk", "D": "ink"}), LEFT + 6 + dx, TOP + 4 + dy - up)
        return Frame(ms, a)
    return [*_rising(sheet), Frame(200, _whole(sheet)), under(60, sheet, 9), under(50, sheet, 5), under(110, sheet, 0, 1),
            under(50, done, 4), under(60, done, 9), Frame(620, _whole(done))]


def _tinted(sheet: np.ndarray, tones: dict[str, str]) -> np.ndarray:
    a = sheet.copy()
    for old, new in tones.items():
        a[np.all(sheet[..., :3] == MASTER[old], axis=-1) & (sheet[..., 3] > 0), :3] = MASTER[new]
    return a


def _lapsed(sheet: np.ndarray, _: int) -> list[Frame]:
    """It yellows, its corners curl, and it goes down in one piece."""
    pages = [_whole(sheet), *(_tinted(_whole(sheet), tones) for tones in FADED)]
    for page in pages[2:]:                                     # the corners are gone
        for x, y in ((LEFT, TOP), (LEFT + PAPER_W - 1, TOP)):
            step = 1 if x == LEFT else -1
            page[y, x:x + 3 * step:step] = page[y + 1, x:x + 2 * step:step] = 0
            page[y + 1, x + step] = page[y, x + 2 * step] = (*MASTER["wood_dk"], 255)
    return [*_rising(sheet), Frame(260, pages[0]), Frame(200, pages[1]), Frame(200, pages[2]), Frame(420, pages[3])]


PLAYS = {KEPT: _kept, BROKEN: _broken, EXPIRED: _lapsed, LAPSED: _lapsed}


@lru_cache(maxsize=16)
def frames(kind: str, speaker: str, other: str, variant: int = 0) -> tuple[Frame, ...]:
    """A paper's pictures in their order. The last one is what it comes to, for a still mark."""
    return tuple(PLAYS[kind](contract(speaker, other), variant))


def leaving(kind: str, speaker: str, other: str, variant: int = 0) -> tuple[Frame, ...]:
    """How the last picture goes down."""
    last = frames(kind, speaker, other, variant)[-1].picture
    return tuple(Frame(70, _sunk(last, rows)) for rows in (4, 8, 12))


class Paper:
    def __init__(self, app):
        self.app = app
        self.dice = random.Random()                            # its own, never the game's
        self.waiting: list[tuple] = []
        self.playing: Optional[tuple] = None                   # (speaker, kind, colours, variant)
        self.film: list[Frame] = []
        self.shown: Optional[np.ndarray] = None
        self.held = False                                      # its last picture stays until the game goes on
        self.gone = False                                      # it is on its way out
        self.after_id: Optional[str] = None
        self.image = None
        self.last = -1

    def show(self, speaker: int, other: int, kind: str) -> None:
        """What became of the word that `speaker` gave to `other`."""
        app = self.app
        if app.scene is None or app.session is None or speaker not in app.scene.cell_of or kind not in PLAYS:
            return
        among_rivals = not {speaker, other} & set(app.session.humans)
        if among_rivals and kind != BROKEN or len(self.waiting) >= QUEUE:
            return
        colours = tuple(app.session.committed.players[seat].color.value for seat in (speaker, other))
        self.last = self.dice.choice([n for n in range(VARIANTS) if n != self.last])
        self.waiting.append((speaker, kind, colours, self.last, among_rivals or not app.lively.get()))
        if self.playing is None:
            self._next()
        elif self.held:
            self._leave()

    def clear(self) -> None:
        """A new game: nothing plays and nothing waits."""
        self.waiting = []
        self._stop()

    def place(self) -> None:
        """After a redraw, which clears the table. A picture that waited for Next goes when the game goes on."""
        if self.held and not self.app.holding:
            self._leave()
        else:
            self._draw()

    def _next(self) -> None:
        self._stop()
        if self.waiting:
            self.playing = self.waiting.pop(0)
            _, kind, colours, variant, still = self.playing
            self.film = list(frames(kind, *colours, variant))
            if still:
                self.film = [Frame(STILL_MS, self.film[-1].picture)]
            self._step()

    def _stop(self) -> None:
        if self.after_id is not None:
            self.app.root.after_cancel(self.after_id)
        self.after_id = self.playing = self.shown = None
        self.film, self.held, self.gone = [], False, False
        self.app.canvas.delete("paper")

    def _step(self) -> None:
        """The next picture, or what comes after the last."""
        self.after_id = None
        if self.film:
            frame = self.film.pop(0)
            self.shown = frame.picture
            self._draw()
            stays = self.app.holding and not self.waiting and not self.gone
            if self.film or not stays:
                self.after_id = self.app.root.after(frame.ms, self._step)
            else:
                self.held = True
        elif self.gone:
            self._next()
        else:
            self._leave()

    def _leave(self) -> None:
        _, kind, colours, variant, still = self.playing
        self.held, self.gone = False, True
        self.film = [] if still else list(leaving(kind, *colours, variant))
        self._step()

    def _draw(self) -> None:
        app = self.app
        app.canvas.delete("paper")
        if self.shown is None or app.scene is None:
            return
        cell = app.scene.cell_of[self.playing[0]]
        x, y = at.CELLS[cell][0] + bl.SHIP_X[EMPTY_BERTH], at.CELLS[cell][1] + bl.GEO[at.QUAY[cell]].berth()[0] - RISE
        self.image = photo(app.root, self.shown, int(app.renderer.scale))
        item = app.canvas.create_image(*app.renderer.to_canvas(x, y), image=self.image, anchor="nw", tags=("paper",))
        if app.canvas.find_withtag("talk"):                    # what is said lies over it
            app.canvas.tag_lower(item, "talk")
