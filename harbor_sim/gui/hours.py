"""The hours of the day over the pixel table: when it is day, dusk, night or dawn.

They run on real time and are only for show. A new game starts by day. The next look is made ahead of time
(daylight.py) and comes on in one swap at a quiet moment: nothing slides, nothing is dragged and no key or
button was pressed just now. If no such moment comes, it waits for the next turn change."""

from __future__ import annotations

import time

from .daylight import Daylight

HOURS = (("day", 330), ("dusk", 80), ("night", 110), ("dawn", 80))      # seconds each lasts, ten minutes in all
CHOICES = (("cycle", "Cycle"), ("day", "Always day"), ("night", "Always night"))
CHECK_MS = 500
UNTOUCHED = 1.5                    # seconds without input that count as quiet
PATIENCE = 20                      # seconds to wait for a quiet moment; then the next turn change will do


class Hours:
    def __init__(self, app):
        self.app = app
        self.daylight = Daylight(app)
        self.passed = 0.0                            # seconds of this game's day so far
        self.checked = self.touched = time.monotonic()
        self.asked = 0.0                             # when the look it changes to was asked for
        self.turn = 0                                # and the turn it was then
        for event in ("<Key>", "<Button>", "<B1-Motion>"):       # seen first, whatever the window does with them
            app.root.bind_class("hours", event, self._touch)
        app.canvas.bindtags(("hours", *app.canvas.bindtags()))
        app.root.after(CHECK_MS, self._check)

    def start(self) -> None:
        """A new game: its table is drawn by day."""
        self.daylight.stop()
        self.daylight.look, self.passed = "day", 0.0
        self.changed()

    def changed(self) -> None:
        """The menu's choice, or a new game: always night comes as soon as nothing slides."""
        if self.app.hours.get() != "cycle":
            self._turn(at_once=True)

    @property
    def wanted(self) -> str:
        choice = self.app.hours.get()
        if choice != "cycle":
            return choice
        left = self.passed % sum(seconds for _, seconds in HOURS)
        for look, seconds in HOURS:
            if left < seconds:
                return look
            left -= seconds
        return HOURS[0][0]

    def _touch(self, _) -> None:
        self.touched = time.monotonic()

    def _check(self) -> None:
        self.app.root.after(CHECK_MS, self._check)
        now = time.monotonic()
        self.passed += min(now - self.checked, 2 * CHECK_MS / 1000)          # (a sleeping computer adds nothing)
        self.checked = now
        if self.app.session is not None and self.app.scene is not None:
            self._turn()

    def _turn(self, at_once: bool = False) -> None:
        look = self.wanted
        if look != self.daylight.look and self.app.skin.art and self.app.scene is not None:
            self.asked, self.turn = time.monotonic(), self.app.session.committed.turn
            self.daylight.turn_to(look, self.app.ambience.relit, self._still if at_once else self._quiet)

    def _still(self) -> bool:
        """Nothing slides and nothing is dragged: such pieces wear the old look's pictures, which the swap drops."""
        return not self.app.animator.running and self.app.drag.drag is None

    def _quiet(self) -> bool:
        app, now = self.app, time.monotonic()
        if not self._still():
            return False
        return now - self.touched > UNTOUCHED or now - self.asked > PATIENCE and app.session.committed.turn != self.turn
