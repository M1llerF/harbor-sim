"""The deals of one session: who may say what now, which bot has the word next, and what became of each deal.

`Bargains` keeps the game's `Parley`. A bot with a `talk` method gets the word as its turn starts, before it bids, and
as soon as somebody makes it an offer (`due`). What it says comes in through `hear`. People speak through `say`. Every
word goes to the table talk (table_talk.py), which gives it the character's voice. Deals are only watched: nothing
here changes the game.

Bots could bother people more than is fun, so they are held back here: one open offer to a person at a time, the same
one not again for a while, and none at all to somebody who never answers, until that person speaks again."""

from __future__ import annotations

from typing import Iterable, Optional, Sequence

from ..decisions import ChooseAction, ChooseBid
from ..parley import Act, Message, Pact, Parley
from ..state import GameState
from .table_talk import TableTalk

MOST_SAID = 3        # messages that are taken from one answer of a bot
IGNORED = 3          # offers in a row without an answer, after which bots leave a person alone
AGAIN = 3            # rounds before a bot asks a person for the same thing again


class Bargains:
    def __init__(self, agents: Sequence, people: Iterable[int], talk: TableTalk):
        self.agents, self.people, self.talk = agents, frozenset(people), talk
        self.parley = Parley(len(agents))
        self.on = True
        self.running: list[Pact] = []
        self.mute: set[int] = set()              # bots whose talking failed
        self._offers: list[Message] = []         # offers to bots that have not had the word since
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

    def refusal(self, message: Message, state: GameState) -> str:
        return self.parley.refusal(message, state) if self.on else "deals are off, see the menu"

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
            if message.speaker == seat and self._polite(message, state) and not self.refusal(message, state):
                said.append(self.say(message, state, lines))
        return said

    def say(self, message: Message, state: GameState, lines: int) -> Message:
        """Anybody's words. Raises ValueError if they cannot be said now."""
        problem = self.refusal(message, state)
        if problem:
            raise ValueError(problem)
        said = self.parley.say(message, state)
        offer = self.parley.messages[said.about] if said.about is not None else None
        if said.act is Act.OFFER and said.to not in self.people and self.talks(said.to):
            self._offers.insert(0, said)
        elif said.act is Act.ACCEPT:
            self.running.append(Pact(offer, said.turn))
        self.talk.utter(said, offer, state, lines, self.people)
        return said

    def _polite(self, message: Message, state: GameState) -> bool:
        if message.act is not Act.OFFER or message.about is not None or message.to not in self.people or message.ask is None:
            return True
        person, words = message.to, self.parley.messages
        if self.open_to(person, state):
            return False
        answered = {m.about for m in words}
        last_word = max((m.number for m in words if m.speaker == person), default=-1)
        ignored = sum(m.act is Act.OFFER and m.to == person and m.number > last_word and m.number not in answered for m in words)
        again = any(m.act is Act.OFFER and (m.speaker, m.to, m.ask.deed, m.ask.color) ==
                    (message.speaker, person, message.ask.deed, message.ask.color)
                    and state.turn - m.turn < AGAIN * self.parley.players for m in words)
        return ignored < IGNORED and not again

    # --- what became of it ---------------------------------------------------------------------------
    def follow(self, turn: int, actor: int, move, events: Sequence, after: GameState, lines: int) -> None:
        """A move that is final. Whoever took part in a deal that ends with it is told, and the table may hear of it."""
        for pact in list(self.running):
            before = pact.asked, pact.given
            pact.follow(turn, actor, move, events, after)
            offer = pact.offer
            for doer, other, term, was, now in ((offer.to, offer.speaker, offer.ask, before[0], pact.asked),
                                                (offer.speaker, offer.to, offer.give, before[1], pact.given)):
                if now is not None and was is None:
                    self.talk.outcome(doer, other, term, now, term is offer.ask, lines, self.people)
            if pact.over:
                self.running.remove(pact)
                for seat in (offer.to, offer.speaker):
                    if hasattr(self.agents[seat], "settled"):
                        self.agents[seat].settled(pact)
