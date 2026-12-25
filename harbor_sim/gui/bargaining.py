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
from ..decisions import ChooseAction
from ..interact import wording
from ..interact.bargains import ANSWER, OFFER
from ..interact.draft import Verdict
from ..interact.recap import Goods
from ..interact.suggest import Idea
from ..parley import BROKEN, COUNTERS, EXPIRED, KEPT, LAPSED, Act, Deed, Message, Pact
from ..zones import purse
from . import company_panel
from .answers import answers_panel
from .choices import MINUS, PLUS
from .deal_rows import Marked, Reply
from .offer_panel import offer_panel
from .pacing import THINK_POLL_MS, Thought
from .panels import Button, Item, Panel, Row, Words
from .pixels import pixels
from .sheet import Sheet
from .tools.pixel.art import deal_marks as marks
from . import lettering

DIAL = 9                                      # the width of a - or a + beside a price
FATES = {KEPT: marks.KEPT, BROKEN: marks.BROKEN, EXPIRED: marks.EXPIRED, LAPSED: marks.LAPSED}     # what became of a deal
PROMISES = 610                                # pixels for what you have promised, while you play
OTHERS_SHOWN = 6                              # lines of the others' talk that somebody sees who takes the controls
PICKS = "YUI"                                                   # a yes to an offer that lets you pick one of several companies
TALK_KEYS = frozenset({"t", "d", "y", "u", "i", "n", "o", "question"})     # what the table still does while a panel for talk is open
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
        if name in PLUS or name in MINUS:
            self.turned(1 if name in PLUS else -1, 0)
            return True
        if name.lower() != "c" or len(self.idea.colors) < 2:
            return False
        self.turned(0, 1)
        return True


def ended(text: str, colour: str, kind: str, gap: int = 0) -> Marked:
    """A line with the sign of what became of a deal in front of it."""
    return Marked(text, colour, gap=gap, art=FATES[kind])


