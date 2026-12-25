"""The rivals as characters: what they say at the table.

Almost every line answers something that has just happened, and carries the facts of it: who, what and how much.
`moments` turns a committed move into such facts, `TableTalk` decides who says something about it and how often,
and the words are templates in voices/ (see voice_lines.py) that the facts are filled into.

Everything here is public: the committed moves as every seat sees them, their public events, and the open parts
of the position. A scoring card never reaches it. Two exceptions, on purpose:

- "Red must be your best color" is what the speaker really suspects: the house bot's own belief about the cards
  (its `suspicion`), or for the simpler bots a guess from the bids everyone has seen. It can be wrong.
- Offers, answers and claims (parley.py) are decided by the bots themselves. `utter` only finds the words for them.
  A sum named for a sealed bid is such a claim: true or a bluff. Once the bids are open, the table compares.

The remarks change nothing in the game, and no bot hears them. Offers and claims are heard by everyone."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Callable, Iterable, Mapping, Optional, Sequence

from ..components import COLORS, LOAN_AMOUNT, Color, PlayerColor
from ..events import AuctionOutbid, AuctionWon, BidsRevealed, LoanChanged
from ..feelings import Feelings
from ..moves import (AcceptBid, BuildFactory, BuildWarehouse, BuyOut, CashBid, EndTurn, FactoryPurchase, HarborPurchase,
                     Move, RaiseBankBid, Sail, StartBankAuction)
from ..parley import BROKEN, KEPT, OPEN, REFRAINS, Act, Deed, Message, Span, Term, held, settled
from ..state import GameState, Location, LotKind, total
from . import voice_lines, wording

GAP = 5             # moves a character stays quiet after speaking, unless the moment is big
REPEAT = 9          # moves before anybody makes the same kind of remark again, unless the moment is big
RICH, POOR = 8, 3   # a delivery's top bid that delights or insults the seller
QUIET = 4           # moves without a word before somebody makes conversation
NEIGHBORLY = 0.15   # chance of it, at each turn that ends after such a silence with two of them at the same dock
SURE = 0.5          # how sure a character must be of a color to say so
SUSPICIOUS = 0.35   # chance to say so when its owner has just got crates of that color
CALLED = 0.5        # chance that somebody calls out a bluff once the bids are shown


@dataclass(frozen=True)
class Persona:
    key: str                          # its lines are voices/<key>.json
    name: str
    manner: str                       # one line for the Who's who panel
    chatty: float                     # chance to speak at an ordinary moment
    names_bid: float                  # how much they like to name a number when bidding
    honest: float                     # chance that the number is the real bid, and that a promise is meant
    bluff: tuple[int, int]            # otherwise: from ... to dollars per container on offer
    trusts: float = 0.7               # how readily they believe a stranger's promise
    grudge: float = 1.0               # how hard they take a broken word
    word: float = 10.0                # what the strong brain gives to be believed, in points of win chance

    @property
    def lines(self) -> dict[str, tuple[str, ...]]:
        return _lines(self.key)


@lru_cache(maxsize=None)
def _lines(key: str) -> dict[str, tuple[str, ...]]:
    return voice_lines.load(key)


# In order of cunning: the first at the table gets the strongest brain (gui/dialogs.py). They differ in how they deal,
# never in how well they play with the brain they have, so no table is easier than another.
PERSONAS: dict[PlayerColor, Persona] = {
    PlayerColor.BLACK: Persona("crane", "Mr. Crane", "Quietly ruthless. Keeps his word as long as it pays.",
                               0.4, 0.3, 0.3, (2, 5), trusts=0.6, word=3.0),
    PlayerColor.PURPLE: Persona("duchess", "The Duchess", "Polite and proud. Keeps her word, and never forgets who broke theirs.",
                                0.45, 0.25, 0.85, (1, 4), grudge=1.5, word=40.0),
    PlayerColor.TEAL: Persona("finn", "Old Finn", "Says little. When he names a number it is often low, to lull you.",
                              0.3, 0.2, 0.6, (0, 2), word=15.0),
    PlayerColor.ORANGE: Persona("rosa", "Rosa", "Big talker. Names big numbers all the time, and rarely means them.",
                                0.6, 0.6, 0.15, (3, 6), word=2.0),
    PlayerColor.PINK: Persona("pip", "Pip", "New and excitable. Mostly honest, and believes nearly anything.",
                              0.7, 0.5, 0.8, (0, 5), trusts=0.95, grudge=0.6, word=30.0),
}

# Who likes whom at the start: 1 for a friend, -1 for an enemy, nothing for a stranger. People are strangers to all.
LIKES: dict[PlayerColor, dict[PlayerColor, float]] = {
    PlayerColor.BLACK: {PlayerColor.PURPLE: -0.7},
    PlayerColor.PURPLE: {PlayerColor.BLACK: -0.7, PlayerColor.TEAL: 0.7},
    PlayerColor.TEAL: {PlayerColor.PURPLE: 0.7, PlayerColor.ORANGE: -0.6},
    PlayerColor.ORANGE: {PlayerColor.PINK: 0.5, PlayerColor.TEAL: -0.3},
    PlayerColor.PINK: {PlayerColor.ORANGE: 0.7, PlayerColor.BLACK: 0.3},
}


def feelings(seat: int, colors: Sequence[PlayerColor], people: Iterable[int] = ()) -> Feelings:
    """Where a character stands with the others at this table when the game starts."""
    likes = LIKES[colors[seat]]
    return Feelings({other: likes.get(color, 0.0) for other, color in enumerate(colors) if other not in (seat, *people)},
                    PERSONAS[colors[seat]].grudge)


DEALS = {"offer", "answer", "word_kept", "word_broke", "word_lapsed", "wronged", "taken"}       # what is said about deals
BIG = {"bid_won", "sold_rich", "sold_poor", "bank_won", "hello", "bluffed", "honest", "called"} | DEALS   # said whatever the gap


@dataclass(frozen=True)
class Moment:
    """Something worth a remark: `seat` may say a line of `kind`, with `facts` for its placeholders. A fact is a
    seat (under a name in SEATS), a sum of dollars, or words."""
    seat: int
    kind: str
    facts: dict = field(default_factory=dict)


SEATS = {"other", "company"}


@dataclass(frozen=True)
class Speech:
    seat: int
    name: str
    text: str
    kind: str
    beat: int = 0                     # its place in an exchange: 0 opens, 1 answers
    message: Optional[Message] = None # the offer, answer or claim that it puts into words
    loud: bool = True                 # whether it gets a bubble. The log has it all the same
    to: Optional[int] = None          # who is spoken to, if it is about a deal. Of several, a person first
    heard_by: tuple[int, ...] = ()    # all who are spoken to, if an offer goes to several
    numbers: tuple[int, ...] = ()     # the numbers of all messages that it puts into words
    whom: str = ""                    # who is spoken to in words: a company, some, or "everyone"


def crates(counts: Mapping[Color, int]) -> str:
    """Containers in words: "1 red crate", "1 red and 2 blue crates", "5 mixed crates"."""
    colors, number = [color for color in COLORS if counts.get(color)], sum(counts.values())
    if not number:
        return "no crates"
    what = " and ".join(f"{counts[color]} {color.value}" for color in colors) if len(colors) < 3 else f"{number} mixed"
    last = number if len(colors) > 2 else counts[colors[-1]]
    return f"{what} crate{'s' if last > 1 else ''}"


def _bids_now(state: GameState, seat: int) -> bool:
    return state.delivery is not None and seat != state.delivery.deliverer


def _lot(state: GameState, kind: LotKind, lot: int) -> str:
    """What a lot at the Bank holds."""
    return crates(state.bank.container_lots[lot]) if kind is LotKind.CONTAINER else f"${state.bank.cash_lots[lot]} in cash"


def _bank_bid(kind: LotKind, size: int) -> str:
    """A bid at the Bank: dollars for containers, containers for cash."""
    return f"${size}" if kind is LotKind.CONTAINER else f"{size} crate{'s' if size > 1 else ''}"


def purchase(before: GameState, actor: int, move: Move) -> Optional[tuple[int, Counter, int]]:
    """(seller, containers, price) if the move buys from another player."""
    match move:
        case FactoryPurchase(seller=seller, bought=bought):
            return seller, bought.counter(), bought.cost()
        case Sail(owner=seller, anchor=HarborPurchase(bought=bought)):
            return seller, bought.counter(), bought.cost()
        case HarborPurchase(bought=bought):
            return before.players[actor].ship.harbor_owner, bought.counter(), bought.cost()
    return None


def moments(before: GameState, actor: int, move: Move, events: Iterable) -> list[Moment]:
    """What a move gives the table to talk about, likeliest first. Reads public facts only."""
    found: list[Moment] = []
    for event in events:
        if event.visible_to is not None:
            continue
        if isinstance(event, AuctionOutbid) and event.previous != event.bidder:
            found.append(Moment(event.previous, "outbid", {
                "other": event.bidder, "thing": _lot(before, event.kind, event.lot),
                "offer": _bank_bid(event.kind, move.bid.size),
                "mine": _bank_bid(event.kind, before.bank.auction_on(event.kind).bid_size)}))
        elif isinstance(event, AuctionWon):
            found.append(Moment(event.winner, "bank_won", {
                "thing": _lot(before, event.kind, event.lot),
                "price": _bank_bid(event.kind, before.bank.auction_on(event.kind).bid_size)}))
        elif isinstance(event, LoanChanged) and event.change > 0:
            found.append(Moment(event.player, "loan", {"amount": LOAN_AMOUNT * event.change}))
    sale = purchase(before, actor, move)
    if sale is not None:
        seller, bought, price = sale
        found.append(Moment(seller, "customer", {"other": actor, "goods": crates(bought), "amount": price}))
    board = before.players[actor].board
    match move:
        case AcceptBid(winner=winner):
            amount, goods = before.delivery.bids[winner], crates(before.players[actor].ship.cargo)
            if amount:                           # nobody boasts of a cargo that nobody wanted
                found.append(Moment(winner, "bid_won", {"other": actor, "goods": goods, "amount": amount}))
            if amount >= RICH or amount <= POOR:
                found.append(Moment(actor, "sold_rich" if amount >= RICH else "sold_poor",
                                    {"other": winner, "goods": goods, "amount": amount, "total": 2 * amount}))
            losers = [(bid, seat) for seat, bid in before.delivery.bids.items() if seat != winner and 0 < bid < amount]
            if losers:
                mine, loser = max(losers)
                found.append(Moment(loser, "bid_lost", {"other": winner, "goods": goods, "amount": amount, "mine": mine}))
        case BuyOut():
            found.append(Moment(actor, "kept", {"goods": crates(before.players[actor].ship.cargo),
                                                "amount": max(before.delivery.bids.values())}))
        case BuildFactory(color=color):
            found.append(Moment(actor, "built", {"thing": f"a {color.value} factory", "amount": board.next_factory_cost}))
        case BuildWarehouse():
            found.append(Moment(actor, "built", {"thing": "a new warehouse", "amount": board.next_warehouse_cost}))
        case Sail(to=Location.CONTAINER_ISLAND):
            cargo = before.players[actor].ship.cargo
            found.append(Moment(actor, "pitch", {"cargo": total(cargo), "goods": crates(cargo)}))
        case StartBankAuction() | RaiseBankBid() if isinstance(move.bid, CashBid):
            lot = move.lot if isinstance(move, StartBankAuction) else before.bank.auction_on(LotKind.CONTAINER).lot
            found.append(Moment(actor, "threat", {"offer": move.bid.amount, "thing": _lot(before, LotKind.CONTAINER, lot)}))
        case EndTurn() if before.turn_state.actions_used == 0:
            found.append(Moment(actor, "waiting", {"cash": before.players[actor].cash}))
    return found


class TableTalk:
    """Listens to every committed move and lets the bots' characters answer. Their words never change how
    they play. `speeches` holds (log lines written before it, Speech), so a log can show each in its place."""

    def __init__(self, colors: Sequence[PlayerColor], speakers: Iterable[int], seed: int,
                 suspicion: Callable[[int, int], Optional[tuple[Color, float]]] = lambda seat, about: None):
        self.personas = [PERSONAS[color] for color in colors]
        self.companies = [color.value.title() for color in colors]
        self.names = [f"{p.name} ({c.value.title()})" for p, c in zip(self.personas, colors)]
        self.speakers = frozenset(speakers)
        self.rng = random.Random(f"table talk {seed}")
        self.voice = random.Random(f"voices {seed}")     # for offers, so that they change nothing in the remarks
        self.speeches: list[tuple[int, Speech]] = []
        self.suspicion = suspicion          # from (seat, about) to (colour, how sure), for bots that keep a belief
        self.offers: dict[int, dict[Color, list]] = {}   # what each seat has bid per container, by colour on offer
        self.accused: set[tuple] = set()
        self.moves = self.last_word = 0
        self.spoke = {seat: -GAP for seat in self.speakers}
        self.said: dict[str, int] = {}       # when each kind of remark was last made
        self.used: dict[tuple[int, str], list[str]] = {}
        self.claims: dict[int, int] = {}     # the sums named out loud for a cargo, until the bids are open
        for beat, seat in enumerate(sorted(self.speakers)):
            self._say(Moment(seat, "hello", {"company": seat}), 1, beat)     # one after another, under the log's "Game start" line

    def hear(self, before: GameState, actor: int, move: Move, events: Iterable, log_lines: int) -> None:
        """At most one character answers a move, so talk never piles up."""
        self.moves += 1
        for event in events:
            if isinstance(event, BidsRevealed) and not event.runoff:
                self._note_offers(before, event)
            if isinstance(event, BidsRevealed):
                seller = before.delivery.deliverer
                cargo = f"{self.companies[seller]}'s {crates(before.players[seller].ship.cargo)}"
                if self._compare({who: bid for who, bid, _ in event.bids}, log_lines, cargo):
                    return
        if self._suspect(before, actor, move, log_lines):
            return
        for moment in moments(before, actor, move, events):
            if moment.seat not in self.speakers:
                continue
            persona, big = self.personas[moment.seat], moment.kind in BIG
            if not big and (self.moves - self.spoke[moment.seat] < GAP
                            or self.moves - self.said.get(moment.kind, -REPEAT) < REPEAT):
                continue
            if self.rng.random() < (1.0 if big else persona.chatty):
                self._say(self._with_number(moment, before), log_lines)
                return
        if isinstance(move, EndTurn) and self.moves - self.last_word >= QUIET:
            together = self._neighbors(before)
            if together and self.rng.random() < NEIGHBORLY:
                speaker, other, place = self.rng.choice(together)
                self._exchange(speaker, other, ("dock_open", "dock_reply"), log_lines, {"place": place})

    # --- conversation ----------------------------------------------------------------------------
    def _suspect(self, before: GameState, actor: int, move: Move, log_lines: int) -> bool:
        """Whoever has just got crates of the color that somebody thinks they need most may hear about it."""
        sale = purchase(before, actor, move)
        if sale is not None:
            about, goods = actor, sale[1]
        elif isinstance(move, AcceptBid):
            about, goods = move.winner, before.players[actor].ship.cargo
        else:
            return False
        hunches = [(sure, seat, color) for seat in sorted(self.speakers - {about})
                   for color, sure in [self._hunch(seat, about) or (None, 0)]
                   if sure >= SURE and goods.get(color) and (seat, about, color) not in self.accused]
        if not hunches or self.rng.random() >= SUSPICIOUS:
            return False
        _, speaker, color = max(hunches, key=lambda hunch: hunch[0])
        self.accused.add((speaker, about, color))
        self._exchange(speaker, about, ("suspect", "suspected"), log_lines, {"color": color.value, "goods": crates(goods)})
        return True

    def _neighbors(self, state: GameState) -> list[tuple[int, int, str]]:
        """Characters whose ships lie at the same dock, both ways round, and where that is."""
        ships = {seat: state.players[seat].ship for seat in sorted(self.speakers)}
        places = {Location.BANK: "the Bank", Location.CONTAINER_ISLAND: "Container Island"}
        return [(a, b, places.get(ships[a].location) or f"{self.companies[ships[a].harbor_owner]}'s harbor")
                for a in ships for b in ships if a != b and ships[a].location is not Location.OCEAN
                and (ships[a].location, ships[a].harbor_owner) == (ships[b].location, ships[b].harbor_owner)]

    def _exchange(self, speaker: int, about: int, kinds: Sequence[str], log_lines: int, facts: Mapping) -> None:
        """One says something to another, who answers unless it is the human."""
        for beat, kind in enumerate(kinds):
            seat, other = (about, speaker) if beat % 2 else (speaker, about)
            if seat in self.speakers:
                self._say(Moment(seat, kind, {**facts, "other": other}), log_lines, beat)

    def _note_offers(self, before: GameState, event: BidsRevealed) -> None:
        cargo = before.players[before.delivery.deliverer].ship.cargo
        count = total(cargo)
        for seat, bid, _ in event.bids:
            for color, n in cargo.items():
                if n and count:
                    self.offers.setdefault(seat, {}).setdefault(color, []).append(bid / count)

    def _hunch(self, seat: int, about: int) -> Optional[tuple[Color, float]]:
        """Which colour `seat` suspects is worth the most to `about`, and how sure it is."""
        known = self.suspicion(seat, about)
        if known is not None:
            return known
        offers = {color: sum(bids) / len(bids) for color, bids in self.offers.get(about, {}).items()}
        if len(offers) < 2 or max(offers.values()) <= 0:
            return None
        best, second = sorted(offers.values())[-1:-3:-1]
        return max(offers, key=offers.get), 0.9 * best / (best + second)

    def _with_number(self, moment: Moment, before: GameState) -> Moment:
        """The number a character names out loud in a remark: a wish, not what it will really do."""
        facts, purse = moment.facts, before.players[moment.seat].cash
        if moment.kind == "pitch":
            return Moment(moment.seat, "pitch", {**facts, "amount": facts["cargo"] * self.rng.randint(3, 6)})
        if moment.kind == "threat":
            limit = min(max(facts["offer"], purse), facts["offer"] + self.rng.randint(1, 6))
            return Moment(moment.seat, "threat", {**facts, "amount": limit})
        return moment

    def _compare(self, bids: dict[int, int], log_lines: int, cargo: str = "the cargo") -> bool:
        """The sealed bids are open: whoever named a number is caught bluffing, or gloats."""
        claims, self.claims = self.claims, {}
        told = [(abs(bids[seat] - said), seat, said) for seat, said in claims.items() if seat in bids]
        if not told:
            return False
        gap, seat, said = max(told)
        others = sorted(self.speakers - {seat})
        if gap == 1 or seat not in self.speakers and not others:    # near enough that nobody makes a fuss
            return False
        facts = {"amount": said, "bid": bids[seat], "cargo": cargo}
        if gap == 0:
            if said == 0 or seat not in self.speakers or self.rng.random() < 0.5:   # keeping one's word needs no speech every time
                return False
            self._say(Moment(seat, "honest", facts), log_lines)
        elif others and (seat not in self.speakers or self.rng.random() < CALLED):
            self._exchange(self.rng.choice(others), seat, ("called", "bluffed"), log_lines, facts)
        else:
            self._say(Moment(seat, "bluffed", facts), log_lines)
        return True

    # --- deals ---------------------------------------------------------------------------------------
    def utter(self, message: Message, offer: Optional[Message], state: GameState, log_lines: int, people: Iterable[int]) -> None:
        """An offer, an answer to `offer` or a claim, in the words of its speaker. What rivals say among themselves
        is only heard aloud when they agree: a refused offer is no news to the rest of the table."""
        seat, people = message.speaker, set(people)
        if message.group not in (None, message.number):
            self._also_to(message, people)
            return
        ours = bool(people & {seat, message.to})
        bidding = message.act is Act.CLAIM and message.give.deed is Deed.PURSE and _bids_now(state, seat)
        kind = "offer" if message.act is Act.OFFER else "answer" if message.act is not Act.CLAIM else "claim" if bidding else "claims"
        text = wording.plain(message, offer, self.companies) if seat in people else self._voiced(message, offer, state)
        if bidding:
            self.claims[seat] = message.give.price
        self.speeches.append((log_lines, Speech(seat, self.names[seat], text, kind, int(offer is not None), message,
                                                ours or message.act in (Act.ACCEPT, Act.CLAIM), message.to, (message.to,),
                                                (message.number,), self._whom((message.to,)))))

    def _also_to(self, message: Message, people: set[int]) -> None:
        """The same offer to one more player is no new line, it only says to whom it goes."""
        k = next(k for k in range(len(self.speeches) - 1, -1, -1) if message.group in self.speeches[k][1].numbers)
        line, speech = self.speeches[k]
        seats = (*speech.heard_by, message.to)
        self.speeches[k] = line, replace(speech, loud=True, to=next((seat for seat in seats if seat in people), seats[0]), heard_by=seats,
                                         numbers=(*speech.numbers, message.number), whom=self._whom(seats))

    def _whom(self, seats: Sequence[Optional[int]]) -> str:
        if None in seats:
            return ""
        return "everyone" if len(seats) == len(self.companies) - 1 > 1 else " and ".join(self.companies[seat] for seat in sorted(seats))

    def offer_before(self, speech: Speech) -> Optional[Speech]:
        """The offer that a speech answers."""
        return self.speech_of(speech.message.about) if speech.message is not None else None

    def speech_of(self, number: Optional[int]) -> Optional[Speech]:
        """The line that puts a message into words."""
        return next((s for _, s in reversed(self.speeches) if number in s.numbers), None)

    @staticmethod
    def _lacks(seat: int, asked: Term, state: GameState) -> str:
        """Why a sale is turned down, if everybody can see that the goods are not there."""
        if asked.deed is not Deed.SELL:
            return ""
        wanted, there = 1 if asked.count is OPEN else asked.count, held(asked, state.players[seat].board.district(asked.side))
        return "" if there >= wanted else f"I have only {there}." if there else "I have none."

    def _voiced(self, message: Message, offer: Optional[Message], state: GameState) -> str:
        seat, ask, give = message.speaker, message.ask, message.give
        offer = offer and settled(offer, message.pick)
        if message.act in (Act.ACCEPT, Act.DECLINE):
            special = f"{message.act.value}_{offer.ask.deed.value}"            # (what has no short name has lines of its own)
            said = self._line(seat, special if special in voice_lines.KINDS else message.act.value, {"deal": wording.deal(offer.ask, self.companies),
                                                        "do": wording.will(offer.ask, self.companies)})
            return f"{said} {self._lacks(seat, offer.ask, state)}".rstrip() if message.act is Act.DECLINE else said
        if message.act is Act.CLAIM:
            if give.deed is Deed.PURSE and _bids_now(state, seat):
                seller = state.delivery.deliverer
                facts = {"other": self.companies[seller], "goods": crates(state.players[seller].ship.cargo), "amount": f"${give.price}"}
                return self._line(seat, "claim" if give.price else "out", facts)
            hearsay = give.seat is not None and give.deed is not Deed.LEADS
            return self._line(seat, f"their_{give.deed.value}" if hearsay else give.deed.value, self._facts(give))
        said = [self._line(seat, "counter", {})] if offer is not None else []
        plain = all(term is None or (term.span, term.turns) == (Span.TURNS, 1) for term in (ask, give))       # (what is usual is told beside it)
        first, last = ([f"{time[1:2].upper()}{time[2:]}."] if time and not plain else [] for time in wording.spans(ask, give))
        if ask.deed is Deed.OPEN:
            return " ".join([*said, self._half(seat, "give", give), *last, self._line(seat, "ask_open", {})])
        said.append(self._half(seat, "ask", ask))
        where = wording.whence(message, state)
        if ask.deed is Deed.BUY:
            said.append(where)
        said += first
        if give == ask:
            said.append("I will too.")
        elif give is not None and give.deed is Deed.OPEN:
            said.append(self._line(seat, "give_open", {}))
        elif give is not None and not wording.mirrored(ask, give):       # one offer, not two
            said.append("In return: " + self._half(seat, "give", give))
        return " ".join(said + last + ([where] if where and ask.deed is not Deed.BUY else []))

    def _half(self, seat: int, side: str, term: Term) -> str:
        """What is asked for or given, in the speaker's own way. What the other one has to name is asked for plainly."""
        if not term.is_open and not term.either:
            return self._line(seat, f"{side}_{term.deed.value}", self._facts(term))
        return wording.words(wording.parts((wording.ASK if side == "ask" else wording.GIVE)[term.deed], term, self.companies)) + "."

    def _facts(self, term: Term) -> dict[str, str]:
        said = wording.facts(term, self.companies)
        if term.deed is Deed.MAKE:
            said["color"] = said["n"] + said["color"]
        return {**said, "other": said["who"], "crates": f"{said['n']}{said['color']}"}

    def outcome(self, doer: int, other: int, term: Term, fate: str, asked: bool, log_lines: int,
                people: Iterable[int], away: bool = False) -> str:
        """What became of a promise, `asked` for or given in return, and what is said about it. A rival owns up to what
        it did or did not do. If it was a person who broke their word, the one who was let down says so: nobody puts
        words in a person's mouth. `away`: whom it concerns hears it later (bargains.py). Returns the words."""
        people = set(people)
        seat, kind = doer, {KEPT: "word_kept", BROKEN: "word_broke"}.get(fate, "word_lapsed")
        if doer in people and fate != KEPT:
            seat, kind = other, "wronged" if fate == BROKEN else kind
        if seat in people or seat != doer and fate not in (KEPT, BROKEN):
            return ""
        about = other if seat == doer else doer
        text = self._line(seat, kind, {"deal": wording.deal(term, self.companies), "do": wording.will(term, self.companies),
                                       "other": self.companies[about]})
        news = fate != KEPT or (asked or other in people) and term.deed not in REFRAINS     # what was done for you, or not done
        loud = bool(people & {doer, other}) and news and not away
        self.speeches.append((log_lines, Speech(seat, self.names[seat], text, kind, 0, None, loud, about)))
        return text

    def sold_first(self, seller: int, wanted: int, buyer: int, goods: str, log_lines: int, people: Iterable[int], away: bool) -> str:
        """Somebody else bought what `seller` had for sale for `wanted`. One of the two says so, a rival if there is one. If a
        person did it, the rival who was to get it tells them that it has noticed."""
        people = set(people)
        if buyer in people and wanted not in people:
            text = self._line(wanted, "noticed", {"other": self.companies[seller], "crates": goods})
            self.speeches.append((log_lines, Speech(wanted, self.names[wanted], text, "taken", 0, None, True, buyer)))
            return text
        seat = next((seat for seat in (seller, wanted) if seat not in people), None)
        if seat is None:
            return ""
        text = self._line(seat, "taken", {"other": self.companies[buyer], "crates": goods})
        self.speeches.append((log_lines, Speech(seat, self.names[seat], text, "taken", 0, None, bool(people & {seller, wanted}) and not away,
                                                wanted if seat == seller else seller)))
        return text

    def taken_back(self, log_lines: int) -> None:
        """Moves were undone, but words stay said: they move up to what is now the end of the log."""
        for k in range(len(self.speeches) - 1, -1, -1):
            if self.speeches[k][0] <= log_lines:
                break
            self.speeches[k] = log_lines, self.speeches[k][1]

    def _line(self, seat: int, kind: str, facts: Mapping[str, str]) -> str:
        return voice_lines.fill(self._pick(seat, kind, self.voice), facts)

    def _pick(self, seat: int, kind: str, rng: random.Random) -> str:
        """One of the character's lines, every one once before any is heard again."""
        lines = self.personas[seat].lines[kind]
        spent = self.used.setdefault((seat, kind), [])
        if len(spent) >= len(lines):
            del spent[:-1]
        line = rng.choice([line for line in lines if line not in spent] or lines)
        spent.append(line)
        return line

    def _say(self, moment: Moment, log_lines: int, beat: int = 0) -> None:
        line = self._pick(moment.seat, moment.kind, self.rng)
        self.spoke[moment.seat] = self.said[moment.kind] = self.last_word = self.moves
        text = voice_lines.fill(line, {key: self._words(key, value) for key, value in moment.facts.items()})
        self.speeches.append((log_lines, Speech(moment.seat, self.names[moment.seat], text, moment.kind, beat)))

    def _words(self, key: str, value) -> str:
        return self.companies[value] if key in SEATS else f"${value}" if isinstance(value, int) else value
