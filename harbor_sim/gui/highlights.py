"""What is highlighted on the table: the running action's places, the keyboard's and the selection's marks.

`Highlights` is a part of the window (app.py), which holds its state. How a mark looks is outlines.py's."""

from __future__ import annotations

from ..interact.flow_run import CardAction, Place
from ..zones import ZoneKind
from .keys import Mode
from .outlines import plate
from .select import Item


class Highlights:
    def show_places(self, zones) -> None:
        """The corners of the places the running action can use now."""
        self.renderer.highlight([quad for zone, quad, _ in self.scene.zone_rects(self.drawn_state, zones)
                                 if zone in zones], "flow", "place")

    @property
    def buying_on(self) -> bool:
        """Whether something was bought and priced, and more may be: the purchase goes on, or anything else starts."""
        flow = self.session.flow if self.session else None
        return (flow is not None and isinstance(flow.step, Place) and flow.step.goes_on and flow.taken > 0
                and not self.selection.chosen and not any(zone.kind is ZoneKind.IN_HAND for zone in flow.staged)
                and self.session.ahead() is not None)

    def going_on_text(self) -> str:
        """How a purchase under way goes on, for the note over the controls."""
        if self.session is None or self.session.pending_commit or not self.buying_on:
            return ""
        flow = self.session.flow
        verb = "Loaded" if not flow.draft.cost and flow.flow.action is not CardAction.HARBOR_PURCHASE else "Bought"
        cost = f" for ${flow.draft.cost}" if flow.draft.cost else ""
        more = "Take more, or go on with anything else." if self.selection.pickable else "Go on with anything else."
        return f"{verb} {flow.taken}{cost}. {more}"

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
        """Draws the keyboard's and the selection's marks: the highlighted container, the selected ones,
        where they may go, or the highlighted option's places; then the
        controls' prompt, options and key hint."""
        renderer, selection, mode = self.renderer, self.selection, self.keys.mode()
        for tag in ("keys", "keys-chosen", "keys-cursor", "keys-plates"):
            renderer.clear_highlight(tag)
        if mode in (Mode.PRICE, Mode.PICK):
            targets = selection.all_targets() if selection.chosen or mode is Mode.PRICE and not self.buying_on else []
            places = [quad for zone, quad, _ in self.scene.zone_rects(self.drawn_state, targets) if zone in targets]
            renderer.highlight(places, "keys")
            renderer.highlight([self._round(item, 1) for item in selection.chosen], "keys-chosen", "chosen")
            if selection.cursor is not None:
                renderer.highlight([self._round(selection.cursor, 3)], "keys-cursor", "cursor")
            if mode is Mode.PICK:              # each container a number: its digit selects it
                for number, item in enumerate(selection.pickable[:10], start=1):
                    box = renderer.sprites[selection.sprite_of[item]].quad.bbox
                    self._plate(number % 10, box.x0, box.y0)
        elif mode is Mode.CHOOSE:
            flow = self.session.flow
            options = list(flow.options())
            if options:
                zones = set(flow.step.zones(flow, options[min(self.keys.option, len(options) - 1)]))
                renderer.highlight([quad for zone, quad, _ in self.scene.zone_rects(self.drawn_state, zones)
                                    if zone in zones], "keys", "option")
        if panel and self.session is not None:
            self.chrome.refresh()

    def _plate(self, digit: int, x: float, y: float) -> None:
        """A key's plate over the top left corner of a piece."""
        g = self.renderer.grid
        cx, cy = self.renderer.to_canvas(x, y)
        self.renderer.stamp(plate(digit), cx - 5 * g, cy - 5 * g, "keys-plates")

    def _round(self, item: Item, pad: float):
        """The piece's outline, a little outside it."""
        pad *= self.renderer.grid / self.renderer.scale
        return self.renderer.sprites[self.selection.sprite_of[item]].quad.grown(pad)
