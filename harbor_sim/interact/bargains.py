"""The deals of one session: who may say what now, which bot has the word next, and what became of each deal.

`Bargains` keeps the game's `Parley`. A bot with a `talk` method gets the word as its turn starts, before it bids, and
as soon as somebody makes it an offer (`due`). What it says comes in through `hear`. People speak through `say`. Every
word goes to the table talk (table_talk.py), which gives it the character's voice. Deals are only watched: nothing
here changes the game.

People who share the screen are never there at the same time. What one of them has to hear while another plays waits for
them (`waiting_for`): offers, the answers to their own offers with the offer said again, and what became of their deals.

Bots could bother people more than is fun, so they are held back here: one open offer to a person at a time, the same
one not again for a while, and none at all to somebody who never answers, until that person speaks again."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass, replace
from typing import Callable, Iterable, Optional, Sequence

from ..components import LOAN_AMOUNT
from ..decisions import ChooseAction, ChooseBid
from ..moves import Bid
from ..parley import (BROKEN, EXPIRED, KEPT, LAPSED, REFRAINS, Act, Deed, Duty, Message, Pact, Parley, Span, Term, bought, bought_from, breaks,
                      for_sale, on_offer, settled, shades)
from ..state import GameState, Side
from . import wording
from .suggest import idle
from .table_talk import TableTalk

MOST_SAID = 8        # messages that are taken from one answer of a bot
IGNORED = 3          # offers in a row without an answer, after which bots leave a person alone
SALE = {Deed.SELL, Deed.BUY}
LENGTH = (Span.THIS, Span.TURNS, Span.READY, Span.DELIVERY, Span.END)      # from the shortest time to the longest
AGAIN = 3            # rounds before a bot asks a person for the same thing again
OFFER, ANSWER = "offer", "answer"    # kinds of news, beside what can become of a promise
RISKED = "risked"    # a promise that a sealed bid breaks if it is the higher one


@dataclass(frozen=True)
class Fate:
    """What became of a promise that `doer` gave to `other`: KEPT, BROKEN, EXPIRED or LAPSED. RISKED only before a move is made."""
    doer: int
    other: int
    term: Term
    kind: str
    pact: Pact


@dataclass(frozen=True)
class News:
    """Something that a person has to hear once they are at the controls. `kind` is OFFER, ANSWER or a fate."""
    kind: str
    seat: int                      # whom it comes from
    text: str                      # the facts, with the offer they are about
    said: str = ""                 # and in the words of whoever said it
    message: Optional[Message] = None
    group: Optional[int] = None    # the offer to several players that it is about


def _same_again(duty: Duty, who: int, term: Term) -> bool:
    """Whether a promise adds nothing to one that runs. What is agreed at one price is not offered at another either, but to
    keep away from something for longer is something new."""
    old, colors = duty.term, set(term.colors)
    if {old.deed, term.deed} <= SALE:
        return bool(colors & set(old.colors))
    if (who, term.deed, colors) != (duty.who, old.deed, set(old.colors)) or not set(term.seats) <= set(old.seats):
        return False
    return term.deed not in REFRAINS or (LENGTH.index(term.span), term.turns) <= (LENGTH.index(old.span), duty.left or old.turns)


class Bargains:
    def __init__(self, agents: Sequence, people: Iterable[int], talk: TableTalk, present: Callable[[int], bool] = lambda seat: True):
        """`present` says whether a person can hear now what is said to them."""
        self.present = present
        self.agents, self.people, self.talk = agents, frozenset(people), talk
        self.parley = Parley(len(agents))
        self.on = True
        self.running: list[Pact] = []
        self.pacts: list[Pact] = []              # these and all that are over
        self.fates: list[Fate] = []              # what became of every promise so far
        self.news: dict[int, list[News]] = {seat: [] for seat in self.people}
        self.mute: set[int] = set()              # bots whose talking failed
        self._some: dict[int, int] = {}          # by the id of a deal: how many were bought where more had been agreed on
        self._sold: dict[int, int] = {}          # by the id of a deal: who bought its goods before the one who wanted to
        self._longer: set[int] = set()           # and which of them stay for one more turn all the same
        self._offers: list[Message] = []         # offers to bots that have not had the word since
        self._asked: list[Message] = []          # offers from one person at the screen to another, until something becomes of them
        self._opened: Optional[tuple] = None     # the last moment at which the deciding bot had the word

    def talks(self, seat: int) -> bool:
        """Whether a seat answers at all: a person, or a bot that can."""
        return seat in self.people or seat not in self.mute and hasattr(self.agents[seat], "talk")

    def open_to(self, seat: Optional[int], state: GameState) -> list[Message]:
        """The offers that wait for this seat's answer, the newest last."""
        return [offer for offer in self.parley.open(state) if offer.to == seat] if self.on else []

    def between(self, a: Optional[int], b: int) -> list[Pact]:
        """The deals of two seats that are not settled yet."""
        return [pact for pact in self.running if {pact.offer.speaker, pact.offer.to} == {a, b}]

    def part(self, pact: Pact, seat: int, state: GameState, whose: str = "your") -> str:
        """What somebody still has to do in a deal, in plain words."""
        if id(pact) in self._sold and any(duty.who == seat and not for_sale(duty.term, state) for duty in pact.open):
            return f"nothing for now, as {self.talk.companies[self._sold[id(pact)]]} bought it first."
        return wording.part(pact, seat, state, self.talk.companies, whose)

    def due_now(self, seat: int, state: GameState) -> list[str]:
        """What this person has to do in the turn that runs, as it is the last one for it."""
        return [self.part(pact, seat, state) for pact in self.running for duty in pact.open
                if duty.who == seat == state.current and duty.left == 1 and state.turn > duty.since and not duty.waits
                and duty.term.deed not in REFRAINS and duty.term.deed is not Deed.BID
                and (duty.term.deed is not Deed.BUY or for_sale(duty.term, state))] if self.on else []

    def settled(self, a: Optional[int], b: int) -> list[Fate]:
        """How the promises between two seats ended, the newest last."""
        return [fate for fate in self.fates if {fate.doer, fate.other} == {a, b}]

    def word(self, seat: int, to: Optional[int] = None) -> tuple[int, int]:
        """How many promises a seat has kept and broken so far, to one other seat or to all."""
        kinds = [fate.kind for fate in self.fates if fate.doer == seat and to in (None, fate.other)]
        return kinds.count(KEPT), kinds.count(BROKEN)

    # --- before a move is final ----------------------------------------------------------------------
    def breaking(self, seat: int, moves: Sequence[tuple]) -> list[Fate]:
        """The promises of a seat that its moves would break, each (turn, move, events, state after it). Nothing is settled yet."""
        found = []
        for pact in self.running if self.on else ():
            trial, offer = copy(pact), pact.offer
            for turn, move, events, after in moves:
                for side, kind in trial.follow(turn, seat, move, events, after):
                    doer, other, term = ((offer.to, offer.speaker, offer.ask) if side == "asked" else
                                         (offer.speaker, offer.to, offer.give))
                    if kind == BROKEN and doer == seat:
                        found.append(Fate(doer, other, term, kind, pact))
        return found

    def staked(self, seat: int, bid: Bid, before: GameState) -> list[Fate]:
        """The promises that a sealed bid would break, or may break: nobody knows the other bids yet."""
        found, delivery, funds = [], before.delivery, before.players[seat].cash + LOAN_AMOUNT * bid.loans
        for pact, duty in [(pact, duty) for pact in self.running for duty in pact.open] if self.on else ():
            term = duty.term
            if duty.who != seat or duty.left is None:
                continue
            low = term.deed is Deed.BID and term.seat == delivery.deliverer and not delivery.runoff and bid.amount < term.price <= funds
            if low or breaks(term, seat, bid, before):
                other = pact.offer.speaker if seat == pact.offer.to else pact.offer.to
                found.append(Fate(seat, other, term, BROKEN if low else RISKED, pact))
        return found

    # --- what a person has not heard yet -------------------------------------------------------------
    def waiting_for(self, seat: int, state: GameState) -> list[News]:
        """What this person has not heard yet, in order, then the offers that wait for their answer."""
        return self.news.get(seat, []) + [
            News(OFFER, offer.speaker, " ".join(
                filter(None, (f"{self.talk.companies[offer.speaker]} offers: {self._said(offer)}", wording.whence(offer, state)))), "", offer)
            for offer in self.open_to(seat, state)]

    def told(self, seat: int) -> None:
        """The person has heard it. Offers stay until they are answered or too old."""
        self.news[seat] = []

    def _said(self, offer: Message) -> str:
        return wording.sentence(offer.ask, offer.give, self.talk.companies)

    def refusal(self, message: Message, state: GameState) -> str:
        return self.parley.refusal(message, state, self._instead(message)) if self.on else "deals are off, see the menu"

    def _instead(self, message: Message) -> bool:
        """Whether there may be a new offer while an older one waits: always, unless a bot is thinking about the old one."""
        return not self.thinks(message.to, message.speaker)

    def thinks(self, seat: Optional[int], about: int) -> bool:
        """Whether a bot has an offer of this seat and has not had the word since."""
        return any(offer.to == seat and offer.speaker == about for offer in self._offers)

    # --- the bots' turn to speak ---------------------------------------------------------------------
    def due(self, state: GameState) -> Optional[int]:
        """The bot that has the word now, None if nobody has."""
        if not self.on or state.game_over:
            return None
        waiting = self.parley.open(state) if self._offers else ()
        self._offers = [offer for offer in self._offers if offer in waiting]
        if self._offers:
            return self._offers[0].to            # one conversation ends before the next begins
        moment = self._moment(state)
        return state.pending.actor if moment is not None and moment != self._opened else None

    def _moment(self, state: GameState) -> Optional[tuple]:
        """Names the moment if the bot that decides may speak first."""
        pending = state.pending
        if pending is None or pending.actor in self.people or not self.talks(pending.actor):
            return None
        kind = next((kind for kind in (ChooseAction, ChooseBid) if isinstance(pending, kind)), None)
        return (state.turn, kind, pending.actor) if kind is not None else None

    def given(self, seat: int, state: GameState) -> None:
        """The bot is asked: this moment and the offers to it are done with, whatever it says."""
        self._offers = [offer for offer in self._offers if offer.to != seat]
        if state.pending is not None and state.pending.actor == seat:
            self._opened = self._moment(state) or self._opened

    def hear(self, seat: int, messages: Sequence[Message], state: GameState, lines: int) -> list[Message]:
        """What a bot said. What may not be said now is dropped. Returns the rest."""
        said = []
        for message in list(messages)[:MOST_SAID]:
            if message.act is Act.OFFER and message.to in self.people and (
                    wording.empty_handed(message, state) or self._agreed(message) or idle(message.ask, message.to, state) or idle(message.give, seat, state)):
                if message.about is None:
                    continue                     # nobody offers a person what is not there and cannot be made, or asks for what is so already
                message = Message(message.speaker, Act.DECLINE, message.to, about=message.about)
            if message.speaker == seat and self._polite(message, state) and not self.refusal(message, state):
                said.append(self.say(message, state, lines))
        return said

    def say(self, message: Message, state: GameState, lines: int) -> Message:
        """Anybody's words. Raises ValueError if they cannot be said now."""
        problem = self.refusal(message, state)
        if problem:
            raise ValueError(problem)
        said = self.parley.say(message, state, self._instead(message))
        if said.act in (Act.EXTEND, Act.CANCEL):
            self._changed(said, state, lines)
            return said
        self._asked = [offer for offer in self._asked if self.parley.instead_of(offer) is None]
        offer = self.parley.messages[said.about] if said.about is not None else None
        if said.act is Act.OFFER and said.to not in self.people and self.talks(said.to):
            self._offers.insert(sum(offer.group == said.group is not None for offer in self._offers), said)      # (in the order they were made)
        elif said.act is Act.OFFER and said.speaker in self.people and said.to in self.people:
            self._asked.append(said)
        elif said.act is Act.ACCEPT:
            self.running.append(Pact(settled(offer, said.pick), said.turn, state))
            self.pacts.append(self.running[-1])
        self.talk.utter(said, offer, state, lines, self.people)
        if offer is not None and said.to in self.people and not self.present(said.to):
            self._answered(said, offer, state)
        return said

    def first(self, pact: Pact) -> Optional[int]:
        """Who bought the goods of a deal before the one who wanted to."""
        return self._sold.get(id(pact))

    def quicker(self, seat: Optional[int]) -> list[Pact]:
        """The deals of a person where somebody else took the goods, and they have to say what becomes of it."""
        return [pact for pact in self.running if (pact.offer.number, seat) in self.parley.crossed] if self.on else []

    def _changed(self, said: Message, state: GameState, lines: int) -> None:
        """One of the two says that a deal stays a turn longer, or that it is off, after somebody else was quicker."""
        pact, companies = next(pact for pact in self.running if pact.offer.number == said.about), self.talk.companies
        self.parley.crossed.discard((said.about, said.speaker))
        if said.act is Act.EXTEND:
            if id(pact) not in self._longer:                          # (if both keep it, that is still one turn)
                self._longer.add(id(pact))
                pact.extend()
            fact = f"{companies[said.speaker]} keeps the deal with {companies[said.to]} for one more turn."
        else:
            offer, side = pact.offer, pact.cancel(state.turn, f"{companies[said.speaker]} {wording.CALLED_OFF}")
            doer, other, term = (offer.to, offer.speaker, offer.ask) if side == "asked" else (offer.speaker, offer.to, offer.give)
            self.fates.append(Fate(doer, other, term, LAPSED, pact))
            fact = wording.fate(companies[doer], companies[other], term, LAPSED, pact.lapsed, companies)
            self._ended(pact)
        self.talk.utter(said, pact.offer, state, lines, self.people)
        if said.to in self.people and not self.present(said.to):
            self.news[said.to].append(News(LAPSED if pact.over else ANSWER, said.speaker, fact))

    def _ended(self, pact: Pact) -> None:
        self.running.remove(pact)
        self.parley.crossed -= {(pact.offer.number, seat) for seat in (pact.offer.to, pact.offer.speaker)}
        for seat in (pact.offer.to, pact.offer.speaker):
            if hasattr(self.agents[seat], "settled"):
                self.agents[seat].settled(pact)

    def _answered(self, said: Message, offer: Message, state: GameState) -> None:
        """The answer to an offer, for somebody who made it in an earlier turn of theirs."""
        who, mine = self.talk.companies[said.speaker], self.news[said.to]
        answer = {Act.ACCEPT: "said yes." if said.pick is None else f"said yes, and picked {self.talk.companies[said.pick]}.", Act.DECLINE: "said no."}.get(
            said.act, "wants something else for it.")
        part = self.part(self.running[-1], said.to, state) if said.act is Act.ACCEPT else ""
        told = f"{who} {answer}" + (f" Your part: {part}" if part else "")
        k = next((k for k, news in enumerate(mine) if news.group == offer.group is not None), None)
        if k is not None:                        # all answers to one offer are told together
            mine[k] = replace(mine[k], text=f"{mine[k].text} {told}")
        else:
            mine.append(News(ANSWER, said.speaker, f"You offered {self.talk.speech_of(offer.number).whom}: {self._said(offer)} {told}",
                             "", said, offer.group))

    def _unanswered(self, state: GameState) -> None:
        """An offer between two people that got too old without a word: whoever made it is told."""
        waiting, answered = self.parley.open(state), {message.about for message in self.parley.messages}
        for offer in [offer for offer in self._asked if offer not in waiting]:
            self._asked.remove(offer)
            if offer.number not in answered:
                who = self.talk.companies[offer.to]
                self.news[offer.speaker].append(News(ANSWER, offer.to, f"You offered {who}: {self._said(offer)} {who} never answered, "
                                                     "so the offer is gone."))

    def _polite(self, message: Message, state: GameState) -> bool:
        if message.act is not Act.OFFER or message.about is not None or message.to not in self.people or message.ask is None:
            return True
        person, words = message.to, self.parley.messages
        if self.open_to(person, state):
            return False
        answered = {m.about for m in words}
        last_word = max((m.number for m in words if m.speaker == person), default=-1)
        ignored = sum(m.act is Act.OFFER and m.to == person and m.number > last_word and m.number not in answered for m in words)
        again = any(m.act is Act.OFFER and (m.speaker, m.to) == (message.speaker, person) and self._wish(m) == self._wish(message)
                    and state.turn - m.turn < AGAIN * self.parley.players for m in words)
        return ignored < IGNORED and not again

    @staticmethod
    def _wish(offer: Message) -> tuple:
        """What an offer is about, whatever the price: what it asks for, or what it gives if it asks for an offer."""
        term = offer.give if offer.ask.deed is Deed.OPEN else offer.ask
        return offer.ask.deed, term.deed, term.color, term.seats if term.deed is Deed.SHUN else ()

    def _agreed(self, message: Message) -> bool:
        """Whether an offer is about something that the two have agreed on and still have to do."""
        halves = [(who, term) for who, term in ((message.to, message.ask), (message.speaker, message.give)) if term is not None]
        return any(_same_again(duty, who, term) for pact in self.between(message.speaker, message.to) for duty in pact.open for who, term in halves)

    # --- what became of it ---------------------------------------------------------------------------
    def follow(self, turn: int, actor: int, move, events: Sequence, after: GameState, log: list[str]) -> None:
        """A move that is final. What it does to a deal goes into the log as a fact, whoever took part is told, and the
        table may hear of it."""
        self._unanswered(after)
        for pact in list(self.running):
            offer = pact.offer
            sides = {"asked": (offer.to, offer.speaker, offer.ask), "given": (offer.speaker, offer.to, offer.give)}
            self._bought_some(pact, actor, move, after)
            settled = pact.follow(turn, actor, move, events, after)
            if len(settled) > 1 and wording.mirrored(offer.ask, offer.give):
                settled = settled[1:]                # one sale: whoever bought kept their word, and so did the seller
            for side, kind in settled:
                self._settle(Fate(*sides[side], kind, pact), side == "asked", log)
            self._snapped_up(pact, actor, move, after, log)
            if pact.over:
                self._ended(pact)

    def _bought_some(self, pact: Pact, buyer: int, move, after: GameState) -> None:
        """Whoever had promised to buy several has bought fewer: if there were no more, that is why the deal lapses."""
        for duty in pact.open:
            if duty.term.deed is Deed.BUY and duty.who == buyer and 0 < (n := bought(duty.term, move, after, buyer)) < duty.term.count:
                self._some[id(pact)] = self._some.get(id(pact), 0) + n

    def _snapped_up(self, pact: Pact, buyer: int, move, after: GameState, log: list[str]) -> None:
        """A price that was agreed on is open to all. Says so when somebody else is quicker and nothing is left for the deal."""
        seller, _ = bought_from(move, after, buyer)
        for duty in pact.open:
            term, who = duty.term, duty.who
            if term.deed is Deed.BUY and id(pact) in self._sold and for_sale(term, after):
                del self._sold[id(pact)]         # it can be had again
                self._longer.discard(id(pact))
                self.parley.crossed -= {(pact.offer.number, seat) for seat in (pact.offer.to, pact.offer.speaker)}
            if term.deed is not Deed.BUY or seller != term.seat or who == buyer or duty.left is None or for_sale(term, after) or id(pact) in self._sold:
                continue
            taken = bought(term, move, after, buyer)
            left_over = max(on_offer(after, seller, side, term) for side in Side)
            if not taken or taken + left_over < term.count:
                continue                         # there were never enough for the deal
            companies, crates = self.talk.companies, f"{taken} {shades(term.colors)}" if term.count > 1 else shades(term.colors)
            self._sold[id(pact)] = buyer
            if duty.counts:
                self.parley.crossed |= {(pact.offer.number, seat) for seat in (seller, who) if seat in self.people}
            fact = f"{companies[buyer]} bought the {crates} first that {companies[seller]} had for {companies[who]}. Nobody broke a promise."
            log.append(fact)
            hears = {seat for seat in (who, seller) if seat in self.people and not self.present(seat)}
            said = self.talk.sold_first(seller, who, buyer, crates, len(log), self.people, bool(hears))
            for seat in hears:
                self.news[seat].append(News(EXPIRED, seller if seat == who else who, fact, said))

    def _settle(self, fate: Fate, asked: bool, log: list[str]) -> None:
        self.fates.append(fate)
        doer, other, companies = fate.doer, fate.other, self.talk.companies
        purchase = fate.kind in (EXPIRED, LAPSED) and fate.term.deed is Deed.BUY
        first, some = (found.get(id(fate.pact)) if purchase else None for found in (self._sold, self._some))
        why = (f"{companies[first]} bought it first" if first is not None else f"there was only {some} to buy" if some
               else fate.pact.lapsed)
        if purchase:
            fate.pact.lapsed = why               # (the history says it too)
        fact = wording.fate(companies[doer], companies[other], fate.term, fate.kind, why, companies)
        log.append(fact)
        if first is not None and id(fate.pact) not in self._longer:
            return                               # everybody has heard of it when it happened
        hears = {seat for seat in (doer, other) if seat in self.people and not self.present(seat)}
        said = self.talk.outcome(doer, other, fate.term, fate.kind, asked, len(log), self.people, bool(hears))
        for seat in hears:
            if seat == other or fate.kind != KEPT:   # (what they did themselves, they know)
                self.news[seat].append(News(fate.kind, doer if seat == other else other, fact, said))
