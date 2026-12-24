"""The game log over the pixel table's right column, opened from the control strip."""

from __future__ import annotations

from typing import Optional

from .panels import Button, Panel, Words

INK = {"turn": "yellow", "you": "orange", "talk": "white", "deal": "foam"}
WIDTH, HEIGHT = 200, 126                          # below the row of the speech bubbles
KEPT = 400                                        # the latest lines it shows


class LogPanel:
    def __init__(self, app):
        self.app = app
        self.lines: list[tuple[str, str]] = []
        self.panel: Optional[Panel] = None

    @property
    def open(self) -> bool:
        return self.panel is not None and self.panel.open

    def show_turn(self) -> None:
        """Opens the log with the first line of the turn on show on top."""
        if not self.open:
            self.toggle()
        shown = self.lines[-KEPT:]
        start = f"--- Turn {self.app.recap.turn}:" if self.app.recap is not None else "--- Turn"
        self.panel.first = max((k for k, (line, _) in enumerate(shown) if line.startswith(start)), default=None)
        self.panel.refresh()

    def toggle(self) -> None:
        if self.open:
            self.panel.close()
            return
        self.panel = self.app.panels.open(Panel(
            "Game log", self._rows, keep=True, modal=False, room=WIDTH, tall=HEIGHT, end=True,
            buttons=[Button("Close", self.app.chrome.open_log, "G")],
            place=lambda size, edges: (edges[2] - size[0] - 2, 330 - size[1])))

    def _rows(self) -> list[Words]:
        return [Words(line, INK.get(tag, "grey1"), indent=6 if tag in ("talk", "deal") else 0) for line, tag in self.lines[-KEPT:]]

    def text(self) -> str:
        return "\n".join(line for line, _ in self.lines)

    def clear(self) -> None:
        self.lines = []

    def append(self, lines: list[tuple[str, str]]) -> None:
        self.lines += lines
        if self.open:
            self.panel.refresh()
