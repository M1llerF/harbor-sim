"""What is highlighted on the table: the running action's places, the keyboard's and the selection's marks.

`Highlights` is a part of the window (app.py), which holds its state. How a mark looks is outlines.py's."""

from __future__ import annotations

import numpy as np

from ..interact.flow_run import CardAction, Choose, Place
from ..state import LotKind, Side
from ..zones import ZoneId, ZoneKind, bank_bid
from . import lettering
from .keys import Mode
from .outlines import joined
from .select import Item
from .tools.pixel.art.master import MASTER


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
        if self.session is None or self.session.pending_commit:
            return ""
        if self.bidding_containers:
            return self._bid_help(flow)
        if flow is not None and flow.flow.action is CardAction.BID and isinstance(flow.step, Choose) and flow.step.field == "sealed":
            return (f"{flow.prompt[:-1]} for {self.session.names[flow.view.state.delivery.deliverer]}'s cargo? "
                    "You cannot change it after that. Back changes it now.")
        cursor = self.selection.cursor
        if cursor is not None and cursor.zone.kind is ZoneKind.IN_HAND and self.tutorial is None and self.keys.mode() is Mode.PRICE:
            return self._price_help(flow, cursor)
        if self.takes_nothing and self.tutorial is None:
            return "Nothing is chosen here yet. " + ("Click what you want." if self.keys.mouse else "Space chooses the one in the frame.")
        if not self.buying_on:
            return ""
        flow = self.session.flow
        verb = "Loaded" if not flow.draft.cost and flow.flow.action is not CardAction.HARBOR_PURCHASE else "Bought"
        cost = f" for ${flow.draft.cost}" if flow.draft.cost else ""
        more = "Take more, or go on with anything else." if self.selection.pickable else "Go on with anything else."
        return f"{verb} {flow.taken}{cost}. {more}"

    def _price_help(self, flow, item: Item) -> str:
        """How the new goods get their prices, and what happens to those that get none."""
        left, last = len(self.selection.items_in(item.zone)), flow.last_price(item.zone)
        mouse, colour = self.keys.mouse, item.token.color.value
        how = f"Click a price for the {colour} one" if mouse else f"A number prices the {colour} one"
        if left == 1:
            return f"{how}." if last is None else f"{how}. {'Done' if mouse else 'Enter'} gives it ${last} too."
        rest = f"gives them ${last} too" if last is not None else "leaves the prices to the game"
        return (f"{left} without a price. {how}, then the next. " + ("" if mouse else "Ctrl+A and a number prices them all. ")
                + f"{'Done' if mouse else 'Enter'} {rest}.")

    @property
    def bidding_containers(self) -> bool:
        """Whether containers are being put into a bid for the Bank's cash."""
        flow = self.session.flow if self.session else None
        return flow is not None and flow.flow.action is CardAction.CALL_BANK and isinstance(flow.step, Place)

    @staticmethod
    def _bid_help(flow) -> str:
        need, have = flow.step.minimum(flow), flow.taken
        auction = flow.view.state.bank.auction_on(LotKind.CASH)
        leads = f"{flow.view.state.players[auction.bidder].color.value.title()} leads with {auction.bid_size}. " if auction else ""
        if have < need:
            return f"{leads}Put {need - have} {'more' if have else 'or more'} on the Bank's counter: drag, or select and press Enter."
        change = "" if auction else " Click another cash lot to bid for that one."
        return f"{leads}Your bid of {have} would lead. Done makes it. Click a container on the counter to take it back.{change}"

    def bid_words(self) -> list[str]:
        """How many containers lie in the bid that is being made, and how many it takes, for the controls."""
        flow, chosen = self.session.flow, len(self.selection.chosen)
        need = flow.step.minimum(flow)
        return [f"{flow.taken} in, {f'{chosen} selected, ' if chosen else ''}" + (f"need {need}" if flow.taken < need else "enough")]

    def money_words(self) -> list[str]:
        """What can be bid, beside a bid of money."""
        flow = self.session.flow
        cash, options = flow.view.me.cash, flow.options()
        if not isinstance(options, range):
            return []
        return [f"have ${cash}"] + ([f"max ${options[-1]}"] if options and options[-1] > cash else [])

    def _tally(self) -> None:
        """The count on the Bank's counter: what lies in the bid of what it takes, green once it would lead."""
        self.renderer.clear("tally")
        if not self.bidding_containers:
            return
        flow = self.session.flow
        need, have = flow.step.minimum(flow), flow.taken
        words = f"BID {have}" if have >= need else f"{have}/{need}"
        picture = np.zeros((9, lettering.width(words) + 5, 4), np.uint8)
        picture[...] = (*MASTER["green_dk" if have >= need else "ink"], 255)
        lettering.stamp(picture, words, 3, 1, MASTER["white" if have >= need else "yellow"])
        half = self.scene.rect_of(bank_bid(flow.me, Side.FACTORY), self.drawn_state)
        at = round(half.x1) - picture.shape[1] // 2, round(half.y1) - 9
        self.renderer.stamp(picture, *self.renderer.to_canvas(*at), "tally")

    def picked_text(self) -> str:
        """The selection, for the controls: which containers (or how many), and what buying them costs."""
        chosen = self.selection.chosen
        if not chosen:
            return ""
        flow = self.session.flow if self.session else None
        cost = 0
        if flow is not None and not self.selection.pricing():
            cost = sum(item.zone.key for item in chosen if isinstance(item.zone.key, int)
                       and item.zone.owner != self.session.human)
        colours = [item.token.color.value for item in chosen]
        what = (str(len(chosen)) if len(chosen) > 2 else " and ".join(colours) if len(set(colours)) == len(colours) else f"2 {colours[0]}")
        return f"{what} selected" + (f" (${cost})" if cost else "")

    def show_keys(self, panel: bool = True) -> None:
        """Draws the keyboard's and the selection's marks: the highlighted container, the selected ones,
        where they may go, or the highlighted option's places. Then the
        strip shows the step."""
        renderer, selection, mode = self.renderer, self.selection, self.keys.mode()
        for tag in ("keys", "keys-chosen", "keys-cursor", "keys-laid"):
            renderer.clear_highlight(tag, now=False)
        flow = self.session.flow if self.session else None
        bid_on = [zone for zone in flow.choices.values() if isinstance(zone, ZoneId)
                  and zone.kind in (ZoneKind.BANK_LOT, ZoneKind.BANK_CASH)] if flow is not None else []
        renderer.highlight(self._shapes(bid_on), "bid-on", "meant", now=False)
        if mode in (Mode.PRICE, Mode.PICK):
            if selection.chosen or mode is Mode.PRICE and not self.buying_on:
                targets = selection.all_targets()
            else:                              # nothing in hand yet: the places something can be taken from
                targets = [zone for zone, _ in selection.groups if zone.kind is not ZoneKind.IN_HAND]
            renderer.highlight(self._shapes(targets), "keys", now=False)
            renderer.highlight([self._round(item, 2) for item in selection.chosen], "keys-chosen", "chosen", now=False)
            if selection.cursor is not None and not (mode is Mode.PICK and self.keys.mouse):    # (the mouse needs no frame)
                renderer.highlight([self._round(selection.cursor)], "keys-cursor", "cursor", now=False)
            if self.bidding_containers:
                laid = [self._round(item) for item in selection.items if selection.returnable(item)]
                renderer.highlight(laid, "keys-laid", "laid", now=False)
        elif mode is Mode.CHOOSE:
            options = list(flow.options())
            if options and self.keys.missed is None:
                zones = set(flow.step.zones(flow, options[min(self.keys.option, len(options) - 1)]))
                renderer.highlight(joined(self._shapes(zones)), "keys", "option", now=False)
        renderer.show_marks()
        self._tally()
        if panel and self.session is not None:
            self.chrome.refresh()

    def _round(self, item: Item, grow: int = 1):
        """The line round a piece, just outside it."""
        return self.renderer.shapes.piece(self.renderer.sprites[self.selection.sprite_of[item]], grow)
