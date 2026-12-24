"""First time hints: what the player has learnt, and the one control that blinks when they seem to need it.

`did(name)` tells it that the player used a control, `learnt(name)` asks. A hint that has been learnt never comes
back by itself. Without a settings file nothing is ever shown."""

from __future__ import annotations

ALONE, HELPED = 2, 1                       # what one use counts, without and with the hint on show
KNOWN = 6                                  # from here on it is learnt


class Hints:
    def __init__(self, app):
        self.app = app

    @property
    def on(self) -> bool:
        return self.app.settings.path is not None and bool(self.app.settings.chosen.get("hints", True))

    def learnt(self, name: str) -> bool:
        return self.app.settings.learnt.get(name, 0) >= KNOWN

    def did(self, name: str) -> None:
        settings = self.app.settings
        if not self.learnt(name):
            settings.learnt[name] = settings.learnt.get(name, 0) + ALONE
            settings.save()
