"""The talking half of the house bot: weighs deals, follows promises, learns about rivals and searches with all of it.

A deal is weighed by playing it out in imagined games where both sides keep it, one side breaks it, or nobody agreed.

Deals of others count too. Whoever takes away what a deal is about, mostly by buying the goods first, breaks no promise, but
crosses it. The search sees what that does to everybody, with the answer that each player is known for (people.py). It has no
answer of its own prescribed: what it does next, and what it offers to whom, is what gives it the best chance to win.
Gains are in points of win chance (0 to 100). `talker.py` feeds it from the game."""

from __future__ import annotations

import ctypes as ct
import random
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np

from ..components import COLORS, SCORING_CARDS
from ..feelings import Feelings
from ..interact.suggest import shorter
from ..parley import COUNTERS, OPEN as UNNAMED, REFRAINS, Act, Deed, Message, Span, Term, filled, settled
from ..state import Side
from . import bridge
from .people import Rival, squashes

DEEDS = (Deed.SELL, Deed.MAKE, Deed.BUY, Deed.SHIP, Deed.BID, Deed.PASS, Deed.SHUN, Deed.RUSH, Deed.LOWER, Deed.VISIT, Deed.YIELD)
SELL, MAKE, BUY, SHIP, BID, PASS, SHUN, RUSH, LOWER, VISIT, YIELD = range(11)
KNOWN = 8                                                 # the deeds that the network has learnt. The others are played out
NEW_IDEAS, NEW_CHANCE = 2, 0.5                           # how many offers of the other kinds are played out as well, and how often
SIDES = (Side.FACTORY, Side.HARBOR)
SPANS = tuple(Span)
TURNS, THIS, READY, DELIVERY, END = range(5)
COLORED, PRICED, SEATED = (SELL, MAKE, BUY, SHIP, RUSH), (SELL, BUY, BID, LOWER), (BUY, BID, SHUN, VISIT, YIELD)
AVOIDS = tuple(DEEDS.index(deed) for deed in DEEDS if deed in REFRAINS)
NONE = (-1, 0, 0, 0, 0, 0, 0, 1, 0)                       # a native term, as `to_native` says
OPEN, BROKEN, KEPT, VOID, EXPIRED = -1, 0, 1, 2, 3
DEALS = Path(__file__).resolve().parent / "deals.npz"
GUESS_ERROR = 4.5                                         # of the network, in points
STRANGER = 0.33                                           # how likely an unknown rival keeps a promise that costs a point
LOYAL = 10.0                                              # points for our word from which we always mean it
ROW = 14                                                  # numbers per deal in house_deals
FOR_ALL = {PASS, SHUN, YIELD, BID, VISIT, RUSH}           # what one may want from everybody at once
TO_ALL = {-1, PASS, SHUN, YIELD, LOWER, RUSH}             # and can promise to everybody at once
CROSS_ROUNDS = 2                                          # for which a crossed deal matters, as CROSS_TURNS in native/talk.hpp
LONG = {END: 4, DELIVERY: 2, THIS: 1}                     # turns for which a promise of such a time is played out
ASKED_US = 0.0, 1.0                                       # hope and eagerness (see _rank) when they leave it to us: even a steep price is an answer
FILLS = 60                                                # ways to fill an open offer that get a first look
P = lambda a: a.ctypes.data_as(ct.c_void_p)


class NTerm(ct.Structure):
    _pack_, _layout_ = 1, "ms"
    _fields_ = [(n, ct.c_int8) for n in ("deed", "color", "side", "price", "seat", "count", "who", "turns", "span", "trade")]


class Duty(ct.Structure):
    _pack_, _layout_ = 1, "ms"
    _fields_ = [("t", NTerm), ("since", ct.c_int16), ("after", ct.c_int8), ("state", ct.c_int8), ("mate", ct.c_int8),
                ("left", ct.c_int8), ("able", ct.c_int8), ("there", ct.c_int8), ("other", ct.c_int8), ("chance", ct.c_float)]


@dataclass
class Policy:
    """How it talks. Numbers found by self play."""
    offer_margin: float = 0.7        # expected gain from which an offer is worth making
    accept_margin: float = 0.3
    first_margin: float = 1.5        # the same when we have to go first and trust them for the rest
    liars: float = 0.55              # share of liars we expect before we know somebody
    counter_edge: float = 0.8        # how much better a counter offer must be than a plain yes
    trust: float = 1.5               # what a kept promise is worth to us at the start of the game, in points
    offers: int = 2                  # a turn, each to another rival
    least_hope: float = 0.4          # makes no offer that is less likely to be taken
    doubt: float = 1.0               # how much more an offer has to promise if its receiver rarely keeps their word (0: no more)
    rest: int = 1                    # rounds without offers to a rival who said no, longer if they do it again
    again: int = 4                   # rounds before it asks the same rival for the same thing again
    ask_open: float = 0.7            # how often it lets a rival name the terms who has turned down the last offer, or whom it does not know
    open_yield: float = 0.35         # share of what a favour is worth to us that is left after they named their price
    groups: bool = True              # asks everybody at once for what it wants from everybody
    seconds: float = 0.09            # for playing deals out, per call. 0: trust the network alone
    share: float = 1.0               # of offers that are made at all when they look good
    use_claims: bool = True          # believe others' claims a little
    claim: float = 0.12              # chance per own turn to make a remark, when there is one worth making
    lie: float = 0.5                 # share of remarks about our colours that are lies
    warn: bool = True                # warns the table of a leader
    aware: bool = True               # sees when a deal of others is crossed, and what each of them is likely to do then
    warmth: float = 0.5              # points by which a friend is asked before others


def mask(values):
    return sum(1 << value for value in values)


def bits(value):
    return [k for k in range(8) if value >> k & 1]


def to_native(term, who):
    """A term as the engine has it: deed, colours (a mask), side, price, seat (a mask for a boycott), count, whose it is, turns, span."""
    if term is None:
        return NONE
    seat = mask(term.seats) if term.deed is Deed.SHUN else 0 if term.seat is None else term.seat
    return (DEEDS.index(term.deed), mask(map(COLORS.index, term.colors)), int(term.side is Side.HARBOR), term.price or 0, seat,
            term.count, who, term.turns, SPANS.index(term.span))


def from_native(t):
    if t[0] < 0:
        return None
    deed, colors, side, price, seat, count, _, turns, span = t
    return Term(DEEDS[deed], tuple(COLORS[c] for c in bits(colors)) if deed in COLORED else None, SIDES[side] if deed in (SELL, LOWER) else None,
                price if deed in PRICED else None, tuple(bits(seat)) if deed == SHUN else seat if deed in SEATED else None, count, turns, SPANS[span])


