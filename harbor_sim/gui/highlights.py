"""What is highlighted on the table: the running action's places, the keyboard's and the selection's marks.

`Highlights` is a part of the window (app.py), which holds its state. How a mark looks is outlines.py's."""

from __future__ import annotations

from ..interact.flow_run import CardAction, Place
from ..zones import ZoneId, ZoneKind
from .keys import Mode
from .outlines import joined
from .select import Item


class Highlights:
    def show_places(self, zones) -> None:
        """The places the running action can use now. A tray has a frame of its own."""
        self.renderer.highlight(self._shapes(zone for zone in zones if zone.kind is not ZoneKind.IN_HAND), "flow", now=False)

    def _shapes(self, zones) -> list:
        return self.renderer.shapes.places(zones, self.drawn_state)

    @property
    def buying_on(self) -> bool:
        """Whether something was bought and priced, and more may be: the purchase goes on, or anything else starts."""
        flow = self.session.flow if self.session else None
        return (flow is not None and isinstance(flow.step, Place) and flow.step.goes_on and flow.taken > 0
                and not self.selection.chosen and not any(zone.kind is ZoneKind.IN_HAND for zone in flow.staged)
                and self.session.ahead() is not None)

    def going_on_text(self) -> str:
        """How a purchase under way goes on, or what a tie asks, for the note over the controls."""
        flow = self.session.flow if self.session else None
        if flow is not None and flow.tied_at is not None:
            others = [name for seat, name in enumerate(self.session.names)
                      if seat != flow.me and seat in flow.view.state.delivery.candidates]
            return (f"You tied with {' and '.join(others)} for the top bid, at ${flow.tied_at}. Your ${flow.tied_at} stays in, and you "
                    "get it back if you do not win. Now add to it with a second sealed bid, or add $0.")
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
        where they may go, or the highlighted option's places, then the
        controls' prompt, options and key hint."""
        renderer, selection, mode = self.renderer, self.selection, self.keys.mode()
        for tag in ("keys", "keys-chosen", "keys-cursor"):
            renderer.clear_highlight(tag, now=False)
        flow = self.session.flow if self.session else None
        bid_on = [zone for zone in flow.choices.values() if isinstance(zone, ZoneId)
                  and zone.kind in (ZoneKind.BANK_LOT, ZoneKind.BANK_CASH)] if flow is not None else []
        renderer.highlight(self._shapes(bid_on), "bid-on", "chosen", now=False)
        if mode in (Mode.PRICE, Mode.PICK):
            if selection.chosen or mode is Mode.PRICE and not self.buying_on:
                targets = selection.all_targets()
            else:                              # nothing in hand yet: the places something can be taken from
                targets = [zone for zone, _ in selection.groups if zone.kind is not ZoneKind.IN_HAND]
            renderer.highlight(self._shapes(targets), "keys", now=False)
            renderer.highlight([self._round(item) for item in selection.chosen], "keys-chosen", "chosen", now=False)
            if selection.cursor is not None:
                renderer.highlight([self._round(selection.cursor)], "keys-cursor", "cursor", now=False)
        elif mode is Mode.CHOOSE:
            options = list(flow.options())
            if options:
                zones = set(flow.step.zones(flow, options[min(self.keys.option, len(options) - 1)]))
                renderer.highlight(joined(self._shapes(zones)), "keys", "option", now=False)
        renderer.show_marks()
        if panel and self.session is not None:
            self.chrome.refresh()

    def _round(self, item: Item):
        """The line round a piece, just outside it."""
        return self.renderer.shapes.piece(self.renderer.sprites[self.selection.sprite_of[item]], 1)
