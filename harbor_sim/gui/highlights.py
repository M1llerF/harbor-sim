"""What is highlighted on the table: the running action's places, the keyboard's and the selection's marks.

`Highlights` is a part of the window (app.py), which holds its state."""

from __future__ import annotations

from .keys import Mode
from .renderer import HIGHLIGHT
from .select import Item

FLOW_DASH = (6, 4)
CURSOR = "#ffffff"
CHOSEN = "#3fd0ff"


class Highlights:
    def show_places(self, zones) -> None:
        """The places the running action can use now, outlined with dashes."""
        self.renderer.highlight([quad for zone, quad, _ in self.scene.zone_rects(self.drawn_state, zones)
                                 if zone in zones], tag="flow", dash=FLOW_DASH)

    def picked_text(self) -> str:
        """The selection, for the controls: how many containers, and what buying them costs."""
        chosen = self.selection.chosen
        if not chosen:
            return ""
        flow = self.session.flow if self.session else None
        cost = 0
        if flow is not None and not self.selection.pricing():
            cost = sum(item.zone.key for item in chosen if isinstance(item.zone.key, int)
                       and item.zone.owner != self.session.human)
        return f"{len(chosen)} selected" + (f" (${cost})" if cost else "")

    def show_keys(self, panel: bool = True) -> None:
        """Draws the keyboard's and the selection's marks: the highlighted container (white), the
        selected ones (blue), where they may go (yellow, each price lot with its key), or the
        highlighted option's places; then the panel's prompt, options and key hint."""
        canvas = self.canvas
        canvas.delete("keys")
        mode = self.keys.mode()
        selection = self.selection
        ui = self.renderer.ui
        if mode is Mode.PICK:                  # each container a number: its digit selects it
            for number, item in enumerate(selection.items[:10], start=1):
                self._badge(item, str(number % 10))
        if mode in (Mode.PRICE, Mode.PICK):
            for item in selection.chosen:
                self._mark(item, CHOSEN, ui(3), max(2, round(ui(3))))
            if selection.cursor is not None:
                self._mark(selection.cursor, CURSOR, ui(6), max(2, round(ui(3))))
            targets = selection.all_targets()
            me = self.session.human
            badge = max(14, ui(20))
            for zone, quad, _ in self.scene.zone_rects(self.drawn_state, targets):
                if zone not in targets:
                    continue
                canvas.create_polygon(*self.renderer._points(quad), fill="", outline=HIGHLIGHT,
                                      width=max(2, round(ui(3))), tags=("keys",))
                if mode is Mode.PRICE and zone.owner == me and isinstance(zone.key, int):
                    x, y = self.renderer.to_canvas(quad.bbox.x0, quad.bbox.y0)
                    canvas.create_rectangle(x, y, x + badge, y + badge, fill=HIGHLIGHT, outline="", tags=("keys",))
                    canvas.create_text(x + badge / 2, y + badge / 2, text=str(zone.key), font=self.renderer.font(17),
                                       fill="#1d2a38", tags=("keys",))
        elif mode is Mode.CHOOSE:
            flow = self.session.flow
            options = list(flow.options())
            if options:
                value = options[min(self.keys.option, len(options) - 1)]
                zones = set(flow.step.zones(flow, value))
                for zone, quad, _ in self.scene.zone_rects(self.drawn_state, zones):
                    if zone in zones:
                        canvas.create_polygon(*self.renderer._points(quad), fill="", outline=CURSOR,
                                              width=max(2, round(ui(4))), tags=("keys",))
        if panel and self.session is not None:
            self.chrome.refresh()

    def _badge(self, item: Item, text: str) -> None:
        """A small number plate on a container's top-left corner."""
        index = self.selection.sprite_of.get(item)
        if index is None:
            return
        box = self.renderer.sprites[index].quad.bbox
        x, y = self.renderer.to_canvas(box.x0, box.y0)
        size = max(12, self.renderer.ui(16))
        self.canvas.create_rectangle(x - size / 2, y - size / 2, x + size / 2, y + size / 2, fill=HIGHLIGHT,
                                     outline="#1d2a38", tags=("keys",))
        self.canvas.create_text(x, y, text=text, font=self.renderer.font(13), fill="#1d2a38", tags=("keys",))

    def _mark(self, item: Item, colour: str, pad: float, width: int) -> None:
        index = self.selection.sprite_of.get(item)
        if index is None:
            return
        box = self.renderer.sprites[index].quad.bbox
        x0, y0 = self.renderer.to_canvas(box.x0, box.y0)
        x1, y1 = self.renderer.to_canvas(box.x1, box.y1)
        self.canvas.create_rectangle(x0 - pad, y0 - pad, x1 + pad, y1 + pad, outline=colour, width=width,
                                     tags=("keys",))
