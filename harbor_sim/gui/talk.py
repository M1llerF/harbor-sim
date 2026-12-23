"""The rivals' speech bubbles, from their ships.

`TalkBubbles` shows what `session.talk` has said since it last looked, in pixel lettering on the table's own
640 x 360 grid. A bubble wears its company's color and emblem, points at its ship, and names the other companies
in their colors. It lies in the strait's passage row, one line high, where no ship ever stays: it covers no ship, crate,
price or money, and nothing a player may choose. Its tail reaches the ship past the others. One conversation at a time: its lines follow one another, each stays only as long as it takes
to read, and all of it goes when the turn (or the delivery) it was about is over. A remark made meanwhile is
left to the log unless it is big news. It only draws: who speaks, and when, is decided in
interact/table_talk.py."""

from __future__ import annotations

import re
from typing import Optional

import numpy as np

from ..interact.table_talk import BIG
from . import lettering
from .pixels import photo
from .tools.pixel.art.emblems import COLOURS, EMBLEMS, emblem_map
from .tools.pixel.art.master import MASTER

SHOW_MS, SHOW_LETTER_MS = 1300, 42      # how long a line stays: a moment, and more for each letter
BEAT_SHARE = 0.6                        # the answer comes after this share of the line before it
ALONE = {"hello"}                       # lines that answer nobody: each waits until the one before is gone
ABOUT_BIDS = {"claim", "out", "pitch"}  # said about a delivery's bids: stale once they are open
WIDTH = 600                             # logical pixels the words may take
CREST = 12                              # the width of the emblem's field at the left of a bubble
SIDES, GAP = (2, 638), 3                # how far the bubbles may spread, and the water between two
ALONG = (0, 4, -4, 8, -8, 12, -12, 16, -16, 19, -19)   # where on a ship's side the tail may end, from its middle
PLATE = {"orange": "orange", "purple": "purple", "teal": "teal", "pink": "pink", "black": "asphalt"}
NAME = {**{colour: f"{colour}_dk" for colour in PLATE}, "black": "red_dk"}
COMPANY = re.compile("|".join(colour.title() for colour in PLATE))


def reading_ms(text: str) -> int:
    return SHOW_MS + SHOW_LETTER_MS * len(text)