class Bargaining:
    # --- the menu ------------------------------------------------------------------------------------
    def bargain(self, seat: int) -> None:
        """A rival's company panel was clicked: their panel opens, with their offer on top if one waits."""
        session = self.session
        if session.spectating or session.over or not session.bargains.on or seat == session.human:
            return
        if session.not_your_word:
            self.message(_sentence(session.not_your_word))
            return
        self.hints.did("talk")
        again = self.bargain_panel is not None and self.bargain_panel.open and self.partner in session_rivals(session)
        page = self.bargain_panel.tab if again and self.bargain_panel.tab else "talk"        # (T looks at the same of the next one)
        self.partner, self.dialled = seat, {}
        name = session.companies[seat] if seat in session.humans else session.talk.names[seat]
        self._open_company(name, seat, page)
        self.chrome.refresh()

    def own_deals(self, page: str = "now") -> None:
        """Your own company panel was clicked: your agreements, by what became of them. Again closes it."""
        session = self.session
        if session is None or session.spectating or session.handing is not None or self.drawn_state is None:
            return
        if self.bargain_panel is not None and self.bargain_panel.open and self.partner == session.human:
            self.bargain_panel.close()
            return
        self.hints.did("deals")
        self.partner = session.human
        self._open_company("Your deals", session.human, page)

    def _open_company(self, name: str, seat: int, page: str) -> None:
        """The panel of a company with its pages, beside its board."""
        def rows() -> list[Row]:
            if panel.tab != shown[0]:              # what was said is read from its end
                shown[0], panel.end = panel.tab, panel.tab == "said"
            return self._bargain_rows() if panel.tab == "talk" else company_panel.rows(self, seat, panel.tab, self.session.past)
        shown = [None]
        panel = Panel(name, rows, modal=False, popup=True, place=self._beside(seat), tab=page, tall=company_panel.TALL, passes=TALK_KEYS,
                      corner="Tab: page" if seat == self.session.human else "Tab: page  T: next rival",
                      tabs=lambda: company_panel.pages(self, seat, self.session.past))
        self.bargain_panel = self.panels.open(panel)

    def _beside(self, seat: int) -> Callable:
        """The place of a panel about a rival."""
        rect = self.scene.rect_of(purse(seat), self.drawn_state)
        (w, h), (x, y) = self.scene.size, rect.center

        def place(size, edges) -> tuple[int, int]:      # beside the board, whose goods and prices stay in sight
            return (round(rect.x1) + 2 if x < w / 2 else round(rect.x0) - size[0] - 2,
                    round(rect.y0) if y < h / 2 else round(rect.y1) - size[1])
        return place

    def own_offer(self) -> None:
        """An offer put together from parts, first for the partner of the panel."""
        seat = self.partner
        self._open_builder(self.session.own_offer(seat), seat, lambda: self.bargain(seat), lambda: None)

    def counter(self, offer: Message) -> None:
        """The answer to an offer with other terms: the same panel, with theirs turned round. Then back to where it was."""
        after = self.show_answers if self.answers_open else lambda: self.bargain_panel.close()
        self._open_builder(self.session.counter(offer), offer.speaker, self.show_answers, after)

    def _open_builder(self, offer: OwnOffer, seat: int, back: Callable[[], object], after: Callable[[], object]) -> None:
        def send() -> None:
            if offer.problem or offer.unchanged:   # (the panel says why)
                return
            panel.close()
            self.say_all(offer.messages())
            after()
        panel = offer_panel(self, offer, send, back, self._beside(seat))
        self.bargain_panel = self.panels.open(panel)

    def own_at(self, x: float, y: float) -> bool:
        """Whether your own company panel is here."""
        session = self.session
        return (session is not None and self.drawn_state is not None and not session.spectating
                and self.scene.rect_of(purse(session.human), self.drawn_state).contains(x, y))

    def partner_at(self, x: float, y: float) -> Optional[int]:
        """The rival whose company panel is here, if you can talk to them."""
        session = self.session
        if session is None or self.drawn_state is None or session.spectating or session.over or not session.bargains.on:
            return None
        return next((seat for seat in self.scene.cell_of if seat != session.human
                     and self.scene.rect_of(purse(seat), self.drawn_state).contains(x, y)), None)

    def next_partner(self) -> None:
        """The key for it: the panel of the next rival, first the one whose offer waits, or who plays. Several offers that
        wait come together first."""
        session = self.session
        if session is None or session.spectating or session.over or not session.bargains.on:
            return
        rivals = sorted(session_rivals(session), key=lambda seat: (seat - session.human) % session.config.players)
        if self.bargain_panel is not None and self.bargain_panel.open:
            self.bargain(rivals[(rivals.index(self.partner) + 1) % len(rivals)] if self.partner in rivals else rivals[0])
        elif len(session.offers()) > 1 and not self.answers_open:
            self.show_answers()
        else:
            asks = self.bubbles.offer or next(iter(session.offers()[::-1]), None)
            first = asks.speaker if asks is not None else session.committed.current
            self.bargain(first if first in rivals else rivals[0])

    def _bargain_rows(self) -> list[Row]:
        session, seat = self.session, self.partner
        me, companies = session.human, session.companies
        rows: list[Row] = []
        offers = session.offers()
        for offer in offers:
            if offer.speaker == seat:
                rows += [Words("They offer you", "grey2"), self.reply_row(offer)]
        if len(offers) > 1:
            rows.append(Item(f"See all {len(offers)} offers to you", self.show_answers, "9"))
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
                rows.append(Item("Your own offer...", self.own_offer, "0"))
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

    def say_all(self, messages: list[Message]) -> None:
        """An offer to one, or the same to several. What several say to it then comes together in one panel."""
        if len(messages) == 1:
            self.say(messages[0])
            return
        session = self.session
        verdict = session.say_all(messages)
        self.message(f"{verdict.reason[:1].upper()}{verdict.reason[1:]}." if verdict.reason else "")
        self.not_asked[session.human] = verdict.reason if verdict else ""
        if verdict:
            self.asked[session.human] = next(m for m in reversed(session.bargains.parley.messages) if m.group is not None)
            self.show_answers()
            self.hear_bots(True)

    def show_answers(self) -> None:
        """The offers that wait for you, and what was said to your last offer to several, all in one panel."""
        left = self.scene.size[0] / 2
        self.answers_shown = self.panels.open(answers_panel(self, lambda size, edges: (round(left - size[0] / 2), 8)))
        self.bubbles.listen()

    def panel_closed(self, panel: Panel) -> None:
        """An offer that was in the panel of answers and still waits has its bubble again."""
        if panel is self.answers_shown and self.session is not None:
            self.bubbles.listen()

    @property
    def answers_open(self) -> bool:
        return self.answers_shown is not None and self.answers_shown.open

    def reply_row(self, offer: Message) -> Reply:
        """An offer to you with the buttons that answer it."""
        session = self.session
        said = "\n".join(self.expected(offer)) or " ".join(filter(None, (
            wording.sentence(offer.ask, offer.give, session.companies), wording.whence(offer, session.committed))))
        return Reply(offer.speaker, said, self.answers(offer), lambda seat: session.committed.players[seat].color.value)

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

    def expected(self, offer: Message) -> list[str]:
        """What a yes would mean for each side and until when, as its speaker says it. Nothing if something is left open."""
        session = self.session
        return [] if offer.is_open or offer.choices else wording.expected(offer, session.human, session.state, session.companies, spoken=True)

    def promised_text(self) -> str:
        """What others expect of you in your turn, as long as you play it, as much as goes in a line."""
        session = self.session
        if session is None or session.over or not session.human_to_move or session.pending_commit or not isinstance(session.state.pending, ChooseAction):
            return ""
        me, found = session.human, []
        for pact in session.bargains.running if session.bargains.on else ():
            if me in (pact.offer.speaker, pact.offer.to) and (part := session.bargains.part(pact, me, session.state)):
                them = pact.offer.to if pact.offer.speaker == me else pact.offer.speaker
                found.append(f"{session.companies[them]} expects you to {part}" if not part.startswith(("once", "nothing")) else f"Your deal with {session.companies[them]}: {part}")
        lines = [" ".join(found[:n]) + (f" And {len(found) - n} more (D)." if n < len(found) else "") for n in range(len(found), 0, -1)]
        return next((line for line in lines if lettering.width(line) <= PROMISES), lines[-1]) if lines else ""

    def answers(self, offer: Message) -> list[tuple[str, str, Callable[[], object]]]:
        """What can be said to an offer: (words, key, what it does). One that leaves something open cannot simply be taken."""
        me, them, number = offer.to, offer.speaker, offer.number
        say = lambda pick=None: self.say(Message(me, Act.ACCEPT, them, about=number, pick=pick))  # noqa: E731
        found = [] if offer.is_open else [("Yes", "Y", say)] if not offer.choices else [
            (f"Yes, {self.session.companies[seat]}", key, lambda seat=seat: say(seat)) for key, seat in zip(PICKS, offer.choices)]
        found.append(("No", "N", lambda: self.say(Message(me, Act.DECLINE, them, about=number))))
        if self.session.bargains.parley.depth(offer) < COUNTERS:
            found.insert(0 if offer.is_open else len(found), ("Your offer" if offer.is_open else "Other terms", "O", lambda: self.counter(offer)))
        return found

    def answer(self, key: str) -> None:
        offer = self.bubbles.offer
        command = next((command for _, name, command in self.answers(offer) if name == key), None) if offer is not None else None
        if command is not None:
            command()

    def tell_news(self) -> None:
        """Several people at one screen: what was said to the one who has taken the controls while others played."""
        session = self.session
        if not session.shared or session.not_your_word or session.spectating or self.panels.modal:
            return
        news = [item for item in session.bargains.waiting_for(session.human, session.committed) if item.kind != OFFER]
        first = self.caught_up.get(session.human) != session.committed.turn
        others = company_panel.among_others(self, session.past) if first else []
        self.caught_up[session.human] = session.committed.turn
        session.bargains.told(session.human)
        if not news and not others:
            return
        def go_on() -> None:
            panel.close()
            self.refresh()
            self.ask_quicker()
            if len(session.offers()) > 1:
                self.show_answers()
        rows: list[Row] = []
        for item in news:
            rows.append(Words(item.text, "white", gap=3) if item.kind == ANSWER else ended(item.text, "white", item.kind, gap=3))
            if item.said:
                rows.append(Words(f"{session.companies[item.seat]}: \"{item.said}\"", "grey2", indent=13))
        if others:
            rows += [Words("Among the others", "yellow", gap=5 if news else 0), *others[-OTHERS_SHOWN:], Words("All that was said is behind your company's name (D).", "grey2", gap=2)]
        panel = Panel(f"Since your last turn, {session.companies[session.human]}", rows, [
            Button("Go on", go_on, "Enter", go=True)])
        self.panels.open(panel)

    def ask_quicker(self) -> None:
        """Somebody else took what a deal of yours was about: whether it stays a turn longer, or is off."""
        session = self.session
        pact = next(iter(session.quicker()), None)
        if pact is None or self.panels.modal:
            return
        me, offer, companies = session.human, pact.offer, session.companies
        them = offer.to if offer.speaker == me else offer.speaker
        buys = next(duty for duty in pact.open if duty.term.deed is Deed.BUY)
        first = companies[session.bargains.first(pact)]
        buyer, seller = ("You", companies[them]) if buys.who == me else (companies[them], "You")
        def say(act: Act) -> None:
            panel.close()
            self.say(Message(me, act, them, about=offer.number))
            self.ask_quicker()
        text = [f"{first} bought it first. Nobody broke a promise.",
                f"Keep it: {buyer} {'get' if buyer == 'You' else 'gets'} one more turn to {wording.will(buys.term, companies)}"
                f", if {seller} {'have' if seller == 'You' else 'has'} it for sale again by then.",
                "Cancel it: the deal is off, for both of you."]
        panel = Panel(f"Your deal with {companies[them]}", [
            Words(f"{'You' if offer.speaker == me else companies[them]}: \"{wording.sentence(offer.ask, offer.give, companies)}\"", "yellow"), *(Words(line, "white", gap=3) for line in text)],
            [Button("Keep it, one more turn", lambda: say(Act.EXTEND), "Enter", go=True), Button("Cancel the deal", lambda: say(Act.CANCEL), "C")],
            escape=lambda: say(Act.EXTEND))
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
                self._tell_no(said or ())
        if session is not None and self.words_pending:
            self.words_after = self.root.after(THINK_POLL_MS, self.hear_bots)
        elif session is not None:
            self._think_ahead()
        if spoken:
            if self.answers_open:
                self.answers_shown.refresh()
            self._append_log()
            self.bubbles.listen()
            self.place_deal_marks()
            self.chrome.refresh()                  # (what waits for an answer turns the buttons grey)

    def _tell_no(self, said) -> None:
        """A no from somebody whose own offer is on show at their place, where it would not be heard."""
        shown = self.bubbles.offer
        for message in said:
            if message.act is Act.DECLINE and message.to == self.session.human and shown is not None and shown.speaker == message.speaker:
                self.message(f"{self.session.companies[message.speaker]}: {self.session.talk.speech_of(message.number).text}")

    @property
    def unanswered(self) -> str:
        """What the person at the controls has to answer before anything goes on, in words, or "". Until then rivals stand
        still, and only the answer, what can be looked up and the settings are open."""
        session = self.session
        if session is None or session.over or session.spectating or session.handing is not None or not session.bargains.on:
            return ""
        offers = session.offers()
        if offers:
            return f"First answer {session.companies[(self.bubbles.offer or offers[-1]).speaker]}'s offer: Yes, No or other terms."
        return "First say what becomes of your deal." if session.quicker() else ""

    @property
    def talking_now(self) -> bool:
        """Whether the game waits for talk: something has to be answered, or a panel for it is open."""
        return bool(self.unanswered) or self.answers_open or self.bargain_panel is not None and self.bargain_panel.open

    def answer_first(self) -> bool:
        """Whether nothing else can be done now, as somebody waits for an answer. Says so."""
        why = self.unanswered
        if why:
            self.message(why)
            self.bubbles.listen()                  # (shows once more what waits)
        return bool(why)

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
            picture = pixels(marks.WAITING[0], {"k": "ink", "w": "yellow" if seat in asking else "white" if deal else "grey2"})
            self.renderer.stamp(picture, *self.renderer.to_canvas(rect.x0 + MARK[0], rect.y0 + MARK[1]), "deals")


def session_rivals(session) -> list[int]:
    return [seat for seat in range(session.config.players) if seat != session.human]


def _sentence(reason: str) -> str:
    return f"{reason[:1].upper()}{reason[1:]}."
