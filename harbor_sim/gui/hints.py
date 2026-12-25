"""First time hints: one control in a steady frame, with a line about it, when a new player seems to need it.

`HINTS` is the list, the most pressing first: when each one fits, what it frames and what it says. A hint waits a moment,
for whoever knows the control has used it by then. `did(name)` tells that a control was used and `learnt(name)` asks.
What has been learnt never comes back, unless the hints are turned on again in the menu. Without a settings file
(tests, films, demos) nothing is ever shown."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Union

import numpy as np

from ..decisions import ChooseAction
from ..state import Location
from ..zones import ZoneId, ZoneKind, purse
from .gauge import place_of
from .geometry import Rect
from .strip_painter import BLOCKS, TOP
from .tools.pixel.art.master import MASTER

ALONE, HELPED = 2, 1                       # what one use counts, without and with the hint on show
WAIT_MS, READ_MS = 2200, 2000              # before a hint shows, and how long until it counts as read


@dataclass(frozen=True)
class Hint:
    name: str
    words: Union[str, Callable]             # or (app) -> str
    fits: Callable                          # (app) -> bool
    place: Callable                         # (app) -> the Rect it frames
    known: int = 1                          # learnt from here on
    once: bool = False                      # only to be read: learnt once it was on show for a while


def _block(name: str) -> Callable:
    x0, x1 = BLOCKS[name]
    return lambda app: Rect(x0 - 2, TOP, x1 + 2, TOP + 28)


def _own_turn(app) -> bool:
    session = app.session
    return session.human_to_move and not session.pending_commit and session.flow is None and isinstance(
        session.state.pending, ChooseAction)


def _opening(app) -> bool:
    """At the start of an own turn, but not of the very first one."""
    session = app.session
    return _own_turn(app) and session.turn is None and session.committed.turn > session.config.players


def _rival(app) -> Rect:
    session = app.session
    return app.scene.rect_of(purse((session.human + 1) % session.config.players), app.drawn_state)


def _colour(app) -> str:
    return app.session.committed.players[app.session.human].color.value.title()


def _island(app) -> Rect:
    return app.scene.rect_of(ZoneId(ZoneKind.DOCK, None, Location.CONTAINER_ISLAND), app.drawn_state)


HINTS = (
    Hint("next", "Press Space or click NEXT to see the next move.", lambda app: app.holding, _block("end"), 6),
    Hint("talk", "You can make deals with one rival or with all of them. Click a rival's name, or press T.",
         lambda app: _opening(app) and app.session.bargains.on, _rival, once=True),
    Hint("deals", "You have a deal. Click your own name, or press D, to see what was agreed.",
         lambda app: _own_turn(app) and any(app.session.human in (pact.offer.speaker, pact.offer.to) for pact in app.session.bargains.running),
         lambda app: app.scene.rect_of(purse(app.session.human), app.drawn_state), once=True),
    Hint("action", lambda app: f"You are {_colour(app)}. You have two actions a turn: pick one here, or click your board.",
         lambda app: _own_turn(app) and app.session.turn is None, _block("toolbar"), 4),
    Hint("end", "Nothing more to do? Press E or click END TURN.",
         lambda app: _own_turn(app) and app.session.state.turn_state.actions_used == 2, _block("end")),
    Hint("card", "Your secret card. Press V or click it to look, when nobody else does.",
         lambda app: _own_turn(app) and app.session.card_covered, _block("score")),
    Hint("money", "A container makes money on its way: factory, harbor store, ship, and Container Island, where all bid for it.",
         lambda app: _own_turn(app) and app.session.turn is not None, _island, once=True),
    Hint("win", "This bar shows how likely you are to win, and what your last action changed.",
         lambda app: _own_turn(app) and app.gauge.told, lambda app: place_of(app.scene, app.session.human)[0], once=True),
)
BY_NAME = {hint.name: hint for hint in HINTS}


class Hints:
    def __init__(self, app):
        self.app = app
        self.now: Optional[Hint] = None     # the one that fits now
        self.shown = False                  # whether it is on show, after its wait
        self._after: Optional[str] = None
        self._read = False                  # whether it was on show long enough to be read
        self._told = None                   # the turn or card already counted

    # --- what is known -------------------------------------------------------------------------------
    @property
    def on(self) -> bool:
        return self.app.settings.path is not None and bool(self.app.settings.chosen.get("hints", True))

    def switch(self, on: bool) -> None:
        """The menu's switch. Turned on, they start from the beginning."""
        self.app.settings.learnt.clear()
        self.app.settings.choose("hints", on)
        self.app.settings.save()
        self.look()

    def learnt(self, name: str) -> bool:
        return self.app.settings.learnt.get(name, 0) >= (BY_NAME[name].known if name in BY_NAME else ALONE)

    def did(self, name: str) -> None:
        settings, helped = self.app.settings, self.shown and self.now is not None and self.now.name == name
        if not self.learnt(name):
            settings.learnt[name] = settings.learnt.get(name, 0) + (HELPED if helped else ALONE)
            settings.save()
        if helped:
            self._stop()

    # --- on show -------------------------------------------------------------------------------------
    @property
    def words(self) -> str:
        if not self.shown or self.now is None:
            return ""
        return self.now.words if isinstance(self.now.words, str) else self.now.words(self.app)

    def look(self) -> None:
        """After every change of the game: which hint fits now, if any."""
        app, session = self.app, self.app.session
        if session is None or session.spectating or session.over or not self.on or app.tutorial is not None:
            self._stop()
            return
        self._notice(session)
        if app.unanswered:                       # one thing at a time
            self._stop()
            return
        fitting = next((hint for hint in HINTS if not self.learnt(hint.name) and hint.fits(app)), None)
        if fitting is not self.now:
            self._stop()
            self.now = fitting
            if fitting is not None:
                self._after = app.root.after(WAIT_MS, self._show)

    def _notice(self, session) -> None:
        """What was done that no command tells of."""
        started = session.turn if session.turn is not None else session.flow
        if started is not None and isinstance(session.state.pending, ChooseAction) and self._told != session.committed.turn:
            self._told = session.committed.turn
            self.did("action")

    def _show(self) -> None:
        self._after = self.app.root.after(READ_MS, self._was_read)
        self.shown = True
        self.app.chrome.place()
        self.place()

    def _was_read(self) -> None:
        self._after, self._read = None, True

    def _stop(self) -> None:
        if self._after is not None:
            self.app.root.after_cancel(self._after)
        read = self._read and self.now.once and self.now.name
        was, self._after, self.now, self.shown, self._read = self.shown, None, None, False, False
        if was:
            self.app.chrome.place()
            self.place()
        if read:
            self.did(read)

    def place(self) -> None:
        """Draws its frame, after every redraw of the table."""
        app = self.app
        app.renderer.clear("hint")
        if self.shown and self.now is not None and app.scene is not None and app.drawn_state is not None:
            box = self.now.place(app)
            app.renderer.stamp(frame(int(box.x1 - box.x0), int(box.y1 - box.y0)),
                               *app.renderer.to_canvas(box.x0, box.y0), "hint")


def frame(w: int, h: int) -> np.ndarray:
    """An empty picture with a white frame, two pixels thick."""
    a = np.zeros((h, w, 4), np.uint8)
    a[:] = (*MASTER["white"], 255)
    a[2:-2, 2:-2] = 0
    return a