def together(first, second):
    """at_once() for two native terms."""
    return (THIS in (first[8], second[8]) or first[0] in AVOIDS and (first[8] in (DELIVERY, END) or first[0] == second[0])
            or second[0] in AVOIDS and second[8] == DELIVERY)


def pair(ask, give, since, chances=(1.0, 1.0)):
    """Both halves in the order they are due, and whether the second was asked for (goods come before their sale)."""
    make = lambda t, p, after, trade, mate: Duty(NTerm(*t, trade), since, after, OPEN, mate, chance=p, other=other(t))
    other = lambda t: -1 if give[0] < 0 else ask[6] + give[6] - t[6]
    if give[0] < 0:
        return (make(ask, chances[0], -1, 0, 0), make(NONE, 0, -1, 0, 0)), False
    trade = any(g[0] in (SELL, MAKE) and b[0] == BUY and g[1] & b[1] for g, b in ((ask, give), (give, ask)))
    turned = trade and ask[0] == BUY
    (a, p), (b, q) = ((give, chances[1]), (ask, chances[0])) if turned else ((ask, chances[0]), (give, chances[1]))
    return (make(a, p, -1, 0, 1), make(b, q, -1 if together(a, b) else 0, int(trade), -1)), turned


ROWS = np.dtype([(n, "i1") for n in ("deed", "color", "side", "price", "seat", "count", "who", "turns", "span", "trade")]
                + [("since", "<i2"), ("after", "i1"), ("state", "i1"), ("mate", "i1"), ("left", "i1"), ("able", "i1"), ("there", "i1"),
                   ("other", "i1"), ("chance", "<f4")])


def pairs(asks, gives, since):
    """pair() for many deals at once: rows of two duties, and which were turned round."""
    goods = lambda a, b: np.isin(a[:, 0], (SELL, MAKE)) & (b[:, 0] == BUY) & ((a[:, 1] & b[:, 1]) > 0)
    turned = goods(gives, asks)
    trade = turned | goods(asks, gives)
    out = np.zeros((len(asks), 2), dtype=ROWS)
    first, second = np.where(turned[:, None], gives, asks), np.where(turned[:, None], asks, gives)
    for k, name in enumerate(ROWS.names[:9]):
        out[name][:, 0], out[name][:, 1] = first[:, k], second[:, k]
    out["trade"][:, 1] = trade
    out["since"], out["state"], out["chance"] = since, OPEN, 1.0
    out["after"][:, 0] = -1
    lonely = gives[:, 0] < 0
    out["other"] = np.where(lonely[:, None], -1, out["who"][:, ::-1])
    out["mate"][:, 0], out["mate"][:, 1] = np.where(lonely, 0, 1), np.where(lonely, 0, -1)
    out["after"][:, 1] = [-1 if not alone and together(a, b) else 0 for a, b, alone in zip(first.tolist(), second.tolist(), lonely)]
    return out, turned


class Deal:
    """An agreement at the table. `cost` and `natural`: what keeping it costs its owners, and how likely they do it anyway."""
    def __init__(self, offer, turn, lib, state):
        self.offer, self.sides = offer, (offer.speaker, offer.to)
        self.ask, self.give = to_native(offer.ask, offer.to), to_native(offer.give, offer.speaker)
        self.duties, self.turned = pair(self.ask, self.give, turn)
        self.duties = (Duty * 2)(*self.duties)
        self.size = 1 if self.give[0] < 0 else 2
        for duty in self.duties[:self.size]:
            duty.other = offer.speaker + offer.to - duty.t.who
        lib.house_begin(self.duties, self.size, ct.byref(state))
        self.reach = lib.house_reach(self.duties, self.size, ct.byref(state))       # which halves can still be done, as a mask
        self.crossed = False                              # somebody else took away what it is about
        self.cost, self.natural = [1.0, 1.0], [0.3, 0.3]

    @property
    def over(self):
        return all(d.state != OPEN for d in self.duties[:self.size])

    @property
    def quiet(self):
        """Nothing is left of it but to keep away from something for long, or it was crossed, which need not stop other deals."""
        return self.crossed or all(d.state != OPEN or d.t.deed in AVOIDS and d.t.span in (DELIVERY, END) for d in self.duties[:self.size])


@dataclass
class Crossing:
    """A move that took away what a deal of others was about. `loser` is who had counted on it."""
    turn: int
    by: int
    loser: int
    deal: Deal
    open: bool = True                                     # we still watch what the loser does


_ready = False


def load_deals(lib):
    global _ready
    if not _ready:
        z = np.load(DEALS)
        lib.house_deal_net(int(z["h"][0]), int(z["h"][1]), P(z["w"].astype(np.float32)))
        _ready = True


def rows(deals):
    """Pairs of duties as rows, if they are not yet."""
    if isinstance(deals, np.ndarray):
        return deals
    return np.frombuffer((Duty * (2 * len(deals)))(*[d for p in deals for d in p]), dtype=ROWS).reshape(-1, 2).copy()


def unknown(pairs):
    """For every pair of duties whether the network has not learnt one of its deeds, or a boycott of several."""
    deeds, seats = pairs["deed"], pairs["seat"]
    return ((deeds >= KNOWN) | (deeds == SHUN) & (seats & (seats - 1) > 0)).any(axis=1)


def longest(pairs):
    """For how many turns the longest promise among them is played out."""
    span, turns = pairs["span"], pairs["turns"].copy()
    for kind, long in LONG.items():
        turns[span == kind] = long
    return int(turns[pairs["deed"] >= 0].max(initial=1))


def column(grid, color):
    return sum(row[color] for row in grid)


