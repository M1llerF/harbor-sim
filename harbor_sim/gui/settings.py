"""What the window remembers from one start to the next: what the player has learnt and what they chose in the menu.

One small JSON file, at HARBOR_SIM_SETTINGS if that is set, else in the user's own folder. Without a path nothing
is kept (tests, films and demos)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

KEPT = ("stepping", "pace", "delay", "talking", "bargaining", "judging", "lively", "hours")   # the window's variables


def users_path() -> Path:
    named = os.environ.get("HARBOR_SIM_SETTINGS")
    if named:
        return Path(named)
    return Path(os.environ.get("APPDATA") or Path.home() / ".config") / "harbor_sim" / "settings.json"


class Settings:
    def __init__(self, path: Optional[Path] = None, given: tuple[str, ...] = ()):
        self.path = path
        self.given = given                        # choices made on the command line, for this once
        self.learnt: dict[str, int] = {}          # how well the player knows each control (hints.py)
        self.chosen: dict[str, object] = {}
        if path is not None:
            self._read()

    def _read(self) -> None:
        try:
            found = json.loads(self.path.read_text(encoding="utf-8"))
            self.learnt = {str(name): int(count) for name, count in found.get("learnt", {}).items()}
            self.chosen = dict(found.get("chosen", {}))
        except (OSError, ValueError, AttributeError, TypeError):
            pass                                  # none yet, or not readable: start afresh

    def save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"learnt": self.learnt, "chosen": self.chosen}, indent=1), encoding="utf-8")
        except OSError:
            pass                                  # a game can go on without it

    def choose(self, name: str, value) -> None:
        if self.chosen.get(name) != value:
            self.chosen[name] = value
            self.save()

    def follow(self, app) -> None:
        """Puts the kept choices into the window's variables, and keeps them from now on."""
        for name in set(KEPT) - set(self.given):
            variable = getattr(app, name)
            if name in self.chosen:
                try:
                    variable.set(self.chosen[name])
                    variable.get()
                except Exception:                 # (a value from another version)
                    self.chosen.pop(name)
            variable.trace_add("write", lambda *_, name=name, variable=variable: self.choose(name, variable.get()))