def bubble(name: str, text: str, colour: str) -> np.ndarray:
    """A bubble's plate at 1x: the company's emblem, then "Name: text" with every company in its colour."""
    lines = lettering.wrap(f"{name}: {text}", WIDTH)
    room = max(map(lettering.width, lines)) + 10
    w = CREST + room
    h = lettering.LINE * len(lines) + 4
    a = np.zeros((h, w, 4), np.uint8)
    a[1:-1, :] = a[:, 1:-1] = (*MASTER[PLATE[colour]], 255)
    a[1:-1, 1:CREST] = (*MASTER[COLOURS[colour][0]], 255)
    a[2:-2, CREST:-1] = a[1:-1, CREST:-2] = (*MASTER["white"], 255)
    keys = emblem_map(colour)
    for y, row in enumerate(EMBLEMS[colour], start=(h - 7) // 2):
        for x, key in enumerate(row, start=2):
            if key != ".":
                a[y, x] = (*MASTER[keys[key]], 255)
    for k, words in enumerate(lines):
        x, y = CREST + (room - lettering.width(words)) // 2, 3 + k * lettering.LINE
        lettering.stamp(a, words, x, y, MASTER["ink"])
        for named in COMPANY.finditer(words):
            before = words[:named.start()]
            lettering.stamp(a, named[0], x + (lettering.width(before) + 1 if before else 0), y,
                            MASTER[NAME[named[0].lower()]])
        if k == 0:
            lettering.stamp(a, words[:len(name) + 1], x, y, MASTER[NAME[colour]])
    return a


class TalkBubbles:
    def __init__(self, app):
        self.app = app
        self.heard = 0
        self.waiting: list = []                  # the running conversation's lines still to come
        self.showing: dict[int, tuple] = {}      # by seat: (speech, after id, its plate)
        self.next_line: Optional[str] = None
        self.images: list = []

    def start(self) -> None:
        """A new game: forget the old table's words (the greetings are heard at the first refresh)."""
        self.silence()
        self.heard = 0

    def listen(self) -> None:
        """Starts the newest conversation, unless one is running that matters as much."""
        session = self.app.session
        speeches = [speech for _, speech in session.talk.speeches]
        new, self.heard = speeches[self.heard:], len(speeches)
        delivery = session.committed.delivery
        mine = delivery is not None and delivery.deliverer == session.human
        if delivery is None or not delivery.waiting and not mine:
            if any(speech.kind in ABOUT_BIDS for speech, *_ in self.showing.values()):
                self.silence()
        if not new or not self.app.talking.get():
            return
        if mine:                                 # what is said about your own cargo is all there to read, line by line
            self.waiting += new
            if not self.showing:
                self._speak()
            return
        openers = [k for k, speech in enumerate(new) if speech.beat == 0]
        first = next((k for k in reversed(openers) if new[k].kind in BIG), openers[-1] if openers else 0)
        after = next((k for k in openers if k > first), len(new))
        if (self.showing or self.waiting) and new[first].kind not in BIG:
            return
        self.silence()
        self.waiting = new[first:after]
        self._speak()

    def _speak(self) -> None:
        """The conversation's next line."""
        self.next_line = None
        if not self.waiting:
            return
        speech = self.waiting.pop(0)
        root, session = self.app.root, self.app.session
        self._drop(speech.seat)
        colour = session.committed.players[speech.seat].color.value
        time = reading_ms(speech.text)
        self.showing[speech.seat] = speech, root.after(time, lambda: self._end(speech.seat)), self._plate(speech), colour
        if self.waiting:
            self.next_line = root.after(int(time * self._share(speech, self.waiting[0])), self._speak)
        self.place()

    def _plate(self, speech) -> np.ndarray:
        colour = self.app.session.committed.players[speech.seat].color.value
        return bubble(speech.name.split(" (")[0], speech.text, colour)

    def _share(self, speech, answer) -> float:
        """How much of a line's time passes before its answer starts: all of it if there is no room for both."""
        if speech.kind in ALONE or speech.seat != answer.seat and not self._arranged(
                [(line.seat, self._plate(line)) for line in (speech, answer)]):
            return 1
        return BEAT_SHARE

    def silence(self) -> None:
        """Takes the conversation away: its turn is over, or the menu's switch is off."""
        if self.next_line is not None:
            self.app.root.after_cancel(self.next_line)
        self.next_line, self.waiting = None, []
        for seat in list(self.showing):
            self._drop(seat)
        self.app.canvas.delete("talk")

    def time_left(self) -> int:
        """Milliseconds until the running conversation has been read."""
        lines = [speech for speech, *_ in self.showing.values()] + self.waiting
        shares = [self._share(*pair) for pair in zip(lines, lines[1:])] + [1]
        return int(sum(reading_ms(line.text) * share for line, share in zip(lines, shares)))

    def _drop(self, seat: int) -> None:
        if seat in self.showing:
            self.app.root.after_cancel(self.showing.pop(seat)[1])

    def _end(self, seat: int) -> None:
        self.showing.pop(seat, None)
        if self.waiting and self.next_line is None and not self.showing:
            self._speak()
        self.place()

    def _arranged(self, lines: list[tuple[int, np.ndarray]]) -> list[tuple[int, int]]:
        """For each (seat, plate) the plate's left edge and the column of its tail. Empty if they do not all fit
        beside each other with every tail under its own ship."""
        scene, state, keep = self.app.scene, self.app.drawn_state, self.app.renderer.keep
        if not hasattr(scene, "speech_spot") or state is None:
            return [(0, 0)] * len(lines)
        ships = [scene.speech_spot(state, seat) for seat, _ in lines]
        order = sorted(range(len(lines)), key=lambda k: ships[k][0])
        centres = spread([(ships[k][0], lines[k][1].shape[1] / 2) for k in order], *SIDES, GAP)
        found = {}
        for k, x in zip(order, centres):
            h, w = lines[k][1].shape[:2]
            left = round(x - w / 2)
            tails = [round(ships[k][0]) + along for along in ALONG if left + 5 <= ships[k][0] + along <= left + w - 6]
            if not tails or left < SIDES[0]:
                return []
            rows = _tail(_top(scene, h, ships[k][1]), h, round(ships[k][1]))
            found[k] = left, min(tails, key=lambda x: sum(np.count_nonzero(keep[y, x - half - 1:x + half + 2]) for y, half in rows))
        return [found[k] for k in range(len(lines))]

    def place(self) -> None:
        """Draws the bubbles in the passage row, each pointing at its speaker's ship (after every redraw, as
        the renderer clears the table). A ship that sails by passes over them."""
        app = self.app
        canvas, renderer, scene = app.canvas, app.renderer, app.scene
        canvas.delete("talk")
        self.images = []
        if not hasattr(scene, "speech_spot") or app.drawn_state is None:   # the photo table: its log has the words
            return
        lines = [(seat, plate) for seat, (_, _, plate, _) in self.showing.items()]
        while lines and not (spots := self._arranged(lines)):
            lines.pop(0)                         # a ship has moved: the newest line has the room
        for (seat, plate), (left, x) in zip(lines, spots if lines else ()):
            colour = self.showing[seat][3]
            side = round(scene.speech_spot(app.drawn_state, seat)[1])
            picture, y = _with_tail(plate, _top(scene, len(plate), side), x - left, side, colour)
            self.images.append(photo(app.root, picture, int(renderer.scale)))
            canvas.create_image(*renderer.to_canvas(left, y), image=self.images[-1], anchor="nw", tags=("talk",))
        moving = [item for motion in app.animator.running for item in motion.items]
        if moving and lines:
            canvas.tag_lower("talk", moving[0])


def _top(scene, h: int, side: float) -> int:
    """The first row of a bubble in the passage row: at the edge away from the ship, whose side is at a row."""
    first, last = scene.speech_lane
    return last - h if side < first else first


def _tail(top: int, h: int, side: int) -> list[tuple[int, int]]:
    """The rows of a tail from a bubble's edge to a ship's side, with half its width in each."""
    rows = range(top, side, -1) if side < top else range(top + h - 1, side)
    return [(y, round(3 * (1 - k / max(1, len(rows))))) for k, y in enumerate(rows)]


def _with_tail(plate: np.ndarray, top: int, x: int, side: int, colour: str) -> tuple[np.ndarray, int]:
    """The plate and a stepped tail from its column x to the ship's side, as one picture, and its first row."""
    h, w = plate.shape[:2]
    y0, y1 = min(top, side), max(top + h, side)
    a = np.zeros((y1 - y0, w, 4), np.uint8)
    a[top - y0:top - y0 + h] = plate
    for y, half in _tail(top, h, side):
        a[y - y0, x - half - 1:x + half + 2] = (*MASTER[PLATE[colour]], 255)
        a[y - y0, x - half:x + half + 1] = (*MASTER["white"], 255)
    return a, y0


def spread(wanted: list[tuple[float, float]], left: float, right: float, gap: float) -> list[float]:
    """Centres for bubbles (wanted centre, half width), sorted by centre: as near as they can be to where they
    want to be without touching each other or leaving [left, right]."""
    centres, edge = [], left
    for x, half in wanted:
        centres.append(max(x, edge + half))
        edge = centres[-1] + half + gap
    edge = right
    for k in range(len(wanted) - 1, -1, -1):
        centres[k] = min(centres[k], edge - wanted[k][1])
        edge = centres[k] - wanted[k][1] - gap
    return centres
