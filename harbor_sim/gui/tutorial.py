"""The tutorial in the window: a small box with one instruction, and a steady frame round what it is about.

What it says and when is interact/lesson.py's. The box lies on the water where a fourth company would be, so it covers
nothing, and it takes no key but Space (after something to read) and X (to leave), and at the end N and D."""

from __future__ import annotations

from typing import Optional

from ..components import PlayerColor
from ..interact.flow_run import CardAction
from ..interact.lesson import COLOURS, YOU, Lesson, Step
from ..interact.session import GameConfig
from . import lettering
from .geometry import Rect
from .hints import frame
from .sheet import BUTTON_H, Hot, Sheet
from .strip_painter import BLOCKS, TOP

ROOM = 148                                 # how wide its words may run
PAD = 6
LOOK_MS = 650                              # how often it looks whether the lesson moved on
MIDDLE = (557, 262)                        # of the box, on the open water right of the panel to confirm


def lesson_config() -> GameConfig:
    return GameConfig(players=len(COLOURS), length="short", human_seat=YOU, bots=["heuristic"] * len(COLOURS), seed=1,
                      colors=tuple(PlayerColor(c) for c in COLOURS), lesson=Lesson())


class Tutorial:
    def __init__(self, app):
        self.app = app
        self.framed: list[Rect] = []       # what has a frame now
        self.hot: list[Hot] = []           # the box's buttons, on the table
        self.body: Optional[Rect] = None
        self.said = ""                      # the words it shows
        self._after = app.root.after(LOOK_MS, self._look)

    @property
    def step(self) -> Optional[Step]:
        session = self.app.session
        if session is None or session.lesson is None:
            return None
        recap = self.app.recap
        return session.lesson.step(session, recap.turn if recap is not None else session.committed.turn)

    def words(self, step: Optional[Step]) -> str:
        return "" if step is None else step.words if isinstance(step.words, str) else step.words(self.app.session)

    def _follow(self) -> bool:
        """Catches up when something moved the lesson on without a redraw, such as a deal."""
        if self.words(self.step) == self.said:
            return False
        self.place()
        return True

    # --- keys and clicks -----------------------------------------------------------------------------
    def key(self, name: str) -> bool:
        step = self.step
        if name == "space" and step is not None and step.reading and not self.app.watching:
            self.go_on()
            return True
        if self.app.session.over and name.lower() == "d":
            self.app.learn()
            return True
        if name.lower() == ("n" if self.app.session.over else "x"):
            self.leave()
            return True
        return False

    def click(self, x: float, y: float) -> bool:
        if self._follow():
            return self.body is not None and self.body.contains(x, y)
        hot = next((h for h in self.hot if h.rect.contains(x, y)), None)
        if hot is not None:
            hot.command()
        return hot is not None or self.body is not None and self.body.contains(x, y)

    def go_on(self) -> None:
        self.app.session.lesson.go_on(self.step)
        self.app.message("")
        self.app.refresh()

    def leave(self) -> None:
        self.app.new_game()

    def stop(self) -> None:
        self.app.root.after_cancel(self._after)
        self.app.renderer.clear("lesson")
        self.app.renderer.clear("lesson-box")

    # --- on the table --------------------------------------------------------------------------------
    def _look(self) -> None:
        self._after = self.app.root.after(LOOK_MS, self._look)
        if not self._follow() and self._targets(self.step) != self.framed:
            self._place_frames(self.step)

    def _targets(self, step: Optional[Step]) -> list[Rect]:
        """What the step is about, on the table."""
        app, points = self.app, step.points if step is not None else None
        if app.scene is None or app.drawn_state is None or points is None:
            return []
        if isinstance(points, CardAction):
            hot = next((h for h in app.chrome.painter.hot if h.action is points), None) if app.chrome.painter else None
            return [Rect(hot.rect.x0 - 1, TOP, hot.rect.x1 + 1, TOP + 28)] if hot is not None else []
        if isinstance(points, str):
            x0, x1 = BLOCKS[points]
            return [Rect(x0 - 2, TOP, x1 + 2, TOP + 28)]
        rects = [app.scene.rect_of(zone, app.drawn_state) for zone in points(app.drawn_state)]
        return [rect for rect in rects if rect is not None]

    def place(self) -> None:
        """Draws the box and the frames, after every redraw of the table."""
        app, step = self.app, self.step
        app.renderer.clear("lesson-box")
        self.hot, self.body, self.said = [], None, self.words(step)
        self._place_frames(step)
        if step is None or app.scene is None:
            return
        sheet = self._paint(step)
        x, y = min(MIDDLE[0] - sheet.w // 2, app.scene.size[0] - sheet.w - 2), MIDDLE[1] - sheet.h // 2
        app.renderer.stamp(sheet.rgba, *app.renderer.to_canvas(x, y), "lesson-box")
        self.body = Rect(x, y, x + sheet.w, y + sheet.h)
        self.hot = [Hot(h.name, h.rect.moved(x, y), command=h.command) for h in sheet.hot]

    def _place_frames(self, step: Optional[Step]) -> None:
        renderer = self.app.renderer
        renderer.clear("lesson")
        self.framed = self._targets(step)
        for rect in self.framed:
            renderer.stamp(frame(round(rect.x1 - rect.x0), round(rect.y1 - rect.y0)), *renderer.to_canvas(round(rect.x0), round(rect.y0)),
                           "lesson")

    def _paint(self, step: Step) -> Sheet:
        lines = lettering.wrap(self.said, ROOM)
        over = self.app.session.over
        buttons = [("Play a real game", "go", "N", self.leave), ("Do it again", "on", "D", self.app.learn)] if over else [
            *([("Go on", "go", "Space", self.go_on)] if step.reading else []), ("Leave", "on", "X", self.leave)]
        wide = sum(Sheet.button_width(label, key) + 5 for label, _, key, _ in buttons) - 5
        sheet = Sheet(max(wide, *map(lettering.width, lines)) + 2 * PAD, 2 * PAD + lettering.LINE * len(lines) + BUTTON_H + 4, "ink")
        sheet.box(1, 1, sheet.w - 1, sheet.h - 1, "white")
        sheet.box(2, 2, sheet.w - 2, sheet.h - 2, "asphalt_dk")
        for k, line in enumerate(lines):
            sheet.words(line, PAD, PAD + k * lettering.LINE, "white")
        x = PAD
        for label, state, key, command in buttons:
            x = sheet.button(x, sheet.h - BUTTON_H - PAD, label, state, key, command=command) + 5
        return sheet
