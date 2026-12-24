"""The win bar beside the human's board: how full it is shows the chance of winning, as in chess programs, and
the plate on top says what the last action changed it by. On a shared screen it shows only while the scoring
card is open, for it knows the card. interact/review.py does the judging."""

from __future__ import annotations

from typing import Optional

import numpy as np

from ..interact.bots import HOUSE_BOT
from ..interact.review import MoveReview
from . import lettering
from .geometry import Rect
from .pixels import photo
from .talk import PLATE
from .tools.pixel.art.master import MASTER

BAR = Rect(208, 212, 214, 328)                # in the gap between the board and Container Island
PLATE_Y, PLATE_H, PLATE_W = 200, 12, 22
LEFT = 200                                    # of the whole picture
POLL_MS = 60


def paint(chance: Optional[float], change: Optional[float], even: float, colour: str, waiting: bool = False) -> np.ndarray:
    """The bar and its plate, 1x. `even` is where the bar stands when all have the same chance, `waiting`: an
    action is still being judged."""
    a = np.zeros((int(BAR.y1) - PLATE_Y, PLATE_W, 4), np.uint8)

    def box(x0, y0, x1, y1, name) -> None:
        a[y0:y1, x0:x1] = (*MASTER[name], 255)
    x0, y0, x1, y1 = int(BAR.x0) - LEFT, int(BAR.y0) - PLATE_Y, int(BAR.x1) - LEFT, int(BAR.y1) - PLATE_Y
    box(x0, y0, x1, y1, "ink")
    box(x0 + 1, y0, x1 - 1, y1 - 1, "asphalt")
    room = y1 - 1 - y0
    if chance is not None:
        box(x0 + 1, y1 - 1 - round(room * chance), x1 - 1, y1 - 1, PLATE[colour])
    mark = y1 - 1 - round(room * even)
    box(x0, mark, x1, mark + 1, "white")
    words, ground = "...", "asphalt_dk"
    if change is not None:
        points = round(100 * change)
        words = f"{points:+d}" if points else "0"
        ground = "green_dk" if points > 0 else "red" if points else "asphalt"
    elif chance is not None and not waiting:
        words = f"{round(100 * chance)}%"
    box(1, 0, PLATE_W - 1, PLATE_H, "ink")
    box(0, 1, PLATE_W, PLATE_H - 1, "ink")
    box(1, 1, PLATE_W - 1, PLATE_H - 1, ground)
    lettering.stamp(a, words, (PLATE_W - lettering.width(words) + 1) // 2, 2, MASTER["white"])
    return a


class Gauge:
    def __init__(self, app):
        self.app = app
        self.reviews: dict[int, MoveReview] = {}  # by seat: one for each person
        self.on = False
        self._item = self._image = self._after = None
        self._levels: dict[int, float] = {}       # by seat: the last known chance, on show until the next one is known

    def start(self) -> None:
        """For a new game."""
        self.reviews, self.on, self._levels = {}, False, {}
        if self.app.judging.get() and self.app.session is not None and not self.app.session.spectating:
            HOUSE_BOT.start()
            self.on = not HOUSE_BOT.problem
        self.look()

    @property
    def review(self) -> Optional[MoveReview]:
        """The one for the person at the controls."""
        session = self.app.session
        if not self.on or session is None or session.card_covered:
            return None
        if session.human not in self.reviews:
            self.reviews[session.human] = MoveReview(session)
        return self.reviews[session.human]

    def switched(self) -> None:
        self.start()
        self.place()
        if self.app.judging.get() and HOUSE_BOT.problem:
            self.app.message(f"The win bar needs the house bot's engine: {HOUSE_BOT.problem.rstrip('.')}.")

    def look(self) -> None:
        """After every change of the game."""
        if self.review is not None and HOUSE_BOT.ready:
            self.review.look()
        self._show()
        self._wait()

    def _wait(self) -> None:
        if self._after is None and self.review is not None and (self.review.busy or HOUSE_BOT.preparing):
            self._after = self.app.root.after(POLL_MS, self._again)

    def _again(self) -> None:
        self._after = None
        if self.review is not None and not self.review.started:      # (the engine was still being compiled)
            self.look()
            return
        self._show()
        self._wait()

    @property
    def shown(self) -> bool:
        return self.review is not None and not self.review.problem and not HOUSE_BOT.problem

    def place(self) -> None:
        """Draws it, after every redraw of the table."""
        self.app.canvas.delete("gauge")
        self._item = None
        if self.shown and self.app.scene is not None:
            self._item = self.app.canvas.create_image(*self.app.renderer.to_canvas(LEFT, PLATE_Y), anchor="nw", tags=("gauge",))
            self._show()

    def _show(self) -> None:
        if self._item is None:
            return
        if not self.shown:
            self.app.canvas.delete("gauge")
            self._item = None
            return
        session, chance, change = self.app.session, self.review.chance, self.review.change
        if chance is not None:
            self._levels[session.human] = chance
        picture = paint(self._levels.get(session.human), change, 1 / session.config.players, session.committed.players[session.human].color.value,
                        waiting=self.review.judging)
        self._image = photo(self.app.root, picture, int(self.app.renderer.scale))
        self.app.canvas.itemconfigure(self._item, image=self._image)

    def tip(self, x: float, y: float) -> str:
        """What it says in words, with the pointer on it."""
        if not self.shown or not (LEFT <= x < LEFT + PLATE_W and PLATE_Y <= y < BAR.y1) or y >= BAR.y0 and not BAR.contains(x, y):
            return ""
        chance, change = self.review.chance, self.review.change
        if chance is None:
            return "Your chance to win is being worked out."
        words = f"Your chance to win is about {round(100 * chance)}%. The white line is an even share."
        if change is None:
            return words
        points = round(100 * change, 1)
        return f"{words} Your last action " + (f"changed it by {points:+.1f} points." if points else "did not change it.")
