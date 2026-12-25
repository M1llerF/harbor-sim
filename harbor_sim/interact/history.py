"""What everybody at the table could remember: every negotiation, how each company kept its promises, whom it traded
with, and what was claimed about it.

`history` is a pure function of what is public: the messages, the deals that came of them (`Pact` follows the public moves),
the public log and the open position. It never reads a scoring card or a sealed bid, so it is the same for each person and
each bot. It counts and it quotes, but it never says whom to believe: claims that contradict each other stay side by side."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence

from ..components import COLORS, Color
from ..events import BidsRevealed, CashPaid, ContainersMoved
from ..moves import AcceptBid, BuyOut, EndTurn, FactoryPurchase, HarborPurchase, Produce, Sail
from ..parley import BROKEN, EXPIRED, KEPT, LAPSED, Act, Deed, Message, Pact, Parley, Term, settled, shades
from ..state import GameState
from ..zones import ZoneKind
from . import wording
from .suggest import POOR, standing

WAITING, RUNNING, REFUSED = "waiting", "running", "refused"      # beside what becomes of a promise
UNANSWERED, REPLACED = "unanswered", "replaced"                  # nobody said a word to it, or not before the next offer came
LET_DOWN = "let down"         # the other side broke its promise, so nothing was left to do
RICH = 10                     # dollars that speak against being low on money
ENOUGH = 2                    # deliveries with and without a colour, before the bids say something about it
STORES = (ZoneKind.FACTORY_LOT, ZoneKind.HARBOR_LOT)


@dataclass(frozen=True)
class Line:
    """One thing that was said or that happened. `act` is an `Act`, "counter", or what became of a promise."""
    turn: int
    seat: int
    act: str
    words: str
    number: int = -1                # of the message, if it is one


@dataclass(frozen=True)
class Thread:
    """One negotiation of two companies, from the first offer to what became of it."""
    seats: tuple[int, int]          # who began it, and whom they asked
    lines: tuple[Line, ...]
    status: str                     # WAITING, REFUSED, UNANSWERED, REPLACED, RUNNING, KEPT, BROKEN, EXPIRED or LAPSED
    offer: Message                  # the latest offer in it
    terms: str                      # what that says, with its times
    group: Optional[int] = None     # the number of the first offer, if the same went to several
    waits_for: Optional[int] = None # who has to answer
    parts: tuple[tuple[int, str], ...] = ()     # what is still to do: (seat, words)
    why: str = ""                   # why it came to nothing
    fates: dict[int, str] = field(default_factory=dict)      # what became of each seat's own promise

    @property
    def number(self) -> int:
        return self.lines[0].number

    @property
    def turn(self) -> int:
        """When something last happened in it."""
        return self.lines[-1].turn

    @property
    def agreed(self) -> bool:
        return self.status not in (WAITING, REFUSED, UNANSWERED, REPLACED)

    def of(self, seat: int) -> str:
        """The status as this side sees it: a deal is broken by the one who broke it, the other one is let down."""
        if not self.agreed or self.status == RUNNING:
            return self.status
        other = next(iter({*self.seats} - {seat}))
        return self.fates.get(seat) or (LET_DOWN if self.fates.get(other) == BROKEN else self.fates.get(other, self.status))


@dataclass(frozen=True)
class Counts:
    """Deals of one company. Each deal it `made` is in exactly one of the counts after it."""
    proposed: int = 0               # offers it made first. One to several companies counts once
    accepted: int = 0               # offers of others to which it said yes
    refused: int = 0                # and no
    made: int = 0
    kept: int = 0
    broken: int = 0                 # by itself
    let_down: int = 0               # by the other side
    expired: int = 0
    lapsed: int = 0                 # it never could be done
    outstanding: int = 0


@dataclass(frozen=True)
class Trade:
    """What one company bought from another and sold to it: crates and dollars, in the stores and at the island."""
    bought: int = 0
    paid: int = 0
    sold: int = 0
    earned: int = 0


@dataclass(frozen=True)
class Claim:
    """Something that was said about a company. `speaks_for` and `against` are what everybody could see, not a verdict."""
    turn: int
    speaker: int
    about: int
    term: Term
    words: str
    own: bool                       # said about itself, else it is hearsay
    speaks_for: tuple[str, ...] = ()
    against: tuple[str, ...] = ()


@dataclass(frozen=True)
class History:
    players: int
    threads: tuple[Thread, ...]     # by when they began
    claims: tuple[Claim, ...]
    _trades: dict[tuple[int, int], Trade]

    def of(self, seat: int) -> list[Thread]:
        """The negotiations in which a company took part."""
        return [thread for thread in self.threads if seat in thread.seats]

    def between(self, a: int, b: int) -> list[Thread]:
        return [thread for thread in self.threads if {a, b} == set(thread.seats)]

    def counts(self, seat: int) -> Counts:
        mine = self.of(seat)
        deals = Counter(thread.of(seat) for thread in mine if thread.agreed)
        said = Counter((line.act, line.seat) for thread in mine for line in thread.lines)
        return Counts(len({thread.number if thread.group is None else thread.group for thread in mine if thread.seats[0] == seat}),
                      said[Act.ACCEPT.value, seat], said[Act.DECLINE.value, seat], sum(deals.values()),
                      *(deals[kind] for kind in (KEPT, BROKEN, LET_DOWN, EXPIRED, LAPSED, RUNNING)))

    def trades(self, seat: int) -> dict[int, Trade]:
        """By the other company, only those with whom there was any trade."""
        found = {}
        for other in range(self.players):
            bought, sold = self._trades.get((seat, other), Trade()), self._trades.get((other, seat), Trade())
            if other != seat and bought.bought + sold.bought:
                found[other] = Trade(bought.bought, bought.paid, sold.bought, sold.paid)
        return found

    def claims_about(self, seat: int) -> list[Claim]:
        return [claim for claim in self.claims if claim.about == seat]


def history(messages: Sequence[Message], pacts: Iterable[Pact], entries: Sequence, state: GameState) -> History:
    """`entries` have the turn, the actor, the move and the events of every move, as the public log or `Follower.records`."""
    companies = [player.color.value.title() for player in state.players]
    seen = _Seen(entries, state, companies)
    return History(state.num_players, tuple(_threads(messages, pacts, state, companies)),
                   tuple(seen.claim(message) for message in messages if message.act is Act.CLAIM), seen.trades)


def _threads(messages: Sequence[Message], pacts: Iterable[Pact], state: GameState, companies: Sequence[str]) -> list[Thread]:
    deals = {pact.offer.number: pact for pact in pacts}
    parley = Parley(state.num_players, list(messages))
    waiting = {offer.number for offer in parley.open(state)} if not state.game_over else set()
    chains: dict[int, list[Message]] = {}
    for message in messages:
        if message.act is not Act.CLAIM:
            chain = chains[message.about] if message.about is not None else []
            chain.append(message)
            chains[message.number] = chain
    return [_thread(chain, deals, waiting, parley, state, companies) for number, chain in chains.items() if chain[0].number == number]


def _thread(chain: list[Message], deals: dict[int, Pact], waiting: set[int], parley: Parley, state: GameState,
            companies: Sequence[str]) -> Thread:
    first = chain[0]
    offer = next(message for message in reversed(chain) if message.act is Act.OFFER)
    changes = {message.number for message in chain if message.act in (Act.EXTEND, Act.CANCEL)}
    last = next(message for message in reversed(chain) if message.number not in changes)
    lines = [Line(m.turn, m.speaker, "counter" if m.act is Act.OFFER and m.about is not None else m.act.value,
                  wording.plain(m, None, companies) if m.number in changes else
                  wording.sentence(m.ask, m.give, companies) if m.act is Act.OFFER else "No." if m.act is Act.DECLINE else
                  "Yes." if m.pick is None else f"Yes, {companies[m.pick]}.", m.number)
             for m in chain]
    pact = deals.get(offer.number) if last.act is Act.ACCEPT else None
    offer = settled(offer, last.pick)
    sides = {"asked": (offer.to, offer.speaker, offer.ask), "given": (offer.speaker, offer.to, offer.give)}
    fates, status = {}, WAITING if last.number in waiting else REFUSED if last.act is Act.DECLINE else (
        REPLACED if last.act is Act.OFFER and parley.instead_of(last) is not None else UNANSWERED)
    if last.act is Act.ACCEPT:
        status = RUNNING
    if pact is not None:
        for side, kind in pact.fates.items():
            doer, other, term = sides[side]
            fates[doer] = kind
            lines.append(Line(pact.ended[side], doer, kind, wording.fate(companies[doer], companies[other], term, kind, pact.lapsed, companies)))
        if pact.over:
            status = next((kind for kind in (BROKEN, EXPIRED, LAPSED) if kind in fates.values()), KEPT)
    parts = [(seat, part) for seat in (offer.to, offer.speaker) if status == RUNNING and pact is not None
             and (part := wording.part(pact, seat, state, companies, "its"))]
    return Thread((first.speaker, first.to), tuple(lines), status, offer, wording.sentence(offer.ask, offer.give, companies), first.group,
                  offer.to if status == WAITING else None, tuple(parts), pact.lapsed if pact is not None else "", fates)


class _Seen:
    """What the public log and the open position say about each company."""

    def __init__(self, entries: Sequence, state: GameState, companies: Sequence[str]):
        self.state, self.companies = state, companies
        self.trades: dict[tuple[int, int], Trade] = {}
        self.won = [Counter() for _ in companies]            # what came to each island, by colour
        self.made: list[tuple[int, int, Counter]] = []       # (turn, seat, what it made)
        self.ended: list[tuple[int, int]] = []               # (turn, seat) of every turn that is over
        self.bids: list[tuple[int, dict[int, int]]] = []     # (turn, what each bid)
        self.offers = [[] for _ in companies]                # of each: (its bid for a container, the colours of the cargo)
        bids: dict[int, int] = {}
        for entry in entries:
            for event in entry.events:
                if isinstance(event, BidsRevealed) and not event.runoff:
                    bids = {seat: amount for seat, amount, _ in event.bids}
                    self.bids.append((entry.turn, bids))
                elif isinstance(event, ContainersMoved):
                    self._moved(entry, event, bids)
            if isinstance(entry.move, (EndTurn, AcceptBid, BuyOut)):
                self.ended.append((entry.turn, entry.actor))

    def _moved(self, entry, event: ContainersMoved, bids: dict[int, int]) -> None:
        crates, src, dst = Counter(dict(event.bag.items)), event.src, event.dst
        if isinstance(entry.move, Produce):
            self.made.append((entry.turn, entry.actor, crates))
        elif isinstance(entry.move, (FactoryPurchase, HarborPurchase, Sail)) and src.kind in STORES and src.owner != entry.actor:
            self._sold(entry.actor, src.owner, crates, sum(paid.amount for paid in entry.events if isinstance(paid, CashPaid)
                                                           and (paid.payer.owner, paid.payee.owner) == (entry.actor, src.owner)))
        elif src.kind is ZoneKind.SHIP and dst.kind is ZoneKind.ISLAND:
            self.won[dst.owner] += crates
            for seat, bid in bids.items():
                self.offers[seat].append((bid / sum(crates.values()), set(crates)))
            if dst.owner != src.owner:
                self._sold(dst.owner, src.owner, crates, bids.get(dst.owner, 0))

    def _sold(self, buyer: int, seller: int, crates: Counter, paid: int) -> None:
        now = self.trades.get((buyer, seller), Trade())
        self.trades[buyer, seller] = Trade(now.bought + sum(crates.values()), now.paid + paid)

    # --- what speaks for a claim, and what against it -------------------------------------------------
    def claim(self, message: Message) -> Claim:
        about, term = message.subject, message.give
        yes: list[str] = []
        no: list[str] = []
        getattr(self, f"_{term.deed.value}")(message, about, yes, no)
        return Claim(message.turn, message.speaker, about, term, wording.sentence(None, term, self.companies), about == message.speaker,
                     tuple(yes), tuple(no))

    def _loves(self, message: Message, seat: int, yes: list, no: list) -> None:
        color, won = message.give.color, self.won[seat]
        if won and max(won.values()) > 1:
            best = [one for one in COLORS if won[one] == max(won.values())]
            if best == [color]:
                yes.append(f"It has more {color.value} at the island than any other color.")
            elif color not in best:
                no.append(f"It has more {shades(best)} than {color.value} at the island.")
        for with_it, without in self._bids_for(seat, color):
            if with_it > without:
                yes.append(f"It bids more for cargos with {color.value}: ${with_it:.1f} a crate, else ${without:.1f}.")
            elif with_it < without:
                no.append(f"It bids less for cargos with {color.value}: ${with_it:.1f} a crate, else ${without:.1f}.")

    def _hates(self, message: Message, seat: int, yes: list, no: list) -> None:
        self._loves(message, seat, no, yes)

    def _cold(self, message: Message, seat: int, yes: list, no: list) -> None:
        self._loves(message, seat, no, yes)

    def _bids_for(self, seat: int, color: Color) -> list[tuple[float, float]]:
        groups = [[bid for bid, colors in self.offers[seat] if (color in colors) is there] for there in (True, False)]
        return [tuple(sum(bids) / len(bids) for bids in groups)] if min(map(len, groups)) >= ENOUGH else []

    def _purse(self, message: Message, seat: int, yes: list, no: list) -> None:
        bid = next((bids[seat] for turn, bids in self.bids if turn == message.turn and seat in bids), None)
        if bid is not None:
            (yes if abs(bid - message.give.price) < 2 else no).append(f"It then bid ${bid}.")

    def _poor(self, message: Message, seat: int, yes: list, no: list) -> None:
        if self.state.delivery is None:                      # (while bids are sealed nobody can tell)
            cash = self.state.players[seat].cash
            if cash <= POOR:
                yes.append(f"It has ${cash} now.")
            elif cash >= RICH:
                no.append(f"It has ${cash} now.")

    def _ends(self, message: Message, seat: int, yes: list, no: list) -> None:
        left = self.state.supply.containers
        scarce = sorted(COLORS, key=lambda color: left[color])[:2]
        made = sum((made for turn, who, made in self.made if who == seat and turn >= message.turn), Counter())
        used = [color for color in scarce if made[color]]
        if used:
            yes.append(f"It has made {' and '.join(f'{made[color]} {color.value}' for color in used)} since then, which runs out first.")
        elif sum(who == seat and turn >= message.turn for turn, who in self.ended) >= 2:
            no.append("It has made nothing since then that runs out soon.")

    def _leads(self, message: Message, seat: int, yes: list, no: list) -> None:
        if self.state.delivery is None:
            worth = [standing(self.state, one) for one in range(self.state.num_players)]
            best = [one for one, value in enumerate(worth) if value == max(worth)]
            if seat in best:
                yes.append("By what lies on the table it is ahead now.")
            else:
                no.append(f"By what lies on the table {' and '.join(self.companies[one] for one in best)} is ahead now.")
