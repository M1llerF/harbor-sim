"""The rivals as characters: what they say at the table, and what each one seems to be up to.

Everything here is made from public information: the committed moves as every seat sees them, their public
events, and the open parts of the position. A scoring card never reaches it. Two exceptions, on purpose:

- A character who names a number for a sealed bid ("I'll go $5") sometimes tells the truth. How often depends
  on the character (`honest`); otherwise it is a bluff, picked from the range they like to name (`bluff`)
  without looking at the bid. Once the bids are open, the table compares.
- "I suspect your best colour is red" is what the speaker really suspects: the house bot's own belief about
  the cards (its `suspicion`), or for the simpler bots a guess from the bids everyone has seen. It can be wrong.

The bots don't listen: only a human can learn from the talk.

The words are in voices/ (see voice_lines.py). `moments` decides what is worth a remark, `TableTalk` who says
what and how often, and `read_rival` sums up a seat's recent moves."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable, Iterable, Optional, Sequence

from .. import components as C
from ..components import Color, PlayerColor
from ..events import AuctionOutbid, AuctionWon, BidsRevealed, LoanChanged
from ..moves import (AcceptBid, Bid, BuildFactory, BuildWarehouse, BuyOut, CashBid, EndTurn, FactoryPurchase, HarborPurchase,
                     LoadFromBank, Move, Produce, RaiseBankBid, Reprice, Sail, StartBankAuction)
from ..state import GameState, Location, LotKind, total
from . import voice_lines

GAP = 5             # moves a character stays quiet after speaking, unless the moment is big
RICH, POOR = 8, 3   # a delivery's top bid that delights or insults the seller
RECENT = 3          # turns that `read_rival` looks back
QUIET = 4           # moves without a word before somebody makes conversation
SMALL_TALK = 0.3    # chance of it, at each turn that ends after such a silence
NEIGHBOURLY = 0.5   # the same when two of them lie at the same dock
SURE = 0.5          # how sure a character must be of a colour to say so
CALLED = 0.5        # chance that somebody calls out a bluff once the bids are shown
IDLE_CASH = 12      # cash from which sitting still looks like saving up


@dataclass(frozen=True)
class Persona:
    key: str                          # its lines are voices/<key>.json
    name: str
    manner: str                       # one line for the Who's who panel
    chatty: float                     # chance to speak at an ordinary moment
    names_bid: float                  # chance to name a number when bidding
    honest: float                     # chance that the number is the real bid
    bluff: tuple[int, int]            # otherwise: from ... to dollars per container on offer
    called: str = ""                  # what the others call them, if not by name

    @property
    def lines(self) -> dict[str, tuple[str, ...]]:
        return _lines(self.key)


@lru_cache(maxsize=None)
def _lines(key: str) -> dict[str, tuple[str, ...]]:
    return voice_lines.load(key)


PERSONAS: dict[PlayerColor, Persona] = {
    PlayerColor.ORANGE: Persona("rosa", "Rosa", "Big talker. Names big numbers all the time, and rarely means them.",
                                0.6, 0.6, 0.15, (3, 6)),
    PlayerColor.PURPLE: Persona("duchess", "The Duchess", "Polite and proud. Seldom names a price, but usually keeps her word.",
                                0.45, 0.25, 0.7, (1, 4), called="Duchess"),
    PlayerColor.TEAL: Persona("finn", "Old Finn", "Says little. When he names a number it is often low, to lull you.",
                              0.3, 0.2, 0.4, (0, 2)),
    PlayerColor.PINK: Persona("pip", "Pip", "New and excitable. Blurts out the truth more often than not.",
                              0.7, 0.5, 0.6, (0, 5)),
    PlayerColor.BLACK: Persona("crane", "Mr. Crane", "Quietly ruthless. Bluffs when you least expect it.",
                               0.4, 0.3, 0.45, (2, 5)),
}

BIG = {"bid_won", "sold_rich", "sold_poor", "bank_won", "hello", "bluffed", "honest", "called"}   # said whatever the gap


@dataclass(frozen=True)
class Moment:
    seat: int
    kind: str
    facts: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Speech:
    seat: int
    name: str
    text: str
    kind: str
    beat: int = 0                     # its place in an exchange: 0 opens, 1 answers, 2 closes


def moments(before: GameState, actor: int, move: Move, events: Iterable) -> list[Moment]:
    """What a move gives the table to talk about, likeliest first. Reads public facts only."""
    found: list[Moment] = []
    opened = False
    for event in events:
        opened = opened or isinstance(event, BidsRevealed)
        if event.visible_to is not None:
            continue
        if isinstance(event, AuctionOutbid) and event.previous != event.bidder:
            found.append(Moment(event.previous, "outbid"))
        elif isinstance(event, AuctionWon):
            found.append(Moment(event.winner, "bank_won"))
        elif isinstance(event, LoanChanged) and event.change > 0:
            found.append(Moment(event.player, "loan"))
    match move:
        case Bid() if not before.delivery.runoff and not opened:
            found.append(Moment(actor, "claim", {"bid": move.amount}))
        case AcceptBid(winner=winner):
            amount = before.delivery.bids[winner]
            if amount:                           # nobody boasts of a cargo that nobody wanted
                found.append(Moment(winner, "bid_won", {"amount": amount}))
            if amount >= RICH or amount <= POOR:
                found.append(Moment(actor, "sold_rich" if amount >= RICH else "sold_poor", {"amount": amount}))
            losers = [(bid, seat) for seat, bid in before.delivery.bids.items() if seat != winner and bid > 0]
            if losers:
                found.append(Moment(max(losers)[1], "bid_lost", {"amount": amount}))
        case BuyOut():
            found.append(Moment(actor, "kept"))
        case BuildFactory() | BuildWarehouse():
            found.append(Moment(actor, "built"))
        case FactoryPurchase(seller=seller) | Sail(owner=seller, anchor=HarborPurchase()):
            found.append(Moment(seller, "customer", {"other": actor}))
        case HarborPurchase():
            found.append(Moment(before.players[actor].ship.harbor_owner, "customer", {"other": actor}))
        case Sail(to=Location.CONTAINER_ISLAND):
            found.append(Moment(actor, "pitch", {"cargo": total(before.players[actor].ship.cargo)}))
        case StartBankAuction() | RaiseBankBid() if isinstance(move.bid, CashBid):
            found.append(Moment(actor, "threat", {"offer": move.bid.amount}))
        case EndTurn() if before.turn_state.actions_used == 0:
            found.append(Moment(actor, "waiting"))
    return found


class TableTalk:
    """Listens to every committed move and lets the bots' characters answer. Their words never change how
    they play. `speeches` holds (log lines written before it, Speech), so a log can show each in its place."""

    def __init__(self, colors: Sequence[PlayerColor], speakers: Iterable[int], seed: int,
                 suspicion: Callable[[int, int], Optional[tuple[Color, float]]] = lambda seat, about: None):
        self.personas = [PERSONAS[color] for color in colors]
        self.names = [f"{p.name} ({c.value.title()})" for p, c in zip(self.personas, colors)]
        self.speakers = frozenset(speakers)
        self.rng = random.Random(f"table talk {seed}")
        self.speeches: list[tuple[int, Speech]] = []
        self.suspicion = suspicion          # (seat, about) -> (colour, how sure), for bots that keep a belief
        self.offers: dict[int, dict[Color, list]] = {}   # what each seat has bid per container, by colour on offer
        self.accused: set[tuple] = set()
        self.moves = self.last_word = 0
        self.spoke = {seat: -GAP for seat in self.speakers}
        self.used: dict[tuple[int, str], list[str]] = {}
        self.claims: dict[int, int] = {}     # the bids named out loud and not yet revealed
        self.kept_word = {seat: [0, 0] for seat in self.speakers}   # bluffs and true words so far, once revealed
        for beat, seat in enumerate(sorted(self.speakers)):
            self._say(Moment(seat, "hello"), 1, beat)     # one after another, under the log's "Game start" line

    def hear(self, before: GameState, actor: int, move: Move, events: Iterable, log_lines: int) -> None:
        """At most one character answers a move, so talk never piles up."""
        self.moves += 1
        for event in events:
            if isinstance(event, BidsRevealed) and not event.runoff:
                self._note_offers(before, event)
            if isinstance(event, BidsRevealed) and self._compare({who: bid for who, bid, _ in event.bids}, log_lines):
                return
        for moment in moments(before, actor, move, events):
            if moment.seat not in self.speakers:
                continue
            persona, big = self.personas[moment.seat], moment.kind in BIG
            chance = 1.0 if big else persona.names_bid if moment.kind == "claim" else persona.chatty
            if not big and moment.kind != "claim" and self.moves - self.spoke[moment.seat] < GAP:
                continue
            if self.rng.random() < chance:
                self._say(self._with_number(moment, before), log_lines)
                return
        if isinstance(move, EndTurn) and self.moves - self.last_word >= QUIET:
            together = self._neighbours(before)
            if together and self.rng.random() < NEIGHBOURLY:
                self._small_talk(*self.rng.choice(together), voice_lines.NEIGHBOURS, log_lines)
            elif self.rng.random() < SMALL_TALK:
                self._converse(log_lines)

    # --- conversation ----------------------------------------------------------------------------
    def _converse(self, log_lines: int) -> None:
        """Somebody breaks the silence: a suspicion, a tease or small talk, and whoever it was meant for answers."""
        seats = range(len(self.personas))
        speaker = self.rng.choice([s for s in sorted(self.speakers) for _ in range(1 + round(4 * self.personas[s].chatty))])
        hunches = [(sure, about, color) for about in seats if about != speaker
                   for color, sure in [self._hunch(speaker, about) or (None, 0)]
                   if sure >= SURE and (speaker, about, color) not in self.accused]
        if hunches and self.rng.random() < 0.5:
            _, about, color = max(hunches, key=lambda h: h[0])
            self.accused.add((speaker, about, color))
            self._exchange(speaker, about, ("suspect", "suspected"), log_lines, {"color": color.value})
            return
        rivals = sorted(self.speakers - {speaker})
        if not rivals:
            return
        about = self.rng.choice(rivals)
        if self.rng.random() < 0.4:
            self._exchange(speaker, about, (f"to_{self.personas[about].key}", "teased"), log_lines)
            return
        self._small_talk(speaker, about, self.rng.choice(sorted(set(voice_lines.TOPICS) - {voice_lines.NEIGHBOURS})), log_lines)

    def _neighbours(self, state: GameState) -> list[tuple[int, int]]:
        """Characters whose ships lie at the same dock, both ways round."""
        ships = {seat: state.players[seat].ship for seat in sorted(self.speakers)}
        return [(a, b) for a in ships for b in ships if a != b and ships[a].location is not Location.OCEAN
                and (ships[a].location, ships[a].harbor_owner) == (ships[b].location, ships[b].harbor_owner)]

    def _small_talk(self, speaker: int, about: int, topic: str, log_lines: int) -> None:
        seats = range(len(self.personas))
        parts = ("open", "reply", "close")[:3 if self.rng.random() < 0.4 else 2]
        third = self.rng.choice([s for s in seats if s not in (speaker, about)])
        self._exchange(speaker, about, [f"{topic}_{part}" for part in parts], log_lines, {"third": third})

    def _exchange(self, speaker: int, about: int, kinds: Sequence[str], log_lines: int, facts: dict = {}) -> None:
        for beat, kind in enumerate(kinds):
            seat, other = (about, speaker) if beat % 2 else (speaker, about)
            if seat not in self.speakers:        # the human answers for themselves
                return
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
        """The number a character names out loud. Only a claim may be the real one, as often as they are honest."""
        facts, purse, persona = moment.facts, before.players[moment.seat].cash, self.personas[moment.seat]
        if moment.kind == "claim":
            cargo = total(before.players[before.delivery.deliverer].ship.cargo)
            low, high = (cargo * dollars for dollars in persona.bluff)
            bluff = min(max(1, purse), self.rng.randint(low, high))
            amount = facts["bid"] if self.rng.random() < persona.honest else bluff
            return Moment(moment.seat, "claim" if amount else "out", {"amount": amount})
        if moment.kind == "pitch":
            return Moment(moment.seat, "pitch", {"amount": facts["cargo"] * self.rng.randint(3, 6)})
        if moment.kind == "threat":
            return Moment(moment.seat, "threat", {"amount": min(max(facts["offer"], purse), facts["offer"] + self.rng.randint(1, 6))})
        return moment

    def _compare(self, bids: dict[int, int], log_lines: int) -> bool:
        """The sealed bids are open: whoever named a number is caught bluffing, or gloats."""
        claims, self.claims = self.claims, {}
        told = [(abs(bids[seat] - said), seat, said) for seat, said in claims.items() if seat in bids]
        for off, seat, _ in told:
            self.kept_word[seat][off == 0] += 1
        if not told:
            return False
        gap, seat, said = max(told)
        if gap == 1:                             # near enough that nobody makes a fuss
            return False
        others = sorted(self.speakers - {seat})
        if gap == 0:
            if said == 0 or self.rng.random() < 0.5:   # keeping one's word needs no speech every time
                return False
            self._say(Moment(seat, "honest", {"amount": said}), log_lines)
        elif others and self.rng.random() < CALLED:
            self._say(Moment(self.rng.choice(others), "called", {"amount": said, "other": seat}), log_lines)
        else:
            self._say(Moment(seat, "bluffed", {"amount": said}), log_lines)
        return True

    def _say(self, moment: Moment, log_lines: int, beat: int = 0) -> None:
        lines = self.personas[moment.seat].lines[moment.kind]
        spent = self.used.setdefault((moment.seat, moment.kind), [])
        if len(spent) >= len(lines):         # every line once before any is heard again
            del spent[:-1]
        line = self.rng.choice([line for line in lines if line not in spent])
        spent.append(line)
        self.spoke[moment.seat] = self.last_word = self.moves
        if moment.kind == "out" or moment.kind == "claim" and "{amount}" in line:
            self.claims[moment.seat] = moment.facts["amount"]
        facts = {key: self._called(value) if key in ("other", "third") else value for key, value in moment.facts.items()}
        text = line.format_map(facts)
        text = text[0].upper() + text[1:]
        self.speeches.append((log_lines, Speech(moment.seat, self.names[moment.seat], text, moment.kind, beat)))

    def _called(self, seat: int) -> str:
        persona = self.personas[seat]
        return (persona.called or persona.name) if seat in self.speakers else "captain"


@dataclass(frozen=True)
class Reading:
    """What a seat seems to be up to: `now` in a few words, `why` from its open position and recent turns,
    `habits` over the whole game."""
    now: str
    why: str
    habits: str


KINDS = {Produce: "make", BuildFactory: "build", BuildWarehouse: "build", FactoryPurchase: "stock", HarborPurchase: "ship",
         Sail: "ship", LoadFromBank: "ship", StartBankAuction: "bank", RaiseBankBid: "bank", Reprice: "price"}
LEANS = {"make": ("Making goods", "produced lately"), "build": ("Expanding", "has been building"),
         "stock": ("Stocking up to resell", "buying from rivals' factories"), "ship": ("Out trading", "sailing around the harbors"),
         "bank": ("Working the Bank", "keeps bidding there"), "price": ("Adjusting prices", "hoping someone buys")}


def read_rival(state: GameState, entries: Sequence, seat: int) -> Reading:
    """`entries` is the public log's; `state` any view of the position."""
    player = state.players[seat]
    turns: dict[int, list] = {}
    bids, won, paid, sold = [], 0, 0, 0
    for entry in entries:
        for event in entry.events:
            if isinstance(event, BidsRevealed) and not event.runoff:
                bids += [amount for who, amount, _ in event.bids if who == seat]
        if isinstance(entry.move, AcceptBid):
            won += entry.move.winner == seat
            sold += entry.actor == seat
        if entry.actor == seat and not isinstance(entry.move, (Bid, AcceptBid, BuyOut)):
            turns.setdefault(entry.turn, []).append(entry.move)
    recent = [move for turn in sorted(turns)[-RECENT:] for move in turns[turn]]
    leans = Counter(KINDS[type(move)] for move in recent if type(move) in KINDS)
    cargo, leading = total(player.ship.cargo), [a for a in state.bank.auctions if a.bidder == seat]
    if cargo:
        now, why = "Carrying cargo", f"{cargo} container{'s' if cargo > 1 else ''} aboard"
        why += f", and {LEANS[leans.most_common(1)[0][0]][1]}" if leans else ", and in no hurry"
    elif leading:
        lot = leading[0]
        now, why = "Fighting for a Bank lot", ("offering $" + str(lot.cash_bid) if lot.kind is LotKind.CONTAINER
                                               else "offering containers for cash")
    elif leans:
        now, why = LEANS[leans.most_common(1)[0][0]]
    elif not turns:
        now, why = "Not started yet", "no turn so far"
    elif player.cash >= IDLE_CASH:
        now, why = "Saving up", f"sitting on ${player.cash}"
    else:
        now, why = "Waiting", f"only ${player.cash} in hand"
    habits = f"Average bid ${sum(bids) / len(bids):.0f}, highest ${max(bids)}; " if bids else "No delivery bids yet; "
    habits += f"won {won} deliver{'y' if won == 1 else 'ies'}, sold {sold}"
    if player.loans:
        habits += f"; {player.loans} loan{'s' if player.loans > 1 else ''}"
    return Reading(now, why, habits + ".")
