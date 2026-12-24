"""Deals in the window: the small menu at a rival's company panel, the answers to an offer, and the rivals' turn to
speak.

`Bargaining` is a part of the window (app.py), which holds its state. What could be said is suggest.py's list, and how
an offer to you looks is talk.py's. A rival that needs time to find its words does so on its own thread. The game
never waits for you: an offer that you leave alone goes away, and a mark at its company says that it still stands.
People who share the screen talk in their own turn, and hear first what was said to them in the meantime."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from ..components import Color
from ..interact import suggest, wording
from ..interact.bargains import ANSWER, OFFER
from ..interact.draft import Verdict
from ..interact.own_offer import OwnOffer
from ..interact.recap import Goods
from ..interact.suggest import Idea
from ..parley import BROKEN, EXPIRED, KEPT, LAPSED, Act, Message, Pact
from ..zones import purse
from .offer_panel import offer_panel
from .pacing import THINK_POLL_MS, Thought
from .panels import Button, Item, Panel, Row, Words
from .pixels import pixels
from .sheet import Sheet
from . import lettering

DIAL = 9                                      # the width of a - or a + beside a price
BALLOON = (".kkkkkkkkk.", "kwwwwwwwwwk", "kwkwwkwwkwk", "kwwwwwwwwwk", ".kkwwkkkkk.", "..kwk......", "..kk.......")
# What became of a deal: a tick, a torn sheet, a faded one.
FATES = {KEPT: (("........g", ".......gg", "......gg.", "g....gg..", "gg..gg...", ".gggg....", "..gg....."), {"g": "green"}),
         BROKEN: (("www...www", "wgw..wgww", "wggw..wgw", "wwww.wwww", "wgw..wggw", "wggw..wgw", "www...www"),
                  {"w": "red", "g": "grey1"}),
         LAPSED: ((".ssssss..", ".ss..ss..", ".ssssss..", ".s....s..", ".ssssss..", ".s...ss..", ".ssssss.."), {"s": "sand_dk"})}
FATES[EXPIRED] = FATES[LAPSED]
SETTLED = 2                                   # how many ended deals the menu still lists
MARK = (11, 12)                               # where the mark stands on a company panel: at the logo, as the numbers need the rest


@dataclass
class Offer(Item):
    """A line of the menu: an offer whose price has a - and a +, and whose crate changes its colour at a click."""
    idea: Idea = None
    companies: tuple = ()
    turned: Callable = None                   # (price steps, colour steps)

    def _parts(self) -> list:
        parts, dials = wording.phrase(self.idea.ask, self.idea.give, self.companies), {int: self.idea.prices, Color: self.idea.colors}
        found = []
        for part in parts:
            kind = Color if isinstance(part, Color) else int if isinstance(part, int) else str
            found.append((kind, part.strip() if kind is str else part, len(dials.pop(kind, ())) > 1))
        return found

    def _spaced(self) -> list:
        """The parts with the gap before each."""
        return [(0 if k == 0 or kind is str and part.startswith(",") else 4, kind, part, dial)
                for k, (kind, part, dial) in enumerate(self._parts())]

    @staticmethod
    def _w(kind, part, dial: bool) -> int:
        if kind is Color:
            return 10 + 7 * dial
        return lettering.width(f"${part}" if kind is int else part) + (2 * DIAL + 6 if dial else 0)

    def width(self) -> int:
        return 12 + sum(gap + self._w(*part) for gap, *part in self._spaced())

    def height(self, width: int) -> int:
        return lettering.LINE + 5

    def paint(self, sheet: Sheet, x, y, width, focus, first) -> None:
        lit = focus is not None
        ink = "ink" if lit else "white"
        if lit:
            sheet.box(x - 4, y, x + width + 4, y + self.height(width), "yellow")
        sheet.words(self.number, x, y + 3, "wood_dk" if lit else "yellow")
        sheet.spot(x - 4, y, x + width + 4, y + self.height(width), self.label, command=self.command, value=first)
        x += 12
        for gap, kind, part, dial in self._spaced():
            x, w = x + gap, self._w(kind, part, dial)
            if kind is Color:
                sheet.part(Goods((part.value,)), x, y + 3, str)
                if dial:                       # a small arrow down: there are others
                    for k in range(3):
                        sheet.box(x + 12 + k, y + 6 + k, x + 17 - k, y + 7 + k, ink)
                    sheet.spot(x - 1, y, x + w + 1, y + self.height(width), "colour", command=lambda: self.turned(0, 1), value=first)
            elif dial:
                for at, sign in ((x, -1), (x + w - DIAL, 1)):
                    end = sign == (-1 if part == self.idea.prices[0] else 1 if part == self.idea.prices[-1] else 0)
                    sheet.box(at, y + 2, at + DIAL, y + 13, "ink")
                    sheet.box(at + 1, y + 3, at + DIAL - 1, y + 12, "asphalt")
                    sheet.words("-" if sign < 0 else "+", at + 3, y + 3, "steel" if end else "white")
                    sheet.spot(at - 1, y, at + DIAL + 1, y + self.height(width), "price", command=lambda s=sign: self.turned(s, 0), value=first)
                words = f"${part}"
                sheet.words(words, x + DIAL + 3, y + 3, ink if lit else "yellow")
            else:
                sheet.words(f"${part}" if kind is int else part, x, y + 3, ink)
            x += w

    def turn(self, delta: int) -> bool:
        self.turned(*((delta, 0) if len(self.idea.prices) > 1 else (0, delta)))
        return True

    def type(self, name: str) -> bool:
        if name.lower() != "c" or len(self.idea.colors) < 2:
            return False
        self.turned(0, 1)
        return True


@dataclass
class Ended(Words):
    """A line with a small mark in front of it: a deal was kept, broken or lapsed."""
    kind: str = KEPT

    def __post_init__(self) -> None:
        self.indent = 13

    def paint(self, sheet: Sheet, x, y, width, focus, first) -> None:
        super().paint(sheet, x, y, width, focus, first)
        art = pixels(*FATES[self.kind])
        seen = art[..., 3] > 0
        sheet.a[y + self.gap:y + self.gap + art.shape[0], x:x + art.shape[1]][seen] = art[..., :3][seen]


class Bargaining:
    # --- the menu ------------------------------------------------------------------------------------
    def bargain(self, seat: int) -> None:
        """A rival's company panel was clicked: an offer of theirs that still waits comes back, or else the menu opens."""
        session = self.session
        if session.spectating or session.over or not session.bargains.on or seat == session.human:
            return
        if session.not_your_word:
            self.message(_sentence(session.not_your_word))
            return
        if self.bubbles.recall(seat):
            who = session.companies[seat]
            self.message(f"{who} waits for your answer. To talk about something else, click {who} again (T).")
            return
        self.hints.did("talk")
        self.partner, self.dialled = seat, {}
        name = session.companies[seat] if seat in session.humans else session.talk.names[seat]
        self.bargain_panel = self.panels.open(Panel(f"Talk to {name}", self._bargain_rows, modal=False, popup=True,
                                                    place=self._beside(seat)))
        self.chrome.refresh()

    def _beside(self, seat: int) -> Callable:
        """The place of a panel about a rival."""
        rect = self.scene.rect_of(purse(seat), self.drawn_state)
        (w, h), (x, y) = self.scene.size, rect.center

        def place(size, edges) -> tuple[int, int]:      # beside the board, whose goods and prices stay in sight
            return (round(rect.x1) + 2 if x < w / 2 else round(rect.x0) - size[0] - 2,
                    round(rect.y0) if y < h / 2 else round(rect.y1) - size[1])
        return place

    def own_offer(self) -> None:
        """An offer put together from parts, for the partner of the menu."""
        seat, session = self.partner, self.session
        offer = OwnOffer(session.display_state(), session.human, seat)

        def send() -> None:
            panel.close()
            self.say(offer.message())
        panel = offer_panel(offer, session, send, lambda: self.bargain(seat), self._beside(seat))
        self.bargain_panel = self.panels.open(panel)

    def partner_at(self, x: float, y: float) -> Optional[int]:
        """The rival whose company panel is here, if you can talk to them."""
        session = self.session
        if session is None or self.drawn_state is None or session.spectating or session.over or not session.bargains.on:
            return None
        return next((seat for seat in self.scene.cell_of if seat != session.human
                     and self.scene.rect_of(purse(seat), self.drawn_state).contains(x, y)), None)

    def next_partner(self) -> None:
        """The key for it: the menu of the next rival, first the one whose offer waits, or who plays or has just spoken."""
        session = self.session
        if session is None or session.spectating or session.over or not session.bargains.on:
            return
        rivals = [(session.human + k) % session.config.players for k in range(1, session.config.players)]
        if self.bargain_panel is not None and self.bargain_panel.open:
            self.bargain(rivals[(rivals.index(self.partner) + 1) % len(rivals)] if self.partner in rivals else rivals[0])
        else:
            asks = self.bubbles.offer or next(iter(session.offers()[::-1]), None)
            first = asks.speaker if asks is not None else session.committed.current
            self.bargain(first if first in rivals else rivals[0])

    def _bargain_rows(self) -> list[Row]:
        session, seat = self.session, self.partner
        me, companies = session.human, session.companies
        rows: list[Row] = []
        agreed, running = set(), session.bargains.between(me, seat)
        for pact in running:
            offer = pact.offer
            agreed |= {(term.deed, term.color) for term in (offer.ask, offer.give) if term is not None}
            for doer, term, done in ((offer.to, offer.ask, pact.asked), (offer.speaker, offer.give, pact.given)):
                if term is not None:
                    part = f"{wording.will(term, companies)}, done." if done else session.bargains.part(
                        pact, doer, session.committed, "your" if doer == me else "its")
                    whose = "Your" if doer == me else f"{companies[doer]}'s"
                    rows.append(Words(f"{whose} part: {part}",
                                      "yellow" if doer == me and not done else "grey2", gap=1))
        for fate in [fate for fate in session.bargains.settled(me, seat) if fate.pact not in running][-SETTLED:]:
            who = "You" if fate.doer == me else companies[fate.doer]
            what = {KEPT: "kept", BROKEN: "broke"}.get(fate.kind)
            text = f"{who} {what} a promise" if what else "It came to nothing"
            rows.append(Ended(f"{text}: {wording.will(fate.term, companies)}", "grey2", kind=fate.kind))
        records = [f"{who}: {found}" for who, found in (("You", wording.record(*session.bargains.word(me, seat))),
                                                        (companies[seat], wording.record(*session.bargains.word(seat, me)))) if found]
        if records:
            rows.append(Words(f"Promises so far. {'. '.join(records)}.", "grey1", gap=2))
        number = 1
        said: set = set()
        found = [self.dialled[idea.kind] if idea.kind in self.dialled else idea for idea in session.ideas(seat)]
        found = [idea for idea in map(lambda idea: self._new(idea, agreed), found) if idea is not None]
        for everyone in (False, True):
            ideas = [idea for idea in found if (idea.ask is None) == everyone]
            why = self._why_not(ideas[0].message(me, seat)) if ideas else ""
            if not everyone and not session.bargains.talks(seat):
                ideas, why = [], f"{companies[seat]} makes no deals"
            if everyone and ideas and not why:
                rows.append(Words("To everyone", "grey2", gap=2))
            if why and why not in said:
                rows.append(Words(_sentence(why), "grey2"))
                said.add(why)
            for idea in ideas if not why else ():
                rows.append(Offer(idea.kind, lambda i=idea: self._send(i), str(number), idea, companies,
                                  lambda price, color, i=idea: self._dial(i, price, color)))
                number += 1
            if not everyone and not why and session.bargains.talks(seat):
                rows.append(Item("Your own offer...", self.own_offer, str(number)))
                number += 1
                left = session.bargains.parley.offers_left(me, session.committed)
                rows.append(Words(f"You can make {left} more offer{'s' if left > 1 else ''} this turn.", "grey2"))
        return rows

    @staticmethod
    def _new(idea: Idea, agreed: set) -> Optional[Idea]:
        """The idea about a colour that is not agreed on yet, None if all of it is."""
        for _ in range(max(1, len(idea.colors))):
            if (idea.term.deed, idea.term.color) not in agreed:
                return idea
            idea = idea.turned(0, 1)
        return None

    def _why_not(self, message: Message) -> str:
        return self.session.bargains.refusal(message, self.session.committed)

    def _dial(self, idea: Idea, price: int, color: int) -> None:
        self.dialled[idea.kind] = idea.turned(price, color)
        self.bargain_panel.refresh()

    def _send(self, idea: Idea) -> None:
        seat = self.partner
        self.bargain_panel.close()
        self.say(idea.message(self.session.human, seat))

    # --- what you say --------------------------------------------------------------------------------
    def say(self, message: Message) -> Verdict:
        """One click, one word: no question whether you mean it."""
        session = self.session
        verdict = session.say(message)
        if not verdict:
            self.message(_sentence(verdict.reason))
            return verdict
        if message.act is Act.OFFER and message.to in session.humans:
            self.message(f"{session.companies[message.to]} will hear it in their turn.")
        self.hear_bots(True)
        if message.act is Act.ACCEPT:
            self.tell_part(session.bargains.running[-1])
        return verdict

    def tell_part(self, pact: Pact) -> None:
        """A deal moves nothing by itself: says who has to do what now, and until when."""
        session, me = self.session, self.session.human
        if me not in (pact.offer.speaker, pact.offer.to):
            return
        them = pact.offer.to if pact.offer.speaker == me else pact.offer.speaker
        mine, theirs = (session.bargains.part(pact, seat, session.committed, whose) for seat, whose in ((me, "your"), (them, "its")))
        self.message(f"Deal. Your part: {mine}" if mine else f"Deal. {session.companies[them]}'s part: {theirs} You have nothing to do.")

    def remind(self) -> None:
        """Once, as the last turn for it begins: what you have promised to do."""
        session = self.session
        due = session.bargains.due_now(session.human, session.committed) if session.human_to_move and not self.holding else []
        if due and self.bubbles.reminded != session.committed.turn:
            self.bubbles.reminded = session.committed.turn
            self.message(f"You promised to {' And to '.join(due)}")

    def answers(self, offer: Message) -> list[tuple[str, str, Message]]:
        """What can be said to an offer: (words, key, message)."""
        me, them, number = offer.to, offer.speaker, offer.number
        found = [("Yes", "Y", Message(me, Act.ACCEPT, them, about=number)), ("No", "N", Message(me, Act.DECLINE, them, about=number))]
        better = suggest.counter(offer, self.session.committed)
        if better is not None and not self._why_not(better):
            price = next((term.price for term in (better.give, better.ask) if term is not None and term.price is not None), None)
            found.append((f"${price}?" if price is not None else "You too?", "O", better))
        return found

    def answer(self, key: str) -> None:
        offer = self.bubbles.offer
        message = next((message for _, name, message in self.answers(offer) if name == key), None) if offer is not None else None
        if message is not None:
            self.say(message)

    def tell_news(self) -> None:
        """Several people at one screen: what was said to the one who has taken the controls while others played."""
        session = self.session
        if not session.shared or session.not_your_word or session.spectating or self.panels.modal:
            return
        news = [item for item in session.bargains.waiting_for(session.human, session.committed) if item.kind != OFFER]
        if not news:
            return
        session.bargains.told(session.human)
        rows: list[Row] = []
        for item in news:
            rows.append(Words(item.text, "white", gap=3) if item.kind == ANSWER else Ended(item.text, "white", gap=3, kind=item.kind))
            if item.said:
                rows.append(Words(f"{session.companies[item.seat]}: \"{item.said}\"", "grey2", indent=13))
        panel = Panel(f"Since your last turn, {session.companies[session.human]}", rows, [
            Button("Go on", lambda: (panel.close(), self.refresh()), "Enter", go=True)])
        self.panels.open(panel)

    # --- what the rivals say -------------------------------------------------------------------------
    @property
    def words_pending(self) -> bool:
        """Whether a rival has the word: nothing is played until it has used it."""
        return self.words is not None or self.session.talker is not None

    def hear_bots(self, spoken: bool = False) -> None:
        """Lets every rival that has the word speak. A slow one is waited for without stopping the window. `spoken`:
        whether something was said just before."""
        if self.words_after is not None:
            self.root.after_cancel(self.words_after)
            self.words_after = None
        session = self.session
        while session is not None and self.words_pending:
            if self.words is None:
                if self.thought is not None and self.thought.fits(session) and not self.thought.ready:
                    break                          # one bot at a time: it may be the same one
                seat = session.talker
                self.words = Thought(session, session.words_choice(), threaded=getattr(session.agents[seat], "slow", False))
                self.words.seat = seat
            if not self.words.ready:
                break
            words, self.words = self.words, None
            if words.session is session:
                said = session.words_play(words.seat, words.move())
                spoken = bool(said) or spoken
                if any(message.act is Act.ACCEPT and message.to == session.human for message in said or ()):
                    self.tell_part(session.bargains.running[-1])
        if session is not None and self.words_pending:
            self.words_after = self.root.after(THINK_POLL_MS, self.hear_bots)
        elif session is not None:
            self._think_ahead()
        if spoken:
            self._append_log()
            self.bubbles.listen()
            self.place_deal_marks()

    @property
    def offer_waits(self) -> bool:
        """Whether the one who plays next has an offer on show: it thinks once you have answered or gone on."""
        bubbles = self.bubbles
        return bubbles.offer is not None and not bubbles.passed and self.session.actor == bubbles.offer.speaker

    def toggle_bargains(self) -> None:
        self.bargaining.set(not self.bargaining.get())
        if self.session is not None:
            self.session.bargains.on = self.bargaining.get()
            self.bubbles.forget_offer()
            self.place_deal_marks()

    def place_deal_marks(self) -> None:
        """A small balloon at every rival you can talk to: grey, white if you have a deal, yellow if their offer waits."""
        self.bubbles.paper.place()
        self.renderer.clear("deals")
        session = self.session
        if session is None or session.spectating or session.over or self.scene is None or self.drawn_state is None:
            return
        shown = self.bubbles.offer
        asking = {offer.speaker for offer in session.offers() if shown is None or offer.number != shown.number}
        for seat in range(session.config.players):
            deal = bool(session.bargains.between(session.human, seat))
            if seat == session.human or not (deal or seat in asking or session.bargains.on):
                continue
            rect = self.scene.rect_of(purse(seat), self.drawn_state)
            picture = pixels(BALLOON, {"k": "ink", "w": "yellow" if seat in asking else "white" if deal else "grey2"})
            self.renderer.stamp(picture, *self.renderer.to_canvas(rect.x0 + MARK[0], rect.y0 + MARK[1]), "deals")


def _sentence(reason: str) -> str:
    return f"{reason[:1].upper()}{reason[1:]}."