class Brain:
    def __init__(self, seat, players, population, seed, policy=None, feelings=None):
        self.lib = bridge.load()
        self.lib.house_keeps.restype = ct.c_int
        self.seat, self.players, self.population = seat, players, population
        self.rng = random.Random(seed)
        self.policy = policy or Policy()
        self.feelings = feelings or Feelings()
        self.rivals = ct.create_string_buffer(self.lib.house_rivals_size())
        self.memory = ct.create_string_buffer(self.lib.house_memory_size())
        self.lib.house_memory_init(self.memory)
        self.people = {i: self._stranger(i) for i in range(players) if i != seat}
        self.said = []                                    # every message heard, by number
        self.deals = []                                   # still running
        self.crossings = []                               # of the last rounds
        self.waiting = {}                                 # our open offers: by number, the gain for them and for us
        self.answered = set()
        self.last_offer = {}                              # what we asked last of each rival, not to say it twice
        self.asked = {}                                   # when we asked whom for what, unless they agreed
        self.warned = -99
        self.leader_named = {}                            # who was said to be ahead, by anybody, and when
        load_deals(self.lib)

    def _stranger(self, seat):
        """What it thinks of somebody before the first word: friends are believed sooner."""
        liars = min(.9, max(.1, self.policy.liars - .4 * self.feelings[seat]))
        return Rival(((1 - liars) / 2, (1 - liars) / 2, liars))

    # What everybody saw and heard.

    def begin(self, state):
        self.lib.house_rivals_init(ct.byref(state), self.seat, len(self.population), self.rivals)

    def observe(self, seen, actor, move):
        """Learns cards and styles from a move, made in the state `seen`."""
        self.lib.house_rivals_observe(ct.byref(seen), actor, ct.byref(move), P(self.population), len(self.population), self.rivals)

    def moment(self, state):
        """What `follow` has to know of the position before a move."""
        return self.lib.house_moment(ct.byref(state))

    def follow(self, turn, before, actor, move, after):
        """Who kept their word, after every move."""
        if self.policy.aware:
            self._watch(turn, actor, move, after)
        for deal in self.deals:
            states = [d.state for d in deal.duties]
            self.lib.house_follow(deal.duties, deal.size, turn, before, actor, ct.byref(move), ct.byref(after))
            for k in range(deal.size):
                d = deal.duties[k]
                if d.state != states[k] and d.state in (KEPT, BROKEN) and d.t.who != self.seat:
                    self.people[d.t.who].acted(d.state == KEPT, deal.cost[k], deal.natural[k])
                    if self.seat in deal.sides:
                        self.feelings.settled(d.t.who, d.state == KEPT)
            if self.policy.aware:
                self._crossed(deal, turn, actor, after)
        self.deals = [deal for deal in self.deals if not deal.over]

    def _crossed(self, deal, turn, actor, after):
        """Whether this move of somebody else took away what a deal was about. It is no broken promise, so nobody's word is worth less."""
        was, deal.reach = deal.reach, self.lib.house_reach(deal.duties, deal.size, ct.byref(after))
        if deal.reach:
            deal.crossed = False                          # there is something to be had again
        for k in range(deal.size):
            d = deal.duties[k]
            if (was & ~deal.reach) >> k & 1 and d.state == OPEN and actor not in deal.sides:
                deal.crossed = True
                loser = d.t.who if d.t.deed == BUY else d.other
                self.crossings.append(Crossing(turn, actor, loser, deal))
                if self.seat in deal.sides:               # it can be agreed on anew, or with somebody else
                    other = deal.sides[deal.sides[0] == self.seat]
                    self.last_offer.pop(other, None)
                    self.asked = {key: when for key, when in self.asked.items() if key[0] != other}

    def _changed(self, m):
        """Somebody was quicker, and one of the two said what becomes of their deal."""
        for deal in [deal for deal in self.deals if deal.offer.number == m.about]:
            deal.crossed = False
            for d in deal.duties[:deal.size]:
                if d.state == OPEN and m.act is Act.CANCEL:
                    d.state = VOID
                elif d.state == OPEN and d.t.deed == BUY:
                    d.left = (d.left or d.t.turns) + 1
        self.deals = [deal for deal in self.deals if not deal.over]

    def _watch(self, turn, actor, move, after):
        """What those who were crossed do then: that is how we know what they would do if it were us."""
        for c in self.crossings:
            if c.open and c.loser == actor and c.loser != self.seat and self.lib.house_bought_from(ct.byref(move), ct.byref(after), actor) == c.by:
                self.people[actor].crossed("bought")
                c.open = False
            elif turn > c.turn + CROSS_ROUNDS * self.players:
                if c.open and c.loser != self.seat:
                    self.people[c.loser].crossed("kept away")
                c.open = False
        self.crossings = [c for c in self.crossings if turn <= c.turn + CROSS_ROUNDS * self.players]

    def _against(self, m, offer):
        """Whether somebody who was crossed offers or takes a boycott of whoever did it."""
        said = m if m.act is Act.OFFER else offer
        for c in self.crossings:
            if c.open and c.loser == m.speaker != self.seat and m.act is not Act.DECLINE and any(
                    term.deed is Deed.SHUN and c.by in term.seats for term in said.terms):
                self.people[m.speaker].crossed("word")
                c.open = False

    def _targets(self):
        """(who crossed a deal of ours lately, from whom we still have to get goods that others could buy first)"""
        mine = [d for deal in self.deals if self.seat in deal.sides and not deal.crossed for d in deal.duties[:deal.size]]
        return ({c.by for c in self.crossings if c.loser == self.seat} if self.policy.aware else set(),
                {d.t.seat for d in mine if d.state == OPEN and d.t.deed == BUY and d.t.who == self.seat} if self.policy.aware else set())

    def _reactions(self):
        """Who may stay away from whom in imagined games, if somebody crosses them. None if we do not think of it."""
        return np.array([self.people[i].answers if i in self.people else 0.0 for i in range(5)], dtype=np.float32) if self.policy.aware else None

    def hear(self, messages, state):
        for m in messages:
            while len(self.said) <= m.number:
                self.said.append(None)
            self.said[m.number] = m
            if m.about is not None:
                self.answered.add(m.about)
            offer = self.said[m.about] if m.about is not None else None
            if m.act in (Act.EXTEND, Act.CANCEL):
                self._changed(m)
                continue
            if m.act in (Act.OFFER, Act.ACCEPT):
                self._against(m, offer)
            if m.act is Act.CLAIM and m.give.deed is Deed.LEADS:
                self.leader_named[m.give.seat] = m.turn
            if m.speaker != self.seat:
                self.people[m.speaker].spoke = True
            elif m.act is Act.OFFER and m.number not in self.waiting:      # our own offer, now with its number
                self.waiting[m.number] = self.expected.get(m.to, (0.0, 0.0))
            if m.about in self.waiting:
                theirs, _ = self.waiting.pop(m.about)
                rival = self.people[m.speaker]
                if theirs is not None:                    # (to an open offer there is no yes)
                    rival.answered(theirs, m.act is Act.ACCEPT)
                rival.streak = rival.streak + 1 if m.act is Act.DECLINE else 0
                if m.act is Act.DECLINE:
                    rival.rest_until = m.turn + self.policy.rest * self.players * min(3, rival.streak)
                elif m.act is Act.ACCEPT:
                    self.asked = {key: turn for key, turn in self.asked.items() if key[0] != m.speaker}
            if m.act is Act.ACCEPT and offer is not None:
                deal = Deal(settled(offer, m.pick), m.turn, self.lib, state)
                self.deals.append(deal)
                if self.seat in deal.sides:
                    self._study(deal, state)
            elif m.act is Act.CLAIM and m.speaker != self.seat and self.policy.use_claims:
                self._believe(m, state)
        for number in [n for n in self.waiting if n < len(self.said) and self.said[n] is not None]:
            offer = self.said[number]
            if state.turn - offer.turn >= 1:              # a talker answers at once, a person within their next turn
                if state.turn - offer.turn > self.players or not self.people[offer.to].spoke:
                    self.waiting.pop(number)
                    self.people[offer.to].ignored += 1

    def _believe(self, m, state):
        """A claim is weak evidence, as strong as its speaker has been truthful, and weaker about somebody else. What the
        table shows is checked at once. Saying it again adds nothing, and saying something else instead is a lie."""
        speaker, deed, color, about = self.people[m.speaker], m.give.deed, m.give.color, m.subject
        own = about == m.speaker
        before, speaker.claimed[deed, about] = speaker.claimed.get((deed, about)), color or True
        if before == speaker.claimed[deed, about]:
            return
        if deed in (Deed.POOR, Deed.LEADS):
            right = state.p[about].cash <= 3 if deed is Deed.POOR else max(self._chances(state)) - self._chances(state)[about] < .05
            speaker.truth[not right] += .5
            return
        if deed not in (Deed.LOVES, Deed.HATES, Deed.COLD):
            return
        if own and before is not None:
            speaker.truth[1] += 1
        places = {Deed.LOVES: (0,), Deed.HATES: (4,), Deed.COLD: (2, 3, 4)}[deed]
        fits = [any(card[k] is color for k in places) for card in SCORING_CARDS]
        weight = 1.0 if own else .5
        if about == self.seat:                            # nobody can tell us about our own card, but we see who guesses wrong
            speaker.truth[not fits[state.p[about].card]] += weight / 2
            return
        looks, usual = sum(b for b, fit in zip(self.cards()[about], fits) if fit), sum(fits) / len(fits)
        honest = speaker.truthful * (1.0 if own else .6)
        clear = looks > 1.5 * usual or looks < .5 * usual                # judged by what their play has shown so far
        speaker.truth[0] += weight * (looks if clear else .2)
        speaker.truth[1] += weight * (1 - looks if clear else .2)
        like = np.array([honest + (1 - honest) * usual if fit else (1 - honest) * usual for fit in fits], dtype=np.float64)
        self.lib.house_rivals_hint(self.rivals, about, P(like))

    def cards(self):
        out = np.zeros((5, 5), dtype=np.float32)
        self.lib.house_rivals_read(self.rivals, P(out), None)
        return out

    # Weighing.

    def weigh(self, state, pairs, seconds, sims=100000, turns=None):
        """Gains in points per seat for each pair of duties, over what happens without it. Row 0: the chances without a deal."""
        if self.deadline and seconds > 0:                 # the arena stops a call of talk() after 0.3 s
            seconds = min(seconds, max(1e-3, self.deadline - time.perf_counter()))
        pairs = rows(pairs)
        held, n, _ = self._standing()
        out = np.zeros((len(pairs) + 1, ROW))
        until = state.turn + (turns or (longest(pairs) + 1) * self.players + 2)
        done = self.lib.house_deals(ct.byref(state), self.rivals, self.memory, P(self.population), len(self.population), self.seat, held, n,
                                    P(pairs), len(pairs), until, sims, ct.c_double(seconds), ct.c_uint64(self.rng.getrandbits(62)), P(out),
                                    self._react())
        out[:, :10] *= 100
        return out, done

    def _react(self):
        self._answers = self._reactions()                 # (kept, as the engine only gets its address)
        return None if self._answers is None else P(self._answers)

    def _standing(self):
        """The running deals as duties, with the chance that a rival keeps theirs, and what keeping ours is worth to us.
        The more our word is worth to us, the more often we keep it in our own imagined games."""
        duties, trust = [], []
        for deal in self.deals[-6:]:
            base = len(duties)
            for k in range(deal.size):
                d = Duty.from_buffer_copy(deal.duties[k])
                if d.after >= 0:
                    d.after = base
                mine = d.t.who == self.seat
                stake = self._stake(deal.sides[deal.sides[0] == d.t.who]) if mine else 0.0
                d.chance = min(1.0, stake / LOYAL) if mine else self.people[d.t.who].keeps(deal.cost[k], deal.natural[k])
                duties.append(d)
                trust.append(stake / 100)
        for c in [c for c in self.crossings if c.loser != self.seat][-2:]:      # what somebody may have in mind now
            duties.append(Duty(NTerm(SHUN, 0, 0, 0, 1 << c.by, 1, c.loser, max(1, CROSS_ROUNDS - (self.now - c.turn) // self.players), TURNS, 0),
                               c.turn, -1, OPEN, 0, chance=self.people[c.loser].answers, other=-1))
            trust.append(0.0)
        return (Duty * max(1, len(duties)))(*duties), len(duties), np.array(trust + [0.0], dtype=np.float32)

    def _stake(self, to):
        """What our word to them is worth now, in points: less as the game runs out, nothing if nobody listens."""
        if not any(r.spoke for r in self.people.values()):
            return 0.0
        return self.policy.trust * self.left * max(0.0, 1 + self.feelings[to])

    left = 1.0
    now = 0
    expected = {}
    deadline = None

    def _see(self, state):
        self.now, a = state.turn, sorted(state.supply)
        self.left = min(1.0, 1.3 * (a[0] + a[1]) / (2 * state.total))

    def _study(self, deal, state):
        """What keeping its halves costs their owners, and how often they would do it unasked."""
        a, b = deal.sides
        other = b if a == self.seat else a
        first, second = deal.duties[0].t.who, deal.duties[1].t.who
        single = Duty.from_buffer_copy(deal.duties[0]), Duty(NTerm(*NONE, 0), state.turn, -1, OPEN, chance=1.0)
        both, alone = self.guess(state, [tuple(deal.duties), single], [other, other])
        of = lambda row, who: row[0] if who == self.seat else row[1]
        deal.cost[0], deal.natural[0] = -of(alone, first), both[2]
        if deal.size > 1:
            deal.cost[1], deal.natural[1] = of(alone, second) - of(both, second), both[3]

    def guess(self, state, pairs, others):
        """The network's opinion of each deal: our gain, theirs, and how likely each half happens anyway. It has none of the
        deeds that it has not learnt. Of several colours it sees the one that is best for whoever goes first."""
        pairs, others = rows(pairs), np.asarray(others, dtype=np.int32)
        shades = pairs["color"]
        several = np.flatnonzero((shades & (shades - 1) > 0).any(axis=1))
        extra, owner = [], []
        for k in several:
            for c in bits(int(shades[k, 0] | shades[k, 1])):
                one = pairs[k].copy()
                one["color"] = np.where(one["color"] >> c & 1, 1 << c, one["color"])
                extra.append(one)
                owner.append(k)
        everything = np.concatenate([pairs, np.stack(extra)]) if extra else pairs
        who = np.ascontiguousarray(np.concatenate([others, others[owner]]) if extra else others)
        out = np.zeros((len(everything), 4), dtype=np.float32)
        self.lib.house_deal_guess(ct.byref(state), self.rivals, self.seat, P(everything), P(who), len(everything), P(out))
        for k in several:
            own = [len(pairs) + j for j, of in enumerate(owner) if of == k]
            out[k] = out[max(own, key=lambda j: out[j][0 if pairs[k, 0]["who"] == self.seat else 1])]
        out = out[:len(pairs)]
        out[:, 2:] = out[:, 2:].clip(.02, .98)
        out[unknown(pairs)] = 0, 0, .3, .3
        return out.astype(float)

    def judge(self, state, pairs, others, seconds):
        """The network's opinion, corrected by playing the deals out for a while."""
        pairs = rows(pairs)
        out = self.guess(state, pairs, others)
        if seconds > 0.004:
            played, sims = self.weigh(state, pairs, seconds)
            for k, other in enumerate(others):
                for column_, seat in ((0, self.seat), (1, other)):
                    error = max(0.6, played[k + 1][5 + seat], 6 / max(1, sims) ** .5)
                    w = GUESS_ERROR ** 2 / (GUESS_ERROR ** 2 + error ** 2)
                    out[k][column_] = w * played[k + 1][seat] + (1 - w) * out[k][column_]
            strange = unknown(pairs)
            out[strange, 2:] = played[1:][strange, 12:14].clip(.02, .98)
        return out

    # What could be asked, and what could be given for it.

    def _terms(self, s, who, other, leader):
        """Things `who` could do that touch `other`, as native terms."""
        A, B, out = s.p[who], s.p[other], []
        load = sum(B.cargo)
        if load:                                          # bids on their next delivery
            rich = A.cash + (10 if A.loans < 2 else 0)
            out += [(BID, 0, 0, v, other, 1, who) for v in sorted({round(load * k) for k in (1.5, 2.5, 3.2, 4, 5)}) if 3 <= v <= rich]
        room, hold = A.wh - sum(map(sum, A.hd)) - A.hres, 5 - sum(A.cargo)
        for c in range(5):                                # buys from them
            f, h = column(B.fd, c), column(B.hd, c)
            if f and room > 0:
                low = next(i + 1 for i in range(4) if B.fd[i][c])
                out.append((BUY, 1 << c, 0, low, other, 1, who))
                if f > 1 and room > 1:
                    out.append((BUY, 1 << c, 0, max(low, 3), other, 2, who))
            elif h and hold > 0:
                low = next(i + 2 for i in range(5) if B.hd[i][c])
                out.append((BUY, 1 << c, 0, low, other, 1, who))
                if h > 1 and hold > 1:
                    out.append((BUY, 1 << c, 0, max(low, 5), other, 2, who))
        for c in range(5):                                # sells to them
            if (A.fac >> c & 1 and s.supply[c]) or column(A.fd, c):
                out += [(SELL, 1 << c, 0, v, 0, 1, who) for v in (1, 2)]
            if column(A.hd, c):
                low = next(i + 2 for i in range(5) if A.hd[i][c])
                out += [(SELL, 1 << c, 1, v, 0, 1, who) for v in (low - 1, low - 2) if v >= 2]
            if A.cargo[c]:
                out.append((SHIP, 1 << c, 0, 0, 0, 1, who))
        if s.aOn[0] or any(s.cashLot[i] >= 4 for i in range(3)) or any(sum(s.conLot[i]) >= 2 for i in range(3)):
            out.append((PASS, 0, 0, 0, 0, 1, who))
        if leader not in (who, other):
            out.append((SHUN, 0, 0, 0, 1 << leader, 1, who))
        return out

    def _ideas(self, s, rival, leader):
        """(ask, give) worth a first look with one rival."""
        asks, gives = self._terms(s, rival, self.seat, leader), self._terms(s, self.seat, rival, leader)
        me = self.seat
        for c in range(5):                                # a sale with both halves
            if (s.p[rival].fac >> c & 1 and s.supply[c]) or column(s.p[rival].fd, c):
                gives.append((BUY, 1 << c, 0, 2, rival, 1, me))
            if (s.p[me].fac >> c & 1 and s.supply[c]) or column(s.p[me].fd, c):
                asks.append((BUY, 1 << c, 0, 2, me, 1, rival))
        return [(*t, 1, TURNS) for t in dict.fromkeys(asks)], [(*t, 1, TURNS) for t in dict.fromkeys(gives)]

    def _new_ideas(self, s, rival, leader):
        """(ask, give) of the kinds that the network does not know, or that run for another time."""
        me, A, B, found = self.seat, s.p[self.seat], s.p[rival], []
        top = lambda q: next((i + 2 for i in range(4, -1, -1) if sum(q.hd[i])), 0)
        away = lambda q, owner: not (q.loc == 3 and q.harb == owner) and sum(q.cargo) < 5
        both = lambda deed, mine, theirs, turns, span: ((deed, 0, 0, 0, mine, 1, rival, turns, span), (deed, 0, 0, 0, theirs, 1, me, turns, span))
        if top(B) > 2 and away(A, rival):                 # cheaper goods for a visit
            found.append(((LOWER, 0, 1, top(B) - 1, 0, 1, rival, 1, TURNS), (VISIT, 0, 0, 0, rival, 1, me, 1, TURNS)))
        if top(A) and away(B, me):                        # and the other way round
            give = (LOWER, 0, 1, top(A) - 1, 0, 1, me, 1, TURNS) if top(A) > 2 else (YIELD, 0, 0, 0, rival, 1, me, 1, TURNS)
            found.append(((VISIT, 0, 0, 0, me, 1, rival, 1, TURNS), give))
        if any(s.aOn[k] and s.aWho[k] == me for k in (0, 1)):
            found.append(both(YIELD, me, rival, 1, TURNS))
        elif sum(A.cargo) == 0:                           # peace until the next cargo is sold
            found.append(both(YIELD, me, rival, 1, DELIVERY))
        if leader not in (me, rival):                     # a longer boycott
            found += [both(SHUN, 1 << leader, 1 << leader, turns, span) for turns, span in ((3, TURNS), (1, DELIVERY), (1, END))]
            rest = mask(i for i in range(self.players) if i not in (me, rival))
            if rest != 1 << leader:                       # the two of us alone
                found.append(both(SHUN, rest, rest, 1, DELIVERY))
        crossers, sellers = self._targets()
        for by in crossers - {rival, leader}:             # whoever was quicker than us, and whoever could be
            found.append(both(SHUN, 1 << by, 1 << by, 2, TURNS))
        for seller in sellers - {rival}:
            found.append(((SHUN, 0, 0, 0, 1 << seller, 1, rival, 1, TURNS), (YIELD, 0, 0, 0, rival, 1, me, 1, TURNS)))
        if A.wh - sum(map(sum, A.hd)) - A.hres > 0:       # what they make but have none of now, once they have it
            for c in range(5):
                if B.fac >> c & 1 and not column(B.fd, c) and s.supply[c] and not A.fac >> c & 1:
                    found.append(((SELL, 1 << c, 0, 2, 0, 1, rival, 1, READY), (BUY, 1 << c, 0, 2, rival, 1, me, 1, READY)))
        return found

    def _chances(self, state):
        win, margin = np.zeros(5, dtype=np.float32), np.zeros(5, dtype=np.float32)
        self.lib.house_net_eval(ct.byref(state), P(win), P(margin))
        return win

    def _leader(self, state):
        win = self._chances(state)
        return max((float(win[i]), i) for i in range(self.players) if i != self.seat)[1], win

    def _lately(self, r, a, g, turn):
        """Whether we asked this rival for the same thing not long ago, and they did not agree."""
        return turn - self.asked.get((r, a[0], a[1]), -999) < self.policy.again * self.players

    def _agreed(self, r, a, g):
        """Whether a running deal with this rival already holds one of these halves."""
        return any(old[0] == new[0] >= 0 and old[6] == new[6] and (old[1] & new[1] or not old[1])
                   and (old[4] & new[4] if old[0] == SHUN else old[4] == new[4])
                   for deal in self.deals if r in deal.sides and self.seat in deal.sides and not deal.crossed for old in (deal.ask, deal.give) for new in (a, g or NONE))

    def propose(self, state, rivals, seconds, opening=False):
        """The best offer to each of these rivals, best first: (score, rival, ask, give, their gain, our gain). A `give` of
        None leaves it to them to say what they want for it, which only an `opening` does."""
        leader, _ = self._leader(state)
        deals = []
        for r in rivals:
            asks, gives = self._ideas(state, r, leader)
            for a in asks:
                deals.append((r, a, NONE))
                for g in gives:
                    if (a[0], g[0]) in ((BUY, SELL), (SELL, BUY)) and a[1] == g[1]:
                        if a[0] == BUY:                   # "buy my red, I sell it for $2"
                            deals.append((r, (*a[:3], g[3], *a[4:]), g))
                        else:
                            deals.append((r, a, (*g[:3], a[3], *g[4:])))
                    elif not (a[0] == g[0] and (a[1] == g[1] or a[0] == SHIP)) or a[0] in (PASS, SHUN):
                        deals.append((r, a, g))
        fits = lambda d: self.last_offer.get(d[0]) != d and not self._agreed(*d) and not (opening and self._lately(*d, state.turn))
        deals = [d for d in dict.fromkeys(deals) if fits(d)]
        if not deals:
            return []
        ranked = self._rank(state, deals, 0)
        best, seen = [], set()
        for k in np.argsort(-ranked[:, 0]):
            r, a, g = deals[k]
            key = r, a[0], a[1], g[0]                     # different ideas, not one with ten prices
            if ranked[k][0] <= 0 or len(best) == 8:
                break
            if key not in seen:
                seen.add(key)
                best.append(k)
        chosen = [deals[k] for k in best]
        favours = self._favours(deals, ranked) if opening else []
        if seconds > 0.004:
            chosen += self._wider([(deals[k], ranked[k][0]) for k in np.argsort(-ranked[:, 0])[:60] if ranked[k][0] > 0])
        if seconds > 0.02 and (any(self._targets()) or self.rng.random() < NEW_CHANCE):
            fresh = [(r, *idea) for r in rivals for idea in self._new_ideas(state, r, leader)]
            fresh = [deal for deal in fresh if fits(deal)]
            chosen += self.rng.sample(fresh, min(NEW_IDEAS, len(fresh)))
        if not chosen and not favours:
            return []
        scores = self._rank(state, chosen + favours, seconds) if seconds > 0.004 else np.array(
            [ranked[k] for k in best] + [ranked[deals.index(f)] for f in favours])
        found = {}
        for (_, theirs, ours), (r, a, _) in zip(scores[len(chosen):], favours):
            found[r] = self.policy.open_yield * float(ours + min(0.0, theirs)), r, a, None, None, float(ours)
        for (score, theirs, ours), deal in zip(scores, chosen):
            if deal[0] not in found or score > found[deal[0]][0]:
                found[deal[0]] = float(score), *deal, float(theirs), float(ours)
        return sorted(found.values(), key=lambda f: -f[0] - self.policy.warmth * self.feelings[f[1]])

    def _favours(self, deals, ranked):
        """What we would like most of each rival whom we cannot read, as they turned down our last offer or never got one. Our own
        goods are left out: they can see what those cost."""
        found = {}
        for deal, (_, theirs, ours) in zip(deals, ranked):
            (r, ask, give), rival = deal, self.people[deal[0]]
            left = ours + min(0.0, theirs)
            if give is NONE and ask[0] != BUY and (rival.streak or not rival.taken + rival.refused) and left > found.get(r, (0.0,))[0]:
                found[r] = left, deal
        return [deal for _, deal in found.values() if self.rng.random() < self.policy.ask_open]

    @staticmethod
    def _wider(best):
        """The best sale with the other colours that would do as well, so that they can pick what suits them."""
        for (r, a, g), score in best:
            if g[0] in (SELL, BUY) and a[1] == g[1]:
                same = [d[1][1] for d, s in best if d[0] == r and s > score / 3 and (d[1][0], *d[1][2:]) == (a[0], *a[2:])
                        and (d[2][0], *d[2][2:]) == (g[0], *g[2:])]
                colors = 0
                for one in same:
                    colors |= one
                return [(r, (a[0], colors, *a[2:]), (g[0], colors, *g[2:]))] if colors != a[1] else []
        return []

    def _rank(self, state, deals, seconds, hope=None, eager=0.0):
        """(expected gain of making the offer, their gain, ours) for each (rival, ask, give). Offers with less `hope` are out.
        `eager`: points that the deal is worth to them beyond what we see, as it was their idea."""
        hope = self.policy.least_hope if hope is None else hope
        n = len(deals)
        who = np.array([d[0] for d in deals], dtype=np.int32)
        asks, gives = np.array([d[1] for d in deals], dtype=np.int8), np.array([d[2] for d in deals], dtype=np.int8)
        both, turned = pairs(asks, gives, state.turn)
        alone = both.copy()
        alone["deed"][:, 1] = -1
        rows = self.judge(state, np.concatenate([both, alone]), np.concatenate([who, who]), seconds)
        both, alone, lonely = rows[:n], rows[n:], gives[:, 0] < 0
        both[lonely] = alone[lonely]
        out = np.zeros((n, 3))
        for r in set(who.tolist()):
            m, rival, stake = who == r, self.people[r], self._stake(r)
            b, a = both[m], alone[m]
            # We go first: our half for sure, theirs if they keep their word.
            lead = a[:, 0] + rival.keep_all(a[:, 1] - b[:, 1]) * (b[:, 0] - a[:, 0])
            # They go first. What helps them they do without us. Later we do our part, or we don't.
            anyway = np.maximum(a[:, 2], squashes((a[:, 1] - 0.8) / 0.5))
            ours = rival.keep_all(-a[:, 1]) * ((1 - anyway) * a[:, 0] + np.maximum(b[:, 0] - a[:, 0], np.where(lonely[m], 0.0, -stake)))
            ours = np.where(turned[m], lead, ours)
            yes = rival.accept_all(b[:, 1] + eager)
            out[m] = np.stack([np.where(yes > hope, yes * ours, -9.0), b[:, 1], ours], axis=1)
        return out

    def _margin(self, r):
        """The gain from which an offer to this rival is worth making: more for somebody whose word is worth less than a stranger's."""
        return self.policy.offer_margin * min(3.0, max(.6, STRANGER / self.people[r].keeps())) ** self.policy.doubt

    # Speaking.

    def speak(self, state, open_offers, my_turn, seconds=None):
        """What we say now. `open_offers`: those that wait for our answer."""
        self._see(state)
        said, p = [], self.policy
        for offer in open_offers:
            said.append(self.answer(state, offer, p.seconds if seconds is None else seconds))
        if my_turn and not said:
            said += self._open(state, p.seconds if seconds is None else seconds)
        return said

    def _open(self, state, seconds):
        p, said = self.policy, []
        pending = {self.said[n].to for n in self.waiting if n < len(self.said) and self.said[n]}
        free = [i for i, r in self.people.items() if not r.silent and not r.hopeless and i not in pending and r.rest_until <= state.turn
                and r.greed[-1] < .75 and not any(self.seat in d.sides and i in d.sides and not d.quiet for d in self.deals)]
        if free and self.left > .05 and self.rng.random() < p.share:
            found = [f for f in self.propose(state, free, seconds * .85, True) if f[0] > self._margin(f[1])]
            said = self._to_all(state, found[0], free, seconds * .15) if found and p.groups else []
            said = said or [self._offer(r, a, g, None, theirs, ours) for _, r, a, g, theirs, ours in found[:p.offers]]
        if p.claim and self.rng.random() < p.claim:
            said += self._remark(state)
        return said

    def _to_all(self, state, best, free, seconds):
        """The best offer to everybody at once, if it is about something that we want from each of them."""
        _, r, a, g, theirs, ours = best
        if a[0] not in FOR_ALL or g and g[0] not in TO_ALL:
            return []

        def said_to(term, other):                         # "I visit you" is another seat for each
            deed, *what, seat, count, who, turns, span = term
            return deed, *what, other if seat == r and deed in SEATED and deed != SHUN else seat, count, other if who == r else who, turns, span
        others = [(other, said_to(a, other), said_to(g or NONE, other)) for other in free if other != r]
        others = [d for d in others if not self._lately(*d, state.turn) and not self._agreed(*d) and not (d[1][0] == SHUN and d[1][4] >> d[0] & 1)]
        if not others:
            return []
        group = []
        for (score, their, our), (other, ask, give) in zip(self._rank(state, others, seconds), others):
            score = score if g else self.policy.open_yield * (our + min(0.0, their))
            if score > self._margin(other) / 2:
                group.append((other, ask, give if g else None, float(their) if g else None, float(our)))
        return [self._offer(who, ask, give, None, their, our, 1) for who, ask, give, their, our in [(r, a, g, theirs, ours), *group]] if group else []

    def _offer(self, r, a, g, about, theirs, ours, group=None):
        self.last_offer[r] = r, a, g
        self.expected = {**self.expected, r: (theirs, ours)}
        ask, give = from_native(a), from_native(g) if g else Term(Deed.OPEN)
        if about is None:
            self.asked[r, a[0], a[1]] = self.now
        if not g and ask.deed is Deed.SELL:               # what they want is a price
            ask, give = replace(ask, price=UNNAMED), Term(Deed.BUY, ask.color, price=UNNAMED, seat=r, count=ask.count)
        return Message(self.seat, Act.OFFER, r, ask, give, about, group=group)

    def depth(self, offer):
        return 0 if offer.about is None else 1 + self.depth(self.said[offer.about])

    def answer(self, state, offer, seconds):
        p, r = self.policy, offer.speaker
        if offer.choices:                                 # one of several companies: the one that suits us best, played out
            ways = [settled(offer, seat) for seat in offer.choices]
            half = lambda term, who: NONE if term is None or term.is_open else to_native(term, who)  # noqa: E731
            halves = [sorted((half(way.ask, self.seat), half(way.give, r)), key=lambda t: t[0] < 0) for way in ways]
            gains = self.judge(state, [pair(*two, state.turn)[0] for two in halves], [r] * len(ways), seconds * .4)
            k = int(gains[:, 0].argmax())
            said = self.answer(state, ways[k], seconds * .6)
            return replace(said, pick=offer.choices[k]) if said.act is Act.ACCEPT else said
        no, yes = (Message(self.seat, act, r, None, None, offer.number) for act in (Act.DECLINE, Act.ACCEPT))
        if offer.is_open:
            return self._fill(state, offer, seconds) or self._for_less(state, offer, seconds)
        rival, turn, stake = self.people[r], state.turn, self._stake(r)
        ask, give = to_native(offer.ask, self.seat), to_native(offer.give, r)
        built, turned = pair(ask, give, turn)
        both, alone = self.judge(state, [built, (built[0], Duty(NTerm(*NONE, 0), turn, -1, OPEN, chance=1.0))], [r, r], seconds * .4)
        if turned:                                        # they go first, so a yes costs us nothing
            keep = rival.keeps(max(0.0, -alone[1]))
            honest, sly = keep * both[0], keep * (alone[0] - .7 * max(0.0, stake))
        else:
            keep = rival.keeps(max(0.0, alone[1] - both[1])) if give[0] >= 0 else 0.0
            honest, sly = alone[0] + keep * (both[0] - alone[0]), 0.0
        value = max(honest, sly)
        enough = p.accept_margin if turned or give[0] < 0 else p.first_margin
        counter = None
        if self.depth(offer) < COUNTERS and value < 6 and not rival.hopeless:
            counter = next(iter(self.propose(state, [r], seconds * .6)), None)
        if counter and counter[0] > max(self._margin(r), value + p.counter_edge if value > enough else 0):
            _, _, a, g, theirs, ours = counter
            if (a, g) != (give, ask):
                return self._offer(r, a, g, offer.number, theirs, ours)
        if value > enough:
            return yes
        return self._for_less(state, offer, seconds * .4) if self.depth(offer) < COUNTERS and not rival.hopeless else no

    def _for_less(self, state, offer, seconds):
        """No to staying away from something for so long, but yes for a shorter time, if that is any good."""
        r, no = offer.speaker, Message(self.seat, Act.DECLINE, offer.speaker, None, None, offer.number)
        for one in shorter(offer):
            if one.is_open:
                named = self._fill(state, one, seconds / 3)
                if named:
                    return named
                continue
            give = to_native(one.ask, self.seat)
            ask = to_native(one.give, r) if one.give else (*give[:6], r, *give[7:]) if one.ask.deed in (Deed.SHUN, Deed.PASS) else None
            if ask is None or ask[0] == SHUN and ask[4] >> r & 1 or self._agreed(r, ask, give):
                continue
            _, theirs, ours = self._rank(state, [(r, ask, give)], seconds / 3, *ASKED_US)[0]
            if ours > self.policy.accept_margin:
                return self._offer(r, ask, give, offer.number, float(theirs), float(ours))
        return no

    def _fill(self, state, offer, seconds):
        """Our answer to an offer that leaves something to us: the same with what we want for it, None if there is nothing."""
        r, me, best = offer.speaker, self.seat, {}
        if self.people[r].hopeless:
            return None
        asks, gives = self._ideas(state, r, self._leader(state)[0])
        whole = asks if offer.give.deed is Deed.OPEN else gives if offer.ask.deed is Deed.OPEN else [None]
        halves = [half for half in offer.terms if half.deed is not Deed.OPEN]
        prices = self._sums(state, halves) if any(half.price is UNNAMED for half in halves) else [None]
        counts = (1, 2, 3) if any(half.count is UNNAMED for half in halves) else [None]
        ways = []
        for term in self.rng.sample(whole, min(FILLS, len(whole))):
            for price in prices:
                for count in counts:
                    m = filled(offer, price, count, None if term is None else from_native(term))
                    ways.append((r, to_native(m.ask, r), to_native(m.give, me)))
        ways = [way for way in dict.fromkeys(ways) if way[1][0] >= 0 and not self._agreed(*way)]
        if not ways:
            return None
        ranked = self._rank(state, ways, 0, *ASKED_US)
        for k in np.argsort(-ranked[:, 0]):
            if ranked[k][0] > 0 and len(best) < 8:
                best.setdefault((ways[k][1][:2], ways[k][2][:2], ways[k][1][3]), ways[k])
        chosen = list(best.values()) or ([way for way in ways if unknown(pairs(*(np.array([half], dtype=np.int8) for half in way[1:]), 0)[0])[0]][:6])
        if not chosen:
            return None
        scores = self._rank(state, chosen, seconds, *ASKED_US)
        k = int(scores[:, 0].argmax())
        return self._offer(*chosen[k], offer.number, float(scores[k][1]), float(scores[k][2])) if scores[k][2] > self.policy.accept_margin else None

    @staticmethod
    def _sums(state, halves):
        """The prices that could be named for what these halves are about."""
        term = next(half for half in halves if half.price is UNNAMED)
        if term.deed is Deed.BID:
            load = sum(state.p[term.seat].cargo) or 3
            return sorted({max(1, round(load * k)) for k in (1, 1.5, 2, 2.5, 3.2, 4, 5)})
        store = next((half.side for half in halves if half.side is not None), None)
        return range(1, 7) if store is None else range(1, 5) if store is Side.FACTORY else range(2, 7)

    def _remark(self, state):
        """A warning about the leader, what the leader needs, or a word about our own colour. All of it may be a lie."""
        if not any(r.spoke for r in self.people.values()) or state.turn - self.warned < 4 * self.players:
            return []
        self.warned = state.turn
        _, win = self._leader(state)
        rank = sorted(range(self.players), key=lambda i: -win[i])
        lie, first = self.rng.random() < self.policy.lie, 100 * float(win[rank[0]]) > 140 / self.players
        rivals = [seat for seat in rank if seat != self.seat]
        news = lambda seat: state.turn - self.leader_named.get(seat, -999) > 2 * self.policy.again * self.players      # not known to all
        card, belief = SCORING_CARDS[state.p[self.seat].card], self.cards()[rivals[0]]
        if self.policy.warn and first and news(rivals[0]):
            said = Term(Deed.LEADS, seat=rivals[0])       # who leads talks about somebody else
        elif self.policy.warn and lie and news(rivals[1]) and self.rng.random() < .5:
            said = Term(Deed.LEADS, seat=rivals[1])       # so that others leave the wrong one out
        elif not lie and belief.max() > .7 and win[rivals[0]] > win[self.seat]:
            said = Term(Deed.LOVES, SCORING_CARDS[int(belief.argmax())][0], seat=rivals[0])    # so that nobody sells it to them
        else:
            said = Term(Deed.LOVES, self.rng.choice(card[2:]) if lie else card[0])
        return [Message(self.seat, Act.CLAIM, None, None, said)]

    # Playing.

    def choose(self, state, settings, top=5):
        """The search of the house bot, with the running deals in it. `settings`: a SearchSettings."""
        self._see(state)
        cfg = np.array([*asdict(settings).values(), 0, 0, 0], dtype=np.float64)
        best, report = bridge.NMove(), np.zeros(4)
        moves, stats = (bridge.NMove * top)(), np.zeros((top, 2))
        duties, n, trust = self._standing()
        self.lib.house_search(ct.byref(state), self.rivals, self.memory, P(self.population), len(self.population), P(cfg),
                              ct.c_uint64(self.rng.getrandbits(63)), ct.byref(best), P(report), top, moves, P(stats), duties, n, P(trust), self._react())
        self.report = report, moves, stats
        return best
